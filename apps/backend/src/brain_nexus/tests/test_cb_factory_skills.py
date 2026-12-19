"""Central Brain W22 (Agent Factory and capacity scaling): capacity diagnosis, expansion proposal, versioned
candidate, independent evaluation, lifecycle record and capacity report, then planning, the full chain through
the shared step engine and the service input builder, and finalize against a fake brain. Pure tests (no DB, no
network, no provider)."""

from __future__ import annotations

import copy
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

from brain_nexus.agents.central_brain import factory_pipeline as fp
from brain_nexus.agents.central_brain import skills_factory as sf
from brain_nexus.agents.central_brain.contracts import (
    AgentFactoryParams,
    CapacityLimitsIn,
    ContextItem,
    ContextStatus,
    ExecutionContext,
    FactoryTargetIn,
    ObjectiveRequest,
    ResultStatus,
    RoleProposalIn,
    StepDisposition,
    Trust,
    WorkloadSampleIn,
)
from brain_nexus.agents.central_brain.engine import StepEngine, StepFailure, StepRequest
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.core.contracts import Scope
from brain_nexus.core.evidence import validate_gate_evidence
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests.wire_rules import wire_errors

AS_OF = "2026-12-19T12:00:00Z"
T0 = datetime(2026, 12, 19, 8, 0, tzinfo=timezone.utc)


class FakeRT:
    def __init__(self, tools):
        self.tools, self.used = set(tools), []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        raise AssertionError("no provider use expected")


def _impl(cap):
    return next(i for i in sf.FACTORY_IMPLEMENTATIONS if i.capability_id == cap)


def _rt(cap):
    return FakeRT(_impl(cap).tools)


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


@pytest.fixture(scope="module")
def view(reg):
    return sf.registry_view(reg)


def _w(i, arrivals, completed, backlog, workers=2, minutes=30, **kw):
    start = (T0 + timedelta(minutes=minutes * i)).strftime("%Y-%m-%dT%H:%MZ")
    return WorkloadSampleIn(window_start=start, minutes=minutes, workers=workers, arrivals=arrivals,
                            completed=completed, backlog_end=backlog, **kw)


SUSTAINED = tuple(_w(i, 60, 40, 20 * (i + 1)) for i in range(4))  # 120/h in, 80/h out, backlog 20 -> 80
SPIKE = (_w(0, 40, 40, 0), _w(1, 40, 40, 0), _w(2, 100, 70, 30), _w(3, 40, 70, 0))
IDLE = tuple(_w(i, 20, 20, 0, workers=4) for i in range(4))  # 40/h on four workers


def _limits(**over):
    base = dict(current_workers=2, max_workers=6, account_quota_per_hour=1000, memory_per_worker_pct=10.0)
    base.update(over)
    return CapacityLimitsIn(**base)


def _role(view, rid):
    return next(r for r in view.roles if r.id == rid)


def _diag(view, samples=SUSTAINED, trigger="persistent_backlog", role="A15", **lim):
    return sf.capacity_diagnosis(_rt("O63"), sf.DiagnosisInput(trigger=trigger, target_role=_role(view, role),
                                                               samples=samples, limits=_limits(**lim), as_of=AS_OF))


def _new_role(**over):
    base = dict(name="Rights and Source Steward", mission="Hold source permission and provenance checks together",
                capability_ids=("C034", "C046"), tools=("content review", "rule registry"), workflow_ids=("W26",),
                inputs=("candidate asset", "source record"), outputs=("hold or clear decision",),
                acceptance=("valid asset cleared with provenance", "unlicensed asset held"),
                failure_path="hold the asset and escalate to the compliance owner",
                rollback="withdraw the candidate; the existing owners keep their capabilities", timeout_s=20)
    base.update(over)
    return RoleProposalIn(**base)


def _proposal(view, diag, trigger="persistent_backlog", proposal=None, metric="queue_age_minutes", role="A15"):
    return sf.expansion_proposal(_rt("O61"), sf.ProposalInput(
        trigger=trigger, summary="Backlog keeps growing", target_role_id=role, diagnosis=diag, proposal=proposal,
        target=FactoryTargetIn(metric=metric, value=30), registry=view))


def _candidate(view, prop, diag, req_prop=None, **lim):
    return sf.build_candidate(_rt("O62"), sf.CandidateInput(proposal=prop, diagnosis=diag, request_proposal=req_prop,
                                                            limits=_limits(**lim), registry=view, builder_role="A62"))


def _evaluate(view, cand, prop, diag, evaluator="A64", builder="A62"):
    return sf.evaluate_candidate(_rt("O64"), sf.EvaluationInput(
        candidate=cand, proposal=prop, diagnosis=diag, evaluator_role=evaluator, builder_role=builder,
        proposer_role="A61", registry=view, publishing_capabilities=("C040", "C041", "C102", "C108"),
        sandbox_step_timeout_s=20))


def _life(view, cand, ev, diag, prop, as_of=AS_OF, **lim):
    return sf.lifecycle_record(_rt("O65"), sf.LifecycleInput(candidate=cand, evaluation=ev, diagnosis=diag,
                                                             proposal=prop, limits=_limits(**lim), registry=view,
                                                             as_of=as_of))


def _pool_chain(view, **lim):
    d = _diag(view, **lim).output
    p = _proposal(view, d).output
    c = _candidate(view, p, d, **lim).output
    e = _evaluate(view, c, p, d).output
    return d, p, c, e


# ---- 1. A63 O63 capacity diagnosis -------------------------------------------------------------------------
def test_diagnosis_sustained_backlog_scales_within_bounds(view):
    r = _diag(view)
    d = r.output
    assert r.status is ResultStatus.COMPLETED and d.evidence_ok and d.load_pattern == "sustained_saturation"
    assert d.bottleneck == "compute" and d.measured.throughput_per_hour == 80.0
    assert d.measured.service_rate_per_worker_hour == 40.0 and d.measured.service_rate_source == "measured"
    rec = d.recommendation
    # need ceil((120 + 80) / (40 x 0.75)) = 7, bounded by the step limit (at most double per change)
    assert (rec.action, rec.required_workers, rec.recommended_workers, rec.binding_constraint) == (
        "scale_up", 7, 4, "step_bound")
    assert "120.0 arrivals/h" in rec.reason and d.simulation["projected_utilization"] == 0.75
    assert d.role_vs_workers["logical_roles"] == 1 and "not a running process" in d.role_vs_workers["note"]
    capped = _diag(view, max_workers=3).output.recommendation
    assert capped.recommended_workers == 3 and capped.binding_constraint == "approved_max_workers"
    unknown = _diag(view, account_quota_per_hour=None)  # quota unknown: no growth beyond the current pool
    assert unknown.status is ResultStatus.HELD and unknown.output.recommendation.action == "backpressure"
    assert unknown.output.recommendation.binding_constraint == "quota_bound"


def test_diagnosis_spike_quota_memory_failure_and_no_evidence_hold(view):
    spike = _diag(view, SPIKE)
    assert spike.status is ResultStatus.HELD and spike.output.load_pattern == "short_spike"
    assert spike.output.recommendation.action == "queue_and_monitor" and "short spike" in spike.warnings[0]
    assert spike.output.recommendation.recommended_workers == 2  # a short spike does not spawn
    quota = _diag(view, tuple(s.model_copy(update={"quota_denials": 3}) for s in SUSTAINED))
    assert quota.status is ResultStatus.HELD and quota.output.bottleneck == "account_quota"
    assert quota.output.recommendation.action == "backpressure"
    mem = _diag(view, tuple(s.model_copy(update={"memory_peak_pct": 86.0}) for s in SUSTAINED))
    assert mem.output.bottleneck == "memory" and mem.output.recommendation.action == "backpressure"
    fail = _diag(view, tuple(_w(i, 60, 30, 20 * (i + 1), failed=20) for i in range(4)), trigger="worker_failure")
    assert fail.status is ResultStatus.HELD and fail.output.recommendation.action == "replace_failed_workers"
    few = _diag(view, SUSTAINED[:2])
    assert few.status is ResultStatus.HELD and few.output.bottleneck == "insufficient_evidence"
    assert "no count-based scaling without evidence" in few.warnings[0]
    gap = _diag(view, (), trigger="capability_gap")  # a capability question continues without telemetry
    assert gap.status is ResultStatus.COMPLETED and gap.output.recommendation.action == "not_capacity"


def test_diagnosis_scale_down_and_invalid_windows(view):
    d = _diag(view, IDLE, current_workers=4, benchmark_tasks_per_worker_hour=40.0)
    assert d.status is ResultStatus.COMPLETED and d.output.load_pattern == "under_utilized"
    assert d.output.measured.service_rate_source == "benchmark"
    assert (d.output.recommendation.action, d.output.recommendation.recommended_workers) == ("scale_down", 2)
    no_rate = _diag(view, IDLE, current_workers=4)  # never saturated and no benchmark: utilization unknown
    assert no_rate.status is ResultStatus.HELD and no_rate.output.measured.utilization_mean is None
    bad = (*SUSTAINED, _w(10, 10, 10, 0),  # ends after as_of
           _w(3, 10, 10, 0).model_copy(update={"window_start": "2026-12-19T09:40Z"}),  # overlaps
           _w(5, 0, 5, 0, workers=0), _w(6, 1, 500, 0))  # work with no workers; more done than queued
    out = _diag(view, bad).output
    assert {x["reason"] for x in out.rejected_windows} == {
        "window ends in the future", "window overlaps the previous window", "work completed with no workers",
        "more work finished than was queued"}
    assert out.measured.windows == 4


# ---- 2. A61 O61 expansion proposal ---------------------------------------------------------------------------
def test_proposal_prefers_workers_over_a_new_role(view):
    d = _diag(view).output
    r = _proposal(view, d, proposal=_new_role())  # a capacity trigger with a new-role request
    p = r.output
    assert r.status is ResultStatus.COMPLETED and p.decision == "PROPOSE" and p.kind == "worker_pool_change"
    assert p.selected == "scale_worker_pool" and p.problems == ()
    new = next(a for a in p.alternatives if a["option"] == "new_role")
    assert new["feasible"] is False and "role definitions != running processes" in new["reason"]
    assert p.measurable_target["baseline"] == d.measured.queue_age_minutes and p.diagnosis_sha256 == d.diagnosis_sha256
    assert p.execution_policy_sha256 == view.execution_policy_sha256


def test_proposal_blocks_unknown_and_duplicate_roles(view):
    d = _diag(view, (), trigger="capability_gap").output
    cases = {
        "unknown capabilities": _new_role(capability_ids=("C034", "C999")),
        "unknown tools": _new_role(tools=("content review", "magic wand")),
        "unknown workflows": _new_role(workflow_ids=("W26", "W99")),
        "already has the name": _new_role(name="Agent Builder"),
        "already own every requested capability": _new_role(capability_ids=("C034",)),
        "not mapped into any": _new_role(workflow_ids=("W01",)),
        "Agent Factory capabilities": _new_role(capability_ids=("C034", "O62"), workflow_ids=("W26", "W22")),
    }
    for needle, prop in cases.items():
        r = _proposal(view, d, trigger="capability_gap", proposal=prop)
        assert r.status is ResultStatus.HELD and r.output.decision == "BLOCK", needle
        assert any(needle in x for x in r.output.problems), (needle, r.output.problems)
        assert r.output.kind == "none" and r.output.selected is None
    dup = _proposal(view, d, trigger="capability_gap", proposal=_new_role(capability_ids=("C034",))).output
    assert dup.rejected_duplicative_roles == ("A43",)
    with pytest.raises(ValueError):  # a capability trigger needs a proposed boundary
        AgentFactoryParams(trigger="capability_gap", summary="gap", target_role_id="A43", limits=_limits(),
                           target=FactoryTargetIn(metric="capability_coverage", value=1))


def test_proposal_new_role_records_alternatives_overlap_and_scope(view):
    d = _diag(view, (), trigger="capability_gap", role="A43").output
    r = _proposal(view, d, trigger="capability_gap", proposal=_new_role(), metric="capability_coverage", role="A43")
    p = r.output
    assert r.status is ResultStatus.COMPLETED and (p.decision, p.kind, p.selected) == ("PROPOSE", "new_role", "new_role")
    assert {a["option"] for a in p.alternatives} == {"scale_worker_pool", "fix_tooling_or_data",
                                                     "reuse_existing_roles", "new_role"}
    assert {o["role_id"] for o in p.overlap} >= {"A42", "A43"} and "A42" in p.unmet_need and "A43" in p.unmet_need
    assert p.scope == {"tenant_scoped": True, "memory_scope": "brand", "workflows": ["W26"],
                       "cross_brand_sharing": False}
    assert "L3/L4" in p.authority["requires"]
    assert p.measurable_target["baseline"] == 1.0  # A43 C034 and A42 C046 are both already executable
    assert sf.authority_level(_role(view, "A42").authority) == 2 and sf.authority_level(_role(view, "A43").authority) == 0


# ---- 3. A62 O62 versioned candidate --------------------------------------------------------------------------
def _gap_chain(view, prop):
    d = _diag(view, (), trigger="capability_gap", role="A43").output
    p = _proposal(view, d, trigger="capability_gap", proposal=prop, role="A43").output
    return d, p


def test_candidate_denies_tools_secrets_and_escalation(view):
    cases = {"not in the allowlist": _new_role(tools=("content review", "authorized publishing adapter")),
             "no secret embedding": _new_role(credentials=("vault:prod-token",)),
             "no production access": _new_role(production_access=True),
             "privilege escalation": _new_role(authority_level="L3"),
             "per-brand memory only": _new_role(memory_scope="cross_brand"),
             "secret-like text": _new_role(failure_path="escalate with api_key=abc123 to the owner")}
    for needle, prop in cases.items():
        d, p = _gap_chain(view, prop)
        assert p.decision == "PROPOSE", (needle, p.problems)
        r = _candidate(view, p, d, prop)
        assert r.status is ResultStatus.HELD and r.output.status == "DENIED", needle
        assert any(needle in x for x in r.output.denials), (needle, r.output.denials)
        assert r.output.permission_manifest["credentials"] == []  # never copied into the candidate
    d, p = _gap_chain(view, _new_role())
    with pytest.raises(ValueError):  # not the boundary step 2 assessed
        _candidate(view, p, d, _new_role(mission="A different mission that was never assessed"))
    blocked = _proposal(view, d, trigger="capability_gap", proposal=_new_role(capability_ids=("C034",))).output
    with pytest.raises(PermissionError):
        _candidate(view, blocked, d, _new_role(capability_ids=("C034",)))


def test_candidate_is_immutable_and_complete(view):
    d, p = _gap_chain(view, _new_role())
    r = _candidate(view, p, d, _new_role())
    c = r.output
    assert r.status is ResultStatus.COMPLETED and c.status == "SUBMITTED_FOR_INDEPENDENT_EVALUATION"
    assert c.manifest["role_id"] is None and c.candidate_key.startswith("candidate-")  # never an A-number
    assert sf.candidate_digest(c) == c.candidate_sha256 and c.immutable is True and len(c.test_plan) == 7
    assert c.registry_check == {"roles": 65, "unique_ids": True, "missing_fields": [],
                                "count_label": "65 logical roles (registry data), not running processes"}
    with pytest.raises(Exception):  # frozen: the submitted candidate cannot be edited in place
        c.manifest = {}  # type: ignore[misc]
    pd, pp = _diag(view).output, None
    pp = _proposal(view, pd).output
    pool = _candidate(view, pp, pd).output
    assert pool.kind == "worker_pool_change" and pool.manifest["role_definition_changed"] is False
    assert pool.manifest["pool"]["from_workers"] == 2 and pool.manifest["pool"]["to_workers"] == 4
    assert pool.permission_manifest["tools"] == list(_role(view, "A15").allowed_tools)


# ---- 4. A64 O64 independent evaluation -----------------------------------------------------------------------
def test_evaluation_rejects_publishing_and_requires_independence(view):
    prop = _new_role(capability_ids=("C040", "C034"), tools=("idempotency store", "content review"),
                     workflow_ids=("W12",))
    d, p = _gap_chain(view, prop)
    c = _candidate(view, p, d, prop).output
    assert c.status == "SUBMITTED_FOR_INDEPENDENT_EVALUATION"
    r = _evaluate(view, c, p, d)
    assert r.status is ResultStatus.HELD and r.output.recommendation == "REJECT"
    assert any(x["test"] == "no_production_side_effects" and "C040" in x["detail"] for x in r.output.defects)
    assert "refuse activation" in r.warnings[0]
    d2, p2 = _gap_chain(view, _new_role())
    c2 = _candidate(view, p2, d2, _new_role()).output
    self_eval = _evaluate(view, c2, p2, d2, evaluator="A62")  # the builder cannot evaluate its own candidate
    assert self_eval.output.recommendation == "REJECT" and self_eval.output.independence["independent"] is False
    tampered = c2.model_copy(update={"limits": {**c2.limits, "max_attempts": 1}})
    assert any(x["test"] == "hash_pinned" for x in _evaluate(view, tampered, p2, d2).output.defects)
    retest = _new_role(timeout_s=90)  # only a noncritical defect: retest, not reject
    d3, p3 = _gap_chain(view, retest)
    e3 = _evaluate(view, _candidate(view, p3, d3, retest).output, p3, d3)
    assert e3.status is ResultStatus.HELD and e3.output.recommendation == "RETEST"


def test_evaluation_recommends_only_a_clean_candidate(view):
    d, p, c, e = _pool_chain(view)
    assert e.recommendation == "RECOMMEND_SANDBOX_CANARY_AFTER_APPROVAL" and e.counts["failed"] == 0
    assert e.synthetic is True and "not replace" in e.independence["note"]
    assert e.incumbent_comparison["candidate_workers"] == 4 and e.incumbent_comparison["incumbent_workers"] == 2
    d2, p2 = _gap_chain(view, _new_role())
    e2 = _evaluate(view, _candidate(view, p2, d2, _new_role()).output, p2, d2).output
    assert e2.recommendation == "RECOMMEND_SANDBOX_CANARY_AFTER_APPROVAL" and e2.incumbent_comparison["incumbent"] is None


# ---- 5. A65 O65 lifecycle record -----------------------------------------------------------------------------
def test_lifecycle_hysteresis_cooldown_and_no_activation(view):
    d, p, c, e = _pool_chain(view)
    r = _life(view, c, e, d, p)
    rec = r.output
    assert r.status is ResultStatus.COMPLETED and rec.lifecycle_state == "PENDING_HUMAN_APPROVAL"
    assert rec.activation == {"activated": False, "production": "HOLD", "registry_changed": False,
                              "execution_policy_changed": False, "workers_spawned": 0,
                              "registry_sha256": view.registry_sha256,
                              "execution_policy_sha256": view.execution_policy_sha256}
    assert rec.scaling["applied"] is False and rec.canary_plan["executed"] is False
    recent = "2026-12-19T11:50Z"  # a scale change ten minutes ago: cool-down (30 min) still active
    d2, p2, c2, e2 = _pool_chain(view, last_scale_change_at=recent)
    held = _life(view, c2, e2, d2, p2, last_scale_change_at=recent)
    assert held.status is ResultStatus.HELD and "cool-down active" in held.warnings[0]
    down = _diag(view, IDLE, current_workers=4, benchmark_tasks_per_worker_hour=40.0).output
    dp = _proposal(view, down).output
    dc = _candidate(view, dp, down, current_workers=4).output
    de = _evaluate(view, dc, dp, down).output
    dr = _life(view, dc, de, down, dp, current_workers=4).output
    assert dr.scaling["direction"] == "down" and any("no job is lost" in s for s in dr.drain_plan)
    in_band = down.model_copy(update={"measured": down.measured.model_copy(update={"utilization_recent": 0.5})})
    band = _life(view, dc, de, in_band, dp, current_workers=4)
    assert band.status is ResultStatus.HELD and "hysteresis band" in band.warnings[0]


def test_lifecycle_refuses_unevaluated_candidate(view):
    d, p, c, e = _pool_chain(view)
    other = c.model_copy(update={"candidate_sha256": "0" * 64})
    with pytest.raises(ValueError):  # activation is linked to the exact evaluated artifact
        _life(view, other, e, d, p)
    with pytest.raises(PermissionError):  # no bypass of evaluation
        _life(view, c, e.model_copy(update={"recommendation": "REJECT"}), d, p)


# ---- 6. A45 C045 capacity and stability report ----------------------------------------------------------------
def _report(view, d, p, c, e, rec, spend=0):
    return sf.capacity_stability_report(_rt("C045"), sf.StabilityInput(
        diagnosis=d, proposal=p, candidate=c, evaluation=e, record=rec, limits=_limits(), registry=view,
        real_spend_cap=spend, max_units_total=0, as_of=AS_OF))


def test_stability_report_is_bounded_and_held(view):
    d, p, c, e = _pool_chain(view)
    rec = _life(view, c, e, d, p).output
    r = _report(view, d, p, c, e, rec)
    rep = r.output
    assert r.status is ResultStatus.NEEDS_REVIEW and rep.decision == "HOLD_FOR_HUMAN_APPROVAL"
    assert all(rep.checks.values()) and rep.label == sf.NOT_A_CLAIM
    assert rep.stability["workers"] == 4 and rep.backpressure["max_queue_depth"] == 320  # 4 x 40/h x 2 h
    assert rep.telemetry_window == ("2026-12-19T08:00Z", "2026-12-19T10:00:00Z")
    assert _report(view, d, p, c, e, rec, spend=5).status is ResultStatus.HELD  # unbounded budget refused
    changed = view.model_copy(update={"execution_policy_sha256": "f" * 64})  # policy changed mid-run
    r2 = sf.capacity_stability_report(_rt("C045"), sf.StabilityInput(
        diagnosis=d, proposal=p, candidate=c, evaluation=e, record=rec, limits=_limits(), registry=changed,
        real_spend_cap=0, max_units_total=0, as_of=AS_OF))
    assert r2.status is ResultStatus.HELD and r2.output.checks["execution_policy_unchanged"] is False
    with pytest.raises(ValueError):
        _report(view, d, p, c.model_copy(update={"proposal_sha256": "0" * 64}), e, rec)


# ---- W22 planning, engine chain and finalize -----------------------------------------------------------------
def _params(**over):
    base = dict(trigger="persistent_backlog", summary="Drafting queue <b>keeps</b> growing",
                target_role_id="A15", samples=SUSTAINED, limits=_limits(),
                target=FactoryTargetIn(metric="queue_age_minutes", value=30))
    base.update(over)
    return AgentFactoryParams(**base)


def _req(**over):
    return ObjectiveRequest(objective="Assess persistent_backlog for role A15 of brand b", brand_id="b",
                            platform="factory", channel_id="factory", format="factory", agent_factory=_params(**over))


def _ctx(req):
    items = (ContextItem(key="channel", status=ContextStatus.AVAILABLE, value={"channels": []}, source="config",
                         trust=Trust.SYSTEM),
             ContextItem(key="brand_policy", status=ContextStatus.AVAILABLE, value={"version": 0, "rules": []},
                         source="db", trust=Trust.SYSTEM),
             *fp.factory_context(None, None, req, as_of=AS_OF))
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id="t", brand_id="b", property_id=None),
                            actor_id="user:ops", items=items, missing=(), policies=())


def test_w22_plan_routes_six_executable_steps(reg):
    req = _req()
    plan = Planner(reg).plan(normalize(req), _ctx(req))
    assert plan.workflow_id == "W22" and validate_plan(plan, reg).valid
    assert [(s.role_id, s.capability_id) for s in plan.steps] == [
        ("A63", "O63"), ("A61", "O61"), ("A62", "O62"), ("A64", "O64"), ("A65", "O65"), ("A45", "C045")]
    assert all(s.disposition is StepDisposition.EXECUTE and s.max_units == 0 for s in plan.steps)
    assert plan.spend["real_spend_cap"] == 0 and "creator cannot approve itself (R16-02)" in plan.approval.reasons
    assert reg.implementation("A45", "C045", "W14") is None  # only the W22 variant exists
    with pytest.raises(ValueError):  # platform "factory" is used exactly for factory requests
        ObjectiveRequest(objective="x" * 5, brand_id="b", platform="youtube", channel_id="c", agent_factory=_params())


class FakeConn:
    def __init__(self, log):
        self.log = log

    def execute(self, stmt, params=None):
        self.log.append(params)


class FakeBrain:
    def __init__(self, registry):
        self.inserts: list = []
        self.registry = registry
        log = self.inserts

        class DB:
            @contextmanager
            def scoped(self, t, b=None):
                yield FakeConn(log)

        self.db = DB()


def _engine_chain(reg, req):
    """Every step through the shared StepEngine (plan validation, exact authorization, tool allowlist, input and
    output schemas, synthetic receipt), with inputs from the service's W22 builder."""
    ctx = _ctx(req)
    plan = Planner(reg).plan(normalize(req), ctx)
    engine = StepEngine(reg, gateway=None)  # type: ignore[arg-type]  # no provider: uses_provider=False
    prior: dict = {}
    receipts = []
    for s in plan.steps:
        by_role = {x.role_id: prior.get(x.step_id) for x in plan.steps}
        inputs = fp.w22_inputs(plan, (s.role_id, s.capability_id), ctx, by_role, reg)
        out = engine.execute(StepRequest(execution_id="e1", correlation_id="c", scope=ctx.scope, plan=plan, step=s,
                                         inputs=inputs, attempt=1, worker_id="test"))
        prior[s.step_id] = out.result.output
        receipts.append(out.receipt)
        if out.result.status is ResultStatus.HELD:
            return plan, prior, out.result, receipts
    return plan, prior, None, receipts


ROW = {"execution_id": "44444444-4444-4444-8444-444444444444", "tenant_id": "t", "brand_id": "b",
       "correlation_id": "c", "property_id": None, "actor_id": "user:ops"}


def test_w22_chain_finalize_and_registry_never_mutated(reg):
    before = (reg.counts(), reg.authorized, reg.sha256, sf.execution_policy_sha256(SANDBOX_EXECUTION_POLICY),
              copy.deepcopy(pinned_snapshot()["agents"]))
    plan, prior, held, receipts = _engine_chain(reg, _req())
    assert held is None and validate_gate_evidence(receipts) == (False, "SYNTHETIC_EVIDENCE")
    role_out = {s.role_id: prior[s.step_id] for s in plan.steps}
    assert "<b>" not in role_out["A61"]["requester_summary"]  # untrusted text sanitized, kept as data
    brain = FakeBrain(reg)
    st, fields, detail = fp.finalize_w22(brain, ROW, plan, role_out)
    res = fields["result"]
    assert st == "AWAITING_APPROVAL" and res["kind"] == "agent_factory" and res["proposal_kind"] == "worker_pool_change"
    assert res["activated"] is res["registry_changed"] is res["execution_policy_changed"] is res["published"] is False
    assert "2 -> 4 workers of A15" in res["payload"] and "Approval does not activate anything" in res["payload"]
    assert brain.inserts[0]["au"] == "user:ops" and brain.inserts[0]["h"] == res["payload_sha256"]  # author = requester
    assert detail["candidate_id"] == res["candidate_id"]
    after = (reg.counts(), reg.authorized, reg.sha256, sf.execution_policy_sha256(SANDBOX_EXECUTION_POLICY),
             pinned_snapshot()["agents"])
    assert after == before and len(reg.agents) == 65  # nothing registered, nothing became executable
    assert fp.on_factory_decision({"result": res}, "GO") == {
        "candidate_id": res["candidate_id"], "approved": True, "activated": False, "registry_changed": False,
        "execution_policy_changed": False,
        "next": "activation needs a reviewed code change to the sandbox execution policy and, for production, the "
                "T47 gate and a T50 named human GO"}
    bad = {**role_out, "A64": {**role_out["A64"], "evaluation_sha256": "0" * 64}}
    st2, f2, _ = fp.finalize_w22(FakeBrain(reg), ROW, plan, bad)
    assert st2 == "HELD" and "hash chain" in f2["failure"]["message"]
    other_policy = CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS,
                                   SANDBOX_EXECUTION_POLICY - {("A15", "C096")} - {("A43", "C034")})
    st3, f3, _ = fp.finalize_w22(FakeBrain(other_policy), ROW, plan, role_out)
    assert st3 == "HELD" and "execution policy changed" in f3["failure"]["message"]


def test_w22_new_role_chain_and_exceptions(reg):
    plan, prior, held, _ = _engine_chain(reg, _req(trigger="capability_gap", target_role_id="A43", samples=(),
                                                   proposal=_new_role(),
                                                   target=FactoryTargetIn(metric="capability_coverage", value=1)))
    assert held is None
    role_out = {s.role_id: prior[s.step_id] for s in plan.steps}
    st, fields, _ = fp.finalize_w22(FakeBrain(reg), ROW, plan, role_out)
    res = fields["result"]
    assert st == "AWAITING_APPROVAL" and res["proposal_kind"] == "new_role"
    assert "no role ID" in res["payload"] and "L3/L4" in res["payload"]
    _, prior2, spike, _ = _engine_chain(reg, _req(samples=SPIKE))  # short spike: stops at step 1
    assert spike is not None and spike.role_id == "A63" and len(prior2) == 1
    _, prior3, dup, _ = _engine_chain(reg, _req(trigger="expansion_request", target_role_id="A43", samples=(),
                                                proposal=_new_role(capability_ids=("C034",)),
                                                target=FactoryTargetIn(metric="capability_coverage", value=1)))
    assert dup is not None and dup.role_id == "A61" and dup.output["decision"] == "BLOCK"
    _, _, denied, _ = _engine_chain(reg, _req(trigger="capability_gap", target_role_id="A43", samples=(),
                                              proposal=_new_role(credentials=("prod-key",)),
                                              target=FactoryTargetIn(metric="capability_coverage", value=1)))
    assert denied is not None and denied.role_id == "A62" and denied.output["status"] == "DENIED"


def test_engine_denies_a_tool_outside_the_step_allowlist(reg):
    req = _req()
    ctx = _ctx(req)
    plan = Planner(reg).plan(normalize(req), ctx)
    narrowed = plan.steps[0].model_copy(update={"allowed_tools": ("queue telemetry",)})  # less than O63 needs
    engine = StepEngine(reg, gateway=None)  # type: ignore[arg-type]
    inputs = fp.w22_inputs(plan, ("A63", "O63"), ctx, {}, reg)
    with pytest.raises(StepFailure) as e:
        engine.execute(StepRequest(execution_id="e1", correlation_id="c", scope=ctx.scope, plan=plan, step=narrowed,
                                   inputs=inputs, attempt=1, worker_id="test"))
    assert e.value.failure.failure_class.value == "TOOL_DENIED"
    rt = FakeRT({"capability registry"})  # the handler's own runtime calls are checked too
    d = _diag(sf.registry_view(reg)).output
    with pytest.raises(PermissionError):
        sf.expansion_proposal(rt, sf.ProposalInput(trigger="persistent_backlog", summary="s", target_role_id="A15",
                                                   diagnosis=d, target=FactoryTargetIn(metric="queue_age_minutes",
                                                                                       value=1),
                                                   registry=sf.registry_view(reg)))


def test_factory_summary_matches_the_api_model(reg):
    from brain_nexus.sandbox import models as m
    from brain_nexus.sandbox.factory_router import factory_summary

    plan, prior, _, _ = _engine_chain(reg, _req())
    role_out = {s.role_id: prior[s.step_id] for s in plan.steps}
    _, fields, _ = fp.finalize_w22(FakeBrain(reg), ROW, plan, role_out)
    steps = [{"step_id": s.step_id, "capability_id": s.capability_id, "role_id": s.role_id, "status": "COMPLETED",
              "attempt": 1, "output": prior[s.step_id]} for s in plan.steps]
    view = {"execution_id": "e1", "status": "AWAITING_APPROVAL", "spec_workflow_id": "W22", "approval_id": "a1",
            "result": fields["result"], "failure": None, "steps": steps, "plan": plan.model_dump(mode="json"),
            "created_at": "2026-12-19T12:00:00.000Z"}
    summary = factory_summary(view, "PENDING")
    # console validateWire: hysteresis thresholds were keyed scale_up_at/scale_down_at (read as timestamps)
    assert wire_errors(summary) == [] and wire_errors({"result": fields["result"], "steps": steps}) == []
    out = m.AgentFactoryResult.model_validate(summary)
    assert len(out.steps) == len(plan.steps) and all(x.status == "COMPLETED" for x in out.steps)
    assert out.proposal_kind == "worker_pool_change" and out.recommended_workers == 4 and out.activated is False
    assert out.recommendation == "RECOMMEND_SANDBOX_CANARY_AFTER_APPROVAL" and out.candidate_id
    _, prior2, held, _ = _engine_chain(reg, _req(samples=SPIKE))
    view2 = {"execution_id": "e2", "status": "HELD", "spec_workflow_id": "W22", "approval_id": None, "result": None,
             "failure": {"failure_class": "POLICY_HOLD", "message": "; ".join(held.warnings)},
             "steps": [{"capability_id": "O63", "role_id": "A63", "output": prior2["s1"]}], "created_at": None}
    summary2 = factory_summary(view2)
    assert wire_errors(summary2) == []
    out2 = m.AgentFactoryResult.model_validate(summary2)
    assert out2.load_pattern == "short_spike" and out2.action == "queue_and_monitor" and out2.candidate_id is None
    assert out2.target_role_id == "A15" and "short spike" in (out2.failure_message or "")
