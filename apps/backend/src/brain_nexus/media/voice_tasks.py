"""ElevenLabs narration task preparation, voice consent and the narration audio cache (Mission 39 lane E, sandbox).

Builds ``ProviderRequest`` specs (``Operation.SPEECH``, provider ``elevenlabs``). Never calls a provider and never
builds an adapter: ``provider_tasks.submit`` hands the request to ``ProviderGateway.execute`` (ADR-0017 order: scope,
kill switch, idempotency, approval, route, rate, budget reservation BEFORE the call, activation records).

* **Voice selection** is deterministic: an automation/brand override (``provider_pipeline``) wins, else the configured
  voice for the script language (``ELEVENLABS_VOICE_ID_EN`` / ``_HI`` defaults), else HELD. No voice is invented.
* **Voice consent** mirrors the HeyGen avatar registry: an owner-recorded entry per voice, covering the brand, the
  language and the use, unexpired and not revoked, recorded by a named human (never an AI identity). Checked at EVERY
  submission and again before a cached narration is reused. The registry is git-ignored local data
  (``.local/elevenlabs_voices.json``; template ``apps/backend/config/elevenlabs_voices.example.json``).
* **Segmentation** within the documented per-request character limit (``eleven_multilingual_v2``: 10,000) and the
  configured lower ceiling (default 5,000), at sentence ends then word boundaries; nothing is lost.
* **Billable key** = hash over (tenant, brand, provider, text, voice, model, settings): two tasks that would produce
  the same audio share one key, so the gateway never pays twice (replay), and the cache can reuse the stored audio.
* **Narration cache** (``VoiceCache``): billable key -> stored brand asset (sha256). Reuse only while the voice
  consent is still in force and the asset's rights record is not EXPIRED/RESTRICTED (``media.rights``).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.connectors.provider_types import Operation, ProviderRequest
from brain_nexus.media.provider_tasks import PreparedTask, _pieces
from brain_nexus.media.video_tasks import recorder_is_ai
from brain_nexus.media.voice_direction import Direction

PROVIDER_ID = "elevenlabs"
TYPICAL_CHARS_PER_S = 14.0     # planning figure (narration pace), never a cost bound
MIN_CHARS_PER_S = 8.0          # conservative pace for the upper duration bound
_ID = r"^[A-Za-z0-9_-]{1,128}$"
VoiceUse = Literal["narration", "short_narration", "presenter_audio"]


# ---- consent ---------------------------------------------------------------------------------------------------------
class VoiceConsent(BaseModel):
    """One owner-recorded consent / licence for a provider voice."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    voice_id: str = Field(pattern=_ID)
    consent_ref: str = Field(min_length=3, max_length=200)   # non-secret reference to the signed consent / licence
    subject: Literal["self", "employee", "contractor", "provider_library"]  # provider_library = premade voice terms
    recorded_by: str = Field(min_length=2, max_length=120)      # named human; never an AI identity
    brands: tuple[str, ...] = Field(min_length=1)               # no wildcard
    languages: tuple[str, ...] = Field(min_length=1)            # two-letter codes the consent covers
    allowed_uses: tuple[VoiceUse, ...] = ("narration",)
    expires_on: date
    revoked_on: date | None = None
    revoked_reason: str | None = Field(default=None, max_length=200)


def consent_problem(voice_id: str, *, brand_id: str, language: str, use: str,
                    consents: Mapping[str, VoiceConsent] | None, as_of: date | None = None) -> str | None:
    """``None`` if an in-force owner consent covers (voice, brand, language, use) on ``as_of``; else a reason code."""
    c = (consents or {}).get(voice_id)
    today = as_of or date.today()
    lang = language.split("-")[0]
    if c is None:
        return "VOICE_CONSENT_MISSING: no consent for this voice stands: none is recorded, or it was withdrawn (none is assumed)"
    if recorder_is_ai(c.recorded_by):
        return "VOICE_CONSENT_RECORDER: consent must be recorded by a named human, not an AI identity"
    if c.revoked_on is not None and c.revoked_on <= today:
        return "VOICE_CONSENT_REVOKED: the consent was revoked; no further use"
    if c.expires_on < today:
        return "VOICE_CONSENT_EXPIRED: the recorded consent is no longer in force"
    if brand_id not in c.brands:
        return "VOICE_CONSENT_BRAND: the consent does not cover this brand"
    if lang not in c.languages:
        return "VOICE_CONSENT_LANGUAGE: the consent does not cover this language"
    if use not in c.allowed_uses:
        return "VOICE_USE_NOT_COVERED: the consent does not cover this use"
    return None


def consents_path() -> Path:
    from brain_nexus.config.environment import REPO_ROOT

    raw = os.environ.get("BN_ELEVENLABS_VOICES")
    return Path(raw) if raw else REPO_ROOT / ".local" / "elevenlabs_voices.json"


def load_consents(path: Path | None = None) -> dict[str, VoiceConsent]:
    """Read the git-ignored voice consent registry (absent => empty => every real request HELD)."""
    p = path or consents_path()
    if not p.is_file():
        return {}
    raw = json.loads(p.read_text(encoding="utf-8"))
    items = raw.get("voices") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        raise ValueError("voice consent registry must be {\"voices\": [...]}")
    out: dict[str, VoiceConsent] = {}
    for it in items:
        c = VoiceConsent.model_validate(it)
        if recorder_is_ai(c.recorded_by):
            raise ValueError("voice consent must be recorded by a named human")
        if c.voice_id in out:
            raise ValueError("duplicate voice consent entry")
        out[c.voice_id] = c
    return out


def load_consents_safe(path: Path | None = None) -> dict[str, VoiceConsent]:
    try:
        return load_consents(path)
    except (ValueError, OSError):
        return {}  # an invalid registry is no consent (fail closed)


# ---- voice selection -------------------------------------------------------------------------------------------------
def select_voice(language: str, *, voice_ids: Mapping[str, str], brand_voices: Mapping[str, str] | None = None,
                 explicit: str | None = None) -> tuple[str | None, str]:
    """(voice_id, source). Precedence: explicit request > brand/automation override > configured language default."""
    lang = language.split("-")[0]
    if explicit:
        return explicit, "request"
    if brand_voices and brand_voices.get(lang):
        return brand_voices[lang], "brand_override"
    if voice_ids.get(lang):
        return voice_ids[lang], "language_default"
    return None, "none"


# ---- segmentation ------------------------------------------------------------------------------------------------------
def segment_script(texts: Sequence[str], *, max_chars: int) -> list[str]:
    """Group script segments into request-sized texts (<= ``max_chars``), keeping segment boundaries when they fit
    and splitting an oversize one at sentence ends, then words. Deterministic; whitespace-normalized; lossless."""
    if not 1 <= max_chars <= 10_000:
        raise ValueError("max_chars must be 1..10000 (documented eleven_multilingual_v2 limit)")
    out: list[str] = []
    cur: list[str] = []
    for t in texts:
        for piece in _pieces(t, max_chars):
            if cur and len(" ".join(cur)) + 1 + len(piece) > max_chars:
                out.append(" ".join(cur))
                cur = []
            cur.append(piece)
    if cur:
        out.append(" ".join(cur))
    return out


def estimate_duration_s(chars: int, *, speed: float = 1.0) -> dict[str, float]:
    """Planning (typical) and conservative (upper) narration duration for ``chars`` characters."""
    s = max(0.5, speed)
    return {"typical_s": round(chars / (TYPICAL_CHARS_PER_S * s), 1),
            "upper_s": float(math.ceil(chars / (MIN_CHARS_PER_S * s)) + 1)}


# ---- tasks -------------------------------------------------------------------------------------------------------------
class NarrationTask(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
    script: str = Field(min_length=1, max_length=10_000)
    language: str = Field(default="en", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    voice_id: str | None = Field(default=None, pattern=_ID)     # explicit; else brand override / language default
    use: VoiceUse = "narration"
    voice_settings: dict[str, Any] = Field(default_factory=dict)
    direction: Direction = Direction()                          # pace, delivery and pronunciations of the run's choice
    variant: int = Field(default=0, ge=0, le=99)                # deliberate re-take of identical audio


def billable_key(tenant_id: str, brand_id: str, *, text: str, voice_id: str, model_id: str,
                 settings: Mapping[str, Any], provider_id: str = PROVIDER_ID) -> str:
    """Idempotency key per billable audio (NOT per task id)."""
    canon = json.dumps({"t": tenant_id, "b": brand_id, "p": provider_id,
                        "s": hashlib.sha256(text.encode("utf-8")).hexdigest(), "v": voice_id, "m": model_id,
                        "o": dict(settings)}, sort_keys=True, separators=(",", ":"), default=str)
    return f"media:speech:{hashlib.sha256(canon.encode()).hexdigest()[:40]}"


def render_settings(task: NarrationTask, *, output_format: str, locators: Sequence[Mapping[str, str]] = ()
                    ) -> dict[str, Any]:
    """Every request field that changes the billable audio, besides text, voice and model. Deterministic."""
    return {"language": task.language.split("-")[0], "voice_settings": dict(sorted(task.voice_settings.items())),
            "output_format": output_format, "locators": [dict(sorted(x.items())) for x in locators],
            "variant": task.variant}


def _config(environ: Mapping[str, str] | None = None) -> Any:
    """The adapter's non-secret config from the local provider config (absent => defaults; invalid => None)."""
    from brain_nexus.connectors.adapters.elevenlabs_adapter import elevenlabs_config_from
    from brain_nexus.connectors.provider_setup import provider_config_path

    env = os.environ if environ is None else environ
    path = provider_config_path(env)
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        return elevenlabs_config_from(data, environ=env)
    except (ValueError, OSError):
        return None


def settled_model(wanted: str | None, *, language: str, characters: int, config: Any = None) -> str | None:
    """A model id for "automatic" where no run holds a stored choice: only the model of the settings is known to be in the
    account there, so nothing else is ordered on a guess."""
    from brain_nexus.connectors import speech_models as sm

    if wanted != sm.AUTOMATIC:
        return wanted
    return sm.choose(wanted, language=language, characters=characters, simulated=False,
                     default=config.model_id if config is not None else sm.DEFAULT).model_id


def prepare_narration(task: NarrationTask, *, tenant_id: str, brand_id: str, correlation_id: str,
                      config: Any = None, consents: Mapping[str, VoiceConsent] | None = None,
                      brand_voices: Mapping[str, str] | None = None, as_of: date | None = None,
                      run_id: str | None = None, model_id: str | None = None) -> list[PreparedTask]:
    """One PREPARED request per segment, or a single HELD task with a reason code. Deterministic. ``model_id``: the speech
    model of the preferences; the gateway asks for its own activation and rate."""
    cfg = config if config is not None else _config()
    model_id = settled_model(model_id, language=task.language, characters=len(task.script), config=cfg)
    other = model_id if cfg is not None and model_id and model_id != cfg.model_id else None
    if other:
        cfg = replace(cfg, model_id=other)
    if cfg is None:
        return [PreparedTask(task_id=task.task_id, status="HELD",
                             reason="PROVIDER_CONFIG_INVALID: providers.elevenlabs could not be read (fail closed)")]
    lang = task.language.split("-")[0]
    if lang not in cfg.languages_for():
        return [PreparedTask(task_id=task.task_id, status="HELD",
                             reason=f"LANGUAGE_UNVERIFIED: {lang!r} is not verified for {cfg.model_id}")]
    voice, source = select_voice(task.language, voice_ids=cfg.voice_ids, brand_voices=brand_voices,
                                 explicit=task.voice_id)
    if voice is None:
        return [PreparedTask(task_id=task.task_id, status="HELD",
                             reason=f"VOICE_PENDING_OWNER: no configured voice for {lang!r} (none is invented)")]
    if (why := consent_problem(voice, brand_id=brand_id, language=task.language, use=task.use, consents=consents,
                               as_of=as_of)) is not None:
        return [PreparedTask(task_id=task.task_id, status="HELD", reason=why)]
    limit = cfg.char_limit()
    if limit is None:
        return [PreparedTask(task_id=task.task_id, status="HELD",
                             reason=f"MODEL_LIMIT_UNKNOWN: {cfg.model_id} has no documented character limit")]
    if not task.direction.plain:  # only what the voice reads changes; the script of the task stays the script
        task = task.model_copy(update={"script": task.direction.spoken(task.script), "voice_settings": {
            **task.direction.settings(cfg.model_id), **task.voice_settings}})
    texts = segment_script([task.script], max_chars=limit)
    settings = render_settings(task, output_format=cfg.output_format, locators=cfg.pronunciation_locators)
    out: list[PreparedTask] = []
    for i, text in enumerate(texts, start=1):
        key = billable_key(tenant_id, brand_id, text=text, voice_id=voice, model_id=cfg.model_id, settings=settings)
        opts: dict[str, Any] = {"voice_id": voice, "voice": voice, "language": task.language,
                                "output_format": cfg.output_format, "media_purpose": task.use,
                                "voice_source": source}
        if task.voice_settings:
            opts["voice_settings"] = dict(task.voice_settings)
        req = ProviderRequest(idempotency_key=key, correlation_id=correlation_id, tenant_id=tenant_id,
                              brand_id=brand_id, provider_id=PROVIDER_ID, operation=Operation.SPEECH, model_id=other,
                              input_texts=(text,), max_output_units=max(1, len(text)), options=opts, run_id=run_id)
        tid = task.task_id if len(texts) == 1 else f"{task.task_id[:58]}-s{i:02d}"
        out.append(PreparedTask(task_id=tid, status="PREPARED",
                                reason=f"segment {i}/{len(texts)} prepared ({len(text)} chars, voice {source})",
                                request=req, spec_sha256=key.split(":")[-1]))
    return out


# ---- narration cache ---------------------------------------------------------------------------------------------------
class CacheEntry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    billable_key: str
    asset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    mime_type: str
    duration_ms: int | None = None
    voice_id: str
    model_id: str
    language: str
    characters: int
    provider_request_ref: str | None = None
    recorded_at: str
    synthetic: bool


_SAFE_SEG = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


class VoiceCache:
    """Per (tenant, brand) JSON index in the folder of the production runs, which every program shares and the backup holds
    (Mission 46; before: ``.local/voice_cache``, still read), or in ``BN_VOICE_CACHE_DIR``. Holds hashes and ids only (no audio,
    no text, no secret); the audio lives in the brand media store."""

    _lock = threading.Lock()

    def __init__(self, root: Path | None = None):
        self.older: Path | None = None  # where the list lay before
        if root is None:
            from brain_nexus.config.environment import REPO_ROOT

            raw, runs, local = os.environ.get("BN_VOICE_CACHE_DIR"), os.environ.get("BN_PRODUCTION_RUNS_DIR"), REPO_ROOT / ".local" / "voice_cache"
            root = Path(raw) if raw else Path(runs) / "voice_cache" if runs else local
            self.older = local if not raw and runs else None
        self.root = root

    def _path(self, tenant_id: str, brand_id: str) -> Path:
        if not (_SAFE_SEG.match(tenant_id) and _SAFE_SEG.match(brand_id)):
            raise ValueError("tenant/brand id not usable as a cache path segment")
        return self.root / tenant_id / f"{brand_id}.json"

    def _read(self, tenant_id: str, brand_id: str) -> dict[str, Any]:
        p = self._path(tenant_id, brand_id)
        if not p.is_file() and self.older is not None:  # the next writing puts all of it into the new place
            p = self.older / p.relative_to(self.root)
        if not p.is_file():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return {}
        return data if isinstance(data, dict) else {}

    def get(self, tenant_id: str, brand_id: str, key: str) -> CacheEntry | None:
        raw = self._read(tenant_id, brand_id).get(key)
        try:
            return CacheEntry.model_validate(raw) if raw else None
        except ValueError:
            return None

    def voices_of(self, tenant_id: str, brand_id: str, sha256: str) -> set[str]:
        """The voices that speak in this stored audio."""
        return {str(e["voice_id"]) for e in self._read(tenant_id, brand_id).values()
                if isinstance(e, dict) and e.get("asset_sha256") == sha256 and e.get("voice_id")}

    def put(self, tenant_id: str, brand_id: str, entry: CacheEntry) -> None:
        if entry.synthetic:
            return  # a synthetic/mock answer is never cached as a reusable voice
        with self._lock:
            data = self._read(tenant_id, brand_id)
            data[entry.billable_key] = entry.model_dump(mode="json")
            p = self._path(tenant_id, brand_id)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, sort_keys=True, indent=1), encoding="utf-8")
            tmp.replace(p)

    def evict(self, tenant_id: str, brand_id: str, key: str) -> bool:
        with self._lock:
            data = self._read(tenant_id, brand_id)
            if data.pop(key, None) is None:
                return False
            p = self._path(tenant_id, brand_id)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(data, sort_keys=True, indent=1), encoding="utf-8")
            return True


def reuse_problem(entry: CacheEntry, *, store: Any, tenant_id: str, brand_id: str, brand_language_use: tuple[str, str],
                  consents: Mapping[str, VoiceConsent] | None, as_of: date | None = None) -> str | None:
    """None when a cached narration may be reused for (brand, language, use); else why not."""
    language, use = brand_language_use
    if (why := consent_problem(entry.voice_id, brand_id=brand_id, language=language, use=use, consents=consents,
                               as_of=as_of)) is not None:
        return why
    try:
        rec = store.head(tenant_id, brand_id, entry.asset_sha256)
    except Exception:  # noqa: BLE001 - missing / unreadable => regenerate (never assume)
        return "CACHE_ASSET_MISSING: the stored audio is no longer in the brand store"
    prov = getattr(rec, "provenance", None)
    if prov is None or getattr(prov, "license_status", None) in ("EXPIRED", "RESTRICTED"):
        return "CACHE_RIGHTS: the stored audio's rights record does not permit reuse"
    if getattr(prov, "synthetic", False):
        return "CACHE_SYNTHETIC: a synthetic asset is never reused as a voice"
    return None


def cache_entry(key: str, *, sha256: str, mime: str, duration_ms: int | None, request: ProviderRequest,
                model_id: str, provider_request_ref: str | None, synthetic: bool) -> CacheEntry:
    return CacheEntry(billable_key=key, asset_sha256=sha256, mime_type=mime, duration_ms=duration_ms,
                      voice_id=str(request.options.get("voice_id")), model_id=model_id,
                      language=str(request.options.get("language", "en")).split("-")[0],
                      characters=len(request.input_texts[0]), provider_request_ref=provider_request_ref,
                      recorded_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), synthetic=synthetic)


# ---- narration run (one prepared segment through the gateway, with cache reuse) ------------------------------------
def gateway_reader(gateway: Any, provider_id: str = PROVIDER_ID) -> Any:
    """The bytes behind a real answer: the adapter that got it, else the paid files kept on disk (an answer of an earlier
    process), or None."""
    a = (getattr(gateway, "_real_adapters", None) or {}).get(provider_id)
    got = getattr(a, "asset_reader", None) if a is not None else None
    return got if got is not None else getattr(getattr(gateway, "paid_files", None), "reader", None)


def run_narration(gateway: Any, principal: Any, prepared: PreparedTask, *, store: Any, tenant_id: str,
                  brand_id: str, cache: VoiceCache | None, consents: Mapping[str, VoiceConsent] | None,
                  use: str = "narration", as_of: date | None = None, reader: Any = None) -> dict[str, Any]:
    """Result dict (the ``pipelines._submit`` shape) for one segment. Order: HELD -> consent re-check -> cache reuse
    (no request) -> gateway (the budget is reserved there BEFORE the call) -> store + cache the non-synthetic audio.
    Never re-sends an UNCERTAIN request: the gateway answers a repeat with HOLD."""
    from brain_nexus.connectors.provider_types import MediaAssetRef, MediaKind
    from brain_nexus.media import provider_assets as pa
    from brain_nexus.media.provider_tasks import submit

    base = {"operation": "speech", "task_id": prepared.task_id, "prepared": prepared.status,
            "spec_sha256": prepared.spec_sha256, "used_in_render": False, "cached": False}
    req = prepared.request
    if req is None:
        return {**base, "decision": "HOLD", "reason": prepared.reason, "asset": None, "synthetic": True}
    lang = str(req.options.get("language", "en"))
    voice = str(req.options.get("voice_id"))
    if (why := consent_problem(voice, brand_id=brand_id, language=lang, use=use, consents=consents,
                               as_of=as_of)) is not None:
        return {**base, "decision": "HOLD", "reason": why, "asset": None, "synthetic": True}
    key = req.idempotency_key
    if cache is not None and (hit := cache.get(tenant_id, brand_id, key)) is not None:
        why = reuse_problem(hit, store=store, tenant_id=tenant_id, brand_id=brand_id,
                            brand_language_use=(lang, use), consents=consents, as_of=as_of)
        if why is None:
            ref = MediaAssetRef(asset_id=f"cached-{hit.asset_sha256[:32]}", kind=MediaKind.AUDIO,
                                mime_type=hit.mime_type, sha256=hit.asset_sha256,
                                byte_size=store.head(tenant_id, brand_id, hit.asset_sha256).byte_size,
                                storage_ref=f"mock://assets/{hit.asset_sha256}", duration_ms=hit.duration_ms,
                                provider_id=PROVIDER_ID, model_id=hit.model_id,
                                request_id=hit.provider_request_ref or "cached", synthetic=False)
            return {**base, "decision": "ALLOW", "reason": "CACHE_REUSED: identical billable narration already stored",
                    "error_kind": None, "asset": ref.model_dump(mode="json"), "synthetic": False, "cached": True}
        base["cache_miss_reason"] = why
    res = submit(gateway, principal, prepared)
    out = {**base, **res}
    asset = res.get("asset")
    if res.get("synthetic", True) or not asset or res.get("decision") != "ALLOW":
        return out
    read = reader or gateway_reader(gateway)
    if read is None:
        return {**out, "note": "provider audio not readable in this process (cache not recorded)"}
    ref = MediaAssetRef.model_validate(asset)
    data = read(ref)
    if hashlib.sha256(data).hexdigest() != ref.sha256:
        return {**out, "decision": "ERROR", "reason": "ASSET_HASH_MISMATCH: speech bytes do not match the reference"}
    pref = pa.ProviderRef(provider_id=PROVIDER_ID, model_id=str(ref.model_id), request_ref=str(ref.request_id))
    rec = store.put(tenant_id, brand_id, data, pa.provider_provenance(pref),
                    label=pa.provider_label("speech", pref))
    if cache is not None:
        cache.put(tenant_id, brand_id, cache_entry(key, sha256=rec.sha256, mime=ref.mime_type,
                                                   duration_ms=ref.duration_ms, request=req, model_id=str(ref.model_id),
                                                   provider_request_ref=ref.request_id, synthetic=False))
    return {**out, "stored_sha256": rec.sha256}


def store_reader(store: Any, tenant_id: str, brand_id: str, fallback: Any = None) -> Any:
    """Reader that serves brand-store audio (cache hits), else the adapter's reader."""
    def read(ref: Any) -> bytes:
        try:
            return store.get(tenant_id, brand_id, ref.sha256)
        except Exception:  # noqa: BLE001 - not in the brand store: the adapter's own reader
            if fallback is None:
                raise
            return fallback(ref)

    return read


# ---- audio probe (existing FFmpeg tooling) ---------------------------------------------------------------------------
def probe_audio(data: bytes, mime: str, workdir: Path) -> dict[str, Any]:
    """Decode with FFmpeg to PCM WAV and measure (the same decode the media ingest uses). ``ok`` False with a reason
    on any problem; ``renderer`` False when FFmpeg is unavailable (the bytes are then only sniff-checked)."""
    from brain_nexus.connectors.adapters.elevenlabs_adapter import sniff_audio
    from brain_nexus.media.inspect import inspect_bytes
    from brain_nexus.media.render.engine import RendererUnavailable, RenderError, ffmpeg_path, run_ffmpeg

    fmt = sniff_audio(data)
    want = {"audio/mpeg": "mp3", "audio/wav": "wav"}.get(mime)
    if fmt is None or fmt != want:
        return {"ok": False, "renderer": None, "reason": f"AUDIO_INVALID: bytes ({fmt}) do not match {mime}"}
    if ffmpeg_path() is None:
        return {"ok": True, "renderer": False, "reason": "RENDERER_UNAVAILABLE: sniff-checked only",
                "duration_ms": inspect_bytes(data).duration_ms if fmt == "wav" else None}
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / f"in.{fmt}").write_bytes(data)
    try:
        run_ffmpeg(["-y", "-i", f"in.{fmt}", "-vn", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", "out.wav"],
                   cwd=workdir)
    except RendererUnavailable as e:
        return {"ok": True, "renderer": False, "reason": f"RENDERER_UNAVAILABLE: {e}"[:200]}
    except RenderError as e:
        return {"ok": False, "renderer": True, "reason": f"AUDIO_INVALID: decode failed ({str(e)[:120]})"}
    info = inspect_bytes((workdir / "out.wav").read_bytes())
    if not info.duration_ms:
        return {"ok": False, "renderer": True, "reason": "AUDIO_INVALID: decoded audio has no duration"}
    return {"ok": True, "renderer": True, "reason": "decoded", "duration_ms": info.duration_ms}


__all__ = ["VoiceConsent", "NarrationTask", "consent_problem", "load_consents", "load_consents_safe",
           "consents_path", "select_voice", "segment_script", "estimate_duration_s", "billable_key",
           "render_settings", "prepare_narration", "VoiceCache", "CacheEntry", "reuse_problem", "cache_entry",
           "probe_audio", "run_narration", "gateway_reader", "store_reader", "PROVIDER_ID"]
