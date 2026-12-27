"""Mission 46 (CA44-C121, PROPOSED, sandbox, pre-T00): one more kind of registry entry. Additive.

``page_look``: one person looked at a registered page on a phone: the day, the phone, the digest of what a visitor sees and whether
buttons, form and the page after sending work. An ordinary entry of ``registry_entries``: append-only, forced row security, a second person approves.

Downgrade: refused while such an entry is recorded.

Revision ID: 0113_page_looks
Revises: 0104_adjacent_property
"""

from alembic import op

revision = "0113_page_looks"
down_revision = "0104_adjacent_property"
branch_labels = None
depends_on = None

OLD = ("'consent','destination','link_rule','callback_source','journey','metric','visit_rule','made_public','next_step','discovery',"
       "'audience','origin','platform_rules','playlist'")


def _registries(kinds: str) -> None:
    op.execute("ALTER TABLE registry_entries DROP CONSTRAINT registry_entries_registry_check")
    op.execute(f"ALTER TABLE registry_entries ADD CONSTRAINT registry_entries_registry_check CHECK (registry IN ({kinds}))")


def upgrade() -> None:
    _registries(OLD + ",'page_look'")


def downgrade() -> None:
    op.execute("ALTER TABLE registry_entries NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM registry_entries WHERE registry = 'page_look') THEN
    RAISE EXCEPTION 'PAGE_LOOKS_PRESENT: 0113 cannot be downgraded while a look at a page is recorded';
  END IF;
END $$""")
    op.execute("ALTER TABLE registry_entries FORCE ROW LEVEL SECURITY")
    _registries(OLD)
