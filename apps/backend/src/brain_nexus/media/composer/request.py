"""Typed production request (Mission 39 lane F; sandbox, pre-T00). Light module: the media job layer validates
``production_render`` parameters with it (API side and again on the media worker)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.media.composer.storyboard import ProductionScript

_SHA = r"^[0-9a-f]{64}$"
_REF = r"^[A-Za-z0-9][A-Za-z0-9._:/#=-]{1,200}$"
PresenterRoute = Literal["external_audio_lipsync", "provider_tts", "assembly"]


class NarrationRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    section_index: int = Field(ge=0, le=59)
    asset_sha256: str = Field(pattern=_SHA)
    provider_id: str = Field(default="mock", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    voice_id: str | None = Field(default=None, max_length=128)
    consent_ref: str | None = Field(default=None, pattern=_REF)


class PresenterRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    section_index: int = Field(ge=0, le=59)
    asset_sha256: str = Field(pattern=_SHA)
    provider_id: str = Field(default="mock", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    avatar_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    video_job_id: str | None = Field(default=None, max_length=64)


class SceneMediaRef(BaseModel):
    """Mission 44: a stored picture (PNG/JPEG) or silent clip (MP4) behind a section that has no presenter and no chart."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    section_index: int = Field(ge=0, le=59)
    asset_sha256: str = Field(pattern=_SHA)
    provider_id: str = Field(default="mock", pattern=r"^[a-z][a-z0-9_-]{0,63}$")


class ProductionRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    format: str = Field(min_length=3, max_length=40)
    script: ProductionScript
    template_id: str | None = Field(default=None, max_length=64)
    narration: tuple[NarrationRef, ...] = Field(default=(), max_length=60)
    presenter_clips: tuple[PresenterRef, ...] = Field(default=(), max_length=16)
    scene_media: tuple[SceneMediaRef, ...] = Field(default=(), max_length=30)
    presenter_route: PresenterRoute = "assembly"
    music: Literal["none", "synthetic_bed"] = "none"
    scale: int = Field(default=1, ge=1, le=16)  # render at 1/scale of the profile frame (previews / tests)
    fps: int | None = Field(default=None, ge=1, le=60)
    burn_in: bool = False
    preview_package: bool = True


__all__ = ["NarrationRef", "PresenterRef", "PresenterRoute", "ProductionRequest", "SceneMediaRef"]
