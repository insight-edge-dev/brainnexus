"""Directed stills: YouTube thumbnails and feed graphics built like posters (Mission 44, beyond RC4; sandbox, pre-T00).

Used only when a piece is directed (a unit names its treatment, diagram or setting, or the words come from a finished
production script); every other piece keeps the layouts of ``layouts``, ``photo`` and ``cards``.

* ``environment``  a branded place made of CSS and SVG only (depth, light, soft shapes of the category), also for videos;
* ``short_line``   the 2 to 5 words of a thumbnail: whole words of the approved copy, never a new claim;
* ``cut_presenter`` a presenter's frame in a shape that ends in light instead of a rectangle on a slide;
* ``direct``       turns a finished ``PageSpec`` into a directed one; ``layouts`` then draws it with ``page``.

Everything that is drawn stands in the ``artwork`` layer in its own order (place, presenter, diagram, shade); panels and
pills are ``surface``, words are ``typography``. The required notice keeps its full approved wording and a readable size.
"""

from __future__ import annotations

import hashlib
import io
import itertools
import math
import random
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import language as lang
from brain_nexus.media.creative import logo as LG
from brain_nexus.media.creative.html import PageSpec, _aspect, _box, _px, _t, _u
from brain_nexus.media.creative.palette import Palette, contrast, derive_palette, ensure_contrast, from_hls, hls, luminance, mix

FAMILY = "directed_still"
COMPOSITIONS = ("summit", "panel", "diagonal")  # feed graphics; "photo" when a picture is given
THUMB_WORDS = (2, 5)
W_PANEL = 0.418  # where the points beside the sheet of a square end
LEAST = 0.36  # the visual of a graphic is at least so tall, as a share of the page's width
SCRIPT = "production-run:"
FINE = H.NOTICE_MIN_PX  # fine print of a graphic at the 1080 reference: the least size of a required notice

Box = tuple[float, float, float, float]


# ---- colours ------------------------------------------------------------------------------------------------------
def stage_palette(p: Palette, dark: bool) -> Palette:
    """The brand's palette for a poster: a deep or a bright field with the brand's hue and an accent with full strength."""
    base = derive_palette(p.source_palette, "brand_dark" if dark else "brand_light")
    hp, ha = hls(base.primary), hls(base.source_palette.get("accent", base.accent))
    if dark:
        bg = from_hls(hp[0], 0.075, min(0.7, max(0.35, hp[2])))
        accent = ensure_contrast(from_hls(ha[0], max(0.56, ha[1]), max(ha[2], 0.82) if ha[2] > 0.12 else ha[2]), bg, 5.0)[0]
        data0 = ensure_contrast(from_hls(hp[0], 0.66, min(0.85, max(0.5, hp[2]))), bg, 4.5)[0]
        surface = from_hls(hp[0], 0.145, min(0.55, hp[2]))
        ink, display = "#EEF3F8", "#FFFFFF"
    else:
        bg = mix(from_hls(hp[0], 0.95, min(0.6, hp[2])), "#FFFFFF", 0.25)
        accent, data0, surface = ensure_contrast(base.source_palette.get("accent", base.accent), bg, 3.2)[0], base.data[0], "#FFFFFF"
        ink, display = ensure_contrast(mix(base.ink, base.primary, 0.3), bg, 7)[0], ensure_contrast(from_hls(hp[0], 0.16, min(0.7, hp[2])), bg, 9)[0]
    return base.model_copy(update={
        "background": bg, "surface": surface, "ink": ink, "display": display, "accent": accent,
        "ink_muted": ensure_contrast(mix(ink, bg, 0.22), bg, 5.5)[0], "surface_ink": ink,
        "on_accent": "#0B0F14" if contrast("#0B0F14", accent) >= contrast("#FFFFFF", accent) else "#FFFFFF",
        "data": (data0, accent, *(ensure_contrast(c, bg, 3.0)[0] for c in base.data[2:])), "rule": mix(ink, bg, 0.75)})


# ---- the place ----------------------------------------------------------------------------------------------------
_KIN = (("shelter", r"insur"),
        ("markets", r"financ|forex|trad|invest|market|bank|crypto|fund|account|econom"),
        ("lanes", r"fitness|sport|gym|running"),
        ("table", r"food|bak|restaurant|cook|nutrition|cafe"),
        ("care", r"health|medic|clinic|dental|hospital|wellness|pharma|yoga|beauty"),
        ("hills", r"travel|touris|hospitality|outdoor|agri|farm"),
        ("city", r"real.?estate|propert|construct|architect|interior|hous|hotel"),
        ("shelves", r"educat|school|teach|learn|course|student|librar"),
        ("goods", r"retail|shop|store|e.?commerce|fashion"),
        ("grid", r"tech|software|\bai\b|\bit\b|saas|data|cloud|cyber|automat|manufact|engineer|logistic|electr"))


def kin(category: str) -> str:
    """The family of places a category belongs to; "open" for anything unknown (never a market by default)."""
    c = category.casefold().replace("_", " ")
    return next((k for k, pat in _KIN if re.search(pat, c)), "open")


# (primary, accent) of a brand that has given no colours of its own: they come from what it does, not from one house style
_HOUSE = {"care": ("#0E5560", "#F2765A"), "city": ("#33414F", "#D9713C"), "shelves": ("#38308A", "#F5B921"), "grid": ("#123A78", "#16B8D4"),
          "table": ("#6E2B20", "#F0A02E"), "goods": ("#5B2350", "#F0628F"), "lanes": ("#23303A", "#9CCB19"), "hills": ("#11574F", "#F29A38"),
          "shelter": ("#1B4166", "#35B48C")}


def house_palette(p: Palette, category: str) -> Palette:
    """The brand's own palette where it has one; else the colours of its category."""
    from brain_nexus.agents.central_brain.skills_creative import SANDBOX_STYLE

    own, plain = p.source_palette, SANDBOX_STYLE["palette"]
    if (new := _HOUSE.get(kin(category))) is None or any(own.get(k, plain[k]).upper() != plain[k].upper() for k in ("primary", "secondary", "accent")):
        return p
    return derive_palette({**own, "primary": new[0], "secondary": mix(new[0], "#FFFFFF", 0.3), "accent": new[1]}, p.scheme)


# ---- what a scene says, and the place it is said in -----------------------------------------------------------------
SENSES = ("level", "measure", "danger", "growth", "close")
_SENSE_OF = {"candles_stop": "level", "trend_range": "level", "risk_plan": "level", "checklist_ticks": "level", "position_size": "measure",
             "stop_distance": "measure", "leverage": "measure", "share_ring": "measure", "compare_bars": "measure", "risk_budget": "measure",
             "stop_moved": "danger", "growth_curve": "growth", "steps_flow": "growth", "timeline_path": "growth"}
_SAYS = (("danger", re.compile(r"\b(danger|mistake|warn|lose|loses|losing|loss|losses|damage|penalt|fraud|scam|fail|debt|too (much|late|fast)|raises? the risk|risk(s|ier|y)?)\w*\b|नुकसान|जोखिम|ग़?लत|खतर|ख़तर", re.I)),
         ("measure", re.compile(r"\b(calculat|measur|per ?cent|cost|price|amount|size|divid|compar|budget|number|minute|hour|how (much|many))\w*\b|\d|हिसाब|कीमत|प्रतिशत|कितना|कितने", re.I)),
         ("growth", re.compile(r"\b(grow|improv|increas|build|better|progress|learn|practi[cs]e|habit|stronger|save|every day|step)\w*\b|बढ़|बेहतर|सीख|रोज़", re.I)))


def sense_of(diagram: str, text: str, index: int, n: int) -> str:
    """What a scene states: a limit, a calculation, a danger, a rise or the end; "": the subject itself. The place behind
    it says the same, so a piece never plays in front of one wallpaper."""
    if index == 0:
        return ""
    if index == n - 1:
        return "close"
    text = re.sub(r"stop[- ]?loss(es)?|loss limit|स्टॉप[- ]?लॉस", "", text, flags=re.I)
    said = next((k for k, pat in _SAYS if pat.search(text)), "")
    if diagram in ("leverage", "risk_budget") and said == "danger" and re.search(r"\b(loss|lose|losses|loses)\b|नुकसान", text, re.I):
        return "danger"
    return _SENSE_OF.get(diagram) or said or ("level" if index % 2 else "growth")


def _f(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


def environment(category: str, palette: Palette, w: int, h: int, dark: bool = True, seed: str | int = "", calm: bool = False, sense: str = "") -> str:
    """``sense``: what is said here (``SENSES``) changes light and ground. ``calm``: only the field, the floor and the light, for a page whose own drawing must not compete with shapes.
    A branded place without any word, number or real data in it: a deep field, a floor with perspective, the soft
    shapes of the category far behind and close in front, and light. One SVG of ``w`` x ``h``; same input, same place."""
    k = kin(category)
    p = palette if (luminance(palette.background) < 0.2) == dark else stage_palette(palette, dark)
    r = random.Random(int(hashlib.sha256(f"{k}|{seed}".encode()).hexdigest()[:12], 16))
    i = "e" + hashlib.sha256(f"{k}|{seed}|{w}|{h}|{dark}|{p.background}{"|calm" if calm else ""}{sense and "|" + sense}".encode()).hexdigest()[:6]
    m = float(min(w, h))
    hue = hls(p.primary)
    if dark:
        top, low, line = from_hls(hue[0], 0.115, min(0.75, max(0.4, hue[2]))), from_hls(hue[0], 0.035, min(0.7, max(0.35, hue[2]))), from_hls(hue[0], 0.62, 0.7)
        body, light, glow_o, shape_o = from_hls(hue[0], 0.42, min(0.8, max(0.5, hue[2]))), p.accent, 0.34, 0.42
    else:
        top, low, line = "#FFFFFF", mix(p.background, p.primary, 0.16), mix(p.primary, "#FFFFFF", 0.35)
        body, light, glow_o, shape_o = mix(p.primary, "#FFFFFF", 0.45), p.accent, 0.2, 0.3
    if sense == "danger":  # red light from below, the ground gives way
        light = from_hls(0.0, 0.52 if dark else 0.62, 0.78)
        top, low, glow_o = (mix(top, "#1A0509", 0.55), "#1B0408", 0.5) if dark else ("#FFFFFF", mix(p.background, light, 0.22), 0.34)
        body, line = mix(body, light, 0.45), mix(line, light, 0.5)
    elif sense == "measure":  # the light of a drawing board
        light = mix(line, "#FFFFFF", 0.35) if dark else mix(p.primary, "#FFFFFF", 0.5)
        top, low = (from_hls(hue[0], 0.17, min(0.7, max(0.4, hue[2]))), from_hls(hue[0], 0.085, min(0.7, max(0.35, hue[2])))) if dark else ("#FFFFFF", mix(p.background, p.primary, 0.09))
    side = 1 if r.random() < 0.5 else -1
    gx = w * (0.5 + side * 0.34)
    hy = h * r.uniform(0.6, 0.68)  # the horizon
    if sense in ("level", "close"):
        hy, gx = h * (0.7 if sense == "close" else 0.645 if calm and h > 1.4 * w else 0.56), w * 0.5  # below a diagram and its caption, not through them
    elif sense == "growth":
        gx = w * (0.9 if side > 0 else 0.1)
    d = [f'<linearGradient id="{i}g" x1="0" y1="0" x2="0.35" y2="1"><stop offset="0" stop-color="{top}"/><stop offset="1" stop-color="{low}"/></linearGradient>',
         f'<radialGradient id="{i}a"><stop offset="0" stop-color="{light}" stop-opacity="{glow_o}"/><stop offset="0.5" stop-color="{light}" stop-opacity="{glow_o * 0.32:.3f}"/><stop offset="1" stop-color="{light}" stop-opacity="0"/></radialGradient>',
         f'<radialGradient id="{i}b"><stop offset="0" stop-color="{body}" stop-opacity="{0.6 if dark else 0.35}"/><stop offset="1" stop-color="{body}" stop-opacity="0"/></radialGradient>',
         f'<linearGradient id="{i}s" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#FFFFFF" stop-opacity="0"/><stop offset="0.5" stop-color="{mix(line, "#FFFFFF", 0.5)}" stop-opacity="{0.17 if dark else 0.8}"/><stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/></linearGradient>',
         f'<linearGradient id="{i}f" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity="0"/><stop offset="0.45" stop-color="#fff" stop-opacity="0.75"/><stop offset="1" stop-color="#fff" stop-opacity="0.35"/></linearGradient>',
         f'<mask id="{i}m" maskUnits="userSpaceOnUse" x="0" y="0" width="{w}" height="{h}"><rect x="0" y="{_f(hy)}" width="{w}" height="{_f(h - hy)}" fill="url(#{i}f)"/></mask>',
         *(f'<filter id="{i}{n}" x="-20%" y="-{e}%" width="140%" height="{100 + 2 * e}%"><feGaussianBlur stdDeviation="{_f(m * v)}"/></filter>' for n, v, e in (("1", 0.006, 20), ("2", 0.022, 20), ("3", 0.03, 120)))]  # "3" also blurs a flat band
    out = [f'<rect width="{w}" height="{h}" fill="url(#{i}g)"/>',
           f'<ellipse cx="{_f(w - gx)}" cy="{_f(h * 0.1)}" rx="{_f(w * 0.62)}" ry="{_f(h * 0.6)}" fill="url(#{i}b)"/>',
           f'<ellipse cx="{_f(gx)}" cy="{_f(hy)}" rx="{_f(max(w, h) * 0.5)}" ry="{_f(m * 0.46)}" fill="url(#{i}a)"/>']
    far, near = _shapes(k, r, w, h, hy, body, light, line)
    if not calm and sense not in ("measure", "close"):
        out.append(f'<g filter="url(#{i}1)" opacity="{shape_o}">{far}</g>')
    if sense:
        out.append(_said_by(sense, i, w, h, hy, m, side, body, light, line, dark))
    # the floor
    vx, rows = w * (0.5 + side * 0.1), []
    for n in range(-16, 17) if sense != "measure" else ():
        rows.append(f'M{_f(vx + n * w * 0.022)} {_f(hy)}L{_f(vx + n * w * 0.24)} {h}')
    for n in range(1, 13) if sense != "measure" else ():
        y = hy + (h - hy) * (n / 12) ** 2.1
        rows.append(f'M0 {_f(y)}H{w}')
    out.append(f'<g mask="url(#{i}m)"><path d="{"".join(rows)}" fill="none" stroke="{line}" stroke-width="{_f(max(1.0, m * 0.0014))}" opacity="{0.36 if dark else 0.5}"/></g>')
    if sense != "measure":
        out.append(f'<rect x="0" y="{_f(hy - m * 0.002)}" width="{w}" height="{_f(m * 0.004)}" fill="url(#{i}s)"/>')
    if not calm and sense not in ("measure", "close"):
        out.append(f'<g filter="url(#{i}2)" opacity="{0.34 if dark else 0.26}">{near}</g>')
    for n in range(3) if sense not in ("measure", "danger", "close") else ():  # light that falls through the place
        x, bw = w * (0.15 + 0.32 * n + r.uniform(-0.08, 0.08)), m * r.uniform(0.09, 0.24)
        out.append(f'<rect x="{_f(x)}" y="{_f(-h * 0.3)}" width="{_f(bw)}" height="{_f(h * 1.7)}" fill="url(#{i}s)" filter="url(#{i}2)" transform="rotate({_f(side * 24)} {_f(x)} {_f(h / 2)})"/>')
    dust = "".join(f'<circle cx="{_f(r.uniform(0, w))}" cy="{_f(r.uniform(0, h * 0.9))}" r="{_f(m * r.choice((0.0016, 0.0022, 0.0034)))}" opacity="{r.uniform(0.2, 0.8):.2f}"/>' for _ in range(34))
    out.append(f'<g fill="{mix(light, "#FFFFFF", 0.4) if dark else light}" opacity="{0.55 if dark else 0.4}">{dust}</g>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" preserveAspectRatio="xMidYMid slice" '
            f'aria-hidden="true" data-env="{k}"><defs>{"".join(d)}</defs>{"".join(out)}</svg>')


def _said_by(sense: str, i: str, w: int, h: int, hy: float, m: float, side: int, body: str, light: str, line: str, dark: bool) -> str:
    """The large quiet form that says what the scene says: a lit line that holds, a drawing board, ground that falls
    away under red light, steps that climb, or an open horizon at the end."""
    o = 1.0 if dark else 0.7
    if sense == "level":
        return (f'<rect x="0" y="{_f(hy)}" width="{w}" height="{_f(h - hy)}" fill="{body}" opacity="{0.16 * o:.2f}"/>'
                f'<rect x="{_f(-w * 0.1)}" y="{_f(hy - m * 0.05)}" width="{_f(w * 1.2)}" height="{_f(m * 0.1)}" fill="{light}" opacity="{0.42 * o:.2f}" filter="url(#{i}3)"/>'
                f'<rect x="0" y="{_f(hy - m * 0.004)}" width="{w}" height="{_f(m * 0.008)}" fill="{light}" opacity="{0.8 * o:.2f}"/>')
    if sense == "measure":
        cell = m / 18
        thin = "".join(f"M{_f(k * cell)} 0V{h}" for k in range(1, int(w / cell) + 1) if k % 4) + "".join(f"M0 {_f(k * cell)}H{w}" for k in range(1, int(h / cell) + 1) if k % 4)
        bold = "".join(f"M{_f(k * cell)} 0V{h}" for k in range(0, int(w / cell) + 1, 4)) + "".join(f"M0 {_f(k * cell)}H{w}" for k in range(0, int(h / cell) + 1, 4))
        q = max(1.0, m * 0.0015)
        return (f'<g fill="none" stroke="{line}"><path d="{thin}" stroke-width="{_f(q)}" opacity="{0.13 if dark else 0.28}"/><path d="{bold}" stroke-width="{_f(q * 1.6)}" opacity="{0.28 if dark else 0.5}"/></g>'
                f'<circle cx="{_f(w * (0.5 + side * 0.42))}" cy="{_f(h * 0.8)}" r="{_f(m * 0.5)}" fill="none" stroke="{line}" stroke-width="{_f(q * 3)}" opacity="{0.24 if dark else 0.4}"/>'
                f'<circle cx="{_f(w * (0.5 + side * 0.42))}" cy="{_f(h * 0.8)}" r="{_f(m * 0.36)}" fill="none" stroke="{line}" stroke-width="{_f(q * 2)}" stroke-dasharray="{_f(m * 0.02)} {_f(m * 0.016)}" opacity="{0.24 if dark else 0.4}"/>')
    n = 6
    if sense == "danger":  # steps that fall away to one side, lit from below
        out = [f'<ellipse cx="{_f(w * 0.5)}" cy="{_f(h * 1.02)}" rx="{_f(w * 0.95)}" ry="{_f(h * 0.42)}" fill="url(#{i}a)"/>']
        for k in range(n):
            x, y = w * k / n if side > 0 else w * (n - 1 - k) / n, h * (0.3 + 0.1 * k)
            out.append(f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w / n + 1)}" height="{_f(h - y)}" fill="{light}" opacity="{(0.05 + 0.035 * k) * o:.3f}"/>'
                       f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w / n + 1)}" height="{_f(m * 0.006)}" fill="{light}" opacity="{0.4 * o:.2f}"/>')
        return "".join(out)
    if sense == "growth":
        out = []
        for k in range(n):
            x, y = w * k / n if side > 0 else w * (n - 1 - k) / n, h * (0.9 - 0.1 * k)
            out.append(f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w / n + 1)}" height="{_f(h - y)}" fill="{body}" opacity="{(0.1 + 0.04 * k) * o:.2f}"/>'
                       f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w / n + 1)}" height="{_f(m * 0.007)}" fill="{light}" opacity="{(0.25 + 0.1 * k) * o:.2f}"/>')
        return "".join(out)
    return (f'<ellipse cx="{_f(w * 0.5)}" cy="{_f(hy)}" rx="{_f(w * 0.8)}" ry="{_f(m * 0.62)}" fill="url(#{i}a)"/>'
            f'<circle cx="{_f(w * 0.5)}" cy="{_f(hy)}" r="{_f(m * 0.3)}" fill="{light}" opacity="{0.34 * o:.2f}" filter="url(#{i}3)"/>'
            f'<rect x="0" y="{_f(hy)}" width="{w}" height="{_f(h - hy)}" fill="{body}" opacity="{0.2 * o:.2f}"/>')


def _shapes(k: str, r: random.Random, w: float, h: float, hy: float, body: str, light: str, line: str) -> tuple[str, str]:
    """(far shapes, close shapes) of a family of places."""
    m = min(w, h)
    far, near = [], []
    if k == "markets":  # soft bars with wicks: the rhythm of a market, no path that could be read as one
        n, v = max(12, round(w / (m * 0.052))), 0.35
        st = w / n
        for j in range(n):
            o, v = v, min(0.9, max(0.12, v + r.uniform(-0.15, 0.15)))
            y0, y1 = hy - max(o, v) * hy * 0.8, hy - min(o, v) * hy * 0.8 + m * 0.012
            c = light if v < o and r.random() < 0.6 else body
            far.append(f'<path d="M{_f(j * st + st * 0.3)} {_f(y0 - m * 0.03)}V{_f(y1 + m * 0.03)}" stroke="{c}" stroke-width="{_f(st * 0.08)}"/>'
                       f'<rect x="{_f(j * st)}" y="{_f(y0)}" width="{_f(st * 0.6)}" height="{_f(y1 - y0)}" rx="{_f(st * 0.06)}" fill="{c}"/>')
        for j in range(5):
            x, bh = w * (0.02 + 0.24 * j) + r.uniform(-0.05, 0.05) * w, h * r.uniform(0.2, 0.42)
            y = h * r.uniform(0.35, 0.8)
            near.append(f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(m * 0.075)}" height="{_f(bh)}" rx="{_f(m * 0.01)}" fill="{light if j % 3 == 1 else body}"/>'
                        f'<rect x="{_f(x + m * 0.032)}" y="{_f(y - m * 0.09)}" width="{_f(m * 0.011)}" height="{_f(bh + m * 0.18)}" fill="{light if j % 3 == 1 else body}"/>')
    elif k == "city":
        x = -m * 0.05
        while x < w:
            bw, bh = m * r.uniform(0.07, 0.15), h * r.uniform(0.14, 0.46)
            far.append(f'<rect x="{_f(x)}" y="{_f(hy - bh)}" width="{_f(bw)}" height="{_f(bh)}" fill="{body}" opacity="{r.uniform(0.45, 0.95):.2f}"/>')
            for a, b in itertools.product(range(3), range(int(bh / (m * 0.036)))):
                if r.random() < 0.3:
                    far.append(f'<rect x="{_f(x + bw * (0.16 + 0.27 * a))}" y="{_f(hy - bh + m * 0.014 + b * m * 0.036)}" width="{_f(bw * 0.15)}" height="{_f(m * 0.016)}" fill="{light}"/>')
            x += bw + m * r.uniform(0.0, 0.03)
        for j in range(9):
            near.append(f'<circle cx="{_f(r.uniform(0, w))}" cy="{_f(hy + r.uniform(-0.1, 0.2) * h)}" r="{_f(m * r.uniform(0.02, 0.05))}" fill="{light}" opacity="0.6"/>')
    elif k == "care":
        for j in range(6):
            y, a = h * (0.2 + 0.1 * j), h * r.uniform(0.05, 0.13)
            far.append(f'<path d="M{_f(-w * 0.05)} {_f(y)}C{_f(w * 0.3)} {_f(y - a)} {_f(w * 0.45)} {_f(y + a)} {_f(w * 0.7)} {_f(y)}S{_f(w)} {_f(y - a)} {_f(w * 1.1)} {_f(y - a * 0.4)}" '
                       f'fill="none" stroke="{light if j == 3 else body}" stroke-width="{_f(m * r.uniform(0.006, 0.035))}" opacity="{r.uniform(0.35, 0.9):.2f}"/>')
        for j in range(9):
            far.append(f'<circle cx="{_f(r.uniform(0, w))}" cy="{_f(r.uniform(0.05, 0.6) * h)}" r="{_f(m * r.uniform(0.02, 0.075))}" fill="none" stroke="{line}" stroke-width="{_f(m * 0.004)}" opacity="0.6"/>')
        for j in range(6):
            near.append(f'<circle cx="{_f(r.uniform(0, w))}" cy="{_f(r.uniform(0.2, 0.95) * h)}" r="{_f(m * r.uniform(0.05, 0.12))}" fill="{light if j % 3 == 0 else body}"/>')
    elif k == "shelves":  # rows of book spines, far out of focus
        for y in (hy * 0.52, hy):
            x = -m * 0.03
            while x < w:
                bw, bh = m * r.uniform(0.022, 0.06), hy * r.uniform(0.26, 0.4)
                if r.random() < 0.88:
                    far.append(f'<rect x="{_f(x)}" y="{_f(y - bh)}" width="{_f(bw * 0.9)}" height="{_f(bh)}" rx="{_f(m * 0.004)}" fill="{light if r.random() < 0.2 else body}" opacity="{r.uniform(0.35, 0.95):.2f}"/>')
                x += bw
            far.append(f'<rect x="0" y="{_f(y)}" width="{_f(w)}" height="{_f(m * 0.012)}" fill="{line}" opacity="0.7"/>')
        for j in range(max(4, round(w / m * 3))):
            x, bh = r.uniform(0, w), h * r.uniform(0.22, 0.4)
            near.append(f'<rect x="{_f(x)}" y="{_f(h - bh)}" width="{_f(m * r.uniform(0.06, 0.12))}" height="{_f(bh)}" rx="{_f(m * 0.012)}" fill="{light if j % 3 == 0 else body}"/>')
    elif k == "table":  # plates on a table and warmth that rises from them
        for j in range(max(4, round(w / m * 3))):
            x, q = w * (j + r.uniform(0.1, 0.9)) / max(4, round(w / m * 3)), m * r.uniform(0.09, 0.17)
            y = hy + (h - hy) * r.uniform(0.05, 0.4)
            far.append(f'<ellipse cx="{_f(x)}" cy="{_f(y)}" rx="{_f(q)}" ry="{_f(q * 0.3)}" fill="{body}" opacity="0.8"/><ellipse cx="{_f(x)}" cy="{_f(y - q * 0.05)}" rx="{_f(q * 0.66)}" ry="{_f(q * 0.18)}" fill="{light if j % 2 else line}" opacity="0.7"/>')
            for e in (-0.25, 0.1, 0.4):
                far.append(f'<path d="M{_f(x + e * q)} {_f(y - q * 0.4)}c{_f(-q * 0.3)} {_f(-q * 0.7)} {_f(q * 0.35)} {_f(-q * 1.1)} 0 {_f(-q * 2)}" fill="none" stroke="{light}" stroke-width="{_f(m * 0.008)}" opacity="0.35"/>')
        for j in range(max(5, round(w / m * 4))):
            near.append(f'<circle cx="{_f(r.uniform(0, w))}" cy="{_f(r.uniform(0.0, 0.5) * h)}" r="{_f(m * r.uniform(0.03, 0.07))}" fill="{light}"/>')
    elif k == "hills":  # ridges one behind the other and a low sun
        cx = w * r.uniform(0.2, 0.8)
        far.append(f'<circle cx="{_f(cx)}" cy="{_f(hy * 0.62)}" r="{_f(m * 0.13)}" fill="{light}" opacity="0.85"/>')
        for j in range(4):
            y, a, q = hy * (0.66 + 0.12 * j), hy * (0.2 - 0.03 * j), m * r.uniform(0.5, 0.8)
            x, d = -r.uniform(0, q), f"M{_f(-q)} {_f(h)}"
            d += f"L{_f(x)} {_f(y)}"
            while x < w + q:
                d += f"q{_f(q * 0.25)} {_f(-a * r.uniform(0.6, 1.2))} {_f(q * 0.5)} 0t{_f(q * 0.5)} 0"
                x += q
            far.append(f'<path d="{d}V{_f(h)}Z" fill="{body}" opacity="{0.3 + 0.17 * j:.2f}"/>')
        for j in range(6):
            near.append(f'<circle cx="{_f(r.uniform(0, w))}" cy="{_f(h * r.uniform(0.86, 1.02))}" r="{_f(m * r.uniform(0.06, 0.13))}" fill="{body}"/>')
    elif k == "goods":  # boxes and bags on wide shelves
        for y in (hy * 0.34, hy * 0.67, hy):
            x = m * 0.02
            while x < w:
                bw, bh = m * r.uniform(0.07, 0.15), hy * r.uniform(0.12, 0.23)
                far.append(f'<rect x="{_f(x)}" y="{_f(y - bh)}" width="{_f(bw)}" height="{_f(bh)}" rx="{_f(m * 0.012)}" fill="{light if r.random() < 0.18 else body}" opacity="{r.uniform(0.35, 0.9):.2f}"/>')
                if r.random() < 0.4:
                    far.append(f'<path d="M{_f(x + bw * 0.3)} {_f(y - bh)}q{_f(bw * 0.2)} {_f(-bw * 0.35)} {_f(bw * 0.4)} 0" fill="none" stroke="{body}" stroke-width="{_f(m * 0.007)}"/>')
                x += bw + m * r.uniform(0.02, 0.07)
            far.append(f'<rect x="0" y="{_f(y)}" width="{_f(w)}" height="{_f(m * 0.01)}" fill="{line}" opacity="0.7"/>')
        for j in range(5):
            near.append(f'<rect x="{_f(r.uniform(0, w))}" y="{_f(h * r.uniform(0.66, 0.85))}" width="{_f(m * 0.15)}" height="{_f(m * 0.2)}" rx="{_f(m * 0.02)}" fill="{light if j == 1 else body}"/>')
    elif k == "shelter":  # wide roofs, one over the other: something is held off
        for j in range(4):
            cx, q = w * r.uniform(0.1, 0.9), m * r.uniform(0.34, 0.6)
            y = hy * r.uniform(0.55, 0.95)
            far.append(f'<path d="M{_f(cx - q)} {_f(y)}A{_f(q)} {_f(q * 0.92)} 0 0 1 {_f(cx + q)} {_f(y)}" fill="{light if j == 1 else body}" opacity="{0.3 + 0.14 * j:.2f}"/>'
                       f'<path d="M{_f(cx)} {_f(y)}V{_f(y + q * 0.7)}" stroke="{body}" stroke-width="{_f(m * 0.01)}" opacity="0.6"/>')
        for j in range(5):
            near.append(f'<circle cx="{_f(r.uniform(0, w))}" cy="{_f(r.uniform(0.5, 1.0) * h)}" r="{_f(m * r.uniform(0.05, 0.1))}" fill="{light if j % 3 == 0 else body}"/>')
    elif k == "lanes":  # the lanes of a track that sweep through the picture
        for j in range(9):
            q = m * (0.42 + 0.085 * j)
            far.append(f'<path d="M{_f(-w * 0.1)} {_f(hy + m * 0.32 - j * m * 0.03)}C{_f(w * 0.35)} {_f(hy + m * 0.3 - q * 0.2)} {_f(w * 0.6)} {_f(hy - q * 0.5)} {_f(w * 1.1)} {_f(hy - q * 0.95)}" fill="none" '
                       f'stroke="{light if j == 4 else body}" stroke-width="{_f(m * (0.03 if j == 4 else 0.012))}" opacity="{0.9 if j == 4 else 0.55}"/>')
        for j in range(6):
            near.append(f'<circle cx="{_f(r.uniform(0, w))}" cy="{_f(r.uniform(0.1, 0.9) * h)}" r="{_f(m * r.uniform(0.03, 0.07))}" fill="{light if j % 2 else body}"/>')
    elif k == "grid":
        pts = [(r.uniform(0, w), r.uniform(0.04, 0.6) * h) for _ in range(26)]
        for a, b in itertools.combinations(pts, 2):
            if math.dist(a, b) < m * 0.24:
                far.append(f'<path d="M{_f(a[0])} {_f(a[1])}L{_f(b[0])} {_f(b[1])}" stroke="{line}" stroke-width="{_f(m * 0.0022)}" opacity="0.7"/>')
        far += [f'<circle cx="{_f(x)}" cy="{_f(y)}" r="{_f(m * r.uniform(0.005, 0.014))}" fill="{light if r.random() < 0.3 else body}"/>' for x, y in pts]
        for j in range(4):
            near.append(f'<rect x="{_f(r.uniform(0, w))}" y="{_f(r.uniform(0.3, 0.85) * h)}" width="{_f(m * 0.14)}" height="{_f(m * 0.14)}" rx="{_f(m * 0.02)}" fill="{light if j == 1 else body}"/>')
    else:
        cx, cy = w * r.uniform(0.62, 0.8), hy
        for j in range(5):
            far.append(f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(m * (0.16 + 0.13 * j))}" fill="none" stroke="{light if j == 2 else body}" stroke-width="{_f(m * (0.03 - 0.005 * j))}" opacity="{0.9 - 0.14 * j:.2f}"/>')
        for j in range(6):
            near.append(f'<circle cx="{_f(r.uniform(0, w))}" cy="{_f(r.uniform(0.2, 0.95) * h)}" r="{_f(m * r.uniform(0.04, 0.1))}" fill="{light if j % 3 == 0 else body}"/>')
    return "".join(far), "".join(near)


# ---- words --------------------------------------------------------------------------------------------------------
_SMALL = frozenset("a an the of to in on at for and or but with by from as is are be it its this that these those you your we our can do does "
                   "will before after when what why how which who than then into not no if so per every each one all"
                   " है हैं का की के को से में पर और या ये यह वह एक ही भी तो ने कि जो तक अपने अपना अपनी".split())
_FLIPS = re.compile(r"\b(not?|never|without|avoid|don'?t|do not|cannot|can'?t|isn'?t|aren'?t|stop(?![- ]loss)|myth|unless|except|only if|less|nothing|hardly)\b"
                    r"|नहीं|मत|बिना|कभी नहीं|भ्रम", re.I)
_WEIGHTY = frozenset("loss risk limit cost mistake price pain sleep heart sugar safety home loan rent fees debt tax trap stress habit goal plan size sizing "
                     "नुकसान जोखिम लक्ष्य बचत समय सेहत घर आदत".split())
_WHEN = frozenset("two three four five six seven eight nine ten week today day days night year years month months hour hours minute minutes time times now first last once ever really आज दिन साल महीने हफ़्ते पहले".split())
_ASKS = frozenset("how what why when which क्यों कितना कैसे कब क्या".split())
_STARTS = frozenset("the a an your how what why when which every one".split())


def _bare(word: str) -> str:
    return word.strip(".,:;?!।\"'()“”‘’").casefold()


def split_title(text: str) -> tuple[str, str]:
    """("Position sizing", "Start with the loss you can accept") of a title with a colon; ("", title) otherwise."""
    m = re.match(r"^(.{3,44}?)\s*[:–—]\s+(\S.{6,})$", text.strip())
    if not m or len(m[1].split()) > 5:
        return "", text.strip()
    rest = m[2].strip()
    return m[1].strip(), rest[:1].upper() + rest[1:]


_ARTICLES = frozenset(("a", "an", "the"))
_TENSE = frozenset("loss losses risk risks limit stop-loss before first wrong mistake mistakes cost costs why how without lose losing cheaper more less myth "
                   "never you your pain tired stress trap habit change start hidden enough too fail fails truth नुकसान जोखिम पहले गलती क्यों कितना कैसे सीमा आदत".split())


def _pull(line: str) -> int:
    """How much a line holds: a question, a risk, an order ("before", "first")."""
    return sum(_bare(w) in _TENSE for w in line.split()) + (2 if line.endswith(("?", "？")) else 0)


def short_line(*sources: str, topic: str = "") -> str:
    """The line of a thumbnail: 2 to 5 words that stand together in the approved words, without a leading article. Either a whole
    clause, or the end of a longer one from a noun or question word on, when nothing that is left out turns the meaning
    (a "not", "never", "without"). It has to hold a tension: a question, a risk, an order; the one that holds most wins.
    A line that only names a thing ("trade size") is no cover line: then the topic's own name stands there."""
    lo, hi = THUMB_WORDS
    names = {_bare_line(topic), *(_bare_line(split_title(s)[0]) for s in sources if s)}
    found: list[tuple[int, int, int, str]] = []
    plain: list[tuple[int, str]] = []
    for rank, src in enumerate(sources):
        for part in re.split(r"(?<=[.?!।])\s+|\s*[:;–—|]\s+|,\s+", src or ""):
            aside = part != (src or "") and not (src or "").startswith(part)
            part = part.strip().rstrip(".,:;।")
            words = part.split()
            for i in range(len(words)):
                tail = i > 0
                if tail and (_FLIPS.search(part) or _bare(words[i]) not in _STARTS):
                    continue
                if not tail and aside and _bare(words[0]) not in _STARTS and not part[:1].isupper():
                    continue  # the words after a comma ("slowly and without any hurry") do not stand alone
                if tail and part.endswith(("?", "？")) and _bare(words[i]) not in _ASKS:  # the end of a question asks nothing without its question word
                    continue
                t = words[i + 1:] if _bare(words[i]) in _ARTICLES else words[i:]
                if len(t) > hi:  # as a poster says it: "before trade"
                    t = [w for w in t if _bare(w) not in _ARTICLES]
                n, line = sum(_bare(w) not in _ARTICLES for w in t), " ".join(t)
                if n < (max(lo, 3) if tail else lo) or len(t) > hi or lang.visible_len(line) > 34 or _bare_line(line) in names:
                    continue
                pull = _pull(line)
                if pull >= (2 if tail else 1):
                    found.append((-pull - (0 if tail else 1), rank, i, line))
                elif not tail and n >= 3:
                    plain.append((rank, line))
    line = min(found)[3] if found else min(plain)[1] if plain else ""
    if not line:
        line = topic.strip() if topic and len(topic.split()) <= 6 else next((s.strip() for s in sources if s), topic)
    return line[:1].upper() + line[1:]


_FITS = {"fits": "fit", "works": "work", "holds": "hold", "pays": "pay", "lasts": "last", "helps": "help", "matters": "matter", "covers": "cover"}


def open_question(*sources: str) -> str:
    """The question a sentence itself leaves open: "... determine whether the planned loss fits the limit" asks "Does the
    planned loss fit?". Only the brief's own words, and "does"; at most five of them. "" when no sentence holds one."""
    for src in sources:
        m = re.search(rf"\bwhether ((?:the|a|an|your) (?:[\w-]+ ){{1,2}})({'|'.join(_FITS)})\b([^.,;:?!]*)", src or "", re.I)
        if m and not _FLIPS.search(m[0]):
            line = f"Does {m[1]}{_FITS[m[2].lower()]}"
            whole = f"{line}{m[3].rstrip()}?"
            line = whole if len(whole.split()) <= THUMB_WORDS[1] else line + "?"
            if len(line.split()) <= THUMB_WORDS[1]:
                return line
    return ""


def _bare_line(t: str) -> str:
    return " ".join(_bare(w) for w in (t or "").split())


def strong_word(line: str, wish: str = "") -> str:
    """The word that gets the accent colour: the brief's own choice when it stands in the line, else the weightiest."""
    if wish and wish in line and len(wish.split()) <= max(1, len(line.split()) // 2):
        return wish
    words = [w.strip(".,:;?!।\"'()") for w in line.split()]
    full = [w for w in words if w and _bare(w) not in _SMALL]
    named = [w for w in full if _bare(w) not in _WHEN] or full
    return next((w for w in full if _bare(w) in _WEIGHTY), None) or (named[-1] if named else "")


def short_points(s: PageSpec, most: int = 3) -> list[str]:
    """At most three points in their own first words: the part before a colon, or a whole short sentence."""
    src = [c.title for c in s.cells] or list(s.points)
    if s.myth and s.fact and not src:
        return [f'{lang.label(s.language, "myth")}: {s.myth}', f'{lang.label(s.language, "fact")}: {s.fact}']
    return _short(src, most)


def _short(src: list[str], most: int = 3) -> list[str]:
    out = []
    for p in src:
        head = split_title(p)[0] or re.split(r"(?<=[.?!।])\s+", p.strip())[0]
        head = head.strip().rstrip(".:;।")
        out.append(head[:1].upper() + head[1:])
    return out[:most]


@lru_cache(maxsize=24)
def _font(data: bytes, weight: int) -> Any:
    from PIL import ImageFont

    f = ImageFont.truetype(io.BytesIO(data), 200)
    try:
        axes = f.get_variation_axes()
        f.set_variation_by_axes([weight, *(a["default"] for a in axes[1:])])
    except OSError:
        pass  # one weight only: widths of the bold face are a little larger, the page still fits the text
    return f


def _em(s: PageSpec, text: str, weight: int, track: float) -> float:
    """Width of a line in em, measured with the font the page uses."""
    from brain_nexus.media.creative.fonts import devanagari

    deva = devanagari() if lang.devanagari_share(text) > 0.3 else None
    try:
        return float(_font(deva or s.fonts.faces[0].data, weight).getlength(text)) / 200 * (1.02 if deva else 1.0) + track * len(text)
    except (OSError, IndexError):
        return 0.6 * lang.visible_len(text)


def set_lines(s: PageSpec, text: str, w: float, h: float, *, weight: int, lh: float, track: float, most: int, top: float,
              upper: bool = False) -> tuple[list[str], float]:
    """The line breaks and the size that make ``text`` as large as the box allows (at most ``top`` px)."""
    words = (text.upper() if upper else text).split()
    raw = text.split()
    best: tuple[float, float, list[str]] | None = None
    for n in range(1, min(most, len(words)) + 1):
        for cuts in itertools.combinations(range(1, len(words)), n - 1):
            at = (0, *cuts, len(words))
            rows = [words[a:b] for a, b in zip(at, at[1:])]
            each = [_em(s, " ".join(q), weight, track) for q in rows]
            wide = max(each)
            px = min(w * 0.975 / wide, h / (n * lh), top)
            bad = sum(0.05 for q in rows[:-1] if _bare(q[-1]) in _SMALL) + (0.06 if len(rows) > 1 and len(" ".join(rows[-1])) <= 3 else 0) + 0.26 * (1 - min(each) / wide)
            score = px * (1 - bad) * (1 + 0.012 * (wide * px / w)) * (1 - 0.01 * n)
            if best is None or score > best[0]:
                best = score, px, [" ".join(raw[a:b]) for a, b in zip(at, at[1:])]
    assert best is not None
    return best[2], best[1]


def _headline(s: PageSpec, x: float, y: float, w: float, h: float, *, most: int, top: float, upper: bool = False, just: str = "flex-start",
              weight: int = 850, colour: str = "", mark: str = "") -> tuple[str, float]:
    """The headline in its box; returns (html, height it needs)."""
    hi = s.language == "hi"
    lh, track = (1.16, 0.0) if hi else (0.95 if upper else 1.0, -0.035)
    upper = upper and not hi
    weight = 800 if hi else weight
    rows, px = set_lines(s, s.headline, w, h, weight=weight, lh=lh, track=track, most=most, top=top * s.type_k, upper=upper)
    hl, done, out = s.highlight, False, []
    for q in rows:
        if hl and not done and hl in q:
            out.append(H._headline_html(q, hl))
            done = True
        elif hl and not done and " " in hl:  # a phrase that runs over the end of a line
            inner = " ".join(f"<mark>{H.E(t)}</mark>" if _bare(t) in {_bare(v) for v in hl.split()} and _bare(t) not in _SMALL else H.E(t) for t in q.split())
            out.append(inner)
        else:
            out.append(H.E(q))
    need = len(rows) * px * lh
    st = (f"font-size:{_px(px)};line-height:{lh};letter-spacing:{track}em;font-weight:{weight};white-space:nowrap;"
          + ("text-transform:uppercase;" if upper else "") + (f"color:{colour};" if colour else "") + (f"--hl:{mark};" if mark else ""))
    body = _t("headline", "display", s.headline, max_lines=len(rows), inner="<br>".join(out), style=st)
    pad = px * 0.16 if hi else px * 0.06
    return (f'<div class="col" data-fit-box="text" style="{_box(x, y - pad, w, h + 2 * pad)}padding:{_px(pad)} 0;justify-content:{just}">{body}</div>', need)


# ---- the presenter ------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Cut:
    """A presenter's frame, ready to be set into a page."""
    art: Any  # provider_media.Artwork
    face: Box  # shares of the picture: hair to chin

    def crop(self, w: float, h: float, *, face: float, at: tuple[float, float]) -> Box:
        """The part that fills ``w`` x ``h`` with a face ``face`` of the height tall, its middle at ``at``."""
        iw, ih = self.art.width, self.art.height
        fx, fy, fw, fh = self.face
        ch = min(ih, fh * ih / face)
        cw = ch * w / h
        if cw > iw:
            cw, ch = iw, iw * h / w
        x = min(iw - cw, max(0.0, (fx + fw / 2) * iw - at[0] * cw))
        y = min(ih - ch, max(0.0, (fy + fh / 2) * ih - at[1] * ch))
        return x / iw, y / ih, cw / iw, ch / ih


def cut_presenter(frame: bytes, face: Box | None = None) -> Cut:
    """A still of the presenter (one frame of the clip, PNG or JPEG). Black bars are taken off; the head is found by the
    clip's own measure (``head``) unless ``face`` (x, y, w, h as shares of the frame, hair to chin) is given."""
    from PIL import Image

    from brain_nexus.media.creative import head
    from brain_nexus.media.creative.provider_media import Artwork

    im = Image.open(io.BytesIO(frame)).convert("RGB")
    W, h0 = im.size
    g = im.convert("L").resize((32, 200), Image.Resampling.BOX).tobytes()
    dark = [max(g[r * 32:r * 32 + 32]) < 22 for r in range(200)]
    a = next((r for r, x in enumerate(dark) if not x), 0)
    b = next((r for r, x in enumerate(reversed(dark)) if not x), 0)
    y0, y1 = (round(h0 * (a + 1) / 200) if a > 3 else 0), h0 - (round(h0 * (b + 1) / 200) if b > 3 else 0)
    if y1 - y0 > h0 * 0.2 and (y0 or y1 < h0):
        im = im.crop((0, y0, W, y1))
        if face:
            face = (face[0], (face[1] * h0 - y0) / (y1 - y0), face[2], face[3] * h0 / (y1 - y0))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    if face is None:
        k = head.SIDE / max(im.size)
        cols, rows = max(8, round(im.width * k)), max(8, round(im.height * k))
        f = head.measure([im.resize((cols, rows), Image.Resampling.BOX).tobytes()], cols, rows)
        face = (f.x, f.y, f.w, f.h)
    return Cut(Artwork.load(buf.getvalue()), face)


def _presenter(s: PageSpec, st: Still, box: Box, *, face: float, at: tuple[float, float], shape: str) -> str:
    """The presenter in a slanted field that runs out of the frame, with the edge of light a studio puts there."""
    assert st.presenter is not None
    x, y, w, h = box
    c, p, u = st.presenter.crop(w, h, face=face, at=at), s.palette, _u(s)
    f = st.presenter.face
    s.placed.append({"el": "presenter", "box": {"x": x, "y": y, "w": w, "h": h}, "crop": [round(v, 5) for v in c],
                     "face": {"x": x + (f[0] - c[0]) / c[2] * w, "y": y + (f[1] - c[1]) / c[3] * h, "w": f[2] / c[2] * w, "h": f[3] / c[3] * h}})
    ground = p.background
    if shape == "slant":
        k = w * 0.2
        clip = f"polygon({_px(k)} 0,100% 0,100% 100%,0 100%)"
        edge = (f'<svg style="position:absolute;inset:0;width:100%;height:100%;overflow:visible" viewBox="0 0 {_f(w)} {_f(h)}">'
                f'<path d="M{_f(k)} 0L0 {_f(h)}" stroke="{p.accent}" stroke-width="{_f(26 * u)}" opacity="0.35" filter="blur({_f(14 * u)}px)"/>'
                f'<path d="M{_f(k)} 0L0 {_f(h)}" stroke="{p.accent}" stroke-width="{_f(9 * u)}"/></svg>')
        shade = (f"linear-gradient(180deg,transparent 45%,color-mix(in srgb,{ground} 82%,transparent) 88%,{ground} 100%),"
                 f"linear-gradient(100deg,color-mix(in srgb,{ground} 55%,transparent) 8%,transparent 40%)")
        mask = ""
    else:  # the lower or side edge melts into the place
        clip, edge = "none", ""
        mask = "mask-image:linear-gradient(180deg," + ("transparent 0%,#000 24%," if shape == "rise" else "") + "#000 62%,transparent 99%);"
        shade = f"linear-gradient(180deg,color-mix(in srgb,{ground} 35%,transparent) 0%,transparent 25%,transparent 55%,{ground} 100%)"
    return (f'<div class="art" data-layer="artwork" data-el="presenter_cut" style="{_box(x, y, w, h)}overflow:visible">'
            f'<div style="position:absolute;inset:0;clip-path:{clip};{mask}"><div style="position:absolute;inset:0;filter:contrast(1.06) saturate(1.05)">{st.presenter.art.svg(c)}</div>'
            f'<div style="position:absolute;inset:0;background:{shade}"></div></div>{edge}</div>')


# ---- a directed page ------------------------------------------------------------------------------------------------
@dataclass
class Still:
    kind: str  # thumbnail | graphic | slide
    composition: str
    category: str
    dark: bool
    seed: str
    diagram: str = ""
    params: dict[str, Any] | None = None  # everything ``diagrams.render`` gets: a check draws the same picture again
    points: list[str] = field(default_factory=list)
    cta: str = ""
    presenter: Cut | None = None
    low: bool = False  # set while drawing: the visual found no room
    least: float = LEAST  # how tall the visual must be at least; whole sentences as points take a little of it
    art: str = ""  # an object drawn here, without figures ("size_fit"), instead of a diagram


def of(s: PageSpec) -> Still | None:
    return getattr(s, "still", None)


def wanted(brief: Any, unit: Any) -> bool:
    """The piece is directed, is one still page or a set of them (``series``), and holds what a poster can carry; a
    comparison, a table of dates or a calculated chart keeps the layout that shows its figures with their disclosure."""
    if brief.format_kind not in ("static", "thumbnail", "carousel"):
        return False
    if not (unit.treatment or unit.diagram or unit.setting or SCRIPT in brief.messaging.copy_ref):
        return False
    if brief.format_kind == "carousel":
        from brain_nexus.media.creative import series

        return series.suits(brief)
    return brief.format_kind == "thumbnail" or bool(unit.diagram) or not (unit.sides or unit.milestones or unit.chart or unit.figure)


def category_of(brief: Any) -> str:
    """The category of a brief, read back from the notice it carries."""
    from brain_nexus.media.creative.brief import CATEGORY_NOTICE

    text = next((d.text for d in brief.disclaimers if d.kind in ("finance", "category")), "")
    return next((k for k, v in CATEGORY_NOTICE.items() if v == text and k not in ("education", "technology")), "finance" if any(
        d.kind == "finance" for d in brief.disclaimers) else "general")


def direct(spec: PageSpec, brief: Any, unit: Any, *, presenter: bytes | None = None, face: Box | None = None, category: str = "",
           params: dict[str, Any] | None = None, points: list[str] | None = None, composition: str = "", dark: bool | None = None,
           art_seed: int = 0, diagram: str = "") -> PageSpec:
    """``spec`` (from ``produce.page_spec``) as a directed still, or untouched when the piece is not directed. Call it as
    the last step before ``html.page_html``. ``presenter``: one frame of the presenter's clip; ``category``: the
    client's own category in words (default: what the notice says); ``params``: of the diagram; ``points``:
    the approved points as "title: text" (default: what the unit shows, else the brief's supporting points)."""
    if spec.video or not wanted(brief, unit):
        return spec
    cat = category or category_of(brief)
    if brief.format_kind == "carousel":
        from brain_nexus.media.creative import series

        return series.direct(spec, brief, unit, category=cat, diagram=diagram, params=params, art_seed=art_seed)
    thumb = bool(spec.thumb)
    seed = f"{brief.brief_sha256[:12] or brief.brief_id}|{unit.unit_id}|{art_seed}"
    n = int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16)
    kicker, title = split_title(unit.headline)
    kicker = kicker or unit.kicker or (brief.topic if _bare_line(brief.topic) != _bare_line(title) and len(brief.topic) <= 34 else "")
    kicker = _tag_line(kicker)
    told = [c.title for c in spec.cells] or list(spec.points) or ([] if spec.myth and spec.fact else [q for q in brief.messaging.supporting_points if q.strip()])
    listed = _short(points or told) if points or told else short_points(spec)
    points = [] if thumb else listed
    from brain_nexus.media.creative.illustration import DIAGRAM_NOTE

    if spec.source_line == lang.shown(spec.language, DIAGRAM_NOTE):
        spec.source_line = ""  # that note belongs to another picture; a diagram with an invented path says so itself
    if thumb:
        m = brief.messaging
        own = title.strip().rstrip(".") if 3 <= len(title.split()) <= THUMB_WORDS[1] and lang.visible_len(title) <= 34 and _pull(title) else ""
        line = own if own and _bare_line(own) != _bare_line(brief.topic) else short_line(title, m.hook, m.takeaway, m.key_message, topic=brief.topic) if unit.index == 0 else short_line(title)
        if unit.index == 0 and not line.endswith(("?", "？")):  # a question the words themselves leave open pulls more than a statement
            line = open_question(title, m.key_message, *m.supporting_points) or line
        spec.headline = line
        spec.kicker = kicker if _bare_line(kicker) not in _bare_line(line) and len(kicker) <= 36 else ""
        if not _supplied(brief):
            spec.source_line = ""  # the calculation note stands in the video's description and in the video itself
    else:
        spec.headline, spec.kicker = title, kicker
    spec.highlight = strong_word(spec.headline, unit.highlight)
    words = " ".join((unit.headline, brief.messaging.hook, brief.messaging.key_message, *unit.points, *(t for c in unit.cells for t in c)))
    said = f"{words} {lang.gloss(words) if spec.language == 'hi' else ''}"
    kind = (unit.diagram if _knows(unit.diagram) else "") or _pick(said, cat)
    if thumb and _single(kind, said, cat) != kind:
        kind, params = _single(kind, said, cat), None  # the figures belonged to the other picture
    if kind and params is None:
        params = _params(kind, words)
    if not kind and spec.image is None and len(listed) >= 2 and _knows("checklist_ticks") and max(map(lang.visible_len, listed)) <= 26:
        kind, params, points = "checklist_ticks", {"labels": listed}, []  # nothing truly fits: the piece's own points, drawn
    art = ""
    if thumb and spec.image is None and _sized(unit, said, cat, brief.topic):
        art, kind, params = "size_fit", "", None  # the topic is the size: a trade that has to go into its limit
    if kind and thumb and kind not in _LISTS:
        short = {"distance_label": "स्टॉप" if spec.language == "hi" else "Stop"} if kind == "position_size" else {}
        params = {**short, **(params or {}), "thumb": True}
    spec.palette = house_palette(spec.palette, cat)
    # a cover competes in a feed: always the deep field; a graphic follows the brand scheme the plan chose for it
    g = brief.guide
    if g is not None and g.density == "low":
        points = points[:2]
    deep = dark if dark is not None else g.light == "dark" if g is not None and g.light else thumb or luminance(spec.palette.background) < 0.2 or (n >> 4) % 3 == 0
    spec.palette = stage_palette(spec.palette, deep)
    comp = composition or ("cover" if thumb else "photo" if spec.image is not None or presenter else (may := compositions(spec.headline))[n % len(may)])
    spec.family, spec.cards, spec.flip = FAMILY, False, False
    spec.still = Still("thumbnail" if thumb else "graphic", comp, cat, deep, seed, kind, params, points,  # type: ignore[attr-defined]
                       "" if thumb else brief.messaging.cta, cut_presenter(presenter, face) if presenter else None, art=art)
    return spec


_SIZING = re.compile(r"\b(position|trade|lot)[- ]siz(e|ing)\b|(पो\S{1,3}िशन|ट्रेड|लॉट) (का )?सा[इई]ज", re.I)


def _sized(unit: Any, text: str, category: str, topic: str = "") -> bool:
    """The piece is about how large a trade may be."""
    if _knows(unit.diagram):
        return bool(unit.diagram == "position_size")
    from brain_nexus.media.creative import diagrams

    return bool(_SIZING.search(topic)) or str(diagrams.pick(text, category)) == "position_size"


def _supplied(brief: Any) -> bool:
    from brain_nexus.media.creative.dataset import SourcedDataset

    return isinstance(brief.calculation, SourcedDataset)


def _pick(text: str, category: str) -> str:
    try:
        from brain_nexus.media.creative import diagrams
    except ImportError:
        return ""
    kind = str(diagrams.pick(text, category))
    return _single(kind, text, category)


def _single(kind: str, text: str, category: str) -> str:
    """One object instead of a sum in rows: where the words also speak of a stop, it is the stop on the market's path."""
    if kind not in ("position_size", "stop_distance", "risk_plan"):
        return kind
    from brain_nexus.media.creative import diagrams

    return "candles_stop" if any(k == "candles_stop" for _n, k in diagrams.ranked(text, category)) else kind


def _knows(kind: str) -> bool:
    try:
        from brain_nexus.media.creative import diagrams
    except ImportError:
        return False
    return kind in diagrams.KINDS


def _params(kind: str, text: str) -> dict[str, Any] | None:
    from brain_nexus.media.creative import diagrams

    return diagrams.params_for(kind, text) if hasattr(diagrams, "params_for") else None


_LISTS = frozenset({"checklist_ticks", "steps_flow", "timeline_path", "funnel_steps"})  # drawings that are words themselves


# ---- parts ------------------------------------------------------------------------------------------------------------
def _place(s: PageSpec, st: Still) -> str:
    return (f'<div class="art" data-layer="artwork" data-el="artwork" style="{_box(0, 0, s.width, s.height)}">'
            f'{environment(st.category, s.palette, s.width, s.height, st.dark, st.seed, calm=bool(st.diagram or st.art))}</div>')


def _shade(s: PageSpec, css: str, el: str = "shade") -> str:
    return f'<div class="art" data-layer="artwork" data-el="{el}" style="{_box(0, 0, s.width, s.height)}background:{css}"></div>'


def _visual(s: PageSpec, st: Still, box: Box, *, size: float, css: str = "", glow: bool = True, flush: bool = False) -> str:
    """The dominant visual: the diagram, or the verified figure, drawn for its own box. ``size``: unit of its labels.
    ``flush``: its own inner margin stands outside the box, so that its first letter is on the page's left edge."""
    x, y, w, h = box
    if not st.diagram:
        return ""
    from brain_nexus.media.creative import diagrams

    u = _u(s)
    if h < (st.least * s.width if st.kind == "graphic" and _aspect(s) != "16:9" else 170 * u) or w < 260 * u:
        st.low = True  # ``_graphic`` then takes another composition; a flat strip explains nothing
        return ""
    if h < 470 * u and st.diagram not in _LISTS:  # a low picture says it with fewer words
        size, st.params = min(size, 1.05), {"thumb": True, **(st.params or {})}
    if flush and st.diagram not in _LISTS:  # the panels of a list have no margin of their own
        x, w = x - 14 * size * u, w + 14 * size * u
    if not diagrams.fits(round(w), round(h), size * u):
        st.low = True
        return ""
    r = diagrams.render(st.diagram, s.palette, round(w), round(h), unit_px=size * u, dark=st.dark, params=st.params, language=s.language)
    lit = (f"filter:drop-shadow(0 {_px(10 * u)} {_px(18 * u)} rgba(0,0,0,{0.55 if st.dark else 0.16}));" if glow else "")
    return (f'<div class="art still_dia" data-layer="artwork" data-el="diagram" style="{_box(x, y, w, h)}overflow:visible;{lit}{css}">{_quiet_mark(r.svg, _mark_px(s))}</div>')


def _mark_px(s: PageSpec) -> float:
    """The "Illustrative" mark: readable, but smaller than the required notice of a cover and never larger than it elsewhere."""
    return (H.notice_px(s) * 0.74 if s.thumb else FINE) * _u(s)


_MARK = re.compile(r'<rect x="([\d.-]+)" y="[\d.-]+" width="[\d.-]+" height="[\d.-]+" rx="[\d.-]+" (fill="[^"]+") ?/>'
                   r'<text x="[\d.-]+" y="([\d.-]+)"([^>]*?)font-size:([\d.]+)px([^>]*data-mark="illustrative"[^>]*)>')


def _quiet_mark(svg: str, px: float) -> str:
    """The same mark on the same line, at most ``px`` tall."""
    def small(m: re.Match[str]) -> str:
        q = min(px, float(m[5]))
        x, y = float(m[1]), float(m[3])
        return (f'<rect x="{_f(x)}" y="{_f(y - q * 0.735)}" width="{_f(q * 0.2)}" height="{_f(q * 0.76)}" rx="{_f(q * 0.1)}" {m[2]}/>'
                f'<text x="{_f(x + q * 0.55)}" y="{_f(y)}"{m[4]}font-size:{_f(q)}px{m[6]}>')
    return _MARK.sub(small, svg)


_OF_LOSS = re.compile(r"\b(loss(es)?|lose|losing|risk\w*)\b|नुकसान|जोखिम|रिस्क", re.I)
_OF_SIZE = re.compile(r"\b(siz(e|ing|ed)|big|large|small|units?|lots?)\b|सा[इई]ज|कितना बड़ा|यूनिट|लॉट", re.I)


def block_word(headline: str, language: str = "en") -> str:
    """What the block is that has to fit into the limit: the very thing the headline asks about."""
    loss = bool(_OF_LOSS.search(headline)) and not _OF_SIZE.search(headline)
    return ("तय नुकसान" if loss else "ट्रेड साइज़") if language == "hi" else "Planned loss" if loss else "Trade size"


def answers(headline: str, block: str, language: str = "en") -> bool:
    """Whether the block on a cover names what its headline asks about."""
    return block.casefold() == block_word(headline, language).casefold()


def _size_fit(s: PageSpec, box: Box) -> str:
    """A trade that has to go into its loss limit: a lit solid block half way into a box of glass. No figure, no path."""
    x, y, w, h = box
    p, hi = s.palette, s.language == "hi"
    k = min(w / 1.70, h / 1.96)  # one edge of the box
    ox, oy = w / 2, h - k * 1.0  # the far corner of the floor
    hue, _l, sat = hls(p.primary)
    glass, rim = from_hls(hue, 0.55, min(0.8, sat + 0.1)), from_hls(hue, 0.86, 0.85)

    def at(a: float, b: float, c: float) -> tuple[float, float]:
        return ox + (a - b) * 0.866 * k, oy + (a + b) * 0.5 * k - c * k

    def face(*q: tuple[float, float, float], fill: str, extra: str = "") -> str:
        return f'<path d="M{"L".join(f"{_f(i)} {_f(j)}" for i, j in (at(*c) for c in q))}Z" fill="{fill}" {extra}/>'

    def words(text: str, a: float, b: float, c: float, side: float, size: float, fill: str) -> str:
        """Set on the left face, in its perspective; (a, b, c): the upper left corner of the words."""
        i, j = at(a, b, c)
        rows = text.split(" ", 1) if hi or " " in text else [text]
        px = min(size * k, *(side * k / _em(s, q if hi else q.upper(), 850, -0.02) for q in rows))
        body = "".join(f'<tspan x="0" y="{_f(px * (0.74 + n * (1.12 if hi else 0.96)))}">{H.E(q if hi else q.upper())}</tspan>' for n, q in enumerate(rows))
        return (f'<text transform="matrix(0.866 0.5 0 1 {_f(i)} {_f(j)})" style="font-family:\'BN Sans\',sans-serif;font-size:{_f(px)}px;'
                f'font-weight:850;letter-spacing:{0 if hi else -0.02}em" fill="{fill}">{body}</text>')

    m, e, lo, up, top = 0.12, 0.88, 0.40, 1.10, 0.62  # the block, its lower and upper side; the rim of the box
    acc, dark = p.accent, "#0B0F14" if contrast("#0B0F14", p.accent) > 4.5 else "#FFFFFF"
    size_w, limit_w = block_word(s.headline, s.language), "नुकसान सीमा" if hi else "Loss limit"
    rim_w = f'stroke="{rim}" stroke-width="{_f(k * 0.014)}" stroke-linejoin="round"'
    gx, gy = at(0.5, 0.5, 0.3)
    defs = (f'<linearGradient id="sfl" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{mix(acc, "#FFFFFF", 0.18)}"/><stop offset="1" stop-color="{acc}"/></linearGradient>'
            f'<linearGradient id="sfr" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{mix(acc, "#000000", 0.30)}"/><stop offset="1" stop-color="{mix(acc, "#000000", 0.62)}"/></linearGradient>'
            f'<linearGradient id="sfg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{glass}" stop-opacity="0.42"/><stop offset="1" stop-color="{mix(glass, "#000000", 0.45)}" stop-opacity="0.94"/></linearGradient>'
            f'<radialGradient id="sfa"><stop offset="0" stop-color="{acc}" stop-opacity="0.55"/><stop offset="1" stop-color="{acc}" stop-opacity="0"/></radialGradient>')
    body = (f'<ellipse cx="{_f(gx)}" cy="{_f(gy)}" rx="{_f(k * 1.25)}" ry="{_f(k * 1.0)}" fill="url(#sfa)"/>'
            + face((0, 0, 0), (1, 0, 0), (1, 0, top), (0, 0, top), fill=mix(glass, "#000000", 0.6), extra=f'fill-opacity="0.85" {rim_w}')
            + face((0, 0, 0), (0, 1, 0), (0, 1, top), (0, 0, top), fill=mix(glass, "#000000", 0.5), extra=f'fill-opacity="0.85" {rim_w}')
            + face((m, e, lo), (e, e, lo), (e, e, up), (m, e, up), fill="url(#sfl)")
            + face((e, e, lo), (e, m, lo), (e, m, up), (e, e, up), fill="url(#sfr)")
            + face((m, m, up), (e, m, up), (e, e, up), (m, e, up), fill=mix(acc, "#FFFFFF", 0.55))
            + words(size_w, m + 0.06, e, up - 0.09, 0.62, 0.19 if hi else 0.27, dark)
            + face((0, 1, 0), (1, 1, 0), (1, 1, top), (0, 1, top), fill="url(#sfg)", extra=rim_w)
            + face((1, 1, 0), (1, 0, 0), (1, 0, top), (1, 1, top), fill="url(#sfg)", extra=rim_w)
            + words(limit_w, 0.08, 1, 0.40, 0.8, 0.17 if hi else 0.2, "#FFFFFF"))
    return (f'<div class="art" data-layer="artwork" data-el="size_fit" data-block-word="{H.E(size_w)}" style="{_box(x, y, w, h)}overflow:visible;filter:drop-shadow(0 {_px(k * 0.05)} {_px(k * 0.09)} rgba(0,0,0,.6))">'
            f'<svg style="overflow:visible" width="100%" height="100%" viewBox="0 0 {_f(w)} {_f(h)}"><defs>{defs}</defs>{body}</svg></div>')


def _tag_size(s: PageSpec, size: float, room: float, least: float) -> float:
    """The size of the topic's tag so that it leaves ``room``; where even ``least`` is too wide the brand's name stands alone."""
    if not s.kicker:
        return size
    up = s.language != "hi"
    got = min(size, room / (_em(s, s.kicker.upper() if up else s.kicker, 750, 0.05 if up else 0) * 1.03 + 1.3))
    if got < least:
        s.kicker = ""
    return max(got, least)


def _brand(s: PageSpec, size: float, x: float | None = None, mid: float | None = None,
           on: tuple[str, str] | None = None, least: float = 0.0) -> tuple[str, float]:
    """The brand's own name, always small in the first row: at the right margin, or from ``x`` on, its
    middle at ``mid``; ``on``: the ink and the field it stands on; (html, width). Nothing where the page carries none."""
    name = s.brand_name.strip()
    p, st = s.palette, of(s)
    # a picture may lie under it, on a cover always: it stands on a field of its own
    chip = st is not None and (st.kind == "thumbnail" or st.kind == "graphic" and (st.presenter is not None or s.image is not None))
    if s.logos:
        most, ground = s.width * 0.34, on[1] if on else p.background
        lw, lh = LG.mark(s.logos, name, size, (ground,), most, behind=p.background if chip else "")[1:]
        lx = s.width - s.safe["right_px"] - lw if x is None else x
        return LG.mark(s.logos, name, size, (ground,), most, f"position:absolute;left:{_px(lx)};top:{_px(max(float(s.safe['top_px']), (mid or 0) - lh / 2))}",
                       p.background if chip else "")[0], lw
    if not name:
        return "", 0.0
    least = min(size, 29.8 * _u(s)) if s.height > 1.5 * s.width else least  # an upright page is read on a phone (V-PHONE-SIZE)
    size = max(min(size, (s.width * 0.34) / (_em(s, name, 720, 0) * 1.03 + 0.6)), least)
    w = _em(s, name, 720, 0) * size * 1.03 + size * 0.6
    if least and w > s.width - s.safe["left_px"] - s.safe["right_px"]:
        return "", 0.0  # longer than the row: left off rather than unreadable
    left = x is not None
    x = s.width - s.safe["right_px"] - w if x is None else x
    side, just = ("left", "flex-start") if left else ("right", "flex-end")
    if chip:
        x, w = x if left else x - size * 0.5, w + size * 0.5
    ink, ground = on or (p.ink, p.background)
    glow = f"text-shadow:0 0 {_px(size * 0.5)} {ground},0 0 {_px(size * 0.2)} {ground};"
    return (f'<div class="still_pill" data-layer="{'surface' if chip else 'furniture'}" style="{f'background:{p.background};' if chip else ''}{_box(x, max(float(s.safe["top_px"]), (mid or 0) - size * 0.875), w, size * 1.75)}justify-content:{just};border-radius:0;border-{side}:{_px(size * 0.2)} solid {ink if on else p.accent};padding-{side}:{_px(size * 0.4)}">'
            + _t("brand", "caption", name, fit=False, layer="furniture", style=f"font-size:{_px(size)};line-height:1.2;font-weight:720;color:{ink};white-space:nowrap;{glow}") + "</div>"), w


def _poster(s: PageSpec, x: float, y: float, w: float, h: float, *, top: float, most: int = 3, just: str = "center") -> tuple[str, float]:
    """The line of a cover in two scales: the words that lead in small, the ones that count as large as the place allows."""
    ws, hl = s.headline.split(), s.highlight.split()
    i = next((k for k in range(len(ws)) if hl and _bare(ws[k]) == _bare(hl[0])), 0)
    if not 0 < i <= 3 or len(ws) - i > 3:
        return _headline(s, x, y, w, h, most=most + 1, top=top * 0.8, upper=True, just=just)
    hi = s.language == "hi"
    lead, punch = " ".join(ws[:i]), " ".join(ws[i:])
    lh, track, weight = (1.16, 0.0, 800) if hi else (0.95, -0.018, 850)
    up = (lambda q: q) if hi else str.upper
    k = 0.46  # the first line against the others
    rows, px = set_lines(s, punch, w, h / 1.25, weight=weight, lh=lh, track=track, most=most, top=top * s.type_k, upper=not hi)
    each = punch.split()
    if len(each) <= most:  # one word on a line, where that makes them clearly larger
        big = min(w * 0.975 / max(_em(s, up(q), weight, track) for q in each), h / ((len(each) + k * 1.12) * lh), top * s.type_k)
        if big > px * 1.1:
            rows, px = each, big
    small = min(px * k, w * 0.97 / _em(s, up(lead), weight, 0))
    need = small * lh * 1.12 + len(rows) * px * lh
    inner = (f'<span style="display:block;font-size:{small / px:.4f}em;line-height:{lh * 1.12:.3f};letter-spacing:0">{H.E(lead)} </span>'
             + "<br>".join(H._headline_html(q, s.highlight) for q in rows))
    body = _t("headline", "display", s.headline, max_lines=len(rows) + 1, inner=inner, style=(
        f"font-size:{_px(px)};line-height:{lh};letter-spacing:{track}em;font-weight:{weight};white-space:nowrap;" + ("" if hi else "text-transform:uppercase;")))
    pad = px * (0.16 if hi else 0.06)
    return (f'<div class="col" data-fit-box="text" style="{_box(x, y - pad, w, h + 2 * pad)}padding:{_px(pad)} 0;justify-content:{just}">{body}</div>', need)


def _pill(s: PageSpec, el: str, text: str, x: float, y: float, size: float, *, solid: bool = True) -> tuple[str, float, float]:
    """A small label on its own field; (html, width, height)."""
    p = s.palette
    up = s.language != "hi"
    track = 0.05 if up else 0
    w = _em(s, text.upper() if up else text, 750, track) * size * 1.03 + size * 1.3
    h = size * (1.75 if up else 1.95)
    bg, fg = (p.accent, p.on_accent) if solid else (p.surface, p.ink)
    return (f'<div class="still_pill" data-layer="surface" data-el="{el}_field" style="{_box(x, y, w, h)}background:{bg}">'
            + _t(el, "label", text, fit=False, style=f"color:{fg};font-size:{_px(size)};line-height:1.2;font-weight:750;letter-spacing:{track}em;white-space:nowrap;"
                 + ("text-transform:uppercase" if up else "text-transform:none")) + '</div>', w, h)


def _notice(s: PageSpec, x: float, bottom: float, w: float, size: float, *, badge: bool = True) -> tuple[str, float]:
    """Badge, source and the required notice at the lower edge; (html, height). Never smaller than ``size``."""
    p, parts = s.palette, []
    need = 0.0
    for el, text, weight in (("badge", s.badge if badge else "", 650), ("source", s.source_line, 480), ("disclaimer", s.disclaimer, 480)):
        if not text:
            continue
        lh = 1.42 if lang.devanagari_share(text) > 0.3 else 1.26
        n = max(1, math.ceil(_em(s, text, weight, 0) * size / (w * 0.99)))
        need += n * size * lh + size * 0.2
        role = "disclaimer" if el == "disclaimer" else "caption"
        parts.append(_t(el, role, text, fit=False, max_lines=n + 1, layer="typography" if el == "disclaimer" else "furniture",
                        style=f"font-size:{_px(size)};line-height:{lh};font-weight:{weight};color:{p.ink if el != 'source' else p.ink_muted};text-wrap:balance"))
    return (f'<div class="col still_foot" style="{_box(x, bottom - need - size * 0.1, w, need + size * 0.1)}justify-content:flex-end;gap:{_px(size * 0.2)}">{"".join(parts)}</div>', need)


# ---- covers -----------------------------------------------------------------------------------------------------------
COVER_SMALL = 40  # smallest word of a wide cover: it fills the width of a phone, so everything on it is seen small


def _covers(s: PageSpec, x: float, y: float, w: float, h: float) -> float:
    """The share of the photograph's subject that a label at this place would cover."""
    subjects = [q["subject"] for q in s.placed if q.get("el") == "artwork" and q.get("subject")]
    return max((max(0.0, min(x + w, f["x"] + f["w"]) - max(x, f["x"])) * max(0.0, min(y + h, f["y"] + f["h"]) - max(y, f["y"]))
                / (f["w"] * f["h"]) for f in subjects if f["w"] > 0 and f["h"] > 0), default=0.0)


def _cover_wide(s: PageSpec, st: Still) -> str:
    u, W, H_ = _u(s), float(s.width), float(s.height)
    x0, y0, x1, y1 = s.safe["left_px"], s.safe["top_px"] + 8 * u, W - s.safe["right_px"], H_ - s.safe["bottom_px"]
    p, bg = s.palette, s.palette.background
    face = st.presenter is not None
    out = [_place(s, st)]
    tw = W * (0.475 if st.diagram or st.art or face or s.image is not None else 0.74) - x0  # beside whatever stands on the right
    if s.image is not None and not face:
        from brain_nexus.media.creative import photo as PH

        pic, _c = PH.place(s, W * 0.36, 0, W * 0.64, H_, at=(0.62, 0.5), css="mask-image:linear-gradient(90deg,transparent 0%,#000 38%);")
        out += [pic, _shade(s, f"linear-gradient(90deg,{bg} 34%,transparent 66%),linear-gradient(0deg,color-mix(in srgb,{bg} 70%,transparent),transparent 40%)")]
        if st.diagram:
            out.append(_visual(s, st, (W * 0.5, H_ * 0.42, W * 0.48, H_ * 0.54), size=1.7))
    elif face:
        out.append(_presenter(s, st, (W * 0.585, 0, W * 0.415, H_), face=0.4, at=(0.56, 0.33), shape="slant"))
        if st.diagram:
            out.append(_visual(s, st, (W * 0.53, H_ * 0.55, W * 0.445, H_ * 0.425), size=1.6))
        elif st.art:
            out.append(_size_fit(s, (W * 0.53, H_ * 0.5, W * 0.25, H_ * 0.52)))
    elif st.art:  # larger than its place: the edges of the frame cut it
        out.append(_size_fit(s, (W * 0.53, H_ * 0.02, W * 0.52, H_ * 1.05)))
    elif st.diagram:
        out.append(_visual(s, st, (W * 0.485, H_ * 0.05, W * 0.5, H_ * 0.9), size=1.9,
                           css=f"transform:perspective({_px(W * 1.3)}) rotateY(-9deg);transform-origin:100% 50%;"))
    out.append(_shade(s, f"linear-gradient(90deg,color-mix(in srgb,{bg} 78%,transparent) 0%,color-mix(in srgb,{bg} 45%,transparent) 34%,transparent 50%)", "shade_words"))
    foot, fh = _notice(s, x0, y1, W * 0.47, H.notice_px(s) * u, badge=False)
    ty, bx = y0, x0
    name = COVER_SMALL * u
    bw = _brand(s, name, least=name)[1]
    ks = _tag_size(s, name * 1.05, min(tw, W * 0.545 - x0 - bw - 20 * u) if bw else tw, name)
    if s.kicker:
        k, kw, kh = _pill(s, "kicker", s.kicker, x0, y0, ks)
        out.append(k)
        ty, bx = y0 + kh, x0 + kw + 20 * u
    elif bw:
        ty = y0 + 60 * u
    if s.badge:  # who made the picture: small, on its own, above the notice
        bh = H.FINE_COVER_PX * u * 1.3
        out.append(f'<div class="col" style="{_box(x0, y1 - fh - bh - 4 * u, tw, bh)}">' + _t("badge", "caption", s.badge, fit=False, layer="furniture", style=(
            f"font-size:{_px(H.FINE_COVER_PX * u)};line-height:1.25;font-weight:680;color:{p.ink}")) + "</div>")
        fh += bh + 4 * u
    top, low = ty + 26 * u, y1 - fh - 30 * u
    head, _n = _poster(s, x0, top, tw, low - top, top=H_ * 0.27)
    return "".join(out) + head + foot + _brand(s, name, bx, (y0 + ty) / 2 if s.kicker else None, least=name)[0]  # on the right stand the object and YouTube's own marks


def _cover_tall(s: PageSpec, st: Still) -> str:
    u, W, H_ = _u(s), float(s.width), float(s.height)
    x0, y0, x1, y1 = s.safe["left_px"], s.safe["top_px"], W - s.safe["right_px"], H_ - s.safe["bottom_px"]
    bg = s.palette.background
    foot, fh = _notice(s, x0, y1, x1 - x0, H.FINE_VIDEO_PX * u * (1.1 if s.language == "hi" else 1))
    ty, kick = y0, ""
    bw = _brand(s, 30 * u)[1]
    ks = _tag_size(s, 40 * u, x1 - x0 - (bw + 24 * u if bw else 0), 28 * u)
    if s.kicker:
        kick, _kw, kh = _pill(s, "kicker", s.kicker, x0, y0, ks)
        ty += kh + 22 * u
    elif bw:
        ty += 60 * u
    head, need = _poster(s, x0, ty, x1 - x0, H_ * 0.3, top=H_ * 0.125, just="flex-start")
    out = [_place(s, st)]
    if st.presenter is not None:
        py = ty + need + 8 * u  # the head starts under the last line of the headline
        out.append(_presenter(s, st, (0, py, W, H_ * 0.86 - py), face=0.5, at=(0.5, 0.36), shape="rise"))
        st.diagram, st.params = "", None  # no room beside the face: the person is the one visual
    elif s.image is not None:
        from brain_nexus.media.creative import photo as PH

        pic, _c = PH.place(s, 0, H_ * 0.3, W, H_ * 0.7, css="mask-image:linear-gradient(180deg,transparent 0%,#000 22%);")
        out.append(pic)
    out.append(_shade(s, f"linear-gradient(180deg,color-mix(in srgb,{bg} 60%,transparent),transparent 40%,transparent 62%,color-mix(in srgb,{bg} 88%,transparent) 76%)"))
    if st.diagram:
        dy = ty + need + 40 * u if st.presenter is None and s.image is None else y1 - fh - 40 * u - LEAST * W
        out.append(_visual(s, st, (x0 * 0.6, dy, W - x0 * 1.2, y1 - fh - 40 * u - dy), size=1.5))
    elif st.art and st.presenter is None:
        dy = ty + need + 30 * u
        out.append(_size_fit(s, (0, dy, W, y1 - fh - 30 * u - dy)))
    return "".join(out) + kick + head + foot + _brand(s, 30 * u, None, y0 + ks * 0.9)[0]


# ---- graphics ----------------------------------------------------------------------------------------------------------
LEAST_SAID = 0.29  # the least height of the visual above whole sentences
SAID_PX = (36, 33, 30)  # sizes of a whole sentence as a point, at the 1080 reference: the last is the least a phone shows well


_COUNTED = re.compile(r"\d|\b(?:three|four|five|six|seven)\b|तीन|चार|पाँच|पांच|[०-९]", re.I)


def _lh(s: PageSpec) -> float:
    return 1.32 if s.language == "hi" else 1.12


def _most_lines(s: PageSpec, st: Still, w: float, px: float) -> int:
    return max((len(_wrap(s, t, w / (px * _u(s)))) for t in st.points), default=0)


def _said(s: PageSpec, st: Still, w: float) -> tuple[float, float] | None:
    """Points that are whole sentences do not fit side by side: (size of their words, height of all) for one under the
    other. None when they are short enough for the composition's own row."""
    u, n = _u(s), len(st.points)
    if not n:
        return None
    square = _aspect(s) == "1:1"
    g = (24 if square else 26) * u
    beside = (w - g * (n - 1)) / n - (58 * u if square and _numbers(s, st) and st.composition != "diagonal" else 0)
    if st.composition == "panel":
        beside = W_PANEL * s.width - s.safe["left_px"] - 95 * u if square else w - 70 * u
        short = _most_lines(s, st, beside, 34 if square else 31) <= (2 if square else 1)
    elif st.composition == "diagonal":  # inside the arrows
        short = _most_lines(s, st, beside - 50 * u, 30) <= (2 if square else 3)
    else:
        short = _most_lines(s, st, beside, 31 if square else 34) <= (2 if square else 3 if st.composition == "photo" else 4)
    if short:
        return None
    words = w - (72 * u if _numbers(s, st) else 0)
    px = next((q for q in SAID_PX[1 if square else 0:] if _most_lines(s, st, words, q) <= 2), SAID_PX[-1])
    row = max(_most_lines(s, st, words, px) * px * _lh(s) + 6, 58) * u
    return px, n * row + 14 * u * (n - 1)


def _keep(text: str) -> str:
    """"stop-loss" stays on one line."""
    return re.sub(r"(\w+(?:-\w+)+)", r'<span style="white-space:nowrap">\1</span>', H.E(text))


def _numbers(s: PageSpec, st: Still) -> bool:
    return not (s.myth and s.fact)


def _columns(s: PageSpec, st: Still, x: float, y: float, w: float, h: float) -> str:
    """The points side by side, each under its own line."""
    u, p, n = _u(s), s.palette, max(1, len(st.points))
    g = 26 * u
    cw = (w - g * (n - 1)) / n
    out = []
    for i, t in enumerate(st.points):
        px = x + i * (cw + g)
        num = f'<div class="still_num" data-layer="typography" data-el="point_{i + 1}_n1" style="font-size:{_px(54 * u)}">{i + 1}</div>' if _numbers(s, st) else ""
        out.append(f'<div data-layer="surface" data-el="line_{i + 1}" class="still_line" style="{_box(px, y, cw, 6 * u)}background:{p.accent}"></div>'
                   f'<div class="col" data-fit-box="point_{i + 1}" data-fit-group="points" style="{_box(px, y + 18 * u, cw, h - 18 * u)}gap:{_px(6 * u)}">{num}'
                   + _t(f"point_{i + 1}", "subhead", t, max_lines=4, inner=_keep(t), style=f"font-size:{_px(41 * u)};line-height:{1.32 if s.language == 'hi' else 1.1};font-weight:700") + "</div>")
    return "".join(out)


def _line_up(s: PageSpec, st: Still, x: float, y: float, w: float, h: float) -> str:
    """The points in one low row: the figure beside its words."""
    u, n = _u(s), max(1, len(st.points))
    g = 24 * u
    cw = (w - g * (n - 1)) / n
    out = []
    for i, t in enumerate(st.points):
        px = x + i * (cw + g)
        num = (f'<span class="still_num" data-layer="typography" data-el="point_{i + 1}_n1" style="font-size:{_px(66 * u)}">{i + 1}</span>' if _numbers(s, st) else "")
        out.append(f'<div class="col still_row" data-fit-box="point_{i + 1}" data-fit-group="points" style="{_box(px, y, cw, h)}gap:{_px(14 * u)}">{num}'
                   + _t(f"point_{i + 1}", "subhead", t, max_lines=3, inner=_keep(t), style=f"flex:1 1 0;min-width:0;font-size:{_px(33 * u)};line-height:{1.28 if s.language == 'hi' else 1.1};font-weight:700") + "</div>")
    return "".join(out)


def _rows(s: PageSpec, st: Still, x: float, y: float, w: float, h: float, most: float = 0, px: float = 0) -> str:
    """The points one under the other with large figures. ``most``: how high one of them may stand; ``px``: the size of
    whole sentences (``_said``)."""
    u, n = _u(s), max(1, len(st.points))
    g = 14 * u
    rh = min((h - g * (n - 1)) / n, most or 118 * u)
    out = []
    for i, t in enumerate(st.points):
        y1 = y + i * (rh + g)
        size = min(rh * 0.92, (64 if px else 92) * u)
        num = (f'<span class="still_num" data-layer="typography" data-el="point_{i + 1}_n1" style="font-size:{_px(size)};min-width:{_px(size * 0.86)}">{i + 1}</span>' if _numbers(s, st) else "")
        out.append(f'<div class="col still_row" data-fit-box="point_{i + 1}" data-fit-group="points" style="{_box(x, y1, w, rh)}gap:{_px(16 * u)}">{num}'
                   + _t(f"point_{i + 1}", "subhead", t, max_lines=2, inner=_keep(t), style=f"flex:1 1 0;min-width:0;font-size:{_px(px * u or min(54 * u, rh * 0.6, w * 0.1))};line-height:{1.3 if s.language == 'hi' else 1.1};font-weight:700") + "</div>")
    return "".join(out)


def _flow(s: PageSpec, st: Still, x: float, y: float, w: float, h: float) -> str:
    """The points as one way from the first to the last: fields that lead on."""
    u, p, n = _u(s), s.palette, max(1, len(st.points))
    k = 26 * u
    cw = (w + (k - 9 * u) * (n - 1)) / n
    out = []
    for i, t in enumerate(st.points):
        px = x + i * (cw - k + 9 * u)
        last = i == n - 1
        tip = f"calc(100% - {_px(k)}) 0,100% 50%,calc(100% - {_px(k)}) 100%"
        notch = "" if i == 0 else f",{_px(k)} 50%"
        deep = mix(p.surface, p.primary, (0.05 if i == 0 else 0.5) if st.dark else (0.0 if i == 0 else 0.16))
        bg, fg = (p.accent, p.on_accent) if last else (deep, ensure_contrast(p.surface_ink, deep, 5)[0])
        out.append(f'<div class="still_step" data-layer="surface" data-el="step_{i + 1}" style="{_box(px, y, cw, h)}background:{bg};clip-path:polygon(0 0,{tip},0 100%{notch})"></div>'
                   f'<div class="col" data-fit-box="point_{i + 1}" data-fit-group="points" style="{_box(px + (22 * u if i == 0 else k + 20 * u), y + 8 * u, cw - k - (30 * u if i == 0 else k + 24 * u), h - 16 * u)}justify-content:center">'
                   + _t(f"point_{i + 1}", "subhead", t, max_lines=4, inner=_keep(t), style=f"color:{fg};font-size:{_px(32 * u)};line-height:{1.3 if s.language == 'hi' else 1.1};font-weight:720") + "</div>")
    return "".join(out)


def _low(s: PageSpec, st: Still, x: float, bottom: float, w: float) -> tuple[str, float]:
    """The closing strip of a graphic: what to do next, then the fine print. (html, height)"""
    u = _u(s)
    fine = FINE * u * (1.06 if s.language == "hi" else 1)
    size = 33 * u
    beside = _em(s, st.cta, 720, 0) * size + size * 1.6 if st.cta and _aspect(s) == "1:1" else 0.0
    if 0 < beside < w * 0.42:  # a square has no height to give away: what to do next stands beside the fine print
        foot, fh = _notice(s, x, bottom, w - beside - 30 * u, fine)
        return foot + _cta(s, st, x + w - beside, bottom - fh / 2 - size * 0.7, beside, size), fh
    foot, fh = _notice(s, x, bottom, w, fine)
    if not st.cta:
        return foot, fh
    row = size * 1.4 + 20 * u
    return _cta(s, st, x, bottom - fh - row, w, size) + foot, fh + row


def _cta(s: PageSpec, st: Still, x: float, y: float, w: float, size: float) -> str:
    icon = (f'<svg width="{_f(size * 0.86)}" height="{_f(size)}" viewBox="0 0 24 28" aria-hidden="true" style="flex:0 0 auto"><path d="M4 2h16v23l-8-6-8 6z" fill="var(--accent)"/></svg>')
    return (f'<div class="still_cta" style="{_box(x, y, w, size * 1.4)}">{icon}'
           + _t("cta", "body", st.cta, fit=False, style=f"font-size:{_px(size)};line-height:1.3;font-weight:720;color:var(--display);white-space:nowrap") + "</div>")


def compositions(headline: str) -> tuple[str, ...]:
    """The orders a graphic may take. A question stands above its answer: never below the picture that gives it away."""
    return tuple(c for c in COMPOSITIONS if c != "summit") if headline.rstrip().endswith(("?", "？")) else COMPOSITIONS


def _tag_line(topic: str) -> str:
    """The topic as a tag: "Risk per trade for forex" is "Risk per trade" where the piece says the rest anyway."""
    m = re.fullmatch(r"(\S+(?: \S+)+?) for \S+(?: \S+)?", topic.strip())
    return m[1] if m else topic


def _graphic(s: PageSpec, st: Still) -> str:
    """The chosen composition; when its visual finds no room, another one, at last without the points."""
    chosen, points = st.composition, st.points
    if chosen == "panel" and not st.diagram:
        chosen = "diagonal"  # an empty sheet of glass shows nothing
    order = [chosen] if chosen == "photo" else [chosen, *(c for c in compositions(s.headline) if c != chosen)]
    ways: list[tuple[list[str], float]] = [(points, LEAST), (points, LEAST_SAID)] if points else []
    if len(points) > 2 and not _COUNTED.search(f"{s.headline} {s.kicker}"):  # "Three rules" shows three or none
        ways.append((points[:2], LEAST_SAID))  # the caption says the third
    tries = [(q, c, k) for q, k in [*ways, ([], LEAST)] for c in order]
    for st.points, st.composition, st.least in tries:
        s.placed.clear()
        st.low = False
        out = _composed(s, st)
        if not st.low:
            return out
    st.points, st.composition, st.least = points, chosen, LEAST
    s.placed.clear()
    return _composed(s, st)


def _composed(s: PageSpec, st: Still) -> str:
    u, W, H_ = _u(s), float(s.width), float(s.height)
    x0, y0, x1, y1 = float(s.safe["left_px"]), float(s.safe["top_px"]), W - s.safe["right_px"], H_ - s.safe["bottom_px"]
    p, bg, w = s.palette, s.palette.background, x1 - x0
    asp = _aspect(s)
    if asp == "16:9":
        return _graphic_wide(s, st)
    low, lh = _low(s, st, x0, y1, w)
    end = y1 - lh - (34 if st.points else 60) * u  # where the content ends
    ch = end - y0
    pts, square = bool(st.points), asp == "1:1"
    said = _said(s, st, w)  # whole sentences stand one under the other over the full width
    most, share = (2, 0.175) if square else (3, 0.24)  # the headline leaves the larger part to the visual
    kick, kh = "", 0.0
    fall = f"linear-gradient(180deg,transparent {(end - 60 * u) / H_ * 100:.1f}%,color-mix(in srgb,{bg} 78%,transparent) {(end + 40 * u) / H_ * 100:.1f}%)"
    bw, name_on, row = _brand(s, 26 * u)[1], None, float(s.safe["top_px"])  # row: where the tag and the brand's name stand
    ksize = _tag_size(s, 32 * u, w - (bw + 24 * u if bw else 0), 24 * u)
    if bw and not s.kicker:
        y0 += 56 * u  # the brand's name has the first row to itself
    out = [_place(s, st), _shade(s, fall, "shade_foot")]
    if st.composition == "photo":
        ph = y0 + ch * (0.5 if square else 0.56)
        if said:  # the sentences and a headline of two lines need this much; the picture keeps over a quarter of the page
            ph = max(H_ * 0.27, min(ph, end - said[1] - (66 + 150 + (76 if s.kicker or bw else 0)) * u))
        if st.presenter is not None:
            out.append(_presenter(s, st, (0, 0, W, ph * 1.12), face=0.5, at=(0.8 if st.diagram else 0.5, 0.36), shape="melt"))
        elif s.image is not None:
            from brain_nexus.media.creative import photo as PH

            pic, _c = PH.place(s, 0, 0, W, ph * 1.1, at=(0.64 if st.diagram else 0.5, 0.5), css="mask-image:linear-gradient(180deg,#000 66%,transparent 99%);")
            out += [pic, _shade(s, f"linear-gradient(180deg,color-mix(in srgb,{bg} 60%,transparent) 0%,transparent {ph * 0.35 / H_ * 100:.0f}%)")]
        gh = LEAST * W + 32 * u
        face = next((q["face"]["x"] for q in s.placed if q["el"] == "presenter"), W)
        dw = min(W * 0.56, face - 30 * u - (x0 - 14 * u))  # the sheet ends before the face
        if st.diagram and dw >= 380 * u and ph - gh > y0 + 90 * u:  # otherwise the person or the picture is the one visual
            out.append(_glass(s, (x0 - 14 * u, ph - gh, dw, gh)))
            out.append(_visual(s, st, (x0 + 8 * u, ph - gh + 16 * u, dw - 44 * u, gh - 31 * u), size=1.15, glow=False))
        else:
            st.diagram, st.params = "", None  # the record names only what is shown
        kick, kw, kh = _pill(s, "kicker", s.kicker, x0, y0, ksize) if s.kicker else ("", 0, 0)
        ph += 30 * u
        if (kh or bw) and (st.presenter is not None or _covers(s, x0, y0, kw, kh) > 0.06):  # over the headline, never on the head or the thing
            kh = kh or 46 * u
            ph -= 0 if st.diagram else kh
            row = ph
            kick = _pill(s, "kicker", s.kicker, x0, ph, ksize)[0] if s.kicker else ""
            ph += kh + 20 * u
        rest = end - ph
        rows = min(rest * 0.6, _point_h(s, st, w, u)) if pts else 0
        if said:
            rows = said[1]
        elif square and pts:
            rows = 92 * u
        head, need = _headline(s, x0, ph, w, rest - rows - 36 * u, most=3, top=104 * u)
        py = ph + need + 36 * u
        out += [head, "" if not pts else _rows(s, st, x0, py, w, min(end - py, said[1] * 1.15), px=said[0]) if said else (
            _line_up if square else _columns)(s, st, x0, py, w, end - py)]
    elif st.composition == "summit":  # the visual stands on top, the headline carries it
        kick, _w, kh = _pill(s, "kicker", s.kicker, x0, y0, ksize) if s.kicker else ("", 0, 0)
        rows = 0 if not pts else said[1] if said else 84 * u if square else _point_h(s, st, w, u)
        _probe, need = _headline(s, x0, 0, w, ch * share, most=most, top=122 * u)
        hy = end - rows - (26 * u if pts else 0) - need
        dy = y0 + kh + 24 * u if kh else y0
        out.append(_visual(s, st, (x0, dy, W - x0 - (W - x1 if st.diagram in _LISTS else 26 * u), hy - dy - 26 * u), size=1.45, flush=True))
        out.append(_shade(s, f"linear-gradient(180deg,transparent {(hy - 60 * u) / H_ * 100:.1f}%,color-mix(in srgb,{bg} 80%,transparent) {(hy + 30 * u) / H_ * 100:.1f}%)"))
        head, _n = _headline(s, x0, hy, w, need + 2, most=most, top=122 * u)
        out += [head, "" if not pts else _rows(s, st, x0, end - rows, w, rows, px=said[0]) if said else (
            _line_up if square else _columns)(s, st, x0, end - rows, w, rows)]
    elif st.composition == "panel":  # the headline first, the visual on a sheet of glass inside the margins
        kick, _w, kh = _pill(s, "kicker", s.kicker, x0, y0, ksize, solid=False) if s.kicker else ("", 0, 0)
        hy = y0 + kh + (26 * u if kh else 0)
        head, need = _headline(s, x0, hy, w, ch * share, most=most, top=128 * u)
        py = hy + need + 36 * u
        if square and pts and not said:
            box = (W * 0.434, py, x1 - W * 0.434, end - py)
            out += [_glass(s, box), _visual(s, st, (box[0] + 22 * u, box[1] + 28 * u, box[2] - 44 * u, box[3] - 50 * u), size=1.02, glow=False)]
            rows_html = _rows(s, st, x0, py + 10 * u, W * W_PANEL - x0, end - py - 20 * u, most=172 * u)
        else:
            rows = said[1] if said else len(st.points) * 62 * u if pts else 0
            box = (x0, py, x1 - x0, end - py - rows - (30 * u if pts else 0))
            out += [_glass(s, box), _visual(s, st, (box[0] + 26 * u, box[1] + 24 * u, box[2] - 52 * u, box[3] - 46 * u), size=1.4, glow=False)]
            rows_html = _rows(s, st, x0, end - rows, w, rows, px=said[0] if said else 0) if pts else ""
        out += [head, rows_html]
    else:  # diagonal: a field of the brand's strong colour cuts through the frame and carries the headline
        field_c = p.accent if not st.dark else from_hls(hls(p.primary)[0], 0.34, min(0.85, max(0.55, hls(p.primary)[2])))
        on = "#0B0F14" if contrast("#0B0F14", field_c) > contrast("#FFFFFF", field_c) else "#FFFFFF"
        name_on = (on, field_c)
        kick, _w, kh = _pill(s, "kicker", s.kicker, x0, y0, ksize, solid=st.dark) if s.kicker else ("", 0, 0)
        hy = y0 + kh + (24 * u if kh else 0)
        head, need = _headline(s, x0, hy, w, ch * share, most=most, top=122 * u, colour=on, mark=p.accent if st.dark and contrast(p.accent, field_c) >= 3 else on)
        a, b = hy + need + (56 if square else 140) * u, hy + need + (16 if square else 26) * u
        out.append(f'<div class="art" data-layer="artwork" data-el="field" style="{_box(0, 0, W, a)}filter:drop-shadow(0 {_px(16 * u)} {_px(26 * u)} rgba(0,0,0,.35))">'
                   f'<svg viewBox="0 0 {_f(W)} {_f(a)}" preserveAspectRatio="none"><path d="M0 0H{_f(W)}V{_f(b)}L0 {_f(a)}Z" fill="{field_c}"/>'
                   f'<path d="M{_f(W * 0.62)} 0H{_f(W)}V{_f(b)}L{_f(W * 0.3)} {_f(b + (a - b) * 0.7)}Z" fill="{mix(field_c, "#FFFFFF", 0.12)}" opacity="0.6"/>'
                   f'<path d="M0 {_f(a - 5 * u)}L{_f(W)} {_f(b - 5 * u)}" stroke="{p.accent if st.dark else p.display}" stroke-width="{_f(10 * u)}"/></svg></div>')
        rows = said[1] if said else (88 if square else 108) * u if pts else 0
        dy = hy + need + (72 if square else 108) * u  # its first words stand clear of the slanted edge
        out.append(_visual(s, st, (x0, dy, w, end - rows - (16 * u if pts else 0) - dy), size=1.4, flush=True))
        out += [head, "" if not pts else _rows(s, st, x0, end - rows, w, rows, px=said[0]) if said else _flow(s, st, x0, end - rows, w, rows)]
    return "".join(out) + kick + low + _brand(s, 26 * u, None, row + ksize * 0.9, name_on)[0]


def _point_h(s: PageSpec, st: Still, w: float, u: float) -> float:
    """How tall the points are side by side."""
    n = max(1, len(st.points))
    cw = (w - 26 * u * (n - 1)) / n
    lh = 1.32 if s.language == "hi" else 1.1
    most = max((sum(1 for _ in _wrap(s, t, cw / (41 * u))) for t in st.points), default=0)
    return (18 + (60 if _numbers(s, st) else 0) + most * 41 * lh + 8) * u


def _wrap(s: PageSpec, text: str, em: float) -> list[str]:
    rows: list[str] = []
    for word in text.split():
        if rows and _em(s, f"{rows[-1]} {word}", 700, 0) <= em * 0.98:
            rows[-1] += f" {word}"
        else:
            rows.append(word)
    return rows


def _graphic_wide(s: PageSpec, st: Still) -> str:
    u, W, H_ = _u(s), float(s.width), float(s.height)
    x0, y0, x1, y1 = float(s.safe["left_px"]), float(s.safe["top_px"]), W - s.safe["right_px"], H_ - s.safe["bottom_px"]
    tw = W * 0.48 - x0
    out = [_place(s, st)]
    if st.presenter is not None:
        out.append(_presenter(s, st, (W * 0.56, 0, W * 0.44, H_), face=0.36, at=(0.6, 0.33), shape="slant"))
    elif s.image is not None:
        from brain_nexus.media.creative import photo as PH

        out.append(PH.place(s, W * 0.44, 0, W * 0.56, H_, css="mask-image:linear-gradient(90deg,transparent,#000 40%);")[0])
    if st.diagram:
        out.append(_visual(s, st, (W * 0.5, H_ * (0.55 if st.presenter or s.image else 0.06), W * 0.475, H_ * (0.41 if st.presenter or s.image else 0.88)), size=1.35))
    low, lh = _low(s, st, x0, y1, tw)
    kick, _w, kh = _pill(s, "kicker", s.kicker, x0, y0, 34 * u) if s.kicker else ("", 0, 0)
    end = y1 - lh - 30 * u
    rows = min(300 * u, (end - y0) * 0.42) if st.points else 0
    px = 0.0
    if st.points and _most_lines(s, st, tw - 95 * u, min(54, (rows / u - 28) / 3 * 0.6)) > 1:  # whole sentences
        words = tw - 72 * u
        px = next((q for q in SAID_PX if _most_lines(s, st, words, q) <= 2), SAID_PX[-1])
    head, _n = _headline(s, x0, y0 + kh + 24 * u, tw, end - rows - y0 - kh - 60 * u, most=4, top=118 * u, just="center")
    return "".join(out) + kick + head + (_rows(s, st, x0, end - rows, tw, rows, px=px) if rows else "") + low + _brand(s, 26 * u)[0]


def _glass(s: PageSpec, box: Box, tilt: float = 0) -> str:
    u, p = _u(s), s.palette
    dark = luminance(p.background) < 0.2
    face = f"linear-gradient(160deg,{mix(p.surface, p.primary, 0.28 if dark else 0.04)},{mix(p.surface, p.background, 0.55 if dark else 0.0)})"
    return (f'<div class="art" data-layer="artwork" data-el="sheet" style="{_box(*box)}border-radius:{_px(34 * u)};background:{face};overflow:hidden;'
            f'border:{_px(2 * u)} solid {mix(p.surface, "#FFFFFF" if dark else p.primary, 0.22)};box-shadow:0 {_px(34 * u)} {_px(70 * u)} rgba(0,0,0,{0.5 if dark else 0.2});'
            + (f"transform:rotate({tilt}deg)" if tilt else "") + '"></div>')


def page(s: PageSpec, z: dict[str, float] | None = None) -> str:
    st = of(s)
    assert st is not None
    s.backdrop = True  # the place fills the frame down to its lower edge
    if st.kind == "slide":
        from brain_nexus.media.creative import series

        return series.page(s, st)
    if st.kind == "thumbnail":
        return _cover_wide(s, st) if _aspect(s) == "16:9" else _cover_tall(s, st)
    return _graphic(s, st)


def css(s: PageSpec) -> str:
    if of(s) is None:
        return ""
    u = _u(s)
    return f"""
.display mark{{background:none;color:var(--hl,var(--accent));padding:0}}
.still_pill{{position:absolute;display:flex;align-items:center;justify-content:center;border-radius:{_px(9 * u)}}}
.still_num{{color:var(--accent);font-weight:850;line-height:1;font-variant-numeric:tabular-nums lining-nums;letter-spacing:-0.03em}}
.still_line{{position:absolute;border-radius:{_px(3 * u)}}} .still_step{{position:absolute}}
.still_row{{flex-direction:row;align-items:center}} .still_cta{{position:absolute;display:flex;align-items:center;gap:{_px(16 * u)}}}
.still_foot{{overflow:visible}} .slide_foot .shquiet{{position:absolute;display:flex;flex-direction:column;justify-content:flex-end;font-weight:460}}
"""


__all__ = ["COMPOSITIONS", "Cut", "FAMILY", "Still", "category_of", "cut_presenter", "direct", "environment", "kin", "page", "short_line",
           "short_points", "split_title", "stage_palette", "strong_word", "wanted"]
