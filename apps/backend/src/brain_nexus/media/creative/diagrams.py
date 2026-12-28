"""Animated explanatory diagrams that carry a whole scene (Mission 44 creative correction).

A diagram shows an *idea* (where a stop-loss sits, how a trade size follows from a loss limit, which part of a whole is
meant). It is never a chart of data: ``charts.py`` draws verified figures. Every picture with an invented path or figure
says "Illustrative" inside the picture, names no instrument, and prints round numbers only; every sum it prints is
worked out and checked here (``DiagramError`` when it does not come out).

``pick`` chooses by what a sentence means and returns "" when nothing truly fits. Trading kinds need a trading text and
are never offered for another category. ``params_for`` reads the figures a sentence itself names ("one third of ..."),
so that the picture and the voice say the same.

Drawn as SVG on a transparent field for a dark or a light surface, in the brand's own colours: one accent carries the
point. The build-up runs through ``html.progress`` (``data-anim`` and ``--p``); at p = 1 the picture is a finished still.
No SVG filter is used: glows are gradients, cheap to repaint on every frame.
"""

from __future__ import annotations

import hashlib
import html
import json
import math
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from brain_nexus.media.creative.charts import E_FONT, ChartRender
from brain_nexus.media.creative.palette import (Palette, contrast, ensure_contrast, from_hls, hls, luminance, mix,
                                                with_lightness)

LABEL_MIN = 34.0  # px at the 1080 reference: no word of a diagram is set smaller, except the "Illustrative" mark
MARK_PX = 29.0
RISING, FALLING = "#12A06E", "#E5484D"  # the market's own two colours: each reads on a dark and on a light surface


class DiagramError(ValueError):
    code = "DIAGRAM_PARAMS"


# ---- one worked example for a whole piece --------------------------------------------------------------------------
def worked_example(risk_percent: int = 2, times: float = 10) -> dict[str, float]:
    """Every figure of the trading pictures, worked out from one account of 1,000, so that no two of them disagree:
    2% of 1,000 is a loss limit of 20; with a stop 4 away that is a trade size of 5; a stop moved to 8 loses 40."""
    limit = 10 * risk_percent
    return {"balance": 1000, "deposit": 1000, "times": times, "move_percent": 1, "risk_percent": risk_percent, "limit": limit, "size": 5,
            "distance": limit / 5, "tight_distance": limit / 5, "wide_distance": limit / 2, "first_distance": limit / 5, "moved_distance": 2 * limit / 5}


EXAMPLE = worked_example()


def _of(*keys: str) -> dict[str, float]:
    return {k: EXAMPLE[k] for k in keys}


# ---- words --------------------------------------------------------------------------------------------------------
WORDS: dict[str, tuple[str, str]] = {
    "illustrative": ("Illustrative", "केवल उदाहरण"),
    "entry": ("Entry", "एंट्री"), "stop": ("Stop-loss", "स्टॉप-लॉस"), "zone": ("Planned loss", "तय नुकसान"),
    "closed": ("Trade closed", "ट्रेड बंद"), "without": ("Without a stop-loss", "स्टॉप-लॉस के बिना"),
    "last_low": ("Last low", "पिछला लो"), "zone_of": ("Planned loss: {m}", "तय नुकसान: {m}"),
    "unit_value": ("{n} units × {v} = position of {m}", "{n} यूनिट × {v} = {m} की पोज़िशन"),
    "exit": ("Exit", "एग्ज़िट"), "tight": ("Tight stop", "पास का स्टॉप"), "wide": ("Wide stop", "दूर का स्टॉप"),
    "same_loss": ("Same loss limit: {m}", "नुकसान की सीमा वही: {m}"), "size": ("Trade size", "ट्रेड साइज़"),
    "limit": ("Loss limit", "नुकसान की सीमा"), "distance": ("Stop distance", "स्टॉप की दूरी"),
    "account": ("Whole account: {m}", "पूरा खाता: {m}"), "at_risk": ("{m} at risk on one trade", "एक ट्रेड में जोखिम: {m}"),
    "of": ("{a} of {b}", "{b} में से {a}"), "example": ("Example: ", "उदाहरण: "), "units": ("units", "यूनिट"), "per_unit": ("per unit", "प्रति यूनिट"),
    "limit_unit": ("money you accept to lose", "जितना नुकसान मंज़ूर हो"), "distance_unit": ("loss per unit at the stop", "स्टॉप पर प्रति यूनिट नुकसान"),
    "deposit": ("Deposit", "जमा राशि"), "position": ("Position", "पोज़िशन"),
    "move": ("Same {m}% move", "वही {m}% बदलाव"), "of_deposit": ("{m}% of the deposit", "जमा राशि का {m}%"),
    "plan1": ("Exit", "एग्ज़िट"), "plan2": ("Distance", "दूरी"), "plan3": ("Size", "साइज़"),
    "hint1": ("Where the idea is wrong", "जहाँ सोच गलत साबित हो"), "hint2": ("From entry to stop-loss", "एंट्री से स्टॉप-लॉस तक"),
    "hint3": ("Fits the loss limit", "नुकसान की सीमा के अंदर"),
    "first_stop": ("First stop", "पहला स्टॉप"), "moved_stop": ("Moved stop", "खिसका स्टॉप"),
    "planned": ("{m} planned", "तय: {m}"), "total": ("{m} in total", "कुल {m}"), "same_size": ("Same trade size: {m} units", "ट्रेड साइज़ वही: {m} यूनिट"),
    "trend": ("Trend", "ट्रेंड"), "range": ("Range", "रेंज"),
    "start": ("Start", "शुरुआत"), "later": ("Over time", "समय के साथ"), "part": ("This part", "यह हिस्सा"),
    "whole": ("The whole", "पूरा"), "before": ("Before", "पहले"), "after": ("After", "बाद में"),
}
_LISTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "compare_bars": (("Option A", "Option B"), ("विकल्प A", "विकल्प B")),
    "steps_flow": (("First", "Next", "Then"), ("पहले", "फिर", "उसके बाद")),
    "timeline_path": (("Start", "Halfway", "Finish"), ("शुरुआत", "आधा रास्ता", "समाप्ति")),
    "checklist_ticks": (("First check", "Second check", "Third check"), ("पहली जाँच", "दूसरी जाँच", "तीसरी जाँच")),
    "funnel_steps": (("Many", "Some", "Few"), ("बहुत", "कुछ", "थोड़े")),
}


def text_width(text: str, px: float) -> float:
    """A careful estimate of a bold line's width (slightly generous: a label must never leave its place)."""
    w = 0.0
    for ch in text:
        if unicodedata.category(ch) in ("Mn", "Cf"):
            continue
        if "\u0900" <= ch <= "\u097f":
            w += 0.30 if unicodedata.category(ch) == "Mc" else 0.66
        elif ch == " ":
            w += 0.27
        elif ch in "iljtfr.,:;'|!()-":
            w += 0.40
        elif ch.isdigit():
            w += 0.50 if ch == "1" else 0.67
        elif ch in "mwMW%@":
            w += 0.92
        elif ch.isupper():
            w += 0.72
        else:
            w += 0.61
    return w * px


def _n(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


def _num(v: float) -> str:
    return f"{v:,.2f}".rstrip("0").rstrip(".") if v % 1 else f"{v:,.0f}"


def _quotient(a: float, b: float, what: str) -> float:
    """a / b, refused unless it comes out in at most two decimals (a printed sum must be exact)."""
    if not (a > 0 and b > 0):
        raise DiagramError(f"{what}: both numbers must be above zero")
    q = round(a / b, 2)
    if abs(q * b - a) > 1e-9 * max(1.0, a):
        raise DiagramError(f"{what}: {_num(a)} / {_num(b)} does not come out in a round number")
    return q


def _round_number(v: float) -> bool:
    """At most two leading digits and no price-like decimals: 100, 20, 1,500, 2.5; never 1.0847 or 1,237."""
    s = f"{v:.6f}".rstrip("0").rstrip(".").replace(".", "").strip("0")
    return len(s) <= 2


def _figure(p: dict[str, Any], key: str) -> float:
    v = p[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
        raise DiagramError(f"{key} must be a number above zero")
    if not _round_number(float(v)):
        raise DiagramError(f"{key} {v} is not a round number; a diagram never prints a real-looking figure")
    return float(v)


# ---- the build-up -------------------------------------------------------------------------------------------------
HEAD = 0.2  # this share of the build-up has already happened in the very first picture: a scene never starts empty


def _t(v: float) -> float:
    return (v - HEAD) / (1 - HEAD)


def _ease(a: float, b: float) -> str:
    """CSS: 0 at a, 1 at b, fast first and then settling."""
    a, b = _t(a), _t(b)
    u = f"clamp(0,({b:.3f} - var(--p,1))*{1 / max(0.001, b - a):.3f},1)"
    return f"(1 - {u}*{u}*{u})"


def _even(a: float, b: float) -> str:
    """CSS: 0 at a, 1 at b, at one speed."""
    a, b = _t(a), _t(b)
    if a < 0:  # under way before the first picture
        return f"clamp(0,{-a / (b - a):.3f} + var(--p,1)*{1 / (b - a):.3f},1)"
    return f"clamp(0,(var(--p,1) - {a:.3f})/{max(0.001, b - a):.3f},1)"


_MOVES = re.compile(r'data-at="(-?[\d.]+)" data-end="(-?[\d.]+)"|clamp\(0,\((-?[\d.]+) - var\(--p,1\)\)\*([\d.]+),1\)')
_RUNS = re.compile(r'clamp\(0,(?:([\d.]+) \+ var\(--p,1\)\*([\d.]+)|\(var\(--p,1\) - ([\d.]+)\)/([\d.]+)),1\)')  # what goes on at one speed
SEEN = 0.6  # a part that arrives fast and settles has done what the eye sees of it after this share of its time
STILL_S = 0.7  # nothing new for longer than this, and the build-up goes on to its next part


def moves(svg: str) -> list[tuple[float, float]]:
    """When in the build-up something visibly arrives, from and to."""
    got = [(float(m[1]), float(m[2])) if m[1] else (float(m[3]) - 1 / float(m[4]), float(m[3])) for m in _MOVES.finditer(svg)]
    runs = [(0.0, (1 - float(m[1])) / float(m[2])) if m[1] else (float(m[3]), float(m[3]) + float(m[4])) for m in _RUNS.finditer(svg)]
    return sorted([*((x, x + (y - x) * SEEN) for x, y in got), *runs])


def paced(svg: str, a: float, b: float, seconds: float, n: int) -> list[float]:
    """The build-up of a diagram from ``a`` to ``b`` in ``n`` steps, so that it never waits: a stretch in which nothing
    arrives passes in ``STILL_S`` at most, and the parts that do arrive share the time this frees."""
    legs, at = [], a  # (where a stretch ends, how long it is, whether something arrives in it)
    for x, y in [(max(a, x), min(b, y)) for x, y in moves(svg) if y > a and x < b]:
        legs += [(x, x - at, False)] * (x > at) + [(y, y - max(at, x), True)] * (y > max(at, x))
        at = max(at, y)
    legs += [(b, b - at, False)] * (b > at and bool(legs))
    waits = sum(min(STILL_S, size * seconds / (b - a)) for _to, size, moving in legs if not moving)
    busy = sum(size for _to, size, moving in legs if moving)
    marks = [(a, 0.0)]  # (progress, second)
    for to, size, moving in legs if busy and waits < seconds else [(b, b - a, True)]:
        took = size * (seconds - waits) / busy if moving and busy else seconds if moving else min(STILL_S, size * seconds / (b - a))
        marks.append((to, marks[-1][1] + took))
    out, k = [], 0
    for j in range(n):
        s = marks[-1][1] * j / max(1, n - 1)
        while k < len(marks) - 2 and s > marks[k + 1][1]:
            k += 1
        (p0, s0), (p1, s1) = marks[k], marks[k + 1]
        out.append(round(min(b, p0 + (p1 - p0) * (s - s0) / max(1e-9, s1 - s0)), 4))
    return out


# light that swells and sinks for as long as the picture is shown, and is at rest at p = 1
_BREATH = "0.76 + 0.24*cos(var(--p,1)*5turn)"


def _breathe(body: str, by: float = 0.05, axis: str = "") -> str:
    """A small steady movement of one piece; at p = 1 it has its own size again."""
    return (f'<g style="transform-box:fill-box;transform-origin:50% 50%;transform:scale{axis}(calc(1 + {by:g}*sin(var(--p,1)*5turn)))">{body}</g>')


def _an(kind: str, a: float, b: float, body: str, extra: str = "") -> str:
    return f'<g data-anim="{kind}" data-at="{_t(a):.3f}" data-end="{_t(b):.3f}"{extra}>{body}</g>'


def _fade(a: float, b: float, body: str) -> str:
    return _an("fade", a, b, body)


def _up(a: float, b: float, body: str, by: float = 40) -> str:
    return _an("up", a, b, body, f' data-by="{_n(by)}"')


def _slide(a: float, b: float, body: str, dx: float = 0, dy: float = 0, *, even: bool = False) -> str:
    """``even``: it comes in at one speed, for a long way that is explained while it goes on."""
    if even:
        away = f"(1 - {_even(a, b)})"
        return f'<g style="transform:translate(calc({away}*{_n(dx)}px),calc({away}*{_n(dy)}px))">{body}</g>'
    return _an("slide", a, b, body, f' data-dx="{_n(dx)}" data-dy="{_n(dy)}"')


def _pop(a: float, b: float, body: str, origin: str = "50% 50%", axis: str = "", *, area: bool = False) -> str:
    """``area``: what it covers grows at one speed, for a size that is explained, and counted, while it grows."""
    size = f"sqrt({_even(a, b)})" if area else _ease(a, b)
    return (f'<g style="transform-box:fill-box;transform-origin:{origin};transform:scale{axis}(calc({size}))">'
            f"{body}</g>")


def _path(d: str, stroke: str, sw: float, *, at: tuple[float, float] | None = None, fill: str = "none",
          extra: str = "") -> str:
    anim = f' data-anim="draw" data-at="{_t(at[0]):.3f}" data-end="{_t(at[1]):.3f}"' if at else ""
    return (f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{_n(sw)}" stroke-linecap="round" '
            f'stroke-linejoin="round"{anim} {extra}/>')


def _drawn(d: str, stroke: str, sw: float, at: tuple[float, float], extra: str = "") -> str:
    """A line that is drawn at one speed."""
    return (f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="{_n(sw)}" stroke-linecap="round" stroke-linejoin="round" '
            f'pathLength="1" style="stroke-dasharray:1 1;stroke-dashoffset:calc(1 - {_even(*at)})" {extra}/>')


def _lead(d: str, col: str, r: float, at: tuple[float, float], light: str = "", *, gone: float = 2) -> str:
    """The point in front of such a line, as a price or a value moves: the eye always has something to follow. It is there
    from the moment the line begins. ``gone``: when it goes, where another line takes over."""
    ends = f";opacity:calc(min((var(--p,1) - {_t(at[0] - 0.02):.3f})*50,({_t(gone):.3f} - var(--p,1))*50))"
    return (f'<g style="offset-path:path(\'{d}\');offset-rotate:0deg;offset-distance:calc({_even(*at)}*100%){ends}">'
            f"{light}{_circ(0, 0, r, col)}</g>")


def _rect(x: float, y: float, w: float, h: float, fill: str, r: float = 0, extra: str = "") -> str:
    return (f'<rect x="{_n(x)}" y="{_n(y)}" width="{_n(max(0.0, w))}" height="{_n(max(0.0, h))}" rx="{_n(r)}" '
            f'fill="{fill}" {extra}/>')


def _circ(x: float, y: float, r: float, fill: str, extra: str = "") -> str:
    return f'<circle cx="{_n(x)}" cy="{_n(y)}" r="{_n(r)}" fill="{fill}" {extra}/>'


def _poly(pts: list[tuple[float, float]], fill: str, extra: str = "") -> str:
    return f'<polygon points="{" ".join(f"{_n(x)},{_n(y)}" for x, y in pts)}" fill="{fill}" {extra}/>'


def _smooth(pts: list[tuple[float, float]], k: float = 0.18) -> str:
    """A soft curve through every point."""
    d = f"M{_n(pts[0][0])} {_n(pts[0][1])}"
    for i in range(len(pts) - 1):
        p0, p1, p2, p3 = pts[max(0, i - 1)], pts[i], pts[i + 1], pts[min(len(pts) - 1, i + 2)]
        d += (f" C{_n(p1[0] + (p2[0] - p0[0]) * k)} {_n(p1[1] + (p2[1] - p0[1]) * k)} "
              f"{_n(p2[0] - (p3[0] - p1[0]) * k)} {_n(p2[1] - (p3[1] - p1[1]) * k)} {_n(p2[0])} {_n(p2[1])}")
    return d


# ---- the stage ---------------------------------------------------------------------------------------------------
class _Stage:
    """One picture being drawn: its box, unit, colours, words and the defs it needs."""

    def __init__(self, kind: str, pal: Palette, w: int, h: int, u: float, dark: bool, params: dict[str, Any],
                 language: str) -> None:
        self.kind, self.w, self.h, self.u, self.dark, self.p = kind, float(w), float(h), u, dark, params
        self.lang = 1 if language == "hi" else 0
        self.thumb = bool(params.get("thumb"))
        self.wide = w > h * 1.3
        raw = json.dumps([kind, w, h, round(u, 4), dark, params, language, pal.model_dump(mode="json")], sort_keys=True,
                         ensure_ascii=False, default=str)
        self.id = "dg" + hashlib.sha256(raw.encode()).hexdigest()[:8]
        self.L = max(LABEL_MIN * u, min(math.sqrt(w * h) * 0.045, 58 * u)) * (1.6 if self.thumb else 1.0)
        self.L = max(LABEL_MIN * u, min(self.L, h * 0.1))
        self.band = self.wide and h < 580 * u  # a low band: one row of everything
        self.defs: list[str] = []
        self.out: list[str] = []
        self.ends: list[str] = []
        self.marked = False
        self.pad = 14 * u
        hue, _, sat = hls(pal.primary)
        sat = min(sat, 0.62)
        if dark:
            self.base = pal.background if luminance(pal.background) < 0.06 else from_hls(hue, 0.12, sat)
            self.ink, self.soft = "#FFFFFF", mix("#FFFFFF", pal.primary, 0.24)
            self.hi, self.mid, self.low, self.deep = (from_hls(hue, 0.86, min(0.9, sat + 0.25)), from_hls(hue, 0.58, sat),
                                                      from_hls(hue, 0.38, sat), from_hls(hue, 0.22, sat))
            self.line = mix(self.base, "#FFFFFF", 0.32)
            self.acc = ensure_contrast(pal.accent, self.base, 5.0)[0]
            self.acc_ink = self.acc
        else:
            self.base = pal.background if luminance(pal.background) > 0.5 else "#FFFFFF"
            self.ink, self.soft = ensure_contrast(mix(pal.primary, "#000000", 0.35), self.base, 7.0)[0], \
                ensure_contrast(mix(pal.primary, "#000000", 0.1), self.base, 4.5)[0]
            self.hi, self.mid, self.low, self.deep = (with_lightness(pal.primary, 0.26), from_hls(hue, 0.45, sat),
                                                      from_hls(hue, 0.62, sat), from_hls(hue, 0.84, sat))
            self.line = mix(self.base, pal.primary, 0.34)
            self.acc = ensure_contrast(pal.accent, self.base, 3.0)[0]
            self.acc_ink = ensure_contrast(pal.accent, self.base, 4.5)[0]
        # a warning is the one thing outside the brand's colours: a clear red, away from the accent's own hue
        red = from_hls(0.965 if hls(self.acc)[0] < 0.045 else 0.005, 0.60 if dark else 0.46, 0.80)
        self.warn, self.warn_ink = ensure_contrast(red, self.base, 3.6)[0], ensure_contrast(red, self.base, 4.5)[0]
        self.acc_l, self.acc_d = mix(self.acc, "#FFFFFF", 0.38), mix(self.acc, "#000000", 0.34)
        self.on_acc = max(("#FFFFFF", "#0B1118"), key=lambda c: contrast(c, self.acc))
        # a rising and a falling candle mean the same in every theme and for every brand
        self.rise, self.fall = RISING, FALLING

    # words
    def word(self, key: str, **k: str) -> str:
        """The caller's word (``key`` or, where ``key`` is a figure, ``key_label``), else the standard one."""
        t = self.p.get(f"{key}_label") or self.p.get(key)
        return t.strip() if isinstance(t, str) and t.strip() else WORDS[key][self.lang].format(**k)

    def items(self, least: int = 2, most: int = 5) -> list[str]:
        got = [str(x).strip() for x in (self.p.get("labels") or []) if str(x).strip()] or \
            list(_LISTS[self.kind][self.lang])
        if not least <= len(got) <= most:
            raise DiagramError(f"{self.kind} takes {least} to {most} labels, not {len(got)}")
        return got

    # paint
    def grad(self, name: str, stops: list[tuple[float, str, float]], *, across: bool = False, radial: bool = False,
             box: tuple[float, float, float, float] | None = None) -> str:
        st = "".join(f'<stop offset="{o:g}" stop-color="{c}" stop-opacity="{a:g}"/>' for o, c, a in stops)
        gid = f"{self.id}{name}"
        if radial:
            self.defs.append(f'<radialGradient id="{gid}">{st}</radialGradient>')
        else:
            x0, y0, x1, y1 = box or ((0, 0, 1, 0) if across else (0, 0, 0, 1))
            units = ' gradientUnits="userSpaceOnUse"' if box else ""
            self.defs.append(f'<linearGradient id="{gid}" x1="{x0:g}" y1="{y0:g}" x2="{x1:g}" y2="{y1:g}"{units}>{st}'
                             "</linearGradient>")
        return f"url(#{gid})"

    def clip(self, name: str, inner: str) -> str:
        self.defs.append(f'<clipPath id="{self.id}{name}">{inner}</clipPath>')
        return f'clip-path="url(#{self.id}{name})"'

    def wipe(self, name: str, x: float, y: float, w: float, h: float, a: float, b: float, body: str, *, even: bool = False) -> str:
        """``body`` uncovered from left to right; ``even``: at one speed, together with a line that is."""
        c = self.clip(name, f'<rect x="{_n(x)}" y="{_n(y)}" height="{_n(h)}" width="{_n(w)}" '
                            f'style="width:calc({(_even if even else _ease)(a, b)}*{_n(w)}px)"/>')
        return f"<g {c}>{body}</g>"

    def add(self, *parts: str) -> None:
        self.out.extend(parts)

    def fit(self, text: str, room: float, size: float, lines: int = 1) -> tuple[list[str], float]:
        """The lines and the size at which ``text`` stands inside ``room``."""
        words = text.split()
        while True:
            for n in range(1, min(lines, len(words)) + 1):
                if n == 1:
                    if text_width(text, size) <= room:
                        return [text], size
                    continue
                cuts = sorted(range(1, len(words)), key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))))
                for i in cuts:
                    two = [" ".join(words[:i]), " ".join(words[i:])]
                    if all(text_width(t, size) <= room for t in two):
                        return two, size
            size *= 0.95
            if size < 6 * self.u:
                raise DiagramError(f"a label has no room: {text!r}")

    def same(self, texts: list[str], room: float, size: float, lines: int = 2) -> float:
        """The size at which every one of these labels fits: labels of one row are set alike."""
        return min(self.fit(t, room, size, lines)[1] for t in texts)

    def text(self, x: float, y: float, t: str, size: float, fill: str, anchor: str = "middle", weight: int = 700,
             extra: str = "", spacing: float = -0.01) -> str:
        """``y``: the middle of the capitals."""
        sp = "" if self.lang else f"letter-spacing:{spacing:g}em;"
        return (f'<text x="{_n(x)}" y="{_n(y + size * 0.355)}" text-anchor="{anchor}" style="{E_FONT};{sp}'
                f'font-size:{_n(size)}px;font-weight:{weight};font-variant-numeric:tabular-nums" fill="{fill}" {extra}>'
                f"{html.escape(t, quote=True)}</text>")

    def label(self, x: float, y: float, t: str, room: float, size: float, fill: str, anchor: str = "middle",
              lines: int = 1, weight: int = 700) -> str:
        """One or two lines centred on ``y``."""
        got, px = self.fit(t, room, size, lines)
        gap = px * 1.16
        self.ends.append(t)
        return "".join(self.text(x, y + (i - (len(got) - 1) / 2) * gap, g, px, fill, anchor, weight)
                       for i, g in enumerate(got))

    def count(self, x: float, y: float, v: float, size: float, fill: str, a: float, b: float, anchor: str = "middle",
              pre: str = "", post: str = "", weight: int = 800, block: str = "", even: bool = False) -> str:
        """``block``: the slab (``data-block``) this number stands in and must never leave, also while both grow. ``even``: it runs
        up at one speed, so that it is true at every moment for a slab whose area does the same."""
        t = f"{pre}{_num(v)}{post}"
        digits = len(_num(v).split(".")[1]) if "." in _num(v) else 0
        self.ends.append(t)
        if v <= 100:  # a small number is simply set down: running up to it would show other, wrong sums on the way
            return _up(a, a + 0.07, self.text(x, y, t, size, fill, anchor, weight, spacing=-0.03))
        ex = (f'data-in="{block}" ' if block else "") + ('data-even="1" ' if even else "") + (f'data-anim="count" data-to="{v:g}" data-from="0" data-digits="{digits}" data-pre="{pre}" data-post="{post}" '
              f'data-at="{_t(a):.3f}" data-end="{_t(b):.3f}"')
        return _fade(a, a + 0.03, self.text(x, y, t, size, fill, anchor, weight, ex, -0.03))

    def tag_w(self, t: str, size: float) -> float:
        return text_width(t, size) + size * 1.15

    def tag(self, x: float, y: float, t: str, size: float, *, accent: bool = False, warn: bool = False, anchor: str = "end",
            room: float = 1e9) -> str:
        """A solid name plate, as a broadcast graphic sets it; ``y``: its middle."""
        while self.tag_w(t, size) > room:
            size *= 0.96
        w, h = self.tag_w(t, size), size * 1.62
        x0 = x - w if anchor == "end" else x - w / 2 if anchor == "middle" else x
        fill = self.acc if accent else (self.ink if self.dark else self.hi)
        ink = self.on_acc if accent else ("#0B1118" if self.dark else "#FFFFFF")
        if warn:
            fill, ink = self.warn, max(("#FFFFFF", "#0B1118"), key=lambda c: contrast(c, self.warn))
        self.ends.append(t)
        return (_rect(x0, y - h / 2 + size * 0.12, w, h, "#000000", h * 0.24, 'fill-opacity="0.22"')
                + _rect(x0, y - h / 2, w, h, fill, h * 0.24) + self.text(x0 + w / 2, y, t, size, ink))

    def glow(self, x: float, y: float, rx: float, ry: float, col: str, a: float = 0.4) -> str:
        name = f"gl{len(self.defs)}"
        g = self.grad(name, [(0, col, a), (0.45, col, a * 0.38), (1, col, 0)], radial=True)
        return f'<ellipse cx="{_n(x)}" cy="{_n(y)}" rx="{_n(rx)}" ry="{_n(ry)}" fill="{g}" style="opacity:calc({_BREATH})"/>'

    def backdrop(self, *, grid: int = 0, y0: float = 0, y1: float = 0) -> None:
        """Depth behind the picture that fades out before the edges of its box: no panel, no frame."""
        self.add(self.glow(self.w * 0.5, self.h * 0.5, self.w * 0.52, self.h * 0.5, self.mid, 0.30 if self.dark else 0.16))
        if grid:
            g = self.grad("gr", [(0, self.line, 0), (0.1, self.line, 0.55), (0.9, self.line, 0.55), (1, self.line, 0)],
                          box=(0, 0, self.w, 0))
            self.add(*(_rect(0, y0 + (y1 - y0) * i / (grid - 1), self.w, 2 * self.u, g) for i in range(grid)))

    def mark(self) -> float:
        """The "Illustrative" mark in the lower left corner; returns the height it keeps free at the bottom."""
        self.marked = True
        size = MARK_PX * self.u * ((1.2 if self.band else 1.5) if self.thumb else 1.0)
        y = self.h - size * 0.72
        t = WORDS["illustrative"][self.lang]
        self.add(_rect(self.pad, y - size * 0.38, size * 0.2, size * 0.76, self.acc, size * 0.1),
                 self.text(self.pad + size * 0.55, y, t, size, self.soft, "start", 600, 'data-mark="illustrative"', 0.01))
        self.ends.append(t)
        return size * 1.75

    def slab(self, x: float, y: float, w: float, h: float, tone: str, depth: float, name: str) -> str:
        """A solid block with a lit top and a shaded side; (x, y, w, h): its front face."""
        front, top, side = {"acc": ((self.acc_l, self.acc), self.acc_l, self.acc_d),
                            "hi": ((mix(self.mid, "#FFFFFF", 0.5), mix(self.mid, "#FFFFFF", 0.14)), mix(self.mid, "#FFFFFF", 0.72),
                                   mix(self.mid, "#000000", 0.3)),
                            "mid": ((self.mid, mix(self.mid, "#000000", 0.38)), mix(self.mid, "#FFFFFF", 0.34),
                                    mix(self.mid, "#000000", 0.55))}[tone]
        g = self.grad(name, [(0, front[0], 1), (1, front[1], 1)])
        d = depth
        return (_poly([(x, y), (x + d, y - d * 0.6), (x + w + d, y - d * 0.6), (x + w, y)], top)
                + _poly([(x + w, y), (x + w + d, y - d * 0.6), (x + w + d, y + h - d * 0.6), (x + w, y + h)], side)
                + _rect(x, y, w, h, g) + _rect(x, y, w, max(2.0, 3 * self.u), "#FFFFFF", 0, 'fill-opacity="0.45"'))

    def on(self, tone: str) -> str:
        """The ink on a block's front face."""
        return self.on_acc if tone == "acc" else "#0B1118" if tone == "hi" else "#FFFFFF"

    def arrow(self, x0: float, y0: float, x1: float, y1: float, col: str, sw: float, at: tuple[float, float],
              both: bool = False) -> str:
        a = math.atan2(y1 - y0, x1 - x0)
        k = sw * 2.6

        def head(x: float, y: float, t: float) -> str:
            return (f"M{_n(x - k * math.cos(t - 0.62))} {_n(y - k * math.sin(t - 0.62))} L{_n(x)} {_n(y)} "
                    f"L{_n(x - k * math.cos(t + 0.62))} {_n(y - k * math.sin(t + 0.62))}")
        end = at[0] + (at[1] - at[0]) * 0.7
        s = _path(f"M{_n(x0)} {_n(y0)} L{_n(x1)} {_n(y1)}", col, sw, at=(at[0], end)) + _path(head(x1, y1, a), col, sw, at=(end, at[1]))
        return s + (_path(head(x0, y0, a + math.pi), col, sw, at=at) if both else "")

    def candle(self, x: float, bw: float, o: float, c: float, hi: float, lo: float, a: float, b: float) -> str:
        """``o``..``lo`` are heights in px; a rising candle is green, a falling one red."""
        rises = c < o
        edge = self.rise if rises else self.fall
        y, h = min(o, c), max(abs(o - c), bw * 0.12)
        fill = f"url(#{self.id}{'cu' if rises else 'cd'})"
        rim = f'stroke="{self.base}" stroke-width="{_n(3 * self.u)}" paint-order="stroke"'  # on a coloured zone the body keeps its edge
        return _pop(a, b, _rect(x - bw * 0.075, hi, bw * 0.15, lo - hi, edge, bw * 0.07, rim)
                    + _rect(x - bw / 2, y, bw, h, fill, bw * 0.1, rim)
                    + _rect(x - bw * 0.40, y + bw * 0.1, bw * 0.1, max(0.0, h - bw * 0.2), "#FFFFFF", bw * 0.05, 'fill-opacity="0.35"'),
                    axis="Y")

    def candle_paint(self) -> None:
        for name, c in (("cu", self.rise), ("cd", self.fall)):
            self.grad(name, [(0, mix(c, "#FFFFFF", 0.12), 1), (1, mix(c, "#000000", 0.06), 1)])

    def light(self) -> None:
        """A soft light that passes over the finished picture: it starts before the build-up ends and is gone at p = 1."""
        g = self.grad("lt", [(0, "#FFFFFF", 0.20 if self.dark else 0.42), (0.5, "#FFFFFF", 0.08), (1, "#FFFFFF", 0)], radial=True)
        span = "clamp(0,(var(--p,1) - 0.62)/0.38,1)"
        self.add(f'<ellipse cx="0" cy="{_n(self.h * 0.45)}" rx="{_n(self.w * 0.15)}" ry="{_n(self.h * 0.44)}" fill="{g}" data-light="1" style="'
                 f'opacity:calc(min(1,{span}*6,(1 - {span})*6));transform:translateX(calc({_n(self.w * 0.16)}px + {span}*{_n(self.w * 0.68)}px))"/>')

    def done(self) -> str:
        w, h = _n(self.w), _n(self.h)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
                f'data-diagram="{self.kind}"><defs>{"".join(self.defs)}</defs>{"".join(self.out)}</svg>')


# ---- trading -----------------------------------------------------------------------------------------------------
# an invented path as shares of the price range: (open, close, high, low). It falls to a last low, turns, rises through
# the entry and comes back: the stop-loss lies just below that low, where the idea of the trade would be wrong
_PATH = ((.66, .56, .70, .52), (.56, .43, .59, .39), (.43, .32, .46, .25), (.32, .46, .49, .30), (.46, .62, .65, .44),
         (.62, .73, .77, .59), (.73, .68, .80, .64), (.68, .80, .86, .65), (.80, .60, .83, .56), (.60, .39, .63, .35), (.39, .18, .42, .15))
_LOW, _BEFORE = 2, 5  # the candle with the last low; candles before the entry


def _ring(s: _Stage, x: float, y: float, r: float, a: float) -> str:
    return _pop(a, a + 0.06, _circ(x, y, r, s.base, 'fill-opacity="0.35"') + _circ(x, y, r, "none", f'stroke="{s.ink}" stroke-width="{_n(5 * s.u)}"'))


# the price after the entry, as shares of the way across and of the planned loss (minus: above the entry), up to the stop-loss;
# and where it would have gone on to without one
_FALL = ((0, 0), (.14, -.42), (.27, -.10), (.41, -.62), (.56, .04), (.68, -.12), (.83, .58), (1, 1))
_ON = ((0, 1), (.30, 1.34), (.48, 1.22), (.76, 1.72), (1, 1.95))


def _stop_order(s: _Stage) -> None:
    """The other side of the same picture: what the order does. The price reaches the level, the trade is closed there and
    the loss ends; the broken line shows where it would have gone on."""
    keep, u = s.mark(), s.u
    size = s.L * (1.0 if s.thumb else 1.12)
    names = [s.word("entry"), s.word("stop"), s.word("without")]
    gutter = min(s.w * 0.36, max(*(s.tag_w(t, size) for t in names[:2]), text_width(max(names[2].split(), key=len), size) + 12 * u) + 18 * u)
    top, bot = 10 * u, s.h - 12 * u
    ye = top + (bot - top) * 0.30
    ys = min(ye + (bot - top) * 0.36, s.h - size * 3.45)  # below it: its name plate and two lines of words
    if ys - ye < size * 1.75:
        raise DiagramError("the box is too low: the lines would touch")
    x0, end = s.pad, s.w - 8 * u
    xc = x0 + (end - gutter - x0) * 0.70  # the moment the order closes the trade
    s.backdrop(grid=5, y0=top + 20 * u, y1=s.h - keep)

    def at(p: tuple[float, float], a: float, b: float) -> tuple[float, float]:
        return a + p[0] * (b - a), ye + p[1] * ((ys - ye) if p[1] > 0 else min(ys - ye, (ye - top - 8 * u) / 0.62))

    zone = s.grad("zn", [(0, s.acc, 0.08), (1, s.acc, 0.58 if s.dark else 0.42)])
    fall = (0.24, 0.62)
    s.add(s.wipe("zw", x0, ye, xc - x0, ys - ye, *fall, _rect(x0, ye, xc - x0, ys - ye, zone), even=True))
    s.add(_path(f"M{_n(x0)} {_n(ye)} H{_n(end)}", s.ink, 6 * u, at=(0.02, 0.12)), _path(f"M{_n(x0)} {_n(ys)} H{_n(end)}", s.acc, 10 * u, at=(0.10, 0.22)))
    s.add(_up(0.06, 0.14, s.tag(s.w - 4 * u, ye, names[0], size, room=gutter - 6 * u)),
          _up(0.16, 0.24, s.tag(s.w - 4 * u, ys, names[1], size, accent=True, room=gutter - 6 * u)))
    xw = end - gutter + 4 * u
    on = _path(_smooth([at(p, xc, xw) for p in _ON]), s.warn, 8 * u, extra=f'stroke-dasharray="{_n(6 * u)} {_n(20 * u)}"')
    s.add(s.wipe("on", xc, ys, xw - xc + 10 * u, s.h - ys, 0.74, 0.92, on))
    price = _smooth([at(p, x0, xc) for p in _FALL])
    s.add(_drawn(price, s.ink, 12 * u, fall), _lead(price, s.ink, 20 * u, fall, s.glow(0, 0, 58 * u, 58 * u, s.acc_l, 0.6)))
    r = 24 * u
    s.add(_breathe(_pop(0.60, 0.68, s.glow(xc, ys, r * 3.4, r * 3.4, s.acc_l, 0.7) + _circ(xc, ys, r, s.base) + _circ(xc, ys, r * 0.6, s.acc)
                        + _circ(xc, ys, r, "none", f'stroke="{s.ink}" stroke-width="{_n(6 * u)}"')), 0.10))
    s.add(_fade(0.64, 0.72, s.tag(xc - r * 0.4, ys + r + size * 0.98, s.word("closed"), size, room=xc - x0 - r)))
    s.add(_fade(0.84, 0.92, s.label(xw + 22 * u, min(max(ys + (bot - ys) * 0.62, ys + size * 2.25), s.h - size * 1.2), names[2], gutter - 26 * u, size, s.warn_ink, "start", 2)))


def _candles_stop(s: _Stage) -> None:
    if s.p.get("side") == "order":
        return _stop_order(s)
    keep = s.mark()
    top, bot = 10 * s.u, s.h - keep
    entry, stop, low_at, lo, hi = 0.62, 0.17, _PATH[_LOW][3], 0.09, 0.88

    def Y(v: float) -> float:
        return bot - (v - lo) / (hi - lo) * (bot - top)

    s.backdrop(grid=6, y0=top + 20 * s.u, y1=bot - 10 * s.u)
    s.candle_paint()
    size = s.L * 1.12
    amount = s.p.get("amount")
    zone_word = s.word("zone_of", m=_num(_figure(s.p, "amount"))) if amount and not s.p.get("zone") else s.word("zone")
    words = [s.word("entry"), s.word("stop")]
    gutter = min(s.w * (0.38 if s.thumb else 0.31), max(max(s.tag_w(t, size) for t in words),
                                                        text_width(max(zone_word.split(), key=len), size) + 60 * s.u) + 18 * s.u)
    path, first = _PATH, _BEFORE
    step = (s.w - gutter - s.pad) / len(path)
    bw = min(step * 0.72, 84 * s.u)
    xs = [s.pad + step * (i + 0.5) for i in range(len(path))]
    x0 = xs[first] - step * 0.5
    ye, ys = Y(entry), Y(stop)
    if ys - ye < size * 1.85:
        raise DiagramError("the box is too low: the entry and the stop-loss would touch")
    zone = s.grad("zn", [(0, s.acc, 0.05), (0.5, s.acc, 0.20), (1, s.acc, 0.66 if s.dark else 0.5)])
    s.add(s.wipe("zw", x0, ye, s.w - x0, ys - ye, 0.42, 0.56, _rect(x0, ye, s.w - x0, ys - ye, zone)))
    s.add(s.wipe("zs", x0, ys - 26 * s.u, s.w - x0, 60 * s.u, 0.32, 0.44,
                 _rect(x0, ys - 22 * s.u, s.w - x0, 44 * s.u, s.grad("sg", [(0, s.acc, 0), (0.5, s.acc, 0.5), (1, s.acc, 0)]))))
    # the plan stands before the market moves: lines first, the later candles after them
    for i, (o, c, h, low) in enumerate(path):
        a = 0.02 + i * 0.035 if i < first else 0.50 + (i - first) * 0.068
        body = s.candle(xs[i], bw, Y(o), Y(c), Y(h), Y(low), a, a + 0.08)
        s.add(_breathe(body, 0.035, "Y") if i == len(path) - 1 else body)
    # what the level rests on: the last low before the entry, and the stop-loss a little below it
    xl, yl, r = xs[_LOW], Y(low_at), min(bw * 0.30, 22 * s.u)
    s.add(_fade(0.20, 0.27, _path(f"M{_n(xl + r)} {_n(yl)} H{_n(x0 + step * 2.2)}", s.ink, 4 * s.u, extra=f'stroke-dasharray="{_n(12 * s.u)} {_n(13 * s.u)}"')),
          _ring(s, xl, yl, r, 0.17))
    room = xl - r - 14 * s.u - s.pad
    told, px = s.fit(s.word("last_low"), room, size, 2)
    if px >= LABEL_MIN * s.u * (1.15 if s.thumb else 1):
        s.add(_up(0.18, 0.26, s.label(xl - r - 14 * s.u, yl, s.word("last_low"), room, min(size, px), s.ink, "end", 2)))
    s.add(_path(f"M{_n(x0)} {_n(ye)} H{_n(s.w - 8 * s.u)}", s.ink, 6 * s.u, at=(0.24, 0.33)),
          _path(f"M{_n(xl - step * 0.4)} {_n(ys)} H{_n(s.w - 8 * s.u)}", s.acc, 10 * s.u, at=(0.31, 0.43)))
    s.add(_up(0.27, 0.35, s.tag(s.w - 4 * s.u, ye, words[0], size, room=gutter - 6 * s.u)),
          _up(0.38, 0.46, s.tag(s.w - 4 * s.u, ys, words[1], size, accent=True, room=gutter - 6 * s.u)))
    xa = s.w - gutter + 26 * s.u
    told, px = s.fit(zone_word, s.w - xa - 34 * s.u, size, 2)
    if not s.thumb and ys - ye >= size * 1.62 + px * (1.16 * len(told) + 0.5):  # the words stand clear of both name plates
        s.add(s.arrow(xa, ye + size, xa, ys - size, s.ink, 6 * s.u, (0.52, 0.64)))
        s.add(_fade(0.58, 0.66, s.label(xa + 26 * s.u, (ye + ys) / 2, zone_word, s.w - xa - 34 * s.u, size, s.ink,
                                        "start", 2)))
    ex, r = xs[-1], bw * 0.42
    s.add(_breathe(_pop(0.91, 0.98, s.glow(ex, ys, r * 3.6, r * 3.6, s.acc_l, 0.7) + _circ(ex, ys, r, s.base) + _circ(ex, ys, r * 0.62, s.acc)
               + _circ(ex, ys, r, "none", f'stroke="{s.ink}" stroke-width="{_n(5 * s.u)}"')), 0.12))


# open, close, high, low of each candle, in planned losses below the entry (minus: above it)
_SLIDE = ((.80, .42, .30, .92), (.42, .0, -.06, .52), (.0, -.20, -.28, .08), (-.20, .34, -.24, .42), (.34, .16, .08, .44), (.16, .78, .10, .86),
          (.78, 1.22, .70, 1.32), (1.22, 1.06, .98, 1.34), (1.06, 1.86, 1.0, 2.0))


def _stop_moved(s: _Stage) -> None:
    vol, near, far = _figure(s.p, "size"), _figure(s.p, "first_distance"), _figure(s.p, "moved_distance")
    if near >= far:
        raise DiagramError("a moved stop lies farther away than the first one")
    first, larger = round(vol * near, 6), round(vol * far, 6)
    if not (_round_number(first) and _round_number(larger)):
        raise DiagramError("the loss does not come out in a round number")
    keep = s.mark()
    u, size = s.u, s.L * (0.92 if s.thumb and not s.band else 1.12)
    same = s.word("same_size", m=_num(vol))
    if s.band or s.thumb:
        s.add(_fade(0.80, 0.9, s.label(s.w - s.pad, s.h - keep * 0.44, same, s.w * 0.56, min(size * 0.9, keep * 0.68), s.soft, "end")))
    else:
        s.add(_fade(0.80, 0.9, s.label(s.w - s.pad, s.h - size * 0.72, same, s.w * 0.6, size, s.soft, "end")))
        keep = max(keep, size * 1.7)
    top, bot = (size * 0.5 if s.band else s.h * 0.13), s.h - keep - size * 0.9
    ye, yb = max(top, size * 0.9), bot
    ya = ye + (yb - ye) * near / far
    if ya - ye < size * 1.75:
        raise DiagramError("the box is too low: the lines would touch")
    s.backdrop(grid=5, y0=max(8 * u, ye - (ya - ye) * 0.5), y1=min(s.h - keep, yb + 30 * u))
    s.candle_paint()
    left = s.w * (0.50 if s.wide else 0.47)
    step = (left - s.pad) / len(_SLIDE)
    bw = min(step * 0.72, 84 * u)
    x0 = s.pad + step * 2
    end = s.w - 6 * u
    z1 = s.grad("z1", [(0, s.acc, 0.10), (1, s.acc, 0.50)])
    z2 = s.grad("z2", [(0, s.warn, 0.30), (1, s.warn, 0.72)])
    # the first plan is there from early on; the added loss grows under it as the line slides down
    s.add(s.wipe("w1", x0, ye, end - x0, ya - ye, 0.16, 0.30, _rect(x0, ye, end - x0, ya - ye, z1)))
    c = s.clip("w2", f'<rect x="{_n(x0)}" y="{_n(ya)}" width="{_n(end - x0)}" height="{_n(yb - ya)}" style="height:calc({_ease(0.46, 0.64)}*{_n(yb - ya)}px)"/>')
    s.add(f"<g {c}>{_rect(x0, ya, end - x0, yb - ya, z2)}</g>")

    def Y(v: float) -> float:
        if v < 0:
            return ye + v * min(ya - ye, (ye - 8 * u) / 0.30)
        return ye + v * (ya - ye) if v <= 1 else ya + (v - 1) * (yb - ya)

    for i, (o, cl, h, low) in enumerate(_SLIDE):
        a = 0.02 + i * 0.03 if i < 2 else 0.24 + (i - 2) * 0.05 if i < 6 else 0.64 + (i - 6) * 0.07
        body = s.candle(s.pad + step * (i + 0.5), bw, Y(o), Y(cl), Y(h), Y(low), a, a + 0.08)
        s.add(_breathe(body, 0.035, "Y") if i == len(_SLIDE) - 1 else body)
    s.add(_path(f"M{_n(x0)} {_n(ye)} H{_n(end)}", s.ink, 6 * u, at=(0.04, 0.14)))
    s.add(_path(f"M{_n(s.pad)} {_n(ya)} H{_n(end)}", s.acc, 8 * u, at=(0.12, 0.22)))
    # the first stop rests on the last low before the entry
    xl, yl, r = s.pad + step * 0.5, Y(_SLIDE[0][3]), min(bw * 0.28, 20 * u)
    s.add(_ring(s, xl, yl, r, 0.13))
    told, px = s.fit(s.word("last_low"), x0 - s.pad - 8 * u, size, 2)
    if px >= LABEL_MIN * u and not s.band:
        s.add(_up(0.16, 0.24, s.label(s.pad, ya + 22 * u + px * 1.16 * len(told) / 2, s.word("last_low"), x0 - s.pad - 8 * u, px, s.ink, "start", 2)))
    s.add(_fade(0.44, 0.46, _slide(0.46, 0.64, _path(f"M{_n(x0)} {_n(yb)} H{_n(end)}", s.warn, 11 * u), dy=ya - yb)))
    room = s.w * 0.36
    s.add(_up(0.06, 0.14, s.tag(end, ye, s.word("entry"), size, room=room)), _up(0.16, 0.24, s.tag(end, ya, s.word("first_stop"), size, accent=True, room=room)))
    # its name comes once the line has left the first stop's name behind: the two never lie on each other
    clear = 0.46 + 0.18 * (1 - (1 - min(0.96, size * 1.80 / (yb - ya))) ** (1 / 3))
    s.add(_fade(clear, clear + 0.05, _slide(0.46, 0.64, s.tag(end, yb, s.word("moved_stop"), size, warn=True, room=room), dy=ya - yb)))
    # what stands to be lost, measured from the entry both times
    x1, x2 = left + 26 * u, left + 26 * u + (36 if s.band else 48) * u
    s.add(s.arrow(x1, ye + 16 * u, x1, ya - 14 * u, s.acc, 8 * u, (0.24, 0.36)))
    # the total starts at the entry: a cap on the entry line, one arrow through both zones
    s.add(_path(f"M{_n(x2 - 15 * u)} {_n(ye + 10 * u)} H{_n(x2 + 15 * u)}", s.warn, 10 * u, at=(0.58, 0.62)),
          s.arrow(x2, ye + 10 * u, x2, yb - 16 * u, s.warn, 11 * u, (0.60, 0.74)))
    tx = x2 + 32 * u
    told = [s.word("planned", m=_num(first)), s.word("total", m=_num(larger))]
    fs = s.same(told, end - tx - 6 * u, min(ya - ye - size * 1.75, (yb - ya) - size * 1.75, 120 * u) * 0.94, 1)
    for t, y0, y1, a in ((told[0], ye, ya, 0.28), (told[1], ya, yb, 0.66)):
        s.add(_fade(a, a + 0.12, s.label(tx, (y0 + y1) / 2, t, end - tx, fs, s.ink, "start", weight=800)))  # on its place at once: the stop's name is on its way here


def _stop_distance(s: _Stage) -> None:
    limit, near, far = _figure(s.p, "limit"), _figure(s.p, "tight_distance"), _figure(s.p, "wide_distance")
    if near >= far:
        raise DiagramError("the tight stop must be nearer than the wide stop")
    big, small = _quotient(limit, near, "trade size with the tight stop"), _quotient(limit, far, "trade size with the wide stop")
    keep = s.mark()
    s.backdrop()
    size, u = s.L * 1.08, s.u
    y0 = size * 1.0  # the entry line
    beside = s.band or s.thumb  # the words stand in the free place under the tight stop
    foot = size * (0.35 if beside else 2.2 if s.wide else 3.9)
    tag_h = size * 1.62
    room_h = s.h - keep - foot - y0 - tag_h * 0.75
    gap = 36 * u
    half = (s.w - gap) / 2
    dim = size * 2.75  # the place of the distance arrow
    room_w = half - dim - 30 * u
    # width = trade size, height = distance: equal areas are the equal loss
    kw, kh = room_w / big, room_h / far
    for i, (dist, vol, name, tone, a) in enumerate(((near, big, s.word("tight"), "hi", 0.02), (far, small, s.word("wide"), "acc", 0.35))):
        cx = i * (half + gap)
        bw, bh = vol * kw, dist * kh
        bx = cx + dim
        ys = y0 + bh
        s.add(_fade(a + 0.04, a + 0.16, s.glow(bx + bw / 2, y0 + bh / 2, bw * 0.9, bh * 0.75, s.acc if i else s.mid, 0.4)))
        s.add(_pop(a, a + 0.14, s.slab(bx, y0, bw, bh, tone, 16 * u, f"s{i}"), "50% 0%", "Y"))
        s.add(s.arrow(cx + dim * 0.80, y0 + 10 * u, cx + dim * 0.80, ys - 12 * u, s.ink, 6 * u, (a + 0.12, a + 0.22), both=True))
        per, ps = s.fit(s.word("per_unit"), dim * 0.62, size * 0.8, 2)
        tells = bh > size * 4.4 and ps >= LABEL_MIN * u  # what the distance is counted in, where it has room
        s.add(s.count(cx + dim * 0.62, y0 + bh / 2 - (size * 0.9 if tells else 0), dist, size * 1.15, s.ink, a + 0.13, a + 0.24, "end"))
        if tells:
            s.add(_fade(a + 0.16, a + 0.26, s.label(cx + dim * 0.62, y0 + bh / 2 + size * 0.75, s.word("per_unit"), dim * 0.62, ps, s.soft, "end", 2)))
        lines = _path(f"M{_n(cx)} {_n(ys)} H{_n(cx + half)}", s.acc, 9 * u, at=(a + 0.08, a + 0.18))
        s.add(lines)
        inside = bw - 24 * u
        us = max(LABEL_MIN * u, size * 0.92)
        uw = text_width(s.word("units"), us)
        name_in = bh > size * 3.4 and uw <= inside  # the unit under its number
        flat = not name_in and bw > size * 6  # a low block: number and unit side by side
        if flat:
            fs = min(bh * 0.62, size * 2)
            nw, tw = text_width(_num(vol), fs), min(text_width(s.word("units"), size), inside - text_width(_num(vol), fs) - 24 * u)
            left = bx + (bw - nw - tw - 24 * u) / 2
            s.add(s.count(left, y0 + bh / 2, vol, fs, s.on(tone), a + 0.16, a + 0.28, "start"),
                  _fade(a + 0.2, a + 0.28, s.label(left + nw + 24 * u, y0 + bh / 2, s.word("units"), tw + 2, size, s.on(tone), "start")))
        fs = min((bh - size * 1.5) * 0.62 if name_in else bh * 0.6, inside / max(1.1, len(_num(vol)) * 0.66), size * 3.2)
        ty = y0 + bh / 2 - (size * 0.62 if name_in else 0)
        if not flat:
            s.add(s.count(bx + bw / 2, ty, vol, fs, s.on(tone), a + 0.16, a + 0.28))
        if name_in and not flat:
            s.add(_fade(a + 0.2, a + 0.28, s.label(bx + bw / 2, ty + fs * 0.5 + size * 0.78, s.word("units"), inside, us, s.on(tone))))
        s.add(_up(a + 0.16, a + 0.24, s.tag(cx + half * 0.5, ys + tag_h * 0.62, name, size, accent=True,
                                            anchor="middle", room=half)))
    s.add(_path(f"M{_n(s.pad)} {_n(y0)} H{_n(s.w - s.pad)}", s.ink, 6 * u, at=(0.0, 0.12)))
    if not s.thumb:
        s.add(_up(0.04, 0.12, s.tag(s.w - 4 * u, y0, s.word("entry"), max(LABEL_MIN * u, size * 0.92), room=half)))
    yb = s.h - keep - size * (0.45 if s.wide else 2.05)
    if beside:
        y1 = y0 + near * kh + tag_h * 1.2
        s.add(_up(0.64, 0.76, s.label(half / 2, (y1 + s.h - keep) / 2, s.word("same_loss", m=_num(limit)), half * 0.94, size * 1.45, s.acc_ink, lines=1 if s.band else 2)))
        return
    s.add(_up(0.65, 0.77, s.label(s.w / 2, yb, s.word("same_loss", m=_num(limit)), s.w * 0.4 if s.wide else s.w - 40 * u, size * 1.22, s.acc_ink)))
    for i, (dist, vol, a) in enumerate(((near, big, 0.79), (far, small, 0.89))):
        t = f"{_num(dist)} × {_num(vol)} = {_num(limit)}"
        s.add(_up(a, a + 0.08, s.label(s.w * (0.15 + 0.70 * i), yb, t, s.w * 0.28, size * 1.1, s.ink) if s.wide
                  else s.label(i * (half + gap) + half / 2, yb + size * 1.5, t, half, size * 1.1, s.ink)))


def _position_size(s: _Stage) -> None:
    limit, dist = _figure(s.p, "limit"), _figure(s.p, "distance")
    size_v = _quotient(limit, dist, "trade size")
    if isinstance(s.p.get("size"), (int, float)) and abs(s.p["size"] - size_v) > 1e-9:
        raise DiagramError(f"{_num(limit)} / {_num(dist)} is {_num(size_v)}, not {_num(s.p['size'])}")
    keep = s.mark()
    s.backdrop()
    u, L = s.u, s.L * 1.12
    parts = int(size_v) if size_v == int(size_v) and 2 <= size_v <= 10 else 1
    names = (s.word("limit"), s.word("distance"), s.word("size"))
    units = (s.word("limit_unit"), s.word("distance_unit"), s.word("units"))
    rows = ((limit, names[0], "mid", 0.02), (dist, names[1], "hi", 0.32), (size_v, names[2], "acc", 0.48))
    H = s.h - keep
    whole = s.p.get("position")
    if whole and not s.thumb and not s.band:  # the same trade as the position shown before: so many units of so much each
        each = _quotient(_figure(s.p, "position"), size_v, "price of one unit")
        tie = s.word("unit_value", n=_num(size_v), v=_num(each), m=_num(whole))
        s.add(_up(0.88, 0.95, s.label(s.w / 2, H - L * 0.62, tie, s.w - 2 * s.pad, L * 1.02, s.acc_ink)))
        H -= L * 1.55

    def bar(k: int, x: float, y: float, w: float, h: float, a: float, tone: str) -> str:
        d, g = 14 * u, 12 * u
        cell = (w - d - g * (parts - 1)) / parts
        got = ""
        for j in range(parts):
            cx = x + j * (cell + g)
            if k == 1 and j:
                got += _fade(a + 0.03 * j, a + 0.03 * j + 0.06, _rect(cx, y, cell, h, "none", 6 * u, f'stroke="{s.line}" stroke-width="{_n(3 * u)}" '
                                                f'stroke-dasharray="{_n(12 * u)} {_n(10 * u)}"'))
                continue
            at = a + 0.05 + (0.14 * j / parts if k == 0 else 0.30 * j / parts if k == 2 else 0)
            got += _pop(at, at + 0.09, s.slab(cx, y, cell, h, tone, d, f"p{k}{j}"), "50% 100%", "Y")
        return got

    def told(k: int, a: float) -> tuple[float, float]:  # the result is named when its units have been counted out
        return (a + 0.04, a + 0.2 + 0.08 * k) if k < 2 else (a + 0.32, a + 0.42)

    if s.wide:
        opw = (58 if s.w < 1100 * u else 96) * u
        col = (s.w - 2 * opw - 2 * s.pad) / 3
        fs = min(H * 0.42, col / (max(len(_num(v)) for v, *_ in rows) * 0.76))
        bh = min(H * 0.20, 170 * u)
        y1 = H - bh - 12 * u
        yl = L * 0.7
        L = s.same([n for _, n, *_ in rows], col, L, 1)
        us = max(LABEL_MIN * u, L * 0.78)
        us = s.same(list(units), col, us, 2)
        yh = yl + L * 0.62  # the unit stands under the name
        yb = yh + us * 1.16 * max(len(s.fit(t, col, us, 2)[0]) for t in units) + us * 0.2
        yn = (yb + y1 - 10 * u) / 2
        fs = min(fs, (y1 - 10 * u - yb) * (0.80 if s.band else 0.98))
        for k, (v, name, tone, a) in enumerate(rows):
            x = s.pad + k * (col + opw)
            c = s.acc_ink if k == 2 else s.ink
            if k == 2:
                s.add(_fade(0.6, 0.75, s.glow(x + col / 2, yn, col * 0.6, H * 0.42, s.acc, 0.42)))
            s.add(_up(a, a + 0.08, s.label(x + col / 2, yl, name, col, L, s.ink if k < 2 else c)),
                  _up(a + 0.03, a + 0.11, s.label(x + col / 2, (yh + yb) / 2, units[k], col, us, s.soft, lines=2, weight=600)),
                  s.count(x + col / 2, yn, v, fs, c, *told(k, a)), bar(k, x, y1, col, bh, a, tone))
            if k:
                s.add(_pop(a, a + 0.06, s.text(x - opw / 2, yn, "÷=" [k - 1], fs * 0.62, s.soft, weight=600)))
        return
    rh = H / 3
    nl, us = min(L * (1.05 if s.thumb else 1.2), rh * 0.22), max(LABEL_MIN * u, min(L * 0.8, rh * 0.15))
    for k, (v, name, tone, a) in enumerate(rows):
        y = k * rh
        fs = min(rh * 0.54, 230 * u)
        ty = y + fs * 0.66
        c = s.acc_ink if k == 2 else s.ink
        x = s.pad
        if k == 2:
            s.add(_fade(0.6, 0.75, s.glow(s.w * 0.72, ty + rh * 0.1, s.w * 0.5, rh * 0.72, s.acc, 0.42)))
        if k:
            s.add(_pop(a, a + 0.06, s.text(x + fs * 0.26, ty, "÷="[k - 1], fs * 0.72, s.soft, weight=600)))
            x += fs * 0.66
        nw = text_width(_num(v), fs)
        s.add(_up(a, a + 0.08, s.label(x, ty - us * 0.68, name, s.w - x - nw - 30 * u, nl, s.ink if k < 2 else c, "start")),
              _up(a + 0.03, a + 0.11, s.label(x, ty + nl * 0.68, units[k], s.w - x - nw - 30 * u, us, s.soft, "start", weight=600)),
              s.count(s.w - s.pad, ty, v, fs, c, *told(k, a), "end"))
        by = ty + fs * 0.355 + 28 * u
        s.add(bar(k, s.pad, by, s.w - 2 * s.pad, y + rh - by - 22 * u, a, tone))


def _risk_budget(s: _Stage) -> None:
    risk, balance = _figure(s.p, "risk_percent"), _figure(s.p, "balance")
    if risk != int(risk) or risk > 20:
        raise DiagramError("risk_percent is a whole number from 1 to 20")
    n = int(risk)
    said = s.word("example") + f"{n}%"  # one unit: a bare "2%" would read as advice
    part = s.word("at_risk", m=s.word("of", a=_num(round(balance * risk / 100, 2)), b=_num(balance)))
    keep = s.mark()
    s.backdrop()
    u, L = s.u, s.L * 1.12
    H = s.h - keep
    beside = s.wide and s.w > 2.6 * s.h  # the words stand beside the parts; in a lower box under them, over its whole width
    if beside:
        cols, rows, gx, gy = 10, 10, 0.0, L * 1.5
        gw, gh = s.w * 0.46, H - gy - 4 * u
    else:
        cols, rows = (20, 5) if s.wide else (10, 10)
        gx, gy = 0.0, L * 1.5
        # the words take what they need, the hundred parts the rest; in a low box all words stand in one row
        said_px = s.fit(said, s.w * (0.38 if s.wide else 0.74), min(170 * u, H * 0.17) if s.wide else 170 * u, 1)[1]
        while s.wide and said_px > LABEL_MIN * u and s.w - 2 * s.pad - text_width(said, said_px) - 36 * u < text_width(part, LABEL_MIN * u):
            said_px = max(LABEL_MIN * u, said_px * 0.95)  # the sum beside it stays readable on a phone
        gw, gh = s.w, H - gy - (said_px * 1.25 + 40 * u if s.wide else max(L * 2.6, said_px * 1.25 + L * 1.75) + 16 * u)
    g = 10 * u
    cw, ch = (gw - 2 * s.pad - g * (cols - 1)) / cols, (gh - g * (rows - 1)) / rows
    s.add(_up(0.0, 0.08, s.label(s.pad, L * 0.62, s.word("account", m=_num(balance)), gw - 2 * s.pad, L, s.ink, "start")))
    cool = s.grad("cl", [(0, mix(s.mid, "#FFFFFF", 0.12), 1), (1, s.low, 1)], box=(0, gy, gw, gy + gh))
    hot = s.grad("ht", [(0, s.acc_l, 1), (1, s.acc, 1)])
    lit = {(rows - 1 - k // cols, cols - 1 - k % cols) for k in range(n)}
    pts: list[tuple[float, float]] = []
    for r in range(rows):
        row, after = "", ""
        for c in range(cols):
            x, y = s.pad + c * (cw + g), gy + r * (ch + g)
            if (r, c) in lit:
                pts.append((x + cw / 2, y + ch / 2))
            else:
                row += _rect(x, y, cw, ch, cool, 9 * u)
        a = 0.02 + r * 0.45 / rows
        s.add(_up(a, a + 0.1, row + after, 30 * u))
    pts.sort()
    for k, (x, y) in enumerate(pts):
        a = 0.52 + 0.12 * k / max(1, n - 1) if n > 1 else 0.55
        s.add(_rect(x - cw / 2, y - ch / 2, cw, ch, "none", 9 * u, f'stroke="{s.acc}" stroke-width="{_n(4 * u)}" stroke-opacity="0.5"'),
              _pop(a, a + 0.12, s.glow(x, y, cw * 1.5, ch * 1.5, s.acc, 0.6) + _rect(x - cw / 2 - 3 * u, y - ch / 2 - 3 * u, cw + 6 * u, ch + 6 * u, hot, 10 * u)))
    mx = sum(x for x, _ in pts) / len(pts)
    if beside:
        x0 = gw + 54 * u
        fs = s.fit(said, s.w - x0 - 4 * u, H * 0.3, 1)[1]
        got, px = s.fit(part, s.w - x0, L * 1.2, 2)
        tall = fs * 1.3 + px * 1.2 * len(got) + L * 0.3
        yn = max(fs * 0.7, (H - tall) * 0.42 + fs * 0.5)
        yt = yn + fs * 0.7 + L * 0.3 + px * 0.6 * len(got)
        s.add(_fade(0.6, 0.72, s.glow((x0 + s.w) / 2, yn, (s.w - x0) * 0.6, H * 0.4, s.acc, 0.3)),
              _up(0.70, 0.80, s.label(x0, yn, said, s.w - x0, fs, s.acc_ink, "start", weight=800)),
              _up(0.84, 0.93, s.label(x0, yt, part, s.w - x0, px, s.ink, "start", 2)))
        yl, ya = pts[-1][1], yt + px * 0.6 * len(got) + 24 * u
        if yl - ya > 30 * u:
            s.add(_path(f"M{_n(max(x for x, _ in pts) + cw * 0.7)} {_n(yl)} H{_n(x0 + 70 * u)} V{_n(ya)}", s.acc, 7 * u, at=(0.65, 0.73)),
                  _fade(0.71, 0.75, _circ(x0 + 70 * u, ya, 11 * u, s.acc)))
    elif s.wide:
        yn, x0 = H - said_px * 0.62, s.pad + text_width(said, said_px) + 36 * u
        px = max(s.fit(part, s.w - s.pad - x0, L * 1.1, 1)[1], LABEL_MIN * u if text_width(part, LABEL_MIN * u) <= s.w - s.pad - x0 else 0)
        s.add(_path(f"M{_n(mx)} {_n(gy + gh + 10 * u)} V{_n(yn - max(px, said_px * 0.6) * 0.62)}", s.acc, 7 * u, at=(0.65, 0.73)),
              _up(0.70, 0.80, s.label(s.pad, yn, said, s.w * 0.4, said_px, s.acc_ink, "start", weight=800)),
              _up(0.84, 0.93, s.label(s.w - s.pad, yn, part, s.w - s.pad - x0, px, s.ink, "end")))
    else:
        y1 = gy + gh
        room = mx - 60 * u - s.pad
        px = s.fit(part, s.w - 2 * s.pad, L * 1.1, 1)[1]
        fs = s.fit(said, room, min((H - y1 - px * 1.35 - 20 * u) / 1.12, 190 * u), 1)[1]
        yt = H - px * 0.72
        yn = (y1 + 20 * u + yt - px * 0.7) / 2
        xt = s.pad + text_width(said, fs) + 26 * u
        s.add(_path(f"M{_n(mx)} {_n(y1 + 12 * u)} V{_n(yn)} H{_n(min(mx - 24 * u, xt))}", s.acc, 7 * u, at=(0.65, 0.73)),
              _fade(0.71, 0.75, _circ(min(mx - 24 * u, xt), yn, 11 * u, s.acc)),
              _up(0.70, 0.80, s.label(s.pad, yn, said, room, fs, s.acc_ink, "start", weight=800)),
              _up(0.84, 0.93, s.label(s.pad, yt, part, s.w - 2 * s.pad, px, s.ink, "start")))


def _leverage(s: _Stage) -> None:
    dep, times, move = _figure(s.p, "deposit"), _figure(s.p, "times"), _figure(s.p, "move_percent")
    if times < 2 or times > 50:
        raise DiagramError("times is a number from 2 to 50")
    pos = dep * times
    small, large = round(dep * move / 100, 6), round(pos * move / 100, 6)
    share = round(large / dep * 100, 6)
    if abs(share - move * times) > 1e-9 or not all(_round_number(v) for v in (small, large, share)):
        raise DiagramError("the move does not come out in round numbers")
    keep = s.mark()
    s.backdrop()
    u, L = s.u, s.L * 1.12
    H = s.h - keep
    d = 20 * u
    # upper (or left) part: two blocks whose front areas stand in the true ratio
    beside = not s.thumb and halves(s.kind, s.w, s.h, s.u)  # a wide place: the blocks left, the small move right
    alone = s.thumb or (s.h < 0.8 * s.w and not beside)  # a low picture says one thing: how much larger the position is
    aw, ah = s.w * (0.48 if beside else 1.0), H * (1.0 if alone or beside else 0.56)
    foot = L * 1.55
    side = min((ah - foot - d), (aw - 80 * u) / (1 + 1 / math.sqrt(times)) * 0.92) if not s.wide else ah - foot - d
    sw = side
    if not s.wide and side < aw * 0.62:  # a low place: the big block may be wider than high, the area stays true
        sw = min(aw * 0.62, side * 1.35)
    if s.wide:
        sw = min(aw * 0.60, side * 2.1)
    area = sw * side / times
    ds = math.sqrt(area)
    ground = ah - foot
    room = aw - sw - d
    dx = max(s.pad, (room - ds) / 2 - 10 * u)
    px = aw - sw - d - s.pad
    fs = min(side * (0.34 if alone else 0.40), sw * 0.88 / (len(_num(pos)) * 0.6))
    s.add(_fade(0.2, 0.36, s.glow(px + sw / 2, ground - side / 2, sw * 0.75, side * 0.7, s.acc, 0.34)),
          _pop(0.02, 0.12, s.slab(dx, ground - ds, ds, ds, "hi", d * 0.7, "dp"), "50% 100%"),
          _pop(0.16, 0.46, f'<g data-block="ps">{s.slab(px, ground - side, sw, side, "acc", d, "ps")}</g>'
               + s.count(px + sw / 2, ground - side * 0.60, pos, fs, s.on("acc"), 0.16, 0.46, block="ps", even=True), "0% 100%", area=True))
    s.add(_up(0.06, 0.14, s.label(dx + ds / 2, ground + L * 0.85, s.word("deposit"), max(room - 6 * u, ds), L, s.ink)),
          s.count(dx + ds / 2, ground - ds - d - L * 0.75, dep, L * 1.35, s.ink, 0.06, 0.14))
    s.add(_up(0.26, 0.36, s.label(px + sw / 2, ground + L * 0.85, s.word("position"), sw, L, s.ink)))
    s.add(_pop(0.46, 0.54, s.text(px + sw / 2, ground - side * 0.60 + fs * 0.66 + min(L, side * (0.095 if alone else 0.12)), f"× {_num(times)}",
                                  min(L * 1.5, side * (0.15 if alone else 0.17)), s.on("acc"))))
    s.ends.append(f"× {_num(times)}")
    if alone:  # the small move on both: what it does to the deposit and to the position
        lx, size = s.pad, max(LABEL_MIN * u, min(L, side * 0.13))
        room = px - lx - 12 * u
        y = ground - ds - d - L * 2.0
        both = y - size * 2.6 > size * 0.6 and s.fit(s.word("move", m=_num(move)), room, size, 2)[1] >= LABEL_MIN * u * 0.99
        if not both:  # no room over the deposit: the move is told on the position alone
            told = f"{s.word('move', m=_num(move))}: ± {_num(large)}"
            s.add(_up(0.66, 0.76, s.label(px + sw / 2, ground - side * 0.1, told, sw * 0.92, min(side * 0.14, L), s.on("acc"))))
        else:
            s.add(_up(0.60, 0.68, s.label(dx + ds / 2, y - size * 2.3, s.word("move", m=_num(move)), min(room, 2 * (dx + ds / 2 - s.pad)), size, s.soft, "middle", 2)),
                  _up(0.70, 0.78, s.text(dx + ds / 2, y - size * 0.4, f"± {_num(small)}", size * 1.15, s.ink)),
                  _up(0.82, 0.92, s.text(px + sw / 2, ground - side * 0.13, f"± {_num(large)}", min(side * 0.17, size * 2), s.on("acc"))))
            s.ends += [f"± {_num(small)}", f"± {_num(large)}"]
        return
    # lower part: the same small move, both ways, on each of them
    bx, by, bw, bh = (s.w * 0.55, H * 0.04, s.w * 0.45 - s.pad, H * 0.92) if beside else (
        s.pad, ah + 20 * u, s.w - 2 * s.pad, H - ah - 20 * u)
    s.add(_up(0.50, 0.58, s.label(bx, by + L * 0.75, s.word("move", m=_num(move)), bw, L * 1.18, s.ink, "start")))
    y = by + L * 1.75
    rh = (by + bh - y) / 2
    longest = f"± {_num(large)}"
    nw = text_width(longest, L * 1.5) + 24 * u
    track = bw - nw
    cx = bx + track / 2
    s.add(_fade(0.54, 0.6, _rect(cx - 2 * u, y, 4 * u, rh * 2 - 6 * u, s.line)))
    late = 0.08 if beside else 0.0  # told in a second shot: the larger move comes when the smaller one has been seen
    for k, (v, name, a) in enumerate(((small, s.word("deposit"), 0.58), (large, s.word("position"), 0.70 + late))):
        w = max(track * (v / large), 8 * u)
        hb = min(rh * 0.42, 120 * u)
        yy = y + rh * k + L * 1.05 + (rh - L * 1.05 - hb) / 2
        fill = s.grad(f"m{k}", [(0, s.acc if k else s.hi, 1), (0.5, s.acc_l if k else s.hi, 1), (1, s.acc if k else s.hi, 1)], across=True)
        s.add(_up(a, a + 0.06, s.label(bx, y + rh * k + L * 0.6, name, track * 0.46, L * 0.92, s.soft, "start")),
              _pop(a + 0.02, a + 0.18, _rect(cx - w / 2, yy, w, hb, fill, hb * 0.18), axis="X"),
              s.count(bx + bw, yy + hb / 2, v, L * 1.5, s.acc_ink if k else s.ink, a + 0.02, a + 0.18, "end", pre="± "))
        if k and beside:  # how far it reaches to each side: a light edge travels out from the middle
            reach, edge = w / 2, 12 * u
            for side_of in (-1, 1):
                s.add(_slide(a + 0.02, a + 0.18, _rect(cx + side_of * reach - (edge if side_of > 0 else 0), yy - 10 * u, edge, hb + 20 * u, s.ink, 5 * u),
                             dx=-side_of * (reach - edge)))
    share_text = "= " + s.word("of_deposit", m=_num(share))
    if s.fit(share_text, bx + bw - cx - 20 * u, L * 0.92)[1] >= LABEL_MIN * u:
        s.add(_fade(0.88 + late / 2, 0.95 + late / 2, s.label(cx + 18 * u, y + rh + L * 0.6, share_text, bx + bw - cx - 20 * u, L * 0.92, s.acc_ink, "start")))


def _plan_icon(s: _Stage, k: int, x: float, y: float, q: float, a: float) -> str:
    """The three pictures of the plan in a square of ``q``: an exit line, a distance, a stack of units."""
    u = q / 200
    tile = _rect(x, y, q, q, s.grad(f"ti{k}", [(0, mix(s.mid, "#FFFFFF", 0.1), 1), (1, s.low if s.dark else s.mid, 1)]), 30 * u) \
        + _rect(x, y, q, 3 * u, "#FFFFFF", 0, 'fill-opacity="0"')
    w = "#FFFFFF"
    if k == 0:
        body = "".join(_pop(a + 0.03 * i, a + 0.03 * i + 0.06, _rect(x + (38 + 36 * i) * u, y + t * u, 6 * u, l * u, w)
                            + _rect(x + (30 + 36 * i) * u, y + (t + 12) * u, 22 * u, (l - 26) * u, w, 4 * u), axis="Y")
                       for i, (t, l) in enumerate(((50, 78), (32, 74), (48, 66), (72, 74))))
        body += _path(f"M{_n(x + 24 * u)} {_n(y + 160 * u)} H{_n(x + 176 * u)}", s.acc_l, 13 * u, at=(a + 0.1, a + 0.18))
    elif k == 1:
        body = (_path(f"M{_n(x + 36 * u)} {_n(y + 38 * u)} H{_n(x + 164 * u)}", w, 12 * u, at=(a, a + 0.06))
                + _path(f"M{_n(x + 36 * u)} {_n(y + 162 * u)} H{_n(x + 164 * u)}", s.acc_l, 13 * u, at=(a + 0.04, a + 0.1))
                + s.arrow(x + 100 * u, y + 62 * u, x + 100 * u, y + 138 * u, w, 11 * u, (a + 0.08, a + 0.18), both=True))
    else:
        body = "".join(_pop(a + 0.03 * i, a + 0.03 * i + 0.07, _rect(x + (34 + 47 * c) * u, y + (128 - 44 * r) * u, 38 * u, 36 * u,
                                                                    s.acc_l if (c, r) == (2, 2) else w, 6 * u))
                       for i, (c, r) in enumerate(((0, 0), (1, 0), (2, 0), (1, 1), (2, 1), (2, 2))))
    return _pop(a - 0.04, a + 0.05, tile) + body


def _tick(s: _Stage, x: float, y: float, r: float, a: float) -> str:
    ink = s.on_acc
    return (_pop(a, a + 0.06, _circ(x, y, r, s.grad(f"tk{len(s.defs)}", [(0, s.acc_l, 1), (1, s.acc, 1)])))
            + _path(f"M{_n(x - r * 0.45)} {_n(y + r * 0.02)} L{_n(x - r * 0.1)} {_n(y + r * 0.38)} L{_n(x + r * 0.48)} {_n(y - r * 0.36)}",
                    ink, r * 0.22, at=(a + 0.04, a + 0.12)))


def _plate(s: _Stage, name: str, x: float, y: float, w: float, h: float) -> str:
    """A band that stands out on the left and runs out to the right: a broadcast plate, not a card."""
    c = s.mid if s.dark else s.low
    return _rect(x, y, w, h, s.grad(name, [(0, c, 0.62), (0.6, c, 0.26), (1, c, 0.06)], across=True), h * 0.14)


def _risk_plan(s: _Stage) -> None:
    keep = s.mark()
    s.backdrop()
    u, L = s.u, s.L * 1.12
    H = s.h - keep
    names, hints = [s.word(f"plan{i}") for i in (1, 2, 3)], [s.word(f"hint{i}") for i in (1, 2, 3)]
    if s.wide:
        gap = (64 if s.w < 1100 * u else 90) * u
        col = (s.w - 2 * gap) / 3
        nl = s.same([f"{i + 1}. {t}" for i, t in enumerate(names)], col, L * 1.55, 1)
        q = min(col * 0.80, H - (L * 5.0 if not s.thumb and not s.band else L * 2.7))
        for k in range(3):
            a = 0.06 + 0.29 * k
            cx = k * (col + gap) + col / 2
            y = max(26 * u, (H - q - (L * 5.0 if not s.thumb and not s.band else L * 2.7)) * 0.5)
            s.add(s.glow(cx, y + q / 2, q * 0.95, q * 0.85, s.acc if k == 2 else s.mid, 0.28), _plan_icon(s, k, cx - q / 2, y, q, a))
            s.add(_tick(s, cx + q * 0.47, y + q * 0.04 + 12 * u, q * 0.15, a + 0.19))
            if k:
                s.add(s.arrow(cx - col / 2 - gap - (col - q) / 2 + 50 * u, y + q / 2, cx - q / 2 - 40 * u, y + q / 2, s.acc, 9 * u, (a - 0.08, a)))
            s.add(_up(a + 0.05, a + 0.13, s.label(cx, y + q + L * 1.35, f"{k + 1}. {names[k]}", col, nl, s.ink)))
            if not s.thumb and not s.band:
                s.add(_fade(a + 0.1, a + 0.18, s.label(cx, y + q + L * 3.5, hints[k], col, L, s.soft, lines=2)))
        return
    gap = 34 * u
    rh = (H - 2 * gap) / 3
    q = min(rh * 0.80, s.w * 0.27)
    for k in range(3):
        a = 0.06 + 0.29 * k
        y = k * (rh + gap)
        x = (rh - q) / 2 if rh < s.w * 0.4 else 40 * u
        s.add(_slide(max(0.0, a - 0.06), a + 0.06, _fade(max(0.0, a - 0.06), a, _plate(s, f"pl{k}", 0, y, s.w, rh)), dx=-80 * u))
        if k:
            s.add(_path(f"M{_n(x + q / 2)} {_n(y - gap - (rh - q) / 2 + 8 * u)} V{_n(y + (rh - q) / 2 - 8 * u)}", s.acc, 10 * u, at=(a - 0.08, a - 0.02)))
        s.add(_plan_icon(s, k, x, y + (rh - q) / 2, q, a))
        r = min(rh * 0.2, 58 * u)
        tx = x + q + 36 * u
        room = s.w - tx - 2 * r - 50 * u
        two = not s.thumb
        s.add(_up(a + 0.05, a + 0.13, s.label(tx, y + rh * (0.31 if two else 0.5), f"{k + 1}. {names[k]}", room, L * 1.6, s.ink, "start")))
        if two:
            s.add(_fade(a + 0.1, a + 0.18, s.label(tx, y + rh * 0.31 + L * 2.15, hints[k], room, L * 0.98, s.soft, "start", 2)))
        s.add(_tick(s, s.w - r - 24 * u, y + rh / 2, r, a + 0.19))


def _trend_range(s: _Stage) -> None:
    keep = s.mark()
    u, L = s.u, s.L * 1.12
    top, bot = L * 2.3, s.h - keep - 16 * u
    s.backdrop(grid=5, y0=top, y1=bot)
    mid = s.w * 0.50

    def P(x: float, v: float) -> tuple[float, float]:
        return s.pad + 10 * u + x * (s.w - 2 * s.pad - 20 * u), bot - v * (bot - top)

    trend = [P(*q) for q in ((0, .06), (.08, .27), (.145, .17), (.23, .47), (.295, .36), (.38, .70), (.445, .59), (.50, .80))]
    rng = [P(*q) for q in ((.50, .80), (.545, .90), (.62, .44), (.695, .89), (.775, .43), (.855, .90), (.915, .45), (.97, .74))]
    hi, lo = P(0, .92)[1], P(0, .41)[1]
    # the rising channel and the flat band
    chan = s.grad("ch", [(0, s.mid, 0.10), (1, s.mid, 0.48)], across=True)
    s.add(s.wipe("cw", 0, 0, mid, s.h, 0.04, 0.48, _poly([P(0, .14), P(.49, .92), P(.49, .60), P(0, -.02)], chan), even=True))
    x0 = mid + 8 * u
    band = s.grad("bd", [(0, s.acc, 0.34), (0.5, s.acc, 0.12), (1, s.acc, 0.34)])
    s.add(s.wipe("bw", x0, 0, s.w - x0, s.h, 0.48, 0.66, _rect(x0, hi, s.w - x0, lo - hi, band)
                 + _rect(x0, hi - 4 * u, s.w - x0, 8 * u, s.acc, 4 * u) + _rect(x0, lo - 4 * u, s.w - x0, 8 * u, s.acc, 4 * u)))
    for i, (pts, col, at) in enumerate(((trend, s.hi, (0.04, 0.48)), (rng, s.ink, (0.52, 0.92)))):
        d = _smooth(pts, 0.10)
        s.add(_drawn(d, s.mid if not i else s.acc, 30 * u, at, 'stroke-opacity="0.28"'), _drawn(d, col, 13 * u, at),
              _lead(d, col, 24 * u, at, s.glow(0, 0, 64 * u, 64 * u, s.acc_l, 0.5), gone=2 if i else 0.52))
    s.add(_up(0.10, 0.2, s.tag((mid + s.pad) / 2, L * 1.0, s.word("trend"), L * 1.2, anchor="middle", room=mid * 0.9)),
          _up(0.52, 0.62, s.tag((mid + s.w) / 2, L * 1.0, s.word("range"), L * 1.2, accent=True, anchor="middle", room=mid * 0.9)))
    ex, ey = rng[-1]
    s.add(_pop(0.90, 0.97, s.glow(ex - 10 * u, ey, 70 * u, 70 * u, s.acc_l, 0.6) + _circ(ex, ey, 25 * u, s.ink) + _circ(ex, ey, 12 * u, s.acc)))


# ---- for any subject ---------------------------------------------------------------------------------------------
def _floor(s: _Stage, y: float) -> None:
    g = s.grad("fl", [(0, s.ink, 0), (0.15, s.ink, 0.75), (0.85, s.ink, 0.75), (1, s.ink, 0)], box=(0, 0, s.w, 0))
    s.add(_rect(0, y, s.w, 5 * s.u, g))


def _compare_bars(s: _Stage) -> None:
    names = s.items(2, 4)
    vals = s.p.get("values") or [35 + 55 * i / (len(names) - 1) for i in range(len(names))]
    if len(vals) != len(names) or any(isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0 for v in vals):
        raise DiagramError("compare_bars needs one value above zero for each label")
    show = bool(s.p.get("show_values"))
    if show and not all(_round_number(float(v)) for v in vals):
        raise DiagramError("a diagram prints round numbers only")
    focus = int(s.p.get("focus", max(range(len(vals)), key=lambda i: vals[i])))
    keep = s.mark()
    s.backdrop()
    u, L, n = s.u, s.L * 1.12, len(names)
    col = s.w / n
    ls = s.same(names, col * 0.94, L * 1.1)
    wrapped = max(len(s.fit(t, col * 0.94, ls, 2)[0]) for t in names)
    ground = s.h - keep - L * (1.6 if wrapped == 1 else 2.75)
    d = min(36 * u, col * 0.09)
    head = L * 3.0 if show else d
    bw = min(col * 0.60, (ground - head) * 0.62)
    top = max(vals)
    for i, (t, v) in enumerate(zip(names, vals, strict=True)):
        a = 0.04 + 0.76 * i / n  # the last column grows until the gap between them is marked
        hot = i == focus
        bh = (ground - head) * v / top
        cx = col * (i + 0.5)
        x = cx - bw / 2 - d / 2
        clip = s.clip(f"c{i}", _rect(x - 60 * u, -200 * u, bw + d + 120 * u, ground + 200 * u, "#000"))
        if hot:
            s.add(_fade(a + 0.1, a + 0.3, s.glow(cx, ground - bh * 0.55, bw * 1.0, bh * 0.68, s.acc, 0.36)))
        s.add(f"<g {clip}>" + _slide(a, a + 0.30, s.slab(x, ground - bh, bw, bh + 4 * u, "acc" if hot else "mid", d, f"b{i}"), dy=bh + d + 10) + "</g>")
        if show:
            s.add(s.count(cx, ground - bh - d - L * 1.0, float(v), L * 1.8, s.acc_ink if hot else s.ink, a + 0.06, a + 0.3, post=str(s.p.get("unit", ""))))
        s.add(_up(a + 0.04, a + 0.14, s.label(cx, ground + (s.h - keep - ground) / 2 + 4 * u, t, col * 0.94, ls, s.ink, lines=2)))
    lows = min(range(n), key=lambda i: vals[i])
    if n == 2 and vals[0] != vals[1] and not show:  # the gap itself
        yl, yh = ground - (ground - head) * vals[lows] / top, ground - (ground - head)
        x = col * (lows + 0.5)
        s.add(_path(f"M{_n(x - bw * 0.62)} {_n(yh)} H{_n(x + bw * 0.62)}", s.acc, 6 * u, at=(0.72, 0.80), extra='stroke-opacity="0.9"'),
              s.arrow(x, yl - d - 12 * u, x, yh + 22 * u, s.acc, 11 * u, (0.78, 0.92)))
    _floor(s, ground)


def _steps_flow(s: _Stage) -> None:
    names = s.items(2, 5)
    s.backdrop()
    u, L, n = s.u, s.L * 1.35, len(names)
    d = 26 * u
    col = (s.w - 2 * s.pad - d) / n
    ground = s.h - 14 * u
    L = s.same(names, col * 0.94, L)
    rows = max(len(s.fit(t, col * 0.94, L, 2)[0]) for t in names)
    head = L * (1.5 + 1.16 * (rows - 1)) + d
    low = (ground - head) * 0.34
    each = 1 / n  # one step after the other rises with its name, at one speed: there is always one on its way
    for i, t in enumerate(names):
        a = i * each - 0.06
        bh = low + (ground - head - low) * i / (n - 1)
        x, y = s.pad + col * i, ground - bh
        last = i == n - 1
        clip = s.clip(f"c{i}", _rect(x - 40 * u, -200 * u, col + 140 * u, ground + 200 * u, "#000"))
        if last:
            s.add(_fade(a + 0.5 * each, a + 0.9 * each, s.glow(x + col / 2, y + bh * 0.35, col * 0.85, bh * 0.6, s.acc, 0.36)))
        fs = min(col * 0.62, low * 0.72, 300 * u)
        way = bh + d + head + 20 * u
        out = _t(a + each * min(0.9, (head + 20 * u) / way))  # a name is read when it stands above the ground, not half in it
        step = (s.slab(x, y, col - 5 * u, bh + 4 * u, "acc" if last else "mid", d, f"b{i}")
                + s.text(x + col / 2, y + max(fs * 0.62, low * 0.5), str(i + 1), fs, s.on("acc" if last else "mid"), weight=800)
                + f'<g style="opacity:calc((var(--p,1) - {out:.3f})*25)">'
                + s.label(x + col / 2 + d * 0.4, y - d - head / 2 + d * 0.8, t, col * 0.94, L, s.ink, lines=2) + "</g>")
        s.add(f"<g {clip}>" + _slide(a, a + each, step, dy=way, even=True) + "</g>")


def _growth_curve(s: _Stage) -> None:
    keep = s.mark()
    u, L = s.u, s.L * 1.12
    top, bot = L * 1.9, s.h - keep - L * 1.7
    s.backdrop(grid=5, y0=top, y1=bot)
    x0, x1 = s.pad, s.w - 46 * u
    m = 24
    f = [(math.exp(2.5 * i / m) - 1) / (math.exp(2.5) - 1) for i in range(m + 1)]
    pts = [(x0 + (x1 - x0) * i / m, bot - (bot - top) * (0.07 + 0.93 * v)) for i, v in enumerate(f)]
    d = _smooth(pts)
    fill = s.grad("ar", [(0, s.mid, 0.55), (0.6, s.mid, 0.22), (1, s.mid, 0.02)])
    stroke = s.grad("ln", [(0, s.hi, 1), (0.55, s.hi, 1), (1, s.acc, 1)], box=(x0, 0, x1, 0))
    # columns under the curve rise first, one by one; then the curve draws itself over them
    k = 6 if not s.wide else 10
    cw = (x1 - x0) / k
    for i in range(k):
        px = x0 + cw * (i + 0.5)
        v = (math.exp(2.5 * (i + 0.5) / k) - 1) / (math.exp(2.5) - 1)
        y = bot - (bot - top) * (0.07 + 0.93 * v)
        a = 0.03 + 0.62 * i / k
        g = s.grad(f"c{i}", [(0, s.acc if i == k - 1 else mix(s.mid, "#FFFFFF", 0.12), 1), (1, s.acc if i == k - 1 else s.low, 0.35)])
        s.add(_pop(a, a + 0.14, _rect(px - cw * 0.36, min(y + 30 * u, bot - 12 * u), cw * 0.72, max(12 * u, bot - y - 30 * u), g, 6 * u), "50% 100%", "Y"))
    s.add(s.wipe("aw", 0, 0, s.w, s.h, 0.08, 0.84, _path(d + f" L{_n(x1)} {_n(bot)} L{_n(x0)} {_n(bot)} Z", "none", 0, fill=fill, extra='fill-opacity="0.5"'), even=True))
    grows = (0.08, 0.84)
    s.add(_drawn(d, s.acc, 34 * u, grows, 'stroke-opacity="0.22"'), _drawn(d, stroke, 15 * u, grows),
          _lead(d, s.ink, 28 * u, grows, s.glow(0, 0, 80 * u, 80 * u, s.acc_l, 0.5)))
    _floor(s, bot)
    s.add(_up(0.02, 0.1, s.label(x0, bot + L * 0.95, s.word("start"), s.w * 0.45, L * 1.1, s.ink, "start")))
    ex, ey = pts[-1]
    s.add(_pop(0.80, 0.88, s.glow(ex, ey, 120 * u, 120 * u, s.acc_l, 0.6) + _circ(ex, ey, 30 * u, s.ink) + _circ(ex, ey, 17 * u, s.acc)))
    s.add(_up(0.82, 0.92, s.tag(ex - 64 * u, ey - L * 0.55, s.word("later"), L * 1.2, accent=True, room=s.w * 0.6)))


def _share_ring(s: _Stage) -> None:
    part = s.p.get("part")
    v = 25.0 if part is None else part
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v < 100:
        raise DiagramError("part is a share of 100, above 0 and below 100")
    keep = s.mark()
    s.backdrop()
    u, L = s.u, s.L * 1.12
    H = s.h - keep
    foot = 0.0 if s.wide else L * 2.1
    D = min(s.w * (0.52 if s.wide else 1) - 2 * s.pad, H - foot) - 24 * u
    th = D * 0.17
    r = (D - th) / 2 - 8 * u
    cx, cy = (s.w * 0.27 if s.wide else s.w / 2), (H - foot) / 2 + (0 if s.wide else 4 * u)

    def arc(t0: float, t1: float, rr: float) -> str:
        a0, a1 = 2 * math.pi * t0 - math.pi / 2, 2 * math.pi * t1 - math.pi / 2
        big = 1 if t1 - t0 > 0.5 else 0
        return f"M{_n(cx + rr * math.cos(a0))} {_n(cy + rr * math.sin(a0))} A{_n(rr)} {_n(rr)} 0 {big} 1 {_n(cx + rr * math.cos(a1))} {_n(cy + rr * math.sin(a1))}"

    f = v / 100
    g = 0.006
    ring = s.grad("rg", [(0, mix(s.mid, "#FFFFFF", 0.2), 1), (1, s.low, 1)], box=(0, cy - r, 0, cy + r))
    hot = s.grad("ht", [(0, s.acc_l, 1), (1, s.acc, 1)], box=(cx, cy - r, cx + r, cy + r))
    flat = 'style="stroke-linecap:butt"'
    s.add(_circ(cx, cy, r, "none", f'stroke="{s.deep}" stroke-width="{_n(th * 0.92)}" stroke-opacity="0.55"'),
          _path(arc(f + g, 1 - g, r), ring, th, at=(0.02, 0.46), extra=flat))
    s.add(_fade(0.56, 0.8, s.glow(cx + r * math.cos(math.pi * f * 2 / 2 - math.pi / 2), cy + r * math.sin(math.pi * f - math.pi / 2), r * 0.8, r * 0.8, s.acc, 0.38)))
    s.add(_path(arc(g, f - g, r), hot, th * 1.24, at=(0.46, 0.86), extra=flat))
    inner = 2 * (r - th * 0.65)
    word, whole = s.word("part"), s.word("whole")
    named = part is not None and s.p.get("figure", True)  # else the words stand in the middle, not a figure
    if named:
        fs = min(inner * 0.80 / (len(_num(v)) * 0.6 + 0.9), inner * 0.5)
        s.add(s.count(cx, cy, float(v), fs, s.ink, 0.48, 0.86, post="%"))
    elif not s.wide:
        s.add(_up(0.62, 0.74, s.label(cx, cy, word, inner * 0.82, L * 1.7, s.ink, lines=2)))
    if s.wide:
        x = s.w * 0.58
        room = s.w - x - 60 * u
        for k, (t, c, a) in enumerate(((word, s.acc, 0.66), (whole, s.mid, 0.14))):
            y = H * (0.36 if k == 0 else 0.66)
            s.add(_slide(a, a + 0.12, _fade(a, a + 0.1, _rect(x, y - L * 0.75, 14 * u, L * 1.5, c, 7 * u)
                                            + s.label(x + 46 * u, y, t, room, L * (2.1 if k == 0 else 1.4), s.ink if k == 0 else s.soft, "start", 1 if s.fit(t, room, L * 1.4, 1)[1] >= LABEL_MIN * u * 1.1 else 2)), dx=70 * u))
        return
    y = H - L * 0.85
    q = L * 0.8
    for k, (t, c, a) in enumerate(((word, s.acc, 0.80), (whole, s.mid, 0.10))):
        if not k and not named:
            continue
        x = s.pad + k * s.w * 0.54 if named else (s.w - text_width(whole, L * 1.1) - q * 1.4) / 2
        s.add(_up(a, a + 0.1, _rect(x, y - q / 2, q, q, c, q * 0.26) + s.label(x + q * 1.4, y, t, s.w * 0.46 - q * 1.8, L * 1.1, s.ink, "start")))


def _timeline_path(s: _Stage) -> None:
    names = s.items(2, 5)
    s.backdrop()
    u, L, n = s.u, s.L * 1.15, len(names)
    R = (78 if n < 4 else 64 if n < 5 else 54) * u
    many = 1 if n > 3 and not s.wide else 2
    room = s.w / n * 0.94 if s.wide else s.w * 0.80 - R - 60 * u
    ls = s.same(names, room, L * (1.2 if s.wide else 1.3 if n > 3 else 1.6), many)
    tall = max(len(s.fit(t, room, ls, many)[0]) for t in names)
    if s.wide:
        x0, x1 = s.w / n / 2, s.w - s.w / n / 2
        R = min(R, s.h * 0.12)
        amp = max(0.0, min(s.h * 0.15, s.h / 2 - R * 1.16 - 26 * u - ls * 1.2 * tall))
        pts = [(x0 + (x1 - x0) * i / (n - 1), s.h * 0.5 + (amp if i % 2 else -amp)) for i in range(n)]
        full = [(-10 * u, pts[0][1] + amp * 0.8), *pts, (s.w + 10 * u, pts[-1][1] + (-amp if (n - 1) % 2 else amp) * 0.8)]
    else:
        top, bot = R + 26 * u, s.h - R - 26 * u
        pts = [(s.w * (0.20 if i % 2 == 0 else 0.80), top + (bot - top) * i / (n - 1)) for i in range(n)]
        full = pts
    d = f"M{_n(full[0][0])} {_n(full[0][1])}"
    for (ax, ay), (bx, by) in zip(full, full[1:], strict=False):
        if s.wide:
            d += f" C{_n((ax + bx) / 2)} {_n(ay)} {_n((ax + bx) / 2)} {_n(by)} {_n(bx)} {_n(by)}"
        else:
            my = (ay + by) / 2
            d += f" C{_n(ax)} {_n(my)} {_n(bx)} {_n(my)} {_n(bx)} {_n(by)}"
    s.add(_path(d, s.deep, 60 * u, extra='stroke-opacity="0.8"'), _path(d, s.line, 4 * u, extra=f'stroke-dasharray="{_n(4 * u)} {_n(26 * u)}"'))
    g = s.grad("ln", [(0, s.mid, 1), (0.35, s.hi, 1), (1, s.acc, 1)], box=(full[0][0], full[0][1], full[-1][0], full[-1][1]))
    # uncovered at one speed, so that the line reaches each stop when the stop opens
    c = s.clip("lw", f'<rect x="{_n(-60 * u)}" y="{_n(-60 * u)}" width="{_n(s.w + 120 * u)}" height="{_n(s.h + 120 * u)}" style="'
               + (f"width:calc(clamp(0,{HEAD * 1.15:.3f} + var(--p,1)*{(1 - HEAD) * 1.15:.3f},1)*{_n(s.w + 120 * u)}px)" if s.wide else f"height:calc(clamp(0,{HEAD * 1.15:.3f} + var(--p,1)*{(1 - HEAD) * 1.15:.3f},1)*{_n(s.h + 120 * u)}px)") + '"/>')
    s.add(f"<g {c}>{_path(d, g, 28 * u)}</g>")
    for i, ((x, y), t) in enumerate(zip(pts, names, strict=True)):
        at = ((x + 60 * u) / (s.w + 120 * u) if s.wide else (y + 60 * u) / (s.h + 120 * u)) / 1.15
        a, last = max(0.0, at - 0.03) if i else 0.0, i == n - 1
        col = s.acc if last else (s.ink if s.dark else s.hi)
        s.add(_pop(a, a + 0.09, s.glow(x, y, R * 2.3, R * 2.3, s.acc if last else s.mid, 0.6) + _circ(x, y, R * (1.16 if last else 1), s.base)
                   + _circ(x, y, R * (1.0 if last else 0.84), col)))
        ink = s.on_acc if last else ("#0B1118" if s.dark else "#FFFFFF")
        if last:
            s.add(_path(f"M{_n(x - R * 0.42)} {_n(y + R * 0.02)} L{_n(x - R * 0.1)} {_n(y + R * 0.36)} L{_n(x + R * 0.45)} {_n(y - R * 0.34)}", ink, R * 0.2, at=(a + 0.05, a + 0.11)))
        else:
            s.add(_pop(a + 0.02, a + 0.1, s.text(x, y, str(i + 1), R * 0.98, ink, weight=800)))
        if s.wide:
            ly = y + (-1 if i % 2 == 0 else 1) * (R * 1.16 + 22 * u + ls * 0.6 * tall)
            s.add(_up(a + 0.03, a + 0.12, s.label(x, ly, t, room, ls, s.acc_ink if last else s.ink, lines=2)))
        else:
            left = i % 2 == 0
            lx = x + (R + 40 * u) * (1 if left else -1)
            s.add(_up(a + 0.03, a + 0.12, s.label(lx, y, t, room, ls, s.acc_ink if last else s.ink, "start" if left else "end", many)))


def _checklist_ticks(s: _Stage) -> None:
    names = s.items(2, 5)
    s.backdrop()
    u, L, n = s.u, s.L * 1.15, len(names)
    cols = 2 if s.wide and n > 3 else 1
    rows = math.ceil(n / cols)
    gap = 26 * u
    rh = min((s.h - gap * (rows - 1)) / rows, 400 * u)
    y0 = (s.h - rh * rows - gap * (rows - 1)) / 2
    cw = (s.w - gap * (cols - 1)) / cols
    r = min(rh * 0.31, 92 * u)
    ox = rh * 0.5 if rh < 260 * u else r + 40 * u
    room = cw - ox - r - 60 * u
    ls = min(s.same(names, room, L * 1.5), rh * 0.36)
    ls = s.same(names, room, L * 1.4, 1) if s.thumb and s.same(names, room, L * 1.4, 1) > L * 0.95 else ls
    for i, t in enumerate(names):
        a = 0.02 + 0.84 * i / n
        x, y = (i // rows) * (cw + gap), y0 + (i % rows) * (rh + gap)
        cx, cy = x + ox, y + rh / 2
        s.add(_slide(a, a + 0.1, _fade(a, a + 0.06, _plate(s, f"pl{i}", x, y, cw, rh)
                                       + _circ(cx, cy, r, s.base, f'fill-opacity="0.55" stroke="{s.hi}" stroke-width="{_n(7 * u)}"')
                                       + s.label(cx + r + 40 * u, cy, t, room, ls, s.ink, "start", 2)), dx=-90 * u))
        s.add(_tick(s, cx, cy, r * 1.04, a + 0.11))


# the same twelve pieces, first in disorder (x, y in shares of the panel, turn), then in rows
_LOOSE = ((.20, .16, 24), (.62, .10, -38), (.84, .30, 14), (.40, .34, -17), (.14, .46, 52), (.66, .47, 33), (.88, .62, -28),
          (.36, .62, 9), (.12, .78, -21), (.60, .76, 47), (.86, .88, 19), (.34, .90, -44))


def _before_after(s: _Stage) -> None:
    keep = s.mark()
    s.backdrop()
    u, L = s.u, s.L * 1.12
    gap = 120 * u if not s.thumb else 90 * u
    pw = (s.w - gap) / 2 - s.pad
    top = L * 2.4
    ph = s.h - keep - top - 10 * u
    xs = (s.pad, s.w - s.pad - pw)
    g = 14 * u
    cols, rows = (4, 3) if s.wide else (3, 4)
    cw, ch = (pw - g * (cols - 1)) / cols, (ph - g * (rows - 1)) / rows
    q = min(cw * 0.92, ch * (0.95 if s.wide else 0.74), 160 * u)
    dull = s.grad("dl", [(0, s.mid, 1), (1, mix(s.low, s.base, 0.25), 1)])
    for i, (fx, fy, turn) in enumerate(_LOOSE):
        x, y = xs[0] + q * 0.66 + fx * (pw - q * 1.32), top + q * 0.66 + fy * (ph - q * 1.32)
        a = 0.03 + i * 0.022
        s.add(f'<g transform="translate({_n(x)} {_n(y)}) rotate({turn})">' + _pop(a, a + 0.09, _rect(-q * .44, -q * .44, q * .88, q * .88, dull, q * 0.12,
              f'stroke="{s.line}" stroke-width="{_n(3 * u)}"')) + "</g>")
    s.add(_fade(0.5, 0.7, s.glow(xs[1] + pw / 2, top + ph / 2, pw * 0.72, ph * 0.6, s.acc, 0.32)))
    hot = s.grad("ht", [(0, s.acc_l, 1), (1, s.acc, 1)])
    cool = s.grad("cl", [(0, mix(s.mid, "#FFFFFF", 0.45), 1), (1, s.mid, 1)])
    for i, (fx, fy, turn) in enumerate(_LOOSE):
        r, c = i // cols, i % cols
        x, y = xs[1] + c * (cw + g), top + r * (ch + g)
        a = 0.46 + i * 0.034
        ox = xs[0] + fx * pw - x
        s.add(_slide(a, a + 0.12, _fade(a, a + 0.04, _rect(x, y, cw, ch, hot if c == min(r, cols - 1) or (r, c) == (rows - 1, cols - 1) else cool, 14 * u)
              + _rect(x + 10 * u, y + 6 * u, cw - 20 * u, 4 * u, "#FFFFFF", 2 * u, 'fill-opacity="0.5"')), dx=ox * 0.5, dy=(fy - 0.5) * 80 * u))
    s.add(_up(0.0, 0.08, s.tag(xs[0] + pw / 2, L * 1.0, s.word("before"), L * 1.25, anchor="middle", room=pw)),
          _up(0.44, 0.54, s.tag(xs[1] + pw / 2, L * 1.0, s.word("after"), L * 1.25, accent=True, anchor="middle", room=pw)))
    cx, cy = s.w / 2, top + ph / 2
    s.add(s.arrow(cx - gap * 0.36, cy, cx + gap * 0.38, cy, s.ink, 13 * u, (0.34, 0.46)))


def _funnel_steps(s: _Stage) -> None:
    names = s.items(2, 5)
    keep = s.mark()
    s.backdrop()
    u, L, n = s.u, s.L * 1.15, len(names)
    top, H = min(60 * u, s.h * 0.055), s.h - keep - 6 * u
    wide = min(s.w - 2 * s.pad, (H - top) * (2.4 if s.band else 1.75))
    ends = wide * 0.44
    cx = s.w / 2
    gap = 14 * u
    e = min(0.085, (H - top) / n * 0.17 / wide)  # how far a round edge curves, as a share of its width
    rh = (H - top - gap * (n - 1) - ends * e) / n
    # it fills from above at one speed until the last part is full, and each name comes when its part is nearly full
    full = H + 20 * u + 8 * u

    def when(y: float) -> float:
        return 1.08 * (y + 20 * u) / full - 0.12

    pour = s.clip("po", f'<rect x="0" y="{_n(-20 * u)}" width="{_n(s.w)}" height="{_n(full)}" style="height:calc({_even(-0.12, 0.96)}*{_n(full)}px)"/>')
    for i, t in enumerate(names):
        w0, w1 = wide - (wide - ends) * i / n, wide - (wide - ends) * (i + 0.86) / n
        y0, y1 = top + i * (rh + gap), top + i * (rh + gap) + rh
        last = i == n - 1
        c = s.acc if last else ensure_contrast(mix(s.mid, s.low if s.dark else s.hi, i / max(1, n - 1) * 0.6), "#FFFFFF", 3.8)[0]
        g = s.grad(f"f{i}", [(0, mix(c, "#000000", 0.42), 1), (0.3, mix(c, "#FFFFFF", 0.16), 1), (0.62, c, 1), (1, mix(c, "#000000", 0.48), 1)], across=True)
        lid = s.grad(f"l{i}", [(0, mix(c, "#FFFFFF", 0.5), 1), (1, mix(c, "#FFFFFF", 0.12), 1)])
        body = (f'<path d="M{_n(cx - w0 / 2)} {_n(y0)} L{_n(cx - w1 / 2)} {_n(y1)} A{_n(w1 / 2)} {_n(w1 * e)} 0 0 0 {_n(cx + w1 / 2)} {_n(y1)} '
                f'L{_n(cx + w0 / 2)} {_n(y0)} Z" fill="{g}"/>'
                f'<ellipse cx="{_n(cx)}" cy="{_n(y0)}" rx="{_n(w0 / 2)}" ry="{_n(w0 * e)}" fill="{lid}"/>')
        if last:
            s.add(_fade(when(y0), when(y0) + 0.12, s.glow(cx, (y0 + y1) / 2, w0 * 0.85, rh * 0.95, s.acc, 0.4)))
        s.add(f"<g {pour}>{body}</g>")
        a = when(y0 + rh * 0.8)
        ink = s.on_acc if last else "#FFFFFF"
        s.add(_fade(a, a + 0.06, s.label(cx, y0 + w0 * e * 0.5 + rh / 2 - (0 if last else w1 * e * 0.12), t, w1 * 0.84, min(L * 1.6, rh * (0.5 if s.band else 0.42)), ink)))


# ---- the catalogue -----------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Diagram:
    key: str
    label: str  # what the picture shows, in plain words
    tags: tuple[str, ...]
    strong: tuple[str, ...]  # patterns that settle it alone
    hints: tuple[str, ...] = ()  # patterns that count half: two are needed
    categories: tuple[str, ...] = ()  # empty: any subject
    never: tuple[str, ...] = ()  # a sentence that says something else, or the opposite, although the words are alike
    defaults: dict[str, Any] = field(default_factory=dict)  # figures; words default to ``WORDS`` in the asked language
    words: tuple[str, ...] = ()  # word params that may be replaced
    shapes: tuple[str, ...] = ("9:16", "4:5", "1:1", "16:9", "thumbnail")
    invented: bool = True  # carries the "Illustrative" mark

    @property
    def keywords(self) -> tuple[str, ...]:
        return self.strong + self.hints


_T = ("trading",)
_NEARER = r"(?!.{0,30}\b(break-?even|entry|profit|closer|nearer|tighter|up)\b)"
_ANY_MOVE = r"\b(mov|shift|widen|push|drag|slid|extend|loosen|trail)\w* .{0,18}\bstop|\bstop(-loss)? .{0,12}\b(moved|shifted|widened|pushed|dragged|trailed)\b|स्टॉप.{0,30}(खिसक|सरका|हटा|आगे बढ़ा|दूर कर|दूर ले)"
_MOVED = (rf"\b(mov|shift|widen|push|drag|slid|extend|loosen)\w* (the |your |a |their |his |her |that |an? \w+ )?(open )?stop(-loss| loss)?\b{_NEARER}",
          rf"\bstop(-loss| loss)? (order )?(is |was |gets |being |has been )?(then |later )?(moved|shifted|widened|pushed|dragged)\b{_NEARER}",
          r"beyond (what|the (risk|loss|limit|amount)).{0,30}(accept|plan|agreed|start|chos)", r"स्टॉप.{0,30}(खिसक|सरका|हटा|आगे बढ़ा|दूर कर|दूर ले)")
_NO_STOP = r"\bwithout (a |any |the )?stop|\bno stop\b|\b(ignor|remov|cancel|delet)\w* .{0,12}stop|guarante|slippage|\bgaps?\b|बिना स्टॉप"
_MANY = r"\b(six|seven|eight|nine|ten|twelve|[6-9]|\d\d+) (\w+ )?(steps|things|checks|stages|phases|milestones|points|questions|documents|signs)\b"
_Dr = Callable[[_Stage], None]
_ALL: tuple[tuple[Diagram, _Dr], ...] = (
    (Diagram("position_size", "the loss limit divided by the stop distance gives the trade size", ("calculation", "size", "risk"),
             (r"position[- ]siz", r"trade[- ]siz", r"lot[- ]siz", r"siz(e|ing) (of )?(a|the|your|each|every) (trade|position)",
              r"how (big|large) (a|the|your|should).{0,20}(trade|position)", r"पो[जज़]़?िशन (का )?सा[इई][जज़]", r"ट्रेड (का )?सा[इई][जज़]",
              r"लॉट सा[इई][जज़]", r"divid\w+ .{0,40}(stop|distance|risk)"),
             (r"\bsiz(e|ing)\b", r"loss limit", r"calculat", r"सा[इई][जज़]", r"हिसाब"), _T, (_ANY_MOVE,), _of("limit", "distance"), ("limit_label", "distance_label", "size_label", "limit_unit", "distance_unit", "units")), _position_size),
    (Diagram("stop_distance", "a tight and a wide stop: the same loss limit, another trade size", ("comparison", "stop", "size"),
             (r"(tight|wid|near|clos|far)\w* (the )?stop.{0,70}(siz|small|larg|big|same (loss|risk)|limit)", r"(siz|small|larg|big|same (loss|risk)).{0,70}(tight|wid|near|clos|far)\w* (the )?stop",
              r"stop(-loss)? (is |sits |lies )?(further|farther|wider|closer|tighter).{0,70}(siz|small|larg|big|same (loss|risk))",
              r"(tight|clos|near)\w* .{0,40}\b(wid|far)\w* stop", r"stop(-loss)? distance.{0,70}(small|larg|big)\w* (trade|position|siz)", r"स्टॉप.{0,20}(दूर|पास|करीब).{0,50}(सा[इई][जज़]|छोट|बड़)"),
             (r"\bdistance\b", r"same (loss|risk)", r"दूरी"), _T, (_ANY_MOVE,), _of("limit", "tight_distance", "wide_distance"),
             ("tight", "wide", "same_loss", "size", "entry")), _stop_distance),
    (Diagram("stop_moved", "a stop that is moved farther away in an open trade: the same size now loses more than was planned", ("stop", "warning", "risk"),
             _MOVED, (r"while (the|a|your) (trade|position) is open", r"more than (was |you )?planned", r"larger loss", r"raises? the risk", r"खुले ट्रेड"), _T, (),
             _of("size", "first_distance", "moved_distance"), ("entry", "first_stop", "moved_stop", "planned", "total", "same_size")), _stop_moved),
    (Diagram("candles_stop", "a market path with an entry, a stop-loss below it and the planned loss between them", ("market", "stop", "exit"),
             (r"stop[- ]loss(es)?\b(?! of)", r"(set|place|put|respect|honou?r)\w* (a|the|your|their) stop\b", r"स्टॉप[- ]?लॉस",
              r"exit (level|point|price)", r"(define|decide|plan|know|set)\w* (the|your|an|their) exit"),
             (r"\bexit\b", r"\bstop\b", r"idea (is|was|proves) wrong", r"no longer holds", r"\bcandle", r"एग्[जज़]़?िट", r"बाहर निकल"), _T, (_ANY_MOVE, _NO_STOP), {},
             ("entry", "stop", "zone")), _candles_stop),
    (Diagram("leverage", "a small deposit, the much larger position it controls, and one small move acting on both", ("leverage", "amplify"),
             (r"\bleverag", r"\bmargin (trad|account|requirement|deposit)", r"small deposit", r"(control|open)s? (a )?(much )?(bigger|larger|full) position",
              r"full (position|trade) (value|size|matters)", r"लीवरेज|लेवरेज", r"मार्जिन"),
             (r"\bdeposit", r"\bmargin\b", r"(gains?|profits?) and .{0,20}loss", r"magnif|amplif", r"full position", r"जमा"), _T, (r"margin call|मार्जिन कॉल",),
             _of("deposit", "times", "move_percent"), ("deposit_label", "position")), _leverage),
    (Diagram("risk_budget", "a whole account in a hundred parts with the few parts at risk lit up", ("account", "risk", "share"),
             (r"risk\w*.{0,40}(per ?cent|%|small (part|share|fraction|amount|portion|slice)).{0,40}(account|capital|balance)?",
              r"(per ?cent|%|small (part|share|fraction|amount|portion)) of (the|your|an|their) (trading )?(account|capital|balance)",
              r"risk per trade", r"(risk|loss) (budget|limit)", r"नुकसान की सीमा", r"(खाते|अकाउंट|कैपिटल|पूंजी|पूँजी) का .{0,20}(हिस्सा|प्रतिशत|%)", r"प्रति ट्रेड (जोखिम|रिस्क)"),
             (r"\baccount\b", r"\brisk", r"afford to lose", r"max\w* loss", r"जोखिम|रिस्क", r"खात[ाे]|अकाउंट"), _T, (_ANY_MOVE, r"\b(demo|practi[cs]e) account|without (any )?risk|risk[- ]free|\braises? the risk|डेमो"),
             _of("risk_percent", "balance"), ("account", "at_risk")), _risk_budget),
    (Diagram("risk_plan", "a plan in three steps: the exit, the distance to it, then the size", ("plan", "steps", "risk"),
             (r"(trad\w+|risk) plan", r"plan (the|your|every|each|a) trade",
              r"(exit|stop).{0,60}distance.{0,60}size", r"ट्रेडिंग प्लान|ट्रेड (का|की) (प्लान|योजना)"),
             (r"before (a|the|you\w*|every|each|any|placing|opening|entering).{0,25}trade", r"ट्रेड (लेने |खोलने |करने )?से पहले", r"\bplan", r"written? (it )?down", r"\bsteps?\b", r"\border\b", r"योजना|प्लान", r"discipline"), _T, (_ANY_MOVE,), {},
             ("plan1", "plan2", "plan3", "hint1", "hint2", "hint3")), _risk_plan),
    (Diagram("trend_range", "a market that climbs in a channel and then moves sideways between two lines", ("market", "trend", "range"),
             (r"\b(up|down)?trend(s|ing)?\b", r"rang(e|ing)[- ]?(bound|market)", r"sideways", r"support (and|or|level|area|zone)", r"resistance (level|area|zone)",
              r"market (structure|condition)", r"ट्रेंड", r"साइडवेज़?|साइडवेज", r"सपोर्ट|रेज़?़?िस्टेंस"),
             (r"\brange\b", r"direction", r"रेंज"), _T, (r"\bdown-?trend|\bfalling (market|trend)|break-?out|breaks? (out|through|above|below)|गिरावट",), {}, ("trend", "range")), _trend_range),
    (Diagram("before_after", "loose pieces on one side, the same pieces in order on the other", ("change", "contrast"),
             (r"before[- ]and[- ]after", r"before vs\.? after", r"\btransform(s|ed|ing|ation)?\b", r"\bmakeover",
              r"from (chaos|mess|messy|clutter\w*|disorder|scattered)", r"पहले और बाद"),
             (r"\b(messy|clutter\w*|scattered|chaos|disorgani[sz]ed)\b", r"\b(tidy|organi[sz]ed|in order|neat)\b", ),
             (), (), {}, ("before", "after")), _before_after),
    (Diagram("funnel_steps", "a funnel whose layers get narrower down to the few that remain", ("selection", "conversion"),
             (r"\bfunnel\b", r"narrow\w* (it |them |this |your \w+ |the \w+ )?down", r"\bshort-?list",
              r"(visitors|leads|enquiries|inquiries|clicks|followers).{0,60}(customers|buyers|sales|bookings|buy\b|book\b)", r"(applicants|candidates).{0,60}(interview|hire|offer)"),
             (r"only (a )?few", r"\bqualif(y|ied)\b", r"\bfilter(s|ed)? (out|down)", r"drop(s|ped)? (off|out)"), (), (r"\b(pour|bottle|jar|oil|liquid|fuel)",), {}, ("labels",)), _funnel_steps),
    (Diagram("checklist_ticks", "a list whose points are ticked off one after another", ("checklist", "preparation"),
             (r"\bcheck-?list", r"\bcheck (these|the following|three|four|five|two|\d)\b", r"\b(things|questions|points|documents|signs) to (check|bring|ask|look|watch|verify|keep)",
              r"\bdon'?t forget to\b", r"\bmust-haves?\b", r"चेकलिस्ट|जाँच सूची",
              r"(जाने|खरीदने|शुरू करने|साइन करने) से पहले"),
             (r"\bbefore you (start|leave|buy|sign|go|begin|book|pay|visit|apply|travel|choose|hire)\b", r"\bmake sure\b", r"\bcheck (that|if|whether|your|the)\b", r"\bremember to\b", r"\bverify\b", r"\bconfirm\b", r"\bask (for|about|the|your)\b"), (), (_MANY,), {}, ("labels",), invented=False), _checklist_ticks),
    (Diagram("timeline_path", "a road with numbered stops up to the finish", ("time", "stages"),
             (r"\btimeline\b", r"\bmilestones?\b", r"\broad-?map\b", r"\b(day|week|month|year|phase|stage) (one|1)\b.{0,90}\b(day|week|month|year|phase|stage)?s? ?(two|three|four|five|six|seven|eight|nine|ten|twelve|\d+)\b",
              r"\b(two|three|four|five) (phases|stages)\b", r"\bby (the )?(end of )?(week|month|day) (two|three|four|six|\d+)\b", r"\bfrom (booking|start|first \w+) to (finish|delivery|move-in|handover|\w+ day)\b",
              r"टाइमलाइन|चरणों में"),
             (r"\bweeks?\b.{0,40}\bmonths?\b", r"\bschedule\b", r"\bafter (one|two|three|\d+) (days|weeks|months)\b", r"\bphases?\b"), (), (_MANY,), {}, ("labels",), invented=False), _timeline_path),
    (Diagram("steps_flow", "numbered steps that rise to the last one", ("process", "steps"),
             (r"\bstep[- ]by[- ]step\b", r"\b(two|three|four|five|[2-5]) (\w+ )?steps\b", r"\bfirst\b.{3,80}\bthen\b.{3,80}\b(finally|last|then|after)\b", r"\bstep (one|1)\b",
              r"\bhow (it|the process|this) works\b", r"(दो|तीन|चार|पाँच|पांच) (आसान )?(स्टेप|कदम|चरण)"),
             (r"\bfirst\b.{3,80}\bthen\b", r"\bprocess\b", r"\bnext step\b", r"\bfinally\b", r"\bstart (with|by)\b"), (), (_MANY,), {}, ("labels",), invented=False), _steps_flow),
    (Diagram("share_ring", "a ring with one part of the whole lit up", ("share", "part"),
             (r"\b(one|two|three|four)[- ](third|quarter|fifth|tenth|half)s? of\b", r"\b\d+ ?(%|per ?cent) of\b", r"\b(one|two|three|four|five|six|seven|eight|nine|\d+) (out of|in) (every )?(three|four|five|ten|\d+) (people|customers|patients|homes|families|\w+s)\b",
              r"\bhalf of (all|people|customers|patients|(your|the|their|our) (budget|income|spend\w*|plate|energy|bill|water|time|day|traffic|cost))\b",
              r"(एक तिहाई|एक चौथाई|आधा हिस्सा|\d+ ?(%|प्रतिशत|फीसदी))"),
             (r"\bshare of\b", r"\bmost of (the|your|our)\b", r"\bmajority\b", r"\b(biggest|largest) (part|share)\b"), (), (r"\b(100|0) ?(%|per ?cent)",), {}, ("part_label", "whole")), _share_ring),
    (Diagram("growth_curve", "a curve that climbs slowly at first and then faster", ("growth", "time"),
             (r"\bcompound(s|ed|ing)?\b(?! (exercise|lift|movement|word|sentence|butter|fracture))", r"\b(grow|grows|growing|increase|increases|build|builds|improve|improves|add|adds)\b( up)? (\w+ )?(over (time|the years|months|years)|year (after|by|on) year|month (after|by|on) month|week (after|by) week)\b",
              r"\b(small|tiny|little) .{0,40}\badds? up\b", r"\bsnowball", r"चक्रवृद्धि|कंपाउंडिंग|समय के साथ बढ़"),
             (r"\bgrowth\b", r"\bover time\b", r"\blong[- ]term\b", r"\bsteadily\b", r"\bgrow(s|ing)?\b"), (), (r"\b(shrink|declin|decreas|fall|falls|falling|drops?|lose|loses|losing)\b",), {}, ("start", "later")), _growth_curve),
    (Diagram("compare_bars", "bars of different height with the gap between them", ("comparison", "amount"),
             (r"\b(costs?|takes?|uses?|lasts?|saves?|needs?|burns?|holds?|earns?|pays?|weighs?|gives?|has|have|contains?)\b.{0,30}\b(more|less|longer|fewer|faster)\b.{0,20}\bthan\b",
              r"\b(twice|double|half|three times|\d+ times|\d+x) (as|the|more|less)\b", r"\b(cheaper|costlier|more expensive|bigger|larger|smaller|higher|lower|faster|slower|heavier|longer|shorter) than\b(?! (you|we|they|ever|expected|usual|before))",
              r"\bcompared? (to|with)\b", r"की तुलना में|से (ज़्यादा|ज्यादा|कम) (खर्च|समय)|दोगुन"),
             (r"\bversus\b|\bvs\b\.?", r"\bdifference between\b", r"\bmore than\b", r"\bless than\b"), (), (), {}, ("labels", "values")), _compare_bars),
)
KINDS: dict[str, Diagram] = {d.key: d for d, _ in _ALL}
_DRAW: dict[str, _Dr] = {d.key: f for d, f in _ALL}

_TRADING = re.compile(r"\bforex\b|\bfx\b|\btrad(er|ers|ing)\b|\b(a|the|your|each|every|any|one|per|open|this|forex|losing|winning) trades?\b(?! (show|fair|school|union|licen[cs]e|name|mark|secret|body|off))"
                      r"|\bstop[- ]loss(es)?\b(?! of)|\bstocks? market|\bshare market|\bcrypto|\bcommodit(y|ies)\b|\bfutures\b|\bderivativ|\bcandlestick|फ[ॉो]रेक्स|ट्रेड|शेयर (बाज़?़?ार|मार्केट)|स्टॉप[- ]?लॉस", re.I)
_TRADING_CATEGORY = re.compile(r"forex|\bfx\b|\btrading\b|\btraders?\b|crypto|commodit|derivativ|stock ?market|share ?market|फ[ॉो]रेक्स|ट्रेडिंग", re.I)
_MONEY_CATEGORY = re.compile(r"financ|invest|broker|capital market|wealth|money|वित्त|निवेश", re.I)


def is_trading(text: str, category: str = "") -> bool:
    cat = re.sub(r"[_\-/]+", " ", category or "")
    if _TRADING_CATEGORY.search(cat):
        return True
    if cat.strip() and not _MONEY_CATEGORY.search(cat):
        return False
    return bool(_TRADING.search(text or ""))


def _score(d: Diagram, text: str) -> int:
    if any(re.search(p, text, re.I | re.S) for p in d.never):
        return 0
    hit = [bool(re.search(p, text, re.I | re.S)) for p in d.strong]
    return 2 * sum(hit) + sum(bool(re.search(p, text, re.I | re.S)) for p in d.hints)


def ranked(text: str, category: str = "") -> list[tuple[int, str]]:
    """Every kind that truly fits, best first (score 2 and more)."""
    said = unicodedata.normalize("NFC", re.sub(r"[‐‑–]", "-", (text or "").replace("’", "'")))
    trading = is_trading(said, category)
    got = [(_score(d, said), i, d.key) for i, d in enumerate(KINDS.values()) if (trading or not d.categories) and not (trading and d.key == "growth_curve")]  # no rising curve beside a trade: it reads as a promise
    got = [x for x in got if (x[2] not in FIGURED or _counted(said)) and (x[2] != "compare_bars" or (sides_of(said) and compared(said)))]
    fits = sorted((x for x in got if x[0] >= 2), key=lambda x: (-x[0], x[1]))
    if trading:  # the subject's own picture says more than a general one of the same strength
        fits.sort(key=lambda x: (-(x[0] + (1 if KINDS[x[2]].categories else 0)), x[1]))
    return [(n, k) for n, _, k in fits]


def pick(text: str, category: str = "", used: frozenset[str] = frozenset()) -> str:
    """The diagram that shows what ``text`` says, or "" when none truly fits; one in ``used`` is not shown again."""
    return next((k for _, k in ranked(text, category) if k not in used), "")


_FEW = {"twenty": 20, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def _few(t: str) -> int:
    return _FEW.get(t.lower(), int(t) if t.isdigit() else 0)


# a bar, a ring or a curve states amounts: none of them is drawn for a sentence that gives none, whatever stands under it
OTHER_SIDE = {"candles_stop": "order"}  # a second picture of the same kind in one piece shows what comes next, not the same again
FIGURED = frozenset({"compare_bars", "growth_curve", "share_ring"})
_AMOUNT = re.compile(r"\d|\b(half|third|quarter|fifth|tenth|twice|double|triple|two|three|four|five|six|seven|eight|nine|ten|twenty)\b|प्रतिशत|फीसदी|आधा|दोगुन|एक तिहाई|एक चौथाई", re.I)
_LESS = re.compile(r"\b(less|fewer|cheaper|smaller|lower|shorter|slower|half (?:as|the))\b", re.I)


def _counted(text: str) -> bool:
    return bool(_AMOUNT.search(text))


def compared(text: str) -> list[float]:
    """The two amounts of a comparison in the order of its sides, as the sentence gives them; [] when it gives none."""
    part = {"half": 1 / 2, "a third": 1 / 3, "a quarter": 1 / 4}
    if m := re.search(r"\b(half|a third|a quarter) (?:as|the|of)\b", text, re.I):
        return [round(100 * part[m[1].lower()], 1), 100]
    if m := re.search(r"\b(twice|double|(\d+(?:\.\d+)?|two|three|four|five|ten) times)\b", text, re.I):
        n = 2.0 if m[2] is None else float(m[2]) if m[2][0].isdigit() else float(_few(m[2]))
        return [100, round(100 / n, 1)] if n > 1 else []
    if m := re.search(r"\b(\d{1,2}(?:\.\d+)?) ?(?:%|per ?cent) (\w+)", text, re.I):
        n = float(m[1])
        return [100 - n, 100] if _LESS.match(m[2]) else [100, round(10000 / (100 + n), 1)]
    two = [float(x.replace(",", "")) for x in re.findall(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w%])", text)]
    return two if len(two) == 2 and min(two) > 0 and max(two) <= 40 * min(two) and two[0] != two[1] else []


_SIDES = re.compile(r"(?:^|[.?!:;,]\s+)(?:(?:and|but|so|because|that|in general) )?([\w'’-]+(?: [\w'’-]+){0,4}?) (?:usually |often |always |only |still |can |will )?"
                    r"(?:is|are|was|were|costs?|takes?|uses?|lasts?|saves?|needs?|burns?|holds?|earns?|pays?|weighs?|gives?|has|have|contains?)\b[^.?!;:]{0,40}?\b(?:than|as|compared (?:to|with)) "
                    r"([\w'’-]+(?: [\w'’-]+){0,3}?)(?=[.?!,;:]|$| (?:and|but|because|when|if|for|every|each|per|over|after|does|do|is|are|(?:in|on|at) \w+)\b)", re.I)
_LITTLE = re.compile(r"^(?:an?|the|your|our|my|their|its|any|every|each|using|having|with)\s+", re.I)


def sides_of(text: str) -> list[str]:
    """The two things a sentence compares, in its own words; [] when it does not name both: bars nobody can tell apart
    say nothing."""
    for m in _SIDES.finditer(text or ""):
        got = [_LITTLE.sub("", x.strip()) for x in m.groups()]
        if all(3 <= len(x) <= 26 and not re.fullmatch(r"(?:it|this|that|these|those|they|you|we|there|one|what|which|who|ever|before|usual|expected|\d.*)", x, re.I) for x in got):
            return [x[:1].upper() + x[1:] for x in got]
    return []


def params_for(kind: str, text: str, piece: str = "") -> dict[str, Any]:
    """``piece``: the whole script. A trading picture takes the account share and the leverage named anywhere in it, so that all of them agree.
    The figures the sentence itself names, so that the picture never contradicts the voice ({} when it names none)."""
    t = text or ""
    if kind == "share_ring":
        num = "|".join(_FEW)
        if m := re.search(r"(\d+(?:\.\d+)?) ?(?:%|per ?cent|प्रतिशत|फीसदी)", t, re.I):
            v = float(m[1])
        elif m := re.search(rf"\b({num})[- ](half|third|quarter|fifth|tenth)s? of", t, re.I):
            v = 100 * _few(m[1]) / {"half": 2, "third": 3, "quarter": 4, "fifth": 5, "tenth": 10}[m[2].lower()]
        elif m := re.search(rf"\b({num}|\d+) (?:out of|in) (?:every )?({num}|\d+)\b", t, re.I):
            v = 100 * _few(m[1]) / max(1, _few(m[2]))
        elif re.search(r"\bhalf of\b|आधा हिस्सा", t, re.I):
            v = 50.0
        elif re.search(r"\bmost of\b|\bmajority\b|\b(biggest|largest) (part|share)\b", t, re.I):
            return {"part": 70, "figure": False}
        elif "एक तिहाई" in t or "एक चौथाई" in t:
            v = 100 / 3 if "एक तिहाई" in t else 25.0
        else:
            return {}
        if not 0 < v < 100:
            return {}
        # a third is not a round percentage: the ring shows it, the words name it
        return {"part": round(v) if abs(v - round(v)) < 1e-9 else v, **({} if abs(v - round(v)) < 1e-9 else {"figure": False})}
    if kind in ("steps_flow", "checklist_ticks", "timeline_path") and (m := re.search(
            r"\b(two|three|four|five|[2-5]) (?:\w+ ){0,2}(?:steps|things|checks|stages|phases|milestones|points|questions|documents|signs)\b|(दो|तीन|चार|पाँच|पांच) (?:आसान )?(?:स्टेप|कदम|चरण|बातें|चीज़ें)", t, re.I)):
        n = _few(m[1]) if m[1] else {"दो": 2, "तीन": 3, "चार": 4}.get(m[2], 5)
        word = {"steps_flow": ("Step", "कदम"), "checklist_ticks": ("Check", "जाँच"), "timeline_path": ("Stage", "चरण")}[kind][0 if m[1] else 1]
        return {} if n == 3 else {"labels": [f"{word} {i + 1}" for i in range(n)]}
    if kind == "compare_bars" and (names := sides_of(t)):  # the side the sentence names first stands on the left, at its true side of the comparison
        return {"values": v, "labels": names} if (v := compared(t)) else {}
    if kind in KINDS and KINDS[kind].categories:
        both = (t, piece or "")
        risk = next((m for x in both if (m := re.search(r"\brisk\w*.{0,40}?\b(\d+|one|two|three|five|ten) ?(?:%|per ?cent)|\b(\d+|one|two|three|five|ten) ?(?:%|per ?cent) (?:risk|of (?:the|your|an|their) (?:trading )?(?:account|capital|balance))|(\d+) ?(?:%|प्रतिशत)", x, re.I))), None)
        lev = next((m for x in both if (m := re.search(r"\b1 ?(?::|to) ?(\d+)\b|\b(\d+|ten|five|twenty) ?(?:times|x)\b|\b(\d+) ?: ?1\b", x, re.I))), None)
        n = _few(next(g for g in risk.groups() if g)) if risk else 0
        v = _few(next(g for g in lev.groups() if g)) if lev else 0
        n, v = n if 1 <= n <= 20 else 0, v if 2 <= v <= 50 and _round_number(v) else 0
        made, own = worked_example(n or 2, v or 10), KINDS[kind].defaults
        got = {k: x for k, x in made.items() if k in own and x != own[k]}
        # one example through the whole piece: a picture that comes before or after another one names the figure they share
        shown = {k for k in ("position_size", "stop_moved", "stop_distance", "leverage") if piece and any(re.search(p, piece, re.I | re.S) for p in KINDS[k].strong)}
        if kind == "candles_stop" and shown & {"position_size", "stop_moved", "stop_distance"}:
            got["amount"] = made["limit"]
        if kind == "position_size" and "leverage" in shown:
            got["position"] = made["deposit"] * made["times"]
        return got
    return {}


def fits(w: float, h: float, unit_px: float) -> bool:
    """Whether a readable diagram fits into the box at all."""
    return h >= max(160, 0.3 * w, 300 * unit_px) and w >= max(200, 480 * unit_px)


def halves(kind: str, w: float, h: float, unit_px: float) -> bool:
    """Whether a wide, low box has room for both halves of this diagram side by side: then it is told in full."""
    return kind == "leverage" and w > 1.9 * h and h >= 500 * unit_px


def render(kind: str, palette: Palette, w: int, h: int, *, unit_px: float, dark: bool, params: dict[str, Any] | None = None,
           language: str = "en") -> ChartRender:
    """Diagram ``kind`` in a box of ``w`` x ``h`` px on a ``dark`` or light surface (the field stays transparent).

    ``params`` replaces figures (``Diagram.defaults``) and words (``Diagram.words``); ``thumb: True`` draws the version
    for a small picture: fewer words, set larger."""
    if kind not in KINDS:
        raise DiagramError(f"unknown diagram {kind!r}")
    if w < 200 or h < 160 or unit_px <= 0:
        raise DiagramError("a diagram needs a box of at least 200 x 160 px")
    if not fits(w, h, unit_px):
        raise DiagramError(f"nothing readable fits into {w} x {h} px: a diagram needs a height of 0.3 of its width")
    s = _Stage(kind, palette, w, h, unit_px, dark, {**KINDS[kind].defaults, **{k: v for k, v in (params or {}).items() if v is not None}},
               "hi" if str(language).lower().startswith("hi") else "en")
    _DRAW[kind](s)
    s.light()
    if KINDS[kind].invented and not s.marked:
        raise DiagramError(f"{kind} was drawn without its Illustrative mark")
    return ChartRender(svg=s.done(), kind=f"diagram:{kind}", series=[kind], end_labels=list(dict.fromkeys(s.ends)))


__all__ = ["Diagram", "DiagramError", "KINDS", "OTHER_SIDE", "fits", "halves", "is_trading", "params_for", "pick", "ranked", "render", "text_width"]
