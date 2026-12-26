"""Home lane A: deterministic OpenAI error classification (fake transport) + pre-call cost bound vs settlement."""

from __future__ import annotations

import random

import httpx2
import pytest

from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors.adapters import openai_errors as oe
from brain_nexus.connectors.provider_types import (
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
from brain_nexus.connectors.usage_cost_b8a import actual_cost
from brain_nexus.tests.test_openai_adapter import (  # noqa: F401 - fixtures: fake key + forbidden default factory
    _no_default_factory,
    make,
    rec,
    req,
    run,
)


# ---- decision table ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("status,code,kind,charge,disp", [
    (400, None, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, "NO_RETRY"),
    (400, "image_content_policy_violation", ErrorKind.CONTENT_POLICY, ChargeStatus.NONE, "NO_RETRY"),
    (401, "invalid_api_key", ErrorKind.AUTHENTICATION, ChargeStatus.NONE, "NO_RETRY"),
    (403, None, ErrorKind.AUTHENTICATION, ChargeStatus.NONE, "NO_RETRY"),
    (404, "model_not_found", ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, "NO_RETRY"),
    (408, None, ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE, "UNCERTAIN"),
    (409, None, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, "NO_RETRY"),
    (413, None, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, "NO_RETRY"),
    (422, None, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, "NO_RETRY"),
    (429, "rate_limit_exceeded", ErrorKind.RATE_LIMITED, ChargeStatus.NONE, "RETRY"),
    (429, "insufficient_quota", ErrorKind.QUOTA_EXHAUSTED, ChargeStatus.NONE, "NO_RETRY"),
    (429, "project_spend_limit_exceeded", ErrorKind.QUOTA_EXHAUSTED, ChargeStatus.NONE, "NO_RETRY"),
    (500, None, ErrorKind.SERVER_ERROR, ChargeStatus.NONE, "RETRY"),
    (502, None, ErrorKind.SERVER_ERROR, ChargeStatus.NONE, "RETRY"),
    (503, "server_is_overloaded", ErrorKind.SERVER_ERROR, ChargeStatus.NONE, "RETRY"),
    (504, None, ErrorKind.SERVER_ERROR, ChargeStatus.POSSIBLE, "UNCERTAIN"),
    (599, None, ErrorKind.SERVER_ERROR, ChargeStatus.NONE, "RETRY"),
    (418, None, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE, "NO_RETRY"),
])
def test_status_table(status, code, kind, charge, disp):
    d = oe.classify_http_status(status, code=code)
    assert (d.kind, d.charge, d.disposition, d.http_status) == (kind, charge, disp, status)
    err = d.to_error("req_1")
    assert oe.disposition_of(err) == disp
    assert err.retryable is (disp == "RETRY")


@pytest.mark.parametrize("bad", [0, 99, 600, True, "500", None])
def test_invalid_status_is_uncertain(bad):
    assert oe.classify_http_status(bad).disposition == "UNCERTAIN"


def test_payload_text_never_reaches_the_message():
    d = oe.classify_http_status(400, code="sk-" + "x" * 30 + " leaked text", etype="<script>")
    assert "leaked" not in d.message and "script" not in d.message


@pytest.mark.parametrize("failure,disp", [
    ("connect_timeout", "RETRY"), ("pool_timeout", "RETRY"), ("connect_error", "RETRY"),
    ("read_timeout", "UNCERTAIN"), ("write_timeout", "UNCERTAIN"), ("connection_reset_after_send", "UNCERTAIN"),
    ("remote_protocol_error", "UNCERTAIN"), ("something_else", "UNCERTAIN"),
])
def test_transport_table(failure, disp):
    d = oe.classify_transport(failure)
    assert d.disposition == disp
    assert (d.charge is ChargeStatus.NONE) is (disp == "RETRY")


@pytest.mark.parametrize("headers,expected", [
    ({"retry-after-ms": "250", "retry-after": "9"}, 0.25), ({"Retry-After": "3"}, 3.0), ({"retry-after": "-5"}, 0.0),
    ({"retry-after": "inf"}, 3600.0), ({"retry-after": "nan"}, None), ({}, None), (None, None),
    ({"retry-after": "Wed, 21 Oct 2015 07:28:00 GMT"}, 0.0),
])
def test_retry_after_parsing(headers, expected):
    assert oe.parse_retry_after(headers) == expected


def test_retry_after_http_date_in_the_future():
    assert oe.parse_retry_after({"retry-after": "Wed, 21 Oct 2015 07:28:10 GMT"}, now=1445412480.0) == 10.0


# ---- fake transport through the real SDK client (no network) ------------------------------------------------------
@pytest.mark.parametrize("status,kind,charge", [
    (408, ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE),
    (409, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE),
    (413, ErrorKind.INVALID_REQUEST, ChargeStatus.NONE),
    (502, ErrorKind.SERVER_ERROR, ChargeStatus.NONE),
])
def test_sdk_status_errors_via_fake_transport(rec, status, kind, charge):
    a = make(rec)
    rec.reply(status, {"error": {"message": "provider says sk-" + "y" * 20, "type": "x", "code": None}},
              {"x-request-id": "req_fake"})
    with pytest.raises(ProviderError) as e:
        run(a, req())
    assert e.value.kind is kind and e.value.charge is charge and len(rec.requests) == 1
    assert "provider says" not in str(e.value)


@pytest.mark.parametrize("exc,kind,charge", [
    (httpx2.ReadError, ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE),        # connection reset after send
    (httpx2.WriteError, ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE),
    (httpx2.WriteTimeout, ErrorKind.READ_TIMEOUT, ChargeStatus.POSSIBLE),
    (httpx2.ConnectError, ErrorKind.CONNECT_TIMEOUT, ChargeStatus.NONE),      # refused/reset before send
])
def test_sdk_transport_failures_via_fake_transport(rec, exc, kind, charge):
    a = make(rec)
    rec.fail(exc)
    with pytest.raises(ProviderError) as e:
        run(a, req())
    assert e.value.kind is kind and e.value.charge is charge and len(rec.requests) == 1
    assert e.value.retryable is (charge is ChargeStatus.NONE)


def test_503_with_retry_after_via_fake_transport(rec):
    a = make(rec)
    rec.reply(503, {"error": {"message": "m", "type": "server_error", "code": "server_is_overloaded"}},
              {"retry-after": "4"})
    with pytest.raises(ProviderError) as e:
        run(a, req())
    assert e.value.retryable and e.value.retry_after_s == 4.0


# ---- bounded backoff honouring Retry-After ------------------------------------------------------------------------
def test_backoff_never_retries_before_retry_after():
    s = gp.GatewaySettings(backoff_base_s=1.0, backoff_max_s=8.0, retry_after_cap_s=30.0)
    for attempt in range(1, 6):
        for ra in (0.5, 3.0, 29.9, 30.0):
            for r in (0.0, 0.5, 1.0):
                d = gp.backoff_delay(attempt, s, r, ra)
                assert ra <= d <= max(ra, 8.0)
    assert gp.backoff_delay(1, s, 0.3, 30.01) == float("inf")
    assert gp.retry_after_exceeds_cap(31, s) and not gp.retry_after_exceeds_cap(None, s)


# ---- pre-call bound vs settlement -----------------------------------------------------------------------------------
RATE = RateSnapshot(provider_id="openai", model_id="m", version="t", unit="1k_tokens", input_microcredits_per_unit=100,
                    cached_input_microcredits_per_unit=10, cache_write_microcredits_per_unit=125,
                    output_microcredits_per_unit=500, source="OWNER_VERIFIED")
SPEECH_RATE = RateSnapshot(provider_id="openai", model_id="m", version="t", unit="1k_tokens",
                           input_microcredits_per_unit=600, cached_input_microcredits_per_unit=60,
                           output_microcredits_per_unit=2400, audio_output_microcredits_per_unit=20000,
                           source="OWNER_VERIFIED")


def _text_req(chars: int, out: int) -> ProviderRequest:
    return ProviderRequest(idempotency_key="idem-cost-0001", correlation_id="c", tenant_id="t", brand_id="b",
                           provider_id="openai", model_id="m", operation=Operation.TEXT, max_output_units=out,
                           messages=(Message(role="user", trusted=True, parts=(ContentPart(kind="text", text="a" * chars),)),))


def test_bound_dominates_every_usage_split_with_cache_writes_and_rounding():
    rnd = random.Random(20261221)
    for _ in range(400):
        chars, out = rnd.randint(1, 9000), rnd.randint(1, 6000)
        r = _text_req(chars, out)
        bound = gp.estimate_cost(r, RATE)
        assert bound is not None
        tin = chars + gp.MESSAGE_FRAMING_UNITS  # the byte bound the provider can never exceed
        used_in = rnd.randint(0, tin)
        cached = rnd.randint(0, used_in)
        writes = rnd.randint(0, used_in - cached)
        used_out = rnd.randint(0, out)
        reasoning = rnd.randint(0, used_out)
        u = Usage(input_units=used_in, output_units=used_out, cached_input_units=cached, cache_write_units=writes,
                  reasoning_units=reasoning)
        settled = actual_cost(u, RATE)
        assert settled is not None and settled <= bound, (chars, out, u, settled, bound)


def test_old_bound_could_be_exceeded_by_cache_writes():
    # worst split the previous bound missed: all input as cache writes (125 > 100) across rounding buckets
    r = _text_req(1984, 1000)  # 1984 + 16 framing = 2000 bytes -> previously 2 * 100 + 1 * 500 = 700
    u = Usage(input_units=2000, output_units=1000, cached_input_units=1, cache_write_units=1998)
    settled = actual_cost(u, RATE)
    assert settled == 1 * 100 + 1 * 10 + 2 * 125 + 1 * 500 == 860
    assert settled > 2 * 100 + 1 * 500  # the old bound
    assert gp.estimate_cost(r, RATE) == (2 + 2) * 125 + 1 * 500 >= settled


def test_speech_bound_dominates_text_audio_split():
    r = ProviderRequest(idempotency_key="idem-cost-0002", correlation_id="c", tenant_id="t", brand_id="b",
                        provider_id="openai", model_id="m", operation=Operation.SPEECH, input_texts=("x" * 1000,),
                        max_output_units=4096)
    bound = gp.estimate_cost(r, SPEECH_RATE)
    u = Usage(input_units=1272, output_units=4096, cached_input_units=1, audio_output_units=4095)
    assert actual_cost(u, SPEECH_RATE) <= bound


def test_repair_attempts_multiply_the_reserved_bound():
    from brain_nexus.connectors.structured_output import attempts_bound

    r = _text_req(100, 200)
    one = gp.estimate_cost(r, RATE)
    assert attempts_bound(r, RATE, max_repairs=2) == 3 * one
    assert attempts_bound(r, None, max_repairs=1) is None
