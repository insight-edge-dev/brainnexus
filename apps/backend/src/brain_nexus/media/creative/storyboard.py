"""The storyboard a person reads (Mission 44, owner's creative correction; beyond RC4; sandbox, pre-T00).

``document`` writes down, scene by scene, what a directed piece says and shows, with the times of the finished file. It
is stored in the production's manifest (``bn.storyboard.v1``) and shown on the review page. It decides nothing: the
decisions are the direction's (``director``) and the cut's (``direct``, ``edit``).
"""

from __future__ import annotations

from typing import Any

from brain_nexus.media.creative.brief import StructuredCreativeBrief
from brain_nexus.media.creative.director import Direction

SCHEMA = "bn.storyboard.v1"
MOTION = {"wide": "presenter speaks", "close": "presenter speaks, closer", "diagram": "the diagram builds up with the voice",
          "picture": "slow camera move over the place", "detail": "closer view of the place", "clip": "filmed material",
          "type": "words arrive with the voice", "motion": "finished motion graphic"}


def document(brief: StructuredCreativeBrief, d: Direction, scenes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """``scenes``: the rendered scenes of a video; without them the plan alone (a still)."""
    from brain_nexus.media.creative import diagrams as dia

    timed = {s["unit_id"]: s for s in scenes or []}
    rows = []
    seconds = 0.0
    for u in brief.units:
        sc, t = d.of(u.unit_id), timed.get(u.unit_id)
        shots = [{"key": s["key"], "kind": s["kind"], "diagram": s.get("diagram"), "start_s": s["start_ms"] / 1000, "end_s": s["end_ms"] / 1000,
                  "motion": MOTION.get(s["kind"], "words arrive with the voice") + (
                      ", beside the diagram" if s.get("diagram") and s["kind"] in ("wide", "close") else "")}
                 for s in (t or {}).get("shots", [])]
        face = sum(s["end_s"] - s["start_s"] for s in shots if s["kind"] in ("wide", "close"))
        seconds += face
        rows.append({
            "scene_id": u.unit_id, "start_s": None if t is None else t["start_ms"] / 1000,
            "end_s": None if t is None else (t["start_ms"] + t["duration_ms"]) / 1000, "narration": u.narration, "words": u.headline,
            "objective": sc.objective, "carried_by": sc.treatment, "subject": sc.subject, "background": sc.setting,
            "foreground": dia.KINDS[sc.diagram].label if sc.diagram else "the words of the scene",
            "diagram": sc.diagram or None, "illustrative": bool(sc.diagram),
            "presenter": {"visible": face > 0, "framing": "beside the diagram" if sc.diagram and face else "to the viewer" if face else None,
                          "seconds": round(face, 1)},
            "shots": shots, "captions": brief.format_kind == "video", "transition": (t or {}).get("transition_in"),
            "sources": [e.ref_id for e in brief.evidence][:4], "asset_prompt": u.picture_idea or None, "negative": list(d.prohibited)[:12],
            "relevance": {"ok": sc.picture_ok, "reasons": list(sc.picture_reasons),
                          "note": "" if sc.picture_ok else "the picture ordered for this scene does not belong to the subject and is not shown"}})
    v = brief.visual
    return {"schema": SCHEMA, "direction": {
        "objective": brief.messaging.objective, "category": d.category, "world": d.category_key,
        "audience": brief.audience.segment, "hook": brief.messaging.hook,
        "visual_concept": d.concept, "palette": {"primary": v.palette.primary, "accent": v.palette.accent, "scheme": v.design.palette_scheme},
        "typography": v.design.type_scale, "setting": d.setting, "narrative": " → ".join(u.role for u in brief.units),
        "motion": v.design.motion_language, "presenter": f"on screen for {seconds:.0f} s" if seconds else "no presenter",
        "cta": brief.messaging.cta, "disclosures": [x.text for x in brief.disclaimers], "prohibited": list(d.prohibited)}, "scenes": rows}


__all__ = ["SCHEMA", "document"]
