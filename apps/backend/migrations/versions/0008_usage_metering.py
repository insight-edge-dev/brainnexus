"""Append-only usage metering tables for W29 (universal usage metering and cost DNA), sandbox pre-T00.

Additive; drops nothing. Every table is append-only (GRANT SELECT, INSERT only; UPDATE/DELETE/TRUNCATE refused
by triggers) with forced RLS on the tenant (brand filtering is explicit in every query; shared tenant-level
usage has ``brand_id IS NULL``).

* ``usage_records``: one row per provider request + meter line, UNIQUE (tenant, provider, request, line) = the
  dedup key; ``quantity`` NULL means UNKNOWN (never 0) and is otherwise >= 0; failed/incomplete usage is a row.
  ``reservation_id`` optionally references ``spend_reservations`` (the key shared with the W30 credit ledger,
  which references a usage record only by its text ``usage_record_id``).
* ``usage_rate_cards``: versioned rates; a change is a new version (PK tenant, provider, meter, version), so
  history is never rewritten. Source RECORDED or SYNTHETIC with a ``source_ref``; no rate is ever invented.
* ``usage_fx_records``: FX evidence currency -> INR (rate > 0) with its source.
* ``usage_invoice_entries``: provider invoice lines; a duplicate (same content hash) is refused by UNIQUE, a
  correction is a higher ``revision`` and the old entry stays.
* ``usage_escalations``: invoice discrepancies routed to the billing owner (status OPEN; resolved by a human
  outside this table, never automatically).

Revision ID: 0008_usage_metering
Revises: 0006_context_handoffs (rechained at merge)
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0008_usage_metering"
down_revision = "0006_context_handoffs"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
HEX = "~ '^[0-9a-f]{64}$'"
TABLES = ("usage_records", "usage_rate_cards", "usage_fx_records", "usage_invoice_entries", "usage_escalations")

DDL = rf"""
CREATE TABLE usage_records (
  usage_record_id text PRIMARY KEY CHECK (usage_record_id ~ '^ur-[0-9a-f]{{24}}$'),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL,
  property_id text NULL,
  provider_id text NOT NULL,
  request_id text NOT NULL,
  line_id text NOT NULL,
  meter text NOT NULL,
  unit text NOT NULL,
  quantity numeric(24,6) NULL CHECK (quantity IS NULL OR quantity >= 0),
  outcome text NOT NULL CHECK (outcome IN ('SUCCEEDED','FAILED','INCOMPLETE')),
  execution_id text NULL,
  task_id text NULL,
  step_id text NULL,
  role_id text NULL,
  capability_id text NULL,
  asset_sha256 text NULL CHECK (asset_sha256 IS NULL OR asset_sha256 {HEX}),
  reservation_id uuid NULL REFERENCES spend_reservations(reservation_id),
  source text NOT NULL CHECK (source IN ('MOCK_GATEWAY','RECORDED_EXPORT','SYNTHETIC')),
  synthetic boolean NOT NULL,
  occurred_at timestamptz NOT NULL,
  record_sha256 text NOT NULL CHECK (record_sha256 {HEX}),
  recorded_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, provider_id, request_id, line_id),
  CHECK (execution_id IS NOT NULL OR task_id IS NOT NULL),
  CHECK (source = 'RECORDED_EXPORT' OR synthetic),
  CHECK (synthetic OR quantity = 0)
);
CREATE INDEX usage_records_scope_idx ON usage_records (tenant_id, brand_id, occurred_at);

CREATE TABLE usage_rate_cards (
  rate_card_id text NOT NULL,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  provider_id text NOT NULL,
  meter text NOT NULL,
  unit text NOT NULL,
  version integer NOT NULL CHECK (version >= 1),
  rate_per_unit numeric(24,9) NOT NULL CHECK (rate_per_unit >= 0),
  currency text NOT NULL CHECK (currency ~ '^[A-Z]{{3}}$'),
  effective_from timestamptz NOT NULL,
  source text NOT NULL CHECK (source IN ('RECORDED','SYNTHETIC')),
  source_ref text NOT NULL CHECK (length(source_ref) > 0),
  synthetic boolean NOT NULL,
  recorded_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, provider_id, meter, version),
  UNIQUE (tenant_id, rate_card_id, version),
  CHECK (source = 'RECORDED' OR synthetic)
);

CREATE TABLE usage_fx_records (
  fx_id text PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  from_currency text NOT NULL CHECK (from_currency ~ '^[A-Z]{{3}}$'),
  to_currency text NOT NULL CHECK (to_currency = 'INR'),
  rate numeric(24,9) NOT NULL CHECK (rate > 0),
  as_of timestamptz NOT NULL,
  source text NOT NULL CHECK (source IN ('RECORDED','SYNTHETIC')),
  source_ref text NOT NULL CHECK (length(source_ref) > 0),
  synthetic boolean NOT NULL,
  recorded_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, from_currency, to_currency, as_of),
  CHECK (source = 'RECORDED' OR synthetic)
);

CREATE TABLE usage_invoice_entries (
  entry_id text PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  provider_id text NOT NULL,
  invoice_id text NOT NULL,
  line_id text NOT NULL,
  revision integer NOT NULL CHECK (revision >= 1),
  meter text NOT NULL,
  quantity numeric(24,6) NULL CHECK (quantity IS NULL OR quantity >= 0),
  amount numeric(24,6) NULL,
  currency text NOT NULL CHECK (currency ~ '^[A-Z]{{3}}$'),
  period_start timestamptz NOT NULL,
  period_end timestamptz NOT NULL,
  source text NOT NULL CHECK (source IN ('RECORDED_EXPORT','SYNTHETIC')),
  synthetic boolean NOT NULL,
  entry_sha256 text NOT NULL CHECK (entry_sha256 {HEX}),
  recorded_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, provider_id, invoice_id, line_id, revision),
  UNIQUE (tenant_id, entry_sha256),
  CHECK (period_end > period_start),
  CHECK (source = 'RECORDED_EXPORT' OR synthetic)
);

CREATE TABLE usage_escalations (
  escalation_id text PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  execution_id uuid NOT NULL,
  escalation_key text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('INVOICE_DISCREPANCY')),
  owner_role text NOT NULL CHECK (owner_role = 'billing_owner'),
  status text NOT NULL CHECK (status = 'OPEN'),
  detail jsonb NOT NULL,
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, execution_id, escalation_key)
);
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t}"
                   " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t}"
                   " FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")


def downgrade() -> None:
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {t}")
