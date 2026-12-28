"""Mission 44 lane runtime (beyond RC4; sandbox, pre-T00). Additive.

* ``brain_execution_events.kind`` also accepts ``step_started``: steps of one run may now run at the same time, so the
  start of each step is recorded, not derived from the end of the step before it.
* ``production_runs_to_hand_over(after_s, stale_s, limit)`` (SECURITY DEFINER, pinned ``search_path``): the ids of the
  accepted production runs that wait for a worker, of every client, for the core worker's relay. It returns ids only,
  never content, and reads through an owner-only policy keyed on a function-internal setting (the pattern of 0032
  ``youtube_quota_project_usage``), so the application role itself still sees no row of another client.
* ``content_calendar_entries.language`` (en, hi or not asked for) and ``test_run``: the sandbox test of an unpublished
  workflow draft uses an entry of its own that is in no calendar, takes no slot or topic from the client and can never
  be prepared for publishing.
* ``publication_jobs.destination_ref``: the channel the account was bound to when the job was accepted; compared again
  right before the upload. ``publication_jobs_to_look_up(stale_s, retry_s, tries, limit)`` (as above): ids of the jobs
  whose outcome is unknown, for the publisher worker's receipt lookup.

Downgrade: the earlier list of kinds is enforced again for new rows; stored rows are kept (append-only table). Active test entries are
cancelled first, so they cannot collide with a planned slot or topic.

Revision ID: 0051_parallel_steps
Revises: 0050_benchmark_limits
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0051_parallel_steps"
down_revision = "0050_benchmark_limits"
branch_labels = None
depends_on = None

_DB = load_settings().db
APP_ROLE, OWNER_ROLE = _DB.app_role, _DB.owner_role
KINDS = "'transition','routing','policy','step','handoff','memory','approval'"
ACTIVE = "status NOT IN ('CANCELLED','DISCARDED','REJECTED')"  # as in 0004
CALENDAR = {"calendar_slot_active_uq": "tenant_id, channel_id, planned_date, slot_local",
            "calendar_topic_active_uq": "tenant_id, channel_id, topic_key"}
TABLE, NAME = "brain_execution_events", "brain_execution_events_kind_check"
RELAY = "production_runs_to_hand_over(integer, integer, integer)"

DDL = """
CREATE FUNCTION production_runs_to_hand_over(p_after_s integer, p_stale_s integer, p_limit integer)
  RETURNS TABLE (tenant_id text, brand_id text, execution_id uuid)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  PERFORM set_config('app.production_relay', 'on', true);
  RETURN QUERY SELECT e.tenant_id, e.brand_id, e.execution_id FROM public.brain_executions e
   WHERE e.status IN ('PLANNED', 'RUNNING') AND e.objective->>'kind' = 'production_run_b9c'
     AND e.result->'state' ? 'delegation' AND coalesce(e.result->'waiting_for', 'null'::jsonb) = 'null'::jsonb
     AND e.updated_at < now() - make_interval(secs => CASE e.status WHEN 'PLANNED' THEN greatest(p_after_s, 0)
                                                                     ELSE greatest(p_stale_s, 0) END)
   ORDER BY e.created_at LIMIT least(greatest(coalesce(p_limit, 50), 1), 500);
  PERFORM set_config('app.production_relay', '', true);
END $$;
"""

LOOK_UP = "publication_jobs_to_look_up(integer, integer, integer, integer)"
LOOK_UP_TABLES = ("publication_jobs", "publication_job_events")
DDL_LOOK_UP = """
CREATE FUNCTION publication_jobs_to_look_up(p_stale_s integer, p_retry_s integer, p_tries integer, p_limit integer)
  RETURNS TABLE (tenant_id text, brand_id text, job_id uuid)
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  PERFORM set_config('app.publication_lookup', 'on', true);
  RETURN QUERY SELECT j.tenant_id, j.brand_id, j.job_id FROM public.publication_jobs j
   WHERE (j.state = 'DELIVERING' AND j.updated_at < now() - make_interval(secs => greatest(p_stale_s, 0)))
      OR (j.state = 'RECONCILE_REQUIRED' AND j.updated_at < now() - make_interval(secs => greatest(p_retry_s, 0))
          AND (SELECT count(*) FROM public.publication_job_events e
                WHERE e.job_id = j.job_id AND e.event = 'reconcile_unresolved') < p_tries)
   ORDER BY j.updated_at LIMIT least(greatest(coalesce(p_limit, 50), 1), 500);
  PERFORM set_config('app.publication_lookup', '', true);
END $$;
"""


def upgrade() -> None:
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT {NAME}")
    op.execute(f"ALTER TABLE {TABLE} ADD CONSTRAINT {NAME} CHECK (kind IN ({KINDS},'step_started'))"
               " NOT VALID")  # after a downgrade, rows of a later kind (0066) may be stored; 0066 checks every row again
    op.execute(DDL)
    op.execute(f'CREATE POLICY brain_executions_production_relay ON brain_executions FOR SELECT TO "{OWNER_ROLE}"'
               " USING (current_setting('app.production_relay', true) = 'on')")
    op.execute("CREATE INDEX brain_executions_open_production_idx ON brain_executions (updated_at)"
               " WHERE status IN ('PLANNED', 'RUNNING') AND objective->>'kind' = 'production_run_b9c'")
    op.execute("ALTER TABLE content_calendar_entries ADD COLUMN language text CHECK (language IN ('en','hi')),"
               " ADD COLUMN test_run boolean NOT NULL DEFAULT false,"
               " ADD CONSTRAINT calendar_test_never_scheduled CHECK (NOT test_run OR status <> 'SCHEDULE_PREPARED')")
    for name, cols in CALENDAR.items():
        op.execute(f"DROP INDEX {name}")
        op.execute(f"CREATE UNIQUE INDEX {name} ON content_calendar_entries ({cols}) WHERE {ACTIVE} AND NOT test_run")
    op.execute(f"REVOKE ALL ON FUNCTION {RELAY} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {RELAY} TO {APP_ROLE}")
    op.execute("ALTER TABLE publication_jobs ADD COLUMN destination_ref text"
               " CHECK (destination_ref IS NULL OR length(destination_ref) BETWEEN 1 AND 120)")
    op.execute(f"GRANT UPDATE (destination_ref) ON publication_jobs TO {APP_ROLE}")
    op.execute(DDL_LOOK_UP)
    for t in LOOK_UP_TABLES:
        op.execute(f'CREATE POLICY {t}_lookup ON {t} FOR SELECT TO "{OWNER_ROLE}"'
                   " USING (current_setting('app.publication_lookup', true) = 'on')")
    op.execute("CREATE INDEX publication_jobs_unknown_idx ON publication_jobs (updated_at)"
               " WHERE state IN ('DELIVERING', 'RECONCILE_REQUIRED')")
    op.execute(f"REVOKE ALL ON FUNCTION {LOOK_UP} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {LOOK_UP} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS publication_jobs_unknown_idx")
    for t in LOOK_UP_TABLES:
        op.execute(f"DROP POLICY IF EXISTS {t}_lookup ON {t}")
    op.execute(f"DROP FUNCTION IF EXISTS {LOOK_UP}")
    op.execute("ALTER TABLE publication_jobs DROP COLUMN destination_ref")
    op.execute("ALTER TABLE content_calendar_entries NO FORCE ROW LEVEL SECURITY")  # forced RLS binds the owner
    op.execute(f"UPDATE content_calendar_entries SET status='CANCELLED' WHERE test_run AND {ACTIVE}")
    op.execute("ALTER TABLE content_calendar_entries FORCE ROW LEVEL SECURITY")
    for name, cols in CALENDAR.items():
        op.execute(f"DROP INDEX {name}")
        op.execute(f"CREATE UNIQUE INDEX {name} ON content_calendar_entries ({cols}) WHERE {ACTIVE}")
    op.execute("ALTER TABLE content_calendar_entries DROP CONSTRAINT calendar_test_never_scheduled,"
               " DROP COLUMN test_run, DROP COLUMN language")
    op.execute("DROP INDEX IF EXISTS brain_executions_open_production_idx")
    op.execute("DROP POLICY IF EXISTS brain_executions_production_relay ON brain_executions")
    op.execute(f"DROP FUNCTION IF EXISTS {RELAY}")
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT {NAME}")
    op.execute(f"ALTER TABLE {TABLE} ADD CONSTRAINT {NAME} CHECK (kind IN ({KINDS})) NOT VALID")
