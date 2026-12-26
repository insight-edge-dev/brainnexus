"""How many pieces of one brand are made at the same time (Mission 45, O61-O65; sandbox, pre-T00). Migration 0068.

``windows`` measures the stored automated runs of the brand: what arrived, what was finished, what waited. The capacity review
(W22) works on these figures; when its proposal is approved by a second person, ``approved`` stores the number and the queue
(``workflows.automation.places``) follows it from the next start on. The number never exceeds the limit of the client, an
approval counts for exactly the state it was measured in, and a person ends it again with a reason.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, require_client_admin, row

ROLE = "A03"  # the role that starts and orders the runs
PERIODS = {6: 6, 24: 12, 72: 12}  # hours looked at: number of equal windows
LATE = timedelta(hours=2)
COLS = "places_id, places, places_before, execution_id, approval_id, decided_by, since, ended_at, ended_by, end_reason"


def client_limit(conn: Connection, tenant: str) -> int:
    return int(conn.execute(text("SELECT max_concurrent_runs FROM client_entitlements WHERE tenant_id=:t"), {"t": tenant}).scalar()
               or 2)


def approved(conn: Connection, tenant: str, brand: str) -> int | None:
    """The approved number in force for the brand; ``None``: only the limit of the client counts."""
    return conn.execute(text("SELECT places FROM brand_places WHERE tenant_id=:t AND brand_id=:b AND ended_at IS NULL"),
                        {"t": tenant, "b": brand}).scalar()


def in_force(conn: Connection, tenant: str, brand: str) -> int:
    cap, own = client_limit(conn, tenant), approved(conn, tenant, brand)
    return cap if own is None else min(cap, own)


def full(conn: Connection, tenant: str, brand: str) -> bool:
    own = approved(conn, tenant, brand)
    return own is not None and int(conn.execute(text(
        "SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND brand_id=:b AND status='running'"),
        {"t": tenant, "b": brand}).scalar_one()) >= own


def windows(conn: Connection, tenant: str, brand: str, hours: int, now: datetime | None = None) -> list[dict[str, Any]]:
    """Equal windows up to now, oldest first, counted from the stored runs. Test runs are not work. A piece counts as made in
    the window in which the work on it began; ``backlog_end`` is what nobody had begun when the window ended."""
    if hours not in PERIODS:
        raise ClientError(422, "VALIDATION_FAILED", "choose 6, 24 or 72 hours")
    end = (now or datetime.now(timezone.utc)).replace(second=0, microsecond=0)
    minutes = hours * 60 // PERIODS[hours]
    places, out = min(64, in_force(conn, tenant, brand)), []
    for i in range(PERIODS[hours], 0, -1):
        a, b = end - timedelta(minutes=minutes * i), end - timedelta(minutes=minutes * (i - 1))
        r = conn.execute(text(
            "SELECT count(*) FILTER (WHERE created_at >= :a) AS arrivals,"
            " count(*) FILTER (WHERE started_at >= :a AND started_at < :b AND status IN ('succeeded', 'awaiting_approval', 'held'))"
            " AS completed, count(*) FILTER (WHERE started_at >= :a AND started_at < :b AND status='failed') AS failed,"
            " count(*) FILTER (WHERE coalesce(started_at, finished_at) IS NULL OR coalesce(started_at, finished_at) >= :b) AS open,"
            " count(*) FILTER (WHERE started_at >= :a AND started_at < :b AND started_at - created_at > :late) AS late"
            " FROM automation_runs WHERE tenant_id=:t AND brand_id=:br AND trigger <> 'test' AND created_at < :b"),
            {"t": tenant, "br": brand, "a": a, "b": b, "late": LATE}).mappings().one()
        out.append({"window_start": a.strftime("%Y-%m-%dT%H:%MZ"), "minutes": minutes, "workers": places,
                    "arrivals": int(r["arrivals"]), "completed": int(r["completed"]), "failed": int(r["failed"]),
                    "backlog_end": int(r["open"]), "sla_misses": int(r["late"])})
    return out


def per_place_hour(conn: Connection, tenant: str, brand: str, hours: int) -> float | None:
    """Pieces one place makes in an hour, from how long the finished runs took. ``None``: nothing was finished."""
    s = conn.execute(text(
        "SELECT avg(extract(epoch FROM finished_at - started_at)) FROM automation_runs WHERE tenant_id=:t AND brand_id=:b AND trigger"
        " <> 'test' AND status IN ('succeeded', 'awaiting_approval', 'held') AND finished_at > started_at AND started_at > now() -"
        " make_interval(hours => :h)"), {"t": tenant, "b": brand, "h": hours}).scalar()
    return round(3600 / float(s), 3) if s else None


def view(conn: Connection, tenant: str, brand: str, hours: int) -> dict[str, Any]:
    hist = [row(r) for r in conn.execute(text(f"SELECT {COLS} FROM brand_places WHERE tenant_id=:t AND brand_id=:b"
                                              " ORDER BY since DESC LIMIT 20"), {"t": tenant, "b": brand}).mappings()]
    n = conn.execute(text("SELECT count(*) FILTER (WHERE status='running') AS running, count(*) FILTER (WHERE status='queued') AS"
                          " waiting FROM automation_runs WHERE tenant_id=:t AND brand_id=:b"), {"t": tenant, "b": brand}).mappings().one()
    return {"brand_id": brand, "in_force": in_force(conn, tenant, brand), "client_limit": client_limit(conn, tenant),
            "current": next((h for h in hist if h["ended_at"] is None), None),
            "earlier": [h for h in hist if h["ended_at"] is not None], "running": int(n["running"]), "waiting": int(n["waiting"]),
            "hours": hours, "windows": windows(conn, tenant, brand, hours),
            "per_place_hour": per_place_hour(conn, tenant, brand, hours)}


def on_decision(db: Any, settings: Any, exec_row: dict[str, Any], decision: str, actor: str) -> dict[str, Any]:
    """An approved proposal takes effect, when the brand still stands where it was measured. Otherwise it says why not."""
    t, b, d = exec_row["tenant_id"], exec_row["brand_id"], exec_row["result"]["diagnosis"]
    before, places = int(d["current_workers"]), int(d["recommended_workers"])
    no = {"approved": decision == "GO", "activated": False}
    if decision != "GO":
        return {**no, "why": "rejected: nothing changes"}
    with db.scoped(t, b) as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('brand-places:' || :t || :b))"), {"t": t, "b": b})
        now, cap = in_force(conn, t, b), client_limit(conn, t)
        if now != before:
            return {**no, "why": f"not applied: the number changed from {before} to {now} after it was measured"}
        if places > cap:
            return {**no, "why": f"not applied: the client may run {cap} at the same time"}
        _end(conn, t, b, actor, "a newer number was approved")
        conn.execute(text(
            "INSERT INTO brand_places (tenant_id, brand_id, places, places_before, execution_id, approval_id, decided_by) VALUES"
            " (:t, :b, :n, :o, :e, :a, :by)"), {"t": t, "b": b, "n": places, "o": before, "e": uuid.UUID(str(exec_row["execution_id"])),
                                               "a": uuid.UUID(str(exec_row["approval_id"])), "by": actor})
        ClientStore(db, settings)._audit(conn, t, actor, "brand.places.changed", str(exec_row["execution_id"]),
                                         {"before": before, "places": places, "approval_id": str(exec_row["approval_id"])}, brand=b)
    return {"approved": True, "activated": True, "places": places, "places_before": before,
            "why": f"from now on at most {places} at the same time (before: {before})"}


def _end(conn: Connection, tenant: str, brand: str, actor: str, reason: str) -> int:
    return conn.execute(text("UPDATE brand_places SET ended_at=clock_timestamp(), ended_by=:by, end_reason=:r WHERE tenant_id=:t AND"
                             " brand_id=:b AND ended_at IS NULL"), {"by": actor, "r": reason, "t": tenant, "b": brand}).rowcount


def end(db: Any, settings: Any, p: Principal, tenant: str, brand: str, reason: str) -> None:
    """Back to the limit of the client."""
    if not is_platform_admin(p):
        require_client_admin(p, tenant)
    with db.scoped(tenant, brand) as conn:
        if not _end(conn, tenant, brand, p.actor_id, reason.strip()):
            raise ClientError(409, "NOTHING_TO_END", "only the limit of the client is in force")
        ClientStore(db, settings)._audit(conn, tenant, p.actor_id, "brand.places.ended", brand, {"reason": reason}, brand=brand)


__all__ = ["PERIODS", "ROLE", "approved", "client_limit", "end", "full", "in_force", "on_decision", "per_place_hour", "view", "windows"]
