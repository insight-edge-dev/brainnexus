"""Mission 45 lane PUBLISHING (PROPOSED, sandbox, pre-T00): two more kinds of registry entries. Additive.

* ``next_step``: the purpose of a piece, what its reader can do next, the words that say it and the registered page.
* ``discovery``: one person looked for a channel at one place on one day; never a rank.

Both are ordinary entries of ``registry_entries``: append-only, forced row security, a second person approves. No table is new, so
``privacy_rules`` needs no line.

Downgrade: refused while such an entry is recorded.

Revision ID: 0092_publishing_rows
Revises: 0089_second_person
"""

from alembic import op

revision = "0092_publishing_rows"
down_revision = "0089_second_person"
branch_labels = None
depends_on = None

OLD = "'consent','destination','link_rule','callback_source','journey','metric','visit_rule','made_public'"


def _registries(kinds: str) -> None:
    op.execute("ALTER TABLE registry_entries DROP CONSTRAINT registry_entries_registry_check")
    op.execute(f"ALTER TABLE registry_entries ADD CONSTRAINT registry_entries_registry_check CHECK (registry IN ({kinds}))")


def upgrade() -> None:
    _registries(OLD + ",'next_step','discovery'")


def downgrade() -> None:
    op.execute("ALTER TABLE registry_entries NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM registry_entries WHERE registry IN ('next_step', 'discovery')) THEN
    RAISE EXCEPTION 'PUBLISHING_ROWS_PRESENT: 0092 cannot be downgraded while one of its entries is recorded';
  END IF;
END $$""")
    op.execute("ALTER TABLE registry_entries FORCE ROW LEVEL SECURITY")
    _registries(OLD)
