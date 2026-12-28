"""Batch 9 lane 3: production-run intelligence stages (DB-free; injected fakes only, no network, no secret).

Proves the provenance contract of ``StageAI``: a REAL answer is reported as ``real`` (provider, model, provider request
ref, run ceiling handed to the per-request budget handle) only when every real gate passed; a closed gate, a missing
run ceiling or a refused reservation falls back to the deterministic output, labelled ``deterministic`` and
``synthetic``, with zero requests sent; an invalid real answer is never presented as AI output.
"""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain.production_b9c import STAGES, stage_model
from brain_nexus.agents.central_brain.production_b9c_ai import PRODUCTION_TASKS, StageAI
from brain_nexus.connectors.provider_types import ProviderResponse, Usage
from brain_nexus.core.contracts import Decision, Scope

SCOPE = Scope(tenant_id="tenant-b9c", brand_id="brand-b9c", property_id=None)
PRINCIPAL = SimpleNamespace(actor_id="b9c-requester", scope=SCOPE, human=True, roles=frozenset({"publisher"}))
KN = [{"item_id": "k1", "text": "A stop-loss closes a position at a pre-set level."}]
OPP_IN = {"focus": "risk education", "knowledge": KN, "max_items": 2}


class FakeRealHandle:
    """Stands in for ``RunExecuteHandle``: records each request and the run ceiling; answers like a real provider."""

    def __init__(self, gateway, principal, scope, run_id, max_microcredits, *, answer=None):
        self.ceiling, self.run_id, self.requests = max_microcredits, run_id, []
        self.max_microcredits = max_microcredits  # Mission 38 lane C: the run ceiling, as RunExecuteHandle reports it
        self.spent_microcredits, self.halted = 0, None
        self.answer = answer if answer is not None else {
            "opportunities": [{"title": "Stop-loss basics", "rationale": "approved knowledge", "evidence_ids": ["k1"]}],
            "insufficient_evidence": False}

    def estimate_microcredits(self, request):  # Mission 38 lane C: the gateway's pre-call bound of one request
        return 1200

    def execute(self, request, *, cancel=None):
        self.requests.append(request)
        self.spent_microcredits += 1200
        return ProviderResponse(idempotency_key=request.idempotency_key, provider_id="openai",
                                model_id="fake-model-for-tests", operation=request.operation,
                                output_json=self.answer, usage=Usage(input_units=40, output_units=20,
                                                                     cost_microcredits=1200, cost_status="KNOWN"),
                                provider_request_ref="req_fake_0001", latency_ms=12, synthetic=False)


class RefusingGateway:
    """A gateway whose mock reservation is refused (kill switch); real gates are never consulted here."""

    def __init__(self):
        self.reserved = 0

    def reserve(self, *a, **k):
        self.reserved += 1
        return SimpleNamespace(decision=Decision.DENY, reason="KILL_SWITCH", reservation_id=None)


def _real(handles: list, **kw) -> StageAI:
    def factory(*a):
        h = FakeRealHandle(*a)
        handles.append(h)
        return h
    return StageAI(object(), PRINCIPAL, SCOPE, run_id="run-b9c-1", mode="real", real_gate=lambda ai: [],
                   real_handle_factory=factory, router=lambda ai: None, **kw)


def test_stage_model_has_nineteen_stages_and_seven_intelligence_tasks():
    m = stage_model()
    assert [s["index"] for s in m["stages"]] == list(range(1, 20)) and len(STAGES) == 19
    # "article": RC4 C065, the article a workflow writes for the website; made and approved here, never posted (PROPOSED ADR-0084 C)
    assert set(m["pipelines"]) == {"whatsapp", "shorts", "longform", "static", "carousel", "article"}
    assert m["provenance_kinds"] == ["deterministic", "mock", "real"]
    assert set(PRODUCTION_TASKS) <= {k for _, k, _ in STAGES}


def test_fake_real_handle_yields_real_provenance_with_budget_ceiling():
    handles: list = []
    ai = _real(handles, max_microcredits=50_000)
    out, prov = ai.run("opportunity_discovery", OPP_IN)
    assert ai.effective_mode == "real" and len(handles) == 1
    h = handles[0]
    assert h.ceiling == 50_000 and h.run_id == "run-b9c-1" and len(h.requests) == 1
    assert h.requests[0].provider_id == "openai" and h.requests[0].tenant_id == SCOPE.tenant_id
    assert out["opportunities"][0]["evidence_ids"] == ["k1"]
    assert prov["kind"] == "real" and prov["ai_generated"] is True and prov["synthetic"] is False
    assert prov["model_id"] == "fake-model-for-tests" and prov["provider_id"] == "openai"
    assert prov["requests"][0]["provider_request_ref"] == "req_fake_0001"
    assert prov["requests"][0]["cost_microcredits"] == 1200 and prov["reservation"] is None
    assert prov["budget"] == {"run_ceiling_microcredits": 50_000, "spent_microcredits": 1200,
                              "per_request_reservation": "ProviderGateway.execute"}
    assert ai.summary()["real_spent_microcredits"] == 1200 and ai.summary()["real_gate_refusals"] == []


def test_invalid_real_answer_holds_and_is_never_ai_output():
    # Mission 38 lane C: opportunity discovery adopted on_invalid="hold" (owner-authorized); before, the stage fell
    # back to the deterministic template. Now the task HOLDs: no output, every attempt recorded on the exception.
    from brain_nexus.agents.central_brain.model_tasks import ModelTaskHeld

    handles: list = []
    ai = StageAI(object(), PRINCIPAL, SCOPE, run_id="run-b9c-2", mode="real", max_microcredits=50_000,
                 real_gate=lambda ai: [], router=lambda ai: None,
                 real_handle_factory=lambda *a: handles.append(FakeRealHandle(*a, answer={"nope": 1})) or handles[-1])
    with pytest.raises(ModelTaskHeld) as ei:
        ai.run("opportunity_discovery", OPP_IN)
    assert len(handles[0].requests) == 2  # initial + one repair, then HOLD (never the template)
    rec = ei.value.record()
    assert rec["reason"].startswith("OUTPUT_INVALID_AFTER_REPAIRS") and rec["reserved_total_microcredits"] == 2400
    assert [a["outcome"] for a in rec["attempts"]] == ["invalid", "invalid"]


def test_real_mode_without_run_ceiling_refuses_before_any_handle():
    handles: list = []
    ai = _real(handles)  # no max_microcredits
    out, prov = ai.run("topic_selection", {"theme": "risk basics", "knowledge": KN})
    assert handles == [] and ai.effective_mode == "deterministic"
    assert [r["code"] for r in ai.refusals] == ["MAX_MICROCREDITS_MISSING"]
    assert prov["kind"] == "deterministic" and prov["requests"] == []
    assert prov["fallback_reason"] == "REAL_GATES_CLOSED: MAX_MICROCREDITS_MISSING"


def test_default_real_gate_is_closed_in_tests(tmp_path):
    gw = SimpleNamespace(approved_cap=lambda t, p: 0, staging_readiness=lambda t, p, m: [], _factories={},
                         real_calls={}, db=SimpleNamespace(scoped=lambda t: nullcontext()),
                         development=lambda conn, t, p: None)  # no development authorization of the owner either
    env = {"BN_ENV": "test", "BN_PROVIDER_CONFIG": str(tmp_path / "absent.json")}
    ai = StageAI(gw, PRINCIPAL, SCOPE, run_id="run-b9c-3", mode="real", max_microcredits=10_000, environ=env)
    codes = {r["code"] for r in ai.refusals}
    assert {"TEST_ENVIRONMENT", "PROVIDER_CONFIG_MISSING", "NO_APPROVED_SPEND_CAP", "ADAPTER_NOT_REGISTERED"} <= codes
    assert ai.real_handle is None and ai.effective_mode == "deterministic"
    _, prov = ai.run("evaluation", {"candidate": "A stop-loss limits a loss.", "knowledge": KN})
    assert prov["kind"] == "deterministic" and "TEST_ENVIRONMENT" in prov["fallback_reason"]


def test_refused_mock_reservation_falls_back_deterministic():
    gw = RefusingGateway()
    ai = StageAI(gw, PRINCIPAL, SCOPE, run_id="run-b9c-4", mode="mock")
    _, prov = ai.run("content_strategy", {"objective": "educate beginners", "knowledge": KN})
    assert gw.reserved == 1 and prov["kind"] == "deterministic" and prov["reservation"] is None
    assert prov["fallback_reason"] == "MOCK_RESERVATION_REFUSED: KILL_SWITCH"


@pytest.mark.parametrize("key", sorted(PRODUCTION_TASKS))
def test_deterministic_mode_never_reserves(key):
    gw = RefusingGateway()
    ai = StageAI(gw, PRINCIPAL, SCOPE, run_id="run-b9c-5", mode="deterministic")
    inp = {"opportunity_discovery": OPP_IN, "topic_selection": {"theme": "risk", "knowledge": KN},
           "content_strategy": {"objective": "educate", "knowledge": KN},
           "claim_extraction": {"text": "Leverage of 10x turns a 5% move into 50%."},
           "compliance": {"text": "Guaranteed profits! Join now.", "financial": True},
           "creative_direction": {"brief": "calm explainer", "medium": "video", "knowledge": KN},
           "evaluation": {"candidate": "A stop-loss limits a loss.", "knowledge": KN},
           # final mission fm-3-brain: advisory tasks of stages 1, 5 and 19
           "research": {"question": "risk basics", "knowledge": KN},
           "agent_delegation": {"goal": "educate beginners", "workflow_id": "W06", "knowledge": KN},
           "optimization": {"objective": "improve reach",
                            "metrics": [{"item_id": "obs1", "name": "views", "value": 1.0, "period": "w50"}]}}[key]
    out, prov = ai.run(key, inp)
    assert gw.reserved == 0 and prov["kind"] == "deterministic" and prov["synthetic"] is True and out
    if key == "claim_extraction":
        assert out["all_unverified"] is True
