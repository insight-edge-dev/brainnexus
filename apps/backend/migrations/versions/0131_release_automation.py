"""Mission 47 (PROPOSED ADR-0082; sandbox, pre-T00): what may be installed, who allowed it, and what happened. Additive, append-only.

``release_candidates``        one release as its proof shows it: exact commit, package, images, kinds of change against the installed commit, checks.
``release_candidate_events``  offered; announced (before a first production or sensitive release); checked and go: a person's check and a person's order to
                              install exactly this one; a person's no.
``release_policies``          the standing authorization of a named release owner: GRANT, END, STOP (a person, or the program after a return), REOPEN.
``release_runs``              one installation on one server, with everything that allowed it. ``release_run_events`` what the server reported.

Nothing here is ever changed or deleted. An installation has one of two reasons: a person's order of the last 24 hours for exactly this release, or the
standing authorization. The rules that no program may pass are in the database: only a person orders, grants, ends and reopens; one installation at a time;
a commit is tried once and never again; no installation while a critical incident is open; a stop also ends every order given before it; without an order
nothing that takes data away for good, changes the release controls or has no rule; a first production or sensitive release that nobody ordered was announced
four hours before; a person's no is final.
Whether the amendment is accepted and what the reviewers said is asked by the application (``core/release_center``).

``release_policy_now``: the standing authorization of one server and every reason why it does not hold now.
Downgrade: refused while records exist (nothing is deleted).

Revision ID: 0131_release_automation
Revises: 0125_generation_activation
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0131_release_automation"
down_revision = "0125_generation_activation"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
OWNER_ROLE = load_settings().db.owner_role
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
SAFE = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
SHA, COMMIT = "~ '^[0-9a-f]{64}$'", "~ '^[0-9a-f]{40}$'"
SENSITIVE = "ARRAY['security', 'database', 'providers', 'publishing', 'money', 'ai', 'personal_data']"
PERSON = "ARRAY['irreversible', 'release_controls', 'unsorted']"
PROGRAM = "^(agent|service|system|ai|bot|workload|job)[:/@.-]"
DONE = "('finished', 'stopped', 'went_back', 'settled')"
TABLES = ("release_candidates", "release_candidate_events", "release_policies", "release_runs", "release_run_events")

WHO = f"""
  actor_id text NOT NULL CHECK (length(btrim(actor_id)) BETWEEN 1 AND 128),
  user_id text NULL CHECK (length(user_id) BETWEEN 1 AND 200),
  human_name text NULL CHECK (length(btrim(human_name)) BETWEEN 3 AND 120),
  at timestamptz NOT NULL DEFAULT clock_timestamp()"""
HUMAN = f"(human_name IS NOT NULL AND actor_id !~* '{PROGRAM}')"

DDL = f"""
CREATE TABLE release_candidates (
  candidate_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  environment text NOT NULL CHECK (environment IN ('staging', 'production')),
  commit_sha text NOT NULL CHECK (commit_sha {COMMIT}),
  base_commit text NOT NULL CHECK (base_commit {COMMIT}),
  package_sha256 text NOT NULL CHECK (package_sha256 {SHA}),
  manifest_sha256 text NOT NULL CHECK (manifest_sha256 {SHA}),
  images jsonb NOT NULL CHECK (jsonb_typeof(images) = 'object'),
  kinds text[] NOT NULL CHECK (cardinality(kinds) BETWEEN 1 AND 20),
  reasons jsonb NOT NULL CHECK (jsonb_typeof(reasons) = 'object'),
  makers text[] NOT NULL DEFAULT '{{}}',
  package text NOT NULL CHECK (length(package) BETWEEN 2 AND 2000000),   -- word for word: its digest is what was signed
  bundle jsonb NOT NULL CHECK (jsonb_typeof(bundle) = 'object'),
  proof jsonb NOT NULL CHECK (jsonb_typeof(proof) = 'object'),
  valid_until timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),              -- commit = base: the installed release, kept for its proof only
  CHECK (encode(sha256(convert_to(package, 'UTF8')), 'hex') = package_sha256),
  UNIQUE (tenant_id, candidate_id),
  UNIQUE (tenant_id, environment, commit_sha, base_commit, package_sha256)
);
CREATE INDEX release_candidates_last ON release_candidates (tenant_id, environment, created_at DESC);

CREATE TABLE release_candidate_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  candidate_id uuid NOT NULL,
  event text NOT NULL CHECK (event IN ('offered', 'announced', 'checked', 'go', 'refused')),
  words text NOT NULL CHECK (length(btrim(words)) BETWEEN 5 AND 1000),{WHO},
  CONSTRAINT release_candidate_events_person CHECK (event NOT IN ('checked', 'go', 'refused') OR {HUMAN}),
  FOREIGN KEY (tenant_id, candidate_id) REFERENCES release_candidates (tenant_id, candidate_id)
);
CREATE INDEX release_candidate_events_of ON release_candidate_events (tenant_id, candidate_id, seq);
CREATE UNIQUE INDEX release_candidate_events_announced ON release_candidate_events (tenant_id, candidate_id) WHERE event = 'announced';

CREATE TABLE release_policies (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  environment text NOT NULL CHECK (environment IN ('staging', 'production')),
  kind text NOT NULL CHECK (kind IN ('GRANT', 'END', 'STOP', 'REOPEN')),
  cause text NOT NULL DEFAULT 'person' CHECK (cause IN ('person', 'return')),
  kinds text[] NULL,
  first_production boolean NULL,
  timezone text NULL CHECK (length(timezone) BETWEEN 1 AND 64),
  weekdays integer[] NULL,
  from_minute integer NULL CHECK (from_minute BETWEEN 0 AND 1439),
  to_minute integer NULL CHECK (to_minute BETWEEN 0 AND 1439),
  per_week integer NULL CHECK (per_week BETWEEN 1 AND 50),
  trial_minutes integer NULL CHECK (trial_minutes BETWEEN 5 AND 240),
  expires_at timestamptz NULL,                                            -- NULL: until somebody ends it
  words text NOT NULL CHECK (length(btrim(words)) BETWEEN 5 AND 2000),{WHO},
  CONSTRAINT release_policies_person CHECK ({HUMAN} OR (kind = 'STOP' AND cause = 'return')),
  CONSTRAINT release_policies_cause CHECK (cause = 'person' OR kind = 'STOP'),
  CONSTRAINT release_policies_grant CHECK (kind <> 'GRANT' OR coalesce(cardinality(kinds) > 0 AND kinds <@ (ARRAY['routine'] || {SENSITIVE})
    AND first_production IS NOT NULL AND timezone IS NOT NULL AND cardinality(weekdays) BETWEEN 1 AND 7 AND weekdays <@ ARRAY[1,2,3,4,5,6,7]
    AND from_minute IS NOT NULL AND to_minute IS NOT NULL AND per_week IS NOT NULL AND trial_minutes IS NOT NULL
    AND (expires_at IS NULL OR expires_at > at), false))
);
CREATE INDEX release_policies_last ON release_policies (tenant_id, environment, kind, seq DESC);

CREATE TABLE release_runs (
  run_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL,
  environment text NOT NULL CHECK (environment IN ('staging', 'production')),
  candidate_id uuid NOT NULL,
  commit_sha text NOT NULL CHECK (commit_sha {COMMIT}),
  from_commit text NOT NULL CHECK (from_commit {COMMIT}),
  policy_seq bigint NULL REFERENCES release_policies(seq),                -- the standing authorization, or
  go_seq bigint NULL REFERENCES release_candidate_events(seq),            -- a person's order for exactly this release
  first_production boolean NOT NULL,
  basis jsonb NOT NULL CHECK (jsonb_typeof(basis) = 'object'),            -- every condition as it was judged at this moment
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (tenant_id, candidate_id) REFERENCES release_candidates (tenant_id, candidate_id),
  UNIQUE (tenant_id, run_id),
  CHECK (num_nonnulls(policy_seq, go_seq) = 1),
  CHECK (commit_sha <> from_commit),
  CONSTRAINT release_runs_once UNIQUE (tenant_id, environment, commit_sha)  -- never a second try, not even under another candidate
);

CREATE TABLE release_run_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  run_id uuid NOT NULL,
  number integer NOT NULL CHECK (number BETWEEN 1 AND 1000),              -- as the server counted it: told twice, kept once
  event text NOT NULL CHECK (event IN ('images', 'stopping', 'backup', 'switching', 'installed', 'healthy', 'trial', 'finished', 'stopped', 'going_back',
                                       'went_back', 'needs_person', 'settled')),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(detail) = 'object'),
  at timestamptz NOT NULL,                                                -- the clock of the server's program
  told_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  FOREIGN KEY (tenant_id, run_id) REFERENCES release_runs (tenant_id, run_id),
  CONSTRAINT release_run_events_once UNIQUE (tenant_id, run_id, number)
);

CREATE FUNCTION release_run_open(p_tenant text, p_env text) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM release_runs r WHERE r.tenant_id = p_tenant AND r.environment = p_env
    AND NOT EXISTS (SELECT 1 FROM release_run_events e WHERE e.tenant_id = r.tenant_id AND e.run_id = r.run_id AND e.event IN {DONE}))
$$;

-- critical incidents of the whole installation, also of clients: when the newest was opened, and whether one is open
CREATE FUNCTION release_incidents(OUT is_open boolean, OUT last_at timestamptz) LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  PERFORM set_config('app.release_look', 'on', true);
  SELECT coalesce(bool_or(i.state <> 'closed'), false), max(i.opened_at) INTO is_open, last_at FROM guardian_incidents i WHERE i.severity = 'critical';
  PERFORM set_config('app.release_look', '', true);
END $$;

CREATE FUNCTION release_policy_now(p_env text, OUT policy bigint, OUT why text[]) LANGUAGE plpgsql AS $$
DECLARE op text := current_setting('app.tenant_id', true); g release_policies%ROWTYPE; stopped bigint; again release_policies%ROWTYPE; i record;
  here timestamp; minute integer; day integer; inside boolean;
BEGIN
  why := '{{}}';
  SELECT max(seq) INTO stopped FROM release_policies WHERE tenant_id = op AND environment = p_env AND kind = 'STOP';
  SELECT * INTO again FROM release_policies WHERE tenant_id = op AND environment = p_env AND kind = 'REOPEN' ORDER BY seq DESC LIMIT 1;
  IF stopped > coalesce(again.seq, 0) THEN why := why || 'STOPPED'::text; END IF;   -- a new authorization does not lift a stop
  IF release_run_open(op, p_env) THEN why := why || 'RUN_OPEN'::text; END IF;
  SELECT * INTO i FROM release_incidents();
  IF i.is_open THEN why := why || 'INCIDENT_OPEN'::text; END IF;
  SELECT * INTO g FROM release_policies WHERE tenant_id = op AND environment = p_env AND kind = 'GRANT' ORDER BY seq DESC LIMIT 1;
  IF NOT FOUND THEN why := why || 'NO_POLICY'::text; RETURN; END IF;
  policy := g.seq;
  IF NOT i.is_open AND i.last_at > greatest(g.at, again.at) THEN why := why || 'INCIDENT_SINCE'::text; END IF;
  IF EXISTS (SELECT 1 FROM release_policies e WHERE e.tenant_id = op AND e.environment = p_env AND e.kind = 'END' AND e.seq > g.seq) THEN
    why := why || 'POLICY_ENDED'::text; END IF;
  IF g.expires_at <= clock_timestamp() THEN why := why || 'POLICY_OVER'::text; END IF;
  IF (SELECT count(*) FROM release_runs r WHERE r.tenant_id = op AND r.environment = p_env AND r.at > clock_timestamp() - interval '7 days') >= g.per_week THEN
    why := why || 'WEEK_FULL'::text; END IF;
  here := clock_timestamp() AT TIME ZONE g.timezone;
  minute := extract(hour FROM here)::integer * 60 + extract(minute FROM here)::integer;
  day := extract(isodow FROM here)::integer;
  IF g.from_minute > g.to_minute AND minute < g.to_minute THEN day := CASE day WHEN 1 THEN 7 ELSE day - 1 END; END IF;  -- the night belongs to the day it began
  inside := CASE WHEN g.from_minute = g.to_minute THEN true WHEN g.from_minute < g.to_minute
    THEN minute >= g.from_minute AND minute < g.to_minute ELSE minute >= g.from_minute OR minute < g.to_minute END;
  IF NOT inside OR NOT day = ANY (g.weekdays) THEN
    why := why || 'OUTSIDE_HOURS'::text; END IF;
END $$;

CREATE FUNCTION release_policies_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE i record;
BEGIN
  PERFORM pg_advisory_xact_lock(4731, 1);
  IF NEW.kind = 'GRANT' AND NOT EXISTS (SELECT 1 FROM pg_timezone_names WHERE name = NEW.timezone) THEN
    RAISE EXCEPTION 'RELEASE_TIMEZONE: this time zone is not known' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.kind = 'REOPEN' THEN
    SELECT * INTO i FROM release_incidents();
    IF i.is_open THEN RAISE EXCEPTION 'RELEASE_INCIDENT_OPEN: first the critical incident is closed' USING ERRCODE = 'check_violation'; END IF;
    IF release_run_open(NEW.tenant_id, NEW.environment) THEN   -- one that needs a person is settled in the same transaction, before this
      RAISE EXCEPTION 'RELEASE_RUN_OPEN: an installation has not ended' USING ERRCODE = 'check_violation'; END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER release_policies_guard BEFORE INSERT ON release_policies FOR EACH ROW EXECUTE FUNCTION release_policies_guard();

CREATE FUNCTION release_candidate_events_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(4731, 1);
  IF NEW.event IN ('checked', 'go') AND EXISTS (SELECT 1 FROM release_candidate_events e JOIN release_candidates c USING (tenant_id, candidate_id)
      WHERE e.tenant_id = NEW.tenant_id AND e.event = 'refused' AND (c.environment, c.commit_sha) = (SELECT environment, commit_sha FROM release_candidates
        WHERE tenant_id = NEW.tenant_id AND candidate_id = NEW.candidate_id)) THEN
    RAISE EXCEPTION 'RELEASE_REFUSED: a person refused this release' USING ERRCODE = 'check_violation'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER release_candidate_events_guard BEFORE INSERT ON release_candidate_events FOR EACH ROW EXECUTE FUNCTION release_candidate_events_guard();

CREATE FUNCTION release_runs_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE c release_candidates%ROWTYPE; g release_policies%ROWTYPE; now_ record; i record; first boolean;
BEGIN
  PERFORM pg_advisory_xact_lock(4731, 1);   -- one decision at a time, and none beside a stop
  SELECT * INTO c FROM release_candidates WHERE tenant_id = NEW.tenant_id AND candidate_id = NEW.candidate_id;
  IF NOT FOUND OR (c.environment, c.commit_sha, c.base_commit) IS DISTINCT FROM (NEW.environment, NEW.commit_sha, NEW.from_commit) OR c.valid_until <= clock_timestamp() THEN
    RAISE EXCEPTION 'RELEASE_NOT_THIS: another release than the candidate, or it is too old' USING ERRCODE = 'check_violation'; END IF;
  IF release_run_open(NEW.tenant_id, NEW.environment) THEN
    RAISE EXCEPTION 'RELEASE_RUN_OPEN: an installation has not ended' USING ERRCODE = 'check_violation'; END IF;
  SELECT * INTO i FROM release_incidents();
  IF i.is_open THEN RAISE EXCEPTION 'RELEASE_INCIDENT_OPEN: first the critical incident is closed' USING ERRCODE = 'check_violation'; END IF;
  IF EXISTS (SELECT 1 FROM release_candidate_events e JOIN release_candidates o USING (tenant_id, candidate_id) WHERE e.tenant_id = NEW.tenant_id
      AND e.event = 'refused' AND o.environment = NEW.environment AND o.commit_sha = NEW.commit_sha) THEN
    RAISE EXCEPTION 'RELEASE_REFUSED: a person refused this release' USING ERRCODE = 'check_violation'; END IF;
  first := NEW.environment = 'production' AND NOT EXISTS (SELECT 1 FROM release_runs r JOIN release_run_events e USING (tenant_id, run_id)
    WHERE r.tenant_id = NEW.tenant_id AND r.environment = 'production' AND e.event = 'finished');
  IF NEW.first_production IS DISTINCT FROM first THEN
    RAISE EXCEPTION 'RELEASE_FIRST: this is the first production release' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.go_seq IS NOT NULL THEN
    IF NOT EXISTS (SELECT 1 FROM release_candidate_events e WHERE e.seq = NEW.go_seq AND e.tenant_id = NEW.tenant_id AND e.candidate_id = NEW.candidate_id
        AND e.event = 'go' AND e.at > clock_timestamp() - interval '24 hours' AND NOT EXISTS (SELECT 1 FROM release_policies s
          WHERE s.tenant_id = NEW.tenant_id AND s.environment = NEW.environment AND s.kind = 'STOP' AND s.at >= e.at)) THEN
      RAISE EXCEPTION 'RELEASE_NO_ORDER: nobody ordered this release, or the order is over' USING ERRCODE = 'check_violation'; END IF;
    RETURN NEW;
  END IF;
  SELECT * INTO now_ FROM release_policy_now(NEW.environment);
  IF cardinality(now_.why) > 0 OR now_.policy IS DISTINCT FROM NEW.policy_seq THEN
    RAISE EXCEPTION 'RELEASE_NOT_ALLOWED: %', array_to_string(now_.why, ' ') USING ERRCODE = 'check_violation'; END IF;
  SELECT * INTO g FROM release_policies WHERE seq = NEW.policy_seq;
  IF c.kinds && {PERSON} OR NOT c.kinds <@ g.kinds OR (first AND NOT g.first_production) THEN
    RAISE EXCEPTION 'RELEASE_NEEDS_PERSON: a person decides about this release' USING ERRCODE = 'check_violation'; END IF;
  IF (first OR c.kinds && {SENSITIVE}) AND NOT EXISTS (SELECT 1 FROM release_candidate_events e WHERE e.tenant_id = NEW.tenant_id
      AND e.candidate_id = NEW.candidate_id AND e.event = 'announced' AND e.at <= clock_timestamp() - interval '4 hours') THEN
    RAISE EXCEPTION 'RELEASE_NOT_ANNOUNCED: the owner was not told four hours before' USING ERRCODE = 'check_violation'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER release_runs_guard BEFORE INSERT ON release_runs FOR EACH ROW EXECUTE FUNCTION release_runs_guard();
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_read ON {t} FOR SELECT USING ({TENANT})")
        op.execute(f"CREATE POLICY {t}_write ON {t} FOR INSERT WITH CHECK ({TENANT})")
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    for t in ("release_candidate_events", "release_policies", "release_run_events"):
        op.execute(f"GRANT USAGE ON SEQUENCE {t}_seq_seq TO {APP_ROLE}")
    op.execute(f'CREATE POLICY guardian_incidents_release ON guardian_incidents FOR SELECT TO "{OWNER_ROLE}"'
               " USING (current_setting('app.release_look', true) = 'on')")
    op.execute("REVOKE ALL ON FUNCTION release_incidents() FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION release_incidents() TO {APP_ROLE}")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES " + ", ".join(
        f"('{t}', 'KEEP', 'which release was installed on this server and who allowed it')" for t in TABLES) + " ON CONFLICT (table_name) DO NOTHING")


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute(f"""
DO $$ BEGIN
  IF {" OR ".join(f"EXISTS (SELECT 1 FROM {t})" for t in TABLES)} THEN
    RAISE EXCEPTION 'RELEASE_AUTOMATION_PRESENT: 0131 cannot be downgraded while records exist (nothing is deleted)'; END IF;
END $$""")
    _rules("DELETE FROM privacy_rules WHERE table_name IN (" + ", ".join(f"'{t}'" for t in TABLES) + ")")
    op.execute("DROP POLICY guardian_incidents_release ON guardian_incidents")
    for t in ("release_policies", "release_candidate_events", "release_runs"):
        op.execute(f"DROP TRIGGER {t}_guard ON {t}")
        op.execute(f"DROP FUNCTION {t}_guard()")
    op.execute("DROP FUNCTION release_policy_now(text)")
    op.execute("DROP FUNCTION release_incidents()")
    op.execute("DROP FUNCTION release_run_open(text, text)")
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE {t}")
