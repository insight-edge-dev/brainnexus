"""Mission 45 (CA44-O01, CA44-O02; sandbox, pre-T00): what happens with a plan is recorded. Additive, append-only.

* ``plan_step_events``: a step of an approved strategy is done, with what shows it, or it was taken up again. The step is named by what it
  says (goal, title, day), so an unchanged step stays done in the next version and one with another day is open again.
* ``priority_questions`` and ``priority_question_ends``: two priorities stand against each other, with the reason; it ends with the decision
  of another person, or the person who asked takes it back. One open question for the same two.
* ``daily_plans``: what stood on the list of a brand on a day, with the conflicts and where they were seen. Kept again only if it changed.
* ``plan_forecasts``: how many pieces a brand expects until a day, from which way of doing the plan and from which measured numbers.

Downgrade: refused while a person has recorded anything here; daily plans the system kept go with their table.

Revision ID: 0101_plan_records
Revises: 0096_interface_keys
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0101_plan_records"
down_revision = "0096_interface_keys"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
BRAND = "coalesce(current_setting('app.brand_id', true), '')"
OWN = f"tenant_id = current_setting('app.tenant_id', true) AND ({BRAND} = '' OR brand_id = {BRAND})"
TABLES = {"plan_step_events": "which step of a plan was done and what shows it", "priority_questions": "which priorities stood against each other",
          "priority_question_ends": "who decided which priority comes first", "daily_plans": "what was to be done on a day",
          "plan_forecasts": "how many pieces were expected"}
WHOSE = """
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),"""

DDL = f"""
CREATE TABLE plan_step_events (
  seq bigserial PRIMARY KEY,{WHOSE}
  strategy_id uuid NOT NULL REFERENCES content_strategies(strategy_id),
  step_ref text NOT NULL CHECK (step_ref ~ '^step:[0-9a-f]{{24}}$'),
  title text NOT NULL,
  goal text NOT NULL,
  due date NOT NULL,
  event text NOT NULL CHECK (event IN ('done', 'reopened')),
  evidence text NOT NULL CHECK (length(btrim(evidence)) BETWEEN 3 AND 1000),
  result double precision NULL CHECK (result >= 0),
  actor_id text NOT NULL,
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (event = 'done' OR result IS NULL)
);
CREATE INDEX plan_step_events_newest ON plan_step_events (tenant_id, brand_id, step_ref, seq DESC);

CREATE TABLE priority_questions (
  question_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),{WHOSE}
  other_brand_id text NOT NULL REFERENCES brands(brand_id),
  first_ref text NOT NULL,
  first_title text NOT NULL,
  second_ref text NOT NULL,
  second_title text NOT NULL,
  question text NOT NULL CHECK (length(btrim(question)) BETWEEN 3 AND 500),
  evidence text NOT NULL CHECK (length(btrim(evidence)) BETWEEN 3 AND 1000),
  opened_by text NOT NULL,
  opened_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (first_ref <> second_ref)
);
CREATE INDEX priority_questions_client ON priority_questions (tenant_id, opened_at DESC);

CREATE TABLE priority_question_ends (
  question_id uuid PRIMARY KEY REFERENCES priority_questions(question_id),{WHOSE}
  outcome text NOT NULL CHECK (outcome IN ('first', 'second', 'both', 'withdrawn')),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 1000),
  decided_by text NOT NULL,
  decided_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE daily_plans (
  plan_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),{WHOSE}
  day date NOT NULL,
  version integer NOT NULL CHECK (version >= 1),
  items jsonb NOT NULL CHECK (jsonb_typeof(items) = 'array'),
  items_sha256 text NOT NULL CHECK (items_sha256 ~ '^[0-9a-f]{{64}}$'),
  kept_by text NOT NULL,
  kept_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, brand_id, day, version)
);

CREATE TABLE plan_forecasts (
  forecast_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),{WHOSE}
  strategy_id uuid NOT NULL REFERENCES content_strategies(strategy_id),
  way text NOT NULL CHECK (way IN ('as_planned', 'as_measured', 'later')),
  pieces integer NOT NULL CHECK (pieces >= 0),
  first_day date NOT NULL,
  last_day date NOT NULL,
  measured jsonb NOT NULL CHECK (jsonb_typeof(measured) = 'object'),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 1000),
  kept_by text NOT NULL,
  kept_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (last_day >= first_day)
);
CREATE INDEX plan_forecasts_brand ON plan_forecasts (tenant_id, brand_id, kept_at DESC);

CREATE FUNCTION plan_record_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE q priority_questions%ROWTYPE; last text;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM brands b WHERE b.brand_id = NEW.brand_id AND b.tenant_id = NEW.tenant_id) THEN
    RAISE EXCEPTION 'a record of a plan belongs to a brand of its own client' USING ERRCODE = 'check_violation';
  END IF;
  IF TG_TABLE_NAME = 'plan_step_events' THEN
    PERFORM pg_advisory_xact_lock(hashtext('plan-step:' || NEW.brand_id || NEW.step_ref));
    IF NOT EXISTS (SELECT 1 FROM content_strategies s WHERE s.strategy_id = NEW.strategy_id AND s.brand_id = NEW.brand_id AND s.status = 'APPROVED') THEN
      RAISE EXCEPTION 'only a step of an approved strategy of this brand is done' USING ERRCODE = 'check_violation';
    END IF;
    SELECT e.event INTO last FROM plan_step_events e WHERE e.brand_id = NEW.brand_id AND e.step_ref = NEW.step_ref ORDER BY e.seq DESC LIMIT 1;
    IF coalesce(last, 'reopened') = NEW.event THEN
      RAISE EXCEPTION 'this is recorded already' USING ERRCODE = 'check_violation';
    END IF;
  ELSIF TG_TABLE_NAME = 'plan_forecasts' THEN
    IF NOT EXISTS (SELECT 1 FROM content_strategies s WHERE s.strategy_id = NEW.strategy_id AND s.brand_id = NEW.brand_id) THEN
      RAISE EXCEPTION 'a forecast belongs to a strategy of its own brand' USING ERRCODE = 'check_violation';
    END IF;
  ELSIF TG_TABLE_NAME = 'priority_questions' THEN
    PERFORM pg_advisory_xact_lock(hashtext('priority-question:' || NEW.tenant_id));
    IF NOT EXISTS (SELECT 1 FROM brands b WHERE b.brand_id = NEW.other_brand_id AND b.tenant_id = NEW.tenant_id) THEN
      RAISE EXCEPTION 'both priorities belong to brands of one client' USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM priority_questions o WHERE o.tenant_id = NEW.tenant_id AND (o.first_ref, o.second_ref) IN
        ((NEW.first_ref, NEW.second_ref), (NEW.second_ref, NEW.first_ref)) AND NOT EXISTS
        (SELECT 1 FROM priority_question_ends e WHERE e.question_id = o.question_id)) THEN
      RAISE EXCEPTION 'there is an open question about these two already' USING ERRCODE = 'check_violation';
    END IF;
  ELSIF TG_TABLE_NAME = 'priority_question_ends' THEN
    SELECT * INTO q FROM priority_questions o WHERE o.question_id = NEW.question_id AND o.brand_id = NEW.brand_id AND o.tenant_id = NEW.tenant_id;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'there is no such question of this brand' USING ERRCODE = 'check_violation';
    END IF;
    IF (NEW.outcome = 'withdrawn') <> (q.opened_by = NEW.decided_by) THEN
      RAISE EXCEPTION 'another person decides, the person who asked can only take the question back' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  RETURN NEW;
END $$;
"""


def _rules(sql: str) -> None:
    """The walls of the rules bind the owner too: lifted for this statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"""
CREATE TRIGGER {t}_rules BEFORE INSERT ON {t} FOR EACH ROW EXECUTE FUNCTION plan_record_rules();
CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {t} FORCE ROW LEVEL SECURITY;
CREATE POLICY {t}_own ON {t} USING ({OWN}) WITH CHECK ({OWN});
GRANT SELECT, INSERT ON {t} TO {APP_ROLE};""")
    op.execute(f"GRANT USAGE ON SEQUENCE plan_step_events_seq_seq TO {APP_ROLE}")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES " + ", ".join(f"('{t}', 'ERASE', '{w}')" for t, w in TABLES.items())
           + " ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    for t in TABLES:  # the owner must see every row for the guard
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM plan_step_events) OR EXISTS (SELECT 1 FROM priority_questions) OR EXISTS (SELECT 1 FROM plan_forecasts)"
               " OR EXISTS (SELECT 1 FROM daily_plans WHERE kept_by NOT LIKE 'system:%') THEN RAISE EXCEPTION 'PLAN_RECORDS_PRESENT: 0101 cannot be"
               " downgraded while a person has recorded something about a plan (nothing is deleted)'; END IF; END $$")
    _rules("DELETE FROM privacy_rules WHERE table_name IN (" + ", ".join(f"'{t}'" for t in TABLES) + ")")
    op.execute("DROP TABLE plan_step_events, priority_question_ends, priority_questions, daily_plans, plan_forecasts; DROP FUNCTION plan_record_rules()")
