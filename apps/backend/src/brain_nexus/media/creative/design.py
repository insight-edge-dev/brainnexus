"""Design system: layout families, compositions, type scales, artwork styles, fingerprints.

Mission 41 Lane C (operator-approved beyond RC4; sandbox, pre-T00).

A layout family is a composition grammar (where the hero sits, how the eye travels, what carries the message), not a
re-positioned text box. Each family declares the content it needs (a verified figure, a framework of points, a
comparison, a myth/fact pair, a series) so a brief never asks a family to draw what the content does not have.

Variation across a batch is planned deterministically (``plan_variations``): coprime rotations over family,
composition, palette scheme, type scale, artwork style and motion language, then repaired until every pair is below
the near-duplicate threshold. ``similarity`` is the weighted share of equal design features; two designs that differ
only in their text score 1.0 (a duplicate), whatever the words say.
"""

from __future__ import annotations

import hashlib
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.media.creative.palette import SCHEMES, Scheme

LayoutFamily = Literal["editorial_split", "data_hero", "typographic_poster", "framework_grid", "comparison_split",
                       "myth_fact", "checklist_card", "timeline_flow"]
FAMILIES: tuple[LayoutFamily, ...] = ("editorial_split", "data_hero", "typographic_poster", "framework_grid",
                                      "comparison_split", "myth_fact", "checklist_card", "timeline_flow")
ArtworkStyle = Literal["topographic", "isometric_blocks", "gradient_mesh", "halftone_field", "paper_layers",
                       "geometric_grid", "concentric_orbits", "flow_ribbons"]
ARTWORK_STYLES: tuple[ArtworkStyle, ...] = ("topographic", "isometric_blocks", "gradient_mesh", "halftone_field",
                                            "paper_layers", "geometric_grid", "concentric_orbits", "flow_ribbons")
TypeScaleId = Literal["editorial", "bold_display", "technical", "humanist"]
TYPE_SCALE_IDS: tuple[TypeScaleId, ...] = ("editorial", "bold_display", "technical", "humanist")
MotionLanguage = Literal["measured", "kinetic", "editorial"]
MOTION_LANGUAGES: tuple[MotionLanguage, ...] = ("measured", "kinetic", "editorial")
Need = Literal["figure", "series", "sequence", "comparison", "points", "myth_fact"]  # sequence: a series in time
NEAR_DUPLICATE_THRESHOLD = 0.75
WEIGHTS: dict[str, float] = {"layout_family": 0.30, "composition": 0.10, "palette_scheme": 0.15, "hue": 0.05,
                             "type_scale": 0.10, "artwork_style": 0.15, "hero": 0.10, "density": 0.05}


class LayoutDef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    family: LayoutFamily
    label: str
    hero: Literal["artwork", "figure", "headline", "framework", "comparison", "checklist", "timeline", "myth_fact"]
    compositions: tuple[str, ...]
    needs: tuple[Need, ...] = ()
    density: Literal["low", "medium", "high"]
    min_points: int = 0
    max_points: int = 6
    reading_path: str


LAYOUTS: dict[str, LayoutDef] = {d.family: d for d in (
    LayoutDef(family="editorial_split", label="Editorial split", hero="artwork",
              compositions=("art_right", "art_left", "art_top"), density="medium", max_points=3,
              reading_path="kicker -> headline -> deck -> evidence footnote; artwork panel bleeds off one edge"),
    LayoutDef(family="data_hero", label="Data hero", hero="figure",
              compositions=("figure_top", "figure_left", "chart_first"), needs=("figure", "series"), density="medium",
              max_points=2, reading_path="hero figure -> what it means -> chart -> assumptions"),
    LayoutDef(family="typographic_poster", label="Typographic poster", hero="headline",
              compositions=("stacked_left", "centered_axis", "offset_diagonal"), density="low", max_points=1,
              reading_path="oversized statement with one highlighted phrase -> single supporting line"),
    LayoutDef(family="framework_grid", label="Framework grid", hero="framework",
              compositions=("grid_2x2", "steps_vertical", "steps_horizontal"), needs=("points",), density="high",
              min_points=3, max_points=4, reading_path="headline -> numbered cells in order -> takeaway"),
    LayoutDef(family="comparison_split", label="Comparison split", hero="comparison",
              compositions=("columns", "rows", "balance"), needs=("comparison",), density="medium", max_points=2,
              reading_path="question -> side A vs side B with matched metrics -> verdict line"),
    LayoutDef(family="myth_fact", label="Myth and fact", hero="myth_fact",
              compositions=("stacked", "side_by_side"), needs=("myth_fact",), density="medium", max_points=2,
              reading_path="the myth (muted, struck) -> the fact (emphasised) -> why"),
    LayoutDef(family="checklist_card", label="Checklist card", hero="checklist",
              compositions=("rail_left", "card_center"), needs=("points",), density="high", min_points=3,
              max_points=6, reading_path="headline -> checked items top to bottom -> keep-this note"),
    LayoutDef(family="timeline_flow", label="Timeline flow", hero="timeline",
              compositions=("horizontal_track", "vertical_track"), needs=("series", "sequence"), density="medium", max_points=2,
              reading_path="headline -> milestones along the track (verified values) -> assumption line"),
)}


class TypeLevel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Literal["display", "headline", "subhead", "body", "figure", "label", "caption", "disclaimer"]
    size_px: int = Field(ge=8, le=400)  # at the 1080 px short side; scaled with the frame
    weight: int = Field(ge=100, le=900)
    line_height: float = Field(ge=0.8, le=2.0)
    tracking_em: float = Field(ge=-0.08, le=0.3)
    case: Literal["sentence", "upper"] = "sentence"
    max_lines: int = Field(ge=1, le=12)
    numerals: Literal["proportional", "tabular"] = "proportional"


class TypeScale(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    scale_id: TypeScaleId
    ratio: float
    levels: tuple[TypeLevel, ...]

    def level(self, role: str) -> TypeLevel:
        return next(lv for lv in self.levels if lv.role == role)


def _scale(sid: TypeScaleId, ratio: float, body: int, w_disp: int, w_head: int, w_body: int, track: float,
           kicker_upper: bool, tabular: bool) -> TypeScale:
    def sz(k: int) -> int:
        return round(body * ratio ** k)

    num = "tabular" if tabular else "proportional"
    return TypeScale(scale_id=sid, ratio=ratio, levels=(
        TypeLevel(role="display", size_px=sz(3), weight=w_disp, line_height=1.02, tracking_em=track, max_lines=4),
        TypeLevel(role="headline", size_px=sz(2), weight=w_head, line_height=1.08, tracking_em=track / 2,
                  max_lines=4),
        TypeLevel(role="subhead", size_px=sz(1), weight=min(900, w_body + 160), line_height=1.2, tracking_em=0.0,
                  max_lines=3),
        TypeLevel(role="body", size_px=body, weight=w_body, line_height=1.38, tracking_em=0.0, max_lines=6),
        TypeLevel(role="figure", size_px=round(sz(3) * 1.3), weight=min(900, w_disp + 40), line_height=0.95,
                  tracking_em=track * 1.2, max_lines=1, numerals="tabular"),
        TypeLevel(role="label", size_px=round(body * 0.72), weight=640, line_height=1.2,
                  tracking_em=0.12 if kicker_upper else 0.02, case="upper" if kicker_upper else "sentence",
                  max_lines=2, numerals=num),
        TypeLevel(role="caption", size_px=round(body * 0.7), weight=w_body, line_height=1.35, tracking_em=0.0,
                  max_lines=3, numerals=num),
        TypeLevel(role="disclaimer", size_px=max(18, round(body * 0.58)), weight=w_body, line_height=1.3,
                  tracking_em=0.0, max_lines=3),
    ))


TYPE_SCALES: dict[str, TypeScale] = {
    "editorial": _scale("editorial", 1.333, 34, 740, 680, 420, -0.025, True, False),
    "bold_display": _scale("bold_display", 1.5, 32, 860, 800, 460, -0.04, True, False),
    "technical": _scale("technical", 1.25, 34, 650, 620, 400, -0.01, False, True),
    "humanist": _scale("humanist", 1.414, 33, 700, 640, 430, -0.02, False, False),
}


class DesignChoice(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    layout_family: LayoutFamily
    composition: str
    palette_scheme: Scheme
    type_scale: TypeScaleId
    artwork_style: ArtworkStyle
    motion_language: MotionLanguage

    def fingerprint(self, hue: str) -> dict[str, str]:
        d = LAYOUTS[self.layout_family]
        return {"layout_family": self.layout_family, "composition": self.composition,
                "palette_scheme": self.palette_scheme, "hue": hue, "type_scale": self.type_scale,
                "artwork_style": self.artwork_style, "hero": d.hero, "density": d.density}


def similarity(a: dict[str, str], b: dict[str, str]) -> float:
    """Weighted share of equal design features (0 = nothing shared, 1 = the same design)."""
    return round(sum(w for k, w in WEIGHTS.items() if a.get(k) == b.get(k)), 4)


def near_duplicates(fps: list[dict[str, str]], threshold: float = NEAR_DUPLICATE_THRESHOLD
                    ) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    for i in range(len(fps)):
        for j in range(i + 1, len(fps)):
            s = similarity(fps[i], fps[j])
            if s >= threshold:
                shared = sorted(k for k in WEIGHTS if fps[i].get(k) == fps[j].get(k))
                out.append({"a": i, "b": j, "similarity": s, "shared": shared})
    return out


def _seed(*parts: str) -> list[int]:
    h = hashlib.sha256("|".join(parts).encode("utf-8")).digest()
    return list(h)


def plan_variations(n: int, eligible: list[list[LayoutFamily]], *, seed: str,
                    hue_for: dict[str, str] | None = None) -> list[DesignChoice]:
    """``eligible[i]``: the families content item ``i`` can carry (from its needs). Deterministic for a seed."""
    if n != len(eligible) or n < 1:
        raise ValueError("one eligibility list per item is required")
    s = _seed(seed)
    hue_for = hue_for or {}
    out: list[DesignChoice] = []
    used_fam: dict[str, int] = {}
    for i in range(n):
        fams = [f for f in FAMILIES if f in set(eligible[i])] or ["editorial_split"]
        # least-used eligible family first (rotation start from the seed) -> layout families spread over the batch
        start = s[0] % len(fams)
        order = fams[start:] + fams[:start]
        fam = min(order, key=lambda f: (used_fam.get(f, 0), order.index(f)))
        used_fam[fam] = used_fam.get(fam, 0) + 1
        comps = LAYOUTS[fam].compositions
        comp = comps[(s[1] + used_fam[fam] - 1) % len(comps)]
        choice = DesignChoice(layout_family=fam, composition=comp,
                              palette_scheme=SCHEMES[(s[2] + i * 5) % len(SCHEMES)],
                              type_scale=TYPE_SCALE_IDS[(s[3] + i * 3) % len(TYPE_SCALE_IDS)],
                              artwork_style=ARTWORK_STYLES[(s[4] + i * 3) % len(ARTWORK_STYLES)],
                              motion_language=MOTION_LANGUAGES[(s[5] + i) % len(MOTION_LANGUAGES)])
        # repair: never a near duplicate of an earlier item (bounded: palette x artwork x type rotations)
        for bump in range(len(SCHEMES) * len(ARTWORK_STYLES)):
            fp = choice.fingerprint(hue_for.get(choice.palette_scheme, choice.palette_scheme))
            if all(similarity(fp, o.fingerprint(hue_for.get(o.palette_scheme, o.palette_scheme)))
                   < NEAR_DUPLICATE_THRESHOLD for o in out):
                break
            choice = choice.model_copy(update={
                "palette_scheme": SCHEMES[(SCHEMES.index(choice.palette_scheme) + 1) % len(SCHEMES)],
                "artwork_style": ARTWORK_STYLES[(ARTWORK_STYLES.index(choice.artwork_style) + 1 + bump // 6)
                                                % len(ARTWORK_STYLES)]})
        out.append(choice)
    return out


__all__ = ["ARTWORK_STYLES", "ArtworkStyle", "DesignChoice", "FAMILIES", "LAYOUTS", "LayoutDef", "LayoutFamily",
           "MOTION_LANGUAGES", "MotionLanguage", "NEAR_DUPLICATE_THRESHOLD", "TYPE_SCALES", "TYPE_SCALE_IDS",
           "TypeLevel", "TypeScale", "TypeScaleId", "WEIGHTS", "near_duplicates", "plan_variations", "similarity"]
