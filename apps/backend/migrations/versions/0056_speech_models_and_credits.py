"""Speech models, credits and the public Voice Library (Avatar & Voice Studio; operator-approved 2026-12-25, beyond RC4).

Additive. New: ``provider_speech_models`` (what ``GET /v1/models`` says), ``provider_library_voices`` (public Voice Library
entries a person has browsed; none of them is in the account) and ``provider_credit_readings`` (append-only: used and
allowed credits as the account stated them). ``provider_requests`` gets the credits a request reserved and used;
``provider_people_syncs`` the page a stopped reading can go on from. ``provider_credits`` is the only way a client's request
learns the balance: a ``SECURITY DEFINER`` function that returns sums, never another client's rows.

Downgrade refuses while a request holds credits: that record would be lost.

Revision ID: 0056_speech_models_and_credits
Revises: 0055_avatar_voice_studio
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0056_speech_models_and_credits"
down_revision = "0055_avatar_voice_studio"
branch_labels = None
depends_on = None

_DB = load_settings().db
APP_ROLE, OWNER_ROLE = _DB.app_role, _DB.owner_role
OPERATOR = ("(current_setting('app.platform_admin', true) = 'on' AND tenant_id = current_setting('app.tenant_id', true))")
ID = "^[A-Za-z0-9_-]{1,128}$"
TOTAL = "current_setting('app.provider_credits', true) = 'on'"
FUNCTION = "provider_credits(text, bigint, bigint, timestamptz, boolean)"
TABLES = ("provider_speech_models", "provider_library_voices", "provider_credit_readings")

DDL = f"""
CREATE TABLE provider_speech_models (
  tenant_id text NOT NULL,
  provider_id text NOT NULL CHECK (provider_id = 'elevenlabs'),
  model_id text NOT NULL CHECK (model_id ~ '{ID}'),
  name text NOT NULL DEFAULT '' CHECK (length(name) <= 200),
  description text NOT NULL DEFAULT '' CHECK (length(description) <= 1000),
  speaks boolean NOT NULL,
  languages text[] NOT NULL DEFAULT '{{}}',
  max_characters integer NULL CHECK (max_characters > 0),
  credits_per_character numeric NULL CHECK (credits_per_character >= 0),
  needs_access boolean NOT NULL DEFAULT false,
  available boolean NOT NULL DEFAULT true,
  read_at timestamptz NOT NULL,
  PRIMARY KEY (provider_id, model_id)
);
CREATE TABLE provider_library_voices (
  tenant_id text NOT NULL,
  provider_id text NOT NULL CHECK (provider_id = 'elevenlabs'),
  voice_id text NOT NULL CHECK (voice_id ~ '{ID}'),
  public_owner_id text NOT NULL CHECK (public_owner_id ~ '{ID}'),
  name text NOT NULL DEFAULT '' CHECK (length(name) <= 200),
  gender text NULL, language text NULL, accent text NULL, category text NULL,
  facts jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(facts) = 'object'),
  preview_audio_url text NULL CHECK (preview_audio_url ~ '^https://'),
  read_at timestamptz NOT NULL,
  PRIMARY KEY (provider_id, voice_id)
);
CREATE INDEX provider_library_voices_name ON provider_library_voices (lower(name), voice_id);
CREATE TABLE provider_credit_readings (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  provider_id text NOT NULL CHECK (provider_id = 'elevenlabs'),
  plan text NULL CHECK (length(plan) <= 64),
  status text NULL CHECK (length(status) <= 64),
  used bigint NOT NULL CHECK (used >= 0),
  allowed bigint NOT NULL CHECK (allowed >= 0),
  resets_at timestamptz NULL,
  read_by text NOT NULL CHECK (length(read_by) BETWEEN 1 AND 200),
  read_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
ALTER TABLE provider_requests ADD COLUMN credits_reserved bigint NULL CHECK (credits_reserved >= 0);
ALTER TABLE provider_requests ADD COLUMN credits_used bigint NULL CHECK (credits_used >= 0);
CREATE INDEX provider_requests_credits_idx ON provider_requests (provider_id, updated_at) WHERE credits_reserved IS NOT NULL;
ALTER TABLE provider_people_syncs ADD COLUMN next_page text NULL CHECK (length(next_page) BETWEEN 1 AND 4000);
ALTER TABLE provider_people_syncs ADD COLUMN chain_started_at timestamptz NULL;
ALTER TABLE provider_people_syncs ADD COLUMN pages integer NOT NULL DEFAULT 0 CHECK (pages >= 0);

-- The balance as the account last stated it, what our own requests reserved, and what they used since that moment. The
-- caller passes the reading it has from the account file; the newer one of the two counts. ``p_lock``: one order at a time.
CREATE FUNCTION provider_credits(p_provider text, p_used bigint, p_allowed bigint, p_read_at timestamptz, p_lock boolean)
  RETURNS TABLE (allowed bigint, used bigint, read_at timestamptz, held bigint, spent bigint)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE v_used bigint := p_used; v_allowed bigint := p_allowed; v_at timestamptz := p_read_at; r record;
BEGIN
  IF p_lock THEN PERFORM pg_advisory_xact_lock(hashtext('provider_credits:' || p_provider)); END IF;
  PERFORM set_config('app.provider_credits', 'on', true);
  SELECT c.used, c.allowed, c.read_at INTO r FROM public.provider_credit_readings c WHERE c.provider_id = p_provider
   ORDER BY c.read_at DESC, c.seq DESC LIMIT 1;
  IF FOUND AND (v_at IS NULL OR v_used IS NULL OR v_allowed IS NULL OR r.read_at >= v_at) THEN
    v_used := r.used; v_allowed := r.allowed; v_at := r.read_at;
  END IF;
  IF v_used IS NULL OR v_allowed IS NULL THEN v_at := NULL; END IF;
  RETURN QUERY SELECT v_allowed, v_used, v_at,
    coalesce(sum(q.credits_reserved) FILTER (WHERE q.state IN ('PENDING', 'SENT', 'UNCERTAIN')), 0)::bigint,
    -- one minute before the reading counts as after it: the provider may not have booked the request yet
    coalesce(sum(coalesce(q.credits_used, q.credits_reserved)) FILTER (WHERE q.state IN ('SUCCEEDED', 'RECONCILED')
             AND (v_at IS NULL OR q.updated_at > v_at - interval '1 minute')), 0)::bigint
    FROM public.provider_requests q WHERE q.provider_id = p_provider AND q.credits_reserved IS NOT NULL AND NOT q.synthetic;
  PERFORM set_config('app.provider_credits', '', true);
END $$;
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        write = "INSERT" if t == "provider_credit_readings" else "INSERT, UPDATE"
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK ({OPERATOR})")
        if "UPDATE" in write:
            op.execute(f"CREATE POLICY {t}_update ON {t} FOR UPDATE USING ({OPERATOR}) WITH CHECK ({OPERATOR})")
        op.execute(f"GRANT SELECT, {write} ON {t} TO {APP_ROLE}")
    # models are public facts: every client may see which ones exist; the library and the balance are the operator's
    op.execute("CREATE POLICY provider_speech_models_read ON provider_speech_models FOR SELECT USING (true)")
    for t in ("provider_library_voices", "provider_credit_readings"):
        op.execute(f"CREATE POLICY {t}_read ON {t} FOR SELECT USING ({OPERATOR})")
    op.execute("CREATE TRIGGER provider_credit_readings_append_only BEFORE UPDATE OR DELETE ON provider_credit_readings"
               " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"GRANT USAGE ON SEQUENCE provider_credit_readings_seq_seq TO {APP_ROLE}")
    for t in ("provider_requests", "provider_credit_readings"):
        op.execute(f'CREATE POLICY {t}_credits ON {t} FOR SELECT TO "{OWNER_ROLE}" USING ({TOTAL})')
    op.execute(f"REVOKE ALL ON FUNCTION {FUNCTION} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("ALTER TABLE provider_requests NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute("""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM provider_requests WHERE credits_reserved IS NOT NULL) THEN
        RAISE EXCEPTION 'CREDIT_RECORDS_PRESENT: 0056 cannot be downgraded while requests hold credits (nothing is deleted)';
      END IF;
    END $$;
    """)
    op.execute("ALTER TABLE provider_requests FORCE ROW LEVEL SECURITY")
    op.execute(f"DROP FUNCTION {FUNCTION}")
    op.execute("DROP POLICY provider_requests_credits ON provider_requests")
    op.execute("DROP INDEX provider_requests_credits_idx")
    op.execute("ALTER TABLE provider_requests DROP COLUMN credits_reserved, DROP COLUMN credits_used")
    op.execute("ALTER TABLE provider_people_syncs DROP COLUMN next_page, DROP COLUMN chain_started_at, DROP COLUMN pages")
    for t in TABLES:
        op.execute(f"DROP TABLE {t}")
