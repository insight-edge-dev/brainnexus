"""Mission 43 lane C/D (operator-approved OP-04/OP-12/OP-13, beyond RC4; sandbox, pre-T00). Additive.

Media library
* ``media_assets.asset_role``: what the asset is (``video``, ``slide_2``, ``layer:headline``, ``manifest`` ...), written
  once at registration; NULL = not recorded.
* ``media_upload_tasks``: one row per asset that is to be kept in the managed store (a final deliverable or an approved
  reusable asset), with its upload state. A failed or uncertain upload stays visible here and can be retried; the
  working copy on local storage is untouched. The provider identity stays in ``media_storage_objects`` (0041).
* ``media_asset_holds``: append-only legal holds (PLACE / RELEASE, a human with a reason). While an asset is held the
  lifecycle guard refuses to delete, expire or purge it.

Content
* ``client_content_requests``: a client's request for content and the decision on it. An accepted request names the
  production run (with its content item) or the automation run it started; identity columns never change and a decided
  request is final. ``accept_via`` marks an acceptance in progress, so two editors cannot start it in two ways.
* ``content_index``: the search index of the Content Command Center (one row per content item). DERIVED: the lifecycle is
  still computed by ``core.content_items.derive`` from the authoritative records, and the rows of a page are computed
  again when they are read. ``content_index_dirty`` lists the records that changed since the index was last brought up
  to date; triggers on the source tables append to it.

All tables: ENABLE + FORCE RLS with the tenant (media: tenant and brand) predicate, least-privilege grants.

Downgrade: refused while upload tasks, legal holds or content requests exist (nothing is deleted). The index and its
queue are derived and are dropped; the 0041 lifecycle guard is restored; ``asset_role`` is dropped (the role is also in
the production records that made the asset).

Revision ID: 0048_media_library_content
Revises: 0047_intelligence_operations
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0048_media_library_content"
down_revision = "0047_intelligence_operations"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
BRAND_PRED = f"{TENANT_PRED} AND brand_id = current_setting('app.brand_id', true)"
CONTENT_ID_RE = "^(pr|ar)-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"

MEDIA_DDL = r"""
ALTER TABLE media_assets ADD COLUMN asset_role text NULL
  CONSTRAINT media_assets_asset_role_check CHECK (asset_role ~ '^[a-z0-9][a-z0-9_.:-]{0,79}$');

CREATE TABLE media_upload_tasks (
  task_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
  asset_role text NULL CHECK (length(asset_role) <= 80),
  reason text NOT NULL CHECK (reason IN ('FINAL_DELIVERABLE', 'REUSABLE_ASSET')),
  source_ref text NOT NULL CHECK (length(source_ref) BETWEEN 1 AND 200),
  state text NOT NULL DEFAULT 'QUEUED' CHECK (state IN ('QUEUED', 'STORED', 'FAILED', 'UNCERTAIN')),
  attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  retryable boolean NOT NULL DEFAULT true,
  last_code text NULL CHECK (length(last_code) <= 80),
  requested_by text NOT NULL CHECK (length(requested_by) BETWEEN 1 AND 200),
  requested_human boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  stored_at timestamptz NULL,
  UNIQUE (tenant_id, brand_id, sha256),
  CHECK ((state = 'STORED') = (stored_at IS NOT NULL)),
  FOREIGN KEY (tenant_id, brand_id, sha256) REFERENCES media_assets (tenant_id, brand_id, sha256)
);
CREATE INDEX media_upload_tasks_open_idx ON media_upload_tasks (tenant_id, brand_id, updated_at) WHERE state <> 'STORED';

CREATE TABLE media_asset_holds (
  seq bigserial PRIMARY KEY,
  hold_event_id uuid NOT NULL UNIQUE,
  asset_id uuid NOT NULL,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  action text NOT NULL CHECK (action IN ('PLACE', 'RELEASE')),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200),
  actor_human boolean NOT NULL CHECK (actor_human),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (asset_id, tenant_id, brand_id) REFERENCES media_assets (asset_id, tenant_id, brand_id)
);
CREATE INDEX media_asset_holds_asset_idx ON media_asset_holds (asset_id, seq DESC);

CREATE FUNCTION media_asset_holds_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE prev text;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('media_asset_events:' || NEW.asset_id::text));  -- same lock as the lifecycle
  SELECT action INTO prev FROM media_asset_holds WHERE asset_id = NEW.asset_id ORDER BY seq DESC LIMIT 1;
  IF (NEW.action = 'PLACE') = (prev IS NOT DISTINCT FROM 'PLACE') THEN
    RAISE EXCEPTION 'ILLEGAL_HOLD: % after %', NEW.action, coalesce(prev, 'NONE') USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
"""

# the 0041 body + the legal-hold refusal
GUARD_0048 = r"""
CREATE OR REPLACE FUNCTION media_asset_events_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE prev text; syn boolean; held text;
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
  IF NEW.event IN ('SOFT_DELETED', 'EXPIRED', 'PURGE_REQUESTED', 'PURGED') THEN
    SELECT action INTO held FROM media_asset_holds WHERE asset_id = NEW.asset_id ORDER BY seq DESC LIMIT 1;
    IF held = 'PLACE' THEN
      RAISE EXCEPTION 'LEGAL_HOLD: % is refused while the asset is on legal hold', NEW.event;
    END IF;
  END IF;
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

# The exact 0041 body (restored by the downgrade).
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

CONTENT_DDL = rf"""
CREATE TABLE client_content_requests (
  request_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  topic text NOT NULL CHECK (length(btrim(topic)) BETWEEN 3 AND 200),
  details text NULL CHECK (length(details) BETWEEN 1 AND 4000),
  format text NOT NULL CHECK (format IN ('whatsapp', 'shorts', 'longform', 'static', 'carousel')),
  wanted_by date NULL,
  language text NULL CHECK (language ~ '^[a-z]{{2,3}}(-[A-Za-z0-9]{{2,8}})?$'),
  state text NOT NULL DEFAULT 'SUBMITTED' CHECK (state IN ('SUBMITTED', 'ACCEPTED', 'DECLINED', 'CANCELLED')),
  requested_by text NOT NULL CHECK (length(requested_by) BETWEEN 1 AND 200),
  requested_human boolean NOT NULL,
  decided_by text NULL CHECK (length(decided_by) BETWEEN 1 AND 200),
  decided_human boolean NULL,
  decided_at timestamptz NULL,
  decision_note text NULL CHECK (length(decision_note) BETWEEN 3 AND 1000),
  accept_via text NULL CHECK (accept_via ~ '^(production|automation:[0-9a-f-]{{36}})$'),
  production_run_id uuid NULL,
  automation_run_id uuid NULL,
  content_id text NULL CHECK (content_id ~ '{CONTENT_ID_RE}'),
  idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 1 AND 200),
  request_sha256 text NOT NULL CHECK (request_sha256 ~ '^[0-9a-f]{{64}}$'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, idempotency_key),
  CONSTRAINT client_content_requests_decided_check
    CHECK ((state = 'SUBMITTED') = (decided_by IS NULL AND decided_at IS NULL AND decided_human IS NULL)),
  CONSTRAINT client_content_requests_accepted_check
    CHECK (CASE WHEN state = 'ACCEPTED'
           THEN (production_run_id IS NOT NULL AND content_id IS NOT NULL) OR automation_run_id IS NOT NULL
           ELSE num_nonnulls(production_run_id, content_id, automation_run_id) = 0 END),
  CONSTRAINT client_content_requests_declined_check CHECK (state <> 'DECLINED' OR decision_note IS NOT NULL)
);
CREATE INDEX client_content_requests_list_idx ON client_content_requests (tenant_id, created_at DESC, request_id DESC);

CREATE FUNCTION client_content_requests_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.state <> 'SUBMITTED' THEN
    RAISE EXCEPTION 'REQUEST_FINAL: a % content request does not change', OLD.state USING ERRCODE = 'check_violation';
  END IF;
  IF (NEW.request_id, NEW.tenant_id, NEW.brand_id, NEW.topic, NEW.details, NEW.format, NEW.wanted_by, NEW.language,
      NEW.requested_by, NEW.requested_human, NEW.idempotency_key, NEW.request_sha256, NEW.created_at)
     IS DISTINCT FROM
     (OLD.request_id, OLD.tenant_id, OLD.brand_id, OLD.topic, OLD.details, OLD.format, OLD.wanted_by, OLD.language,
      OLD.requested_by, OLD.requested_human, OLD.idempotency_key, OLD.request_sha256, OLD.created_at) THEN
    RAISE EXCEPTION 'the content of a request does not change' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER client_content_requests_guard BEFORE UPDATE ON client_content_requests
  FOR EACH ROW EXECUTE FUNCTION client_content_requests_guard();

CREATE TABLE content_index (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  content_id text NOT NULL CHECK (content_id ~ '{CONTENT_ID_RE}'),
  brand_id text NULL,
  property_id text NULL,
  status text NOT NULL CHECK (length(status) BETWEEN 1 AND 40),
  platform text NULL,
  format text NULL,
  destination_id text NULL,
  automation_id text NULL,
  title text NOT NULL,
  topic text NULL,
  created_at timestamptz NOT NULL,
  updated_at timestamptz NOT NULL,
  scheduled_at timestamptz NULL,
  indexed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (tenant_id, content_id)
);
CREATE INDEX content_index_newest_idx ON content_index (tenant_id, updated_at DESC, content_id DESC);
CREATE INDEX content_index_status_idx ON content_index (tenant_id, status, updated_at DESC);

CREATE TABLE content_index_dirty (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  kind text NOT NULL CHECK (kind IN ('run', 'automation_run', 'approval', 'intent', 'publication', 'revision')),
  ref text NOT NULL CHECK (length(ref) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX content_index_dirty_tenant_idx ON content_index_dirty (tenant_id, seq);

-- how an approval, a schedule intent or a publication is traced back to its production run
CREATE INDEX brain_executions_b9c_approval_idx ON brain_executions (tenant_id, (result->'state'->>'approval_id'))
  WHERE objective->>'kind' = 'production_run_b9c';
CREATE INDEX brain_executions_b9c_intent_idx
  ON brain_executions (tenant_id, (result->'state'->'schedule'->>'intent_id'))
  WHERE objective->>'kind' = 'production_run_b9c';
CREATE INDEX brain_executions_b9c_payload_idx ON brain_executions (tenant_id, (result->'state'->>'payload_sha256'))
  WHERE objective->>'kind' = 'production_run_b9c';
-- an automation run with its retries, and the automation run that started a production run
CREATE INDEX automation_runs_chain_idx ON automation_runs 
  (tenant_id, split_part(split_part(idempotency_key, ':retry:', 1), ':auto:', 1));
CREATE INDEX automation_runs_production_idx ON automation_runs (tenant_id, (detail->'result'->>'run_id'));

-- Appends only (no upsert): two transactions that change the same content never wait for each other here.
CREATE FUNCTION content_index_mark() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r jsonb := to_jsonb(NEW);
BEGIN
  INSERT INTO content_index_dirty (tenant_id, kind, ref) VALUES (NEW.tenant_id, TG_ARGV[0], r->>TG_ARGV[1]);
  RETURN NULL;
END $$;
"""

# table -> (kind, id column, WHEN condition)
MARKED = {
    "brain_executions": ("run", "execution_id", "WHEN (NEW.objective->>'kind' = 'production_run_b9c')"),
    "automation_runs": ("automation_run", "run_id", ""),
    "approvals": ("approval", "approval_id", ""),
    "schedule_intents": ("intent", "intent_id", ""),
    "publication_jobs": ("publication", "job_id", ""),
    "content_revisions": ("revision", "revision_id", ""),
}
NEW_TABLES = {"media_upload_tasks": BRAND_PRED, "media_asset_holds": BRAND_PRED, "client_content_requests": TENANT_PRED,
              "content_index": TENANT_PRED, "content_index_dirty": TENANT_PRED}
GRANTS = {"media_upload_tasks": "SELECT, INSERT, UPDATE", "media_asset_holds": "SELECT, INSERT",
          "client_content_requests": "SELECT, INSERT, UPDATE", "content_index": "SELECT, INSERT, UPDATE, DELETE",
          "content_index_dirty": "SELECT, INSERT, DELETE"}


def upgrade() -> None:
    op.execute(MEDIA_DDL)
    op.execute(GUARD_0048)
    op.execute("CREATE TRIGGER media_asset_holds_guard BEFORE INSERT ON media_asset_holds"
               " FOR EACH ROW EXECUTE FUNCTION media_asset_holds_guard()")
    op.execute("CREATE TRIGGER media_asset_holds_append_only BEFORE UPDATE OR DELETE ON media_asset_holds"
               " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute("CREATE TRIGGER media_asset_holds_no_truncate BEFORE TRUNCATE ON media_asset_holds"
               " FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
    op.execute(CONTENT_DDL)
    # Existing production and automation runs: queued for the first index build (the owner is bound by FORCE RLS, so it
    # is lifted for these two reads, inside this one transaction).
    for t in ("brain_executions", "automation_runs"):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute("INSERT INTO content_index_dirty (tenant_id, kind, ref) SELECT tenant_id, 'automation_run', run_id::text"
               " FROM automation_runs ORDER BY created_at")
    op.execute("INSERT INTO content_index_dirty (tenant_id, kind, ref) SELECT tenant_id, 'run', execution_id::text"
               " FROM brain_executions WHERE objective->>'kind' = 'production_run_b9c' ORDER BY created_at")
    for t in ("brain_executions", "automation_runs"):
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    for t, (kind, col, when) in MARKED.items():
        op.execute(f"CREATE TRIGGER {t}_content_index AFTER INSERT OR UPDATE ON {t} FOR EACH ROW {when}"
                   f" EXECUTE FUNCTION content_index_mark('{kind}', '{col}')")
    for t, pred in NEW_TABLES.items():
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_scope ON {t} USING ({pred}) WITH CHECK ({pred})")
        op.execute(f"GRANT {GRANTS[t]} ON {t} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE media_asset_holds_seq_seq, content_index_dirty_seq_seq TO {APP_ROLE}")


def downgrade() -> None:
    # Forced RLS binds the owner: lift FORCE for the guard query only, inside this one transaction.
    kept = ("media_upload_tasks", "media_asset_holds", "client_content_requests")
    for t in kept:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"""
    DO $$
    BEGIN
      IF {" OR ".join(f"EXISTS (SELECT 1 FROM {t})" for t in kept)} THEN
        RAISE EXCEPTION 'MEDIA_LIBRARY_ROWS_PRESENT: 0048 cannot be downgraded while upload tasks, legal holds or'
                        ' content requests exist (nothing is deleted)';
      END IF;
    END $$;
    """)
    for t in MARKED:
        op.execute(f"DROP TRIGGER {t}_content_index ON {t}")
    op.execute("DROP FUNCTION content_index_mark()")
    for i in ("approval", "intent", "payload"):
        op.execute(f"DROP INDEX brain_executions_b9c_{i}_idx")
    op.execute("DROP INDEX automation_runs_chain_idx, automation_runs_production_idx")
    op.execute(GUARD_0041)
    for t in (*kept, "content_index", "content_index_dirty"):
        op.execute(f"DROP TABLE {t}")
    op.execute("DROP FUNCTION client_content_requests_guard()")
    op.execute("DROP FUNCTION media_asset_holds_guard()")
    op.execute("ALTER TABLE media_assets DROP COLUMN asset_role")
