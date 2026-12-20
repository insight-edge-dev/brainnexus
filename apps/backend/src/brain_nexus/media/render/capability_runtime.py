"""Final mission fm-4-media: media capabilities run through the Central Brain step engine (sandbox, pre-T00).

The six Batch 6 lane D media handlers (A19 C028, A20 C025, A21 C029 / C032, A22 C063 on W08/W09; A43 C030 on W10/W26)
take records that only exist after a render (the rendered storyboard, the measured MP4 / audio, human translations,
the stored audio provenance). They are therefore not plan steps of the W08/W09/W10/W26 plans (those keep their Batch 6
pins); the media pipeline runs them right after the render, here, through the same ``StepEngine.execute`` that runs
every plan step:

* a one-step ``ExecutionPlan`` is built for the exact registry triple: the step is the workflow step the role owns
  (T03: receiver = registry owner), ``allowed_tools`` = the implementation's tools, spend mock-only with real cap 0,
  human approval required, the pinned registry digest and a plan digest;
* the engine re-validates the plan (``validate_plan``: owner, exact mapping, pins (the media capability is a declared
  pin alternative of exactly that step, see the fm-4-media block in ``planner.py``), limits, authorization, spend),
  authorizes the triple, checks the tool subset, refuses inline media in the inputs, validates the typed input, runs
  the handler with the runtime tool allowlist and the step timeout, re-validates the typed output, refuses inline
  media in the output and issues a synthetic evidence receipt and an ``AgentResult``;
* a provider-backed implementation is refused before the engine (media runs never reserve provider units);
* the run record (plan digest, receipt, result digest, status, typed output) is persisted as a content-addressed JSON
  asset in the brand-scoped media store (``application/json``, synthetic provenance), which the media API registers
  in the ``media_assets`` lifecycle with the render's assets.

No handler here calls a provider, publishes, or approves anything; every output stays synthetic with approval effect
NONE.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from brain_nexus.agents.central_brain.contracts import (
    ApprovalRequirement,
    ExecutionLimits,
    ExecutionPlan,
    FailureClass,
    PlanStep,
    RiskClass,
    RoutingDecision,
    StepDisposition,
)
from brain_nexus.agents.central_brain.engine import StepEngine, StepFailure, StepRequest
from brain_nexus.agents.central_brain.planner import plan_digest
from brain_nexus.core.contracts import Decision, Scope

RUNTIME = "central_brain.step_engine"
WORKER_ID = "media-pipeline"
# authorization / plan failures are denials; everything else is a failed run
_DENIED = frozenset({FailureClass.AGENT_NOT_EXECUTABLE, FailureClass.PLAN_INVALID, FailureClass.TOOL_DENIED,
                     FailureClass.SCOPE_DENIED, FailureClass.POLICY_BLOCKED, FailureClass.SPEND_DENIED})
_HELD = frozenset({FailureClass.POLICY_HOLD})


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def owner_step(registry: Any, role_id: str, workflow_id: str) -> int | None:
    wf = registry.workflows.get(workflow_id)
    if wf is None:
        return None
    return next((s.index for s in wf.steps if s.owner_id == role_id), None)


def single_step_plan(registry: Any, role_id: str, capability_id: str, workflow_id: str, impl: Any,
                     inputs: dict[str, Any]) -> ExecutionPlan:
    idx = owner_step(registry, role_id, workflow_id)
    if idx is None:
        raise StepFailure(FailureClass.PLAN_INVALID, None, f"{role_id} owns no step of {workflow_id}")
    wf = registry.workflows[workflow_id]
    st = next(s for s in wf.steps if s.index == idx)
    cap = registry.capabilities[capability_id]
    routing = RoutingDecision(
        workflow_step_index=idx, role_id=role_id, capability_id=capability_id,
        selected_because=(f"{registry.agents[role_id].name} owns workflow {workflow_id} step {idx}",
                          f"exact spec mapping ({role_id}, {capability_id}, {workflow_id})",
                          f"{cap.name!r} runs on the media pipeline's render/probe/licence records"),
        rejected=(), restrictions=("media pipeline run: no provider, no publication, approval effect NONE",),
        authorized=True)
    step = PlanStep(
        step_id=f"s{idx}", workflow_step_index=idx, role_id=role_id, capability_id=capability_id,
        action=f"{cap.name} on the rendered media", expected_output=st.output, gate=st.gate, depends_on=(),
        disposition=StepDisposition.EXECUTE, allowed_tools=tuple(sorted(impl.tools)), max_attempts=1,
        timeout_s=ExecutionLimits().step_timeout_s, max_units=0,
        validation=(f"output validates against {impl.output_model.__name__}", f"gate: {st.gate}"), routing=routing)
    plan = ExecutionPlan(
        plan_id=str(uuid.uuid4()), workflow_id=workflow_id, workflow_name=wf.name,
        registry_sha256=registry.sha256, context_version=_sha(inputs), steps=(step,), limits=ExecutionLimits(),
        approval=ApprovalRequirement(level="sandbox_review", approver_role="sandbox_approver", risk=RiskClass.STANDARD,
                                     reasons=("a named human reviews every media QA / rights record; V1 never "
                                              "auto-approves", "creator cannot approve itself (R16-02)")),
        spend={"provider": "mock", "real_spend_cap": 0, "max_units_total": 0, "synthetic": True})
    return plan.model_copy(update={"plan_sha256": plan_digest(plan)})


def run_media_capability(*, registry: Any, gateway: Any, tenant_id: str, brand_id: str, correlation_id: str,
                         role_id: str, capability_id: str, workflow_id: str,
                         inputs: dict[str, Any]) -> dict[str, Any]:
    """Run one media handler through ``StepEngine.execute``. Returns the fields of a ``CapabilityRun``."""
    base: dict[str, Any] = {"role_id": role_id, "capability_id": capability_id, "workflow_id": workflow_id,
                            "runtime": RUNTIME, "warnings": (), "tools_used": (), "output": None}
    d = registry.authorize_step(role_id, capability_id, workflow_id)
    impl = registry.implementation(role_id, capability_id, workflow_id)
    if d.decision is not Decision.ALLOW or impl is None:
        return {**base, "status": "DENIED", "error": str(d.reason), "failure_class": "AGENT_NOT_EXECUTABLE"}
    if impl.uses_provider:
        return {**base, "status": "DENIED", "failure_class": "SPEND_DENIED",
                "error": "provider-backed capabilities run only as plan steps of a workflow execution"}
    execution_id = f"media-{uuid.uuid4()}"
    try:
        plan = single_step_plan(registry, role_id, capability_id, workflow_id, impl, inputs)
        out = StepEngine(registry, gateway).execute(StepRequest(
            execution_id=execution_id, correlation_id=correlation_id or "media",
            scope=Scope(tenant_id=tenant_id, brand_id=brand_id, property_id=None), plan=plan, step=plan.steps[0],
            inputs=inputs, attempt=1, worker_id=WORKER_ID))
    except StepFailure as f:
        cls = f.failure.failure_class
        status = "DENIED" if cls in _DENIED else ("HELD" if cls in _HELD else "FAILED")
        return {**base, "status": status, "error": f.failure.message[:400], "failure_class": cls.value,
                "execution_id": execution_id}
    except (ValueError, PermissionError) as e:  # plan model construction
        return {**base, "status": "FAILED", "error": str(e)[:400], "failure_class": "PLAN_INVALID",
                "execution_id": execution_id}
    r = out.result
    return {**base, "status": r.status.value, "warnings": tuple(r.warnings), "tools_used": tuple(out.tools_used),
            "output": r.output, "execution_id": execution_id, "step_id": plan.steps[0].step_id,
            "plan_sha256": plan.plan_sha256, "evidence_id": out.receipt.receipt_id,
            "evidence_digest": out.receipt.digest, "evidence_synthetic": out.receipt.synthetic,
            "manifest_version": r.manifest_version, "workflow_version": r.workflow_version}


def run_record(run: dict[str, Any], *, tenant_id: str, brand_id: str, as_of: str) -> bytes:
    """Canonical JSON record of one run (persisted by the caller in the brand-scoped store)."""
    rec = {"record": "media_capability_run.v1", "tenant_id": tenant_id, "brand_id": brand_id, "recorded_at": as_of,
           **{k: v for k, v in run.items() if k != "record_sha256"}, "synthetic": True, "approval_effect": "NONE"}
    return json.dumps(rec, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


__all__ = ["RUNTIME", "owner_step", "run_media_capability", "run_record", "single_step_plan"]
