"""Hashtags in words that go out (Mission 45, T030): each one once, and no promise about what a tag does.

Which tags fit a subject is decided where they are made (``skills_video.youtube_metadata``: only words of the subject, a few of them).
Here are the two rules for every text, whoever wrote it. No platform says how much a tag brings, so nobody may state it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

_TAG = re.compile(r"(?<![\w&/#])#([\w\u0900-\u0963]+)")
_WHAT = r"(?:hashtags?|#[\w\u0900-\u0963]+|हैशटैग\w*)"
_DOES = r"(?:brings?|gives?|gets?|gains?|boosts?|increases?|grows?|improves?|raises?|multipl(?:y|ies)|maximi[sz]es?|guarantees?|doubles?|triples?|drives?)"
_REACH = r"(?:reach|views?|viewers|followers|subscribers|likes|visibility|traffic|audience|viral|algorithm|रीच|व्यूज़?|फॉलोअर्स?|वायरल)"
_EFFECT = re.compile(rf"{_WHAT}[^.!?।\n]{{0,40}}?\b{_DOES}\b[^.!?।\n]{{0,60}}?\b{_REACH}\b|\b(?:go(?:es)? viral|more {_REACH}|{_DOES}\b[^.!?।\n]{{0,30}}?\b{_REACH})\b[^.!?।\n]{{0,30}}?"
                     rf"\b(?:with|by|through|using|from|thanks to)\b[^.!?।\n]{{0,30}}?{_WHAT}|हैशटैग[^.!?।\n]{{0,60}}?(?:रीच|व्यूज|व्यूज़|फॉलोअर|वायरल)[^.!?।\n]{{0,30}}?(?:बढ़|मिल|हो)", re.IGNORECASE)
_NOT = re.compile(r"\b(?:not?|never|cannot|nobody|nothing)\b|n['’]t\b|नहीं|कभी", re.IGNORECASE)


def once(tags: Iterable[str]) -> list[str]:
    """Each tag once, whatever its capital letters, in the order in which it came first."""
    out: dict[str, str] = {}
    for t in tags:
        if clean := t.strip().lstrip("#"):
            out.setdefault(clean.casefold(), clean)
    return list(out.values())


def without_repeats(said: str) -> str:
    """The text with every hashtag at its first place only."""
    seen: set[str] = set()

    def take(m: re.Match[str]) -> str:
        key = m.group(2).casefold()
        if key in seen:
            return ""
        seen.add(key)
        return m.group()
    if not _TAG.search(said):
        return said
    return re.sub(r"\n[ \t]+(?=#)", "\n", re.sub(r"([ \t]*)" + _TAG.pattern, take, said)).strip()


def promise(said: str) -> str | None:
    """The sentence that says a tag brings reach, or ``None``."""
    for s in re.split(r"(?<=[.!?।])\s+|\n+", said):
        if _EFFECT.search(s) and not _NOT.search(s):
            return s.strip()
    return None


__all__ = ["once", "promise", "without_repeats"]
