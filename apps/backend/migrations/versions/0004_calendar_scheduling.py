"""Content calendar, channel posting configuration and W14 scheduling preparation (sandbox, pre-T00).

* ``channel_schedule_config``: per-channel posting frequency, local slots and IANA timezone.
* ``content_calendar_entries``: planned items (W05 proposals or manual), their draft/approval status
  and links to the Central Brain executions that produced them (traceability). One active entry per
  channel slot and one active entry per (channel, topic) are enforced by partial unique indexes.
* ``schedule_intents``: W14 *prepared* schedules. ``publish_state`` is pinned to NOT_PUBLISHED by a
  CHECK constraint: the sandbox cannot record a prepared schedule as published. One PREPARED intent per
  entry and per (channel, instant).
* ``calendar_events``: append-only trail of every calendar/schedule change (plus HMAC audit_log rows).
* ``brain_executions.status`` gains PREPARED (W14 terminal state; not a publication).

Revision ID: 0004_calendar_scheduling
Revises: 0003_central_brain
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0004_calendar_scheduling"
down_revision = "0003_central_brain"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
ACTIVE = "status NOT IN ('CANCELLED','DISCARDED','REJECTED')"

DDL = rf"""
CREATE TABLE channel_schedule_config (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  channel_id text NOT NULL,
  platform text NOT NULL CHECK (platform IN ('whatsapp','youtube')),
  timezone text NOT NULL,
  posts_per_week integer NOT NULL CHECK (posts_per_week BETWEEN 0 AND 21),
  slots text[] NOT NULL,
  min_gap_minutes integer NOT NULL DEFAULT 60 CHECK (min_gap_minutes BETWEEN 0 AND 1440),
  updated_by text NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, brand_id, channel_id)
);
CREATE TABLE content_calendar_entries (
  entry_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  property_id text NULL,
  channel_id text NOT NULL,
  platform text NOT NULL CHECK (platform IN ('whatsapp','youtube')),
  planned_date date NOT NULL,
  slot_local text NOT NULL CHECK (slot_local ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'),
  timezone text NOT NULL,
  topic text NOT NULL,
  topic_key text NOT NULL,
  angle text NULL,
  category text NOT NULL,
  format text NOT NULL,
  priority integer NOT NULL CHECK (priority BETWEEN 1 AND 5),
  financial boolean NOT NULL DEFAULT false,
  trend_origin boolean NOT NULL DEFAULT false,
  knowledge_item_ids text[] NOT NULL DEFAULT '{{}}',
  knowledge_tags text[] NOT NULL DEFAULT '{{}}',
  status text NOT NULL CHECK (status IN ('PROPOSED','PLANNED','DRAFTING','AWAITING_APPROVAL','APPROVED','REJECTED',
                                         'SCHEDULE_PREPARED','CANCELLED','DISCARDED')),
  source text NOT NULL CHECK (source IN ('W05','manual')),
  source_execution_id uuid NULL,
  decision_sha256 text NULL,
  plan_approval_id uuid NULL,
  content_execution_id uuid NULL,
  approval_id uuid NULL,
  schedule_execution_id uuid NULL,
  last_error text NULL,
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  created_by text NOT NULL,
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX calendar_slot_active_uq ON content_calendar_entries (tenant_id, channel_id, planned_date, slot_local)
  WHERE {ACTIVE};
CREATE UNIQUE INDEX calendar_topic_active_uq ON content_calendar_entries (tenant_id, channel_id, topic_key)
  WHERE {ACTIVE};
CREATE INDEX calendar_scope_idx ON content_calendar_entries (tenant_id, brand_id, planned_date);
CREATE TABLE schedule_intents (
  intent_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  entry_id uuid NOT NULL REFERENCES content_calendar_entries(entry_id),
  channel_id text NOT NULL,
  platform text NOT NULL CHECK (platform IN ('whatsapp','youtube')),
  approval_id uuid NOT NULL,
  asset_sha256 text NOT NULL CHECK (asset_sha256 ~ '^[0-9a-f]{{64}}$'),
  scheduled_at timestamptz NOT NULL,
  timezone text NOT NULL,
  local_time text NOT NULL,
  idempotency_key text NOT NULL,
  state text NOT NULL CHECK (state IN ('PREPARED','CANCELLED','SUPERSEDED')),
  publish_state text NOT NULL DEFAULT 'NOT_PUBLISHED' CHECK (publish_state = 'NOT_PUBLISHED'),
  manual_only boolean NOT NULL DEFAULT false,
  retry_plan jsonb NOT NULL,
  preflight jsonb NOT NULL,
  execution_id uuid NULL,
  cancel_reason text NULL,
  created_by text NOT NULL,
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, idempotency_key)
);
CREATE UNIQUE INDEX schedule_slot_prepared_uq ON schedule_intents (tenant_id, channel_id, scheduled_at)
  WHERE state = 'PREPARED';
CREATE UNIQUE INDEX schedule_entry_prepared_uq ON schedule_intents (tenant_id, entry_id) WHERE state = 'PREPARED';
CREATE TABLE calendar_events (
  event_id bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  brand_id text NOT NULL,
  entry_id uuid NULL,
  intent_id uuid NULL,
  kind text NOT NULL,
  from_status text NULL,
  to_status text NULL,
  actor_id text NOT NULL,
  payload jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX calendar_events_entry_idx ON calendar_events (tenant_id, entry_id, event_id);
CREATE TRIGGER calendar_events_append_only BEFORE UPDATE OR DELETE ON calendar_events
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER calendar_events_no_truncate BEFORE TRUNCATE ON calendar_events
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

ALTER TABLE brain_executions DROP CONSTRAINT brain_executions_status_check;
ALTER TABLE brain_executions ADD CONSTRAINT brain_executions_status_check
  CHECK (status IN ('RECEIVED','PLANNED','RUNNING','AWAITING_APPROVAL','PREPARED','HELD','DENIED','FAILED',
                    'CANCELLED'));
"""

TABLES = ("channel_schedule_config", "content_calendar_entries", "schedule_intents", "calendar_events")


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
    for t in ("channel_schedule_config", "content_calendar_entries", "schedule_intents"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {t} TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON calendar_events TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("ALTER TABLE brain_executions DROP CONSTRAINT brain_executions_status_check")
    op.execute("ALTER TABLE brain_executions ADD CONSTRAINT brain_executions_status_check CHECK (status IN"
               " ('RECEIVED','PLANNED','RUNNING','AWAITING_APPROVAL','HELD','DENIED','FAILED','CANCELLED'))")
    for t in ("calendar_events", "schedule_intents", "content_calendar_entries", "channel_schedule_config"):
        op.execute(f"DROP TABLE IF EXISTS {t}")
