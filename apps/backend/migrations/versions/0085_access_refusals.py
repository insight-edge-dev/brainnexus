"""Mission 45 (sandbox, pre-T00; O46): requests the API refused because they went past what a person may reach. Additive.

``access_refusals``  one row per person, client aimed at, sort of refusal and quarter of an hour, with a count: an exact number
                     without one row per request. The rows belong to the platform operator; no client can read them. No address,
                     no content and no key is stored: the pattern of the route only.

A count only grows, and a row is never deleted by the application. ``privacy_rules`` says so: KEEP, it belongs to the platform.
Downgrade: refused while records exist.

Revision ID: 0085_access_refusals
Revises: 0084_channel_settings
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0085_access_refusals"
down_revision = "0084_channel_settings"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
MINE = "(tenant_id = current_setting('app.tenant_id', true))"
T = "access_refusals"

DDL = f"""
CREATE TABLE {T} (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),      -- the platform operator
  person_tenant text NOT NULL CHECK (length(person_tenant) BETWEEN 1 AND 128),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200),
  aimed_client text NOT NULL CHECK (length(aimed_client) <= 128),     -- '' : the request named no client that exists
  sort text NOT NULL CHECK (sort IN ('outside', 'power')),    -- somebody else's data / a right this person does not have
  quarter timestamptz NOT NULL CHECK (extract(epoch FROM quarter)::bigint % 900 = 0),
  refused integer NOT NULL DEFAULT 1 CHECK (refused >= 1),
  last_code text NOT NULL CHECK (last_code ~ '^[A-Z][A-Z0-9_]{{2,79}}$'),
  last_route text NOT NULL CHECK (length(last_route) BETWEEN 1 AND 300),
  first_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  last_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (tenant_id, person_tenant, actor_id, aimed_client, sort, quarter)
);
CREATE INDEX {T}_last ON {T} (tenant_id, quarter DESC);
CREATE FUNCTION {T}_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.refused <= OLD.refused OR NEW.last_at < OLD.last_at THEN RAISE EXCEPTION 'a count of refusals only grows'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER {T}_guard BEFORE UPDATE ON {T} FOR EACH ROW EXECUTE FUNCTION {T}_guard();
CREATE TRIGGER {T}_no_delete BEFORE DELETE ON {T} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {T}_no_truncate BEFORE TRUNCATE ON {T} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: only a migration writes there, and the owner is bound again at once (as 0081)."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    _rules(f"INSERT INTO privacy_rules (table_name, rule, what) VALUES ('{T}', 'KEEP', 'belongs to the platform, not to a client')")
    op.execute(f"ALTER TABLE {T} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {T} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {T}_read ON {T} FOR SELECT USING ({MINE})")
    op.execute(f"CREATE POLICY {T}_insert ON {T} FOR INSERT WITH CHECK ({MINE})")
    op.execute(f"CREATE POLICY {T}_change ON {T} FOR UPDATE USING ({MINE}) WITH CHECK ({MINE})")
    op.execute(f"GRANT SELECT, INSERT ON {T} TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (refused, last_code, last_route, last_at) ON {T} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {T} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute(f"""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM {T}) THEN
    RAISE EXCEPTION 'ACCESS_REFUSALS_PRESENT: 0085 cannot be downgraded while records exist (nothing is deleted)';
  END IF;
END $$""")
    _rules(f"DELETE FROM privacy_rules WHERE table_name = '{T}'")
    op.execute(f"DROP TABLE {T}")
    op.execute(f"DROP FUNCTION {T}_guard()")
