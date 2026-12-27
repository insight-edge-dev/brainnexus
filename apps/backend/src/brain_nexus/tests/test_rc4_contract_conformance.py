"""RC4 contract conformance for K02-K24 (task T04; Mission 41 lane S8; sandbox).

The schemas ``packages/schemas/k02_*`` ... ``k24_*`` and ``rc4_contract_field_map.json`` are PROPOSED (L00 contract
review pending); they are rendered from ``brain_nexus.core.rc4_contracts``. For every contract with an RC4 field list
(three have none: two stay open at component / view level, and the API boundary contract is covered by the OpenAPI
document) this module checks that

* the field map covers exactly the RC4 field list (no field invented, none dropped), each entry with an honest
  status: MAPPED (implementing attribute + schema path of the declared JSON type), PROJECTED (the stored data the read
  model ``core.rc4_projection`` takes it from), NO_SOURCE or NOT_APPLICABLE (reason); MISSING is empty since Mission 44;
* a MISSING field is not silently present at the top level of the schema;
* the exported schema files and the map are current (byte-identical to a fresh render);
* the REAL producer's output validates against the contract model and carries every mapped path;
* the contract model refuses a missing required field, a wrong type and an unknown field.

DB-free, except the K03, K07, K19, K20, K21 and K22 producers, which write to the disposable test database (brand
``brand-s8-rc4``, inserted here; a fresh client organization for K21). No provider, network or publication is used.
"""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError
from sqlalchemy import text

from brain_nexus.agents.central_brain import credit_ledger as cl
from brain_nexus.agents.central_brain import factory_pipeline as fp
from brain_nexus.agents.central_brain import skills_b7e_w25 as w25
from brain_nexus.agents.central_brain import skills_guardian as sg
from brain_nexus.agents.central_brain import skills_research as sr
from brain_nexus.agents.central_brain import skills_thinktank as st
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.engine import StepEngine, StepRequest
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.agents.central_brain.skills_analytics import ScopeRef
from brain_nexus.analytics.native_b8e import DisabledNativeAnalytics, NativeMetric, SyntheticNativeAnalytics
from brain_nexus.analytics.watchdog import detector, incident, notify
from brain_nexus.analytics.watchdog import registry as wd_registry
from brain_nexus.analytics.watchdog.store import WatchdogStore
from brain_nexus.app import create_app
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.connectors.source_connectors import readiness_rows
from brain_nexus.core import rc4_contracts as rc
from brain_nexus.core.authz import DevTokenAuthenticator, Principal
from brain_nexus.core.clients import ClientStore, operator_tenant
from brain_nexus.core.contracts import Scope, format_utc
from brain_nexus.core.identity_store import DbMembershipStore
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.sandbox.watchdog_router import read_watchdog_state
from brain_nexus.tests import test_cb_analytics_skills as h_analytics
from brain_nexus.tests import test_cb_factory_skills as h_factory
from brain_nexus.tests import test_cb_handoff_skills as h_handoff
from brain_nexus.tests import test_cb_prompt_skills as h_prompt
from brain_nexus.tests import test_cb_research_skills as h_research
from brain_nexus.tests import test_cb_security_skills as h_security
from brain_nexus.tests import test_cb_thinktank_skills as h_thinktank
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, principal
from brain_nexus.tests.media_b6_fixtures import wav_bytes
from brain_nexus.workflows.activities import ContentActivities
from brain_nexus.workflows.types import ContentTaskInput

REPO = Path(__file__).resolve().parents[5]
SCHEMAS = REPO / "packages" / "schemas"
CONTRACTS = sorted(rc.CONTRACT_SPECS)
BS8 = "brand-s8-rc4"
ISSUER = "https://idp.s8-conformance.invalid"
ED = secrets.token_urlsafe(32)
TABLE = {**TOKEN_TABLE, ED: {"actor_id": "actor-s8-editor", "roles": ["brand_editor"], "tenant_id": T1,
                             "brand_id": BS8}}
T0 = 1_800_000_000_000  # fixed synthetic watchdog clock (ms)
DB_CONTRACTS = frozenset({"K03", "K07", "K19", "K20", "K21", "K22"})


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


@pytest.fixture(scope="module")
def s8_brand(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand S8 (RC4 contract conformance)')"
                       " ON CONFLICT DO NOTHING"), {"b": BS8, "t": T1})
    return BS8


# ---- helpers: schema navigation ---------------------------------------------------------------------------------
def _schema(contract: str) -> dict[str, Any]:
    return json.loads((SCHEMAS / f"{rc.CONTRACT_SPECS[contract].stem}.schema.json").read_text(encoding="utf-8"))


def _deref(schema: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
    while "$ref" in node:
        ref = node["$ref"]
        assert ref.startswith("#/$defs/"), ref
        node = schema["$defs"][ref.removeprefix("#/$defs/")]
    return node


def _json_type(v: Any) -> str:
    return {bool: "boolean", int: "integer", float: "number", str: "string", type(None): "null"}[type(v)]


def _types(schema: dict[str, Any], node: dict[str, Any]) -> set[str]:
    node = _deref(schema, node)
    if "anyOf" in node:
        return set().union(*(_types(schema, n) for n in node["anyOf"]))
    t = node.get("type")
    if t:
        return set(t) if isinstance(t, list) else {t}
    if "const" in node:
        return {_json_type(node["const"])}
    if "enum" in node:
        return {_json_type(v) for v in node["enum"]}
    return {"object"} if "properties" in node else set()


def _object(schema: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
    node = _deref(schema, node)
    if "anyOf" in node:
        objs = [n for n in (_deref(schema, x) for x in node["anyOf"]) if "properties" in n]
        assert len(objs) == 1, node
        return objs[0]
    return node


def _resolve(schema: dict[str, Any], path: str) -> dict[str, Any]:
    if path == "$":
        return schema
    node: dict[str, Any] = schema
    for part in path.split("."):
        props = _object(schema, node).get("properties", {})
        assert part in props, f"schema path {path!r}: {part!r} is not a property"
        node = props[part]
    return node


def _values(schema: dict[str, Any], node: dict[str, Any]) -> list[Any]:
    node = _deref(schema, node)
    return list(node["enum"]) if "enum" in node else [node["const"]] if "const" in node else []


def _get(payload: dict[str, Any], path: str) -> Any:
    if path == "$":
        return payload
    cur: Any = payload
    for part in path.split("."):
        assert isinstance(cur, dict) and part in cur, f"producer output lacks the mapped path {path!r}"
        cur = cur[part]
    return cur


def _wire(row: Any) -> dict[str, Any]:
    """A database row as JSON values (the contract record form)."""
    def conv(v: Any) -> Any:
        if isinstance(v, datetime):
            return format_utc(v)
        if isinstance(v, date):
            return v.isoformat()
        if isinstance(v, uuid.UUID):
            return str(v)
        if isinstance(v, Decimal):
            return format(v, "f")
        if isinstance(v, (list, tuple)):
            return [conv(x) for x in v]
        return v
    return {k: conv(v) for k, v in dict(row).items()}


def _rows(admin_engine, sql: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    with admin_engine.connect() as c:
        return [_wire(r) for r in c.execute(text(sql), params).mappings()]


class _RT:
    """Tool-allowlisted runtime for a DB-free handler call (no provider)."""

    def __init__(self, tools):
        self.tools, self.used = set(tools), []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        raise AssertionError("no provider use expected")


# ---- real producers (one or more payloads each) -----------------------------------------------------------------
class _Env:
    def __init__(self, request, reg, tmp_path: Path):
        self.request, self.reg, self.tmp = request, reg, tmp_path

    def fx(self, name: str) -> Any:
        return self.request.getfixturevalue(name)


def _k02(env: _Env) -> list[dict[str, Any]]:
    plan, prior, held = h_handoff._run_chain(env.reg, h_handoff._w20_items())  # through the pipeline's input builder
    assert held is None
    issued = prior[plan.steps[0].step_id]["passport"]
    direct = h_handoff._passport().output.passport.model_dump(mode="json")
    return [issued, direct]


def _k03(env: _Env) -> list[dict[str, Any]]:
    db, admin = env.fx("db"), env.fx("admin_engine")
    env.fx("s8_brand")
    ed = principal(actor="s8-editor", roles=("brand_editor",), brand=BS8, prop=None, human=True)
    mem = BrandMemory(db)
    first = mem.add_knowledge(ed, BS8, kind="knowledge", title="S8 conformance note",
                              content=f"conformance fixture {uuid.uuid4().hex}", source_ref="fixture:s8-conformance",
                              tags=("s8",))
    second = mem.add_knowledge(ed, BS8, kind="knowledge", title="S8 conformance note",
                               content=f"revised fixture {uuid.uuid4().hex}", source_ref="fixture:s8-conformance",
                               supersedes=first)
    rows = _rows(admin, "SELECT * FROM memory_items WHERE item_id IN (:a, :b) ORDER BY version",
                 {"a": first, "b": second})
    assert [r["version"] for r in rows] == [1, 2] and rows[1]["supersedes"] == str(first)
    for r in rows:
        assert r.pop("embedding") is not None  # the derived vector column is not part of the record
    return rows


def _k04(env: _Env) -> list[dict[str, Any]]:
    workflow = next(iter(sr.W03_IMPLEMENTATIONS[0].workflows))
    req = h_research._req(workflow, sources=h_research.TWO,
                          signals=[h_research.sig("v", evidence=[h_research.ev("n1", "s-news")])],
                          audience=[h_research.aud("ok", "v")])
    _, prior = h_research._chain(env.reg, req)
    opportunities = next(v["opportunities"] for v in prior.values() if "opportunities" in v)
    assert opportunities
    return opportunities


def _k05(env: _Env) -> list[dict[str, Any]]:
    store = LocalAssetStore(env.tmp / "media")
    asset = store.put("tenant-s8", BS8, wav_bytes(0.05), Provenance(source="synthetic", license_status="SYNTHETIC",
                                                                   license_evidence_ref="fixture:s8", synthetic=True))
    return [asset.model_dump(mode="json")]


def _k06(env: _Env) -> list[dict[str, Any]]:
    req = h_factory._req()
    ctx = h_factory._ctx(req)
    plan = Planner(env.reg).plan(normalize(req), ctx)
    engine = StepEngine(env.reg, gateway=None)  # type: ignore[arg-type]  # no provider: uses_provider=False
    prior: dict[str, Any] = {}
    out = []
    for s in plan.steps:
        by_role = {x.role_id: prior.get(x.step_id) for x in plan.steps}
        inputs = fp.w22_inputs(plan, (s.role_id, s.capability_id), ctx, by_role, env.reg)
        res = engine.execute(StepRequest(execution_id="e-s8", correlation_id="c-s8", scope=ctx.scope, plan=plan,
                                         step=s, inputs=inputs, attempt=1, worker_id="s8-conformance")).result
        prior[s.step_id] = res.output
        out.append(res.model_dump(mode="json"))
        if res.status is ResultStatus.HELD:
            break
    return out


def _k07(env: _Env) -> list[dict[str, Any]]:
    db, settings, admin = env.fx("db"), env.fx("settings"), env.fx("admin_engine")
    env.fx("s8_brand")
    task = f"s8-task-{uuid.uuid4().hex[:12]}"
    out = ContentActivities(ProviderGateway(db, settings)).request_approval(
        ContentTaskInput(task_id=task, tenant_id=T1, brand_id=BS8, property_id=None, actor_id="s8-author",
                         brief="RC4 conformance fixture", idempotency_key=f"idem-{task}"), "d" * 64)
    rows = _rows(admin, "SELECT * FROM approvals WHERE approval_id = :a", {"a": uuid.UUID(out.approval_id)})
    assert len(rows) == 1 and rows[0]["decision"] == "PENDING" and rows[0]["subject_ref"] == f"task:{task}"
    return rows


def _k08(env: _Env) -> list[dict[str, Any]]:
    raw = h_analytics._raw([h_analytics.obs("v", value=100), h_analytics.obs("m", metric="shares", value=None)])
    facts = h_analytics._facts(raw).facts
    assert {f.status for f in facts} == {"RECORDED", "MISSING"}
    return [f.model_dump(mode="json") for f in facts]


def _k09(env: _Env) -> list[dict[str, Any]]:
    _, cand, ev, gov = h_prompt._good_chain(env.reg)
    return [h_prompt._release(env.reg, cand, ev, gov).output.model_dump(mode="json")]


def _k10(env: _Env) -> list[dict[str, Any]]:
    role = next(i.role_id for i in st.THINKTANK_IMPLEMENTATIONS if i.handler is st.session_record)
    return [h_thinktank._chain_to(role)[role].output.model_dump(mode="json")]


def _k11(env: _Env) -> list[dict[str, Any]]:
    proposed = h_security._grant(env.reg).output.model_dump(mode="json")
    denied = h_security._grant(env.reg, requester="agent:s8").output.model_dump(mode="json")
    assert (proposed["grant"]["decision"], denied["grant"]["decision"]) == ("PROPOSED", "DENY")
    return [proposed, denied]


def _k15(env: _Env) -> list[dict[str, Any]]:
    return readiness_rows()


def _k16(env: _Env) -> list[dict[str, Any]]:
    m = NativeMetric(metric="views", value=None, definition="platform-defined view count", synthetic=True)
    return [DisabledNativeAnalytics().snapshot("tenant-s8", BS8, "youtube").model_dump(mode="json"),
            SyntheticNativeAnalytics("tenant-s8", BS8, {"youtube": (m,)}).snapshot("tenant-s8", BS8, "youtube")
            .model_dump(mode="json")]


def _watchdog(tmp: Path) -> tuple[Path, WatchdogStore]:
    path = tmp / "wd" / "watchdog.sqlite"
    store = WatchdogStore(path)
    svc = wd_registry.ExpectedService.from_config({
        "service_id": "backend-api", "target": "http://127.0.0.1:9/healthz", "cadence_s": 10, "grace_s": 5,
        "start_delay_s": 0, "owner_role": "guardian on-call (named owner PENDING)", "severity": "SEV1",
        "scope": "global", "escalation": ["lane lead (PENDING)"], "ack_timeout_s": 60})
    wd_registry.register(store, svc, actor="s8-config", now_ms=T0)
    opened = detector.evaluate(store, [notify.MockSink("s8")], T0 + 60_000)  # no heartbeat: an incident opens
    assert len(opened) == 1 and opened[0]["opened"]
    return path, store


def _k17(env: _Env) -> list[dict[str, Any]]:
    _, store = _watchdog(env.tmp)
    return incident.incidents(store)


def _k18(env: _Env) -> list[dict[str, Any]]:
    impl = next(i for i in sg.W28_IMPLEMENTATIONS if i.handler is sg.asset_inventory)
    inp = sg.AssetInput(scope=ScopeRef(tenant_id="tenant-s8", brand_id=BS8), as_of="2026-12-24T00:00:00.000Z",
                        assets=(sg.Asset(asset_id="d1", kind="domain", expires_at="2027-06-01T00:00:00.000Z",
                                         status_observed="active"),
                                sg.Asset(asset_id="d2", kind="domain", expires_at="2026-12-01T00:00:00.000Z",
                                         renewal_evidence_ref="renewal:s8"),
                                sg.Asset(asset_id="c1", kind="certificate")))
    rows = impl.handler(_RT(impl.tools), inp).output.rows
    assert {r.status for r in rows} == {"ACTIVE", "BLOCKED_EXPIRED", "FLAGGED_UNKNOWN"}
    return [r.model_dump(mode="json") for r in rows]


def _k19(env: _Env) -> list[dict[str, Any]]:
    db, settings, admin = env.fx("db"), env.fx("settings"), env.fx("admin_engine")
    env.fx("s8_brand")
    client = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))
    req = f"s8-req-{uuid.uuid4().hex[:10]}"
    ids = []
    for line, outcome, qty in (("l1", "SUCCEEDED", "12.5"), ("l2", "FAILED", "0")):  # a meter of its own: no price card of another test applies
        body = {"provider_id": "mock", "request_id": req, "line_id": line, "meter": "s8_units", "unit": "unit",
                "quantity": qty, "outcome": outcome, "execution_id": "77777777-7777-4777-8777-777777777777",
                "task_id": "s8-task", "asset_sha256": "b" * 64, "source": "SYNTHETIC", "synthetic": True,
                "occurred_at": "2026-12-20T10:00:00.000Z"}
        r = client.post("/sandbox/v1/usage/records", json=body,
                        headers={"Authorization": f"Bearer {ED}", "Idempotency-Key": f"idem-{uuid.uuid4()}"})
        assert r.status_code == 201, r.text
        ids.append(r.json()["usage_record_id"])
    rows = _rows(admin, "SELECT * FROM usage_records WHERE usage_record_id IN (:a, :b) ORDER BY line_id",
                 {"a": ids[0], "b": ids[1]})
    assert [r["outcome"] for r in rows] == ["SUCCEEDED", "FAILED"]
    return rows


def _k20(env: _Env) -> list[dict[str, Any]]:
    db, admin = env.fx("db"), env.fx("admin_engine")
    env.fx("s8_brand")
    tag = uuid.uuid4().hex[:10]
    keys = (cl.op_key(BS8, f"g-{tag}", "grant"), cl.op_key(BS8, f"r-{tag}", "reserve"))
    with db.scoped(T1, BS8) as conn:
        assert cl.grant(conn, T1, BS8, 1000, keys[0], "s8-actor")["decision"] == "GRANTED"
    with db.scoped(T1, BS8) as conn:
        assert cl.reserve(conn, T1, BS8, 10, keys[1], "s8-actor",
                          execution_id=str(uuid.uuid4()))["decision"] == "RESERVED"
    rows = _rows(admin, "SELECT * FROM credit_ledger_entries WHERE tenant_id = :t AND idempotency_key IN (:g, :r)"
                 " ORDER BY created_at, kind", {"t": T1, "g": keys[0], "r": keys[1]})
    assert sorted(r["kind"] for r in rows) == ["grant", "reserve"]
    return rows


def _k21(env: _Env) -> list[dict[str, Any]]:
    db, settings, admin = env.fx("db"), env.fx("settings"), env.fx("admin_engine")
    padmin = Principal(actor_id="s8-platform-admin", roles=frozenset({"platform_admin"}), human=True,
                       scope=Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None))
    tid = f"s8c-{uuid.uuid4().hex[:10]}"
    out = ClientStore(db, settings).create(padmin, {"tenant_id": tid, "display_name": "S8 conformance client",
                                                    "credit_allocation_microcredits": 500})
    rows = _rows(admin, "SELECT * FROM client_entitlements WHERE tenant_id = :t", {"t": tid})
    assert len(rows) == 1 and out["entitlements"]["tenant_id"] == tid
    return [out["entitlements"], *rows]


def _k22(env: _Env) -> list[dict[str, Any]]:
    db, admin = env.fx("db"), env.fx("admin_engine")
    env.fx("s8_brand")
    store = DbMembershipStore(db)
    ids = []
    for n in range(2):
        sub = f"s8-{uuid.uuid4().hex[:10]}"
        m = store.grant(issuer=ISSUER, subject=sub, actor_id=f"actor-{sub}", tenant_id=T1, brand_id=BS8,
                        property_id=None, roles=("client_viewer",), kind="client", human=True,
                        created_by="s8-platform-admin")
        ids.append(uuid.UUID(m.membership_id))
    assert store.revoke(str(ids[1]), tenant_id=T1, by="s8-platform-admin")
    rows = _rows(admin, "SELECT * FROM tenant_memberships WHERE membership_id IN (:a, :b)", {"a": ids[0], "b": ids[1]})
    assert sorted(r["active"] for r in rows) == [False, True]
    return rows


def _k23(env: _Env) -> list[dict[str, Any]]:
    path, _ = _watchdog(env.tmp)
    live = read_watchdog_state(str(path), T0 + 61_000)
    assert live["open_incidents"] and live["active_freezes"]
    return [live, read_watchdog_state(None, T0)]


def _k24(env: _Env) -> list[dict[str, Any]]:
    impl = next(i for i in w25.B7E_W25_IMPLEMENTATIONS if i.handler is w25.go_no_go_request)
    steps = [{"step": i, "capability_id": "c", "status": "PREPARED_PENDING_REVIEW", "holds": 0, "findings": 0}
             for i in range(1, 6)]
    inp = w25.GoNoGoInput.model_validate({"scope": {"tenant_id": "tenant-s8", "brand_id": BS8, "property_id": None},
                                          "steps": steps, "rollback_ref": "rollback:s8", "prior_sha256": None})
    out = impl.handler(_RT(impl.tools), inp).output
    assert out.gate_evidence is False and out.status == "HELD"  # never gate evidence, never a GO
    return [out.model_dump(mode="json")]


PRODUCERS: dict[str, Callable[[_Env], list[dict[str, Any]]]] = {
    "K02": _k02, "K03": _k03, "K04": _k04, "K05": _k05, "K06": _k06, "K07": _k07, "K08": _k08, "K09": _k09,
    "K10": _k10, "K11": _k11, "K15": _k15, "K16": _k16, "K17": _k17, "K18": _k18, "K19": _k19, "K20": _k20,
    "K21": _k21, "K22": _k22, "K23": _k23, "K24": _k24,
}


# ---- registry and field map ---------------------------------------------------------------------------------------
def test_every_contract_from_k02_to_k24_is_accounted_for():
    expected = {f"K{n:02d}" for n in range(2, 25)}
    covered = set(rc.CONTRACT_SPECS) | set(rc.NO_FIELD_LIST) | set(rc.COVERED_ELSEWHERE)
    assert covered == expected and set(PRODUCERS) == set(rc.CONTRACT_SPECS)
    assert not set(rc.CONTRACT_SPECS) & (set(rc.NO_FIELD_LIST) | set(rc.COVERED_ELSEWHERE))
    assert set(rc.RC4_FIELDS) == set(rc.CONTRACT_SPECS)
    for k in ("K17", "K18", "K19", "K20", "K21", "K22", "K23", "K24"):  # one shared envelope; typed payload fields
        assert rc.RC4_FIELDS[k] == rc.V4_ENVELOPE and rc.V501_PAYLOAD[k]
    stems = {p.name.removesuffix(".schema.json") for p in SCHEMAS.glob("k[0-9][0-9]_*.schema.json")}
    assert stems == set(rc.RC4_CONTRACT_MODELS) | {"k01_envelope"}  # no stray contract schema


def test_exported_files_are_current_and_labelled_proposed():
    for stem in rc.RC4_CONTRACT_MODELS:
        rendered = json.dumps(rc.rc4_contract_schema(stem), indent=2, sort_keys=True) + "\n"
        assert (SCHEMAS / f"{stem}.schema.json").read_text(encoding="utf-8") == rendered, stem
    fmap = json.dumps(rc.render_field_map(), indent=2, sort_keys=True) + "\n"
    assert (SCHEMAS / "rc4_contract_field_map.json").read_text(encoding="utf-8") == fmap
    m = json.loads(fmap)
    assert "PROPOSED" in m["$comment"] and "L00" in m["$comment"]
    assert set(m["contracts"]) == {f"K{n:02d}" for n in range(2, 25)}
    for k in (*rc.NO_FIELD_LIST, *rc.COVERED_ELSEWHERE):
        assert m["contracts"][k]["schema"] is None and m["contracts"][k]["rc4_field_list"] is False
    assert all(m["contracts"][k]["remaining"] for k in rc.NO_FIELD_LIST)
    assert all(m["contracts"][k]["covered_by"] == "packages/contracts/openapi.json" for k in rc.COVERED_ELSEWHERE)
    assert {(e["contract"], e["tier"], e["field"]) for e in m["fields"]} == {
        (k, t, f) for k in rc.CONTRACT_SPECS for t, f in rc.rc4_field_list(k)}


@pytest.mark.parametrize("contract", CONTRACTS)
def test_field_map_covers_exactly_the_rc4_field_list(contract):
    entries = rc.field_entries(contract)
    got = [(e["tier"], e["field"]) for e in entries]
    assert len(got) == len(set(got)), "a field is mapped twice"
    assert set(got) == set(rc.rc4_field_list(contract)), "the map adds or drops an RC4 field"
    for e in entries:
        assert e["status"] in (rc.MAPPED, rc.PROJECTED, rc.NO_SOURCE, rc.NOT_APPLICABLE), (e["field"], "has no answer")
        assert e["source"].startswith(rc.RC4_TREE if e["tier"] != "payload" else rc.V501_CONTRACTS)
        if e["status"] == rc.MAPPED:
            assert e["implemented_by"] and e["schema_paths"] and e["types"]
        else:
            assert "implemented_by" not in e and "schema_paths" not in e
        assert (e["status"] == rc.PROJECTED) == bool(e.get("projected_from"))
        assert (e["status"] == rc.NO_SOURCE) == bool(e.get("reason"))
        if e["status"] == rc.NOT_APPLICABLE:
            assert e.get("note"), "NOT_APPLICABLE needs its reason"
    summary = rc.render_field_map()["contracts"][contract]
    assert summary["counts"]["rc4_fields"] == len(entries)
    assert summary["counts"][rc.MISSING] == len(summary["missing"]) == sum(e["status"] == rc.MISSING for e in entries)


@pytest.mark.parametrize("contract", CONTRACTS)
def test_schema_structure_matches_the_field_map(contract):
    schema = _schema(contract)
    spec = rc.CONTRACT_SPECS[contract]
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert "PROPOSED" in schema["$comment"] and "L00" in schema["$comment"] and contract in schema["$comment"]
    assert schema["type"] == "object" and schema["additionalProperties"] is False  # closed record
    assert rc.closed(spec.model)
    assert set(schema.get("required", [])) <= set(schema["properties"])
    entries = rc.field_entries(contract)
    mapped_roots = {p.split(".")[0] for e in entries if e["status"] == rc.MAPPED for p in e["schema_paths"]}
    for e in entries:
        if e["status"] == rc.MAPPED:
            nodes = [_resolve(schema, p) for p in e["schema_paths"]]
            assert _types(schema, nodes[0]) == set(e["types"]), (e["field"], _types(schema, nodes[0]))
            if "schema_value" in e:
                assert e["schema_value"] in _values(schema, nodes[0]), e
        elif e["tier"] != "state":
            # a field reported MISSING / NOT_APPLICABLE must not be present under its own name, unless that property
            # already implements another RC4 field (same name, other meaning: documented in the note)
            assert e["field"] not in schema["properties"] or e["field"] in mapped_roots, e


def test_task_states_map_to_result_status_values():
    schema = _schema("K06")
    node = _resolve(schema, "status")
    entries = {e["field"]: e for e in rc.field_entries("K06") if e["tier"] == "state"}
    assert list(entries) == list(rc.RC4_STATES["K06"])
    mapped = {k: e["schema_value"] for k, e in entries.items() if e["status"] == rc.MAPPED}
    assert set(mapped.values()) <= set(_values(schema, node))
    assert len(set(mapped.values())) == len(mapped)  # one RC4 state per result status, never merged


# ---- real producers -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("contract", CONTRACTS)
def test_real_producer_output_conforms(contract, reg, tmp_path, request):
    payloads = PRODUCERS[contract](_Env(request, reg, tmp_path))
    assert payloads, "the producer returned nothing"
    model: type[BaseModel] = rc.CONTRACT_SPECS[contract].model
    schema = _schema(contract)
    entries = [e for e in rc.field_entries(contract) if e["status"] == rc.MAPPED and e["tier"] != "state"]
    for p in payloads:
        model.model_validate(p)
        assert set(p) <= set(schema["properties"]), set(p) - set(schema["properties"])
        for e in entries:
            for path in e["schema_paths"]:
                _get(p, path)
    _refuses_invalid(model, schema, payloads[0])


@pytest.mark.parametrize("contract", sorted(DB_CONTRACTS))
def test_the_read_model_completes_the_stored_record(contract, reg, tmp_path, request, db):
    """The rows the real producers have just stored, read back with every RC4 field: a value or a reason."""
    from brain_nexus.core import rc4_projection as rp

    rows = PRODUCERS[contract](_Env(request, reg, tmp_path))
    tenant = rows[0]["tenant_id"]
    brand = rows[0]["brand_id"] if contract in ("K03", "K20") else None  # row security shows these to their own brand only
    with db.scoped(tenant, brand) as conn:
        got = rp.records(conn, tenant, brand, contract, limit=100)
    ident = {"K03": "item_id", "K07": "approval_id", "K19": "usage_record_id", "K20": "transaction_id", "K21": "tenant_id",
             "K22": "membership_id"}[contract]
    mine = {r[ident]: next(g for g in got if g["record_ref"].endswith(r[ident])) for r in rows}
    for g in mine.values():
        check_projection(contract, g)
    first = mine[rows[0][ident]]
    if contract == "K07":
        assert first["fields"]["approval_timestamp"] is None and first["not_known"]["approval_timestamp"] == "nobody has decided yet"
    if contract == "K19":
        assert first["fields"]["payload"]["quantity_microunits"] == 12_500_000 and first["fields"]["payload"]["outcome"] == "success"
        assert first["fields"]["payload"]["native_cost_microunits"] is None and "rate-card" in first["not_known"]["native_cost_microunits"]
    if contract == "K20":
        assert {g["fields"]["payload"]["reservation_microcredits"] for g in mine.values()} == {None, 10}
    if contract == "K22":
        assert sorted(g["fields"]["payload"]["revoked"] for g in mine.values()) == [False, True]


def check_projection(contract: str, g: dict[str, Any]) -> None:
    fields = {k: v for k, v in g["fields"].items() if k != "payload"}
    payload = g["fields"].get("payload", {})
    names = {(t, f) for t, f in rc.rc4_field_list(contract) if t != "state" and f != "payload"}
    assert {("field", k) for k in fields} | {("payload", k) for k in payload} == names
    empty = {k for d in (fields, payload) for k, v in d.items() if v is None}
    assert empty == set(g["not_known"]) and all(len(w) > 10 for w in g["not_known"].values()), g["not_known"]
    json.dumps(g)  # plain JSON values only
    if contract == "K06":
        assert g["state"] in rc.RC4_STATES["K06"]


def _refuses_invalid(model: type[BaseModel], schema: dict[str, Any], payload: dict[str, Any]) -> None:
    required = schema.get("required", [])
    assert required
    with pytest.raises(ValidationError):
        model.model_validate({k: v for k, v in payload.items() if k != required[0]})
    plain = next(k for k in required if _types(schema, schema["properties"][k]) == {"string"})
    with pytest.raises(ValidationError):
        model.model_validate({**payload, plain: 12345})
    with pytest.raises(ValidationError):
        model.model_validate({**payload, "s8_unknown_field": "x"})


def test_k02_hold_placeholder_is_not_a_context_passport():
    res = h_handoff._passport(subject={**h_handoff.SUBJECT, "found": False})
    assert res.status is ResultStatus.HELD
    with pytest.raises(ValidationError):  # no subject: the HOLD placeholder never passes as an issued passport
        rc.K02ContextPassport.model_validate(res.output.passport.model_dump(mode="json"))


def test_k06_results_use_mapped_states(reg, tmp_path, request):
    statuses = {r["status"] for r in _k06(_Env(request, reg, tmp_path))}
    mapped = {e["schema_value"] for e in rc.field_entries("K06") if e["tier"] == "state" and e["status"] == rc.MAPPED}
    assert statuses and statuses <= mapped


def test_k20_ledger_mirror_refuses_real_credits():
    entry = {"transaction_id": str(uuid.uuid4()), "tenant_id": T1, "brand_id": BS8, "wallet_id": str(uuid.uuid4()),
             "reservation_id": None, "kind": "grant", "idempotency_key": "k", "granted_delta": 1, "available_delta": 1,
             "reserved_delta": 0, "consumed_delta": 0, "reason": "r", "actor_id": "a", "execution_id": None,
             "synthetic": True, "created_at": "2026-12-24T00:00:00.000Z"}
    rc.K20CreditLedgerEntry.model_validate(entry)
    with pytest.raises(ValidationError):  # credits are synthetic only (the table CHECK agrees)
        rc.K20CreditLedgerEntry.model_validate({**entry, "synthetic": False})


def test_k19_quantity_is_a_decimal_string_or_unknown():
    line = {"usage_record_id": "ur-" + "0" * 24, "tenant_id": T1, "brand_id": BS8, "property_id": None,
            "provider_id": "mock", "request_id": "r", "line_id": "l", "meter": "units", "unit": "unit",
            "quantity": "12.500000", "outcome": "SUCCEEDED", "execution_id": "e", "task_id": None, "step_id": None,
            "role_id": None, "capability_id": None, "asset_sha256": None, "reservation_id": None, "source": "SYNTHETIC",
            "synthetic": True, "occurred_at": "2026-12-20T10:00:00.000Z", "record_sha256": "0" * 64,
            "recorded_by": "a", "created_at": "2026-12-20T10:00:00.000Z"}
    rc.K19UsageRecord.model_validate(line)
    rc.K19UsageRecord.model_validate({**line, "quantity": None})  # UNKNOWN, never a zero
    for bad in ("1e3", "-1", "1.1234567", 12):
        with pytest.raises(ValidationError):
            rc.K19UsageRecord.model_validate({**line, "quantity": bad})
    assert "quantity" in rc.K19UsageRecord.model_json_schema()["required"]  # present, possibly null
