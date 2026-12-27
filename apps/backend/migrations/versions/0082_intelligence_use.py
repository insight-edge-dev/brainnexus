"""Mission 45 lane BRAIN (sandbox, pre-T00; PROPOSED beyond RC4). How stored knowledge is used, and what is learned. Additive.

* ``run_contexts``: the Context Passport of one task of one run: which role read what, in which version, when, under which
  authorization, with which instruction and prompt version. No text of an entry. Append-only.
* ``learning_insight_decisions``: a person sets an observed insight aside, with the reason. Append-only.
* ``prompt_drafts`` / ``prompt_draft_events``: a change of an agent instruction before anybody approves it (each save is a new
  revision), and what was done with it: tested, sent for approval, set aside. Append-only. A draft is never used by a run.

Downgrade: the tables are dropped.

Revision ID: 0082_intelligence_use
Revises: 0081_creative_references
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0082_intelligence_use"
down_revision = "0067_brand_access"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
BRAND = ("tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)")
TABLES = ("run_contexts", "learning_insight_decisions", "prompt_drafts", "prompt_draft_events")

DDL = """
CREATE TABLE run_contexts (
  context_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  execution_id uuid NOT NULL,
  step_id text NOT NULL CHECK (length(step_id) BETWEEN 1 AND 64),
  role_id text NOT NULL CHECK (role_id ~ '^A[0-9]{2}$'),
  capability_id text NULL CHECK (length(capability_id) <= 32),
  body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object'),
  body_sha256 text NOT NULL CHECK (body_sha256 ~ '^[0-9a-f]{64}$'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (execution_id, step_id, body_sha256),
  FOREIGN KEY (execution_id, tenant_id, brand_id) REFERENCES brain_executions (execution_id, tenant_id, brand_id)
);
CREATE INDEX run_contexts_role ON run_contexts (tenant_id, brand_id, role_id, created_at DESC);

CREATE TABLE learning_insight_decisions (
  decision_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  insight_key text NOT NULL CHECK (insight_key ~ '^[0-9a-f]{64}$'),
  decision text NOT NULL CHECK (decision IN ('set_aside', 'taken_up_again')),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  decided_by text NOT NULL CHECK (length(decided_by) BETWEEN 1 AND 200),
  decided_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX learning_insight_decisions_key ON learning_insight_decisions (tenant_id, brand_id, insight_key, decided_at DESC);

CREATE TABLE prompt_drafts (
  draft_id uuid NOT NULL,
  revision integer NOT NULL CHECK (revision BETWEEN 1 AND 1000),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  role_id text NOT NULL CHECK (role_id ~ '^A[0-9]{2}$'),
  capability_id text NOT NULL CHECK (length(capability_id) <= 32),
  sections jsonb NOT NULL CHECK (jsonb_typeof(sections) = 'object'),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 1000),
  based_on text NOT NULL CHECK (length(based_on) BETWEEN 1 AND 200),
  origin jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(origin) = 'object'),
  saved_by text NOT NULL CHECK (length(saved_by) BETWEEN 1 AND 200),
  saved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (draft_id, revision),
  UNIQUE (draft_id, revision, tenant_id, brand_id)
);
CREATE INDEX prompt_drafts_target ON prompt_drafts (tenant_id, brand_id, role_id, capability_id, saved_at DESC);

CREATE TABLE prompt_draft_events (
  event_id uuid PRIMARY KEY,
  draft_id uuid NOT NULL,
  revision integer NOT NULL,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('tested', 'sent', 'set_aside')),
  detail jsonb NOT NULL CHECK (jsonb_typeof(detail) = 'object'),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (draft_id, revision, tenant_id, brand_id) REFERENCES prompt_drafts (draft_id, revision, tenant_id, brand_id)
);
CREATE INDEX prompt_draft_events_draft ON prompt_draft_events (draft_id, created_at);
-- one draft is sent once, and nothing follows after it was sent or set aside
CREATE UNIQUE INDEX prompt_draft_events_end ON prompt_draft_events (draft_id) WHERE kind IN ('sent', 'set_aside');
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_brand ON {t} USING ({BRAND}) WITH CHECK ({BRAND})")
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    op.execute("DO $$ BEGIN IF to_regprocedure('apply_access_scope()') IS NOT NULL THEN PERFORM apply_access_scope(); END IF; END $$")


def downgrade() -> None:
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE {t}")
