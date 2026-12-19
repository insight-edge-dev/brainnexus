"""CentralBrainWorkflow (sandbox V1). Temporal is the sole durable scheduler/state authority.

cb_prepare (normalize, authorize, context, plan, validate) -> cb_execute_step per EXECUTE step
(start-to-close = plan step timeout, RetryPolicy.maximum_attempts = plan step max_attempts; only
TRANSIENT/TIMEOUT retry) -> cb_finalize (approval request + memory + projection). Steps whose result
is HELD/FAILED stop the run. Cancellation finalizes as CANCELLED. Never publishes.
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


def build_brain_worker(client, task_queue: str, brain, executor: ThreadPoolExecutor):
    from temporalio.worker import Worker

    if not task_queue.startswith(TASK_QUEUE_PREFIX):
        raise ValueError(f"task queue must start with {TASK_QUEUE_PREFIX!r}")
    acts = BrainActivities(brain)
    return Worker(client, task_queue=task_queue, workflows=[CentralBrainWorkflow],
                  activities=[acts.cb_prepare, acts.cb_execute_step, acts.cb_finalize], activity_executor=executor)
