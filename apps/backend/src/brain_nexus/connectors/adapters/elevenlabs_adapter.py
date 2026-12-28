"""ElevenLabs text-to-speech adapter (Mission 39 lane E, sandbox, pre-T00). Ships DISABLED.

Authority: procurement row **P07 ElevenLabs API, SCOPE_AFTER_APPROVAL, owner L04** ("Narration and voice with voice
consent"; ``docs/sandbox/API_INTEGRATION_READINESS.md`` row 9). Nothing here authorizes a call: the single provider
gateway (``provider_gateway.py``) is the only caller and keeps every real-mode gate (registry decision, owner-verified
rate, independent billing approval, named-human activation records, ``BN_PROVIDER_REAL_ENABLED=1``).

API facts used here (AI-read 2026-12-22 from elevenlabs.io/docs; NOT owner-verified; see
``docs/sandbox/ELEVENLABS_INTEGRATION.md`` for the URL of every fact):

* ``POST https://api.elevenlabs.io/v1/text-to-speech/{voice_id}``; header ``xi-api-key``; JSON body ``text`` (required),
  ``model_id`` (default ``eleven_multilingual_v2``), ``voice_settings`` {``stability``, ``similarity_boost``,
  ``style``, ``use_speaker_boost``, ``speed``}, ``seed`` (0..4294967295), ``apply_text_normalization``
  (``auto|on|off``), ``pronunciation_dictionary_locators`` (at most 3, ``{pronunciation_dictionary_id, version_id}``),
  ``language_code`` ("not supported for multilingual_v2 models": never sent for that model).
* query ``output_format`` (default ``mp3_44100_128``); 192 kbps MP3 needs Creator tier, 44.1 kHz PCM/WAV needs Pro.
  Only self-describing containers are accepted here (``mp3_*``, ``wav_*``) so the bytes can be validated.
  ``enable_logging=false`` (zero retention) is enterprise-only: never sent.
* response: the audio file; headers ``character-cost`` and ``request-id`` (used for usage + reconciliation).
* per-request limit: ``eleven_multilingual_v2`` 10,000 characters; ``hi`` is a listed multilingual v2 language.
* ``POST /v1/text-to-dialogue`` (read 2026-12-25): the only finished-file route of ``eleven_v4``; ``inputs`` with one text
  and voice here, at most 2,000 characters a request, ``model_id``, ``language_code``, ``seed``, ``settings``
  {``stability``, ``similarity``}, normalization and locators as above.
* billing: "per 1K characters for Text to Speech". The listed API price is an AI-read planning figure only; the rate
  snapshot stays PENDING_OWNER until the owner verifies it (unknown price => the gateway refuses, COST_UNKNOWN).
* NO idempotency mechanism is documented. Therefore anything that may have reached the provider (a read timeout, a
  5xx, an unreadable 200 body) is an UNCERTAIN charge: the gateway records it, never re-sends it, and the billing
  approver reconciles it. Only a connection that never reached the provider is retryable.
* the error-code page could not be read (HTTP 403 to automated fetches): the HTTP status classes below are generic;
  provider ``detail.status`` codes are tolerated aliases, NOT verified facts.

Security: the key is read once from the env var NAMED in the config and kept only inside the client's header closure;
it never appears in repr, health, errors or logs. Script text is never logged.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple
from urllib.parse import quote, urlencode, urlsplit

from brain_nexus.connectors.adapters.heygen_adapter import (
    HttpResponse,
    StdlibTransport,
    Transport,
    TransportError,
    parse_retry_after,
)
from brain_nexus.connectors.adapters.mock_media import MockAssetStore
from brain_nexus.connectors.provider_types import (
    CancelToken,
    ChargeStatus,
    ErrorKind,
    MediaAssetRef,
    Operation,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    SecretRef,
    Usage,
)
from brain_nexus.connectors.speech_models import DOCUMENTED, USABLE

PROVIDER_ID = "elevenlabs"
SUPPORTED = frozenset({Operation.SPEECH, Operation.IMAGE, Operation.VIDEO})  # pictures and clips: ``elevenlabs_flows``, off as shipped
DEFAULT_BASE_URL = "https://api.elevenlabs.io"
# Documented regional / data-residency base URLs (convert page). Anything else is refused.
BASE_URLS = frozenset({"https://api.elevenlabs.io", "https://api.us.elevenlabs.io",
                       "https://api.eu.residency.elevenlabs.io", "https://api.in.residency.elevenlabs.io",
                       "https://api.sg.residency.elevenlabs.io"})
DEFAULT_MODEL_ID = "eleven_multilingual_v2"
# No voice is built in: a preference of the Avatar & Voice Studio names one, else these settings; without one speech is held.
VOICE_ENV = {"en": "ELEVENLABS_VOICE_ID_EN", "hi": "ELEVENLABS_VOICE_ID_HI"}
MODEL_ENV = "ELEVENLABS_MODEL_ID"
# Documented per-request character limits (docs/models "Character limits"). eleven_v4: the models page
# (100,000) and the pricing FAQ (10,000) disagree; the dialogue route it needs asks for at most 2,000 a request, which
# is what counts here. Models for live conversations only are in ``speech_models`` and have no limit here: never ordered.
MODEL_CHAR_LIMITS: dict[str, int] = {"eleven_multilingual_v1": 10_000,
                                     **{k: DOCUMENTED[k].max_characters for k in USABLE}}
# Languages verified per model (docs/models overview table). Only what this product needs and read: en and hi.
VERIFIED_MODEL_LANGUAGES: dict[str, frozenset[str]] = {k: DOCUMENTED[k].languages for k in USABLE}
# Models for which ``language_code`` is documented as unsupported.
NO_LANGUAGE_CODE = frozenset({"eleven_multilingual_v2"})
OUTPUT_FORMATS = frozenset({
    "mp3_22050_32", "mp3_24000_48", "mp3_44100_32", "mp3_44100_64", "mp3_44100_96", "mp3_44100_128",
    "mp3_44100_192", "wav_8000", "wav_16000", "wav_22050", "wav_24000", "wav_32000", "wav_44100", "wav_48000"})
TIER_GATED_FORMATS = frozenset({"mp3_44100_192", "wav_44100", "wav_48000"})  # Creator / Pro tier (48k: assumed Pro)
NORMALIZATION = frozenset({"auto", "on", "off"})
MAX_LOCATORS = 3
MAX_SEED = 4_294_967_295
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_SAFE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
# Tolerated, NOT verified (the error page was unreadable): provider ``detail.status`` values seen in SDK examples.
_QUOTA_CODES = frozenset({"quota_exceeded", "insufficient_credits", "payment_required"})
_BUSY_CODES = frozenset({"too_many_concurrent_requests", "system_busy"})
_VOICE_CODES = frozenset({"voice_not_found", "voice_not_fine_tuned", "voice_access_denied"})

AssetSink = Callable[[bytes, str, dict[str, Any]], MediaAssetRef]


# ---- configuration -----------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class ElevenLabsAdapterConfig:
    """Non-secret configuration (``providers.elevenlabs`` of the git-ignored provider config + env overrides)."""

    provider_id: str = PROVIDER_ID
    enabled: bool = False                              # ships disabled; the gateway also gates the real factory
    api_key_ref: SecretRef = field(default_factory=lambda: SecretRef(env_var="ELEVENLABS_API_KEY"))
    base_url: str = DEFAULT_BASE_URL
    model_id: str = DEFAULT_MODEL_ID
    voice_ids: Mapping[str, str] = field(default_factory=dict)
    output_format: str = "mp3_44100_128"               # documented default, available on every tier
    tier_formats_confirmed: bool = False               # owner confirms the plan tier before 192k MP3 / 44.1k WAV
    # Local segmentation ceiling per request (<= the model's documented limit). 5,000 keeps one segment inside the
    # media layer's VoiceTask bound and keeps an uncertain charge small.
    max_chars_per_request: int = 5_000
    connect_timeout_s: float = 5.0
    read_timeout_s: float = 60.0
    max_audio_bytes: int = 50 * 1024 * 1024
    apply_text_normalization: str | None = None        # None = provider default (auto)
    # owner-created pronunciation dictionaries (ids only; creating them is a separate, PENDING owner step)
    pronunciation_locators: tuple[Mapping[str, str], ...] = ()
    # languages the owner verified for a model beyond VERIFIED_MODEL_LANGUAGES (``./dev.sh elevenlabs`` procedure)
    model_languages: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    def char_limit(self, model_id: str | None = None) -> int | None:
        lim = MODEL_CHAR_LIMITS.get(model_id or self.model_id)
        return None if lim is None else min(lim, self.max_chars_per_request)

    def languages_for(self, model_id: str | None = None) -> frozenset[str]:
        m = model_id or self.model_id
        return VERIFIED_MODEL_LANGUAGES.get(m, frozenset()) | frozenset(self.model_languages.get(m, ()))


def _check_locators(raw: Any) -> tuple[dict[str, str], ...]:
    if raw in (None, []):
        return ()
    if not isinstance(raw, list) or len(raw) > MAX_LOCATORS:
        raise ValueError(f"pronunciation_locators: a list of at most {MAX_LOCATORS} (documented)")
    out = []
    for loc in raw:
        if not isinstance(loc, dict) or set(loc) - {"pronunciation_dictionary_id", "version_id"} or \
                not isinstance(loc.get("pronunciation_dictionary_id"), str) or \
                not _TOKEN.match(loc["pronunciation_dictionary_id"]) or \
                (loc.get("version_id") is not None and not (isinstance(loc["version_id"], str)
                                                            and _TOKEN.match(loc["version_id"]))):
            raise ValueError("pronunciation locator needs pronunciation_dictionary_id (+ optional version_id)")
        out.append({k: v for k, v in loc.items() if v is not None})
    return tuple(out)


def elevenlabs_config_from(data: Mapping[str, Any] | None, *, environ: Mapping[str, str] | None = None,
                           provider_id: str = PROVIDER_ID) -> ElevenLabsAdapterConfig:
    """Config from ``providers.elevenlabs`` (absent section => defaults, still disabled) + the documented env
    overrides ``ELEVENLABS_VOICE_ID_EN`` / ``ELEVENLABS_VOICE_ID_HI`` / ``ELEVENLABS_MODEL_ID``. Fails closed."""
    env = os.environ if environ is None else environ
    sec = ((data or {}).get("providers") or {}).get(provider_id) or {}
    if not isinstance(sec, dict):
        raise ValueError("elevenlabs provider section must be an object")
    allowed = {"enabled", "api_key_env", "base_url", "model_id", "voice_ids", "output_format",
               "tier_formats_confirmed", "max_chars_per_request", "connect_timeout_s", "read_timeout_s",
               "max_audio_bytes", "apply_text_normalization", "pronunciation_locators", "model_languages", "_comment"}
    if set(sec) - allowed:
        raise ValueError("elevenlabs provider section has unknown keys")
    kw: dict[str, Any] = {}
    for b in ("enabled", "tier_formats_confirmed"):
        if not isinstance(sec.get(b, False), bool):
            raise ValueError(f"{b} must be a boolean")
        kw[b] = sec.get(b, False)
    base = (sec.get("base_url") or DEFAULT_BASE_URL).rstrip("/")
    if base not in BASE_URLS:
        raise ValueError("base_url must be a documented ElevenLabs API base URL")
    kw["base_url"] = base
    model = env.get(MODEL_ENV) or sec.get("model_id") or DEFAULT_MODEL_ID
    if not isinstance(model, str) or not _TOKEN.match(model):
        raise ValueError("model_id must be a provider id token")
    kw["model_id"] = model
    voices: dict[str, str] = {}
    cfg_voices = sec.get("voice_ids") or {}
    if not isinstance(cfg_voices, dict):
        raise ValueError("voice_ids maps a language code to a voice id")
    voices.update(cfg_voices)
    for lang, var in VOICE_ENV.items():
        if env.get(var):
            voices[lang] = env[var]
    if any(not re.fullmatch(r"[a-z]{2}", k) or not isinstance(v, str) or not _TOKEN.match(v)
           for k, v in voices.items()):
            raise ValueError("voice_ids: two-letter language code -> voice id token")
    kw["voice_ids"] = voices
    fmt = sec.get("output_format", "mp3_44100_128")
    if fmt not in OUTPUT_FORMATS:
        raise ValueError("output_format must be a documented mp3_* / wav_* format")
    if fmt in TIER_GATED_FORMATS and not kw["tier_formats_confirmed"]:
        raise ValueError("this output format needs a higher plan tier: set tier_formats_confirmed after checking")
    kw["output_format"] = fmt
    mcr = sec.get("max_chars_per_request", 5_000)
    if isinstance(mcr, bool) or not isinstance(mcr, int) or not 1 <= mcr <= 5_000:
        raise ValueError("max_chars_per_request must be 1..5000")
    if model in MODEL_CHAR_LIMITS and mcr > MODEL_CHAR_LIMITS[model]:
        raise ValueError("max_chars_per_request exceeds the model's documented limit")
    kw["max_chars_per_request"] = mcr
    for k, lo, hi in (("connect_timeout_s", 0.5, 60), ("read_timeout_s", 1, 300)):
        if sec.get(k) is not None:
            v = sec[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
                raise ValueError(f"{k} must be within {lo}..{hi}")
            kw[k] = float(v)
    mab = sec.get("max_audio_bytes", 50 * 1024 * 1024)
    if isinstance(mab, bool) or not isinstance(mab, int) or not 1 <= mab <= 200 * 1024 * 1024:
        raise ValueError("max_audio_bytes out of range")
    kw["max_audio_bytes"] = mab
    norm = sec.get("apply_text_normalization")
    if norm is not None and norm not in NORMALIZATION:
        raise ValueError("apply_text_normalization must be auto|on|off")
    kw["apply_text_normalization"] = norm
    kw["pronunciation_locators"] = _check_locators(sec.get("pronunciation_locators"))
    ml = sec.get("model_languages") or {}
    if not isinstance(ml, dict) or any(not isinstance(v, list) or not all(isinstance(x, str) and
                                                                         re.fullmatch(r"[a-z]{2}", x) for x in v)
                                       for v in ml.values()):
        raise ValueError("model_languages maps a model id to a list of two-letter language codes")
    kw["model_languages"] = {k: tuple(v) for k, v in ml.items()}
    key_env = sec.get("api_key_env") or "ELEVENLABS_API_KEY"
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,63}", key_env):
        raise ValueError("api_key_env must name an environment variable (the value never goes here)")
    return ElevenLabsAdapterConfig(provider_id=provider_id, api_key_ref=SecretRef(env_var=key_env), **kw)


# ---- audio helpers -------------------------------------------------------------------------------------------------
def mime_for_format(fmt: str) -> str:
    if fmt.startswith("mp3_"):
        return "audio/mpeg"
    if fmt.startswith("wav_"):
        return "audio/wav"
    raise ValueError("unsupported output format")


def mp3_bitrate_kbps(fmt: str) -> int | None:
    parts = fmt.split("_")
    return int(parts[2]) if fmt.startswith("mp3_") and len(parts) == 3 and parts[2].isdigit() else None


def sniff_audio(data: bytes) -> str | None:
    """Container sniff: ``wav`` | ``mp3`` | None (the same rules as ``media.provider_assets._sniff_audio``)."""
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[:3] == b"ID3" or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0 and data[1] & 0x06):
        return "mp3"
    return None


def audio_problem(data: bytes, fmt: str, *, max_bytes: int) -> str | None:
    """None when ``data`` is a plausible file of the requested ``output_format``; else a short reason."""
    if not data:
        return "empty audio body"
    if len(data) > max_bytes:
        return "audio above the size bound"
    want = "wav" if fmt.startswith("wav_") else "mp3"
    got = sniff_audio(data)
    if got != want:
        return f"audio bytes ({got or 'unknown'}) do not match the requested {want}"
    if want == "wav":
        from brain_nexus.media.inspect import inspect_bytes

        info = inspect_bytes(data)
        if info.format != "wav" or info.problems or not info.duration_ms:
            return "WAV header unreadable or zero duration"
    return None


def estimate_duration_ms(data: bytes, fmt: str) -> int | None:
    """Duration from the container (WAV header) or the constant MP3 bitrate (an estimate; the media layer measures
    the decoded WAV with FFmpeg at ingest)."""
    if fmt.startswith("wav_"):
        from brain_nexus.media.inspect import inspect_bytes

        return inspect_bytes(data).duration_ms
    kbps = mp3_bitrate_kbps(fmt)
    return None if not kbps else max(1, round(len(data) * 8 / kbps))


# ---- errors --------------------------------------------------------------------------------------------------------
def _detail_status(resp: HttpResponse) -> str | None:
    try:
        obj = json.loads(resp.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    d = obj.get("detail") if isinstance(obj, dict) else None
    # ``code`` is the documented field, ``status`` its legacy name (docs/eleven-api/resources/errors, read 2026-12-25)
    for s in (d.get("code"), d.get("status")) if isinstance(d, dict) else ():
        if isinstance(s, str) and _SAFE.match(s):
            return s
    return None


def classify_http(resp: HttpResponse) -> ProviderError:
    """Map a non-2xx answer to a redacted ``ProviderError``. A 4xx means the request was rejected (no audio, charge
    NONE); a 5xx may follow processing and, without a documented idempotency key, stays a POSSIBLE charge."""
    status = resp.status
    code = _detail_status(resp)
    ref = _safe_header(resp.headers, "request-id")
    tag = f"http {status}" + (f" status={code}" if code else "")
    common: dict[str, Any] = {"http_status": status, "provider_request_ref": ref, "provider_code": code}
    if status in (402,) or code in _QUOTA_CODES:
        return ProviderError(ErrorKind.QUOTA_EXHAUSTED, f"elevenlabs quota/credits exhausted ({tag})", **common)
    if status == 429 or code in _BUSY_CODES:
        return ProviderError(ErrorKind.RATE_LIMITED, f"elevenlabs rate/concurrency limited ({tag})",
                             retry_after_s=parse_retry_after(resp.headers), **common)
    if code == "voice_access_denied":  # documented as 403: the key works, this voice is not open to it
        return ProviderError(ErrorKind.INVALID_REQUEST, f"elevenlabs voice/model not available ({tag})", **common)
    if status in (401, 403):
        return ProviderError(ErrorKind.AUTHENTICATION, f"elevenlabs authentication/IP allow-list refused ({tag})",
                             **common)
    if code in _VOICE_CODES or status == 404:
        return ProviderError(ErrorKind.INVALID_REQUEST, f"elevenlabs voice/model not available ({tag})", **common)
    if status >= 500:
        return ProviderError(ErrorKind.SERVER_ERROR, f"elevenlabs server error after send ({tag})",
                             charge=ChargeStatus.POSSIBLE, **common)
    return ProviderError(ErrorKind.INVALID_REQUEST, f"elevenlabs rejected the request ({tag})", **common)


def _safe_header(headers: Mapping[str, str], name: str) -> str | None:
    v = headers.get(name)
    return v if isinstance(v, str) and _SAFE.match(v) else None


def character_cost(headers: Mapping[str, str]) -> int | None:
    v = headers.get("character-cost")
    try:
        n = int(str(v).strip()) if v is not None else None
    except ValueError:
        return None
    return n if n is not None and 0 <= n <= 10_000_000 else None


# ---- request body ----------------------------------------------------------------------------------------------------
def _voice_settings(raw: Any) -> dict[str, Any] | None:
    """Validated per-request ``voice_settings``. Documented fields only; the numeric bounds are a LOCAL conservative
    restriction (the provider's ranges were not found in the docs read)."""
    if raw in (None, {}):
        return None
    if not isinstance(raw, dict) or set(raw) - {"stability", "similarity_boost", "style", "use_speaker_boost",
                                                "speed"}:
        raise ProviderError(ErrorKind.INVALID_REQUEST, "voice_settings has unknown fields")
    out: dict[str, Any] = {}
    for k in ("stability", "similarity_boost", "style"):
        if k in raw:
            v = raw[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0.0 <= v <= 1.0:
                raise ProviderError(ErrorKind.INVALID_REQUEST, f"voice_settings.{k} must be within 0..1")
            out[k] = float(v)
    if "speed" in raw:
        v = raw["speed"]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0.7 <= v <= 1.2:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "voice_settings.speed must be within 0.7..1.2")
        out["speed"] = float(v)
    if "use_speaker_boost" in raw:
        if not isinstance(raw["use_speaker_boost"], bool):
            raise ProviderError(ErrorKind.INVALID_REQUEST, "voice_settings.use_speaker_boost must be a boolean")
        out["use_speaker_boost"] = raw["use_speaker_boost"]
    return out


def build_tts(request: ProviderRequest, config: ElevenLabsAdapterConfig) -> tuple[str, dict[str, Any], str]:
    """(path+query, JSON body, output_format) for one TTS request. Raises INVALID_REQUEST (charge NONE)."""
    o = request.options
    model = request.model_id or config.model_id
    if model not in MODEL_CHAR_LIMITS:
        raise ProviderError(ErrorKind.INVALID_REQUEST, "model id has no documented character limit (PENDING_OWNER)")
    voice = o.get("voice_id")
    if not isinstance(voice, str) or not _TOKEN.match(voice):
        raise ProviderError(ErrorKind.INVALID_REQUEST, "voice_id missing or invalid")
    if len(request.input_texts) != 1 or not request.input_texts[0].strip():
        raise ProviderError(ErrorKind.INVALID_REQUEST, "exactly one non-empty text segment is required")
    text = request.input_texts[0]
    limit = config.char_limit(model)
    if limit is None or len(text) > limit:
        raise ProviderError(ErrorKind.INVALID_REQUEST, f"text exceeds the {limit}-character segment limit")
    lang = o.get("language")
    base_lang = str(lang).split("-")[0] if isinstance(lang, str) else None
    if base_lang is None or base_lang not in config.languages_for(model):
        raise ProviderError(ErrorKind.INVALID_REQUEST, "language is not verified for this model (PENDING_OWNER)")
    fmt = o.get("output_format", config.output_format)
    if fmt not in OUTPUT_FORMATS or (fmt in TIER_GATED_FORMATS and not config.tier_formats_confirmed):
        raise ProviderError(ErrorKind.INVALID_REQUEST, "output format not allowed")
    body: dict[str, Any] = {"text": text, "model_id": model}
    if model not in NO_LANGUAGE_CODE:
        body["language_code"] = base_lang
    vs = _voice_settings(o.get("voice_settings"))
    if vs:
        body["voice_settings"] = vs
    seed = o.get("seed")
    if seed is not None:
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= MAX_SEED:
            raise ProviderError(ErrorKind.INVALID_REQUEST, "seed must be an integer 0..4294967295")
        body["seed"] = seed
    if config.apply_text_normalization is not None:
        body["apply_text_normalization"] = config.apply_text_normalization
    locs = o.get("pronunciation_locators", list(config.pronunciation_locators))
    try:
        locs = _check_locators(list(locs) if locs else None)
    except ValueError as e:
        raise ProviderError(ErrorKind.INVALID_REQUEST, str(e)) from None
    if locs:
        body["pronunciation_dictionary_locators"] = list(locs)
    if model in DOCUMENTED and DOCUMENTED[model].route == "dialogue":
        body["inputs"] = [{"text": body.pop("text"), "voice_id": voice}]
        if vs := body.pop("voice_settings", None):  # this route knows two of them, one under another name
            names = {"stability": "stability", "similarity_boost": "similarity"}
            if set(vs) - set(names):
                raise ProviderError(ErrorKind.INVALID_REQUEST, "this model takes only stability and similarity")
            body["settings"] = {names[k]: v for k, v in vs.items()}
        return "/v1/text-to-dialogue?" + urlencode({"output_format": fmt}), body, fmt
    path = f"/v1/text-to-speech/{quote(voice, safe='')}?" + urlencode({"output_format": fmt})
    return path, body, fmt


def characters_billed(model_id: str, credits: int | None) -> int | None:
    """``character-cost`` counts credits; dollars are billed per character. ``None``: the factor is not known."""
    m = DOCUMENTED.get(model_id)
    f = 1.0 if m is None else m.credits_per_character
    return None if credits is None or not f else math.ceil(credits / f)


# ---- client ----------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class TtsResult:
    audio: bytes = field(repr=False)
    request_id: str | None
    character_cost: int | None


@dataclass(frozen=True)
class VoiceInfo:
    voice_id: str
    name: str
    category: str | None
    verified_languages: tuple[tuple[str, str | None], ...]   # (language, model_id)
    # what the answer says about the right to use the voice (None: it says nothing)
    shared: bool = False                      # from the Voice Library: its owner can withdraw it
    notice_days: int | None = None
    ends_at_unix: int | None = None           # when it stops being usable
    tiers: tuple[str, ...] = ()               # plans it is available on
    preview_url: str | None = None
    rate: float | None = None                 # factor on the usual price that its owner set; None: not named


@dataclass(frozen=True)
class ModelInfo:
    model_id: str
    can_do_text_to_speech: bool
    languages: tuple[str, ...]
    maximum_text_length_per_request: int | None
    character_cost_multiplier: float | None
    name: str = ""
    description: str = ""
    needs_access: bool = False


class Plan(NamedTuple):
    """What ``GET /v1/user/subscription`` says and is kept: the plan and the credits, no account data."""

    plan: str | None
    status: str | None
    used: int | None = None            # documented name: character_count
    allowed: int | None = None         # character_limit
    resets_at_unix: int | None = None  # next_character_count_reset_unix


def plan_of(obj: Mapping[str, Any]) -> Plan:
    def whole(k: str) -> int | None:
        v = obj.get(k)
        return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None

    return Plan(_safe(obj.get("tier")), _safe(obj.get("status")), whole("character_count"), whole("character_limit"),
                whole("next_character_count_reset_unix"))


def models_of(rows: Any) -> list[ModelInfo]:
    if not isinstance(rows, list):
        raise ProviderError(ErrorKind.RESPONSE_INVALID, "models response is not a list")
    out = []
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("model_id"), str) or not _TOKEN.match(r["model_id"]):
            continue
        mx = r.get("maximum_text_length_per_request")
        mult = (r.get("model_rates") or {}).get("character_cost_multiplier") \
            if isinstance(r.get("model_rates"), dict) else None
        out.append(ModelInfo(
            model_id=r["model_id"], can_do_text_to_speech=r.get("can_do_text_to_speech") is True,
            languages=tuple(str(x.get("language_id"))[:16] for x in r.get("languages") or []
                            if isinstance(x, dict) and x.get("language_id")),
            maximum_text_length_per_request=mx if isinstance(mx, int) and not isinstance(mx, bool) and mx > 0 else None,
            character_cost_multiplier=float(mult) if isinstance(mult, (int, float)) and not isinstance(mult, bool)
            and math.isfinite(mult) and mult >= 0 else None, name=str(r.get("name") or "")[:200],
            description=str(r.get("description") or "")[:1000], needs_access=r.get("requires_alpha_access") is True))
    return out


class ElevenLabsClient:
    """Low-level client. ``text_to_speech`` is charge-bearing (adapter only); ``get_voice`` / ``list_models`` are free
    reads that are still real network calls: only a human runs them (``./dev.sh elevenlabs`` readiness procedures)."""

    def __init__(self, config: ElevenLabsAdapterConfig, *, transport: Transport | None = None,
                 environ: Mapping[str, str] | None = None):
        self.config = config
        self._transport = transport or StdlibTransport()
        env = os.environ if environ is None else environ
        key = env.get(config.api_key_ref.env_var or "") if config.api_key_ref.env_var else None
        self.configured = bool(key)
        self._headers: Callable[[], dict[str, str]] = lambda k=key: {"xi-api-key": k or ""}

    def __repr__(self) -> str:
        return f"ElevenLabsClient(base_url={self.config.base_url!r}, configured={self.configured})"

    def _send(self, method: str, path: str, *, body: dict[str, Any] | None, accept: str, max_bytes: int,
              charge_bearing: bool) -> HttpResponse:
        if not self.configured:
            raise ProviderError(ErrorKind.AUTHENTICATION, "elevenlabs API key is not configured")
        url = self.config.base_url + path
        if urlsplit(url).scheme != "https":
            raise ProviderError(ErrorKind.INVALID_REQUEST, "only https is allowed")
        headers = {**self._headers(), "Accept": accept}
        if body is not None:
            headers["Content-Type"] = "application/json"
        payload = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8") if body else None
        try:
            resp = self._transport.request(method, url, headers=headers, body=payload,
                                           connect_timeout_s=self.config.connect_timeout_s,
                                           read_timeout_s=self.config.read_timeout_s, max_bytes=max_bytes)
        except TransportError as e:
            if e.phase == "connect":
                raise ProviderError(ErrorKind.CONNECT_TIMEOUT, "elevenlabs connection failed before sending") from None
            raise ProviderError(ErrorKind.READ_TIMEOUT, "elevenlabs timeout after the request was sent",
                                charge=ChargeStatus.POSSIBLE if charge_bearing else ChargeStatus.NONE) from None
        if not 200 <= resp.status < 300:
            err = classify_http(resp)
            if not charge_bearing and err.charge is not ChargeStatus.NONE:
                err = ProviderError(err.kind, err.message, http_status=err.http_status, retry_after_s=err.retry_after_s,
                                    provider_request_ref=err.provider_request_ref, provider_code=err.provider_code)
            raise err
        return resp

    def text_to_speech(self, path: str, body: dict[str, Any], *, accept: str) -> TtsResult:
        resp = self._send("POST", path, body=body, accept=accept, max_bytes=self.config.max_audio_bytes,
                          charge_bearing=True)
        return TtsResult(audio=resp.body, request_id=_safe_header(resp.headers, "request-id"),
                         character_cost=character_cost(resp.headers))

    # -- free reads (readiness procedures; never called by tests against a network) --
    def get_voice(self, voice_id: str) -> VoiceInfo:
        if not _TOKEN.match(voice_id):
            raise ProviderError(ErrorKind.INVALID_REQUEST, "invalid voice id")
        resp = self._send("GET", f"/v1/voices/{quote(voice_id, safe='')}", body=None, accept="application/json",
                          max_bytes=1024 * 1024, charge_bearing=False)
        obj = _obj(resp.body)
        vid = obj.get("voice_id")
        if vid != voice_id:
            raise ProviderError(ErrorKind.RESPONSE_INVALID, "voice response does not name the requested voice")
        langs = tuple((str(x.get("language") or "")[:16], _safe(x.get("model_id")))
                      for x in obj.get("verified_languages") or [] if isinstance(x, dict))
        sh = obj.get("sharing") if isinstance(obj.get("sharing"), dict) else {}

        def whole(v: Any) -> int | None:
            return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None

        url, factor = obj.get("preview_url"), sh.get("rate")
        return VoiceInfo(voice_id=vid, name=str(obj.get("name") or "")[:200], category=_safe(obj.get("category")),
                         verified_languages=langs, shared=bool(sh), notice_days=whole(sh.get("notice_period")),
                         ends_at_unix=whole(sh.get("disable_at_unix")),
                         tiers=tuple(t for t in obj.get("available_for_tiers") or [] if _safe(t))
                         if isinstance(obj.get("available_for_tiers"), list) else (),
                         preview_url=url if isinstance(url, str) and url.startswith("https://") and len(url) <= 2000 else None,
                         rate=float(factor) if isinstance(factor, (int, float)) and not isinstance(factor, bool) and factor > 0
                         else None)

    def account_voices(self, *, max_pages: int = 50) -> tuple[set[str], bool]:
        """(the ids of the account's voices, whether that is all of them): ``GET /v2/voices``, 100 a page. The answer is
        matched here: how the documented ``voice_ids`` filter encodes a list is not documented."""
        found: set[str] = set()
        token: str | None = None
        for _ in range(max_pages):
            obj = _obj(self._send("GET", "/v2/voices?page_size=100&include_total_count=false"
                                  + (f"&next_page_token={quote(token, safe='')}" if token else ""), body=None,
                                  accept="application/json", max_bytes=8 * 1024 * 1024, charge_bearing=False).body)
            rows = obj.get("voices")
            if not isinstance(rows, list):
                raise ProviderError(ErrorKind.RESPONSE_INVALID, "the voice list has an unexpected shape")
            found |= {r["voice_id"] for r in rows if isinstance(r, dict) and isinstance(r.get("voice_id"), str)
                      and _TOKEN.match(r["voice_id"])}
            token = obj.get("next_page_token")
            if not obj.get("has_more") or not isinstance(token, str) or not token:
                return found, obj.get("has_more") is not True
        return found, False

    def subscription(self) -> Plan:
        """Plan, status and credits of the account: ``GET /v1/user/subscription``. Nothing else of the answer is kept."""
        obj = _obj(self._send("GET", "/v1/user/subscription", body=None, accept="application/json",
                              max_bytes=1024 * 1024, charge_bearing=False).body)
        return plan_of(obj)

    def list_models(self) -> list[ModelInfo]:
        resp = self._send("GET", "/v1/models", body=None, accept="application/json", max_bytes=2 * 1024 * 1024,
                          charge_bearing=False)
        try:
            rows = json.loads(resp.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ProviderError(ErrorKind.RESPONSE_INVALID, "models response is not JSON") from None
        return models_of(rows)


def _obj(body: bytes) -> dict[str, Any]:
    try:
        obj = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ProviderError(ErrorKind.RESPONSE_INVALID, "response is not JSON") from None
    if not isinstance(obj, dict):
        raise ProviderError(ErrorKind.RESPONSE_INVALID, "response is not an object")
    return obj


def _safe(v: Any) -> str | None:
    s = None if v is None else str(v)
    return s if s is not None and _SAFE.match(s) else None


def voice_check(info: VoiceInfo, *, language: str, model_id: str) -> list[str]:
    """Readiness verdict for a fetched voice (pure; used by the human-run procedure)."""
    probs = []
    if info.verified_languages and not any(lang.split("-")[0] == language and (m in (None, model_id))
                                           for lang, m in info.verified_languages):
        probs.append(f"VOICE_LANGUAGE_UNVERIFIED: voice lists no verified {language!r} for {model_id}")
    return probs


def model_check(models: list[ModelInfo], *, model_id: str, languages: list[str]) -> list[str]:
    """Readiness verdict for the fetched model list (pure)."""
    m = next((x for x in models if x.model_id == model_id), None)
    if m is None:
        return [f"MODEL_NOT_LISTED: {model_id}"]
    probs = []
    if not m.can_do_text_to_speech:
        probs.append(f"MODEL_NOT_TTS: {model_id}")
    for lang in languages:
        if not any(x.split("-")[0].lower() == lang for x in m.languages):
            probs.append(f"MODEL_LANGUAGE_MISSING: {model_id} does not list {lang!r}")
    if m.maximum_text_length_per_request is not None and m.maximum_text_length_per_request < \
            MODEL_CHAR_LIMITS.get(model_id, 0):
        probs.append("MODEL_LIMIT_LOWER_THAN_DOCUMENTED: lower max_chars_per_request accordingly")
    return probs


# ---- adapter ---------------------------------------------------------------------------------------------------------
class ElevenLabsAdapter:
    """One attempt per ``execute``; never retries internally. ``synthetic=True`` only with a mock transport (tests and
    sandbox demos): then every output is labelled synthetic and can never satisfy a gate."""

    supported_operations = SUPPORTED

    def __init__(self, config: ElevenLabsAdapterConfig | None = None, *, client: ElevenLabsClient | None = None,
                 asset_sink: AssetSink | None = None, environ: Mapping[str, str] | None = None,
                 synthetic: bool = False, clock: Callable[[], float] | None = None,
                 asset_store: MockAssetStore | None = None, sleeper: Callable[[float], None] | None = None):
        self.config = config or ElevenLabsAdapterConfig()
        self._sleep = sleeper or time.sleep
        self.provider_id = self.config.provider_id
        self.synthetic = synthetic
        self.client = client or ElevenLabsClient(self.config, environ=environ)
        self._store = (asset_store or MockAssetStore(synthetic=synthetic, max_bytes=self.config.max_audio_bytes)) \
            if asset_sink is None else None
        self._sink: AssetSink = asset_sink or self._store.sink  # type: ignore[union-attr]
        self._clock = clock or time.monotonic
        self.last_error_kind: str | None = None

    def __repr__(self) -> str:
        return f"ElevenLabsAdapter(enabled={self.config.enabled}, configured={self.client.configured})"

    @property
    def asset_reader(self) -> Callable[[MediaAssetRef], bytes] | None:
        return self._store.reader if self._store is not None else None

    def health(self) -> dict[str, Any]:
        return {"configured": self.client.configured, "enabled": self.config.enabled, "model_id": self.config.model_id,
                "languages": sorted(self.config.voice_ids), "output_format": self.config.output_format,
                "last_error_kind": self.last_error_kind, "synthetic": self.synthetic}

    def execute(self, request: ProviderRequest, *, timeout_s: float, cancel: CancelToken) -> ProviderResponse:
        try:
            return self._execute(request, timeout_s=timeout_s, cancel=cancel)
        except ProviderError as e:
            self.last_error_kind = e.kind.value
            raise

    def _execute(self, request: ProviderRequest, *, timeout_s: float, cancel: CancelToken) -> ProviderResponse:
        if not self.config.enabled:
            raise ProviderError(ErrorKind.PROVIDER_DISABLED, "elevenlabs adapter is disabled")
        if request.operation not in SUPPORTED:
            raise ProviderError(ErrorKind.UNSUPPORTED, f"elevenlabs does not support {request.operation.value}")
        if not self.client.configured:
            raise ProviderError(ErrorKind.AUTHENTICATION, "elevenlabs API key is not configured")
        if request.operation is not Operation.SPEECH:
            from brain_nexus.connectors.adapters import elevenlabs_flows as flows

            return flows.execute(self.client, request, self._sink, timeout_s=timeout_s, cancel=cancel, synthetic=self.synthetic, clock=self._clock,
                                 sleep=self._sleep)
        path, body, fmt = build_tts(request, self.config)
        if cancel.cancelled:
            raise ProviderError(ErrorKind.CANCELLED, "cancelled before send")
        t0 = self._clock()
        res = self.client.text_to_speech(path, body, accept=mime_for_format(fmt))
        # from here the provider answered 200: it has charged (CONFIRMED) whatever happens to the bytes
        if (why := audio_problem(res.audio, fmt, max_bytes=self.config.max_audio_bytes)) is not None:
            raise ProviderError(ErrorKind.RESPONSE_INVALID, f"elevenlabs audio invalid: {why}",
                                charge=ChargeStatus.CONFIRMED, provider_request_ref=res.request_id)
        if res.request_id is None and not self.synthetic:
            raise ProviderError(ErrorKind.RESPONSE_INVALID, "elevenlabs answer has no request-id (reconciliation)",
                                charge=ChargeStatus.CONFIRMED)
        mime = mime_for_format(fmt)
        asset = self._sink(res.audio, mime, {"duration_ms": estimate_duration_ms(res.audio, fmt),
                                             "provider_id": self.provider_id, "model_id": body["model_id"],
                                             "request_id": res.request_id or "mock-request",
                                             "synthetic": self.synthetic})
        # character accounting: provider-reported ``character-cost`` (credits) when present, else UNKNOWN (the gateway then
        # keeps the reserved per-character estimate, never 0)
        units = characters_billed(body["model_id"], res.character_cost)
        return ProviderResponse(
            idempotency_key=request.idempotency_key, provider_id=self.provider_id, model_id=body["model_id"],
            operation=Operation.SPEECH, asset=asset,
            output_json={"output_format": fmt, "characters_sent": len(request.input_texts[0]),
                         "character_cost_reported": res.character_cost, "synthetic": self.synthetic},
            usage=Usage(input_units=units, output_units=0 if units is not None else None, cost_status="ESTIMATED"),
            provider_request_ref=res.request_id, latency_ms=int((self._clock() - t0) * 1000),
            synthetic=self.synthetic)


__all__ = [
    "ElevenLabsAdapter", "ElevenLabsAdapterConfig", "ElevenLabsClient", "elevenlabs_config_from", "build_tts",
    "classify_http", "audio_problem", "estimate_duration_ms", "sniff_audio", "mime_for_format", "character_cost",
    "voice_check", "model_check", "models_of", "plan_of", "Plan", "VoiceInfo", "ModelInfo", "TtsResult", "PROVIDER_ID", "DEFAULT_MODEL_ID",
    "MODEL_CHAR_LIMITS", "OUTPUT_FORMATS", "VERIFIED_MODEL_LANGUAGES",
]
