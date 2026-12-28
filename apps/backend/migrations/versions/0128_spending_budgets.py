"""Mission 47 (PROPOSED ADR-0079, extends ADR-0076 and ADR-0078; sandbox, pre-T00): the budgets of the Super Admin. Additive.

A budget here only restricts. It never gives money to anybody: a client still needs its own approved budget (0062), and the ceilings of the owner
(0061) or of the two people of a server (0125) stay above everything. No amount comes with this migration; where nobody set a budget, exactly
the rules of before hold.

``spending_budgets``         append-only, in the platform's own organization. One line for each decision; the newest line of a scope and a period
    counts. Scopes: the whole installation, one provider, one client, one brand, one property, one automation, one kind of piece, one single piece.
    Periods: a day, a week (from Monday) and a month of UTC, as everywhere since 0062; from one date to another; one piece as long as it is made.
    Beside the amount: the most for one piece, one video and one run of an automation. The database says itself whether a line lets more money out than the one
    before (``loosens``): only a proven Super Admin with a typed confirmation can write such a line. Less money, and a pause, work at once.
``spending_budget_notices``  which warning was given, once for each amount, period and percentage.
``spending_budget_waits``    which run of an automation waits because of money, since when, and how that ended.
``spending_stops``           the emergency stop, for everything or one provider: at once with a reason; only a proven Super Admin lifts it.
``provider_price_lists``     every price list this installation ever used, by its digest: which prices changed is read from here.
``provider_price_ceilings``  the most a person allows for each unit price of a provider, and how far a price or a bill may move (``tolerance_percent``).
    A provider whose price is above it, not covered by it or whose bill came out higher is held; the others go on. A changed list that stays inside
    needs no second person only while ``amendment_accepted(3)`` (migration 0129) says that this change of the specification is in force; without it
    0062 and 0125 hold as before.
``client_paid_runs.workflow_kind`` and ``for_property``  what a paid run is for, taken from the run itself when it is opened.

Where it is decided: ``client_spend_run_problems`` (a run is opened, what other open runs may still order counts) and
``client_spend_problems`` (each order, asked again while it is booked, under the lock of 0050). Every other real order (tests of the owner,
evaluation on a staging server) is held by a trigger on ``spend_reservations``: the budgets of the installation and of a provider count for it.

**An end date is a choice** (revises 0062 and 0125): the approval of a server, a client's budget and a standing approval may be recorded without
one, or with a later one than 92 days. Without an end they count until somebody withdraws them, they are used up, or the price list or the safeguards
they name change; with an end they stop exactly then. The confirmation of the second person still has to name the same end. Existing rows keep theirs.

The price lists are read from the file again whenever they are needed: they go with a downgrade.

Downgrade: refused while a budget, a stop, a price ceiling, a waiting run or an approval without the old end is recorded (nothing is deleted).

Revision ID: 0128_spending_budgets
Revises: 0134_platform_switches (the coordinator chains the lanes)
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0128_spending_budgets"
down_revision = "0134_platform_switches"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
OWNER_ROLE = load_settings().db.owner_role
B, NOTICES, WAITS = "spending_budgets", "spending_budget_notices", "spending_budget_waits"
STOPS, LISTS, UNITS = "spending_stops", "provider_price_lists", "provider_price_ceilings"
MAX_TOTAL = 1_500_000_000                         # 0125: no server is ever opened for more
DEV_PROVIDER, DEV_TOTAL = 10_000_000, 40_000_000  # 0061, unchanged
# only a transaction of the platform administrator, in the platform's own organization, reads or writes a line here
OPERATOR = "(tenant_id = current_setting('app.tenant_id', true) AND current_setting('app.platform_admin', true) = 'on')"
SAFE = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
ON, OFF = (f"PERFORM set_config('app.development_total', '{x}', true);" for x in ("on", ""))
SERVER = "(coalesce(current_setting('app.generation_server', true), '') <> '' OR current_database() ~ '_(staging|production)$')"
KINDS = "'whatsapp', 'shorts', 'longform', 'static', 'carousel', 'article'"
START = "date_trunc({0}, clock_timestamp() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'"
PROVIDERS = "'openai', 'elevenlabs', 'heygen', 'cloudinary'"
# a person of the platform who decides; what lets more money out also needs a proof and typed words
PERSON = """actor_id text NOT NULL CHECK (length(btrim(actor_id)) BETWEEN 1 AND 128),
  human_name text NOT NULL CHECK (length(btrim(human_name)) BETWEEN 1 AND 128),
  human_role text NOT NULL CHECK (human_role = 'platform_admin'),
  human boolean NOT NULL CHECK (human),
  confirmation text NULL CHECK (length(btrim(confirmation)) BETWEEN 1 AND 60),
  attestation text NULL CHECK (attestation IN ('SIGNED_IN', 'TERMINAL_CODE')),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 300),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()"""
NEWEST = f"SELECT DISTINCT ON (x.tenant_id, x.scope_key, x.period) x.* FROM {B} x ORDER BY x.tenant_id, x.scope_key, x.period, x.seq DESC"

DDL = f"""
CREATE TABLE {B} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  scope text NOT NULL CHECK (scope IN ('global', 'provider', 'client', 'brand', 'property', 'automation', 'workflow', 'task')),
  provider_id text NULL CHECK (provider_id IN ({PROVIDERS})),
  client_id text NULL REFERENCES tenants(tenant_id),
  client_brand_id text NULL REFERENCES brands(brand_id),
  client_property_id text NULL REFERENCES properties(property_id),
  automation_id text NULL CHECK (automation_id ~ '^[A-Za-z0-9][A-Za-z0-9._:-]{{0,127}}$'),
  task_id text NULL CHECK (task_id ~ '^[0-9a-f]{{8}}(-[0-9a-f]{{4}}){{3}}-[0-9a-f]{{12}}$'),
  workflow_kind text NULL CHECK (workflow_kind IN ({KINDS})),
  scope_key text NOT NULL GENERATED ALWAYS AS
    (scope || ':' || coalesce(provider_id, task_id, automation_id, workflow_kind, client_property_id, client_brand_id, client_id, '*')) STORED,
  period text NOT NULL CHECK (period IN ('day', 'week', 'month', 'custom', 'once')),
  starts_at timestamptz NULL,
  kind text NOT NULL CHECK (kind IN ('SET', 'PAUSE', 'RESUME', 'END')),
  version integer NOT NULL CHECK (version > 0),
  max_microcredits bigint NOT NULL CHECK (max_microcredits BETWEEN 1 AND {MAX_TOTAL}),
  per_piece_max_microcredits bigint NULL CHECK (per_piece_max_microcredits BETWEEN 1 AND max_microcredits),
  per_video_max_microcredits bigint NULL CHECK (per_video_max_microcredits BETWEEN 1 AND max_microcredits),
  per_run_max_microcredits bigint NULL CHECK (per_run_max_microcredits BETWEEN 1 AND max_microcredits),
  warn_percents smallint[] NOT NULL DEFAULT '{{}}'
    CHECK (cardinality(warn_percents) <= 5 AND 1 <= ALL (warn_percents) AND 99 >= ALL (warn_percents)),
  ends_at timestamptz NULL,
  paused boolean NOT NULL DEFAULT false,
  amount_seq bigint NOT NULL DEFAULT 0,
  loosens boolean NOT NULL DEFAULT true,
  {PERSON},
  CONSTRAINT {B}_scope CHECK ((provider_id IS NOT NULL) = (scope = 'provider') AND (workflow_kind IS NOT NULL) = (scope = 'workflow')
    AND (automation_id IS NOT NULL) = (scope = 'automation') AND (client_brand_id IS NOT NULL) = (scope IN ('brand', 'property', 'automation', 'task'))
    AND (client_property_id IS NOT NULL) = (scope = 'property') AND (task_id IS NOT NULL) = (scope = 'task')
    AND (client_id IS NOT NULL) = (scope IN ('client', 'brand', 'property', 'automation', 'task'))),
  CONSTRAINT {B}_period CHECK ((period = 'once') = (scope = 'task') AND (starts_at IS NOT NULL) = (period = 'custom')
    AND (period <> 'custom' OR coalesce(ends_at > starts_at, false))),
  CONSTRAINT {B}_confirmed CHECK (NOT loosens OR (confirmation IS NOT NULL AND attestation IS NOT NULL)),
  UNIQUE (tenant_id, scope_key, period, version)
);
CREATE INDEX {B}_newest ON {B} (tenant_id, scope_key, period, seq DESC);
CREATE TABLE {NOTICES} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  budget_seq bigint NOT NULL REFERENCES {B}(seq),
  period_start timestamptz NOT NULL,
  percent smallint NOT NULL CHECK (percent BETWEEN 1 AND 100),
  used_microcredits bigint NOT NULL CHECK (used_microcredits >= 0),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (budget_seq, period_start, percent)
);
CREATE TABLE {WAITS} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  run_id uuid NOT NULL,
  client_id text NOT NULL REFERENCES tenants(tenant_id),
  client_brand_id text NOT NULL REFERENCES brands(brand_id),
  client_property_id text NULL,
  automation_id text NOT NULL,
  workflow_kind text NOT NULL CHECK (workflow_kind IN ({KINDS})),
  planned jsonb NOT NULL CHECK (jsonb_typeof(planned) = 'object'),
  codes text[] NOT NULL CHECK (cardinality(codes) > 0),
  since timestamptz NOT NULL DEFAULT clock_timestamp(),
  ended_at timestamptz NULL,
  how text NULL CHECK (length(how) BETWEEN 3 AND 200),
  CHECK ((ended_at IS NULL) = (how IS NULL))
);
CREATE UNIQUE INDEX {WAITS}_open ON {WAITS} (run_id) WHERE ended_at IS NULL;
CREATE TABLE {STOPS} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  provider_id text NULL CHECK (provider_id IN ({PROVIDERS})),
  kind text NOT NULL CHECK (kind IN ('STOP', 'RELEASE')),
  {PERSON},
  CONSTRAINT {STOPS}_confirmed CHECK (kind = 'STOP' OR (confirmation IS NOT NULL AND attestation IS NOT NULL))
);
-- lines: [{{provider_id, model_id, unit, version, source, prices: {{name of the price: microcredits for one unit}}}}]
CREATE TABLE {LISTS} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  config_sha256 text NOT NULL CHECK (config_sha256 ~ '^[0-9a-f]{{64}}$'),
  lines jsonb NOT NULL CHECK (jsonb_typeof(lines) = 'array'),
  recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, config_sha256)
);
-- lines: {{model_id: {{name of the price: the most, in microcredits for one unit}}}}
CREATE TABLE {UNITS} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  provider_id text NOT NULL CHECK (provider_id IN ({PROVIDERS})),
  kind text NOT NULL CHECK (kind IN ('SET', 'END')),
  version integer NOT NULL CHECK (version > 0),
  config_sha256 text NOT NULL CHECK (config_sha256 ~ '^[0-9a-f]{{64}}$'),
  lines jsonb NOT NULL CHECK (jsonb_typeof(lines) = 'object'),
  tolerance_percent smallint NOT NULL CHECK (tolerance_percent BETWEEN 0 AND 100),
  loosens boolean NOT NULL DEFAULT true,
  {PERSON},
  CONSTRAINT {UNITS}_confirmed CHECK (NOT loosens OR (confirmation IS NOT NULL AND attestation IS NOT NULL)),
  UNIQUE (tenant_id, provider_id, version)
);

-- what a new line does is read from the line before it, never from the program that writes it
CREATE FUNCTION {B}_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE p {B}%ROWTYPE; live boolean; g record; cap bigint;
BEGIN
  PERFORM development_lock();  -- no order is entered while a budget changes
  SELECT x.* INTO p FROM {B} x WHERE x.tenant_id = NEW.tenant_id AND x.period = NEW.period AND x.scope_key = NEW.scope || ':' ||
    coalesce(NEW.provider_id, NEW.task_id, NEW.automation_id, NEW.workflow_kind, NEW.client_property_id, NEW.client_brand_id, NEW.client_id, '*') ORDER BY x.seq DESC LIMIT 1;
  live := FOUND AND p.kind <> 'END';
  IF NEW.version IS DISTINCT FROM coalesce(p.version, 0) + 1 THEN
    RAISE EXCEPTION 'SPENDING_BUDGET_CHANGED: somebody changed this budget meanwhile' USING ERRCODE = 'check_violation'; END IF;
  NEW.created_at := clock_timestamp();
  IF NEW.kind <> 'SET' THEN
    IF NOT live OR (NEW.kind = 'PAUSE' AND p.paused) OR (NEW.kind = 'RESUME' AND NOT p.paused) THEN
      RAISE EXCEPTION 'SPENDING_BUDGET_CHANGED: this budget is not in that state' USING ERRCODE = 'check_violation'; END IF;
    NEW.max_microcredits := p.max_microcredits; NEW.per_piece_max_microcredits := p.per_piece_max_microcredits;
    NEW.per_video_max_microcredits := p.per_video_max_microcredits; NEW.per_run_max_microcredits := p.per_run_max_microcredits;
    NEW.warn_percents := p.warn_percents; NEW.starts_at := p.starts_at; NEW.ends_at := p.ends_at; NEW.amount_seq := p.amount_seq;
    NEW.paused := NEW.kind = 'PAUSE';
    NEW.loosens := NEW.kind <> 'PAUSE';
    RETURN NEW;
  END IF;
  NEW.warn_percents := ARRAY(SELECT DISTINCT w FROM unnest(NEW.warn_percents) w ORDER BY w);
  NEW.paused := live AND p.paused;  -- another amount never lifts a pause
  NEW.amount_seq := CASE WHEN live AND NEW.max_microcredits = p.max_microcredits THEN p.amount_seq ELSE NEW.seq END;
  NEW.loosens := NOT live OR NEW.max_microcredits > p.max_microcredits
    OR coalesce(NEW.per_piece_max_microcredits, {MAX_TOTAL}) > coalesce(p.per_piece_max_microcredits, {MAX_TOTAL})
    OR coalesce(NEW.per_video_max_microcredits, {MAX_TOTAL}) > coalesce(p.per_video_max_microcredits, {MAX_TOTAL})
    OR coalesce(NEW.per_run_max_microcredits, {MAX_TOTAL}) > coalesce(p.per_run_max_microcredits, {MAX_TOTAL})
    OR coalesce(NEW.ends_at, 'infinity') > coalesce(p.ends_at, 'infinity')
    -- a later first day leaves out what was spent before it. Without a first day on both sides nothing differs; anything that cannot be compared counts as more money
    OR (NEW.starts_at IS DISTINCT FROM p.starts_at AND (NEW.starts_at < p.starts_at) IS NOT TRUE);
  IF NEW.ends_at <= clock_timestamp() THEN
    RAISE EXCEPTION 'SPENDING_BUDGET_ENDS_IN_THE_PAST' USING ERRCODE = 'check_violation'; END IF;
  IF NOT live OR NEW.max_microcredits > p.max_microcredits THEN  -- at most what stands above it; less is always possible
    cap := CASE WHEN NEW.scope = 'provider' THEN {DEV_PROVIDER} ELSE {DEV_TOTAL} END;
    IF {SERVER} THEN
      {ON}
      SELECT * INTO g FROM generation_activation_now();
      {OFF}
      cap := CASE WHEN cardinality(g.why) > 0 THEN 0 WHEN NEW.scope <> 'provider' OR NEW.provider_id = 'cloudinary' THEN g.total WHEN NEW.provider_id = 'openai' THEN g.openai
                  WHEN NEW.provider_id = 'elevenlabs' THEN g.elevenlabs ELSE g.heygen END;
    END IF;
    IF NEW.max_microcredits > cap THEN
      RAISE EXCEPTION 'SPENDING_BUDGET_ABOVE_CEILING' USING ERRCODE = 'check_violation'; END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER {B}_guard BEFORE INSERT ON {B} FOR EACH ROW EXECUTE FUNCTION {B}_guard();

CREATE FUNCTION {STOPS}_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE now_stopped boolean;
BEGIN
  PERFORM development_lock();
  SELECT x.kind = 'STOP' INTO now_stopped FROM {STOPS} x WHERE x.tenant_id = NEW.tenant_id AND x.provider_id IS NOT DISTINCT FROM NEW.provider_id
    ORDER BY x.seq DESC LIMIT 1;
  IF coalesce(now_stopped, false) = (NEW.kind = 'STOP') THEN
    RAISE EXCEPTION 'SPENDING_BUDGET_CHANGED: it is in that state already' USING ERRCODE = 'check_violation'; END IF;
  NEW.created_at := clock_timestamp();
  RETURN NEW;
END $$;
CREATE TRIGGER {STOPS}_guard BEFORE INSERT ON {STOPS} FOR EACH ROW EXECUTE FUNCTION {STOPS}_guard();

CREATE FUNCTION {UNITS}_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE p {UNITS}%ROWTYPE; live boolean; high boolean;
BEGIN
  PERFORM development_lock();
  SELECT x.* INTO p FROM {UNITS} x WHERE x.tenant_id = NEW.tenant_id AND x.provider_id = NEW.provider_id ORDER BY x.seq DESC LIMIT 1;
  live := FOUND AND p.kind <> 'END';
  IF NEW.version IS DISTINCT FROM coalesce(p.version, 0) + 1 OR (NEW.kind = 'END' AND NOT live) THEN
    RAISE EXCEPTION 'SPENDING_BUDGET_CHANGED: somebody changed this meanwhile' USING ERRCODE = 'check_violation'; END IF;
  NEW.created_at := clock_timestamp();
  IF NEW.kind = 'END' THEN NEW.lines := p.lines; NEW.tolerance_percent := p.tolerance_percent; NEW.loosens := true; RETURN NEW; END IF;
  IF NEW.lines = '{{}}'::jsonb OR EXISTS (SELECT 1 FROM jsonb_each(NEW.lines) m WHERE jsonb_typeof(m.value) <> 'object') OR EXISTS (
      SELECT 1 FROM jsonb_each(NEW.lines) m, jsonb_each(m.value) f WHERE jsonb_typeof(f.value) <> 'number' OR f.value::text !~ '^[0-9]{{1,12}}$') THEN
    RAISE EXCEPTION 'SPENDING_PRICE_INVALID' USING ERRCODE = 'check_violation'; END IF;
  -- a new list of the most lets more out when any price may be higher or is new in it, and a bill that was too high is looked at by whoever sets it again
  {ON}
  high := spending_price_problem(NEW.provider_id, NEW.config_sha256) = 'COST';
  {OFF}
  NEW.loosens := NOT live OR NEW.tolerance_percent > p.tolerance_percent OR coalesce(high, false) OR EXISTS (
    SELECT 1 FROM jsonb_each(NEW.lines) m, jsonb_each_text(m.value) f WHERE f.value::bigint > coalesce((p.lines->m.key->>f.key)::bigint, -1));
  RETURN NEW;
END $$;
CREATE TRIGGER {UNITS}_guard BEFORE INSERT ON {UNITS} FOR EACH ROW EXECUTE FUNCTION {UNITS}_guard();

-- ended once, never opened again; the rest of the line stays as it was
CREATE FUNCTION {WAITS}_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.ended_at IS NOT NULL OR NEW.ended_at IS NULL OR (to_jsonb(NEW) - 'ended_at' - 'how') <> (to_jsonb(OLD) - 'ended_at' - 'how') THEN
    RAISE EXCEPTION 'a waiting run is only ended, once'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER {WAITS}_guard BEFORE UPDATE ON {WAITS} FOR EACH ROW EXECUTE FUNCTION {WAITS}_guard();
CREATE TRIGGER {WAITS}_kept BEFORE DELETE ON {WAITS} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

-- every real order of the installation. Orders without a client (tests of the owner, evaluation on a staging server) count for the
-- installation and the provider only. The order that is being booked in this moment is left out: it is the amount that is asked about
CREATE FUNCTION spending_orders() RETURNS TABLE (client_id text, client_brand_id text, client_property_id text, provider_id text, automation_id text, workflow_kind text,
    execution_id uuid, ordered_at timestamptz, open boolean, unclear boolean, amount bigint) LANGUAGE sql STABLE AS $$
  SELECT o.tenant_id, o.brand_id, r.for_property, o.provider_id, a.automation_id, r.workflow_kind, o.execution_id, o.ordered_at, o.open, o.unclear, o.amount
    FROM client_spend_orders() o JOIN client_paid_runs r ON r.execution_id = o.execution_id
    LEFT JOIN client_spend_approvals a ON a.seq = r.standing_seq
  UNION ALL
  SELECT NULL, NULL, NULL, d.provider_id, NULL, NULL, NULL, d.ordered_at, d.open, false, d.amount FROM development_orders() d
   WHERE d.authorization_seq IS NOT NULL
  UNION ALL
  SELECT NULL, NULL, NULL, s.provider_id, NULL, NULL, NULL, s.created_at, x.kind IS NULL, x.kind IS NULL AND s.state = 'UNCERTAIN',
         CASE WHEN x.kind IS NULL THEN s.amount_microcredits WHEN x.kind = 'release' THEN 0 ELSE x.amount_microcredits END
    FROM spend_reservations s LEFT JOIN LATERAL (SELECT l.kind, l.amount_microcredits FROM spend_ledger l
         WHERE l.reservation_id = s.reservation_id AND l.kind IN ('settle', 'release', 'reconcile') ORDER BY l.entry_id DESC LIMIT 1) x ON true
   WHERE NOT s.synthetic AND s.reservation_id::text IS DISTINCT FROM current_setting('app.spending_booking', true)
     AND NOT EXISTS (SELECT 1 FROM development_ledger d WHERE d.reservation_id = s.reservation_id)
     AND NOT EXISTS (SELECT 1 FROM client_spend_ledger c WHERE c.reservation_id = s.reservation_id)
$$;

-- what the open runs may still order
CREATE FUNCTION spending_holds() RETURNS TABLE (client_id text, client_brand_id text, client_property_id text, provider_id text, automation_id text,
    workflow_kind text, execution_id uuid, amount bigint) LANGUAGE sql STABLE AS $$
  SELECT h.tenant_id, h.brand_id, r.for_property, h.provider_id, a.automation_id, r.workflow_kind, h.execution_id, h.amount FROM client_spend_holds() h
    JOIN client_paid_runs r ON r.execution_id = h.execution_id LEFT JOIN client_spend_approvals a ON a.seq = h.standing_seq
$$;

CREATE FUNCTION spending_in_scope(b {B}, p_client text, p_brand text, p_property text, p_provider text, p_automation text, p_kind text, p_run uuid)
  RETURNS boolean
  LANGUAGE sql IMMUTABLE AS $$
  SELECT coalesce(CASE (b).scope WHEN 'global' THEN true WHEN 'provider' THEN (b).provider_id = p_provider WHEN 'client' THEN (b).client_id = p_client
    WHEN 'brand' THEN (b).client_id = p_client AND (b).client_brand_id = p_brand
    WHEN 'property' THEN (b).client_id = p_client AND (b).client_property_id = p_property
    WHEN 'task' THEN (b).client_id = p_client AND (b).task_id = p_run::text
    WHEN 'automation' THEN (b).client_id = p_client AND (b).automation_id = p_automation WHEN 'workflow' THEN (b).workflow_kind = p_kind END, false)
$$;

-- the period of a budget that ``p_at`` is in. A single piece counts from its start on and has no end
CREATE FUNCTION spending_since(b {B}, p_at timestamptz) RETURNS timestamptz LANGUAGE sql STABLE AS $$
  SELECT CASE (b).period WHEN 'custom' THEN (b).starts_at
    WHEN 'once' THEN coalesce((SELECT r.created_at FROM client_paid_runs r WHERE r.execution_id::text = (b).task_id), (b).created_at)
    ELSE date_trunc((b).period, p_at AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' END
$$;
CREATE FUNCTION spending_until(b {B}, p_at timestamptz) RETURNS timestamptz LANGUAGE sql STABLE AS $$
  SELECT CASE (b).period WHEN 'custom' THEN (b).ends_at WHEN 'once' THEN NULL
    ELSE (date_trunc((b).period, p_at AT TIME ZONE 'UTC') + ('1 ' || (b).period)::interval) AT TIME ZONE 'UTC' END
$$;

-- the prices of one provider in one price list that a person confirmed. Other prices are never ordered with (``model_routing.rate_known``)
CREATE FUNCTION spending_prices(p_provider text, p_config text) RETURNS TABLE (model_id text, name text, price bigint) LANGUAGE sql STABLE AS $$
  SELECT l->>'model_id', f.key, f.value::bigint FROM {LISTS} x, jsonb_array_elements(x.lines) l, jsonb_each_text(l->'prices') f
   WHERE x.config_sha256 = p_config AND l->>'provider_id' = p_provider AND l->>'source' IN ('OWNER_VERIFIED', 'SYNTHETIC')
$$;

-- why the prices of a provider hold it: UNKNOWN (a list or a price nobody set a ceiling for), ABOVE, COST (a bill was higher than reserved by more
-- than the tolerance since the ceilings were set). Without ceilings nothing: the rules of 0062 and 0125 are the only ones then
CREATE FUNCTION spending_price_problem(p_provider text, p_config text) RETURNS text LANGUAGE plpgsql STABLE AS $$
DECLARE c {UNITS}%ROWTYPE;
BEGIN
  SELECT x.* INTO c FROM {UNITS} x WHERE x.provider_id = p_provider ORDER BY x.seq DESC LIMIT 1;
  IF NOT FOUND OR c.kind = 'END' THEN RETURN NULL; END IF;
  IF NOT EXISTS (SELECT 1 FROM {LISTS} x WHERE x.config_sha256 = p_config)
      OR EXISTS (SELECT 1 FROM spending_prices(p_provider, p_config) p WHERE c.lines->p.model_id->>p.name IS NULL) THEN RETURN 'UNKNOWN'; END IF;
  IF EXISTS (SELECT 1 FROM spending_prices(p_provider, p_config) p WHERE p.price > (c.lines->p.model_id->>p.name)::bigint) THEN RETURN 'ABOVE'; END IF;
  IF EXISTS (SELECT 1 FROM spend_reservations s JOIN spend_ledger l ON l.reservation_id = s.reservation_id AND l.kind IN ('settle', 'reconcile')
      WHERE NOT s.synthetic AND s.provider_id = p_provider AND l.created_at > c.created_at
        AND l.amount_microcredits * 100 > s.amount_microcredits * (100 + c.tolerance_percent)) THEN RETURN 'COST'; END IF;
  RETURN NULL;
END $$;

-- may work go on with another price list than the one people confirmed? Only while part 3 of the change of the specification is in force: the database asks
-- ``amendment_accepted`` of 0129 itself, and as long as that does not exist the answer is no;
-- and only for a provider whose new prices are inside the ceilings and not further above the confirmed ones than the tolerance.
-- p_provider NULL: of the providers this transaction asks about; if it names none, whether any provider may go on
CREATE FUNCTION spending_prices_follow(p_provider text, p_config text, p_from text) RETURNS boolean LANGUAGE plpgsql STABLE AS $$
DECLARE asked text := coalesce(p_provider, nullif(current_setting('app.price_providers', true), '')); x text; ok boolean; t smallint; moved boolean := false;
BEGIN
  IF p_config IS NULL OR to_regprocedure('amendment_accepted(integer)') IS NULL OR NOT EXISTS (SELECT 1 FROM {LISTS} l WHERE l.config_sha256 = p_from)
    THEN RETURN false; END IF;
  EXECUTE 'SELECT amendment_accepted(3) IS NOT NULL' INTO ok;
  IF ok IS NOT TRUE THEN RETURN false; END IF;
  FOREACH x IN ARRAY string_to_array(coalesce(asked, 'openai,elevenlabs,heygen'), ',') LOOP
    ok := NOT EXISTS ((SELECT * FROM spending_prices(x, p_config) EXCEPT SELECT * FROM spending_prices(x, p_from)));
    IF NOT ok THEN
      SELECT CASE WHEN c.kind = 'SET' THEN c.tolerance_percent END INTO t FROM {UNITS} c WHERE c.provider_id = x ORDER BY c.seq DESC LIMIT 1;
      ok := FOUND AND t IS NOT NULL AND spending_price_problem(x, p_config) IS NULL AND NOT EXISTS (SELECT 1 FROM spending_prices(x, p_config) n
        JOIN spending_prices(x, p_from) o ON o.model_id = n.model_id AND o.name = n.name WHERE n.price * 100 > o.price * (100 + t));
    END IF;
    IF asked IS NOT NULL AND NOT ok THEN RETURN false; END IF;
    moved := moved OR ok;
  END LOOP;
  RETURN moved;
END $$;

-- every budget that does not allow ``p_planned`` (provider -> amount) now. p_run: what this piece ordered before counts for the piece.
-- p_holds: count what other open runs may still order (asked when a run starts), and name the provider behind the code
CREATE FUNCTION spending_budget_problems(p_client text, p_brand text, p_property text, p_automation text, p_kind text, p_planned jsonb, p_run uuid,
    p_holds boolean, p_config text) RETURNS text[] LANGUAGE plpgsql STABLE AS $$
DECLARE b {B}%ROWTYPE; out text[] := '{{}}'; need bigint; used bigint; piece bigint; no text; k text; s record;
BEGIN
  FOR s IN SELECT DISTINCT ON (coalesce(x.provider_id, '')) x.provider_id, x.kind FROM {STOPS} x ORDER BY coalesce(x.provider_id, ''), x.seq DESC LOOP
    IF s.kind = 'STOP' AND s.provider_id IS NULL THEN out := out || 'LIMIT_GLOBAL_STOPPED'::text;
    ELSIF s.kind = 'STOP' AND p_planned ? s.provider_id THEN
      out := out || ('LIMIT_PROVIDER_STOPPED' || CASE WHEN p_holds THEN ':' || s.provider_id ELSE '' END); END IF;
  END LOOP;
  FOR k IN SELECT jsonb_object_keys(p_planned) LOOP
    no := spending_price_problem(k, p_config);
    IF no IS NOT NULL THEN out := out || ('LIMIT_PRICE_' || no || CASE WHEN p_holds THEN ':' || k ELSE '' END); END IF;
  END LOOP;
  FOR b IN {NEWEST} LOOP
    CONTINUE WHEN b.kind = 'END' OR NOT spending_in_scope(b, p_client, p_brand, p_property, b.provider_id, p_automation, p_kind, p_run)
      OR (b.scope = 'provider' AND NOT p_planned ? b.provider_id) OR b.starts_at > clock_timestamp();
    SELECT coalesce(sum(e.value::bigint), 0) INTO need FROM jsonb_each_text(p_planned) e WHERE b.scope <> 'provider' OR e.key = b.provider_id;
    no := NULL;
    IF b.paused THEN no := 'PAUSED';
    ELSIF b.ends_at <= clock_timestamp() THEN no := 'EXPIRED';
    ELSE
      SELECT coalesce(sum(o.amount) FILTER (WHERE o.ordered_at >= spending_since(b, clock_timestamp())), 0),
             coalesce(sum(o.amount) FILTER (WHERE o.execution_id = p_run), 0) INTO used, piece FROM spending_orders() o
       WHERE spending_in_scope(b, o.client_id, o.client_brand_id, o.client_property_id, o.provider_id, o.automation_id, o.workflow_kind, o.execution_id);
      IF p_holds THEN
        SELECT used + coalesce(sum(h.amount), 0) INTO used FROM spending_holds() h
         WHERE spending_in_scope(b, h.client_id, h.client_brand_id, h.client_property_id, h.provider_id, h.automation_id, h.workflow_kind, h.execution_id);
      END IF;
      IF used + need > b.max_microcredits THEN no := 'USED_UP';
      ELSIF piece + need > b.per_piece_max_microcredits THEN no := 'PIECE';
      ELSIF p_kind IN ('shorts', 'longform') AND piece + need > b.per_video_max_microcredits THEN no := 'VIDEO';
      ELSIF p_automation IS NOT NULL AND piece + need > b.per_run_max_microcredits THEN no := 'RUN'; END IF;
    END IF;
    no := 'LIMIT_' || upper(b.scope) || '_' || no || CASE WHEN p_holds AND b.scope = 'provider' THEN ':' || b.provider_id ELSE '' END;
    IF no IS NOT NULL AND NOT no = ANY (out) THEN out := out || no; END IF;
  END LOOP;
  RETURN out;
END $$;

-- asked before an order that no client pays for, and by the trigger below. Waits for every other order, but only where a budget exists
CREATE FUNCTION spending_order_problems(p_provider text, p_amount bigint) RETURNS text[] LANGUAGE plpgsql {SAFE} AS $$
DECLARE out text[] := '{{}}';
BEGIN
  {ON}
  IF EXISTS (SELECT 1 FROM {B}) OR EXISTS (SELECT 1 FROM {STOPS}) OR EXISTS (SELECT 1 FROM {UNITS}) THEN
    IF p_amount > 0 THEN PERFORM development_lock(); END IF;  -- 0: may an order that is reserved still be sent?
    out := spending_budget_problems(NULL, NULL, NULL, NULL, NULL, jsonb_build_object(p_provider, p_amount), NULL, false,
      nullif(current_setting('app.price_list', true), ''));
  END IF;
  {OFF}
  RETURN out;
END $$;

-- the last wall: no program books a real order past the budgets of the installation and of its provider
CREATE FUNCTION spending_order_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE why text[];
BEGIN
  why := spending_order_problems(NEW.provider_id, NEW.amount_microcredits);
  IF cardinality(why) > 0 THEN RAISE EXCEPTION 'SPENDING_BUDGET: %', why[1] USING ERRCODE = 'check_violation'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER spend_reservations_budget BEFORE INSERT ON spend_reservations FOR EACH ROW WHEN (NOT NEW.synthetic)
  EXECUTE FUNCTION spending_order_guard();

-- for the pages of the platform: the newest line of each budget of the caller's own organization with its figures of this period
CREATE FUNCTION spending_budgets_state() RETURNS TABLE (seq bigint, period_start timestamptz, period_end timestamptz, spent bigint, reserved bigint,
    unclear bigint, held bigint) LANGUAGE plpgsql {SAFE} AS $$
DECLARE b {B}%ROWTYPE;
BEGIN
  {ON}
  FOR b IN {NEWEST} LOOP
    CONTINUE WHEN b.tenant_id IS DISTINCT FROM current_setting('app.tenant_id', true);
    seq := b.seq; period_start := spending_since(b, clock_timestamp()); period_end := spending_until(b, clock_timestamp());
    SELECT coalesce(sum(o.amount) FILTER (WHERE NOT o.open), 0), coalesce(sum(o.amount) FILTER (WHERE o.open AND NOT o.unclear), 0),
           coalesce(sum(o.amount) FILTER (WHERE o.unclear), 0) INTO spent, reserved, unclear FROM spending_orders() o
     WHERE o.ordered_at >= period_start AND (b.period <> 'custom' OR o.ordered_at < b.ends_at)
       AND spending_in_scope(b, o.client_id, o.client_brand_id, o.client_property_id, o.provider_id, o.automation_id, o.workflow_kind, o.execution_id);
    SELECT coalesce(sum(h.amount), 0) INTO held FROM spending_holds() h
     WHERE spending_in_scope(b, h.client_id, h.client_brand_id, h.client_property_id, h.provider_id, h.automation_id, h.workflow_kind, h.execution_id);
    RETURN NEXT;
  END LOOP;
  {OFF}
END $$;

-- sums of the installation by client and provider for one period; for a transaction of the platform administrator only
CREATE FUNCTION spending_totals(p_period text) RETURNS TABLE (client_id text, client_brand_id text, provider_id text, workflow_kind text, spent bigint,
    reserved bigint, unclear bigint, held bigint) LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  IF current_setting('app.platform_admin', true) IS DISTINCT FROM 'on' OR p_period NOT IN ('day', 'week', 'month') THEN RETURN; END IF;
  {ON}
  RETURN QUERY SELECT x.c, x.b, x.p, x.k, sum(x.s)::bigint, sum(x.r)::bigint, sum(x.u)::bigint, sum(x.h)::bigint FROM (
      SELECT o.client_id AS c, o.client_brand_id AS b, o.provider_id AS p, o.workflow_kind AS k, CASE WHEN o.open THEN 0 ELSE o.amount END AS s,
             CASE WHEN o.open AND NOT o.unclear THEN o.amount ELSE 0 END AS r, CASE WHEN o.unclear THEN o.amount ELSE 0 END AS u, 0::bigint AS h
        FROM spending_orders() o WHERE o.ordered_at >= {START.format('p_period')}
      UNION ALL SELECT h.client_id, h.client_brand_id, h.provider_id, h.workflow_kind, 0, 0, 0, h.amount FROM spending_holds() h) x
    GROUP BY x.c, x.b, x.p, x.k;
  {OFF}
END $$;

-- the present and the earlier periods of one budget of the caller's own organization: the amount at the end of each, and what was used
CREATE FUNCTION spending_budget_periods(p_seq bigint, p_count integer) RETURNS TABLE (period_start timestamptz, period_end timestamptz,
    max_microcredits bigint, used bigint) LANGUAGE plpgsql {SAFE} AS $$
DECLARE b {B}%ROWTYPE; first timestamptz; at timestamptz; i integer;
BEGIN
  {ON}
  SELECT x.* INTO b FROM {B} x WHERE x.seq = p_seq AND x.tenant_id = current_setting('app.tenant_id', true);
  IF FOUND THEN
    SELECT min(x.created_at) INTO first FROM {B} x WHERE x.tenant_id = b.tenant_id AND x.scope_key = b.scope_key AND x.period = b.period;
    FOR i IN 0 .. least(greatest(p_count, 1), 60) - 1 LOOP
      at := CASE WHEN i = 0 THEN clock_timestamp() ELSE period_start - interval '1 second' END;
      EXIT WHEN i > 0 AND b.period IN ('custom', 'once');
      period_start := spending_since(b, at); period_end := spending_until(b, at);
      EXIT WHEN i > 0 AND period_end <= first;
      SELECT CASE WHEN x.kind <> 'END' THEN x.max_microcredits END INTO max_microcredits FROM {B} x WHERE x.tenant_id = b.tenant_id
         AND x.scope_key = b.scope_key AND x.period = b.period AND x.created_at < coalesce(spending_budget_periods.period_end, 'infinity') ORDER BY x.seq DESC LIMIT 1;
      SELECT coalesce(sum(o.amount), 0) INTO used FROM spending_orders() o WHERE o.ordered_at >= period_start AND o.ordered_at < coalesce(period_end, 'infinity')
         AND spending_in_scope(b, o.client_id, o.client_brand_id, o.client_property_id, o.provider_id, o.automation_id, o.workflow_kind, o.execution_id);
      RETURN NEXT;
    END LOOP;
  END IF;
  {OFF}
END $$;

-- a price list this installation uses now, once for each digest. The digest is of the file the lines were read from
CREATE FUNCTION spending_price_list_seen(p_config text, p_lines jsonb) RETURNS boolean LANGUAGE plpgsql {SAFE} AS $$
DECLARE known boolean; op text := nullif(current_setting('app.price_operator', true), '');
BEGIN
  {ON}
  SELECT EXISTS (SELECT 1 FROM {LISTS} x WHERE x.config_sha256 = p_config) INTO known;
  IF NOT known AND p_lines IS NOT NULL AND op IS NOT NULL THEN
    BEGIN
      INSERT INTO {LISTS} (tenant_id, config_sha256, lines) VALUES (op, p_config, p_lines) ON CONFLICT DO NOTHING;
    EXCEPTION WHEN foreign_key_violation THEN NULL;  -- the platform's own organization is not there yet: the next look records it
    END;
  END IF;
  {OFF}
  RETURN known;
END $$;

-- for the pages: may the prices of ``p_config`` be used where those of ``p_from`` were confirmed?
CREATE FUNCTION spending_prices_accepted(p_provider text, p_config text, p_from text) RETURNS boolean LANGUAGE plpgsql {SAFE} AS $$
DECLARE ok boolean;
BEGIN
  {ON}
  ok := spending_prices_follow(p_provider, p_config, p_from);
  {OFF}
  RETURN ok;
END $$;

-- one provider for the page of the platform administrator, and its orders of the last periods: what was reserved for the orders that are finished,
-- what they really cost, and what is open or unclear
CREATE FUNCTION spending_price_state(p_provider text, p_config text) RETURNS text LANGUAGE plpgsql {SAFE} AS $$
DECLARE no text;
BEGIN
  {ON}
  no := spending_price_problem(p_provider, p_config);
  {OFF}
  RETURN no;
END $$;
CREATE FUNCTION spending_provider_usage(p_period text, p_count integer) RETURNS TABLE (provider_id text, period_start timestamptz, orders bigint,
    finished bigint, estimated bigint, actual bigint, reserved bigint, unclear bigint, higher bigint) LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  IF current_setting('app.platform_admin', true) IS DISTINCT FROM 'on' OR p_period NOT IN ('day', 'week', 'month') THEN RETURN; END IF;
  {ON}
  RETURN QUERY SELECT s.provider_id, date_trunc(p_period, s.created_at AT TIME ZONE 'UTC') AT TIME ZONE 'UTC', count(*),
      count(*) FILTER (WHERE x.kind IN ('settle', 'reconcile')), coalesce(sum(s.amount_microcredits) FILTER (WHERE x.kind IN ('settle', 'reconcile')), 0)::bigint,
      coalesce(sum(x.amount_microcredits) FILTER (WHERE x.kind IN ('settle', 'reconcile')), 0)::bigint,
      coalesce(sum(s.amount_microcredits) FILTER (WHERE x.kind IS NULL AND s.state <> 'UNCERTAIN'), 0)::bigint,
      coalesce(sum(s.amount_microcredits) FILTER (WHERE x.kind IS NULL AND s.state = 'UNCERTAIN'), 0)::bigint,
      count(*) FILTER (WHERE x.kind IN ('settle', 'reconcile') AND x.amount_microcredits > s.amount_microcredits)
    FROM spend_reservations s LEFT JOIN LATERAL (SELECT l.kind, l.amount_microcredits FROM spend_ledger l WHERE l.reservation_id = s.reservation_id
      AND l.kind IN ('settle', 'release', 'reconcile') ORDER BY l.entry_id DESC LIMIT 1) x ON true
   WHERE NOT s.synthetic AND s.created_at >= (date_trunc(p_period, clock_timestamp() AT TIME ZONE 'UTC')
     - (least(greatest(p_count, 1), 60) - 1) * ('1 ' || p_period)::interval) AT TIME ZONE 'UTC' GROUP BY 1, 2;
  {OFF}
END $$;
"""

RUN_PROBLEMS = ("client_spend_run_problems(text, jsonb, text)", "client_spend_run_problems(text, jsonb, text, text, text)")
CLOSING = "    out := out || st.why;\n  END IF;\n"
BOOK = "  why := client_spend_problems(p_execution, prov, amount, p_config);\n"
ASKED = "  out := client_spend_run_problems(p_automation, p_planned, p_config);\n"
# (function, [(text of 0062, text from here on)]): only these places change, and a text that is not found stops the migration
def _follows(old: str, new: str, provider: str) -> tuple[str, str]:
    was = f"IF {old} IS DISTINCT FROM {new} THEN"
    return was, was.replace(" THEN", f" AND NOT spending_prices_follow({provider}, {new}, {old}) THEN")


CHANGES = (
    ("client_spend_problems(uuid, text, bigint, text)", [(CLOSING, CLOSING + "  out := out || spending_budget_problems(r.tenant_id, r.brand_id,"
      " r.for_property, auto, r.workflow_kind, jsonb_build_object(p_provider, p_amount), r.execution_id, false, p_config);\n"),
      (f"BEGIN\n  {ON}\n", f"BEGIN\n  PERFORM set_config('app.price_providers', p_provider, true);\n  {ON}\n")]),
    ("client_spend_budget(text, text, text, bigint, bigint, text, boolean)", [_follows("a.config_sha256", "p_config", "p_provider")]),
    ("client_spend_standing(text, text, text, bigint, bigint, bigint, text, boolean)", [_follows("a.config_sha256", "p_config", "NULL")]),
    ("generation_activation_now()", [_follows("a.config_sha256", "split_part(s, '|', 3)", "NULL"),
                                     ("x.expires_at > clock_timestamp()", "(x.expires_at IS NULL OR x.expires_at > clock_timestamp())")]),
    ("client_spend_book(uuid, uuid, text)", [(BOOK, "  PERFORM set_config('app.spending_booking', p_reservation::text, true);\n" + BOOK
                                              + "  PERFORM set_config('app.spending_booking', '', true);\n")]),
    ("client_spend_open_run(uuid, text, text, text, jsonb, text)", [
        ("who text := p_actor;", "who text := p_actor; piece text; prop text;"),
        (ASKED, "  SELECT x.objective->>'pipeline', x.property_id INTO piece, prop FROM brain_executions x WHERE x.execution_id = p_execution;\n"
                + ASKED.replace("p_config)", "p_config, piece, prop)")),
        ("max_microcredits, config_sha256)", "max_microcredits, config_sha256, workflow_kind, for_property)"),
        ("jsonb_each_text(p_planned) e), p_config);", "jsonb_each_text(p_planned) e), p_config, piece, prop);")]),
)
KIND = [("p_config text)", "p_config text, p_kind text DEFAULT NULL::text, p_property text DEFAULT NULL::text)"),
        (f"  {ON}\n  FOR k IN", f"  PERFORM set_config('app.price_providers', (SELECT string_agg(e.key, ',') FROM jsonb_each(p_planned) e), true);\n  {ON}\n  FOR k IN"),
        (CLOSING, CLOSING + "  out := out || spending_budget_problems(t, b, p_property, p_automation, p_kind, p_planned, NULL, true, p_config);\n")]
INNER = (f"{B}_guard()", f"{WAITS}_guard()", f"{STOPS}_guard()", f"{UNITS}_guard()", "spending_orders()", "spending_holds()",
         f"spending_in_scope({B}, text, text, text, text, text, text, uuid)", f"spending_since({B}, timestamptz)", f"spending_until({B}, timestamptz)",
         "spending_prices(text, text)", "spending_price_problem(text, text)", "spending_prices_follow(text, text, text)",
         "spending_budget_problems(text, text, text, text, text, jsonb, uuid, boolean, text)", "spending_order_guard()")
FUNCS = ("spending_order_problems(text, bigint)", "spending_budgets_state()", "spending_totals(text)", "spending_budget_periods(bigint, integer)",
         "spending_price_list_seen(text, jsonb)", "spending_prices_accepted(text, text, text)", "spending_price_state(text, text)",
         "spending_provider_usage(text, integer)")
# the end date of an approval: (table, constraint, (check of before, check from here on))
_ENDS = ("expires_at > created_at AND expires_at <= created_at + interval '92 days'", "(expires_at IS NULL OR expires_at > created_at)")
_VALUES = """kind = 'END' OR coalesce(environment IS NOT NULL AND config_sha256 IS NOT NULL AND safeguards IS NOT NULL AND {0}
  AND openai_microcredits BETWEEN 0 AND 500000000 AND elevenlabs_microcredits BETWEEN 0 AND 500000000 AND heygen_microcredits BETWEEN 0 AND 500000000
  AND total_microcredits BETWEEN 1 AND 1500000000
  AND greatest(openai_microcredits, elevenlabs_microcredits, heygen_microcredits) BETWEEN 1 AND total_microcredits, false)"""
ENDS = (("generation_activations", "generation_activations_values", tuple(_VALUES.format(x) for x in _ENDS)),
        ("client_spend_approvals", "client_spend_approvals_expiry", tuple(f"kind = 'END' OR coalesce({x}, false)" for x in _ENDS)))
RULES = {B: "what the platform allows itself to spend, decided by its Super Admin", NOTICES: "which warning about a budget was given",
         WAITS: "which run waited because of a budget", STOPS: "when the platform stopped all orders or one supplier",
         LISTS: "the price lists of the suppliers this installation used", UNITS: "the highest unit prices the platform allows"}
KEPT = (B, NOTICES, STOPS, LISTS, UNITS)  # append-only
READ_HERE = ("spend_reservations", "spend_ledger", B, STOPS, LISTS, UNITS)  # sums and refusal codes of the functions above, never rows


def _patch(function: str, changes: list[tuple[str, str]], back: bool, drop: bool = False) -> None:
    steps = "".join(f"""
  IF position({_q(new if back else old)} in d) = 0 THEN RAISE EXCEPTION '{function.split('(')[0]}: the text to change was not found'; END IF;
  d := replace(d, {_q(new if back else old)}, {_q(old if back else new)});""" for old, new in changes)
    op.execute(f"""
DO $do$
DECLARE d text := pg_get_functiondef('{function}'::regprocedure);
BEGIN{steps}
  {f'DROP FUNCTION {function};' if drop else ''}
  EXECUTE d;
END $do$""")


def _q(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def _ends(back: bool) -> None:
    for t, name, checks in ENDS:
        op.execute(f"ALTER TABLE {t} DROP CONSTRAINT {name}")
        op.execute(f"ALTER TABLE {t} ADD CONSTRAINT {name} CHECK ({checks[0 if back else 1]})")


def _kind(back: bool) -> None:
    """``client_spend_run_problems`` asks for the kind of the piece as well: another list of arguments is another function."""
    old, new = RUN_PROBLEMS
    _patch(new if back else old, KIND, back, drop=True)
    op.execute(f"REVOKE ALL ON FUNCTION {old if back else new} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {old if back else new} TO {APP_ROLE}")


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(f"ALTER TABLE client_paid_runs ADD COLUMN workflow_kind text NULL CHECK (workflow_kind IN ({KINDS})), ADD COLUMN for_property text NULL")
    for t in ("client_paid_runs", "brain_executions"):  # the runs of before get the kind they were made with
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE client_paid_runs DISABLE TRIGGER client_paid_runs_append_only")
    op.execute("UPDATE client_paid_runs r SET workflow_kind = x.objective->>'pipeline', for_property = x.property_id FROM brain_executions x"
               f" WHERE x.execution_id = r.execution_id AND x.objective->>'pipeline' IN ({KINDS})")
    op.execute("ALTER TABLE client_paid_runs ENABLE TRIGGER client_paid_runs_append_only")
    for t in ("client_paid_runs", "brain_executions"):
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(DDL)
    for f, changes in CHANGES:
        _patch(f, changes, False)
    _kind(False)
    _ends(False)
    for t in KEPT:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    for t in (*KEPT, WAITS):
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_operator ON {t} USING ({OPERATOR}) WITH CHECK ({OPERATOR})")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
        op.execute(f"GRANT USAGE ON SEQUENCE {t}_seq_seq TO {APP_ROLE}")
    op.execute(f'CREATE POLICY {LISTS}_seen ON {LISTS} FOR INSERT TO "{OWNER_ROLE}" WITH CHECK (current_setting(\'app.development_total\', true) = \'on\')')
    op.execute(f"GRANT UPDATE (ended_at, how) ON {WAITS} TO {APP_ROLE}")
    for t in READ_HERE:
        op.execute(f'CREATE POLICY {t}_installation ON {t} FOR SELECT TO "{OWNER_ROLE}"'
                   " USING (current_setting('app.development_total', true) = 'on')")
    for f in (*INNER, *FUNCS):
        op.execute(f"REVOKE ALL ON FUNCTION {f} FROM PUBLIC")
    for f in FUNCS:
        op.execute(f"GRANT EXECUTE ON FUNCTION {f} TO {APP_ROLE}")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES " + ", ".join(f"('{t}', 'KEEP', '{w}')" for t, w in RULES.items())
           + " ON CONFLICT (table_name) DO NOTHING")


def downgrade() -> None:
    for t in (B, WAITS, STOPS, UNITS, *(t for t, _n, _c in ENDS)):  # the owner must see every row for the guard
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"""
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM {B}) OR EXISTS (SELECT 1 FROM {WAITS}) OR EXISTS (SELECT 1 FROM {STOPS}) OR EXISTS (SELECT 1 FROM {UNITS}) THEN
    RAISE EXCEPTION 'SPENDING_BUDGETS_PRESENT: 0128 cannot be downgraded while budgets are recorded (nothing is deleted)'; END IF;
  IF {' OR '.join(f"EXISTS (SELECT 1 FROM {t} WHERE kind <> 'END' AND (expires_at IS NULL OR expires_at > created_at + interval '92 days'))" for t, _n, _c in ENDS)} THEN
    RAISE EXCEPTION 'APPROVALS_WITHOUT_END_PRESENT: 0128 cannot be downgraded while an approval has no end within 92 days (nothing is deleted)'; END IF;
END $$""")
    _rules("DELETE FROM privacy_rules WHERE table_name IN (" + ", ".join(f"'{t}'" for t in RULES) + ")")
    op.execute("DROP TRIGGER spend_reservations_budget ON spend_reservations")
    for t, _n, _c in ENDS:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    _ends(True)
    _kind(True)
    for f, changes in reversed(CHANGES):
        _patch(f, changes, True)
    for t in READ_HERE[:2]:
        op.execute(f"DROP POLICY {t}_installation ON {t}")
    for f in (*FUNCS, "spending_order_guard()", *(x for x in reversed(INNER) if x.startswith("spending_") and not x.startswith((B, WAITS, STOPS, "spending_order_")))):
        op.execute(f"DROP FUNCTION {f}")
    for t in (NOTICES, WAITS, B, STOPS, LISTS, UNITS):
        op.execute(f"DROP TABLE {t}")
    for t in (B, WAITS, STOPS, UNITS):
        op.execute(f"DROP FUNCTION {t}_guard()")
    op.execute("ALTER TABLE client_paid_runs DROP COLUMN workflow_kind, DROP COLUMN for_property")
