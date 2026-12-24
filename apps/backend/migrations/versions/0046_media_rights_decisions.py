"""Mission 42 (operator OP-11/OP-12, beyond RC4; sandbox, pre-T00): human rights decisions on real media. Additive.

``media_rights_decisions``: append-only decisions of a human approver on one registered, NON-synthetic source asset
(provider generated, uploaded, third party): CLEARED (licence evidence reference and the platforms it covers, optional
expiry), RESTRICTED or REVOKED. The latest row of an asset counts. ``media_assets`` keeps its immutable registration
snapshot; the effective rights of an asset, and of anything rendered from it, are computed from these rows on every
read (``media.rights_records``), so a revocation takes effect at once. A decision approves no content and publishes
nothing. ENABLE + FORCE RLS with the tenant and brand predicate; the application role may SELECT and INSERT only;
``forbid_mutation`` triggers. The guard trigger refuses a synthetic asset, a hash that is not the asset's, and a
decision by the person who registered the asset (separation of duties, as for approvals).

Downgrade: refused while any decision exists (nothing is deleted); otherwise the table and its guard are dropped.

Revision ID: 0046_media_rights_decisions
Revises: 0045_rc4_governance
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0046_media_rights_decisions"
down_revision = "0045_rc4_governance"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TABLE = "media_rights_decisions"
BRAND_PRED = ("tenant_id = current_setting('app.tenant_id', true)"
              " AND brand_id = current_setting('app.brand_id', true)")

DDL = f"""
CREATE TABLE {TABLE} (
  seq bigserial PRIMARY KEY,
  decision_id uuid NOT NULL UNIQUE,
  asset_id uuid NOT NULL,
  tenant_id text NOT NULL REFERENCES tenants(tenant_id),
  brand_id text NOT NULL,
  sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{{64}}$'),
  decision text NOT NULL CHECK (decision IN ('CLEARED', 'RESTRICTED', 'REVOKED')),
  uses text[] NOT NULL DEFAULT '{{}}' CHECK (uses <@ ARRAY['youtube', 'whatsapp']),
  evidence_ref text NULL CHECK (evidence_ref ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{{2,200}}$'),
  licensor text NULL CHECK (length(licensor) BETWEEN 1 AND 200),
  expires_at timestamptz NULL,
  reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 500),
  decided_by text NOT NULL CHECK (length(decided_by) BETWEEN 1 AND 200),
  decided_by_user text NULL CHECK (length(decided_by_user) <= 200),
  actor_human boolean NOT NULL CHECK (actor_human),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT {TABLE}_cleared_check
    CHECK (decision <> 'CLEARED' OR (evidence_ref IS NOT NULL AND cardinality(uses) > 0)),
  CONSTRAINT {TABLE}_expiry_check CHECK (expires_at IS NULL OR expires_at > created_at),
  FOREIGN KEY (asset_id, tenant_id, brand_id) REFERENCES media_assets (asset_id, tenant_id, brand_id)
);
CREATE INDEX {TABLE}_asset_idx ON {TABLE} (tenant_id, brand_id, sha256, seq DESC);
"""

GUARD = f"""
CREATE FUNCTION {TABLE}_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE a record;
BEGIN
  SELECT sha256, synthetic, registered_by INTO a FROM media_assets
   WHERE asset_id = NEW.asset_id AND tenant_id = NEW.tenant_id AND brand_id = NEW.brand_id;
  IF NOT FOUND OR a.sha256 <> NEW.sha256 THEN
    RAISE EXCEPTION 'the rights decision does not match a media asset of this scope' USING ERRCODE = 'check_violation';
  END IF;
  IF a.synthetic THEN
    RAISE EXCEPTION 'a synthetic asset has no rights to decide' USING ERRCODE = 'check_violation';
  END IF;
  IF a.registered_by = NEW.decided_by THEN
    RAISE EXCEPTION 'the person who registered the asset cannot decide its rights' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$"""


def upgrade() -> None:
    op.execute(DDL)
    op.execute(GUARD)
    op.execute(f"ALTER TABLE {TABLE} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {TABLE} FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY {TABLE}_brand ON {TABLE} USING ({BRAND_PRED}) WITH CHECK ({BRAND_PRED})")
    op.execute(f"CREATE TRIGGER {TABLE}_guard BEFORE INSERT ON {TABLE}"
               f" FOR EACH ROW EXECUTE FUNCTION {TABLE}_guard()")
    op.execute(f"CREATE TRIGGER {TABLE}_append_only BEFORE UPDATE OR DELETE ON {TABLE}"
               " FOR EACH ROW EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"CREATE TRIGGER {TABLE}_no_truncate BEFORE TRUNCATE ON {TABLE}"
               " FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation()")
    op.execute(f"GRANT SELECT, INSERT ON {TABLE} TO {APP_ROLE}")
    op.execute(f"GRANT USAGE ON SEQUENCE {TABLE}_seq_seq TO {APP_ROLE}")


def downgrade() -> None:
    # Forced RLS binds the owner: lift FORCE for the guard query only, inside this one transaction.
    op.execute(f"ALTER TABLE {TABLE} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"""
    DO $$
    BEGIN
      IF EXISTS (SELECT 1 FROM {TABLE}) THEN
        RAISE EXCEPTION 'MEDIA_RIGHTS_ROWS_PRESENT: 0046 cannot be downgraded while rights decisions exist'
                        ' (nothing is deleted)';
      END IF;
    END $$;
    """)
    op.execute(f"DROP TABLE {TABLE}")
    op.execute(f"DROP FUNCTION {TABLE}_guard()")
