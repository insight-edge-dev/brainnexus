"""Batch 6 lane F end-to-end wiring (DB-free): contract shape, intent typing, full plans, every step through the
step input builder, finalize against a fake brain (HELD vs pending approval) and the fail-closed builder inputs.
No Postgres, no Temporal, no network, no provider.
"""

from __future__ import annotations

from contextlib import contextmanager

import pytest
from pydantic import ValidationError

from brain_nexus.agents.central_brain import b6f_pipeline as bp
from brain_nexus.agents.central_brain.b6f_params import PLATFORM, B6FParams
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    IntentKind,
    ObjectiveRequest,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.config import commercial_pending as cp
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

AS_OF = "2026-12-20T12:00:00.000Z"
T, B = "tenant-a", "brand-b6f"
SELF = "55555555-5555-4555-8555-555555555555"

DATA = {
    "W13": {"queries": [{"query": "tax saving tips", "impressions": 10, "definition": "GSC 28d",
                         "source": "synthetic"}],
            "pages_audit": [{"url": "https://own.example/a", "owned": True, "status_code": 200, "robots_allowed": True,
                             "in_sitemap": True, "source": "synthetic"}],
            "actions": [{"action_id": "a1", "kind": "change_proposal"}]},
    "W15": {"asset_intent": "informational", "target_platform": "youtube",
            "stages": [{"stage_id": "s1", "asset_ref": "a1"}], "eligible_destinations": ["d1"],
            "cta_intents": [{"cta_id": "c1", "stage_id": "s1", "destination_id": "d1",
                             "destination_intent": "informational"}],
            "allowed_hosts": ["own.example"], "ctas": [{"cta_id": "c1", "label": "Read", "url": "https://own.example/g"}]},
    "W31": {"subscription": {"plan_id": "p", "status": "active", "expires_at": "2027-01-01T00:00:00.000Z"},
            "requests": [{"request_id": "r1", "units": 1, "at": AS_OF}]},
    "W32": {"niche_config": {"niche_id": "n1"}, "lanes": [{"lane_id": "l1", "platform": "youtube", "verified": True}],
            "probes": [{"probe_id": "p1", "actor_tenant": T, "target_tenant": "tenant-b", "surface": "api",
                        "observed": "DENIED"}]},
    "W33": {"metrics": [{"metric_id": "m1", "value": 1.0, "observed_status": "GREEN", "visibility": "public"}],
            "actions": [{"action_id": "x1", "target_brand_id": B}]},
    "W34": {"decisions": [{"decision_id": "d1", "mapped_to": ["W34"], "rollback_tested": True}],
            "gates": [{"gate": "T47", "checklist": ["staging_p0"],
                       "evidence": [{"item": "staging_p0", "ref": "x", "kind": "synthetic", "synthetic": True}]}]},
}


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


class FakeRT:
    def __init__(self, tools):
        self.tools, self.used = set(tools), []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        raise AssertionError("no provider use expected")


class FakeBrain:
    def __init__(self, reg):
        self.inserts: list = []
        self.registry = reg
        log = self.inserts

        class Conn:
            def execute(self, stmt, params=None):
                log.append(params)

        class DB:
            @contextmanager
            def scoped(self, t, b=None):
                yield Conn()

        self.db = DB()


def _req(wf, data=None):
    params = B6FParams.model_validate({"workflow": wf, wf.lower(): data if data is not None else DATA[wf]})
    return ObjectiveRequest(objective=f"{wf} evidence run for brand {B}", brand_id=B, platform=PLATFORM[wf],
                            channel_id=PLATFORM[wf], format=wf.lower(), b6f=params)


def _ctx(reg, req):
    items = [ContextItem(key="channel", status=ContextStatus.AVAILABLE, value={"channels": []}, source="config",
                         trust=Trust.SYSTEM),
             ContextItem(key="brand_policy", status=ContextStatus.AVAILABLE, value={"version": 0, "rules": []},
                         source="db", trust=Trust.SYSTEM)]
    for it in bp.b6f_context(FakeBrain(reg), None, req):
        items.append(it.model_copy(update={"value": {"utc": AS_OF}}) if it.key == "as_of" else it)
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id=T, brand_id=B, property_id=None),
                            actor_id="user:ops", items=tuple(items), missing=(), policies=())


def _run(reg, wf, data=None):
    req = _req(wf, data)
    ctx = _ctx(reg, req)
    plan = Planner(reg).plan(normalize(req), ctx)
    assert plan.workflow_id == wf and validate_plan(plan, reg).valid, validate_plan(plan, reg).errors
    prior: dict = {}
    for s in plan.steps:
        assert s.disposition is StepDisposition.EXECUTE
        impl = reg.implementation(s.role_id, s.capability_id, wf)
        rt = FakeRT(impl.tools)
        res = impl.handler(rt, impl.input_model.model_validate(bp.step_inputs(plan, s, ctx, prior, SELF)))
        assert set(rt.used) <= set(s.allowed_tools)
        prior[s.step_id] = res.output.model_dump(mode="json")
    brain = FakeBrain(reg)
    row = {"execution_id": SELF, "tenant_id": T, "brand_id": B, "property_id": None, "actor_id": "user:ops",
           "objective": req.model_dump(mode="json")}
    st, fields, _ = bp.finalize_b6f(brain, row, plan, prior)
    return plan, prior, st, fields, brain


def test_contract_shape_and_platform_binding():
    with pytest.raises(ValidationError):  # another workflow's input
        B6FParams.model_validate({"workflow": "W31", "w32": DATA["W32"]})
    with pytest.raises(ValidationError):  # wrong platform
        ObjectiveRequest(objective="x run", brand_id=B, platform="seo", channel_id="seo",
                         b6f=B6FParams.model_validate({"workflow": "W31", "w31": DATA["W31"]}))
    with pytest.raises(ValidationError):  # platform reserved for lane F requests
        ObjectiveRequest(objective="x run", brand_id=B, platform="commercial", channel_id="commercial")
    with pytest.raises(ValidationError):  # plans/caps are never accepted from a request
        B6FParams.model_validate({"workflow": "W31", "w31": {**DATA["W31"], "plan_catalog": {"x": 1}}})
    assert normalize(_req("W13")).intent.intent is IntentKind.SEO_DIAGNOSTICS


@pytest.mark.parametrize("wf,expected,code", [
    ("W13", "HELD", "HUMAN_GATE_HELD"),  # step 5 action scope always needs an independent human
    ("W15", "HELD", "HUMAN_GATE_HELD"),  # no verified destination / consent basis / link rules in the sandbox
    ("W31", "HELD", "PENDING_OWNER"),  # plans, gateway and invoice policy PENDING_OWNER
    ("W34", "HELD", "HUMAN_GATE_HELD"),  # T19/T47/T50/T51/T48 stay PENDING
])
def test_held_workflows_never_write_an_approval(reg, wf, expected, code):
    plan, prior, st, fields, brain = _run(reg, wf)
    assert st == expected and fields["failure"]["code"] == code and brain.inserts == []
    res = fields["result"]
    assert res["applied"] is False and res["published"] is False and res["acceptance_evidence"] is False
    if wf == "W34":
        assert res["gates_pending"] == ["T19", "T47", "T50", "T51", "T48"]
        gate_rows = [r for o in res["steps"][1:5] for r in o["rows"] if "gate_status" in r]
        assert len(gate_rows) == 4 and all(r["gate_status"] == "PENDING" and not r["release_authorized"]
                                           for r in gate_rows)
        assert any(r.get("status") == "REJECTED_SYNTHETIC" for r in res["steps"][2]["rows"])


@pytest.mark.parametrize("wf", ["W32", "W33"])
def test_clean_runs_await_an_independent_approval(reg, wf):
    plan, prior, st, fields, brain = _run(reg, wf)
    assert st == "AWAITING_APPROVAL" and brain.inserts and brain.inserts[0]["h"] == fields["result"]["payload_sha256"]
    assert brain.inserts[0]["au"] == "user:ops"  # author = requester; the approver must be someone else


def test_w32_cross_tenant_leak_is_p0_and_held(reg):
    data = {**DATA["W32"], "probes": [{**DATA["W32"]["probes"][0], "observed": "ALLOWED"}]}
    _, _, st, fields, brain = _run(reg, "W32", data)
    assert st == "HELD" and fields["failure"]["code"] == "P0_OPEN" and brain.inserts == []


def _seen(step, state="GOOD"):
    return {"step": step, "what": f"question {step}", "state": state, "text": "an answer"}


@pytest.mark.parametrize("wf", ["W31", "W32"])
def test_what_the_server_read_is_judged_and_never_typed(reg, wf):
    for states, expected, code in ((("GOOD",) * 3, "SANDBOX_CALCULATED", None), (("GOOD", "UNKNOWN", "PROBLEM"), "NOT_GREEN", None),
                                   (("GOOD", "URGENT", "GOOD"), "P0_OPEN", "P0_OPEN")):
        data = {"from_records": True, "recorded": [_seen(i, s) for i, s in enumerate(states, 1)]}
        _, _, st, fields, brain = _run(reg, wf, data)
        assert fields["result"]["status"] == expected and bool(brain.inserts) is (code is None)
        assert (st, (fields.get("failure") or {}).get("code")) == ("HELD" if code else "AWAITING_APPROVAL", code)
    _, _, st, fields, _ = _run(reg, wf, {"from_records": True, "recorded": [_seen(1), _seen(3)]})  # a step without an answer is not green
    assert st == "HELD" and "nothing was read" in fields["failure"]["message"]
    with pytest.raises(ValidationError):
        B6FParams.model_validate({"workflow": wf, wf.lower(): {**DATA[wf], "recorded": [_seen(1)]}})
    with pytest.raises(ValidationError):
        B6FParams.model_validate({"workflow": "W32", "w32": {}})


def test_w33_actor_scope_is_the_authenticated_scope(reg):
    data = {**DATA["W33"], "actions": [{"action_id": "x1", "target_brand_id": "brand-other"}]}
    _, prior, _, _, _ = _run(reg, "W33", data)
    assert [r["decision"] for r in prior["s1"]["rows"] if "action_id" in r] == ["DENIED"]


def test_commercial_config_comes_from_config_only(reg):
    assert cp.PLAN_CATALOG is None and cp.PAYMENT_GATEWAY is None and cp.INVOICE_POLICY is None
    ctx = _ctx(reg, _req("W31"))
    cfg = ctx.get("commercial_config")
    assert cfg is not None and cfg.trust is Trust.SYSTEM and set(cfg.value.values()) == {None}


def test_tampered_chain_holds(reg):
    plan, prior, _, _, _ = _run(reg, "W32")
    bad = {**prior, "s2": {**prior["s2"], "findings": ["edited"]}}
    st, f, _ = bp.finalize_b6f(FakeBrain(reg), {"execution_id": SELF, "tenant_id": T, "brand_id": B,
                                                "property_id": None, "actor_id": "u"}, plan, bad)
    assert st == "HELD" and "hash chain" in f["failure"]["message"]
