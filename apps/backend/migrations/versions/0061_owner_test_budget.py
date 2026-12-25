"""Mission 44 (operator OP-11/OP-13, beyond RC4; sandbox, pre-T00): the database wall follows the owner's test budget.

The owner's written budget of 2026-12-26 is USD 10 for each provider. 0050 still allowed USD 15 for each and USD 45 together.
The same rules now stop at 10,000,000 and 40,000,000 microcredits: the CHECK on a development authorization, the CHECK on
a billing approval of 0019 and ``development_problems``, which every order passes. Nothing else changes: the texts of the
rules are read from the database, only the figures are replaced, and a rule that is not found stops the migration.

A recorded limit above USD 10 stays in the history as it was given (``NOT VALID`` checks new rows only); the function never
lets an order use more than the new limit, whatever such a record says.
"""

from __future__ import annotations

from alembic import op

revision = "0061_owner_test_budget"
down_revision = "0056_speech_models_and_credits"
branch_labels = None
depends_on = None

OLD, NEW = ("15000000", "45000000"), ("10000000", "40000000")
CHECKS = (("development_authorizations", "development_authorizations_limits"),
          ("provider_activation_records", "provider_activation_records_billing_limits"))


def _move(was: tuple[str, str], now: tuple[str, str], valid: str) -> None:
    for table, name in CHECKS:
        op.execute(f"""
DO $do$
DECLARE d text;
BEGIN
  SELECT pg_get_constraintdef(oid) INTO d FROM pg_constraint WHERE conrelid = '{table}'::regclass AND conname = '{name}';
  IF d IS NULL OR position('{was[0]}' in d) = 0 THEN RAISE EXCEPTION '{name}: the limit {was[0]} was not found'; END IF;
  EXECUTE 'ALTER TABLE {table} DROP CONSTRAINT {name}';
  EXECUTE 'ALTER TABLE {table} ADD CONSTRAINT {name} ' || replace(replace(d, '{was[0]}', '{now[0]}'), ' NOT VALID', '')
          || '{valid}';
END $do$""")
    op.execute(f"""
DO $do$
DECLARE d text := pg_get_functiondef('development_problems(bigint,bigint,text,bigint)'::regprocedure);
BEGIN
  IF position('{was[0]}' in d) = 0 OR position('{was[1]}' in d) = 0 THEN
    RAISE EXCEPTION 'development_problems: the limits {was[0]} and {was[1]} were not found'; END IF;
  EXECUTE replace(replace(d, '{was[0]}', '{now[0]}'), '{was[1]}', '{now[1]}');
END $do$""")


def upgrade() -> None:
    _move(OLD, NEW, " NOT VALID")


def downgrade() -> None:
    _move(NEW, OLD, "")
