"""Staging-evaluation usage accounting, DB-backed (batch 6 lane A). Disposable test DB only; no network.

Every "real" adapter here is an in-process fake (``synthetic = False`` only to exercise the real-provider path); no
SDK client, no socket. Covers: named-human authorization, independent billing approval, provider/model allow-lists,
append-only usage records (RESERVED/SETTLED/RELEASED/UNCERTAIN/RECONCILED/CORRECTION), token + cost variance,
uncertain charges never retried, atomic reservations under concurrency (per-run limit, same key), emergency shutdown
(immediate, mid-retry, audited, resume separation), forced RLS, W29 read model (NON_BILLABLE).
"""

from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors import staging_usage as su
from brain_nexus.connectors.mock_adapter import MockAdapter, synthetic_rates
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.connectors.provider_types import (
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
from brain_nexus.tests.conftest import B1, T1, T2, principal

RATE = RateSnapshot(provider_id="openai", model_id="test-model", version="t1", unit="token",
                    input_microcredits_per_unit=1, output_microcredits_per_unit=2, source="OWNER_VERIFIED")
ENV_ON = {"BN_ENV": "dev", "BN_PROVIDER_REAL_ENABLED": "1"}
OWNER = dict(actor="owner-human-1", roles=("account_owner",), human=True)
BILLING = dict(actor="billing-human-1", roles=("billing_approver",), human=True)


class FakeTime:
    def __init__(self):
        self.t = 0.0
        self.on_sleep = None

    def clock(self):
        return self.t

    def sleep(self, s):
        self.t += s
        if self.on_sleep:
            self.on_sleep()


class FakeReal:
    """In-process stand-in for a real adapter (no SDK, no network). Thread-safe call counter."""

    provider_id = "openai"
    synthetic = False
    supported_operations = frozenset({Operation.TEXT})

    def __init__(self, script=None, gate: threading.Event | None = None, usage=(10, 5)):
        self.calls = 0
        self.script = list(script or [])
        self.gate = gate
        self.usage = usage
        self._lock = threading.Lock()

    def execute(self, request, *, timeout_s, cancel):
        with self._lock:
            self.calls += 1
            step = self.script.pop(0) if self.script else None
        if self.gate is not None:
            self.gate.wait(10)
        if isinstance(step, ProviderError):
            raise step
        i, o = self.usage
        return ProviderResponse(idempotency_key=request.idempotency_key, provider_id="openai",
                                model_id=request.model_id, operation=request.operation, output_text="fake",
                                usage=Usage(input_units=i, output_units=o), provider_request_ref="req-fake",
                                synthetic=False)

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
def limits(admin_engine):
    yield lambda **over: insert_limit(admin_engine, **over)
    with admin_engine.begin() as c:
        c.execute(text("DELETE FROM spend_limits"))


@pytest.fixture
def staging_auth(db, settings):
    """A named-human AUTHORIZE record for openai/test-model; revoked (appended REVOKE) afterwards."""
    owner = principal(**OWNER)
    su.authorize(db, settings, owner, provider_id="openai", allowed_models=["test-model"],
                 expires_at=datetime.now(timezone.utc) + timedelta(hours=1), evidence_ref="decision-record:test-only")
    yield owner
    su.revoke(db, settings, owner, provider_id="openai", reason="test teardown")


@pytest.fixture
def resume_after(db, settings):
    yield
    su.resume(db, settings, principal(**OWNER), reason="test teardown")


def gateway(db, settings, adapter: FakeReal, environ=None, **gs):
    ft = FakeTime()
    gw = ProviderGateway(db, settings, mock_adapter=MockAdapter(), clock=ft.clock, sleep=ft.sleep, rand=lambda: 0.5,
                         gateway_settings=gp.GatewaySettings(registry_decision_overrides={"openai": "APPROVED"}, **gs),
                         environ=ENV_ON if environ is None else environ,
                         rates={**synthetic_rates(), ("openai", "test-model"): RATE})
    gw.register_adapter_factory("openai", lambda: adapter, supported_operations=frozenset({Operation.TEXT}))
    return gw, ft


def oreq(run_id="run-eval-1", **kw) -> ProviderRequest:
    base = dict(idempotency_key=f"idem-{uuid.uuid4()}", correlation_id=f"corr-{uuid.uuid4()}", tenant_id=T1,
                brand_id=B1, provider_id="openai", model_id="test-model", operation=Operation.TEXT,
                max_output_units=50, run_id=run_id,
                messages=(Message(role="user", parts=(ContentPart(kind="text", text="hello world"),), trusted=False),))
    base.update(kw)
    return ProviderRequest(**base)


def records(admin_engine, key):
    with admin_engine.connect() as c:
        return [dict(r) for r in c.execute(text(
            "SELECT seq, kind, estimate_microcredits, input_units, output_units, cost_microcredits, cost_status,"
            " charge_status, variance_microcredits, billing_scope, purpose, synthetic, corrects_seq, actor_id"
            " FROM staging_usage_records WHERE request_key=:k ORDER BY seq"), {"k": key}).mappings()]


def audit_events(admin_engine, event_type) -> int:
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM audit_log WHERE event->'envelope'->>'event_type'=:e"),
                         {"e": event_type}).scalar_one()


P = principal


# ---- authorization gate ------------------------------------------------------------------------------------------
def test_no_human_authorization_refuses_before_any_adapter_or_reservation(db, settings, admin_engine, limits):
    limits()
    fake = FakeReal()
    gw, _ = gateway(db, settings, fake)
    r = oreq()
    out = gw.execute(P(), P().scope, r)
    assert (out.decision, out.reason) == (Decision.DENY, "HUMAN_AUTHORIZATION_MISSING")
    assert out.error.kind is ErrorKind.NOT_AUTHORIZED
    assert fake.calls == 0 and gw.real_calls == {} and records(admin_engine, r.idempotency_key) == []


def test_authorization_requires_a_named_human_authorizer(db, settings):
    with pytest.raises(su.StagingUsageError) as e:
        su.authorize(db, settings, P(), provider_id="openai", allowed_models=["test-model"],
                     expires_at=datetime.now(timezone.utc) + timedelta(hours=1), evidence_ref="x-ref")
    assert e.value.code == "NOT_AUTHORIZED"
    with pytest.raises(su.StagingUsageError) as e:
        su.authorize(db, settings, P(**OWNER), provider_id="openai", allowed_models=["m"],
                     expires_at=datetime.now(timezone.utc) + timedelta(hours=1), evidence_ref="sk-" + "Zz9" * 10)
    assert e.value.code == "EVIDENCE_REQUIRED"
    with pytest.raises(su.StagingUsageError) as e:
        su.authorize(db, settings, P(**OWNER), provider_id="other", allowed_models=["m"],
                     expires_at=datetime.now(timezone.utc) + timedelta(hours=1), evidence_ref="x-ref")
    assert e.value.code == "PROVIDER_NOT_ALLOWLISTED"


def test_billing_approval_must_be_independent_of_the_authorizer(db, settings, admin_engine, limits, staging_auth):
    limits(approved_by="owner-human-1")  # the human authorizer also approved the spend
    fake = FakeReal()
    gw, _ = gateway(db, settings, fake)
    assert gw.execute(P(), P().scope, oreq()).reason == "BILLING_APPROVAL_NOT_INDEPENDENT"
    assert fake.calls == 0


def test_model_outside_the_authorization_allow_list_is_refused(db, settings, limits, staging_auth):
    limits()
    fake = FakeReal()
    gw, _ = gateway(db, settings, fake)
    gw.rates[("openai", "other-model")] = RATE.model_copy(update={"model_id": "other-model"})
    out = gw.execute(P(), P().scope, oreq(model_id="other-model"))
    assert out.reason == "MODEL_NOT_ALLOWLISTED" and fake.calls == 0


def test_provider_allow_list_and_expired_authorization(db, settings, admin_engine):
    with db.scoped(T1) as conn:
        lim = {"approved_by": "billing-human-1", "requested_by": "actor-a1"}
        assert su.authorization_problem(conn, T1, "anthropic-x", "m", lim, {}) == "PROVIDER_NOT_ALLOWLISTED"
    with admin_engine.begin() as c:  # an expired AUTHORIZE is no authorization
        c.execute(text("INSERT INTO staging_eval_authorizations (tenant_id, provider_id, action, purpose,"
                       " allowed_models, authorized_by, authorizer_human, evidence_ref, expires_at, synthetic)"
                       " VALUES (:t, 'openai', 'AUTHORIZE', 'staging_evaluation', ARRAY['test-model'], 'owner-human-1',"
                       " true, 'old-ref', now() - interval '1 minute', false)"), {"t": T1})
    with db.scoped(T1) as conn:
        assert su.authorization_problem(conn, T1, "openai", "test-model", lim, {}) == "HUMAN_AUTHORIZATION_MISSING"
    with admin_engine.begin() as c, pytest.raises(DBAPIError):  # a human AUTHORIZE needs an expiry (CHECK)
        c.execute(text("INSERT INTO staging_eval_authorizations (tenant_id, provider_id, action, purpose,"
                       " allowed_models, authorized_by, authorizer_human, evidence_ref, synthetic)"
                       " VALUES (:t, 'openai', 'AUTHORIZE', 'staging_evaluation', ARRAY['m'], 'h', true, 'r', false)"),
                  {"t": T1})


# ---- usage records ----------------------------------------------------------------------------------------------
def test_success_records_estimate_actual_tokens_cost_and_variance(db, settings, admin_engine, limits, staging_auth):
    limits()
    fake = FakeReal(usage=(10, 5))
    gw, _ = gateway(db, settings, fake)
    r = oreq()
    out = gw.execute(P(), P().scope, r)
    assert out.reason == "SUCCEEDED", out.error
    est = gp.estimate_cost(r, RATE)
    recs = records(admin_engine, r.idempotency_key)
    assert [x["kind"] for x in recs] == ["RESERVED", "SETTLED"]
    assert recs[0]["estimate_microcredits"] == est
    s = recs[1]
    assert (s["input_units"], s["output_units"], s["cost_microcredits"], s["cost_status"]) == (10, 5, 20, "KNOWN")
    assert s["variance_microcredits"] == 20 - est and s["charge_status"] == "CONFIRMED"
    assert {x["billing_scope"] for x in recs} == {"NON_BILLABLE"} and {x["purpose"] for x in recs} == {su.PURPOSE}
    # a mock request never writes a staging record
    m = oreq(provider_id="mock", model_id=None, run_id=None)
    assert gw.execute(P(), P().scope, m).reason == "SUCCEEDED" and records(admin_engine, m.idempotency_key) == []


def test_records_are_append_only_and_tenant_isolated(db, settings, admin_engine, limits, staging_auth):
    limits()
    gw, _ = gateway(db, settings, FakeReal())
    r = oreq()
    assert gw.execute(P(), P().scope, r).reason == "SUCCEEDED"
    for stmt in ("UPDATE staging_usage_records SET cost_microcredits = 0 WHERE request_key = :k",
                 "DELETE FROM staging_usage_records WHERE request_key = :k"):
        with pytest.raises(DBAPIError):  # app role: no UPDATE/DELETE grant
            with db.scoped(T1, B1) as conn:
                conn.execute(text(stmt), {"k": r.idempotency_key})
        with pytest.raises(DBAPIError):  # owner: the append-only trigger refuses too
            with admin_engine.begin() as c:
                c.execute(text(stmt), {"k": r.idempotency_key})
    with db.scoped(T2) as conn:  # forced RLS
        assert conn.execute(text("SELECT count(*) FROM staging_usage_records")).scalar_one() == 0
        with pytest.raises(DBAPIError):
            conn.execute(text("INSERT INTO staging_usage_records (tenant_id, purpose, request_key, provider_id, kind,"
                              " actor_id, synthetic) VALUES (:t, 'staging_evaluation', 'k-x', 'openai', 'RESERVED',"
                              " 'a', false)"), {"t": T1})
    with admin_engine.begin() as c, pytest.raises(DBAPIError):  # never billable
        c.execute(text("INSERT INTO staging_usage_records (tenant_id, purpose, billing_scope, request_key, provider_id,"
                       " kind, actor_id, synthetic) VALUES (:t, 'staging_evaluation', 'BILLABLE', 'k-y', 'openai',"
                       " 'RESERVED', 'a', false)"), {"t": T1})


def test_corrections_are_new_rows_by_an_independent_billing_approver(db, settings, admin_engine, limits, staging_auth):
    limits()
    gw, _ = gateway(db, settings, FakeReal())
    r = oreq()
    assert gw.execute(P(), P().scope, r).reason == "SUCCEEDED"
    settled = records(admin_engine, r.idempotency_key)[-1]
    with pytest.raises(su.StagingUsageError) as e:
        su.correct(db, settings, P(), corrects_seq=settled["seq"], cost_microcredits=25, reason="r", evidence_ref="e")
    assert e.value.code == "NOT_AUTHORIZED"
    with pytest.raises(su.StagingUsageError) as e:  # the requester itself, even holding the role
        su.correct(db, settings, P(roles=("billing_approver",)), corrects_seq=settled["seq"], cost_microcredits=25,
                   reason="r", evidence_ref="e")
    assert e.value.code == "SELF_APPROVAL"
    seq = su.correct(db, settings, P(**BILLING), corrects_seq=settled["seq"], cost_microcredits=25,
                     reason="provider usage export differs", evidence_ref="usage-export:test-1")
    recs = records(admin_engine, r.idempotency_key)
    assert [x["kind"] for x in recs] == ["RESERVED", "SETTLED", "CORRECTION"]
    assert recs[1]["cost_microcredits"] == 20  # the original is untouched
    assert recs[2]["seq"] == seq and recs[2]["corrects_seq"] == settled["seq"] and recs[2]["cost_microcredits"] == 25
    with db.scoped(T1, B1) as conn:
        item = next(i for i in su.summary(conn, T1, B1, "2000-01-01T00:00:00Z", "2999-01-01T00:00:00Z")["items"]
                    if i["request_key"] == r.idempotency_key)
    assert item["cost_microcredits"] == 25 and item["corrected"] is True and item["state"] == "SETTLED"


def test_read_timeout_is_uncertain_never_retried_then_reconciled(db, settings, admin_engine, limits, staging_auth):
    limits()
    fake = FakeReal(script=[ProviderError(ErrorKind.READ_TIMEOUT, "read timed out", charge=ChargeStatus.UNKNOWN)])
    gw, _ = gateway(db, settings, fake)
    r = oreq()
    out = gw.execute(P(), P().scope, r)
    assert (out.decision, out.reason) == (Decision.HOLD, "UNCERTAIN") and fake.calls == 1
    again = gw.execute(P(), P().scope, r)  # same logical request: never re-sent as a new charge
    assert again.decision is Decision.HOLD and fake.calls == 1
    assert [x["kind"] for x in records(admin_engine, r.idempotency_key)] == ["RESERVED", "UNCERTAIN"]
    rec = gw.reconcile(P(), r.idempotency_key, actual_cost_microcredits=150, evidence_ref="usage-export:test-2",
                       actor=P(**BILLING))
    assert rec.reason == "RECONCILED"
    recs = records(admin_engine, r.idempotency_key)
    assert [x["kind"] for x in recs] == ["RESERVED", "UNCERTAIN", "RECONCILED"]
    assert recs[-1]["cost_microcredits"] == 150 and recs[-1]["variance_microcredits"] == 150 - recs[0][
        "estimate_microcredits"] and recs[-1]["actor_id"] == "billing-human-1"


def test_not_charged_failure_records_release(db, settings, admin_engine, limits, staging_auth):
    limits()
    fake = FakeReal(script=[ProviderError(ErrorKind.INVALID_REQUEST, "bad")])
    gw, _ = gateway(db, settings, fake)
    r = oreq()
    assert gw.execute(P(), P().scope, r).reason == "PROVIDER_FAILED"
    recs = records(admin_engine, r.idempotency_key)
    assert [x["kind"] for x in recs] == ["RESERVED", "RELEASED"] and recs[1]["charge_status"] == "NONE"


# ---- concurrency ------------------------------------------------------------------------------------------------
def _run_parallel(gw, reqs, gate, fake):
    results: list = [None] * len(reqs)

    def work(i):
        results[i] = gw.execute(P(), P().scope, reqs[i])

    threads = [threading.Thread(target=work, args=(i,)) for i in range(len(reqs))]
    for t in threads:
        t.start()
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:  # every thread either refused or is inside the adapter
        if fake.calls + sum(1 for x in results if x is not None) >= len(reqs):
            break
        time.sleep(0.02)
    gate.set()
    for t in threads:
        t.join(20)
    return results


def test_concurrent_requests_never_over_reserve_the_run_limit(db, settings, admin_engine, limits, staging_auth):
    probe = oreq()
    est = gp.estimate_cost(probe, RATE)
    limits(per_run_max_microcredits=3 * est)
    gate = threading.Event()
    fake = FakeReal(gate=gate)
    gw, _ = gateway(db, settings, fake, default_max_concurrency=16)
    run = f"run-{uuid.uuid4().hex[:8]}"
    results = _run_parallel(gw, [oreq(run_id=run) for _ in range(8)], gate, fake)
    reasons = sorted(o.reason for o in results)
    assert reasons.count("SUCCEEDED") == 3 and reasons.count("BUDGET_RUN_EXCEEDED") == 5, reasons
    assert fake.calls == 3


def test_concurrent_duplicates_reserve_and_call_exactly_once(db, settings, admin_engine, limits, staging_auth):
    limits()
    gate = threading.Event()
    fake = FakeReal(gate=gate)
    gw, _ = gateway(db, settings, fake, default_max_concurrency=16)
    r = oreq()
    results = _run_parallel(gw, [r] * 6, gate, fake)
    assert sorted(o.reason for o in results).count("SUCCEEDED") == 1 and fake.calls == 1
    assert [x["kind"] for x in records(admin_engine, r.idempotency_key)] == ["RESERVED", "SETTLED"]
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM spend_reservations WHERE idempotency_key LIKE :k"),
                         {"k": f"%{r.idempotency_key}"}).scalar_one() == 1


# ---- emergency shutdown -----------------------------------------------------------------------------------------
def test_shutdown_denies_immediately_and_is_audited(db, settings, admin_engine, limits, staging_auth, resume_after):
    limits()
    fake = FakeReal()
    gw, _ = gateway(db, settings, fake)
    before = audit_events(admin_engine, "staging_eval.shutdown")
    su.shutdown(db, settings, P(), reason="operator emergency stop (test)")  # any tenant principal may stop
    assert audit_events(admin_engine, "staging_eval.shutdown") == before + 1
    r = oreq()
    out = gw.execute(P(), P().scope, r)
    assert (out.reason, out.error.kind) == ("STAGING_SHUTDOWN", ErrorKind.PROVIDER_DISABLED)
    assert fake.calls == 0 and records(admin_engine, r.idempotency_key) == []
    readiness = gw.staging_readiness(T1, "openai", ["test-model"])
    assert "STAGING_SHUTDOWN" in {x["code"] for x in readiness}
    # mock traffic is not affected by the staging shutdown
    assert gw.execute(P(), P().scope, oreq(provider_id="mock", model_id=None, run_id=None)).reason == "SUCCEEDED"
    with pytest.raises(su.StagingUsageError):  # a non-human / non-authorizer cannot resume
        su.resume(db, settings, P(), reason="try")
    assert audit_events(admin_engine, "staging_eval.resume_denied") >= 1
    assert gw.execute(P(), P().scope, oreq()).reason == "STAGING_SHUTDOWN"


def test_shutdown_mid_retry_stops_without_another_call(db, settings, admin_engine, limits, staging_auth, resume_after):
    limits()
    fake = FakeReal(script=[ProviderError(ErrorKind.CONNECT_TIMEOUT, "connect timeout")])
    gw, ft = gateway(db, settings, fake)
    ft.on_sleep = lambda: su.shutdown(db, settings, P(), reason="stop during backoff (test)")
    r = oreq()
    out = gw.execute(P(), P().scope, r)
    assert out.reason == "STAGING_SHUTDOWN" and fake.calls == 1
    assert [x["kind"] for x in records(admin_engine, r.idempotency_key)] == ["RESERVED", "RELEASED"]


def test_env_shutdown_and_resume(db, settings, limits, staging_auth):
    limits()
    fake = FakeReal()
    gw, _ = gateway(db, settings, fake, environ={**ENV_ON, su.SHUTDOWN_ENV: "1"})
    assert gw.execute(P(), P().scope, oreq()).reason == "STAGING_SHUTDOWN" and fake.calls == 0
    gw.environ = ENV_ON
    su.shutdown(db, settings, P(), reason="stop (test)")
    su.resume(db, settings, P(**OWNER), reason="resume after review (test)")
    assert gw.execute(P(), P().scope, oreq()).reason == "SUCCEEDED" and fake.calls == 1


# ---- readiness + W29 read model ---------------------------------------------------------------------------------
def test_readiness_lists_every_missing_item(db, settings, admin_engine, limits):
    gw, _ = gateway(db, settings, FakeReal(), environ={"BN_ENV": "dev"})
    gw.gateway_settings = gp.GatewaySettings()
    codes = [x["code"] for x in gw.staging_readiness(T1, "openai", ["test-model"])]
    assert codes == ["REAL_EXECUTION_DISABLED", "PROVIDER_NOT_APPROVED", "BILLING_APPROVAL_MISSING",
                     "HUMAN_AUTHORIZATION_MISSING"]
    limits(daily_max_microcredits=None)
    assert "STAGED_LIMITS_MISSING" in [x["code"] for x in gw.staging_readiness(T1, "openai", ["test-model"])]


def test_w29_context_reads_staging_usage_as_non_billable(db, settings, limits, staging_auth):
    from types import SimpleNamespace

    from brain_nexus.agents.central_brain import usage_pipeline

    limits()
    gw, _ = gateway(db, settings, FakeReal())
    r = oreq()
    assert gw.execute(P(), P().scope, r).reason == "SUCCEEDED"
    um = SimpleNamespace(trigger="manual", period_start="2000-01-01T00:00:00Z", period_end="2999-01-01T00:00:00Z",
                         trace_execution_id=None, trace_task_id=None, trace_asset_sha256=None, tenant_wide=False,
                         allocation_basis=[], basis_from="supplied", basis_measured_at=None)
    items = usage_pipeline.usage_context(SimpleNamespace(db=db), P(), SimpleNamespace(brand_id=B1, usage_metering=um))
    st = next(i for i in items if i.key == "staging_usage").value
    assert (st["billing_scope"], st["commercial_billing"], st["purpose"]) == ("NON_BILLABLE", "OFF", su.PURPOSE)
    mine = next(i for i in st["items"] if i["request_key"] == r.idempotency_key)
    assert mine["cost_microcredits"] == 20 and mine["state"] == "SETTLED"
    # staging rows never appear among the metered (priced/billed) usage lines
    lines = next(i for i in items if i.key == "usage_lines").value
    assert all(ln.get("request_id") != r.idempotency_key for ln in lines)
