"""Origin, release, language and providers in the search index of the Content Command Center (Mission 44, owner requirement of 2026-12-26; beyond
RC4; sandbox, pre-T00).

``content_index`` gets ``origin`` and ``release`` as ``media.media_status`` derives them, so the list can be filtered by both
and the home pages can say how many pieces are test fixtures; ``language`` is what the run was asked for and ``providers`` the
engines it ordered media from (``provider_request_links``). All four are derived like the rest of the index: every
known piece that is not waiting already is queued to be computed again, nothing authoritative changes, and a downgrade only
drops the columns.

Revision ID: 0058_media_status
Revises: 0057_final_directive
"""

from alembic import op

revision = "0058_media_status"
down_revision = "0057_final_directive"
branch_labels = None
depends_on = None

FORCED = ("brain_executions", "automation_runs", "content_index_dirty")


def _queue() -> None:
    for t in FORCED:  # the owner role reads no client under forced row security
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    new = ("NOT EXISTS (SELECT 1 FROM content_index_dirty d WHERE d.tenant_id = r.tenant_id AND d.kind = '{}'"
           " AND d.ref = r.{}::text) ORDER BY r.created_at")
    op.execute("INSERT INTO content_index_dirty (tenant_id, kind, ref) SELECT r.tenant_id, 'automation_run', r.run_id::text"
               " FROM automation_runs r WHERE " + new.format("automation_run", "run_id"))
    op.execute("INSERT INTO content_index_dirty (tenant_id, kind, ref) SELECT r.tenant_id, 'run', r.execution_id::text"
               " FROM brain_executions r WHERE r.objective->>'kind' = 'production_run_b9c' AND "
               + new.format("run", "execution_id"))
    for t in FORCED:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute("ALTER TABLE content_index"
               " ADD COLUMN origin text NULL CHECK (origin IN ('TEST_FIXTURE', 'REAL_AI_GENERATED', 'OWN_RENDER', 'UPLOADED',"
               " 'UNKNOWN')),"
               " ADD COLUMN release text NULL CHECK (release IN ('NOT_APPROVED', 'APPROVED_FOR_PUBLICATION')),"
               " ADD COLUMN language text NULL CHECK (length(language) <= 32),"
               " ADD COLUMN providers text[] NOT NULL DEFAULT '{}' CHECK (cardinality(providers) <= 32)")
    op.execute("CREATE INDEX content_index_origin_idx ON content_index (tenant_id, origin, updated_at DESC)")
    _queue()


def downgrade() -> None:
    op.execute("DROP INDEX content_index_origin_idx")
    op.execute("ALTER TABLE content_index DROP COLUMN origin, DROP COLUMN release, DROP COLUMN language,"
               " DROP COLUMN providers")
