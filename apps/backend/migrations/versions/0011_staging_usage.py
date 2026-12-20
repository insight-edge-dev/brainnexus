"""Isolated staging-evaluation usage accounting (sandbox, pre-T00, batch 6 lane A). Additive; authorizes nothing.

Purpose ``staging_evaluation`` only, separate from commercial billing (billing stays OFF): every row is
``billing_scope = 'NON_BILLABLE'`` by CHECK, so nothing here can be read as an invoice or a customer charge.
Every approved cap is still 0; no row in these tables makes a real call possible on its own (the gateway also
needs ``BN_PROVIDER_REAL_ENABLED=1``, an APPROVED registry decision, an independently approved ``spend_limits``
row with staged limits, an OWNER_VERIFIED rate and a routed, allow-listed model).

* ``staging_usage_records``: append-only usage ledger of the real-provider path. One row per event of a request
  (``RESERVED`` estimate, ``SETTLED`` actual tokens + cost + variance, ``RELEASED``, ``UNCERTAIN``,
  ``RECONCILED``) plus ``CORRECTION`` rows that reference the corrected row (never UPDATE). A partial UNIQUE
  (tenant, request_key, kind) for non-corrections makes a second RESERVED row for the same request impossible.
* ``staging_eval_authorizations``: append-only named-human authorization records (``AUTHORIZE`` with the model
  allow-list, an expiry and a non-secret evidence reference; ``REVOKE``). The latest row per (tenant, provider)
  wins.
* ``staging_eval_controls``: append-only emergency shutdown / resume events; the latest row per tenant wins.

All three: forced RLS tenant predicate, GRANT SELECT, INSERT only (no UPDATE/DELETE), triggers refuse
UPDATE/DELETE/TRUNCATE even for the owner.

Revision ID: 0011_staging_usage
Revises: 0010_provider_requests
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0011_staging_usage"
down_revision = "0010_provider_requests"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
TABLES = ("staging_usage_records", "staging_eval_authorizations", "staging_eval_controls")

DDL = r"""
CREATE TABLE staging_usage_records (
  seq bigserial PRIMARY KEY,
  record_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text,
  provider_id text NOT NULL,
  model_id text,
  purpose text NOT NULL CHECK (purpose = 'staging_evaluation'),
  billing_scope text NOT NULL DEFAULT 'NON_BILLABLE' CHECK (billing_scope = 'NON_BILLABLE'),
  run_id text,
  request_key text NOT NULL,
  request_id uuid,
  reservation_id uuid,
  kind text NOT NULL CHECK (kind IN ('RESERVED','SETTLED','RELEASED','UNCERTAIN','RECONCILED','CORRECTION')),
  estimate_microcredits bigint CHECK (estimate_microcredits >= 0),
  input_units bigint CHECK (input_units >= 0),
  output_units bigint CHECK (output_units >= 0),
  cost_microcredits bigint CHECK (cost_microcredits >= 0),
  cost_status text CHECK (cost_status IS NULL OR cost_status IN ('KNOWN','ESTIMATED','UNKNOWN')),
  charge_status text CHECK (charge_status IS NULL OR charge_status IN ('NONE','POSSIBLE','CONFIRMED','UNKNOWN')),
  variance_microcredits bigint,
  corrects_seq bigint REFERENCES staging_usage_records(seq),
  reason text,
  actor_id text NOT NULL,
  evidence_ref text,
  synthetic boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (kind <> 'CORRECTION' OR (corrects_seq IS NOT NULL AND evidence_ref IS NOT NULL AND reason IS NOT NULL))
);
CREATE UNIQUE INDEX staging_usage_records_once ON staging_usage_records (tenant_id, request_key, kind)
  WHERE kind <> 'CORRECTION';
CREATE INDEX staging_usage_records_time ON staging_usage_records (tenant_id, created_at);

CREATE TABLE staging_eval_authorizations (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  provider_id text NOT NULL CHECK (provider_id ~ '^[a-z][a-z0-9_-]{0,63}$'),
  action text NOT NULL CHECK (action IN ('AUTHORIZE','REVOKE')),
  purpose text NOT NULL CHECK (purpose = 'staging_evaluation'),
  allowed_models text[] NOT NULL DEFAULT '{}',
  authorized_by text NOT NULL,
  authorizer_human boolean NOT NULL,
  evidence_ref text NOT NULL CHECK (length(evidence_ref) BETWEEN 1 AND 300),
  expires_at timestamptz,
  synthetic boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (action = 'REVOKE' OR (authorizer_human AND expires_at IS NOT NULL AND cardinality(allowed_models) > 0))
);

CREATE TABLE staging_eval_controls (
  seq bigserial PRIMARY KEY,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  action text NOT NULL CHECK (action IN ('SHUTDOWN','RESUME')),
  actor_id text NOT NULL,
  actor_human boolean NOT NULL,
  reason text NOT NULL CHECK (length(reason) BETWEEN 1 AND 300),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (action = 'SHUTDOWN' OR actor_human)
);
"""


def upgrade() -> None:
    op.execute(DDL)
    for t in TABLES:
        op.execute(f"CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t}"
                   " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t}"
                   " FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {t}_tenant ON {t} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
        op.execute(f"GRANT SELECT, INSERT ON {t} TO {APP_ROLE}")
        op.execute(f"GRANT USAGE ON SEQUENCE {t}_seq_seq TO {APP_ROLE}")


def downgrade() -> None:
    for t in reversed(TABLES):
        op.execute(f"DROP TABLE IF EXISTS {t}")
