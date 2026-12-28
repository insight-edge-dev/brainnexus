"""Batch 7 lane A, DB-backed (disposable test DB, no network): the twelve Central Brain tasks through the provider
gateway, the real staging-evaluation path with an in-process fake (``synthetic = False`` only to exercise the real
path; no SDK client, no socket), and ``/sandbox/v1/staging-eval``."""

from __future__ import annotations

import copy
import json
import secrets
import socket
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain.intelligence import BRAIN_TASKS
from brain_nexus.agents.central_brain.intelligence.evaluation import evaluate_tasks
from brain_nexus.agents.central_brain.intelligence.provider_schema import GatewaySchemaHandle, strict_schema
from brain_nexus.agents.central_brain.model_tasks import ModelTask
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors import staging_usage as su
from brain_nexus.connectors.mock_adapter import MockAdapter, synthetic_rates
from brain_nexus.connectors.provider_gateway import BudgetedHandle, ProviderGateway
from brain_nexus.connectors.provider_types import (
    ContentPart,
    ErrorKind,
    Message,
    Operation,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    Usage,
)
from brain_nexus.core.contracts import Decision
from brain_nexus.tests.conftest import B1, T1, principal
from brain_nexus.tests.test_staging_usage_db import (  # noqa: F401 - batch 6 lane A fixtures/helpers
    BILLING,
    ENV_ON,
    OWNER,
    RATE,
    FakeTime,
    limits,
    records,
    resume_after,
    staging_auth,
)

BACKEND = Path(__file__).resolve().parents[3]
TEMPLATE = BACKEND / "config" / "providers.example.json"
KEY_ENV = "BN_TEST_FAKE_OPENAI_KEY"
EVAL_ENV = {**ENV_ON, KEY_ENV: "test-not-a-key-b7a"}
OPERATOR = dict(actor="operator-human-1", roles=("operator",), human=True)
REG = default_registry()
CLAIMS_ANSWER = {"claims": [
    {"text": "10x leverage turns 5% into 50%", "claim_type": "numeric", "evidence_ids": ["input.text"],
     "verification_status": "UNVERIFIED"},
    {"text": "Stocks will rise next year", "claim_type": "predictive", "evidence_ids": ["input.text"],
     "verification_status": "UNVERIFIED"}],
    "all_unverified": True, "knowledge_status": "NOT_VERIFIED_KNOWLEDGE"}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def no_socket(self, address, *a, **k):
        if isinstance(address, tuple) and address[0] in ("127.0.0.1", "localhost", "::1"):
            return _real_connect(self, address, *a, **k)  # the disposable test Postgres only
        raise AssertionError("network access attempted")

    _real_connect = socket.socket.connect
    monkeypatch.setattr(socket.socket, "connect", no_socket)


class FakeStructured:
    """In-process stand-in for the OpenAI adapter (no SDK, no network). Scripted structured answers."""

    provider_id = "openai"
    synthetic = False
    supported_operations = frozenset({Operation.TEXT, Operation.STRUCTURED, Operation.REASONING})

    def __init__(self, answers):
        self.answers, self.calls, self.requests = list(answers), 0, []

    def execute(self, request, *, timeout_s, cancel):
        self.calls += 1
        self.requests.append(request)
        a = self.answers.pop(0) if self.answers else None
        if isinstance(a, Exception):
            raise a
        return ProviderResponse(idempotency_key=request.idempotency_key, provider_id="openai",
                                model_id=request.model_id, operation=request.operation, output_json=a,
                                usage=Usage(input_units=10, output_units=5), provider_request_ref="req-fake-b7a",
                                latency_ms=12, synthetic=False)

    def health(self):
        return {}


def real_config(model="test-model") -> dict:
    d = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    d["providers"]["openai"].update(enabled=True, api_key_env=KEY_ENV)
    for p in d["purpose_routes"]:
        if p["purpose"] in ("financial_claim_extraction", "compliance_assistance"):
            p.update(model_id=model, source="OWNER_VERIFIED", verified_at="2026-12-20")
    d["rates"] = [RATE.model_dump()]
    return d


def real_gateway(db, settings, adapter) -> ProviderGateway:
    ft = FakeTime()
    gw = ProviderGateway(db, settings, mock_adapter=MockAdapter(), clock=ft.clock, sleep=ft.sleep, rand=lambda: 0.5,
                         gateway_settings=gp.GatewaySettings(registry_decision_overrides={"openai": "APPROVED"}),
                         environ=ENV_ON, rates={**synthetic_rates(), ("openai", "test-model"): RATE})
    gw.register_adapter_factory("openai", lambda: adapter, supported_operations=adapter.supported_operations)
    return gw


def count(admin_engine, sql, **params) -> int:
    with admin_engine.connect() as c:
        return int(c.execute(text(sql), params).scalar_one())


# ---- the finding: raw pydantic schemas never passed the gateway --------------------------------------------------
def test_raw_task_schema_is_refused_by_the_gateway_and_the_strict_schema_passes(db, settings):
    gw = ProviderGateway(db, settings)
    p = principal(**OPERATOR)
    spec = BRAIN_TASKS["brain_financial_claims"]
    task = ModelTask(task_kind=spec.task_kind, role_id="A15", capability_id="C096", output_model=spec.output_model)
    assert gp.schema_problem(task.json_schema()) is not None  # $defs => REQUEST_INVALID before any adapter
    assert gp.schema_problem(strict_schema(task.json_schema())) is None
    out = gw.reserve(p, p.scope, "mock", 50_000, f"b7a-raw-{uuid.uuid4()}")
    h = BudgetedHandle(gw, p, out.reservation_id, 50_000)
    r = ProviderRequest(idempotency_key=f"b7a-raw-{uuid.uuid4()}", correlation_id="c", tenant_id=T1, brand_id=B1,
                        provider_id="mock", operation=Operation.STRUCTURED, json_schema=task.json_schema(),
                        schema_name="x", messages=(Message(role="user", trusted=True,
                                                           parts=(ContentPart(kind="text", text="x"),)),))
    with pytest.raises(ProviderError) as e:
        h.execute(r)
    assert e.value.kind is ErrorKind.INVALID_REQUEST and "unsupported schema keyword" in e.value.message
    resp = GatewaySchemaHandle(h).execute(r.model_copy(update={"idempotency_key": f"b7a-ok-{uuid.uuid4()}"}))
    assert resp.synthetic and resp.output_json is not None
    gw.settle(p, out.reservation_id, h.used_units)


# ---- mock evaluation: all twelve tasks through the gateway ---------------------------------------------------
def test_mock_evaluation_runs_all_twelve_tasks_through_the_gateway(db, settings, admin_engine):
    gw = ProviderGateway(db, settings)
    p = principal(**OPERATOR)
    before = count(admin_engine, "SELECT count(*) FROM staging_usage_records")
    rep = evaluate_tasks(gw, p, registry=REG)
    assert rep.mode == "mock" and rep.status == "COMPLETED" and rep.synthetic and not rep.evidence_eligible
    assert len(rep.items) == 12 and rep.aggregate.real_provider_calls == 0 and gw.real_adapter_constructions == 0
    for i in rep.items:
        assert i.provider_id == "mock" and i.synthetic and i.requests >= 1, i.task_kind
        assert "REQUEST_INVALID" not in i.gateway_reasons, i.task_kind  # every schema now passes the gateway
        assert (i.failure_class is None) == (i.outcome == "MODEL_OUTPUT_VALID"), i.task_kind
        assert i.cost_status in ("KNOWN", "ESTIMATED") and i.latency_ms is not None
        assert {c.name for c in i.checks} >= {"provider_answer_valid", "task_semantic_checks", "output_guard_clean"}
    # every request went through the gateway ledger (synthetic), none into the staging usage ledger
    n = count(admin_engine, "SELECT count(*) FROM provider_requests WHERE correlation_id=:c AND synthetic",
              c=rep.run_id)
    assert n == rep.aggregate.requests >= 12
    assert count(admin_engine, "SELECT count(*) FROM provider_requests WHERE correlation_id=:c"
                 " AND state <> 'SUCCEEDED'", c=rep.run_id) == 0
    assert count(admin_engine, "SELECT count(*) FROM staging_usage_records") == before
    assert count(admin_engine, "SELECT count(*) FROM spend_reservations WHERE idempotency_key LIKE :k"
                 " AND state <> 'SETTLED' AND idempotency_key NOT LIKE 'pr:%'", k=f"{rep.run_id}:%") == 0


# ---- real path (fake adapter, test DB approvals only) ---------------------------------------------------------
def test_real_evaluation_settles_into_staging_usage_with_tokens_cost_variance(db, settings, admin_engine, limits,
                                                                              staging_auth):
    limits()
    fake = FakeStructured([CLAIMS_ANSWER])
    gw = real_gateway(db, settings, fake)
    rep = evaluate_tasks(gw, principal(**OPERATOR), mode="real", task_kinds=["brain_financial_claims"],
                         max_microcredits=150_000, data=real_config(), environ=EVAL_ENV, registry=REG)
    assert rep.gate_refusals == () and rep.status == "COMPLETED", rep.gate_refusals
    item = rep.items[0]
    assert item.outcome == "MODEL_OUTPUT_VALID" and item.schema_valid and item.model_id == "test-model", (item.fallback_reason, item.gateway_reasons)
    assert (item.input_units, item.output_units, item.cost_microcredits, item.cost_status) == (10, 5, 20, "KNOWN")
    assert rep.aggregate.real_provider_calls == 1 == fake.calls and gw.real_calls["openai"] == 1
    sent = fake.requests[0]
    assert "purpose" not in sent.options and sent.run_id == rep.run_id
    assert gp.schema_problem(sent.json_schema) is None and "$defs" not in json.dumps(sent.json_schema)
    recs = records(admin_engine, sent.idempotency_key)
    assert [r["kind"] for r in recs] == ["RESERVED", "SETTLED"]
    assert recs[1]["cost_microcredits"] == 20 and recs[1]["variance_microcredits"] == 20 - recs[0][
        "estimate_microcredits"] and recs[1]["billing_scope"] == "NON_BILLABLE"
    assert recs[0]["actor_id"] == "operator-human-1"


def test_real_evaluation_uncertain_charge_halts_then_is_reconciled(db, settings, admin_engine, limits, staging_auth):
    limits()
    fake = FakeStructured([None])  # 200 without structured output => RESPONSE_INVALID, charge CONFIRMED
    gw = real_gateway(db, settings, fake)
    rep = evaluate_tasks(gw, principal(**OPERATOR), mode="real",
                         task_kinds=["brain_financial_claims", "brain_compliance_assist"], max_microcredits=150_000,
                         data=real_config(), environ=EVAL_ENV, registry=REG)
    assert rep.status == "HALTED" and fake.calls == 1, rep.items  # never retried, never continued
    first, second = rep.items
    assert first.outcome == "FALLBACK" and first.failure_class == "OUTPUT_INVALID" and first.cost_status == "UNKNOWN"
    assert second.outcome == "NOT_RUN" and second.requests == 0 and second.gateway_reasons[0].startswith("RUN_HALTED")
    assert rep.aggregate.cost_status == "UNKNOWN" and rep.aggregate.cost_microcredits is None
    key = fake.requests[0].idempotency_key
    assert [r["kind"] for r in records(admin_engine, key)] == ["RESERVED", "UNCERTAIN"]
    operator = principal(**OPERATOR)
    denied = gw.reconcile(operator, key, actual_cost_microcredits=20, evidence_ref="usage-export:b7a",
                          actor=operator)
    assert denied.reason == "NOT_AUTHORIZED"  # only an independent billing_approver reconciles
    ok = gw.reconcile(operator, key, actual_cost_microcredits=20, evidence_ref="usage-export:b7a",
                      actor=principal(**BILLING))
    assert ok.reason == "RECONCILED"
    assert [r["kind"] for r in records(admin_engine, key)] == ["RESERVED", "UNCERTAIN", "RECONCILED"]


def test_real_evaluation_refused_by_shutdown_and_by_missing_authorization(db, settings, admin_engine, limits,
                                                                         resume_after):
    limits()
    fake = FakeStructured([CLAIMS_ANSWER])
    gw = real_gateway(db, settings, fake)
    rep = evaluate_tasks(gw, principal(**OPERATOR), mode="real", task_kinds=["brain_financial_claims"],
                         max_microcredits=150_000, data=real_config(), environ=EVAL_ENV, registry=REG)
    assert rep.status == "REFUSED" and "HUMAN_AUTHORIZATION_MISSING" in {g.code for g in rep.gate_refusals}
    su.shutdown(db, settings, principal(**OPERATOR), reason="b7a test stop")
    rep2 = evaluate_tasks(gw, principal(**OPERATOR), mode="real", task_kinds=["brain_financial_claims"],
                          max_microcredits=150_000, data=real_config(), environ=EVAL_ENV, registry=REG)
    assert "STAGING_SHUTDOWN" in {g.code for g in rep2.gate_refusals}
    assert fake.calls == 0 and gw.real_adapter_constructions == 0 and rep2.aggregate.real_provider_calls == 0


def test_run_ceiling_refuses_before_the_gateway(db, settings, limits, staging_auth):
    limits()
    fake = FakeStructured([CLAIMS_ANSWER])
    gw = real_gateway(db, settings, fake)
    rep = evaluate_tasks(gw, principal(**OPERATOR), mode="real", task_kinds=["brain_financial_claims"],
                         max_microcredits=10, data=real_config(), environ=EVAL_ENV, registry=REG)
    assert rep.items[0].outcome == "FALLBACK" and rep.items[0].failure_class == "SPEND_DENIED", rep.items[0]
    assert fake.calls == 0 and rep.status == "HALTED"


# ---- API --------------------------------------------------------------------------------------------------------
def _tok(actor, roles, human=False, brand=B1):
    # Mission 46: the controls hold for the whole brand, so these people are not limited to one property
    return {"actor_id": actor, "roles": list(roles), "tenant_id": T1, "brand_id": brand, "property_id": None,
            "human": human}


@pytest.fixture
def api(db, settings, monkeypatch, tmp_path):
    from brain_nexus.app import create_app
    from brain_nexus.core.authz import DevTokenAuthenticator

    monkeypatch.setenv("BN_STAGING_EVAL_DIR", str(tmp_path / "reports"))
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(TEMPLATE))
    toks = {k: secrets.token_urlsafe(24) for k in ("op", "owner", "billing", "client", "agent")}
    table = {toks["op"]: _tok("operator-human-1", ["operator"], True),
             toks["owner"]: _tok("owner-human-1", ["account_owner"], True),
             toks["billing"]: _tok("billing-human-1", ["billing_approver"], True),
             toks["client"]: _tok("client-1", ["client_viewer"]),
             toks["agent"]: _tok("agent-1", ["publisher"])}
    client = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(table)))

    def call(method, path, who="op", key=None, **kw):
        h = {"Authorization": f"Bearer {toks[who]}"}
        if key:
            h["Idempotency-Key"] = key
        return client.request(method, f"/sandbox/v1/staging-eval{path}", headers=h, **kw)

    call.reports = tmp_path / "reports"
    return call


def test_api_readiness_and_smoke_plan_report_everything_missing(api):
    assert api("GET", "/readiness", who="client").status_code == 403
    r = api("GET", "/readiness")
    assert r.status_code == 200, r.text
    body = r.json()
    codes = {m["code"] for m in body["missing"]}
    assert body["real_execution"] == "DISABLED" and body["ready_for_real_run"] is False
    assert codes >= {"REAL_EXECUTION_DISABLED", "NO_APPROVED_SPEND_CAP", "HUMAN_AUTHORIZATION_MISSING",
                     "ROUTE_OR_PRICE_UNKNOWN", "ADAPTER_DISABLED", "PROVIDER_NOT_APPROVED", "TEST_ENVIRONMENT"}
    assert len(body["purposes"]) == 10 and all(p["status"] == "PENDING_OWNER" for p in body["purposes"])
    assert len(body["tasks"]) == 12 and all(t["model_ready"] and t["model_id"] is None for t in body["tasks"])
    assert body["approved_cap_microcredits"] == 0 and body["real_calls_total"] == 0
    assert body["sdk"]["installed_version"] == "3.63.0"
    assert any("deprecated" in w for w in body["warnings"]) and "sk-" not in r.text
    plan = api("GET", "/smoke-plan").json()
    assert plan["request_count"] == 2 and plan["worst_case_status"] == "UNKNOWN" and plan["network_calls"] == 0


def test_api_evaluations_mock_real_refused_listing_and_idempotency(api):
    body = {"mode": "mock", "task_kinds": ["brain_evaluation", "brain_financial_claims"]}
    assert api("POST", "/evaluations", json=body).status_code == 400  # Idempotency-Key required
    r = api("POST", "/evaluations", key="b7a-eval-1", json=body)
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["synthetic"] and len(rep["items"]) == 2 and rep["aggregate"]["real_provider_calls"] == 0
    again = api("POST", "/evaluations", key="b7a-eval-1", json=body).json()
    assert again["report_id"] == rep["report_id"]
    assert api("POST", "/evaluations", key="b7a-eval-1", json={"mode": "mock"}).status_code == 409
    real = api("POST", "/evaluations", key="b7a-eval-2", json={"mode": "real", "max_microcredits": 5_000_000}).json()
    assert real["status"] == "REFUSED" and real["aggregate"]["requests"] == 0
    assert {"TEST_ENVIRONMENT", "NO_APPROVED_SPEND_CAP"} <= {g["code"] for g in real["gate_refusals"]}
    listed = api("GET", "/evaluations").json()["items"]
    assert {x["report_id"] for x in listed} == {rep["report_id"], real["report_id"]}
    assert api("GET", f"/evaluations/{rep['report_id']}").json()["report_id"] == rep["report_id"]
    assert api("GET", "/evaluations/ser-" + "0" * 32).status_code == 404
    assert len(list(api.reports.rglob("ser-*.json"))) == 2
    bad = api("POST", "/evaluations", key="b7a-eval-3", json={"mode": "mock", "task_kinds": ["brain_nope"]})
    assert bad.status_code == 422


def test_api_controls_keep_role_rules_and_separation(api):
    exp = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    auth = {"allowed_models": ["test-model"], "expires_at": exp, "evidence_ref": "decision-record:b7a-test"}
    r = api("POST", "/authorizations", key="b7a-a1", json=auth)  # operator is not an authorizer
    assert r.status_code == 403 and r.json()["error_code"] == "NOT_AUTHORIZED"
    far = {**auth, "expires_at": (datetime.now(timezone.utc) + timedelta(days=90)).isoformat()}
    assert api("POST", "/authorizations", who="owner", key="b7a-a2", json=far).status_code == 422
    ok = api("POST", "/authorizations", who="owner", key="b7a-a3", json=auth)
    assert ok.status_code == 200 and ok.json()["action"] == "AUTHORIZE" and ok.json()["seq"] > 0
    rv = api("POST", "/authorizations/revoke", key="b7a-a4", json={"reason": "b7a test done"})
    assert rv.status_code == 200 and rv.json()["action"] == "REVOKE"
    assert api("POST", "/shutdown", who="agent", key="b7a-s1", json={"reason": "stop"}).status_code == 200
    denied = api("POST", "/resume", key="b7a-s2", json={"reason": "go"})
    assert denied.status_code == 403
    assert api("POST", "/resume", who="owner", key="b7a-s3", json={"reason": "b7a resume"}).status_code == 200
    corr = {"corrects_seq": 1, "cost_microcredits": 1, "reason": "x", "evidence_ref": "usage-export:x"}
    assert api("POST", "/corrections", key="b7a-c1", json=corr).status_code == 403
    assert api("POST", "/shutdown", who="client", key="b7a-s4", json={"reason": "x"}).status_code == 403
    u = api("GET", "/usage")
    assert u.status_code == 200 and u.json()["billing_scope"] == "NON_BILLABLE"
