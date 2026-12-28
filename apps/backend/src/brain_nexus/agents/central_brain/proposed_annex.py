"""Mission 43 (RC4 roleMappings without a placement; PROPOSED; sandbox, pre-T00): opt-in advisory annex runs.

``docs/sandbox/RC4_PLACEMENT_DECISIONS.json`` lists mapped (role, capability, workflow) triples that no plan step can
reach: the role owns no step there, or the step's planning platform excludes the capability's label. This module gives
those with a truthful input one entry point, so the owner/L00 can judge a real result before deciding:

* the capability runs on the inputs of a step that really ran it (or ran a sibling with the same input contract), in a
  finished execution of the workflow where it is placed; the result is recorded beside a finished execution of the
  target workflow, in the same brand;
* it is an advisory ``routing`` event: never a plan step, and no plan, output, approval, status or label filter changes.
  The default registry still denies every one of these triples;
* one id per triple, OFF unless listed in ``BN_ROUTING_PROPOSALS``, and always OFF in staging and production.

The result describes the SOURCE execution's facts; nothing is claimed about the target's own data. The decision
records stay PENDING. Four triples have no truthful input and stay unplaced (``NOT_PLACEABLE``).

Mission 46: C022 for W06 and C023 for W07 have a handler of their own (``skills_m46_advisory``). They read a finished run of
their own workflow, so neither the steps of a plan nor a request changes while the decision about their place is open.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import (
    TERMINAL,
    ExecutionContext,
    ExecutionPlan,
    ExecutionStatus,
    NormalizedObjective,
)
from brain_nexus.agents.central_brain.registry import CentralRegistry, Implementation
from brain_nexus.agents.central_brain.skills_b7d_routing import run_supporting
from brain_nexus.agents.central_brain.skills_m46_advisory import OWN
from brain_nexus.config.routing_proposals import DEPLOYED_PROFILES, ENV_VAR
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError

STATUS = "PROPOSED"
SUPPORTED_STEP = frozenset({"COMPLETED", "NEEDS_REVIEW"})
TESTS = ("test_m43_proposed_annex.py::test_every_annex_runs_on_a_real_source_run",
         "test_m43_proposed_annex_api.py::test_an_annex_is_off_by_default_and_advisory_when_on")


@dataclass(frozen=True)
class Annex:
    role_id: str
    capability_id: str
    workflow_id: str  # the mapped workflow without a placement
    source_workflow_id: str  # where the capability's inputs come from; equal to workflow_id: the same execution

    @property
    def proposal_id(self) -> str:
        return f"RA-{self.role_id}-{self.capability_id}-{self.workflow_id}"

    @property
    def triple(self) -> tuple[str, str, str]:
        return (self.role_id, self.capability_id, self.workflow_id)


_TABLE = (("A11", "C007", ("W05", "W18"), "W03"), ("A08", "C008", ("W05",), "W03"), ("A08", "C009", ("W05",), "W03"),
          ("A11", "C015", ("W05",), "W03"), ("A16", "C019", ("W06",), "W06"), ("A42", "C046", ("W14",), "W16"),
          ("A33", "C059", ("W08",), "W15"), ("A35", "C060", ("W18",), "W15"), ("A35", "C121", ("W18",), "W15"),
          ("A38", "C062", ("W13", "W16", "W17", "W18", "W19"), "W15"),
          ("A38", "C103", ("W13", "W16", "W17", "W18", "W19"), "W15"),
          ("A38", "C127", ("W04", "W13", "W19"), "W17"), ("A18", "C022", ("W06",), "W06"), ("A18", "C023", ("W07",), "W07"))
ANNEXES: dict[str, Annex] = {a.proposal_id: a for r, c, ws, src in _TABLE for w in ws for a in [Annex(r, c, w, src)]}
BY_TRIPLE: dict[tuple[str, str, str], Annex] = {a.triple: a for a in ANNEXES.values()}

# Listed triples without a truthful input: no entry point until the owner/L00 decides.
NOT_PLACEABLE: dict[tuple[str, str, str], str] = {
    ("A19", "C052", "W09"): "a long-form cut has no meaning in the Shorts workflow",
    ("A42", "C037", "W04"): "the workflow has no asset or approval subject to review",
    ("A42", "C037", "W16"): "the workflow has no asset or approval subject to review",
    ("A42", "C037", "W26"): "the workflow has no asset or approval subject to review",
}


def enabled(env: dict[str, str] | None = None) -> frozenset[str]:
    """Annex ids switched on for this process. Never on by default, never in staging or production."""
    e = env if env is not None else os.environ
    if (e.get("BN_ENV") or "").strip().lower() in DEPLOYED_PROFILES:
        return frozenset()
    return frozenset(x.strip() for x in (e.get(ENV_VAR) or "").split(",") if x.strip() in ANNEXES)


@lru_cache(maxsize=8)
def annex_registry(disabled_roles: frozenset[str] = frozenset()) -> CentralRegistry:
    """A separate registry in which each annex triple is declared, for the shared deterministic authorization."""
    from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
    from brain_nexus.prompt_registry.snapshot import pinned_snapshot

    snap = pinned_snapshot()
    base = CentralRegistry(snap, IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY, disabled_roles)
    extra = tuple(replace(_source_impl(base, a), workflows=frozenset({a.workflow_id}),
                          tests=(*TESTS, *(OWN[a.triple].implementation.tests if a.triple in OWN else ())))
                  for a in ANNEXES.values())
    return CentralRegistry(snap, (*IMPLEMENTATIONS, *extra), SANDBOX_EXECUTION_POLICY, disabled_roles)


def _source_impl(reg: CentralRegistry, a: Annex) -> Implementation:
    """The implementation whose inputs the source workflow builds. C019 is declared for W11 with the same contract as
    the fact check that W06 step 4 runs. A capability with a handler of its own (``OWN``) brings it along."""
    if a.triple in OWN:
        return OWN[a.triple].implementation
    impl = reg.implementation(a.role_id, a.capability_id, a.source_workflow_id) \
        or reg.implementation(a.role_id, a.capability_id)
    assert impl is not None, a.proposal_id
    return impl


def source_step(reg: CentralRegistry, a: Annex, plan: ExecutionPlan) -> Any | None:
    """The step of ``plan`` whose inputs fit: the capability itself, or a sibling of the same role and platform label
    with the same typed input. None when this source run has no such step."""
    impl = _source_impl(reg, a)
    if plan.workflow_id != a.source_workflow_id:
        return None
    for s in plan.steps:
        if (s.role_id, s.capability_id) == (a.role_id, a.capability_id):
            return s
    if a.triple in OWN:  # its own inputs: only the named step of the same role, never a sibling that looks alike
        return next((s for s in plan.steps if (s.role_id, s.capability_id) == (a.role_id, OWN[a.triple].beside)), None)
    label = reg.capabilities[a.capability_id].platform
    for s in plan.steps:
        other = reg.implementation(s.role_id, s.capability_id, plan.workflow_id) if s.capability_id else None
        if (s.role_id == a.role_id and other is not None and reg.capabilities[s.capability_id].platform == label
                and other.input_model.model_json_schema() == impl.input_model.model_json_schema()):
            return s
    return None


def run_annex(brain: Any, a: Annex, plan: ExecutionPlan, ctx: ExecutionContext, obj: NormalizedObjective,
              prior: dict[str, dict[str, Any]], execution_id: str, step_id: str) -> dict[str, Any]:
    """Rebuild the source step's inputs with the real input builders and run the capability once for the target
    workflow. Pure apart from the builders' reads; nothing is recorded here."""
    reg = getattr(brain, "registry", None)
    disabled = frozenset(getattr(reg, "disabled_roles", frozenset())) | frozenset(getattr(reg, "retired_roles", frozenset()))
    inputs = brain.build_inputs(plan, step_id, ctx, obj, prior, execution_id)
    if a.triple in OWN:
        inputs = OWN[a.triple].inputs(plan, inputs, prior)
    return run_supporting(annex_registry(disabled), a.role_id, a.capability_id, a.workflow_id, inputs)


def _execution(brain: Any, tid: str, brand: str, eid: str, workflow_id: str, what: str) -> dict[str, Any]:
    r = brain.store.get(tid, brand, eid)
    if r is None:
        raise ClientError(404, "NOT_FOUND", f"{what} execution not found")
    if r["spec_workflow_id"] != workflow_id:
        raise ClientError(409, "WRONG_WORKFLOW", f"the {what} execution must be a {workflow_id} run",
                          {"workflow_id": r["spec_workflow_id"]})
    if ExecutionStatus(r["status"]) not in TERMINAL:
        raise ClientError(409, "EXECUTION_NOT_FINISHED", f"the {what} execution is {r['status']}")
    return r


def record_annex(brain: Any, p: Principal, proposal_id: str, brand_id: str, target_id: str, source_id: str | None,
                 idem: str) -> tuple[dict[str, Any], bool]:
    """Run one enabled annex and append it to the target execution. Idempotent per target and key."""
    from brain_nexus.workflows.automation.store import AUTHOR_ROLES

    a = ANNEXES.get(proposal_id)
    if a is None:
        raise ClientError(404, "NOT_FOUND", "unknown proposed annex")
    if is_client(p) or not p.roles & AUTHOR_ROLES:
        raise ClientError(403, "FORBIDDEN", "an internal author runs a proposed annex")
    if p.scope.brand_id not in (None, brand_id):
        raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
    if proposal_id not in enabled():
        raise ClientError(409, "PROPOSAL_DISABLED", f"list {proposal_id} in {ENV_VAR} to run it (sandbox only)")
    tid = p.scope.tenant_id
    target = _execution(brain, tid, brand_id, target_id, a.workflow_id, "target")
    if a.source_workflow_id == a.workflow_id:
        if source_id not in (None, target_id):
            raise ClientError(422, "VALIDATION_FAILED", "this annex reads the target execution itself")
        source = target
    else:
        if source_id is None:
            raise ClientError(422, "VALIDATION_FAILED", f"source_execution_id ({a.source_workflow_id}) is required")
        source = _execution(brain, tid, brand_id, source_id, a.source_workflow_id, "source")
    if not source["plan"]:
        raise ClientError(409, "SOURCE_NOT_USABLE", "the source execution has no plan")
    plan = ExecutionPlan.model_validate(source["plan"])
    step = source_step(annex_registry(), a, plan)
    views = {s["step_id"]: s for s in source["steps"] or []}
    done = SUPPORTED_STEP | ({"DRAFT"} if a.triple in OWN else set())  # W07 step 4 ends as a draft; its review is read too
    if step is None or views.get(step.step_id, {}).get("status") not in done:
        raise ClientError(409, "SOURCE_NOT_USABLE", f"the source run has no completed step with {a.capability_id}'s input")
    dup = _recorded(brain, tid, brand_id, target["execution_id"], idem)
    if dup is None:
        prior = {k: v["output"] for k, v in views.items() if v.get("output") is not None}
        run = run_annex(brain, a, plan, ExecutionContext.model_validate(source["context"]),
                        NormalizedObjective.model_validate(source["normalized"]), prior, str(source["execution_id"]),
                        step.step_id)
        payload = {"proposed_annex": a.proposal_id, "proposal_status": STATUS, "advisory": True, "synthetic": True,
                   "source_execution_id": str(source["execution_id"]), "source_workflow_id": a.source_workflow_id,
                   "source_step_id": step.step_id, "source_plan_sha256": plan.plan_sha256, "requested_by": p.actor_id,
                   "idempotency_key": idem, "supporting_run": run}
        with brain.db.scoped(tid, brand_id) as conn:  # the row lock serializes two requests with one key
            row = brain.store._locked(conn, str(target["execution_id"]))
            dup = _find(conn, target["execution_id"], idem)
            if dup is None:
                from brain_nexus.core.contracts import EventStatus

                brain.store._event(conn, row, "routing", payload, role_id=a.role_id, capability_id=a.capability_id)
                brain.store._audit(conn, row, "brain.proposed_annex.recorded", EventStatus.accepted,
                                   {k: v for k, v in payload.items() if k != "supporting_run"})
                return _view(target, payload), True
    if (dup["proposed_annex"], dup["source_execution_id"]) != (a.proposal_id, str(source["execution_id"])):
        raise ClientError(409, "IDEMPOTENCY_CONFLICT", "this key was used for another annex run")
    return _view(target, dup), False


def _find(conn: Any, execution_id: Any, idem: str) -> dict[str, Any] | None:
    return conn.execute(text("SELECT payload FROM brain_execution_events WHERE execution_id=:e AND kind='routing' AND"
                             " payload ? 'proposed_annex' AND payload->>'idempotency_key'=:k ORDER BY seq LIMIT 1"),
                        {"e": execution_id, "k": idem}).scalar()


def _recorded(brain: Any, tid: str, brand: str, execution_id: Any, idem: str) -> dict[str, Any] | None:
    with brain.db.scoped(tid, brand) as conn:
        return _find(conn, execution_id, idem)


def _view(target: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    run = payload["supporting_run"]
    return {"proposal_id": payload["proposed_annex"], "proposal_status": payload["proposal_status"], "advisory": True,
            "target_execution_id": str(target["execution_id"]), "target_status": target["status"],
            "source_execution_id": payload["source_execution_id"], "source_step_id": payload["source_step_id"],
            "run_status": run["status"], "reason": run.get("reason"), "output": run.get("output"),
            "warnings": run.get("warnings") or [], "synthetic": True}


def catalog() -> list[dict[str, Any]]:
    on = enabled()
    return [{"proposal_id": a.proposal_id, "role_id": a.role_id, "capability_id": a.capability_id,
             "workflow_id": a.workflow_id, "source_workflow_id": a.source_workflow_id, "status": STATUS,
             "enabled": a.proposal_id in on} for a in ANNEXES.values()]


__all__ = ["ANNEXES", "BY_TRIPLE", "NOT_PLACEABLE", "Annex", "annex_registry", "catalog", "enabled", "record_annex",
           "run_annex", "source_step"]
