"""/sandbox/v1/content: Content Command Center, and /sandbox/v1/portal/me (Mission 41 lane A; sandbox, pre-T00;
operator-approved OP-02/OP-04/OP-13/OP-14, beyond RC4).

* ``GET  /content/items``                                  content items with filters, status counts and facets
* ``GET  /content/items/{content_id}``                     one item: versions, timeline, assets, script, QC, approval,
                                                            schedule, publication, performance, revisions, actions
* ``GET  /content/items/{content_id}/storyboard``         the scenes of one version as the creative engine kept them
* ``GET  /content/items/{content_id}/media/{sha}/preview`` inline bytes of one of the item's assets (Range supported)
* ``GET  /content/items/{content_id}/media/{sha}/download`` the same bytes as an attachment
* ``GET  /content/items/{content_id}/media/{sha}/text``    a text file (captions, manifest) as bounded plain text
* ``GET  /content/items/{content_id}/package/download``    one version as a zip
* ``GET  /content/lifecycle/{item_id}``                    the one lifecycle of an item or of a content request (Mission 43)
* ``POST /content/items/{content_id}/approve|reject``      the existing approval decision (``decide_approval``)
* ``POST /content/items/{content_id}/revision``            reject with reviewer feedback, recorded as a revision request
* ``POST /content/items/{content_id}/regenerate``          a new production run that becomes the item's next version
* ``GET  /content/published``                              verified publications only (empty while live is OFF)
* ``GET  /content/overview``                               real counts for the portal overviews
* ``GET  /portal/me``                                       which portal the principal gets, and its permissions

Reads accept client principals (read-only). Scope always comes from the principal (``core.content_items``); a
platform administrator reads every client, audited, and never acts on a client's content. Every action goes through
the existing deterministic path: the approval decision function (roles, separation of duties, asset hash, content
version, dual/financial policy) and the production coordinator (scope, client lifecycle, provider gateway).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import zipfile
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask

from brain_nexus.core.authz import OTHER_PROPERTY, WHOLE_BRAND, Principal, is_client
from brain_nexus.core.clients import ClientError, is_platform_admin, operator_tenant, sees_supplier_costs
from brain_nexus.core.content_items import STATUSES, ContentCenter
from brain_nexus.core.content_requests import ContentRequests
from brain_nexus.core.resellers import own_look
from brain_nexus.core.service_names import ServiceId
from brain_nexus.media.client_spending import ClientSpending
from brain_nexus.media.media_status import NAME_PREFIX, MediaStatus, file_name
from brain_nexus.media.media_status import Origin as MediaOrigin
from brain_nexus.media.media_status import Release as MediaRelease
from brain_nexus.publishing.progress import JobProgress
from brain_nexus.sandbox.client_spending_router import PaidOffer
from brain_nexus.sandbox.client_spending_router import call as paid_call
from brain_nexus.sandbox.media_views import StepRequest

log = logging.getLogger("brain_nexus.sandbox.content")
MAX_TEXT = 200_000                 # bytes of one text preview
MAX_PACKAGE = 300 * 1024 ** 2      # bytes of the files of one package
ContentStatus = Literal["researching", "planning", "generating", "rendering", "quality_review", "revision_required",
                        "awaiting_approval", "approved", "scheduled", "publishing", "published", "failed", "held",
                        "cancelled"]
assert tuple(ContentStatus.__args__) == STATUSES  # type: ignore[attr-defined]  # one vocabulary


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- response models -----------------------------------------------------------------------------------------------
class ContentDestination(_Out):
    kind: Literal["account", "channel"]
    id: str
    label: str | None
    platform: str | None
    handle: str | None
    status: str | None


class ContentAutomationRef(_Out):
    automation_id: str
    name: str | None
    run_id: str
    trigger: str
    attempt: int


ContentPhaseKey = Literal["requested", "researching", "planning", "generating", "rendering", "quality_review",
                          "awaiting_approval", "approved", "scheduled", "publishing", "published", "performance",
                          "learning"]


class ContentItemSummary(_Out):
    content_id: str
    tenant_id: str
    client_name: str | None
    brand_id: str | None
    brand_name: str | None
    property_id: str | None
    title: str
    topic: str | None
    format: str | None
    format_label: str | None
    language: str | None = None  # what the run was asked for; null: not recorded
    providers: list[str] | None = None  # engines media was ordered from; null for a client (operators only)
    platform: str | None
    destination: ContentDestination | None
    automation: ContentAutomationRef | None
    origin: Literal["automation", "retry", "manual", "regeneration", "manual_edit"]
    status: ContentStatus
    status_label: str
    status_reason: str
    required_action: str | None
    reason_text: str | None = None  # the reason in words, without a code: what the pages show
    next_step: str | None = None
    stalled: bool
    version: int
    versions_count: int
    production_run_id: str | None
    approval_id: str | None
    approval_decision: str | None
    may_decide: bool = False  # it waits for an approval and this account may give it (Mission 45)
    scheduled_at: str | None
    publication_progress: JobProgress | None = None  # the publication job nearest to the public (Mission 45); null: none
    published_at: str | None
    thumbnail_sha256: str | None
    asset_count: int
    real_asset_count: int
    synthetic: bool
    media_status: MediaStatus | None = None  # origin and release of the version shown (Mission 44); null: no media yet
    holds: int
    created_at: str | None
    updated_at: str | None
    phase: ContentPhaseKey | None = None  # where it is between idea and learning (``content_lifecycle``)
    phase_label: str | None = None
    stopped_label: str | None = None      # why it does not move on (held, rejected, failed, cancelled); null: it moves
    media_kind: Literal["video", "image", "audio"] | None = None  # what can be played or looked at
    archived: bool = False
    archived_at: str | None = None
    archived_by: str | None = None
    archive_reason: str | None = None


class ContentStatusCount(_Out):
    status: ContentStatus
    label: str
    count: int


class ContentFacet(_Out):
    id: str
    label: str


class ContentFacets(_Out):
    clients: list[ContentFacet]
    brands: list[ContentFacet]
    platforms: list[ContentFacet]
    formats: list[ContentFacet]
    destinations: list[ContentFacet]
    automations: list[ContentFacet]
    languages: list[ContentFacet] = []
    providers: list[ContentFacet] = []  # operators only: always empty for a client


class ContentItemList(_Out):
    items: list[ContentItemSummary]
    total: int
    limit: int
    offset: int
    status_counts: list[ContentStatusCount]
    facets: ContentFacets
    archived_count: int = 0  # archived pieces that match the same filters
    truncated: bool  # a client has more records than one read covers: totals and counts cover only the newest
    live_publishing: Literal["OFF"]
    synthetic: Literal[True]


class ContentIdea(_Out):
    """An open content request: somebody wants a piece and nobody has started it yet."""

    request_id: str
    tenant_id: str
    client_name: str | None
    brand_id: str
    brand_name: str | None
    topic: str
    format_label: str
    requested_by: str
    wanted_by: str | None
    created_at: str | None


class ContentBoardColumn(_Out):
    phase: ContentPhaseKey
    label: str
    count: int
    items: list[ContentItemSummary]


class ContentBoard(_Out):
    ideas_count: int
    ideas: list[ContentIdea]
    columns: list[ContentBoardColumn]
    total: int
    archived_count: int
    facets: ContentFacets
    truncated: bool
    live_publishing: Literal["OFF"]
    synthetic: Literal[True]


class ContentVersion(_Out):
    version: int
    origin: Literal["automation", "retry", "manual", "regeneration", "manual_edit"]
    status: ContentStatus
    status_label: str
    status_reason: str
    reason_text: str | None = None
    created_at: str | None
    production_run_id: str | None
    automation_run_id: str | None
    run_status: str | None
    requested_by: str | None
    title: str | None
    payload_sha256: str | None
    approval_id: str | None
    approval_decision: str | None
    asset_count: int
    package_complete: bool | None


class ContentStageRef(_Out):
    index: int
    key: str
    name: str
    status: str
    reason: str
    started_at: str | None
    finished_at: str | None
    duration_ms: int | None


class ContentStageError(_Out):
    code: str
    message: str
    recoverable: bool
    recovery: str
    stage_index: int
    stage_key: str


class ContentEvent(_Out):
    kind: str
    at: str | None
    detail: str | None


class ContentPhase(_Out):
    key: str
    name: str
    status: str
    reason: str
    started_at: str | None
    finished_at: str | None
    duration_ms: int | None
    errors: list[ContentStageError]
    stages: list[ContentStageRef]
    events: list[ContentEvent]


class ContentAsset(_Out):
    sha256: str
    role: str | None
    kind: Literal["image", "video", "audio", "subtitle", "manifest", "document"]
    mime_type: str | None
    stage_key: str
    width: int | None
    height: int | None
    duration_ms: int | None
    synthetic: bool
    slide_index: int | None
    previewable: bool
    version: int
    media_status: MediaStatus | None = None


class ContentLink(_Out):
    """Mission 45: the registered page the text of a real piece leads to, or why it has no link."""

    code: str
    text: str
    page: str | None


class ContentScript(_Out):
    generation_execution_id: str
    workflow_id: str | None
    title: str | None
    text: str
    chars: int
    truncated: bool
    payload_sha256: str | None
    caption: str | None
    metadata_title: str | None
    metadata_description: str | None
    tags: list[str]
    alt_texts: list[str]
    synthetic: bool
    measured_link: ContentLink | None = None


class ContentScore(_Out):
    criterion: str
    score: float


class ContentCheck(_Out):
    key: str
    group: str | None
    required: bool
    present: bool
    ok: bool
    detail: str


class ContentHold(_Out):
    stage_index: int
    stage_key: str
    status: str
    reason: str


class ContentFinding(_Out):
    level: Literal["stops", "note"]  # stops: the piece is held until a person or a new version solves it
    code: str | None
    text: str


class ContentQuality(_Out):
    evaluation_status: str | None
    evaluation_reason: str | None
    scores: list[ContentScore]
    advisory: bool
    package_complete: bool | None
    package_missing: list[str]
    package_failing: list[str]
    checks: list[ContentCheck]
    holds: list[ContentHold]
    findings: list[ContentFinding] = []  # what the design check of the piece said (Mission 44)
    note: str


class ContentSignoff(_Out):
    approver_id: str
    human: bool
    capacity: str
    decision: str
    content_version: int
    policy: str
    note: str | None
    signed_at: str | None


class ContentApproval(_Out):
    approval_id: str
    decision: str
    asset_hash: str
    content_version: int
    requested_at: str | None
    expires_at: str | None
    approver_id: str | None
    approver_kind: str | None
    note: str | None
    revoked_reason: str | None
    signoffs: list[ContentSignoff]
    rule: str


class ContentSchedule(_Out):
    intent_id: str
    state: str
    scheduled_at: str | None
    timezone: str
    local_time: str
    channel_id: str
    platform: str
    publish_state: str
    manual_only: bool
    cancel_reason: str | None
    created_at: str | None


class ContentVerifiedPublication(_Out):
    job_id: str
    platform: str
    account_id: str
    platform_ref: str
    published_at: str | None
    progress: JobProgress


class ContentPublicationJob(_Out):
    job_id: str
    platform: str
    state: str
    synthetic: bool
    attempts: int
    last_code: str | None
    updated_at: str | None
    progress: JobProgress  # where it stands, in plain words (Mission 45)
    planned_for: str | None


class ContentPublication(_Out):
    verified: list[ContentVerifiedPublication]
    synthetic_deliveries: int
    jobs: list[ContentPublicationJob]
    note: str


class ContentObservation(_Out):
    metric: str
    value: float | None


class ContentFigures(_Out):
    """What the platform reported for one publication of this piece (Mission 45). A missing figure is null, never 0."""
    job_id: str
    platform: str
    video_id: str
    source: Literal["analytics_api", "reporting_api"]
    period_start: str
    period_end: str
    synthetic: bool
    fetched_at: str
    state: Literal["current", "old", "ended"]
    metrics: list[ContentObservation]


class ContentPerformance(_Out):
    figures: list[ContentFigures]
    status: str
    reason: str | None
    observations: list[ContentObservation]
    synthetic: bool
    verified_analytics: bool
    note: str


class ContentRevisionOut(_Out):
    revision_id: str
    kind: Literal["revision_requested", "regeneration", "manual_edit"]
    source_version: int
    new_version: int | None
    feedback: str | None
    requested_by: str
    requested_human: bool
    created_at: str | None


class ContentRetry(_Out):
    automation_run_id: str | None
    attempt: int | None
    max_attempts: int | None
    automation_status: str | None
    error_code: str | None
    error: str | None
    retryable: bool


class ContentActionState(_Out):
    allowed: bool
    reason: str | None


class ContentRunAction(ContentActionState):
    run_id: str | None


class ContentScheduleAction(ContentActionState):
    intent_id: str | None


class ContentActions(_Out):
    approve: ContentActionState
    why_not_publish: Literal["ROLE", "OTHER_PROPERTY", "OWN_WORK", "TAKEN_OVER", "SIGNED", "CLOSED", "NO_ACCOUNT"] | None = Field(
        description="why the person who asks cannot approve for a publication; a rehearsal and a refusal can still be possible")
    reject: ContentActionState
    request_revision: ContentActionState
    regenerate: ContentActionState
    retry_automation: ContentRunAction
    resume: ContentRunAction
    archive: ContentActionState | None = None
    restore: ContentActionState | None = None
    cancel_schedule: ContentScheduleAction | None = None
    # Mission 45 (T015): the piece waits because nearly the same subject is planned: a new version needs its own purpose
    needs_purpose: bool = False
    asset_hash: str | None
    content_version: int | None
    expected_version: int


class ContentCosts(_Out):
    provider_requests: int | None
    mock_requests: int | None
    real_requests: int | None
    real_spent_microcredits: int | None
    estimated_upper_bound_units: int | None
    automation_estimated_microcredits: int | None
    automation_actual_microcredits: int | None
    real_spend_authorized: bool
    media: list[StepRequest] = []  # the pictures, voices and clips this version ordered (Mission 44)


class ContentLinks(_Out):
    execution: str | None
    production_run: str | None
    automation: str | None


class ContentCategory(_Out):
    path: str
    primary: bool


class ContentRightsCount(_Out):
    status: str
    files: int


class ContentRights(_Out):
    by_status: list[ContentRightsCount]
    not_in_library: int


class ContentResearch(_Out):
    title: str
    source: str | None
    source_kind: str | None
    level: str
    usage: str
    freshness: str | None
    category: str | None
    synthetic: bool
    item_id: str | None = None
    supports_claims: bool = False   # whether a statement of the piece may rest on it
    permission: str | None = None   # why it may be used
    used_at: str | None = None
    used_by: list[str] = []         # the roles that got it


class ContentAgent(_Out):
    role_id: str | None
    role: str | None = None
    capability_id: str | None
    capability: str | None = None
    status: str | None


class ContentProvider(_Out):
    stage_index: int
    stage: str
    kind: Literal["real", "simulated", "computed"]
    provider_id: ServiceId | None
    model_id: ServiceId | None
    origin: str | None


class ContentInternal(_Out):
    research: list[ContentResearch] | None
    agents: list[ContentAgent] | None
    providers: list[ContentProvider] | None


class ContentAbout(_Out):
    """Null means that no record says it ("not reported"). ``internal`` is null for a client viewer."""

    category: list[ContentCategory] | None
    generation: Literal["real", "simulated", "mixed"] | None
    rights: ContentRights | None
    internal: ContentInternal | None


class ContentPhaseOutput(_Out):
    kind: Literal["research", "script", "media", "quality", "approval", "schedule", "publication", "performance"]
    label: str
    assets: list[str]


class ContentLifecyclePhase(_Out):
    key: ContentPhaseKey
    label: str
    state: Literal["done", "current", "held", "failed", "rejected", "cancelled", "not_needed", "not_started"]
    started_at: str | None
    finished_at: str | None
    note: str | None
    outputs: list[ContentPhaseOutput]


class ContentLifecycle(_Out):
    item_id: str
    content_id: str | None
    request_id: str | None
    tenant_id: str
    version: int | None
    versions_count: int
    status: ContentStatus | None
    status_label: str | None
    reason: str
    required_action: str | None
    current: ContentPhaseKey
    current_label: str
    stopped: Literal["held", "rejected", "failed", "cancelled", "revision_requested"] | None
    stopped_label: str | None
    phases: list[ContentLifecyclePhase]


class ContentTextPreview(_Out):
    sha256: str
    mime_type: str
    text: str
    truncated: bool
    synthetic: bool


class StoryboardDirection(_Out):
    objective: str | None
    audience: str | None
    hook: str | None
    visual_concept: str | None
    setting: str | None
    narrative: str | None
    motion: str | None
    presenter: str | None
    cta: str | None
    disclosures: list[str]
    prohibited: list[str]


class StoryboardPresenter(_Out):
    visible: bool | None
    seconds: float | None
    framing: str | None
    position: str | None


class StoryboardShot(_Out):
    kind: str | None
    start_s: float | None
    end_s: float | None
    words: str | None
    motion: str | None


class StoryboardRelevance(_Out):
    ok: bool
    score: float | None
    reasons: list[str]
    note: str | None  # what the engine did about it, e.g. the picture is not shown


class StoryboardScene(_Out):
    scene_id: str
    start_s: float | None
    end_s: float | None
    narration: str | None
    words: str | None  # the line on the screen
    objective: str | None
    carried_by: str | None
    subject: str | None
    background: str | None
    foreground: str | None
    presenter: StoryboardPresenter | None
    shots: list[StoryboardShot]
    transition: str | None  # into this scene
    relevance: StoryboardRelevance | None


class PieceStoryboard(_Out):
    direction: StoryboardDirection
    scenes: list[StoryboardScene]


class ContentStoryboard(_Out):
    content_id: str
    version: int
    storyboard: PieceStoryboard | None  # null: no storyboard was kept with this version


class ContentItemDetail(ContentItemSummary):
    about: ContentAbout
    selected_version: int
    selected_status: ContentStatus
    selected_status_label: str
    selected_status_reason: str
    selected_required_action: str | None
    selected_reason_text: str | None = None
    selected_next_step: str | None = None
    versions: list[ContentVersion]
    timeline: list[ContentPhase]
    assets: list[ContentAsset]
    script: ContentScript | None
    quality: ContentQuality
    approval: ContentApproval | None
    schedule: ContentSchedule | None
    publication: ContentPublication
    performance: ContentPerformance
    knowledge_references: int | None
    revisions: list[ContentRevisionOut]
    retry: ContentRetry
    actions: ContentActions
    costs: ContentCosts | None
    costs_visible: bool
    links: ContentLinks
    live_publishing: Literal["OFF"]
    publication_note: str


class ContentActionOut(_Out):
    content_id: str
    action: Literal["approve", "reject", "request_revision", "regenerate", "archive", "restore"]
    outcome: str
    approval_decision: str | None
    new_version: int | None
    production_run_id: str | None
    item: ContentItemDetail


class PublishedItem(_Out):
    tenant_id: str
    job_id: str
    brand_id: str
    platform: str
    account_id: str
    platform_ref: str
    format: str
    approval_id: str | None
    asset_sha256: str
    published_at: str | None
    media_status: MediaStatus
    progress: JobProgress


class NotPublications(_Out):
    synthetic_deliveries: int
    synthetic_receipts: int
    prepared_schedules: int
    private_uploads: int


class PublishedList(_Out):
    items: list[PublishedItem]
    total: int
    limit: int
    offset: int
    not_publications: NotPublications
    live_publishing: Literal["OFF"]
    explanation: str
    rule: str


class OverviewClient(_Out):
    tenant_id: str
    name: str | None
    items: int
    awaiting_approval: int
    revision_required: int
    failed: int
    held: int
    scheduled: int
    published: int
    pending_approvals: int


class OverviewPerformance(_Out):
    reported: bool
    views: int | None
    engagement_rate: float | None
    reason: str


class ContentByOrigin(_Out):
    """Pieces per origin of their media; a test fixture is never counted as produced content without saying so."""
    test_fixture: int
    real_ai_generated: int
    own_render: int
    uploaded: int
    unknown: int
    no_media: int


class ContentOverview(_Out):
    items: int
    by_origin: ContentByOrigin
    in_production: int
    status_counts: list[ContentStatusCount]
    scheduled_next_7_days: int
    pending_approvals: int
    published_verified: int
    clients: list[OverviewClient]
    truncated: bool
    performance: OverviewPerformance
    live_publishing: Literal["OFF"]
    synthetic: Literal[True]
    generated_at: str


class PortalLogo(_Out):
    version: int = Field(description="asks for the file again when the look changed (/portal/look/preview)")
    on_dark: bool = Field(description="false: it stands on a light plate")


class PortalLook(_Out):
    name: str
    button_colour: str | None
    accent_colour: str | None
    logo: PortalLogo | None


class PortalMe(_Out):
    portal: Literal["super_admin", "client"]
    platform_role: Literal["platform_admin", "platform_operator", "platform_reviewer", "platform_member"] | None
    client_role: Literal["client_admin", "approver", "editor", "client_viewer", "member"] | None
    actor_id: str
    human: bool
    roles: list[str]
    tenant_id: str
    brand_id: str | None
    property_id: str | None
    operator_tenant_id: str
    permissions: list[str]
    notes: list[str]
    look: PortalLook | None = Field(default=None, description="how the application looks for the people of this client; null: as always")


# ---- request models ------------------------------------------------------------------------------------------------
class ContentDecisionIn(_In):
    asset_hash: str = Field(min_length=1, max_length=128)
    content_version: int | None = Field(default=None, ge=1)
    expected_version: int = Field(ge=1)
    note: str | None = Field(default=None, max_length=1000)
    for_publication: bool = False  # approve only: say that exactly this version may be published
    # Mission 45 (approve only): the passport that was shown, and the open checks the person confirms by name
    passport_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    confirmed_checks: list[str] = Field(default_factory=list, max_length=10)


class ContentRevisionIn(_In):
    asset_hash: str = Field(min_length=1, max_length=128)
    content_version: int | None = Field(default=None, ge=1)
    expected_version: int = Field(ge=1)
    feedback: str = Field(min_length=3, max_length=2000)


class ContentArchiveIn(_In):
    expected_version: int = Field(ge=1)
    reason: str | None = Field(default=None, min_length=3, max_length=500)


class ContentPaidVersion(_In):
    confirm: bool = Field(description="the person has read the highest cost and wants the real version")
    max_microcredits: int = Field(ge=1, description="exactly the highest cost that was shown")
    code: str | None = Field(default=None, max_length=40, description="the code of the person; not needed on a server")


class ContentPaidOfferIn(_In):
    expected_version: int = Field(ge=1)


class ContentRegenerateIn(_In):
    expected_version: int = Field(ge=1)
    feedback: str | None = Field(default=None, min_length=3, max_length=2000)
    # Mission 45 (T015): what this piece is for although one about nearly the same subject is planned
    other_purpose: str | None = Field(default=None, min_length=3, max_length=300)
    # Mission 45: a new version costs nothing unless a person confirms exactly the highest cost that was shown
    paid: ContentPaidVersion | None = None


# ---- portal ----------------------------------------------------------------------------------------------------------
OPERATOR_ROLES = frozenset({"publisher", "brand_editor", "tenant_admin", "automation_runner", "account_admin"})
REVIEWER_ROLES = frozenset({"sandbox_approver", "financial_reviewer", "billing_approver"})


def portal_view(p: Principal) -> dict[str, Any]:
    """Deterministic portal + permission summary for the shell. Every endpoint still enforces its own rule."""
    from brain_nexus.core.approval_decision import DECIDER_ROLES, is_workload
    from brain_nexus.core.content_items import AUTHOR_ROLES, REGEN_ROLES

    op = operator_tenant()
    in_op = p.scope.tenant_id == op and not is_client(p)
    admin = is_platform_admin(p)
    platform_role = ("platform_admin" if admin else
                     "platform_operator" if in_op and p.roles & OPERATOR_ROLES else
                     "platform_reviewer" if in_op and p.roles & REVIEWER_ROLES else
                     "platform_member" if in_op else None)
    client_role = None
    if not in_op:
        client_role = ("client_viewer" if is_client(p) else
                       "client_admin" if "tenant_admin" in p.roles and p.scope.brand_id is None else
                       "approver" if p.roles & DECIDER_ROLES else
                       "editor" if p.roles & AUTHOR_ROLES else "member")
    internal = not is_client(p)
    perms = {"content.read"}
    if admin:
        perms |= {"clients.manage", "clients.read_all", "content.read_all_clients", "plans.manage",
                  "intelligence.taxonomy.manage"}
    if in_op:
        perms |= {"platform.health", "platform.providers", "platform.agents"}
    if internal and p.roles & DECIDER_ROLES and not is_workload(p):
        perms.add("content.decide")
    if internal and p.roles & AUTHOR_ROLES:
        perms.add("automations.author")
    if internal and p.roles & REGEN_ROLES:
        perms.add("content.regenerate")
    if internal and p.roles & {"sandbox_approver", "tenant_admin"}:
        perms.add("automations.approve")
    if sees_supplier_costs(p):
        perms.add("costs.supplier")
    if internal and "tenant_admin" in p.roles and p.scope.brand_id is None:
        perms |= {"team.manage", "client.settings"}
    notes = []
    if in_op and not admin:
        notes.append("Cross-client reads need a human platform_admin with a tenant-wide membership in the platform "
                     "operator tenant; this membership reads the operator tenant only.")
    if is_client(p):
        notes.append("Client viewer accounts are read-only: approvals and changes are made by the client's team.")
    return {"portal": "super_admin" if in_op else "client", "platform_role": platform_role, "client_role": client_role,
            "actor_id": p.actor_id, "human": bool(p.human), "roles": sorted(p.roles), "tenant_id": p.scope.tenant_id,
            "brand_id": p.scope.brand_id, "property_id": p.scope.property_id, "operator_tenant_id": op,
            "permissions": sorted(perms), "notes": notes}


# ---- router ----------------------------------------------------------------------------------------------------------
def _not_authorized(e: Exception) -> Any:
    """The Cloudinary activation refusal as the API answers it (the creative-asset routes answer the same)."""
    from brain_nexus.sandbox.service import SandboxError

    codes = list(getattr(e, "codes", ()) or ())
    return SandboxError(503, "CLOUDINARY_NOT_AUTHORIZED", str(e)[:300], details={"codes": codes} if codes else None)


def _media_store(db: Any = None, *, optional: bool = False, owner_check: Any = None) -> Any:
    """The one configured media store (local / s3 / any backend the factory adds). ``optional``: ``None`` when no
    store is configured (the run's own artifacts may still serve the bytes); otherwise a 503, never a leak.

    Mission 41 Lane G (finding 13; operator-approved beyond RC4, OP-10): ``db`` governs the Cloudinary store by the
    live activation records in the database, exactly like the creative-asset path (``media_router.store``); without
    it the store fell back to the database-issued grant file, so the two surfaces could disagree. ``owner_check``
    runs before any provider read. A refusal is 503 ``CLOUDINARY_NOT_AUTHORIZED`` (never a fallback)."""
    from brain_nexus.media import s3_store
    from brain_nexus.sandbox.service import SandboxError

    root = os.environ.get("BN_MEDIA_STORE_DIR")
    if optional and not root and s3_store.selected_backend() == "local":
        return None
    try:
        return s3_store.store_from_env(root, db=db, owner_check=owner_check)
    except Exception as e:  # noqa: BLE001 - an unconfigured store is a 503, never a 500 or a leak
        if getattr(e, "code", None) == "CLOUDINARY_NOT_AUTHORIZED":
            raise _not_authorized(e) from None
        raise SandboxError(503, "MEDIA_STORE_NOT_CONFIGURED", f"the media store is not configured "
                                                              f"({type(e).__name__})") from None


def _parse_day(v: str | None, name: str) -> datetime | None:
    from brain_nexus.sandbox.service import SandboxError

    if v is None or v == "":
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        raise SandboxError(422, "VALIDATION_FAILED",
                           f"{name} must be a date (YYYY-MM-DD) or an RFC 3339 time") from None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def build_content_router(svc: Any) -> APIRouter:
    from brain_nexus.sandbox.multiclient_router import STANDARD_ERRORS
    from brain_nexus.sandbox.service import SandboxError

    center = ContentCenter(svc.db, svc.settings)
    money = ClientSpending(svc)
    r = APIRouter(prefix="/sandbox/v1", tags=["content"], responses=STANDARD_ERRORS)

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    def reader(authorization: str | None) -> Principal:
        return svc.principal(authorization, client_ok=True)

    def actor(authorization: str | None) -> Principal:
        p = svc.principal(authorization, client_ok=True)
        if is_client(p):
            raise SandboxError(403, "FORBIDDEN", "client viewer accounts are read-only")
        return p

    def corr(request: Request) -> str:
        return getattr(request.state, "correlation_id", "missing-correlation-id")

    def idempotent(p: Principal, request: Request, op: str, body: BaseModel, fn) -> JSONResponse:
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip() or len(key) > 200:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "query": str(request.url.query),
                                       "body": body.model_dump(mode="json")}, sort_keys=True,
                                      separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            result = fn()
            svc._save_idem(p, op, key, h, 200, result)
            return JSONResponse(status_code=200, content=result)

    def _keep_deliverables(p: Principal, tenant: str, brand: str, approval_id: str) -> None:
        """Mission 43: after an approval, its finished files go to the media library, and to the managed store when one
        is selected. It runs after the answer and never changes the decision: a failure is logged and stays visible and
        retryable in the library."""
        from brain_nexus.media import deliverables, media_jobs

        try:
            st = media_jobs.job_store(db=svc.db)
            if st is not None:
                deliverables.sync_approved(svc.db, st, tenant, brand, actor_id=p.actor_id, actor_human=p.human,
                                           approval_id=approval_id)
        except Exception as e:  # noqa: BLE001
            log.warning("approved deliverables were not collected (%s)", getattr(e, "code", type(e).__name__))

    # ---- reads -------------------------------------------------------------------------------------------------
    @r.get("/content/items", response_model=ContentItemList)
    def items(tenant_id: str | None = None, brand_id: str | None = None, platform: str | None = None,
              destination: str | None = None, format: str | None = None,
              origin: MediaOrigin | None = None, release: MediaRelease | None = None,
              language: str | None = Query(default=None, max_length=32), provider: str | None = Query(default=None, max_length=64),
              status: list[ContentStatus] | None = Query(default=None), automation_id: str | None = None,
              created_from: str | None = None, created_to: str | None = None,
              q: str | None = Query(default=None, max_length=200), phase: ContentPhaseKey | None = None, archived: bool = False,
              limit: int = Query(default=25, ge=1, le=100),
              offset: int = Query(default=0, ge=0), authorization: str | None = Header(default=None)):
        """Pieces, newest first. Archived pieces are listed only with ``archived=true``, and then only they."""
        p = reader(authorization)
        return call(center.list, p, tenant_id=tenant_id, brand_id=brand_id, platform=platform,
                    destination=destination, fmt=format, origin=origin, release=release,
                    language=language, provider=provider, status=list(status or []), automation_id=automation_id,
                    created_from=_parse_day(created_from, "created_from"),
                    created_to=_parse_day(created_to, "created_to"), q=q, phase=phase, archived=archived, limit=limit, offset=offset)

    @r.get("/content/board", response_model=ContentBoard)
    def board(tenant_id: str | None = None, brand_id: str | None = None, platform: str | None = None,
              destination: str | None = None, format: str | None = None,
              origin: MediaOrigin | None = None, release: MediaRelease | None = None,
              language: str | None = Query(default=None, max_length=32), provider: str | None = Query(default=None, max_length=64),
              automation_id: str | None = None, created_from: str | None = None, created_to: str | None = None,
              q: str | None = Query(default=None, max_length=200), per_phase: int = Query(default=6, ge=1, le=24),
              authorization: str | None = Header(default=None)):
        """From the idea to what was learned: open requests, then the pieces at each step of the one lifecycle."""
        return call(center.board, reader(authorization), tenant_id=tenant_id, brand_id=brand_id, platform=platform,
                    destination=destination, fmt=format, origin=origin, release=release, language=language, provider=provider,
                    automation_id=automation_id, created_from=_parse_day(created_from, "created_from"),
                    created_to=_parse_day(created_to, "created_to"), q=q, per_phase=per_phase)

    @r.get("/content/items/{content_id}", response_model=ContentItemDetail)
    def item(content_id: str, tenant_id: str | None = None, version: int | None = Query(default=None, ge=1),
             authorization: str | None = Header(default=None)):
        p = reader(authorization)
        return call(center.get, p, content_id, tenant_id=tenant_id, version=version)

    @r.get("/content/items/{content_id}/storyboard", response_model=ContentStoryboard)
    def storyboard(content_id: str, tenant_id: str | None = None, version: int | None = Query(default=None, ge=1),
                   authorization: str | None = Header(default=None)):
        """The direction and the scenes of one version. Null when none was kept; picture prompts are never returned."""
        return call(center.storyboard, reader(authorization), content_id, tenant_id=tenant_id, version=version)

    @r.get("/content/lifecycle/{item_id}", response_model=ContentLifecycle)
    def lifecycle(item_id: str, tenant_id: str | None = None, version: int | None = Query(default=None, ge=1),
                  authorization: str | None = Header(default=None)):
        """The one lifecycle of a content item (``pr-…``, ``ar-…``) or of a content request (``rq-<request id>``)."""
        p = reader(authorization)
        if item_id.startswith("rq-"):
            return call(ContentRequests(center).lifecycle, p, item_id[3:], tenant_id=tenant_id)
        return call(center.lifecycle, p, item_id, tenant_id=tenant_id, version=version)

    def _read(p: Principal, content_id: str, sha: str, tenant_id: str | None, *, audit: bool
              ) -> tuple[bytes, str, bool]:
        """Object ownership first (the asset must belong to an item in the caller's scope), then the registered
        lifecycle (deleted / expired / held assets are refused), then the bytes: the configured media store, else
        the production run's own artifact file. Either way the bytes must hash to ``sha`` before one is served."""
        from brain_nexus.agents.central_brain.production_b9c import runs_dir
        from brain_nexus.media import artifacts as art
        from brain_nexus.media.lifecycle import MediaAssetRegistry
        from brain_nexus.media.store import AssetCorrupted, AssetNotFound
        from brain_nexus.sandbox.media_router import _download_mime

        src = call(center.media_asset, p, content_id, sha, tenant_id=tenant_id, audit=audit)
        tid, brand, asset = src["tenant_id"], src["brand_id"], src["asset"]
        registered = MediaAssetRegistry(svc.db).get(tid, brand, sha) is not None

        def lifecycle(t: str, b: str, s: str) -> None:
            """Registered: its lifecycle decides (deleted / expired / held assets are refused)."""
            if (t, b, s) != (tid, brand, sha):  # a provider read only ever concerns the asset proven owned above
                raise SandboxError(404, "NOT_FOUND", "asset not found")
            if registered:
                try:
                    art.access_state(svc.db, t, b, s)
                except art.AccessRefused as e:
                    raise SandboxError(e.status, e.code, e.message) from None

        lifecycle(tid, brand, sha)
        data: bytes | None = None
        mime: str | None = None
        synthetic = bool(asset["synthetic"])
        # Mission 41 Lane G (finding 13): the database governs a Cloudinary store (live activation records), and the
        # lifecycle check runs again immediately before any provider read
        store = _media_store(svc.db, optional=True, owner_check=lifecycle)
        if store is not None:
            try:
                rec = store.head(tid, brand, sha)
                data = store.get(tid, brand, sha)  # verifies the content hash before serving
                mime, synthetic = _download_mime(rec.info.mime_type, data), bool(rec.provenance.synthetic)
            except AssetNotFound:
                data = None
            except AssetCorrupted:
                raise SandboxError(409, "ASSET_CORRUPTED", "stored bytes do not match the content hash") from None
            except SandboxError:
                raise  # the lifecycle refused the read (before any provider request)
            except Exception as e:  # noqa: BLE001 - a store outage is a 503 with the error type only (no leak)
                if getattr(e, "code", None) == "CLOUDINARY_NOT_AUTHORIZED":  # e.g. this client is not activated
                    raise _not_authorized(e) from None
                raise SandboxError(503, "MEDIA_STORE_UNAVAILABLE", f"the media store refused the read "
                                                                   f"({type(e).__name__})") from None
        if data is None and src["file"] and src["pipeline"]:
            root = (runs_dir() / src["run_id"] / src["pipeline"] / "artifacts" / "media").resolve()
            path = (root / src["file"]).resolve()
            if path.parent == root and path.is_file():
                raw = path.read_bytes()
                if hashlib.sha256(raw).hexdigest() != sha:
                    raise SandboxError(409, "ASSET_CORRUPTED", "the run artifact does not match its recorded hash")
                data, mime = raw, asset["mime_type"] or _download_mime(None, raw)
        if data is None:
            raise SandboxError(404, "NOT_STORED", "the asset is recorded on the run but its bytes are in neither the "
                                                  "media store nor the run's artifacts")
        return data, mime or "application/octet-stream", synthetic

    def _bytes(request: Request, p: Principal, content_id: str, sha: str, tenant_id: str | None,
               inline: bool) -> Response:
        from brain_nexus.sandbox.media_router import _EXT, _ranged

        rng = request.headers.get("range") or ""
        data, mime, synthetic = _read(p, content_id, sha, tenant_id,
                                      audit=not rng or rng.replace(" ", "").startswith("bytes=0-"))
        headers = {"X-Content-SHA256": sha, "X-Synthetic": "true" if synthetic else "false",
                   "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
        if inline:
            if mime not in asset_previewable():
                raise SandboxError(415, "NOT_PREVIEWABLE", f"{mime} has no inline preview; use the download")
            headers.update({"Content-Disposition": "inline",
                            "Content-Security-Policy": "default-src 'none'; sandbox"})
        else:
            headers["Content-Disposition"] = (f'attachment; filename="{NAME_PREFIX if synthetic else ""}{content_id[:11]}-'
                                              f'{sha[:12]}.{_EXT.get(mime, "bin")}"')
        return _ranged(request, data, mime, sha, headers)

    def asset_previewable() -> frozenset[str]:
        from brain_nexus.core.content_items import PREVIEWABLE

        return PREVIEWABLE

    _MEDIA = {200: {"description": "the stored bytes; X-Content-SHA256 carries the verified hash, X-Synthetic the "
                                   "provenance", "content": {"application/octet-stream": {}}},
              206: {"description": "one byte range"}, 416: {"description": "range not satisfiable"}}

    @r.get("/content/items/{content_id}/media/{sha}/preview", response_class=Response, responses=_MEDIA)
    def preview(content_id: str, sha: str, request: Request, tenant_id: str | None = None,
                authorization: str | None = Header(default=None)) -> Response:
        return _bytes(request, reader(authorization), content_id, sha, tenant_id, inline=True)

    @r.get("/content/items/{content_id}/media/{sha}/download", response_class=Response, responses=_MEDIA)
    def download(content_id: str, sha: str, request: Request, tenant_id: str | None = None,
                 authorization: str | None = Header(default=None)) -> Response:
        return _bytes(request, reader(authorization), content_id, sha, tenant_id, inline=False)

    @r.get("/content/items/{content_id}/media/{sha}/text", response_model=ContentTextPreview)
    def text_preview(content_id: str, sha: str, tenant_id: str | None = None,
                     authorization: str | None = Header(default=None)):
        """The first part of a text file (captions, manifest, storyboard text, article) as plain text."""
        data, mime, synthetic = _read(reader(authorization), content_id, sha, tenant_id, audit=True)
        base = mime.split(";")[0].strip().lower()
        if not (base.startswith("text/") or base in ("application/json", "application/x-subrip")):
            raise SandboxError(415, "NOT_PREVIEWABLE", f"{base} is not a text file")
        return {"sha256": sha, "mime_type": base, "text": data[:MAX_TEXT].decode("utf-8", "replace"),
                "truncated": len(data) > MAX_TEXT, "synthetic": synthetic}

    @r.get("/content/items/{content_id}/package/download", response_class=Response, responses={
        200: {"description": "a zip archive of one version", "content": {"application/zip": {}}}})
    def package(content_id: str, tenant_id: str | None = None, version: int | None = Query(default=None, ge=1),
                authorization: str | None = Header(default=None)) -> Response:
        """One version as a zip: its files, its script and captions, and ``contents.json`` with every file's hash. A file
        that cannot be read (deleted, expired, on hold, missing) is left out and named there with the reason."""
        from brain_nexus.sandbox.media_router import _EXT

        p = reader(authorization)
        item = call(center.get, p, content_id, tenant_id=tenant_id, version=version)
        n = item["selected_version"]
        files, left_out, total = [], [], 0
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            for i, a in enumerate((x for x in item["assets"] if x["version"] == n), 1):
                try:
                    data, mime, synthetic = _read(p, content_id, a["sha256"], tenant_id, audit=True)
                except SandboxError as e:
                    left_out.append({"sha256": a["sha256"], "role": a["role"], "reason": e.error_code})
                    continue
                total += len(data)
                if total > MAX_PACKAGE:
                    raise SandboxError(413, "PACKAGE_TOO_LARGE", f"the files of this version are larger than "
                                                                 f"{MAX_PACKAGE // 1024 ** 2} MB; download them one by one")
                role = re.sub(r"[^A-Za-z0-9_-]+", "_", a["role"] or a["kind"])[:40]
                name = file_name(f"{i:02d}-{role}-{a['sha256'][:8]}.{_EXT.get(mime, 'bin')}", a["media_status"], synthetic=synthetic)
                z.writestr(name, data)
                files.append({"file": name, "sha256": a["sha256"], "role": a["role"], "mime_type": mime,
                              "synthetic": synthetic, "media_status": a["media_status"]})
            s = item["script"]
            if s:
                z.writestr("script.txt", s["text"])
                if s["caption"]:
                    z.writestr("caption.txt", s["caption"])
            if not files and not s:
                raise SandboxError(404, "NOT_STORED", "this version has no file to download")
            z.writestr("contents.json", json.dumps(
                {"content_id": content_id, "version": n, "title": item["title"], "status": item["selected_status"],
                 "synthetic": item["synthetic"], "media_status": item["media_status"], "published": False if item["selected_status"] != "published" else True,
                 "files": files, "left_out": left_out}, ensure_ascii=False, indent=2))
        return Response(buf.getvalue(), media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="{file_name(f"{content_id[:11]}-v{n}.zip", item["media_status"])}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff"})

    @r.get("/content/published", response_model=PublishedList)
    def published(tenant_id: str | None = None, limit: int = Query(default=25, ge=1, le=100),
                  offset: int = Query(default=0, ge=0), authorization: str | None = Header(default=None)):
        return call(center.published, reader(authorization), tenant_id=tenant_id, limit=limit, offset=offset)

    @r.get("/content/overview", response_model=ContentOverview)
    def overview(tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(center.overview, reader(authorization), tenant_id=tenant_id)

    @r.get("/portal/me", response_model=PortalMe)
    def portal_me(authorization: str | None = Header(default=None)):
        p = reader(authorization)
        return {**portal_view(p), "look": own_look(svc.db, p.scope.tenant_id)}

    # ---- actions -----------------------------------------------------------------------------------------------
    def _current(p: Principal, content_id: str, tenant_id: str | None, expected: int):
        d, versions, ctx, actions = call(center.current_for_action, p, content_id, tenant_id)
        if is_platform_admin(p) or p.scope.tenant_id != d.tid:
            raise SandboxError(403, "SCOPE_DENIED", "a platform administrator reads client content; only the "
                                                    "client's own team acts on it")
        if expected != len(versions):
            raise SandboxError(409, "VERSION_CHANGED", f"the item is now at version {len(versions)}; review it "
                                                       "again before acting", details={"version": len(versions)})
        return d, versions, ctx, actions

    def _decide(p: Principal, request: Request, content_id: str, tenant_id: str | None, decision: str,
                asset_hash: str, content_version: int | None, expected: int, note: str | None,
                for_publication: bool = False, passport_sha256: str | None = None, confirmed_checks: list[str] | None = None):
        from brain_nexus.sandbox.models import ApprovalDecisionRequest

        d, versions, ctx, _ = _current(p, content_id, tenant_id, expected)
        ap = ctx["approval"]
        if ap is None:
            raise SandboxError(409, "NO_APPROVAL_REQUEST", "this version has no approval request yet")
        out = svc.decide_approval(p, str(ap["approval_id"]), ApprovalDecisionRequest(
            decision=decision, asset_hash=asset_hash, note=note, content_version=content_version,
            for_publication=for_publication, passport_sha256=passport_sha256, confirmed_checks=confirmed_checks or []),
            correlation_id=corr(request))
        return d, versions, ap, out

    def _result(p: Principal, content_id: str, tenant_id: str | None, action: str, outcome: str,
                decision: str | None, new_version: int | None, run_id: str | None) -> dict[str, Any]:
        item_view = call(center.get, p, content_id, tenant_id=tenant_id)
        return ContentActionOut.model_validate(
            {"content_id": content_id, "action": action, "outcome": outcome, "approval_decision": decision,
             "new_version": new_version, "production_run_id": run_id, "item": item_view}).model_dump(mode="json")

    @r.post("/content/items/{content_id}/approve", response_model=ContentActionOut)
    def approve(content_id: str, body: ContentDecisionIn, request: Request, tenant_id: str | None = None,
                authorization: str | None = Header(default=None)):
        p = actor(authorization)
        done: list[tuple[str, str, str]] = []

        def run() -> dict[str, Any]:
            d, _, ap, out = _decide(p, request, content_id, tenant_id, "approve", body.asset_hash,
                                    body.content_version, body.expected_version, body.note, body.for_publication,
                                    body.passport_sha256, body.confirmed_checks)
            if out["decision"] == "GO":
                done.append((d.tid, ap["brand_id"], str(ap["approval_id"])))
            return _result(p, content_id, tenant_id, "approve", out["decision"], out["decision"], None, None)

        answer = idempotent(p, request, f"content_approve:{content_id}", body, run)
        if done:
            answer.background = BackgroundTask(_keep_deliverables, p, *done[0])
        return answer

    @r.post("/content/items/{content_id}/reject", response_model=ContentActionOut)
    def reject(content_id: str, body: ContentDecisionIn, request: Request, tenant_id: str | None = None,
               authorization: str | None = Header(default=None)):
        p = actor(authorization)

        def run() -> dict[str, Any]:
            _, _, _, out = _decide(p, request, content_id, tenant_id, "reject", body.asset_hash,
                                   body.content_version, body.expected_version, body.note)
            return _result(p, content_id, tenant_id, "reject", out["decision"], out["decision"], None, None)

        return idempotent(p, request, f"content_reject:{content_id}", body, run)

    @r.post("/content/items/{content_id}/revision", response_model=ContentActionOut)
    def revision(content_id: str, body: ContentRevisionIn, request: Request, tenant_id: str | None = None,
                 authorization: str | None = Header(default=None)):
        p = actor(authorization)

        def run() -> dict[str, Any]:
            d, versions, ap, out = _decide(p, request, content_id, tenant_id, "reject", body.asset_hash,
                                           body.content_version, body.expected_version, body.feedback[:1000])
            call(center.record_revision, p, d, content_id, versions, kind="revision_requested",
                 feedback=body.feedback, approval_id=str(ap["approval_id"]))
            return _result(p, content_id, tenant_id, "request_revision", "REVISION_REQUESTED", out["decision"],
                           None, None)

        return idempotent(p, request, f"content_revision:{content_id}", body, run)

    def _theirs(reason: str) -> None:
        """Mission 46: it is closed because the person works for one property and the piece is not about it."""
        if reason in (WHOLE_BRAND, OTHER_PROPERTY):
            raise SandboxError(403, "SCOPE_DENIED", reason)

    def _may_regenerate(p: Principal, content_id: str, tenant_id: str | None, expected: int):
        d, versions, _, actions = _current(p, content_id, tenant_id, expected)
        if center.regeneration_of(d, content_id, versions) is not None:
            raise SandboxError(409, "ALREADY_REGENERATED", f"version {len(versions)} was already regenerated")
        if not actions["regenerate"]["allowed"]:
            reason = actions["regenerate"]["reason"] or "regeneration is not available"
            _theirs(reason)
            raise SandboxError(*((403, "FORBIDDEN") if reason.startswith("Needs") else (409, "NOT_REGENERABLE")), reason)
        svc.require_client_executable(d.tid)
        return d, versions

    def _asked_for(d: Any, src: dict[str, Any], said: str | None) -> str | None:
        """What people asked of the next version, the newest first, then what the version before already followed. It is
        untrusted text: ``brand_voice`` follows it in wording and emphasis only."""
        asked = [said, *(rv["feedback"] for rv in d.revisions if rv["kind"] == "revision_requested"
                         and str(rv["source_run_id"]) == str(src["execution_id"])), (src["objective"] or {}).get("wishes")]
        lines = dict.fromkeys(line.strip() for text_ in asked for line in (text_ or "").splitlines() if line.strip())
        return "\n".join(lines)[:2000].strip() or None

    def _next_version(d: Any, src: dict[str, Any], *, real: bool, said: str | None = None, purpose: str | None = None):
        """The same piece again, with everything a person chose for it. Real providers are never asked because the version
        before asked them: only ``real`` decides that, and it needs a confirmed amount."""
        from brain_nexus.agents.central_brain.production_b9c import ProductionRunCreate
        from brain_nexus.media import provider_hold

        tenant, o = d.tid, dict(src["objective"] or {})
        if real and (row := svc.brain.store.get(tenant, src["brand_id"], str(src["execution_id"]))) is not None:
            with svc.db.scoped(tenant, src["brand_id"]) as conn:
                o |= provider_hold.other_choices(conn, row)  # T23: the people of voices that are paid for, and the other engine a person chose while a provider was away
        o["wishes"] = _asked_for(d, src, said)
        planned = ((src["state"] or {}).get("entry") or {}).get("entry_id") or (o.get("pipeline") == "article" and (src["state"] or {}).get("run"))
        if purpose or not o.get("other_purpose") and planned:
            o["other_purpose"] = purpose or "A new version of a piece that was already planned."  # asked, or the first, back then
        topic = (src["state"] or {}).get("selected_topic") or o.get("topic")
        keep = ("automation_id", "language", "narration_language", "narration_voice_id", "studio", "design", "wishes", "text_only", "from_signal", "other_purpose")
        if o.get("from_signal"):  # the news of an update ran out: refused before anything changes
            from brain_nexus.agents.central_brain import signal_piece

            try:
                signal_piece.for_run(svc.db, tenant, src["brand_id"], signal_piece.SignalRef.model_validate(o["from_signal"]))
            except signal_piece.SignalRefused as e:
                raise SandboxError(409, e.code, e.message) from None
        mode = {"ai_mode": "real", "ai_scope": "script"} if real else {
            "ai_mode": "deterministic" if o.get("ai_mode") == "deterministic" else "mock",
            **({"max_microcredits": o["max_microcredits"]} if o.get("max_microcredits") and o.get("ai_mode") != "real" else {})}
        return ProductionRunCreate.model_validate({
            "brand_id": src["brand_id"], "property_id": src["property_id"], "pipeline": o["pipeline"],
            **({"topic": topic} if topic else {}), **{k: o[k] for k in keep if o.get(k) is not None}, **mode})

    @r.post("/content/items/{content_id}/regenerate/offer", response_model=PaidOffer)
    def regenerate_offer(content_id: str, body: ContentPaidOfferIn, tenant_id: str | None = None,
                         authorization: str | None = Header(default=None)):
        """What the next version costs at most when real providers make it, and what is missing for that. Orders nothing."""
        p = actor(authorization)
        d, versions = _may_regenerate(p, content_id, tenant_id, body.expected_version)
        return paid_call(money.offer, p, _next_version(d, versions[-1].prun, real=True))

    @r.post("/content/items/{content_id}/regenerate", response_model=ContentActionOut)
    def regenerate(content_id: str, body: ContentRegenerateIn, request: Request, tenant_id: str | None = None,
                   authorization: str | None = Header(default=None)):
        from brain_nexus.agents.central_brain.production_b9c import ProductionCoordinator, ProductionError
        from brain_nexus.agents.central_brain.production_b9c_dispatch import AsgiClient, forwarded_headers

        p = actor(authorization)

        def run() -> dict[str, Any]:
            d, versions = _may_regenerate(p, content_id, tenant_id, body.expected_version)
            src = versions[-1].prun
            create = _next_version(d, src, real=body.paid is not None, said=body.feedback, purpose=body.other_purpose)
            key = f"content-regen:{content_id}:v{len(versions)}"
            # refuse before anything changes: the planned time of the version before stays when the new one cannot start
            paid_by = paid_call(money.check, p, create, key, **body.paid.model_dump()) if body.paid else None
            # One active calendar entry per topic and channel: the superseded version's entry is released through
            # the existing calendar cancel route (caller's credentials, writer roles, audited) before the new run
            # plans the same topic again. Already released (409) or gone (404) is fine; anything else refuses.
            entry_id = ((src.get("state") or {}).get("entry") or {}).get("entry_id")
            if entry_id:
                rel = AsgiClient(request.app).request(
                    "POST", f"/sandbox/v1/calendar/entries/{entry_id}/cancel",
                    headers={**forwarded_headers(request.headers), "X-Correlation-ID": corr(request),
                             "Idempotency-Key": f"content-regen-release:{content_id}:v{len(versions)}"},
                    json={"reason": f"superseded by a regeneration of {content_id} (version {len(versions) + 1})"})
                if rel.status_code not in (200, 404, 409):
                    try:
                        err = rel.json() or {}
                    except ValueError:
                        err = {}
                    raise SandboxError(rel.status_code, str(err.get("error_code") or "CALENDAR_RELEASE_FAILED"),
                                       str(err.get("message") or "the previous version's calendar entry could not"
                                                                 " be released"))
            co = ProductionCoordinator(svc, request.app, forwarded_headers(request.headers))
            try:
                if paid_by is not None:
                    _, view = paid_by.start(co, corr(request))
                else:
                    _, view = co.start(p, create, key, corr(request), durable=True)
            except ProductionError as e:
                raise SandboxError(e.status, e.code, e.message) from None
            call(center.record_revision, p, d, content_id, versions, kind="regeneration", feedback=body.feedback,
                 new_run_id=view["run_id"])
            return _result(p, content_id, tenant_id, "regenerate", "REGENERATED", None, len(versions) + 1,
                           view["run_id"])

        return idempotent(p, request, f"content_regenerate:{content_id}", body, run)

    def _put(event: Literal["archive", "restore"], content_id: str, body: ContentArchiveIn, request: Request,
             tenant_id: str | None, authorization: str | None) -> JSONResponse:
        p = actor(authorization)

        def run() -> dict[str, Any]:
            d, versions, _, actions = _current(p, content_id, tenant_id, body.expected_version)
            state = actions[event]
            if not state["allowed"]:
                _theirs(state["reason"])
                role = state["reason"].startswith(("Needs", "A person"))
                raise SandboxError(403 if role else 409, "FORBIDDEN" if role else "ARCHIVE_NOT_POSSIBLE", state["reason"])
            call(center.record_archive, p, d, content_id, versions, event=event, reason=body.reason)
            return _result(p, content_id, tenant_id, event, "ARCHIVED" if event == "archive" else "RESTORED", None, None, None)

        return idempotent(p, request, f"content_{event}:{content_id}", body, run)

    @r.post("/content/items/{content_id}/archive", response_model=ContentActionOut)
    def archive(content_id: str, body: ContentArchiveIn, request: Request, tenant_id: str | None = None,
                authorization: str | None = Header(default=None)):
        """Take a finished or stopped piece out of the lists. Nothing is deleted; its approval, files and history stay."""
        return _put("archive", content_id, body, request, tenant_id, authorization)

    @r.post("/content/items/{content_id}/restore", response_model=ContentActionOut)
    def restore(content_id: str, body: ContentArchiveIn, request: Request, tenant_id: str | None = None,
                authorization: str | None = Header(default=None)):
        return _put("restore", content_id, body, request, tenant_id, authorization)

    return r


__all__ = ["build_content_router", "portal_view"]
