"""Mission 45 lane BRAIN (sandbox, pre-T00; PROPOSED beyond RC4). Trials of prompt versions; the calendar and the search words
of a brand. Additive.

* ``prompt_model_tests``: with which exact model name a version was tested. Another model asks for a new test.
* ``prompt_trials``: an approved version is used for a stated share of the pieces of one brand. Never changed.
* ``prompt_trial_events``: stopped, proposed for all pieces, accepted or declined by another person.
* ``prompt_trial_pieces``: which group a piece belongs to, with the version and the model. The database works the group out again
  from the trial and the piece: nobody picks it, and it never changes.
* ``brand_planning_entries``: events over several years, search words, and whether a subject is wanted all year or in a season,
  written by a person with their source; a season may also be worked out from at least twelve months of figures.
* ``brand_planning_decisions``: approved, rejected or withdrawn; approved only by another person.

All tables are append-only. Downgrade: refused while a record exists.

Revision ID: 0088_prompt_trials_and_calendars
Revises: 0089_second_person
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0088_prompt_trials_and_calendars"
down_revision = "0089_second_person"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
BRAND = ("tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)")
TABLES = ("prompt_model_tests", "prompt_trials", "prompt_trial_events", "prompt_trial_pieces", "brand_planning_entries", "brand_planning_decisions")
SCOPE = "tenant_id text NOT NULL REFERENCES tenants(tenant_id),\n  brand_id text NOT NULL REFERENCES brands(brand_id)"
WHO = "text NOT NULL CHECK (length({0}) BETWEEN 1 AND 200)"
NOTE = "note text NOT NULL CHECK (length(btrim(note)) BETWEEN 3 AND 500)"
AT = "timestamptz NOT NULL DEFAULT clock_timestamp()"

DDL = f"""
CREATE TABLE prompt_model_tests (
  test_id uuid PRIMARY KEY,
  {SCOPE},
  execution_id uuid NOT NULL,
  version_id text NOT NULL CHECK (length(version_id) BETWEEN 1 AND 200),
  task_kind text NOT NULL CHECK (task_kind ~ '^[a-z_]{{1,40}}$'),
  model_id text NULL CHECK (length(model_id) BETWEEN 1 AND 200),
  passed boolean NOT NULL,
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(detail) = 'object'),
  tested_by {WHO.format('tested_by')},
  tested_at {AT},
  FOREIGN KEY (execution_id, tenant_id, brand_id) REFERENCES brain_executions (execution_id, tenant_id, brand_id)
);
CREATE INDEX prompt_model_tests_version ON prompt_model_tests (tenant_id, brand_id, execution_id, tested_at DESC);

CREATE TABLE prompt_trials (
  trial_id uuid PRIMARY KEY,
  {SCOPE},
  execution_id uuid NOT NULL UNIQUE,
  role_id text NOT NULL CHECK (role_id ~ '^A[0-9]{{2}}$'),
  capability_id text NOT NULL CHECK (length(capability_id) BETWEEN 2 AND 16),
  version_id text NOT NULL CHECK (length(version_id) BETWEEN 1 AND 200),
  share_percent integer NOT NULL CHECK (share_percent BETWEEN 5 AND 50),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
  created_by {WHO.format('created_by')},
  created_at {AT},
  UNIQUE (trial_id, tenant_id, brand_id),
  FOREIGN KEY (execution_id, tenant_id, brand_id) REFERENCES brain_executions (execution_id, tenant_id, brand_id)
);

CREATE TABLE prompt_trial_events (
  event_id uuid PRIMARY KEY,
  trial_id uuid NOT NULL,
  {SCOPE},
  kind text NOT NULL CHECK (kind IN ('stopped', 'proposed', 'accepted', 'declined')),
  {NOTE},
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb CHECK (jsonb_typeof(detail) = 'object'),
  actor_id {WHO.format('actor_id')},
  created_at {AT},
  UNIQUE (trial_id, kind),
  FOREIGN KEY (trial_id, tenant_id, brand_id) REFERENCES prompt_trials (trial_id, tenant_id, brand_id)
);

CREATE TABLE prompt_trial_pieces (
  trial_id uuid NOT NULL,
  piece_id uuid NOT NULL,
  {SCOPE},
  arm text NOT NULL CHECK (arm IN ('new', 'before')),
  version_id text NOT NULL CHECK (length(version_id) BETWEEN 1 AND 200),
  model_id text NULL CHECK (length(model_id) BETWEEN 1 AND 200),
  assigned_at {AT},
  PRIMARY KEY (trial_id, piece_id),
  FOREIGN KEY (trial_id, tenant_id, brand_id) REFERENCES prompt_trials (trial_id, tenant_id, brand_id)
);

CREATE FUNCTION prompt_trial_event_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE k text[]; by_whom text;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('prompt-trial:' || NEW.trial_id));
  SELECT coalesce(array_agg(kind), '{{}}') INTO k FROM prompt_trial_events WHERE trial_id = NEW.trial_id;
  IF NEW.kind = 'proposed' AND NOT 'stopped' = ANY(k) THEN
    RAISE EXCEPTION 'a trial is stopped before its result is proposed' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.kind IN ('accepted', 'declined') THEN
    IF NOT 'proposed' = ANY(k) OR 'accepted' = ANY(k) OR 'declined' = ANY(k) THEN
      RAISE EXCEPTION 'there is no open proposal' USING ERRCODE = 'check_violation';
    END IF;
    SELECT actor_id INTO by_whom FROM prompt_trial_events WHERE trial_id = NEW.trial_id AND kind = 'proposed';
    IF NEW.kind = 'accepted' AND NEW.actor_id = by_whom THEN
      RAISE EXCEPTION 'another person accepts the proposal' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER prompt_trial_events_rules BEFORE INSERT ON prompt_trial_events FOR EACH ROW EXECUTE FUNCTION prompt_trial_event_rules();

CREATE FUNCTION prompt_trial_piece_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE share integer; place integer;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('prompt-trial:' || NEW.trial_id));
  SELECT share_percent INTO share FROM prompt_trials WHERE trial_id = NEW.trial_id;
  place := ('x' || substr(encode(sha256(convert_to(NEW.trial_id || ':' || NEW.piece_id, 'UTF8')), 'hex'), 1, 7))::bit(28)::integer % 100;
  IF share IS NULL OR NEW.arm IS DISTINCT FROM (CASE WHEN place < share THEN 'new' ELSE 'before' END) THEN
    RAISE EXCEPTION 'the group of a piece is worked out, not chosen' USING ERRCODE = 'check_violation';
  END IF;
  IF EXISTS (SELECT 1 FROM prompt_trial_events WHERE trial_id = NEW.trial_id) THEN
    RAISE EXCEPTION 'the trial has ended' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER prompt_trial_pieces_rules BEFORE INSERT ON prompt_trial_pieces FOR EACH ROW EXECUTE FUNCTION prompt_trial_piece_rules();

CREATE TABLE brand_planning_entries (
  entry_id uuid PRIMARY KEY,
  {SCOPE},
  kind text NOT NULL CHECK (kind IN ('event', 'word', 'season')),
  title text NOT NULL CHECK (length(btrim(title)) BETWEEN 2 AND 120),
  language text NOT NULL CHECK (language ~ '^[a-z]{{2,3}}$'),
  dates jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(dates) = 'array' AND jsonb_array_length(dates) <= 12),
  lead_days integer NULL CHECK (lead_days BETWEEN 0 AND 120),
  all_year boolean NULL,
  from_day text NULL CHECK (from_day ~ '^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'),
  to_day text NULL CHECK (to_day ~ '^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'),
  -- of a search word: what people want with it, and the part of a piece it is meant for
  intent text NULL CHECK (intent IN ('learn', 'compare', 'do', 'find')),
  place text NULL CHECK (place IN ('title', 'description', 'words', 'article', 'tags')),
  source text NOT NULL CHECK (length(btrim(source)) BETWEEN 5 AND 500),
  remark text NULL CHECK (length(remark) <= 500),
  basis text NOT NULL DEFAULT 'person' CHECK (basis IN ('person', 'figures')),
  figures jsonb NULL CHECK (jsonb_typeof(figures) = 'object'),
  created_by {WHO.format('created_by')},
  created_at {AT},
  CHECK ((kind = 'event') = (jsonb_array_length(dates) > 0) AND (kind = 'event') = (lead_days IS NOT NULL)),
  CHECK ((kind = 'season') = (all_year IS NOT NULL) AND (from_day IS NULL) = (to_day IS NULL) AND (from_day IS NOT NULL) = (coalesce(all_year, true) = false)),
  CHECK ((kind = 'word') = (intent IS NOT NULL) AND (kind = 'word') = (place IS NOT NULL)),
  CHECK ((basis = 'figures') = (figures IS NOT NULL) AND (basis = 'person' OR kind = 'season')),
  UNIQUE (entry_id, tenant_id, brand_id)
);
CREATE INDEX brand_planning_entries_brand ON brand_planning_entries (tenant_id, brand_id, kind, created_at DESC);

CREATE TABLE brand_planning_decisions (
  decision_id uuid PRIMARY KEY,
  entry_id uuid NOT NULL,
  {SCOPE},
  decision text NOT NULL CHECK (decision IN ('approved', 'rejected', 'withdrawn')),
  {NOTE},
  actor_id {WHO.format('actor_id')},
  created_at {AT},
  UNIQUE (entry_id, decision),
  FOREIGN KEY (entry_id, tenant_id, brand_id) REFERENCES brand_planning_entries (entry_id, tenant_id, brand_id)
);

CREATE FUNCTION brand_planning_decision_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d text[];
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('planning-entry:' || NEW.entry_id));
  SELECT coalesce(array_agg(decision), '{{}}') INTO d FROM brand_planning_decisions WHERE entry_id = NEW.entry_id;
  IF 'rejected' = ANY(d) OR 'withdrawn' = ANY(d) OR (NEW.decision = 'rejected' AND 'approved' = ANY(d)) THEN
    RAISE EXCEPTION 'this entry was decided already' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.decision = 'approved' AND NEW.actor_id = (SELECT created_by FROM brand_planning_entries WHERE entry_id = NEW.entry_id) THEN
    RAISE EXCEPTION 'another person approves the entry' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER brand_planning_decisions_rules BEFORE INSERT ON brand_planning_decisions FOR EACH ROW EXECUTE FUNCTION brand_planning_decision_rules();
"""
FUNCTIONS = ("prompt_trial_event_rules", "prompt_trial_piece_rules", "brand_planning_decision_rules")


def _rules(sql: str) -> None:
    """``privacy_rules`` has no policy for writing and binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_brand ON {t} USING ({BRAND}) WITH CHECK ({BRAND})")
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES "
           + ", ".join(f"('{t}', 'ERASE', 'how the agents were instructed, and the plans of a brand')" for t in TABLES) + " ON CONFLICT (table_name) DO NOTHING")
    op.execute("DO $$ BEGIN IF to_regprocedure('apply_access_scope()') IS NOT NULL THEN PERFORM apply_access_scope(); END IF; END $$")


def downgrade() -> None:
    for t in TABLES:  # the owner must see every row for the guard
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute("DO $$ BEGIN IF " + " OR ".join(f"EXISTS (SELECT 1 FROM {t})" for t in TABLES)
               + " THEN RAISE EXCEPTION 'BRAIN_RECORDS_PRESENT: 0088 cannot be downgraded while a trial, a test or a plan is recorded'; END IF; END $$")
    _rules("DELETE FROM privacy_rules WHERE table_name IN (" + ", ".join(f"'{t}'" for t in TABLES) + ")")
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE {t}")
    for f in FUNCTIONS:
        op.execute(f"DROP FUNCTION {f}()")
