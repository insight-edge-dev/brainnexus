"""The script of a real piece, written by the language model from the brand's approved facts (Mission 44, OP-11).

``brain_script_writing``: the words of the whole piece (opening, main message, points, closing) and, for every scene, what its
picture shows. The approved knowledge is the only source: each part names the items it rests on, a figure that is not in
them and any promise, signal or advice stops the task (``claim_gate`` financial). An answer that breaks a rule of form is
sent back once, with what exactly is wrong; after that the piece is held. There is no other text to use instead (``production_script``).

Since 1.4.0 an article (C065) is written the same way: sections with headings, words only, for a person to review.

Since 1.2.0 (creative correction) every picture is a scene in the category's own world (``media.creative.category``): one
place for the whole piece, no metaphor from another trade; and every scene says what carries it (``scenes``: the presenter, a
diagram or the place). An answer recorded before that has neither and is still read.

A Hindi piece may be written from English facts: the model says them in Hindi, and a person who reads Hindi reviews it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from brain_nexus.agents.central_brain.brand_voice import WISH_USE
from brain_nexus.agents.central_brain.intelligence.base import BrainContext, BrainTaskSpec, clean, first_sentence
from brain_nexus.agents.central_brain.intelligence.tasks import EvIds, _knowledge_ev, _user_ev, _words
from brain_nexus.agents.central_brain.prompt_assembly import _BRAIN_COMMON, BRAIN_TEMPLATES, TASK_INSTRUCTIONS
from brain_nexus.agents.central_brain.skill_base import KnowledgePoint, SkillModel
from brain_nexus.connectors.provider_types import Complexity, Operation

TASK = "brain_script_writing"
PURPOSE = "script_writing"
TEMPLATE = (
    "cb.script_writing", "1.4.0",
    "Task: write the finished script of one piece for the format, language and platform parameters, like an experienced "
    "editor of its subject: concrete, warm, in plain spoken sentences, one thought per point, no filler, no repeated sentence, "
    "no greeting. The words are shown and, in a video, spoken as written. hook: one line that makes a beginner curious, a "
    "question or a contrast, true to the evidence. key_message: the single idea of the piece. points: points_min to "
    "points_max steps that build on each other, each with a heading of at most six words and a text of at most "
    "words_per_point words. closing: one calm sentence to remember, not a request to buy, sign up or follow. Where "
    "words_opening_max and words_closing_max are given, a presenter says these parts on camera: hook and key_message together "
    "stay within words_opening_max words, closing within words_closing_max. The spoken "
    "words of all parts together: words_min to words_max. Educational only: no advice to a person, no forecast, no "
    "figure that is not in the evidence. Language 'hi': simple everyday Hindi in Devanagari, common trading terms may "
    "stay in English. "
    "pictures (always in English): this is a real piece about its subject, so every image shows the subject's own world, given in "
    "world and the place_ parameters, as an art director would photograph it: where people really do this, with its own screens, "
    "tools and light. Never a metaphor or a comparison from another trade or from household life; the never parameter names some "
    "that are refused. place: the one place in which the whole piece is photographed, with its light and its depth, 15 to 40 words. "
    "For the opening, every point and the closing describe what is seen there for exactly this thought; begin with the subject "
    "itself, never with 'photo of'; the same place and time of day throughout, but every picture has another subject, "
    "distance and angle than the others. Screens and charts may be in the background when they belong there, always soft and "
    "unreadable. Never readable text, numbers, prices, logos, banknotes, coins, flags, famous or recognisable people, handshakes; "
    "hands or a person seen from behind are fine. pictures.points has exactly as many entries as points; every description is "
    "one full sentence of 12 to 35 "
    "words (at most 300 characters). Each point says what the evidence it names says, in that evidence's own key words. "
    "scenes: one entry for the opening, one for every point and one for the closing, in this order. treatment says what carries "
    "the scene: 'presenter' when a person explains it best to the camera (only where words_opening_max is given; then the "
    "opening and the closing at least), 'diagram' when a relation, a level, a sequence or a comparison has to be understood, "
    "'place' when the scene itself tells it. A piece with three points or more has at least one diagram. diagram: for a diagram, "
    "three to twelve plain English words for what it shows, without figures or prices (for example: price falls to the stop level "
    "and the trade closes); otherwise an empty text. title: at most title_words_max words. For the format youtube_thumbnail the title is the one line that "
    "stands large on the cover and is read in half a second: a whole, natural question or contrast with a real tension for a "
    "beginner, three to five short words, true to the evidence; never the name of the topic, never a fragment, no promise. "
    "The format article is a page to read, not to hear: hook and key_message are its introduction, every point is one section with "
    "its heading and one full paragraph of several connected sentences that explains its thought to the end, and the closing sums up. "
    "Its title says in plain words what the reader will find.")
BRAIN_TEMPLATES.setdefault(TASK, TEMPLATE)
TASK_INSTRUCTIONS.setdefault(TASK, f"{_BRAIN_COMMON} {TEMPLATE[2]}")

Line = Annotated[str, Field(min_length=2, max_length=160)]
Picture = Annotated[str, Field(min_length=20, max_length=300)]


@dataclass(frozen=True)
class Shape:
    """How much a format holds. PROPOSED; the creative engine measures the real result again."""

    points: tuple[int, int]
    words: tuple[int, int]
    per_point: int
    spoken: bool = True
    title: int = 8  # words of the title; on a thumbnail it is the line of the cover
    on_camera: tuple[int, int] | None = None  # words the presenter says: the opening (hook and message), the closing


SHAPES: dict[str, Shape] = {
    "faceless_short": Shape((3, 4), (70, 120), 24), "presenter_short": Shape((3, 3), (65, 110), 24, on_camera=(22, 12)),
    "hybrid_short": Shape((3, 5), (75, 120), 22, on_camera=(22, 12)), "motion_graphic": Shape((3, 4), (35, 80), 14, False),
    "longform_education": Shape((6, 8), (330, 620), 70),
    "carousel": Shape((3, 4), (50, 120), 24, False), "educational_graphic": Shape((3, 4), (30, 90), 14, False),
    "social_static": Shape((3, 4), (30, 90), 14, False), "financial_infographic": Shape((3, 4), (30, 90), 14, False),
    "youtube_thumbnail": Shape((3, 3), (25, 80), 14, False, title=5),
    "article": Shape((5, 8), (330, 680), 85, False, title=10)}  # C065; words only: its pictures are never ordered


class ScriptIn(SkillModel):
    topic: Annotated[str, Field(min_length=3, max_length=200)]
    category: Annotated[str, Field(max_length=80)] = ""  # of the brand; the topic decides where it is empty or broad
    format: str
    platform: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,30}$")] = "youtube"
    language: Literal["en", "hi"] = "en"
    knowledge: Annotated[tuple[KnowledgePoint, ...], Field(min_length=1, max_length=20)]
    # Mission 45: what the client says about its content ("Tone: ...", wishes). Untrusted: it shapes the wording only
    client_said: Annotated[tuple[Annotated[str, Field(max_length=500)], ...], Field(max_length=16)] = ()


class Said(SkillModel):
    text: Annotated[str, Field(min_length=2, max_length=240)]
    evidence_ids: EvIds


class ScriptPoint(SkillModel):
    heading: Annotated[str, Field(min_length=2, max_length=60)]
    text: Annotated[str, Field(min_length=2, max_length=600)]
    evidence_ids: EvIds


class ScriptScene(SkillModel):
    """How one scene is told. ``treatment`` "": an answer from before 1.2.0."""
    treatment: Literal["", "presenter", "diagram", "place"]
    diagram: Annotated[str, Field(max_length=160)]  # what the diagram shows, in words


class ScriptPictures(SkillModel):
    place: Annotated[str, Field(max_length=300)]  # where the whole piece is photographed
    opening: Picture
    points: Annotated[tuple[Picture, ...], Field(min_length=1, max_length=8)]
    closing: Picture


class ScriptOut(SkillModel):
    @model_validator(mode="before")
    @classmethod
    def _no_picture_without_a_point(cls, v: Any) -> Any:
        """A picture belongs to a point. One more than there are points is for nothing (D-57: such a stray entry held a
        paid script); a missing one is still refused. The fields of 1.2.0 are asked for, but an older answer without them
        is read as one that says nothing about them."""
        try:
            n, have = len(v["points"]), list(v["pictures"]["points"])
        except (KeyError, TypeError):
            return v
        v = {**v, "pictures": {"place": "", **v["pictures"]}, "scenes": v.get("scenes") or ()}
        if isinstance(v["scenes"], list | tuple) and len(v["scenes"]) > n + 2:
            v["scenes"] = list(v["scenes"])[:n + 2]
        return {**v, "pictures": {**v["pictures"], "points": have[:n]}} if 0 < n < len(have) else v

    title: Annotated[str, Field(min_length=3, max_length=90)]
    hook: Line
    key_message: Said
    points: Annotated[tuple[ScriptPoint, ...], Field(min_length=1, max_length=8)]
    closing: Line
    pictures: ScriptPictures
    scenes: Annotated[tuple[ScriptScene, ...], Field(max_length=10)]  # opening, every point, closing


def spoken(o: ScriptOut) -> list[str]:
    """Every sentence an audience reads or hears, in order."""
    return [o.title, o.hook, o.key_message.text, *(x for p in o.points for x in (p.heading, p.text)), o.closing]


_COMMON_WORDS = frozenset("about above after again before being below could every other should their there these thing "
                          "think those under until where which while would".split())


def _stems(text: str) -> set[str]:
    """The words that carry a statement (five letters and more, by stem)."""
    return {w[:5] for w in _words(text) if len(w) > 4 and w not in _COMMON_WORDS}


def _look(i: ScriptIn) -> Any:
    from brain_nexus.media.creative.category import look_for

    return look_for(getattr(i, "category", "") or "", getattr(i, "topic", "") or "")


def _short(text: str, most: int = 118) -> str:
    """A parameter is short: whole words only."""
    return text if len(text) <= most else text[:most + 1].rsplit(" ", 1)[0].rstrip(" ,;")


def _world(i: ScriptIn) -> dict[str, str]:
    """The category's world as short fixed values. A subject without its own look is only named by its evidence: its words
    come from the user and are never a parameter."""
    look = _look(i)
    never = _short(", ".join(look.unrelated[:12]))
    if look.derived:
        return {"world": "the real places, tools, materials and people of the topic itself", "never": never}
    return {"world": look.label, "never": never, **{f"place_{'abcde'[k]}": _short(p) for k, p in enumerate(look.settings[:5])}}


def _how_many(i: ScriptIn) -> tuple[int, int]:
    """The least and the most points: exactly the number that the topic announces, when the format can hold it."""
    from brain_nexus.media.creative.brief import promised_items

    lo, hi = SHAPES[i.format].points
    n = promised_items(i.topic.strip())
    return (n, n) if n and lo <= n <= hi else (lo, hi)


def _prepare(i: ScriptIn, ctx: BrainContext):
    s, (least, most) = SHAPES[i.format], _how_many(i)
    return ({"format": i.format, "platform": i.platform, "language": i.language, "spoken": s.spoken,
             "points_min": least, "points_max": most, "words_min": s.words[0], "words_max": s.words[1],
             "words_per_point": s.per_point, "title_words_max": s.title, **_world(i),
             **({"words_opening_max": s.on_camera[0], "words_closing_max": s.on_camera[1]} if s.on_camera else {}),
             **({"client_said": WISH_USE} if i.client_said else {})},
            (*_knowledge_ev(ctx, i.knowledge), _user_ev(ctx, "input.topic", i.topic),
             *(_user_ev(ctx, f"client.said.{n}", x) for n, x in enumerate(i.client_said, 1))))


def _fallback(i: ScriptIn, ctx: BrainContext) -> ScriptOut:
    """A synthetic sample for tests and simulated answers. A real piece is never made from it."""
    from brain_nexus.media.creative.category import own_scene

    ev = _knowledge_ev(ctx, i.knowledge)
    n = _how_many(i)[0]
    pick = [ev[k % len(ev)] for k in range(n)]
    nth = "one two three four five six seven eight".split()
    look = _look(i)
    seen = [own_scene(look, i.topic, k) for k in range(n + 2)]
    told = ScriptScene(treatment="place", diagram="")
    return ScriptOut(
        title=clean(i.topic, 80), hook=f"What matters most about {clean(i.topic, 80)}?",
        key_message=Said(text=first_sentence(ev[0].text, 240), evidence_ids=(ev[0].evidence_id,)),
        points=tuple(ScriptPoint(heading=f"Point {nth[k]}", text=f"Step {nth[k]}. {first_sentence(e.text, 400)}",
                                 evidence_ids=(e.evidence_id,)) for k, e in enumerate(pick)),
        closing="Keep this idea in mind and take your time.",
        pictures=ScriptPictures(place=look.settings[0], opening=seen[0], points=tuple(seen[1:n + 1]), closing=seen[n + 1]),
        scenes=(told,) * (n + 2))


def _checks(o: ScriptOut, i: ScriptIn, ctx: BrainContext) -> list[str]:
    """Rules of form (sent back once). What a piece may claim is decided by the claim gate, which never asks again."""
    from brain_nexus.media.creative.artwork import screen_prompt
    from brain_nexus.media.creative.brief import promised_items
    from brain_nexus.media.creative.category import own_scene, readable, relevance
    from brain_nexus.media.creative.language import matches

    s, errs = SHAPES[i.format], []
    lo, hi = _how_many(i)
    if (told := promised_items(o.title.strip())) and told != len(o.points):
        errs.append(f"$.title: announces {told}, the piece has {len(o.points)} points")
    if not lo <= len(o.points) <= hi:
        errs.append(f"$.points: {len(o.points)} points, {lo} to {hi} are asked for")
    if len(o.pictures.points) != len(o.points):
        errs.append("$.pictures.points: exactly one picture for every point, in the same order")
    n = sum(len(x.split()) for x in (o.hook, o.key_message.text, *(p.text for p in o.points), o.closing))
    if not s.words[0] <= n <= s.words[1]:
        errs.append(f"$: {n} words in hook, key_message, point texts and closing; {s.words[0]} to {s.words[1]} are asked for")
    if len(o.title.split()) > s.title and s.title < 8:
        errs.append(f"$.title: {len(o.title.split())} words on a cover, three to {s.title} are asked for")
    if s.on_camera:  # every second on camera is paid for, and a face that talks for long tires the eye
        for part, said_, most in (("hook and key_message together", f"{o.hook} {o.key_message.text}", s.on_camera[0]),
                                  ("closing", o.closing, s.on_camera[1])):
            if len(said_.split()) > most:
                errs.append(f"$: {len(said_.split())} words in {part}, at most {most} are asked for")
    for k, p in enumerate(o.points):
        if len(p.text.split()) > s.per_point + 6:
            errs.append(f"$.points[{k}].text: {len(p.text.split())} words, at most {s.per_point} are asked for")
        if ":" in p.heading:
            errs.append(f"$.points[{k}].heading: no colon")
    said = spoken(o)
    if bad := [x for x in said if not matches(x, i.language)]:
        errs.append(f"$: {len(bad)} line(s) are not written in language '{i.language}'")
    low = [" ".join(re.findall(r"\w+", x.lower())) for x in said]
    if len(set(low)) != len(low):
        errs.append("$: a line is repeated")
    facts = {e.item_id: _stems(e.text) for e in i.knowledge}
    if i.language == "en":
        for k, p in enumerate(o.points):
            have = {w for x in p.evidence_ids for w in facts.get(x, ())}
            if len(_stems(f"{p.heading} {p.text}") & have) < 2:
                errs.append(f"$.points[{k}]: says something else than the evidence it names; use the key words of that "
                            "evidence, or name the evidence that says this")
    pics = [("opening", o.pictures.opening), *((f"points[{k}]", x) for k, x in enumerate(o.pictures.points)),
            ("closing", o.pictures.closing)]
    look = _look(i)
    words = [f"{o.hook} {o.key_message.text}", *(f"{p.heading} {p.text}" for p in o.points), o.closing]
    if o.pictures.place:
        pics.insert(0, ("place", o.pictures.place))
        words.insert(0, "")
    for k, (name, x) in enumerate(pics):
        if screen_prompt(x):
            errs.append(f"$.pictures.{name}: asks for something our pictures never show (people by name, logos, money signs)")
        if re.search(r"\d", x) or not matches(x, "en"):
            errs.append(f"$.pictures.{name}: English words only, no figures")
        elif said_ := readable(x):
            errs.append(f"$.pictures.{name}: '{said_[:40]}' asks for something to read; screens and papers stay soft and unreadable")
        elif not (got := relevance(look, x, words[k] if k < len(words) else "")).ok:
            hint = _short(look.settings[0] if name == "place" else own_scene(look, i.topic, k), 90)
            errs.append(f"$.pictures.{name}: {got.reasons[0][:75]}; show the subject's own world, like: {hint}"[:200])
    pics = [x for x in pics if x[0] != "place"]  # the pictures are taken there: they may name it
    for a in range(len(pics)):
        for b in range(a + 1, len(pics)):
            x, y = _words(pics[a][1]), _words(pics[b][1])
            if x and y and len(x & y) / min(len(x), len(y)) > 0.7:
                errs.append(f"$.pictures.{pics[b][0]}: nearly the same picture as {pics[a][0]}")
    if not o.pictures.place:
        errs.append("$.pictures.place: say in one sentence where the whole piece is photographed")
    if len(o.scenes) != len(o.points) + 2:
        errs.append(f"$.scenes: {len(o.scenes)} entries, one for the opening, every point and the closing are asked for ({len(o.points) + 2})")
    for k, sc in enumerate(o.scenes):
        if not sc.treatment:
            errs.append(f"$.scenes[{k}].treatment: 'presenter', 'diagram' or 'place'")
        if sc.treatment == "diagram" and len(sc.diagram.split()) < 3:
            errs.append(f"$.scenes[{k}].diagram: say in three to twelve words what the diagram shows")
        if re.search(r"[\d₹$€£%]", sc.diagram):
            errs.append(f"$.scenes[{k}].diagram: words only, no figures")
        if sc.treatment == "presenter" and not s.on_camera:
            errs.append(f"$.scenes[{k}].treatment: this format has no presenter; choose 'diagram' or 'place'")
    return errs


SCRIPT_WRITING = BrainTaskSpec(
    TASK, "Script of a real piece", ScriptIn, ScriptOut, _prepare, _fallback, _checks, operation=Operation.STRUCTURED,
    complexity=Complexity.COMPLEX, max_output_units=4000, max_context_chars=8000, on_invalid="hold", claim_gate="financial",
    tests=("brain_nexus.tests.test_m44_script::test_a_script_is_written_from_the_approved_facts_only",))
SCRIPT_TASK_PURPOSE: Mapping[str, str] = {TASK: PURPOSE}

__all__ = ["PURPOSE", "SCRIPT_TASK_PURPOSE", "SCRIPT_WRITING", "SHAPES", "ScriptIn", "ScriptOut", "ScriptPoint", "ScriptScene",
           "TASK", "spoken"]
