"""Professional composition of a structured brief (Mission 41 Lane C, operator-approved beyond RC4; sandbox, pre-T00).

``produce_brief(ctx, brief)`` renders every unit of a ``StructuredCreativeBrief`` on the media worker
(``creative_render`` job, ``media_job_exec``). It reuses the existing machinery and adds the layered composition:

* Pages come from ``html.page_html`` (eight layout families, brand palette, embedded licensed fonts, procedural
  artwork stand-in, verified chart SVG). Each page is rendered ONCE per aspect in one Chromium session
  (``render.render_pages``) as separate layers: background, artwork, surface, chart, typography (+ furniture).
* Statics, carousel slides and thumbnails are composited from those layer images (Pillow alpha compositing, the DOM
  stacking order) and checked against a full render of the same page (``layer_consistency``). A repair can re-render
  ONE layer and composite it with the stored others (``reuse``).
* Videos: each unit is a scene. The plate (background + artwork) drifts slowly, surfaces fade in, the verified chart
  draws itself (progress frames), typography slides in with the brief's motion language, a presenter unit gets the
  mock provider's presenter placeholder in a reserved window with a lower third. Scenes are timed by the composer's
  ``build_storyboard`` and joined with its transitions (``compose.join_clips``); narration placeholder (a SYNTHETIC
  timing guide, not speech: no TTS here) and a SYNTHETIC music bed with rights are mixed with side-chain ducking and
  loudness normalisation (``render.audio.assemble``); captions come from ``compose.narration_cues``; the final encode
  and the technical validation are the composer's (``final_encode``, ``checks.validate_video``).
* Every output goes through the brand's media store (local, S3 or Cloudinary: ``ctx.store``), is synthetic, publish
  BLOCKED, approval effect NONE, with a rights manifest. Numbers on screen come only from the brief's verified
  calculation; the rendered text and chart labels are reported for QC (``qc.py``).
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from brain_nexus.media.creative import LANE
from brain_nexus.media.creative import artwork as art
from brain_nexus.media.creative import charts as ch
from brain_nexus.media.creative import dataset as dset
from brain_nexus.media.creative import director as DR
from brain_nexus.media.creative import edit as ED
from brain_nexus.media.creative import fonts as fnt
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import provider_media as PM
from brain_nexus.media.creative import illustration as ill
from brain_nexus.media.creative import language as lang
from brain_nexus.media.creative import motion as MO
from brain_nexus.media.creative import photo as PH
from brain_nexus.media.creative import real as RL
from brain_nexus.media.creative import render as R
from brain_nexus.media.creative import sound as SND
from brain_nexus.media.creative import speech as SP
from brain_nexus.media.creative import stamp
from brain_nexus.media.creative import stills as ST
from brain_nexus.media.creative import storyboard as BOARD
from brain_nexus.media.creative import watch as W
from brain_nexus.media.creative.brief import (
    NARRATION_WPS,
    VOICED_FORMATS,
    ContentUnit,
    StructuredCreativeBrief,
    timed_text,
)
from brain_nexus.media.creative.design import TYPE_SCALES
from brain_nexus.media.creative.formats import FRAMES, THUMB_FRAMES, safe_zone
from brain_nexus.media.creative.layouts import LAYOUT_VERSION

LAYERS = ("background", "artwork", "surface", "chart", "typography")
LAYER_SHOT = {"background": ["background"], "artwork": ["artwork"], "surface": ["surface"], "chart": ["chart"],
              "typography": ["typography", "furniture"]}
CHART_FRAMES = 12  # chart reveal: 12 progress frames at 15 fps (0.8 s), then held
BUILD_FRAMES, BUILD_FPS = 14, 15  # the picture's build-up (about one second), then held
VIDEO_KINDS = {k: {"voice": k in VOICED_FORMATS, "captions": k in VOICED_FORMATS, "wps": NARRATION_WPS[k]}
               for k in ("motion_graphic", "faceless_short", "presenter_short", "hybrid_short", "longform_education")}
MOTION = {"measured": {"in_s": 0.5, "slide": 36}, "kinetic": {"in_s": 0.3, "slide": 64},
          "editorial": {"in_s": 0.7, "slide": 0}}
PRESENTER = {"name": "Synthetic presenter", "role": "Mock provider placeholder: no avatar, no AI video"}
AI_PRESENTER = {"name": "AI presenter", "role": "AI-generated avatar"}  # disclosed on screen
FIXTURE_PRESENTER = {"name": "Test fixture", "role": "Drawn stand-in, no AI video"}
AI_BADGE = "Includes AI-generated media"
BADGE_SPOKEN_PX = H.FINE_VIDEO_PX  # the AI voice or presenter line, readable on a phone


class CreativeProductionError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.details = code, message[:600], details or {}


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _even(v: float) -> int:
    n = max(2, int(round(v)))
    return n - (n % 2)


def frame_for(brief: StructuredCreativeBrief, aspect: str, *, scale: int = 1, thumbnail: bool = False
              ) -> tuple[int, int]:
    w, h = (THUMB_FRAMES if thumbnail else FRAMES)[aspect]
    return _even(w / scale), _even(h / scale)


def _safe(brief: StructuredCreativeBrief, aspect: str, frame: tuple[int, int], *, thumbnail: bool) -> dict[str, int]:
    z = safe_zone(aspect, frame, thumbnail=thumbnail, brand_id=brief.brand_id)
    return {k: int(z[k]) for k in ("top_px", "bottom_px", "left_px", "right_px")}


def ai_presenter(language: str) -> dict[str, str]:
    return AI_PRESENTER if language != "hi" else {"name": lang.label("hi", "ai_presenter"),
                                                  "role": lang.label("hi", "ai_avatar")}


def ai_badge(language: str) -> str:
    return AI_BADGE if language != "hi" else lang.label("hi", "ai_badge")


def ai_disclosure(brief: StructuredCreativeBrief, media: PM.ProviderMedia) -> dict[str, Any] | None:
    """What a piece with provider media has to tell its audience, in its language: a short line on every frame
    (``on_screen``) and a sentence for the caption or description of the post (``caption``, also written into the video
    file). The providers' terms ask for it wherever a voice or a presenter is generated, finance above all. A test
    fixture is no AI media: it carries its own mark (``stamp``) and never this line."""
    if media.fixture:
        return None
    roles = [r for r in ("artwork", "narration", "presenter") if media.of(r)]  # type: ignore[arg-type]
    if not roles:
        return None
    key = "ai_presenter_voice" if "presenter" in roles else "ai_voice_visuals" if roles == ["artwork", "narration"] \
        else "ai_voice" if "narration" in roles else "artwork"
    t = brief.audience.language
    return {"roles": roles, "language": t, "on_screen": ai_badge(t) if key == "artwork" else lang.label(t, key),
            "caption": lang.label(t, f"tell_{key}"), "spoken": key != "artwork",
            "platform_flag": "altered_or_synthetic_content"}


def presenter_framing(unit: ContentUnit, n: int) -> str:
    """How a presenter without a real clip stands in a tall frame. ``lead``: large and edge to edge, for the opening and
    the last word; ``aside``: small, beside the headline, so that the content gets the frame; ``card``: the window above
    the content. Two scenes next to each other never have the same one."""
    if unit.index == 0 or unit.index == n - 1:
        return "lead"
    return "aside" if unit.index % 2 else "card"


def presenter_window(aspect: str, frame: tuple[int, int], safe: dict[str, int], framing: str = "card") -> dict[str, int]:
    w, h = frame
    if aspect == "16:9":
        pw = int(w * 0.34)
        return {"x": w - safe["right_px"] - pw, "y": safe["top_px"] + int(h * 0.04), "w": pw,
                "h": int((h - safe["top_px"] - safe["bottom_px"]) * 0.86)}
    # a vertical frame: the presenter is the subject (head and shoulders, name tag below the face). The window may start
    # above the platform's text-safe top: it holds a picture, and its name tag sits at its lower edge
    if framing == "lead":
        return {"x": 0, "y": 0, "w": w, "h": 2 * int(h * 0.215)}
    if framing == "aside":
        pw = int(w * 0.42)
        return {"x": w - safe["right_px"] - pw, "y": int(h * 0.07), "w": pw, "h": int(h * 0.255)}
    pw = int(w * 0.86)
    return {"x": (w - pw) // 2, "y": int(h * 0.045), "w": pw, "h": int(h * 0.325)}


def unit_scenes(brief: StructuredCreativeBrief) -> list[str | None]:
    """The concept illustration of every unit, from the brief's own words (a pure function: nothing is stored)."""
    if brief.topic_key == "supplied_data":  # a row name ("Health") is not the subject: only the title counts
        title = f"{brief.topic}. {brief.messaging.hook}"
        lead = ill.match_scene(title)
        lead = lead if lead and lead not in ill.DIAGRAMS else "magnifier"
        rest = [s for s in ("magnifier", "scale", "calendar", "compass", "globe", "bulb") if s != lead]
        return [([lead, *rest] * 5)[u.index] for u in brief.units]
    hi = brief.audience.language == "hi"  # the picture search knows English words: Hindi ones get their gloss

    def en(text: str) -> str:
        return f"{text} {lang.gloss(text)}" if hi else text
    own = [(u.role, en(" ".join((u.headline, u.body, *u.points[:2], u.fact)))) for u in brief.units]
    return ill.scenes_for(en(brief.topic), own, topic_key=brief.topic_key,
                          hint=en(f"{brief.messaging.hook} {brief.messaging.key_message}"))


THUMB_CHARS = 36


def thumb_line(brief: StructuredCreativeBrief) -> str:
    """The thumbnail's line: a short one, never a cut sentence. A number-led hook keeps its verified figure; a supplied
    script offers its own whole sentences or clauses, then the topic's name."""
    from brain_nexus.media.creative.playbook import TOPICS

    lead = brief.units[0].headline.strip()
    if lang.visible_len(lead) <= THUMB_CHARS or (brief.messaging.hook_pattern == "number_led" and len(lead) <= 54):
        return lead
    topic = TOPICS.get(brief.topic_key)
    if topic is not None and topic.shorts and brief.messaging.copy_source == "sandbox_playbook":
        return topic.shorts[int(brief.brief_sha256[:4] or "0", 16) % len(topic.shorts)]
    parts = [p.strip() for x in (lead, brief.messaging.hook, brief.messaging.takeaway)
             for p in re.split(r"(?<=[.?!:;।])\s+", x) if p.strip()]
    fits = [p.rstrip(":;") for p in parts if lang.visible_len(p) <= THUMB_CHARS and len(p.split()) >= 3]
    return next(iter(fits), None) or (brief.topic if len(brief.topic) < len(lead) else lead)


def _begins_with(speech: str, line: str) -> bool:
    """The speech opens with this line (small words and signs aside)."""
    a, b = ([t for t in re.split(r"[^\w\u0900-\u097f]+", x.casefold()) if t] for x in (speech, line))
    return bool(b) and a[:len(b)] == b


def page_spec(brief: StructuredCreativeBrief, unit: ContentUnit, aspect: str, frame: tuple[int, int], *,
              video: bool = False, thumbnail: bool = False, counter: str = "", overrides: dict[str, Any] | None = None,
              media: PM.ProviderMedia | None = None, reserve_bottom_px: int = 0, wide_clip: bool = False,
              cut: bool = False) -> tuple[H.PageSpec, ch.ChartRender | None, dict[str, int] | None]:
    """The page of one unit at one frame (``overrides``: repair adjustments, e.g. ``type_scale``, ``art_seed``,
    ``max_lines``; ``reserve_bottom_px``: the caption strip a video page keeps free; ``wide_clip``: the presenter was
    filmed wider than tall; ``cut``: the unit's picture takes over from the presenter for a while)."""
    ov = overrides or {}
    w, h = frame
    safe = _safe(brief, aspect, (w, h), thumbnail=thumbnail)
    safe["bottom_px"] += reserve_bottom_px
    window, framing = None, ""
    tongue = brief.audience.language
    real_clip = media is not None and unit.unit_id in media.of("presenter")
    tall = video and unit.presenter and real_clip and aspect != "16:9"
    # a wide clip fills a tall frame only at half its sharpness: it gets the upper part, unless a person wants it cropped
    framed = tall and wide_clip and ov.get("presenter_look") != "full"
    full = tall and not framed
    top_safe = safe["top_px"]
    if full:  # the clip fills the frame; the window is the part its face needs
        a, b = PH.FACE_ZONE
        window = {"x": round(w * 0.14), "y": round(h * (a + 0.12)), "w": round(w * 0.72), "h": round(h * (b - a - 0.12))}
        safe = {**safe, "top_px": round(h * b)}
    elif framed:
        window = {"x": 0, "y": 0, "w": w, "h": 2 * round(h * PH.FRAMED_TOP / 2)}
        safe = {**safe, "top_px": window["h"] + round(0.018 * h)}
    elif video and unit.presenter:
        framing = presenter_framing(unit, len(brief.units))
        window = presenter_window(aspect, (w, h), safe, framing)
        if aspect == "16:9":
            safe = {**safe, "right_px": w - window["x"] + int(0.03 * w)}
        else:
            safe = {**safe, "top_px": window["y"] + window["h"] + int(0.02 * h)}
    pres_v = window is not None and aspect != "16:9"
    pal = brief.visual.palette
    scale = TYPE_SCALES[ov.get("type_scale") or brief.visual.design.type_scale]
    calc = brief.calculation
    chart = None
    draw = None
    u = min(w, h) / 1080.0
    if unit.chart and calc is not None and not pres_v:  # beside a presenter the figure is the hero, not a chart
        chart = ch.chart_for(calc, pal, int(936 * u) or 2, int(520 * u) or 2, unit_px=u)
        big = u * (1.37 if video else 1.0)  # the axis has to be read on a phone

        def draw(bw: int, bh: int) -> str:
            return ch.chart_for(calc, pal, max(bw, 2), max(bh, 2), unit_px=big, hero=unit.figure).svg
    seed = f"{brief.brief_id}|{unit.unit_id}|{aspect}|{ov.get('art_seed', 0)}"
    shown = media.artwork_for(brief, unit.index, int(ov.get("art_seed", 0))) if media is not None else None
    image = shown.art if shown is not None else None
    svg = ("" if image is not None else art.stand_in_svg(brief.visual.artwork.style, pal, max(2, w // 2), max(2, h // 2), seed=seed))
    scenes = [] if image is not None else unit_scenes(brief)
    scene = ill.another(scenes[unit.index], int(ov.get("art_seed", 0)), topic_key=brief.topic_key) \
        if unit.index < len(scenes) else None
    ratios: dict[tuple[str, str], float] = {}
    if calc is not None and calc.series:
        top = max((abs(v) for _x, v in calc.series[0].points), default=0) or 1.0
        ratios = {(str(x), dset.point_text(calc, v)): v / top
                  for x, v in calc.series[0].points}
    fixture = media is not None and media.fixture
    who = FIXTURE_PRESENTER if fixture else ai_presenter(tongue) if real_clip else PRESENTER
    told = ai_disclosure(brief, media) if media is not None else None
    spoken = not thumbnail and (told["spoken"] if told is not None else fixture and video and brief.format_key in VOICED_FORMATS)  # a thumbnail has no voice
    chip = lang.label(tongue, "fixture_spoken" if spoken else "fixture") if fixture else ("" if media is not None and media.drawn else H.PageSpec.badge) \
        if told is None else told["on_screen"] if spoken else ai_badge(tongue)
    # supplied data is quoted in the words too: its source and date stand on every page
    shows_fig = isinstance(calc, dset.SourcedDataset) or bool(unit.figure or unit.milestones or unit.chart or any(s.figure for s in unit.sides))
    disclosure = next((d.text for d in brief.disclaimers if d.kind == "calculation"), "") if shows_fig else ""
    finance_d = next(d.text for d in brief.disclaimers if d.kind in ("finance", "category"))
    if not disclosure and not thumbnail:
        disclosure = next((d.text for d in brief.disclaimers if d.kind == "source"), "")
    if not disclosure and not thumbnail and scene in ill.DIAGRAMS:
        disclosure = ill.DIAGRAM_NOTE
    # required sentences in the approved wording of the piece's language; without one the check holds the piece
    disclosure, finance_d = lang.shown(tongue, disclosure), lang.shown(tongue, finance_d)
    thin = thumbnail  # a thumbnail carries one message: kicker, headline, the hero figure and step titles only
    # a presenter scene in a vertical frame: the presenter speaks the explanation, so the card below the window keeps
    # the headline and ONE supporting element (no kicker or body copy, three items, four milestones, cell titles)
    points, cells, miles = list(unit.points), [H.Cell(a, b) for a, b in unit.cells], list(unit.milestones)
    sides = [H.Side(sd.label, sd.figure, sd.caption, list(sd.points), sd.ratio) for sd in unit.sides]
    body = "" if thin else unit.body
    headline, highlight = (thumb_line(brief), "") if thin and unit.index == 0 else (unit.headline, unit.highlight)
    if headline == unit.headline:
        highlight = unit.highlight
    if thin:
        cells = [H.Cell(c.title, "") for c in cells]
    if tall:
        body = unit.body if unit.role == "takeaway" else ""
        if len(miles) > 4:
            miles = [miles[0], miles[-1]]
    elif pres_v:
        body = unit.body if unit.role == "takeaway" else ""
        points, cells = points[:3], [H.Cell(c.title, "") for c in cells[:4]]
        if len(miles) > 4:
            k = len(miles) - 1
            miles = [miles[i] for i in sorted({0, round(k / 3), round(2 * k / 3), k})]
        sides = [H.Side(sd.label, sd.figure, "", [] if sd.figure else sd.points[:2], sd.ratio) for sd in sides]
    spec = H.PageSpec(
        unit_id=unit.unit_id, width=w, height=h, safe=safe, palette=pal, scale=scale,
        fonts=fnt.resolve(brief.brand_id), family=unit.layout_family, composition=unit.composition,
        brand_name=media.brand_name if media is not None else "", logos=media.logos if media is not None else (),
        kicker="" if pres_v else unit.kicker, headline=headline, highlight=highlight, body=body,
        points=[] if thin else points, cells=cells,
        figure=unit.figure, figure_label=unit.figure_label,
        figure_caption="" if (thin or pres_v) else unit.figure_caption, sides=sides,
        myth=unit.myth, fact=unit.fact, milestones=[tuple(m) for m in miles],  # type: ignore[misc]
        chart_svg=chart.svg if chart else "", chart_draw=draw, artwork_svg=svg, scene=scene, language=tongue,
        image=image, variant=shown.variant if shown is not None else 0, presenter_full=full, presenter_framed=framed, cut=cut,
        cards=image is not None and not video, borrowed=shown is not None and (shown.source == "borrowed" or (
            shown.source == "whole_piece" and 0 < unit.index < len(brief.units) - 1)),
        deep=unit.role in ("cover", "takeaway") or unit.layout_family == "typographic_poster",
        half=bool(ov.get("words_off")) or PH.static_arrangement(unit, kind=brief.format_kind, thumb=thumbnail) == "half",
        words_off=bool(ov.get("words_off")), type_k=float(ov.get("type_k") or 1.0),
        saves=unit.role == "takeaway" and brief.format_kind == "carousel",
        top_safe=top_safe, headline_spoken=_begins_with(unit.narration, headline),
        cell_scenes=ill.spots_for([f"{a}. {b}" for a, b in unit.cells], topic_key=brief.topic_key) if scene else [],
        side_scenes=[ill.match_scene(f"{sd.label}. {' '.join(sd.points)}") for sd in unit.sides] if scene else [],
        milestone_ratio=[ratios[tuple(m)] for m in miles] if all(tuple(m) in ratios for m in miles) else [],
        flip=(unit.index + int(ov.get("art_seed", 0)) + int(brief.brief_sha256[:2] or "0", 16)) % 2 == 1, artwork_tones=image.tones if image is not None
        else (), badge=chip,
        badge_px=H.FINE_COVER_PX if thumbnail and aspect == "16:9" else BADGE_SPOKEN_PX if spoken or video or (
            thumbnail and aspect == "9:16") else 17.0, disclaimer=finance_d,
        source_line=disclosure,
        counter=counter, video=video, presenter=window, framing=framing if window is not None and aspect != "16:9" else "",
        lower_third=(who["name"], who["role"]) if window and not tall else None,  # the AI line above the fine print says it
        max_lines=dict(ov.get("max_lines") or {}), thumb=thumbnail)
    return spec, chart, window


def _shots_static() -> list[R.Shot]:
    out = [R.Shot(id="full")]
    for name in LAYERS:
        out.append(R.Shot(id=f"layer_{name}", layers=LAYER_SHOT[name], transparent=name != "background"))
    return out


def composite(layers: dict[str, bytes], names: tuple[str, ...] = LAYERS[1:]) -> bytes:
    """Alpha-composite the layer PNGs in DOM stacking order (background is opaque)."""
    from PIL import Image

    base = Image.open(io.BytesIO(layers["background"])).convert("RGBA")
    for name in names:
        im = Image.open(io.BytesIO(layers[name])).convert("RGBA")
        if im.size != base.size:
            raise CreativeProductionError("LAYER_SIZE_MISMATCH", f"layer {name} is {im.size}, frame {base.size}")
        base = Image.alpha_composite(base, im)
    buf = io.BytesIO()
    base.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def layer_consistency(composited: bytes, full: bytes) -> float:
    """Mean absolute RGB difference (0..255) between the layer composite and the one-pass render."""
    from PIL import Image, ImageChops, ImageStat

    a = Image.open(io.BytesIO(composited)).convert("RGB")
    b = Image.open(io.BytesIO(full)).convert("RGB")
    if a.size != b.size:
        return 255.0
    return round(sum(ImageStat.Stat(ImageChops.difference(a, b)).mean) / 3, 3)


def layer_strong_diff(composited: bytes, full: bytes, threshold: int = 48) -> float:
    """Share (%) of pixels whose largest channel difference exceeds ``threshold``: a missing or misplaced element
    shows here; soft blurred artwork composited from a transparent layer only moves the mean slightly."""
    from PIL import Image, ImageChops

    a = Image.open(io.BytesIO(composited)).convert("RGB")
    b = Image.open(io.BytesIO(full)).convert("RGB")
    if a.size != b.size:
        return 100.0
    d = ImageChops.difference(a, b)
    r, g, bl = d.split()
    m = ImageChops.lighter(ImageChops.lighter(r, g), bl).point(lambda v: 255 if v > threshold else 0)
    hist = m.histogram()
    return round(100.0 * hist[255] / max(1, a.size[0] * a.size[1]), 4)


def dhash(png: bytes, size: int = 8) -> str:
    """64-bit difference hash (perceptual near-duplicate check across a batch)."""
    from PIL import Image

    im = Image.open(io.BytesIO(png)).convert("L").resize((size + 1, size))
    px = im.tobytes()  # mode L: one byte per pixel, row-major (getdata is deprecated in Pillow)
    bits = "".join("1" if px[r * (size + 1) + c] > px[r * (size + 1) + c + 1] else "0"
                   for r in range(size) for c in range(size))
    return f"{int(bits, 2):016x}"


def _overlaps(a: dict[str, float], b: dict[str, float], tol: float = 2.0) -> bool:
    return (a["x"] + tol < b["x"] + b["w"] and b["x"] + tol < a["x"] + a["w"] and a["y"] + tol < b["y"] + b["h"]
            and b["y"] + tol < a["y"] + a["h"])


def empty_share(png: bytes, frame: tuple[int, int], safe: dict[str, int]) -> float:
    """The largest empty rectangle inside the platform-safe area, as a share of that area (measured on the finished
    picture: a cell is empty when it holds one flat colour)."""
    from PIL import Image

    im = Image.open(io.BytesIO(png)).convert("L")
    im = im.crop((safe["left_px"], safe["top_px"], frame[0] - safe["right_px"], frame[1] - safe["bottom_px"]))
    cols = 24
    rows = max(8, round(cols * im.height / im.width))
    im = im.resize((cols * 6, rows * 6), Image.Resampling.BOX)
    px = im.load()
    heights, best = [0] * cols, 0
    for r in range(rows):
        for c in range(cols):
            v = [px[c * 6 + i, r * 6 + j] for i in range(6) for j in range(6)]
            heights[c] = heights[c] + 1 if max(v) - min(v) <= 6 else 0
        for c in range(cols):
            low = heights[c]
            for k in range(c, cols):
                low = min(low, heights[k])
                if not low:
                    break
                best = max(best, low * (k - c + 1))
    return round(best / (rows * cols), 3)


def _css_colour(c: str) -> str | None:
    v = re.findall(r"[\d.]+", c or "")
    return "#%02X%02X%02X" % tuple(min(255, round(float(x))) for x in v[:3]) if len(v) >= 3 else None


def grounds_contrast(m: dict[str, Any], grounds: list[tuple[bytes, frozenset[str] | None]]) -> list[dict[str, Any]]:
    """``text_contrast`` when some words stand on another picture than the rest: the first ground is for all words that
    no later one names."""
    named = frozenset().union(*(g[1] for g in grounds if g[1] is not None))
    out: list[dict[str, Any]] = []
    for png, ids in grounds:
        els = [e for e in m.get("elements", []) if (e["id"] in ids if ids is not None else e["id"] not in named)]
        out += text_contrast({"elements": els}, png)
    return out


def text_contrast(m: dict[str, Any], under: bytes) -> list[dict[str, Any]]:
    """The contrast every text really has: its colour against the lighter and darker pixels under its box in the
    finished picture without the words (``under``). The name tag carries its own field and is left out."""
    from PIL import Image

    from brain_nexus.media.creative.palette import contrast

    im = Image.open(io.BytesIO(under)).convert("RGB")
    out = []
    for e in m.get("elements", []):
        b, ink = e.get("box"), _css_colour(e.get("color", ""))
        if not e.get("chars") or e.get("role") == "svg_text" or e["id"] == "lower_third" or not b or ink is None:
            continue
        box = (max(0, int(b["x"])), max(0, int(b["y"])), min(im.width, int(b["x"] + b["w"]) + 1),
               min(im.height, int(b["y"] + b["h"]) + 1))
        if box[2] - box[0] < 2 or box[3] - box[1] < 2:
            continue
        raw = im.crop(box).resize((40, 40), Image.Resampling.BOX).tobytes()
        px = sorted((tuple(raw[i:i + 3]) for i in range(0, len(raw), 3)),
                    key=lambda c: 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2])
        # a bullet or a rule inside the box is not the field the words stand on: the outer 8 % at both ends are left out
        ends = [px[round((len(px) - 1) * q)] for q in (0.08, 0.5, 0.92)]
        out.append({"id": e["id"], "ratio": min(contrast(ink, "#%02X%02X%02X" % c) for c in ends),
                    "font_px": e.get("font_px")})
    return out


def _on_subject(text_els: list[dict[str, Any]], placed: list[dict[str, Any]],
                only: frozenset[str] | None = None) -> list[dict[str, Any]]:
    """The words that run over the subject of the picture, with the share of the subject they cover."""
    out = []
    for q in placed:
        f = q.get("subject") if q.get("el") == "artwork" else None
        if not f or f["w"] <= 0 or f["h"] <= 0:
            continue
        for e in text_els:
            b = e.get("ink")
            if not b or e["id"] in ("disclaimer", "source", "badge", "counter", "lower_third") or (
                    only is not None and e["id"] not in only):
                continue
            ox = min(f["x"] + f["w"], b["x"] + b["w"]) - max(f["x"], b["x"])
            oy = min(f["y"] + f["h"], b["y"] + b["h"]) - max(f["y"], b["y"])
            if ox > 0 and oy > 0:
                out.append({"id": e["id"], "share": round(ox * oy / (f["w"] * f["h"]), 3)})
    return out


def _beside_picture(m: dict[str, Any], text_els: list[dict[str, Any]], placed: list[dict[str, Any]]) -> float | None:
    """How much of the height beside an upright picture the words take; None: no words stand beside one."""
    words = [e["ink"] for e in text_els if e.get("ink") and e["id"] not in ("disclaimer", "source", "badge", "counter")]
    boxes = [e["box"] for e in m.get("elements", []) if e.get("layer") in ("surface", "chart") and e.get("box")
             and e["box"]["h"] > 60 and e["id"] not in ("split_bar", "footer_rule")]
    q = next((q["box"] for q in placed if q.get("el") == "artwork"), None)
    if q is None or not words or q["h"] < 1.2 * q["w"]:
        return None
    if any(min(b["x"] + b["w"], q["x"] + q["w"]) - max(b["x"], q["x"]) > 4 for b in words):
        return None
    spans = sorted((max(b["y"], q["y"]), min(b["y"] + b["h"], q["y"] + q["h"])) for b in (*words, *boxes))
    total, end = 0.0, q["y"]
    for a, b in spans:
        total, end = total + max(0.0, b - max(a, end)), max(end, b)
    return round(total / q["h"], 3)


def _metrics_summary(m: dict[str, Any], chart: ch.ChartRender | None, safe: dict[str, int],
                     frame: tuple[int, int], window: dict[str, int] | None = None, *,
                     under: bytes | list[tuple[bytes, frozenset[str] | None]] | None = None,
                     placed: list[dict[str, Any]] | None = None,
                     on_picture: frozenset[str] | None = None) -> dict[str, Any]:
    """``safe``: the PLATFORM safe zone (UI overlays) every text must stay inside; ``window``: a presenter window no
    layout text may cover (its own lower third excepted)."""
    els = m.get("elements", [])
    text_els = [e for e in els if e.get("chars") and e.get("role") != "svg_text"]
    over = [e["id"] for e in text_els if window and e.get("box") and e["id"] != "lower_third"
            and e["id"] not in (on_picture or ())
            and _overlaps(e["box"], {"x": window["x"], "y": window["y"], "w": window["w"], "h": window["h"]})]
    x0, y0 = safe["left_px"], safe["top_px"]
    x1, y1 = frame[0] - safe["right_px"], frame[1] - safe["bottom_px"]
    outside_safe = [e["id"] for e in text_els if e.get("box") and (
        e["box"]["x"] < x0 - 2 or e["box"]["y"] < y0 - 2 or e["box"]["x"] + e["box"]["w"] > x1 + 2
        or e["box"]["y"] + e["box"]["h"] > y1 + 2) and e.get("layer") != "artwork"]
    svg = next((e for e in els if e.get("role") == "svg_text"), None)
    pics = m.get("pictures") or []
    on_pic = sorted({e["id"] for e in text_els if e.get("box") and e["id"] != "lower_third"
                     for p in pics if _overlaps(e["box"], p, 6.0)})
    return {
        "texts": [{"id": e["id"], "role": e.get("role"), "layer": e.get("layer"), "font_px": e.get("font_px"),
                   "lines": e.get("lines"), "max_lines": e.get("max_lines"), "fit_scale": e.get("fit_scale"),
                   "fit_ok": e.get("fit_ok"), "overflow": e.get("overflow"), "fallback": e.get("fallback"),
                   "box": e.get("box"), "text": (e.get("text") or "")[:400]} for e in text_els],
        "svg_text": (svg or {}).get("text", ""), "svg_fallback": (svg or {}).get("fallback", []),
        "fit_boxes": m.get("fit_boxes", []), "collisions": m.get("collisions", []), "chart_collisions": m.get("chart_collisions", []),
        "moving_collisions": m.get("moving_collisions", []),
        "charts": m.get("charts", []), "outside_frame":
            m.get("outside", []), "clipped": m.get("clipped", []), "torn": m.get("torn", [])[:6], "outside_safe": outside_safe,
        "presenter_overlap": over, "picture": {"scene": pics[0]["scene"] if pics else None, "text_over": on_pic},
        "artwork": m.get("artwork", []), "photo": placed or [],
        "contrast": [] if under is None else grounds_contrast(m, under if isinstance(under, list) else [(under, None)]),
        "beside_picture": _beside_picture(m, text_els, placed or []),
        "struck": [e["id"] for e in text_els if e.get("struck")],
        "on_subject": _on_subject(text_els, placed or [], on_picture),
        "fonts_ready": m.get("fonts_ready"), "safe": safe, "frame": list(frame),
        "chart": None if chart is None else {"kind": chart.kind, "series": chart.series,
                                             "axis_labels": chart.axis_labels, "end_labels": chart.end_labels,
                                             "calc_id": chart.calc_id, **({"params": chart.params} if chart.kind.startswith("diagram:") else {})}}


# ---- statics, carousels, thumbnails ----------------------------------------------------------------------------
def _portrait(media: PM.ProviderMedia, work: Path) -> bytes | None:
    """One sharp frame of the piece's own presenter for its cover: the first clip, a moment into the first words."""
    from brain_nexus.media.creative import head as HD
    from brain_nexus.media.render import video as rvideo

    first = next(iter(media.of("presenter").values()), None)
    if first is None:
        return None
    folder = work / "portrait"
    folder.mkdir(parents=True, exist_ok=True)
    clip = folder / "clip.mp4"
    clip.write_bytes(media.data[first.asset_sha256])
    part = HD.picture_box(clip, folder)
    shown = clip if part == ED.WHOLE else ED._without_bars(clip, part)
    return rvideo.poster_frame(shown, at_ms=900, out_name="portrait.png").read_bytes()


def render_statics(ctx: Any, out: Any, brief: StructuredCreativeBrief, *, aspects: tuple[str, ...], scale: int,
                   thumbnail: bool, work: Path, overrides: dict[str, dict[str, Any]] | None = None,
                   reuse: dict[str, dict[str, str]] | None = None, only_layers: dict[str, list[str]] | None = None,
                   media: PM.ProviderMedia | None = None, direction: Any = None) -> list[dict[str, Any]]:
    """Render every unit at every aspect; ``reuse[page_id][layer] = sha`` keeps stored layers (component repair:
    ``only_layers[page_id]`` lists the layers that are re-rendered)."""
    from brain_nexus.media.composer import checks

    overrides, reuse, only_layers = overrides or {}, reuse or {}, only_layers or {}
    pages, meta = [], {}
    n = len(brief.units)
    person = _portrait(media, work) if direction is not None and media is not None else None
    for unit in brief.units:
        for a in aspects:
            fr = frame_for(brief, a, scale=scale, thumbnail=thumbnail)
            counter = f"{unit.index + 1}/{n}" if brief.format_kind == "carousel" else ""
            spec, chart, _w = page_spec(brief, unit, a, fr, thumbnail=thumbnail, counter=counter,
                                        overrides=overrides.get(unit.unit_id), media=media)
            pid = f"{unit.unit_id}_{a.replace(':', 'x')}"
            if ST.wanted(brief, unit):
                ov = overrides.get(unit.unit_id) or {}
                scene = direction.of(unit.unit_id) if direction is not None else None
                spec = ST.direct(spec, brief, unit, presenter=person, category=direction.category_key if direction is not None else "",
                                 params=(scene.params or None) if scene is not None else None, art_seed=int(ov.get("art_seed", 0)),
                                 diagram=scene.diagram if scene is not None else "")
            html = H.page_html(spec)
            if (still := ST.of(spec)) is not None and still.diagram:  # setting the page may change or drop the diagram
                chart = ch.ChartRender("", f"diagram:{still.diagram}", [still.diagram], params=still.params)
            pages.append(R.Page(id=pid, html=html, width=fr[0], height=fr[1], shots=_shots_static()))
            meta[pid] = (unit, a, fr, chart, spec.safe, list(spec.placed))
    res = R.render_pages(pages, work)
    outputs = []
    for pid, (unit, a, fr, chart, safe, placed) in meta.items():
        pr = res[pid]
        layers: dict[str, bytes] = {}
        rendered: list[str] = []
        for name in LAYERS:
            keep = reuse.get(pid, {}).get(name)
            if keep and name not in only_layers.get(pid, LAYERS):
                layers[name] = ctx.store.get(ctx.tenant_id, ctx.brand_id, keep)  # hash-verified read
            else:
                layers[name] = pr.png(f"layer_{name}")
                rendered.append(name)
        final = composite(layers)
        full_png = pr.png("full")
        diff = layer_consistency(final, full_png)
        strong = layer_strong_diff(final, full_png)
        layer_assets = {name: out.put(f"layer:{name}", data, label=f"{brief.brief_id} {pid} layer {name}",
                                      kind="png")["asset_sha256"] for name, data in layers.items()}
        role = "thumbnail" if thumbnail else ("slide" if brief.format_kind == "carousel" else "static")
        bare = final  # what the measurements look at; the mark of a test fixture stands above the design
        if media is not None and media.mark:
            final = stamp.burn(final, media.mark)
        rec = out.put(role, final, label=f"{brief.format_key} {pid} {fr[0]}x{fr[1]} " + ("(SYNTHETIC sandbox "
                      "render)" if out.synthetic else "(includes AI-generated media; rights not cleared by code)"),
                      derived=tuple(layer_assets.values()), kind="png",
                      extra={"unit_id": unit.unit_id, "aspect": a, "layout_family": unit.layout_family})
        if thumbnail:
            val = checks.validate_thumbnail(final, "long_video" if a == "16:9" else "short_video") if scale == 1 \
                else checks.validate_image(final, frame=fr)
        else:
            val = checks.validate_image(final, frame=fr)
        outputs.append({"page_id": pid, "unit_id": unit.unit_id, "role": unit.role, "aspect": a, "frame": list(fr),
                        "layout_family": unit.layout_family, "composition": unit.composition,
                        "asset_sha256": rec["asset_sha256"], "layers": layer_assets, "rendered_layers": rendered,
                        "layer_consistency": diff, "layer_strong_diff_pct": strong, "dhash": dhash(bare),
                        "validation": val,
                        "metrics": {**_metrics_summary(pr.metrics, chart, safe, fr, placed=placed,
                                                       under=composite(layers, LAYERS[1:-1])),
                                    "empty_share": empty_share(bare, fr, safe)}})
    return outputs


# ---- video ------------------------------------------------------------------------------------------------------
def balance_cues(cues: list[Any], min_ms: int | None = None) -> list[Any]:
    """Give every caption cue at least the caption minimum by moving a shared boundary with its neighbour of the same
    narration (contiguous cues); a neighbour never drops below the minimum itself. Text and order never change."""
    from brain_nexus.media.subtitles import CAPTION_RULES

    lo = int(min_ms if min_ms is not None else float(CAPTION_RULES["min_cue_s"]) * 1000)
    cs = [[c.start_ms, c.end_ms] for c in cues]
    for i in range(len(cs)):
        need = lo - (cs[i][1] - cs[i][0])
        if need <= 0:
            continue
        if i > 0 and cs[i - 1][1] == cs[i][0] and (cs[i - 1][1] - cs[i - 1][0]) - need >= lo:
            cs[i - 1][1] -= need
            cs[i][0] -= need
        elif i + 1 < len(cs) and cs[i + 1][0] == cs[i][1] and (cs[i + 1][1] - cs[i + 1][0]) - need >= lo:
            cs[i][1] += need
            cs[i + 1][0] += need
    return [c.model_copy(update={"start_ms": a, "end_ms": b}) for c, (a, b) in zip(cues, cs, strict=True)]


def _section_kind(unit: ContentUnit, i: int, n: int) -> str:
    if unit.presenter:
        return "presenter"
    if i == 0:
        return "hook"
    return "cta" if unit.role == "takeaway" else "point"


def is_directed(brief: StructuredCreativeBrief, media: PM.ProviderMedia) -> bool:
    """Every picture, voice and presenter the video needs is there: it is cut shot by shot (``edit``). So is the silent
    draft of a script that nobody has to present: it shows what the finished piece will look like. A draft with a
    stand-in presenter, or with a voice for some scenes only, keeps the plain scene pages."""
    pres, narr = media.of("presenter"), media.of("narration")
    if brief.format_kind == "video" and DR.is_real(brief) and not pres and not narr and not any(u.presenter for u in brief.units):
        return True
    return brief.format_kind == "video" and (bool(media.of("artwork")) or DR.is_real(brief)) and (
        not VIDEO_KINDS[brief.format_key]["voice"]
        or all(u.unit_id in pres if u.presenter else u.unit_id in narr for u in brief.units))


CLOSING_MS = 1900  # what the last scene of a Short gets on top: with its own rest 2.2 s to read the closing card, never 2.5 s of silence


def _closing_ms(brief: StructuredCreativeBrief, voice: dict[int, Voice] | None) -> int:
    from brain_nexus.media.composer.storyboard import LEAD_IN_MS, TAIL_MS

    most = brief.restrictions.platform.max_duration_ms
    if not voice or brief.format_key == "longform_education":
        return 0
    long = sum(v.duration_ms + LEAD_IN_MS + TAIL_MS for v in voice.values())
    return CLOSING_MS if most is None else max(0, min(CLOSING_MS, most - long - 300))


def storyboard_for(brief: StructuredCreativeBrief, spec: Any, frame: tuple[int, int], fps: int, *,
                   voice: dict[int, Voice] | None = None, cuts: bool = False) -> Any:
    """``voice``: measured provider speech per unit index; its scene follows the real length, never the estimate."""
    from brain_nexus.media.composer.storyboard import (ProductionScript, ScriptSection, StoryboardError,
                                                       build_storyboard)

    vk = VIDEO_KINDS[brief.format_key]
    secs = []
    for i, u in enumerate(brief.units):
        refs = tuple(r for r in ([f"calculation:{brief.calculation.calc_id}"] if brief.calculation and (
            u.figure or u.chart or u.milestones) else []))
        tongue = brief.audience.language
        real = bool(voice and i in voice and voice[i].presenter)
        who = PRESENTER if not real else FIXTURE_PRESENTER if stamp.is_fixture(voice[i].source.provider_id) \
            else ai_presenter(tongue)  # type: ignore[index]
        secs.append(ScriptSection(kind=_section_kind(u, i, len(brief.units)),  # type: ignore[arg-type]
                                  text=timed_text(u, bool(vk["voice"])), heading=u.headline[:80],
                                  on_screen=u.headline[:200], speaker=who["name"] if u.presenter else "",
                                  speaker_title=(who["role"] if who is not PRESENTER else "Mock provider placeholder")
                                  if u.presenter else "",
                                  source_refs=refs))
    script = ProductionScript(script_id=brief.brief_id, title=brief.units[0].headline[:100] or brief.topic[:100],
                              brand_name="", sections=tuple(secs), words_per_second=vk["wps"], language=brief.audience.language,
                              source_refs=(brief.brief_id,))
    try:
        return build_storyboard(script, spec, frame=frame, fps=fps, intro=False, outro=False, cuts=cuts,
                                narration_ms={i: v.duration_ms for i, v in voice.items()} if voice else None,
                                closing_ms=_closing_ms(brief, voice) if cuts else 0)
    except StoryboardError as e:
        raise CreativeProductionError(e.code, e.message, e.details) from e


@dataclass(frozen=True)
class Voice:
    """The real speech of one unit: a narration recording, or the sound of its presenter clip."""

    wav: Path
    duration_ms: int
    source: PM.ProviderInput
    presenter: bool  # a presenter clip is shown with it
    words_per_second: float
    words: tuple[SP.Word, ...]  # when each word is spoken, from the start of ``wav``
    timing: str  # how the word times were found (``speech``)
    agreement: float | None = None  # provider timings: how much of the script they contain
    cut_ms: int = 0  # silence cut from the start of the recording


LIP_TOLERANCE_MS = 250  # a separate narration may replace the sound of a clip only when both are the same length
WORDS_AGREE = 0.85  # provider word times are used when they are the times of this text


def _word_times(text: str, src: PM.ProviderInput, heard: SP.Heard, cut_ms: int, ms: int
                ) -> tuple[tuple[SP.Word, ...], str, float | None]:
    """The best word times there are: the provider's own, else the pauses of the recording (never a text estimate)."""
    share = None
    if src.words:
        words, share = SP.from_provider(text, list(src.words))
        if words and share >= WORDS_AGREE and words[-1].end_ms - cut_ms <= ms + LIP_TOLERANCE_MS:
            return SP.shifted(words, -cut_ms, limit_ms=ms), SP.PROVIDER, share
    return SP.align(text, heard), SP.MEASURED, share


def provider_voice(brief: StructuredCreativeBrief, media: PM.ProviderMedia, work: Path) -> dict[int, Voice]:
    """Unit index -> real speech. All spoken units or none: a video never mixes real speech with timing pulses."""
    from brain_nexus.media.composer import compose
    from brain_nexus.media.render import engine

    narr, pres = media.of("narration"), media.of("presenter")
    if not narr and not pres:
        return {}
    if not VIDEO_KINDS[brief.format_key]["voice"]:
        raise CreativeProductionError("PROVIDER_MEDIA_FORMAT", f"{brief.format_key} has no narration")
    out: dict[int, Voice] = {}
    missing = []
    for i, u in enumerate(brief.units):
        clip, rec = pres.get(u.unit_id), narr.get(u.unit_id)
        src = rec or clip
        if src is None:
            missing.append(u.unit_id)
            continue
        path = media.file(src, work)
        info = engine.probe(path)
        if clip is not None:
            shown = info if rec is None else engine.probe(media.file(clip, work))
            if not shown.video_codec:
                raise CreativeProductionError("PROVIDER_MEDIA_UNREADABLE", f"{u.unit_id}: the presenter has no usable "
                                              "picture and sound")
            if rec is not None and abs((shown.duration_ms or 0) - (info.duration_ms or 0)) > LIP_TOLERANCE_MS:
                raise CreativeProductionError("NARRATION_CONFLICT", f"{u.unit_id}: the narration "
                                              f"({info.duration_ms} ms) is not the speech of the presenter clip "
                                              f"({shown.duration_ms} ms); send either the clip or a narration")
        if not info.audio_codec:
            raise CreativeProductionError("PROVIDER_MEDIA_UNREADABLE", f"{u.unit_id}: the {src.role} has no usable "
                                          + ("picture and sound" if clip is not None else "sound"))
        name = f"voice_{u.unit_id}"
        wav = compose.extract_audio(path, work, f"{name}_clip") if src.role == "presenter" else path
        wav, cut, heard = SND.level_voice(wav, work, name, trim=clip is None)
        ms = engine.probe(wav).duration_ms
        if not ms:
            raise CreativeProductionError("PROVIDER_MEDIA_UNREADABLE", f"{u.unit_id}: the {src.role} has no length")
        if heard.silent:
            raise CreativeProductionError("PROVIDER_MEDIA_UNREADABLE", f"{u.unit_id}: nothing is said in the "
                                          f"{src.role}")
        text = timed_text(u, True)
        words, timing, share = _word_times(text, src, heard, cut, ms)
        out[i] = Voice(wav, ms, src, clip is not None, round(len(text.split()) / (ms / 1000), 2), words, timing, share,
                       cut)
    if missing:
        raise CreativeProductionError("NARRATION_INCOMPLETE", "real speech is missing for " + ", ".join(missing),
                                      {"units": missing})
    return out


def _voice_track(sb: Any, voice: dict[int, Voice], work: Path) -> Path:
    from brain_nexus.media.composer import compose

    pl = [compose.AudioPlacement(path=voice[sc.section_index].wav, start_ms=sc.narration_start_ms,
                                 max_ms=sc.start_ms + sc.duration_ms - sc.narration_start_ms,
                                 sha256=voice[sc.section_index].source.asset_sha256)
          for sc in sb.scenes if sc.section_index in voice and sc.narration_start_ms is not None]
    mix = compose.mix_audio(sb.duration_ms, pl, work, normalize=False)
    return mix.rename(work / "voice_track.wav")


def _narration_guide(duration_ms: int, scenes: list[Any], work: Path) -> Path:
    """SYNTHETIC narration placeholder (a timing guide, not speech): soft 180 Hz pulses at word pace inside each
    narration window, so ducking, loudness and caption timing are exercised. No TTS exists in the sandbox."""
    import math
    import struct
    from array import array

    sr = 48_000
    n = duration_ms * sr // 1000
    buf = array("h", bytes(2 * n))
    amp = int(32767 * 10 ** (-14 / 20))
    for sc in scenes:
        if not sc.narration or sc.narration_start_ms is None:
            continue
        words = max(1, len(sc.narration.split()))
        span = max(1, min(sc.narration_ms, sc.start_ms + sc.duration_ms - sc.narration_start_ms - 50))
        step = span / words
        for k in range(words):
            st = int((sc.narration_start_ms + k * step) * sr / 1000)
            ln = int(min(step * 0.72, 260) * sr / 1000)
            for j in range(ln):
                if st + j >= n:
                    break
                env = math.sin(math.pi * j / ln)
                buf[st + j] = int(amp * env * (0.7 * math.sin(2 * math.pi * 180 * j / sr)
                                               + 0.3 * math.sin(2 * math.pi * 360 * j / sr)))
    data = buf.tobytes()
    hdr = (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE" + b"fmt "
           + struct.pack("<IHHIIHH", 16, 1, 1, sr, sr * 2, 2, 16) + b"data" + struct.pack("<I", len(data)))
    p = work / "narration_guide.wav"
    p.write_bytes(hdr + data)
    return p


def _measured_cues(sources: list[dict[str, Any]], windows: list[tuple[int, int]]) -> list[Any]:
    """Cues from measured words, unit by unit: a cue never joins two scenes and ends inside its own."""
    from brain_nexus.media import subtitles

    out: list[Any] = []
    cps = float(subtitles.CAPTION_RULES["max_chars_per_second"])
    for src in sources:
        scene = next(((s, e - 1) for s, e in windows if s <= src["start_ms"] < e), None)
        cs = subtitles.cues_from_words([(w[0], int(w[1]), int(w[2])) for w in src["words"]], scene)
        end = scene[1] + 1 if scene else None
        for c in cs:
            stop = c.end_ms
            if end is not None:  # the last line of a scene may stay until the scene ends when it was spoken fast
                need = c.start_ms + round(sum(subtitles.visible_len(x) for x in c.lines) * 1000 / cps) + 5
                stop = min(max(stop, need) if c is cs[-1] else stop, end - 1)
            out.append(c.model_copy(update={"index": len(out) + 1, "end_ms": max(c.start_ms + 1, stop)}))
    return out


@dataclass(frozen=True)
class Step:
    """One part of a list that appears on its own: its cropped picture, where it stands and when it comes in."""
    path: Path
    x: int
    y: int
    at_s: float
    until_s: float | None = None  # it leaves again
    slide: bool = True
    fade_s: float = 0.3


def _wide(frame_png: bytes | None) -> bool:
    from PIL import Image

    if frame_png is None:
        return False
    w, h = Image.open(io.BytesIO(frame_png)).size
    return bool(w > h)


def presenter_steps(dur_s: float, cut: tuple[float, float] | None) -> dict[int, tuple[float, float]]:
    """From when to when the words of a full-frame presenter scene are shown: the headline first, the longer words while
    the picture has taken over."""
    last = min(0.2 + MO.TITLE_S, dur_s * 0.7) if cut is None else min(0.2 + MO.TITLE_S, cut[0] - 0.25)
    return {1: (0.2, round(max(1.2, last), 2)), **({2: cut} if cut else {})}


def step_times(n: int, dur_s: float, first_s: float) -> list[float]:
    """When each of ``n`` parts comes in: one after another, all there by half of the scene so that they can be read."""
    if n <= 0:
        return []
    first = min(first_s, dur_s * 0.25)
    gap = min(2.4, max(0.12, (dur_s * 0.5 - first) / max(1, n - 1)))
    return [round(first + gap * i, 3) for i in range(n)]


def _steps(pr: Any, n: int, folder: Path, dur_s: float, motion: str,
           spans: dict[int, tuple[float, float]] | None = None) -> list[Step]:
    from PIL import Image

    out = []
    times = step_times(n, dur_s, 0.45 + MOTION.get(motion, MOTION["measured"])["in_s"]) if spans is None else [
        spans[i + 1][0] for i in range(n)]
    for i, at in enumerate(times):
        im = Image.open(io.BytesIO(pr.png(f"s_{i + 1:02d}"))).convert("RGBA")
        box = im.getchannel("A").getbbox()
        if box is None:
            continue
        p = folder / f"step_{i + 1:02d}.png"
        im.crop(box).save(p)
        out.append(Step(path=p, x=box[0], y=box[1], at_s=at) if spans is None else
                   Step(path=p, x=box[0], y=box[1], at_s=at, until_s=spans[i + 1][1], slide=False,
                        fade_s=0.2 if i == 0 else MO.CUT_FADE_S))
    return out


@dataclass(frozen=True)
class Talker:
    """The presenter's clip in a scene."""
    path: Path
    x: int
    y: int
    w: int
    h: int
    real: bool
    under_text: bool = False  # the clip fills the frame, the page's surface and words stand on it
    key: str | None = None  # the colour of its plain screen
    view: tuple[float, float, float, float] | None = None  # the part of a wide clip that is shown


def _scene_clip(sc: Any, nf: int, fps: int, frame: tuple[int, int], plate: Path, surface: Path, typo: Path, *,
                chart_dir: Path | None, talker: Talker | None, motion: str, work: Path, build_dir: Path | None = None,
                steps: list[Step] | None = None, picture: MO.PictureMotion | None = None,
                cut: tuple[float, float] | None = None, card: Path | None = None, mark: Path | None = None) -> Path:
    """One scene: the plate, the moving picture, the presenter, then surfaces, chart and words (``mark``: the strip of
    a test fixture, above everything). ``cut``: from when to
    when the picture covers the presenter; ``card``: what fills the frame behind it (alone: the brand field)."""
    from brain_nexus.media.render import engine
    from brain_nexus.media.render.ffmpeg_caps import encoder_args

    w, h = frame
    dur = nf / fps
    m = MOTION.get(motion, MOTION["measured"])
    u = min(w, h) / 1080.0

    def still(p: Path) -> list[str]:
        return ["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}", "-i", str(p)]
    args = ["-y", *(still(plate) if build_dir is None else ["-framerate", str(BUILD_FPS), "-i",
                                                            str(build_dir / "b_%03d.png")])]
    # a drawn picture keeps its distance to the words while it drifts; a real one moves inside its own box
    zoom = 1.0 if picture is not None else 1.06 if build_dir is None else 1.03
    hold = "" if build_dir is None else f"fps={fps},tpad=stop_mode=clone:stop_duration={dur:.3f},"
    args += [*still(surface), *still(typo)]
    k, n = 3, 0
    move = (f"{hold}scale={_even(w * zoom)}:{_even(h * zoom)},crop={w}:{h}:x='(iw-{w})*min(1,t/{dur:.3f})':"
            f"y='(ih-{h})/2'," if zoom > 1 else "")
    fg = [f"[0:v]{move}setsar=1,format=rgba[bg]"]
    cur = "[bg]"

    def over(label: str, x: Any = 0, y: Any = 0) -> None:
        nonlocal cur, n
        n += 1
        fg.append(f"{cur}[{label}]overlay=x={x}:y={y}:format=auto[o{n}]")
        cur = f"[o{n}]"

    def moving(label: str, extra: str = "") -> None:
        nonlocal k
        assert picture is not None
        args.extend(still(picture.path))
        chain = f"[{k}:v]{picture.filter(nf, fps)},scale={picture.w}:{picture.h},setsar=1"
        k += 1
        if picture.mask is not None:
            args.extend(still(picture.mask))
            fg.append(f"{chain},format=rgba[{label}m]")
            fg.append(f"[{k}:v]format=gray[{label}a]")
            fg.append(f"[{label}m][{label}a]alphamerge{extra}[{label}]")
            k += 1
        else:
            fg.append(f"{chain},format=rgba{extra}[{label}]")

    def talk() -> None:
        nonlocal k
        assert talker is not None
        pw, ph = talker.w, talker.h
        if talker.real:  # plays once from the start of the speech (lips and sound together), never looped; a crop
            # keeps the head: the picture is anchored near its top
            lead = max(0, (sc.narration_start_ms or sc.start_ms) - sc.start_ms) / 1000
            args.extend(["-i", talker.path.name])
            key = f"{MO.key_filter(talker.key)}," if talker.key else ""
            v = talker.view
            part = (f"scale={pw}:{ph}:force_original_aspect_ratio=increase,crop={pw}:{ph}:(iw-ow)/2:(ih-oh)*0.12,"
                    if v is None else f"crop=iw*{v[2]}:ih*{v[3]}:iw*{v[0]}:ih*{v[1]},scale={pw}:{ph}:flags=lanczos,")
            fg.append(f"[{k}:v]fps={fps},setpts=PTS-STARTPTS,tpad=start_mode=clone:start_duration={lead:.3f}:"
                      f"stop_mode=clone:stop_duration={dur:.3f},{part}setsar=1,{key}format=rgba[pv]")
        else:
            args.extend(["-stream_loop", "-1", "-i", talker.path.name])
            fg.append(f"[{k}:v]scale={pw}:{ph}:force_original_aspect_ratio=increase,crop={pw}:{ph},setsar=1,"
                      f"format=rgba[pv]")
        k += 1
        over("pv", talker.x, talker.y)
    behind = talker is not None and talker.under_text
    if picture is not None and (not behind or talker.key):  # type: ignore[union-attr]
        moving("pic", f",gblur=sigma={16 * u:.1f}" if talker is not None and talker.key else "")  # behind a keyed presenter it is out of focus
        over("pic", picture.x, picture.y)

    def talk_and_cut() -> None:
        nonlocal k
        talk()
        if cut is None:
            return
        d = MO.CUT_FADE_S
        shown = f",fade=t=in:st={cut[0]}:d={d}:alpha=1,fade=t=out:st={cut[1] - d:.2f}:d={d}:alpha=1"
        if card is not None:
            args.extend(still(card))
            fg.append(f"[{k}:v]format=rgba{shown}[card]")
            k += 1
            over("card")
        if picture is not None:
            moving("cut", shown)
            over("cut", picture.x, picture.y)
    if behind:
        talk_and_cut()
    fg.append("[1:v]format=rgba" + ("" if behind else ",fade=t=in:st=0:d=0.35:alpha=1") + "[sf]")
    over("sf")
    if chart_dir is not None:
        args += ["-framerate", "15", "-i", str(chart_dir / "c_%03d.png")]
        fg.append(f"[{k}:v]fps={fps},tpad=stop_mode=clone:stop_duration={dur:.3f},format=rgba[ch]")
        k += 1
        over("ch")
    if talker is not None and not behind:
        talk_and_cut()
    t0, ins, sl = 0.15, m["in_s"], m["slide"] * u
    fg.append(f"[2:v]format=rgba,fade=t=in:st={t0}:d={ins}:alpha=1[ty]")
    over("ty", 0, f"'{sl:.1f}*max(0,1-(t-{t0})/{ins})*gte(t,0)'")
    for i, st in enumerate(steps or [], 1):  # the parts of a list, one after another
        args += still(st.path)
        out_ = f",fade=t=out:st={st.until_s - st.fade_s:.2f}:d={st.fade_s}:alpha=1" if st.until_s is not None else ""
        fg.append(f"[{k}:v]format=rgba,fade=t=in:st={st.at_s}:d={st.fade_s}:alpha=1{out_}[p{i}]")
        k += 1
        over(f"p{i}", st.x, f"'{st.y}+{22 * u:.1f}*max(0,1-max(0,t-{st.at_s})/0.35)'" if st.slide else st.y)
    if mark is not None:
        args += still(mark)
        fg.append(f"[{k}:v]format=rgba[mk]")
        k += 1
        over("mk")
    fg.append(f"{cur}trim=end_frame={nf},setpts=PTS-STARTPTS,format=yuv420p[v]")
    name = f"{sc.scene_id}.mp4"
    args += ["-filter_complex", ";".join(fg), "-map", "[v]", "-frames:v", str(nf),
             *encoder_args(engine.h264_encoder(), width=w, height=h, fps=fps, crf=18, preset="ultrafast",
                           still=False),
             "-pix_fmt", "yuv420p", "-r", str(fps), "-threads", "2", "-an", "-map_metadata", "-1",
             "-fflags", "+bitexact", "-flags:v", "+bitexact", name]
    engine.run_ffmpeg(args, cwd=work, timeout_s=600)
    return work / name


def _field(colours: tuple[str, str], frame: tuple[int, int]) -> bytes:
    """A calm field in the brand's colours, a little lighter at the top."""
    from PIL import Image

    w, h = frame
    mask = Image.linear_gradient("L").resize((w, h))
    out = io.BytesIO()
    Image.composite(Image.new("RGB", (w, h), colours[1]), Image.new("RGB", (w, h), colours[0]), mask).save(out, "PNG")
    return out.getvalue()


CUT_WORDS = frozenset({"source", "cut_headline", "figure", "figure_label", "fact", "body", "side1_label", "side1_figure",
                       "side2_label", "side2_figure", "item_1", "item_2", "item_3", "item_4"})


def _under_text(pr: Any, spec: H.PageSpec, fr: tuple[int, int], talker: Talker | None, seen: bytes | None,
                has_chart: bool, surfaces: tuple[str, ...] = ("surface",), picture_on_top: bool = False,
                card: bytes | None = None) -> bytes:
    """What the words of a scene stand on: picture, presenter, surfaces and the finished chart."""
    from PIL import Image

    def rgba(name: str) -> Any:
        return Image.open(io.BytesIO(pr.png(name))).convert("RGBA")
    base = rgba("plate") if card is None else Image.open(io.BytesIO(card)).convert("RGBA")

    def pictures() -> None:
        shape = rgba("shape").getchannel("A") if any(q["el"] == "artwork" for q in spec.placed) else None
        for q in spec.placed:
            if q["el"] == "artwork" and spec.image is not None:
                b = q["box"]
                size = (max(1, round(b["w"])), max(1, round(b["h"])))
                at = (round(b["x"]), round(b["y"]))
                base.paste(spec.image.part(tuple(q["crop"]), size), at, shape.crop((*at, at[0] + size[0], at[1] + size[1])))
    pictures()
    if talker is not None and talker.under_text and seen is not None and not picture_on_top:
        c = Image.open(io.BytesIO(seen)).convert("RGB")
        if talker.view is not None:
            vx, vy, vw, vh = talker.view
            c = c.crop((round(vx * c.width), round(vy * c.height), round((vx + vw) * c.width), round((vy + vh) * c.height)))
        k = max(talker.w / c.width, talker.h / c.height)
        c = c.resize((round(c.width * k), round(c.height * k)))
        x, y = (c.width - talker.w) // 2, round((c.height - talker.h) * 0.12)
        base.paste(c.crop((x, y, x + talker.w, y + talker.h)), (talker.x, talker.y))
    for name in (*surfaces, *([f"c_{CHART_FRAMES - 1:03d}"] if has_chart else [])):
        base = Image.alpha_composite(base, rgba(name))
    out = io.BytesIO()
    base.convert("RGB").save(out, "PNG")
    return out.getvalue()


def render_video(ctx: Any, out: Any, brief: StructuredCreativeBrief, *, aspect: str, scale: int, work: Path,
                 burn_in: bool = True, media: PM.ProviderMedia | None = None,
                 overrides: dict[str, dict[str, Any]] | None = None, direction: Any = None) -> dict[str, Any]:
    from brain_nexus.media.composer import compose
    from brain_nexus.media.composer.produce import presenter_route_for
    from brain_nexus.media.composer.spec import spec_for
    from brain_nexus.media.render import engine, presenter_video
    from brain_nexus.media.render import video as rvideo

    if engine.ffmpeg_path() is None:
        raise CreativeProductionError("RENDERER_UNAVAILABLE", "FFmpeg is not installed on this media worker")
    spec = spec_for(brief.restrictions.platform.base_spec)
    fr = frame_for(brief, aspect, scale=scale)
    fps = int(spec.fps or 30)
    media = media or PM.ProviderMedia()
    work.mkdir(parents=True, exist_ok=True)
    voice = provider_voice(brief, media, work)
    shot_by_shot = is_directed(brief, media)
    sb = storyboard_for(brief, spec, fr, fps, voice=voice, cuts=shot_by_shot)
    max_ms = brief.restrictions.platform.max_duration_ms
    if max_ms and sb.duration_ms > max_ms:
        raise CreativeProductionError("SCRIPT_TOO_LONG_FOR_FORMAT", f"{sb.duration_ms} ms exceeds {max_ms} ms "
                                      "(never truncated)", {"duration_ms": sb.duration_ms, "max_ms": max_ms})
    sb_asset = out.put("storyboard", json.dumps(sb.model_dump(mode="json"), sort_keys=True).encode(),
                       label=f"{brief.brief_id} storyboard {sb.storyboard_sha256[:12]}", kind="json")
    platform_safe = _safe(brief, aspect, fr, thumbnail=False)
    if shot_by_shot:
        made = ED.render(ctx, out, brief, sb, aspect=aspect, fr=fr, fps=fps, work=work, burn_in=burn_in, media=media,
                         voice=voice, overrides=overrides or {}, safe=platform_safe, direction=direction)
        joined_asset = out.put("video_joined", made["joined"].read_bytes(), label=f"{brief.brief_id} joined shots (no audio)",
                               kind="mp4", derived=(sb_asset["asset_sha256"],))
        res = _finish_video(ctx, out, brief, sb, made["joined"], joined_asset["asset_sha256"], aspect=aspect, fr=fr,
                            fps=fps, work=work, band=made["band"], voice=voice_record(out, sb, voice, work),
                            told=ai_disclosure(brief, media), fixture=media.fixture, scenes=made["scenes"])
        clips_of = media.of("presenter")
        return {**res, "storyboard_asset_sha256": sb_asset["asset_sha256"], "scenes": made["scenes"],
                "transitions": made["transitions"], "presenter": None if not clips_of else _presenter_record(
                    presenter_route_for({"presenter_audio": "provider_tts", "presenter": next(iter(clips_of.values())).provider_id}),
                    media, None)}
    band = compose.caption_band(fr, platform_safe, burn_in=burn_in and VIDEO_KINDS[brief.format_key]["captions"])
    reserve = band.reserve_px if band is not None else 0
    page_safe = {**platform_safe, "bottom_px": platform_safe["bottom_px"] + reserve}
    # layers per unit: plate (background + artwork), surface, typography, chart progress frames
    pages, meta = [], {}
    counts = compose.clip_frames(sb)
    length = {brief.units[sc.section_index].unit_id: nf / fps for sc, nf in zip(sb.scenes, counts, strict=True)}
    real_clips = {unit_id: media.data[i.asset_sha256] for unit_id, i in media.of("presenter").items()}
    looks: dict[str, bytes] = {}  # a frame of every real presenter clip
    (work / "clips").mkdir(exist_ok=True)
    for uid, data in real_clips.items():
        p = work / "clips" / f"{uid}.mp4"
        p.write_bytes(data)
        looks[uid] = rvideo.poster_frame(p, at_ms=400, out_name=f"{uid}.png").read_bytes()
    looks_drawn = {uid: PM.flat_share_of(png) for uid, png in looks.items()}

    def cut_of(u: ContentUnit) -> tuple[float, float] | None:
        if not (u.presenter and u.unit_id in real_clips and aspect != "16:9"):
            return None
        shown = media.artwork_for(brief, u.index)
        if shown is None:  # the brand field takes over instead when there is more to show than the headline
            wide = _wide(looks.get(u.unit_id)) and ((overrides or {}).get(u.unit_id) or {}).get("presenter_look") != "full"
            if wide or not (u.figure or u.fact or u.cells or u.points or u.milestones or u.sides):
                return None
        elif not (shown.source == "own" or brief.format_key == "hybrid_short"):
            return None
        return MO.cutaway(length.get(u.unit_id, 0.0))
    for unit in brief.units:
        part = f"{unit.index + 1}/{len(brief.units)}" if brief.format_key == "longform_education" else ""
        spec_p, chart, window = page_spec(brief, unit, aspect, fr, video=True, media=media, reserve_bottom_px=reserve,
                                          counter=part, overrides=(overrides or {}).get(unit.unit_id),
                                          wide_clip=_wide(looks.get(unit.unit_id)), cut=cut_of(unit) is not None)
        html = H.page_html(spec_p)
        photo = next((q for q in spec_p.placed if q["el"] == "artwork"), None)
        shots = [R.Shot(id="full"), R.Shot(id="plate", layers=["background", "artwork"], hide="artwork" if photo else None),
                 R.Shot(id="surface", layers=["surface"], transparent=True, step=0),
                 R.Shot(id="typography", layers=["typography", "furniture"], transparent=True, step=0)]
        if photo:
            shots.append(R.Shot(id="shape", layers=["artwork"], transparent=True))
        n_steps = max((int(k) for k in re.findall(r'data-step="(\d+)"', html)), default=0)
        if n_steps:
            shots.append(R.Shot(id="ground", layers=["surface"], transparent=True))  # every part of a list shown
        if spec_p.presenter_full:  # two groups of words (either may be empty), never at the same time, each with its ground
            n_steps = max(1, n_steps)
            shots += [R.Shot(id=f"g_{k + 1}", layers=["surface"], transparent=True, step=k + 1) for k in range(n_steps)]
        shots += [R.Shot(id=f"s_{k + 1:02d}", layers=["surface", "typography", "furniture"], transparent=True, step=k + 1)
                  for k in range(n_steps)]
        has_chart = 'data-layer="chart"' in html  # a chart, or bars in true proportion
        builds = 'data-anim="rise"' in html and 'data-scene=' in html
        if builds:  # the picture is built up piece by piece
            shots += [R.Shot(id=f"b_{k:03d}", layers=["background", "artwork"],
                             progress=round((k + 1) / (BUILD_FRAMES + 1), 4)) for k in range(BUILD_FRAMES)]
        if has_chart:
            shots += [R.Shot(id=f"c_{k:03d}", layers=["chart"], transparent=True,
                             progress=round(k / (CHART_FRAMES - 1), 4)) for k in range(CHART_FRAMES)]
        pid = f"{unit.unit_id}_{aspect.replace(':', 'x')}"
        pages.append(R.Page(id=pid, html=html, width=fr[0], height=fr[1], shots=shots))
        meta[unit.unit_id] = (pid, chart, window, page_safe, has_chart, builds, n_steps, spec_p, photo)
    res = R.render_pages(pages, work / "pages")
    presenter_clip = None
    route = None
    if real_clips:
        route = presenter_route_for({"presenter_audio": "provider_tts", "presenter": media.of("presenter")[
            next(iter(real_clips))].provider_id})
    if any(u.presenter and u.unit_id not in real_clips for u in brief.units):
        route = presenter_route_for({"presenter_audio": "assembly", "presenter": "mock"})
        pw = max((m[2] for m in meta.values() if m[2] is not None), key=lambda b: b["w"] * b["h"])
        clip = presenter_video.synthetic_clip(ctx, _even(pw["w"] / 2), _even(pw["h"] / 2), 4)
        presenter_clip = work / "presenter_mock.mp4"
        presenter_clip.write_bytes(clip)
        p_asset = out.put("presenter_mock_clip", clip, label="mock provider presenter placeholder (SYNTHETIC: no "
                          "avatar, no AI video)", kind="mp4")
    mark = None
    if media.mark:
        mark = work / "mark.png"
        mark.write_bytes(stamp.strip(*fr, media.mark))
    clips, units_out = [], []
    for sc, nf in zip(sb.scenes, counts, strict=True):
        unit = brief.units[sc.section_index]
        pid, chart, window, safe, has_chart, builds, n_steps, spec_p, photo = meta[unit.unit_id]
        pr = res[pid]
        d = work / sc.scene_id
        d.mkdir(exist_ok=True)
        for name in ("plate", "surface", "typography"):
            (d / f"{name}.png").write_bytes(pr.png(name))
        build_dir = None
        if builds:
            build_dir = d / "build"
            build_dir.mkdir(exist_ok=True)
            for k in range(BUILD_FRAMES):
                (build_dir / f"b_{k:03d}.png").write_bytes(pr.png(f"b_{k:03d}"))
            (build_dir / f"b_{BUILD_FRAMES:03d}.png").write_bytes(pr.png("plate"))
        chart_dir = None
        if has_chart:
            chart_dir = d / "chart"
            chart_dir.mkdir(exist_ok=True)
            for k in range(CHART_FRAMES):
                (chart_dir / f"c_{k:03d}.png").write_bytes(pr.png(f"c_{k:03d}"))
        talker, real = None, real_clips.get(unit.unit_id)
        seen = None  # a frame of the real clip: is it filmed on a plain screen, and what do the words stand on
        if unit.presenter and window is not None and (real is not None or presenter_clip is not None):
            pc = d / "presenter.mp4"
            pc.write_bytes(real if real is not None else presenter_clip.read_bytes())  # type: ignore[union-attr]
            box = {"x": 0, "y": 0, "w": fr[0], "h": fr[1]} if spec_p.presenter_full else window
            key = None
            if real is not None:
                seen = looks[unit.unit_id]
                key = MO.screen_colour(seen) if spec_p.presenter_full or spec_p.presenter_framed else None
            # a head low in its clip is moved up above the words; the clip grows as much, so it still ends at the edge
            wide = _wide(seen)
            lift = MO.head_lift(seen) if not wide and seen is not None and spec_p.presenter_full else 0.0
            view = None
            if wide and seen is not None:
                view = MO.wide_view(seen, box["w"], box["h"], zoom=1.25 if spec_p.presenter_framed else 1.0)
                if spec_p.presenter_full:
                    view = MO.lifted(seen, view)
            tw, th = _even(box["w"] * (1 + lift)), _even(box["h"] * (1 + lift))
            talker = Talker(pc, box["x"] - (tw - _even(box["w"])) // 2, box["y"] - (th - _even(box["h"])), tw, th,
                            real is not None, spec_p.presenter_full, key, view)
        pic = MO.picture_motion(spec_p.image, photo, pr.png("shape"), d, unit.index) if photo else None
        cut = cut_of(unit) if talker is not None else None
        card = None
        if cut is not None and spec_p.presenter_full:  # what stands behind the cut picture, or the brand field
            card = d / "card.png"
            card.write_bytes(pr.png("plate") if pic is not None else _field(PH.card_colours(spec_p), fr))
        spans = presenter_steps(nf / fps, cut) if spec_p.presenter_full else None
        clips.append(_scene_clip(sc, nf, fps, fr, d / "plate.png", d / "surface.png", d / "typography.png",
                                 chart_dir=chart_dir, talker=talker, motion=brief.visual.design.motion_language, work=d,
                                 build_dir=build_dir, picture=pic, cut=cut, card=card, mark=mark,
                                 steps=_steps(pr, n_steps, d, nf / fps, brief.visual.design.motion_language, spans)))
        if spans is not None:  # the headline stands on the presenter, the longer words on the picture
            under: list[tuple[bytes, frozenset[str] | None]] = [
                (_under_text(pr, spec_p, fr, talker, seen, has_chart, ("surface", "g_1")), None)]
            if cut is not None:
                under.append((_under_text(pr, spec_p, fr, talker, seen, has_chart, ("surface", "g_2"), True,
                                          None if card is None or pic is not None else card.read_bytes()), CUT_WORDS))
        else:
            under = [(_under_text(pr, spec_p, fr, talker, seen, has_chart, ("ground",) if n_steps else ("surface",)), None)]
        at = int(nf / fps * 1000 * 0.7)
        key_png = rvideo.poster_frame(clips[-1], at_ms=at, out_name=f"{sc.scene_id}_key.png").read_bytes()
        key = out.put("scene_keyframe", key_png, label=f"{brief.brief_id} {sc.scene_id} key frame at {at} ms "
                      "(composed scene)", kind="png", extra={"unit_id": unit.unit_id})
        units_out.append({"unit_id": unit.unit_id, "scene_id": sc.scene_id, "role": unit.role,
                          "layout_family": unit.layout_family, "composition": unit.composition,
                          "rendered_layout": f"presenter_{spec_p.framing or 'card'}" if (unit.presenter and aspect != "16:9")
                          else unit.layout_family,
                          "presenter": unit.presenter, "start_ms": sc.start_ms, "duration_ms": sc.duration_ms,
                          "transition_in": sc.transition_in, "keyframe_sha256": key["asset_sha256"],
                          "dhash": dhash(key_png), "chart_frames": CHART_FRAMES if has_chart else 0,
                          "build_frames": BUILD_FRAMES if builds else 0, "steps": n_steps,
                          "picture_motion": pic.kind if pic is not None else None,
                          "cutaway_ms": [round(x * 1000) for x in cut] if cut else None,
                          "clip_flat": looks_drawn.get(unit.unit_id),
                          "presenter_shown": None if talker is None or not talker.real else
                          "keyed" if talker.key else "framed" if spec_p.presenter_framed else "full_frame"
                          if talker.under_text else "window",
                          "words_on_presenter_ms": None if spans is None else 0 if
                          PH.words_alone(spec_p) else round((spans[1][1] - spans[1][0]) * 1000),
                          "cut_fade_ms": round(MO.CUT_FADE_S * 1000) if cut else None,
                          "keyframe_at_ms": at, "metrics": {
                              **_metrics_summary(pr.metrics, chart, safe, fr, window if unit.presenter else None,
                                                 under=under, placed=spec_p.placed,
                                                 on_picture=None if spans is None else CUT_WORDS if cut else frozenset()),
                              "fills_frame": spec_p.backdrop or aspect != "9:16",
                              "empty_share": empty_share(pr.png("full"), fr, safe)
                              if talker is None or not talker.under_text else 0.0}})
    joined, transitions = compose.join_clips(sb, clips, work)
    joined_asset = out.put("video_joined", joined.read_bytes(), label=f"{brief.brief_id} joined scenes (no audio)",
                           kind="mp4", derived=(sb_asset["asset_sha256"],))
    res = _finish_video(ctx, out, brief, sb, joined, joined_asset["asset_sha256"], aspect=aspect, fr=fr, fps=fps,
                        work=work, band=band, voice=voice_record(out, sb, voice, work), told=ai_disclosure(brief, media), fixture=media.fixture, scenes=units_out)
    return {**res, "storyboard_asset_sha256": sb_asset["asset_sha256"], "scenes": units_out,
            "transitions": transitions,
            "presenter": _presenter_record(route, media, None if presenter_clip is None else p_asset["asset_sha256"])}


def _presenter_record(route: dict[str, Any] | None, media: PM.ProviderMedia, mock_sha: str | None
                      ) -> dict[str, Any] | None:
    if route is None:
        return None
    real = media.of("presenter")
    if mock_sha is not None:  # one placeholder makes the whole video a placeholder
        return {**route, "clip_sha256": mock_sha, "provider_id": "mock", "synthetic": True}
    first = next(iter(real.values()))
    return {**route, "clip_sha256": first.asset_sha256, "provider_id": first.provider_id, "synthetic": media.fixture,
            "clips": {u: i.asset_sha256 for u, i in real.items()},
            "receipts": sorted({i.receipt for i in real.values()})}


def voice_record(out: Any, sb: Any, voice: dict[int, Voice], work: Path) -> dict[str, Any] | None:
    """The placed real speech as one stored track (a caption or level repair reuses it), where it came from and when
    every word is spoken on the timeline."""
    if not voice:
        return None
    track = _voice_track(sb, voice, work)
    shas = tuple(v.source.asset_sha256 for v in voice.values())
    a = out.put("voice_track", track.read_bytes(), label=("TEST FIXTURE recording" if stamp.is_fixture(next(iter(voice.values())).source.provider_id) else
                                                                      "provider speech") + " placed on the timeline", kind="wav",
                derived=shas)
    first = next(iter(voice.values())).source
    sources = []
    for sc in sb.scenes:
        v = voice.get(sc.section_index)
        if v is None:
            continue
        t0, t1 = sc.narration_start_ms or sc.start_ms, sc.start_ms + sc.duration_ms
        sources.append({
            "unit_id": v.source.unit_id, "asset_sha256": v.source.asset_sha256, "role": v.source.role,
            "provider_id": v.source.provider_id, "receipt": v.source.receipt, "duration_ms": v.duration_ms,
            "words_per_second": v.words_per_second, "start_ms": t0, "silence_cut_ms": v.cut_ms, "timing": v.timing,
            "timing_agreement": v.agreement,
            "words": [[w.text, w.start_ms, w.end_ms] for w in SP.shifted(v.words, t0, limit_ms=t1 - 1)]})
    return {"track_sha256": a["asset_sha256"], "provider_id": first.provider_id,
            "request_id": first.provider_request_id, "sources": sources}


def chapters_for(brief: StructuredCreativeBrief, sb: Any) -> list[dict[str, Any]]:
    """The chapters of a long video: the first at 0:00, at least three, none shorter than ten seconds (a shorter scene
    joins the chapter before it); otherwise none."""
    if brief.format_key != "longform_education":
        return []
    out: list[dict[str, Any]] = []
    for sc in sb.scenes:
        u = brief.units[sc.section_index]
        if out and out[-1]["end_ms"] - out[-1]["start_ms"] < 10_000:
            out[-1]["end_ms"] = sc.start_ms + sc.duration_ms
            continue
        title = u.headline.rstrip(".।") if len(u.headline) <= 70 else u.headline[:70].rsplit(" ", 1)[0]
        out.append({"start_ms": sc.start_ms, "end_ms": sc.start_ms + sc.duration_ms, "title": title,
                    "unit_id": u.unit_id})
    if len(out) > 1 and out[-1]["end_ms"] - out[-1]["start_ms"] < 10_000:
        last = out.pop()
        out[-1]["end_ms"] = last["end_ms"]
    return out if len(out) >= 3 else []


def _finish_video(ctx: Any, out: Any, brief: StructuredCreativeBrief, sb: Any, joined: Path, joined_sha: str, *,
                  aspect: str, fr: tuple[int, int], fps: int, work: Path, band: Any,
                  music_gain_db: float | None = None, min_cue_ms: int | None = None,
                  voice: dict[str, Any] | None = None, told: dict[str, Any] | None = None, fixture: bool = False,
                  scenes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Audio (SYNTHETIC narration guide + SYNTHETIC music bed, ducked, loudness normalised), captions, final encode,
    technical validation, poster and preview over the joined scenes (also the component repair path: ``remix``).
    ``voice`` (``voice_record``): real provider speech; then the timing guide is not used, the captions follow the
    measured words and the own-generated bed lies low under the voice."""
    from brain_nexus.media import subtitles
    from brain_nexus.media.composer import checks, compose
    from brain_nexus.media.composer.spec import spec_for
    from brain_nexus.media.render import audio as raudio
    from brain_nexus.media.render import video as rvideo
    from brain_nexus.media.rights import Provenance

    spec = spec_for(brief.restrictions.platform.base_spec)
    max_ms = brief.restrictions.platform.max_duration_ms
    vk = VIDEO_KINDS[brief.format_key]
    tongue = brief.audience.language
    music = SND.music_bed(sb.duration_ms, work)
    music_in = raudio.AudioInput(path=music, provenance=Provenance(
        source="synthetic", license_status="SYNTHETIC", synthetic=True,
        recorded_by="creative.sound.music_bed (own synthetic generation)"), sha256=_sha(music.read_bytes()))
    voice_in = None
    if voice:
        vp = work / "voice_in.wav"
        vp.write_bytes(ctx.store.get(ctx.tenant_id, ctx.brand_id, voice["track_sha256"]))  # hash-verified
        voice_in = raudio.AudioInput(path=vp, sha256=voice["track_sha256"], provenance=Provenance(
            source="synthetic" if fixture else "provider_generated", synthetic=fixture,
            license_status="SYNTHETIC" if fixture else "UNKNOWN", provider_id=voice["provider_id"],
            request_id=voice["request_id"], derived_from=tuple(s["asset_sha256"] for s in voice["sources"]),
            recorded_by="creative.produce.voice_record"))
    elif vk["voice"]:
        g = _narration_guide(sb.duration_ms, list(sb.scenes), work)
        voice_in = raudio.AudioInput(path=g, provenance=Provenance(
            source="synthetic", license_status="SYNTHETIC", synthetic=True,
            recorded_by="creative.produce._narration_guide (timing guide, not speech)"), sha256=_sha(g.read_bytes()))
    gain = music_gain_db if music_gain_db is not None else (SND.BED_GAIN_DB if voice else -12.0 if voice_in is not None else -3.0)
    mix = raudio.assemble(out=work / "mix.wav", duration_ms=sb.duration_ms, voice=voice_in, music=music_in,
                          as_of=ctx.as_of, use="youtube", duck=voice_in is not None, normalize=True,
                          music_gain_db=gain, allow_uncleared_provider_voice=voice is not None)
    cues, windows = compose.narration_cues(sb) if vk["captions"] else ([], [])
    timed: list[tuple[str, int, int]] | None = None
    if voice and vk["captions"] and all(x.get("words") for x in voice["sources"]):
        timed = [(w[0], int(w[1]), int(w[2])) for x in voice["sources"] for w in x["words"]]
        cues = _measured_cues(voice["sources"], windows)
    elif voice and vk["captions"]:
        raise CreativeProductionError("CAPTION_TIMING_MISSING", "the stored speech has no measured word times; "
                                      "render the video again")
    else:
        cues = balance_cues(cues, min_cue_ms)
    srt = subtitles.render_srt(cues) if cues else ""
    vtt = subtitles.render_vtt(cues, language=tongue) if cues else ""
    chapters = chapters_for(brief, sb)
    comment = stamp.TEXT if fixture else told["caption"] if told else None
    final, burned = compose.final_encode(sb, joined, mix.path, work, cues=cues, band=band, brand_id=brief.brand_id,
                                         language=tongue, timed_words=timed, chapters=chapters,
                                         comment=comment, without=ED.muted(scenes or []))
    val = checks.validate_video(final, frame=fr, fps=fps, expected_ms=sb.duration_ms,
                                min_ms=spec.min_duration_ms, max_ms=max_ms, srt=srt or None,
                                windows=windows or None)
    vid = out.put("video", final.read_bytes(), label=f"{brief.format_key} {fr[0]}x{fr[1]}@{fps} "
                  + ("(SYNTHETIC)" if out.synthetic else "(includes AI-generated media)"),
                  derived=(joined_sha,), kind="mp4")
    audio_a = out.put("audio_mix", mix.path.read_bytes(), label="mix: TEST FIXTURE recording + own-generated music bed" if fixture else
                      "mix: provider speech + own-generated music bed (ducked, loudness normalised)" if voice
                      else "mix: SYNTHETIC narration guide + SYNTHETIC music bed (ducked, loudness normalised)",
                      kind="wav")
    extra: dict[str, Any] = {}
    if srt:
        extra["srt_sha256"] = out.put("srt", srt.encode(), label="captions (SRT, " + ("measured speech)" if timed else "narration-timed)"), kind="srt",
                                      derived=(vid["asset_sha256"],))["asset_sha256"]
        extra["vtt_sha256"] = out.put("vtt", vtt.encode(), label="captions (WebVTT)", kind="vtt",
                                      derived=(vid["asset_sha256"],))["asset_sha256"]
    poster = rvideo.poster_frame(final, at_ms=min(sb.scenes[0].duration_ms // 2, max(0, sb.duration_ms - 100)))
    extra["poster_sha256"] = out.put("poster", poster.read_bytes(), label="poster frame", kind="png",
                                     derived=(vid["asset_sha256"],))["asset_sha256"]
    low = rvideo.low_res_preview(final, max_side=min(360, max(fr)))
    extra["preview_sha256"] = out.put("preview", low.read_bytes(), label="low-res preview (MP4)", kind="mp4",
                                      derived=(vid["asset_sha256"],))["asset_sha256"]
    return {"primary_sha256": vid["asset_sha256"], "frame": list(fr), "fps": fps, "aspect": aspect,
            "duration_ms": sb.duration_ms, "storyboard_sha256": sb.storyboard_sha256, "joined_sha256": joined_sha,
            "audio_sha256": audio_a["asset_sha256"], "validation": val, "burned_in_captions": burned,
            "caption_band": band.record() if burned else None,
            "cues": len(cues), "srt": srt, "chapters": chapters,
            "caption_timing": ("+".join(sorted({x["timing"] for x in voice["sources"]})) if voice and timed else
                               "estimated_from_text" if cues else None), "windows": [list(w) for w in windows],
            "audio": {"voice": "TEST FIXTURE recording, not AI speech" if voice and fixture else "provider speech" if voice else
                      "SYNTHETIC narration guide (timing guide, not speech)" if voice_in else None,
                      "voice_synthetic": voice is None or fixture, "provider_voice": voice,
                      "music": SND.BED_LABEL,
                      "ducked": mix.ducked,
                      "normalized": mix.normalized, "music_gain_db": gain,
                      "target": "loudnorm I=-16 LUFS, TP=-1.5 dBTP"},
            "watched": W.watch(final, fr, scenes or [], work),
            "lip_sync": ED.lip_sync(ctx, final, scenes or [], work) if voice else [],
            "min_cue_ms": min_cue_ms, "file_comment": comment, **extra}


def remix_video(ctx: Any, out: Any, brief: StructuredCreativeBrief, prior: dict[str, Any], *, work: Path,
                components: tuple[str, ...], music_gain_db: float | None, min_cue_ms: int | None,
                burn_in: bool = True, told: dict[str, Any] | None = None, fixture: bool = False) -> dict[str, Any]:
    """Component repair of a rendered video: the stored joined scenes and storyboard are reused (no scene is
    re-rendered); only the audio level and/or the caption timing change before the final encode."""
    from brain_nexus.media.composer import captions
    from brain_nexus.media.composer.storyboard import ProductionStoryboard
    from brain_nexus.media.render import engine

    if engine.ffmpeg_path() is None:
        raise CreativeProductionError("RENDERER_UNAVAILABLE", "FFmpeg is not installed on this media worker")
    t, b = ctx.tenant_id, ctx.brand_id
    sb = ProductionStoryboard.model_validate(json.loads(ctx.store.get(t, b, prior["storyboard_asset_sha256"])))
    if sb.storyboard_sha256 != prior.get("storyboard_sha256"):
        raise CreativeProductionError("REPAIR_INPUT_MISMATCH", "the stored storyboard is not the production's")
    work.mkdir(parents=True, exist_ok=True)
    joined = work / "joined_in.mp4"
    joined.write_bytes(ctx.store.get(t, b, prior["joined_sha256"]))
    fr = (int(prior["frame"][0]), int(prior["frame"][1]))
    # only scenes that kept the caption strip free get captions again; an older render needs a full regeneration
    was = prior.get("caption_band")
    band = captions.Band(**was) if burn_in and was and engine.capabilities().subtitle_burn_in else None
    res = _finish_video(ctx, out, brief, sb, joined, prior["joined_sha256"], aspect=prior["aspect"], fr=fr,
                        fps=int(prior["fps"]), work=work, band=band, music_gain_db=music_gain_db,
                        min_cue_ms=min_cue_ms, voice=(prior.get("audio") or {}).get("provider_voice"), told=told,
                        fixture=fixture, scenes=list(prior.get("scenes") or []))
    keep = {k: prior[k] for k in ("storyboard_asset_sha256", "scenes", "transitions", "presenter") if k in prior}
    return {**res, **keep, "repaired_components": list(components)}


def render_script(out: Any, brief: StructuredCreativeBrief) -> dict[str, Any]:
    """Scripts and captions: a timed script (storyboard of a faceless Short) with SRT/WebVTT captions."""
    from brain_nexus.media import subtitles
    from brain_nexus.media.composer import compose
    from brain_nexus.media.composer.spec import spec_for
    from brain_nexus.media.composer.storyboard import ProductionScript, ScriptSection, build_storyboard

    spec = spec_for("youtube_short")
    wps = NARRATION_WPS["script_captions"]
    secs = tuple(ScriptSection(kind="hook" if i == 0 else ("cta" if u.role == "takeaway" else "point"),
                               text=timed_text(u, True), heading=u.headline[:80],
                               on_screen=u.headline[:200]) for i, u in enumerate(brief.units))
    script = ProductionScript(script_id=brief.brief_id, title=brief.units[0].headline[:100], sections=secs,
                              words_per_second=wps, source_refs=(brief.brief_id,), language=brief.audience.language)
    sb = build_storyboard(script, spec, frame=(1080, 1920), fps=30, intro=False, outro=False)
    cues, _w = compose.narration_cues(sb)
    cues = balance_cues(cues)
    srt, vtt = subtitles.render_srt(cues), subtitles.render_vtt(cues, language=brief.audience.language)
    doc = {"schema": "bn.creative_script.v1", "label": LANE, "brief_id": brief.brief_id, "hook": brief.messaging.hook,
           "sections": [{"unit_id": u.unit_id, "role": u.role, "start_ms": sc.start_ms, "duration_ms": sc.duration_ms,
                         "on_screen": u.headline, "narration": u.narration} for u, sc in zip(brief.units, sb.scenes,
                                                                                            strict=True)],
           "duration_ms": sb.duration_ms, "disclaimers": [d.text for d in brief.disclaimers],
           "timing": f"estimated at {wps} words per second (no measured narration in the sandbox)", "synthetic": True}
    title, hook = brief.units[0].headline, brief.messaging.hook
    md = "\n".join([f"# {title}", "", *([f"Hook: {hook}", ""] if hook != title else [])] + [
        f"## {i + 1}. {'Hook' if i == 0 else s['on_screen']} ({s['start_ms'] / 1000:.1f}s)\n\n{s['narration']}\n"
        for i, s in enumerate(doc["sections"])] + ["---", *doc["disclaimers"]])
    a = out.put("script", json.dumps(doc, sort_keys=True).encode(), label=f"{brief.brief_id} script (JSON)",
                kind="json")
    out.put("script_md", md.encode(), label=f"{brief.brief_id} script (Markdown)", kind="md")
    out.put("srt", srt.encode(), label="captions (SRT)", kind="srt", derived=(a["asset_sha256"],))
    out.put("vtt", vtt.encode(), label="captions (WebVTT)", kind="vtt", derived=(a["asset_sha256"],))
    errs = subtitles.validate_cues(cues, media_duration_ms=sb.duration_ms)
    return {"primary_sha256": a["asset_sha256"], "duration_ms": sb.duration_ms, "cues": len(cues), "srt": srt,
            "caption_errors": errs, "sections": doc["sections"]}


def placeholders(brief: StructuredCreativeBrief, media: PM.ProviderMedia) -> bool:
    """True while the result still holds sandbox placeholders (labelled SYNTHETIC): a stand-in picture, timing tones or
    the mock presenter. A design is real once its artwork is; a spoken video once every spoken unit has real speech and
    every presenter unit a real clip as well. The own-generated music bed is not a placeholder: it is disclosed."""
    if media.fixture:
        return True
    pictures = bool(media.of("artwork")) or media.drawn
    if brief.format_kind in ("static", "carousel", "thumbnail"):
        return not pictures
    if brief.format_kind != "video":
        return True
    pres, narr = media.of("presenter"), media.of("narration")
    if VIDEO_KINDS[brief.format_key]["voice"] and not all(
            u.unit_id in pres if u.presenter else u.unit_id in narr for u in brief.units):
        return True
    return not pictures  # a presenter may fill every scene, but the thumbnail still shows the picture


def artwork_record(brief: StructuredCreativeBrief, media: PM.ProviderMedia) -> list[dict[str, Any]]:
    """Which picture every unit shows, for the quality checks and the repair."""
    out = []
    for u in brief.units:
        got = media.artwork_for(brief, u.index)
        if got is not None:
            out.append({"unit_id": u.unit_id, "asset_sha256": got.sha256, "source": got.source, "view": got.variant,
                        "dhash": got.art.dhash, "detail": got.art.detail, "flat": got.art.flat, "width": got.art.width,
                        "height": got.art.height})
    return out


def _load_media(ctx: Any, brief: StructuredCreativeBrief, inputs: list[Any] | None, *, require_real: bool,
                reuse: dict[str, dict[str, str]] | None = None, video_repair: dict[str, Any] | None = None
                ) -> PM.ProviderMedia:
    """The verified inputs. ``require_real``: complete and real, or a refusal that names every gap (``real``)."""
    try:
        media = PM.load(ctx, brief, inputs)
    except PM.ProviderMediaRefused as e:
        if require_real and e.code in ("NOT_PROVIDER_MEDIA", "FIXTURE_MIXED"):
            raise CreativeProductionError(RL.CODE, e.message, {"missing": [{
                "kind": e.details.get("role") or "artwork", "unit_id": e.details.get("unit_id"), "need_id": None,
                "reason": e.message}]}) from e
        raise CreativeProductionError(e.code, e.message, e.details) from e
    if require_real:
        lacks = RL.gaps(brief, media) + RL.stored_gaps(ctx, reuse=reuse, video_repair=video_repair)
        if lacks:
            names = ", ".join(f"{g['kind']} {g['unit_id'] or 'of the piece'}" for g in lacks[:8])
            raise CreativeProductionError(RL.CODE, f"{len(lacks)} real asset(s) missing: {names}", {"missing": lacks})
    return media


def _off_subject(brief: StructuredCreativeBrief, direction: Any, media: PM.ProviderMedia) -> list[dict[str, Any]]:
    """Takes pictures out of a directed piece that were ordered for something else than its subject: they stay stored and
    recorded, but they are never shown. What the scene shows instead is in its storyboard."""
    gone = {uid: s for uid, s in direction.scenes.items() if not s.picture_ok}
    out = [{"unit_id": i.unit_id, "asset_sha256": i.asset_sha256, "reasons": list(gone[i.unit_id].picture_reasons)}
           for i in media.inputs if i.role in ("artwork", "b_roll") and i.unit_id in gone]
    media.left_out = frozenset(x["asset_sha256"] for x in out)
    media.own_only = brief.format_kind == "video"  # a scene shows what was made for it, or its diagram: never another's picture
    return out


def required_sentences(brief: StructuredCreativeBrief) -> list[str]:
    """The fixed English sentences whose version in the language of the piece it shows. A named source is no such sentence."""
    out = [d.text for d in brief.disclaimers if d.kind != "source"]
    if brief.audience.language != "en" and len(out) == len(brief.disclaimers) == 1 and DR.direction_for(brief) is None and any(
            s in ill.DIAGRAMS for s in unit_scenes(brief)):
        out.append(ill.DIAGRAM_NOTE)  # a directed piece says it in its diagram
    return out


def draft_wording(brief: StructuredCreativeBrief) -> list[str]:
    """The required sentences this piece can only show in a wording that nobody has approved yet. Allowed in development
    and tests; refused in staging and production (``WORDING_NOT_APPROVED``), where a sentence that has no wording at all in the
    language of the piece is refused too (``WORDING_MISSING``): the check would hold the finished piece, and by then it is paid."""
    import os

    from brain_nexus.config.environment import DEPLOYED, canonical_env, image_profile

    language, needed = brief.audience.language, required_sentences(brief)
    server = canonical_env(os.environ.get("BN_ENV")) in DEPLOYED or image_profile() == "production"
    lang.fresh()  # a withdrawn approval counts from here on
    with lang.for_brand(brief.tenant_id, brief.brand_id):
        drafts = [s for s in needed if lang.draft(language, s)]
        missing = [s for s in needed if lang.shown(language, s) == s] if server and language != "en" else []
    if missing:
        raise CreativeProductionError("WORDING_MISSING", "a required sentence has no wording in the language of the piece", {"sentences": missing})
    if drafts and server:
        raise CreativeProductionError("WORDING_NOT_APPROVED", "a required sentence has no approved wording in the "
                                      f"language of the piece ({lang.DRAFT_NOTE})", {"sentences": drafts})
    return drafts


def _says_why(make: Any) -> Any:
    """A diagram that cannot be drawn refuses the piece with its reason; it never ends as an unexplained server error."""
    from functools import wraps

    from brain_nexus.media.creative.diagrams import DiagramError

    @wraps(make)
    def run(ctx: Any, brief: StructuredCreativeBrief, *a: Any, **kw: Any) -> dict[str, Any]:
        try:
            with lang.for_brand(brief.tenant_id, brief.brand_id):
                return make(ctx, brief, *a, **kw)
        except DiagramError as e:
            raise CreativeProductionError("DIAGRAM_NOT_DRAWN", str(e)) from e
    return run


def _logo_mark(ctx: Any, x: dict[str, Any]) -> Any:
    """One approved version of the brand's logo, read from this brand's own files."""
    from brain_nexus.media.creative import logo as LG
    from brain_nexus.media.store import AssetCorrupted, AssetNotFound

    try:
        return LG.Mark.of(ctx.store.get(ctx.tenant_id, ctx.brand_id, x["asset_sha256"]), x.get("variant") or "any", x.get("ground") or "")
    except (AssetNotFound, AssetCorrupted) as e:
        raise CreativeProductionError("INPUT_ASSET_NOT_FOUND", "the brand's logo cannot be read: upload it again or archive it") from e


@_says_why
def produce_brief(ctx: Any, brief: StructuredCreativeBrief, *, aspects: tuple[str, ...] | None = None,
                  scale: int = 1, artwork_results: dict[str, Any] | None = None, burn_in: bool = True,
                  overrides: dict[str, dict[str, Any]] | None = None, reuse: dict[str, dict[str, str]] | None = None,
                  only_layers: dict[str, list[str]] | None = None, video_repair: dict[str, Any] | None = None,
                  provider_inputs: list[Any] | None = None, require_real: bool = False, brand_name: str = "",
                  brand_logo: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """``brand_name``: the brand's own name, shown small on a directed piece; ``brand_logo``: the approved versions of its logo
    (``references.logo_for``), which then stand in its place. ``require_real``: a real production. A missing or stand-in picture, voice or presenter clip refuses the piece
    (``REAL_ASSET_MISSING``) before anything is rendered or stored; there is no fallback."""
    from brain_nexus.media.composer.produce import _Out, rights_manifest
    from brain_nexus.media.rights import DRAFT_WORDING_MARK

    unapproved = draft_wording(brief)
    brief = PM.presented(brief, provider_inputs)
    media = _load_media(ctx, brief, provider_inputs, require_real=require_real, reuse=reuse, video_repair=video_repair)
    direction = DR.direction_for(brief)
    left_out = _off_subject(brief, direction, media) if direction is not None else []
    media.drawn = require_real and direction is not None and not media.fixture
    media.brand_name = " ".join(brand_name.split())[:40] if direction is not None else ""
    logos = list(brand_logo or []) if direction is not None else []
    media.logos = tuple(_logo_mark(ctx, x) for x in logos)
    if not R.available():
        raise CreativeProductionError("RENDERER_UNAVAILABLE", "Node.js with Playwright/Chromium is not available")
    if brief.calculation is not None:
        dset.verify_any(brief.calculation)  # numbers on screen only from a verified calculation (recomputed here)
    asp = tuple(a for a in (aspects or brief.visual.aspects[:1]) if a in brief.visual.aspects)
    if not asp:
        raise CreativeProductionError("ASPECT_NOT_SUPPORTED", f"{brief.format_key} renders {brief.visual.aspects}")
    refs = tuple(dict.fromkeys([brief.brief_id, *(e.ref_id for e in brief.evidence)]))[:40]
    synthetic = media.stand_ins = placeholders(brief, media)
    out = _Out(ctx, synthetic, refs, parents=tuple(dict.fromkeys(i.asset_sha256 for i in media.inputs if i.asset_sha256 not in media.left_out)),
               marks=(DRAFT_WORDING_MARK,) if unapproved else ())
    for i in media.inputs:
        if i.asset_sha256 in media.left_out:
            continue  # recorded in ``pictures_left_out``; it is no part of the piece
        out.add_input(f"provider_{i.role}", i.asset_sha256, media.records[i.asset_sha256],
                      {"status": "TEST_FIXTURE" if media.fixture else "CHECKED_AT_GENERATION_BY_GATEWAY", "receipt": i.receipt})
    for x in logos:
        out.add_input("brand_logo", x["asset_sha256"], ctx.store.head(ctx.tenant_id, ctx.brand_id, x["asset_sha256"]),
                      {"status": "APPROVED_BRAND_LOGO", "reference": x["reference_id"], "rights": x["rights"]})
    arts = media.of("artwork")
    art_in = arts.get(None) or next(iter(arts.values()), None)
    if art_in is not None:
        artwork_results = {"decision": "TEST_FIXTURE" if media.fixture else "STORED_PROVIDER_ASSET",
                           "reason": stamp.TEXT if media.fixture else "authorized provider image composed",
                           "provider_id": art_in.provider_id, "synthetic": media.fixture, "receipt": art_in.receipt,
                           "asset": {"sha256": art_in.asset_sha256}}
    work = ctx.scratch(f"creative-{brief.brief_id}")
    result: dict[str, Any] = {"label": LANE, "brief_id": brief.brief_id, "brief_sha256": brief.brief_sha256,
                              "format_key": brief.format_key, "format_kind": brief.format_kind,
                              "platform": brief.platform, "aspects": list(asp), "scale": scale, "synthetic": synthetic,
                              "fixture": media.fixture, "require_real": require_real, "brand_name": media.brand_name, "draft_wording": unapproved,
                              "notices_used": [asdict(n) for n in lang.used(brief.audience.language, required_sentences(brief))],
                              **({"brand_logo": logos} if logos else {}),
                              "publish_status": "BLOCKED", "approval_effect": "NONE",
                              "provider_inputs": [i.model_dump(mode="json") for i in media.inputs],
                              "artwork": {"stand_in": None if art_in is not None or media.drawn else art.STAND_IN,
                                          "designed": media.drawn,  # every scene is carried by its presenter, diagram or words
                                          "style": brief.visual.artwork.style,
                                          "scenes": [] if arts else unit_scenes(brief),
                                          "gateway": artwork_results or {"decision": "NOT_SENT",
                                                                         "reason": "no gateway answer replayed"},
                                          "used_in_render": art_in is not None, "units": artwork_record(brief, media)},
                              "layout_version": LAYOUT_VERSION,
                              "fonts": fnt.resolve(brief.brand_id).record(), "language": brief.audience.language,
                              "ai_disclosure": ai_disclosure(brief, media)}
    if brief.format_kind in ("static", "carousel", "thumbnail"):
        result["pages"] = render_statics(ctx, out, brief, aspects=asp, scale=scale,
                                         thumbnail=brief.format_kind == "thumbnail", work=work / "statics",
                                         overrides=overrides, reuse=reuse, only_layers=only_layers, media=media, direction=direction)
        result["primary_sha256"] = result["pages"][0]["asset_sha256"]
    elif brief.format_kind == "video" and video_repair:
        man = json.loads(ctx.store.get(ctx.tenant_id, ctx.brand_id, video_repair["prior_manifest_sha256"]))
        prior = (man.get("production") or {})
        if prior.get("brief_sha256") != brief.brief_sha256 or not prior.get("video"):
            raise CreativeProductionError("REPAIR_INPUT_MISMATCH", "the prior production is not a video of this brief")
        result["video"] = remix_video(ctx, out, brief, prior["video"], work=work / "remix",
                                      components=tuple(video_repair.get("components") or ()),
                                      music_gain_db=video_repair.get("music_gain_db"),
                                      min_cue_ms=video_repair.get("min_cue_ms"), burn_in=burn_in,
                                      told=ai_disclosure(brief, media), fixture=media.fixture)
        result["primary_sha256"] = result["video"]["primary_sha256"]
        result["scale"] = prior.get("scale", scale)
        result["aspects"] = prior.get("aspects", list(asp))
        if prior.get("thumbnail"):
            result["thumbnail"] = prior["thumbnail"]  # unchanged by an audio/caption repair (stored asset reused)
            out.assets.append({"role": "thumbnail", "asset_sha256": prior["thumbnail"]["asset_sha256"],
                               "mime_type": "image/png", "synthetic": synthetic, "publish_status": "BLOCKED",
                               "reused": True})
    elif brief.format_kind == "video":
        result["video"] = render_video(ctx, out, brief, aspect=asp[0], scale=scale, work=work / "video",
                                       burn_in=burn_in, media=media, overrides=overrides, direction=direction)
        result["primary_sha256"] = result["video"]["primary_sha256"]
        if brief.platform == "youtube":  # thumbnail from the lead unit (16:9 long-form / 9:16 Shorts)
            ta = "16:9" if asp[0] == "16:9" else "9:16"
            lead = brief.model_copy(update={"units": brief.units[:1], "format_kind": "thumbnail"})
            result["thumbnail"] = render_statics(ctx, out, lead, aspects=(ta,), scale=scale, thumbnail=True,
                                                 work=work / "thumb", media=media, overrides=overrides, direction=direction)[0]
    else:
        result["script"] = render_script(out, brief)
        result["primary_sha256"] = result["script"]["primary_sha256"]
    if direction is not None:
        result["storyboard"] = BOARD.document(brief, direction, (result.get("video") or {}).get("scenes"))
        result["pictures_left_out"] = left_out
    manifest = rights_manifest(out, as_of=ctx.as_of, use=brief.platform,
                               inherited=not unapproved and media.cleared(use=brief.platform, as_of=ctx.as_of))
    result["rights"] = {"publishable": manifest["publishable"], "records": len(manifest["records"]),
                        "not_cleared": [r["asset_sha256"] for r in manifest["records"]
                                        if not r["synthetic"] and not r["decision"]["publishable"]],
                        "inputs": media.rights(use=brief.platform, as_of=ctx.as_of)}
    man = out.put("manifest", json.dumps({"production": {k: v for k, v in result.items() if k != "pages"},
                                          "rights_manifest": manifest}, sort_keys=True, default=str).encode(),
                  label=f"{brief.brief_id} production manifest", kind="json")
    result["manifest_sha256"] = man["asset_sha256"]
    result["assets"] = [{k: a.get(k) for k in ("role", "asset_sha256", "mime_type", "bytes", "width", "height",
                                               "duration_ms", "synthetic", "publish_status", "unit_id", "aspect")}
                        for a in out.assets]
    return result


def dispatch(ctx: Any, brief: StructuredCreativeBrief, *, artwork_results: dict[str, Any] | None = None,
             idempotency_key: str | None = None, repair_of: str | None = None,
             provider_inputs: list[Any] | None = None, require_real: bool = False, brand_name: str = "",
             brand_logo: list[dict[str, Any]] | None = None, **kw: Any) -> dict[str, Any]:
    """``queue`` mode: one ``creative_render`` media job on a media worker (the artwork gateway answer travels in the
    job's server-side ``internal`` inputs, never in client parameters); ``inprocess``: run here. ``require_real``: as in
    ``produce_brief``; checked here before a job is queued, on the worker again, and in the result."""
    from brain_nexus.media.render import remote

    draft_wording(brief)  # refused here already, before a job is queued
    if not remote.should_dispatch(ctx):
        res = produce_brief(ctx, brief, artwork_results=artwork_results, provider_inputs=provider_inputs,
                            require_real=require_real, brand_name=brand_name, brand_logo=brand_logo, **kw)
        return {**res, "repair_of": repair_of} if repair_of else res
    vr = kw.get("video_repair")
    if require_real:
        _load_media(ctx, PM.presented(brief, provider_inputs), provider_inputs, require_real=True, reuse=kw.get("reuse"),
                    video_repair=vr)
    params = {"brief": brief.model_dump(mode="json"), "aspects": list(kw.get("aspects") or ()),
              "scale": int(kw.get("scale") or 1), "burn_in": bool(kw.get("burn_in", True)),
              "overrides": kw.get("overrides") or {}, "reuse": kw.get("reuse") or {},
              "only_layers": kw.get("only_layers") or {}, "repair_of": repair_of, "video_repair": vr,
              "provider_media": sorted({i.asset_sha256 for i in provider_inputs or ()})}
    shas = [sha for layers in (kw.get("reuse") or {}).values() for sha in layers.values()]
    shas += params["provider_media"]
    if vr:  # the worker reads the prior manifest, storyboard and joined scenes from the shared store
        man = json.loads(ctx.store.get(ctx.tenant_id, ctx.brand_id, vr["prior_manifest_sha256"]))
        v = (man.get("production") or {}).get("video") or {}
        shas += [vr["prior_manifest_sha256"], *(x for x in (v.get("storyboard_asset_sha256"), v.get("joined_sha256"),
                                                             ((v.get("audio") or {}).get("provider_voice") or {}).get(
                                                                 "track_sha256"),
                                                             (man.get("production") or {}).get("thumbnail", {}).get(
                                                                 "asset_sha256")) if x)]
    internal: dict[str, Any] = {"artwork": artwork_results} if artwork_results else {}
    if provider_inputs:  # verified by the API against the database; the worker re-checks scope, hash and provenance
        internal["provider_inputs"] = [i.model_dump(mode="json") for i in provider_inputs]
    if brand_name:
        internal["brand_name"] = brand_name
    if brand_logo:  # no client parameter, so it is part of the job's key: with another logo the same brief is another job
        internal["brand_logo"] = brand_logo
        shas += [x["asset_sha256"] for x in brand_logo]
        idempotency_key = idempotency_key and f"{idempotency_key}-logo-{_sha(json.dumps(brand_logo, sort_keys=True).encode())[:12]}"
        idempotency_key = idempotency_key or ("real-" if require_real else "auto-") + "creative_render-" + _sha(json.dumps(
            [params, brand_logo], sort_keys=True, default=str).encode())[:48]
    with lang.for_brand(brief.tenant_id, brief.brand_id):
        words = lang.used(brief.audience.language, required_sentences(brief))
    if words:  # the worker has no database to ask
        internal["notices"] = [asdict(n) for n in words]
        idempotency_key = (idempotency_key or ("real-" if require_real else "auto-") + "creative_render-" + _sha(json.dumps(
            params, sort_keys=True, default=str).encode())[:48]) + f"-w-{_sha(json.dumps([n.sha256 for n in words]).encode())[:12]}"
    if require_real:
        internal["require_real"] = True
        # the mode is no client parameter, so it is part of the job's key: a draft of the same brief is another job
        idempotency_key = idempotency_key or "real-creative_render-" + _sha(json.dumps(
            params, sort_keys=True, default=str).encode())[:48]
    res = remote.run_job(ctx, "creative_render", params, internal=internal or None, input_shas=shas,
                         idempotency_key=idempotency_key)
    if require_real and (res.get("require_real") is not True or (brief.format_kind != "text" and
                                                                 res.get("synthetic") is not False)):
        raise CreativeProductionError("REAL_MODE_NOT_CONFIRMED", "the media worker did not confirm a real production; "
                                      "its result is not used")
    return res


__all__ = ["CreativeProductionError", "LAYERS", "balance_cues", "composite", "dispatch", "remix_video", "dhash", "frame_for",
           "layer_consistency",
           "page_spec", "presenter_window", "produce_brief", "render_script", "render_statics", "render_video",
           "storyboard_for"]
