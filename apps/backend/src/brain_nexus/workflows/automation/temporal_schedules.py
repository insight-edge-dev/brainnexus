"""Durable automation scheduling on Temporal Schedules (Mission 38 lane A; sandbox, pre-T00; PROPOSED beyond RC4).

Temporal is the sole durable scheduler: every active ``automation_schedules`` row has exactly one Temporal Schedule
with the deterministic id ``bn-auto-<tenant>-<schedule uuid>``. Its action starts ``AutomationScheduleWorkflow`` on
the **core** task queue (registered by ``worker_main --role core``). The workflow runs one activity,
``automation_fire_schedule``, which calls ``AutomationStore.fire`` for exactly that tenant, schedule and slot: the
same guards and the same ``sched:<schedule_id>:<UTC slot>`` idempotency key as the API tick, so a Temporal retry, a
duplicate fire or a concurrent API tick can never execute a slot twice (UNIQUE per tenant + row locks).

Slot arithmetic stays in ``schedule.py`` (single source of truth, DST rules tested there). Temporal calendar specs in
an IANA zone **skip** a wall-clock time inside a spring-forward gap and fire **twice** in a fall-back overlap, which
contradicts our rules (gap -> first valid instant after it; overlap -> once, first occurrence). So the Temporal spec
is *materialized*: the next ``WINDOW_SLOTS`` slots (at most ``WINDOW_DAYS`` ahead) computed by ``schedule.py``, each
as an exact UTC calendar entry. Every fire re-materializes the window (rolling), and ``reconcile`` repairs it.
``sandbox_interval`` (30/60 s test cadence) maps to a Temporal interval spec: both are epoch-aligned, so identical.

Policies: ``missed_policy`` -> catchup window (``skip``: 15 min = the tick tolerance; ``run_once``: 7 days, and the
activity runs only the most recent missed slot, recording earlier ones as ``SUPERSEDED_BY_LATER_SLOT``).
``overlap_policy`` ``skip | buffer_one | cancel_other`` -> ``ScheduleOverlapPolicy`` SKIP / BUFFER_ONE / CANCEL_OTHER.
DB ``paused`` (or a paused automation) -> Temporal schedule paused; archived -> Temporal schedule deleted.

Nothing here publishes, spends or calls a real provider: execution is the mock production-run pipeline, every
publication stays PREPARED_HELD and ``production_enabled`` is pinned false in the database.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy

PREFIX = "bn-auto"
WORKFLOW_NAME = "AutomationScheduleWorkflow"
FIRE_ACTIVITY = "automation_fire_schedule"
SCHEDULER_QUEUE_SUFFIX = "-scheduler"
APPROVALS_QUEUE_SUFFIX = "-approvals"  # Mission 45 (T09): its own slots, so long runs never hold up what follows a decision


def scheduler_queue_for(core_queue: str) -> str:
    """The queue the fire activity runs on: its own slot pool, so a fire (which waits for the whole automation run)
    can never take the slots the run's Central Brain / media activities need on the core queue (Mission 38 fix)."""
    return f"{core_queue}{SCHEDULER_QUEUE_SUFFIX}"
WINDOW_SLOTS = 48
WINDOW_DAYS = 35
# Mission 40 PB: the fire activity's retry bound. TENANT_BUSY (another fire of the same client is running) retries
# within it with its own delay (``next_retry_delay``) and gives up as DEFERRED_TENANT_BUSY at
# ``BN_SCHEDULER_TENANT_BUSY_ATTEMPTS`` (<= this bound); other errors back off 2 s doubling, at most 60 s apart.
FIRE_MAX_ATTEMPTS = 10
TENANT_BUSY = "TENANT_BUSY"
SKIP_CATCHUP = timedelta(minutes=15)
RUN_ONCE_CATCHUP = timedelta(days=7)
_TENANT = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
_SUFFIX = re.compile(r"-(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)$")


# ---- configuration ------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class SchedulerConfig:
    sync_enabled: bool
    max_consecutive_failures: int
    connect_timeout_s: float
    core_queue: str


def scheduler_config(get: Callable[[str], str | None] = os.environ.get) -> SchedulerConfig:
    """``BN_AUTOMATION_TEMPORAL_SYNC`` (default on, except ``BN_ENV=test`` where tests opt in),
    ``BN_AUTOMATION_MAX_CONSECUTIVE_FAILURES`` (1..20, default 3), ``BN_AUTOMATION_TEMPORAL_TIMEOUT_S`` (1..60, 5)."""
    from brain_nexus.config.environment import canonical_env
    from brain_nexus.config.settings import load_worker_config

    env = canonical_env(get("BN_ENV"))
    raw = (get("BN_AUTOMATION_TEMPORAL_SYNC") or "").strip().lower()
    sync = raw in ("1", "true", "on", "yes") if raw else env != "test"
    try:
        n = int(get("BN_AUTOMATION_MAX_CONSECUTIVE_FAILURES") or 3)
    except ValueError:
        n = 3
    try:
        t = float(get("BN_AUTOMATION_TEMPORAL_TIMEOUT_S") or 5)
    except ValueError:
        t = 5.0
    return SchedulerConfig(sync_enabled=sync, max_consecutive_failures=min(20, max(1, n)),
                           connect_timeout_s=min(60.0, max(1.0, t)),
                           core_queue=load_worker_config(get, for_api=False).core_queue)


# ---- ids and specs (pure) -----------------------------------------------------------------------------------------
def temporal_schedule_id(tenant_id: str, schedule_id: str) -> str:
    if not _TENANT.match(tenant_id or ""):
        raise ValueError("tenant_id is not a client slug")
    return f"{PREFIX}-{tenant_id}-{uuid.UUID(str(schedule_id))}"


def parse_temporal_schedule_id(tsid: str, tenant_id: str) -> str | None:
    """The schedule uuid if ``tsid`` is one of ``tenant_id``'s automation schedules, else ``None``."""
    head = f"{PREFIX}-{tenant_id}-"
    if not tsid.startswith(head):
        return None
    rest = tsid[len(head):]
    try:
        return str(uuid.UUID(rest)) if len(rest) == 36 else None
    except ValueError:
        return None


def scheduled_time_from_workflow_id(workflow_id: str) -> datetime | None:
    """Temporal names a scheduled run ``<action workflow id>-<nominal time RFC 3339 UTC>``."""
    m = _SUFFIX.search(workflow_id or "")
    if not m:
        return None
    return datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).astimezone(timezone.utc)


def materialized_slots(kind: str, spec: dict[str, Any], tz: str, now: datetime) -> list[datetime]:
    from brain_nexus.workflows.automation import schedule as S

    return S.slots_between(kind, spec, tz, now, now + timedelta(days=WINDOW_DAYS))[:WINDOW_SLOTS]


def _as_dt(v: Any) -> Any:
    if isinstance(v, str):
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    return v


def build_spec(row: dict[str, Any], now: datetime):
    from temporalio.client import ScheduleCalendarSpec, ScheduleIntervalSpec, ScheduleRange, ScheduleSpec

    spec = row["spec"] if isinstance(row["spec"], dict) else json.loads(row["spec"])
    if row["kind"] == "sandbox_interval":
        return ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(seconds=int(spec["every_seconds"])))])
    cals = []
    for s in materialized_slots(row["kind"], spec, row["timezone"], now):
        u = s.astimezone(timezone.utc)
        cals.append(ScheduleCalendarSpec(
            second=[ScheduleRange(u.second)], minute=[ScheduleRange(u.minute)], hour=[ScheduleRange(u.hour)],
            day_of_month=[ScheduleRange(u.day)], month=[ScheduleRange(u.month)], year=[ScheduleRange(u.year)],
            day_of_week=[ScheduleRange(0, 6)]))
    return ScheduleSpec(calendars=cals, time_zone_name="UTC")


def definition_sha(row: dict[str, Any], core_queue: str) -> str:
    spec = row["spec"] if isinstance(row["spec"], dict) else json.loads(row["spec"])
    material = {"kind": row["kind"], "spec": spec, "tz": row["timezone"], "missed": row["missed_policy"],
                "overlap": row.get("overlap_policy") or "skip", "queue": core_queue}
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()[:16]


def desired_paused(row: dict[str, Any], automation_status: str) -> bool:
    return row["status"] != "active" or automation_status != "active"


def build_schedule(row: dict[str, Any], *, automation_status: str, core_queue: str, now: datetime):
    from temporalio.client import (Schedule, ScheduleActionStartWorkflow, ScheduleOverlapPolicy, SchedulePolicy,
                                   ScheduleState)

    overlap = {"skip": ScheduleOverlapPolicy.SKIP, "buffer_one": ScheduleOverlapPolicy.BUFFER_ONE,
               "cancel_other": ScheduleOverlapPolicy.CANCEL_OTHER}[row.get("overlap_policy") or "skip"]
    catchup = RUN_ONCE_CATCHUP if row["missed_policy"] == "run_once" else SKIP_CATCHUP
    tsid = temporal_schedule_id(row["tenant_id"], str(row["schedule_id"]))
    action = ScheduleActionStartWorkflow(
        WORKFLOW_NAME, ScheduleFireInput(tenant_id=row["tenant_id"], schedule_id=str(row["schedule_id"])),
        id=tsid, task_queue=core_queue, execution_timeout=timedelta(hours=2))
    note = f"bn-def:{definition_sha(row, core_queue)} v{row['version']} synthetic"
    return Schedule(action=action, spec=build_spec(row, now),
                    policy=SchedulePolicy(overlap=overlap, catchup_window=catchup),
                    state=ScheduleState(note=note, paused=desired_paused(row, automation_status)))


# ---- workflow ---------------------------------------------------------------------------------------------------
@dataclass
class ScheduleFireInput:
    tenant_id: str
    schedule_id: str


@dataclass
class ScheduleFireRequest:
    tenant_id: str
    schedule_id: str
    slot: str  # ISO-8601 UTC nominal time of this fire
    workflow_id: str
    source: str = "temporal"


@dataclass
class ScheduleFireResult:
    outcome: str
    slot: str
    reason: str | None = None
    run_id: str | None = None
    run_status: str | None = None
    escalated: bool = False
    synced: str | None = None
    synthetic: bool = True
    published: bool = False
    detail: dict[str, Any] = field(default_factory=dict)


@workflow.defn(name=WORKFLOW_NAME)
class AutomationScheduleWorkflow:
    @workflow.run
    async def run(self, inp: ScheduleFireInput) -> ScheduleFireResult:
        info = workflow.info()
        slot = scheduled_time_from_workflow_id(info.workflow_id)
        if slot is None:  # started outside a schedule (e.g. by hand): its own start time is the slot
            slot = workflow.now().astimezone(timezone.utc).replace(microsecond=0)
        req = ScheduleFireRequest(tenant_id=inp.tenant_id, schedule_id=inp.schedule_id, slot=slot.isoformat(),
                                  workflow_id=info.workflow_id)
        out = await workflow.execute_activity(
            FIRE_ACTIVITY, req, result_type=ScheduleFireResult, start_to_close_timeout=timedelta(hours=1),
            heartbeat_timeout=timedelta(seconds=60),
            task_queue=scheduler_queue_for(info.task_queue),
            retry_policy=RetryPolicy(initial_interval=timedelta(seconds=2), backoff_coefficient=2.0,
                                     maximum_interval=timedelta(seconds=60), maximum_attempts=FIRE_MAX_ATTEMPTS,
                                     non_retryable_error_types=["INPUT_INVALID"]))
        # Mission 43: the automation's own failure policy (bounded attempts, durable wait)
        delay = out.detail.get("retry_in_s")
        if delay and out.run_id and workflow.patched("m43-failure-policy"):
            from brain_nexus.workflows.automation.runs import retry_failed

            last = await retry_failed(inp.tenant_id, out.run_id, int(delay), scheduler_queue_for(info.task_queue))
            out.detail["retried"] = {"run_id": last.run_id, "status": last.status, "attempt": last.attempt}
        return out


# ---- Temporal client side ----------------------------------------------------------------------------------------
class TemporalScheduleSync:
    """Create / update / pause / delete / describe the Temporal Schedules of one client. Idempotent."""

    def __init__(self, connect: Callable[[], Any] | None = None, *, core_queue: str | None = None,
                 timeout_s: float | None = None):
        cfg = scheduler_config()
        self._connect = connect
        self.core_queue = core_queue or cfg.core_queue
        self.timeout_s = timeout_s or cfg.connect_timeout_s
        self._client: Any = None

    async def client(self) -> Any:
        if self._client is None:
            if self._connect is not None:
                self._client = await asyncio.wait_for(self._connect(), self.timeout_s)
            else:
                from brain_nexus.workflows.worker import connect

                self._client = await asyncio.wait_for(connect(), self.timeout_s)
        return self._client

    async def _describe(self, tsid: str) -> Any:
        from temporalio.service import RPCError, RPCStatusCode

        c = await self.client()
        try:
            return await c.get_schedule_handle(tsid).describe()
        except RPCError as e:
            if e.status == RPCStatusCode.NOT_FOUND:
                return None
            raise

    async def apply(self, row: dict[str, Any], automation_status: str, now: datetime | None = None) -> tuple[str, str]:
        """Bring Temporal in line with one DB row. Returns ``(action, state)``; state is synced|paused|absent."""
        from temporalio.client import ScheduleAlreadyRunningError, ScheduleUpdate

        now = now or datetime.now(timezone.utc)
        tsid = temporal_schedule_id(row["tenant_id"], str(row["schedule_id"]))
        c = await self.client()
        if row["status"] == "archived" or automation_status == "archived":
            return ("deleted" if await self.remove(row["tenant_id"], str(row["schedule_id"])) else "absent"), "absent"
        sched = build_schedule(row, automation_status=automation_status, core_queue=self.core_queue, now=now)
        h = c.get_schedule_handle(tsid)
        try:
            await c.create_schedule(tsid, sched)
            action = "created"
        except ScheduleAlreadyRunningError:
            await h.update(lambda _inp: ScheduleUpdate(schedule=sched))
            action = "updated"
        desc = await h.describe()
        want = sched.state.paused
        if desc.schedule.state.paused != want:  # update() may not apply the paused flag: set it explicitly
            await (h.pause(note=sched.state.note) if want else h.unpause(note=sched.state.note))
        return action, ("paused" if want else "synced")

    async def remove(self, tenant_id: str, schedule_id: str) -> bool:
        from temporalio.service import RPCError, RPCStatusCode

        c = await self.client()
        try:
            await c.get_schedule_handle(temporal_schedule_id(tenant_id, schedule_id)).delete()
            return True
        except RPCError as e:
            if e.status == RPCStatusCode.NOT_FOUND:
                return False
            raise

    async def describe(self, tenant_id: str, schedule_id: str) -> dict[str, Any]:
        tsid = temporal_schedule_id(tenant_id, schedule_id)
        d = await self._describe(tsid)
        if d is None:
            return {"temporal_schedule_id": tsid, "state": "absent", "next_action_times": [], "recent_actions": []}
        from brain_nexus.core.contracts import format_utc

        info, sch = d.info, d.schedule
        return {"temporal_schedule_id": tsid, "state": "paused" if sch.state.paused else "present",
                "note": sch.state.note, "overlap_policy": sch.policy.overlap.name.lower(),
                "catchup_window_s": sch.policy.catchup_window.total_seconds() if sch.policy.catchup_window else None,
                "task_queue": getattr(sch.action, "task_queue", None),
                "next_action_times": [format_utc(t) for t in info.next_action_times],
                "recent_actions": [{"scheduled_at": format_utc(a.scheduled_at), "started_at": format_utc(a.started_at),
                                    "workflow_id": getattr(a.action, "workflow_id", None)}
                                   for a in info.recent_actions],
                "running_actions": [getattr(r, "workflow_id", None) for r in info.running_actions],
                "num_actions": info.num_actions, "missed_catchup_window": info.num_actions_missed_catchup_window,
                "overlap_skipped": info.num_actions_skipped_overlap}

    async def list_tenant(self, tenant_id: str) -> set[str]:
        """Schedule uuids of this client present in Temporal (visibility: eventually consistent)."""
        c = await self.client()
        out: set[str] = set()
        async for s in await c.list_schedules():
            sid = parse_temporal_schedule_id(s.id, tenant_id)
            if sid:
                out.add(sid)
        return out


def _run(coro_factory: Callable[[TemporalScheduleSync], Any], sync: TemporalScheduleSync | None = None) -> Any:
    s = sync or TemporalScheduleSync()

    async def go() -> Any:
        return await coro_factory(s)

    return asyncio.run(go())


def sync_rows(rows: list[tuple[dict[str, Any], str]], *, sync: TemporalScheduleSync | None = None,
              now: datetime | None = None) -> list[dict[str, Any]]:
    """Apply each ``(schedule row, automation status)``. Errors are returned per row (names/codes only)."""
    async def go(s: TemporalScheduleSync) -> list[dict[str, Any]]:
        out = []
        for r, ast in rows:
            try:
                action, state = await s.apply(r, ast, now)
                out.append({"schedule_id": str(r["schedule_id"]), "action": action, "state": state, "error": None})
            except Exception as e:  # noqa: BLE001 - recorded on the row (temporal_state=error) and reconciled later
                out.append({"schedule_id": str(r["schedule_id"]), "action": "error", "state": "error",
                            "error": type(e).__name__})
        return out

    try:
        return _run(go, sync)
    except Exception as e:  # noqa: BLE001 - Temporal unreachable: every row is left for reconcile
        return [{"schedule_id": str(r["schedule_id"]), "action": "error", "state": "error",
                 "error": type(e).__name__} for r, _ in rows]


def describe_schedule(tenant_id: str, schedule_id: str, *, sync: TemporalScheduleSync | None = None
                      ) -> dict[str, Any]:
    try:
        return _run(lambda s: s.describe(tenant_id, schedule_id), sync)
    except Exception as e:  # noqa: BLE001 - state unknown is reported, never invented
        return {"temporal_schedule_id": temporal_schedule_id(tenant_id, schedule_id), "state": "unknown",
                "error": type(e).__name__, "next_action_times": [], "recent_actions": []}


def reconcile(tenant_id: str, rows: list[tuple[dict[str, Any], str]], *, sync: TemporalScheduleSync | None = None,
              now: datetime | None = None) -> dict[str, Any]:
    """Repair drift for one client: every DB row is re-applied (missing -> created, stale -> updated, paused/archived
    -> paused/deleted) and every Temporal schedule of this client with no live DB row is deleted."""
    async def go(s: TemporalScheduleSync) -> dict[str, Any]:
        report: dict[str, Any] = {"tenant_id": tenant_id, "created": 0, "updated": 0, "deleted": 0, "absent": 0,
                                  "errors": [], "items": []}
        live = set()
        for r, ast in rows:
            sid = str(r["schedule_id"])
            try:
                action, state = await s.apply(r, ast, now)
            except Exception as e:  # noqa: BLE001
                report["errors"].append({"schedule_id": sid, "error": type(e).__name__})
                report["items"].append({"schedule_id": sid, "action": "error", "state": "error",
                                        "error": type(e).__name__})
                continue
            report[action] = report.get(action, 0) + 1
            report["items"].append({"schedule_id": sid, "action": action, "state": state, "error": None})
            if state != "absent":
                live.add(sid)
        known = {str(r["schedule_id"]) for r, _ in rows}
        for sid in sorted(await s.list_tenant(tenant_id)):
            if sid not in live:
                if await s.remove(tenant_id, sid):
                    report["deleted"] += 1
                    report["items"].append({"schedule_id": sid, "action": "deleted", "state": "absent",
                                            "error": None, "orphan": sid not in known})
        return report

    return _run(go, sync)


# ---- worker side ---------------------------------------------------------------------------------------------------
@dataclass
class SchedulerHost:
    """What the fire activity needs: the sandbox service (DB, settings, Central Brain) and the ASGI app whose
    endpoints the production pipeline calls in-process. The worker's app authenticates **no** bearer token
    (``RefuseBearerAuthenticator``) and is never served over HTTP; only runner workload sessions pass."""
    svc: Any
    app: Any


def build_worker_host() -> SchedulerHost:
    from brain_nexus.app import create_app
    from brain_nexus.config.settings import load_settings
    from brain_nexus.infra.db import Database
    from brain_nexus.sandbox.auth_router import RefuseBearerAuthenticator

    settings = load_settings()
    # signs_in=False: this process has no route to the identity provider and never signs anyone in
    app = create_app(settings=settings, db=Database(settings.app_dsn()), authn=RefuseBearerAuthenticator(),
                     signs_in=False)
    return SchedulerHost(svc=app.state.sandbox, app=app)


class AutomationSchedulerActivities:
    def __init__(self, host_factory: Callable[[], SchedulerHost] = build_worker_host):
        self._factory = host_factory
        self._host: SchedulerHost | None = None

    def host(self) -> SchedulerHost:
        if self._host is None:
            self._host = self._factory()
        return self._host

    @activity.defn(name=FIRE_ACTIVITY)
    def fire(self, req: ScheduleFireRequest) -> ScheduleFireResult:
        from brain_nexus.workflows.media_activities import _heartbeat_while

        info = activity.info()
        return _heartbeat_while(lambda: self._fire(req, info), 5.0, {"schedule_id": req.schedule_id})

    def _fire(self, req: ScheduleFireRequest, info: Any) -> ScheduleFireResult:
        from temporalio.exceptions import ApplicationError

        from brain_nexus.workflows.automation.execution import runner_executor
        from brain_nexus.workflows.automation.store import AutomationStore

        try:
            slot = datetime.fromisoformat(req.slot.replace("Z", "+00:00")).astimezone(timezone.utc)
            temporal_schedule_id(req.tenant_id, req.schedule_id)
        except (ValueError, TypeError):
            raise ApplicationError("tenant_id, schedule_id and slot must be well formed", type="INPUT_INVALID",
                                   non_retryable=True) from None
        from brain_nexus.workflows.automation.store import busy_retry_delay, tenant_busy_policy

        h = self.host()
        store = AutomationStore(h.svc.db, h.svc.settings)
        attempt = max(1, int(info.attempt or 1))
        timing = {"activity_scheduled_at": info.scheduled_time, "activity_started_at": info.started_time,
                  "attempt": attempt}
        # Mission 40 PB: fairness. One running fire per client: a second fire of the same client frees this
        # scheduler slot at once (retryable TENANT_BUSY) and is recorded; the bounded last attempt records
        # DEFERRED_TENANT_BUSY instead of failing, so nothing is dropped silently.
        with store.tenant_fire_lock(req.tenant_id) as free:
            if not free:
                limit, base = tenant_busy_policy()
                limit = min(limit, FIRE_MAX_ATTEMPTS)
                final = attempt >= limit
                delay = busy_retry_delay(attempt, base)
                out = store.record_tenant_busy(req.tenant_id, req.schedule_id, slot, workflow_id=req.workflow_id,
                                               attempt=attempt, max_attempts=limit, retry_in_s=delay, final=final,
                                               timing=timing)
                if not final and out.get("outcome") != "refused":
                    raise ApplicationError("another scheduled fire of this client is running", {"attempt": attempt},
                                           type=TENANT_BUSY, next_retry_delay=timedelta(seconds=delay))
            else:
                out = store.fire(req.tenant_id, req.schedule_id, slot, source=req.source,
                                 workflow_id=req.workflow_id, timing=timing,
                                 lateness_ref=info.scheduled_time if attempt > 1 else None,
                                 executor_factory=lambda p: runner_executor(h.svc, h.app, p,
                                                                            f"sched-{req.schedule_id[:8]}"))
                from brain_nexus.workflows.automation.continuation import sweep

                sweep(h.svc, h.app, store, req.tenant_id)  # Mission 43: decisions nothing continued yet
        return ScheduleFireResult(outcome=out["outcome"], slot=out["slot"], reason=out.get("reason"),
                                  run_id=out.get("run_id"), run_status=out.get("run_status"),
                                  escalated=bool(out.get("escalated")), synced=out.get("synced"),
                                  detail={k: out[k] for k in ("schedule_status", "timing", "attempt", "max_attempts",
                                                              "retry_in_s")
                                          if k in out})


ACTIVITY_NAMES = frozenset({FIRE_ACTIVITY})
WORKFLOW_NAMES = frozenset({WORKFLOW_NAME})

__all__ = ["ACTIVITY_NAMES", "AutomationScheduleWorkflow", "AutomationSchedulerActivities", "FIRE_ACTIVITY",
           "FIRE_MAX_ATTEMPTS", "TENANT_BUSY",
           "SchedulerConfig", "SchedulerHost", "ScheduleFireInput", "ScheduleFireRequest", "ScheduleFireResult",
           "TemporalScheduleSync", "WORKFLOW_NAME", "WORKFLOW_NAMES", "build_schedule", "build_spec",
           "build_worker_host", "describe_schedule", "materialized_slots", "parse_temporal_schedule_id",
           "reconcile", "scheduled_time_from_workflow_id", "scheduler_config", "sync_rows",
           "temporal_schedule_id"]
