"""Batch 8 lane A: OpenAI real-execution readiness (DB-free; zero network; no real key; no spend).

* unit-aware actual cost with cached-input / cache-write / reasoning detail (``usage_cost_b8a``);
* SDK usage mapping (``responses_usage``) and the per-model text reasoning effort, through the real SDK client on an
  ``httpx2.MockTransport``;
* ``configure_gateway`` routes by purpose;
* the consolidated readiness (library + CLI JSON/human, exit codes, never a secret);
* the live smoke result is written into the evaluation report store;
* the committed verification template stays AI_DOCS_READ / owner_approved false and the provider template PENDING.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import socket
from pathlib import Path
from types import SimpleNamespace

import httpx2
import openai
import pytest

from brain_nexus.connectors import model_routing as mr
from brain_nexus.connectors import staging_eval as se
from brain_nexus.connectors.adapters import openai_adapter as oa
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.connectors.provider_setup import configure_gateway
from brain_nexus.connectors.provider_types import (
    CancelToken,
    ContentPart,
    Message,
    Operation,
    ProviderError,
    ProviderRequest,
    RateSnapshot,
    SecretRef,
    Usage,
)
from brain_nexus.connectors.usage_cost_b8a import actual_cost

BACKEND = Path(__file__).resolve().parents[3]
TEMPLATE = BACKEND / "config" / "providers.example.json"
MODELS = BACKEND / "config" / "openai_models.example.json"
KEY_ENV = "BN_TEST_B8A_FAKE_KEY"  # never OPENAI_API_KEY in tests
FAKE_KEY = "test-not-a-key-b8a-51c2"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def no_socket(*a, **k):
        raise AssertionError("socket opened")

    monkeypatch.setattr(socket.socket, "connect", no_socket)

    def boom(**_):
        raise AssertionError("default OpenAI client factory must never run in tests")

    monkeypatch.setattr(oa, "_default_client_factory", boom)


def rate(unit="1k_tokens", i=100, o=500, c=10, w=125) -> RateSnapshot:
    return RateSnapshot(provider_id="openai", model_id="m", version="v", unit=unit, input_microcredits_per_unit=i,
                        output_microcredits_per_unit=o, cached_input_microcredits_per_unit=c,
                        cache_write_microcredits_per_unit=w, source="OWNER_VERIFIED")


# ---- cost -----------------------------------------------------------------------------------------------------------
def test_cost_1k_tokens_is_unit_aware_and_rounds_up():
    # 1500 fresh input -> 2 x 100, 800 output -> 1 x 500 (the old formula gave 1500*100 + 800*500)
    assert actual_cost(Usage(input_units=1500, output_units=800), rate()) == 2 * 100 + 1 * 500


def test_cost_cached_input_discount_and_default_full_rate():
    u = Usage(input_units=3000, output_units=1000, cached_input_units=2000)
    assert actual_cost(u, rate()) == 1 * 100 + 2 * 10 + 1 * 500
    no_discount = rate(c=None)
    assert actual_cost(u, no_discount) == 1 * 100 + 2 * 100 + 1 * 500  # upper bound, never under-stated
    assert actual_cost(u, rate(c=200)) is None  # a "discount" above the input rate: fail closed


def test_cost_cache_writes_need_a_price():
    u = Usage(input_units=2000, output_units=0, cache_write_units=1000)
    assert actual_cost(u, rate()) == 1 * 100 + 1 * 125
    assert actual_cost(u, rate(w=None)) is None


def test_cost_reasoning_is_part_of_output_and_inconsistent_usage_is_unknown():
    assert actual_cost(Usage(input_units=10, output_units=40, reasoning_units=30), rate(unit="token")) == \
        10 * 100 + 40 * 500
    assert actual_cost(Usage(input_units=10, output_units=4, reasoning_units=30), rate(unit="token")) is None
    assert actual_cost(Usage(input_units=10, output_units=4, cached_input_units=11), rate(unit="token")) is None
    assert actual_cost(Usage(input_units=None, output_units=4), rate()) is None
    assert actual_cost(Usage(input_units=1, output_units=1), None) is None


def test_cost_non_token_units_unchanged():
    r = RateSnapshot(provider_id="openai", model_id="m", version="v", unit="image", input_microcredits_per_unit=0,
                     output_microcredits_per_unit=40000, source="OWNER_VERIFIED")
    # Final mission fm-2-ai (intentional expected-value change): a real per-image rate is a CEILING; the provider
    # reports image TOKENS, so an actual cost is not derivable (UNKNOWN => the gateway keeps the reserved ceiling,
    # ESTIMATED, until reconciliation). Synthetic per-image rates keep the exact per-unit cost.
    assert actual_cost(Usage(input_units=0, output_units=1), r) is None
    assert actual_cost(Usage(input_units=0, output_units=1), r.model_copy(update={"source": "SYNTHETIC"})) == 40000


# ---- adapter usage mapping + text reasoning effort (real SDK on a MockTransport) ------------------------------------
class Recorder:
    def __init__(self, body):
        self.body, self.requests = body, []

    def __call__(self, request):
        self.requests.append(request)
        return httpx2.Response(200, json=self.body)


def response_body(cached=1200, writes=0, reasoning=7):
    return {"id": "resp_b8a", "object": "response", "created_at": 0, "model": "m-luna", "status": "completed",
            "parallel_tool_calls": False, "tool_choice": "auto", "tools": [],
            "output": [{"type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": "ok", "annotations": []}]}],
            "usage": {"input_tokens": 1500, "input_tokens_details": {"cached_tokens": cached,
                                                                    "cache_write_tokens": writes},
                      "output_tokens": 9, "output_tokens_details": {"reasoning_tokens": reasoning},
                      "total_tokens": 1509}}


def adapter(monkeypatch, rec, **cfg):
    monkeypatch.setenv(KEY_ENV, FAKE_KEY)

    def factory(**kwargs):
        return openai.OpenAI(**kwargs, http_client=httpx2.Client(transport=httpx2.MockTransport(rec)))

    config = oa.OpenAIAdapterConfig(enabled=True, api_key_ref=SecretRef(env_var=KEY_ENV),
                                    base_url="https://api.example.invalid/v1", **cfg)
    return oa.OpenAIAdapter(config, client_factory=factory)


def req(op=Operation.TEXT, model="m-luna", **kw):
    return ProviderRequest(idempotency_key="b8a-idem-0001", correlation_id="c", tenant_id="t", brand_id=None,
                           provider_id="openai", operation=op, model_id=model, max_output_units=16,
                           messages=(Message(role="user", trusted=True, parts=(ContentPart(kind="text", text="hi"),)),),
                           **kw)


def test_responses_usage_maps_cached_cache_write_and_reasoning(monkeypatch):
    rec = Recorder(response_body(cached=1200, writes=100, reasoning=7))
    out = adapter(monkeypatch, rec).execute(req(), timeout_s=10, cancel=CancelToken())
    u = out.usage
    assert (u.input_units, u.output_units, u.cached_input_units, u.cache_write_units, u.reasoning_units) == \
        (1500, 9, 1200, 100, 7)
    assert oa.responses_usage(None) == Usage(input_units=None, output_units=None)
    assert oa.responses_usage(SimpleNamespace(input_tokens=3, output_tokens=1)).cached_input_units is None


def test_text_reasoning_effort_is_sent_per_model_and_validated(monkeypatch):
    rec = Recorder(response_body())
    a = adapter(monkeypatch, rec, text_reasoning_effort={"m-luna": "none"})
    a.execute(req(), timeout_s=10, cancel=CancelToken())
    assert json.loads(rec.requests[-1].content)["reasoning"] == {"effort": "none"}
    a.execute(req(model="m-other"), timeout_s=10, cancel=CancelToken())
    assert "reasoning" not in json.loads(rec.requests[-1].content)  # unconfigured model: parameter omitted
    bad = adapter(monkeypatch, rec, text_reasoning_effort={"m-luna": "turbo"})
    with pytest.raises(ProviderError) as e:
        bad.execute(req(), timeout_s=10, cancel=CancelToken())
    assert e.value.kind.value == "invalid_request"


def test_adapter_config_reads_text_reasoning_effort_and_rejects_bad_shapes():
    data = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    assert oa.adapter_config_from(data).text_reasoning_effort == {"gpt-6-luna": "none"}
    data["providers"]["openai"]["text_reasoning_effort"] = {"gpt-6-luna": 3}
    with pytest.raises(ValueError):
        oa.adapter_config_from(data)


# ---- configure_gateway uses purpose routing --------------------------------------------------------------------------
def owner_config(tmp_path, *, enabled=True, key_env=KEY_ENV):
    """A test-only OWNER_VERIFIED config (tmp file, never committed, never a persistent DB)."""
    data = {"schema_version": 1,
            "providers": {"openai": {"enabled": enabled, "api_key_env": key_env, "image_response_format": None}},
            "routes": [{"provider_id": "openai", "operation": op, "complexity": "simple", "model_id": "m-luna",
                        "verified_at": "2026-12-20", "source": "OWNER_VERIFIED"} for op in ("text", "structured")],
            "rates": [{"provider_id": "openai", "model_id": "m-luna", "version": "t1", "unit": "1k_tokens",
                       "input_microcredits_per_unit": 100, "cached_input_microcredits_per_unit": 10,
                       "output_microcredits_per_unit": 500, "source": "OWNER_VERIFIED"},
                      {"provider_id": "openai", "model_id": "m-sol", "version": "t1", "unit": "1k_tokens",
                       "input_microcredits_per_unit": 2000, "output_microcredits_per_unit": 10000,
                       "source": "OWNER_VERIFIED"}],
            "purpose_routes": [{"purpose": "financial_claim_extraction", "provider_id": "openai",
                                "model_id": "m-sol", "source": "OWNER_VERIFIED", "verified_at": "2026-12-20"}]}
    p = tmp_path / "providers.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p, data


def test_configure_gateway_routes_by_purpose(tmp_path):
    cfg, _ = owner_config(tmp_path)
    gw = ProviderGateway(db=None, settings=None)  # type: ignore[arg-type]
    configure_gateway(gw, environ={"BN_ENV": "dev", "BN_PROVIDER_CONFIG": str(cfg),
                                   "BN_PROVIDER_GATEWAY_CONFIG": str(tmp_path / "absent-gw.json")})
    base = req(Operation.STRUCTURED, model=None, json_schema=se.SMOKE_SCHEMA, schema_name="bn_smoke")
    tagged = base.model_copy(update={"options": {mr.PURPOSE_OPTION: "financial_claim_extraction"}})
    routed = gw.route_resolver(tagged)
    assert routed.model_id == "m-sol" and mr.PURPOSE_OPTION not in routed.options
    generic = gw.route_resolver(base.model_copy(update={"complexity": "simple"}))
    assert generic.model_id == "m-luna"
    with pytest.raises(ProviderError):
        gw.route_resolver(base.model_copy(update={"options": {mr.PURPOSE_OPTION: "no_such_purpose"}}))
    assert gw.real_adapter_constructions == 0


# ---- consolidated readiness -----------------------------------------------------------------------------------------
class FakeGw:
    def __init__(self, cap=5_000_000, missing=(), kill=None, shutdown=None):
        self.cap, self.missing, self.kill, self.shutdown = cap, list(missing), kill, shutdown

    def approved_cap(self, tenant, provider):
        return self.cap

    def staging_readiness(self, tenant, provider, models):
        return [dict(m) for m in self.missing]

    def kill_switch_status(self, tenant, provider):
        return {"kill_switch": self.kill, "staging_shutdown": self.shutdown}


def test_readiness_template_lists_every_missing_requirement_and_no_secret():
    data = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    rep = se.consolidated_readiness(data, None, tenant="t-1", environ={"BN_ENV": "dev"})
    assert rep["ready"] is False and rep["network_calls"] == 0 and rep["api_key_present"] is False
    assert [c["check"] for c in rep["checks"]] == list(se.READINESS_CHECKS)
    st = {c["check"]: c["status"] for c in rep["checks"]}
    assert st["environment"] == "PASS"
    assert {st[c] for c in ("api_key", "provider_config", "model_config", "pricing", "real_execution_flag")} == {"FAIL"}
    assert {st[c] for c in ("registry_decision", "budget_authorization", "operator_authorization",
                            "billing_approval", "kill_switch")} == {"NOT_CHECKED"}
    codes = {m["code"] for m in rep["missing"]}
    assert {"CREDENTIAL_ABSENT", "ADAPTER_DISABLED", "ROUTE_PENDING_OWNER", "REAL_EXECUTION_DISABLED",
            "DB_GATES_NOT_CHECKED"} <= codes
    assert rep["purposes_owner_verified"] == [] and rep["purposes_total"] == 10
    missing_cfg = se.consolidated_readiness(None, "PROVIDER_CONFIG_MISSING", tenant="t-1", environ={"BN_ENV": "test"})
    assert {"TEST_ENVIRONMENT", "PROVIDER_CONFIG_MISSING"} <= {m["code"] for m in missing_cfg["missing"]}


def test_readiness_all_requirements_met_is_ready(tmp_path):
    _, data = owner_config(tmp_path)
    env = {"BN_ENV": "dev", KEY_ENV: FAKE_KEY, "BN_PROVIDER_REAL_ENABLED": "1"}
    rep = se.consolidated_readiness(data, None, tenant="t-1", environ=env, gateway=FakeGw())
    assert rep["ready"] is True and rep["missing"] == [], rep["missing"]
    assert rep["smoke"]["models"] == ["m-luna", "m-luna"] and rep["smoke"]["worst_case_total_microcredits"] > 0
    assert FAKE_KEY not in json.dumps(rep) and rep["api_key_present"] is True


@pytest.mark.parametrize("gw,check,code", [
    (FakeGw(cap=0), "budget_authorization", "NO_APPROVED_SPEND_CAP"),
    (FakeGw(cap=1), "budget_authorization", "WORST_CASE_EXCEEDS_CAP"),
    (FakeGw(missing=[{"code": "HUMAN_AUTHORIZATION_MISSING", "detail": "x"}]), "operator_authorization",
     "HUMAN_AUTHORIZATION_MISSING"),
    (FakeGw(missing=[{"code": "BILLING_APPROVAL_NOT_INDEPENDENT", "detail": "x"}]), "billing_approval",
     "BILLING_APPROVAL_NOT_INDEPENDENT"),
    (FakeGw(missing=[{"code": "PROVIDER_NOT_APPROVED", "detail": "x"}]), "registry_decision", "PROVIDER_NOT_APPROVED"),
    (FakeGw(kill="provider:openai"), "kill_switch", "KILL_SWITCH"),
    (FakeGw(shutdown="tenant"), "kill_switch", "STAGING_SHUTDOWN"),
])
def test_readiness_each_db_gate_blocks(tmp_path, gw, check, code):
    _, data = owner_config(tmp_path)
    env = {"BN_ENV": "dev", KEY_ENV: FAKE_KEY, "BN_PROVIDER_REAL_ENABLED": "1"}
    rep = se.consolidated_readiness(data, None, tenant="t-1", environ=env, gateway=gw)
    assert rep["ready"] is False
    assert {"check": check, "code": code} in [{"check": m["check"], "code": m["code"]} for m in rep["missing"]]


def test_readiness_unverified_rate_blocks_pricing(tmp_path):
    _, data = owner_config(tmp_path)
    for r in data["rates"]:
        r["source"] = "PENDING_OWNER"
    env = {"BN_ENV": "dev", KEY_ENV: FAKE_KEY, "BN_PROVIDER_REAL_ENABLED": "1"}
    rep = se.consolidated_readiness(data, None, tenant="t-1", environ=env, gateway=FakeGw())
    st = {c["check"]: c for c in rep["checks"]}
    assert st["pricing"]["status"] == "FAIL" and st["model_config"]["status"] == "FAIL"


@pytest.fixture
def cli(monkeypatch):
    for v in ("OPENAI_API_KEY", "BN_PROVIDER_REAL_ENABLED", "BN_STAGING_EVAL_SHUTDOWN"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("BN_CONFIG_FILES", "0")
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(TEMPLATE))
    spec = importlib.util.spec_from_file_location("bn_staging_eval_cli_b8a", BACKEND / "scripts" / "staging_eval.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cli_readiness_json_and_human(cli, capsys, monkeypatch, tmp_path):
    assert cli.main(["readiness"]) == cli.EXIT_REFUSED
    out = json.loads(capsys.readouterr().out.splitlines()[0])
    assert out["kind"] == "consolidated_readiness" and out["ready"] is False and out["db_checked"] is False
    assert out["sdk"]["installed_version"] == "3.63.0" and len(out["tasks"]) == 12
    assert cli.main(["readiness", "--human"]) == cli.EXIT_REFUSED
    text = capsys.readouterr().out
    assert "NOT READY" in text and "budget_authorization" in text and "DB_GATES_NOT_CHECKED" in text
    # a ready configuration through the CLI (fake read-only gateway injected; fake key in a test-only env name)
    cfg, _ = owner_config(tmp_path)
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(cfg))
    monkeypatch.setenv("BN_ENV", "dev")
    monkeypatch.setenv(KEY_ENV, FAKE_KEY)
    monkeypatch.setenv("BN_PROVIDER_REAL_ENABLED", "1")
    args = SimpleNamespace(env_file=str(tmp_path / "absent.env"), tenant="t-1", db=False, human=True)
    assert cli.cmd_readiness(args, gateway=FakeGw()) == cli.EXIT_OK
    text = capsys.readouterr().out
    assert "READY" in text and "NOT READY" not in text and FAKE_KEY not in text


# ---- smoke results -> evaluation reports ------------------------------------------------------------------------------
def ok_result(op):
    u = Usage(input_units=20, output_units=3, cost_microcredits=600, cost_status="KNOWN", cached_input_units=0,
              reasoning_units=0)
    return {"operation": op, "ok": True, "model_id": "m-luna", "usage": u.model_dump(), "latency_ms": 120,
            "error_kind": None, "charge": None, "reason": "SUCCEEDED", "request_ref": f"req_{op}"}


def test_smoke_report_completed_and_halted(tmp_path):
    rep = se.smoke_report(tenant="t-1", actor="op-1", run_id="r1", max_microcredits=5000,
                          results=[ok_result("text"), ok_result("structured")], real_provider_calls=2)
    assert rep.kind == "smoke" and rep.status == "COMPLETED" and rep.evidence_eligible and not rep.synthetic
    assert rep.aggregate.cost_microcredits == 1200 and rep.aggregate.cost_status == "KNOWN"
    assert rep.items[0].provider_request_refs == ("req_text",) and rep.items[0].reasoning_units == 0
    store = se.ReportStore(tmp_path)
    store.save(rep)
    assert store.get("t-1", rep.report_id) == rep and store.get("t-2", rep.report_id) is None
    failed = {"operation": "text", "ok": False, "model_id": None, "usage": None, "latency_ms": None,
              "error_kind": "read_timeout", "charge": "UNKNOWN", "reason": "UNCERTAIN", "request_ref": None}
    halted = se.smoke_report(tenant="t-1", actor="op-1", run_id="r2", max_microcredits=5000, results=[failed],
                             real_provider_calls=1)
    assert halted.status == "HALTED" and not halted.evidence_eligible
    assert halted.aggregate.cost_status == "UNKNOWN" and halted.aggregate.cost_microcredits is None
    assert halted.items[1].outcome == "NOT_RUN"


def test_live_smoke_saves_report(monkeypatch, tmp_path, capsys):
    spec = importlib.util.spec_from_file_location("provider_smoke_b8a", BACKEND / "scripts" / "provider_smoke.py")
    smoke = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(smoke)
    cfg, _ = owner_config(tmp_path)
    for k, v in {"BN_ENV": "dev", "BN_PROVIDER_REAL_ENABLED": "1", KEY_ENV: FAKE_KEY, "BN_PROVIDER_CONFIG": str(cfg),
                 "BN_STAGING_EVAL_DIR": str(tmp_path / "reports")}.items():
        monkeypatch.setenv(k, v)

    from brain_nexus.connectors.provider_types import ProviderResponse
    from brain_nexus.core.contracts import Decision

    class Gw(FakeGw):
        real_calls = {"openai": 0}

        def register_adapter_factory(self, *a, **k):
            pass

        def execute(self, principal, scope, request):
            self.real_calls["openai"] += 1  # simulated count; nothing leaves the process
            r = ProviderResponse(idempotency_key=request.idempotency_key, provider_id="openai", model_id="m-luna",
                                 operation=request.operation, output_text="ok", provider_request_ref="req-x",
                                 usage=Usage(input_units=20, output_units=3, cost_microcredits=600,
                                             cost_status="KNOWN"), synthetic=False)
            return SimpleNamespace(decision=Decision.ALLOW, reason="SUCCEEDED", response=r, error=None)

    rc = smoke.main(["--live", "--confirm-spend", "--max-microcredits", "999999", "--actor", "op-human-1",
                     "--env-file", str(tmp_path / "absent.env")], gateway_factory=lambda t, a: (Gw(), None, None))
    out = [json.loads(x) for x in capsys.readouterr().out.splitlines() if x.strip()]
    assert rc == smoke.EXIT_OK, out
    rep_line = next(o for o in out if o["event"] == "report")
    assert rep_line["status"] == "COMPLETED" and rep_line["real_provider_calls"] == 2
    saved = se.ReportStore(tmp_path / "reports").list("tenant-sandbox")
    assert [r.report_id for r in saved] == [rep_line["report_id"]] and saved[0].kind == "smoke"


# ---- committed templates ----------------------------------------------------------------------------------------------
def test_verification_template_is_docs_read_never_approved():
    d = json.loads(MODELS.read_text(encoding="utf-8"))
    assert d["verification"] == "AI_DOCS_READ" and d["owner_approved"] is False and d["verified_at"] == "2026-12-20"
    assert {p["purpose"] for p in d["purposes"]} == set(mr.PURPOSES)
    for p in d["purposes"]:
        assert p["owner_approved"] is False and p["verification"] == "AI_DOCS_READ" and p["verified_at"]
        assert p["route_status"] == "PENDING_OWNER" and p["source_url"].startswith("https://developers.openai.com/")
    for m in d["models"].values():
        assert m["owner_approved"] is False and all(u.startswith("https://") for u in m["source_urls"])
        snap = m["proposed_rate_snapshot"]
        if snap is not None:
            assert snap["source"] == "PENDING_OWNER"
            snap = {k: v for k, v in snap.items() if not k.startswith("_")}
            assert not mr.rate_known(RateSnapshot(**snap))  # never a usable rate as committed
    speech = next(p for p in d["purposes"] if p["purpose"] == "speech_generation")
    # Final mission fm-2-ai (intentional): speech is served over the Realtime API by gpt-realtime-2.1-mini
    assert speech["recommended_model_id"] == "gpt-realtime-2.1-mini" and speech["blocker"] is None
    assert speech["api"].startswith("realtime")


def test_provider_template_stays_pending(tmp_path):
    data = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    assert all(r["model_id"] is None for r in data["routes"]) and all(r["model_id"] is None for r in data["rates"])
    assert not any(p.usable for p in mr.purpose_routes_from(data))
    assert data["providers"]["openai"]["enabled"] is False
    assert data["providers"]["openai"]["image_response_format"] is None
    cfg = tmp_path / "p.json"
    shutil.copy(TEMPLATE, cfg)
    assert se.route_for(mr.load_config(cfg), se.probe_request("t", None, Operation.TEXT, "simple",
                                                              "economical_generation"))[0] is None
