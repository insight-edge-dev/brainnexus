"""Final mission fm-5-connectors: platform connector configuration, OAuth preparation state, manual publication work
orders, receipts and recorded imports (sandbox, pre-T00).

* ``platform_channel_configs``  per (tenant, brand, channel): typed config, vault reference NAMES only, version.
                                ``live_enabled`` is pinned false; platform limited to whatsapp/youtube.
* ``platform_config_events``    append-only history of every config change.
* ``platform_oauth_states``     single-use OAuth state (hash only) + PKCE data; consumed once; never a token.
* ``platform_work_orders``      prepared publication requests / manual admin work orders. ``sent`` pinned false.
* ``platform_receipts``         append-only manual receipts / failure reports. ``synthetic`` pinned true while live
                                publishing is OFF (a real receipt needs a later reviewed migration after T50/T51).
* ``platform_imports``          append-only recorded analytics / feedback imports; ``synthetic`` pinned true until
                                native data access is authorized.

Forced RLS tenant predicate on every table; append-only tables get SELECT, INSERT only plus mutation triggers.

Revision ID: 0021_platform_connectors
Revises: 0019_billing_approval
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0021_platform_connectors"
down_revision = "0019_billing_approval"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"

DDL = r"""
CREATE TABLE platform_channel_configs (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  channel_id text NOT NULL CHECK (channel_id ~ '^[a-z0-9][a-z0-9_.-]{0,119}$'),
  platform text NOT NULL CHECK (platform IN ('whatsapp','youtube')),
  property_id text REFERENCES properties(property_id),
  display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 120),
  timezone text NOT NULL CHECK (length(timezone) BETWEEN 1 AND 64),
  credential_refs jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(credential_refs) = 'object'),
  oauth_scopes text[] NOT NULL DEFAULT '{}',
  oauth_redirect_uri text CHECK (oauth_redirect_uri IS NULL OR length(oauth_redirect_uri) <= 300),
  publishing_method text NOT NULL CHECK (publishing_method IN ('MANUAL_ADMIN','API_PREPARED_DISABLED')),
  manual_daily_capacity integer CHECK (manual_daily_capacity IS NULL OR manual_daily_capacity BETWEEN 1 AND 200),
  live_enabled boolean NOT NULL DEFAULT false CHECK (live_enabled = false),
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  updated_by text NOT NULL,
  synthetic boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, brand_id, channel_id),
  CHECK ((platform = 'whatsapp') = (publishing_method = 'MANUAL_ADMIN'))
);

CREATE TABLE platform_config_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  channel_id text NOT NULL,
  version integer NOT NULL,
  actor_id text NOT NULL,
  change jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE platform_oauth_states (
  state_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  channel_id text NOT NULL,
  platform text NOT NULL CHECK (platform = 'youtube'),
  state_sha256 text NOT NULL UNIQUE CHECK (state_sha256 ~ '^[0-9a-f]{64}$'),
  code_challenge text NOT NULL CHECK (length(code_challenge) = 43),
  code_verifier text NOT NULL CHECK (length(code_verifier) BETWEEN 43 AND 128),
  scopes text[] NOT NULL,
  redirect_uri text NOT NULL,
  created_by text NOT NULL,
  expires_at timestamptz NOT NULL,
  consumed_at timestamptz,
  outcome text CHECK (outcome IS NULL OR outcome IN ('EXCHANGE_DISABLED','EXPIRED','DENIED_BY_USER','MISMATCH')),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE platform_work_orders (
  work_order_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  channel_id text NOT NULL,
  platform text NOT NULL CHECK (platform IN ('whatsapp','youtube')),
  idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 8 AND 200),
  request_sha256 text NOT NULL CHECK (request_sha256 ~ '^[0-9a-f]{64}$'),
  asset_sha256 text NOT NULL CHECK (asset_sha256 ~ '^[0-9a-f]{64}$'),
  intent_id uuid,
  method text NOT NULL CHECK (method IN ('manual_admin_work_order','videos.insert')),
  prepared_request jsonb NOT NULL,
  format_verdict text NOT NULL CHECK (format_verdict IN ('VALID','VALID_WITH_PENDING_LIMITS')),
  state text NOT NULL CHECK (state IN ('PREPARED_HELD','RECEIPT_RECORDED','FAILED_RETRYABLE','FAILED_TERMINAL',
                                       'RECONCILE_REQUIRED','CANCELLED')),
  attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 10),
  last_failure text,
  sent boolean NOT NULL DEFAULT false CHECK (sent = false),
  created_by text NOT NULL,
  synthetic boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX platform_work_orders_channel ON platform_work_orders (tenant_id, brand_id, channel_id, created_at);

CREATE TABLE platform_receipts (
  seq bigserial PRIMARY KEY,
  receipt_id uuid NOT NULL UNIQUE,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  work_order_id uuid NOT NULL REFERENCES platform_work_orders(work_order_id),
  channel_id text NOT NULL,
  platform text NOT NULL CHECK (platform IN ('whatsapp','youtube')),
  kind text NOT NULL CHECK (kind IN ('PUBLISHED','FAILED')),
  placement_url text CHECK (placement_url IS NULL OR length(placement_url) <= 300),
  asset_sha256 text NOT NULL CHECK (asset_sha256 ~ '^[0-9a-f]{64}$'),
  observed_at timestamptz NOT NULL,
  failure_code text,
  verdict text NOT NULL CHECK (verdict IN ('MATCHED','MISMATCH','FAILURE_RECORDED')),
  recorded_by text NOT NULL,
  recorded_human boolean NOT NULL,
  note text CHECK (note IS NULL OR length(note) <= 1000),
  synthetic boolean NOT NULL CHECK (synthetic = true),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((kind = 'PUBLISHED') = (placement_url IS NOT NULL)),
  CHECK ((kind = 'FAILED') = (failure_code IS NOT NULL))
);

CREATE TABLE platform_imports (
  seq bigserial PRIMARY KEY,
  import_id uuid NOT NULL UNIQUE,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  channel_id text NOT NULL,
  platform text NOT NULL CHECK (platform IN ('whatsapp','youtube')),
  kind text NOT NULL CHECK (kind IN ('analytics','feedback')),
  period_start date NOT NULL,
  period_end date NOT NULL CHECK (period_end >= period_start),
  rows jsonb NOT NULL CHECK (jsonb_typeof(rows) = 'array'),
  row_count integer NOT NULL CHECK (row_count BETWEEN 1 AND 500),
  removed_pii integer NOT NULL DEFAULT 0,
  content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
  recorded_by text NOT NULL,
  synthetic boolean NOT NULL CHECK (synthetic = true),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, brand_id, channel_id, kind, content_sha256)
);
"""

TABLES = ("platform_channel_configs", "platform_config_events", "platform_oauth_states", "platform_work_orders",
          "platform_receipts", "platform_imports")
APPEND_ONLY = ("platform_config_events", "platform_receipts", "platform_imports")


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
    for t in ("platform_channel_configs", "platform_oauth_states", "platform_work_orders"):
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {t} TO {APP_ROLE}")
    for t in ("platform_config_events", "platform_receipts", "platform_imports"):
        op.execute(f"GRANT USAGE ON SEQUENCE {t}_seq_seq TO {APP_ROLE}")


def downgrade() -> None:
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {t}")
