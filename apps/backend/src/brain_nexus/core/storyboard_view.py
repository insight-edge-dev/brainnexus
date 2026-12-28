"""What a person may read of the storyboard kept with a finished piece (Mission 44; sandbox, pre-T00, beyond RC4).

The creative engine keeps ``bn.storyboard.v1`` in the production record of the piece (the same document as its manifest).
This is the reading side only: known fields, bounded, never a picture prompt or a list of negative words (the content pages
return no prompts), and never a guess: what the engine did not write is ``None`` or an empty list. A document of another
schema counts as none.
"""

from __future__ import annotations

import re
from typing import Any

from brain_nexus.core.check_words import said

SCHEMA = "bn.storyboard.v1"
MAX_SCENES, MAX_SHOTS, MAX_LIST = 120, 20, 20
_FINDING = re.compile(r"^([A-Z][A-Z0-9_]*(?:-[A-Z0-9]+)*(?::[A-Za-z0-9_.-]+)*): (.+)$", re.S)


def _text(v: Any, n: int = 400) -> str | None:
    """A sentence from whatever the engine wrote: text, a list of texts, or a small record (its texts, in order)."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, dict):
        v = [f"{str(k).replace('_', ' ')}: {x}" for k, x in v.items() if isinstance(x, str | int | float) and not isinstance(x, bool) and x != ""]
    if isinstance(v, list | tuple):
        v = ", ".join(str(x).strip() for x in v if isinstance(x, str | int | float) and str(x).strip())
    return " ".join(str(v).split())[:n] or None


def _texts(v: Any) -> list[str]:
    return [t for t in (_text(x, 300) for x in (v if isinstance(v, list | tuple) else [v])) if t][:MAX_LIST]


def _num(v: Any) -> float | None:
    return round(float(v), 2) if isinstance(v, int | float) and not isinstance(v, bool) and 0 <= v < 1e6 else None


def _dict(v: Any) -> dict[str, Any]:
    return v if isinstance(v, dict) else {}


def _presenter(v: Any) -> dict[str, Any] | None:
    p = _dict(v)
    if not p:
        return None
    seconds = _num(p.get("seconds"))
    seen = p["visible"] if isinstance(p.get("visible"), bool) else (seconds > 0 if seconds is not None else None)
    return {"visible": seen, "seconds": seconds, "framing": _text(p.get("framing"), 120), "position": _text(p.get("position"), 120)}


def _relevance(v: Any) -> dict[str, Any] | None:
    r = _dict(v)
    if not isinstance(r.get("ok"), bool):
        return None
    return {"ok": r["ok"], "score": _num(r.get("score")), "reasons": _texts(r.get("reasons") or []), "note": _text(r.get("note"))}


def _shot(v: dict[str, Any]) -> dict[str, Any]:
    return {"kind": _text(v.get("kind"), 60), "start_s": _num(v.get("start_s")), "end_s": _num(v.get("end_s")),
            "words": _text(v.get("words")), "motion": _text(v.get("motion"), 120)}


def _scene(i: int, v: dict[str, Any]) -> dict[str, Any]:
    return {"scene_id": _text(v.get("scene_id"), 80) or f"scene-{i}", "start_s": _num(v.get("start_s")), "end_s": _num(v.get("end_s")),
            "narration": _text(v.get("narration"), 1200), "words": _text(v.get("words")), "objective": _text(v.get("objective")),
            "carried_by": _text(v.get("carried_by"), 60), "subject": _text(v.get("subject")),
            "background": _text(v.get("background")), "foreground": _text(v.get("foreground")),
            "presenter": _presenter(v.get("presenter")),
            "shots": [_shot(s) for s in v.get("shots") or [] if isinstance(s, dict)][:MAX_SHOTS] if isinstance(v.get("shots"), list) else [],
            "transition": _text(v.get("transition"), 120), "relevance": _relevance(v.get("relevance"))}


def storyboard_view(raw: Any) -> dict[str, Any] | None:
    """The readable storyboard, or ``None`` when ``raw`` is not a ``bn.storyboard.v1`` document with scenes."""
    d = _dict(raw)
    if d.get("schema") != SCHEMA or not isinstance(d.get("scenes"), list):
        return None
    scenes = [_scene(i, s) for i, s in enumerate((s for s in d["scenes"] if isinstance(s, dict)), 1)][:MAX_SCENES]
    if not scenes:
        return None
    w = _dict(d.get("direction"))
    return {"direction": {**{k: _text(w.get(k)) for k in ("objective", "audience", "hook", "visual_concept", "setting", "narrative",
                                                          "motion", "presenter", "cta")},
                          "disclosures": _texts(w.get("disclosures") or []), "prohibited": _texts(w.get("prohibited") or [])},
            "scenes": scenes}


def findings(evidence: Any) -> list[dict[str, Any]]:
    """What the design check of the piece said, in its own words, without the code in front: ``stops`` for a finding that
    holds the piece, ``note`` for advice."""
    design, out = _dict(_dict(evidence).get("design")), []
    for level, key in (("stops", "holds"), ("note", "notes")):
        for line in design.get(key) if isinstance(design.get(key), list) else []:
            t = _text(line)
            if t:
                m = _FINDING.match(t)
                out.append({"level": level, "code": m.group(1)[:80] if m else None, "text": said(m.group(2) if m else t)})
    return out[:40]


__all__ = ["SCHEMA", "findings", "storyboard_view"]
