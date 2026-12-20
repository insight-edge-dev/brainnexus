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
    "bands": {"headline": (0.18, 0.50), "body": (0.52, 0.80), "footer": (0.84, 0.95)},  # fractions of safe height
    "font_px": {"headline": 0.075, "body": 0.042, "footer": 0.030},  # fraction of the frame's short side
    "note": "sandbox layout for local rendering tests; the owner must supply a brand profile before any real use",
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
    layout_id: str = SANDBOX_LAYOUT["layout_id"]
    sandbox_label: bool = True
    # Batch 9 lane 4: brand template typography (a verified, sha256-pinned open font file) and the status label text
    font_file: str | None = None
    label_text: str | None = None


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


def render_creative(spec: CreativeSpec) -> RenderedImage:
    from PIL import Image, ImageDraw

    img = (_cover(spec.background_image, spec.width, spec.height) if spec.background_image
           else Image.new("RGB", (spec.width, spec.height), spec.background))
    d = ImageDraw.Draw(img)
    if spec.accent:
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
        cr = round(contrast_ratio(b.color, spec.background), 2)
        large = size * DISPLAY_WIDTH_PX / spec.width >= LEGIBILITY["large_text_display_px"]
        need = LEGIBILITY["contrast_large"] if large else LEGIBILITY["contrast_normal"]
        checks.append(BlockCheck(role=b.role, lines=tuple(lines), font_px=size, fits=fits,
                                 safe_area_ok=(not b.check_safe_area) or _inside(b, spec), contrast=cr,
                                 # over an image the contrast is unverifiable here: never reported as OK
                                 contrast_ok=spec.background_image is None and cr >= need))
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
                         checks=tuple(checks), ok=ok, layout_id=spec.layout_id)


def _palette(palette: dict[str, str] | None) -> dict[str, str]:
    p = dict(SANDBOX_LAYOUT["palette"])
    p.update({k: v for k, v in (palette or {}).items() if k in p})
    return p


def _bands(width: int, height: int, zone: dict[str, int], texts: dict[str, str], pal: dict[str, str],
           align: Literal["left", "center"] = "left") -> tuple[TextBlock, ...]:
    left, right = zone.get("left_px", 0), width - zone.get("right_px", 0)
    top, bottom = zone.get("top_px", 0), height - zone.get("bottom_px", 0)
    pad = max(8, width // 60)
    short = min(width, height)
    blocks = []
    for role, (a, b) in SANDBOX_LAYOUT["bands"].items():
        t = texts.get(role, "")
        if not t:
            continue
        y0, y1 = top + int((bottom - top) * a), top + int((bottom - top) * b)
        color = pal["primary"] if role == "headline" else pal["text"]
        blocks.append(TextBlock(role=role, text=t, x=left + pad * 2, y=y0, w=max(1, right - left - pad * 3),
                                h=max(1, y1 - y0), font_px=max(12, int(short * SANDBOX_LAYOUT["font_px"][role])),
                                color=color, align=align))
    return tuple(blocks)


def static_creative(*, headline: str, body: str = "", footer: str = "", profile_key: str = "whatsapp:static_post",
                    palette: dict[str, str] | None = None, image_format: Literal["png", "jpeg"] = "png",
                    background_image: bytes | None = None) -> RenderedImage:
    """W10/W12 static post at the dimensions of ``skills_creative.CREATIVE_PROFILES[profile_key]``."""
    prof = CREATIVE_PROFILES[profile_key]
    w, h, m = int(prof["width"]), int(prof["height"]), int(prof["safe_margin_px"])
    pal = _palette(palette)
    zone = {"top_px": m, "bottom_px": m, "left_px": m, "right_px": m}
    spec = CreativeSpec(width=w, height=h, background=pal["background"], accent=pal["accent"], safe_zone=zone,
                        blocks=_bands(w, h, zone, {"headline": headline, "body": body, "footer": footer}, pal),
                        image_format=image_format, background_image=background_image)
    return render_creative(spec)


def thumbnail(*, headline: str, variant: Literal["16:9", "9:16"], palette: dict[str, str] | None = None,
              image_format: Literal["png", "jpeg"] = "jpeg", background_image: bytes | None = None,
              dims: tuple[int, int] | None = None) -> RenderedImage:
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
    block = TextBlock(role="headline", text=headline, x=left + 16, y=top + (bottom - top) // 4,
                      w=max(1, right - left - 32), h=max(1, (bottom - top) // 2),
                      font_px=max(24, int(min(w, h) * 0.12)), color=pal["primary"], align="center")
    spec = CreativeSpec(width=w, height=h, background=pal["background"], accent=pal["accent"], safe_zone=zone,
                        blocks=(block,), image_format=image_format, background_image=background_image)
    return render_creative(spec)


def scene_card(*, frame: tuple[int, int], safe_zone: dict[str, int], lines: tuple[str, ...], layout: str,
               palette: dict[str, str] | None = None, scene_label: str = "") -> RenderedImage:
    """One video frame for a storyboard shot (title/text/end/disclosure card); PNG at the full frame size."""
    w, h = frame
    pal = _palette(palette)
    text = " ".join(lines)
    texts = ({"headline": text} if layout in ("title_card", "end_card")
             else {"footer": text} if layout == "disclosure_card" else {"body": text})
    if scene_label:
        texts.setdefault("footer", scene_label)
    spec = CreativeSpec(width=w, height=h, background=pal["background"], accent=pal["accent"], safe_zone=safe_zone,
                        blocks=_bands(w, h, safe_zone, texts, pal, align="center"))
    return render_creative(spec)


__all__ = ["BlockCheck", "CreativeSpec", "RenderedImage", "SANDBOX_LABEL", "SANDBOX_LAYOUT", "TextBlock",
           "render_creative", "scene_card", "static_creative", "thumbnail"]
