"""Artwork layer: gateway request + deterministic procedural stand-in (Mission 41 Lane C; operator-approved beyond RC4).

The artwork layer is requested from the provider gateway (``media.provider_tasks.ImageTask`` -> ``provider_tasks.submit``,
mock only here). The mock answers with a reference and no pixels, and ``provider_assets`` never ingests synthetic
answers, so the layer is drawn by a deterministic procedural SVG stand-in in the brief's artwork style and palette
tones. The stand-in is labelled as such in every manifest (``stand_in: procedural_svg``, ``used_in_render`` of the
gateway answer = false). A real provider image would replace it only through the guarded activation records (OP-11).

Prompts are screened before any request: ``skills_creative.PROMPT_BANNED`` (style-of, logos, celebrities, photos of,
currency symbols) and ``BAIT_PATTERNS`` refuse; ``NEGATIVE_PROMPT`` is always appended. The stand-ins contain no text,
digits, currency, arrows, people, faces or logos (``IMAGERY_PROHIBITED``): only abstract geometry.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

from brain_nexus.media.creative.palette import Palette, mix

STAND_IN = "procedural_svg"


class _Rng:
    """Deterministic PRNG (SHA-256 counter mode): the same seed always draws the same artwork."""

    def __init__(self, seed: str):
        self.seed, self.n, self.buf = seed.encode("utf-8"), 0, b""

    def _next(self) -> int:
        if len(self.buf) < 4:
            self.buf += hashlib.sha256(self.seed + self.n.to_bytes(8, "big")).digest()
            self.n += 1
        v, self.buf = int.from_bytes(self.buf[:4], "big"), self.buf[4:]
        return v

    def random(self) -> float:
        return self._next() / 2 ** 32

    def uniform(self, a: float, b: float) -> float:
        return a + (b - a) * self.random()

    def choice(self, seq: Any) -> Any:
        return seq[self._next() % len(seq)]


def _f(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


def _smooth(points: list[tuple[float, float]], closed: bool = True) -> str:
    """Catmull-Rom spline through the points as cubic Bezier segments."""
    n = len(points)
    if n < 3:
        return ""
    d = [f"M{_f(points[0][0])},{_f(points[0][1])}"]
    rng = range(n) if closed else range(n - 1)
    for i in rng:
        p0 = points[(i - 1) % n] if closed or i > 0 else points[i]
        p1, p2 = points[i], points[(i + 1) % n]
        p3 = points[(i + 2) % n] if closed or i + 2 < n else p2
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d.append(f"C{_f(c1[0])},{_f(c1[1])} {_f(c2[0])},{_f(c2[1])} {_f(p2[0])},{_f(p2[1])}")
    return " ".join(d) + (" Z" if closed else "")


def _topographic(r: _Rng, w: float, h: float, t: tuple[str, ...], acc: str) -> str:
    out = []
    centres = [(r.uniform(0.25, 0.8) * w, r.uniform(0.25, 0.8) * h) for _ in range(2)]
    for ci, (cx, cy) in enumerate(centres):
        a1, a2, f1, f2 = r.uniform(0.05, 0.12), r.uniform(0.03, 0.08), r.choice((2, 3)), r.choice((4, 5))
        ph1, ph2 = r.uniform(0, 6.28), r.uniform(0, 6.28)
        rings = 11 if ci == 0 else 7
        for k in range(rings, 0, -1):
            rad = (k / rings) * max(w, h) * (0.62 if ci == 0 else 0.34)
            pts = []
            for j in range(48):
                th = 2 * math.pi * j / 48
                rr = rad * (1 + a1 * math.sin(f1 * th + ph1 + k * 0.3) + a2 * math.sin(f2 * th + ph2 - k * 0.2))
                pts.append((cx + rr * math.cos(th), cy + rr * math.sin(th) * 0.86))
            fill = t[k % len(t)] if ci == 0 else "none"
            stroke = mix(t[-1], acc, 0.3) if k % 3 == 0 else t[-1]
            out.append(f'<path d="{_smooth(pts)}" fill="{fill}" fill-opacity="{0.55 if ci == 0 else 0}" '
                       f'stroke="{stroke}" stroke-width="{_f(1.6 + (k % 3 == 0) * 1.4)}" stroke-opacity="0.75"/>')
    return "".join(out)


def _iso(r: _Rng, w: float, h: float, t: tuple[str, ...], acc: str) -> str:
    out = []
    s = min(w, h) / 9
    cols = int(w / (s * 1.75)) + 3
    base_y = h * 0.88
    for i in range(cols):
        for j in range(3):
            x = (i - 1) * s * 1.73 + (j % 2) * s * 0.87
            y = base_y - j * s * 0.5 - i * s * 0.08
            hh = s * (0.6 + 2.2 * abs(math.sin(i * 0.9 + j * 1.7 + r.uniform(0, 0.6))))
            top = f"{_f(x)},{_f(y - hh)} {_f(x + s * 0.87)},{_f(y - hh - s * 0.5)} {_f(x + s * 1.73)},{_f(y - hh)} " \
                  f"{_f(x + s * 0.87)},{_f(y - hh + s * 0.5)}"
            left = f"{_f(x)},{_f(y - hh)} {_f(x + s * 0.87)},{_f(y - hh + s * 0.5)} {_f(x + s * 0.87)},{_f(y + s * 0.5)} " \
                   f"{_f(x)},{_f(y)}"
            right = f"{_f(x + s * 0.87)},{_f(y - hh + s * 0.5)} {_f(x + s * 1.73)},{_f(y - hh)} " \
                    f"{_f(x + s * 1.73)},{_f(y)} {_f(x + s * 0.87)},{_f(y + s * 0.5)}"
            hi = acc if (i * 3 + j) % 11 == 4 else t[0]
            out.append(f'<polygon points="{top}" fill="{mix(hi, "#FFFFFF", 0.25)}"/>'
                       f'<polygon points="{left}" fill="{t[1]}"/><polygon points="{right}" fill="{t[-1]}"/>')
    return "".join(out)


def _mesh(r: _Rng, w: float, h: float, t: tuple[str, ...], acc: str) -> str:
    out = ['<defs><filter id="blur" x="-50%" y="-50%" width="200%" height="200%">'
           f'<feGaussianBlur stdDeviation="{_f(min(w, h) / 9)}"/></filter>'
           '<filter id="grain"><feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" seed="7"/>'
           '<feColorMatrix type="saturate" values="0"/><feComponentTransfer><feFuncA type="table" '
           'tableValues="0 0.08"/></feComponentTransfer></filter></defs>']
    out.append(f'<rect width="{_f(w)}" height="{_f(h)}" fill="{t[0]}"/>')
    tones = [*t[1:], acc]
    for k in range(6):
        cx, cy = r.uniform(-0.1, 1.1) * w, r.uniform(-0.1, 1.1) * h
        rad = r.uniform(0.28, 0.55) * max(w, h)
        out.append(f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(rad)}" fill="{tones[k % len(tones)]}" '
                   f'fill-opacity="{0.55 if tones[k % len(tones)] != acc else 0.35}" filter="url(#blur)"/>')
    out.append(f'<rect width="{_f(w)}" height="{_f(h)}" filter="url(#grain)"/>')
    return "".join(out)


def _halftone(r: _Rng, w: float, h: float, t: tuple[str, ...], acc: str) -> str:
    out = [f'<rect width="{_f(w)}" height="{_f(h)}" fill="{t[0]}"/>']
    step = min(w, h) / 22
    ph, fx, fy = r.uniform(0, 6.28), r.uniform(1.2, 2.4), r.uniform(0.8, 1.8)
    y = step / 2
    row = 0
    while y < h + step:
        x = step / 2 + (row % 2) * step / 2
        while x < w + step:
            v = 0.5 + 0.5 * math.sin(fx * x / w * 6.28 + ph) * math.cos(fy * y / h * 6.28 - ph / 2)
            rad = step * 0.46 * (0.15 + 0.85 * v)
            col = acc if v > 0.93 else t[-1] if v > 0.6 else t[1]
            out.append(f'<circle cx="{_f(x)}" cy="{_f(y)}" r="{_f(rad)}" fill="{col}"/>')
            x += step
        y += step * 0.87
        row += 1
    return "".join(out)


def _paper(r: _Rng, w: float, h: float, t: tuple[str, ...], acc: str) -> str:
    out = ['<defs><filter id="sh" x="-10%" y="-10%" width="120%" height="130%">'
           f'<feDropShadow dx="0" dy="{_f(min(w, h) / 90)}" stdDeviation="{_f(min(w, h) / 70)}" '
           'flood-color="#000000" flood-opacity="0.18"/></filter></defs>',
           f'<rect width="{_f(w)}" height="{_f(h)}" fill="{t[0]}"/>']
    layers = 6
    for k in range(layers):
        base = h * (0.18 + 0.14 * k)
        amp, fr, ph = h * r.uniform(0.04, 0.09), r.uniform(1.0, 2.2), r.uniform(0, 6.28)
        pts = [(x, base + amp * math.sin(fr * x / w * 6.28 + ph)) for x in [w * i / 14 for i in range(-1, 16)]]
        d = _smooth(pts, closed=False) + f" L{_f(w * 1.1)},{_f(h * 1.1)} L{_f(-w * 0.1)},{_f(h * 1.1)} Z"
        col = acc if k == 3 else [t[1], t[2] if len(t) > 2 else t[1], t[-1]][k % 3]
        out.append(f'<path d="{d}" fill="{mix(col, "#FFFFFF", 0.08 * (layers - k))}" filter="url(#sh)"/>')
    return "".join(out)


def _geo(r: _Rng, w: float, h: float, t: tuple[str, ...], acc: str) -> str:
    out = [f'<rect width="{_f(w)}" height="{_f(h)}" fill="{t[0]}"/>']
    n = 4 if w >= h else 3
    s = w / n
    rows = int(h / s) + 1
    for i in range(n):
        for j in range(rows):
            x, y = i * s, j * s
            kind = r.choice(("quarter", "half", "circle", "square", "tri", "quarter"))
            col = acc if (i + j * 3) % 7 == 2 else r.choice(t[1:])
            rot = r.choice((0, 90, 180, 270))
            cx, cy = x + s / 2, y + s / 2
            g = f'<g transform="rotate({rot} {_f(cx)} {_f(cy)})">'
            if kind == "quarter":
                shape = f'<path d="M{_f(x)},{_f(y)} L{_f(x + s)},{_f(y)} A{_f(s)},{_f(s)} 0 0 1 {_f(x)},{_f(y + s)} Z" fill="{col}"/>'
            elif kind == "half":
                shape = f'<path d="M{_f(x)},{_f(y + s)} A{_f(s / 2)},{_f(s / 2)} 0 0 1 {_f(x + s)},{_f(y + s)} Z" fill="{col}"/>'
            elif kind == "circle":
                shape = f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(s * 0.36)}" fill="{col}"/>'
            elif kind == "square":
                shape = f'<rect x="{_f(x + s * 0.18)}" y="{_f(y + s * 0.18)}" width="{_f(s * 0.64)}" height="{_f(s * 0.64)}" fill="{col}"/>'
            else:
                shape = f'<path d="M{_f(x)},{_f(y + s)} L{_f(x + s)},{_f(y + s)} L{_f(x)},{_f(y)} Z" fill="{col}"/>'
            out.append(g + shape + "</g>")
    return "".join(out)


def _orbits(r: _Rng, w: float, h: float, t: tuple[str, ...], acc: str) -> str:
    out = [f'<rect width="{_f(w)}" height="{_f(h)}" fill="{t[0]}"/>']
    cx, cy = w * r.uniform(0.55, 0.8), h * r.uniform(0.35, 0.65)
    m = max(w, h)
    for k in range(1, 9):
        rad = m * 0.09 * k
        out.append(f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(rad)}" fill="none" stroke="{t[-1]}" '
                   f'stroke-width="{_f(1.5 + (k % 2))}" stroke-opacity="{0.35 + 0.05 * (k % 3)}"/>')
        th = r.uniform(0, 6.28)
        pr = m * r.uniform(0.008, 0.018) * (1.6 if k == 4 else 1)
        out.append(f'<circle cx="{_f(cx + rad * math.cos(th))}" cy="{_f(cy + rad * math.sin(th))}" '
                   f'r="{_f(pr)}" fill="{acc if k == 4 else t[1]}"/>')
    out.append(f'<circle cx="{_f(cx)}" cy="{_f(cy)}" r="{_f(m * 0.05)}" fill="{t[-1]}"/>')
    a0, a1 = r.uniform(0, 3), r.uniform(3.4, 5.5)
    rad = m * 0.27
    out.append(f'<path d="M{_f(cx + rad * math.cos(a0))},{_f(cy + rad * math.sin(a0))} A{_f(rad)},{_f(rad)} 0 0 1 '
               f'{_f(cx + rad * math.cos(a1))},{_f(cy + rad * math.sin(a1))}" fill="none" stroke="{acc}" '
               f'stroke-width="{_f(m / 120)}" stroke-linecap="round"/>')
    return "".join(out)


def _ribbons(r: _Rng, w: float, h: float, t: tuple[str, ...], acc: str) -> str:
    out = [f'<rect width="{_f(w)}" height="{_f(h)}" fill="{t[0]}"/>']
    for k in range(7):
        y0 = h * (0.1 + 0.12 * k + r.uniform(-0.03, 0.03))
        pts = [(-w * 0.1, y0), (w * 0.3, y0 + h * r.uniform(-0.2, 0.2)), (w * 0.65, y0 + h * r.uniform(-0.2, 0.2)),
               (w * 1.1, y0 + h * r.uniform(-0.1, 0.1))]
        col = acc if k == 4 else t[1 + k % (len(t) - 1)]
        out.append(f'<path d="{_smooth(pts, closed=False)}" fill="none" stroke="{col}" '
                   f'stroke-width="{_f(min(w, h) * r.uniform(0.03, 0.08))}" stroke-linecap="round" '
                   f'stroke-opacity="{0.5 if col != acc else 0.85}"/>')
    return "".join(out)


_STYLES = {"topographic": _topographic, "isometric_blocks": _iso, "gradient_mesh": _mesh,
           "halftone_field": _halftone, "paper_layers": _paper, "geometric_grid": _geo,
           "concentric_orbits": _orbits, "flow_ribbons": _ribbons}


def stand_in_svg(style: str, palette: Palette, w: int, h: int, *, seed: str) -> str:
    """Abstract, text-free SVG for a ``w`` x ``h`` box (deterministic for ``seed``)."""
    if style not in _STYLES:
        raise ValueError(f"unknown artwork style {style}")
    tones = palette.artwork
    body = _STYLES[style](_Rng(f"{style}|{seed}"), float(w), float(h), tones, palette.accent)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
            f'preserveAspectRatio="xMidYMid slice" role="img" aria-label="abstract artwork">'
            f'<rect width="{w}" height="{h}" fill="{tones[0]}"/>{body}</svg>')


# ---- the gateway request ----------------------------------------------------------------------------------------
def screen_prompt(prompt: str) -> list[str]:
    from brain_nexus.agents.central_brain.skills_creative import BAIT_PATTERNS, PROMPT_BANNED

    low = prompt.lower()
    return [p for p in (*PROMPT_BANNED, *BAIT_PATTERNS) if re.search(p, low)]


def image_prompt(subject: str, style: str, mood: str, tones: tuple[str, ...]) -> str:
    from brain_nexus.agents.central_brain.skills_creative import NEGATIVE_PROMPT

    style_words = {"topographic": "layered contour lines like a relief map", "isometric_blocks":
                   "isometric stacked blocks", "gradient_mesh": "soft blurred colour fields with fine grain",
                   "halftone_field": "halftone dot field", "paper_layers": "layered paper cut waves with soft shadows",
                   "geometric_grid": "bauhaus geometric tiles", "concentric_orbits": "concentric rings and small orbs",
                   "flow_ribbons": "smooth flowing ribbons"}[style]
    return (f"Abstract editorial illustration of {subject}: {style_words}; {mood}; colour tones "
            f"{', '.join(tones)}; flat, clean, generous negative space. Avoid: {', '.join(NEGATIVE_PROMPT)}.")[:1900]


def request_artwork(gateway: Any, principal: Any, *, tenant_id: str, brand_id: str, correlation_id: str,
                    task_id: str, prompt: str, width: int, height: int) -> dict[str, Any]:
    """One IMAGE request through the gateway (mock). Returns a redacted summary; never bytes."""
    from brain_nexus.media import provider_tasks

    hits = screen_prompt(prompt)
    if hits:
        return {"task_id": task_id, "decision": "REFUSED_PROMPT", "reason": f"prompt screening: {len(hits)} hit(s)",
                "asset": None, "synthetic": True, "used_in_render": False, "stand_in": STAND_IN}
    pw, ph = provider_tasks.provider_image_size(width, height)
    task = provider_tasks.ImageTask(task_id=task_id[:64], brief=prompt, width=pw, height=ph, purpose="feed_visual",
                                    quality="low")
    prep = provider_tasks.prepare_image(task, tenant_id=tenant_id, brand_id=brand_id, correlation_id=correlation_id,
                                        provider_id="mock")
    if gateway is None or principal is None:
        return {"task_id": task.task_id, "decision": "NOT_SENT", "reason": "no gateway bound (request prepared only)",
                "asset": None, "synthetic": True, "used_in_render": False, "stand_in": STAND_IN,
                "spec_sha256": prep.spec_sha256, "provider_id": "mock"}
    try:
        res = provider_tasks.submit(gateway, principal, prep)
    except Exception as e:  # noqa: BLE001 - a refusal is recorded, never bypassed
        return {"task_id": task.task_id, "decision": "ERROR", "reason": f"{type(e).__name__}"[:120], "asset": None,
                "synthetic": True, "used_in_render": False, "stand_in": STAND_IN, "provider_id": "mock"}
    asset = res.get("asset") or {}
    return {"task_id": task.task_id, "decision": res.get("decision"), "reason": res.get("reason"),
            "asset": {k: asset.get(k) for k in ("uri", "mime_type", "byte_size", "sha256") if k in asset} or None,
            "synthetic": bool(res.get("synthetic", True)), "used_in_render": False, "stand_in": STAND_IN,
            "spec_sha256": prep.spec_sha256, "provider_id": "mock",
            "note": "mock answered with a reference and no pixels: the procedural stand-in is rendered"}


__all__ = ["STAND_IN", "image_prompt", "request_artwork", "screen_prompt", "stand_in_svg"]
