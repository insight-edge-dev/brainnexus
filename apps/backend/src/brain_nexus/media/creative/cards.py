"""Static pages around a real picture: posts, infographics, carousel slides and thumbnails (Mission 44, operator OP-11,
beyond RC4; sandbox, pre-T00).

A picture is never a small box in a corner. It fills the page (``full``), or it takes one edge-to-edge part of it
(``half``, ``band_stage``) and the brand's colour takes the rest. One grid for every page of a piece: the same margin, the
words left aligned, the fine print and the way to the next slide always at the same place. Few words in display sizes;
numbers only as the verified figure, its bars or its chart (``layouts`` draws those on the stage from here).

Where words stand on a picture, its part under them is measured and shaded as much as they need, and the subject stays
free (``shots._clear``); when no place is free, the words get the brand's field beside or below the picture.
A slide without a picture of its own shows no second look at another slide's: it is a page of type on the brand's colour.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import language as lang
from brain_nexus.media.creative import photo as PH
from brain_nexus.media.creative import shots as SH
from brain_nexus.media.creative.html import PageSpec, _aspect, _box, _est_lines, _px, _t, _u
from brain_nexus.media.creative.palette import luminance, mix

ARROW = 84.0
EM = 0.52  # width of a letter of the headline weight, in its size


@dataclass(frozen=True)
class Grid:
    x: float
    y: float
    w: float
    foot: float  # the upper edge of the fine print
    end: float  # its lower edge
    side: float  # width kept free at the right of the fine print (counter, arrow)

    @property
    def x1(self) -> float:
        return self.x + self.w


def _fine_px(s: PageSpec, el: str = "") -> float:
    """The required notice in its full size; a source, a calculation's note and the AI line a little smaller in a wide frame."""
    return H.notice_px(s) if el == "disclaimer" else H.FINE_COVER_PX if _aspect(s) == "16:9" else H.FINE_VIDEO_PX


def _lines(s: PageSpec, w: float) -> list[tuple[str, str, int]]:
    out = [("badge", s.badge), ("source", s.source_line), ("disclaimer", s.disclaimer)]
    return [(el, t, max(1, min(4, _est_lines(t, _fine_px(s, el) * _u(s), w, em=0.52)))) for el, t in out if t]


def grid(s: PageSpec, w: float | None = None) -> Grid:
    u = _u(s)
    x, y = float(s.safe["left_px"]), float(s.safe["top_px"])
    full = float(s.width - s.safe["right_px"]) - x
    w = min(full, w or full)
    side = (ARROW + 110) * u if s.counter else 0.0
    h = sum(n * _fine_px(s, e) for e, _t2, n in _lines(s, w - side)) * u * _lead(s) + 4 * u
    end = float(s.height - s.safe["bottom_px"])
    return Grid(x, y, w, end - max(h, ARROW * u if s.counter else 0.0), end, side)


def _lead(s: PageSpec) -> float:
    return 1.5 if s.language == "hi" else 1.28


def _last(s: PageSpec) -> bool:
    a, _, b = s.counter.partition("/")
    return a == b


def fine(s: PageSpec, g: Grid, ink: str, *, x: float | None = None) -> str:
    """The fine print, and on a carousel the slide's number and an arrow whose line runs over the edge to the next one."""
    u = _u(s)
    x = g.x if x is None else x
    st = f"line-height:{_lead(s)};color:{ink};text-wrap:balance"
    rows = "".join(f'<div data-layer="furniture" data-el="{el}" data-text="1" data-max-lines="{n + 1}" '
                   f'style="font-size:{_px(_fine_px(s, el) * u)}{";font-weight:680" if el == "badge" else ""}">{H.E(t)}</div>' for el, t, n in _lines(s, g.w - g.side))
    out = (f'<div class="shquiet" data-layer="furniture" style="{_box(x, g.foot, g.w - g.side, g.end - g.foot)}{st}">{rows}</div>')
    if not s.counter:
        return out
    d, cy = ARROW * u, g.end - ARROW * u / 2
    ax = g.x1 - d
    out += (f'<div data-layer="furniture" data-el="counter" data-text="1" style="position:absolute;right:{_px(s.width - ax + 20 * u)};'
            f'top:{_px(cy - 19 * u)};font-size:{_px(30 * u)};line-height:{_px(38 * u)};font-weight:680;color:{ink};'
            f'font-variant-numeric:tabular-nums">{H.E(s.counter)}</div>')
    head = "M7.4 12.4l3 3L16.8 9" if _last(s) else "M7 12h9.4M12.6 8l4 4-4 4"
    out += (f'<div data-layer="surface" data-el="next" style="{_box(ax, cy - d / 2, d, d)}position:absolute;border-radius:50%;'
            f'background:var(--accent)"><svg width="100%" height="100%" viewBox="0 0 24 24" aria-hidden="true"><path d="{head}" '
            f'fill="none" stroke="var(--on-accent)" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg></div>')
    line = "" if _last(s) else _bar(ax + d - 2 * u, cy - 3 * u, s.width - ax - d + 2 * u, 6 * u, "next_line")
    if not s.counter.startswith("1/"):  # the line of the slide before arrives here
        line += _bar(0, cy - 3 * u, g.x - 22 * u, 6 * u, "from_line")
    return out + line


def _bar(x: float, y: float, w: float, h: float, el: str = "bar") -> str:
    return f'<div class="scrim" data-layer="surface" data-el="{el}" style="{_box(x, y, w, h)}background:var(--accent)"></div>'


def _vars(s: PageSpec, colour: str, ink: str) -> str:
    from brain_nexus.media.creative.palette import ensure_contrast

    hot = ensure_contrast(s.palette.accent if luminance(colour) > 0.3 else mix(s.palette.accent, "#FFFFFF", 0.12), colour, 4.6)[0]
    on = "#0B0F14" if luminance(hot) > 0.2 else "#FFFFFF"
    soft = mix(ink, colour, 0.16)
    return (f"--ink:{ink};--display:{ink};--ink-muted:{soft};--accent:{hot};--on-accent:{on};--rule:{mix(colour, ink, 0.24)}")


def _ground(s: PageSpec, x: float, y: float, w: float, h: float, colour: str, el: str) -> str:
    return f'<div class="scrim" data-layer="background" data-el="{el}" style="{_box(x, y, w, h)}background:{colour}"></div>'


def deep(s: PageSpec) -> tuple[str, str]:
    return SH._colours(s, 0)


def light(s: PageSpec) -> tuple[str, str]:
    return s.palette.background, s.palette.ink


def _kick(s: PageSpec, text: str | None = None) -> str:
    """The small line above the headline: a short rule and the subject."""
    u, text = _u(s), s.kicker if text is None else text
    if not text or s.thumb:  # a thumbnail says one thing
        return ""
    px = 30
    return (f'<div class="kick" data-layer="typography" data-el="kicker" data-role="label" data-text="1" style="font-size:{_px(px * u)};'
            f'font-weight:680;color:var(--ink);line-height:{1.4 if s.language == "hi" else 1.15}">'
            f'<span class="kbar" data-layer="surface" data-el="kicker_bar"></span><span>{H.E(text)}</span></div>')


def _head(s: PageSpec, w: float, h: float, *, most: float, least: float = 56, lines: int = 4, tight: float = 1.02) -> tuple[str, float, float]:
    """(the headline's html, its height, its size) at the largest size the box takes."""
    u = _u(s)
    px = SH._largest(s, s.headline, w, h, most=most, least=least, lines=lines, tight=tight, em=EM)
    n = _est_lines(s.headline, px * u, w, em=EM)
    return (SH._display(s, "headline", s.headline, px, lines=max(lines, n), highlight=s.highlight, tight=tight),
            n * px * u * SH._lead(s, tight) * 1.04, px)


def _body(s: PageSpec, text: str, w: float, px: float, *, el: str = "body", lines: int = 4, weight: int = 480) -> tuple[str, float]:
    if not text:
        return "", 0.0
    u, lead = _u(s), 1.5 if s.language == "hi" else 1.32
    n = min(lines, _est_lines(text, px * u, w, em=0.5))
    return _t(el, "body", text, max_lines=lines, style=f"font-size:{_px(px * u)};line-height:{lead};font-weight:{weight};text-wrap:pretty"
              ), n * px * u * lead


def _type_size(s: PageSpec) -> tuple[float, float]:
    """(largest headline, supporting copy) of this frame."""
    if s.thumb:
        return (250.0 if _aspect(s) == "16:9" else 210.0), 0.0
    return {"9:16": (150.0, 46.0), "4:5": (136.0, 42.0), "1:1": (124.0, 40.0), "16:9": (128.0, 40.0)}[_aspect(s)]


# ---- one statement ------------------------------------------------------------------------------------------------
def _opens(s: PageSpec) -> bool:
    return s.counter.startswith("1/")


def statement(s: PageSpec) -> str:
    """A cover, a poster, a closing line: one thought and the picture."""
    pts = [] if _opens(s) or s.thumb else s.points[:3]  # the cover of a carousel promises, the next slides tell
    if s.image is None or s.borrowed:
        return type_page(s, pts)
    if pts or s.half:
        return half(s, pts)
    return full(s) or half(s, pts)


def full(s: PageSpec) -> str | None:
    """The picture fills the page and the words stand on its free part; None: it has none."""
    u, W = _u(s), float(s.width)
    wide = _aspect(s) == "16:9"
    most, small = _type_size(s)
    full_w = W - s.safe["right_px"] - s.safe["left_px"]
    tw = min(full_w, W * (0.54 if s.thumb else 0.46)) if wide else full_w
    g = grid(s, tw)  # beside the picture's subject the fine print keeps to the words' column
    # the fine print has a calm zone of its own, whatever the photograph shows: below the picture, or in the words' column
    # of a wide page, which the subject must leave free altogether
    H_ = float(s.height) if wide else float(round(g.foot - 26 * u))
    part = s if wide else replace(s, height=int(H_))
    room = (g.foot - g.y) * ((0.96 if s.thumb else 0.86) if wide else 0.5)
    k_h = 60 * u if s.kicker and not s.thumb else 0.0
    said, body_h = _body(s, s.body, tw, small, lines=3) if small else ("", 0.0)
    body_h += 56 * u if s.saves and said else 0
    for size in (1.0, 0.78):
        head, head_h, _px_ = _head(s, tw, (room - k_h - (body_h + 24 * u if said else 0)) * size, most=most * size, lines=4 if not wide else 5)
        need = k_h + head_h + (body_h + 24 * u if said else 0) + 6 * u
        if wide:
            y = g.y + (g.foot - 24 * u - g.y - need) / 2
            places = (((0.75, 0.52), (0.0, 0.0, (g.x + tw) / W, 1.0), (g.x / W, y / H_, tw / W, need / H_)),
                      ((0.25, 0.52), (1 - (g.x + tw) / W, 0.0, (g.x + tw) / W, 1.0), ((W - g.x - tw) / W, y / H_, tw / W, need / H_)))
            tops = (y, y)
        else:
            low = H_ - 40 * u - need
            tops = (low, g.y)
            air = 30 * u  # between the words and what the picture shows
            top, end = low - air, g.y + need + air
            places = (((0.5, max(0.3, top / H_ * 0.58)), (0.0, top / H_, 1.0, 1 - top / H_), (g.x / W, top / H_, tw / W, (need + air) / H_)),
                      ((0.5, (end + H_) / 2 / H_), (0.0, 0.0, 1.0, end / H_), (g.x / W, g.y / H_, tw / W, (need + air) / H_)))
        # 2 % of the subject reaches less than a third into the air, never the words
        got = SH._clear(part, 0, *places, **({"crowded": 0.02, "on_words": 0.0} if wide else {"on_words": 0.02}))
        if got is not None:
            break
    else:
        return None
    x = W - g.x - tw if wide and got else g.x
    y = tops[got]
    art, crop = SH._photo(part, 0, at=places[got][0], text=places[got][1])
    if wide:
        tones = SH._under(s, crop, g.y, H_, x + tw + 16 * u if not got else W, 0.0 if not got else x - 16 * u)
    else:
        tones = SH._under(part, crop, y - 10 * u, H_) if not got else SH._under(part, crop, 0, y + need)
    c = SH._ground_for(s, tones)
    ink = SH._ink_on(s, c)
    k = SH._strength(tones, c, ink)
    if wide:
        shade = SH._side_shade(s, g.x + tw, k, fade=W * 0.2, right=bool(got), ground=c)
    elif got:
        shade = SH._shade_top(part, y + need, k, fade=H_ * 0.2, ground=c)
    else:
        shade = SH._shade(part, y - 16 * u, k, fade=H_ * 0.24, ground=c)
    if s.saves and said:
        said = f'<div class="cta" data-layer="surface" data-el="cta">{SAVE}{said}</div>'
    words = SH._col(x, max(g.y, y - 8 * u), tw, need + 16 * u, _kick(s) + head + said, just="center" if wide else "flex-end" if not got else "flex-start",
                    gap=22 * u)
    wrap = SH._on_light(s, words, c, ink) if ink != SH.WHITE else SH._on_dark(s, words, tones, k)
    if wide:
        foot = fine(s, g, ink, x=x)
        return art + shade + wrap + (SH._on_light(s, foot, c, ink) if ink != SH.WHITE else SH._on_dark(s, foot, tones, k))
    colour, on = deep(s)
    foot = f'<div style="{_vars(s, colour, on)}">{fine(s, g, "var(--ink)")}</div>'
    return _ground(s, 0, H_, W, s.height - H_, colour, "field") + art + shade + wrap + foot


def half(s: PageSpec, pts: list[str]) -> str:
    """The picture edge to edge over one half, the words large on the brand's colour in the other."""
    u, W, H_ = _u(s), float(s.width), float(s.height)
    wide = _aspect(s) == "16:9"
    colour, ink = deep(s) if s.deep else light(s)
    most, small = _type_size(s)
    if wide:
        px = W * (0.52 if not s.thumb else 0.5)
        g = grid(s, px - s.safe["left_px"] - 56 * u)
        art, _ = PH.place(s, px, 0, W - px, H_, at=(0.5, 0.54))
        words = _words(s, g, g.y, g.foot - 34 * u, most, small, pts, just="center")
        field = _ground(s, 0, 0, px, H_, colour, "field")
    else:
        g = grid(s)
        low = g.foot - 38 * u
        need = _words_need(s, g, most, small, pts, low - H_ * (0.4 if _aspect(s) != "1:1" else 0.36) - 46 * u)
        top = max(H_ * 0.35, min(H_ * 0.62, low - need - 50 * u))
        if _aspect(s) != "9:16" and s.image.crop(W, top, at=(0.5, 0.54), variant=s.variant).seen < 0.88:
            return column(s, pts)  # an upright subject needs an upright part of the page
        art, _ = PH.place(s, 0, 0, W, top, at=(0.5, 0.54))
        words = _words(s, g, top + 46 * u, low, most, small, pts, just="center")
        field = _ground(s, 0, top, W, H_ - top, colour, "field")
    return field + art + f'<div style="{_vars(s, colour, ink)}">{words}{fine(s, g, "var(--ink)")}</div>'


def column(s: PageSpec, pts: list[str]) -> str:
    """The picture edge to edge over the right side of a square or 4:5 page, from the top to the bottom."""
    u, W, H_ = _u(s), float(s.width), float(s.height)
    colour, ink = deep(s) if s.deep else light(s)
    most, small = _type_size(s)
    px = W * 0.58
    g = grid(s)
    top = g.foot - 30 * u  # the fine print and the way on keep their place under both
    words = _words(s, Grid(g.x, g.y, px - g.x - 44 * u, g.foot, g.end, 0), g.y, top - 20 * u, most, small * 0.94, pts, just="center")
    art, _ = PH.place(s, px, 0, W - px, top, at=(0.5, 0.56))
    return _ground(s, 0, 0, W, H_, colour, "field") + art + f'<div style="{_vars(s, colour, ink)}">{words}{fine(s, g, "var(--ink)")}</div>'


def _words_need(s: PageSpec, g: Grid, most: float, small: float, pts: list[str], room: float) -> float:
    u = _u(s)
    k_h = 60 * u if s.kicker else 0.0
    said, body_h = _body(s, s.body, g.w, small, lines=4) if small and not pts else ("", 0.0)
    row = small * 1.32 * u + 30 * u
    p_h = sum(min(2, _est_lines(p, small * u, g.w - 60 * u, em=0.53)) * small * 1.32 * u + 30 * u for p in pts) if pts else 0.0
    _h, head_h, _p = _head(s, g.w, max(row, room - k_h - body_h - p_h - 50 * u), most=most)
    return k_h + head_h + (body_h + 24 * u if said else 0) + (p_h + 20 * u if pts else 0) + 10 * u


def _words(s: PageSpec, g: Grid, y: float, low: float, most: float, small: float, pts: list[str], *, just: str) -> str:
    u, h = _u(s), low - y
    k_h = 60 * u if s.kicker else 0.0
    said, body_h = _body(s, s.body, g.w, small, lines=4) if small and not pts else ("", 0.0)
    p_h = sum(min(2, _est_lines(p, small * u, g.w - 60 * u, em=0.53)) * small * 1.32 * u + 30 * u for p in pts) if pts else 0.0
    head, _hh, _p = _head(s, g.w, h - k_h - body_h - p_h - 50 * u, most=most, lines=5)
    rows = "".join(
        f'<div class="cardrow" data-layer="surface" data-el="point_box_{i + 1}" style="padding:{_px(14 * u)} 0">'
        f'{_t(f"point_{i + 1}", "body", p, max_lines=2, style=f"font-size:{_px(small * u)};line-height:{1.5 if s.language == "hi" else 1.3};font-weight:560")}</div>'
        for i, p in enumerate(pts))
    if s.saves and said:  # the last slide: what to do with it
        said = f'<div class="cta" data-layer="surface" data-el="cta">{SAVE}{said}</div>'
    return SH._col(g.x, y, g.w, h, _kick(s) + head + said + (f'<div style="width:100%">{rows}</div>' if rows else ""), just=just, gap=24 * u)


SAVE = ('<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4h10v16l-5-4.2L7 20z" fill="none" stroke="currentColor" stroke-width="2" '
        'stroke-linejoin="round"/></svg>')


def type_page(s: PageSpec, pts: list[str]) -> str:
    """A page of type on the brand's colour."""
    u = _u(s)
    colour, ink = deep(s)
    g = grid(s)
    most, small = _type_size(s)
    words = _words(s, g, g.y, g.foot - 40 * u, most * 1.25, small * 1.1, pts, just="center")
    return SH._field(s, colour, ink, "", SH._sweep(s, ink, len(s.headline))) + f'<div style="{_vars(s, colour, ink)}">{words}{fine(s, g, ink)}</div>'


# ---- a headline on a band, the content under it -------------------------------------------------------------------
def band_stage(s: PageSpec, *, share: float = 0.34, dense: bool = False) -> Any:
    """The upper part (the side, in a wide frame) as one edge-to-edge picture with the headline on it; the content stands
    on the plain ground below, down to the fine print."""
    from brain_nexus.media.creative.layouts import Stage

    u, W, H_ = _u(s), float(s.width), float(s.height)
    asp = _aspect(s)
    own = s.image is not None and not s.borrowed
    if asp == "16:9":
        bw = W * 0.38
        g = grid(s, W - s.safe["right_px"] - bw - 56 * u)
        x = bw + 56 * u
        tw = bw - s.safe["left_px"] - 40 * u
        head, need, _p = _head(s, tw, H_ * 0.6, most=92, least=48, lines=6)
        need += 60 * u if s.kicker else 0.0
        band = _band(s, (0, 0, bw, H_), (s.safe["left_px"], H_ - s.safe["bottom_px"] - need, tw, need), head, own, side=False)
        foot = f'<div style="{_vars(s, *light(s))}">{fine(s, g, s.palette.ink_muted, x=x)}</div>'
        return Stage(band, x, g.y, g.w, g.foot - 34 * u - g.y, foot)
    g = grid(s)
    share = {"9:16": 0.36, "4:5": 0.36, "1:1": 0.35}[asp] if not dense else {"9:16": 0.33, "4:5": 0.31, "1:1": 0.3}[asp]
    bh = H_ * share
    tw = W * (0.6 if own else 0.9) - g.x
    top = g.y
    pad = 34 * u
    head, need, _p = _head(s, tw, bh - top - pad - (52 * u if s.kicker else 0), most={"9:16": 96, "4:5": 88, "1:1": 80}[asp], least=48, lines=5)
    need += 52 * u if s.kicker else 0.0
    bh = max(bh, min(top + need + pad, H_ * 0.42))
    band = _band(s, (0, 0, W, bh), (g.x, bh - pad - need, tw, need), head, own, side=True)
    y = bh + 36 * u
    foot = f'<div style="{_vars(s, *light(s))}">{fine(s, g, s.palette.ink_muted)}</div>'
    return Stage(band, g.x, y, g.w, g.foot - 34 * u - y, foot)


def _band(s: PageSpec, box: tuple[float, float, float, float], words: tuple[float, float, float, float], head: str, own: bool, *,
          side: bool) -> str:
    """The picture over ``box`` with the headline at ``words``; a picture whose subject would stand under them, or none at
    all: the headline gets the brand's colour and the picture the room beside it."""
    u = _u(s)
    x, y, w, h = box
    colour, ink = deep(s)
    first = max(float(s.safe["top_px"]), words[1] - 16 * u)
    col = SH._col(words[0], first, words[2], words[1] + words[3] - first, _kick(s) + head, just="flex-end", gap=18 * u, el="head")
    if own:
        area = ((words[0] - x) / w, (words[1] - y) / h, words[2] / w, words[3] / h)
        view = min((s.image.crop(w, h, at=at, text=area, variant=s.variant) for at in (((0.8, 0.52), (0.72, 0.52)) if side else ((0.5, 0.3), (0.5, 0.24)))),
                   key=lambda v: v.cost)
        if view.seen >= 0.9 and view.under <= 0.08 and not s.words_off:
            art, crop = PH.place(s, x, y, w, h, crop=view.box)
            tones = PH._tones(s, crop, box, words)
            c = SH._ground_for(s, tones)
            on = SH._ink_on(s, c)
            sc = PH.Scrim(c, SH._strength(tones, c, on), on, on, s.palette.accent)
            shade = PH._gradient(s, sc, x, y, w, h, solid=(x, y, words[0] + words[2] - x, h) if side else (x, words[1] - 20 * u, w, h),
                                 axis="x" if side else "y", fade=w * 0.26 if side else h * 0.24)
            return art + shade + (SH._on_light(s, col, c, on) if on != SH.WHITE else SH._on_dark(s, col, tones, sc.opacity))
        if side:  # the subject keeps the right part of the band, the headline the brand's colour
            px = words[0] + words[2] + 24 * u
            art, _ = PH.place(s, px, y, x + w - px, h, at=(0.5, 0.54))
            return _ground(s, x, y, w, h, colour, "band") + art + f'<div style="{_vars(s, colour, ink)}">{col}</div>'
        py = words[1] - 44 * u
        art, _ = PH.place(s, x, y, w, py - y, at=(0.5, 0.54))
        return _ground(s, x, y, w, h, colour, "band") + art + f'<div style="{_vars(s, colour, ink)}">{col}</div>'
    return _ground(s, x, y, w, h, colour, "band") + f'<div style="{_vars(s, colour, ink)}">{col}</div>'


def rows(s: PageSpec, items: list[tuple[str, str]], note: str = "", *, el: str = "cell") -> str:
    """A short list under the band: a large number, the point, one line about it; thin rules, no boxes."""
    u = _u(s)
    n = max(1, len(items))
    st = band_stage(s, dense=n > 3)
    said, note_h = _body(s, note, st.w, 34, lines=2) if note else ("", 0.0)
    room = st.h - (note_h + 30 * u if said else 0)
    rh = min(room / n, 210 * u)
    num = min(104 * u, rh * 0.86)
    tw = st.w - num - 26 * u
    big, sub = (80.0, 42.0) if n < 3 else (64.0, 38.0) if n == 3 else (54.0, 34.0)  # few points stand large
    while big > 34 and any((min(2, _est_lines(a, big * u, tw, em=0.55)) * big * 1.12 + (min(2, _est_lines(b, sub * u, tw, em=0.52)) * sub * 1.3 + 6
                                                                                       if b else 0)) * u * (1.2 if s.language == "hi" else 1.0) > rh - 22 * u for a, b in items):
        big, sub = big - 2, max(28.0, sub - 1)
    out = []
    for i, (a, b) in enumerate(items):
        y = st.y + i * rh
        title = _t(f"{el}_{i + 1}_title" if el == "cell" else f"{el}_{i + 1}", "subhead", a, max_lines=2,
                   style=f"font-size:{_px(big * u)};line-height:{1.35 if s.language == 'hi' else 1.1};font-weight:740;letter-spacing:{'0' if s.language == 'hi' else '-0.015em'}")
        text = _t(f"{el}_{i + 1}_text", "body", b, max_lines=2, style=f"font-size:{_px(sub * u)};line-height:{1.45 if s.language == 'hi' else 1.26};color:var(--ink-muted);text-wrap:balance")
        out.append(f'<div class="listrow{" first" if i == 0 else ""}" data-layer="surface" data-step="{i + 1}" data-el="{el}_{i + 1}_row" style="{_box(st.x, y, st.w, rh)}">'
                   f'<div data-layer="typography" data-el="pnum_{i + 1}" data-text="1" style="flex:0 0 {_px(num)};font-size:{_px(num * 0.82)};line-height:0.9;'
                   f'font-weight:820;letter-spacing:-0.05em;color:var(--accent)">{i + 1}</div><div class="listtext" data-fit-box="{el}_{i + 1}" data-fit-group="rows">'
                   f'{title}{text}</div></div>')
    if said:
        out.append(SH._col(st.x, st.y + n * rh + 14 * u, st.w, room + note_h + 16 * u - n * rh, said, just="center", gap=0, el="note"))
    return st.html + f'<div style="{_vars(s, *light(s))}">{"".join(out)}</div>' + st.foot


def myth_fact(s: PageSpec) -> str:
    """What people say on the picture, what is true on the brand's colour, twice as large."""
    u, W, H_ = _u(s), float(s.width), float(s.height)
    wide = _aspect(s) == "16:9"
    own = s.image is not None and not s.borrowed
    colour, ink = deep(s)
    g = grid(s, None if not wide else W * 0.52 - s.safe["right_px"] - 60 * u)
    cut = W * 0.48 if wide else H_ * {"9:16": 0.44, "4:5": 0.4}.get(_aspect(s), 0.37)
    box = (0.0, 0.0, cut if wide else W, H_ if wide else cut)
    tw = (cut if wide else W * (0.62 if own else 0.92)) - g.x - (40 * u if wide else 0)
    top = g.y
    low = (g.end if wide else cut - 36 * u)
    tag_h = 46 * 1.15 * u + 42 * u + 56 * u
    k_h = 0.0
    px = SH._largest(s, s.myth, tw, low - top - tag_h - k_h, most=74, least=42, lines=6, tight=1.08, em=EM)
    m_h = _est_lines(s.myth, px * u, tw, em=EM) * px * u * SH._lead(s, 1.08) * 1.04
    # the headline of such a page ("Myth or fact?") is its name, not its message
    said = (_t("headline", "label", s.headline, max_lines=1, fit=False, style=f"font-size:{_px(30 * u)};line-height:1.3;font-weight:680;color:var(--ink)")
            + SH._tag(s, "myth_label", lang.label(s.language, "myth"), 34)
            + _t("myth", "subhead", s.myth, max_lines=7, style=f"font-size:{_px(px * u)};line-height:{SH._lead(s, 1.08)};font-weight:640;letter-spacing:-0.01em"))
    words = (g.x, low - m_h - tag_h, tw, m_h + tag_h)
    band = _plain_band(s, box, words, SH._col(words[0], words[1], tw, words[3], said, just="flex-end", gap=22 * u, el="myth"),
                       own, side=not wide)
    fx, fy = (cut + 60 * u, g.y) if wide else (g.x, cut + 40 * u)
    fh = g.foot - 34 * u - fy
    body, body_h = _body(s, s.body, g.w, 38, lines=3)
    fpx = SH._largest(s, s.fact, g.w, fh - 96 * u - body_h - 24 * u, most=112, least=46, lines=6, tight=1.04, em=EM)
    fact = SH._col(fx, fy, g.w, fh, SH._tag(s, "fact_label", lang.label(s.language, "fact"), 34) + _t(
        "fact", "headline", s.fact, max_lines=7, style=f"font-size:{_px(fpx * u)};line-height:{SH._lead(s, 1.04)};font-weight:780;letter-spacing:"
        f"{'0' if s.language == 'hi' else '-0.022em'};color:var(--ink)") + body, just="center", gap=24 * u, el="fact")
    field = _ground(s, cut if wide else 0, 0 if wide else cut, W - cut if wide else W, H_ if wide else H_ - cut, colour, "field")
    return field + band + f'<div style="{_vars(s, colour, ink)}">{fact}{fine(s, g, "var(--ink)", x=fx)}</div>'


def _plain_band(s: PageSpec, box: tuple[float, float, float, float], words: tuple[float, float, float, float], inner: str, own: bool, *, side: bool) -> str:
    """Quiet words on the picture, or beside it on the light ground when its subject would stand under them."""
    u = _u(s)
    x, y, w, h = box
    colour, ink = SH._colours(s, 1)
    if own:
        area = ((words[0] - x) / w, (words[1] - y) / h, words[2] / w, words[3] / h)
        view = s.image.crop(w, h, at=(0.8, 0.54) if side else (0.5, 0.3), text=area, variant=s.variant)
        if view.seen >= 0.9 and view.under <= 0.08 and not s.words_off:
            art, crop = PH.place(s, x, y, w, h, crop=view.box)
            tones = PH._tones(s, crop, box, words)
            c = SH._ground_for(s, tones)
            on = SH._ink_on(s, c)
            sc = PH.Scrim(c, SH._strength(tones, c, on), on, on, s.palette.accent)
            shade = PH._gradient(s, sc, x, y, w, h, solid=(x, y, words[0] + words[2] - x, h), axis="x", fade=w * 0.26) if side else PH._gradient(
                s, sc, x, y, w, h, solid=(x, y, w, h), axis="y", fade=1)
            return art + shade + (SH._on_light(s, inner, c, on) if on != SH.WHITE else SH._on_dark(s, inner, tones, sc.opacity))
        if side:
            px = words[0] + words[2] + 24 * u
            art, _ = PH.place(s, px, y, x + w - px, h, at=(0.5, 0.54))
            return _ground(s, x, y, w, h, colour, "band") + art + f'<div style="{_vars(s, colour, ink)}">{inner}</div>'
        art, _ = PH.place(s, x, y, w, words[1] - 44 * u - y, at=(0.5, 0.54))
        return _ground(s, x, y, w, h, colour, "band") + art + f'<div style="{_vars(s, colour, ink)}">{inner}</div>'
    return _ground(s, x, y, w, h, colour, "band") + f'<div style="{_vars(s, colour, ink)}">{inner}</div>'


def figure(s: PageSpec) -> str:
    """The verified figure as large as the page allows, what it is, and its chart; the assumptions stand in the fine print."""
    u = _u(s)
    asp = _aspect(s)
    s = replace(s, figure_label=re.sub(r"\s+at the assumptions below$", "", s.figure_label))  # they stand in the fine print
    st = band_stage(s, dense=True)
    flat = asp in ("1:1", "16:9")  # little height: what the figure is stands beside it
    chart_h = st.h * (0.6 if s.chart_svg else 0.0)
    most = {"1:1": 128, "16:9": 128, "4:5": 176, "9:16": 200}[asp]
    if not s.chart_svg:
        most *= 1.5
    px = SH._largest(s, s.figure, st.w * (0.6 if flat and s.chart_svg else 1.0), 400 * u, most=most, least=80, lines=1, tight=0.98)
    lpx = 36.0 if flat and s.chart_svg else 42.0
    num = _t("figure", "figure", s.figure, max_lines=1, style=f"font-size:{_px(px * u)};line-height:1;letter-spacing:-0.035em;font-weight:820;"
             f"color:var(--ink);flex:0 0 auto;width:auto")
    if flat and s.chart_svg:
        lw = st.w - H._vis(s.figure) * px * u * 0.56 - 40 * u
        label, lab_h = _body(s, s.figure_label, lw, lpx, el="figure_label", lines=3, weight=600)
        fh = max(px * u * 1.08, lab_h)
        inner = f'<div style="display:flex;align-items:center;gap:{_px(36 * u)};width:100%">{num}<div class="grow">{label}</div></div>'
    else:
        label, lab_h = _body(s, s.figure_label, st.w, lpx, el="figure_label", lines=3, weight=600)
        more, more_h = _body(s, s.figure_caption, st.w, 34, el="figure_caption", lines=2) if st.h - chart_h > px * u + lab_h + 130 * u else ("", 0.0)
        fh = px * u * 1.04 + lab_h + more_h + (14 + (14 if more else 0)) * u
        inner = num + label + more
    fh = min(fh + 8 * u, st.h * (0.5 if s.chart_svg else 1.0))
    if not s.chart_svg:
        fh = st.h
    words = SH._col(st.x, st.y, st.w, fh, inner, just="center", gap=14 * u, el="figure_block")
    chart = H._chart(s, st.x, st.y + fh + 24 * u, st.w, st.h - fh - 24 * u) if s.chart_svg else ""
    return st.html + f'<div style="{_vars(s, *light(s))}">{words}</div>{chart}' + st.foot


def versus(s: PageSpec) -> str:
    """Two equal columns under the band, each on its own ground from edge to edge; bars in the verified proportion."""
    u, W = _u(s), float(s.width)
    st = band_stage(s, dense=True)
    wide = _aspect(s) == "16:9"
    said, note_h = _body(s, s.body, st.w, 34, lines=2)
    note_h += 40 * u if said else 0
    x0, y0, x1 = (st.x - 56 * u if wide else 0.0), (0.0 if wide else st.y - 36 * u), W
    y1 = st.y + st.h - note_h + (6 * u if said else 20 * u)
    tall = _aspect(s) == "9:16"
    out = []
    ratios = [sd.ratio for sd in s.sides[:2] if sd.ratio is not None]
    for i, sd in enumerate(s.sides[:2]):
        colour, ink = SH._colours(s, 1 - i)
        if i == 0 and luminance(s.palette.background) > 0.5:
            colour = mix(s.palette.background, s.palette.primary, 0.09)
        if i and luminance(s.palette.primary) < 0.18:  # not the deep field again, which the headline may stand on
            colour = mix(s.palette.primary, "#FFFFFF", 0.04)
        if tall:
            bx, by, bw, bh = x0, y0 + i * (y1 - y0) / 2, x1 - x0, (y1 - y0) / 2
        else:
            bx, by, bw, bh = x0 + i * (x1 - x0) / 2, y0, (x1 - x0) / 2, y1 - y0
        left = st.x if i == 0 or tall else bx + 40 * u
        w = (bx + bw if (i == 0 and not tall) else st.x + st.w) - left - (36 * u if i == 0 and not tall else 0)
        parts = [_t(f"side{i + 1}_label", "subhead", sd.label, max_lines=2, style=f"font-size:{_px((46 if not sd.figure else 38) * u)};line-height:{SH._lead(s, 1.12)};font-weight:740")]
        if sd.figure:
            px = SH._largest(s, sd.figure, w, 200 * u, most=120, least=52, lines=1, tight=0.98)
            parts.append(_t(f"side{i + 1}_figure", "figure", sd.figure, max_lines=1, style=f"font-size:{_px(px * u)};line-height:1;letter-spacing:-0.03em;font-weight:820;color:var(--ink)"))
            if sd.caption:
                parts.append(_body(s, sd.caption, w, 32, el=f"side{i + 1}_caption", lines=3)[0])
            if len(ratios) == 2 and sd.ratio is not None:
                parts.append(f'<div data-layer="chart" data-el="side{i + 1}_bar" style="width:{max(0.0, min(1.0, sd.ratio)) * 100:.1f}%;height:{_px(34 * u)};background:var(--accent)"></div>')
        for k, p in enumerate(sd.points[:3]):
            parts.append(f'<div class="cardrow" data-layer="surface" style="padding:{_px(14 * u)} 0 0">{_body(s, p, w, 36, el=f"side{i + 1}_p{k + 1}", lines=4)[0]}</div>')
        out.append(_ground(s, bx, by, bw, bh, colour, f"side_{i + 1}") + f'<div style="{_vars(s, colour, ink)}">' + SH._col(
            left, by + 36 * u, w, bh - 66 * u, "".join(parts), just="center" if tall else "flex-start", gap=20 * u, el=f"side_{i + 1}") + "</div>")
    note = (f'<div style="{_vars(s, *light(s))}">' + SH._col(st.x, y1 + 12 * u, st.w, st.y + st.h - y1 - 8 * u, said, just="center", gap=0, el="verdict") + "</div>") if said else ""
    return "".join(out) + st.html + note + st.foot


def page(s: PageSpec) -> str | None:
    """The page of a static piece with pictures; None: a family that ``layouts`` draws on this module's stage."""
    if s.thumb or s.family in ("editorial_split", "typographic_poster"):
        return statement(s)
    if s.family == "framework_grid":
        return rows(s, [(c.title, c.text) for c in s.cells[:4]] or [(p, "") for p in s.points[:4]])
    if s.family == "checklist_card":
        return rows(s, [(p, "") for p in s.points[:6]], s.body, el="item")
    if s.family == "myth_fact":
        return myth_fact(s)
    if s.family == "data_hero":
        return figure(s)
    if s.family == "comparison_split":
        return versus(s)
    return None


def css(s: PageSpec) -> str:
    u = _u(s)
    return f"""
.cards .kick{{display:flex;align-items:center;gap:{_px(16 * u)}}} .cards .subhead{{color:var(--ink)}}
.cardrow{{width:100%;border-top:{_px(2 * u)} solid var(--rule)}}
.listrow{{position:absolute;display:flex;align-items:center;gap:{_px(26 * u)};border-top:{_px(2 * u)} solid var(--rule)}} .listrow.first{{border-top:0}}
.listtext{{flex:1 1 0;min-width:0;height:100%;display:flex;flex-direction:column;justify-content:center;gap:{_px(6 * u)};overflow:hidden}}
.listtext>*{{flex-shrink:0}}
.cta{{display:flex;align-items:center;gap:{_px(18 * u)};background:var(--accent);color:var(--on-accent);padding:{_px(16 * u)} {_px(30 * u)} {_px(16 * u)} {_px(22 * u)};border-radius:{_px(60 * u)}}}
.cta svg{{width:{_px(44 * u)};height:{_px(44 * u)};flex:0 0 auto}} .shot .cta .body{{color:var(--on-accent);width:auto;font-weight:680!important}}
"""


__all__ = ["band_stage", "css", "fine", "grid", "page"]
