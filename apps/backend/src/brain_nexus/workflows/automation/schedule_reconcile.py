"""Periodic DB <-> Temporal Schedule drift detection and repair (Mission 39 lane J; sandbox, pre-T00; PROPOSED).

Deterministic code only (no LLM). Bounded: at most ``MAX_TENANTS`` clients and ``MAX_ROWS`` schedules per client per
pass. Two entry points share one function (``reconcile_pass``):

* the core-queue activity ``automation_schedule_reconcile`` inside ``ScheduleReconcileWorkflow`` (one pass, then the
  workflow ends). ``scripts/schedule_reconcile.py install`` creates a Temporal Schedule (``bn-schedule-reconcile``)
  that starts it every N minutes (local Temporal only; nothing is deployed);
* the CLI ``scripts/schedule_reconcile.py run`` (operators; ``--dry-run`` detects without repairing).

Clients covered by a pass: the ones named explicitly (``--tenant`` / ``BN_SCHEDULE_RECONCILE_TENANTS``) plus every
client that owns a Temporal Schedule (parsed from the ``bn-auto-<client>-<uuid>`` ids). A client whose DB rows exist
but which holds no Temporal Schedule at all is covered only when named: the reconciler never enumerates clients
through the database (no cross-tenant read, no RLS bypass; the platform directory functions stay human-only).

Per client the DB rows are read under that client's own RLS claim and compared with Temporal:

* ``missing``          a live DB row (active or paused) has no Temporal Schedule;
* ``pause_mismatch``   Temporal's paused flag differs from the desired state (``desired_paused``);
* ``definition_stale`` the Temporal note ``bn-def:<sha> v<version>`` differs from the row (spec/timezone/queue/version);
* ``should_be_absent`` an archived row (or archived automation) still has a Temporal Schedule;
* ``orphan``           a Temporal Schedule of the client has no DB row at all.

With drift and ``repair=True`` the existing per-client repair runs (``temporal_schedules.reconcile``: create, update,
pause, delete), ``temporal_state`` is recorded on the rows and the pass is audited
(``automation.scheduler_drift_reconciled``, actor ``system:schedule-reconciler``). A pass without drift writes nothing.
"""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy

from brain_nexus.workflows.automation import temporal_schedules as TS

ACTOR = "system:schedule-reconciler"
ACTIVITY_NAME = "automation_schedule_reconcile"
WORKFLOW_NAME = "ScheduleReconcileWorkflow"
SCHEDULE_ID = "bn-schedule-reconcile"
MAX_TENANTS = 200
MAX_ROWS = 2000
_TENANT = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_NOTE = re.compile(r"bn-def:([0-9a-f]{16}) v(\d+)")


def tenant_of(tsid: str) -> str | None:
    """The client of a ``bn-auto-<client>-<uuid>`` id (the uuid is the last 36 characters)."""
    head = f"{TS.PREFIX}-"
    if not tsid or not tsid.startswith(head) or len(tsid) < len(head) + 38:
        return None
    tenant, sid = tsid[len(head):-37], tsid[-36:]
    if tsid[-37] != "-" or not _TENANT.match(tenant):
        return None
    return tenant if TS.parse_temporal_schedule_id(tsid, tenant) == sid else None


def configured_tenants(get: Callable[[str], str | None] = os.environ.get) -> list[str]:
    raw = get("BN_SCHEDULE_RECONCILE_TENANTS") or ""
    return sorted({t.strip() for t in raw.split(",") if _TENANT.match(t.strip())})


async def discover_tenants(sync: Any) -> set[str]:
    c = await sync.client()
    out: set[str] = set()
    async for s in await c.list_schedules():
        t = tenant_of(s.id)
        if t:
            out.add(t)
    return out


async def detect(tenant_id: str, rows: list[tuple[dict[str, Any], str]], sync: Any) -> list[dict[str, Any]]:
    """Drift items for one client (see module docstring). Read-only."""
    drift: list[dict[str, Any]] = []
    known: set[str] = set()
    for r, ast in rows:
        sid = str(r["schedule_id"])
        known.add(sid)
        d = await sync._describe(TS.temporal_schedule_id(tenant_id, sid))
        if r["status"] == "archived" or ast == "archived":
            if d is not None:
                drift.append({"schedule_id": sid, "kind": "should_be_absent"})
            continue
        if d is None:
            drift.append({"schedule_id": sid, "kind": "missing"})
            continue
        want = TS.desired_paused(r, ast)
        if bool(d.schedule.state.paused) != want:
            drift.append({"schedule_id": sid, "kind": "pause_mismatch", "desired_paused": want})
        m = _NOTE.search(d.schedule.state.note or "")
        if m is None or m.group(1) != TS.definition_sha(r, sync.core_queue) or int(m.group(2)) != int(r["version"]):
            drift.append({"schedule_id": sid, "kind": "definition_stale"})
    for sid in sorted(await sync.list_tenant(tenant_id)):
        if sid not in known:
            drift.append({"schedule_id": sid, "kind": "orphan"})
    return drift


@dataclass
class ReconcileHost:
    """Database side of a pass: ``rows_for(tenant)`` reads under the client's RLS claim; ``record(tenant, items)``
    writes ``temporal_state``; ``audit(tenant, detail)`` appends the audit record."""
    rows_for: Callable[[str], list[tuple[dict[str, Any], str]]]
    record: Callable[[str, list[dict[str, Any]]], None]
    audit: Callable[[str, dict[str, Any]], None]


def db_host(db: Any, settings: Any) -> ReconcileHost:
    from brain_nexus.workflows.automation.store import AutomationStore

    store = AutomationStore(db, settings)

    def audit(tid: str, detail: dict[str, Any]) -> None:
        with db.scoped(tid) as conn:
            store._audit(conn, tid, None, ACTOR, "automation.scheduler_drift_reconciled", tid, detail)

    return ReconcileHost(rows_for=lambda t: store._sync_rows(t, None)[:MAX_ROWS], record=store._record_sync,
                         audit=audit)


def reconcile_pass(host: ReconcileHost, tenants: list[str] | None = None, *, repair: bool = True,
                   discover: bool = True, sync_factory: Callable[[], Any] | None = None,
                   now: datetime | None = None) -> dict[str, Any]:
    """One bounded pass over the named and discovered clients. One client's failure never stops the pass.

    Each Temporal interaction runs in its own event loop with a fresh sync object (a Temporal client is bound to the
    loop that created it); ``temporal_schedules.reconcile`` does the repair exactly as the per-client API does."""
    make = sync_factory or TS.TemporalScheduleSync
    names = {t for t in (tenants or []) if _TENANT.match(t)}
    errors: list[dict[str, Any]] = []
    if discover:
        try:
            names |= asyncio.run(discover_tenants(make()))
        except Exception as e:  # noqa: BLE001 - discovery failure: the named clients are still covered
            errors.append({"tenant_id": None, "error": f"DISCOVERY_{type(e).__name__}"})
    chosen = sorted(names)[:MAX_TENANTS]
    report: dict[str, Any] = {"tenants": len(chosen), "truncated": len(names) > len(chosen), "repair": repair,
                              "drift": 0, "repaired": 0, "errors": errors, "items": []}
    for t in chosen:
        try:
            rows = host.rows_for(t)
            drift = asyncio.run(detect(t, rows, make()))
        except Exception as e:  # noqa: BLE001
            errors.append({"tenant_id": t, "error": type(e).__name__})
            continue
        item: dict[str, Any] = {"tenant_id": t, "rows": len(rows), "drift": drift, "repaired": False}
        report["drift"] += len(drift)
        if drift and repair:
            try:
                rep = TS.reconcile(t, rows, sync=make(), now=now)
            except Exception as e:  # noqa: BLE001 - Temporal unreachable mid-pass: nothing recorded for this client
                errors.append({"tenant_id": t, "error": type(e).__name__})
                report["items"].append(item)
                continue
            live = {str(r["schedule_id"]) for r, _ in rows}
            host.record(t, [x for x in rep["items"] if x["schedule_id"] in live])
            counts = {k: rep[k] for k in ("created", "updated", "deleted", "absent")}
            host.audit(t, {"drift": len(drift), "kinds": sorted({d["kind"] for d in drift}), **counts,
                           "errors": len(rep["errors"]), "synthetic": True})
            item["repaired"] = not rep["errors"]
            item["repair"] = counts
            report["repaired"] += 1 if item["repaired"] else 0
        report["items"].append(item)
    return report


# ---- Temporal workflow / activity (core queue) ----------------------------------------------------------------------
@dataclass
class ReconcileInput:
    tenants: list[str] = field(default_factory=list)
    repair: bool = True


@workflow.defn(name=WORKFLOW_NAME)
class ScheduleReconcileWorkflow:
    @workflow.run
    async def run(self, inp: ReconcileInput) -> dict[str, Any]:
        return await workflow.execute_activity(
            ACTIVITY_NAME, inp, start_to_close_timeout=timedelta(minutes=10),
            retry_policy=RetryPolicy(maximum_attempts=2))


class ScheduleReconcileActivities:
    def __init__(self, host_factory: Callable[[], ReconcileHost] | None = None,
                 sync_factory: Callable[[], Any] | None = None):
        self._host_factory, self._sync_factory = host_factory, sync_factory
        self._host: ReconcileHost | None = None

    def host(self) -> ReconcileHost:
        if self._host is None:
            if self._host_factory is not None:
                self._host = self._host_factory()
            else:
                from brain_nexus.config.settings import load_settings
                from brain_nexus.infra.db import Database

                s = load_settings()
                self._host = db_host(Database(s.app_dsn()), s)
        return self._host

    @activity.defn(name=ACTIVITY_NAME)
    def reconcile(self, inp: ReconcileInput) -> dict[str, Any]:
        rep = reconcile_pass(self.host(), sorted(set(inp.tenants) | set(configured_tenants())), repair=inp.repair,
                             sync_factory=self._sync_factory)
        return {k: rep[k] for k in ("tenants", "truncated", "repair", "drift", "repaired", "errors")} | {
            "items": [{"tenant_id": i["tenant_id"], "rows": i["rows"], "drift": len(i["drift"]),
                       "repaired": i["repaired"]} for i in rep["items"]]}


def build_reconcile_schedule(core_queue: str, every_minutes: int):
    """The Temporal Schedule that starts one reconcile pass every N minutes (5..1440); overlap SKIP."""
    from temporalio.client import (Schedule, ScheduleActionStartWorkflow, ScheduleIntervalSpec,
                                   ScheduleOverlapPolicy, SchedulePolicy, ScheduleSpec, ScheduleState)

    n = max(5, min(1440, int(every_minutes)))
    return Schedule(action=ScheduleActionStartWorkflow(WORKFLOW_NAME, ReconcileInput(), id=SCHEDULE_ID,
                                                       task_queue=core_queue,
                                                       execution_timeout=timedelta(minutes=20)),
                    spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(minutes=n))]),
                    policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
                    state=ScheduleState(note=f"bn schedule drift reconcile every {n} min (synthetic sandbox)"))


__all__ = ["ACTIVITY_NAME", "ACTOR", "ReconcileHost", "ReconcileInput", "SCHEDULE_ID", "ScheduleReconcileActivities",
           "ScheduleReconcileWorkflow", "WORKFLOW_NAME", "build_reconcile_schedule", "configured_tenants", "db_host",
           "detect", "discover_tenants", "reconcile_pass", "tenant_of"]
