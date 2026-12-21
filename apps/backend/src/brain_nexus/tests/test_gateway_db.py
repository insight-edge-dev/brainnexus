"""Provider gateway hardening, DB-backed (batch 5 lane A). Disposable test DB only; fake clock/sleep; no network.

Covers: success + settlement, retries (connect timeout, 429 Retry-After, 5xx), quota (no retry), uncertain charges
(read timeout, possible charge, invalid response), circuit breaker, concurrency, cancellation, budgets
(request/run/daily/total), duplicates (succeeded/in-flight/uncertain), reconciliation, kill switch mid-retry,
the real-mode gate (closed by default; a fake factory only when every gate passes), redaction and health.
"""

from __future__ import annotations

import logging
import secrets
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors.mock_adapter import MockAdapter
from brain_nexus.connectors.provider_gateway import BudgetedHandle, ProviderGateway
from brain_nexus.connectors.provider_types import (
    CancelToken,
    ChargeStatus,
    ContentPart,
    ErrorKind,
    Message,
    Operation,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    RateSnapshot,
    Usage,
)
from brain_nexus.core.contracts import Decision
from brain_nexus.tests.conftest import B1, B3, T1, T2, principal
from brain_nexus.tests.test_staging_usage_db import staging_auth  # noqa: F401 - batch 6 lane A fixture

FAKE_KEY = "sk-" + "Zz9" * 10  # API-key-shaped, not a real key


class FakeTime:
    def __init__(self):
        self.t = 0.0
        self.sleeps: list[float] = []
        self.on_sleep = None

    def clock(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s
        if self.on_sleep:
            self.on_sleep()


def make_gw(db, settings, script=None, **kw):
    ft = FakeTime()
    gw = ProviderGateway(db, settings, mock_adapter=MockAdapter(script=script), clock=ft.clock, sleep=ft.sleep,
                         rand=lambda: 0.5, **kw)
    return gw, ft


def req(op=Operation.TEXT, tenant=T1, brand=B1, **kw) -> ProviderRequest:
    base = dict(idempotency_key=f"idem-{uuid.uuid4()}", correlation_id=f"corr-{uuid.uuid4()}", tenant_id=tenant,
                brand_id=brand, provider_id="mock", operation=op, max_output_units=50)
    if op in (Operation.EMBEDDING, Operation.SPEECH):
        base["input_texts"] = ("hello world",)
    elif op is Operation.VIDEO:  # 2026-12-21 HeyGen lane: script in input_texts + avatar/voice/duration bound
        base["input_texts"] = ("hello world",)
        base["options"] = {"avatar_id": "mock-avatar", "voice_id": "mock-voice", "max_duration_s": 60}
    else:
        base["messages"] = (Message(role="user", parts=(ContentPart(kind="text", text="hello world"),),
                                    trusted=False),)
    if op is Operation.STRUCTURED:
        base.update(json_schema={"type": "object", "properties": {"title": {"type": "string"}},
                                 "required": ["title"]}, schema_name="caption")
    base.update(kw)
    return ProviderRequest(**base)


def pr_row(admin_engine, key):
    with admin_engine.connect() as c:
        return c.execute(text("SELECT state, charge_status, attempts, error_kind, cost_microcredits, reservation_id"
                              " FROM provider_requests WHERE idempotency_key=:k"), {"k": key}).mappings().first()


def res_state(admin_engine, rid):
    with admin_engine.connect() as c:
        return c.execute(text("SELECT state FROM spend_reservations WHERE reservation_id=:r"),
                         {"r": rid}).scalar_one()


def ledger(admin_engine, rid):
    with admin_engine.connect() as c:
        return [tuple(r) for r in c.execute(text("SELECT kind, amount_microcredits FROM spend_ledger"
                                                 " WHERE reservation_id=:r ORDER BY entry_id"), {"r": rid})]


def audit_text(admin_engine, key) -> str:
    with admin_engine.connect() as c:
        rows = c.execute(text("SELECT event::text FROM audit_log WHERE event->'envelope'->>'idempotency_key'=:k"),
                         {"k": key}).scalars().all()
    return "\n".join(rows)


def no_reservation(admin_engine, key):
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM spend_reservations WHERE idempotency_key LIKE :k"),
                         {"k": f"%{key}"}).scalar_one() == 0


P = principal


# ---- success / settlement ----------------------------------------------------------------------------------------
@pytest.mark.parametrize("op", list(Operation))
def test_every_operation_succeeds_synthetic_and_settles_once(db, settings, admin_engine, op):
    gw, _ = make_gw(db, settings)
    p, r = P(), req(op)
    out = gw.execute(p, p.scope, r)
    assert (out.decision, out.reason) == (Decision.ALLOW, "SUCCEEDED"), out.error
    assert out.response.synthetic is True and out.response.usage.cost_status == "KNOWN"
    row = pr_row(admin_engine, r.idempotency_key)
    assert (row["state"], row["attempts"], row["charge_status"]) == ("SUCCEEDED", 1, "NONE")
    assert res_state(admin_engine, out.reservation_id) == "SETTLED"
    assert [k for k, _ in ledger(admin_engine, out.reservation_id)] == ["reserve", "settle"]
    assert gw.real_adapter_constructions == 0 and gw.real_calls == {}
    assert r.correlation_id in audit_text(admin_engine, r.idempotency_key)


# ---- retries -----------------------------------------------------------------------------------------------------
def test_connect_timeout_is_retried_with_backoff(db, settings, admin_engine):
    gw, ft = make_gw(db, settings, [ProviderError(ErrorKind.CONNECT_TIMEOUT, "connect timed out")])
    p, r = P(), req()
    out = gw.execute(p, p.scope, r)
    assert out.reason == "SUCCEEDED" and gw.mock_adapter.calls == 2
    assert ft.sleeps == [0.25]  # full jitter: 0.5 * base 0.5
    assert pr_row(admin_engine, r.idempotency_key)["attempts"] == 2


def test_rate_limit_honours_retry_after_capped(db, settings, admin_engine):
    gw, ft = make_gw(db, settings, [ProviderError(ErrorKind.RATE_LIMITED, "429", retry_after_s=7),
                                    ProviderError(ErrorKind.RATE_LIMITED, "429", retry_after_s=29)])
    p = P()
    assert gw.execute(p, p.scope, req()).reason == "SUCCEEDED"
    assert ft.sleeps == [7.0, 29.0]
    # home lane A (2026-12-21), intentional change: a Retry-After above the cap (30 s) is never shortened to the cap
    # (that retried before the provider allowed it); the gateway stops, releases, and does not call again
    gw2, ft2 = make_gw(db, settings, [ProviderError(ErrorKind.RATE_LIMITED, "429", retry_after_s=999)])
    r = req()
    out = gw2.execute(p, p.scope, r)
    assert out.reason == "DEADLINE_EXCEEDED" and gw2.mock_adapter.calls == 1 and ft2.sleeps == []
    assert res_state(admin_engine, out.reservation_id) == "RELEASED"


def test_quota_exhausted_is_never_retried_and_releases(db, settings, admin_engine):
    gw, ft = make_gw(db, settings, [ProviderError(ErrorKind.QUOTA_EXHAUSTED, "insufficient quota")])
    p, r = P(), req()
    out = gw.execute(p, p.scope, r)
    assert (out.decision, out.reason, out.error.kind) == (Decision.DENY, "PROVIDER_FAILED", ErrorKind.QUOTA_EXHAUSTED)
    assert gw.mock_adapter.calls == 1 and ft.sleeps == []
    assert pr_row(admin_engine, r.idempotency_key)["state"] == "FAILED_NOT_CHARGED"
    assert res_state(admin_engine, out.reservation_id) == "RELEASED"
    assert [k for k, _ in ledger(admin_engine, out.reservation_id)] == ["reserve", "release"]


def test_server_error_then_success_and_bounded_exhaustion(db, settings, admin_engine):
    gw, _ = make_gw(db, settings, [ProviderError(ErrorKind.SERVER_ERROR, "502")])
    p = P()
    assert gw.execute(p, p.scope, req()).reason == "SUCCEEDED" and gw.mock_adapter.calls == 2
    gw2, ft = make_gw(db, settings, [ProviderError(ErrorKind.SERVER_ERROR, "503")] * 5)
    r = req()
    out = gw2.execute(p, p.scope, r)
    assert out.reason == "RETRIES_EXHAUSTED" and gw2.mock_adapter.calls == 3 and len(ft.sleeps) == 2
    assert res_state(admin_engine, out.reservation_id) == "RELEASED"


def test_total_deadline_stops_retries(db, settings):
    gw, _ = make_gw(db, settings, [ProviderError(ErrorKind.RATE_LIMITED, "429", retry_after_s=25)] * 3,
                    gateway_settings=gp.GatewaySettings(total_deadline_s=20))
    p = P()
    out = gw.execute(p, p.scope, req())
    assert out.reason == "DEADLINE_EXCEEDED" and gw.mock_adapter.calls == 1


# ---- uncertain charges -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("err", [
    ProviderError(ErrorKind.READ_TIMEOUT, "read timed out"),
    ProviderError(ErrorKind.SERVER_ERROR, "500 after processing", charge=ChargeStatus.POSSIBLE),
    ProviderError(ErrorKind.CANCELLED, "cancelled mid-request", charge=ChargeStatus.UNKNOWN),
])
def test_uncertain_outcomes_stop_and_stay_reserved(db, settings, admin_engine, err):
    gw, ft = make_gw(db, settings, [err])
    p, r = P(), req()
    out = gw.execute(p, p.scope, r)
    assert (out.decision, out.reason) == (Decision.HOLD, "UNCERTAIN")
    assert gw.mock_adapter.calls == 1 and ft.sleeps == []  # never blind-retried
    row = pr_row(admin_engine, r.idempotency_key)
    assert row["state"] == "UNCERTAIN" and row["charge_status"] in ("UNKNOWN", "POSSIBLE")
    assert res_state(admin_engine, out.reservation_id) == "UNCERTAIN"
    assert [k for k, _ in ledger(admin_engine, out.reservation_id)] == ["reserve"]
    assert "provider.uncertain" in audit_text(admin_engine, r.idempotency_key)


def test_invalid_response_is_held_uncertain_not_retried(db, settings, admin_engine):
    def bad(r: ProviderRequest) -> ProviderResponse:
        return ProviderResponse(idempotency_key=r.idempotency_key, provider_id="mock", model_id=r.model_id,
                                operation=r.operation, output_json={"wrong": 1}, usage=Usage(), synthetic=True)

    gw, _ = make_gw(db, settings, [bad])
    p, r = P(), req(Operation.STRUCTURED)
    out = gw.execute(p, p.scope, r)
    assert out.reason == "UNCERTAIN" and out.error.kind is ErrorKind.RESPONSE_INVALID
    assert pr_row(admin_engine, r.idempotency_key)["charge_status"] == "CONFIRMED"


def test_missing_usage_keeps_reserved_amount_as_estimated(db, settings, admin_engine):
    def no_usage(r: ProviderRequest) -> ProviderResponse:
        return MockAdapter().answer(r).model_copy(update={"usage": Usage()})

    gw, _ = make_gw(db, settings, [no_usage])
    p, r = P(), req()
    out = gw.execute(p, p.scope, r)
    assert out.response.usage.cost_status == "ESTIMATED"
    reserved, settled = ledger(admin_engine, out.reservation_id)
    assert reserved[1] == settled[1] == out.response.usage.cost_microcredits


# ---- circuit breaker / concurrency -------------------------------------------------------------------------------
def test_circuit_opens_refuses_without_reservation_then_half_open_probe_closes(db, settings, admin_engine):
    gs = gp.GatewaySettings(max_attempts=1, circuit_failure_threshold=2, circuit_cooldown_s=10)
    gw, ft = make_gw(db, settings, [ProviderError(ErrorKind.SERVER_ERROR, "500")] * 2, gateway_settings=gs)
    p = P()
    for _ in range(2):
        assert gw.execute(p, p.scope, req()).reason == "RETRIES_EXHAUSTED"
    assert gw.breaker("mock").state == "OPEN"
    r = req()
    out = gw.execute(p, p.scope, r)
    assert (out.reason, out.error.kind) == ("CIRCUIT_OPEN", ErrorKind.CIRCUIT_OPEN)
    assert no_reservation(admin_engine, r.idempotency_key) and gw.mock_adapter.calls == 2
    ft.t += 10
    assert gw.execute(p, p.scope, req()).reason == "SUCCEEDED"
    assert gw.breaker("mock").state == "CLOSED"


def test_concurrency_limit_refuses_without_reservation_leak(db, settings, admin_engine):
    gw, _ = make_gw(db, settings, gateway_settings=gp.GatewaySettings(default_max_concurrency=1))
    p, r = P(), req()
    assert gw.limiter("mock").try_acquire()
    out = gw.execute(p, p.scope, r)
    assert (out.reason, out.error.kind) == ("CONCURRENCY_LIMIT", ErrorKind.CONCURRENCY_LIMIT)
    assert no_reservation(admin_engine, r.idempotency_key) and gw.mock_adapter.calls == 0
    gw.limiter("mock").release()
    assert gw.execute(p, p.scope, req()).reason == "SUCCEEDED" and gw.limiter("mock").in_use == 0


# ---- cancellation ------------------------------------------------------------------------------------------------
def test_cancel_before_send_releases(db, settings, admin_engine):
    gw, _ = make_gw(db, settings)
    tok = CancelToken()
    tok.cancel()
    p, r = P(), req()
    out = gw.execute(p, p.scope, r, cancel=tok)
    assert (out.reason, out.error.kind) == ("CANCELLED", ErrorKind.CANCELLED) and gw.mock_adapter.calls == 0
    assert res_state(admin_engine, out.reservation_id) == "RELEASED"
    assert pr_row(admin_engine, r.idempotency_key)["state"] == "FAILED_NOT_CHARGED"


def test_cancel_between_backoffs_stops_without_another_call(db, settings, admin_engine):
    gw, ft = make_gw(db, settings, [ProviderError(ErrorKind.CONNECT_TIMEOUT, "x")])
    tok = CancelToken()
    ft.on_sleep = tok.cancel
    p = P()
    out = gw.execute(p, p.scope, req(), cancel=tok)
    assert out.reason == "CANCELLED" and gw.mock_adapter.calls == 1
    assert res_state(admin_engine, out.reservation_id) == "RELEASED"


# ---- kill switches -----------------------------------------------------------------------------------------------
def test_kill_switch_blocks_before_any_adapter_call(db, settings, kill_switch, admin_engine):
    gw, _ = make_gw(db, settings)
    p, r = P(), req()
    with kill_switch("global", "*"):
        out = gw.execute(p, p.scope, r)
    assert (out.reason, out.error.kind) == ("KILL_SWITCH", ErrorKind.PROVIDER_DISABLED)
    assert gw.mock_adapter.calls == 0 and no_reservation(admin_engine, r.idempotency_key)


def test_kill_switch_mid_retry_stops_and_releases(db, settings, admin_engine):
    gw, ft = make_gw(db, settings, [ProviderError(ErrorKind.SERVER_ERROR, "500")])

    def flip():
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO kill_switches VALUES ('provider','mock',false)"))

    ft.on_sleep = flip
    p = P()
    try:
        out = gw.execute(p, p.scope, req())
    finally:
        with admin_engine.begin() as c:
            c.execute(text("DELETE FROM kill_switches WHERE level='provider' AND key='mock'"))
    assert out.reason == "KILL_SWITCH" and gw.mock_adapter.calls == 1
    assert res_state(admin_engine, out.reservation_id) == "RELEASED"


# ---- budgets -----------------------------------------------------------------------------------------------------
def test_per_request_budget(db, settings, admin_engine):
    gw, _ = make_gw(db, settings, gateway_settings=gp.GatewaySettings(mock_limits=gp.StagedLimits(10)))
    p, r = P(), req()
    out = gw.execute(p, p.scope, r)
    assert (out.reason, out.error.kind) == ("BUDGET_REQUEST_EXCEEDED", ErrorKind.BUDGET_EXCEEDED)
    assert no_reservation(admin_engine, r.idempotency_key)


def test_per_run_budget_counts_the_whole_run(db, settings):
    gw, _ = make_gw(db, settings, gateway_settings=gp.GatewaySettings(mock_limits=gp.StagedLimits(None, 80)))
    p, run = P(), f"run-{uuid.uuid4()}"
    first = gw.execute(p, p.scope, req(run_id=run))  # estimate 72 <= 80; settles at actual cost
    assert first.reason == "SUCCEEDED"
    assert gw.execute(p, p.scope, req(run_id=run)).reason == "BUDGET_RUN_EXCEEDED"
    assert gw.execute(p, p.scope, req(run_id=f"run-{uuid.uuid4()}")).reason == "SUCCEEDED"  # another run


def test_daily_budget(db, settings):
    gw, _ = make_gw(db, settings)
    p = P(tenant=T2, brand=B3, prop=None, actor="actor-b1")
    with db.scoped(T2) as c:
        today = gw._spent_today(c, T2, "mock", True)
    gw.gateway_settings = gp.GatewaySettings(mock_limits=gp.StagedLimits(None, None, today + 80))
    assert gw.execute(p, p.scope, req(tenant=T2, brand=B3)).reason == "SUCCEEDED"
    assert gw.execute(p, p.scope, req(tenant=T2, brand=B3)).reason == "BUDGET_DAILY_EXCEEDED"


def test_total_cap(db, settings, admin_engine):
    tenant_settings = replace(settings, synthetic_cap_microcredits=1)
    gw, _ = make_gw(db, tenant_settings)
    p, r = P(), req()
    out = gw.execute(p, p.scope, r)
    assert out.reason == "CAP_EXCEEDED" and gw.mock_adapter.calls == 0


# ---- duplicates --------------------------------------------------------------------------------------------------
def test_duplicate_of_succeeded_replays_without_a_second_call(db, settings):
    gw, _ = make_gw(db, settings)
    p, r = P(), req(Operation.STRUCTURED)
    first = gw.execute(p, p.scope, r)
    again = gw.execute(p, p.scope, r)
    assert (again.decision, again.reason, again.duplicate) == (Decision.ALLOW, "DUPLICATE_SUCCEEDED", True)
    assert again.response == first.response and gw.mock_adapter.calls == 1


def test_duplicate_in_flight_is_refused(db, settings):
    gw, _ = make_gw(db, settings)
    p, r = P(), req()
    inner = {}

    def reenter(rq: ProviderRequest) -> ProviderResponse:
        inner["out"] = gw.execute(p, p.scope, rq)
        return MockAdapter().answer(rq)

    gw.mock_adapter.script = [reenter]
    assert gw.execute(p, p.scope, r).reason == "SUCCEEDED"
    assert inner["out"].reason == "DUPLICATE_IN_FLIGHT" and gw.mock_adapter.calls == 1


def test_duplicate_of_uncertain_is_held_never_resent(db, settings):
    gw, _ = make_gw(db, settings, [ProviderError(ErrorKind.READ_TIMEOUT, "x")])
    p, r = P(), req()
    gw.execute(p, p.scope, r)
    again = gw.execute(p, p.scope, r)
    assert (again.decision, again.reason) == (Decision.HOLD, "UNCERTAIN") and gw.mock_adapter.calls == 1
    assert again.error.charge is ChargeStatus.UNKNOWN


# ---- reconciliation ----------------------------------------------------------------------------------------------
def _uncertain(db, settings, p):
    gw, _ = make_gw(db, settings, [ProviderError(ErrorKind.READ_TIMEOUT, "x")])
    r = req()
    out = gw.execute(p, p.scope, r)
    assert out.reason == "UNCERTAIN"
    return gw, r, out


def test_reconcile_settles_actual_with_evidence_and_separation(db, settings, admin_engine):
    requester = P(actor="human-req-1", human=True, roles=("publisher", "billing_approver"))
    gw, r, out = _uncertain(db, settings, requester)
    k = r.idempotency_key
    assert gw.reconcile(requester, k, actual_cost_microcredits=5, evidence_ref="inv-1").reason == "SELF_APPROVAL"
    plain = P(actor="ops-2", human=True)
    assert gw.reconcile(requester, k, actual_cost_microcredits=5, evidence_ref="inv-1",
                        actor=plain).reason == "NOT_AUTHORIZED"
    billing = P(actor="billing-2", human=True, roles=("billing_approver",))
    assert gw.reconcile(requester, k, actual_cost_microcredits=5, evidence_ref=" ",
                        actor=billing).reason == "EVIDENCE_REQUIRED"
    assert gw.reconcile(requester, k, actual_cost_microcredits=5, evidence_ref=FAKE_KEY,
                        actor=billing).reason == "EVIDENCE_REQUIRED"
    done = gw.reconcile(requester, k, actual_cost_microcredits=5, evidence_ref="invoice:2026-12:line-7",
                        actor=billing)
    assert (done.decision, done.reason) == (Decision.ALLOW, "RECONCILED")
    row = pr_row(admin_engine, k)
    assert (row["state"], row["charge_status"], row["cost_microcredits"]) == ("RECONCILED", "CONFIRMED", 5)
    assert res_state(admin_engine, out.reservation_id) == "SETTLED"
    assert ledger(admin_engine, out.reservation_id)[-1] == ("reconcile", 5)
    assert gw.reconcile(requester, k, actual_cost_microcredits=5, evidence_ref="x",
                        actor=billing).reason == "NOT_UNCERTAIN"


def test_reconcile_release_with_evidence_of_no_charge(db, settings, admin_engine):
    agent = P(actor="agent:x")
    gw, r, out = _uncertain(db, settings, agent)
    billing = P(actor="billing-3", human=True, roles=("billing_approver",))
    assert gw.reconcile(agent, r.idempotency_key, actual_cost_microcredits=None, evidence_ref="usage-export:0",
                        actor=billing).reason == "RECONCILED"
    assert res_state(admin_engine, out.reservation_id) == "RELEASED"
    assert pr_row(admin_engine, r.idempotency_key)["charge_status"] == "NONE"


# ---- scope / validation ------------------------------------------------------------------------------------------
def test_scope_and_request_validation_refuse_before_reservation(db, settings, admin_engine):
    gw, _ = make_gw(db, settings)
    p = P()
    r = req(tenant=T2, brand=B3)
    assert gw.execute(p, p.scope, r).reason == "SCOPE_MISMATCH"
    r2 = req(Operation.STRUCTURED, json_schema=None, schema_name=None)
    assert gw.execute(p, p.scope, r2).reason == "REQUEST_INVALID"
    assert no_reservation(admin_engine, r2.idempotency_key) and gw.mock_adapter.calls == 0


def test_route_resolver_refusal(db, settings):
    def resolver(rq):
        raise ProviderError(ErrorKind.NOT_AUTHORIZED, "route PENDING_OWNER")

    gw, _ = make_gw(db, settings, route_resolver=resolver)
    p = P()
    assert gw.execute(p, p.scope, req()).reason == "ROUTE_REFUSED"


# ---- redaction ---------------------------------------------------------------------------------------------------
def test_api_key_in_adapter_error_never_reaches_audit_logs_or_response(db, settings, admin_engine, caplog):
    caplog.set_level(logging.DEBUG)
    gw, _ = make_gw(db, settings, [ProviderError(ErrorKind.AUTHENTICATION, f"Incorrect API key provided: {FAKE_KEY}")])
    p, r = P(), req()
    out = gw.execute(p, p.scope, r)
    assert out.reason == "PROVIDER_FAILED"
    assert FAKE_KEY not in str(out.error) and FAKE_KEY not in out.error.message
    assert FAKE_KEY not in audit_text(admin_engine, r.idempotency_key)
    assert FAKE_KEY not in caplog.text

    class Boom(Exception):
        pass

    def boom(rq):
        raise Boom(f"api_key={FAKE_KEY}")

    gw2, _ = make_gw(db, settings, [boom])
    r2 = req()
    out2 = gw2.execute(p, p.scope, r2)
    assert out2.reason == "UNCERTAIN" and FAKE_KEY not in str(out2.error)
    assert FAKE_KEY not in audit_text(admin_engine, r2.idempotency_key)


# ---- budgeted handle ---------------------------------------------------------------------------------------------
def test_budgeted_handle_execute_is_bound_to_the_step_reservation(db, settings, admin_engine):
    gw, _ = make_gw(db, settings)
    p = P()
    out = gw.reserve(p, p.scope, "mock", 200, f"k-{uuid.uuid4()}")
    h = BudgetedHandle(gw, p, out.reservation_id, 200)
    resp = h.execute(req())
    assert resp.synthetic and 0 < h.used_units <= 200
    with pytest.raises(ProviderError) as ei:
        h.execute(req(max_output_units=5000))
    assert ei.value.kind is ErrorKind.BUDGET_EXCEEDED
    assert h.generate("legacy path still works").synthetic  # legacy BudgetedHandle.generate unchanged
    assert gw.settle(p, out.reservation_id, h.used_units) is True
    assert res_state(admin_engine, out.reservation_id) == "SETTLED"


# ---- real-mode gate ----------------------------------------------------------------------------------------------
OPENAI_RATE = RateSnapshot(provider_id="openai", model_id="test-model", version="t1", unit="token",
                           input_microcredits_per_unit=1, output_microcredits_per_unit=2, source="OWNER_VERIFIED")


class FakeRealAdapter:
    """Never touches the network: proves the gate only."""

    provider_id = "openai"
    synthetic = False
    supported_operations = frozenset({Operation.TEXT})

    def __init__(self):
        self.calls = 0

    def execute(self, request, *, timeout_s, cancel):
        self.calls += 1
        return ProviderResponse(idempotency_key=request.idempotency_key, provider_id="openai",
                                model_id=request.model_id, operation=request.operation, output_text="fake",
                                usage=Usage(input_units=10, output_units=5), synthetic=False)

    def health(self):
        return {}


def insert_limit(admin_engine, **over):
    row = {"limit_id": uuid.uuid4(), "tenant_id": T1, "provider_id": "openai", "decision": "APPROVED",
           "max_microcredits": 1_000_000, "requested_by": "actor-a1", "approved_by": "billing-human-1",
           "approver_role": "billing_approver", "source": "PRIVATE_ACTUAL", "synthetic": False,
           "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
           "per_request_max_microcredits": 100_000, "per_run_max_microcredits": 200_000,
           "daily_max_microcredits": 500_000, "purpose": "staging_evaluation"}
    row.update(over)
    with admin_engine.begin() as c:
        c.execute(text(f"INSERT INTO spend_limits ({', '.join(row)}) VALUES ({', '.join(':' + k for k in row)})"), row)


@pytest.fixture
def clean_limits(admin_engine):
    yield
    with admin_engine.begin() as c:
        c.execute(text("DELETE FROM spend_limits"))


def real_gw(db, settings, environ=None, overrides=True):
    gs = gp.GatewaySettings(registry_decision_overrides={"openai": "APPROVED"} if overrides else {})
    gw, _ = make_gw(db, settings, gateway_settings=gs, environ=environ or {},
                    rates={("openai", "test-model"): OPENAI_RATE})
    built = []

    def factory():
        built.append(FakeRealAdapter())
        return built[-1]

    gw.register_adapter_factory("openai", factory, supported_operations=frozenset({Operation.TEXT}))
    return gw, built


def oreq(**kw):
    return req(provider_id="openai", model_id="test-model", run_id="run-eval-1", **kw)


def test_real_gate_closed_by_default(db, settings):
    gw = ProviderGateway(db, settings)
    p = P()
    out = gw.execute(p, p.scope, oreq())
    assert out.reason == "PROVIDER_NOT_APPROVED" and gw.real_adapter_constructions == 0
    gw2, built = real_gw(db, settings, overrides=False)
    assert gw2.execute(p, p.scope, oreq()).reason == "PROVIDER_NOT_APPROVED" and built == []


@pytest.mark.parametrize("case,expect", [
    ("no_limit", "NO_APPROVED_SPEND_CAP"),
    ("staged_null", "STAGED_LIMITS_MISSING"),
    ("wrong_purpose", "STAGED_LIMITS_MISSING"),
    ("flag_off", "REAL_EXECUTION_DISABLED"),
    ("env_test", "REAL_EXECUTION_DISABLED"),
    ("no_model", "MODEL_NOT_ROUTED"),
    ("pending_rate", "COST_UNKNOWN"),
])
def test_real_gate_fails_closed(db, settings, admin_engine, clean_limits, case, expect):
    env = {"BN_ENV": "dev", "BN_PROVIDER_REAL_ENABLED": "1"}
    if case == "flag_off":
        env = {"BN_ENV": "dev"}
    if case == "env_test":
        env = {"BN_ENV": "test", "BN_PROVIDER_REAL_ENABLED": "1"}
    gw, built = real_gw(db, settings, env)
    if case == "staged_null":
        insert_limit(admin_engine, daily_max_microcredits=None)
    elif case == "wrong_purpose":
        insert_limit(admin_engine, purpose="production")
    elif case != "no_limit":
        insert_limit(admin_engine)
    if case == "pending_rate":
        gw.rates = {("openai", "test-model"): OPENAI_RATE.model_copy(update={"source": "PENDING_OWNER"})}
    p = P()
    r = req(provider_id="openai", run_id="run-1") if case == "no_model" else oreq()
    assert gw.execute(p, p.scope, r).reason == expect
    assert built == [] and gw.real_adapter_constructions == 0 and gw.real_calls == {}


def test_real_gate_open_invokes_only_the_fake_factory_and_meters(db, settings, admin_engine, clean_limits,
                                                               staging_auth):
    # Batch 6 lane A: the open gate now also needs the named-human staging authorization (fixture ``staging_auth``).
    gw, built = real_gw(db, settings, {"BN_ENV": "dev", "BN_PROVIDER_REAL_ENABLED": "1"})
    insert_limit(admin_engine)
    p = P()
    out = gw.execute(p, p.scope, oreq())
    assert out.reason == "SUCCEEDED", out.error
    assert len(built) == 1 and built[0].calls == 1 and gw.real_adapter_constructions == 1
    assert gw.real_calls == {"openai": 1} and out.response.synthetic is False
    assert out.response.usage.cost_microcredits == 10 * 1 + 5 * 2
    assert ledger(admin_engine, out.reservation_id)[-1] == ("settle", 20)
    # per-request staged limit applies to real requests
    assert gw.execute(p, p.scope, oreq(max_output_units=60_000)).reason == "BUDGET_REQUEST_EXCEEDED"


# ---- health ------------------------------------------------------------------------------------------------------
def test_health_report_and_endpoint(db, settings):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app
    from brain_nexus.core.authz import DevTokenAuthenticator
    from brain_nexus.sandbox.models import ProviderHealthList

    ops = secrets.token_urlsafe(32)
    app = create_app(settings=settings, db=db, authn=DevTokenAuthenticator(
        {ops: {"actor_id": "actor-a1", "roles": ["publisher"], "tenant_id": T1, "brand_id": B1}}))
    r = TestClient(app).get("/sandbox/v1/providers", headers={"Authorization": f"Bearer {ops}"})
    assert r.status_code == 200, r.text
    body = ProviderHealthList.model_validate(r.json())
    assert body.real_execution == "DISABLED"
    items = {i.provider_id: i for i in body.items}
    assert items["mock"].synthetic and items["mock"].approved_cap_microcredits == settings.synthetic_cap_microcredits
    assert set(items["mock"].supported_operations) == {o.value for o in Operation}
    o = items["openai"]
    assert (o.kind, o.decision, o.enabled, o.configured, o.approved_cap_microcredits, o.real_calls_total) == \
        ("real", "CORE_AFTER_APPROVAL", False, False, 0, 0)
    assert "sk-" not in r.text
