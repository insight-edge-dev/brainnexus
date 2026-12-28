"""Mission 47 (lane governance, PROPOSED ADR-0080; sandbox, pre-T00): is a part of an amendment of the specification in force? Additive.

``amendment_acceptances``  append-only: the founder's decision about exactly one document (its digest, yes or no for each part), the recorded
                           reviews of L00 and L06 of exactly this decision, one confirmed list of evidence for each part, and a withdrawal.

``amendment_accepted(part)`` is the one answer for the whole installation: the acceptance, or NULL = the specification as it is. It asks each time:
the newest decision says yes to the part, both named people accepted it, a person confirmed a complete list of its evidence, nothing was withdrawn. A
newer decision ends the one before it at once and needs its own reviews and evidence. No setting, environment variable or claim changes the answer.

Downgrade: refused while a record exists (nothing is deleted).

Revision ID: 0129_ai_governance
Revises: 0125_generation_activation
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0129_ai_governance"
down_revision = "0125_generation_activation"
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


def upgrade() -> None:
    _amendments()


def downgrade() -> None:
    _amendments_away()
