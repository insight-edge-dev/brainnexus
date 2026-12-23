"""Mission 40 closure: tenant isolation for ``competitor_sources`` (2026-12-23; sandbox, pre-T00).

0038 created the competitor <-> source join table without tenant/brand columns or RLS, and granted the app role
INSERT on it. Foreign-key checks bypass RLS, so a link between one tenant's competitor and another tenant's source
was accepted by the database (found by ``test_b96_rls_catalog`` at closure verification).

This revision adds ``tenant_id``/``brand_id`` (backfilled from ``competitors``), forced RLS with the same brand
policy as the other Intelligence Hub tables, and composite foreign keys so a link can only join a competitor and a
source of the SAME tenant and brand. Fails closed if an existing link already crosses brands.

Revision ID: 0039_competitor_sources_rls
Revises: 0038_intelligence_hub
"""

from alembic import op

revision = "0039_competitor_sources_rls"
down_revision = "0038_intelligence_hub"
branch_labels = None
depends_on = None

TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
BRAND_PRED = TENANT_PRED + " AND brand_id = current_setting('app.brand_id', true)"


def upgrade() -> None:
    op.execute("ALTER TABLE competitor_sources ADD COLUMN tenant_id TEXT REFERENCES tenants(tenant_id)")
    op.execute("ALTER TABLE competitor_sources ADD COLUMN brand_id TEXT REFERENCES brands(brand_id)")
    op.execute("""
        UPDATE competitor_sources cs SET tenant_id = c.tenant_id, brand_id = c.brand_id
        FROM competitors c WHERE c.competitor_id = cs.competitor_id
    """)
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM competitor_sources cs JOIN research_sources s ON s.source_id = cs.source_id
                     WHERE cs.tenant_id IS DISTINCT FROM s.tenant_id OR cs.brand_id IS DISTINCT FROM s.brand_id) THEN
            RAISE EXCEPTION 'competitor_sources holds a cross-brand link; resolve it before migrating';
          END IF;
        END $$
    """)
    op.execute("ALTER TABLE competitor_sources ALTER COLUMN tenant_id SET NOT NULL")
    op.execute("ALTER TABLE competitor_sources ALTER COLUMN brand_id SET NOT NULL")

    op.execute("ALTER TABLE competitors ADD CONSTRAINT competitors_id_scope_key "
               "UNIQUE (competitor_id, tenant_id, brand_id)")
    op.execute("ALTER TABLE research_sources ADD CONSTRAINT research_sources_id_scope_key "
               "UNIQUE (source_id, tenant_id, brand_id)")
    op.execute("ALTER TABLE competitor_sources ADD CONSTRAINT competitor_sources_competitor_scope_fkey "
               "FOREIGN KEY (competitor_id, tenant_id, brand_id) "
               "REFERENCES competitors (competitor_id, tenant_id, brand_id) ON DELETE CASCADE")
    op.execute("ALTER TABLE competitor_sources ADD CONSTRAINT competitor_sources_source_scope_fkey "
               "FOREIGN KEY (source_id, tenant_id, brand_id) "
               "REFERENCES research_sources (source_id, tenant_id, brand_id) ON DELETE CASCADE")

    op.execute("ALTER TABLE competitor_sources ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE competitor_sources FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY competitor_sources_brand ON competitor_sources "
               f"USING ({BRAND_PRED}) WITH CHECK ({BRAND_PRED})")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS competitor_sources_brand ON competitor_sources")
    op.execute("ALTER TABLE competitor_sources NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE competitor_sources DISABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE competitor_sources DROP CONSTRAINT IF EXISTS competitor_sources_source_scope_fkey")
    op.execute("ALTER TABLE competitor_sources DROP CONSTRAINT IF EXISTS competitor_sources_competitor_scope_fkey")
    op.execute("ALTER TABLE research_sources DROP CONSTRAINT IF EXISTS research_sources_id_scope_key")
    op.execute("ALTER TABLE competitors DROP CONSTRAINT IF EXISTS competitors_id_scope_key")
    op.execute("ALTER TABLE competitor_sources DROP COLUMN IF EXISTS brand_id")
    op.execute("ALTER TABLE competitor_sources DROP COLUMN IF EXISTS tenant_id")
