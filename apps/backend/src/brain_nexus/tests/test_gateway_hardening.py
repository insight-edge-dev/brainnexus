"""Provider gateway hardening, DB-free (batch 5 lane A): policy, backoff, circuit breaker, concurrency, mock adapter,
validation, redaction, real-mode switch, local settings and health endpoint authorization. No network, no sleep."""

from __future__ import annotations

import json
import os
import secrets

import pytest

from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors.circuit_breaker import CLOSED, HALF_OPEN, OPEN, CircuitBreaker, ConcurrencyLimiter
from brain_nexus.connectors.mock_adapter import MockAdapter, mock_model_for, synthetic_rates
from brain_nexus.connectors.provider_types import (
    CancelToken,
    ChargeStatus,
    ContentPart,
    ErrorKind,
    Message,
    Operation,
    ProviderError,
    ProviderRequest,
    RateSnapshot,
    Usage,
)

FAKE_KEY = "sk-" + "Ab1" * 10  # API-key-shaped, not a real key


def req(op=Operation.TEXT, **kw) -> ProviderRequest:
    base = dict(idempotency_key="idem-000001", correlation_id="corr-1", tenant_id="t", brand_id=None,
                provider_id="mock", operation=op, model_id=mock_model_for(op), max_output_units=50)
    if op in (Operation.EMBEDDING, Operation.SPEECH):
        base["input_texts"] = ("hello world",)
    else:
        base["messages"] = (Message(role="user", parts=(ContentPart(kind="text", text="hello world"),),
                                    trusted=False),)
    if op is Operation.STRUCTURED:
        base.update(json_schema={"type": "object", "properties": {"title": {"type": "string", "maxLength": 40},
                                                                  "n": {"type": "integer", "minimum": 1}},
                                 "required": ["title", "n"], "additionalProperties": False},
                    schema_name="caption")
    base.update(kw)
    return ProviderRequest(**base)


# ---- backoff / retry classification ------------------------------------------------------------------------------
def test_backoff_full_jitter_is_bounded_and_honours_capped_retry_after():
    s = gp.GatewaySettings(backoff_base_s=1.0, backoff_max_s=8.0, retry_after_cap_s=30.0)
    assert gp.backoff_delay(1, s, 0.5) == 0.5
    assert gp.backoff_delay(3, s, 1.0) == 4.0
    assert gp.backoff_delay(10, s, 1.0) == 8.0  # capped
    assert gp.backoff_delay(1, s, 0.0, retry_after_s=7) == 7.0
    # home lane A (2026-12-21): a Retry-After above the cap is never shortened (that retried too early): inf = stop
    assert gp.backoff_delay(1, s, 0.0, retry_after_s=999) == float("inf")
    assert gp.backoff_delay(1, s, 0.0, retry_after_s=30) == 30.0


@pytest.mark.parametrize("kind,charge,retryable", [
    (ErrorKind.CONNECT_TIMEOUT, ChargeStatus.NONE, True),
    (ErrorKind.RATE_LIMITED, ChargeStatus.NONE, True),
    (ErrorKind.SERVER_ERROR, ChargeStatus.NONE, True),
    (ErrorKind.SERVER_ERROR, ChargeStatus.POSSIBLE, False),
    (ErrorKind.READ_TIMEOUT, ChargeStatus.NONE, False),
    (ErrorKind.QUOTA_EXHAUSTED, ChargeStatus.NONE, False),
    (ErrorKind.AUTHENTICATION, ChargeStatus.NONE, False),
    (ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, False),
    (ErrorKind.CONTENT_POLICY, ChargeStatus.NONE, False),
])
def test_retry_classification(kind, charge, retryable):
    assert ProviderError(kind, "x", charge=charge).retryable is retryable


def test_settings_bounds():
    with pytest.raises(ValueError):
        gp.GatewaySettings(max_attempts=11)
    assert gp.GatewaySettings().max_attempts == 3


# ---- circuit breaker / concurrency -------------------------------------------------------------------------------
class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_circuit_opens_cools_down_and_half_open_admits_one_probe():
    c = Clock()
    b = CircuitBreaker(failure_threshold=2, cooldown_s=10, clock=c)
    b.record_failure(ErrorKind.INVALID_REQUEST)  # caller errors never count
    b.record_failure(ErrorKind.QUOTA_EXHAUSTED)
    assert b.state == CLOSED
    b.record_failure(ErrorKind.SERVER_ERROR)
    b.record_failure(ErrorKind.CONNECT_TIMEOUT)
    assert b.state == OPEN and not b.allow()
    c.t = 10
    assert b.state == HALF_OPEN
    assert b.allow() and not b.allow()  # exactly one probe
    b.record_failure(ErrorKind.RATE_LIMITED)
    assert b.state == OPEN
    c.t = 25
    assert b.allow()
    b.record_success()
    assert b.state == CLOSED and b.allow() and b.allow()


def test_concurrency_limiter_refuses_over_limit():
    lim = ConcurrencyLimiter(2)
    assert lim.try_acquire() and lim.try_acquire() and not lim.try_acquire()
    lim.release()
    assert lim.try_acquire() and lim.in_use == 2


# ---- cost --------------------------------------------------------------------------------------------------------
def test_cost_estimate_and_actual_fail_closed_when_unknown():
    rate = synthetic_rates()[("mock", "mock-text")]
    r = req()
    assert gp.estimate_cost(r, rate) == (6 + 16) + 50
    assert gp.estimate_cost(r, None) is None
    pending = RateSnapshot(provider_id="openai", model_id="m", version="v", unit="token",
                           input_microcredits_per_unit=None, output_microcredits_per_unit=None, source="PENDING_OWNER")
    assert gp.estimate_cost(r, pending) is None
    assert not gp.rate_admissible(pending, real=True)
    assert not gp.rate_admissible(rate, real=True)  # a synthetic rate never authorizes real spend
    assert gp.rate_admissible(rate, real=False)
    assert gp.actual_cost(Usage(input_units=3, output_units=4), rate) == 7
    assert gp.actual_cost(Usage(input_units=None, output_units=4), rate) is None  # unknown is not zero
    img = synthetic_rates()[("mock", "mock-image")]
    assert gp.estimate_cost(req(Operation.IMAGE, options={"n": 2}), img) == 2
    assert gp.estimate_cost(req(Operation.TEXT), img) is None  # unit/operation mismatch => unknown


# ---- validation --------------------------------------------------------------------------------------------------
def test_request_validation():
    assert gp.request_problem(req()) is None
    assert gp.request_problem(req(Operation.STRUCTURED, json_schema=None))[0] == "REQUEST_INVALID"
    bad_schema = {"type": "object", "patternProperties": {}}
    assert "unsupported" in gp.request_problem(req(Operation.STRUCTURED, json_schema=bad_schema))[1]
    assert gp.request_problem(req(), frozenset({Operation.EMBEDDING}))[0] == "UNSUPPORTED_OPERATION"
    untrusted_system = (Message(role="system", parts=(ContentPart(kind="text", text="x"),), trusted=False),)
    assert gp.request_problem(req(messages=untrusted_system))[0] == "REQUEST_INVALID"


@pytest.mark.parametrize("op", list(Operation))
def test_mock_adapter_answers_every_operation_validly_and_deterministically(op):
    a = MockAdapter()
    r = req(op)
    r1 = a.execute(r, timeout_s=1, cancel=CancelToken())
    r2 = a.execute(r, timeout_s=1, cancel=CancelToken())
    assert r1 == r2 and r1.synthetic is True
    assert gp.response_problem(r, r1, synthetic=True) is None
    assert gp.response_problem(r, r1, synthetic=False) is not None  # flag mismatch caught


def test_response_validation_rejects_bad_outputs():
    a = MockAdapter()
    r = req(Operation.STRUCTURED)
    good = a.answer(r)
    assert gp.response_problem(r, good.model_copy(update={"output_json": {"title": 5}}), synthetic=True)
    assert gp.response_problem(r, good.model_copy(update={"output_json": {"title": "a", "n": 1, "x": 1}}),
                               synthetic=True)
    e = req(Operation.EMBEDDING, input_texts=("a", "b"))
    emb = a.answer(e)
    assert gp.response_problem(e, emb.model_copy(update={"embeddings": emb.embeddings[:1]}), synthetic=True)
    t = req()
    assert gp.response_problem(t, a.answer(t).model_copy(update={"output_text": "  "}), synthetic=True)
    assert gp.response_problem(t, a.answer(t).model_copy(update={"idempotency_key": "other-key"}), synthetic=True)


def test_mock_script_injects_faults_and_cancellation():
    a = MockAdapter(script=[ProviderError(ErrorKind.RATE_LIMITED, "slow down", retry_after_s=2)])
    with pytest.raises(ProviderError) as ei:
        a.execute(req(), timeout_s=1, cancel=CancelToken())
    assert ei.value.kind is ErrorKind.RATE_LIMITED and ei.value.retry_after_s == 2
    tok = CancelToken()
    tok.cancel()
    with pytest.raises(ProviderError) as ei:
        a.execute(req(), timeout_s=1, cancel=tok)
    assert ei.value.kind is ErrorKind.CANCELLED and ei.value.charge is ChargeStatus.NONE


# ---- redaction / switches / config -------------------------------------------------------------------------------
def test_safe_text_redacts_api_key_shaped_values_and_bounds_length():
    out = gp.safe_text(f"401 invalid api key {FAKE_KEY} Authorization: Bearer {FAKE_KEY}")
    assert FAKE_KEY not in out and "[REDACTED]" in out
    assert len(gp.safe_text("x" * 5000)) == gp.MAX_MESSAGE_CHARS


@pytest.mark.parametrize("env,enabled", [
    ({}, False),
    ({"BN_PROVIDER_REAL_ENABLED": "true", "BN_ENV": "dev"}, False),
    ({"BN_PROVIDER_REAL_ENABLED": "1", "BN_ENV": "test"}, False),  # tests never enable real
    ({"BN_PROVIDER_REAL_ENABLED": "1", "BN_ENV": "dev"}, True),
])
def test_real_execution_switch_is_off_by_default(env, enabled):
    assert gp.real_execution_enabled(env) is enabled


def test_process_environment_never_enables_real_in_tests():
    assert os.environ.get("BN_ENV") == "test" or os.environ.get("BN_PROVIDER_REAL_ENABLED") != "1"
    assert gp.real_execution_enabled() is False


def test_local_settings_file_loads_overrides_and_refuses_secret_values(tmp_path):
    assert gp.load_gateway_settings(environ={"BN_ENV": "test"}).registry_decision_overrides == {}
    assert gp.load_gateway_settings(tmp_path / "missing.json").source == "DEFAULTS"
    f = tmp_path / "provider_gateway.json"
    f.write_text(json.dumps({"max_attempts": 2, "timeouts": {"openai": {"connect_timeout_s": 3,
                                                                        "request_timeout_s": 40}},
                             "credential_refs": {"openai": {"env_var": "OPENAI_API_KEY"}},
                             "registry_decision_overrides": {"openai": "APPROVED"}}), encoding="utf-8")
    s = gp.load_gateway_settings(f)
    assert s.source == "LOCAL_FILE" and s.max_attempts == 2 and s.timeouts_for("openai").connect_timeout_s == 3
    assert s.registry_decision_overrides == {"openai": "APPROVED"} and s.credential_refs["openai"].env_var
    f.write_text(json.dumps({"credential_refs": {"openai": {"vault_ref": FAKE_KEY}}}), encoding="utf-8")
    with pytest.raises(ValueError, match="secret-like"):
        gp.load_gateway_settings(f)
    f.write_text(json.dumps({"registry_decision_overrides": {"openai": "YES"}}), encoding="utf-8")
    with pytest.raises(ValueError):
        gp.load_gateway_settings(f)


def test_default_gateway_settings_hold_no_override():
    assert gp.GatewaySettings().registry_decision_overrides == {}
    assert gp.GatewaySettings().credential_refs == {}


# ---- health endpoint authorization (no DB opened for 401/403) ----------------------------------------------------
@pytest.fixture
def api(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("BN_PROTO_AUDIT_HMAC_KEY", os.environ.get("BN_PROTO_AUDIT_HMAC_KEY") or secrets.token_hex(32))
    monkeypatch.setenv("BN_PROTO_APP_PASSWORD", os.environ.get("BN_PROTO_APP_PASSWORD") or "db-free-test-only")
    from brain_nexus.app import create_app
    from brain_nexus.config.settings import load_settings
    from brain_nexus.core.authz import DevTokenAuthenticator

    ops, cli = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    table = {ops: {"actor_id": "actor-pr-ops", "roles": ["brand_editor"], "tenant_id": "tenant-a",
                   "brand_id": "brand-a1"},
             cli: {"actor_id": "actor-pr-client", "roles": ["client_viewer"], "tenant_id": "tenant-a",
                   "brand_id": "brand-a1"}}
    app = create_app(settings=load_settings(), authn=DevTokenAuthenticator(table))
    return TestClient(app), {"Authorization": f"Bearer {ops}"}, {"Authorization": f"Bearer {cli}"}


def test_providers_endpoint_refuses_anonymous_and_client_principals(api):
    client, _ops, cli = api
    assert client.get("/sandbox/v1/providers").status_code == 401
    assert client.get("/sandbox/v1/providers", headers=cli).status_code == 403
    assert client.post("/sandbox/v1/providers", headers=cli).status_code == 405
