"""The language of one run: English or Hindi (Mission 44, operator OP-11; beyond RC4; sandbox, pre-T00).

Nothing here translates. A Hindi piece is made from Hindi words a person wrote or approved: the requested topic, the
brand's approved Hindi knowledge and the few Hindi labels the creative engine already has. A sentence that exists in
English only is left out of a Hindi piece, never returned in English instead, except the approved finance disclaimer and
the synthetic-draft notice: a legal or labelling text is never dropped, and they have no approved Hindi version yet.

``LANGUAGE`` holds the language while a step of that run executes. It is None for work that asked for no language, which
behaves exactly as before. The Hindi word lists below are SANDBOX RULES pending the compliance owner.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from contextvars import ContextVar
from typing import Any

LANGUAGES = ("en", "hi")
LANGUAGE: ContextVar[str | None] = ContextVar("bn_run_language", default=None)
_DEVA, _LATIN = re.compile(r"[\u0900-\u097F]"), re.compile(r"[A-Za-z]")
HI_MIN, EN_MAX = 0.6, 0.2  # share of Devanagari letters a Hindi text needs / an English text may have (as in Lane C)
FINANCIAL_HI = ("निवेश", "शेयर", "म्यूचुअल फंड", "एसआईपी", "ट्रेडिंग", "फॉरेक्स", "विदेशी मुद्रा", "क्रिप्टो", "बिटकॉइन",
                "रिटर्न", "पोर्टफोलियो", "डिविडेंड", "बॉन्ड", "स्टॉक")
PROHIBITED_HI = ("गारंटी", "पक्का मुनाफ", "पक्का रिटर्न", "पक्का फायद", "निश्चित रिटर्न", "निश्चित मुनाफ", "जोखिम मुक्त",
                 "जोखिम-मुक्त", "बिना जोखिम", "पैसा दोगुना", "पैसे दोगुने", "अभी खरीदें", "तुरंत खरीदें", "अभी निवेश करें",
                 "जल्दी अमीर", "टिप्स के लिए")


def share(text: str) -> float:
    d, a = len(_DEVA.findall(text)), len(_LATIN.findall(text))
    return d / (d + a) if d + a else 0.0


def matches(text: str, language: str | None) -> bool:
    """Is this text written in the language? A text without letters fits both; borrowed names are allowed in Hindi."""
    if language is None or not (_DEVA.search(text) or _LATIN.search(text)):
        return True
    return share(text) >= HI_MIN if language == "hi" else share(text) <= EN_MAX


def of_tag(tag: str | None) -> str | None:
    """The supported language of a language tag; ``ValueError`` for one that cannot be produced (also Hindi in Latin
    letters: the output is Devanagari)."""
    if not tag:
        return None
    base, _, rest = tag.partition("-")
    if base.lower() not in LANGUAGES or (base.lower() == "hi" and rest.lower() == "latn"):
        raise ValueError(f"content in {tag!r} cannot be produced; available: English (en) and Hindi in Devanagari (hi)")
    return base.lower()


def hindi() -> bool:
    return LANGUAGE.get() == "hi"


def line(english: str, hindi_text: str = "") -> str:
    """The English line, or in a Hindi run the Hindi words given ("" = there are none: leave the line out)."""
    return hindi_text if hindi() else english


def label(key: str) -> str:
    """A Hindi label the creative engine already has, else ""."""
    try:
        from brain_nexus.media.creative.language import LABELS
    except ImportError:
        return ""
    return str(LABELS.get("hi", {}).get(key) or "")


def closing(topic: str) -> str:
    return label("save") or topic


def parameters() -> dict[str, Any]:
    """For a model task: the language to answer in (nothing for a run without one: unchanged requests)."""
    lang = LANGUAGE.get()
    return {"language": lang} if lang else {}


def financial_hi(text: str) -> bool:
    return any(w in text for w in FINANCIAL_HI)


def prohibited_hi(text: str) -> list[str]:
    return [w for w in PROHIBITED_HI if w in text]


def keep(rows: Iterable[dict[str, Any]], language: str | None, key: str = "content") -> list[dict[str, Any]]:
    """The knowledge items written in the run's language."""
    return [r for r in rows if matches(str(r.get(key) or ""), language)]


def problems(sentences: Iterable[dict[str, Any]], language: str | None) -> list[str]:
    """The run's own sentences that are not in the requested language (fixed legal and labelling texts apart)."""
    if language is None:
        return []
    bad = []
    for s in sentences:
        support = [str(x) for x in s.get("support") or []]
        if any(x.startswith("policy.") or x == "template:disclosure" for x in support):
            continue
        text = str(s.get("text") or "")
        if not matches(text, language) and not (language == "hi" and share(text) >= 0.3):  # a name-heavy sentence
            bad.append(text)
    return bad


def subtitle_text(raw: str) -> str:
    """The spoken words of an SRT or VTT file."""
    return "\n".join(x for x in raw.splitlines() if x.strip() and "-->" not in x and not x.strip().isdigit()
                     and not x.startswith(("WEBVTT", "NOTE", "STYLE", "Kind:", "Language:")))


__all__ = ["LANGUAGE", "LANGUAGES", "closing", "financial_hi", "hindi", "keep", "label", "line", "matches", "of_tag", "parameters",
           "problems", "prohibited_hi", "share", "subtitle_text"]
