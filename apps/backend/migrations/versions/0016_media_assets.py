"""Media asset registry and storage lifecycle events (sandbox, pre-T00, batch 8 lane C). Additive.

* ``media_assets``: one immutable row per stored asset (UNIQUE tenant, brand, sha256): storage backend + key, media
  facts read from the bytes, provenance, licence status, rights decision at registration, retention (days) and
  ``expires_at``. ``synthetic`` assets carry licence ``SYNTHETIC`` and the reverse (CHECK); a row can never claim to be
  publishable when its licence is ``UNKNOWN`` or ``SYNTHETIC`` (CHECK: unknown rights block publish).
* ``media_asset_events``: append-only lifecycle history (``REGISTERED``, ``SOFT_DELETED``, ``RESTORED``, ``EXPIRED``,
  ``PURGE_REQUESTED``) with the state after each event. The current state is the latest event; a trigger refuses an
  illegal transition, a scope mismatch with the asset and a non-human actor on a non-synthetic asset. Nothing is ever
  physically deleted by app code: a purge is only *requested* (an owner operation, PENDING).
* Both tables: FORCE RLS with the brand predicate used by ``registry_entries``; SELECT, INSERT only for the app role;
  ``forbid_mutation`` triggers refuse UPDATE / DELETE / TRUNCATE.

Revision ID: 0016_media_assets
Revises: 0015_memory_spaces
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0016_media_assets"
down_revision = "0015_memory_spaces"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
BRAND_PRED = ("tenant_id = current_setting('app.tenant_id', true)"
              " AND brand_id = current_setting('app.brand_id', true)")

DDL = r"""
CREATE TABLE media_assets (
  asset_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  backend text NOT NULL CHECK (backend IN ('local','s3')),
  storage_key text NOT NULL CHECK (length(storage_key) BETWEEN 1 AND 600),
  mime_type text NULL CHECK (mime_type IS NULL OR length(mime_type) <= 100),
  kind text NULL CHECK (kind IS NULL OR length(kind) <= 20),
  byte_size bigint NOT NULL CHECK (byte_size >= 0),
  width integer NULL CHECK (width IS NULL OR width > 0),
  height integer NULL CHECK (height IS NULL OR height > 0),
  duration_ms integer NULL CHECK (duration_ms IS NULL OR duration_ms >= 0),
  label text NOT NULL DEFAULT '' CHECK (length(label) <= 200),
  source text NOT NULL CHECK (length(source) BETWEEN 1 AND 40),
  license_status text NOT NULL CHECK (license_status IN ('UNKNOWN','PENDING','SYNTHETIC','CLEARED','RESTRICTED','EXPIRED')),
  synthetic boolean NOT NULL,
  provenance jsonb NOT NULL,
  rights_status text NOT NULL CHECK (rights_status IN ('BLOCKED','CLEARED_PENDING_HUMAN')),
  retention_days integer NOT NULL CHECK (retention_days BETWEEN 1 AND 3650),
  expires_at timestamptz NOT NULL,
  registered_by text NOT NULL CHECK (length(registered_by) BETWEEN 1 AND 200),
  registered_human boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (synthetic = (license_status = 'SYNTHETIC')),
  CHECK (rights_status = 'BLOCKED' OR license_status = 'CLEARED'),
  CHECK (expires_at > created_at),
  UNIQUE (tenant_id, brand_id, sha256),
  UNIQUE (asset_id, tenant_id, brand_id)
);
CREATE INDEX media_assets_scope_idx ON media_assets (tenant_id, brand_id, created_at);

CREATE TABLE media_asset_events (
  event_id uuid PRIMARY KEY,
  asset_id uuid NOT NULL,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  event text NOT NULL CHECK (event IN ('REGISTERED','SOFT_DELETED','RESTORED','EXPIRED','PURGE_REQUESTED')),
  state_after text NOT NULL CHECK (state_after IN ('ACTIVE','SOFT_DELETED','EXPIRED','PURGE_PENDING')),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200),
  actor_human boolean NOT NULL,
  reason text NULL CHECK (reason IS NULL OR length(reason) <= 500),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (asset_id, tenant_id, brand_id) REFERENCES media_assets (asset_id, tenant_id, brand_id)
);
CREATE INDEX media_asset_events_asset_idx ON media_asset_events (asset_id, created_at, event_id);

CREATE FUNCTION media_asset_events_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE prev text; syn boolean;
BEGIN
  SELECT synthetic INTO syn FROM media_assets
   WHERE asset_id = NEW.asset_id AND tenant_id = NEW.tenant_id AND brand_id = NEW.brand_id;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'media asset % not found in this scope', NEW.asset_id;
  END IF;
  IF NOT syn AND NOT NEW.actor_human AND NEW.event <> 'EXPIRED' THEN
    RAISE EXCEPTION 'lifecycle changes of a non-synthetic asset need a human actor';
  END IF;
  PERFORM pg_advisory_xact_lock(hashtext('media_asset_events:' || NEW.asset_id::text));  -- serialize transitions
  SELECT state_after INTO prev FROM media_asset_events WHERE asset_id = NEW.asset_id
   ORDER BY created_at DESC, event_id DESC LIMIT 1;
  IF NOT ((prev IS NULL AND NEW.event = 'REGISTERED' AND NEW.state_after = 'ACTIVE')
       OR (prev = 'ACTIVE' AND NEW.event = 'SOFT_DELETED' AND NEW.state_after = 'SOFT_DELETED')
       OR (prev = 'ACTIVE' AND NEW.event = 'EXPIRED' AND NEW.state_after = 'EXPIRED')
       OR (prev = 'SOFT_DELETED' AND NEW.event = 'RESTORED' AND NEW.state_after = 'ACTIVE')
       OR (prev IN ('SOFT_DELETED','EXPIRED') AND NEW.event = 'PURGE_REQUESTED' AND NEW.state_after = 'PURGE_PENDING'))
  THEN
    RAISE EXCEPTION 'ILLEGAL_TRANSITION: % from % to %', NEW.event, coalesce(prev, 'NONE'), NEW.state_after;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER media_asset_events_guard BEFORE INSERT ON media_asset_events
  FOR EACH ROW EXECUTE FUNCTION media_asset_events_guard();
"""

TABLES = ["media_assets", "media_asset_events"]


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_brand ON {t} USING ({BRAND_PRED}) WITH CHECK ({BRAND_PRED})")
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t}"
                   " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t}"
                   " FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS media_asset_events")
    op.execute("DROP FUNCTION IF EXISTS media_asset_events_guard()")
    op.execute("DROP TABLE IF EXISTS media_assets")
