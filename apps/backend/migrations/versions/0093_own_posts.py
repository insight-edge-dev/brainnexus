"""Mission 45 lane CONTENT (C098, C099; sandbox, pre-T00): a post of its own. Additive.

A weekly overview of published pieces and a question to the audience are made for a channel and are no version of one piece. They
use ``native_versions`` (numbered revisions, own passport, own approval). Such a row says so itself: its content id is its own id,
its format is one of the two, and only then the source run and its hash are empty. Every other row still names its source.

Downgrade: refused while a post of its own exists.

Revision ID: 0093_own_posts
Revises: 0103_interface_messages
"""

from alembic import op

revision = "0093_own_posts"
down_revision = "0103_interface_messages"
branch_labels = None
depends_on = None

ITEM = "'^(pr|ar)-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'"


def upgrade() -> None:
    op.execute("ALTER TABLE native_versions DROP CONSTRAINT native_versions_content_id_check")
    op.execute("ALTER TABLE native_versions ALTER COLUMN source_run_id DROP NOT NULL, ALTER COLUMN source_sha256 DROP NOT NULL")
    op.execute(f"""ALTER TABLE native_versions ADD CONSTRAINT native_versions_source CHECK (
      source_run_id IS NOT NULL AND source_sha256 IS NOT NULL AND content_id ~ {ITEM} AND format <> 'roundup'
      OR source_run_id IS NULL AND source_sha256 IS NULL AND content_id = 'nv-' || native_id::text AND content_version = 1
         AND format IN ('roundup', 'poll'))""")


def downgrade() -> None:
    op.execute("ALTER TABLE native_versions NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM native_versions WHERE source_run_id IS NULL) THEN
        RAISE EXCEPTION 'OWN_POSTS_PRESENT: posts of their own exist; nothing is deleted';
      END IF;
    END $$""")
    op.execute("ALTER TABLE native_versions DROP CONSTRAINT native_versions_source")
    op.execute("ALTER TABLE native_versions ALTER COLUMN source_run_id SET NOT NULL, ALTER COLUMN source_sha256 SET NOT NULL")
    op.execute(f"ALTER TABLE native_versions ADD CONSTRAINT native_versions_content_id_check CHECK (content_id ~ {ITEM})")
    op.execute("ALTER TABLE native_versions FORCE ROW LEVEL SECURITY")
