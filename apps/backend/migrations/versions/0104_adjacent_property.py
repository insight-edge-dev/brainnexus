"""Mission 45 (TR01-01; sandbox, pre-T00): a third kind of property. Additive.

``properties.kind`` may also be ``adjacent``: a page of its own about a subject next to the one of the brand, beside ``branded`` and ``generic``.
No row is changed.

Downgrade: refused while such a property exists (nothing of a client is changed into something else).

Revision ID: 0104_adjacent_property
Revises: 0114_channel_promise
"""

from alembic import op

revision = "0104_adjacent_property"
down_revision = "0114_channel_promise"
branch_labels = None
depends_on = None


def _kinds(names: str) -> None:
    op.execute(f"ALTER TABLE properties DROP CONSTRAINT properties_kind_check, ADD CONSTRAINT properties_kind_check CHECK (kind IN ({names}))")


def upgrade() -> None:
    _kinds("'branded', 'generic', 'adjacent'")


def downgrade() -> None:
    op.execute("ALTER TABLE properties NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM properties WHERE kind = 'adjacent') THEN RAISE EXCEPTION 'ADJACENT_PROPERTIES_PRESENT: 0104 cannot be"
               " downgraded while a page about a neighbouring subject exists'; END IF; END $$")
    op.execute("ALTER TABLE properties FORCE ROW LEVEL SECURITY")
    _kinds("'branded', 'generic'")
