"""The guide of a brand for one language in one region (Mission 45, C032): how people are addressed, how numbers, units and dates
are written, which examples are known there, and what is avoided.

It is kept in the brand's settings (``language_guides``) and changed by the client's administrator like every other brand setting.
The writing step of a production run reads the guide of its language and of the regions of its property; the record of what a step
read names it. A translator sees it beside the lines to translate. A guide changes wording and examples only: facts, checks,
notices and approvals stay as they are, and nothing is translated by it.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import Connection, text

LANGUAGES = {"en": "English", "hi": "Hindi"}
PARTS = {"address": "how people are addressed", "numbers": "numbers, units and dates", "examples": "examples people know", "avoid": "avoid"}
MAX_GUIDES, MAX_PART, MAX_REGION = 20, 100, 60


def clean(value: Any) -> list[dict[str, str]]:
    """The guides as they are stored, or ``ValueError`` with a sentence for the person who typed them."""
    if not isinstance(value, list) or len(value) > MAX_GUIDES:
        raise ValueError(f"a brand has up to {MAX_GUIDES} language guides")
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for v in value:
        if not isinstance(v, dict) or set(v) - {"language", "region", *PARTS} or v.get("language") not in LANGUAGES:
            raise ValueError("each guide names one of the languages pieces are made in: " + ", ".join(LANGUAGES.values()))
        x = {k: " ".join(str(v.get(k) or "").split()) for k in ("region", *PARTS)}
        if len(x["region"]) > MAX_REGION or any(len(x[k]) > MAX_PART for k in PARTS):
            raise ValueError(f"a region has up to {MAX_REGION} characters, every other field up to {MAX_PART}")
        if any(c in s for s in x.values() for c in "<>{}"):
            raise ValueError("a guide has no characters such as < or {")
        if not any(x[k] for k in PARTS):
            raise ValueError("a guide says at least one thing")
        key = (v["language"], x["region"].casefold())
        if key in seen:
            raise ValueError(f"there are two guides for {name({'language': v['language'], **x})}")
        seen.add(key)
        out.append({"language": v["language"], **{k: s for k, s in x.items() if s}})
    return out


def name(g: dict[str, str]) -> str:
    return LANGUAGES[g["language"]] + (f" for {g['region']}" if g.get("region") else "")


def line(g: dict[str, str]) -> str:
    return f"{name(g)}: " + "; ".join(f"{label}: {g[k]}" for k, label in PARTS.items() if g.get(k))


def pick(guides: list[dict[str, str]], language: str | None, regions: list[str]) -> tuple[dict[str, str] | None, str | None]:
    """The guide for this language and these regions, else the one of the language without a region. When only guides of other
    regions exist, none is used and the reason says so: a guide is never taken for another place."""
    mine = [g for g in guides if g["language"] == (language or "en").split("-")[0].lower()]
    here = [g for want in regions for g in mine if g.get("region", "").casefold() == want.strip().casefold() and g.get("region")]
    if here:
        return here[0], None
    if (plain := next((g for g in mine if not g.get("region")), None)) is not None:
        return plain, None
    return None, "The language guides are for " + ", ".join(name(g) for g in mine) + ", and this place names none of these regions." if mine else None


def for_piece(conn: Connection, tenant: str, brand: str, language: str | None, *, property_id: str | None = None, run_id: str | None = None
              ) -> tuple[dict[str, str] | None, str | None]:
    guides = conn.execute(text("SELECT settings->'language_guides' FROM brands WHERE tenant_id = :t AND brand_id = :b"), {"t": tenant, "b": brand}).scalar()
    if not isinstance(guides, list) or not guides:
        return None, None
    regions = conn.execute(text(
        "SELECT regions FROM properties WHERE tenant_id = :t AND brand_id = :b AND property_id = coalesce(CAST(:p AS text), (SELECT property_id FROM"
        " brain_executions WHERE tenant_id = :t AND execution_id::text = :r))"), {"t": tenant, "b": brand, "p": property_id, "r": run_id}).scalar()
    return pick(guides, language, list(regions or []))


def version(g: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(g, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


__all__ = ["LANGUAGES", "PARTS", "clean", "for_piece", "line", "name", "pick", "version"]
