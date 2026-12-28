"""Real mode (Mission 44, operator OP-11, beyond RC4; sandbox, pre-T00): what is missing for a piece without stand-ins.

A draft may show a drawn picture, timing tones or the mock presenter, labelled as such. A real production may not: each
picture, voice and presenter clip its plan orders (``asset_plan.plan_assets``) has to be there as verified provider media.
``gaps`` names everything that is missing at once, before a single frame is rendered or stored; ``produce_brief`` refuses
the piece with ``REAL_ASSET_MISSING``. What the engine draws on purpose (type, charts from verified figures, plain brand
fields) is ordered from nobody and is no gap.
"""

from __future__ import annotations

import json
from typing import Any

from brain_nexus.media.creative import director as DR
from brain_nexus.media.creative import provider_media as PM
from brain_nexus.media.creative import stamp
from brain_nexus.media.creative.asset_plan import plan_assets
from brain_nexus.media.creative.brief import StructuredCreativeBrief

CODE = "REAL_ASSET_MISSING"
_NO = {"artwork": "no picture was generated for this scene", "narration": "no speech was generated for this scene",
       "presenter": "no presenter clip was generated for this scene"}


def _gap(kind: str, unit: str | None, need: str | None, reason: str) -> dict[str, Any]:
    return {"kind": kind, "unit_id": unit, "need_id": need, "reason": reason}


def gaps(brief: StructuredCreativeBrief, media: PM.ProviderMedia) -> list[dict[str, Any]]:
    """Every order of the plan without its own real asset."""
    out: list[dict[str, Any]] = []
    ordered: set[tuple[str, str | None]] = set()
    direction = DR.direction_for(brief)  # a scene told by its presenter, its diagram or its words alone needs no picture
    single = len(brief.units) == 1  # then a picture for the whole piece is the picture of its only page
    for n in plan_assets(brief, max_images=len(brief.units) + 1):
        have = media.of(n.role)
        unit = None if single and n.role == "artwork" and n.unit_id not in have else n.unit_id
        ordered.add((n.role, unit))
        got = have.get(unit)
        if got is None and n.role == "artwork" and direction is not None and n.unit_id in direction.scenes and (
                direction.of(n.unit_id).treatment != "place" or not direction.of(n.unit_id).picture_ok):
            continue
        if got is None:
            other = n.role == "artwork" and have
            out.append(_gap(n.role, n.unit_id, n.need_id, _NO[n.role] + (
                "; the picture of another scene would be shown again" if other else "")))
        elif stamp.is_fixture(got.provider_id):
            out.append(_gap(n.role, n.unit_id, n.need_id, "a test fixture is not AI output"))
    out += [_gap(i.role, i.unit_id, None, "a test fixture is not AI output") for i in media.inputs
            if stamp.is_fixture(i.provider_id) and (i.role, i.unit_id) not in ordered]
    if direction is None and brief.format_kind == "video" and not media.of("artwork") and not any(g["kind"] == "artwork" for g in out):
        out.append(_gap("artwork", brief.units[0].unit_id, None, "the cover needs a picture"))
    return out


def stored_gaps(ctx: Any, *, reuse: dict[str, dict[str, str]] | None, video_repair: dict[str, Any] | None
                ) -> list[dict[str, Any]]:
    """A repair builds on stored parts: they must not come from a draft."""
    out = []
    for page, layers in (reuse or {}).items():
        old = sorted(name for name, sha in layers.items()
                     if ctx.store.head(ctx.tenant_id, ctx.brand_id, sha).provenance.synthetic)
        if old:
            out.append(_gap("artwork", page.split("_")[0], None, "stored layers of a draft: " + ", ".join(old)))
    if video_repair:
        man = json.loads(ctx.store.get(ctx.tenant_id, ctx.brand_id, video_repair["prior_manifest_sha256"]))
        if (man.get("production") or {}).get("synthetic") is not False:
            out.append(_gap("broll", None, None, "the stored video was made with stand-ins: render it again"))
    return out


__all__ = ["CODE", "gaps", "stored_gaps"]
