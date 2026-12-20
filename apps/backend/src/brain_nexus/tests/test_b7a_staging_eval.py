"""Batch 7 lane A: purpose routing, staging-evaluation reports/gates/smoke plan, SDK compatibility. DB-free; zero
network (a socket connect fails the test); no real key; no adapter ever built by a gate check."""

from __future__ import annotations

import copy
import inspect
import json
import socket
from pathlib import Path
from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain.intelligence import BRAIN_TASKS
from brain_nexus.agents.central_brain.intelligence.evaluation import (
    EVAL_ATTRIBUTION,
    SAMPLE_INPUTS,
    TASK_PURPOSE,
    EvaluationError,
    evaluate_tasks,
)
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.connectors import model_routing as mr
from brain_nexus.connectors import staging_eval as se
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
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope

BACKEND = Path(__file__).resolve().parents[3]
TEMPLATE = BACKEND / "config" / "providers.example.json"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def no_socket(*a, **k):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", no_socket)


def template() -> dict:
    return json.loads(TEMPLATE.read_text(encoding="utf-8"))


def req(op=Operation.STRUCTURED, cx=Complexity.STANDARD, **kw) -> ProviderRequest:
    base = dict(idempotency_key="idem-b7a-00001", correlation_id="c", tenant_id="t1", brand_id=None,
                provider_id="openai", operation=op, complexity=cx,
                messages=(Message(role="user", trusted=True, parts=(ContentPart(kind="text", text="hi"),)),),
                json_schema=se.SMOKE_SCHEMA if op is Operation.STRUCTURED else None,
                schema_name="s" if op is Operation.STRUCTURED else None)
    base.update(kw)
    return ProviderRequest(**base)


def verified(data: dict, purpose: str, model: str, rate=True) -> dict:
    d = copy.deepcopy(data)
    for p in d["purpose_routes"]:
        if p["purpose"] == purpose:
            p.update(model_id=model, source="OWNER_VERIFIED", verified_at="2026-12-20")
    if rate:
        d["rates"] = [{"provider_id": "openai", "model_id": model, "version": "owner-v1", "unit": "token",
                       "input_microcredits_per_unit": 1, "output_microcredits_per_unit": 5,
                       "source": "OWNER_VERIFIED"}]
    return d


# ---- template + purpose routing --------------------------------------------------------------------------------
def test_template_purposes_are_pending_with_docs_read_candidates_only():
    data = template()
    prs = mr.purpose_routes_from(data)
    assert {p.purpose for p in prs} == set(mr.PURPOSES) and len(mr.PURPOSES) == 10
    assert all(p.model_id is None and p.source == "PENDING_OWNER" and not p.usable for p in prs)
    for p in prs:
        assert p.candidates, p.purpose
        for c in p.candidates:
            # Final mission fm-2-ai (intentional): the Realtime speech candidate was read on 2026-12-21
            assert c.status == "DOCS_READ_UNVERIFIED" and c.read_at in ("2026-12-20", "2026-12-21")
            assert c.source_url and c.source_url.startswith("https://developers.openai.com/")
    # prices from the docs are commentary only: no rate snapshot exists, the router has nothing to price with
    assert mr.rates_from(data) == {} and adapter_config_from(data).enabled is False
    assert all(r["model_id"] is None for r in data["routes"])


@pytest.mark.parametrize("purpose", sorted(mr.PURPOSES))
def test_docs_candidates_are_never_routed(purpose):
    data = template()
    op, cx = mr.PURPOSES[purpose]
    r = se.probe_request("t1", None, op, cx, purpose)
    with pytest.raises(ProviderError) as e:
        mr.resolve_purpose(r, mr.purpose_routes_from(data), mr.routes_from(data), mr.rates_from(data))
    assert e.value.kind is ErrorKind.NOT_AUTHORIZED
    m, why = se.route_for(data, r)
    assert m is None and why and "PENDING_OWNER" in why


def test_owner_verified_purpose_route_is_used_and_option_stripped():
    data = verified(template(), "financial_claim_extraction", "owner-model-x")
    r = req(options={"purpose": "financial_claim_extraction", "n": 1})
    out = mr.resolve_purpose(r, mr.purpose_routes_from(data), mr.routes_from(data), mr.rates_from(data))
    assert out.model_id == "owner-model-x" and out.options == {"n": 1}
    # REASONING asks may use a structured purpose route; TEXT may not
    out2 = mr.resolve_purpose(req(Operation.REASONING, options={"purpose": "financial_claim_extraction"}),
                              mr.purpose_routes_from(data), mr.routes_from(data), mr.rates_from(data))
    assert out2.model_id == "owner-model-x"
    with pytest.raises(ProviderError) as e:
        mr.resolve_purpose(req(Operation.TEXT, options={"purpose": "financial_claim_extraction"}),
                           mr.purpose_routes_from(data), mr.routes_from(data))
    assert e.value.kind is ErrorKind.INVALID_REQUEST


def test_purpose_route_without_known_rate_is_refused_in_budget_mode():
    data = verified(template(), "structured_output", "owner-model-y", rate=False)
    r = req(options={"purpose": "structured_output"})
    with pytest.raises(ProviderError) as e:
        mr.resolve_purpose(r, mr.purpose_routes_from(data), mr.routes_from(data), mr.rates_from(data))
    assert e.value.kind is ErrorKind.NOT_AUTHORIZED and "rate UNKNOWN" in e.value.message
    with pytest.raises(ProviderError) as e2:
        mr.resolve_purpose(req(options={"purpose": "no_such_purpose"}), (), ())
    assert e2.value.kind is ErrorKind.INVALID_REQUEST


@pytest.mark.parametrize("bad", [
    {"source": "DOCS_READ_UNVERIFIED"},
    {"model_id": "m", "source": "PENDING_OWNER"},
    {"model_id": "m", "source": "OWNER_VERIFIED", "verified_at": None},
    {"operation": "text"},
    {"candidates": [{"model_id": "m", "status": "APPROVED"}]},
])
def test_purpose_config_fails_closed(bad):
    data = template()
    data["purpose_routes"][1].update(bad)  # advanced_reasoning
    with pytest.raises(mr.ProviderConfigError):
        mr.purpose_routes_from(data)


def test_readiness_warns_about_deprecations_and_media_costs():
    rows = {r["purpose"]: r for r in mr.purpose_readiness(template(), today="2026-12-20")}
    speech = " ".join(rows["speech_generation"]["warnings"])
    assert "gpt-4o-mini-tts is deprecated shutdown 2027-01-06 (in 17 days)" in speech
    assert "gpt-realtime-2.1-mini" in speech and "per-character rate" in speech
    image = " ".join(rows["image_generation"]["warnings"])
    assert "2.5" in image and "2.6" in image and "per-image rate" in image and "gpt-image-2 is deprecated" in image
    later = {r["purpose"]: r for r in mr.purpose_readiness(template(), today="2027-01-07")}
    assert "2027-01-06 (PASSED)" in " ".join(later["speech_generation"]["warnings"])
    assert all(r["status"] == "PENDING_OWNER" for r in rows.values())
    assert mr.purpose_readiness(None)[0]["status"] == "NOT_CONFIGURED"


def test_image_response_format_can_be_omitted_by_config():
    data = template()
    # Batch 8 lane A: the template omits it (Images API reference: unsupported for GPT image models)
    assert adapter_config_from(data).image_response_format is None
    data["providers"]["openai"]["image_response_format"] = "b64_json"
    assert adapter_config_from(data).image_response_format == "b64_json"
    data["providers"]["openai"]["image_response_format"] = None
    assert adapter_config_from(data).image_response_format is None


# ---- reports -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("reason,fc,kind", [
    (None, None, None),
    ("PROVIDER_ERROR:budget_exceeded", "SPEND_DENIED", "budget_exceeded"),
    ("PROVIDER_ERROR:not_authorized", "POLICY_BLOCKED", "not_authorized"),
    ("PROVIDER_ERROR:read_timeout", "TIMEOUT", "read_timeout"),
    ("PROVIDER_ERROR:server_error", "TRANSIENT", "server_error"),
    ("PROVIDER_ERROR:response_invalid", "OUTPUT_INVALID", "response_invalid"),
    ("OUTPUT_INVALID_AFTER_REPAIRS", "OUTPUT_INVALID", None),
    ("SOMETHING_NEW", "INTERNAL", None),
])
def test_failure_classification_uses_failure_class(reason, fc, kind):
    assert se.classify_failure(reason) == (fc, kind)


def _item(**over) -> se.EvalItemReport:
    base = dict(task_kind="brain_evaluation", purpose="structured_output", operation="structured",
                complexity="standard", provider_id="openai", model_id="m", outcome="MODEL_OUTPUT_VALID",
                schema_valid=True, checks=(se.QualityCheck(name="x", passed=True),), guard_findings=(),
                fallback_used=False, fallback_reason=None, failure_class=None, error_kind=None, charge_status=None,
                gateway_reasons=(), requests=1, latency_ms=100, input_units=10, output_units=5,
                cost_microcredits=35, cost_status="KNOWN", synthetic=False)
    base.update(over)
    return se.EvalItemReport(**base)


def test_aggregate_never_turns_unknown_cost_into_zero():
    a = se.aggregate([_item(), _item(latency_ms=300, cost_microcredits=None, cost_status="UNKNOWN")], 2)
    assert a.cost_microcredits is None and a.cost_status == "UNKNOWN" and a.latency_ms_max == 300
    b = se.aggregate([_item(), _item(cost_microcredits=10, outcome="FALLBACK", schema_valid=False,
                                     failure_class="OUTPUT_INVALID")], 2)
    assert (b.cost_microcredits, b.cost_status, b.schema_valid_rate, b.failure_classes) == \
        (45, "KNOWN", 0.5, {"OUTPUT_INVALID": 1})
    c = se.aggregate([], 0)
    assert (c.cost_microcredits, c.cost_status, c.schema_valid_rate) == (0, "NONE", None)


def _report(tenant="t1", **over) -> se.EvalReport:
    items = (_item(),)
    base = dict(report_id=se.new_report_id(), kind="brain_tasks", mode="mock", status="COMPLETED", tenant_id=tenant,
                brand_id=None, requested_by="actor", run_id="r", created_at="2026-12-20T00:00:00.000Z",
                max_microcredits=None, gate_refusals=(), items=items, aggregate=se.aggregate(items, 0),
                attribution=EVAL_ATTRIBUTION, synthetic=True, evidence_eligible=False)
    base.update(over)
    return se.EvalReport(**base)


def test_report_store_round_trip_and_tenant_isolation(tmp_path):
    store = se.ReportStore(tmp_path)
    r1, r2 = _report("t1"), _report("t2")
    p1 = store.save(r1)
    store.save(r2)
    assert p1.is_file() and tmp_path in p1.parents and "t1" not in str(p1.relative_to(tmp_path))
    assert store.get("t1", r1.report_id) == r1
    assert store.get("t2", r1.report_id) is None  # other tenant
    assert store.get("t1", "../../etc/passwd") is None and store.get("t1", "ser-zz") is None
    assert [r.report_id for r in store.list("t1")] == [r1.report_id]
    assert se.summarize(r1).items == 1


def test_report_dir_is_configurable_and_defaults_to_ignored_local(tmp_path):
    assert se.report_dir({se.REPORT_DIR_ENV: str(tmp_path)}) == tmp_path
    assert se.report_dir({}).parts[-2:] == (".local", "staging_eval")


# ---- smoke plan ------------------------------------------------------------------------------------------------
def test_smoke_plan_with_template_is_unknown_and_never_sends():
    plan = se.smoke_plan(template(), None, "t1", run_id="r1")
    assert plan["request_count"] == 2 and [r["operation"] for r in plan["requests"]] == ["text", "structured"]
    assert all(r["max_output_units"] == 16 for r in plan["requests"])
    assert plan["worst_case_total_microcredits"] is None and plan["worst_case_status"] == "UNKNOWN"
    assert plan["local_checks_pass"] is False and plan["network_calls"] == 0
    assert plan["approved_cap_microcredits"] == 0 and plan["proposed_initial_cap_usd"] == "5.00"
    ind = plan["requests"][0]["indicative"]
    assert ind["candidate_model_id"] == "gpt-6-luna" and ind["status"] == "DOCS_READ_UNVERIFIED"
    assert plan["indicative_status"] == "DOCS_READ_UNVERIFIED"
    # tiny two-request bound at the docs-read economical price: far below the proposed $5
    assert 0 < float(plan["indicative_upper_bound_usd"]) < 0.001


def test_smoke_plan_with_owner_verified_routes_is_bounded():
    data = template()
    for r in data["routes"]:
        if r["complexity"] == "simple" and r["operation"] in ("text", "structured"):
            r.update(model_id="owner-model-s", source="OWNER_VERIFIED", verified_at="2026-12-20")
    data["rates"] = [{"provider_id": "openai", "model_id": "owner-model-s", "version": "v1", "unit": "token",
                      "input_microcredits_per_unit": 1, "output_microcredits_per_unit": 5,
                      "source": "OWNER_VERIFIED"}]
    plan = se.smoke_plan(data, None, "t1")
    assert plan["refusals"] == [] and plan["local_checks_pass"] is True
    assert plan["worst_case_total_microcredits"] == sum(r["worst_case_microcredits"] for r in plan["requests"]) > 0
    missing = se.smoke_plan(None, "PROVIDER_CONFIG_MISSING", "t1")
    assert missing["refusals"] == ["PROVIDER_CONFIG_MISSING"] and missing["worst_case_status"] == "UNKNOWN"


# ---- real-run gates ------------------------------------------------------------------------------------------
class GateOnlyGateway:
    """Exposes only the read side; any attempt to execute, reserve or build an adapter fails the test."""

    real_calls: dict = {}
    _factories: dict = {}

    def approved_cap(self, tenant, provider):
        return 0

    def staging_readiness(self, tenant, provider, models):
        return [{"code": "REAL_EXECUTION_DISABLED", "detail": "BN_PROVIDER_REAL_ENABLED is not 1"},
                {"code": "HUMAN_AUTHORIZATION_MISSING", "detail": "none"}]

    def execute(self, *a, **k):
        raise AssertionError("a refused run must not reach the gateway")

    reserve = settle = execute


def human(tenant="t1", human_=True):
    return Principal(actor_id="operator-1", roles=frozenset({"operator"}),
                     scope=Scope(tenant_id=tenant, brand_id=None, property_id=None), human=human_)


def test_real_run_refusals_lists_every_missing_gate_at_once():
    data = template()
    codes = [g.code for g in se.real_run_refusals(GateOnlyGateway(), human(human_=False), data, None, [None],
                                                  ["x: route PENDING_OWNER"], None, {"BN_ENV": "test"})]
    for c in ("TEST_ENVIRONMENT", "HUMAN_OPERATOR_REQUIRED", "ADAPTER_DISABLED", "CREDENTIAL_ABSENT",
              "ROUTE_OR_PRICE_UNKNOWN", "MAX_MICROCREDITS_MISSING", "NO_APPROVED_SPEND_CAP",
              "REAL_EXECUTION_DISABLED", "HUMAN_AUTHORIZATION_MISSING", "ADAPTER_NOT_REGISTERED"):
        assert c in codes, c
    missing = [g.code for g in se.real_run_refusals(GateOnlyGateway(), human(), None, "PROVIDER_CONFIG_MISSING",
                                                    [], [], 5, {"BN_ENV": "dev"})]
    assert "PROVIDER_CONFIG_MISSING" in missing and "TEST_ENVIRONMENT" not in missing


def test_credential_presence_is_checked_by_name_only():
    data = template()
    out = se.real_run_refusals(GateOnlyGateway(), human(), data, None, [], [], 5,
                               {"BN_ENV": "dev", "OPENAI_API_KEY": "test-not-a-key"})
    assert "CREDENTIAL_ABSENT" not in [g.code for g in out]
    assert "test-not-a-key" not in json.dumps([g.model_dump() for g in out])


def test_real_evaluation_is_refused_with_zero_requests():
    gw = GateOnlyGateway()
    rep = evaluate_tasks(gw, human(), mode="real", data=template(), max_microcredits=5_000_000,
                         environ={"BN_ENV": "dev"}, registry=default_registry())
    assert rep.status == "REFUSED" and rep.mode == "real" and not rep.evidence_eligible and rep.synthetic
    assert rep.aggregate.real_provider_calls == 0 and rep.aggregate.requests == 0
    assert len(rep.items) == 12 and all(i.outcome == "NOT_RUN" and i.cost_status == "NONE" for i in rep.items)
    assert {g.code for g in rep.gate_refusals} >= {"ROUTE_OR_PRICE_UNKNOWN", "NO_APPROVED_SPEND_CAP",
                                                   "ADAPTER_DISABLED", "HUMAN_AUTHORIZATION_MISSING"}


def test_evaluation_input_validation_and_attribution():
    with pytest.raises(EvaluationError) as e:
        evaluate_tasks(GateOnlyGateway(), human(), task_kinds=["brain_nope"])
    assert e.value.code == "UNKNOWN_TASK"
    with pytest.raises(EvaluationError) as e2:
        evaluate_tasks(GateOnlyGateway(), human(), task_kinds=["brain_evaluation"],
                       inputs={"brain_evaluation": {"candidate": ""}})
    assert e2.value.code == "INPUT_INVALID"
    reg = default_registry()
    assert (EVAL_ATTRIBUTION["role_id"], EVAL_ATTRIBUTION["capability_id"], EVAL_ATTRIBUTION["workflow_id"]) \
        in reg.mappings
    bad = SimpleNamespace(mappings=set())
    with pytest.raises(EvaluationError) as e3:
        evaluate_tasks(GateOnlyGateway(), human(), registry=bad)
    assert e3.value.code == "ATTRIBUTION_INVALID"


def test_every_task_has_a_purpose_and_a_valid_sample_input():
    assert set(TASK_PURPOSE) == set(BRAIN_TASKS) == set(SAMPLE_INPUTS)
    assert set(TASK_PURPOSE.values()) <= set(mr.PURPOSES)
    for k, spec in BRAIN_TASKS.items():
        spec.input_model.model_validate(SAMPLE_INPUTS[k])
        op, _ = mr.PURPOSES[TASK_PURPOSE[k]]
        assert spec.operation in mr._COMPATIBLE[op], k


# ---- SDK compatibility (installed source only) -----------------------------------------------------------------
def test_installed_sdk_supports_every_operation_the_adapter_uses():
    import openai
    from openai.resources.audio.speech import Speech
    from openai.resources.embeddings import Embeddings
    from openai.resources.images import Images
    from openai.resources.responses.responses import Responses

    assert openai.__version__ == "3.63.0"

    def params(fn):
        return set(inspect.signature(fn).parameters)

    assert {"model", "input", "max_output_tokens", "store", "reasoning", "text", "timeout"} <= params(Responses.create)
    assert {"model", "input", "encoding_format", "dimensions", "timeout"} <= params(Embeddings.create)
    assert {"model", "prompt", "n", "size", "quality", "output_format", "response_format", "timeout"} <= \
        params(Images.generate)
    assert {"model", "input", "voice", "response_format", "instructions", "timeout"} <= params(Speech.create)


# ---- CLI (dry by default; --live refuses with zero network) -------------------------------------------------------
@pytest.fixture
def cli(monkeypatch):
    import importlib.util

    for v in ("OPENAI_API_KEY", "BN_PROVIDER_REAL_ENABLED", "BN_STAGING_EVAL_SHUTDOWN"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("BN_CONFIG_FILES", "0")
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(TEMPLATE))
    spec = importlib.util.spec_from_file_location("bn_staging_eval_cli", BACKEND / "scripts" / "staging_eval.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def lines(capsys) -> list[dict]:
    return [json.loads(x) for x in capsys.readouterr().out.splitlines() if x.strip()]


def test_cli_readiness_and_smoke_plan(cli, capsys):
    assert cli.main(["readiness"]) == 2  # Batch 8 lane A: consolidated readiness exits 2 while anything is missing
    out = lines(capsys)[0]
    assert out["event"] == "readiness" and out["credential"] == "absent" and out["network_calls"] == 0
    assert len(out["purposes"]) == 10 and len(out["tasks"]) == 12 and len(out["route_refusals"]) == 12
    assert out["sdk"]["installed_version"] == "3.63.0"
    assert cli.main(["smoke-plan"]) == 2
    plan = lines(capsys)[0]
    assert plan["request_count"] == 2 and plan["worst_case_status"] == "UNKNOWN" and plan["network_calls"] == 0


def test_cli_live_paths_refuse_with_zero_network(cli, capsys):
    assert cli.main(["evaluate", "--live", "--max-microcredits", "5000000", "--actor", "op-1"]) == 2
    out = lines(capsys)
    refused = out[-1]
    assert refused["event"] == "refused" and refused["network_calls"] == 0
    assert {"REAL_EXECUTION_DISABLED", "CONFIRM_SPEND_MISSING", "NO_APPROVED_SPEND_CAP", "DB_GATES_NOT_CHECKED",
            "ROUTE_OR_PRICE_UNKNOWN", "CREDENTIAL_ABSENT", "ADAPTER_DISABLED"} <= set(refused["codes"])
    assert cli.main(["evaluate"]) == 0 and lines(capsys)[0]["event"] == "evaluation-plan"
    assert cli.main(["evaluate", "--task", "brain_nope"]) == 2
    capsys.readouterr()
    assert cli.main(["smoke", "--live", "--confirm-spend", "--max-microcredits", "100"]) == 2  # provider_smoke
    smoke = lines(capsys)
    assert smoke[-1]["event"] == "refused" and smoke[-1]["network_calls"] == 0
    assert "REAL_EXECUTION_DISABLED" in smoke[-1]["codes"]
