"""Central Brain V1 projection tables + brand-memory provenance/versioning (sandbox, pre-T00).

* ``brain_executions``: queryable projection of Central Brain runs (Temporal stays the durable state
  authority, ADR-0026). One row per (tenant, idempotency key).
* ``brain_execution_events``: append-only transitions, routing decisions, step results and handoffs.
* ``memory_items`` gains kind/title/provenance/version/status/tags. Versioning is append-only: a new
  row ``supersedes`` an older one; nothing is updated in place, so every change is reversible by
  appending the previous content again.

Revision ID: 0003_central_brain
Revises: 0002_sandbox_approvals
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0003_central_brain"
down_revision = "0002_sandbox_approvals"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"

DDL = r"""
CREATE TABLE brain_executions (
  execution_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  property_id text NULL,
  actor_id text NOT NULL,
  correlation_id text NOT NULL,
  idempotency_key text NOT NULL,
  request_sha256 text NOT NULL,
  temporal_workflow_id text NOT NULL,
  spec_workflow_id text NULL,
  status text NOT NULL CHECK (status IN ('RECEIVED','PLANNED','RUNNING','AWAITING_APPROVAL','HELD','DENIED',
                                         'FAILED','CANCELLED')),
  objective jsonb NOT NULL,
  normalized jsonb NULL,
  context jsonb NULL,
  plan jsonb NULL,
  steps jsonb NOT NULL DEFAULT '[]'::jsonb,
  result jsonb NULL,
  failure jsonb NULL,
  approval_id uuid NULL,
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX brain_executions_scope_idx ON brain_executions (tenant_id, brand_id, created_at);
CREATE TABLE brain_execution_events (
  event_id bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  execution_id uuid NOT NULL REFERENCES brain_executions(execution_id),
  seq integer NOT NULL,
  kind text NOT NULL CHECK (kind IN ('transition','routing','policy','step','handoff','memory','approval')),
  from_status text NULL,
  to_status text NULL,
  step_id text NULL,
  role_id text NULL,
  capability_id text NULL,
  payload jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (execution_id, seq)
);
CREATE TRIGGER brain_execution_events_append_only BEFORE UPDATE OR DELETE ON brain_execution_events
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER brain_execution_events_no_truncate BEFORE TRUNCATE ON brain_execution_events
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

ALTER TABLE memory_items
  ADD COLUMN kind text NOT NULL DEFAULT 'note'
    CHECK (kind IN ('note','knowledge','guideline','tone','audience','content_history','feedback')),
  ADD COLUMN title text NULL,
  ADD COLUMN source_ref text NOT NULL DEFAULT 'legacy:unknown',
  ADD COLUMN version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  ADD COLUMN supersedes uuid NULL REFERENCES memory_items(item_id),
  ADD COLUMN status text NOT NULL DEFAULT 'active'
    CHECK (status IN ('active','pending_approval','approved','rejected','retracted')),
  ADD COLUMN tags text[] NOT NULL DEFAULT '{}',
  ADD COLUMN content_sha256 text NULL,
  ADD COLUMN created_by text NULL;
CREATE INDEX memory_items_kind_idx ON memory_items (tenant_id, brand_id, kind);
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in ("brain_executions", "brain_execution_events"):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON brain_executions TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON brain_execution_events TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS memory_items_kind_idx")
    op.execute("ALTER TABLE memory_items DROP COLUMN IF EXISTS created_by, DROP COLUMN IF EXISTS content_sha256,"
               " DROP COLUMN IF EXISTS tags, DROP COLUMN IF EXISTS status, DROP COLUMN IF EXISTS supersedes,"
               " DROP COLUMN IF EXISTS version, DROP COLUMN IF EXISTS source_ref, DROP COLUMN IF EXISTS title,"
               " DROP COLUMN IF EXISTS kind")
    op.execute("DROP TABLE IF EXISTS brain_execution_events")
    op.execute("DROP TABLE IF EXISTS brain_executions")
