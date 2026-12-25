"""How the voices of one brand say a name or an abbreviation (Mission 44, Avatar & Voice Studio; beyond RC4; sandbox, pre-T00).

``voice_pronunciations`` (new, ``media.voice_direction``): an entry is ended, never changed or deleted. Nothing else changes;
the downgrade drops the table.

Revision ID: 0060_voice_pronunciations
Revises: 0058_media_status
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0060_voice_pronunciations"
down_revision = "0058_media_status"  # becomes the 0059 of the WhatsApp release gate when that is merged
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
SAY = "voice_pronunciations"
HERE = "tenant_id = current_setting('app.tenant_id', true) AND brand_id = coalesce(current_setting('app.brand_id', true), '')"
PRONUNCIATIONS = f"""
CREATE TABLE {SAY} (
  pronunciation_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  language text NULL CHECK (language IN ('en', 'hi')),
  written text NOT NULL CHECK (length(written) BETWEEN 2 AND 60 AND written !~ '[0-9]'),
  spoken text NOT NULL CHECK (length(spoken) BETWEEN 1 AND 120 AND spoken !~ '[0-9]'),
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  retired_by text NULL CHECK (length(retired_by) BETWEEN 1 AND 200),
  retired_at timestamptz NULL,
  CHECK ((retired_at IS NULL) = (retired_by IS NULL))
);
CREATE UNIQUE INDEX {SAY}_one ON {SAY} (tenant_id, brand_id, coalesce(language, ''), lower(written)) WHERE retired_at IS NULL;
CREATE TRIGGER {SAY}_no_truncate BEFORE TRUNCATE ON {SAY} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
ALTER TABLE {SAY} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {SAY} FORCE ROW LEVEL SECURITY;
CREATE POLICY {SAY}_read ON {SAY} FOR SELECT USING ({HERE});
CREATE POLICY {SAY}_insert ON {SAY} FOR INSERT WITH CHECK ({HERE} AND retired_at IS NULL);
CREATE POLICY {SAY}_end ON {SAY} FOR UPDATE USING ({HERE} AND retired_at IS NULL) WITH CHECK ({HERE});
GRANT SELECT, INSERT ON {SAY} TO {APP_ROLE};
GRANT UPDATE (retired_by, retired_at) ON {SAY} TO {APP_ROLE};
"""


def upgrade() -> None:
    op.execute(PRONUNCIATIONS)


def downgrade() -> None:
    op.execute(f"DROP TABLE {SAY}")
