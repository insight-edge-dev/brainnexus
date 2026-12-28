"""Client Intelligence & Research Hub Pydantic models (Mission 40, sandbox, pre-T00).

Typed request/response models for the Intelligence Hub API.
All models enforce tenant isolation through the router layer.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from brain_nexus.agents.central_brain.opportunity_engines import Decision, Gate
from brain_nexus.core.contracts import UtcTimestamp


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
    # Mission 40 recovery PA (0040)
    "website", "youtube_channel", "whatsapp_channel",
)
SourceType = Literal[
    "rss_feed", "api_endpoint", "social_account", "web_page",
    "document", "manual_entry", "competitor_feed", "industry_report",
    "regulatory_filing", "news_aggregator", "podcast", "newsletter",
    "financial_data", "market_data", "custom",
    "website", "youtube_channel", "whatsapp_channel",
]
# ``fixture``: deterministic SYNTHETIC collector; ``manual``: entries imported by a person (never fetched);
# ``rss`` / ``youtube_api`` / ``website_fetch``: real collectors, shipped DISABLED (every fetch fails closed).
CollectorKind = Literal["fixture", "manual", "rss", "youtube_api", "website_fetch"]
PermissionBasis = Literal["own_property", "public_api_terms", "licensed", "client_supplied"]
_SNAKE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")


def _snake_keys(v: Any, depth: int = 0) -> Any:
    """Source config is echoed on the wire: every key snake_case at any depth, bounded depth and size."""
    if depth > 4:
        raise ValueError("config nests too deeply (max 4 levels)")
    if isinstance(v, dict):
        if len(v) > 50:
            raise ValueError("config has too many keys (max 50)")
        for k, x in v.items():
            if not isinstance(k, str) or not _SNAKE.match(k) or k.endswith(("_at", "_until")):
                raise ValueError(f"config key {k!r} must be snake_case and must not end in _at/_until")
            _snake_keys(x, depth + 1)
    elif isinstance(v, list):
        if len(v) > 100:
            raise ValueError("config list too long (max 100)")
        for x in v:
            _snake_keys(x, depth + 1)
    return v


def _http_url(v: str | None) -> str | None:
    if v is None or v == "":
        return None
    v = v.strip()
    if len(v) > 2000 or not re.match(r"^https?://[^\s]+$", v):
        raise ValueError("url must be an http(s) URL without spaces (max 2000 characters)")
    return v


class SourceCreate(BaseModel):
    source_type: SourceType
    name: str = Field(..., min_length=1, max_length=300)
    url: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    fetch_interval_minutes: int = Field(default=1440, ge=5, le=43200)
    competitor_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    # Mission 40 recovery PA: collection settings. ``collector`` None -> ``manual`` for manual_entry/document,
    # ``fixture`` otherwise. A non-manual collector needs a ``permission_basis`` (checked by the service: 422).
    collector: CollectorKind | None = None
    permission_basis: PermissionBasis | None = None
    ai_use: Literal["allowed", "refused"] | None = None  # may AI read it? None: nobody said it yet, so it does not (TR15-01)
    ai_use_note: str | None = Field(default=None, max_length=1000)
    backfill_days: int = Field(default=14, ge=1, le=90)
    retention_days: int = Field(default=180, ge=1, le=3650)
    # Sandbox test cadence (seconds) for the Temporal schedule; refused in staging/production (422).
    sandbox_interval_seconds: Literal[30, 60] | None = None

    @field_validator("url")
    @classmethod
    def check_url(cls, v: str | None) -> str | None:
        return _http_url(v)

    @field_validator("config")
    @classmethod
    def check_config(cls, v: dict[str, Any]) -> dict[str, Any]:
        return _snake_keys(v)


class SourceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    url: str | None = None
    config: dict[str, Any] | None = None
    status: Literal["active", "paused", "revoked", "pending_review"] | None = None
    fetch_interval_minutes: int | None = Field(default=None, ge=5, le=43200)
    collector: CollectorKind | None = None
    permission_basis: PermissionBasis | None = None
    backfill_days: int | None = Field(default=None, ge=1, le=90)
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    sandbox_interval_seconds: Literal[0, 30, 60] | None = None  # 0 removes the sandbox cadence

    @field_validator("url")
    @classmethod
    def check_url(cls, v: str | None) -> str | None:
        return _http_url(v)

    @field_validator("config")
    @classmethod
    def check_config(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        return None if v is None else _snake_keys(v)


class SourceBulkCreate(BaseModel):
    """Register several sources at once (pasted rows). All or nothing: one invalid row refuses the whole request."""
    sources: list[SourceCreate] = Field(..., min_length=1, max_length=50)


class ManualEntry(BaseModel):
    """One entry a person pastes into a ``manual`` source (``mode=manual``). Kept as raw evidence as received."""
    title: str = Field(..., min_length=1, max_length=300)
    content: str = Field(default="", max_length=8000)
    url: str | None = None
    published_at: UtcTimestamp | None = None
    tags: list[str] = Field(default_factory=list, max_length=10)
    item_type: Literal[
        "article", "social_post", "metric", "claim", "quote", "announcement", "product_update",
        "regulatory_change", "market_signal", "trend", "opportunity", "threat", "financial_data",
        "sentiment", "custom", "video",
    ] | None = None
    format: str | None = Field(default=None, max_length=40)
    synthetic: bool = True

    @field_validator("url")
    @classmethod
    def check_url(cls, v: str | None) -> str | None:
        return _http_url(v)


class CollectRequest(BaseModel):
    """``incremental``: from the source cursor (bounded by ``backfill_days``); ``backfill``: the last ``days``
    (at most the source's ``backfill_days``); ``manual``: import ``entries`` into a manual source."""
    mode: Literal["incremental", "backfill", "manual"] = "incremental"
    days: int | None = Field(default=None, ge=1, le=90)
    entries: list[ManualEntry] = Field(default_factory=list, max_length=50)


class CollectionRun(BaseModel):
    collection_id: uuid.UUID
    source_id: uuid.UUID | None
    status: str
    mode: str | None
    trigger: str | None
    collector: str | None
    items_collected: int | None
    items_processed: int | None
    new_count: int
    duplicate_count: int
    rejected_count: int
    quarantined_count: int
    cursor_before: dict[str, Any] | None
    cursor_after: dict[str, Any] | None
    window_start: UtcTimestamp | None
    window_end: UtcTimestamp | None
    error_code: str | None
    error_detail: str | None
    temporal_workflow_id: str | None
    idempotency_key: str | None
    actor_id: str | None
    synthetic: bool
    detail: dict[str, Any]
    started_at: UtcTimestamp | None
    completed_at: UtcTimestamp | None
    created_at: UtcTimestamp
    duplicate: bool = False  # true when an idempotent retry returned an earlier run


class RawEvidenceView(BaseModel):
    raw_evidence_id: uuid.UUID
    source_id: uuid.UUID
    collection_id: uuid.UUID
    collector: str
    content_type: str
    payload: str  # exactly as received (text); never parsed into the wire
    payload_sha256: str
    external_ref: str | None
    synthetic: bool
    received_at: UtcTimestamp
    expires_at: UtcTimestamp | None


class ItemSourceRef(BaseModel):
    source_id: uuid.UUID
    name: str
    source_type: str
    collector: str
    permission_basis: str | None
    status: str


class ItemKnowledgeRef(BaseModel):
    chunk_id: uuid.UUID
    status: str | None  # PENDING until a human reviews it; None when the chunk is not visible


class ResearchItemDetail(BaseModel):
    item: dict[str, Any]
    raw_evidence: RawEvidenceView | None
    raw_evidence_state: Literal["present", "expired", "not_recorded"]
    source: ItemSourceRef | None
    knowledge: ItemKnowledgeRef | None


class SourceBulkResult(BaseModel):
    count: int
    created: list[dict[str, Any]]


class SourceRevokeResult(BaseModel):
    status: str
    source_id: uuid.UUID
    already_revoked: bool
    items_revoked: int
    raw_evidence_deleted: int
    signals_expired: int
    knowledge_revoked: int
    schedule_state: str


class ScheduleAction(BaseModel):
    scheduled_at: UtcTimestamp | None = None
    started_at: UtcTimestamp | None = None
    workflow_id: str | None = None


class TemporalScheduleView(BaseModel):
    temporal_schedule_id: str
    state: str  # present | paused | absent | unknown (Temporal unreachable: reported, never invented)
    note: str | None = None
    task_queue: str | None = None
    next_action_times: list[UtcTimestamp] = Field(default_factory=list)
    recent_actions: list[ScheduleAction] = Field(default_factory=list)
    num_actions: int | None = None
    error: str | None = None


class ScheduleStatus(BaseModel):
    source_id: uuid.UUID
    temporal_schedule_id: str
    desired_state: str  # active | paused | absent (deterministic from status + collector)
    recorded_state: str  # last sync outcome: pending | synced | paused | absent | error | sync_disabled
    schedule_error: str | None
    schedule_synced_at: UtcTimestamp | None
    interval_seconds: int
    sandbox_cadence: bool
    sync_enabled: bool
    temporal: TemporalScheduleView | None
    synthetic: bool


class ReconcileItem(BaseModel):
    source_id: uuid.UUID
    action: str
    state: str
    error: str | None = None
    orphan: bool = False


class ReconcileReport(BaseModel):
    created: int
    updated: int
    deleted: int
    absent: int
    errors: int
    sync_enabled: bool
    items: list[ReconcileItem]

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
    ai_use: Literal["allowed", "refused"] | None = None  # only without a source; otherwise the answer stands on the source
    ai_use_note: str | None = Field(default=None, max_length=1000)
    synthetic: bool = True

    @field_validator("extracted_data")
    @classmethod
    def check_extracted_data(cls, v: dict[str, Any]) -> dict[str, Any]:
        """Echoed on the wire (Mission 40 recovery PA): snake_case keys, no ``_at``/``_until`` keys, bounded."""
        return _snake_keys(v)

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
    # Mission 40 recovery PA: collection health
    quarantined_items: int = 0
    synthetic_items: int = 0
    collections_last_24h: int = 0
    failed_collections_last_7d: int = 0
    freshness_counts: dict[str, int] = Field(default_factory=dict)


# --- Mission 40 recovery PA: deterministic analysis, retention, promotion -----------------------------------------

class AnalysisRequest(BaseModel):
    window_days: int = Field(default=7, ge=1, le=30)


class BriefReviewRequest(BaseModel):
    decision: Literal["reviewed", "rejected"]
    note: str = Field(default="", max_length=500)


class TrendComponents(BaseModel):
    volume: float
    growth: float
    source_breadth: float
    competitor_breadth: float


class TrendTopic(BaseModel):
    topic: str
    label: str
    current_count: int
    previous_count: int | None  # None: not enough history to report the previous window
    sources: int
    competitors: int
    evidence_item_ids: list[str]
    synthetic: bool
    direction: str  # new | rising | steady | falling | insufficient_history
    growth: float | None
    confidence: float | None
    components: TrendComponents | None


class TrendReport(BaseModel):
    status: Literal["ok", "INSUFFICIENT_HISTORY"]
    window_days: int
    history_days: int
    required_history_days: int
    current_window_start: UtcTimestamp
    previous_window_start: UtcTimestamp
    window_end: UtcTimestamp
    min_items: int
    formula: str
    topics: list[TrendTopic]


class OpportunityComponents(BaseModel):
    evidence: float
    competitor_coverage: float
    recency: float
    gap: float | None  # None: the brand's own coverage is not reported (no own_property source)


class Opportunity(BaseModel):
    topic: str
    label: str
    score: float
    engine: str  # which of the twenty engines found it (``opportunity_engines``)
    confidence: float
    decision: Decision
    gates: list[Gate]
    components: OpportunityComponents
    external_count: int
    own_count: int | None
    competitors: list[str]
    evidence_item_ids: list[str]
    latest_published_at: UtcTimestamp
    rationale: str
    synthetic: bool


class OpportunityReport(BaseModel):
    window_days: int
    own_coverage_basis: Literal["own_property_sources", "not_reported"]
    formula: str
    opportunities: list[Opportunity]


class TypeCount(BaseModel):
    item_type: str
    count: int
    share: float


class TopicCount(BaseModel):
    topic: str
    label: str
    count: int
    share: float


class FormatCount(BaseModel):
    format: str
    count: int
    share: float


class PatternCount(BaseModel):
    pattern: str
    count: int
    share: float


class KindCount(BaseModel):
    kind: str
    count: int
    share: float


class WeekCount(BaseModel):
    week_start: str  # ISO date of the week's Monday
    count: int


class Cadence(BaseModel):
    items_per_week: float
    median_gap_hours: float | None  # None: a single item, no gap to measure


class LatestItem(BaseModel):
    item_id: uuid.UUID
    title: str
    item_type: str
    format: str | None
    published_at: UtcTimestamp


class SourceFreshnessRef(BaseModel):
    source_id: uuid.UUID
    name: str
    source_type: str
    status: str
    freshness: str


class CompetitorAnalysis(BaseModel):
    competitor_id: uuid.UUID
    name: str
    window_days: int
    status: Literal["ok", "no_data"]
    item_count: int
    sources: list[SourceFreshnessRef]
    by_type: list[TypeCount]
    by_week: list[WeekCount]
    top_topics: list[TopicCount]
    formats: list[FormatCount]
    hook_patterns: list[PatternCount]
    cta_kinds: list[KindCount]
    cadence: Cadence | None
    latest_items: list[LatestItem]
    usage: str
    synthetic: bool


class CreativeFormat(BaseModel):
    format: str
    count: int
    competitor_count: int
    median_duration_seconds: int | None
    median_chapters: int | None
    median_slides: int | None
    median_reading_minutes: int | None
    hook_patterns: list[PatternCount]
    cta_kinds: list[KindCount]
    example_item_ids: list[str]
    synthetic: bool


class CreativeReferenceReport(BaseModel):
    window_days: int
    item_count: int
    usage: str
    formats: list[CreativeFormat]
    hook_patterns: list[PatternCount]
    cta_kinds: list[KindCount]


class FreshnessSource(BaseModel):
    source_id: uuid.UUID
    name: str
    source_type: str
    collector: str
    status: str
    freshness: str
    last_collected_at: UtcTimestamp | None
    age_seconds: int | None
    interval_seconds: int
    fresh_within_seconds: int
    stale_after_seconds: int
    error_count: int
    schedule_state: str | None
    last_run_status: str | None
    last_error_code: str | None


class FreshnessCount(BaseModel):
    freshness: str
    count: int


class FreshnessReport(BaseModel):
    generated_at: UtcTimestamp
    sources: list[FreshnessSource]
    summary: list[FreshnessCount]
    rule: str


class RetentionResult(BaseModel):
    applied_at: UtcTimestamp
    raw_evidence_deleted: int
    items_deleted: int
    promoted_items_kept: int
    signals_expired: int


class PromoteResult(BaseModel):
    item_id: uuid.UUID
    knowledge_chunk_id: uuid.UUID
    approval_state: str  # PENDING until an independent human review
    duplicate: bool
    chunks: int


class AnalysisRunResult(BaseModel):
    generated_at: UtcTimestamp
    window_days: int
    items_analyzed: int
    trends: TrendReport
    opportunities: OpportunityReport
    signals_created: int
    signals_expired: int


# --- Mission 40 recovery PA: wire views of the stored rows (typed for the generated client) ------------------------
# ``extra="allow"``: every stored column is still returned; the declared fields are the ones the console relies on.

class _Row(BaseModel):
    model_config = ConfigDict(extra="allow")


class CompetitorOut(_Row):
    competitor_id: uuid.UUID
    tenant_id: str
    brand_id: str
    name: str
    display_name: str | None = None
    description: str | None = None
    category: str | None = None
    website_url: str | None = None
    tags: list[str] | None = None
    status: str
    source_count: int = 0
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class FeedState(BaseModel):
    """Mission 46: whether the feed of a source is read, and what is missing."""
    state: Literal["ready", "waiting", "off", "no_record", "host_not_listed", "no_address"]
    sentence: str
    approved_at: UtcTimestamp | None = None
    may_approve: bool  # this person may be the second one


class FeedApproval(BaseModel):
    url: str = Field(..., min_length=1, max_length=2048)  # the address the person looked at


class SourceOut(_Row):
    source_id: uuid.UUID
    tenant_id: str
    brand_id: str
    source_type: str
    name: str
    url: str | None = None
    config: dict[str, Any] | None = None
    status: str
    collector: str
    permission_basis: str | None = None
    backfill_days: int
    retention_days: int
    fetch_interval_minutes: int | None = None
    sandbox_interval_seconds: int | None = None
    error_count: int | None = None
    last_collected_at: UtcTimestamp | None = None
    schedule_state: str
    schedule_error: str | None = None
    schedule_synced_at: UtcTimestamp | None = None
    freshness: str  # fresh | aging | stale | never_collected | manual | collector_disabled | revoked
    synthetic: bool  # true for the SYNTHETIC fixture collector
    feed: FeedState | None = None  # only for a source that reads a feed
    created_at: UtcTimestamp
    updated_at: UtcTimestamp


class ResearchItemOut(_Row):
    item_id: uuid.UUID
    tenant_id: str
    brand_id: str
    source_id: uuid.UUID | None = None
    competitor_id: uuid.UUID | None = None
    collection_id: uuid.UUID | None = None
    item_type: str
    title: str | None = None
    content: str | None = None
    url: str | None = None
    published_at: UtcTimestamp | None = None
    collected_at: UtcTimestamp | None = None
    expires_at: UtcTimestamp | None = None
    relevance_score: float | None = None
    sentiment: str | None = None
    tags: list[str] | None = None
    extracted_data: dict[str, Any] | None = None
    processing_status: str
    trust: str
    synthetic: bool
    knowledge_chunk_id: uuid.UUID | None = None
    created_at: UtcTimestamp


class BriefOut(_Row):
    brief_id: uuid.UUID
    brief_type: str
    title: str
    summary: str | None = None
    sections: list[dict[str, Any]] | None = None
    item_ids: list[str] | None = None
    status: str  # generated until a person reviews it (reviewed) or rejects it (archived)
    generated_at: UtcTimestamp | None = None
    # Mission 41 Lane G (R16-02): who requested the brief; that person can never review it. None = generated before
    # requesters were recorded (such a brief cannot be reviewed: REQUESTER_UNKNOWN).
    requested_by: str | None = None
    reviewed_by: str | None = None
    reviewed_at: UtcTimestamp | None = None
    synthetic: bool
    created_at: UtcTimestamp


class TrendSignalOut(_Row):
    signal_id: uuid.UUID
    signal_type: str
    title: str
    description: str | None = None
    confidence: float | None = None
    urgency: str | None = None
    source_items: list[Any] | None = None
    recommended_actions: list[dict[str, Any]] | None = None
    expires_at: UtcTimestamp | None = None
    status: str
    synthetic: bool
    metadata: dict[str, Any] | None = None
    created_at: UtcTimestamp
