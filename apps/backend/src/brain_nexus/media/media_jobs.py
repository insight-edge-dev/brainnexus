"""Durable media jobs: types, limits, typed parameters, state machine and the tenant-scoped job store (Mission 38 lane
B, 2026-12-22; sandbox, pre-T00). Migration ``0025_media_jobs``.

Heavy media work (FFmpeg renders, audio, subtitles, image composition, carousel, presenter timeline assembly, presenter
clip processing, media validation, content packages) runs on the dedicated Temporal **media** workers
(``worker_main run --role media``), never inside the API process when ``BN_TEMPORAL_DISPATCH=queue``:

    API  --submit--> media_jobs row (QUEUED) + MediaJobWorkflow on the core queue
    core worker:  MediaJobWorkflow --> media_job_execute (media queue, heartbeats, cancellable)
                                   --> core_media_job_finalize (core queue: DB row, media_assets registration)
    API  --status--> the row + live heartbeat progress read from Temporal

State machine (deterministic; ``TRANSITIONS`` is the only authority)::

    QUEUED    accepted, workflow started (or about to start); waiting for a media worker
    RUNNING   a media worker is executing it (observed from Temporal: the activity is STARTED)
    SUCCEEDED every output committed to the brand store (temp keys -> atomic finalize), output hash recorded
    FAILED    a deterministic refusal, a render failure, a timeout or retries exhausted (``error_code`` says which)
    CANCELLED cancelled by a user; FFmpeg process trees were killed; nothing was committed

A FAILED / CANCELLED job is re-queued only with ``retry`` (``attempt`` + 1 => a new Temporal workflow id); the same
idempotency key with a different request is a conflict (409), never a silent second job.

Media jobs never call a provider: they run with no gateway bound (``RenderContext.gateway is None``), the media worker's
role guard refuses every provider/publish credential and any database setting, and presenter clips come only from
COMPLETED ``video_jobs`` rows (billable-key idempotent) whose bytes are already in the brand store. Everything a media
job produces is synthetic in the sandbox and publish BLOCKED (both pinned by CHECK constraints).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer
from sqlalchemy import text

from brain_nexus.core.contracts import format_utc
from brain_nexus.media.creative.film_cut import Cut

JOB_TYPES: tuple[str, ...] = ("video_render", "audio_voiceover", "subtitles", "image_static", "carousel",
                              "presenter_timeline", "presenter_clip", "media_validation", "content_package",
                              # Mission 39 lane F (migration 0037_media_artifacts widens the CHECK)
                              "production_render", "voiced_video", "delivery_transcode",
                              # Mission 41 Lane C, operator-approved beyond RC4 (0044_creative_production widens it)
                              "creative_render")
STATES = ("QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED")
TERMINAL = frozenset({"SUCCEEDED", "FAILED", "CANCELLED"})
TRANSITIONS: dict[str, frozenset[str]] = {
    "QUEUED": frozenset({"RUNNING", "SUCCEEDED", "FAILED", "CANCELLED"}),
    "RUNNING": frozenset({"SUCCEEDED", "FAILED", "CANCELLED"}),
    "SUCCEEDED": frozenset(),
    "FAILED": frozenset({"QUEUED"}),  # only as a new attempt (retry)
    "CANCELLED": frozenset({"QUEUED"}),  # only as a new attempt (retry)
}
MAX_ATTEMPTS = 20
# Error codes that a retry of the same activity can never fix (Temporal non-retryable types).
NON_RETRYABLE = ("INPUT_INVALID", "CANCELLED", "TIMELINE_REFUSED", "INPUT_ASSET_NOT_FOUND", "INPUT_ASSET_CORRUPTED",
                 "DISK_QUOTA_EXCEEDED", "RENDER_FAILED", "RENDERER_UNAVAILABLE", "JOB_TIMEOUT", "UNKNOWN_JOB_TYPE")

# Per job-type defaults: activity start-to-close timeout (s). Override: BN_MEDIA_JOB_TIMEOUT_<TYPE>_S (10..7200).
DEFAULT_TIMEOUT_S: dict[str, int] = {"video_render": 900, "audio_voiceover": 300, "subtitles": 60, "image_static": 120,
                                     "carousel": 300, "presenter_timeline": 900, "presenter_clip": 300,
                                     "media_validation": 300, "content_package": 60,
                                     "production_render": 1800, "voiced_video": 900, "delivery_transcode": 600,
                                     "creative_render": 1800}


class MediaJobError(Exception):
    """API-facing refusal (status, code, message, details)."""

    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details or {}


class MediaJobUnavailable(RuntimeError):
    """Queue dispatch could not get a result from a media worker (no worker polling, Temporal down, or the start /
    completion wait elapsed). Retryable: the job stays durable and a retry with the same input attaches to it."""

    status, code, retryable = 503, "MEDIA_WORKER_UNAVAILABLE", True

    def __init__(self, message: str, job_id: str | None = None, state: str | None = None):
        super().__init__(message)
        self.message, self.job_id, self.state = message, job_id, state


# ---- limits (settings; non-secret, bounded, fail closed) -------------------------------------------------------------
@dataclass(frozen=True)
class MediaJobLimits:
    timeouts_s: dict[str, int]
    ffmpeg_threads: int = 2  # BN_MEDIA_FFMPEG_THREADS: cap on every FFmpeg -threads argument inside a media job
    disk_quota_mb: int = 2048  # BN_MEDIA_JOB_DISK_QUOTA_MB: temp disk a single job may use under BN_MEDIA_SCRATCH_DIR
    max_activity_attempts: int = 3  # BN_MEDIA_JOB_MAX_ATTEMPTS: Temporal attempts of one media activity
    start_wait_s: float = 30.0  # BN_MEDIA_JOB_START_WAIT_S: synchronous dispatch waits this long for a worker to start
    heartbeat_s: float = 2.0
    heartbeat_timeout_s: float = 30.0


def _int(get: Callable[[str], str | None], key: str, default: int, lo: int, hi: int) -> int:
    from brain_nexus.config.environment import ConfigError

    raw = (get(key) or "").strip()
    if not raw:
        return default
    try:
        v = int(raw)
    except ValueError:
        raise ConfigError(f"{key} must be a whole number") from None
    if not lo <= v <= hi:
        raise ConfigError(f"{key} must be between {lo} and {hi}")
    return v


def load_limits(get: Callable[[str], str | None] | None = None) -> MediaJobLimits:
    get = get or os.environ.get
    from brain_nexus.config.settings import load_worker_config

    wc = load_worker_config(get, for_api=False)
    to = {t: _int(get, f"BN_MEDIA_JOB_TIMEOUT_{t.upper()}_S", d, 10, 7200) for t, d in DEFAULT_TIMEOUT_S.items()}
    return MediaJobLimits(timeouts_s=to, ffmpeg_threads=_int(get, "BN_MEDIA_FFMPEG_THREADS", 2, 1, 32),
                          disk_quota_mb=_int(get, "BN_MEDIA_JOB_DISK_QUOTA_MB", 2048, 1, 1_048_576),
                          max_activity_attempts=_int(get, "BN_MEDIA_JOB_MAX_ATTEMPTS", 3, 1, 10),
                          start_wait_s=float(_int(get, "BN_MEDIA_JOB_START_WAIT_S", 30, 1, 3600)),
                          heartbeat_s=wc.media_heartbeat_s, heartbeat_timeout_s=wc.media_heartbeat_timeout_s)


# ---- typed parameters (the API validates them; the worker re-validates the same models) --------------------------
_SHA = r"^[0-9a-f]{64}$"


class _P(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VideoRenderParams(_P):
    format: Literal["short_video", "long_video"]
    storyboard: dict[str, Any]  # W08/W09 A18 C022 StoryboardOutput (validated by the renderer)
    captions: dict[str, Any] | None = None
    translations: list[dict[str, Any]] = Field(default_factory=list, max_length=10)
    width: int | None = Field(default=None, ge=64, le=1920, multiple_of=2)
    height: int | None = Field(default=None, ge=64, le=1920, multiple_of=2)
    fps: int | None = Field(default=None, ge=1, le=60)
    max_duration_ms: int | None = Field(default=None, ge=1000, le=600_000)
    burn_in: bool = True
    preview: bool = True
    target_locales: list[str] = Field(default_factory=list, max_length=10)


class VoiceoverParams(_P):
    task_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
    segments: list[dict[str, Any]] = Field(default_factory=list, max_length=500)
    storyboard: dict[str, Any] | None = None
    workflow_id: Literal["W06", "W08", "W09", "W10", "W12"] | None = None
    voice_id: str | None = Field(default=None, max_length=100)
    provider_id: str = Field(default="mock", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    language: str = Field(default="en", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")


class SubtitlesParams(_P):
    segments: list[dict[str, Any]] = Field(min_length=1, max_length=500)
    language: str | None = Field(default=None, pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    media_duration_ms: int | None = Field(default=None, ge=0, le=86_400_000)


class ImageStaticParams(_P):
    mode: Literal["static", "w10_design", "cover_thumbnail"] = "static"
    headline: str | None = Field(default=None, min_length=1, max_length=200)
    body: str = Field(default="", max_length=600)
    footer: str = Field(default="", max_length=300)
    profile_key: Literal["whatsapp:static_post", "whatsapp:carousel", "youtube:static_post", "youtube:carousel"] = \
        "whatsapp:static_post"
    image_format: Literal["png", "jpeg"] = "png"
    workflow_id: Literal["W08", "W09", "W10", "W12"] | None = "W10"
    design: dict[str, Any] | None = None  # w10_design
    cover: dict[str, Any] | None = None  # cover_thumbnail (W08/W09 CoverOutput)
    fmt: Literal["short_video", "long_video"] | None = None  # cover_thumbnail


class CarouselParams(_P):
    design: dict[str, Any]
    profile_key: Literal["whatsapp:carousel", "youtube:carousel"] = "whatsapp:carousel"
    slideshow: bool = False
    slide_ms: int = Field(default=3000, ge=1000, le=15_000)
    width: int | None = Field(default=None, ge=64, le=1920, multiple_of=2)
    height: int | None = Field(default=None, ge=64, le=1920, multiple_of=2)


class PresenterTimelineParams(_P):
    workflow_id: Literal["W08", "W09"] = "W08"
    run_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    chunks: list[dict[str, Any]] = Field(min_length=1, max_length=8)
    segments: list[dict[str, Any]] = Field(min_length=1, max_length=16)
    burn_in: bool = False


class PresenterClipParams(_P):
    video_job_id: str = Field(min_length=1, max_length=64)  # a COMPLETED video_jobs row of this brand
    workflow_id: Literal["W08", "W09"] = "W08"


class MediaValidationParams(_P):
    asset_sha256: str = Field(pattern=_SHA)
    format: Literal["short_video", "long_video"] = "short_video"
    role: Literal["video", "cover", "voiceover"] = "video"
    decode: bool = True  # full FFmpeg decode of every frame (the heavy part)


class ContentPackageParams(_P):
    content_type: Literal["whatsapp", "shorts", "longform", "static", "carousel", "presenter"]
    title: str = Field(default="", max_length=300)
    text: str = Field(default="", max_length=20_000)
    assets: list[dict[str, Any]] = Field(default_factory=list, max_length=64)  # [{asset_sha256, role}]
    metadata: dict[str, Any] | None = None
    design: dict[str, Any] | None = None
    palette: dict[str, str] | None = None
    presenter: dict[str, Any] | None = None
    alt_texts: list[str] = Field(default_factory=list, max_length=64)


class VoicedVideoParams(_P):
    """Mission 39 lane F: ``production_b9.render_voiced_video`` (stored provider voice WAV over a storyboard)."""
    format: Literal["short_video", "long_video"]
    storyboard: dict[str, Any]
    voice_wav_sha256: str = Field(pattern=_SHA)
    cues_srt: str | None = Field(default=None, max_length=200_000)
    bed: bool = True
    width: int | None = Field(default=None, ge=64, le=1920, multiple_of=2)
    height: int | None = Field(default=None, ge=64, le=1920, multiple_of=2)
    fps: int | None = Field(default=None, ge=1, le=60)
    burn_in: bool = True
    preview: bool = True


class DeliveryTranscodeParams(_P):
    """Mission 39 lane F: ``render.delivery.transcode_delivery`` of a stored MP4."""
    asset_sha256: str = Field(pattern=_SHA)
    profile_id: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,40}$")
    cut: Cut | None = None  # Mission 45: a Short out of this film instead of another file format (``creative.film_cut``)

    @model_serializer(mode="wrap")
    def _as_before(self, dump: Any) -> dict[str, Any]:
        """The parameters are the fingerprint of a job: without a cut they stay what they were."""
        return {k: v for k, v in dump(self).items() if k != "cut" or v is not None}


_LAYER = Literal["background", "artwork", "surface", "chart", "typography"]
_PAGE = r"^u[0-9]{2}_[0-9]{1,2}x[0-9]{1,2}$"


class CreativeUnitOverride(_P):
    """A bounded repair adjustment of one unit (``media.creative.repair``): another type scale, another artwork seed,
    tighter line limits. Nothing else about a stored brief can be changed by a render."""
    type_scale: Literal["editorial", "bold_display", "technical", "humanist"] | None = None
    art_seed: int = Field(default=0, ge=0, le=999)
    max_lines: dict[Literal["headline", "body", "figure"], int] = Field(default_factory=dict, max_length=3)

    @field_validator("max_lines")
    @classmethod
    def _lines(cls, v: dict[str, int]) -> dict[str, int]:
        if any(not 1 <= int(n) <= 6 for n in v.values()):
            raise ValueError("max_lines values must be 1..6")
        return v


class CreativeVideoRepair(_P):
    """Component repair of a rendered creative video: the stored joined scenes and storyboard of the prior production
    (read from its manifest) are reused; only the audio level and/or the caption timing change."""
    components: list[Literal["audio", "subtitle"]] = Field(min_length=1, max_length=2)
    prior_manifest_sha256: str = Field(pattern=_SHA)
    music_gain_db: float | None = Field(default=None, ge=-30.0, le=0.0)
    min_cue_ms: int | None = Field(default=None, ge=800, le=3000)


class CreativeRenderParams(_P):
    """Mission 41 Lane C (operator-approved beyond RC4): ``media.creative.produce.produce_brief`` of one STORED
    structured creative brief. The API loads the brief from ``creative_briefs`` (it is never client-supplied: this
    job type is submitted only by ``/sandbox/v1/creative/lab``); the worker re-validates it and its digest. ``reuse``
    / ``only_layers`` / ``overrides`` drive a component repair (one layer re-rendered, the others reused)."""
    brief: dict[str, Any]
    aspects: list[Literal["1:1", "4:5", "9:16", "16:9"]] = Field(default_factory=list, max_length=4)
    scale: int = Field(default=1, ge=1, le=4)
    burn_in: bool = True
    overrides: dict[str, CreativeUnitOverride] = Field(default_factory=dict, max_length=24)
    reuse: dict[str, dict[_LAYER, str]] = Field(default_factory=dict, max_length=96)
    only_layers: dict[str, list[_LAYER]] = Field(default_factory=dict, max_length=96)
    repair_of: str | None = Field(default=None, pattern=r"^qc-[0-9a-f]{16}$")
    video_repair: CreativeVideoRepair | None = None
    # Mission 42: sha256 of the authorized provider media used (part of the job's identity; the verified records
    # travel in the server-side ``internal`` inputs and must name exactly these assets)
    provider_media: list[Annotated[str, Field(pattern=_SHA)]] = Field(default_factory=list, max_length=60)

    @field_validator("overrides")
    @classmethod
    def _units(cls, v: dict[str, Any]) -> dict[str, Any]:
        if any(not re.fullmatch(r"u[0-9]{2}", k) for k in v):
            raise ValueError("override keys are unit ids (u01..)")
        return v

    @field_validator("reuse", "only_layers")
    @classmethod
    def _pages(cls, v: dict[str, Any]) -> dict[str, Any]:
        for k, layers in v.items():
            if not re.fullmatch(_PAGE, k):
                raise ValueError("keys are page ids (u01_4x5)")
            if isinstance(layers, dict) and any(not re.fullmatch(_SHA, sha) for sha in layers.values()):
                raise ValueError("reused layers are sha256 hex digests")
        return v


def _production_model() -> type[BaseModel]:
    from brain_nexus.media.composer.request import ProductionRequest  # light module (pydantic only)

    return ProductionRequest


PARAM_MODELS: dict[str, type[BaseModel]] = {
    "video_render": VideoRenderParams, "audio_voiceover": VoiceoverParams, "subtitles": SubtitlesParams,
    "image_static": ImageStaticParams, "carousel": CarouselParams, "presenter_timeline": PresenterTimelineParams,
    "presenter_clip": PresenterClipParams, "media_validation": MediaValidationParams,
    "content_package": ContentPackageParams,
    "production_render": _production_model(), "voiced_video": VoicedVideoParams,
    "delivery_transcode": DeliveryTranscodeParams, "creative_render": CreativeRenderParams}


def validate_params(job_type: str, params: Mapping[str, Any]) -> dict[str, Any]:
    from pydantic import ValidationError

    model = PARAM_MODELS.get(job_type)
    if model is None:
        raise MediaJobError(422, "UNKNOWN_JOB_TYPE", f"job_type must be one of {list(JOB_TYPES)}")
    try:
        return model.model_validate(dict(params)).model_dump(mode="json")
    except ValidationError as e:
        raise MediaJobError(422, "VALIDATION_FAILED", f"invalid {job_type} parameters",
                            {"errors": [{"loc": [str(x) for x in e_["loc"]], "msg": e_["msg"]}
                                        for e_ in e.errors()[:20]]}) from e


def canonical_sha256(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def request_sha256(job_type: str, brand_id: str, params: Mapping[str, Any]) -> str:
    """Input fingerprint of a job (job type + brand + validated parameters). Same key + other fingerprint => 409."""
    return canonical_sha256({"job_type": job_type, "brand_id": brand_id, "params": params})


def workflow_id_for_job(tenant_id: str, idempotency_key: str, attempt: int) -> str:
    from brain_nexus.workflows.dispatch import workflow_id_for

    return workflow_id_for("media-job", tenant_id, f"{idempotency_key}#{attempt}")


# ---- store (forced RLS: every statement runs under db.scoped(tenant, brand)) ------------------------------------
_COLS = ("job_id, tenant_id, brand_id, job_type, idempotency_key, request_sha256, attempt, state, stage, progress_pct,"
         " workflow_id, params, output, output_sha256, output_assets, error_code, error_detail, activity_attempts,"
         " worker_identity, reused_output, correlation_id, created_by, synthetic, publish_status, cancel_requested_at,"
         " started_at, finished_at, created_at, updated_at")


def _row(r: Any) -> dict[str, Any] | None:
    if r is None:
        return None
    d = dict(r._mapping)
    d["job_id"] = str(d["job_id"])
    for k in ("cancel_requested_at", "started_at", "finished_at", "created_at", "updated_at"):
        if d.get(k) is not None:
            d[k] = d[k].isoformat()
    return d


class MediaJobStore:
    def __init__(self, db: Any):
        self.db = db

    def _event(self, conn: Any, job: dict[str, Any], frm: str | None, to: str, cause: str, actor: str) -> None:
        conn.execute(text("INSERT INTO media_job_events (tenant_id, brand_id, job_id, attempt, from_state, to_state,"
                          " cause, actor_id) VALUES (:t,:b,:j,:a,:f,:s,:c,:x)"),
                     {"t": job["tenant_id"], "b": job["brand_id"], "j": job["job_id"], "a": job["attempt"], "f": frm,
                      "s": to, "c": cause[:300], "x": actor[:200]})

    def claim(self, tenant_id: str, brand_id: str, *, job_type: str, idempotency_key: str, params: dict[str, Any],
              request_sha: str, actor_id: str, correlation_id: str, retry: bool = False) -> tuple[dict[str, Any], str]:
        """Create the job (QUEUED) or return the existing one for this key.

        Returns (row, outcome) with outcome ``created`` | ``existing`` | ``requeued``. Same key + another request
        fingerprint => 409 IDEMPOTENCY_CONFLICT. ``retry`` re-queues a FAILED/CANCELLED job as attempt + 1."""
        if not 8 <= len(idempotency_key) <= 255:
            raise MediaJobError(422, "VALIDATION_FAILED", "Idempotency-Key must be 8..255 characters")
        with self.db.scoped(tenant_id, brand_id) as conn:
            jid = str(uuid.uuid4())
            wid = workflow_id_for_job(tenant_id, idempotency_key, 1)
            ins = conn.execute(text(
                "INSERT INTO media_jobs (job_id, tenant_id, brand_id, job_type, idempotency_key, request_sha256,"
                " attempt, state, workflow_id, params, correlation_id, created_by)"
                " VALUES (:j,:t,:b,:ty,:k,:sha,1,'QUEUED',:w,CAST(:p AS jsonb),:c,:x)"
                " ON CONFLICT (tenant_id, idempotency_key) DO NOTHING RETURNING " + _COLS),
                {"j": jid, "t": tenant_id, "b": brand_id, "ty": job_type, "k": idempotency_key, "sha": request_sha,
                 "w": wid, "p": json.dumps(params), "c": (correlation_id or "-")[:128], "x": actor_id[:120]}).first()
            if ins is not None:
                row = _row(ins)
                self._event(conn, row, None, "QUEUED", "submitted", actor_id)
                return row, "created"
            row = _row(conn.execute(text(f"SELECT {_COLS} FROM media_jobs WHERE tenant_id=:t AND idempotency_key=:k"
                                         " FOR UPDATE"), {"t": tenant_id, "k": idempotency_key}).first())
            if row is None:  # the key is held by a row this scope cannot see (RLS) - never reveal it
                raise MediaJobError(409, "IDEMPOTENCY_CONFLICT", "idempotency key already used")
            if row["request_sha256"] != request_sha or row["brand_id"] != brand_id or row["job_type"] != job_type:
                raise MediaJobError(409, "IDEMPOTENCY_CONFLICT", "idempotency key reused with a different request")
            if retry and row["state"] in ("FAILED", "CANCELLED"):
                if row["attempt"] >= MAX_ATTEMPTS:
                    raise MediaJobError(409, "RETRY_LIMIT", f"job reached {MAX_ATTEMPTS} attempts")
                att = row["attempt"] + 1
                new = _row(conn.execute(text(
                    "UPDATE media_jobs SET attempt=:a, state='QUEUED', stage='queued', progress_pct=0, workflow_id=:w,"
                    " output=NULL, output_sha256=NULL, output_assets='[]'::jsonb, error_code=NULL, error_detail=NULL,"
                    " activity_attempts=0, worker_identity=NULL, reused_output=false, cancel_requested_at=NULL,"
                    " started_at=NULL, finished_at=NULL, updated_at=now() WHERE job_id=:j RETURNING " + _COLS),
                    {"a": att, "w": workflow_id_for_job(tenant_id, idempotency_key, att), "j": row["job_id"]}).first())
                self._event(conn, new, row["state"], "QUEUED", f"retry as attempt {att}", actor_id)
                return new, "requeued"
            return row, "existing"

    def get(self, tenant_id: str, brand_id: str | None, job_id: str) -> dict[str, Any] | None:
        try:
            uuid.UUID(str(job_id))
        except ValueError:
            return None
        with self.db.scoped(tenant_id, brand_id) as conn:
            q = f"SELECT {_COLS} FROM media_jobs WHERE job_id=:j AND tenant_id=:t"
            args: dict[str, Any] = {"j": job_id, "t": tenant_id}
            if brand_id:
                q += " AND brand_id=:b"
                args["b"] = brand_id
            return _row(conn.execute(text(q), args).first())

    def list(self, tenant_id: str, brand_id: str, *, state: str | None = None, job_type: str | None = None,
             limit: int = 50) -> list[dict[str, Any]]:
        q = f"SELECT {_COLS} FROM media_jobs WHERE tenant_id=:t AND brand_id=:b"
        args: dict[str, Any] = {"t": tenant_id, "b": brand_id, "n": max(1, min(int(limit), 200))}
        if state:
            q += " AND state=:s"
            args["s"] = state
        if job_type:
            q += " AND job_type=:ty"
            args["ty"] = job_type
        with self.db.scoped(tenant_id, brand_id) as conn:
            return [_row(r) for r in conn.execute(text(q + " ORDER BY created_at DESC, job_id LIMIT :n"), args).all()]

    def events(self, tenant_id: str, brand_id: str, job_id: str) -> list[dict[str, Any]]:
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text("SELECT attempt, from_state, to_state, cause, actor_id, created_at FROM"
                                     " media_job_events WHERE tenant_id=:t AND job_id=:j ORDER BY seq"),
                                {"t": tenant_id, "j": job_id}).all()
        return [{**dict(r._mapping), "created_at": format_utc(r.created_at)} for r in rows]

    def mark_running(self, tenant_id: str, brand_id: str, job_id: str, attempt: int, *, activity_attempt: int,
                     worker_identity: str | None, stage: str | None, progress: int | None, actor: str) -> dict | None:
        """QUEUED -> RUNNING (observed from Temporal); refreshes progress while RUNNING. Never leaves a terminal state."""
        with self.db.scoped(tenant_id, brand_id) as conn:
            cur = _row(conn.execute(text(f"SELECT {_COLS} FROM media_jobs WHERE job_id=:j FOR UPDATE"),
                                    {"j": job_id}).first())
            if cur is None or cur["attempt"] != attempt or cur["state"] not in ("QUEUED", "RUNNING"):
                return cur
            new = _row(conn.execute(text(
                "UPDATE media_jobs SET state='RUNNING', stage=:st, progress_pct=GREATEST(progress_pct, :p),"
                " activity_attempts=GREATEST(activity_attempts, :aa), worker_identity=COALESCE(:wi, worker_identity),"
                " started_at=COALESCE(started_at, now()), updated_at=now() WHERE job_id=:j RETURNING " + _COLS),
                {"st": (stage or "running")[:40], "p": max(0, min(int(progress or 0), 99)), "aa": activity_attempt,
                 "wi": worker_identity, "j": job_id}).first())
            if cur["state"] == "QUEUED":
                self._event(conn, new, "QUEUED", "RUNNING", f"media worker started attempt {activity_attempt}", actor)
            return new

    def finalize(self, tenant_id: str, brand_id: str, job_id: str, attempt: int, *, state: str,
                 output: dict[str, Any] | None = None, output_sha256: str | None = None,
                 output_assets: list[str] | None = None, error_code: str | None = None,
                 error_detail: str | None = None, activity_attempts: int = 0, worker_identity: str | None = None,
                 reused: bool = False, actor: str = "core-worker") -> dict[str, Any] | None:
        """QUEUED/RUNNING -> SUCCEEDED | FAILED | CANCELLED, once per attempt (idempotent: a repeated finalize of the
        same attempt returns the stored row unchanged)."""
        assert state in TERMINAL
        with self.db.scoped(tenant_id, brand_id) as conn:
            cur = _row(conn.execute(text(f"SELECT {_COLS} FROM media_jobs WHERE job_id=:j FOR UPDATE"),
                                    {"j": job_id}).first())
            if cur is None or cur["attempt"] != attempt or cur["state"] in TERMINAL:
                return cur
            new = _row(conn.execute(text(
                "UPDATE media_jobs SET state=:s, stage=:st, progress_pct=:p, output=CAST(:o AS jsonb),"
                " output_sha256=:osha, output_assets=CAST(:oa AS jsonb), error_code=:ec, error_detail=:ed,"
                " activity_attempts=GREATEST(activity_attempts, :aa), worker_identity=COALESCE(:wi, worker_identity),"
                " reused_output=:r, finished_at=now(), updated_at=now() WHERE job_id=:j RETURNING " + _COLS),
                {"s": state, "st": state.lower(), "p": 100 if state == "SUCCEEDED" else cur["progress_pct"],
                 "o": None if output is None else json.dumps(output, default=str), "osha": output_sha256,
                 "oa": json.dumps(list(output_assets or [])), "ec": (error_code or None) and error_code[:80],
                 "ed": (error_detail or None) and error_detail[:600], "aa": activity_attempts, "wi": worker_identity,
                 "r": bool(reused), "j": job_id}).first())
            cause = {"SUCCEEDED": "outputs committed", "FAILED": f"failed: {error_code}",
                     "CANCELLED": "cancelled"}[state]
            self._event(conn, new, cur["state"], state, cause, actor)
            from brain_nexus.core.commercial.work_credits import job_ended

            job_ended(conn, new)
            return new

    def request_cancel(self, tenant_id: str, brand_id: str, job_id: str) -> dict[str, Any] | None:
        with self.db.scoped(tenant_id, brand_id) as conn:
            return _row(conn.execute(text(
                "UPDATE media_jobs SET cancel_requested_at=COALESCE(cancel_requested_at, now()), updated_at=now()"
                " WHERE job_id=:j AND brand_id=:b AND state IN ('QUEUED','RUNNING') RETURNING " + _COLS),
                {"j": job_id, "b": brand_id}).first())


# ---- media_assets registration of committed outputs (idempotent; same rule as the creative API) ---------------------
def register_outputs(db: Any, store: Any, tenant_id: str, brand_id: str, shas: list[str], *, actor_id: str,
                     actor_human: bool = False, roles: dict[str, str] | None = None, run: str | None = None) -> int:
    """Record stored outputs in ``media_assets`` (idempotent). ``roles``: what each asset is, by content hash
    (``media.asset_roles.roles_of``); an output without a role is recorded without one.
    ``run``: the production run that asked for them, or its correlation id (``media.asset_scope``)."""
    from brain_nexus.media import lifecycle, retention
    from brain_nexus.media.cloudinary_ops import storage_identity

    reg = lifecycle.MediaAssetRegistry(db)
    pol, _ = retention.load_policy(tenant_id)
    n = 0
    for sha in dict.fromkeys(shas):
        rec = store.head(tenant_id, brand_id, sha)
        # Mission 41 lane B: a Cloudinary-held output records its provider identity (public id + version) as well
        backend, key, obj = storage_identity(store, tenant_id, brand_id, sha)
        reg.register(tenant_id, brand_id, rec, backend=backend, storage_key=key, actor_id=actor_id[:120],
                     actor_human=actor_human, use="any", storage_object=obj, asset_role=(roles or {}).get(sha), run=run,
                     retention_days=pol.days_for(synthetic=rec.provenance.synthetic, source=rec.provenance.source))
        n += 1
    if getattr(store, "backend", None) == "cloudinary":  # usage the database-less media worker journaled
        from brain_nexus.media.cloudinary_ops import ingest_usage

        ingest_usage(db, store.settings, store.index_root)
    return n


def shared_store_root(get: Callable[[str], str | None] | None = None) -> str | None:
    """The shared media volume (``BN_MEDIA_STORE_DIR``) both the API and the media workers mount. ``None`` = unset."""
    raw = ((get or os.environ.get)("BN_MEDIA_STORE_DIR") or "").strip()
    return raw or None


def job_store(get: Callable[[str], str | None] | None = None, *, db: Any = None, index_only: bool = False,
              owner_check: Callable[[str, str, str], Any] | None = None) -> Any:
    """The media store media jobs commit into (Mission 39 lane F): ``BN_MEDIA_STORE_BACKEND=s3`` selects the
    S3-compatible store (every ``BN_MEDIA_S3_*`` name required; see ``media/s3_store.py``), otherwise the shared local
    volume ``BN_MEDIA_STORE_DIR``. ``None`` = no store configured (the worker refuses jobs, retryably).

    Mission 41 lane B: ``cloudinary`` selects the Cloudinary store: governed by the database when ``db`` is given,
    else by the database-issued grant (media worker); ``index_only`` = the credential-free metadata view (the core
    worker registers outputs from it); ``owner_check`` (the API) runs the DB/RLS ownership + lifecycle check before
    any provider read. Credentials come from the environment only, never from a job payload."""
    from brain_nexus.media import cloudinary_store, s3_store

    g = get or os.environ.get
    backend = (g(s3_store.BACKEND_ENV) or "local").strip().lower()
    if backend == "s3":
        env = {k: v for k in (s3_store.BACKEND_ENV, *s3_store.ENV.values()) if (v := g(k))}
        return s3_store.store_from_env(None, env)
    if backend == "cloudinary":
        names = (s3_store.BACKEND_ENV, "BN_MEDIA_STORE_DIR", "BN_ENV", cloudinary_store.ENABLED_ENV, cloudinary_store.CONFIG_ENV, cloudinary_store.INDEX_ENV,
                 cloudinary_store.GRANT_ENV, *cloudinary_store.CRED_ENV)
        env = {k: v for k in names if (v := g(k))}
        return s3_store.store_from_env(shared_store_root(get), env, db=db, index_only=index_only,
                                       owner_check=owner_check)
    root = shared_store_root(get)
    return s3_store.store_from_env(root, {}) if root else None


def view(row: dict[str, Any], live: dict[str, Any] | None = None) -> dict[str, Any]:
    """API view of a job row (+ live Temporal progress when the job is not terminal)."""
    out = {k: row.get(k) for k in ("job_id", "brand_id", "job_type", "attempt", "state", "stage", "progress_pct",
                                   "request_sha256", "output_sha256", "error_code", "error_detail",
                                   "activity_attempts", "worker_identity", "reused_output", "workflow_id",
                                   "correlation_id", "created_by", "cancel_requested_at", "started_at", "finished_at",
                                   "created_at", "updated_at")}
    out["output_assets"] = list(row.get("output_assets") or [])
    out["output"] = row.get("output")
    out["live"] = live
    out["terminal"] = row.get("state") in TERMINAL
    out["synthetic"] = True
    out["publish"] = "BLOCKED"
    return out


__all__ = ["DEFAULT_TIMEOUT_S", "JOB_TYPES", "MediaJobError", "MediaJobLimits", "MediaJobStore", "MediaJobUnavailable",
           "NON_RETRYABLE", "PARAM_MODELS", "job_store", "STATES", "TERMINAL", "TRANSITIONS", "canonical_sha256", "load_limits",
           "register_outputs", "request_sha256", "shared_store_root", "validate_params", "view",
           "workflow_id_for_job"]
