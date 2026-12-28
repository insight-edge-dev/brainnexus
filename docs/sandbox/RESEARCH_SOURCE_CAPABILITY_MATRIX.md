# Research Source Capability Matrix

Mission 40 Part 9 deliverable · 2026-12-23 · Branch: `development/dec21-home`

## Source Types (Intelligence Hub)

The Intelligence Hub supports 14 research source types. Each source is tenant-scoped
with forced RLS and tracks fetch interval, health status, and revocation history.

| Source Type | Description | Collection Method | Trust Level | Status |
|---|---|---|---|---|
| `rss_feed` | RSS/Atom news feeds, calendar files | Test data; or the real feed (`collector` `rss`, Mission 46), switched off as shipped: see M38_EGRESS_AND_REVOCATION.md | Medium | IMPLEMENTED (not yet read against a real publisher) |
| `api_endpoint` | External API data source | API polling (mock only) | Medium-High | IMPLEMENTED |
| `social_account` | Social platform monitoring | API polling (mock only) | Low-Medium | IMPLEMENTED |
| `web_page` | Web page content source | Fetch (synthetic only) | Low-Medium | IMPLEMENTED |
| `document` | Uploaded document source | Manual upload | Medium-High | IMPLEMENTED |
| `manual_entry` | Manual data entry | Manual | Varies | IMPLEMENTED |
| `competitor_feed` | Competitor-specific feed | Scheduled fetch (synthetic) | Medium | IMPLEMENTED |
| `industry_report` | Published industry reports | Manual upload / reference | High | IMPLEMENTED |
| `regulatory_filing` | Regulatory filings | Manual reference | High | IMPLEMENTED |
| `news_aggregator` | News aggregation service | API (mock only) | Medium | IMPLEMENTED |
| `podcast` | Podcast/video transcripts | Manual upload | Medium | IMPLEMENTED |
| `newsletter` | Newsletter content | Subscription (synthetic) | Medium | IMPLEMENTED |
| `financial_data` | Financial data feeds | API (mock only) | High | IMPLEMENTED |
| `market_data` | Market statistics and benchmarks | API (mock only) | High | IMPLEMENTED |
| `custom` | User-defined source type | Manual | Varies | IMPLEMENTED |

## Collection Pipeline

```
Source Registry → Scheduled Collection → Raw Items → Processing Pipeline
     ↓                    ↓                  ↓              ↓
  Revocation         Synthetic only     Dedup + Trust   Trend Detection
  Tracking          (no real fetch)      Scoring         Signal Extraction
```

### Processing Status Flow

```
pending → processing → processed → archived
                ↓
              failed
```

### Trust Scoring

| Level | Range | Description |
|---|---|---|
| Verified | 0.8-1.0 | Official filings, regulatory sources |
| Reliable | 0.6-0.8 | Established publications, industry reports |
| Moderate | 0.4-0.6 | News feeds, press releases |
| Low | 0.0-0.4 | Social media, blogs, unverified sources |

All items in sandbox carry `synthetic: true`. Trust scoring is deterministic
(source type → base score), not ML-based.

## Competitor Management

| Feature | Status | Notes |
|---|---|---|
| Competitor CRUD | IMPLEMENTED | Tenant-scoped, brand-level |
| Source linking (many-to-many) | IMPLEMENTED | Via `competitor_sources` join table |
| Activity monitoring | IMPLEMENTED | Research items tagged to competitors |
| Competitive intelligence briefs | IMPLEMENTED | Via `intelligence_briefs` table |
| Soft-delete (archive) | IMPLEMENTED | Status → `archived`, not hard delete |

## Central Brain Integration

4 context providers connect research data to the content pipeline:

| Provider | Function | Input | Output |
|---|---|---|---|
| `research_context_for_brand` | Full brand research context | brand_id | competitors + trends + items + source health |
| `evidence_for_topic` | Topic-specific evidence | topic keyword | Matching research items |
| `brief_context` | Latest intelligence brief | brand_id | Most recent brief content |
| `competitor_mentions` | Competitor-specific items | competitor_id | Tagged research items |

## Security Model

- **Forced RLS** on all 8 intelligence tables
- **Tenant isolation**: `tenant_id = current_setting('app.current_tenant')::uuid`
- **Write roles**: `publisher`, `brand_editor`, `platform_admin`
- **Source revocation**: Audit trail in `source_revocations` table with reason and actor
- **Synthetic marking**: All sandbox items carry `synthetic: true`

## Limitations (sandbox)

- No real external data collection
- No real RSS/API fetching
- No real web scraping
- Trend detection is rule-based, not ML
- Trust scoring is deterministic, not adaptive
- No real-time streaming
- Intelligence brief generation uses template logic, not LLM summarization
