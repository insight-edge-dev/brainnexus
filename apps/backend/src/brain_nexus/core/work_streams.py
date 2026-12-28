"""The twelve kinds of demand, from the found opportunity to what a published piece reached (Mission 45, contract K14; read only).

An opportunity got its kind when it was scored (``skills_research.traffic_stream``); nothing here guesses one. A piece belongs to the kind of the
newest opportunity of its brand with the same subject words (``topic_key``, the rule of the contract records). Visits and results are those of
``result_learning``: reported by a website, recorded by a person and practice stay apart. What no source supplied is ``None`` with the reason,
never zero. The subject of a brand and the role in charge of a format, two levels of the map, are read here too.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from sqlalchemy import Connection, text

NONE = "-"
STREAMS: dict[str, tuple[str, str]] = {
    "evergreen": ("Always asked", "questions that stay the same over the year"),
    "seasonal": ("Season", "what comes back with a season or stays for months"),
    "monthly_trends": ("Trend of the month", "talked about for some weeks"),
    "weekly_trends": ("Trend of the week", "talked about for some days"),
    "breaking_trends": ("News of the day", "current for a day or two"),
    "predictive": ("Known in advance", "a date or release that is announced"),
    "adjacent_audiences": ("Neighbouring readers", "people next to the usual readers"),
    "general_mass": ("For everybody", "subjects of wide interest"),
    "underserved_questions": ("Open questions", "asked, and answered badly or not at all"),
    "community_led": ("From the community", "started by the readers themselves"),
    "commercial_intent": ("Close to buying", "people who compare or want to buy"),
    "original_resources": ("Own material", "own figures, tools and guides"),
}
RUNS = 200  # the newest research runs of a client that are read
# the ability that makes a format; its owner in the registry is the role in charge
MAKES = {"shorts": "C051", "longform": "C052", "whatsapp": "C096", "static": "C083", "carousel": "C082", "article": "C065"}

_FOUND = text(
    "SELECT r.brand_id, o->>'topic' AS topic, o->>'stream' AS stream, o->>'expires_at' AS expires_at, o->>'synthetic' AS practice FROM (SELECT brand_id,"
    " created_at, execution_id, CASE WHEN jsonb_typeof(result->'opportunities') = 'array' THEN result->'opportunities' ELSE '[]'::jsonb END AS found FROM"
    " brain_executions WHERE tenant_id = :t AND spec_workflow_id = 'W03' AND (CAST(:b AS text) IS NULL OR brand_id = :b) AND (CAST(:s AS text[]) IS NULL OR"
    f" brand_id = ANY(:s)) ORDER BY created_at DESC, execution_id LIMIT {RUNS}) r CROSS JOIN LATERAL jsonb_array_elements(r.found) o ORDER BY r.created_at DESC, r.execution_id")


@lru_cache(maxsize=1)
def roles() -> dict[str, tuple[str, str]]:
    """Per format: the id and the name of the role in charge."""
    from brain_nexus.agents.central_brain.service import default_registry

    reg = default_registry()
    return {f: (o, reg.agents[o].name) for f, c in MAKES.items() for o in (reg.capabilities[c].owner_id,)}


def role_sql() -> str:
    """The role of a row of ``content_index``; NULL for a format nobody is registered for. Only ids of the registry stand in it."""
    return "CASE format " + " ".join(f"WHEN '{f}' THEN '{r}'" for f, (r, _n) in roles().items()) + " END"


def role_names() -> dict[str, str]:
    return dict(roles().values())


def _in_brand(conn: Connection, brand: str) -> None:
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": brand})


def subjects(conn: Connection, tenant: str, brands: Iterable[str]) -> dict[str, tuple[str, str]]:
    """The main subject each brand has chosen, as (node, name). A brand without one is left out."""
    before, out = conn.execute(text("SELECT coalesce(current_setting('app.brand_id', true), '')")).scalar(), {}
    for b in brands:
        _in_brand(conn, b)
        r = conn.execute(text("SELECT s.node_id::text, n.name FROM brand_niche_selections s JOIN taxonomy_nodes n ON n.node_id = s.node_id WHERE s.tenant_id = :t"
                              " AND s.brand_id = :b AND s.status = 'active' ORDER BY s.is_primary DESC, s.selected_at, s.node_id LIMIT 1"), {"t": tenant, "b": b}).first()
        if r is not None:
            out[b] = (r[0], r[1])
    _in_brand(conn, before or "")
    return out


def _empty() -> dict[str, Any]:
    return {"open": 0, "past": 0, "practice": 0, "pieces": 0, "published": 0, "figures": {}}


def count(conn: Connection, tenant: str, brand: str | None, only: list[str] | None = None) -> dict[str, dict[str, Any]]:
    """Counts per kind inside one client; ``only``: these brands. An opportunity found again in a later run is counted once."""
    from brain_nexus.memory.result_learning import _pieces
    from brain_nexus.publishing.calendar import topic_key

    out: dict[str, dict[str, Any]] = {k: _empty() for k in STREAMS}
    kind: dict[tuple[str, str], str] = {}
    now = datetime.now(timezone.utc)
    for r in conn.execute(_FOUND, {"t": tenant, "b": brand, "s": only}).mappings():
        if r["stream"] not in STREAMS or not r["topic"] or (at := (r["brand_id"], topic_key(r["topic"]))) in kind:
            continue
        kind[at] = r["stream"]
        try:
            over = datetime.fromisoformat((r["expires_at"] or "").replace("Z", "+00:00")) <= now
        except ValueError:
            over = True  # nobody knows until when it counts
        out[r["stream"]]["past" if over else "open"] += 1
        out[r["stream"]]["practice"] += r["practice"] != "false"
    if not kind:
        return out
    published: dict[str, bool] = {}
    for b, topic, status, n in conn.execute(text(
            "SELECT brand_id, topic, status, count(*) FROM content_index WHERE tenant_id = :t AND brand_id = ANY(:b) AND topic IS NOT NULL AND NOT archived"
            " GROUP BY 1, 2, 3"), {"t": tenant, "b": sorted({b for b, _ in kind})}):
        if (k := kind.get((b, topic_key(topic)))) is None:
            continue
        out[k]["pieces"] += n
        if status == "published":
            out[k]["published"] += n
            published[b] = True
    before = conn.execute(text("SELECT coalesce(current_setting('app.brand_id', true), '')")).scalar()
    for b in published:
        _in_brand(conn, b)
        for x in _pieces(conn, tenant, b):
            k = kind.get((b, topic_key(x["topic"]))) if x["topic"] else None
            if k is not None:
                f = out[k]["figures"].setdefault(x["how"], {"visits": 0, "results": 0})
                f["visits"] += x["visits"]
                f["results"] += x["results"]
    _in_brand(conn, before or "")
    return out


def add(to: dict[str, dict[str, Any]], more: dict[str, dict[str, Any]]) -> None:
    for k, m in more.items():
        o = to.setdefault(k, _empty())
        for key in ("open", "past", "practice", "pieces", "published"):
            o[key] += m[key]
        for how, f in m["figures"].items():
            g = o["figures"].setdefault(how, {"visits": 0, "results": 0})
            g["visits"] += f["visits"]
            g["results"] += f["results"]


def _why(c: dict[str, Any]) -> str | None:
    if c["figures"]:
        return None
    if not c["open"] + c["past"]:
        return "No research has found an opportunity of this kind."
    if not c["pieces"]:
        return "No piece was made from it yet."
    if not c["published"]:
        return "Nothing of it is published yet."
    return "No page has reported a visit that came from these pieces."


def shown(counts: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """All twelve, in their fixed order. ``figures`` is ``None`` where nobody reported any, with the reason in ``why``."""
    out = []
    for k, (label, meaning) in STREAMS.items():
        c = counts.get(k) or _empty()
        out.append({"key": k, "label": label, "meaning": meaning, "found": c["open"] + c["past"], "open": c["open"], "practice": c["practice"],
                    "pieces": c["pieces"], "published": c["published"], "why": _why(c),
                    "figures": [{"how": h, **c["figures"][h]} for h in ("reported", "by_hand", "practice") if h in c["figures"]] or None})
    return out


__all__ = ["MAKES", "NONE", "STREAMS", "add", "count", "role_names", "role_sql", "roles", "shown", "subjects"]
