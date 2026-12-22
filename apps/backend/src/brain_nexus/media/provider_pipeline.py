"""Configurable production provider pipeline: OpenAI -> ElevenLabs -> HeyGen (Mission 39 lane E, sandbox, pre-T00).

Which provider does which production step is configuration, resolved deterministically per brand and automation
(precedence: automation > brand > default). It never authorizes anything: every request still goes through the single
provider gateway with its own gates, and a production run in ``mock`` mode always uses the mock provider.

* ``text`` (research / script / creative direction / images): ``openai`` | ``mock`` (existing stages).
* ``narration``: ``elevenlabs`` | ``openai`` | ``mock`` | ``none``; ``voices`` = per-language voice overrides.
* ``presenter``: ``heygen`` | ``mock`` | ``none``.
* ``presenter_audio`` (how the presenter gets its voice):
  - ``provider_tts``: HeyGen speaks the script with a HeyGen voice (existing route);
  - ``external_audio_lipsync``: the narration audio (ElevenLabs) is uploaded and passed as ``audio_asset_id`` to
    ``POST /v3/videos`` (documented in the v3 create-video reference + audio-to-video guide, AI-read 2026-12-22; HeyGen
    lip-syncs the avatar to the supplied audio). MOCK ONLY until owner verification;
  - ``assembly``: independent narration + FFmpeg assembly over presenter or scene visuals (NO lip-sync claimed).
  ``external_audio_lipsync`` is allowed only with ``narration == "elevenlabs"`` and ``presenter == "heygen"`` (or mock).

Registry: git-ignored ``.local/provider_pipelines.json`` (``BN_PROVIDER_PIPELINES``); template
``apps/backend/config/provider_pipelines.example.json``. Absent => the default (``openai`` narration, as before).
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Narration = Literal["elevenlabs", "openai", "mock", "none"]
Presenter = Literal["heygen", "mock", "none"]
PresenterAudio = Literal["provider_tts", "external_audio_lipsync", "assembly"]
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class PipelineOverride(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: Literal["openai", "mock"] | None = None
    narration: Narration | None = None
    presenter: Presenter | None = None
    presenter_audio: PresenterAudio | None = None
    voices: dict[str, str] = Field(default_factory=dict)   # two-letter language -> voice id


class ProviderPipeline(BaseModel):
    """The resolved selection for one (brand, automation)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: Literal["openai", "mock"] = "openai"
    narration: Narration = "openai"
    presenter: Presenter = "heygen"
    presenter_audio: PresenterAudio = "provider_tts"
    voices: dict[str, str] = Field(default_factory=dict)
    source: tuple[str, ...] = ("default",)

    @model_validator(mode="after")
    def _coherent(self) -> "ProviderPipeline":
        if self.presenter_audio == "external_audio_lipsync" and not (
                self.narration in ("elevenlabs", "mock") and self.presenter in ("heygen", "mock")):
            raise ValueError("external_audio_lipsync needs elevenlabs (or mock) narration and a heygen presenter")
        for k, v in self.voices.items():
            if not re.fullmatch(r"[a-z]{2}", k) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", v):
                raise ValueError("voices: two-letter language code -> voice id")
        return self

    def for_mode(self, mode: str) -> "ProviderPipeline":
        """``mock`` runs never select a paid provider, whatever the configuration says."""
        if mode == "real":
            return self
        return self.model_copy(update={
            "text": "mock", "narration": "none" if self.narration == "none" else "mock",
            "presenter": "none" if self.presenter == "none" else "mock"})

    def lip_sync(self) -> bool:
        """True only for the documented external-audio route; ``assembly`` never claims lip-sync."""
        return self.presenter_audio == "external_audio_lipsync" and self.presenter != "none"


class PipelineRegistry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    default: PipelineOverride = Field(default_factory=PipelineOverride)
    brands: dict[str, PipelineOverride] = Field(default_factory=dict)
    automations: dict[str, dict[str, PipelineOverride]] = Field(default_factory=dict)  # brand -> automation -> sel


def registry_path(environ: Mapping[str, str] | None = None) -> Path:
    from brain_nexus.config.environment import REPO_ROOT

    env = os.environ if environ is None else environ
    raw = env.get("BN_PROVIDER_PIPELINES")
    p = Path(raw) if raw else Path(".local/provider_pipelines.json")
    return p if p.is_absolute() else REPO_ROOT / p


def load_registry(path: Path | None = None) -> PipelineRegistry:
    p = path or registry_path()
    if not p.is_file():
        return PipelineRegistry()
    data = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = {k: v for k, v in data.items() if not k.startswith("_")}
    return PipelineRegistry.model_validate(data)


def resolve(brand_id: str, automation_id: str | None = None, *, registry: PipelineRegistry | None = None
            ) -> ProviderPipeline:
    """Deterministic merge default < brand < automation (field by field; voices merged per language)."""
    reg = registry if registry is not None else load_registry()
    layers: list[tuple[str, PipelineOverride]] = [("default", reg.default)]
    if brand_id in reg.brands:
        layers.append((f"brand:{brand_id}", reg.brands[brand_id]))
    if automation_id and automation_id in reg.automations.get(brand_id, {}):
        layers.append((f"automation:{automation_id}", reg.automations[brand_id][automation_id]))
    merged: dict[str, Any] = {}
    voices: dict[str, str] = {}
    for _name, o in layers:
        for k in ("text", "narration", "presenter", "presenter_audio"):
            v = getattr(o, k)
            if v is not None:
                merged[k] = v
        voices.update(o.voices)
    return ProviderPipeline(**merged, voices=voices, source=tuple(n for n, _ in layers))


def resolve_safe(brand_id: str, automation_id: str | None = None) -> tuple[ProviderPipeline, str | None]:
    """(selection, problem). An invalid registry falls back to the default selection and reports why."""
    try:
        return resolve(brand_id, automation_id), None
    except (ValueError, OSError) as e:
        return ProviderPipeline(), f"PIPELINE_REGISTRY_INVALID: {str(e)[:160]}"


__all__ = ["PipelineOverride", "PipelineRegistry", "ProviderPipeline", "load_registry", "registry_path", "resolve",
           "resolve_safe"]
