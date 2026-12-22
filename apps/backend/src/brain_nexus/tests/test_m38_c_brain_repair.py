"""Mission 38 lane C: bounded structured-output repair integrated into Central Brain execution (sandbox, pre-T00).

Owner-authorized ``on_invalid="hold"``: <= 3 repairs, every attempt reserved within the original ceiling, provenance
carried through repair, the deterministic claim gate on every (repaired) answer with unsupported financial claims
HOLD and never re-asked, approved content untouched, every attempt recorded (step record + audit), HOLD -> workflow
HELD, a hard bound even when a validator raises, no duplicate charge, cancellation and kill switches checked before
every attempt. Unit tests use local fake handles; the end-to-end tests run the real ``CentralBrain`` step engine and
``ProviderGateway`` against the disposable test DB with the synthetic ``MockAdapter`` (no network, no real provider).
"""

from __future__ import annotations

import hashlib
import json
import re
import socket
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import skills as sk
from brain_nexus.agents.central_brain.claim_gate import gate_findings, personalised_advice
from brain_nexus.agents.central_brain.contracts import ExecutionStatus, FailureClass
from brain_nexus.agents.central_brain.engine import StepFailure
from brain_nexus.agents.central_brain.intelligence import BRAIN_TASKS
from brain_nexus.agents.central_brain.intelligence.claims_tasks import B8B_TASKS
from brain_nexus.agents.central_brain.model_tasks import (
    MAX_HOLD_REPAIR_BUDGET,
    Claim,
    ModelTaskCancelled,
    ModelTaskHeld,
    run_model_task,
)
from brain_nexus.agents.central_brain.service import status_for_failure
from brain_nexus.connectors import structured_output as so
from brain_nexus.connectors.provider_types import CancelToken, ProviderRequest, ProviderResponse, Usage
from brain_nexus.tests.test_cb_model_tasks import FALLBACK, GOOD, ev, rt_for, task
from brain_nexus.tests.test_m37_a1_bounded_repair import BAD, BudgetHandle


def hold(**kw):
    return task(on_invalid="hold", **kw)


# ---- task inventory -------------------------------------------------------------------------------------------
HOLD_KINDS = {"brain_opportunity_discovery", "brain_topic_ideation", "brain_content_strategy",
              "brain_contextual_generation", "brain_creative_direction"}


def test_task_inventory_policy_is_explicit():
    specs = {**BRAIN_TASKS, **B8B_TASKS}
    assert {k for k, s in specs.items() if s.on_invalid == "hold"} == HOLD_KINDS
    assert all(s.claim_gate == "standard" for k, s in specs.items() if k in HOLD_KINDS)
    # the deterministic claim ledger is the primary extractor; the model only assists (documented fallback)
    assert specs["brain_financial_claims"].on_invalid == "fallback"
    assert all(s.repair_budget <= MAX_HOLD_REPAIR_BUDGET for s in specs.values())


# ---- core repair requirements -----------------------------------------------------------------------------------
def test_success_after_repair_records_every_attempt_with_keys_costs_and_problems():
    h = BudgetHandle([BAD, GOOD], per_call=120, settled=90)
    r = run_model_task(rt_for(h), hold(repair_budget=3), fallback=lambda: FALLBACK)
    assert not r.fallback_used and r.output.summary == GOOD["summary"]
    a0, a1 = r.attempts
    assert (a0.outcome, a1.outcome) == ("invalid", "valid")
    assert a0.request_key == "exec-1:s1:draft_copy" and a1.request_key == "exec-1:s1:draft_copy:repair1"
    assert a0.reserved_microcredits == a1.reserved_microcredits == 120
    assert a0.settled_microcredits == a1.settled_microcredits == 90
    assert a0.problems and all("summary" in p or "claims" in p for p in a0.problems)  # locations, not values
    assert r.record().attempts == r.attempts  # stored with the step output


def test_exhausted_repair_holds_and_maps_to_workflow_held():
    h = BudgetHandle([BAD] * 5)
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold(repair_budget=3), fallback=lambda: FALLBACK)
    assert len(h.requests) == 4 and ei.value.reason.startswith("OUTPUT_INVALID_AFTER_REPAIRS: 3")
    assert status_for_failure(FailureClass.POLICY_HOLD, "W12") is ExecutionStatus.HELD


def test_malformed_non_json_output_is_repaired():
    h = BudgetHandle(["this is not json {", GOOD])
    r = run_model_task(rt_for(h), hold(repair_budget=2), fallback=lambda: FALLBACK)
    assert r.attempts[0].problems == ("$: answer is not valid JSON",) and r.attempts[1].outcome == "valid"
    assert "not valid JSON" in h.requests[1].messages[-1].parts[0].text  # our words, never the model's output
    assert "this is not json" not in json.dumps([m.model_dump(mode="json") for m in h.requests[1].messages])


def test_budget_exhaustion_before_attempt_two_and_three():
    h = BudgetHandle([BAD, BAD, GOOD], per_call=100, budget=150)
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold(repair_budget=3), fallback=lambda: FALLBACK)
    assert ei.value.reason.startswith("BUDGET_EXHAUSTED: attempt 2") and len(h.requests) == 1
    h = BudgetHandle([BAD, BAD, GOOD], per_call=100, budget=299)
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold(repair_budget=3), fallback=lambda: FALLBACK)
    assert ei.value.reason.startswith("BUDGET_EXHAUSTED: attempt 3") and len(h.requests) == 2
    rec = ei.value.record()
    assert rec["reserved_total_microcredits"] == 200 <= 299  # never a reservation beyond the original ceiling


def test_provenance_is_preserved_through_repair_and_approved_content_untouched():
    t = hold(repair_budget=2)
    before = [e.model_dump() for e in t.evidence]
    h = BudgetHandle([BAD, GOOD])
    r = run_model_task(rt_for(h), t, fallback=lambda: FALLBACK)
    first, second = h.requests
    # the repair request is the original prompt, byte for byte, plus one trusted instruction of ours
    assert second.messages[:-1] == first.messages and second.messages[-1].trusted
    assert [e.model_dump() for e in t.evidence] == before  # approved knowledge never edited
    rec = r.record()
    assert rec.evidence_ids == ("k1", "k2", "request.topic") and rec.prompt_sha256 == r.prompt.sha256
    h = BudgetHandle([BAD, BAD, BAD])
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), t, fallback=lambda: FALLBACK)
    prov = ei.value.record()
    assert prov["prompt_sha256"] == r.prompt.sha256 and prov["evidence_ids"] == ["k1", "k2", "request.topic"]
    assert prov["evidence_sha256"]["k1"] == hashlib.sha256(t.evidence[0].text.encode()).hexdigest()
    assert prov["trusted_evidence_ids"] == ["k1", "k2"]


# ---- financial claim gate: deterministic, after repair, never "repaired" into acceptance -------------------------
GUARANTEE = {"summary": "Guaranteed returns with leverage.",
             "claims": [{"text": "Leverage cuts both ways.", "evidence_ids": ["k1"]}]}
FIGURE = {"summary": "Two basics.", "claims": [{"text": "Leverage of 30x cuts both ways.", "evidence_ids": ["k1"]}]}
ADVICE = {"summary": "Put half of your savings into leveraged trades this year.",
          "claims": [{"text": "Leverage cuts both ways.", "evidence_ids": ["k1"]}]}


@pytest.mark.parametrize("answer,rule", [(GUARANTEE, "prohibited:guarantee"), (FIGURE, "unsupported_figure"),
                                         (ADVICE, "personalised_advice")])
def test_unsupported_financial_claim_holds_at_once_and_is_never_re_asked(answer, rule):
    h = BudgetHandle([answer, GOOD, GOOD, GOOD])
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold(repair_budget=3, claim_gate="financial"), fallback=lambda: FALLBACK)
    e = ei.value
    assert e.reason.startswith("UNSUPPORTED_FINANCIAL_CLAIM") and rule.split(":")[0] in e.reason
    assert len(h.requests) == 1  # no repair request: the model is never asked to rewrite the claim
    assert e.attempts[0].terminal and any(rule in p for p in e.attempts[0].problems)
    assert "Guaranteed" not in json.dumps(e.record())  # findings carry locations and rule ids only


def test_claim_gate_runs_on_the_repaired_answer():
    h = BudgetHandle([BAD, GUARANTEE, GOOD])  # attempt 1 schema-invalid (repairable), the repair adds a guarantee
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold(repair_budget=3, claim_gate="standard"), fallback=lambda: FALLBACK)
    assert len(h.requests) == 2 and ei.value.reason.startswith("UNSUPPORTED_FINANCIAL_CLAIM")
    assert [a.outcome for a in ei.value.attempts] == ["invalid", "invalid"] and ei.value.attempts[1].terminal


def test_financial_claim_without_approved_evidence_is_terminal_but_structure_is_repairable():
    unsupported = {"summary": "Two basics.", "claims": [{"text": "Stops limit losses.", "evidence_ids": ["request.topic"]}]}
    h = BudgetHandle([unsupported, GOOD])
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold(repair_budget=2, claim_gate="financial"), fallback=lambda: FALLBACK)
    assert "cites no approved evidence" in ei.value.reason and len(h.requests) == 1
    h = BudgetHandle([unsupported, GOOD])  # without the financial gate a citation error stays repairable
    r = run_model_task(rt_for(h), hold(repair_budget=2, claim_gate="standard"), fallback=lambda: FALLBACK)
    assert r.attempts[-1].outcome == "valid" and len(h.requests) == 2


def test_supported_figures_and_risk_disclosures_pass_the_gate():
    t = hold(claim_gate="financial", evidence=(ev("k1", "Leverage of 30x magnifies a 1% move into 30%."),))
    ok = {"summary": "Returns are not guaranteed.", "claims": [{"text": "At 30x, a 1% move becomes 30%.",
                                                               "evidence_ids": ["k1"]}]}
    r = run_model_task(rt_for(BudgetHandle([ok])), t, fallback=lambda: FALLBACK)
    assert r.attempts[0].outcome == "valid"


def test_claim_gate_unit_rules():
    assert personalised_advice("Put half of your savings into small-cap funds this year.")
    assert personalised_advice("You should buy this fund now")
    assert not personalised_advice("Diversification spreads money across several assets.")
    assert not personalised_advice("You should never invest money you cannot afford to lose.")
    out = {"items": [{"text": "Fees of 2.5% apply", "evidence_ids": ["e1"]}]}
    assert gate_findings(out, level="standard", evidence_text={"e1": "A fee of 2.5% applies."}) == []
    assert gate_findings(out, level="standard", evidence_text={"e1": "Fees apply."})
    assert gate_findings(out, level="none", evidence_text={}) == []


# ---- loop safety ------------------------------------------------------------------------------------------------
def test_validator_that_raises_holds_without_looping():
    calls = []

    def call(n, _t):
        calls.append(n)
        return so.AttemptResult(raw="{}", cost_microcredits=1)

    def boom(n, _r):
        raise RuntimeError("validator bug")

    o = so.run_with_repair(None, call, max_repairs=3, per_attempt_bound=5, budget_microcredits=100, validate=boom)
    assert o.status == "HELD" and o.reason.startswith("VALIDATOR_ERROR: RuntimeError") and calls == [0]
    o = so.run_with_repair(None, call, max_repairs=3, per_attempt_bound=lambda n, t: 1 / 0, budget_microcredits=100,
                           validate=boom)
    assert o.reason.startswith("COST_UNKNOWN") and calls == [0]  # a raising estimate never sends
    o = so.run_with_repair(None, call, max_repairs=3, per_attempt_bound=5, budget_microcredits=100,
                           validate=lambda n, r: so.Validation(False, None, (so.Problem("OTHER", "/", "x"),)))
    assert o.calls == 4  # the hard bound: 1 + max_repairs, never more


def test_check_that_raises_inside_a_model_task_holds():
    def checks(out):
        raise RuntimeError("broken semantic check")

    h = BudgetHandle([GOOD, GOOD])
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold(repair_budget=3), fallback=lambda: FALLBACK, checks=checks)
    assert ei.value.reason.startswith("VALIDATOR_ERROR") and len(h.requests) == 1


class DedupHandle(BudgetHandle):
    """Records charges per idempotency key like the gateway: a replayed key is answered from the record, uncharged."""

    def __init__(self, answers, **kw):
        super().__init__(answers, **kw)
        self.charged: dict[str, int] = {}
        self.replayed = 0

    def execute(self, request, *, cancel=None):
        if request.idempotency_key in self.charged:
            self.replayed += 1
            return ProviderResponse(idempotency_key=request.idempotency_key, provider_id="mock", model_id="fake",
                                    operation=request.operation, output_json=GOOD,
                                    usage=Usage(cost_microcredits=0, cost_status="KNOWN"), synthetic=True)
        self.charged[request.idempotency_key] = 1
        return super().execute(request, cancel=cancel)


def test_no_duplicate_charges_across_attempts_and_step_retries():
    h = DedupHandle([BAD, BAD, GOOD], settled=10)
    run_model_task(rt_for(h), hold(repair_budget=3), fallback=lambda: FALLBACK)
    keys = [r.idempotency_key for r in h.requests]
    assert len(keys) == len(set(keys)) == 3 and sum(h.charged.values()) == 3
    # a Temporal retry of the whole step re-sends the same keys: the gateway replays them, nothing is charged twice
    r = run_model_task(rt_for(h), hold(repair_budget=3), fallback=lambda: FALLBACK)
    assert h.replayed == 1 and sum(h.charged.values()) == 3 and r.attempts[0].outcome == "valid"


# ---- cancellation and kill switches between attempts -------------------------------------------------------------
class CancelAfterFirst(BudgetHandle):
    def __init__(self, answers, token, **kw):
        super().__init__(answers, **kw)
        self.token = token
        self.cancel_seen = []

    def execute(self, request, *, cancel=None):
        self.cancel_seen.append(cancel)
        resp = super().execute(request, cancel=cancel)
        self.token.cancel()  # the user cancels while attempt 1 is in flight
        return resp


def test_cancellation_mid_repair_stops_before_the_next_attempt():
    token = CancelToken()
    h = CancelAfterFirst([BAD, GOOD], token)
    rt = rt_for(h)
    rt.cancel = token
    with pytest.raises(ModelTaskCancelled) as ei:
        run_model_task(rt, hold(repair_budget=3), fallback=lambda: FALLBACK)
    assert len(h.requests) == 1 and h.cancel_seen == [token]  # the token reaches the gateway handle too
    assert ei.value.reason.startswith("CANCELLED") and ei.value.record()["status"] == "CANCELLED"
    assert isinstance(ei.value, PermissionError)


class FakeGateway:
    def __init__(self):
        self.switch: str | None = None
        self.shutdown: str | None = None
        self.checks = 0

    def kill_switch_status(self, tenant_id, provider_id):
        self.checks += 1
        return {"kill_switch": self.switch, "staging_shutdown": self.shutdown}


class KillAfterFirst(BudgetHandle):
    def __init__(self, answers, gateway, **kw):
        super().__init__(answers, **kw)
        self.gateway = gateway

    def execute(self, request, *, cancel=None):
        resp = super().execute(request, cancel=cancel)
        self.gateway.switch = "provider:mock"  # an operator engages the kill switch mid-repair
        return resp


def test_kill_switch_engaged_mid_repair_holds_before_the_next_attempt():
    gw = FakeGateway()
    h = KillAfterFirst([BAD, GOOD], gw)
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold(repair_budget=3), fallback=lambda: FALLBACK)
    assert ei.value.reason.startswith("KILL_SWITCH: provider:mock") and len(h.requests) == 1 and gw.checks == 2
    assert not isinstance(ei.value, ModelTaskCancelled)


def test_kill_switch_status_unreadable_is_a_closed_gate_and_halted_run_stops():
    class Broken(FakeGateway):
        def kill_switch_status(self, *a):
            raise ConnectionError("db down")

    h = KillAfterFirst([GOOD], Broken())
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold(), fallback=lambda: FALLBACK)
    assert ei.value.reason.startswith("KILL_SWITCH_STATUS_UNAVAILABLE") and h.requests == []
    h = BudgetHandle([GOOD])
    h.halted = "RUN_CEILING"
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold(), fallback=lambda: FALLBACK)
    assert ei.value.reason.startswith("RUN_HALTED") and h.requests == []


# ---- brand voice: trusted, non-citable style evidence -----------------------------------------------------------
def test_brand_tone_is_trusted_style_data_and_never_claim_support():
    from brain_nexus.tests.test_cb_model_tasks import DRAFT_IN, BudgetedFake, _tools

    inp = DRAFT_IN.model_copy(update={"tone": ("Plain, calm English. No hype.",)})
    cites_tone = {"intro": "i", "closing": "c", "points": [{"text": "Plain.", "evidence_ids": ["brand.tone"]}]}
    h = BudgetedFake([cites_tone, cites_tone])
    with pytest.raises(ModelTaskHeld):
        sk.draft_copy(rt_for(h, tools=_tools("A15")), inp)
    trusted = next(m for m in h.requests[0].messages if m.role == "user" and m.trusted)
    assert "evidence_id=brand.tone trust=trusted" in trusted.parts[0].text
    assert all("Plain, calm" not in p.text for m in h.requests[0].messages if m.role in ("system", "developer")
               for p in m.parts)  # brand text is data in the approved block, never an instruction
    r = sk.draft_copy(rt_for(BudgetedFake([]), mode="deterministic", tools=_tools("A15")), inp)
    assert "brand.tone" in r.output.model_task.evidence_ids  # recorded in the provenance of the draft


# ---- end-to-end through the CentralBrain step engine and the real gateway (disposable DB, synthetic mock) --------
@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    real = socket.socket.connect

    def guarded(self, address, *a, **k):
        if isinstance(address, tuple) and address[0] in ("127.0.0.1", "localhost", "::1"):
            return real(self, address, *a, **k)  # the disposable test Postgres only
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", guarded)


def _brief_answer(request: ProviderRequest, valid: bool) -> dict:
    dev = request.messages[1].parts[0].text
    ids = json.loads(dev.split("Allowed evidence ids: ", 1)[1])
    kid = next(i for i in ids if re.fullmatch(r"[0-9a-f-]{36}", i))
    if not valid:
        return {"brief": "", "key_claims": [{"text": "Unsupported.", "evidence_ids": ["made-up"]}]}
    return {"brief": "An educational note on managing risk.",
            "key_claims": [{"text": "Risk management limits the size of losses.", "evidence_ids": [kid]}]}


def _scripted_brain(db, settings, script, *, fit_step_budget=True):
    from brain_nexus.agents.central_brain.engine import StepEngine
    from brain_nexus.agents.central_brain.service import CentralBrain
    from brain_nexus.connectors.mock_adapter import MockAdapter

    class Scripted(MockAdapter):
        def execute(self, request, *, timeout_s, cancel):
            if request.schema_name == "BriefModelOutput" and script:
                self.calls += 1
                resp = self.answer(request)
                return resp.model_copy(update={"output_json": _brief_answer(request, script.pop(0))})
            return super().execute(request, timeout_s=timeout_s, cancel=cancel)

    brain = CentralBrain(db, settings)
    brain.gateway.mock_adapter = Scripted()
    brain.engine = StepEngine(brain.registry, brain.gateway, model_task_mode="provider")
    if fit_step_budget:
        # The default step reservation (ExecutionLimits.max_units_per_step <= 200 units) cannot cover one typed
        # editorial_brief request at the synthetic rate (gateway estimate ~2,740 µcr): see
        # test_e2e_default_step_budget_holds_before_sending. To exercise the repair flow through the engine, the
        # SYNTHETIC mock text rate is set to 0 µcr/token here (estimate = 1 µcr per request). Mock provider only.
        from brain_nexus.connectors.mock_adapter import MOCK_DEFAULT_MODEL
        from brain_nexus.connectors.provider_types import RateSnapshot

        brain.gateway.rates[("mock", MOCK_DEFAULT_MODEL)] = RateSnapshot(
            provider_id="mock", model_id=MOCK_DEFAULT_MODEL, version="m38-test-zero", unit="token",
            input_microcredits_per_unit=0, output_microcredits_per_unit=0, source="SYNTHETIC")
    return brain


@pytest.fixture(scope="module")
def knowledge(db):
    from brain_nexus.agents.central_brain import seed_knowledge as seed
    from brain_nexus.memory.brand_memory import BrandMemory
    from brain_nexus.tests.conftest import B1, principal

    ed = principal(actor="editor-1", roles=("brand_editor",), brand=B1, human=True)
    mem = BrandMemory(db)
    for kind, title, content, tags in seed.ITEMS:
        mem.add_knowledge(ed, B1, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF, tags=tags)


def _prepared(brain):
    from brain_nexus.tests.test_cb_execution import _prepared as prep

    return prep(brain)


def _events(admin_engine, eid):
    with admin_engine.connect() as c:
        return [dict(r) for r in c.execute(text(
            "SELECT kind, step_id, payload FROM brain_execution_events WHERE execution_id=:e ORDER BY seq"),
            {"e": uuid.UUID(eid)}).mappings()]


def test_e2e_engine_invalid_then_valid_answer_is_repaired_and_recorded(db, settings, admin_engine, knowledge):
    from brain_nexus.tests.conftest import B1, T1

    brain = _scripted_brain(db, settings, [False, True])
    eid, prep = _prepared(brain)
    assert prep["status"] == "PLANNED"
    out = brain.execute_step(eid, T1, B1, "s1", prep["plan_sha256"], {}, 1)
    mt = out["output"]["model_task"]
    assert out["status"] == "COMPLETED" and not mt["fallback_used"]
    assert [(a["kind"], a["outcome"]) for a in mt["attempts"]] == [("initial", "invalid"), ("repair", "valid")]
    assert all(a["reserved_microcredits"] and a["reserved_microcredits"] > 0 for a in mt["attempts"])
    assert out["output"]["brief"] == "An educational note on managing risk."
    assert brain.gateway.mock_adapter.calls == 2
    with admin_engine.connect() as c:  # both attempts are synthetic mock requests under the step reservation
        rows = c.execute(text("SELECT provider_id, state FROM provider_requests WHERE idempotency_key LIKE :k"),
                         {"k": f"{eid}:s1:editorial_brief%"}).all()
        led = c.execute(text("SELECT l.kind FROM spend_reservations r JOIN spend_ledger l USING (reservation_id)"
                             " WHERE r.idempotency_key = :k ORDER BY l.entry_id"), {"k": f"{eid}:s1"}).scalars().all()
    assert sorted(rows) == [("mock", "SUCCEEDED")] * 2
    assert led == ["reserve", "settle"]  # one step reservation, settled exactly once


def test_e2e_engine_exhausted_repair_holds_the_step_and_records_every_attempt(db, settings, admin_engine, knowledge):
    from brain_nexus.tests.conftest import B1, T1

    brain = _scripted_brain(db, settings, [False, False])
    eid, prep = _prepared(brain)
    with pytest.raises(StepFailure) as ei:
        brain.execute_step(eid, T1, B1, "s1", prep["plan_sha256"], {}, 1)
    f = ei.value
    assert f.failure.failure_class is FailureClass.POLICY_HOLD and "MODEL_TASK_HELD editorial_brief" in f.failure.message
    assert status_for_failure(f.failure.failure_class, "W12") is ExecutionStatus.HELD
    step_events = [e for e in _events(admin_engine, eid) if e["kind"] == "step" and e["step_id"] == "s1"]
    rec = step_events[-1]["payload"]["model_task"]
    assert rec["status"] == "HELD" and rec["reason"].startswith("OUTPUT_INVALID_AFTER_REPAIRS")
    assert [a["outcome"] for a in rec["attempts"]] == ["invalid", "invalid"] and rec["calls"] == 2
    assert rec["prompt_sha256"] and rec["evidence_ids"] and rec["claim_gate"] == "financial"
    view = brain.store.get(T1, B1, eid)["steps"]
    assert next(s for s in view if s["step_id"] == "s1")["model_task"]["status"] == "HELD"
    with admin_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM audit_log WHERE event::text LIKE '%brain.model_task.held%'"
                           " AND event::text LIKE :e"), {"e": f"%{eid}%"}).scalar_one()
        led = c.execute(text("SELECT l.kind FROM spend_reservations r JOIN spend_ledger l USING (reservation_id)"
                             " WHERE r.idempotency_key = :k ORDER BY l.entry_id"), {"k": f"{eid}:s1"}).scalars().all()
    assert n >= 1 and led == ["reserve", "settle"]


def test_e2e_engine_kill_switch_engaged_mid_repair(db, settings, admin_engine, knowledge, kill_switch):
    from brain_nexus.tests.conftest import B1, T1

    brain = _scripted_brain(db, settings, [False, True])
    eid, prep = _prepared(brain)
    adapter = brain.gateway.mock_adapter
    original = adapter.execute
    state = {}

    def engage_after_first(request, *, timeout_s, cancel):
        resp = original(request, timeout_s=timeout_s, cancel=cancel)
        if request.schema_name == "BriefModelOutput" and "cm" not in state:
            state["cm"] = kill_switch("provider", "mock")
            state["cm"].__enter__()
        return resp

    adapter.execute = engage_after_first
    try:
        with pytest.raises(StepFailure) as ei:
            brain.execute_step(eid, T1, B1, "s1", prep["plan_sha256"], {}, 1)
    finally:
        if "cm" in state:
            state["cm"].__exit__(None, None, None)
    assert ei.value.failure.failure_class is FailureClass.POLICY_HOLD
    assert "KILL_SWITCH: provider:mock" in ei.value.failure.message
    assert ei.value.detail["calls"] == 1 and len(ei.value.detail["attempts"]) == 1


def test_e2e_default_step_budget_holds_before_sending(db, settings, admin_engine, knowledge):
    """Finding (Mission 38 lane C): with the default step reservation a typed editorial_brief request does not fit;
    under the old fallback policy this was a silent template fallback, now it is an explicit HOLD before any send."""
    from brain_nexus.tests.conftest import B1, T1

    brain = _scripted_brain(db, settings, [True], fit_step_budget=False)
    eid, prep = _prepared(brain)
    with pytest.raises(StepFailure) as ei:
        brain.execute_step(eid, T1, B1, "s1", prep["plan_sha256"], {}, 1)
    assert "BUDGET_EXHAUSTED: attempt 1" in ei.value.failure.message and ei.value.detail["calls"] == 0
    assert brain.gateway.mock_adapter.calls == 0  # nothing sent
