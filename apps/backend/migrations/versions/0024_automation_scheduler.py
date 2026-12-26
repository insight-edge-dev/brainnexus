"""Mission 38 lane A (2026-12-22): durable Temporal automation scheduler (sandbox, pre-T00; PROPOSED beyond RC4).

* ``automation_schedules`` +
    - ``kind`` also allows ``sandbox_interval`` (30/60 s test cadence). It is refused in deployed environments by
      deterministic code, and the row is pinned ``synthetic = true`` by CHECK (it can never become a production
      schedule; ``production_enabled`` stays pinned false for every row).
    - ``overlap_policy`` (``skip | buffer_one | cancel_other``), mapped to the Temporal ScheduleOverlapPolicy.
    - ``consecutive_failures`` + ``status_reason``: after N consecutive failed runs the schedule is paused with a reason
      (escalation).
    - ``temporal_state`` / ``temporal_synced_at`` / ``temporal_error``: last DB -> Temporal sync result (names and
      codes only, never a credential).
* ``automation_schedule_fires`` one row per (schedule, slot, source): what happened when a slot fired (Temporal
  Schedule, API tick or manual trigger): run created and executed / queued / duplicate / skipped with a reason /
  failed, plus whether it escalated. Mutable only to record a retried activity's final outcome for the same slot.

Forced RLS tenant predicate on the new table. Reversible: downgrade drops the table and the new columns, and restores
the 0023 ``kind`` CHECK (it refuses to run while sandbox_interval rows exist rather than silently deleting them).

Revision ID: 0024_automation_scheduler
Revises: 0023_multi_client
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0024_automation_scheduler"
down_revision = "0029_platform_directory"  # re-chained centrally (Mission 38)
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"

DDL = r"""
ALTER TABLE automation_schedules DROP CONSTRAINT automation_schedules_kind_check;
ALTER TABLE automation_schedules
  ADD CONSTRAINT automation_schedules_kind_check CHECK (kind IN ('daily','weekly','interval','sandbox_interval')),
  ADD COLUMN overlap_policy text NOT NULL DEFAULT 'skip' CHECK (overlap_policy IN ('skip','buffer_one','cancel_other')),
  ADD COLUMN synthetic boolean NOT NULL DEFAULT false,
  ADD COLUMN consecutive_failures integer NOT NULL DEFAULT 0 CHECK (consecutive_failures BETWEEN 0 AND 1000),
  ADD COLUMN status_reason text NULL CHECK (status_reason IS NULL OR length(status_reason) <= 300),
  ADD COLUMN temporal_state text NOT NULL DEFAULT 'pending'
    CHECK (temporal_state IN ('pending','synced','paused','absent','error','disabled')),
  ADD COLUMN temporal_synced_at timestamptz NULL,
  ADD COLUMN temporal_error text NULL CHECK (temporal_error IS NULL OR length(temporal_error) <= 300),
  ADD CONSTRAINT automation_schedules_sandbox_synthetic CHECK (kind <> 'sandbox_interval' OR synthetic = true);

CREATE TABLE automation_schedule_fires (
  fire_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  schedule_id uuid NOT NULL REFERENCES automation_schedules(schedule_id),
  automation_id uuid NOT NULL REFERENCES automations(automation_id),
  slot timestamptz NOT NULL,
  source text NOT NULL CHECK (source IN ('temporal','api_tick','manual')),
  outcome text NOT NULL CHECK (outcome IN ('executed','queued','duplicate','skipped','failed')),
  reason text NULL CHECK (reason IS NULL OR length(reason) <= 120),
  run_id uuid NULL REFERENCES automation_runs(run_id),
  run_status text NULL,
  workflow_id text NULL CHECK (workflow_id IS NULL OR length(workflow_id) <= 255),
  attempts integer NOT NULL DEFAULT 1 CHECK (attempts BETWEEN 1 AND 100),
  escalated boolean NOT NULL DEFAULT false,
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic = true),
  detail jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, schedule_id, slot, source)
);
CREATE INDEX automation_schedule_fires_schedule ON automation_schedule_fires (tenant_id, schedule_id, slot DESC);
"""


def upgrade() -> None:
    op.execute(DDL)
    t = "automation_schedule_fires"
    op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON {t} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS automation_schedule_fires CASCADE")
    op.execute("""
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM automation_schedules WHERE kind = 'sandbox_interval') THEN
    RAISE EXCEPTION 'sandbox_interval schedules exist: archive and remove them before downgrading 0024';
  END IF;
END $$;
""")
    op.execute("ALTER TABLE automation_schedules DROP CONSTRAINT IF EXISTS automation_schedules_sandbox_synthetic,"
               " DROP CONSTRAINT IF EXISTS automation_schedules_kind_check,"
               " DROP COLUMN IF EXISTS temporal_error, DROP COLUMN IF EXISTS temporal_synced_at,"
               " DROP COLUMN IF EXISTS temporal_state, DROP COLUMN IF EXISTS status_reason,"
               " DROP COLUMN IF EXISTS consecutive_failures, DROP COLUMN IF EXISTS synthetic,"
               " DROP COLUMN IF EXISTS overlap_policy")
    op.execute("ALTER TABLE automation_schedules ADD CONSTRAINT automation_schedules_kind_check"
               " CHECK (kind IN ('daily','weekly','interval'))")
