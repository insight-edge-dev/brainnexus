"""Mission 40 recovery S6A: RC4 creative placements (sandbox, pre-T00).

Each handler is a *format variant* of a W08/W09/W10 step (``m40r_s6a_formats.VARIANTS``): it runs the step's default
handler first, unchanged, then adds the variant capability's own work and returns a subclass of the default output,
so every downstream step consumes it as before. Hashes that later steps bind (storyboard, render manifest, cover,
concept, design, QA) are recomputed over the added work, so the human approval covers it. Two media handlers run
after a render as one-step StepEngine plans (``media/render/production.py`` / ``media/composer/produce.py`` S6A
blocks). Everything is deterministic, specification-only or measured from stored bytes; nothing calls a provider,
publishes or approves.

Format (platforms) -> step, pair: what the variant adds

- ``short_video_brand_identity`` / ``long_video_brand_identity`` (youtube) -> W09/W08 2, A18 C023: the brand visual
  identity applied to every shot (palette roles, typeface, contrast at phone size)
- ``long_video_shorts_cutdown`` (youtube) -> W08 3, A19 C051: a vertical Shorts cut-down of the long-form master
  (whole shots, re-timed, re-framed)
- ``short_video_graphic_cover`` / ``long_video_graphic_thumbnail`` (youtube) -> W09/W08 5, A20 C024: an original
  vector graphic composition of the selected cover headline
- ``short_video_accessibility_review`` / ``long_video_accessibility_review`` (youtube) -> W09/W08 7, A22 C033: an
  independent caption / on-screen text / flash re-check on top of the C039 inspection
- ``carousel_storyboard`` (whatsapp, youtube) -> W10 1, A18 C022: a frame-by-frame storyboard of the carousel
- ``carousel_cover_variants`` / ``static_post_cover_variants`` (youtube) -> W10 3, A20 C056: controlled cover
  variants (one factor each) and the selected cover layout
- ``carousel_final_inspection`` / ``static_post_final_inspection`` (whatsapp, youtube) -> W10 4, A22 C039: final
  inspection (grid alignment, cropping, garbled text, typography, asset binding, marks)
- media ``POST /creative/render/carousel`` (youtube:carousel slideshow) -> W10 4, A22 C063: encoding QA of the
  slideshow MP4 (measured from the stored bytes)
- media ``POST /creative/production/render`` (whatsapp_motion) -> W12 4, A43 C030: music / sound clearance of the
  audio muxed into the video

Display sizes and thresholds are sandbox assumptions (``skills_creative.LEGIBILITY``), not platform rules.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Literal

from pydantic import Field, create_model

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.m40r_s6a_formats import FormatVariant
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_creative import (
    CREATIVE_PROFILES,
    DISPLAY_WIDTH_PX,
    IMAGERY_ALLOWED,
    IMAGERY_PROHIBITED,
    LEGIBILITY,
    PROMPT_BANNED,
    AccessQAInput,
    AccessQAOutput,
    ConceptInput,
    ConceptOutput,
    DesignInput,
    DesignOutput,
    SlideLayout,
    _inside,
    _layout,
    _overlap,
    accessibility_review,
    contrast_ratio,
    design_assets,
    parse_visual_style,
    visual_concept,
)
from brain_nexus.agents.central_brain.skills_creative import BAIT_PATTERNS as CREATIVE_BAIT_PATTERNS
from brain_nexus.agents.central_brain.skills_creative import _bait as _creative_bait
from brain_nexus.agents.central_brain.skills_longform import (
    LONGFORM_PROFILE,
    LongCutInput,
    LongRenderManifest,
    longform_cut,
    longform_storyboard,
)
from brain_nexus.agents.central_brain.skills_media_b6 import ClearanceInput, ClearanceOutput, music_clearance
from brain_nexus.agents.central_brain.skills_video import (
    CAPTION_RULES,
    CHAR_W,
    COVER_FONT_PX,
    COVER_MAX_LINES,
    FONT_PX,
    LINE_H,
    SHORTS_PROFILE,
    CoverInput,
    CoverOutput,
    Cue,
    CutSegment,
    Shot,
    StoryboardInput,
    StoryboardOutput,
    cover_variants,
    storyboard,
)
from brain_nexus.agents.central_brain.skills_video import _bait as _video_bait
from brain_nexus.agents.central_brain.skills_video import _wrap as _video_wrap
from brain_nexus.media import validation
from brain_nexus.media.inspect import MediaInfo

VERSION = "1.0.0-sandbox+m40r-s6a"
NON_TEXT_CONTRAST = 3.0  # WCAG 2.x non-text contrast (rules, shapes) used as the sandbox threshold
# SANDBOX assumptions: width at which the frame is seen on a phone (portrait Short / landscape long-form video;
# cover in a phone list). Used only to estimate on-screen text size; never a platform statement.
VIDEO_DISPLAY_WIDTH_PX = {"9:16": 360, "16:9": 640}
COVER_DISPLAY_WIDTH_PX = {"9:16": 360, "16:9": 320}


def _sha(obj: Any) -> str:
    raw = obj if isinstance(obj, str) else json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _best(pal: dict[str, str], roles: tuple[str, ...], bg: str) -> str:
    """Palette role with the highest contrast against ``bg``; ties keep the listed order."""
    return max(roles, key=lambda r: (contrast_ratio(pal[r], bg), -roles.index(r)))


def _failed(checks: dict[str, bool]) -> tuple[str, ...]:
    return tuple(k for k, v in checks.items() if not v)


def _defaulted_note(style: dict[str, Any]) -> tuple[str, ...]:
    if not style["defaulted_roles"]:
        return ()
    return (f"brand style registry has no {', '.join(style['defaulted_roles'])}: sandbox neutral values used "
            "(not brand-approved)",)


# ---- W09/W08 step 2: A18 C023 Visual identity applied to the storyboard -------------------------------------------
class IdentityStoryboardOutput(StoryboardOutput):
    visual_identity: dict[str, Any]
    identity_sha256: str


# card layout -> (background role, text role candidates in preference order)
CARD_COLOURS: dict[str, tuple[str, tuple[str, ...]]] = {
    "title_card": ("primary", ("background", "text")), "end_card": ("primary", ("background", "text")),
    "text_card": ("background", ("text", "primary")), "disclosure_card": ("background", ("text", "primary"))}


def _identity_board(rt: StepRuntime, inp: StoryboardInput, base_handler: Any) -> HandlerResult:
    hr = base_handler(rt, inp)  # the W09/W08 storyboard, unchanged (refuses a profile of the other aspect)
    base: StoryboardOutput = hr.output
    style = parse_visual_style(inp.brand_style)
    pal = style["palette"]
    aspect = str(inp.profile["aspect"])
    width = int(base.frame["width"])
    display = round(FONT_PX * VIDEO_DISPLAY_WIDTH_PX[aspect] / width, 1)
    need = (LEGIBILITY["contrast_large"] if display >= LEGIBILITY["large_text_display_px"]
            else LEGIBILITY["contrast_normal"])
    per_shot: list[dict[str, Any]] = []
    shots: list[Shot] = []
    for s in base.shots:
        bg_role, cands = CARD_COLOURS[s.layout]
        bg = pal[bg_role]
        tr = _best(pal, cands, bg)
        ratio = contrast_ratio(pal[tr], bg)
        accent = pal["accent"] if contrast_ratio(pal["accent"], bg) >= NON_TEXT_CONTRAST else None
        per_shot.append({"shot_id": s.shot_id, "layout": s.layout, "background_role": bg_role, "background": bg,
                         "text_role": tr, "text_color": pal[tr], "contrast": ratio, "required": need,
                         "accent_rule": accent})
        visual = (f"{bg_role} background {bg}; {style['typeface']} text in {tr} {pal[tr]} ({ratio}:1)"
                  + (f"; accent rule {accent}" if accent else "")
                  + "; brand template with icon placeholder; no third-party footage")
        shots.append(s.model_copy(update={"visual": visual}))
    identity = {
        "palette": pal, "brand_approved_roles": style["brand_approved_roles"],
        "defaulted_roles": style["defaulted_roles"], "sources": style["sources"],
        "typeface": style["typeface"], "typeface_license": style["typeface_license"],
        "typeface_from_brand": style["typeface_from_brand"],
        "text": {"font_px": FONT_PX, "display_width_px": VIDEO_DISPLAY_WIDTH_PX[aspect], "display_px": display,
                 "required_contrast": need},
        "cards": {k: {"background_role": r, "text_roles": list(c)} for k, (r, c) in CARD_COLOURS.items()},
        "shots": per_shot, "imagery": {"allowed": list(IMAGERY_ALLOWED), "prohibited": list(IMAGERY_PROHIBITED)},
        "logo": "none: no brand logo asset is recorded in the brand style registry",
        "profile_id": inp.profile.get("profile_id"),
        "note": "sandbox legibility rules (contrast and display size estimated from the specification); a human "
                "checks the real render"}
    identity_sha = _sha(identity)
    id_checks = {
        "identity_contrast_ok": bool(per_shot) and all(p["contrast"] >= p["required"] for p in per_shot),
        "identity_mobile_legible": display >= LEGIBILITY["min_display_px"],
        "identity_covers_every_shot": bool(per_shot) and [p["shot_id"] for p in per_shot] == [s.shot_id
                                                                                               for s in base.shots],
        "identity_no_third_party_media": not base.third_party_media}
    body = {"profile": inp.profile.get("profile_id"), "shots": [s.model_dump(mode="json") for s in shots],
            "visual_identity": identity_sha}
    out = IdentityStoryboardOutput(**{**base.model_dump(), "shots": tuple(shots),
                                      "checks": {**base.checks, **id_checks}, "storyboard_sha256": _sha(body),
                                      "visual_identity": identity, "identity_sha256": identity_sha})
    failed = _failed(id_checks)
    if hr.status is ResultStatus.HELD or failed:
        warn = tuple(hr.warnings) + ((f"visual identity checks failing: {failed}",) if failed else ())
        return HandlerResult(ResultStatus.HELD, out, warn, 0.0)
    return HandlerResult(hr.status, out, tuple(hr.warnings) + _defaulted_note(style), hr.confidence)


def identity_storyboard_short(rt: StepRuntime, inp: StoryboardInput) -> HandlerResult:
    return _identity_board(rt, inp, storyboard)


def identity_storyboard_long(rt: StepRuntime, inp: StoryboardInput) -> HandlerResult:
    return _identity_board(rt, inp, longform_storyboard)


# ---- W09/W08 step 5: A20 C024 Graphic and illustration (original cover graphic) ------------------------------------
class GraphicCoverOutput(CoverOutput):
    graphic: dict[str, Any] | None
    graphic_sha256: str | None


def _box_inside(b: dict[str, int], x0: int, y0: int, x1: int, y1: int) -> bool:
    return b["x"] >= x0 and b["y"] >= y0 and b["x"] + b["w"] <= x1 and b["y"] + b["h"] <= y1


def _box_overlap(a: dict[str, int], b: dict[str, int]) -> bool:
    return (a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"]
            and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"])


def graphic_cover(rt: StepRuntime, inp: CoverInput) -> HandlerResult:
    """The C056 controlled headline variants (unchanged), then an original vector composition of the selected one:
    background, headline block, accent rule and an abstract motif, all inside the safe area, in brand colours."""
    hr = cover_variants(rt, inp)
    base: CoverOutput = hr.output
    best = next((v for v in base.variants if v.variant_id == base.selected_variant_id), None)
    if best is None:
        out = GraphicCoverOutput(**{**base.model_dump(), "checks": {**base.checks, "graphic_composed": False},
                                    "graphic": None, "graphic_sha256": None})
        return HandlerResult(ResultStatus.HELD, out, tuple(hr.warnings) + ("no eligible headline: no graphic "
                                                                            "composed",), 0.0)
    pr = inp.profile
    W, H, sz = int(pr["width"]), int(pr["height"]), pr["safe_zone"]
    x0, y0, x1, y1 = int(sz["left_px"]), int(sz["top_px"]), W - int(sz["right_px"]), H - int(sz["bottom_px"])
    style = parse_visual_style(inp.brand_style)
    pal = style["palette"]
    scored = []
    for name, (bg_role, cands) in (("light", ("background", ("primary", "text"))),
                                   ("brand", ("primary", ("background", "text")))):
        tr = _best(pal, cands, pal[bg_role])
        scored.append((contrast_ratio(pal[tr], pal[bg_role]), name == "light", name, bg_role, tr))
    text_ratio, _, way, bg_role, tr = max(scored)
    bg = pal[bg_role]

    def mark(order: tuple[str, ...]) -> str:  # first role meeting the non-text threshold, else the strongest one
        roles = [r for r in order if r != bg_role]
        ok = [r for r in roles if contrast_ratio(pal[r], bg) >= NON_TEXT_CONTRAST]
        return ok[0] if ok else max(roles, key=lambda r: contrast_ratio(pal[r], bg))

    per_line = int((W - int(sz["left_px"]) - int(sz["right_px"])) // (COVER_FONT_PX * CHAR_W))  # as cover_variants
    line_px = int(COVER_FONT_PX * LINE_H)
    lines = list(best.headline_lines)
    head = {"x": x0, "y": y0 + 24, "w": x1 - x0, "h": len(lines) * line_px + 48}
    bar = {"x": x0, "y": head["y"] + head["h"] + 16, "w": min(240, x1 - x0), "h": 12}
    side = min(int(0.3 * min(W, H)), y1 - (bar["y"] + bar["h"] + 24), x1 - x0)
    accent_role, motif_role = mark(("accent", "secondary", "text", "primary", "background")), \
        mark(("secondary", "accent", "text", "primary", "background"))
    layers: list[dict[str, Any]] = [
        {"layer_id": "background", "kind": "rect", "role": "background", "box": {"x": 0, "y": 0, "w": W, "h": H},
         "color": bg},
        {"layer_id": "headline", "kind": "text", "role": "headline", "box": head, "text": best.headline,
         "lines": lines, "font_px": COVER_FONT_PX, "weight": "bold", "family": style["typeface"], "color": pal[tr]},
        {"layer_id": "accent_rule", "kind": "rect", "role": "accent", "box": bar, "color": pal[accent_role]}]
    if side >= 80:
        layers.append({"layer_id": "motif", "kind": "shape", "role": "motif", "shape": "circle",
                       "box": {"x": x1 - side, "y": y1 - side, "w": side, "h": side}, "color": pal[motif_role]})
    shapes = [x for x in layers if x["role"] != "background"]
    display = round(COVER_FONT_PX * COVER_DISPLAY_WIDTH_PX[str(pr["aspect"])] / W, 1)
    g_checks = {
        "graphic_composed": True,
        "graphic_text_matches_selected_variant": " ".join(lines) == " ".join(best.headline.split()),
        "graphic_not_clipped": len(lines) <= COVER_MAX_LINES and all(len(x) <= per_line for x in lines)
        and head["h"] <= y1 - y0,
        "graphic_inside_safe_zone": all(_box_inside(x["box"], x0, y0, x1, y1) for x in shapes),
        "graphic_no_overlap": all(not _box_overlap(a["box"], b["box"]) for i, a in enumerate(shapes)
                                  for b in shapes[i + 1:]),
        # covers are seen small: the headline must meet the normal-text threshold, not only the large-text one
        "graphic_text_contrast_ok": text_ratio >= LEGIBILITY["contrast_normal"],
        "graphic_non_text_contrast_ok": all(contrast_ratio(x["color"], bg) >= NON_TEXT_CONTRAST
                                            for x in shapes if x["kind"] != "text"),
        "graphic_mobile_legible": display >= LEGIBILITY["large_text_display_px"],
        "graphic_original_only": all(x["kind"] in ("rect", "text", "shape") for x in layers)
        and not _video_bait(best.headline)}
    graphic = {"composition": "original_graphic_cover", "canvas": {"width": W, "height": H},
               "safe_area_px": {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0}, "colourway": way,
               "palette": pal, "defaulted_roles": style["defaulted_roles"], "typeface": style["typeface"],
               "typeface_license": style["typeface_license"], "selected_variant_id": best.variant_id,
               "layers": layers, "headline_contrast": text_ratio, "headline_display_px": display,
               "imagery": "none: vector shapes and the selected headline only (no stock, generated or third-party "
                          "imagery)", "checks": g_checks, "rendered": False, "synthetic": True}
    g_sha = _sha(graphic)
    spec = {**base.image_spec, "layout": "original_graphic_cover", "colourway": way, "graphic_sha256": g_sha}
    out = GraphicCoverOutput(**{**base.model_dump(), "image_spec": spec, "checks": {**base.checks, **g_checks},
                                "cover_sha256": _sha(spec), "graphic": graphic, "graphic_sha256": g_sha})
    failed = _failed(g_checks)
    if hr.status is ResultStatus.HELD or failed:
        warn = tuple(hr.warnings) + ((f"graphic checks failing: {failed}",) if failed else ())
        return HandlerResult(ResultStatus.HELD, out, warn, 0.0)
    return HandlerResult(hr.status, out, tuple(hr.warnings) + _defaulted_note(style), hr.confidence)


# ---- W08 step 3: A19 C051 Shorts concept and cut, derived from the long-form master --------------------------------
SHORTS_SEGMENT_MAX_S = 15.0  # same pacing bound as the W09 Shorts cut (skills_video.shorts_cut)


class CutdownLongRenderManifest(LongRenderManifest):
    shorts_cutdown: dict[str, Any]


def shorts_cutdown(rt: StepRuntime, inp: LongCutInput) -> HandlerResult:
    """The long-form manifest (C052 handler, unchanged) plus a vertical Shorts cut-down: the hook, then whole point
    shots in order while they fit the Shorts budget, and every disclosure card. Shots are never trimmed (that would
    cut narration mid-sentence); kept shots are re-timed from 0 and their text re-framed for the 9:16 safe area."""
    hr = longform_cut(rt, inp)
    base: LongRenderManifest = hr.output
    sp = SHORTS_PROFILE
    W, H, sz = int(sp["width"]), int(sp["height"]), sp["safe_zone"]
    safe = {"x": sz["left_px"], "y": sz["top_px"], "w": W - sz["left_px"] - sz["right_px"],
            "h": H - sz["top_px"] - sz["bottom_px"]}
    per_line = max(8, int(safe["w"] // (FONT_PX * CHAR_W)))
    line_px = int(FONT_PX * LINE_H)
    budget = float(sp["max_duration_s"])
    shots = list(inp.shots)

    def dur(s: Shot) -> float:
        return round(s.end_s - s.start_s, 1)

    hook = next((s for s in shots if s.layout == "title_card"), None)
    disclosures = [s for s in shots if s.layout == "disclosure_card"]
    used = (dur(hook) if hook else 0.0) + sum(dur(s) for s in disclosures)
    keep: set[str] = set()
    dropped: list[dict[str, str]] = []
    for s in shots:
        if s is hook or s.layout == "disclosure_card":
            continue
        if s.layout == "title_card":
            dropped.append({"shot_id": s.shot_id, "reason": "further long-form introduction (one hook per Short)"})
        elif s.layout == "end_card":
            dropped.append({"shot_id": s.shot_id, "reason": "long-form recap (it refers to the chapters)"})
        elif not 1.0 <= dur(s) <= SHORTS_SEGMENT_MAX_S:
            dropped.append({"shot_id": s.shot_id, "reason": f"{dur(s)} s is outside the 1-15 s Shorts segment "
                                                            "bound (never trimmed mid-narration)"})
        elif used + dur(s) > budget:
            dropped.append({"shot_id": s.shot_id, "reason": f"over the {budget:.0f} s Shorts budget"})
        else:
            keep.add(s.shot_id)
            used += dur(s)
    kept = [s for s in shots if s is hook or s.shot_id in keep or s.layout == "disclosure_card"]
    segments: list[dict[str, Any]] = []
    t = 0.0
    for s in kept:
        lines = _video_wrap(" ".join(s.on_screen_lines), per_line)
        h = len(lines) * line_px + 48
        w = min(safe["w"], max((len(x) for x in lines), default=0) * int(FONT_PX * CHAR_W) + 48)
        box = {"x": safe["x"] + (safe["w"] - w) // 2, "y": safe["y"] + max(0, (safe["h"] - h) // 2), "w": w, "h": h}
        ok = _box_inside(box, safe["x"], safe["y"], safe["x"] + safe["w"], safe["y"] + safe["h"]) and all(
            len(x) <= per_line for x in lines)
        end = round(t + dur(s), 1)
        segments.append({"segment_id": f"cd{len(segments) + 1}", "source_shot_id": s.shot_id, "layout": s.layout,
                         "start_s": round(t, 1), "end_s": end, "transition": "cut", "on_screen_lines": lines,
                         "text_box_px": box, "safe_zone_ok": ok})
        t = end
    order = [shots.index(s) for s in kept]
    g = math.gcd(W, H)
    c_checks = {
        "cutdown_hook_from_longform": hook is not None,
        "cutdown_has_point": any(x["layout"] == "text_card" for x in segments),
        "cutdown_disclosure_kept": {s.shot_id for s in disclosures} <= {x["source_shot_id"] for x in segments},
        "cutdown_duration_ok": 0 < t <= budget,
        "cutdown_aspect_ok": f"{W // g}:{H // g}" == sp["aspect"] == "9:16",
        "cutdown_codec_ok": (sp["container"], sp["video_codec"], sp["audio_codec"]) == ("mp4", "h264", "aac"),
        "cutdown_pacing_ok": bool(segments) and all(1.0 <= round(x["end_s"] - x["start_s"], 1) <= SHORTS_SEGMENT_MAX_S
                                                    for x in segments),
        "cutdown_safe_zone_ok": bool(segments) and all(x["safe_zone_ok"] for x in segments),
        "cutdown_order_kept": order == sorted(order)}
    cut = {"profile_id": sp["profile_id"], "frame": {"width": W, "height": H}, "aspect": sp["aspect"],
           "fps": int(sp["fps"]), "container": sp["container"], "video_codec": sp["video_codec"],
           "audio_codec": sp["audio_codec"], "duration_s": t, "segments": segments, "dropped": dropped,
           "source_render_id": base.render_id, "source_manifest_sha256": base.manifest_sha256,
           "source_storyboard_sha256": inp.storyboard_sha256, "checks": c_checks, "status": "MANIFEST_ONLY",
           "rendered": False, "synthetic": True,
           "note": "Shorts cut-down of the long-form master (whole shots, re-timed and re-framed for 9:16); captions "
                   "and a cover for the Short are not produced in this run; nothing was rendered"}
    cut["cutdown_sha256"] = _sha(cut)
    out = CutdownLongRenderManifest(**{
        **base.model_dump(), "checks": {**base.checks, **c_checks},
        "manifest_sha256": _sha({"long": base.manifest_sha256, "shorts_cutdown": cut["cutdown_sha256"]}),
        "shorts_cutdown": cut})
    failed = _failed(c_checks)
    if hr.status is ResultStatus.HELD or failed:
        warn = tuple(hr.warnings) + ((f"Shorts cut-down checks failing: {failed}",) if failed else ())
        return HandlerResult(ResultStatus.HELD, out, warn, 0.0)
    return HandlerResult(hr.status, out, tuple(hr.warnings), hr.confidence)


# ---- W09/W08 step 7: A22 C033 Accessibility review on top of the C039 final inspection -----------------------------
A11Y_STEPS: frozenset[tuple[str, str, str]] = frozenset({("W09", "A22", "C033"), ("W08", "A22", "C033")})
A11Y_EXTRA = ("captions", "shots", "segments", "render_duration_s", "caption_rules", "frame_profile",
              "visual_identity")
FLASH_MAX_PER_S = 3.0  # at most three cuts per second (general flash guidance), from the cut list


def a11y_extras(workflow_id: str, by_role: dict[str, Any]) -> dict[str, Any]:
    """What the service adds to the C039 review inputs for the C033 variant: the package's own artifacts."""
    caps, board, cut = by_role.get("A21") or {}, by_role.get("A18") or {}, by_role.get("A19") or {}
    return {"captions": list(caps.get("cues") or []), "shots": list(board.get("shots") or []),
            "segments": list(cut.get("segments") or []), "render_duration_s": cut.get("duration_s"),
            "caption_rules": dict(CAPTION_RULES),
            "frame_profile": dict(SHORTS_PROFILE if workflow_id == "W09" else LONGFORM_PROFILE),
            "visual_identity": board.get("visual_identity")}


def _cps(text: str, start: float, end: float) -> float:
    return len(text) / (end - start) if end > start else float("inf")


def accessibility_recheck(inp: Any) -> dict[str, Any]:
    """Independent re-check of captions, on-screen text and cut rhythm from the artifacts (does not trust the
    upstream steps' own check flags)."""
    r = inp.caption_rules
    per_line, max_lines = int(r["max_chars_per_line"]), int(r["max_lines"])
    max_cps, min_cue = float(r["max_chars_per_second"]), float(r["min_cue_s"])
    cues, shots, segs = list(inp.captions), list(inp.shots), list(inp.segments)
    pr = inp.frame_profile
    W, H, sz = int(pr["width"]), int(pr["height"]), pr["safe_zone"]
    x0, y0, x1, y1 = int(sz["left_px"]), int(sz["top_px"]), W - int(sz["right_px"]), H - int(sz["bottom_px"])
    end = float(inp.render_duration_s) if inp.render_duration_s is not None else (shots[-1].end_s if shots else 0.0)
    eps, tol = 0.05, 0.01  # timing rounding (cues carry 2 decimals); reading-rate rounding
    missing = [k for k, v in (("captions", cues), ("shots", shots), ("segments", segs)) if not v]
    uncovered = [s.shot_id for s in shots if not any(min(c.end_s, s.end_s) - max(c.start_s, s.start_s) > 0
                                                     for c in cues)]
    fast = [c.index for c in cues if _cps(" ".join(c.lines), c.start_s, c.end_s) > max_cps + tol]
    long_lines = [c.index for c in cues if len(c.lines) > max_lines or any(len(x) > per_line for x in c.lines)]
    unsynced = [c.index for i, c in enumerate(cues)
                if c.start_s < -eps or c.end_s > end + eps or c.end_s - c.start_s < min_cue - eps
                or (i > 0 and c.start_s < cues[i - 1].end_s - eps)]
    clipped = [s.shot_id for s in shots if not _box_inside(s.text_box_px, x0, y0, x1, y1)]
    slow = [s.shot_id for s in shots if _cps(" ".join(s.on_screen_lines), s.start_s, s.end_s) > max_cps + tol]
    visual_only = [s.shot_id for s in shots if not any(x.strip() for x in s.on_screen_lines)]
    min_seg = min((round(g.end_s - g.start_s, 3) for g in segs), default=0.0)
    checks = {
        "accessibility_artifacts_present": not missing,
        "captions_cover_every_shot": bool(shots) and not uncovered,
        "caption_reading_rate_ok": bool(cues) and not fast,
        "caption_line_length_ok": bool(cues) and not long_lines,
        "captions_in_sync": bool(cues) and not unsynced,
        "on_screen_text_not_clipped": bool(shots) and not clipped,
        "on_screen_reading_time_ok": bool(shots) and not slow,
        "information_in_text_every_shot": bool(shots) and not visual_only,
        "flash_rate_ok": bool(segs) and min_seg >= 1.0 / FLASH_MAX_PER_S}
    unverifiable = ["audio levels and narration intelligibility: nothing is rendered in this run"]
    low: list[str] = []
    ident = inp.visual_identity or {}
    if ident.get("shots"):
        low = [p["shot_id"] for p in ident["shots"]
               if contrast_ratio(p["text_color"], p["background"]) < float(p["required"])]
        checks["on_screen_contrast_ok"] = not low and {p["shot_id"] for p in ident["shots"]} == {s.shot_id
                                                                                               for s in shots}
    else:
        unverifiable.insert(0, "on-screen text contrast: the storyboard records no colours (brand template "
                               "background); a human checks the real render")
    return {"checks": checks,
            "issues": {"missing_artifacts": missing, "uncovered_shots": uncovered, "fast_cues": fast,
                       "long_cue_lines": long_lines, "unsynced_cues": unsynced, "clipped_shots": clipped,
                       "slow_shots": slow, "visual_only_shots": visual_only, "low_contrast_shots": low},
            "metrics": {"cues": len(cues), "shots": len(shots), "segments": len(segs), "duration_s": end,
                        "max_cue_cps": round(max((_cps(" ".join(c.lines), c.start_s, c.end_s) for c in cues),
                                                 default=0.0), 2),
                        "min_segment_s": min_seg},
            "rules": {**{k: float(v) for k, v in r.items()}, "max_cuts_per_s": FLASH_MAX_PER_S},
            "profile_id": pr.get("profile_id"), "unverifiable": unverifiable,
            "note": "deterministic re-check of the package specifications (captions, shots, cut list); not a "
                    "review of rendered media"}


def accessible_inspection(wired: Implementation, workflow_id: str, tests: tuple[str, ...]) -> Implementation:
    """A22 C033 for W09/W08: the wired C039 inspection (claims pipeline included), then the accessibility re-check;
    any accessibility defect turns the decision into BLOCKED (never relaxes one). Same hash under review."""
    base_in, base_out, base_handler = wired.input_model, wired.output_model, wired.handler
    profile = SHORTS_PROFILE if workflow_id == "W09" else LONGFORM_PROFILE
    in_model = create_model("AccessibleCreativeQAInput", __base__=base_in,
                            captions=(tuple[Cue, ...], ()), shots=(tuple[Shot, ...], ()),
                            segments=(tuple[CutSegment, ...], ()), render_duration_s=(float | None, None),
                            caption_rules=(dict[str, float], dict(CAPTION_RULES)),
                            frame_profile=(dict[str, Any], dict(profile)),
                            visual_identity=(dict[str, Any] | None, None))
    out_model = create_model("AccessibleCreativeQAOutput", __base__=base_out,
                             accessibility_review=(dict[str, Any], ...), accessibility_sha256=(str, ...))

    def handler(rt: StepRuntime, inp: Any) -> HandlerResult:
        base = base_in.model_validate(inp.model_dump(mode="python", exclude=set(A11Y_EXTRA)))
        hr = base_handler(rt, base)  # self-review and payload-hash refusals happen here, unchanged
        rt.use_tool("spec validators")
        review = accessibility_recheck(inp)
        failed = _failed(review["checks"])
        d = hr.output.model_dump(mode="python")
        d["accessibility"] = {**d["accessibility"], **review["checks"]}
        d["defects"] = tuple(d["defects"]) + tuple({"component": "accessibility_review", "check": k,
                                                    "severity": "CRITICAL"} for k in failed)
        d["findings"] = tuple(d["findings"]) + tuple({"rule": "accessibility_needs_real_render", "severity": "INFO",
                                                      "detail": u[:200]} for u in review["unverifiable"])
        status, warnings = hr.status, tuple(hr.warnings)
        if failed:
            d["decision"], status = "BLOCKED", ResultStatus.HELD
            d["summary"] = f"{d['summary']} Accessibility review: {len(failed)} defect(s); BLOCKED."
            warnings += tuple(f"accessibility_review.{k}" for k in failed)
        else:
            d["summary"] = (f"{d['summary']} Accessibility review: {len(review['checks'])} checks passed; "
                            f"{len(review['unverifiable'])} item(s) need the real render.")
        d.update(accessibility_review=review, accessibility_sha256=_sha(review))
        return HandlerResult(status, out_model.model_validate(d), warnings, hr.confidence)

    handler.__name__ = handler.__qualname__ = f"accessibility_review_{workflow_id.lower()}"
    return Implementation("A22", "C033", frozenset({workflow_id}), in_model, out_model, wired.tools, handler, tests,
                          f"{wired.version}+m40r-s6a", uses_provider=wired.uses_provider)


# ---- W10 step 1: A18 C022 Storyboard and shot list for the carousel sequence ----------------------------------------
SLIDESHOW_SLIDE_MS = 3000  # media.render.production.render_carousel default (preview slideshow timing)
FRAME_PURPOSE = {"cover": "hook: the guide's title and how to read the sequence",
                 "point": "one approved knowledge point", "closing": "recap: keep the guide (no call to action)",
                 "single": "single image"}


class StoryboardConceptOutput(ConceptOutput):
    storyboard: dict[str, Any]
    storyboard_sha256: str


def carousel_storyboard(rt: StepRuntime, inp: ConceptInput) -> HandlerResult:
    """The visual concept brief (C023 handler, unchanged) plus a frame-by-frame storyboard of the sequence:
    purpose, point, reading order, continuity, transitions and preview-slideshow timing per frame."""
    if inp.format != "carousel":
        raise ValueError("a storyboard sequences a carousel; a static post has a single frame")
    rt.use_tool("storyboard editor")
    hr = visual_concept(rt, inp)
    base: ConceptOutput = hr.output
    plan = list(base.slide_plan)
    n = len(plan)
    frames = [{"frame_no": p.slide_no, "slide_role": p.role, "index_label": f"{p.slide_no}/{n}",
               "purpose": FRAME_PURPOSE[p.role], "point_item_id": p.point_item_id, "reading_order": list(p.hierarchy),
               "imagery": list(IMAGERY_ALLOWED) if p.role == "point" else [],
               "transition_in": "none" if i == 0 else "cut",
               "continuity": {"palette": "same palette roles on every frame", "typeface": base.typography["family"],
                              "index_label": "top-left on every frame"},
               "slideshow_start_ms": i * SLIDESHOW_SLIDE_MS, "slideshow_end_ms": (i + 1) * SLIDESHOW_SLIDE_MS}
              for i, p in enumerate(plan)]
    pids = [p.point_item_id for p in plan if p.point_item_id]
    prof = inp.profile
    s_checks = {
        "storyboard_sequence_ok": [f["frame_no"] for f in frames] == list(range(1, n + 1)) and n >= 2
        and plan[0].role == "cover" and plan[-1].role == "closing",
        "storyboard_points_unique": len(pids) == len(set(pids)),
        "storyboard_frame_count_ok": int(prof.get("min_slides", 1)) <= n <= int(prof.get("max_slides", 1)),
        "storyboard_has_point_frames": any(p.role == "point" for p in plan)}
    sb = {"kind": "carousel_storyboard", "platform": inp.platform, "format": inp.format, "profile_id": base.profile_id,
          "frames": frames, "frame_count": n, "dropped_points": list(base.dropped_points),
          "slideshow": {"slide_ms": SLIDESHOW_SLIDE_MS, "duration_ms": n * SLIDESHOW_SLIDE_MS,
                        "note": "preview slideshow timing only; delivery stays the ordered image sequence"},
          "checks": s_checks, "rendered": False, "synthetic": True}
    sb_sha = _sha(sb)
    out = StoryboardConceptOutput(**{**base.model_dump(), "checks": {**base.checks, **s_checks},
                                     "concept_sha256": _sha({"concept": base.concept_sha256, "storyboard": sb_sha}),
                                     "storyboard": sb, "storyboard_sha256": sb_sha})
    failed = _failed(s_checks)
    if hr.status is ResultStatus.HELD or failed:
        warn = tuple(hr.warnings) + ((f"storyboard checks failing: {failed}",) if failed else ())
        return HandlerResult(ResultStatus.HELD, out, warn, 0.0)
    return HandlerResult(hr.status, out, tuple(hr.warnings), hr.confidence)


# ---- W10 step 3: A20 C056 controlled cover variants on the designed slide 1 ------------------------------------------
class CoverVariantDesignOutput(DesignOutput):
    cover_variants: tuple[dict[str, Any], ...]
    selected_cover_variant_id: str | None
    cover_variants_sha256: str


def _required(e: Any, W: int) -> float:
    display = (e.font_px or 0) * DISPLAY_WIDTH_PX / W
    return LEGIBILITY["contrast_large"] if display >= LEGIBILITY["large_text_display_px"] else \
        LEGIBILITY["contrast_normal"]


def _design_checks(inp: DesignInput, layouts: list[SlideLayout], base: DesignOutput, contrast_ok: bool
                   ) -> dict[str, bool]:
    """design_assets' checks over the given layouts (same rules)."""
    prof = inp.profile
    W, H, m = int(prof["width"]), int(prof["height"]), int(prof["safe_margin_px"])
    n = len(inp.slides)
    text_els = [e for lay in layouts for e in lay.elements if e.text]
    return {
        "aspect_ok": prof.get("aspect") == "1:1" and W == H,
        "slide_count_ok": int(prof["min_slides"]) <= n <= int(prof["max_slides"]),
        "safe_zone_ok": all(_inside(e.box, m, W, H) for lay in layouts for e in lay.elements
                            if e.role != "background_shape"),
        "no_overlap": all(not _overlap(a.box, b.box) for lay in layouts for i, a in enumerate(lay.elements)
                          for b in lay.elements[i + 1:] if "background_shape" not in (a.role, b.role)),
        "text_fits": all((e.est_lines or 0) <= (e.max_lines or 0) for e in text_els),
        "min_font_ok": all((e.font_px or 0) * DISPLAY_WIDTH_PX / W >= LEGIBILITY["min_display_px"] for e in text_els),
        "text_density_ok": all(len(s.headline) + len(s.body) <= LEGIBILITY["max_text_chars_per_slide"]
                               for s in inp.slides),
        "contrast_ok": contrast_ok,
        "prompts_screened": all(not any(re.search(p, pr.prompt, re.I) for p in PROMPT_BANNED + CREATIVE_BAIT_PATTERNS)
                                for pr in base.image_prompts),
        "rights_recorded": all(a.rights.get("status") and a.rights.get("third_party_media") == [] for a in base.assets)}


def design_cover_variants(rt: StepRuntime, inp: DesignInput) -> HandlerResult:
    """The design (C024 handler, unchanged), then controlled variants of slide 1 (the cover / single image): the
    designed layout, a larger headline, the other colourway; each differs by exactly one factor. The best eligible
    variant (contrast 0.6, headline size 0.4; ties by id) replaces slide 1 and its asset spec."""
    hr = design_assets(rt, inp)
    base: DesignOutput = hr.output
    prof = inp.profile
    W, H, m = int(prof["width"]), int(prof["height"]), int(prof["safe_margin_px"])
    versions = {v.version_id: v for v in base.versions}
    pick = versions[base.selected_version_id]
    other = next((v for v in base.versions if v.version_id != pick.version_id), None)
    slide = inp.slides[0]
    typo = dict(inp.typography)
    cands: list[tuple[str, str, Any, dict[str, Any]]] = [
        ("cv1", "baseline (as designed)", pick, typo),
        ("cv2", "headline size x1.15", pick, {**typo, "headline_px": int(round(int(typo["headline_px"]) * 1.15))})]
    if other is not None:
        cands.append(("cv3", f"colourway {other.version_id}", other, typo))
    variants: list[dict[str, Any]] = []
    lays: dict[str, SlideLayout] = {}
    for vid, factor, ver, ty in cands:
        lay = _layout(slide, ver, ty, prof, inp.format)
        lays[vid] = lay
        texts = [e for e in lay.elements if e.text and e.color]
        ratios = [contrast_ratio(e.color, lay.background) for e in texts]
        head = next(e for e in lay.elements if e.role == "headline")
        head_display = round((head.font_px or 0) * DISPLAY_WIDTH_PX / W, 1)
        fits = all((e.est_lines or 0) <= (e.max_lines or 0) for e in texts)
        inside = all(_inside(e.box, m, W, H) for e in lay.elements if e.role != "background_shape")
        no_overlap = all(not _overlap(a.box, b.box) for i, a in enumerate(lay.elements) for b in lay.elements[i + 1:]
                         if "background_shape" not in (a.role, b.role))
        min_font = all((e.font_px or 0) * DISPLAY_WIDTH_PX / W >= LEGIBILITY["min_display_px"] for e in texts)
        contrast_ok = all(r >= _required(e, W) for e, r in zip(texts, ratios, strict=True))
        bait = _creative_bait(slide.headline)
        eligible = fits and inside and no_overlap and min_font and contrast_ok and not bait
        score = round(0.6 * min(min(ratios, default=0.0) / 7.0, 1.0) + 0.4 * min(head_display / 32.0, 1.0), 4)
        variants.append({"variant_id": vid, "controlled_factor": factor, "version_id": ver.version_id,
                         "background": lay.background, "headline_px": head.font_px,
                         "headline_display_px": head_display, "min_contrast": min(ratios, default=0.0),
                         "fits": fits, "inside_safe_margin": inside, "no_overlap": no_overlap, "min_font_ok": min_font,
                         "contrast_ok": contrast_ok, "misleading_signals": bait, "eligible": eligible, "score": score,
                         "layout_sha256": lay.layout_sha256})
    ok = sorted((v for v in variants if v["eligible"]), key=lambda v: (-v["score"], v["variant_id"]))
    best = ok[0] if ok else None

    def sig(lay: SlideLayout, keep: tuple[str, ...]) -> list[tuple[Any, ...]]:
        return [tuple(getattr(e, k) if k != "box" else e.box.model_dump() for k in keep) for e in lay.elements]

    base_lay = lays["cv1"]
    controlled = True
    if "cv2" in lays:  # only the headline size may differ
        controlled &= sig(lays["cv2"], ("role", "box", "text", "color")) == sig(base_lay, ("role", "box", "text",
                                                                                           "color"))
    if "cv3" in lays:  # only the colours may differ
        controlled &= sig(lays["cv3"], ("role", "box", "text", "font_px")) == sig(base_lay, ("role", "box", "text",
                                                                                             "font_px"))
    same_text = all(sig(lay, ("role", "text")) == sig(base_lay, ("role", "text")) for lay in lays.values())
    chosen = lays[best["variant_id"]] if best else base.layouts[0]
    layouts = [chosen, *base.layouts[1:]]
    assets = [base.assets[0].model_copy(update={"spec_sha256": chosen.layout_sha256}), *base.assets[1:]]
    contrast_ok = bool(base.checks.get("contrast_ok")) and bool(best and best["contrast_ok"])
    v_checks = {"cover_variant_selected": best is not None, "cover_variants_controlled": controlled,
                "cover_text_unchanged": same_text}
    checks = {**_design_checks(inp, layouts, base, contrast_ok), **v_checks}
    variants_sha = _sha({"variants": variants, "selected": best["variant_id"] if best else None})
    design_sha = _sha({"version": pick.version_id, "layouts": [x.layout_sha256 for x in layouts],
                       "prompts": [p.model_dump(mode="json") for p in base.image_prompts],
                       "concept": inp.concept_sha256, "copy": inp.copy_sha256,
                       "cover_variant": best["variant_id"] if best else None})
    reason = (f"{base.selection_reason}; cover {best['variant_id']} ({best['controlled_factor']}) selected: score "
              f"{best['score']} among {len(ok)} eligible cover variant(s) (contrast 0.6, headline size 0.4; ties by "
              "id)") if best else f"{base.selection_reason}; no eligible cover variant"
    out = CoverVariantDesignOutput(**{
        **base.model_dump(), "layouts": tuple(layouts), "assets": tuple(assets), "checks": checks,
        "design_sha256": design_sha, "selection_reason": reason, "cover_variants": tuple(variants),
        "selected_cover_variant_id": best["variant_id"] if best else None, "cover_variants_sha256": variants_sha})
    failed = _failed(checks)
    if hr.status is ResultStatus.HELD or failed:
        warn = tuple(hr.warnings) + ((f"cover variant checks failing: {failed}",) if failed else ())
        return HandlerResult(ResultStatus.HELD, out, warn, 0.0)
    return HandlerResult(hr.status, out, tuple(hr.warnings), hr.confidence)


# ---- W10 step 4: A22 C039 Creative final inspection (on top of the C033 accessibility QA) ---------------------------
class FinalInspectionQAOutput(AccessQAOutput):
    final_inspection: dict[str, Any]
    final_inspection_sha256: str


GARBLED: tuple[tuple[str, str], ...] = (
    ("replacement_character", "\ufffd"), ("control_character", r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]"),
    ("doubled_word", r"\b(\w+)\s+\1\b"), ("repeated_punctuation", r"[!?]{2,}|\.{4,}|,{2,}"),
    ("template_marker", r"[{}]|\$\{"), ("placeholder_text", r"\b(lorem|ipsum|todo|tbd|xxx|placeholder)\b"),
    ("mojibake", r"Ã.|â€"))
THIRD_PARTY_MARKS = r"[™®©]"
TEXT_ROLES = ("headline", "body", "footer", "index")


def final_inspection(rt: StepRuntime, inp: AccessQAInput) -> HandlerResult:
    """The accessibility QA (C033 handler, unchanged; refuses self-review), then a read-only final inspection of the
    layout specification: grid alignment, cropping, garbled text, typography consistency, asset binding and third-
    party marks. Any finding holds the package (QA decision HOLD), so the ready package step cannot pass it."""
    hr = accessibility_review(rt, inp)
    base: AccessQAOutput = hr.output
    W, H, m = int(inp.profile["width"]), int(inp.profile["height"]), int(inp.profile["safe_margin_px"])
    misaligned = [e.element_id for lay in inp.layouts for e in lay.elements
                  if (e.role in TEXT_ROLES and e.box.x != m)
                  or (e.role == "illustration" and e.box.x + e.box.w != W - m)]
    cropped = [e.element_id for lay in inp.layouts for e in lay.elements
               if not (e.box.x >= 0 and e.box.y >= 0 and e.box.x + e.box.w <= W and e.box.y + e.box.h <= H)]
    aspects = {p.slide_no: p.aspect for p in inp.image_prompts}
    for lay in inp.layouts:
        ill = next((e for e in lay.elements if e.role == "illustration"), None)
        if ill is not None and aspects.get(lay.slide_no) != f"{ill.box.w}:{ill.box.h}":
            cropped.append(f"{ill.element_id}:prompt_aspect")
    garbled = [{"slide_no": s.slide_no, "field": f, "issue": name}
               for s in inp.slides
               for f, txt in (("headline", s.headline), ("body", s.body), ("footer", s.footer),
                              ("index_label", s.index_label or ""), ("alt_text", s.alt_text))
               for name, pat in GARBLED if re.search(pat, txt, re.I)]
    role_of = {s.slide_no: s.role for s in inp.slides}
    sizes: dict[str, set[Any]] = {}
    weights: dict[str, set[Any]] = {}
    for lay in inp.layouts:
        for e in lay.elements:
            if e.text:
                sizes.setdefault(f"{role_of.get(lay.slide_no)}/{e.role}", set()).add(e.font_px)
                weights.setdefault(e.role, set()).add(e.weight)
    inconsistent = sorted([k for k, v in sizes.items() if len(v) > 1] + [f"weight:{k}" for k, v in weights.items()
                                                                         if len(v) > 1])
    lay_sha = {lay.slide_no: lay.layout_sha256 for lay in inp.layouts}
    unbound = [a.asset_id for a in inp.assets if lay_sha.get(a.slide_no) != a.spec_sha256]
    marks = [f"slide {s.slide_no}" for s in inp.slides
             if re.search(THIRD_PARTY_MARKS, f"{s.headline} {s.body} {s.footer} {s.alt_text}")]
    marks += [a.asset_id for a in inp.assets if a.rights.get("third_party_media")]
    f_checks = {"final_alignment_ok": not misaligned, "final_cropping_ok": not cropped,
                "final_text_not_garbled": not garbled, "final_typography_consistent": not inconsistent,
                "final_assets_bound_to_layouts": not unbound and len(inp.assets) == len(inp.layouts),
                "final_no_third_party_marks": not marks}
    detail = {"final_alignment_ok": misaligned, "final_cropping_ok": cropped,
              "final_text_not_garbled": [f"{g['slide_no']}.{g['field']}:{g['issue']}" for g in garbled],
              "final_typography_consistent": inconsistent, "final_assets_bound_to_layouts": unbound,
              "final_no_third_party_marks": marks}
    defects = list(base.defects) + [{"component": "final_inspection", "check": k, "severity": "CRITICAL",
                                     "detail": ", ".join(str(x) for x in detail[k])[:200] or k}
                                    for k, ok in f_checks.items() if not ok]
    decision: Literal["PASS", "HOLD"] = "HOLD" if base.decision == "HOLD" or not all(f_checks.values()) else "PASS"
    fi = {"checks": f_checks, "misaligned": misaligned, "cropped": cropped, "garbled": garbled,
          "typography_inconsistent": inconsistent, "unbound_assets": unbound, "third_party_marks": marks,
          "grid": {"canvas": [W, H], "margin_px": m}, "reviewer_role": inp.reviewer_role,
          "note": "read-only inspection of the layout specification; a human inspects the real export"}
    fi_sha = _sha(fi)
    checks = {**base.checks, **f_checks}
    qa_sha = _sha({"design": inp.design_sha256, "decision": decision, "defects": defects, "checks": checks,
                   "final_inspection": fi_sha})
    out = FinalInspectionQAOutput(**{**base.model_dump(), "decision": decision, "defects": tuple(defects),
                                     "checks": checks, "qa_sha256": qa_sha, "final_inspection": fi,
                                     "final_inspection_sha256": fi_sha})
    if decision == "HOLD":
        return HandlerResult(ResultStatus.HELD, out, tuple(f"{d['component']}.{d['check']}" for d in defects[:10]),
                             0.9)
    return HandlerResult(hr.status, out, tuple(hr.warnings), hr.confidence)


# ---- media: A22 C063 (W10 step 4) encoding QA of the YouTube carousel slideshow MP4 --------------------------------
class SlideshowEncodingInput(SkillModel):
    profile_key: Literal["youtube:carousel"]
    measured: MediaInfo | None = None  # inspect_bytes() of the stored MP4; None when no slideshow was rendered
    frame: tuple[int, int]  # the frame the slideshow was rendered at (request dims or the slide canvas, even)
    slides: int = Field(ge=2, le=10)
    slide_ms: int = Field(ge=1000, le=15_000)


class SlideshowEncodingOutput(SkillModel):
    rules: dict[str, Any]
    report: dict[str, Any] | None
    defects: tuple[str, ...]
    profile_frame: tuple[int, int]
    preview_scaled: bool
    playback_tested: Literal[False] = False  # container metadata only; no player runs in the sandbox
    approval_effect: Literal["NONE"] = "NONE"
    synthetic: Literal[True] = True


def slideshow_rules(inp: SlideshowEncodingInput) -> validation.MediaRules:
    prof = CREATIVE_PROFILES[inp.profile_key]
    total = inp.slides * inp.slide_ms
    return validation.MediaRules(
        rules_id="sandbox.w10.youtube_carousel_slideshow.v1", kind="video", mime_allowlist=("video/mp4",),
        width=inp.frame[0], height=inp.frame[1], aspect=str(prof["aspect"]), min_duration_ms=max(0, total - 1000),
        max_duration_ms=total + 1000, video_codecs=("h264",), audio_codecs=("aac",), status="SANDBOX",
        derived_from=("skills_creative.CREATIVE_PROFILES[youtube:carousel] (aspect)",
                      "slides x slide_ms of the render request (+/- 1 s)", "render_carousel encoder (H.264/AAC)"))


def slideshow_encoding_qa(rt: StepRuntime, inp: SlideshowEncodingInput) -> HandlerResult:
    rt.use_tool("spec validators")
    prof = CREATIVE_PROFILES[inp.profile_key]
    rules = slideshow_rules(inp)
    pf = (int(prof["width"]), int(prof["height"]))
    scaled = tuple(inp.frame) != pf
    if inp.measured is None:
        out = SlideshowEncodingOutput(rules=rules.model_dump(mode="json"), report=None,
                                      defects=("NO_RENDERED_MEDIA: no slideshow MP4 was rendered",), profile_frame=pf,
                                      preview_scaled=scaled)
        return HandlerResult(ResultStatus.HELD, out, ("nothing rendered: slideshow encoding QA needs the MP4",), 0.0)
    rt.use_tool("defect registry")
    rep = validation.validate_media(inp.measured, rules)
    defects = tuple(list(rep.violations) + [f"unverifiable: {u}" for u in rep.unverifiable])
    out = SlideshowEncodingOutput(rules=rules.model_dump(mode="json"), report=rep.model_dump(mode="json"),
                                  defects=defects, profile_frame=pf, preview_scaled=scaled)
    if defects:
        return HandlerResult(ResultStatus.HELD, out, (f"{len(defects)} slideshow encoding defect(s)",), 0.0)
    warn = (f"preview frame {inp.frame[0]}x{inp.frame[1]} is not the profile canvas {pf[0]}x{pf[1]}",) if scaled \
        else ()
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, warn + ("container metadata matches the SANDBOX slideshow "
                                                                 "rules; playback not tested; human QA required",), 0.6)


# ---- the reviewer's summary of a variant step (CentralBrain._media_summary) ----------------------------------------
def variant_summary(v: FormatVariant, out: dict[str, Any]) -> dict[str, Any]:
    base = {"format": v.fmt, "workflow_id": v.workflow_id, "step": v.step, "role_id": v.role_id,
            "capability_id": v.capability_id, "variant_of": v.default_capability_id}
    if v.capability_id == "C023":
        ident = out.get("visual_identity") or {}
        return {**base, "identity_sha256": out.get("identity_sha256"), "typeface": ident.get("typeface"),
                "palette_from_brand": not ident.get("defaulted_roles"),
                "checks": {k: out.get("checks", {}).get(k) for k in out.get("checks", {}) if k.startswith("identity_")}}
    if v.capability_id == "C024":
        g = out.get("graphic") or {}
        return {**base, "graphic_sha256": out.get("graphic_sha256"), "colourway": g.get("colourway"),
                "checks": g.get("checks", {})}
    if v.capability_id == "C033":
        rv = out.get("accessibility_review") or {}
        return {**base, "accessibility_sha256": out.get("accessibility_sha256"), "checks": rv.get("checks", {}),
                "unverifiable": rv.get("unverifiable", [])}
    if v.capability_id == "C051":
        c = out.get("shorts_cutdown") or {}
        return {**base, "cutdown_sha256": c.get("cutdown_sha256"), "duration_s": c.get("duration_s"),
                "segments": len(c.get("segments", [])), "profile": c.get("profile_id"), "checks": c.get("checks", {})}
    if v.capability_id == "C022":
        sb = out.get("storyboard") or {}
        return {**base, "storyboard_sha256": out.get("storyboard_sha256"), "frames": sb.get("frame_count"),
                "checks": sb.get("checks", {})}
    if v.capability_id == "C056":
        return {**base, "selected_cover_variant_id": out.get("selected_cover_variant_id"),
                "cover_variants_sha256": out.get("cover_variants_sha256"),
                "variants": [{k: x.get(k) for k in ("variant_id", "controlled_factor", "eligible", "score")}
                             for x in out.get("cover_variants", [])]}
    if v.capability_id == "C039":
        fi = out.get("final_inspection") or {}
        return {**base, "final_inspection_sha256": out.get("final_inspection_sha256"), "checks": fi.get("checks", {})}
    return base


# ---- registration -------------------------------------------------------------------------------------------------
def _t(name: str) -> str:
    return f"test_m40r_s6a_creative::{name}"


def _api(name: str) -> str:
    return f"test_m40r_s6a_creative_api::{name}"


W08, W09, W10, W12 = frozenset({"W08"}), frozenset({"W09"}), frozenset({"W10"}), frozenset({"W12"})
YT = frozenset({"YouTube"})
BOARD_TOOLS = frozenset({"storyboard editor", "brand style registry", "creative review"})
DESIGN_TOOLS = frozenset({"design manifest", "mobile preview"})


def s6a_implementations(base: tuple[Implementation, ...]) -> tuple[Implementation, ...]:
    """The S6A implementations; ``base`` must already hold the claims-wired W09/W08 A22 C039 (skills.py)."""
    wired = {w: next(i for i in base if (i.role_id, i.capability_id) == ("A22", "C039")
                     and i.workflows == frozenset({w}) and i.version.endswith("+b8b")) for w in ("W09", "W08")}
    return (
        Implementation("A18", "C023", W09, StoryboardInput, IdentityStoryboardOutput, BOARD_TOOLS,
                       identity_storyboard_short,
                       (_t("test_identity_storyboard_applies_brand_palette_to_every_shot"),
                        _t("test_identity_storyboard_holds_on_low_contrast_palette"),
                        _api("test_w09_brand_identity_runs_to_approval")), VERSION, uses_provider=False),
        Implementation("A18", "C023", W08, StoryboardInput, IdentityStoryboardOutput, BOARD_TOOLS,
                       identity_storyboard_long,
                       (_t("test_identity_storyboard_long_form_and_wrong_aspect_refused"),
                        _api("test_w08_brand_identity_runs_to_approval")), VERSION, uses_provider=False),
        Implementation("A20", "C024", W08 | W09, CoverInput, GraphicCoverOutput, DESIGN_TOOLS, graphic_cover,
                       (_t("test_graphic_cover_composes_inside_safe_area"),
                        _t("test_graphic_cover_holds_without_eligible_headline_or_on_low_contrast"),
                        _api("test_w09_graphic_cover_runs_to_approval"),
                        _api("test_w08_graphic_thumbnail_runs_to_approval")), VERSION, uses_provider=False),
        accessible_inspection(wired["W09"], "W09", (
            _t("test_accessibility_review_adds_recheck_to_inspection"),
            _t("test_accessibility_review_blocks_on_caption_and_flash_defects"),
            _api("test_w09_accessibility_review_runs_to_approval"))),
        accessible_inspection(wired["W08"], "W08", (
            _t("test_accessibility_review_adds_recheck_to_inspection"),
            _api("test_w08_accessibility_review_runs_to_approval"))),
        Implementation("A19", "C051", W08, LongCutInput, CutdownLongRenderManifest,
                       frozenset({"render queue", "video pipeline", "asset repository"}), shorts_cutdown,
                       (_t("test_shorts_cutdown_from_long_form_master"), _t("test_shorts_cutdown_holds_without_points"),
                        _api("test_w08_shorts_cutdown_runs_to_approval")), VERSION, platforms=YT, uses_provider=False),
        Implementation("A18", "C022", W10, ConceptInput, StoryboardConceptOutput, BOARD_TOOLS, carousel_storyboard,
                       (_t("test_carousel_storyboard_frames_the_sequence"),
                        _t("test_carousel_storyboard_refuses_static_post_and_holds_thin"),
                        _api("test_w10_carousel_storyboard_runs_to_approval")), VERSION, uses_provider=False),
        Implementation("A20", "C056", W10, DesignInput, CoverVariantDesignOutput, DESIGN_TOOLS, design_cover_variants,
                       (_t("test_cover_variants_select_one_factor_variant"),
                        _t("test_cover_variants_hold_on_bait_headline"),
                        _api("test_w10_cover_variants_run_to_approval")), VERSION, platforms=YT, uses_provider=False),
        Implementation("A22", "C039", W10, AccessQAInput, FinalInspectionQAOutput,
                       frozenset({"read-only media preview", "spec validators", "defect registry"}), final_inspection,
                       (_t("test_final_inspection_passes_clean_design"),
                        _t("test_final_inspection_holds_on_garbled_misaligned_and_unbound"),
                        _api("test_w10_final_inspection_runs_to_approval")), VERSION, uses_provider=False),
        Implementation("A22", "C063", W10, SlideshowEncodingInput, SlideshowEncodingOutput,
                       frozenset({"spec validators", "defect registry"}), slideshow_encoding_qa,
                       (_t("test_slideshow_encoding_qa_on_youtube_carousel_render"),
                        _t("test_slideshow_encoding_qa_holds_on_mismatch_and_missing_media"),
                        _api("test_api_youtube_carousel_slideshow_runs_encoding_qa")), VERSION, platforms=YT,
                       uses_provider=False),
        Implementation("A43", "C030", W12, ClearanceInput, ClearanceOutput, frozenset({"rights and license registry"}),
                       music_clearance,
                       (_t("test_whatsapp_motion_audio_clearance_runs_in_production"),
                        _t("test_whatsapp_motion_cleared_narration_needs_human_only"),
                        _api("test_api_whatsapp_motion_production_clears_the_audio")), VERSION, uses_provider=False),
    )


__all__ = ["A11Y_EXTRA", "A11Y_STEPS", "CoverVariantDesignOutput", "CutdownLongRenderManifest",
           "FinalInspectionQAOutput", "GraphicCoverOutput", "IdentityStoryboardOutput", "SlideshowEncodingInput",
           "SlideshowEncodingOutput", "StoryboardConceptOutput", "a11y_extras", "accessibility_recheck",
           "s6a_implementations", "slideshow_rules", "variant_summary"]
