"""Deterministic SVG charts from verified calculations and supplied, sourced data (Mission 41 Lane C, operator-approved beyond RC4; sandbox).

A chart is drawn only from a ``finance.VerifiedCalculation`` (re-verified by the caller): series values, end labels
(the calculation's formatted figure, so the label equals the supporting claim) and axis ticks (a "nice" scale over
the verified range, recorded in ``ChartRender.axis_labels`` so QC can tell scale marks from claims). Build-up animation
hooks (``data-anim``) let the motion renderer draw the same chart at any progress: lines and areas reveal left to
right, bars grow with a stagger, end labels appear at the end.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from brain_nexus.media.creative.dataset import Numbers, SourcedDataset, value_text
from brain_nexus.media.creative.finance import VerifiedCalculation, axis_text
from brain_nexus.media.creative.palette import Palette

E_FONT = "font-family:'BN Sans','BN Fallback'"


@dataclass
class ChartRender:
    svg: str
    kind: str
    series: list[str]
    axis_labels: list[str] = field(default_factory=list)
    end_labels: list[str] = field(default_factory=list)
    calc_id: str = ""
    params: dict[str, object] | None = None  # of an illustrative diagram: what it was drawn with


def _nice(vmax: float) -> tuple[float, int]:
    if vmax <= 0:
        return 1.0, 1
    raw = vmax / 4
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    return step, max(1, math.ceil(vmax / step))


def _every(gap: float, fs: float) -> int:
    """Draw every how-manieth scale mark so that two labels never touch in a low chart."""
    return max(1, math.ceil(fs * 1.35 / max(gap, 0.01)))


def _esc(s: str) -> str:
    import html

    return html.escape(s, quote=True)


CHART_FOR: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    # kind -> (chart type, series keys, end-label figure keys in the same order)
    "sip_growth": ("area_line", ("value", "invested"), ("final_value", "invested")),
    "lumpsum_growth": ("area_line", ("value",), ("final_value",)),
    "inflation_erosion": ("area_line", ("real_value",), ("real_value",)),
    "cost_of_delay": ("area_line", ("start_now", "start_later"), ("start_now", "start_later")),
    "expense_ratio_drag": ("area_line", ("low_cost", "high_cost"), ("value_low_cost", "value_high_cost")),
    "emergency_fund": ("bars", ("buffer",), ("target",)),
}


# supplied data -> (chart type, series keys): drawn by ``_line`` (own range, never an area), ``_rows`` or ``_board``
DATASET_CHART: dict[str, tuple[str, tuple[str, ...]]] = {
    "dataset_trend": ("line", ("supplied",)), "dataset_compare": ("rows", ("supplied",)),
    "dataset_snapshot": ("board", ("supplied",))}


def chart_kind(calc: Numbers) -> tuple[str, tuple[str, ...]]:
    return DATASET_CHART[calc.kind] if isinstance(calc, SourcedDataset) else CHART_FOR[calc.kind][:2]


def chart_for(calc: Numbers, palette: Palette, w: int, h: int, *, unit_px: float, hero: str = "") -> ChartRender:
    """``hero``: the figure already shown large beside the chart; a low chart does not repeat it."""
    if isinstance(calc, SourcedDataset):
        return {"line": _line, "rows": _rows, "board": _board}[DATASET_CHART[calc.kind][0]](calc, palette, w, h, unit_px)
    kind, keys, fig_keys = CHART_FOR[calc.kind]
    series = [next(s for s in calc.series if s.key == k) for k in keys]
    ends = [calc.figure(k).text for k in fig_keys]
    if kind == "bars":
        return _bars(calc, series[0], ends[0], palette, w, h, unit_px)
    return _area(calc, series, ends, palette, w, h, unit_px, hero=hero)


def _crosses(lines: list[list[tuple[float, float]]], x0: float, x1: float, y0: float, y1: float, pad: float) -> bool:
    """True when any polyline passes through the box [x0, x1] x [y0, y1] (grown by ``pad``)."""
    x0, x1, y0, y1 = x0 - pad, x1 + pad, y0 - pad, y1 + pad
    for pts in lines:
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            lo, hi = max(x0, min(ax, bx)), min(x1, max(ax, bx))
            if lo > hi:
                continue
            ya = ay if bx == ax else ay + (by - ay) * (lo - ax) / (bx - ax)
            yb = ay if bx == ax else ay + (by - ay) * (hi - ax) / (bx - ax)
            if max(ya, yb) >= y0 and min(ya, yb) <= y1:
                return True
    return False


def _frame(w: int, h: int, u: float) -> tuple[float, float, float, float]:
    left, right, top, bottom = 118 * u, 50 * u, 56 * u, 54 * u
    return left, top, w - left - right, h - top - bottom


def _area(calc: VerifiedCalculation, series: list, ends: list[str], pal: Palette, w: int, h: int,
          u: float, in_legend: bool = False, hero: str = "") -> ChartRender:
    """``in_legend``: the end values stand in the legend, one line per series, instead of beside the lines. In a low
    chart without the ``hero`` figure they fit on one line over the full width, and the lines keep their height."""
    px, py, pw, ph = _frame(w, h, u)
    row, inside = 32 * u, False
    told = ["" if e == hero and h < 340 * u else e for e in ends]
    long = [36 + 11.8 * (len(s.label) + (len(e) + 1 if e else 0)) for s, e in zip(series, told, strict=True)]
    one = in_legend and h < 340 * u and (sum(long) + 34 * (len(long) - 1)) * u <= w - 12 * u
    if one:
        py, ph = 48 * u, h - 94 * u
    elif in_legend:  # in the corner the lines leave free, otherwise above the chart
        wide = max(36 + 13 * (len(s.label) + len(e) + 2) for s, e in zip(series, ends, strict=True)) * u
        peak = max(v for s in series for _, v in s.points) or 1.0
        t0, th = 24 * u, h - 78 * u
        grown = [[(px + pw * i / (len(s.points) - 1), t0 + th * (1 - v / peak * 0.98)) for i, (_, v) in enumerate(s.points)]
                 for s in series]
        inside = wide < pw * 0.8 and not _crosses(grown, px, px + wide, t0 - 10 * u, t0 + row * len(series), 10 * u)
        if inside:
            py, ph = t0, th
        else:
            py, ph = py + row * (len(series) - 1), ph - row * (len(series) - 1)
    low = h < 300 * u and len(series) == 1  # a low chart of one series: its label stands beside the chart, no legend
    said = low and ends[0] == hero  # the page prints this figure large above the chart: the line gets the label's room
    if said:
        py, ph = 16 * u, h - 74 * u
    elif low:
        py, ph = 36 * u, ph + 20 * u
    vmax = max(v for s in series for _, v in s.points)
    step, n = _nice(vmax)
    top = step * n
    xs = [x for x, _ in series[0].points]
    m = len(xs)

    def X(i: int) -> float:
        return px + pw * (i / (m - 1))

    def Y(v: float) -> float:
        return py + ph * (1 - v / top)

    fs_axis, fs_end, fs_leg = 22 * u, 30 * u, 22 * u
    every = _every(ph / n, fs_axis)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
           f'<defs><clipPath id="rv"><rect data-anim="reveal" data-full="{pw + 8 * u:.1f}" x="{px - 4 * u:.1f}" '
           f'y="0" width="{pw + 8 * u:.1f}" height="{h}"/></clipPath>'
           f'<linearGradient id="ga" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{pal.data[0]}" '
           f'stop-opacity="0.34"/><stop offset="1" stop-color="{pal.data[0]}" stop-opacity="0.02"/></linearGradient>'
           '</defs>']
    labels: list[str] = []
    for k in range(n + 1):
        v = step * k
        y = Y(v)
        t = axis_text(v, series[0].unit) if v > 0 else "0"
        labels.append(t)
        if k % every:
            continue
        out.append(f'<line x1="{px:.1f}" y1="{y:.1f}" x2="{px + pw:.1f}" y2="{y:.1f}" stroke="{pal.rule}" '
                   f'stroke-width="{1.4 * u:.2f}"/>')
        out.append(f'<text x="{px - 14 * u:.1f}" y="{y + fs_axis * 0.35:.1f}" text-anchor="end" '
                   f'style="{E_FONT};font-size:{fs_axis:.1f}px;font-variant-numeric:tabular-nums" '
                   f'fill="{pal.ink_muted}">{_esc(t)}</text>')
    names = [x.replace("Y", "Year ") if x.startswith("Y") else x.replace("M", "Month ") for x in xs]
    room = max(len(t) for t in names) * fs_axis * 0.62  # labels never touch, however large they are drawn
    stride = max(1, math.ceil(m / 6), math.ceil(room * (m - 1) / pw))
    for i, lab in enumerate(names):
        if i == m - 1 or (i % stride == 0 and pw * (m - 1 - i) / (m - 1) >= room):
            labels.append(lab)
            out.append(f'<text x="{X(i):.1f}" y="{py + ph + 38 * u:.1f}" text-anchor="middle" '
                       f'style="{E_FONT};font-size:{fs_axis:.1f}px" fill="{pal.ink_muted}">{_esc(lab)}</text>')
    out.append('<g clip-path="url(#rv)">')
    for si, s in enumerate(series):
        col = pal.data[si % len(pal.data)]
        pts = [(X(i), Y(v)) for i, (_, v) in enumerate(s.points)]
        line = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(pts))
        if si == 0:
            area = line + f" L{pts[-1][0]:.1f},{py + ph:.1f} L{pts[0][0]:.1f},{py + ph:.1f} Z"
            out.append(f'<path d="{area}" fill="url(#ga)"/>')
        dash = f' stroke-dasharray="{10 * u:.1f} {8 * u:.1f}"' if si == 1 else ""
        out.append(f'<path d="{line}" fill="none" stroke="{col}" stroke-width="{(6 if si == 0 else 4) * u:.1f}" '
                   f'stroke-linejoin="round" stroke-linecap="round"{dash}/>')
    out.append("</g>")
    lines_px = [[(X(i), Y(v)) for i, (_, v) in enumerate(s.points)] for s in series]
    end_y_used: list[float] = []
    crossed = False  # a label found no place clear of the lines
    for si, s in enumerate(series):
        col = pal.data[si % len(pal.data)]
        ex, ey = X(m - 1), Y(s.points[-1][1])
        # the label sits left of the end point, above it unless a plotted line runs through that box (a falling
        # series comes down from the upper left): then below it; a label never covers the data it labels
        lw = len(ends[si]) * fs_end * 0.6
        ly = ey - 18 * u
        lower = [ey + 18 * u + fs_end * (0.8 + 0.4 * k) for k in range(8)] if len(series) > 1 else [ey + 18 * u + fs_end * 0.8]
        for cand in (ey - 18 * u, *lower):  # of two rising series the lower one's label goes further down
            if py + fs_end * 0.8 <= cand <= py + ph - 4 * u and all(
                    abs(cand - prev) >= fs_end * 1.2 for prev in end_y_used) and not _crosses(
                    lines_px, ex - 18 * u - lw, ex - 18 * u, cand - fs_end * 0.8, cand + fs_end * 0.22, 4 * u):
                ly = cand
                break
        else:
            crossed = True
        for prev in end_y_used:
            if abs(ly - prev) < fs_end * 1.2:
                ly = prev + fs_end * 1.25
        end_y_used.append(ly)
    # a value beside the wrong line is worse than none there: when the labels would stand in another order than their
    # lines or nearer to another line's end (a low chart has no room), the values move into the legend, next to the name of their series
    rank = sorted(range(len(series)), key=lambda i: -series[i].points[-1][1])
    at = [Y(s.points[-1][1]) for s in series]
    mid = [y - fs_end * 0.35 for y in end_y_used]
    order = any(end_y_used[a] >= end_y_used[b] for a, b in zip(rank, rank[1:], strict=False))
    nearer = any(abs(mid[i] - y) < abs(mid[i] - at[i]) for i in range(len(series)) for y in at)
    if len(series) > 1 and not in_legend and (crossed or order or nearer):
        return _area(calc, series, ends, pal, w, h, u, True, hero)
    for si, s in enumerate(series):
        col = pal.data[si % len(pal.data)]
        ex, ey, ly = X(m - 1), Y(s.points[-1][1]), end_y_used[si]
        words = "" if in_legend or said else ends[si]
        out.append(f'<g data-anim="appear" data-at="0.98" style="opacity:1">'
                   f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="{9 * u:.1f}" fill="{pal.background}" stroke="{col}" '
                   f'stroke-width="{5 * u:.1f}"/>'
                   f'<text x="{ex - 18 * u:.1f}" y="{ly:.1f}" text-anchor="end" style="{E_FONT};'
                   f'font-size:{fs_end:.1f}px;font-weight:760;font-variant-numeric:tabular-nums;paint-order:stroke" '
                   f'fill="{pal.display}" stroke="{pal.background}" stroke-width="{7 * u:.1f}" stroke-linejoin="round">'
                   f'{_esc(words)}</text></g>')  # a background halo keeps gridlines out of the label
    # legend
    lx, ly = (px + 12 * u, py + 26 * u) if inside else (
        (4 * u, py - 26 * u) if one else (px, py - 30 * u - (row * (len(series) - 1) if in_legend else 0)))
    halo = f' stroke="{pal.background}" stroke-width="{7 * u:.1f}" stroke-linejoin="round" paint-order="stroke"' if inside else ""
    for si, s in enumerate([] if low else series):
        col = pal.data[si % len(pal.data)]
        value = (f' <tspan dx="{4 * u:.1f}" style="font-weight:760" fill="{pal.display}">{_esc(told[si])}</tspan>'
                 if in_legend and told[si] else "")
        out.append(f'<rect x="{lx:.1f}" y="{ly - 10 * u:.1f}" width="{26 * u:.1f}" height="{8 * u:.1f}" rx="{4 * u:.1f}" '
                   f'fill="{col}"/><text x="{lx + 36 * u:.1f}" y="{ly:.1f}" style="{E_FONT};'
                   f'font-size:{fs_leg:.1f}px;font-weight:600" fill="{pal.ink}"{halo}>{_esc(s.label)}{value}</text>')
        lx, ly = (lx + (long[si] + 34) * u, ly) if one else (lx, ly + row) if in_legend else (lx + (56 + 13 * len(s.label)) * u, ly)
    out.append("</svg>")
    return ChartRender(svg="".join(out), kind="area_line", series=[s.key for s in series], axis_labels=labels,
                       end_labels=list(ends), calc_id=calc.calc_id)


def _bars(calc: VerifiedCalculation, s, end: str, pal: Palette, w: int, h: int, u: float) -> ChartRender:
    px, py, pw, ph = _frame(w, h, u)
    vmax = max(v for _, v in s.points)
    step, n = _nice(vmax)
    top = step * n
    m = len(s.points)
    bw = pw / m * 0.62
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">']
    labels: list[str] = []
    for k in range(n + 1):
        v = step * k
        y = py + ph * (1 - v / top)
        t = axis_text(v, s.unit) if v > 0 else "0"
        labels.append(t)
        if k % _every(ph / n, 22 * u):
            continue
        out.append(f'<line x1="{px:.1f}" y1="{y:.1f}" x2="{px + pw:.1f}" y2="{y:.1f}" stroke="{pal.rule}" '
                   f'stroke-width="{1.4 * u:.2f}"/><text x="{px - 14 * u:.1f}" y="{y + 8 * u:.1f}" text-anchor="end" '
                   f'style="{E_FONT};font-size:{22 * u:.1f}px" fill="{pal.ink_muted}">{_esc(t)}</text>')
    base = py + ph
    room = max(len(x.replace("M", "Month ")) for x, _ in s.points) * 20 * u * 0.6
    stride = max(1, math.ceil(room * m / pw))  # labels that would touch are left out, the last one never
    for i, (x, v) in enumerate(s.points):
        bx = px + pw * (i + 0.5) / m - bw / 2
        full = ph * (v / top)
        col = pal.data[0] if i < m - 1 else pal.accent
        out.append(f'<rect data-anim="bar" data-full="{full:.1f}" data-base="{base:.1f}" data-delay="{i / (m + 2):.3f}" '
                   f'x="{bx:.1f}" y="{base - full:.1f}" width="{bw:.1f}" height="{full:.1f}" rx="{6 * u:.1f}" '
                   f'fill="{col}"/>')
        if (m - 1 - i) % stride:
            continue
        lab = x.replace("M", "Month ")
        labels.append(lab)
        out.append(f'<text x="{bx + bw / 2:.1f}" y="{base + 36 * u:.1f}" text-anchor="middle" style="{E_FONT};'
                   f'font-size:{20 * u:.1f}px" fill="{pal.ink_muted}">{_esc(lab)}</text>')
    lx = px + pw * (m - 0.5) / m
    out.append(f'<g data-anim="appear" data-at="0.98"><text x="{lx:.1f}" y="{py - 12 * u:.1f}" text-anchor="end" '
               f'style="{E_FONT};font-size:{30 * u:.1f}px;font-weight:760" fill="{pal.display}">{_esc(end)}</text></g>')
    out.append("</svg>")
    return ChartRender(svg="".join(out), kind="bars", series=[s.key], axis_labels=labels, end_labels=[end],
                       calc_id=calc.calc_id)


def _txt(x: float, y: float, s: str, size: float, fill: str, *, anchor: str = "start", weight: int = 500,
         extra: str = "") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" style="{E_FONT};font-size:{size:.1f}px;'
            f'font-weight:{weight};font-variant-numeric:tabular-nums" fill="{fill}" {extra}>{_esc(s)}</text>')


def _open(w: int, h: int, defs: str = "") -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">{defs}'


def _line(ds: SourcedDataset, pal: Palette, w: int, h: int, u: float) -> ChartRender:
    """A supplied series over its own range: a line without a filled area (the scale need not start at zero, so an area
    would overstate the change); first, last and the extremes are labelled."""
    pts, unit = ds.series[0].points, ds.request.unit
    vals = [v for _x, v in pts]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or max(abs(hi), 1.0) * 0.1
    raw = span * 1.25 / 4
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    b0, b1 = math.floor((lo - span * 0.08) / step) * step, math.ceil((hi + span * 0.08) / step) * step
    if lo >= 0:
        b0 = max(0.0, b0)
    n = round((b1 - b0) / step)
    ticks = [round(b0 + step * k, 6) for k in range(n + 1)]
    labs = [value_text(t, unit) for t in ticks]
    fs, fe = 22 * u, 30 * u
    px = max(len(t) for t in labs) * fs * 0.56 + 22 * u
    pw, py, ph = w - px - 40 * u, 46 * u, h - 46 * u - 56 * u
    m = len(pts)

    def X(i: int) -> float:
        return px + 14 * u + (pw - 14 * u) * i / (m - 1)

    def Y(v: float) -> float:
        return py + ph * (1 - (v - b0) / ((b1 - b0) or 1))

    out = [_open(w, h, f'<defs><clipPath id="rv"><rect data-anim="reveal" data-full="{pw + 40 * u:.1f}" x="{px:.1f}" '
                       f'y="0" width="{pw + 40 * u:.1f}" height="{h}"/></clipPath></defs>')]
    for k, (t, lab) in enumerate(zip(ticks, labs, strict=True)):
        if k % _every(ph / n, fs):
            continue
        out.append(f'<line x1="{px:.1f}" y1="{Y(t):.1f}" x2="{px + pw:.1f}" y2="{Y(t):.1f}" stroke="{pal.rule}" '
                   f'stroke-width="{1.4 * u:.2f}"/>' + _txt(px - 12 * u, Y(t) + fs * 0.35, lab, fs, pal.ink_muted,
                                                            anchor="end"))
    longest = max(len(x) for x, _v in pts)
    stride = max(1, math.ceil(m * (longest * 13 + 18) / 800))  # by the text, not by the box: the same labels anywhere
    shown = [i for i in range(m) if i % stride == 0 and m - 1 - i >= stride or i == m - 1 or i == 0]
    for i in shown:
        labs.append(pts[i][0])
        anchor = "start" if i == 0 else "end" if i == m - 1 else "middle"
        out.append(_txt(X(i) if i else px, py + ph + 40 * u, pts[i][0], fs, pal.ink_muted, anchor=anchor))
    d = " ".join(f"{'L' if i else 'M'}{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(vals))
    out.append(f'<g clip-path="url(#rv)"><path d="{d}" fill="none" stroke="{pal.data[0]}" stroke-width="{6 * u:.1f}" '
               'stroke-linejoin="round" stroke-linecap="round"/></g>')
    marks = list(dict.fromkeys([m - 1, vals.index(hi), vals.index(lo), 0]))
    line = [[(X(i), Y(v)) for i, v in enumerate(vals)]]
    ends, used = [], []
    for i in marks:
        t = value_text(vals[i], unit)
        lw = len(t) * fe * 0.58
        x0 = min(max(X(i) - lw / 2, px + 4 * u), px + pw + 34 * u - lw)
        spot = None
        for ly in ((Y(vals[i]) - 22 * u, Y(vals[i]) + 22 * u + fe * 0.8) if vals[i] >= (lo + hi) / 2
                   else (Y(vals[i]) + 22 * u + fe * 0.8, Y(vals[i]) - 22 * u)):
            box = (x0, x0 + lw, ly - fe * 0.8, ly + fe * 0.2)
            if fe * 0.8 <= ly <= py + ph + 4 * u and not _crosses(line, *box, 2 * u) and not any(
                    box[0] < b[1] + 10 * u and b[0] < box[1] + 10 * u and box[2] < b[3] and b[2] < box[3] for b in used):
                spot = (ly, box)
                break
        if spot is None and i != m - 1:
            continue  # no clean place: the value stays readable on the axis, never on top of the line
        ly = spot[0] if spot else Y(vals[i]) - 22 * u
        used.append(spot[1] if spot else (x0, x0 + lw, ly - fe * 0.8, ly + fe * 0.2))
        col = pal.accent if i == m - 1 else pal.data[0]
        out.append(f'<g data-anim="appear" data-at="{0.98 if i == m - 1 else 0.1 + 0.85 * i / m:.2f}"><circle cx="{X(i):.1f}" '
                   f'cy="{Y(vals[i]):.1f}" r="{9 * u:.1f}" fill="{pal.background}" stroke="{col}" stroke-width="{5 * u:.1f}"/>'
                   + _txt(x0, ly, t, fe, pal.display, weight=760) + "</g>")
    ends = [value_text(vals[-1], unit)]
    return ChartRender(svg="".join(out) + "</svg>", kind="line", series=["supplied"], axis_labels=labs, end_labels=ends,
                       calc_id=ds.calc_id)


def _rows(ds: SourcedDataset, pal: Palette, w: int, h: int, u: float) -> ChartRender:
    """One horizontal bar per row from a zero line, each with its name and its value; the highest one is marked."""
    pts, unit = ds.series[0].points, ds.request.unit
    m = len(pts)
    texts = [value_text(v, unit) for _x, v in pts]
    vmax, vmin = max(0.0, *(v for _x, v in pts)), min(0.0, *(v for _x, v in pts))
    rh = h / m
    fs = min(30 * u, rh * 0.3)
    stacked = rh > 74 * u  # the name above its bar when there is height, else left of it
    name_w = 0 if stacked else max(len(x) for x, _v in pts) * fs * 0.56 + 18 * u
    val_w = max(len(t) for t in texts) * fs * 1.1 * 0.6 + 22 * u
    neg_w = val_w if vmin < 0 else 0
    x0, x1 = name_w + neg_w, w - val_w
    zero = x0 + (x1 - x0) * (-vmin / ((vmax - vmin) or 1))
    bh = min(rh * (0.42 if stacked else 0.62), 64 * u)
    top_i = max(range(m), key=lambda i: pts[i][1])
    out = [_open(w, h)]
    for i, (lab, v) in enumerate(pts):
        cy = rh * i + rh / 2
        by = rh * i + rh * 0.92 - bh if stacked else cy - bh / 2
        bw = (x1 - x0) * abs(v) / ((vmax - vmin) or 1)
        bx = zero if v >= 0 else zero - bw
        out.append(_txt(0, by - fs * 0.42, lab, fs, pal.ink, weight=600) if stacked
                   else _txt(name_w - 18 * u, cy + fs * 0.35, lab, fs, pal.ink, anchor="end", weight=600))
        out.append(f'<rect data-anim="grow" data-full="{bw:.1f}" data-zero="{zero:.1f}" data-neg="{int(v < 0)}" x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" '
                   f'height="{bh:.1f}" rx="{min(6 * u, bh / 2):.1f}" fill="{pal.accent if i == top_i else pal.data[0]}"/>')
        out.append(_txt(bx + bw + 14 * u if v >= 0 else bx - 14 * u, by + bh / 2 + fs * 1.1 * 0.35, texts[i], fs * 1.1,
                        pal.display, anchor="start" if v >= 0 else "end", weight=760))
    return ChartRender(svg="".join(out) + "</svg>", kind="rows", series=["supplied"], axis_labels=[x for x, _v in pts],
                       end_labels=texts, calc_id=ds.calc_id)


def _board(ds: SourcedDataset, pal: Palette, w: int, h: int, u: float) -> ChartRender:
    """The rows of a snapshot: name, value, and the change with its sign and an arrow (never by colour alone)."""
    unit, rows = ds.request.unit, ds.request.rows
    m = len(rows)
    rh = h / m
    fs = min(34 * u, rh * 0.36, w / 27)
    out, labs, ends = [_open(w, h)], [], []
    for i, (r, (_l, ch, sign)) in enumerate(zip(rows, ds.changes, strict=True)):
        cy, t = rh * i + rh / 2, value_text(r.value, unit)
        if i:
            out.append(f'<line x1="0" y1="{rh * i:.1f}" x2="{w}" y2="{rh * i:.1f}" stroke="{pal.rule}" '
                       f'stroke-width="{1.4 * u:.2f}"/>')
        out.append(_txt(0, cy + fs * 0.35, r.label, fs, pal.ink, weight=600))
        out.append(_txt(w * 0.7, cy + fs * 0.35, t, fs * 1.08, pal.display, anchor="end", weight=760))
        s, ax = fs * 0.34, w * 0.76
        tri = (f"M{ax - s:.1f},{cy + s * 0.8:.1f} L{ax + s:.1f},{cy + s * 0.8:.1f} L{ax:.1f},{cy - s:.1f} Z" if sign > 0
               else f"M{ax - s:.1f},{cy - s * 0.8:.1f} L{ax + s:.1f},{cy - s * 0.8:.1f} L{ax:.1f},{cy + s:.1f} Z" if sign < 0
               else f"M{ax - s:.1f},{cy - 2 * u:.1f} h{2 * s:.1f} v{4 * u:.1f} h{-2 * s:.1f} Z")
        out.append(f'<path d="{tri}" fill="{pal.data[0] if sign > 0 else pal.accent if sign < 0 else pal.ink_muted}"/>')
        out.append(_txt(w, cy + fs * 0.35, ch, fs, pal.ink, anchor="end", weight=640))
        labs.append(r.label)
        ends += [t, ch]
    return ChartRender(svg="".join(out) + "</svg>", kind="board", series=["supplied"], axis_labels=labs, end_labels=ends,
                       calc_id=ds.calc_id)


__all__ = ["CHART_FOR", "ChartRender", "DATASET_CHART", "chart_for", "chart_kind"]
