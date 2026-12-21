"""Model routing + staging smoke script (batch 5 lane B). DB-free; zero network."""

from __future__ import annotations

import importlib.util
import json
import socket
from pathlib import Path

import pytest

from brain_nexus.connectors import model_routing as mr
from brain_nexus.connectors.adapters.openai_adapter import adapter_config_from
from brain_nexus.connectors.provider_types import (
    Complexity,
    ContentPart,
    ErrorKind,
    Message,
    Operation,
    ProviderError,
    ProviderRequest,
)

BACKEND = Path(__file__).resolve().parents[3]
TEMPLATE = BACKEND / "config" / "providers.example.json"
ENV_TEMPLATE = BACKEND / "config" / "provider.env.example"


def req(op=Operation.TEXT, complexity=Complexity.STANDARD, **kw) -> ProviderRequest:
    base = dict(idempotency_key="idem-route-0001", correlation_id="c", tenant_id="tenant-a", brand_id=None,
                provider_id="openai", operation=op, complexity=complexity,
                messages=(Message(role="user", trusted=True, parts=(ContentPart(kind="text", text="hi"),)),))
    base.update(kw)
    return ProviderRequest(**base)


def cfg(routes, rates=()):
    return {"schema_version": 1, "providers": {"openai": {"enabled": False, "api_key_env": "OPENAI_API_KEY"}},
            "routes": list(routes), "rates": list(rates)}


def route(c, model, op="text", source="OWNER_VERIFIED"):
    return {"provider_id": "openai", "operation": op, "complexity": c, "model_id": model,
            "verified_at": "2026-12-19" if model else None, "source": source if model else "PENDING_OWNER"}


def rate(model, i=2, o=8, source="OWNER_VERIFIED", unit="token"):
    return {"provider_id": "openai", "model_id": model, "version": "test-v1", "unit": unit,
            "input_microcredits_per_unit": i, "output_microcredits_per_unit": o, "source": source}


def write(tmp_path, data, name="providers.json"):
    p = tmp_path / name
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


# ---- committed templates ------------------------------------------------------------------------------------------
def test_template_has_no_model_names_or_prices():
    data = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    assert all(r["model_id"] is None and r["source"] == "PENDING_OWNER" for r in data["routes"])
    assert all(r["model_id"] is None and r["input_microcredits_per_unit"] is None
               and r["output_microcredits_per_unit"] is None for r in data["rates"])
    assert len(data["routes"]) == 18 and data["providers"]["openai"]["enabled"] is False
    assert mr.rates_from(data) == {}
    assert adapter_config_from(data).enabled is False


def test_env_template_has_names_only():
    lines = [ln for ln in ENV_TEMPLATE.read_text(encoding="utf-8").splitlines() if ln and not ln.startswith("#")]
    values = dict(ln.split("=", 1) for ln in lines)
    assert values == {"OPENAI_API_KEY": "", "BN_PROVIDER_REAL_ENABLED": "0",
                      "BN_PROVIDER_CONFIG": ".local/providers.json"}


@pytest.mark.parametrize("op", [o for o in Operation if o is not Operation.VIDEO])
def test_template_routes_refuse_pending(op):
    routes = mr.load_routes(TEMPLATE)
    with pytest.raises(ProviderError) as e:
        mr.resolve(req(op), routes)
    assert e.value.kind is ErrorKind.NOT_AUTHORIZED and "PENDING_OWNER" in e.value.message


def test_openai_template_has_no_video_route():
    # 2026-12-21 HeyGen lane: VIDEO is served only by the heygen provider; the OpenAI template must not route it.
    with pytest.raises(ProviderError) as e:
        mr.resolve(req(Operation.VIDEO), mr.load_routes(TEMPLATE))
    assert e.value.kind is ErrorKind.UNSUPPORTED


# ---- routing rule -------------------------------------------------------------------------------------------------
def test_routes_by_complexity(tmp_path):
    p = write(tmp_path, cfg([route("simple", "m-small"), route("standard", "m-mid"), route("complex", "m-big")]))
    routes = mr.load_routes(p)
    assert mr.resolve(req(complexity=Complexity.SIMPLE), routes).model_id == "m-small"
    assert mr.resolve(req(complexity=Complexity.COMPLEX), routes).model_id == "m-big"
    out = mr.resolve(req(), routes)
    assert out.model_id == "m-mid" and out.idempotency_key == "idem-route-0001"


def test_max_complexity_steps_down_never_up(tmp_path):
    routes = mr.routes_from(cfg([route("simple", "m-small"), route("standard", None), route("complex", "m-big")]))
    # pending STANDARD steps down to SIMPLE, never up to COMPLEX
    d = mr.decide(req(), routes)
    assert d.route.model_id == "m-small" and d.reason == "STEPPED_DOWN"
    assert mr.resolve(req(complexity=Complexity.COMPLEX, options={"max_complexity": "simple"}), routes).model_id == "m-small"
    with pytest.raises(ProviderError) as e:
        mr.resolve(req(options={"max_complexity": "huge"}), routes)
    assert e.value.kind is ErrorKind.INVALID_REQUEST


def test_budget_aware_skips_unknown_rates(tmp_path):
    routes = mr.routes_from(cfg([route("simple", "m-small"), route("standard", "m-mid")]))
    rates = mr.rates_from(cfg([], [rate("m-small"), rate("m-mid", i=None)]))
    assert mr.resolve(req(), routes, rates).model_id == "m-small"  # m-mid has an unknown input rate
    with pytest.raises(ProviderError) as e:
        mr.resolve(req(), routes, {})
    assert e.value.kind is ErrorKind.NOT_AUTHORIZED and "rate UNKNOWN" in e.value.message
    pending = mr.rates_from(cfg([], [rate("m-small", source="PENDING_OWNER"), rate("m-mid", source="PENDING_OWNER")]))
    with pytest.raises(ProviderError):
        mr.resolve(req(), routes, pending)


def test_no_route_is_unsupported_and_smuggled_model_refused():
    routes = mr.routes_from(cfg([route("standard", "m-mid")]))
    with pytest.raises(ProviderError) as e:
        mr.resolve(req(Operation.SPEECH, messages=(), input_texts=("x",)), routes)
    assert e.value.kind is ErrorKind.UNSUPPORTED
    with pytest.raises(ProviderError) as e:
        mr.resolve(req(model_id="something-else"), routes)
    assert e.value.kind is ErrorKind.NOT_AUTHORIZED
    assert mr.resolve(req(model_id="m-mid"), routes).model_id == "m-mid"


@pytest.mark.parametrize("data", [
    {"schema_version": 2},
    cfg([route("standard", "m-a"), route("standard", "m-b")]),            # duplicate route
    cfg([{**route("standard", "m-a"), "source": "PENDING_OWNER"}]),        # model without verification
    cfg([{**route("standard", "m-a"), "unknown": 1}]),
    cfg([], [rate("m-a"), rate("m-a")]),
])
def test_bad_config_rejected(tmp_path, data):
    p = write(tmp_path, data)
    with pytest.raises(mr.ProviderConfigError):
        mr.load_routes(p)
        mr.load_rate_snapshots(p)


def test_toml_supported(tmp_path):
    p = tmp_path / "providers.toml"
    p.write_text('schema_version = 1\n[[routes]]\nprovider_id = "openai"\noperation = "text"\n'
                 'complexity = "standard"\nmodel_id = "m-t"\nsource = "OWNER_VERIFIED"\n', encoding="utf-8")
    assert mr.resolve(req(), mr.load_routes(p)).model_id == "m-t"


def test_worst_case_cost():
    r = mr.rates_from(cfg([], [rate("m", i=2, o=8)]))[("openai", "m")]
    q = req(max_output_units=10)  # "hi" = 2 bytes
    assert mr.worst_case_microcredits(q, r) == 2 * 2 + 10 * 8
    img = Message(role="user", trusted=True, parts=(ContentPart(kind="text", text="x"),))
    assert mr.worst_case_microcredits(req(messages=(img,)), mr.RateSnapshot(**{**rate("m"), "unit": "second"})) is None
    assert mr.worst_case_microcredits(q, mr.RateSnapshot(**rate("m", i=None))) is None


# ---- staging smoke script -----------------------------------------------------------------------------------------
@pytest.fixture
def smoke(monkeypatch):
    spec = importlib.util.spec_from_file_location("provider_smoke", BACKEND / "scripts" / "provider_smoke.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def no_socket(*a, **k):
        raise AssertionError("socket opened")

    monkeypatch.setattr(socket.socket, "connect", no_socket)
    for v in ("BN_PROVIDER_REAL_ENABLED", "BN_PROVIDER_CONFIG"):
        monkeypatch.delenv(v, raising=False)
    return mod


def _lines(capsys):
    return [json.loads(ln) for ln in capsys.readouterr().out.splitlines() if ln.strip()]


def _never_gateway(*_a, **_k):
    raise AssertionError("gateway must not be constructed")


def test_smoke_dry_run_default_template_refuses_with_zero_network(smoke, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(TEMPLATE))
    rc = smoke.main(["--env-file", str(tmp_path / "absent.env")], gateway_factory=_never_gateway)
    out = _lines(capsys)
    assert rc == smoke.EXIT_REFUSED
    assert out[0]["mode"] == "dry-run" and out[0]["network_calls"] == 0 and out[0]["refusals"]
    assert out[-1]["event"] == "dry-run-complete" and out[-1]["ready_for_live"] is False


def test_smoke_dry_run_ready_config_prints_plan_not_secret(smoke, monkeypatch, tmp_path, capsys):
    data = cfg([route("simple", "m-small"), route("simple", "m-small", op="structured")], [rate("m-small")])
    data["providers"]["openai"]["api_key_env"] = "BN_TEST_SMOKE_KEY"  # never OPENAI_API_KEY in tests
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(write(tmp_path, data)))
    env = tmp_path / "provider.env"
    env.write_text("BN_TEST_SMOKE_KEY=test-not-a-key-smoke\n", encoding="utf-8")
    monkeypatch.delenv("BN_TEST_SMOKE_KEY", raising=False)
    try:
        rc = smoke.main(["--env-file", str(env)], gateway_factory=_never_gateway)
    finally:
        import os
        os.environ.pop("BN_TEST_SMOKE_KEY", None)
    text = capsys.readouterr().out
    assert "test-not-a-key-smoke" not in text
    out = [json.loads(ln) for ln in text.splitlines()]
    assert rc == smoke.EXIT_OK and out[0]["credential"] == "present"
    assert out[0]["worst_case_total_microcredits"] == (len(b"Reply with the single word: ok") * 2 + 16 * 8) + (len(b'Return {"ok": true}.') * 2 + 16 * 8)
    assert out[-1]["ready_for_live"] is True and out[-1]["network_calls"] == 0


@pytest.mark.parametrize("argv,env,reason", [
    (["--live"], {}, "BN_PROVIDER_REAL_ENABLED is not 1"),
    (["--live", "--max-microcredits", "999999", "--actor", "op"], {"BN_PROVIDER_REAL_ENABLED": "1"},
     "--confirm-spend not given"),
    (["--live", "--confirm-spend", "--actor", "op"], {"BN_PROVIDER_REAL_ENABLED": "1"}, "--max-microcredits"),
    (["--live", "--confirm-spend", "--max-microcredits", "1", "--actor", "op"], {"BN_PROVIDER_REAL_ENABLED": "1"},
     "worst-case cost exceeds"),
    (["--live", "--confirm-spend", "--max-microcredits", "999999", "--actor", "op"],
     {"BN_PROVIDER_REAL_ENABLED": "1", "BN_ENV": "test"}, "BN_ENV=test"),
])
def test_smoke_live_refuses_without_every_gate(smoke, monkeypatch, tmp_path, capsys, argv, env, reason):
    data = cfg([route("simple", "m-small"), route("simple", "m-small", op="structured")], [rate("m-small")])
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(write(tmp_path, data)))
    monkeypatch.setenv("BN_ENV", "dev")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    rc = smoke.main(argv + ["--env-file", str(tmp_path / "absent.env")], gateway_factory=_never_gateway)
    out = _lines(capsys)
    assert rc == smoke.EXIT_REFUSED and out[-1]["event"] == "refused"
    assert any(reason in r for r in out[-1]["reasons"]) and out[-1]["network_calls"] == 0


class _FakeGw:
    """Gateway double: zero approved cap (the real state); must never reach execute."""

    def __init__(self, cap=0, has_execute=True):
        self.cap = cap
        if has_execute:
            self.execute = lambda *a, **k: (_ for _ in ()).throw(AssertionError("execute must not run"))
            self.register_adapter_factory = lambda *a, **k: None

    def approved_cap(self, tenant, provider):
        return self.cap


@pytest.mark.parametrize("gw,reason", [(_FakeGw(cap=0), "approved spend limit"),
                                       (_FakeGw(has_execute=False), "lane A")])
def test_smoke_live_refuses_on_zero_cap_or_missing_gateway_contract(smoke, monkeypatch, tmp_path, capsys, gw, reason):
    data = cfg([route("simple", "m-small"), route("simple", "m-small", op="structured")], [rate("m-small")])
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(write(tmp_path, data)))
    monkeypatch.setenv("BN_ENV", "dev")
    monkeypatch.setenv("BN_PROVIDER_REAL_ENABLED", "1")
    monkeypatch.setenv("BN_TEST_SMOKE_KEY", "test-not-a-key")
    data["providers"]["openai"]["api_key_env"] = "BN_TEST_SMOKE_KEY"
    data["providers"]["openai"]["enabled"] = True  # batch 6 lane A: a disabled adapter is refused locally first
    write(tmp_path, data)
    rc = smoke.main(["--live", "--confirm-spend", "--max-microcredits", "999999", "--actor", "op",
                     "--env-file", str(tmp_path / "absent.env")], gateway_factory=lambda t, a: (gw, None, None))
    out = _lines(capsys)
    assert rc == smoke.EXIT_REFUSED and any(reason in r for r in out[-1]["reasons"])
    assert "test-not-a-key" not in json.dumps(out)
