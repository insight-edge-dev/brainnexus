"""Mission 47 (lane media; sandbox, pre-T00): two decisions of named people that a server needs. Additive.

``media_store_activations``  a person switched the managed media store of this installation on (one account, a plan without extra cost, the
                             owner's limits, an end date) or stopped it. Append-only, written with the platform-admin claim only.
``compliance_notices``       every version of a required notice (category, language, for everybody or for one brand) and what a named person said
                             about it: written, approved, refused, withdrawn. Append-only; nothing is approved by the migration.
``notice_draft(state)``      of one production run: the required sentences it shows in words that nobody approved, or whose approval was
                             withdrawn or is over since. The release of a piece asks it.

``media_store_problems`` and ``media_store_used`` count the uploads of the whole installation and return refusal codes and two sums, never a
row of another client (owner-only policy, switched on inside the function; the pattern of 0050 and 0062).

Both tables belong to the platform (``privacy_rules``: KEEP). Downgrade: refused while a decision exists.

Revision ID: 0126_store_and_wording
Revises: 0125_generation_activation
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0126_store_and_wording"
down_revision = "0125_generation_activation"
branch_labels = None
depends_on = None

_s = load_settings()
APP_ROLE, OWNER_ROLE = _s.db.app_role, _s.db.owner_role
S, W, U = "media_store_activations", "compliance_notices", "staging_usage_records"
MINE = "tenant_id = current_setting('app.tenant_id', true)"
# a piece of any client reads the notices for everybody and its own; another client's stay hidden
SEEN = f"({MINE} OR (for_tenant IS NULL AND coalesce(current_setting('app.tenant_id', true), '') <> '') OR for_tenant = current_setting('app.tenant_id', true))"
PLATFORM = "current_setting('app.platform_admin', true) = 'on'"
SAFE = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
COUNTS = "current_setting('app.media_store_total', true) = 'on'"
FUNCS = ("media_store_used()", "media_store_problems(text, bigint, boolean)", "notice_draft(jsonb)")

DDL = f"""
CREATE TABLE {S} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  kind text NOT NULL CHECK (kind IN ('ACTIVATE', 'STOP')),
  account_tag text NULL CHECK (account_tag ~ '^[0-9a-f]{{32}}$'),
  no_extra_cost boolean NULL,
  max_uploads integer NULL CHECK (max_uploads BETWEEN 1 AND 1000000),
  max_total_bytes bigint NULL CHECK (max_total_bytes BETWEEN 1000000 AND 10000000000000),
  max_file_bytes bigint NULL CHECK (max_file_bytes BETWEEN 1000000 AND 67108864),
  expires_at timestamptz NULL,
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
  person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  actor_id text NOT NULL CHECK (length(btrim(actor_id)) BETWEEN 1 AND 200),
  attestation text NOT NULL CHECK (attestation IN ('TTY_TYPED_PHRASE', 'SIGNED_IN')),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (kind = 'STOP' OR coalesce(account_tag IS NOT NULL AND no_extra_cost AND max_uploads IS NOT NULL AND max_total_bytes IS NOT NULL
    AND max_file_bytes IS NOT NULL, false)),
  CHECK (expires_at IS NULL OR (expires_at > created_at AND expires_at <= created_at + interval '366 days 1 minute'))
);

CREATE TABLE {W} (
  seq bigserial PRIMARY KEY,
  event_id uuid NOT NULL UNIQUE,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  for_tenant text NULL CHECK (length(for_tenant) BETWEEN 1 AND 128),
  for_brand text NULL CHECK (length(for_brand) BETWEEN 1 AND 128),
  category text NOT NULL CHECK (category ~ '^[a-z][a-z_]{{1,39}}$'),
  language text NOT NULL CHECK (language ~ '^[a-z]{{2}}$'),
  version integer NOT NULL CHECK (version >= 1),
  wording text NOT NULL CHECK (length(btrim(wording)) BETWEEN 5 AND 300),
  notice_sha256 text NOT NULL CHECK (notice_sha256 ~ '^[0-9a-f]{{64}}$'),
  event text NOT NULL CHECK (event IN ('written', 'approved', 'refused', 'withdrawn')),
  origin text NOT NULL CHECK (origin IN ('built_in', 'page')),
  beside text NULL,
  person_name text NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  qualification_stated text NULL CHECK (length(btrim(qualification_stated)) BETWEEN 5 AND 300),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 1000),
  valid_until timestamptz NULL,
  actor_id text NOT NULL CHECK (length(btrim(actor_id)) BETWEEN 1 AND 200),
  actor_role text NULL CHECK (actor_role IN ('platform_admin', 'financial_reviewer')),
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((for_tenant IS NULL) = (for_brand IS NULL)),
  CHECK (event = 'written' OR (person_name IS NOT NULL AND qualification_stated IS NOT NULL AND actor_role IS NOT NULL)),
  CHECK (event = 'approved' OR valid_until IS NULL),  -- no end: until it is withdrawn or replaced
  CHECK (valid_until IS NULL OR (valid_until > at AND valid_until <= at + interval '731 days'))
);
CREATE UNIQUE INDEX {W}_once ON {W} (notice_sha256) WHERE event = 'written';
CREATE UNIQUE INDEX {W}_version ON {W} (coalesce(for_tenant, ''), coalesce(for_brand, ''), category, language, version) WHERE event = 'written';
CREATE INDEX {W}_last ON {W} (notice_sha256, seq DESC);

-- uploads since the present activation, and the bytes that lie in the store now (an upload whose end is unknown counts)
CREATE FUNCTION media_store_used(OUT uploads bigint, OUT stored bigint) LANGUAGE plpgsql {SAFE} AS $$
DECLARE since timestamptz; was text := coalesce(current_setting('app.access_scope', true), '');
BEGIN
  PERFORM set_config('app.media_store_total', 'on', true), set_config('app.access_scope', '', true);
  SELECT a.created_at INTO since FROM {S} a WHERE a.kind = 'ACTIVATE' ORDER BY a.seq DESC LIMIT 1;
  SELECT count(*) FILTER (WHERE since IS NOT NULL AND r.created_at >= since), coalesce(sum(r.input_units), 0) INTO uploads, stored FROM {U} r
   WHERE r.provider_id = 'cloudinary' AND r.model_id = 'cloudinary:upload' AND r.kind = 'RESERVED' AND NOT EXISTS (SELECT 1 FROM {U} x
     WHERE x.tenant_id = r.tenant_id AND x.request_key = r.request_key AND x.kind = 'RELEASED');
  SELECT greatest(0, stored - coalesce(sum(p.output_units), 0)) INTO stored FROM {U} p
   WHERE p.provider_id = 'cloudinary' AND p.model_id = 'cloudinary:purge' AND p.kind = 'SETTLED';
  PERFORM set_config('app.media_store_total', '', true), set_config('app.access_scope', was, true);
END $$;

-- why the store may not be used now. Reading and deleting ask only whether this account was ever activated: a stop loses no file
CREATE FUNCTION media_store_problems(p_account text, p_bytes bigint, p_write boolean) RETURNS text[] LANGUAGE plpgsql {SAFE} AS $$
DECLARE a {S}%ROWTYPE; last text; n bigint; s bigint; out text[] := '{{}}';
BEGIN
  PERFORM set_config('app.media_store_total', 'on', true);
  SELECT * INTO a FROM {S} x WHERE x.kind = 'ACTIVATE' ORDER BY x.seq DESC LIMIT 1;
  SELECT x.kind INTO last FROM {S} x ORDER BY x.seq DESC LIMIT 1;
  PERFORM set_config('app.media_store_total', '', true);
  IF a.seq IS NULL THEN RETURN ARRAY['STORE_NOT_ACTIVATED']; END IF;
  IF p_account IS NOT NULL AND p_account <> a.account_tag THEN out := out || 'STORE_OTHER_ACCOUNT'::text; END IF;
  IF NOT p_write THEN RETURN out; END IF;
  PERFORM pg_advisory_xact_lock(hashtext('bn-media-store'));  -- two uploads never share the last place
  IF last = 'STOP' THEN out := out || 'STORE_STOPPED'::text; END IF;
  IF a.expires_at <= clock_timestamp() THEN out := out || 'STORE_ACTIVATION_ENDED'::text; END IF;
  IF p_bytes > a.max_file_bytes THEN out := out || 'STORE_FILE_TOO_LARGE'::text; END IF;
  SELECT u.uploads, u.stored INTO n, s FROM media_store_used() u;
  IF n >= a.max_uploads THEN out := out || 'STORE_UPLOADS_USED'::text; END IF;
  IF s + p_bytes > a.max_total_bytes THEN out := out || 'STORE_SPACE_USED'::text; END IF;
  RETURN out;
END $$;

CREATE FUNCTION notice_draft(p_state jsonb) RETURNS jsonb LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT CASE WHEN coalesce(p_state->'draft_wording', '[]'::jsonb) NOT IN ('[]'::jsonb, 'null'::jsonb) THEN p_state->'draft_wording'
    ELSE (SELECT jsonb_agg('approval ended: ' || left(u.d, 12)) FROM jsonb_array_elements_text(
            CASE WHEN jsonb_typeof(p_state->'notices_used') = 'array' THEN p_state->'notices_used' ELSE '[]'::jsonb END) u(d)
          WHERE NOT coalesce((SELECT w.event = 'approved' AND (w.valid_until IS NULL OR w.valid_until > clock_timestamp()) FROM {W} w WHERE w.notice_sha256 = u.d
                               AND w.event <> 'written' ORDER BY w.seq DESC LIMIT 1), false)) END $$;
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    for t, sees in ((S, MINE), (W, SEEN)):
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_read ON {t} FOR SELECT USING ({sees})")
        op.execute(f"CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK ({MINE} AND {PLATFORM})")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
        op.execute(f"GRANT USAGE ON SEQUENCE {t}_seq_seq TO {APP_ROLE}")
    for t in (S, U):
        op.execute(f'CREATE POLICY media_store_total ON {t} FOR SELECT TO "{OWNER_ROLE}" USING ({COUNTS})')
    for f in FUNCS:
        op.execute(f"REVOKE ALL ON FUNCTION {f} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {f} TO {APP_ROLE}")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES " + ", ".join(
        f"('{t}', 'KEEP', 'belongs to the platform, not to a client')" for t in (S, W)) + " ON CONFLICT (table_name) DO NOTHING")


def downgrade() -> None:
    for t in (S, W):  # the owner must see every row for the guard
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {S}) OR EXISTS (SELECT 1 FROM {W}) THEN RAISE EXCEPTION 'DECISIONS_PRESENT: 0126 cannot be"
               " downgraded while a decision about the media store or a notice is recorded (nothing is deleted)'; END IF; END $$")
    for f in reversed(FUNCS):
        op.execute(f"DROP FUNCTION {f}")
    op.execute(f"DROP POLICY media_store_total ON {U}")
    _rules(f"DELETE FROM privacy_rules WHERE table_name IN ('{S}', '{W}')")
    op.execute(f"DROP TABLE {S}; DROP TABLE {W}")
