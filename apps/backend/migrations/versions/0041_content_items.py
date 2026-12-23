"""Mission 41 lane A: Content Command Center revision records (2026-12-24; sandbox, pre-T00; PROPOSED beyond RC4).

A content item is a read model over the authoritative records (``core/content_items.py``): its identity is the durable
id of the record that started it (``pr-<production run id>`` for a run started directly, ``ar-<automation run id>`` for
a run an automation queued) and its lifecycle is derived on every read from the production run, the automation run,
the approval, the schedule intent and the publication jobs. Nothing here stores a lifecycle status, so nothing can
drift from the records it describes.

The one thing no existing table records is what a person asked for *about* a content item: a reviewer's revision
request (the feedback that went with a rejection) and a regeneration (a new production run that becomes the item's
next version). This revision adds ``content_revisions`` for exactly that:

* append-only (``forbid_mutation`` triggers for UPDATE, DELETE and TRUNCATE); the application role may only SELECT and
  INSERT;
* ENABLE + FORCE RLS with the 0038 brand policy (tenant AND brand claim);
* composite (id, tenant, brand) foreign keys as in 0039/0040: ``source_run_id`` and ``new_run_id`` may only name a
  production run (``brain_executions``) of the SAME tenant and brand as the revision row. Foreign-key checks bypass
  RLS, so without the composite key a row could reference another tenant's run. This needs the new unique constraint
  ``brain_executions_id_scope_key (execution_id, tenant_id, brand_id)`` (``execution_id`` is the primary key, so it is
  unique by construction and the index build cannot fail);
* idempotency: one revision request and one regeneration per (content item, source version); a repeated request
  returns the recorded one;
* a regeneration names its new run, a revision request does not (CHECK).

No data step: the table is new and empty, and ``brain_executions`` keeps its rows and FORCE RLS unchanged (an index
build reads the heap directly; no row is read or written under RLS here).

Downgrade: drops the table (its rows are lost: they are synthetic sandbox review records) and the unique constraint.
Proven on real rows by ``tests/test_m41_migration_0041.py``.

Revision ID: 0041_content_items
Revises: 0040_intelligence_collection
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0041_content_items"
down_revision = "0040_intelligence_collection"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
BRAND_PRED = TENANT_PRED + " AND brand_id = current_setting('app.brand_id', true)"

DDL = r"""
ALTER TABLE brain_executions ADD CONSTRAINT brain_executions_id_scope_key UNIQUE (execution_id, tenant_id, brand_id);

CREATE TABLE content_revisions (
  revision_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  property_id text NULL,
  content_id text NOT NULL
    CHECK (content_id ~ '^(pr|ar)-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'),
  kind text NOT NULL CHECK (kind IN ('revision_requested', 'regeneration')),
  source_run_id uuid NOT NULL,
  source_version integer NOT NULL CHECK (source_version BETWEEN 1 AND 1000),
  new_run_id uuid NULL,
  approval_id uuid NULL,
  feedback text NULL CHECK (feedback IS NULL OR length(feedback) BETWEEN 3 AND 2000),
  requested_by text NOT NULL CHECK (length(requested_by) BETWEEN 1 AND 200),
  requested_human boolean NOT NULL,
  synthetic boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((kind = 'regeneration') = (new_run_id IS NOT NULL)),
  CHECK (kind <> 'revision_requested' OR feedback IS NOT NULL),
  UNIQUE (tenant_id, content_id, kind, source_run_id),
  UNIQUE (revision_id, tenant_id, brand_id),
  FOREIGN KEY (source_run_id, tenant_id, brand_id)
    REFERENCES brain_executions (execution_id, tenant_id, brand_id),
  FOREIGN KEY (new_run_id, tenant_id, brand_id)
    REFERENCES brain_executions (execution_id, tenant_id, brand_id)
);
CREATE UNIQUE INDEX content_revisions_new_run ON content_revisions (tenant_id, new_run_id) WHERE new_run_id IS NOT NULL;
CREATE INDEX content_revisions_item ON content_revisions (tenant_id, brand_id, content_id, created_at);
CREATE TRIGGER content_revisions_append_only BEFORE UPDATE OR DELETE ON content_revisions
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER content_revisions_no_truncate BEFORE TRUNCATE ON content_revisions
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
"""


def upgrade() -> None:
    op.execute(DDL)
    op.execute("ALTER TABLE content_revisions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE content_revisions FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY content_revisions_brand ON content_revisions "
               f"USING ({BRAND_PRED}) WITH CHECK ({BRAND_PRED})")
    op.execute(f"GRANT SELECT, INSERT ON content_revisions TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS content_revisions")
    op.execute("ALTER TABLE brain_executions DROP CONSTRAINT IF EXISTS brain_executions_id_scope_key")
