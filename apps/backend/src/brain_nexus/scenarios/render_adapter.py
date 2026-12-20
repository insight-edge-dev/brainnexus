"""Stage 8 seam: media rendering (Batch 7 lane H).

**Integration point for Lane C** (``media/render``: Pillow + bundled FFmpeg). Today this renders only what exists in
the base: the Batch 6 SVG storyboard contact sheet (``POST /sandbox/v1/creative/composition``), SRT validated by
``POST /sandbox/v1/creative/subtitles/validate`` plus its WebVTT conversion, and the PNG layout wireframes of
``media.preview.layout_png``. No video, audio, generated image or final thumbnail is produced, so the result says
``full_render=False`` and the stage is HELD with ``FULL_RENDER_PENDING_LANE_C``.

To switch: replace the body of :func:`render` (keep its signature and :class:`RenderResult`) with calls to Lane C's
renderer, set ``RENDERER`` and return ``full_render=True`` only for media that was really rendered to a file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from brain_nexus.media import preview, subtitles
from brain_nexus.scenarios.api import Api, Identity

RENDERER = "b6_previews"  # Lane C at integration
PENDING = "FULL_RENDER_PENDING_LANE_C"
DEFAULT_SAFE_ZONE = {"top_px": 96, "bottom_px": 96, "left_px": 72, "right_px": 72}


@dataclass
class RenderResult:
    renderer: str
    full_render: bool
    files: list[str] = field(default_factory=list)       # relative to out_dir
    checks: dict[str, Any] = field(default_factory=dict)
    pending: list[str] = field(default_factory=list)      # what was NOT rendered, by name
    note: str = ""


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


def render(api: Api, who: Identity, *, brand_id: str, kind: str, execution: dict[str, Any],
           out_dir: Path) -> RenderResult:
    """Render what can be rendered locally for ``kind`` (``text`` | ``short_video`` | ``long_video`` | ``static``)."""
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
