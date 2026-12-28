"""Mission 46 (T05, PLAN-06; sandbox, pre-T00): a run that still waits for a person is not finished work. Additive.

``event_keeping_clear`` (0119) took the trail of every held run after the limit. A held run whose approval nobody decided and that no
person ended still asks for a decision, and its page needs the trail: who had a step, how often it was tried, when it stopped. The same
is true for the runs a production started, as long as that production is not over. ``event_keeping_undecided`` says so for one run.

Downgrade: the rule of 0119 again.

Revision ID: 0122_undecided_runs
Revises: 0120_day_digest
"""

from alembic import op

revision = "0122_undecided_runs"
down_revision = "0120_day_digest"
branch_labels = None
depends_on = None

F = "event_keeping_undecided(brain_executions)"
OLD = "' AND w.updated_at < $3 AND EXISTS"
NEW = "' AND w.updated_at < $3' || CASE WHEN i = 1 THEN ' AND NOT event_keeping_undecided(w)' ELSE '' END || ' AND EXISTS"

# the words of a person who ended a production are those of ``workflows.execution_graph`` (PERSON_ENDED_SQL)
DDL = f"""
CREATE FUNCTION {F.replace("(", "(w ")} RETURNS boolean LANGUAGE sql STABLE SET search_path = public, pg_temp AS $$
  SELECT EXISTS (
    SELECT 1 FROM brain_executions r WHERE r.tenant_id = w.tenant_id AND (r.execution_id = w.execution_id
      OR r.objective->>'kind' = 'production_run_b9c' AND CASE WHEN w.correlation_id ~ '^prod-[0-9a-f]{{8}}' THEN r.execution_id BETWEEN
         (substr(w.correlation_id, 6, 8) || '-0000-0000-0000-000000000000')::uuid AND (substr(w.correlation_id, 6, 8) || '-ffff-ffff-ffff-ffffffffffff')::uuid END)
    AND (r.status IN ('RECEIVED', 'PLANNED', 'RUNNING', 'AWAITING_APPROVAL') OR r.status = 'HELD'
      AND NOT coalesce(r.result @? '$.stages[*].reason ? (@ like_regex "^PIECE_(STOPPED|EDITED)")', false)
      AND NOT EXISTS (SELECT 1 FROM approvals a WHERE a.tenant_id = r.tenant_id AND a.decision <> 'PENDING'
                      AND a.approval_id::text IN (r.approval_id::text, r.result->'state'->>'approval_id'))))
$$;
REVOKE ALL ON FUNCTION {F} FROM PUBLIC;
"""


def _swap(old: str, new: str) -> None:
    """The one line of the function of 0119, with everything else, its owner and its rights as they are."""
    op.execute(f"""DO $swap$ DECLARE was text := pg_get_functiondef('event_keeping_clear(integer)'::regprocedure); BEGIN
      IF position($line${old}$line$ IN was) = 0 THEN
        RAISE EXCEPTION 'EVENT_KEEPING: the function is not the one this migration knows';
      END IF;
      EXECUTE replace(was, $line${old}$line$, $line${new}$line$);
    END $swap$""")


def upgrade() -> None:
    op.execute(DDL)
    _swap(OLD, NEW)


def downgrade() -> None:
    _swap(NEW, OLD)
    op.execute(f"DROP FUNCTION {F}")
