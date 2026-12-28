"""Real provider orders on a worker of their own (Mission 44; PROPOSED ADR-0073 and ADR-0076, beyond RC4; pre-T00). A server
starts this worker; each order asks for the approval of two people (``core.generation_activation``).

A production run in ``real`` mode is stored first and handed to the ``generation`` worker. It is the
only worker that holds provider keys; core, media and publisher keep refusing them. ``GenerationRunWorkflow`` has one
activity, ``generation_execute_run``: ``production_b9c_handover.execute`` with ``generation=True``, which refuses

* a run that is not in real mode,
* a run that is neither a client's confirmed paid run (PROPOSED ADR-0076) nor started by a named person while the client has a
  live development authorization (PROPOSED ADR-0072).

It carries nothing else and decides nothing: every order still passes the sole provider gateway with all its checks.

A restart: Temporal misses the heartbeats and starts the activity again. Finished stages are kept, finished orders are
replayed from the record, a clip that is still rendering is read by its id, and an order whose charge is unclear is never
sent again: the run then stops for a person.

Module-level imports are stdlib + temporalio only: the workflow sandbox re-imports this module.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy

from brain_nexus.workflows.automation.runs import RunRequest, RunResult

WORKFLOW_NAME = "GenerationRunWorkflow"
ACTIVITY_NAME = "generation_execute_run"
LONGEST = timedelta(hours=3)  # one attempt: several presenter clips can take most of an hour each


@workflow.defn(name=WORKFLOW_NAME)
class GenerationRunWorkflow:
    @workflow.run
    async def run(self, req: RunRequest) -> RunResult:
        return await workflow.execute_activity(
            ACTIVITY_NAME, req, result_type=RunResult, start_to_close_timeout=LONGEST,
            heartbeat_timeout=timedelta(seconds=60),
            retry_policy=RetryPolicy(initial_interval=timedelta(seconds=2), backoff_coefficient=2.0,
                                     maximum_interval=timedelta(seconds=60), maximum_attempts=20,
                                     non_retryable_error_types=["INPUT_INVALID"]))


def workflow_id(tenant_id: str, run_id: str) -> str:
    return f"bn-generation-{tenant_id}-{run_id}"


def start(tenant_id: str, brand_id: str, run_id: str) -> str | None:
    """Hand a stored real run to the generation queue. ``None`` when the sync is off or Temporal does not answer: the run
    stays queued and the core worker's relay (which holds no key) hands it over later."""
    import asyncio

    from brain_nexus.config.settings import load_worker_config
    from brain_nexus.workflows.automation import temporal_schedules as TS

    if not TS.scheduler_config().sync_enabled:
        return None

    async def go() -> str:
        from temporalio.exceptions import WorkflowAlreadyStartedError

        wid = workflow_id(tenant_id, run_id)
        try:
            await (await TS.TemporalScheduleSync().client()).start_workflow(
                WORKFLOW_NAME, RunRequest(tenant_id, run_id, brand_id=brand_id), id=wid,
                task_queue=load_worker_config().generation_queue, execution_timeout=timedelta(hours=24))
        except WorkflowAlreadyStartedError:
            pass
        return wid

    try:
        return asyncio.run(go())
    except Exception:  # noqa: BLE001 - reported to the caller as "not started"; the stored run is never lost
        return None


class GenerationActivities:
    """``scheduler``: the host (service and in-process app) of ``AutomationSchedulerActivities``."""

    def __init__(self, scheduler: Any):
        self._scheduler = scheduler

    @activity.defn(name=ACTIVITY_NAME)
    def execute(self, req: RunRequest) -> RunResult:
        from temporalio.exceptions import ApplicationError

        from brain_nexus.agents.central_brain import production_b9c_handover as HO
        from brain_nexus.agents.central_brain.production_b9c import ProductionError
        from brain_nexus.workflows.media_activities import _heartbeat_while

        def go() -> dict[str, Any]:
            h = self._scheduler.host()
            return HO.execute(h.svc, h.app, req.tenant_id, req.brand_id, req.run_id, generation=True)

        try:
            out = _heartbeat_while(go, 5.0, {"run_id": req.run_id})
        except ProductionError as e:
            if e.status == 404:
                raise ApplicationError("run not found", type="INPUT_INVALID", non_retryable=True) from None
            raise ApplicationError(e.message, type=e.code) from None  # RUN_BUSY: another process works on it
        return RunResult(req.run_id, str(out["run_status"] or out["status"]), out.get("error_code"), synthetic=False)


__all__ = ["ACTIVITY_NAME", "GenerationActivities", "GenerationRunWorkflow", "WORKFLOW_NAME", "start", "workflow_id"]
