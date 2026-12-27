"""Brand-aware styling for production renders (Mission 39 lane F; sandbox, pre-T00).

The palette and the font come only from the brand template registry (``media.templates``): the built-in
``sandbox.template.v1`` (SANDBOX, not brand approved) or an owner profile whose font file is pinned by sha256 under
``BN_BRAND_FONTS_DIR`` with an open licence. No host font is ever used: without a verified brand font the bundled
Pillow font (Aileron) renders. Contrast is checked (WCAG ratio, ``skills_creative.contrast_ratio``); a palette whose
text colour fails against its background gets a deterministic black/white text fallback, recorded as a finding.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

MIN_CONTRAST = 4.5


@dataclass(frozen=True)
class BrandStyle:
    template_id: str
    status: str
    brand_approved: bool
    palette: dict[str, str]
    font_path: str | None
    font_family: str
    font_licence: str
    label: str
    findings: tuple[str, ...] = field(default_factory=tuple)
    language: str = "en"  # of the words on the picture: Hindi is drawn with the bundled Hindi font (``composer.shaped``)

    def rgb(self, role: str) -> tuple[int, int, int]:
        return hex_rgb(self.palette.get(role) or self.palette["primary"])

    def font(self, size: int) -> Any:
        if self.language == "hi":
            from brain_nexus.media.composer.shaped import HindiFont

            return HindiFont(max(6, int(size)))
        return _font(self.font_path, max(6, int(size)))

    def record(self) -> dict[str, Any]:
        if self.language == "hi":
            return {**dataclasses.replace(self, language="en").record(), "font_family": "Noto Sans Devanagari",
                    "font_licence": "OFL-1.1", "font_source": "bundled Hindi font (sha256-verified)"}
        return {"template_id": self.template_id, "status": self.status, "brand_approved": self.brand_approved,
                "palette": dict(self.palette), "font_family": self.font_family, "font_licence": self.font_licence,
                "font_source": "brand font (sha256-verified)" if self.font_path else "bundled Pillow font (Aileron)",
                "label": self.label, "findings": list(self.findings)}


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


@lru_cache(maxsize=64)
def _font(path: str | None, size: int) -> Any:
    if path is None:
        from brain_nexus.media.render.engine import font

        return font(size)
    from PIL import ImageFont

    return ImageFont.truetype(path, size=size)


def resolve_style(brand_id: str, template_id: str | None = None, colours: dict[str, str] | None = None) -> BrandStyle:
    """``colours``: the brand's own ones from its settings (Mission 45). An approved brand template always counts more;
    chosen colours do not make a layout brand approved."""
    from brain_nexus.agents.central_brain.skills_creative import SANDBOX_STYLE, contrast_ratio
    from brain_nexus.media.templates import resolve_template

    t = resolve_template(brand_id, template_id)
    pal = {**SANDBOX_STYLE["palette"], **t.palette, **({} if t.brand_approved else colours or {})}
    findings = list(t.problems)
    for fg, bg in (("text", "background"),):
        if contrast_ratio(pal[fg], pal[bg]) < MIN_CONTRAST:
            alt = "#000000" if contrast_ratio("#000000", pal[bg]) >= contrast_ratio("#FFFFFF", pal[bg]) else "#FFFFFF"
            findings.append(f"palette {fg} {pal[fg]} on {bg} {pal[bg]} below WCAG {MIN_CONTRAST}:1; {alt} used")
            pal[fg] = alt
    # text drawn on the primary colour (bands, bars' labels): white or black, whichever contrasts more
    pal["on_primary"] = "#FFFFFF" if contrast_ratio("#FFFFFF", pal["primary"]) >= contrast_ratio(
        "#000000", pal["primary"]) else "#000000"
    return BrandStyle(template_id=t.template_id, status=t.status, brand_approved=t.brand_approved, palette=pal,
                      font_path=t.font_path, font_family=t.font_family, font_licence=t.font_licence,
                      label=t.label, findings=tuple(findings))


__all__ = ["BrandStyle", "MIN_CONTRAST", "hex_rgb", "resolve_style"]
