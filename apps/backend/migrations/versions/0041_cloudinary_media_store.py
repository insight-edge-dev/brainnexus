"""Mission 41 lane B: Cloudinary as the managed media store (operator OP-12; 2026-12-24; sandbox, pre-T00). Additive.

PostgreSQL stays authoritative for ownership, metadata, versions, provenance and authorization; Cloudinary holds bytes.

* ``media_assets.backend`` also accepts ``cloudinary`` (``local`` and ``s3`` kept).
* ``media_storage_objects``: the provider identity of a stored asset, one row per (tenant, brand, provider, sha256):
  ``public_id`` (<= 255 characters, content addressed: it must end in ``/<tenant>/<brand>/<sha256>`` of the same
  row, CHECK), ``resource_type`` (image | video | raw), ``delivery_type`` (authenticated | private), ``version`` (> 0),
  ``bytes``, ``etag`` (32 hex = MD5 of the stored original, NULL when the provider did not report it), ``format``,
  ``synthetic`` and who recorded it. Identity = public id + version + sha256; an expiring delivery URL is never a
  column. Composite foreign key (asset_id, tenant_id, brand_id) to ``media_assets``, so an object can only describe an
  asset of the SAME tenant and brand. ENABLE + FORCE RLS with the 0016 brand predicate; SELECT, INSERT only for the
  application role; ``forbid_mutation`` triggers refuse UPDATE / DELETE / TRUNCATE.
* ``media_asset_events``: terminal event/state ``PURGED`` after ``PURGE_PENDING``, written only by a human actor
  (the audited operator purge, ``./dev.sh cloudinary purge``). Every 0016 transition is unchanged.

Downgrade: refused while a ``cloudinary`` asset, a storage object or a ``PURGED`` event exists (the 0040 schema
cannot represent them; nothing is mapped or deleted). As in 0039/0040, FORCE RLS binds the owner this migration runs
as and no tenant is set, so FORCE is lifted on the three tables only for that guard query, inside the single
migration transaction, and restored before the revision ends. Then the 0016 CHECKs and the exact 0016 trigger
function are restored and the table is dropped. Proven by ``tests/test_m41_lb_0041_migration.py``.

Revision ID: 0041_cloudinary_media_store
Revises: 0040_intelligence_collection
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0041_cloudinary_media_store"
down_revision = "0040_intelligence_collection"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
BRAND_PRED = ("tenant_id = current_setting('app.tenant_id', true)"
              " AND brand_id = current_setting('app.brand_id', true)")

TABLE = "media_storage_objects"
DDL = r"""
CREATE TABLE media_storage_objects (
  object_id uuid PRIMARY KEY,
  asset_id uuid NOT NULL,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  provider text NOT NULL CHECK (provider IN ('cloudinary')),
  public_id text NOT NULL CHECK (length(public_id) BETWEEN 1 AND 255 AND public_id ~ '^[A-Za-z0-9._/-]+$'),
  resource_type text NOT NULL CHECK (resource_type IN ('image','video','raw')),
  delivery_type text NOT NULL CHECK (delivery_type IN ('authenticated','private')),
  version bigint NOT NULL CHECK (version > 0),
  bytes bigint NOT NULL CHECK (bytes >= 0),
  etag text NULL CHECK (etag IS NULL OR etag ~ '^[0-9a-f]{32}$'),
  format text NULL CHECK (format IS NULL OR format ~ '^[a-z0-9]{1,10}$'),
  synthetic boolean NOT NULL,
  recorded_by text NOT NULL CHECK (length(recorded_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (right(public_id, length('/' || tenant_id || '/' || brand_id || '/' || sha256))
         = '/' || tenant_id || '/' || brand_id || '/' || sha256),
  UNIQUE (tenant_id, brand_id, provider, sha256),
  FOREIGN KEY (asset_id, tenant_id, brand_id) REFERENCES media_assets (asset_id, tenant_id, brand_id)
);
CREATE INDEX media_storage_objects_scope_idx ON media_storage_objects (tenant_id, brand_id, created_at);
"""

GUARD_0041 = r"""
CREATE OR REPLACE FUNCTION media_asset_events_guard() RETURNS trigger LANGUAGE plpgsql AS $$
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
  IF NEW.event = 'PURGED' AND NOT NEW.actor_human THEN
    RAISE EXCEPTION 'a physical purge is recorded only by a human operator';
  END IF;
  PERFORM pg_advisory_xact_lock(hashtext('media_asset_events:' || NEW.asset_id::text));  -- serialize transitions
  SELECT state_after INTO prev FROM media_asset_events WHERE asset_id = NEW.asset_id
   ORDER BY created_at DESC, event_id DESC LIMIT 1;
  IF NOT ((prev IS NULL AND NEW.event = 'REGISTERED' AND NEW.state_after = 'ACTIVE')
       OR (prev = 'ACTIVE' AND NEW.event = 'SOFT_DELETED' AND NEW.state_after = 'SOFT_DELETED')
       OR (prev = 'ACTIVE' AND NEW.event = 'EXPIRED' AND NEW.state_after = 'EXPIRED')
       OR (prev = 'SOFT_DELETED' AND NEW.event = 'RESTORED' AND NEW.state_after = 'ACTIVE')
       OR (prev IN ('SOFT_DELETED','EXPIRED') AND NEW.event = 'PURGE_REQUESTED' AND NEW.state_after = 'PURGE_PENDING')
       OR (prev = 'PURGE_PENDING' AND NEW.event = 'PURGED' AND NEW.state_after = 'PURGED'))
  THEN
    RAISE EXCEPTION 'ILLEGAL_TRANSITION: % from % to %', NEW.event, coalesce(prev, 'NONE'), NEW.state_after;
  END IF;
  RETURN NEW;
END $$;
"""

# The exact 0016 body (restored by the downgrade).
GUARD_0016 = r"""
CREATE OR REPLACE FUNCTION media_asset_events_guard() RETURNS trigger LANGUAGE plpgsql AS $$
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
"""

EVENTS_0016 = "'REGISTERED','SOFT_DELETED','RESTORED','EXPIRED','PURGE_REQUESTED'"
STATES_0016 = "'ACTIVE','SOFT_DELETED','EXPIRED','PURGE_PENDING'"


def _checks(backends: str, events: str, states: str) -> None:
    op.execute("ALTER TABLE media_assets DROP CONSTRAINT media_assets_backend_check")
    op.execute(f"ALTER TABLE media_assets ADD CONSTRAINT media_assets_backend_check CHECK (backend IN ({backends}))")
    op.execute("ALTER TABLE media_asset_events DROP CONSTRAINT media_asset_events_event_check")
    op.execute(f"ALTER TABLE media_asset_events ADD CONSTRAINT media_asset_events_event_check CHECK (event IN ({events}))")
    op.execute("ALTER TABLE media_asset_events DROP CONSTRAINT media_asset_events_state_after_check")
    op.execute("ALTER TABLE media_asset_events ADD CONSTRAINT media_asset_events_state_after_check "
               f"CHECK (state_after IN ({states}))")


def upgrade() -> None:
    _checks("'local','s3','cloudinary'", EVENTS_0016 + ",'PURGED'", STATES_0016 + ",'PURGED'")
    op.execute(GUARD_0041)
    op.execute(DDL)
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {TABLE}_brand ON {TABLE} USING ({BRAND_PRED}) WITH CHECK ({BRAND_PRED})")
    op.execute(f"CREATE TRIGGER {TABLE}_append_only BEFORE UPDATE OR DELETE ON {TABLE}"
               " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE TRIGGER {TABLE}_no_truncate BEFORE TRUNCATE ON {TABLE}"
               " FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"GRANT SELECT, INSERT ON {TABLE} TO {APP_ROLE}")


def downgrade() -> None:
    # Forced RLS binds the owner: lift FORCE for the guard query only, in this one transaction, then restore it.
    for t in ("media_assets", "media_asset_events", TABLE):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(r"""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM media_assets WHERE backend = 'cloudinary')
         OR EXISTS (SELECT 1 FROM media_storage_objects)
         OR EXISTS (SELECT 1 FROM media_asset_events WHERE event = 'PURGED' OR state_after = 'PURGED') THEN
        RAISE EXCEPTION 'CLOUDINARY_ROWS_PRESENT: 0041 cannot be downgraded while Cloudinary assets, storage objects'
                        ' or PURGED events exist (the 0040 schema cannot represent them; nothing is deleted)';
      END IF;
    END $$;
    """)
    for t in ("media_asset_events", "media_assets"):
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP TABLE {TABLE}")
    op.execute(GUARD_0016)
    _checks("'local','s3'", EVENTS_0016, STATES_0016)
