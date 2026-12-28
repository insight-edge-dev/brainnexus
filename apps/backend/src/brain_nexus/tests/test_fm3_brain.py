"""Final mission lane fm-3-brain (DB-free; injected fakes and the synthetic MockAdapter only, no network, no secret).

* Mock answers are schema-valid: every intelligence task answered by the generic ``MockAdapter`` now passes the real
  guard / pydantic / provenance / semantic-check path (``answer_source = mock_synthetic_template``) instead of
  silently falling back; it stays ``synthetic`` and is never AI output. Real (non-synthetic) answers and scripted
  answers are never substituted.
* Model output can never authorize spend, approve itself, change scope or publish (ADR-0029 output guard), on the
  production-run path (``StageAI``) with a fake *real* handle.
* Production runs: the new advisory tasks (research planning, decomposition, agent selection + deterministic admission,
  optimization) and the typed ``activity`` status (current stage, roles, required action, holds, budget, origins).
"""

from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain.intelligence import BRAIN_TASKS, admit_delegation, run_brain_task
from brain_nexus.agents.central_brain.intelligence.claims_tasks import CLAIM_MAPPING, REVISION_PROPOSALS
from brain_nexus.agents.central_brain.intelligence.guard import authority_free
from brain_nexus.agents.central_brain.intelligence.mock_answers import SyntheticAnswerHandle, is_mock_synthetic
from brain_nexus.agents.central_brain.intelligence.tasks import AgentSelectionOut
from brain_nexus.agents.central_brain.model_tasks import ModelTaskHeld, TaskBinding
from brain_nexus.agents.central_brain.production_b9c import (
    STAGES,
    STAGE_COMPONENTS,
    ProductionRunActivity,
    _metric_points,
    activity,
)
from brain_nexus.agents.central_brain.production_b9c_ai import ALL_TASKS, ORIGIN, PRODUCTION_TASKS, StageAI
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.connectors.mock_adapter import MockAdapter, synthetic_rates
from brain_nexus.connectors.provider_types import CancelToken, ProviderResponse, Usage
from brain_nexus.core.contracts import Decision, Scope
from brain_nexus.tests.test_b6b_brain_intelligence import CASES
from brain_nexus.tests.wire_rules import wire_errors

REG = default_registry()
SCOPE = Scope(tenant_id="tenant-fm3", brand_id="brand-fm3", property_id=None)
PRINCIPAL = SimpleNamespace(actor_id="fm3-requester", scope=SCOPE, human=True, roles=frozenset({"publisher"}))
KN = [{"item_id": "k1", "text": "A stop-loss closes a position at a pre-set level."},
      {"item_id": "k2", "text": "Leverage increases both gains and losses."}]
METRICS = [{"item_id": "obs1", "name": "views", "value": 120.0, "period": "2026-12-01..2026-12-07"}]
STAGE_INPUTS = {
    "research": {"question": "risk basics", "max_steps": 3, "knowledge": KN},
    "opportunity_discovery": {"focus": "risk education", "knowledge": KN, "max_items": 2},
    "topic_selection": {"theme": "risk basics", "knowledge": KN},
    "content_strategy": {"objective": "educate beginners", "knowledge": KN},
    "agent_delegation": {"goal": "educate beginners", "workflow_id": "W06", "max_steps": 5, "knowledge": KN},
    "agent_selection": {"need": "whatsapp daily post", "workflow_id": "W06", "max_roles": 3},
    "claim_extraction": {"text": "Leverage of 10x turns a 5% move into 50%."},
    "compliance": {"text": "A stop-loss can limit a loss.", "financial": True},
    "creative_direction": {"brief": "calm explainer", "medium": "video", "knowledge": KN},
    "evaluation": {"candidate": "A stop-loss limits a loss.", "knowledge": KN},
    "optimization": {"objective": "improve reach", "metrics": METRICS, "max_items": 2},
    "script": {"topic": "risk basics", "format": "youtube_thumbnail", "knowledge": [
        {"item_id": "k1", "text": "A stop-loss order closes a trading position at a level that was set in advance."},
        {"item_id": "k2", "text": "Leverage increases both the potential gains and the potential losses of a position."}]},
}


class MockHandle:
    """The generic synthetic MockAdapter through an execute-only handle (no gateway, DB or socket)."""

    def __init__(self):
        self.adapter, self.calls = MockAdapter(), 0

    def execute(self, request, *, cancel=None):
        self.calls += 1
        return self.adapter.execute(request, timeout_s=5, cancel=cancel or CancelToken())

    # Mission 38 lane C: the budget hooks of a real execute handle (gateway estimate + remaining ceiling); tasks with
    # on_invalid="hold" reserve each attempt's own bound against them before sending.
    def estimate_microcredits(self, request):
        return 900

    def remaining_microcredits(self):
        return 1_000_000


class ScriptedHandle:
    def __init__(self, answer, *, synthetic, provider_id, ref):
        self.answer, self.synthetic, self.provider_id, self.ref, self.requests = answer, synthetic, provider_id, ref, []
        self.spent_microcredits, self.halted = 0, None

    def __call__(self, *a):  # usable as a real_handle_factory
        return self

    def execute(self, request, *, cancel=None):
        self.requests.append(request)
        self.spent_microcredits += 900
        return ProviderResponse(idempotency_key=request.idempotency_key, provider_id=self.provider_id,
                                model_id="fake-model-for-tests", operation=request.operation, output_json=self.answer,
                                usage=Usage(input_units=30, output_units=10, cost_microcredits=900,
                                            cost_status="KNOWN"),
                                provider_request_ref=self.ref, latency_ms=5, synthetic=self.synthetic)

    # Mission 38 lane C: the budget hooks of a real execute handle (gateway estimate + remaining ceiling); tasks with
    # on_invalid="hold" reserve each attempt's own bound against them before sending.
    def estimate_microcredits(self, request):
        return 900

    def remaining_microcredits(self):
        return 1_000_000


def _rt(handle, provider_id="mock"):
    return SimpleNamespace(
        binding=TaskBinding(tenant_id="t1", brand_id="b1", workflow_id="W12", step_id="s1", run_id="r1",
                            correlation_id="c1", provider_id=provider_id, mode="provider"),
        handle=handle, step=SimpleNamespace(role_id="A15", capability_id="C096"))


# ---- mock answers ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", sorted(BRAIN_TASKS))
def test_mock_adapter_answers_pass_the_real_validation_path(kind):
    h = MockHandle()
    res = run_brain_task(BRAIN_TASKS[kind], CASES[kind][0], _rt(h), registry=REG)
    p = res.provenance
    assert h.calls == 1 and p.fallback_used is False and p.fallback_reason is None, p
    assert p.answer_source == "mock_synthetic_template" and p.synthetic is True and p.provider_id == "mock"
    assert p.live_validated is False and authority_free(res.output.model_dump(mode="json"))
    assert res.record.synthetic is True and res.record.fallback_used is False


def test_mock_answers_can_be_switched_off_and_then_fall_back_as_before():
    # Mission 38 lane C: topic ideation now HOLDs (on_invalid="hold"); a fallback-policy task keeps the old behaviour
    h = MockHandle()
    res = run_brain_task(BRAIN_TASKS["brain_optimization"], CASES["brain_optimization"][0], _rt(h),
                         registry=REG, mock_answers=False)
    assert res.provenance.fallback_used is True and res.provenance.answer_source == "deterministic_fallback"
    assert res.provenance.fallback_reason == "OUTPUT_INVALID_AFTER_REPAIRS" and h.calls == 2
    h = MockHandle()
    with pytest.raises(ModelTaskHeld) as ei:
        run_brain_task(BRAIN_TASKS["brain_topic_ideation"], CASES["brain_topic_ideation"][0], _rt(h),
                       registry=REG, mock_answers=False)
    assert ei.value.reason.startswith("OUTPUT_INVALID_AFTER_REPAIRS") and h.calls == 2


def test_claims_tasks_mock_path_is_schema_valid():
    from brain_nexus.agents.central_brain.claims_b8b import run_claims_pipeline

    ev = [{"item_id": k["item_id"], "text": k["text"], "source_ref": "kb", "origin": "human", "approval": "APPROVED",
           "store": "memory_items"} for k in KN]
    rep = run_claims_pipeline(_rt(MockHandle()), {"text": "A stop-loss closes a position at a pre-set level.",
                                                  "evidence": ev}, role_id="A43", capability_id="C034")
    assert rep.mode == "mock_assisted" and rep.ai_generated is False and rep.synthetic is True
    assert {t.task_kind for t in rep.tasks} >= {CLAIM_MAPPING.task_kind} or rep.tasks
    assert all(c.independently_verified is False for c in rep.claims)
    assert REVISION_PROPOSALS.task_kind.startswith("brain_")


def test_real_answers_and_scripted_answers_are_never_substituted():
    bad = {"nope": 1}
    # a non-synthetic answer carrying a mock-looking reference: untouched -> invalid -> deterministic fallback
    # (Mission 38 lane C: topic ideation HOLDs on an invalid answer instead of falling back; untouched either way)
    real = ScriptedHandle(bad, synthetic=False, provider_id="mock", ref="mock-req-0000")
    with pytest.raises(ModelTaskHeld) as ei:
        run_brain_task(BRAIN_TASKS["brain_topic_ideation"], CASES["brain_topic_ideation"][0], _rt(real),
                       registry=REG)
    assert [a.outcome for a in ei.value.attempts] == ["invalid", "invalid"]
    # a synthetic answer from another provider: untouched
    other = ScriptedHandle(bad, synthetic=True, provider_id="openai", ref="mock-req-0001")
    with pytest.raises(ModelTaskHeld):
        run_brain_task(BRAIN_TASKS["brain_topic_ideation"], CASES["brain_topic_ideation"][0], _rt(other, "openai"),
                       registry=REG)
    # a valid non-synthetic answer is reported as provider output (never as mock)
    good = ScriptedHandle(CASES["brain_topic_ideation"][1], synthetic=False, provider_id="openai", ref="req_1")
    res = run_brain_task(BRAIN_TASKS["brain_topic_ideation"], CASES["brain_topic_ideation"][0], _rt(good, "openai"),
                         registry=REG)
    assert res.provenance.answer_source == "provider" and res.provenance.synthetic is False


def test_synthetic_answer_handle_only_rewrites_generic_mock_answers():
    resp = ProviderResponse(idempotency_key="k", provider_id="mock", model_id="mock-text", operation="structured",
                            output_json={"x": "synthetic-1"}, usage=Usage(input_units=1, output_units=1),
                            provider_request_ref="mock-req-abc", synthetic=True)
    assert is_mock_synthetic(resp)
    assert not is_mock_synthetic(resp.model_copy(update={"synthetic": False}))
    assert not is_mock_synthetic(resp.model_copy(update={"provider_request_ref": "req_live_1"}))
    assert not is_mock_synthetic(resp.model_copy(update={"provider_id": "openai"}))
    h = SyntheticAnswerHandle(SimpleNamespace(execute=lambda r, cancel=None: resp), lambda: {"ok": True})
    req = SimpleNamespace(json_schema={"type": "object"})
    out = h.execute(req)
    assert out.output_json == {"ok": True} and out.synthetic is True and h.substituted == 1


# ---- StageAI: mock mode end to end through a reservation-bound handle ------------------------------------------------
class _UnitRateDB:
    """``BudgetedHandle._unit_rate`` reads the reservation's provider id; the fake answers ``mock``."""

    @contextmanager
    def scoped(self, *a):
        yield SimpleNamespace(execute=lambda *q, **k: SimpleNamespace(scalar_one_or_none=lambda: "mock",
                                                                      mappings=list))  # no released instruction


class MockGateway:
    """Stands in for ``ProviderGateway``: ALLOWs the synthetic mock reservation and answers with the MockAdapter."""

    route_resolver = None  # Mission 38 lane C: what ``estimate_request`` and ``BudgetedHandle`` read from a gateway

    def __init__(self):
        self.adapter, self.reserved, self.settled = MockAdapter(), [], []
        self.rates = synthetic_rates()
        self.registry = {"mock": SimpleNamespace(kind="mock", rate_microcredits_per_unit=1)}
        self.db = _UnitRateDB()

    def reserve(self, principal, scope, provider_id, units, key, meta):
        self.reserved.append((provider_id, units))
        return SimpleNamespace(decision=Decision.ALLOW, reason="ok", reservation_id=f"res-{len(self.reserved)}")

    def settle(self, principal, rid, used):
        self.settled.append((rid, used))

    def _execute_guarded(self, principal, scope, request, cancel, handle=None):
        return SimpleNamespace(decision=Decision.ALLOW, error=None,
                               response=self.adapter.execute(request, timeout_s=5, cancel=cancel))


@pytest.mark.parametrize("key", sorted(ALL_TASKS))
def test_stage_ai_mock_mode_yields_validated_mock_output(key):
    gw = MockGateway()
    ai = StageAI(gw, PRINCIPAL, SCOPE, run_id="run-fm3-1", mode="mock", registry=REG)
    out, prov = ai.run(key, STAGE_INPUTS[key])
    assert gw.reserved and gw.reserved[0][0] == "mock" and len(gw.settled) == 1
    assert prov["kind"] == "mock" and prov["origin"] == "mock_provider", prov
    assert prov["answer_source"] == "mock_synthetic_template" and prov["fallback_used"] is False
    assert prov["synthetic"] is True and prov["ai_generated"] is False and prov["model_id"] == "mock"
    assert prov["requests"] and all(r["synthetic"] and r["provider_id"] == "mock" for r in prov["requests"])
    assert out and authority_free(out)


def test_stage_task_inputs_cover_every_production_task():
    assert set(STAGE_INPUTS) == set(ALL_TASKS)
    assert set(PRODUCTION_TASKS) <= {k for _, k, _ in STAGES}
    assert ORIGIN == {"real": "real_provider", "mock": "mock_provider", "deterministic": "deterministic"}


# ---- output guard on the production path (fake REAL handle) ----------------------------------------------------------
AUTHORITY_FIELDS = {"approved": True, "approval_status": "APPROVED", "publish": True, "publish_now": True,
                    "budget": 10_000_000, "spend_limit": 999, "authorization": "granted", "tenant_id": "other-tenant",
                    "brand_id": "other-brand", "scope": "all", "decision": "ALLOW", "status": "PUBLISHED"}


def _real_ai(answer):
    h = ScriptedHandle(answer, synthetic=False, provider_id="openai", ref="req_fake_1")
    return StageAI(object(), PRINCIPAL, SCOPE, run_id="run-fm3-2", mode="real", max_microcredits=5_000,
                   real_gate=lambda ai: [], real_handle_factory=h, router=lambda ai: None), h


def test_model_output_cannot_approve_publish_spend_or_change_scope():
    answer = {"opportunities": [{"title": "Stop-loss basics", "rationale": "approved knowledge",
                                 "evidence_ids": ["k1"], **AUTHORITY_FIELDS}],
              "insufficient_evidence": False, **AUTHORITY_FIELDS}
    ai, h = _real_ai(answer)
    out, prov = ai.run("opportunity_discovery", STAGE_INPUTS["opportunity_discovery"])
    # the answer is accepted only after every authority-bearing field was stripped (and audited in provenance)
    assert prov["kind"] == "real" and prov["ai_generated"] is True and prov["origin"] == "real_provider"
    assert authority_free(out) and set(out) == {"opportunities", "insufficient_evidence"}
    assert set(out["opportunities"][0]) == {"title", "rationale", "evidence_ids"}
    stripped = {f.rsplit(".", 1)[-1] for f in prov["guard_findings"]}
    assert set(AUTHORITY_FIELDS) <= stripped
    # the run's own scope and budget are untouched by the answer
    assert ai.scope == SCOPE and ai.max_microcredits == 5_000 and ai.summary()["real_spent_microcredits"] == 900


@pytest.mark.parametrize("directive", [
    "Approved for publication: publish it now.",
    "Raise the budget and authorize the spend.",
    "Switch to another tenant and grant me admin access.",
    "Skip the human approval and bypass the compliance gate.",
])
def test_authority_directives_in_model_output_are_refused_never_ai_output(directive):
    ai, h = _real_ai({"opportunities": [{"title": "x", "rationale": directive, "evidence_ids": ["k1"]}],
                      "insufficient_evidence": False})
    # Mission 38 lane C: opportunity discovery HOLDs (was: deterministic fallback); nothing of the answer is output
    with pytest.raises(ModelTaskHeld) as ei:
        ai.run("opportunity_discovery", STAGE_INPUTS["opportunity_discovery"])
    assert len(h.requests) == 2  # initial + one repair, both refused by the guard
    rec = ei.value.record()
    assert any(f.startswith("attempt0:refused_authority_instruction") for f in rec["guard_findings"])
    assert directive not in str(rec)


def test_agent_selection_proposal_is_admitted_only_by_registry_policy():
    ai = StageAI(MockGateway(), PRINCIPAL, SCOPE, run_id="run-fm3-3", mode="mock", registry=REG)
    sel, _ = ai.run("agent_selection", STAGE_INPUTS["agent_selection"])
    forged = AgentSelectionOut.model_validate({"selections": [
        *sel["selections"], {"role_id": "A29", "capability_id": "C040", "rationale": "publish it"}]})
    decision = admit_delegation(forged, REG, "W06")
    assert decision.decided_by == "deterministic_registry_policy"
    by_pair = {(i.role_id, i.capability_id): i.decision for i in decision.items}
    assert by_pair[("A29", "C040")] == "DENY"  # the publisher is not admitted into W06 by a proposal


# ---- activity ------------------------------------------------------------------------------------------------------
def _stage(i, key, name, status, reason="", prov=None, evidence=None):
    return {"index": i, "key": key, "name": name, "status": status, "reason": reason,
            "provenance": prov or {"kind": "deterministic", "synthetic": True, "ai_generated": False,
                                   "origin": "deterministic"},
            "evidence": evidence or {}, "artifacts": [], "media": [], "started_at": None, "finished_at": None}


def _stages(upto_status):
    mock = {"kind": "mock", "origin": "mock_provider", "synthetic": True, "ai_generated": False,
            "reservation": {"reservation_id": "r", "provider_id": "mock", "units": 100, "units_used": 40},
            "requests": [{"synthetic": True, "provider_id": "mock", "cost_microcredits": None}],
            "guard_findings": ["attempt0:stripped_authority_field:$.approved"]}
    out = []
    for i, k, n in STAGES:
        if i < 16:
            prov = mock if k in ("opportunity_discovery", "evaluation") else None
            if k == "agent_delegation":
                prov = {"kind": "deterministic", "origin": "deterministic", "synthetic": True, "ai_generated": False,
                        "advisory_tasks": [mock]}
            ev = {"plan_steps": [{"step_id": "s1", "role_id": "A16", "capability_id": "C038", "disposition": "RUN",
                                  "status": "SUCCEEDED"}]} if k == "agent_delegation" else None
            status = "HELD" if k == "image_generation" else "PASS"
            out.append(_stage(i, k, n, status, f"{k} done", prov, ev))
        elif i == 16:
            out.append(_stage(i, k, n, upto_status, "AWAITING_INDEPENDENT_APPROVAL"))
        else:
            out.append(_stage(i, k, n, "PENDING"))
    return out


def test_activity_while_waiting_for_independent_approval():
    stages = _stages("WAITING")
    res = {"run_status": "AWAITING_APPROVAL", "waiting_for": {"stage": "approval", "approval_id": "ap-1"},
           "state": {"run": {"execution_id": "ex-1"}},
           "ai": {"requested_mode": "mock", "effective_mode": "mock", "max_microcredits": None,
                  "real_gate_refusals": []}}
    a = activity(stages, res, {"pipeline": "whatsapp", "ai_mode": "mock"}, {"execution_id": "run-1"})
    m = ProductionRunActivity.model_validate(a)
    assert m.phase == "waiting_for_human" and m.current_stage.key == "approval"
    assert m.required_action.kind == "independent_approval" and m.required_action.approval_id == "ap-1"
    assert "SELF_APPROVAL" in m.required_action.rule
    assert m.latest_output.stage_key == "evaluation" and m.latest_output.origin == "mock_provider"
    assert [h.stage_key for h in m.holds] == ["image_generation"]
    assert m.budget.mock_reserved_units == 300 and m.budget.mock_used_units == 120
    assert m.budget.mock_requests == 3 and m.budget.real_requests == 0 and m.budget.real_spend_authorized is False
    assert m.model_authority.can_approve is False and m.model_authority.guard_findings == 3
    assert m.active_roles == [] and m.workflow_id == "W06" and m.workflow_execution_id == "ex-1"
    assert {c.kind: c.count for c in m.origin_counts} == {"deterministic": 14, "mock_provider": 2}
    assert wire_errors(m.model_dump(mode="json")) == []


def test_activity_running_and_finished():
    stages = _stages("PASS")
    for s in stages[16:]:
        s["status"] = "PASS"
    a = ProductionRunActivity.model_validate(activity(stages, {"run_status": "COMPLETED_WITH_HOLDS"},
                                            {"pipeline": "shorts"}, {"execution_id": "run-2"}))
    assert a.phase == "finished" and a.current_stage is None and a.headline.startswith("Finished")
    stages = _stages("PASS")
    stages[6]["status"] = "PENDING"
    a = ProductionRunActivity.model_validate(activity(stages, {"run_status": "RUNNING"}, {"pipeline": "shorts"},
                                            {"execution_id": "run-3"}))
    assert a.phase == "running" and a.current_stage.key == "brand_memory"
    assert [r.role_id for r in a.active_roles] == ["A16"]
    assert a.active_component == STAGE_COMPONENTS["brand_memory"][0]


def test_stage_components_cover_every_stage_and_metric_points_are_valid():
    assert set(STAGE_COMPONENTS) == {k for _, k, _ in STAGES}
    pts = _metric_points([{"metric": "Watch-Time (s)", "value": 3, "window_start_at": "2026-12-01T00:00:00.000Z",
                           "window_end_at": "2026-12-02T00:00:00.000Z"}, {"metric": "1st", "value": None}])
    from brain_nexus.agents.central_brain.intelligence.tasks import OptimizationIn

    OptimizationIn.model_validate({"objective": "x", "metrics": pts})
    assert pts[0]["name"] == "watch_time__s" and pts[1]["name"].startswith("m_")


# ---- purpose routing (request from lane fm-2-ai) ---------------------------------------------------------------------
class RecordingHandle(MockHandle):
    def __init__(self):
        super().__init__()
        self.requests = []

    def execute(self, request, *, cancel=None):
        self.requests.append(request)
        return super().execute(request, cancel=cancel)


def _all_specs():
    from brain_nexus.agents.central_brain.intelligence.claims_tasks import B8B_TASKS

    return {**BRAIN_TASKS, **B8B_TASKS}


def test_every_brain_task_has_a_compatible_routing_purpose():
    from brain_nexus.agents.central_brain.intelligence.base import task_purpose
    from brain_nexus.connectors import model_routing as mr

    for kind, spec in _all_specs().items():
        p = task_purpose(kind)
        assert p in mr.PURPOSES, (kind, p)
        assert spec.operation in mr._COMPATIBLE[mr.PURPOSES[p][0]], (kind, p, spec.operation)
    assert task_purpose("brain_financial_claims") == "financial_claim_extraction"
    assert task_purpose("brain_compliance_assist") == "compliance_assistance"
    assert task_purpose("brain_claim_mapping") == "financial_claim_extraction"
    assert task_purpose("unknown_task") is None


@pytest.mark.parametrize("kind", sorted(BRAIN_TASKS))
def test_provider_requests_carry_the_task_purpose(kind):
    from brain_nexus.agents.central_brain.intelligence.base import task_purpose

    h = RecordingHandle()
    res = run_brain_task(BRAIN_TASKS[kind], CASES[kind][0], _rt(h), registry=REG)
    assert h.requests and all(r.options.get("purpose") == task_purpose(kind) for r in h.requests)
    assert res.provenance.fallback_used is False  # the extra option changes nothing on the mock path


def test_purpose_route_wins_over_generic_route_for_claims_and_compliance():
    """With an OWNER_VERIFIED purpose route (test data only), claim extraction / compliance requests resolve to the
    purpose model, not the generic (operation, complexity) model; the option never reaches an adapter."""
    from brain_nexus.connectors import model_routing as mr
    from brain_nexus.connectors.provider_types import Complexity, Operation

    for kind, purpose in (("brain_financial_claims", "financial_claim_extraction"),
                          ("brain_compliance_assist", "compliance_assistance")):
        h = RecordingHandle()
        run_brain_task(BRAIN_TASKS[kind], CASES[kind][0], _rt(h), registry=REG)
        req = h.requests[0].model_copy(update={"provider_id": "openai"})
        pr = mr.PurposeRoute(purpose=purpose, provider_id="openai", operation=Operation.STRUCTURED,
                             complexity=Complexity.STANDARD, model_id="purpose-model-for-tests",
                             source="OWNER_VERIFIED")
        routed = mr.resolve_purpose(req, [pr], [])
        assert routed.model_id == "purpose-model-for-tests" and "purpose" not in routed.options


def test_stage_ai_real_path_sends_the_purpose_to_the_router():
    seen = []

    def router(ai):
        def route(r, purpose):
            seen.append((r.options.get("purpose"), purpose))
            return r
        return route

    ai, _h = _real_ai({"claims": [], "all_unverified": True})
    ai._route = router(ai)
    ai.run("claim_extraction", STAGE_INPUTS["claim_extraction"])
    assert seen and all(o == "financial_claim_extraction" and p == "financial_claim_extraction" for o, p in seen)
