"""/sandbox/v1/publishing (universal engine) and /sandbox/v1/youtube (OAuth, connections, analytics)
(Mission 39 lane YT; sandbox, pre-T00; PROPOSED beyond RC4 where the docs say so).

| Method | Path | Who |
|---|---|---|
| GET | ``/publishing/capabilities`` | any internal principal |
| POST | ``/publishing/jobs`` (Idempotency-Key 8-200) | ``publisher`` / ``brand_editor`` (machine allowed) |
| GET | ``/publishing/jobs`` · ``/publishing/jobs/{job_id}`` · ``/publishing/jobs/{job_id}/history`` | internal |
| POST | ``/publishing/jobs/{job_id}/execute`` | ``publisher`` (the gate decides; sandbox mock delivery only) |
| POST | ``/publishing/jobs/{job_id}/reconcile`` | internal principal with job visibility |
| POST | ``/publishing/jobs/{job_id}/resolve`` | human ``publisher`` |
| POST | ``/publishing/jobs/{job_id}/cancel`` | ``publisher`` / ``brand_editor`` |
| POST | ``/publishing/jobs/{job_id}/take-back`` | signed-in ``publisher``: a page of the website goes back to the version before (the website is switched off) |
| GET | ``/publishing/website-contract`` | internal: what is agreed with a website builder and what is missing |
| POST | ``/publishing/jobs/{job_id}/start`` (Idempotency-Key 8-200) | human ``publisher`` / ``tenant_admin``: preflight + approval decision, then ``PublicationWorkflow`` on Temporal (Mission 39 lane J) |
| GET | ``/youtube/pieces/{approval_id}/choices`` | internal: covers and caption files that may go with an approved piece |
| POST | ``/youtube/jobs/preview`` | signed-in ``publisher``: exactly what a job would send; makes nothing |
| POST | ``/youtube/jobs/from-approval`` (Idempotency-Key 8-200) | signed-in ``publisher``: job from an approved piece |
| GET | ``/youtube/jobs/{job_id}/package`` · ``/package/download`` | internal: words, files, settings, instructions |
| … | ``/youtube/jobs/{job_id}/release`` · ``/youtube/releases/{release_id}/…`` | release by hand (``release_routes``; closed by default) |
| GET | ``/publishing/channels/{account_id}/uploads`` | internal: what is missing before the application publishes on this channel, and what was sent (Mission 47) |
| POST | ``/publishing/channels/{account_id}/permissions`` · ``/publishing/permissions/{id}/end`` | signed-in ``release_human`` · every person with a release role |
| GET · PUT | ``/publishing/policies`` · ``/publishing/policies/{account_id}`` | internal · signed-in ``release_human``: what may go out on a channel at all |
| POST | ``/publishing/policies/{account_id}/stop`` | every signed-in person with a release role: the emergency stop of one channel |
| GET · POST | ``/publishing/hand-overs`` | internal · signed-in ``publisher``: take a finished WhatsApp update over and post it |
| … | ``/telegram/…`` · ``/facebook/…`` | Mission 48: ``channel_routes`` |
| GET | ``/youtube/readiness`` · ``/youtube/quota`` | platform administrator |
| GET | ``/youtube/connections`` | internal |
| POST | ``/youtube/accounts/{account_id}/oauth/start`` | human ``tenant_admin`` / ``publisher``; a platform administrator with ``tenant_id`` (also the next four) |
| POST | ``/youtube/oauth/callback`` | the same human that started the flow |
| POST | ``/youtube/oauth/mock-consent`` | the starting human; mock transport only |
| GET | ``/youtube/accounts/{account_id}/health`` | internal |
| POST | ``/youtube/accounts/{account_id}/refresh`` | human ``tenant_admin`` / ``publisher`` |
| POST | ``/youtube/accounts/{account_id}/revoke`` | human ``tenant_admin`` / ``publisher`` |
| POST | ``/youtube/accounts/{account_id}/analytics/ingest`` · ``/analytics/reach`` | ``publisher`` / ``brand_editor`` |
| GET | ``/youtube/accounts/{account_id}/analytics/snapshots`` · ``/compare`` · ``/proposals`` · ``/w16-observations`` | internal |

Mission 39 lane J: account-scoped members (``Principal.accounts``) only see and act on their own social accounts
(``ACCOUNT_SCOPE_DENIED``). A platform administrator may pass ``tenant_id`` on the read routes (jobs, job, history,
connections, health) and on the two authority-removing actions (job cancel, connection revoke); every such call is
audited in the operator's and the client's chain. Nothing else accepts a cross-tenant ``tenant_id`` (publishing,
OAuth, refresh, analytics stay inside the caller's own client). Forced RLS is unchanged: the request runs under the
target client's RLS claim, never with a bypass.

Client principals are refused everywhere (``SandboxService.principal``). No response ever contains a token, an
authorization code, a PKCE verifier, a client secret or an upload-session URI. Nothing here can publish for real.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.core import approval_subjects
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.core.contracts import Scope
from brain_nexus.publishing import progress
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.format_settings import FormatSettings
from brain_nexus.publishing.platforms.channel_store import ChannelError
from brain_nexus.publishing.platforms.limits import quota_day
from brain_nexus.publishing.website import adapter as website
from brain_nexus.publishing.policy import Policies
from brain_nexus.publishing.progress import JobProgress
from brain_nexus.publishing.release_platforms import ReleaseError
from brain_nexus.publishing.youtube import from_approved, quota
from brain_nexus.publishing.youtube import package as yt_package
from brain_nexus.publishing.youtube.connections import YouTubeError
from brain_nexus.publishing.youtube.performance import PiecePerformance
from brain_nexus.publishing.youtube.viewing import Viewing
from brain_nexus.sandbox.channel_routes import channel_routers, reference
from brain_nexus.sandbox.release_routes import ReleaseView, StillMissing, release_routes, zipped
from brain_nexus.sandbox.service import SandboxError, SandboxService, platform_only


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- engine models ---------------------------------------------------------------------------------------------
class PublishingCapabilityView(_M):
    platform: str
    adapter: str
    formats: list[str]
    native_scheduling: bool
    receipt_lookup: bool
    reconcile_by_lookup: bool
    resumable_upload: bool
    thumbnails: bool
    analytics: bool
    oauth: bool
    delivery_queue: Literal["core", "media", "publisher"]
    max_attempts: int
    transport: str
    synthetic: bool
    sources: list[str]


class PublishingCapabilityList(_M):
    items: list[PublishingCapabilityView]
    disabled_platforms: list[str]
    live_publishing_enabled: Literal[False] = False


class PublicationJobCreate(_M):
    account_id: str = Field(min_length=2, max_length=64)
    asset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    format: str = Field(min_length=1, max_length=40)
    content: dict[str, Any] = Field(max_length=30)
    content_version: int = Field(default=1, ge=1, le=10_000)
    not_before: datetime | None = None
    approval_id: str | None = Field(default=None, max_length=64)


PublicationState = Literal["PENDING", "DELIVERING", "PUBLISHED", "FAILED_RETRYABLE", "FAILED_TERMINAL",
                           "RECONCILE_REQUIRED", "DENIED", "HELD", "CANCELLED"]


class PublicationJobView(_M):
    job_id: str
    brand_id: str
    property_id: str | None
    platform: str
    account_id: str
    idempotency_key: str
    billable_key: str
    request_sha256: str
    asset_sha256: str
    content_version: int
    format: str
    content: dict[str, Any]
    approval_id: str | None
    not_before: str | None
    state: PublicationState
    attempts: int
    max_attempts: int
    platform_ref: str | None
    receipt: dict[str, Any] | None
    last_code: str | None
    next_attempt_at: str | None
    automated: bool
    takeover_fence: int
    synthetic: bool
    live_enabled: Literal[False]
    created_by: str
    version: int
    created_at: str
    updated_at: str
    progress: JobProgress | None = None  # in plain words; read with GET (Mission 45)
    content_id: str | None = Field(default=None, description="the piece this job publishes; read with GET")


class PublicationJobList(_M):
    items: list[PublicationJobView]


class PublicationEventView(_M):
    seq: int
    event: str
    state: str | None
    code: str | None
    detail: dict[str, Any]
    actor_id: str
    created_at: str


class PublicationEventList(_M):
    items: list[PublicationEventView]


class PublicationReasonBody(_M):
    reason: str = Field(min_length=3, max_length=500)


class WebsiteMissing(_M):
    code: str
    text: str


class WebsiteContractView(_M):
    contract: str
    format: str
    on: bool
    tried_with: str
    synthetic: bool
    missing: list[WebsiteMissing]
    page_schema: dict[str, Any]
    receipt_schema: dict[str, Any]


class PageTakenBack(_M):
    job_id: str
    state: Literal["TAKEN_BACK", "NOT_CONFIRMED"]
    code: str | None
    message: str
    receipt: dict[str, Any] | None


class PublicationMoveBody(_M):
    not_before: datetime


class PublicationResolveBody(_M):
    published: bool
    platform_ref: str | None = Field(default=None, min_length=1, max_length=120)
    reason: str = Field(min_length=3, max_length=500)


class PublicationStartOutcome(_M):
    state: str | None
    code: str | None
    platform_ref: str | None
    history: list[dict[str, Any]]


class PublicationStartView(_M):
    status: Literal["STARTED", "COMPLETED", "PENDING_WORKER", "FAILED", "HELD", "ALREADY_PUBLISHED"]
    reason: str | None
    workflow_id: str | None
    task_queue: str | None
    dispatch: Literal["queue", "inprocess"] | None
    outcome: PublicationStartOutcome | None
    job: PublicationJobView
    synthetic: Literal[True] = True
    live_publishing_enabled: Literal[False] = False


# ---- youtube planning (Mission 45) ------------------------------------------------------------------------
class YouTubeDecisions(_M):
    """What a person decides about an approved piece. Words, files and facts are read from the records."""
    approval_id: str = Field(min_length=36, max_length=36)
    account_id: str = Field(min_length=1, max_length=64)
    self_declared_made_for_kids: bool
    contains_synthetic_media: bool
    paid_promotion: bool
    thumbnail_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    captions_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    category_id: str | None = Field(default=None, pattern=r"^[0-9]{1,4}$")
    not_before: datetime | None = None


class YouTubePlanBody(YouTubeDecisions):
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")  # the fingerprint of the preview the person agreed to


class YouTubeSetting(_M):
    label: str
    value: str


class YouTubeFile(_M):
    role: Literal["video", "cover", "captions"]
    name: str
    sha256: str
    mime: str | None
    bytes: int | None
    width: int | None
    height: int | None
    seconds: float | None
    in_library: bool


class _YouTubeShown(_M):
    channel_name: str | None
    channel_id: str | None  # null: the account does not say which channel it stands for; the reviewers check it
    format: Literal["short_video", "long_video"]
    title: str
    description: str
    files: list[YouTubeFile]
    settings: list[YouTubeSetting]
    asset_sha256: str
    content_sha256: str


class YouTubePreview(_YouTubeShown):
    approval_id: str
    account_id: str
    planned_at: datetime | None
    warnings: list[str]


class YouTubePackage(_YouTubeShown):
    job_id: str
    approval_id: str | None
    channel_url: str | None
    may_post: bool
    notes: list[str]
    test_material: bool
    steps: list[str]


class YouTubeCover(_M):
    sha256: str
    width: int | None
    height: int | None
    title: str | None
    of_this_piece: bool


class YouTubeCaptions(_M):
    sha256: str
    mime_type: str


class YouTubeChoices(_M):
    language: str | None
    covers: list[YouTubeCover]
    captions: list[YouTubeCaptions]


# ---- youtube models ----------------------------------------------------------------------------------------
class YouTubeReason(_M):
    code: str
    detail: str


class YouTubeQuotaConfig(_M):
    daily_units: int
    daily_uploads: int
    source: Literal["DOCUMENTED_DEFAULT", "OWNER_CONFIGURED"]


class YouTubeReadinessView(_M):
    status: Literal["READY_FOR_SANDBOX", "NOT_READY"]
    project_id_configured: bool
    project_id: str | None
    credentials: dict[str, Literal["present", "absent"]]
    redirect_uris: list[str]
    real_transport_flag: bool
    connect_enabled: bool = False  # Mission 45: real channels may be connected here; never publishing
    publish_enabled: bool = False  # Mission 47: the switch for uploads by the application; what is missing: /accounts/{id}/uploads
    real_transport_usable: Literal[False]
    quota: YouTubeQuotaConfig
    chunk_bytes: int
    reasons: list[YouTubeReason]
    owner_actions_pending: list[str]
    transport: str
    live_publishing_enabled: Literal[False] = False


class YouTubeOAuthStartBody(_M):
    redirect_uri: str | None = Field(default=None, max_length=300)
    scopes: list[str] | None = Field(default=None, max_length=8)


class YouTubeOAuthStartView(_M):
    session_id: str
    account_id: str
    purpose: Literal["connect", "reconnect"]
    state: str
    code_challenge: str
    code_challenge_method: Literal["S256"]
    scopes: list[str]
    redirect_uri: str
    expires_at: str
    authorization_url: str
    transport: str
    synthetic: bool


class YouTubeOAuthCallbackBody(_M):
    state: str = Field(min_length=16, max_length=200)
    code: str | None = Field(default=None, min_length=1, max_length=2000)
    error: str | None = Field(default=None, min_length=1, max_length=200)
    redirect_uri: str | None = Field(default=None, max_length=300)


class YouTubeMockConsentBody(_M):
    state: str = Field(min_length=16, max_length=200)


class YouTubeMockConsentView(_M):
    code: str
    state: str
    synthetic: Literal[True]


class YouTubeConnectionView(_M):
    connection_id: str
    account_id: str
    brand_id: str
    youtube_channel_id: str
    channel_title: str | None
    status: Literal["connected", "needs_reauth", "revoked"]
    granted_scopes: list[str]
    access_expires_at: str | None
    synthetic: bool
    transport: Literal["mock", "real"]
    live_enabled: Literal[False]
    connected_by: str
    connected_at: str
    last_refresh_at: str | None
    last_health_code: str | None
    revoked_by: str | None
    revoked_at: str | None
    version: int
    updated_at: str
    token_stored: bool
    provider_revocation: str | None = None
    paused_schedules: int | None = None


class YouTubeConnectionList(_M):
    items: list[YouTubeConnectionView]


class YouTubeHealthView(_M):
    account_id: str
    brand_id: str
    account_status: str
    connection: YouTubeConnectionView | None
    healthy: bool
    readiness: Literal["SANDBOX_PUBLISH_READY", "CONNECTED_PUBLISHING_OFF", "CONNECTED_RELEASE_NEEDED", "UNHEALTHY", "NOT_CONNECTED"]
    live_enabled: Literal[False]
    blockers: list[YouTubeReason]
    config: Literal["READY_FOR_SANDBOX", "NOT_READY"]
    transport: str


class YouTubeAnalyticsIngestBody(_M):
    start: date
    end: date
    video_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{11}$")


FigureState = Literal["current", "old", "ended"]  # youtube.analytics.state_of


class YouTubeFigureStand(_M):
    state: FigureState
    fetched_at: str
    revision: int


class YouTubeSnapshotView(_M):
    snapshot_id: str
    account_id: str
    level: Literal["channel", "video"]
    video_id: str | None
    source: Literal["analytics_api", "reporting_api"]
    period_start: str
    period_end: str
    metrics: dict[str, float | None]
    availability: dict[str, Literal["REPORTED", "NOT_REPORTED", "REPORTING_API_ONLY"]]
    synthetic: bool
    content_sha256: str
    job_id: str | None = None  # the publication this video belongs to (Mission 45); null: a channel total or a foreign video
    approval_id: str | None = None
    title: str | None = None
    revision: int
    superseded: bool  # a newer answer of the platform replaced this one
    fetched_at: str
    state: FigureState


class YouTubeSnapshotList(_M):
    items: list[YouTubeSnapshotView]


class PieceContext(_M):
    metric: str
    value: float | None
    of: int = Field(description="measured videos of the same channel and format that report this figure")
    median: float | None
    place: int | None = Field(description="1 is the highest; null while there are too few videos to compare with")
    missing: int = Field(description="how many measured videos are missing before a place is given")


class WeakTest(_M):
    """One planned comparison as the Learning Center takes it; a person adds what the other version is."""

    account_id: str
    brand_id: str
    format: str
    variable: Literal["opening", "picture", "title"]
    metric: str
    window_days: int
    pieces_per_version: int
    version_a: str
    question: str


class WeakFigure(_M):
    """A figure far below the middle value, and the part of that version it speaks about (TR12-03). A reason for one test, never a cause."""

    metric: str
    value: float
    median: float
    of: int
    part: Literal["opening", "picture", "title"]
    part_label: str
    version: int
    version_sha256: str
    words: str | None = Field(description="the title or the first sentence of this version; null: a picture, or not stored")
    file_sha256: str | None
    text: str
    test: WeakTest
    test_text: str
    status: Literal["PROPOSED"]
    applied: Literal[False]


class PiecePerformanceItem(_M):
    job_id: str
    approval_id: str | None
    video_id: str
    title: str | None
    format: str
    language: str | None
    seconds: float | None
    synthetic: bool
    published_at: str
    period_start: str
    period_end: str
    state: Literal["measured", "running", "not_fetched", "private", "withdrawn"]
    state_text: str
    metrics: dict[str, float | None]
    fetched_at: str | None
    age: FigureState | None
    context: list[PieceContext]
    weak: WeakFigure | None = Field(description="null: no figure is weak, too few videos to say so, or a client account is reading")


class FigureDifference(_M):
    """Two groups of videos whose figures differ. A reason for a question, never a cause and never a change."""

    key: str
    format: str
    trait: Literal["time", "day", "length", "language"]
    trait_label: str
    metric: str
    group: str
    others: str
    median_group: float
    median_others: float
    pieces_group: int
    pieces_others: int
    jobs: list[str]
    question: str
    confidence: Literal["firm", "weak"] = Field(description="weak: found among many looks, so chance may have made it; never a cause")
    confidence_text: str


class NextPerson(_M):
    actor_id: str | None = Field(description="null: nobody is named for the channel, or the person is no longer active")
    name: str | None
    text: str


class FigureDefinition(_M):
    """What a figure counts, recorded by a person and approved by another one."""
    label: str
    unit: str
    counts: str
    window: str | None
    source_url: str
    numerator: str | None = None
    denominator: str | None = None
    refresh: str | None = None
    split_by: str | None = None
    permission: str | None = None


class PiecePerformanceView(_M):
    account_id: str
    days: int
    enough: int
    timezone: str
    timezone_set: bool
    synthetic: bool
    waiting: int = Field(description="videos whose days are over and whose figures nobody has fetched")
    pieces: list[PiecePerformanceItem]
    differences: list[FigureDifference]
    next_person: NextPerson | None = Field(description="who has the next step; null: not shown to a client account")
    fetched: int | None = None
    definitions: dict[str, FigureDefinition] = Field(default_factory=dict, description="the figures whose meaning is recorded and approved")


class TrafficSource(_M):
    source: str
    label: str
    views: float | None
    engaged_views: float | None = Field(description="the platform's own figure; never the same as views")
    minutes: float | None
    share: float | None = Field(description="part of the reported views of this video")
    middle_share: float | None = Field(description="middle value of comparable videos; null: too few of them")


class ViewingQuestion(_M):
    source: str
    more: bool
    text: str


class VideoTraffic(_M):
    state: Literal["not_fetched", "not_reported", "reported"]
    fetched_at: str | None
    sources: list[TrafficSource]
    compared_with: int
    missing: int = Field(description="how many comparable videos are missing before a comparison is shown")
    question: ViewingQuestion | None


class RetentionPoint(_M):
    at: float = Field(description="elapsed part of the video, 0 to 1")
    watching: float | None = Field(description="audienceWatchRatio; above 1 when a part is watched again")
    beside_others: float | None = Field(description="relativeRetentionPerformance beside videos of similar length on YouTube")


class VideoRetention(_M):
    state: Literal["not_fetched", "not_reported", "reported"]
    fetched_at: str | None
    points: list[RetentionPoint]


class VideoViewing(_M):
    account_id: str
    job_id: str
    title: str | None
    format: str
    synthetic: bool
    days: int
    period_start: str
    period_end: str
    over: bool
    state_text: str | None
    traffic: VideoTraffic
    retention: VideoRetention


class VideoViewingBody(_M):
    job_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    days: int = 7


class FormatDay(_M):
    day: str
    published: int
    released: int = Field(description="a person holds the work order and may have posted it")
    planned: int
    full: bool
    over: bool = Field(description="more is planned than may go out")


class FormatSettingView(_M):
    account_id: str
    account_name: str
    platform: str
    format: str
    timezone: str
    level: Literal["main", "regular", "occasional"] | None
    weekly_target: int | None
    per_day: int | None = Field(description="how many may go out on one day of the channel; null: no limit of its own")
    version: int
    reason: str | None
    changed_by: str | None
    changed_at: str | None
    days: list[FormatDay]
    published: int
    planned: int


class FormatSettingsView(_M):
    start: str
    end: str
    items: list[FormatSettingView]


class FormatSettingSaved(_M):
    version: int


class FormatSettingBody(_M):
    level: Literal["main", "regular", "occasional"]
    weekly_target: int | None = Field(default=None, ge=0, le=200)
    per_day: int | None = Field(default=None, ge=0, le=100)
    reason: str = Field(min_length=3, max_length=500)
    expected_version: int = Field(ge=0)


class PieceWindowBody(_M):
    days: int = Field(description="days after the publication of each video: 7 or 28")


class YouTubeReachView(_M):
    job_created: bool
    reports: int
    snapshots: list[YouTubeSnapshotView]
    note: str | None = None


class YouTubeCompareRow(_M):
    metric: str
    current: float | None
    previous: float | None
    delta: float | None
    delta_pct: float | None


class YouTubeCompareView(_M):
    account_id: str
    current: bool
    previous: bool
    current_figures: YouTubeFigureStand | None
    previous_figures: YouTubeFigureStand | None
    metrics: list[YouTubeCompareRow]
    synthetic: bool


class YouTubeProposalView(_M):
    kind: str
    metric: str
    evidence: dict[str, Any]
    proposal: str
    status: Literal["PROPOSED"]
    applied: Literal[False]


class YouTubeProposalList(_M):
    account_id: str
    status: Literal["PROPOSED"]
    applied: Literal[False]
    requires_human_approval: Literal[True]
    proposals: list[YouTubeProposalView]
    not_reported: list[str]
    synthetic: bool
    note: str


class YouTubeObservationList(_M):
    items: list[dict[str, Any]]


class UploadPermissionBody(_M):
    """A standing authorization: exact and limited. It counts until it is ended or used up (Mission 47)."""

    format: str = Field(pattern=r"^[a-z_]{3,40}$", description="one of the formats of the channel")
    visibility: Literal["private", "unlisted", "public"]
    per_day: int = Field(ge=1, le=20)
    in_all: int | None = Field(default=None, ge=1, le=5000, description="none: no limit in all, only the one per day")
    expires_at: datetime | None = Field(default=None, description="none: until a person ends it")
    automation_id: str | None = Field(default=None, max_length=64, description="only what this automation makes; none: every ordinary piece of the channel and format")
    reason: str = Field(min_length=3, max_length=500)
    confirmed: bool = Field(description="the person read the sentence of the page (``statement``) and confirms it")


class UploadPermissionView(_M):
    authorization_id: str
    account_id: str
    format: str
    automation_id: str | None
    category: str | None = Field(description="the category of the brand it was given for")
    visibility: str
    per_day: int
    in_all: int | None
    used: int
    state: Literal["active", "used_up", "over", "ended"]
    given_by: str
    reason: str
    created_at: str
    expires_at: str | None
    ended_at: str | None
    ended_by: str | None
    end_reason: str | None


class ApplicationUpload(_M):
    job_id: str
    basis: Literal["GO", "STANDING"]
    canary: bool = Field(description="the single first upload of this place")
    visibility: str
    seen_visibility: str | None = Field(description="as YouTube answered; private although another one was asked: YouTube locked it")
    state: Literal["SENDING", "PUBLISHED", "NOT_SENT"]
    video_id: str | None
    created_at: str
    ended_at: str | None


class UploadsView(_M):
    account_id: str
    platform: str
    formats: list[str] = Field(description="what a standing permission can be given for on this channel")
    visibilities: list[str]
    statement: str = Field(description="what a person confirms who gives a standing permission for this channel")
    policy_version: int = Field(description="0: this channel has no publishing policy yet")
    without_a_person: bool = Field(description="part 4 of the amendment is in force: ordinary pieces need no approval each")
    switched_on: bool
    stage: Literal["closed", "trial", "open"]
    category: str | None = Field(description="the main category of the brand now; a standing permission is given for it")
    missing: list[StillMissing]
    authorizations: list[UploadPermissionView]
    uploads: list[ApplicationUpload]


class PolicyRules(_M):
    """What may go out on a channel. ``None`` or an empty limit means: not limited by this."""

    languages: list[Literal["en", "hi"]] | None = None
    categories: list[str] | None = Field(default=None, max_length=50)
    days: list[int] | None = Field(default=None, max_length=7, description="1 is Monday, 7 is Sunday")
    from_time: str | None = Field(default=None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$", description="on the clock of the channel")
    to_time: str | None = Field(default=None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    min_score: int | None = Field(default=None, ge=0, le=100, description="the lowest score for publication of the quality check")
    needs_logo: bool = Field(default=False, description="only while an approved logo of the brand may be used")
    max_age_days: int | None = Field(default=None, ge=1, le=365, description="how long after its approval a piece may still go out")
    max_attempts: int = Field(default=5, ge=1, le=10)


class PolicyBody(PolicyRules):
    expected_version: int = Field(ge=0)
    reason: str = Field(min_length=3, max_length=500)


class FormatLimit(_M):
    format: str
    per_day: int | None
    weekly_target: int | None


class ChannelPolicy(_M):
    account_id: str
    account_name: str
    brand_id: str
    platform: str
    timezone: str
    version: int
    state: Literal["none", "active", "paused"]
    rules: PolicyRules
    category_names: dict[str, str]
    brand_category: str | None
    reason: str | None
    set_by: str | None
    set_at: str | None
    limits: list[FormatLimit] = Field(description="how much may go out on one day, as set in the content calendar")
    min_gap_minutes: int | None
    quiet_from: str | None
    quiet_to: str | None
    open_corrections: int
    publishes: bool = Field(description="a standing permission can be given on this platform")


class ChannelPolicyList(_M):
    items: list[ChannelPolicy]


class HandOverPiece(_M):
    approval_id: str
    account_id: str
    account_name: str
    title: str
    planned: str | None
    ready: bool
    why: str | None


class HandOverList(_M):
    items: list[HandOverPiece]


class HandOverBody(_M):
    approval_id: str = Field(max_length=64)
    account_id: str = Field(max_length=200)


class YouTubeQuotaView(_M):
    day: str
    project_usage: dict[str, int]
    daily_units: int
    daily_uploads: int
    source: str
    source_url: str
    accessed: str
    scope: Literal["PROJECT_WIDE"] = "PROJECT_WIDE"


def build_publishing_routers(svc: SandboxService) -> list[APIRouter]:
    pub = APIRouter(prefix="/sandbox/v1/publishing")
    yt = APIRouter(prefix="/sandbox/v1/youtube")

    def S(request: Request) -> Any:
        from brain_nexus.publishing.engine.factory import services_of

        return services_of(request.app, svc.db, svc.settings)

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except (EngineError, YouTubeError, ReleaseError, ChannelError) as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    def key(request: Request) -> str:
        k = (request.headers.get("Idempotency-Key") or "").strip()
        if not 8 <= len(k) <= 200:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header (8-200 chars) is required")
        return k

    def acting(p: Principal, tenant_id: str | None, action: str, ref: str | None = None,
               role: str | None = None) -> Principal:
        """Mission 39 lane J: the principal a route acts as. Without ``tenant_id`` (or naming one's own client): the
        caller. A platform administrator naming another client: a derived principal scoped to that client (brand
        None, no accounts narrowing) holding ``platform_admin`` plus at most the one ``role`` this route needs; the
        access is audited first in both chains (operator + client). Anyone else naming another client: refused."""
        if tenant_id is None or tenant_id == p.scope.tenant_id:
            return p
        from brain_nexus.core.clients import ClientStore, is_platform_admin, operator_tenant

        if not is_platform_admin(p):
            raise SandboxError(403, "SCOPE_DENIED", "client is outside the authenticated scope")
        if tenant_id == operator_tenant():
            return p
        with svc.db.scoped(tenant_id) as conn:
            if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "client not found")
            ClientStore(svc.db, svc.settings)._audit_both(conn, p, tenant_id, "platform.publishing_access",
                                                          {"action": action, "ref": ref, "synthetic": True})
        return Principal(actor_id=p.actor_id, human=True, user_id=p.user_id,
                         roles=frozenset({"platform_admin"} | ({role} if role else set())),
                         scope=Scope(tenant_id=tenant_id, brand_id=None, property_id=None))

    def brand_ok(p: Principal, brand_id: str | None) -> str | None:
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        return p.scope.brand_id or brand_id

    # ---- engine ----------------------------------------------------------------------------------------------
    @pub.get("/capabilities", response_model=PublishingCapabilityList)
    def capabilities(request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        from brain_nexus.publishing.platforms import switches

        with svc.db.scoped(p.scope.tenant_id) as conn:
            now = switches.states(conn, p.scope.tenant_id)
        return {"items": S(request).engine.capabilities(),
                "disabled_platforms": sorted(k for k, d in now.items() if d.state != "ENABLED_PLANNING")}

    @pub.get("/format-settings", response_model=FormatSettingsView, dependencies=[Depends(client_scope)])
    def format_settings(request: Request, start: date, end: date, brand_id: str | None = None,
                        authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Targets and limits per channel and format, with what is planned and went out on the days asked for."""
        p = svc.principal(authorization)
        brand = p.scope.brand_id or brand_ok(p, brand_id)
        if not brand:
            raise SandboxError(422, "BRAND_REQUIRED", "brand_id is required for a multi-brand principal")
        return call(FormatSettings(S(request).engine).view, p, brand, start, end)

    @pub.put("/format-settings/{account_id}/{fmt}", response_model=FormatSettingSaved)
    def set_format_settings(account_id: str, fmt: str, body: FormatSettingBody, request: Request,
                            authorization: str | None = Header(default=None)) -> dict[str, int]:
        return {"version": call(FormatSettings(S(request).engine).save, svc.principal(authorization), account_id, fmt, **body.model_dump())}

    @pub.post("/jobs", status_code=201, response_model=PublicationJobView)
    def submit(body: PublicationJobCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        if body.approval_id and "title" not in body.content and body.format in from_approved.FORMATS:
            # Mission 44: YouTube content without words asks for exactly the approved piece; it holds only the decisions
            created, view = call(from_approved.plan, S(request).engine, p, approval_id=body.approval_id,
                                 account_id=body.account_id, idempotency_key=key(request), decisions=body.content,
                                 expect=(body.asset_sha256, body.format), not_before=body.not_before)
            return JSONResponse(status_code=201 if created else 200,
                                content=PublicationJobView.model_validate(view).model_dump(mode="json"))
        created, view = call(S(request).engine.submit, p, idempotency_key=key(request), account_id=body.account_id,
                             asset_sha256=body.asset_sha256, fmt=body.format, content=body.content,
                             content_version=body.content_version, not_before=body.not_before,
                             approval_id=body.approval_id)
        return JSONResponse(status_code=201 if created else 200,
                            content=PublicationJobView.model_validate(view).model_dump(mode="json"))

    def told(p: Principal, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Each job with where it stands in plain words and the piece it belongs to."""
        with svc.db.scoped(p.scope.tenant_id) as conn:
            found = progress.of_jobs(conn, p.scope.tenant_id, [r["job_id"] for r in rows])
            pieces = approval_subjects.content_ids(conn, p.scope.tenant_id, sorted({str(r["approval_id"]) for r in rows if r["approval_id"]}))
        return [{**r, "progress": found.get(str(r["job_id"])), "content_id": pieces.get(str(r["approval_id"]))} for r in rows]

    @pub.get("/jobs", response_model=PublicationJobList)
    def jobs(request: Request, brand_id: str | None = None, account_id: str | None = None,
             state: PublicationState | None = None, limit: int = 100, tenant_id: str | None = None,
             authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = acting(svc.principal(authorization), tenant_id, "jobs.list")
        return {"items": told(p, call(S(request).engine.list, p, brand_id=brand_ok(p, brand_id), account_id=account_id,
                                      state=state, limit=limit))}

    @pub.get("/jobs/{job_id}", response_model=PublicationJobView)
    def job(job_id: str, request: Request, tenant_id: str | None = None,
            authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = acting(svc.principal(authorization), tenant_id, "jobs.get", job_id)
        return told(p, [call(S(request).engine.get, p, job_id)])[0]

    @pub.get("/jobs/{job_id}/history", response_model=PublicationEventList)
    def history(job_id: str, request: Request, tenant_id: str | None = None,
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = acting(svc.principal(authorization), tenant_id, "jobs.history", job_id)
        return {"items": call(S(request).engine.history, p, job_id)}

    @pub.post("/jobs/{job_id}/execute", response_model=PublicationJobView)
    def execute(job_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return call(S(request).engine.execute, p, job_id)

    @pub.post("/jobs/{job_id}/reconcile", response_model=PublicationJobView)
    def reconcile(job_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return call(S(request).engine.reconcile, p, job_id)

    @pub.post("/jobs/{job_id}/hold", response_model=PublicationJobView)
    def mark_unknown(job_id: str, body: PublicationReasonBody, request: Request, authorization: str | None = Header(default=None)):
        """A person says that a running send does not come back: its result is unknown until it is checked."""
        return call(S(request).engine.mark_unknown, svc.principal(authorization), job_id, body.reason)

    @pub.post("/jobs/{job_id}/resolve", response_model=PublicationJobView)
    def resolve(job_id: str, body: PublicationResolveBody, request: Request,
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        ref = call(reference, S(request), p, job_id, body.platform_ref) if body.published and body.platform_ref else body.platform_ref
        return call(S(request).engine.resolve, p, job_id, published=body.published, platform_ref=ref,
                    reason=body.reason)

    @pub.post("/jobs/{job_id}/cancel", response_model=PublicationJobView)
    def cancel(job_id: str, body: PublicationReasonBody, request: Request, tenant_id: str | None = None,
               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        # a platform admin may cancel (removes authority only); the derived principal holds just enough to cancel
        p = acting(svc.principal(authorization), tenant_id, "jobs.cancel", job_id, role="publisher")
        return call(S(request).engine.cancel, p, job_id, body.reason)

    @pub.get("/website-contract", response_model=WebsiteContractView)
    def website_contract(request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Mission 45 (G46-09): what is agreed with a website builder, and what is missing before a real website is reached."""
        call(S(request).engine._internal, svc.principal(authorization))
        return website.about()

    @pub.post("/jobs/{job_id}/take-back", response_model=PageTakenBack)
    def take_back(job_id: str, body: PublicationReasonBody, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Mission 45 (G46-09): the version from before stands on the website again. The website is switched off, so this is refused here."""
        return call(website.take_back, S(request).engine, svc.principal(authorization), job_id, body.reason)

    @pub.post("/jobs/{job_id}/reschedule", response_model=PublicationJobView)
    def reschedule(job_id: str, body: PublicationMoveBody, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Mission 45: another time for a publication that is not sent. One with a calendar entry moves with its entry."""
        p = svc.principal(authorization)
        eng = S(request).engine
        cur = call(eng.get, p, job_id)
        with svc.db.scoped(p.scope.tenant_id, cur["brand_id"]) as conn:
            if progress.entry_of_job(conn, p.scope.tenant_id, cur["brand_id"], cur["job_id"]) is not None:
                raise SandboxError(409, "MOVE_IN_CALENDAR", "this piece has an entry in the calendar: move the entry, the publication follows")
        return told(p, [call(eng.move, p, job_id, body.not_before)])[0]

    @pub.post("/jobs/{job_id}/start", response_model=PublicationStartView)
    def start(job_id: str, request: Request, authorization: str | None = Header(default=None)):
        """Mission 39 lane J: preflight + approval decision, then PublicationWorkflow on Temporal (publisher queue)."""
        import hashlib

        from brain_nexus.publishing.engine.dispatch import start_publication

        p = svc.principal(authorization)
        k = key(request)
        body_hash = hashlib.sha256(f"start|{job_id}".encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, "publication_start", k):
            prior = svc._check_idem(p, "publication_start", k, body_hash)  # same key + other job -> 409
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            out = PublicationStartView.model_validate(call(start_publication, S(request), p, job_id)).model_dump(
                mode="json")
            code = 202 if out["status"] in ("STARTED", "PENDING_WORKER") else 200
            if out["status"] != "HELD":  # a HELD preflight is re-evaluable: the same key may be retried later
                svc._save_idem(p, "publication_start", k, body_hash, code, out)
            return JSONResponse(status_code=code, content=out)

    # ---- youtube: from an approved piece to its job (Mission 45) -----------------------------------------------
    def decided(b: YouTubeDecisions) -> dict[str, Any]:
        return b.model_dump(exclude={"approval_id", "account_id", "not_before", "content_sha256"}, exclude_none=True)

    @yt.get("/pieces/{approval_id}/choices", response_model=YouTubeChoices)
    def piece_choices(approval_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(from_approved.choices, S(request).engine, svc.principal(authorization), approval_id)

    @yt.post("/jobs/preview", response_model=YouTubePreview)
    def preview(body: YouTubeDecisions, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(from_approved.preview, S(request).engine, svc.principal(authorization), approval_id=body.approval_id,
                    account_id=body.account_id, decisions=decided(body), not_before=body.not_before)

    @yt.post("/jobs/from-approval", status_code=201, response_model=PublicationJobView)
    def from_approval(body: YouTubePlanBody, request: Request, authorization: str | None = Header(default=None)):
        created, view = call(from_approved.plan, S(request).engine, svc.principal(authorization), approval_id=body.approval_id,
                             account_id=body.account_id, idempotency_key=key(request), decisions=decided(body),
                             not_before=body.not_before, seen=body.content_sha256)
        return JSONResponse(status_code=201 if created else 200,
                            content=PublicationJobView.model_validate(view).model_dump(mode="json"))

    @yt.get("/jobs/{job_id}/package", response_model=YouTubePackage)
    def package(job_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        pack, job = call(S(request).release.package, svc.principal(authorization), job_id)
        if job["platform"] != "youtube":
            raise SandboxError(409, "NOT_A_YOUTUBE_JOB", "this publication job is not a YouTube job")
        return pack

    @yt.get("/jobs/{job_id}/package/download", response_class=Response)
    def package_zip(job_id: str, request: Request, authorization: str | None = Header(default=None)) -> Response:
        return zipped(S(request), svc.principal(authorization), job_id, "youtube", yt_package.archive, call)

    release_routes(yt, svc, S, call)

    # ---- what goes out by itself: policy, permission, hand-over (Mission 47) -----------------------------------
    @pub.get("/channels/{account_id}/uploads", response_model=UploadsView)
    def uploads(account_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).live.overview, svc.principal(authorization), account_id)

    @pub.post("/channels/{account_id}/permissions", status_code=201, response_model=UploadPermissionView)
    def give_permission(account_id: str, body: UploadPermissionBody, request: Request,
                        authorization: str | None = Header(default=None)) -> dict[str, Any]:
        b = body.model_dump()
        return call(S(request).live.authorize, svc.principal(authorization), account_id, fmt=b.pop("format"), **b)

    @pub.post("/permissions/{authorization_id}/end", response_model=UploadPermissionView)
    def end_permission(authorization_id: str, body: PublicationReasonBody, request: Request,
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).live.end, svc.principal(authorization), authorization_id, body.reason)

    @pub.get("/policies", response_model=ChannelPolicyList)
    def policies(request: Request, brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return {"items": call(Policies(S(request).release).view, svc.principal(authorization), brand_id)}

    @pub.put("/policies/{account_id}", response_model=ChannelPolicy)
    def save_policy(account_id: str, body: PolicyBody, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        b = body.model_dump()
        return call(Policies(S(request).release).save, svc.principal(authorization), account_id, b, reason=b.pop("reason"),
                    expected_version=b.pop("expected_version"))

    @pub.post("/policies/{account_id}/stop", response_model=ChannelPolicy)
    def stop_channel(account_id: str, body: PublicationReasonBody, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(Policies(S(request).release).pause, svc.principal(authorization), account_id, body.reason)

    @pub.get("/hand-overs", response_model=HandOverList)
    def hand_overs(request: Request, brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return {"items": call(S(request).release.waiting, svc.principal(authorization), brand_id)}

    @pub.post("/hand-overs", status_code=201, response_model=ReleaseView)
    def hand_over(body: HandOverBody, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(S(request).release.hand_over, svc.principal(authorization), **body.model_dump())

    # ---- youtube ---------------------------------------------------------------------------------------------
    @yt.get("/readiness", response_model=YouTubeReadinessView)
    def readiness(request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        platform_only(svc.principal(authorization), "the Google project of the platform is managed by the platform team")
        s = S(request)
        return s.config.readiness() | {"transport": s.youtube.transport.name}

    @yt.get("/quota", response_model=YouTubeQuotaView)
    def quota_view(request: Request, day: date | None = None,
                   authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = platform_only(svc.principal(authorization), "the Google project of the platform is managed by the platform team")
        s = S(request)
        d = day.isoformat() if day else quota_day(datetime.now().astimezone())
        with svc.db.scoped(p.scope.tenant_id) as conn:
            u = quota.usage(conn, d)
        return {"day": d, "project_usage": u, "daily_units": s.config.daily_units,
                "daily_uploads": s.config.daily_uploads, "source": s.config.quota_source,
                "source_url": quota.SOURCE_URL, "accessed": quota.ACCESSED}

    @yt.get("/connections", response_model=YouTubeConnectionList)
    def connections(request: Request, brand_id: str | None = None, tenant_id: str | None = None,
                    authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = acting(svc.principal(authorization), tenant_id, "youtube.connections")
        return {"items": call(S(request).youtube.list, p, brand_ok(p, brand_id))}

    @yt.post("/accounts/{account_id}/oauth/start", status_code=201, response_model=YouTubeOAuthStartView)
    def oauth_start(account_id: str, body: YouTubeOAuthStartBody, request: Request, tenant_id: str | None = None,
                    authorization: str | None = Header(default=None)) -> dict[str, Any]:
        # Mission 47: also a Super Admin starts it for a client; whoever then signs in at Google must be the owner or a manager of the channel
        p = acting(svc.principal(authorization), tenant_id, "youtube.connect", account_id, role="tenant_admin")
        return call(S(request).youtube.start, p, account_id, redirect_uri=body.redirect_uri, scopes=body.scopes)

    @yt.post("/oauth/callback", response_model=YouTubeConnectionView)
    def oauth_callback(body: YouTubeOAuthCallbackBody, request: Request, tenant_id: str | None = None,
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = acting(svc.principal(authorization), tenant_id, "youtube.connected", role="tenant_admin")
        return call(S(request).youtube.callback, p, state=body.state, code=body.code, error=body.error,
                    redirect_uri=body.redirect_uri)

    @yt.post("/oauth/mock-consent", response_model=YouTubeMockConsentView)
    def mock_consent(body: YouTubeMockConsentBody, request: Request, tenant_id: str | None = None,
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = acting(svc.principal(authorization), tenant_id, "youtube.practice_consent", role="tenant_admin")
        return call(S(request).youtube.mock_consent, p, body.state)

    @yt.get("/accounts/{account_id}/health", response_model=YouTubeHealthView)
    def health(account_id: str, request: Request, tenant_id: str | None = None,
               authorization: str | None = Header(default=None)):
        p = acting(svc.principal(authorization), tenant_id, "youtube.health", account_id)
        return call(S(request).youtube.health, p, account_id)

    @yt.post("/accounts/{account_id}/refresh", response_model=YouTubeHealthView)
    def refresh(account_id: str, request: Request, tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        p = acting(svc.principal(authorization), tenant_id, "youtube.refresh", account_id, role="tenant_admin")
        s = S(request)
        call(s.youtube.managed, p, account_id)
        try:
            s.youtube.access_token(p.scope.tenant_id, account_id, force_refresh=True)  # token discarded here
        except YouTubeError as e:
            if e.code != "ACCOUNT_NEEDS_REAUTH":
                raise SandboxError(e.status, e.code, e.message) from None
        return call(s.youtube.health, p, account_id)

    @yt.post("/accounts/{account_id}/revoke", response_model=YouTubeConnectionView)
    def revoke(account_id: str, body: PublicationReasonBody, request: Request, tenant_id: str | None = None,
               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        # a platform admin may revoke a channel connection (removes authority only; schedules pause)
        p = acting(svc.principal(authorization), tenant_id, "youtube.revoke", account_id, role="tenant_admin")
        return call(S(request).youtube.revoke, p, account_id, body.reason)

    def _analyst(p: Principal) -> None:
        if not p.roles & {"publisher", "brand_editor"}:
            raise SandboxError(403, "FORBIDDEN", "one of the roles ['brand_editor', 'publisher'] is required")

    @yt.post("/accounts/{account_id}/analytics/ingest", status_code=201, response_model=YouTubeSnapshotView)
    def analytics_ingest(account_id: str, body: YouTubeAnalyticsIngestBody, request: Request,
                         authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        _analyst(p)
        created, view = call(S(request).youtube_analytics.ingest, p, account_id, start=body.start, end=body.end,
                             video_id=body.video_id)
        return JSONResponse(status_code=201 if created else 200,
                            content=YouTubeSnapshotView.model_validate(view).model_dump(mode="json"))

    @yt.post("/accounts/{account_id}/analytics/reach", response_model=YouTubeReachView)
    def analytics_reach(account_id: str, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        _analyst(p)
        return call(S(request).youtube_analytics.ingest_reach, p, account_id)

    @yt.get("/accounts/{account_id}/analytics/snapshots", response_model=YouTubeSnapshotList)
    def analytics_snapshots(account_id: str, request: Request, limit: int = 200, as_of: datetime | None = None,
                            authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return {"items": call(S(request).youtube_analytics.snapshots, p, account_id, limit, as_of)}

    @yt.get("/accounts/{account_id}/analytics/compare", response_model=YouTubeCompareView)
    def analytics_compare(account_id: str, current_start: date, current_end: date, previous_start: date,
                          previous_end: date, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        return call(S(request).youtube_analytics.compare, p, account_id, (current_start, current_end),
                    (previous_start, previous_end))

    @yt.get("/accounts/{account_id}/analytics/proposals", response_model=YouTubeProposalList)
    def analytics_proposals(account_id: str, current_start: date, current_end: date, previous_start: date,
                            previous_end: date, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        return call(S(request).youtube_analytics.proposals, p, account_id, (current_start, current_end),
                    (previous_start, previous_end))

    @yt.get("/accounts/{account_id}/analytics/pieces", response_model=PiecePerformanceView)
    def analytics_pieces(account_id: str, request: Request, days: int = 7, authorization: str | None = Header(default=None)):
        """Every published video over the same number of days after its publication, beside comparable ones."""
        p = svc.principal(authorization)
        return call(PiecePerformance(S(request).youtube_analytics).view, p, account_id, days)

    @yt.post("/accounts/{account_id}/analytics/pieces", response_model=PiecePerformanceView)
    def analytics_pieces_fetch(account_id: str, body: PieceWindowBody, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        _analyst(p)
        return call(PiecePerformance(S(request).youtube_analytics).fetch, p, account_id, body.days)

    @yt.get("/accounts/{account_id}/analytics/viewing", response_model=VideoViewing)
    def analytics_viewing(account_id: str, job_id: str, request: Request, days: int = 7, authorization: str | None = Header(default=None)):
        """Where the viewers of one video came from and how far they watched, as far as the platform said it."""
        p = svc.principal(authorization)
        return call(Viewing(S(request).youtube_analytics).view, p, account_id, job_id, days)

    @yt.post("/accounts/{account_id}/analytics/viewing", response_model=VideoViewing)
    def analytics_viewing_fetch(account_id: str, body: VideoViewingBody, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        _analyst(p)
        return call(Viewing(S(request).youtube_analytics).fetch, p, account_id, body.job_id, body.days)

    @yt.get("/accounts/{account_id}/analytics/w16-observations", response_model=YouTubeObservationList)
    def analytics_w16(account_id: str, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        return {"items": call(S(request).youtube_analytics.w16_observations, p, account_id)}

    return [pub, yt, *channel_routers(svc, S, call, acting, key, brand_ok, PublicationJobView)]


__all__ = ["build_publishing_routers"]
