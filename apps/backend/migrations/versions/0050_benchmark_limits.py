"""Mission 44 (operator OP-16, beyond RC4; sandbox, pre-T00): a billing approval may allow up to 15,000,000 microcredits.

``provider_activation_records`` (0019) refused any billing approval above 5,000,000 microcredits (USD 5). The owner's
planning ceilings for the content benchmark are USD 15 for each provider, so the same CHECK now allows 15,000,000. It
approves nothing: a named, independent billing approver still records every limit, and each other rule of the table
(human only, seven days at most, limits inside each other) is written again unchanged.

Downgrade: refused while a record above the old ceiling exists (records are append-only, nothing is deleted).

Revision ID: 0050_benchmark_limits
Revises: 0049_provider_selection
"""

from alembic import op

revision = "0050_benchmark_limits"
down_revision = "0049_provider_selection"
branch_labels = None
depends_on = None

TABLE = "provider_activation_records"
NAME = f"{TABLE}_billing_limits"


def _replace(maximum: int) -> None:
    """The CHECK of 0019 has a generated name: found by its text, and exactly one must match."""
    op.execute(f"""
DO $$
DECLARE names text[];
BEGIN
  SELECT array_agg(conname) INTO names FROM pg_constraint
   WHERE conrelid = '{TABLE}'::regclass AND contype = 'c'
     AND pg_get_constraintdef(oid) LIKE '%BILLING_APPROVE%' AND pg_get_constraintdef(oid) LIKE '%max_microcredits <=%';
  IF names IS NULL OR array_length(names, 1) <> 1 THEN
    RAISE EXCEPTION '{TABLE}: expected one billing limit check, found %', coalesce(array_length(names, 1), 0);
  END IF;
  EXECUTE format('ALTER TABLE {TABLE} DROP CONSTRAINT %I', names[1]);
END $$""")
    op.execute(f"""
ALTER TABLE {TABLE} ADD CONSTRAINT {NAME} CHECK (kind <> 'BILLING_APPROVE' OR (
  max_microcredits IS NOT NULL AND max_microcredits <= {maximum}
  AND per_request_max_microcredits IS NOT NULL AND per_run_max_microcredits IS NOT NULL
  AND daily_max_microcredits IS NOT NULL AND usd_per_microcredit IS NOT NULL
  AND per_request_max_microcredits <= per_run_max_microcredits
  AND per_run_max_microcredits <= max_microcredits AND daily_max_microcredits <= max_microcredits
  AND operator_actor_id IS NOT NULL))""")


def upgrade() -> None:
    _replace(15_000_000)


def downgrade() -> None:
    op.execute(f"""
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM {TABLE} WHERE kind = 'BILLING_APPROVE' AND max_microcredits > 5000000) THEN
    RAISE EXCEPTION 'downgrade refused: a billing approval above 5,000,000 microcredits is recorded';
  END IF;
END $$""")
    _replace(5_000_000)
