"""Mission 45 (TR07-05; sandbox, pre-T00): a role is retired, or its work goes to another role. Additive, append-only.

* ``role_changes``: a platform administrator asks for it, with the reason. One open or valid change for the same role.
* ``role_change_events``: confirmed by another administrator, taken back before that, or put back afterwards, with the reason.

Whether work still depends on the role is counted by the application at the confirmation, over every client. The rows belong to the tenant of
the platform operator. Nothing is seeded: no role is retired by this migration.

Downgrade: refused while a change exists (nothing is deleted).

Revision ID: 0110_role_changes
Revises: 0107_provider_plans
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0110_role_changes"
down_revision = "0107_provider_plans"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
MINE = "tenant_id = current_setting('app.tenant_id', true)"
TABLES = ("role_changes", "role_change_events")
WHY = "text NOT NULL CHECK (length(btrim({0})) BETWEEN 10 AND 1000)"
WHO = "text NOT NULL CHECK (length({0}) BETWEEN 1 AND 200)"

DDL = f"""
CREATE TABLE role_changes (
  change_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  seq bigint GENERATED ALWAYS AS IDENTITY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  role_id text NOT NULL CHECK (role_id ~ '^A[0-9]{{2}}$'),
  successor_id text NULL CHECK (successor_id ~ '^A[0-9]{{2}}$' AND successor_id <> role_id),
  reason {WHY.format('reason')},
  asked_by {WHO.format('asked_by')},
  asked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (change_id, tenant_id)
);
CREATE TABLE role_change_events (
  change_id uuid NOT NULL,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  event text NOT NULL CHECK (event IN ('confirmed', 'taken_back', 'put_back')),
  note {WHY.format('note')},
  program text NOT NULL CHECK (program ~ '^[0-9a-f]{{64}}$'),
  actor_id {WHO.format('actor_id')},
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (change_id, event),
  FOREIGN KEY (change_id, tenant_id) REFERENCES role_changes (change_id, tenant_id)
);

CREATE FUNCTION role_change_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE asked text; seen text[];
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('role-changes'));
  IF TG_TABLE_NAME = 'role_changes' THEN
    IF EXISTS (SELECT 1 FROM role_changes c WHERE c.tenant_id = NEW.tenant_id AND c.role_id = NEW.role_id AND NOT EXISTS (
        SELECT 1 FROM role_change_events e WHERE e.change_id = c.change_id AND e.event IN ('taken_back', 'put_back'))) THEN
      RAISE EXCEPTION 'there is a change for this role already' USING ERRCODE = 'unique_violation';
    END IF;
    RETURN NEW;
  END IF;
  SELECT asked_by INTO asked FROM role_changes WHERE change_id = NEW.change_id;
  SELECT coalesce(array_agg(event), '{{}}') INTO seen FROM role_change_events WHERE change_id = NEW.change_id;
  IF NEW.event = 'confirmed' AND (NEW.actor_id = asked OR seen <> '{{}}') THEN
    RAISE EXCEPTION 'another administrator confirms an open change' USING ERRCODE = 'check_violation';
  ELSIF NEW.event = 'taken_back' AND seen <> '{{}}' THEN
    RAISE EXCEPTION 'only an open change is taken back' USING ERRCODE = 'check_violation';
  ELSIF NEW.event = 'put_back' AND seen <> ARRAY['confirmed'] THEN
    RAISE EXCEPTION 'only a retired role is put back' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
""" + "".join(f"""
CREATE TRIGGER {t}_rules BEFORE INSERT ON {t} FOR EACH ROW EXECUTE FUNCTION role_change_rules();
CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
ALTER TABLE {t} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {t} FORCE ROW LEVEL SECURITY;
CREATE POLICY {t}_read ON {t} FOR SELECT USING ({MINE});
CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK ({MINE} AND current_setting('app.platform_admin', true) = 'on');
GRANT SELECT, INSERT ON {t} TO {APP_ROLE};
""" for t in TABLES)


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES " + ", ".join(
        f"('{t}', 'KEEP', 'belongs to the platform, not to a client')" for t in TABLES) + " ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    op.execute("ALTER TABLE role_changes NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM role_changes) THEN RAISE EXCEPTION"
               " 'ROLE_CHANGES_PRESENT: 0110 cannot be downgraded while such records exist (nothing is deleted)'; END IF; END $$")
    _rules("DELETE FROM privacy_rules WHERE table_name IN ('role_changes', 'role_change_events')")
    op.execute("DROP TABLE role_change_events, role_changes")
    op.execute("DROP FUNCTION role_change_rules()")
