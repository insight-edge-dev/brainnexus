"""The second engine of the script: our own fixed rules, for when the language model does not answer (Mission 45, V4C04;
PROPOSED; beyond RC4, sandbox, pre-T00).

No provider is asked and nothing is paid. Every statement is a whole sentence of an approved entry of the brand, unchanged;
only the opening question, the headings and the closing line are ours. The result has the same shape as the model's script and
passes the same rules of form and the same claim gate, so every later check reads it like any other. Where the approved
sentences do not fill the format, there is no script: the reason says what is missing. Nothing is shortened or invented.

It is plainer than the model's script and reads no wishes of the client. It is used only where a person chose it.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import Any

from brain_nexus.agents.central_brain.claim_gate import gate_findings
from brain_nexus.agents.central_brain.intelligence.base import BrainContext, clean, sha256_json
from brain_nexus.agents.central_brain.intelligence.script_task import (
    _COMMON_WORDS,
    SCRIPT_WRITING,
    SHAPES,
    Said,
    ScriptIn,
    ScriptOut,
    ScriptPictures,
    ScriptPoint,
    ScriptScene,
)

ENGINE, MODEL_ID = "own_script", "own-script-1"
FIXED = {"en": ("{}: what is worth knowing?", "Keep this in mind and take your time.", "Point"),
         "hi": ("{}: क्या जानना ज़रूरी है?", "यह बात याद रखें और जल्दबाज़ी न करें।", "बात")}
NTH = {"en": "one two three four five six seven eight".split(), "hi": "एक दो तीन चार पाँच छह सात आठ".split()}
_END = re.compile(r"(?<=[.!?।])\s+(?=\S)")
# "for forex beginners" says who it is for; the title and the question name the subject
_FOR = re.compile(r"\s+(for|step by step for)\s+[\w -]*beginners?$", re.IGNORECASE)
_VERB = re.compile(r"\s(only|is|are|means|sets|closes|shows|tells|gives|makes|helps|keeps|can|has|have|works|comes|starts|protects|limits|"
                   r"magnifies|increases|reduces|records|names|says|should|raises)\s", re.IGNORECASE)
# a sentence that points back at the one before it is only told together with it
_BACK = re.compile(r"^(\S+\s+){0,3}(it|its|this|that|these|those|they|them|their|he|she)\b|^(इस|यह|ये|इन|उस|वह|वे|उन)", re.IGNORECASE)


class NotEnough(ValueError):
    """The approved knowledge does not fill this format; the text says what is missing."""


def _sentences(i: ScriptIn, most: int) -> list[tuple[str, str]]:
    """``(item, sentence)`` in the order of the knowledge (nearest to the topic first): whole sentences only, and none
    that promises, advises or calls to trade."""
    from brain_nexus.media.creative.language import matches

    out: list[tuple[str, str]] = []
    for k in i.knowledge:
        for s in _END.split(clean(k.text, 2000)):
            if 4 <= len(s.split()) <= most and len(s) <= 600 and s[-1] in ".!?।" and matches(s, i.language) \
                    and s not in (x for _i, x in out) \
                    and not gate_findings({"text": s}, level="financial", evidence_text={}):
                out.append((k.item_id, s))
    return out


def _subject(text: str) -> set[str]:
    """The words that say what a text is about, by stem; Hindi words are read whole."""
    return {w[:5] for w in re.findall(r"[^\s.,:;!?।()\"'/]+", text.lower()) if len(w) > 4 and w not in _COMMON_WORDS}


def _alone(rows: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [x for x in rows if not _BACK.search(x[1])]


def _heading(item: str, said: str, titles: Mapping[str, str], used: set[str], n: int, language: str) -> str:
    """The title a person gave the entry; else what the sentence speaks about; else its number."""
    from brain_nexus.media.creative.language import matches

    subject = re.sub(r"^(a|an|the)\s+", "", _VERB.split(said, maxsplit=1)[0], flags=re.IGNORECASE) if _VERB.search(said) else ""
    for x in (titles.get(item) or "", subject):
        x = " ".join(x.split()).strip(" .!?,")
        if 3 <= len(x) <= 60 and len(x.split()) <= 6 and ":" not in x and matches(x, language) and x.lower() not in used:
            used.add(x.lower())
            return x[0].upper() + x[1:]
    return f"{FIXED[language][2]} {NTH[language][n]}"


def _divisions(rest: list[tuple[str, str]], points: tuple[int, int], per_point: int, room: tuple[int, int]
               ) -> Iterator[list[tuple[str, list[str]]]]:
    """Ways to tell ``rest`` in points, the richest first: another entry for every point where there are enough of them, then
    a further sentence of the same entry while there is room. ``room``: words of all points together."""
    size = lambda x: len(x.split())  # noqa: E731
    able = _alone(rest)
    first = [x for n, x in enumerate(able) if x[0] not in {y[0] for y in able[:n]}]
    order = first + [x for x in able if x not in first]
    for n in range(min(points[1], len(order)), points[0] - 1, -1):
        chosen = sorted(order[:n], key=rest.index)
        out = [(item, [s]) for item, s in chosen]
        total = sum(size(s) for _i, s in chosen)
        for x in rest:  # after the sentence before it, never on its own
            home = next((p for p in out if p[0] == x[0] and x not in chosen and sum(map(size, p[1])) + size(x[1]) <= per_point
                         and rest.index((x[0], p[1][-1])) + 1 == rest.index(x)), None)
            if home is not None and total + size(x[1]) <= room[1]:
                home[1].append(x[1])
                total += size(x[1])
        if room[0] <= total <= room[1]:
            yield out


def compose(i: ScriptIn, titles: Mapping[str, str] | None = None) -> ScriptOut:
    """The script of this piece from whole approved sentences, or ``NotEnough``."""
    from brain_nexus.media.creative.category import look_for, own_scene

    s, ctx = SHAPES[i.format], BrainContext(tenant_id="own", brand_id=None)
    ask, end, _ = FIXED[i.language]
    about = _FOR.sub("", clean(i.topic, 80))
    title = about[0].upper() + about[1:]
    hook = ask.format(title) if ":" not in title else f"{title}."
    found = _sentences(i, s.per_point + 6)
    if len(_alone(found)) < s.points[0] + 1:
        raise NotEnough(f"{len(_alone(found))} approved sentence(s) can stand alone in this format, at least {s.points[0] + 1} are "
                        "needed; add and approve more knowledge on the topic")
    look, why = look_for(i.category, i.topic), ""
    own = len(hook.split()) + len(end.split())
    subject, nearest = _subject(about), i.knowledge[0]
    near = bool(_subject(i.topic) & _subject(f"{(titles or {}).get(nearest.item_id, '')} {nearest.text}"))
    for item, key in _alone(found):
        if not subject & _subject(key) and not (near and item == nearest.item_id):
            continue  # the main message is about the topic
        n = own + len(key.split())
        if s.on_camera and n - len(end.split()) > s.on_camera[0]:
            continue
        for parts in _divisions([x for x in found if x[1] != key], s.points, s.per_point + 6, (s.words[0] - n, s.words[1] - n)):
            used = {title.lower()}
            seen = [own_scene(look, i.topic, k) for k in range(len(parts) + 2)]
            told = [ScriptScene(treatment="place", diagram="")] * (len(parts) + 2)
            if s.on_camera:
                told[0] = told[-1] = ScriptScene(treatment="presenter", diagram="")
            try:
                out = ScriptOut(title=title, hook=hook, key_message=Said(text=key, evidence_ids=(item,)), closing=end, points=tuple(
                    ScriptPoint(heading=_heading(e, x[0], titles or {}, used, k, i.language), text=" ".join(x), evidence_ids=(e,))
                    for k, (e, x) in enumerate(parts)), scenes=tuple(told),
                    pictures=ScriptPictures(place=look.settings[0], opening=seen[0], points=tuple(seen[1:-1]), closing=seen[-1]))
            except ValueError as e:  # a sentence of the brand that is longer than a line may be
                why = f"a line does not fit the format ({type(e).__name__})"
                continue
            bad = SCRIPT_WRITING.checks(out, i, ctx) + gate_findings(out, level="financial", evidence_text={
                k.item_id: k.text for k in i.knowledge})
            if not bad:
                return out
            why = bad[0]
    raise NotEnough("the approved sentences on this topic do not fill this format ("
                    + (why or f"one short sentence about the topic and {s.points[0]} more points are needed, {s.words[0]} to {s.words[1]} words together")
                    + "); add and approve more knowledge, or wait for the language model")


def write(fields: dict[str, Any], titles: Mapping[str, str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """``(script as JSON, provenance)``, as ``StageAI.run`` returns them."""
    i = ScriptIn.model_validate(fields)
    return compose(i, titles).model_dump(mode="json"), {
        "kind": "local", "provider_id": "local", "model_id": MODEL_ID, "synthetic": False, "ai_generated": False, "origin": "own_rules",
        "input_sha256": sha256_json(i.model_dump(mode="json")), "requests": [],
        "note": "put together by fixed rules from whole approved sentences of the brand; no language model was asked and nothing was paid"
                + ("; the client's wishes for the wording were not read" if i.client_said else "")}


__all__ = ["ENGINE", "MODEL_ID", "NotEnough", "compose", "write"]
