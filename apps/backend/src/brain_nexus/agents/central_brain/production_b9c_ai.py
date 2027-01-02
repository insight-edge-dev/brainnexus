"""Production-run intelligence tasks through the provider gateway (Batch 9 lane 3; sandbox, pre-T00).

``StageAI`` runs a Central Brain intelligence task (``intelligence.tasks``) for one production-run stage and returns the
output plus a provenance record that states exactly where the output came from:

* ``deterministic``: the task's own deterministic fallback (no handle, a closed gate, a refused reservation, a
  provider error or an answer still invalid after one repair). ``synthetic: true``; never described as AI output.
* ``mock``: a synthetic step reservation on the ``mock`` provider (``ProviderGateway.reserve``), a ``BudgetedHandle``
  bound to it, the ``MockAdapter`` answers, then ``settle``. ``synthetic: true``; never described as AI output.
* ``real``: ONLY when the caller asked for ``real`` AND every local and DB-held real-run gate passes
  (``staging_eval.real_run_refusals``: not a test environment, named human operator, provider config + adapter
  enabled, credential present, owner-verified purpose route and price, positive run ceiling within the APPROVED cap,
  staging authorization, independent billing approval, kill switches, adapter registered). Then every request goes
  through ``RunExecuteHandle`` -> ``ProviderGateway.execute`` (own reservation per request, ADR-0017 order, staged
  limits, settle with provider-reported usage). Provenance records provider, model and the provider request ref.

The run-level refusals are computed once, before any reservation; with any refusal the stage falls back to the
deterministic output and the refusal codes are recorded (fail closed). Nothing here reads a secret value.
"""

from __future__ import annotations

import os
import threading
import uuid
from collections.abc import Callable, Mapping
from types import SimpleNamespace
from typing import Any, Literal

from brain_nexus.agents.central_brain import prompt_release, role_context
from brain_nexus.agents.central_brain.intelligence.base import BrainTaskSpec, run_brain_task
from brain_nexus.agents.central_brain.intelligence.company_tasks import COMPANY_TASK_PURPOSE, COMPANY_TASKS
from brain_nexus.agents.central_brain.intelligence.evaluation import TASK_PURPOSE
from brain_nexus.agents.central_brain.intelligence.provider_schema import GatewaySchemaHandle
from brain_nexus.agents.central_brain.intelligence.release_tasks import RELEASE_TASK_PURPOSE, RELEASE_TASKS
from brain_nexus.agents.central_brain.intelligence.review_tasks import REVIEW_TASK_PURPOSE, REVIEW_TASKS
from brain_nexus.agents.central_brain.intelligence.script_task import SCRIPT_TASK_PURPOSE, SCRIPT_WRITING
from brain_nexus.agents.central_brain.intelligence.tasks import (
    AGENT_SELECTION,
    COMPLIANCE_ASSIST,
    CONTENT_STRATEGY,
    CREATIVE_DIRECTION,
    DECOMPOSITION,
    EVALUATION,
    FINANCIAL_CLAIMS,
    OPPORTUNITY_DISCOVERY,
    OPTIMIZATION,
    RESEARCH_PLAN,
    TOPIC_IDEATION,
)
from brain_nexus.agents.central_brain.model_tasks import TaskBinding
from brain_nexus.connectors.provider_types import ProviderRequest, ProviderResponse
from brain_nexus.core.contracts import Decision

AiMode = Literal["deterministic", "mock", "real"]
# The intelligence tasks a production run uses (stage key -> spec).
PRODUCTION_TASKS: dict[str, BrainTaskSpec] = {
    "opportunity_discovery": OPPORTUNITY_DISCOVERY,
    "topic_selection": TOPIC_IDEATION,
    "content_strategy": CONTENT_STRATEGY,
    "claim_extraction": FINANCIAL_CLAIMS,
    "compliance": COMPLIANCE_ASSIST,
    "creative_direction": CREATIVE_DIRECTION,
    "evaluation": EVALUATION,
    # Final mission fm-3-brain: research planning (stage 1), goal decomposition (stage 5) and optimization proposals
    # (stage 19) run as advisory tasks next to the deterministic stage work.
    "research": RESEARCH_PLAN,
    "agent_delegation": DECOMPOSITION,
    "optimization": OPTIMIZATION,
}
# Tasks a stage runs in addition to its own (key -> spec); admitted/decided by deterministic code only.
AUX_TASKS: dict[str, BrainTaskSpec] = {"agent_selection": AGENT_SELECTION, "script": SCRIPT_WRITING}
PURPOSE_OF: dict[str, str] = {**TASK_PURPOSE, **SCRIPT_TASK_PURPOSE, **REVIEW_TASK_PURPOSE, **RELEASE_TASK_PURPOSE, **COMPANY_TASK_PURPOSE}
ALL_TASKS: dict[str, BrainTaskSpec] = {**PRODUCTION_TASKS, **AUX_TASKS}
# Mission 47: the checks of a finished piece have their own ``StageAI`` (another role and run); a maker's never asks for them
ASKABLE: dict[str, BrainTaskSpec] = {**ALL_TASKS, **REVIEW_TASKS, **RELEASE_TASKS, **COMPANY_TASKS}
# Output origin per provenance kind (what the UI shows; human-approved knowledge is labelled by the stage).
ORIGIN = {"real": "real_provider", "mock": "mock_provider", "deterministic": "deterministic"}
# Calling identity per stage: an existing pinned (role, capability, workflow) attribution, as in the staging
# evaluation harness (attribution only: this registers no capability).
ATTRIBUTION = {"role_id": "A15", "capability_id": "C096", "workflow_id": "W12"}
MOCK_PROVIDER, REAL_PROVIDER = "mock", "openai"


class _OneAtATime:
    """Mission 44: stages of a run may run at the same time; its real handle checks the run ceiling and adds the cost in
    two steps, so the requests of one run pass it one after another (otherwise two could pass the same ceiling)."""

    def __init__(self, inner: Any):
        self.inner, self._lock = inner, threading.Lock()  # "inner": what model_tasks looks through

    def execute(self, request: ProviderRequest, *, cancel: Any = None) -> ProviderResponse:
        with self._lock:
            return self.inner.execute(request, cancel=cancel)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)


RealGate = Callable[["StageAI"], list[dict[str, str]]]
RealHandleFactory = Callable[..., Any]


def _mock_units(spec: BrainTaskSpec) -> int:
    return (spec.repair_budget + 1) * (spec.max_output_units + spec.max_context_chars + 4000)


class _Recorder:
    """Wraps an execute handle; records what each response says about itself (never the output text)."""

    def __init__(self, inner: Any, route: Callable[[ProviderRequest], ProviderRequest] | None = None):
        self.inner, self.route = inner, route
        self.responses: list[dict[str, Any]] = []
        self.errors: list[str] = []

    def execute(self, request: ProviderRequest, *, cancel: Any = None) -> ProviderResponse:
        req = self.route(request) if self.route is not None else request
        try:
            resp = self.inner.execute(req, cancel=cancel)
        except Exception as e:  # noqa: BLE001 - recorded, re-raised (the task runner falls back)
            self.errors.append(f"{type(e).__name__}: {str(e)[:160]}")
            raise
        u = resp.usage
        self.responses.append({"idempotency_key": resp.idempotency_key, "provider_id": resp.provider_id,
                               "model_id": resp.model_id, "provider_request_ref": resp.provider_request_ref,
                               "synthetic": bool(resp.synthetic), "latency_ms": resp.latency_ms,
                               "input_units": getattr(u, "input_units", None),
                               "output_units": getattr(u, "output_units", None),
                               "cost_microcredits": getattr(u, "cost_microcredits", None)})
        return resp


def default_real_gate(ai: "StageAI") -> list[dict[str, str]]:
    """Every missing pre-condition of a real run (empty = all local and DB-held gates pass)."""
    from brain_nexus.connectors import staging_eval as se

    data, problem = se.load_provider_config(ai.environ)
    ai.provider_config = data
    scope = ai.scope
    model_ids: list[str | None] = []
    routes_refused: list[str] = []
    for spec in (s for k, s in ASKABLE.items() if k in ai.tasks):
        m, why = se.route_for(data, se.probe_request(scope.tenant_id, scope.brand_id, spec.operation,
                                                     spec.complexity, PURPOSE_OF[spec.task_kind]))
        model_ids.append(m)
        if why:
            routes_refused.append(f"{spec.task_kind}: {why}")
    ids = sorted(set(model_ids), key=str)
    items = se.real_run_refusals(ai.gateway, ai.principal, data, problem, ids, routes_refused, ai.max_microcredits,
                                 ai.environ, instead=_development(ai, ids))
    return [{"code": g.code, "detail": g.detail} for g in items]


def _development(ai: "StageAI", model_ids: list[Any]) -> tuple[int, list[dict[str, str]]] | None:
    """The limit of the owner's development authorization (PROPOSED ADR-0072), or of a client's paid run (PROPOSED ADR-0076),
    and what it still misses; ``None``: there is none and the staging records decide, as for every media order
    (``benchmark.live``)."""
    from brain_nexus.connectors import client_spend as cs
    from brain_nexus.connectors import development_mode as dev

    t, gw = ai.scope.tenant_id, ai.gateway
    if getattr(gw, "paid_run", None) is not None:  # the amount of each order is checked when it is placed
        with gw.db.scoped(t, ai.scope.brand_id) as conn:
            no = [{"code": c.split(":")[0], "detail": cs.details([c])} for c in cs.order_problems(conn, gw, ai.principal, "openai", 0)]
            most = int(cs.limit_of(conn, gw, "openai")["max_microcredits"])
        if not gw.real_execution_enabled():
            no = [{"code": "REAL_EXECUTION_DISABLED", "detail": "BN_PROVIDER_REAL_ENABLED is not 1"}, *no]
        return most, no
    with gw.db.scoped(t) as conn:
        a = gw.development(conn, t, "openai")
        if a is None:
            return None
        out = dev.problems(conn, a, config_sha256=gw.provider_config_sha256, model_ids=model_ids, actor_id=ai.principal.actor_id,
                           human=bool(getattr(ai.principal, "human", False)), facts=dev.facts_of(gw))
    if not gw.real_execution_enabled():
        out = [{"code": "REAL_EXECUTION_DISABLED", "detail": "BN_PROVIDER_REAL_ENABLED is not 1"}, *out]
    return int(dev.limit_of(a)["max_microcredits"]), [{"code": m["code"], "detail": m["detail"]} for m in out]


def default_real_handle(gateway: Any, principal: Any, scope: Any, run_id: str, max_microcredits: int | None) -> Any:
    from brain_nexus.connectors.provider_gateway import RunExecuteHandle

    return RunExecuteHandle(gateway, principal, scope, run_id, max_microcredits)


def default_router(ai: "StageAI") -> Callable[[ProviderRequest, str], ProviderRequest] | None:
    """The owner-verified purpose route (model id) applied before the gateway; None without a config."""
    from brain_nexus.connectors import model_routing as mr

    data = ai.provider_config or {}
    if not data:
        return None
    prs, routes, rates = mr.purpose_routes_from(data), mr.routes_from(data), mr.rates_from(data)

    def route(r: ProviderRequest, purpose: str) -> ProviderRequest:
        # the task request already carries options["purpose"] (model_tasks); the stage purpose is the fallback
        tagged = r.model_copy(update={"options": {mr.PURPOSE_OPTION: purpose, **r.options}})
        return mr.resolve_purpose(tagged, prs, routes, rates)

    return route


class StageAI:
    def __init__(self, gateway: Any, principal: Any, scope: Any, *, run_id: str, mode: AiMode = "mock",
                 max_microcredits: int | None = None, registry: Any = None, real_gate: RealGate | None = None,
                 real_handle_factory: RealHandleFactory | None = None,
                 router: Callable[["StageAI"], Any] | None = None, environ: Mapping[str, str] | None = None,
                 tasks: frozenset[str] | None = None, attribution: Mapping[str, str] | None = None):
        # the tasks a real run gives to the model; the others are answered by their own rules (Mission 44: "script" only)
        self.tasks = tasks if tasks is not None else frozenset(ALL_TASKS)
        self.attribution = dict(attribution or ATTRIBUTION)
        self.language: str | None = None  # of the piece; the runner sets it, knowledge in another language stays out
        self.gateway, self.principal, self.scope, self.run_id = gateway, principal, scope, run_id
        self.requested_mode: AiMode = mode
        self.max_microcredits = max_microcredits
        self.registry = registry
        self.environ = os.environ if environ is None else environ
        self.provider_config: dict[str, Any] | None = None
        self.refusals: list[dict[str, str]] = []
        self.real_handle: Any = None
        self._route = None
        if mode == "real":
            if max_microcredits is None or max_microcredits <= 0:
                self.refusals.append({"code": "MAX_MICROCREDITS_MISSING",
                                      "detail": "a positive run ceiling (max_microcredits) is required"})
            try:
                self.refusals += [r for r in (real_gate or default_real_gate)(self)
                                  if not any(x["code"] == r["code"] for x in self.refusals)]
            except Exception as e:  # noqa: BLE001 - an unreadable gate is a closed gate
                self.refusals.append({"code": "REAL_GATE_UNAVAILABLE", "detail": type(e).__name__})
            if not self.refusals:
                self.real_handle = _OneAtATime((real_handle_factory or default_real_handle)(
                    gateway, principal, scope, run_id, max_microcredits))
                self._route = (router or default_router)(self)
        self.effective_mode: AiMode = ("real" if self.real_handle is not None else "deterministic") \
            if mode == "real" else mode

    def summary(self) -> dict[str, Any]:
        return {"requested_mode": self.requested_mode, "effective_mode": self.effective_mode,
                "max_microcredits": self.max_microcredits, "real_gate_refusals": list(self.refusals),
                "real_spent_microcredits": int(getattr(self.real_handle, "spent_microcredits", 0) or 0),
                "real_halted": getattr(self.real_handle, "halted", None)}

    def run(self, stage_key: str, inp: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        """Run the stage's task; returns (output as JSON, provenance)."""
        spec = ASKABLE[stage_key]
        att = self.attribution
        inp, context = role_context.of_stage(self, stage_key, spec.task_kind, inp)
        rid = None
        units = 0
        inner: Any = None
        note: str | None = None
        provider_id = MOCK_PROVIDER
        if self.effective_mode == "mock":
            units = _mock_units(spec)
            out = self.gateway.reserve(self.principal, self.scope, MOCK_PROVIDER, units,
                                       f"{self.run_id}:{stage_key}:{uuid.uuid4().hex[:8]}",
                                       {"task_id": self.run_id, "correlation_id": self.run_id,
                                        "purpose": "production_run_mock"})
            if out.decision is Decision.ALLOW:
                from brain_nexus.connectors.provider_gateway import BudgetedHandle

                rid = out.reservation_id
                inner = BudgetedHandle(self.gateway, self.principal, rid, units)
            else:
                note = f"MOCK_RESERVATION_REFUSED: {out.reason}"
        elif self.effective_mode == "real" and stage_key not in self.tasks:
            note = "NOT_ASKED: this run gives only its script to the model"
        elif self.effective_mode == "real":
            inner, provider_id = self.real_handle, REAL_PROVIDER
        elif self.requested_mode == "real":
            note = "REAL_GATES_CLOSED: " + ", ".join(sorted({r["code"] for r in self.refusals}))
        route = None
        if self.effective_mode == "real" and self._route is not None:
            def route(r: ProviderRequest, _p=PURPOSE_OF[spec.task_kind]) -> ProviderRequest:
                return self._route(r, _p)
        rec = _Recorder(GatewaySchemaHandle(inner), route) if inner is not None else None
        rt = SimpleNamespace(
            binding=TaskBinding(tenant_id=self.scope.tenant_id, brand_id=self.scope.brand_id,
                                workflow_id=att["workflow_id"], step_id=f"production-{stage_key}", run_id=self.run_id,
                                correlation_id=self.run_id, provider_id=provider_id,
                                mode="provider" if rec is not None else "deterministic",
                                prompts=prompt_release.of_gateway(self.gateway, self.registry)),
            handle=rec, step=SimpleNamespace(role_id=att["role_id"], capability_id=att["capability_id"]))
        try:
            res = run_brain_task(spec, inp, rt, registry=self.registry)
        finally:
            if rid is not None:
                self.gateway.settle(self.principal, rid, inner.used_units)
        p = res.provenance
        role_context.keep_stage(self, stage_key, spec.task_kind, context, res)
        responses = rec.responses if rec is not None else []
        if p.fallback_used:
            kind = "deterministic"
        elif responses and all(not r["synthetic"] for r in responses):
            kind = "real"
        else:
            kind = "mock"
        prov = {
            "kind": kind, "task_kind": spec.task_kind, **({"prompt_version": v} if (v := res.record.prompt_version) else {}),
            "settings": res.record.settings,
            "template": f"{p.template_id}@{p.template_version}", "template_sha256": p.template_sha256,
            "provider_id": p.provider_id if kind != "deterministic" else "none",
            "model_id": p.model_route if kind == "real" else ("mock" if kind == "mock" else "deterministic"),
            "synthetic": kind != "real", "ai_generated": kind == "real",
            "fallback_used": p.fallback_used, "fallback_reason": note or p.fallback_reason,
            "provider_attempted": (provider_id if rec is not None else None),
            "requests": responses, "provider_errors": rec.errors if rec is not None else [],
            "reservation": ({"reservation_id": str(rid), "provider_id": MOCK_PROVIDER, "units": units,
                             "units_used": int(getattr(inner, "used_units", 0) or 0)} if rid is not None else None),
            "budget": ({"run_ceiling_microcredits": self.max_microcredits,
                        "spent_microcredits": int(getattr(self.real_handle, "spent_microcredits", 0) or 0),
                        "per_request_reservation": "ProviderGateway.execute"} if kind == "real" or (
                self.effective_mode == "real") else None),
            "input_sha256": p.input_sha256, "prompt_sha256": p.prompt_sha256, "attempts": p.attempts,
            "guard_findings": list(p.guard_findings), "live_validated": False,
            # Final mission fm-3-brain: the accepted answer's source and the UI-facing origin label.
            "answer_source": p.answer_source, "origin": ORIGIN[kind],
            **({"context": role_context.brief(context)} if context is not None else {}),
        }
        return res.output.model_dump(mode="json"), prov


__all__ = ["ALL_TASKS", "ASKABLE", "ATTRIBUTION", "AUX_TASKS", "AiMode", "ORIGIN", "PRODUCTION_TASKS", "StageAI", "default_real_gate"]
