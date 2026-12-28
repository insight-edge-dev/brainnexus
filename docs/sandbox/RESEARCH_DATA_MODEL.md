# Research Data Model

Mission 40 Part 9 deliverable · 2026-12-23 · Branch: `development/dec21-home`

## Overview

The Client Intelligence & Research Hub data model consists of 8 tables in the
`public` schema, all with forced Row-Level Security (RLS). Migration:
`0038_intelligence_hub.py` (down revision: `0037_media_artifacts`).

## Entity-Relationship Diagram

```
┌─────────────┐       ┌───────────────────┐       ┌─────────────────┐
│ competitors │──M:N──│ competitor_sources │──M:N──│ research_sources │
│             │       └───────────────────┘       │                 │
│ tenant_id   │                                   │ tenant_id       │
│ brand_id    │                                   │ source_type     │
│ name        │       ┌───────────────────┐       │ status          │
│ description │       │ source_revocations│◄──────│ fetch_interval  │
│ website     │       │                   │       └─────────────────┘
│ status      │       │ source_id         │              │
│ tags[]      │       │ reason            │              │
└──────┬──────┘       │ revoked_by        │       ┌──────┴──────────┐
       │              └───────────────────┘       │ research_items  │
       │                                          │                 │
       └──────────────────────────────────────────│ competitor_id   │
                                                  │ source_id       │
                                                  │ item_type       │
                                                  │ trust_score     │
                                                  │ sentiment       │
                                                  │ tags[]          │
                                                  │ synthetic       │
                                                  └──────┬──────────┘
                                                         │
       ┌─────────────────────┐                           │
       │ research_collections│◄──────────────────────────┘
       │                     │                    (collection_id FK)
       │ tenant_id           │
       │ brand_id            │
       │ collection_type     │
       │ status              │
       └─────────────────────┘

       ┌────────────────────┐       ┌──────────────┐
       │ intelligence_briefs│       │ trend_signals │
       │                    │       │              │
       │ tenant_id          │       │ tenant_id    │
       │ brand_id           │       │ brand_id     │
       │ brief_type         │       │ signal_type  │
       │ sections (JSONB)   │       │ confidence   │
       │ status             │       │ urgency      │
       └────────────────────┘       │ status       │
                                    └──────────────┘
```

## Table Details

### competitors
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK, default gen_random_uuid() |
| tenant_id | UUID | NOT NULL, RLS policy |
| brand_id | UUID | NOT NULL |
| name | VARCHAR(200) | NOT NULL |
| description | TEXT | |
| website | VARCHAR(500) | |
| status | VARCHAR(20) | CHECK (active/archived/monitoring) |
| tags | JSONB | DEFAULT '[]' |
| created_at | TIMESTAMPTZ | DEFAULT now() |
| updated_at | TIMESTAMPTZ | DEFAULT now() |

**Unique**: (tenant_id, brand_id, name)
**Index**: (tenant_id, brand_id, status)

### research_sources
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| tenant_id | UUID | NOT NULL, RLS policy |
| name | VARCHAR(200) | NOT NULL |
| source_type | VARCHAR(50) | CHECK (14 types) |
| url | VARCHAR(2000) | |
| config | JSONB | DEFAULT '{}' |
| status | VARCHAR(20) | CHECK (active/paused/revoked/archived) |
| fetch_interval_minutes | INTEGER | DEFAULT 1440 |
| last_fetched_at | TIMESTAMPTZ | |
| created_at | TIMESTAMPTZ | DEFAULT now() |

**Index**: (tenant_id, source_type, status)

### competitor_sources (join table)
| Column | Type | Constraints |
|---|---|---|
| competitor_id | UUID | FK → competitors(id) ON DELETE CASCADE |
| source_id | UUID | FK → research_sources(id) ON DELETE CASCADE |

**PK**: (competitor_id, source_id)

### research_collections
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| tenant_id | UUID | NOT NULL, RLS policy |
| brand_id | UUID | NOT NULL |
| collection_type | VARCHAR(50) | CHECK (manual/scheduled/triggered) |
| status | VARCHAR(20) | CHECK (pending/running/completed/failed) |
| started_at | TIMESTAMPTZ | |
| completed_at | TIMESTAMPTZ | |
| item_count | INTEGER | DEFAULT 0 |
| error_message | TEXT | |
| created_at | TIMESTAMPTZ | DEFAULT now() |

### research_items
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| tenant_id | UUID | NOT NULL, RLS policy |
| brand_id | UUID | NOT NULL |
| source_id | UUID | FK → research_sources(id) |
| collection_id | UUID | FK → research_collections(id) |
| competitor_id | UUID | FK → competitors(id) |
| item_type | VARCHAR(50) | CHECK (15 types) |
| title | VARCHAR(500) | NOT NULL |
| content | TEXT | |
| url | VARCHAR(2000) | |
| published_at | TIMESTAMPTZ | |
| trust_score | FLOAT | CHECK (0..1) |
| sentiment | VARCHAR(20) | CHECK (positive/negative/neutral/mixed) |
| tags | JSONB | DEFAULT '[]' |
| processing_status | VARCHAR(20) | CHECK (pending/processing/processed/failed) |
| synthetic | BOOLEAN | DEFAULT true |
| created_at | TIMESTAMPTZ | DEFAULT now() |

**Index**: (tenant_id, brand_id, item_type)
**Index**: (tenant_id, brand_id, competitor_id)

### intelligence_briefs
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| tenant_id | UUID | NOT NULL, RLS policy |
| brand_id | UUID | NOT NULL |
| brief_type | VARCHAR(20) | CHECK (daily/weekly/ad_hoc/alert) |
| title | VARCHAR(300) | NOT NULL |
| sections | JSONB | NOT NULL |
| status | VARCHAR(20) | CHECK (draft/generated/reviewed/archived) |
| generated_at | TIMESTAMPTZ | DEFAULT now() |
| reviewed_by | VARCHAR(200) | |
| reviewed_at | TIMESTAMPTZ | |

### trend_signals
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| tenant_id | UUID | NOT NULL, RLS policy |
| brand_id | UUID | NOT NULL |
| signal_type | VARCHAR(50) | CHECK (10 types) |
| title | VARCHAR(300) | NOT NULL |
| description | TEXT | |
| confidence | FLOAT | CHECK (0..1) |
| urgency | VARCHAR(20) | CHECK (low/medium/high/critical) |
| related_items | JSONB | DEFAULT '[]' |
| status | VARCHAR(20) | CHECK (active/acknowledged/resolved/expired) |
| detected_at | TIMESTAMPTZ | DEFAULT now() |

### source_revocations
| Column | Type | Constraints |
|---|---|---|
| id | UUID | PK |
| source_id | UUID | FK → research_sources(id) |
| tenant_id | UUID | NOT NULL, RLS policy |
| reason | TEXT | NOT NULL |
| revoked_by | VARCHAR(200) | NOT NULL |
| revoked_at | TIMESTAMPTZ | DEFAULT now() |

## RLS Policies

Every data table has an identical RLS policy:

```sql
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY {table}_tenant_isolation ON {table}
    USING (tenant_id = current_setting('app.current_tenant')::uuid);
```

## Signal Types (trend_signals)

| Signal | Description |
|---|---|
| `trending_topic` | Topic gaining traction in industry |
| `competitor_move` | Notable competitor action |
| `market_shift` | Market dynamics change |
| `regulatory_change` | New regulation or policy |
| `sentiment_shift` | Audience sentiment change |
| `content_gap` | Underserved content opportunity |
| `viral_content` | Viral content in the industry |
| `price_movement` | Significant price/valuation change |
| `partnership` | New partnership or alliance |
| `emerging_trend` | Early-stage emerging trend |

## Item Types (research_items)

| Type | Description |
|---|---|
| `article`, `blog_post` | Written content |
| `social_post`, `video`, `podcast` | Media content |
| `press_release`, `news` | Official communications |
| `report`, `whitepaper` | Research publications |
| `filing`, `patent` | Regulatory/IP documents |
| `review`, `job_posting` | Market signals |
| `product_update`, `event` | Business events |
| `custom` | User-defined |
