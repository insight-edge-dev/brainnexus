"""The stored reason of a piece in words for people (Mission 45): what stopped it and what a person does. The stored text with its
code stays in the record; pages show this one."""

from __future__ import annotations

import re
from typing import Any

from brain_nexus.core import stage_words

CLEAR = {  # what the code of a stage means, and what a person does
    "TOPIC_ALREADY_PLANNED": ("This topic is already in the brand's calendar, so nothing was made twice.", "start a piece with another topic"),
    "CATEGORY_NOT_ON_RECORD": ("No category is set for this brand, so nobody knows which rules count.",
                               "the platform allows a category for the client, then the client chooses the niche of the brand"),
    "CALENDAR_CONFLICT": ("The time is taken, or the topic is already planned on this channel.", "choose another time or topic, then ask for a new version"),
    "ILLEGAL_TRANSITION": ("The plan of this piece was not approved when the work on it began.", "approve the plan, then ask for a new version"),
    "REAL_PIECE_NOT_MADE": ("The real media could not be made when this version was produced, so its approval was withdrawn.",
                            "find the cause, then ask for a new version"),
    "MEDIA_MADE_LATER": ("The real media could not be made when this version was produced, so its approval was withdrawn. The files shown"
                         " here were made later; nobody has approved them.", "look at the files, then ask for a new version"),
}
#: what happened, for a code whose stored sentence says how things were at that moment; the next step comes from the state of the piece
HAPPENED = {"CLIENT_SUSPENDED": "The client was suspended, so the work on this piece stopped."}
WITHDRAWN = "APPROVAL_WITHDRAWN"  # the record of an approval that was withdrawn, with its own reason behind it
NEARLY_PLANNED = "TOPIC_NEARLY_PLANNED"
_LEAD = re.compile(r"^(?:HTTP \d{3} (?:\(expected \([\d, ]*\)\) )?)?([A-Z][A-Z0-9_]{3,60}): (.*)$", re.S)
_CHECKS = re.compile(r"^(copy|cover) checks failing: (.*)$", re.S)


def clear(reason: str, action: str | None) -> tuple[str, str | None]:
    """The stored reason of a stage in words for people. An unknown reason stays as it is, without its code."""
    m = _LEAD.match(reason)
    code, said = (m[1], m[2]) if m else ("", reason)
    if code == WITHDRAWN:
        inner = _LEAD.match(said)
        return ("The approval was withdrawn. " + (inner[2] if inner else said)[:300]).strip(), "ask for a new version"
    if code in CLEAR:
        return CLEAR[code]
    if code in HAPPENED:
        return HAPPENED[code], action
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


def _say(text: Any) -> Any:
    if not text:
        return text
    said = clear(text, None)[0]
    # a known reason has its sentence; everything else is the note of a step, which may hold codes and names of engines
    return said if said.casefold() not in text.casefold() else stage_words.words(text)


def stages_for_client(stages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The steps of a run as the people of the client read them. What the run itself wrote, with its codes, stays in the record
    and is for the people of the platform."""
    return [{**s, "reason": _say(s["reason"]),
             "error": {**e, "code": "", "message": _say(e["message"]), "recovery": _say(e["recovery"])} if (e := s.get("error")) else None}
            for s in stages]


def for_client(item: dict[str, Any]) -> dict[str, Any]:
    """A piece as the people of the client read it: its stored reasons are the plain ones, everywhere."""
    out = dict(item)
    for stored, said in (("status_reason", "reason_text"), ("selected_status_reason", "selected_reason_text"),
                         ("required_action", "next_step"), ("selected_required_action", "selected_next_step")):
        if stored in out:
            out[stored] = out[said]
    if "versions" in out:
        out["versions"] = [{**v, "status_reason": v["reason_text"]} for v in out["versions"]]
    return out


def lifecycle_for_client(view: dict[str, Any]) -> dict[str, Any]:
    """Where a piece is, as the people of the client read it. A note that is no stored reason stays as it is."""
    said, nxt = plain(view["status"], view["reason"], view["required_action"])
    return {**view, "reason": said, "required_action": nxt,
            "phases": [{**ph, "note": _say(ph["note"]) if ph["note"] and _LEAD.match(ph["note"]) else ph["note"]} for ph in view["phases"]]}


__all__ = ["CLEAR", "NEARLY_PLANNED", "clear", "for_client", "lifecycle_for_client", "plain", "stages_for_client"]
