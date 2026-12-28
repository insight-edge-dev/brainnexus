"""Mission 45 (PROPOSED ADR-0078, revises the server part of ADR-0076; sandbox, pre-T00): two people open real AI content on a server. Additive.

``generation_activations``: append-only, in the operator's scope. ``OWNER_APPROVE`` a Super Admin names the server, the ceilings, the price
list, the version of the safeguards and an end date; ``REVIEW_CONFIRM`` another person confirms exactly this approval; ``END`` closes
everything recorded before it, at once. It is in force only while both are there and nothing of it changed. The rules are here, so no
application code can pass them: different people, only the newest approval can be confirmed, at most 92 days, and fixed upper bounds.

``generation_activation_now``: what the newest confirmed approval says about this server (``app.generation_server``: environment, version of the
safeguards, digest of the price list, the platform's own organization), or why it is not in force. On production one release with both checks (T19, T47) passed is needed too.

``client_spend_wall``: a development installation keeps the owner's written USD 10 and USD 40. On a server the ceilings of the approval in force
take their place, counted as before: everything this installation ever ordered. Without one, nothing. One budget or standing approval of a
client is held to the same ceilings (``client_spend_approvals_ceiling``; the check of the table keeps the fixed upper bound).

Downgrade: refused while a record or a budget above the old limits exists (nothing is deleted).

Revision ID: 0125_generation_activation
Revises: 0124_work_exceptions
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0125_generation_activation"
down_revision = "0124_work_exceptions"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
OWNER_ROLE = load_settings().db.owner_role
T = "generation_activations"
MAX_PROVIDER, MAX_TOTAL = 500_000_000, 1_500_000_000  # no approval on any server goes above this
DEV_PROVIDER, DEV_TOTAL = 10_000_000, 40_000_000      # 0061, unchanged
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
SAFE = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
ON, OFF = (f"PERFORM set_config('app.development_total', '{x}', true);" for x in ("on", ""))
# a program that does not say which server it is gets the limits of a development computer, but never in the database of a server
SERVER = "(coalesce(current_setting('app.generation_server', true), '') <> '' OR current_database() ~ '_(staging|production)$')"
NAME = "lower(regexp_replace(btrim({0}), '\\s+', ' ', 'g'))"
LIMITS = "client_spend_approvals_limits"

DDL = f"""
CREATE TABLE {T} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  kind text NOT NULL CHECK (kind IN ('OWNER_APPROVE', 'REVIEW_CONFIRM', 'END')),
  approval_seq bigint NULL REFERENCES {T}(seq),
  environment text NULL CHECK (environment IN ('staging', 'production')),
  openai_microcredits bigint NULL,
  elevenlabs_microcredits bigint NULL,
  heygen_microcredits bigint NULL,
  total_microcredits bigint NULL,
  config_sha256 text NULL CHECK (config_sha256 ~ '^[0-9a-f]{{64}}$'),
  safeguards integer NULL CHECK (safeguards > 0),
  expires_at timestamptz NULL,
  checks jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(checks) = 'array'),
  statement text NOT NULL CHECK (length(btrim(statement)) BETWEEN 5 AND 2000),
  actor_id text NOT NULL CHECK (length(btrim(actor_id)) BETWEEN 1 AND 128),
  user_id text NULL CHECK (length(user_id) BETWEEN 1 AND 128),
  human_name text NOT NULL CHECK (length(btrim(human_name)) BETWEEN 1 AND 120),
  human_role text NOT NULL CHECK (human_role IN ('platform_admin', 'financial_reviewer', 'release_reviewer')),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT {T}_who CHECK (kind = 'END' OR (kind = 'OWNER_APPROVE') = (human_role = 'platform_admin')),
  CONSTRAINT {T}_refers CHECK ((kind = 'REVIEW_CONFIRM') = (approval_seq IS NOT NULL)),
  CONSTRAINT {T}_checked CHECK (kind <> 'REVIEW_CONFIRM' OR jsonb_array_length(checks) > 0),
  CONSTRAINT {T}_values CHECK (kind = 'END' OR coalesce(environment IS NOT NULL AND config_sha256 IS NOT NULL AND safeguards IS NOT NULL
    AND expires_at > created_at AND expires_at <= created_at + interval '92 days'
    AND openai_microcredits BETWEEN 0 AND {MAX_PROVIDER} AND elevenlabs_microcredits BETWEEN 0 AND {MAX_PROVIDER}
    AND heygen_microcredits BETWEEN 0 AND {MAX_PROVIDER} AND total_microcredits BETWEEN 1 AND {MAX_TOTAL}
    AND greatest(openai_microcredits, elevenlabs_microcredits, heygen_microcredits) BETWEEN 1 AND total_microcredits, false))
);
CREATE INDEX {T}_latest ON {T} (tenant_id, environment, kind, seq DESC);
CREATE UNIQUE INDEX {T}_confirmed_once ON {T} (approval_seq) WHERE kind = 'REVIEW_CONFIRM';

-- a confirmation takes over exactly what was approved, comes from another person, and only for the newest approval nobody ended
CREATE FUNCTION {T}_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE a {T}%ROWTYPE;
BEGIN
  PERFORM development_lock();  -- no order is entered while this changes, and nobody confirms what is being ended
  IF NEW.kind <> 'REVIEW_CONFIRM' THEN RETURN NEW; END IF;
  SELECT * INTO a FROM {T} x WHERE x.seq = NEW.approval_seq AND x.tenant_id = NEW.tenant_id AND x.kind = 'OWNER_APPROVE';
  IF NOT FOUND OR EXISTS (SELECT 1 FROM {T} x WHERE x.tenant_id = NEW.tenant_id AND x.seq > a.seq
      AND (x.kind = 'END' OR (x.kind = 'OWNER_APPROVE' AND x.environment = a.environment))) THEN
    RAISE EXCEPTION 'ACTIVATION_NOT_OPEN: only the newest approval that nobody ended can be confirmed' USING ERRCODE = 'check_violation';
  END IF;
  IF lower(a.actor_id) = lower(NEW.actor_id) OR (a.user_id IS NOT NULL AND a.user_id = NEW.user_id)
      OR {NAME.format('a.human_name')} = {NAME.format('NEW.human_name')} THEN
    RAISE EXCEPTION 'ACTIVATION_SAME_PERSON: the reviewer is another person than the one who approved' USING ERRCODE = 'check_violation';
  END IF;
  IF (a.environment, a.openai_microcredits, a.elevenlabs_microcredits, a.heygen_microcredits, a.total_microcredits, a.config_sha256, a.safeguards,
      a.expires_at) IS DISTINCT FROM (NEW.environment, NEW.openai_microcredits, NEW.elevenlabs_microcredits, NEW.heygen_microcredits,
      NEW.total_microcredits, NEW.config_sha256, NEW.safeguards, NEW.expires_at) THEN
    RAISE EXCEPTION 'ACTIVATION_OTHER_VALUES: the confirmation is not for what was approved' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER {T}_guard BEFORE INSERT ON {T} FOR EACH ROW EXECUTE FUNCTION {T}_guard();
CREATE TRIGGER {T}_append_only BEFORE UPDATE OR DELETE ON {T} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {T}_no_truncate BEFORE TRUNCATE ON {T} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

-- asked by the functions below only, inside their read of the whole installation
CREATE FUNCTION generation_activation_now(OUT why text[], OUT approval bigint, OUT openai bigint, OUT elevenlabs bigint, OUT heygen bigint,
    OUT total bigint) LANGUAGE plpgsql STABLE AS $$
DECLARE s text := coalesce(current_setting('app.generation_server', true), ''); env text := split_part(s, '|', 1);
  op text := split_part(s, '|', 4); a {T}%ROWTYPE;
BEGIN
  why := '{{}}';
  SELECT * INTO a FROM {T} x WHERE x.tenant_id = op AND x.kind = 'OWNER_APPROVE' AND x.environment = env
     AND EXISTS (SELECT 1 FROM {T} c WHERE c.kind = 'REVIEW_CONFIRM' AND c.approval_seq = x.seq) ORDER BY x.seq DESC LIMIT 1;
  IF NOT FOUND OR EXISTS (SELECT 1 FROM {T} e WHERE e.kind = 'END' AND e.tenant_id = a.tenant_id AND e.seq > a.seq) THEN
    -- nothing in force; a newer approval may be waiting for the second person
    IF EXISTS (SELECT 1 FROM {T} x WHERE x.tenant_id = op AND x.kind = 'OWNER_APPROVE' AND x.environment = env AND x.expires_at > clock_timestamp()
               AND NOT EXISTS (SELECT 1 FROM {T} e WHERE e.kind = 'END' AND e.tenant_id = x.tenant_id AND e.seq > x.seq)) THEN
      why := ARRAY['ACTIVATION_NOT_CONFIRMED'];
    ELSE why := ARRAY[CASE WHEN a.seq IS NULL THEN 'ACTIVATION_MISSING' ELSE 'ACTIVATION_ENDED' END]; END IF;
    RETURN;
  END IF;
  approval := a.seq; openai := a.openai_microcredits; elevenlabs := a.elevenlabs_microcredits; heygen := a.heygen_microcredits;
  total := a.total_microcredits;
  IF a.expires_at <= clock_timestamp() THEN why := why || 'ACTIVATION_EXPIRED'::text; END IF;
  IF a.safeguards::text IS DISTINCT FROM split_part(s, '|', 2) THEN why := why || 'ACTIVATION_SAFEGUARDS_CHANGED'::text; END IF;
  IF a.config_sha256 IS DISTINCT FROM split_part(s, '|', 3) THEN why := why || 'ACTIVATION_PRICES_CHANGED'::text; END IF;
  IF env = 'production' AND NOT EXISTS (
      SELECT 1 FROM release_decisions q JOIN release_decisions h ON h.tenant_id = q.tenant_id AND h.release_id = q.release_id
         AND h.manifest_sha256 = q.manifest_sha256 AND h.gate = 'T47' AND h.decision = 'GO'
       WHERE q.gate = 'T19' AND q.decision = 'GO' AND q.tenant_id = a.tenant_id
         AND NOT EXISTS (SELECT 1 FROM release_decisions n WHERE n.tenant_id = q.tenant_id AND n.release_id = q.release_id
           AND n.manifest_sha256 = q.manifest_sha256 AND n.decision <> 'GO' AND n.seq > CASE n.gate WHEN 'T19' THEN q.seq ELSE h.seq END)) THEN
    why := why || 'ACTIVATION_RELEASE_NOT_PASSED'::text; END IF;
END $$;

-- why this server makes no real content now (empty = it may), and the ceilings of the approval in force
CREATE FUNCTION generation_activation_problems(OUT why text[], OUT approval bigint, OUT openai bigint, OUT elevenlabs bigint,
    OUT heygen bigint, OUT total bigint) LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  {ON}
  SELECT * INTO why, approval, openai, elevenlabs, heygen, total FROM generation_activation_now();
  {OFF}
END $$;

-- what this installation ever ordered, for the page of the two people: sums, no client
CREATE FUNCTION generation_activation_used(OUT openai bigint, OUT elevenlabs bigint, OUT heygen bigint, OUT total bigint)
  LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  {ON}
  SELECT coalesce(sum(o.amount) FILTER (WHERE o.provider_id = 'openai'), 0), coalesce(sum(o.amount) FILTER (WHERE o.provider_id = 'elevenlabs'), 0),
         coalesce(sum(o.amount) FILTER (WHERE o.provider_id = 'heygen'), 0), coalesce(sum(o.amount), 0)
    INTO openai, elevenlabs, heygen, total FROM development_orders() o;
  {OFF}
END $$;

CREATE FUNCTION client_spend_approvals_ceiling() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE g record; cap bigint := CASE WHEN NEW.automation_id IS NULL THEN {DEV_PROVIDER} ELSE {DEV_TOTAL} END;
BEGIN
  IF NEW.kind = 'END' THEN RETURN NEW; END IF;
  IF {SERVER} THEN
    {ON}
    SELECT * INTO g FROM generation_activation_now();
    {OFF}
    cap := CASE WHEN cardinality(g.why) > 0 THEN 0 WHEN NEW.automation_id IS NOT NULL THEN g.total WHEN NEW.provider_id = 'openai' THEN g.openai
                WHEN NEW.provider_id = 'elevenlabs' THEN g.elevenlabs ELSE g.heygen END;
  END IF;
  IF NEW.max_microcredits > cap THEN
    RAISE EXCEPTION 'new row for relation "client_spend_approvals" violates check constraint "client_spend_approvals_ceiling"'
      USING ERRCODE = 'check_violation', CONSTRAINT = 'client_spend_approvals_ceiling'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER client_spend_approvals_ceiling BEFORE INSERT ON client_spend_approvals FOR EACH ROW
  EXECUTE FUNCTION client_spend_approvals_ceiling();
"""

SIGNATURE = """CREATE OR REPLACE FUNCTION client_spend_wall(p_provider text, p_amount bigint, p_holds boolean) RETURNS text[]
  LANGUAGE plpgsql STABLE AS $$"""
COUNTED = """
  SELECT coalesce(sum(o.amount), 0) INTO used FROM development_orders() o WHERE p_provider IS NULL OR o.provider_id = p_provider;
  IF p_holds THEN
    SELECT coalesce(sum(h.amount), 0) INTO held FROM client_spend_holds() h WHERE p_provider IS NULL OR h.provider_id = p_provider;
  END IF;
  IF used + held + p_amount > {cap} THEN
    RETURN ARRAY[CASE WHEN p_provider IS NULL THEN 'OWNER_TOTAL_LIMIT' ELSE 'OWNER_PROVIDER_LIMIT' END];
  END IF;
  RETURN '{{}}';
END $$"""
WALL_0062 = f"""{SIGNATURE}
DECLARE used bigint; held bigint := 0;
BEGIN{COUNTED.format(cap=f"(CASE WHEN p_provider IS NULL THEN {DEV_TOTAL} ELSE {DEV_PROVIDER} END)")}"""
WALL = f"""{SIGNATURE}
DECLARE used bigint; held bigint := 0; g record; cap bigint := CASE WHEN p_provider IS NULL THEN {DEV_TOTAL} ELSE {DEV_PROVIDER} END;
BEGIN
  IF {SERVER} THEN
    SELECT * INTO g FROM generation_activation_now();
    IF cardinality(g.why) > 0 THEN  -- every question about money asks for the total as well: said once
      RETURN CASE WHEN p_provider IS NULL THEN g.why ELSE '{{}}'::text[] END; END IF;
    cap := CASE p_provider WHEN 'openai' THEN g.openai WHEN 'elevenlabs' THEN g.elevenlabs WHEN 'heygen' THEN g.heygen ELSE g.total END;
  END IF;{COUNTED.format(cap="cap")}"""
INNER = (f"{T}_guard()", "generation_activation_now()", "client_spend_approvals_ceiling()")
FUNCS = ("generation_activation_problems()", "generation_activation_used()")


def _limits(old: tuple[int, int], new: tuple[int, int], valid: str = "") -> None:
    """The fixed amounts in the check of one table; everything else in it stays as it is."""
    op.execute(f"""
DO $do$
DECLARE d text;
BEGIN
  SELECT pg_get_constraintdef(oid) INTO d FROM pg_constraint WHERE conrelid = 'client_spend_approvals'::regclass AND conname = '{LIMITS}';
  IF d IS NULL OR position('{old[0]}' in d) = 0 OR position('{old[1]}' in d) = 0 THEN RAISE EXCEPTION '{LIMITS}: the limits were not found'; END IF;
  EXECUTE 'ALTER TABLE client_spend_approvals DROP CONSTRAINT {LIMITS}';
  EXECUTE 'ALTER TABLE client_spend_approvals ADD CONSTRAINT {LIMITS} ' || replace(replace(d, '{old[1]}', '{new[1]}'), '{old[0]}', '{new[0]}') || '{valid}';
END $do$""")


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    op.execute(WALL)
    _limits((DEV_PROVIDER, DEV_TOTAL), (MAX_PROVIDER, MAX_TOTAL))
    op.execute(f"ALTER TABLE {T} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {T} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {T}_read ON {T} FOR SELECT USING ({TENANT})")
    op.execute(f"CREATE POLICY {T}_write ON {T} FOR INSERT WITH CHECK ({TENANT})")
    for t in (T, "release_decisions"):  # read by the functions above, never shown to a client
        op.execute(f'CREATE POLICY {t}_installation ON {t} FOR SELECT TO "{OWNER_ROLE}"'
                   " USING (current_setting('app.development_total', true) = 'on')")
    op.execute(f"GRANT SELECT, INSERT ON {T} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE {T}_seq_seq TO {APP_ROLE}")
    for f in (*INNER, *FUNCS):
        op.execute(f"REVOKE ALL ON FUNCTION {f} FROM PUBLIC")
    for f in FUNCS:
        op.execute(f"GRANT EXECUTE ON FUNCTION {f} TO {APP_ROLE}")
    _rules(f"INSERT INTO privacy_rules (table_name, rule, what) VALUES ('{T}', 'KEEP', 'who opened real AI content on this server')"
           " ON CONFLICT (table_name) DO NOTHING")


def downgrade() -> None:
    for t in (T, "client_spend_approvals"):  # the owner must see every row for the guard
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"""
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM {T}) THEN
    RAISE EXCEPTION 'GENERATION_ACTIVATIONS_PRESENT: 0125 cannot be downgraded while records of the two people exist (nothing is deleted)'; END IF;
  IF EXISTS (SELECT 1 FROM client_spend_approvals WHERE max_microcredits > CASE WHEN automation_id IS NULL THEN {DEV_PROVIDER} ELSE {DEV_TOTAL} END)
    THEN RAISE EXCEPTION 'BUDGETS_ABOVE_THE_OLD_LIMITS: 0125 cannot be downgraded (nothing is deleted)'; END IF;
END $$""")
    op.execute("ALTER TABLE client_spend_approvals FORCE ROW LEVEL SECURITY")
    _rules(f"DELETE FROM privacy_rules WHERE table_name = '{T}'")
    op.execute("DROP TRIGGER client_spend_approvals_ceiling ON client_spend_approvals")
    op.execute(WALL_0062)
    _limits((MAX_PROVIDER, MAX_TOTAL), (DEV_PROVIDER, DEV_TOTAL))
    op.execute("DROP POLICY release_decisions_installation ON release_decisions")
    op.execute("DROP FUNCTION client_spend_approvals_ceiling()")
    for f in FUNCS:
        op.execute(f"DROP FUNCTION {f}")
    op.execute("DROP FUNCTION generation_activation_now()")
    op.execute(f"DROP TABLE {T}")
    op.execute(f"DROP FUNCTION {T}_guard()")
