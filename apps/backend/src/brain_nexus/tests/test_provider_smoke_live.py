"""``scripts/provider_smoke.py --live`` refusal matrix (batch 6 lane A). DB-free; zero network.

Each missing pre-condition of a first real OpenAI call must refuse with a structured code and ``network_calls: 0``:
real flag, named-human authorization, independent billing approval, approved staging cap > 0, routed model with a
known (OWNER_VERIFIED) price, adapter enabled, shutdown. ``socket.socket.connect`` raises for the whole module and
the gateway is a double whose ``execute`` fails the test if reached while anything is missing.
"""

from __future__ import annotations

import importlib.util
import json
import socket
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[3]
KEY_ENV = "BN_TEST_SMOKE_KEY"  # never OPENAI_API_KEY in tests
FAKE_KEY = "test-not-a-key-live"
LIVE = ["--live", "--confirm-spend", "--max-microcredits", "999999", "--actor", "op-human-1"]


@pytest.fixture
def smoke(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("provider_smoke_b6", BACKEND / "scripts" / "provider_smoke.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def no_socket(*a, **k):
        raise AssertionError("socket opened")

    monkeypatch.setattr(socket.socket, "connect", no_socket)
    for v in ("BN_PROVIDER_REAL_ENABLED", "BN_PROVIDER_CONFIG", "BN_STAGING_EVAL_SHUTDOWN"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("BN_ENV", "dev")
    monkeypatch.setenv("BN_PROVIDER_REAL_ENABLED", "1")
    monkeypatch.setenv(KEY_ENV, FAKE_KEY)
    monkeypatch.setenv("BN_STAGING_EVAL_DIR", str(tmp_path / "reports"))  # Batch 8 lane A: live runs save a report
    return mod


def config(tmp_path, *, rate_source="OWNER_VERIFIED", model="m-small", enabled=True):
    def route(op):
        return {"provider_id": "openai", "operation": op, "complexity": "simple", "model_id": model,
                "verified_at": "2026-12-19" if model else None,
                "source": "OWNER_VERIFIED" if model else "PENDING_OWNER"}

    data = {"schema_version": 1, "providers": {"openai": {"enabled": enabled, "api_key_env": KEY_ENV}},
            "routes": [route("text"), route("structured")],
            "rates": [{"provider_id": "openai", "model_id": model or None, "version": "test-v1", "unit": "token",
                       "input_microcredits_per_unit": 2, "output_microcredits_per_unit": 8, "source": rate_source}]}
    p = tmp_path / "providers.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


class Gw:
    """Gateway double: configurable cap + readiness; counts executes (must stay 0 unless all gates pass)."""

    def __init__(self, cap=5_000_000, missing=(), has_readiness=True):
        self.cap = cap
        self.missing = list(missing)
        self.executed = []
        self.factories = {}
        self.route_resolver = None
        self.rates = {}
        if has_readiness:
            self.staging_readiness = lambda tenant, provider, models: [dict(m) for m in self.missing]

    def approved_cap(self, tenant, provider):
        return self.cap

    def register_adapter_factory(self, provider_id, factory, **_):
        self.factories[provider_id] = factory  # never invoked by this double

    def execute(self, principal, scope, request):
        if self.cap <= 0 or self.missing:
            raise AssertionError("execute reached with a missing gate")
        from types import SimpleNamespace

        from brain_nexus.connectors.provider_types import ProviderResponse, Usage
        from brain_nexus.core.contracts import Decision

        self.executed.append(request)
        resp = ProviderResponse(idempotency_key=request.idempotency_key, provider_id="openai",
                                model_id=request.model_id, operation=request.operation, output_text="ok",
                                usage=Usage(input_units=3, output_units=1, cost_microcredits=14, cost_status="KNOWN"),
                                provider_request_ref="req-fake", synthetic=False)
        return SimpleNamespace(decision=Decision.ALLOW, reason="SUCCEEDED", response=resp, error=None)


def run(smoke, tmp_path, capsys, argv, gw):
    rc = smoke.main(argv + ["--env-file", str(tmp_path / "absent.env")], gateway_factory=lambda t, a: (gw, None, None))
    text = capsys.readouterr().out
    assert FAKE_KEY not in text
    return rc, [json.loads(ln) for ln in text.splitlines() if ln.strip()]


def assert_refused(rc, out, smoke, code):
    last = out[-1]
    assert rc == smoke.EXIT_REFUSED and last["event"] == "refused" and last["network_calls"] == 0
    assert code in last["codes"], last
    assert len(last["codes"]) == len(last["reasons"])


@pytest.mark.parametrize("code,detail", [
    ("HUMAN_AUTHORIZATION_MISSING", "no active named-human staging_evaluation authorization record"),
    ("BILLING_APPROVAL_NOT_INDEPENDENT", "billing approver must differ from the authorizer and requester"),
    ("STAGED_LIMITS_MISSING", "approved limit lacks staged limits"),
    ("MODEL_NOT_ALLOWLISTED", "model m-small is not in the authorization allow-list"),
    ("STAGING_SHUTDOWN", "emergency shutdown in force (tenant)"),
    ("PROVIDER_NOT_APPROVED", "registry decision is not APPROVED"),
])
def test_each_missing_db_record_refuses_with_its_code(smoke, monkeypatch, tmp_path, capsys, code, detail):
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(config(tmp_path)))
    gw = Gw(missing=[{"code": code, "detail": detail}])
    rc, out = run(smoke, tmp_path, capsys, LIVE, gw)
    assert_refused(rc, out, smoke, code)
    assert gw.executed == [] and gw.factories == {}


def test_zero_approved_cap_refuses_and_reports_the_proposal_only(smoke, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(config(tmp_path)))
    gw = Gw(cap=0)
    rc, out = run(smoke, tmp_path, capsys, LIVE, gw)
    assert_refused(rc, out, smoke, "NO_APPROVED_SPEND_CAP")
    assert out[-1]["approved_cap_microcredits"] == 0 and out[-1]["proposed_initial_cap_usd"] == "5.00"
    assert gw.executed == []


def test_gateway_without_readiness_contract_refuses(smoke, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(config(tmp_path)))
    rc, out = run(smoke, tmp_path, capsys, LIVE, Gw(has_readiness=False))
    assert_refused(rc, out, smoke, "GATEWAY_CONTRACT_MISSING")


@pytest.mark.parametrize("setup,code", [
    ("flag_off", "REAL_EXECUTION_DISABLED"),
    ("price_pending", "ROUTE_OR_PRICE_UNKNOWN"),
    ("model_pending", "ROUTE_OR_PRICE_UNKNOWN"),
    ("adapter_disabled", "ADAPTER_DISABLED"),
    ("no_key", "CREDENTIAL_ABSENT"),
    ("no_confirm", "CONFIRM_SPEND_MISSING"),
])
def test_each_missing_local_item_refuses_before_the_gateway(smoke, monkeypatch, tmp_path, capsys, setup, code):
    kw = {"price_pending": {"rate_source": "PENDING_OWNER"}, "model_pending": {"model": None},
          "adapter_disabled": {"enabled": False}}.get(setup, {})
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(config(tmp_path, **kw)))
    if setup == "flag_off":
        monkeypatch.setenv("BN_PROVIDER_REAL_ENABLED", "0")
    if setup == "no_key":
        monkeypatch.delenv(KEY_ENV)
    argv = [a for a in LIVE if a != "--confirm-spend"] if setup == "no_confirm" else LIVE

    def never(*_a, **_k):
        raise AssertionError("gateway must not be constructed")

    rc = smoke.main(argv + ["--env-file", str(tmp_path / "absent.env")], gateway_factory=never)
    out = [json.loads(ln) for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    assert_refused(rc, out, smoke, code)


def test_all_gates_pass_runs_two_requests_through_the_gateway_only(smoke, monkeypatch, tmp_path, capsys):
    """The complete path, still with zero network: the gateway double answers; no adapter is ever built."""
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(config(tmp_path)))
    gw = Gw()
    rc, out = run(smoke, tmp_path, capsys, LIVE, gw)
    assert rc == smoke.EXIT_OK, out
    assert [r.operation.value for r in gw.executed] == ["text", "structured"]
    assert all(r.idempotency_key.startswith("smoke-") and r.max_output_units == 16 for r in gw.executed)
    results = [o for o in out if o["event"] == "result"]
    assert [o["status"] for o in results] == ["ok", "ok"] and "openai" in gw.factories
