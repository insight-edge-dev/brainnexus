"""Mission 45 (T43, V4C24, first part; sandbox, pre-T00): keys with which another system of a client reads its own pieces. Additive.

``interface_keys``: one key per system, of the whole client or of one brand. Only the hash of the key is stored; it always has an end and a
number of requests per minute, and the minute is counted in the row itself, so the limit holds over every process of the application. What a
key may reach never changes; a withdrawn key stays withdrawn.

Downgrade: refused while a key exists.

Revision ID: 0096_interface_keys
Revises: 0098_visit_opt_outs
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0096_interface_keys"
down_revision = "0098_visit_opt_outs"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT = "tenant_id = current_setting('app.tenant_id', true)"

DDL = """
CREATE TABLE interface_keys (
  key_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL REFERENCES brands(brand_id),
  name text NOT NULL CHECK (length(btrim(name)) BETWEEN 3 AND 80),
  secret_sha256 text NOT NULL UNIQUE CHECK (secret_sha256 ~ '^[0-9a-f]{64}$'),
  per_minute integer NOT NULL CHECK (per_minute BETWEEN 1 AND 120),
  expires_at timestamptz NOT NULL,
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 128),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  minute timestamptz NULL,
  used_in_minute integer NOT NULL DEFAULT 0 CHECK (used_in_minute >= 0),
  last_used_at timestamptz NULL,
  revoked_at timestamptz NULL,
  revoked_by text NULL,
  CHECK (expires_at > created_at AND expires_at <= created_at + interval '366 days'),
  CHECK ((revoked_at IS NULL) = (revoked_by IS NULL))
);
CREATE INDEX interface_keys_client ON interface_keys (tenant_id, created_at DESC);
CREATE FUNCTION interface_keys_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF (to_jsonb(NEW) - ARRAY['minute', 'used_in_minute', 'last_used_at', 'revoked_at', 'revoked_by']) IS DISTINCT FROM
     (to_jsonb(OLD) - ARRAY['minute', 'used_in_minute', 'last_used_at', 'revoked_at', 'revoked_by']) THEN
    RAISE EXCEPTION 'what a key may reach never changes; make a new one';
  END IF;
  IF OLD.revoked_at IS NOT NULL THEN
    RAISE EXCEPTION 'a withdrawn key never changes';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER interface_keys_guard BEFORE UPDATE ON interface_keys FOR EACH ROW EXECUTE FUNCTION interface_keys_guard();
ALTER TABLE interface_keys ENABLE ROW LEVEL SECURITY;
ALTER TABLE interface_keys FORCE ROW LEVEL SECURITY;
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    op.execute(f"CREATE POLICY interface_keys_tenant ON interface_keys USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute(f"GRANT SELECT, INSERT, UPDATE (minute, used_in_minute, last_used_at, revoked_at, revoked_by) ON interface_keys TO {APP_ROLE}")
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES ('interface_keys', 'ERASE', 'keys of your other systems')"
           " ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    op.execute("ALTER TABLE interface_keys NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute("DO $$ BEGIN IF EXISTS (SELECT 1 FROM interface_keys) THEN RAISE EXCEPTION 'KEYS_PRESENT: 0096 cannot be downgraded while a"
               " key is recorded (nothing is deleted)'; END IF; END $$")
    _rules("DELETE FROM privacy_rules WHERE table_name = 'interface_keys'")
    op.execute("DROP TABLE interface_keys; DROP FUNCTION interface_keys_guard()")
