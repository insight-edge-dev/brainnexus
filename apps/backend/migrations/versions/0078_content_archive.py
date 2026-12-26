"""Archive of finished pieces and the lifecycle step in the search index of the Content Command Center (Mission 45, owner's
request of 2026-12-27; beyond RC4; sandbox, pre-T00).

``content_archive_events``  append-only: who took a piece out of the lists or brought it back, at which version and why. It
    deletes nothing and changes no approval, schedule or file. A piece counts as archived only while it still has the version
    that was archived and nobody works on it (``content_items``), so new work never disappears.
``content_index``           gets ``phase`` (where the piece is between idea and learning, ``content_lifecycle``) and ``archived``.
    Both are derived like the rest of the index: every known piece is queued to be computed again.

Downgrade: refused while an archive event exists (nothing is deleted).

Revision ID: 0078_content_archive
Revises: 0062_client_spending
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0078_content_archive"
down_revision = "0062_client_spending"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TABLE = "content_archive_events"
PRED = "tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)"
PHASES = ("requested", "researching", "planning", "generating", "rendering", "quality_review", "awaiting_approval", "approved",
          "scheduled", "publishing", "published", "performance", "learning")
KINDS = ("run", "automation_run", "approval", "intent", "publication", "revision")

DDL = rf"""
CREATE TABLE {TABLE} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  content_id text NOT NULL CHECK (content_id ~ '^(pr|ar)-[0-9a-f]{{8}}-[0-9a-f]{{4}}-[0-9a-f]{{4}}-[0-9a-f]{{4}}-[0-9a-f]{{12}}$'),
  event text NOT NULL CHECK (event IN ('archive', 'restore')),
  content_version integer NOT NULL CHECK (content_version BETWEEN 1 AND 1000),
  reason text NULL CHECK (length(reason) BETWEEN 3 AND 500),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200),
  actor_human boolean NOT NULL CHECK (actor_human),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX {TABLE}_piece_idx ON {TABLE} (tenant_id, brand_id, content_id, seq DESC);
CREATE TRIGGER {TABLE}_append_only BEFORE UPDATE OR DELETE ON {TABLE} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {TABLE}_no_truncate BEFORE TRUNCATE ON {TABLE} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
"""


def _kinds(kinds: tuple[str, ...]) -> None:
    op.execute("ALTER TABLE content_index_dirty DROP CONSTRAINT content_index_dirty_kind_check")
    op.execute("ALTER TABLE content_index_dirty ADD CONSTRAINT content_index_dirty_kind_check CHECK (kind IN ("
               + ", ".join(f"'{k}'" for k in kinds) + "))")


def _queue() -> None:
    forced = ("brain_executions", "automation_runs", "content_index_dirty")
    for t in forced:  # the owner role reads no client under forced row security
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    for kind, table, col, when in (("automation_run", "automation_runs", "run_id", "true"),
                                   ("run", "brain_executions", "execution_id", "r.objective->>'kind' = 'production_run_b9c'")):
        op.execute(f"INSERT INTO content_index_dirty (tenant_id, kind, ref) SELECT r.tenant_id, '{kind}', r.{col}::text"
                   f" FROM {table} r WHERE {when} AND NOT EXISTS (SELECT 1 FROM content_index_dirty d WHERE"
                   f" d.tenant_id = r.tenant_id AND d.kind = '{kind}' AND d.ref = r.{col}::text) ORDER BY r.created_at")
    for t in forced:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {TABLE}_brand ON {TABLE} USING ({PRED}) WITH CHECK ({PRED})")
    op.execute(f"GRANT SELECT, INSERT ON {TABLE} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE {TABLE}_seq_seq TO {APP_ROLE}")
    op.execute("ALTER TABLE content_index ADD COLUMN phase text NULL CHECK (phase IN (" + ", ".join(f"'{p}'" for p in PHASES)
               + ")), ADD COLUMN archived boolean NOT NULL DEFAULT false")
    op.execute("CREATE INDEX content_index_phase_idx ON content_index (tenant_id, archived, phase, updated_at DESC)")
    _kinds((*KINDS, "archive"))
    op.execute(f"CREATE TRIGGER {TABLE}_content_index AFTER INSERT ON {TABLE} FOR EACH ROW"
               " EXECUTE FUNCTION content_index_mark('archive', 'content_id')")
    _queue()


def downgrade() -> None:
    op.execute(f"ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"""
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM {TABLE}) THEN
        RAISE EXCEPTION 'CONTENT_ARCHIVE_PRESENT: 0078 cannot be downgraded while pieces were archived or restored (nothing is deleted)';
      END IF;
    END $$;
    """)
    op.execute(f"DROP TABLE {TABLE}")
    op.execute("ALTER TABLE content_index_dirty NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM content_index_dirty WHERE kind = 'archive'")
    op.execute("ALTER TABLE content_index_dirty FORCE ROW LEVEL SECURITY")
    _kinds(KINDS)
    op.execute("DROP INDEX content_index_phase_idx")
    op.execute("ALTER TABLE content_index DROP COLUMN phase, DROP COLUMN archived")
