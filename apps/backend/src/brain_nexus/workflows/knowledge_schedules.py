"""Continuous taxonomy-aware knowledge collection on Temporal Schedules (Mission 41 Lane D, operator-approved beyond
RC4, OP-06; sandbox, pre-T00).

The same pattern as ``workflows.research_schedules`` (Mission 40 PA), for ``knowledge_sources``:

* one Temporal Schedule per collectable source, id ``bn-knowledge-<owner tenant>-<source uuid>`` (the owner tenant is
  the client, or the platform operator tenant for shared sources); a prefix distinct from ``bn-research-`` and
  ``bn-auto-``, so no other reconciler ever touches these schedules;
* spec: ``fetch_interval_minutes`` (or the sandbox test cadence 30/60 s), overlap SKIP, catch-up 10 minutes;
* action: ``KnowledgeCollectionScheduleWorkflow`` on the core queue; its one activity ``knowledge_collect_fire`` runs on
  the core ``-scheduler`` queue (own slot pool) and calls ``KnowledgeAcquisition.run(mode=incremental,
  trigger=schedule)`` with the idempotency key ``sched:<source>:<UTC slot>`` (a retry never collects a slot twice);
* desired state: ``active`` fixture source -> running; ``paused`` -> paused; revoked, manual or a disabled real
  collector -> no schedule. A stale schedule still cannot collect: the run refuses a source that is not active.
  Mission 41 Lane G (finding 8): a client-level source of a suspended or archived client is paused too (derived from
  the client's status), re-applied after every client lifecycle change; reactivation resumes it, archive is terminal;
  the fire-time refusal stays as defence in depth.
* ``BN_KNOWLEDGE_TEMPORAL_SYNC`` (default on, except ``BN_ENV=test`` where tests opt in) switches the sync; the
  outcome is recorded on the source (``schedule_state``).

Module-level imports are stdlib + temporalio only: the workflow sandbox re-imports this module.
"""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy

from brain_nexus.workflows.automation.temporal_schedules import (scheduled_time_from_workflow_id,
                                                                 scheduler_queue_for)

UTC = timezone.utc
PREFIX = "bn-knowledge"
WORKFLOW_NAME = "KnowledgeCollectionScheduleWorkflow"
FIRE_ACTIVITY = "knowledge_collect_fire"
CATCHUP = timedelta(minutes=10)
MEMO_KIND = "bn-knowledge-collection"
SYSTEM_ACTOR = "system:knowledge-scheduler"
_TENANT = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")


def sync_enabled(get: Callable[[str], str | None] = os.environ.get) -> bool:
    from brain_nexus.config.environment import canonical_env

    raw = (get("BN_KNOWLEDGE_TEMPORAL_SYNC") or "").strip().lower()
    return raw in ("1", "true", "on", "yes") if raw else canonical_env(get("BN_ENV")) != "test"


def core_queue() -> str:
    from brain_nexus.config.settings import load_worker_config

    return load_worker_config(os.environ.get, for_api=False).core_queue


def temporal_schedule_id(tenant_id: str, source_id: str) -> str:
    if not _TENANT.match(tenant_id or ""):
        raise ValueError("tenant_id is not a slug")
    return f"{PREFIX}-{tenant_id}-{uuid.UUID(str(source_id))}"


# Mission 41 Lane G (finding 8): client statuses whose collection schedules never run (fires are refused anyway)
CLIENT_PAUSED = frozenset({"suspended", "archived"})


def _schedulable(collector: str | None) -> bool:
    """The fixture collector always; a network collector only while collection is on (it ships off)."""
    if collector == "fixture":
        return True
    from brain_nexus.sandbox.knowledge_collectors import NETWORK_COLLECTORS, collection_on

    return collector in NETWORK_COLLECTORS and collection_on()


def desired_state(row: dict[str, Any]) -> str:
    if row.get("status") == "revoked" or not _schedulable(row.get("collector")):
        return "absent"
    if row.get("level") == "client" and row.get("client_status") in CLIENT_PAUSED:
        return "paused"  # a suspended or archived client's own sources (shared sources belong to the platform)
    return "active" if row.get("status") == "active" else "paused"


def interval_seconds(row: dict[str, Any]) -> int:
    sandbox = row.get("sandbox_interval_seconds")
    if sandbox:
        return int(sandbox)
    return max(5, int(row.get("fetch_interval_minutes") or 1440)) * 60


@dataclass
class KnowledgeFireInput:
    tenant_id: str
    level: str
    source_id: str
    collect_queue: str = ""  # Mission 48: the queue of the research worker when it does the reading


@dataclass
class KnowledgeFireRequest:
    tenant_id: str
    level: str
    source_id: str
    slot: str
    workflow_id: str


@dataclass
class KnowledgeFireResult:
    outcome: str  # collected | failed | duplicate | refused
    slot: str
    reason: str | None = None
    run_id: str | None = None
    status: str | None = None
    new_count: int = 0
    duplicate_count: int = 0
    quarantined_count: int = 0
    synthetic: bool = True
    listeners: int = 0  # Mission 43: active automations of this client that start on new knowledge


def _collect_queue(row: dict[str, Any]) -> str:
    from brain_nexus.sandbox.knowledge_collectors import NETWORK_COLLECTORS, collect_queue

    return collect_queue() if row.get("collector") in NETWORK_COLLECTORS else ""


def build_schedule(row: dict[str, Any], queue: str):
    from temporalio.client import (Schedule, ScheduleActionStartWorkflow, ScheduleIntervalSpec,
                                   ScheduleOverlapPolicy, SchedulePolicy, ScheduleSpec, ScheduleState)

    tsid = temporal_schedule_id(row["tenant_id"], str(row["source_id"]))
    every = interval_seconds(row)
    action = ScheduleActionStartWorkflow(
        WORKFLOW_NAME, KnowledgeFireInput(tenant_id=row["tenant_id"], level=row["level"], source_id=str(row["source_id"]),
                                          collect_queue=_collect_queue(row)),
        id=tsid, task_queue=queue, execution_timeout=timedelta(minutes=30))
    return Schedule(action=action, spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(seconds=every))]),
                    policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP, catchup_window=CATCHUP),
                    state=ScheduleState(note=f"every={every}s " + ("synthetic fixture collection" if row.get("collector")
                                              in (None, "fixture") else "knowledge collection"),
                                        paused=desired_state(row) == "paused"))


@workflow.defn(name=WORKFLOW_NAME)
class KnowledgeCollectionScheduleWorkflow:
    @workflow.run
    async def run(self, inp: KnowledgeFireInput) -> KnowledgeFireResult:
        info = workflow.info()
        slot = scheduled_time_from_workflow_id(info.workflow_id)
        if slot is None:
            slot = workflow.now().astimezone(UTC).replace(microsecond=0)
        req = KnowledgeFireRequest(tenant_id=inp.tenant_id, level=inp.level, source_id=inp.source_id,
                                   slot=slot.isoformat(), workflow_id=info.workflow_id)
        opts: dict[str, Any] = {"start_to_close_timeout": timedelta(minutes=10),
                                "retry_policy": RetryPolicy(initial_interval=timedelta(seconds=2), backoff_coefficient=2.0,
                                                            maximum_attempts=3, non_retryable_error_types=["INPUT_INVALID"])}
        if inp.collect_queue:  # Mission 48 (B-16): the one worker with a way out reads it
            got = await workflow.execute_activity("feed_collect", {"kind": "knowledge_scheduled", "args": asdict(req)},
                                                  task_queue=inp.collect_queue, **opts)
            out = KnowledgeFireResult(**got["run"])
        else:
            out = await workflow.execute_activity(FIRE_ACTIVITY, req, result_type=KnowledgeFireResult,
                                                  task_queue=scheduler_queue_for(info.task_queue), **opts)
        # Mission 43: new knowledge of a client's own source starts its listening automations (each its own workflow)
        if out.listeners and workflow.patched("m43-research-event"):
            from brain_nexus.workflows.automation.runs import EventInput, start_event_runs

            await start_event_runs(EventInput(inp.tenant_id, "research_opportunity", str(out.run_id), inp.source_id),
                                   info.task_queue)
        return out


class KnowledgeTemporalSync:
    def __init__(self, connect: Callable[[], Any] | None = None, *, queue: str | None = None, timeout_s: float = 5.0):
        self._connect = connect
        self.queue = queue or core_queue()
        self.timeout_s = timeout_s
        self._client: Any = None

    async def client(self) -> Any:
        if self._client is None:
            if self._connect is not None:
                self._client = await asyncio.wait_for(self._connect(), self.timeout_s)
            else:
                from brain_nexus.workflows.worker import connect

                self._client = await asyncio.wait_for(connect(), self.timeout_s)
        return self._client

    async def apply(self, row: dict[str, Any]) -> tuple[str, str]:
        from temporalio.client import ScheduleAlreadyRunningError, ScheduleUpdate

        if desired_state(row) == "absent":
            gone = await self.remove(row["tenant_id"], str(row["source_id"]))
            return ("deleted" if gone else "absent"), "absent"
        c = await self.client()
        tsid = temporal_schedule_id(row["tenant_id"], str(row["source_id"]))
        sched = build_schedule(row, self.queue)
        h = c.get_schedule_handle(tsid)
        try:
            await c.create_schedule(tsid, sched, memo={"kind": MEMO_KIND, "level": row["level"]})
            action = "created"
        except ScheduleAlreadyRunningError:
            await h.update(lambda _inp: ScheduleUpdate(schedule=sched))
            action = "updated"
        want = sched.state.paused
        desc = await h.describe()
        if desc.schedule.state.paused != want:
            await (h.pause(note=sched.state.note) if want else h.unpause(note=sched.state.note))
        return action, ("paused" if want else "synced")

    async def remove(self, tenant_id: str, source_id: str) -> bool:
        from temporalio.service import RPCError, RPCStatusCode

        c = await self.client()
        try:
            await c.get_schedule_handle(temporal_schedule_id(tenant_id, source_id)).delete()
            return True
        except RPCError as e:
            if e.status == RPCStatusCode.NOT_FOUND:
                return False
            raise

    async def describe(self, tenant_id: str, source_id: str) -> dict[str, Any]:
        from temporalio.service import RPCError, RPCStatusCode

        from brain_nexus.core.contracts import format_utc

        tsid = temporal_schedule_id(tenant_id, source_id)
        c = await self.client()
        try:
            d = await c.get_schedule_handle(tsid).describe()
        except RPCError as e:
            if e.status == RPCStatusCode.NOT_FOUND:
                return {"temporal_schedule_id": tsid, "state": "absent", "next_action_times": []}
            raise
        return {"temporal_schedule_id": tsid, "state": "paused" if d.schedule.state.paused else "present",
                "next_action_times": [format_utc(t) for t in d.info.next_action_times][:5]}


def _run(coro_factory: Callable[[KnowledgeTemporalSync], Any], sync: KnowledgeTemporalSync) -> Any:
    async def go() -> Any:
        return await coro_factory(sync)

    return asyncio.run(go())


COLUMNS = ("source_id, tenant_id, level, status, collector, fetch_interval_minutes, sandbox_interval_seconds,"
           " schedule_state, schedule_error, schedule_synced_at,"
           # Mission 41 Lane G (finding 8): the owning client's status decides whether a client source may run
           " (SELECT t.status FROM tenants t WHERE t.tenant_id = knowledge_sources.tenant_id) AS client_status")


class KnowledgeSchedules:
    def __init__(self, db: Any, *, sync_factory: Callable[[], KnowledgeTemporalSync] | None = None,
                 enabled: Callable[[], bool] = sync_enabled):
        self.db = db
        self._sync_factory = sync_factory or KnowledgeTemporalSync
        self._enabled = enabled

    def enabled(self) -> bool:
        return self._enabled()

    def _conn(self, tenant_id: str):
        from contextlib import contextmanager

        from brain_nexus.core.clients import claim, operator_tenant

        @contextmanager
        def cm():
            with self.db.scoped(tenant_id) as conn:
                if tenant_id == operator_tenant():
                    claim(conn, tenant_id, platform=True)
                yield conn
        return cm()

    def _rows(self, tenant_id: str, source_ids: list[str]) -> list[dict[str, Any]]:
        from sqlalchemy import text

        with self._conn(tenant_id) as conn:
            return [dict(r) for r in conn.execute(text(
                f"SELECT {COLUMNS} FROM knowledge_sources WHERE tenant_id=:t AND source_id = ANY(CAST(:ids AS uuid[]))"),
                {"t": tenant_id, "ids": list(source_ids)}).mappings()]

    def _record(self, tenant_id: str, results: list[dict[str, Any]]) -> None:
        from sqlalchemy import text

        with self._conn(tenant_id) as conn:
            for r in results:
                conn.execute(text("UPDATE knowledge_sources SET schedule_state=:st, schedule_error=:e,"
                                  " schedule_synced_at=now() WHERE source_id=:s AND tenant_id=:t"),
                             {"st": r["state"], "e": r.get("error"), "s": r["source_id"], "t": tenant_id})

    def sync(self, tenant_id: str, source_ids: list[str]) -> list[dict[str, Any]]:
        """Never raises: an unreachable Temporal leaves ``schedule_state=error`` (named, never invented)."""
        rows = self._rows(tenant_id, source_ids)
        if not rows:
            return []
        if not self.enabled():
            out = [{"source_id": str(r["source_id"]), "action": "none", "state": "sync_disabled", "error": None}
                   for r in rows]
            self._record(tenant_id, out)
            return out

        async def go(s: KnowledgeTemporalSync) -> list[dict[str, Any]]:
            res = []
            for r in rows:
                try:
                    action, state = await s.apply(r)
                    res.append({"source_id": str(r["source_id"]), "action": action, "state": state, "error": None})
                except Exception as e:  # noqa: BLE001 - recorded (names only)
                    res.append({"source_id": str(r["source_id"]), "action": "error", "state": "error",
                                "error": type(e).__name__})
            return res

        try:
            out = _run(go, self._sync_factory())
        except Exception as e:  # noqa: BLE001 - Temporal unreachable
            out = [{"source_id": str(r["source_id"]), "action": "error", "state": "error",
                    "error": type(e).__name__} for r in rows]
        self._record(tenant_id, out)
        return out

    def status(self, tenant_id: str, source_id: str) -> dict[str, Any] | None:
        rows = self._rows(tenant_id, [source_id])
        if not rows:
            return None
        r = rows[0]
        temporal = None
        if self.enabled():
            try:
                temporal = _run(lambda s: s.describe(tenant_id, str(r["source_id"])), self._sync_factory())
            except Exception as e:  # noqa: BLE001 - unknown is reported, never invented
                temporal = {"temporal_schedule_id": temporal_schedule_id(tenant_id, str(r["source_id"])),
                            "state": "unknown", "error": type(e).__name__, "next_action_times": []}
        return {"source_id": str(r["source_id"]),
                "temporal_schedule_id": temporal_schedule_id(tenant_id, str(r["source_id"])),
                "desired_state": desired_state(r), "recorded_state": r["schedule_state"],
                "schedule_error": r["schedule_error"], "interval_seconds": interval_seconds(r),
                "sync_enabled": self.enabled(), "temporal": temporal, "synthetic": r["collector"] == "fixture"}


class KnowledgeSchedulerActivities:
    def __init__(self, db_factory: Callable[[], Any] | None = None):
        self._factory = db_factory
        self._db: Any = None

    def db(self) -> Any:
        if self._db is None:
            if self._factory is not None:
                self._db = self._factory()
            else:
                from brain_nexus.config.settings import load_settings
                from brain_nexus.infra.db import Database

                self._db = Database(load_settings().app_dsn())
        return self._db

    @activity.defn(name=FIRE_ACTIVITY)
    def fire(self, req: KnowledgeFireRequest) -> KnowledgeFireResult:
        from temporalio.exceptions import ApplicationError

        from brain_nexus.config.settings import load_settings
        from brain_nexus.core.clients import ClientError
        from brain_nexus.sandbox.knowledge_acquisition import KnowledgeAcquisition

        try:
            slot = datetime.fromisoformat(req.slot.replace("Z", "+00:00")).astimezone(UTC)
            temporal_schedule_id(req.tenant_id, req.source_id)
            if req.level not in ("shared", "client"):
                raise ValueError("level")
        except (ValueError, TypeError, AttributeError):
            raise ApplicationError("tenant_id, level, source_id and slot must be well formed", type="INPUT_INVALID",
                                   non_retryable=True) from None
        key = f"sched:{uuid.UUID(req.source_id)}:{slot.strftime('%Y-%m-%dT%H:%M:%SZ')}"
        try:
            run = KnowledgeAcquisition(self.db(), load_settings()).run(
                None, req.level, req.tenant_id if req.level == "client" else None, req.source_id, mode="incremental",
                trigger="schedule", idempotency_key=key, temporal_workflow_id=req.workflow_id, actor_id=SYSTEM_ACTOR)
        except ClientError as e:  # paused / revoked / rate limited / missing: nothing collected
            return KnowledgeFireResult(outcome="refused", slot=req.slot, reason=e.code)
        new, heard = int(run.get("new_count") or 0), 0
        if new and run.get("status") == "completed" and req.level == "client":
            from brain_nexus.workflows.automation.events import listeners
            from brain_nexus.workflows.automation.store import AutomationStore

            store = AutomationStore(self.db(), load_settings())
            with store.db.scoped(req.tenant_id) as conn:
                heard = len(listeners(store, conn, req.tenant_id, "research_opportunity", source_id=req.source_id))
        outcome = "duplicate" if run.get("duplicate") else ("collected" if run.get("status") == "completed"
                                                            else "failed")
        return KnowledgeFireResult(outcome=outcome, slot=req.slot, reason=run.get("error_code"),
                                   run_id=str(run.get("run_id")), status=run.get("status"),
                                   new_count=new, listeners=heard,
                                   duplicate_count=int(run.get("duplicate_count") or 0),
                                   quarantined_count=int(run.get("quarantined_count") or 0),
                                   synthetic=bool(run.get("synthetic", True)))


ACTIVITY_NAMES = frozenset({FIRE_ACTIVITY})
WORKFLOW_NAMES = frozenset({WORKFLOW_NAME})

__all__ = ["ACTIVITY_NAMES", "FIRE_ACTIVITY", "KnowledgeCollectionScheduleWorkflow", "KnowledgeFireInput",
           "KnowledgeFireRequest", "KnowledgeFireResult", "KnowledgeSchedulerActivities", "KnowledgeSchedules",
           "KnowledgeTemporalSync", "PREFIX", "WORKFLOW_NAME", "WORKFLOW_NAMES", "desired_state", "interval_seconds",
           "sync_enabled", "temporal_schedule_id"]
