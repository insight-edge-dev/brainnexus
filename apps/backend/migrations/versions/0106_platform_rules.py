"""Mission 46 (G46-01, PROPOSED, sandbox, pre-T00): one more kind of registry entry. Additive.

``platform_rules``: one person read the official rules of a platform on one day: the address, the digest of the page and what follows in
own words. An ordinary entry of ``registry_entries``: append-only, forced row security, a second person approves.

Downgrade: refused while such an entry is recorded.

Revision ID: 0106_platform_rules
Revises: 0096_interface_keys
"""

from alembic import op

revision = "0106_platform_rules"
down_revision = "0096_interface_keys"
branch_labels = None
depends_on = None

OLD = ("'consent','destination','link_rule','callback_source','journey','metric','visit_rule','made_public','next_step','discovery',"
       "'audience','origin'")


def _registries(kinds: str) -> None:
    op.execute("ALTER TABLE registry_entries DROP CONSTRAINT registry_entries_registry_check")
    op.execute(f"ALTER TABLE registry_entries ADD CONSTRAINT registry_entries_registry_check CHECK (registry IN ({kinds}))")


def upgrade() -> None:
    _registries(OLD + ",'platform_rules'")


def downgrade() -> None:
    op.execute("ALTER TABLE registry_entries NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM registry_entries WHERE registry = 'platform_rules') THEN
    RAISE EXCEPTION 'PLATFORM_RULES_PRESENT: 0106 cannot be downgraded while a look at the rules of a platform is recorded';
  END IF;
END $$""")
    op.execute("ALTER TABLE registry_entries FORCE ROW LEVEL SECURITY")
    _registries(OLD)
