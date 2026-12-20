"""Batch 7 lane E: W25 launch gate & production readiness (DB-free). Every step handler, the full plan through the
step input builder and finalize against a fake brain, the fail-closed facts, the pinned task/ADR ids (W34) and the
W15 registry inputs. No Postgres, no Temporal, no network, no provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from brain_nexus.agents.central_brain import b6f_pipeline as bp
from brain_nexus.agents.central_brain import skills_b7e_w25 as w
from brain_nexus.agents.central_brain.b6f_params import B6FParams
from brain_nexus.agents.central_brain.contracts import IntentKind, ObjectiveRequest, StepDisposition
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, validate_plan
from brain_nexus.config.settings import load_settings
from brain_nexus.tests.test_cb_b6f_pipeline import AS_OF, SELF, B, T, FakeBrain, FakeRT, _ctx
from brain_nexus.tests.test_cb_b6f_pipeline import reg  # noqa: F401  (fixture)

REPO = Path(__file__).resolve().parents[5]
SCOPE = {"tenant_id": T, "brand_id": B, "property_id": None}

W25 = {
    "launch_lanes": ["W06", "W25", "W99"],
    "security_tests": [{"test_id": "s-access", "area": "access", "result": "PASS", "evidence_kind": "ci_log",
                        "ref": "ci:backend"},
                       {"test_id": "s-iso", "area": "tenant_isolation", "result": "PASS", "evidence_kind": "ci_log"},
                       {"test_id": "s-cred", "area": "credentials", "result": "NOT_RUN", "evidence_kind": "manual"},
                       {"test_id": "s-data", "area": "data_use", "result": "PASS", "evidence_kind": "synthetic"}],
    "drills": [{"drill_id": "d1", "kind": "rollback", "result": "PASS", "environment": "sandbox",
                "evidence_kind": "synthetic"}],
    "metrics": [{"metric_id": "m1", "value": 10, "source": "first_party", "observed_at": AS_OF},
                {"metric_id": "m2", "value": None, "source": "none", "fallback": "manual export weekly"}],
    "rights": [{"asset_id": "a1", "right_kind": "music", "rights_ref": "licence:pending"}],
    "data_uses": [{"use_id": "u1", "kind": "prompt_context"}],
    "requested_platforms": ["youtube", "instagram"],
    "activation_phases": [{"feature": "youtube drafts", "phase": "P0", "owner": "ops"},
                          {"feature": "shorts", "phase": "P2", "experimental": True}],
    "rollback_ref": "docs/operations/ROLLBACK.md",
    "canary": {"route_id": "r1", "platform": "youtube", "asset_ref": "asset-1",
               "exit_criteria": ["no critical errors for 24h"], "rollback_ref": "rb-1"},
}


class SettingsBrain(FakeBrain):
    def __init__(self, reg):
        super().__init__(reg)
        self.settings = load_settings()


def _req(data=None):
    params = B6FParams.model_validate({"workflow": "W25", "w25": data if data is not None else W25})
    return ObjectiveRequest(objective=f"W25 readiness for brand {B}", brand_id=B, platform="release",
                            channel_id="release", format="w25", b6f=params)


def _run(reg, data=None):
    req = _req(data)
    from brain_nexus.agents.central_brain.contracts import ContextItem, ContextStatus, ExecutionContext, Trust
    from brain_nexus.core.contracts import Scope

    items = [ContextItem(key="channel", status=ContextStatus.AVAILABLE, value={"channels": []}, source="config",
                         trust=Trust.SYSTEM),
             ContextItem(key="brand_policy", status=ContextStatus.AVAILABLE, value={"version": 0, "rules": []},
                         source="db", trust=Trust.SYSTEM)]

    class P:
        scope = Scope(tenant_id=T, brand_id=B, property_id=None)

    for it in bp.b6f_context(SettingsBrain(reg), P(), req):
        items.append(it.model_copy(update={"value": {"utc": AS_OF}}) if it.key == "as_of" else it)
    ctx = ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id=T, brand_id=B, property_id=None),
                           actor_id="user:ops", items=tuple(items), missing=(), policies=())
    plan = Planner(reg).plan(normalize(req), ctx)
    assert plan.workflow_id == "W25" and validate_plan(plan, reg).valid, validate_plan(plan, reg).errors
    prior: dict = {}
    for s in plan.steps:
        assert s.disposition is StepDisposition.EXECUTE
        impl = reg.implementation(s.role_id, s.capability_id, "W25")
        rt = FakeRT(impl.tools)
        res = impl.handler(rt, impl.input_model.model_validate(bp.step_inputs(plan, s, ctx, prior, SELF)))
        assert set(rt.used) <= set(s.allowed_tools)
        prior[s.step_id] = res.output.model_dump(mode="json")
    brain = SettingsBrain(reg)
    row = {"execution_id": SELF, "tenant_id": T, "brand_id": B, "property_id": None, "actor_id": "user:ops",
           "objective": req.model_dump(mode="json")}
    st, fields, _ = bp.finalize_b6f(brain, row, plan, prior)
    return plan, prior, st, fields, brain


def _h(fn, inp_model, body):
    impl = next(i for i in w.B7E_W25_IMPLEMENTATIONS if i.handler is fn)
    return fn(FakeRT(impl.tools), inp_model.model_validate({"scope": SCOPE, **body})).output


# ---- handlers (acceptance tests referenced by the registry) -------------------------------------------
def test_s1_coverage_blocks_lane_with_p0_gap():
    lanes = [{"workflow_id": "W01", "known": True, "mappings": [
        {"role_id": "A01", "capability_id": "O01", "priority": "P0", "implemented": True, "tested": True,
         "executable": True},
        {"role_id": "A02", "capability_id": "C001", "priority": "P0", "implemented": False, "tested": False,
         "executable": False}]},
        {"workflow_id": "W02", "known": True, "mappings": [
            {"role_id": "A05", "capability_id": "C003", "priority": "P2", "implemented": False, "tested": False,
             "executable": False}]},
        {"workflow_id": "W77", "known": False}]
    out = _h(w.coverage_matrix, w.CoverageInput, {"lanes": lanes})
    rows = {r["workflow_id"]: r for r in out.rows}
    assert rows["W01"]["blocked"] and rows["W01"]["critical_gaps"] == 1
    assert not rows["W02"]["blocked"] and rows["W02"]["gaps"] == 1  # optional gap documented, lane not blocked
    assert rows["W77"]["blocked"] and all(r.get("independent_validation", "PENDING") == "PENDING" for r in out.rows)
    assert out.status == "HELD" and out.gate_evidence is False and out.synthetic is True


def test_s2_security_weak_rls_and_failed_test_are_p0():
    base = {"db_facts_available": True, "tables": [{"table": "tasks", "rls": True, "forced": True}],
            "role_superuser": False, "role_bypassrls": False, "prior_sha256": None,
            "tests": [{"test_id": a, "area": a, "result": "PASS", "evidence_kind": "ci_log"} for a in
                      ("access", "tenant_isolation", "credentials", "data_use")]}
    ok = _h(w.security_report, w.SecurityInput, base)
    assert ok.status == "PREPARED_PENDING_REVIEW" and not ok.holds
    weak = _h(w.security_report, w.SecurityInput, {**base, "tables": [{"table": "x", "rls": True, "forced": False}]})
    assert weak.status == "P0_OPEN"
    failed = _h(w.security_report, w.SecurityInput, {**base, "tests": [
        {**base["tests"][0], "result": "FAIL"}, *base["tests"][1:]]})
    assert failed.status == "P0_OPEN"
    bypass = _h(w.security_report, w.SecurityInput, {**base, "role_bypassrls": True})
    assert bypass.status == "P0_OPEN"
    unknown = _h(w.security_report, w.SecurityInput, {**base, "db_facts_available": False, "tables": []})
    assert unknown.status == "HELD" and "not verified" in unknown.holds[0]


def test_s3_recovery_production_drill_is_p0_and_missing_drills_hold():
    drills = [{"drill_id": k, "kind": k, "result": "PASS", "environment": "sandbox", "evidence_kind": "ci_log"}
              for k in ("fault_restart", "duplicate_publish", "rate_limit", "backup_restore", "alert", "rollback")]
    ok = _h(w.recovery_evidence, w.RecoveryInput, {"drills": drills, "revision_head": "h", "revision_current": "h",
                                                   "prior_sha256": None})
    assert ok.status == "PREPARED_PENDING_REVIEW"
    prod = _h(w.recovery_evidence, w.RecoveryInput, {"drills": [{**drills[0], "environment": "production"},
                                                                *drills[1:]], "revision_head": "h",
                                                     "revision_current": "h", "prior_sha256": None})
    assert prod.status == "P0_OPEN"
    side = _h(w.recovery_evidence, w.RecoveryInput, {"drills": [{**drills[0], "real_side_effect": True}],
                                                     "revision_head": "h", "revision_current": None,
                                                     "prior_sha256": None})
    assert side.status == "P0_OPEN" and any("no passing drill" in h for h in side.holds)
    assert any("revision unknown" in f for f in side.findings)


def test_s4_metric_invented_and_mislabelled_rejected():
    out = _h(w.metric_integrity, w.MetricInput, {"as_of": AS_OF, "prior_sha256": None, "metrics": [
        {"metric_id": "invented", "value": 5, "source": "none"},
        {"metric_id": "est", "value": 5, "source": "estimated", "shown_as_verified": True, "observed_at": AS_OF},
        {"metric_id": "gap", "value": None, "source": "native"},
        {"metric_id": "gap2", "value": None, "source": "native", "fallback": "manual export"},
        {"metric_id": "ok", "value": 5, "source": "native", "observed_at": AS_OF}]})
    st = {r["metric_id"]: r["status"] for r in out.rows}
    assert st == {"invented": "REJECTED_INVENTED", "est": "REJECTED_MISLABELLED", "gap": "INCOMPLETE",
                  "gap2": "INCOMPLETE_DOCUMENTED", "ok": "RECORDED"}
    assert out.status == "HELD" and out.holds == ("gap: incomplete source without a documented fallback",)
    assert next(r for r in out.rows if r["metric_id"] == "ok")["verified"] is True


def test_s5_compliance_vetoes_and_never_assumes_rights():
    base = {"known_platforms": ["youtube", "instagram"], "planning_scope": ["youtube"],
            "live_publishing_enabled": False, "prior_sha256": None}
    out = _h(w.compliance_readiness, w.ComplianceInput, {
        **base, "requested_platforms": ["youtube", "instagram"],
        "rights": [{"asset_id": "a1", "right_kind": "music", "rights_ref": "lic-1"}],
        "data_uses": [{"use_id": "u1", "kind": "cross_brand_memory"},
                      {"use_id": "u2", "kind": "client_data_to_provider"}]})
    decision = next(r for r in out.rows if "decision" in r and "production_rights_assumed" in r)
    assert decision["decision"] == "VETO" and decision["production_rights_assumed"] is False
    assert sum(h.startswith("VETO") for h in out.holds) == 3
    assert next(r for r in out.rows if r.get("asset_id") == "a1")["production_right"] is False
    clean = _h(w.compliance_readiness, w.ComplianceInput, {**base, "requested_platforms": ["youtube"]})
    assert clean.status == "HELD" and "independent human compliance review" in clean.holds[-1]


def test_s6_go_no_go_is_a_request_never_a_go():
    steps = [{"step": i, "capability_id": "c", "status": "PREPARED_PENDING_REVIEW", "holds": 0, "findings": 0}
             for i in range(1, 6)]
    out = _h(w.go_no_go_request, w.GoNoGoInput, {"steps": steps, "rollback_ref": "rb", "prior_sha256": None})
    req = out.rows[-1]
    assert req["recommendation"] == "READY_FOR_INDEPENDENT_T47_REVIEW"
    assert req["go_recorded"] is False and req["human_approval_ref"] is None and req["signed"] is False
    assert [a["status"] for a in req["required_approvals"]] == ["PENDING"] * 4
    assert out.status == "HELD" and out.holds == (w.T50_HOLD,)
    p0 = _h(w.go_no_go_request, w.GoNoGoInput, {"steps": [{**steps[0], "status": "P0_OPEN"}, *steps[1:]],
                                                "prior_sha256": None})
    assert p0.rows[-1]["recommendation"] == "NO_GO" and any("rollback" in f for f in p0.findings)


def test_s7_canary_is_blocked_plan_only():
    canary = {"route_id": "r", "platform": "youtube", "asset_ref": "a", "exit_criteria": ["guaranteed traffic 10k"],
              "targets": 3}
    out = _h(w.canary_plan, w.CanaryInput, {"canary": canary, "planning_scope": ["youtube"], "prior_sha256": None})
    assert out.status == "BLOCKED" and out.holds == (w.T51_HOLD,)
    rec = out.rows[-1]
    assert rec["canary_enabled"] is False and rec["receipts"] == [] and rec["active_feature_flags"] == []
    assert rec["release_record"] == "NOT_CREATED"
    assert any("exactly one canary" in f for f in out.findings) and any("guaranteed" in f for f in out.findings)
    assert any("rollback" in f for f in out.findings)


# ---- end to end through the builder -----------------------------------------------------------------
def test_w25_intent_and_platform():
    assert normalize(_req()).intent.intent is IntentKind.LAUNCH_READINESS


def test_w25_full_run_ends_held_and_never_writes_an_approval(reg):  # noqa: F811
    plan, prior, st, fields, brain = _run(reg)
    assert [s.capability_id for s in sorted(plan.steps, key=lambda s: s.workflow_step_index)] == [
        "C042", "O46", "O47", "C050", "O41", "O01", "C045"]
    assert st == "HELD" and fields["failure"]["code"] == "HUMAN_GATE_HELD" and brain.inserts == []
    res = fields["result"]
    assert res["gates_pending"] == ["T19", "T47", "T50", "T51"] and res["acceptance_evidence"] is False
    assert res["published"] is False and res["applied"] is False
    steps = res["steps"]
    lanes = {r["workflow_id"]: r for r in steps[0]["rows"]}
    assert lanes["W99"]["known"] is False and lanes["W25"]["covered"] == lanes["W25"]["mapped"] == 7
    assert steps[1]["status"] == "HELD"  # fake DB: catalog facts unavailable -> fail closed
    assert steps[5]["rows"][-1]["go_recorded"] is False and steps[6]["status"] == "BLOCKED"
    assert "first hold" in res["payload"] and "Held for an independent named human" in res["payload"]


def test_w25_p0_ends_held_with_p0_code(reg):  # noqa: F811
    data = {**W25, "drills": [{**W25["drills"][0], "environment": "production"}]}
    _, _, st, fields, _ = _run(reg, data)
    assert st == "HELD" and fields["failure"]["code"] == "P0_OPEN"


def test_w25_facts_come_from_registry_settings_and_repo(reg):  # noqa: F811
    req = _req()
    items = {i.key: i for i in bp.b6f_context(SettingsBrain(reg), None, req)}
    assert items["w25_platforms"].value["live_publishing_enabled"] is False
    assert items["w25_db"].value["available"] is False  # no tenant scope -> nothing read
    heads = bp.migration_heads()
    assert len(heads) == 1 and items["w25_migrations"].value["head"] == heads[0]


# ---- W34 pinned ids and W15 registry inputs ---------------------------------------------------------
def test_pinned_task_and_adr_ids_match_the_sources():
    csv = (REPO / "docs/h0/TASK_ALLOCATION.csv").read_text(encoding="utf-8").splitlines()[1:]
    assert tuple(line.split(",", 1)[0] for line in csv if line) == bp.H0_TASK_IDS
    import re

    adrs = sorted(set(re.findall(r"ADR-\d{4}", (REPO / "DECISIONS.md").read_text(encoding="utf-8"))))
    assert tuple(adrs) == bp.ADR_IDS


def test_w34_task_and_adr_ids_are_not_orphans(reg):  # noqa: F811
    from brain_nexus.tests.test_cb_b6f_pipeline import _run as run_b6f

    data = {"decisions": [{"decision_id": "d1", "mapped_to": ["T47", "ADR-0017", "W34"], "rollback_tested": True},
                          {"decision_id": "d2", "mapped_to": ["T99"], "rollback_tested": True}],
            "gates": [{"gate": "T19", "checklist": ["x"]}]}
    _, prior, _, _, _ = run_b6f(reg, "W34", data)
    rows = {r["decision_id"]: r for r in prior["s1"]["rows"]}
    assert rows["d1"]["closed_in_preparation"] is True and rows["d2"]["problems"] == ["orphan ids ['T99']"]


def test_w15_registry_facts_drive_steps_4_to_6(reg):  # noqa: F811
    from brain_nexus.agents.central_brain.contracts import ContextItem, ContextStatus, Trust
    from brain_nexus.tests.test_cb_b6f_pipeline import DATA
    from brain_nexus.tests.test_cb_b6f_pipeline import _req as req_b6f

    req = req_b6f("W15")
    ctx = _ctx(reg, req)
    url = DATA["W15"]["ctas"][0]["url"]
    plat = DATA["W15"]["target_platform"]
    facts = {"available": True, "destinations": {url: {"entry_id": "e1", "regulated": False}},
             "consent": {"entry_id": "e2", "basis": "consent", "purpose": "campaign measurement"},
             "link_rule": {"entry_id": "e3", "links_allowed": True}}
    items = tuple(i for i in ctx.items if i.key != "registry_facts") + (
        ContextItem(key="registry_facts", status=ContextStatus.AVAILABLE, value=facts, source="test",
                    trust=Trust.SYSTEM),)
    ctx = ctx.model_copy(update={"items": items})
    plan = Planner(reg).plan(normalize(req), ctx)
    prior: dict = {}
    for s in plan.steps:
        impl = reg.implementation(s.role_id, s.capability_id, "W15")
        out = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(
            bp.step_inputs(plan, s, ctx, prior, SELF))).output
        prior[s.step_id] = out.model_dump(mode="json")
    by = {s.workflow_step_index: prior[s.step_id] for s in plan.steps}
    assert plat and by[4]["rows"][0]["decision"] == "APPROVAL_PROPOSED" and by[4]["holds"] == []
    assert by[5]["holds"] == []
    assert by[6]["rows"][0]["decision"] == "REFERENCE_LOCKED" and by[6]["holds"] == []
    assert by[6]["rows"][0]["submitted"] is False
