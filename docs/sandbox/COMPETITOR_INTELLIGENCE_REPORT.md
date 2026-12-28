# Competitor Intelligence Report

Mission 40 Part 9 deliverable · 2026-12-23 · Branch: `development/dec21-home`

## Capability Summary

The Client Intelligence & Research Hub provides a complete competitive intelligence
framework within the multi-tenant SaaS architecture. All operations are tenant-scoped
with forced RLS; no data leaks between clients or brands.

## Competitor Management Features

### CRUD Operations
| Operation | Endpoint | Method | Status |
|---|---|---|---|
| List competitors | `/sandbox/v1/intelligence/brands/{id}/competitors` | GET | IMPLEMENTED |
| Get competitor | `/sandbox/v1/intelligence/brands/{id}/competitors/{cid}` | GET | IMPLEMENTED |
| Create competitor | `/sandbox/v1/intelligence/brands/{id}/competitors` | POST | IMPLEMENTED |
| Update competitor | `/sandbox/v1/intelligence/brands/{id}/competitors/{cid}` | PATCH | IMPLEMENTED |
| Archive competitor | `/sandbox/v1/intelligence/brands/{id}/competitors/{cid}` | DELETE | IMPLEMENTED |

### Competitor Data Model
- **Name** (unique per tenant+brand)
- **Description** — positioning, market segment
- **Website** — competitor URL (reference only, no scraping)
- **Status** — active / archived / monitoring
- **Tags** — JSONB array for flexible categorization
- **Source links** — many-to-many with research sources

### Intelligence Gathering

Research items can be tagged to competitors via `competitor_id`. The service
aggregates:
- Item count by competitor
- Sentiment distribution (positive/negative/neutral/mixed)
- Activity timeline
- Topic/keyword concentration

### Central Brain Integration

`competitor_mentions(brand_id, competitor_id)` returns all research items tagged
to a specific competitor, enabling the content pipeline to reference competitive
positioning when generating content.

## Competitive Intelligence Briefs

Intelligence briefs aggregate competitive data into actionable summaries:

### Brief Types
| Type | Trigger | Content |
|---|---|---|
| Daily | Scheduled (synthetic in sandbox) | Last 24h activity summary |
| Weekly | Scheduled | Week trends, competitor moves |
| Ad-hoc | On-demand via API | Custom analysis request |
| Alert | Trend signal trigger | Urgent competitive movement |

### Brief Sections (JSONB)
```json
{
  "summary": "Overview of competitive landscape changes",
  "competitor_activity": [
    {"competitor": "Comp A", "items": 5, "sentiment": "neutral"}
  ],
  "trend_signals": [
    {"type": "competitor_move", "title": "...", "urgency": "medium"}
  ],
  "recommendations": ["Action items derived from analysis"]
}
```

### Brief Review Workflow
```
draft → generated → reviewed → archived
```
Briefs require human review before distribution. The `reviewed_by` field
records the named reviewer (AI review does not substitute).

## Trend Signal Detection

### Signal Types
| Signal | Detection Method | Urgency Default |
|---|---|---|
| Competitor move | Item volume spike for competitor | Medium |
| Content gap | Topic without competitor coverage | Low |
| Market shift | Multiple items in same category | Medium |
| Sentiment shift | Sentiment distribution change | High |
| Viral content | High engagement signals | Medium |

### Confidence Scoring
- 0.0-0.3: Weak signal (may be noise)
- 0.3-0.6: Moderate signal (worth monitoring)
- 0.6-0.8: Strong signal (action recommended)
- 0.8-1.0: Very strong signal (immediate attention)

## Source Revocation

When a source is compromised or no longer trusted:
1. Source status set to `revoked`
2. Audit record created in `source_revocations` with reason and actor
3. Future items from this source are rejected
4. Existing items retain their data but source health is flagged

## Security Considerations

- **No cross-tenant access**: RLS enforced at database level
- **No cross-brand access**: Service layer enforces brand_id scoping
- **Write role check**: Only `publisher`, `brand_editor`, `platform_admin`
- **No real external data**: Sandbox mode — all items synthetic
- **No unauthorized scraping**: External collection requires separate authorization
- **Revocation audit trail**: Every revocation is recorded with actor and reason

## Integration with Creative Pipeline

The Intelligence Hub feeds into the creative production system:

```
Intelligence Hub                Creative Pipeline
─────────────────              ─────────────────
research_context   ──────►    CreativeBrief
  (competitors)                   ↓
  (trends)                   ArtDirection
  (evidence)                     ↓
                            ProductionScript
                                 ↓
                            Deliverables
```

This connection ensures content is informed by competitive intelligence
rather than produced in isolation.

## Limitations (sandbox)

1. No real competitor data collection
2. Trend detection is rule-based, not ML-powered
3. Brief generation uses template logic
4. No real-time monitoring
5. All items are synthetic
6. No NLP-based entity extraction
7. No automated competitive benchmarking
