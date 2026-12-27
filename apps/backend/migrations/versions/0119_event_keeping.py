"""Mission 45 (T05, PLAN-06; sandbox, pre-T00): how long the events of finished work are kept. Additive. Nothing is seeded: without a
row the events are kept without end.

``event_keeping``        what a platform administrator recorded: a number of days, or none for "without end", who decided it and why.
                         Append-only. The database itself sets from when a row counts: a first or a shorter duration after seven days, so
                         that a mistake can be taken back before anything is gone; a longer one or "without end" at once.
``event_keeping_clear``  the only way such events leave: for the client of the claim, in small parts, under the rule in force, never while
                         the client has a legal hold. It takes the technical trail of work that ended before the limit: steps taken,
                         started, handed over and ended, and the states of picture, sound and film jobs. The run itself with its results
                         stays, and so do decisions, routing, approvals, costs, orders to providers and the audit trail.

``privacy_rules``: KEEP (belongs to the platform). Downgrade: refused while a duration is recorded.

Revision ID: 0119_event_keeping
Revises: 0104_adjacent_property
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0119_event_keeping"
down_revision = "0104_adjacent_property"
branch_labels = None
depends_on = None

_db = load_settings().db
APP_ROLE, OWNER_ROLE = _db.app_role, _db.owner_role
T, F = "event_keeping", "event_keeping_clear(integer)"
MINE = "(tenant_id = current_setting('app.tenant_id', true))"
ADMIN = "(current_setting('app.platform_admin', true) = 'on')"

DDL = f"""
CREATE TABLE {T} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  days integer NULL CHECK (days BETWEEN 90 AND 3650),
  before_days integer NULL,
  effective_from timestamptz NOT NULL,
  person_name text NOT NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
  recorded_by text NOT NULL CHECK (length(recorded_by) BETWEEN 1 AND 200),
  recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

-- the application cannot choose these three: the rule in force before, the moment of the record, and from when it counts
CREATE FUNCTION {T}_from() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE last record; now_days integer;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('{T}'));
  SELECT days, before_days, effective_from INTO last FROM {T} WHERE tenant_id = NEW.tenant_id ORDER BY seq DESC LIMIT 1;
  IF FOUND THEN
    now_days := CASE WHEN last.effective_from <= clock_timestamp() THEN last.days ELSE last.before_days END;
  END IF;
  NEW.recorded_at := clock_timestamp();
  NEW.before_days := now_days;
  NEW.effective_from := NEW.recorded_at + CASE WHEN NEW.days IS NULL OR NEW.days >= now_days THEN interval '0' ELSE interval '7 days' END;
  RETURN NEW;
END $$;
CREATE TRIGGER {T}_from BEFORE INSERT ON {T} FOR EACH ROW EXECUTE FUNCTION {T}_from();
CREATE TRIGGER {T}_append_only BEFORE UPDATE OR DELETE ON {T} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {T}_no_truncate BEFORE TRUNCATE ON {T} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
ALTER TABLE {T} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {T} FORCE ROW LEVEL SECURITY;
CREATE POLICY {T}_read ON {T} FOR SELECT USING ({MINE});
CREATE POLICY {T}_insert ON {T} FOR INSERT WITH CHECK ({MINE} AND {ADMIN});
CREATE POLICY {T}_rule ON {T} FOR SELECT TO "{OWNER_ROLE}" USING (current_setting('app.event_keeping', true) = 'on');
GRANT SELECT, INSERT ON {T} TO {APP_ROLE};
GRANT USAGE ON SEQUENCE {T}_seq_seq TO {APP_ROLE};

CREATE FUNCTION {F.replace("integer", "p_limit integer")} RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE me text := coalesce(current_setting('app.tenant_id', true), ''); last record; keep integer; cut timestamptz; most integer;
  ids uuid[]; n bigint; work bigint := 0; gone bigint := 0; more boolean := false; k text;
  parts text[][] := ARRAY[
    ['brain_execution_events', 'execution_id', 'brain_executions', 'status', 'PREPARED,HELD,DENIED,FAILED,CANCELLED'],
    ['media_job_events', 'job_id', 'media_jobs', 'state', 'SUCCEEDED,FAILED,CANCELLED'],
    ['video_job_events', 'job_id', 'video_jobs', 'state', 'COMPLETED,FAILED,CANCELLED']];
  kinds constant text := ' AND e.kind IN (''step_leased'', ''step_started'', ''step'', ''handoff'', ''transition'', ''memory'')';
BEGIN
  IF me = '' THEN
    RAISE EXCEPTION 'EVENT_KEEPING: no client is named';
  END IF;
  PERFORM set_config('app.event_keeping', 'on', true);
  SELECT days, before_days, effective_from INTO last FROM {T} ORDER BY seq DESC LIMIT 1;
  IF FOUND THEN
    keep := CASE WHEN last.effective_from <= clock_timestamp() THEN last.days ELSE last.before_days END;
  END IF;
  PERFORM set_config('app.event_keeping', '', true);
  IF keep IS NULL THEN
    RETURN jsonb_build_object('state', 'without_end', 'work', 0, 'events', 0, 'more', false);
  END IF;
  IF EXISTS (SELECT 1 FROM legal_holds h WHERE h.tenant_id = me AND h.kind = 'PLACED'
             AND NOT EXISTS (SELECT 1 FROM legal_holds x WHERE x.lifts = h.entry_id)) THEN
    RETURN jsonb_build_object('state', 'legal_hold', 'work', 0, 'events', 0, 'more', false);
  END IF;
  cut := clock_timestamp() - make_interval(days => keep);
  most := least(greatest(coalesce(p_limit, 200), 1), 500);
  PERFORM set_config('lock_timeout', '2s', true);
  FOR i IN 1 .. array_length(parts, 1) LOOP
    k := CASE WHEN i = 1 THEN kinds ELSE '' END;
    EXECUTE format('SELECT array_agg(id) FROM (SELECT w.%2$I AS id FROM %3$I w WHERE w.tenant_id = $1 AND w.%4$I = ANY(string_to_array($2, '',''))'
      ' AND w.updated_at < $3 AND EXISTS (SELECT 1 FROM %1$I e WHERE e.tenant_id = $1 AND e.%2$I = w.%2$I AND e.created_at < $3' || k || ')'
      ' ORDER BY w.updated_at LIMIT $4) s', parts[i][1], parts[i][2], parts[i][3], parts[i][4]) INTO ids USING me, parts[i][5], cut, most;
    CONTINUE WHEN ids IS NULL;
    EXECUTE format('ALTER TABLE %I DISABLE TRIGGER USER', parts[i][1]);
    EXECUTE format('DELETE FROM %1$I e WHERE e.tenant_id = $1 AND e.%2$I = ANY($2) AND e.created_at < $3' || k, parts[i][1], parts[i][2])
      USING me, ids, cut;
    GET DIAGNOSTICS n = ROW_COUNT;
    EXECUTE format('ALTER TABLE %I ENABLE TRIGGER USER', parts[i][1]);
    work := work + cardinality(ids);
    gone := gone + n;
    more := more OR cardinality(ids) = most;
  END LOOP;
  RETURN jsonb_build_object('state', 'cleared', 'days', keep, 'before', cut, 'work', work, 'events', gone, 'more', more);
EXCEPTION WHEN lock_not_available THEN  -- somebody writes: nothing was removed, the next pass tries again
  RETURN jsonb_build_object('state', 'busy', 'work', 0, 'events', 0, 'more', true);
END $$;
REVOKE ALL ON FUNCTION {F} FROM PUBLIC;
GRANT EXECUTE ON FUNCTION {F} TO {APP_ROLE};
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: only a migration writes there, and the owner is bound again at once (as 0081)."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    _rules(f"INSERT INTO privacy_rules (table_name, rule, what) VALUES ('{T}', 'KEEP', 'belongs to the platform, not to a client')")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {T} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute(f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {T}) THEN RAISE EXCEPTION 'EVENT_KEEPING_PRESENT: 0119 cannot be downgraded while a"
               " duration is recorded (nothing is deleted)'; END IF; END $$")
    _rules(f"DELETE FROM privacy_rules WHERE table_name = '{T}'")
    op.execute(f"DROP FUNCTION {F}")
    op.execute(f"DROP TABLE {T}")
    op.execute(f"DROP FUNCTION {T}_from()")
