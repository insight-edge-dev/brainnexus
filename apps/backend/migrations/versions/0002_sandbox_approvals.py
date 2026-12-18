"""PROTOTYPE sandbox approval decision columns + UPDATE grant (pre-T00, ADR-0021).

Revision ID: 0002_sandbox_approvals
Revises: 0001_initial
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0002_sandbox_approvals"
down_revision = "0001_initial"
branch_labels = None
depends_on = None

# The target's application role (bn_sandbox_app for BN_ENV=dev, bn_proto_app for BN_ENV=test).
APP_ROLE = load_settings().db.app_role


def upgrade() -> None:
    op.execute("ALTER TABLE approvals ADD COLUMN approver_kind text NULL")
    op.execute("ALTER TABLE approvals ADD COLUMN decision_note text NULL")
    op.execute(f"GRANT UPDATE ON approvals TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE UPDATE ON approvals FROM {APP_ROLE}")
    op.execute("ALTER TABLE approvals DROP COLUMN IF EXISTS decision_note")
    op.execute("ALTER TABLE approvals DROP COLUMN IF EXISTS approver_kind")
