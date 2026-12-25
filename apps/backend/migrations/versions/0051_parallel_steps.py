"""Mission 44 lane runtime (beyond RC4; sandbox, pre-T00). Additive.

``brain_execution_events.kind`` also accepts ``step_started``: steps of one run may now run at the same time, so the
start of each step is recorded, not derived from the end of the step before it.

Downgrade: the earlier list of kinds is enforced again for new rows; stored rows are kept (append-only table).

Revision ID: 0051_parallel_steps
Revises: 0049_provider_selection
"""

from alembic import op

revision = "0051_parallel_steps"
down_revision = "0049_provider_selection"
branch_labels = None
depends_on = None

KINDS = "'transition','routing','policy','step','handoff','memory','approval'"
TABLE, NAME = "brain_execution_events", "brain_execution_events_kind_check"


def upgrade() -> None:
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT {NAME}")
    op.execute(f"ALTER TABLE {TABLE} ADD CONSTRAINT {NAME} CHECK (kind IN ({KINDS},'step_started'))")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT {NAME}")
    op.execute(f"ALTER TABLE {TABLE} ADD CONSTRAINT {NAME} CHECK (kind IN ({KINDS})) NOT VALID")
