"""Avatar (presenter) video task preparation for the provider gateway (2026-12-21, office HeyGen lane, sandbox).

Builds ``ProviderRequest`` specs (``Operation.VIDEO``, routing purpose ``avatar_video``). Never calls a provider and
never builds an adapter: ``provider_tasks.submit`` hands the request to ``ProviderGateway.execute``, which enforces the
ADR-0017 order (scope, kill switch, idempotency, approval, route, rate, cap, activation records). In the sandbox only
the ``mock`` provider answers (synthetic video reference, nothing rendered).

Consent (master spec: "HeyGen: consented avatar only"): a real request is built ONLY for an avatar that has an
owner-recorded consent entry covering this brand and still in force, with an owner-approved voice. Nothing here can
grant consent; the registry is git-ignored local data (``.local/heygen_avatars.json``) filled by a human. Script text is
caller data and travels as the script only (never as instructions).

Cost bound: HeyGen bills video by output duration and cannot be told a maximum duration, so the bound is computed here
from the script, never trusted from the caller: ``ceil(chars / (MIN_CHARS_PER_S * speed)) + PADDING_S``, rounded up to
the configured billing increment (default 60 s = assume whole-minute rounding until the owner confirms otherwise). The
adapter refuses to settle a render longer than this bound (charge CONFIRMED -> UNCERTAIN -> reconciliation).
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.connectors.provider_types import Operation, ProviderRequest, RateSnapshot
from brain_nexus.media.provider_tasks import PreparedTask

MAX_SCRIPT_CHARS = 5000        # HeyGen v3 documented script limit
MIN_CHARS_PER_S = 8.0          # conservative: slower than typical narration (~12-15 chars/s), so the bound is high
PADDING_S = 3
DEFAULT_MAX_CLIP_S = 300       # sandbox pilot ceiling per presenter clip (owner may lower it)
MOCK_AVATAR = "mock-avatar"
MOCK_VOICE = "mock-voice"
_ID = r"^[A-Za-z0-9_-]{1,128}$"


class AvatarConsent(BaseModel):
    """One owner-recorded consent for a provider avatar (digital twin / photo / stock look)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    avatar_id: str = Field(pattern=_ID)
    consent_ref: str = Field(min_length=3, max_length=200)    # non-secret reference to the signed consent/licence
    subject: Literal["self", "employee", "contractor", "stock"]  # whose likeness; stock = provider-licensed look
    recorded_by: str = Field(min_length=2, max_length=120)       # named human; never an AI identity
    brands: tuple[str, ...] = Field(min_length=1)                # brands the consent covers (no wildcard)
    voice_ids: tuple[str, ...] = Field(min_length=1)             # voices approved for this avatar
    expires_on: date
    allowed_uses: tuple[Literal["presenter_segment", "long_form_intro", "short_presenter"], ...] = \
        ("presenter_segment",)


class AvatarVideoTask(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
    script: str = Field(min_length=1, max_length=MAX_SCRIPT_CHARS)
    avatar_id: str = Field(pattern=_ID)
    voice_id: str = Field(pattern=_ID)
    aspect_ratio: Literal["16:9", "9:16", "1:1", "4:5"] = "16:9"
    use: Literal["presenter_segment", "long_form_intro", "short_presenter"] = "presenter_segment"
    speed: float = Field(default=1.0, ge=0.5, le=1.5)
    language: str = Field(default="en", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    # home lane B: a deliberate re-take of the SAME script/avatar/voice/settings must name a new variant; otherwise
    # the request is the same billable render and returns the first result (duplicate billable prevention).
    variant: int = Field(default=0, ge=0, le=99)
    # Mission 39 lane E: external narration (ElevenLabs) for HeyGen v3 ``audio_asset_id`` lip-sync. ``voice_id`` then
    # names the narration voice (its VoiceConsent is checked); ``script`` stays the transcript.
    audio_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    audio_duration_ms: int | None = Field(default=None, ge=1, le=1_800_000)
    audio_provider: Literal["elevenlabs", "mock"] | None = None
    # Mission 44: which presenter engine (``provider_routing``). None: the provider's configured video route.
    engine: Literal["presenter_premium", "presenter_economy"] | None = None


def script_sha256(script: str) -> str:
    return hashlib.sha256(script.encode("utf-8")).hexdigest()


def render_settings(task: AvatarVideoTask) -> dict[str, Any]:
    """Every request field that changes the billable render (besides script, avatar, voice). Deterministic."""
    out: dict[str, Any] = {"aspect_ratio": task.aspect_ratio, "use": task.use, "speed": round(task.speed, 2),
                           "language": task.language, "variant": task.variant}
    if task.audio_sha256:  # Mission 39 lane E (absent => the earlier keys are unchanged)
        out["audio"] = task.audio_sha256
    if task.engine == "presenter_economy":  # another engine is another render; the premium one keeps the earlier keys
        out["engine"] = task.engine
    return out


def billable_key(tenant_id: str, brand_id: str, provider_id: str, task: AvatarVideoTask, *, attempt: int = 1) -> str:
    """Idempotency key per (tenant, brand, provider, script hash, avatar, voice, settings) -- NOT per task id, so two
    tasks that would render the same clip share one key and the second gets the first result. ``attempt`` > 1 is
    used only by the job layer after a render that FAILED without a charge (a documented not-charged outcome)."""
    if not 1 <= attempt <= 20:
        raise ValueError("attempt must be 1..20")
    canon = json.dumps({"t": tenant_id, "b": brand_id, "p": provider_id, "s": script_sha256(task.script),
                        "a": task.avatar_id, "v": task.voice_id, "o": render_settings(task)},
                       sort_keys=True, separators=(",", ":"))
    base = f"media:video:{hashlib.sha256(canon.encode()).hexdigest()[:40]}"
    return base if attempt == 1 else f"{base}:r{attempt}"


_AI_RECORDERS = ("ai-", "ai_", "ai ", "claude", "codex", "agent", "gpt", "openai", "anthropic", "assistant",
                 "copilot", "llm")


def recorder_is_ai(recorded_by: str) -> bool:
    r = recorded_by.strip().lower()
    return r == "ai" or r.startswith(_AI_RECORDERS) or r.endswith(("-bot", "_bot", " bot", "-agent"))


def consent_problem(task: AvatarVideoTask, brand_id: str, consents: Mapping[str, AvatarConsent] | None, *,
                    as_of: date | None = None) -> tuple[str, AvatarConsent | None] | None:
    """``None`` if an owner-recorded consent covers (avatar, voice, brand, use) on ``as_of``; else (reason, consent).
    Used at EVERY submission path (first submission, retries) and again before a finished render is used."""
    c = (consents or {}).get(task.avatar_id)
    today = as_of or date.today()
    if c is None:
        return "AVATAR_CONSENT_MISSING: no consent for this avatar stands: none is recorded, or it was withdrawn (none is assumed)", None
    if recorder_is_ai(c.recorded_by):
        return "AVATAR_CONSENT_RECORDER: consent must be recorded by a named human, not an AI identity", c
    if c.expires_on < today:
        return "AVATAR_CONSENT_EXPIRED: the recorded consent is no longer in force", c
    if brand_id not in c.brands:
        return "AVATAR_CONSENT_BRAND: the consent does not cover this brand", c
    if task.voice_id not in c.voice_ids:
        return "VOICE_NOT_APPROVED: the voice is not approved for this avatar", c
    if task.use not in c.allowed_uses:
        return "AVATAR_USE_NOT_COVERED: the consent does not cover this use", c
    return None


def clip_consent_problem(task: AvatarVideoTask, brand_id: str, consents: Mapping[str, AvatarConsent] | None, *,
                         voice_consents: Mapping[str, Any] | None = None, as_of: date | None = None) -> str | None:
    """The whole consent rule for one clip, before it is sent and again before the finished render is used. With
    supplied speech the avatar's HeyGen voice list does not apply; the narrator's own voice consent does."""
    external = task.audio_sha256 is not None
    prob = consent_problem(task, brand_id, consents, as_of=as_of)
    if prob is not None and not (external and prob[0].startswith("VOICE_NOT_APPROVED")):
        return prob[0]
    if not external:
        return None
    c = (consents or {})[task.avatar_id]
    if task.use not in c.allowed_uses:  # checked after the voice in ``consent_problem``, so it is asked again here
        return "AVATAR_USE_NOT_COVERED: the consent does not cover this use"
    from brain_nexus.media.voice_tasks import consent_problem as voice_consent_problem

    return voice_consent_problem(task.voice_id, brand_id=brand_id, language=task.language, use="presenter_audio",
                                 consents=voice_consents, as_of=as_of) or None


def audio_duration_bound_s(duration_ms: int, *, billing_increment_s: int = 60) -> int:
    """Mission 39 lane E: with supplied audio the video "follows your audio" (audio-to-video guide), so the bound is
    the measured narration length + padding, rounded up to the billing increment."""
    if not 1 <= billing_increment_s <= 60:
        raise ValueError("billing increment 1..60 s")
    raw = math.ceil(duration_ms / 1000) + PADDING_S
    return math.ceil(raw / billing_increment_s) * billing_increment_s


def duration_bound_s(script: str, *, speed: float = 1.0, billing_increment_s: int = 60) -> int:
    """Conservative upper bound of billable seconds for ``script`` (see module docstring)."""
    if not 0.5 <= speed <= 1.5 or not 1 <= billing_increment_s <= 60:
        raise ValueError("speed 0.5..1.5 and billing increment 1..60 s")
    raw = math.ceil(len(script) / (MIN_CHARS_PER_S * speed)) + PADDING_S
    return math.ceil(raw / billing_increment_s) * billing_increment_s


def cost_bound_microcredits(bound_s: int, rate: RateSnapshot | None) -> int | None:
    """Worst-case cost of one clip at a per-second rate; ``None`` = unknown (the gateway refuses)."""
    if rate is None or rate.unit != "second" or rate.output_microcredits_per_unit is None:
        return None
    return bound_s * rate.output_microcredits_per_unit


def load_consents(path: Path) -> dict[str, AvatarConsent]:
    """Read the git-ignored consent registry (absent => empty => every real request HELD)."""
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw.get("avatars") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        raise ValueError("consent registry must be {\"avatars\": [...]}")
    out: dict[str, AvatarConsent] = {}
    for it in items:
        c = AvatarConsent.model_validate(it)
        if recorder_is_ai(c.recorded_by):
            raise ValueError("consent must be recorded by a named human")
        out[c.avatar_id] = c
    return out


def _held(task: AvatarVideoTask, reason: str) -> PreparedTask:
    return PreparedTask(task_id=task.task_id, status="HELD", reason=reason)


def prepare_avatar_video(task: AvatarVideoTask, *, tenant_id: str, brand_id: str, correlation_id: str,
                         provider_id: str = "mock", consents: Mapping[str, AvatarConsent] | None = None,
                         billing_increment_s: int = 60, max_clip_s: int = DEFAULT_MAX_CLIP_S,
                         as_of: date | None = None, run_id: str | None = None,
                         timeout_s: float | None = None, attempt: int = 1,
                         voice_consents: Mapping[str, Any] | None = None) -> PreparedTask:
    """PREPARED (request for the gateway) or HELD with a reason code. Real providers need recorded consent.
    Mission 39 lane E: with ``audio_sha256`` the avatar consent must cover brand + use (its HeyGen voice list does
    not apply) and the narration voice needs an in-force ElevenLabs ``VoiceConsent`` for ``presenter_audio``."""
    external = task.audio_sha256 is not None
    if external and task.audio_duration_ms is None:
        return _held(task, "AUDIO_DURATION_UNKNOWN: measure the narration before requesting a lip-synced render")
    if provider_id != "mock":
        if (why := clip_consent_problem(task, brand_id, consents, voice_consents=voice_consents, as_of=as_of)):
            return _held(task, why)
    bound = (audio_duration_bound_s(task.audio_duration_ms or 1, billing_increment_s=billing_increment_s) if external
             else duration_bound_s(task.script, speed=task.speed, billing_increment_s=billing_increment_s))
    if bound > max_clip_s:
        return _held(task, f"CLIP_TOO_LONG: bound {bound}s exceeds the {max_clip_s}s clip ceiling; split the script")
    body = "|".join([task.avatar_id, task.voice_id, task.aspect_ratio, task.use, f"{task.speed:.2f}", task.language,
                     str(task.variant), task.script])
    opts: dict[str, Any] = {"avatar_id": task.avatar_id, "voice_id": task.voice_id, "aspect_ratio": task.aspect_ratio,
                            "max_duration_s": bound, "media_purpose": task.use,
                            "language": task.language}
    if task.engine and provider_id != "mock":
        opts["purpose"] = task.engine
    if task.speed != 1.0:
        if external:
            return _held(task, "SPEED_WITH_AUDIO: voice speed applies to HeyGen TTS only, not supplied audio")
        opts["speed"] = task.speed
    if external:
        opts["audio_sha256"] = task.audio_sha256
        opts["lip_sync"] = "external_audio"
        opts.pop("voice_id", None)
        if provider_id == "mock":  # the mock answers any VIDEO; it still needs the shape check's voice token
            opts["voice_id"] = task.voice_id
    req = ProviderRequest(
        idempotency_key=billable_key(tenant_id, brand_id, provider_id, task, attempt=attempt),
        correlation_id=correlation_id,
        tenant_id=tenant_id, brand_id=brand_id, provider_id=provider_id, operation=Operation.VIDEO,
        input_texts=(task.script,), max_output_units=bound, options=opts, run_id=run_id, timeout_s=timeout_s)
    return PreparedTask(task_id=task.task_id, status="PREPARED", reason=f"request prepared (bound {bound}s)",
                        request=req, spec_sha256=hashlib.sha256(body.encode()).hexdigest())


__all__ = ["AvatarConsent", "AvatarVideoTask", "prepare_avatar_video", "billable_key", "consent_problem", "clip_consent_problem",
           "render_settings", "script_sha256", "recorder_is_ai", "duration_bound_s", "cost_bound_microcredits",
           "audio_duration_bound_s",
           "load_consents", "MAX_SCRIPT_CHARS", "MIN_CHARS_PER_S", "DEFAULT_MAX_CLIP_S", "MOCK_AVATAR", "MOCK_VOICE"]
