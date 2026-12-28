# Client Intelligence & Research Hub — Architecture

Mission 40 · 2026-12-23 · Sandbox · Pre-T00

## Overview

The Client Intelligence & Research Hub is a persistent, tenant-isolated research system that feeds competitor intelligence, trend signals, and evidence into the Central Brain content pipeline. It extends the existing W02/W03 research infrastructure with structured competitor management, source registries, knowledge processing, and intelligence brief generation.

## Design Principles

1. **Tenant isolation**: Every table carries `tenant_id` + `brand_id` with forced RLS policies. Cross-brand access is denied at both application and database layers.
2. **No external fetching**: All source collection runs through Temporal workflows (W02/W03 extended). Real connectors remain disabled stubs. No unauthorized scraping.
3. **Evidence-first**: Every research item tracks its source, processing status, trust level, and synthetic flag. Unverified data never reaches content generation as fact.
4. **Deterministic decisions**: LLM calls are bounded to content generation. Routing, scoring, trust, and access control are deterministic code paths.
5. **Revocation propagation**: Source revocation cascades to all items from that source. Revoked items are excluded from retrieval and brief generation.

## Data Model

```
┌──────────────────┐     ┌──────────────────────┐
│   competitors    │◄────│  competitor_sources   │
│   (per brand)    │     │   (join table)        │
└────────┬─────────┘     └──────────┬────────────┘
         │                          │
         │  ┌───────────────────────┘
         │  │
         ▼  ▼
┌──────────────────┐     ┌──────────────────────┐
│ research_sources │     │ research_collections  │
│  (unified reg.)  │────►│  (collection runs)    │
└────────┬─────────┘     └──────────┬────────────┘
         │                          │
         ▼                          ▼
┌──────────────────────────────────────────────┐
│              research_items                   │
│  (normalized: articles, metrics, claims, ...) │
└──────────────┬───────────────────────────────┘
               │
         ┌─────┴─────┐
         ▼           ▼
┌────────────┐  ┌──────────────┐
│  briefs    │  │ trend_signals│
│  (daily/   │  │ (detected    │
│   weekly)  │  │  patterns)   │
└────────────┘  └──────────────┘
```

### Table Summary

| Table | Purpose | RLS | Key Fields |
|-------|---------|-----|------------|
| `competitors` | Managed competitor entities | Yes | name, category, status, tags |
| `research_sources` | Unified source registry (14+ types) | Yes | source_type, url, status, fetch_interval |
| `competitor_sources` | Competitor ↔ source mapping | Via FK | competitor_id, source_id |
| `research_collections` | Collection run tracking | Yes | source_id, workflow_id, cursor_state |
| `research_items` | Normalized research data | Yes | item_type (15 types), trust, sentiment |
| `intelligence_briefs` | Daily/weekly intelligence digests | Yes | brief_type, sections, status |
| `trend_signals` | Detected trends and opportunities | Yes | signal_type (10 types), confidence, urgency |
| `source_revocations` | Source revocation audit trail | Yes | source_id, reason, revoked_by |

### Source Types (14+)

`rss_feed`, `api_endpoint`, `social_account`, `web_page`, `document`, `manual_entry`, `competitor_feed`, `industry_report`, `regulatory_filing`, `news_aggregator`, `podcast`, `newsletter`, `financial_data`, `market_data`, `custom`

### Research Item Types (15)

`article`, `social_post`, `metric`, `claim`, `quote`, `announcement`, `product_update`, `regulatory_change`, `market_signal`, `trend`, `opportunity`, `threat`, `financial_data`, `sentiment`, `custom`

### Trend Signal Types (10)

`trending_topic`, `competitor_move`, `market_shift`, `audience_change`, `regulatory_update`, `opportunity`, `threat`, `seasonal`, `viral`, `custom`

## API Surface

All endpoints under `/sandbox/v1/intelligence/`.

| Method | Path | Description |
|--------|------|-------------|
| GET | `/dashboard` | Aggregated intelligence dashboard |
| GET | `/competitors` | List competitors (filterable by status) |
| POST | `/competitors` | Create competitor |
| GET | `/competitors/{id}` | Get competitor detail with source count |
| PATCH | `/competitors/{id}` | Update competitor |
| DELETE | `/competitors/{id}` | Archive competitor (soft delete) |
| GET | `/sources` | List research sources |
| POST | `/sources` | Register new source |
| PATCH | `/sources/{id}` | Update source configuration |
| POST | `/sources/{id}/revoke` | Revoke source with audit trail |
| GET | `/items` | List research items (filterable) |
| POST | `/items` | Ingest research item |
| GET | `/briefs` | List intelligence briefs |
| POST | `/briefs/generate` | Generate intelligence brief |
| GET | `/trends` | List active trend signals |

## Central Brain Integration

The Intelligence Hub feeds into the content pipeline through four context providers in `agents/central_brain/intelligence_hub.py`:

1. **`research_context_for_brand()`**: Full research landscape (competitors, trends, recent item summary, source health) → content planning step
2. **`evidence_for_topic()`**: Research items matching content topic keywords → content generation step (W05 scoring integration)
3. **`brief_context()`**: Latest intelligence brief → editorial planning
4. **`competitor_mentions()`**: Items about a specific competitor → competitive content

These return `ContextItem` tuples compatible with the existing execution context model, using `Trust.UNTRUSTED` for research data (requires verification before use as fact).

## Security Model

- **Authentication**: Session-based (OIDC + PKCE) through existing auth middleware
- **Authorization**: Application-level `authorize_brand()` + write-role check (`publisher`, `brand_editor`, `platform_admin`)
- **Database**: Forced RLS on all 7 new tables (+ `source_revocations`)
- **Trust**: Research items start `untrusted` and must be explicitly promoted through processing pipeline
- **Quarantine**: Items with suspicious content are quarantined and excluded from retrieval
- **Synthetic marking**: All sandbox-generated data carries `synthetic=true`

## Existing Foundation (RC4)

The Intelligence Hub extends, not replaces, the RC4 research infrastructure:
- **W02/W03**: Historical backfill and signal monitoring pipelines (research_pipeline.py, research_router.py)
- **Memory intelligence**: Semantic retrieval with RLS (memory/intelligence.py)
- **Brand memory**: Per-brand knowledge storage with quarantine (memory_chunks, memory_embeddings)
- **Source connectors**: Disabled connector stubs with readiness tracking (connectors/source_connectors.py)
- **Evidence ledger**: Sealed hash chain for research evidence (evidence_pipeline.py)
- **Context Passport**: Tenant-scoped execution context (agents/central_brain/context.py)

## Migration

- **Revision**: `0038_intelligence_hub`
- **Dependencies**: `0037_media_artifacts`
- **Tables created**: 8 (competitors, research_sources, competitor_sources, research_collections, research_items, intelligence_briefs, trend_signals, source_revocations)
- **RLS policies**: 7 (all data tables)
- **Indexes**: 8 (brand composite, type, competitor FK)
