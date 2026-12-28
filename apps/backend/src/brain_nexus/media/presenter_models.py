"""Typed API models for presenter video jobs (home lane B, 2026-12-21; sandbox, pre-T00)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from brain_nexus.core.contracts import AnswerTimestamp

JobState = Literal["PREPARED", "SUBMITTED", "PROCESSING", "COMPLETED", "FAILED", "CANCELLED", "UNCERTAIN", "REFUSED",
                   "HELD"]


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PresenterJob(_Out):
    """One durable presenter render (``video_jobs``). Paths exist only for stored hashes (never invented)."""

    job_id: str
    state: JobState
    provider_id: str
    provider_video_id: str | None = None
    attempt: int
    task_id: str
    workflow_id: str | None = None
    run_id: str | None = None
    bound_seconds: int
    cost_bound_microcredits: int | None = None
    gateway_reason: str | None = None
    failure_code: str | None = None
    hold_reason: str | None = None
    asset_sha256: str | None = None
    thumbnail_sha256: str | None = None
    captions_sha256: str | None = None
    duration_ms: int | None = None
    warnings: list[str]
    rights_status: Literal["UNKNOWN"]
    publish_status: Literal["BLOCKED"]
    cancel_requested_at: AnswerTimestamp | None = None
    last_signal: str | None = None
    status_reads: int
    synthetic: bool
    created_at: AnswerTimestamp
    updated_at: AnswerTimestamp
    completed_at: AnswerTimestamp | None = None
    consent_expires_on: str | None = None
    avatar_id: str
    voice_id: str
    script_chars: int
    preview_path: str | None = None
    download_path: str | None = None
    thumbnail_path: str | None = None
    captions_path: str | None = None


class PresenterJobEvent(_Out):
    seq: int
    from_state: str | None = None
    to_state: str
    cause: str
    actor_id: str
    created_at: AnswerTimestamp


class PresenterJobList(_Out):
    items: list[PresenterJob]
    publish: Literal["BLOCKED"] = "BLOCKED"


class PresenterJobDetail(_Out):
    job: PresenterJob
    events: list[PresenterJobEvent]
    publish: Literal["BLOCKED"] = "BLOCKED"


class PresenterCancelResponse(_Out):
    job: PresenterJob
    effect: Literal["CANCELLED_NOT_SENT", "CANCEL_REQUESTED_PROVIDER_MAY_STILL_BILL"]
    billing: Literal["NONE", "RECONCILE"]


class PresenterReconcileResponse(_Out):
    items: list[dict[str, Any]]
    count: int
    resubmitted: Literal[0]
    provider_reads: Literal["DISABLED", "ENABLED"]


class ConsentEntry(_Out):
    avatar_id: str
    subject: str
    voice_ids: list[str]
    allowed_uses: list[str]
    expires_on: str
    in_force: bool
    covers_brand: bool


class PresenterReadiness(_Out):
    """What the Studio panel needs to show readiness honestly (no secret, no key presence, no price guess)."""

    providers: list[str]
    real_execution_enabled: bool
    service_decision: str | None = None
    rate_configured: bool
    consents: list[ConsentEntry]
    consent_registry: Literal["ABSENT", "LOADED", "INVALID"]
    renderer_available: bool
    blockers: list[str]
    publish: Literal["BLOCKED"] = "BLOCKED"
    synthetic: Literal[True] = True


# ---- catalog + estimate (home lane B, activation readiness) ------------------------------------------------------
class CatalogConsent(_Out):
    status: Literal["IN_FORCE", "MISSING", "EXPIRED", "BRAND_NOT_COVERED", "USE_NOT_COVERED", "RECORDER_INVALID",
                    "NOT_REQUIRED_MOCK"]
    reason: str | None = None
    allowed_uses: list[str]
    voice_ids: list[str]
    expires_on: str | None = None


class CatalogAvatar(_Out):
    avatar_id: str
    name: str
    avatar_type: str | None = None
    gender: str | None = None
    default_voice_id: str | None = None
    supported_api_engines: list[str]
    preferred_orientation: str | None = None
    status: str | None = None
    group_id: str | None = None
    tags: list[str] = []
    preview_image_url: str | None = None
    preview_video_url: str | None = None
    consent: CatalogConsent
    selectable: bool
    approved_voice_ids: list[str]
    blocked_reason: str | None = None


class CatalogVoice(_Out):
    voice_id: str
    name: str
    language: str | None = None
    gender: str | None = None
    mode: str | None = None
    status: str | None = None
    locale: str | None = None


class CatalogWallet(_Out):
    billing_type: str | None = None
    remaining_balance: float | None = None
    currency: str | None = None
    plan: str | None = None


class PresenterCatalog(_Out):
    """Avatar/voice selection: the human-cached HeyGen catalog (CACHED), nothing (UNAVAILABLE / INVALID) or the
    labelled synthetic mock catalog (MOCK). Never fetched by the backend; selectable only with matching consent."""

    source: Literal["heygen", "presenter", "mock"]
    state: Literal["CACHED", "UNAVAILABLE", "INVALID", "MOCK"]
    synthetic: bool
    use: str
    avatars: list[CatalogAvatar]
    voices: list[CatalogVoice]
    wallet: CatalogWallet | None = None
    fetched: dict[str, str | None] | None = None  # when each list was read; no name in "_at", for it is not one time
    note: str
    publish: Literal["BLOCKED"] = "BLOCKED"


class EstimateClip(_Out):
    index: int
    chars: int
    bound_seconds: int
    cost_bound_microcredits: int | None = None


class SpendLimitView(_Out):
    state: Literal["APPROVED", "NONE"]
    per_request_max_microcredits: int | None = None
    per_run_max_microcredits: int | None = None
    daily_max_microcredits: int | None = None
    max_microcredits: int | None = None


class PresenterEstimate(_Out):
    """Worst-case cost BEFORE submission: per clip and per generated video (sum of its clips). Null = unknown."""

    provider_id: str
    clips: list[EstimateClip]
    chunk_limit_chars: int
    per_clip_max_microcredits: int | None = None
    per_video_microcredits: int | None = None
    rate_source: str | None = None
    cost_note: str
    usd_per_video_bound: float | None = None
    spend_limits: SpendLimitView
    within_limits: bool | None = None
    blockers: list[str]
    sent: Literal[False] = False
    synthetic: bool


__all__ = ["PresenterJob", "PresenterJobEvent", "PresenterJobList", "PresenterJobDetail", "PresenterCancelResponse",
           "PresenterReconcileResponse", "PresenterReadiness", "ConsentEntry", "JobState",
           "PresenterCatalog", "CatalogAvatar", "CatalogVoice", "CatalogConsent", "CatalogWallet",
           "PresenterEstimate", "EstimateClip", "SpendLimitView"]
