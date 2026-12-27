"""Mission 45 (TR06-04; sandbox, pre-T00): a prompt version on trial that is clearly worse is held by the system. Rules only.

``prompt_trial_events`` gets two kinds: ``held`` (written by the system alone, with the figures it rests on) and ``resumed`` (a person lets
the trial go on). Everything else about a trial, the final decision too, is written by people alone. A held trial takes no new piece, a
resumed one does. The kinds follow each other in a fixed order, so the rule "each kind once" is replaced by that order.

No stored row changes. Downgrade: refused while a trial was held or resumed.

Revision ID: 0097_trial_hold
Revises: 0094_result_names
"""

from alembic import op

revision = "0097_trial_hold"
down_revision = "0094_result_names"
branch_labels = None
depends_on = None

KINDS = "ALTER TABLE prompt_trial_events DROP CONSTRAINT prompt_trial_events_kind_check, ADD CONSTRAINT prompt_trial_events_kind_check CHECK (kind IN ({0}))"
ONCE = "prompt_trial_events_trial_id_kind_key"

EVENTS_NEW = """
CREATE OR REPLACE FUNCTION prompt_trial_event_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE last text; by_whom text; by_system boolean := NEW.actor_id ~ '^(system|agent|service|workflow):';
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('prompt-trial:' || NEW.trial_id));
  SELECT kind, actor_id INTO last, by_whom FROM prompt_trial_events WHERE trial_id = NEW.trial_id ORDER BY created_at DESC LIMIT 1;
  IF (NEW.kind = 'held') IS DISTINCT FROM by_system THEN
    RAISE EXCEPTION 'the system holds a trial, only a person resumes, stops, proposes or decides' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.kind = 'held' AND (NEW.detail #>> '{result,state}' IS DISTINCT FROM 'worse' OR jsonb_typeof(NEW.detail #> '{new,decided}') IS DISTINCT FROM 'number'
      OR jsonb_typeof(NEW.detail #> '{before,decided}') IS DISTINCT FROM 'number') THEN
    RAISE EXCEPTION 'a hold carries the figures it rests on' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.kind = 'held' AND last IS NOT NULL AND last <> 'resumed' THEN
    RAISE EXCEPTION 'only a running trial is held' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.kind = 'resumed' AND last IS DISTINCT FROM 'held' THEN
    RAISE EXCEPTION 'only a held trial is resumed' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.kind = 'stopped' AND last IS NOT NULL AND last NOT IN ('held', 'resumed') THEN
    RAISE EXCEPTION 'the trial has ended' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.kind = 'proposed' AND last IS DISTINCT FROM 'stopped' THEN
    RAISE EXCEPTION 'a trial is stopped before its result is proposed' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.kind IN ('accepted', 'declined') AND last IS DISTINCT FROM 'proposed' THEN
    RAISE EXCEPTION 'there is no open proposal' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.kind = 'accepted' AND NEW.actor_id = by_whom THEN
    RAISE EXCEPTION 'another person accepts the proposal' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
"""

PIECES = """
CREATE OR REPLACE FUNCTION prompt_trial_piece_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE share integer; place integer;{declare}
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('prompt-trial:' || NEW.trial_id));
  SELECT share_percent INTO share FROM prompt_trials WHERE trial_id = NEW.trial_id;
  place := ('x' || substr(encode(sha256(convert_to(NEW.trial_id || ':' || NEW.piece_id, 'UTF8')), 'hex'), 1, 7))::bit(28)::integer % 100;
  IF share IS NULL OR NEW.arm IS DISTINCT FROM (CASE WHEN place < share THEN 'new' ELSE 'before' END) THEN
    RAISE EXCEPTION 'the group of a piece is worked out, not chosen' USING ERRCODE = 'check_violation';
  END IF;
{ended}
  RETURN NEW;
END $$;
"""
PIECES_NEW = PIECES.format(declare=" last text;", ended="""  SELECT kind INTO last FROM prompt_trial_events WHERE trial_id = NEW.trial_id ORDER BY created_at DESC LIMIT 1;
  IF last = 'held' THEN
    RAISE EXCEPTION 'the trial is held' USING ERRCODE = 'check_violation';
  ELSIF last <> 'resumed' THEN
    RAISE EXCEPTION 'the trial has ended' USING ERRCODE = 'check_violation';
  END IF;""")

# as 0088 made them
EVENTS_OLD = """
CREATE OR REPLACE FUNCTION prompt_trial_event_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE k text[]; by_whom text;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('prompt-trial:' || NEW.trial_id));
  SELECT coalesce(array_agg(kind), '{}') INTO k FROM prompt_trial_events WHERE trial_id = NEW.trial_id;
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
"""
PIECES_OLD = PIECES.format(declare="", ended="""  IF EXISTS (SELECT 1 FROM prompt_trial_events WHERE trial_id = NEW.trial_id) THEN
    RAISE EXCEPTION 'the trial has ended' USING ERRCODE = 'check_violation';
  END IF;""")


def upgrade() -> None:
    op.execute(KINDS.format("'held', 'resumed', 'stopped', 'proposed', 'accepted', 'declined'"))
    op.execute(f"ALTER TABLE prompt_trial_events DROP CONSTRAINT {ONCE}")
    op.execute("CREATE INDEX prompt_trial_events_order ON prompt_trial_events (trial_id, created_at DESC)")
    op.execute(EVENTS_NEW)
    op.execute(PIECES_NEW)


def downgrade() -> None:
    op.execute("ALTER TABLE prompt_trial_events NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM prompt_trial_events WHERE kind IN ('held', 'resumed')) THEN RAISE EXCEPTION 'TRIAL_HOLDS_PRESENT: 0097"
               " cannot be downgraded while a trial was held or resumed (nothing is deleted)'; END IF; END $$")
    op.execute("ALTER TABLE prompt_trial_events FORCE ROW LEVEL SECURITY")
    op.execute(EVENTS_OLD)
    op.execute(PIECES_OLD)
    op.execute("DROP INDEX prompt_trial_events_order")
    op.execute(f"ALTER TABLE prompt_trial_events ADD CONSTRAINT {ONCE} UNIQUE (trial_id, kind)")
    op.execute(KINDS.format("'stopped', 'proposed', 'accepted', 'declined'"))
