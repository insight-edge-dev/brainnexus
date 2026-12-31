"""Who gets the next free place for automated work (Mission 45, T09; sandbox, pre-T00). Migration 0069.

Priority of a run: 0 urgent (a person said so), 1 a person waits for it, 2 on schedule, 3 can wait (test runs).

* A client never runs more than its own limit, and all clients together never more than ``BN_MAX_RUNNING_RUNS``.
* ``BN_RESERVED_URGENT_RUNS`` of those places are kept for priority 0 and 1.
* With places getting short, a client that already works leaves the last ones to clients that wait and have none; the same
  holds for the brands of one client (``AutomationStore._others_first``).
* A brand with an approved number of its own (``core.brand_places``) never runs more than that.
* Within one client a higher priority goes first. What has waited two hours counts as priority 1, so nothing waits forever.
* Work that can wait is held while the memory of the server is almost full.

Approvals have their own queue and slot (``worker_main``): continuing after a decision never waits for a place here.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import brand_places
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, require_client_admin, row

NAMES = {0: "Urgent", 1: "A person waits for it", 2: "On schedule", 3: "Can wait"}
TEXT = {"CLIENT_LIMIT": "This client already runs as much as it may at the same time.",
        "BRAND_LIMIT": "This brand already runs as many pieces as were approved for it at the same time.",
        "OTHER_BRAND_FIRST": "Another brand of this client waits and has nothing running.",
        "HIGHER_PRIORITY_FIRST": "More urgent work of this client goes first.",
        "ALL_PLACES_USED": "All places are in use.",
        "KEPT_FOR_URGENT": "The free places are kept for urgent work.",
        "OTHER_CLIENT_FIRST": "Another client waits and has nothing running.",
        "MEMORY_FULL": "The memory of the server is almost full; work that can wait is held.",
        "BUDGET_WAIT": "A spending limit is reached. It goes on by itself when a new period begins or somebody raises the limit.",
        "STARTING": "It can start now."}


def _int(name: str, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(os.environ.get(name) or default)))
    except ValueError:
        return default


def limits() -> dict[str, int]:
    total = _int("BN_MAX_RUNNING_RUNS", 8, 1, 256)
    return {"places": total, "kept_for_urgent": min(total - 1, _int("BN_RESERVED_URGENT_RUNS", 2, 0, 64)),
            "memory_percent": _int("BN_HOLD_LOW_PRIORITY_MEMORY_PERCENT", 95, 0, 100)}


def priority_of(trigger: str, event: dict[str, Any] | None = None) -> int:
    if trigger == "test":
        return 3
    return 1 if trigger == "manual" or (event or {}).get("event") == "content_request" else 2


def _memory() -> float | None:
    from brain_nexus.core.guardian.capacity import memory_used

    return memory_used()


def why_wait(conn: Connection, tenant: str, run: dict[str, Any], *, running: int, client_limit: int, lock: bool = False) -> str | None:
    """The reason this run cannot start now, or ``None``. The caller has the client's claim; ``lock`` when it will start it."""
    if running >= client_limit:
        return "CLIENT_LIMIT"
    if brand_places.full(conn, tenant, run["brand_id"]):  # Mission 45: what a second person approved for this brand
        return "BRAND_LIMIT"
    mine = int(run["priority"])
    ahead = conn.execute(text(
        "SELECT count(*) FROM (SELECT CASE WHEN created_at < now() - interval '2 hours' THEN least(priority, 1) ELSE priority END AS p"
        " FROM automation_runs WHERE tenant_id=:t AND status='queued' AND run_id <> :r AND created_at > now() - interval '6 hours'"
        " AND coalesce(error_code, '') NOT IN ('WORK_PAUSED', 'PIECE_TAKEN_OVER', 'BUDGET_WAIT')) q"  # these wait for something else than a place
        " WHERE q.p < (SELECT CASE WHEN created_at < now() - interval '2 hours' THEN least(priority, 1) ELSE priority END FROM"
        " automation_runs WHERE run_id=:r)"), {"t": tenant, "r": run["run_id"]}).scalar_one()
    if ahead >= client_limit - running:
        return "HIGHER_PRIORITY_FIRST"
    lim = limits()
    if mine == 3 and lim["memory_percent"] and (m := _memory()) is not None and m >= lim["memory_percent"]:
        return "MEMORY_FULL"
    if lock:  # one start at a time over all clients, for the length of this short transaction
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('automation-places'))"))
    load = conn.execute(text("SELECT * FROM automation_load()")).mappings().all()
    free = lim["places"] - sum(int(x["running"]) for x in load)
    if free <= 0:
        return "ALL_PLACES_USED"
    if mine >= 2:
        free -= lim["kept_for_urgent"]
        if free <= 0:
            return "KEPT_FOR_URGENT"
    if mine and running and max((int(x["clients_without_place"]) for x in load), default=0) >= free:
        return "OTHER_CLIENT_FIRST"
    return None


class Queue:
    """What runs and what waits, for one client or for all, and why each waiting run waits."""

    def __init__(self, db: Any, settings: Any):
        self.db, self.store = db, ClientStore(db, settings)

    def _client(self, tenant: str, brand: str | None) -> list[dict[str, Any]]:
        from brain_nexus.core.guardian.work_state import quiet_runs

        with self.db.scoped(tenant) as conn:
            cap = conn.execute(text("SELECT max_concurrent_runs FROM client_entitlements WHERE tenant_id=:t"), {"t": tenant}).scalar()
            rows = [dict(r) for r in conn.execute(text(
                "SELECT r.run_id, r.tenant_id, r.brand_id, r.automation_id, a.name, r.trigger, r.status, r.priority, r.created_at,"
                " r.started_at, r.attempt, r.error_code FROM automation_runs r JOIN automations a ON a.automation_id = r.automation_id AND"
                " a.tenant_id = r.tenant_id WHERE r.tenant_id=:t AND r.status IN ('running', 'queued') ORDER BY r.status DESC,"
                " r.priority, r.created_at LIMIT 200"), {"t": tenant}).mappings()]
            running = sum(1 for r in rows if r["status"] == "running")
            still = {r["id"]: r["moved"] for r in quiet_runs(conn, tenant, datetime.now(timezone.utc)) if r["kind"] == "automation"}  # Mission 48 (R3.14)
            out = []
            for r in rows:
                if brand and r["brand_id"] != brand:
                    continue
                stop = r.pop("error_code")
                why = None if r["status"] == "running" else stop if stop == "BUDGET_WAIT" else why_wait(conn, tenant, r, running=running, client_limit=int(cap or 2)) or "STARTING"
                out.append({**row({**r, "no_progress_since": still.get(str(r["run_id"]))}), "priority_name": NAMES[int(r["priority"])], "why": why, "why_text": TEXT[why] if why else None})
        return out

    def read(self, p: Principal, tenant_id: str | None) -> dict[str, Any]:
        if not is_platform_admin(p) and tenant_id not in (None, p.scope.tenant_id):
            raise ClientError(403, "SCOPE_DENIED", "client is outside the authenticated scope")
        everybody = is_platform_admin(p) and tenant_id is None
        tenants = self.store.tenant_ids() if everybody else [tenant_id or p.scope.tenant_id]
        items = [x for t in tenants for x in self._client(t, p.scope.brand_id)]
        items.sort(key=lambda x: (x["status"] != "running", x["priority"], x["created_at"]))
        return {"items": items, "running": sum(x["status"] == "running" for x in items),
                "waiting": sum(x["status"] == "queued" for x in items), "limits": limits() if is_platform_admin(p) else None}

    def set_priority(self, p: Principal, tenant: str, run_id: str, priority: int, reason: str) -> dict[str, Any]:
        """Move one waiting run. Urgent, which uses the kept places, is given by a platform administrator only."""
        if not is_platform_admin(p):
            if tenant != p.scope.tenant_id:
                raise ClientError(403, "SCOPE_DENIED", "client is outside the authenticated scope")
            require_client_admin(p, tenant)
            if priority == 0:
                raise ClientError(403, "PLATFORM_ADMIN_REQUIRED", "only a platform administrator makes work urgent")
        with self.db.scoped(tenant) as conn:
            r = conn.execute(text("SELECT run_id, brand_id, status, priority FROM automation_runs WHERE tenant_id=:t AND run_id=:r"
                                  " FOR UPDATE"), {"t": tenant, "r": uuid.UUID(run_id)}).mappings().first()
            if r is None or (p.scope.brand_id and r["brand_id"] != p.scope.brand_id):
                raise ClientError(404, "NOT_FOUND", "run not found")
            if r["status"] != "queued":
                raise ClientError(409, "NOT_WAITING", "this run does not wait any more")
            conn.execute(text("UPDATE automation_runs SET priority=:p WHERE run_id=:r"), {"p": priority, "r": r["run_id"]})
            self.store._audit(conn, tenant, p.actor_id, "automation.priority_changed", run_id,
                              {"before": int(r["priority"]), "priority": priority, "reason": reason})
        return {"run_id": run_id, "priority": priority, "priority_name": NAMES[priority]}


__all__ = ["Queue", "NAMES", "TEXT", "limits", "priority_of", "why_wait"]
