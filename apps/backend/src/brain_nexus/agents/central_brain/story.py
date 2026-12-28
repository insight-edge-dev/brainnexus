"""How a written piece is told: an opening of its own, points that build on each other, an end that comes back to the start
(Mission 45, C020 and C021 for the article W11 and the WhatsApp text W12; sandbox, pre-T00).

Only the order of the approved statements and the lines around them are made here. A statement is never changed, left out
or added, and the opening and the end carry no statement: they name what the approved notes are about, or the subject.
Fixed rules, no model. PROPOSED: the order rule and the longest opening (as in the scripts: one line of 160 characters).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from brain_nexus.agents.central_brain import wording
from brain_nexus.agents.central_brain.claim_gate import gate_findings
from brain_nexus.agents.central_brain.compliance import LINK

OPENING_MAX = 160
_NAME_MAX = 48
_ARTICLE = re.compile(r"^(a|an|the)\s+", re.IGNORECASE)
_VERB = re.compile(r"\s(is|are|means|closes|shows|gives|makes|helps|keeps|can|has|have|works|starts|protects|limits|increases|reduces|"
                   r"says|should|must|follows)\s", re.IGNORECASE)
_IS = re.compile(r"\b(means|is an?|is the|are the|is called|refers to|describes)\b|का मतलब|कहते हैं|कहलाता", re.IGNORECASE)
_CARE = re.compile(r"\b(avoid|never|mistakes?|beware|careful|warning|do not|don't)\b|गलती|बचें|सावधान|कभी न", re.IGNORECASE)
_COMMON = frozenset("about above after again before being below could every other should their there these thing think those under until "
                    "where which while would your with from into more than that this have what when".split())


@dataclass(frozen=True)
class Point:
    """``name``: what it is about, in a few words ("" when that cannot be said)."""

    key: str
    name: str
    text: str


def _words(text: str) -> set[str]:
    return {w[:5] for w in re.findall(r"[^\s.,:;!?।()\"'/*_-]+", text.lower()) if len(w) > 3 and w not in _COMMON}


def name_of(text: str, title: str = "") -> str:
    """The title a person gave the note, else what its sentence speaks about. No question, figure or half word."""
    subject = _ARTICLE.sub("", _VERB.split(text, maxsplit=1)[0]) if _VERB.search(text) else ""
    for x in (title, subject):
        x = " ".join(x.split()).strip(" .!,:;")
        if 3 <= len(x) <= _NAME_MAX and len(x.split()) <= 6 and not re.search(r"[\d?:;,|*_]", x) and wording.matches(x, wording.LANGUAGE.get() or "en") \
                and not gate_findings({"text": x}, level="financial", evidence_text={}):
            return x[0].upper() + x[1:]
    return ""


def in_order(points: Sequence[Point]) -> list[Point]:
    """A point that speaks about the subject of another one comes after it. Where that decides nothing: first what something is,
    then the rest, then what to be careful with, and otherwise the order given."""
    said, subject = [_words(f"{p.name} {p.text}") for p in points], [_words(p.name) for p in points]

    def needs(b: int, a: int) -> bool:
        return bool(subject[a]) and subject[a] <= said[b] and not (subject[b] and subject[b] <= said[a])

    rank = [2 if _CARE.search(p.text) else 0 if _IS.search(p.text) else 1 for p in points]
    left, out = list(range(len(points))), []
    while left:
        free = [b for b in left if not any(a != b and needs(b, a) for a in left)] or left
        out.append(min(free, key=lambda k: (rank[k], k)))
        left.remove(out[-1])
    return [points[k] for k in out]


def _names(points: Sequence[Point], subject: str) -> list[str]:
    """The names of the first two points: they are in the piece even when it has to be shortened."""
    out: list[str] = []
    for p in points[:2]:
        if p.name and p.name.lower() not in (x.lower() for x in (*out, subject)):
            out.append(p.name)
    return out


def opening(points: Sequence[Point], subject: str) -> str:
    """One question that belongs to this piece and leads to its first points; "" when a Hindi piece has no words for it."""
    names, hi = _names(points, subject), wording.hindi()
    about = " ".join(subject.split()).strip(" .:;!?")
    about = about[:1].upper() + about[1:]
    if len(names) == 2:
        return f"{names[0]} और {names[1]}: इनका मतलब क्या है और पहले क्या समझें?" if hi else \
            f"{names[0]} and {names[1]}: what does each one mean, and which one comes first?"
    if names:
        return f"{names[0]}: इसका मतलब क्या है?" if hi else f"{names[0]}: what does it mean, and what follows from it?"
    if len(about) > 110 or not wording.matches(about, "hi" if hi else "en"):
        return "" if hi else "What is worth knowing here, and what comes first?"
    return f"{about}: क्या जानना ज़रूरी है?" if hi else f"{about}: what is worth knowing, and what comes first?"


def ending(points: Sequence[Point]) -> str:
    """Back to the start: the point to begin with when somebody reads it again; "" when it has no name."""
    first = points[0].name if points else ""
    if not first:
        return ""
    return f"दोबारा पढ़ते समय यहाँ से शुरू करें: {first}." if wording.hindi() else f"When you come back to this, begin with {first}."


def problems(line: str, rest: Sequence[str]) -> list[str]:
    """What is wrong with an opening: the rules that the opening of a script has to keep as well."""
    out = []
    if not 2 <= len(line) <= OPENING_MAX:
        out.append(f"the opening has {len(line)} characters, 2 to {OPENING_MAX} are asked for")
    if not wording.matches(line, wording.LANGUAGE.get()):
        out.append("the opening is not written in the language of the piece")
    plain = [" ".join(re.findall(r"\w+", x.lower())) for x in (line, *rest)]
    if plain[0] in plain[1:]:
        out.append("the opening is repeated in the piece")
    if LINK.search(line):
        out.append("the opening has a link")
    return out + [f"the opening: {f.split(': ', 1)[-1]}" for f in gate_findings({"text": line}, level="financial", evidence_text={})]


__all__ = ["OPENING_MAX", "Point", "ending", "in_order", "name_of", "opening", "problems"]
