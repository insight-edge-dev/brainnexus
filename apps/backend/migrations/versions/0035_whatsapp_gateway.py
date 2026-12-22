"""Mission 39 lane WA (2026-12-22): experimental WhatsApp gateway bridge (sandbox, pre-T00; EXPERIMENTAL / PROPOSED;
real gateway transport disabled; refused in staging/production; the RC4 manual admin work order stays the default).

Tables (all tenant-scoped, ENABLE + FORCE ROW LEVEL SECURITY, tenant predicate on USING and WITH CHECK):

* ``whatsapp_gateway_accounts``: one row per WhatsApp social account: publishing mode (``manual`` default |
  ``experimental``), selected engine (``baileys`` | ``wwebjs``), last known connection state, declared test account,
  enforcement block (a ban / restriction / rate-limit signal from ANY engine blocks every engine of the account).
* ``whatsapp_engine_leases``: the publishing lease. UNIQUE (tenant_id, account_id): exactly one lease row per
  account, so exactly one engine can hold it. ``fence`` only grows (CHECK + trigger); expiry + heartbeat.
* ``whatsapp_send_ledger``: append-only send ledger (manual work orders, requests, outcomes incl. ``AMBIGUOUS``,
  reconciliation, human resolution). UPDATE / DELETE / TRUNCATE are refused by trigger.
* ``whatsapp_gateway_kill_switches``: per-tenant and per-account kill switches (checked before every send).
* ``whatsapp_gateway_events``: append-only lifecycle / audit events (local actions and events pulled from the
  gateway's audit outbox; ``gateway_event_id`` dedups pulls). Never a QR payload or session material.

Chain note: lane WA is developed against ``0032_youtube_publishing`` (``down_revision`` below) so its tests run
locally; the central owner re-chains to 0032 -> 0033 -> (0034) -> 0035 at integration.

Revision ID: 0035_whatsapp_gateway
Revises: 0032_youtube_publishing (local; central re-chains)
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0035_whatsapp_gateway"
down_revision = "0032_youtube_publishing"  # lane-local chain; central re-chains to the final 0034 at integration
branch_labels = None
depends_on = None

_DB = load_settings().db
APP_ROLE = _DB.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
SHA = r"^[0-9a-f]{64}$"

DDL = rf"""
CREATE TABLE whatsapp_gateway_accounts (
  account_id text PRIMARY KEY REFERENCES social_accounts(account_id),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  mode text NOT NULL DEFAULT 'manual' CHECK (mode IN ('manual', 'experimental')),
  engine text NULL CHECK (engine IS NULL OR engine IN ('baileys', 'wwebjs')),
  connection_state text NOT NULL DEFAULT 'none'
    CHECK (connection_state IN ('none', 'init', 'qr_pending', 'connected', 'disconnected', 'revoked')),
  test_account boolean NOT NULL DEFAULT false,
  destination_id text NULL CHECK (destination_id IS NULL OR destination_id ~ '^[0-9-]{{5,60}}@(newsletter|g\.us)$'),
  destination_type text NULL CHECK (destination_type IS NULL OR destination_type IN ('channel', 'group', 'community')),
  enforcement_code text NULL CHECK (enforcement_code IS NULL OR length(enforcement_code) <= 64),
  enforcement_at timestamptz NULL,
  enforcement_until timestamptz NULL,
  transport text NOT NULL CHECK (transport IN ('mock', 'real')),
  synthetic boolean NOT NULL,
  live_enabled boolean NOT NULL DEFAULT false CHECK (live_enabled = false),
  created_by text NOT NULL,
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (mode = 'manual' OR engine IS NOT NULL),
  CHECK ((destination_id IS NULL) = (destination_type IS NULL)),
  CHECK ((enforcement_code IS NULL) = (enforcement_at IS NULL))
);
CREATE INDEX whatsapp_gateway_accounts_brand ON whatsapp_gateway_accounts (tenant_id, brand_id);

CREATE TABLE whatsapp_engine_leases (
  lease_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  engine text NOT NULL CHECK (engine IN ('baileys', 'wwebjs')),
  fence bigint NOT NULL CHECK (fence >= 1),
  holder text NOT NULL CHECK (length(holder) BETWEEN 1 AND 120),
  acquired_at timestamptz NOT NULL,
  heartbeat_at timestamptz NOT NULL,
  expires_at timestamptz NOT NULL,
  released_at timestamptz NULL,
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  UNIQUE (tenant_id, account_id),
  CHECK (expires_at > acquired_at),
  CHECK (heartbeat_at >= acquired_at)
);
CREATE FUNCTION whatsapp_lease_fence_monotonic() RETURNS trigger LANGUAGE plpgsql
  SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  IF NEW.fence < OLD.fence THEN
    RAISE EXCEPTION 'whatsapp lease fence may only grow (% -> %)', OLD.fence, NEW.fence;
  END IF;
  IF NEW.engine <> OLD.engine AND NEW.fence = OLD.fence THEN
    RAISE EXCEPTION 'a new engine needs a new fence';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER whatsapp_engine_leases_fence BEFORE UPDATE ON whatsapp_engine_leases
  FOR EACH ROW EXECUTE FUNCTION whatsapp_lease_fence_monotonic();

CREATE TABLE whatsapp_send_ledger (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  job_id uuid NULL REFERENCES publication_jobs(job_id),
  attempt integer NULL CHECK (attempt IS NULL OR attempt >= 1),
  path text NOT NULL CHECK (path IN ('manual', 'experimental')),
  engine text NULL CHECK (engine IS NULL OR engine IN ('baileys', 'wwebjs')),
  fence bigint NULL,
  gateway_key text NULL CHECK (gateway_key IS NULL OR length(gateway_key) BETWEEN 8 AND 200),
  content_sha256 text NULL CHECK (content_sha256 IS NULL OR content_sha256 ~ '{SHA}'),
  state text NOT NULL CHECK (state IN ('MANUAL_WORK_ORDER', 'MANUAL_RECEIPT', 'REQUESTED', 'SENT', 'FAILED',
    'AMBIGUOUS', 'RECONCILED_SENT', 'RECONCILED_ABSENT', 'RECONCILE_UNRESOLVED_HOLD', 'HUMAN_RESOLVED', 'REFUSED')),
  code text NULL CHECK (code IS NULL OR length(code) <= 64),
  message_id text NULL CHECK (message_id IS NULL OR length(message_id) <= 200),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(detail) = 'object'),
  synthetic boolean NOT NULL,
  actor_id text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (path = 'manual' OR state IN ('REFUSED', 'HUMAN_RESOLVED') OR (engine IS NOT NULL AND fence IS NOT NULL))
);
CREATE INDEX whatsapp_send_ledger_job ON whatsapp_send_ledger (tenant_id, job_id, seq);
CREATE INDEX whatsapp_send_ledger_account ON whatsapp_send_ledger (tenant_id, account_id, seq);
CREATE TRIGGER whatsapp_send_ledger_append_only BEFORE UPDATE OR DELETE ON whatsapp_send_ledger
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER whatsapp_send_ledger_no_truncate BEFORE TRUNCATE ON whatsapp_send_ledger
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

CREATE TABLE whatsapp_gateway_kill_switches (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  scope text NOT NULL CHECK (scope IN ('tenant', 'account')),
  key text NOT NULL CHECK (length(key) BETWEEN 1 AND 80),
  engaged boolean NOT NULL,
  reason text NOT NULL CHECK (length(reason) BETWEEN 3 AND 500),
  set_by text NOT NULL,
  set_at timestamptz NOT NULL DEFAULT now(),
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  PRIMARY KEY (tenant_id, scope, key)
);

CREATE TABLE whatsapp_gateway_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL REFERENCES brands(brand_id),
  account_id text NULL,
  event text NOT NULL CHECK (event ~ '^[a-z][a-z0-9_.]{{2,63}}$'),
  engine text NULL CHECK (engine IS NULL OR engine IN ('baileys', 'wwebjs')),
  code text NULL CHECK (code IS NULL OR length(code) <= 64),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(detail) = 'object'),
  source text NOT NULL CHECK (source IN ('backend', 'gateway')),
  gateway_event_id text NULL CHECK (gateway_event_id IS NULL OR length(gateway_event_id) <= 120),
  actor_id text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE UNIQUE INDEX whatsapp_gateway_events_dedup ON whatsapp_gateway_events (tenant_id, gateway_event_id)
  WHERE gateway_event_id IS NOT NULL;
CREATE INDEX whatsapp_gateway_events_account ON whatsapp_gateway_events (tenant_id, account_id, seq);
CREATE TRIGGER whatsapp_gateway_events_append_only BEFORE UPDATE OR DELETE ON whatsapp_gateway_events
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER whatsapp_gateway_events_no_truncate BEFORE TRUNCATE ON whatsapp_gateway_events
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
"""

TABLES = ("whatsapp_gateway_accounts", "whatsapp_engine_leases", "whatsapp_send_ledger",
          "whatsapp_gateway_kill_switches", "whatsapp_gateway_events")
UPDATE_COLS = {
    "whatsapp_gateway_accounts": ("mode, engine, connection_state, test_account, destination_id, destination_type,"
                                  " enforcement_code, enforcement_at, enforcement_until, transport, synthetic,"
                                  " version, updated_at"),
    "whatsapp_engine_leases": "engine, fence, holder, acquired_at, heartbeat_at, expires_at, released_at, version",
    "whatsapp_gateway_kill_switches": "engaged, reason, set_by, set_at, version",
}


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
        if t in UPDATE_COLS:
            op.execute(f"GRANT UPDATE ({UPDATE_COLS[t]}) ON {t} TO {APP_ROLE}")
    for seq in ("whatsapp_send_ledger_seq_seq", "whatsapp_gateway_events_seq_seq"):
        op.execute(f"GRANT USAGE ON SEQUENCE {seq} TO {APP_ROLE}")


def downgrade() -> None:
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {t}")
    op.execute("DROP FUNCTION IF EXISTS whatsapp_lease_fence_monotonic()")
