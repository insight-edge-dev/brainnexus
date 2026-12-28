"""Mission 43 (OP-12; PROPOSED beyond RC4; sandbox, pre-T00): durable execution of queued automation runs on Temporal.

``AutomationRunWorkflow`` executes one queued run (an event or an accepted content request) and, when it fails, waits
and runs the next attempt the automation's failure policy allows. With ``resume`` it continues a run after a person
decided on its content (``continuation``). ``retry_failed`` is the same wait-and-retry step for
``AutomationScheduleWorkflow``. The waits are Temporal timers: they survive a worker restart. The activities run on the
scheduler queue, so a run never takes the slots its own activities need.

Module-level imports are stdlib + temporalio + the schedule module only: the workflow sandbox re-imports this module.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy

WORKFLOW_NAME = "AutomationRunWorkflow"
RUN_ACTIVITY = "automation_execute_run"
EVENT_ACTIVITY = "automation_queue_event"
PRODUCTION_ACTIVITY = "production_execute_run"  # Mission 44
CONTINUE_ACTIVITY = "automation_continue_run"
BUSY = "CONCURRENCY_LIMIT"
HEARTBEAT = timedelta(seconds=60)  # a dead worker is noticed after this, not after the whole time limit (Mission 44, D-43)


@dataclass
class RunInput:
    tenant_id: str
    run_id: str
    resume: bool = False  # True: a person decided on the run's content; continue it
    kind: str = "automation"  # Mission 44: "production" = a production run a person accepted (run_id is its id)
    brand_id: str = ""


@dataclass
class RunRequest:
    tenant_id: str
    run_id: str
    retry: bool = False  # True: create and execute the next attempt of this failed run
    brand_id: str = ""


@dataclass
class RunResult:
    run_id: str
    status: str
    error_code: str | None = None
    attempt: int = 1
    retry_in_s: int | None = None
    synthetic: bool = True
    published: bool = False


@dataclass
class EventInput:
    tenant_id: str
    event: str
    reference: str
    source_id: str | None = None


def _policy() -> RetryPolicy:
    return RetryPolicy(initial_interval=timedelta(seconds=2), backoff_coefficient=2.0,
                       maximum_interval=timedelta(seconds=60), maximum_attempts=20,
                       non_retryable_error_types=["INPUT_INVALID"])


async def execute_run(req: RunRequest, queue: str) -> RunResult:
    return await workflow.execute_activity(RUN_ACTIVITY, req, result_type=RunResult, task_queue=queue,
                                           start_to_close_timeout=timedelta(hours=1), heartbeat_timeout=HEARTBEAT,
                                           retry_policy=_policy())


async def retry_failed(tenant_id: str, run_id: str, delay_s: int, queue: str) -> RunResult:
    """Wait and execute the next attempts until one does not fail or the policy allows no more."""
    while True:
        await workflow.sleep(timedelta(seconds=delay_s))
        out = await execute_run(RunRequest(tenant_id, run_id, retry=True), queue)
        if out.retry_in_s is None:
            return out
        run_id, delay_s = out.run_id, out.retry_in_s


@workflow.defn(name=WORKFLOW_NAME)
class AutomationRunWorkflow:
    @workflow.run
    async def run(self, inp: RunInput) -> RunResult:
        queue = f"{workflow.info().task_queue}-scheduler"
        if inp.kind == "production":
            return await workflow.execute_activity(
                PRODUCTION_ACTIVITY, RunRequest(inp.tenant_id, inp.run_id, brand_id=inp.brand_id), result_type=RunResult,
                task_queue=queue, start_to_close_timeout=timedelta(hours=1), heartbeat_timeout=timedelta(seconds=60),
                retry_policy=_policy())
        if inp.resume:
            return await workflow.execute_activity(
                CONTINUE_ACTIVITY, RunRequest(inp.tenant_id, inp.run_id), result_type=RunResult,
                task_queue=f"{workflow.info().task_queue}-approvals",  # Mission 45 (T09): a slot no waiting run can take
                start_to_close_timeout=timedelta(minutes=30), heartbeat_timeout=HEARTBEAT, retry_policy=_policy())
        out = await execute_run(RunRequest(inp.tenant_id, inp.run_id), queue)
        return out if out.retry_in_s is None else await retry_failed(inp.tenant_id, out.run_id, out.retry_in_s, queue)


async def start_event_runs(inp: EventInput, core_queue: str) -> int:
    """Inside a workflow: queue the event's runs, then one abandoned child workflow per new run."""
    out: dict[str, Any] = await workflow.execute_activity(
        EVENT_ACTIVITY, inp, task_queue=f"{core_queue}-scheduler", start_to_close_timeout=timedelta(minutes=2),
        retry_policy=RetryPolicy(maximum_attempts=5, non_retryable_error_types=["INPUT_INVALID"]))
    for rid in out["run_ids"]:
        try:
            await workflow.start_child_workflow(WORKFLOW_NAME, RunInput(inp.tenant_id, rid),
                                                id=workflow_id(inp.tenant_id, rid),
                                                parent_close_policy=workflow.ParentClosePolicy.ABANDON,
                                                execution_timeout=timedelta(hours=4))
        except Exception as e:  # noqa: BLE001 - only "already started" is expected; anything else fails the task
            if type(e).__name__ != "WorkflowAlreadyStartedError":
                raise
    return len(out["run_ids"])


def workflow_id(tenant_id: str, run_id: str, resume: bool = False) -> str:
    return f"bn-autorun-{tenant_id}-{run_id}" + ("-decided" if resume else "")


def start_run_workflow(tenant_id: str, run_id: str, *, resume: bool = False, kind: str = "automation",
                       brand_id: str = "") -> str | None:
    """From the API: hand a queued run (``resume``: a decided one; ``kind="production"``: an accepted production run) to
    Temporal. None when the sync is off or Temporal is unreachable: the run stays queued and the scheduler tick (a
    production run: the core worker's relay) takes it."""
    import asyncio

    from brain_nexus.workflows.automation import temporal_schedules as TS

    if not TS.scheduler_config().sync_enabled:
        return None

    async def go() -> str:
        from temporalio.exceptions import WorkflowAlreadyStartedError

        sync = TS.TemporalScheduleSync()
        wid = workflow_id(tenant_id, run_id, resume) if kind == "automation" else f"bn-production-{tenant_id}-{run_id}"
        try:
            await (await sync.client()).start_workflow(WORKFLOW_NAME, RunInput(tenant_id, run_id, resume, kind, brand_id), id=wid,
                                                       task_queue=sync.core_queue, execution_timeout=timedelta(hours=4))
        except WorkflowAlreadyStartedError:
            pass
        return wid

    try:
        return asyncio.run(go())
    except Exception:  # noqa: BLE001 - reported to the caller as "not started"; the queued run is never lost
        return None


class AutomationRunActivities:
    """Uses the scheduler host (service + in-process app) of ``AutomationSchedulerActivities``."""

    def __init__(self, scheduler: Any):
        self._scheduler = scheduler

    def _store(self) -> tuple[Any, Any]:
        from brain_nexus.workflows.automation.store import AutomationStore

        h = self._scheduler.host()
        return h, AutomationStore(h.svc.db, h.svc.settings)

    @activity.defn(name=EVENT_ACTIVITY)
    def queue_event(self, inp: EventInput) -> dict[str, Any]:
        from temporalio.exceptions import ApplicationError

        from brain_nexus.workflows.automation import events as EV
        from brain_nexus.workflows.automation.routing import EVENTS

        if inp.event not in EVENTS:
            raise ApplicationError("unknown event", type="INPUT_INVALID", non_retryable=True)
        out = EV.queue_event(self._store()[1], inp.tenant_id, inp.event, inp.reference, source_id=inp.source_id)
        return {"run_ids": [r["run_id"] for r in out["runs"] if r["status"] == "queued"], "refused": out["refused"]}

    @activity.defn(name=RUN_ACTIVITY)
    def execute(self, req: RunRequest) -> RunResult:
        from brain_nexus.workflows.media_activities import _heartbeat_while

        again = int(activity.info().attempt or 1) > 1
        return _heartbeat_while(lambda: self._execute(req, again), 5.0, {"run_id": req.run_id})

    def _execute(self, req: RunRequest, again: bool) -> RunResult:
        import uuid

        from sqlalchemy import text
        from temporalio.exceptions import ApplicationError

        from brain_nexus.core.clients import ClientError
        from brain_nexus.core.spending_budgets import WAIT
        from brain_nexus.core.work_control import PAUSED, TAKEN_OVER
        from brain_nexus.workflows.automation import events as EV
        from brain_nexus.workflows.automation.execution import RunBusy, runner_executor
        from brain_nexus.workflows.automation.runner_identity import runner_principal

        h, store = self._store()
        rid = str(uuid.UUID(req.run_id))
        try:
            if req.retry:
                nxt = EV.next_attempt(store, req.tenant_id, rid)
                if nxt is None:
                    return RunResult(rid, "failed", "NO_ATTEMPT_LEFT")
                rid = str(nxt["run_id"])
            with store.db.scoped(req.tenant_id) as conn:
                r = conn.execute(text("SELECT * FROM automation_runs WHERE tenant_id=:t AND run_id=:r"),
                                 {"t": req.tenant_id, "r": rid}).mappings().first()
            if r is None:
                raise ApplicationError("run not found", type="INPUT_INVALID", non_retryable=True)
            out = dict(r)
            go_on = again and r["status"] == "running"  # the worker of the earlier attempt died in the middle of it
            if r["status"] != "queued" and not go_on:  # an earlier attempt of this activity ended the run: finish what follows it
                from brain_nexus.workflows.automation.after_run import finish

                finish(store, req.tenant_id, rid)
            if r["status"] == "queued" or go_on:
                p = runner_principal(req.tenant_id, r["brand_id"], f"run:{rid}")
                with runner_executor(h.svc, h.app, p, f"run-{rid[:8]}") as executor:
                    out = store.execute(p, req.tenant_id, rid, executor, durable=True, resume=go_on)
        except RunBusy as e:
            raise ApplicationError(str(e), type="RUN_BUSY") from None
        except ClientError as e:  # suspended, taken over, switched off, over budget: nothing runs, and it says why
            return RunResult(rid, "refused", e.code)
        if out["status"] == "queued" and out.get("error_code") in (PAUSED, TAKEN_OVER, WAIT):
            return RunResult(rid, "queued", out["error_code"])  # Mission 45: whoever ends the stop hands it over again; 47: the budget check
        if out["status"] == "queued":  # the client's concurrency limit: free this slot and try again
            raise ApplicationError("the client's concurrent-run limit is reached", type=BUSY)
        return RunResult(rid, out["status"], out.get("error_code"), int(out.get("attempt") or 1),
                         EV.retry_delay(out) if out["status"] == "failed" else None)


    @activity.defn(name=CONTINUE_ACTIVITY)
    def continue_decided(self, req: RunRequest) -> RunResult:
        from brain_nexus.workflows.media_activities import _heartbeat_while

        return _heartbeat_while(lambda: self._continue(req), 5.0, {"run_id": req.run_id})

    def _continue(self, req: RunRequest) -> RunResult:
        from brain_nexus.core.clients import ClientError
        from brain_nexus.workflows.automation.continuation import continue_run

        h, store = self._store()
        try:
            out = continue_run(h.svc, h.app, store, req.tenant_id, req.run_id)
        except ClientError as e:  # suspended or switched off: the run keeps waiting and a later run sweeps it up
            return RunResult(req.run_id, "refused", e.code)
        return RunResult(out["run_id"], out["status"], out["reason"])

    @activity.defn(name=PRODUCTION_ACTIVITY)
    def execute_production(self, req: RunRequest) -> RunResult:
        """Mission 44: carry out a production run a person accepted (``production_b9c_handover``)."""
        from temporalio.exceptions import ApplicationError

        from brain_nexus.agents.central_brain import production_b9c_handover as HO
        from brain_nexus.agents.central_brain.production_b9c import ProductionError
        from brain_nexus.workflows.media_activities import _heartbeat_while

        def go() -> dict[str, Any]:
            h = self._scheduler.host()
            return HO.execute(h.svc, h.app, req.tenant_id, req.brand_id, req.run_id)

        try:
            out = _heartbeat_while(go, 5.0, {"run_id": req.run_id})
        except ProductionError as e:
            if e.status == 404:
                raise ApplicationError("run not found", type="INPUT_INVALID", non_retryable=True) from None
            raise ApplicationError(e.message, type=e.code) from None  # RUN_BUSY: another process works on it
        return RunResult(req.run_id, str(out["run_status"] or out["status"]), out.get("error_code"))


ACTIVITY_NAMES = frozenset({RUN_ACTIVITY, EVENT_ACTIVITY, CONTINUE_ACTIVITY, PRODUCTION_ACTIVITY})
WORKFLOW_NAMES = frozenset({WORKFLOW_NAME})

__all__ = ["ACTIVITY_NAMES", "AutomationRunActivities", "AutomationRunWorkflow", "EventInput", "RunInput", "RunRequest",
           "RunResult", "WORKFLOW_NAME", "WORKFLOW_NAMES", "retry_failed", "start_event_runs", "start_run_workflow",
           "workflow_id"]
