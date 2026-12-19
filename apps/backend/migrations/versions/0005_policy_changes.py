"""Policy and rights change management (W26) for the sandbox, pre-T00. Additive; drops nothing.

* ``policy_versions``: append-only, per brand. Each row is one versioned brand policy (the full rule set
  after a change), chained by ``parent_sha256`` -> ``policy_sha256``. The latest version is the current
  policy; nothing is edited in place (revert = append the earlier rules again).
* ``policy_impacts``: append-only record of what one policy version did to an approval, calendar entry,
  prepared schedule or memory item (revoked, held, cancelled, retracted), with the exact asset hash.
* ``approvals.decision`` gains ``REVOKED`` plus who/why/when and the policy that revoked it. A revoked
  approval can never satisfy W14 preflight (it needs GO) and cannot be decided again.

Revision ID: 0005_policy_changes
Revises: 0004_calendar_scheduling
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0005_policy_changes"
down_revision = "0004_calendar_scheduling"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"

DDL = r"""
CREATE TABLE policy_versions (
  policy_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  version integer NOT NULL CHECK (version >= 1),
  parent_sha256 text NULL CHECK (parent_sha256 IS NULL OR parent_sha256 ~ '^[0-9a-f]{64}$'),
  policy_sha256 text NOT NULL CHECK (policy_sha256 ~ '^[0-9a-f]{64}$'),
  change_kind text NOT NULL CHECK (change_kind IN ('platform_rule','license_expiry','jurisdiction','manual_review')),
  summary text NOT NULL,
  rules jsonb NOT NULL,
  change jsonb NOT NULL,
  execution_id uuid NULL,
  created_by text NOT NULL,
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, brand_id, version)
);
CREATE TRIGGER policy_versions_append_only BEFORE UPDATE OR DELETE ON policy_versions
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER policy_versions_no_truncate BEFORE TRUNCATE ON policy_versions
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
CREATE TABLE policy_impacts (
  impact_id bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  brand_id text NOT NULL,
  policy_id uuid NOT NULL REFERENCES policy_versions(policy_id),
  subject_kind text NOT NULL CHECK (subject_kind IN ('approval','calendar_entry','schedule_intent','memory_item',
                                                     'execution')),
  subject_id text NOT NULL,
  asset_sha256 text NULL,
  action text NOT NULL CHECK (action IN ('REVOKED','HELD','CANCELLED','RETRACTED','FLAGGED')),
  reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
  actor_id text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (policy_id, subject_kind, subject_id, action)
);
CREATE INDEX policy_impacts_scope_idx ON policy_impacts (tenant_id, brand_id, policy_id);
CREATE TRIGGER policy_impacts_append_only BEFORE UPDATE OR DELETE ON policy_impacts
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER policy_impacts_no_truncate BEFORE TRUNCATE ON policy_impacts
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

ALTER TABLE approvals DROP CONSTRAINT approvals_decision_check;
ALTER TABLE approvals ADD CONSTRAINT approvals_decision_check
  CHECK (decision IN ('PENDING','GO','REJECTED','REVOKED'));
ALTER TABLE approvals
  ADD COLUMN revoked_by text NULL,
  ADD COLUMN revoked_reason text NULL,
  ADD COLUMN revoked_at timestamptz NULL,
  ADD COLUMN revoked_by_policy uuid NULL;
"""

TABLES = ("policy_versions", "policy_impacts")


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("UPDATE approvals SET decision='REJECTED' WHERE decision='REVOKED'")
    op.execute("ALTER TABLE approvals DROP CONSTRAINT approvals_decision_check")
    op.execute("ALTER TABLE approvals ADD CONSTRAINT approvals_decision_check"
               " CHECK (decision IN ('PENDING','GO','REJECTED'))")
    for c in ("revoked_by_policy", "revoked_at", "revoked_reason", "revoked_by"):
        op.execute(f"ALTER TABLE approvals DROP COLUMN IF EXISTS {c}")
    for t in ("policy_impacts", "policy_versions"):
        op.execute(f"DROP TABLE IF EXISTS {t}")
