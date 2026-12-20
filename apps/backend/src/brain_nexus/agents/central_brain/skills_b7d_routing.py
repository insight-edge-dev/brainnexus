"""Batch 7 lane D: supporting-role runner and the W21 routing-proposal hook (sandbox, pre-T00).

A *supporting* role (RC4 ``agents[].supportingWorkflows``) owns no workflow step, so it can never be a plan step:
``validate_plan`` requires every receiver to be the step owner (T03), and that rule is kept. A supporting run is
instead an advisory annex to one owner step, enabled only by a PROPOSED, default-OFF routing proposal
(``config/routing_proposals.py``). ``run_supporting`` applies the shared runtime's deterministic checks itself:

* exact ``registry.authorize_step(role, capability, workflow)`` (spec mapping, implementation declared for the
  workflow, sandbox execution policy, kill switch);
* implementation tools within the role's allowlist; the runtime allows only those tools;
* no inline media; typed input validation; no provider (``generate`` is refused: ``uses_provider=False`` only);
* typed output re-validation (``extra=forbid``) and a synthetic evidence receipt (never gate evidence).

The annex never changes the plan, the owner step's output, the approval, or the final status: it is recorded as a
``routing`` event for the reviewers (A52 evaluation, A53 governance and the human approver) to read.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from pydantic import ValidationError

from brain_nexus.agents.central_brain.contracts import ExecutionContext
from brain_nexus.agents.central_brain.media_contracts import InlineMediaRefused, assert_no_inline_media
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skill_base import HandlerResult
from brain_nexus.agents.central_brain.skills_b7d_prompt_review import SPECIALISTS, reviewers_for
from brain_nexus.config.routing_proposals import RoutingProposal, proposals_after
from brain_nexus.core.contracts import Decision, utc_now_ms


class _SupportRuntime:
    def __init__(self, tools: frozenset[str]):
        self.tools, self.tools_used = tools, []

    def use_tool(self, name: str) -> None:
        if name not in self.tools:
            raise PermissionError(f"tool {name!r} is not in the supporting run's allowlist")
        self.tools_used.append(name)

    def generate(self, prompt: str):  # noqa: ARG002
        raise PermissionError("supporting runs have no provider reservation")


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def run_supporting(registry: CentralRegistry, role_id: str, capability_id: str, workflow_id: str,
                   inputs: dict[str, Any]) -> dict[str, Any]:
    """Run one supporting (role, capability) for ``workflow_id``; returns a recordable view (never raises on a
    refusal: a denied or held run is reported with its reason)."""
    base = {"role_id": role_id, "capability_id": capability_id, "workflow_id": workflow_id, "synthetic": True}
    d = registry.authorize_step(role_id, capability_id, workflow_id)
    if d.decision is not Decision.ALLOW:
        return {**base, "status": "DENIED", "policy_id": d.policy_id, "reason": d.reason}
    impl = registry.implementation(role_id, capability_id, workflow_id)
    assert impl is not None  # authorize_step guarantees it
    if impl.uses_provider:
        return {**base, "status": "DENIED", "reason": "supporting runs never reserve a provider"}
    if not set(impl.tools) <= set(registry.agents[role_id].allowed_tools):
        return {**base, "status": "DENIED", "reason": "implementation tools exceed the role allowlist"}
    try:
        assert_no_inline_media(inputs, "$.inputs")
        inp = impl.input_model.model_validate(inputs)
    except (InlineMediaRefused, ValidationError) as e:
        return {**base, "status": "HELD", "reason": f"supporting input invalid: {str(e)[:300]}"}
    rt = _SupportRuntime(frozenset(impl.tools))
    try:
        hr = impl.handler(rt, inp)
    except PermissionError as e:
        return {**base, "status": "HELD", "reason": str(e)[:500]}
    except ValueError as e:
        return {**base, "status": "FAILED", "reason": str(e)[:500]}
    if not isinstance(hr, HandlerResult) or not isinstance(hr.output, impl.output_model):
        return {**base, "status": "FAILED", "reason": "handler returned an unexpected output type"}
    try:
        payload = impl.output_model.model_validate(hr.output.model_dump(mode="json")).model_dump(mode="json")
    except ValidationError as e:
        return {**base, "status": "FAILED", "reason": f"output schema invalid: {e.error_count()} errors"}
    return {**base, "status": hr.status.value, "output": payload, "warnings": list(hr.warnings),
            "tools_used": rt.tools_used, "confidence": hr.confidence,
            "evidence": {"receipt_id": f"ev-{uuid.uuid4()}", "kind": f"supporting_result:{role_id}/{capability_id}",
                         "source": "SYNTHETIC", "synthetic": True, "observed_at": str(utc_now_ms()),
                         "digest": _digest(payload)}}


def _ctx_value(ctx: ExecutionContext, key: str) -> Any:
    it = ctx.get(key)
    return it.value if it is not None else None


def w21_review_inputs(ctx: ExecutionContext, candidate: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    """Reviewers (A49 + in-domain specialists) and the review input for one W21 step-2 challenger."""
    target = _ctx_value(ctx, "prompt_target") or {}
    baseline = _ctx_value(ctx, "prompt_incumbent") or {}
    return reviewers_for(target.get("role_id", "")), {"candidate": candidate, "baseline": baseline, "target": target}


def supporting_runs(registry: CentralRegistry, workflow_id: str, step_index: int, ctx: ExecutionContext,
                    step_status: str, output: dict[str, Any],
                    env: dict[str, str] | None = None) -> list[tuple[RoutingProposal, dict[str, Any]]]:
    """Every enabled proposal's supporting runs after ``(workflow_id, step_index)``; [] when none is enabled."""
    out: list[tuple[RoutingProposal, dict[str, Any]]] = []
    for p in proposals_after(workflow_id, step_index, env):
        if p.proposal_id == "RP-W21-DOMAIN-PROMPT-REVIEW":
            if step_status != "COMPLETED":  # a held/rejected challenger is not reviewed (incumbent preserved)
                continue
            roles, inputs = w21_review_inputs(ctx, output)
            for r in roles:
                if (r, SPECIALISTS[r]) in p.supporting:
                    out.append((p, run_supporting(registry, r, SPECIALISTS[r], workflow_id, inputs)))
    return out


__all__ = ["run_supporting", "supporting_runs", "w21_review_inputs"]
