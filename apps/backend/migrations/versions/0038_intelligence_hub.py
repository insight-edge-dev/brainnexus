"""Mission 40 Client Intelligence & Research Hub (2026-12-23; sandbox, pre-T00).

New tables for the persistent, tenant-isolated research system:

* ``competitors``           managed competitor entities per brand
* ``research_sources``      unified source registry (14+ source types)
* ``research_collections``  historical collection runs (W02/W03 backfill tracking)
* ``research_items``        normalized research data (claims, signals, quotes, metrics)
* ``intelligence_briefs``   scheduled daily/weekly intelligence digests
* ``trend_signals``         detected trend and opportunity signals

All tables carry ``tenant_id`` + ``brand_id`` columns and forced RLS policies.
Companion tables (competitor_sources, source_revocations) are created inline.

Revision ID: 0038_intelligence_hub
Revises: 0037_media_artifacts
"""

from alembic import op

revision = "0038_intelligence_hub"
down_revision = "0037_media_artifacts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()

    # --- competitors ---
    conn.execute(op.inline_literal("""
        CREATE TABLE IF NOT EXISTS competitors (
            competitor_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id),
            brand_id        UUID NOT NULL REFERENCES brands(brand_id),
            name            TEXT NOT NULL,
            display_name    TEXT,
            description     TEXT DEFAULT '',
            category        TEXT DEFAULT 'general',
            website_url     TEXT,
            tags            JSONB DEFAULT '[]'::jsonb,
            status          TEXT NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'archived', 'monitoring')),
            metadata        JSONB DEFAULT '{}'::jsonb,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            created_by      TEXT NOT NULL DEFAULT 'system',
            UNIQUE (tenant_id, brand_id, name)
        )
    """))
    conn.execute(op.inline_literal(
        "CREATE INDEX IF NOT EXISTS idx_competitors_brand ON competitors(tenant_id, brand_id)"
    ))

    # --- research_sources ---
    conn.execute(op.inline_literal("""
        CREATE TABLE IF NOT EXISTS research_sources (
            source_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id),
            brand_id        UUID NOT NULL REFERENCES brands(brand_id),
            source_type     TEXT NOT NULL
                            CHECK (source_type IN (
                                'rss_feed', 'api_endpoint', 'social_account', 'web_page',
                                'document', 'manual_entry', 'competitor_feed', 'industry_report',
                                'regulatory_filing', 'news_aggregator', 'podcast', 'newsletter',
                                'financial_data', 'market_data', 'custom'
                            )),
            name            TEXT NOT NULL,
            url             TEXT,
            config          JSONB DEFAULT '{}'::jsonb,
            status          TEXT NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'paused', 'revoked', 'error', 'pending_review')),
            last_fetched_at TIMESTAMPTZ,
            fetch_interval_minutes INT DEFAULT 1440,
            error_count     INT DEFAULT 0,
            metadata        JSONB DEFAULT '{}'::jsonb,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            created_by      TEXT NOT NULL DEFAULT 'system'
        )
    """))
    conn.execute(op.inline_literal(
        "CREATE INDEX IF NOT EXISTS idx_research_sources_brand ON research_sources(tenant_id, brand_id)"
    ))

    # --- competitor_sources (join table) ---
    conn.execute(op.inline_literal("""
        CREATE TABLE IF NOT EXISTS competitor_sources (
            competitor_id   UUID NOT NULL REFERENCES competitors(competitor_id) ON DELETE CASCADE,
            source_id       UUID NOT NULL REFERENCES research_sources(source_id) ON DELETE CASCADE,
            PRIMARY KEY (competitor_id, source_id)
        )
    """))

    # --- research_collections ---
    conn.execute(op.inline_literal("""
        CREATE TABLE IF NOT EXISTS research_collections (
            collection_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id),
            brand_id        UUID NOT NULL REFERENCES brands(brand_id),
            source_id       UUID REFERENCES research_sources(source_id),
            workflow_id     TEXT,
            status          TEXT NOT NULL DEFAULT 'pending'
                            CHECK (status IN ('pending', 'running', 'completed', 'failed', 'cancelled')),
            items_collected INT DEFAULT 0,
            items_processed INT DEFAULT 0,
            cursor_state    JSONB DEFAULT '{}'::jsonb,
            error_detail    TEXT,
            started_at      TIMESTAMPTZ,
            completed_at    TIMESTAMPTZ,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """))
    conn.execute(op.inline_literal(
        "CREATE INDEX IF NOT EXISTS idx_research_collections_brand ON research_collections(tenant_id, brand_id)"
    ))

    # --- research_items ---
    conn.execute(op.inline_literal("""
        CREATE TABLE IF NOT EXISTS research_items (
            item_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id),
            brand_id        UUID NOT NULL REFERENCES brands(brand_id),
            collection_id   UUID REFERENCES research_collections(collection_id),
            source_id       UUID REFERENCES research_sources(source_id),
            competitor_id   UUID REFERENCES competitors(competitor_id),
            item_type       TEXT NOT NULL
                            CHECK (item_type IN (
                                'article', 'social_post', 'metric', 'claim', 'quote',
                                'announcement', 'product_update', 'regulatory_change',
                                'market_signal', 'trend', 'opportunity', 'threat',
                                'financial_data', 'sentiment', 'custom'
                            )),
            title           TEXT,
            content         TEXT,
            url             TEXT,
            published_at    TIMESTAMPTZ,
            relevance_score FLOAT DEFAULT 0.0,
            sentiment       TEXT CHECK (sentiment IN ('positive', 'negative', 'neutral', 'mixed')),
            tags            JSONB DEFAULT '[]'::jsonb,
            extracted_data  JSONB DEFAULT '{}'::jsonb,
            processing_status TEXT NOT NULL DEFAULT 'raw'
                            CHECK (processing_status IN ('raw', 'normalized', 'enriched', 'quarantined', 'archived')),
            trust           TEXT NOT NULL DEFAULT 'untrusted'
                            CHECK (trust IN ('trusted', 'untrusted', 'quarantined')),
            synthetic       BOOLEAN NOT NULL DEFAULT true,
            metadata        JSONB DEFAULT '{}'::jsonb,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """))
    conn.execute(op.inline_literal(
        "CREATE INDEX IF NOT EXISTS idx_research_items_brand ON research_items(tenant_id, brand_id)"
    ))
    conn.execute(op.inline_literal(
        "CREATE INDEX IF NOT EXISTS idx_research_items_type ON research_items(item_type)"
    ))
    conn.execute(op.inline_literal(
        "CREATE INDEX IF NOT EXISTS idx_research_items_competitor ON research_items(competitor_id)"
    ))

    # --- intelligence_briefs ---
    conn.execute(op.inline_literal("""
        CREATE TABLE IF NOT EXISTS intelligence_briefs (
            brief_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id),
            brand_id        UUID NOT NULL REFERENCES brands(brand_id),
            brief_type      TEXT NOT NULL DEFAULT 'daily'
                            CHECK (brief_type IN ('daily', 'weekly', 'ad_hoc', 'alert')),
            title           TEXT NOT NULL,
            summary         TEXT,
            sections        JSONB DEFAULT '[]'::jsonb,
            item_ids        JSONB DEFAULT '[]'::jsonb,
            status          TEXT NOT NULL DEFAULT 'draft'
                            CHECK (status IN ('draft', 'generated', 'reviewed', 'published', 'archived')),
            generated_at    TIMESTAMPTZ,
            reviewed_by     TEXT,
            reviewed_at     TIMESTAMPTZ,
            synthetic       BOOLEAN NOT NULL DEFAULT true,
            metadata        JSONB DEFAULT '{}'::jsonb,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """))
    conn.execute(op.inline_literal(
        "CREATE INDEX IF NOT EXISTS idx_intelligence_briefs_brand ON intelligence_briefs(tenant_id, brand_id)"
    ))

    # --- trend_signals ---
    conn.execute(op.inline_literal("""
        CREATE TABLE IF NOT EXISTS trend_signals (
            signal_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id),
            brand_id        UUID NOT NULL REFERENCES brands(brand_id),
            signal_type     TEXT NOT NULL
                            CHECK (signal_type IN (
                                'trending_topic', 'competitor_move', 'market_shift',
                                'audience_change', 'regulatory_update', 'opportunity',
                                'threat', 'seasonal', 'viral', 'custom'
                            )),
            title           TEXT NOT NULL,
            description     TEXT,
            confidence      FLOAT DEFAULT 0.0 CHECK (confidence >= 0 AND confidence <= 1),
            urgency         TEXT DEFAULT 'normal'
                            CHECK (urgency IN ('critical', 'high', 'normal', 'low')),
            source_items    JSONB DEFAULT '[]'::jsonb,
            recommended_actions JSONB DEFAULT '[]'::jsonb,
            expires_at      TIMESTAMPTZ,
            status          TEXT NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active', 'acknowledged', 'acted_on', 'expired', 'dismissed')),
            synthetic       BOOLEAN NOT NULL DEFAULT true,
            metadata        JSONB DEFAULT '{}'::jsonb,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """))
    conn.execute(op.inline_literal(
        "CREATE INDEX IF NOT EXISTS idx_trend_signals_brand ON trend_signals(tenant_id, brand_id)"
    ))
    conn.execute(op.inline_literal(
        "CREATE INDEX IF NOT EXISTS idx_trend_signals_type ON trend_signals(signal_type, status)"
    ))

    # --- RLS policies ---
    for table in ("competitors", "research_sources", "research_collections",
                  "research_items", "intelligence_briefs", "trend_signals"):
        conn.execute(op.inline_literal(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY"))
        conn.execute(op.inline_literal(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))
        conn.execute(op.inline_literal(
            f"CREATE POLICY {table}_tenant_isolation ON {table} "
            f"USING (tenant_id = current_setting('app.current_tenant')::uuid)"
        ))

    # --- source_revocations ---
    conn.execute(op.inline_literal("""
        CREATE TABLE IF NOT EXISTS source_revocations (
            revocation_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            source_id       UUID NOT NULL REFERENCES research_sources(source_id),
            tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id),
            brand_id        UUID NOT NULL REFERENCES brands(brand_id),
            reason          TEXT NOT NULL,
            revoked_by      TEXT NOT NULL,
            revoked_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
            propagated      BOOLEAN NOT NULL DEFAULT false
        )
    """))
    conn.execute(op.inline_literal("ALTER TABLE source_revocations ENABLE ROW LEVEL SECURITY"))
    conn.execute(op.inline_literal("ALTER TABLE source_revocations FORCE ROW LEVEL SECURITY"))
    conn.execute(op.inline_literal(
        "CREATE POLICY source_revocations_tenant_isolation ON source_revocations "
        "USING (tenant_id = current_setting('app.current_tenant')::uuid)"
    ))


def downgrade() -> None:
    conn = op.get_bind()
    for table in ("source_revocations", "trend_signals", "intelligence_briefs",
                  "research_items", "research_collections", "competitor_sources",
                  "research_sources", "competitors"):
        conn.execute(op.inline_literal(f"DROP TABLE IF EXISTS {table} CASCADE"))
