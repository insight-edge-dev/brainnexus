"""Stage 8 seam: media rendering (Batch 7 lane H; connected to Lane C ``media.render.pipelines``).

Real local rendering (Pillow + bundled FFmpeg) from the run's own step outputs, into Lane C's brand-scoped
``LocalAssetStore`` under ``<out_dir>/store``; every rendered file is read back, its sha256 verified, and copied into
the scenario's artifact directory:

* WhatsApp W06 text   -> ``render_static_creative`` (``whatsapp:static_post``, workflow ``W12`` profile) PNG
* W10 static          -> ``render_w10_design`` (A20 C024 ``DesignOutput``) one PNG per slide
* W09 Shorts          -> ``render_short_from_w09`` (C022 storyboard + C031 captions) MP4 + ``render_thumbnail_from_cover``
* W08 long-form       -> ``render_longform_from_w08`` (sample, ``max_duration_ms``) MP4 + thumbnail

The Batch 6 previews (SVG storyboard via ``/creative/composition``, SRT/VTT validated by the API) are still written.
``full_render`` is True only when every bundle produced real MP4/PNG/JPEG files whose sha256 verified. A bundle that is
``RENDERED_WITH_ISSUES`` (e.g. C063 encoding QA HELD on a short sample) is reported as an issue: the stage is HELD with
that reason, never forced to PASS. Everything rendered is synthetic and ``publish: BLOCKED``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from brain_nexus.media import preview, subtitles
from brain_nexus.scenarios.api import Api, Identity

RENDERER = "lane_c_pipelines+b6_previews"
PENDING = "FULL_RENDER_PENDING_LANE_C"  # only when the renderer is unavailable
ISSUES = "RENDERED_WITH_ISSUES"
LONGFORM_SAMPLE_MS = 20_000  # no longer used by the scenario (Batch 8: long-form renders in full); kept for callers
_EXT = {"video/mp4": "mp4", "image/png": "png", "image/jpeg": "jpg", "application/x-subrip": "srt",
        "text/vtt": "vtt", "audio/wav": "wav", "audio/x-wav": "wav", "image/svg+xml": "svg"}
DEFAULT_SAFE_ZONE = {"top_px": 96, "bottom_px": 96, "left_px": 72, "right_px": 72}


@dataclass
class RenderResult:
    renderer: str
    full_render: bool
    files: list[str] = field(default_factory=list)       # relative to out_dir
    checks: dict[str, Any] = field(default_factory=dict)
    pending: list[str] = field(default_factory=list)      # what was NOT rendered, by name
    note: str = ""
    bundles: list[dict[str, Any]] = field(default_factory=list)  # Lane C bundle summaries
    issues: list[str] = field(default_factory=list)              # honest QA holds (bundle reason)


def _write(out_dir: Path, name: str, data: str | bytes) -> str:
    p = out_dir / name
    p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return name


def _storyboard(media_id: str, frame: dict[str, int], shots: list[dict[str, Any]]) -> dict[str, Any]:
    scenes = []
    for i, s in enumerate(shots):
        ms = max(200, int(round((float(s.get("end_s", 0)) - float(s.get("start_s", 0))) * 1000)))
        sid = "".join(ch for ch in str(s.get("shot_id") or f"s{i + 1}") if ch.isalnum() or ch in "._:-")[:64]
        scenes.append({"scene_id": sid or f"s{i + 1}", "duration_ms": ms,
                       "on_screen_text": " ".join(s.get("on_screen_lines") or [])[:200],
                       "visual": str(s.get("visual") or "")[:1000]})
    return {"storyboard_id": f"sb-{media_id[:40]}", "frame": [frame["width"], frame["height"]], "fps": 30,
            "scenes": scenes}


def _previews(api: Api, who: Identity, *, brand_id: str, kind: str, execution: dict[str, Any],
              out_dir: Path) -> RenderResult:
    """Batch 6 previews for ``kind`` (``text`` | ``short_video`` | ``long_video`` | ``static``)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    res = RenderResult(renderer=RENDERER, full_render=False,
                       note="previews only (Batch 6 SVG storyboard / PNG wireframe / SRT+VTT); "
                            "full rendering pending Lane C (media/render: Pillow + bundled FFmpeg)")
    result = execution.get("result") or {}
    media = result.get("media") or {}
    steps = {s["capability_id"]: s.get("output") or {} for s in execution.get("steps", [])}
    if kind in ("short_video", "long_video"):
        sb_step = steps.get("C022") or {}
        sb = _storyboard(str(media.get("render_id") or execution["execution_id"]),
                         sb_step.get("frame") or {"width": 1080, "height": 1920}, sb_step.get("shots") or [])
        st, comp = api.post("/sandbox/v1/creative/composition", who, {"brand_id": brand_id, "storyboard": sb},
                            idem=False)
        api.ok(st, comp, 200)
        res.files.append(_write(out_dir, "storyboard_preview.svg", comp["preview_svg"]))
        res.files.append(_write(out_dir, "composition_manifest.json",
                                json.dumps({"storyboard": sb, "manifest": comp["manifest"], "pacing": comp["pacing"],
                                            "rendered": comp["rendered"], "synthetic": True}, indent=2)))
        res.checks["composition_render_status"] = comp["manifest"].get("render_status")
        srt = media.get("srt") or (steps.get("C031") or {}).get("srt") or ""
        st, val = api.post("/sandbox/v1/creative/subtitles/validate", who,
                           {"brand_id": brand_id, "text": srt, "format": "srt"}, idem=False)
        api.ok(st, val, 200)
        res.checks["srt_valid"], res.checks["srt_cues"] = val["valid"], val["cues"]
        res.files.append(_write(out_dir, "captions.srt", srt))
        cues, errs = subtitles.parse_subtitles(srt, "srt")
        vtt = subtitles.render_vtt(cues, language="en")
        st, vval = api.post("/sandbox/v1/creative/subtitles/validate", who,
                            {"brand_id": brand_id, "text": vtt, "format": "vtt"}, idem=False)
        api.ok(st, vval, 200)
        res.checks["vtt_valid"] = vval["valid"] and not errs
        res.files.append(_write(out_dir, "captions.vtt", vtt))
        canvas = ((steps.get("C056") or {}).get("image_spec") or {}).get("canvas") or {"width": 1080, "height": 1920}
        res.files.append(_write(out_dir, "cover_wireframe.png",
                                preview.layout_png(canvas["width"], canvas["height"], DEFAULT_SAFE_ZONE)))
        res.pending = ["video (mp4)", "voiceover audio", "cover image (final thumbnail)"]
    elif kind == "static":
        w, h = (int(x) for x in str(media.get("canvas", "1080x1080")).split(" ")[0].split("x"))
        for i, _pv in enumerate(media.get("previews") or [{}]):
            res.files.append(_write(out_dir, f"slide_{i + 1}_wireframe.png",
                                    preview.layout_png(w, h, DEFAULT_SAFE_ZONE)))
        res.files.append(_write(out_dir, "layout_previews.json",
                                json.dumps({"canvas": media.get("canvas"), "previews": media.get("previews"),
                                            "synthetic": True}, indent=2)))
        res.checks["wireframes"] = len(media.get("previews") or [{}])
        res.pending = ["final slide images (PNG/JPEG with typography)"]
    else:  # text (WhatsApp): the message itself is the deliverable; a share-card wireframe only
        res.files.append(_write(out_dir, "message_card_wireframe.png",
                                preview.layout_png(1080, 1080, DEFAULT_SAFE_ZONE)))
        res.pending = ["message share card image"]
    res.checks["png_signature_ok"] = all((out_dir / f).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
                                         for f in res.files if f.endswith(".png"))
    return res


# ---- Lane C ---------------------------------------------------------------------------------------------------
def _collect(res: RenderResult, ctx: Any, bundle: Any, out_dir: Path, prefix: str) -> None:
    import hashlib

    files_ok = []
    for a in bundle.assets:
        data = ctx.store.get(ctx.tenant_id, ctx.brand_id, a.asset_sha256)
        verified = hashlib.sha256(data).hexdigest() == a.asset_sha256 and len(data) == a.byte_size
        name = f"{prefix}_{a.role}.{_EXT.get(a.mime_type, 'bin')}"
        res.files.append(_write(out_dir, name, data))
        files_ok.append({"file": name, "role": a.role, "mime_type": a.mime_type, "sha256": a.asset_sha256,
                         "bytes": a.byte_size, "sha256_verified": verified, "width": a.width, "height": a.height,
                         "duration_ms": a.duration_ms, "video_codec": a.video_codec, "publish": a.publish_status,
                         "synthetic": a.synthetic})
    real = [f for f in files_ok if f["mime_type"] in ("video/mp4", "image/png", "image/jpeg")]
    res.bundles.append({"kind": bundle.kind, "workflow_id": bundle.workflow_id, "status": bundle.status,
                        "reason": bundle.reason, "profile_id": bundle.profile_id,
                        "profile_status": bundle.profile_status, "publish": bundle.publish,
                        "approval_effect": bundle.approval_effect, "files": files_ok,
                        "capability_runs": [{"role_id": r.role_id, "capability_id": r.capability_id,
                                             "status": r.status, "warnings": list(r.warnings)}
                                            for r in bundle.capability_runs],
                        "real_media_verified": bool(real) and all(f["sha256_verified"] for f in real)})
    if bundle.status != "RENDERED":
        res.issues.append(f"{prefix} {bundle.status}: {bundle.reason}")


def render(api: Api, who: Identity, *, brand_id: str, kind: str, execution: dict[str, Any],
           out_dir: Path, tenant_id: str | None = None) -> RenderResult:
    """Lane C real rendering + Batch 6 previews. Signature kept for the runner."""
    from datetime import datetime, timezone

    from brain_nexus.media.render import pipelines as P
    from brain_nexus.media.store import LocalAssetStore

    res = _previews(api, who, brand_id=brand_id, kind=kind, execution=execution, out_dir=out_dir)
    res.renderer, res.pending = RENDERER, []
    res.note = "Lane C local render (Pillow + bundled FFmpeg; synthetic, publish BLOCKED) + Batch 6 previews"
    tenant = tenant_id
    if not tenant:
        raise ValueError("tenant_id is required for the brand-scoped render store")
    ctx = P.RenderContext(store=LocalAssetStore(out_dir.parent.parent / "store"), tenant_id=tenant,
                          brand_id=brand_id, as_of=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                          correlation_id=f"b7h-{kind}")  # scratch: fresh temp dir per render, removed afterwards
    steps = {s["capability_id"]: s.get("output") or {} for s in execution.get("steps", [])}
    result = execution.get("result") or {}
    platform = (execution.get("objective") or {}).get("platform") or "whatsapp"
    # Mission 41 Lane G (journey finding 11): the share card's finance disclaimer follows the run's own intent
    # classification (kept when it is unknown); non-financial categories are not given a finance frame.
    intent = execution.get("intent") if isinstance(execution.get("intent"), dict) else {}
    financial = not intent.get("domain") or str(intent["domain"]).startswith("finance.")
    footer = "Educational content only. Not financial advice." if financial else "Educational content only."
    try:
        if kind == "text":
            body = next((s for s in (steps.get("C036") or {}).get("sentences", []) if s), "")
            _collect(res, ctx, P.render_static_creative(
                ctx, headline=str(result.get("title") or "")[:120], body=str(body)[:400],
                footer=footer, profile_key="whatsapp:static_post", workflow_id="W12"), out_dir, "whatsapp")
        elif kind == "static":
            fmt = (result.get("media") or {}).get("format") or "static_post"
            _collect(res, ctx, P.render_w10_design(ctx, steps["C024"], profile_key=f"{platform}:{fmt}"),
                     out_dir, "w10")
        elif kind == "short_video":
            _collect(res, ctx, P.render_short_from_w09(ctx, steps["C022"], steps.get("C031")), out_dir, "short")
            _collect(res, ctx, P.render_thumbnail_from_cover(ctx, steps["C056"], fmt="short_video",
                                                             workflow_id="W09"), out_dir, "cover")
        elif kind == "long_video":
            _collect(res, ctx, P.render_longform_from_w08(ctx, steps["C022"], steps.get("C031")),
                     out_dir, "longform")  # full length (Batch 8 lane C fixed the encode; no sample cap)
            _collect(res, ctx, P.render_thumbnail_from_cover(ctx, steps["C056"], fmt="long_video",
                                                             workflow_id="W08"), out_dir, "cover")
    finally:
        ctx.cleanup()
    unavailable = [b for b in res.bundles if b["status"] == "RENDERER_UNAVAILABLE"]
    res.full_render = bool(res.bundles) and not unavailable and all(b["real_media_verified"] for b in res.bundles)
    if unavailable:
        res.pending = [f"{b['kind']} ({PENDING})" for b in unavailable]
    res.checks["lane_c_bundles"] = len(res.bundles)
    res.checks["sha256_verified"] = all(f["sha256_verified"] for b in res.bundles for f in b["files"])
    return res
