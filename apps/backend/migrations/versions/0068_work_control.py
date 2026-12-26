"""Mission 45 (T15, T44, T45 and the per-task part of T03; sandbox, pre-T00): people control the work. Additive.

* ``work_pauses``: a platform administrator stops all clients, one client, one brand, one platform or one provider, with a
  reason, and ends the stop again. One open stop per target; a stop is ended once and never changed or deleted. The
  switches every worker already reads (``kill_switches``) follow it: a SECURITY DEFINER trigger turns the switch off and on
  again, so the application role still only READS that table. ``kill_switches.level`` gains ``brand``.
* ``piece_takeovers``: one piece of content in the hands of one named person. The fence grows with every change of hands and
  never goes back; whoever writes names the fence they saw, so two people (or a person and an old browser tab) never write
  at once. ``piece_control_events`` is its append-only history.
* ``work_assignments``: who looks after an approval, an incident, an alert, a held piece or a task, and until when. One open
  assignment per piece of work; the earlier ones stay.
* ``brand_places``: how many pieces of one brand are made at the same time, as a second person approved it. One number in force
  per brand; it is ended once and never changed.
* ``content_revisions``: the kind ``manual_edit`` (a person's edited version; the earlier version stays).

Downgrade: refused while stops, takeovers, assignments, approved numbers or edited versions exist (nothing is deleted).

Revision ID: 0068_work_control
Revises: 0074_release_records
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0068_work_control"
down_revision = "0074_release_records"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
MINE = "tenant_id = current_setting('app.tenant_id', true)"
ADMIN = "current_setting('app.platform_admin', true) = 'on'"
NO_BRAND = "coalesce(current_setting('app.brand_id', true), '') = ''"
MY_BRAND = "brand_id = current_setting('app.brand_id', true)"
CONTENT = "content_id ~ '^(pr|ar)-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'"
TABLES = ("work_pauses", "piece_takeovers", "piece_control_events", "work_assignments", "brand_places")

DDL = f"""
ALTER TABLE kill_switches DROP CONSTRAINT kill_switches_level_check;
ALTER TABLE kill_switches ADD CONSTRAINT kill_switches_level_check
  CHECK (level IN ('global','tenant','brand','provider','platform','worker'));

CREATE TABLE work_pauses (
  pause_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  level text NOT NULL CHECK (level IN ('global','tenant','brand','platform','provider')),
  key text NOT NULL CHECK (length(key) BETWEEN 1 AND 128),
  brand_id text NULL REFERENCES brands(brand_id),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
  client_message text NULL CHECK (length(btrim(client_message)) BETWEEN 3 AND 300),
  ref text NULL CHECK (length(ref) BETWEEN 1 AND 200),
  paused_by text NOT NULL CHECK (length(paused_by) BETWEEN 1 AND 128),
  paused_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  resumed_by text NULL CHECK (length(resumed_by) BETWEEN 1 AND 128),
  resumed_at timestamptz NULL,
  resume_reason text NULL CHECK (length(btrim(resume_reason)) BETWEEN 5 AND 500),
  CHECK ((level = 'global') = (key = '*')),
  CHECK (level <> 'tenant' OR key = tenant_id),
  CHECK ((level = 'brand') = (brand_id IS NOT NULL)),
  CHECK (level <> 'brand' OR key = brand_id),
  CHECK ((resumed_at IS NULL) = (resumed_by IS NULL) AND (resumed_at IS NULL) = (resume_reason IS NULL))
);
CREATE UNIQUE INDEX work_pauses_one_open ON work_pauses (level, key) WHERE resumed_at IS NULL;
CREATE INDEX work_pauses_recent ON work_pauses (tenant_id, paused_at DESC);

CREATE FUNCTION work_pauses_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.resumed_at IS NOT NULL OR NEW.resumed_at IS NULL THEN
    RAISE EXCEPTION 'a stop is ended once and never changed' USING ERRCODE = '42501';
  END IF;
  IF (NEW.pause_id, NEW.tenant_id, NEW.level, NEW.key, NEW.brand_id, NEW.reason, NEW.client_message, NEW.ref,
      NEW.paused_by, NEW.paused_at) IS DISTINCT FROM
     (OLD.pause_id, OLD.tenant_id, OLD.level, OLD.key, OLD.brand_id, OLD.reason, OLD.client_message, OLD.ref,
      OLD.paused_by, OLD.paused_at) THEN
    RAISE EXCEPTION 'a stop can only be ended' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER work_pauses_guard BEFORE UPDATE ON work_pauses FOR EACH ROW EXECUTE FUNCTION work_pauses_guard();
CREATE TRIGGER work_pauses_no_delete BEFORE DELETE ON work_pauses FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE FUNCTION work_pauses_switch() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
  SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    -- a switch somebody turned off on the server is not ours to turn on again
    IF EXISTS (SELECT 1 FROM public.kill_switches k WHERE k.level = NEW.level AND k.key = NEW.key AND NOT k.enabled) THEN
      RAISE EXCEPTION 'STOPPED_ON_THE_SERVER' USING ERRCODE = '23505';
    END IF;
    INSERT INTO public.kill_switches (level, key, enabled) VALUES (NEW.level, NEW.key, false)
      ON CONFLICT (level, key) DO UPDATE SET enabled = false;
  ELSE
    DELETE FROM public.kill_switches WHERE level = NEW.level AND key = NEW.key;  -- no row: it runs
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER work_pauses_switch AFTER INSERT OR UPDATE ON work_pauses
  FOR EACH ROW EXECUTE FUNCTION work_pauses_switch();

CREATE TABLE piece_takeovers (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  content_id text NOT NULL CHECK ({CONTENT}),
  fence bigint NOT NULL DEFAULT 1 CHECK (fence >= 1),
  active boolean NOT NULL DEFAULT true,
  holder text NOT NULL CHECK (length(holder) BETWEEN 1 AND 128),
  taken_by text NOT NULL CHECK (length(taken_by) BETWEEN 1 AND 128),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  taken_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  production_run_id uuid NULL,
  automation_run_id uuid NULL,
  approval_id uuid NULL,
  disposition text NULL CHECK (disposition IN ('continue', 'review', 'stop')),
  released_by text NULL,
  released_at timestamptz NULL,
  release_note text NULL CHECK (length(release_note) <= 500),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (tenant_id, content_id),
  CHECK (active = (released_at IS NULL)),
  CHECK (active OR (disposition IS NOT NULL AND released_by IS NOT NULL))
);
CREATE INDEX piece_takeovers_run ON piece_takeovers (tenant_id, production_run_id) WHERE active;
CREATE INDEX piece_takeovers_automation_run ON piece_takeovers (tenant_id, automation_run_id) WHERE active;
CREATE INDEX piece_takeovers_approval ON piece_takeovers (tenant_id, approval_id) WHERE active;

CREATE FUNCTION piece_takeovers_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (NEW.tenant_id, NEW.brand_id, NEW.content_id) IS DISTINCT FROM (OLD.tenant_id, OLD.brand_id, OLD.content_id) THEN
    RAISE EXCEPTION 'the identity of a takeover never changes' USING ERRCODE = '42501';
  END IF;
  IF NEW.fence < OLD.fence OR (NEW.fence = OLD.fence AND (NEW.holder <> OLD.holder OR NEW.active <> OLD.active)) THEN
    RAISE EXCEPTION 'every change of hands needs a higher fence' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER piece_takeovers_guard BEFORE UPDATE ON piece_takeovers
  FOR EACH ROW EXECUTE FUNCTION piece_takeovers_guard();
CREATE TRIGGER piece_takeovers_no_delete BEFORE DELETE ON piece_takeovers
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

-- the content list follows who holds a piece (0048)
CREATE TRIGGER piece_takeovers_content_index_run AFTER INSERT OR UPDATE ON piece_takeovers FOR EACH ROW
  WHEN (NEW.automation_run_id IS NULL AND NEW.production_run_id IS NOT NULL)
  EXECUTE FUNCTION content_index_mark('run', 'production_run_id');
CREATE TRIGGER piece_takeovers_content_index_automation AFTER INSERT OR UPDATE ON piece_takeovers FOR EACH ROW
  WHEN (NEW.automation_run_id IS NOT NULL) EXECUTE FUNCTION content_index_mark('automation_run', 'automation_run_id');

CREATE TABLE piece_control_events (
  event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  content_id text NOT NULL CHECK ({CONTENT}),
  fence bigint NOT NULL,
  event text NOT NULL CHECK (event IN ('taken', 'edited', 'reassigned', 'handed_back')),
  actor text NOT NULL CHECK (length(actor) BETWEEN 1 AND 128),
  to_actor text NULL CHECK (length(to_actor) BETWEEN 1 AND 128),
  reason text NULL CHECK (length(reason) <= 500),
  detail jsonb NOT NULL DEFAULT '{{}}'::jsonb,
  at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX piece_control_events_piece ON piece_control_events (tenant_id, content_id, event_id);
CREATE TRIGGER piece_control_events_append_only BEFORE UPDATE OR DELETE ON piece_control_events
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE TABLE work_assignments (
  assignment_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL REFERENCES brands(brand_id),
  kind text NOT NULL CHECK (kind IN ('approval', 'incident', 'alert', 'hold', 'task')),
  ref text NOT NULL CHECK (ref ~ '^[A-Za-z0-9][A-Za-z0-9_.:/-]{{0,159}}$'),
  assignee text NOT NULL CHECK (length(assignee) BETWEEN 1 AND 128),
  due_at timestamptz NULL,
  note text NULL CHECK (length(note) <= 500),
  assigned_by text NOT NULL CHECK (length(assigned_by) BETWEEN 1 AND 128),
  assigned_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  accepted_at timestamptz NULL,
  ended_at timestamptz NULL,
  ended_by text NULL,
  end_reason text NULL CHECK (length(end_reason) <= 500),
  outcome text NULL CHECK (outcome IN ('reassigned', 'done', 'returned')),
  CHECK ((ended_at IS NULL) = (ended_by IS NULL) AND (ended_at IS NULL) = (outcome IS NULL))
);
CREATE UNIQUE INDEX work_assignments_one_open ON work_assignments (tenant_id, kind, ref) WHERE ended_at IS NULL;
CREATE INDEX work_assignments_person ON work_assignments (tenant_id, assignee) WHERE ended_at IS NULL;
CREATE FUNCTION work_assignments_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.ended_at IS NOT NULL OR (NEW.assignment_id, NEW.tenant_id, NEW.brand_id, NEW.kind, NEW.ref, NEW.assignee,
      NEW.due_at, NEW.note, NEW.assigned_by, NEW.assigned_at) IS DISTINCT FROM
     (OLD.assignment_id, OLD.tenant_id, OLD.brand_id, OLD.kind, OLD.ref, OLD.assignee, OLD.due_at, OLD.note,
      OLD.assigned_by, OLD.assigned_at) OR (OLD.accepted_at IS NOT NULL AND NEW.accepted_at IS DISTINCT FROM OLD.accepted_at)
  THEN
    RAISE EXCEPTION 'an assignment is accepted and ended once and never changed otherwise' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER work_assignments_guard BEFORE UPDATE ON work_assignments
  FOR EACH ROW EXECUTE FUNCTION work_assignments_guard();
CREATE TRIGGER work_assignments_no_delete BEFORE DELETE ON work_assignments
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

CREATE TABLE brand_places (
  places_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  places integer NOT NULL CHECK (places BETWEEN 1 AND 64),
  places_before integer NOT NULL CHECK (places_before BETWEEN 1 AND 64),
  execution_id uuid NOT NULL,
  approval_id uuid NOT NULL,
  decided_by text NOT NULL CHECK (length(decided_by) BETWEEN 1 AND 128),
  since timestamptz NOT NULL DEFAULT clock_timestamp(),
  ended_at timestamptz NULL,
  ended_by text NULL CHECK (length(ended_by) BETWEEN 1 AND 128),
  end_reason text NULL CHECK (length(btrim(end_reason)) BETWEEN 5 AND 500),
  UNIQUE (tenant_id, approval_id),
  CHECK ((ended_at IS NULL) = (ended_by IS NULL) AND (ended_at IS NULL) = (end_reason IS NULL))
);
CREATE UNIQUE INDEX brand_places_one_in_force ON brand_places (tenant_id, brand_id) WHERE ended_at IS NULL;
CREATE FUNCTION brand_places_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.ended_at IS NOT NULL OR NEW.ended_at IS NULL OR (NEW.places_id, NEW.tenant_id, NEW.brand_id, NEW.places,
      NEW.places_before, NEW.execution_id, NEW.approval_id, NEW.decided_by, NEW.since) IS DISTINCT FROM (OLD.places_id,
      OLD.tenant_id, OLD.brand_id, OLD.places, OLD.places_before, OLD.execution_id, OLD.approval_id, OLD.decided_by, OLD.since)
  THEN
    RAISE EXCEPTION 'an approved number is ended once and never changed' USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER brand_places_guard BEFORE UPDATE ON brand_places FOR EACH ROW EXECUTE FUNCTION brand_places_guard();
CREATE TRIGGER brand_places_no_delete BEFORE DELETE ON brand_places FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

ALTER TABLE content_revisions DROP CONSTRAINT content_revisions_kind_check;
ALTER TABLE content_revisions ADD CONSTRAINT content_revisions_kind_check
  CHECK (kind IN ('revision_requested', 'regeneration', 'manual_edit'));
ALTER TABLE content_revisions DROP CONSTRAINT content_revisions_check;
ALTER TABLE content_revisions ADD CONSTRAINT content_revisions_check
  CHECK ((kind IN ('regeneration', 'manual_edit')) = (new_run_id IS NOT NULL));
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT"
                   " EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    # a client reads the stops of its own work and those of the whole installation; only an administrator writes one
    op.execute(f"CREATE POLICY work_pauses_read ON work_pauses FOR SELECT USING ({MINE} AND"
               f" (brand_id IS NULL OR {NO_BRAND} OR {MY_BRAND}))")
    op.execute("CREATE POLICY work_pauses_everyone ON work_pauses FOR SELECT"
               " USING (level IN ('global', 'platform', 'provider'))")
    op.execute(f"CREATE POLICY work_pauses_insert ON work_pauses FOR INSERT WITH CHECK ({MINE} AND {ADMIN})")
    op.execute(f"CREATE POLICY work_pauses_end ON work_pauses FOR UPDATE USING ({MINE} AND {ADMIN})"
               f" WITH CHECK ({MINE} AND {ADMIN})")
    op.execute(f"GRANT UPDATE (resumed_by, resumed_at, resume_reason) ON work_pauses TO {APP_ROLE}")
    for t in ("piece_takeovers", "piece_control_events", "brand_places"):
        pred = f"{MINE} AND ({NO_BRAND} OR {MY_BRAND})"
        op.execute(f"CREATE POLICY {t}_brand ON {t} USING ({pred}) WITH CHECK ({pred})")
    op.execute("GRANT UPDATE (fence, active, holder, taken_by, reason, taken_at, production_run_id, automation_run_id,"
               " approval_id, disposition, released_by, released_at, release_note, updated_at)"
               f" ON piece_takeovers TO {APP_ROLE}")
    pred = f"{MINE} AND (brand_id IS NULL OR {NO_BRAND} OR {MY_BRAND})"
    op.execute(f"CREATE POLICY work_assignments_scope ON work_assignments USING ({pred}) WITH CHECK ({pred})")
    op.execute(f"GRANT UPDATE (accepted_at, ended_at, ended_by, end_reason, outcome) ON work_assignments TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (ended_at, ended_by, end_reason) ON brand_places TO {APP_ROLE}")
    op.execute("REVOKE ALL ON FUNCTION work_pauses_switch() FROM PUBLIC")
    # 0067 limits the brands of one person; where it is installed already, its rule goes onto the new tables as well
    op.execute("DO $$ BEGIN IF to_regprocedure('apply_access_scope()') IS NOT NULL THEN PERFORM apply_access_scope(); END IF;"
               " END $$")


def downgrade() -> None:
    for t in (*TABLES, "content_revisions"):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute("""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM work_pauses) OR EXISTS (SELECT 1 FROM piece_takeovers)
         OR EXISTS (SELECT 1 FROM work_assignments) OR EXISTS (SELECT 1 FROM brand_places)
         OR EXISTS (SELECT 1 FROM content_revisions WHERE kind = 'manual_edit') THEN
        RAISE EXCEPTION 'WORK_CONTROL_RECORDS_PRESENT: 0068 cannot be downgraded while records exist (nothing is deleted)';
      END IF;
    END $$;
    """)
    op.execute("ALTER TABLE content_revisions FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE content_revisions DROP CONSTRAINT content_revisions_check")
    op.execute("ALTER TABLE content_revisions ADD CONSTRAINT content_revisions_check"
               " CHECK ((kind = 'regeneration') = (new_run_id IS NOT NULL))")
    op.execute("ALTER TABLE content_revisions DROP CONSTRAINT content_revisions_kind_check")
    op.execute("ALTER TABLE content_revisions ADD CONSTRAINT content_revisions_kind_check"
               " CHECK (kind IN ('revision_requested', 'regeneration'))")
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE {t}")
    for f in ("brand_places_guard", "work_assignments_guard", "piece_takeovers_guard", "work_pauses_switch", "work_pauses_guard"):
        op.execute(f"DROP FUNCTION {f}()")
    op.execute("DELETE FROM kill_switches WHERE level = 'brand'")
    op.execute("ALTER TABLE kill_switches DROP CONSTRAINT kill_switches_level_check")
    op.execute("ALTER TABLE kill_switches ADD CONSTRAINT kill_switches_level_check"
               " CHECK (level IN ('global','tenant','provider','platform','worker'))")
