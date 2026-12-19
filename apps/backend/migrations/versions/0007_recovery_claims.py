"""DB-enforced W24 failure claims (sandbox, pre-T00). Additive: creates one table, alters/drops nothing.

* ``recovery_claims``: one row per claim of one failed/held execution by one W24 recovery run. The failure
  identity is ``(tenant_id, failed_execution_id)``: a terminal execution never transitions again
  (``ALLOWED_TRANSITIONS``), so it fails at most once. ``generation`` numbers successive claims of the same
  failure; ``UNIQUE (tenant_id, failed_execution_id, generation)`` lets exactly one of several concurrent
  recovery events win (the claim INSERT runs in the transaction that creates the recovery run, with
  ``ON CONFLICT DO NOTHING``; the loser's run is rolled back and it gets a 409 naming the existing claim).
  A next generation is only claimable once the claiming run ended FAILED/CANCELLED/DENIED (checked in code,
  serialized by the same constraint).
* Append-only: the app role gets SELECT, INSERT only; UPDATE/DELETE/TRUNCATE are refused by triggers.
  Forced RLS, tenant + brand predicate (a claim lives in the failed execution's brand).

Revision ID: 0007_recovery_claims
Revises: 0006_context_handoffs
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0007_recovery_claims"
down_revision = "0006_context_handoffs"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
BRAND_PRED = TENANT_PRED + " AND brand_id = current_setting('app.brand_id', true)"

DDL = r"""
CREATE TABLE recovery_claims (
  claim_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  failed_execution_id uuid NOT NULL REFERENCES brain_executions(execution_id),
  failed_step_id text NULL,
  failure_class text NULL,
  failed_status text NOT NULL CHECK (failed_status IN ('FAILED','HELD','DENIED','CANCELLED')),
  generation integer NOT NULL CHECK (generation >= 1),
  recovery_execution_id uuid NOT NULL UNIQUE REFERENCES brain_executions(execution_id),
  trigger text NOT NULL,
  event_ref text NULL,
  claimed_by text NOT NULL,
  claimed_at timestamptz NOT NULL DEFAULT now(),
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic),
  CONSTRAINT recovery_claims_failure_once UNIQUE (tenant_id, failed_execution_id, generation),
  CHECK (failed_execution_id <> recovery_execution_id)
);
CREATE INDEX recovery_claims_scope_idx ON recovery_claims (tenant_id, brand_id, claimed_at);
CREATE TRIGGER recovery_claims_append_only BEFORE UPDATE OR DELETE ON recovery_claims
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER recovery_claims_no_truncate BEFORE TRUNCATE ON recovery_claims
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
"""


def upgrade() -> None:
    op.execute(DDL)
    op.execute("ALTER TABLE recovery_claims ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE recovery_claims FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY recovery_claims_brand ON recovery_claims USING ({BRAND_PRED})"
               f" WITH CHECK ({BRAND_PRED})")
    op.execute(f"GRANT SELECT, INSERT ON recovery_claims TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS recovery_claims")
