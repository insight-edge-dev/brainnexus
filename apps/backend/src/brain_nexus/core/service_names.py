"""Mission 45: which services stand behind the platform is not told to a client.

The answers of a client's pages say what a service does, not who runs it. This file holds the words for the sentences the server writes itself:
every refusal passes through ``refusal`` (``app.py``). Content that people wrote is never changed here: a brand may well write about one of them.
Short machine words (an error code, the id a page sends back when somebody chooses a voice) stay as they are; the pages show words of their own.
"""

from __future__ import annotations

import re
from typing import Any

from brain_nexus.core.clients import operator_tenant

NAMES = re.compile(r"hey[ _-]?gen|eleven[ _-]?labs|open[ _-]?ai\b|cloudinary|hyper[ _-]?frames", re.I)
_WORDS: tuple[tuple[re.Pattern[str], str], ...] = tuple((re.compile(a), b) for a, b in (
    (r"\bBN_\w*|\b[A-Z]+_(?:API|MODEL|VOICE|WEBHOOK|CLOUD)_[A-Z_]+\b", "a setting of the platform"), (r"(?i)\bhey ?gen\b", "presenter service"),
    (r"(?i)\beleven ?labs\b", "voice service"), (r"(?i)\bopenai\b", "text and picture service"), (r"(?i)\bcloudinary\b", "media storage"),
    (r"(?i)\bhyper ?frames\b", "graphics service")))


def plain(said: str) -> str:
    """A sentence of the server with what a service does in place of its name."""
    if not NAMES.search(said):
        return said
    out = said
    for name, words in _WORDS:
        out = name.sub(words, out)
    out = re.sub(r"\b([Aa])n (?=(?:presenter|voice|text and picture|graphics) service\b|media storage\b)", r"\1 ", out)
    return out[:1].upper() + out[1:] if said[:1].isupper() else out


def refusal(tenant: str | None, message: str, details: Any = None) -> tuple[str, Any]:
    """What a refusal says to this person. The platform's own people read it as it is; a sentence for nobody known names no service either."""
    if tenant == operator_tenant():
        return message, details

    def of(x: Any) -> Any:
        if isinstance(x, dict):
            return {k: of(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [of(v) for v in x]
        return plain(x) if isinstance(x, str) and " " in x else x

    return plain(message), of(details)


__all__ = ["NAMES", "plain", "refusal"]
