"""Layouts around a real picture (Mission 44, operator OP-11, beyond RC4; sandbox, pre-T00).

When a unit has an authorized provider image, the picture is the main visual, not a thumbnail beside cards:

* ``bleed``  the picture fills the frame, the words stand on its calm part;
* ``split``  the picture takes a side or the top, the words stand on the brand field that overlaps it;
* ``frame``  the picture as a rounded print on the brand field;
* ``arch``   the picture cut out as an arch under a centred statement;
* ``band``   the full-width picture that opens a list, a comparison or a figure (``layouts.stage``).

The same functions tell ``asset_plan`` which size and which free area each arrangement needs, so the picture is asked
for in the shape it will be shown. Where words stand on a picture, the darkest and lightest colours really under them
are measured and a scrim just strong enough for 4.5:1 is laid between (none when the picture is calm enough). Crops
keep the subject (``provider_media.Artwork.crop``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from brain_nexus.media.creative import html as H
from brain_nexus.media.creative.html import PageSpec, _aspect, _box, _est_lines, _px, _size, _t, _u
from brain_nexus.media.creative.palette import contrast, ensure_contrast, luminance, mix
from brain_nexus.media.creative.provider_media import Box, View, _cover

Arrangement = Literal["bleed", "split", "frame", "arch", "band", "presenter"]
ON_PICTURE_MIN = 4.8  # a little above 4.5:1: a moving picture shows slightly other colours than the measured ones
SCRIM_MAX = 0.9


def arrangement(family: str, composition: str, aspect: str, *, thumb: bool = False) -> Arrangement:
    if thumb:
        return "bleed"
    if family == "editorial_split":
        return {"art_right": "split", "art_left": "frame"}.get(composition, "bleed")  # type: ignore[return-value]
    if family == "typographic_poster":
        return {"centered_axis": "arch", "offset_diagonal": "split"}.get(composition, "bleed")  # type: ignore[return-value]
    return "band"


def picture_box(arr: Arrangement, aspect: str, *, video: bool = False) -> Box:
    """The picture's box as fractions of the frame (what a picture is ordered for; the page adjusts it to its text)."""
    if arr in ("bleed", "presenter"):
        return 0.0, 0.0, 1.0, 1.0
    if aspect == "16:9":
        return {"split": (0.46, 0.0, 0.54, 1.0), "frame": (0.52, 0.09, 0.42, 0.82), "arch": (0.56, 0.1, 0.34, 0.9),
                "band": (0.0, 0.0, 0.42, 1.0)}[arr]
    if arr == "split" and aspect != "9:16":  # a square or 4:5 page shows an upright picture beside its words
        return 0.585, 0.0, 0.415, 1.0
    top = 0.5 if aspect != "9:16" else 0.44
    return {"split": (0.0, 0.0, 1.0, top), "frame": (0.067, 0.06, 0.866, top - 0.02),
            "arch": (0.16, 0.42, 0.68, 0.46), "band": (0.0, 0.0, 1.0, 0.36)}[arr]


def free_area(arr: Arrangement, aspect: str) -> str:
    """Where the words will stand, for the picture's prompt. Empty: nowhere on the picture."""
    if arr == "bleed":
        return "the left half" if aspect == "16:9" else "the upper half"
    if arr == "presenter":
        return "the lower half"
    if arr == "band":
        return "the upper half" if aspect == "16:9" else "the left two thirds"
    return ""


# ---- words on a picture -------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Scrim:
    colour: str
    opacity: float
    ink: str
    muted: str
    accent: str

    def style(self) -> str:
        """The page's text colours while it stands on the picture."""
        rule = mix(self.colour, self.ink, 0.45)
        return (f"--ink:{self.ink};--display:{self.ink};--ink-muted:{self.muted};--accent:{self.accent};--rule:{rule}")


def scrim_for(s: PageSpec, tones: tuple[str, ...]) -> Scrim:
    """The scrim colour that needs the least covering, and how much of it keeps every word readable on every tone."""
    p = s.palette
    dark = mix(p.primary, "#05080C", 0.74)
    light = mix(p.background, "#FFFFFF", 0.55) if luminance(p.background) > 0.5 else "#F6F7F9"

    def solve(colour: str, ink: str) -> float:
        a = 0.0
        while a < SCRIM_MAX and min(contrast(ink, mix(t, colour, a)) for t in tones) < ON_PICTURE_MIN:
            a += 0.03
        return round(min(a, SCRIM_MAX), 2)
    d, li = solve(dark, "#FFFFFF"), solve(light, "#12181F")
    # a light veil over a middle-toned picture looks like fog: only a picture that is light under the words gets one
    mid = luminance(tones[len(tones) // 2])
    if mid > 0.42 and li + 0.1 < d:
        return Scrim(light, li, "#12181F", "#2A333D", ensure_contrast(p.accent, light, 3.0)[0])
    return Scrim(dark, d, "#FFFFFF", "#F1F4F7", ensure_contrast(p.accent, dark, 3.0)[0])


def _rgba(c: str, a: float) -> str:
    return f"rgba({int(c[1:3], 16)},{int(c[3:5], 16)},{int(c[5:7], 16)},{max(0.0, min(1.0, a)):.3f})"


def _gradient(s: PageSpec, sc: Scrim, x: float, y: float, w: float, h: float, *, solid: Box, axis: str,
              fade: float, el: str = "scrim") -> str:
    """A scrim over ``(x, y, w, h)``: full strength over ``solid`` and an eased fall-off over ``fade`` px around it."""
    if sc.opacity < 0.04:
        return ""
    a0, size = (x, w) if axis == "x" else (y, h)
    lo, hi = (solid[0], solid[0] + solid[2]) if axis == "x" else (solid[1], solid[1] + solid[3])
    stops = []
    for at, k in ((lo - fade, 0.0), (lo - fade * 0.66, 0.26), (lo - fade * 0.33, 0.7), (lo, 1.0), (hi, 1.0),
                  (hi + fade * 0.33, 0.7), (hi + fade * 0.66, 0.26), (hi + fade, 0.0)):
        stops.append((max(0.0, min(1.0, (at - a0) / size)), k))
    if lo <= a0 + 2:
        stops = [(0.0, 1.0), *stops[4:]]
    if hi >= a0 + size - 2:
        stops = [*[x for x in stops if x[0] < 1.0], (1.0, 1.0)]
    css = ",".join(f"{_rgba(sc.colour, sc.opacity * k)} {p * 100:.2f}%" for p, k in stops)
    return (f'<div class="scrim" data-layer="surface" data-el="{el}" style="{_box(x, y, w, h)}'
            f'background:linear-gradient(to {"right" if axis == "x" else "bottom"},{css})"></div>')


def _on(sc: Scrim, inner: str) -> str:
    return f'<div class="onpic" style="{sc.style()}">{inner}</div>'


# ---- the picture --------------------------------------------------------------------------------------------------
def place(s: PageSpec, x: float, y: float, w: float, h: float, *, at: tuple[float, float] = (0.5, 0.5),
          crop: Box | None = None, css: str = "", el: str = "artwork") -> tuple[str, Box]:
    """The picture in a box, cropped around its subject; the page remembers it (motion, quality checks)."""
    assert s.image is not None
    c = crop or s.image.crop(w, h, at=at, variant=s.variant).box
    s.placed.append({"el": el, "box": {"x": x, "y": y, "w": w, "h": h}, "crop": [round(v, 5) for v in c],
                     "subject_seen": round(_cover(s.image.focus, c), 3)})
    return (f'<div class="art photo" data-layer="artwork" data-el="{el}" style="{_box(x, y, w, h)}{css}">'
            f'{s.image.svg(c)}</div>'), c


def _tones(s: PageSpec, crop: Box, frame: Box, area: Box) -> tuple[str, ...]:
    """Measured colours of the picture (shown in ``frame``) under ``area`` (both px)."""
    assert s.image is not None
    m = 0.03
    return s.image.region_tones(crop, ((area[0] - frame[0]) / frame[2] - m, (area[1] - frame[1]) / frame[3] - m,
                                       area[2] / frame[2] + 2 * m, area[3] / frame[3] + 2 * m))


# ---- one statement and one picture --------------------------------------------------------------------------------
def _words(s: PageSpec, x: float, y: float, w: float, h: float, *, just: str, big: float, centred: bool = False,
           lines: int = 5, points: bool = True, rule: bool = False) -> str:
    u = _u(s)
    ta = "center" if centred else "left"
    pts = s.points[:3] if points else []
    from brain_nexus.media.creative.layouts import _point_rows

    rows = _point_rows(s, pts)
    st = f"font-size:{_px(big)};text-align:{ta}"
    return (f'<div class="col" data-fit-box="text" style="{_box(x, y, w, h)}justify-content:{just};'
            f'align-items:{"center" if centred else "flex-start"};gap:{_px(24 * u)}">{H._kicker(s)}'
            f'{_t("headline", "display", s.headline, max_lines=s.max_lines.get("headline", lines), inner=H._headline_html(s.headline, s.highlight), style=st)}'
            + ('<div class="accentrule" data-layer="surface" data-el="poster_rule"></div>' if rule else "")
            + _t("body", "body", s.body, max_lines=4, style=f"text-align:{ta}")
            + (f'<div class="clist" data-layer="surface">{rows}</div>' if rows else "") + "</div>")


def _need(s: PageSpec, w: float, big: float, *, points: bool = True, rule: bool = False) -> float:
    u, gap = _u(s), 24 * _u(s)
    lv = s.scale.level("display")
    out = min(_est_lines(s.headline, big, w, em=0.55), s.max_lines.get("headline", 5)) * big * H._lh(s, lv)
    if s.kicker:
        out += H._line_px(s, "label") + gap
    if rule:
        out += 10 * u + gap
    if s.body:
        out += gap + min(_est_lines(s.body, _size(s, s.scale.level("body")), w, em=0.53), 4) * H._line_px(s, "body")
    if points and s.points:
        out += gap + sum(min(2, _est_lines(p, _size(s, s.scale.level("body")), w - 50 * u, em=0.53)) * H._line_px(
            s, "body") + 26 * u for p in s.points[:3])
    return out * 1.06


SMALLEST = 0.76  # of the display size: below it a headline no longer reads as one


def _big(s: PageSpec, w: float, h: float, *, up: float, points: bool = True, rule: bool = False) -> float:
    """The largest headline size (``SMALLEST``..``up`` x the scale) at which the words fit ``w`` x ``h``."""
    base = _size(s, s.scale.level("display"))
    longest = max((H._vis(x) for x in s.headline.split()), default=1)
    k = up
    while k > SMALLEST:
        if _need(s, w, base * k, points=points, rule=rule) <= h and longest * base * k * 0.6 <= w:
            break
        k -= 0.04
    return base * k


def bleed(s: PageSpec, z: dict[str, float]) -> str:
    """The picture fills the frame; the words stand where it is calm. A picture without room for them is shown beside
    them instead (``split``)."""
    assert s.image is not None
    u, W, H_ = _u(s), float(s.width), float(s.height)
    wide = _aspect(s) == "16:9"
    if wide:
        tw = W * (0.5 if s.thumb else 0.46) - z["x0"]
        big = _big(s, tw, z["h"] - z["fh"] - 40 * u, up=1.7 if s.thumb else 1.35)
        opts = []
        for side in ("left", "right"):
            x = z["x0"] if side == "left" else z["x1"] - tw
            area = ((x - 20 * u) / W, 0.0, (tw + 40 * u) / W, 1.0)
            v = s.image.crop(W, H_, at=(0.74 if side == "left" else 0.26, 0.52), text=area, variant=s.variant)
            opts.append((v.cost + (0.12 if side == "right" else 0), side, x, v))
        _c, side, x, view = min(opts, key=lambda o: o[0])
        if not view.holds_words:
            return split(s, z)
        crop = view.box
        fy = H._foot_top(s, z, tw)
        art, _ = place(s, 0, 0, W, H_, crop=crop)
        solid = (x - z["x0"] if side == "left" else x - 40 * u, 0.0, tw + z["x0"] + 10 * u if side == "left" else W, H_)
        sc = scrim_for(s, _tones(s, crop, (0, 0, W, H_), (x, z["y0"], tw, z["y1"] - z["y0"])))
        return (art + _gradient(s, sc, 0, 0, W, H_, solid=solid, axis="x", fade=W * 0.26)
                + _on(sc, _words(s, x, z["y0"], tw, fy - z["y0"], just="center", big=big) + H._foot(s, z, x, tw)))
    x, w = z["x0"], z["w"]
    fy = H._foot_top(s, z, w)
    room = fy - z["y0"]
    cap = 0.52 if not s.thumb else 0.46
    big = _big(s, w, room * cap, up=1.75 if s.thumb else 1.4)
    need = _need(s, w, big) + 10 * u
    if need > room * 0.6:  # too many words for a picture
        return split(s, z)
    opts = []
    for side in ("top", "bottom"):
        ty = z["y0"] if side == "top" else fy - need
        area = (0.0, 0.0 if side == "top" else (ty - 20 * u) / H_, 1.0, (ty + need) / H_ if side == "top"
                else (H_ - ty + 20 * u) / H_)
        centre = (fy + ty + need) / 2 / H_ if side == "top" else ty / 2 / H_
        v = s.image.crop(W, H_, at=(0.5, centre), text=area, variant=s.variant)
        opts.append((v.cost + (0.1 if side == "bottom" else 0), side, ty, v))
    _c, side, ty, view = min(opts, key=lambda o: o[0])
    if not view.holds_words:
        return split(s, z)
    crop = view.box
    art, _ = place(s, 0, 0, W, H_, crop=crop)
    full = (0.0, 0.0, W, H_)
    foot_y = fy + 10 * u
    if side == "top":
        sc = scrim_for(s, _tones(s, crop, full, (x, ty, w, need)))
        fc = scrim_for(s, _tones(s, crop, full, (x, foot_y, w, z["y1"] - foot_y)))
        shade = (_gradient(s, sc, 0, 0, W, H_, solid=(0, 0, W, ty + need), axis="y", fade=H_ * 0.15)
                 + _gradient(s, fc, 0, 0, W, H_, solid=(0, foot_y, W, H_ - foot_y), axis="y", fade=H_ * 0.07,
                             el="scrim_foot"))
        return (art + shade + _on(sc, _words(s, x, ty, w, need, just="flex-start", big=big))
                + _on(fc, H._foot(s, z, x, w)))
    sc = scrim_for(s, _tones(s, crop, full, (x, ty, w, z["y1"] - ty)))
    return (art + _gradient(s, sc, 0, 0, W, H_, solid=(0, ty, W, H_ - ty), axis="y", fade=H_ * 0.17)
            + _on(sc, _words(s, x, ty, w, need, just="flex-end", big=big) + H._foot(s, z, x, w)))


def split(s: PageSpec, z: dict[str, float]) -> str:
    u, W, H_ = _u(s), float(s.width), float(s.height)
    if _aspect(s) == "16:9":
        share = 0.5 if s.thumb else 0.46
        pw = W * (1 - share) - 30 * u
        # the words keep clear of the picture's edge on either side (a safe area is not always symmetrical)
        left_w, right_w = W - pw - z["x0"] - 48 * u, z["x1"] - pw - 48 * u
        right = not s.flip or right_w < left_w * 0.85
        tw = left_w if right else right_w
        art, _ = place(s, W - pw if right else 0, 0, pw, H_)
        x = z["x0"] if right else z["x1"] - tw
        fy = H._foot_top(s, z, tw)
        big = _big(s, tw, (fy - z["y0"]) * 0.94, up=1.8 if s.thumb else 1.25)
        edge = W - pw if right else pw - 10 * u
        bar = f'<div class="pband" data-layer="surface" data-el="split_bar" style="{_box(edge, 0, 10 * u, H_)}"></div>'
        return art + bar + _words(s, x, z["y0"], tw, fy - z["y0"], just="center", big=big) + H._foot(s, z, x, tw)
    x, w = z["x0"], z["w"]
    fy = H._foot_top(s, z, w)
    for lo in (0.44, 0.38, 0.32):  # many words: the picture gives way before the headline gets small
        big = _big(s, w, fy - H_ * lo - 70 * u, up=1.6 if s.thumb else 1.25)
        need = _need(s, w, big)
        if need <= fy - H_ * lo - 60 * u:
            break
    if _aspect(s) != "9:16" and s.image is not None and s.image.crop(  # an upright subject needs an upright box
            W, H_ * lo + 46 * u, at=(0.5, 0.54), variant=s.variant).seen < 0.92:
        return column(s, z)
    top = max(H_ * lo, min(H_ * (0.56 if _aspect(s) != "9:16" else 0.46), fy - need - 60 * u))
    art, _ = place(s, 0, 0, W, top + 46 * u, at=(0.5, 0.54 if _aspect(s) != "9:16" else 0.6))
    sheet = (f'<div class="sheet" data-layer="surface" data-el="sheet" style="{_box(0, top, W, H_ - top)}"></div>'
             f'<div class="pband" data-layer="surface" data-el="split_bar" style="{_box(x, top - 5 * u, 132 * u, 10 * u)}'
             f'border-radius:{_px(5 * u)}"></div>')
    ty = top + 44 * u
    return (art + sheet + _words(s, x, ty, w, fy - ty, just="center" if need < (fy - ty) * 0.9 else "flex-start",
                                 big=big) + H._foot(s, z, x, w))


def column(s: PageSpec, z: dict[str, float]) -> str:
    """A square or 4:5 frame with an upright picture: the picture fills the right side, the words the left."""
    u, W, H_ = _u(s), float(s.width), float(s.height)
    x, w = z["x0"], z["w"]
    fy = H._foot_top(s, z, w)
    px = W * 0.585
    tw = px - x - 40 * u
    big = _big(s, tw, (fy - z["y0"]) * 0.97, up=1.2)
    if _need(s, tw, big) > (fy - z["y0"]) * 1.05:  # too narrow for these words
        px, tw = W * 0.66, W * 0.66 - x - 36 * u
        big = _big(s, tw, (fy - z["y0"]) * 0.97, up=1.2)
    art, _ = place(s, px, 0, W - px, fy - 6 * u, at=(0.5, 0.56), css=f"border-radius:0 0 0 {_px(56 * u)}")
    bar = (f'<div class="pband" data-layer="surface" data-el="split_bar" style="{_box(px - 5 * u, z["y0"], 10 * u, 120 * u)}'
           f'border-radius:{_px(5 * u)}"></div>')
    return art + bar + _words(s, x, z["y0"], tw, fy - z["y0"], just="center", big=big) + H._foot(s, z, x, w)


def frame(s: PageSpec, z: dict[str, float]) -> str:
    """The picture as a rounded print, an accent block looking out behind it."""
    u, W, H_ = _u(s), float(s.width), float(s.height)
    r = 34 * u

    def back(bx: float, by: float, bw: float, bh: float, dx: float, dy: float) -> str:
        return (f'<div class="tint" data-layer="background" data-el="print_shadow" style="'
                f'{_box(bx + dx, by + dy, bw, bh)}border-radius:{_px(r)}"></div>')
    if _aspect(s) == "16:9":
        tw = W * 0.45 - z["x0"]
        right = s.flip
        pw, ph = W * 0.42, H_ * 0.8
        px, py = (W - pw - z["x0"] if right else z["x0"]), H_ * 0.1
        x = z["x0"] if right else z["x1"] - tw
        fy = H._foot_top(s, z, tw)
        big = _big(s, tw, (fy - z["y0"]) * 0.94, up=1.2)
        art, _ = place(s, px, py, pw, ph, css=f"border-radius:{_px(r)}")
        return (back(px, py, pw, ph, -22 * u if right else 22 * u, 22 * u) + art
                + _words(s, x, z["y0"], tw, fy - z["y0"], just="center", big=big) + H._foot(s, z, x, tw))
    x, w = z["x0"], z["w"]
    fy = H._foot_top(s, z, w)
    top = z["y0"] if _aspect(s) != "9:16" else z["y0"] * 0.55
    lo = 0.34 if _aspect(s) != "1:1" else 0.36
    big = _big(s, w, fy - top - H_ * lo - 60 * u, up=1.2)
    need = _need(s, w, big)
    ph = max(H_ * lo, min(H_ * 0.52, fy - top - need - 60 * u))
    if _aspect(s) != "9:16" and s.image is not None and s.image.crop(W - 2 * x, ph, variant=s.variant).seen < 0.85:
        return column(s, z)
    pw = (W - 2 * x) if _aspect(s) != "9:16" else W - 2 * 60 * u
    px = (W - pw) / 2
    art, _ = place(s, px, top, pw, ph, css=f"border-radius:{_px(r)}")
    ty = top + ph + 52 * u
    return (back(px, top, pw, ph, 18 * u, 18 * u) + art
            + _words(s, x, ty, w, fy - ty, just="flex-start", big=big) + H._foot(s, z, x, w))


def arch(s: PageSpec, z: dict[str, float]) -> str:
    """A centred statement over the picture cut out as an arch."""
    u, W, H_ = _u(s), float(s.width), float(s.height)
    if _aspect(s) == "16:9":
        tw = W * 0.5 - z["x0"]
        pw, ph = W * 0.33, H_ * 0.88
        px = W * 0.59
        x, fy = z["x0"], H._foot_top(s, z, tw)
        big = _big(s, tw, (fy - z["y0"]) * 0.94, up=1.3, rule=True)
        art, _ = place(s, px, H_ - ph, pw, ph, at=(0.5, 0.58), css=f"border-radius:{_px(pw / 2)} {_px(pw / 2)} 0 0")
        ring = (f'<div class="tint" data-layer="background" data-el="arch_field" style="'
                f'{_box(px - 34 * u, H_ - ph - 34 * u, pw + 68 * u, ph + 34 * u)}border-radius:{_px(pw / 2 + 34 * u)} '
                f'{_px(pw / 2 + 34 * u)} 0 0"></div>')
        return ring + art + _words(s, x, z["y0"], tw, fy - z["y0"], just="center", big=big, rule=True) + H._foot(
            s, z, x, tw)
    x, w = z["x0"], z["w"]
    fy = H._foot_top(s, z, w)
    room = fy - z["y0"]
    lo = 0.4 if _aspect(s) != "1:1" else 0.44
    big = _big(s, w, room * (1 - lo) - 30 * u, up=1.25, points=False)
    need = min(room * (1 - lo), _need(s, w, big, points=False) + 8 * u)
    ph = room - need - 44 * u
    pw = min(W * 0.7, ph * 1.25)
    px, py = x + (w - pw) / 2, fy - ph - 4 * u
    rad = min(pw / 2, ph * 0.72)
    art, _ = place(s, px, py, pw, ph, at=(0.5, 0.58), css=f"border-radius:{_px(rad)} {_px(rad)} {_px(18 * u)} {_px(18 * u)}")
    ring = (f'<div class="tint" data-layer="background" data-el="arch_field" style="'
            f'{_box(px - 26 * u, py - 26 * u, pw + 52 * u, ph + 26 * u)}border-radius:{_px(rad + 26 * u)} '
            f'{_px(rad + 26 * u)} {_px(18 * u)} {_px(18 * u)}"></div>')
    return (ring + art + _words(s, x, z["y0"], w, need, just="flex-start", big=big, centred=True, points=False)
            + H._foot(s, z, x, w))


def compose(s: PageSpec, z: dict[str, float]) -> str:
    arr = arrangement(s.family, s.composition, _aspect(s), thumb=s.thumb)
    return {"bleed": bleed, "split": split, "frame": frame, "arch": arch}[arr](s, z)


# ---- the presenter fills the frame --------------------------------------------------------------------------------
FACE_ZONE = (0.06, 0.455)  # top and bottom of the part of a tall frame that belongs to the presenter's face


def presenter_full(s: PageSpec, z: dict[str, float]) -> str:
    """A tall presenter scene: the clip is the picture (it is composited under this page's surface layer); below the
    face one statement and at most one supporting element stand on a scrim that suits any clip."""
    u, W, H_ = _u(s), float(s.width), float(s.height)
    art = ""
    if s.image is not None:  # seen behind a presenter filmed on a plain screen, and in the cutaway
        art, _ = place(s, 0, 0, W, H_, at=(0.5, 0.36))
    x, w = z["x0"], z["w"]
    fy = H._foot_top(s, z, w)
    y = H_ * FACE_ZONE[1] + 14 * u
    sc = Scrim(mix(s.palette.primary, "#05080C", 0.74), 0.76, "#FFFFFF", "#F1F4F7",
               ensure_contrast(s.palette.accent, mix(s.palette.primary, "#05080C", 0.74), 3.0)[0])
    size = _size(s, s.scale.level("headline"))
    parts = [_t("headline", "headline", s.headline, max_lines=s.max_lines.get("headline", 3),
                inner=H._headline_html(s.headline, s.highlight), style=f"font-size:{_px(size)}")]
    if s.figure:
        parts.append(f'<div class="figwrap">{_t("figure", "figure", s.figure, max_lines=1)}'
                     f'{_t("figure_label", "body", s.figure_label, max_lines=2)}</div>')
    elif s.fact:
        parts.append(_t("fact", "subhead", s.fact, max_lines=3))
    elif s.milestones or s.sides:
        pairs = [(H.when(a), b) for a, b in (s.milestones[:1] + s.milestones[-1:])] if s.milestones else [
            (sd.label, sd.figure or (sd.points[0] if sd.points else "")) for sd in s.sides[:2]]
        parts.append('<div class="pgrid full">' + "".join(
            f'<div class="grp">{_t(f"side{i + 1}_label", "label", a, max_lines=2)}'
            f'{_t(f"side{i + 1}_figure", "subhead", b, max_lines=2)}</div>' for i, (a, b) in enumerate(pairs)) + "</div>")
    else:
        items = [c.title for c in s.cells[:3]] or s.points[:3]
        if items:
            parts.append('<div class="clist tight" data-layer="surface">' + "".join(
                f'<div class="crow body" data-step="{i + 1}" data-layer="typography" data-el="item_{i + 1}" data-text="1" '
                f'data-fit data-max-lines="2"><span class="pbar" data-layer="surface"></span><span>{H.E(t)}</span></div>'
                for i, t in enumerate(items)) + "</div>")
        elif s.body:
            parts.append(_t("body", "body", s.body, max_lines=3))
    col = (f'<div class="col" data-fit-box="text" style="{_box(x, y, w, fy - y)}justify-content:flex-end;'
           f'gap:{_px(18 * u)}">{"".join(parts)}</div>')
    return (art + _gradient(s, sc, 0, 0, W, H_, solid=(0, y + 30 * u, W, H_), axis="y", fade=H_ * 0.075)
            + _on(sc, col + H._foot(s, z, x, w)))


def css(s: PageSpec) -> str:
    u, p = _u(s), s.palette
    tint = mix(p.background, p.accent, 0.3) if luminance(p.background) > 0.2 else mix(p.background, p.accent, 0.45)
    return f"""
.scrim,.sheet,.pband,.tint{{position:absolute}} .pband{{background:var(--accent)}} .tint{{background:{tint}}}
.sheet{{background:var(--bg);border-radius:{_px(46 * u)} {_px(46 * u)} 0 0}}
.onpic .kick .label,.onpic .label,.onpic .body,.onpic .subhead{{color:var(--ink)}}
.onpic .badge{{color:var(--ink);border-color:var(--rule)}} .onpic .disclaimer,.onpic .caption,.onpic .counter{{color:var(--ink-muted)}}
.onpic .muted{{color:var(--ink-muted)}} .onpic .figure,.onpic .msval{{color:var(--ink)}}
.clist.tight{{gap:{_px(12 * u)}}} .pgrid.full{{width:100%}}
"""


__all__ = ["Arrangement", "FACE_ZONE", "ON_PICTURE_MIN", "Scrim", "arrangement", "compose", "css", "free_area",
           "picture_box", "place", "presenter_full", "scrim_for"]
