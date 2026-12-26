"""Mission 41 lane H: RC4 governance records (QA501-Q03-03 owner toggles, T15; QA501-Q07-05 challenge/replay and
QA501-Q09-02 self-heal isolation, T18; 2026-12-24; sandbox, pre-T00). Additive.

* ``owner_toggle_events``: append-only owner ON/OFF requests, one per row, per governed scope: the whole client
  (``all``/``*`` with no brand), one brand (``all``/``*`` with the brand), a provider route, a publishing platform or
  an automation (``*`` = every one of that kind), optionally narrowed to one brand. A row is the REQUESTED state
  only: it carries no cap and approves nothing; the effective state is computed from the approval records, the env
  flags and the kill switches (``core.owner_toggles``). ``effects`` is the cancellation evidence an OFF produced in
  the same transaction (cancelled runs and jobs, paused schedules, released reservations). ENABLE + FORCE RLS with
  the tenant predicate, SELECT and INSERT only for the application role, ``forbid_mutation`` triggers (history is
  never rewritten or deleted) and the 0043 brand-of-tenant guard.
* ``learning_proposals`` (0043, Lane D) gains the change-control record of a post-launch mutation or recovery
  proposal: ``base_proposal_id`` (the ACTIVE version it was made against; NULL = the code defaults),
  ``corrects_proposal_id`` (correction lineage: a new proposal that corrects a HELD one), ``origin`` (human | memory
  | self_heal), ``lineage`` (the input references), ``hold``/``held_by``/``held_at`` (HELD: a stale base or a
  poisoned lineage; final) and ``recheck`` (the independent human recheck, bound to the replay digest). The status
  set gains HELD. The guard trigger keeps every 0043 rule and adds: the new identity columns are immutable; HELD is
  reachable from PROPOSED, EVALUATED and APPROVED only and is final; ``hold`` is written only by the transition to
  HELD; ``recheck`` is written only, and always, by EVALUATED -> APPROVED. CHECKs: a self-heal proposal is proposed
  by a ``system:`` actor with no human identity; a ``system:`` actor never approves (new rows; NOT VALID keeps the
  existing ones unchecked); the recheck verifier is never the proposer.
Downgrade: refused while any toggle event, HELD proposal, self-heal proposal or correction exists (nothing is
deleted). Otherwise the table and the new columns are dropped (a recheck record is also in the audit chain) and the
0043 status check and guard function are restored. FORCE RLS binds the owner this migration runs as and no tenant
is set, so FORCE is lifted on the two tables only for that guard query, inside the single migration transaction,
and restored before anything is dropped. Proven by ``tests/test_m41lh_0045_migration.py``.

Revision ID: 0045_rc4_governance
Revises: 0044_creative_production
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0045_rc4_governance"
down_revision = "0044_creative_production"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
OLD_STATUSES = "'PROPOSED', 'EVALUATED', 'APPROVED', 'ACTIVE', 'SUPERSEDED', 'ROLLED_BACK', 'REJECTED'"
NEW_STATUSES = OLD_STATUSES + ", 'HELD'"
NEW_COLUMNS = ("base_proposal_id", "corrects_proposal_id", "origin", "lineage", "hold", "held_by", "held_at",
               "recheck")
NEW_CHECKS = ("learning_proposals_held_check", "learning_proposals_self_heal_check",
              "learning_proposals_no_system_approver_check", "learning_proposals_recheck_verifier_check")

TOGGLES_DDL = r"""
CREATE TABLE owner_toggle_events (
  seq bigserial PRIMARY KEY,
  event_id uuid NOT NULL UNIQUE,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL REFERENCES brands(brand_id),
  scope_kind text NOT NULL CHECK (scope_kind IN ('all', 'provider', 'platform', 'automation')),
  scope_key text NOT NULL CHECK (scope_key ~ '^(\*|[a-z0-9][a-z0-9_.:-]{0,99})$'),
  requested text NOT NULL CHECK (requested IN ('ON', 'OFF')),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200),
  actor_user text NULL CHECK (actor_user IS NULL OR length(actor_user) <= 200),
  actor_human boolean NOT NULL CHECK (actor_human),
  idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 8 AND 200),
  request_sha256 text NOT NULL CHECK (request_sha256 ~ '^[0-9a-f]{64}$'),
  effects jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(effects) = 'object'),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT owner_toggle_events_all_key_check CHECK (scope_kind <> 'all' OR scope_key = '*'),
  CONSTRAINT owner_toggle_events_idem_key UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX owner_toggle_events_scope_idx ON owner_toggle_events (tenant_id, scope_kind, scope_key, seq);
"""

GUARD_0043 = """
CREATE OR REPLACE FUNCTION learning_proposals_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.tenant_id <> OLD.tenant_id OR NEW.scope_level <> OLD.scope_level OR NEW.brand_id IS DISTINCT FROM OLD.brand_id
     OR NEW.node_id IS DISTINCT FROM OLD.node_id OR NEW.kind <> OLD.kind OR NEW.target_key <> OLD.target_key
     OR NEW.version <> OLD.version OR NEW.payload <> OLD.payload OR NEW.payload_sha256 <> OLD.payload_sha256
     OR NEW.proposed_by <> OLD.proposed_by OR NEW.proposed_at <> OLD.proposed_at
     OR NEW.proposed_by_user IS DISTINCT FROM OLD.proposed_by_user THEN
    RAISE EXCEPTION 'a learning proposal version is immutable' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status <> OLD.status AND NOT (
       (OLD.status = 'PROPOSED' AND NEW.status IN ('EVALUATED', 'REJECTED'))
    OR (OLD.status = 'EVALUATED' AND NEW.status IN ('APPROVED', 'REJECTED'))
    OR (OLD.status = 'APPROVED' AND NEW.status IN ('ACTIVE', 'REJECTED'))
    OR (OLD.status = 'ACTIVE' AND NEW.status IN ('SUPERSEDED', 'ROLLED_BACK'))
    OR (OLD.status = 'SUPERSEDED' AND NEW.status = 'ACTIVE')) THEN
    RAISE EXCEPTION 'learning proposal transition % -> % is not allowed', OLD.status, NEW.status
      USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = OLD.status AND OLD.status NOT IN ('EVALUATED') THEN
    RAISE EXCEPTION 'a % learning proposal cannot be changed in place', OLD.status USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$"""

GUARD_0045 = """
CREATE OR REPLACE FUNCTION learning_proposals_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.tenant_id <> OLD.tenant_id OR NEW.scope_level <> OLD.scope_level OR NEW.brand_id IS DISTINCT FROM OLD.brand_id
     OR NEW.node_id IS DISTINCT FROM OLD.node_id OR NEW.kind <> OLD.kind OR NEW.target_key <> OLD.target_key
     OR NEW.version <> OLD.version OR NEW.payload <> OLD.payload OR NEW.payload_sha256 <> OLD.payload_sha256
     OR NEW.proposed_by <> OLD.proposed_by OR NEW.proposed_at <> OLD.proposed_at
     OR NEW.proposed_by_user IS DISTINCT FROM OLD.proposed_by_user
     OR NEW.base_proposal_id IS DISTINCT FROM OLD.base_proposal_id
     OR NEW.corrects_proposal_id IS DISTINCT FROM OLD.corrects_proposal_id
     OR NEW.origin <> OLD.origin OR NEW.lineage <> OLD.lineage THEN
    RAISE EXCEPTION 'a learning proposal version is immutable' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status <> OLD.status AND NOT (
       (OLD.status = 'PROPOSED' AND NEW.status IN ('EVALUATED', 'REJECTED', 'HELD'))
    OR (OLD.status = 'EVALUATED' AND NEW.status IN ('APPROVED', 'REJECTED', 'HELD'))
    OR (OLD.status = 'APPROVED' AND NEW.status IN ('ACTIVE', 'REJECTED', 'HELD'))
    OR (OLD.status = 'ACTIVE' AND NEW.status IN ('SUPERSEDED', 'ROLLED_BACK'))
    OR (OLD.status = 'SUPERSEDED' AND NEW.status = 'ACTIVE')) THEN
    RAISE EXCEPTION 'learning proposal transition % -> % is not allowed', OLD.status, NEW.status
      USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status = OLD.status AND OLD.status NOT IN ('EVALUATED') THEN
    RAISE EXCEPTION 'a % learning proposal cannot be changed in place', OLD.status USING ERRCODE = 'check_violation';
  END IF;
  -- Mission 41 lane H: a hold is written only by the transition to HELD (final); a recheck only, and always, by the
  -- approval (EVALUATED -> APPROVED)
  IF (NEW.hold IS DISTINCT FROM OLD.hold OR NEW.held_by IS DISTINCT FROM OLD.held_by
      OR NEW.held_at IS DISTINCT FROM OLD.held_at) AND NOT (NEW.status = 'HELD' AND OLD.status <> 'HELD') THEN
    RAISE EXCEPTION 'a hold is recorded only by the transition to HELD' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.recheck IS DISTINCT FROM OLD.recheck AND NOT (OLD.status = 'EVALUATED' AND NEW.status = 'APPROVED') THEN
    RAISE EXCEPTION 'a recheck is recorded only by the approval' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.status = 'EVALUATED' AND NEW.status = 'APPROVED' AND NEW.recheck IS NULL THEN
    RAISE EXCEPTION 'an approval needs its independent recheck record' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$"""


def upgrade() -> None:
    # --- owner toggles ------------------------------------------------------------------------------------------
    op.execute(TOGGLES_DDL)
    op.execute("ALTER TABLE owner_toggle_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE owner_toggle_events FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY owner_toggle_events_tenant ON owner_toggle_events USING ({TENANT_PRED})"
               f" WITH CHECK ({TENANT_PRED})")
    op.execute("CREATE TRIGGER owner_toggle_events_append_only BEFORE UPDATE OR DELETE ON owner_toggle_events"
               " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute("CREATE TRIGGER owner_toggle_events_no_truncate BEFORE TRUNCATE ON owner_toggle_events"
               " FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
    op.execute("CREATE TRIGGER owner_toggle_events_brand_of_tenant BEFORE INSERT ON owner_toggle_events"
               " FOR EACH ROW EXECUTE FUNCTION m41ld_brand_of_tenant()")
    op.execute(f"GRANT SELECT, INSERT ON owner_toggle_events TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE owner_toggle_events_seq_seq TO {APP_ROLE}")

    # --- change control on Learning Center versions ---------------------------------------------------------------
    op.execute("""
ALTER TABLE learning_proposals
  ADD COLUMN base_proposal_id uuid NULL REFERENCES learning_proposals(proposal_id),
  ADD COLUMN corrects_proposal_id uuid NULL REFERENCES learning_proposals(proposal_id),
  ADD COLUMN origin text NOT NULL DEFAULT 'human' CHECK (origin IN ('human', 'memory', 'self_heal')),
  ADD COLUMN lineage jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(lineage) = 'array'),
  ADD COLUMN hold jsonb NULL CHECK (hold IS NULL OR jsonb_typeof(hold) = 'object'),
  ADD COLUMN held_by text NULL CHECK (held_by IS NULL OR length(held_by) BETWEEN 1 AND 200),
  ADD COLUMN held_at timestamptz NULL,
  ADD COLUMN recheck jsonb NULL CHECK (recheck IS NULL OR jsonb_typeof(recheck) = 'object')""")
    op.execute("ALTER TABLE learning_proposals DROP CONSTRAINT learning_proposals_status_check")
    op.execute(f"ALTER TABLE learning_proposals ADD CONSTRAINT learning_proposals_status_check"
               f" CHECK (status IN ({NEW_STATUSES}))")
    op.execute("ALTER TABLE learning_proposals ADD CONSTRAINT learning_proposals_held_check"
               " CHECK (status <> 'HELD' OR (hold IS NOT NULL AND held_by IS NOT NULL AND held_at IS NOT NULL))")
    op.execute("ALTER TABLE learning_proposals ADD CONSTRAINT learning_proposals_self_heal_check"
               " CHECK (origin <> 'self_heal' OR (proposed_by LIKE 'system:%' AND proposed_by_user IS NULL))")
    op.execute("ALTER TABLE learning_proposals ADD CONSTRAINT learning_proposals_no_system_approver_check"
               " CHECK (approved_by IS NULL OR approved_by NOT LIKE 'system:%') NOT VALID")
    op.execute("ALTER TABLE learning_proposals ADD CONSTRAINT learning_proposals_recheck_verifier_check"
               " CHECK (recheck IS NULL OR (coalesce(recheck->>'verifier', '') <> ''"
               " AND recheck->>'verifier' <> proposed_by))")
    op.execute("CREATE INDEX learning_proposals_corrects_idx ON learning_proposals (corrects_proposal_id)"
               " WHERE corrects_proposal_id IS NOT NULL")
    op.execute(GUARD_0045)


def downgrade() -> None:
    # Forced RLS binds the owner: lift FORCE for the guard query only, in this one transaction, then restore it.
    for t in ("owner_toggle_events", "learning_proposals"):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(r"""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM owner_toggle_events)
         OR EXISTS (SELECT 1 FROM learning_proposals WHERE status = 'HELD' OR origin = 'self_heal'
                    OR corrects_proposal_id IS NOT NULL) THEN
        RAISE EXCEPTION 'RC4_GOVERNANCE_ROWS_PRESENT: 0045 cannot be downgraded while owner toggle events, HELD'
                        ' or self-heal proposals or corrections exist (nothing is deleted)';
      END IF;
    END $$;
    """)
    for t in ("owner_toggle_events", "learning_proposals"):
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute("DROP TABLE owner_toggle_events")
    op.execute(GUARD_0043)
    op.execute("DROP INDEX learning_proposals_corrects_idx")
    for c in NEW_CHECKS:
        op.execute(f"ALTER TABLE learning_proposals DROP CONSTRAINT {c}")
    op.execute("ALTER TABLE learning_proposals DROP CONSTRAINT learning_proposals_status_check")
    op.execute(f"ALTER TABLE learning_proposals ADD CONSTRAINT learning_proposals_status_check"
               f" CHECK (status IN ({OLD_STATUSES}))")
    op.execute("ALTER TABLE learning_proposals " + ", ".join(f"DROP COLUMN {c}" for c in NEW_COLUMNS))
