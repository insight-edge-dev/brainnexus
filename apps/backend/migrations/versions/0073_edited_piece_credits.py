"""Mission 45 (task T38; sandbox, pre-T00): the credits of a piece follow the version that a person edited.

A person can take over a finished piece and edit its words (0068). The first version is then closed as rejected and a new one
takes its place. Its reservation is no longer given back at that moment: the edited version stands on it and closes it when it is
approved, rejected or stopped. One piece is paid once, whoever wrote its last words. Only the functions behind the triggers of
0065 change; no table and no row does.

Revision ID: 0073_edited_piece_credits
Revises: 0081_creative_references
"""

from alembic import op

revision = "0073_edited_piece_credits"
down_revision = "0081_creative_references"
branch_labels = None
depends_on = None

# closes the reservation of a piece, and for an edited version those of the versions it replaces
CLOSE = """
CREATE FUNCTION piece_credits_close(p_tenant text, p_execution uuid, p_delivered boolean, p_why text) RETURNS void
  LANGUAGE plpgsql AS $$
DECLARE k text;
BEGIN
  FOR k IN
    WITH RECURSIVE v AS (
      SELECT execution_id, idempotency_key, objective->'manual_edit'->>'source_run_id' AS replaces FROM brain_executions
       WHERE tenant_id = p_tenant AND execution_id = p_execution
      UNION
      SELECT e.execution_id, e.idempotency_key, e.objective->'manual_edit'->>'source_run_id' FROM brain_executions e
        JOIN v ON e.execution_id = CAST(v.replaces AS uuid) WHERE e.tenant_id = p_tenant)
    SELECT idempotency_key FROM v
    UNION ALL
    SELECT a.idempotency_key FROM automation_runs a
      JOIN v ON v.idempotency_key = 'production-b9c' || chr(58) || 'automation' || chr(58) || a.run_id
     WHERE a.tenant_id = p_tenant AND v.execution_id <> p_execution
  LOOP
    PERFORM client_credits_close(p_tenant, 'run:' || k, p_delivered, p_why);
  END LOOP;
END $$;
"""
AFTER = """
CREATE OR REPLACE FUNCTION automation_run_credits() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.status = 'held' AND NEW.error_code = 'PIECE_EDITED' THEN
    RETURN NULL;  -- the edited version goes on with this reservation
  END IF;
  IF NEW.status = 'succeeded' OR (NEW.status = 'held' AND coalesce(NEW.error_code, 'SCHEDULING_HELD') = 'SCHEDULING_HELD') THEN
    PERFORM client_credits_close(NEW.tenant_id, 'run:' || NEW.idempotency_key, true, 'the piece was delivered');
  ELSIF NEW.status IN ('failed', 'cancelled', 'skipped', 'held') THEN
    PERFORM client_credits_close(NEW.tenant_id, 'run:' || NEW.idempotency_key, false,
                                 'not delivered: ' || coalesce(NEW.error_code, NEW.status));
  END IF;
  RETURN NULL;
END $$;
CREATE OR REPLACE FUNCTION production_run_credits() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s text := NEW.result->>'run_status';
BEGIN
  -- a run that ended with holds delivered something only if its piece was approved; one held before that made nothing to use
  IF s = 'COMPLETED_WITH_HOLDS' AND NOT jsonb_path_exists(NEW.result, '$.stages[*] ? (@.key == "approval" && @.status == "PASS")') THEN
    s := 'HELD';
  END IF;
  IF s IN ('COMPLETED', 'COMPLETED_WITH_HOLDS', 'AWAITING_EVIDENCE', 'AWAITING_REVIEW') THEN
    PERFORM piece_credits_close(NEW.tenant_id, NEW.execution_id, true, 'the piece was delivered');
  ELSIF s = 'REJECTED' AND EXISTS (SELECT 1 FROM brain_executions e WHERE e.tenant_id = NEW.tenant_id
      AND e.objective->'manual_edit'->>'source_run_id' = CAST(NEW.execution_id AS text)) THEN
    RETURN NULL;  -- replaced by a version that a person edited: that one goes on with the reservation
  ELSIF s IN ('REJECTED', 'FAILED', 'HELD') OR NEW.status IN ('DENIED', 'FAILED', 'CANCELLED') THEN
    PERFORM piece_credits_close(NEW.tenant_id, NEW.execution_id, false, 'not delivered: ' || coalesce(s, NEW.status));
  END IF;
  RETURN NULL;
END $$;
CREATE OR REPLACE FUNCTION approval_run_credits() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE e uuid;
BEGIN
  SELECT execution_id INTO e FROM brain_executions WHERE tenant_id = NEW.tenant_id AND objective->>'kind' = 'production_run_b9c'
     AND result->'state'->>'approval_id' = CAST(NEW.approval_id AS text) ORDER BY created_at DESC LIMIT 1;
  IF e IS NOT NULL THEN
    PERFORM piece_credits_close(NEW.tenant_id, e, NEW.decision = 'GO',
                                CASE WHEN NEW.decision = 'GO' THEN 'the piece was approved' ELSE 'the piece was rejected' END);
  END IF;
  RETURN NULL;
END $$;
"""
# as 0065 left them
BEFORE = """
CREATE OR REPLACE FUNCTION automation_run_credits() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.status = 'succeeded' OR (NEW.status = 'held' AND coalesce(NEW.error_code, 'SCHEDULING_HELD') = 'SCHEDULING_HELD') THEN
    PERFORM client_credits_close(NEW.tenant_id, 'run:' || NEW.idempotency_key, true, 'the piece was delivered');
  ELSIF NEW.status IN ('failed', 'cancelled', 'skipped', 'held') THEN
    PERFORM client_credits_close(NEW.tenant_id, 'run:' || NEW.idempotency_key, false,
                                 'not delivered: ' || coalesce(NEW.error_code, NEW.status));
  END IF;
  RETURN NULL;
END $$;
CREATE OR REPLACE FUNCTION production_run_credits() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s text := NEW.result->>'run_status';
BEGIN
  -- a run that ended with holds delivered something only if its piece was approved; one held before that made nothing to use
  IF s = 'COMPLETED_WITH_HOLDS' AND NOT jsonb_path_exists(NEW.result, '$.stages[*] ? (@.key == "approval" && @.status == "PASS")') THEN
    s := 'HELD';
  END IF;
  IF s IN ('COMPLETED', 'COMPLETED_WITH_HOLDS', 'AWAITING_EVIDENCE', 'AWAITING_REVIEW') THEN
    PERFORM client_credits_close(NEW.tenant_id, 'run:' || NEW.idempotency_key, true, 'the piece was delivered');
  ELSIF s IN ('REJECTED', 'FAILED', 'HELD') OR NEW.status IN ('DENIED', 'FAILED', 'CANCELLED') THEN
    PERFORM client_credits_close(NEW.tenant_id, 'run:' || NEW.idempotency_key, false,
                                 'not delivered: ' || coalesce(s, NEW.status));
  END IF;
  RETURN NULL;
END $$;
CREATE OR REPLACE FUNCTION approval_run_credits() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE k text;
BEGIN
  SELECT idempotency_key INTO k FROM brain_executions WHERE tenant_id = NEW.tenant_id AND objective->>'kind' = 'production_run_b9c'
     AND result->'state'->>'approval_id' = CAST(NEW.approval_id AS text) ORDER BY created_at DESC LIMIT 1;
  IF k IS NOT NULL THEN
    PERFORM client_credits_close(NEW.tenant_id, 'run:' || k, NEW.decision = 'GO',
                                 CASE WHEN NEW.decision = 'GO' THEN 'the piece was approved' ELSE 'the piece was rejected' END);
  END IF;
  RETURN NULL;
END $$;
"""


def upgrade() -> None:
    op.execute(CLOSE)
    op.execute(AFTER)


def downgrade() -> None:
    op.execute(BEFORE)
    op.execute("DROP FUNCTION piece_credits_close(text, uuid, boolean, text)")
