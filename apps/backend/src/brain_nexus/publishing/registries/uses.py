"""What a registered page, consent or source is used by right now (Mission 45), so that a person sees what a revocation stops."""

from __future__ import annotations

from collections import Counter

from sqlalchemy import Connection, text

from brain_nexus.publishing import destinations
from brain_nexus.publishing.conversions import current

ENDED = ("CANCELLED", "FAILED_TERMINAL", "DENIED")


def uses(conn: Connection, tenant: str, brand: str, registry: str, subjects: list[str]) -> dict[str, dict[str, int]]:
    """``{subject: {published, waiting, journeys, sources}}``. Practice pieces are not counted as published."""
    out = {s: {"published": 0, "waiting": 0, "journeys": 0, "sources": 0} for s in subjects}
    if registry not in ("destination", "consent", "callback_source") or not out:
        return {}
    journeys = [j["value"] for j in current(conn, tenant, brand, "journey").values()]
    if registry != "destination":
        named = Counter(j.get("consent" if registry == "consent" else "source") for j in journeys)
        for s in out:
            out[s]["journeys"] = named[s]
        return out
    pages: dict[str, Counter[str]] = {}

    def add(url: str, what: str) -> None:
        pages.setdefault(destinations.norm(url), Counter())[what] += 1

    for j in journeys:
        add(j["destination"], "journeys")
    for s in current(conn, tenant, brand, "callback_source").values():
        add(s["value"]["destination"], "sources")
    for state, synthetic, content in conn.execute(text(
            "SELECT state, synthetic, content FROM publication_jobs WHERE tenant_id=:t AND brand_id=:b AND NOT (state = ANY(:e))"),
            {"t": tenant, "b": brand, "e": list(ENDED)}):
        if state == "PUBLISHED" and synthetic:
            continue
        for url in destinations.links(content):
            add(url, "published" if state == "PUBLISHED" else "waiting")
    for s in out:
        out[s].update(pages.get(destinations.norm(s), {}))
    return out
