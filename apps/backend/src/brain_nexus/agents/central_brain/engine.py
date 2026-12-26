"""Shared runtime for one plan step (the spec's "shared runtime", sandbox V1).

"Load role manifest by ID/version, validate tenant/task/tool scope and context passport, acquire
bounded worker lease, run configured tool or model, validate result schema, attach evidence and route
to independent reviewer." Mapping in V1:

* manifest: registry entry (pinned snapshot) + sandbox implementation;
* scope/tool/context checks: ``validate_plan`` (registry digest, plan digest, bounds), exact
  ``authorize_step``, implementation tools subset of the step allowlist, runtime ``use_tool`` checks;
* bounded lease: the Temporal activity (start-to-close timeout, bounded RetryPolicy; ``lease_fence`` is
  the attempt number) — no separate lease scheduler (ADR-0002);
* model: only through ``ProviderGateway`` with a reservation keyed ``<execution>:<step>`` (idempotent;
  retries reuse it, never double-reserve); real providers are denied by the gateway (cap 0);
* result: implementation output model (``extra=forbid``) + ``AgentResult``; agent output cannot add
  fields, so it can never grant permissions or pick its own next receiver (the plan does);
* evidence: a synthetic receipt (``synthetic: true``) that ``validate_gate_evidence`` always rejects.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from dataclasses import dataclass
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from brain_nexus.agents.central_brain import prompt_release
from brain_nexus.agents.central_brain.contracts import (
    AgentHandoff,
    AgentResult,
    ExecutionPlan,
    FailureClass,
    FailureState,
    PlanStep,
    RETRYABLE_FAILURES,
    StepDisposition,
)
from brain_nexus.agents.central_brain.media_contracts import InlineMediaRefused, assert_no_inline_media
from brain_nexus.agents.central_brain.model_tasks import (
    ModelTask,
    ModelTaskCancelled,
    ModelTaskHeld,
    ModelTaskResult,
    TaskBinding,
    run_model_task,
)
from brain_nexus.agents.central_brain.planner import validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skill_base import HandlerResult
from brain_nexus.connectors.provider_gateway import BudgetedHandle, ProviderGateway
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Decision, EvidenceReceipt, EvidenceSource, Scope, utc_now_ms

PROVIDER = "mock"


class StepFailure(Exception):
    def __init__(self, cls: FailureClass, step_id: str | None, message: str, detail: dict[str, Any] | None = None):
        super().__init__(message)
        # Mission 38 lane C: structured evidence of the failure (a held model task's attempt record), persisted by
        # the service with the step event and the audit chain; never part of the FailureState contract.
        self.detail = detail
        self.failure = FailureState(failure_class=cls, step_id=step_id, message=message[:500],
                                    retryable=cls in RETRYABLE_FAILURES)


class ToolDenied(PermissionError):
    pass


class _Runtime:
    def __init__(self, step: PlanStep, handle: BudgetedHandle | None, binding: TaskBinding | None = None):
        self.step, self.handle, self.tools_used = step, handle, []
        self.binding = binding  # Batch 5 lane C: run context for typed model tasks (bound by the engine)

    def use_tool(self, name: str) -> None:
        if name not in self.step.allowed_tools:
            raise ToolDenied(f"tool {name!r} is not in the step allowlist")
        self.tools_used.append(name)

    def generate(self, prompt: str):
        if self.handle is None:
            raise PermissionError("step has no provider reservation")
        return self.handle.generate(prompt)

    # Batch 5 lane C: typed model tasks (schema-validated, provenance-checked, bounded repair, deterministic fallback)
    def model_task(self, task: ModelTask, fallback: Callable[[], BaseModel]) -> ModelTaskResult:
        return run_model_task(self, task, fallback=fallback)


@dataclass
class StepRequest:
    execution_id: str
    correlation_id: str
    scope: Scope
    plan: ExecutionPlan
    step: PlanStep
    inputs: dict[str, Any]
    attempt: int
    worker_id: str
    inject: dict[str, Any] | None = None  # test-only fault injection (BN_ENV=test)


@dataclass
class StepOutput:
    result: AgentResult
    handoff: AgentHandoff
    receipt: EvidenceReceipt
    tools_used: tuple[str, ...]
    reservation_id: str | None


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


@dataclass
class StepEngine:
    registry: CentralRegistry
    gateway: ProviderGateway
    # Batch 5 lane C: "deterministic" (default: no provider request from typed model tasks; mock runs unchanged) or
    # "provider" (typed tasks call ``BudgetedHandle.execute``; only for an authorized staging evaluation).
    model_task_mode: Literal["deterministic", "provider"] = "deterministic"

    def _inject(self, req: StepRequest) -> None:
        if not req.inject or os.environ.get("BN_ENV") != "test":
            return
        if req.attempt <= int(req.inject.get("transient_failures", 0)):
            raise StepFailure(FailureClass.TRANSIENT, req.step.step_id, f"injected transient failure #{req.attempt}")
        if req.inject.get("sleep_s"):
            time.sleep(float(req.inject["sleep_s"]))

    def execute(self, req: StepRequest) -> StepOutput:
        step, plan, reg = req.step, req.plan, self.registry
        sid = step.step_id
        if step.disposition is not StepDisposition.EXECUTE:
            raise StepFailure(FailureClass.POLICY_BLOCKED, sid, f"step disposition is {step.disposition.value}")
        v = validate_plan(plan, reg)
        if not v.valid:
            raise StepFailure(FailureClass.PLAN_INVALID, sid, "; ".join(v.errors))
        d = reg.authorize_step(step.role_id, step.capability_id, plan.workflow_id)
        if d.decision is not Decision.ALLOW:
            raise StepFailure(FailureClass.AGENT_NOT_EXECUTABLE, sid, d.reason)
        impl = reg.implementation(step.role_id, step.capability_id or "", plan.workflow_id)
        assert impl is not None  # authorize_step guarantees it
        if not set(impl.tools) <= set(step.allowed_tools):
            raise StepFailure(FailureClass.TOOL_DENIED, sid, "implementation tools exceed the step allowlist")
        try:  # Batch 5 lane C: media travels as MediaAssetRef only, never inline bytes/base64
            assert_no_inline_media(req.inputs, "$.inputs")
        except InlineMediaRefused as e:
            raise StepFailure(FailureClass.MISSING_CONTEXT, sid, str(e)) from e
        try:
            inp = impl.input_model.model_validate(req.inputs)
        except ValidationError as e:
            raise StepFailure(FailureClass.MISSING_CONTEXT, sid, f"step input invalid: {e.error_count()} errors") from e
        self._inject(req)

        principal = Principal(actor_id=f"agent:{step.role_id}", roles=frozenset({"agent"}), scope=req.scope)
        key = f"{req.execution_id}:{sid}"
        handle = None
        reservation_id = None
        if impl.uses_provider and step.max_units > 0:
            out = self.gateway.reserve(principal, req.scope, PROVIDER, step.max_units, key,
                                       {"task_id": req.execution_id, "correlation_id": req.correlation_id,
                                        "step_id": sid})
            if out.decision is not Decision.ALLOW:
                raise StepFailure(FailureClass.SPEND_DENIED, sid, out.reason)
            reservation_id = str(out.reservation_id)
            handle = BudgetedHandle(self.gateway, principal, out.reservation_id, step.max_units)
        rt = _Runtime(step, handle, TaskBinding(  # Batch 5 lane C
            tenant_id=req.scope.tenant_id, brand_id=req.scope.brand_id, workflow_id=plan.workflow_id, step_id=sid,
            run_id=req.execution_id, correlation_id=req.correlation_id, provider_id=PROVIDER,
            mode=self.model_task_mode if handle is not None else "deterministic",
            prompts=prompt_release.of_gateway(self.gateway, reg)))
        started = time.monotonic()
        try:
            hr = impl.handler(rt, inp)
        except ToolDenied as e:
            raise StepFailure(FailureClass.TOOL_DENIED, sid, str(e)) from e
        except ModelTaskCancelled as e:  # Mission 38 lane C: cancelled between repair attempts
            raise StepFailure(FailureClass.CANCELLED, sid, str(e), detail=e.record()) from e
        except ModelTaskHeld as e:  # Mission 38 lane C: bounded repair exhausted / claim gate / budget -> HELD
            raise StepFailure(FailureClass.POLICY_HOLD, sid, str(e), detail=e.record()) from e
        except PermissionError as e:
            raise StepFailure(FailureClass.POLICY_HOLD, sid, str(e)) from e
        except ValueError as e:
            raise StepFailure(FailureClass.OUTPUT_INVALID, sid, str(e)) from e
        finally:
            if handle is not None:
                self.gateway.settle(principal, handle.reservation_id, handle.used_units)
        if time.monotonic() - started > step.timeout_s:
            raise StepFailure(FailureClass.TIMEOUT, sid, "handler exceeded the step timeout")
        if not isinstance(hr, HandlerResult) or not isinstance(hr.output, impl.output_model):
            raise StepFailure(FailureClass.OUTPUT_INVALID, sid, "handler returned an unexpected output type")
        try:  # re-validate the serialized output: no extra keys, no type drift
            payload = impl.output_model.model_validate(hr.output.model_dump(mode="json")).model_dump(mode="json")
        except ValidationError as e:
            raise StepFailure(FailureClass.OUTPUT_INVALID, sid, f"output schema invalid: {e.error_count()} errors") \
                from e
        try:  # Batch 5 lane C: no raw bytes/base64 media blobs in a step output
            assert_no_inline_media(payload, "$.output")
        except InlineMediaRefused as e:
            raise StepFailure(FailureClass.OUTPUT_INVALID, sid, str(e)) from e
        now = utc_now_ms()
        receipt = EvidenceReceipt(receipt_id=f"ev-{uuid.uuid4()}", kind=f"agent_result:{step.role_id}/{impl.capability_id}",
                                  source=EvidenceSource.SYNTHETIC, synthetic=True, observed_at=now,
                                  digest=_digest(payload))
        ids = [s.step_id for s in plan.steps]
        nxt = next((s for s in plan.steps[ids.index(sid) + 1:] if sid in s.depends_on), None)
        agent = reg.agents[step.role_id]
        try:
            result = AgentResult(
                task_id=key, tenant_id=req.scope.tenant_id, brand_id=req.scope.brand_id or "",
                property_id=req.scope.property_id, role_id=step.role_id, capability_id=impl.capability_id,
                status=hr.status, output=payload, evidence_ids=(receipt.receipt_id,), confidence=hr.confidence,
                warnings=tuple(hr.warnings), next_handoff=nxt.step_id if nxt else None, created_at=now,
                lease_fence=max(1, req.attempt), idempotency_key=key, worker_id=req.worker_id,
                manifest_version=agent.manifest_version or "unknown", context_version=plan.context_version,
                workflow_version=f"{plan.workflow_id}@{plan.registry_sha256[:12]}")
        except ValidationError as e:
            raise StepFailure(FailureClass.OUTPUT_INVALID, sid, f"agent result invalid: {e.error_count()} errors") from e
        handoff = AgentHandoff(
            handoff_id=f"ho-{uuid.uuid4()}", execution_id=req.execution_id, correlation_id=req.correlation_id,
            scope=req.scope, from_step=sid, to_step=nxt.step_id if nxt else None, from_role=step.role_id,
            to_role=nxt.role_id if nxt else None, capability_id=impl.capability_id, payload_sha256=_digest(payload),
            evidence_ids=(receipt.receipt_id,), created_at=now)
        return StepOutput(result=result, handoff=handoff, receipt=receipt, tools_used=tuple(rt.tools_used),
                          reservation_id=reservation_id)


def output_model_for(registry: CentralRegistry, role_id: str, capability_id: str,
                     workflow_id: str | None = None) -> type[BaseModel] | None:
    impl = registry.implementation(role_id, capability_id, workflow_id)
    return impl.output_model if impl else None
