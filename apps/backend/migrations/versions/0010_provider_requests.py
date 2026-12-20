"""Provider request ledger + uncertain-charge states + staged spend limits (sandbox, pre-T00, batch 5). Additive.

Nothing here authorizes spend: every approved cap is still 0 and the gateway keeps refusing real providers
without an independent billing approval (ADR-0017). This migration only gives the hardened gateway somewhere to
record what it must never lose:

* ``spend_reservations.state`` gains ``UNCERTAIN``: a billable request whose outcome is unknown (timeout after the
  request may have reached the provider). The amount stays counted as reserved; it is never auto-released and never
  retried blindly. Only reconciliation moves it to ``SETTLED`` (actual cost) or ``RELEASED`` (evidence of no charge).
* ``spend_ledger.kind`` gains ``reconcile`` (the entry that resolves an UNCERTAIN reservation).
* ``provider_requests``: one row per gateway request, ``UNIQUE (tenant_id, idempotency_key)``. State moves forward
  only (trigger): ``PENDING -> SENT -> SUCCEEDED | FAILED_NOT_CHARGED | UNCERTAIN``, ``UNCERTAIN -> RECONCILED``.
  No DELETE grant. ``charge_status`` records NONE / POSSIBLE / CONFIRMED / UNKNOWN. Forced RLS (tenant predicate,
  like the other ``spend_*`` tables).
* ``spend_limits`` gains nullable ``per_request_max_microcredits``, ``per_run_max_microcredits``,
  ``daily_max_microcredits`` and ``purpose``. NULL means "not decided": the gateway fails closed for a real provider.

Revision ID: 0010_provider_requests
Revises: 0009_credit_ledger
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0010_provider_requests"
down_revision = "0009_credit_ledger"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"

DDL = r"""
ALTER TABLE spend_reservations DROP CONSTRAINT spend_reservations_state_check;
ALTER TABLE spend_reservations ADD CONSTRAINT spend_reservations_state_check
  CHECK (state IN ('RESERVED','SETTLED','RELEASED','UNCERTAIN'));
ALTER TABLE spend_ledger DROP CONSTRAINT spend_ledger_kind_check;
ALTER TABLE spend_ledger ADD CONSTRAINT spend_ledger_kind_check
  CHECK (kind IN ('reserve','settle','release','reconcile'));

ALTER TABLE spend_limits
  ADD COLUMN per_request_max_microcredits bigint CHECK (per_request_max_microcredits >= 0),
  ADD COLUMN per_run_max_microcredits bigint CHECK (per_run_max_microcredits >= 0),
  ADD COLUMN daily_max_microcredits bigint CHECK (daily_max_microcredits >= 0),
  ADD COLUMN purpose text CHECK (purpose IS NULL OR purpose ~ '^[a-z][a-z0-9_]{0,63}$');

CREATE TABLE provider_requests (
  request_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text,
  provider_id text NOT NULL,
  operation text NOT NULL CHECK (operation ~ '^[a-z][a-z_]{0,31}$'),
  model_id text,
  idempotency_key text NOT NULL,
  correlation_id text NOT NULL,
  reservation_id uuid REFERENCES spend_reservations(reservation_id),
  state text NOT NULL CHECK (state IN ('PENDING','SENT','SUCCEEDED','FAILED_NOT_CHARGED','UNCERTAIN','RECONCILED')),
  charge_status text NOT NULL DEFAULT 'NONE' CHECK (charge_status IN ('NONE','POSSIBLE','CONFIRMED','UNKNOWN')),
  attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0 AND attempts <= 10),
  error_kind text,
  provider_request_ref text,
  input_units bigint CHECK (input_units >= 0),
  output_units bigint CHECK (output_units >= 0),
  cost_microcredits bigint CHECK (cost_microcredits >= 0),
  synthetic boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX provider_requests_state_idx ON provider_requests (tenant_id, state);

CREATE FUNCTION provider_requests_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.request_id <> OLD.request_id OR NEW.tenant_id <> OLD.tenant_id OR NEW.provider_id <> OLD.provider_id
     OR NEW.idempotency_key <> OLD.idempotency_key OR NEW.synthetic <> OLD.synthetic
     OR NEW.created_at <> OLD.created_at THEN
    RAISE EXCEPTION 'provider_requests identity columns are immutable';
  END IF;
  IF NEW.state <> OLD.state AND NOT (
       (OLD.state = 'PENDING' AND NEW.state IN ('SENT','FAILED_NOT_CHARGED'))
    OR (OLD.state = 'SENT' AND NEW.state IN ('SENT','SUCCEEDED','FAILED_NOT_CHARGED','UNCERTAIN'))
    OR (OLD.state = 'UNCERTAIN' AND NEW.state = 'RECONCILED')) THEN
    RAISE EXCEPTION 'provider_requests state % -> % is not allowed', OLD.state, NEW.state;
  END IF;
  IF OLD.state IN ('SUCCEEDED','FAILED_NOT_CHARGED','RECONCILED') AND NEW.state = OLD.state
     AND ROW(NEW.*) IS DISTINCT FROM ROW(OLD.*) THEN
    RAISE EXCEPTION 'provider_requests terminal row % is immutable', OLD.request_id;
  END IF;
  NEW.updated_at := now();
  RETURN NEW;
END $$;
CREATE TRIGGER provider_requests_guard BEFORE UPDATE ON provider_requests
  FOR EACH ROW EXECUTE FUNCTION provider_requests_guard();
"""


def upgrade() -> None:
    op.execute(DDL)
    op.execute("ALTER TABLE provider_requests ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE provider_requests FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY provider_requests_tenant ON provider_requests USING ({TENANT_PRED})"
               f" WITH CHECK ({TENANT_PRED})")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON provider_requests TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS provider_requests")
    op.execute("DROP FUNCTION IF EXISTS provider_requests_guard()")
    op.execute("ALTER TABLE spend_limits DROP COLUMN IF EXISTS per_request_max_microcredits,"
               " DROP COLUMN IF EXISTS per_run_max_microcredits, DROP COLUMN IF EXISTS daily_max_microcredits,"
               " DROP COLUMN IF EXISTS purpose")
    op.execute("ALTER TABLE spend_ledger DROP CONSTRAINT spend_ledger_kind_check")
    op.execute("ALTER TABLE spend_ledger ADD CONSTRAINT spend_ledger_kind_check"
               " CHECK (kind IN ('reserve','settle','release'))")
    op.execute("ALTER TABLE spend_reservations DROP CONSTRAINT spend_reservations_state_check")
    op.execute("ALTER TABLE spend_reservations ADD CONSTRAINT spend_reservations_state_check"
               " CHECK (state IN ('RESERVED','SETTLED','RELEASED'))")
