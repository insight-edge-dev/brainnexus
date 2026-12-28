"""The Creative Director of one piece (Mission 44, owner's creative correction; beyond RC4; sandbox, pre-T00).

``direction_for(brief)`` decides, before anything is drawn or ordered, what carries every scene and in which world the
piece plays:

* ``presenter``  a person speaks to the viewer, next to what they explain;
* ``diagram``    an animated diagram that shows exactly what the voice says (``diagrams``);
* ``place``      a real place of the category (``category``), photographed or filmed.

A script may say it itself (``ContentUnit.treatment``/``diagram``/``setting``); what it leaves open is decided here from
the meaning of the words, never from a list for one industry. Only pieces from a real script, or with a direction of
their own, are directed; every other brief gives ``None`` and is made as before. The same brief gives the same direction.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from brain_nexus.media.creative.brief import ContentUnit, StructuredCreativeBrief

REAL_SCRIPT = "script:production-run:"


@dataclass(frozen=True)
class Scene:
    unit_id: str
    treatment: str  # presenter | diagram | place
    diagram: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    setting: str = ""
    objective: str = ""
    subject: str = ""
    picture_ok: bool = True  # the picture the script asked for belongs to this subject
    picture_reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class Direction:
    category: str
    look: Any
    setting: str
    concept: str
    scenes: dict[str, Scene]
    prohibited: tuple[str, ...] = ()

    @property
    def category_key(self) -> str:
        return str(self.look.key)

    def of(self, unit_id: str) -> Scene:
        return self.scenes[unit_id]


OBJECTIVE = {"cover": "stop the viewer and open the question", "takeaway": "leave one sentence to keep, then the next step",
             "myth_fact": "correct a common mistake", "figure": "make one number understood", "comparison": "show the difference",
             "timeline": "show the course of time", "checklist": "give steps to follow", "framework": "give the whole picture"}


def is_real(brief: StructuredCreativeBrief) -> bool:
    return brief.messaging.copy_ref.startswith(REAL_SCRIPT) or any(u.treatment or u.diagram or u.setting for u in brief.units)


def category_of(brief: StructuredCreativeBrief) -> str:
    """The category whose notice the piece carries; its topic narrows it down (``category.look_for``)."""
    from brain_nexus.media.creative.brief import CATEGORY_NOTICE

    if any(d.kind == "finance" for d in brief.disclaimers):
        return "finance"
    said = {d.text for d in brief.disclaimers if d.kind == "category"}
    same = [k for k, v in CATEGORY_NOTICE.items() if v in said]
    if len(same) < 2:
        return same[0] if same else brief.topic
    # several categories share one notice: the place that was planned for the piece tells which one it is, else its words do
    from brain_nexus.media.creative import category as cat

    whole = " ".join([brief.topic, *(u.headline for u in brief.units)])
    home = next((u.setting for u in brief.units if u.setting), "")
    by_words = cat.look_for("", whole).key
    return next((k for k in same if home and home in cat.look_for(k, whole).settings), by_words if by_words in same else "general")


def direction_for(brief: StructuredCreativeBrief) -> Direction | None:
    if not is_real(brief):
        return None
    from brain_nexus.media.creative import category as cat
    from brain_nexus.media.creative import diagrams as dia

    name = category_of(brief)
    whole = " ".join([brief.topic, *(u.headline for u in brief.units)])
    look = cat.look_for(name, whole)
    places = tuple(look.settings)
    home = next((u.setting for u in brief.units if u.setting), places[0] if places else "")
    scenes: dict[str, Scene] = {}
    used: frozenset[str] = frozenset()
    kinds_ = _kinds(brief.units, name, dia)
    script = " ".join(f"{u.headline}. {u.narration} {' '.join(u.points)}" for u in brief.units)  # one example for the whole piece
    for u in brief.units:
        says = f"{u.headline}. {u.narration} {' '.join(u.points)}"
        kind = u.diagram if u.diagram in dia.KINDS else kinds_[u.unit_id] if not u.diagram else dia.pick(f"{u.diagram} {says}" if u.diagram else says, name, used) or (
            dia.pick(says, name))  # the same diagram again, from another side, rather than none
        if kind and not u.diagram and u.role == "takeaway" and not u.presenter:
            kind = ""  # the last line stands alone
        own = {"labels": _names(u, brief.units)} if kind in LISTS and _names(u, brief.units) else {}
        if kind == "checklist_ticks" and not own and not u.diagram:
            kind = ""  # ticks beside "First check" and "Second check" say nothing
        if kind in used and kind in dia.OTHER_SIDE:
            own = {**own, "side": dia.OTHER_SIDE[kind]}  # seen before in this piece: now what follows from it
        fits = cat.relevance(look, u.picture_idea, says) if u.picture_idea else None
        treatment = "presenter" if u.presenter else u.treatment if u.treatment in ("diagram", "place") else "diagram" if kind else "place"
        if treatment == "diagram" and not kind:
            treatment = "place"
        scenes[u.unit_id] = Scene(u.unit_id, treatment, kind if treatment != "place" else "",
                                  {**dia.params_for(kind, says, piece=script), **own} if kind else {}, u.setting or home,
                                  OBJECTIVE.get(u.role, "explain one step"), subject=_subject(u, kind, dia, treatment, home),
                                  picture_ok=fits is None or bool(fits.ok), picture_reasons=tuple(fits.reasons) if fits is not None and not fits.ok else ())
        if kind and treatment != "place":
            used |= {kind}
    kinds = [s.diagram for s in scenes.values() if s.diagram]
    people = any(s.treatment == "presenter" for s in scenes.values())
    concept = (("A presenter leads through the idea" if people else "The idea is shown rather than told")
               + (" with animated diagrams: " + ", ".join(dict.fromkeys(k.replace("_", " ") for k in kinds)) if kinds else "")
               + (f"; it plays in {home.split(',')[0]}" if home else ""))
    return Direction(name, look, home, concept[:400], scenes, tuple(look.unrelated)[:24])


LISTS = frozenset({"steps_flow", "checklist_ticks", "timeline_path"})
NAME_CHARS = 24  # a name in a diagram is read at a glance


def _names(u: ContentUnit, units: tuple[ContentUnit, ...]) -> list[str]:
    """What the steps or checks of a diagram are called: the scene's own points, or on the first and the last scene the
    points of the piece; [] when they are too long or too many to be names."""
    got = [p.split(": ", 1)[0].strip().rstrip(".") for p in u.points] or (
        [x.headline.strip().rstrip(".") for x in units if x.role == "point"] if u.index in (0, len(units) - 1) else [])
    return got if 2 <= len(got) <= 5 and all(0 < len(x) <= NAME_CHARS for x in got) else []


STUDIO = ("A calm modern studio with a plain desk and soft lamps, shelves far out of focus behind it, warm light from one side")


def plan_units(units: tuple[ContentUnit, ...], *, category: str, topic: str, place: str, background: str = "auto") -> tuple[ContentUnit, ...]:
    """Settles what a script asked for: its place when it belongs to the category, a diagram that exists for the words of
    the scene (else the place carries it), and a picture idea from the category's own world for every scene.

    ``background`` is a person's choice: a studio of the category, a working place of the category (never the script's own
    idea), moving graphics (no photograph behind a diagram) or the plain colours of the brand."""
    from brain_nexus.media.creative import category as cat
    from brain_nexus.media.creative import diagrams as dia

    look = cat.look_for(category, " ".join([topic, *(u.headline for u in units)]))
    home = place if place and cat.relevance(look, place, topic).ok and not cat.readable(place) else cat.place_for(look, topic)
    if background == "studio":
        home = next((p for p in look.settings if "studio" in p.lower()), STUDIO)
    elif background == "category_place":
        home = next((p for p in look.settings if "studio" not in p.lower() and p == cat.place_for(look, topic)), next(
            (p for p in look.settings if "studio" not in p.lower()), home))
    chosen = "" if background == "auto" else background
    out = []
    kinds = _kinds(units, look.key, dia)
    for u in units:
        says = f"{u.headline}. {u.narration} {' '.join(u.points)}"
        kind = kinds[u.unit_id] if u.treatment != "place" else ""  # beside a presenter a diagram is welcome, too
        treatment = "presenter" if u.presenter else "diagram" if kind else "place"
        out.append(u.model_copy(update={
            "treatment": treatment, "diagram": kind, "setting": home, "backdrop": chosen,
            "picture_idea": cat.fitting(look, u.picture_idea, says, seed=topic, index=u.index)[:300]}))
    return tuple(out)


def _kinds(units: tuple[ContentUnit, ...], name: str, dia: Any) -> dict[str, str]:
    """The diagram of every unit. The scenes that explain choose first; the opening takes what none of them needs, so that
    a viewer does not see the picture of the first seconds again as the first point."""
    out: dict[str, str] = {}
    used: frozenset[str] = frozenset()
    for u in [*units[1:], units[0]]:
        says = f"{u.headline}. {u.narration} {' '.join(u.points)}"
        kind = (dia.pick(f"{u.diagram} {says}", name, used) if u.diagram else "") or dia.pick(says, name, used)
        out[u.unit_id] = kind or dia.pick(says, name)  # the same diagram again, from another side, rather than none
        used |= {out[u.unit_id]} if out[u.unit_id] else set()
    return out


def _subject(u: ContentUnit, kind: str, dia: Any, treatment: str, home: str) -> str:
    if treatment == "presenter":
        return f"the presenter{', beside ' + dia.KINDS[kind].label.lower() if kind else ''}"
    return dia.KINDS[kind].label if treatment == "diagram" else u.picture_idea or home


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.?!।])\s+", text.strip()) if s]


__all__ = ["Direction", "REAL_SCRIPT", "Scene", "category_of", "direction_for", "is_real", "plan_units"]
