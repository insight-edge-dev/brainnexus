"""Batch 9 lane 1: named-human provider activation records incl. the independent billing approval (sandbox, pre-T00).

``provider_activation_records`` is an append-only ledger of the genuine human actions that the first controlled
OpenAI staging evaluation needs. Nothing here authorizes anything by itself; the gateway reads the latest row per
(tenant, provider, kind) and fails closed:

* ``OWNER_VERIFY``      a named owner confirmed the model ids / prices of ONE provider config file (``config_sha256``).
* ``PROVIDER_APPROVE``  the registry decision for the provider (staging evaluation only) with the model allow-list.
* ``BILLING_APPROVE``   the independent billing approval: total / per-request / per-run / daily limits in
                        microcredits; the DB refuses a total above 5,000,000 (USD 5 at the PROPOSED 1 ucr = 1e-6 USD).
* ``GO``                a named human GO for one bounded run (operator, ``max_requests``, ``max_microcredits``).
* ``REVOKE``            ends one kind (or ``ALL``); anyone in the tenant may stop, so revocation is never blocked.

Every non-REVOKE row is by a human, non-synthetic and expires within 7 days of its creation (DB CHECK). Forced RLS
tenant predicate; the app role has SELECT, INSERT only; triggers refuse UPDATE/DELETE/TRUNCATE even for the owner.

Revision ID: 0019_billing_approval
Revises: 0018_revision_read
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0019_billing_approval"
down_revision = "0018_revision_read"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
TABLE = "provider_activation_records"

DDL = r"""
CREATE TABLE provider_activation_records (
  seq bigserial PRIMARY KEY,
  record_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  provider_id text NOT NULL CHECK (provider_id ~ '^[a-z][a-z0-9_-]{0,63}$'),
  kind text NOT NULL CHECK (kind IN ('OWNER_VERIFY','PROVIDER_APPROVE','BILLING_APPROVE','GO','REVOKE')),
  revokes text CHECK (revokes IS NULL OR revokes IN ('OWNER_VERIFY','PROVIDER_APPROVE','BILLING_APPROVE','GO','ALL')),
  purpose text NOT NULL CHECK (purpose = 'staging_evaluation'),
  actor_id text NOT NULL CHECK (length(actor_id) BETWEEN 1 AND 128),
  human_name text NOT NULL CHECK (length(human_name) BETWEEN 1 AND 120),
  human_role text NOT NULL CHECK (length(human_role) BETWEEN 1 AND 64),
  human boolean NOT NULL,
  attestation text NOT NULL CHECK (attestation IN ('TTY_TYPED_PHRASE','OIDC_MFA','SYSTEM_AUTO_DISABLE')),
  operator_actor_id text CHECK (operator_actor_id IS NULL OR length(operator_actor_id) BETWEEN 1 AND 128),
  operator_name text CHECK (operator_name IS NULL OR length(operator_name) BETWEEN 1 AND 120),
  allowed_models text[] NOT NULL DEFAULT '{}',
  max_microcredits bigint CHECK (max_microcredits > 0),
  per_request_max_microcredits bigint CHECK (per_request_max_microcredits > 0),
  per_run_max_microcredits bigint CHECK (per_run_max_microcredits > 0),
  daily_max_microcredits bigint CHECK (daily_max_microcredits > 0),
  max_requests integer CHECK (max_requests BETWEEN 1 AND 100),
  usd_per_microcredit text CHECK (usd_per_microcredit IS NULL OR usd_per_microcredit ~ '^0\.[0-9]{1,12}$'),
  config_sha256 text CHECK (config_sha256 IS NULL OR config_sha256 ~ '^[0-9a-f]{64}$'),
  scope text NOT NULL CHECK (length(scope) BETWEEN 1 AND 300),
  evidence_ref text NOT NULL CHECK (length(evidence_ref) BETWEEN 1 AND 300),
  expires_at timestamptz,
  synthetic boolean NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (kind = 'REVOKE' OR (human AND NOT synthetic AND expires_at IS NOT NULL
         AND expires_at > created_at AND expires_at <= created_at + interval '7 days'
         AND attestation IN ('TTY_TYPED_PHRASE','OIDC_MFA'))),
  CHECK ((kind = 'REVOKE') = (revokes IS NOT NULL)),
  CHECK (kind <> 'OWNER_VERIFY' OR config_sha256 IS NOT NULL),
  CHECK (kind <> 'PROVIDER_APPROVE' OR cardinality(allowed_models) > 0),
  CHECK (kind <> 'BILLING_APPROVE' OR (
         max_microcredits IS NOT NULL AND max_microcredits <= 5000000
         AND per_request_max_microcredits IS NOT NULL AND per_run_max_microcredits IS NOT NULL
         AND daily_max_microcredits IS NOT NULL AND usd_per_microcredit IS NOT NULL
         AND per_request_max_microcredits <= per_run_max_microcredits
         AND per_run_max_microcredits <= max_microcredits AND daily_max_microcredits <= max_microcredits
         AND operator_actor_id IS NOT NULL)),
  CHECK (kind <> 'GO' OR (max_requests IS NOT NULL AND max_microcredits IS NOT NULL
         AND operator_actor_id IS NOT NULL))
);
CREATE INDEX provider_activation_records_latest ON provider_activation_records (tenant_id, provider_id, kind, seq);
"""


def upgrade() -> None:
    op.execute(DDL)
    op.execute(f"CREATE TRIGGER {TABLE}_append_only BEFORE UPDATE OR DELETE ON {TABLE}"
               " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE TRIGGER {TABLE}_no_truncate BEFORE TRUNCATE ON {TABLE}"
               " FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {TABLE}_tenant ON {TABLE} USING ({TENANT_PRED}) WITH CHECK ({TENANT_PRED})")
    op.execute(f"GRANT SELECT, INSERT ON {TABLE} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE {TABLE}_seq_seq TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {TABLE}")
