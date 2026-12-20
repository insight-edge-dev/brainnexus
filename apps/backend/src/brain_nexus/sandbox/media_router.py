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
"""

from __future__ import annotations

import os
from typing import Any, Literal

from fastapi import APIRouter, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import format_utc, utc_now_ms
from brain_nexus.media import preview, provider_tasks, subtitles, timeline, validation
from brain_nexus.media.rights import Provenance, rights_decision
from brain_nexus.media.store import MAX_ASSET_BYTES, AssetCorrupted, AssetNotFound, LocalAssetStore
from brain_nexus.sandbox.service import SandboxError, SandboxService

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


def build_media_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/creative")

    def scope(authorization: str | None, brand_id: str | None, *, write: bool = False) -> tuple[Principal, str]:
        p = svc.principal(authorization)  # a client principal is refused
        if write and not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "media writes need the publisher or brand_editor role")
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, "VALIDATION_FAILED", "brand_id is required for a multi-brand principal")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": b, "t": p.scope.tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return p, b

    def store() -> LocalAssetStore:
        root = os.environ.get(STORE_ENV)
        if not root:
            raise SandboxError(503, "MEDIA_STORE_NOT_CONFIGURED", f"{STORE_ENV} is not set (local store disabled)")
        return LocalAssetStore(root)

    @r.get("/profiles")
    def profiles(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        from brain_nexus.agents.central_brain.youtube_profiles import proposals_view

        return proposals_view()

    @r.post("/subtitles")
    def make_subtitles(body: SubtitlesBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        scope(authorization, body.brand_id)
        cues = subtitles.cues_from_script(body.segments)
        return {"cues": [c.model_dump() for c in cues], "srt": subtitles.render_srt(cues),
                "vtt": subtitles.render_vtt(cues, language=body.language),
                "errors": subtitles.validate_cues(cues, media_duration_ms=body.media_duration_ms),
                "speech_recognized": False, "machine_translated": False, "synthetic": True}

    @r.post("/subtitles/validate")
    def check_subtitles(body: SubtitleCheckBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        scope(authorization, body.brand_id)
        cues, parse_errors = subtitles.parse_subtitles(body.text, body.format)
        errs = parse_errors + (subtitles.validate_cues(cues, media_duration_ms=body.media_duration_ms)
                               if cues else [])
        return {"cues": len(cues), "errors": errs, "valid": not errs, "synthetic": True}

    @r.post("/composition")
    def composition(body: CompositionBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        scope(authorization, body.brand_id)
        m = timeline.composition_manifest(body.storyboard)
        return {"manifest": m, "pacing": timeline.pacing_report(m, body.pacing_rules),
                "preview_svg": preview.storyboard_svg(body.storyboard),
                "rendered": {"storyboard_svg": True, "video": False, "audio": False}, "synthetic": True}

    @r.post("/transform")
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

    @r.post("/rights/check")
    def rights(body: RightsBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        scope(authorization, body.brand_id)
        items = [rights_decision(a.asset_sha256, a.provenance, use=body.use, as_of=body.as_of).model_dump()
                 for a in body.assets]
        return {"items": items, "all_publishable": all(i["publishable"] for i in items), "synthetic": True}

    @r.post("/tasks/prepare")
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

    @r.post("/assets", status_code=201)
    async def upload(request: Request, brand_id: str | None = Query(default=None), label: str = Query(default=""),
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id, write=True)
        data = await request.body()
        if not data or len(data) > MAX_ASSET_BYTES:
            raise SandboxError(422, "VALIDATION_FAILED", "asset body must be 1 byte .. 64 MiB")
        rec = store().put(p.scope.tenant_id, b, data, Provenance(source="manual_upload", recorded_by=p.actor_id),
                          label=label[:200])
        now = format_utc(utc_now_ms())
        return {**rec.model_dump(mode="json"),
                "rights": rights_decision(rec.sha256, rec.provenance, use="any", as_of=now).model_dump()}

    @r.get("/assets")
    def list_assets(brand_id: str | None = Query(default=None),
                    authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        return {"items": [a.model_dump(mode="json") for a in store().list(p.scope.tenant_id, b)], "synthetic": True}

    def _head(p: Principal, b: str, sha: str):
        try:
            return store().head(p.scope.tenant_id, b, sha)
        except AssetNotFound as e:
            raise SandboxError(404, "NOT_FOUND", "asset not found") from e

    @r.get("/assets/{sha}")
    def asset(sha: str, brand_id: str | None = Query(default=None),
              authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        return _head(p, b, sha).model_dump(mode="json")

    @r.get("/assets/{sha}/validate")
    def validate_asset(sha: str, format: Literal["short_video", "long_video"] = Query(),
                       role: Literal["video", "cover", "voiceover"] = Query(), brand_id: str | None = Query(default=None),
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        rec = _head(p, b, sha)
        try:
            store().get(p.scope.tenant_id, b, sha)  # verifies the content hash before reporting
        except AssetCorrupted as e:
            raise SandboxError(409, "ASSET_CORRUPTED", "stored bytes do not match the content hash") from e
        rules = validation.voiceover_rules() if role == "voiceover" else validation.youtube_rules(format, role)
        return {"asset_sha256": sha, "report": validation.validate_media(rec.info, rules).model_dump(),
                "synthetic": True}

    return r


__all__ = ["STORE_ENV", "build_media_router"]
