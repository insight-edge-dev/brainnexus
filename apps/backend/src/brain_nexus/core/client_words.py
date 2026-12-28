"""Mission 45: a stored record of the server as the people of a client read it: what a service does in place of its name, no model, and a
plain sentence where a picture, a voice or a scene could not be made. The record itself is never changed, and the platform's people read it as it is.

A record of a run also holds what people wrote (a title, a script, a brief). So only three things are touched: ids of a machine, which are one
lower-case word; the fields in which the server says why something stopped; and the sentence about missing media, which only the server writes.
"""

from __future__ import annotations

import re
from typing import Any

from brain_nexus.core.service_names import plain, stored_by, stored_label

MODEL = "a model of the platform"
_MODEL = re.compile(r"(?<![\w.-])(?:gpt-|chatgpt-|dall-e-|eleven_|heygen-|text-embedding-)[\w.-]*\w")
_ID = re.compile(r"(?<![A-Za-z])(?:heygen|elevenlabs|openai|cloudinary|hyperframes)(?:_[a-z_]+)?(?![A-Za-z]|\.(?:com|io|ai|net)\b)")
_WORD = re.compile(r"(?!https?:|.*\.(?:com|io|ai|net)\b)[a-z0-9_.:/-]+")
_SAID = frozenset({"reason", "message", "recovery", "problem", "error_detail", "metric_id", "refusals", "holds", "warnings", "payload"})  # written by the server
_THINGS = {"artwork": "picture", "narration": "voice recording", "presenter": "presenter clip", "b_roll": "video scene", "motion": "moving graphic",
           "script": "script"}
_PART = r"([A-Za-z_]+)(?: [\w.:-]+)? \((?:no provider|[a-z0-9_.-]+)\): (?:FAILED|UNCERTAIN|RENDERING|NOT_SENT|DROPPED|MISSING|INCOMPLETE|SYNTHETIC)\b"
_MISSING = re.compile(rf"(?:[A-Z][A-Z_]{{3,}}: )*(?<![\w-]){_PART}.*", re.S)
_ONE = re.compile(_PART + r"( PAID_BUT_NOT_STORED)?")
_PAID = re.compile(r"PAID_BUT_NOT_STORED: .*", re.S)


def not_made(said: str) -> str:
    """The server's list of missing media, with its codes, as one sentence. Any other text stays as it is."""
    m = _MISSING.search(said)
    if m is None:
        return _PAID.sub("It was ordered, but its file could not be stored.", said) if "PAID_BUT_NOT_STORED: " in said else said
    found = _ONE.findall(m[0])
    things = [f"a {x}" for x in sorted({_THINGS.get(name.lower(), "media file") for name, _ in found})]
    what, one = " and ".join(filter(None, [", ".join(things[:-1]), things[-1]])), len(things) == 1
    how = (("was" if one else "were") + " ordered, but could not be stored") if all(paid for _, paid in found) else "is missing" if one else "are missing"
    return f"{said[:m.start()]}{what[:1].upper()}{what[1:]} for this version {how}, so it was not finished. Nothing was put in its place."


def sentence(said: str) -> str:
    """A sentence of the server for the people of a client. A company that is written with capitals may be the subject of the piece: it stays."""
    return _MODEL.sub(MODEL, _ID.sub(lambda m: plain(m[0]), not_made(said)))


def _chosen(x: Any) -> Any:
    """Why an engine was chosen: the server's own words, always about the services."""
    return [plain(sentence(v)) if isinstance(v, str) else record(v) for v in x] if isinstance(x, (list, tuple)) else record(x, True)


def record(x: Any, said: bool = False) -> Any:
    """A stored run or job, all the way down."""
    if isinstance(x, dict):
        return {plain(k) if isinstance(k, str) and _WORD.fullmatch(k) else k: _chosen(v) if k == "reasons" else record(v, k in _SAID) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [record(v, said) for v in x]
    if not isinstance(x, str):
        return x
    if _WORD.fullmatch(x):
        return plain(_MODEL.sub(MODEL, x))
    return sentence(x) if said else not_made(x)


def asset(rec: dict[str, Any]) -> dict[str, Any]:
    """A stored file: neither its origin nor the label the server gave it names the service, its model or the number of the order."""
    was = rec["provenance"]
    return {**rec, "label": stored_label(rec["label"]),
            "provenance": {**was, "provider_id": plain(was["provider_id"]) if was["provider_id"] else None, "recorded_by": stored_by(was["recorded_by"])}}


# What a client may choose from, by the word it reads; the server knows which engine such a word means. The page has a label for each.
CHOICES = {"openai": "text and picture service", "elevenlabs": "voice service", "heygen": "presenter service", "hyperframes": "graphics service",
           "openai_text": "script service", "openai_image": "picture service", "elevenlabs_image": "second picture service",
           "elevenlabs_clip": "generated scenes, second service"}


def choice(key: str | None) -> str | None:
    """The word for an option of the settings page; a person or a voice keeps its id."""
    return CHOICES.get(key, re.sub(r"^eleven_", "voice_model_", key)) if key else key


def choice_meant(given: str | None) -> str | None:
    """The option such a word means. The key itself is taken as well."""
    return next((k for k, v in CHOICES.items() if v == given), re.sub(r"^voice_model_", "eleven_", given)) if given else given


__all__ = ["CHOICES", "MODEL", "asset", "choice", "choice_meant", "not_made", "record", "sentence"]
