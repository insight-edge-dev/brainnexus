"""Mission 45 lane PUBLISHING (C096; sandbox, pre-T00): the update of a day is a post of its own. Additive.

It joins several approved news items of one day and is no version of one piece, like the overview of a week (0093). Only the rule that
says which rows have no source run gets one more format; an ordinary version can carry it no more than the overview.

Downgrade: refused while such an update exists.

Revision ID: 0120_day_digest
Revises: 0119_event_keeping
"""

from alembic import op

revision = "0120_day_digest"
down_revision = "0119_event_keeping"
branch_labels = None
depends_on = None

ITEM = "'^(pr|ar)-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'"


def _rule(joined: str) -> None:
    op.execute("ALTER TABLE native_versions DROP CONSTRAINT native_versions_source")
    op.execute(f"""ALTER TABLE native_versions ADD CONSTRAINT native_versions_source CHECK (
      source_run_id IS NOT NULL AND source_sha256 IS NOT NULL AND content_id ~ {ITEM} AND format NOT IN ({joined})
      OR source_run_id IS NULL AND source_sha256 IS NULL AND content_id = 'nv-' || native_id::text AND content_version = 1
         AND format IN ({joined}, 'poll'))""")


def upgrade() -> None:
    _rule("'roundup', 'digest'")


def downgrade() -> None:
    op.execute("ALTER TABLE native_versions NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM native_versions WHERE format = 'digest') THEN
        RAISE EXCEPTION 'DAY_DIGESTS_PRESENT: updates of a day exist; nothing is deleted';
      END IF;
    END $$""")
    _rule("'roundup'")
    op.execute("ALTER TABLE native_versions FORCE ROW LEVEL SECURITY")
