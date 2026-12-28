"""Mission 47 (PROPOSED; closed by default): uploads to YouTube by the application itself. Additive.

``manual_releases`` gets a second way. ``by_hand`` (every row so far) keeps every rule it had: a person posts and records the link.
``application``: the same request, independent review and GO of three people, for exactly this file, channel, visibility and time, and the
publisher worker sends it. Such a release is used up only together with a row in ``application_uploads``, so it names no person who posted.

``upload_authorizations`` and ``upload_authorization_ends``: the standing authorization of a named person for one channel and format (or one
automation there) and the category of the brand, with a number per day and a visibility. A number in all and an end are possible, not needed: it
counts until it is ended or used up. Append-only; an end is a row of its own. For WhatsApp it covers the hand-over to the person who posts.

``publishing_policies``: what may go out on a channel at all (languages, categories, days, hours, score, age, tries), and its emergency stop.
Append-only versions; the newest one counts. An authorization does nothing without one, and nothing goes out on a channel that is stopped.

``routine_approvals``: why nobody was asked about one ordinary piece: the authorization, the AI verdict and the accepted part of the amendment it
rests on. Written only while that part is in force (``core.amendments``); without it the table stays empty and every piece waits for a person.

``application_uploads``: one row per job the application sends, written before the first byte. The database itself refuses a row without a
running trial or a passed one, a second trial upload, a trial that is not private, a GO that does not name exactly this, and an authorization
that ended, ran out, is used up or names another category than the brand has now; an upload on an authorization names the AI verdict it rests on.
``publication_jobs_real_guard`` accepts this row as the second way to a real publication.

Three functions for the loops of the publisher worker return ids of every client and nothing else (as ``publication_jobs_to_look_up``, 0051).

Downgrade: refused while an authorization, an upload or a release of the new way is recorded (nothing is deleted).

Revision ID: 0127_application_uploads
Revises: 0132_provider_keys
"""

import json

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0127_application_uploads"
down_revision = "0132_provider_keys"
branch_labels = None
depends_on = None

_DB = load_settings().db
APP_ROLE, OWNER_ROLE = _DB.app_role, _DB.owner_role
TENANT = "tenant_id = current_setting('app.tenant_id', true)"


def _quoted(x: dict) -> str:
    return "'" + json.dumps(x).replace("'", "''") + "'"


GRANTS, ENDS, UPLOADS = "upload_authorizations", "upload_authorization_ends", "application_uploads"
POLICIES, ROUTINE = "publishing_policies", "routine_approvals"
NEW = (GRANTS, ENDS, UPLOADS, POLICIES, ROUTINE)
SHA = "^[0-9a-f]{64}$"
SEEN = "'private', 'unlisted', 'public'"
CHANNEL = "^UC[A-Za-z0-9_-]{22}$"
WHATSAPP = r"^https://(www\.)?whatsapp\.com/channel/[A-Za-z0-9]{10,64}$"
# What differs from platform to platform, for the guards below and for ``publishing.routes``. A further adapter replaces this function in a migration of
# its own and adds its platform; a platform that is not named here is refused by every guard. ``sends``: the application publishes there itself.
ROUTES = {
    "youtube": {"sends": True, "formats": ["short_video", "long_video"], "visibilities": ["private", "unlisted", "public"], "first": "private",
                "channel": CHANNEL, "link": "https://www.youtube.com/channel/", "post": "^[A-Za-z0-9_-]{11}$"},
    "whatsapp": {"sends": False, "formats": ["channel_update"], "visibilities": ["public"], "first": "public", "channel": WHATSAPP, "link": "", "post": "^$"}}
ROUTE = f"""
CREATE OR REPLACE FUNCTION publishing_route(p_platform text) RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$ SELECT ({_quoted(ROUTES)})::jsonb -> p_platform $$;
"""
SENDS = "coalesce((public.publishing_route(%s)->>'sends')::boolean, false)"
CLOCK = "^([01][0-9]|2[0-3]):[0-5][0-9]$"
FUNCTIONS = ("application_uploads_due(integer, integer)", "application_uploads_open(integer)", "youtube_channels_to_read(integer)",
             "standing_authorizations_open(integer)")
LOOKED_AT = ("manual_releases", GRANTS, ENDS, UPLOADS, "youtube_connections")
SWITCH = "app.publication_lookup"  # 0051: open only inside the functions that return ids to the worker

REAL_GUARD = """
CREATE OR REPLACE FUNCTION publication_jobs_real_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.synthetic IS DISTINCT FROM OLD.synthetic
      OR ((NEW.platform IN ('whatsapp', 'youtube'){known}) AND NOT NEW.synthetic AND NEW.state = 'PUBLISHED' AND OLD.state <> 'PUBLISHED'))
     AND (NEW.synthetic OR NOT (EXISTS (SELECT 1 FROM manual_releases r WHERE r.tenant_id = NEW.tenant_id
          AND r.job_id = NEW.job_id AND r.state = 'PLACED'){also})) THEN
    RAISE EXCEPTION 'a real publication needs its placed release' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
"""
KNOWN = " OR publishing_route(NEW.platform) IS NOT NULL"
ALSO = f""" OR ({SENDS % 'NEW.platform'} AND EXISTS (SELECT 1 FROM {UPLOADS} u WHERE u.tenant_id = NEW.tenant_id
          AND u.job_id = NEW.job_id AND u.state = 'SENDING'))"""

DDL = ROUTE + f"""
CREATE TABLE {GRANTS} (
  authorization_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  property_id text NOT NULL,
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  platform text NOT NULL,
  channel_id text NOT NULL,
  format text NOT NULL,
  automation_id uuid NULL,  -- no key: this record is kept, the automation goes when a client's data is deleted; checked when it is given
  category_id uuid NOT NULL REFERENCES taxonomy_nodes(node_id),
  visibility text NOT NULL CHECK (visibility IN ({SEEN})),
  per_day integer NOT NULL CHECK (per_day BETWEEN 1 AND 20),
  in_all integer NULL CHECK (in_all BETWEEN 1 AND 5000),
  environment text NOT NULL CHECK (environment IN ('staging', 'production')),
  given_by text NOT NULL CHECK (length(given_by) BETWEEN 1 AND 200),
  giver_key text NOT NULL CHECK (giver_key ~ '^user:'),
  session_id text NOT NULL CHECK (length(session_id) BETWEEN 1 AND 64),
  statement text NOT NULL CHECK (length(statement) BETWEEN 20 AND 1000),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  evidence_ref text NOT NULL CHECK (length(evidence_ref) BETWEEN 3 AND 300),
  evidence_sha256 text NOT NULL CHECK (evidence_sha256 ~ '{SHA}'),
  expires_at timestamptz NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (per_day <= in_all),
  CHECK (expires_at > created_at),
  CONSTRAINT {GRANTS}_place CHECK (publishing_route(platform) IS NOT NULL AND channel_id ~ (publishing_route(platform)->>'channel')
    AND publishing_route(platform)->'formats' ? format AND publishing_route(platform)->'visibilities' ? visibility)
);
CREATE INDEX {GRANTS}_of ON {GRANTS} (tenant_id, account_id, format, created_at DESC);
CREATE TABLE {ENDS} (
  authorization_id uuid PRIMARY KEY REFERENCES {GRANTS}(authorization_id),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  ended_by text NOT NULL CHECK (length(ended_by) BETWEEN 1 AND 200),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE {POLICIES} (
  policy_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  version integer NOT NULL CHECK (version >= 1),
  state text NOT NULL CHECK (state IN ('active', 'paused')),
  languages text[] NULL CHECK (cardinality(languages) >= 1 AND languages <@ ARRAY['en', 'hi']),
  categories uuid[] NULL CHECK (cardinality(categories) BETWEEN 1 AND 50),
  days integer[] NULL CHECK (cardinality(days) >= 1 AND days <@ ARRAY[1, 2, 3, 4, 5, 6, 7]),
  from_time text NULL CHECK (from_time ~ '{CLOCK}'),
  to_time text NULL CHECK (to_time ~ '{CLOCK}'),
  min_score integer NULL CHECK (min_score BETWEEN 0 AND 100),
  needs_logo boolean NOT NULL,
  max_age_days integer NULL CHECK (max_age_days BETWEEN 1 AND 365),
  max_attempts integer NOT NULL CHECK (max_attempts BETWEEN 1 AND 10),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  set_by text NOT NULL CHECK (length(set_by) BETWEEN 1 AND 200),
  setter_key text NOT NULL CHECK (setter_key ~ '^user:'),
  session_id text NOT NULL CHECK (length(session_id) BETWEEN 1 AND 64),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((from_time IS NULL) = (to_time IS NULL) AND from_time IS DISTINCT FROM coalesce(to_time, '-')),
  UNIQUE (account_id, version)
);
CREATE TABLE {ROUTINE} (
  routine_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  approval_id uuid NOT NULL,
  asset_sha256 text NOT NULL CHECK (asset_sha256 ~ '{SHA}'),
  authorization_id uuid NOT NULL REFERENCES {GRANTS}(authorization_id),
  policy_id uuid NOT NULL REFERENCES {POLICIES}(policy_id),
  verdict_ref text NOT NULL CHECK (length(verdict_ref) BETWEEN 1 AND 200),
  amendment_seq bigint NOT NULL,
  amendment_sha256 text NOT NULL CHECK (amendment_sha256 ~ '{SHA}'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (approval_id, account_id, asset_sha256, authorization_id)
);
ALTER TABLE manual_releases
  ADD COLUMN way text NOT NULL DEFAULT 'by_hand' CHECK (way IN ('by_hand', 'application')),
  ADD COLUMN planned_at timestamptz NULL,
  ADD COLUMN visibility text NULL CHECK (visibility IN ({SEEN})),
  ADD COLUMN authorization_id uuid NULL REFERENCES {GRANTS}(authorization_id),
  ADD COLUMN channel_day date NULL,
  ADD CONSTRAINT manual_releases_way_names CHECK (CASE way WHEN 'by_hand' THEN planned_at IS NULL AND visibility IS NULL
    ELSE {SENDS % 'platform'} AND visibility IS NOT NULL AND placer_key IS NULL END),
  ADD CONSTRAINT manual_releases_standing_names CHECK ((authorization_id IS NULL) = (channel_day IS NULL) AND (authorization_id IS NULL OR
    (way = 'by_hand' AND platform = 'whatsapp' AND reviewer_key IS NULL AND go_key IS NULL)));
CREATE INDEX manual_releases_standing ON manual_releases (authorization_id, channel_day) WHERE authorization_id IS NOT NULL;
CREATE TABLE {UPLOADS} (
  upload_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  property_id text NOT NULL,
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  job_id uuid NOT NULL REFERENCES publication_jobs(job_id),
  basis text NOT NULL CHECK (basis IN ('GO', 'STANDING')),
  release_id uuid NULL REFERENCES manual_releases(release_id),
  authorization_id uuid NULL REFERENCES {GRANTS}(authorization_id),
  verdict_ref text NULL CHECK (length(verdict_ref) BETWEEN 1 AND 200),
  record_id uuid NOT NULL REFERENCES release_records(release_id),
  manifest_sha256 text NOT NULL CHECK (manifest_sha256 ~ '{SHA}'),
  canary boolean NOT NULL,
  asset_sha256 text NOT NULL CHECK (asset_sha256 ~ '{SHA}'),
  content_sha256 text NOT NULL CHECK (content_sha256 ~ '{SHA}'),
  channel_id text NOT NULL CHECK (length(channel_id) BETWEEN 1 AND 300),
  visibility text NOT NULL CHECK (visibility IN ({SEEN})),
  planned_at timestamptz NULL,
  channel_day date NOT NULL,
  state text NOT NULL CHECK (state IN ('SENDING', 'PUBLISHED', 'NOT_SENT')),
  video_id text NULL CHECK (length(video_id) BETWEEN 1 AND 300), -- what the platform calls the post
  seen_visibility text NULL CHECK (seen_visibility IN ({SEEN})),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  ended_at timestamptz NULL,
  CHECK ((basis = 'GO') = (release_id IS NOT NULL) AND (basis = 'STANDING') = (authorization_id IS NOT NULL)),
  CONSTRAINT {UPLOADS}_canary CHECK (NOT canary OR basis = 'GO'),
  CHECK (basis = 'GO' OR planned_at IS NOT NULL),
  CHECK ((basis = 'STANDING') = (verdict_ref IS NOT NULL)),
  CHECK ((state = 'SENDING') = (ended_at IS NULL)),
  CHECK ((state = 'PUBLISHED') = (video_id IS NOT NULL))
);
-- the first upload of a place is the single one; one job and one file go out once; a video is the result of one job
CREATE UNIQUE INDEX {UPLOADS}_one_canary ON {UPLOADS} (record_id) WHERE canary AND state <> 'NOT_SENT';
CREATE UNIQUE INDEX {UPLOADS}_one_per_job ON {UPLOADS} (job_id) WHERE state <> 'NOT_SENT';
CREATE UNIQUE INDEX {UPLOADS}_file_once ON {UPLOADS} (tenant_id, account_id, asset_sha256) WHERE state <> 'NOT_SENT';
CREATE UNIQUE INDEX {UPLOADS}_video_once ON {UPLOADS} (video_id) WHERE video_id IS NOT NULL;
CREATE INDEX {UPLOADS}_used ON {UPLOADS} (authorization_id, channel_day) WHERE state <> 'NOT_SENT';

-- why this authorization does not cover one more piece of this place on this day; NULL: it does
CREATE FUNCTION standing_refusal(p_authorization uuid, p_tenant text, p_brand text, p_account text, p_channel text, p_format text, p_seen text, p_day date)
  RETURNS text LANGUAGE plpgsql STABLE AS $$
DECLARE g {GRANTS}%ROWTYPE; used bigint; today bigint;
BEGIN
  SELECT * INTO g FROM {GRANTS} WHERE authorization_id = p_authorization;
  IF g.authorization_id IS NULL OR g.expires_at <= clock_timestamp()
     OR (g.tenant_id, g.brand_id, g.account_id, g.channel_id, g.format, g.visibility) IS DISTINCT FROM (p_tenant, p_brand, p_account, p_channel, p_format, p_seen)
     OR EXISTS (SELECT 1 FROM {ENDS} e WHERE e.authorization_id = p_authorization)
     OR NOT EXISTS (SELECT 1 FROM brand_niche_selections n WHERE n.tenant_id = p_tenant AND n.brand_id = p_brand
                    AND n.status = 'active' AND n.is_primary AND n.node_id = g.category_id) THEN
    RETURN 'no standing authorization covers this';
  END IF;
  IF (SELECT p.state FROM {POLICIES} p WHERE p.account_id = p_account ORDER BY p.version DESC LIMIT 1) IS DISTINCT FROM 'active' THEN
    RETURN 'this channel has no publishing policy, or it is stopped';
  END IF;
  SELECT count(*), count(*) FILTER (WHERE x.day = p_day) INTO used, today FROM (
    SELECT u.channel_day AS day FROM {UPLOADS} u WHERE u.authorization_id = p_authorization AND u.state <> 'NOT_SENT' UNION ALL
    SELECT m.channel_day FROM manual_releases m WHERE m.authorization_id = p_authorization AND (m.state = 'PLACED' OR m.outcome = 'PUBLISHED')) x;
  RETURN CASE WHEN used >= g.in_all OR today >= g.per_day THEN 'the standing authorization is used up' END;
END $$;

CREATE FUNCTION {UPLOADS}_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE j publication_jobs%ROWTYPE; r release_records%ROWTYPE; no text; rt jsonb;
BEGIN
  SELECT * INTO j FROM publication_jobs WHERE job_id = NEW.job_id;
  rt := publishing_route(j.platform);
  IF TG_OP = 'UPDATE' THEN
    IF OLD.state <> 'SENDING' OR NEW.state NOT IN ('PUBLISHED', 'NOT_SENT')
       OR (to_jsonb(NEW) - ARRAY['state', 'video_id', 'seen_visibility', 'ended_at'])
          IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['state', 'video_id', 'seen_visibility', 'ended_at']) THEN
      RAISE EXCEPTION 'an upload is only closed, once' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.video_id IS NOT NULL AND (NEW.video_id ~ (rt->>'post')) IS NOT TRUE THEN
      RAISE EXCEPTION 'this is no post of the platform' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  PERFORM pg_advisory_xact_lock(hashtext('upload:' || coalesce(NEW.authorization_id, NEW.record_id)::text));
  IF NEW.state <> 'SENDING' OR j.job_id IS NULL OR NOT {SENDS % 'j.platform'} OR (NEW.channel_id ~ (rt->>'channel')) IS NOT TRUE
     OR NOT rt->'visibilities' ? NEW.visibility OR (NEW.canary AND NEW.visibility <> rt->>'first') OR j.state NOT IN ('PENDING', 'HELD', 'FAILED_RETRYABLE')
     OR (j.tenant_id, j.brand_id, j.property_id, j.account_id, j.asset_sha256) IS DISTINCT FROM
        (NEW.tenant_id, NEW.brand_id, NEW.property_id, NEW.account_id, NEW.asset_sha256)
     OR j.not_before IS DISTINCT FROM NEW.planned_at OR coalesce(j.content->>'privacy_status', rt->'visibilities'->>0) <> NEW.visibility THEN
    RAISE EXCEPTION 'an upload is for exactly its job' USING ERRCODE = 'check_violation';
  END IF;
  SELECT * INTO r FROM release_records WHERE release_id = NEW.record_id;
  IF r.release_id IS NULL OR (r.scope_tenant, r.scope_brand, r.scope_property, r.platform, r.manifest_sha256) IS DISTINCT FROM
       (NEW.tenant_id, NEW.brand_id, NEW.property_id, j.platform, NEW.manifest_sha256)
     OR r.state NOT IN ('canary', 'passed') OR r.expires_at <= clock_timestamp() OR NEW.canary <> (r.state = 'canary') THEN
    RAISE EXCEPTION 'this place is not released' USING ERRCODE = 'check_violation';
  END IF;
  IF NOT NEW.canary AND NOT EXISTS (SELECT 1 FROM {UPLOADS} u WHERE u.record_id = NEW.record_id AND u.canary AND u.state = 'PUBLISHED') THEN
    RAISE EXCEPTION 'the first upload of this place is not passed' USING ERRCODE = 'check_violation';
  END IF;
  IF EXISTS (SELECT 1 FROM manual_releases m WHERE m.tenant_id = NEW.tenant_id AND m.account_id = NEW.account_id
             AND m.asset_sha256 = NEW.asset_sha256 AND (m.state = 'PLACED' OR m.outcome = 'PUBLISHED')) THEN
    RAISE EXCEPTION 'this file was already posted to this channel' USING ERRCODE = 'unique_violation';
  END IF;
  IF NEW.basis = 'GO' THEN
    IF NOT EXISTS (SELECT 1 FROM manual_releases m WHERE m.release_id = NEW.release_id AND m.way = 'application' AND m.state = 'GO'
        AND m.expires_at > clock_timestamp() AND (m.tenant_id, m.brand_id, m.account_id, m.job_id, m.approval_id, m.asset_sha256,
          m.content_sha256, m.visibility, m.planned_at) IS NOT DISTINCT FROM (NEW.tenant_id, NEW.brand_id, NEW.account_id, NEW.job_id,
          j.approval_id, NEW.asset_sha256, NEW.content_sha256, NEW.visibility, NEW.planned_at)
        AND m.channel_url = (rt->>'link') || NEW.channel_id) THEN
      RAISE EXCEPTION 'no GO names exactly this upload' USING ERRCODE = 'check_violation';
    END IF;
    IF (SELECT p.state FROM {POLICIES} p WHERE p.account_id = NEW.account_id ORDER BY p.version DESC LIMIT 1) = 'paused' THEN
      RAISE EXCEPTION 'this channel is stopped' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  no := standing_refusal(NEW.authorization_id, NEW.tenant_id, NEW.brand_id, NEW.account_id, NEW.channel_id, j.format, NEW.visibility, NEW.channel_day);
  IF no IS NULL AND NOT EXISTS (SELECT 1 FROM {GRANTS} g WHERE g.authorization_id = NEW.authorization_id AND g.property_id = NEW.property_id
      AND g.platform = j.platform AND g.created_at <= NEW.planned_at) THEN
    no := 'no standing authorization covers this';
  END IF;
  IF no IS NOT NULL THEN
    RAISE EXCEPTION '%', no USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;

-- a piece nobody was asked about: still open, ordinary, exactly this version, on an authorization that is in force and that names this channel
CREATE FUNCTION {ROUTINE}_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM approvals a JOIN {GRANTS} g ON g.authorization_id = NEW.authorization_id AND g.tenant_id = a.tenant_id
        AND g.brand_id = a.brand_id AND g.property_id = a.property_id
      JOIN {POLICIES} p ON p.policy_id = NEW.policy_id AND p.account_id = NEW.account_id AND p.state = 'active'
     WHERE a.approval_id = NEW.approval_id AND a.tenant_id = NEW.tenant_id AND a.brand_id = NEW.brand_id AND a.asset_sha256 = NEW.asset_sha256
       AND a.decision = 'PENDING' AND a.risk_class = 'standard' AND a.level NOT LIKE 'L4%' AND g.account_id = NEW.account_id
       AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp())
       AND NOT EXISTS (SELECT 1 FROM {ENDS} e WHERE e.authorization_id = g.authorization_id)
       AND NOT EXISTS (SELECT 1 FROM properties q WHERE q.property_id = a.property_id AND q.risk_class <> 'STANDARD')) THEN
    RAISE EXCEPTION 'a person decides about this piece' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER {ROUTINE}_guard BEFORE INSERT ON {ROUTINE} FOR EACH ROW EXECUTE FUNCTION {ROUTINE}_guard();
CREATE TRIGGER {UPLOADS}_guard BEFORE INSERT OR UPDATE ON {UPLOADS} FOR EACH ROW EXECUTE FUNCTION {UPLOADS}_guard();
CREATE TRIGGER {UPLOADS}_no_delete BEFORE DELETE ON {UPLOADS} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {GRANTS}_append_only BEFORE UPDATE OR DELETE ON {GRANTS} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {ENDS}_append_only BEFORE UPDATE OR DELETE ON {ENDS} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {POLICIES}_append_only BEFORE UPDATE OR DELETE ON {POLICIES} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {ROUTINE}_append_only BEFORE UPDATE OR DELETE ON {ROUTINE} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

-- the way, the time, the visibility and the authorization a release names do not change; one of the application follows its upload, and a
-- hand-over on an authorization is checked like an upload on one
CREATE FUNCTION manual_releases_way_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE no text;
BEGIN
  IF NEW.authorization_id IS NOT NULL AND (TG_OP = 'INSERT' OR (NEW.state = 'PLACED' AND OLD.state <> 'PLACED')) THEN
    PERFORM pg_advisory_xact_lock(hashtext('upload:' || NEW.authorization_id::text));
    no := standing_refusal(NEW.authorization_id, NEW.tenant_id, NEW.brand_id, NEW.account_id, NEW.channel_url, 'channel_update', 'public', NEW.channel_day);
    IF no IS NOT NULL THEN
      RAISE EXCEPTION '%', no USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  IF TG_OP = 'INSERT' THEN
    RETURN NEW;
  END IF;
  IF (NEW.way, NEW.planned_at, NEW.visibility, NEW.authorization_id, NEW.channel_day)
     IS DISTINCT FROM (OLD.way, OLD.planned_at, OLD.visibility, OLD.authorization_id, OLD.channel_day) THEN
    RAISE EXCEPTION 'what a release names does not change' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.way = 'application' AND NEW.state IN ('PLACED', 'CLOSED') AND NEW.state <> OLD.state AND NOT EXISTS (
      SELECT 1 FROM {UPLOADS} u WHERE u.release_id = NEW.release_id AND u.state = CASE WHEN NEW.state = 'PLACED' THEN 'SENDING'
        WHEN NEW.outcome = 'PUBLISHED' THEN 'PUBLISHED' ELSE 'NOT_SENT' END) THEN
    RAISE EXCEPTION 'a release of the application follows its upload' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER manual_releases_way_guard BEFORE INSERT OR UPDATE ON manual_releases FOR EACH ROW EXECUTE FUNCTION manual_releases_way_guard();
"""

WORKER = f"""
CREATE FUNCTION application_uploads_due(p_again_s integer, p_limit integer) RETURNS TABLE (tenant_id text, brand_id text, job_id uuid)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  PERFORM set_config('{SWITCH}', 'on', true);
  RETURN QUERY SELECT j.tenant_id, j.brand_id, j.job_id FROM public.publication_jobs j
   LEFT JOIN LATERAL (SELECT max(m.updated_at) AS said FROM public.manual_releases m WHERE m.job_id = j.job_id AND m.way = 'application'
     AND m.state IN ('GO', 'PLACED') AND m.expires_at > clock_timestamp()) r ON true
   LEFT JOIN LATERAL (SELECT max(g.created_at) AS said FROM public.{GRANTS} g WHERE g.tenant_id = j.tenant_id AND g.brand_id = j.brand_id
     AND g.account_id = j.account_id AND g.format = j.format AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp()) AND j.not_before >= g.created_at
     AND NOT EXISTS (SELECT 1 FROM public.{ENDS} e WHERE e.authorization_id = g.authorization_id)) s ON true
   WHERE {SENDS % 'j.platform'} AND j.state IN ('PENDING', 'HELD', 'FAILED_RETRYABLE')
     AND coalesce(j.not_before, '-infinity') <= clock_timestamp() AND coalesce(j.next_attempt_at, '-infinity') <= clock_timestamp()
     AND (r.said IS NOT NULL OR (s.said IS NOT NULL AND j.not_before > clock_timestamp() - interval '4 hours'))
     AND (j.state <> 'HELD' OR j.updated_at < clock_timestamp() - make_interval(secs => greatest(p_again_s, 0)) OR j.updated_at < r.said)
   ORDER BY j.not_before NULLS FIRST, j.created_at LIMIT least(greatest(coalesce(p_limit, 20), 1), 200);
  PERFORM set_config('{SWITCH}', '', true);
END $$;
CREATE FUNCTION application_uploads_open(p_limit integer) RETURNS TABLE (tenant_id text, brand_id text, job_id uuid)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  PERFORM set_config('{SWITCH}', 'on', true);
  RETURN QUERY SELECT j.tenant_id, j.brand_id, j.job_id FROM public.{UPLOADS} u JOIN public.publication_jobs j ON j.job_id = u.job_id
   WHERE u.state = 'SENDING' AND j.state IN ('PENDING', 'HELD', 'FAILED_RETRYABLE') ORDER BY u.created_at LIMIT least(greatest(coalesce(p_limit, 200), 1), 1000);
  PERFORM set_config('{SWITCH}', '', true);
END $$;
CREATE FUNCTION standing_authorizations_open(p_limit integer) RETURNS TABLE (tenant_id text, brand_id text, authorization_id uuid)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  PERFORM set_config('{SWITCH}', 'on', true);
  RETURN QUERY SELECT g.tenant_id, g.brand_id, g.authorization_id FROM public.{GRANTS} g WHERE {SENDS % 'g.platform'}
     AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp())
     AND NOT EXISTS (SELECT 1 FROM public.{ENDS} e WHERE e.authorization_id = g.authorization_id)
   ORDER BY g.created_at LIMIT least(greatest(coalesce(p_limit, 200), 1), 1000);
  PERFORM set_config('{SWITCH}', '', true);
END $$;
CREATE FUNCTION youtube_channels_to_read(p_limit integer) RETURNS TABLE (tenant_id text, brand_id text, account_id text)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  PERFORM set_config('{SWITCH}', 'on', true);
  RETURN QUERY SELECT c.tenant_id, c.brand_id, c.account_id FROM public.youtube_connections c
   WHERE c.status = 'connected' AND NOT c.synthetic ORDER BY c.tenant_id, c.account_id LIMIT least(greatest(coalesce(p_limit, 200), 1), 1000);
  PERFORM set_config('{SWITCH}', '', true);
END $$;
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def _person(key: str, states: str, but: str) -> None:
    """0059: a release that got this far names the person of the step. The checks have the names PostgreSQL gave them."""
    op.execute(f"""
    DO $$ DECLARE n text; BEGIN
      SELECT conname INTO STRICT n FROM pg_constraint WHERE conrelid = 'manual_releases'::regclass AND contype = 'c'
         AND pg_get_constraintdef(oid) LIKE '%PLACED%' AND pg_get_constraintdef(oid) LIKE '%{key} IS NOT NULL%';
      EXECUTE format('ALTER TABLE manual_releases DROP CONSTRAINT %I', n);
      EXECUTE format('ALTER TABLE manual_releases ADD CONSTRAINT %I CHECK (state NOT IN ({states}) OR {key} IS NOT NULL{but})', n);
    END $$;""")


REVIEWED, GONE, OUT = "''REVIEWED'', ''GO'', ''PLACED'', ''CLOSED''", "''GO'', ''PLACED'', ''CLOSED''", "''PLACED'', ''CLOSED''"
STEPS = "IF NOT ((OLD.state, NEW.state) IN (('REQUESTED', 'REVIEWED'),"
SHORT = "IF NOT ((NEW.authorization_id IS NOT NULL AND (OLD.state, NEW.state) = ('REQUESTED', 'PLACED')) OR (OLD.state, NEW.state) IN (('REQUESTED', 'REVIEWED'),"


def _steps(old: str, new: str) -> None:
    """0059: the steps of a release. On an authorization the hand-over follows the request; every other release keeps its steps."""
    op.execute(f"""
    DO $$ DECLARE d text := pg_get_functiondef('manual_releases_guard()'::regprocedure); BEGIN
      IF position($x${old}$x$ in d) = 0 THEN RAISE EXCEPTION 'manual_releases_guard is not the one this migration knows'; END IF;
      EXECUTE replace(d, $x${old}$x$, $x${new}$x$);
    END $$;""")


def upgrade() -> None:
    op.execute(DDL)
    _person("placer_key", OUT, " OR way = ''application''")
    _person("reviewer_key", REVIEWED, " OR authorization_id IS NOT NULL")
    _person("go_key", GONE, " OR authorization_id IS NOT NULL")
    _steps(STEPS, SHORT)
    op.execute(REAL_GUARD.replace("{also}", ALSO).replace("{known}", KNOWN))
    for t in NEW:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT}) WITH CHECK ({TENANT})")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (state, video_id, seen_visibility, ended_at) ON {UPLOADS} TO {APP_ROLE}")
    op.execute(WORKER)
    for t in LOOKED_AT:
        op.execute(f'CREATE POLICY {t}_lookup ON {t} FOR SELECT TO "{OWNER_ROLE}" USING (current_setting(\'{SWITCH}\', true) = \'on\')')
    for f in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION {f} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {f} TO {APP_ROLE}")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES " + ", ".join(
        f"('{t}', 'KEEP', 'what was published, and with whose approval')" for t in NEW) + " ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    for t in ("manual_releases", GRANTS, UPLOADS, POLICIES, ROUTINE):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute(f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {GRANTS}) OR EXISTS (SELECT 1 FROM {UPLOADS}) OR EXISTS (SELECT 1 FROM {POLICIES}) OR EXISTS (SELECT 1 FROM manual_releases"
               " WHERE way = 'application') THEN RAISE EXCEPTION 'APPLICATION_UPLOADS_PRESENT: 0127 cannot be downgraded while an upload of the"
               " application, or a permission for one, is recorded (nothing is deleted)'; END IF; END $$")
    for f in FUNCTIONS:
        op.execute(f"DROP FUNCTION {f}")
    for t in ("manual_releases", "youtube_connections"):
        op.execute(f"DROP POLICY {t}_lookup ON {t}")
    op.execute(REAL_GUARD.replace("{also}", "").replace("{known}", ""))
    op.execute("DROP TRIGGER manual_releases_way_guard ON manual_releases")
    op.execute("DROP FUNCTION manual_releases_way_guard()")
    _steps(SHORT, STEPS)
    _person("placer_key", OUT, "")
    _person("reviewer_key", REVIEWED, "")
    _person("go_key", GONE, "")
    names = ", ".join(f"'{t}'" for t in NEW)
    _rules(f"DELETE FROM privacy_rules WHERE table_name IN ({names})")
    op.execute("ALTER TABLE manual_releases DROP CONSTRAINT manual_releases_way_names, DROP CONSTRAINT manual_releases_standing_names, DROP COLUMN way,"
               " DROP COLUMN planned_at, DROP COLUMN visibility, DROP COLUMN authorization_id, DROP COLUMN channel_day")
    op.execute(f"DROP TABLE {UPLOADS}, {ROUTINE}, {POLICIES}, {ENDS}, {GRANTS}")
    op.execute(f"DROP FUNCTION {UPLOADS}_guard()")
    op.execute(f"DROP FUNCTION {ROUTINE}_guard()")
    op.execute("DROP FUNCTION standing_refusal(uuid, text, text, text, text, text, text, date)")
    op.execute("DROP FUNCTION publishing_route(text)")
    op.execute("ALTER TABLE manual_releases FORCE ROW LEVEL SECURITY")
