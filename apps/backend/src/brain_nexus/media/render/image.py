"""Static image rendering with Pillow (Batch 7 lane C, sandbox, pre-T00).

Deterministic: Pillow 13.0.0 + its bundled default font only (no host fonts), fixed encoder settings, no metadata
(no timestamps, no EXIF). The layout is the clearly-labelled ``SANDBOX_LAYOUT`` (palette ``skills_creative.SANDBOX_STYLE``,
NOT a brand profile: no brand palette, typeface or logo is invented) unless the caller passes an explicit palette from
the brand style registry. Every render records its checks:

* ``safe_area``: each text box lies inside the frame minus the configured safe zone;
* ``fits``: the wrapped text fits its box at a font size >= the legibility minimum (never silently clipped);
* ``contrast``: WCAG contrast ratio of text vs background >= 4.5 (3.0 for large text), from ``skills_creative``.

Renders: ``render_creative`` (generic layout), ``static_creative`` (W10/W12 static post, WhatsApp dims from
``CREATIVE_PROFILES``), ``thumbnail`` (16:9 1280x720 and 9:16 from the PROPOSED YouTube profiles), ``scene_card`` (one
video frame per storyboard shot).
"""

from __future__ import annotations

import io
import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.agents.central_brain.skills_creative import (
    CREATIVE_PROFILES,
    DISPLAY_WIDTH_PX,
    LEGIBILITY,
    SANDBOX_STYLE,
    contrast_ratio,
)
from brain_nexus.media.render.engine import font

_HEX = r"^#[0-9A-Fa-f]{6}$"
LINE_HEIGHT = 1.25
MIN_FONT_PX = 24
SANDBOX_LABEL = "SANDBOX LAYOUT - NOT BRAND APPROVED - SYNTHETIC"
SANDBOX_LAYOUT: dict[str, Any] = {
    "layout_id": "sandbox.layout.v1",
    "brand_approved": False,
    "palette": dict(SANDBOX_STYLE["palette"]),
    "typeface": "Aileron Regular (Pillow bundled default)",
    "bands": {"headline": (0.18, 0.50), "body": (0.52, 0.80), "footer": (0.84, 0.95)},
    "font_px": {"headline": 0.075, "body": 0.042, "footer": 0.030},
    "note": "sandbox layout for local rendering tests; the owner must supply a brand profile before any real use",
}

PROFESSIONAL_LAYOUTS: dict[str, dict[str, Any]] = {
    "gradient_brand": {
        "layout_id": "sandbox.gradient_brand.v1",
        "bg_type": "gradient",
        "gradient_angle": 135,
        "text_on_dark": True,
        "bands": {"headline": (0.08, 0.38), "body": (0.42, 0.72), "footer": (0.78, 0.92)},
        "font_px": {"headline": 0.085, "body": 0.044, "footer": 0.028},
        "decor": ("top_bar", "corner_circle"),
    },
    "split_accent": {
        "layout_id": "sandbox.split_accent.v1",
        "bg_type": "split",
        "split_ratio": 0.38,
        "thumb_split_ratio": 0.62,  # thumbnails: the headline is the whole design and lives inside the band
        "text_on_dark": False,
        "headline_on_dark": True,
        "bands": {"headline": (0.08, 0.34), "body": (0.42, 0.72), "footer": (0.80, 0.93)},
        "font_px": {"headline": 0.080, "body": 0.044, "footer": 0.028},
        "decor": ("accent_stripe",),
    },
    "dark_modern": {
        "layout_id": "sandbox.dark_modern.v1",
        "bg_type": "solid_dark",
        "text_on_dark": True,
        "bands": {"headline": (0.12, 0.42), "body": (0.46, 0.74), "footer": (0.80, 0.94)},
        "font_px": {"headline": 0.085, "body": 0.044, "footer": 0.028},
        "decor": ("accent_line", "corner_dot"),
    },
    "card_elevated": {
        "layout_id": "sandbox.card_elevated.v1",
        "bg_type": "card",
        "text_on_dark": False,
        "bands": {"headline": (0.12, 0.38), "body": (0.42, 0.70), "footer": (0.76, 0.90)},
        "font_px": {"headline": 0.078, "body": 0.044, "footer": 0.028},
        "decor": ("card_shadow",),
    },
}


class TextBlock(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Literal["headline", "body", "footer", "label"]
    text: str = Field(max_length=600)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(ge=1)
    h: int = Field(ge=1)
    font_px: int = Field(ge=8, le=400)
    color: str = Field(pattern=_HEX)
    align: Literal["left", "center"] = "left"
    check_safe_area: bool = True


class CreativeSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    width: int = Field(ge=64, le=4096)
    height: int = Field(ge=64, le=4096)
    background: str = Field(pattern=_HEX)
    accent: str | None = Field(default=None, pattern=_HEX)
    safe_zone: dict[str, int]
    blocks: tuple[TextBlock, ...] = ()
    image_format: Literal["png", "jpeg"] = "png"
    jpeg_quality: int = Field(default=90, ge=50, le=95)
    background_image: bytes | None = None  # a stored, rights-checked asset (decoded by Pillow, cover-fit)
    # M40 closure: True only when background_image was drawn by this module (a PROFESSIONAL_LAYOUTS background).
    # Its pixels behind each text block are then measured (worst case); a third-party image stays unverified.
    background_generated: bool = False
    layout_id: str = SANDBOX_LAYOUT["layout_id"]
    sandbox_label: bool = True
    # Batch 9 lane 4: brand template typography (a verified, sha256-pinned open font file) and the status label text
    font_file: str | None = None
    label_text: str | None = None
    # Mission 40 recovery: legibility tone adjustments the layout made to brand colours (reported, never silent)
    adjustments: tuple[str, ...] = ()


class BlockCheck(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: str
    lines: tuple[str, ...]
    font_px: int
    fits: bool
    safe_area_ok: bool
    contrast: float
    contrast_ok: bool


class RenderedImage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    data: bytes
    mime_type: Literal["image/png", "image/jpeg"]
    width: int
    height: int
    checks: tuple[BlockCheck, ...]
    ok: bool
    layout_id: str
    adjustments: tuple[str, ...] = ()


def _wrap(text: str, f: Any, width: int) -> list[str]:
    out: list[str] = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split():
            cand = f"{cur} {word}".strip()
            if cur and f.getlength(cand) > width:
                out.append(cur)
                cur = word
            else:
                cur = cand
        if cur:
            out.append(cur)
    return out


def _font(size: int, font_file: str | None = None) -> Any:
    if font_file is None:
        return font(size)
    from PIL import ImageFont

    return ImageFont.truetype(font_file, size=size)


def _fit(text: str, b: TextBlock, font_file: str | None = None) -> tuple[list[str], int, bool]:
    """Largest size <= b.font_px whose wrapped lines fit the box; shrinking stops at MIN_FONT_PX (then fits=False)."""
    size = b.font_px
    floor = min(MIN_FONT_PX, b.font_px)
    while True:
        f = _font(size, font_file)
        lines = _wrap(text, f, b.w)
        widest = max((f.getlength(x) for x in lines), default=0)
        if len(lines) * size * LINE_HEIGHT <= b.h and widest <= b.w:
            return lines, size, True
        if size <= floor:
            return lines, size, False
        size = max(floor, int(size * 0.9))


def _inside(b: TextBlock, spec: CreativeSpec) -> bool:
    z = spec.safe_zone
    return (b.x >= z.get("left_px", 0) and b.y >= z.get("top_px", 0)
            and b.x + b.w <= spec.width - z.get("right_px", 0) and b.y + b.h <= spec.height - z.get("bottom_px", 0))


def _cover(img_bytes: bytes, w: int, h: int):
    from PIL import Image

    src = Image.open(io.BytesIO(img_bytes))
    src.load()
    src = src.convert("RGB")
    scale = max(w / src.width, h / src.height)
    rs = src.resize((max(w, round(src.width * scale)), max(h, round(src.height * scale))), Image.Resampling.LANCZOS)
    left, top = (rs.width - w) // 2, (rs.height - h) // 2
    return rs.crop((left, top, left + w, top + h))


def _hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _lerp_color(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(a + (b - a) * t) for a, b in zip(c1, c2))  # type: ignore[return-value]


def _draw_gradient(img: Any, c1: str, c2: str, angle_deg: float = 135) -> None:
    """Fill img with a linear gradient from c1 to c2 at the given angle."""
    from PIL import ImageDraw

    w, h = img.size
    rgb1, rgb2 = _hex_to_rgb(c1), _hex_to_rgb(c2)
    rad = math.radians(angle_deg)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    d = ImageDraw.Draw(img)
    for y in range(h):
        for x in range(0, w, max(1, w // 100)):
            t = max(0.0, min(1.0, (x * cos_a + y * sin_a) / (w * abs(cos_a) + h * abs(sin_a) + 1)))
            c = _lerp_color(rgb1, rgb2, t)
            x_end = min(x + max(1, w // 100), w)
            d.rectangle((x, y, x_end - 1, y), fill=c)


def _draw_gradient_fast(img: Any, c1: str, c2: str, angle_deg: float = 135) -> None:
    """Fast gradient using numpy if available, otherwise vertical bands."""
    w, h = img.size
    rgb1, rgb2 = _hex_to_rgb(c1), _hex_to_rgb(c2)
    try:
        import numpy as np
        rad = math.radians(angle_deg)
        cos_a, sin_a = math.cos(rad), math.sin(rad)
        xs = np.arange(w, dtype=np.float32)
        ys = np.arange(h, dtype=np.float32)
        xg, yg = np.meshgrid(xs, ys)
        proj = xg * cos_a + yg * sin_a
        t = (proj - proj.min()) / (proj.max() - proj.min() + 1e-6)
        pixels = np.zeros((h, w, 3), dtype=np.uint8)
        for i in range(3):
            pixels[:, :, i] = (rgb1[i] + (rgb2[i] - rgb1[i]) * t).astype(np.uint8)
        from PIL import Image
        img.paste(Image.fromarray(pixels), (0, 0))
    except ImportError:
        from PIL import ImageDraw
        d = ImageDraw.Draw(img)
        for x in range(w):
            t = x / max(1, w - 1)
            c = _lerp_color(rgb1, rgb2, t)
            d.line([(x, 0), (x, h - 1)], fill=c)


Box = tuple[int, int, int, int]  # x0, y0, x1, y1

# Mission 40 recovery (defect D). Text on a layout-drawn dark area uses these colours; the dark area's colours are
# toned (never the threshold) until every pixel the text can sit on meets the WCAG minimum plus a margin.
ON_DARK = {"headline": "#FFFFFF", "body": "#F1F4F8", "footer": "#DCE3EA", "label": "#DCE3EA"}
ON_DARK_ALT = "#0F172A"  # dark text, used instead when a brand colour is light enough to carry it unchanged
CONTRAST_MARGIN = 0.25
# Never darken a brand colour by more than 30 % (sRGB). A palette that needs more is not this layout's palette: the
# pixel check then fails and the render is held for a human, instead of silently replacing the brand colour.
TONE_FLOOR = 0.70
SOLID_DARK = "#1A1A2E"


def _rgb_hex(c: tuple[int, int, int]) -> str:
    return "#%02X%02X%02X" % c


def _scale_hex(hx: str, f: float) -> str:
    return _rgb_hex(tuple(max(0, min(255, round(v * f))) for v in _hex_to_rgb(hx)))  # type: ignore[arg-type]


def _envelope(stops: list[str], brightest: bool) -> str:
    """Per-channel max (brightest possible pixel) or min (darkest) over a linear sRGB blend of ``stops``: every
    gradient pixel lies inside this envelope, so a text colour that passes against it passes on every pixel."""
    rgbs = [_hex_to_rgb(s) for s in stops]
    pick = max if brightest else min
    return _rgb_hex(tuple(pick(c[i] for c in rgbs) for i in range(3)))  # type: ignore[arg-type]


def _dark_area_tone(stops: list[str], need: float) -> tuple[list[str], dict[str, str], float]:
    """Colours for a layout-drawn text area. Returns (stops, text colour per role, scale factor applied).

    1. If dark text already reads on the darkest possible pixel (a light brand colour), keep the colours unchanged
       and use dark text (no adjustment).
    2. Otherwise darken the stops together in small steps until the light text colours pass on the brightest
       possible pixel. Stops at ``TONE_FLOOR``: if that is not enough the caller's pixel check fails (no bypass)."""
    if contrast_ratio(ON_DARK_ALT, _envelope(stops, brightest=False)) >= need:
        return stops, {r: ON_DARK_ALT for r in ON_DARK}, 1.0
    f = 1.0
    while True:
        cand = [_scale_hex(s, f) for s in stops]
        env = _envelope(cand, brightest=True)
        if all(contrast_ratio(c, env) >= need for c in ON_DARK.values()) or f <= TONE_FLOOR:
            return cand, dict(ON_DARK), f
        f = max(TONE_FLOOR, round(f - 0.02, 4))


def _overlaps(a: Box, b: Box, pad: int = 0) -> bool:
    return a[0] - pad < b[2] and b[0] - pad < a[2] and a[1] - pad < b[3] and b[1] - pad < a[3]


def _clear(box: Box, avoid: list[Box], pad: int) -> bool:
    return not any(_overlaps(box, a, pad) for a in avoid)


def _split_line(h: int, want: int, avoid: list[Box], pad: int) -> int:
    """The split edge closest to ``want`` that crosses no text box (a hard colour edge through text is unreadable)."""
    def ok(y: int) -> bool:
        return all(not (b[1] - pad < y < b[3] + pad) for b in avoid)

    if ok(want):
        return want
    cands = [c for b in avoid for c in (b[1] - pad, b[3] + pad) if 0 < c < h and ok(c)]
    return min(cands, key=lambda c: abs(c - want)) if cands else want


def _draw_decorations(d: Any, w: int, h: int, pal: dict[str, str], decor: tuple[str, ...],
                      avoid: list[Box] | None = None) -> list[str]:
    """Draw decorative geometric elements; a decoration is moved, shrunk or skipped rather than drawn under text.
    Returns the names of skipped decorations (reported, for review)."""
    avoid = avoid or []
    accent = pal.get("accent", "#C8811A")
    secondary = pal.get("secondary", "#3E7CB1")
    pad = max(6, min(w, h) // 90)
    skipped: list[str] = []
    for elem in decor:
        if elem == "top_bar":
            box = (0, 0, w, max(6, h // 80))
            if _clear(box, avoid, pad):
                d.rectangle(box, fill=accent)
            else:
                skipped.append(elem)
        elif elem == "accent_stripe":
            box = (w - max(8, w // 50), 0, w, h)
            if _clear(box, avoid, pad):
                d.rectangle(box, fill=accent)
            else:
                skipped.append(elem)
        elif elem == "accent_line":
            th = max(3, h // 200)
            x0, x1 = int(w * 0.08), int(w * 0.35)
            ys = [int(h * 0.40)]
            spans = sorted((b[1], b[3]) for b in avoid)
            ys += [(a[1] + b[0]) // 2 for a, b in zip(spans, spans[1:]) if b[0] - a[1] > 3 * th + 2 * pad]
            ok_ys = [y for y in ys if _clear((x0, y, x1, y + th), avoid, pad)]
            if ok_ys:
                y = min(ok_ys, key=lambda v: abs(v - int(h * 0.40)))
                d.rectangle((x0, y, x1, y + th), fill=accent)
            else:
                skipped.append(elem)
        elif elem in ("corner_circle", "corner_dot"):
            r = min(w, h) // 6 if elem == "corner_circle" else max(6, min(w, h) // 25)
            floor = max(6, r // 4)
            drawn = False
            while r >= floor and not drawn:
                # anchored at the top-right corner; it bleeds off the frame edge before it may touch any text
                for shift in (0.0, 0.35, 0.6):
                    x1, y0 = w - int(w * 0.05) + int(r * shift), int(h * 0.05) - int(r * shift)
                    box = (x1 - r, y0, x1, y0 + r)
                    if _clear(box, avoid, pad):
                        fill = secondary if elem == "corner_circle" else accent
                        d.ellipse(box, fill=fill)
                        drawn = True
                        break
                r = int(r * 0.7)
            if not drawn:
                skipped.append(elem)
        elif elem == "card_shadow":  # the card is the text surface itself (light), not an obstacle
            margin = int(min(w, h) * 0.06)
            shadow_off = max(3, min(w, h) // 100)
            d.rounded_rectangle((margin + shadow_off, margin + shadow_off, w - margin + shadow_off,
                                 h - margin + shadow_off), radius=max(8, min(w, h) // 50), fill="#D5DCE4")
            d.rounded_rectangle((margin, margin, w - margin, h - margin),
                                radius=max(8, min(w, h) // 50), fill="#FFFFFF")
    return skipped


def _on_light(role: str, pal: dict[str, str]) -> str:
    return pal["primary"] if role == "headline" else pal["text"]


def _professional_frame(w: int, h: int, layout: dict[str, Any], pal: dict[str, str], blocks: tuple[TextBlock, ...],
                        *, split_ratio: float | None = None) -> tuple[bytes, tuple[TextBlock, ...], tuple[str, ...]]:
    """Draw a PROFESSIONAL_LAYOUTS background around ``blocks`` and colour each block for the pixels it sits on.

    Returns (PNG background, recoloured blocks, adjustments). The renderer then measures the real pixels behind every
    block (``render_creative``), so a palette that cannot be made legible within ``TONE_FLOOR`` still fails."""
    from PIL import Image, ImageDraw

    need = LEGIBILITY["contrast_normal"] + CONTRAST_MARGIN
    bg_type = layout.get("bg_type", "solid")
    pad = max(8, min(w, h) // 60)
    avoid: list[Box] = [(b.x, b.y, b.x + b.w, b.y + b.h) for b in blocks if b.text.strip()]
    adjustments: list[str] = []
    p = dict(pal)
    img = Image.new("RGB", (w, h), p["background"])
    d = ImageDraw.Draw(img)
    dark_rows: tuple[int, int] | None = None
    on_dark: dict[str, str] = dict(ON_DARK)

    def toned(names: list[str]) -> None:
        nonlocal on_dark
        stops, on_dark, f = _dark_area_tone([p[n] for n in names], need)
        for n, s in zip(names, stops):
            if s != p[n]:
                adjustments.append(f"{n} {p[n]}->{s} (legibility tone x{f:.2f}, text contrast >= {need:.2f})")
                p[n] = s

    if bg_type == "gradient":
        toned(["primary", "secondary"])
        _draw_gradient_fast(img, p["primary"], p["secondary"], layout.get("gradient_angle", 135))
        dark_rows = (0, h)
    elif bg_type == "split":
        want = int(h * (split_ratio if split_ratio is not None else layout.get("split_ratio", 0.35)))
        split_y = _split_line(h, want, avoid, pad)
        if split_y != want:
            adjustments.append(f"split edge moved {want}->{split_y}px to clear text")
        toned(["primary"])
        d.rectangle((0, 0, w, split_y), fill=p["primary"])
        dark_rows = (0, split_y)
    elif bg_type == "solid_dark":
        d.rectangle((0, 0, w, h), fill=SOLID_DARK)
        dark_rows = (0, h)
    elif bg_type == "card":
        _draw_gradient_fast(img, "#F0F4F8", "#E2E8F0", 180)
    skipped = _draw_decorations(d, w, h, p, tuple(layout.get("decor", ())), avoid)
    adjustments += [f"decoration {s} skipped: it would sit under text" for s in skipped]

    out: list[TextBlock] = []
    for b in blocks:
        if dark_rows is not None and dark_rows[0] <= b.y and b.y + b.h <= dark_rows[1]:
            color = on_dark.get(b.role, ON_DARK["body"])
        else:
            color = _on_light(b.role, p)
        out.append(b.model_copy(update={"color": color}))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue(), tuple(out), tuple(adjustments)


def _apply_professional_bg(img: Any, layout: dict[str, Any], pal: dict[str, str]) -> None:
    """Back-compat helper (no text known): draw the layout background into ``img``. Callers that place text use
    ``_professional_frame``, which also colours the text for the pixels it sits on."""
    data, _, _ = _professional_frame(img.size[0], img.size[1], layout, pal, ())
    from PIL import Image

    img.paste(Image.open(io.BytesIO(data)).convert("RGB"), (0, 0))


def _worst_contrast(bg: Any, color: str, box: tuple[int, int, int, int]) -> float:
    """Lowest contrast of ``color`` against any pixel colour of ``bg`` inside ``box`` (clamped to the frame)."""
    x0, y0 = max(0, box[0]), max(0, box[1])
    x1, y1 = min(bg.width, box[2]), min(bg.height, box[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    region = bg.crop((x0, y0, x1, y1)).convert("RGB")
    colors = region.getcolors(maxcolors=region.width * region.height) or []
    return min((contrast_ratio(color, "#%02X%02X%02X" % c) for _, c in colors), default=0.0)


def render_creative(spec: CreativeSpec) -> RenderedImage:
    from PIL import Image, ImageDraw

    img = (_cover(spec.background_image, spec.width, spec.height) if spec.background_image
           else Image.new("RGB", (spec.width, spec.height), spec.background))
    measured_bg = img.copy() if spec.background_image and spec.background_generated else None
    d = ImageDraw.Draw(img)
    if spec.accent and not spec.background_image:
        z = spec.safe_zone
        d.rectangle((z.get("left_px", 0), z.get("top_px", 0), z.get("left_px", 0) + max(8, spec.width // 120),
                     spec.height - z.get("bottom_px", 0)), fill=spec.accent)
    checks: list[BlockCheck] = []
    for b in spec.blocks:
        if not b.text.strip():
            continue
        lines, size, fits = _fit(b.text, b, spec.font_file)
        f = _font(size, spec.font_file)
        y = b.y
        for ln in lines:
            if y + size > b.y + b.h:
                break  # never draw outside the box; the check below records fits=False
            x = b.x + (b.w - int(f.getlength(ln))) // 2 if b.align == "center" else b.x
            d.text((x, y), ln, font=f, fill=b.color)
            y += int(size * LINE_HEIGHT)
        if measured_bg is not None:
            # worst case over every distinct background colour under the block's text area
            cr = _worst_contrast(measured_bg, b.color, (b.x, b.y, b.x + b.w, min(y, b.y + b.h)))
        else:
            cr = round(contrast_ratio(b.color, spec.background), 2)
        large = size * DISPLAY_WIDTH_PX / spec.width >= LEGIBILITY["large_text_display_px"]
        need = LEGIBILITY["contrast_large"] if large else LEGIBILITY["contrast_normal"]
        verifiable = spec.background_image is None or measured_bg is not None
        checks.append(BlockCheck(role=b.role, lines=tuple(lines), font_px=size, fits=fits,
                                 safe_area_ok=(not b.check_safe_area) or _inside(b, spec), contrast=cr,
                                 # over a third-party image the contrast is unverifiable here: never reported as OK
                                 contrast_ok=verifiable and cr >= need))
    if spec.sandbox_label:
        lf = font(max(12, spec.height // 90))
        d.text((8, spec.height - max(12, spec.height // 90) - 8), spec.label_text or SANDBOX_LABEL, font=lf,
               fill="#7F7F7F")
    buf = io.BytesIO()
    if spec.image_format == "jpeg":
        img.save(buf, format="JPEG", quality=spec.jpeg_quality, optimize=False, progressive=False, subsampling=0)
        mime: Literal["image/png", "image/jpeg"] = "image/jpeg"
    else:
        img.save(buf, format="PNG", optimize=False, compress_level=6)
        mime = "image/png"
    ok = all(c.fits and c.safe_area_ok and c.contrast_ok for c in checks)
    return RenderedImage(data=buf.getvalue(), mime_type=mime, width=spec.width, height=spec.height,
                         checks=tuple(checks), ok=ok, layout_id=spec.layout_id, adjustments=spec.adjustments)


def _palette(palette: dict[str, str] | None) -> dict[str, str]:
    p = dict(SANDBOX_LAYOUT["palette"])
    p.update({k: v for k, v in (palette or {}).items() if k in p})
    return p


def _bands(width: int, height: int, zone: dict[str, int], texts: dict[str, str], pal: dict[str, str],
           align: Literal["left", "center"] = "left",
           layout: dict[str, Any] | None = None) -> tuple[TextBlock, ...]:
    left, right = zone.get("left_px", 0), width - zone.get("right_px", 0)
    top, bottom = zone.get("top_px", 0), height - zone.get("bottom_px", 0)
    pad = max(8, width // 60)
    short = min(width, height)
    band_def = (layout or SANDBOX_LAYOUT)["bands"]
    font_def = (layout or SANDBOX_LAYOUT)["font_px"]
    blocks = []
    for role, (a, b) in band_def.items():
        t = texts.get(role, "")
        if not t:
            continue
        y0, y1 = top + int((bottom - top) * a), top + int((bottom - top) * b)
        # on-light colours; with a professional layout ``_professional_frame`` recolours each block for its region
        color = _on_light(role, pal)
        blocks.append(TextBlock(role=role, text=t, x=left + pad * 2, y=y0, w=max(1, right - left - pad * 3),
                                h=max(1, y1 - y0), font_px=max(12, int(short * font_def.get(role, 0.042))),
                                color=color, align=align))
    return tuple(blocks)


def static_creative(*, headline: str, body: str = "", footer: str = "", profile_key: str = "whatsapp:static_post",
                    palette: dict[str, str] | None = None, image_format: Literal["png", "jpeg"] = "png",
                    background_image: bytes | None = None,
                    layout_name: str | None = None) -> RenderedImage:
    """W10/W12 static post. With ``layout_name`` uses a professional layout from PROFESSIONAL_LAYOUTS."""
    prof = CREATIVE_PROFILES[profile_key]
    w, h, m = int(prof["width"]), int(prof["height"]), int(prof["safe_margin_px"])
    pal = _palette(palette)
    zone = {"top_px": m, "bottom_px": m, "left_px": m, "right_px": m}
    layout = PROFESSIONAL_LAYOUTS.get(layout_name) if layout_name else None
    texts = {"headline": headline, "body": body, "footer": footer}
    blocks = _bands(w, h, zone, texts, pal, layout=layout)
    spec = CreativeSpec(width=w, height=h, background=pal["background"], accent=pal["accent"], safe_zone=zone,
                        blocks=blocks, image_format=image_format, background_image=background_image,
                        layout_id=(layout or SANDBOX_LAYOUT)["layout_id"])
    if layout and not background_image:
        bg, blocks, adj = _professional_frame(w, h, layout, pal, blocks)
        spec = spec.model_copy(update={"background_image": bg, "background_generated": True, "blocks": blocks,
                                       "adjustments": adj})
    return render_creative(spec)


def thumbnail(*, headline: str, variant: Literal["16:9", "9:16"], palette: dict[str, str] | None = None,
              image_format: Literal["png", "jpeg"] = "jpeg", background_image: bytes | None = None,
              dims: tuple[int, int] | None = None, layout_name: str | None = None) -> RenderedImage:
    """YouTube thumbnail/cover from the PROPOSED profiles: 16:9 = long-form thumbnail (1280x720), 9:16 = Shorts cover.
    ``dims`` overrides the frame (configurable); the profile's safe zone is scaled to it."""
    from brain_nexus.agents.central_brain.youtube_profiles import PROPOSED_YOUTUBE_CREATIVE_PROFILES

    prof = PROPOSED_YOUTUBE_CREATIVE_PROFILES["long_video" if variant == "16:9" else "short_video"]
    tw, th = int(prof.thumbnail["width"]), int(prof.thumbnail["height"])
    w, h = dims or (tw, th)
    zone = {k: int(v * (w / tw if k in ("left_px", "right_px") else h / th))
            for k, v in prof.thumbnail["safe_zone"].items()}
    pal = _palette(palette)
    left, right = zone["left_px"], w - zone["right_px"]
    top, bottom = zone["top_px"], h - zone["bottom_px"]
    layout = PROFESSIONAL_LAYOUTS.get(layout_name) if layout_name else None
    split = (layout or {}).get("bg_type") == "split"
    if split:
        # Mission 40 recovery: the headline sits wholly inside the brand band (it used to straddle the split edge,
        # half of it primary-on-primary: contrast 1.0). The band is deeper on a thumbnail, where the headline is all.
        ratio = float((layout or {}).get("thumb_split_ratio", 0.62))
        band_bottom = int(h * ratio) - max(8, min(w, h) // 60)
        y0 = top + max(8, (band_bottom - top) // 10)
        block = TextBlock(role="headline", text=headline, x=left + 16, y=y0, w=max(1, right - left - 32),
                          h=max(1, band_bottom - y0), font_px=max(24, int(min(w, h) * 0.14)),
                          color=pal["primary"], align="center")
    else:
        ratio = None
        block = TextBlock(role="headline", text=headline, x=left + 16, y=top + (bottom - top) // 4,
                          w=max(1, right - left - 32), h=max(1, (bottom - top) // 2),
                          font_px=max(24, int(min(w, h) * 0.14)), color=pal["primary"], align="center")
    bg_img, generated, adj = background_image, False, ()
    blocks: tuple[TextBlock, ...] = (block,)
    if layout and not bg_img:
        bg_img, blocks, adj = _professional_frame(w, h, layout, pal, blocks, split_ratio=ratio)
        generated = True
    spec = CreativeSpec(width=w, height=h, background=pal["background"], accent=pal["accent"], safe_zone=zone,
                        blocks=blocks, image_format=image_format, background_image=bg_img,
                        background_generated=generated, adjustments=adj,
                        layout_id=(layout or SANDBOX_LAYOUT)["layout_id"])
    return render_creative(spec)


def scene_card(*, frame: tuple[int, int], safe_zone: dict[str, int], lines: tuple[str, ...], layout: str,
               palette: dict[str, str] | None = None, scene_label: str = "",
               layout_name: str | None = None) -> RenderedImage:
    """One video frame for a storyboard shot (title/text/end/disclosure card); PNG at the full frame size."""
    w, h = frame
    pal = _palette(palette)
    text = " ".join(lines)
    texts = ({"headline": text} if layout in ("title_card", "end_card")
             else {"footer": text} if layout == "disclosure_card" else {"body": text})
    if scene_label:
        texts.setdefault("footer", scene_label)
    pro_layout = PROFESSIONAL_LAYOUTS.get(layout_name) if layout_name else None
    blocks = _bands(w, h, safe_zone, texts, pal, align="center", layout=pro_layout)
    bg_img, adj = None, ()
    if pro_layout:
        bg_img, blocks, adj = _professional_frame(w, h, pro_layout, pal, blocks)
    spec = CreativeSpec(width=w, height=h, background=pal["background"], accent=pal["accent"], safe_zone=safe_zone,
                        blocks=blocks, background_image=bg_img, background_generated=bg_img is not None,
                        adjustments=adj, layout_id=(pro_layout or SANDBOX_LAYOUT)["layout_id"])
    return render_creative(spec)


__all__ = ["BlockCheck", "CreativeSpec", "PROFESSIONAL_LAYOUTS", "RenderedImage", "SANDBOX_LABEL", "SANDBOX_LAYOUT",
           "TextBlock", "render_creative", "scene_card", "static_creative", "thumbnail"]
