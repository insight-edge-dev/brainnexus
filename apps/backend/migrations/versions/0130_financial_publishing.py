"""Mission 47 (PROPOSED ADR-0081; beyond RC4, pre-T00): countries, licences, market data and trading signals. Additive; seeds nothing.

``finance_records``: what somebody wrote down, in versions that are never changed: the rules of a country (``jurisdiction``), a source of
market data (``market_data``), a kind of instrument (``asset_class``), all three in the platform's own organization, and a licence or registration
of a client (``licence``) in the client's.
``finance_record_events``: a named person confirmed exactly one version, or withdrew it. Only the newest version can be confirmed; a country needs
the written confirmation of a qualified adviser and an end date; a withdrawal counts at once. A country without a confirmation in force is not
verified, and nothing regulated is eligible there.

``trading_signals``: one version of one signal, with every value of its own column. The checks refuse a stop or a target on the wrong side.
``trading_signal_events``: checked, held, eligible, approved, published, expired, corrected, recalled. The database keeps the order, refuses
test data and an ended signal as eligible or published, and asks for the recorded acceptance of the amendment (``acceptance``) for both.

Downgrade: refused while a record or a signal exists (nothing is deleted).

Revision ID: 0130_financial_publishing
Revises: 0125_generation_activation
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0130_financial_publishing"
down_revision = "0125_generation_activation"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
BRAND = TENANT + " AND brand_id = current_setting('app.brand_id', true)"
TABLES = {"finance_records": TENANT, "finance_record_events": TENANT, "trading_signals": BRAND, "trading_signal_events": BRAND}
WHAT = {"finance_records": "licences and registrations: what was stated about them", "finance_record_events": "licences and registrations: who confirmed or withdrew them",
        "trading_signals": "trading signals: every version that was written", "trading_signal_events": "trading signals: what was checked, decided and withdrawn"}

DDL = """
CREATE TABLE finance_records (
  record_id uuid PRIMARY KEY,
  seq bigserial NOT NULL UNIQUE,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  for_brand text NULL,
  kind text NOT NULL CHECK (kind IN ('jurisdiction', 'market_data', 'asset_class', 'licence')),
  subject_key text NOT NULL CHECK (length(subject_key) BETWEEN 2 AND 120),
  version integer NOT NULL CHECK (version >= 1),
  value jsonb NOT NULL CHECK (jsonb_typeof(value) = 'object'),
  value_sha256 text NOT NULL CHECK (value_sha256 ~ '^[0-9a-f]{64}$'),
  written_by text NOT NULL CHECK (length(written_by) BETWEEN 1 AND 200),
  written_key text NOT NULL CHECK (length(written_key) BETWEEN 1 AND 220),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT finance_records_version UNIQUE (tenant_id, kind, subject_key, version),
  CONSTRAINT finance_records_scope UNIQUE (record_id, tenant_id),
  CONSTRAINT finance_records_country CHECK (kind <> 'jurisdiction' OR subject_key ~ '^[A-Z]{2}$')
);
CREATE TABLE finance_record_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  record_id uuid NOT NULL,
  event text NOT NULL CHECK (event IN ('authorized', 'withdrawn')),
  value_sha256 text NOT NULL,
  person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  person_role text NOT NULL CHECK (person_role IN ('platform_admin', 'financial_reviewer', 'tenant_admin')),
  adviser_name text NULL CHECK (length(btrim(adviser_name)) BETWEEN 3 AND 120),
  adviser_qualification text NULL CHECK (length(btrim(adviser_qualification)) BETWEEN 3 AND 300),
  adviser_confirmation text NULL CHECK (length(btrim(adviser_confirmation)) BETWEEN 10 AND 2000),
  valid_until timestamptz NULL,
  reason text NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200),
  actor_key text NOT NULL CHECK (length(actor_key) BETWEEN 1 AND 220),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (record_id, tenant_id) REFERENCES finance_records (record_id, tenant_id),
  CONSTRAINT finance_record_events_end CHECK (valid_until IS NULL OR valid_until > created_at),
  CONSTRAINT finance_record_events_why CHECK (event <> 'withdrawn' OR reason IS NOT NULL)
);
CREATE INDEX finance_record_events_record ON finance_record_events (record_id, seq DESC);

CREATE FUNCTION finance_record_rules() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('finance:' || NEW.tenant_id || NEW.kind || NEW.subject_key));
  IF NEW.version <> 1 + coalesce((SELECT max(version) FROM finance_records r WHERE r.tenant_id = NEW.tenant_id AND r.kind = NEW.kind
      AND r.subject_key = NEW.subject_key), 0) THEN
    RAISE EXCEPTION 'FINANCE_VERSION: somebody else wrote a version in between' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE FUNCTION finance_record_event_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r finance_records%ROWTYPE; last text;
BEGIN
  SELECT * INTO r FROM finance_records x WHERE x.record_id = NEW.record_id AND x.tenant_id = NEW.tenant_id;
  IF NOT FOUND THEN RAISE EXCEPTION 'FINANCE_NOT_FOUND' USING ERRCODE = 'check_violation'; END IF;
  PERFORM pg_advisory_xact_lock(hashtext('finance:' || r.tenant_id || r.kind || r.subject_key));
  SELECT event INTO last FROM finance_record_events e WHERE e.record_id = NEW.record_id ORDER BY seq DESC LIMIT 1;
  IF NEW.value_sha256 <> r.value_sha256 THEN
    RAISE EXCEPTION 'FINANCE_OTHER_VALUES: this is not the version that was shown' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.event = 'withdrawn' THEN
    IF last IS DISTINCT FROM 'authorized' THEN RAISE EXCEPTION 'FINANCE_NOT_OPEN: nothing is in force' USING ERRCODE = 'check_violation'; END IF;
    RETURN NEW;
  END IF;
  IF last IS NOT NULL OR EXISTS (SELECT 1 FROM finance_records x WHERE x.tenant_id = r.tenant_id AND x.kind = r.kind AND x.subject_key = r.subject_key
      AND x.version > r.version) THEN
    RAISE EXCEPTION 'FINANCE_NOT_OPEN: decided already, or a newer version exists' USING ERRCODE = 'check_violation';
  END IF;
  IF r.kind = 'jurisdiction' AND (NEW.adviser_name IS NULL OR NEW.adviser_qualification IS NULL OR NEW.adviser_confirmation IS NULL OR NEW.valid_until IS NULL) THEN
    RAISE EXCEPTION 'FINANCE_ADVISER: a country needs the written confirmation of an adviser and an end' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER finance_records_rules BEFORE INSERT ON finance_records FOR EACH ROW EXECUTE FUNCTION finance_record_rules();
CREATE TRIGGER finance_record_events_rules BEFORE INSERT ON finance_record_events FOR EACH ROW EXECUTE FUNCTION finance_record_event_rules();

CREATE FUNCTION signal_targets_fit(direction text, entry_low numeric, entry_high numeric, targets numeric[]) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT coalesce(bool_and(CASE WHEN direction = 'long' THEN t > coalesce(before, entry_high) ELSE t > 0 AND t < coalesce(before, entry_low) END), false)
    FROM (SELECT t, lag(t) OVER (ORDER BY n) AS before FROM unnest(targets) WITH ORDINALITY AS x(t, n)) y
$$;
CREATE TABLE trading_signals (
  signal_id uuid NOT NULL,
  version integer NOT NULL CHECK (version >= 1),
  seq bigserial NOT NULL UNIQUE,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  instrument text NOT NULL CHECK (length(btrim(instrument)) BETWEEN 1 AND 60),
  asset_class text NOT NULL CHECK (asset_class ~ '^[a-z][a-z_]{1,39}$'),
  market text NOT NULL CHECK (length(btrim(market)) BETWEEN 1 AND 80),
  exchange text NOT NULL CHECK (length(btrim(exchange)) BETWEEN 1 AND 80),
  currency text NOT NULL CHECK (currency ~ '^[A-Z]{3,5}$'),
  direction text NOT NULL CHECK (direction IN ('long', 'short')),
  analysis_at timestamptz NOT NULL,
  market_data_at timestamptz NOT NULL,
  timeframe text NOT NULL CHECK (length(btrim(timeframe)) BETWEEN 1 AND 40),
  entry_low numeric NOT NULL CHECK (entry_low > 0),
  entry_high numeric NOT NULL,
  stop_loss numeric NOT NULL CHECK (stop_loss > 0),
  targets numeric[] NOT NULL CHECK (cardinality(targets) BETWEEN 1 AND 5),
  risk_reward text[] NOT NULL,
  texts jsonb NOT NULL CHECK (jsonb_typeof(texts) = 'object'),
  sources jsonb NOT NULL CHECK (jsonb_typeof(sources) = 'array' AND jsonb_array_length(sources) BETWEEN 1 AND 10),
  confidence text NOT NULL CHECK (confidence IN ('low', 'medium', 'high')),
  expires_at timestamptz NOT NULL,
  countries text[] NOT NULL CHECK (cardinality(countries) BETWEEN 1 AND 60),
  platform text NOT NULL CHECK (length(platform) BETWEEN 1 AND 40),
  responsible text NULL CHECK (length(btrim(responsible)) BETWEEN 3 AND 300),
  origin text NOT NULL CHECK (origin IN ('person', 'ai')),
  content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
  written_by text NOT NULL CHECK (length(written_by) BETWEEN 1 AND 200),
  written_key text NOT NULL CHECK (length(written_key) BETWEEN 1 AND 220),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (signal_id, version),
  CONSTRAINT trading_signals_scope UNIQUE (signal_id, version, tenant_id, brand_id),
  CONSTRAINT trading_signals_entry CHECK (entry_low <= entry_high),
  CONSTRAINT trading_signals_stop CHECK (CASE WHEN direction = 'long' THEN stop_loss < entry_low ELSE stop_loss > entry_high END),
  CONSTRAINT trading_signals_targets CHECK (signal_targets_fit(direction, entry_low, entry_high, targets)),
  CONSTRAINT trading_signals_ratios CHECK (cardinality(risk_reward) = cardinality(targets)),
  CONSTRAINT trading_signals_times CHECK (market_data_at <= analysis_at AND analysis_at < expires_at)
);
CREATE INDEX trading_signals_brand ON trading_signals (tenant_id, brand_id, seq DESC);
CREATE TABLE trading_signal_events (
  seq bigserial PRIMARY KEY,
  signal_id uuid NOT NULL,
  version integer NOT NULL,
  tenant_id text NOT NULL,
  brand_id text NOT NULL,
  event text NOT NULL CHECK (event IN ('checked', 'held', 'eligible', 'approved', 'published', 'expired', 'corrected', 'recalled')),
  codes text[] NOT NULL DEFAULT '{}',
  quote jsonb NULL,
  assets text[] NOT NULL DEFAULT '{}',
  acceptance text NULL CHECK (length(acceptance) BETWEEN 1 AND 200),
  receipt text NULL CHECK (length(receipt) BETWEEN 1 AND 500),
  person_name text NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  qualification_stated text NULL CHECK (length(qualification_stated) BETWEEN 3 AND 300),
  valid_until timestamptz NULL,
  reason text NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200),
  actor_key text NOT NULL CHECK (length(actor_key) BETWEEN 1 AND 220),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (signal_id, version, tenant_id, brand_id) REFERENCES trading_signals (signal_id, version, tenant_id, brand_id),
  CONSTRAINT trading_signal_events_accepted CHECK (event NOT IN ('eligible', 'published') OR acceptance IS NOT NULL),
  CONSTRAINT trading_signal_events_receipt CHECK (event <> 'published' OR receipt IS NOT NULL),
  CONSTRAINT trading_signal_events_held CHECK (event <> 'held' OR cardinality(codes) > 0),
  CONSTRAINT trading_signal_events_why CHECK (event NOT IN ('corrected', 'recalled') OR reason IS NOT NULL),
  CONSTRAINT trading_signal_events_approved CHECK (event <> 'approved' OR (person_name IS NOT NULL AND qualification_stated IS NOT NULL
    AND valid_until IS NOT NULL AND cardinality(assets) > 0))
);
CREATE INDEX trading_signal_events_signal ON trading_signal_events (signal_id, version, seq DESC);
CREATE INDEX trading_signal_events_assets ON trading_signal_events USING gin (assets);

CREATE FUNCTION trading_signal_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE last text; before trading_signals%ROWTYPE;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('signal:' || NEW.signal_id::text));
  IF NOT EXISTS (SELECT 1 FROM brands b WHERE b.tenant_id = NEW.tenant_id AND b.brand_id = NEW.brand_id) THEN
    RAISE EXCEPTION 'SIGNAL_BRAND: the brand is not of this client' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.version = 1 THEN
    IF EXISTS (SELECT 1 FROM trading_signals s WHERE s.signal_id = NEW.signal_id) THEN
      RAISE EXCEPTION 'SIGNAL_VERSION: it exists already' USING ERRCODE = 'check_violation'; END IF;
    RETURN NEW;
  END IF;
  SELECT * INTO before FROM trading_signals s WHERE s.signal_id = NEW.signal_id ORDER BY s.version DESC LIMIT 1;
  SELECT event INTO last FROM trading_signal_events e WHERE e.signal_id = NEW.signal_id AND e.version = before.version ORDER BY e.seq DESC LIMIT 1;
  IF before.version IS DISTINCT FROM NEW.version - 1 OR last IS DISTINCT FROM 'corrected' OR (before.tenant_id, before.brand_id) IS DISTINCT FROM (NEW.tenant_id, NEW.brand_id) THEN
    RAISE EXCEPTION 'SIGNAL_VERSION: a new version follows a correction of the last one' USING ERRCODE = 'check_violation'; END IF;
  RETURN NEW;
END $$;
CREATE FUNCTION trading_signal_event_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s trading_signals%ROWTYPE; last text; c record;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('signal:' || NEW.signal_id::text));
  SELECT * INTO s FROM trading_signals x WHERE x.signal_id = NEW.signal_id AND x.version = NEW.version;
  IF NOT FOUND OR EXISTS (SELECT 1 FROM trading_signals x WHERE x.signal_id = NEW.signal_id AND x.version > NEW.version) THEN
    RAISE EXCEPTION 'SIGNAL_NOT_CURRENT: a newer version exists' USING ERRCODE = 'check_violation'; END IF;
  SELECT event INTO last FROM trading_signal_events e WHERE e.signal_id = NEW.signal_id AND e.version = NEW.version AND e.event <> 'approved' ORDER BY e.seq DESC LIMIT 1;
  last := coalesce(last, 'draft');
  IF NOT (CASE NEW.event  -- in brackets: without them the first THEN would end the IF
      WHEN 'checked' THEN last IN ('draft', 'checked', 'held', 'eligible')
      WHEN 'held' THEN last IN ('checked', 'eligible')
      WHEN 'eligible' THEN last = 'checked'
      WHEN 'approved' THEN last IN ('checked', 'held', 'eligible')
      WHEN 'published' THEN last = 'eligible'
      WHEN 'expired' THEN last NOT IN ('expired', 'corrected', 'recalled')
      ELSE last NOT IN ('corrected', 'recalled') END) THEN
    RAISE EXCEPTION 'SIGNAL_STEP: % does not follow %', NEW.event, last USING ERRCODE = 'check_violation'; END IF;
  IF NEW.event = 'expired' AND s.expires_at > clock_timestamp() THEN
    RAISE EXCEPTION 'SIGNAL_STEP: it has not ended yet' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.event IN ('eligible', 'approved') AND s.expires_at <= clock_timestamp() THEN  -- a receipt may arrive after the end: what happened is recorded
    RAISE EXCEPTION 'SIGNAL_ENDED: its time is over' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.event = 'approved' AND (lower(s.written_by) = lower(NEW.actor_id) OR s.written_key = NEW.actor_key) THEN
    RAISE EXCEPTION 'SIGNAL_SAME_PERSON: whoever wrote it does not approve it' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.event IN ('eligible', 'published') THEN
    SELECT e.quote, e.assets INTO c FROM trading_signal_events e WHERE e.signal_id = NEW.signal_id AND e.version = NEW.version AND e.event = 'checked' ORDER BY e.seq DESC LIMIT 1;
    IF c.quote IS NULL OR (c.quote->>'test') IS DISTINCT FROM 'false' THEN
      RAISE EXCEPTION 'SIGNAL_TEST_DATA: without a real price of a licensed source nothing goes out' USING ERRCODE = 'check_violation'; END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER trading_signals_rules BEFORE INSERT ON trading_signals FOR EACH ROW EXECUTE FUNCTION trading_signal_rules();
CREATE TRIGGER trading_signal_events_rules BEFORE INSERT ON trading_signal_events FOR EACH ROW EXECUTE FUNCTION trading_signal_event_rules();
"""
FUNCS = ("trading_signal_event_rules()", "trading_signal_rules()", "signal_targets_fit(text, numeric, numeric, numeric[])", "finance_record_event_rules()", "finance_record_rules()")


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    for t, scope in TABLES.items():
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_scope ON {t} USING ({scope}) WITH CHECK ({scope})")
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
        op.execute(f"GRANT USAGE ON SEQUENCE {t}_seq_seq TO {APP_ROLE}")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES " + ", ".join(f"('{t}', 'KEEP', '{w}')" for t, w in WHAT.items())
           + " ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("""
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM finance_records) OR EXISTS (SELECT 1 FROM trading_signals) THEN
    RAISE EXCEPTION 'FINANCIAL_RECORDS_PRESENT: 0130 cannot be downgraded while countries, licences, sources or signals are recorded (nothing is deleted)'; END IF;
END $$""")
    _rules("DELETE FROM privacy_rules WHERE table_name IN (" + ", ".join(f"'{t}'" for t in TABLES) + ")")
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE {t}")
    for f in FUNCS:
        op.execute(f"DROP FUNCTION {f}")
