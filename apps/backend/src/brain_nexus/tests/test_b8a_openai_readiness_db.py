"""Batch 8 lane A, DB-backed (disposable test DB; in-process fake adapter, no SDK, no socket):

* the gateway settles provider-reported usage with the unit-aware cached-input / reasoning cost, the staging usage
  ledger records the variance against the reservation, and the evaluation report carries the detail;
* ``kill_switch_status`` and the consolidated readiness read the real DB gates (read-only).
"""

from __future__ import annotations

import socket

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.intelligence.evaluation import evaluate_tasks
from brain_nexus.connectors import staging_eval as se
from brain_nexus.connectors.provider_types import ProviderResponse, RateSnapshot, Usage
from brain_nexus.tests.conftest import T1, principal
from brain_nexus.tests.test_b7a_staging_eval_db import (
    CLAIMS_ANSWER,
    EVAL_ENV,
    KEY_ENV,
    OPERATOR,
    REG,
    FakeStructured,
    real_config,
    real_gateway,
)
from brain_nexus.tests.test_staging_usage_db import limits, records, staging_auth  # noqa: F401 - fixtures

RATE_1K = RateSnapshot(provider_id="openai", model_id="test-model", version="t-1k", unit="1k_tokens",
                       input_microcredits_per_unit=1000, cached_input_microcredits_per_unit=100,
                       output_microcredits_per_unit=2000, source="OWNER_VERIFIED")


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    real_connect = socket.socket.connect

    def guarded(self, address, *a, **k):
        if isinstance(address, tuple) and address[0] in ("127.0.0.1", "localhost", "::1"):
            return real_connect(self, address, *a, **k)  # the disposable test Postgres only
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", guarded)


class CachedFake(FakeStructured):
    def execute(self, request, *, timeout_s, cancel):
        r = super().execute(request, timeout_s=timeout_s, cancel=cancel)
        return r.model_copy(update={"usage": Usage(input_units=3000, output_units=1200, cached_input_units=2000,
                                                   reasoning_units=1000)})


def test_settle_uses_cached_and_reasoning_aware_cost(db, settings, admin_engine, limits, staging_auth):  # noqa: F811
    limits()
    fake = CachedFake([CLAIMS_ANSWER])
    gw = real_gateway(db, settings, fake)
    gw.rates[("openai", "test-model")] = RATE_1K
    data = real_config()
    data["rates"] = [RATE_1K.model_dump()]
    rep = evaluate_tasks(gw, principal(**OPERATOR), mode="real", task_kinds=["brain_financial_claims"],
                         max_microcredits=150_000, data=data, environ=EVAL_ENV, registry=REG)
    assert rep.status == "COMPLETED", (rep.gate_refusals, rep.items)
    item = rep.items[0]
    expected = 1 * 1000 + 2 * 100 + 2 * 2000  # fresh 1000 in, 2000 cached in, 1200 out (incl. 1000 reasoning)
    assert (item.cost_microcredits, item.cost_status) == (expected, "KNOWN")
    assert (item.cached_input_units, item.reasoning_units) == (2000, 1000)
    recs = records(admin_engine, fake.requests[0].idempotency_key)
    assert [r["kind"] for r in recs] == ["RESERVED", "SETTLED"]
    assert recs[1]["cost_microcredits"] == expected
    assert recs[1]["variance_microcredits"] == expected - recs[0]["estimate_microcredits"]
    with admin_engine.connect() as c:
        pr = c.execute(text("SELECT cost_microcredits, state FROM provider_requests WHERE idempotency_key=:k"),
                       {"k": fake.requests[0].idempotency_key}).one()
    assert tuple(pr) == (expected, "SUCCEEDED")


def test_consolidated_readiness_reads_db_gates(db, settings, limits, staging_auth):  # noqa: F811
    gw = real_gateway(db, settings, FakeStructured([]))
    assert gw.kill_switch_status(T1, "openai") == {"kill_switch": None, "staging_shutdown": None}
    data = real_config()
    data["routes"] = [{"provider_id": "openai", "operation": op, "complexity": "simple", "model_id": "test-model",
                       "verified_at": "2026-12-20", "source": "OWNER_VERIFIED"} for op in ("text", "structured")]
    env = {**EVAL_ENV, KEY_ENV: "test-not-a-key-b8a"}
    before = se.consolidated_readiness(data, None, tenant=T1, environ=env, gateway=gw)
    codes = {m["code"] for m in before["missing"]}
    assert "NO_APPROVED_SPEND_CAP" in codes and "BILLING_APPROVAL_MISSING" in codes and not before["ready"]
    limits()
    after = se.consolidated_readiness(data, None, tenant=T1, environ=env, gateway=gw)
    assert after["ready"] is True, after["missing"]
    assert "test-not-a-key-b8a" not in str(after)
