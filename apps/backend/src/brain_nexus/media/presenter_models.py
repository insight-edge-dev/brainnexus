"""Typed API models for presenter video jobs (home lane B, 2026-12-21; sandbox, pre-T00)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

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
    cancel_requested_at: str | None = None
    last_signal: str | None = None
    status_reads: int
    synthetic: bool
    created_at: str
    updated_at: str
    completed_at: str | None = None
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
    created_at: str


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
    heygen_registry_decision: str | None = None
    heygen_rate_configured: bool
    consents: list[ConsentEntry]
    consent_registry: Literal["ABSENT", "LOADED", "INVALID"]
    renderer_available: bool
    blockers: list[str]
    publish: Literal["BLOCKED"] = "BLOCKED"
    synthetic: Literal[True] = True


__all__ = ["PresenterJob", "PresenterJobEvent", "PresenterJobList", "PresenterJobDetail", "PresenterCancelResponse",
           "PresenterReconcileResponse", "PresenterReadiness", "ConsentEntry", "JobState"]
