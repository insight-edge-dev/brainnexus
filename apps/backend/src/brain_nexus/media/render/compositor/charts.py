"""SVG chart generators for financial data visualization (Mission 40 corrective, sandbox, pre-T00).

Generates inline SVG markup for embedding in HTML compositor templates.
All data must be provided explicitly — no external data sources.
"""

from __future__ import annotations

import math
from typing import Sequence


def _fmt(v: float, *, currency: str = "₹", locale: str = "IN") -> str:
    if locale == "IN":
        if v >= 1_00_00_000:
            return f"{currency}{v / 1_00_00_000:.1f}Cr"
        if v >= 1_00_000:
            return f"{currency}{v / 1_00_000:.1f}L"
        if v >= 1_000:
            return f"{currency}{v / 1_000:.0f}K"
        return f"{currency}{v:,.0f}"
    if v >= 1_000_000:
        return f"{currency}{v / 1_000_000:.1f}M"
    if v >= 1_000:
        return f"{currency}{v / 1_000:.0f}K"
    return f"{currency}{v:,.0f}"


def compound_growth_chart(
    principal: float,
    rate: float,
    years: int,
    *,
    width: int = 600,
    height: int = 340,
    currency: str = "₹",
    locale: str = "IN",
    color_compound: str = "#2563eb",
    color_simple: str = "#94a3b8",
    color_text: str = "#334155",
    color_grid: str = "#e2e8f0",
    font: str = "Segoe UI, system-ui, sans-serif",
) -> str:
    """SVG line chart: compound vs simple interest growth over time."""
    pad_l, pad_r, pad_t, pad_b = 70, 30, 30, 50
    cw = width - pad_l - pad_r
    ch = height - pad_t - pad_b

    r = rate / 100 if rate > 1 else rate
    compound = [principal * (1 + r) ** y for y in range(years + 1)]
    simple = [principal * (1 + r * y) for y in range(years + 1)]
    max_v = max(compound[-1], simple[-1]) * 1.1

    def x(yr: int) -> float:
        return pad_l + (yr / years) * cw

    def y(val: float) -> float:
        return pad_t + ch - (val / max_v) * ch

    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
             f'font-family="{font}" style="width:100%;height:auto">']

    for i in range(5):
        gy = pad_t + ch * i / 4
        gv = max_v * (4 - i) / 4
        lines.append(f'<line x1="{pad_l}" y1="{gy}" x2="{width - pad_r}" y2="{gy}" '
                     f'stroke="{color_grid}" stroke-width="1"/>')
        lines.append(f'<text x="{pad_l - 8}" y="{gy + 4}" text-anchor="end" '
                     f'fill="{color_text}" font-size="11">{_fmt(gv, currency=currency, locale=locale)}</text>')

    step = max(1, years // 6)
    for yr in range(0, years + 1, step):
        lines.append(f'<text x="{x(yr)}" y="{height - 10}" text-anchor="middle" '
                     f'fill="{color_text}" font-size="11">Year {yr}</text>')

    pts_c = " ".join(f"{x(i)},{y(compound[i])}" for i in range(years + 1))
    pts_s = " ".join(f"{x(i)},{y(simple[i])}" for i in range(years + 1))

    area_c = f"M{x(0)},{y(0)} " + " ".join(f"L{x(i)},{y(compound[i])}" for i in range(years + 1))
    area_c += f" L{x(years)},{pad_t + ch} L{x(0)},{pad_t + ch} Z"
    lines.append(f'<path d="{area_c}" fill="{color_compound}" opacity="0.08"/>')

    lines.append(f'<polyline points="{pts_s}" fill="none" stroke="{color_simple}" '
                 f'stroke-width="2" stroke-dasharray="6,4"/>')
    lines.append(f'<polyline points="{pts_c}" fill="none" stroke="{color_compound}" stroke-width="3"/>')

    end_c = compound[-1]
    end_s = simple[-1]
    diff = end_c - end_s
    lines.append(f'<circle cx="{x(years)}" cy="{y(end_c)}" r="5" fill="{color_compound}"/>')
    lines.append(f'<text x="{x(years) - 10}" y="{y(end_c) - 12}" text-anchor="end" '
                 f'fill="{color_compound}" font-size="13" font-weight="600">{_fmt(end_c, currency=currency, locale=locale)}</text>')
    lines.append(f'<circle cx="{x(years)}" cy="{y(end_s)}" r="4" fill="{color_simple}"/>')
    lines.append(f'<text x="{x(years) - 10}" y="{y(end_s) + 18}" text-anchor="end" '
                 f'fill="{color_simple}" font-size="12">{_fmt(end_s, currency=currency, locale=locale)}</text>')

    mid_y = (y(compound[years // 2]) + y(simple[years // 2])) / 2
    lines.append(f'<text x="{x(years // 2)}" y="{mid_y}" text-anchor="middle" '
                 f'fill="{color_compound}" font-size="12" font-weight="600" opacity="0.7">'
                 f'+{_fmt(diff, currency=currency, locale=locale)} difference</text>')

    leg_x = pad_l + 10
    lines.append(f'<line x1="{leg_x}" y1="{pad_t + 8}" x2="{leg_x + 20}" y2="{pad_t + 8}" '
                 f'stroke="{color_compound}" stroke-width="3"/>')
    lines.append(f'<text x="{leg_x + 26}" y="{pad_t + 12}" fill="{color_text}" font-size="11">'
                 f'Compound interest</text>')
    lines.append(f'<line x1="{leg_x + 160}" y1="{pad_t + 8}" x2="{leg_x + 180}" y2="{pad_t + 8}" '
                 f'stroke="{color_simple}" stroke-width="2" stroke-dasharray="6,4"/>')
    lines.append(f'<text x="{leg_x + 186}" y="{pad_t + 12}" fill="{color_text}" font-size="11">'
                 f'Simple interest</text>')

    lines.append('</svg>')
    return "\n".join(lines)


def bar_chart(
    labels: Sequence[str],
    values: Sequence[float],
    *,
    width: int = 500,
    height: int = 300,
    currency: str = "₹",
    locale: str = "IN",
    color: str = "#2563eb",
    color_text: str = "#334155",
    color_grid: str = "#e2e8f0",
    font: str = "Segoe UI, system-ui, sans-serif",
    title: str = "",
    value_format: str | None = None,
) -> str:
    """SVG horizontal bar chart."""
    pad_l, pad_r, pad_t, pad_b = 120, 50, 40 if title else 20, 20
    cw = width - pad_l - pad_r
    ch = height - pad_t - pad_b
    n = len(labels)
    max_v = max(values) * 1.15 if values else 1
    bar_h = min(36, ch / max(n, 1) * 0.65)
    gap = (ch - bar_h * n) / max(n + 1, 1)

    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
             f'font-family="{font}" style="width:100%;height:auto">']

    if title:
        lines.append(f'<text x="{pad_l}" y="24" fill="{color_text}" font-size="14" font-weight="600">{title}</text>')

    for i, (lab, val) in enumerate(zip(labels, values)):
        cy = pad_t + gap * (i + 1) + bar_h * i + bar_h / 2
        bw = (val / max_v) * cw
        opacity = 0.6 + 0.4 * (val / max_v)
        lines.append(f'<text x="{pad_l - 8}" y="{cy + 4}" text-anchor="end" '
                     f'fill="{color_text}" font-size="12">{lab}</text>')
        lines.append(f'<rect x="{pad_l}" y="{cy - bar_h / 2}" width="{bw}" height="{bar_h}" '
                     f'rx="4" fill="{color}" opacity="{opacity:.2f}"/>')
        formatted = value_format.format(val) if value_format else _fmt(val, currency=currency, locale=locale)
        lines.append(f'<text x="{pad_l + bw + 8}" y="{cy + 4}" fill="{color_text}" '
                     f'font-size="12" font-weight="600">{formatted}</text>')

    lines.append('</svg>')
    return "\n".join(lines)


def donut_chart(
    segments: Sequence[tuple[str, float, str]],
    *,
    size: int = 200,
    thickness: int = 30,
    font: str = "Segoe UI, system-ui, sans-serif",
    color_text: str = "#334155",
    center_label: str = "",
) -> str:
    """SVG donut chart. segments = [(label, value, color), ...]."""
    cx, cy = size / 2, size / 2
    r = (size - thickness) / 2 - 10
    total = sum(v for _, v, _ in segments)
    if total == 0:
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}"></svg>'

    lines = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
             f'font-family="{font}" style="width:100%;height:auto">']
    circumference = 2 * math.pi * r
    offset = -circumference / 4

    for label, val, color in segments:
        arc = (val / total) * circumference
        lines.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" '
                     f'stroke="{color}" stroke-width="{thickness}" '
                     f'stroke-dasharray="{arc} {circumference - arc}" '
                     f'stroke-dashoffset="{-offset}" '
                     f'transform="rotate(0 {cx} {cy})"/>')
        offset -= arc

    if center_label:
        lines.append(f'<text x="{cx}" y="{cy + 6}" text-anchor="middle" '
                     f'fill="{color_text}" font-size="16" font-weight="700">{center_label}</text>')

    lines.append('</svg>')
    return "\n".join(lines)


__all__ = ["bar_chart", "compound_growth_chart", "donut_chart"]
