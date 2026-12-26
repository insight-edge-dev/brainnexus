"""Home lane B (2026-12-21): durable presenter/avatar video jobs and webhook deduplication (sandbox, pre-T00).

* ``video_jobs``            one row per logical presenter render (idempotency key = tenant, brand, script hash,
                            avatar, voice, settings). Deterministic state machine (media/video_jobs.py):
                            PREPARED -> SUBMITTED -> PROCESSING -> COMPLETED | FAILED | CANCELLED | UNCERTAIN, plus
                            REFUSED (gateway refused before any send; re-claimable with the same key) and HELD
                            (consent missing/expired, including mid-flight). ``rights_status`` is pinned UNKNOWN and
                            ``publish_status`` is pinned BLOCKED: clearing either needs a later reviewed migration.
* ``video_job_events``      append-only history of every state transition (actor, cause).
* ``video_webhook_events``  append-only, durable dedup of signed provider webhook deliveries (UNIQUE event id per
                            tenant + provider). Unsigned/invalid deliveries are never stored here (audit_log only).

Forced RLS tenant predicate on every table; append-only tables get SELECT, INSERT only plus mutation triggers.
Reversible: downgrade drops the three tables (no other table is touched).

Revision ID: 0022_video_jobs
Revises: 0021_platform_connectors
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0022_video_jobs"
down_revision = "0021_platform_connectors"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
STATES = "'PREPARED','SUBMITTED','PROCESSING','COMPLETED','FAILED','CANCELLED','UNCERTAIN','REFUSED','HELD'"

DDL = rf"""
CREATE TABLE video_jobs (
  job_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  provider_id text NOT NULL CHECK (provider_id ~ '^[a-z][a-z0-9_-]{{0,63}}$'),
  idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 8 AND 255),
  attempt integer NOT NULL DEFAULT 1 CHECK (attempt BETWEEN 1 AND 20),
  state text NOT NULL CHECK (state IN ({STATES})),
  provider_video_id text CHECK (provider_video_id IS NULL OR provider_video_id ~ '^[A-Za-z0-9_-]{{1,128}}$'),
  task_id text NOT NULL CHECK (length(task_id) BETWEEN 1 AND 64),
  workflow_id text CHECK (workflow_id IS NULL OR workflow_id IN ('W08','W09')),
  run_id text CHECK (run_id IS NULL OR length(run_id) <= 128),
  correlation_id text NOT NULL CHECK (length(correlation_id) <= 128),
  spec_sha256 text NOT NULL CHECK (spec_sha256 ~ '^[0-9a-f]{{64}}$'),
  script_sha256 text NOT NULL CHECK (script_sha256 ~ '^[0-9a-f]{{64}}$'),
  script_chars integer NOT NULL CHECK (script_chars BETWEEN 1 AND 5000),
  avatar_id text NOT NULL CHECK (avatar_id ~ '^[A-Za-z0-9_-]{{1,128}}$'),
  voice_id text NOT NULL CHECK (voice_id ~ '^[A-Za-z0-9_-]{{1,128}}$'),
  settings jsonb NOT NULL CHECK (jsonb_typeof(settings) = 'object'),
  bound_seconds integer NOT NULL CHECK (bound_seconds BETWEEN 1 AND 1800),
  cost_bound_microcredits bigint CHECK (cost_bound_microcredits IS NULL OR cost_bound_microcredits >= 0),
  consent_ref text CHECK (consent_ref IS NULL OR length(consent_ref) <= 200),
  consent_expires_on date,
  gateway_reason text CHECK (gateway_reason IS NULL OR length(gateway_reason) <= 200),
  failure_code text CHECK (failure_code IS NULL OR length(failure_code) <= 200),
  hold_reason text CHECK (hold_reason IS NULL OR length(hold_reason) <= 300),
  asset_sha256 text CHECK (asset_sha256 IS NULL OR asset_sha256 ~ '^[0-9a-f]{{64}}$'),
  thumbnail_sha256 text CHECK (thumbnail_sha256 IS NULL OR thumbnail_sha256 ~ '^[0-9a-f]{{64}}$'),
  captions_sha256 text CHECK (captions_sha256 IS NULL OR captions_sha256 ~ '^[0-9a-f]{{64}}$'),
  duration_ms integer CHECK (duration_ms IS NULL OR duration_ms >= 0),
  warnings jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(warnings) = 'array'),
  rights_status text NOT NULL DEFAULT 'UNKNOWN' CHECK (rights_status = 'UNKNOWN'),
  publish_status text NOT NULL DEFAULT 'BLOCKED' CHECK (publish_status = 'BLOCKED'),
  cancel_requested_at timestamptz,
  reconcile_requested_at timestamptz,
  last_signal text CHECK (last_signal IS NULL OR last_signal IN ('success','fail')),
  status_reads integer NOT NULL DEFAULT 0 CHECK (status_reads >= 0),
  synthetic boolean NOT NULL,
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 120),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  completed_at timestamptz,
  UNIQUE (tenant_id, idempotency_key),
  CHECK (state <> 'COMPLETED' OR asset_sha256 IS NOT NULL),
  CHECK (state NOT IN ('SUBMITTED','PROCESSING') OR provider_video_id IS NOT NULL OR synthetic)
);
CREATE UNIQUE INDEX video_jobs_provider_video ON video_jobs (tenant_id, provider_id, provider_video_id)
  WHERE provider_video_id IS NOT NULL;
CREATE INDEX video_jobs_brand_state ON video_jobs (tenant_id, brand_id, state, created_at);

CREATE TABLE video_job_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  job_id uuid NOT NULL REFERENCES video_jobs(job_id),
  from_state text CHECK (from_state IS NULL OR from_state IN ({STATES})),
  to_state text NOT NULL CHECK (to_state IN ({STATES})),
  cause text NOT NULL CHECK (length(cause) BETWEEN 1 AND 300),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 120),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX video_job_events_job ON video_job_events (tenant_id, job_id, seq);

CREATE TABLE video_webhook_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  provider_id text NOT NULL CHECK (provider_id ~ '^[a-z][a-z0-9_-]{{0,63}}$'),
  event_id text NOT NULL CHECK (event_id ~ '^[A-Za-z0-9_.:-]{{1,128}}$'),
  event_type text NOT NULL CHECK (event_type ~ '^[A-Za-z0-9_.:-]{{1,128}}$'),
  provider_video_id text CHECK (provider_video_id IS NULL OR provider_video_id ~ '^[A-Za-z0-9_.:-]{{1,128}}$'),
  job_id uuid REFERENCES video_jobs(job_id),
  outcome text NOT NULL CHECK (outcome IN ('ACCEPTED','UNKNOWN_VIDEO','IGNORED_EVENT')),
  body_sha256 text NOT NULL CHECK (body_sha256 ~ '^[0-9a-f]{{64}}$'),
  received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, provider_id, event_id),
  CHECK ((outcome = 'ACCEPTED') = (job_id IS NOT NULL))
);
"""

TABLES = ("video_jobs", "video_job_events", "video_webhook_events")
APPEND_ONLY = ("video_job_events", "video_webhook_events")


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
    for t in APPEND_ONLY:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t}"
                   " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t}"
                   " FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
        op.execute(f"GRANT USAGE ON SEQUENCE {t}_seq_seq TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON video_jobs TO {APP_ROLE}")


def downgrade() -> None:
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {t}")
