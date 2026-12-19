"""W30 NEXUS credit ledger (SYNTHETIC TEST CREDITS ONLY), sandbox pre-T00. Additive; the provider budget tables
(``spend_*``, cap 0) are unchanged: credits are a separate ledger.

* ``credit_wallets``: one checked balance row per brand. ``granted = available + reserved + consumed`` and every
  column ``>= 0`` (CHECK), updated in the same transaction as the ledger entries under a row lock, so concurrent
  tasks cannot overspend. No DELETE grant.
* ``credit_reservations``: ``UNIQUE (tenant_id, idempotency_key)``; only ``RESERVED -> SETTLED | RELEASED`` may
  change (trigger); a settlement never exceeds the reservation (CHECK). ``spend_reservation_id`` references
  ``spend_reservations`` where a provider reservation exists; ``usage_record_id`` is a nullable text reference to a
  W29 usage record (no foreign key).
* ``credit_ledger_entries``: append-only (GRANT SELECT, INSERT; UPDATE/DELETE/TRUNCATE refused by triggers);
  server-generated ``transaction_id``; ``UNIQUE (tenant_id, idempotency_key)``; one terminal entry per reservation.
* ``credit_price_book``: append-only, versioned per (brand, unit); ``SYNTHETIC`` (positive rate) or
  ``PENDING_OWNER`` (rate NULL); never commercial; ``effective_from >= recorded_at`` (prospective only).

Every row is ``synthetic = true`` (CHECK). Forced RLS, tenant + brand predicate.

Revision ID: 0009_credit_ledger
Revises: 0006_context_handoffs (the main session rechains at merge)
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0009_credit_ledger"
down_revision = "0006_context_handoffs"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
BRAND_PRED = TENANT_PRED + " AND brand_id = current_setting('app.brand_id', true)"

DDL = r"""
CREATE TABLE credit_wallets (
  wallet_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  granted_microcredits bigint NOT NULL DEFAULT 0 CHECK (granted_microcredits >= 0),
  available_microcredits bigint NOT NULL DEFAULT 0 CHECK (available_microcredits >= 0),
  reserved_microcredits bigint NOT NULL DEFAULT 0 CHECK (reserved_microcredits >= 0),
  consumed_microcredits bigint NOT NULL DEFAULT 0 CHECK (consumed_microcredits >= 0),
  created_by text NOT NULL,
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, brand_id),
  CHECK (granted_microcredits = available_microcredits + reserved_microcredits + consumed_microcredits)
);

CREATE TABLE credit_reservations (
  reservation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL,
  brand_id text NOT NULL,
  wallet_id uuid NOT NULL REFERENCES credit_wallets(wallet_id),
  idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 1 AND 300),
  amount_microcredits bigint NOT NULL CHECK (amount_microcredits > 0),
  state text NOT NULL DEFAULT 'RESERVED' CHECK (state IN ('RESERVED','SETTLED','RELEASED')),
  settled_microcredits bigint NULL CHECK (settled_microcredits IS NULL OR
                                          (settled_microcredits >= 0 AND settled_microcredits <= amount_microcredits)),
  release_reason text NULL CHECK (release_reason IS NULL OR release_reason IN ('declined','cancelled')),
  spend_reservation_id uuid NULL REFERENCES spend_reservations(reservation_id),
  usage_record_id text NULL CHECK (usage_record_id IS NULL OR length(usage_record_id) BETWEEN 1 AND 200),
  execution_id uuid NULL,
  created_by text NOT NULL,
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic),
  created_at timestamptz NOT NULL DEFAULT now(),
  closed_at timestamptz NULL,
  UNIQUE (tenant_id, idempotency_key),
  CHECK ((state = 'SETTLED') = (settled_microcredits IS NOT NULL)),
  CHECK ((state = 'RELEASED') = (release_reason IS NOT NULL)),
  CHECK ((state = 'RESERVED') = (closed_at IS NULL))
);
CREATE INDEX credit_reservations_scope_idx ON credit_reservations (tenant_id, brand_id, created_at);

CREATE FUNCTION credit_reservations_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP <> 'UPDATE' THEN
    RAISE EXCEPTION 'credit_reservations: % refused', TG_OP;
  END IF;
  IF OLD.state <> 'RESERVED' OR NEW.state NOT IN ('SETTLED','RELEASED')
     OR (to_jsonb(NEW) - ARRAY['state','settled_microcredits','release_reason','closed_at'])
        IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['state','settled_microcredits','release_reason','closed_at']) THEN
    RAISE EXCEPTION 'credit_reservations: only one RESERVED -> SETTLED/RELEASED transition may be recorded';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER credit_reservations_guard BEFORE UPDATE OR DELETE ON credit_reservations
  FOR EACH ROW EXECUTE FUNCTION credit_reservations_guard();
CREATE TRIGGER credit_reservations_no_truncate BEFORE TRUNCATE ON credit_reservations
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

CREATE TABLE credit_ledger_entries (
  transaction_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL,
  brand_id text NOT NULL,
  wallet_id uuid NOT NULL REFERENCES credit_wallets(wallet_id),
  reservation_id uuid NULL REFERENCES credit_reservations(reservation_id),
  kind text NOT NULL CHECK (kind IN ('grant','reserve','settle','release')),
  idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 1 AND 320),
  granted_delta bigint NOT NULL,
  available_delta bigint NOT NULL,
  reserved_delta bigint NOT NULL,
  consumed_delta bigint NOT NULL CHECK (consumed_delta >= 0),
  reason text NOT NULL,
  actor_id text NOT NULL,
  execution_id uuid NULL,
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, idempotency_key),
  CHECK ((kind = 'grant') = (reservation_id IS NULL)),
  CHECK (granted_delta = available_delta + reserved_delta + consumed_delta),
  CHECK (kind <> 'grant' OR (granted_delta > 0 AND reserved_delta = 0 AND consumed_delta = 0)),
  CHECK (kind <> 'reserve' OR (granted_delta = 0 AND reserved_delta > 0 AND consumed_delta = 0)),
  CHECK (kind NOT IN ('settle','release') OR (granted_delta = 0 AND reserved_delta < 0)),
  CHECK (kind <> 'release' OR consumed_delta = 0)
);
CREATE UNIQUE INDEX credit_ledger_one_terminal ON credit_ledger_entries (reservation_id)
  WHERE kind IN ('settle','release');
CREATE UNIQUE INDEX credit_ledger_one_reserve ON credit_ledger_entries (reservation_id) WHERE kind = 'reserve';
CREATE INDEX credit_ledger_scope_idx ON credit_ledger_entries (tenant_id, brand_id, created_at);
CREATE TRIGGER credit_ledger_append_only BEFORE UPDATE OR DELETE ON credit_ledger_entries
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER credit_ledger_no_truncate BEFORE TRUNCATE ON credit_ledger_entries
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

CREATE TABLE credit_price_book (
  entry_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL,
  brand_id text NOT NULL,
  unit_key text NOT NULL CHECK (unit_key ~ '^[a-z][a-z0-9_.]{1,63}$'),
  version integer NOT NULL CHECK (version >= 1),
  rate_status text NOT NULL CHECK (rate_status IN ('SYNTHETIC','PENDING_OWNER')),
  rate_microcredits bigint NULL CHECK (rate_microcredits IS NULL OR rate_microcredits > 0),
  supplier_cost_microcredits bigint NULL CHECK (supplier_cost_microcredits IS NULL OR supplier_cost_microcredits >= 0),
  effective_from timestamptz NOT NULL,
  recorded_at timestamptz NOT NULL DEFAULT now(),
  supersedes uuid NULL REFERENCES credit_price_book(entry_id),
  rollback_to uuid NULL REFERENCES credit_price_book(entry_id),
  approval_id uuid NOT NULL,
  execution_id uuid NOT NULL,
  created_by text NOT NULL,
  commercial boolean NOT NULL DEFAULT false CHECK (NOT commercial),
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic),
  UNIQUE (tenant_id, brand_id, unit_key, version),
  CHECK ((rate_status = 'PENDING_OWNER') = (rate_microcredits IS NULL)),
  CHECK (effective_from >= recorded_at)
);
CREATE TRIGGER credit_price_book_append_only BEFORE UPDATE OR DELETE ON credit_price_book
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER credit_price_book_no_truncate BEFORE TRUNCATE ON credit_price_book
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
"""

GRANTS = {"credit_wallets": "SELECT, INSERT, UPDATE",
          "credit_reservations": "SELECT, INSERT, UPDATE",
          "credit_ledger_entries": "SELECT, INSERT",
          "credit_price_book": "SELECT, INSERT"}


def upgrade() -> None:
    op.execute(DDL)
    for t, privs in GRANTS.items():
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_scope ON {t} USING ({BRAND_PRED}) WITH CHECK ({BRAND_PRED})")
        op.execute(f"GRANT {privs} ON {t} TO {APP_ROLE}")


def downgrade() -> None:
    for t in ("credit_price_book", "credit_ledger_entries", "credit_reservations", "credit_wallets"):
        op.execute(f"DROP TABLE IF EXISTS {t}")
    op.execute("DROP FUNCTION IF EXISTS credit_reservations_guard()")
