"""Typed API models for the presenter timeline + script->presenter orchestration (Mission 37 lane A3/I; sandbox)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

_SHA = r"^[0-9a-f]{64}$"


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- requests -------------------------------------------------------------------------------------------------------
class ValidatedChunk(_In):
    index: int = Field(ge=0, le=7)
    sha256: str = Field(pattern=_SHA)
    chars: int = Field(ge=1, le=5000)
    text: str | None = Field(default=None, min_length=1, max_length=5000)


class TimelineSegmentIn(_In):
    index: int = Field(ge=0, le=7)
    chunk_sha256: str = Field(pattern=_SHA)
    job_id: str = Field(min_length=1, max_length=64)


class PresenterTimelineBody(_In):
    brand_id: str | None = None
    workflow_id: Literal["W08", "W09"] = "W08"
    run_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    chunks: list[ValidatedChunk] = Field(min_length=1, max_length=8)
    segments: list[TimelineSegmentIn] = Field(min_length=1, max_length=16)
    burn_in: bool = False


class PresenterOrchestrateBody(_In):
    brand_id: str | None = None
    workflow_id: Literal["W08", "W09"] = "W08"
    run_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    task_prefix: str = Field(default="orch", pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,40}$")
    script_sha256: str = Field(pattern=_SHA)
    expected_script_sha256: str | None = Field(default=None, pattern=_SHA)
    chunks: list[ValidatedChunk] = Field(min_length=1, max_length=8)
    provider_id: str = Field(default="mock", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    avatar_id: str = Field(default="mock-avatar", pattern=r"^[A-Za-z0-9_-]{1,128}$")
    voice_id: str = Field(default="mock-voice", pattern=r"^[A-Za-z0-9_-]{1,128}$")
    retry_failed: bool = False
    assemble: bool = True
    burn_in: bool = False
    dry_run: bool = False


class ProductionPresenterVideoBody(_In):
    """``POST /sandbox/v1/production/runs/{run_id}/presenter-video``: the chunks come from the run record only."""

    provider_id: str = Field(default="mock", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    avatar_id: str = Field(default="mock-avatar", pattern=r"^[A-Za-z0-9_-]{1,128}$")
    voice_id: str = Field(default="mock-voice", pattern=r"^[A-Za-z0-9_-]{1,128}$")
    expected_script_sha256: str | None = Field(default=None, pattern=_SHA)
    retry_failed: bool = False
    assemble: bool = True
    burn_in: bool = False


# ---- responses ------------------------------------------------------------------------------------------------------
class TimelineSegmentOut(_Out):
    index: int
    job_id: str
    provider_id: str
    provider_video_id: str | None = None
    chunk_sha256: str
    chunk_chars: int
    clip_sha256: str
    captions_sha256: str | None = None
    caption_source: Literal["provider", "mock_captions", "derived_from_script", "none"]
    cues: int
    offset_ms: int
    duration_ms: int
    clip_duration_ms: int
    width: int
    height: int
    fps: float | None = None
    synthetic: bool


class PresenterTimelineResult(_Out):
    """One assembled presenter timeline (or why not). ``assets`` (video, srt, vtt, manifest) exist only when
    RENDERED: an output that fails validation is never stored."""

    workflow_id: str
    run_id: str | None = None
    status: Literal["RENDERED", "FAILED", "RENDERER_UNAVAILABLE"]
    reason: str
    segments: list[TimelineSegmentOut]
    assets: dict[str, dict[str, Any]]
    checks: dict[str, Any] | None = None
    video_sha256: str | None = None
    manifest_sha256: str | None = None
    segments_sha256: str | None = None
    synthetic: bool
    publish: Literal["BLOCKED"]
    approval_effect: Literal["NONE"]


class OrchestrationSegment(_Out):
    index: int
    chunk_sha256: str
    chars: int
    task_id: str
    prior_state: str | None = None
    action: Literal["SUBMITTED", "REUSED", "RETRIED", "RECLAIMED", "RECONCILE_BY_ID", "FAILED_RETRY_NOT_REQUESTED",
                    "NOT_ATTEMPTED", "STATUS_ONLY"]
    duplicate_reason: str | None = None
    job_id: str | None = None
    state: str
    attempt: int | None = None
    clip_sha256: str | None = None
    captions_sha256: str | None = None
    duration_ms: int | None = None
    failure_code: str | None = None
    hold_reason: str | None = None
    synthetic: bool
    next_step: str


class ChunkView(_Out):
    index: int
    sha256: str
    chars: int


class PresenterOrchestrationResult(_Out):
    workflow_id: str
    provider_id: str
    run_id: str | None = None
    script_sha256: str | None = None
    chunks: list[ChunkView]
    status: Literal["ASSEMBLED", "INCOMPLETE", "SEGMENTS_COMPLETE", "ASSEMBLY_FAILED", "ASSEMBLY_RENDERER_UNAVAILABLE"]
    reason: str | None = None
    segments: list[OrchestrationSegment]
    reconciliation: dict[str, Any] | None = None
    timeline: PresenterTimelineResult | None = None
    completed_segments: int
    total_segments: int
    dry_run: bool
    resubmitted_in_flight: Literal[0]
    synthetic: bool
    publish: Literal["BLOCKED"]
    approval_effect: Literal["NONE"]
    script_source: Literal["caller_chunks", "production_run_gate"] = "caller_chunks"


__all__ = ["OrchestrationSegment", "PresenterOrchestrateBody", "PresenterOrchestrationResult",
           "PresenterTimelineBody", "ProductionPresenterVideoBody", "PresenterTimelineResult", "TimelineSegmentIn", "TimelineSegmentOut",
           "ValidatedChunk"]
