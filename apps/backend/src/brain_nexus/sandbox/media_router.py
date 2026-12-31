"""/sandbox/v1/creative: creative and multimedia tools (Batch 6 lane D; PROTOTYPE, sandbox, pre-T00).

Not under ``/sandbox/v1/media``: ``GET /sandbox/v1/media/{asset_id}`` is the existing media library route.

Deterministic, local, synchronous. Nothing is rendered beyond the SVG/PNG previews named below, nothing is sent to a
provider (task preparation returns the request *spec*; real generation is disabled at the gateway), nothing is
published. Internal principals only (a client principal is refused); every call is brand scoped.

* ``GET  /profiles``                      PROPOSED YouTube Shorts / long-form profiles (never approvals)
* ``POST /subtitles``                     script segments -> cues, SRT, WebVTT, validation
* ``POST /subtitles/validate``            SRT/VTT text -> parsed cues + errors
* ``POST /composition``                   storyboard -> composition manifest (manifest only) + pacing + SVG preview
* ``POST /transform``                     storyboard -> re-targeted storyboard (frame/fps/duration) + notes
* ``POST /rights/check``                  provenance records -> per-asset decision (unknown => BLOCKED)
* ``POST /tasks/prepare``                 image / voiceover task -> request spec (not sent)
* ``POST /assets`` (raw bytes)            store in the local content-addressed store (``BN_MEDIA_STORE_DIR``);
                                          provenance ``manual_upload`` with licence ``UNKNOWN`` (never inferred)
* ``GET  /assets``, ``GET /assets/{sha}``, ``GET /assets/{sha}/validate``   list / metadata / validation

Batch 7 lane C (every route has a typed ``response_model``): real local rendering into the same store.
* ``GET  /renderer``                      renderer availability (FFmpeg is dev-only: RENDERER_UNAVAILABLE without it)
* ``POST /render/static``                 static creative PNG/JPEG (CREATIVE_PROFILES dims; SANDBOX layout)
* ``POST /render/w10``                    W10 DesignOutput layouts -> one PNG per slide
* ``POST /render/thumbnail``              16:9 / 9:16 thumbnail (headline, or a W08/W09 CoverOutput via A20 C025)
* ``POST /render/video``                  W09/W08 StoryboardOutput (+ CaptionOutput) -> MP4 + sidecars + previews
* ``GET  /assets/{sha}/download``         the stored bytes (content type, X-Content-SHA256), brand scoped
"""

from __future__ import annotations

import hashlib
import os
import re
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.core.clients import ClientError, is_client_person, is_platform_admin, operator_tenant, sees_supplier_costs
from brain_nexus.core import client_words
from brain_nexus.core.commercial import work_credits as wc
from brain_nexus.core.contracts import format_utc, utc_now_ms
from brain_nexus.core.supplier_costs import without_amounts
from brain_nexus.media import preview, provider_tasks, subtitles, timeline, validation, video_tasks
from brain_nexus.media.rights import Provenance, rights_decision
from brain_nexus.media.store import MAX_ASSET_BYTES, AssetCorrupted, AssetNotFound, LocalAssetStore, StoredAsset
from brain_nexus.media import api_models as M  # Batch 7 lane C: typed responses
from brain_nexus.media.render import engine as render_engine  # Batch 7 lane C
from brain_nexus.media.render import image as render_image  # Batch 7 lane C
from brain_nexus.media.render import pipelines as render  # Batch 7 lane C
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService, whole_brand
from brain_nexus.media import asset_roles, asset_scope  # Mission 43, 45
from brain_nexus.media.voice_direction import Direction
from brain_nexus.media import lifecycle as media_lifecycle  # Batch 8 lane C
from brain_nexus.media.library import still_stored  # Mission 45
from brain_nexus.media import rights_records  # Mission 42
from brain_nexus.media import s3_store  # Batch 8 lane C
from brain_nexus.media import artifacts as media_artifacts  # Mission 41 lane B: authorized reads
from brain_nexus.media.store import MediaStoreError  # Mission 41 lane B
from brain_nexus.media.render import production  # Batch 8 lane C
from brain_nexus.media import retention as media_retention  # Batch 9 lane 4
from brain_nexus.media import templates as media_templates  # Batch 9 lane 4
from brain_nexus.media.render import ffmpeg_caps, production_b9  # Batch 9 lane 4
from brain_nexus.media import presenter_timeline_models as TM  # Mission 37 lane A3/I

STORE_ENV = "BN_MEDIA_STORE_DIR"
WRITE_ROLES = frozenset({"publisher", "brand_editor"})


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = None


class SubtitlesBody(_Body):
    segments: list[subtitles.ScriptSegment] = Field(min_length=1, max_length=500)
    language: str | None = Field(default=None, pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    media_duration_ms: int | None = Field(default=None, ge=0)


class SubtitleCheckBody(_Body):
    text: str = Field(min_length=1, max_length=500_000)
    format: Literal["srt", "vtt"]
    media_duration_ms: int | None = Field(default=None, ge=0)


class CompositionBody(_Body):
    storyboard: timeline.Storyboard
    pacing_rules: timeline.PacingRules = timeline.PacingRules()


class TransformBody(_Body):
    storyboard: timeline.Storyboard
    target_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
    format: Literal["short_video", "long_video"]


class RightsItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    provenance: Provenance | None = None


class RightsBody(_Body):
    use: str = Field(min_length=1, max_length=40)
    as_of: str
    assets: list[RightsItem] = Field(min_length=1, max_length=200)


class TaskBody(_Body):
    kind: Literal["image", "voiceover"]
    image: provider_tasks.ImageTask | None = None
    voiceover: provider_tasks.VoiceTask | None = None
    provider_id: str = Field(default="mock", pattern=r"^[a-z][a-z0-9_-]{0,63}$")


# ---- Batch 7 lane C: local rendering (Pillow / FFmpeg), typed downloads -------------------------------------
from brain_nexus.agents.central_brain.skills_creative import DesignOutput  # noqa: E402
from brain_nexus.agents.central_brain.skills_media_b6 import Translation  # noqa: E402
from brain_nexus.agents.central_brain.skills_video import CaptionOutput, CoverOutput, StoryboardOutput  # noqa: E402

ProfileKey = Literal["whatsapp:static_post", "whatsapp:carousel", "youtube:static_post", "youtube:carousel"]


class RenderStaticBody(_Body):
    headline: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=600)
    footer: str = Field(default="", max_length=300)
    profile_key: ProfileKey = "whatsapp:static_post"
    image_format: Literal["png", "jpeg"] = "png"
    workflow_id: Literal["W10", "W12"] = "W10"


class RenderThumbnailBody(_Body):
    variant: Literal["16:9", "9:16"]
    headline: str | None = Field(default=None, min_length=1, max_length=200)
    cover: CoverOutput | None = None  # W08/W09 A20 C056 output: A20 C025 selects, the selection is rendered
    workflow_id: Literal["W08", "W09", "W10"] = "W09"
    image_format: Literal["png", "jpeg"] = "jpeg"


class RenderVideoBody(_Body):
    format: Literal["short_video", "long_video"]
    storyboard: StoryboardOutput
    captions: CaptionOutput | None = None
    translations: list[Translation] = Field(default_factory=list, max_length=10)
    width: int | None = Field(default=None, ge=64, le=1920)
    height: int | None = Field(default=None, ge=64, le=1920)
    fps: int | None = Field(default=None, ge=1, le=60)
    max_duration_ms: int | None = Field(default=None, ge=1000, le=600_000)
    burn_in: bool = True
    # final mission fm-4-media: requested caption locales; one without a human translation is HELD by A21 C032
    target_locales: list[Annotated[str, Field(pattern=r"^[a-z]{2}(-[A-Z]{2})?$")]] = Field(default_factory=list,
                                                                                         max_length=10)


class RenderW10Body(_Body):
    design: DesignOutput
    profile_key: ProfileKey = "whatsapp:static_post"


# ---- Batch 8 lane C request bodies -----------------------------------------------------------------------
class RenderCarouselBody(_Body):
    design: DesignOutput
    profile_key: Literal["whatsapp:carousel", "youtube:carousel"] = "whatsapp:carousel"
    slideshow: bool = False
    slide_ms: int = Field(default=3000, ge=1000, le=15_000)
    width: int | None = Field(default=None, ge=64, le=1920, multiple_of=2)
    height: int | None = Field(default=None, ge=64, le=1920, multiple_of=2)


class RenderW06Body(_Body):
    headline: str = Field(min_length=1, max_length=200)
    body: str = Field(default="", max_length=600)
    footer: str = Field(default="", max_length=300)
    image_format: Literal["png", "jpeg"] = "png"


class VoiceoverBody(_Body):
    task_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
    segments: list[subtitles.ScriptSegment] = Field(default_factory=list, max_length=500)
    storyboard: StoryboardOutput | None = None
    workflow_id: Literal["W06", "W08", "W09", "W10", "W12"] | None = None
    voice_id: str | None = Field(default=None, max_length=100)
    provider_id: str = Field(default="mock", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    language: str = Field(default="en", pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    submit: bool = False  # True: send through the provider gateway (mock answers; real refused). Default: prepare
    speech_model: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,128}$")  # ElevenLabs model of the run's choice
    direction: Direction | None = None  # pace, delivery and pronunciations of the run's choice; null: the settings


class SubtitleSyncBody(_Body):
    text: str = Field(min_length=1, max_length=500_000)
    format: Literal["srt", "vtt"]
    media_duration_ms: int = Field(ge=1, le=86_400_000)
    windows: list[tuple[int, int]] = Field(default_factory=list, max_length=2000)


class ImageGenerateBody(_Body):
    image: provider_tasks.ImageTask
    provider_id: str = Field(default="mock", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    submit: bool = False


class PresenterVideoBody(_Body):  # 2026-12-21 office HeyGen lane
    video: video_tasks.AvatarVideoTask
    provider_id: str = Field(default="mock", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    workflow_id: Literal["W08", "W09"] | None = None
    submit: bool = False
    retry: bool = False  # home lane B: a new attempt only after a FAILED (not charged) render; consent re-checked
    run_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class PresenterEstimateBody(_Body):  # home lane B: cost before submission (multi-clip videos)
    script: str = Field(min_length=1, max_length=20_000)
    provider_id: str = Field(default="mock", pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    speed: float = Field(default=1.0, ge=0.5, le=1.5)
    max_clips: int = Field(default=3, ge=1, le=8)


class MediaRightsBody(_Body):
    decision: Literal["CLEARED", "RESTRICTED", "REVOKED"]
    uses: list[Literal["youtube", "whatsapp", "telegram", "facebook"]] = Field(default_factory=list, max_length=4)
    evidence_ref: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{2,200}$",
                                     description="reference to the licence record; never the document or a secret")
    licensor: str | None = Field(default=None, min_length=1, max_length=200)
    expires_at: AwareDatetime | None = None
    reason: str = Field(min_length=3, max_length=500)


class LifecycleBody(_Body):
    action: Literal["soft_delete", "restore", "request_purge"]
    reason: str | None = Field(default=None, max_length=500)


_PREVIEWABLE = frozenset({"image/png", "image/jpeg", "image/gif", "video/mp4", "audio/wav", "text/vtt",
                          "audio/mpeg", "video/webm"})  # audio/mpeg: B9-4 (provider speech); webm: fm-4 delivery


_EXT = {"image/png": "png", "image/jpeg": "jpg", "video/mp4": "mp4", "audio/wav": "wav", "text/vtt": "vtt",
        "application/x-subrip": "srt", "image/svg+xml": "svg", "image/gif": "gif", "audio/mpeg": "mp3",
        "video/webm": "webm", "application/json": "json"}  # fm-4-media: webm delivery, capability-run records


_RANGE_RESPONSES: dict[int | str, dict[str, Any]] = {  # final mission fm-4-media
    206: {"description": "one byte range (Range: bytes=start-end | start- | -suffix); Content-Range set"},
    416: {"description": "range not satisfiable; Content-Range: bytes */size"}}


def _download_mime(info_mime: str | None, data: bytes) -> str:
    if info_mime:
        return info_mime
    head = data[:64].lstrip(b"\xef\xbb\xbf")
    if head.startswith(b"WEBVTT"):
        return "text/vtt"
    if head[:1].isdigit() and b"-->" in data[:200]:
        return "application/x-subrip"
    return "application/octet-stream"


PRESENTER = "presenter"  # what a client reads and may send instead of the name of the service behind it
_SERVICE = "heygen"


def _service_id(asked: str) -> str:
    return _SERVICE if asked == PRESENTER else asked


def presenter_words(p: Principal, answer: Any) -> Any:
    """Mission 45: which service makes the presenter clips is not told to a client. The platform's own people read the answer
    as it is; for everybody else the id becomes ``presenter``, the name in a sentence is replaced and links to it are left out."""
    if p.scope.tenant_id == operator_tenant():
        return answer

    def plain(x: Any) -> Any:
        if isinstance(x, dict):
            return {k: plain(v) for k, v in x.items()}
        if isinstance(x, list | tuple):
            return [plain(v) for v in x]
        if not isinstance(x, str) or _SERVICE not in x.lower():
            return x
        if x.lower() == _SERVICE:
            return PRESENTER
        return None if x.startswith("https://") else re.sub(_SERVICE, "presenter service", x, flags=re.I)

    return plain(answer)


def presenter_sum(p: Principal, answer: dict[str, Any]) -> dict[str, Any]:
    """The presenter part for somebody signed in for a client: what the service charges, the price it comes from and its limits are for the
    platform only (Mission 46). The answer still says whether the price of a clip is settled."""
    if sees_supplier_costs(p) or not is_client_person(p):
        return presenter_words(p, answer)
    out = without_amounts(answer)
    if "cost_estimate" in out:
        out["cost_estimate"] = None
    if "spend_limits" in out:
        out["spend_limits"] = {"state": answer["spend_limits"]["state"]}
        out["cost_note"] = "the price of a clip is not settled yet" if answer["per_video_microcredits"] is None else "the platform sees the amount"
    return presenter_words(p, out)


def build_media_router(svc: SandboxService) -> APIRouter:
    # Mission 43: a platform administrator may read one client's brand here (GET only, audited; core/client_read.py)
    r = APIRouter(prefix="/sandbox/v1/creative", dependencies=[Depends(client_scope)])

    def scope(authorization: str | None, brand_id: str | None, *, write: bool = False) -> tuple[Principal, str]:
        p = svc.principal(authorization)  # a client principal is refused
        if write and not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "media writes need the publisher or brand_editor role")
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": b, "t": p.scope.tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return p, b

    def own_file(p: Principal, brand: str, sha: str) -> None:
        if (why := asset_scope.not_theirs(svc.db, p, brand, sha)) is not None:  # Mission 46
            raise SandboxError(403, "SCOPE_DENIED", why)

    def _owner_check(t: str, b: str, sha: str) -> None:
        """Mission 41 lane B: DB/RLS ownership + lifecycle (the existing authorized path) before a provider read."""
        try:
            media_artifacts.access_state(svc.db, t, b, sha)
        except media_artifacts.AccessRefused as e:
            raise SandboxError(e.status, e.code, e.message) from e

    def store() -> LocalAssetStore:
        root = os.environ.get(STORE_ENV)
        # Batch 8 lane C: BN_MEDIA_STORE_BACKEND=s3 selects the S3-compatible store (Garage); local stays the default.
        # Mission 41 lane B: cloudinary needs the live activation records (checked in the database); any refusal is
        # explicit (503 CLOUDINARY_NOT_AUTHORIZED / MEDIA_STORE_NOT_CONFIGURED), never a fallback to another store.
        if s3_store.selected_backend() != "local":
            try:
                return s3_store.store_from_env(root, db=svc.db, owner_check=_owner_check)  # type: ignore[return-value]
            except (MediaStoreError, ValueError) as e:
                code = getattr(e, "code", None)
                raise SandboxError(503, code if code == "CLOUDINARY_NOT_AUTHORIZED" else "MEDIA_STORE_NOT_CONFIGURED",
                                   str(e)[:300], details={"codes": list(e.codes)} if getattr(e, "codes", ()) else None
                                   ) from e
        if not root:
            raise SandboxError(503, "MEDIA_STORE_NOT_CONFIGURED", f"{STORE_ENV} is not set (local store disabled)")
        return LocalAssetStore(root)

    @r.get("/profiles", response_model=M.CreativeProfilesResponse)
    def profiles(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        from brain_nexus.agents.central_brain.youtube_profiles import proposals_view

        return proposals_view()

    @r.post("/subtitles", response_model=M.SubtitlesResponse)
    def make_subtitles(body: SubtitlesBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        scope(authorization, body.brand_id)
        cues = subtitles.cues_from_script(body.segments)
        return {"cues": [c.model_dump() for c in cues], "srt": subtitles.render_srt(cues),
                "vtt": subtitles.render_vtt(cues, language=body.language),
                "errors": subtitles.validate_cues(cues, media_duration_ms=body.media_duration_ms),
                "speech_recognized": False, "machine_translated": False, "synthetic": True}

    @r.post("/subtitles/validate", response_model=M.SubtitleCheckResponse)
    def check_subtitles(body: SubtitleCheckBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        scope(authorization, body.brand_id)
        cues, parse_errors = subtitles.parse_subtitles(body.text, body.format)
        errs = parse_errors + (subtitles.validate_cues(cues, media_duration_ms=body.media_duration_ms)
                               if cues else [])
        return {"cues": len(cues), "errors": errs, "valid": not errs, "synthetic": True}

    @r.post("/composition", response_model=M.CompositionResponse)
    def composition(body: CompositionBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        scope(authorization, body.brand_id)
        m = timeline.composition_manifest(body.storyboard)
        return {"manifest": m, "pacing": timeline.pacing_report(m, body.pacing_rules),
                "preview_svg": preview.storyboard_svg(body.storyboard),
                "rendered": {"storyboard_svg": True, "video": False, "audio": False}, "synthetic": True}

    @r.post("/transform", response_model=M.TransformResponse)
    def transform(body: TransformBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        scope(authorization, body.brand_id)
        from brain_nexus.agents.central_brain.youtube_profiles import PROPOSED_YOUTUBE_CREATIVE_PROFILES

        prof = PROPOSED_YOUTUBE_CREATIVE_PROFILES[body.format]
        try:
            out, notes = timeline.transform_spec(body.storyboard, frame=(prof.width, prof.height), fps=prof.fps,
                                                 max_duration_ms=prof.max_duration_s * 1000, target_id=body.target_id)
        except timeline.SceneError as e:
            raise SandboxError(422, "VALIDATION_FAILED", str(e)) from e
        return {"storyboard": out.model_dump(mode="json"), "notes": notes, "profile_id": prof.profile_id,
                "profile_status": prof.status, "synthetic": True}

    @r.post("/rights/check", response_model=M.RightsCheckResponse)
    def rights(body: RightsBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        scope(authorization, body.brand_id)
        items = [rights_decision(a.asset_sha256, a.provenance, use=body.use, as_of=body.as_of).model_dump()
                 for a in body.assets]
        return {"items": items, "all_publishable": all(i["publishable"] for i in items), "synthetic": True}

    @r.post("/tasks/prepare", response_model=M.TaskPrepareResponse)
    def prepare(body: TaskBody, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, body.brand_id, write=True)
        corr = getattr(request.state, "correlation_id", "missing-correlation-id")
        if body.kind == "image" and body.image is not None:
            prep = provider_tasks.prepare_image(body.image, tenant_id=p.scope.tenant_id, brand_id=b,
                                                correlation_id=corr, provider_id=body.provider_id)
        elif body.kind == "voiceover" and body.voiceover is not None:
            prep = provider_tasks.prepare_voiceover(body.voiceover, tenant_id=p.scope.tenant_id, brand_id=b,
                                                    correlation_id=corr, provider_id=body.provider_id)
        else:
            raise SandboxError(422, "VALIDATION_FAILED", f"{body.kind} task body is required")
        req = prep.request
        return {"task_id": prep.task_id, "status": prep.status, "reason": prep.reason,
                "spec_sha256": prep.spec_sha256, "generation": prep.generation, "sent": False,
                "request": None if req is None else {
                    "operation": req.operation.value, "provider_id": req.provider_id,
                    "idempotency_key": req.idempotency_key, "options": req.options,
                    "max_output_units": req.max_output_units, "untrusted_input": True},
                "synthetic": True}

    def _told(p: Principal, rec: StoredAsset) -> dict[str, Any]:
        """A stored file as this person may read it: which service made it is for the platform."""
        out = rec.model_dump(mode="json")
        return client_words.asset(out) if is_client_person(p) else out

    @r.post("/assets", status_code=201, response_model=M.UploadedAssetResponse)
    async def upload(request: Request, brand_id: str | None = Query(default=None), label: str = Query(default=""),
                     property_id: str | None = Query(default=None, max_length=128, description="the page or channel this file is for"),
                     whole_brand: bool = Query(default=False, description="the file is for every page and channel of the brand"),
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id, write=True)
        named = property_id is not None or whole_brand
        if property_id is not None and whole_brand:
            raise SandboxError(422, "VALIDATION_FAILED", "a file is for one page or channel, or for the whole brand")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if property_id is not None and (p.scope.property_id not in (None, property_id) or not asset_scope.is_open(conn, p.scope.tenant_id, b, property_id)):
                raise SandboxError(404, "PROPERTY_NOT_FOUND", "this brand has no such page or channel")
        data = await request.body()
        if not data or len(data) > MAX_ASSET_BYTES:
            raise SandboxError(422, "VALIDATION_FAILED", "asset body must be 1 byte .. 64 MiB")
        st = store()
        rec = st.put(p.scope.tenant_id, b, data, Provenance(source="manual_upload", recorded_by=p.actor_id),
                     label=label[:200])
        if p.human:  # PostgreSQL is authoritative for every stored file, on every backend
            _register_one(p, b, st, rec)
            if named:
                own = registry().get(p.scope.tenant_id, b, rec.sha256)
                with svc.db.scoped(p.scope.tenant_id, b) as conn:
                    asset_scope.name(conn, p.scope.tenant_id, b, own["asset_id"], property_id, by=p.actor_id)  # type: ignore[index]
        made_for = (registry().get(p.scope.tenant_id, b, rec.sha256) or {}).get("made_for")
        # A workload never registers a non-synthetic asset (media_asset_events_guard). Its upload stays on local storage,
        # and the library's record comparison lists it until a person registers it.
        now = format_utc(utc_now_ms())
        return {**_told(p, rec), "made_for": made_for,
                "rights": rights_decision(rec.sha256, rec.provenance, use="any", as_of=now).model_dump()}

    @r.get("/assets", response_model=M.AssetListResponse)
    def list_assets(brand_id: str | None = Query(default=None),
                    authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        return {"items": [_told(p, a) for a in store().list(p.scope.tenant_id, b)], "synthetic": True}

    def _head(p: Principal, b: str, sha: str):
        try:
            return store().head(p.scope.tenant_id, b, sha)
        except AssetNotFound as e:
            raise SandboxError(404, "NOT_FOUND", "asset not found") from e

    @r.get("/assets/{sha}", response_model=StoredAsset)
    def asset(sha: str, brand_id: str | None = Query(default=None),
              authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        return _told(p, _head(p, b, sha))

    @r.get("/assets/{sha}/validate", response_model=M.AssetValidateResponse)
    def validate_asset(sha: str, format: Literal["short_video", "long_video"] = Query(),
                       role: Literal["video", "cover", "voiceover"] = Query(), brand_id: str | None = Query(default=None),
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        rec = _head(p, b, sha)
        _authorized_read(p, b, sha)
        try:
            store().get(p.scope.tenant_id, b, sha)  # verifies the content hash before reporting
        except AssetCorrupted as e:
            raise SandboxError(409, "ASSET_CORRUPTED", "stored bytes do not match the content hash") from e
        rules = validation.voiceover_rules() if role == "voiceover" else validation.youtube_rules(format, role)
        return {"asset_sha256": sha, "report": validation.validate_media(rec.info, rules).model_dump(),
                "synthetic": True}


    # ---- Batch 7 lane C: rendering + download ------------------------------------------------------------
    def _ctx(p: Principal, b: str, request: Request) -> render.RenderContext:
        return render.RenderContext(store=store(), tenant_id=p.scope.tenant_id, brand_id=b,
                                    as_of=format_utc(utc_now_ms()), recorded_by=p.actor_id, db=svc.db,
                                    correlation_id=getattr(request.state, "correlation_id", "missing-correlation-id"))

    @r.get("/renderer", response_model=M.RendererStatusResponse)
    def renderer(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        ok = render_engine.ffmpeg_path() is not None
        return {"ffmpeg_available": ok, "image_renderer": "pillow",
                "video_renderer": "ffmpeg" if ok else "RENDERER_UNAVAILABLE",
                "ffmpeg_license": render_engine.FFMPEG_LICENSE, "font_license": render_engine.FONT_LICENSE,
                "layout_id": render_image.SANDBOX_LAYOUT["layout_id"], "layout_brand_approved": False,
                "real_generation": "DISABLED_REAL_MOCK_ONLY", "synthetic": True}

    @r.post("/render/static", response_model=render.RenderBundle)
    def render_static(body: RenderStaticBody, request: Request,
                      authorization: str | None = Header(default=None)) -> render.RenderBundle:
        p, b = scope(authorization, body.brand_id, write=True)
        return _registered(p, b, request, render.render_static_creative(
            _ctx(p, b, request), headline=body.headline, body=body.body, footer=body.footer,
            profile_key=body.profile_key, image_format=body.image_format, workflow_id=body.workflow_id))

    @r.post("/render/w10", response_model=render.RenderBundle)
    def render_w10(body: RenderW10Body, request: Request,
                   authorization: str | None = Header(default=None)) -> render.RenderBundle:
        p, b = scope(authorization, body.brand_id, write=True)
        return _registered(p, b, request, render.render_w10_design(_ctx(p, b, request), body.design,
                                                          profile_key=body.profile_key))

    @r.post("/render/thumbnail", response_model=render.RenderBundle)
    def render_thumb(body: RenderThumbnailBody, request: Request,
                     authorization: str | None = Header(default=None)) -> render.RenderBundle:
        p, b = scope(authorization, body.brand_id, write=True)
        ctx = _ctx(p, b, request)
        if body.cover is not None:
            if body.workflow_id == "W10":
                raise SandboxError(422, "VALIDATION_FAILED", "cover concepts are W08/W09 outputs")
            return _registered(p, b, request, render.render_thumbnail_from_cover(  # final mission fm-4-media: registered
                ctx, body.cover, workflow_id=body.workflow_id,
                fmt="short_video" if body.variant == "9:16" else "long_video", image_format=body.image_format))
        if body.headline is None:
            raise SandboxError(422, "VALIDATION_FAILED", "headline or cover is required")
        return _registered(p, b, request, render.render_thumbnail(ctx, headline=body.headline, variant=body.variant,
                                                         image_format=body.image_format, workflow_id=body.workflow_id))

    @r.post("/render/video", response_model=render.RenderBundle)
    def render_video(body: RenderVideoBody, request: Request,
                     authorization: str | None = Header(default=None)) -> render.RenderBundle:
        p, b = scope(authorization, body.brand_id, write=True)
        if (body.width is None) != (body.height is None):
            raise SandboxError(422, "VALIDATION_FAILED", "width and height go together")
        if body.width is not None and body.height is not None and (body.width % 2 or body.height % 2):
            raise SandboxError(422, "VALIDATION_FAILED", "width and height must be even (yuv420p)")
        dims = (body.width, body.height) if body.width is not None and body.height is not None else None
        tr = tuple(t.model_dump(mode="json") for t in body.translations)
        ctx = _ctx(p, b, request)
        if body.format == "short_video":
            return _registered(p, b, request, render.render_short_from_w09(ctx, body.storyboard, body.captions,
                                                                  translations=tr, dims=dims, fps=body.fps,
                                                                  burn_in=body.burn_in,
                                                                  target_locales=tuple(body.target_locales)))
        return _registered(p, b, request, render.render_longform_from_w08(ctx, body.storyboard, body.captions, translations=tr,
                                                                 dims=dims, fps=body.fps, burn_in=body.burn_in,
                                                                 max_duration_ms=body.max_duration_ms,
                                                                 target_locales=tuple(body.target_locales)))

    @r.get("/assets/{sha}/download", response_class=Response,
           responses={200: {"description": "the stored bytes; X-Content-SHA256 carries the verified content hash",
                            "content": {m: {} for m in sorted(set(_EXT))}},
                      **_RANGE_RESPONSES})
    def download(sha: str, request: Request, brand_id: str | None = Query(default=None),
                 authorization: str | None = Header(default=None)) -> Response:
        p, b = scope(authorization, brand_id)
        rec = _head(p, b, sha)
        _authorized_read(p, b, sha)
        try:
            data = store().get(p.scope.tenant_id, b, sha)  # verifies the content hash before serving
        except AssetCorrupted as e:
            raise SandboxError(409, "ASSET_CORRUPTED", "stored bytes do not match the content hash") from e
        mime = _download_mime(rec.info.mime_type, data)
        return _ranged(request, data, mime, sha, {  # final mission fm-4-media: single byte ranges (206/416)
            "X-Content-SHA256": sha, "X-Synthetic": "true" if rec.provenance.synthetic else "false",
            "Content-Disposition": f'attachment; filename="{"TEST-FIXTURE_" if rec.provenance.synthetic else ""}{sha[:16]}.'
                                   f'{_EXT.get(mime, "bin")}"',
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

    # ---- Batch 8 lane C: carousel, voiceover, subtitle sync, W06, image generation, previews, lifecycle -------
    def registry() -> media_lifecycle.MediaAssetRegistry:
        return media_lifecycle.MediaAssetRegistry(svc.db)

    def _backend() -> Literal["local", "s3", "cloudinary"]:
        be = s3_store.selected_backend()
        return be if be in ("s3", "cloudinary") else "local"  # type: ignore[return-value]

    def _authorized_read(p: Principal, b: str, sha: str) -> None:
        """Mission 41 lane B: a Cloudinary-held asset is served only while DB ownership + lifecycle allow it."""
        if _backend() == "cloudinary":
            _owner_check(p.scope.tenant_id, b, sha)
            return
        a = registry().get(p.scope.tenant_id, b, sha)
        if a is not None and a["state"] == "PURGED":  # removed for good: nobody opens it, also while its file waits for removal
            raise SandboxError(410, "ASSET_PURGED", "this file was removed for good and can no longer be opened")

    def _register_one(p: Principal, b: str, st: Any, rec: Any, role: str | None = None, run: str | None = None) -> None:
        from brain_nexus.media.cloudinary_ops import storage_identity

        pol, _ = media_retention.load_policy(p.scope.tenant_id)
        be, key, obj = storage_identity(st, p.scope.tenant_id, b, rec.sha256)
        registry().register(p.scope.tenant_id, b, rec, backend=be, storage_key=key, actor_id=p.actor_id,
                            actor_human=p.human, use="any", storage_object=obj, asset_role=role, run=run,
                            retention_days=pol.days_for(synthetic=rec.provenance.synthetic,
                                                        source=rec.provenance.source))

    def _registered(p: Principal, b: str, request: Request, bundle: Any) -> Any:
        """Record every stored asset of a bundle in ``media_assets`` (idempotent; lifecycle starts ACTIVE).
        Final mission fm-4-media: also the persisted capability-run records (``capability_runs[].record_sha256``)."""
        st, be, run = store(), _backend(), getattr(request.state, "correlation_id", None)
        pol, _ = media_retention.load_policy(p.scope.tenant_id)  # Batch 9 lane 4: per-tenant retention
        runs = getattr(bundle, "capability_runs", None) or getattr(bundle, "runs", ())
        shas = list(dict.fromkeys([*(a.asset_sha256 for a in bundle.assets),
                                   *(r.record_sha256 for r in runs if r.record_sha256)]))
        roles = asset_roles.roles_of([{"sha256": a.asset_sha256, "role": getattr(a, "role", None)}
                                      for a in bundle.assets])
        for sha in shas:
            rec = st.head(p.scope.tenant_id, b, sha)
            if be == "cloudinary":
                _register_one(p, b, st, rec, roles.get(sha), run)
                continue
            key = (st._obj_keys(p.scope.tenant_id, b, sha)[0] if be == "s3"
                   else f"{p.scope.tenant_id}/{b}/objects/{sha[:2]}/{sha}")
            registry().register(p.scope.tenant_id, b, rec, backend=be, storage_key=key, actor_id=p.actor_id,
                                actor_human=p.human, use="any", asset_role=roles.get(sha), run=run,
                                retention_days=pol.days_for(synthetic=rec.provenance.synthetic,
                                                            source=rec.provenance.source))
        return bundle

    def _gateway(submit: bool) -> Any:
        if not submit:
            return None
        from brain_nexus.connectors.provider_gateway import ProviderGateway

        from brain_nexus.connectors.provider_setup import configure_gateway

        # Batch 9 integration: same local routes, rates, per-image ceilings and OpenAI factory as the Central Brain
        # (registration only). Every real-mode gate still applies: owner verification of the config, provider
        # approval, independent billing approval, named-human GO, cap, kill switch, BN_PROVIDER_REAL_ENABLED.
        return configure_gateway(ProviderGateway(svc.db, svc.settings))

    @r.post("/render/carousel", response_model=render.RenderBundle)
    def render_carousel(body: RenderCarouselBody, request: Request,
                        authorization: str | None = Header(default=None)) -> render.RenderBundle:
        p, b = scope(authorization, body.brand_id, write=True)
        if (body.width is None) != (body.height is None):
            raise SandboxError(422, "VALIDATION_FAILED", "width and height go together")
        dims = (body.width, body.height) if body.width is not None and body.height is not None else None
        return _registered(p, b, request, production.render_carousel(_ctx(p, b, request), body.design,
                                                            profile_key=body.profile_key, slideshow=body.slideshow,
                                                            slide_ms=body.slide_ms, dims=dims))

    @r.post("/render/w06", response_model=render.RenderBundle)
    def render_w06(body: RenderW06Body, request: Request,
                   authorization: str | None = Header(default=None)) -> render.RenderBundle:
        p, b = scope(authorization, body.brand_id, write=True)
        return _registered(p, b, request, production.render_w06_static(_ctx(p, b, request), headline=body.headline,
                                                              body=body.body, footer=body.footer,
                                                              image_format=body.image_format))

    @r.post("/voiceover/prepare", response_model=render.RenderBundle)
    def voiceover_prepare(body: VoiceoverBody, request: Request,
                          authorization: str | None = Header(default=None)) -> render.RenderBundle:
        p, b = scope(authorization, body.brand_id, write=True)
        if (body.storyboard is None) == (not body.segments):
            raise SandboxError(422, "VALIDATION_FAILED", "give either segments or a storyboard")
        segs = body.segments or production.segments_from_shots(body.storyboard.shots)  # type: ignore[union-attr]
        ctx = _ctx(p, b, request)
        ctx.gateway, ctx.principal = _gateway(body.submit), (p if body.submit else None)
        return _registered(p, b, request, production.prepare_voiceover(ctx, segments=segs, workflow_id=body.workflow_id,
                                                              task_id=body.task_id, voice_id=body.voice_id,
                                                              provider_id=body.provider_id, language=body.language,
                                                              speech_model=body.speech_model, direction=body.direction))

    @r.post("/subtitles/sync", response_model=M.SubtitleSyncResponse)
    def subtitles_sync(body: SubtitleSyncBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        scope(authorization, body.brand_id)
        cues, errs = subtitles.parse_subtitles(body.text, body.format)
        if errs:
            raise SandboxError(422, "VALIDATION_FAILED", "; ".join(errs)[:400])
        win = [(w[0], w[1]) for w in body.windows] or None
        return production.subtitle_sync_report(cues, media_duration_ms=body.media_duration_ms, windows=win)

    def paid(p: Principal, b: str, work: wc.Work, kind: str) -> Any:
        try:
            return wc.hold_order(svc.db, p.scope.tenant_id, b, work, p.actor_id, kind)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details or None) from e

    @r.post("/image/generate", response_model=M.ImageGenerateResponse)
    def image_generate(body: ImageGenerateBody, request: Request,
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, body.brand_id, write=True)
        ctx = _ctx(p, b, request)
        ctx.gateway, ctx.principal = _gateway(body.submit), (p if body.submit else None)
        held, im = None, body.image
        if body.submit and body.provider_id != "mock":  # Mission 45: a real picture outside a piece uses the client's credits
            name = hashlib.sha256(f"{im.brief}|{im.width}x{im.height}|{im.quality}".encode()).hexdigest()[:24]
            held = paid(p, b, wc.Work(f"picture:{b}:{im.task_id}:{name}", wc.picture_unit(im.width, im.height), im.n), "generation")
        res = production.generate_image(ctx, im, provider_id=body.provider_id)
        if res.get("decision") != "HOLD" or res.get("prepared") == "HELD":  # else nobody knows yet whether it was made
            made = im.n if res.get("decision") == "ALLOW" and res.get("asset") else 0
            wc.end_order(svc.db, p.scope.tenant_id, held, made, "the picture was made" if made else "no picture was made")
        return res

    @r.post("/video/presenter", response_model=M.PresenterVideoResponse)
    def presenter_video(body: PresenterVideoBody, request: Request,
                        authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Presenter/avatar segment (HeyGen pilot, A19 C052) through the gateway only; mock in the sandbox."""
        from brain_nexus.media.render.presenter_video import generate_presenter_video

        p, b = scope(authorization, body.brand_id, write=True)
        ctx = _ctx(p, b, request)
        ctx.gateway, ctx.principal = _gateway(body.submit), (p if body.submit else None)
        provider = _service_id(body.provider_id)
        held = None
        if body.submit and provider != "mock":  # Mission 45: held here, used or given back when the video job ends
            from brain_nexus.media.render.presenter_video import _increment

            v = body.video
            held = paid(p, b, wc.Work(wc.clip_base(b, v.task_id, video_tasks.script_sha256(v.script)), "presenter_second", int(
                video_tasks.duration_bound_s(v.script, speed=v.speed, billing_increment_s=_increment()))), "generation")
        # home lane B: submissions are durable, idempotent video jobs (migration 0022)
        res = generate_presenter_video(ctx, body.video, provider_id=provider, workflow_id=body.workflow_id,
                                       db=svc.db if body.submit else None, retry=body.retry, actor_id=p.actor_id,
                                       run_id=body.run_id)
        if held is not None and held.new and (res.get("duplicate") or not res.get("job")):  # nothing new was ordered
            wc.end_order(svc.db, p.scope.tenant_id, held, 0, "the clip was there already")
        return presenter_sum(p, res)

    # ---- home lane B: presenter video jobs (status, cancel, reconcile-by-id, readiness) -------------------------
    from brain_nexus.media import presenter_models as PM
    from brain_nexus.media import video_jobs as vjobs

    def _job_view(b: str, job: dict[str, Any] | None) -> dict[str, Any]:
        from brain_nexus.media.render.presenter_video import job_out

        if job is None:
            raise SandboxError(404, "NOT_FOUND", "video job not found")
        return job_out(job, b)  # type: ignore[return-value]

    @r.get("/video/presenter/readiness", response_model=PM.PresenterReadiness)
    def presenter_readiness(brand_id: str | None = Query(default=None),
                            authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Consent/readiness state for the Studio panel. Reads local config only: no provider call, no key read."""
        from datetime import date as _date

        from brain_nexus.media.render.presenter_video import _consents, consents_for

        if brand_id is None and is_platform_admin(who := svc.principal(authorization)):
            p, b = who, ""  # the platform's readiness page asks for the installation, not for a brand
        else:
            p, b = scope(authorization, brand_id)
        reg: Literal["ABSENT", "LOADED", "INVALID"] = "ABSENT"
        try:
            cons = _consents()
            from brain_nexus.config.environment import REPO_ROOT

            reg = "LOADED" if (REPO_ROOT / ".local" / "heygen_avatars.json").is_file() else "ABSENT"
        except (ValueError, OSError):
            cons, reg = {}, "INVALID"
        if b:
            cons = consents_for(svc.db, p.scope.tenant_id, b, "heygen")  # what stands for this brand, withdrawals counted
        gw = _gateway(True)
        today = _date.today()
        from brain_nexus.media.render.presenter_video import cost_bound

        rate_ok = cost_bound(gw, p.scope.tenant_id, b, "heygen", 60)["cost_bound_microcredits"] is not None
        spec = gw.registry.get("heygen") if gw is not None else None
        decision = gw._decision(spec) if spec is not None else None  # noqa: SLF001 - read-only registry decision
        real = bool(gw.real_execution_enabled()) if gw is not None else False
        entries = [{"avatar_id": c.avatar_id, "subject": c.subject, "voice_ids": list(c.voice_ids),
                    "allowed_uses": list(c.allowed_uses), "expires_on": c.expires_on.isoformat(),
                    "in_force": c.expires_on >= today, "covers_brand": b in c.brands} for c in cons.values()]
        # Mission 45: whose presenters other brands have, names of settings and decisions of the platform stay with it
        whole = is_platform_admin(p)
        if not whole:
            entries = [e for e in entries if e["covers_brand"]]
        blockers = []
        if not real:
            blockers.append("REAL_EXECUTION_DISABLED: BN_PROVIDER_REAL_ENABLED is not 1 (paid execution OFF)" if whole else
                            "REAL_EXECUTION_DISABLED: real orders are switched off")
        if decision not in ("APPROVED",):
            blockers.append(f"PROVIDER_NOT_APPROVED: heygen registry decision {decision or 'unknown'} (P06)" if whole else
                            "PROVIDER_NOT_APPROVED: the platform has not approved this service yet")
        if not whole:
            decision = None
        if not rate_ok:
            blockers.append("COST_UNKNOWN: no owner-verified per-second heygen rate (PENDING_OWNER)" if whole else
                            "COST_UNKNOWN: the price of a clip is not settled yet")
        if not any(e["in_force"] and e["covers_brand"] for e in entries):
            blockers.append("AVATAR_CONSENT_MISSING: no in-force consent covering this brand")
        blockers.append("ACTIVATION_RECORDS: owner verification, billing approval and named-human GO are required")
        return presenter_words(p, {
            "providers": ["mock", _SERVICE], "real_execution_enabled": real, "service_decision": decision,
            "rate_configured": rate_ok, "consents": entries, "consent_registry": reg,
            "renderer_available": render_engine.ffmpeg_path() is not None, "blockers": blockers})

    @r.get("/video/presenter/catalog", response_model=PM.PresenterCatalog)
    def presenter_catalog(brand_id: str | None = Query(default=None),
                          source: Literal["heygen", "presenter", "mock"] = Query(default="heygen"),
                          use: Literal["presenter_segment", "long_form_intro", "short_presenter"] = Query(
                              default="long_form_intro"),
                          authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Avatar/voice selection. ``heygen``: the catalog a HUMAN cached with ``./dev.sh heygen catalog`` (served
        read-only; the backend never fetches it), each avatar with its consent state for this brand and use.
        ``mock``: the labelled synthetic mock catalog. No provider call, no key read."""
        from brain_nexus.media import presenter_catalog as pc
        from brain_nexus.media.render.presenter_video import consents_for

        p, b = scope(authorization, brand_id)
        if source == "mock":
            return presenter_words(p, pc.mock_catalog(use=use))
        cons = consents_for(svc.db, p.scope.tenant_id, b, "heygen")  # an invalid registry = no consent; a withdrawn one is none
        try:
            cache = pc.load_cache()
        except pc.CatalogError as e:
            view = pc.catalog_view(None, cons, brand_id=b, use=use, state="INVALID", error=f"cached catalog rejected: {e}"[:200])
        else:
            view = pc.catalog_view(cache, cons, brand_id=b, use=use)
        if p.scope.tenant_id != operator_tenant():  # the platform's own account and commands stay with it
            view = {**view, "wallet": None}
            if view["state"] in ("UNAVAILABLE", "INVALID"):
                view["note"] = "The list of presenters is not available at the moment. The platform team provides it."
        return presenter_words(p, view)

    @r.post("/video/presenter/estimate", response_model=PM.PresenterEstimate)
    def presenter_estimate(body: PresenterEstimateBody, authorization: str | None = Header(default=None)
                           ) -> dict[str, Any]:
        """Worst-case cost per clip and per generated video BEFORE submission (no reservation, nothing sent)."""
        from brain_nexus.media.render.presenter_video import estimate

        p, b = scope(authorization, body.brand_id)
        return presenter_sum(p, estimate(_gateway(True), p.scope.tenant_id, b, _service_id(body.provider_id), body.script,
                                         speed=body.speed, max_clips=body.max_clips))

    @r.get("/video/presenter/jobs", response_model=PM.PresenterJobList)
    def presenter_jobs(brand_id: str | None = Query(default=None), limit: int = Query(default=50, ge=1, le=200),
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        return presenter_sum(p, {"items": [_job_view(b, j) for j in vjobs.VideoJobStore(svc.db).list(p.scope.tenant_id, b,
                                                                                                     limit=limit)]})

    def _status_readers(gw: Any) -> dict[str, Any]:
        """Provider status readers for reconciliation by id (free reads; never a create). Only with real execution
        enabled and an enabled heygen section; otherwise none (jobs are reported SKIPPED_PROVIDER_READS_DISABLED)."""
        from brain_nexus.media.render import presenter_video as pv

        readers: dict[str, Any] = {}
        if not (bool(gw.real_execution_enabled()) if gw is not None else False):
            return readers
        try:
            import json as _json

            from brain_nexus.connectors.adapters.heygen_adapter import HeyGenClient, heygen_config_from
            from brain_nexus.connectors.provider_setup import provider_config_path

            cfg = heygen_config_from(_json.loads(provider_config_path().read_text(encoding="utf-8")))
            if cfg.enabled:
                readers["heygen"] = pv.heygen_reader(HeyGenClient(cfg))
        except (OSError, ValueError):
            return {}
        return readers

    @r.post("/video/presenter/jobs/reconcile", response_model=PM.PresenterReconcileResponse)
    def presenter_reconcile(body: _Body, request: Request,
                            authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Complete SUBMITTED/PROCESSING/UNCERTAIN jobs by provider video id (free status reads; never a create).
        Provider reads need real execution enabled and a configured heygen section; otherwise jobs are skipped."""
        from brain_nexus.media.render import presenter_video as pv

        p, b = scope(authorization, body.brand_id, write=True)
        whole_brand(p)
        ctx = _ctx(p, b, request)
        readers = _status_readers(_gateway(True))
        ingest_readers = {k: v[1] for k, v in readers.items()}
        out = vjobs.reconcile(
            vjobs.VideoJobStore(svc.db), p.scope.tenant_id, b,
            reader_for=lambda pid: readers[pid][0] if pid in readers else None,
            ingest=lambda job, got: pv.reconcile_ingest(ctx, job["provider_id"],
                                                        ingest_readers.get(job["provider_id"]))(job, got),
            consent_check=vjobs.consent_checker(pv.consents_for(svc.db, p.scope.tenant_id, b, "heygen")), actor_id=p.actor_id)
        return presenter_sum(p, {**out, "provider_reads": "ENABLED" if readers else "DISABLED"})

    @r.get("/video/presenter/jobs/{job_id}", response_model=PM.PresenterJobDetail)
    def presenter_job(job_id: str, brand_id: str | None = Query(default=None),
                      authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        st = vjobs.VideoJobStore(svc.db)
        job = st.get(p.scope.tenant_id, b, job_id)
        view = _job_view(b, job)
        return presenter_sum(p, {"job": view, "events": st.events(p.scope.tenant_id, b, job_id)})

    @r.post("/video/presenter/jobs/{job_id}/cancel", response_model=PM.PresenterCancelResponse)
    def presenter_cancel(job_id: str, body: _Body, authorization: str | None = Header(default=None)
                         ) -> dict[str, Any]:
        p, b = scope(authorization, body.brand_id, write=True)
        try:
            job = vjobs.VideoJobStore(svc.db).get(p.scope.tenant_id, b, job_id)
            if job is not None and (why := asset_scope.job_not_theirs(svc.db, p, b, job)) is not None:  # Mission 46
                raise SandboxError(403, "SCOPE_DENIED", why)
            out = vjobs.cancel(vjobs.VideoJobStore(svc.db), p.scope.tenant_id, b, job_id, actor_id=p.actor_id)
        except vjobs.JobError as e:
            raise SandboxError(e.status, e.code, e.message) from e
        return presenter_sum(p, {**out, "job": _job_view(b, out["job"])})

    # ---- Mission 37 lane A3/I: presenter timeline assembly + script -> presenter orchestration -------------------
    def _timeline_refused(e: Any) -> SandboxError:
        return SandboxError(409, f"TIMELINE_{e.code}", str(e)[:400], details={"errors": e.errors[:16]})

    @r.post("/video/presenter/timeline", response_model=TM.PresenterTimelineResult)
    def presenter_timeline(body: TM.PresenterTimelineBody, request: Request,
                           authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Assemble COMPLETED presenter clips into one W08/W09 timeline in validated chunk order. Refuses missing,
        duplicated, out-of-order, hash-mismatched or incomplete segments (409 ``TIMELINE_<code>``). Local FFmpeg only:
        no provider call, nothing published."""
        from brain_nexus.media.render import presenter_timeline as ptl

        p, b = scope(authorization, body.brand_id, write=True)
        ctx = _ctx(p, b, request)
        st = vjobs.VideoJobStore(svc.db)
        jobs = {s.job_id: st.get(p.scope.tenant_id, b, s.job_id) for s in body.segments}
        expected = [ptl.ExpectedChunk(index=c.index, sha256=c.sha256, chars=c.chars, text=c.text) for c in body.chunks]
        if any(c.text is not None and _sha256_text(c.text) != c.sha256 for c in body.chunks):
            raise SandboxError(409, "TIMELINE_SEGMENT_HASH_MISMATCH", "a chunk text does not match its sha256")
        try:
            planned = ptl.plan_timeline(expected, [ptl.SegmentRef(index=s.index, chunk_sha256=s.chunk_sha256,
                                                                  job_id=s.job_id) for s in body.segments], jobs)
            return presenter_words(p, ptl.assemble_timeline(ctx, planned, workflow_id=body.workflow_id, burn_in=body.burn_in,
                                                            run_id=body.run_id))
        except ptl.TimelineRefused as e:
            raise _timeline_refused(e) from e

    def _sha256_text(t: str) -> str:
        import hashlib

        return hashlib.sha256(t.encode("utf-8")).hexdigest()

    @r.post("/video/presenter/orchestrate", response_model=TM.PresenterOrchestrationResult)
    def presenter_orchestrate(body: TM.PresenterOrchestrateBody, request: Request,
                              authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Hash-checked chunks -> one durable presenter job per chunk through the single gateway (idempotent by the
        billable key; consent pre-flight + per-submission) -> reconciliation by id of in-flight segments (never a
        re-submission) -> timeline assembly when every segment is COMPLETED. ``dry_run`` only reports."""
        from brain_nexus.media.render import presenter_orchestration as po
        from brain_nexus.media.render import presenter_timeline as ptl
        from brain_nexus.media.render import presenter_video as pv

        p, b = scope(authorization, body.brand_id, write=True)
        if not body.dry_run:
            svc.require_client_executable(p.scope.tenant_id)  # Mission 37: suspended clients submit nothing
        ctx = _ctx(p, b, request)
        gw = _gateway(not body.dry_run)
        ctx.gateway, ctx.principal = gw, (p if gw is not None else None)
        readers = _status_readers(gw)
        ing = {k: v[1] for k, v in readers.items()}
        try:
            return presenter_sum(p, po.orchestrate(
                ctx, svc.db, chunks=[c.model_dump() for c in body.chunks], script_sha256=body.script_sha256,
                workflow_id=body.workflow_id, provider_id=_service_id(body.provider_id), avatar_id=body.avatar_id,
                voice_id=body.voice_id, run_id=body.run_id, task_prefix=body.task_prefix,
                expected_script_sha256=body.expected_script_sha256, retry_failed=body.retry_failed,
                assemble=body.assemble, burn_in=body.burn_in, dry_run=body.dry_run, actor_id=p.actor_id,
                reader_for=lambda pid: readers[pid][0] if pid in readers else None,
                ingest=lambda job, got: pv.reconcile_ingest(ctx, job["provider_id"],
                                                            ing.get(job["provider_id"]))(job, got)))
        except po.OrchestrationRefused as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details or None) from e
        except ptl.TimelineRefused as e:
            raise _timeline_refused(e) from e

    @r.get("/assets/{sha}/preview", response_class=Response,
           responses={200: {"description": "inline preview of a stored image/video/audio/caption asset",
                            "content": {m: {} for m in sorted(_PREVIEWABLE)}},
                      **_RANGE_RESPONSES})
    def preview_asset(sha: str, request: Request, brand_id: str | None = Query(default=None),
                      authorization: str | None = Header(default=None)) -> Response:
        p, b = scope(authorization, brand_id)
        rec = _head(p, b, sha)
        _authorized_read(p, b, sha)
        try:
            data = store().get(p.scope.tenant_id, b, sha)
        except AssetCorrupted as e:
            raise SandboxError(409, "ASSET_CORRUPTED", "stored bytes do not match the content hash") from e
        mime = _download_mime(rec.info.mime_type, data)
        if mime not in _PREVIEWABLE:
            raise SandboxError(415, "NOT_PREVIEWABLE", f"{mime} has no inline preview; use the download")
        return _ranged(request, data, mime, sha, {  # final mission fm-4-media: single byte ranges (206/416)
            "X-Content-SHA256": sha, "X-Synthetic": "true" if rec.provenance.synthetic else "false",
            "Content-Disposition": "inline", "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox"})

    def _lifecycle_view(p: Principal, b: str, sha: str) -> dict[str, Any]:
        a = registry().get(p.scope.tenant_id, b, sha)
        if a is None:
            raise SandboxError(404, "NOT_FOUND", "asset is not registered in this brand")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:  # Mission 42: the human rights decisions as they stand now
            eff = rights_records.effective(conn, p.scope.tenant_id, b, sha)
        purge = "PURGED_BY_OPERATOR" if a["state"] == "PURGED" else "OWNER_OPERATION_PENDING"
        if a["state"] == "PURGED" and not a["storage_object"]:  # called purged only when the file is gone
            try:
                purge = {True: "FILE_STILL_STORED", False: purge, None: "STORAGE_NOT_CHECKED"}[still_stored(store(), p.scope.tenant_id, b, sha)]
            except SandboxError:
                purge = "STORAGE_NOT_CHECKED"
        return {"asset": a, "history": registry().history(p.scope.tenant_id, b, sha),
                "publish": media_lifecycle.publish_eligibility(a, rights=eff),
                "physical_purge": purge,
                "synthetic": True}

    @r.get("/lifecycle", response_model=M.LifecycleListResponse)
    def lifecycle_list(brand_id: str | None = Query(default=None),
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        from brain_nexus.media.cloudinary_ops import usage_summary

        with svc.db.scoped(p.scope.tenant_id, b) as conn:  # Mission 41 lane B: the brand's Cloudinary usage
            usage = usage_summary(conn, p.scope.tenant_id, b)
        recorded = usage["uploads"] or usage["uploads_uncertain"] or usage["deliveries"] or usage["stored_objects"] \
            or usage["client_urls_issued"] or usage["purges"]
        return {"items": registry().list(p.scope.tenant_id, b), "store_backend": _backend(),
                "storage_usage": usage if recorded else None, "synthetic": True}

    @r.get("/assets/{sha}/lifecycle", response_model=M.AssetLifecycleResponse)
    def lifecycle_get(sha: str, brand_id: str | None = Query(default=None),
                      authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        return _lifecycle_view(p, b, sha)

    @r.post("/assets/{sha}/lifecycle", response_model=M.AssetLifecycleResponse)
    def lifecycle_change(sha: str, body: LifecycleBody, authorization: str | None = Header(default=None)
                         ) -> dict[str, Any]:
        p, b = scope(authorization, body.brand_id, write=True)
        own_file(p, b, sha)
        try:
            registry().transition(p.scope.tenant_id, b, sha, body.action, actor_id=p.actor_id, actor_human=p.human,
                                  reason=body.reason)
        except media_lifecycle.LifecycleError as e:
            raise SandboxError(e.status, e.code, e.message) from e
        return _lifecycle_view(p, b, sha)

    # ---- Mission 42: human rights decisions on real source media (append-only; approves and publishes nothing) ---
    @r.get("/assets/{sha}/rights", response_model=M.MediaRightsResponse)
    def asset_rights(sha: str, brand_id: str | None = Query(default=None),
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        try:
            return rights_records.view(svc.db, p.scope.tenant_id, b, sha)
        except rights_records.RightsRefused as e:
            raise SandboxError(e.status, e.code, e.message) from e

    @r.post("/assets/{sha}/rights", response_model=M.MediaRightsResponse)
    def decide_asset_rights(sha: str, body: MediaRightsBody, authorization: str | None = Header(default=None)
                            ) -> dict[str, Any]:
        p, b = scope(authorization, body.brand_id)  # the role check is the approver rule, not the media-write role
        own_file(p, b, sha)
        try:
            return rights_records.decide(svc.db, p, b, sha, decision=body.decision, uses=body.uses,
                                         evidence_ref=body.evidence_ref, licensor=body.licensor,
                                         expires_at=body.expires_at, reason=body.reason)
        except rights_records.RightsRefused as e:
            raise SandboxError(e.status, e.code, e.message) from e

    @r.post("/lifecycle/expire", response_model=M.LifecycleExpireResponse)
    def lifecycle_expire(body: _Body, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, body.brand_id, write=True)
        whole_brand(p)
        return {"expired": registry().expire_due(p.scope.tenant_id, b), "synthetic": True}

    # ---- Batch 9 lane 4: FFmpeg capabilities, brand templates, thumbnail composition, retention ----------------
    @r.get("/renderer/capabilities", response_model=M.RendererCapabilitiesResponse)
    def renderer_capabilities(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        return {"capabilities": render_engine.capabilities(),
                "env": {"ffmpeg_path": ffmpeg_caps.FFMPEG_PATH_ENV, "licence_policy": ffmpeg_caps.LICENSE_POLICY_ENV,
                        "h264_encoders": ffmpeg_caps.ENCODERS_ENV, "renderer_switch": render_engine.RENDERER_ENV}}

    @r.get("/templates", response_model=M.TemplatesResponse)
    def list_templates(brand_id: str | None = Query(default=None),
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _, b = scope(authorization, brand_id)
        return media_templates.list_templates(b)

    @r.post("/render/thumbnail/compose", response_model=render.RenderBundle)
    def thumbnail_compose(body: ThumbnailComposeBody, request: Request,
                          authorization: str | None = Header(default=None)) -> render.RenderBundle:
        p, b = scope(authorization, body.brand_id, write=True)
        return _registered(p, b, request, production_b9.compose_thumbnail(
            _ctx(p, b, request), headline=body.headline, variant=body.variant, base_sha256=body.base_asset_sha256,
            template_id=body.template_id, image_format=body.image_format))

    @r.get("/retention", response_model=M.RetentionPolicyResponse)
    def retention_policy(brand_id: str | None = Query(default=None),
                         authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, _ = scope(authorization, brand_id)
        pol, errs = media_retention.load_policy(p.scope.tenant_id)
        return {"policy": pol, "policy_errors": errs}

    @r.post("/lifecycle/sweep", response_model=M.RetentionSweepResponse)
    def lifecycle_sweep(body: _Body, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, body.brand_id, write=True)
        whole_brand(p)
        return media_retention.sweep(registry(), p.scope.tenant_id, b)

    # ---- Final mission fm-4-media: media capabilities on stored assets (Central Brain step engine) ----------
    def _cap_call(p: Principal, b: str, request: Request, fn: Any, **kw: Any) -> Any:
        try:
            res = fn(_ctx(p, b, request), **kw)
        except stored_caps.StoredAssetMissing as e:
            raise SandboxError(404, "NOT_FOUND", "asset not found") from e
        except stored_caps.NothingToClear as e:
            raise SandboxError(422, "NOTHING_TO_CLEAR", str(e)) from e
        except AssetCorrupted as e:
            raise SandboxError(409, "ASSET_CORRUPTED", "stored bytes do not match the content hash") from e
        return _registered(p, b, request, res)

    @r.post("/qa/encoding", response_model=stored_caps.MediaCapabilityResponse)
    def qa_encoding(body: EncodingQABody, request: Request,
                    authorization: str | None = Header(default=None)) -> Any:
        p, b = scope(authorization, body.brand_id, write=True)
        return _cap_call(p, b, request, stored_caps.encoding_qa, asset_sha256=body.asset_sha256, fmt=body.format,
                         workflow_id=body.workflow_id, manifest_duration_ms=body.manifest_duration_ms)

    @r.post("/qa/audio", response_model=stored_caps.MediaCapabilityResponse)
    def qa_audio(body: AudioQABody, request: Request, authorization: str | None = Header(default=None)) -> Any:
        p, b = scope(authorization, body.brand_id, write=True)
        return _cap_call(p, b, request, stored_caps.audio_qa, asset_sha256=body.asset_sha256,
                         workflow_id=body.workflow_id, script=body.script, language=body.language,
                         max_duration_ms=body.max_duration_ms)

    @r.post("/localize", response_model=stored_caps.MediaCapabilityResponse)
    def localize(body: LocalizeBody, request: Request, authorization: str | None = Header(default=None)) -> Any:
        p, b = scope(authorization, body.brand_id, write=True)
        return _cap_call(p, b, request, stored_caps.localize, workflow_id=body.workflow_id,
                         source_segments=[x.model_dump(mode="json") for x in body.source_segments],
                         target_locales=list(body.target_locales),
                         translations=[t.model_dump(mode="json") for t in body.translations],
                         glossary=[g.model_dump(mode="json") for g in body.glossary],
                         source_asset_sha256=body.source_asset_sha256)

    @r.post("/audio/clearance", response_model=stored_caps.MediaCapabilityResponse)
    def audio_clearance(body: AudioClearanceBody, request: Request,
                        authorization: str | None = Header(default=None)) -> Any:
        p, b = scope(authorization, body.brand_id, write=True)
        items = None if not body.assets else [(a.asset_sha256, a.role, a.title) for a in body.assets]
        return _cap_call(p, b, request, stored_caps.audio_clearance, workflow_id=body.workflow_id, items=items)

    @r.post("/render/thumbnail/concepts", response_model=render.RenderBundle)
    def thumbnail_concepts(body: CoverConceptsBody, request: Request,
                           authorization: str | None = Header(default=None)) -> Any:
        p, b = scope(authorization, body.brand_id, write=True)
        return _cap_call(p, b, request, stored_caps.cover_from_concepts, workflow_id=body.workflow_id,
                         variant=body.variant, concepts=[c.model_dump(mode="json") for c in body.concepts],
                         template_id=body.template_id, image_format=body.image_format)

    @r.get("/delivery/profiles", response_model=media_delivery.ProfilesReport)
    def delivery_profiles(authorization: str | None = Header(default=None)) -> Any:
        svc.principal(authorization)
        return media_delivery.report()

    @r.post("/render/delivery", response_model=DeliveryApiResponse)
    def render_delivery(body: DeliveryBody, request: Request, authorization: str | None = Header(default=None)) -> Any:
        p, b = scope(authorization, body.brand_id, write=True)
        try:
            res = media_delivery.transcode_delivery(_ctx(p, b, request), asset_sha256=body.asset_sha256,
                                                    profile_id=body.profile_id)
        except AssetNotFound as e:
            raise SandboxError(404, "NOT_FOUND", "asset not found") from e
        except AssetCorrupted as e:
            raise SandboxError(409, "ASSET_CORRUPTED", "stored bytes do not match the content hash") from e
        out = DeliveryApiResponse(**res, source_asset_sha256=body.asset_sha256)
        if out.asset is not None:
            _registered(p, b, request, render.RenderBundle(kind="long_video", workflow_id=None, status="RENDERED", reason="-",
                                                  assets=(out.asset,)))
        return out

    return r


class ThumbnailComposeBody(_Body):  # Batch 9 lane 4
    headline: str = Field(min_length=1, max_length=200)
    variant: Literal["16:9", "9:16", "1:1"]  # home lane C (G3): "1:1" composes into the square delivery frame
    base_asset_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    template_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
    image_format: Literal["png", "jpeg"] = "jpeg"


# Final mission fm-4-media: request bodies, single-range responses -----------------------------------------------
from fastapi.responses import JSONResponse  # noqa: E402

from brain_nexus.agents.central_brain.skills_media_b6 import GlossaryTerm  # noqa: E402
from brain_nexus.media import http_range  # noqa: E402
from brain_nexus.media.render import delivery as media_delivery  # noqa: E402
from brain_nexus.media.render import stored_capabilities as stored_caps  # noqa: E402

Sha = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Locale = Annotated[str, Field(pattern=r"^[a-z]{2}(-[A-Z]{2})?$")]


class EncodingQABody(_Body):
    asset_sha256: Sha
    format: Literal["short_video", "long_video"]
    workflow_id: Literal["W08", "W09"]
    manifest_duration_ms: int | None = Field(default=None, ge=0, le=86_400_000)


class AudioQABody(_Body):
    asset_sha256: Sha
    workflow_id: Literal["W08", "W09"]
    script: str = Field(min_length=1, max_length=5000)
    language: Locale = "en"
    max_duration_ms: int | None = Field(default=None, ge=500, le=86_400_000)


class LocalizeBody(_Body):
    workflow_id: Literal["W08", "W09"]
    source_segments: list[subtitles.ScriptSegment] = Field(min_length=1, max_length=500)
    target_locales: list[Locale] = Field(min_length=1, max_length=20)
    translations: list[Translation] = Field(default_factory=list, max_length=20)
    glossary: list[GlossaryTerm] = Field(default_factory=list, max_length=200)
    source_asset_sha256: Sha | None = None


class ClearanceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_sha256: Sha
    role: Literal["music", "sfx", "voice", "ambience"] = "music"
    title: str = Field(default="", max_length=200)


class AudioClearanceBody(_Body):
    workflow_id: Literal["W10", "W26"]
    assets: list[ClearanceItem] = Field(default_factory=list, max_length=200)  # empty: every stored audio asset


class CoverConcept(BaseModel):
    model_config = ConfigDict(extra="forbid")
    concept_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
    headline: str = Field(min_length=1, max_length=120)
    asset_sha256: Sha | None = None  # stored brand-scoped imagery; None = brand template background
    keywords: list[str] = Field(default_factory=list, max_length=20)


class CoverConceptsBody(_Body):
    workflow_id: Literal["W08", "W09", "W10"]  # W10: static / carousel cover
    variant: Literal["16:9", "9:16"]
    concepts: list[CoverConcept] = Field(min_length=1, max_length=12)
    template_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
    image_format: Literal["png", "jpeg"] = "jpeg"


class DeliveryBody(_Body):
    asset_sha256: Sha
    profile_id: Literal["vp9_opus_webm", "av1_opus_webm"] | None = None  # None: BN_MEDIA_VIDEO_CODEC


class DeliveryApiResponse(media_delivery.DeliveryResponse):
    asset: render.RenderedAsset | None = None


def _ranged(request: Request, data: bytes, mime: str, sha: str, headers: dict[str, str]) -> Response:
    """Full 200, single-range 206 or 416. Called only after scope, role and content-hash checks."""
    etag = f'"{sha}"'
    h = {**headers, "Accept-Ranges": "bytes", "ETag": etag}
    rng = http_range.parse_range(request.headers.get("range"), len(data), if_range=request.headers.get("if-range"),
                                 etag=etag)
    if rng == http_range.UNSATISFIABLE:
        return JSONResponse(status_code=416, headers={"Content-Range": f"bytes */{len(data)}", "Accept-Ranges": "bytes",
                                                      "Cache-Control": "private, no-store"},
                            content={"error_code": "RANGE_NOT_SATISFIABLE", "message": "requested range is outside "
                                     "the asset", "size": len(data)})
    if rng is None:
        return Response(content=data, media_type=mime, headers=h)
    start, end = rng
    return Response(content=data[start:end + 1], status_code=206, media_type=mime,
                    headers={**h, "Content-Range": f"bytes {start}-{end}/{len(data)}"})


__all__ = ["STORE_ENV", "build_media_router"]
