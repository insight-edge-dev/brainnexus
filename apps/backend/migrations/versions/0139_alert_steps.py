"""Mission 48 (B-21, PROPOSED; T28/T42): a second person hears of an alert that nobody has answered.

``guardian_receivers``   ``step`` 1 gets every notice at once, as before. ``step`` 2 gets it only when nobody has said that they have seen the alert,
                         ``after_minutes`` after its first notice. What stands there today is step 1 and stays exactly as it is.
``guardian_deliveries``  ``step``: as which step the message went out. Append-only, as before.

No receiver is added or switched on, and nothing is sent by this migration.

Downgrade: refused while a receiver of the second step is on record: the older program would send it every alert at once (nothing is deleted).

Revision ID: 0139_alert_steps
Revises: 0135_release_roles
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0139_alert_steps"
down_revision = "0135_release_roles"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role


def upgrade() -> None:
    op.execute("ALTER TABLE guardian_receivers ADD COLUMN step smallint NOT NULL DEFAULT 1 CHECK (step IN (1, 2)),"
               " ADD COLUMN after_minutes integer NULL CHECK (after_minutes BETWEEN 5 AND 1440),"
               " ADD CONSTRAINT guardian_receivers_second_waits CHECK ((step = 2) = (after_minutes IS NOT NULL))")
    op.execute(f"GRANT UPDATE (after_minutes) ON guardian_receivers TO {APP_ROLE}")
    op.execute("ALTER TABLE guardian_deliveries ADD COLUMN step smallint NOT NULL DEFAULT 1 CHECK (step IN (1, 2))")
    op.execute("CREATE INDEX guardian_deliveries_alert ON guardian_deliveries (tenant_id, alert_id, receiver_id) WHERE alert_id IS NOT NULL")


def downgrade() -> None:
    op.execute("ALTER TABLE guardian_receivers NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM guardian_receivers WHERE step = 2) THEN RAISE EXCEPTION 'ALERT_STEPS_PRESENT: 0139 cannot be"
               " downgraded while a receiver of the second step is on record (nothing is deleted)'; END IF; END $$")
    op.execute("ALTER TABLE guardian_receivers FORCE ROW LEVEL SECURITY")
    op.execute("DROP INDEX guardian_deliveries_alert")
    op.execute("ALTER TABLE guardian_deliveries DROP COLUMN step")
    op.execute("ALTER TABLE guardian_receivers DROP CONSTRAINT guardian_receivers_second_waits, DROP COLUMN after_minutes, DROP COLUMN step")
