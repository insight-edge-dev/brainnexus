"""Mission 44 lane E (beyond RC4; sandbox, pre-T00): the draft-test limit under a lock and two read indexes. Additive.

* ``brain_executions``: a test of a workflow definition carries its client's limit (``objective.test.max_active``). The
  insert takes a transaction lock per client, counts the client's running tests and refuses the one above the limit
  (``TEST_LIMIT``), so two tests that start in the same moment can no longer both pass. Any other row is untouched:
  the trigger does not even fire for it.
* ``brain_executions (tenant_id, created_at)`` and ``brain_execution_events (tenant_id, created_at)`` for steps: the
  brain monitor reads the newest rows of a client across its brands.

Downgrade: drops the trigger, its function and the indexes. No row is changed in either direction.

Revision ID: 0054_learning_and_limits
Revises: 0052_owner_decisions
"""

from alembic import op

revision = "0054_learning_and_limits"
down_revision = "0052_owner_decisions"
branch_labels = None
depends_on = None

FUNCTION = """
CREATE FUNCTION m44_draft_test_limit() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
  most integer := (NEW.objective->'test'->>'max_active')::integer;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('m44-draft-test:' || NEW.tenant_id));
  IF (SELECT count(*) FROM public.brain_executions b WHERE b.tenant_id = NEW.tenant_id AND b.objective ? 'test'
        AND b.status IN ('RECEIVED', 'PLANNED', 'RUNNING')) >= most THEN
    RAISE EXCEPTION 'TEST_LIMIT: % tests of this client are running', most USING ERRCODE = 'P0001';
  END IF;
  RETURN NEW;
END $$;
"""


def upgrade() -> None:
    op.execute(FUNCTION)
    op.execute("CREATE TRIGGER brain_executions_draft_test_limit BEFORE INSERT ON brain_executions FOR EACH ROW"
               " WHEN (jsonb_typeof(NEW.objective->'test'->'max_active') = 'number')"
               " EXECUTE FUNCTION m44_draft_test_limit()")
    op.execute("CREATE INDEX brain_executions_newest_idx ON brain_executions (tenant_id, created_at DESC)")
    op.execute("CREATE INDEX brain_execution_events_steps_idx ON brain_execution_events (tenant_id, created_at)"
               " WHERE kind = 'step'")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS brain_execution_events_steps_idx")
    op.execute("DROP INDEX IF EXISTS brain_executions_newest_idx")
    op.execute("DROP TRIGGER IF EXISTS brain_executions_draft_test_limit ON brain_executions")
    op.execute("DROP FUNCTION IF EXISTS m44_draft_test_limit()")
