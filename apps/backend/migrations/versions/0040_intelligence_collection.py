"""Mission 40 recovery PA: Intelligence Hub collection pipeline (2026-12-24; sandbox, pre-T00).

Adds what scheduled, deduplicated, retention-bound research collection needs on top of 0038/0039:

* source types ``website``, ``youtube_channel``, ``whatsapp_channel`` and item type ``video`` (every 0038 value kept);
* per source: ``collector`` (``fixture`` | ``manual`` | disabled real kinds ``rss``, ``youtube_api``,
  ``website_fetch``), ``permission_basis`` (required for every non-manual collector), ``cursor``,
  ``last_collected_at``, bounded ``backfill_days`` and ``retention_days``, and the Temporal schedule sync state;
* per item: ``content_hash`` with a UNIQUE index per (tenant, brand, source, hash) for deduplication,
  ``collected_at``, ``expires_at``, ``knowledge_chunk_id``, ``revoked_at`` and ``raw_evidence_id``;
* table ``research_raw_evidence``: the payload exactly as received (text), its sha256, source, collection,
  ``received_at``, ``expires_at``. ENABLE + FORCE RLS with the 0038 brand policy; composite (id, tenant, brand)
  foreign keys as in 0039, so evidence can only reference a source and a collection of the SAME tenant and brand;
* run history on ``research_collections``: mode, trigger, cursor before/after, window, new/duplicate/rejected/
  quarantined counts, error code, Temporal workflow id, idempotency key (one run per scheduled fire) and a bounded
  ``detail`` (new / quarantined item ids, rejected entries with their raw evidence id and reason);
* ``research_sources.sandbox_interval_seconds`` (NULL, 30 or 60): the sandbox-only test cadence, refused by the API
  in deployed profiles;
* composite (id, tenant, brand) foreign keys from items to their source, competitor and collection, and from runs to
  their source, added NOT VALID: they bind every new or changed row (existing rows are not rewritten).

The database default collector is ``manual``: a row inserted without an explicit collector never collects and needs
no permission basis (fail closed). The API chooses ``fixture`` for collectable source types (``SourceCreate``).
Existing rows therefore become ``manual`` sources: no permission basis is invented for them.

Grants: the application role may DELETE raw evidence and items (retention purge, source revocation); raw evidence is
never updated (immutable as received).

Downgrade: drops the new table, columns, indexes and constraints. Rows that use a 0040-only value are mapped onto the
closest 0038 value and keep the original in ``metadata`` (``website`` -> ``web_page``; ``youtube_channel`` and
``whatsapp_channel`` -> ``social_account``; item ``video`` -> ``social_post``). As in 0039, FORCE RLS binds the owner
this migration runs as and no tenant is set, so FORCE is lifted on the two tables only for that data step, inside the
single migration transaction, and restored before the revision ends. Proven on real rows by
``tests/test_m40r_migration_0040.py``.

Revision ID: 0040_intelligence_collection
Revises: 0039_competitor_sources_rls
"""

from alembic import op

from brain_nexus.config.settings import load_settings

revision = "0040_intelligence_collection"
down_revision = "0039_competitor_sources_rls"
branch_labels = None
depends_on = None

APP_ROLE = load_settings().db.app_role
TENANT_PRED = "tenant_id = current_setting('app.tenant_id', true)"
BRAND_PRED = TENANT_PRED + " AND brand_id = current_setting('app.brand_id', true)"

SOURCE_TYPES_0038 = ("rss_feed", "api_endpoint", "social_account", "web_page", "document", "manual_entry",
                     "competitor_feed", "industry_report", "regulatory_filing", "news_aggregator", "podcast",
                     "newsletter", "financial_data", "market_data", "custom")
SOURCE_TYPES_NEW = ("website", "youtube_channel", "whatsapp_channel")
ITEM_TYPES_0038 = ("article", "social_post", "metric", "claim", "quote", "announcement", "product_update",
                   "regulatory_change", "market_signal", "trend", "opportunity", "threat", "financial_data",
                   "sentiment", "custom")
ITEM_TYPES_NEW = ("video",)
COLLECTORS = ("fixture", "manual", "rss", "youtube_api", "website_fetch")
PERMISSION_BASES = ("own_property", "public_api_terms", "licensed", "client_supplied")
SCHEDULE_STATES = ("pending", "synced", "paused", "absent", "error", "sync_disabled")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    # --- source and item types: superset of 0038 ---------------------------------------------------------------
    op.execute("ALTER TABLE research_sources DROP CONSTRAINT research_sources_source_type_check")
    op.execute("ALTER TABLE research_sources ADD CONSTRAINT research_sources_source_type_check "
               f"CHECK (source_type IN ({_in(SOURCE_TYPES_0038 + SOURCE_TYPES_NEW)}))")
    op.execute("ALTER TABLE research_items DROP CONSTRAINT research_items_item_type_check")
    op.execute("ALTER TABLE research_items ADD CONSTRAINT research_items_item_type_check "
               f"CHECK (item_type IN ({_in(ITEM_TYPES_0038 + ITEM_TYPES_NEW)}))")

    # --- per-source collection settings ---------------------------------------------------------------------------
    op.execute(f"""
        ALTER TABLE research_sources
          ADD COLUMN collector TEXT NOT NULL DEFAULT 'manual'
              CONSTRAINT research_sources_collector_check CHECK (collector IN ({_in(COLLECTORS)})),
          ADD COLUMN permission_basis TEXT
              CONSTRAINT research_sources_permission_basis_check
              CHECK (permission_basis IS NULL OR permission_basis IN ({_in(PERMISSION_BASES)})),
          ADD COLUMN cursor JSONB NOT NULL DEFAULT '{{}}'::jsonb,
          ADD COLUMN last_collected_at TIMESTAMPTZ,
          ADD COLUMN backfill_days INT NOT NULL DEFAULT 14
              CONSTRAINT research_sources_backfill_days_check CHECK (backfill_days BETWEEN 1 AND 90),
          ADD COLUMN retention_days INT NOT NULL DEFAULT 180
              CONSTRAINT research_sources_retention_days_check CHECK (retention_days BETWEEN 1 AND 3650),
          ADD COLUMN schedule_state TEXT NOT NULL DEFAULT 'pending'
              CONSTRAINT research_sources_schedule_state_check CHECK (schedule_state IN ({_in(SCHEDULE_STATES)})),
          ADD COLUMN schedule_error TEXT,
          ADD COLUMN schedule_synced_at TIMESTAMPTZ,
          ADD COLUMN sandbox_interval_seconds INT CONSTRAINT research_sources_sandbox_interval_check
              CHECK (sandbox_interval_seconds IS NULL OR sandbox_interval_seconds IN (30, 60))
    """)
    op.execute("ALTER TABLE research_sources ADD CONSTRAINT research_sources_permission_basis_required "
               "CHECK (collector = 'manual' OR permission_basis IS NOT NULL)")

    # --- collection run history -----------------------------------------------------------------------------------
    op.execute("ALTER TABLE research_collections ADD CONSTRAINT research_collections_id_scope_key "
               "UNIQUE (collection_id, tenant_id, brand_id)")
    op.execute("""
        ALTER TABLE research_collections
          ADD COLUMN mode TEXT CONSTRAINT research_collections_mode_check
              CHECK (mode IS NULL OR mode IN ('backfill', 'incremental', 'manual')),
          ADD COLUMN trigger TEXT CONSTRAINT research_collections_trigger_check
              CHECK (trigger IS NULL OR trigger IN ('schedule', 'manual', 'api')),
          ADD COLUMN collector TEXT,
          ADD COLUMN cursor_before JSONB,
          ADD COLUMN cursor_after JSONB,
          ADD COLUMN window_start TIMESTAMPTZ,
          ADD COLUMN window_end TIMESTAMPTZ,
          ADD COLUMN new_count INT NOT NULL DEFAULT 0 CHECK (new_count >= 0),
          ADD COLUMN duplicate_count INT NOT NULL DEFAULT 0 CHECK (duplicate_count >= 0),
          ADD COLUMN rejected_count INT NOT NULL DEFAULT 0 CHECK (rejected_count >= 0),
          ADD COLUMN quarantined_count INT NOT NULL DEFAULT 0 CHECK (quarantined_count >= 0),
          ADD COLUMN error_code TEXT,
          ADD COLUMN temporal_workflow_id TEXT,
          ADD COLUMN idempotency_key TEXT,
          ADD COLUMN actor_id TEXT,
          ADD COLUMN detail JSONB NOT NULL DEFAULT '{}'::jsonb,
          ADD COLUMN synthetic BOOLEAN NOT NULL DEFAULT true
    """)
    op.execute("CREATE UNIQUE INDEX research_collections_idem ON research_collections "
               "(tenant_id, brand_id, idempotency_key) WHERE idempotency_key IS NOT NULL")
    op.execute("CREATE INDEX idx_research_collections_source ON research_collections "
               "(tenant_id, brand_id, source_id, created_at DESC)")
    # A run may only name a source of its own tenant and brand (0038 keyed source_id alone; FK checks bypass RLS).
    # NOT VALID: enforced for every new or changed row; rows written before 0040 are not re-checked here.
    op.execute("ALTER TABLE research_collections ADD CONSTRAINT research_collections_source_scope_fkey "
               "FOREIGN KEY (source_id, tenant_id, brand_id) "
               "REFERENCES research_sources (source_id, tenant_id, brand_id) NOT VALID")

    # --- raw evidence, exactly as received ------------------------------------------------------------------------
    op.execute("""
        CREATE TABLE research_raw_evidence (
            raw_evidence_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            tenant_id       TEXT NOT NULL REFERENCES tenants(tenant_id),
            brand_id        TEXT NOT NULL REFERENCES brands(brand_id),
            source_id       UUID NOT NULL,
            collection_id   UUID NOT NULL,
            collector       TEXT NOT NULL,
            content_type    TEXT NOT NULL,
            payload         TEXT NOT NULL CHECK (length(payload) <= 262144),
            payload_sha256  TEXT NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
            external_ref    TEXT,
            synthetic       BOOLEAN NOT NULL DEFAULT true,
            received_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
            expires_at      TIMESTAMPTZ,
            CONSTRAINT research_raw_evidence_id_scope_key UNIQUE (raw_evidence_id, tenant_id, brand_id),
            CONSTRAINT research_raw_evidence_source_scope_fkey FOREIGN KEY (source_id, tenant_id, brand_id)
                REFERENCES research_sources (source_id, tenant_id, brand_id) ON DELETE CASCADE,
            CONSTRAINT research_raw_evidence_collection_scope_fkey FOREIGN KEY (collection_id, tenant_id, brand_id)
                REFERENCES research_collections (collection_id, tenant_id, brand_id) ON DELETE CASCADE
        )
    """)
    op.execute("CREATE INDEX idx_research_raw_evidence_source ON research_raw_evidence "
               "(tenant_id, brand_id, source_id, received_at DESC)")
    op.execute("CREATE INDEX idx_research_raw_evidence_expiry ON research_raw_evidence "
               "(tenant_id, brand_id, expires_at) WHERE expires_at IS NOT NULL")
    op.execute("ALTER TABLE research_raw_evidence ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE research_raw_evidence FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY research_raw_evidence_brand ON research_raw_evidence "
               f"USING ({BRAND_PRED}) WITH CHECK ({BRAND_PRED})")

    # --- items: dedup, collection time, retention, knowledge link, revocation, raw evidence link ----------------
    op.execute("""
        ALTER TABLE research_items
          ADD COLUMN content_hash TEXT CONSTRAINT research_items_content_hash_check
              CHECK (content_hash IS NULL OR content_hash ~ '^[0-9a-f]{64}$'),
          ADD COLUMN collected_at TIMESTAMPTZ,
          ADD COLUMN expires_at TIMESTAMPTZ,
          ADD COLUMN knowledge_chunk_id UUID,
          ADD COLUMN revoked_at TIMESTAMPTZ,
          ADD COLUMN raw_evidence_id UUID
    """)
    op.execute("CREATE UNIQUE INDEX research_items_dedup ON research_items "
               "(tenant_id, brand_id, source_id, content_hash)")
    op.execute("CREATE INDEX idx_research_items_source ON research_items "
               "(tenant_id, brand_id, source_id, published_at DESC)")
    op.execute("CREATE INDEX idx_research_items_expiry ON research_items "
               "(tenant_id, brand_id, expires_at) WHERE expires_at IS NOT NULL")
    # every existing row has raw_evidence_id NULL, so the validation of this key checks nothing (MATCH SIMPLE)
    op.execute("ALTER TABLE research_items ADD CONSTRAINT research_items_raw_evidence_scope_fkey "
               "FOREIGN KEY (raw_evidence_id, tenant_id, brand_id) "
               "REFERENCES research_raw_evidence (raw_evidence_id, tenant_id, brand_id) "
               "ON DELETE SET NULL (raw_evidence_id)")
    # An item may only name a source, competitor and collection of its own tenant and brand (as 0039 did for
    # competitor_sources). NOT VALID as above: new and changed rows are checked; older rows are left as they are.
    for col, table, key in (("source_id", "research_sources", "source_id"),
                            ("competitor_id", "competitors", "competitor_id"),
                            ("collection_id", "research_collections", "collection_id")):
        op.execute(f"ALTER TABLE research_items ADD CONSTRAINT research_items_{col.split('_')[0]}_scope_fkey "
                   f"FOREIGN KEY ({col}, tenant_id, brand_id) REFERENCES {table} ({key}, tenant_id, brand_id) "
                   "NOT VALID")

    # --- grants (no UPDATE on raw evidence: immutable as received) --------------------------------------------
    op.execute(f"GRANT SELECT, INSERT, DELETE ON research_raw_evidence TO {APP_ROLE}")
    op.execute(f"GRANT DELETE ON research_items TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE DELETE ON research_items FROM {APP_ROLE}")
    for name in ("raw_evidence", "source", "competitor", "collection"):
        op.execute(f"ALTER TABLE research_items DROP CONSTRAINT IF EXISTS research_items_{name}_scope_fkey")
    op.execute("ALTER TABLE research_collections DROP CONSTRAINT IF EXISTS research_collections_source_scope_fkey")
    op.execute("DROP TABLE IF EXISTS research_raw_evidence")

    # Data step: rows holding a 0040-only value are mapped onto the closest 0038 value (original kept in metadata).
    # Forced RLS binds the owner: lift FORCE for this step only, in this one transaction, then restore it.
    op.execute("ALTER TABLE research_sources NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE research_items NO FORCE ROW LEVEL SECURITY")
    op.execute("""
        UPDATE research_sources
           SET metadata = COALESCE(metadata, '{}'::jsonb) || jsonb_build_object('source_type_0040', source_type),
               source_type = CASE source_type WHEN 'website' THEN 'web_page' ELSE 'social_account' END
         WHERE source_type IN ('website', 'youtube_channel', 'whatsapp_channel')
    """)
    op.execute("""
        UPDATE research_items
           SET metadata = COALESCE(metadata, '{}'::jsonb) || jsonb_build_object('item_type_0040', item_type),
               item_type = 'social_post'
         WHERE item_type = 'video'
    """)
    op.execute("ALTER TABLE research_items FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE research_sources FORCE ROW LEVEL SECURITY")

    op.execute("ALTER TABLE research_items DROP CONSTRAINT research_items_item_type_check")
    op.execute("ALTER TABLE research_items ADD CONSTRAINT research_items_item_type_check "
               f"CHECK (item_type IN ({_in(ITEM_TYPES_0038)}))")
    op.execute("ALTER TABLE research_sources DROP CONSTRAINT research_sources_source_type_check")
    op.execute("ALTER TABLE research_sources ADD CONSTRAINT research_sources_source_type_check "
               f"CHECK (source_type IN ({_in(SOURCE_TYPES_0038)}))")

    op.execute("DROP INDEX IF EXISTS research_items_dedup")
    op.execute("DROP INDEX IF EXISTS idx_research_items_source")
    op.execute("DROP INDEX IF EXISTS idx_research_items_expiry")
    op.execute("""
        ALTER TABLE research_items
          DROP COLUMN IF EXISTS raw_evidence_id,
          DROP COLUMN IF EXISTS revoked_at,
          DROP COLUMN IF EXISTS knowledge_chunk_id,
          DROP COLUMN IF EXISTS expires_at,
          DROP COLUMN IF EXISTS collected_at,
          DROP COLUMN IF EXISTS content_hash
    """)

    op.execute("DROP INDEX IF EXISTS idx_research_collections_source")
    op.execute("DROP INDEX IF EXISTS research_collections_idem")
    op.execute("""
        ALTER TABLE research_collections
          DROP COLUMN IF EXISTS synthetic,
          DROP COLUMN IF EXISTS detail,
          DROP COLUMN IF EXISTS actor_id,
          DROP COLUMN IF EXISTS idempotency_key,
          DROP COLUMN IF EXISTS temporal_workflow_id,
          DROP COLUMN IF EXISTS error_code,
          DROP COLUMN IF EXISTS quarantined_count,
          DROP COLUMN IF EXISTS rejected_count,
          DROP COLUMN IF EXISTS duplicate_count,
          DROP COLUMN IF EXISTS new_count,
          DROP COLUMN IF EXISTS window_end,
          DROP COLUMN IF EXISTS window_start,
          DROP COLUMN IF EXISTS cursor_after,
          DROP COLUMN IF EXISTS cursor_before,
          DROP COLUMN IF EXISTS collector,
          DROP COLUMN IF EXISTS trigger,
          DROP COLUMN IF EXISTS mode
    """)
    op.execute("ALTER TABLE research_collections DROP CONSTRAINT IF EXISTS research_collections_id_scope_key")

    op.execute("ALTER TABLE research_sources DROP CONSTRAINT IF EXISTS research_sources_permission_basis_required")
    op.execute("""
        ALTER TABLE research_sources
          DROP COLUMN IF EXISTS sandbox_interval_seconds,
          DROP COLUMN IF EXISTS schedule_synced_at,
          DROP COLUMN IF EXISTS schedule_error,
          DROP COLUMN IF EXISTS schedule_state,
          DROP COLUMN IF EXISTS retention_days,
          DROP COLUMN IF EXISTS backfill_days,
          DROP COLUMN IF EXISTS last_collected_at,
          DROP COLUMN IF EXISTS cursor,
          DROP COLUMN IF EXISTS permission_basis,
          DROP COLUMN IF EXISTS collector
    """)
