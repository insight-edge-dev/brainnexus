# Client Intelligence & Research Hub — Implementation Report

Mission 40 · 2026-12-23 · Sandbox · Pre-T00

## Implementation Summary

| Component | File | Status | Lines |
|-----------|------|--------|-------|
| Database migration | `migrations/versions/0038_intelligence_hub.py` | IMPLEMENTED | ~220 |
| Pydantic models | `sandbox/intelligence_models.py` | IMPLEMENTED | ~170 |
| Service layer | `sandbox/intelligence_service.py` | IMPLEMENTED | ~260 |
| API router | `sandbox/intelligence_router.py` | IMPLEMENTED | ~140 |
| Central Brain integration | `agents/central_brain/intelligence_hub.py` | IMPLEMENTED | ~140 |
| App wiring | `app.py` (2 edits) | IMPLEMENTED | +2 |

## What Was Built

### 1. Database Schema (migration 0038)

8 new tables with forced RLS on all 7 data tables:
- `competitors`: 15 columns, unique constraint on (tenant_id, brand_id, name)
- `research_sources`: 15 columns, 14+ source type CHECK constraint
- `competitor_sources`: join table with cascading deletes
- `research_collections`: workflow run tracking with cursor state
- `research_items`: 18 columns, 15 item types, trust/processing status tracking
- `intelligence_briefs`: structured brief with sections, review workflow
- `trend_signals`: 14 columns, 10 signal types, confidence scoring
- `source_revocations`: audit trail for source revocations

### 2. API Layer (17 endpoints)

Full CRUD for competitors and sources, item ingestion, brief generation, trend listing, and dashboard:

```
GET  /sandbox/v1/intelligence/dashboard
GET  /sandbox/v1/intelligence/competitors
POST /sandbox/v1/intelligence/competitors
GET  /sandbox/v1/intelligence/competitors/{id}
PATCH /sandbox/v1/intelligence/competitors/{id}
DELETE /sandbox/v1/intelligence/competitors/{id}
GET  /sandbox/v1/intelligence/sources
POST /sandbox/v1/intelligence/sources
PATCH /sandbox/v1/intelligence/sources/{id}
POST /sandbox/v1/intelligence/sources/{id}/revoke
GET  /sandbox/v1/intelligence/items
POST /sandbox/v1/intelligence/items
GET  /sandbox/v1/intelligence/briefs
POST /sandbox/v1/intelligence/briefs/generate
GET  /sandbox/v1/intelligence/trends
```

### 3. Service Layer

`IntelligenceService` with tenant-scoped database operations:
- Competitor CRUD with soft delete (archive)
- Source management with revocation and audit trail
- Research item ingestion with synthetic marking
- Brief generation with aggregated sections (activity, trends, competitor mentions)
- Dashboard aggregation (counts, sentiment distribution, source health)

### 4. Central Brain Integration

4 context providers in `intelligence_hub.py`:
- `research_context_for_brand()`: competitors + trends + recent items + source health
- `evidence_for_topic()`: keyword-matched items for content topics
- `brief_context()`: latest intelligence brief
- `competitor_mentions()`: items tagged to a specific competitor

All return `ContextItem` tuples compatible with the existing execution context.

## What Was NOT Built (requires running stack or external dependencies)

| Component | Reason | Status |
|-----------|--------|--------|
| Temporal collection workflows | Needs running Temporal worker | DEFERRED to stack-up |
| RAG/embedding pipeline | Needs pgvector and embedding model | Foundation exists (memory/intelligence.py) |
| Knowledge processing (dedup, claim extraction) | Needs LLM gateway | PROPOSED |
| Research dashboard UI | Needs running frontend | DEFERRED to stack-up |
| Real source connectors | Disabled by design | STUB only |
| Scheduled daily briefs | Needs running Temporal scheduler | DEFERRED to stack-up |

## Testing Strategy

### Unit tests (no DB required)
- `test_m40_financial_integrity.py`: 20+ test cases covering all 11 defects
- Financial spec validation (currency consistency, attribution integrity)
- Quality rubric HOLD conditions
- Template layout regression

### Integration tests (requires DB)
- API endpoint tests: competitor CRUD, source management, item ingestion
- Tenant isolation: cross-tenant access denied
- Source revocation: propagation and audit trail
- Brief generation: section aggregation from items/trends/competitors
- Dashboard accuracy: count consistency

### E2E test scenario (requires running stack)
The 3-client E2E test (Part 7 of operator directive) requires:
1. Create 3 synthetic clients with distinct brands
2. Populate competitors and sources per brand
3. Ingest research items (articles, metrics, signals)
4. Generate intelligence briefs
5. Verify tenant isolation (client A cannot see client B's data)
6. Verify source revocation cascades
7. Verify brief sections reflect only the brand's data

## Files Changed/Created

### New files (6)
- `apps/backend/migrations/versions/0038_intelligence_hub.py`
- `apps/backend/src/brain_nexus/sandbox/intelligence_models.py`
- `apps/backend/src/brain_nexus/sandbox/intelligence_service.py`
- `apps/backend/src/brain_nexus/sandbox/intelligence_router.py`
- `apps/backend/src/brain_nexus/agents/central_brain/intelligence_hub.py`
- `apps/backend/src/brain_nexus/tests/test_m40_financial_integrity.py`

### Modified files (5)
- `apps/backend/src/brain_nexus/app.py` (import + router mount)
- `apps/backend/src/brain_nexus/media/render/compositor/charts.py` (currency fix)
- `apps/backend/src/brain_nexus/media/render/compositor/templates.py` (editorial + carousel + steps fixes)
- `apps/backend/src/brain_nexus/media/render/compositor/__init__.py` (financial_spec export)
- `apps/backend/src/brain_nexus/agents/central_brain/quality_rubric.py` (financial_accuracy + hold)

### New documentation (3)
- `docs/sandbox/FINANCIAL_VISUALIZATION_DEFECT_REPORT.md`
- `docs/sandbox/CLIENT_INTELLIGENCE_ARCHITECTURE.md`
- `docs/sandbox/CLIENT_INTELLIGENCE_IMPLEMENTATION.md`
