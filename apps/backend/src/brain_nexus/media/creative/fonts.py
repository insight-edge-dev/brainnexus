"""Pinned open fonts for creative layouts (Mission 41 Lane C, operator-approved beyond RC4; sandbox, pre-T00).

No host font is used on purpose (``media.composer.brand`` rule). Fonts are embedded into each page as data URIs:

1. a brand font verified by the template registry (``media.templates``: file under ``BN_BRAND_FONTS_DIR``, pinned
   sha256, open licence) when the brand has one;
2. Geist (variable, weight axis 100..900; OFL-1.1) from the frontend toolchain the compositor already depends on
   (``apps/frontend/node_modules/next``), used only when every file matches its pinned sha256. Licence evidence: name
   record 13 of the Geist-Regular.ttf shipped beside it ("SIL Open Font License, Version 1.1"); the woff2 subsets carry
   no licence record, so owner confirmation stays PENDING;
3. otherwise the bundled Pillow font (Aileron Regular, CC0; one weight): recorded as a typography problem so QC can
   see that the weight hierarchy is synthesized.

Hindi: every set also carries Noto Sans Devanagari (variable, OFL-1.1, ``fontdata``, pinned sha256) for the Devanagari
range only; Latin letters and figures keep the face chosen above.

A glyph a page needs but the font lacks is measured in the browser (``render``) and reported, never hidden.
"""

from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from brain_nexus.config.environment import REPO_ROOT

_NEXT = REPO_ROOT / "apps" / "frontend" / "node_modules" / "next" / "dist"
FAMILY = "BN Sans"
FALLBACK_FAMILY = "BN Fallback"
LATIN = ("U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, "
         "U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD")
LATIN_EXT = ("U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, U+0329, "
             "U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C0, U+2113, U+2C60-2C7F, "
             "U+A720-A7FF")
GEIST_FILES = (
    ("next-devtools/server/font/geist-latin.woff2",
     "1b5ebfb3a01a97343ac96873e6d59a8cb285c66012b6a1ac509cb2765e995ba8", LATIN),
    ("next-devtools/server/font/geist-latin-ext.woff2",
     "f7604a53a00250f66db4b47dd44327ce2a43f6edec850d5217bb80238819efdd", LATIN_EXT),
)
GEIST_LICENCE_EVIDENCE = ("compiled/@vercel/og/Geist-Regular.ttf",
                          "bde046ddd9f20be35b0bd56cc79eb752b967fb6661a3fe76cb067bb09f871d76")

DEVANAGARI = "U+0900-097F, U+1CD0-1CF9, U+200C-200D, U+25CC, U+A830-A839, U+A8E0-A8FF"
DEVANAGARI_FILE = Path(__file__).with_name("fontdata") / "NotoSansDevanagari.ttf"
DEVANAGARI_SHA = "14ec4af41f27482216d1c2229f417ff9b1425e1babb014e57d1d40d03229853e"


@dataclass(frozen=True)
class Face:
    data: bytes
    mime: str
    fmt: str
    weight: str
    unicode_range: str | None = None


@dataclass(frozen=True)
class FontSet:
    source: str  # brand_font | geist_toolchain | bundled_aileron
    family_name: str
    licence: str
    licence_evidence: str
    variable_weight: bool
    faces: tuple[Face, ...]
    problems: tuple[str, ...] = field(default_factory=tuple)

    def record(self) -> dict[str, object]:
        return {"source": self.source, "family": self.family_name, "licence": self.licence,
                "licence_evidence": self.licence_evidence, "variable_weight": self.variable_weight,
                "faces": [{"sha256": hashlib.sha256(f.data).hexdigest(), "weight": f.weight, "format": f.fmt,
                           "bytes": len(f.data)} for f in self.faces],
                "problems": list(self.problems), "host_fonts": "NOT_USED"}

    def css(self, *, hindi: bool = False) -> str:
        rules = []
        deva = devanagari() if hindi else None
        extra = (Face(data=deva, mime="font/ttf", fmt="truetype", weight="100 900", unicode_range=DEVANAGARI),) \
            if deva else ()
        for f in (*self.faces, *extra):
            uri = f"data:{f.mime};base64,{base64.b64encode(f.data).decode('ascii')}"
            ur = f"unicode-range:{f.unicode_range};" if f.unicode_range else ""
            rules.append(f"@font-face{{font-family:'{FAMILY}';font-style:normal;font-weight:{f.weight};"
                         f"font-display:block;src:url({uri}) format('{f.fmt}');{ur}}}")
        return "\n".join(rules)


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _geist() -> FontSet | None:
    faces = []
    for rel, pin, ur in GEIST_FILES:
        p = _NEXT / rel
        try:
            data = p.read_bytes()
        except OSError:
            return None
        if _sha(data) != pin:
            return None
        faces.append(Face(data=data, mime="font/woff2", fmt="woff2", weight="100 900", unicode_range=ur))
    ev, pin = GEIST_LICENCE_EVIDENCE
    try:
        ttf = (_NEXT / ev).read_bytes()
    except OSError:
        return None
    if _sha(ttf) != pin or b"O\x00p\x00e\x00n\x00 \x00F\x00o\x00n\x00t\x00 \x00L\x00i\x00c\x00e\x00n\x00s\x00e" not in ttf:
        return None
    return FontSet(source="geist_toolchain", family_name="Geist (variable)", licence="OFL-1.1",
                   licence_evidence=f"name record 13 of next/dist/{ev} (sha256 {pin[:12]}); woff2 subsets pinned by "
                                    "sha256; owner confirmation PENDING",
                   variable_weight=True, faces=tuple(faces))


@lru_cache(maxsize=1)
def devanagari() -> bytes | None:
    """The bundled Hindi font, or None when the file is missing or was changed (the page then reports the glyphs)."""
    try:
        data = DEVANAGARI_FILE.read_bytes()
    except OSError:
        return None
    return data if _sha(data) == DEVANAGARI_SHA else None


def _brand(brand_id: str, template_id: str | None) -> FontSet | None:
    from brain_nexus.media.templates import resolve_template

    try:
        t = resolve_template(brand_id, template_id)
    except LookupError:
        return None
    if not t.font_path or not t.font_file_verified:
        return None
    data = Path(t.font_path).read_bytes()
    return FontSet(source="brand_font", family_name=t.font_family, licence=t.font_licence,
                   licence_evidence=f"brand template {t.template_id} (sha256-pinned, open licence)",
                   variable_weight=False, faces=(Face(data=data, mime="font/ttf", fmt="truetype", weight="100 900"),),
                   problems=("brand font: one file serves every weight (weights above its own are synthesized)",))


def _aileron() -> FontSet:
    from brain_nexus.media.render.engine import font_bytes

    return FontSet(source="bundled_aileron", family_name="Aileron Regular (Pillow bundled)", licence="CC0-1.0",
                   licence_evidence="media.render.engine.FONT_LICENSE", variable_weight=False,
                   faces=(Face(data=font_bytes(), mime="font/ttf", fmt="truetype", weight="100 900"),),
                   problems=("no variable font available: one weight, bold is synthesized (typography deduction)",))


@lru_cache(maxsize=16)
def resolve(brand_id: str = "", template_id: str | None = None) -> FontSet:
    return (_brand(brand_id, template_id) if brand_id else None) or _geist() or _aileron()


def font_stack() -> str:
    # the fallback family is a named local() that never exists: missing glyphs fall to the browser default, which the
    # renderer detects (two different generic fallbacks measure differently) and reports
    return f"'{FAMILY}', '{FALLBACK_FAMILY}'"


__all__ = ["DEVANAGARI", "FAMILY", "Face", "FontSet", "devanagari", "font_stack", "resolve"]
