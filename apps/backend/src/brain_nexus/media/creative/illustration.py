"""Concept illustrations: the artwork shows what the content is about (Mission 43 Lane B, beyond RC4; sandbox, pre-T00).

The procedural artwork styles (``artwork``) are abstract textures: they carry no meaning. A scene here is an
own-drawn vector picture of the idea (plants on rising steps for compounding, a basket that shrinks inside its old
outline for inflation, eggs in several baskets for diversification). ``scenes_for`` picks the scene of a unit from its
own words, then from the topic; ``None`` means nothing here fits and the abstract style is drawn (reported as such,
never presented as relevant).

Rules kept (``skills_creative.IMAGERY_PROHIBITED``): no text, digits, currency, coins or cash, price charts, upward
arrows, people, faces, logos or interface screenshots. Every scene is drawn in the brand palette, deterministic, and
made of parts tagged ``data-anim="rise"`` so a video can build the picture up piece by piece.

One declared exception, for a human compliance decision: the five trading-concept ``DIAGRAMS`` draw schematic candles and
price lines, because the subject is how a chart is read. They hold no figure, carry fixed word labels (``CALLOUTS``) and
every page that shows one says "Diagram is a schematic of the idea, not market data."
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass

from brain_nexus.media.creative.palette import Palette, contrast, ensure_contrast, luminance, mix

VERSION = "m43.1"


@dataclass(frozen=True)
class Ink:
    """Object colours derived from the palette, readable on the backdrop in light and dark schemes."""
    bg: str
    back: str  # large quiet background shapes
    ground: str
    main: str
    main_d: str
    main_l: str
    sec: str
    sec_d: str
    sec_l: str
    acc: str
    acc_d: str
    acc_l: str
    paper: str
    line: str
    leaf: str
    leaf_d: str


def ink_for(p: Palette) -> Ink:
    dark = luminance(p.background) < 0.2
    white = "#FFFFFF"
    warm = p.scheme in ("paper_editorial", "accent_field")
    bg = mix(p.background, p.accent, 0.2 if p.scheme == "paper_editorial" else 0.24) if warm else p.artwork[0]
    tint = p.accent if warm else p.primary if not dark else white
    for _ in range(12):  # the headline sits on this colour: it must stay readable there
        if min(contrast(f, b) for f in (p.display, p.ink) for b in (bg, mix(bg, tint, 0.09))) >= 4.5:
            break
        bg = mix(bg, p.background, 0.25)
    main = ensure_contrast(mix(p.primary, white, 0.34 if dark else 0.0), bg, 2.4)[0]
    sec = ensure_contrast(mix(p.secondary, white, 0.12 if dark else 0.0), bg, 1.5)[0]
    acc = ensure_contrast(p.accent, bg, 1.9)[0]
    leaf = mix("#3F8F6B", main, 0.18)
    leaf = mix(leaf, white, 0.18) if dark else leaf
    return Ink(bg=bg, back=mix(bg, tint, 0.09), ground=mix(bg, "#000000" if dark else mix(tint, p.primary, 0.5),
                                                                   0.28 if dark else 0.2), main=main, main_d=mix(main, "#000000", 0.26),
               main_l=mix(main, white, 0.38), sec=sec, sec_d=mix(sec, "#000000", 0.2), sec_l=mix(sec, white, 0.45),
               acc=acc, acc_d=mix(acc, "#000000", 0.22), acc_l=mix(acc, white, 0.5),
               paper=mix(white, bg, 0.05 if not dark else 0.12), line=mix(main, "#000000", 0.45) if not dark
               else mix(bg, "#000000", 0.35), leaf=leaf, leaf_d=mix(leaf, "#000000", 0.22))


# ---- drawing helpers (1000 x 1000 space, the ground at y = 860) --------------------------------------------------
G = 860.0


def _n(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


def rect(x: float, y: float, w: float, h: float, fill: str, r: float = 0, extra: str = "") -> str:
    return f'<rect x="{_n(x)}" y="{_n(y)}" width="{_n(w)}" height="{_n(h)}" rx="{_n(r)}" fill="{fill}" {extra}/>'


def circ(x: float, y: float, r: float, fill: str, extra: str = "") -> str:
    return f'<circle cx="{_n(x)}" cy="{_n(y)}" r="{_n(r)}" fill="{fill}" {extra}/>'


def ell(x: float, y: float, rx: float, ry: float, fill: str, extra: str = "") -> str:
    return f'<ellipse cx="{_n(x)}" cy="{_n(y)}" rx="{_n(rx)}" ry="{_n(ry)}" fill="{fill}" {extra}/>'


def path(d: str, fill: str = "none", stroke: str = "", sw: float = 0, extra: str = "") -> str:
    st = f' stroke="{stroke}" stroke-width="{_n(sw)}" stroke-linecap="round" stroke-linejoin="round"' if stroke else ""
    return f'<path d="{d}" fill="{fill}"{st} {extra}/>'


def poly(pts: list[tuple[float, float]], fill: str, extra: str = "") -> str:
    return f'<polygon points="{" ".join(f"{_n(x)},{_n(y)}" for x, y in pts)}" fill="{fill}" {extra}/>'


def at(x: float, y: float, s: float, body: str, rot: float = 0) -> str:
    r = f" rotate({_n(rot)})" if rot else ""
    return f'<g transform="translate({_n(x)} {_n(y)}){r} scale({s:.3f})">{body}</g>'


def part(start: float, body: str, origin: str = "50% 100%") -> str:
    """One piece of the picture; in a video it rises in from ``start`` (0..1 of the build-up)."""
    return (f'<g data-anim="rise" data-at="{start:.2f}" style="transform-box:fill-box;transform-origin:{origin}">'
            f'{body}</g>')


def shadow(x: float, rx: float, c: Ink, y: float = G) -> str:
    return ell(x, y + 4, rx, max(8.0, rx * 0.09), c.ground, 'fill-opacity="0.75"')


def _leaf(x: float, y: float, size: float, ang: float, fill: str) -> str:
    return at(x, y, size / 100, path("M0 0 C 20 -46 74 -58 104 -40 C 92 -4 46 22 0 0 Z", fill)
              + path("M4 -2 C 34 -20 62 -30 92 -36", stroke="#FFFFFF", sw=3, extra='stroke-opacity="0.35"'), ang)


def _plant(x: float, y: float, h: float, c: Ink, leaves: int, bloom: bool = False) -> str:
    out = [path(f"M{_n(x)} {_n(y)} C {_n(x - h * 0.05)} {_n(y - h * 0.4)} {_n(x + h * 0.06)} {_n(y - h * 0.7)} "
                f"{_n(x)} {_n(y - h)}", stroke=c.leaf_d, sw=max(6, h * 0.035))]
    for i in range(leaves):
        t = (i + 1) / (leaves + 0.4)
        ly = y - h * t
        size = max(34.0, h * 0.34 * (1.08 - 0.5 * t))
        left = i % 2 == 0
        out.append(_leaf(x, ly, size, 168 if left else -6, c.leaf if i % 3 else c.leaf_d) if not left
                   else f'<g transform="translate({_n(2 * x)} 0) scale(-1 1)">{_leaf(x, ly, size, -6, c.leaf)}</g>')
    if bloom:
        by = y - h
        for k in range(8):
            a = k * math.pi / 4
            out.append(ell(x + math.cos(a) * h * 0.105, by + math.sin(a) * h * 0.105, h * 0.075, h * 0.05,
                           c.acc if k % 2 else c.acc_l, f'transform="rotate({k * 45} '
                           f'{_n(x + math.cos(a) * h * 0.105)} {_n(by + math.sin(a) * h * 0.105)})"'))
        out.append(circ(x, by, h * 0.068, c.acc_d))
    return "".join(out)


def _pot(x: float, y: float, w: float, h: float, c: Ink) -> str:
    return (poly([(x - w / 2, y - h), (x + w / 2, y - h), (x + w * 0.36, y), (x - w * 0.36, y)], c.main)
            + poly([(x + w * 0.1, y - h), (x + w / 2, y - h), (x + w * 0.36, y), (x + w * 0.08, y)], c.main_d,
                   'fill-opacity="0.55"')
            + rect(x - w * 0.56, y - h - h * 0.2, w * 1.12, h * 0.26, c.main_l, h * 0.06))


def _house(x: float, y: float, w: float, c: Ink, roof: str = "") -> str:
    h = w * 0.62
    return (rect(x - w / 2, y - h, w, h, c.paper) + rect(x + w * 0.12, y - h, w * 0.38, h, c.main_l,
                                                       extra='fill-opacity="0.35"')
            + poly([(x - w * 0.62, y - h), (x, y - h - w * 0.46), (x + w * 0.62, y - h)], roof or c.main)
            + poly([(x, y - h - w * 0.46), (x + w * 0.62, y - h), (x + w * 0.2, y - h)], c.main_d,
                   'fill-opacity="0.5"')
            + rect(x - w * 0.1, y - h * 0.58, w * 0.2, h * 0.58, c.acc, w * 0.02) + circ(x + w * 0.055, y - h * 0.27,
                                                                                         w * 0.014, c.paper)
            + rect(x - w * 0.38, y - h * 0.68, w * 0.18, w * 0.18, c.sec, w * 0.015)
            + path(f"M{_n(x - w * 0.29)} {_n(y - h * 0.68)}v{_n(w * 0.18)}M{_n(x - w * 0.38)} "
                   f"{_n(y - h * 0.68 + w * 0.09)}h{_n(w * 0.18)}", stroke=c.paper, sw=w * 0.014)
            + rect(x + w * 0.22, y - h * 0.68, w * 0.18, w * 0.18, c.sec, w * 0.015)
            + path(f"M{_n(x + w * 0.31)} {_n(y - h * 0.68)}v{_n(w * 0.18)}M{_n(x + w * 0.22)} "
                   f"{_n(y - h * 0.68 + w * 0.09)}h{_n(w * 0.18)}", stroke=c.paper, sw=w * 0.014))


def _egg(x: float, y: float, s: float, fill: str) -> str:
    return at(x, y, s / 100, path("M0 -62 C 34 -62 48 -14 48 8 C 48 38 26 54 0 54 C -26 54 -48 38 -48 8 C -48 -14 "
                                  "-34 -62 0 -62 Z", fill) + ell(-15, -18, 9, 17, "#FFFFFF",
                                                                  'fill-opacity="0.55" transform="rotate(18 -15 -18)"'))


def _basket(x: float, y: float, w: float, c: Ink, eggs: int, tone: str, tone_d: str) -> str:
    """A woven basket (its rim at ``y - 0.5 w``) with ``eggs`` eggs standing in it."""
    h = w * 0.5
    rim = y - h
    out = [path(f"M{_n(x - w * 0.42)} {_n(rim)} C {_n(x - w * 0.4)} {_n(rim - w * 0.62)} {_n(x + w * 0.4)} "
                f"{_n(rim - w * 0.62)} {_n(x + w * 0.42)} {_n(rim)}", stroke=tone_d, sw=w * 0.05)]
    es = w * (0.3 if eggs <= 3 else 0.25)
    back = eggs // 2 if eggs > 3 else 0
    front = eggs - back
    for row, n, dy in ((0, back, -w * 0.16), (1, front, -w * 0.02)):
        for i in range(n):
            ex = x + (i - (n - 1) / 2) * w * (0.72 / max(n, 3)) * 1.05
            out.append(_egg(ex, rim + dy, es, (c.paper, c.acc_l, c.sec_l)[(i + row) % 3]))
    out.append(path(f"M{_n(x - w / 2)} {_n(rim)}H{_n(x + w / 2)}L{_n(x + w * 0.39)} {_n(y - w * 0.05)}Q{_n(x + w * 0.38)} "
                    f"{_n(y)} {_n(x + w * 0.32)} {_n(y)}H{_n(x - w * 0.32)}Q{_n(x - w * 0.38)} {_n(y)} "
                    f"{_n(x - w * 0.39)} {_n(y - w * 0.05)}Z", tone))
    for k in range(1, 4):
        yy = rim + h * k / 4
        half = w * (0.5 - 0.1 * k / 4)
        out.append(path(f"M{_n(x - half)} {_n(yy)}H{_n(x + half)}", stroke=tone_d, sw=w * 0.014,
                        extra='stroke-opacity="0.6"'))
    for k in range(-4, 5):
        out.append(path(f"M{_n(x + k * w * 0.105)} {_n(rim)}L{_n(x + k * w * 0.083)} {_n(y - w * 0.01)}",
                        stroke=tone_d, sw=w * 0.012, extra='stroke-opacity="0.45"'))
    out.append(rect(x - w * 0.54, rim - w * 0.045, w * 1.08, w * 0.09, tone_d, w * 0.045))
    return "".join(out)


def _check(x: float, y: float, r: float, c: Ink) -> str:
    return circ(x, y, r, c.acc) + path(f"M{_n(x - r * 0.42)} {_n(y + r * 0.04)}l{_n(r * 0.3)} {_n(r * 0.3)} "
                                       f"{_n(r * 0.54)} {_n(-r * 0.6)}", stroke=c.paper, sw=r * 0.2)


def _cloud(x: float, y: float, s: float, fill: str) -> str:
    return at(x, y, s, circ(-60, 0, 46, fill) + circ(0, -30, 62, fill) + circ(66, -4, 50, fill)
              + rect(-104, -4, 218, 50, fill, 25))


def _gear(x: float, y: float, r: float, teeth: int, fill: str, hole: str) -> str:
    pts = []
    for i in range(teeth):
        a = 2 * math.pi * i / teeth
        st = math.pi / teeth
        for da, rr in ((-0.62, 1.0), (-0.42, 1.2), (0.42, 1.2), (0.62, 1.0)):
            pts.append((x + math.cos(a + da * st) * r * rr, y + math.sin(a + da * st) * r * rr))
    return poly(pts, fill) + circ(x, y, r * 0.78, "#FFFFFF", 'fill-opacity="0.12"') + circ(x, y, r * 0.36, hole)


# ---- scenes ------------------------------------------------------------------------------------------------------
def _growth(c: Ink) -> str:
    xs, hs, ph = (150, 375, 610, 850), (0, 70, 150, 240), (92, 168, 262, 372)
    out = [part(0, circ(760, 300, 250, c.back))]
    for i, (x, step, tall) in enumerate(zip(xs, hs, ph, strict=True)):
        top = G - step
        w = 208
        block = rect(x - w / 2, top, w, G - top + 2, c.sec_l if i % 2 else c.sec, 0) + rect(x - w / 2, top, w, 14,
                                                                                         c.paper, 0,
                                                                                         'fill-opacity="0.6"')
        out.append(part(0.05 + i * 0.13, (block if step else shadow(x, 92, c))))
        out.append(part(0.16 + i * 0.16, _plant(x, top - 78, tall, c, 2 + i, bloom=i == 3)
                        + _pot(x, top, 118, 72, c)))
    return "".join(out)


def _shopping(x: float, y: float, w: float, c: Ink, items: int) -> str:
    h = w * 0.52
    rim = y - h
    goods = [rect(x - w * 0.34, rim - w * 0.34, w * 0.2, w * 0.4, c.paper, w * 0.02)
             + poly([(x - w * 0.34, rim - w * 0.34), (x - w * 0.24, rim - w * 0.43), (x - w * 0.14, rim - w * 0.34)],
                    c.sec),
             circ(x + w * 0.02, rim - w * 0.06, w * 0.115, c.acc) + path(
                 f"M{_n(x + w * 0.02)} {_n(rim - w * 0.17)}q{_n(w * 0.02)} {_n(-w * 0.07)} {_n(w * 0.07)} "
                 f"{_n(-w * 0.08)}", stroke=c.leaf_d, sw=w * 0.022),
             path(f"M{_n(x + w * 0.16)} {_n(rim + w * 0.04)}V{_n(rim - w * 0.36)}q{_n(w * 0.09)} {_n(-w * 0.12)} "
                  f"{_n(w * 0.18)} 0V{_n(rim + w * 0.04)}Z", c.acc_l),
             _leaf(x - w * 0.1, rim - w * 0.02, w * 0.34, -62, c.leaf)]
    order = [0, 1, 2, 3][:items] if items < 4 else [3, 0, 2, 1]
    out = "".join(goods[k] for k in order)
    out += poly([(x - w / 2, rim), (x + w / 2, rim), (x + w * 0.38, y), (x - w * 0.38, y)], c.main)
    for k in range(-3, 4):
        out += path(f"M{_n(x + k * w * 0.13)} {_n(rim + h * 0.2)}L{_n(x + k * w * 0.105)} {_n(y - h * 0.14)}",
                    stroke=c.main_l, sw=w * 0.022, extra='stroke-opacity="0.75"')
    return out + rect(x - w * 0.54, rim - w * 0.035, w * 1.08, w * 0.085, c.main_d, w * 0.03)


def _shrink(c: Ink) -> str:
    out = [part(0, circ(330, 420, 290, c.back))]
    for i, (x, w, items) in enumerate(((225, 380, 4), (590, 262, 2), (860, 158, 1))):
        ghost = ""
        if i:
            g, h = 380 * (0.86 if i == 1 else 0.7), 380 * 0.52 * (0.86 if i == 1 else 0.7)
            ghost = path(f"M{_n(x - g / 2)} {_n(G - h)}H{_n(x + g / 2)}L{_n(x + g * 0.38)} {G}H{_n(x - g * 0.38)}Z",
                         stroke=c.main_l, sw=6, extra='stroke-dasharray="4 18" stroke-opacity="0.95"')
        out.append(part(0.08 + i * 0.27, shadow(x, w * 0.46, c) + ghost + _shopping(x, G, w, c, items)))
    return "".join(out)


def _umbrella(c: Ink) -> str:
    rain = "".join(path(f"M{_n(x)} {_n(y)}l-16 44", stroke=c.main_l, sw=7, extra='stroke-opacity="0.8"')
                   for x, y in ((80, 210), (190, 120), (330, 60), (480, 30), (640, 50), (790, 100), (920, 190), (960, 420),
                                (60, 430), (985, 610), (40, 640), (900, 700), (110, 730)))
    dome = path("M130 470 C 150 210 330 130 500 130 C 670 130 850 210 870 470 Q 805 410 746 470 Q 684 410 622 470 "
                "Q 561 410 500 470 Q 439 410 378 470 Q 316 410 254 470 Q 195 410 130 470 Z", c.main)
    seg = path("M500 130 C 440 210 384 330 378 470 Q 439 410 500 470 Q 561 410 622 470 C 616 330 560 210 500 130 Z",
               c.acc)
    pole = path("M500 110V660", stroke=c.line, sw=16) + path("M500 660V 700 q 0 46 44 46 q 40 0 40 -40",
                                                              stroke=c.line, sw=16)
    return (part(0, _cloud(250, 90, 1.0, c.back) + _cloud(760, 70, 1.25, c.back)) + part(0.1, shadow(330, 230, c)
            + _house(320, G, 290, c)) + part(0.3, pole + dome + seg, "50% 0%") + part(0.55, rain, "50% 0%"))


def _tank(x: float, w: float, h: float, level: float, c: Ink, leak: bool) -> str:
    y0 = G - h
    top = G - h * level
    out = rect(x - w / 2, y0, w, h, c.paper, 26, 'fill-opacity="0.6"')
    out += (path(f"M{_n(x - w / 2 + 14)} {_n(top)}q{_n(w * 0.12)} -22 {_n(w * 0.24)} 0t{_n(w * 0.24)} 0t"
                 f"{_n(w * 0.24)} 0t{_n(w * 0.28 - 28)} 0V{_n(G - 40)}q0 26 -26 26H{_n(x - w / 2 + 40)}q-26 0 -26 "
                 f"-26Z", c.main))
    out += rect(x - w * 0.36, y0 + 34, w * 0.07, h - 96, "#FFFFFF", 12, 'fill-opacity="0.4"')
    out += path(f"M{_n(x - w / 2)} {_n(y0)}V{_n(G - 26)}q0 26 26 26H{_n(x + w / 2 - 26)}q26 0 26 -26V{_n(y0)}",
                stroke=c.main_d, sw=12)
    out += rect(x - w / 2 - 20, y0 - 14, w + 40, 28, c.main_d, 14)
    if leak:
        ox, oy = x + w / 2, G - h * 0.2
        out += rect(ox - 4, oy - 18, 74, 30, c.acc, 8) + rect(ox + 44, oy - 18, 28, 60, c.acc, 8) + rect(
            ox + 12, oy - 46, 22, 32, c.acc_d, 6)
        for dy, r in ((78, 15), (126, 12), (164, 9)):
            out += path(f"M{_n(ox + 58)} {_n(oy + dy - 26)}q{_n(r)} {_n(r * 1.5)} 0 {_n(r * 2.3)}q{_n(-r)} "
                        f"{_n(-r * 0.8)} 0 {_n(-r * 2.3)}Z", c.main) + circ(ox + 58, oy + dy, r * 0.8, c.main)
    return out


def _leaky(c: Ink) -> str:
    return (part(0, circ(500, 430, 330, c.back)) + part(0.1, shadow(270, 190, c) + _tank(270, 330, 520, 0.82, c, False))
            + part(0.38, shadow(690, 190, c) + _tank(690, 330, 520, 0.46, c, True)
                   + path(f"M536 {_n(G - 520 * 0.82)}H844", stroke=c.acc, sw=7, extra='stroke-dasharray="4 18"')))


def _baskets(c: Ink) -> str:
    return (part(0, circ(500, 420, 320, c.back)) + part(0.08, shadow(500, 170, c, 560) + rect(150, 556, 700, 22, c.sec,
                                                                                            11)
            + rect(200, 578, 20, G - 578, c.sec_d) + rect(780, 578, 20, G - 578, c.sec_d))
            + part(0.25, _basket(330, 556, 260, c, 3, c.main, c.main_d))
            + part(0.4, _basket(670, 556, 260, c, 3, c.acc, c.acc_d))
            + part(0.55, shadow(500, 170, c) + _basket(500, G, 300, c, 3, c.sec, c.sec_d)))


def _one_basket(c: Ink) -> str:
    crack = _egg(845, G - 40, 92, c.paper) + path(f"M812 {_n(G - 60)}l18 20 14 -22 16 24 18 -18", stroke=c.line, sw=6)
    return (part(0, circ(480, 420, 320, c.back)) + part(0.1, shadow(450, 290, c)
            + at(450, G, 1, _basket(0, 0, 560, c, 7, c.main, c.main_d), -5)) + part(0.55, shadow(845, 60, c) + crack))


def _summit(c: Ink) -> str:
    back = poly([(-140, G), (190, 380), (330, 520), (470, 330), (820, G)], c.back)
    m = poly([(120, G), (590, 190), (1080, G)], c.main)
    shade = poly([(590, 190), (1080, G), (700, G), (640, 560), (560, 420)], c.main_d, 'fill-opacity="0.55"')
    snow = path("M590 190 L 490 332 L 545 312 L 580 368 L 628 316 L 690 340 Z", c.paper)
    trail = path("M210 850 C 420 800 560 800 640 740 C 720 680 470 660 470 590 C 470 520 640 540 640 470 C 640 410 "
                 "560 400 588 300", stroke=c.acc_l, sw=15, extra='stroke-dasharray="3 27"')
    dots = "".join(circ(x, y, 17, c.acc) + circ(x, y, 8, c.paper) for x, y in ((640, 740), (470, 590), (640, 470)))
    flag = path("M590 194V60", stroke=c.line, sw=11) + path("M592 62 C 640 40 676 88 728 62 V 136 C 676 162 640 114 592 "
                                                             "136 Z", c.acc)
    return (part(0, circ(800, 250, 110, c.acc_l, 'fill-opacity="0.75"') + back) + part(0.12, m + shade + snow)
            + part(0.4, trail + dots, "0% 100%") + part(0.7, flag, "0% 100%"))


def _scale(c: Ink) -> str:
    beam = path("M190 330 L 810 330", stroke=c.main_d, sw=20)

    def pan(x: float, y: float, body: str) -> str:
        return (path(f"M{_n(x)} 330L{_n(x - 130)} {_n(y)}M{_n(x)} 330L{_n(x + 130)} {_n(y)}", stroke=c.main_l, sw=6)
                + body + path(f"M{_n(x - 160)} {_n(y)}H{_n(x + 160)}Q{_n(x + 120)} {_n(y + 82)} {_n(x)} {_n(y + 82)}Q"
                              f"{_n(x - 120)} {_n(y + 82)} {_n(x - 160)} {_n(y)}Z", c.main))
    left = rect(125, 512, 128, 128, c.acc, 14) + rect(125, 512, 128, 30, c.acc_l, 14)
    right = circ(745, 592, 48, c.sec) + circ(838, 596, 44, c.leaf) + poly([(752, 545), (794, 462), (836, 545)],
                                                                          c.acc_l)
    return (part(0, circ(500, 430, 330, c.back)) + part(0.1, shadow(500, 200, c) + rect(486, 250, 28, G - 270, c.main_d)
            + path(f"M340 {G}Q500 {G - 120} 660 {G}Z", c.main) + circ(500, 330, 34, c.acc) + circ(500, 330, 14, c.paper))
            + part(0.32, beam, "50% 50%") + part(0.45, pan(190, 640, left), "50% 0%")
            + part(0.6, pan(810, 640, right), "50% 0%"))


def _hourglass(c: Ink) -> str:
    glass = path("M330 200 H 670 C 670 370 540 430 540 520 C 540 610 670 670 670 840 H 330 C 330 670 460 610 460 520 "
                 "C 460 430 330 370 330 200 Z", c.paper, extra='fill-opacity="0.72"')
    top = path("M372 330 H 628 C 600 400 540 440 520 500 H 480 C 460 440 400 400 372 330 Z", c.acc)
    low = path("M344 840 C 350 770 420 742 500 700 C 580 742 650 770 656 840 Z", c.acc)
    stream = path("M500 500V712", stroke=c.acc, sw=11)
    edge = path("M330 200 C 330 370 460 430 460 520 C 460 610 330 670 330 840 M670 200 C 670 370 540 430 540 520 C "
                "540 610 670 670 670 840", stroke=c.main_l, sw=13)
    plant = _plant(500, 708, 116, c, 3)
    return (part(0, circ(500, 480, 350, c.back)) + part(0.08, shadow(500, 260, c) + glass + edge)
            + part(0.3, top + stream, "50% 0%") + part(0.45, low) + part(0.62, plant)
            + part(0.08, rect(282, 158, 436, 50, c.main, 14) + rect(282, 832, 436, 50, c.main, 14)
                   + rect(306, 206, 22, 628, c.main_d, 8) + rect(672, 206, 22, 628, c.main_d, 8)))


def _shield(c: Ink) -> str:
    outer = path("M500 130 C 610 210 720 232 810 236 C 822 520 742 740 500 860 C 258 740 178 520 190 236 C 280 232 390 "
                 "210 500 130 Z", c.main)
    half = path("M500 130 C 610 210 720 232 810 236 C 822 520 742 740 500 860 Z", c.main_d, extra='fill-opacity="0.5"')
    inner = path("M500 214 C 588 272 668 292 738 298 C 742 520 676 690 500 782 C 324 690 258 520 262 298 C 332 292 "
                 "412 272 500 214 Z", stroke=c.main_l, sw=10)
    tick = path("M372 500 L 466 598 L 640 392", stroke=c.acc, sw=58)
    bits = "".join(poly([(x, y), (x + dx, y + dy), (x + dx * 0.2, y + dy * 1.4)], c.sec)
                   for x, y, dx, dy in ((60, 300, 58, 20), (90, 560, 62, -14), (930, 340, -60, 24), (905, 620, -56, -20),
                                        (150, 120, 40, 44), (850, 110, -42, 40)))
    return (part(0, circ(500, 470, 400, c.back)) + part(0.1, shadow(500, 230, c, 880) + outer + half + inner)
            + part(0.45, tick, "50% 50%") + part(0.65, bits, "50% 50%"))


def _magnifier(c: Ink) -> str:
    def sheet(x: float, y: float, rot: float, fill: str, lines: int) -> str:
        body = rect(0, 0, 420, 560, fill, 18) + rect(44, 52, 200, 26, c.main, 13)
        for i in range(lines):
            body += rect(44, 118 + i * 48, 330 - (i % 3) * 58, 16, c.sec_l if fill != c.paper else c.sec, 8)
        return at(x, y, 1, body, rot)
    lens = (circ(640, 560, 176, c.paper, 'fill-opacity="0.92"') + "".join(
        rect(530, 486 + i * 52, 220 - (i % 2) * 66, 24, c.acc if i == 1 else c.main_l, 12) for i in range(4))
        + circ(640, 560, 176, "none", f'stroke="{c.main_d}" stroke-width="34"')
        + path("M772 690L890 812", stroke=c.acc, sw=58) + path("M560 440 q 60 -44 130 -24", stroke="#FFFFFF", sw=14,
                                                                extra='stroke-opacity="0.8"'))
    return (part(0, circ(480, 440, 360, c.back)) + part(0.08, sheet(330, 190, 9, c.sec_l, 7))
            + part(0.22, sheet(170, 230, -5, c.paper, 8)) + part(0.5, lens, "80% 80%"))


def _calendar(c: Ink) -> str:
    body = rect(180, 230, 560, 560, c.paper, 34) + path("M180 380V264Q180 230 214 230H706Q740 230 740 264V380Z", c.main)
    rings = "".join(rect(x, 180, 28, 100, c.main_d, 14) for x in (300, 446, 592))
    cells = ""
    for r in range(3):
        for k in range(4):
            x, y = 232 + k * 122, 428 + r * 116
            on = (r * 4 + k) in (1, 6, 8)
            cells += rect(x, y, 88, 82, c.acc if on else c.sec_l, 14)
            if on:
                cells += path(f"M{x + 24} {y + 42}l15 16 26 -32", stroke=c.paper, sw=11)
    clock = (circ(766, 712, 142, c.main_d) + circ(766, 712, 114, c.paper) + path("M766 640V712L818 748", stroke=c.acc,
                                                                                 sw=18) + circ(766, 712, 13, c.main_d))
    return (part(0, circ(500, 470, 380, c.back)) + part(0.1, shadow(460, 290, c, 800) + body + rings)
            + part(0.35, cells) + part(0.6, clock, "50% 50%"))


def _signpost(c: Ink) -> str:
    road = path(f"M420 {G + 60} C 450 740 380 700 180 640 L 250 610 C 440 670 500 690 505 720 C 512 690 560 660 760 600 L "
                f"830 632 C 640 690 560 740 590 {G + 60} Z", c.sec_l)

    def board(y: float, left: bool, fill: str, w: float) -> str:
        if left:
            return poly([(520, y), (520 - w, y), (520 - w - 62, y + 62), (520 - w, y + 124), (520, y + 124)], fill) + rect(
                520 - w + 16, y + 50, w * 0.62, 22, c.paper, 11, 'fill-opacity="0.85"')
        return poly([(490, y), (490 + w, y), (490 + w + 62, y + 62), (490 + w, y + 124), (490, y + 124)], fill) + rect(
            540, y + 50, w * 0.62, 22, c.paper, 11, 'fill-opacity="0.85"')
    return (part(0, circ(500, 380, 320, c.back) + _cloud(180, 200, 0.7, c.back) + road)
            + part(0.12, rect(486, 130, 38, 690, c.main_d, 12)) + part(0.3, board(180, False, c.main, 280), "0% 50%")
            + part(0.45, board(332, True, c.acc, 260), "100% 50%") + part(0.6, board(484, False, c.sec, 220), "0% 50%")
            + part(0.7, _plant(300, 830, 90, c, 3) + _plant(760, 840, 120, c, 4)))


def _compass(c: Ink) -> str:
    ticks = "".join(path(f"M{_n(500 + math.cos(a) * 262)} {_n(490 + math.sin(a) * 262)}L"
                         f"{_n(500 + math.cos(a) * (226 if k % 3 else 208))} "
                         f"{_n(490 + math.sin(a) * (226 if k % 3 else 208))}", stroke=c.main_l, sw=7 if k % 3 else 13)
                    for k in range(24) for a in [k * math.pi / 12])
    needle = at(500, 490, 1, poly([(0, -206), (48, 0), (-48, 0)], c.acc) + poly([(0, 206), (48, 0), (-48, 0)], c.sec)
                + poly([(0, -206), (48, 0), (0, 0)], c.acc_d), 32) + circ(500, 490, 26, c.main_d) + circ(500, 490, 10,
                                                                                                       c.paper)
    return (part(0, circ(500, 490, 420, c.back)) + part(0.1, shadow(500, 240, c) + rect(460, 96, 80, 90, c.main_d, 20)
            + circ(500, 490, 340, c.main) + circ(500, 490, 290, c.paper) + ticks) + part(0.45, needle, "50% 50%"))


def _circuit(c: Ink) -> str:
    tr = ""
    for k in range(5):
        o = 350 + k * 70
        for d, (nx, ny) in ((f"M{o} 300V{190 - (k % 2) * 60}", (o, 190 - (k % 2) * 60)),
                            (f"M{o} 700V{800 + (k % 2) * 50}", (o, 800 + (k % 2) * 50)),
                            (f"M300 {o}H{170 - (k % 2) * 70}", (170 - (k % 2) * 70, o)),
                            (f"M700 {o}H{830 + (k % 2) * 70}", (830 + (k % 2) * 70, o))):
            tr += path(d, stroke=c.main_l, sw=11) + circ(nx, ny, 19, c.acc if k % 2 else c.sec)
    core = rect(280, 280, 440, 440, c.main, 46) + rect(340, 340, 320, 320, c.main_d, 30)
    net = [(410, 420), (410, 580), (500, 500), (590, 420), (590, 580)]
    links = "".join(path(f"M{a[0]} {a[1]}L500 500", stroke=c.main_l, sw=9) for a in net if a != (500, 500))
    nodes = "".join(circ(x, y, 34 if (x, y) == (500, 500) else 23, c.acc if (x, y) == (500, 500) else c.paper)
                    for x, y in net)
    return (part(0, circ(500, 500, 420, c.back)) + part(0.3, tr, "50% 50%") + part(0.1, core, "50% 50%")
            + part(0.5, links + nodes, "50% 50%"))


def _bulb(c: Ink) -> str:
    rays = "".join(path(f"M{_n(500 + math.cos(a) * 262)} {_n(350 + math.sin(a) * 262)}L{_n(500 + math.cos(a) * 322)} "
                        f"{_n(350 + math.sin(a) * 322)}", stroke=c.acc, sw=17)
                   for k in range(9) for a in [math.pi + (k - 0.0) * math.pi / 8])
    bulb = (path("M500 146 C 384 146 304 230 304 336 C 304 420 356 458 388 510 C 404 536 408 560 410 588 H 590 C 592 560 "
                 "596 536 612 510 C 644 458 696 420 696 336 C 696 230 616 146 500 146 Z", c.acc_l)
            + path("M438 588V452L500 398L562 452V588", stroke=c.acc_d, sw=13)
            + path("M372 330 C 374 262 420 216 470 208", stroke="#FFFFFF", sw=18, extra='stroke-opacity="0.8"')
            + rect(414, 586, 172, 32, c.main_d, 12) + rect(426, 624, 148, 28, c.main_d, 12))
    book = (path("M500 760 C 400 690 250 680 90 712 V 850 C 250 818 400 828 500 892 Z", c.paper)
            + path("M500 760 C 600 690 750 680 910 712 V 850 C 750 818 600 828 500 892 Z", c.sec_l)
            + "".join(path(f"M150 {742 + k * 32} C 250 {726 + k * 32} 360 {736 + k * 32} 440 {774 + k * 32}",
                           stroke=c.sec, sw=9) + path(f"M560 {774 + k * 32} C 640 {736 + k * 32} 750 {726 + k * 32} 850 "
                                                      f"{742 + k * 32}", stroke=c.main_l, sw=9) for k in range(3))
            + path("M500 760V892", stroke=c.main_d, sw=10) + path("M70 722 V 880 C 250 838 400 850 500 916 C 600 850 750 "
                                                                  "838 930 880 V 722", stroke=c.main, sw=22))
    return (part(0, circ(500, 380, 340, c.back)) + part(0.1, book) + part(0.35, bulb, "50% 100%")
            + part(0.65, rays, "50% 100%"))


def _heart(c: Ink) -> str:
    h = path("M500 800 C 180 600 130 430 190 310 C 250 190 420 190 500 330 C 580 190 750 190 810 310 C 870 430 820 600 "
             "500 800 Z", c.acc)
    sh = path("M500 330 C 580 190 750 190 810 310 C 870 430 820 600 500 800 Z", c.acc_d, extra='fill-opacity="0.45"')
    pulse = path("M60 520H330L380 420L450 640L520 360L590 560L630 520H940", stroke=c.paper, sw=24)
    pulse2 = path("M60 520H200M800 520H940", stroke=c.main, sw=24)
    return (part(0, circ(500, 500, 400, c.back)) + part(0.1, shadow(500, 220, c) + h + sh, "50% 60%")
            + part(0.45, pulse2 + pulse, "0% 50%"))


def _home_key(c: Ink) -> str:
    key = at(640, 800, 0.95, circ(0, 0, 88, c.acc) + circ(0, 0, 40, c.bg) + rect(76, -20, 230, 40, c.acc, 12)
             + rect(222, 10, 32, 60, c.acc, 8) + rect(272, 10, 32, 46, c.acc, 8), -14)
    trees = "".join(rect(x - 11, 740, 22, 122, c.main_d, 6) + ell(x, 690, 62, 96, c.leaf) + ell(x + 18, 700, 34, 74,
                                                                                               c.leaf_d,
                                                                                               'fill-opacity="0.6"')
                    for x in (92, 860))
    return (part(0, circ(460, 420, 340, c.back) + _cloud(800, 210, 0.7, c.back)) + part(0.15, shadow(460, 330, c)
            + trees) + part(0.3, _house(450, G, 500, c)) + part(0.62, key, "0% 50%"))


def _globe(c: Ink) -> str:
    g = circ(500, 480, 290, c.main)
    lines = "".join(ell(500, 480, rx, 290, "none", f'stroke="{c.main_l}" stroke-width="7" stroke-opacity="0.7"')
                    for rx in (100, 205)) + "".join(
        path(f"M{_n(500 - math.sqrt(290 ** 2 - dy ** 2))} {480 + dy}H{_n(500 + math.sqrt(290 ** 2 - dy ** 2))}",
             stroke=c.main_l, sw=7, extra='stroke-opacity="0.7"') for dy in (-150, 0, 150))
    land = (path("M330 330 C 380 270 470 280 480 330 C 490 380 420 390 410 440 C 400 480 350 480 320 440 C 296 400 304 360 "
                 "330 330 Z", c.leaf) + path("M560 440 C 640 410 720 440 716 520 C 712 600 640 640 600 690 C 570 640 580 "
                                              "590 550 550 C 524 510 520 460 560 440 Z", c.leaf))
    orbit = ell(500, 480, 420, 130, "none", f'stroke="{c.acc}" stroke-width="11" stroke-dasharray="3 25" '
                f'stroke-linecap="round" transform="rotate(-18 500 480)"')
    pins = "".join(circ(x, y, 30, c.acc) + circ(x, y, 12, c.paper) for x, y in ((112, 612), (890, 350), (500, 190)))
    stand = path("M360 832H640", stroke=c.main_d, sw=30) + path("M500 770V832", stroke=c.main_d, sw=26)
    return (part(0, circ(500, 480, 400, c.back)) + part(0.1, shadow(500, 220, c) + stand + g + land + lines, "50% 60%")
            + part(0.45, orbit, "50% 50%") + part(0.65, pins, "50% 50%"))


def _gears(c: Ink) -> str:
    return (part(0, circ(500, 480, 380, c.back)) + part(0.1, _gear(390, 420, 200, 12, c.main, c.bg), "50% 50%")
            + part(0.35, _gear(706, 610, 136, 9, c.acc, c.bg), "50% 50%")
            + part(0.55, _gear(372, 742, 98, 8, c.sec, c.bg), "50% 50%"))


def _megaphone(c: Ink) -> str:
    body = (path("M300 420 L 690 230 V 710 L 300 540 Z", c.main) + path("M300 480 L 690 470 V 710 L 300 540 Z", c.main_d,
                                                                      extra='fill-opacity="0.5"')
            + rect(196, 410, 124, 140, c.acc, 34) + rect(676, 206, 44, 528, c.main_l, 22)
            + path("M286 548 L 346 742 Q 352 764 330 768 L 286 776 Q 264 778 258 758 L 214 548 Z", c.acc_d))
    waves = "".join(path(f"M{780 + k * 56} {380 - k * 40}Q{850 + k * 66} 470 {780 + k * 56} {560 + k * 40}",
                         stroke=c.acc, sw=20) for k in range(3))
    bits = (circ(860, 200, 24, c.sec) + rect(120, 240, 48, 48, c.sec, 10, 'transform="rotate(18 144 264)"')
            + circ(110, 660, 18, c.acc) + circ(560, 150, 16, c.acc_l))
    return (part(0, circ(490, 480, 390, c.back)) + part(0.12, body, "0% 50%") + part(0.45, waves, "0% 50%")
            + part(0.65, bits, "50% 50%"))


def _chat(c: Ink) -> str:
    a = rect(110, 200, 540, 330, c.main, 64) + poly([(210, 510), (330, 510), (190, 640)], c.main) + "".join(
        rect(180, 286 + i * 62, w, 28, c.main_l, 14) for i, w in enumerate((380, 300, 200)))
    b = rect(420, 480, 470, 280, c.acc, 60) + poly([(690, 740), (800, 740), (830, 860)], c.acc) + "".join(
        circ(560 + i * 96, 620, 28, c.paper) for i in range(3))
    return part(0, circ(500, 480, 390, c.back)) + part(0.12, a, "0% 100%") + part(0.45, b, "100% 100%")


def _boat(c: Ink) -> str:
    def wave(y: float, amp: float, fill: str, ph: float) -> str:
        pts = [f"M-200 {_n(y)}"]
        for k in range(8):
            up = -amp if (k + int(ph)) % 2 == 0 else amp
            pts.append(f"q87 {_n(up * 1.8)} 175 0")
        return path(" ".join(pts) + f"V{G + 400}H-200Z", fill)
    hull = path("M300 616 H 700 C 690 700 630 736 560 736 H 430 C 360 736 312 690 300 616 Z", c.acc) + rect(
        300, 600, 400, 26, c.acc_d, 12)
    sails = (path("M500 150V606", stroke=c.line, sw=15) + path("M520 176 C 650 300 700 450 702 566 H 520 Z", c.paper)
             + path("M480 236 C 390 340 330 460 322 566 H 480 Z", c.main_l) + path("M500 150 L 584 176 L 500 206 Z", c.acc))
    house = (poly([(842, 664), (858, 330), (930, 330), (946, 664)], c.paper) + rect(850, 480, 88, 62, c.acc)
             + rect(846, 292, 96, 44, c.main_d, 8) + rect(862, 236, 64, 60, c.acc_l) + poly([(850, 240), (894, 186), (938, 240)],
                                                                                         c.main_d))
    beam = poly([(862, 250), (862, 284), (420, 150), (420, 40)], c.acc_l, 'fill-opacity="0.35"')
    sea = 'clip-path="url(#bnporthole)"'  # a round view: the water ends at its edge, never in a straight cut
    view = ('<defs><clipPath id="bnporthole"><circle cx="500" cy="500" r="450"/></clipPath></defs>'
            + circ(500, 500, 450, c.back))
    return part(0, view) + f"<g {sea}>" + (part(0.05, circ(250, 260, 90, mix(c.back, c.paper, 0.5))
            + _cloud(560, 120, 0.8, mix(c.back, c.paper, 0.4))) + part(0.1, beam + house)
            + part(0.2, wave(650, 34, c.sec_l, 0)) + part(0.35, at(0, 0, 1, sails + hull, 0)) + part(0.3, wave(
                716, 40, c.main, 1)) + part(0.42, wave(800, 34, c.main_d, 0))) + "</g>"


def _stairs(c: Ink) -> str:
    out = [part(0, circ(600, 400, 340, c.back))]
    for i in range(5):
        h = 110 + i * 112
        x = 90 + i * 168
        out.append(part(0.08 + i * 0.12, rect(x, G - h, 168, h, c.main if i % 2 else c.main_l) + rect(x, G - h, 168, 18,
                                                                                                    c.paper, 0,
                                                                                                    'fill-opacity="0.65"')
                        + _check(x + 84, G - h + 74, 32, c)))
    fl = path("M846 302V120", stroke=c.line, sw=12) + path("M848 122L968 164L848 208Z", c.acc)
    return "".join(out) + part(0.76, fl, "0% 100%")


def _target(c: Ink) -> str:
    rings = "".join(circ(480, 470, r, f) for r, f in ((330, c.main), (256, c.paper), (184, c.main), (112, c.paper),
                                                     (52, c.acc)))
    arrow = (path("M480 470L812 178", stroke=c.line, sw=17) + poly([(772, 214), (800, 96), (858, 156)], c.acc)
             + poly([(772, 214), (918, 178), (858, 156)], c.acc_d))
    legs = path(f"M330 740L250 {G}M630 740L710 {G}", stroke=c.main_d, sw=30)
    return (part(0, circ(480, 470, 410, c.back)) + part(0.1, shadow(480, 280, c) + legs + rings, "50% 50%")
            + part(0.55, arrow, "0% 100%"))


def _jar(c: Ink) -> str:
    glass = path("M300 280 H 700 V 330 C 770 360 790 410 790 470 V 770 Q 790 850 710 850 H 290 Q 210 850 210 770 V 470 C "
                 "210 410 230 360 300 330 Z", c.paper, extra='fill-opacity="0.62"')
    out, k = "", 0
    for r in range(4):
        n = 5 if r % 2 == 0 else 4
        for i in range(n):
            x = 500 + (i - (n - 1) / 2) * 106
            y = 794 - r * 90
            out += part(0.22 + r * 0.14, circ(x, y, 50, (c.acc, c.main, c.sec, c.leaf, c.acc_l)[(k * 2 + r) % 5])
                        + circ(x - 16, y - 18, 11, "#FFFFFF", 'fill-opacity="0.5"'))
            k += 1
    edge = path("M300 330 C 230 360 210 410 210 470 V 770 Q 210 850 290 850 H 710 Q 790 850 790 770 V 470 C 790 410 770 360 "
                "700 330", stroke=c.main_l, sw=14)
    lid = rect(276, 222, 448, 76, c.main, 22) + rect(276, 222, 448, 24, c.main_l, 12)
    return (part(0, circ(500, 500, 390, c.back)) + part(0.05, shadow(500, 300, c) + glass) + out + part(0.08, edge)
            + part(0.75, lid, "50% 0%") + part(0.5, path("M262 480V700", stroke="#FFFFFF", sw=20,
                                                        extra='stroke-opacity="0.55"')))


def _steady(c: Ink) -> str:
    """Several shapes in balance on one beam: a steadier mix."""
    beam = rect(130, 600, 740, 34, c.main_d, 17)
    items = (rect(170, 460, 140, 140, c.main, 18), circ(420, 522, 78, c.acc), poly([(520, 600), (606, 446), (692, 600)],
                                                                                 c.leaf),
             path("M730 600V520A62 62 0 0 1 854 520V600Z", c.sec), rect(205, 356, 104, 104, c.acc_l, 14),
             circ(422, 384, 58, c.sec_l))
    base = poly([(500, 634), (640, G), (360, G)], c.main)
    return (part(0, circ(500, 470, 370, c.back)) + part(0.08, shadow(500, 200, c) + base) + part(0.2, beam, "50% 100%")
            + "".join(part(0.3 + i * 0.09, s) for i, s in enumerate(items)))


def _checklist(c: Ink) -> str:
    board = rect(220, 150, 560, 710, c.main, 40) + rect(262, 214, 476, 604, c.paper, 18) + rect(
        390, 108, 220, 92, c.main_d, 24) + circ(500, 146, 20, c.acc)
    rows = "".join(part(0.3 + i * 0.13, _check(338, 312 + i * 122, 36, c) + rect(404, 298 + i * 122, 280 - (i % 2) * 74, 28,
                                                                                c.sec_l, 14), "0% 50%")
                   for i in range(4))
    pencil = at(822, 640, 1, rect(-26, -190, 52, 300, c.acc, 6) + rect(-26, -226, 52, 46, c.sec, 12)
                + poly([(-26, 110), (26, 110), (0, 176)], c.paper) + poly([(-9, 152), (9, 152), (0, 176)], c.line), 22)
    return (part(0, circ(500, 480, 400, c.back)) + part(0.08, shadow(500, 300, c) + board) + rows + part(0.8, pencil,
                                                                                                       "50% 100%"))


# ---- labelled diagrams (trading concepts): a schematic of the idea, never a chart of market data -----------------
def _candle_shape(x: float, top: float, bot: float, o: float, cl: float, w: float, c: Ink, up: bool) -> str:
    col, edge = (c.leaf, c.leaf_d) if up else (c.sec, c.sec_d)
    y0, y1 = min(o, cl), max(o, cl)
    return (rect(x - w * 0.06, top, w * 0.12, bot - top, edge, w * 0.05) + rect(x - w / 2, y0, w, y1 - y0, col, w * 0.08)
            + rect(x - w / 2, y0, w * 0.16, y1 - y0, "#FFFFFF", w * 0.06, 'fill-opacity="0.22"'))


def _candle(c: Ink) -> str:
    return (part(0, circ(500, 470, 390, c.back)) + part(0.05, shadow(500, 320, c))
            + part(0.15, _candle_shape(330, 130, 820, 700, 270, 170, c, True))
            + part(0.45, _candle_shape(670, 150, 840, 300, 690, 170, c, False)))


def _price_range(c: Ink) -> str:
    pts = [(90, 640), (200, 330), (290, 470), (380, 300), (500, 660), (590, 520), (690, 672), (800, 330), (910, 470)]
    d = "M" + " L".join(f"{_n(x)} {_n(y)}" for x, y in pts)
    band = lambda y, col: rect(60, y, 880, 92, col, 18, 'fill-opacity="0.34"')  # noqa: E731
    touch = "".join(circ(x, y, 19, c.acc) + circ(x, y, 8, c.paper) for x, y in (pts[1], pts[3], pts[4], pts[6], pts[7]))
    return (part(0, rect(60, 130, 880, 730, c.back, 34)) + part(0.12, band(256, c.sec)) + part(0.24, band(646, c.leaf))
            + part(0.4, path(d, stroke=c.main, sw=18)) + part(0.75, touch))


def _trend_average(c: Ink) -> str:
    # (centre x, high, low, open, close)
    bars = [(140, 650, 810, 780, 690), (235, 600, 770, 690, 640), (330, 590, 760, 640, 710), (425, 500, 730, 700, 540),
            (520, 430, 610, 540, 470), (615, 440, 620, 470, 580), (710, 330, 600, 570, 370), (805, 250, 430, 370, 290),
            (900, 200, 370, 290, 230)]
    body = "".join(part(0.12 + i * 0.06, _candle_shape(x, hi, lo, o, cl, 58, c, cl < o))
                   for i, (x, hi, lo, o, cl) in enumerate(bars))
    curve = "M100 838 C 260 790 400 742 520 660 S 760 520 920 400"
    return (part(0, rect(60, 130, 880, 730, c.back, 34)) + body
            + part(0.72, path(curve, stroke=c.paper, sw=26) + path(curve, stroke=c.acc, sw=15), "0% 100%"))


def _risk_reward(c: Ink) -> str:
    path_pts = "M110 560 L 250 640 L 350 575 L 450 470 L 540 520 L 660 380 L 760 420 L 880 230"
    return (part(0, rect(60, 130, 880, 730, c.back, 34))
            + part(0.15, rect(60, 190, 880, 370, c.leaf, 0, 'fill-opacity="0.30"'))
            + part(0.3, rect(60, 560, 880, 185, c.sec, 0, 'fill-opacity="0.40"'))
            + part(0.4, rect(60, 552, 880, 16, c.main, 8) + rect(60, 184, 880, 10, c.leaf_d, 5)
                   + rect(60, 741, 880, 10, c.sec_d, 5))
            + part(0.6, path(path_pts, stroke=c.main_d, sw=16, extra='stroke-dasharray="4 30"') + circ(110, 560, 24, c.acc)))


def _risk_slice(c: Ink) -> str:
    r, cx, cy = 300.0, 470.0, 500.0
    a0, a1 = math.radians(-28), math.radians(8)
    big = (f"M{_n(cx)} {_n(cy)} L{_n(cx + r * math.cos(a1))} {_n(cy + r * math.sin(a1))} A{_n(r)} {_n(r)} 0 1 1 "
           f"{_n(cx + r * math.cos(a0))} {_n(cy + r * math.sin(a0))} Z")
    ox, oy = cx + 56, cy - 10
    cut = (f"M{_n(ox)} {_n(oy)} L{_n(ox + r * math.cos(a0))} {_n(oy + r * math.sin(a0))} A{_n(r)} {_n(r)} 0 0 1 "
           f"{_n(ox + r * math.cos(a1))} {_n(oy + r * math.sin(a1))} Z")
    return (part(0, circ(500, 480, 400, c.back)) + part(0.05, shadow(500, 300, c))
            + part(0.15, path(big, c.main) + circ(cx, cy, 150, c.main_l, 'fill-opacity="0.35"'), "50% 50%")
            + part(0.6, path(cut, c.acc), "0% 50%"))


# ---- everyday trades: baking and food, training, shops, computers --------------------------------------------------
def _halo(c: Ink, y: float = 470, r: float = 370) -> str:
    return part(0, circ(500, y, r, c.back))


def _steam(x: float, y: float, h: float, fill: str) -> str:
    return path(f"M{_n(x)} {_n(y)}q{_n(-h * .28)} {_n(-h * .25)} 0 {_n(-h * .5)}t0 {_n(-h * .5)}", stroke=fill, sw=16)


def _loaf_shape(x: float, y: float, w: float, c: Ink) -> str:
    """A round loaf standing on ``y`` with three cuts."""
    h = w * 0.56
    body = path(f"M{_n(x - w / 2)} {_n(y - h * .3)}C{_n(x - w / 2)} {_n(y - h * 1.05)} {_n(x + w / 2)} {_n(y - h * 1.05)} "
                f"{_n(x + w / 2)} {_n(y - h * .3)}Q{_n(x + w / 2)} {_n(y)} {_n(x + w * .38)} {_n(y)}H{_n(x - w * .38)}Q"
                f"{_n(x - w / 2)} {_n(y)} {_n(x - w / 2)} {_n(y - h * .3)}Z", c.acc)
    base = path(f"M{_n(x - w / 2)} {_n(y - h * .3)}Q{_n(x)} {_n(y - h * .06)} {_n(x + w / 2)} {_n(y - h * .3)}Q"
                f"{_n(x + w / 2)} {_n(y)} {_n(x + w * .38)} {_n(y)}H{_n(x - w * .38)}Q{_n(x - w / 2)} {_n(y)} "
                f"{_n(x - w / 2)} {_n(y - h * .3)}Z", c.acc_d)
    cuts = "".join(path(f"M{_n(x + d * w - w * .07)} {_n(y - h * .4)}Q{_n(x + d * w - w * .02)} {_n(y - h * .66)} "
                        f"{_n(x + d * w + w * .09)} {_n(y - h * .74)}", stroke=c.paper, sw=w * 0.038)
                   for d in (-0.24, 0, 0.24))
    return body + base + cuts


def _loaf(c: Ink) -> str:
    board = rect(130, 806, 740, 54, c.main, 27) + rect(130, 806, 740, 18, c.main_l, 9)
    ear = path("M800 800C790 640 806 560 830 470", stroke=c.leaf_d, sw=10) + "".join(
        _leaf(806 + i * 5, 690 - i * 58, 66, a, c.leaf) for i in range(4) for a in (-52, 52))
    return (_halo(c) + part(0.08, shadow(500, 360, c) + board) + part(0.3, _loaf_shape(440, 808, 500, c))
            + part(0.55, ear) + part(0.7, "".join(_steam(x, 478, 150, c.sec) for x in (340, 440, 540)), "50% 100%"))


def _oven(c: Ink) -> str:
    box = rect(190, 200, 620, 660, c.main, 34) + rect(190, 200, 620, 124, c.main_d, 34) + rect(190, 290, 620, 34, c.main_d)
    knobs = "".join(circ(x, 262, 28, c.acc if x == 290 else c.paper) for x in (290, 390, 610, 710))
    door = rect(246, 372, 508, 410, c.main_d, 26) + rect(286, 440, 428, 296, c.acc_l, 18)
    glow = rect(286, 700, 428, 36, c.acc, 12, 'fill-opacity="0.6"') + rect(286, 690, 428, 12, c.main_d)
    return (_halo(c) + part(0.08, shadow(500, 340, c) + box + knobs) + part(0.28, door + glow
            + rect(300, 394, 400, 22, c.main_l, 11)) + part(0.5, _loaf_shape(500, 692, 280, c)))


def _bowl(c: Ink) -> str:
    dough = path("M250 520C270 380 390 350 480 376C580 322 742 386 752 520Z", c.paper) + path(
        "M330 470q60 -56 130 -34M560 440q58 -20 104 26", stroke=c.acc_l, sw=14)
    bowl = path("M190 510H810C806 690 690 806 610 826H390C310 806 194 690 190 510Z", c.main) + path(
        "M190 510H810Q808 552 800 588H200Q192 552 190 510Z", c.main_l) + rect(380, 822, 240, 38, c.main_d, 14)
    spoon = path("M640 470L800 190", stroke=c.acc_d, sw=36) + at(806, 170, 1, ell(0, 0, 46, 74, c.acc), 30)
    grains = "".join(circ(x, y, 9, c.acc) for x, y in ((150, 830), (112, 800), (176, 796), (862, 834), (900, 806)))
    return (_halo(c) + part(0.45, spoon, "30% 100%") + part(0.3, dough) + part(0.08, shadow(500, 300, c) + bowl)
            + part(0.65, grains))


def _starter(c: Ink) -> str:
    glass = rect(300, 260, 400, 600, c.paper, 56, 'fill-opacity="0.75"') + rect(
        300, 260, 400, 600, "none", 56, f'stroke="{c.main_l}" stroke-width="14"')
    fill = path("M312 470Q400 430 500 462T688 452V806Q688 848 646 848H354Q312 848 312 806Z", c.acc_l) + "".join(
        circ(x, y, q, c.paper) for x, y, q in ((390, 560, 24), (470, 640, 34), (590, 560, 28), (560, 740, 22),
                                               (400, 740, 18), (640, 670, 18), (500, 520, 14)))
    mark = rect(286, 640, 428, 22, c.sec_d, 8)
    lid = rect(276, 196, 448, 82, c.main, 24) + rect(276, 240, 448, 14, c.main_d)
    return (_halo(c) + part(0.08, shadow(500, 260, c) + glass) + part(0.3, fill) + part(0.5, mark, "0% 50%")
            + part(0.2, lid, "50% 0%"))


def _dumbbell(c: Ink) -> str:
    def one(x: float, y: float, s: float, a: str, b: str) -> str:
        return at(x, y, s, rect(-150, -20, 300, 40, c.main_l, 12) + "".join(
            rect(k * 170 - 36, -118, 72, 236, a, 20) + rect(k * 236 - 28, -84, 56, 168, b, 18) for k in (-1, 1)))
    ball = circ(742, 650, 150, c.sec) + path("M612 590Q742 520 872 590M600 690Q742 780 884 690", stroke=c.sec_d, sw=12)
    return (_halo(c) + part(0.08, shadow(500, 390, c)) + part(0.2, ball) + part(0.4, one(400, 724, 1.15, c.main, c.main_d))
            + part(0.6, rect(300, 712, 200, 24, c.acc, 12)))


def _mat(c: Ink) -> str:
    mat = path("M120 860L250 760H800L880 860Z", c.main) + path("M190 830L286 778H770", stroke=c.main_l, sw=10)
    roll = circ(812, 780, 80, c.main_d) + circ(812, 780, 52, c.main_l) + circ(812, 780, 26, c.main_d)
    bottle = rect(300, 480, 130, 300, c.sec, 40) + rect(326, 420, 78, 74, c.sec_d, 14) + rect(300, 590, 130, 84, c.paper)
    towel = rect(500, 690, 220, 40, c.acc, 18) + rect(500, 734, 220, 40, c.acc_l, 18)
    sun = circ(640, 380, 96, c.acc_l) + "".join(at(640, 380, 1, rect(-9, -170, 18, 48, c.acc, 9), a) for a in range(0, 360, 45))
    return (_halo(c) + part(0.2, sun, "50% 50%") + part(0.08, shadow(500, 400, c) + mat + roll) + part(0.42, bottle)
            + part(0.6, towel))


def _plate(c: Ink) -> str:
    plate = circ(500, 520, 300, c.paper) + circ(500, 520, 300, "none", f'stroke="{c.main_l}" stroke-width="12"') + circ(
        500, 520, 214, c.bg)
    food = path("M500 520V330A190 190 0 0 1 664 615Z", c.acc) + path("M500 520L664 615A190 190 0 0 1 336 615Z", c.leaf) + path(
        "M500 520L336 615A190 190 0 0 1 500 330Z", c.sec)
    fork = rect(92, 420, 26, 400, c.main, 13) + "".join(rect(x, 260, 16, 150, c.main, 8) for x in (66, 97, 128)) + rect(
        66, 390, 78, 40, c.main, 18)
    knife = rect(884, 520, 26, 300, c.main, 13) + path("M884 540V270Q940 330 926 540Z", c.main_l)
    return _halo(c, 500, 400) + part(0.08, plate, "50% 50%") + part(0.35, food, "50% 50%") + part(0.55, fork + knife)


def _shop(c: Ink) -> str:
    front = rect(180, 420, 640, 440, c.paper, 10) + rect(240, 560, 220, 300, c.main, 10) + circ(432, 716, 12, c.acc) + rect(
        510, 560, 250, 190, c.sec_l, 10) + rect(510, 750, 250, 26, c.main_l, 6)
    awn = "".join(path(f"M{150 + i * 100} 300H{250 + i * 100}V430Q{200 + i * 100} 486 {150 + i * 100} 430Z",
                       c.acc if i % 2 == 0 else c.paper) for i in range(7))
    sign = rect(150, 240, 700, 66, c.main_d, 14)
    pots = _plant(850, 800, 120, c, 3) + _pot(850, 800, 84, 60, c)
    return (_halo(c) + part(0.08, shadow(500, 400, c) + front) + part(0.35, sign + awn, "50% 0%") + part(0.55, pots)
            + part(0.65, rect(566, 690, 60, 60, c.acc, 8) + rect(650, 660, 60, 90, c.leaf, 8)))


def _laptop(c: Ink) -> str:
    screen = rect(210, 260, 580, 420, c.main_d, 28) + rect(240, 290, 520, 360, c.paper, 12)
    page = rect(280, 330, 200, 28, c.main, 14) + "".join(rect(280, 390 + i * 44, 210 - (i % 2) * 50, 16, c.sec, 8)
                                                          for i in range(5)) + rect(530, 330, 190, 170, c.acc_l, 12)
    play = circ(625, 415, 46, c.acc) + poly([(610, 390), (610, 440), (652, 415)], c.paper) + rect(530, 530, 190, 60, c.sec, 12)
    base = path("M130 690H870L910 800Q914 832 880 832H120Q86 832 90 800Z", c.main) + rect(410, 700, 180, 20, c.main_d, 10)
    cup = rect(812, 560, 96, 128, c.acc, 16) + path("M908 590q52 0 52 36t-52 36", stroke=c.acc, sw=16)
    return (_halo(c) + part(0.08, shadow(500, 420, c) + screen + base) + part(0.35, page) + part(0.5, play, "50% 50%")
            + part(0.65, cup))


DIAGRAM_NOTE = "Diagram is a schematic of the idea, not market data."
# scene -> labels: (text, x, y, anchor, (line from, line to) or None) in the 1000 x 1000 space
CALLOUTS: dict[str, tuple[tuple[str, float, float, str, tuple[float, float, float, float] | None], ...]] = {
    "candle": (("High", 205, 145, "end", (218, 132, 312, 132)), ("Close", 205, 286, "end", (218, 272, 240, 272)),
               ("Open", 205, 716, "end", (218, 700, 240, 700)), ("Low", 205, 834, "end", (218, 820, 312, 820)),
               ("Open", 795, 316, "start", (760, 302, 782, 302)), ("Close", 795, 706, "start", (760, 690, 782, 690))),
    "price_range": (("Resistance area", 500, 226, "middle", None), ("Support area", 500, 806, "middle", None)),
    "trend_average": (("Price", 700, 262, "end", (712, 250, 772, 262)), ("Moving average", 690, 742, "start", (682, 726, 640, 600))),
    "risk_reward": (("Planned gain", 90, 246, "start", None), ("Entry level", 90, 536, "start", None),
                    ("Planned loss", 90, 718, "start", None)),
    "risk_slice": (("Kept aside", 400, 512, "middle", None), ("At risk", 930, 350, "end", (872, 366, 826, 440)))}
DIAGRAMS = frozenset(CALLOUTS)
CALLOUT_PX = 40.0  # in the 1000 space; dropped when the picture is too small to read them


def _callouts(scene: str, c: Ink, k: float) -> str:
    out = []
    dark_ink = c.main_d if contrast(c.main_d, c.bg) >= contrast(c.paper, c.bg) else c.paper
    for text, x, y, anchor, line in CALLOUTS.get(scene, ()):
        ink = c.paper if text == "Kept aside" else dark_ink
        ink = ink if text != "Kept aside" or contrast(ink, c.main) >= 3 else c.line
        if line:
            out.append(f'<line x1="{_n(line[0])}" y1="{_n(line[1])}" x2="{_n(line[2])}" y2="{_n(line[3])}" '
                       f'stroke="{dark_ink}" stroke-width="5" stroke-linecap="round"/>')
        out.append(f'<text x="{_n(x)}" y="{_n(y)}" text-anchor="{anchor}" data-callout="1" style="font-family:'
                   f"'BN Sans','BN Fallback';font-size:{_n(CALLOUT_PX)}px;font-weight:680;paint-order:stroke\" "
                   f'fill="{ink}" stroke="{c.main if text == "Kept aside" else c.bg}" stroke-width="9" '
                   f'stroke-linejoin="round">{text}</text>')
    return f'<g data-anim="appear" data-at="0.9">{"".join(out)}</g>' if out else ""


SCENES: dict[str, Callable[[Ink], str]] = {
    "candle": _candle, "price_range": _price_range, "trend_average": _trend_average, "risk_reward": _risk_reward,
    "risk_slice": _risk_slice,
    "growth": _growth, "shrinking_basket": _shrink, "umbrella": _umbrella, "leaky_tank": _leaky, "baskets": _baskets,
    "one_basket": _one_basket, "summit": _summit, "scale": _scale, "hourglass": _hourglass, "shield": _shield,
    "magnifier": _magnifier, "calendar": _calendar, "signpost": _signpost, "compass": _compass, "circuit": _circuit,
    "bulb": _bulb, "heart": _heart, "home_key": _home_key, "globe": _globe, "gears": _gears, "megaphone": _megaphone,
    "chat": _chat, "boat": _boat, "stairs": _stairs, "target": _target, "jar": _jar, "steady": _steady,
    "checklist": _checklist, "loaf": _loaf, "oven": _oven, "bowl": _bowl, "starter": _starter, "dumbbell": _dumbbell,
    "mat": _mat, "plate": _plate, "shop": _shop, "laptop": _laptop}
LABELS: dict[str, str] = {
    "candle": "two price candles with their parts", "price_range": "a price line moving between two areas",
    "trend_average": "price candles above a smoothed average line", "risk_reward": "a planned gain area above a smaller "
    "planned loss area", "risk_slice": "a circle with one small part moved out",
    "growth": "plants growing taller on rising steps", "shrinking_basket": "a shopping basket that shrinks inside its "
    "old outline", "umbrella": "an umbrella over a house in the rain", "leaky_tank": "a full tank beside one that drips "
    "away", "baskets": "eggs shared between three baskets", "one_basket": "every egg in one tilting basket",
    "summit": "a marked trail to a summit flag", "scale": "a balance with different weights", "hourglass":
    "an hourglass with a plant growing in it", "shield": "a shield that holds off fragments", "magnifier":
    "a magnifier over documents", "calendar": "a calendar with marked days and a clock", "signpost": "a signpost at a "
    "fork in the road", "compass": "a compass", "circuit": "a chip with connected nodes", "bulb": "a bulb above an open "
    "book", "heart": "a heart with a pulse line", "home_key": "a house and its key", "globe": "a globe with connected "
    "places", "gears": "interlocking gears", "megaphone": "a megaphone", "chat": "a conversation", "boat": "a sailing "
    "boat on waves near a lighthouse", "stairs": "steps completed one by one", "target": "a target with an arrow in its "
    "centre", "jar": "a jar filled layer by layer", "steady": "different shapes balanced on one beam", "checklist":
    "a clipboard with checked items", "loaf": "a fresh round loaf on a board", "oven": "bread baking in an oven",
    "bowl": "dough in a mixing bowl", "starter": "a jar of bubbling starter", "dumbbell": "training weights and a ball",
    "mat": "a training mat with a bottle and a towel", "plate": "a balanced plate", "shop": "a small shop front",
    "laptop": "a laptop with an open page"}

# word patterns -> scene, most specific first (a unit's own words decide before the topic's)
_WORDS: tuple[tuple[str, str], ...] = (
    (r"candle", "candle"), (r"support (and|or|area|level|zone)|resistance", "price_range"),
    (r"moving average|trend (line|following)|smooth", "trend_average"),
    (r"risk.?(and|/|to|versus|vs)?.?reward|planned (gain|loss)", "risk_reward"),
    (r"position siz|at risk on|risk per trade", "risk_slice"),
    (r"\bstarter\b|levain|ferment|\byeast\b", "starter"), (r"\bovens?\b|\bsteam\b|preheat|\bcrust", "oven"),
    (r"\bdough\b|knead|\bflour\b|batter|whisk|hydration", "bowl"),
    (r"\bloa(f|ves)\b|\bbread\b|\bbak(e|es|er|ers|ery|ing)\b|sourdough|\bcrumb\b|pastr", "loaf"),
    (r"warm(ing)?.?up|stretch|\byoga\b|rest days?|\brecover|mobility|between sessions", "mat"),
    (r"squat|push.?up|dumbbell|\bworkouts?\b|strength|repetitions?|\bgym\b|fitness|exercis", "dumbbell"),
    (r"\bmeals?\b|\bfood\b|nutrition|recipe|\bcook|\bdiet\b|protein|restaurant|\bmenu\b", "plate"),
    (r"\bshops?\b|\bstore\b|small business|retail|storefront|customers?\b", "shop"),
    (r"laptop|website|online class|webinar|web page|\bblog\b", "laptop"),
    (r"concentrat|single (stock|asset|bet)|one (asset|investment|outcome)|same stocks|overlap", "one_basket"),
    (r"diversif|different (kinds of )?assets|asset types?|spread (money|risk|across)", "baskets"),
    (r"rebalanc|asset allocation|\bmix\b|offset each other", "steady"),
    (r"inflation|buying power|purchasing power|prices? (rise|rising|compound)|what it buys|costs? of living|"
     r"idle cash|loses ground", "shrinking_basket"),
    (r"expense ratio|yearly cost|\bfees?\b|\bcosts?\b|exit load|charges?\b", "leaky_tank"),
    (r"emergency|contingency|safety net|insurance|without warning|unexpected|sudden bill", "umbrella"),
    (r"buffer|savings?\b|set aside|reachable|\bfund\b.*(month|step)|refill", "jar"),
    (r"compound|\bsip\b|grow(s|th|ing)?\b|sustain|step up|early", "growth"),
    (r"volatil|swings?|market (move|moves|fall|crash)|bad year|ups and downs|drawdown|steadier|headlines", "boat"),
    (r"stop.?loss|risk management|protect|secur|cyber|privacy|fraud|scam|compliance", "shield"),
    (r"trade.?off|weigh|compare|versus|\bvs\b|balance", "scale"),
    (r"checklist|\bchecks?\b|before you (start|invest|buy)", "checklist"),
    (r"in steps|step by step|month by month|habit|one step|build it", "stairs"),
    (r"\bgoals?\b|retire|milestone|destination|long.?term plan", "summit"),
    (r"target|objective|price it|focus", "target"),
    (r"review|once a year|schedul|yearly|calendar|deadline|routine|\bdate\b", "calendar"),
    (r"\btime\b|patien|horizon|years? away|wait|delay", "hourglass"),
    (r"read the documents|documents?|research|analy[sz]|evidence|report|audit|due diligence|data\b", "magnifier"),
    (r"choos|choice|option|decision|decide|which (one|plan)|plans? can differ", "signpost"),
    (r"strateg|plan\b|planning|direction|navigate|principle", "compass"),
    (r"forex|currenc|global|world|international|export|trade war|geopolit|econom", "globe"),
    (r"\bai\b|artificial intelligence|software|technolog|chip|algorithm|machine learning|digital|cloud|automation tool",
     "circuit"),
    (r"health|medic|patient|clinic|doctor|wellness|heart", "heart"),
    (r"real estate|property|\bhomes?\b(?! (work|bak|train|session|practice|office|cook|studio))|\bhouses?\b|\brent|mortgage|housing",
     "home_key"),
    (r"automat|process|workflow|system|operat|efficien", "gears"),
    (r"launch|announce|offer|promot|introduc|new arrival|event", "megaphone"),
    (r"question|community|feedback|conversation|communicat|support|answer", "chat"),
    (r"learn|educat|course|student|lesson|explain|concept|basics|understand|idea|tip", "bulb"),
    (r"market|invest|trading|trader", "boat"),
)
_COMPILED = tuple((re.compile(p, re.I), s) for p, s in _WORDS)


def match_scene(text: str) -> str | None:
    for rx, scene in _COMPILED:
        if rx.search(text or ""):
            return scene
    return None


# the pictures that tell a playbook topic, the leading one first
TOPIC_SETS: dict[str, tuple[str, ...]] = {
    "sip_compounding": ("growth", "hourglass", "calendar", "jar", "stairs", "boat"),
    "inflation": ("shrinking_basket", "hourglass", "jar", "compass", "target", "calendar"),
    "emergency_fund": ("umbrella", "jar", "stairs", "shield", "checklist"),
    "expense_ratio": ("leaky_tank", "magnifier", "scale", "signpost", "hourglass", "checklist"),
    "diversification": ("baskets", "one_basket", "steady", "boat", "calendar", "scale"),
    "goal_planning": ("summit", "target", "calendar", "stairs", "compass", "hourglass"),
    "candlesticks": ("candle", "magnifier", "hourglass", "trend_average", "checklist", "compass"),
    "support_resistance": ("price_range", "magnifier", "candle", "scale", "checklist", "compass"),
    "moving_average": ("trend_average", "hourglass", "compass", "magnifier", "checklist", "candle"),
    "risk_reward": ("risk_reward", "scale", "target", "shield", "checklist", "stairs"),
    "position_sizing": ("risk_slice", "shield", "stairs", "scale", "checklist", "target")}


# pictures that suit any subject, for a client's own script whose words name nothing that can be drawn
NEUTRAL = ("stairs", "bulb", "target", "checklist", "compass", "signpost")


def scenes_for(topic: str, units: list[tuple[str, str]], *, topic_key: str = "", hint: str = "") -> list[str | None]:
    """One scene per unit. ``units``: ``(role, own text)``. The opening unit shows the topic; the others show what they
    say, within the topic's own set of pictures when it has one. A picture repeats only when nothing else fits, and
    never next to itself."""
    known = TOPIC_SETS.get(topic_key, ())
    lead = known[0] if known else match_scene(topic) or match_scene(hint)
    out: list[str | None] = []
    for i, (role, text) in enumerate(units):
        own = [s for rx, s in _COMPILED if rx.search(text)]
        if known:
            own = [s for s in own if s in known]
        cands = [lead, *own, *known] if i == 0 else [*(["checklist"] if role == "checklist" else []), *own, *known, lead]
        if i and not known and lead:  # the closing unit returns to the subject; the points between vary
            cands = [*(x for x in own if x != lead), *NEUTRAL, lead] if role != "takeaway" else [lead, *own, *NEUTRAL]
            if role == "takeaway" and lead != out[-1]:
                out.append(lead)
                continue
        cands = [x for x in dict.fromkeys(cands) if x]
        used = {x for x in out if x}
        out.append(next((x for x in cands if x not in used), None)
                   or next((x for x in cands if x != out[-1]), None) or (cands[0] if cands else None))
    return out


def another(scene: str | None, seed: int, *, topic_key: str = "") -> str | None:
    """The picture of a repair attempt: another one of the topic's own set (``seed`` 0 keeps it)."""
    known = TOPIC_SETS.get(topic_key, ())
    if not seed or scene not in known:
        return scene
    return known[(known.index(scene) + seed) % len(known)]


def spots_for(texts: list[str], *, topic_key: str = "") -> list[str | None]:
    """Small pictures for the parts of one design: every part its own matching picture, or none at all (numbers are
    clearer than a repeated picture)."""
    known = TOPIC_SETS.get(topic_key, ())
    out: list[str | None] = []
    for t in texts:
        own = [s for rx, s in _COMPILED if rx.search(t) and s not in out]
        out.append(next((s for s in own if s in known), None) or (own[0] if own else None))
    return out if all(out) else []


# ---- a scene in a box --------------------------------------------------------------------------------------------
def scene_svg(scene: str, palette: Palette, w: float, h: float, *, size: float | None = None, cx: float = 0.5,
              ground: float | None = None, backdrop: bool = True, callouts: bool = False) -> str:
    """The scene drawn for a ``w`` x ``h`` box. ``size``: side of the picture (default: fitted); ``cx``: its centre
    across the box; ``ground``: where its ground line sits (share of the height; default: the picture is centred).
    ``backdrop=False``: the objects only, on a transparent field. ``callouts``: a diagram's labels, when they can be
    read at this size."""
    c = ink_for(palette)
    size = size or min(w, h) * 0.96
    x = w * cx - size / 2
    y = (h - size) / 2 if ground is None else h * ground - size * G / 1000
    k = size / 1000
    gy = y + G * k
    back = ""
    if backdrop:
        back = f'<rect width="{_n(w)}" height="{_n(h)}" fill="{c.bg}"/>'
        if h - gy > 1:
            back += f'<rect y="{_n(gy)}" width="{_n(w)}" height="{_n(h - gy + 1)}" fill="{c.back}"/>'
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {_n(w)} {_n(h)}" width="{_n(w)}" height="{_n(h)}" '
            f'preserveAspectRatio="xMidYMid meet" role="img" aria-label="{LABELS[scene]}" data-scene="{scene}">{back}'
            f'<g transform="translate({_n(x)} {_n(y)}) scale({k:.4f})">{SCENES[scene](c)}'
            f'{_callouts(scene, c, k) if callouts else ""}</g></svg>')


__all__ = ["CALLOUTS", "DIAGRAMS", "DIAGRAM_NOTE", "Ink", "LABELS", "SCENES", "VERSION", "another", "ink_for", "match_scene", "scene_svg", "TOPIC_SETS", "scenes_for", "spots_for"]
