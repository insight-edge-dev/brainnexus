"""Render pipelines from workflow step outputs (Batch 7 lane C, sandbox, pre-T00). The API for the run pipeline/UI.

Entry points (all take a ``RenderContext`` and return a ``RenderBundle``; none raises for "no renderer"):

* ``render_static_creative``      headline/body/footer -> PNG/JPEG static post (W10/W12; WhatsApp dims from config)
* ``render_w10_design``           W10 ``DesignOutput`` (A20 C024 layouts) -> one PNG per slide, element boxes kept
* ``render_thumbnail``            headline -> 16:9 (1280x720) or 9:16 thumbnail/cover (PROPOSED YouTube profiles)
* ``render_thumbnail_from_cover`` W08/W09 ``CoverOutput`` -> A20 C025 concept selection -> rendered thumbnail
* ``render_short_from_w09``       W09 ``StoryboardOutput`` (+ ``CaptionOutput``) -> Shorts MP4 9:16 1080x1920
* ``render_longform_from_w08``    W08 ``StoryboardOutput`` (+ captions) -> long-form MP4 16:9 1920x1080

Each rendered file is stored in the brand-scoped content-addressed ``LocalAssetStore`` with a ``Provenance``
(``sandbox_rendered``; ``synthetic=True`` whenever any input is synthetic: the SANDBOX layout, a synthetic audio bed or
a mock provider output) and a per-use rights decision. Synthetic or unknown-rights assets are publish BLOCKED; the
YouTube profiles stay PROPOSED (a QA PASS has no approval effect).

Media capabilities run from the owning step's pipeline through ``invoke_capability``, which executes a one-step plan
for the exact mapped (role, capability, workflow) triple in the Central Brain ``StepEngine`` (final mission fm-4-media,
``capability_runtime``: plan validation, authorization, tool allowlist, typed input/output, inline-media guard,
synthetic evidence receipt) and persists the run record as a JSON asset:
A19 C028 pacing, A20 C025 thumbnail concept selection, A21 C029 audio QA, A21 C032 localization (human translations
only), A22 C063 encoding QA on the real MP4. Workflow plans and their digests are unchanged.

Image and speech generation go only through the provider gateway (``media.provider_tasks.submit``); a real provider is
refused by the gateway today, and a mock result is labelled synthetic (it carries no pixels: the local SANDBOX layout
is rendered instead and the request outcome is recorded).
"""

from __future__ import annotations

import hashlib
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from brain_nexus.media import provider_tasks, subtitles, timeline
from brain_nexus.media.inspect import inspect_bytes
from brain_nexus.media.render import audio as raudio
from brain_nexus.media.render import image as rimage
from brain_nexus.media.render import video as rvideo
from brain_nexus.media.render.engine import (
    RenderError,
    RendererUnavailable,
    ffmpeg_path,
    probe,
)
from brain_nexus.media.rights import Provenance, rights_decision
from brain_nexus.media.store import LocalAssetStore, StoreOfPieces

Fmt = Literal["short_video", "long_video"]


@dataclass
class RenderContext:
    store: LocalAssetStore
    tenant_id: str
    brand_id: str
    as_of: str  # ISO-8601 UTC, for rights decisions
    workdir: Path | None = None  # scratch directory (default: a fresh temp dir per render, removed afterwards)
    use: str = "youtube"
    recorded_by: str = "render.pipeline"
    palette: dict[str, str] | None = None  # from the brand style registry; None = SANDBOX layout palette
    gateway: Any = None  # ProviderGateway (optional): image/speech requests go only through it
    principal: Any = None
    correlation_id: str = "render"
    registry: Any = None  # CentralRegistry; default: service.default_registry()
    keep_workdir: bool = False
    asset_reader: Any = None  # Batch 9 lane 4: the gateway adapter's reader for non-synthetic MediaAssetRefs
    # Mission 38 lane B: gateway answers the API already obtained (task_id -> result), replayed on the media worker
    # instead of a request (the media worker never holds a gateway). None = request normally.
    speech_results: dict[str, Any] | None = None
    db: Any = None  # Mission 43: reads the Super Admin's provider selections (voices); None = the file registry only
    _tmp: list[Path] = field(default_factory=list)

    def __post_init__(self) -> None:
        from brain_nexus.media.render.remote import default_db

        db = self.db if self.db is not None else default_db()  # the API's own; a media worker has none, its inputs are asked for before
        if db is not None and not isinstance(self.store, StoreOfPieces):
            self.store = StoreOfPieces(self.store, db)  # type: ignore[assignment]

    def scratch(self, name: str) -> Path:
        base = self.workdir or Path(tempfile.mkdtemp(prefix="bn-render-"))
        if self.workdir is None:
            self._tmp.append(base)
        d = base / f"{name}-{uuid.uuid4().hex[:8]}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def cleanup(self) -> None:
        if not self.keep_workdir:
            for d in self._tmp:
                rvideo.clean_workdir(d)
        self._tmp.clear()


class RenderedAsset(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: str  # static_creative, slide_N, thumbnail_16x9, thumbnail_9x16, video, poster, preview, srt, vtt, audio
    asset_sha256: str
    mime_type: str
    byte_size: int
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    pix_fmt: str | None = None
    fps: float | None = None
    label: str
    synthetic: bool
    provenance: dict[str, Any]
    rights: dict[str, Any]
    publish_status: Literal["BLOCKED"]  # nothing rendered in the sandbox is publishable (synthetic / not cleared)
    download_path: str  # API path of the typed download endpoint


class CapabilityRun(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role_id: str
    capability_id: str
    workflow_id: str
    status: str
    warnings: tuple[str, ...]
    tools_used: tuple[str, ...]
    output: dict[str, Any] | None
    error: str | None = None
    # Final mission fm-4-media: every run goes through the Central Brain step engine (capability_runtime)
    runtime: Literal["central_brain.step_engine"] = "central_brain.step_engine"
    failure_class: str | None = None
    execution_id: str | None = None
    step_id: str | None = None
    plan_sha256: str | None = None
    evidence_id: str | None = None
    evidence_digest: str | None = None
    evidence_synthetic: bool = True
    manifest_version: str | None = None
    workflow_version: str | None = None
    record_sha256: str | None = None  # the persisted run record (JSON asset in the brand-scoped store)
    record_download_path: str | None = None


class RenderBundle(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["static_creative", "w10_design", "thumbnail", "short_video", "long_video",
                  "carousel", "voiceover"]  # Batch 8 lane C: carousel, voiceover preparation
    workflow_id: str | None
    status: Literal["RENDERED", "RENDERED_WITH_ISSUES", "RENDERER_UNAVAILABLE", "FAILED", "INPUT_INVALID"]
    reason: str
    profile_id: str | None = None
    profile_status: Literal["PROPOSED", "SANDBOX_CONFIG", "NONE"] = "NONE"
    assets: tuple[RenderedAsset, ...] = ()
    capability_runs: tuple[CapabilityRun, ...] = ()
    provider_tasks: tuple[dict[str, Any], ...] = ()
    checks: dict[str, Any] = {}
    synthetic: bool = True
    publish: Literal["BLOCKED"] = "BLOCKED"
    approval_effect: Literal["NONE"] = "NONE"


_MIME_TEXT = {"srt": "application/x-subrip", "vtt": "text/vtt", "json": "application/json"}


def _store(ctx: RenderContext, role: str, data: bytes, *, synthetic: bool, derived_from: tuple[str, ...] = (),
           label: str = "", text_kind: str | None = None, provider: tuple[str | None, str | None] = (None, None),
           extra: dict[str, Any] | None = None) -> RenderedAsset:
    prov = Provenance(source="synthetic" if synthetic else "sandbox_rendered",
                      license_status="SYNTHETIC" if synthetic else "UNKNOWN", synthetic=synthetic,
                      derived_from=derived_from, recorded_by=ctx.recorded_by, provider_id=provider[0],
                      request_id=provider[1])
    lab = (label or role)[:200]
    rec = ctx.store.put(ctx.tenant_id, ctx.brand_id, data, prov, label=lab)
    info = rec.info
    mime = _MIME_TEXT.get(text_kind or "", None) or info.mime_type or "application/octet-stream"
    d = rights_decision(rec.sha256, rec.provenance, use=ctx.use, as_of=ctx.as_of)
    x = extra or {}
    return RenderedAsset(role=role, asset_sha256=rec.sha256, mime_type=mime, byte_size=rec.byte_size,
                         width=x.get("width", info.width), height=x.get("height", info.height),
                         duration_ms=x.get("duration_ms", info.duration_ms),
                         video_codec=x.get("video_codec", info.video_codec),
                         audio_codec=x.get("audio_codec", info.audio_codec), pix_fmt=x.get("pix_fmt"),
                         fps=x.get("fps"), label=lab, synthetic=rec.provenance.synthetic,
                         provenance=rec.provenance.model_dump(mode="json"), rights=d.model_dump(mode="json"),
                         publish_status="BLOCKED",
                         download_path=f"/sandbox/v1/creative/assets/{rec.sha256}/download?brand_id={ctx.brand_id}")


# ---- capability invocation from the owning step's pipeline --------------------------------------------------
def _registry(ctx: RenderContext) -> Any:
    if ctx.registry is None:
        from brain_nexus.agents.central_brain.service import default_registry

        ctx.registry = default_registry()
    return ctx.registry


def invoke_capability(ctx: RenderContext, role_id: str, capability_id: str, workflow_id: str,
                      inputs: dict[str, Any]) -> CapabilityRun:
    """Run one registered media handler for an exact mapped (role, capability, workflow) triple through the Central
    Brain ``StepEngine`` (one-step plan, full engine gates; see ``capability_runtime``) and persist its run record."""
    from brain_nexus.media.render.capability_runtime import run_media_capability, run_record

    run = run_media_capability(registry=_registry(ctx), gateway=ctx.gateway, tenant_id=ctx.tenant_id,
                               brand_id=ctx.brand_id, correlation_id=ctx.correlation_id, role_id=role_id,
                               capability_id=capability_id, workflow_id=workflow_id, inputs=inputs)
    rec = ctx.store.put(ctx.tenant_id, ctx.brand_id,
                        run_record(run, tenant_id=ctx.tenant_id, brand_id=ctx.brand_id, as_of=ctx.as_of),
                        Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True,
                                   recorded_by=ctx.recorded_by),
                        label=f"capability run {role_id}/{capability_id}/{workflow_id} ({run['status']})")
    return CapabilityRun(**run, record_sha256=rec.sha256,
                         record_download_path=f"/sandbox/v1/creative/assets/{rec.sha256}/download"
                                              f"?brand_id={ctx.brand_id}")


# ---- provider requests (gateway only) -----------------------------------------------------------------------
def request_image(ctx: RenderContext, task: provider_tasks.ImageTask, provider_id: str = "mock") -> dict[str, Any]:
    prep = provider_tasks.prepare_image(task, tenant_id=ctx.tenant_id, brand_id=ctx.brand_id,
                                        correlation_id=ctx.correlation_id, provider_id=provider_id)
    return _submit(ctx, prep, "image")


def request_speech(ctx: RenderContext, task: provider_tasks.VoiceTask, provider_id: str = "mock") -> dict[str, Any]:
    prep = provider_tasks.prepare_voiceover(task, tenant_id=ctx.tenant_id, brand_id=ctx.brand_id,
                                            correlation_id=ctx.correlation_id, provider_id=provider_id)
    return _submit(ctx, prep, "speech")


def _submit(ctx: RenderContext, prep: provider_tasks.PreparedTask, op: str) -> dict[str, Any]:
    base = {"operation": op, "task_id": prep.task_id, "prepared": prep.status, "spec_sha256": prep.spec_sha256}
    if ctx.speech_results is not None and op == "speech" and prep.task_id in ctx.speech_results:
        return dict(ctx.speech_results[prep.task_id])  # Mission 38 lane B: the API-side gateway answer, replayed
    if ctx.gateway is None or ctx.principal is None:
        return {**base, "decision": "NOT_SENT", "reason": "no gateway bound to this render (request prepared only)",
                "asset": None, "used_in_render": False, "synthetic": True}
    try:
        res = provider_tasks.submit(ctx.gateway, ctx.principal, prep)
    except Exception as e:  # noqa: BLE001 - a refusal or adapter error is recorded, never bypassed
        return {**base, "decision": "ERROR", "reason": f"{type(e).__name__}: {str(e)[:200]}", "asset": None,
                "used_in_render": False, "synthetic": True}
    return {**base, **res, "used_in_render": False,
            "note": "mock/real outputs are references only: the local SANDBOX layout is rendered instead"}


# ---- static images ------------------------------------------------------------------------------------------
def _image_checks(r: rimage.RenderedImage) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": r.ok, "layout_id": r.layout_id, "blocks": [c.model_dump() for c in r.checks]}
    if r.adjustments:  # Mission 40 recovery: legibility tone/placement adjustments are reported for review
        out["adjustments"] = list(r.adjustments)
    return out


def _compositor_scene_card(w: int, h: int, layout: str, text: str, *,
                           scene_label: str = "", palette: dict[str, str] | None = None) -> bytes | None:
    from brain_nexus.media.render.compositor.renderer import playwright_available, render_html_to_image
    from brain_nexus.media.render.compositor.templates import SCENE_LAYOUT_TO_TEMPLATE, compose_creative

    if not playwright_available():
        return None
    tmpl = SCENE_LAYOUT_TO_TEMPLATE.get(layout)
    if tmpl is None:
        return None
    try:
        kw: dict[str, Any] = {"text": text, "width": w, "height": h, "scene_label": scene_label}
        if palette:
            kw["palette"] = palette
        html = compose_creative(tmpl, **kw)
        return render_html_to_image(html, w, h, image_format="png")
    except Exception:
        return None


def _compositor_static(ctx: RenderContext, template: str, extra: dict[str, Any], *,
                       headline: str, body: str, prof: dict[str, Any],
                       image_format: str, workflow_id: str | None,
                       tasks: tuple[Any, ...]) -> RenderBundle | None:
    from brain_nexus.media.render.compositor.renderer import playwright_available, render_html_to_image
    from brain_nexus.media.render.compositor.templates import compose_creative

    if not playwright_available():
        return None

    w = int(prof.get("width", 1080))
    h = int(prof.get("height", 1080))
    kw: dict[str, Any] = {"headline": headline, "body": body, "width": w, "height": h, **extra}
    if ctx.palette:
        kw.setdefault("palette", ctx.palette)
    try:
        html = compose_creative(template, **kw)
        data = render_html_to_image(html, w, h, image_format=image_format)
    except Exception:
        return None
    a = _store(ctx, "static_creative", data, synthetic=True, label=f"compositor:{template}")
    size_ok = a.byte_size <= int(prof["max_bytes"])
    return RenderBundle(kind="static_creative", workflow_id=workflow_id,
                        status="RENDERED" if size_ok else "RENDERED_WITH_ISSUES",
                        reason=f"compositor:{template}" if size_ok else "compositor output exceeds max_bytes",
                        profile_id=str(prof["profile_id"]), profile_status="SANDBOX_CONFIG", assets=(a,),
                        provider_tasks=tasks,
                        checks={"ok": size_ok, "layout_id": f"compositor:{template}", "max_bytes_ok": size_ok})


def render_static_creative(ctx: RenderContext, *, headline: str, body: str = "", footer: str = "",
                           profile_key: str = "whatsapp:static_post", image_format: Literal["png", "jpeg"] = "png",
                           workflow_id: str | None = "W10",
                           image_task: provider_tasks.ImageTask | None = None,
                           layout_name: str | None = None,
                           compositor_template: str | None = None,
                           compositor_kwargs: dict[str, Any] | None = None) -> RenderBundle:
    from brain_nexus.agents.central_brain.skills_creative import CREATIVE_PROFILES

    if image_task is None and _remote(ctx):  # Mission 38 lane B: queue mode -> media worker
        from brain_nexus.media.render import remote

        return remote.run_bundle(ctx, "image_static", {"mode": "static", "headline": headline, "body": body,
                                                       "footer": footer, "profile_key": profile_key,
                                                       "image_format": image_format, "workflow_id": workflow_id},
                                 kind="static_creative", workflow_id=workflow_id)
    if profile_key not in CREATIVE_PROFILES:
        return RenderBundle(kind="static_creative", workflow_id=workflow_id, status="INPUT_INVALID",
                            reason=f"unknown creative profile {profile_key!r}")
    prof = CREATIVE_PROFILES[profile_key]
    tasks = (request_image(ctx, image_task),) if image_task is not None else ()

    if compositor_template is not None:
        result = _compositor_static(ctx, compositor_template, compositor_kwargs or {},
                                    headline=headline, body=body, prof=prof,
                                    image_format=image_format, workflow_id=workflow_id, tasks=tasks)
        if result is not None:
            return result

    r = rimage.static_creative(headline=headline, body=body, footer=footer, profile_key=profile_key,
                               palette=ctx.palette, image_format=image_format, layout_name=layout_name)
    a = _store(ctx, "static_creative", r.data, synthetic=True, label=f"{profile_key} {r.layout_id}")
    size_ok = a.byte_size <= int(prof["max_bytes"])
    ok = r.ok and size_ok
    return RenderBundle(kind="static_creative", workflow_id=workflow_id,
                        status="RENDERED" if ok else "RENDERED_WITH_ISSUES",
                        reason="rendered locally with the SANDBOX layout" if ok else "layout/size checks failed",
                        profile_id=str(prof["profile_id"]), profile_status="SANDBOX_CONFIG", assets=(a,),
                        provider_tasks=tasks, checks={**_image_checks(r), "max_bytes_ok": size_ok})


def render_w10_design(ctx: RenderContext, design: Any, *, profile_key: str = "whatsapp:static_post") -> RenderBundle:
    """Render every ``SlideLayout`` of a W10 A20 C024 ``DesignOutput`` (model or JSON dict) at its element boxes."""
    from brain_nexus.agents.central_brain.skills_creative import CREATIVE_PROFILES, DesignOutput

    if _remote(ctx):  # Mission 38 lane B: queue mode -> media worker
        from brain_nexus.media.render import remote

        return remote.run_bundle(ctx, "image_static", {"mode": "w10_design", "design": _j(design),
                                                       "profile_key": profile_key}, kind="w10_design",
                                 workflow_id="W10")
    d = design if isinstance(design, DesignOutput) else DesignOutput.model_validate(design)
    prof = CREATIVE_PROFILES.get(profile_key)
    if prof is None:
        return RenderBundle(kind="w10_design", workflow_id="W10", status="INPUT_INVALID",
                            reason=f"unknown creative profile {profile_key!r}")
    w, h, m = int(prof["width"]), int(prof["height"]), int(prof["safe_margin_px"])
    assets, checks = [], []
    for lay in d.layouts:
        blocks = []
        for e in lay.elements:
            if e.text and e.font_px and e.color and e.role in ("headline", "body", "footer", "index"):
                blocks.append(rimage.TextBlock(role="label" if e.role == "index" else e.role, text=e.text,
                                               x=e.box.x, y=e.box.y, w=e.box.w, h=e.box.h, font_px=e.font_px,
                                               color=e.color))
        spec = rimage.CreativeSpec(width=w, height=h, background=lay.background,
                                   safe_zone={"top_px": m, "bottom_px": m, "left_px": m, "right_px": m},
                                   blocks=tuple(blocks), layout_id=f"w10:{d.design_sha256[:12]}:{lay.layout_sha256[:12]}")
        r = rimage.render_creative(spec)
        assets.append(_store(ctx, f"slide_{lay.slide_no}", r.data, synthetic=True,
                             label=f"W10 slide {lay.slide_no} ({profile_key})"))
        checks.append({"slide_no": lay.slide_no, **_image_checks(r)})
    ok = all(c["ok"] for c in checks)
    return RenderBundle(kind="w10_design", workflow_id="W10", status="RENDERED" if ok else "RENDERED_WITH_ISSUES",
                        reason=f"{len(assets)} slide(s) rendered from the W10 design layouts",
                        profile_id=str(prof["profile_id"]), profile_status="SANDBOX_CONFIG", assets=tuple(assets),
                        checks={"slides": checks, "design_sha256": d.design_sha256})


def render_thumbnail(ctx: RenderContext, *, headline: str, variant: Literal["16:9", "9:16"],
                     image_format: Literal["png", "jpeg"] = "jpeg", workflow_id: str | None = None,
                     dims: tuple[int, int] | None = None, layout_name: str | None = None) -> RenderBundle:
    from brain_nexus.agents.central_brain.youtube_profiles import PROPOSED_YOUTUBE_CREATIVE_PROFILES

    prof = PROPOSED_YOUTUBE_CREATIVE_PROFILES["long_video" if variant == "16:9" else "short_video"]
    r = rimage.thumbnail(headline=headline, variant=variant, palette=ctx.palette, image_format=image_format,
                         dims=dims, layout_name=layout_name)
    a = _store(ctx, "thumbnail_16x9" if variant == "16:9" else "thumbnail_9x16", r.data, synthetic=True,
               label=f"thumbnail {variant} {prof.profile_id}")
    return RenderBundle(kind="thumbnail", workflow_id=workflow_id, status="RENDERED" if r.ok else
                        "RENDERED_WITH_ISSUES", reason="rendered locally (PROPOSED profile, SANDBOX layout)",
                        profile_id=prof.profile_id, profile_status="PROPOSED", assets=(a,), checks=_image_checks(r))


def render_thumbnail_from_cover(ctx: RenderContext, cover: Any, *, fmt: Fmt, workflow_id: str = "W09",
                                image_format: Literal["png", "jpeg"] = "jpeg",
                                layout_name: str | None = None) -> RenderBundle:
    """W08/W09 ``CoverOutput`` variants -> A20 C025 concept selection -> render the selected concept."""
    from brain_nexus.agents.central_brain.skills_video import CoverOutput

    if _remote(ctx):  # Mission 38 lane B: queue mode -> media worker
        from brain_nexus.media.render import remote

        return remote.run_bundle(ctx, "image_static", {"mode": "cover_thumbnail", "cover": _j(cover), "fmt": fmt,
                                                       "workflow_id": workflow_id, "image_format": image_format},
                                 kind="thumbnail", workflow_id=workflow_id)
    c = cover if isinstance(cover, CoverOutput) else CoverOutput.model_validate(cover)
    concepts = [{"concept_id": v.variant_id[:32], "headline": v.headline[:120], "imagery": "brand_template",
                 "keywords": []} for v in c.variants]
    run = invoke_capability(ctx, "A20", "C025", workflow_id,
                            {"format": fmt, "use": ctx.use, "as_of": ctx.as_of, "concepts": concepts})
    sel = (run.output or {}).get("selected_concept_id")
    if sel is None:
        return RenderBundle(kind="thumbnail", workflow_id=workflow_id, status="RENDERED_WITH_ISSUES",
                            reason="no eligible thumbnail concept (C025): nothing rendered", capability_runs=(run,))
    headline = next(x["headline"] for x in concepts if x["concept_id"] == sel)
    b = render_thumbnail(ctx, headline=headline, variant="9:16" if fmt == "short_video" else "16:9",
                         image_format=image_format, workflow_id=workflow_id, layout_name=layout_name)
    return b.model_copy(update={"capability_runs": (run,), "checks": {**b.checks, "selected_concept_id": sel}})


# ---- video --------------------------------------------------------------------------------------------------
def _scene_ms(s: Any) -> int:
    return max(200, round((float(s.end_s) - float(s.start_s)) * 1000))


def _srt_from_shots(shots: Any) -> str:
    segs = [subtitles.ScriptSegment(text=" ".join(s.on_screen_lines), start_ms=round(s.start_s * 1000),
                                    end_ms=round(s.end_s * 1000)) for s in shots if s.on_screen_lines]
    return subtitles.render_srt(subtitles.cues_from_script(segs)) if segs else ""


def _render_video(ctx: RenderContext, *, fmt: Fmt, workflow_id: str, storyboard: Any, captions: Any = None,
                  audio_inputs: tuple[raudio.AudioInput | None, raudio.AudioInput | None] = (None, None),
                  narration: str | None = None, translations: tuple[dict[str, Any], ...] = (),
                  dims: tuple[int, int] | None = None, fps: int | None = None, burn_in: bool = True,
                  max_duration_ms: int | None = None, preview: bool = True, srt_override: str | None = None,
                  allow_uncleared_provider_voice: bool = False,
                  target_locales: tuple[str, ...] = ()) -> RenderBundle:
    from brain_nexus.agents.central_brain.skills_video import CaptionOutput, StoryboardOutput
    from brain_nexus.agents.central_brain.youtube_profiles import PROPOSED_YOUTUBE_CREATIVE_PROFILES

    kind: Literal["short_video", "long_video"] = fmt
    prof = PROPOSED_YOUTUBE_CREATIVE_PROFILES[fmt]
    if ffmpeg_path() is None:
        return RenderBundle(kind=kind, workflow_id=workflow_id, status="RENDERER_UNAVAILABLE",
                            reason="RENDERER_UNAVAILABLE: FFmpeg is not installed in this image (dev-only); "
                                   "video rendering is disabled", profile_id=prof.profile_id, profile_status="PROPOSED")
    sb = storyboard if isinstance(storyboard, StoryboardOutput) else StoryboardOutput.model_validate(storyboard)
    cap = None if captions is None else (captions if isinstance(captions, CaptionOutput)
                                         else CaptionOutput.model_validate(captions))
    w, h = dims or (prof.width, prof.height)
    fr = fps or prof.fps
    sx, sy = w / max(1, int(sb.frame.get("width", w))), h / max(1, int(sb.frame.get("height", h)))
    zone = {k: int(v * (sx if k in ("left_px", "right_px") else sy)) for k, v in prof.safe_zone.items()}
    shots = list(sb.shots)
    if max_duration_ms is not None:
        kept, t = [], 0
        for s in shots:
            if t + _scene_ms(s) > max_duration_ms:
                break
            kept.append(s)
            t += _scene_ms(s)
        # Batch 8 lane C: never exceed the requested sample length (a first shot longer than it is cut to it)
        shots = kept or [shots[0].model_copy(update={"end_s": round(shots[0].start_s + max_duration_ms / 1000, 1)})]
    runs: list[CapabilityRun] = []
    # A19 C028: pacing on the storyboard actually rendered
    tl_sb = timeline.Storyboard(storyboard_id=f"sb-{sb.storyboard_sha256[:16]}", frame=(w, h), fps=fr,
                                scenes=tuple(timeline.Scene(scene_id=s.shot_id[:64], duration_ms=_scene_ms(s),
                                                            on_screen_text=" ".join(s.on_screen_lines)[:200])
                                             for s in shots))
    runs.append(invoke_capability(ctx, "A19", "C028", workflow_id, {"storyboard": tl_sb.model_dump(mode="json")}))
    try:
        card_bytes: list[bytes] = []
        scenes = []
        for s in shots:
            cdata = _compositor_scene_card(w, h, s.layout, " ".join(s.on_screen_lines),
                                           scene_label=s.shot_id[:32], palette=ctx.palette)
            if cdata is not None:
                card_bytes.append(cdata)
            else:
                c = rimage.scene_card(frame=(w, h), safe_zone=zone, lines=tuple(s.on_screen_lines), layout=s.layout,
                                      palette=ctx.palette)
                card_bytes.append(c.data)
            scenes.append(rvideo.TimelineScene(scene_id=s.shot_id[:64], image=card_bytes[-1],
                                               duration_ms=_scene_ms(s)))
        total = sum(x.duration_ms for x in scenes)
        work = ctx.scratch(fmt)
        voice, music = stage_audio(audio_inputs[0], work), stage_audio(audio_inputs[1], work)
        if voice is None and music is None:
            bed_spec = raudio.AudioBedSpec(duration_ms=total)
            bed = raudio.synthetic_bed(bed_spec)
            bed_asset = _store(ctx, "audio", bed, synthetic=True, label=raudio.SYNTHETIC_AUDIO_LABEL)
            audio_bytes, audio_synthetic, audio_src = bed, True, (bed_asset.asset_sha256,)
            audio_assets: tuple[RenderedAsset, ...] = (bed_asset,)
        else:
            res = raudio.assemble(out=work / "mix.wav", duration_ms=total, voice=voice, music=music,
                                  as_of=ctx.as_of, use=ctx.use,
                                  allow_uncleared_provider_voice=allow_uncleared_provider_voice)
            audio_bytes = res.path.read_bytes()
            audio_synthetic, audio_src = res.synthetic, res.derived_from
            audio_assets = (_store(ctx, "audio", audio_bytes, synthetic=True, derived_from=res.derived_from,
                                   label="assembled audio (ducked/normalized)"),)
        if srt_override is not None:  # Batch 9 lane 4: cues re-timed to a measured provider voice
            srt = srt_override
        elif cap is not None and cap.srt.strip():
            srt = cap.srt
        else:
            srt = _srt_from_shots(shots)
        if max_duration_ms is not None and srt:
            cues, _ = subtitles.parse_subtitles(srt, "srt")
            cues = [c for c in cues if c.start_ms < total]
            cues = [c.model_copy(update={"end_ms": min(c.end_ms, total)}) for c in cues]
            srt = subtitles.render_srt(cues)
        tl = rvideo.VideoTimeline(width=w, height=h, fps=fr, scenes=tuple(scenes), audio_wav=audio_bytes,
                                  srt=srt or None, burn_in=burn_in, subtitle_margin_bottom_px=zone.get("bottom_px", 0))
        mp4 = rvideo.render_timeline(tl, work)
        rinfo = rvideo.render_info(mp4)  # Batch 9 lane 4: selected encoder, burn-in actually applied
        pi = probe(mp4)
        mp4_bytes = mp4.read_bytes()
        card_shas = tuple(hashlib.sha256(cb).hexdigest() for cb in card_bytes)
        src = card_shas + audio_src
        vid = _store(ctx, "video", mp4_bytes, synthetic=True, derived_from=src[:64],
                     label=f"{fmt} {w}x{h}@{fr} {prof.profile_id} (PROPOSED)",
                     extra={"pix_fmt": pi.pix_fmt, "fps": pi.fps, "video_codec": pi.video_codec,
                            "audio_codec": pi.audio_codec, "width": pi.width, "height": pi.height})
        assets: list[RenderedAsset] = [vid, *audio_assets]
        if srt:
            cues, _ = subtitles.parse_subtitles(srt, "srt")
            vtt = subtitles.render_vtt(cues, language="en")
            assets.append(_store(ctx, "srt", srt.encode("utf-8"), synthetic=True, text_kind="srt",
                                 derived_from=(vid.asset_sha256,), label="captions sidecar (SRT)"))
            assets.append(_store(ctx, "vtt", vtt.encode("utf-8"), synthetic=True, text_kind="vtt",
                                 derived_from=(vid.asset_sha256,), label="captions sidecar (WebVTT)"))
        if preview:
            poster = rvideo.poster_frame(mp4, at_ms=min(500, max(0, total - 100)))
            assets.append(_store(ctx, "poster", poster.read_bytes(), synthetic=True, derived_from=(vid.asset_sha256,),
                                 label="poster frame (PNG)"))
            low = rvideo.low_res_preview(mp4)
            assets.append(_store(ctx, "preview", low.read_bytes(), synthetic=True, derived_from=(vid.asset_sha256,),
                                 label="low-res preview (MP4)"))
        # A22 C063: encoding QA on the real MP4 container metadata (PROPOSED profile; no approval effect)
        runs.append(invoke_capability(ctx, "A22", "C063", workflow_id,
                                      {"format": fmt, "measured": inspect_bytes(mp4_bytes).model_dump(mode="json"),
                                       "manifest_duration_ms": total}))
        # A21 C029: voiceover request spec (mock provider; never sent here) + QA of the audio actually used
        runs.append(invoke_capability(ctx, "A21", "C029", workflow_id, {
            "tenant_id": ctx.tenant_id, "brand_id": ctx.brand_id, "correlation_id": ctx.correlation_id,
            "voice": {"task_id": f"vo-{sb.storyboard_sha256[:16]}",
                      "script": (narration or " ".join(" ".join(s.on_screen_lines) for s in shots) or "-")[:5000]},
            "provider_id": "mock", "measured": inspect_bytes(audio_bytes).model_dump(mode="json"),
            "loudness": _loudness(audio_bytes)}))
        # A21 C032: localized sidecars from human translations only. Final mission fm-4-media: a requested target
        # locale without a human translation still runs C032, which HOLDS that locale (never machine-translated).
        locales = list(dict.fromkeys([*target_locales, *(t["locale"] for t in translations)]))
        if locales:
            segs = [{"text": " ".join(s.on_screen_lines) or "-", "start_ms": round(s.start_s * 1000),
                     "end_ms": round(s.end_s * 1000)} for s in shots]
            run = invoke_capability(ctx, "A21", "C032", workflow_id, {
                "source_segments": segs, "target_locales": locales, "translations": list(translations)})
            runs.append(run)
            for tr in (run.output or {}).get("tracks", []):
                if tr["status"] == "READY" and tr.get("vtt"):
                    assets.append(_store(ctx, f"vtt_{tr['locale']}", tr["vtt"].encode("utf-8"), synthetic=True,
                                         text_kind="vtt", derived_from=(vid.asset_sha256,),
                                         label=f"captions sidecar (WebVTT, {tr['locale']}, human translation)"))
    except raudio.RightsNotCleared as e:
        return RenderBundle(kind=kind, workflow_id=workflow_id, status="INPUT_INVALID", reason=f"{e.code}: {e}",
                            profile_id=prof.profile_id, profile_status="PROPOSED", capability_runs=tuple(runs))
    except RendererUnavailable as e:
        return RenderBundle(kind=kind, workflow_id=workflow_id, status="RENDERER_UNAVAILABLE",
                            reason=f"RENDERER_UNAVAILABLE: {e}", profile_id=prof.profile_id, profile_status="PROPOSED",
                            capability_runs=tuple(runs))
    except RenderError as e:
        return RenderBundle(kind=kind, workflow_id=workflow_id, status="FAILED", reason=f"RENDER_FAILED: {e}"[:500],
                            profile_id=prof.profile_id, profile_status="PROPOSED", capability_runs=tuple(runs))
    finally:
        ctx.cleanup()
    checks = {"probe": pi.model_dump(), "frame": [w, h], "fps": fr, "duration_ms": total,
              "cards_ok": all(len(cb) > 0 for cb in card_bytes),
              "burned_in_subtitles": bool(rinfo.get("subtitles_burned_in", bool(srt) and burn_in)),
              "encoder": rinfo,
              "audio_synthetic": audio_synthetic,
              # Batch 8 lane C: a caller-requested sample (max_duration_ms) shorter than the PROPOSED minimum is
              # named as such, so a C063 HELD on it is not mistaken for an encoder defect.
              "storyboard_duration_ms": round(float(sb.shots[-1].end_s - sb.shots[0].start_s) * 1000),
              "sample_truncated": len(shots) < len(sb.shots),
              "below_profile_minimum": (prof.min_duration_s or 0) * 1000 > total,
              # Batch 8 lane C: cue timing vs the measured duration and the shot windows it came from
              "subtitle_sync": (_sync(srt, pi.duration_ms or total, None if srt_override is not None else shots)
                                if srt else None),  # Batch 9 lane 4: voice-timed cues have no shot windows
              "profile_match": pi.width == w and pi.height == h and pi.video_codec == "h264"
              and pi.audio_codec == "aac" and pi.pix_fmt == "yuv420p"}
    issues = [r for r in runs
              if r.status in ("DENIED", "FAILED") or (r.capability_id == "C063" and r.status == "HELD")]
    return RenderBundle(kind=kind, workflow_id=workflow_id,
                        status="RENDERED" if checks["profile_match"] and checks["cards_ok"] and not issues
                        else "RENDERED_WITH_ISSUES",
                        reason="rendered locally (synthetic inputs; PROPOSED profile; publish BLOCKED)"
                        + ("; issues: " + ", ".join(f"{r.capability_id} {r.status}" for r in issues) if issues else "")
                        + ("" if checks["profile_match"] else "; output does not match the requested profile")
                        + ("; truncated sample below the PROPOSED minimum duration (render the full storyboard)"
                           if checks["sample_truncated"] and checks["below_profile_minimum"] else ""),
                        profile_id=prof.profile_id, profile_status="PROPOSED", assets=tuple(assets),
                        capability_runs=tuple(runs), checks=checks)


def _loudness(data: bytes) -> dict[str, Any] | None:
    """Final mission fm-4-media: EBU R128 measurement of the audio actually muxed (None without FFmpeg)."""
    from brain_nexus.media.loudness import measure_bytes

    rec = measure_bytes(data, ".wav")
    return None if rec is None else rec.model_dump(mode="json")


def stage_audio(a: raudio.AudioInput | None, work: Path) -> raudio.AudioInput | None:
    """Batch 9 lane 4: copy an audio input into the render's working directory (``assemble`` only reads staged
    files), re-verifying its content hash first."""
    if a is None or a.path.parent == work:
        return a
    data = a.path.read_bytes()
    if hashlib.sha256(data).hexdigest() != a.sha256:
        raise RenderError("audio input does not match its content hash")
    dst = work / f"in_{a.sha256[:16]}{a.path.suffix or '.wav'}"
    dst.write_bytes(data)
    return a.model_copy(update={"path": dst})


def _sync(srt: str, duration_ms: int, shots: Any) -> dict[str, Any]:
    from brain_nexus.media.render.production import subtitle_sync_report

    cues, _ = subtitles.parse_subtitles(srt, "srt")
    win = [(round(s.start_s * 1000), round(s.end_s * 1000)) for s in shots] if shots is not None else None
    return subtitle_sync_report(cues, media_duration_ms=duration_ms, windows=win)


def render_short_from_w09(ctx: RenderContext, storyboard: Any, captions: Any = None, *,
                          audio_inputs: tuple[raudio.AudioInput | None, raudio.AudioInput | None] = (None, None),
                          translations: tuple[dict[str, Any], ...] = (), dims: tuple[int, int] | None = None,
                          fps: int | None = None, burn_in: bool = True, preview: bool = True,
                          target_locales: tuple[str, ...] = ()) -> RenderBundle:
    """W09 A18 C022 ``StoryboardOutput`` (+ A21 C031 ``CaptionOutput``) -> YouTube Shorts MP4 (9:16)."""
    if audio_inputs == (None, None) and _remote(ctx):  # Mission 38 lane B: queue mode -> media worker
        return _remote_video(ctx, "short_video", "W09", storyboard, captions, translations=translations, dims=dims,
                             fps=fps, burn_in=burn_in, preview=preview, target_locales=target_locales)
    return _render_video(ctx, fmt="short_video", workflow_id="W09", storyboard=storyboard, captions=captions,
                         audio_inputs=audio_inputs, translations=translations, dims=dims, fps=fps, burn_in=burn_in,
                         preview=preview, target_locales=target_locales)


def render_longform_from_w08(ctx: RenderContext, storyboard: Any, captions: Any = None, *,
                             audio_inputs: tuple[raudio.AudioInput | None, raudio.AudioInput | None] = (None, None),
                             translations: tuple[dict[str, Any], ...] = (), dims: tuple[int, int] | None = None,
                             fps: int | None = None, burn_in: bool = True, max_duration_ms: int | None = None,
                             preview: bool = True, target_locales: tuple[str, ...] = ()) -> RenderBundle:
    """W08 A18 C022 ``StoryboardOutput`` (+ captions) -> long-form MP4 (16:9). ``max_duration_ms`` renders a sample."""
    if audio_inputs == (None, None) and _remote(ctx):  # Mission 38 lane B: queue mode -> media worker
        return _remote_video(ctx, "long_video", "W08", storyboard, captions, translations=translations, dims=dims,
                             fps=fps, burn_in=burn_in, preview=preview, target_locales=target_locales,
                             max_duration_ms=max_duration_ms)
    return _render_video(ctx, fmt="long_video", workflow_id="W08", storyboard=storyboard, captions=captions,
                         audio_inputs=audio_inputs, translations=translations, dims=dims, fps=fps, burn_in=burn_in,
                         max_duration_ms=max_duration_ms, preview=preview, target_locales=target_locales)


# ---- Mission 38 lane B: queue-mode dispatch to the dedicated media workers ------------------------------------------
def _remote(ctx: RenderContext) -> bool:
    from brain_nexus.media.render import remote

    return remote.should_dispatch(ctx)


def _j(x: Any) -> Any:
    return x.model_dump(mode="json") if hasattr(x, "model_dump") else x


def _remote_video(ctx: RenderContext, fmt: str, workflow_id: str, storyboard: Any, captions: Any, *,
                  translations: tuple[dict[str, Any], ...], dims: tuple[int, int] | None, fps: int | None,
                  burn_in: bool, preview: bool, target_locales: tuple[str, ...],
                  max_duration_ms: int | None = None) -> RenderBundle:
    from brain_nexus.media.render import remote

    params = {"format": fmt, "storyboard": _j(storyboard), "captions": _j(captions),
              "translations": [_j(t) for t in translations], "width": dims[0] if dims else None,
              "height": dims[1] if dims else None, "fps": fps, "burn_in": burn_in, "preview": preview,
              "target_locales": list(target_locales), "max_duration_ms": max_duration_ms}
    return remote.run_bundle(ctx, "video_render", params, kind=fmt, workflow_id=workflow_id)


__all__ = ["CapabilityRun", "RenderBundle", "RenderContext", "RenderedAsset", "invoke_capability",
           "render_longform_from_w08", "render_short_from_w09", "render_static_creative", "render_thumbnail",
           "render_thumbnail_from_cover", "render_w10_design", "request_image", "request_speech"]
