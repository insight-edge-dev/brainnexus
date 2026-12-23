"""Client Intelligence & Research Hub Pydantic models (Mission 40, sandbox, pre-T00).

Typed request/response models for the Intelligence Hub API.
All models enforce tenant isolation through the router layer.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


# --- Competitor models ---

class CompetitorCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    display_name: str | None = None
    description: str = ""
    category: str = "general"
    website_url: str | None = None
    tags: list[str] = Field(default_factory=list)

class CompetitorUpdate(BaseModel):
    display_name: str | None = None
    description: str | None = None
    category: str | None = None
    website_url: str | None = None
    tags: list[str] | None = None
    status: Literal["active", "archived", "monitoring"] | None = None

class CompetitorResponse(BaseModel):
    competitor_id: uuid.UUID
    name: str
    display_name: str | None
    description: str
    category: str
    website_url: str | None
    tags: list[str]
    status: str
    created_at: datetime
    updated_at: datetime
    source_count: int = 0


# --- Research Source models ---

SOURCE_TYPES = (
    "rss_feed", "api_endpoint", "social_account", "web_page",
    "document", "manual_entry", "competitor_feed", "industry_report",
    "regulatory_filing", "news_aggregator", "podcast", "newsletter",
    "financial_data", "market_data", "custom",
)

class SourceCreate(BaseModel):
    source_type: Literal[
        "rss_feed", "api_endpoint", "social_account", "web_page",
        "document", "manual_entry", "competitor_feed", "industry_report",
        "regulatory_filing", "news_aggregator", "podcast", "newsletter",
        "financial_data", "market_data", "custom",
    ]
    name: str = Field(..., min_length=1, max_length=300)
    url: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    fetch_interval_minutes: int = Field(default=1440, ge=5, le=43200)
    competitor_ids: list[uuid.UUID] = Field(default_factory=list)

class SourceUpdate(BaseModel):
    name: str | None = None
    url: str | None = None
    config: dict[str, Any] | None = None
    status: Literal["active", "paused", "revoked", "pending_review"] | None = None
    fetch_interval_minutes: int | None = None

class SourceResponse(BaseModel):
    source_id: uuid.UUID
    source_type: str
    name: str
    url: str | None
    status: str
    last_fetched_at: datetime | None
    fetch_interval_minutes: int
    error_count: int
    created_at: datetime
    updated_at: datetime


# --- Research Item models ---

ITEM_TYPES = (
    "article", "social_post", "metric", "claim", "quote",
    "announcement", "product_update", "regulatory_change",
    "market_signal", "trend", "opportunity", "threat",
    "financial_data", "sentiment", "custom",
)

class ResearchItemCreate(BaseModel):
    item_type: Literal[
        "article", "social_post", "metric", "claim", "quote",
        "announcement", "product_update", "regulatory_change",
        "market_signal", "trend", "opportunity", "threat",
        "financial_data", "sentiment", "custom",
    ]
    title: str | None = None
    content: str | None = None
    url: str | None = None
    published_at: datetime | None = None
    source_id: uuid.UUID | None = None
    competitor_id: uuid.UUID | None = None
    tags: list[str] = Field(default_factory=list)
    extracted_data: dict[str, Any] = Field(default_factory=dict)
    synthetic: bool = True

class ResearchItemResponse(BaseModel):
    item_id: uuid.UUID
    item_type: str
    title: str | None
    content: str | None
    url: str | None
    published_at: datetime | None
    relevance_score: float
    sentiment: str | None
    tags: list[str]
    processing_status: str
    trust: str
    synthetic: bool
    created_at: datetime


# --- Intelligence Brief models ---

class BriefRequest(BaseModel):
    brief_type: Literal["daily", "weekly", "ad_hoc", "alert"] = "daily"
    title: str = Field(..., min_length=1, max_length=300)

class BriefResponse(BaseModel):
    brief_id: uuid.UUID
    brief_type: str
    title: str
    summary: str | None
    sections: list[dict[str, Any]]
    status: str
    generated_at: datetime | None
    synthetic: bool
    created_at: datetime


# --- Trend Signal models ---

SIGNAL_TYPES = (
    "trending_topic", "competitor_move", "market_shift",
    "audience_change", "regulatory_update", "opportunity",
    "threat", "seasonal", "viral", "custom",
)

class TrendSignalResponse(BaseModel):
    signal_id: uuid.UUID
    signal_type: str
    title: str
    description: str | None
    confidence: float
    urgency: str
    recommended_actions: list[dict[str, Any]]
    status: str
    expires_at: datetime | None
    synthetic: bool
    created_at: datetime


# --- Dashboard / aggregation models ---

class IntelligenceDashboard(BaseModel):
    competitor_count: int = 0
    source_count: int = 0
    active_sources: int = 0
    items_total: int = 0
    items_last_24h: int = 0
    items_last_7d: int = 0
    briefs_generated: int = 0
    active_trends: int = 0
    top_topics: list[dict[str, Any]] = Field(default_factory=list)
    sentiment_distribution: dict[str, int] = Field(default_factory=dict)
    source_health: list[dict[str, Any]] = Field(default_factory=list)
