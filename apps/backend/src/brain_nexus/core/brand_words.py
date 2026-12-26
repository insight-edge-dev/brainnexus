"""The word list of a brand (Mission 45, T41): how a name or term is written, and which words the brand never uses.

It is kept in the brand's settings (``words``), changed by the client's administrator like every other brand setting, and read
by the compliance step of a production run before anything is made or bought: a word that the brand never uses stops the piece;
another way of writing a term is reported to the reviewer. Nothing is corrected silently: a person decides about the words.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from sqlalchemy import text

MAX_WORDS = 200
KEYS = {"word", "use", "instead", "note"}
# a word ends where neither a letter nor a vowel sign follows; Python's \w does not know the signs of Devanagari
_PART = r"[\w\u0900-\u0963\u0971-\u097F]"


def clean(value: Any) -> list[dict[str, str]]:
    """The list as it is stored, or ``ValueError`` with a sentence for the person who typed it."""
    if not isinstance(value, list) or len(value) > MAX_WORDS:
        raise ValueError(f"a word list has up to {MAX_WORDS} entries")
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for v in value:
        if not isinstance(v, dict) or set(v) - KEYS or v.get("use") not in ("write", "never"):
            raise ValueError("each entry has a word and says whether it is written like this or never used")
        x = {k: " ".join(unicodedata.normalize("NFC", str(v.get(k) or "")).split()) for k in ("word", "instead", "note")}
        if not 1 <= len(x["word"]) <= 80 or not re.search(_PART, x["word"]):
            raise ValueError("a word has 1 to 80 characters")
        if len(x["instead"]) > 80 or len(x["note"]) > 200:
            raise ValueError("the replacement has up to 80 characters, the note up to 200")
        if x["word"].casefold() in seen:
            raise ValueError(f"'{x['word']}' is in the list twice")
        seen.add(x["word"].casefold())
        out.append({"word": x["word"], "use": v["use"], **{k: x[k] for k in ("instead", "note") if x[k]}})
    return out


def look(said: str, words: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    """``never``: words of the text that the brand never uses. ``written``: terms that are written in another way (a
    word without capitals may stand at the start of a sentence, so only a name with capitals can be written wrongly)."""
    said, out = unicodedata.normalize("NFC", said), {"never": [], "written": []}
    for w in words:
        parts = r"\s+".join(re.escape(p) for p in w["word"].split(" "))
        found = [m.group(0) for m in re.finditer(f"(?<!{_PART}){parts}(?!{_PART})", said, re.IGNORECASE)]
        if w["use"] == "never" and found:
            out["never"].append({"word": w["word"], "found": found[0], "instead": w.get("instead", "")})
        elif w["use"] == "write" and w["word"] != w["word"].lower() and (other := [f for f in found if " ".join(f.split()) != w["word"]]):
            out["written"].append({"word": w["word"], "found": other[0]})
    return out


def of_brand(db: Any, tenant: str, brand: str) -> list[dict[str, str]]:
    with db.scoped(tenant, brand) as conn:
        got = conn.execute(text("SELECT settings->'words' FROM brands WHERE tenant_id=:t AND brand_id=:b"), {"t": tenant, "b": brand}).scalar()
    return got if isinstance(got, list) else []
