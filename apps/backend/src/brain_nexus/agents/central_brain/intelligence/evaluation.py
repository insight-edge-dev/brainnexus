"""Staging evaluation of the twelve Central Brain intelligence tasks through the provider gateway (Batch 7 lane A).

``evaluate_tasks`` runs each selected ``BrainTaskSpec`` with ``run_brain_task`` on a runtime whose handle is the
gateway (never an adapter, never an SDK client):

* ``mode="mock"`` (default): per task a synthetic step reservation (``ProviderGateway.reserve`` on the mock provider)
  and a ``BudgetedHandle`` bound to it -> ``BudgetedHandle.execute`` -> ``MockAdapter`` (synthetic) -> settle. Mock
  traffic is never recorded in the staging usage ledger and the report is ``synthetic: true``, not evidence.
* ``mode="real"``: first ``staging_eval.real_run_refusals`` (every local and DB-held gate at once). Any refusal =>
  report ``REFUSED`` with zero provider requests. Only when everything passes: ``RunExecuteHandle`` -> per request
  ``ProviderGateway.execute`` (own reservation, ADR-0017 order, staging-evaluation gates, staged limits by run id,
  settle with provider-reported usage into ``staging_usage_records``; UNCERTAIN halts the run for reconciliation).
  The purpose route of each task is applied before the gateway (``model_routing.resolve_purpose``).

Task inputs default to ``SAMPLE_INPUTS`` (synthetic sample data, financial-education theme). The report records,
per task, schema validity of the provider answer, deterministic quality checks, guard findings, latency, tokens,
cost (UNKNOWN when unknown) and a ``FailureClass``.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from brain_nexus.agents.central_brain.intelligence.base import BrainContext, BrainTaskSpec, run_brain_task
from brain_nexus.agents.central_brain.intelligence.provider_schema import GatewaySchemaHandle
from brain_nexus.agents.central_brain.intelligence.tasks import BRAIN_TASKS
from brain_nexus.agents.central_brain.model_tasks import TaskBinding
from brain_nexus.connectors import model_routing as mr
from brain_nexus.connectors import staging_eval as se
from brain_nexus.connectors.provider_types import ProviderError, ProviderRequest, ProviderResponse
from brain_nexus.core.contracts import Decision, format_utc, utc_now_ms

# Purpose of each intelligence task (routing hint; the purpose route decides the model, never the task).
TASK_PURPOSE: dict[str, str] = {
    "brain_decomposition": "advanced_reasoning",
    "brain_agent_selection": "structured_output",
    "brain_research_plan": "research_planning",
    "brain_opportunity_discovery": "structured_output",
    "brain_topic_ideation": "economical_generation",
    "brain_content_strategy": "advanced_reasoning",
    "brain_contextual_generation": "economical_generation",
    "brain_creative_direction": "creative_direction",
    "brain_financial_claims": "financial_claim_extraction",
    "brain_compliance_assist": "compliance_assistance",
    "brain_optimization": "structured_output",
    "brain_evaluation": "structured_output",
}
# The harness runs tasks in the context of one existing, executable registry triple (attribution only; this adds
# no capability). Validated against the registry when one is given.
EVAL_ATTRIBUTION = {"role_id": "A15", "capability_id": "C096", "workflow_id": "W12"}
SYNTHETIC_PROVIDER = "mock"
REAL_PROVIDER = "openai"

_KN = [{"item_id": "k1", "text": "Leverage increases both gains and losses."},
       {"item_id": "k2", "text": "A stop-loss closes a position at a pre-set level."}]
# Synthetic sample inputs (not client data). One per task.
SAMPLE_INPUTS: dict[str, dict[str, Any]] = {
    "brain_decomposition": {"goal": "Explain leverage risk to beginners", "workflow_id": "W12", "max_steps": 3,
                            "knowledge": _KN},
    "brain_agent_selection": {"need": "write the daily editorial digest", "workflow_id": "W12", "max_roles": 2},
    "brain_research_plan": {"question": "How does leverage affect losses?", "max_steps": 2, "knowledge": _KN},
    "brain_opportunity_discovery": {"focus": "risk education", "knowledge": _KN,
                                    "signals": [{"item_id": "s1", "text": "Many ask about stops."}]},
    "brain_topic_ideation": {"theme": "risk basics", "platform": "telegram", "max_items": 2, "knowledge": _KN},
    "brain_content_strategy": {"objective": "educate beginners", "knowledge": _KN},
    "brain_contextual_generation": {"brief": "short post on leverage", "knowledge": _KN, "max_sentences": 3},
    "brain_creative_direction": {"brief": "calm explainer", "medium": "carousel", "knowledge": _KN},
    "brain_financial_claims": {"text": "Leverage of 10x turns a 5% move into 50%. Stocks will rise next year."},
    "brain_compliance_assist": {"text": "Guaranteed profits! Join now.", "financial": True},
    "brain_optimization": {"objective": "improve completion",
                           "metrics": [{"item_id": "m1", "name": "completion_rate", "value": 0.4,
                                        "period": "2026-W50"}]},
    "brain_evaluation": {"candidate": "Leverage increases both gains and losses. Use a stop-loss.",
                         "criteria": ["clarity"], "knowledge": _KN},
}


class EvaluationError(ValueError):
    """Invalid evaluation request (unknown task, bad input); ``code`` is stable."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


@dataclass
class _Telemetry:
    calls: int = 0
    latency_ms: int = 0
    reasons: list[str] = field(default_factory=list)
    error_kind: str | None = None
    charge: str | None = None
    model_id: str | None = None
    cached_input_units: int | None = None   # Batch 8 lane A: summed provider-reported detail (None = not reported)
    reasoning_units: int | None = None


def _add_opt(total: int | None, v: int | None) -> int | None:
    return total if v is None else (total or 0) + v


class _TelemetryHandle:
    """Wraps the gateway handle: optional purpose pre-routing, per-request latency and refusal reasons."""

    def __init__(self, inner: Any, pre_route: Callable[[ProviderRequest], ProviderRequest] | None,
                 clock: Callable[[], float]):
        self.inner, self.pre_route, self.clock, self.t = inner, pre_route, clock, _Telemetry()

    def execute(self, request: ProviderRequest, *, cancel: Any = None) -> ProviderResponse:
        self.t.calls += 1
        t0 = self.clock()
        try:
            req = self.pre_route(request) if self.pre_route is not None else request
            resp = self.inner.execute(req, cancel=cancel)
        except ProviderError as e:
            self.t.latency_ms += int((self.clock() - t0) * 1000)
            self.t.reasons.append(e.message.split(":", 1)[0][:80])
            self.t.error_kind, self.t.charge = e.kind.value, e.charge.value
            raise
        self.t.latency_ms += int(resp.latency_ms if resp.latency_ms is not None else (self.clock() - t0) * 1000)
        self.t.model_id = resp.model_id
        self.t.cached_input_units = _add_opt(self.t.cached_input_units, resp.usage.cached_input_units)
        self.t.reasoning_units = _add_opt(self.t.reasoning_units, resp.usage.reasoning_units)
        return resp


def _not_run(spec: BrainTaskSpec, provider_id: str, reason: str, failure: str) -> se.EvalItemReport:
    return se.EvalItemReport(
        task_kind=spec.task_kind, purpose=TASK_PURPOSE[spec.task_kind], operation=spec.operation.value,
        complexity=spec.complexity.value, provider_id=provider_id, model_id=None, outcome="NOT_RUN",
        schema_valid=False, checks=(), guard_findings=(), fallback_used=False, fallback_reason=None,
        failure_class=failure, error_kind=None, charge_status=None, gateway_reasons=(reason,), requests=0,
        latency_ms=None, input_units=0, output_units=0, cost_microcredits=0, cost_status="NONE",
        synthetic=provider_id == SYNTHETIC_PROVIDER)


def _item(spec: BrainTaskSpec, inp: Any, res: Any, tel: _Telemetry, provider_id: str,
          registry: Any) -> se.EvalItemReport:
    rec = res.record
    ctx = BrainContext(tenant_id="-", brand_id=None, registry=registry)
    try:
        data = spec.input_model.model_validate(inp)
        task_errs = list(spec.checks(res.output, data, ctx))
    except Exception as e:  # noqa: BLE001 - a check that cannot run is a failed check, never a crash
        task_errs = [f"check error: {type(e).__name__}"]
    checks = [se.QualityCheck(name="provider_answer_valid", passed=not res.provenance.fallback_used,
                              detail=res.provenance.fallback_reason or "")]
    checks += [se.QualityCheck(name=f"eval:{e.name}", passed=e.passed, detail=e.detail[:300]) for e in rec.evals]
    checks.append(se.QualityCheck(name="task_semantic_checks", passed=not task_errs, detail="; ".join(task_errs)[:300]))
    checks.append(se.QualityCheck(name="output_guard_clean", passed=not res.provenance.guard_findings,
                                  detail=f"{len(res.provenance.guard_findings)} finding(s)"))
    fc, kind = se.classify_failure(res.provenance.fallback_reason if res.provenance.fallback_used else None)
    u = rec.usage
    sent = tel.calls > 0
    return se.EvalItemReport(
        task_kind=spec.task_kind, purpose=TASK_PURPOSE[spec.task_kind], operation=spec.operation.value,
        complexity=spec.complexity.value, provider_id=provider_id, model_id=rec.model_id or tel.model_id,
        outcome="FALLBACK" if res.provenance.fallback_used else "MODEL_OUTPUT_VALID",
        schema_valid=any(a.outcome == "valid" for a in rec.attempts), checks=tuple(checks),
        guard_findings=tuple(res.provenance.guard_findings), fallback_used=res.provenance.fallback_used,
        fallback_reason=res.provenance.fallback_reason, failure_class=fc, error_kind=kind or tel.error_kind,
        charge_status=tel.charge, gateway_reasons=tuple(dict.fromkeys(tel.reasons)), requests=tel.calls,
        latency_ms=tel.latency_ms if sent else None,
        input_units=u.input_units if sent else 0, output_units=u.output_units if sent else 0,
        cost_microcredits=u.cost_microcredits if sent else 0, cost_status=_cost_status(sent, u),
        synthetic=res.provenance.synthetic,
        cached_input_units=tel.cached_input_units if sent else None,
        reasoning_units=tel.reasoning_units if sent else None)


def _cost_status(sent: bool, u: Any) -> str:
    """NONE = nothing charged (nothing sent, or every request refused without a charge); UNKNOWN never becomes 0."""
    if not sent:
        return "NONE"
    if u.charge_uncertain or u.cost_microcredits is None:
        return "UNKNOWN"
    return u.cost_status


def as_measurement(spec: BrainTaskSpec) -> BrainTaskSpec:
    """The spec with the fallback policy (evaluation/planning harnesses only; see ``evaluate_tasks``)."""
    from dataclasses import replace

    return spec if spec.on_invalid == "fallback" else replace(spec, on_invalid="fallback", claim_gate="none")


def _mock_units(spec: BrainTaskSpec) -> int:
    """A synthetic step budget that covers 1 + repair_budget requests of this task at the synthetic rate."""
    return (spec.repair_budget + 1) * (spec.max_output_units + spec.max_context_chars + 4000)


def evaluate_tasks(gateway: Any, principal: Any, *, mode: se.Mode = "mock", task_kinds: list[str] | None = None,
                   inputs: Mapping[str, dict[str, Any]] | None = None, max_microcredits: int | None = None,
                   data: dict[str, Any] | None = None, config_problem: str | None = None,
                   environ: Mapping[str, str] | None = None, registry: Any = None,
                   clock: Callable[[], float] = time.monotonic) -> se.EvalReport:
    """Run the selected intelligence tasks through the gateway and return the evaluation report (not persisted)."""
    from brain_nexus.connectors.provider_gateway import BudgetedHandle, RunExecuteHandle

    kinds = sorted(BRAIN_TASKS) if not task_kinds else list(dict.fromkeys(task_kinds))
    unknown = [k for k in kinds if k not in BRAIN_TASKS]
    if unknown:
        raise EvaluationError("UNKNOWN_TASK", f"unknown task kind(s): {', '.join(sorted(unknown))[:200]}")
    att = EVAL_ATTRIBUTION
    if registry is not None and (att["role_id"], att["capability_id"], att["workflow_id"]) not in registry.mappings:
        raise EvaluationError("ATTRIBUTION_INVALID", "the evaluation attribution is not a pinned registry triple")
    samples = {**SAMPLE_INPUTS, **(inputs or {})}
    scope = principal.scope
    run_id = f"seval-{uuid.uuid4().hex[:16]}"
    provider_id = REAL_PROVIDER if mode == "real" else SYNTHETIC_PROVIDER
    # Mission 38 lane C: the evaluation harness measures answer validity; its documented outcome for an answer still
    # invalid after the repairs is FALLBACK (the output is never used), so tasks that HOLD in production run here with
    # the fallback policy (same repair budget, same requests). Production paths keep on_invalid="hold".
    specs = [as_measurement(BRAIN_TASKS[k]) for k in kinds]
    for s in specs:  # validate every input before anything is reserved or sent
        try:
            s.input_model.model_validate(samples[s.task_kind])
        except Exception as e:  # noqa: BLE001
            raise EvaluationError("INPUT_INVALID", f"{s.task_kind}: input does not validate") from e
    refusals: list[se.GateItem] = []
    pre_route = None
    real_before = int(getattr(gateway, "real_calls", {}).get(REAL_PROVIDER, 0))
    if mode == "real":
        routes_refused: list[str] = []
        model_ids: list[str | None] = []
        for s in specs:
            m, why = se.route_for(data, se.probe_request(scope.tenant_id, scope.brand_id, s.operation, s.complexity,
                                                         TASK_PURPOSE[s.task_kind]))
            model_ids.append(m)
            if why:
                routes_refused.append(f"{s.task_kind}: {why}")
        refusals = se.real_run_refusals(gateway, principal, data, config_problem, sorted(set(model_ids), key=str),
                                        routes_refused, max_microcredits, environ)
        if not refusals:
            prs, routes, rates = mr.purpose_routes_from(data or {}), mr.routes_from(data or {}), mr.rates_from(data or {})

            def pre_route(r: ProviderRequest, purpose: str, _p=prs, _ro=routes, _ra=rates) -> ProviderRequest:
                tagged = r.model_copy(update={"options": {**r.options, mr.PURPOSE_OPTION: purpose}})
                return mr.resolve_purpose(tagged, _p, _ro, _ra)  # sets model_id, strips the purpose option

    items: list[se.EvalItemReport] = []
    status = "REFUSED" if refusals else "COMPLETED"
    real_handle = RunExecuteHandle(gateway, principal, scope, run_id, max_microcredits) \
        if mode == "real" and not refusals else None
    for s in specs:
        if refusals:
            items.append(_not_run(s, provider_id, "GATES_CLOSED", "SPEND_DENIED"))
            continue
        if real_handle is not None and real_handle.halted is not None:
            status = "HALTED"
            items.append(_not_run(s, provider_id, f"RUN_HALTED:{real_handle.halted}", "POLICY_HOLD"))
            continue
        rid = None
        if real_handle is None:
            units = _mock_units(s)
            out = gateway.reserve(principal, scope, SYNTHETIC_PROVIDER, units, f"{run_id}:{s.task_kind}",
                                  {"task_id": run_id, "correlation_id": run_id, "purpose": "staging_evaluation_mock"})
            if out.decision is not Decision.ALLOW:
                items.append(_not_run(s, provider_id, out.reason, "SPEND_DENIED"))
                continue
            rid = out.reservation_id
            inner: Any = BudgetedHandle(gateway, principal, rid, units)
        else:
            inner = real_handle
        route = None
        if mode == "real" and pre_route is not None:
            def route(r: ProviderRequest, _k=TASK_PURPOSE[s.task_kind]) -> ProviderRequest:
                return pre_route(r, _k)
        handle = _TelemetryHandle(GatewaySchemaHandle(inner), route, clock)
        rt = SimpleNamespace(
            binding=TaskBinding(tenant_id=scope.tenant_id, brand_id=scope.brand_id, workflow_id=att["workflow_id"],
                                step_id=f"eval-{s.task_kind}", run_id=run_id, correlation_id=run_id,
                                provider_id=provider_id, mode="provider"),
            handle=handle, step=SimpleNamespace(role_id=att["role_id"], capability_id=att["capability_id"]))
        try:
            res = run_brain_task(s, samples[s.task_kind], rt, registry=registry)
        finally:
            if rid is not None:
                gateway.settle(principal, rid, inner.used_units)
        items.append(_item(s, samples[s.task_kind], res, handle.t, provider_id, registry))
        if real_handle is not None and real_handle.halted is not None and status == "COMPLETED":
            status = "HALTED"
    real_calls = int(getattr(gateway, "real_calls", {}).get(REAL_PROVIDER, 0)) - real_before
    synthetic = mode != "real" or any(i.synthetic for i in items) or bool(refusals)
    notes = ["synthetic mock run: not evidence, cannot satisfy any gate"] if mode == "mock" else []
    if refusals:
        notes.append("real run refused before any reservation or provider request (paid execution OFF)")
    return se.EvalReport(
        report_id=se.new_report_id(), kind="brain_tasks", mode=mode, status=status, tenant_id=scope.tenant_id,
        brand_id=scope.brand_id, requested_by=principal.actor_id, run_id=run_id, created_at=format_utc(utc_now_ms()),
        max_microcredits=max_microcredits, gate_refusals=tuple(refusals), items=tuple(items),
        aggregate=se.aggregate(items, real_calls), attribution=dict(att), synthetic=synthetic,
        evidence_eligible=(mode == "real" and not refusals and not synthetic and status == "COMPLETED"),
        notes=tuple(notes))


__all__ = ["EVAL_ATTRIBUTION", "as_measurement", "EvaluationError", "SAMPLE_INPUTS", "TASK_PURPOSE", "evaluate_tasks"]
