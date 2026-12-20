"""Sandbox implementations for W25 launch gate & production readiness (Batch 7 lane E). Preparation only.

Source: RC3 requirements tree ``workflows[W25]`` (7 steps, owners, outputs, gates) and V5.0.1 ``executionV501.json``
T19/T47/T50/T51 (``T19 staging readiness -> T47 independent staging -> T50 authorized human GO -> T51 single
canary``). Steps 1-5 are assessments the spec permits before the gates (their outputs are candidate evidence for
an independent reviewer, never gate evidence). Step 6 is a go/no-go decision REQUEST: T50 (named human GO) depends
on T47, which is PENDING, so no GO is ever recorded here. Step 7 is the T51 canary itself: it needs a T50 GO, so it
only prepares the plan and ends BLOCKED.

Deterministic code only; no provider, no network, nothing deployed, enabled, published or released. Every output
is a sealed evidence record (``sha256`` chained by ``prior_sha256``) with ``synthetic: true``; it can never satisfy
a gate.

| Step | Role | Capability (W25 variant) | Output (spec wording) | Pre-gate? |
|---|---|---|---|---|
| 1 | A44 | C042 | Coverage matrix + gaps | yes (assessment) |
| 2 | A46 | O46 | Security test report | yes (assessment) |
| 3 | A47 | O47 | Recovery evidence | yes (sandbox drills only) |
| 4 | A37 | C050 | Metric integrity report | yes (assessment) |
| 5 | A41 | O41 | Compliance readiness decision | yes (independent veto; no rights assumed) |
| 6 | A01 | O01 | Go/no-go decision request | request only; T50 GO absent (T50 <- T47 PENDING) |
| 7 | A45 | C045 | Canary and release record | BLOCKED: T51 needs T50 GO |
"""

from __future__ import annotations

import re
from typing import Any, Literal

from brain_nexus.agents.central_brain.b6f_params import (
    DRILL_KINDS,
    SECURITY_AREAS,
    ActivationPhaseIn,
    CanaryPlanIn,
    DataUseIn,
    DrillIn,
    LaunchMetricIn,
    RightsClaimIn,
    SecurityTestIn,
)
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_analytics import ScopeRef, parse_ts, seal

W25Status = Literal["PREPARED_PENDING_REVIEW", "NOT_GREEN", "HELD", "P0_OPEN", "BLOCKED"]
SOURCE = "RC3 TEAM_REQUIREMENTS_TREE workflows[W25]; executionV501 T19/T47/T50/T51"
GATES_PENDING = ("T19", "T47", "T50", "T51")
T50_HOLD = ("T50: named human GO absent; T50 depends on T47 (PENDING) and is decided only by an authorized named "
            "human (executionV501 T50)")
T51_HOLD = ("T51: canary BLOCKED; it runs only after a recorded T50 GO via the sole publication gateway "
            "(executionV501 T51); live publishing is OFF")
GUARANTEE = re.compile(r"\bguarantee[ds]?\b|\bassured traffic\b|\bguaranteed (views|traffic|reach)\b", re.I)


class W25Evidence(SkillModel):
    """One sealed W25 evidence record."""

    workflow: Literal["W25"] = "W25"
    step: int
    capability_id: str
    status: W25Status
    rows: tuple[dict[str, Any], ...]
    findings: tuple[str, ...]
    holds: tuple[str, ...]
    gate_evidence: Literal[False] = False
    applied: Literal[False] = False
    published: Literal[False] = False
    independent_human_review_required: Literal[True] = True
    synthetic: Literal[True] = True
    source: str = SOURCE
    prior_sha256: str | None
    sha256: str


def _ev(step: int, cap: str, rows: list[dict[str, Any]], findings: list[str], holds: list[str],
        prior: str | None, *, p0: bool = False, blocked: bool = False) -> W25Evidence:
    status: W25Status = ("P0_OPEN" if p0 else "BLOCKED" if blocked else "HELD" if holds
                         else "NOT_GREEN" if findings else "PREPARED_PENDING_REVIEW")
    return seal(W25Evidence, {"step": step, "capability_id": cap, "status": status, "rows": tuple(rows),
                              "findings": tuple(findings), "holds": tuple(holds), "prior_sha256": prior})


def _done(out: W25Evidence) -> HandlerResult:
    return HandlerResult(ResultStatus.COMPLETED, out, out.holds, 1.0)


# ==== step 1: A44 C042 coverage matrix + gaps =========================================================
class MappingFact(SkillModel):
    role_id: str
    capability_id: str
    priority: str
    implemented: bool  # a handler is declared for this workflow (registry variant)
    tested: bool
    executable: bool  # registry executable_pair (sandbox policy + tests + kill switch)


class LaneCoverage(SkillModel):
    workflow_id: str
    known: bool
    mappings: tuple[MappingFact, ...] = ()


class CoverageInput(SkillModel):
    scope: ScopeRef
    lanes: tuple[LaneCoverage, ...]  # from the pinned registry (builder), never from the request


def coverage_matrix(rt: StepRuntime, inp: CoverageInput) -> HandlerResult:
    """C042 (W25 step 1): trace every mapped capability of each requested launch lane to its owner, handler and
    tests. An unowned/unimplemented/untested P0 capability blocks that lane. Independent validation stays PENDING."""
    rt.use_tool("audit logs")
    rt.use_tool("read-only trace review")
    rows: list[dict[str, Any]] = []
    findings: list[str] = []
    holds: list[str] = []
    for lane in sorted(inp.lanes, key=lambda x: x.workflow_id):
        if not lane.known:
            holds.append(f"{lane.workflow_id}: not a workflow of the pinned registry (lane cannot launch)")
            rows.append({"workflow_id": lane.workflow_id, "known": False, "blocked": True})
            continue
        gaps = [m for m in lane.mappings if not (m.implemented and m.tested and m.executable)]
        critical = [m for m in gaps if m.priority == "P0"]
        for m in gaps:
            findings.append(f"{lane.workflow_id} {m.role_id}/{m.capability_id} ({m.priority}): "
                            + ("no handler for this workflow" if not m.implemented else
                               "untested" if not m.tested else "not executable"))
        if critical:
            holds.append(f"{lane.workflow_id}: launch lane blocked by {len(critical)} unvalidated P0 "
                         f"capability(ies) {[m.role_id + '/' + m.capability_id for m in critical][:10]}")
        rows.append({"workflow_id": lane.workflow_id, "known": True, "mapped": len(lane.mappings),
                     "covered": len(lane.mappings) - len(gaps), "gaps": len(gaps), "critical_gaps": len(critical),
                     "blocked": bool(critical), "independent_validation": "PENDING"})
    if not inp.lanes:
        holds.append("no launch lane requested: nothing can be assessed")
    return _done(_ev(1, "C042", rows, findings, holds, None))


# ==== step 2: A46 O46 security test report ============================================================
class TableRls(SkillModel):
    table: str
    rls: bool
    forced: bool


class SecurityInput(SkillModel):
    scope: ScopeRef
    db_facts_available: bool
    tables: tuple[TableRls, ...] = ()  # pg_catalog facts for every table with a tenant_id column (builder)
    role_superuser: bool | None = None
    role_bypassrls: bool | None = None
    tests: tuple[SecurityTestIn, ...] = ()
    prior_sha256: str | None


def security_report(rt: StepRuntime, inp: SecurityInput) -> HandlerResult:
    """O46 (W25 step 2): tenant isolation from the live catalog (forced RLS, no bypass role) plus the recorded
    access / isolation / credential / data-use test results. No critical failure tolerated (P0)."""
    rt.use_tool("security audit console")
    rt.use_tool("IAM grant metadata")
    rows: list[dict[str, Any]] = []
    findings: list[str] = []
    holds: list[str] = []
    p0: list[str] = []
    if not inp.db_facts_available:
        holds.append("database security facts unavailable: tenant isolation not verified")
    else:
        weak = [t.table for t in inp.tables if not (t.rls and t.forced)]
        p0 += [f"table {t} has no forced row-level security" for t in weak]
        if inp.role_superuser or inp.role_bypassrls:
            p0.append("the application role is superuser or BYPASSRLS")
        rows.append({"check": "forced_rls", "tables": len(inp.tables), "weak": weak,
                     "role_superuser": inp.role_superuser, "role_bypassrls": inp.role_bypassrls})
    for t in sorted(inp.tests, key=lambda x: x.test_id):
        if t.result == "FAIL":
            p0.append(f"{t.area} test {t.test_id} failed")
        elif t.result == "NOT_RUN":
            holds.append(f"{t.area} test {t.test_id} not run")
        if t.evidence_kind == "synthetic":
            findings.append(f"{t.test_id}: synthetic evidence (sandbox only; cannot satisfy T19)")
        rows.append({"test_id": t.test_id, "area": t.area, "result": t.result, "evidence_kind": t.evidence_kind,
                     "ref": t.ref, "accepted": False})
    missing = [a for a in SECURITY_AREAS if a not in {t.area for t in inp.tests}]
    if missing:
        holds.append(f"no recorded test for area(s) {missing}")
    return _done(_ev(2, "O46", rows, findings + p0, holds, inp.prior_sha256, p0=bool(p0)))


# ==== step 3: A47 O47 recovery evidence ===============================================================
class RecoveryInput(SkillModel):
    scope: ScopeRef
    drills: tuple[DrillIn, ...] = ()
    revision_head: str | None = None  # migration head of this code (builder)
    revision_current: str | None = None  # database revision (builder); None = unknown
    prior_sha256: str | None


def recovery_evidence(rt: StepRuntime, inp: RecoveryInput) -> HandlerResult:
    """O47 (W25 step 3): fault/restart, duplicate publish, rate limit, backup restore, alert and rollback drills.
    Sandboxes / test accounts only: a production drill or a real side effect from a synthetic test is P0."""
    rt.use_tool("workflow checkpoint")
    rows: list[dict[str, Any]] = []
    findings: list[str] = []
    holds: list[str] = []
    p0: list[str] = []
    for d in sorted(inp.drills, key=lambda x: x.drill_id):
        if d.environment == "production" or d.real_side_effect:
            p0.append(f"drill {d.drill_id} ({d.kind}) touched production or caused a real side effect")
        if d.result == "FAIL":
            findings.append(f"drill {d.drill_id} ({d.kind}) failed")
        elif d.result == "NOT_RUN":
            holds.append(f"drill {d.drill_id} ({d.kind}) not run")
        rows.append({"drill_id": d.drill_id, "kind": d.kind, "result": d.result, "environment": d.environment,
                     "evidence_kind": d.evidence_kind, "ref": d.ref, "accepted": False})
    missing = [k for k in DRILL_KINDS if k not in {d.kind for d in inp.drills if d.result == "PASS"}]
    if missing:
        holds.append(f"no passing drill for {missing}")
    if inp.revision_current is None:
        findings.append("database migration revision unknown")
    elif inp.revision_current != inp.revision_head:
        findings.append(f"database revision {inp.revision_current} != code head {inp.revision_head}")
    rows.append({"check": "migration_revision", "head": inp.revision_head, "current": inp.revision_current,
                 "deployed": False})
    return _done(_ev(3, "O47", rows, findings + p0, holds, inp.prior_sha256, p0=bool(p0)))


# ==== step 4: A37 C050 metric integrity report ========================================================
class MetricInput(SkillModel):
    scope: ScopeRef
    as_of: str
    metrics: tuple[LaunchMetricIn, ...] = ()
    prior_sha256: str | None


def metric_integrity(rt: StepRuntime, inp: MetricInput) -> HandlerResult:
    """C050 (W25 step 4): native / first-party / estimated vs verified, freshness and fallbacks. No invented
    values: a value without a source is rejected; an incomplete source needs a documented fallback."""
    rt.use_tool("approved KPI dashboard")
    rows: list[dict[str, Any]] = []
    findings: list[str] = []
    holds: list[str] = []
    now = parse_ts(inp.as_of) if inp.as_of else None
    for m in sorted(inp.metrics, key=lambda x: x.metric_id):
        st = "RECORDED"
        if m.value is not None and m.source == "none":
            st = "REJECTED_INVENTED"
            findings.append(f"{m.metric_id}: value without a source rejected (no invented values)")
        elif m.shown_as_verified and m.source not in ("native", "first_party"):
            st = "REJECTED_MISLABELLED"
            findings.append(f"{m.metric_id}: {m.source} value shown as verified")
        elif m.value is None:
            st = "INCOMPLETE_DOCUMENTED" if m.fallback else "INCOMPLETE"
            if not m.fallback:
                holds.append(f"{m.metric_id}: incomplete source without a documented fallback")
        age = None
        if m.observed_at and now is not None:
            age = round((now - parse_ts(m.observed_at)).total_seconds() / 3600, 2)
        elif m.value is not None:
            findings.append(f"{m.metric_id}: freshness unknown (no observed_at)")
        rows.append({"metric_id": m.metric_id, "status": st, "source": m.source,
                     "verified": m.source in ("native", "first_party") and st == "RECORDED",
                     "age_hours": age, "fallback": m.fallback})
    if not inp.metrics:
        holds.append("no metric recorded: metric integrity cannot be assessed")
    return _done(_ev(4, "C050", rows, findings, holds, inp.prior_sha256))


# ==== step 5: A41 O41 compliance readiness decision ====================================================
class ComplianceInput(SkillModel):
    scope: ScopeRef
    rights: tuple[RightsClaimIn, ...] = ()
    data_uses: tuple[DataUseIn, ...] = ()
    requested_platforms: tuple[str, ...] = ()
    known_platforms: tuple[str, ...]  # settings.platforms (builder)
    planning_scope: tuple[str, ...]  # settings.platforms.in_planning_scope (builder)
    live_publishing_enabled: bool  # settings (builder); always False under Production HOLD
    prior_sha256: str | None


def compliance_readiness(rt: StepRuntime, inp: ComplianceInput) -> HandlerResult:
    """O41 (W25 step 5): rights, platform policy, restricted AI-data boundaries and human approval rules.
    Independent veto; no production right is assumed (there is no rights registry in the sandbox)."""
    rt.use_tool("policy registry")
    rt.use_tool("hold and approval system")
    rows: list[dict[str, Any]] = []
    findings: list[str] = []
    vetoes: list[str] = []
    for pl in sorted(set(inp.requested_platforms)):
        ok = pl in inp.planning_scope and pl in inp.known_platforms
        if not ok:
            vetoes.append(f"VETO: platform {pl!r} is disabled or outside the planning scope")
        rows.append({"platform": pl, "decision": "IN_PLANNING_SCOPE" if ok else "VETO_DISABLED",
                     "live": False})
    for r in sorted(inp.rights, key=lambda x: x.asset_id):
        if not r.rights_ref:
            findings.append(f"{r.asset_id}: {r.right_kind} rights reference missing")
        rows.append({"asset_id": r.asset_id, "right_kind": r.right_kind, "rights_ref": r.rights_ref,
                     "status": "PENDING_INDEPENDENT_VERIFICATION", "production_right": False})
    for u in sorted(inp.data_uses, key=lambda x: x.use_id):
        if u.kind == "cross_brand_memory":
            vetoes.append(f"VETO: {u.use_id}: cross-brand memory sharing is disabled")
            d = "VETO"
        elif u.kind == "client_data_to_provider" and not u.approval_ref:
            vetoes.append(f"VETO: {u.use_id}: client data to a provider without an approval reference")
            d = "VETO"
        else:
            d = "PENDING_INDEPENDENT_REVIEW"
        rows.append({"use_id": u.use_id, "kind": u.kind, "decision": d})
    decision = "VETO" if vetoes else "HOLD_PENDING_INDEPENDENT_REVIEW"
    rows.append({"decision": decision, "production_rights_assumed": False,
                 "live_publishing_enabled": inp.live_publishing_enabled, "approval_separation": "R16-02 enforced"})
    holds = vetoes + ["compliance readiness needs an independent human compliance review (independent veto)"]
    return _done(_ev(5, "O41", rows, findings, holds, inp.prior_sha256))


# ==== step 6: A01 O01 go/no-go decision request =======================================================
class StepSummary(SkillModel):
    step: int
    capability_id: str
    status: str
    holds: int
    findings: int


class GoNoGoInput(SkillModel):
    scope: ScopeRef
    steps: tuple[StepSummary, ...]  # steps 1-5 (builder, from the sealed outputs)
    activation_phases: tuple[ActivationPhaseIn, ...] = ()
    rollback_ref: str | None = None
    prior_sha256: str | None


def go_no_go_request(rt: StepRuntime, inp: GoNoGoInput) -> HandlerResult:
    """O01 (W25 step 6): consolidate readiness, gaps, phased P0-P3 activation, required approvals and rollback into
    a go/no-go decision REQUEST. Never a GO: T50 belongs to an authorized named human after T47."""
    rt.use_tool("decision queue")
    statuses = [s.status for s in inp.steps]
    rec = ("NO_GO" if "P0_OPEN" in statuses else
           "NOT_READY" if any(s not in ("PREPARED_PENDING_REVIEW",) for s in statuses) or len(statuses) < 5
           else "READY_FOR_INDEPENDENT_T47_REVIEW")
    findings: list[str] = []
    if not inp.rollback_ref:
        findings.append("no rollback reference: a go/no-go request needs a rollback plan")
    for a in inp.activation_phases:
        if not a.owner:
            findings.append(f"{a.feature} ({a.phase}): no accountable owner")
    rows: list[dict[str, Any]] = [{"step": s.step, "capability_id": s.capability_id, "status": s.status,
                                   "holds": s.holds, "findings": s.findings} for s in inp.steps]
    rows.append({"activation": [{"feature": a.feature, "phase": a.phase, "experimental": a.experimental,
                                 "owner": a.owner} for a in sorted(inp.activation_phases,
                                                                   key=lambda x: (x.phase, x.feature))],
                 "experimental_scope": sorted(a.feature for a in inp.activation_phases if a.experimental)})
    rows.append({"recommendation": rec, "rollback_ref": inp.rollback_ref,
                 "required_approvals": [{"gate": g, "status": "PENDING"} for g in GATES_PENDING],
                 "go_recorded": False, "human_approval_ref": None, "signed": False})
    return _done(_ev(6, "O01", rows, findings, [T50_HOLD], inp.prior_sha256))


# ==== step 7: A45 C045 canary and release record (BLOCKED: T51) =======================================
class CanaryInput(SkillModel):
    scope: ScopeRef
    canary: CanaryPlanIn | None = None
    planning_scope: tuple[str, ...]  # settings (builder)
    prior_sha256: str | None


def canary_plan(rt: StepRuntime, inp: CanaryInput) -> HandlerResult:
    """C045 (W25 step 7): the canary is T51 and needs a recorded T50 GO, so this prepares and checks the plan only.
    Nothing is enabled, flagged, published or expanded; no release record is created."""
    rt.use_tool("telemetry")
    findings: list[str] = []
    c = inp.canary
    if c is None:
        findings.append("no canary plan supplied")
        plan: dict[str, Any] = {"plan": None}
    else:
        if c.targets != 1:
            findings.append("T51 allows exactly one canary route/asset")
        if c.platform not in inp.planning_scope:
            findings.append(f"canary platform {c.platform!r} is outside the planning scope")
        if not c.exit_criteria:
            findings.append("exit criteria required before any expansion")
        findings += [f"exit criterion claims guaranteed traffic: {e!r}" for e in c.exit_criteria if GUARANTEE.search(e)]
        if not c.rollback_ref:
            findings.append("canary plan has no rollback reference")
        plan = {"plan": {"route_id": c.route_id, "platform": c.platform, "asset_ref": c.asset_ref,
                         "exit_criteria": list(c.exit_criteria), "rollback_ref": c.rollback_ref,
                         "targets": c.targets}}
    rows = [plan, {"canary_enabled": False, "receipts": [], "active_feature_flags": [], "expanded": False,
                   "release_record": "NOT_CREATED", "requires": "T50 GO (named human) then T51 via the sole "
                                                                "publication gateway"}]
    return _done(_ev(7, "C045", rows, findings, [T51_HOLD], inp.prior_sha256, blocked=True))


def _t(name: str) -> str:
    return f"test_b7e_w25::{name}"


def _impl(role: str, cap: str, inp: type[SkillModel], fn: Any, tools: set[str], test: str) -> Implementation:
    return Implementation(role, cap, frozenset({"W25"}), inp, W25Evidence, frozenset(tools), fn, (_t(test),),
                          "1.0.0-sandbox", uses_provider=False)


B7E_W25_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    _impl("A44", "C042", CoverageInput, coverage_matrix, {"audit logs", "read-only trace review"},
          "test_s1_coverage_blocks_lane_with_p0_gap"),
    _impl("A46", "O46", SecurityInput, security_report, {"security audit console", "IAM grant metadata"},
          "test_s2_security_weak_rls_and_failed_test_are_p0"),
    _impl("A47", "O47", RecoveryInput, recovery_evidence, {"workflow checkpoint"},
          "test_s3_recovery_production_drill_is_p0_and_missing_drills_hold"),
    _impl("A37", "C050", MetricInput, metric_integrity, {"approved KPI dashboard"},
          "test_s4_metric_invented_and_mislabelled_rejected"),
    _impl("A41", "O41", ComplianceInput, compliance_readiness, {"policy registry", "hold and approval system"},
          "test_s5_compliance_vetoes_and_never_assumes_rights"),
    _impl("A01", "O01", GoNoGoInput, go_no_go_request, {"decision queue"},
          "test_s6_go_no_go_is_a_request_never_a_go"),
    _impl("A45", "C045", CanaryInput, canary_plan, {"telemetry"},
          "test_s7_canary_is_blocked_plan_only"),
)

__all__ = ["B7E_W25_IMPLEMENTATIONS", "W25Evidence", "GATES_PENDING", "T50_HOLD", "T51_HOLD"]
