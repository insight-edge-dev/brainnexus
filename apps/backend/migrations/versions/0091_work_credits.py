"""Mission 45 (tasks T34 to T36; PROPOSED, sandbox, pre-T00): credits of work outside a finished piece. Additive.

``credit_reservations`` can hold the credits of real media and media jobs that no piece has paid for (``work_kind`` 'generation' and
'media_job') and says which unit was held, how many and at which price, so that what was really made is used and the rest comes back.
``parent_reservation_id`` names the hold of the piece that extra work belongs to: same client, same wallet, same brand, and itself no
extra work. The prices need no table: they are part of the versions of the credit price, which a second person approves (0089).

Downgrade: refused while such a hold exists (its credits would lose their meaning).

Revision ID: 0091_work_credits
Revises: 0088_prompt_trials_and_calendars
"""

from alembic import op

revision = "0091_work_credits"
down_revision = "0088_prompt_trials_and_calendars"
branch_labels = None
depends_on = None

T = "credit_reservations"
DDL = f"""
ALTER TABLE {T} ADD COLUMN parent_reservation_id uuid NULL REFERENCES {T}(reservation_id),
  ADD COLUMN unit text NULL CHECK (length(unit) BETWEEN 1 AND 40),
  ADD COLUMN quantity bigint NULL CHECK (quantity >= 1),
  ADD COLUMN unit_microcredits bigint NULL CHECK (unit_microcredits >= 1),
  DROP CONSTRAINT {T}_work_kind_check,
  ADD CONSTRAINT {T}_work_kind_check CHECK (work_kind IN ('automation_run', 'production_run', 'generation', 'media_job')),
  ADD CONSTRAINT {T}_units CHECK (CASE WHEN work_kind IN ('generation', 'media_job')
    THEN unit IS NOT NULL AND quantity IS NOT NULL AND unit_microcredits IS NOT NULL AND amount_microcredits = quantity * unit_microcredits
    ELSE unit IS NULL AND quantity IS NULL AND unit_microcredits IS NULL AND parent_reservation_id IS NULL END);
CREATE INDEX {T}_parent ON {T} (parent_reservation_id) WHERE parent_reservation_id IS NOT NULL;
CREATE FUNCTION credit_reservations_parent() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  PERFORM 1 FROM {T} p WHERE p.reservation_id = NEW.parent_reservation_id AND p.tenant_id = NEW.tenant_id AND p.wallet_id = NEW.wallet_id
     AND p.used_by_brand_id = NEW.used_by_brand_id AND p.parent_reservation_id IS NULL AND p.state <> 'RELEASED';
  IF NOT FOUND THEN
    RAISE EXCEPTION 'CREDIT_PARENT: extra work names the open or used hold of a piece of the same brand';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER credit_reservations_parent BEFORE INSERT ON {T} FOR EACH ROW WHEN (NEW.parent_reservation_id IS NOT NULL)
  EXECUTE FUNCTION credit_reservations_parent();
"""


def upgrade() -> None:
    op.execute(DDL)


def downgrade() -> None:
    op.execute(f"ALTER TABLE {T} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute(f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {T} WHERE unit IS NOT NULL) THEN RAISE EXCEPTION 'WORK_CREDITS_PRESENT: 0091 cannot be"
               " downgraded while such holds exist (nothing is deleted)'; END IF; END $$")
    op.execute(f"ALTER TABLE {T} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP TRIGGER credit_reservations_parent ON {T}; DROP FUNCTION credit_reservations_parent(); DROP INDEX {T}_parent;"
               f" ALTER TABLE {T} DROP CONSTRAINT {T}_units, DROP CONSTRAINT {T}_work_kind_check,"
               " DROP COLUMN parent_reservation_id, DROP COLUMN unit, DROP COLUMN quantity, DROP COLUMN unit_microcredits,"
               f" ADD CONSTRAINT {T}_work_kind_check CHECK (work_kind IN ('automation_run', 'production_run'))")
