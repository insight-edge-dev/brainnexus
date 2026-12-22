"""Mission 39 lane YT (2026-12-22): universal publishing engine + YouTube OAuth, upload, quota and analytics
(sandbox, pre-T00; live publishing OFF, real Google transport disabled).

Tables (all tenant-scoped, ENABLE + FORCE ROW LEVEL SECURITY, tenant predicate on USING and WITH CHECK):

* ``platform_token_vault``: encrypted credential material addressed by a ``vault://`` reference (AES-256-GCM,
  key from settings, AAD binds tenant + reference + kind). Never deleted: revocation *destroys* the ciphertext
  (empty, ``destroyed_at`` set). The application never returns a ciphertext or plaintext from any API.
* ``youtube_oauth_sessions``: OAuth initiation (state SHA-256 only, PKCE S256 verifier, allowlisted redirect URI,
  TTL); single use (``consumed_at``), outcome recorded; the verifier is wiped on consumption.
* ``youtube_connections``: one connected YouTube channel per social account; granted scopes, token *references*,
  health. A physical channel can be connected only once platform-wide (one publisher per physical account).
* ``publication_jobs`` / ``publication_job_events``: the platform-neutral engine's jobs (idempotency key and
  billable key unique per tenant) and their append-only history.
* ``youtube_upload_sessions``: resumable-upload progress per job attempt (session URI kept in the vault).
* ``youtube_quota_ledger``: append-only quota reservations per Pacific-Time day and bucket. The project-wide total
  (all tenants share one Google Cloud project) is read only through ``youtube_quota_project_usage`` (SECURITY
  DEFINER, owner-only policy keyed on a function-internal setting; returns numbers, never tenant rows).
* ``youtube_analytics_snapshots``: append-only analytics/reporting snapshots; a metric that was not reported stays
  JSON null (never 0).

Downgrade drops everything created here.

Revision ID: 0032_youtube_publishing
Revises: 0031_manual_takeover
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0032_youtube_publishing"
down_revision = "0031_manual_takeover"
branch_labels = None
depends_on = None

_DB = load_settings().db
APP_ROLE = _DB.app_role
OWNER_ROLE = _DB.owner_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
REF = r"^vault://[a-z0-9][a-z0-9_./-]{2,199}$"
CHANNEL = r"^UC[A-Za-z0-9_-]{22}$"
SHA = r"^[0-9a-f]{64}$"

DDL = rf"""
CREATE TABLE platform_token_vault (
  ref text PRIMARY KEY CHECK (ref ~ '{REF}'),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  kind text NOT NULL CHECK (kind IN ('refresh_token', 'access_token', 'upload_session')),
  ciphertext bytea NOT NULL,
  nonce bytea NOT NULL,
  key_id text NOT NULL CHECK (length(key_id) BETWEEN 1 AND 64),
  expires_at timestamptz NULL,
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  destroyed_at timestamptz NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((destroyed_at IS NULL AND length(ciphertext) > 0 AND length(nonce) = 12)
         OR (destroyed_at IS NOT NULL AND length(ciphertext) = 0))
);
CREATE INDEX platform_token_vault_tenant ON platform_token_vault (tenant_id, brand_id);

CREATE TABLE youtube_oauth_sessions (
  session_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  purpose text NOT NULL CHECK (purpose IN ('connect', 'reconnect')),
  state_sha256 text NOT NULL UNIQUE CHECK (state_sha256 ~ '{SHA}'),
  code_verifier text NULL CHECK (code_verifier IS NULL OR length(code_verifier) BETWEEN 43 AND 128),
  code_challenge text NOT NULL CHECK (length(code_challenge) = 43),
  redirect_uri text NOT NULL CHECK (length(redirect_uri) BETWEEN 8 AND 300),
  scopes text[] NOT NULL CHECK (cardinality(scopes) BETWEEN 1 AND 8),
  created_by text NOT NULL,
  expires_at timestamptz NOT NULL,
  consumed_at timestamptz NULL,
  outcome text NULL CHECK (outcome IS NULL OR outcome IN ('CONNECTED', 'EXPIRED', 'DENIED_BY_USER', 'ACTOR_MISMATCH',
    'REDIRECT_MISMATCH', 'EXCHANGE_FAILED', 'SCOPES_INSUFFICIENT', 'SCOPES_EXCESSIVE', 'CHANNEL_NOT_FOUND',
    'CHANNEL_MISMATCH', 'CHANNEL_ALREADY_CONNECTED', 'TRANSPORT_DISABLED')),
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((consumed_at IS NULL) = (outcome IS NULL)),
  CHECK (consumed_at IS NULL OR code_verifier IS NULL)
);
CREATE INDEX youtube_oauth_sessions_account ON youtube_oauth_sessions (tenant_id, account_id, created_at DESC);

CREATE TABLE youtube_connections (
  connection_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  youtube_channel_id text NOT NULL CHECK (youtube_channel_id ~ '{CHANNEL}'),
  channel_title text NULL CHECK (channel_title IS NULL OR length(channel_title) <= 200),
  status text NOT NULL CHECK (status IN ('connected', 'needs_reauth', 'revoked')),
  granted_scopes text[] NOT NULL,
  refresh_token_ref text NULL CHECK (refresh_token_ref IS NULL OR refresh_token_ref ~ '{REF}'),
  access_token_ref text NULL CHECK (access_token_ref IS NULL OR access_token_ref ~ '{REF}'),
  access_expires_at timestamptz NULL,
  synthetic boolean NOT NULL,
  transport text NOT NULL CHECK (transport IN ('mock', 'real')),
  live_enabled boolean NOT NULL DEFAULT false CHECK (live_enabled = false),
  connected_by text NOT NULL,
  connected_at timestamptz NOT NULL DEFAULT now(),
  last_refresh_at timestamptz NULL,
  last_health_code text NULL CHECK (last_health_code IS NULL OR length(last_health_code) <= 64),
  revoked_by text NULL,
  revoked_at timestamptz NULL,
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((status = 'revoked') = (revoked_at IS NOT NULL)),
  CHECK (status <> 'revoked' OR (refresh_token_ref IS NULL AND access_token_ref IS NULL))
);
CREATE UNIQUE INDEX youtube_connections_one_per_account ON youtube_connections (tenant_id, account_id)
  WHERE status <> 'revoked';
CREATE UNIQUE INDEX youtube_connections_one_publisher_per_channel ON youtube_connections (youtube_channel_id)
  WHERE status <> 'revoked';

CREATE TABLE publication_jobs (
  job_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  property_id text NULL REFERENCES properties(property_id),
  platform text NOT NULL CHECK (length(platform) BETWEEN 1 AND 40),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 8 AND 200),
  billable_key text NOT NULL CHECK (billable_key ~ '{SHA}'),
  request_sha256 text NOT NULL CHECK (request_sha256 ~ '{SHA}'),
  asset_sha256 text NOT NULL CHECK (asset_sha256 ~ '{SHA}'),
  content_version integer NOT NULL CHECK (content_version >= 1),
  format text NOT NULL CHECK (length(format) BETWEEN 1 AND 40),
  content jsonb NOT NULL CHECK (jsonb_typeof(content) = 'object'),
  approval_id uuid NULL,
  not_before timestamptz NULL,
  state text NOT NULL CHECK (state IN ('PENDING', 'DELIVERING', 'PUBLISHED', 'FAILED_RETRYABLE', 'FAILED_TERMINAL',
    'RECONCILE_REQUIRED', 'DENIED', 'HELD', 'CANCELLED')),
  attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 10),
  gate_key text NULL,
  platform_ref text NULL CHECK (platform_ref IS NULL OR length(platform_ref) <= 120),
  receipt jsonb NULL,
  last_code text NULL CHECK (last_code IS NULL OR length(last_code) <= 64),
  next_attempt_at timestamptz NULL,
  automated boolean NOT NULL,
  takeover_fence bigint NOT NULL DEFAULT 0,
  synthetic boolean NOT NULL DEFAULT true,
  live_enabled boolean NOT NULL DEFAULT false CHECK (live_enabled = false),
  created_by text NOT NULL,
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, idempotency_key),
  UNIQUE (tenant_id, billable_key),
  CHECK (state <> 'PUBLISHED' OR (platform_ref IS NOT NULL AND receipt IS NOT NULL))
);
CREATE INDEX publication_jobs_brand ON publication_jobs (tenant_id, brand_id, created_at DESC);

CREATE TABLE publication_job_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  job_id uuid NOT NULL REFERENCES publication_jobs(job_id),
  event text NOT NULL CHECK (event ~ '^[a-z][a-z0-9_.]{{2,63}}$'),
  state text NULL,
  code text NULL CHECK (code IS NULL OR length(code) <= 64),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(detail) = 'object'),
  actor_id text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX publication_job_events_job ON publication_job_events (tenant_id, job_id, seq);
CREATE TRIGGER publication_job_events_append_only BEFORE UPDATE OR DELETE ON publication_job_events
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER publication_job_events_no_truncate BEFORE TRUNCATE ON publication_job_events
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

CREATE TABLE youtube_upload_sessions (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  job_id uuid NOT NULL REFERENCES publication_jobs(job_id),
  attempt integer NOT NULL CHECK (attempt >= 1),
  session_ref text NULL CHECK (session_ref IS NULL OR session_ref ~ '{REF}'),
  total_bytes bigint NOT NULL CHECK (total_bytes > 0),
  confirmed_bytes bigint NOT NULL DEFAULT 0 CHECK (confirmed_bytes >= 0),
  chunk_bytes integer NOT NULL CHECK (chunk_bytes > 0),
  state text NOT NULL CHECK (state IN ('OPEN', 'COMPLETE', 'EXPIRED', 'FAILED', 'UNCERTAIN')),
  video_id text NULL CHECK (video_id IS NULL OR video_id ~ '^[A-Za-z0-9_-]{{11}}$'),
  interruptions integer NOT NULL DEFAULT 0 CHECK (interruptions >= 0),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (job_id, attempt),
  CHECK (confirmed_bytes <= total_bytes)
);

CREATE TABLE youtube_quota_ledger (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  quota_day date NOT NULL,
  bucket text NOT NULL CHECK (bucket IN ('default', 'videos.insert')),
  method text NOT NULL CHECK (length(method) BETWEEN 3 AND 60),
  units integer NOT NULL CHECK (units >= 0),
  job_id uuid NULL,
  source text NOT NULL CHECK (source IN ('DOCUMENTED_DEFAULT', 'OWNER_CONFIGURED')),
  synthetic boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX youtube_quota_ledger_day ON youtube_quota_ledger (quota_day, bucket);
CREATE TRIGGER youtube_quota_ledger_append_only BEFORE UPDATE OR DELETE ON youtube_quota_ledger
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER youtube_quota_ledger_no_truncate BEFORE TRUNCATE ON youtube_quota_ledger
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

CREATE TABLE youtube_analytics_snapshots (
  snapshot_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  connection_id uuid NOT NULL REFERENCES youtube_connections(connection_id),
  youtube_channel_id text NOT NULL CHECK (youtube_channel_id ~ '{CHANNEL}'),
  level text NOT NULL CHECK (level IN ('channel', 'video')),
  video_id text NULL CHECK (video_id IS NULL OR video_id ~ '^[A-Za-z0-9_-]{{11}}$'),
  source text NOT NULL CHECK (source IN ('analytics_api', 'reporting_api')),
  period_start date NOT NULL,
  period_end date NOT NULL,
  metrics jsonb NOT NULL CHECK (jsonb_typeof(metrics) = 'object'),
  availability jsonb NOT NULL CHECK (jsonb_typeof(availability) = 'object'),
  content_sha256 text NOT NULL CHECK (content_sha256 ~ '{SHA}'),
  synthetic boolean NOT NULL,
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (period_end >= period_start),
  CHECK ((level = 'video') = (video_id IS NOT NULL))
);
CREATE UNIQUE INDEX youtube_analytics_snapshots_dedup ON youtube_analytics_snapshots
  (tenant_id, connection_id, level, coalesce(video_id, ''), source, period_start, period_end, content_sha256);
CREATE TRIGGER youtube_analytics_snapshots_append_only BEFORE UPDATE OR DELETE ON youtube_analytics_snapshots
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER youtube_analytics_snapshots_no_truncate BEFORE TRUNCATE ON youtube_analytics_snapshots
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

CREATE FUNCTION youtube_quota_project_usage(p_day date) RETURNS TABLE (bucket text, units bigint)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  PERFORM set_config('app.quota_project_total', 'on', true);
  RETURN QUERY SELECT l.bucket, coalesce(sum(l.units), 0)::bigint FROM public.youtube_quota_ledger l
    WHERE l.quota_day = p_day GROUP BY l.bucket;
  PERFORM set_config('app.quota_project_total', '', true);
END $$;
"""

TABLES = ("platform_token_vault", "youtube_oauth_sessions", "youtube_connections", "publication_jobs",
          "publication_job_events", "youtube_upload_sessions", "youtube_quota_ledger", "youtube_analytics_snapshots")
GRANTS = {
    "platform_token_vault": "SELECT, INSERT",
    "youtube_oauth_sessions": "SELECT, INSERT",
    "youtube_connections": "SELECT, INSERT",
    "publication_jobs": "SELECT, INSERT",
    "publication_job_events": "SELECT, INSERT",
    "youtube_upload_sessions": "SELECT, INSERT",
    "youtube_quota_ledger": "SELECT, INSERT",
    "youtube_analytics_snapshots": "SELECT, INSERT",
}
UPDATE_COLS = {
    "platform_token_vault": "ciphertext, nonce, key_id, expires_at, version, destroyed_at, updated_at",
    "youtube_oauth_sessions": "code_verifier, consumed_at, outcome",
    "youtube_connections": ("channel_title, status, granted_scopes, refresh_token_ref, access_token_ref,"
                            " access_expires_at, last_refresh_at, last_health_code, revoked_by, revoked_at, version,"
                            " updated_at"),
    "publication_jobs": ("state, attempts, gate_key, platform_ref, receipt, last_code, next_attempt_at, approval_id,"
                         " version, updated_at"),
    "youtube_upload_sessions": "session_ref, confirmed_bytes, state, video_id, interruptions, updated_at",
}


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
        op.execute(f"GRANT {GRANTS[t]} ON {t} TO {APP_ROLE}")
        if t in UPDATE_COLS:
            op.execute(f"GRANT UPDATE ({UPDATE_COLS[t]}) ON {t} TO {APP_ROLE}")
    for seq in ("publication_job_events_seq_seq", "youtube_quota_ledger_seq_seq"):
        op.execute(f"GRANT USAGE ON SEQUENCE {seq} TO {APP_ROLE}")
    # Project-wide quota total: owner-only read policy, usable only inside youtube_quota_project_usage().
    op.execute(f'CREATE POLICY youtube_quota_ledger_project_total ON youtube_quota_ledger FOR SELECT TO "{OWNER_ROLE}"'
               " USING (current_setting('app.quota_project_total', true) = 'on')")
    op.execute("REVOKE ALL ON FUNCTION youtube_quota_project_usage(date) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION youtube_quota_project_usage(date) TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS youtube_quota_project_usage(date)")
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {t}")
