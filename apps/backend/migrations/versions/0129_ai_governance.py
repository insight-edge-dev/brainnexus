"""Mission 47 (lane governance, PROPOSED ADR-0080; sandbox, pre-T00): is a part of an amendment of the specification in force, and what do independent
AI agents say about one exact piece? Additive, append-only.

``amendment_acceptances``  append-only: the founder's decision about exactly one document (its digest, yes or no for each part), the recorded
                           reviews of L00 and L06 of exactly this decision, one confirmed list of evidence for each part, and a withdrawal.

``amendment_accepted(part)`` is the one answer for the whole installation: the acceptance, or NULL = the specification as it is. It asks each time:
the newest decision says yes to the part, both named people accepted it, a person confirmed a complete list of its evidence, nothing was withdrawn. A
newer decision ends the one before it at once and needs its own reviews and evidence. No setting, environment variable or claim changes the answer.

``ai_review_settings``        a named person says for a brand: off (as before), review, or routine. Without a row it is off.
``ai_review_cases``           one exact piece (hash) with everybody and everything that made it.
``ai_verdicts``               what the reviewer, the second check and the compliance check said about exactly that hash.
``ai_routine_releases``       a routine piece went on to its scheduling preparation without an individual person.
``compliance_policies``       versions of the rules per category, language and brand; ``compliance_policy_events`` what a named person said.
``ai_release_reports``        the evidence for the two people who check a release. It decides nothing.
``ai_release_changes``        the changed files of one exact release, word for word, as the agents read them.
``standing_roles``            a person holds a duty of the release until somebody ends it; every check, suspension and confirmation is a line.
``ai_release_reviews``        what the reviewer, the verifier and the security agent said about exactly that release.

The rules are here, so no application code can pass them: whoever made a piece never judges it, each verdict comes from another role and run, a verdict
counts for one hash, nothing passes while a mandatory check is missing, and verdicts replace the look of a person only while part 4 is in force.
``ai_routine_problems`` is asked by the application and again when a routine release is recorded. No table here is read by the check for publishing, and
none can hold a decision of T19, T47 or T50.

Downgrade: refused while a record exists (nothing is deleted).

Revision ID: 0129_ai_governance
Revises: 0131_release_automation
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0129_ai_governance"
down_revision = "0131_release_automation"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
OWNER_ROLE = load_settings().db.owner_role
MINE = "tenant_id = current_setting('app.tenant_id', true)"
PLATFORM = "current_setting('app.platform_admin', true) = 'on'"
SAFE = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
SHA = "'^[0-9a-f]{64}$'"
WORKLOAD = "'^(automation-runner|agent|runner|workload|system):'"
A = "amendment_acceptances"
SEEN = (f"({MINE} OR (for_tenant IS NULL AND coalesce(current_setting('app.tenant_id', true), '') <> '')"
        " OR for_tenant = current_setting('app.tenant_id', true))")  # a policy for everybody is read by every client, one for a client by that client only


def _same(a: str, b: str) -> str:
    """Two names of people, whatever their case and spaces."""
    return " = ".join(f"lower(regexp_replace(btrim({x}), '\\s+', ' ', 'g'))" for x in (a, b))


# What has to be proven before a part counts. The words for people are in core/amendments.py.
AMENDMENTS = f"""
CREATE FUNCTION amendment_evidence(p_part integer) RETURNS text[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, public, pg_temp AS $$
  SELECT CASE p_part
    WHEN 1 THEN ARRAY['SELF_REVIEW_REFUSED', 'DOUBT_HOLDS', 'FIXED_CHECKS_STAND']
    WHEN 2 THEN ARRAY['GOOD_RELEASE_INSTALLS', 'FAULTY_RELEASE_RETURNS', 'STOPPED_OR_CHANGED_NEVER_RUNS']
    WHEN 3 THEN ARRAY['EXACT_LIMIT', 'PRICE_CEILING_HOLDS_ONE', 'COSTS_AGREE']
    WHEN 4 THEN ARRAY['REAL_POST_ON_EACH_ROUTE', 'HOLD_STOP_CORRECT', 'CLIENTS_APART']
    WHEN 5 THEN ARRAY['WITHDRAWAL', 'SUSPENSION', 'ROLE_CONFLICT']
    WHEN 6 THEN ARRAY['COUNTRY_RECORD', 'ADVISER_CONFIRMED', 'LICENSED_MARKET_DATA', 'UNAUTHORIZED_OR_OLD_HOLDS']
  END
$$;

CREATE TABLE {A} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  kind text NOT NULL CHECK (kind IN ('DECISION', 'REVIEW', 'EVIDENCE', 'WITHDRAWN')),
  document_sha256 text NOT NULL CHECK (document_sha256 ~ {SHA}),   -- of the file the person read; never written into the program
  decision_seq bigint NULL REFERENCES {A}(seq),
  decision_sha256 text NOT NULL CHECK (decision_sha256 ~ {SHA}),   -- of a decision: made here from what was decided; of the others: what they are about
  parts jsonb NULL CHECK (jsonb_typeof(parts) = 'object'),
  l00_actor text NULL CHECK (length(btrim(l00_actor)) BETWEEN 1 AND 200),
  l06_actor text NULL CHECK (length(btrim(l06_actor)) BETWEEN 1 AND 200),
  review_role text NULL CHECK (review_role IN ('L00', 'L06')),
  result text NULL CHECK (result IN ('ACCEPTED', 'NOT_ACCEPTED')),
  part smallint NULL CHECK (part BETWEEN 1 AND 6),   -- of a withdrawal: NULL = everything
  evidence jsonb NULL CHECK (jsonb_typeof(evidence) = 'array'),   -- every piece of the part: item, where it is, its digest, who found it
  remarks text NULL CHECK (length(btrim(remarks)) BETWEEN 5 AND 2000),
  statement text NOT NULL CHECK (length(btrim(statement)) BETWEEN 5 AND 2000),
  person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  actor_id text NOT NULL CHECK (length(btrim(actor_id)) BETWEEN 1 AND 200 AND lower(btrim(actor_id)) !~ {WORKLOAD}),
  user_id text NOT NULL CHECK (length(user_id) BETWEEN 1 AND 200),
  signed_in boolean NOT NULL CHECK (signed_in),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((parts IS NOT NULL AND l00_actor IS NOT NULL AND l06_actor IS NOT NULL AND decision_seq IS NULL) = (kind = 'DECISION')),
  CHECK (kind = 'DECISION' OR (parts IS NULL AND l00_actor IS NULL AND l06_actor IS NULL AND decision_seq IS NOT NULL)),
  CHECK (CASE WHEN kind = 'REVIEW' THEN review_role IS NOT NULL AND result IS NOT NULL ELSE review_role IS NULL AND result IS NULL END),
  CHECK (CASE WHEN kind = 'EVIDENCE' THEN part IS NOT NULL AND evidence IS NOT NULL ELSE evidence IS NULL END),
  CHECK (kind NOT IN ('REVIEW', 'WITHDRAWN') OR remarks IS NOT NULL),
  CHECK (kind IN ('EVIDENCE', 'WITHDRAWN') OR part IS NULL)
);

CREATE FUNCTION {A}_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE d {A}%ROWTYPE; o {A}%ROWTYPE; k text; v jsonb;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('bn-amendment'));
  NEW.created_at := clock_timestamp();
  IF NEW.kind = 'DECISION' THEN
    IF NEW.parts = '{{}}'::jsonb THEN RAISE EXCEPTION 'AMENDMENT_PART: no part was answered' USING ERRCODE = 'check_violation'; END IF;
    FOR k, v IN SELECT * FROM jsonb_each(NEW.parts) LOOP
      IF k !~ '^[1-6]$' OR jsonb_typeof(v) <> 'boolean' THEN
        RAISE EXCEPTION 'AMENDMENT_PART: each part is answered with yes or no' USING ERRCODE = 'check_violation'; END IF;
    END LOOP;
    -- the independent person is neither the founder nor the integration lead nor somebody who built a release; the founder may be L00
    IF lower(btrim(NEW.l06_actor)) IN (lower(btrim(NEW.actor_id)), lower(btrim(NEW.l00_actor)))
       OR lower(btrim(NEW.l06_actor)) ~ {WORKLOAD} OR lower(btrim(NEW.l00_actor)) ~ {WORKLOAD}
       OR EXISTS (SELECT 1 FROM release_records r WHERE lower(btrim(r.builder)) = lower(btrim(NEW.l06_actor))) THEN
      RAISE EXCEPTION 'AMENDMENT_NOT_INDEPENDENT: the independent review needs another person, who did not build this' USING ERRCODE = 'check_violation'; END IF;
    NEW.decision_sha256 := encode(sha256(convert_to(jsonb_build_array(NEW.document_sha256, NEW.parts, NEW.l00_actor, NEW.l06_actor, NEW.actor_id,
                                                                      NEW.created_at)::text, 'UTF8')), 'hex');
    RETURN NEW;
  END IF;
  SELECT * INTO d FROM {A} x WHERE x.kind = 'DECISION' AND x.tenant_id = NEW.tenant_id ORDER BY x.seq DESC LIMIT 1;
  IF NOT FOUND OR d.seq IS DISTINCT FROM NEW.decision_seq OR d.decision_sha256 <> NEW.decision_sha256 THEN
    RAISE EXCEPTION 'AMENDMENT_OTHER_DECISION: this is not about the newest decision' USING ERRCODE = 'check_violation'; END IF;
  IF d.document_sha256 <> NEW.document_sha256 THEN
    RAISE EXCEPTION 'AMENDMENT_OTHER_DOCUMENT: the founder decided about another file' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.kind <> 'WITHDRAWN' AND EXISTS (SELECT 1 FROM {A} x WHERE x.kind = 'WITHDRAWN' AND x.decision_seq = d.seq AND x.part IS NULL) THEN
    RAISE EXCEPTION 'AMENDMENT_OTHER_DECISION: this decision was withdrawn; it needs a new one' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.kind = 'EVIDENCE' AND d.parts->(NEW.part::text) IS DISTINCT FROM 'true'::jsonb THEN
    RAISE EXCEPTION 'AMENDMENT_PART: this part was not accepted' USING ERRCODE = 'check_violation'; END IF;
  -- every piece once, each with its place and digest, none from a simulation
  IF NEW.kind = 'EVIDENCE' AND ((SELECT array_agg(e->>'item' ORDER BY e->>'item') FROM jsonb_array_elements(NEW.evidence) e)
      IS DISTINCT FROM (SELECT array_agg(i ORDER BY i) FROM unnest(amendment_evidence(NEW.part)) i)
      OR EXISTS (SELECT 1 FROM jsonb_array_elements(NEW.evidence) e WHERE coalesce(length(btrim(e->>'reference')), 0) < 3 OR coalesce(e->>'digest', '') !~ {SHA}
         OR e->'simulated' IS DISTINCT FROM 'false'::jsonb OR coalesce(e->>'source', '') NOT IN ('release', 'record', 'person'))) THEN
    RAISE EXCEPTION 'AMENDMENT_EVIDENCE: a piece of evidence is missing' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.kind = 'REVIEW' THEN
    IF NEW.actor_id <> (CASE NEW.review_role WHEN 'L00' THEN d.l00_actor ELSE d.l06_actor END) THEN
      RAISE EXCEPTION 'AMENDMENT_NOT_YOUR_REVIEW: this review belongs to another person' USING ERRCODE = 'check_violation'; END IF;
    IF NEW.review_role = 'L06' AND (NEW.user_id = d.user_id OR {_same('NEW.person_name', 'd.person_name')}
       OR EXISTS (SELECT 1 FROM release_records r WHERE lower(btrim(r.builder)) = lower(btrim(NEW.actor_id)))) THEN
      RAISE EXCEPTION 'AMENDMENT_NOT_INDEPENDENT: the founder and a builder give no independent review' USING ERRCODE = 'check_violation'; END IF;
    FOR o IN SELECT * FROM {A} x WHERE x.kind = 'REVIEW' AND x.decision_seq = d.seq AND x.review_role <> NEW.review_role LOOP
      IF o.user_id = NEW.user_id OR {_same('o.person_name', 'NEW.person_name')} THEN
        RAISE EXCEPTION 'AMENDMENT_NOT_INDEPENDENT: the two reviews come from two people' USING ERRCODE = 'check_violation'; END IF;
    END LOOP;
  END IF;
  RETURN NEW;
END $$;

-- called by amendment_accepted alone, which lets it read
CREATE FUNCTION amendment_accepted_now(p_part integer) RETURNS jsonb LANGUAGE plpgsql {SAFE} AS $$
DECLARE d {A}%ROWTYPE; r {A}%ROWTYPE; k text; since timestamptz;
BEGIN
  SELECT * INTO d FROM {A} x WHERE x.kind = 'DECISION' ORDER BY x.seq DESC LIMIT 1;
  IF NOT FOUND OR amendment_evidence(p_part) IS NULL OR d.parts->(p_part::text) IS DISTINCT FROM 'true'::jsonb THEN RETURN NULL; END IF;
  since := d.created_at;
  FOREACH k IN ARRAY ARRAY['L00', 'L06'] LOOP
    SELECT * INTO r FROM {A} x WHERE x.kind = 'REVIEW' AND x.decision_seq = d.seq AND x.review_role = k ORDER BY x.seq DESC LIMIT 1;
    IF NOT FOUND OR r.result <> 'ACCEPTED' OR r.tenant_id <> d.tenant_id OR r.document_sha256 <> d.document_sha256 OR r.decision_sha256 <> d.decision_sha256
      THEN RETURN NULL; END IF;
    since := greatest(since, r.created_at);
  END LOOP;
  SELECT * INTO r FROM {A} x WHERE x.kind = 'EVIDENCE' AND x.decision_seq = d.seq AND x.part = p_part ORDER BY x.seq LIMIT 1;  -- complete, or the guard refused it
  IF NOT FOUND THEN RETURN NULL; END IF;
  since := greatest(since, r.created_at);
  IF EXISTS (SELECT 1 FROM {A} x WHERE x.kind = 'WITHDRAWN' AND x.decision_seq = d.seq AND (x.part IS NULL OR x.part = p_part)) THEN RETURN NULL; END IF;
  RETURN jsonb_build_object('part', p_part, 'decision_seq', d.seq, 'decision_sha256', d.decision_sha256, 'document_sha256', d.document_sha256, 'since', since);
END $$;

-- the acceptance of one part, or NULL: the specification as it is
CREATE FUNCTION amendment_accepted(p_part integer) RETURNS jsonb LANGUAGE plpgsql {SAFE} AS $$
DECLARE a jsonb;
BEGIN
  PERFORM set_config('app.amendments', 'on', true);
  a := amendment_accepted_now(p_part);
  PERFORM set_config('app.amendments', '', true);
  RETURN a;
END $$;
"""


CLIENT = ("ai_review_settings", "ai_review_cases", "ai_verdicts", "ai_routine_releases", "ai_piece_listenings")
OWN = ("compliance_policies", "compliance_policy_events", "ai_release_reports", "ai_release_changes", "ai_release_reviews", "standing_roles")
TABLES = (*CLIENT, *OWN)
GUARDED = ("ai_review_cases", "ai_verdicts", "ai_routine_releases", "ai_piece_listenings", "compliance_policy_events", "ai_release_reviews", "standing_roles")
FUNCS = ("ai_required_checks(text)", "ai_routine_problems(uuid, text)")
WHERE = "tenant_id text NOT NULL REFERENCES tenants(tenant_id),\n  brand_id text NOT NULL"
PERSON = "person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120)"
ACTOR = f"actor_id text NOT NULL CHECK (length(btrim(actor_id)) BETWEEN 1 AND 200 AND actor_id !~ {WORKLOAD})"
AT = "created_at timestamptz NOT NULL DEFAULT clock_timestamp()"

DDL = f"""
CREATE TABLE ai_review_settings (
  seq bigserial PRIMARY KEY,
  {WHERE},
  mode text NOT NULL CHECK (mode IN ('OFF', 'REVIEW', 'ROUTINE')),
  statement text NOT NULL CHECK (length(btrim(statement)) BETWEEN 5 AND 2000),
  {PERSON},
  {ACTOR},
  valid_until timestamptz NULL,
  {AT},
  CHECK (valid_until IS NULL OR (mode = 'ROUTINE' AND valid_until > created_at))   -- NULL: until somebody ends it
);
CREATE INDEX ai_review_settings_last ON ai_review_settings (tenant_id, brand_id, seq DESC);

CREATE TABLE ai_review_cases (
  seq bigserial UNIQUE,
  case_id uuid PRIMARY KEY,
  {WHERE},
  property_id text NULL,
  approval_id uuid NOT NULL REFERENCES approvals(approval_id),
  production_run_id uuid NOT NULL REFERENCES brain_executions(execution_id),
  asset_sha256 text NOT NULL CHECK (asset_sha256 ~ {SHA}),
  maker_identities text[] NOT NULL CHECK (cardinality(maker_identities) > 0),
  maker_runs text[] NOT NULL CHECK (cardinality(maker_runs) > 0),
  maker_roles text[] NOT NULL CHECK (cardinality(maker_roles) > 0),
  maker_models text[] NOT NULL DEFAULT '{{}}',
  piece_synthetic boolean NOT NULL,
  regulated boolean NOT NULL,
  language text NOT NULL CHECK (language ~ '^[a-z]{{2}}$'),
  category text NOT NULL CHECK (category ~ '^[a-z][a-z_]{{1,39}}$'),
  evidence_sha256 text NOT NULL CHECK (evidence_sha256 ~ {SHA}),
  {AT}
);
CREATE INDEX ai_review_cases_of ON ai_review_cases (tenant_id, approval_id, seq DESC);

CREATE TABLE ai_verdicts (
  seq bigserial UNIQUE,
  verdict_id uuid PRIMARY KEY,
  case_id uuid NOT NULL REFERENCES ai_review_cases(case_id),
  {WHERE},
  asset_sha256 text NOT NULL CHECK (asset_sha256 ~ {SHA}),
  kind text NOT NULL CHECK (kind IN ('REVIEW', 'VERIFY', 'COMPLIANCE')),
  identity text NOT NULL CHECK (identity ~ '^agent:A[0-9]{{2}}@[a-z]+$'),
  role_id text NOT NULL CHECK (role_id ~ '^A[0-9]{{2}}$'),
  run_id text NOT NULL CHECK (length(run_id) BETWEEN 8 AND 200),
  checked_verdict uuid NULL REFERENCES ai_verdicts(verdict_id),
  task text NOT NULL,
  task_version text NOT NULL,
  provider_id text NOT NULL,
  model_id text NOT NULL,
  request_ref text NULL,
  same_model boolean NOT NULL,
  synthetic boolean NOT NULL,
  verdict text NOT NULL CHECK (verdict IN ('PASS', 'HOLD', 'BLOCK')),
  checks jsonb NOT NULL CHECK (jsonb_typeof(checks) = 'array'),
  findings jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(findings) = 'array'),
  trail jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(trail) = 'array'),  -- what was looked at and why, without the answers
  reasons jsonb NOT NULL CHECK (jsonb_typeof(reasons) = 'array' AND jsonb_array_length(reasons) > 0),
  evidence_sha256 text NOT NULL CHECK (evidence_sha256 ~ {SHA}),
  valid_until timestamptz NOT NULL,
  {AT},
  UNIQUE (case_id, kind),
  CHECK (starts_with(identity, 'agent:' || role_id || '@')),
  CHECK ((kind = 'VERIFY') = (checked_verdict IS NOT NULL)),
  CHECK (valid_until > created_at AND valid_until <= created_at + interval '31 days'),
  -- a real review names the request at a real provider; everything else is a stand-in
  CHECK (synthetic OR (coalesce(length(btrim(request_ref)), 0) > 0 AND provider_id NOT IN ('mock', 'none', 'local')))
);

CREATE TABLE ai_routine_releases (
  seq bigserial UNIQUE,
  release_id uuid PRIMARY KEY,
  case_id uuid NOT NULL UNIQUE REFERENCES ai_review_cases(case_id),
  {WHERE},
  approval_id uuid NOT NULL REFERENCES approvals(approval_id),
  asset_sha256 text NOT NULL CHECK (asset_sha256 ~ {SHA}),
  platform text NOT NULL CHECK (platform ~ '^[a-z][a-z0-9_]{{0,30}}$'),
  setting_seq bigint NOT NULL REFERENCES ai_review_settings(seq),
  rehearsal boolean NOT NULL,
  allowed_by text NOT NULL,
  valid_until timestamptz NOT NULL,
  {AT},
  CHECK (valid_until > created_at)
);
CREATE INDEX ai_routine_releases_of ON ai_routine_releases (tenant_id, approval_id, seq DESC);

-- one person listened to a spoken piece. It answers this one question for exactly these files and is no approval
CREATE TABLE ai_piece_listenings (
  seq bigserial PRIMARY KEY,
  {WHERE},
  approval_id uuid NOT NULL REFERENCES approvals(approval_id),
  asset_sha256 text NOT NULL CHECK (asset_sha256 ~ {SHA}),
  statement text NOT NULL CHECK (length(btrim(statement)) BETWEEN 5 AND 2000),
  {PERSON},
  {ACTOR},
  {AT},
  UNIQUE (approval_id, asset_sha256)
);

CREATE TABLE compliance_policies (
  seq bigserial UNIQUE,
  policy_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  for_tenant text NULL REFERENCES tenants(tenant_id),
  for_brand text NULL CHECK (length(for_brand) BETWEEN 1 AND 128),
  category text NOT NULL CHECK (category ~ '^[a-z][a-z_]{{1,39}}$'),
  language text NOT NULL CHECK (language IN ('en', 'hi')),
  version integer NOT NULL CHECK (version >= 1),
  title text NOT NULL CHECK (length(btrim(title)) BETWEEN 5 AND 160),
  allowed jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(allowed) = 'array' AND jsonb_array_length(allowed) <= 100),
  forbidden jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(forbidden) = 'array' AND jsonb_array_length(forbidden) <= 200),
  notice_required boolean NOT NULL,
  action text NOT NULL CHECK (action IN ('HOLD', 'BLOCK')),
  policy_sha256 text NOT NULL CHECK (policy_sha256 ~ {SHA}),
  {ACTOR},
  {AT},
  CHECK (for_brand IS NULL OR for_tenant IS NOT NULL)
);
CREATE UNIQUE INDEX compliance_policies_version ON compliance_policies (coalesce(for_tenant, ''), coalesce(for_brand, ''), category, language, version);

CREATE TABLE compliance_policy_events (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  for_tenant text NULL,
  policy_id uuid NOT NULL REFERENCES compliance_policies(policy_id),
  policy_sha256 text NOT NULL CHECK (policy_sha256 ~ {SHA}),
  event text NOT NULL CHECK (event IN ('approved', 'refused', 'ended')),
  {PERSON},
  person_role text NOT NULL CHECK (length(btrim(person_role)) BETWEEN 3 AND 120),
  -- a qualification is what somebody said about this person; nobody here has verified it
  qualification_stated text NULL CHECK (length(btrim(qualification_stated)) BETWEEN 5 AND 300),
  qualification_stated_by text NULL CHECK (length(btrim(qualification_stated_by)) BETWEEN 3 AND 120),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 1000),
  valid_until timestamptz NULL,
  {ACTOR},
  {AT},
  CHECK ((qualification_stated IS NULL) = (qualification_stated_by IS NULL)),
  CHECK (valid_until IS NULL OR (event = 'approved' AND valid_until > created_at))   -- NULL: until it is ended or replaced
);
CREATE INDEX compliance_policy_events_last ON compliance_policy_events (policy_id, seq DESC);

CREATE TABLE ai_release_reports (
  seq bigserial UNIQUE,
  report_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  release_id uuid NOT NULL REFERENCES release_records(release_id),
  manifest_sha256 text NULL CHECK (manifest_sha256 ~ {SHA}),
  gate text NOT NULL CHECK (gate IN ('T19', 'T47')),  -- which person's check this evidence is for
  identity text NOT NULL CHECK (identity ~ '^agent:A[0-9]{{2}}@[a-z]+$'),
  items jsonb NOT NULL CHECK (jsonb_typeof(items) = 'array' AND jsonb_array_length(items) > 0),
  missing jsonb NOT NULL CHECK (jsonb_typeof(missing) = 'array'),
  report_sha256 text NOT NULL CHECK (report_sha256 ~ {SHA}),
  decides_nothing boolean NOT NULL DEFAULT true CHECK (decides_nothing),
  {AT}
);
CREATE INDEX ai_release_reports_of ON ai_release_reports (tenant_id, release_id, gate, seq DESC);

CREATE TABLE ai_release_changes (
  seq bigserial UNIQUE,
  change_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  commit_sha text NOT NULL CHECK (commit_sha ~ '^[0-9a-f]{{40}}$'),
  package_sha256 text NOT NULL CHECK (package_sha256 ~ {SHA}),
  base_commit text NOT NULL CHECK (base_commit ~ '^[0-9a-f]{{40}}$'),
  kinds jsonb NOT NULL CHECK (jsonb_typeof(kinds) = 'array'),
  makers text[] NOT NULL,
  files jsonb NOT NULL CHECK (jsonb_typeof(files) = 'array'),
  checks jsonb NOT NULL CHECK (jsonb_typeof(checks) = 'array'),
  changes_sha256 text NOT NULL CHECK (changes_sha256 ~ {SHA}),
  {AT},
  UNIQUE (tenant_id, commit_sha, package_sha256, base_commit)
);

CREATE TABLE ai_release_reviews (
  seq bigserial UNIQUE,
  review_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  change_id uuid NOT NULL REFERENCES ai_release_changes(change_id),
  commit_sha text NOT NULL,
  package_sha256 text NOT NULL,
  role text NOT NULL CHECK (role IN ('reviewer', 'verifier', 'security')),
  identity text NOT NULL CHECK (identity ~ '^agent:A[0-9]{{2}}@release-[a-z]+$'),
  role_id text NOT NULL CHECK (role_id ~ '^A[0-9]{{2}}$'),
  run_id text NOT NULL UNIQUE,
  answered boolean NOT NULL,   -- false: the agent could not look (no model, no budget). That is no review, it can be asked again
  verdict text NOT NULL CHECK (verdict IN ('pass', 'hold', 'block')),
  checks jsonb NOT NULL CHECK (jsonb_typeof(checks) = 'array'),
  evidence jsonb NOT NULL CHECK (jsonb_typeof(evidence) = 'array'),
  findings text NOT NULL CHECK (length(btrim(findings)) BETWEEN 3 AND 4000),
  uncertainty text NOT NULL CHECK (length(btrim(uncertainty)) BETWEEN 3 AND 2000),
  passages jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(passages) = 'array'),
  trail jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(trail) = 'array'),
  provider_id text NOT NULL,
  model_id text NOT NULL,
  request_refs jsonb NOT NULL CHECK (jsonb_typeof(request_refs) = 'array'),
  synthetic boolean NOT NULL,
  valid_until timestamptz NOT NULL,
  {AT},
  CHECK (starts_with(identity, 'agent:' || role_id || '@')),
  CHECK (valid_until > created_at AND valid_until <= created_at + interval '31 days'),
  CHECK (answered OR verdict <> 'pass'),
  CHECK (synthetic OR provider_id = 'none' OR (jsonb_array_length(request_refs) > 0 AND provider_id NOT IN ('mock', 'local'))),
  CHECK (verdict <> 'pass' OR provider_id <> 'none')
);
CREATE INDEX ai_release_reviews_of ON ai_release_reviews (tenant_id, commit_sha, package_sha256, role, seq DESC);

CREATE TABLE standing_roles (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  duty text NOT NULL CHECK (duty IN ('builder', 'first_check', 'second_check', 'release_go')),
  event text NOT NULL CHECK (event IN ('APPOINTED', 'CHECKED', 'SUSPENDED', 'CONFIRMED', 'WITHDRAWN')),
  user_id uuid NOT NULL REFERENCES users(user_id),
  account text NOT NULL CHECK (length(btrim(account)) BETWEEN 1 AND 200 AND account !~ {WORKLOAD}),
  {PERSON},
  why jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(why) = 'array'),
  given_by text NOT NULL CHECK (length(btrim(given_by)) BETWEEN 1 AND 200),
  given_name text NULL,
  {AT},
  CHECK (event IN ('CHECKED', 'SUSPENDED') OR (given_by !~ {WORKLOAD} AND length(btrim(given_name)) BETWEEN 3 AND 120)),  -- a program may only check and suspend
  CHECK ((event = 'SUSPENDED') = (jsonb_array_length(why) > 0))
);
CREATE INDEX standing_roles_last ON standing_roles (tenant_id, duty, seq DESC);

-- what has to be there and passed, by kind. ``core.ai_governance`` holds the same list; a test compares them
CREATE FUNCTION ai_required_checks(p_kind text) RETURNS text[] LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE p_kind
    WHEN 'REVIEW' THEN ARRAY['piece_unchanged', 'whole_text_read', 'no_hidden_orders', 'language', 'quality', 'sources_named', 'model_answer']
    WHEN 'VERIFY' THEN ARRAY['independent', 'evidence_unchanged', 'sources_in_force', 'trail_matches', 'model_answer']
    WHEN 'COMPLIANCE' THEN ARRAY['built_in_rules', 'policy_in_force', 'policy_claims', 'required_notice', 'no_regulated_claim', 'model_answer']
    WHEN 'reviewer' THEN ARRAY['change_known', 'read_whole', 'kinds_named', 'no_hidden_orders', 'tests_ran', 'model_answer']
    WHEN 'verifier' THEN ARRAY['independent', 'same_change', 'checks_ran', 'tests_not_fewer', 'review_fits', 'model_answer']
    WHEN 'security' THEN ARRAY['security_checks', 'no_secret', 'no_dangerous_line', 'model_answer']
  END $$;

CREATE FUNCTION ai_review_cases_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE a approvals%ROWTYPE; e brain_executions%ROWTYPE;
BEGIN
  SELECT * INTO a FROM approvals x WHERE x.approval_id = NEW.approval_id AND x.tenant_id = NEW.tenant_id AND x.brand_id = NEW.brand_id;
  IF NOT FOUND OR a.asset_sha256 IS DISTINCT FROM NEW.asset_sha256 OR a.property_id IS DISTINCT FROM NEW.property_id THEN
    RAISE EXCEPTION 'AI_REVIEW_OTHER_PIECE: the approval is not about exactly this piece' USING ERRCODE = 'check_violation'; END IF;
  SELECT * INTO e FROM brain_executions x WHERE x.execution_id = NEW.production_run_id AND x.tenant_id = NEW.tenant_id AND x.brand_id = NEW.brand_id
     AND x.objective->>'kind' = 'production_run_b9c';
  IF NOT FOUND THEN RAISE EXCEPTION 'AI_REVIEW_NO_RUN: no production run made this piece' USING ERRCODE = 'check_violation'; END IF;
  IF NOT NEW.maker_identities @> ARRAY[a.author_id, e.actor_id]::text[] OR NOT NEW.maker_runs @> ARRAY[NEW.production_run_id::text] THEN
    RAISE EXCEPTION 'AI_REVIEW_MAKER_LEFT_OUT: everybody who made the piece has to be named' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.piece_synthetic IS DISTINCT FROM (coalesce(e.objective->>'ai_mode', 'mock') <> 'real') THEN
    RAISE EXCEPTION 'AI_REVIEW_WRONG_ORIGIN: the run says something else about where the piece comes from' USING ERRCODE = 'check_violation'; END IF;
  IF NOT NEW.regulated AND (a.risk_class = 'regulated' OR a.level LIKE 'L4%' OR EXISTS (SELECT 1 FROM properties p
      WHERE p.tenant_id = NEW.tenant_id AND p.property_id = NEW.property_id AND p.risk_class = 'REGULATED')) THEN
    RAISE EXCEPTION 'AI_REVIEW_REGULATED: this piece is regulated' USING ERRCODE = 'check_violation'; END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION ai_verdicts_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE c ai_review_cases%ROWTYPE; missing text[];
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('bn-ai-review:' || NEW.case_id::text));
  SELECT * INTO c FROM ai_review_cases x WHERE x.case_id = NEW.case_id AND x.tenant_id = NEW.tenant_id AND x.brand_id = NEW.brand_id;
  IF NOT FOUND OR c.asset_sha256 <> NEW.asset_sha256 THEN
    RAISE EXCEPTION 'AI_VERDICT_OTHER_PIECE: a verdict counts for exactly the piece it was asked about' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.role_id = ANY(c.maker_roles) OR NEW.identity = ANY(c.maker_identities) OR NEW.run_id = ANY(c.maker_runs) THEN
    RAISE EXCEPTION 'AI_SELF_APPROVAL: whoever made the piece does not judge it' USING ERRCODE = 'check_violation'; END IF;
  IF EXISTS (SELECT 1 FROM ai_verdicts v WHERE v.case_id = NEW.case_id AND (v.role_id = NEW.role_id OR v.identity = NEW.identity OR v.run_id = NEW.run_id)) THEN
    RAISE EXCEPTION 'AI_SELF_APPROVAL: each verdict comes from another role and another run' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.kind = 'VERIFY' AND NOT EXISTS (SELECT 1 FROM ai_verdicts v WHERE v.verdict_id = NEW.checked_verdict AND v.case_id = NEW.case_id AND v.kind = 'REVIEW') THEN
    RAISE EXCEPTION 'AI_NOTHING_TO_VERIFY: there is no review of this piece' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.verdict = 'PASS' THEN
    IF NEW.evidence_sha256 <> c.evidence_sha256 THEN
      RAISE EXCEPTION 'AI_OTHER_EVIDENCE: the evidence is not the one of this case' USING ERRCODE = 'check_violation'; END IF;
    SELECT array_agg(r) INTO missing FROM unnest(ai_required_checks(NEW.kind)) r
     WHERE NOT EXISTS (SELECT 1 FROM jsonb_array_elements(NEW.checks) k WHERE k->>'id' = r AND (k->>'state' = 'pass'
       OR (k->>'state' = 'not_needed' AND r = 'required_notice')));
    IF missing IS NOT NULL OR EXISTS (SELECT 1 FROM jsonb_array_elements(NEW.checks) k WHERE coalesce(k->>'state', '') NOT IN ('pass', 'not_needed')) THEN
      RAISE EXCEPTION 'AI_CHECK_MISSING: nothing passes while a mandatory check is missing or open' USING ERRCODE = 'check_violation'; END IF;
  END IF;
  RETURN NEW;
END $$;

-- every reason why the piece of this case may not go on without an individual person (empty: it may)
CREATE FUNCTION ai_routine_problems(p_case uuid, p_platform text) RETURNS text[] LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE c ai_review_cases%ROWTYPE; a approvals%ROWTYPE; s ai_review_settings%ROWTYPE; v ai_verdicts%ROWTYPE; k text; why text[] := '{{}}';
BEGIN
  SELECT * INTO c FROM ai_review_cases x WHERE x.case_id = p_case AND x.{MINE};
  IF NOT FOUND THEN RETURN ARRAY['NOT_REVIEWED']; END IF;
  SELECT * INTO a FROM approvals x WHERE x.approval_id = c.approval_id AND x.tenant_id = c.tenant_id;
  IF NOT FOUND OR a.asset_sha256 IS DISTINCT FROM c.asset_sha256 THEN why := why || 'PIECE_CHANGED'::text; END IF;
  IF a.decision NOT IN ('PENDING', 'GO') THEN why := why || 'PERSON_REFUSED'::text; END IF;
  IF EXISTS (SELECT 1 FROM ai_review_cases n WHERE n.tenant_id = c.tenant_id AND n.approval_id = c.approval_id AND n.seq > c.seq) THEN
    why := why || 'REVIEWED_AGAIN'::text; END IF;
  SELECT * INTO s FROM ai_review_settings x WHERE x.tenant_id = c.tenant_id AND x.brand_id = c.brand_id ORDER BY x.seq DESC LIMIT 1;
  -- AI verdicts stand in for the individual look of a person only while that change of the specification is in force
  IF amendment_accepted(4) IS NULL THEN why := why || 'PERSON_CONFIRMS'::text; END IF;
  IF s.seq IS NULL OR s.mode <> 'ROUTINE' THEN why := why || 'ROUTINE_OFF'::text;
  ELSIF s.valid_until <= clock_timestamp() THEN why := why || 'ROUTINE_ENDED'::text; END IF;
  FOREACH k IN ARRAY ARRAY['REVIEW', 'VERIFY', 'COMPLIANCE'] LOOP
    SELECT * INTO v FROM ai_verdicts x WHERE x.case_id = c.case_id AND x.kind = k;
    IF NOT FOUND THEN why := why || (k || '_MISSING');
    ELSIF v.verdict <> 'PASS' THEN why := why || (k || '_' || v.verdict);
    ELSIF v.valid_until <= clock_timestamp() THEN why := why || (k || '_ENDED'); END IF;
    IF v.synthetic AND NOT 'STAND_IN_REVIEW' = ANY(why) THEN why := why || 'STAND_IN_REVIEW'::text; END IF;
  END LOOP;
  IF c.piece_synthetic THEN why := why || 'SAMPLE_PIECE'::text; END IF;
  IF c.regulated THEN why := why || 'REGULATED'::text; END IF;
  -- the change about routine pieces does not reach a piece about money: that needs the change about financial content as well
  IF c.category = 'financial' AND amendment_accepted(6) IS NULL THEN why := why || 'FINANCIAL_BY_PERSON'::text; END IF;
  -- a person ends the first trial of exactly this place; nothing here can stand in for it (T51). A later one that was taken back closes it again
  IF c.property_id IS NULL OR (SELECT r.state FROM release_records r WHERE r.scope_tenant = c.tenant_id AND r.scope_brand = c.brand_id
      AND r.scope_property = c.property_id AND r.platform = p_platform AND r.state IN ('passed', 'rolled_back')
      ORDER BY r.ended_at DESC LIMIT 1) IS DISTINCT FROM 'passed' THEN
    why := why || 'FIRST_ON_THIS_ROUTE'::text; END IF;
  RETURN why;
END $$;

CREATE FUNCTION ai_routine_releases_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE c ai_review_cases%ROWTYPE; why text[]; ends timestamptz;
BEGIN
  SELECT * INTO c FROM ai_review_cases x WHERE x.case_id = NEW.case_id AND x.tenant_id = NEW.tenant_id AND x.brand_id = NEW.brand_id;
  IF NOT FOUND OR c.approval_id <> NEW.approval_id OR c.asset_sha256 <> NEW.asset_sha256 THEN
    RAISE EXCEPTION 'AI_ROUTINE_OTHER_PIECE: this is not the piece that was checked' USING ERRCODE = 'check_violation'; END IF;
  why := ai_routine_problems(NEW.case_id, NEW.platform);
  IF NEW.rehearsal THEN  -- only a piece of a simulated run, and only what follows from being simulated
    IF NOT c.piece_synthetic THEN RAISE EXCEPTION 'AI_ROUTINE_REFUSED: a real piece is never a rehearsal' USING ERRCODE = 'check_violation'; END IF;
    SELECT coalesce(array_agg(w), '{{}}') INTO why FROM unnest(why) w WHERE w NOT IN ('STAND_IN_REVIEW', 'SAMPLE_PIECE', 'FIRST_ON_THIS_ROUTE', 'PERSON_CONFIRMS');
  END IF;
  SELECT min(v.valid_until) INTO ends FROM ai_verdicts v WHERE v.case_id = NEW.case_id;
  IF cardinality(why) > 0 OR NEW.valid_until > ends OR NEW.setting_seq IS DISTINCT FROM (SELECT max(s.seq) FROM ai_review_settings s
      WHERE s.tenant_id = NEW.tenant_id AND s.brand_id = NEW.brand_id) THEN
    RAISE EXCEPTION 'AI_ROUTINE_REFUSED: %', array_to_string(why, ', ') USING ERRCODE = 'check_violation'; END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION ai_piece_listenings_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM ai_review_cases c JOIN approvals a ON a.approval_id = c.approval_id AND a.tenant_id = c.tenant_id WHERE c.tenant_id = NEW.tenant_id
      AND c.brand_id = NEW.brand_id AND c.approval_id = NEW.approval_id AND c.asset_sha256 = NEW.asset_sha256 AND a.asset_sha256 = NEW.asset_sha256) THEN
    RAISE EXCEPTION 'AI_LISTENING_OTHER_PIECE: this is not the piece that was checked' USING ERRCODE = 'check_violation'; END IF;
  IF EXISTS (SELECT 1 FROM ai_review_cases c WHERE c.tenant_id = NEW.tenant_id AND c.approval_id = NEW.approval_id AND NEW.actor_id = ANY(c.maker_identities)) THEN
    RAISE EXCEPTION 'AI_SELF_APPROVAL: whoever made the piece does not check how it sounds' USING ERRCODE = 'check_violation'; END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION standing_roles_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE last standing_roles%ROWTYPE;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('bn-standing-roles:' || NEW.tenant_id));
  SELECT * INTO last FROM standing_roles x WHERE x.tenant_id = NEW.tenant_id AND x.duty = NEW.duty ORDER BY x.seq DESC LIMIT 1;
  IF (NEW.event = 'APPOINTED') IS DISTINCT FROM (last.seq IS NULL OR last.event = 'WITHDRAWN')
      OR (NEW.event <> 'APPOINTED' AND (last.user_id <> NEW.user_id OR last.account <> NEW.account))
      OR (NEW.event = 'CONFIRMED' AND last.event <> 'SUSPENDED') OR (NEW.event IN ('CHECKED', 'SUSPENDED') AND last.event = 'SUSPENDED') THEN
    RAISE EXCEPTION 'ROLE_CHANGED: somebody changed this duty at the same moment' USING ERRCODE = 'check_violation'; END IF;
  -- who builds does not check, who checks first does not check second, who checks second does not give the GO (T19, T47, T50)
  IF NEW.event IN ('APPOINTED', 'CONFIRMED') AND EXISTS (SELECT 1 FROM (SELECT DISTINCT ON (x.duty) x.* FROM standing_roles x WHERE x.tenant_id = NEW.tenant_id AND x.duty <> NEW.duty
      ORDER BY x.duty, x.seq DESC) o WHERE o.event <> 'WITHDRAWN' AND (o.user_id = NEW.user_id OR {_same("o.person_name", "NEW.person_name")})
      AND NOT (NEW.duty IN ('first_check', 'release_go') AND o.duty IN ('first_check', 'release_go'))) THEN
    RAISE EXCEPTION 'ROLE_CONFLICT: these two duties belong to two different people' USING ERRCODE = 'check_violation'; END IF;
  RETURN NEW;
END $$;

CREATE FUNCTION ai_release_reviews_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE c ai_release_changes%ROWTYPE; missing text[];
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('bn-ai-release:' || NEW.change_id::text));
  SELECT * INTO c FROM ai_release_changes x WHERE x.change_id = NEW.change_id AND x.tenant_id = NEW.tenant_id;
  IF NOT FOUND OR c.commit_sha <> NEW.commit_sha OR c.package_sha256 <> NEW.package_sha256 THEN
    RAISE EXCEPTION 'AI_RELEASE_OTHER: a review counts for exactly the release it was asked about' USING ERRCODE = 'check_violation'; END IF;
  IF EXISTS (SELECT 1 FROM unnest(c.makers) m WHERE lower(btrim(m)) IN (lower(NEW.identity), lower(NEW.role_id)) OR lower(m) LIKE 'agent:' || lower(NEW.role_id) || '@%') THEN
    RAISE EXCEPTION 'AI_SELF_APPROVAL: whoever worked on a release does not review it' USING ERRCODE = 'check_violation'; END IF;
  IF EXISTS (SELECT 1 FROM ai_release_reviews v WHERE v.tenant_id = NEW.tenant_id AND v.commit_sha = NEW.commit_sha AND v.package_sha256 = NEW.package_sha256 AND v.role <> NEW.role
      AND (v.role_id = NEW.role_id OR v.identity = NEW.identity)) THEN
    RAISE EXCEPTION 'AI_SELF_APPROVAL: each of the three looks comes from another agent' USING ERRCODE = 'check_violation'; END IF;
  -- asking again does not undo an answer
  IF EXISTS (SELECT 1 FROM ai_release_reviews v WHERE v.tenant_id = NEW.tenant_id AND v.commit_sha = NEW.commit_sha AND v.package_sha256 = NEW.package_sha256 AND v.role = NEW.role
      AND v.answered AND v.synthetic = NEW.synthetic AND (v.verdict <> 'pass' OR v.valid_until > clock_timestamp())) THEN
    RAISE EXCEPTION 'AI_RELEASE_ANSWERED: this agent already said what it found about this release' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.verdict = 'pass' THEN
    IF jsonb_array_length(NEW.evidence) = 0 THEN
      RAISE EXCEPTION 'AI_NO_EVIDENCE: a yes that names no evidence counts as missing' USING ERRCODE = 'check_violation'; END IF;
    SELECT array_agg(r) INTO missing FROM unnest(ai_required_checks(NEW.role)) r
     WHERE NOT EXISTS (SELECT 1 FROM jsonb_array_elements(NEW.checks) k WHERE k->>'id' = r AND k->>'state' = 'pass');
    IF missing IS NOT NULL OR EXISTS (SELECT 1 FROM jsonb_array_elements(NEW.checks) k WHERE k->>'state' IS DISTINCT FROM 'pass')
        OR EXISTS (SELECT 1 FROM jsonb_array_elements(c.checks) k WHERE k->>'result' IS DISTINCT FROM 'success') OR jsonb_array_length(c.checks) = 0 THEN
      RAISE EXCEPTION 'AI_CHECK_MISSING: no agent passes a fixed check that failed or did not run' USING ERRCODE = 'check_violation'; END IF;
  END IF;
  RETURN NEW;
END $$;

-- a program is named for no check of a release and decides none (T19, T47)
CREATE FUNCTION release_people_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  IF lower(btrim(NEW.qa)) ~ {WORKLOAD} OR lower(btrim(NEW.human)) ~ {WORKLOAD} THEN
    RAISE EXCEPTION 'AI_DECIDES_NO_GATE: the two checks of a release belong to people' USING ERRCODE = 'check_violation'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER release_people_guard BEFORE INSERT ON release_records FOR EACH ROW EXECUTE FUNCTION release_people_guard();
REVOKE ALL ON FUNCTION release_people_guard() FROM PUBLIC;
CREATE FUNCTION release_decider_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
BEGIN
  IF lower(btrim(NEW.decided_by)) ~ {WORKLOAD} THEN
    RAISE EXCEPTION 'AI_DECIDES_NO_GATE: only a person decides a check of a release' USING ERRCODE = 'check_violation'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER release_decider_guard BEFORE INSERT ON release_decisions FOR EACH ROW EXECUTE FUNCTION release_decider_guard();
REVOKE ALL ON FUNCTION release_decider_guard() FROM PUBLIC;

CREATE FUNCTION compliance_policy_events_guard() RETURNS trigger LANGUAGE plpgsql {SAFE} AS $$
DECLARE p compliance_policies%ROWTYPE; last text;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('bn-policy:' || NEW.policy_id::text));
  SELECT * INTO p FROM compliance_policies x WHERE x.policy_id = NEW.policy_id AND x.tenant_id = NEW.tenant_id;
  IF NOT FOUND OR p.policy_sha256 <> NEW.policy_sha256 OR p.for_tenant IS DISTINCT FROM NEW.for_tenant THEN
    RAISE EXCEPTION 'POLICY_OTHER_TEXT: the decision is not about exactly this version' USING ERRCODE = 'check_violation'; END IF;
  IF NEW.event = 'approved' AND p.category = 'financial' AND lower(p.actor_id) = lower(NEW.actor_id) THEN
    RAISE EXCEPTION 'POLICY_SAME_PERSON: whoever wrote a financial version does not approve it' USING ERRCODE = 'check_violation'; END IF;
  SELECT x.event INTO last FROM compliance_policy_events x WHERE x.policy_id = NEW.policy_id ORDER BY x.seq DESC LIMIT 1;
  IF (NEW.event = 'ended') IS DISTINCT FROM (last IS NOT DISTINCT FROM 'approved') OR last IN ('refused', 'ended') THEN
    RAISE EXCEPTION 'POLICY_NOT_OPEN: this version was decided already, or there is nothing to end' USING ERRCODE = 'check_violation'; END IF;
  RETURN NEW;
END $$;
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def _amendments() -> None:
    op.execute(AMENDMENTS)
    op.execute(f"CREATE TRIGGER {A}_guard BEFORE INSERT ON {A} FOR EACH ROW EXECUTE FUNCTION {A}_guard()")
    op.execute(f"CREATE TRIGGER {A}_append_only BEFORE UPDATE OR DELETE ON {A} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE TRIGGER {A}_no_truncate BEFORE TRUNCATE ON {A} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"ALTER TABLE {A} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {A} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {A}_read ON {A} FOR SELECT USING ({MINE})")
    op.execute(f"CREATE POLICY {A}_insert ON {A} FOR INSERT WITH CHECK ({MINE} AND {PLATFORM})")
    # read by amendment_accepted alone, which says yes or no and shows no person
    op.execute(f'CREATE POLICY {A}_installation ON {A} FOR SELECT TO "{OWNER_ROLE}" USING (current_setting(\'app.amendments\', true) = \'on\')')
    op.execute(f"GRANT SELECT, INSERT ON {A} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE {A}_seq_seq TO {APP_ROLE}")
    op.execute(f"REVOKE ALL ON FUNCTION {A}_guard(), amendment_accepted_now(integer), amendment_accepted(integer), amendment_evidence(integer) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION amendment_accepted(integer), amendment_evidence(integer) TO {APP_ROLE}")
    _rules(f"INSERT INTO privacy_rules (table_name, rule, what) VALUES ('{A}', 'KEEP', 'who accepted a change of the specification') ON CONFLICT (table_name) DO NOTHING")


def _amendments_away() -> None:
    op.execute(f"ALTER TABLE {A} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute(f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {A}) THEN RAISE EXCEPTION 'AMENDMENT_PRESENT: 0129 cannot be downgraded while a decision about the"
               " specification is recorded (nothing is deleted)'; END IF; END $$")
    _rules(f"DELETE FROM privacy_rules WHERE table_name = '{A}'")
    op.execute("DROP FUNCTION amendment_accepted(integer), amendment_accepted_now(integer)")
    op.execute(f"DROP TABLE {A}")
    op.execute(f"DROP FUNCTION {A}_guard()")
    op.execute("DROP FUNCTION amendment_evidence(integer)")


def _reviews() -> None:
    op.execute(DDL)
    for t in GUARDED:
        op.execute(f"CREATE TRIGGER {t}_guard BEFORE INSERT ON {t} FOR EACH ROW EXECUTE FUNCTION {t}_guard()")
        op.execute(f"REVOKE ALL ON FUNCTION {t}_guard() FROM PUBLIC")
    for t in TABLES:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_read ON {t} FOR SELECT USING ({SEEN if t.startswith('compliance_') else MINE})")
        op.execute(f"CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK ({MINE}{f' AND {PLATFORM}' if t in OWN else ''})")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
        op.execute(f"GRANT USAGE ON SEQUENCE {t}_seq_seq TO {APP_ROLE}")
    for f in FUNCS:
        op.execute(f"REVOKE ALL ON FUNCTION {f} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {f} TO {APP_ROLE}")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES "
           + ", ".join([f"('{t}', 'ERASE', 'the AI review of the pieces of a client')" for t in CLIENT]
                       + [f"('{t}', 'KEEP', 'belongs to the platform, not to a client')" for t in OWN]) + " ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT apply_access_scope()")
    op.execute("SELECT privacy_reach()")


def upgrade() -> None:
    _amendments()
    _reviews()


def _reviews_away() -> None:
    for t in TABLES:  # the owner must see every row for the guard
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute("DO $$ BEGIN IF " + " OR ".join(f"EXISTS (SELECT 1 FROM {t})" for t in TABLES)
               + " THEN RAISE EXCEPTION 'AI_GOVERNANCE_PRESENT: 0129 cannot be downgraded while a verdict, a policy or a setting is recorded"
               " (nothing is deleted)'; END IF; END $$")
    _rules("DELETE FROM privacy_rules WHERE table_name IN (" + ", ".join(f"'{t}'" for t in TABLES) + ")")
    for t, f in (("release_records", "release_people_guard"), ("release_decisions", "release_decider_guard")):
        op.execute(f"DROP TRIGGER {f} ON {t}")
        op.execute(f"DROP FUNCTION {f}()")
    op.execute("DROP TABLE standing_roles, ai_release_reviews, ai_release_changes, ai_release_reports, compliance_policy_events, compliance_policies, ai_piece_listenings, ai_routine_releases, ai_verdicts, ai_review_cases, ai_review_settings")
    for t in GUARDED:
        op.execute(f"DROP FUNCTION {t}_guard()")
    for f in reversed(FUNCS):
        op.execute(f"DROP FUNCTION {f}")


def downgrade() -> None:
    _reviews_away()
    _amendments_away()
