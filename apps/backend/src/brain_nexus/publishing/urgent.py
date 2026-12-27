"""The short way for an urgent update (Mission 45, C097, PROPOSED): ahead of the others, with a last hour, and with every check kept.

Urgent is a piece that reports approved news (``signal_piece``, role A06), until the end that was approved with the news. Nobody marks a
piece as urgent by hand, so the word keeps its meaning. What it changes is only the order:

* it stands first among the approvals that wait, the one that ends soonest at the top;
* on its channel an ordinary post waits for it, when it is approved and could go now or within the shortest gap (``first``). That lasts at
  most two hours, so an urgent post that nobody sends does not close the channel;
* it cannot be planned for a time after its last hour. What ran out is refused by the passport of the piece.

The passport, the approval of another person, the official rules of the platform, a place that is off, the quiet hours, the day limit and
the shortest gap hold for it as for every other post.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from sqlalchemy import Connection, text

FIRST = "URGENT_POST_FIRST"
AFTER = "AFTER_LAST_HOUR"
WAITS = timedelta(hours=2)
# the runs that report approved news (few), with their own approval, and the approvals of the versions made from them for one platform
_RUNS = ("WITH e AS MATERIALIZED (SELECT execution_id, brand_id, result->'state'->>'approval_id' AS own, objective->'from_signal'->>'expires_at' AS until"
         " FROM brain_executions WHERE tenant_id=:t AND objective->'from_signal'->>'make'='update' AND objective->>'kind'='production_run_b9c' AND NOT"
         " (objective ? 'test')) SELECT a.approval_id, e.until FROM e JOIN approvals a ON a.tenant_id=:t AND a.brand_id=e.brand_id AND"
         " (a.approval_id::text=e.own OR a.subject_ref IN (SELECT 'native:' || n.native_id || ':' || n.revision FROM native_versions n WHERE"
         " n.tenant_id=:t AND n.source_run_id=e.execution_id)) WHERE a.approval_id::text = ANY(:a)")


def _at(z: str) -> datetime:
    return datetime.fromisoformat(z.replace("Z", "+00:00"))


def until(conn: Connection, tenant: str, approvals: Iterable[Any]) -> dict[str, str]:
    """``{approval: last hour}`` of the approvals that belong to an urgent piece, also when that hour is over."""
    ids = [str(a) for a in approvals if a]
    if not ids:
        return {}
    return {str(r["approval_id"]): r["until"] for r in conn.execute(text(_RUNS), {"t": tenant, "a": ids}).mappings() if r["until"]}


def ahead(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Open approvals that are still in their time (``urgent_until``) come first, the one that ends soonest at the top."""
    now = datetime.now(timezone.utc)
    top = [i for i in items if i["decision"] == "PENDING" and i["urgent_until"] and _at(i["urgent_until"]) > now]
    return [*sorted(top, key=lambda i: i["urgent_until"]), *[i for i in items if i not in top]] if top else items


def too_late(conn: Connection, tenant: str, approval: Any, at: datetime | None) -> str | None:
    """A sentence when a time is planned after the last hour of the piece."""
    end = until(conn, tenant, [approval]).get(str(approval)) if at is not None and approval else None
    if end is None or at is None or at <= _at(end):
        return None
    t = _at(end).astimezone(timezone.utc)
    return f"The news of this post is true until {t.day} {t:%B %Y, %H:%M} UTC. Choose an earlier time."


def first(conn: Connection, tenant: str, account: str, approval: Any, practice: bool, gap: int, held: Iterable[str]) -> bool:
    """An approved urgent post of this account goes before this one. ``held``: the reasons for which a post only waits for its time. A job
    becomes real only with its work order, so for a real post those count that people approved for publication."""
    if approval and (own := until(conn, tenant, [approval]).get(str(approval))) and _at(own) > datetime.now(timezone.utc):
        return False
    ids = conn.execute(text(
        "SELECT j.approval_id::text FROM publication_jobs j JOIN approvals a ON a.tenant_id=j.tenant_id AND a.approval_id=j.approval_id AND a.decision='GO'"
        " AND (a.expires_at IS NULL OR a.expires_at > now()) WHERE j.tenant_id=:t AND j.account_id=:a AND (CASE WHEN :p THEN j.synthetic ELSE a.approver_kind='HUMAN_PUBLICATION' END) AND (CAST(:ap AS text) IS NULL OR j.approval_id::text <> :ap)"
        " AND (j.state IN ('PENDING','FAILED_RETRYABLE') OR j.state='HELD' AND j.last_code = ANY(:h))"
        " AND coalesce(j.not_before, j.created_at) BETWEEN now() - CAST(:w AS interval) AND now() + make_interval(mins => :g)"),
        {"t": tenant, "a": account, "p": practice, "ap": str(approval) if approval else None, "h": list(held), "w": WAITS, "g": gap}).scalars().all()
    now = datetime.now(timezone.utc)
    return any(_at(x) > now for x in until(conn, tenant, ids).values())


__all__ = ["AFTER", "FIRST", "WAITS", "ahead", "first", "too_late", "until"]
