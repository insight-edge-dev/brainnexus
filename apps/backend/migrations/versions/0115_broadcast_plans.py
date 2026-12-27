"""Mission 45 lane CONTENT (C053; sandbox, pre-T00): the preparation of a live broadcast. Additive.

``broadcast_plans``: one row per step (the content, a check, "prepared", given back, withdrawn), each with the whole record as it stood.
Rows are never changed or deleted. The table itself keeps the order of the revisions, that nothing follows a withdrawal, and that
"prepared" is said about unchanged content by somebody who wrote none of it. There is no state "live": the application starts nothing.

Downgrade: refused while a record exists.

Revision ID: 0115_broadcast_plans
Revises: 0112_restore_holds
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0115_broadcast_plans"
down_revision = "0112_restore_holds"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
T = "broadcast_plans"
BRAND = "tenant_id = current_setting('app.tenant_id', true) AND brand_id = current_setting('app.brand_id', true)"

DDL = f"""
CREATE TABLE {T} (
  plan_id uuid NOT NULL,
  revision integer NOT NULL CHECK (revision BETWEEN 1 AND 5000),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  step text NOT NULL CHECK (step IN ('content', 'check', 'prepared', 'back', 'withdrawn')),
  body jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object'),
  body_sha256 text NOT NULL CHECK (body_sha256 ~ '^[0-9a-f]{{64}}$'),
  checks jsonb NOT NULL CHECK (jsonb_typeof(checks) = 'object'),
  note text NULL CHECK (length(btrim(note)) BETWEEN 5 AND 500),
  created_by text NOT NULL CHECK (length(created_by) BETWEEN 1 AND 200),
  created_key text NOT NULL CHECK (length(created_key) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (plan_id, revision),
  CHECK (step IN ('content', 'check') OR note IS NOT NULL)
);
CREATE INDEX {T}_brand ON {T} (tenant_id, brand_id, created_at DESC);
CREATE FUNCTION broadcast_plan_rules() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE last {T}%ROWTYPE;
BEGIN
  SELECT * INTO last FROM {T} WHERE plan_id = NEW.plan_id ORDER BY revision DESC LIMIT 1;
  IF NOT FOUND THEN
    IF NEW.revision <> 1 OR NEW.step <> 'content' THEN
      RAISE EXCEPTION 'a broadcast begins with its content' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.revision <> last.revision + 1 OR (NEW.tenant_id, NEW.brand_id) <> (last.tenant_id, last.brand_id) OR last.step = 'withdrawn' THEN
    RAISE EXCEPTION 'this step does not follow the newest one of the broadcast' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.step <> 'content' AND (NEW.body, NEW.body_sha256) IS DISTINCT FROM (last.body, last.body_sha256) THEN
    RAISE EXCEPTION 'only a step of content changes the content' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.step = 'prepared' AND (NEW.checks IS DISTINCT FROM last.checks OR EXISTS (SELECT 1 FROM {T} WHERE plan_id = NEW.plan_id
      AND step = 'content' AND created_key = NEW.created_key)) THEN
    RAISE EXCEPTION 'somebody who wrote none of it says that a broadcast is prepared' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER {T}_rules BEFORE INSERT ON {T} FOR EACH ROW EXECUTE FUNCTION broadcast_plan_rules();
CREATE TRIGGER {T}_append_only BEFORE UPDATE OR DELETE ON {T} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {T}_no_truncate BEFORE TRUNCATE ON {T} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
ALTER TABLE {T} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {T} FORCE ROW LEVEL SECURITY;
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    op.execute(f"CREATE POLICY {T}_brand ON {T} USING ({BRAND}) WITH CHECK ({BRAND})")
    op.execute(f"GRANT SELECT, INSERT ON {T} TO {APP_ROLE}")
    _rules(f"INSERT INTO privacy_rules (table_name, rule, what) VALUES ('{T}', 'ERASE', 'the preparation of live broadcasts with the names of the people in"
           " them') ON CONFLICT (table_name) DO NOTHING")
    op.execute("SELECT apply_access_scope()")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {T} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute(f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {T}) THEN RAISE EXCEPTION 'BROADCASTS_PRESENT: 0115 cannot be downgraded while the preparation"
               " of a broadcast is recorded (nothing is deleted)'; END IF; END $$")
    _rules(f"DELETE FROM privacy_rules WHERE table_name = '{T}'")
    op.execute(f"DROP TABLE {T}; DROP FUNCTION broadcast_plan_rules()")
