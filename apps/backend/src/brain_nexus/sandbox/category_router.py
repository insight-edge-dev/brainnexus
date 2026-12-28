"""Mission 41 Lane D (operator-approved beyond RC4; OP-05, OP-06, OP-08, OP-09, OP-15, OP-17): category intelligence
API (sandbox, pre-T00). Migration ``0043_category_intelligence``. Not an RC4 requirement.

| Prefix | What | Who |
|---|---|---|
| ``/sandbox/v1/platform/taxonomy`` | taxonomy nodes (create / rename / move / retire / restore, versions), sandbox seed, client authorization matrix | human ``platform_admin`` (operator tenant) |
| ``/sandbox/v1/platform/clients/{tenant_id}/taxonomy`` | authorize / revoke a subtree for a client | platform admin |
| ``/sandbox/v1/platform/knowledge`` | shared industry knowledge (curated entry, independent review, revoke), promotion review queue, platform sources | platform admin |
| ``/sandbox/v1/clients/{tenant_id}/...`` | authorized taxonomy, brand niches, brand knowledge grants, private client intelligence, promotions (proposal + consent), client sources | tenant members read (client viewers too); human ``tenant_admin`` writes |
| ``/sandbox/v1/category-knowledge`` | the authorization-first composer, "why this topic" per execution, static URL check | the brand's own principals |
| ``/sandbox/v1/learning`` | Learning Center: versioned proposals, synthetic evaluation, independent approval, activation, rollback | internal principals of the brand (platform admin for shared) |
| ``/sandbox/v1/learning/proposals/from-execution`` | Mission 41 Lane G: one strategy proposal from an independently approved (GO) W16 / W18 result of the caller's own brand, citing the execution and its knowledge references (server-built); a proposal only | internal proposers of the brand |
| ``/sandbox/v1/learning/health-check`` | Mission 41 lane H: self-heal detection on the ACTIVE version; a fault opens one bounded repair proposal (``system:self-heal``), never a live patch | internal proposers of the brand (platform admin for shared) |

Authorization is decided server-side by the stores (deterministic code) and again by FORCE RLS in PostgreSQL; the API
only maps their refusals to the sandbox error body. Nothing here calls a provider, the network or a real collector.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.audit import AuditUnavailable
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, is_client_person, operator_tenant, require_client_admin, require_platform_admin
from brain_nexus.core.supplier_costs import without_amounts
from brain_nexus.core.taxonomy import LABEL, TaxonomyStore, brand_principal, db_message
from brain_nexus.memory import search, semantic
from brain_nexus.sandbox.models import ErrorBody
from brain_nexus.sandbox.second_person import SecondPerson
from brain_nexus.sandbox.service import SandboxError

STANDARD_ERRORS: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorBody, "description": "Bad request"},
    401: {"model": ErrorBody, "description": "Unauthenticated"},
    403: {"model": ErrorBody, "description": "Forbidden (role, scope, authorization or self-approval)"},
    404: {"model": ErrorBody, "description": "Not found (or outside the caller's scope)"},
    409: {"model": ErrorBody, "description": "Conflict (state, version, duplicate)"},
    422: {"model": ErrorBody, "description": "Validation failed"},
    429: {"model": ErrorBody, "description": "Rate limited"},
    503: {"model": ErrorBody, "description": "Audit or dependency unavailable"},
}
UUID_RE = r"^[0-9a-fA-F-]{36}$"
Reason = Field(min_length=3, max_length=500)


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


# ---- taxonomy -------------------------------------------------------------------------------------------------------
class TaxonomyNodeCreate(_In):
    level: Literal["industry", "category", "subcategory", "niche"]
    parent_id: str | None = Field(default=None, pattern=UUID_RE)
    slug: str = Field(min_length=1, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    keywords: list[str] = Field(default_factory=list, max_length=40)
    reason: str | None = Field(default=None, max_length=500)


class TaxonomyNodeUpdate(_In):
    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    slug: str | None = Field(default=None, min_length=1, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    description: str | None = Field(default=None, max_length=2000)
    keywords: list[str] | None = Field(default=None, max_length=40)
    reason: str | None = Field(default=None, max_length=500)


class TaxonomyNodeMove(_In):
    expected_version: int = Field(ge=1)
    parent_id: str = Field(pattern=UUID_RE)
    reason: str | None = Field(default=None, max_length=500)


class TaxonomyStatusChange(_In):
    expected_version: int = Field(ge=1)
    reason: str = Reason


class TaxonomyPathEntry(_Out):
    node_id: str
    name: str
    level: str


class TaxonomyNodeOut(_Out):
    node_id: str
    parent_id: str | None = None
    level: str
    slug: str
    name: str
    description: str | None = None
    keywords: list[str] = Field(default_factory=list)
    status: str
    effective_status: str
    version: int
    sandbox_seed: str | None = None
    path: list[TaxonomyPathEntry] = Field(default_factory=list)
    path_label: str
    created_by: str | None = None
    created_at: str | None = None
    updated_by: str | None = None
    updated_at: str | None = None
    retired_by: str | None = None
    retired_at: str | None = None


class TaxonomyNodeVersion(_Out):
    version: int
    action: str
    parent_id: str | None = None
    level: str
    slug: str
    name: str
    status: str
    actor_id: str
    reason: str | None = None
    created_at: str | None = None


class TaxonomyNodeDetail(TaxonomyNodeOut):
    children: list[TaxonomyNodeOut] = Field(default_factory=list)
    versions: list[TaxonomyNodeVersion] = Field(default_factory=list)


class TaxonomyNodeList(_Out):
    nodes: list[TaxonomyNodeOut]
    counts: dict[str, int]
    sandbox_seed_nodes: int
    label: str


class TaxonomySeedResult(_Out):
    seed_id: str
    created: int
    existing: int
    synthetic: bool
    label: str


class TaxonomyAuthorizationIn(_In):
    node_id: str = Field(pattern=UUID_RE)
    reason: str | None = Field(default=None, max_length=500)


class TaxonomyAuthorizationOut(_Out):
    authorization_id: str
    tenant_id: str
    node_id: str
    created: bool
    node: TaxonomyNodeOut


class TaxonomyReasonIn(_In):
    reason: str = Reason


class TaxonomyRevokeOut(_Out):
    authorization_id: str
    tenant_id: str
    node_id: str
    status: str


class TaxonomyAuthorizationCell(_Out):
    authorization_id: str
    tenant_id: str
    node_id: str
    granted_by: str
    granted_at: str | None = None
    reason: str | None = None
    path_label: str | None = None
    effective_status: str | None = None


class TaxonomyMatrix(_Out):
    clients: list[dict[str, Any]]
    authorizations: list[TaxonomyAuthorizationCell]
    nodes: list[TaxonomyNodeOut]
    label: str


class AuthorizedNode(TaxonomyNodeOut):
    authorization_id: str


class ClientTaxonomy(_Out):
    tenant_id: str
    authorizations: list[TaxonomyAuthorizationCell]
    nodes: list[AuthorizedNode]
    label: str


class BrandNichesIn(_In):
    node_ids: list[str] = Field(default_factory=list, max_length=12)
    primary_node_id: str | None = Field(default=None, pattern=UUID_RE)


class NicheSelection(_Out):
    selection_id: str
    node_id: str
    is_primary: bool
    selected_by: str
    selected_at: str | None = None
    node: TaxonomyNodeOut | None = None
    usable: bool
    unusable_reason: str | None = None


class BrandNiches(_Out):
    tenant_id: str
    brand_id: str
    selections: list[NicheSelection]
    available: list[TaxonomyNodeOut]
    max_selections: int
    active_knowledge_grants: int
    changes: dict[str, list[str]] | None = None
    label: str


# ---- knowledge levels ---------------------------------------------------------------------------------------------
AiAnswer = Literal["allowed", "refused"] | None  # may AI read it? None: nobody said it yet, so it does not (TR15-01)


class KnowledgeGrantIn(_In):
    node_id: str | None = Field(default=None, pattern=UUID_RE)
    reason: str = Reason


class KnowledgeGrantOut(_Out):
    grant_id: str
    created: bool
    brand_id: str
    node_id: str | None = None


class KnowledgeGrantRow(_Out):
    grant_id: str
    brand_id: str
    node_id: str | None = None
    node_path: str | None = None
    scope: str
    status: str
    granted_by: str
    granted_at: str | None = None
    reason: str
    revoked_by: str | None = None
    revoked_at: str | None = None
    revoke_reason: str | None = None


class KnowledgeGrantList(_Out):
    tenant_id: str
    brand_id: str
    grants: list[KnowledgeGrantRow]
    default: str


class KnowledgeStatusOut(_Out):
    status: str
    held: int | None = None  # Mission 45: how many runs and approvals now wait because of a withdrawal


class KnowledgeReasonIn(_In):
    reason: str | None = Field(default=None, max_length=500)


class ClientIntelItemIn(_In):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1, max_length=20000)
    node_id: str | None = Field(default=None, pattern=UUID_RE)
    source_label: str | None = Field(default=None, max_length=200)
    permission_basis: Literal["own_property", "public_api_terms", "licensed", "client_supplied",
                              "open_license"] = "client_supplied"
    ai_use: AiAnswer = None
    ai_use_note: str | None = Field(default=None, max_length=1000)
    external_ref: str | None = Field(default=None, max_length=500)
    published_at: str | None = Field(default=None, max_length=40)
    expires_at: str | None = Field(default=None, max_length=40)
    synthetic: bool = False


class KnowledgeItemCreated(_Out):
    item_id: str
    status: str
    review_state: str
    node_id: str | None = None


class KnowledgeDecisionIn(_In):
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=1000)


class KnowledgeDecisionOut(_Out):
    item_id: str
    review_state: str


class ClientIntelItem(_Out):
    item_id: str
    node_id: str | None = None
    node_path: str | None = None
    title: str
    content: str
    origin: str
    source_label: str
    permission_basis: str
    review_state: str
    status: str
    synthetic: bool
    created_by: str
    created_at: str | None = None
    published_at: str | None = None
    collected_at: str | None = None
    expires_at: str | None = None
    reviewed_at: str | None = None
    revoked_by: str | None = None
    revoked_at: str | None = None
    revoke_reason: str | None = None


class ClientIntelList(_Out):
    tenant_id: str
    brand_id: str | None = None
    items: list[ClientIntelItem]
    visibility: str


class SharedKnowledgeIn(_In):
    source_id: str = Field(pattern=UUID_RE)
    node_id: str | None = Field(default=None, pattern=UUID_RE)
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1, max_length=20000)
    external_ref: str | None = Field(default=None, max_length=500)
    published_at: str | None = Field(default=None, max_length=40)
    expires_at: str | None = Field(default=None, max_length=40)
    synthetic: bool = False


class SharedKnowledgeItem(_Out):
    item_id: str
    node_id: str | None = None  # Mission 45: none = for the whole platform
    node_path: str | None = None
    title: str
    content: str
    source_kind: str
    source_label: str
    permission_basis: str
    review_state: str
    status: str
    synthetic: bool
    created_at: str | None = None
    published_at: str | None = None
    collected_at: str | None = None
    expires_at: str | None = None
    revoked_by: str | None = None
    revoked_at: str | None = None
    revoke_reason: str | None = None


class SharedKnowledgeList(_Out):
    items: list[SharedKnowledgeItem]
    scope: str
    label: str


class PromotionIn(_In):
    client_item_id: str = Field(pattern=UUID_RE)
    node_id: str = Field(pattern=UUID_RE)


class PromotionCreated(_Out):
    promotion_id: str
    status: str
    title: str
    content: str
    stripped: list[dict[str, Any]]
    next: str


class PromotionConsentIn(_In):
    statement: str = Field(min_length=10, max_length=500)


class PromotionStatusOut(_Out):
    promotion_id: str
    status: str
    shared_item_id: str | None = None


class PromotionRow(_Out):
    promotion_id: str
    node_id: str
    node_path: str | None = None
    title: str
    content: str
    stripped: list[dict[str, Any]] = Field(default_factory=list)
    status: str
    proposed_by: str
    proposed_at: str | None = None
    consent_by: str | None = None
    consent_at: str | None = None


class PromotionList(_Out):
    tenant_id: str
    promotions: list[PromotionRow]


class PromotionQueue(_Out):
    promotions: list[PromotionRow]
    label: str


# ---- acquisition ----------------------------------------------------------------------------------------------------
class KnowledgeSourceIn(_In):
    node_id: str = Field(pattern=UUID_RE)
    name: str = Field(min_length=1, max_length=200)
    collector: Literal["fixture", "manual", "rss", "website_fetch", "public_api", "youtube_channel", "document_upload",
                       "licensed_import", "social_export", "client_knowledge"] = "fixture"
    source_type: Literal["website", "rss_feed", "api", "dataset", "publication", "manual_entry", "fixture",
                         "youtube_channel", "competitor", "social", "licensed_data", "document",
                         "client_knowledge"] | None = None
    trust: Literal["high", "normal", "low"] = "normal"
    fresh_for_days: int | None = Field(default=None, ge=1, le=3650)
    competitor_label: str | None = Field(default=None, min_length=1, max_length=120)
    url: str | None = Field(default=None, max_length=2048)
    permission_basis: Literal["own_property", "public_api_terms", "licensed", "client_supplied", "open_license"]
    ai_use: AiAnswer = None
    ai_use_note: str | None = Field(default=None, max_length=1000)
    terms_url: str | None = Field(default=None, max_length=2048)
    terms_reviewed: bool = False
    robots_policy: Literal["allowed", "disallowed", "not_applicable", "unknown"] = "not_applicable"
    attribution_required: bool = False
    attribution_text: str | None = Field(default=None, max_length=300)
    compliance_notes: str | None = Field(default=None, max_length=2000)
    rate_limit_per_minute: int = Field(default=6, ge=1, le=60)
    max_items_per_run: int = Field(default=20, ge=1, le=200)
    min_interval_minutes: int = Field(default=60, ge=1, le=10080)
    fetch_interval_minutes: int = Field(default=1440, ge=5, le=43200)
    sandbox_interval_seconds: Literal[30, 60] | None = None
    backfill_days: int = Field(default=30, ge=1, le=365)
    retention_days: int = Field(default=365, ge=1, le=3650)


class KnowledgeSourceChange(_In):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    fetch_interval_minutes: int | None = Field(default=None, ge=5, le=43200)
    trust: Literal["high", "normal", "low"] | None = None
    fresh_for_days: int | None = Field(default=None, ge=1, le=3650)


class KnowledgeSourceStatusIn(_In):
    status: Literal["active", "paused", "revoked"]


class KnowledgeSourceOut(_Out):
    source_id: str
    tenant_id: str
    level: str
    node_id: str
    node_path: str | None = None
    name: str
    source_type: str
    url: str | None = None
    collector: str
    collector_enabled: bool
    network_access: bool
    permission_basis: str
    ai_use: Literal["unknown", "allowed", "refused"]
    ai_use_by: str | None = None
    ai_use_at: str | None = None
    ai_use_note: str | None = None
    terms_url: str | None = None
    terms_reviewed_at: str | None = None
    robots_policy: str
    robots_checked_at: str | None = None
    rate_limit_per_minute: int
    max_items_per_run: int
    min_interval_minutes: int
    fetch_interval_minutes: int
    sandbox_interval_seconds: int | None = None
    backfill_days: int
    retention_days: int
    status: str
    freshness: str
    cursor: dict[str, Any] = Field(default_factory=dict)
    last_collected_at: str | None = None
    last_run_at: str | None = None
    schedule_state: str | None = None
    schedule_error: str | None = None
    schedule_synced_at: str | None = None
    competitor_label: str | None = None
    consecutive_failures: int = 0
    next_retry_at: str | None = None
    last_error_code: str | None = None
    trust: Literal["high", "normal", "low"] = "normal"
    fresh_for_days: int | None = None
    next_collection_at: str | None = None
    compliance_notes: str | None = None
    synthetic: bool
    created_by: str
    created_at: str | None = None
    updated_at: str | None = None


class KnowledgeSourceList(_Out):
    level: str
    tenant_id: str
    sources: list[KnowledgeSourceOut]
    may_change: bool = False
    network_access: bool
    label: str


class KnowledgeEntryIn(_In):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1, max_length=20000)
    external_ref: str | None = Field(default=None, max_length=500)
    published_at: str | None = Field(default=None, max_length=40)


class KnowledgeCollectIn(_In):
    mode: Literal["backfill", "incremental"] = "incremental"
    entries: list[KnowledgeEntryIn] | None = Field(default=None, max_length=200)


class KnowledgeRunOut(_Out):
    run_id: str
    tenant_id: str
    source_id: str
    level: str
    mode: str
    trigger: str
    collector: str
    status: str
    window_start: str | None = None
    window_end: str | None = None
    new_count: int
    duplicate_count: int
    rejected_count: int
    quarantined_count: int
    error_code: str | None = None
    detail: dict[str, Any] | None = None
    synthetic: bool
    duplicate: bool = False
    started_at: str | None = None
    finished_at: str | None = None
    attempt: int = 1
    retry_of: str | None = None


class KnowledgeRunList(_Out):
    source_id: str
    runs: list[KnowledgeRunOut]


class KnowledgeScheduleOut(_Out):
    source_id: str
    temporal_schedule_id: str
    desired_state: str
    recorded_state: str | None = None
    schedule_error: str | None = None
    interval_seconds: int
    sync_enabled: bool
    temporal: dict[str, Any] | None = None
    synthetic: bool


class UrlCheckIn(_In):
    url: str = Field(min_length=1, max_length=4096)


class UrlCheckOut(_Out):
    url: str
    allowed: bool
    host: str | None = None
    reason_code: str | None = None
    message: str | None = None
    dns_checked: bool
    network_calls: int


# ---- composer + references --------------------------------------------------------------------------------------------
class ComposeIn(_In):
    tenant_id: str | None = Field(default=None, max_length=63)
    brand_id: str = Field(min_length=1, max_length=128)
    query: str = Field(min_length=1, max_length=4000)
    k: int = Field(default=8, ge=1, le=30)
    levels: list[Literal["shared", "client", "brand"]] = Field(default_factory=lambda: ["shared", "client", "brand"],
                                                                min_length=1, max_length=3)


class ComposedProvenance(_Out):
    level: str
    node_id: str | None = None
    node_path: str | None = None
    source_label: str | None = None
    source_kind: str | None = None
    permission_basis: str | None = None
    access_basis: str
    freshness: str
    published_at: str | None = None
    collected_at: str | None = None
    expires_at: str | None = None
    review_state: str | None = None
    synthetic: bool


class SearchStateOut(_Out):
    """Mission 44: how the search works for this question: by words, or by meaning too, and why not."""
    mode: Literal["words", "meaning"]
    code: str | None = None
    reason: str | None = None
    space_id: str | None = None
    test_vectors: bool = False


class SemanticJobOut(_Out):
    job_id: str
    levels: list[str]
    space_id: str
    status: str
    attempts: int
    passages: int
    done: int
    reused: int
    batches: int
    estimated_microcredits: int | None = None
    spent_microcredits: int | None = Field(description="null: what the supplier took is not told to a client")
    reason: str | None = None
    started_by: str
    started_at: str | None = None
    updated_at: str | None = None
    finished_at: str | None = None


class SemanticStateOut(SearchStateOut):
    model_id: str | None = None
    passages_ready: int
    passages_missing: int
    items_left_out: int
    estimated_microcredits: int | None = None
    may_start: bool
    start_refusal: str | None = None
    job: SemanticJobOut | None = None


class SemanticIndexIn(_In):
    brand_id: str | None = Field(default=None, max_length=128)
    levels: list[Literal["shared", "client", "brand"]] = Field(min_length=1, max_length=3)
    max_microcredits: int = Field(ge=0, le=5_000_000)


class SearchTermGroup(_Out):
    key: str
    en: list[str]
    hi: list[str]
    active: bool
    source: str
    version: int | None = None
    updated_by: str | None = None
    updated_at: str | None = None


class SearchTermList(_Out):
    groups: list[SearchTermGroup]


class SearchTermIn(_In):
    en: list[str] = Field(default_factory=list, max_length=40)
    hi: list[str] = Field(default_factory=list, max_length=40)
    active: bool = True


class ComposedItem(_Out):
    item_ref: str
    item_id: str
    level: str
    title: str | None = None
    content: str
    relevance: float
    distance: float | None = None
    score: float
    usage: str
    found_by: list[str] = []  # the words of the question this item answers
    meaning: bool = False     # found or placed by its meaning too
    claim_support: bool
    entry_id: str | None = None  # Mission 45: the entry of the library and its version
    version: int | None = None
    trust: str = "normal"
    brand_only: bool = False
    provenance: ComposedProvenance
    synthetic: bool


class ComposeOut(_Out):
    tenant_id: str
    brand_id: str
    composer_version: str
    query_sha256: str
    levels: list[str]
    niches: list[dict[str, Any]]
    grants: list[dict[str, Any]]
    candidates: dict[str, int | None]
    items: list[ComposedItem]
    quarantined: list[str]
    weights: dict[str, float]
    weights_source: str
    embedding_space: str
    synthetic_embeddings: bool
    search: SearchStateOut
    label: str


class KnowledgeReference(_Out):
    step_id: str
    role_id: str | None = None
    capability_id: str | None = None
    usage: str
    purpose: str
    level: str
    item_ref: str
    item_id: str
    title: str | None = None
    node_id: str | None = None
    node_path: str | None = None
    source_label: str | None = None
    source_kind: str | None = None
    permission_basis: str | None = None
    freshness: str | None = None
    claim_support: bool
    synthetic: bool
    score: float | None = None
    distance: float | None = None
    composer_version: str
    created_at: str | None = None


class WhyLearningOut(_Out):
    ref: str
    target_key: str | None = None
    uses: list[str] | None = None
    basis_label: str | None = None
    synthetic: bool | None = None


class WhySignalOut(_Out):
    """An approved signal of demand that took part in the choice."""
    topic: str
    score: float
    expires_at: str
    run_id: str


class WhyPlanOut(_Out):
    """An approved event, season or search word that counted in the choice of the topic (Mission 45)."""
    ref: str
    kind: Literal["event", "word", "season"]
    title: str
    says: str
    source: str
    approved_by: str


class WhyInfluenceOut(_Out):
    """Mission 44: the approved learning and measured results a run used, and what they changed."""
    learning: list[WhyLearningOut]
    measured_results: list[dict[str, Any]]
    signals: list[WhySignalOut] = []  # Mission 45
    plans: list[WhyPlanOut] = []
    synthetic_numbers_ignored: int
    changed: list[str]  # topic, hook, brief
    effect: dict[str, Any] | None = None
    hook_style: str | None = None
    writing_guidance: list[str] = []


class WhySaidOut(_Out):
    """One thing the client said. ``why``: the reason it was not followed."""
    name: str | None = None
    text: str
    source: str
    why: str | None = None


class WhyClientVoiceOut(_Out):
    settings: list[WhySaidOut]
    wishes: list[WhySaidOut]
    not_followed: list[WhySaidOut]


class WhyThisTopic(_Out):
    execution_id: str
    tenant_id: str
    brand_id: str
    status: str
    workflow_id: str | None = None
    topic: str | None = None
    selected: dict[str, Any] | None = None
    rationale: str
    rationale_method: str
    references: list[KnowledgeReference]
    counts: dict[str, int]
    influence: WhyInfluenceOut | None = None
    client_voice: WhyClientVoiceOut | None = None  # Mission 45
    synthetic: bool | None = None
    label: str


# ---- learning center ----------------------------------------------------------------------------------------------
class LearningLineageRef(_In):
    kind: Literal["memory_item", "client_intelligence_item", "memory_proposal", "learning_proposal"]
    id: str = Field(pattern=UUID_RE)


class LearningProposalIn(_In):
    scope_level: Literal["brand", "shared"] = "brand"
    tenant_id: str | None = Field(default=None, max_length=63)
    brand_id: str | None = Field(default=None, max_length=128)
    node_id: str | None = Field(default=None, pattern=UUID_RE)
    kind: Literal["retrieval_weighting", "prompt_template", "strategy"]
    target_key: str | None = Field(default=None, max_length=100)
    payload: dict[str, Any]
    rationale: str = Field(min_length=3, max_length=2000)
    # Mission 41 lane H (RC4 QA501-Q07-05): the inputs the proposal was derived from (checked again at every replay)
    # and, for a correction, the HELD proposal it corrects
    lineage: list[LearningLineageRef] | None = Field(default=None, max_length=20)
    corrects_proposal_id: str | None = Field(default=None, pattern=UUID_RE)


class LearningTransitionIn(_In):
    scope_level: Literal["brand", "shared"] = "brand"
    tenant_id: str | None = Field(default=None, max_length=63)
    brand_id: str | None = Field(default=None, max_length=128)
    reason: str | None = Field(default=None, max_length=500)


class LearningFromMemoryIn(_In):
    tenant_id: str | None = Field(default=None, max_length=63)
    brand_id: str = Field(min_length=1, max_length=128)
    memory_proposal_id: str = Field(pattern=UUID_RE)


class LearningFromExecutionIn(_In):
    """Mission 41 Lane G (operator-approved beyond RC4; journey finding 7). The proposed change is the human
    proposer's; the citation of the execution is added by the server (it cannot be supplied here)."""
    tenant_id: str | None = Field(default=None, max_length=63)
    brand_id: str = Field(min_length=1, max_length=128)
    execution_id: str = Field(pattern=UUID_RE)
    topic_mix: dict[str, float] = Field(min_length=1, max_length=12)
    cadence_per_week: int | None = Field(default=None, ge=1, le=21)
    notes: str | None = Field(default=None, max_length=1000)
    # Mission 44: what the next pieces of the brand should do differently besides their topics
    format_mix: dict[str, float] | None = Field(default=None, min_length=1, max_length=12)
    hook_style: Literal["lesson", "question", "key_fact"] | None = None
    brief_guidance: list[str] | None = Field(default=None, min_length=1, max_length=6)
    language: Literal["en", "hi"] | None = None  # teaches only runs in this language (null: every run of the brand)
    note: str | None = Field(default=None, min_length=3, max_length=500)


class LearningChangeControl(_Out):
    origin: str
    replayed: bool
    replay_sha256: str | None = None
    live_state_unchanged: bool | None = None
    # enforced: the replay's own writes on the live-state tables (null = not replayed)
    replay_wrote_live_state: bool | None = None
    # the digest moved while the replay wrote nothing: another session's change (null = not replayed)
    concurrent_change: bool | None = None
    held: bool
    hold_stage: str | None = None
    hold_codes: list[str]
    rechecked: bool
    recheck_verifier: str | None = None
    corrects_proposal_id: str | None = None
    next_step: str
    label: str


class LearningProposalOut(_Out, SecondPerson):
    proposal_id: str
    tenant_id: str
    scope_level: str
    brand_id: str | None = None
    node_id: str | None = None
    kind: str
    target_key: str
    version: int
    payload: dict[str, Any]
    payload_sha256: str
    rationale: str
    status: str
    proposed_by: str
    proposed_at: str | None = None
    evaluation: dict[str, Any] | None = None
    evaluation_label: str
    evaluation_synthetic: bool
    counts_as_evidence: bool
    evaluated_at: str | None = None
    approved_by: str | None = None
    approved_at: str | None = None
    activated_by: str | None = None
    activated_at: str | None = None
    previous_proposal_id: str | None = None
    superseded_at: str | None = None
    rolled_back_by: str | None = None
    rolled_back_at: str | None = None
    rollback_reason: str | None = None
    rejected_by: str | None = None
    rejected_at: str | None = None
    reject_reason: str | None = None
    source_memory_proposal_id: str | None = None
    auto_apply: bool
    fine_tuning: bool
    restored: str | None = None
    superseded: str | None = None
    # Mission 41 lane H (0045): change control
    base_proposal_id: str | None = None
    corrects_proposal_id: str | None = None
    origin: Literal["human", "memory", "self_heal"] = "human"
    lineage: list[dict[str, Any]] = Field(default_factory=list)
    hold: dict[str, Any] | None = None
    held_by: str | None = None
    held_at: str | None = None
    recheck: dict[str, Any] | None = None
    change_control: LearningChangeControl


class LearningHealthIn(_In):
    scope_level: Literal["brand", "shared"] = "brand"
    tenant_id: str | None = Field(default=None, max_length=63)
    brand_id: str | None = Field(default=None, max_length=128)
    kind: Literal["retrieval_weighting", "prompt_template", "strategy"]
    target_key: str | None = Field(default=None, max_length=100)


class LearningHealthProblem(_Out):
    code: str
    detail: str


class LearningHealthIsolation(_Out):
    live_state_unchanged: bool
    authority_unchanged: bool
    # a digest moved while this check wrote nothing: another session's change, never this check's
    concurrent_change: bool
    live_state_sha256: str
    authority_sha256: str
    # this transaction's own writes on the live-state and authority tables (null = counters not reported)
    own_writes: dict[str, dict[str, int]] | None = None
    writes: list[str]
    live_patch_applied: bool


class LearningHealthOut(_Out):
    scope_level: str
    tenant_id: str
    brand_id: str | None = None
    kind: str
    target_key: str
    incident: Literal["NO_ACTIVE_VERSION", "HEALTHY", "OPEN", "REPAIR_PROPOSED", "CLOSED"]
    note: str | None = None
    active_proposal_id: str | None = None
    active_version: int | None = None
    problems: list[LearningHealthProblem]
    repair: LearningProposalOut | None = None
    repair_created: bool
    isolation: LearningHealthIsolation
    checked_at: str
    label: str


class LearningProposalList(_Out):
    scope_level: str
    tenant_id: str
    brand_id: str | None = None
    proposals: list[LearningProposalOut]
    active_weights: dict[str, float] | None = None
    active_weights_source: str | None = None
    benchmark_id: str
    fine_tuning: bool
    cross_client_learning: bool
    label: str


class LearningBenchmark(_Out):
    benchmark_id: str
    benchmark_sha256: str
    synthetic: bool
    counts_as_evidence: bool
    cases: list[dict[str, Any]]
    default_weights: dict[str, float]
    label: str


# ---- router -------------------------------------------------------------------------------------------------------
def _created(response: Response, out: dict[str, Any]) -> dict[str, Any]:
    response.status_code = 201 if out.get("created", True) else 200
    return out


def build_category_routers(svc: Any) -> list[APIRouter]:
    from brain_nexus.agents.central_brain.category_knowledge import why_this_topic
    from brain_nexus.memory.category_knowledge import DEFAULT_WEIGHTS, KnowledgeComposer, KnowledgeStore
    from brain_nexus.memory.learning_center import BENCHMARK, LearningCenter, benchmark_sha256
    from brain_nexus.sandbox.knowledge_acquisition import KnowledgeAcquisition, UrlRefused, check_url

    tax = TaxonomyStore(svc.db, svc.settings)
    kn = KnowledgeStore(svc.db, svc.settings)
    composer = KnowledgeComposer(svc.db, svc.settings)
    acq = KnowledgeAcquisition(svc.db, svc.settings, egress=getattr(svc, "knowledge_egress", None))
    lc = LearningCenter(svc.db, svc.settings)

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        except AuditUnavailable:
            raise SandboxError(503, "AUDIT_UNAVAILABLE", "the audit chain is unavailable; nothing was changed",
                               retryable=True) from None
        except DBAPIError as e:  # the database refused what the code allowed: report it, never a 500 with SQL
            state = getattr(getattr(e, "orig", None), "sqlstate", None)
            if state == "42501":
                raise SandboxError(403, "RLS_DENIED", "the database row-level security policy refused this change"
                                   ) from None
            if state in ("23505", "23514", "23503", "23P01"):
                raise SandboxError(409, "CONSTRAINT_VIOLATION", db_message(e)) from None
            if state == "P0001":
                raise SandboxError(409, "STATE_REFUSED", db_message(e)) from None
            raise

    def internal(authorization: str | None) -> Principal:
        p = svc.principal(authorization)
        if is_client(p):
            raise SandboxError(403, "FORBIDDEN", "client principals cannot use this endpoint")
        return p

    def may_prepare(authorization: str | None, brand_id: str | None, levels: list[str]) -> Principal:
        """Brand knowledge: the brand's editors or the client's administrators; client intelligence: the administrators;
        shared knowledge: the platform (checked again in ``memory.semantic``)."""
        p = internal(authorization)
        if "shared" in levels:
            call(require_platform_admin, p)
        elif "client" in levels or "brand_editor" not in p.roles:
            call(require_client_admin, p, p.scope.tenant_id)
        if "brand" in levels:
            if not brand_id:
                raise SandboxError(422, "VALIDATION_FAILED", "brand_id is required for brand knowledge")
            p = call(brand_principal, p, p.scope.tenant_id, brand_id)
            with svc.db.scoped(p.scope.tenant_id, brand_id) as conn:
                if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                                {"b": brand_id, "t": p.scope.tenant_id}).first() is None:
                    raise SandboxError(404, "NOT_FOUND", "brand not found")
        return p

    # ---- platform admin: taxonomy, authorizations, shared knowledge, review queue, platform sources ----------------
    plat = APIRouter(prefix="/sandbox/v1/platform", tags=["category-intelligence-platform"], responses=STANDARD_ERRORS)

    @plat.get("/taxonomy/nodes", response_model=TaxonomyNodeList)
    def list_nodes(include_retired: bool = True, authorization: str | None = Header(default=None)):
        return call(tax.list_nodes, svc.principal(authorization), include_retired=include_retired)

    @plat.post("/taxonomy/nodes", status_code=201, response_model=TaxonomyNodeOut)
    def create_node(body: TaxonomyNodeCreate, authorization: str | None = Header(default=None)):
        return call(tax.create_node, svc.principal(authorization), body.model_dump())

    @plat.post("/taxonomy/seed", response_model=TaxonomySeedResult)
    def seed(authorization: str | None = Header(default=None)):
        return call(tax.seed_sandbox, svc.principal(authorization))

    @plat.get("/taxonomy/authorizations", response_model=TaxonomyMatrix)
    def matrix(authorization: str | None = Header(default=None)):
        return call(tax.matrix, svc.principal(authorization))

    @plat.get("/taxonomy/nodes/{node_id}", response_model=TaxonomyNodeDetail)
    def get_node(node_id: str, authorization: str | None = Header(default=None)):
        return call(tax.get_node, svc.principal(authorization), node_id)

    @plat.patch("/taxonomy/nodes/{node_id}", response_model=TaxonomyNodeOut)
    def update_node(node_id: str, body: TaxonomyNodeUpdate, authorization: str | None = Header(default=None)):
        return call(tax.update_node, svc.principal(authorization), node_id, body.model_dump(exclude_unset=True))

    @plat.post("/taxonomy/nodes/{node_id}/move", response_model=TaxonomyNodeOut)
    def move_node(node_id: str, body: TaxonomyNodeMove, authorization: str | None = Header(default=None)):
        return call(tax.move_node, svc.principal(authorization), node_id, body.model_dump())

    @plat.post("/taxonomy/nodes/{node_id}/retire", response_model=TaxonomyNodeOut)
    def retire_node(node_id: str, body: TaxonomyStatusChange, authorization: str | None = Header(default=None)):
        return call(tax.set_status, svc.principal(authorization), node_id, body.model_dump(), retire=True)

    @plat.post("/taxonomy/nodes/{node_id}/restore", response_model=TaxonomyNodeOut)
    def restore_node(node_id: str, body: TaxonomyStatusChange, authorization: str | None = Header(default=None)):
        return call(tax.set_status, svc.principal(authorization), node_id, body.model_dump(), retire=False)

    @plat.post("/clients/{tenant_id}/taxonomy", status_code=201, response_model=TaxonomyAuthorizationOut)
    def authorize(tenant_id: str, body: TaxonomyAuthorizationIn, response: Response,
                  authorization: str | None = Header(default=None)):
        return _created(response, call(tax.authorize, svc.principal(authorization), tenant_id, body.model_dump()))

    @plat.post("/clients/{tenant_id}/taxonomy/{authorization_id}/revoke", response_model=TaxonomyRevokeOut)
    def revoke_authorization(tenant_id: str, authorization_id: str, body: TaxonomyReasonIn,
                             authorization: str | None = Header(default=None)):
        return call(tax.revoke, svc.principal(authorization), tenant_id, authorization_id, body.model_dump())

    @plat.get("/search-terms", response_model=SearchTermList)
    def search_terms(authorization: str | None = Header(default=None)):
        call(require_platform_admin, svc.principal(authorization))
        with svc.db.scoped(operator_tenant()) as conn:
            return {"groups": search.all_groups(conn)}

    @plat.put("/search-terms/{key}", response_model=SearchTermGroup)
    def set_search_terms(key: str, body: SearchTermIn, authorization: str | None = Header(default=None)):
        return call(search.set_group, svc.db, svc.settings, svc.principal(authorization), key, body.en, body.hi, body.active)

    @plat.get("/knowledge/shared", response_model=SharedKnowledgeList)
    def platform_shared(node_id: str | None = None, limit: int = Query(default=100, ge=1, le=500),
                        authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        call(_require_platform, p)
        return call(kn.list_shared, p, node_id=node_id, limit=limit)

    @plat.post("/knowledge/shared", status_code=201, response_model=KnowledgeItemCreated)
    def add_shared(body: SharedKnowledgeIn, authorization: str | None = Header(default=None)):
        return call(kn.add_shared_item, svc.principal(authorization), body.model_dump())

    @plat.post("/knowledge/shared/{item_id}/review", response_model=KnowledgeDecisionOut)
    def review_shared(item_id: str, body: KnowledgeDecisionIn, authorization: str | None = Header(default=None)):
        return call(kn.review_shared_item, svc.principal(authorization), item_id, body.model_dump())

    @plat.post("/knowledge/shared/{item_id}/revoke", response_model=KnowledgeStatusOut)
    def revoke_shared(item_id: str, body: KnowledgeReasonIn, authorization: str | None = Header(default=None)):
        return call(kn.revoke_shared_item, svc.principal(authorization), item_id, body.model_dump())

    @plat.get("/knowledge/promotions", response_model=PromotionQueue)
    def promotion_queue(authorization: str | None = Header(default=None)):
        return call(kn.review_queue, svc.principal(authorization))

    @plat.post("/clients/{tenant_id}/promotions/{promotion_id}/review", response_model=PromotionStatusOut)
    def review_promotion(tenant_id: str, promotion_id: str, body: KnowledgeDecisionIn,
                         authorization: str | None = Header(default=None)):
        return call(kn.review_promotion, svc.principal(authorization), tenant_id, promotion_id, body.model_dump())

    _source_routes(plat, "/knowledge/sources", "shared", svc, acq, call, client_ok=False)

    # ---- client side --------------------------------------------------------------------------------------------
    cl = APIRouter(prefix="/sandbox/v1/clients", tags=["category-intelligence"], responses=STANDARD_ERRORS)

    @cl.get("/{tenant_id}/taxonomy", response_model=ClientTaxonomy)
    def client_taxonomy(tenant_id: str, authorization: str | None = Header(default=None)):
        return call(tax.client_taxonomy, svc.principal(authorization, client_ok=True), tenant_id)

    @cl.get("/{tenant_id}/brands/{brand_id}/niches", response_model=BrandNiches)
    def brand_niches(tenant_id: str, brand_id: str, authorization: str | None = Header(default=None)):
        return call(tax.brand_niches, svc.principal(authorization, client_ok=True), tenant_id, brand_id)

    @cl.put("/{tenant_id}/brands/{brand_id}/niches", response_model=BrandNiches)
    def set_brand_niches(tenant_id: str, brand_id: str, body: BrandNichesIn,
                         authorization: str | None = Header(default=None)):
        return call(tax.set_brand_niches, svc.principal(authorization), tenant_id, brand_id, body.model_dump())

    @cl.get("/{tenant_id}/brands/{brand_id}/knowledge-grants", response_model=KnowledgeGrantList)
    def list_grants(tenant_id: str, brand_id: str, authorization: str | None = Header(default=None)):
        return call(kn.list_grants, svc.principal(authorization, client_ok=True), tenant_id, brand_id)

    @cl.post("/{tenant_id}/brands/{brand_id}/knowledge-grants", status_code=201, response_model=KnowledgeGrantOut)
    def grant(tenant_id: str, brand_id: str, body: KnowledgeGrantIn, response: Response,
              authorization: str | None = Header(default=None)):
        return _created(response, call(kn.grant, svc.principal(authorization), tenant_id, brand_id, body.model_dump()))

    @cl.post("/{tenant_id}/brands/{brand_id}/knowledge-grants/{grant_id}/revoke", response_model=KnowledgeStatusOut)
    def revoke_grant(tenant_id: str, brand_id: str, grant_id: str, body: TaxonomyReasonIn,
                     authorization: str | None = Header(default=None)):
        return call(kn.revoke_grant, svc.principal(authorization), tenant_id, brand_id, grant_id, body.model_dump())

    @cl.get("/{tenant_id}/client-intelligence", response_model=ClientIntelList)
    def list_client_items(tenant_id: str, brand_id: str | None = None, limit: int = Query(default=100, ge=1, le=500),
                          authorization: str | None = Header(default=None)):
        return call(kn.list_client_items, svc.principal(authorization, client_ok=True), tenant_id, brand_id, limit)

    @cl.post("/{tenant_id}/client-intelligence", status_code=201, response_model=KnowledgeItemCreated)
    def add_client_item(tenant_id: str, body: ClientIntelItemIn, authorization: str | None = Header(default=None)):
        return call(kn.add_client_item, svc.principal(authorization), tenant_id, body.model_dump())

    @cl.post("/{tenant_id}/client-intelligence/{item_id}/review", response_model=KnowledgeDecisionOut)
    def review_client_item(tenant_id: str, item_id: str, body: KnowledgeDecisionIn,
                           authorization: str | None = Header(default=None)):
        return call(kn.review_client_item, svc.principal(authorization), tenant_id, item_id, body.model_dump())

    @cl.post("/{tenant_id}/client-intelligence/{item_id}/revoke", response_model=KnowledgeStatusOut)
    def revoke_client_item(tenant_id: str, item_id: str, body: KnowledgeReasonIn,
                           authorization: str | None = Header(default=None)):
        return call(kn.revoke_client_item, svc.principal(authorization), tenant_id, item_id, body.model_dump())

    @cl.get("/{tenant_id}/shared-knowledge", response_model=SharedKnowledgeList)
    def client_shared(tenant_id: str, node_id: str | None = None, limit: int = Query(default=100, ge=1, le=500),
                      authorization: str | None = Header(default=None)):
        return call(kn.list_shared, svc.principal(authorization, client_ok=True), tenant_id=tenant_id,
                    node_id=node_id, limit=limit)

    @cl.get("/{tenant_id}/promotions", response_model=PromotionList)
    def list_promotions(tenant_id: str, authorization: str | None = Header(default=None)):
        return call(kn.list_promotions, svc.principal(authorization, client_ok=True), tenant_id)

    @cl.post("/{tenant_id}/promotions", status_code=201, response_model=PromotionCreated)
    def propose(tenant_id: str, body: PromotionIn, authorization: str | None = Header(default=None)):
        return call(kn.propose_promotion, svc.principal(authorization), tenant_id, body.model_dump())

    @cl.post("/{tenant_id}/promotions/{promotion_id}/consent", response_model=PromotionStatusOut)
    def consent(tenant_id: str, promotion_id: str, body: PromotionConsentIn,
                authorization: str | None = Header(default=None)):
        return call(kn.consent_promotion, svc.principal(authorization), tenant_id, promotion_id, body.model_dump())

    @cl.post("/{tenant_id}/promotions/{promotion_id}/withdraw", response_model=PromotionStatusOut)
    def withdraw(tenant_id: str, promotion_id: str, authorization: str | None = Header(default=None)):
        return call(kn.withdraw_promotion, svc.principal(authorization), tenant_id, promotion_id)

    _source_routes(cl, "/{tenant_id}/knowledge-sources", "client", svc, acq, call, client_ok=True)

    # ---- composer, "why this topic", static URL check -------------------------------------------------------------
    ck = APIRouter(prefix="/sandbox/v1/category-knowledge", tags=["category-intelligence"], responses=STANDARD_ERRORS)

    @ck.post("/compose", response_model=ComposeOut)
    def compose(body: ComposeIn, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization, client_ok=True)
        levels = tuple(dict.fromkeys(body.levels))
        if is_client(p):  # brand memory stays internal (as in /sandbox/v1/memory): client viewers see two levels
            levels = tuple(lv for lv in levels if lv != "brand")
            if not levels:
                raise SandboxError(403, "FORBIDDEN", "brand memory is internal; client principals compose the shared "
                                   "and client levels only")
        return call(composer.compose, p, body.tenant_id or p.scope.tenant_id, body.brand_id, body.query, k=body.k,
                    levels=levels)

    @ck.get("/search-state", response_model=SemanticStateOut)
    def search_state(brand_id: str | None = Query(default=None, max_length=128),
                     levels: list[Literal["shared", "client", "brand"]] = Query(default=["client", "brand"]),
                     authorization: str | None = Header(default=None)):
        p = may_prepare(authorization, brand_id, levels)
        out = call(semantic.state, svc.db, svc.settings, p, brand_id, levels, gateway=getattr(svc, "semantic_gateway", None))
        return without_amounts(out) if is_client_person(p) else out  # the estimate stays: it is the sum this person confirms

    @ck.post("/semantic-index", response_model=SemanticJobOut)
    def semantic_index(body: SemanticIndexIn, authorization: str | None = Header(default=None)):
        """Prepare stored knowledge for the search by meaning. Every order is checked by the provider gateway."""
        p = may_prepare(authorization, body.brand_id, body.levels)
        out = call(semantic.run_index, svc.db, svc.settings, p, body.brand_id, body.levels, max_microcredits=body.max_microcredits,
                   gateway=getattr(svc, "semantic_gateway", None))
        return without_amounts(out) if is_client_person(p) else out

    @ck.get("/executions/{execution_id}/why", response_model=WhyThisTopic)
    def why(execution_id: str, brand_id: str = Query(min_length=1, max_length=128), tenant_id: str | None = None,
            authorization: str | None = Header(default=None)):
        p = svc.principal(authorization, client_ok=True)
        out = call(why_this_topic, svc.db, p, tenant_id or p.scope.tenant_id, brand_id, execution_id)
        if is_client(p):  # brand memory text stays internal: a client viewer sees its source, never a snippet
            for r in out["references"]:
                if r["level"] == "brand":
                    r["title"] = None
        return out

    @ck.post("/url-check", response_model=UrlCheckOut)
    def url_check(body: UrlCheckIn, authorization: str | None = Header(default=None)):
        internal(authorization)
        try:
            host, _ = check_url(body.url)
            return {"url": body.url, "allowed": True, "host": host, "reason_code": None,
                    "message": "passes the static SSRF rules; DNS answers and redirects are checked again at fetch "
                               "time (real collectors are disabled in the sandbox)",
                    "dns_checked": False, "network_calls": 0}
        except UrlRefused as e:
            return {"url": body.url, "allowed": False, "host": None, "reason_code": e.code, "message": e.message,
                    "dns_checked": False, "network_calls": 0}

    # ---- Learning Center ----------------------------------------------------------------------------------------
    lr = APIRouter(prefix="/sandbox/v1/learning", tags=["learning-center"], responses=STANDARD_ERRORS)

    @lr.get("/benchmark", response_model=LearningBenchmark)
    def benchmark(authorization: str | None = Header(default=None)):
        internal(authorization)
        return {"benchmark_id": BENCHMARK["benchmark_id"], "benchmark_sha256": benchmark_sha256(), "synthetic": True,
                "counts_as_evidence": False, "cases": BENCHMARK["cases"], "default_weights": dict(DEFAULT_WEIGHTS),
                "label": LABEL}

    @lr.get("/proposals", response_model=LearningProposalList)
    def list_proposals(scope_level: Literal["brand", "shared"] = "brand", tenant_id: str | None = None,
                       brand_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(lc.list, svc.principal(authorization), scope_level=scope_level, tenant_id=tenant_id,
                    brand_id=brand_id)

    @lr.post("/proposals", status_code=201, response_model=LearningProposalOut)
    def create_proposal(body: LearningProposalIn, authorization: str | None = Header(default=None)):
        return call(lc.create, svc.principal(authorization), body.model_dump())

    @lr.post("/proposals/from-memory", status_code=201, response_model=LearningProposalOut)
    def from_memory(body: LearningFromMemoryIn, authorization: str | None = Header(default=None)):
        return call(lc.from_memory_proposal, svc.principal(authorization), body.model_dump())

    @lr.post("/proposals/from-execution", status_code=201, response_model=LearningProposalOut,
             responses={200: {"model": LearningProposalOut,
                              "description": "a proposal already cites this execution: it is returned (idempotent)"},
                        409: {"model": ErrorBody, "description": "NOT_CONVERTIBLE (no usable report) or "
                                                                 "SOURCE_NOT_APPROVED (no independent GO yet)"}})
    def from_execution(body: LearningFromExecutionIn, response: Response,
                       authorization: str | None = Header(default=None)):
        """Mission 41 Lane G (operator-approved beyond RC4; journey finding 7): a strategy proposal from an
        independently approved W16 metric report or W18 optimization proposal of the caller's own brand. It cites
        the execution and the knowledge references recorded for it (and for the content it measured); it is a
        proposal only (synthetic evaluation, independent human approval and rollback still apply). Another client's
        or brand's execution answers 404, another workflow 422 ``NOT_CONVERTIBLE``; a repeat returns the existing
        proposal with 200."""
        out, created = call(lc.from_execution_proposal, svc.principal(authorization), body.model_dump())
        if not created:
            response.status_code = 200
        return out

    @lr.get("/proposals/{proposal_id}", response_model=LearningProposalOut)
    def get_proposal(proposal_id: str, scope_level: Literal["brand", "shared"] = "brand",
                     tenant_id: str | None = None, brand_id: str | None = None,
                     authorization: str | None = Header(default=None)):
        return call(lc.get, svc.principal(authorization), proposal_id, scope_level=scope_level, tenant_id=tenant_id,
                    brand_id=brand_id)

    def _transition(action: str):
        def handler(proposal_id: str, body: LearningTransitionIn, authorization: str | None = Header(default=None)):
            return call(getattr(lc, action), svc.principal(authorization), proposal_id, body.model_dump())
        handler.__name__ = f"learning_{action}"
        return handler

    for action in ("evaluate", "approve", "activate", "rollback", "reject"):
        lr.add_api_route(f"/proposals/{{proposal_id}}/{action}", _transition(action), methods=["POST"],
                         response_model=LearningProposalOut, name=f"learning_{action}",
                         operation_id=f"learning_{action}_proposal")

    # Mission 41 lane H (RC4 QA501-Q09-02): deterministic health check; a fault opens one bounded repair PROPOSAL
    @lr.post("/health-check", response_model=LearningHealthOut, operation_id="learning_health_check")
    def health_check(body: LearningHealthIn, authorization: str | None = Header(default=None)):
        return call(lc.health_check, svc.principal(authorization), body.model_dump())

    return [plat, cl, ck, lr]


def _require_platform(p: Principal) -> None:
    from brain_nexus.core.clients import require_platform_admin

    require_platform_admin(p)


def _source_routes(r: APIRouter, base: str, level: str, svc: Any, acq: Any, call: Any, *, client_ok: bool) -> None:
    """The same source / run / schedule endpoints for platform (shared) sources and client sources. Client routes
    carry ``{tenant_id}`` in the path; platform routes act on the operator tenant."""
    from brain_nexus.workflows.knowledge_schedules import KnowledgeSchedules

    def sched_status(src: dict[str, Any]) -> dict[str, Any]:
        out = KnowledgeSchedules(svc.db).status(src["tenant_id"], src["source_id"])
        if out is None:
            raise SandboxError(404, "NOT_FOUND", "knowledge source not found")
        return out

    def key_of(v: str | None) -> str | None:
        return (v or "").strip()[:200] or None

    def entries_of(body: KnowledgeCollectIn) -> list[dict[str, Any]] | None:
        return [e.model_dump() for e in body.entries] if body.entries is not None else None

    if level == "client":
        def list_sources(tenant_id: str, authorization: str | None = Header(default=None)):
            return call(acq.list_sources, svc.principal(authorization, client_ok=client_ok), level, tenant_id)

        def create_source(tenant_id: str, body: KnowledgeSourceIn, authorization: str | None = Header(default=None)):
            return call(acq.create_source, svc.principal(authorization), level, tenant_id, body.model_dump())

        def get_source(tenant_id: str, source_id: str, authorization: str | None = Header(default=None)):
            return call(acq.get_source, svc.principal(authorization, client_ok=client_ok), level, tenant_id,
                        source_id)

        def set_status(tenant_id: str, source_id: str, body: KnowledgeSourceStatusIn,
                       authorization: str | None = Header(default=None)):
            return call(acq.set_status, svc.principal(authorization), level, tenant_id, source_id, body.status)

        def change(tenant_id: str, source_id: str, body: KnowledgeSourceChange, authorization: str | None = Header(default=None)):
            return call(acq.change_source, svc.principal(authorization), level, tenant_id, source_id, body.model_dump(exclude_unset=True))

        def collect(tenant_id: str, source_id: str, body: KnowledgeCollectIn,
                    idempotency_key: str | None = Header(default=None),
                    authorization: str | None = Header(default=None)):
            return call(acq.run, svc.principal(authorization), level, tenant_id, source_id, mode=body.mode,
                        trigger="api", idempotency_key=key_of(idempotency_key), entries=entries_of(body))

        def runs(tenant_id: str, source_id: str, authorization: str | None = Header(default=None)):
            return call(acq.runs, svc.principal(authorization, client_ok=client_ok), level, tenant_id, source_id)

        def schedule(tenant_id: str, source_id: str, authorization: str | None = Header(default=None)):
            return sched_status(call(acq.get_source, svc.principal(authorization, client_ok=client_ok), level,
                                     tenant_id, source_id))
    else:
        def list_sources(authorization: str | None = Header(default=None)):  # type: ignore[misc]
            return call(acq.list_sources, svc.principal(authorization), level, None)

        def create_source(body: KnowledgeSourceIn, authorization: str | None = Header(default=None)):  # type: ignore[misc]
            return call(acq.create_source, svc.principal(authorization), level, None, body.model_dump())

        def get_source(source_id: str, authorization: str | None = Header(default=None)):  # type: ignore[misc]
            return call(acq.get_source, svc.principal(authorization), level, None, source_id)

        def set_status(source_id: str, body: KnowledgeSourceStatusIn,  # type: ignore[misc]
                       authorization: str | None = Header(default=None)):
            return call(acq.set_status, svc.principal(authorization), level, None, source_id, body.status)

        def change(source_id: str, body: KnowledgeSourceChange, authorization: str | None = Header(default=None)):  # type: ignore[misc]
            return call(acq.change_source, svc.principal(authorization), level, None, source_id, body.model_dump(exclude_unset=True))

        def collect(source_id: str, body: KnowledgeCollectIn,  # type: ignore[misc]
                    idempotency_key: str | None = Header(default=None),
                    authorization: str | None = Header(default=None)):
            return call(acq.run, svc.principal(authorization), level, None, source_id, mode=body.mode,
                        trigger="api", idempotency_key=key_of(idempotency_key), entries=entries_of(body))

        def runs(source_id: str, authorization: str | None = Header(default=None)):  # type: ignore[misc]
            return call(acq.runs, svc.principal(authorization), level, None, source_id)

        def schedule(source_id: str, authorization: str | None = Header(default=None)):  # type: ignore[misc]
            return sched_status(call(acq.get_source, svc.principal(authorization), level, None, source_id))

    tag = level if level == "client" else "platform"
    routes = (("", list_sources, "GET", KnowledgeSourceList, 200, "list"),
              ("", create_source, "POST", KnowledgeSourceOut, 201, "create"),
              ("/{source_id}", get_source, "GET", KnowledgeSourceOut, 200, "get"),
              ("/{source_id}", change, "PATCH", KnowledgeSourceOut, 200, "change"),
              ("/{source_id}/status", set_status, "POST", KnowledgeSourceOut, 200, "set_status"),
              ("/{source_id}/collect", collect, "POST", KnowledgeRunOut, 200, "collect"),
              ("/{source_id}/runs", runs, "GET", KnowledgeRunList, 200, "runs"),
              ("/{source_id}/schedule", schedule, "GET", KnowledgeScheduleOut, 200, "schedule"))
    for path, fn, method, model, code, name in routes:
        r.add_api_route(base + path, fn, methods=[method], response_model=model, status_code=code,
                        name=f"{tag}_knowledge_source_{name}", operation_id=f"{tag}_knowledge_source_{name}")


__all__ = ["build_category_routers"]
