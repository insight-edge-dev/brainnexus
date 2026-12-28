"""Mission 40 closure: tenant isolation for ``competitor_sources`` (2026-12-23; sandbox, pre-T00).

0038 created the competitor <-> source join table without tenant/brand columns or RLS, and granted the app role
INSERT on it. Foreign-key checks bypass RLS, so a link between one tenant's competitor and another tenant's source
was accepted by the database (found by ``test_b96_rls_catalog`` at closure verification).

This revision adds ``tenant_id``/``brand_id`` (backfilled from ``competitors``), forced RLS with the same brand
policy as the other Intelligence Hub tables, and composite foreign keys so a link can only join a competitor and a
source of the SAME tenant and brand. Fails closed if an existing link already crosses brands.

Mission 40 recovery correction (defect C): forced RLS applies to the owner role this migration runs as, and no
tenant is set during a migration, so ``competitors`` and ``research_sources`` were invisible to the backfill and to
the cross-brand guard: on any database holding links the backfill updated nothing (the upgrade then failed at
SET NOT NULL) and the guard could never fire. PostgreSQL's validation scan of a new foreign key also reads the
referenced table as the owner under RLS, so even a correct backfill made every existing link look orphaned. As in
0027, FORCE is lifted on those two tables only for the data steps (backfill, guard, foreign-key validation), inside
this migration's single transaction, and restored before the revision ends; no other session can observe the gap.
Every database that applied the uncorrected file held 0 links (the sandbox DB and throwaway test DBs), so its data
steps were no-ops and the resulting schema is identical: no drift. Proven on real rows by
``tests/test_m40r_migration_0039.py``.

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
    # Forced RLS binds the owner too: lift FORCE on the two referenced tables only for the data steps (backfill, guard
    # and the validation scan of the new foreign keys), in this one transaction, then restore it below.
    op.execute("ALTER TABLE competitors NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE research_sources NO FORCE ROW LEVEL SECURITY")
    op.execute("""
        UPDATE competitor_sources cs SET tenant_id = c.tenant_id, brand_id = c.brand_id
        FROM competitors c WHERE c.competitor_id = cs.competitor_id
    """)
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM competitor_sources WHERE tenant_id IS NULL OR brand_id IS NULL) THEN
            RAISE EXCEPTION 'competitor_sources holds a link the backfill could not scope; resolve it before migrating';
          END IF;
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
    op.execute("ALTER TABLE research_sources FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE competitors FORCE ROW LEVEL SECURITY")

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
