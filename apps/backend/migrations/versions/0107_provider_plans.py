"""Mission 45 (V4C08; sandbox, pre-T00): the plan of a provider as a record, and the test of the right after it changed. Additive.

``provider_plan_records``  what a person or the provider's own answer said about the plan (``plan``), and what a person found when they
                           looked whether that plan still allows our orders (``test``). Append-only.
``provider_plan_waits``    one row per provider: whether its orders wait. Every client's order reads it; it names no plan and no person.

Orders that wait go on only after a test of the newest plan that said yes to both questions: the database checks it itself.
The rows belong to the platform operator. ``privacy_rules``: KEEP. Downgrade: refused while records exist.

Revision ID: 0107_provider_plans
Revises: 0096_interface_keys
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0107_provider_plans"
down_revision = "0096_interface_keys"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
MINE = "(tenant_id = current_setting('app.tenant_id', true))"
ANY = "(coalesce(current_setting('app.tenant_id', true), '') <> '')"  # an order of any client asks whether it has to wait
R, W = "provider_plan_records", "provider_plan_waits"

DDL = f"""
CREATE TABLE {R} (
  seq bigserial PRIMARY KEY,
  record_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  provider_id text NOT NULL CHECK (provider_id ~ '^[a-z][a-z0-9_-]{{0,63}}$'),
  kind text NOT NULL CHECK (kind IN ('plan', 'test')),
  plan text NULL CHECK (length(btrim(plan)) BETWEEN 1 AND 120),
  source text NOT NULL CHECK (source IN ('person', 'provider')),
  changed boolean NOT NULL DEFAULT false,
  of_record uuid NULL REFERENCES {R}(record_id),
  orders_included boolean NULL,
  commercial_use boolean NULL,
  proof text NOT NULL CHECK (length(btrim(proof)) BETWEEN 5 AND 500),
  person_name text NULL CHECK (length(btrim(person_name)) BETWEEN 3 AND 120),
  recorded_by text NOT NULL CHECK (length(recorded_by) BETWEEN 1 AND 200),
  recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((kind = 'plan') = (plan IS NOT NULL)),
  CHECK ((kind = 'test') = (of_record IS NOT NULL AND orders_included IS NOT NULL AND commercial_use IS NOT NULL)),
  CHECK (kind = 'plan' OR (source = 'person' AND NOT changed)),
  CHECK (source = 'provider' OR person_name IS NOT NULL)
);
CREATE INDEX {R}_last ON {R} (tenant_id, provider_id, seq DESC);

CREATE TABLE {W} (
  provider_id text PRIMARY KEY CHECK (provider_id ~ '^[a-z][a-z0-9_-]{{0,63}}$'),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  waits boolean NOT NULL,
  since timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE FUNCTION {W}_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE p record; t record;
BEGIN
  IF NEW.waits THEN RETURN NEW; END IF;
  SELECT record_id, changed INTO p FROM {R} WHERE tenant_id = NEW.tenant_id AND provider_id = NEW.provider_id AND kind = 'plan'
    ORDER BY seq DESC LIMIT 1;
  SELECT orders_included AND commercial_use AS good INTO t FROM {R} WHERE tenant_id = NEW.tenant_id AND of_record = p.record_id
    ORDER BY seq DESC LIMIT 1;
  IF t.good IS FALSE OR (t.good IS NULL AND p.changed IS NOT FALSE) THEN
    RAISE EXCEPTION 'PLAN_NOT_TESTED: orders wait until the right was tested for the newest plan';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER {W}_guard BEFORE INSERT OR UPDATE ON {W} FOR EACH ROW EXECUTE FUNCTION {W}_guard();
CREATE TRIGGER {W}_no_delete BEFORE DELETE ON {W} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {R}_append_only BEFORE UPDATE OR DELETE ON {R} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: only a migration writes there, and the owner is bound again at once (as 0081)."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    _rules("INSERT INTO privacy_rules (table_name, rule, what) VALUES " + ", ".join(
        f"('{t}', 'KEEP', 'belongs to the platform, not to a client')" for t in (R, W)))
    for t in (R, W):
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_read ON {t} FOR SELECT USING ({ANY if t == W else MINE})")
        op.execute(f"CREATE POLICY {t}_insert ON {t} FOR INSERT WITH CHECK ({MINE})")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
    op.execute(f"CREATE POLICY {W}_change ON {W} FOR UPDATE USING ({MINE}) WITH CHECK ({MINE})")
    op.execute(f"GRANT UPDATE (waits, since) ON {W} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE {R}_seq_seq TO {APP_ROLE}")


def downgrade() -> None:
    for t in (R, W):
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard query
    op.execute(f"""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM {R}) OR EXISTS (SELECT 1 FROM {W}) THEN
    RAISE EXCEPTION 'PROVIDER_PLANS_PRESENT: 0107 cannot be downgraded while records exist (nothing is deleted)';
  END IF;
END $$""")
    _rules(f"DELETE FROM privacy_rules WHERE table_name IN ('{R}', '{W}')")
    op.execute(f"DROP TABLE {W}")
    op.execute(f"DROP FUNCTION {W}_guard()")
    op.execute(f"DROP TABLE {R}")
