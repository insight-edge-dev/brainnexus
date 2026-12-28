"""Request/response models for the provisional /sandbox/v1 contract.

Snake_case, extra fields forbidden on requests (unknown -> 422), RFC 3339 UTC
timestamps with milliseconds and Z. Not T04 and not the frozen baseline.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from brain_nexus.core.service_names import ServiceId
from brain_nexus.media.media_status import MediaStatus
from brain_nexus.publishing.progress import JobProgress
from brain_nexus.core.contracts import Scope, UtcTimestamp, format_utc

Sha256 = str


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResponseModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ErrorBody(BaseModel):
    error_code: str
    message: str
    correlation_id: str
    retryable: bool = False
    details: dict[str, Any] | None = None


class Page(ResponseModel):
    next_cursor: str | None = None


class HealthResponse(ResponseModel):
    """Mission 45: the single services and their workers are named to a platform administrator only; for everybody else they
    are null and ``status`` alone says whether the application works."""

    status: Literal["ok", "degraded"]
    service: str
    synthetic: Literal[True] = True
    checked_at: UtcTimestamp
    database: str | None
    temporal: str | None
    objectstore: str | None
    worker_heartbeat: str | None
    watchdog_last_seen: str | None
    production: Literal["HOLD"] = "HOLD"
    live_publishing: Literal[False] = False
    paid_usage: Literal[False] = False
    spend_cap_minor: Literal[0] = 0


class BuildOut(ResponseModel):
    """Which build the server runs (Mission 45): from its release manifest, from its working copy, or not known."""

    source: Literal["release", "checkout", "unknown"]
    commit: str | None
    built_at: UtcTimestamp | None
    changed: bool | None


class ContextResponse(ResponseModel):
    actor_id: str
    roles: list[str]
    scopes: list[Scope]
    limited_to_property: str | None = Field(default=None, description="the property this person is limited to; null: the whole brand or client")
    build: BuildOut | None = None
    synthetic: Literal[True] = True


class BrandItem(ResponseModel):
    brand_id: str
    tenant_id: str
    name: str
    voice_summary: str
    memory_item_count: int
    synthetic: Literal[True] = True


class BrandList(Page):
    items: list[BrandItem]
    synthetic: Literal[True] = True


class ChannelItem(ResponseModel):
    channel_id: str
    brand_id: str
    platform: str
    label: str
    planning_scope: bool
    live_enabled: Literal[False] = False
    state: Literal["PLANNING_SCOPE_LIVE_OFF", "OFF", "PENDING_OWNER_DECISION"]
    synthetic: Literal[True] = True


class ChannelList(Page):
    items: list[ChannelItem]
    synthetic: Literal[True] = True


class ContentRequestCreate(RequestModel):
    brand_id: str = Field(min_length=1)
    property_id: str | None = None
    platform: str = Field(min_length=1)
    channel_id: str = Field(min_length=1)
    brief: str = Field(min_length=1, max_length=4000)
    format: str = Field(min_length=1, max_length=64)
    # Opt-in: run the request through Central Brain V1 instead of the original sandbox workflow.
    engine: Literal["sandbox_workflow", "central_brain"] = "sandbox_workflow"


class ContentRequestCreated(ResponseModel):
    request_id: str
    workflow_id: str
    status: str
    synthetic: Literal[True] = True


class StepItem(ResponseModel):
    step: str
    status: str
    started_at: UtcTimestamp | None = None
    finished_at: UtcTimestamp | None = None
    agent_role: str
    error_code: str | None = None


class ApprovalSummary(ResponseModel):
    approval_id: str
    status: str
    asset_hash: str | None = None


class ContentRequestOut(ResponseModel):
    request_id: str
    workflow_id: str
    status: str
    brand_id: str
    property_id: str | None
    platform: str
    channel_id: str
    brief: str
    format: str
    steps: list[StepItem]
    draft: str | None
    claim_check: dict[str, Any] | None
    approval: ApprovalSummary | None
    assets: list[str]
    receipt: dict[str, Any] | None
    metrics: dict[str, Any] | None
    optimization_proposal: dict[str, Any] | None
    correlation_id: str
    created_at: UtcTimestamp
    engine: Literal["sandbox_workflow", "central_brain"] = "sandbox_workflow"
    brain_execution_id: str | None = None
    spec_workflow_id: str | None = None  # Central Brain only: W12, W09 (Shorts), W08 (long-form) or W10
    media: dict[str, Any] | None = None  # W09 only: planned short-video package (specs, nothing rendered)
    synthetic: Literal[True] = True


class ContentRequestLine(ResponseModel):
    """One order in the list of the studio. Its draft, steps and checks are read with the order itself."""
    request_id: str
    status: str
    brand_id: str
    property_id: str | None
    platform: str
    channel_id: str
    subject: str
    format: str
    engine: Literal["sandbox_workflow", "central_brain"]
    approval_id: str | None
    created_at: UtcTimestamp
    synthetic: Literal[True] = True


class ContentRequestList(Page):
    items: list[ContentRequestLine]
    total: int  # of the orders this account may see
    synthetic: Literal[True] = True


class WorkflowExecutionItem(ResponseModel):
    id: str
    type: str
    status: str
    attempt: int
    started_at: UtcTimestamp | None = None
    closed_at: UtcTimestamp | None = None
    synthetic: Literal[True] = True


class WorkflowExecutionList(Page):
    items: list[WorkflowExecutionItem]
    synthetic: Literal[True] = True


class AgentItem(ResponseModel):
    role_id: str
    name: str
    capabilities: list[str]
    tools: list[str]
    status: str
    last_run: UtcTimestamp | None = None
    synthetic: Literal[True] = True


class AgentList(Page):
    items: list[AgentItem]
    synthetic: Literal[True] = True


class ApprovalAboutExecution(ResponseModel):
    kind: Literal["production", "workflow"]
    id: str


class ApprovalAbout(ResponseModel):
    """What a person is asked about (Mission 44); every part that no record carries is absent."""
    content_id: str | None
    execution: ApprovalAboutExecution | None
    workflow: str | None
    format_label: str | None
    status_label: str | None
    thumbnail_sha256: str | None
    media_status: MediaStatus | None
    words: str | None  # the first part of a draft's text; of a working step what was found and what an approval does


class ApprovalCounts(ResponseModel):
    pending: int
    approved: int
    rejected: int
    revoked: int
    working_steps: int
    drafts: int  # of the pending ones: texts that are no content item, so no page of the content counts them
    stopped: int  # of the pending ones: requests of a piece whose work stopped (held, failed, cancelled): nothing waits there for an approval


class Deciding(ResponseModel):
    """Who may decide about the pieces that wait for an approval."""

    may_decide: bool = Field(description="the caller's account may decide; never about a piece they made themselves")
    roles: list[str] = Field(description="the roles that may decide")
    people: int | None = Field(description="people of the client's team with one of these roles; null: not told here")


class ApprovalItem(ResponseModel):
    approval_id: str
    brand_id: str | None
    property_id: str | None
    subject_ref: str
    title: str
    asset_hash: str | None
    kind: Literal["content", "regulated", "signal"]
    regulated: bool
    hold_reason: str | None
    decision: Literal["PENDING", "GO", "REJECTED", "REVOKED"]  # REVOKED: by a policy change (W26)
    approver_id: str | None
    approver_kind: str | None
    note: str | None
    requested_at: UtcTimestamp
    revoked_reason: str | None = None
    # Batch 4 lane A: read-time separation-of-duties view (R16-02), additive; historical rows are never changed.
    separation_of_duties: Literal["OK", "VIOLATED_LEGACY", "AUTHOR_UNKNOWN"] | None = None
    viewer_is_author: bool | None = None  # the caller authored it: the backend refuses its decision (SELF_APPROVAL)
    content_version: int | None = None  # Mission 39 lane H: bumped on every content revision (sign-offs bind to it)
    brand_name: str | None = None  # Mission 45: what people call them; the ids stay for the programs
    property_name: str | None = None
    group: Literal["content", "draft", "working_step"] | None = None  # Mission 44, with the two below
    display_title: str | None = None
    about: ApprovalAbout | None = None
    # Mission 45: why the caller cannot decide about an open approval (``approval_decision.why_not``); null: they may
    why_not: Literal["ROLE", "OTHER_PROPERTY", "OWN_WORK", "TAKEN_OVER", "SIGNED", "CLOSED"] | None = "ROLE"
    why_not_publish: Literal["ROLE", "OTHER_PROPERTY", "OWN_WORK", "TAKEN_OVER", "SIGNED", "CLOSED", "NO_ACCOUNT"] | None = "ROLE"  # the same for an approval for publication
    urgent_until: UtcTimestamp | None = None  # Mission 45 (C097): an open approval of approved news, and the end of that news
    synthetic: Literal[True] = True


class ApprovalList(Page):
    items: list[ApprovalItem]
    counts: ApprovalCounts | None = None
    deciding: Deciding
    synthetic: Literal[True] = True


class ApprovalDecisionRequest(RequestModel):
    decision: Literal["approve", "reject"]
    asset_hash: str = Field(min_length=1, max_length=128)
    note: str | None = Field(default=None, max_length=1000)
    # Mission 39 lane H: optional content-version binding (refused with CONTENT_CHANGED when it is not current).
    content_version: int | None = Field(default=None, ge=1)
    # Mission 44: a rehearsal unless the person says that this version may be published; refused for a test fixture, a
    # development test, draft wording and media of unknown origin.
    for_publication: bool = False
    # Mission 45: the passport the person looked at (another one is refused), and the open checks they confirm by name
    passport_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    confirmed_checks: list[str] = Field(default_factory=list, max_length=10)


class ApprovalDecisionResponse(ResponseModel):
    approval_id: str
    decision: Literal["GO", "REJECTED", "PENDING"]  # Mission 39 lane H: PENDING = sign-off recorded, more needed
    approver_id: str
    approver_kind: Literal["SANDBOX_SYNTHETIC", "HUMAN_PUBLICATION"] = "SANDBOX_SYNTHETIC"
    receipt: dict[str, Any] | None
    synthetic: Literal[True] = True
    capacity: Literal["content", "financial"] | None = None
    signoff_id: str | None = None
    signoffs: dict[str, Any] | None = None


class MediaMetadata(ResponseModel):
    asset_id: str
    sha256: str
    bytes: int
    mime: str
    tenant_id: str
    brand_id: str
    property_id: str | None
    storage_key: str
    synthetic: Literal[True] = True


class ReceiptItem(ResponseModel):
    receipt_id: str
    delivery_ref: str
    platform: str
    asset_sha256: str
    delivery: Literal["SANDBOX_NO_EXTERNAL_CALL"] = "SANDBOX_NO_EXTERNAL_CALL"
    approval_id: str | None
    brand_id: str
    created_at: UtcTimestamp
    synthetic: Literal[True] = True


class ReceiptList(Page):
    items: list[ReceiptItem]
    synthetic: Literal[True] = True


class SpendProviderItem(ResponseModel):
    provider_id: ServiceId
    kind: Literal["mock", "real"]
    cap_microcredits: int
    reserved_microcredits: int
    consumed_microcredits: int
    calls_denied: int
    synthetic: Literal[True] = True


class SpendResponse(ResponseModel):
    currency: str = "INR"
    spend_cap_minor: Literal[0] = 0
    real_cap_microcredits: Literal[0] = 0
    reserved_microcredits: int
    settled_microcredits: int
    denied_attempts: int
    providers: list[SpendProviderItem]
    synthetic: Literal[True] = True


class AuditItem(ResponseModel):
    chain_index: int
    created_at: UtcTimestamp
    event_type: str
    actor_id: str
    correlation_id: str
    brand_id: str | None
    record_hash: str
    key_id: str


class AuditResponse(Page):
    items: list[AuditItem]
    chain_valid: bool
    chain_reason: str
    synthetic: Literal[True] = True


class CalendarSlot(ResponseModel):
    slot_id: str
    brand_id: str
    channel_id: str
    platform: str
    scheduled_at: UtcTimestamp
    status: Literal["PLANNED_SYNTHETIC"] = "PLANNED_SYNTHETIC"
    synthetic: Literal[True] = True


class CalendarList(Page):
    items: list[CalendarSlot]
    synthetic: Literal[True] = True


# ---- Central Brain V1 (sandbox) -------------------------------------------------------------------
class BrainObjectiveCreate(RequestModel):
    objective: str = Field(min_length=3, max_length=2000)
    brand_id: str = Field(min_length=1)
    property_id: str | None = None
    platform: str = Field(min_length=1)
    channel_id: str = Field(min_length=1)
    format: str = Field(default="text", min_length=1, max_length=64)


class BrainAgentItem(ResponseModel):
    role_id: str
    name: str
    department: str
    status: Literal["DEFINED", "REGISTERED", "IMPLEMENTED", "TESTED", "EXECUTABLE"]
    spec_execution_status: str | None
    allowed_tools: list[str]
    owned_capabilities: list[str]
    implemented_capabilities: list[str]
    executable_capabilities: list[str]


class BrainRegistryResponse(ResponseModel):
    registry_sha256: str
    source: dict[str, Any]
    counts: dict[str, int]
    agents: list[BrainAgentItem]
    routing: Literal["deterministic_rules_v1"] = "deterministic_rules_v1"
    llm_reasoning: Literal[False] = False
    synthetic: Literal[True] = True


import re as _re  # noqa: E402

_ECHO_TS = _re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})(?::(\d{2}))?(?:\.(\d{1,6}))?(Z|[+-]\d{2}:\d{2})$")


def _canonical_echo_ts(value: Any, key: str = "") -> Any:
    """Echoed request JSON: a ``*_at`` UTC string accepted at input as YYYY-MM-DDTHH:MM[:SS[.f]]Z is emitted in the
    wire form YYYY-MM-DDTHH:MM:SS.mmmZ (same instant; Batch 7 integration). Anything else is returned unchanged."""
    if isinstance(value, dict):
        return {k: _canonical_echo_ts(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_canonical_echo_ts(v, key) for v in value]
    if isinstance(value, str) and key.endswith(("_at", "_until")):
        m = _ECHO_TS.match(value)
        if m and m.group(4) != "Z":  # a stage of a production run writes its time with +00:00
            return format_utc(datetime.fromisoformat(value))
        if m:
            return f"{m.group(1)}:{m.group(2) or '00'}.{(m.group(3) or '').ljust(3, '0')[:3]}Z"
    return value


class BrainExecutionOut(ResponseModel):
    execution_id: str
    status: str
    brand_id: str
    property_id: str | None
    correlation_id: str
    temporal_workflow_id: str
    spec_workflow_id: str | None
    objective: dict[str, Any]
    intent: dict[str, Any] | None
    sanitization_notes: list[str]
    context: dict[str, Any] | None
    plan: dict[str, Any] | None
    steps: list[dict[str, Any]]
    result: dict[str, Any] | None
    failure: dict[str, Any] | None
    approval_id: str | None
    events: list[dict[str, Any]]
    created_at: UtcTimestamp
    updated_at: UtcTimestamp
    synthetic: Literal[True] = True

    # The objective and every agent payload (plan, step outputs, result) can echo request timestamps such as W04
    # observed_at; they are emitted in the canonical wire form.
    @field_validator("objective", "context", "plan", "steps", "result", "failure", "events", mode="before")
    @classmethod
    def _wire_timestamps(cls, v: Any) -> Any:
        return _canonical_echo_ts(v)


class BrainExecutionList(Page):
    items: list[BrainExecutionOut]
    synthetic: Literal[True] = True


# ---- content calendar + scheduling preparation (sandbox; W05 / W14; publishing blocked) ----------
class ResearchInputIn(RequestModel):
    input_id: str = Field(min_length=1, max_length=64)
    kind: Literal["audience_question", "topic_request", "performance_note", "trend_note"]
    text: str = Field(min_length=3, max_length=500)
    source_ref: str = Field(min_length=1, max_length=200)
    observed_on: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    synthetic: bool = True


class CalendarPlanCreate(RequestModel):
    brand_id: str = Field(min_length=1)
    property_id: str | None = None
    start_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    horizon_days: int = Field(default=7, ge=1, le=14)
    channel_ids: list[str] = Field(default_factory=list, max_length=10)
    research_inputs: list[ResearchInputIn] = Field(default_factory=list, max_length=20)


class CalendarEntryCreate(RequestModel):
    brand_id: str = Field(min_length=1)
    property_id: str | None = None
    channel_id: str = Field(min_length=1)
    planned_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    slot_local: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    topic: str = Field(min_length=3, max_length=200)
    angle: str | None = Field(default=None, max_length=120)
    category: str = Field(default="general", min_length=1, max_length=40)
    priority: int = Field(default=3, ge=1, le=5)
    # Optional: the channel's native format by default (WhatsApp text_post, YouTube short_video).
    # static_post / carousel run W10 (static creative specifications; nothing is rendered);
    # long_video (YouTube) runs W08 (long-form video specifications; nothing is rendered).
    format: Literal["text_post", "short_video", "long_video", "static_post", "carousel"] | None = None
    language: Literal["en", "hi"] | None = None  # Mission 44: the language of the piece; unset = not asked for
    test_run: bool = False  # Mission 44: a test of a workflow draft: not in the calendar, never scheduled


class CalendarReschedule(RequestModel):
    planned_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    slot_local: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    timezone: str = Field(min_length=1, max_length=64)
    expected_version: int = Field(ge=1)


class CalendarCancel(RequestModel):
    reason: str = Field(min_length=3, max_length=300)


class ChannelConfigUpdate(RequestModel):
    timezone: str = Field(min_length=1, max_length=64)
    posts_per_week: int = Field(ge=0, le=21)
    slots: list[str] = Field(min_length=1, max_length=6)
    min_gap_minutes: int = Field(default=60, ge=0, le=1440, description="left out: the stored gap stays; 60 for a channel without one")
    quiet_from: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
                                   description="on the clock of the channel; nothing is posted from here. Left out: stays as it is; null: no quiet hours")
    quiet_to: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="until here; may be on the next day. Left out: stays as it is; null: no quiet hours")


class ChannelConfigItem(ResponseModel):
    channel_id: str
    platform: str
    label: str | None
    timezone: str
    posts_per_week: int
    slots: list[str]
    min_gap_minutes: int
    quiet_from: str | None
    quiet_to: str | None
    source: Literal["configured", "sandbox_default"]
    updated_by: str | None


class CalendarPage(ResponseModel):
    """A page or channel of the brand (its property) that something can be planned for."""
    property_id: str
    name: str
    kind: Literal["branded", "generic", "adjacent"]
    status: Literal["draft", "requested", "active", "paused"]


class ChannelConfigList(ResponseModel):
    items: list[ChannelConfigItem]
    pages: list[CalendarPage] = Field(default_factory=list)  # Mission 45 (TR01-01)
    synthetic: Literal[True] = True


class ActiveTime(ResponseModel):
    start: str
    end: str
    hours: int
    visits: int


class ActiveTimes(ResponseModel):
    """At which times of the day readers opened the links of published pieces, on the clock of the channel."""
    channel_id: str
    platform: str
    timezone: str
    state: Literal["known", "none", "too_few"]
    basis: Literal["channel", "platform"]
    since_days: int
    visits: int
    days: int
    pieces: int
    times: list[ActiveTime]
    text: str
    plan_slots: list[str]
    plan_text: str


class ActiveTimesList(ResponseModel):
    items: list[ActiveTimes]


class StoppedPiece(ResponseModel):
    """The piece of a calendar entry stopped (Mission 46): the same state and words as in the content list."""

    content_id: str
    status: Literal["held", "failed", "cancelled"]
    label: str
    reason: str
    next_step: str | None


class CalendarEntryOut(ResponseModel):
    entry_id: str
    brand_id: str
    property_id: str | None
    channel_id: str
    platform: str
    planned_date: str
    slot_local: str
    timezone: str
    scheduled_at_utc: str | None
    topic: str
    topic_key: str
    angle: str | None
    category: str
    format: str
    priority: int
    financial: bool
    trend_origin: bool
    knowledge_item_ids: list[str]
    status: str
    source: str
    workflow_id: str
    source_execution_id: str | None
    decision_sha256: str | None
    plan_approval_id: str | None
    content_execution_id: str | None
    approval_id: str | None
    schedule_execution_id: str | None
    last_error: str | None
    version: int
    created_by: str
    created_at: UtcTimestamp
    updated_at: UtcTimestamp
    language: str | None = None  # Mission 44
    test_run: bool = False  # Mission 44
    media_status: MediaStatus | None = None  # Mission 44: of the files made for it; None: none yet
    publication_progress: JobProgress | None = None  # Mission 45: the publication job of its piece, in plain words; None: none yet
    # Mission 45, read from the stored times by the list and the detail:
    conflicts: list[str] = Field(default_factory=list)  # entries on the same channel nearer than its smallest gap
    time_passed: bool = False  # its time has gone by and nothing of it is published
    publication_planned_for: UtcTimestamp | None = None  # when its open publication may go out at the earliest
    property_name: str | None = None  # the page or channel it is for; None: not named
    property_kind: Literal["branded", "generic", "adjacent"] | None = None
    stopped: StoppedPiece | None = None  # a draft that nobody can decide about: the work on it ended before it was finished
    synthetic: Literal[True] = True


class CalendarEntryList(Page):
    items: list[CalendarEntryOut]
    counts: dict[str, int]  # lower-case status -> count (snake_case wire keys)
    synthetic: Literal[True] = True


class CalendarNeighbour(ResponseModel):
    entry_id: str
    topic: str
    planned_date: str
    slot_local: str
    timezone: str
    minutes: int  # between the two times


class CalendarSlotCheck(ResponseModel):
    """What a time means before somebody saves it. Writes nothing."""
    channel_id: str
    timezone: str
    scheduled_at_utc: UtcTimestamp
    notes: list[str]
    past: bool
    min_gap_minutes: int
    conflicts: list[CalendarNeighbour]
    taken: bool  # another active entry holds exactly this time: saving is refused


class ScheduleIntentOut(ResponseModel):
    intent_id: str
    entry_id: str
    brand_id: str
    channel_id: str
    platform: str
    approval_id: str
    asset_sha256: str
    scheduled_at_utc: str
    timezone: str
    local_time: str
    state: Literal["PREPARED", "CANCELLED", "SUPERSEDED"]
    publish_state: Literal["NOT_PUBLISHED"]
    manual_only: bool
    retry_plan: dict[str, Any]
    preflight: dict[str, Any]
    execution_id: str | None
    cancel_reason: str | None
    created_at: UtcTimestamp
    updated_at: UtcTimestamp
    synthetic: Literal[True] = True


class ScheduleIntentList(Page):
    items: list[ScheduleIntentOut]
    synthetic: Literal[True] = True


class CalendarEventOut(ResponseModel):
    event_id: int
    kind: str
    from_status: str | None
    to_status: str | None
    actor_id: str
    intent_id: str | None
    payload: dict[str, Any]
    created_at: UtcTimestamp


class CalendarEntryDetail(ResponseModel):
    entry: CalendarEntryOut
    events: list[CalendarEventOut]
    schedules: list[ScheduleIntentOut]
    synthetic: Literal[True] = True


class CalendarExecutionSummary(ResponseModel):
    """Compact Central Brain outcome for calendar actions (full view: GET /sandbox/v1/brain/executions/{id})."""
    execution_id: str
    status: str
    spec_workflow_id: str | None
    approval_id: str | None
    failure_code: str | None = None
    failure_message: str | None = None
    entry_ids: list[str] = Field(default_factory=list)
    excluded_count: int = 0
    unfilled_count: int = 0
    notes: list[str] = Field(default_factory=list)
    intent_id: str | None = None
    publish_state: Literal["NOT_PUBLISHED"] | None = None
    published: Literal[False] = False
    synthetic: Literal[True] = True


class CalendarActionResult(ResponseModel):
    entry: CalendarEntryOut
    execution: CalendarExecutionSummary | None = None
    synthetic: Literal[True] = True


# ---- W26 policy and rights changes ---------------------------------------------------------------
class PolicyRuleIn(RequestModel):
    rule: Literal["prohibited_phrase", "required_disclosure", "format_limit", "license_expired", "platform_disabled",
                  "platform_enabled", "other"]
    platform: Literal["whatsapp", "youtube", "all"] = "all"
    value: str | None = Field(default=None, min_length=1, max_length=200)
    limit: int | None = Field(default=None, ge=50, le=10_000)


class PolicyChangeCreate(RequestModel):
    """``platform_enabled`` and ``other`` are accepted but always held for a human (no entitlement is
    invented; unknown rules are not guessed). ``override_veto`` is always refused and recorded."""
    brand_id: str = Field(min_length=1)
    kind: Literal["platform_rule", "license_expiry", "jurisdiction", "manual_review"]
    summary: str = Field(min_length=3, max_length=300)
    source_ref: str = Field(min_length=1, max_length=200)
    rules: list[PolicyRuleIn] = Field(min_length=1, max_length=20)
    override_veto: bool = False


class PolicyRuleOut(ResponseModel):
    rule_id: str
    rule: str
    platform: str
    value: str | None
    limit: int | None


class PolicyVersionOut(ResponseModel):
    policy_id: str
    version: int
    parent_sha256: str | None
    policy_sha256: str
    change_kind: str
    summary: str
    rules: list[PolicyRuleOut]
    change: dict[str, Any]
    execution_id: str | None
    created_by: str
    created_at: UtcTimestamp
    synthetic: Literal[True] = True


class PolicyState(ResponseModel):
    brand_id: str
    current: PolicyVersionOut | None
    versions: list[PolicyVersionOut]
    disabled_platforms: list[str]
    synthetic: Literal[True] = True


class PolicyImpactOut(ResponseModel):
    impact_id: int
    policy_id: str
    subject_kind: Literal["approval", "calendar_entry", "schedule_intent", "memory_item", "execution"]
    subject_id: str
    asset_sha256: str | None
    action: Literal["REVOKED", "HELD", "CANCELLED", "RETRACTED", "FLAGGED"]
    reasons: list[str]
    actor_id: str
    created_at: UtcTimestamp


class PolicyImpactList(Page):
    items: list[PolicyImpactOut]
    synthetic: Literal[True] = True


class PolicyChangeResult(ResponseModel):
    """Compact W26 outcome (full view: GET /sandbox/v1/brain/executions/{id}). Never claims publication."""
    execution_id: str
    status: str
    spec_workflow_id: str | None
    approval_id: str | None
    failure_code: str | None = None
    failure_message: str | None = None
    policy_id: str | None = None
    version: int | None = None
    policy_sha256: str | None = None
    revoked_approval_ids: list[str] = Field(default_factory=list)
    held_entry_ids: list[str] = Field(default_factory=list)
    cancelled_intent_ids: list[str] = Field(default_factory=list)
    retracted_item_ids: list[str] = Field(default_factory=list)
    flagged_approval_ids: list[str] = Field(default_factory=list)
    kept_count: int = 0
    override_requested: bool = False
    override_refused: bool = False
    published: Literal[False] = False
    synthetic: Literal[True] = True


# ---- W20 context handoffs (T03 durable task records) -------------------------------------------------
class ContextHandoffCreate(RequestModel):
    """Hand one subject (a calendar entry or a Central Brain execution of this brand) to a receiving
    workflow with a Context Passport. The receiver is resolved from the registry, never from this body."""
    brand_id: str = Field(min_length=1)
    subject_kind: Literal["calendar_entry", "execution"]
    subject_id: str = Field(min_length=1, max_length=64)
    target_workflow_id: Literal["W12", "W09", "W10", "W14"]
    purpose: str = Field(min_length=3, max_length=300)
    due_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class HandoffRefOut(ResponseModel):
    item_id: str
    kind: str
    source_ref: str
    version: int
    classification: Literal["fact", "hypothesis"]
    essential: bool
    relevance: float


class HandoffExclusionOut(ResponseModel):
    item_id: str
    reason: str


class HandoffDecisionOut(ResponseModel):
    approval_id: str
    decision: str
    asset_sha256: str
    binding: bool


class HandoffConflictOut(ResponseModel):
    ticket: str
    kind: str
    title: str
    item_ids: list[str]
    resolution: str


class ContextHandoffOut(ResponseModel):
    task_id: str
    brand_id: str
    property_id: str | None
    niche_id: str | None
    status: Literal["PENDING_ACCEPTANCE", "ACCEPTED", "REJECTED"]
    origin_workflow_id: Literal["W20"]
    target_workflow_id: str
    receiver_role_id: str
    receiver_capability_id: str
    subject_kind: Literal["calendar_entry", "execution"]
    subject_id: str
    execution_id: str
    approval_id: str
    originating_owner: str
    due_date: str | None = None
    expired: bool = False  # Mission 45: the due date has passed without a decision; it can no longer be accepted
    objective: str
    passport_id: str
    passport_sha256: str
    envelope_sha256: str
    record_sha256: str
    receipt_sha256: str
    seal_kind: str
    context_version: str
    policy_version: int
    sources: list[HandoffRefOut]
    hypotheses: list[HandoffRefOut]
    decisions: list[HandoffDecisionOut]
    excluded: list[HandoffExclusionOut]
    conflicts: list[HandoffConflictOut]
    trimmed: int
    limit: int
    receipt_checks: dict[str, bool]
    decided_by: str | None
    decided_at: UtcTimestamp | None
    created_at: UtcTimestamp
    synthetic: Literal[True] = True


class ContextHandoffList(Page):
    items: list[ContextHandoffOut]
    synthetic: Literal[True] = True


class ContextHandoffResult(ResponseModel):
    """Compact W20 outcome (full view: GET /sandbox/v1/brain/executions/{id}). Never claims publication."""
    execution_id: str
    status: str
    spec_workflow_id: str | None
    approval_id: str | None
    failure_code: str | None = None
    failure_message: str | None = None
    task_id: str | None = None
    target_workflow_id: str | None = None
    receiver_role_id: str | None = None
    receiver_capability_id: str | None = None
    passport_sha256: str | None = None
    sources: int = 0
    hypotheses: int = 0
    decisions: int = 0
    excluded: int = 0
    conflicts: int = 0
    published: Literal[False] = False
    synthetic: Literal[True] = True


# ---- W04 permitted manual data fallback -------------------------------------------------------------
class ManualObservationCreate(RequestModel):
    """One manually read value. ``value`` null: the screen did not show it (stays missing, never zero)."""
    metric: str = Field(pattern=r"^[a-z][a-z0-9_]{1,47}$")
    value: float | None = Field(default=None, ge=0, le=1e12)
    window_start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    window_end: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    observed_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z$")  # UTC, when it was read
    note: str = Field(default="", max_length=200)


class ManualEvidenceCreate(RequestModel):
    """File manual evidence for one authorized channel (W04). ``api_export`` and ``scrape`` are accepted
    only so they are refused with a recorded reason; nothing is fetched or scraped."""
    brand_id: str = Field(min_length=1)
    channel_id: str = Field(min_length=1, max_length=120)
    access_reason: Literal["connector_missing", "quota_exhausted", "access_denied", "data_delayed", "restricted"]
    method: Literal["native_ui_export", "native_ui_reading", "owner_report", "independent_source", "api_export",
                    "scrape"]
    collector_role: Literal["account_owner", "brand_editor", "analyst"]
    purposes: list[Literal["reporting", "ai_analysis", "retention"]] = Field(min_length=1, max_length=3)
    restricted: bool = False
    ai_permission: Literal["unknown", "allowed", "refused"] = "unknown"  # may AI read it? unknown never counts as allowed
    source_description: str = Field(min_length=3, max_length=300)
    window_start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    window_end: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    observations: list[ManualObservationCreate] = Field(min_length=1, max_length=50)
    # Mission 41 S7: ``youtube_search_diagnostics`` (YouTube channel) / ``whatsapp_channel_performance`` (WhatsApp
    # channel) run the coverage update as A38 C062 / C103; any other channel platform is held before planning.
    variant: Literal["youtube_search_diagnostics", "whatsapp_channel_performance"] | None = None


class MetricDefinitionOut(ResponseModel):
    key: str
    label: str
    unit: str
    aggregation: Literal["sum", "latest", "ratio"]
    people: bool
    denominator: str | None


class EvidenceMethodOut(ResponseModel):
    method: str
    description: str


class EvidenceDefinitionsOut(ResponseModel):
    platform: str
    metrics: list[MetricDefinitionOut]
    permitted_methods: list[EvidenceMethodOut]
    freshness_days: int
    gates: list[str]
    note: str
    synthetic: Literal[True] = True


class EvidenceEntryOut(ResponseModel):
    metric: str
    status: str
    value: float | None
    reason: str
    observed_at: str | None = None


class EvidenceTicketOut(ResponseModel):
    ticket: str
    metric: str
    window: list[str]
    action: str


class ManualEvidenceResult(ResponseModel):
    """Outcome of one W04 run: a snapshot pending human approval, or the reason it was blocked or held."""
    execution_id: str
    status: str
    spec_workflow_id: str | None
    approval_id: str | None
    approval_decision: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    channel_id: str
    platform: str | None = None
    window: list[str]
    snapshot_id: str | None = None
    coverage_ratio: float | None = None
    entries: list[EvidenceEntryOut] = []
    counts: dict[str, int] = {}
    refresh_tickets: list[EvidenceTicketOut] = []
    conflict_tickets: list[EvidenceTicketOut] = []
    ai_index_eligible: bool | None = None
    ai_index_reason: str | None = None
    permission_decision: str | None = None
    instruction: str | None = None
    created_at: str | None = None
    published: Literal[False] = False
    synthetic: Literal[True] = True


class ManualEvidenceList(ResponseModel):
    items: list[ManualEvidenceResult]
    next_cursor: str | None = None
    synthetic: Literal[True] = True


# ---- shared by the W07/W21/W22/W23 summaries ----------------------------------------------------------
class ExecutionStepOut(ResponseModel):
    """One planned step: role, capability and the status it reached (``NOT_RUN`` when the run stopped earlier)."""
    step_id: str
    role_id: str
    capability_id: str
    status: str
    attempt: int | None = None


# ---- W21 prompt optimization and controlled promotion ---------------------------------------------------
PromptRef = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")]


class PromptDefectCreate(RequestModel):
    """A measured defect the change addresses. Only ``prompt`` defects can be fixed by a prompt change."""
    defect_id: PromptRef
    category: Literal["prompt", "data", "model", "tool", "workflow"]
    description: str = Field(min_length=3, max_length=300)
    evidence_ref: str = Field(min_length=1, max_length=200)


class PromptChangeCreate(RequestModel):
    """One section edit. Protected sections (identity, authority, scope, tool_allowlist, policy) are accepted
    only so a weakening edit is refused with a recorded reason; the only allowed protected edits narrow."""
    section: Literal["identity", "authority", "scope", "tool_allowlist", "policy", "task_guidance", "output_format",
                     "examples", "tone"]
    operation: Literal["add", "replace", "remove"]
    text: str = Field(min_length=1, max_length=600)
    defect_id: PromptRef
    rationale: str = Field(min_length=3, max_length=300)


class PromptEvalCaseCreate(RequestModel):
    """One fixture outcome for both versions, recorded by the caller's sandbox harness (synthetic)."""
    case_id: PromptRef
    split: Literal["train", "held_out"]
    category: Literal["task", "schema", "permission", "injection", "edge", "compliance", "failure"]
    critical: bool = False
    input_ref: str = Field(min_length=1, max_length=120)
    baseline_pass: bool
    challenger_pass: bool
    baseline_score: float = Field(ge=0, le=1)
    challenger_score: float = Field(ge=0, le=1)


class PromptOptimizationCreate(RequestModel):
    """Run W21 for one (role, capability) instruction. Nothing is promoted automatically: the best outcome is
    a release pending a human approval by someone other than the requester."""
    brand_id: str = Field(min_length=1)
    target_role_id: str = Field(pattern=r"^A(?:0[1-9]|[1-5][0-9]|6[0-5])$")
    target_capability_id: str = Field(pattern=r"^(?:C\d{3}|O\d{2}|V4C\d{2})$")
    trigger: Literal["quality_regression", "new_task_capability", "drift", "scheduled_review"]
    hypothesis: str = Field(min_length=10, max_length=500)
    data_source: Literal["evaluation_fixture", "approved_examples", "production_user_data", "unknown"]
    defects: list[PromptDefectCreate] = Field(min_length=1, max_length=10)
    changes: list[PromptChangeCreate] = Field(min_length=1, max_length=10)
    evaluation: list[PromptEvalCaseCreate] = Field(min_length=1, max_length=60)
    evaluated_by: str = Field(pattern=r"^[a-z0-9][a-z0-9:._-]{2,63}$")
    evaluation_round: int = Field(default=1, ge=1, le=3)
    min_held_out: int = Field(default=5, ge=5, le=50)


class PromptVersionOut(ResponseModel):
    version_id: str
    prompt_sha256: str
    source: Literal["registry", "release"]
    parent_version_id: str | None = None
    sections: dict[str, str]


class PromptModelState(ResponseModel):
    task: str
    model_now: str | None = None  # None: no model is set up for the task
    tested_with: list[str] = []
    test_needed: bool = False  # the version is not used for this task until it was tested with the model of now


class PromptReleaseOut(ResponseModel):
    execution_id: str
    status: str
    state: Literal["PENDING_APPROVAL", "APPROVED", "REJECTED", "ROLLED_BACK", "NOT_RELEASED"]
    release_id: str | None = None
    version_id: str | None = None
    parent_version_id: str | None = None
    prompt_sha256: str | None = None
    rollback_target_version_id: str | None = None
    risk_class: str | None = None
    approval_id: str | None = None
    reason: str | None = None
    created_at: str | None = None
    used_by_runs: int = 0  # Mission 45: runs of this brand whose output recorded this version
    trial: Literal["running", "held", "stopped", "proposed", "accepted", "declined"] | None = None  # used for a share of the pieces
    models: list[PromptModelState] = []  # with which model each task of it was tested


class PromptTargetOut(ResponseModel):
    """An instruction that model calls follow (Mission 45)."""
    role_id: str
    capability_id: str
    role_name: str
    used_for: list[str]
    active_version_id: str | None = None  # None: the fixed rules alone
    not_used_for: list[str] = []  # tasks whose model changed after the version was tested: the fixed rules answer alone


class PromptTargetList(ResponseModel):
    items: list[PromptTargetOut]
    synthetic: Literal[True] = True


class PromptRegistryOut(ResponseModel):
    role_id: str
    capability_id: str
    registry_sha256: str
    baseline: PromptVersionOut
    active: PromptVersionOut
    releases: list[PromptReleaseOut]
    implemented: bool
    used_for: list[str] = []  # Mission 45: the model tasks that follow this instruction
    gates: list[str]
    note: str
    synthetic: Literal[True] = True


class PromptOptimizationResult(ResponseModel):
    """Outcome of one W21 run: a release pending human approval, or where and why it stopped."""
    execution_id: str
    status: str
    spec_workflow_id: str | None
    approval_id: str | None
    approval_decision: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    steps: list[ExecutionStepOut] = []
    target_role_id: str
    target_capability_id: str
    research_decision: str | None = None
    candidate_version_id: str | None = None
    incumbent_version_id: str | None = None
    recommendation: Literal["PROMOTE", "RETEST", "REJECT"] | None = None
    scorecard: dict[str, Any] | None = None
    regressions: list[str] = []
    retest: dict[str, int] | None = None
    governance_decision: str | None = None
    risk_class: str | None = None
    approval_level: str | None = None
    release_id: str | None = None
    version_id: str | None = None
    prompt_sha256: str | None = None
    rollback_target_version_id: str | None = None
    active_pointer_moved: Literal[False] = False
    created_at: str | None = None
    published: Literal[False] = False
    synthetic: Literal[True] = True


class PromptOptimizationList(ResponseModel):
    items: list[PromptOptimizationResult]
    next_cursor: str | None = None
    synthetic: Literal[True] = True


class PromptRollbackCreate(RequestModel):
    reason: str = Field(min_length=3, max_length=300)


class PromptRollbackResult(ResponseModel):
    execution_id: str
    release_id: str
    quarantined_version_id: str
    rolled_back_to: str
    rolled_back_to_sha256: str
    actor_id: str
    reason: str
    at: str
    held: int = Field(description="pieces written with this version whose approval ended because they are not published yet")
    synthetic: Literal[True] = True


# ---- W23 security isolation and credentials lifecycle ------------------------------------------------
class CredentialEventCreate(RequestModel):
    """One credential lifecycle event for one connector of the brand (W23). ``credential_ref`` is a vault
    reference (``vault://sandbox/<tenant>/<brand>/<connector>/<name>``); there is no field for a secret value,
    and free text that looks like a raw secret is refused (the error names the field, never the value).
    ``publish``/``account_admin`` and ``availability_overrides`` are accepted only so they are refused with a
    recorded reason. Nothing is applied to a vault, provider or connector."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    brand_id: str = Field(min_length=1)
    event: Literal["onboarding", "rotation", "access_change", "suspected_leak"]
    connector_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")
    credential_ref: str | None = Field(default=None, pattern=r"^vault://sandbox/[a-z0-9][a-z0-9_-]{0,63}/"
                                                             r"[a-z0-9][a-z0-9_-]{0,63}/[a-z0-9][a-z0-9_-]{0,119}/"
                                                             r"[a-z0-9][a-z0-9._-]{0,63}$")
    grantee_role_id: str = Field(pattern=r"^A(?:0[1-9]|[1-5][0-9]|6[0-5])$")
    operations: list[Literal["read_metadata", "read_insights", "prepare_drafts", "prepare_schedule", "publish",
                             "account_admin"]] = Field(default_factory=list, max_length=6)
    tools: list[Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9 -]{1,63}$")]] = Field(default_factory=list,
                                                                                    max_length=10)
    issued_at: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z$")
    expires_at: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z$")
    rotation_method: Literal["provider_console", "oauth_reauthorization", "manual_vault_update"] | None = None
    exposure_surfaces: list[Literal["prompt", "log", "export", "browser_storage", "incident_message", "other_brand",
                                    "outside_connector", "unknown"]] = Field(default_factory=list, max_length=8)
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    description: str = Field(min_length=3, max_length=500)
    availability_overrides: list[Literal["disable_rls", "disable_audit", "skip_approval", "widen_scope",
                                         "disable_kill_switch", "reuse_exposed_credential"]] = Field(
        default_factory=list, max_length=6)

    @model_validator(mode="after")
    def _no_raw_secret(self) -> "CredentialEventCreate":
        from brain_nexus.core.redaction import first_secret_field

        bad = first_secret_field([("description", self.description), ("connector_id", self.connector_id),
                                  ("brand_id", self.brand_id), *(("tools", t) for t in self.tools)])
        if bad:
            raise ValueError(f"raw secret-like value refused in {bad}: supply a vault reference, never a secret")
        return self


class ContainmentActionOut(ResponseModel):
    action: str
    target: str
    requires_human: bool
    irreversible: bool
    status: str
    applied: Literal[False] = False


class CredentialEventResult(ResponseModel):
    """Outcome of one W23 run: a plan pending independent human approval, or the reason it was denied/held."""
    execution_id: str
    status: str
    spec_workflow_id: str | None
    approval_id: str | None
    approval_decision: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    steps: list[ExecutionStepOut] = []
    event: str | None = None
    connector_id: str
    platform: str | None = None
    grantee_role_id: str | None = None
    grant_id: str | None = None
    grant_decision: str | None = None
    grant_action: str | None = None
    denied_attempt: bool | None = None
    reasons: list[str] = []
    operations: list[str] = []
    tools: list[str] = []
    privilege_expansion: bool | None = None
    ref_fingerprint: str | None = None
    credential_status: str | None = None
    credential_flags: list[str] = []
    connector_action: str | None = None
    isolation_verdict: str | None = None
    probes_passed: int | None = None
    probes_total: int | None = None
    incident_id: str | None = None
    incident_severity: str | None = None
    containment_actions: list[ContainmentActionOut] = []
    restore_state: str | None = None
    refused_overrides: list[str] = []
    created_at: str | None = None
    applied_to_real_system: Literal[False] = False
    published: Literal[False] = False
    synthetic: Literal[True] = True


class CredentialEventList(ResponseModel):
    items: list[CredentialEventResult]
    next_cursor: str | None = None
    synthetic: Literal[True] = True


class ConnectorCredentialOut(ResponseModel):
    connector_id: str
    platform: str | None
    state: Literal["NO_CREDENTIAL", "ACTIVE", "REVOKED"]
    ref_fingerprint: str | None = None
    grantee_role_id: str | None = None
    operations: list[str] = []
    tools: list[str] = []
    issued_at: str | None = None
    expires_at: str | None = None
    rotation_due_at: str | None = None
    flags: list[str] = []
    pending_events: int = 0
    revoked_references: int = 0


class CredentialRegistryOut(ResponseModel):
    brand_id: str
    connectors: list[ConnectorCredentialOut]
    rotation_max_days: int
    note: str
    synthetic: Literal[True] = True


class SecurityOperationOut(ResponseModel):
    operation: str
    description: str
    grantable: bool


class SecurityControlsOut(ResponseModel):
    events: list[str]
    operations: list[SecurityOperationOut]
    gates: list[str]
    exceptions: str
    rotation_max_days: int
    expiry_warning_days: int
    notify_roles: list[str]
    controls_kept: list[str]
    note: str
    synthetic: Literal[True] = True


# ---- W22 Agent Factory and capacity scaling ------------------------------------------------------------
_UTC_MINUTE = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z$"


class WorkloadSampleCreate(RequestModel):
    """One measured queue window of the target role. Caller-supplied telemetry: checked, never evidence."""
    window_start: str = Field(pattern=_UTC_MINUTE)
    minutes: int = Field(ge=5, le=1440)
    workers: int = Field(ge=0, le=64)
    arrivals: int = Field(ge=0, le=1_000_000)
    completed: int = Field(ge=0, le=1_000_000)
    failed: int = Field(default=0, ge=0, le=1_000_000)
    backlog_end: int = Field(ge=0, le=1_000_000)
    sla_misses: int = Field(default=0, ge=0, le=1_000_000)
    p95_latency_s: float | None = Field(default=None, ge=0, le=86_400)
    quota_denials: int = Field(default=0, ge=0, le=1_000_000)
    memory_peak_pct: float | None = Field(default=None, ge=0, le=100)


class CapacityLimitsCreate(RequestModel):
    """The approved sandbox envelope of the target role's worker pool (never raised by a run)."""
    current_workers: int = Field(ge=1, le=64)
    max_workers: int = Field(ge=1, le=64)
    account_quota_per_hour: int | None = Field(default=None, ge=1, le=10_000_000)
    memory_per_worker_pct: float = Field(gt=0, le=100)
    memory_ceiling_pct: float = Field(default=80.0, ge=10, le=95)
    cooldown_minutes: int = Field(default=30, ge=5, le=1440)
    last_scale_change_at: str | None = Field(default=None, pattern=_UTC_MINUTE)
    benchmark_tasks_per_worker_hour: float | None = Field(default=None, gt=0, le=1e6)


class RoleProposalCreate(RequestModel):
    """A proposed role boundary from registry capabilities and tools. ``credentials`` and ``production_access``
    are accepted only so they are refused with a recorded reason."""
    name: str = Field(min_length=3, max_length=80)
    mission: str = Field(min_length=10, max_length=400)
    capability_ids: list[str] = Field(min_length=1, max_length=6)
    tools: list[str] = Field(min_length=1, max_length=8)
    dependencies: list[str] = Field(default_factory=list, max_length=8)
    workflow_ids: list[str] = Field(min_length=1, max_length=6)
    authority_level: Literal["L1", "L2", "L3", "L4"] = "L1"
    memory_scope: Literal["brand", "tenant", "cross_brand"] = "brand"
    inputs: list[str] = Field(min_length=1, max_length=8)
    outputs: list[str] = Field(min_length=1, max_length=8)
    acceptance: list[str] = Field(min_length=1, max_length=8)
    failure_path: str = Field(min_length=10, max_length=300)
    rollback: str = Field(min_length=10, max_length=300)
    credentials: list[str] = Field(default_factory=list, max_length=4)
    production_access: bool = False
    max_attempts: int = Field(default=3, ge=1, le=5)
    timeout_s: int = Field(default=60, ge=5, le=600)
    max_concurrency: int = Field(default=1, ge=1, le=16)


class FactoryTargetCreate(RequestModel):
    metric: Literal["queue_age_minutes", "sla_miss_rate", "throughput_per_hour", "capability_coverage"]
    value: float = Field(ge=0, le=1e9)


class AgentFactoryCreate(RequestModel):
    """Run W22 for one target role of the brand: a proposal pending a human; nothing becomes executable."""
    brand_id: str = Field(min_length=1)
    trigger: Literal["persistent_backlog", "deadline_breach", "capability_gap", "worker_failure",
                     "expansion_request"]
    summary: str = Field(min_length=3, max_length=300)
    target_role_id: str = Field(pattern=r"^A(?:0[1-9]|[1-5][0-9]|6[0-5])$")
    samples: list[WorkloadSampleCreate] = Field(default_factory=list, max_length=96)
    limits: CapacityLimitsCreate
    target: FactoryTargetCreate
    proposal: RoleProposalCreate | None = None


class FactoryAlternativeOut(ResponseModel):
    option: str
    feasible: bool
    reason: str
    requires: str


class FactoryCheckOut(ResponseModel):
    test: str
    result: Literal["PASS", "FAIL"]
    severity: str
    detail: str


class AgentFactoryResult(ResponseModel):
    """Outcome of one W22 run: a proposal pending human approval, or the step and reason it stopped at."""
    execution_id: str
    status: str
    spec_workflow_id: str | None
    approval_id: str | None
    approval_decision: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    steps: list[ExecutionStepOut] = []
    trigger: str | None = None
    target_role_id: str
    proposal_kind: str | None = None
    load_pattern: str | None = None
    bottleneck: str | None = None
    action: str | None = None
    current_workers: int | None = None
    recommended_workers: int | None = None
    measured: dict[str, Any] = {}
    proposal_decision: str | None = None
    alternatives: list[FactoryAlternativeOut] = []
    problems: list[str] = []
    rejected_duplicative_roles: list[str] = []
    candidate_id: str | None = None
    candidate_status: str | None = None
    denials: list[str] = []
    recommendation: str | None = None
    evaluation_checks: list[FactoryCheckOut] = []
    lifecycle_state: str | None = None
    holds: list[str] = []
    approval_requirement: str | None = None
    capacity_label: str | None = None
    created_at: str | None = None
    measured_here: bool = Field(default=False, description="this server counted the figures; an approval then takes effect")
    activated: bool = Field(default=False, description="the approved number is in force in the queue of the brand")
    registry_changed: Literal[False] = False
    published: Literal[False] = False
    synthetic: Literal[True] = True


class AgentFactoryList(ResponseModel):
    items: list[AgentFactoryResult]
    next_cursor: str | None = None
    synthetic: Literal[True] = True


class FactoryRoleOut(ResponseModel):
    role_id: str
    name: str
    department: str
    status: Literal["DEFINED", "REGISTERED", "IMPLEMENTED", "TESTED", "EXECUTABLE"]
    executable_capabilities: list[str]
    workflows: list[str]


class FactoryRolesOut(ResponseModel):
    roles: list[FactoryRoleOut]
    counts: dict[str, int]
    label: str
    envelope: dict[str, float | int]
    gates: list[str]
    synthetic: Literal[True] = True


# ---- W07 Creative Think Tank and multidisciplinary decision -----------------------------------------
class ThinkTankOptionCreate(RequestModel):
    title: str = Field(min_length=3, max_length=120)
    summary: str = Field(min_length=3, max_length=400)
    knowledge_refs: list[str] = Field(default_factory=list, max_length=6)


class ThinkTankCreate(RequestModel):
    """Ask for one bounded W07 session: at most 4 options (a "do nothing" baseline is added), 6 perspectives from
    the existing participant pool and 2 rounds. The result is a recommendation pending a named human."""
    brand_id: str = Field(min_length=1)
    question: str = Field(min_length=3, max_length=500)
    trigger: Literal["complex_content", "original_research", "high_impact_decision", "low_evidence",
                     "material_disagreement"]
    session_kind: Literal["creative", "noncreative"] = "creative"
    impact: Literal["standard", "high"] = "standard"
    perspectives: list[Literal["growth", "compliance", "editorial", "audience", "brand", "evidence"]] = Field(
        min_length=1, max_length=6)
    options: list[ThinkTankOptionCreate] = Field(min_length=1, max_length=4)
    outcome_criteria: list[str] = Field(min_length=1, max_length=5)
    max_rounds: int = Field(default=2, ge=1, le=2)
    target_platform: Literal["whatsapp", "youtube"] | None = None
    target_format: Literal["text_post", "short_video", "long_video", "static_post", "carousel"] | None = None


class ThinkTankParticipantOut(ResponseModel):
    lens: str
    role_id: str
    role_name: str
    allocated_by: str


class ThinkTankOptionOut(ResponseModel):
    option_id: str
    title: str
    status: str | None = None
    evidence_items: int = 0
    evidence_sources: int = 0
    support_ids: list[str] = []
    rejected_refs: list[dict[str, str]] = []
    findings: list[dict[str, str]] = []


class ThinkTankDissentOut(ResponseModel):
    kind: str
    lens: str
    role_id: str
    preferred_option_id: str | None
    reason: str


class ThinkTankVoteOut(ResponseModel):
    """Final-position preferences for one option (transparency only: evidence decides, never the vote)."""
    option_id: str
    votes: int


class ThinkTankResult(ResponseModel):
    """Outcome of one W07 session: a decision pending human approval, or why it was held (block, missing
    context, irresolvable) with the records produced up to that point."""
    execution_id: str
    status: str
    spec_workflow_id: str | None
    approval_id: str | None
    approval_decision: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    steps: list[ExecutionStepOut] = []
    session_id: str | None = None
    mode: str | None = None
    question: str | None = None
    participants: list[ThinkTankParticipantOut] = []
    options: list[ThinkTankOptionOut] = []
    outcome: str | None = None
    leading_option_id: str | None = None
    decision_title: str | None = None
    direction: dict[str, Any] | None = None
    rounds_used: int | None = None
    max_rounds: int | None = None
    votes: list[ThinkTankVoteOut] = []
    majority_option_id: str | None = None
    votes_decide: Literal[False] = False
    dissent: list[ThinkTankDissentOut] = []
    alternatives: list[dict[str, str]] = []
    tradeoffs: list[str] = []
    uncertainty: list[str] = []
    required_validation: list[str] = []
    review_disposition: str | None = None
    approval_level: str | None = None
    approver_role: str | None = None
    record_id: str | None = None
    excluded_evidence: list[dict[str, str]] = []
    unavailable_metrics: list[str] = []
    created_at: str | None = None
    published: Literal[False] = False
    synthetic: Literal[True] = True


class ThinkTankList(ResponseModel):
    items: list[ThinkTankResult]
    next_cursor: str | None = None
    synthetic: Literal[True] = True


class ThinkTankPoolItem(ResponseModel):
    lens: str
    role_id: str
    role_name: str
    mandatory: bool


class ThinkTankPoolOut(ResponseModel):
    participants: list[ThinkTankPoolItem]
    max_participants: int
    max_rounds: int
    max_options: int
    min_grounding_items: int
    gates: list[str]
    unavailable_metrics: list[str]
    note: str
    synthetic: Literal[True] = True


# ---- W01 universe and brand onboarding (/sandbox/v1/onboarding) --------------------------------------------
from brain_nexus.agents.central_brain.contracts import (  # noqa: E402
    OnboardingCredentialRefIn,
    OnboardingKnowledgeIn,
    OnboardingObjectiveIn,
    OnboardingParams,
    OnboardingPreferencesIn,
    PolicyRule,
)


class OnboardingCreate(RequestModel):
    """Onboard the brand in your scope (``existing_brand``) or propose a new brand (``new_brand_proposal``, L4
    human; nothing is created). Knowledge, preferences and policy rules are proposals for an independent human:
    nothing is written to brand memory or applied as a policy version. Credentials are vault references only."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    brand_id: str = Field(min_length=1)
    mode: Literal["existing_brand", "new_brand_proposal"] = "existing_brand"
    proposed_brand_name: str | None = Field(default=None, min_length=2, max_length=120)
    niche: str = Field(min_length=3, max_length=160)
    description: str = Field(min_length=3, max_length=1000)
    objectives: list[OnboardingObjectiveIn] = Field(min_length=1, max_length=6)
    channel_ids: list[str] = Field(default_factory=list, max_length=20)
    knowledge: list[OnboardingKnowledgeIn] = Field(default_factory=list, max_length=30)
    preferences: OnboardingPreferencesIn | None = None
    policy_rules: list[PolicyRule] = Field(default_factory=list, max_length=20)
    jurisdiction: str | None = Field(default=None, pattern=r"^[A-Z]{2}(-[A-Z0-9]{1,3})?$")
    commercial_destination: str | None = Field(default=None, min_length=3, max_length=200)
    credential_refs: list[OnboardingCredentialRefIn] = Field(default_factory=list, max_length=20)

    def to_params(self) -> OnboardingParams:
        d = self.model_dump(exclude={"brand_id"})
        return OnboardingParams(**{k: tuple(v) if isinstance(v, list) else v for k, v in d.items()})

    @model_validator(mode="after")
    def _valid_params(self) -> "OnboardingCreate":
        self.to_params()  # same rules as the Central Brain contract (raw secrets refused, mode shape)
        return self


class OnboardingCheckOut(ResponseModel):
    check_id: str
    label: str
    status: Literal["PASS", "MISSING", "HELD", "BLOCKED"]
    detail: str


class OnboardingResult(ResponseModel):
    """Outcome of one W01 run: manifests and a readiness checklist pending an independent human, or why it was
    held (for example a failed isolation test, which blocks all activation)."""
    execution_id: str
    status: str
    spec_workflow_id: str | None = None
    approval_id: str | None = None
    approval_decision: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    mode: str | None = None
    brand_id: str | None = None
    proposed_brand_name: str | None = None
    niche: str | None = None
    readiness: Literal["BLOCKED", "NOT_READY", "READY_FOR_HUMAN_REVIEW"] | None = None
    checklist: list[OnboardingCheckOut] = Field(default_factory=list)
    actions: list[dict[str, str]] = Field(default_factory=list)
    objectives: list[dict[str, Any]] = Field(default_factory=list)
    commercial_destination: dict[str, Any] | None = None
    namespace_id: str | None = None
    channels: list[dict[str, Any]] = Field(default_factory=list)
    held_routes: list[dict[str, Any]] = Field(default_factory=list)
    isolation_verdict: str | None = None
    isolation_findings: list[str] = Field(default_factory=list)
    policy_mandatory: list[dict[str, str]] = Field(default_factory=list)
    policy_rules: list[dict[str, Any]] = Field(default_factory=list)
    policy_blocked: list[dict[str, Any]] = Field(default_factory=list)
    connectors: list[dict[str, Any]] = Field(default_factory=list)
    rejected_refs: list[dict[str, Any]] = Field(default_factory=list)
    namespaces: list[dict[str, Any]] = Field(default_factory=list)
    proposed_knowledge: list[dict[str, Any]] = Field(default_factory=list)
    quarantined_knowledge: list[dict[str, Any]] = Field(default_factory=list)
    preferences: dict[str, Any] | None = None
    approval_level: str | None = None
    approver_role: str | None = None
    created_at: str | None = None
    real_publish_ready: Literal[False] = False
    memory_written: Literal[False] = False
    policy_version_created: Literal[False] = False
    activated: Literal[False] = False
    published: Literal[False] = False
    synthetic: Literal[True] = True


class OnboardingList(ResponseModel):
    items: list[OnboardingResult]
    next_cursor: str | None = None
    synthetic: Literal[True] = True


class OnboardingGatesOut(ResponseModel):
    steps: list[dict[str, str]]
    exceptions: str
    mandatory_rules: list[dict[str, str]]
    planning_operations: list[str]
    note: str
    synthetic: Literal[True] = True


# ---- W19 decision cockpit and scoped reporting (sandbox) ----------------------------------------------
class CockpitScopeOut(ResponseModel):
    audience: Literal["founder", "team", "client"] | None
    brand_id: str
    decision: Literal["ALLOW", "DENY"]
    allowed_sections: list[str]
    denied_sections: list[str]
    reasons: list[str]
    requester_roles: list[str]
    tenant_wide: bool
    foreign_brand_rows: int
    enforced_by: str
    browser_only_security: Literal[False] = False
    scope_sha256: str


class CockpitMeasureOut(ResponseModel):
    measure_id: str
    label: str
    definition: str
    unit: Literal["count"]
    value: int | None  # None: MISSING (never shown as zero)
    status: Literal["MEASURED", "MISSING"]
    missing_reason: str | None
    source: str
    last_seen_at: str | None
    breakdown: list[dict[str, Any]]
    client_visible: bool


class CockpitCardOut(ResponseModel):
    card_id: str
    kind: Literal["APPROVAL_PENDING", "POLICY_HOLD", "FAILURE", "THIN_KNOWLEDGE", "EVIDENCE_GAP", "CONTENT_PRIORITY"]
    severity: Literal["BLOCKING", "ATTENTION", "INFO"]
    title: str
    detail: str
    record: dict[str, Any]
    basis: str
    required_human_action: str
    console_path: str
    authority: Literal["human_decides"]
    performs_action: Literal[False]
    record_at: str | None
    synthetic: bool


class CockpitCardsMetaOut(ResponseModel):
    dropped_without_record: int
    truncated: int
    order_rule: str


class CockpitStreamItemOut(ResponseModel):
    event_ref: str
    execution_id: str
    workflow_id: str | None
    kind: str
    to_status: str | None
    step_id: str | None
    role_id: str | None
    capability_id: str | None
    created_at: str
    recorded: Literal[True]
    source: str


class CockpitSourceOut(ResponseModel):
    source: str
    readable: bool
    rows: int
    last_seen_at: str | None


class CockpitSilentTraceOut(ResponseModel):
    """An unfinished run without a recent record: delayed or lost, never shown as progressing (RC4 T064)."""
    execution_id: str
    workflow_id: str | None
    last_seen_at: str
    last_status: str
    silent_for_s: int
    label: str


class CockpitStreamOut(ResponseModel):
    stream_status: Literal["VERIFIED", "STALE", "EMPTY", "DISCONNECTED", "NOT_PERMITTED"]
    label: str
    last_seen_at: str | None
    stale_after_s: int
    items: list[CockpitStreamItemOut]
    silent_traces: list[CockpitSilentTraceOut] = []
    live_nodes: list[str] = []
    live_telemetry: Literal[False] = False
    sample: Literal[False] = False
    synthetic: Literal[True] = True
    sources: list[CockpitSourceOut]
    stream_sha256: str


class CockpitClientMeasureOut(ResponseModel):
    measure_id: str
    label: str
    definition: str
    unit: Literal["count"]
    value: int | None
    status: Literal["MEASURED", "MISSING"]
    missing_reason: str | None
    last_seen_at: str | None
    breakdown: list[dict[str, Any]]


class CockpitClientViewOut(ResponseModel):
    brand_id: str | None
    window_days: int | None
    as_of: str | None
    measures: list[CockpitClientMeasureOut]
    stream_status: str | None
    data_last_seen_at: str | None
    excluded: list[str]
    synthetic: Literal[True] = True


class CockpitExceptionOut(ResponseModel):
    card_id: str
    kind: str
    title: str
    record: dict[str, Any]
    required_human_action: str


class CockpitLastReportOut(ResponseModel):
    execution_id: str
    status: str
    approval_id: str | None
    approval_decision: str | None
    created_at: str | None


class CockpitSnapshotOut(ResponseModel):
    brand_id: str
    audience: Literal["founder", "team", "client"] | None
    window_days: int
    as_of: str
    gates: list[str]
    scope: CockpitScopeOut
    measures: list[CockpitMeasureOut]
    decision_cards: list[CockpitCardOut]
    cards_meta: CockpitCardsMetaOut | None
    activity_stream: CockpitStreamOut | None
    exceptions: list[CockpitExceptionOut]
    client_view: CockpitClientViewOut | None
    client_view_status: Literal["APPROVED", "PREVIEW_NOT_APPROVED", "NONE_APPROVED"]
    client_view_approval_id: str | None
    last_report: CockpitLastReportOut | None
    performs_actions: Literal[False] = False
    published: Literal[False] = False
    synthetic: Literal[True] = True


class CockpitReportCreate(RequestModel):
    brand_id: str | None = None
    trigger: Literal["routine_reporting_window", "approval_request", "new_event_insight", "user_review"] = "user_review"
    window_days: int = Field(default=7, ge=1, le=90)


class CockpitReportResult(ResponseModel):
    execution_id: str
    status: str
    spec_workflow_id: str | None
    approval_id: str | None
    approval_decision: str | None = None
    failure_code: str | None
    failure_message: str | None
    audience: str | None
    stream_status: str | None
    card_count: int | None
    measure_count: int | None
    exceptions: list[CockpitExceptionOut] = []
    client_view: CockpitClientViewOut | None
    client_view_sha256: str | None
    created_at: str | None
    performs_actions: Literal[False] = False
    published: Literal[False] = False
    synthetic: Literal[True] = True


class CockpitReportList(ResponseModel):
    items: list[CockpitReportResult]
    next_cursor: str | None = None
    synthetic: Literal[True] = True


# ---- W24 durable event processing and failure recovery (sandbox/recovery_router) ---------------------
class RecoveryEventCreate(RequestModel):
    """One failure event for one execution of the brand (W24). Every outcome is a proposal pending a named human;
    nothing is retried, resumed, rolled back or published by this request."""

    brand_id: str | None = None
    subject_execution_id: Annotated[str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")]
    trigger: Literal["worker_failure", "lost_heartbeat", "timeout", "connector_error", "service_restart",
                     "corrupted_job", "storage_failure"]
    requested_action: Literal["assess", "resume", "rollback"] = "assess"
    event_ref: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$")] | None = None
    suspected_side_effect: bool = False
    note: Annotated[str, Field(min_length=3, max_length=500)] | None = None


class RecoveryCorrectiveActionOut(ResponseModel):
    action: str
    owner_role: str
    requires_human: bool
    irreversible: bool
    status: str
    applied: Literal[False] = False


class RecoveryEventResult(ResponseModel):
    execution_id: str
    status: str
    spec_workflow_id: str | None = None
    approval_id: str | None = None
    approval_decision: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    subject_execution_id: str
    subject_workflow_id: str | None = None
    trigger: str | None = None
    event_key: str | None = None
    claim_decision: str | None = None
    duplicate_of: str | None = None
    checkpoint_decision: str | None = None
    checkpoint_problems: list[str] = []
    failed_step: str | None = None
    disposition: str | None = None
    category: str | None = None
    retry_attempt: int | None = None
    retry_schedule_s: list[float] = []
    reconcile_state: str | None = None
    plan_kind: str | None = None
    resume_allowed: bool | None = None
    refusals: list[str] = []
    incident_id: str | None = None
    severity: str | None = None
    approval_level: str | None = None
    corrective_actions: list[RecoveryCorrectiveActionOut] = []
    watchdog_available: bool | None = None
    watchdog_frozen: bool | None = None
    resumed_execution_id: str | None = None
    created_at: str | None = None
    applied: Literal[False] = False
    published: Literal[False] = False
    synthetic: Literal[True] = True


class RecoveryEventList(ResponseModel):
    items: list[RecoveryEventResult]
    next_cursor: str | None = None
    # the condition every resume meets (watchdog current, no freeze, no systemic incident); a check made without it can
    # never continue its run, and a failure is claimed once: whoever starts a check is told before
    may_continue_now: bool = False
    synthetic: Literal[True] = True


class RecoveryResumeResult(ResponseModel):
    recovery_execution_id: str
    subject_execution_id: str
    resumed_execution_id: str
    resumed_status: str
    new_idempotency_key: str
    created: bool
    published: Literal[False] = False
    synthetic: Literal[True] = True


class RecoveryControlsOut(ResponseModel):
    triggers: list[str]
    dispositions: list[str]
    reconcile_states: list[str]
    backoff: dict[str, Any]
    gates: list[str]
    exceptions: str
    escalate_on_timeout: list[str]
    note: str
    synthetic: Literal[True] = True


# ---- W06 standard cross-department content pipeline ------------------------------------------------
class PipelineRunCreate(RequestModel):
    """Run W06 for one approved calendar entry (PLANNED after a human GO of the W05 portfolio, or entered by a
    human; REJECTED for a new draft). Ends pending an independent human approval of the exact hash."""
    brand_id: str | None = Field(default=None, min_length=1)
    entry_id: str = Field(min_length=1)


class PipelineStepOut(ResponseModel):
    step_id: str
    index: int
    role_id: str
    capability_id: str | None = None
    status: str
    gate: str
    note: str | None = None


class PipelineRunOut(ResponseModel):
    execution_id: str
    status: str
    spec_workflow_id: str | None = None
    entry_id: str | None = None
    revision: int
    redraft_of: str | None = None
    excluded_item_ids: list[str]
    approval_id: str | None = None
    approval_decision: str | None = None
    asset_sha256: str | None = None
    title: str | None = None
    payload: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    held_at_step: str | None = None
    steps: list[PipelineStepOut]
    opportunity: dict[str, Any] | None = None
    passport: dict[str, Any] | None = None
    work_plan_checks: dict[str, bool] | None = None
    fact_check_decision: str | None = None
    returned_claims: list[dict[str, Any]]
    compliance_decision: str | None = None
    mandatory_reviews: list[dict[str, str]]
    findings: list[dict[str, str]]
    hash_chain: dict[str, str] | None = None
    approval_level: str | None = None
    approver_role: str | None = None
    performance_record: None = None  # needs a real publication; never fabricated
    learning_ticket: None = None
    created_at: str | None = None
    published: Literal[False] = False
    synthetic: Literal[True] = True


class PipelineRunList(ResponseModel):
    items: list[PipelineRunOut]
    next_cursor: str | None = None
    synthetic: Literal[True] = True


class PipelineRedraftOut(ResponseModel):
    rounds_used: int
    max_rounds: int
    reason: str | None = None
    excluded_item_ids: list[str]


class PipelineRunResult(ResponseModel):
    entry_id: str
    entry_status: str | None = None
    executions: list[PipelineRunOut]
    final: PipelineRunOut
    redraft: PipelineRedraftOut
    published: Literal[False] = False
    synthetic: Literal[True] = True


class PipelineScheduleResult(ResponseModel):
    execution_id: str
    entry_id: str
    entry_status: str | None = None
    schedule_execution_id: str
    schedule_status: str
    intent_id: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    publish_state: Literal["NOT_PUBLISHED"] = "NOT_PUBLISHED"
    published: Literal[False] = False
    synthetic: Literal[True] = True


# ---- W11 native articles (sandbox, specification only; website publishing disabled) ----------------------------
class ArticleResearchNoteCreate(RequestModel):
    """A caller research note: synthetic, untrusted, a hypothesis only (never cited as support)."""
    note_id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=3, max_length=600)
    source_ref: str = Field(min_length=1, max_length=200)
    synthetic: Literal[True] = True


class ArticleCreate(RequestModel):
    """Ask for one W11 article specification grounded in the brand's approved knowledge. The result is a package
    pending a named human; the website destination is disabled (scope pending), nothing is published or crawled."""
    brand_id: str = Field(min_length=1)
    title: str = Field(min_length=5, max_length=120)
    purpose: str = Field(min_length=10, max_length=400)
    resource_kind: Literal["evergreen", "current", "original"] = "evergreen"
    audience: str = Field(min_length=3, max_length=200)
    primary_keyword: str = Field(min_length=2, max_length=60)
    secondary_keywords: list[str] = Field(default_factory=list, max_length=5)
    sections: list[str] = Field(default_factory=list, max_length=6)
    knowledge_refs: list[str] = Field(default_factory=list, max_length=12)
    research_notes: list[ArticleResearchNoteCreate] = Field(default_factory=list, max_length=6)
    slug: str | None = Field(default=None, min_length=3, max_length=80)
    structured_data_type: Literal["Article", "FAQPage", "none"] = "Article"
    distribution_platforms: list[Literal["whatsapp", "youtube"]] = Field(default_factory=list, max_length=2)
    # Mission 41 S7: ``article_keyword_metadata`` runs the distribution plan as A28 C027 (relevant descriptors per
    # teaser); None keeps the default plan.
    # ``glossary`` builds the glossary/tools brief (C078); ``claim_ledger`` runs the claim ledger step (C019).
    variant: Literal["article_keyword_metadata", "glossary", "claim_ledger"] | None = None


class ArticleSentenceOut(ResponseModel):
    text: str
    support: list[str]


class ArticleSectionOut(ResponseModel):
    section_id: str
    heading: str
    sentences: list[ArticleSentenceOut] = []


class ArticleCheckOut(ResponseModel):
    check: str
    capability_id: str
    status: str
    detail: str


class ArticleResult(ResponseModel):
    """Outcome of one W11 run: an article package pending human approval, or why it was held (thin knowledge,
    duplicate purpose, unsupported claim, stuffing, misleading schema, policy block) with what was produced."""
    execution_id: str
    status: str
    spec_workflow_id: str | None = None
    approval_id: str | None = None
    approval_decision: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    hold_code: str | None = None
    title: str | None = None
    purpose: str | None = None
    opening: str | None = None
    closing: str | None = None
    uniqueness: dict[str, Any] = {}
    sections: list[ArticleSectionOut] = []
    evidence_ids: list[str] = []
    evidence_gaps: list[str] = []
    research_context: list[dict[str, Any]] = []
    quarantined_notes: list[str] = []
    rejected_refs: list[dict[str, str]] = []
    factcheck_decision: str | None = None
    claims: list[dict[str, Any]] = []
    meta_title: str | None = None
    meta_description: str | None = None
    slug: str | None = None
    canonical_path: str | None = None
    structured_data: dict[str, Any] | None = None
    technical_checks: list[ArticleCheckOut] = []
    indexing: Literal["NOT_ASSUMED"] = "NOT_ASSUMED"
    ranking: Literal["NOT_ASSUMED"] = "NOT_ASSUMED"
    distribution: list[dict[str, Any]] = []
    distribution_rejected: list[dict[str, str]] = []
    findings: list[dict[str, str]] = []
    approval_level: str | None = None
    approver_role: str | None = None
    payload_sha256: str | None = None
    article_sha256: str | None = None
    website_publishing_enabled: Literal[False] = False
    created_at: str | None = None
    published: Literal[False] = False
    synthetic: Literal[True] = True


class ArticleList(ResponseModel):
    items: list[ArticleResult]
    next_cursor: str | None = None
    synthetic: Literal[True] = True


class ArticleRulesOut(ResponseModel):
    gates: list[str]
    min_knowledge_items: int
    min_sections: int
    min_words: int
    duplicate_purpose_threshold: float
    not_run_checks: list[ArticleCheckOut]
    website_scope: str
    website_publishing_enabled: Literal[False] = False
    note: str
    synthetic: Literal[True] = True


# ---- W29 universal usage metering and cost DNA (sandbox/usage_router) ----------------------------------
UTC_MS_PATTERN = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$"
DECIMAL_PATTERN = r"^\d{1,15}(\.\d{1,9})?$"
UsageText = Annotated[str, Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,119}$")]


class UsageRecordCreate(RequestModel):
    """One provider request + meter line (W29 step 1 input). ``quantity`` null = UNKNOWN (never 0). Usage comes
    only from the mock gateway (``reservation_id`` of its spend reservation), a recorded export or explicit
    synthetic input; real (non-synthetic) usage with a non-zero quantity is denied (spend cap 0). ``brand_id``
    null records tenant-level shared usage (tenant-wide principals only)."""

    brand_id: str | None = None
    provider_id: UsageText
    request_id: UsageText
    line_id: UsageText
    meter: UsageText
    unit: UsageText
    quantity: Annotated[str, Field(pattern=DECIMAL_PATTERN)] | None = None
    outcome: Literal["SUCCEEDED", "FAILED", "INCOMPLETE"]
    execution_id: UsageText | None = None
    task_id: UsageText | None = None
    step_id: UsageText | None = None
    role_id: UsageText | None = None
    capability_id: UsageText | None = None
    asset_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    reservation_id: Annotated[str, Field(pattern=r"^[0-9a-f-]{36}$")] | None = None
    source: Literal["MOCK_GATEWAY", "RECORDED_EXPORT", "SYNTHETIC"]
    synthetic: bool = True
    # the account at the provider, as a name or reference; never a key
    provider_account_ref: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9:._/-]{0,119}$")] | None = None
    occurred_at: Annotated[str, Field(pattern=UTC_MS_PATTERN)]


class UsageRecordOut(ResponseModel):
    usage_record_id: str
    brand_id: str | None
    provider_id: str
    request_id: str
    line_id: str
    meter: str
    unit: str
    quantity: str
    outcome: str
    execution_id: str | None
    task_id: str | None
    step_id: str | None
    role_id: str | None
    capability_id: str | None
    asset_sha256: str | None
    reservation_id: str | None
    source: str
    occurred_at: str | None
    provider_account_ref: str | None = None
    record_sha256: str
    created_at: str | None
    duplicate: bool = False
    synthetic: bool


class UsageRecordList(ResponseModel):
    items: list[UsageRecordOut]
    next_cursor: str | None = None
    synthetic: Literal[True] = True


class UsageRateCardCreate(RequestModel):
    """A supplied rate-card version (never invented). A rate change is a NEW version; an existing version is
    never rewritten (a different body for the same version is refused)."""

    rate_card_id: UsageText
    provider_id: UsageText
    meter: UsageText
    unit: UsageText
    version: Annotated[int, Field(ge=1, le=100000)]
    rate_per_unit: Annotated[str, Field(pattern=DECIMAL_PATTERN)]
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    effective_from: Annotated[str, Field(pattern=UTC_MS_PATTERN)]
    source: Literal["RECORDED", "SYNTHETIC"]
    source_ref: Annotated[str, Field(min_length=3, max_length=300)]
    synthetic: bool = True


class UsageRateCardOut(ResponseModel):
    rate_card_id: str
    provider_id: str
    meter: str
    unit: str
    version: int
    rate_per_unit: str
    currency: str
    effective_from: str | None
    source: str
    source_ref: str
    duplicate: bool = False
    synthetic: bool


class UsageRateCardList(ResponseModel):
    items: list[UsageRateCardOut]
    synthetic: Literal[True] = True


class UsageFxCreate(RequestModel):
    """FX evidence currency -> INR with its source; without one an INR amount stays UNKNOWN."""

    from_currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    rate: Annotated[str, Field(pattern=DECIMAL_PATTERN)]
    as_of: Annotated[str, Field(pattern=UTC_MS_PATTERN)]
    source: Literal["RECORDED", "SYNTHETIC"]
    source_ref: Annotated[str, Field(min_length=3, max_length=300)]
    synthetic: bool = True


class UsageFxOut(ResponseModel):
    fx_id: str
    from_currency: str
    to_currency: str
    rate: str
    as_of: str | None
    source: str
    source_ref: str
    duplicate: bool = False
    synthetic: bool


class UsageInvoiceEntryCreate(RequestModel):
    """One provider invoice line (recorded export or synthetic; never fetched). A correction is a higher
    ``revision``; the earlier entry is retained. An identical entry is a duplicate and ignored."""

    provider_id: UsageText
    invoice_id: UsageText
    line_id: UsageText
    revision: Annotated[int, Field(ge=1, le=1000)] = 1
    meter: UsageText
    quantity: Annotated[str, Field(pattern=DECIMAL_PATTERN)] | None = None
    amount: Annotated[str, Field(pattern=r"^-?\d{1,15}(\.\d{1,6})?$")] | None = None
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    period_start: Annotated[str, Field(pattern=UTC_MS_PATTERN)]
    period_end: Annotated[str, Field(pattern=UTC_MS_PATTERN)]
    source: Literal["RECORDED_EXPORT", "SYNTHETIC"]
    synthetic: bool = True


class UsageInvoiceEntryOut(ResponseModel):
    entry_id: str
    provider_id: str
    invoice_id: str
    line_id: str
    revision: int
    meter: str
    quantity: str
    amount: str
    currency: str
    period_start: str | None
    period_end: str | None
    entry_sha256: str
    duplicate: bool = False
    synthetic: bool


class UsageAllocationWeight(RequestModel):
    brand_id: Annotated[str, Field(min_length=1, max_length=64)]
    weight: Annotated[str, Field(pattern=r"^\d{1,12}(\.\d{1,6})?$")]


class UsageRunCreate(RequestModel):
    """Run W29 over one window of the brand: capture -> versioned rate/INR -> cost DNA -> shared allocation ->
    invoice reconciliation, pending a named human. Nothing is reserved, paid or committed."""

    brand_id: str | None = None
    trigger: Literal["scheduled_usage_event", "authorized_request"] = "authorized_request"
    period_start: Annotated[str, Field(pattern=UTC_MS_PATTERN)]
    period_end: Annotated[str, Field(pattern=UTC_MS_PATTERN)]
    trace_execution_id: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    trace_task_id: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    trace_asset_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    allocation_basis: Annotated[list[UsageAllocationWeight], Field(max_length=20)] = []
    basis_from: Literal["supplied", "stored_size"] = Field(default="supplied", description="Mission 45: stored_size: the server"
                                                           " measures the stored files of every brand itself; send no weights then")


class UsageRunForClient(UsageRunCreate):
    """Mission 46 (a decision the owner can take back): a platform administrator starts W29 for one named brand of one named
    client. It stays in the records of that client and waits for another person."""

    tenant_id: Annotated[str, Field(min_length=1, max_length=64)]
    brand_id: Annotated[str, Field(min_length=1, max_length=64)]


class UsageStoredSizeBrand(ResponseModel):
    brand_id: str
    brand_name: str
    files: int
    bytes: int
    share_percent: float | None = Field(description="share of everything the client stores; null: nothing is stored")


class UsageStoredSizeOut(ResponseModel):
    """What each brand of the client stores now: a basis W29 can share a cost by."""

    measured_at: str
    total_bytes: int
    brands: list[UsageStoredSizeBrand]


class UsageShareOut(ResponseModel):
    brand_id: str
    share_inr: str
    weight: str


class UsageEscalationOut(ResponseModel):
    escalation_key: str
    kind: str
    owner_role: str
    status: str
    provider_id: str | None = None
    currency: str | None = None
    invoiced: str | None = None
    metered: str | None = None
    discrepancy_kind: str | None = None
    auto_resolved: Literal[False] = False


class UsageRunResult(ResponseModel):
    execution_id: str
    status: str
    spec_workflow_id: str | None
    approval_id: str | None
    approval_decision: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    period_start: str | None = None
    period_end: str | None = None
    unique_lines: int | None = None
    duplicates_ignored: int | None = None
    conflicts: int | None = None
    failed_lines: int | None = None
    incomplete_lines: int | None = None
    unknown_lines: int | None = None
    total_inr: str | None = None
    known_total_inr: str | None = None
    client_credits_used_microcredits: int | None = Field(default=None, description="credits of the client this brand used in the window; null: none recorded")
    cost_dna_reconciled: bool | None = None
    allocation_decision: str | None = None
    allocation_balanced: bool | None = None
    allocation_basis_from: Literal["supplied", "stored_size"] | None = Field(default=None, description="null: nothing was shared")
    allocation_basis_measured_at: str | None = None
    shares: list[UsageShareOut] = []
    others_redacted: bool | None = None
    escalations: list[UsageEscalationOut] = []
    problems: list[str] = []
    created_at: str | None = None
    spend_committed: Literal[False] = False
    published: Literal[False] = False
    synthetic: Literal[True] = True


class UsageRunList(ResponseModel):
    items: list[UsageRunResult]
    next_cursor: str | None = None
    synthetic: Literal[True] = True
# ---- W30 NEXUS credit ledger and pricing engine (sandbox/credit_router; SYNTHETIC TEST CREDITS ONLY) ----------
class CreditPriceChangeCreate(RequestModel):
    unit_key: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.]{1,63}$")]
    rate_status: Literal["SYNTHETIC", "PENDING_OWNER"]
    rate_microcredits: int | None = None
    supplier_cost_microcredits: int | None = None
    effective_from: UtcTimestamp
    rollback_to_version: Annotated[int, Field(ge=1)] | None = None


class CreditOperationCreate(RequestModel):
    op: Literal["grant", "reserve", "settle", "release"]
    op_key: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$")]
    amount_microcredits: Annotated[int, Field(ge=0, le=10**12)] | None = None  # test credits only
    unit: Annotated[str, Field(pattern=r"^[a-z][a-z_]{1,39}$")] | None = None  # credits of a client: the kind of work
    quantity: Annotated[int, Field(ge=1, le=100_000)] | None = None  # how many are held, or were made
    reservation_op_key: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$")] | None = None
    outcome: Literal["accepted", "declined", "cancelled"] | None = None
    spend_reservation_id: Annotated[str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")] | None = None
    usage_record_id: Annotated[str, Field(min_length=1, max_length=200)] | None = None


class CreditRunCreate(RequestModel):
    """One W30 run. A client with credits of its own: over its wallet, at the approved price; otherwise over test credits. Every run
    ends pending a named independent human; no price activates automatically and nothing is billed, collected, invoiced or bought."""

    brand_id: str | None = None
    trigger: Literal["scheduled_reconciliation", "usage_event", "price_change_request", "authorized_request"] = \
        "authorized_request"
    price_changes: Annotated[list[CreditPriceChangeCreate], Field(max_length=10)] = []
    operations: Annotated[list[CreditOperationCreate], Field(max_length=20)] = []
    note: Annotated[str, Field(min_length=3, max_length=500)] | None = None


class CreditRunResult(ResponseModel):
    execution_id: str
    status: str
    spec_workflow_id: str | None = None
    approval_id: str | None = None
    approval_decision: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    price_book_decision: str | None = None
    proposed_versions: list[dict[str, Any]] = []
    price_errors: list[str] = []
    ledger_results: list[dict[str, Any]] = []
    held: list[str] = []
    review_decision: str | None = None
    findings: list[dict[str, str]] = []
    reconciliation_state: str | None = None
    wallet_of: Literal["client", "test"] = "test"
    created_at: str | None = None
    activated: Literal[False] = False
    billed: Literal[False] = False
    synthetic: Literal[True] = True


class CreditRunList(ResponseModel):
    items: list[CreditRunResult]
    next_cursor: str | None = None
    synthetic: Literal[True] = True


class CreditWorkPriceOut(ResponseModel):
    unit: str
    name: str
    microcredits: int | None = None  # None: no approved price, it cannot be held or ordered


class CreditOpenHoldOut(ResponseModel):
    hold_id: str
    piece: str
    quantity: int | None = None
    amount_microcredits: int
    says: Literal["GOES_ON", "MADE", "NOT_MADE", "UNKNOWN"]
    used_microcredits: int
    why: str


class CreditWalletOut(ResponseModel):
    """``wallet_of`` client: the credits of the client itself; the next run writes them. test: the test credits of the brand."""

    brand_id: str
    wallet_of: Literal["client", "test"] = "test"
    stop: str | None = None
    price_version: int | None = None
    work: list[CreditWorkPriceOut] = []
    open_holds: list[CreditOpenHoldOut] = []
    wallet_exists: bool
    granted_microcredits: int | None = None
    available_microcredits: int | None = None
    reserved_microcredits: int | None = None
    consumed_microcredits: int | None = None
    open_reservations: int = 0
    created_at: str | None = None
    billed: Literal[False] = False
    synthetic: Literal[True] = True


class CreditLedgerEntryOut(ResponseModel):
    transaction_id: str
    kind: str
    reservation_id: str | None = None
    idempotency_key: str
    granted_delta: int
    available_delta: int
    reserved_delta: int
    consumed_delta: int
    reason: str
    actor_id: str
    execution_id: str | None = None
    created_at: str | None = None
    synthetic: Literal[True] = True


# Batch 5 lane D: typed reservation rows (mirror credit_pipeline.reservation_fact) and W29 controls
class CreditReservationOut(ResponseModel):
    reservation_id: str
    idempotency_key: str
    amount_microcredits: int
    state: str
    settled_microcredits: int | None = None
    release_reason: str | None = None
    spend_reservation_id: str | None = None
    usage_record_id: str | None = None
    created_at: str | None = None
    closed_at: str | None = None
    synthetic: bool


class UsageControlsOut(ResponseModel):
    outcomes: list[str]
    sources: list[str]
    rate_sources: list[str]
    target_currency: str
    unknown: str
    real_spend_cap_microcredits: Literal[0] = 0
    billing_owner_role: str
    gates: list[str]
    exceptions: str
    note: str
    synthetic: Literal[True] = True


class CreditLedgerOut(ResponseModel):
    brand_id: str
    items: list[CreditLedgerEntryOut]
    reservations: list[CreditReservationOut] = []  # Batch 5 lane D: typed (was list[dict])
    synthetic: Literal[True] = True


class CreditDiscrepancyOut(ResponseModel):
    field: str
    ledger_sum: int | None = None
    balance: int | None = None


class CreditReconciliationOut(ResponseModel):
    brand_id: str
    state: str
    entry_count: int
    sums: dict[str, int]
    discrepancies: list[CreditDiscrepancyOut]
    auto_fixed: Literal[False] = False
    synthetic: Literal[True] = True


class CreditPriceEntryOut(ResponseModel):
    entry_id: str | None = None
    unit_key: str
    version: int
    rate_status: str
    rate_microcredits: int | None = None
    supplier_cost_microcredits: int | None = None
    supplier_cost_visibility: str = "INTERNAL"
    gross_spread: dict[str, Any] | None = None
    effective_from: str | None = None
    approval_decision: str | None = None
    commercial: Literal[False] = False
    synthetic: Literal[True] = True


class CreditPriceBookOut(ResponseModel):
    brand_id: str
    audience: Literal["internal", "client"]
    credit_definition: dict[str, Any]
    items: list[CreditPriceEntryOut]
    synthetic: Literal[True] = True


# ---- W16/W17/W18 analytics and controlled optimization (sandbox/analytics_router) ----------------------
class AnalyticsMetricsCreate(RequestModel):
    """W16: recorded (export / manual evidence) or explicitly synthetic observations for one reporting window.
    Nothing is fetched; missing values stay MISSING with a reason. Ends pending an independent human."""

    brand_id: str | None = None
    trigger: Literal["scheduled_cadence", "first_party_event", "manual_import"] = "manual_import"
    window_start_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
    window_end_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
    observations: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    note: str | None = Field(default=None, min_length=3, max_length=500)
    # Mission 41 S7: ``first_party_interaction_facts`` runs step 3 as A38 C127 (first-party content interaction
    # scope; held without a first-party fact); None keeps the default plan.
    variant: Literal["first_party_interaction_facts"] | None = None


class AnalyticsAttributionCreate(RequestModel):
    """W17: first-party events (manual evidence or synthetic only; website scope PENDING), optional native
    observations kept separate and an optional like comparison window."""

    brand_id: str | None = None
    trigger: Literal["authorized_click", "journey_event", "qualified_visit", "verified_outcome"] = "verified_outcome"
    window_start_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
    window_end_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
    comparison_window_start_at: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
    comparison_window_end_at: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
    events: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    observations: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    from_records: bool = Field(default=False, description="Mission 45: the server reads the stored visits and results of the brand in both"
                                                          " windows itself; send no events and no observations then")
    note: str | None = Field(default=None, min_length=3, max_length=500)
    # Mission 40 recovery S6B: ``link_tag_validation`` runs step 1 as A36 C122 (link tags verified through ACTIVE
    # link-rule entries; tracking identifiers rejected); None keeps the default plan. Mission 41 S7:
    # ``funnel_metric_definitions`` runs step 3 as A38 C048 (definitions, denominators, refresh, permissions).
    variant: Literal["link_tag_validation", "funnel_metric_definitions"] | None = None


class AnalyticsOptimizationCreate(RequestModel):
    """W18: diagnostics and a controlled optimization proposal built ONLY from W16/W17 runs a human approved.
    Ends with a PENDING proposal; even after GO it is recorded, never applied."""

    brand_id: str | None = None
    trigger: Literal["metric_anomaly", "cohort_review", "missed_objective", "trend_opportunity",
                     "completed_content_cycle"] = "completed_content_cycle"
    source_execution_ids: list[str] = Field(min_length=1, max_length=4)
    objective_metric: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,47}$")
    note: str | None = Field(default=None, min_length=3, max_length=500)
    # Mission 41 S7: ``first_party_interaction_signal`` runs step 1 as A38 C127 (first-party sample and freshness
    # audit; refused without a first-party fact); None keeps the default plan.
    variant: Literal["first_party_interaction_signal"] | None = None


class AnalyticsRunResult(ResponseModel):
    execution_id: str
    status: str
    spec_workflow_id: str | None = None
    workflow: str | None = None
    approval_id: str | None = None
    approval_decision: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    kind: str | None = None
    verdict: str | None = None
    insufficient_evidence: bool | None = None
    evidence_synthetic_only: bool | None = None
    data_status: str | None = None
    proposal_id: str | None = None
    proposal_status: str | None = None
    source_execution_ids: list[str] = []
    from_records: bool = False
    approval_level: str | None = None
    payload: str | None = None
    report: dict[str, Any] | None = None
    created_at: str | None = None
    # Batch 5 lane D: who decided the run's approval (from the approvals table; only once GO/REJECTED)
    approver_id: str | None = None
    approver_kind: str | None = None
    applied: Literal[False] = False
    published: Literal[False] = False
    synthetic: Literal[True] = True


class AnalyticsRunList(ResponseModel):
    items: list[AnalyticsRunResult]
    next_cursor: str | None = None
    synthetic: Literal[True] = True


# ---- Batch 4 lane E: W02 historical backfill / W03 live signal monitoring (sandbox/research_router) -----------
class ResearchBackfillCreate(RequestModel):
    """W02: sources (manual export or synthetic fixture; real connectors are disabled) and historical records for a
    demand window (target 12-24 months) and an optional content window (target 30-90 days). Nothing is fetched."""

    brand_id: str | None = None
    trigger: Literal["new_universe", "missing_coverage", "scheduled_refresh"] = "missing_coverage"
    sources: list[dict[str, Any]] = Field(min_length=1, max_length=20)
    demand_window_start_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
    demand_window_end_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
    content_window_start_at: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
    content_window_end_at: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
    records: list[dict[str, Any]] = Field(default_factory=list, max_length=300)
    note: str | None = Field(default=None, min_length=3, max_length=500)
    # Mission 43: the demand baseline of step 6 as a weekly (C003) or monthly (C004) synthesis; None keeps C001
    variant: Literal["weekly_trend_synthesis", "monthly_theme_synthesis"] | None = None


class ResearchSignalsCreate(RequestModel):
    """W03: entitled polling sources, observed candidate signals and aggregate/consented audience context. Ends with
    a queue pending an independent human; nothing is published or dispatched."""

    brand_id: str | None = None
    trigger: Literal["poll", "webhook", "scheduled_release", "manual_observation"] = "manual_observation"
    sources: list[dict[str, Any]] = Field(min_length=1, max_length=20)
    signals: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    audience: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    note: str | None = Field(default=None, min_length=3, max_length=500)
    # Mission 43: emerging signals (C006, step 1), unanswered questions (C009, step 3) or predictive hypotheses
    # (C007, step 4); None keeps the default capabilities
    variant: Literal["emerging_signals", "unanswered_questions", "predictive_hypotheses"] | None = None


class ResearchRunResult(ResponseModel):
    execution_id: str
    status: str
    spec_workflow_id: str | None = None
    workflow: str | None = None
    approval_id: str | None = None
    approval_decision: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    route_to: str | None = None
    kind: str | None = None
    evidence_status: str | None = None
    evidence_synthetic_only: bool | None = None
    queued: int | None = None
    route_to_w04: list[str] = []
    approval_level: str | None = None
    payload: str | None = None
    report: dict[str, Any] | None = None
    created_at: str | None = None
    day1_hold: Literal[False] = False
    applied: Literal[False] = False
    published: Literal[False] = False
    synthetic: Literal[True] = True


class ResearchRunList(ResponseModel):
    items: list[ResearchRunResult]
    next_cursor: str | None = None
    synthetic: Literal[True] = True


class ResearchConnectorRow(ResponseModel):
    connector_id: str
    kind: str
    provider_category: str
    entitlement: str
    paid: bool | None = None
    env_var_names: list[str] = []
    admitted_now: bool


class ResearchConnectorList(ResponseModel):
    items: list[ResearchConnectorRow]
    real_adapters_enabled: Literal[False] = False
    synthetic: Literal[True] = True


# ---- Batch 5 lane A: provider gateway health (read-only; never exposes a credential value) ---------------------
class ProviderHealthItem(ResponseModel):
    provider_id: str
    kind: Literal["mock", "real"]
    decision: str
    enabled: bool
    configured: bool  # a credential *reference* exists; the value is never read or returned
    circuit_state: Literal["CLOSED", "OPEN", "HALF_OPEN"]
    last_error_kind: str | None = None
    supported_operations: list[str]
    approved_cap_microcredits: int
    real_calls_total: int
    synthetic: bool


class ProviderHealthList(ResponseModel):
    items: list[ProviderHealthItem]
    real_execution: Literal["DISABLED", "ENABLED"]
    checked_at: str
    synthetic: Literal[True] = True


# ---- Mission 39: ElevenLabs readiness (read-only; same logic as ./dev.sh elevenlabs readiness) ------------------
class ElevenLabsReadinessCheck(ResponseModel):
    check: str
    status: Literal["PASS", "FAIL", "NOT_CHECKED"]
    code: str | None = None
    detail: str


class ElevenLabsNextAction(ResponseModel):
    order: int
    who: str
    action: str


class ElevenLabsReadiness(ResponseModel):
    """Presence-only readiness: the credential is reported as present/absent, never its value. Voice ids and the
    model id are non-secret configuration. ``network_calls`` is always 0; nothing is approved or enabled here."""

    provider: Literal["elevenlabs"] = "elevenlabs"
    ready: bool
    checks: list[ElevenLabsReadinessCheck]
    missing: list[str]
    voices: dict[str, str]
    model_id: str | None = None
    next_actions: list[ElevenLabsNextAction]
    network_calls: Literal[0] = 0
    real_execution: Literal["DISABLED", "ENABLED"]
    checked_at: str
    synthetic: Literal[True] = True


# ---- Batch 5 lane E: W27 Guardian continuity / W28 asset & provider lifecycle (sandbox/guardian_router) ----------
class ContinuityCheckCreate(RequestModel):
    """W27: provider error events, billing observations, provider lanes, an optional manual restore-drill receipt and
    security incidents (manual or synthetic). Watchdog and backup state are read by the API (read-only). Nothing is
    retried, restored, recharged, switched, acknowledged or reset."""

    brand_id: str | None = None
    trigger: Literal["scheduled_check", "usage_event", "lifecycle_event", "authorized_request"] = "authorized_request"
    from_records: bool = Field(default=False, description="Mission 45: the server reads the observations from the stored records of"
                               " this brand; then none may be sent")
    provider_events: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    billing: list[dict[str, Any]] = Field(default_factory=list, max_length=10)
    lanes: list[dict[str, Any]] = Field(default_factory=list, max_length=30)
    restore_receipt: dict[str, Any] | None = None
    security_incidents: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    note: str | None = Field(default=None, min_length=3, max_length=500)


class LifecycleCheckCreate(RequestModel):
    """W28: digital assets, recorded TLS/DNS/HTTP observations (never probed), credential references (vault/env names
    only) and capacity metrics (manual or synthetic)."""

    brand_id: str | None = None
    trigger: Literal["scheduled_check", "usage_event", "lifecycle_event", "authorized_request"] = "authorized_request"
    from_records: bool = Field(default=False, description="Mission 45: the server reads the observations from the stored records of"
                               " this brand; then none may be sent")
    assets: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    endpoints: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    credentials: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    capacity: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    note: str | None = Field(default=None, min_length=3, max_length=500)


class GuardianRunResult(ResponseModel):
    execution_id: str
    status: str
    spec_workflow_id: str | None = None
    workflow: str | None = None
    approval_id: str | None = None
    approval_decision: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    guardian_status: str | None = None
    from_records: bool = False
    p0: list[str] = []
    approval_level: str | None = None
    payload: str | None = None
    report: dict[str, Any] | None = None
    created_at: str | None = None
    probed: Literal[False] = False
    restored: Literal[False] = False
    recharged: Literal[False] = False
    applied: Literal[False] = False
    published: Literal[False] = False
    synthetic: Literal[True] = True


class GuardianRunList(ResponseModel):
    items: list[GuardianRunResult]
    next_cursor: str | None = None
    synthetic: Literal[True] = True
