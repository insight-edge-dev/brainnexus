"""The brand's own logo on what the engine makes (Mission 45; PROPOSED beyond RC4; sandbox, pre-T00).

``prepare`` turns an uploaded PNG, JPEG or SVG into one clean PNG: an SVG is reduced to shapes and colours (``clean_svg``)
and drawn once, empty margins are cut off, nothing is recoloured and nothing is stretched. It also measures what decides
where the logo can stand: its shape, whether its ground is transparent, and the colours of its ink.

``mark`` draws it in place of the written brand name. A brand can have a version for dark and one for light pages; the one
that can be read on the page's ground is taken. Where none can be read, or the file has a ground of its own, the logo
stands on a plate. Without an approved logo the written name stays (``PageSpec.logos`` is empty).
"""

from __future__ import annotations

import base64
import hashlib
import io
import math
import re
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from brain_nexus.media.creative.palette import contrast

Variant = Literal["any", "on_dark", "on_light"]
MAX_BYTES, MAX_SVG_BYTES = 5 * 1024 * 1024, 512 * 1024
MAX_PIXELS, LONGEST, LEAST_LONG, LEAST_SHORT = 40_000_000, 1600, 200, 40
FLATTEST, TALLEST = 12.0, 0.4  # width : height
READABLE, ENOUGH = 2.2, 0.75  # contrast that reads at this size; so much of the ink has to reach it
PLATES = ("#FFFFFF", "#0B1118")


class LogoRefused(ValueError):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


# ---- SVG ---------------------------------------------------------------------------------------------------------
_SVG, _XLINK = "http://www.w3.org/2000/svg", "http://www.w3.org/1999/xlink"
_TAGS = frozenset("svg g defs symbol use path rect circle ellipse line polyline polygon linearGradient radialGradient stop clipPath mask style title desc".split())
_SHOWN_ELSE = frozenset({"text", "tspan", "textPath", "image", "foreignObject"})  # without them the logo would not be complete
_ATTRS = frozenset(
    "id class viewBox width height x y x1 y1 x2 y2 cx cy r rx ry fx fy d points transform fill fill-opacity fill-rule clip-rule clip-path mask opacity "
    "stroke stroke-width stroke-linecap stroke-linejoin stroke-miterlimit stroke-dasharray stroke-dashoffset stroke-opacity offset stop-color stop-opacity "
    "gradientUnits gradientTransform spreadMethod clipPathUnits maskUnits maskContentUnits style color display visibility preserveAspectRatio "
    "vector-effect paint-order mix-blend-mode isolation".split())
_LOCAL = re.compile(r"url\(\s*(['\"]?)#[\w.:-]+\1\s*\)")
_CSS_BAD = re.compile(r"[@\\<]|/\*|expression|javascript|behaviou?r|-moz-binding|import|url\s*\(|image-set|var\s*\(|attr\s*\(", re.I)


def _css_ok(v: str) -> bool:
    return not _CSS_BAD.search(_LOCAL.sub("none", v))


def clean_svg(data: bytes) -> bytes:
    """Only shapes, colours and references inside the file stay. A file that needs more than that is refused with the reason."""
    if len(data) > MAX_SVG_BYTES:
        raise LogoRefused("LOGO_TOO_LARGE", "an SVG logo is at most 512 KB")
    try:
        src = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise LogoRefused("LOGO_NOT_READABLE", "the SVG is not UTF-8 text") from None
    src = re.sub(r"<!DOCTYPE[^>\[]*>", "", src, count=1, flags=re.I)  # the plain one that drawing programs write
    if re.search(r"<!DOCTYPE|<!ENTITY|<\?xml-stylesheet", src, re.I):
        raise LogoRefused("LOGO_NOT_SAFE", "the SVG defines entities or loads a style sheet")
    try:
        root = ET.fromstring(src)
    except ET.ParseError:
        raise LogoRefused("LOGO_NOT_READABLE", "the file could not be read as an SVG") from None
    if root.tag not in (f"{{{_SVG}}}svg", "svg"):
        raise LogoRefused("LOGO_NOT_READABLE", "the file is not an SVG drawing")
    count, uses = 0, 0

    def walk(el: ET.Element, depth: int, in_symbol: bool) -> ET.Element | None:
        nonlocal count, uses
        if not isinstance(el.tag, str):
            return None
        ns, _, name = el.tag.rpartition("}")
        if ns not in ("", "{" + _SVG):
            return None  # a drawing program's own notes
        if name in _SHOWN_ELSE:
            raise LogoRefused("LOGO_HAS_TEXT" if name in ("text", "tspan", "textPath") else "LOGO_HAS_PICTURE",
                              "the SVG holds live text: export it with the letters as shapes (outlines)" if name in ("text", "tspan", "textPath")
                              else "the SVG holds an embedded picture: export the logo as PNG instead")
        if name not in _TAGS:
            return None
        count += 1
        if count > 5000 or depth > 40:
            raise LogoRefused("LOGO_TOO_COMPLEX", "the SVG has too many parts for a logo")
        out = ET.Element(f"{{{_SVG}}}{name}")
        for k, v in el.attrib.items():
            if k in ("href", f"{{{_XLINK}}}href"):
                if v.startswith("#") and name in ("use", "linearGradient", "radialGradient"):
                    out.set("href", v)
            elif k in _ATTRS and _css_ok(v):
                out.set(k, v)
        if name == "use":
            uses += 1
            if uses > 60 or in_symbol:  # a copy of copies multiplies without end
                raise LogoRefused("LOGO_TOO_COMPLEX", "the SVG repeats its parts too often")
        if name == "style":
            css = "".join(el.itertext())
            if not _css_ok(css):
                raise LogoRefused("LOGO_NOT_SAFE", "the style sheet of the SVG loads or defines more than colours")
            out.text = css
            return out
        for ch in el:
            got = walk(ch, depth + 1, in_symbol or name in ("symbol", "defs"))
            if got is not None:
                out.append(got)
        return out

    out = walk(root, 0, False)
    if out is None or not any(c.tag.endswith(("path", "rect", "circle", "ellipse", "polygon", "polyline", "line")) for c in out.iter()):
        raise LogoRefused("LOGO_EMPTY", "the SVG shows no shape")
    w, h = _size(out)
    out.set("viewBox", out.get("viewBox") or f"0 0 {w:g} {h:g}")
    k = LONGEST / max(w, h)
    out.set("width", f"{w * k:.0f}")
    out.set("height", f"{h * k:.0f}")
    ET.register_namespace("", _SVG)
    return ET.tostring(out, encoding="utf-8")


def _size(root: ET.Element) -> tuple[float, float]:
    box = re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", root.get("viewBox") or "")
    got = [float(v) for v in box[2:4]] if len(box) == 4 else [float(m[0]) for v in (root.get("width"), root.get("height"))
                                                             if (m := re.match(r"\d+(\.\d+)?(?=(px)?$)", v or ""))]
    if len(got) != 2 or not all(0 < v < 1e6 for v in got) or not 1 / 40 < got[0] / got[1] < 40:
        raise LogoRefused("LOGO_NOT_READABLE", "the SVG says neither its viewBox nor its size")
    return got[0], got[1]


# what the page renderer calls on every page; this one has nothing to fit, to measure or to move
_PAGE_API = '<script nonce="bn">window.__bn={async prepare(){},metrics(){return {elements:[]}},show(){return {box:null}}}</script>'


def draw_svg(svg: bytes) -> bytes:
    """The cleaned drawing as a PNG with a transparent ground, made by the page renderer (no network, no scripts)."""
    from brain_nexus.media.creative import render as R

    if not R.available():
        raise LogoRefused("RENDERER_UNAVAILABLE", "an SVG cannot be drawn here at the moment: upload the logo as PNG", 503)
    w, h = (int(ET.fromstring(svg).get(k) or 0) for k in ("width", "height"))
    uri = "data:image/svg+xml;base64," + base64.b64encode(svg).decode("ascii")  # as a picture: a browser runs nothing in it
    page = ("<!doctype html><html><head><meta charset=\"utf-8\"><meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src data:; "
            "style-src 'unsafe-inline'; script-src 'nonce-bn'\"><style>html,body{margin:0;background:transparent}img{display:block}</style></head><body>"
            f'<img src="{uri}" width="{w}" height="{h}" alt="">{_PAGE_API}</body></html>')
    try:
        with tempfile.TemporaryDirectory(prefix="bn-logo-") as d:
            return R.render_pages([R.Page("logo", page, w, h, [R.Shot("logo", transparent=True)])], Path(d))["logo"].png("logo")
    except (R.RenderFailed, R.RenderUnavailable) as e:
        raise LogoRefused("LOGO_NOT_READABLE", "the SVG could not be drawn") from e


# ---- the file -----------------------------------------------------------------------------------------------------
def _open(data: bytes) -> tuple[Any, str]:
    from PIL import Image

    head = data[:1024].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if head.startswith((b"<svg", b"<?xml", b"<!doctype svg", b"<!--")):
        return Image.open(io.BytesIO(draw_svg(clean_svg(data)))).convert("RGBA"), "SVG"
    try:
        im = Image.open(io.BytesIO(data))
        kind = im.format
        if kind not in ("PNG", "JPEG"):
            raise LogoRefused("LOGO_FORMAT_NOT_SUPPORTED", "a logo is a PNG, SVG or JPEG file")
        if im.width * im.height > MAX_PIXELS:
            raise LogoRefused("LOGO_TOO_LARGE", "the picture has more than 40 million pixels")
        im.load()
        return im.convert("RGBA"), kind
    except LogoRefused:
        raise
    except Exception as e:  # a broken or hostile file is refused, never guessed at
        raise LogoRefused("LOGO_NOT_READABLE", "the file could not be read as a picture") from e


def _trim(im: Any) -> tuple[Any, str]:
    """Without its empty margins; the colour of its own ground ("" when that is transparent)."""
    from PIL import Image, ImageChops

    alpha = im.getchannel("A")
    clear = sum(alpha.histogram()[:128]) / (im.width * im.height)
    if clear > 0.02:
        box = alpha.point(lambda a: 255 if a > 8 else 0).getbbox()
        return (im.crop(box) if box else im), ""
    im = im.convert("RGB")
    edge = [im.getpixel(p) for p in ((0, 0), (im.width - 1, 0), (0, im.height - 1), (im.width - 1, im.height - 1))]
    ground = edge[0]
    if max(abs(a - b) for e in edge for a, b in zip(e, ground, strict=True)) > 24:
        return im.convert("RGBA"), "own"  # a picture up to its edges
    d = ImageChops.difference(im, Image.new("RGB", im.size, ground))
    box = Image.merge("RGB", [c.point(lambda v: 255 if v > 28 else 0) for c in d.split()]).getbbox()
    if box:
        pad = round(max(box[2] - box[0], box[3] - box[1]) * 0.02)
        im = im.crop((max(0, box[0] - pad), max(0, box[1] - pad), min(im.width, box[2] + pad), min(im.height, box[3] + pad)))
    return im.convert("RGBA"), "#{:02X}{:02X}{:02X}".format(*ground)


def _inks(im: Any, ground: str) -> list[tuple[str, float]]:
    """The colours of what is drawn, with their share of it."""
    from PIL import Image

    small = im.copy()
    small.thumbnail((220, 220), Image.Resampling.BOX)
    raw = small.tobytes()
    g = tuple(int(ground[i:i + 2], 16) for i in (1, 3, 5)) if ground.startswith("#") else None
    seen: dict[tuple[int, ...], list[int]] = {}  # near colours together: how many, and the sum of each channel
    for i in range(0, len(raw), 4):
        px = raw[i:i + 3]
        if raw[i + 3] > 200 and (g is None or max(abs(a - b) for a, b in zip(px, g, strict=True)) > 28):
            k = tuple(v >> 4 for v in px)
            at = seen.setdefault(k, [0, 0, 0, 0])
            for j, v in enumerate((1, *px)):
                at[j] += v
    total = sum(v[0] for v in seen.values())
    top = sorted(seen.items(), key=lambda x: (-x[1][0], x[0]))[:12]
    return [("#{:02X}{:02X}{:02X}".format(*(round(q / v[0]) for q in v[1:])), round(v[0] / total, 3)) for _k, v in top if v[0] / total >= 0.01] if total else []


def prepare(data: bytes) -> tuple[bytes, dict[str, Any]]:
    """(the clean PNG, what was measured in it)."""
    from PIL import Image

    if not data or len(data) > MAX_BYTES:
        raise LogoRefused("LOGO_TOO_LARGE", "a logo is a file of at most 5 MB")
    im, kind = _open(data)
    im, ground = _trim(im)
    ratio = im.width / im.height
    if max(im.size) < LEAST_LONG or min(im.size) < LEAST_SHORT:
        raise LogoRefused("LOGO_TOO_SMALL", f"the logo itself has {im.width} x {im.height} px: at least {LEAST_LONG} px on its long side and {LEAST_SHORT} px on the short one")
    if not TALLEST <= ratio <= FLATTEST:
        raise LogoRefused("LOGO_SHAPE_NOT_SUPPORTED", "the logo is too long or too tall to be read at a small size")
    if max(im.size) > LONGEST:
        im.thumbnail((LONGEST, LONGEST), Image.Resampling.LANCZOS)
    inks = _inks(im, ground)
    if not inks:
        raise LogoRefused("LOGO_EMPTY", "the file shows nothing but its ground")
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)  # drawn anew: nothing of the file but its picture is kept
    out = buf.getvalue()
    on = {k: readable(inks, g) for k, g in (("dark", PLATES[1]), ("light", PLATES[0]))} if not ground else {"dark": 1.0, "light": 1.0}
    return out, {"logo": {"width": im.width, "height": im.height, "ratio": round(im.width / im.height, 3), "transparent": not ground, "ground": ground,
                          "inks": [{"colour": c, "share": n} for c, n in inks], "reads_on": {k: v >= ENOUGH for k, v in on.items()},
                          "from": kind, "source_sha256": hashlib.sha256(data).hexdigest()},
                 "colours": [{"colour": c, "share": n} for c, n in inks[:6]]}


def readable(inks: list[tuple[str, float]], ground: str) -> float:
    """How much of the ink stands out from ``ground``."""
    total = sum(n for _c, n in inks) or 1.0
    return sum(n for c, n in inks if contrast(c, ground) >= READABLE) / total


# ---- on a page ----------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Mark:
    """One approved version of the logo, ready for a page."""
    uri: str
    width: int
    height: int
    inks: tuple[tuple[str, float], ...]
    ground: str = ""
    variant: Variant = "any"
    sha256: str = ""

    @property
    def ratio(self) -> float:
        return self.width / self.height

    @classmethod
    def of(cls, png: bytes, variant: Variant = "any", ground: str = "") -> Mark:
        """``ground``: as ``prepare`` measured it before the margins were cut off."""
        from PIL import Image

        im = Image.open(io.BytesIO(png)).convert("RGBA")
        show = im
        if max(im.size) > 900:  # a mark is small on the page
            show = im.copy()
            show.thumbnail((900, 900), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        show.save(buf, "PNG", optimize=True)
        return cls("data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii"), im.width, im.height, tuple(_inks(im, ground)), ground,
                   variant, hashlib.sha256(png).hexdigest())


def choose(marks: tuple[Mark, ...], grounds: tuple[str, ...]) -> tuple[Mark, str]:
    """The version for these grounds and the plate it needs ("" for none)."""
    dark = all(contrast(g, "#FFFFFF") >= contrast(g, "#000000") for g in grounds)
    rank = {("on_dark" if dark else "on_light"): 0, "any": 1}
    order = sorted(marks, key=lambda m: rank.get(m.variant, 2))
    for m in order:
        if not m.ground and min(readable(list(m.inks), g) for g in grounds) >= ENOUGH:
            return m, ""
    m = order[0]
    if m.ground:
        return m, m.ground if m.ground.startswith("#") else PLATES[0]
    return m, max(PLATES, key=lambda g: readable(list(m.inks), g))


def size(m: Mark, plate: str, px: float, most: float) -> tuple[float, float, float]:
    """(width, height, margin of the plate) where a written name would be ``px`` tall: a word mark about as tall as the
    letters' row, a compact sign taller, both within ``most``. The shape is never changed."""
    k = max(0.0, min(1.0, math.log(max(1.0, m.ratio) / 1.4) / math.log(4.0)))
    h = px * (1.75 - 0.5 * k)
    pad = h * 0.14 if plate else 0.0
    w = (h - 2 * pad) * m.ratio + 2 * pad
    if w > most:
        q = most / w
        return most, h * q, pad * q
    return w, h, pad


def room(marks: tuple[Mark, ...], px: float, most: float) -> tuple[float, float]:
    """The largest place any version of the logo takes."""
    got = [size(m, plate, px, most)[:2] for m in marks for plate in ("", "#")]
    return max(w for w, _h in got), max(h for _w, h in got)


def mark(marks: tuple[Mark, ...], name: str, px: float, grounds: tuple[str, ...], most: float, css: str = "", behind: str = "") -> tuple[str, float, float]:
    """(html, width, height) of the logo in place of the written name; ``px``: the size the name would have. ``behind``: a
    picture lies under it, so that it always stands on a plate, of this colour where no other is needed."""
    from html import escape

    m, plate = choose(marks, grounds)
    plate = plate or behind
    w, h, pad = size(m, plate, px, most)
    box = f"background:{plate};border-radius:{h * 0.14:.1f}px;padding:{pad:.2f}px;" if plate else ""
    return (f'<div data-layer="furniture" data-el="brand" data-logo="{m.variant}" style="width:{w:.2f}px;height:{h:.2f}px;box-sizing:border-box;flex:none;{box}{css}">'
            f'<img src="{m.uri}" alt="{escape(name, quote=True)}" style="display:block;width:100%;height:100%;object-fit:contain"></div>', w, h)


__all__ = ["LogoRefused", "MAX_BYTES", "Mark", "Variant", "choose", "clean_svg", "mark", "prepare", "readable", "room", "size"]
