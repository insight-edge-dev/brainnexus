"""Mission 38 lane E (2026-12-22): multi-client SaaS maturity (sandbox, pre-T00; PROPOSED beyond RC4).

* ``client_team_members``  the client's own team roster: (tenant, actor_id) -> display name, roles from a closed
                           allowlist of client roles (never ``platform_admin``), optional brand, ``active|disabled``,
                           version. The roster can only **narrow** an authenticated OIDC session (roles intersected,
                           brand pinned, disabled refused; ``core.team.overlay``); it never grants anything the
                           server-side ``tenant_memberships`` row does not already hold.
* ``client_notifications`` in-app notification records (no email/SMS): kind, severity ``info|warning|critical``,
                           title, detail, subject, optional brand, ``dedup_key`` (UNIQUE per tenant), read state.
                           Only ``read_at``/``read_by`` may change, once (trigger).
* ``social_accounts.status`` gains ``suspended`` (temporary, reversible account suspension).
* ``automation_runs`` triggers write notifications for runs that end ``failed`` / ``held`` and for budget alerts
  when month-to-date reserved ceilings cross 80 % / 100 % of the client's spending limit (deduplicated per month).
  The triggers run as the invoking role under the same forced RLS (no SECURITY DEFINER, no bypass).

Forced RLS with the tenant predicate on both new tables. No cross-tenant policy is added.
Downgrade: drops the new tables/triggers/functions; accounts in ``suspended`` become ``disabled`` before the
original status CHECK is restored (the only data change, needed to keep the constraint valid).

Revision ID: 0027_client_maturity
Revises: 0025_media_jobs (re-chained centrally: 0023 -> 0029 -> 0024 -> 0030 -> 0025 -> 0027)
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0027_client_maturity"
down_revision = "0025_media_jobs"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
TEAM_ROLES = ("'tenant_admin','brand_editor','publisher','sandbox_reviewer','sandbox_approver','viewer',"
              "'billing_approver','client_viewer'")

DDL = rf"""
CREATE TABLE client_team_members (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  actor_id text NOT NULL CHECK (actor_id ~ '^[A-Za-z0-9_.:-]{{1,128}}$'),
  display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 200),
  roles text[] NOT NULL CHECK (cardinality(roles) BETWEEN 1 AND 8 AND roles <@ ARRAY[{TEAM_ROLES}]::text[]),
  brand_id text NULL REFERENCES brands(brand_id),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
  version integer NOT NULL DEFAULT 0 CHECK (version >= 0),
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 128),
  updated_by text NOT NULL CHECK (length(updated_by) BETWEEN 1 AND 128),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, actor_id),
  CHECK (NOT ('client_viewer' = ANY(roles)) OR cardinality(roles) = 1),
  CHECK (NOT ('tenant_admin' = ANY(roles)) OR brand_id IS NULL),
  CHECK (NOT ('tenant_admin' = ANY(roles) AND roles && ARRAY['sandbox_approver','billing_approver']::text[]))
);

CREATE FUNCTION client_team_members_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.tenant_id <> OLD.tenant_id OR NEW.actor_id <> OLD.actor_id OR NEW.created_by <> OLD.created_by
     OR NEW.created_at <> OLD.created_at THEN
    RAISE EXCEPTION 'team member identity is immutable';
  END IF;
  IF NEW.version <> OLD.version + 1 THEN
    RAISE EXCEPTION 'team member version must increase by one';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER client_team_members_guard BEFORE UPDATE ON client_team_members
  FOR EACH ROW EXECUTE FUNCTION client_team_members_guard();

CREATE TABLE client_notifications (
  notification_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL,
  kind text NOT NULL CHECK (kind ~ '^[a-z][a-z0-9_.]{{2,63}}$'),
  severity text NOT NULL CHECK (severity IN ('info','warning','critical')),
  title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
  detail text NOT NULL DEFAULT '' CHECK (length(detail) <= 2000),
  subject_type text NULL CHECK (subject_type IS NULL OR subject_type ~ '^[a-z][a-z0-9_]{{1,39}}$'),
  subject_id text NULL CHECK (subject_id IS NULL OR length(subject_id) BETWEEN 1 AND 200),
  dedup_key text NULL CHECK (dedup_key IS NULL OR length(dedup_key) BETWEEN 3 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  read_at timestamptz NULL,
  read_by text NULL CHECK (read_by IS NULL OR length(read_by) BETWEEN 1 AND 128),
  CHECK ((read_at IS NULL) = (read_by IS NULL)),
  UNIQUE (tenant_id, dedup_key)
);
CREATE INDEX client_notifications_feed ON client_notifications (tenant_id, created_at DESC);

CREATE FUNCTION client_notifications_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF ROW(NEW.notification_id, NEW.tenant_id, NEW.brand_id, NEW.kind, NEW.severity, NEW.title, NEW.detail,
         NEW.subject_type, NEW.subject_id, NEW.dedup_key, NEW.created_at)
     IS DISTINCT FROM
     ROW(OLD.notification_id, OLD.tenant_id, OLD.brand_id, OLD.kind, OLD.severity, OLD.title, OLD.detail,
         OLD.subject_type, OLD.subject_id, OLD.dedup_key, OLD.created_at) THEN
    RAISE EXCEPTION 'notification content is immutable';
  END IF;
  IF OLD.read_at IS NOT NULL THEN
    RAISE EXCEPTION 'a read notification is immutable';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER client_notifications_guard BEFORE UPDATE ON client_notifications
  FOR EACH ROW EXECUTE FUNCTION client_notifications_guard();
CREATE TRIGGER client_notifications_no_delete BEFORE DELETE ON client_notifications
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER client_notifications_no_truncate BEFORE TRUNCATE ON client_notifications
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

ALTER TABLE social_accounts DROP CONSTRAINT social_accounts_status_check;
ALTER TABLE social_accounts ADD CONSTRAINT social_accounts_status_check
  CHECK (status IN ('draft','pending_authorization','connected_synthetic','suspended','disabled','archived'));

CREATE FUNCTION automation_runs_notify() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  lim bigint; reserved bigint; pct bigint; th integer; mon text;
BEGIN
  IF NEW.status IN ('failed','held') AND (TG_OP = 'INSERT' OR OLD.status IS DISTINCT FROM NEW.status) THEN
    INSERT INTO client_notifications (notification_id, tenant_id, brand_id, kind, severity, title, detail,
                                      subject_type, subject_id, dedup_key)
    VALUES (gen_random_uuid(), NEW.tenant_id, NEW.brand_id,
            CASE WHEN NEW.status = 'failed' THEN 'automation.run_failed' ELSE 'automation.run_held' END,
            CASE WHEN NEW.status = 'failed' THEN 'critical' ELSE 'warning' END,
            CASE WHEN NEW.status = 'failed' THEN 'Automation run failed' ELSE 'Automation run held for review' END,
            'attempt ' || NEW.attempt || coalesce(', error ' || left(NEW.error_code, 80), ''),
            'automation_run', NEW.run_id::text, 'run:' || NEW.run_id::text || ':' || NEW.status)
    ON CONFLICT (tenant_id, dedup_key) DO NOTHING;
  END IF;
  IF TG_OP = 'INSERT' AND coalesce(NEW.estimated_cost_microcredits, 0) > 0 THEN
    SELECT spend_limit_microcredits INTO lim FROM client_entitlements WHERE tenant_id = NEW.tenant_id;
    IF lim IS NOT NULL AND lim > 0 THEN
      SELECT coalesce(sum(estimated_cost_microcredits), 0) INTO reserved FROM automation_runs
       WHERE tenant_id = NEW.tenant_id AND status NOT IN ('cancelled','skipped')
         AND created_at >= date_trunc('month', NEW.created_at)
         AND created_at < date_trunc('month', NEW.created_at) + interval '1 month';
      pct := reserved * 100 / lim;
      mon := to_char(NEW.created_at AT TIME ZONE 'UTC', 'YYYY-MM');
      FOREACH th IN ARRAY ARRAY[80, 100] LOOP
        IF pct >= th THEN
          INSERT INTO client_notifications (notification_id, tenant_id, brand_id, kind, severity, title, detail,
                                            subject_type, subject_id, dedup_key)
          VALUES (gen_random_uuid(), NEW.tenant_id, NULL, 'budget.threshold',
                  CASE WHEN th >= 100 THEN 'critical' ELSE 'warning' END,
                  'Reserved spend reached ' || th || '% of the monthly limit',
                  'month ' || mon || ': reserved ceilings ' || pct || '% of the spending limit (estimates, not prices)',
                  'client', NEW.tenant_id, 'budget:' || mon || ':' || th)
          ON CONFLICT (tenant_id, dedup_key) DO NOTHING;
        END IF;
      END LOOP;
    END IF;
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER automation_runs_notify AFTER INSERT OR UPDATE OF status ON automation_runs
  FOR EACH ROW EXECUTE FUNCTION automation_runs_notify();
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in ("client_team_members", "client_notifications"):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
    op.execute(f"GRANT SELECT, INSERT ON client_team_members TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (display_name, roles, brand_id, status, version, updated_by, updated_at)"
               f" ON client_team_members TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON client_notifications TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (read_at, read_by) ON client_notifications TO {APP_ROLE}")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS automation_runs_notify ON automation_runs")
    op.execute("DROP FUNCTION IF EXISTS automation_runs_notify()")
    # Forced RLS applies to the owner too: lift FORCE only for this one data fix, then restore it.
    op.execute("ALTER TABLE social_accounts NO FORCE ROW LEVEL SECURITY")
    op.execute("UPDATE social_accounts SET status = 'disabled' WHERE status = 'suspended'")
    op.execute("ALTER TABLE social_accounts FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE social_accounts DROP CONSTRAINT IF EXISTS social_accounts_status_check")
    op.execute("ALTER TABLE social_accounts ADD CONSTRAINT social_accounts_status_check CHECK (status IN"
               " ('draft','pending_authorization','connected_synthetic','disabled','archived'))")
    op.execute("DROP TABLE IF EXISTS client_notifications")
    op.execute("DROP FUNCTION IF EXISTS client_notifications_guard()")
    op.execute("DROP TABLE IF EXISTS client_team_members")
    op.execute("DROP FUNCTION IF EXISTS client_team_members_guard()")
