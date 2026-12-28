"""Configurable production provider pipeline: OpenAI -> ElevenLabs -> HeyGen (Mission 39 lane E, sandbox, pre-T00).

Which provider does which production step is configuration, resolved deterministically. Precedence, weakest first:
default (platform) < client < brand < rules < channel < automation < the single request; at one level a client's own choice
comes after the Super Admin's. Channel, request and the client's channel and automation levels: Avatar & Voice Studio
(migration 0055). A rule (Mission 43) applies to the language, content type and length of
one piece ("Hindi narration", "presenter videos", "longer than ten minutes"), optionally for one client or brand; among
matching rules the one with more conditions wins, then the later one. It never authorizes anything: every request still goes through the single
provider gateway with its own gates, and a production run in ``mock`` mode always uses the mock provider.

* ``text`` (research / script / creative direction / images): ``openai`` | ``mock`` (existing stages).
* ``script`` (Mission 45): who writes the words of a real piece, ``openai_text`` | ``own_script`` (our rules, no provider).
* ``narration``: ``elevenlabs`` | ``heygen`` (its own voices) | ``openai`` | ``mock`` | ``none``; ``voices`` = per-language voice overrides.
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
from sqlalchemy.exc import SQLAlchemyError

from brain_nexus.connectors import speech_models
from brain_nexus.media.voice_direction import Delivery, Pace

Narration = Literal["elevenlabs", "heygen", "openai", "mock", "none"]
Presenter = Literal["heygen", "mock", "none"]
PresenterAudio = Literal["provider_tts", "external_audio_lipsync", "assembly"]
# Mission 44: which engine makes a clip. ``auto``: ``provider_routing`` decides per piece and records why.
PresenterEngine = Literal["auto", "avatar_6", "avatar_3"]
# Mission 45: the ``elevenlabs_*`` engines are the second ones, for when the first is away; ``auto`` never takes them.
Script = Literal["openai_text", "own_script"]  # "own_script": our fixed rules on approved sentences, no provider
Pictures = Literal["openai_image", "elevenlabs_image"]
Broll = Literal["picture", "auto", "video_1", "elevenlabs_clip"]  # moving background scenes: our animated picture, or a provider's clip
Motion = Literal["own", "auto", "hyperframes"]     # motion graphics: our own engine, or HyperFrames
Quality = Literal["economy", "standard", "premium"]
Mode = Literal["manual", "automatic"]  # who picks avatar and voice: the named ones, or ``studio_choice`` with its reasons
OPTIONS: dict[str, tuple[str, ...]] = {
    "script": ("openai_text", "own_script"),
    "narration": ("elevenlabs", "heygen", "openai", "none"), "presenter": ("heygen", "none"),
    "presenter_audio": ("provider_tts", "external_audio_lipsync", "assembly"),
    "presenter_engine": ("auto", "avatar_6", "avatar_3"), "broll": ("picture", "auto", "video_1", "elevenlabs_clip"),
    "pictures": ("openai_image", "elevenlabs_image"),
    "motion": ("own", "auto", "hyperframes"), "quality": ("economy", "standard", "premium"),
    "mode": ("automatic", "manual"), "speech_model": speech_models.OPTIONS,  # "automatic": ``speech_models.choose`` decides
    "pace": ("slower", "normal", "faster"), "delivery": ("steady", "natural", "expressive"),
}  # what a Super Admin may let a client choose from
PEOPLE = ("avatar", "voice_en", "voice_hi")  # settings whose options are ids the Super Admin names (``provider_people``)
FIELDS = ("text", "script", "narration", "presenter", "presenter_audio", "presenter_engine", "pictures", "broll", "motion", "quality", "avatar",
          "mode", "speech_model", "pace", "delivery")
_PERSON = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class PipelineOverride(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: Literal["openai", "mock"] | None = None
    script: Script | None = None
    narration: Narration | None = None
    presenter: Presenter | None = None
    presenter_audio: PresenterAudio | None = None
    presenter_engine: PresenterEngine | None = None
    pictures: Pictures | None = None
    broll: Broll | None = None
    motion: Motion | None = None
    quality: Quality | None = None
    mode: Mode | None = None
    speech_model: str | None = Field(default=None, pattern=_PERSON.pattern)  # ElevenLabs model id or "automatic"
    pace: Pace | None = None            # how fast a voice speaks, and how lively (``voice_direction``)
    delivery: Delivery | None = None
    avatar: str | None = Field(default=None, pattern=_PERSON.pattern)  # who presents
    voices: dict[str, str] = Field(default_factory=dict)   # two-letter language -> voice id
    client_may: dict[str, tuple[str, ...]] | None = None  # field -> values this client may choose itself

    @model_validator(mode="after")
    def _known(self) -> "PipelineOverride":
        if self.speech_model is not None and self.speech_model not in OPTIONS["speech_model"]:
            raise ValueError("this speech model is not one the product can use")
        for k, v in (self.client_may or {}).items():
            if k in PEOPLE:
                if len(v) > 50 or not all(_PERSON.match(x) for x in v):
                    raise ValueError("client_may names more than 50 avatars or voices, or one with an impossible id")
            elif k not in OPTIONS or set(v) - set(OPTIONS[k]):
                raise ValueError("client_may names a setting or an option that does not exist")
        return self


class ProviderPipeline(BaseModel):
    """The resolved selection for one (brand, automation)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: Literal["openai", "mock"] = "openai"
    script: Script = "openai_text"
    narration: Narration = "openai"
    presenter: Presenter = "heygen"
    presenter_audio: PresenterAudio = "provider_tts"
    presenter_engine: PresenterEngine = "auto"
    pictures: Pictures = "openai_image"
    broll: Broll = "picture"
    motion: Motion = "own"
    quality: Quality = "premium"
    mode: Mode = "automatic"
    speech_model: str | None = None   # None: the model of the provider settings
    pace: Pace = "normal"
    delivery: Delivery = "natural"
    avatar: str | None = None
    client_may: dict[str, tuple[str, ...]] = Field(default_factory=dict)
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

    @property
    def artwork(self) -> str:
        """The provider that is asked for a picture."""
        return self.text if self.text == "mock" else "elevenlabs" if self.pictures == "elevenlabs_image" else self.text

    def lip_sync(self) -> bool:
        """True only for the documented external-audio route; ``assembly`` never claims lip-sync."""
        return self.presenter_audio == "external_audio_lipsync" and self.presenter != "none"


class PipelineWhen(BaseModel):
    """The conditions of a rule: every one that is set must hold. A piece whose value is unknown matches no condition."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    client: str | None = Field(default=None, max_length=128)
    brand: str | None = Field(default=None, max_length=128)
    language: str | None = Field(default=None, pattern=r"^[a-z]{2}$")
    content_type: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,39}$")
    min_seconds: int | None = Field(default=None, ge=1, le=86_400)
    max_seconds: int | None = Field(default=None, ge=1, le=86_400)

    @model_validator(mode="after")
    def _some(self) -> "PipelineWhen":
        if not self.model_dump(exclude_none=True):
            raise ValueError("a rule needs at least one condition (use default for everything)")
        if self.min_seconds and self.max_seconds and self.min_seconds > self.max_seconds:
            raise ValueError("min_seconds is above max_seconds")
        return self

    def weight(self) -> int:
        return len(self.model_dump(exclude_none=True))

    def matches(self, *, client: str | None, brand: str, language: str | None, content_type: str | None,
                seconds: float | None) -> bool:
        return ((self.client is None or self.client == client) and (self.brand is None or self.brand == brand)
                and (self.language is None or self.language == (language or "")[:2].lower())
                and (self.content_type is None or self.content_type == content_type)
                and (self.min_seconds is None or (seconds is not None and seconds >= self.min_seconds))
                and (self.max_seconds is None or (seconds is not None and seconds <= self.max_seconds)))


class PipelineRule(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]*$")
    when: PipelineWhen
    use: PipelineOverride


class PipelineRegistry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    default: PipelineOverride = Field(default_factory=PipelineOverride)
    clients: dict[str, PipelineOverride] = Field(default_factory=dict)  # tenant id -> selection
    brands: dict[str, PipelineOverride] = Field(default_factory=dict)
    rules: tuple[PipelineRule, ...] = Field(default=(), max_length=200)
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


def collect(brand_id: str, automation_id: str | None = None, *, registry: PipelineRegistry | None = None,
            tenant_id: str | None = None, language: str | None = None, content_type: str | None = None,
            seconds: float | None = None, db: Any = None, account_id: str | None = None,
            steps: PipelineOverride | None = None, request: PipelineOverride | None = None
            ) -> tuple[list[tuple[str, PipelineOverride]], list[tuple[str, PipelineOverride]]]:
    """``(every layer in its order, the same without the client's own choices)``. ``steps``: what the steps of a workflow
    choose; they count as the client's own choice for that automation, so only what it may choose has an effect."""
    reg = registry if registry is not None else load_registry()
    layers: list[tuple[str, PipelineOverride]] = [("default", reg.default)]
    if tenant_id and tenant_id in reg.clients:
        layers.append((f"client:{tenant_id}", reg.clients[tenant_id]))
    if brand_id in reg.brands:
        layers.append((f"brand:{brand_id}", reg.brands[brand_id]))
    hits = [r for r in reg.rules if r.when.matches(client=tenant_id, brand=brand_id, language=language,
                                                   content_type=content_type, seconds=seconds)]
    layers += [(f"rule:{r.name}", r.use) for r in sorted(hits, key=lambda r: r.when.weight())]  # stable: later wins
    if automation_id and automation_id in reg.automations.get(brand_id, {}):
        layers.append((f"automation:{automation_id}", reg.automations[brand_id][automation_id]))
    full = list(layers)
    if db is not None and tenant_id:
        from brain_nexus.media import provider_selection as ps

        with db.scoped(tenant_id, brand_id or None) as conn:
            admin = ps.layers(conn, tenant_id=tenant_id, brand_id=brand_id, language=language, automation_id=automation_id,
                              content_type=content_type, seconds=seconds, account_id=account_id)
            now = layers + admin
            may = in_reach(allowed(now), next((o.avatar for _n, o in reversed(now) if o.avatar), None),
                           {k: v for _n, o in now for k, v in o.voices.items()})
            own = ps.client_layers(conn, tenant_id, brand_id, may, account_id=account_id,
                                   automation_id=automation_id, steps=steps)
        both = [(ps.LEVELS.index(n.split(":")[1]), i, n, o) for i, part in enumerate((admin, own)) for n, o in part]
        full += [(n, o) for _l, _i, n, o in sorted(both, key=lambda x: x[:2])]  # stable inside one level
        layers += admin
    elif steps is not None:
        full.append(("client-choice:automation:steps", steps))
    if request is not None:
        full.append(("request", request))
        layers.append(("request", request))
    return full, layers


def resolve(brand_id: str, automation_id: str | None = None, **about: Any) -> ProviderPipeline:
    """Deterministic merge of ``collect``, field by field; voices per language. With ``db`` and ``tenant_id`` the Super
    Admin's selections (``provider_selection``) come after the file's."""
    full, admin = collect(brand_id, automation_id, **about)
    try:
        return merge(full)
    except ValueError:  # the client's choice no longer fits the administrator's selection: it does not count
        return merge(admin)


def trace(layers: list[tuple[str, PipelineOverride]]) -> dict[str, list[tuple[str, str]]]:
    """setting (``voice_<language>`` for a voice) -> every layer that sets it with its value, the deciding one last."""
    out: dict[str, list[tuple[str, str]]] = {}
    for name, o in layers:
        for k in FIELDS:
            if (v := getattr(o, k)) is not None:
                out.setdefault(k, []).append((name, v))
        for lang, v in o.voices.items():
            out.setdefault(f"voice_{lang}", []).append((name, v))
    return out


def allowed(layers: list[tuple[str, PipelineOverride]]) -> dict[str, tuple[str, ...]]:
    """What the client may choose: per setting, the most specific selection that says so decides."""
    out: dict[str, tuple[str, ...]] = {}
    for _name, o in layers:
        out.update(o.client_may or {})
    return {k: v for k, v in out.items() if v}


def in_reach(may: dict[str, tuple[str, ...]], avatar: str | None, voices: dict[str, str]) -> dict[str, tuple[str, ...]]:
    """``client_may`` and the presenter and voices already in force for the client, which are open to it (the rule of the
    studio library: a voice in force for one language may be chosen for the other)."""
    out = {**may, "avatar": (*may.get("avatar", ()), *((avatar,) if avatar else ()))}
    for k in ("voice_en", "voice_hi"):
        out[k] = (*may.get(k, ()), *voices.values())
    return {k: tuple(dict.fromkeys(v)) for k, v in out.items() if v}


def merge(layers: list[tuple[str, PipelineOverride]]) -> ProviderPipeline:
    merged: dict[str, Any] = {}
    voices: dict[str, str] = {}
    for _name, o in layers:
        for k in FIELDS:
            v = getattr(o, k)
            if v is not None:
                merged[k] = v
        voices.update(o.voices)
    return ProviderPipeline(**merged, voices=voices, client_may=allowed(layers), source=tuple(n for n, _ in layers))


def resolve_safe(brand_id: str, automation_id: str | None = None, **about: Any) -> tuple[ProviderPipeline, str | None]:
    """(selection, problem). An invalid registry falls back to the default selection and reports why."""
    try:
        return resolve(brand_id, automation_id, **about), None
    except (ValueError, OSError, SQLAlchemyError) as e:
        return ProviderPipeline(), f"PIPELINE_REGISTRY_INVALID: {type(e).__name__ if isinstance(e, SQLAlchemyError) else str(e)[:160]}"


__all__ = ["FIELDS", "OPTIONS", "PipelineOverride", "PipelineRegistry", "PipelineRule", "PipelineWhen", "ProviderPipeline",
           "allowed", "collect", "load_registry", "merge", "trace", "registry_path", "resolve", "resolve_safe"]
