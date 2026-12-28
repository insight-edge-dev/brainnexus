"""Central Brain W04 (permitted manual data fallback): source permission, manual evidence validation,
coverage against the metric definition registry, approved source snapshot, then planning, the full chain
through the service input builder and finalize against a fake brain. Pure tests (no DB, no network)."""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from brain_nexus.agents.central_brain import evidence_pipeline as ep
from brain_nexus.agents.central_brain import skills_evidence as se
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ManualEvidenceParams,
    ManualObservationIn,
    ObjectiveRequest,
    ResultStatus,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, PlanningRefused, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

AS_OF = "2026-12-19T12:00:00Z"
W0, W1 = "2026-12-08", "2026-12-14"
READ = "2026-12-15T09:00Z"
CHANNEL = {"channel_id": "b-youtube-1", "platform": "youtube", "planning_scope": True, "live_enabled": False,
           "state": "PLANNING_SCOPE_LIVE_OFF"}


class FakeRT:
    def __init__(self, tools):
        self.tools, self.used = set(tools), []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        raise AssertionError("no provider use expected")


def _rt(cap):
    return FakeRT(next(i.tools for i in se.EVIDENCE_IMPLEMENTATIONS if i.capability_id == cap))


def _perm(**over):
    base = dict(platform="youtube", channel_id="b-youtube-1", channel_state=CHANNEL, access_reason="connector_missing",
                method="native_ui_export", collector_role="account_owner", purposes=("reporting", "ai_analysis"),
                restricted=False, ai_permission="allowed", requested_metrics=("views", "subscribers", "impression_ctr", "watch_time_hours"),
                window_start=W0, window_end=W1, as_of=AS_OF)
    base.update(over)
    return se.source_permission(_rt("C046"), se.PermissionInput(**base))


def _obs(i, metric, value, ws=W0, we=W1, at=READ):
    return se.Observation(obs_id=f"o{i}", metric=metric, value=value, window_start=ws, window_end=we, observed_at=at)


OBS = (_obs(1, "views", 1520), _obs(2, "subscribers", 340), _obs(3, "impression_ctr", None),
       _obs(4, "watch_time_hours", 41.5))


def _evidence(perm, obs=OBS):
    return se.manual_fallback(_rt("C047"), se.EvidenceInput(
        permission=perm, observations=obs, source_description="channel analytics, exported by the owner",
        window_start=W0, window_end=W1, as_of=AS_OF))


def _coverage(perm, ev):
    return se.coverage_update(_rt("C048"), se.CoverageInput(permission=perm, evidence=ev, window_start=W0,
                                                            window_end=W1))


def _snapshot(perm, ev, cov):
    return se.source_snapshot(_rt("C035"), se.SnapshotInput(permission=perm, evidence=ev, coverage=cov,
                                                            brand_id="b", channel_id="b-youtube-1"))


# ---- 1. A42 C046 (W04 variant) ---------------------------------------------------------------------
def test_permission_allows_registered_method_and_writes_instruction():
    r = _perm(requested_metrics=("views", "subscribers", "followers_unique_total"))
    o = r.output
    assert r.status is ResultStatus.COMPLETED and o.decision == "ALLOW"
    assert o.fields == ("views", "subscribers")
    assert o.denied_fields == ({"field": "followers_unique_total",
                                "reason": "not in the metric definition registry (no invented metrics)"},)
    assert o.method_description and "never enter 0 for missing" in o.instruction
    assert o.transformation == "aggregate_by_definition" and o.ai_use_permitted is True
    assert o.retention_days == 0 and o.expires_at is None  # retention was not an authorized purpose
    assert o.gates == se.W04_GATES and len(o.permission_sha256) == 64
    kept = _perm(purposes=("reporting", "retention")).output
    assert kept.retention_days == se.RETENTION_DAYS and kept.expires_at.startswith("2027-03-19")


def test_permission_blocks_scrape_api_policy_and_holds_independent_source():
    for method, words in (("scrape", "scraping is not a permitted method"),
                          ("api_export", "cannot be filed as manual evidence")):
        r = _perm(method=method)
        assert r.status is ResultStatus.HELD and r.output.decision == "BLOCK" and r.output.instruction is None
        assert words in r.warnings[0]
    held = _perm(method="independent_source")
    assert held.output.decision == "HOLD" and "human must review" in held.warnings[0]
    wa = _perm(platform="whatsapp", method="native_ui_export", requested_metrics=("views",))
    assert wa.output.decision == "BLOCK" and "not permitted for whatsapp" in wa.warnings[0]
    off = _perm(policy_rules=({"rule": "platform_disabled", "platform": "youtube"},), policy_version=3)
    assert off.output.decision == "BLOCK" and "disabled by brand policy v3" in off.warnings[0]
    out = _perm(channel_state={**CHANNEL, "planning_scope": False})
    assert out.output.decision == "BLOCK"
    assert _perm(window_start=W1, window_end=W0).output.decision == "BLOCK"
    assert _perm(requested_metrics=("made_up_metric",)).output.decision == "BLOCK"


def test_permission_separates_purposes_for_restricted_data():
    o = _perm(restricted=True).output
    assert o.decision == "ALLOW" and o.allowed_purposes == ("reporting",)
    assert o.denied_purposes == ({"purpose": "ai_analysis", "reason": "restricted data is never AI-eligible"},)
    assert o.ai_use_permitted is False and o.transformation == "none" and "restricted" in o.instruction
    by_reason = _perm(access_reason="restricted").output
    assert by_reason.restricted is True and by_reason.ai_use_permitted is False
    for answer, why in (("unknown", "nobody recorded whether AI may use this source, so it may not"), ("refused", "the source does not allow AI use")):
        o = _perm(ai_permission=answer).output
        assert (o.decision, o.allowed_purposes, o.ai_use_permitted) == ("ALLOW", ("reporting",), False)
        assert o.denied_purposes == ({"purpose": "ai_analysis", "reason": why},)
    assert se.PermissionInput.model_fields["ai_permission"].default == "unknown"
    no_report = _perm(purposes=("ai_analysis",))
    assert no_report.output.decision == "HOLD"


# ---- 2. A09 C047 Manual fallback -------------------------------------------------------------------
def test_manual_fallback_labels_and_keeps_missing_null():
    perm = _perm().output
    r = _evidence(perm)
    o = r.output
    assert r.status is ResultStatus.COMPLETED and all(o.checks.values())
    assert o.counts == {"ACCEPTED": 3, "MISSING": 1, "STALE": 0, "REJECTED": 0, "CONFLICT": 0}
    miss = next(c for c in o.observations if c.metric == "impression_ctr")
    assert miss.status == "MISSING" and miss.value is None  # never zero
    for c in o.observations:
        assert c.provenance["source_kind"] == "MANUAL" and c.provenance["live_api"] is False
        assert c.provenance["full_market"] is False and c.provenance["observed_at"] == c.observed_at
    assert o.label == "Manual observation: not live API data, not full-market data"
    assert o.permission_sha256 == perm.permission_sha256 and len(o.evidence_sha256) == 64


def test_manual_fallback_stale_conflict_and_invalid_rows():
    perm = _perm().output
    obs = (_obs(1, "views", 1520), _obs(2, "views", 1600),  # same window, different values -> conflict
           _obs(3, "subscribers", 340, at="2026-12-01T09:00Z", ws="2026-11-24", we="2026-11-30"),  # outside window
           _obs(4, "subscribers", 340, at="2026-12-14T09:00Z", ws=W0, we=W1),  # read before the window ended
           _obs(5, "watch_time_hours", 41.5, at="2026-12-20T09:00Z"),  # in the future
           _obs(6, "subscribers", 340.5),  # a count must be whole
           _obs(7, "impression_ctr", 4.2),  # ratio entered as percent
           _obs(8, "made_up", 1),  # not an authorized field
           _obs(9, "watch_time_hours", 41.5, at="2026-12-10T09:00Z", ws="2026-12-08", we="2026-12-09"))  # stale
    o = _evidence(perm, obs).output
    st = {c.obs_id: c.status for c in o.observations}
    assert st == {"o1": "CONFLICT", "o2": "CONFLICT", "o3": "REJECTED", "o4": "REJECTED", "o5": "REJECTED",
                  "o6": "REJECTED", "o7": "REJECTED", "o8": "REJECTED", "o9": "STALE"}
    assert o.conflict_tickets[0]["obs_ids"] == ["o1", "o2"] and o.refresh_tickets[0]["obs_id"] == "o9"
    r = _evidence(perm, obs)
    assert r.status is ResultStatus.HELD and "nothing to snapshot" in r.warnings[0]
    dup = _evidence(perm, (_obs(1, "views", 1520), _obs(2, "views", 1520))).output
    assert [c.status for c in dup.observations] == ["ACCEPTED", "REJECTED"]


def test_manual_fallback_refuses_without_allow():
    blocked = _perm(method="scrape").output
    with pytest.raises(PermissionError):
        _evidence(blocked)


# ---- 3. A38 C048 Metric definition registry --------------------------------------------------------
def test_coverage_missing_not_zero_and_no_sub_window_sums():
    perm = _perm().output
    obs = (_obs(1, "views", 1520), _obs(2, "subscribers", 300, ws=W0, we="2026-12-10"),  # fresh, sub-window
           _obs(3, "impression_ctr", None))
    ev = _evidence(perm, obs).output
    r = _coverage(perm, ev)
    o = r.output
    assert r.status is ResultStatus.COMPLETED and all(o.checks.values())
    rows = {x.metric: x for x in o.rows}
    assert rows["views"].status == "COVERED_MANUAL" and rows["views"].value == 1520
    assert rows["subscribers"].status == "MISSING" and rows["subscribers"].value is None  # sub-window only
    assert "never summed or averaged" in rows["subscribers"].reason
    assert rows["impression_ctr"].status == "MISSING" and rows["impression_ctr"].value is None
    assert rows["impressions"].status == "NOT_REQUESTED"
    assert rows["impression_ctr"].definition["denominator"] == "impressions"
    assert rows["subscribers"].definition["people"] is True
    assert o.coverage_ratio == round(1 / 4, 3)  # views covered of 4 requested
    assert "not comparable with other platforms" in o.comparability and o.refresh_due.startswith("2026-12-22")
    other = _evidence(_perm(purposes=("reporting",)).output, OBS).output
    with pytest.raises(ValueError):  # evidence of another permission record
        _coverage(perm, other)


# ---- 4. A48 C035 (W04 variant) snapshot -----------------------------------------------------------
def test_snapshot_excludes_restricted_from_ai_index_and_holds():
    perm = _perm().output
    ev = _evidence(perm).output
    cov = _coverage(perm, ev).output
    r = _snapshot(perm, ev, cov)
    o = r.output
    assert r.status is ResultStatus.NEEDS_REVIEW and o.decision == "HOLD_FOR_HUMAN_APPROVAL" and all(o.checks.values())
    assert o.ai_index["eligible"] is True and o.ai_index["written"] is False
    assert o.hashes == {"permission": perm.permission_sha256, "evidence": ev.evidence_sha256,
                        "coverage": cov.coverage_sha256}
    assert [e["metric"] for e in o.entries] == ["subscribers", "views", "watch_time_hours", "impression_ctr"]
    assert next(e for e in o.entries if e["metric"] == "impression_ctr")["value"] is None
    rp = _perm(restricted=True).output
    rev = _evidence(rp).output
    rs = _snapshot(rp, rev, _coverage(rp, rev).output).output
    assert rs.ai_index["eligible"] is False and "restricted data" in rs.ai_index["reason"]
    with pytest.raises(ValueError):  # broken chain
        _snapshot(perm, ev, _coverage(rp, rev).output)


# ---- W04 planning, chain and finalize --------------------------------------------------------------
@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _params(**over):
    base = dict(access_reason="connector_missing", method="native_ui_export", collector_role="account_owner",
                purposes=("reporting",), source_description="Channel analytics <b>export</b>", window_start=W0,
                window_end=W1, observations=(
                    ManualObservationIn(metric="views", value=1520, window_start=W0, window_end=W1, observed_at=READ),
                    ManualObservationIn(metric="subscribers", value=None, window_start=W0, window_end=W1,
                                        observed_at=READ, note="not shown on the screen")))
    base.update(over)
    return ManualEvidenceParams(**base)


def _req(platform="youtube", **over):
    return ObjectiveRequest(objective="File permitted manual evidence for channel b-youtube-1", brand_id="b",
                            platform=platform, channel_id="b-youtube-1", format="evidence",
                            manual_evidence=_params(**over))


def _ctx(req, channel=CHANNEL, policy=None):
    items = (ContextItem(key="channel", status=ContextStatus.AVAILABLE, value=channel, source="config",
                         trust=Trust.SYSTEM),
             ContextItem(key="brand_policy", status=ContextStatus.AVAILABLE,
                         value=policy or {"version": 0, "rules": []}, source="db", trust=Trust.SYSTEM),
             *ep.evidence_context(None, None, req, as_of=AS_OF))  # type: ignore[arg-type]
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id="t", brand_id="b", property_id=None),
                            actor_id="user:editor", items=items, missing=(), policies=())


def test_w04_plan_routes_four_executable_steps(reg):
    req = _req()
    plan = Planner(reg).plan(normalize(req), _ctx(req))
    assert plan.workflow_id == "W04" and validate_plan(plan, reg).valid
    assert [(s.role_id, s.capability_id) for s in plan.steps] == [("A42", "C046"), ("A09", "C047"),
                                                                  ("A38", "C048"), ("A48", "C035")]
    assert all(s.disposition is StepDisposition.EXECUTE for s in plan.steps)
    assert plan.approval.level == "sandbox_review" and "creator cannot approve itself (R16-02)" in plan.approval.reasons
    a42 = plan.steps[0].routing
    assert any(r.capability_id == "C037" and "not W04" in r.reason for r in a42.rejected)  # W14-only variant
    off = {"version": 2, "rules": [{"rule": "platform_disabled", "platform": "youtube"}]}
    with pytest.raises(PlanningRefused) as e:
        Planner(reg).plan(normalize(req), _ctx(req, policy=off))
    assert e.value.code == "PLATFORM_DISABLED_BY_POLICY"
    with pytest.raises(ValueError):  # one structured mode at a time
        ObjectiveRequest(objective="x" * 5, brand_id="b", platform="youtube", channel_id="c", portfolio=None,
                         calendar_entry_id="e1", manual_evidence=_params())


class FakeConn:
    def __init__(self, log):
        self.log = log

    def execute(self, stmt, params=None):
        self.log.append(params)


class FakeBrain:
    def __init__(self):
        self.inserts: list = []
        log = self.inserts

        class DB:
            @contextmanager
            def scoped(self, t, b=None):
                yield FakeConn(log)

        self.db = DB()


def _chain(reg, req):
    ctx = _ctx(req)
    plan = Planner(reg).plan(normalize(req), ctx)
    prior: dict = {}
    for s in plan.steps:
        impl = reg.implementation(s.role_id, s.capability_id, "W04")
        by_role = {x.role_id: prior.get(x.step_id) for x in plan.steps}
        inputs = ep.w04_inputs(plan, (s.role_id, s.capability_id), ctx, by_role, "b")
        res = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(inputs))
        prior[s.step_id] = res.output.model_dump(mode="json")
        if res.status is ResultStatus.HELD:
            return plan, prior, res
    return plan, prior, None


def test_w04_chain_and_finalize(reg):
    req = _req()
    ctx_req = _ctx(req).get("manual_evidence_request").value
    assert "<b>" not in ctx_req["source_description"]  # untrusted text sanitized, kept as data
    plan, prior, held = _chain(reg, req)
    assert held is None
    role_out = {s.role_id: prior[s.step_id] for s in plan.steps}
    row = {"execution_id": "33333333-3333-4333-8333-333333333333", "tenant_id": "t", "brand_id": "b",
           "correlation_id": "c", "property_id": None, "actor_id": "user:editor"}
    brain = FakeBrain()
    st, fields, detail = ep.finalize_w04(brain, row, plan, role_out)
    res = fields["result"]
    assert st == "AWAITING_APPROVAL" and res["kind"] == "manual_evidence" and res["published"] is False
    assert "Subscribers: MISSING (not zero)" in res["payload"] and "Views: 1520" in res["payload"]
    assert "not live API data" in res["payload"] and res["ai_index"]["written"] is False
    assert brain.inserts[0]["au"] == "user:editor" and brain.inserts[0]["h"] == res["payload_sha256"]
    assert detail["snapshot_id"] == res["snapshot_id"]
    bad = {**role_out, "A38": {**role_out["A38"], "coverage_sha256": "0" * 64}}
    st2, f2, _ = ep.finalize_w04(FakeBrain(), row, plan, bad)
    assert st2 == "HELD" and "hash chain" in f2["failure"]["message"]
    assert ep.on_evidence_decision({"result": res}, "GO") == {"snapshot_id": res["snapshot_id"], "approved": True,
                                                              "ai_index_written": False}
    _, _, blocked = _chain(reg, _req(method="scrape"))
    assert blocked is not None and blocked.output.decision == "BLOCK"  # stops at step 1: nothing collected


def test_evidence_summary_matches_the_api_model(reg):
    from brain_nexus.sandbox import models as m
    from brain_nexus.sandbox.evidence_router import evidence_summary

    plan, prior, _ = _chain(reg, _req())
    role_out = {s.role_id: prior[s.step_id] for s in plan.steps}
    row = {"execution_id": "e1", "tenant_id": "t", "brand_id": "b", "correlation_id": "c", "property_id": None,
           "actor_id": "user:editor"}
    _, fields, _ = ep.finalize_w04(FakeBrain(), row, plan, role_out)
    steps = [{"capability_id": s.capability_id, "output": prior[s.step_id]} for s in plan.steps]
    view = {"execution_id": "e1", "status": "AWAITING_APPROVAL", "spec_workflow_id": "W04", "approval_id": "a1",
            "result": fields["result"], "failure": None, "steps": steps, "created_at": "2026-12-19T12:00:00.000Z"}
    out = m.ManualEvidenceResult.model_validate(evidence_summary(view, "PENDING"))
    assert out.snapshot_id and out.permission_decision == "ALLOW" and out.published is False
    assert {e.metric: e.value for e in out.entries} == {"subscribers": None, "views": 1520.0}
    plan2, prior2, held = _chain(reg, _req(method="scrape"))
    view2 = {"execution_id": "e2", "status": "HELD", "spec_workflow_id": "W04", "approval_id": None, "result": None,
             "failure": {"failure_class": "POLICY_HOLD", "message": held.warnings[0]},
             "steps": [{"capability_id": "C046", "output": prior2["s1"]}], "created_at": None}
    out2 = m.ManualEvidenceResult.model_validate(evidence_summary(view2))
    assert out2.permission_decision == "BLOCK" and out2.instruction is None and out2.entries == []
    assert out2.channel_id == "b-youtube-1" and "scraping" in (out2.failure_message or "")
