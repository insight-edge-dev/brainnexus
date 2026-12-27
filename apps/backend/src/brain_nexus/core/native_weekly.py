"""The highlights of a week for a channel (Mission 45, C099; limits PROPOSED): one short text that leads to what was published.

It is a native version of one of the pieces of that week, so it has revisions, its own approval and its own passport like every
other version. Nothing is written new: an entry is the title of a piece and its public address, and a few approved pages with
what they are for. What is not public now, is being corrected or was withdrawn is left out; so is what another overview of this
brand already had. An overview is good for a week; after that, or when one of its links ends, it says so and cannot go out.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.contracts import format_utc

FORMAT = "weekly"
DAYS, LEAST, MOST, PAGES, LOOKED_AT = 7, 2, 7, 3, 60
NEEDS = f"An overview needs at least {LEAST} pieces that became public in the last {DAYS} days in this language and were in no other overview, this piece among them."
HEAD = {"en": ("Highlights of the week", "Useful pages"), "hi": ("इस सप्ताह की मुख्य बातें", "उपयोगी पृष्ठ")}


def _pieces(conn: Connection, tenant: str, brand: str) -> dict[str, dict[str, Any]]:
    """The pieces behind the newest real publications: ``{content_id: {title, language, seen: [ids with an approval of their own]}}``."""
    from brain_nexus.core.content_passport import content_id_of

    out: dict[str, dict[str, Any]] = {}
    for r in conn.execute(text(
            "WITH j AS (SELECT approval_id, max(updated_at) AS at FROM publication_jobs WHERE tenant_id = :t AND brand_id = :b AND state = 'PUBLISHED'"
            " AND NOT synthetic AND approval_id IS NOT NULL GROUP BY 1 ORDER BY 2 DESC LIMIT :n), a AS (SELECT j.at, a.approval_id,"
            " a.subject_ref, (SELECT n.source_run_id FROM native_versions n WHERE n.tenant_id = :t AND a.subject_ref ="
            " 'native:' || n.native_id || ':' || n.revision AND n.format <> 'weekly') AS made_from FROM j JOIN approvals a ON a.tenant_id = :t AND a.approval_id = j.approval_id)"
            " SELECT a.subject_ref, a.made_from IS NOT NULL AS native, e.execution_id, e.idempotency_key, coalesce(e.result->'state'->'script'->>'language', e.objective->>'language',"
            " 'en') AS language, coalesce(e.result->'state'->>'title', e.objective->>'topic', '') AS title FROM a JOIN brain_executions e ON e.tenant_id = :t"
            " AND e.brand_id = :b AND e.objective->>'kind' = 'production_run_b9c' AND NOT (e.objective ? 'test') AND (e.execution_id = a.made_from OR"
            " a.made_from IS NULL AND e.result->'state'->>'approval_id' = a.approval_id::text) ORDER BY a.at DESC, e.created_at DESC"),
            {"t": tenant, "b": brand, "n": LOOKED_AT}).mappings():
        cid = content_id_of(conn, tenant, dict(r))
        x = out.setdefault(cid, {"content_id": cid, "title": r["title"], "language": r["language"], "seen": [cid]})
        own = f"nv-{r['subject_ref'].split(':')[1]}" if r["native"] else cid
        if own not in x["seen"]:
            x["seen"].append(own)
    return out


def _had(conn: Connection, tenant: str, brand: str, but: str) -> set[str]:
    """What the other overviews of this brand already lead to."""
    return {str(i["content_id"]) for r in conn.execute(text(
        "SELECT DISTINCT ON (native_id) body, withdrawn, content_id FROM native_versions WHERE tenant_id = :t AND brand_id = :b AND format = :f"
        " ORDER BY native_id, revision DESC"), {"t": tenant, "b": brand, "f": FORMAT}).mappings()
        if not r["withdrawn"] and r["content_id"] != but for i in ((r["body"] or {}).get("week") or {}).get("items") or []}


def collect(conn: Connection, tenant: str, brand: str, content_id: str, language: str, property_id: str | None = None,
            now: datetime | None = None) -> dict[str, Any] | None:
    """``{from, to, items, pages}`` as it is now, or ``None``: there is not enough for an overview. A page is taken only when a post of this
    property may link to it."""
    from brain_nexus.core import corrections, related_content
    from brain_nexus.publishing import destinations

    to = now or datetime.now(timezone.utc)
    start, had, items = to - timedelta(days=DAYS), _had(conn, tenant, brand, content_id), []
    for x in _pieces(conn, tenant, brand).values():
        if x["content_id"] in had or x["language"] != language or not x["title"].strip():
            continue
        places = [p for i in x["seen"] for p in related_content.public_places(conn, tenant, brand, i) if p["url"]]
        first = min(places, key=lambda p: p["published_at"], default=None)
        if first is None or not start <= first["published_at"] <= to or any(corrections.open_for(conn, tenant, brand, i) for i in x["seen"]):
            continue
        if any(first["url"] == i["url"] or x["title"].strip().casefold() == i["title"].casefold() for i in items):
            continue
        items.append({"content_id": x["content_id"], "title": x["title"].strip(), "url": first["url"], "public_at": format_utc(first["published_at"])})
    items.sort(key=lambda i: i["public_at"], reverse=True)
    mine = [i for i in items if i["content_id"] == content_id]
    if not mine or len(items) < LEAST:
        return None
    items = sorted([*mine, *[i for i in items if i not in mine][:MOST - 1]], key=lambda i: i["public_at"], reverse=True)
    pages = [{"url": p["url"], "purpose": p["purpose"]} for _, p in sorted(destinations.active(conn, tenant, brand).items())
             if p["purpose"] and not p["regulated"] and (not p["platforms"] or "whatsapp" in p["platforms"])
             and (not p["languages"] or language in p["languages"])]
    no = set(destinations.unregistered(conn, tenant, brand, [p["url"] for p in pages], property_id))
    pages = [p for p in pages if p["url"] not in no][:PAGES]
    return {"from": format_utc(start), "to": format_utc(to), "items": items, "pages": pages}


def words(week: dict[str, Any], src: dict[str, Any], footer: str | None, bold: bool) -> str:
    head, more = HEAD.get(src["language"], HEAD["en"])
    rows = [f"*{head}*" if bold else head, *[f"• {i['title']}\n{i['url']}" for i in week["items"]]]
    if week["pages"]:
        rows += [more, *[f"• {p['purpose']}\n{p['url']}" for p in week["pages"]]]
    return "\n\n".join(x for x in (*rows, footer, src["notice"], src["ai"]) if x)


def ended(conn: Connection, tenant: str, brand: str, property_id: str | None, week: dict[str, Any], said: str,
          now: datetime | None = None) -> list[str]:
    """Why this overview cannot go out now, one sentence each. Only links that still stand in the text are asked about."""
    from brain_nexus.core import corrections, related_content
    from brain_nexus.publishing import destinations

    out = []
    if (now or datetime.now(timezone.utc)) - datetime.fromisoformat(week["to"].replace("Z", "+00:00")) > timedelta(days=DAYS):
        out.append("This overview is older than a week. Make it again.")
    here = {destinations.norm(u): u for u in destinations.links(said)}
    known = _pieces(conn, tenant, brand)
    for i in week["items"]:
        if destinations.norm(i["url"]) not in here:
            continue
        seen = (known.get(i["content_id"]) or {"seen": [i["content_id"]]})["seen"]
        if i["url"] not in [p["url"] for x in seen for p in related_content.public_places(conn, tenant, brand, x)]:
            out.append(f"“{i['title'][:80]}” is not public any more. Make the overview again.")
        elif any(corrections.open_for(conn, tenant, brand, x) for x in seen):
            out.append(f"“{i['title'][:80]}” is being corrected.")
    if no := destinations.unregistered(conn, tenant, brand, list(here.values()), property_id):
        out.append("A post links only to registered pages. Register and approve first: " + ", ".join(u[:120] for u in no[:MOST]) + ".")
    return out


__all__ = ["DAYS", "FORMAT", "LEAST", "MOST", "NEEDS", "PAGES", "collect", "ended", "words"]
