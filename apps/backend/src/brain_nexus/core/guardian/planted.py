"""Orders to a program hidden in what was collected or fed in (Mission 45, T070; sandbox, pre-T00).

The place that stores such a text already holds it back: it is never searched, never put into a request and never followed. This
check tells a person about it, one alert per source or entry of the client it belongs to, so that somebody decides about the
source. An alert carries the name and the number of texts, never their words. It ends when the source is stopped, when nothing
of the last 14 days is left, or when a person decided about the entry. Synthetic texts of the demonstration are left out.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.guardian import alerts as AL

SOURCE = "planted_order"
DAYS = 14
REASONS = ("instruction-like text", "reads like an instruction")  # as the knowledge base stores them
ACTION = "Look at the source. If you do not trust it, stop it. Open an incident if somebody did this on purpose."


def check(db: Any, tenant: str, brands: list[str], now: datetime | None = None) -> int:
    since = (now or datetime.now(timezone.utc)) - timedelta(days=DAYS)
    found: list[AL.Finding] = []

    def add(key: str, name: str, n: int, last: datetime, page: str, brand: str | None = None) -> None:
        found.append(AL.Finding(
            SOURCE, "planted.held", f"planted:{key}", "warning", f"Hidden orders in “{name[:120]}”",
            f"{n} text(s) try to give orders to the application. They are held back and used nowhere. Newest: {last:%d %b %H:%M} UTC.",
            ACTION, page, "source", key, brand, level=f"{last:%Y-%m-%d}"))  # texts of a later day are a new notice

    for b in brands:
        with db.scoped(tenant, b) as conn:
            for key, name, n, last in conn.execute(text(
                    "SELECT coalesce(s.source_id::text, 'by-hand:' || CAST(:b AS text)), coalesce(s.name, 'entered by hand'), count(*), max(i.collected_at)"
                    " FROM research_items i LEFT JOIN research_sources s ON s.source_id = i.source_id WHERE i.tenant_id=:t AND i.brand_id=:b"
                    " AND i.trust='quarantined' AND i.extracted_data->>'quarantine_reason' = 'instruction_like_text' AND NOT i.synthetic"
                    " AND i.collected_at > :s AND coalesce(s.status, 'active') NOT IN ('revoked', 'paused') GROUP BY 1, 2 ORDER BY 1"),
                    {"t": tenant, "b": b, "s": since}):
                add(key, name, n, last, "/intelligence", b)
    shared = tenant == operator_tenant()
    with db.scoped(tenant) as conn:
        for key, name, entry, n, last in conn.execute(text(
                "SELECT coalesce(e.entry_id::text, i.source_id::text, 'by-hand'), coalesce(e.title, i.source_label), e.entry_id IS NOT NULL, count(*),"
                f" max(i.created_at) FROM {'shared_knowledge_items' if shared else 'client_intelligence_items'} i LEFT JOIN"
                " knowledge_entries e ON e.entry_id = i.entry_id WHERE i.tenant_id=:t AND i.status='quarantined' AND i.quarantine_reason"
                " = ANY(:w) AND NOT i.synthetic AND (i.entry_id IS NOT NULL OR i.created_at > :s) AND i.review_state='unreviewed'"
                " GROUP BY 1, 2, 3 ORDER BY 1"), {"t": tenant, "w": list(REASONS), "s": since}):
            add(key, name, n, last, f"/{'platform' if shared else 'intelligence'}/{'library' if entry else 'sources'}")
        AL.settle(conn, tenant, SOURCE, found, how="the source was stopped, a person decided, or nothing new for 14 days")
    return len(found)


__all__ = ["DAYS", "REASONS", "SOURCE", "check"]
