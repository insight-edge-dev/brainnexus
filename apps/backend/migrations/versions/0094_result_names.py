"""Plain names of our own for what visits brought (Mission 46). Names only: no row, rule or right changes.

* ``callback_accounts`` -> ``measured_accounts`` (which brand an account of a provider belongs to)
* ``conversion_events`` -> ``visit_events`` (the clicks, qualified visits, results and taking-backs of a visit)
* in these two and in ``unknown_results``: ``provider_account`` -> ``account_name``, ``provider_event`` -> ``report_key``,
  ``reverses`` -> ``takes_back``, ``consent_ref`` -> ``consent_entry``

Constraints, indexes, triggers and policies follow with the same words, and so do the two lines in ``privacy_rules``. PostgreSQL keeps
the walls (forced RLS), the policies, the triggers and the grants on a renamed table. The kinds of the registry (``callback_source``)
and the fields of its entries stay: those entries are hashed and never changed.

Downgrade: always possible, the old names come back.

Revision ID: 0094_result_names
Revises: 0092_publishing_rows
"""

from alembic import op
from sqlalchemy import text

revision = "0094_result_names"
down_revision = "0092_publishing_rows"
branch_labels = None
depends_on = None

TABLES = (("callback_accounts", "measured_accounts"), ("conversion_events", "visit_events"), ("unknown_results", "unknown_results"))
COLUMNS = (("provider_account", "account_name"), ("provider_event", "report_key"), ("reverses", "takes_back"), ("consent_ref", "consent_entry"))
# what carries a name of its own beside a table; the index of a constraint is renamed with the constraint
PARTS = (
    ("SELECT conname FROM pg_constraint WHERE conrelid = to_regclass(:t)", "ALTER TABLE {t} RENAME CONSTRAINT {a} TO {b}"),
    ("SELECT i.relname FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid WHERE x.indrelid = to_regclass(:t) AND NOT EXISTS"
     " (SELECT 1 FROM pg_constraint c WHERE c.conindid = x.indexrelid AND c.conrelid = x.indrelid)", "ALTER INDEX {a} RENAME TO {b}"),
    ("SELECT tgname FROM pg_trigger WHERE tgrelid = to_regclass(:t) AND NOT tgisinternal", "ALTER TRIGGER {a} ON {t} RENAME TO {b}"),
    ("SELECT polname FROM pg_policy WHERE polrelid = to_regclass(:t)", "ALTER POLICY {a} ON {t} RENAME TO {b}"),
)


def _rename(tables: tuple[tuple[str, str], ...], columns: tuple[tuple[str, str], ...]) -> None:
    bind = op.get_bind()
    for old, new in tables:
        if old != new:
            op.execute(f"ALTER TABLE {old} RENAME TO {new}")
        there = set(bind.execute(text("SELECT attname FROM pg_attribute WHERE attrelid = to_regclass(:t) AND attnum > 0 AND NOT attisdropped"),
                                 {"t": new}).scalars())
        for a, b in columns:
            if a in there:
                op.execute(f"ALTER TABLE {new} RENAME COLUMN {a} TO {b}")
        for find, change in PARTS:
            for name in bind.execute(text(find), {"t": new}).scalars().all():
                if not name.startswith(f"{old}_"):  # a name that is the same on every table, such as access_scope
                    continue
                rest = name[len(old):]
                for a, b in columns:
                    rest = rest.replace(a, b)
                if new + rest != name:
                    op.execute(change.format(t=new, a=name, b=new + rest))
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")  # as in 0081: only a migration writes there
    for old, new in tables:
        if old != new:
            op.execute(f"UPDATE privacy_rules SET table_name = '{new}' WHERE table_name = '{old}'")
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    _rename(TABLES, COLUMNS)


def downgrade() -> None:
    _rename(tuple((b, a) for a, b in TABLES), tuple((b, a) for a, b in COLUMNS))
