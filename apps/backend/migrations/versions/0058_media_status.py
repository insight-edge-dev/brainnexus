"""Origin and release in the search index of the Content Command Center (Mission 44, owner requirement of 2026-12-26; beyond
RC4; sandbox, pre-T00).

``content_index`` gets ``origin`` and ``release`` as ``media.media_status`` derives them, so the list can be filtered by both
and the home pages can say how many pieces are test fixtures. Both columns are derived like the rest of the index: every
known piece is queued once to be computed again, nothing authoritative changes, and a downgrade only drops the columns.

Revision ID: 0058_media_status
Revises: 0056_speech_models_and_credits
"""

from alembic import op

revision = "0058_media_status"
down_revision = "0056_speech_models_and_credits"  # 0057 is another branch: set it here when both are merged
branch_labels = None
depends_on = None

FORCED = ("brain_executions", "automation_runs", "content_index_dirty")


def _queue() -> None:
    for t in FORCED:  # the owner role reads no client under forced row security
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute("INSERT INTO content_index_dirty (tenant_id, kind, ref) SELECT tenant_id, 'automation_run', run_id::text"
               " FROM automation_runs ORDER BY created_at")
    op.execute("INSERT INTO content_index_dirty (tenant_id, kind, ref) SELECT tenant_id, 'run', execution_id::text"
               " FROM brain_executions WHERE objective->>'kind' = 'production_run_b9c' ORDER BY created_at")
    for t in FORCED:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute("ALTER TABLE content_index"
               " ADD COLUMN origin text NULL CHECK (origin IN ('TEST_FIXTURE', 'REAL_AI_GENERATED', 'OWN_RENDER', 'UPLOADED',"
               " 'UNKNOWN')),"
               " ADD COLUMN release text NULL CHECK (release IN ('NOT_APPROVED', 'APPROVED_FOR_PUBLICATION'))")
    op.execute("CREATE INDEX content_index_origin_idx ON content_index (tenant_id, origin, updated_at DESC)")
    _queue()


def downgrade() -> None:
    op.execute("DROP INDEX content_index_origin_idx")
    op.execute("ALTER TABLE content_index DROP COLUMN origin, DROP COLUMN release")
