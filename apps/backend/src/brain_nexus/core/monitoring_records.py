"""What the monitoring run (W33) looks at, read from the stored records of one brand (Mission 45; sandbox, pre-T00).
Nobody types these facts: the open alerts and incidents, stops, work on hold, connections and links, the pieces of this month
and what people decided in the last days.

Nothing is guessed. While the checks do not run, a clear picture counts as not known; a brand without a connection or an
approved link has no good state for it. All states are private: the run shows them and never their numbers. Reads only.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import content_index, engine_change, work_alerts, work_control
from brain_nexus.core.guardian import connections
from brain_nexus.core.guardian.checks import Checks
from brain_nexus.core.guardian.destinations import MAX_AGE, last_checks
from brain_nexus.core.work_holds import WHY
from brain_nexus.core.work_map import WorkMap

DAYS = 7
DECISIONS = 50


def _state(name: str, value: int | None, bad: str = "RED") -> dict[str, Any]:
    return {"metric_id": name, "value": None if value is None else float(value), "visibility": "private",
            "observed_status": "UNKNOWN" if value is None else bad if value else "GREEN"}


def _links(conn: Connection, tenant: str, brand: str, now: datetime) -> dict[str, Any]:
    """A broken link is bad at once; only links that were all really checked, and lately, are good."""
    seen = list(last_checks(conn, tenant, brand).values())
    if broken := sum(c["result"] == "unhealthy" for c in seen):
        return _state("broken links", broken)
    sure = seen and all(c["result"] == "healthy" and not c["stand_in"] and now - c["checked_at"] <= MAX_AGE for c in seen)
    return _state("broken links", 0 if sure else None)


def _connections(conn: Connection, tenant: str, brand: str) -> dict[str, Any]:
    mine = [x for x in connections.read(conn, tenant) if x["brand_id"] == brand]
    if lost := sum(x["state"] == "critical" for x in mine):
        return _state("lost connections", lost)
    if failed := sum(x["state"] == "warning" for x in mine):
        return _state("lost connections", failed, "AMBER")
    # an account that is only a stand-in says nothing about a real one
    return _state("lost connections", 0 if mine and all(x["state"] == "ok" and not x["test_connection"] for x in mine) else None)


def read(db: Any, settings: Any, tenant: str, brand: str, now: datetime | None = None) -> dict[str, Any]:
    """The input of one run, in the shape the run takes. A cheaper engine is put forward only when stored orders and the
    decisions of people carry it (``engine_change``); otherwise the run proposes nothing. What was compared, and
    why nothing came of it, is kept with the run."""
    from brain_nexus.core.content_items import ContentCenter

    at = now or datetime.now(timezone.utc)
    complete = content_index.refresh(ContentCenter(db, settings), tenant)
    watch = Checks(db, settings).last_pass(at)
    sure = watch["running"] and not watch["failed"]
    with db.scoped(tenant, brand) as conn:
        found = work_alerts.of(conn, tenant, brand)
        alerts = [a["severity"] for a in found if a["kind"] == "alert"]
        serious, others = alerts.count("critical"), len(alerts) - alerts.count("critical")
        cases = sum(a["kind"] == "incident" for a in found)
        on_hold = conn.execute(text("SELECT count(*) FROM content_index WHERE tenant_id=:t AND brand_id=:b AND status = ANY(:s)"),
                               {"t": tenant, "b": brand, "s": list(WHY)}).scalar_one()
        metrics = [
            {**_state("automatic checks", 1 if watch["running"] else None),
             "observed_status": "GREEN" if sure else "AMBER" if watch["running"] else "UNKNOWN"},
            _state("serious alerts", serious or (0 if sure else None)), _state("other alerts", others or (0 if sure else None), "AMBER"),
            _state("open incidents", cases), _state("work stopped", int(work_control.stop(conn, tenant, brand) is not None), "AMBER"),
            _state("pieces on hold", on_hold if complete or on_hold else None, "AMBER"),
            _connections(conn, tenant, brand), _links(conn, tenant, brand, at)]
        month = next((r for r in WorkMap._plan(conn, tenant, brand) if r["brand_id"] == brand), None)
        decided = [f"{'approved' if d == 'GO' else 'refused'}: {a}" for a, d in conn.execute(text(
            "SELECT approval_id, decision FROM approvals WHERE tenant_id=:t AND brand_id=:b AND approver_human AND decision <>"
            " 'PENDING' AND created_at > :s ORDER BY created_at DESC, approval_id LIMIT :n"),
            {"t": tenant, "b": brand, "s": at - timedelta(days=DAYS), "n": DECISIONS})]
        cheaper, compared = engine_change.candidates(conn, tenant, brand), engine_change.compared(conn, tenant, brand)
    # each piece stands in one line only, so their sum is the number of pieces of this month
    records = [{"record_id": f"month-{k}", "brand_id": brand, "label": f"Pieces of this month: {label}",
                "value": float(month[k]) if month and complete else None}
               for k, label in (("proposed", "proposed"), ("approved", "approved"), ("staged", "scheduled"), ("live", "published"))]
    return {"viewer": "team", "metrics": metrics, "records": records, "decision_actions": decided, "candidates": cheaper,
            "compared": compared[:50]}


__all__ = ["DAYS", "read"]
