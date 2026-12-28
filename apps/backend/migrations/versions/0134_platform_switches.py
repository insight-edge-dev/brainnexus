"""Mission 47 (PROPOSED ADR-0087): which platform is open, as versioned records instead of a constant. Additive.

``platform_switches``: a Super Admin opens or closes one platform for the whole installation or for one client, with a reason. Append-only: every
change is a new version that names the person and the time, and the newest version of a place counts. No row means the confirmed scope: what has a
connection is open, everything else is closed. ``publishing.platforms.switches`` reads it at every gate, so the running program obeys at once.

A client reads its own rows and those of the installation (that a platform is closed is no secret; the application leaves out the reason and the
person). Only a transaction of the platform administrator writes. This migration opens and closes nothing: the table starts empty.

Downgrade: refused while a switch is recorded (nothing is deleted).

Revision ID: 0134_platform_switches
Revises: 0127_application_uploads
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0134_platform_switches"
down_revision = "0127_application_uploads"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
T = "platform_switches"
MINE = "tenant_id = current_setting('app.tenant_id', true)"
ADMIN = "current_setting('app.platform_admin', true) = 'on'"

DDL = f"""
CREATE TABLE {T} (
  switch_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  level text NOT NULL CHECK (level IN ('installation', 'client')),
  platform text NOT NULL CHECK (platform ~ '^[a-z][a-z0-9_]{{0,39}}$'),
  version integer NOT NULL CHECK (version >= 1),
  open boolean NOT NULL,
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
  set_by text NOT NULL CHECK (length(set_by) BETWEEN 1 AND 200),
  set_by_user text NULL CHECK (length(set_by_user) BETWEEN 1 AND 200),
  session_id text NULL CHECK (length(session_id) BETWEEN 1 AND 64),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (tenant_id, level, platform, version)
);
-- the installation has one row of versions for each platform, whoever is the operator
CREATE UNIQUE INDEX {T}_installation ON {T} (platform, version) WHERE level = 'installation';
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    op.execute(f"ALTER TABLE {T} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {T} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {T}_read ON {T} FOR SELECT USING ({MINE})")
    op.execute(f"CREATE POLICY {T}_everyone ON {T} FOR SELECT USING (level = 'installation')")
    op.execute(f"CREATE POLICY {T}_insert ON {T} FOR INSERT WITH CHECK ({MINE} AND {ADMIN})")
    op.execute(f"CREATE TRIGGER {T}_append_only BEFORE UPDATE OR DELETE ON {T} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE TRIGGER {T}_no_truncate BEFORE TRUNCATE ON {T} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"GRANT SELECT, INSERT ON {T} TO {APP_ROLE}")
    _rules(f"INSERT INTO privacy_rules (table_name, rule, what) VALUES ('{T}', 'KEEP', 'which platforms were open, and who decided it')"
           " ON CONFLICT (table_name) DO NOTHING")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {T} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute(f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {T}) THEN RAISE EXCEPTION 'PLATFORM_SWITCHES_PRESENT: 0134 cannot be downgraded while a"
               " switch is recorded (nothing is deleted)'; END IF; END $$")
    _rules(f"DELETE FROM privacy_rules WHERE table_name = '{T}'")
    op.execute(f"DROP TABLE {T}")
