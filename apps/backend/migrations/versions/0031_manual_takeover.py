"""Mission 38 central (2026-12-22): manual takeover fence per brand (sandbox, pre-T00; QA501-Q01-02 / G46-11).

* ``brand_takeovers`` one row per (tenant, brand): a monotonically increasing ``fence`` and whether a human currently
  holds a manual takeover (``active``), who took it, why, when, and who released it. A human takeover increments the
  fence; automation runs record the fence they were queued under and every effect point (start, finish, approval
  decision) compares it with the current one, so a stale run or worker can never produce an effect after a takeover.
  The fence never decreases and a row is never deleted (trigger). Decisions are also in the HMAC audit chain.

Forced RLS with the tenant predicate. No cross-tenant policy.
Downgrade: drops the table, its trigger and function.

Revision ID: 0031_manual_takeover
Revises: 0027_client_maturity (central: 0023 -> 0029 -> 0024 -> 0030 -> 0025 -> 0027 -> 0031)
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0031_manual_takeover"
down_revision = "0027_client_maturity"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"

DDL = r"""
CREATE TABLE brand_takeovers (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  fence bigint NOT NULL DEFAULT 0 CHECK (fence >= 0),
  active boolean NOT NULL DEFAULT false,
  taken_by text NULL,
  reason text NULL CHECK (reason IS NULL OR length(reason) BETWEEN 1 AND 500),
  taken_at timestamptz NULL,
  released_by text NULL,
  released_at timestamptz NULL,
  version integer NOT NULL DEFAULT 0 CHECK (version >= 0),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, brand_id),
  CHECK (NOT active OR (taken_by IS NOT NULL AND taken_at IS NOT NULL AND reason IS NOT NULL))
);

CREATE FUNCTION brand_takeovers_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'brand_takeovers rows are never deleted' USING ERRCODE = '42501';
  END IF;
  IF NEW.tenant_id <> OLD.tenant_id OR NEW.brand_id <> OLD.brand_id THEN
    RAISE EXCEPTION 'brand_takeovers identity is immutable' USING ERRCODE = '42501';
  END IF;
  IF NEW.fence < OLD.fence THEN
    RAISE EXCEPTION 'the takeover fence never decreases' USING ERRCODE = '42501';
  END IF;
  IF NEW.version <> OLD.version + 1 THEN
    RAISE EXCEPTION 'brand_takeovers version must increase by exactly one' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END $$;

CREATE TRIGGER brand_takeovers_guard BEFORE UPDATE OR DELETE ON brand_takeovers
  FOR EACH ROW EXECUTE FUNCTION brand_takeovers_guard();
CREATE TRIGGER brand_takeovers_no_truncate BEFORE TRUNCATE ON brand_takeovers
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
"""


def upgrade() -> None:
    op.execute(DDL)
    op.execute("ALTER TABLE brand_takeovers ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE brand_takeovers FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY brand_takeovers_tenant ON brand_takeovers USING ({TENANT_PRED})"
               f" WITH CHECK ({TENANT_PRED})")
    op.execute(f"GRANT SELECT, INSERT ON brand_takeovers TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (fence, active, taken_by, reason, taken_at, released_by, released_at, version,"
               f" updated_at) ON brand_takeovers TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS brand_takeovers")
    op.execute("DROP FUNCTION IF EXISTS brand_takeovers_guard()")
