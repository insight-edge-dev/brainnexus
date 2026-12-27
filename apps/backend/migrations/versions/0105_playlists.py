"""Mission 45 (C059, PROPOSED, sandbox, pre-T00): the registry ``playlist``. Additive.

A playlist of published YouTube videos is an entry like the others of ``registry_entries``: one person records it, another one approves it
(the triggers of 0014), and a deletion of the client's data takes it along with the table. Nothing is created at YouTube.

Downgrade: refused while a playlist is recorded.

Revision ID: 0105_playlists
Revises: 0102_role_judgements
"""

from alembic import op

revision = "0105_playlists"
down_revision = "0102_role_judgements"
branch_labels = None
depends_on = None

OLD = ("'consent','destination','link_rule','callback_source','journey','metric','visit_rule','made_public','next_step','discovery','audience',"
       "'origin','platform_rules'")


def _registries(kinds: str) -> None:
    op.execute("ALTER TABLE registry_entries DROP CONSTRAINT registry_entries_registry_check")
    op.execute(f"ALTER TABLE registry_entries ADD CONSTRAINT registry_entries_registry_check CHECK (registry IN ({kinds}))")


def upgrade() -> None:
    _registries(OLD + ",'playlist'")


def downgrade() -> None:
    op.execute("ALTER TABLE registry_entries NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM registry_entries WHERE registry = 'playlist') THEN
    RAISE EXCEPTION 'PLAYLISTS_PRESENT: 0105 cannot be downgraded while a playlist is recorded';
  END IF;
END $$""")
    op.execute("ALTER TABLE registry_entries FORCE ROW LEVEL SECURITY")
    _registries(OLD)
