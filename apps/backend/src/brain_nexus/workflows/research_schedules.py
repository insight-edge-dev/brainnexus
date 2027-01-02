"""Scheduled research collection on Temporal Schedules (Mission 40 recovery PA; sandbox, pre-T00).

Temporal is the sole durable scheduler (no cron, no threads, no Celery). Every research source whose collector can
run (``fixture``) and whose status is not ``revoked`` has exactly one Temporal Schedule with the deterministic id
``bn-research-<tenant>-<source uuid>`` (a prefix distinct from the automation ``bn-auto-`` ids, so neither reconciler
ever touches the other's schedules). Its memo names the brand, so a brand-scoped reconcile only ever deletes its
own brand's orphans.

* Spec: one interval of ``fetch_interval_minutes`` (or the sandbox test cadence ``sandbox_interval_seconds`` 30/60,
  refused in staging/production by the API). Overlap ``SKIP`` (a run still collecting is never doubled); catch-up
  window 10 minutes (incremental collection resumes from the cursor anyway).
* Action: ``ResearchCollectionScheduleWorkflow`` on the core queue; its single activity ``research_collect_fire``
  runs on ``scheduler_queue_for(core queue)`` (its own slot pool, as the automation fires do) and calls
  ``CollectionRunner.run(mode=incremental, trigger=schedule)`` with the idempotency key
  ``sched:<source>:<UTC slot>``: a Temporal retry or a duplicate fire never collects a slot twice.
* Desired state (deterministic): ``active`` source -> schedule running; ``paused`` / ``error`` / ``pending_review``
  -> schedule paused; ``revoked``, a ``manual`` source, or a disabled real collector -> no schedule (deleted).
  Even a stale schedule cannot collect for a source that is not ``active``: the run refuses first.
  Mission 41 Lane G (finding 8): a suspended or archived client's schedules are paused too (derived from the client's
  status, never stored on the source), re-applied after every client lifecycle change
  (``core.schedule_sync.sync_collection_after_lifecycle``); reactivation resumes them, archive is terminal. The
  fire-time refusal (``CLIENT_SUSPENDED`` / ``CLIENT_ARCHIVED``) stays as defence in depth.
* Sync runs after every source create / update / revoke and on ``reconcile``; the outcome is recorded on the source
  (``schedule_state``: synced | paused | absent | error | sync_disabled). ``BN_RESEARCH_TEMPORAL_SYNC`` (default on,
  except ``BN_ENV=test`` where tests opt in) switches it.

Module-level imports are stdlib + temporalio only: the workflow sandbox re-imports this module.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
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
PREFIX = "bn-research"
WORKFLOW_NAME = "ResearchCollectionScheduleWorkflow"
FIRE_ACTIVITY = "research_collect_fire"
CATCHUP = timedelta(minutes=10)
MEMO_KIND = "bn-research-collection"
_TENANT = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_BRAND = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


# ---- configuration and pure helpers ---------------------------------------------------------------------------------
def sync_enabled(get: Callable[[str], str | None] = os.environ.get) -> bool:
    from brain_nexus.config.environment import canonical_env

    raw = (get("BN_RESEARCH_TEMPORAL_SYNC") or "").strip().lower()
    return raw in ("1", "true", "on", "yes") if raw else canonical_env(get("BN_ENV")) != "test"


def core_queue() -> str:
    from brain_nexus.config.settings import load_worker_config

    return load_worker_config(os.environ.get, for_api=False).core_queue


def temporal_schedule_id(tenant_id: str, source_id: str) -> str:
    if not _TENANT.match(tenant_id or ""):
        raise ValueError("tenant_id is not a client slug")
    return f"{PREFIX}-{tenant_id}-{uuid.UUID(str(source_id))}"


def parse_temporal_schedule_id(tsid: str, tenant_id: str) -> str | None:
    """The source uuid if ``tsid`` is one of ``tenant_id``'s research schedules, else ``None``."""
    head = f"{PREFIX}-{tenant_id}-"
    rest = tsid[len(head):] if tsid.startswith(head) else ""
    if len(rest) != 36:
        return None
    try:
        return str(uuid.UUID(rest))
    except ValueError:
        return None


# Mission 41 Lane G (finding 8): client statuses whose collection schedules never run (fires are refused anyway)
CLIENT_PAUSED = frozenset({"suspended", "archived"})


def _reads_feed(row: dict[str, Any]) -> bool:
    """Mission 46: a feed is read on time only while reading is switched on and a second person approved its address."""
    if row.get("collector") != "rss":
        return False
    from brain_nexus.sandbox.feed_reader import approved, collection_on

    return collection_on() and approved(row)


def desired_state(row: dict[str, Any]) -> str:
    """``active`` | ``paused`` | ``absent`` for one ``research_sources`` row (``client_status``: the owning client's
    status, read with the row; a suspended or archived client's schedules are paused)."""
    if row.get("status") == "revoked" or not (row.get("collector") == "fixture" or _reads_feed(row)):
        return "absent"  # revoked, manual (never fetched) or a disabled real collector: nothing to schedule
    if row.get("client_status") in CLIENT_PAUSED:
        return "paused"
    return "active" if row.get("status") == "active" else "paused"


def interval_seconds(row: dict[str, Any]) -> int:
    sandbox = row.get("sandbox_interval_seconds")
    if sandbox:
        return int(sandbox)
    return max(5, int(row.get("fetch_interval_minutes") or 1440)) * 60


def _collect_queue(row: dict[str, Any]) -> str:
    from brain_nexus.sandbox.knowledge_collectors import collect_queue

    return collect_queue() if row.get("collector") == "rss" else ""


def definition_sha(row: dict[str, Any], queue: str) -> str:
    material = {"every_s": interval_seconds(row), "queue": queue, "brand": row["brand_id"], "v": 1}
    if reader := _collect_queue(row):
        material["reader"] = reader
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()[:16]


@dataclass
class ResearchFireInput:
    tenant_id: str
    brand_id: str
    source_id: str
    collect_queue: str = ""  # Mission 48: the queue of the research worker when it does the reading


@dataclass
class ResearchFireRequest:
    tenant_id: str
    brand_id: str
    source_id: str
    slot: str  # ISO-8601 UTC nominal time of this fire
    workflow_id: str


@dataclass
class ResearchFireResult:
    outcome: str  # collected | failed | duplicate | refused
    slot: str
    reason: str | None = None
    collection_id: str | None = None
    status: str | None = None
    new_count: int = 0
    duplicate_count: int = 0
    rejected_count: int = 0
    quarantined_count: int = 0
    synthetic: bool = True


def build_schedule(row: dict[str, Any], queue: str):
    from temporalio.client import (Schedule, ScheduleActionStartWorkflow, ScheduleIntervalSpec,
                                   ScheduleOverlapPolicy, SchedulePolicy, ScheduleSpec, ScheduleState)

    tenant, brand, sid = row["tenant_id"], row["brand_id"], str(row["source_id"])
    tsid = temporal_schedule_id(tenant, sid)
    every = interval_seconds(row)
    action = ScheduleActionStartWorkflow(WORKFLOW_NAME, ResearchFireInput(tenant_id=tenant, brand_id=brand,
                                                                          source_id=sid, collect_queue=_collect_queue(row)),
                                         id=tsid, task_queue=queue, execution_timeout=timedelta(minutes=30))
    note = f"bn-def:{definition_sha(row, queue)} every={every}s synthetic"
    return Schedule(action=action, spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(seconds=every))]),
                    policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP, catchup_window=CATCHUP),
                    state=ScheduleState(note=note, paused=desired_state(row) == "paused"))


# ---- workflow -------------------------------------------------------------------------------------------------------
@workflow.defn(name=WORKFLOW_NAME)
class ResearchCollectionScheduleWorkflow:
    @workflow.run
    async def run(self, inp: ResearchFireInput) -> ResearchFireResult:
        info = workflow.info()
        slot = scheduled_time_from_workflow_id(info.workflow_id)
        if slot is None:  # started outside a schedule (by hand): its own start time is the slot
            slot = workflow.now().astimezone(UTC).replace(microsecond=0)
        req = ResearchFireRequest(tenant_id=inp.tenant_id, brand_id=inp.brand_id, source_id=inp.source_id,
                                  slot=slot.isoformat(), workflow_id=info.workflow_id)
        opts: dict[str, Any] = {"start_to_close_timeout": timedelta(minutes=10),
                                "retry_policy": RetryPolicy(initial_interval=timedelta(seconds=2), backoff_coefficient=2.0,
                                                            maximum_attempts=3, non_retryable_error_types=["INPUT_INVALID"])}
        if inp.collect_queue:  # Mission 48 (B-16): the one worker with a way out reads it
            got = await workflow.execute_activity("feed_collect", {"kind": "research_scheduled", "args": asdict(req)},
                                                  task_queue=inp.collect_queue, **opts)
            return ResearchFireResult(**got["run"])
        return await workflow.execute_activity(FIRE_ACTIVITY, req, result_type=ResearchFireResult,
                                               task_queue=scheduler_queue_for(info.task_queue), **opts)


# ---- Temporal client side ------------------------------------------------------------------------------------------
class ResearchTemporalSync:
    """Create / update / pause / delete / describe the research schedules of one client. Idempotent."""

    def __init__(self, connect: Callable[[], Any] | None = None, *, queue: str | None = None,
                 timeout_s: float = 5.0):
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
        """Bring Temporal in line with one source row: ``(action, state)``, state synced | paused | absent."""
        from temporalio.client import ScheduleAlreadyRunningError, ScheduleUpdate

        if desired_state(row) == "absent":
            gone = await self.remove(row["tenant_id"], str(row["source_id"]))
            return ("deleted" if gone else "absent"), "absent"
        c = await self.client()
        tsid = temporal_schedule_id(row["tenant_id"], str(row["source_id"]))
        sched = build_schedule(row, self.queue)
        h = c.get_schedule_handle(tsid)
        try:
            await c.create_schedule(tsid, sched, memo={"kind": MEMO_KIND, "brand_id": row["brand_id"]})
            action = "created"
        except ScheduleAlreadyRunningError:
            await h.update(lambda _inp: ScheduleUpdate(schedule=sched))
            action = "updated"
        want = sched.state.paused
        desc = await h.describe()
        if desc.schedule.state.paused != want:  # update() may not apply the paused flag: set it explicitly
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
                return {"temporal_schedule_id": tsid, "state": "absent", "next_action_times": [],
                        "recent_actions": [], "num_actions": None, "task_queue": None, "note": None}
            raise
        info, sch = d.info, d.schedule
        return {"temporal_schedule_id": tsid, "state": "paused" if sch.state.paused else "present",
                "note": sch.state.note, "task_queue": getattr(sch.action, "task_queue", None),
                "next_action_times": [format_utc(t) for t in info.next_action_times][:5],
                "recent_actions": [{"scheduled_at": format_utc(a.scheduled_at), "started_at": format_utc(a.started_at),
                                    "workflow_id": getattr(a.action, "workflow_id", None)}
                                   for a in info.recent_actions][-10:],
                "num_actions": info.num_actions}

    async def list_brand(self, tenant_id: str, brand_id: str) -> set[str]:
        """Source uuids of this client's research schedules whose memo names ``brand_id`` (visibility is eventually
        consistent). A schedule without the memo is not attributed to any brand and is left alone."""
        c = await self.client()
        out: set[str] = set()
        async for s in await c.list_schedules():
            sid = parse_temporal_schedule_id(s.id, tenant_id)
            if sid is None:
                continue
            try:
                memo = await s.memo()
            except Exception:  # noqa: BLE001 - an undecodable memo is never attributed
                continue
            if memo.get("kind") == MEMO_KIND and memo.get("brand_id") == brand_id:
                out.add(sid)
        return out


def _run(coro_factory: Callable[[ResearchTemporalSync], Any], sync: ResearchTemporalSync | None) -> Any:
    s = sync or ResearchTemporalSync()

    async def go() -> Any:
        return await coro_factory(s)

    return asyncio.run(go())


# ---- DB-aware facade used by the API ------------------------------------------------------------------------------
SOURCE_COLUMNS = ("source_id, tenant_id, brand_id, status, collector, fetch_interval_minutes, "
                  "sandbox_interval_seconds, schedule_state, schedule_error, schedule_synced_at, last_collected_at, url, metadata, "
                  # Mission 41 Lane G (finding 8): the owning client's status decides whether the schedule may run
                  "(SELECT t.status FROM tenants t WHERE t.tenant_id = research_sources.tenant_id) AS client_status")


class ResearchSchedules:
    def __init__(self, db: Any, *, sync_factory: Callable[[], ResearchTemporalSync] | None = None,
                 enabled: Callable[[], bool] = sync_enabled):
        self.db = db
        self._sync_factory = sync_factory or ResearchTemporalSync
        self._enabled = enabled

    def enabled(self) -> bool:
        return self._enabled()

    def _rows(self, tenant_id: str, brand_id: str, source_ids: list[str] | None) -> list[dict[str, Any]]:
        from sqlalchemy import text

        with self.db.scoped(tenant_id, brand_id) as conn:
            if source_ids is None:
                rows = conn.execute(text(f"SELECT {SOURCE_COLUMNS} FROM research_sources WHERE tenant_id=:t AND "
                                         "brand_id=:b ORDER BY created_at LIMIT 2000"),
                                    {"t": tenant_id, "b": brand_id}).mappings().all()
            else:
                rows = conn.execute(text(f"SELECT {SOURCE_COLUMNS} FROM research_sources WHERE tenant_id=:t AND "
                                         "brand_id=:b AND source_id = ANY(CAST(:ids AS uuid[]))"),
                                    {"t": tenant_id, "b": brand_id, "ids": list(source_ids)}).mappings().all()
        return [dict(r) for r in rows]

    def _record(self, tenant_id: str, brand_id: str, results: list[dict[str, Any]]) -> None:
        from sqlalchemy import text

        now = datetime.now(UTC)
        with self.db.scoped(tenant_id, brand_id) as conn:
            for r in results:
                conn.execute(text("UPDATE research_sources SET schedule_state=:st, schedule_error=:e, "
                                  "schedule_synced_at=:now WHERE source_id=:s AND tenant_id=:t AND brand_id=:b"),
                             {"st": r["state"], "e": r.get("error"), "now": now, "s": r["source_id"],
                              "t": tenant_id, "b": brand_id})

    def sync(self, tenant_id: str, brand_id: str, source_ids: list[str]) -> list[dict[str, Any]]:
        """Apply the desired state of each source to Temporal and record the outcome on the row. Never raises:
        an unreachable Temporal leaves ``schedule_state=error`` (repaired by ``reconcile``)."""
        rows = self._rows(tenant_id, brand_id, source_ids)
        if not rows:
            return []
        if not self.enabled():
            out = [{"source_id": str(r["source_id"]), "action": "none", "state": "sync_disabled", "error": None}
                   for r in rows]
            self._record(tenant_id, brand_id, out)
            return out

        async def go(s: ResearchTemporalSync) -> list[dict[str, Any]]:
            res = []
            for r in rows:
                try:
                    action, state = await s.apply(r)
                    res.append({"source_id": str(r["source_id"]), "action": action, "state": state, "error": None})
                except Exception as e:  # noqa: BLE001 - recorded (names only) and reconciled later
                    res.append({"source_id": str(r["source_id"]), "action": "error", "state": "error",
                                "error": type(e).__name__})
            return res

        try:
            out = _run(go, self._sync_factory())
        except Exception as e:  # noqa: BLE001 - Temporal unreachable: every row is left for reconcile
            out = [{"source_id": str(r["source_id"]), "action": "error", "state": "error",
                    "error": type(e).__name__} for r in rows]
        self._record(tenant_id, brand_id, out)
        return out

    def status(self, tenant_id: str, brand_id: str, source_id: str) -> dict[str, Any] | None:
        from brain_nexus.core.contracts import format_utc

        rows = self._rows(tenant_id, brand_id, [source_id])
        if not rows:
            return None
        r = rows[0]
        temporal: dict[str, Any] | None = None
        if self.enabled():
            try:
                temporal = _run(lambda s: s.describe(tenant_id, str(r["source_id"])), self._sync_factory())
            except Exception as e:  # noqa: BLE001 - unknown is reported, never invented
                temporal = {"temporal_schedule_id": temporal_schedule_id(tenant_id, str(r["source_id"])),
                            "state": "unknown", "error": type(e).__name__, "next_action_times": [],
                            "recent_actions": [], "num_actions": None, "task_queue": None, "note": None}
        return {"source_id": str(r["source_id"]),
                "temporal_schedule_id": temporal_schedule_id(tenant_id, str(r["source_id"])),
                "desired_state": desired_state(r), "recorded_state": r["schedule_state"],
                "schedule_error": r["schedule_error"],
                "schedule_synced_at": format_utc(r["schedule_synced_at"]) if r["schedule_synced_at"] else None,
                "interval_seconds": interval_seconds(r), "sandbox_cadence": bool(r.get("sandbox_interval_seconds")),
                "sync_enabled": self.enabled(), "temporal": temporal, "synthetic": r["collector"] == "fixture"}

    def reconcile(self, tenant_id: str, brand_id: str) -> dict[str, Any]:
        """Repair drift for one brand: every row is re-applied and every research schedule of this client whose memo
        names this brand but which has no live row is deleted (orphan)."""
        rows = self._rows(tenant_id, brand_id, None)
        report: dict[str, Any] = {"created": 0, "updated": 0, "deleted": 0, "absent": 0, "errors": 0, "items": [],
                                  "sync_enabled": self.enabled()}
        if not self.enabled():
            out = [{"source_id": str(r["source_id"]), "action": "none", "state": "sync_disabled", "error": None}
                   for r in rows]
            self._record(tenant_id, brand_id, out)
            report["items"] = out
            return report

        async def go(s: ResearchTemporalSync) -> list[dict[str, Any]]:
            res, live = [], set()
            for r in rows:
                sid = str(r["source_id"])
                try:
                    action, state = await s.apply(r)
                except Exception as e:  # noqa: BLE001
                    res.append({"source_id": sid, "action": "error", "state": "error", "error": type(e).__name__})
                    continue
                res.append({"source_id": sid, "action": action, "state": state, "error": None})
                if state != "absent":
                    live.add(sid)
            for sid in sorted(await s.list_brand(tenant_id, brand_id) - live):
                if await s.remove(tenant_id, sid):
                    res.append({"source_id": sid, "action": "deleted", "state": "absent", "error": None,
                                "orphan": True})
            return res

        try:
            out = _run(go, self._sync_factory())
        except Exception as e:  # noqa: BLE001
            out = [{"source_id": str(r["source_id"]), "action": "error", "state": "error",
                    "error": type(e).__name__} for r in rows]
        known = {str(r["source_id"]) for r in rows}
        self._record(tenant_id, brand_id, [x for x in out if x["source_id"] in known and not x.get("orphan")])
        for x in out:
            if x["action"] in ("created", "updated", "deleted", "absent"):
                report[x["action"]] += 1
            elif x["action"] == "error":
                report["errors"] += 1
            x.setdefault("orphan", False)
        report["items"] = out
        return report


# ---- worker side --------------------------------------------------------------------------------------------------
SYSTEM_ACTOR = "system:research-scheduler"


class ResearchSchedulerActivities:
    """The fire activity. ``db_factory`` returns the application-role ``Database`` (never a privileged role)."""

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
    def fire(self, req: ResearchFireRequest) -> ResearchFireResult:
        from temporalio.exceptions import ApplicationError

        from brain_nexus.sandbox.intelligence_collect import CollectionRefused, CollectionRunner

        try:
            slot = datetime.fromisoformat(req.slot.replace("Z", "+00:00")).astimezone(UTC)
            temporal_schedule_id(req.tenant_id, req.source_id)
            if not _BRAND.match(req.brand_id or ""):
                raise ValueError("brand_id")
        except (ValueError, TypeError, AttributeError):
            raise ApplicationError("tenant_id, brand_id, source_id and slot must be well formed",
                                   type="INPUT_INVALID", non_retryable=True) from None
        key = f"sched:{uuid.UUID(req.source_id)}:{slot.strftime('%Y-%m-%dT%H:%M:%SZ')}"
        try:
            run = CollectionRunner(self.db()).run(
                tenant_id=req.tenant_id, brand_id=req.brand_id, source_id=req.source_id, mode="incremental",
                trigger="schedule", actor_id=SYSTEM_ACTOR, idempotency_key=key,
                temporal_workflow_id=req.workflow_id)
        except CollectionRefused as e:  # paused / revoked / errored / manual / missing: nothing collected
            return ResearchFireResult(outcome="refused", slot=req.slot, reason=e.code)
        outcome = "duplicate" if run.get("duplicate") else ("collected" if run.get("status") == "completed"
                                                            else "failed")
        return ResearchFireResult(outcome=outcome, slot=req.slot, reason=run.get("error_code"),
                                  collection_id=str(run.get("collection_id")), status=run.get("status"),
                                  new_count=int(run.get("new_count") or 0),
                                  duplicate_count=int(run.get("duplicate_count") or 0),
                                  rejected_count=int(run.get("rejected_count") or 0),
                                  quarantined_count=int(run.get("quarantined_count") or 0),
                                  synthetic=bool(run.get("synthetic", True)))


ACTIVITY_NAMES = frozenset({FIRE_ACTIVITY})
WORKFLOW_NAMES = frozenset({WORKFLOW_NAME})

__all__ = ["ACTIVITY_NAMES", "FIRE_ACTIVITY", "PREFIX", "ResearchCollectionScheduleWorkflow", "ResearchFireInput",
           "ResearchFireRequest", "ResearchFireResult", "ResearchSchedulerActivities", "ResearchSchedules",
           "ResearchTemporalSync", "WORKFLOW_NAME", "WORKFLOW_NAMES", "build_schedule", "desired_state",
           "interval_seconds", "parse_temporal_schedule_id", "sync_enabled", "temporal_schedule_id"]
