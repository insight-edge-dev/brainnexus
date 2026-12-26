"""CentralBrainWorkflow (sandbox V1). Temporal is the sole durable scheduler/state authority.

cb_prepare (normalize, authorize, context, plan, validate) -> cb_execute_step per EXECUTE step
(start-to-close = plan step timeout, RetryPolicy.maximum_attempts = plan step max_attempts; only
TRANSIENT/TIMEOUT retry) -> cb_finalize (approval request + memory + projection). Steps whose result
is HELD/FAILED stop the run. Cancellation finalizes as CANCELLED. Never publishes.

Mission 44: a step starts when the steps it depends on (``PlanStep.depends_on``) are done, at most ``max_parallel`` of
one run at a time and a bounded number per client (``step_slots``: no free slot = answer ``BUSY``, durable timer, try
again). After a HELD, FAILED or cancelled step nothing new starts; steps that are already running finish first, then
the run is finalized. When several failed, the first in plan order is the reported one, whichever ended first.
Runs that started before keep the old one-after-another order (``workflow.patched``).
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError, CancelledError as TemporalCancelledError
from temporalio.exceptions import TimeoutError as TemporalTimeoutError

with workflow.unsafe.imports_passed_through():
    from brain_nexus.agents.central_brain.step_dependencies import closure
    from brain_nexus.config.settings import TASK_QUEUE_PREFIX

NON_RETRYABLE = ["SCOPE_DENIED", "POLICY_BLOCKED", "POLICY_HOLD", "PLAN_INVALID", "AGENT_NOT_EXECUTABLE",
                 "CAPABILITY_UNSUPPORTED", "TOOL_DENIED", "SPEND_DENIED", "OUTPUT_INVALID", "MISSING_CONTEXT",
                 "CANCELLED", "INTERNAL"]


@dataclass
class BrainRunInput:
    execution_id: str
    tenant_id: str
    brand_id: str
    correlation_id: str
    inject: dict[str, Any] | None = None  # test-only fault injection, honoured only when BN_ENV=test


@dataclass
class PrepareResult:
    status: str
    plan_sha256: str | None
    steps: list[dict[str, Any]]
    reason: str | None
    max_parallel: int | None = None  # Mission 44; None = an older worker prepared the run: one step at a time


@dataclass
class StepOutcome:
    status: str
    output: dict[str, Any]
    warnings: list[str]
    evidence_id: str


@dataclass
class FinalizeResult:
    status: str
    approval_id: str | None


@dataclass
class BrainRunResult:
    status: str
    approval_id: str | None = None
    reason: str | None = None


def _app_error(f) -> ApplicationError:  # f: FailureState
    return ApplicationError(f.message, {"failure_class": f.failure_class.value, "step_id": f.step_id},
                            type=f.failure_class.value, non_retryable=not f.retryable)


class BrainActivities:
    def __init__(self, brain):  # brain: CentralBrain
        self.brain = brain

    @activity.defn(name="cb_prepare")
    def cb_prepare(self, inp: BrainRunInput) -> PrepareResult:
        from brain_nexus.agents.central_brain.engine import StepFailure

        try:
            r = self.brain.prepare(inp.execution_id, inp.tenant_id, inp.brand_id)
        except StepFailure as e:
            raise _app_error(e.failure) from e
        return PrepareResult(**r)

    @activity.defn(name="cb_execute_step")
    def cb_execute_step(self, inp: BrainRunInput, step_id: str, plan_sha256: str,
                        prior: dict[str, dict[str, Any]], bounded: bool = False) -> StepOutcome:
        self.brain.lease_step(inp.execution_id, inp.tenant_id, inp.brand_id, step_id, activity.info().attempt)
        if bounded:
            with self.brain.step_slots.acquire(inp.tenant_id) as free:
                return self._step(inp, step_id, plan_sha256, prior) if free else StepOutcome(BUSY, {}, [], "")
        return self._step(inp, step_id, plan_sha256, prior)

    def _step(self, inp: BrainRunInput, step_id: str, plan_sha256: str,
              prior: dict[str, dict[str, Any]]) -> StepOutcome:
        from brain_nexus.agents.central_brain.engine import StepFailure

        try:
            r = self.brain.execute_step(inp.execution_id, inp.tenant_id, inp.brand_id, step_id, plan_sha256, prior,
                                        activity.info().attempt, inp.inject)
        except StepFailure as e:
            raise _app_error(e.failure) from e
        return StepOutcome(**r)

    @activity.defn(name="cb_finalize")
    def cb_finalize(self, inp: BrainRunInput, status: str, failure: dict[str, Any] | None,
                    outputs: dict[str, dict[str, Any]]) -> FinalizeResult:
        r = self.brain.finalize(inp.execution_id, inp.tenant_id, inp.brand_id, status, failure, outputs)
        return FinalizeResult(**r)


def _classify(err: ActivityError) -> dict[str, Any]:
    cause = err.cause
    if isinstance(cause, TemporalCancelledError):
        return {"failure_class": "CANCELLED", "message": "cancelled by request"}
    if isinstance(cause, TemporalTimeoutError):
        return {"failure_class": "TIMEOUT", "message": "step exceeded its timeout on every allowed attempt"}
    if isinstance(cause, ApplicationError):
        details = cause.details[0] if cause.details else {}
        return {"failure_class": cause.type or "INTERNAL", "message": cause.message,
                "step_id": details.get("step_id") if isinstance(details, dict) else None}
    return {"failure_class": "INTERNAL", "message": str(cause or err)[:300]}


BUSY = "BUSY"  # every parallel slot of the client is taken: not an attempt, not a failure
BUSY_LIMIT_S = 900  # after waiting this long for a slot the run is held with that reason
HELD = {"POLICY_HOLD", "MISSING_CONTEXT", "SPEND_DENIED"}
DENIED = {"SCOPE_DENIED", "POLICY_BLOCKED", "TOOL_DENIED", "AGENT_NOT_EXECUTABLE", "CAPABILITY_UNSUPPORTED"}


async def _finalize_shielded(inp: BrainRunInput, status: str, failure: dict[str, Any] | None,
                             outputs: dict[str, dict[str, Any]], retry: RetryPolicy) -> FinalizeResult:
    """Run cb_finalize so that a cancel cannot cancel it (batch 4 fix).

    Without the shield, a cancel delivered while cb_finalize is scheduled or running cancels the
    activity too: the workflow then fails and the execution row is never made terminal (it stays
    RUNNING). A cancel that arrives after the steps finished is too late to change the outcome, so
    finalization completes with the status already decided and the run always ends terminal."""
    handle = workflow.start_activity(
        "cb_finalize", args=[inp, status, failure, outputs], result_type=FinalizeResult,
        start_to_close_timeout=timedelta(seconds=30), retry_policy=retry)
    try:
        return await asyncio.shield(handle)
    except asyncio.CancelledError:
        return await handle


@workflow.defn(name="CentralBrainWorkflow")
class CentralBrainWorkflow:
    @workflow.run
    async def run(self, inp: BrainRunInput) -> BrainRunResult:
        short = RetryPolicy(initial_interval=timedelta(milliseconds=200), maximum_attempts=3,
                            non_retryable_error_types=NON_RETRYABLE)
        cancelled = {"failure_class": "CANCELLED", "message": "cancelled by request"}
        try:
            prep: PrepareResult = await workflow.execute_activity(
                "cb_prepare", inp, result_type=PrepareResult, start_to_close_timeout=timedelta(seconds=30),
                retry_policy=short)
        except (asyncio.CancelledError, ActivityError) as e:
            # A cancel can land while planning is still running; it must finalize like any other cancel
            # (otherwise the execution row stays non-terminal). Non-cancel planning failures re-raise.
            if isinstance(e, ActivityError) and _classify(e)["failure_class"] != "CANCELLED":
                raise
            fin0 = await _finalize_shielded(inp, "CANCELLED", cancelled, {}, short)
            return BrainRunResult(status=fin0.status, reason=cancelled["message"])
        if prep.status != "PLANNED":
            return BrainRunResult(status=prep.status, reason=prep.reason)
        if workflow.patched("m44-parallel-steps"):
            final_status, failure, outputs = await self._parallel(inp, prep)
            fin = await _finalize_shielded(inp, final_status, failure, outputs, short)
            return BrainRunResult(status=fin.status, approval_id=fin.approval_id,
                                  reason=(failure or {}).get("message"))
        outputs: dict[str, dict[str, Any]] = {}
        final_status, failure = "AWAITING_APPROVAL", None
        try:
            for s in prep.steps:
                if s["disposition"] != "EXECUTE":
                    continue
                try:
                    out: StepOutcome = await workflow.execute_activity(
                        "cb_execute_step", args=[inp, s["step_id"], prep.plan_sha256, outputs],
                        result_type=StepOutcome, start_to_close_timeout=timedelta(seconds=s["timeout_s"]),
                        retry_policy=RetryPolicy(initial_interval=timedelta(milliseconds=200), backoff_coefficient=1.5,
                                                 maximum_attempts=s["max_attempts"],
                                                 non_retryable_error_types=NON_RETRYABLE))
                except ActivityError as e:
                    failure = {**_classify(e), "step_id": s["step_id"]}
                    cls = failure["failure_class"]
                    final_status = ("CANCELLED" if cls == "CANCELLED" else "HELD" if cls in HELD
                                    else "DENIED" if cls in DENIED else "FAILED")
                    break
                outputs[s["step_id"]] = out.output
                if out.status in ("HELD", "FAILED"):
                    final_status = "HELD" if out.status == "HELD" else "FAILED"
                    failure = {"failure_class": "POLICY_HOLD" if out.status == "HELD" else "INTERNAL",
                               "step_id": s["step_id"], "message": "; ".join(out.warnings) or f"step {out.status}"}
                    break
        except asyncio.CancelledError:
            final_status, failure = "CANCELLED", {"failure_class": "CANCELLED", "message": "cancelled by request"}
        fin = await _finalize_shielded(inp, final_status, failure, outputs, short)
        return BrainRunResult(status=fin.status, approval_id=fin.approval_id,
                              reason=(failure or {}).get("message"))

    @staticmethod
    async def _step(inp: BrainRunInput, s: dict[str, Any], plan_sha256: str | None,
                    prior: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None]:
        """One step: (``SUCCEEDED`` or the final status it forces, its output, its failure)."""
        waited, pause = 0, 1
        while True:
            try:
                out: StepOutcome = await workflow.execute_activity(
                    "cb_execute_step", args=[inp, s["step_id"], plan_sha256, prior, True], result_type=StepOutcome,
                    start_to_close_timeout=timedelta(seconds=s["timeout_s"]),
                    retry_policy=RetryPolicy(initial_interval=timedelta(milliseconds=200), backoff_coefficient=1.5,
                                             maximum_attempts=s["max_attempts"],
                                             non_retryable_error_types=NON_RETRYABLE))
            except ActivityError as e:
                failure = {**_classify(e), "step_id": s["step_id"]}
                cls = failure["failure_class"]
                return ("CANCELLED" if cls == "CANCELLED" else "HELD" if cls in HELD else "DENIED" if cls in DENIED
                        else "FAILED"), None, failure
            if out.status != BUSY:
                break
            if waited >= BUSY_LIMIT_S:
                return "HELD", None, {"failure_class": "POLICY_HOLD", "step_id": s["step_id"],
                                      "message": "no free slot: this client's limit of parallel steps is in use"}
            await asyncio.sleep(pause)
            waited, pause = waited + pause, min(15, pause * 2)
        if out.status in ("HELD", "FAILED"):
            return out.status, out.output, {
                "failure_class": "POLICY_HOLD" if out.status == "HELD" else "INTERNAL", "step_id": s["step_id"],
                "message": "; ".join(out.warnings) or f"step {out.status}"}
        return "SUCCEEDED", out.output, None

    async def _parallel(self, inp: BrainRunInput, prep: PrepareResult
                        ) -> tuple[str, dict[str, Any] | None, dict[str, dict[str, Any]]]:
        steps = [s for s in prep.steps if s["disposition"] == "EXECUTE"]
        order = [s["step_id"] for s in steps]
        deps = {s["step_id"]: [d for d in s.get("depends_on") or () if d in order] for s in steps}
        behind = {k: closure(deps, k) for k in order}
        limit = max(1, prep.max_parallel or 1)
        outputs: dict[str, dict[str, Any]] = {}
        failed: dict[str, tuple[str, dict[str, Any] | None]] = {}
        running: dict[str, asyncio.Task] = {}
        done: set[str] = set()
        cancelled = {"failure_class": "CANCELLED", "message": "cancelled by request"}
        try:
            while True:
                if not failed:
                    for s in steps:  # plan order: the same steps start in the same order on every replay
                        k = s["step_id"]
                        if len(running) < limit and k not in done and k not in running and set(deps[k]) <= done:
                            prior = {d: outputs[d] for d in order if d in behind[k]}
                            running[k] = asyncio.create_task(self._step(inp, s, prep.plan_sha256, prior))
                if not running:
                    break
                await workflow.wait(list(running.values()), return_when=asyncio.FIRST_COMPLETED)
                for k in [k for k in order if k in running and running[k].done()]:
                    status, output, failure = running.pop(k).result()
                    if output is not None:
                        outputs[k] = output
                    if status == "SUCCEEDED":
                        done.add(k)
                    else:
                        failed[k] = (status, failure)
        except asyncio.CancelledError:
            for t in running.values():
                t.cancel()
            await asyncio.gather(*running.values(), return_exceptions=True)
            failed["cancel"] = ("CANCELLED", cancelled)
        ordered = {k: outputs[k] for k in order if k in outputs}  # never the order in which they finished
        if not failed:
            return "AWAITING_APPROVAL", None, ordered
        stop = next((v for v in failed.values() if v[0] == "CANCELLED"), None) \
            or next(failed[k] for k in order if k in failed)
        return stop[0], stop[1], ordered


def build_brain_worker(client, task_queue: str, brain, executor: ThreadPoolExecutor):
    from temporalio.worker import Worker

    if not task_queue.startswith(TASK_QUEUE_PREFIX):
        raise ValueError(f"task queue must start with {TASK_QUEUE_PREFIX!r}")
    acts = BrainActivities(brain)
    return Worker(client, task_queue=task_queue, workflows=[CentralBrainWorkflow],
                  activities=[acts.cb_prepare, acts.cb_execute_step, acts.cb_finalize], activity_executor=executor)
