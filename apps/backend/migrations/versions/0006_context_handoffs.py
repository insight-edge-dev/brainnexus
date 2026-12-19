"""Durable task records for W20 context handoffs (T03 alignment), sandbox pre-T00. Additive; drops nothing.

* ``context_handoffs``: one row per handed-off task. ``task_id`` is the primary key, so one ID can never
  exist in two scopes (tenant/brand/property/niche/role are all stored). The Context Passport, the
  durable task record, the handoff receipt and the memory feedback record are stored with their hashes.
* Only one change is allowed after insert: the human decision ``PENDING_ACCEPTANCE`` -> ``ACCEPTED`` or
  ``REJECTED`` (with who and when). Every other update, every delete and TRUNCATE are refused by
  triggers.

Revision ID: 0006_context_handoffs
Revises: 0005_policy_changes
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0006_context_handoffs"
down_revision = "0005_policy_changes"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
HEX = "~ '^[0-9a-f]{64}$'"

DDL = rf"""
CREATE TABLE context_handoffs (
  task_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  property_id text NULL,
  niche_id text NULL,
  receiver_role_id text NOT NULL,
  receiver_capability_id text NOT NULL,
  origin_workflow_id text NOT NULL CHECK (origin_workflow_id = 'W20'),
  target_workflow_id text NOT NULL,
  subject_kind text NOT NULL CHECK (subject_kind IN ('calendar_entry','execution')),
  subject_id text NOT NULL,
  execution_id uuid NOT NULL,
  originating_owner text NOT NULL,
  passport_sha256 text NOT NULL CHECK (passport_sha256 {HEX}),
  envelope_sha256 text NOT NULL CHECK (envelope_sha256 {HEX}),
  record_sha256 text NOT NULL CHECK (record_sha256 {HEX}),
  receipt_sha256 text NOT NULL CHECK (receipt_sha256 {HEX}),
  context_version text NOT NULL,
  policy_version integer NOT NULL CHECK (policy_version >= 0),
  policy_sha256 text NULL CHECK (policy_sha256 IS NULL OR policy_sha256 {HEX}),
  passport jsonb NOT NULL,
  record jsonb NOT NULL,
  receipt jsonb NOT NULL,
  feedback jsonb NOT NULL,
  approval_id uuid NOT NULL,
  status text NOT NULL DEFAULT 'PENDING_ACCEPTANCE'
    CHECK (status IN ('PENDING_ACCEPTANCE','ACCEPTED','REJECTED')),
  decided_by text NULL,
  decided_at timestamptz NULL,
  created_by text NOT NULL,
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, execution_id),
  CHECK ((status = 'PENDING_ACCEPTANCE') = (decided_by IS NULL AND decided_at IS NULL))
);
CREATE INDEX context_handoffs_scope_idx ON context_handoffs (tenant_id, brand_id, created_at);

CREATE FUNCTION context_handoffs_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP <> 'UPDATE' THEN
    RAISE EXCEPTION 'context_handoffs is append-only (% refused)', TG_OP;
  END IF;
  IF OLD.status <> 'PENDING_ACCEPTANCE' OR NEW.status NOT IN ('ACCEPTED','REJECTED')
     OR (to_jsonb(NEW) - ARRAY['status','decided_by','decided_at'])
        IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['status','decided_by','decided_at']) THEN
    RAISE EXCEPTION 'context_handoffs: only one decision on a pending handoff may be recorded';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER context_handoffs_guard BEFORE UPDATE OR DELETE ON context_handoffs
  FOR EACH ROW EXECUTE FUNCTION context_handoffs_guard();
CREATE TRIGGER context_handoffs_no_truncate BEFORE TRUNCATE ON context_handoffs
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
"""


def upgrade() -> None:
    op.execute(DDL)
    op.execute("ALTER TABLE context_handoffs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE context_handoffs FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY context_handoffs_tenant ON context_handoffs USING ({TENANT_PRED})"
               f" WITH CHECK ({TENANT_PRED})")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON context_handoffs TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS context_handoffs")
    op.execute("DROP FUNCTION IF EXISTS context_handoffs_guard()")
