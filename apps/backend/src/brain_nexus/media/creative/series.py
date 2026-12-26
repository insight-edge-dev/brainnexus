"""A directed carousel as one designed series (Mission 45, beyond RC4; sandbox, pre-T00).

Every slide stands in the same place: one drawn world runs behind the whole set, and swiping walks through it. The progress
bar, the brand, the slide's number, the fine print and the arrow never move. The cover asks and names what is inside, every
following slide says one thing (with the diagram that explains it, or with its own large number), and the last one repeats
the points and says what to do next. A set with photographs keeps its photo pages (``cards``).
"""

from __future__ import annotations

from typing import Any

from brain_nexus.media.creative import cards as C
from brain_nexus.media.creative import logo as LG
from brain_nexus.media.creative import stills as ST
from brain_nexus.media.creative.html import PageSpec, _aspect, _box, _px, _t, _u
from brain_nexus.media.creative.palette import contrast, luminance, mix
from brain_nexus.media.creative.shots import set_rows

KIND = "slide"


def suits(brief: Any) -> bool:
    """Every slide is a line with its words; a comparison, a table or a calculated chart keeps the pages that show it."""
    return len(brief.units) >= 3 and not any(u.sides or u.milestones or u.chart or u.figure or u.myth or u.fact for u in brief.units)


def direct(spec: PageSpec, brief: Any, unit: Any, *, category: str, diagram: str = "", params: dict[str, Any] | None = None, art_seed: int = 0) -> PageSpec:
    """``spec`` as one slide of the set; untouched where the set has photographs."""
    if spec.image is not None:
        return spec
    n = len(brief.units)
    titles = [u.headline.strip().rstrip(".") for u in brief.units[1:-1]]
    first, last = unit.index == 0, unit.index == n - 1
    # a set in light colours stands between two deep pages: the cover, which competes in a feed, and the call at the end
    g = brief.guide
    dark = g.light == "dark" if g is not None and g.light else ST.kin(category) == "markets" or luminance(spec.palette.background) < 0.2 or first or last
    spec.palette = ST.stage_palette(ST.house_palette(spec.palette, category), dark)
    seed = f"{brief.brief_sha256[:12] or brief.brief_id}|{art_seed}"  # one world for all slides
    spec.highlight = ST.strong_word(spec.headline, unit.highlight)
    if not first and not last:
        said = spec.body or " ".join(unit.points)
        spec.body = said[:1].upper() + said[1:]
    spec.family, spec.cards, spec.flip = ST.FAMILY, False, False
    spec.still = ST.Still(KIND, "cover" if first else "action" if last else "diagram" if diagram else "number", category, dark, seed,  # type: ignore[attr-defined]
                          diagram if not first and not last else "", params, titles if (last or (first and (g is None or g.density != "low"))) and len(titles) <= 4 else [],
                          brief.messaging.cta if last else "")
    return spec


def _world(s: PageSpec, st: ST.Still, i: int, n: int) -> str:
    """This slide's part of the one place behind the whole set."""
    env = ST.environment(st.category, s.palette, s.width * n, s.height, st.dark, st.seed)
    return (f'<div class="art" data-layer="artwork" data-el="artwork" style="{_box(0, 0, s.width, s.height)}overflow:hidden">'
            f'<div style="position:absolute;left:{_px(-i * s.width)};top:0;width:{_px(s.width * n)};height:{_px(s.height)}">{env}</div></div>')


def _progress(s: PageSpec, i: int, n: int, x: float, y: float, w: float) -> str:
    u, p = _u(s), s.palette
    g, h = 10 * u, 8 * u
    cw = (w - g * (n - 1)) / n
    return "".join(f'<div class="still_line" data-layer="surface" data-el="part_{k + 1}" style="{_box(x + k * (cw + g), y, cw, h)}'
                   f'background:{p.accent if k <= i else mix(p.ink, p.background, 0.72)}"></div>' for k in range(n))


def page(s: PageSpec, st: ST.Still) -> str:
    u, W, H_ = _u(s), float(s.width), float(s.height)
    i, n = (int(v) for v in s.counter.split("/"))
    i -= 1
    p = s.palette
    g = C.grid(s)
    x0, w, y0 = g.x, g.w, g.y
    veil = f"linear-gradient(180deg,color-mix(in srgb,{p.background} 55%,transparent) 0%,transparent 45%,color-mix(in srgb,{p.background} 70%,transparent) 88%)"
    name = s.brand_name.strip() or ("" if s.logos else s.kicker)
    top = LG.mark(s.logos, name, 28 * u, (p.background,), w * 0.4, f"position:absolute;left:{_px(x0)};top:{_px(y0 + 22 * u)}")[0] if s.logos else (
        f'<div class="col" style="{_box(x0, y0 + 24 * u, w, 40 * u)}justify-content:center">'
           + _t("brand", "caption", name, fit=False, layer="furniture", max_lines=1,
                style=f"font-size:{_px(27 * u)};line-height:1.25;font-weight:720;color:{p.ink};white-space:nowrap") + "</div>") if name else ""
    y, end = y0 + (92 if top else 48) * u, g.foot - 34 * u
    body = {"cover": _cover, "number": _number, "diagram": _drawn, "action": _action}[st.composition](s, st, i, x0, y, w, end)
    foot = f'<div class="slide_foot" style="--ink:{p.ink};--accent:{p.accent};--on-accent:{p.on_accent}">{C.fine(s, g, p.ink)}</div>'
    return _world(s, st, i, n) + ST._shade(s, veil, "shade") + body + _progress(s, i, n, x0, y0, w) + top + foot


def _said(s: PageSpec, text: str, x: float, y: float, w: float, px: float, *, lines: int, weight: int = 520, el: str = "body") -> tuple[str, float]:
    """Supporting words with their measured height."""
    if not text:
        return "", 0.0
    lh = 1.45 if s.language == "hi" else 1.28
    rows = min(lines, set_rows(s, text, px, w, weight))
    h = rows * px * lh + px * 0.2
    return (f'<div class="col" data-fit-box="{el}" style="{_box(x, y, w, h)}">'
            + _t(el, "body", text, max_lines=lines, style=f"font-size:{_px(px)};line-height:{lh};font-weight:{weight};color:{s.palette.ink};text-wrap:pretty") + "</div>", h)


def _cover(s: PageSpec, st: ST.Still, i: int, x: float, y: float, w: float, end: float) -> str:
    """The question as large as the page allows; below it, what the next slides hold."""
    u, tall = _u(s), _aspect(s) != "1:1"
    if st.points and ST._point_h(s, st, w, u) > (18 + 60 + 4 * 46) * u:  # whole sentences: the next slides say them, not the cover
        st.points = []
    rows = max(178 * u, ST._point_h(s, st, w, u)) if st.points else 0
    said, sh = _said(s, s.body, x, 0, w * 0.86, 42 * u, lines=2, weight=560)
    room = end - y - rows - sh - 80 * u
    head, need = ST._headline(s, x, y + 6 * u, w, room, most=4 if not tall else 5, top=(158 if not tall else 170) * u)
    out = [head]
    if said:
        out.append(_said(s, s.body, x, y + need + 34 * u, w * 0.86, 42 * u, lines=2, weight=560)[0])
    if st.points:
        out.append(ST._columns(s, st, x, end - rows, w, rows))
    return "".join(out)


def _numeral(s: PageSpec, i: int, x: float, y: float, w: float, h: float) -> str:
    """The number of the point as the picture of the slide: its cap on ``y``, ``h`` high."""
    p = s.palette
    px = min(h / 0.72, w / (ST._em(s, str(i), 850, 0) * 1.02))
    face = f"linear-gradient(170deg,{mix(p.accent, '#FFFFFF', 0.22)} 10%,{p.accent} 55%,{mix(p.accent, p.background, 0.45)} 100%)"
    return (f'<div class="art" data-layer="artwork" data-el="numeral" style="{_box(x, y, w, px * 0.72)}overflow:visible">'
            f'<div aria-hidden="true" style="position:absolute;left:{_px(-px * 0.04)};top:{_px(-px * 0.14)};font-size:{_px(px)};line-height:1;font-weight:850;'
            f'color:transparent;background:{face};-webkit-background-clip:text;background-clip:text;font-variant-numeric:lining-nums;white-space:nowrap">{i}</div></div>')


def _number(s: PageSpec, st: ST.Still, i: int, x: float, y: float, w: float, end: float) -> str:
    """One thing: its number as large as the upper half, its line across the whole page, its words below."""
    u = _u(s)
    h, size = end - y, 46 * u
    said, sh = _said(s, s.body, x, 0, w * 0.9, size, lines=5)
    room = h * 0.62 - (sh + 28 * u if said else 0)
    _head, need = ST._headline(s, x, 0, w, room, most=3, top=150 * u)
    y1 = end - need - (28 * u + sh if said else 0)
    head, _n = ST._headline(s, x, y1, w, need + 2, most=3, top=150 * u)
    y0 = y + 18 * u
    return _numeral(s, i, x, y0, w * 0.6, min(430 * u, y1 - 56 * u - y0)) + head + _said(s, s.body, x, y1 + need + 28 * u, w * 0.9, size, lines=5)[0]


def _drawn(s: PageSpec, st: ST.Still, i: int, x: float, y: float, w: float, end: float) -> str:
    """The point with the diagram that explains it, on a sheet that runs out of the frame on the side of the next slide."""
    u, W = _u(s), float(s.width)
    tall = _aspect(s) != "1:1"
    nw = 104 * u
    head, need = ST._headline(s, x + nw, y, w - nw, (200 if tall else 150) * u, most=2, top=92 * u)
    num = (f'<div class="still_num" data-layer="typography" data-el="point_n" style="position:absolute;left:{_px(x)};top:{_px(y - 6 * u)};font-size:{_px(120 * u)}">{i}</div>')
    size = (42 if tall else 38) * u
    said, sh = _said(s, s.body, x + nw, y + max(need, 0) + 18 * u, w - nw, size, lines=3)
    top = y + max(need + 18 * u + sh, 110 * u) + 26 * u
    box = (x, top, W - x + 40 * u, end - top)
    pic = ST._visual(s, st, (box[0] + 30 * u, box[1] + 22 * u, w - 34 * u, box[3] - 40 * u), size=1.2, glow=False)
    if st.low or not pic:
        st.composition, st.diagram, st.params = "number", "", None
        return _number(s, st, i, x, y, w, end)
    return ST._glass(s, box) + pic + num + head + said


def _action(s: PageSpec, st: ST.Still, i: int, x: float, y: float, w: float, end: float) -> str:
    """What to take along: the line, the points again with a tick, and the one thing to do now."""
    u, p = _u(s), s.palette
    bar = 104 * u if st.cta else 0.0
    low = end - (bar + 40 * u if bar else 0)
    row, lines = min(76 * u, (low - y) * 0.4 / max(1, len(st.points))), 1
    px = min(44 * u, row * 0.6)
    tick = row * 0.62 + 24 * u
    if any(set_rows(s, t, px, (w - tick) * 0.97, 640) > 1 for t in st.points):  # longer lines: each over two rows, never smaller
        row, lines, px = min(124 * u, (low - y) * 0.5 / len(st.points)), 2, 38 * u
        tick = 47 * u + 24 * u
        if row < 2 * px * 1.35 or any(set_rows(s, t, px, (w - tick) * 0.97, 640) > 2 for t in st.points):
            st.points = []  # the slides before have said them in full
    n = len(st.points)
    head, need = ST._headline(s, x, y + 6 * u, w, low - y - n * row - 50 * u, most=4, top=124 * u)
    out = [head]
    y1 = y + need + (low - y - need - n * row) * 0.5 + 6 * u
    for k, t in enumerate(st.points):
        yy, d = y1 + k * row, tick - 24 * u
        out.append(f'<div data-layer="surface" data-el="tick_{k + 1}" style="{_box(x, yy + (row - d) / 2, d, d)}position:absolute;border-radius:50%;background:{mix(p.accent, p.background, 0.78)}">'
                   f'<svg width="100%" height="100%" viewBox="0 0 24 24" aria-hidden="true"><path d="M6.6 12.6l3.6 3.6L17.6 8.6" fill="none" stroke="{p.accent}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg></div>'
                   f'<div class="col" data-fit-box="point_{k + 1}" data-fit-group="points" style="{_box(x + d + 24 * u, yy, w - d - 24 * u, row)}justify-content:center">'
                   + _t(f"point_{k + 1}", "subhead", t, max_lines=lines, style=f"font-size:{_px(px)};line-height:{1.35 if s.language == 'hi' else 1.2};font-weight:640;color:{p.ink}") + "</div>")
    if bar:
        on = "#0B0F14" if contrast("#0B0F14", p.accent) >= contrast("#FFFFFF", p.accent) else "#FFFFFF"
        size = 42 * u
        icon = f'<svg width="{_px(size * 0.8)}" height="{_px(size)}" viewBox="0 0 24 28" aria-hidden="true" style="flex:0 0 auto"><path d="M4 2h16v23l-8-6-8 6z" fill="{on}"/></svg>'
        out.append(f'<div class="still_cta" data-layer="surface" data-el="cta_field" style="{_box(x, end - bar, w, bar)}background:{p.accent};border-radius:{_px(18 * u)};padding:0 {_px(34 * u)}">{icon}'
                   + _t("cta", "body", st.cta, fit=False, max_lines=1, style=f"font-size:{_px(size)};line-height:1.25;font-weight:760;color:{on};white-space:nowrap") + "</div>")
    return "".join(out)


__all__ = ["KIND", "direct", "page", "suits"]
