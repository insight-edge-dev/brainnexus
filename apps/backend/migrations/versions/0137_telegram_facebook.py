"""Mission 48 (T07, T51; PROPOSED, beyond RC4; switched off as shipped): Telegram channels and Facebook Pages as publishing routes. Additive.

``publishing_route`` (0127) learns the two platforms, so every guard of 0127 counts for them without a change: the single first upload of a place, the
GO that names exactly one piece, the standing permission, the daily number, one post per job and per file. YouTube and WhatsApp keep their entries.
``manual_releases`` accepts the form of a channel link and of a post link of the two, and a decision about media rights can name them as uses.

``channel_connections``: the one channel or Page an account is bound to, what the platform itself says the bot or the app may do there, and the
reference of the key in the vault. One channel is connected once in the whole installation. Never deleted by the application.
``channel_oauth_sessions``: a sign-in at Facebook: only the checksum of its state, used once, and the choice of the Page that follows it.
``channel_sends``: written before the request that can make a post exist, and closed with what the platform answered. The database keeps one job from
having two of them: while one is unclear or done, no other attempt can begin.
``channel_readings``: figures exactly as the platform reported them. What it did not report is named as not reported, never as zero. Append-only.

``channel_connections_to_read`` returns ids of connected channels to the publisher worker and nothing else (as ``youtube_channels_to_read``, 0127).

Downgrade: refused while a connection, a send, a release or a right of one of the two platforms is recorded (nothing is deleted).

Revision ID: 0137_telegram_facebook
Revises: 0135_release_roles
"""

import json

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0137_telegram_facebook"
down_revision = "0135_release_roles"
branch_labels = None
depends_on = None

_DB = load_settings().db
APP_ROLE, OWNER_ROLE = _DB.app_role, _DB.owner_role
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
SWITCH = "app.publication_lookup"  # 0051: open only inside the functions that return ids to the worker
REF = "^vault://[a-z0-9][a-z0-9_./-]{2,199}$"
SHA = "^[0-9a-f]{64}$"
CONNECTIONS, SESSIONS, SENDS, READINGS = "channel_connections", "channel_oauth_sessions", "channel_sends", "channel_readings"
NEW = (CONNECTIONS, SESSIONS, SENDS, READINGS)
LOOKUP = "channel_connections_to_read(integer)"

WHATSAPP = r"^https://(www\.)?whatsapp\.com/channel/[A-Za-z0-9]{10,64}$"
BEFORE = {  # as 0127 made it
    "youtube": {"sends": True, "formats": ["short_video", "long_video"], "visibilities": ["private", "unlisted", "public"], "first": "private",
                "channel": "^UC[A-Za-z0-9_-]{22}$", "link": "https://www.youtube.com/channel/", "post": "^[A-Za-z0-9_-]{11}$"},
    "whatsapp": {"sends": False, "formats": ["channel_update"], "visibilities": ["public"], "first": "public", "channel": WHATSAPP, "link": "", "post": "^$"}}
# Telegram: the channel is the number in its links (t.me/c/<number>), the post is <chat id of the Bot API>:<message id>. A post is public at once.
# Facebook: the channel is the id of the Page, the post is the id Facebook gave it. "private" is a post that is not published on the Page.
AFTER = {**BEFORE,
         "telegram": {"sends": True, "formats": ["text_post", "static_post", "carousel", "short_video", "long_video"], "visibilities": ["public"],
                      "first": "public", "channel": "^[1-9][0-9]{0,11}$", "link": "https://t.me/c/", "post": "^-1[0-9]{12}:[1-9][0-9]{0,9}$"},
         "facebook": {"sends": True, "formats": ["text_post", "static_post", "carousel", "short_video"], "visibilities": ["private", "public"],
                      "first": "private", "channel": "^[0-9]{5,20}$", "link": "https://www.facebook.com/", "post": "^[0-9]{5,20}(_[0-9]{5,20})?$"}}
WA = "^https://(www[.])?whatsapp[.]com/channel/[A-Za-z0-9]{10,64}"
CHANNEL_LINK = {"whatsapp": f"{WA}$", "telegram": "^https://t[.]me/c/[1-9][0-9]{0,11}$", "facebook": "^https://www[.]facebook[.]com/[0-9]{5,20}$",
                "youtube": "^https://www[.]youtube[.]com/channel/UC[A-Za-z0-9_-]{22}$"}
POST_LINK = {"whatsapp": f"{WA}/[0-9]{{1,12}}$", "telegram": "^https://t[.]me/c/[1-9][0-9]{0,11}/[1-9][0-9]{0,9}$",
             "facebook": "^https://www[.]facebook[.]com/[0-9]{5,20}(_[0-9]{5,20})?$", "youtube": "^https://www[.]youtube[.]com/watch[?]v=[A-Za-z0-9_-]{11}$"}

DDL = f"""
CREATE TABLE {CONNECTIONS} (
  connection_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  platform text NOT NULL CHECK (platform IN ('telegram', 'facebook')),
  external_id text NOT NULL,                                                       -- the chat id of the channel, or the id of the Page
  title text NULL CHECK (length(title) <= 255),
  username text NULL CHECK (length(username) <= 100),
  operator_id text NOT NULL CHECK (operator_id ~ '^[0-9]{{1,20}}$'),               -- the bot, or the person at Facebook who gave the access
  operator_name text NULL CHECK (length(operator_name) <= 100),
  status text NOT NULL CHECK (status IN ('connected', 'needs_reauth', 'revoked')),
  granted text[] NOT NULL CHECK (cardinality(granted) <= 40),                      -- as the platform named it at the last check
  token_ref text NULL CHECK (token_ref ~ '{REF}'),
  token_expires_at timestamptz NULL,                                               -- NULL: the platform named no end
  data_access_expires_at timestamptz NULL,
  synthetic boolean NOT NULL,
  transport text NOT NULL CHECK (transport IN ('mock', 'real')),
  live_enabled boolean NOT NULL DEFAULT false CHECK (live_enabled = false),
  connected_by text NOT NULL,
  connected_at timestamptz NOT NULL DEFAULT now(),
  last_checked_at timestamptz NULL,
  last_health_code text NULL CHECK (length(last_health_code) <= 64),
  revoked_by text NULL,
  revoked_at timestamptz NULL,
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (external_id ~ CASE platform WHEN 'telegram' THEN '^-1[0-9]{{12}}$' ELSE '^[0-9]{{5,20}}$' END),
  CHECK ((status = 'revoked') = (revoked_at IS NOT NULL)),
  CHECK ((status = 'revoked') = (token_ref IS NULL))
);
CREATE UNIQUE INDEX {CONNECTIONS}_one_per_account ON {CONNECTIONS} (tenant_id, account_id) WHERE status <> 'revoked';
CREATE UNIQUE INDEX {CONNECTIONS}_one_publisher ON {CONNECTIONS} (platform, external_id) WHERE status <> 'revoked';
CREATE INDEX {CONNECTIONS}_of ON {CONNECTIONS} (tenant_id, account_id, connected_at DESC);

CREATE TABLE {SESSIONS} (
  session_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  platform text NOT NULL CHECK (platform = 'facebook'),
  purpose text NOT NULL CHECK (purpose IN ('connect', 'reconnect')),
  state_sha256 text NOT NULL UNIQUE CHECK (state_sha256 ~ '{SHA}'),
  redirect_uri text NOT NULL CHECK (length(redirect_uri) BETWEEN 8 AND 300),
  scopes text[] NOT NULL CHECK (cardinality(scopes) BETWEEN 1 AND 10),
  created_by text NOT NULL,
  expires_at timestamptz NOT NULL,
  consumed_at timestamptz NULL,
  outcome text NULL CHECK (outcome ~ '^[A-Z][A-Z_]{{2,63}}$'),
  user_token_ref text NULL CHECK (user_token_ref ~ '{REF}'),                       -- only between the sign-in and the choice of the Page
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((consumed_at IS NULL) = (outcome IS NULL)),
  CHECK ((user_token_ref IS NOT NULL) = (outcome IS NOT DISTINCT FROM 'CHOOSE_PAGE'))
);
CREATE INDEX {SESSIONS}_account ON {SESSIONS} (tenant_id, account_id, created_at DESC);

CREATE TABLE {SENDS} (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  job_id uuid NOT NULL REFERENCES publication_jobs(job_id),
  attempt integer NOT NULL CHECK (attempt >= 1),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  platform text NOT NULL CHECK (platform IN ('telegram', 'facebook')),
  external_id text NOT NULL CHECK (length(external_id) BETWEEN 1 AND 40),          -- where it goes to, as it was bound at that moment
  kind text NOT NULL CHECK (kind IN ('text', 'photo', 'album', 'video')),
  state text NOT NULL CHECK (state IN ('OPEN', 'UNCERTAIN', 'SENT', 'NOT_SENT')),  -- OPEN: files are being handed over, no post can exist
  prepared jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(prepared) = 'object'),
  post_ref text NULL CHECK (length(post_ref) BETWEEN 1 AND 120),
  answer jsonb NULL CHECK (jsonb_typeof(answer) = 'object'),
  code text NULL CHECK (length(code) <= 64),
  synthetic boolean NOT NULL,
  begun_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  sent_at timestamptz NULL,                                                        -- when the request that counts was about to leave
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (job_id, attempt),
  CHECK ((state = 'SENT') = (post_ref IS NOT NULL)),
  CHECK (state NOT IN ('UNCERTAIN', 'SENT') OR sent_at IS NOT NULL)
);
CREATE UNIQUE INDEX {SENDS}_one_per_job ON {SENDS} (job_id) WHERE state IN ('UNCERTAIN', 'SENT');
CREATE UNIQUE INDEX {SENDS}_post_once ON {SENDS} (platform, post_ref) WHERE post_ref IS NOT NULL;
CREATE FUNCTION {SENDS}_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.state NOT IN ('OPEN', 'UNCERTAIN') OR NOT EXISTS (SELECT 1 FROM publication_jobs j WHERE j.job_id = NEW.job_id
        AND (j.tenant_id, j.brand_id, j.account_id, j.platform) = (NEW.tenant_id, NEW.brand_id, NEW.account_id, NEW.platform)) THEN
      RAISE EXCEPTION 'a send belongs to exactly its job' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF (NEW.tenant_id, NEW.brand_id, NEW.job_id, NEW.attempt, NEW.account_id, NEW.platform, NEW.external_id, NEW.kind, NEW.synthetic, NEW.begun_at)
     IS DISTINCT FROM (OLD.tenant_id, OLD.brand_id, OLD.job_id, OLD.attempt, OLD.account_id, OLD.platform, OLD.external_id, OLD.kind, OLD.synthetic, OLD.begun_at)
     OR NOT ((OLD.state, NEW.state) IN (('OPEN', 'OPEN'), ('OPEN', 'UNCERTAIN'), ('OPEN', 'NOT_SENT'), ('UNCERTAIN', 'UNCERTAIN'), ('UNCERTAIN', 'SENT'),
       ('UNCERTAIN', 'NOT_SENT'))) THEN
    RAISE EXCEPTION 'what was sent does not change' USING ERRCODE = 'check_violation';
  END IF;
  NEW.updated_at := clock_timestamp();
  RETURN NEW;
END $$;
CREATE TRIGGER {SENDS}_guard BEFORE INSERT OR UPDATE ON {SENDS} FOR EACH ROW EXECUTE FUNCTION {SENDS}_guard();
CREATE TRIGGER {SENDS}_no_delete BEFORE DELETE ON {SENDS} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE TABLE {READINGS} (
  reading_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  connection_id uuid NOT NULL REFERENCES {CONNECTIONS}(connection_id),
  platform text NOT NULL CHECK (platform IN ('telegram', 'facebook')),
  level text NOT NULL CHECK (level IN ('channel', 'post')),
  job_id uuid NULL REFERENCES publication_jobs(job_id),
  post_ref text NULL CHECK (length(post_ref) BETWEEN 1 AND 120),
  metrics jsonb NOT NULL CHECK (jsonb_typeof(metrics) = 'object'),                 -- a figure, or null where the platform gave none
  not_reported jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(not_reported) = 'object'),  -- why
  source text NOT NULL CHECK (source IN ('telegram_bot_api', 'facebook_graph_api')),
  synthetic boolean NOT NULL,
  read_by text NOT NULL CHECK (length(read_by) BETWEEN 1 AND 200),
  read_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((level = 'post') = (post_ref IS NOT NULL) AND (level = 'post') = (job_id IS NOT NULL))
);
CREATE INDEX {READINGS}_of ON {READINGS} (tenant_id, account_id, read_at DESC);
CREATE TRIGGER {READINGS}_append_only BEFORE UPDATE OR DELETE ON {READINGS} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE FUNCTION channel_connections_to_read(p_limit integer) RETURNS TABLE (tenant_id text, brand_id text, account_id text)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  PERFORM set_config('{SWITCH}', 'on', true);
  RETURN QUERY SELECT c.tenant_id, c.brand_id, c.account_id FROM public.{CONNECTIONS} c
   WHERE c.status = 'connected' AND NOT c.synthetic ORDER BY c.tenant_id, c.account_id LIMIT least(greatest(coalesce(p_limit, 200), 1), 1000);
  PERFORM set_config('{SWITCH}', '', true);
END $$;
"""


def _route(routes: dict) -> None:
    said = json.dumps(routes).replace("'", "''")
    op.execute("CREATE OR REPLACE FUNCTION publishing_route(p_platform text) RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$ SELECT ('"
               + said + "')::jsonb -> p_platform $$")


def _links(platforms: tuple[str, ...]) -> None:
    """The form of the links of a release, per platform; the last one takes the rest, as 0064 had it."""
    def case(links: dict[str, str]) -> str:
        return "CASE platform " + " ".join(f"WHEN '{p}' THEN '{links[p]}'" for p in platforms if p != "youtube") + f" ELSE '{links['youtube']}' END"

    op.execute("ALTER TABLE manual_releases DROP CONSTRAINT manual_releases_platform_check, DROP CONSTRAINT manual_releases_channel_url_check,"
               " DROP CONSTRAINT manual_releases_placement_url_check,"
               f" ADD CONSTRAINT manual_releases_platform_check CHECK (platform IN ({', '.join(repr(p) for p in platforms)})),"
               f" ADD CONSTRAINT manual_releases_channel_url_check CHECK (channel_url ~ {case(CHANNEL_LINK)}),"
               f" ADD CONSTRAINT manual_releases_placement_url_check CHECK (placement_url ~ {case(POST_LINK)})")


def _uses(platforms: tuple[str, ...]) -> None:
    op.execute("ALTER TABLE media_rights_decisions DROP CONSTRAINT media_rights_decisions_uses_check, ADD CONSTRAINT media_rights_decisions_uses_check"
               f" CHECK (uses <@ ARRAY[{', '.join(repr(p) for p in platforms)}])")


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    _route(AFTER)
    _links(("whatsapp", "telegram", "facebook", "youtube"))
    _uses(("youtube", "whatsapp", "telegram", "facebook"))
    op.execute(DDL)
    for t in NEW:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT}) WITH CHECK ({TENANT})")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (title, username, operator_id, operator_name, status, granted, token_ref, token_expires_at, data_access_expires_at,"
               f" last_checked_at, last_health_code, revoked_by, revoked_at, version, updated_at) ON {CONNECTIONS} TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (consumed_at, outcome, user_token_ref) ON {SESSIONS} TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (state, prepared, post_ref, answer, code, sent_at, updated_at) ON {SENDS} TO {APP_ROLE}")
    op.execute(f'CREATE POLICY {CONNECTIONS}_lookup ON {CONNECTIONS} FOR SELECT TO "{OWNER_ROLE}" USING (current_setting(\'{SWITCH}\', true) = \'on\')')
    op.execute(f"REVOKE ALL ON FUNCTION {LOOKUP} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {LOOKUP} TO {APP_ROLE}")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES " + ", ".join(
        [f"('{t}', 'ERASE', 'connections to other services')" for t in (READINGS, SESSIONS, CONNECTIONS)]
        + [f"('{SENDS}', 'KEEP', 'what was published, and with whose approval')"]) + " ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT privacy_reach()")
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    seen = (*NEW, "manual_releases", "media_rights_decisions", "upload_authorizations")
    for t in seen:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("DO $$ BEGIN IF " + " OR ".join(f"EXISTS (SELECT 1 FROM {t})" for t in NEW)
               + "".join(f" OR EXISTS (SELECT 1 FROM {t} WHERE platform IN ('telegram', 'facebook'))" for t in ("manual_releases", "upload_authorizations"))
               + " OR EXISTS (SELECT 1 FROM media_rights_decisions WHERE uses && ARRAY['telegram', 'facebook']) THEN RAISE EXCEPTION"
               " 'TELEGRAM_FACEBOOK_PRESENT: 0137 cannot be downgraded while a connection, a send, a release or a right of Telegram or Facebook is"
               " recorded (nothing is deleted)'; END IF; END $$")
    _rules(f"DELETE FROM privacy_rules WHERE table_name IN ({', '.join(repr(t) for t in NEW)})")
    op.execute(f"DROP FUNCTION {LOOKUP}")
    op.execute(f"DROP TABLE {READINGS}, {SENDS}, {SESSIONS}, {CONNECTIONS}")
    op.execute(f"DROP FUNCTION {SENDS}_guard()")
    _uses(("youtube", "whatsapp"))
    _links(("whatsapp", "youtube"))
    _route(BEFORE)
    for t in ("manual_releases", "media_rights_decisions", "upload_authorizations"):
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
