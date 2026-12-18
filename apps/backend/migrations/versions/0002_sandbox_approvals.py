"""PROTOTYPE sandbox approval decision columns + UPDATE grant (pre-T00, ADR-0021).

Revision ID: 0002_sandbox_approvals
Revises: 0001_initial
"""

from alembic import op

revision = "0002_sandbox_approvals"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

APP_ROLE = "bn_proto_app"


def upgrade() -> None:
    op.execute("ALTER TABLE approvals ADD COLUMN approver_kind text NULL")
    op.execute("ALTER TABLE approvals ADD COLUMN decision_note text NULL")
    op.execute(f"GRANT UPDATE ON approvals TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE UPDATE ON approvals FROM {APP_ROLE}")
    op.execute("ALTER TABLE approvals DROP COLUMN IF EXISTS decision_note")
    op.execute("ALTER TABLE approvals DROP COLUMN IF EXISTS approver_kind")
