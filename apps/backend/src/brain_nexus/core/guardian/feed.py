"""Knowledge that was fed in and never arrived (Mission 45, T28; sandbox, pre-T00): an import nobody works on, which happens when
the worker stands still, and one that failed for good. Read from the stored jobs of one client; other clients are not touched."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core.guardian import alerts as AL

SOURCE = "knowledge_feed"
STILL = timedelta(minutes=30)  # a job is taken within seconds, and its lease ends after a few minutes
DAYS = 7


def check(db: Any, tenant: str, now: datetime | None = None) -> int:
    at = now or datetime.now(timezone.utc)
    page = "/intelligence/feed"
    with db.scoped(tenant) as conn:
        still, since = conn.execute(text(
            "SELECT count(*), min(updated_at) FROM knowledge_feed_jobs WHERE tenant_id=:t AND finished_at IS NULL AND updated_at < :s AND"
            " (lease_until IS NULL OR lease_until < :s) AND (next_try_at IS NULL OR next_try_at < :s)"), {"t": tenant, "s": at - STILL}).one()
        # the newest job of an entry counts: one that was tried again and arrived is no trouble
        failed = [r[0] for r in conn.execute(text(
            "SELECT e.title FROM (SELECT DISTINCT ON (entry_id) entry_id, stage, finished_at FROM knowledge_feed_jobs WHERE tenant_id=:t"
            " ORDER BY entry_id, created_at DESC) j JOIN knowledge_entries e ON e.entry_id = j.entry_id AND e.tenant_id=:t WHERE"
            " e.status NOT IN ('archived', 'deleted') AND j.stage='failed' AND j.finished_at > :s ORDER BY j.finished_at DESC"), {"t": tenant, "s": at - timedelta(days=DAYS)})]
        found = []
        if still:
            found.append(AL.Finding(SOURCE, "feed.still", "feed:still", "critical", f"{still} import(s) of knowledge do not move",
                                    f"The oldest has waited since {since:%d %b %H:%M} UTC. Nothing is lost.",
                                    "Look whether the core worker runs.", page))
        if failed:
            found.append(AL.Finding(SOURCE, "feed.failed", "feed:failed", "warning", f"{len(failed)} import(s) of knowledge failed",
                                    f"Newest: {failed[0][:160]}. This knowledge is not used until it is added again.",
                                    "Open the import, read why, and try it again.", page))
        AL.settle(conn, tenant, SOURCE, found)
    return len(found)


__all__ = ["DAYS", "SOURCE", "STILL", "check"]
