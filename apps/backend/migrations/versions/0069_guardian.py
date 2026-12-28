"""Mission 45 (T09, T20 to T28; sandbox, pre-T00): what the Guardian measures, warns about and records. Additive.

``guardian_alerts``        one open alert per client and fingerprint; ``guardian_alert_events`` its append-only timeline.
``guardian_measurements``  values read from their real source (memory, disk, queue, workers, backups, runway). A value nobody
                           could read is a row with ``value`` NULL and state ``unknown``, never a zero.
``guardian_assets``        everything that ends or must be renewed, with owner, real end date and proof;
                           ``guardian_asset_events`` its append-only history. Names of secrets only, never a value.
``guardian_asset_blocks``  what must not be used after an entry's end date. A block takes effect by its date alone, also when no
                           check runs. Rows of the platform itself (``everyone``) name no client, so the checks of every
                           client may read them. This is no switch: a person stops work with ``core.work_control``.
``guardian_destination_checks``  what a check of an approved link found. Append-only.
``guardian_balances``      what a person stated about a provider's balance, with date and proof. Append-only.
``guardian_incidents``     an incident with its scope, whether work is stopped, the repair, and the closing by a second person;
                           ``guardian_incident_events`` its append-only history.
``guardian_endings``       an approval or a right to a file that ended, once per end. Append-only.
``guardian_end_items``     what is public, or may be, and still uses a file whose right ended: open until two people settled it.
``guardian_receivers`` / ``guardian_deliveries``  where alerts go besides the application, and the receipt of each attempt.

Also: ``automation_runs.priority`` (0 urgent .. 3 can wait), the totals of running and waiting work over all clients (counts
only), and the provider's own error code, HTTP status and waiting time beside each recorded order.

Downgrade: refused while Guardian records exist (nothing is deleted).

Revision ID: 0069_guardian
Revises: 0078_content_archive
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0069_guardian"
down_revision = "0078_content_archive"
branch_labels = None
depends_on = None

_DB = load_settings().db
APP_ROLE, OWNER_ROLE = _DB.app_role, _DB.owner_role
MINE = "(tenant_id = current_setting('app.tenant_id', true))"


def _who(col: str) -> str:
    return f"{col} text NOT NULL CHECK (length(btrim({col})) BETWEEN 1 AND 128)"


DDL = f"""
CREATE TABLE guardian_alerts (
  alert_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL,
  source text NOT NULL CHECK (source ~ '^[a-z][a-z_]{{2,39}}$'),
  kind text NOT NULL CHECK (kind ~ '^[a-z][a-z0-9_.]{{2,63}}$'),
  fingerprint text NOT NULL CHECK (length(fingerprint) BETWEEN 3 AND 300),
  subject_type text NULL CHECK (length(subject_type) BETWEEN 2 AND 40),
  subject_id text NULL CHECK (length(subject_id) BETWEEN 1 AND 200),
  severity text NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
  level text NULL CHECK (length(level) <= 40),
  title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
  detail text NOT NULL DEFAULT '' CHECK (length(detail) <= 2000),
  action text NOT NULL DEFAULT '' CHECK (length(action) <= 500),
  link text NULL CHECK (link ~ '^/[A-Za-z0-9/_?=&.%:-]*$' AND length(link) <= 300),
  state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'resolved')),
  first_seen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  last_seen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  occurrences integer NOT NULL DEFAULT 1 CHECK (occurrences >= 1),
  notified_at timestamptz NULL,
  notify_count integer NOT NULL DEFAULT 0 CHECK (notify_count >= 0),
  seen_at timestamptz NULL,
  seen_by text NULL,
  resolved_at timestamptz NULL,
  resolved_by text NULL,
  resolution text NULL CHECK (length(resolution) <= 500),
  CHECK ((seen_at IS NULL) = (seen_by IS NULL)),
  CHECK ((state = 'resolved') = (resolved_at IS NOT NULL)),
  UNIQUE (tenant_id, alert_id)
);
CREATE UNIQUE INDEX guardian_alerts_one_open ON guardian_alerts (tenant_id, fingerprint) WHERE state = 'open';
CREATE INDEX guardian_alerts_feed ON guardian_alerts (tenant_id, state, last_seen_at DESC);

CREATE TABLE guardian_alert_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  alert_id uuid NOT NULL,
  event text NOT NULL CHECK (event ~ '^[a-z][a-z_]{{2,39}}$'),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(detail) = 'object'),
  {_who('actor')},
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (tenant_id, alert_id) REFERENCES guardian_alerts (tenant_id, alert_id)
);
CREATE INDEX guardian_alert_events_alert ON guardian_alert_events (tenant_id, alert_id, seq);

CREATE TABLE guardian_measurements (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  measure text NOT NULL CHECK (measure ~ '^[a-z][a-z0-9_]{{2,39}}$'),
  subject text NOT NULL CHECK (length(subject) BETWEEN 1 AND 200),
  value double precision NULL,
  unit text NOT NULL CHECK (length(unit) BETWEEN 1 AND 20),
  state text NOT NULL CHECK (state IN ('ok', 'warning', 'critical', 'unknown')),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(detail) = 'object'),
  source text NOT NULL CHECK (length(source) BETWEEN 1 AND 120),
  measured_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (value IS NOT NULL OR state = 'unknown')
);
CREATE INDEX guardian_measurements_last ON guardian_measurements (tenant_id, measure, subject, measured_at DESC);

CREATE TABLE guardian_assets (
  asset_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL,
  kind text NOT NULL CHECK (kind IN ('host', 'domain', 'certificate', 'dns_cdn', 'provider_subscription', 'credential',
    'sign_in_grant', 'storage', 'backup', 'notification', 'other')),
  name text NOT NULL CHECK (length(btrim(name)) BETWEEN 2 AND 160),
  vendor text NULL CHECK (length(vendor) <= 160),
  owner_name text NOT NULL CHECK (length(btrim(owner_name)) BETWEEN 2 AND 120),
  secret_name text NULL CHECK (secret_name ~ '^([A-Z][A-Z0-9_]{{2,79}}|vault://[A-Za-z0-9/_.-]{{3,200}})$'),
  end_known text NOT NULL CHECK (end_known IN ('date', 'no_end', 'unknown')),
  ends_on date NULL,
  auto_renew text NOT NULL DEFAULT 'unknown' CHECK (auto_renew IN ('yes', 'no', 'unknown')),
  payment text NOT NULL DEFAULT 'unknown' CHECK (payment IN ('ok', 'failing', 'not_needed', 'unknown')),
  proof text NOT NULL CHECK (length(btrim(proof)) BETWEEN 5 AND 500),
  proof_on date NOT NULL,
  blocks_level text NULL CHECK (blocks_level IN ('global', 'tenant', 'brand', 'platform', 'provider', 'destination')),
  blocks_key text NULL CHECK (length(blocks_key) BETWEEN 1 AND 500),
  retired_at timestamptz NULL,
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  {_who('created_by')},
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((end_known = 'date') = (ends_on IS NOT NULL)),
  CHECK ((blocks_level IS NULL) = (blocks_key IS NULL)),
  UNIQUE (tenant_id, asset_id)
);
CREATE UNIQUE INDEX guardian_assets_name ON guardian_assets (tenant_id, kind, lower(btrim(name))) WHERE retired_at IS NULL;

CREATE TABLE guardian_asset_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  asset_id uuid NOT NULL,
  event text NOT NULL CHECK (event IN ('added', 'changed', 'renewed', 'retired')),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(detail) = 'object'),
  {_who('actor')},
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (tenant_id, asset_id) REFERENCES guardian_assets (tenant_id, asset_id)
);
CREATE INDEX guardian_asset_events_asset ON guardian_asset_events (tenant_id, asset_id, seq);

CREATE TABLE guardian_asset_blocks (
  asset_id uuid PRIMARY KEY,
  tenant_id text NOT NULL,
  level text NOT NULL CHECK (level IN ('global', 'tenant', 'brand', 'platform', 'provider', 'destination')),
  key text NOT NULL CHECK (length(key) BETWEEN 1 AND 500),
  everyone boolean NOT NULL DEFAULT false,  -- an entry of the platform: it blocks every client, and names none
  starts_on date NULL,  -- the first day on which nothing that depends on it may run; NULL: no block
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (level <> 'global' OR key = '*'),
  CHECK (everyone OR level <> 'global'),
  CHECK (NOT everyone OR level IN ('global', 'platform', 'provider')),
  FOREIGN KEY (tenant_id, asset_id) REFERENCES guardian_assets (tenant_id, asset_id)
);
CREATE INDEX guardian_asset_blocks_due ON guardian_asset_blocks (starts_on) WHERE starts_on IS NOT NULL;

CREATE TABLE guardian_destination_checks (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  url text NOT NULL CHECK (url ~ '^https://' AND length(url) <= 500),
  result text NOT NULL CHECK (result IN ('healthy', 'unhealthy', 'not_checked')),
  code text NOT NULL CHECK (length(code) BETWEEN 1 AND 60),
  http_status integer NULL,
  redirects integer NULL CHECK (redirects >= 0),
  final_host text NULL CHECK (length(final_host) <= 253),
  certificate_ends_at timestamptz NULL,
  mobile_ready boolean NULL,
  duration_ms integer NULL CHECK (duration_ms >= 0),
  stand_in boolean NOT NULL,
  {_who('checked_by')},
  checked_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX guardian_destination_checks_last ON guardian_destination_checks (tenant_id, brand_id, url, seq DESC);

CREATE TABLE guardian_balances (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  provider_id text NOT NULL CHECK (provider_id ~ '^[a-z][a-z0-9_-]{{0,63}}$'),
  unit text NOT NULL CHECK (unit IN ('usd_micro', 'credits')),
  amount bigint NOT NULL CHECK (amount >= 0),
  as_of timestamptz NOT NULL,
  person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  proof text NOT NULL CHECK (length(btrim(proof)) BETWEEN 5 AND 500),
  {_who('recorded_by')},
  recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (as_of <= recorded_at + interval '5 minutes')
);
CREATE INDEX guardian_balances_last ON guardian_balances (tenant_id, provider_id, as_of DESC, seq DESC);

CREATE TABLE guardian_incidents (
  incident_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL,
  title text NOT NULL CHECK (length(btrim(title)) BETWEEN 5 AND 160),
  severity text NOT NULL CHECK (severity IN ('warning', 'critical')),
  what_happened text NOT NULL CHECK (length(btrim(what_happened)) BETWEEN 10 AND 2000),
  scope_level text NOT NULL CHECK (scope_level IN ('global', 'tenant', 'brand', 'platform', 'provider')),
  scope_key text NOT NULL CHECK (length(scope_key) BETWEEN 1 AND 200),
  alert_id uuid NULL,
  state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'repaired', 'closed')),
  pause_ref text NULL CHECK (length(pause_ref) BETWEEN 1 AND 200),   -- the pause of core.work_control while work is stopped
  {_who('opened_by')},
  opened_key text NOT NULL CHECK (length(opened_key) BETWEEN 1 AND 200),
  opened_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  repair text NULL CHECK (length(btrim(repair)) BETWEEN 10 AND 2000),
  repair_proof text NULL CHECK (length(btrim(repair_proof)) BETWEEN 5 AND 500),
  cause text NULL CHECK (cause IN ('provider', 'connection', 'content', 'software', 'server', 'person', 'other')),
  repaired_by text NULL,
  repaired_key text NULL,
  repaired_at timestamptz NULL,
  close_note text NULL CHECK (length(btrim(close_note)) BETWEEN 5 AND 1000),
  closed_by text NULL,
  closed_key text NULL,
  closed_at timestamptz NULL,
  CHECK ((state = 'open') = (repaired_at IS NULL)),
  CHECK (state = 'open' OR (repair IS NOT NULL AND repair_proof IS NOT NULL AND repaired_by IS NOT NULL AND cause IS NOT NULL
                            AND repaired_key IS NOT NULL)),
  CHECK ((state = 'closed') = (closed_at IS NOT NULL)),
  -- two people: whoever closes it neither opened nor repaired it. Closing leaves stopped work stopped (pause_ref may stay).
  CHECK (state <> 'closed' OR (closed_by IS NOT NULL AND closed_key IS NOT NULL AND close_note IS NOT NULL
         AND closed_key <> opened_key AND closed_key <> repaired_key AND closed_by <> opened_by
         AND closed_by <> repaired_by)),
  UNIQUE (tenant_id, incident_id)
);
CREATE INDEX guardian_incidents_feed ON guardian_incidents (tenant_id, state, opened_at DESC);

CREATE TABLE guardian_incident_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  incident_id uuid NOT NULL,
  event text NOT NULL CHECK (event IN ('opened', 'work_stopped', 'note', 'repaired', 'repair_refused', 'work_released', 'closed')),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(detail) = 'object'),
  {_who('actor')},
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (tenant_id, incident_id) REFERENCES guardian_incidents (tenant_id, incident_id)
);
CREATE INDEX guardian_incident_events_incident ON guardian_incident_events (tenant_id, incident_id, seq);

CREATE TABLE guardian_receivers (
  receiver_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  kind text NOT NULL CHECK (kind IN ('telegram', 'webhook')),
  name text NOT NULL CHECK (length(btrim(name)) BETWEEN 2 AND 120),
  secret_name text NOT NULL CHECK (secret_name ~ '^BN_ALERT_[A-Z0-9_]{{2,60}}$'),
  target_name text NULL CHECK (target_name ~ '^BN_ALERT_[A-Z0-9_]{{2,60}}$'),
  min_severity text NOT NULL DEFAULT 'critical' CHECK (min_severity IN ('warning', 'critical')),
  enabled boolean NOT NULL DEFAULT false,
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  {_who('updated_by')},
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((kind = 'telegram') = (target_name IS NOT NULL)),
  UNIQUE (tenant_id, name),
  UNIQUE (tenant_id, receiver_id)
);

CREATE TABLE guardian_deliveries (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  receiver_id uuid NOT NULL,
  alert_id uuid NULL,
  alert_tenant text NULL,
  result text NOT NULL CHECK (result IN ('delivered', 'failed', 'not_sent')),
  code text NOT NULL CHECK (length(code) BETWEEN 1 AND 60),
  receipt text NULL CHECK (length(receipt) <= 200),
  stand_in boolean NOT NULL,
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (tenant_id, receiver_id) REFERENCES guardian_receivers (tenant_id, receiver_id)
);
CREATE INDEX guardian_deliveries_last ON guardian_deliveries (tenant_id, receiver_id, seq DESC);

CREATE TABLE guardian_endings (
  seq bigserial PRIMARY KEY,
  ending_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('approval', 'right')),
  ref text NOT NULL CHECK (length(ref) BETWEEN 1 AND 200),          -- the approval, or the decision about the right
  subject text NOT NULL CHECK (length(subject) BETWEEN 1 AND 200),  -- the hash of the content or of the file
  why text NOT NULL CHECK (why IN ('expired', 'revoked')),
  ended_at timestamptz NOT NULL,
  recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, kind, ref, ended_at),
  UNIQUE (tenant_id, ending_id)
);

CREATE TABLE guardian_end_items (
  item_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  ending_id uuid NOT NULL,
  job_id uuid NOT NULL,
  platform text NOT NULL CHECK (length(platform) BETWEEN 1 AND 40),
  platform_ref text NULL CHECK (length(platform_ref) <= 120),
  todo text NOT NULL CHECK (todo IN ('take_down_or_renew', 'find_out')),
  state text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'reported', 'settled')),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  outcome text NULL CHECK (outcome IN ('taken_down', 'renewed', 'never_public')),
  report_note text NULL CHECK (length(btrim(report_note)) BETWEEN 5 AND 500),
  observed_at timestamptz NULL,
  reported_by text NULL,
  reported_key text NULL,
  settled_by text NULL,
  settled_key text NULL,
  settled_at timestamptz NULL,
  CHECK (state = 'open' OR (outcome IS NOT NULL AND report_note IS NOT NULL AND observed_at IS NOT NULL AND reported_by IS NOT NULL
                            AND reported_key IS NOT NULL)),
  CHECK ((state = 'settled') = (settled_at IS NOT NULL)),
  CHECK (state <> 'settled' OR (settled_by IS NOT NULL AND settled_key IS NOT NULL AND settled_key <> reported_key
                                AND settled_by <> reported_by)),
  UNIQUE (tenant_id, ending_id, job_id),
  FOREIGN KEY (tenant_id, ending_id) REFERENCES guardian_endings (tenant_id, ending_id)
);
CREATE INDEX guardian_end_items_open ON guardian_end_items (tenant_id, brand_id, created_at) WHERE state <> 'settled';

CREATE FUNCTION guardian_end_items_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.state = 'settled' THEN RAISE EXCEPTION 'a settled entry never changes'; END IF;
  IF OLD.state = 'open' AND NEW.state = 'settled' THEN RAISE EXCEPTION 'an entry is settled after a report'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER guardian_end_items_guard BEFORE UPDATE ON guardian_end_items FOR EACH ROW EXECUTE FUNCTION guardian_end_items_guard();

CREATE FUNCTION guardian_alerts_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.state = 'resolved' THEN RAISE EXCEPTION 'a resolved alert never changes; the same trouble opens a new one'; END IF;
  RETURN NEW;
END $$;
CREATE FUNCTION guardian_incidents_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  -- stopped work may be let go on later, as an action of its own; nothing else of a closed incident changes
  IF OLD.state = 'closed' AND NOT (OLD.pause_ref IS NOT NULL AND NEW.pause_ref IS NULL
      AND to_jsonb(NEW) - 'pause_ref' = to_jsonb(OLD) - 'pause_ref') THEN
    RAISE EXCEPTION 'a closed incident never changes';
  END IF;
  IF OLD.state = 'open' AND NEW.state = 'closed' THEN RAISE EXCEPTION 'an incident is closed after its repair'; END IF;
  RETURN NEW;
END $$;
CREATE FUNCTION guardian_assets_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.retired_at IS NOT NULL THEN RAISE EXCEPTION 'a retired entry never changes'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER guardian_alerts_guard BEFORE UPDATE ON guardian_alerts FOR EACH ROW EXECUTE FUNCTION guardian_alerts_guard();
CREATE TRIGGER guardian_incidents_guard BEFORE UPDATE ON guardian_incidents FOR EACH ROW EXECUTE FUNCTION guardian_incidents_guard();
CREATE TRIGGER guardian_assets_guard BEFORE UPDATE ON guardian_assets FOR EACH ROW EXECUTE FUNCTION guardian_assets_guard();

CREATE FUNCTION guardian_measurements_keep() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.measured_at > clock_timestamp() - interval '60 days' THEN
    RAISE EXCEPTION 'measurements are kept for at least 60 days';
  END IF;
  RETURN OLD;
END $$;
CREATE TRIGGER guardian_measurements_no_update BEFORE UPDATE ON guardian_measurements FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER guardian_measurements_keep BEFORE DELETE ON guardian_measurements FOR EACH ROW EXECUTE FUNCTION guardian_measurements_keep();

ALTER TABLE automation_runs ADD COLUMN priority smallint NOT NULL DEFAULT 2 CHECK (priority BETWEEN 0 AND 3);
CREATE INDEX automation_runs_waiting ON automation_runs (tenant_id, priority, created_at) WHERE status = 'queued';

-- Running and waiting work of the whole installation, as counts per priority. No client is named.
CREATE FUNCTION automation_load() RETURNS TABLE (priority smallint, running bigint, waiting bigint, oldest_waiting_s double precision,
    clients_without_place bigint)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE v_clients bigint;
BEGIN
  PERFORM set_config('app.automation_load', 'on', true);
  -- clients that wait for a place and have nothing running; a run that was left behind by a dead process counts for neither
  -- side, and stopped work or a piece in the hands of a person waits for that person
  SELECT count(*) INTO v_clients FROM (SELECT r.tenant_id FROM public.automation_runs r WHERE r.status IN ('running', 'queued')
    GROUP BY r.tenant_id HAVING bool_or(r.status = 'queued' AND r.created_at > clock_timestamp() - interval '1 hour'
        AND coalesce(r.error_code, '') NOT IN ('WORK_PAUSED', 'PIECE_TAKEN_OVER'))
      AND NOT bool_or(r.status = 'running' AND r.started_at > clock_timestamp() - interval '4 hours')) c;
  RETURN QUERY SELECT r.priority, count(*) FILTER (WHERE r.status = 'running' AND r.started_at > clock_timestamp() - interval '4 hours'),
      count(*) FILTER (WHERE r.status = 'queued'),
      extract(epoch FROM clock_timestamp() - min(r.created_at) FILTER (WHERE r.status = 'queued'))::double precision, v_clients
    FROM public.automation_runs r WHERE r.status IN ('running', 'queued') GROUP BY r.priority;
  PERFORM set_config('app.automation_load', '', true);
END $$;
REVOKE ALL ON FUNCTION automation_load() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION automation_load() TO {APP_ROLE};
CREATE POLICY automation_runs_load ON automation_runs FOR SELECT TO {OWNER_ROLE}
  USING (current_setting('app.automation_load', true) = 'on');

ALTER TABLE provider_requests ADD COLUMN provider_code text NULL CHECK (length(provider_code) <= 80);
ALTER TABLE provider_requests ADD COLUMN http_status integer NULL CHECK (http_status BETWEEN 100 AND 599);
ALTER TABLE provider_requests ADD COLUMN retry_after_s double precision NULL CHECK (retry_after_s >= 0);
CREATE INDEX provider_requests_errors ON provider_requests (tenant_id, updated_at DESC) WHERE error_kind IS NOT NULL;
"""

APPEND_ONLY = ("guardian_alert_events", "guardian_asset_events", "guardian_destination_checks", "guardian_balances",
               "guardian_incident_events", "guardian_deliveries", "guardian_endings")
# What the application may change on a row that exists. The identity and the client of a row are in none of these lists.
CHANGES = {
    "guardian_alerts": "severity, level, title, detail, action, link, state, last_seen_at, occurrences, notified_at,"
                       " notify_count, seen_at, seen_by, resolved_at, resolved_by, resolution",
    "guardian_assets": "vendor, owner_name, secret_name, end_known, ends_on, auto_renew, payment, proof, proof_on,"
                       " blocks_level, blocks_key, retired_at, version, updated_at",
    "guardian_asset_blocks": "level, key, everyone, starts_on, updated_at",
    "guardian_incidents": "state, pause_ref, repair, repair_proof, cause, repaired_by, repaired_key, repaired_at, close_note,"
                          " closed_by, closed_key, closed_at",
    "guardian_end_items": "state, outcome, report_note, observed_at, reported_by, reported_key, settled_by, settled_key, settled_at",
    "guardian_receivers": "min_severity, enabled, version, updated_by, updated_at",
}
TABLES = (*CHANGES, *APPEND_ONLY, "guardian_measurements")
# A block of the whole installation names no client: the checks of every client may read it.
SHARED = f"({MINE} OR (everyone AND coalesce(current_setting('app.tenant_id', true), '') <> ''))"


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_read ON {t} FOR SELECT USING ({SHARED if t == 'guardian_asset_blocks' else MINE})")
        op.execute(f"CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK ({MINE})")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    for t in APPEND_ONLY:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    for t, cols in CHANGES.items():
        op.execute(f"CREATE POLICY {t}_change ON {t} FOR UPDATE USING ({MINE}) WITH CHECK ({MINE})")
        op.execute(f"GRANT UPDATE ({cols}) ON {t} TO {APP_ROLE}")
        op.execute(f"CREATE TRIGGER {t}_no_delete BEFORE DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE POLICY guardian_measurements_prune ON guardian_measurements FOR DELETE USING ({MINE})")
    op.execute(f"GRANT DELETE ON guardian_measurements TO {APP_ROLE}")
    for t in (*APPEND_ONLY, "guardian_measurements"):
        op.execute(f"GRANT USAGE ON SEQUENCE {t}_seq_seq TO {APP_ROLE}")
    # 0067: a person who may see chosen brands only reads chosen brands only, here as everywhere (it stands before or after)
    op.execute("DO $$ BEGIN IF to_regprocedure('apply_access_scope()') IS NOT NULL THEN PERFORM apply_access_scope(); END IF; END $$")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    rows = " OR ".join(f"EXISTS (SELECT 1 FROM {t})" for t in TABLES)
    op.execute(f"""
    DO $$
    BEGIN
      IF {rows} THEN
        RAISE EXCEPTION 'GUARDIAN_RECORDS_PRESENT: 0069 cannot be downgraded while records exist (nothing is deleted)';
      END IF;
    END $$;
    """)
    op.execute("ALTER TABLE provider_requests DROP COLUMN provider_code, DROP COLUMN http_status, DROP COLUMN retry_after_s")
    op.execute("DROP INDEX provider_requests_errors")
    op.execute("DROP POLICY automation_runs_load ON automation_runs")
    op.execute("DROP FUNCTION automation_load()")
    op.execute("ALTER TABLE automation_runs DROP COLUMN priority")
    for t in ("guardian_end_items", "guardian_endings", "guardian_deliveries", "guardian_receivers",
              "guardian_incident_events", "guardian_incidents",
              "guardian_balances", "guardian_destination_checks", "guardian_asset_blocks", "guardian_asset_events",
              "guardian_assets", "guardian_measurements", "guardian_alert_events", "guardian_alerts"):
        op.execute(f"DROP TABLE {t}")
    for f in ("end_items_guard", "alerts_guard", "incidents_guard", "assets_guard", "measurements_keep"):
        op.execute(f"DROP FUNCTION guardian_{f}()")
