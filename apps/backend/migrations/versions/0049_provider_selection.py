"""Mission 43 (operator OP-11, beyond RC4; sandbox, pre-T00): which provider does which production step. Additive.

``provider_selection_rules``: one selection each, for the platform default (no scope), a client, a brand, an
automation, or the language / content type / length of a piece. Written only by a human platform administrator (the
write policies demand the platform claim); a client's transaction reads the platform's rows and its own, never another
client's. Rows are retired, not deleted. ``provider_selection_versions``: append-only history, written by the database.

A selection authorizes nothing: activation, budget, consent and the provider gateway are unchanged.

Downgrade: refused while any rule exists (nothing is deleted); otherwise both tables are dropped.

Revision ID: 0049_provider_selection
Revises: 0046_media_rights_decisions
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0049_provider_selection"
down_revision = "0046_media_rights_decisions"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
PLATFORM = "current_setting('app.platform_admin', true) = 'on'"
WRITE = f"({PLATFORM} AND (tenant_id IS NULL OR tenant_id = current_setting('app.tenant_id', true)))"
VISIBLE = f"(tenant_id IS NULL OR tenant_id = current_setting('app.tenant_id', true) OR {PLATFORM})"
R, V = "provider_selection_rules", "provider_selection_versions"

DDL = f"""
CREATE TABLE {R} (
  rule_id uuid PRIMARY KEY,
  name text NOT NULL CHECK (name ~ '^[A-Za-z0-9][A-Za-z0-9 ._-]{{0,59}}$'),
  tenant_id text NULL REFERENCES tenants(tenant_id),
  brand_id text NULL REFERENCES brands(brand_id),
  automation_id text NULL CHECK (length(automation_id) BETWEEN 1 AND 128),
  language text NULL CHECK (language ~ '^[a-z]{{2}}$'),
  content_type text NULL CHECK (content_type ~ '^[a-z][a-z0-9_]{{1,39}}$'),
  min_seconds integer NULL CHECK (min_seconds BETWEEN 1 AND 86400),
  max_seconds integer NULL CHECK (max_seconds BETWEEN 1 AND 86400),
  selection jsonb NOT NULL CHECK (jsonb_typeof(selection) = 'object' AND selection <> '{{}}'::jsonb),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'retired')),
  version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  updated_by text NOT NULL CHECK (length(updated_by) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (brand_id IS NULL OR tenant_id IS NOT NULL),
  CHECK (automation_id IS NULL OR brand_id IS NOT NULL),
  CHECK (min_seconds IS NULL OR max_seconds IS NULL OR min_seconds <= max_seconds)
);
CREATE UNIQUE INDEX {R}_one_active ON {R} (coalesce(tenant_id, ''), coalesce(brand_id, ''),
  coalesce(automation_id, ''), coalesce(language, ''), coalesce(content_type, ''), coalesce(min_seconds, 0),
  coalesce(max_seconds, 0)) WHERE status = 'active';
CREATE TABLE {V} (
  rule_id uuid NOT NULL REFERENCES {R}(rule_id),
  version integer NOT NULL,
  tenant_id text NULL,
  record jsonb NOT NULL,
  recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (rule_id, version)
);
"""

GUARD = f"""
CREATE FUNCTION {R}_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF OLD.status = 'retired' THEN
      RAISE EXCEPTION 'a retired selection does not change' USING ERRCODE = 'check_violation';
    END IF;
    IF (NEW.rule_id, NEW.tenant_id, NEW.brand_id, NEW.automation_id, NEW.created_at)
       IS DISTINCT FROM (OLD.rule_id, OLD.tenant_id, OLD.brand_id, OLD.automation_id, OLD.created_at) THEN
      RAISE EXCEPTION 'the scope of a selection does not change' USING ERRCODE = 'check_violation';
    END IF;
    NEW.version := OLD.version + 1;
    NEW.updated_at := clock_timestamp();
  END IF;
  RETURN NEW;
END $$;
CREATE FUNCTION {R}_history() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO {V} (rule_id, version, tenant_id, record) VALUES (NEW.rule_id, NEW.version, NEW.tenant_id, to_jsonb(NEW));
  RETURN NULL;
END $$;
"""


def upgrade() -> None:
    op.execute(DDL)
    op.execute(GUARD)
    for t in (R, V):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_read ON {t} FOR SELECT USING ({VISIBLE})")
        op.execute(f"CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK ({WRITE})")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT"
                   " EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE POLICY {R}_update ON {R} FOR UPDATE USING ({WRITE}) WITH CHECK ({WRITE})")
    op.execute(f"CREATE TRIGGER {R}_brand_of_tenant BEFORE INSERT ON {R} FOR EACH ROW"
               " EXECUTE FUNCTION m41ld_brand_of_tenant()")
    op.execute(f"CREATE TRIGGER {R}_guard BEFORE UPDATE ON {R} FOR EACH ROW EXECUTE FUNCTION {R}_guard()")
    op.execute(f"CREATE TRIGGER {R}_no_delete BEFORE DELETE ON {R} FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE TRIGGER {R}_history AFTER INSERT OR UPDATE ON {R} FOR EACH ROW"
               f" EXECUTE FUNCTION {R}_history()")
    op.execute(f"CREATE TRIGGER {V}_append_only BEFORE UPDATE OR DELETE ON {V} FOR EACH ROW"
               " EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON {R} TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON {V} TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {R} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute(f"""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM {R}) THEN
        RAISE EXCEPTION 'PROVIDER_SELECTIONS_PRESENT: 0049 cannot be downgraded while selections exist'
                        ' (nothing is deleted)';
      END IF;
    END $$;
    """)
    op.execute(f"DROP TABLE {V}")
    op.execute(f"DROP TABLE {R}")
    op.execute(f"DROP FUNCTION {R}_guard()")
    op.execute(f"DROP FUNCTION {R}_history()")
