"""Mission 47 (PROPOSED; closed by default): uploads to YouTube by the application itself. Additive.

``manual_releases`` gets a second way. ``by_hand`` (every row so far) keeps every rule it had: a person posts and records the link.
``application``: the same request, independent review and GO of three people, for exactly this file, channel, visibility and time, and the
publisher worker sends it. Such a release is used up only together with a row in ``application_uploads``, so it names no person who posted.

``upload_authorizations`` and ``upload_authorization_ends``: the standing authorization of a named person for one channel and format (or one
automation there) and the category of the brand, with a number per day and in all, a visibility and an end of at most 92 days. Append-only; an
end is a row of its own.

``application_uploads``: one row per job the application sends, written before the first byte. The database itself refuses a row without a
running trial or a passed one, a second trial upload, a trial that is not private, a GO that does not name exactly this, and an authorization
that ended, ran out, is used up or names another category than the brand has now; an upload on an authorization names the AI verdict it rests on.
``publication_jobs_real_guard`` accepts this row as the second way to a real publication.

Three functions for the loops of the publisher worker return ids of every client and nothing else (as ``publication_jobs_to_look_up``, 0051).

Downgrade: refused while an authorization, an upload or a release of the new way is recorded (nothing is deleted).

Revision ID: 0127_application_uploads
Revises: 0124_work_exceptions
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0127_application_uploads"
down_revision = "0124_work_exceptions"
branch_labels = None
depends_on = None

_DB = load_settings().db
APP_ROLE, OWNER_ROLE = _DB.app_role, _DB.owner_role
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
GRANTS, ENDS, UPLOADS = "upload_authorizations", "upload_authorization_ends", "application_uploads"
SHA = "^[0-9a-f]{64}$"
SEEN = "'private', 'unlisted', 'public'"
CHANNEL = "^UC[A-Za-z0-9_-]{22}$"
FUNCTIONS = ("application_uploads_due(integer, integer)", "application_uploads_open(integer)", "youtube_channels_to_read(integer)")
LOOKED_AT = ("manual_releases", GRANTS, ENDS, UPLOADS, "youtube_connections")
SWITCH = "app.publication_lookup"  # 0051: open only inside the functions that return ids to the worker

REAL_GUARD = """
CREATE OR REPLACE FUNCTION publication_jobs_real_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.synthetic IS DISTINCT FROM OLD.synthetic
      OR (NEW.platform IN ('whatsapp', 'youtube') AND NOT NEW.synthetic AND NEW.state = 'PUBLISHED' AND OLD.state <> 'PUBLISHED'))
     AND (NEW.synthetic OR NOT (EXISTS (SELECT 1 FROM manual_releases r WHERE r.tenant_id = NEW.tenant_id
          AND r.job_id = NEW.job_id AND r.state = 'PLACED'){also})) THEN
    RAISE EXCEPTION 'a real publication needs its placed release' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
"""
ALSO = f""" OR (NEW.platform = 'youtube' AND EXISTS (SELECT 1 FROM {UPLOADS} u WHERE u.tenant_id = NEW.tenant_id
          AND u.job_id = NEW.job_id AND u.state = 'SENDING'))"""

DDL = f"""
ALTER TABLE manual_releases
  ADD COLUMN way text NOT NULL DEFAULT 'by_hand' CHECK (way IN ('by_hand', 'application')),
  ADD COLUMN planned_at timestamptz NULL,
  ADD COLUMN visibility text NULL CHECK (visibility IN ({SEEN})),
  ADD CONSTRAINT manual_releases_way_names CHECK (CASE way WHEN 'by_hand' THEN planned_at IS NULL AND visibility IS NULL
    ELSE platform = 'youtube' AND visibility IS NOT NULL AND placer_key IS NULL END);

CREATE TABLE {GRANTS} (
  authorization_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  property_id text NOT NULL,
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  channel_id text NOT NULL CHECK (channel_id ~ '{CHANNEL}'),
  format text NOT NULL CHECK (format IN ('short_video', 'long_video')),
  automation_id uuid NULL REFERENCES automations(automation_id),
  category_id uuid NOT NULL REFERENCES taxonomy_nodes(node_id),
  visibility text NOT NULL CHECK (visibility IN ({SEEN})),
  per_day integer NOT NULL CHECK (per_day BETWEEN 1 AND 20),
  in_all integer NOT NULL CHECK (in_all BETWEEN 1 AND 500),
  environment text NOT NULL CHECK (environment IN ('staging', 'production')),
  given_by text NOT NULL CHECK (length(given_by) BETWEEN 1 AND 200),
  giver_key text NOT NULL CHECK (giver_key ~ '^user:'),
  session_id text NOT NULL CHECK (length(session_id) BETWEEN 1 AND 64),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  evidence_ref text NOT NULL CHECK (length(evidence_ref) BETWEEN 3 AND 300),
  evidence_sha256 text NOT NULL CHECK (evidence_sha256 ~ '{SHA}'),
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (per_day <= in_all),
  CHECK (expires_at > created_at AND expires_at <= created_at + interval '92 days')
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
  channel_id text NOT NULL CHECK (channel_id ~ '{CHANNEL}'),
  visibility text NOT NULL CHECK (visibility IN ({SEEN})),
  planned_at timestamptz NULL,
  channel_day date NOT NULL,
  state text NOT NULL CHECK (state IN ('SENDING', 'PUBLISHED', 'NOT_SENT')),
  video_id text NULL CHECK (video_id ~ '^[A-Za-z0-9_-]{{11}}$'),
  seen_visibility text NULL CHECK (seen_visibility IN ({SEEN})),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  ended_at timestamptz NULL,
  CHECK ((basis = 'GO') = (release_id IS NOT NULL) AND (basis = 'STANDING') = (authorization_id IS NOT NULL)),
  CONSTRAINT {UPLOADS}_canary CHECK (NOT canary OR (basis = 'GO' AND visibility = 'private')),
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

CREATE FUNCTION {UPLOADS}_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE j publication_jobs%ROWTYPE; r release_records%ROWTYPE; g {GRANTS}%ROWTYPE; used bigint; today bigint;
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF OLD.state <> 'SENDING' OR NEW.state NOT IN ('PUBLISHED', 'NOT_SENT')
       OR (to_jsonb(NEW) - ARRAY['state', 'video_id', 'seen_visibility', 'ended_at'])
          IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['state', 'video_id', 'seen_visibility', 'ended_at']) THEN
      RAISE EXCEPTION 'an upload is only closed, once' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  PERFORM pg_advisory_xact_lock(hashtext('upload:' || coalesce(NEW.authorization_id, NEW.record_id)::text));
  SELECT * INTO j FROM publication_jobs WHERE job_id = NEW.job_id;
  IF NEW.state <> 'SENDING' OR j.job_id IS NULL OR j.platform <> 'youtube' OR j.state NOT IN ('PENDING', 'HELD', 'FAILED_RETRYABLE')
     OR (j.tenant_id, j.brand_id, j.property_id, j.account_id, j.asset_sha256) IS DISTINCT FROM
        (NEW.tenant_id, NEW.brand_id, NEW.property_id, NEW.account_id, NEW.asset_sha256)
     OR j.not_before IS DISTINCT FROM NEW.planned_at OR coalesce(j.content->>'privacy_status', 'private') <> NEW.visibility THEN
    RAISE EXCEPTION 'an upload is for exactly its job' USING ERRCODE = 'check_violation';
  END IF;
  SELECT * INTO r FROM release_records WHERE release_id = NEW.record_id;
  IF r.release_id IS NULL OR (r.scope_tenant, r.scope_brand, r.scope_property, r.platform, r.manifest_sha256) IS DISTINCT FROM
       (NEW.tenant_id, NEW.brand_id, NEW.property_id, 'youtube', NEW.manifest_sha256)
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
        AND m.channel_url = 'https://www.youtube.com/channel/' || NEW.channel_id) THEN
      RAISE EXCEPTION 'no GO names exactly this upload' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  SELECT * INTO g FROM {GRANTS} WHERE authorization_id = NEW.authorization_id;
  IF g.authorization_id IS NULL OR g.expires_at <= clock_timestamp() OR NEW.planned_at < g.created_at
     OR (g.tenant_id, g.brand_id, g.property_id, g.account_id, g.channel_id, g.format, g.visibility) IS DISTINCT FROM
        (NEW.tenant_id, NEW.brand_id, NEW.property_id, NEW.account_id, NEW.channel_id, j.format, NEW.visibility)
     OR EXISTS (SELECT 1 FROM {ENDS} e WHERE e.authorization_id = NEW.authorization_id)
     OR NOT EXISTS (SELECT 1 FROM brand_niche_selections n WHERE n.tenant_id = NEW.tenant_id AND n.brand_id = NEW.brand_id
                    AND n.status = 'active' AND n.is_primary AND n.node_id = g.category_id) THEN
    RAISE EXCEPTION 'no standing authorization covers this upload' USING ERRCODE = 'check_violation';
  END IF;
  SELECT count(*), count(*) FILTER (WHERE channel_day = NEW.channel_day) INTO used, today FROM {UPLOADS}
   WHERE authorization_id = NEW.authorization_id AND state <> 'NOT_SENT';
  IF used >= g.in_all OR today >= g.per_day THEN
    RAISE EXCEPTION 'the standing authorization is used up' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER {UPLOADS}_guard BEFORE INSERT OR UPDATE ON {UPLOADS} FOR EACH ROW EXECUTE FUNCTION {UPLOADS}_guard();
CREATE TRIGGER {UPLOADS}_no_delete BEFORE DELETE ON {UPLOADS} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {GRANTS}_append_only BEFORE UPDATE OR DELETE ON {GRANTS} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {ENDS}_append_only BEFORE UPDATE OR DELETE ON {ENDS} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

-- the way, the time and the visibility a release names do not change, and one of the application follows its upload
CREATE FUNCTION manual_releases_way_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.way, NEW.planned_at, NEW.visibility) IS DISTINCT FROM (OLD.way, OLD.planned_at, OLD.visibility) THEN
    RAISE EXCEPTION 'what a release names does not change' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.way = 'application' AND NEW.state IN ('PLACED', 'CLOSED') AND NEW.state <> OLD.state AND NOT EXISTS (
      SELECT 1 FROM {UPLOADS} u WHERE u.release_id = NEW.release_id AND u.state = CASE WHEN NEW.state = 'PLACED' THEN 'SENDING'
        WHEN NEW.outcome = 'PUBLISHED' THEN 'PUBLISHED' ELSE 'NOT_SENT' END) THEN
    RAISE EXCEPTION 'a release of the application follows its upload' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER manual_releases_way_guard BEFORE UPDATE ON manual_releases FOR EACH ROW EXECUTE FUNCTION manual_releases_way_guard();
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
     AND g.account_id = j.account_id AND g.format = j.format AND g.expires_at > clock_timestamp() AND j.not_before >= g.created_at
     AND NOT EXISTS (SELECT 1 FROM public.{ENDS} e WHERE e.authorization_id = g.authorization_id)) s ON true
   WHERE j.platform = 'youtube' AND j.state IN ('PENDING', 'HELD', 'FAILED_RETRYABLE')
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


def _placer(but: str) -> None:
    """0059: a work order that was handed out names the person who has it. The check has the name PostgreSQL gave it."""
    op.execute(f"""
    DO $$ DECLARE n text; BEGIN
      SELECT conname INTO STRICT n FROM pg_constraint WHERE conrelid = 'manual_releases'::regclass AND contype = 'c'
         AND pg_get_constraintdef(oid) LIKE '%PLACED%' AND pg_get_constraintdef(oid) LIKE '%placer_key IS NOT NULL%'
         AND pg_get_constraintdef(oid) NOT LIKE '%reviewer_key%';
      EXECUTE format('ALTER TABLE manual_releases DROP CONSTRAINT %I', n);
      EXECUTE format('ALTER TABLE manual_releases ADD CONSTRAINT %I CHECK (state NOT IN (''PLACED'', ''CLOSED'') OR placer_key IS NOT NULL{but})', n);
    END $$;""")


def upgrade() -> None:
    op.execute(DDL)
    _placer(" OR way = ''application''")
    op.execute(REAL_GUARD.replace("{also}", ALSO))
    for t in (GRANTS, ENDS, UPLOADS):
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
        f"('{t}', 'KEEP', 'what was published, and with whose approval')" for t in (GRANTS, ENDS, UPLOADS)) + " ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    for t in ("manual_releases", GRANTS, UPLOADS):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute(f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {GRANTS}) OR EXISTS (SELECT 1 FROM {UPLOADS}) OR EXISTS (SELECT 1 FROM manual_releases"
               " WHERE way = 'application') THEN RAISE EXCEPTION 'APPLICATION_UPLOADS_PRESENT: 0127 cannot be downgraded while an upload of the"
               " application, or a permission for one, is recorded (nothing is deleted)'; END IF; END $$")
    for f in FUNCTIONS:
        op.execute(f"DROP FUNCTION {f}")
    for t in ("manual_releases", "youtube_connections"):
        op.execute(f"DROP POLICY {t}_lookup ON {t}")
    op.execute(REAL_GUARD.replace("{also}", ""))
    op.execute("DROP TRIGGER manual_releases_way_guard ON manual_releases")
    op.execute("DROP FUNCTION manual_releases_way_guard()")
    _placer("")
    names = ", ".join(f"'{t}'" for t in (GRANTS, ENDS, UPLOADS))
    _rules(f"DELETE FROM privacy_rules WHERE table_name IN ({names})")
    op.execute(f"DROP TABLE {UPLOADS}, {ENDS}, {GRANTS}")
    op.execute(f"DROP FUNCTION {UPLOADS}_guard()")
    op.execute("ALTER TABLE manual_releases DROP CONSTRAINT manual_releases_way_names, DROP COLUMN way, DROP COLUMN planned_at, DROP COLUMN visibility")
    op.execute("ALTER TABLE manual_releases FORCE ROW LEVEL SECURITY")
