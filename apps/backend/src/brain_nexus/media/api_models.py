"""Typed response models for ``/sandbox/v1/creative`` (Batch 7 lane C). Shapes equal the Batch 6 responses exactly
(no field added or removed on existing routes); new render routes return ``render.pipelines.RenderBundle``."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from brain_nexus.agents.central_brain.youtube_profiles import ProposedYouTubeCreativeProfile
from brain_nexus.media.render.pipelines import RenderBundle
from brain_nexus.media.rights import RightsDecision
from brain_nexus.media.store import StoredAsset
from brain_nexus.media.subtitles import Cue
from brain_nexus.media.timeline import Storyboard
from brain_nexus.media.validation import ValidationReport


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreativeProfilesResponse(_Out):
    items: list[ProposedYouTubeCreativeProfile]
    approved_count: int
    status: Literal["PROPOSED"]
    synthetic: bool


class SubtitlesResponse(_Out):
    cues: list[Cue]
    srt: str
    vtt: str
    errors: list[str]
    speech_recognized: Literal[False]
    machine_translated: Literal[False]
    synthetic: Literal[True]


class SubtitleCheckResponse(_Out):
    cues: int
    errors: list[str]
    valid: bool
    synthetic: Literal[True]


class CompositionResponse(_Out):
    manifest: dict[str, Any]
    pacing: dict[str, Any]
    preview_svg: str
    rendered: dict[str, bool]
    synthetic: Literal[True]


class TransformResponse(_Out):
    storyboard: Storyboard
    notes: list[str]
    profile_id: str
    profile_status: Literal["PROPOSED"]
    synthetic: Literal[True]


class RightsCheckResponse(_Out):
    items: list[RightsDecision]
    all_publishable: bool
    synthetic: Literal[True]


class PreparedRequestView(_Out):
    operation: str
    provider_id: str
    idempotency_key: str
    options: dict[str, Any]
    max_output_units: int | None
    untrusted_input: Literal[True]


class TaskPrepareResponse(_Out):
    task_id: str
    status: Literal["PREPARED", "HELD"]
    reason: str
    spec_sha256: str | None
    generation: str
    sent: Literal[False]
    request: PreparedRequestView | None
    synthetic: Literal[True]


class UploadedAssetResponse(StoredAsset):
    rights: RightsDecision


class AssetListResponse(_Out):
    items: list[StoredAsset]
    synthetic: Literal[True]


class AssetValidateResponse(_Out):
    asset_sha256: str
    report: ValidationReport
    synthetic: Literal[True]


class RendererStatusResponse(_Out):
    ffmpeg_available: bool
    image_renderer: Literal["pillow"]
    video_renderer: Literal["ffmpeg", "RENDERER_UNAVAILABLE"]
    ffmpeg_license: str
    font_license: str
    layout_id: str
    layout_brand_approved: Literal[False]
    real_generation: Literal["DISABLED_REAL_MOCK_ONLY"]
    synthetic: Literal[True]


__all__ = ["AssetListResponse", "AssetValidateResponse", "CompositionResponse", "CreativeProfilesResponse",
           "PreparedRequestView", "RenderBundle", "RendererStatusResponse", "RightsCheckResponse",
           "SubtitleCheckResponse", "SubtitlesResponse", "TaskPrepareResponse", "TransformResponse",
           "UploadedAssetResponse"]
