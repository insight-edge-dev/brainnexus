"""Mission 45 (C061, C095; sandbox, pre-T00): a channel profile also says what people get from the channel, how often it posts, which series it
keeps and who is behind it. Additive: four columns of ``channel_profiles``, empty for every version of before.

They are part of a version: written with it, approved with it by another person, and never changed afterwards (the guard of 0087 compares the
whole row).

Downgrade: refused while a version holds one of them.

Revision ID: 0114_channel_promise
Revises: 0111_resellers
"""

from alembic import op

revision = "0114_channel_promise"
down_revision = "0111_resellers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
ALTER TABLE channel_profiles
  ADD COLUMN promise text NULL CONSTRAINT channel_profiles_promise CHECK (length(btrim(promise)) BETWEEN 10 AND 300),
  ADD COLUMN rhythm text NULL CONSTRAINT channel_profiles_rhythm CHECK (length(btrim(rhythm)) BETWEEN 3 AND 200),
  ADD COLUMN series text[] NOT NULL DEFAULT '{}' CONSTRAINT channel_profiles_series CHECK (cardinality(series) <= 10
    AND array_position(series, NULL) IS NULL AND array_position(series, '') IS NULL),
  ADD COLUMN behind_it text NULL CONSTRAINT channel_profiles_behind_it CHECK (length(btrim(behind_it)) BETWEEN 3 AND 300)
""")


def downgrade() -> None:
    op.execute("ALTER TABLE channel_profiles NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM channel_profiles WHERE promise IS NOT NULL OR rhythm IS NOT NULL OR series <> '{}' OR behind_it IS NOT NULL) THEN
    RAISE EXCEPTION 'CHANNEL_PROMISES_PRESENT: 0114 cannot be downgraded while a profile holds a promise, a rhythm, a series or who is behind it';
  END IF;
END $$""")
    op.execute("ALTER TABLE channel_profiles FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE channel_profiles DROP COLUMN promise, DROP COLUMN rhythm, DROP COLUMN series, DROP COLUMN behind_it")
