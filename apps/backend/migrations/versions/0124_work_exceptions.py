"""Mission 45 (V4C19; sandbox, pre-T00): without a valid subscription no paid work starts, unless an exception is recorded. Additive.

``work_exceptions``: one row when an exception is given and one when it is withdrawn; the newest row of a client counts. A person gives it
with a reason and an end. Rows are never changed or deleted, and the application cannot write a row of the system.

A client that exists when the rule starts and never had a subscription goes on working: it gets one row of the system without an end. That is
no decision of a person and says so. A client whose subscription has ended was refused before and gets none.

Downgrade: refused while a decision of a person exists. The rows of the system go with the table; the next upgrade writes them again, once.

Revision ID: 0124_work_exceptions
Revises: 0123_media_made_later
"""

from alembic import op

from brain_nexus.config.settings import load_settings
from brain_nexus.core.clients import operator_tenant

revision = "0124_work_exceptions"
down_revision = "0123_media_made_later"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
T = "work_exceptions"
TENANT = "tenant_id = current_setting('app.tenant_id', true)"
READ = ("tenants", "client_subscriptions")

DDL = f"""
CREATE TABLE {T} (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  step text NOT NULL CHECK (step IN ('given', 'withdrawn')),
  origin text NOT NULL CHECK (origin IN ('person', 'system')),
  valid_until timestamptz NULL,
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 5 AND 500),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 200),
  recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (step = 'given' OR (origin = 'person' AND valid_until IS NULL)),
  CHECK (step = 'withdrawn' OR origin = 'system' OR (valid_until IS NOT NULL AND valid_until > recorded_at)),
  CHECK ((origin = 'system') = starts_with(actor_id, 'system:'))
);
CREATE INDEX {T}_of ON {T} (tenant_id, seq DESC);
CREATE UNIQUE INDEX {T}_one_of_the_system ON {T} (tenant_id) WHERE origin = 'system';
CREATE TRIGGER {T}_append_only BEFORE UPDATE OR DELETE ON {T} FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER {T}_no_truncate BEFORE TRUNCATE ON {T} FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
"""


def _rules(sql: str) -> None:
    """``privacy_rules`` binds its owner too: lifted for this one statement and set again."""
    op.execute("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY")
    op.execute(sql)
    op.execute("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.execute(DDL)
    for t in READ:  # the owner role reads no client under forced row security
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"INSERT INTO {T} (tenant_id, step, origin, reason, actor_id) SELECT t.tenant_id, 'given', 'system', 'existing client when the rule started',"
               f" 'system:migration-0124' FROM tenants t WHERE t.tenant_id <> '{operator_tenant().replace(chr(39), chr(39) * 2)}'"
               " AND NOT EXISTS (SELECT 1 FROM client_subscriptions s WHERE s.tenant_id = t.tenant_id)")
    for t in READ:
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {T} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {T} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {T}_read ON {T} FOR SELECT USING ({TENANT})")
    op.execute(f"CREATE POLICY {T}_write ON {T} FOR INSERT WITH CHECK ({TENANT} AND origin = 'person')")
    op.execute(f"GRANT SELECT, INSERT ON {T} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE {T}_seq_seq TO {APP_ROLE}")
    _rules(f"INSERT INTO privacy_rules (table_name, rule, what) VALUES ('{T}', 'KEEP', 'accounts: credits, documents, orders and what they cost')"
           " ON CONFLICT (table_name) DO NOTHING")


def downgrade() -> None:
    op.execute(f"ALTER TABLE {T} NO FORCE ROW LEVEL SECURITY")  # the owner must see every row for the guard
    op.execute(f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {T} WHERE origin = 'person') THEN RAISE EXCEPTION 'WORK_EXCEPTIONS_PRESENT: 0124 cannot be downgraded"
               " while a decision of a person about work without a subscription is recorded (nothing is deleted)'; END IF; END $$")
    _rules(f"DELETE FROM privacy_rules WHERE table_name = '{T}'")
    op.execute(f"DROP TABLE {T}")
