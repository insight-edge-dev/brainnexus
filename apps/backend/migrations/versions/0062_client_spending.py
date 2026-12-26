"""Mission 45 (PROPOSED ADR-0076, beyond RC4; sandbox, pre-T00): a client's normal spending for real AI content.

Until now real provider orders had two purposes: the staging evaluation (0019) and the owner's development test (0050).
This adds the third, a client's own content, with the same construction: the rules live here, so no application code can
pass them. It approves nothing and switches nothing on; without a row in ``client_spend_approvals`` nothing can be bought.

``client_spend_approvals``  append-only; a named person allows money. A budget: one client (optionally one brand), one
    provider, so much in each day, week or month (UTC). A standing approval: one automation, one total, an end date. Both
    end by themselves after at most 92 days. A budget that ran out of time blocks until a person renews or ends it.
``client_paid_runs``        one row for each real production run: the person it orders for (who started it, or who gave the
    standing approval of its automation) and the most it may order from each provider. Written only by ``client_spend_open_run``, one at a time in the whole
    installation; the money other open runs may still order is counted, so two starts at once never share the same money.
``client_spend_ledger``     every order of such a run; written only by the functions and triggers below. All orders of a
    period count, whichever approval they were made under: a new approval never resets the money.

The owner's written ceilings of 0061 stay the outer wall and are not raised: ``development_orders`` now also returns the
client orders, so tests and client content together never pass USD 10 for a provider and USD 40 in all.

``paid_start_codes``: on a development installation nobody is signed in with a second factor; a person proves to be one
with a code that is shown only at an interactive terminal. Only its hash is stored.

``studio_records`` and ``api_replays``: the studio's requests, files and receipts and the answers of repeated requests, which
so far lived in the memory of one API process (known issue 20).

Downgrade: refused while an approval, a paid run or an order exists (nothing of them is deleted). The studio's records go with
their tables, as they went with every restart of the older version: take a backup first.

Revision ID: 0062_client_spending
Revises: 0080_sources_and_competitors (merged first; the number is the lane's, the order is this line)
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0062_client_spending"
down_revision = "0080_sources_and_competitors"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
OWNER_ROLE = load_settings().db.owner_role
PROVIDER_CAP, TOTAL_CAP = 10_000_000, 40_000_000  # 0061: the owner's written budget of 2026-12-26
APPROVALS, RUNS, ENDS, LEDGER, CODES = ("client_spend_approvals", "client_paid_runs", "client_paid_run_ends",
                                        "client_spend_ledger", "paid_start_codes")
RECORDS, REPLAYS = "studio_records", "api_replays"
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
BRAND = "coalesce(current_setting('app.brand_id', true), '')"
SEES = f"{TENANT} AND ({BRAND} = '' OR brand_id IS NULL OR brand_id = {BRAND})"
WRITES = f"{TENANT} AND ({BRAND} = '' OR brand_id = {BRAND})"
SAFE = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
ON, OFF = (f"PERFORM set_config('app.development_total', '{x}', true);" for x in ("on", ""))
OPEN_HOURS = 24  # an open run holds its money at most this long

ORDERS_0050 = """
  SELECT r.provider_id, r.authorization_seq, r.run_key, r.created_at, x.kind IS NULL,
         CASE WHEN x.kind IS NULL THEN r.amount_microcredits WHEN x.kind = 'release' THEN 0 ELSE x.amount_microcredits END
    FROM development_ledger r LEFT JOIN LATERAL (SELECT l.kind, l.amount_microcredits FROM development_ledger l
         WHERE l.reservation_id = r.reservation_id AND l.kind <> 'reserve' ORDER BY l.seq DESC LIMIT 1) x ON true
   WHERE r.kind = 'reserve'"""


def _orders(also: str = "") -> str:
    return ("CREATE OR REPLACE FUNCTION development_orders() RETURNS TABLE (provider_id text, authorization_seq bigint,"
            " run_key text, ordered_at timestamptz, open boolean, amount bigint) LANGUAGE sql STABLE AS $$"
            f"{ORDERS_0050}{also}\n$$")


DDL = f"""
CREATE TABLE {APPROVALS} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL REFERENCES brands(brand_id),
  provider_id text NULL CHECK (provider_id IN ('openai', 'elevenlabs', 'heygen')),
  automation_id text NULL CHECK (automation_id ~ '^[A-Za-z0-9][A-Za-z0-9._:-]{{0,127}}$'),
  kind text NOT NULL CHECK (kind IN ('APPROVE', 'END')),
  period text NULL CHECK (period IN ('day', 'week', 'month', 'total')),
  max_microcredits bigint NULL,
  per_run_max_microcredits bigint NULL,
  config_sha256 text NULL CHECK (config_sha256 ~ '^[0-9a-f]{{64}}$'),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 128),
  human_name text NOT NULL CHECK (length(human_name) BETWEEN 1 AND 120),
  human_role text NOT NULL CHECK (length(human_role) BETWEEN 1 AND 64),
  human boolean NOT NULL,
  attestation text NULL,
  reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 300),
  expires_at timestamptz NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT {APPROVALS}_scope CHECK ((automation_id IS NULL) = (provider_id IS NOT NULL)
    AND (automation_id IS NULL OR brand_id IS NOT NULL)),
  CONSTRAINT {APPROVALS}_by_a_person CHECK (kind = 'END' OR coalesce(human AND human_role IN ('platform_admin',
    'billing_approver') AND attestation IN ('SIGNED_IN', 'TERMINAL_CODE') AND config_sha256 IS NOT NULL, false)),
  CONSTRAINT {APPROVALS}_expiry CHECK (kind = 'END' OR coalesce(expires_at > created_at
    AND expires_at <= created_at + interval '92 days', false)),
  CONSTRAINT {APPROVALS}_limits CHECK (kind = 'END' OR coalesce(per_run_max_microcredits > 0
    AND per_run_max_microcredits <= max_microcredits AND (period = 'total') = (automation_id IS NOT NULL)
    AND max_microcredits <= CASE WHEN automation_id IS NULL THEN {PROVIDER_CAP} ELSE {TOTAL_CAP} END, false))
);
CREATE INDEX {APPROVALS}_latest ON {APPROVALS} (tenant_id, provider_id, automation_id, seq);
CREATE TABLE {RUNS} (
  execution_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  origin text NOT NULL CHECK (origin IN ('PERSON', 'AUTOMATION')),
  started_by text NOT NULL CHECK (length(started_by) BETWEEN 1 AND 200),
  attestation text NOT NULL CHECK (attestation IN ('SIGNED_IN', 'TERMINAL_CODE', 'STANDING_APPROVAL')),
  standing_seq bigint NULL REFERENCES {APPROVALS}(seq),
  planned jsonb NOT NULL CHECK (jsonb_typeof(planned) = 'object'),
  max_microcredits bigint NOT NULL CHECK (max_microcredits > 0),
  config_sha256 text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((origin = 'AUTOMATION') = (standing_seq IS NOT NULL)),
  CHECK ((origin = 'AUTOMATION') = (attestation = 'STANDING_APPROVAL'))
);
CREATE INDEX {RUNS}_client ON {RUNS} (tenant_id, created_at);
CREATE TABLE {ENDS} (
  execution_id uuid PRIMARY KEY REFERENCES {RUNS}(execution_id),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE {LEDGER} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  execution_id uuid NOT NULL REFERENCES {RUNS}(execution_id),
  reservation_id uuid NOT NULL,
  provider_id text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('reserve', 'uncertain', 'settle', 'release', 'reconcile')),
  amount_microcredits bigint NOT NULL CHECK (amount_microcredits >= 0),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (reservation_id, kind)
);
CREATE INDEX {LEDGER}_run ON {LEDGER} (execution_id, provider_id);
CREATE INDEX {LEDGER}_client ON {LEDGER} (tenant_id, provider_id, created_at);
CREATE TABLE {CODES} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 128),
  human_name text NOT NULL CHECK (length(human_name) BETWEEN 1 AND 120),
  code_sha256 text NOT NULL CHECK (code_sha256 ~ '^[0-9a-f]{{64}}$'),
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (expires_at > created_at AND expires_at <= created_at + interval '12 hours')
);
CREATE INDEX {CODES}_latest ON {CODES} (tenant_id, actor_id, seq);
-- no foreign keys: what an older installation kept in its state file is taken over even when its client is gone
CREATE TABLE {RECORDS} (
  seq bigserial UNIQUE,
  tenant_id text NOT NULL CHECK (length(tenant_id) BETWEEN 1 AND 128),
  kind text NOT NULL CHECK (kind IN ('request', 'asset', 'receipt', 'workflow')),
  record_id text NOT NULL CHECK (length(record_id) BETWEEN 1 AND 300),
  brand_id text NULL,
  record json NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (tenant_id, kind, record_id)
);
CREATE INDEX {RECORDS}_list ON {RECORDS} (tenant_id, kind, seq);
CREATE TABLE {REPLAYS} (
  tenant_id text NOT NULL CHECK (length(tenant_id) BETWEEN 1 AND 128),
  operation text NOT NULL CHECK (length(operation) BETWEEN 1 AND 200),
  idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 1 AND 200),
  body_sha256 text NOT NULL,
  status integer NOT NULL CHECK (status BETWEEN 200 AND 599),
  answer json NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (tenant_id, operation, idempotency_key)
);

-- the last word on every client order, and whether nobody knows yet if it was charged
CREATE FUNCTION client_spend_orders() RETURNS TABLE (tenant_id text, brand_id text, provider_id text, execution_id uuid,
    ordered_at timestamptz, open boolean, unclear boolean, above boolean, ended_at timestamptz, amount bigint)
  LANGUAGE sql STABLE AS $$
  SELECT r.tenant_id, r.brand_id, r.provider_id, r.execution_id, r.created_at, x.kind IS NULL,
         x.kind IS NULL AND EXISTS (SELECT 1 FROM {LEDGER} u WHERE u.reservation_id = r.reservation_id AND u.kind = 'uncertain'),
         coalesce(x.kind <> 'release' AND x.amount_microcredits > r.amount_microcredits, false), x.created_at,
         CASE WHEN x.kind IS NULL THEN r.amount_microcredits WHEN x.kind = 'release' THEN 0 ELSE x.amount_microcredits END
    FROM {LEDGER} r LEFT JOIN LATERAL (SELECT l.kind, l.amount_microcredits, l.created_at FROM {LEDGER} l
         WHERE l.reservation_id = r.reservation_id AND l.kind IN ('settle', 'release', 'reconcile')
         ORDER BY l.seq DESC LIMIT 1) x ON true
   WHERE r.kind = 'reserve'
$$;

-- what the open runs may still order: their maximum less what they ordered
CREATE FUNCTION client_spend_holds() RETURNS TABLE (tenant_id text, brand_id text, provider_id text, execution_id uuid,
    standing_seq bigint, amount bigint) LANGUAGE sql STABLE AS $$
  SELECT r.tenant_id, r.brand_id, k.key, r.execution_id, r.standing_seq,
         greatest(k.value::bigint - coalesce((SELECT sum(o.amount) FROM client_spend_orders() o
           WHERE o.execution_id = r.execution_id AND o.provider_id = k.key), 0), 0)::bigint
    FROM {RUNS} r CROSS JOIN LATERAL jsonb_each_text(r.planned) k
   WHERE r.created_at > clock_timestamp() - interval '{OPEN_HOURS} hours'
     AND NOT EXISTS (SELECT 1 FROM {ENDS} e WHERE e.execution_id = r.execution_id)
$$;

-- why the client's own budgets do not cover p_amount more. p_whole: all the run orders from this provider.
-- p_holds: count what other open runs may still order (asked when a run starts)
CREATE FUNCTION client_spend_budget(p_tenant text, p_brand text, p_provider text, p_amount bigint, p_whole bigint,
    p_config text, p_holds boolean) RETURNS text[] LANGUAGE plpgsql STABLE AS $$
DECLARE a {APPROVALS}%ROWTYPE; out text[] := '{{}}'; live boolean := false; past boolean := false; used bigint; since timestamptz;
BEGIN
  FOR a IN SELECT DISTINCT ON (coalesce(x.brand_id, '')) x.* FROM {APPROVALS} x WHERE x.tenant_id = p_tenant
      AND x.automation_id IS NULL AND x.provider_id = p_provider AND (x.brand_id IS NULL OR x.brand_id = p_brand)
      ORDER BY coalesce(x.brand_id, ''), x.seq DESC LOOP
    IF a.kind = 'END' THEN past := true; CONTINUE; END IF;
    live := true;
    IF a.expires_at <= clock_timestamp() THEN out := out || 'CLIENT_BUDGET_EXPIRED'::text; CONTINUE; END IF;
    IF a.config_sha256 IS DISTINCT FROM p_config THEN out := out || 'CLIENT_PRICES_CHANGED'::text; END IF;
    IF EXISTS (SELECT 1 FROM client_spend_orders() o WHERE o.tenant_id = p_tenant AND o.provider_id = p_provider
               AND o.above AND o.ended_at > a.created_at) THEN out := out || 'CLIENT_COST_ABOVE_RESERVED'::text; END IF;
    since := date_trunc(a.period, clock_timestamp() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC';
    SELECT coalesce(sum(o.amount), 0) INTO used FROM client_spend_orders() o WHERE o.tenant_id = p_tenant
       AND o.provider_id = p_provider AND (a.brand_id IS NULL OR o.brand_id = a.brand_id) AND o.ordered_at >= since;
    IF p_holds THEN
      SELECT used + coalesce(sum(h.amount), 0) INTO used FROM client_spend_holds() h WHERE h.tenant_id = p_tenant
         AND h.provider_id = p_provider AND (a.brand_id IS NULL OR h.brand_id = a.brand_id);
    END IF;
    IF used + p_amount > a.max_microcredits THEN out := out || 'CLIENT_BUDGET_USED_UP'::text; END IF;
    IF p_whole > a.per_run_max_microcredits THEN out := out || 'CLIENT_RUN_ABOVE_BUDGET'::text; END IF;
  END LOOP;
  IF NOT live THEN out := out || CASE WHEN past THEN 'CLIENT_BUDGET_ENDED' ELSE 'CLIENT_BUDGET_MISSING' END; END IF;
  IF EXISTS (SELECT 1 FROM client_spend_orders() o WHERE o.tenant_id = p_tenant AND o.provider_id = p_provider AND o.unclear)
    THEN out := out || 'CLIENT_CHARGE_UNCLEAR'::text; END IF;
  RETURN out;
END $$;

-- the owner's written ceilings: tests and client content of the whole installation, for ever
CREATE FUNCTION client_spend_wall(p_provider text, p_amount bigint, p_holds boolean) RETURNS text[]
  LANGUAGE plpgsql STABLE AS $$
DECLARE used bigint; held bigint := 0;
BEGIN
  SELECT coalesce(sum(o.amount), 0) INTO used FROM development_orders() o WHERE p_provider IS NULL OR o.provider_id = p_provider;
  IF p_holds THEN
    SELECT coalesce(sum(h.amount), 0) INTO held FROM client_spend_holds() h WHERE p_provider IS NULL OR h.provider_id = p_provider;
  END IF;
  IF used + held + p_amount > (CASE WHEN p_provider IS NULL THEN {TOTAL_CAP} ELSE {PROVIDER_CAP} END) THEN
    RETURN ARRAY[CASE WHEN p_provider IS NULL THEN 'OWNER_TOTAL_LIMIT' ELSE 'OWNER_PROVIDER_LIMIT' END];
  END IF;
  RETURN '{{}}';
END $$;

-- the standing approval that decides for an automation (``p_seq``: the one a run was started under)
CREATE FUNCTION client_spend_standing(p_tenant text, p_brand text, p_automation text, p_seq bigint, p_amount bigint,
    p_whole bigint, p_config text, p_holds boolean, OUT seq bigint, OUT why text[]) LANGUAGE plpgsql STABLE AS $$
DECLARE a {APPROVALS}%ROWTYPE; used bigint;
BEGIN
  why := '{{}}';
  SELECT x.* INTO a FROM {APPROVALS} x WHERE x.tenant_id = p_tenant AND x.brand_id = p_brand
     AND x.automation_id = p_automation ORDER BY x.seq DESC LIMIT 1;
  IF NOT FOUND THEN why := ARRAY['CLIENT_STANDING_MISSING']; RETURN; END IF;
  seq := a.seq;
  IF a.kind = 'END' OR (p_seq IS NOT NULL AND p_seq <> a.seq) THEN why := ARRAY['CLIENT_STANDING_ENDED']; RETURN; END IF;
  IF a.expires_at <= clock_timestamp() THEN why := why || 'CLIENT_STANDING_EXPIRED'::text; END IF;
  IF a.config_sha256 IS DISTINCT FROM p_config THEN why := why || 'CLIENT_PRICES_CHANGED'::text; END IF;
  SELECT coalesce(sum(o.amount), 0) INTO used FROM client_spend_orders() o JOIN {RUNS} r ON r.execution_id = o.execution_id
   WHERE r.standing_seq = a.seq;
  IF p_holds THEN
    SELECT used + coalesce(sum(h.amount), 0) INTO used FROM client_spend_holds() h WHERE h.standing_seq = a.seq;
  END IF;
  IF used + p_amount > a.max_microcredits THEN why := why || 'CLIENT_STANDING_USED_UP'::text; END IF;
  IF p_whole > a.per_run_max_microcredits THEN why := why || 'CLIENT_STANDING_RUN_LIMIT'::text; END IF;
END $$;

-- every reason why a run that may order ``p_planned`` cannot start now; read-only. "CODE:provider" names the provider
CREATE FUNCTION client_spend_run_problems(p_automation text, p_planned jsonb, p_config text) RETURNS text[]
  LANGUAGE plpgsql {SAFE} AS $$
DECLARE t text := current_setting('app.tenant_id', true); b text := nullif(current_setting('app.brand_id', true), '');
        k record; whole bigint := 0; out text[] := '{{}}'; st record;
BEGIN
  IF t IS NULL OR b IS NULL OR p_planned IS NULL OR jsonb_typeof(p_planned) <> 'object' OR p_planned = '{{}}'::jsonb
     OR EXISTS (SELECT 1 FROM jsonb_each(p_planned) e WHERE jsonb_typeof(e.value) <> 'number'
                OR e.value::text !~ '^[1-9][0-9]{{0,11}}$' OR e.key NOT IN ('openai', 'elevenlabs', 'heygen')) THEN
    RETURN ARRAY['CLIENT_PLAN_INVALID'];
  END IF;
  {ON}
  FOR k IN SELECT e.key AS provider, e.value::bigint AS amount FROM jsonb_each_text(p_planned) e ORDER BY e.key LOOP
    whole := whole + k.amount;
    out := out || ARRAY(SELECT w || ':' || k.provider FROM unnest(client_spend_budget(t, b, k.provider, k.amount, k.amount, p_config, true)
                          || client_spend_wall(k.provider, k.amount, true)) w);
  END LOOP;
  out := out || client_spend_wall(NULL, whole, true);
  IF p_automation IS NOT NULL THEN
    SELECT * INTO st FROM client_spend_standing(t, b, p_automation, NULL, whole, whole, p_config, true);
    out := out || st.why;
  END IF;
  {OFF}
  RETURN out;
END $$;

-- the only way a paid run comes into being; one at a time in the whole installation. Empty = it may order
CREATE FUNCTION client_spend_open_run(p_execution uuid, p_actor text, p_attestation text, p_automation text, p_planned jsonb,
    p_config text) RETURNS text[] LANGUAGE plpgsql {SAFE} AS $$
DECLARE t text := current_setting('app.tenant_id', true); b text := nullif(current_setting('app.brand_id', true), '');
        out text[]; st bigint; who text := p_actor;
BEGIN
  PERFORM development_lock();
  IF NOT EXISTS (SELECT 1 FROM brain_executions x WHERE x.execution_id = p_execution AND x.tenant_id = t AND x.brand_id = b
                 AND x.objective->>'ai_mode' = 'real') OR EXISTS (SELECT 1 FROM {RUNS} r WHERE r.execution_id = p_execution) THEN
    RETURN ARRAY['CLIENT_RUN_UNKNOWN'];
  END IF;
  out := client_spend_run_problems(p_automation, p_planned, p_config);
  IF cardinality(out) > 0 THEN RETURN out; END IF;
  IF p_automation IS NOT NULL THEN
    SELECT x.seq, x.actor_id INTO st, who FROM {APPROVALS} x WHERE x.tenant_id = t AND x.brand_id = b
       AND x.automation_id = p_automation ORDER BY x.seq DESC LIMIT 1;
  END IF;
  INSERT INTO {RUNS} (execution_id, tenant_id, brand_id, origin, started_by, attestation, standing_seq, planned,
                      max_microcredits, config_sha256)
  VALUES (p_execution, t, b, CASE WHEN p_automation IS NULL THEN 'PERSON' ELSE 'AUTOMATION' END, who, p_attestation, st,
          p_planned, (SELECT sum(e.value::bigint) FROM jsonb_each_text(p_planned) e), p_config);
  RETURN '{{}}';
END $$;

-- every reason why this run may not order p_amount from this provider now; empty = it may
CREATE FUNCTION client_spend_problems(p_execution uuid, p_provider text, p_amount bigint, p_config text) RETURNS text[]
  LANGUAGE plpgsql {SAFE} AS $$
DECLARE r {RUNS}%ROWTYPE; out text[] := '{{}}'; used bigint; st record; auto text;
BEGIN
  {ON}
  SELECT * INTO r FROM {RUNS} x WHERE x.execution_id = p_execution AND x.tenant_id = current_setting('app.tenant_id', true)
     AND x.brand_id = current_setting('app.brand_id', true);
  IF NOT FOUND THEN {OFF} RETURN ARRAY['CLIENT_RUN_NOT_APPROVED']; END IF;
  IF EXISTS (SELECT 1 FROM {ENDS} e WHERE e.execution_id = r.execution_id)
     OR r.created_at <= clock_timestamp() - interval '{OPEN_HOURS} hours' THEN out := out || 'CLIENT_RUN_ENDED'::text; END IF;
  SELECT coalesce(sum(o.amount), 0) INTO used FROM client_spend_orders() o
   WHERE o.execution_id = r.execution_id AND o.provider_id = p_provider;
  IF used + p_amount > coalesce((r.planned->>p_provider)::bigint, 0) THEN out := out || 'CLIENT_RUN_LIMIT'::text; END IF;
  out := out || client_spend_budget(r.tenant_id, r.brand_id, p_provider, p_amount, used + p_amount, p_config, false)
             || client_spend_wall(p_provider, p_amount, false) || client_spend_wall(NULL, p_amount, false);
  IF r.standing_seq IS NOT NULL THEN
    SELECT x.automation_id INTO auto FROM {APPROVALS} x WHERE x.seq = r.standing_seq;
    SELECT * INTO st FROM client_spend_standing(r.tenant_id, r.brand_id, auto, r.standing_seq, p_amount, p_amount, p_config, false);
    out := out || st.why;
  END IF;
  {OFF}
  RETURN out;
END $$;

-- the only way an order enters the ledger. NULL = booked, else the reason
CREATE FUNCTION client_spend_book(p_execution uuid, p_reservation uuid, p_config text) RETURNS text
  LANGUAGE plpgsql {SAFE} AS $$
DECLARE prov text; amount bigint; why text[];
BEGIN
  PERFORM development_lock();
  SELECT r.provider_id, r.amount_microcredits INTO prov, amount FROM spend_reservations r
   WHERE r.reservation_id = p_reservation AND r.tenant_id = current_setting('app.tenant_id', true)
     AND r.brand_id = current_setting('app.brand_id', true) AND r.state = 'RESERVED' AND NOT r.synthetic;
  IF NOT FOUND THEN RETURN 'CLIENT_RUN_NOT_APPROVED'; END IF;
  why := client_spend_problems(p_execution, prov, amount, p_config);
  IF cardinality(why) > 0 THEN RETURN why[1]; END IF;
  INSERT INTO {LEDGER} (tenant_id, brand_id, execution_id, reservation_id, provider_id, kind, amount_microcredits)
  VALUES (current_setting('app.tenant_id'), current_setting('app.brand_id'), p_execution, p_reservation, prov, 'reserve', amount);
  RETURN NULL;
END $$;

-- the run orders nothing more: what it did not use is free for others
CREATE FUNCTION client_spend_end_run(p_execution uuid) RETURNS void LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  INSERT INTO {ENDS} (execution_id, tenant_id, brand_id) SELECT r.execution_id, r.tenant_id, r.brand_id FROM {RUNS} r
   WHERE r.execution_id = p_execution AND r.tenant_id = current_setting('app.tenant_id', true) ON CONFLICT DO NOTHING;
END $$;

-- sums for the pages, of the caller's own client only
CREATE FUNCTION client_spend_used(p_brand text, p_provider text, p_period text, p_standing bigint, OUT spent bigint,
    OUT reserved bigint, OUT unclear bigint, OUT held bigint) LANGUAGE plpgsql {SAFE} AS $$
DECLARE t text := current_setting('app.tenant_id', true);
BEGIN
  {ON}
  SELECT coalesce(sum(o.amount) FILTER (WHERE NOT o.open), 0), coalesce(sum(o.amount) FILTER (WHERE o.open AND NOT o.unclear), 0),
         coalesce(sum(o.amount) FILTER (WHERE o.unclear), 0) INTO spent, reserved, unclear
    FROM client_spend_orders() o JOIN {RUNS} r ON r.execution_id = o.execution_id
   WHERE o.tenant_id = t AND (p_brand IS NULL OR o.brand_id = p_brand) AND (p_provider IS NULL OR o.provider_id = p_provider)
     AND (p_standing IS NULL OR r.standing_seq = p_standing) AND (p_period IS NULL OR p_period = 'total'
          OR o.ordered_at >= date_trunc(p_period, clock_timestamp() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC');
  SELECT coalesce(sum(h.amount), 0) INTO held FROM client_spend_holds() h WHERE h.tenant_id = t
     AND (p_brand IS NULL OR h.brand_id = p_brand) AND (p_provider IS NULL OR h.provider_id = p_provider)
     AND (p_standing IS NULL OR h.standing_seq = p_standing);
  {OFF}
END $$;

-- a record of another client or brand is refused, an unknown one is not found: the pages keep saying which
CREATE FUNCTION studio_record_exists(p_kind text, p_id text) RETURNS boolean LANGUAGE plpgsql {SAFE} AS $$
DECLARE found_it boolean;
BEGIN
  {ON}
  SELECT EXISTS (SELECT 1 FROM {RECORDS} WHERE kind = p_kind AND record_id = p_id) INTO found_it;
  {OFF}
  RETURN found_it;
END $$;

CREATE FUNCTION client_spend_follow_ledger() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  INSERT INTO {LEDGER} (tenant_id, brand_id, execution_id, reservation_id, provider_id, kind, amount_microcredits)
  SELECT b.tenant_id, b.brand_id, b.execution_id, b.reservation_id, b.provider_id, NEW.kind,
         CASE WHEN NEW.kind = 'release' THEN 0 ELSE NEW.amount_microcredits END
    FROM {LEDGER} b WHERE b.reservation_id = NEW.reservation_id AND b.kind = 'reserve';
  RETURN NULL;
END $$;
CREATE TRIGGER spend_ledger_client AFTER INSERT ON spend_ledger FOR EACH ROW
  WHEN (NEW.kind <> 'reserve' AND NOT NEW.synthetic) EXECUTE FUNCTION client_spend_follow_ledger();
CREATE FUNCTION client_spend_uncertain() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  INSERT INTO {LEDGER} (tenant_id, brand_id, execution_id, reservation_id, provider_id, kind, amount_microcredits)
  SELECT b.tenant_id, b.brand_id, b.execution_id, b.reservation_id, b.provider_id, 'uncertain', b.amount_microcredits
    FROM {LEDGER} b WHERE b.reservation_id = NEW.reservation_id AND b.kind = 'reserve' ON CONFLICT DO NOTHING;
  RETURN NULL;
END $$;
CREATE TRIGGER spend_reservations_client AFTER UPDATE OF state ON spend_reservations FOR EACH ROW
  WHEN (NEW.state = 'UNCERTAIN' AND OLD.state IS DISTINCT FROM NEW.state AND NOT NEW.synthetic)
  EXECUTE FUNCTION client_spend_uncertain();
"""
CLIENT_ORDERS = """
  UNION ALL
  SELECT c.provider_id, NULL::bigint, '', c.ordered_at, c.open, c.amount FROM client_spend_orders() c"""
TABLES = (APPROVALS, RUNS, ENDS, LEDGER, CODES, RECORDS, REPLAYS)
INNER = ("client_spend_orders()", "client_spend_holds()",
         "client_spend_budget(text, text, text, bigint, bigint, text, boolean)", "client_spend_wall(text, bigint, boolean)",
         "client_spend_standing(text, text, text, bigint, bigint, bigint, text, boolean)", "client_spend_follow_ledger()",
         "client_spend_uncertain()")
FUNCS = ("client_spend_run_problems(text, jsonb, text)", "client_spend_open_run(uuid, text, text, text, jsonb, text)",
         "client_spend_problems(uuid, text, bigint, text)", "client_spend_book(uuid, uuid, text)", "client_spend_end_run(uuid)",
         "client_spend_used(text, text, text, bigint)", "studio_record_exists(text, text)")


def _rls(t: str) -> None:
    op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")


def upgrade() -> None:
    op.execute(DDL)
    op.execute(_orders(CLIENT_ORDERS))
    for t in TABLES:
        _rls(t)
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE TRIGGER {APPROVALS}_brand_of_tenant BEFORE INSERT ON {APPROVALS} FOR EACH ROW"
               " EXECUTE FUNCTION m41ld_brand_of_tenant()")
    op.execute(f"CREATE POLICY {APPROVALS}_brand ON {APPROVALS} USING ({SEES}) WITH CHECK ({WRITES})")
    for t in (RUNS, ENDS, LEDGER):  # written by the functions above only; a reconciliation may come without a brand
        op.execute(f"CREATE POLICY {t}_brand ON {t} USING ({SEES}) WITH CHECK ({TENANT})")
    op.execute(f"CREATE POLICY {RECORDS}_brand ON {RECORDS} USING ({SEES}) WITH CHECK ({TENANT})")
    for t in (CODES, REPLAYS):
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT}) WITH CHECK ({TENANT})")
    for t in (APPROVALS, RUNS, ENDS, LEDGER, RECORDS):  # sums over the brands of a client and over the installation, never rows
        op.execute(f'CREATE POLICY {t}_installation ON {t} FOR SELECT TO "{OWNER_ROLE}"'
                   " USING (current_setting('app.development_total', true) = 'on')")
    op.execute(f"GRANT SELECT ON {RUNS}, {ENDS}, {LEDGER} TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON {APPROVALS}, {CODES}, {RECORDS}, {REPLAYS} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE {APPROVALS}_seq_seq, {CODES}_seq_seq, {RECORDS}_seq_seq TO {APP_ROLE}")
    for f in (*INNER, *FUNCS):
        op.execute(f"REVOKE ALL ON FUNCTION {f} FROM PUBLIC")
    for f in FUNCS:
        op.execute(f"GRANT EXECUTE ON FUNCTION {f} TO {APP_ROLE}")


def downgrade() -> None:
    for t in TABLES:  # the owner must see every row for the guard query
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"""
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM {APPROVALS}) OR EXISTS (SELECT 1 FROM {RUNS}) OR EXISTS (SELECT 1 FROM {LEDGER}) THEN
    RAISE EXCEPTION 'downgrade refused: client spending records exist (nothing is deleted)';
  END IF;
END $$""")
    op.execute("DROP TRIGGER spend_ledger_client ON spend_ledger")
    op.execute("DROP TRIGGER spend_reservations_client ON spend_reservations")
    op.execute(_orders())
    for f in (*reversed(FUNCS), *reversed(INNER)):
        op.execute(f"DROP FUNCTION {f}")
    for t in (REPLAYS, RECORDS, CODES, LEDGER, ENDS, RUNS, APPROVALS):
        op.execute(f"DROP TABLE {t}")
