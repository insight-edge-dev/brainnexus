"""Colour systems for creative layouts (Mission 41 Lane C, operator-approved beyond RC4; sandbox, pre-T00).

A palette is derived deterministically from the brand template palette (``media.templates``; the sandbox template
when no owner profile exists) under one of the ``SCHEMES``. Every text role is contrast-corrected against the surface
it sits on (WCAG 2.x relative luminance, the same formula as ``skills_creative.contrast_ratio``): body text >= 4.5:1,
display text >= 3:1, chart marks >= 3:1 against the background (non-text contrast). A corrected role is recorded in
``Palette.adjustments``; nothing is silently changed.
"""

from __future__ import annotations

import colorsys
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Scheme = Literal["brand_light", "brand_dark", "accent_field", "duotone", "paper_editorial", "ink_contrast"]
SCHEMES: tuple[Scheme, ...] = ("brand_light", "brand_dark", "accent_field", "duotone", "paper_editorial",
                               "ink_contrast")
BODY_MIN = 4.5
DISPLAY_MIN = 3.0
MARK_MIN = 3.0
_HEX = r"^#[0-9A-F]{6}$"


def _norm(h: str) -> str:
    h = h.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6 or any(c not in "0123456789abcdefABCDEF" for c in h):
        raise ValueError(f"not a hex colour: {h!r}")
    return "#" + h.upper()


def rgb(h: str) -> tuple[int, int, int]:
    h = _norm(h)
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def hexc(r: float, g: float, b: float) -> str:
    return "#" + "".join(f"{max(0, min(255, round(v))):02X}" for v in (r, g, b))


def luminance(h: str) -> float:
    out = []
    for c in rgb(h):
        s = c / 255.0
        out.append(s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4)
    return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]


def contrast(a: str, b: str) -> float:
    x, y = sorted((luminance(a), luminance(b)), reverse=True)
    return round((x + 0.05) / (y + 0.05), 2)


def mix(a: str, b: str, t: float) -> str:
    """``t`` = 0 -> a, 1 -> b (sRGB interpolation)."""
    ra, rb = rgb(a), rgb(b)
    return hexc(*(x + (y - x) * t for x, y in zip(ra, rb, strict=True)))


def hls(h: str) -> tuple[float, float, float]:
    r, g, b = (c / 255.0 for c in rgb(h))
    return colorsys.rgb_to_hls(r, g, b)


def from_hls(hh: float, ll: float, ss: float) -> str:
    r, g, b = colorsys.hls_to_rgb(hh % 1.0, max(0.0, min(1.0, ll)), max(0.0, min(1.0, ss)))
    return hexc(r * 255, g * 255, b * 255)


def with_lightness(h: str, ll: float) -> str:
    hh, _l, ss = hls(h)
    return from_hls(hh, ll, ss)


def hue_bucket(h: str) -> str:
    """Coarse colour family for design fingerprints: 12 hue sectors, plus neutral / light / dark."""
    hh, ll, ss = hls(h)
    if ss < 0.12:
        return "neutral-light" if ll > 0.6 else "neutral-dark" if ll < 0.35 else "neutral-mid"
    return f"h{int(hh * 12) % 12:02d}-{'light' if ll > 0.7 else 'dark' if ll < 0.3 else 'mid'}"


def ensure_contrast(fg: str, bg: str, minimum: float) -> tuple[str, bool]:
    """``fg`` moved in lightness (hue kept) until it reaches ``minimum`` against ``bg``; ``(colour, adjusted)``."""
    fg, bg = _norm(fg), _norm(bg)
    if contrast(fg, bg) >= minimum:
        return fg, False
    hh, ll, ss = hls(fg)
    darker = luminance(bg) > 0.18
    for step in range(1, 41):
        cand = from_hls(hh, ll - step * 0.025 if darker else ll + step * 0.025, ss)
        if contrast(cand, bg) >= minimum:
            return cand, True
    return ("#000000" if darker else "#FFFFFF"), True


class ContrastCheck(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    pair: str
    ratio: float
    minimum: float
    ok: bool


class Palette(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    scheme: Scheme
    background: str = Field(pattern=_HEX)
    surface: str = Field(pattern=_HEX)  # cards / panels on the background
    ink: str = Field(pattern=_HEX)  # body text on the background
    ink_muted: str = Field(pattern=_HEX)  # captions / sources on the background
    display: str = Field(pattern=_HEX)  # headline colour on the background
    primary: str = Field(pattern=_HEX)
    secondary: str = Field(pattern=_HEX)
    accent: str = Field(pattern=_HEX)
    on_accent: str = Field(pattern=_HEX)  # text drawn on an accent band
    surface_ink: str = Field(pattern=_HEX)  # text drawn on a surface card
    rule: str = Field(pattern=_HEX)  # hairlines and grid rules
    data: tuple[str, ...] = Field(min_length=2, max_length=4)  # chart series, each >= 3:1 on the background
    artwork: tuple[str, ...] = Field(min_length=3, max_length=5)  # artwork layer tones (no text on them)
    source_palette: dict[str, str]
    adjustments: tuple[str, ...] = ()
    checks: tuple[ContrastCheck, ...] = ()

    def css_vars(self) -> dict[str, str]:
        out = {"--bg": self.background, "--surface": self.surface, "--ink": self.ink, "--ink-muted": self.ink_muted,
               "--display": self.display, "--primary": self.primary, "--secondary": self.secondary,
               "--accent": self.accent, "--on-accent": self.on_accent, "--surface-ink": self.surface_ink,
               "--rule": self.rule}
        out.update({f"--data-{i + 1}": c for i, c in enumerate(self.data)})
        out.update({f"--art-{i + 1}": c for i, c in enumerate(self.artwork)})
        return out

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)


def _base(src: dict[str, str]) -> dict[str, str]:
    from brain_nexus.agents.central_brain.skills_creative import SANDBOX_STYLE

    pal = {**SANDBOX_STYLE["palette"], **{k: v for k, v in (src or {}).items() if isinstance(v, str)}}
    return {k: _norm(v) for k, v in pal.items() if k in ("background", "text", "primary", "secondary", "accent")}


def derive_palette(source: dict[str, str] | None, scheme: Scheme) -> Palette:
    """Deterministic palette for ``scheme`` from a brand palette (roles background/text/primary/secondary/accent)."""
    s = _base(source or {})
    prim, sec, acc, txt = s["primary"], s["secondary"], s["accent"], s["text"]
    hp = hls(prim)
    if scheme == "brand_light":
        bg, surface = "#FFFFFF" if luminance(s["background"]) > 0.85 else s["background"], mix(prim, "#FFFFFF", 0.93)
        ink, display = txt, prim
    elif scheme == "brand_dark":
        bg = from_hls(hp[0], 0.12, min(0.55, hp[2]))
        surface, ink, display = from_hls(hp[0], 0.18, min(0.5, hp[2])), "#F4F6F8", "#FFFFFF"
    elif scheme == "accent_field":
        bg = from_hls(hls(acc)[0], 0.95, 0.55)
        surface, ink, display = "#FFFFFF", txt, mix(prim, "#000000", 0.25)
    elif scheme == "duotone":
        bg = from_hls(hls(sec)[0], 0.9, 0.45)
        surface, ink, display = mix(sec, "#FFFFFF", 0.7), mix(prim, "#000000", 0.45), mix(prim, "#000000", 0.2)
    elif scheme == "paper_editorial":
        bg, surface = "#F6F1E7", "#FFFDF8"  # warm paper stock; ink stays the brand text colour
        ink, display = txt, mix(txt, prim, 0.35)
    else:  # ink_contrast: near-black field, one accent
        bg, surface, ink, display = "#101418", "#1B2128", "#E9EDF1", "#FFFFFF"
    adj: list[str] = []

    def fix(name: str, fg: str, on: str, minimum: float) -> str:
        out, changed = ensure_contrast(fg, on, minimum)
        if changed:
            adj.append(f"{name} {fg} -> {out} for {minimum}:1 on {on}")
        return out

    ink = fix("ink", ink, bg, BODY_MIN)
    display = fix("display", display, bg, DISPLAY_MIN)
    muted = fix("ink_muted", mix(ink, bg, 0.35), bg, BODY_MIN)
    surface_ink = fix("surface_ink", ink if contrast(ink, surface) >= BODY_MIN else txt, surface, BODY_MIN)
    accent = fix("accent", acc, bg, MARK_MIN)
    on_accent = "#FFFFFF" if contrast("#FFFFFF", accent) >= contrast("#101418", accent) else "#101418"
    if contrast(on_accent, accent) < BODY_MIN:
        accent = fix("accent(on_accent)", accent, on_accent, BODY_MIN)
    data = []
    for i, c in enumerate((prim, acc, sec, mix(prim, acc, 0.5))):
        data.append(fix(f"data_{i + 1}", c, bg, MARK_MIN))
    rule = mix(ink, bg, 0.78)
    dark = luminance(bg) < 0.2
    art = (mix(bg, prim, 0.18 if not dark else 0.35), mix(bg, sec, 0.32 if not dark else 0.5),
           mix(bg, acc, 0.22 if not dark else 0.4), mix(bg, prim, 0.48 if not dark else 0.62))
    checks = [ContrastCheck(pair=p, ratio=contrast(a, b), minimum=m, ok=contrast(a, b) >= m) for p, a, b, m in (
        ("ink/background", ink, bg, BODY_MIN), ("ink_muted/background", muted, bg, BODY_MIN),
        ("display/background", display, bg, DISPLAY_MIN), ("surface_ink/surface", surface_ink, surface, BODY_MIN),
        ("on_accent/accent", on_accent, accent, BODY_MIN),
        *((f"data_{i + 1}/background", c, bg, MARK_MIN) for i, c in enumerate(data)))]
    return Palette(scheme=scheme, background=_norm(bg), surface=_norm(surface), ink=ink, ink_muted=muted,
                   display=display, primary=prim, secondary=sec, accent=accent, on_accent=on_accent,
                   surface_ink=surface_ink, rule=rule, data=tuple(data), artwork=art, source_palette=s,
                   adjustments=tuple(adj), checks=tuple(checks))


__all__ = ["BODY_MIN", "DISPLAY_MIN", "MARK_MIN", "Palette", "SCHEMES", "Scheme", "contrast", "derive_palette",
           "ensure_contrast", "hue_bucket", "luminance", "mix", "rgb", "with_lightness"]
