"""Mission 47 (PROPOSED ADR-0079, extends ADR-0076 and ADR-0078; sandbox, pre-T00): the budgets of the Super Admin. Additive.

A budget here only restricts. It never gives money to anybody: a client still needs its own approved budget (0062), and the ceilings of the owner
(0061) or of the two people of a server (0125) stay above everything. No amount comes with this migration; where nobody set a budget, exactly
the rules of before hold.

``spending_budgets``         append-only, in the platform's own organization. One line for each decision; the newest line of a scope and a period
    counts. Scopes: the whole installation, one provider, one client, one brand, one automation, one kind of piece. Periods: a day, a week
    (from Monday) and a month of UTC, as everywhere since 0062. The database says itself whether a line lets more money out than the one
    before (``loosens``): only a proven Super Admin with a typed confirmation can write such a line. Less money, and a pause, work at once.
``spending_budget_notices``  which warning was given, once for each amount, period and percentage.
``spending_budget_waits``    which run of an automation waits because of money, since when, and how that ended.
``client_paid_runs.workflow_kind``  the kind of piece of a paid run, taken from the run itself when it is opened.

Where it is decided: ``client_spend_run_problems`` (a run is opened, what other open runs may still order counts) and
``client_spend_problems`` (each order, asked again while it is booked, under the lock of 0050). Every other real order (tests of the owner,
evaluation on a staging server) is held by a trigger on ``spend_reservations``: the budgets of the installation and of a provider count for it.

Downgrade: refused while a budget or a waiting run is recorded (nothing is deleted).

Revision ID: 0128_spending_budgets
Revises: 0125_generation_activation (the coordinator chains the lanes)
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0128_spending_budgets"
down_revision = "0125_generation_activation"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
OWNER_ROLE = load_settings().db.owner_role
B, NOTICES, WAITS = "spending_budgets", "spending_budget_notices", "spending_budget_waits"
MAX_TOTAL = 1_500_000_000                         # 0125: no server is ever opened for more
DEV_PROVIDER, DEV_TOTAL = 10_000_000, 40_000_000  # 0061, unchanged
# only a transaction of the platform administrator, in the platform's own organization, reads or writes a line here
OPERATOR = "(tenant_id = current_setting('app.tenant_id', true) AND current_setting('app.platform_admin', true) = 'on')"
SAFE = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
ON, OFF = (f"PERFORM set_config('app.development_total', '{x}', true);" for x in ("on", ""))
SERVER = "(coalesce(current_setting('app.generation_server', true), '') <> '' OR current_database() ~ '_(staging|production)$')"
KINDS = "'whatsapp', 'shorts', 'longform', 'static', 'carousel'"
START = "date_trunc({0}, clock_timestamp() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'"
NEWEST = f"SELECT DISTINCT ON (x.tenant_id, x.scope_key, x.period) x.* FROM {B} x ORDER BY x.tenant_id, x.scope_key, x.period, x.seq DESC"

DDL = f"""
CREATE TABLE {B} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  scope text NOT NULL CHECK (scope IN ('global', 'provider', 'client', 'brand', 'automation', 'workflow')),
  provider_id text NULL CHECK (provider_id IN ('openai', 'elevenlabs', 'heygen')),
  client_id text NULL REFERENCES tenants(tenant_id),
  client_brand_id text NULL REFERENCES brands(brand_id),
  automation_id text NULL CHECK (automation_id ~ '^[A-Za-z0-9][A-Za-z0-9._:-]{{0,127}}$'),
  workflow_kind text NULL CHECK (workflow_kind IN ({KINDS})),
  scope_key text NOT NULL GENERATED ALWAYS AS
    (scope || ':' || coalesce(provider_id, automation_id, workflow_kind, client_brand_id, client_id, '*')) STORED,
  period text NOT NULL CHECK (period IN ('day', 'week', 'month')),
  kind text NOT NULL CHECK (kind IN ('SET', 'PAUSE', 'RESUME', 'END')),
  version integer NOT NULL CHECK (version > 0),
  max_microcredits bigint NOT NULL CHECK (max_microcredits BETWEEN 1 AND {MAX_TOTAL}),
  per_piece_max_microcredits bigint NULL CHECK (per_piece_max_microcredits BETWEEN 1 AND max_microcredits),
  warn_percents smallint[] NOT NULL DEFAULT '{{}}'
    CHECK (cardinality(warn_percents) <= 5 AND 1 <= ALL (warn_percents) AND 99 >= ALL (warn_percents)),
  ends_at timestamptz NULL,
  paused boolean NOT NULL DEFAULT false,
  amount_seq bigint NOT NULL DEFAULT 0,
  loosens boolean NOT NULL DEFAULT true,
  confirmation text NULL CHECK (length(btrim(confirmation)) BETWEEN 1 AND 60),
  attestation text NULL CHECK (attestation IN ('SIGNED_IN', 'TERMINAL_CODE')),
  actor_id text NOT NULL CHECK (length(btrim(actor_id)) BETWEEN 1 AND 128),
  human_name text NOT NULL CHECK (length(btrim(human_name)) BETWEEN 1 AND 128),
  human_role text NOT NULL CHECK (human_role = 'platform_admin'),
  human boolean NOT NULL CHECK (human),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 300),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT {B}_scope CHECK ((provider_id IS NOT NULL) = (scope = 'provider') AND (workflow_kind IS NOT NULL) = (scope = 'workflow')
    AND (automation_id IS NOT NULL) = (scope = 'automation') AND (client_brand_id IS NOT NULL) = (scope IN ('brand', 'automation'))
    AND (client_id IS NOT NULL) = (scope IN ('client', 'brand', 'automation'))),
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

-- what a new line does is read from the line before it, never from the program that writes it
CREATE FUNCTION {B}_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE p {B}%ROWTYPE; live boolean; g record; cap bigint;
BEGIN
  PERFORM development_lock();  -- no order is entered while a budget changes
  SELECT x.* INTO p FROM {B} x WHERE x.tenant_id = NEW.tenant_id AND x.period = NEW.period AND x.scope_key = NEW.scope || ':' ||
    coalesce(NEW.provider_id, NEW.automation_id, NEW.workflow_kind, NEW.client_brand_id, NEW.client_id, '*') ORDER BY x.seq DESC LIMIT 1;
  live := FOUND AND p.kind <> 'END';
  IF NEW.version IS DISTINCT FROM coalesce(p.version, 0) + 1 THEN
    RAISE EXCEPTION 'SPENDING_BUDGET_CHANGED: somebody changed this budget meanwhile' USING ERRCODE = 'check_violation'; END IF;
  NEW.created_at := clock_timestamp();
  IF NEW.kind <> 'SET' THEN
    IF NOT live OR (NEW.kind = 'PAUSE' AND p.paused) OR (NEW.kind = 'RESUME' AND NOT p.paused) THEN
      RAISE EXCEPTION 'SPENDING_BUDGET_CHANGED: this budget is not in that state' USING ERRCODE = 'check_violation'; END IF;
    NEW.max_microcredits := p.max_microcredits; NEW.per_piece_max_microcredits := p.per_piece_max_microcredits;
    NEW.warn_percents := p.warn_percents; NEW.ends_at := p.ends_at; NEW.amount_seq := p.amount_seq;
    NEW.paused := NEW.kind = 'PAUSE';
    NEW.loosens := NEW.kind <> 'PAUSE';
    RETURN NEW;
  END IF;
  NEW.warn_percents := ARRAY(SELECT DISTINCT w FROM unnest(NEW.warn_percents) w ORDER BY w);
  NEW.paused := live AND p.paused;  -- another amount never lifts a pause
  NEW.amount_seq := CASE WHEN live AND NEW.max_microcredits = p.max_microcredits THEN p.amount_seq ELSE NEW.seq END;
  NEW.loosens := NOT live OR NEW.max_microcredits > p.max_microcredits
    OR coalesce(NEW.per_piece_max_microcredits, {MAX_TOTAL}) > coalesce(p.per_piece_max_microcredits, {MAX_TOTAL})
    OR coalesce(NEW.ends_at, 'infinity') > coalesce(p.ends_at, 'infinity');
  IF NEW.ends_at <= clock_timestamp() THEN
    RAISE EXCEPTION 'SPENDING_BUDGET_ENDS_IN_THE_PAST' USING ERRCODE = 'check_violation'; END IF;
  IF NOT live OR NEW.max_microcredits > p.max_microcredits THEN  -- at most what stands above it; less is always possible
    cap := CASE WHEN NEW.scope = 'provider' THEN {DEV_PROVIDER} ELSE {DEV_TOTAL} END;
    IF {SERVER} THEN
      {ON}
      SELECT * INTO g FROM generation_activation_now();
      {OFF}
      cap := CASE WHEN cardinality(g.why) > 0 THEN 0 WHEN NEW.scope <> 'provider' THEN g.total WHEN NEW.provider_id = 'openai' THEN g.openai
                  WHEN NEW.provider_id = 'elevenlabs' THEN g.elevenlabs ELSE g.heygen END;
    END IF;
    IF NEW.max_microcredits > cap THEN
      RAISE EXCEPTION 'SPENDING_BUDGET_ABOVE_CEILING' USING ERRCODE = 'check_violation'; END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER {B}_guard BEFORE INSERT ON {B} FOR EACH ROW EXECUTE FUNCTION {B}_guard();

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
CREATE FUNCTION spending_orders() RETURNS TABLE (client_id text, client_brand_id text, provider_id text, automation_id text, workflow_kind text,
    execution_id uuid, ordered_at timestamptz, open boolean, unclear boolean, amount bigint) LANGUAGE sql STABLE AS $$
  SELECT o.tenant_id, o.brand_id, o.provider_id, a.automation_id, r.workflow_kind, o.execution_id, o.ordered_at, o.open, o.unclear, o.amount
    FROM client_spend_orders() o JOIN client_paid_runs r ON r.execution_id = o.execution_id
    LEFT JOIN client_spend_approvals a ON a.seq = r.standing_seq
  UNION ALL
  SELECT NULL, NULL, d.provider_id, NULL, NULL, NULL, d.ordered_at, d.open, false, d.amount FROM development_orders() d
   WHERE d.authorization_seq IS NOT NULL
  UNION ALL
  SELECT NULL, NULL, s.provider_id, NULL, NULL, NULL, s.created_at, x.kind IS NULL, x.kind IS NULL AND s.state = 'UNCERTAIN',
         CASE WHEN x.kind IS NULL THEN s.amount_microcredits WHEN x.kind = 'release' THEN 0 ELSE x.amount_microcredits END
    FROM spend_reservations s LEFT JOIN LATERAL (SELECT l.kind, l.amount_microcredits FROM spend_ledger l
         WHERE l.reservation_id = s.reservation_id AND l.kind IN ('settle', 'release', 'reconcile') ORDER BY l.entry_id DESC LIMIT 1) x ON true
   WHERE NOT s.synthetic AND s.reservation_id::text IS DISTINCT FROM current_setting('app.spending_booking', true)
     AND NOT EXISTS (SELECT 1 FROM development_ledger d WHERE d.reservation_id = s.reservation_id)
     AND NOT EXISTS (SELECT 1 FROM client_spend_ledger c WHERE c.reservation_id = s.reservation_id)
$$;

-- what the open runs may still order
CREATE FUNCTION spending_holds() RETURNS TABLE (client_id text, client_brand_id text, provider_id text, automation_id text, workflow_kind text,
    amount bigint) LANGUAGE sql STABLE AS $$
  SELECT h.tenant_id, h.brand_id, h.provider_id, a.automation_id, r.workflow_kind, h.amount FROM client_spend_holds() h
    JOIN client_paid_runs r ON r.execution_id = h.execution_id LEFT JOIN client_spend_approvals a ON a.seq = h.standing_seq
$$;

CREATE FUNCTION spending_in_scope(b {B}, p_client text, p_brand text, p_provider text, p_automation text, p_kind text) RETURNS boolean
  LANGUAGE sql IMMUTABLE AS $$
  SELECT coalesce(CASE (b).scope WHEN 'global' THEN true WHEN 'provider' THEN (b).provider_id = p_provider WHEN 'client' THEN (b).client_id = p_client
    WHEN 'brand' THEN (b).client_id = p_client AND (b).client_brand_id = p_brand
    WHEN 'automation' THEN (b).client_id = p_client AND (b).automation_id = p_automation WHEN 'workflow' THEN (b).workflow_kind = p_kind END, false)
$$;

-- every budget that does not allow ``p_planned`` (provider -> amount) now. p_run: what this piece ordered before counts for the piece.
-- p_holds: count what other open runs may still order (asked when a run starts), and name the provider behind the code
CREATE FUNCTION spending_budget_problems(p_client text, p_brand text, p_automation text, p_kind text, p_planned jsonb, p_run uuid,
    p_holds boolean) RETURNS text[] LANGUAGE plpgsql STABLE AS $$
DECLARE b {B}%ROWTYPE; out text[] := '{{}}'; need bigint; used bigint; piece bigint; no text;
BEGIN
  FOR b IN {NEWEST} LOOP
    CONTINUE WHEN b.kind = 'END' OR NOT spending_in_scope(b, p_client, p_brand, b.provider_id, p_automation, p_kind)
      OR (b.scope = 'provider' AND NOT p_planned ? b.provider_id);
    SELECT coalesce(sum(e.value::bigint), 0) INTO need FROM jsonb_each_text(p_planned) e WHERE b.scope <> 'provider' OR e.key = b.provider_id;
    no := NULL;
    IF b.paused THEN no := 'PAUSED';
    ELSIF b.ends_at <= clock_timestamp() THEN no := 'EXPIRED';
    ELSE
      SELECT coalesce(sum(o.amount) FILTER (WHERE o.ordered_at >= {START.format('b.period')}), 0),
             coalesce(sum(o.amount) FILTER (WHERE o.execution_id = p_run), 0) INTO used, piece FROM spending_orders() o
       WHERE spending_in_scope(b, o.client_id, o.client_brand_id, o.provider_id, o.automation_id, o.workflow_kind);
      IF p_holds THEN
        SELECT used + coalesce(sum(h.amount), 0) INTO used FROM spending_holds() h
         WHERE spending_in_scope(b, h.client_id, h.client_brand_id, h.provider_id, h.automation_id, h.workflow_kind);
      END IF;
      IF used + need > b.max_microcredits THEN no := 'USED_UP';
      ELSIF piece + need > b.per_piece_max_microcredits THEN no := 'PIECE'; END IF;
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
  IF EXISTS (SELECT 1 FROM {B}) THEN
    IF p_amount > 0 THEN PERFORM development_lock(); END IF;  -- 0: may an order that is reserved still be sent?
    out := spending_budget_problems(NULL, NULL, NULL, NULL, jsonb_build_object(p_provider, p_amount), NULL, false);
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
    seq := b.seq; period_start := {START.format('b.period')};
    period_end := ((period_start AT TIME ZONE 'UTC') + ('1 ' || b.period)::interval) AT TIME ZONE 'UTC';
    SELECT coalesce(sum(o.amount) FILTER (WHERE NOT o.open), 0), coalesce(sum(o.amount) FILTER (WHERE o.open AND NOT o.unclear), 0),
           coalesce(sum(o.amount) FILTER (WHERE o.unclear), 0) INTO spent, reserved, unclear FROM spending_orders() o
     WHERE o.ordered_at >= period_start AND spending_in_scope(b, o.client_id, o.client_brand_id, o.provider_id, o.automation_id, o.workflow_kind);
    SELECT coalesce(sum(h.amount), 0) INTO held FROM spending_holds() h
     WHERE spending_in_scope(b, h.client_id, h.client_brand_id, h.provider_id, h.automation_id, h.workflow_kind);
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
DECLARE b {B}%ROWTYPE; first timestamptz; at timestamp; i integer;
BEGIN
  {ON}
  SELECT x.* INTO b FROM {B} x WHERE x.seq = p_seq AND x.tenant_id = current_setting('app.tenant_id', true);
  IF FOUND THEN
    SELECT min(x.created_at) INTO first FROM {B} x WHERE x.tenant_id = b.tenant_id AND x.scope_key = b.scope_key AND x.period = b.period;
    FOR i IN 0 .. least(greatest(p_count, 1), 60) - 1 LOOP
      at := date_trunc(b.period, clock_timestamp() AT TIME ZONE 'UTC') - i * ('1 ' || b.period)::interval;
      period_start := at AT TIME ZONE 'UTC'; period_end := (at + ('1 ' || b.period)::interval) AT TIME ZONE 'UTC';
      EXIT WHEN period_end <= first;
      SELECT CASE WHEN x.kind <> 'END' THEN x.max_microcredits END INTO max_microcredits FROM {B} x WHERE x.tenant_id = b.tenant_id
         AND x.scope_key = b.scope_key AND x.period = b.period AND x.created_at < spending_budget_periods.period_end ORDER BY x.seq DESC LIMIT 1;
      SELECT coalesce(sum(o.amount), 0) INTO used FROM spending_orders() o WHERE o.ordered_at >= period_start AND o.ordered_at < period_end
         AND spending_in_scope(b, o.client_id, o.client_brand_id, o.provider_id, o.automation_id, o.workflow_kind);
      RETURN NEXT;
    END LOOP;
  END IF;
  {OFF}
END $$;
"""

RUN_PROBLEMS = ("client_spend_run_problems(text, jsonb, text)", "client_spend_run_problems(text, jsonb, text, text)")
CLOSING = "    out := out || st.why;\n  END IF;\n"
BOOK = "  why := client_spend_problems(p_execution, prov, amount, p_config);\n"
ASKED = "  out := client_spend_run_problems(p_automation, p_planned, p_config);\n"
# (function, [(text of 0062, text from here on)]): only these places change, and a text that is not found stops the migration
CHANGES = (
    ("client_spend_problems(uuid, text, bigint, text)", [(CLOSING, CLOSING + "  out := out || spending_budget_problems(r.tenant_id, r.brand_id,"
      " auto, r.workflow_kind, jsonb_build_object(p_provider, p_amount), r.execution_id, false);\n")]),
    ("client_spend_book(uuid, uuid, text)", [(BOOK, "  PERFORM set_config('app.spending_booking', p_reservation::text, true);\n" + BOOK
                                              + "  PERFORM set_config('app.spending_booking', '', true);\n")]),
    ("client_spend_open_run(uuid, text, text, text, jsonb, text)", [
        ("who text := p_actor;", "who text := p_actor; piece text;"),
        (ASKED, "  SELECT x.objective->>'pipeline' INTO piece FROM brain_executions x WHERE x.execution_id = p_execution;\n"
                + ASKED.replace("p_config)", "p_config, piece)")),
        ("max_microcredits, config_sha256)", "max_microcredits, config_sha256, workflow_kind)"),
        ("jsonb_each_text(p_planned) e), p_config);", "jsonb_each_text(p_planned) e), p_config, piece);")]),
)
KIND = [("p_config text)", "p_config text, p_kind text DEFAULT NULL::text)"),
        (CLOSING, CLOSING + "  out := out || spending_budget_problems(t, b, p_automation, p_kind, p_planned, NULL, true);\n")]
INNER = (f"{B}_guard()", f"{WAITS}_guard()", "spending_orders()", "spending_holds()", f"spending_in_scope({B}, text, text, text, text, text)",
         "spending_budget_problems(text, text, text, text, jsonb, uuid, boolean)", "spending_order_guard()")
FUNCS = ("spending_order_problems(text, bigint)", "spending_budgets_state()", "spending_totals(text)", "spending_budget_periods(bigint, integer)")
RULES = {B: "what the platform allows itself to spend, decided by its Super Admin", NOTICES: "which warning about a budget was given",
         WAITS: "which run waited because of a budget"}
READ_HERE = ("spend_reservations", "spend_ledger", B)  # sums and refusal codes of the functions above, never rows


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
    op.execute(f"ALTER TABLE client_paid_runs ADD COLUMN workflow_kind text NULL CHECK (workflow_kind IN ({KINDS}))")
    for t in ("client_paid_runs", "brain_executions"):  # the runs of before get the kind they were made with
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE client_paid_runs DISABLE TRIGGER client_paid_runs_append_only")
    op.execute("UPDATE client_paid_runs r SET workflow_kind = x.objective->>'pipeline' FROM brain_executions x"
               f" WHERE x.execution_id = r.execution_id AND x.objective->>'pipeline' IN ({KINDS})")
    op.execute("ALTER TABLE client_paid_runs ENABLE TRIGGER client_paid_runs_append_only")
    for t in ("client_paid_runs", "brain_executions"):
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(DDL)
    for f, changes in CHANGES:
        _patch(f, changes, False)
    _kind(False)
    for t in (B, NOTICES):
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    for t in (B, NOTICES, WAITS):
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_operator ON {t} USING ({OPERATOR}) WITH CHECK ({OPERATOR})")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
        op.execute(f"GRANT USAGE ON SEQUENCE {t}_seq_seq TO {APP_ROLE}")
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
    for t in (B, WAITS):  # the owner must see every row for the guard
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"""
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM {B}) OR EXISTS (SELECT 1 FROM {WAITS}) THEN
    RAISE EXCEPTION 'SPENDING_BUDGETS_PRESENT: 0128 cannot be downgraded while budgets are recorded (nothing is deleted)'; END IF;
END $$""")
    _rules("DELETE FROM privacy_rules WHERE table_name IN (" + ", ".join(f"'{t}'" for t in RULES) + ")")
    op.execute("DROP TRIGGER spend_reservations_budget ON spend_reservations")
    _kind(True)
    for f, changes in reversed(CHANGES):
        _patch(f, changes, True)
    for t in READ_HERE[:2]:
        op.execute(f"DROP POLICY {t}_installation ON {t}")
    for f in (*FUNCS, "spending_order_guard()", *(x for x in reversed(INNER) if x.startswith("spending_") and not x.startswith((B, WAITS, "spending_order_")))):
        op.execute(f"DROP FUNCTION {f}")
    for t in (NOTICES, WAITS, B):
        op.execute(f"DROP TABLE {t}")
    for t in (B, WAITS):
        op.execute(f"DROP FUNCTION {t}_guard()")
    op.execute("ALTER TABLE client_paid_runs DROP COLUMN workflow_kind")
