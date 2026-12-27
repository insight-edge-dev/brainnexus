"""The stored reason of a piece in words for people (Mission 45): what stopped it and what a person does. The stored text with its
code stays in the record; pages show this one."""

from __future__ import annotations

import re

CLEAR = {  # what the code of a stage means, and what a person does
    "TOPIC_ALREADY_PLANNED": ("This topic is already in the brand's calendar, so nothing was made twice.", "start a piece with another topic"),
    "CATEGORY_NOT_ON_RECORD": ("No category is set for this brand, so nobody knows which rules count.",
                               "the platform allows a category for the client, then the client chooses the niche of the brand"),
    "CALENDAR_CONFLICT": ("The time is taken, or the topic is already planned on this channel.", "choose another time or topic, then ask for a new version"),
    "ILLEGAL_TRANSITION": ("The plan of this piece was not approved when the work on it began.", "approve the plan, then ask for a new version"),
}
NEARLY_PLANNED = "TOPIC_NEARLY_PLANNED"
_LEAD = re.compile(r"^(?:HTTP \d{3} (?:\(expected \([\d, ]*\)\) )?)?([A-Z][A-Z0-9_]{3,60}): (.*)$", re.S)
_CHECKS = re.compile(r"^(copy|cover) checks failing: (.*)$", re.S)


def clear(reason: str, action: str | None) -> tuple[str, str | None]:
    """The stored reason of a stage in words for people. An unknown reason stays as it is, without its code."""
    m = _LEAD.match(reason)
    code, said = (m[1], m[2]) if m else ("", reason)
    if code in CLEAR:
        return CLEAR[code]
    if code == NEARLY_PLANNED:  # it names the other piece
        return said, "use the piece that is planned already, or say what this one is for and make a new version"
    nxt = "find the cause, then ask for a new version" if action and "regenerate" in action else action
    claims = len(re.findall(r"\bclaim \S+ unsupported", said))
    if claims:
        return (f"{claims} statements in the text have no approved source." if claims > 1 else "A statement in the text has no approved source.",
                "add an approved source or change the words, then ask for a new version")
    if re.match(r"expectation failed: ", said, re.I):
        return "The run checked its own result, the check failed, and it stopped.", nxt
    c = _CHECKS.match(said)
    if c:
        found = ", ".join(x.replace("_", " ") for x in re.findall(r"'([^']+)'", c[2])) or "a fault"
        return f"The check of the {'words' if c[1] == 'copy' else 'title picture'} found: {found}.", nxt
    return said[:1].upper() + said[1:], nxt


def plain(status: str, reason: str, action: str | None) -> tuple[str, str | None]:
    """``clear`` for every state of a piece, not only for one on hold."""
    said, nxt = clear(reason, action)
    if status == "revision_required":
        return said, "ask for a new version"
    return said, "look at what stopped it and decide how it goes on" if nxt == "a human resolves the hold" else nxt


__all__ = ["CLEAR", "NEARLY_PLANNED", "clear", "plain"]
