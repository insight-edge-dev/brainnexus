"""Mission 44 (PROPOSED; sandbox, pre-T00): ask a supporting role for its advice on a finished run.

Some registered roles own no workflow step: RC4 names them only as *supporting* a workflow (A07, A30, A31, A49 and
A56-A60). They have handlers, but no default plan runs them, because where they belong in the workflow is an owner/L00
decision (``config/routing_proposals.py``). A person asking one of them for advice is not that decision: it is a sandbox
task without side effects (RC4 teamDecisions Q01), so an internal author may start it here.

The run uses the shared supporting runner (exact authorization, the role's tool allowlist, no provider) on the inputs
the proposal defines, from the finished execution itself. It is recorded as an advisory ``routing`` event: no plan,
output, approval or status changes. Refused in staging and production, where only an accepted placement may run.
"""

from __future__ import annotations

import os
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import ExecutionContext, ExecutionPlan
from brain_nexus.agents.central_brain.proposed_annex import _execution
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills_b7d_routing import (
    _FM1_SUPPORTED_STATUSES,
    fm1_inputs,
    run_supporting,
    w21_review_inputs,
)
from brain_nexus.config.routing_proposals import DEPLOYED_PROFILES, PROPOSALS, RoutingProposal
from brain_nexus.core import role_changes
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import EventStatus


def on_request() -> dict[tuple[str, str, str], RoutingProposal]:
    """(role, capability, workflow) -> its proposal, for the roles that support a step (never a replacement)."""
    return {(r, c, p.workflow_id): p for p in PROPOSALS.values() if p.after_step > 0 for r, c in p.supporting}


def available(env: dict[str, str] | None = None) -> bool:
    return ((env if env is not None else os.environ).get("BN_ENV") or "").strip().lower() not in DEPLOYED_PROFILES


def roles_on_request(registry: CentralRegistry, env: dict[str, str] | None = None) -> set[str]:
    """Roles a person can ask here: mapped, implemented, inside the policy and not switched off."""
    return {r for (r, c, w) in on_request() if registry.authorize_step(r, c, w).decision.value == "ALLOW"} \
        if available(env) else set()


def _inputs(p: RoutingProposal, role: str, cap: str, ctx: ExecutionContext, output: dict[str, Any]
            ) -> dict[str, Any] | None:
    if p.workflow_id == "W21":
        roles, inputs = w21_review_inputs(ctx, output)
        return inputs if role in roles else None
    return fm1_inputs(p.proposal_id, role, cap, p.workflow_id, ctx, output)


def request(brain: Any, p: Principal, brand_id: str, execution_id: str, role_id: str, capability_id: str, idem: str,
            *, platform: bool = False) -> tuple[dict[str, Any], bool]:
    """Run one supporting role beside a finished execution. Idempotent per execution and key. ``platform``: the route found a
    platform administrator who works on what the platform keeps for this brand (``client_read.for_client``)."""
    from brain_nexus.workflows.automation.store import AUTHOR_ROLES

    if is_client(p) or not (p.roles & AUTHOR_ROLES or platform):
        raise ClientError(403, "FORBIDDEN", "an internal author asks a supporting role")
    if p.scope.brand_id not in (None, brand_id):
        raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
    if not available():
        raise ClientError(409, "PROPOSAL_DISABLED", "supporting roles run on request in the sandbox only")
    tid = p.scope.tenant_id
    role_changes.apply(brain.db, brain.registry)
    base = brain.store.get(tid, brand_id, execution_id)
    if base is None:
        raise ClientError(404, "NOT_FOUND", "execution not found")
    prop = on_request().get((role_id, capability_id, str(base["spec_workflow_id"])))
    if prop is None:
        raise ClientError(409, "WRONG_WORKFLOW", f"{role_id} {capability_id} does not support {base['spec_workflow_id']}",
                          {"supports": sorted(w for r, c, w in on_request() if (r, c) == (role_id, capability_id))})
    row = _execution(brain, tid, brand_id, execution_id, prop.workflow_id, "supported")
    dup = _recorded(brain, tid, brand_id, execution_id, idem)
    if dup is None:
        plan = ExecutionPlan.model_validate(row["plan"]) if row["plan"] else None
        step = next((s for s in plan.steps if s.workflow_step_index == prop.after_step), None) if plan else None
        view = next((s for s in row["steps"] or [] if step is not None and s["step_id"] == step.step_id), {})
        done = {"COMPLETED"} if prop.workflow_id == "W21" else _FM1_SUPPORTED_STATUSES
        if step is None or view.get("status") not in done or not isinstance(view.get("output"), dict):
            raise ClientError(409, "SOURCE_NOT_USABLE", f"step {prop.after_step} of this run has no result to advise on")
        inputs = _inputs(prop, role_id, capability_id, ExecutionContext.model_validate(row["context"]), view["output"])
        if inputs is None:
            raise ClientError(409, "SOURCE_NOT_USABLE", f"{role_id} does not apply to this run ({prop.selection})")
        payload = {"routing_proposal": prop.proposal_id, "proposal_status": prop.status, "after_step": step.step_id,
                   "advisory": True, "on_request": True, "requested_by": p.actor_id, "idempotency_key": idem,
                   "supporting_run": run_supporting(brain.registry, role_id, capability_id, prop.workflow_id, inputs)}
        with brain.db.scoped(tid, brand_id) as conn:  # the row lock serializes two requests with one key
            locked = brain.store._locked(conn, execution_id)
            dup = _find(conn, execution_id, idem)
            if dup is None:
                brain.store._event(conn, locked, "routing", payload, step_id=step.step_id, role_id=role_id,
                                   capability_id=capability_id)
                brain.store._audit(conn, locked, "brain.supporting.requested", EventStatus.accepted,
                                   {k: v for k, v in payload.items() if k != "supporting_run"})
                return _view(row, payload), True
    run = dup["supporting_run"]
    if (run["role_id"], run["capability_id"]) != (role_id, capability_id):
        raise ClientError(409, "IDEMPOTENCY_CONFLICT", "this key was used for another role")
    return _view(row, dup), False


def _find(conn: Any, execution_id: str, idem: str) -> dict[str, Any] | None:
    return conn.execute(text("SELECT payload FROM brain_execution_events WHERE execution_id=:e AND kind='routing' AND"
                             " payload ? 'on_request' AND payload->>'idempotency_key'=:k ORDER BY seq LIMIT 1"),
                        {"e": execution_id, "k": idem}).scalar()


def _recorded(brain: Any, tid: str, brand: str, execution_id: str, idem: str) -> dict[str, Any] | None:
    with brain.db.scoped(tid, brand) as conn:
        return _find(conn, execution_id, idem)


def _view(row: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    run = payload["supporting_run"]
    return {"execution_id": str(row["execution_id"]), "execution_status": row["status"],
            "workflow_id": run["workflow_id"], "role_id": run["role_id"], "capability_id": run["capability_id"],
            "proposal_id": payload["routing_proposal"], "proposal_status": payload["proposal_status"],
            "after_step": payload["after_step"], "advisory": True, "run_status": run["status"],
            "reason": run.get("reason"), "output": run.get("output"), "warnings": run.get("warnings") or [],
            "synthetic": True}


__all__ = ["available", "on_request", "request", "roles_on_request"]
