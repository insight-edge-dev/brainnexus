"""Mission 38 lane B (2026-12-22): durable media jobs for the dedicated Temporal media workers (sandbox, pre-T00).

* ``media_jobs``        one row per logical media job (video render, voiceover, subtitles, static image, carousel,
                        presenter timeline, presenter clip processing, media validation, content package). Idempotent by
                        ``UNIQUE (tenant_id, idempotency_key)``; the request fingerprint (``request_sha256``) detects a key
                        reused for a different request. Deterministic state machine (``media/media_jobs.py``):
                        QUEUED -> RUNNING -> SUCCEEDED | FAILED | CANCELLED (QUEUED -> CANCELLED / FAILED too); a FAILED
                        or CANCELLED job may be re-queued only as a new ``attempt`` (new Temporal workflow id).
                        ``publish_status`` is pinned BLOCKED and ``synthetic`` pinned true: nothing a media job produces
                        in the sandbox is publishable; clearing either needs a later reviewed migration.
* ``media_job_events``  append-only history of every state transition (actor, cause).

Forced RLS with the tenant predicate on both tables; the event table is append-only (SELECT, INSERT + mutation triggers).
Reversible: downgrade drops the two tables (no other table is touched).

Revision ID: 0025_media_jobs
Revises: 0030_revocation_propagation (re-chained centrally: 0023 -> 0029 -> 0024 -> 0030 -> 0025)
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0025_media_jobs"
down_revision = "0030_revocation_propagation"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
STATES = "'QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED'"
TYPES = ("'video_render','audio_voiceover','subtitles','image_static','carousel','presenter_timeline',"
         "'presenter_clip','media_validation','content_package'")

DDL = rf"""
CREATE TABLE media_jobs (
  job_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  job_type text NOT NULL CHECK (job_type IN ({TYPES})),
  idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 8 AND 255),
  request_sha256 text NOT NULL CHECK (request_sha256 ~ '^[0-9a-f]{{64}}$'),
  attempt integer NOT NULL DEFAULT 1 CHECK (attempt BETWEEN 1 AND 20),
  state text NOT NULL CHECK (state IN ({STATES})),
  stage text NOT NULL DEFAULT 'queued' CHECK (length(stage) BETWEEN 1 AND 40),
  progress_pct integer NOT NULL DEFAULT 0 CHECK (progress_pct BETWEEN 0 AND 100),
  workflow_id text NOT NULL CHECK (length(workflow_id) BETWEEN 1 AND 200),
  params jsonb NOT NULL CHECK (jsonb_typeof(params) = 'object'),
  output jsonb CHECK (output IS NULL OR jsonb_typeof(output) = 'object'),
  output_sha256 text CHECK (output_sha256 IS NULL OR output_sha256 ~ '^[0-9a-f]{{64}}$'),
  output_assets jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(output_assets) = 'array'),
  error_code text CHECK (error_code IS NULL OR length(error_code) <= 80),
  error_detail text CHECK (error_detail IS NULL OR length(error_detail) <= 600),
  activity_attempts integer NOT NULL DEFAULT 0 CHECK (activity_attempts BETWEEN 0 AND 100),
  worker_identity text CHECK (worker_identity IS NULL OR length(worker_identity) <= 200),
  reused_output boolean NOT NULL DEFAULT false,
  correlation_id text NOT NULL CHECK (length(correlation_id) BETWEEN 1 AND 128),
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 120),
  synthetic boolean NOT NULL DEFAULT true CHECK (synthetic),
  publish_status text NOT NULL DEFAULT 'BLOCKED' CHECK (publish_status = 'BLOCKED'),
  cancel_requested_at timestamptz,
  started_at timestamptz,
  finished_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, idempotency_key),
  CHECK (state <> 'SUCCEEDED' OR output_sha256 IS NOT NULL),
  CHECK (state NOT IN ('FAILED','CANCELLED') OR error_code IS NOT NULL),
  CHECK ((state IN ('SUCCEEDED','FAILED','CANCELLED')) = (finished_at IS NOT NULL))
);
CREATE INDEX media_jobs_brand_state ON media_jobs (tenant_id, brand_id, state, created_at);
CREATE UNIQUE INDEX media_jobs_workflow ON media_jobs (tenant_id, workflow_id);

CREATE TABLE media_job_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  job_id uuid NOT NULL REFERENCES media_jobs(job_id),
  attempt integer NOT NULL CHECK (attempt BETWEEN 1 AND 20),
  from_state text CHECK (from_state IS NULL OR from_state IN ({STATES})),
  to_state text NOT NULL CHECK (to_state IN ({STATES})),
  cause text NOT NULL CHECK (length(cause) BETWEEN 1 AND 300),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX media_job_events_job ON media_job_events (tenant_id, job_id, seq);
"""

TABLES = ("media_jobs", "media_job_events")


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
    op.execute("CREATE TRIGGER media_job_events_append_only BEFORE UPDATE OR DELETE ON media_job_events"
               " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute("CREATE TRIGGER media_job_events_no_truncate BEFORE TRUNCATE ON media_job_events"
               " FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"GRANT SELECT, INSERT ON media_job_events TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE media_job_events_seq_seq TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON media_jobs TO {APP_ROLE}")


def downgrade() -> None:
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {t}")
