"""Two figures of the work between the agents (Mission 45, A03; sandbox, pre-T00): did every finished step hand its result over,
and did anything leave the house twice. Counted from the rows the runs and the publisher write; nothing is estimated.

A step without a hand-over is one whose worker stopped between its result and the next agent. A post made twice is one more
receipt for the same piece in the same place: the same platform, account, destination and format. Trials are not counted.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import measure as ME

SOURCE, DAYS = "orchestration", 7
SETTLED = timedelta(minutes=5)  # a result of this moment may still be on its way to the next agent

STEPS = """SELECT count(*) AS n, count(*) FILTER (WHERE EXISTS (SELECT 1 FROM brain_execution_events h WHERE h.execution_id = s.execution_id
  AND h.kind = 'handoff' AND h.step_id = s.step_id AND h.seq > s.seq)) AS handed FROM brain_execution_events s
  WHERE s.tenant_id = :t AND s.kind = 'step' AND s.payload ? 'evidence' AND s.created_at > :f AND s.created_at < :u"""
POSTS = """SELECT count(*) AS n, count(DISTINCT (platform, account_id, coalesce(destination_ref, ''), format, asset_sha256)) AS places
  FROM publication_jobs WHERE tenant_id = :t AND NOT synthetic AND receipt IS NOT NULL AND updated_at > :f"""


def count(db: Any, tenant: str, now: datetime) -> dict[str, int]:
    a = {"t": tenant, "f": now - timedelta(days=DAYS), "u": now - SETTLED}
    with db.scoped(tenant) as conn:
        s = conn.execute(text(STEPS), a).one()
        p = conn.execute(text(POSTS), a).one()
    return {"steps": s.n, "handed": s.handed, "posts": p.n, "twice": p.n - p.places}


def check(db: Any, tenants: list[str], now: datetime | None = None) -> int:
    at, op = now or datetime.now(timezone.utc), operator_tenant()
    each = {t: count(db, t, at) for t in tenants}
    all_ = {k: sum(x[k] for x in each.values()) for k in ("steps", "handed", "posts", "twice")}
    found = []
    with db.scoped(op) as conn:
        if all_["steps"]:  # without a finished step there is no share; the last one becomes old by itself
            lost = all_["steps"] - all_["handed"]
            ME.store(conn, op, "handoffs_complete", "all", round(100 * all_["handed"] / all_["steps"], 1), "percent", "warning" if lost else "ok",
                     "events of the runs", at, text=f"{all_['handed']} of {all_['steps']} finished steps in {DAYS} days")
        ME.store(conn, op, "effects_twice", "all", float(all_["twice"]), "posts", "critical" if all_["twice"] else "ok", "receipts of the publisher",
                 at, text=f"of {all_['posts']} posts with a receipt in {DAYS} days")
        for t, x in each.items():
            if x["twice"]:
                found.append(AL.Finding(SOURCE, "orchestration.twice", f"twice:{t}", "critical", f"{x['twice']} post(s) of {t} went out twice",
                                        "The same piece has more than one receipt for the same place.", "Open the publication history, take the"
                                        " second one down and stop posting for this client until the cause is known.", f"/content/published?tenant={t}", "client", t))
        AL.settle(conn, op, SOURCE, found, how="no post with a second receipt in the last days")
    return len(found)


__all__ = ["DAYS", "check", "count"]
