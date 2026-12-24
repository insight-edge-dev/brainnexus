"""Deterministic SVG charts from verified calculations (Mission 41 Lane C, operator-approved beyond RC4; sandbox).

A chart is drawn only from a ``finance.VerifiedCalculation`` (re-verified by the caller): series values, end labels
(the calculation's formatted figure, so the label equals the supporting claim) and axis ticks (a "nice" scale over
the verified range, recorded in ``ChartRender.axis_labels`` so QC can tell scale marks from claims). Build-up animation
hooks (``data-anim``) let the motion renderer draw the same chart at any progress: lines and areas reveal left to
right, bars grow with a stagger, end labels appear at the end.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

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


def _nice(vmax: float) -> tuple[float, int]:
    if vmax <= 0:
        return 1.0, 1
    raw = vmax / 4
    mag = 10 ** math.floor(math.log10(raw))
    step = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw)
    return step, max(1, math.ceil(vmax / step))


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


def chart_for(calc: VerifiedCalculation, palette: Palette, w: int, h: int, *, unit_px: float) -> ChartRender:
    kind, keys, fig_keys = CHART_FOR[calc.kind]
    series = [next(s for s in calc.series if s.key == k) for k in keys]
    ends = [calc.figure(k).text for k in fig_keys]
    if kind == "bars":
        return _bars(calc, series[0], ends[0], palette, w, h, unit_px)
    return _area(calc, series, ends, palette, w, h, unit_px)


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
    left, right, top, bottom = 118 * u, 34 * u, 56 * u, 54 * u
    return left, top, w - left - right, h - top - bottom


def _area(calc: VerifiedCalculation, series: list, ends: list[str], pal: Palette, w: int, h: int,
          u: float) -> ChartRender:
    px, py, pw, ph = _frame(w, h, u)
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
        out.append(f'<line x1="{px:.1f}" y1="{y:.1f}" x2="{px + pw:.1f}" y2="{y:.1f}" stroke="{pal.rule}" '
                   f'stroke-width="{1.4 * u:.2f}"/>')
        out.append(f'<text x="{px - 14 * u:.1f}" y="{y + fs_axis * 0.35:.1f}" text-anchor="end" '
                   f'style="{E_FONT};font-size:{fs_axis:.1f}px;font-variant-numeric:tabular-nums" '
                   f'fill="{pal.ink_muted}">{_esc(t)}</text>')
    stride = max(1, math.ceil(m / 6))
    for i, x in enumerate(xs):
        if i % stride == 0 or i == m - 1:
            lab = x.replace("Y", "Year ") if x.startswith("Y") else x.replace("M", "Month ")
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
    for si, s in enumerate(series):
        col = pal.data[si % len(pal.data)]
        ex, ey = X(m - 1), Y(s.points[-1][1])
        # the label sits left of the end point, above it unless a plotted line runs through that box (a falling
        # series comes down from the upper left): then below it; a label never covers the data it labels
        lw = len(ends[si]) * fs_end * 0.6
        ly = ey - 18 * u
        for cand in (ey - 18 * u, ey + 18 * u + fs_end * 0.8):
            if py + fs_end * 0.8 <= cand <= py + ph - 4 * u and not _crosses(
                    lines_px, ex - 18 * u - lw, ex - 18 * u, cand - fs_end * 0.8, cand + fs_end * 0.22, 4 * u):
                ly = cand
                break
        for prev in end_y_used:
            if abs(ly - prev) < fs_end * 1.2:
                ly = prev + fs_end * 1.25
        end_y_used.append(ly)
        out.append(f'<g data-anim="appear" data-at="0.98" style="opacity:1">'
                   f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="{9 * u:.1f}" fill="{pal.background}" stroke="{col}" '
                   f'stroke-width="{5 * u:.1f}"/>'
                   f'<text x="{ex - 18 * u:.1f}" y="{ly:.1f}" text-anchor="end" style="{E_FONT};'
                   f'font-size:{fs_end:.1f}px;font-weight:760;font-variant-numeric:tabular-nums;paint-order:stroke" '
                   f'fill="{pal.display}" stroke="{pal.background}" stroke-width="{7 * u:.1f}" stroke-linejoin="round">'
                   f'{_esc(ends[si])}</text></g>')  # a background halo keeps gridlines out of the label
    # legend
    lx = px
    for si, s in enumerate(series):
        col = pal.data[si % len(pal.data)]
        out.append(f'<rect x="{lx:.1f}" y="{py - 40 * u:.1f}" width="{26 * u:.1f}" height="{8 * u:.1f}" rx="{4 * u:.1f}" '
                   f'fill="{col}"/><text x="{lx + 36 * u:.1f}" y="{py - 30 * u:.1f}" style="{E_FONT};'
                   f'font-size:{fs_leg:.1f}px;font-weight:600" fill="{pal.ink}">{_esc(s.label)}</text>')
        lx += (56 + 13 * len(s.label)) * u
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
        out.append(f'<line x1="{px:.1f}" y1="{y:.1f}" x2="{px + pw:.1f}" y2="{y:.1f}" stroke="{pal.rule}" '
                   f'stroke-width="{1.4 * u:.2f}"/><text x="{px - 14 * u:.1f}" y="{y + 8 * u:.1f}" text-anchor="end" '
                   f'style="{E_FONT};font-size:{22 * u:.1f}px" fill="{pal.ink_muted}">{_esc(t)}</text>')
    base = py + ph
    for i, (x, v) in enumerate(s.points):
        bx = px + pw * (i + 0.5) / m - bw / 2
        full = ph * (v / top)
        col = pal.data[0] if i < m - 1 else pal.accent
        out.append(f'<rect data-anim="bar" data-full="{full:.1f}" data-base="{base:.1f}" data-delay="{i / (m + 2):.3f}" '
                   f'x="{bx:.1f}" y="{base - full:.1f}" width="{bw:.1f}" height="{full:.1f}" rx="{6 * u:.1f}" '
                   f'fill="{col}"/>')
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


__all__ = ["CHART_FOR", "ChartRender", "chart_for"]
