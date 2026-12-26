"""Mission 37 lane A1: ``model_tasks`` wired to ``structured_output.run_with_repair`` (``on_invalid="hold"``).

Owner-authorized bounded repair: at most 3 re-asks; every attempt's own pre-call bound is reserved against what is
left of the step/run ceiling before it is sent; exhaustion, an unknown/oversized bound, a provider error or an
over-bound charge HOLDs the step (``ModelTaskHeld`` -> engine ``POLICY_HOLD``); every attempt is recorded; the
deterministic fallback never replaces the model output on this path. No DB, no network: local fake handles only."""

import pytest
from pydantic import ValidationError

from brain_nexus.agents.central_brain.model_tasks import (
    MAX_HOLD_REPAIR_BUDGET,
    ModelTaskHeld,
    run_model_task,
)
from brain_nexus.agents.central_brain.service import HELD_FAILURES
from brain_nexus.agents.central_brain.contracts import FailureClass
from brain_nexus.connectors import structured_output as so
from brain_nexus.connectors.provider_types import (
    ChargeStatus,
    ErrorKind,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    Usage,
)
from brain_nexus.tests.test_cb_model_tasks import FALLBACK, GOOD, FakeHandle, rt_for, task

BAD = {"summary": "", "claims": []}  # schema-invalid (min lengths)


class BudgetHandle(FakeHandle):
    """FakeHandle + the two budget hooks the bounded path reads: the gateway-style estimate of each exact request
    and the remaining ceiling. Records every estimate so tests can check one reservation per attempt."""

    def __init__(self, answers, *, per_call=100, budget=10_000, settled=0, grow=0):
        super().__init__(answers)
        self.per_call, self.budget, self.settled, self.grow = per_call, budget, settled, grow
        self.estimates: list[int | None] = []

    def estimate_microcredits(self, request: ProviderRequest) -> int | None:
        if self.per_call is None:
            self.estimates.append(None)
            return None
        # a repair request carries one more message: its bound may be larger (``grow`` per extra message)
        base = self.__dict__.setdefault("base_len", len(request.messages))
        v = self.per_call + self.grow * (len(request.messages) - base)
        self.estimates.append(v)
        return v

    def remaining_microcredits(self) -> int:
        return self.budget

    def execute(self, request: ProviderRequest, *, cancel=None) -> ProviderResponse:
        resp = super().execute(request, cancel=cancel)
        return resp.model_copy(update={"usage": Usage(input_units=100, output_units=20,
                                                      cost_microcredits=self.settled, cost_status="KNOWN")})


def hold_task(**kw):
    return task(on_invalid="hold", **kw)


def test_success_on_attempt_two_records_both_attempts_and_reserves_each():
    h = BudgetHandle([BAD, GOOD])
    r = run_model_task(rt_for(h), hold_task(repair_budget=3), fallback=lambda: FALLBACK)
    assert not r.fallback_used and r.output != FALLBACK and r.output.summary == GOOD["summary"]
    assert [(a.attempt, a.kind, a.outcome) for a in r.attempts] == [(0, "initial", "invalid"), (1, "repair", "valid")]
    assert all("reserved=100" in a.detail for a in r.attempts)
    assert len(h.requests) == 2 and len(h.estimates) == 2 and r.repairs_used == 1
    assert h.requests[1].idempotency_key.endswith(":repair1")
    assert r.record().repairs_used == 1 and r.usage.requests == 2


def test_exhaustion_holds_after_three_repairs_and_never_falls_back():
    h = BudgetHandle([BAD, BAD, BAD, BAD, GOOD])
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold_task(repair_budget=MAX_HOLD_REPAIR_BUDGET), fallback=lambda: FALLBACK)
    e = ei.value
    assert isinstance(e, PermissionError)  # the engine maps PermissionError -> POLICY_HOLD -> workflow HELD
    assert FailureClass.POLICY_HOLD in HELD_FAILURES
    assert e.reason.startswith("OUTPUT_INVALID_AFTER_REPAIRS: 3 repair(s) used")
    assert len(h.requests) == 4 and len(h.answers) == 1  # 1 + 3 calls, never a fifth
    assert [(a.kind, a.outcome) for a in e.attempts] == [("initial", "invalid")] + [("repair", "invalid")] * 3
    rec = e.record()
    assert rec["status"] == "HELD" and rec["calls"] == 4 and rec["reserved_total_microcredits"] == 400
    assert len(rec["attempts"]) == 4 and "MODEL_TASK_HELD draft_copy" in str(e)
    # problem locations/types only; no output value is echoed
    assert all("summary" not in a.detail or "string_too_short" in a.detail for a in e.attempts)


def test_ceiling_respected_holds_before_the_attempt_that_does_not_fit():
    # budget fits exactly two attempts of 100 µcr: the third is never sent
    h = BudgetHandle([BAD, BAD, GOOD], per_call=100, budget=250)
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold_task(repair_budget=3), fallback=lambda: FALLBACK)
    assert ei.value.reason.startswith("BUDGET_EXHAUSTED: attempt 3 needs 100")
    assert len(h.requests) == 2 and ei.value.outcome.reserved_total_microcredits == 200
    assert ei.value.outcome.reserved_total_microcredits <= 250


def test_repair_attempt_bound_is_its_own_larger_estimate():
    h = BudgetHandle([BAD, GOOD], per_call=100, grow=60, budget=150)
    with pytest.raises(ModelTaskHeld) as ei:  # the repair request (one more message) needs 160 > 50 left
        run_model_task(rt_for(h), hold_task(repair_budget=1), fallback=lambda: FALLBACK)
    assert h.estimates == [100, 160] and len(h.requests) == 1
    assert ei.value.reason.startswith("BUDGET_EXHAUSTED: attempt 2 needs 160")


def test_unknown_bound_or_budget_holds_before_any_call():
    h = BudgetHandle([GOOD], per_call=None)
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold_task(), fallback=lambda: FALLBACK)
    assert ei.value.reason.startswith("COST_UNKNOWN") and h.requests == []
    plain = FakeHandle([GOOD])  # no estimate and no remaining ceiling reported -> fail closed
    with pytest.raises(ModelTaskHeld):
        run_model_task(rt_for(plain), hold_task(), fallback=lambda: FALLBACK)
    assert plain.requests == []


def test_settled_over_bound_holds_even_when_valid():
    h = BudgetHandle([GOOD], per_call=100, settled=150)
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold_task(), fallback=lambda: FALLBACK)
    assert ei.value.reason.startswith("SETTLED_OVER_BOUND")


def test_provider_errors_hold_and_are_never_repaired():
    h = BudgetHandle([ProviderError(ErrorKind.READ_TIMEOUT, "t", charge=ChargeStatus.POSSIBLE), GOOD])
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold_task(repair_budget=3), fallback=lambda: FALLBACK)
    assert ei.value.reason.startswith("PROVIDER_UNCERTAIN") and len(h.requests) == 1
    assert ei.value.attempts[0].outcome == "provider_error" and ei.value.usage.charge_uncertain
    h = BudgetHandle([ProviderError(ErrorKind.SERVER_ERROR, "5xx"), GOOD])
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold_task(repair_budget=3), fallback=lambda: FALLBACK)
    assert ei.value.reason.startswith("PROVIDER_FAILED") and len(h.requests) == 1


def test_handle_refusal_holds_with_the_attempt_recorded():
    h = BudgetHandle([PermissionError("HOLD: reservation budget exhausted")])
    with pytest.raises(ModelTaskHeld) as ei:
        run_model_task(rt_for(h), hold_task(), fallback=lambda: FALLBACK)
    assert ei.value.reason.startswith("PROVIDER_DENIED") and ei.value.attempts[0].outcome == "provider_error"


def test_valid_first_answer_is_returned_unaltered():
    h = BudgetHandle([GOOD])
    r = run_model_task(rt_for(h), hold_task(), fallback=lambda: FALLBACK)
    assert r.output.model_dump(mode="json") == GOOD and r.attempts[0].outcome == "valid"


def test_deterministic_mode_and_default_policy_unchanged():
    h = BudgetHandle([GOOD])
    r = run_model_task(rt_for(h, mode="deterministic"), hold_task(), fallback=lambda: FALLBACK)
    assert r.fallback_used and h.requests == []  # no provider request at all in deterministic mode
    h = BudgetHandle([BAD, BAD])
    r = run_model_task(rt_for(h), task(repair_budget=1), fallback=lambda: FALLBACK)  # default: fallback path
    assert r.fallback_used and r.fallback_reason == "OUTPUT_INVALID_AFTER_REPAIRS" and h.estimates == []


def test_repair_bounds():
    with pytest.raises(ValidationError):
        task(repair_budget=3)  # the fallback path keeps its bound of 2
    with pytest.raises(ValidationError):
        hold_task(repair_budget=4)  # structured_output hard maximum
    assert hold_task(repair_budget=3).repair_budget == 3 == so.MAX_REPAIRS


def test_run_with_repair_callable_bound_and_custom_validator():
    calls = []

    def call(n, text):
        calls.append(text)
        return so.AttemptResult(raw="x", cost_microcredits=None)

    def validate(n, res):
        return so.Validation(n == 1, {} if n == 1 else None, () if n == 1 else (so.Problem("OTHER", "/a", "r"),))

    o = so.run_with_repair(None, call, max_repairs=2, per_attempt_bound=lambda n, t: 10 + n,
                           budget_microcredits=100, validate=validate)
    assert o.status == "VALID" and [a.reserved_microcredits for a in o.attempts] == [10, 11]
    assert o.charged_total_microcredits == 21 and calls[0] is None and calls[1].startswith("Your previous answer")
    with pytest.raises(ValueError):
        so.run_with_repair(None, call, per_attempt_bound=1, budget_microcredits=1)
