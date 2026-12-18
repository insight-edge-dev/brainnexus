"""PROTOTYPE initial schema: tenant tables with FORCE ROW LEVEL SECURITY.

Runs as the non-superuser owner role (env.py does SET ROLE), so FORCE RLS also binds the
table owner. The app role is NOSUPERUSER/NOBYPASSRLS and gets only the grants below.
Tenant/brand claims come from per-transaction settings (set_config(..., true) == SET LOCAL).

Revision ID: 0001_initial
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

# The target's application role (bn_sandbox_app for BN_ENV=dev, bn_proto_app for BN_ENV=test).
APP_ROLE = load_settings().db.app_role

TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
BRAND_PRED = TENANT_PRED + " AND brand_id = current_setting('app.brand_id', true)"

DDL = r"""
CREATE TABLE tenants (
  tenant_id text PRIMARY KEY,
  name text NOT NULL
);
CREATE TABLE brands (
  brand_id text PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  name text NOT NULL
);
CREATE TABLE properties (
  property_id text PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL REFERENCES brands(brand_id),
  slug text NOT NULL,
  risk_class text NOT NULL CHECK (risk_class IN ('STANDARD','REGULATED'))
);
CREATE TABLE tasks (
  task_id uuid PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NULL,
  property_id text NULL,
  client_task_id text NOT NULL,
  event_id uuid NOT NULL,
  event_type text NOT NULL,
  correlation_id text NOT NULL,
  actor_id text NOT NULL,
  idempotency_key text NOT NULL,
  payload_ref text NOT NULL,
  status text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, idempotency_key),
  CHECK (property_id IS NULL OR brand_id IS NOT NULL)
);
CREATE TABLE idempotency_keys (
  tenant_id text NOT NULL,
  operation text NOT NULL,
  idempotency_key text NOT NULL,
  request_sha256 text NOT NULL,
  result_ref text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, operation, idempotency_key)
);
CREATE TABLE audit_log (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  chain_index bigint NOT NULL CHECK (chain_index >= 1),
  event jsonb NOT NULL,
  prev_hash text NOT NULL,
  record_hash text NOT NULL,
  key_id text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, chain_index)
);
CREATE TABLE kill_switches (
  level text NOT NULL CHECK (level IN ('global','tenant','provider','platform','worker')),
  key text NOT NULL,
  enabled boolean NOT NULL,
  PRIMARY KEY (level, key)
);
CREATE TABLE spend_limits (
  limit_id uuid PRIMARY KEY,
  tenant_id text NOT NULL,
  provider_id text NOT NULL,
  decision text NOT NULL,
  max_microcredits bigint NOT NULL CHECK (max_microcredits >= 0),
  requested_by text NOT NULL,
  approved_by text NULL,
  approver_role text NULL,
  source text NOT NULL,
  synthetic boolean NOT NULL,
  expires_at timestamptz NOT NULL
);
CREATE TABLE spend_accounts (
  tenant_id text NOT NULL,
  provider_id text NOT NULL,
  synthetic boolean NOT NULL,
  cap_microcredits bigint NOT NULL CHECK (cap_microcredits >= 0),
  reserved_microcredits bigint NOT NULL DEFAULT 0 CHECK (reserved_microcredits >= 0),
  consumed_microcredits bigint NOT NULL DEFAULT 0 CHECK (consumed_microcredits >= 0),
  PRIMARY KEY (tenant_id, provider_id, synthetic),
  CHECK (reserved_microcredits + consumed_microcredits <= cap_microcredits)
);
CREATE TABLE spend_reservations (
  reservation_id uuid PRIMARY KEY,
  tenant_id text NOT NULL,
  brand_id text NULL,
  provider_id text NOT NULL,
  idempotency_key text NOT NULL,
  amount_microcredits bigint NOT NULL CHECK (amount_microcredits > 0),
  synthetic boolean NOT NULL,
  state text NOT NULL CHECK (state IN ('RESERVED','SETTLED','RELEASED')),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, idempotency_key)
);
CREATE TABLE spend_ledger (
  entry_id bigserial PRIMARY KEY,
  tenant_id text NOT NULL,
  reservation_id uuid NOT NULL REFERENCES spend_reservations(reservation_id),
  kind text NOT NULL CHECK (kind IN ('reserve','settle','release')),
  amount_microcredits bigint NOT NULL,
  synthetic boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (reservation_id, kind)
);
CREATE TABLE memory_items (
  item_id uuid PRIMARY KEY,
  tenant_id text NOT NULL,
  brand_id text NOT NULL,
  property_id text NULL,
  content text NOT NULL,
  embedding vector(8) NOT NULL,
  trust text NOT NULL CHECK (trust IN ('trusted','quarantined')),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX memory_items_scope_idx ON memory_items (tenant_id, brand_id);
CREATE TABLE approvals (
  approval_id uuid PRIMARY KEY,
  tenant_id text NOT NULL,
  brand_id text NULL,
  property_id text NULL,
  subject_ref text NOT NULL,
  asset_sha256 text NULL,
  author_id text NOT NULL,
  approver_id text NULL,
  approver_role text NULL,
  approver_human boolean NOT NULL DEFAULT false,
  risk_class text NOT NULL,
  level text NOT NULL,
  decision text NOT NULL CHECK (decision IN ('PENDING','GO','REJECTED')),
  source text NOT NULL,
  synthetic boolean NOT NULL,
  expires_at timestamptz NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE publish_records (
  tenant_id text NOT NULL,
  idempotency_key text NOT NULL,
  brand_id text NULL,
  property_id text NULL,
  platform text NOT NULL,
  asset_sha256 text NOT NULL,
  mode text NOT NULL,
  decision text NOT NULL,
  reason text NOT NULL,
  delivery_ref text NULL,
  synthetic boolean NOT NULL,
  attempts integer NOT NULL DEFAULT 1,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, idempotency_key)
);

CREATE FUNCTION forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'append-only table %: % forbidden', TG_TABLE_NAME, TG_OP;
END $$;
CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER spend_ledger_append_only BEFORE UPDATE OR DELETE ON spend_ledger
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER spend_ledger_no_truncate BEFORE TRUNCATE ON spend_ledger
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
"""

TENANT_TABLES = [
    "tenants",
    "brands",
    "properties",
    "tasks",
    "idempotency_keys",
    "audit_log",
    "spend_limits",
    "spend_accounts",
    "spend_reservations",
    "spend_ledger",
    "approvals",
    "publish_records",
]
BRAND_TABLES = ["memory_items"]

GRANTS = {
    "tenants": "SELECT",
    "brands": "SELECT",
    "properties": "SELECT",
    "tasks": "SELECT, INSERT, UPDATE",
    "idempotency_keys": "SELECT, INSERT",
    "audit_log": "SELECT, INSERT",
    "kill_switches": "SELECT",
    "spend_limits": "SELECT",
    "spend_accounts": "SELECT, INSERT, UPDATE",
    "spend_reservations": "SELECT, INSERT, UPDATE",
    "spend_ledger": "SELECT, INSERT",
    "memory_items": "SELECT, INSERT",
    "approvals": "SELECT, INSERT",
    "publish_records": "SELECT, INSERT, UPDATE",
}


def upgrade() -> None:
    op.execute(DDL)
    for t in TENANT_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
    for t in BRAND_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_brand ON {t} USING ({BRAND_PRED}) WITH CHECK ({BRAND_PRED})")
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC")
    for t, privs in GRANTS.items():
        op.execute(f"GRANT {privs} ON {t} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")


def downgrade() -> None:
    for t in reversed(list(GRANTS)):
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    op.execute("DROP FUNCTION IF EXISTS forbid_mutation()")
