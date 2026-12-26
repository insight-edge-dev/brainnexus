"""Mission 45 lane PUBLISHING (PROPOSED, beyond RC4 where it names a level; sandbox, pre-T00): targets and limits per channel and
format, and the meaning of a figure recorded by people. Additive.

* ``channel_format_settings``: one row per change of a channel's format: its level, how many pieces a week are wanted and how many
  may go out on one day of the channel (empty: no limit of its own). The newest row counts; a row is never changed.
* ``registry_entries`` also takes the registry ``metric``: what a figure of a platform counts, approved by a second person like a
  page or a consent.

Downgrade: refused while a setting or a definition is recorded (a limit would silently disappear).

Revision ID: 0084_channel_settings
Revises: 0073_edited_piece_credits
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0084_channel_settings"
down_revision = "0073_edited_piece_credits"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
OWN = "tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)"
OLD = "'consent','destination','link_rule','callback_source','journey'"

SETTINGS = """
CREATE TABLE channel_format_settings (
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  account_id text NOT NULL REFERENCES social_accounts(account_id),
  format text NOT NULL CHECK (format ~ '^[a-z][a-z0-9_]{1,59}$'),
  version integer NOT NULL CHECK (version >= 1),
  level text NOT NULL CHECK (level IN ('main', 'regular', 'occasional')),
  weekly_target integer NULL CHECK (weekly_target BETWEEN 0 AND 200),
  per_day integer NULL CHECK (per_day BETWEEN 0 AND 100),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  changed_by text NOT NULL CHECK (length(changed_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (tenant_id, account_id, format, version)
);
CREATE TRIGGER channel_format_settings_append_only BEFORE UPDATE OR DELETE ON channel_format_settings
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER channel_format_settings_no_truncate BEFORE TRUNCATE ON channel_format_settings
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER channel_format_settings_brand_of_tenant BEFORE INSERT ON channel_format_settings
  FOR EACH ROW EXECUTE FUNCTION m41ld_brand_of_tenant();
"""


def _registries(kinds: str) -> None:
    op.execute("ALTER TABLE registry_entries DROP CONSTRAINT registry_entries_registry_check")
    op.execute(f"ALTER TABLE registry_entries ADD CONSTRAINT registry_entries_registry_check CHECK (registry IN ({kinds}))")


def upgrade() -> None:
    _registries(OLD + ",'metric'")
    op.execute(SETTINGS)
    op.execute("ALTER TABLE channel_format_settings ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE channel_format_settings FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY channel_format_settings_brand ON channel_format_settings USING ({OWN}) WITH CHECK ({OWN})")
    op.execute(f"GRANT SELECT, INSERT ON channel_format_settings TO {APP_ROLE}")
    op.execute("DO $$ BEGIN IF to_regprocedure('apply_access_scope()') IS NOT NULL THEN PERFORM apply_access_scope(); END IF; END $$")


def downgrade() -> None:
    for t in ("registry_entries", "channel_format_settings"):  # the owner must see every row for the guard
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute("""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM channel_format_settings) OR EXISTS (SELECT 1 FROM registry_entries WHERE registry = 'metric') THEN
    RAISE EXCEPTION 'CHANNEL_SETTINGS_PRESENT: 0084 cannot be downgraded while a setting or a definition is recorded';
  END IF;
END $$""")
    op.execute("ALTER TABLE registry_entries FORCE ROW LEVEL SECURITY")
    op.execute("DROP TABLE channel_format_settings")
    _registries(OLD)
