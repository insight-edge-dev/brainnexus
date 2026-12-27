"""Sandbox implementations for W18 "Performance diagnostics and controlled optimization".

Starts with an unusual metric, a cohort review, a missed goal, a trend or the end of a content cycle. W18 works
ONLY from earlier W16/W17 executions that a named human approved (GO of the exact report hash); it refuses any
other source, an insufficient-evidence report and a synthetic-only report (synthetic is never used as real). Seven
steps in the spec's order:

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A38 Analytics | C048 (W18 variant, pinned) | Diagnosed signal with data status |
| 2 | A37 Performance Director | C050 (W18 variant) | Prioritized diagnostic hypotheses |
| 3 | A04 Decision Intelligence | O04 (W18 variant) | Recommendation and alternatives |
| 4 | A39 Experimentation | C049 Controlled creative experimentation (pinned) | Approved bounded experiment plan |
| 5 | A35 CTA Optimization | C044 CTA copy and placement (pinned) | Versioned experimental variants |
| 6 | A40 Learning & Optimization | O40 (W18 variant) | Validated or inconclusive experiment record |
| 7 | A48 Knowledge & Memory | C035 (W18 variant) | Procedural memory update |

Everything is a proposal: the experiment plan is PROPOSED until a human approves it, variants are specifications
that are never applied, the experiment record is INCONCLUSIVE_NOT_RUN (nothing was exposed or measured), and the
memory update is a brand-scoped proposal that writes nothing. Even after GO the proposal is recorded only.
A target metric that improved while a guardrail metric got worse gives the record ``GUARDRAIL_BREACH``: hold and
revert, no experiment, no variants, and the Learning Center refuses to learn from it (RC4 T059, Mission 44).
``EXPERIMENT_DEFAULTS`` are sandbox configuration, not a statistical claim about any platform.
"""

from __future__ import annotations

from typing import Any, Literal

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_analytics import ScopeRef, seal, sha

EXPERIMENT_DEFAULTS = {"window_days": 14, "min_observations_per_arm": 30, "max_simultaneous_changes": 1}
SOURCE_WORKFLOWS = frozenset({"W16", "W17"})
HYPOTHESES = {  # metric family -> deterministic candidate explanations (never a single-cause claim)
    "reach": ("distribution or recommendation exposure on the platform changed",
              "topic or format fit for the audience changed", "publishing time or cadence changed"),
    "engagement": ("content format or length changed", "call to action wording or placement changed",
                   "audience mix in the window changed"),
    "conversion": ("call to action wording or placement changed", "landing step friction changed",
                   "link tagging coverage changed (measurement)"),
}
FAMILY = {"views": "reach", "impressions": "reach", "reach": "reach", "followers": "reach", "subscribers": "reach",
          "clicks": "conversion", "qualified_visits": "conversion", "verified_outcomes": "conversion",
          "click_through_rate": "conversion"}


# RC4 T059: a target that improves never excuses one of these getting worse in the same two windows of the same channel
GUARDRAILS = {"retention_rate": "higher", "average_view_duration": "higher", "engagement_rate": "higher",
              "verified_outcomes": "higher", "complaints": "lower", "corrections": "lower"}
GUARDRAIL_TOLERANCE_PCT = 5.0  # sandbox configuration: a smaller move is noise, not a breach


class SourceRef(SkillModel):
    execution_id: str
    found: bool
    workflow: str | None = None
    status: str | None = None
    approval_decision: str | None = None
    approver_id: str | None = None
    requester_id: str | None = None
    payload_sha256: str | None = None
    approved_sha256: str | None = None
    verdict: str | None = None
    measurement_changed: bool = False
    facts: tuple[dict[str, Any], ...] = ()
    window_start_at: str | None = None
    window_end_at: str | None = None


def source_refusals(s: SourceRef, requester: str) -> list[str]:
    r = []
    if not s.found:
        return [f"{s.execution_id}: not found in this tenant/brand scope"]
    if s.workflow not in SOURCE_WORKFLOWS:
        r.append(f"{s.execution_id}: {s.workflow} is not a W16/W17 metric or attribution run")
    if s.approval_decision != "GO":
        r.append(f"{s.execution_id}: not approved by a named human (decision {s.approval_decision or 'none'})")
    elif s.approved_sha256 != s.payload_sha256:
        r.append(f"{s.execution_id}: the approval does not cover this exact report hash")
    if s.approver_id is not None and s.approver_id == s.requester_id:
        r.append(f"{s.execution_id}: approved by its own requester (self-approval is not verification)")
    if s.verdict in ("INSUFFICIENT_EVIDENCE", None) or not s.facts:
        r.append(f"{s.execution_id}: insufficient evidence (no usable recorded facts; figures of Telegram and of a single region stay in the report)")
    elif s.verdict == "SYNTHETIC_ONLY":
        r.append(f"{s.execution_id}: synthetic-only evidence cannot be used as real evidence")
    return r


# ---- 1. A38 / C048 (W18): diagnosed signal with data status -----------------------------------------
class SignalInput(SkillModel):
    scope: ScopeRef
    as_of: str
    requester_id: str
    trigger: str
    objective_metric: str | None = None
    sources: tuple[SourceRef, ...]


class DiagnosedSignal(SkillModel):
    decision: Literal["DIAGNOSED", "REFUSED"]
    refusals: tuple[str, ...]
    source_execution_ids: tuple[str, ...]
    data_status: Literal["COMPARABLE", "SINGLE_WINDOW", "INSTRUMENT_AUDIT_REQUIRED", "NONE"]
    audit_reasons: tuple[str, ...]
    signals: tuple[dict[str, Any], ...]
    used_fact_ids: tuple[str, ...]
    guardrails: tuple[dict[str, Any], ...] = ()
    prior_sha256: None = None
    sha256: str


def _like_windows(fs: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """The newest fact and the newest earlier one of the same length that does not overlap it."""
    fs = sorted(fs, key=lambda f: f["window_start_at"])
    return fs[-1], next((p for p in reversed(fs[:-1]) if p["window_days"] == fs[-1]["window_days"]
                         and p["window_end_at"] <= fs[-1]["window_start_at"]), None)


def _guardrails(groups: dict[tuple[str, str, str, str], list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Every guardrail metric that got worse on a channel (and segment) where a target metric improved."""
    moves = []
    for (plat, ch, metric, seg), fs in sorted(groups.items()):
        cur, prev = _like_windows(fs)
        if prev is None or len({f["definition_version"] for f in fs}) > 1:
            continue
        base, now = prev["value"], cur["value"]
        moves.append({"at": (plat, ch, seg), "metric": metric, "previous": base, "current": now,
                      "change_pct": round((now - base) / base * 100, 2) if base else None,
                      "fact_ids": [prev["fact_id"], cur["fact_id"]]})
    out = []
    for m in moves:
        better = GUARDRAILS.get(m["metric"])
        if better is None:
            continue
        worse = (m["current"] - m["previous"]) * (-1 if better == "higher" else 1)
        breached = worse > 0 and (m["change_pct"] is None or abs(m["change_pct"]) > GUARDRAIL_TOLERANCE_PCT)
        gained = [x["metric"] for x in moves if x["at"] == m["at"] and x["metric"] not in GUARDRAILS
                  and x["current"] > x["previous"]]
        if breached and gained:
            out.append({"platform": m["at"][0], "channel_id": m["at"][1], "segment": m["at"][2] or None,
                        "metric": m["metric"], "previous_value": m["previous"], "current_value": m["current"],
                        "change_pct": m["change_pct"], "fact_ids": m["fact_ids"], "improved": gained})
    return out


def diagnosed_signal(rt: StepRuntime, inp: SignalInput) -> HandlerResult:
    rt.use_tool("schema validation")
    refusals = [x for s in inp.sources for x in source_refusals(s, inp.requester_id)]
    ids = tuple(s.execution_id for s in inp.sources)
    if refusals:
        out = seal(DiagnosedSignal, {"decision": "REFUSED", "refusals": tuple(refusals), "source_execution_ids": ids,
                                     "data_status": "NONE", "audit_reasons": (), "signals": (), "used_fact_ids": ()})
        return HandlerResult(ResultStatus.HELD, out, tuple(refusals), 0.0)
    facts = [f for s in inp.sources for f in s.facts
             if f.get("usable") and f.get("status") == "RECORDED" and not f.get("synthetic")]
    everything: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for f in facts:
        everything.setdefault((f["platform"], f["channel_id"], f["metric"], f.get("segment") or ""), []).append(f)
    guardrails = _guardrails(everything)  # judged on every fact, also when the run looks at one objective metric
    if inp.objective_metric:
        facts = [f for f in facts if f["metric"] == inp.objective_metric]
    audit = [f"{s.execution_id}: measurement definition changed within the run" for s in inp.sources
             if s.measurement_changed]
    by_key: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
    for f in facts:
        by_key.setdefault((f["platform"], f["channel_id"], f["metric"], f.get("segment") or ""), []).append(f)
    signals = []
    for (plat, ch, metric, seg), fs in sorted(by_key.items()):
        if len({f["definition_version"] for f in fs}) > 1:
            audit.append(f"{plat}/{ch}/{metric}: definition versions differ between windows")
            continue
        cur, prev = _like_windows(fs)
        sig: dict[str, Any] = {"platform": plat, "channel_id": ch, "metric": metric, "segment": seg or None,
                               "current_value": cur["value"],
                               "current_fact_id": cur["fact_id"], "window_days": cur["window_days"],
                               "evidence_class": cur["evidence_class"]}
        if prev is None:
            sig.update(kind="LEVEL_ONLY", change_pct=None, previous_value=None, previous_fact_id=None,
                       note="one comparable window only: no trend is claimed")
        else:
            base = prev["value"]
            chg = round((cur["value"] - base) / base * 100, 2) if base else None
            sig.update(kind="CHANGE", change_pct=chg, previous_value=base, previous_fact_id=prev["fact_id"],
                       note="like windows (same length, no overlap)" if base else
                       "baseline is zero: percentage change undefined (not reported as infinite)")
        signals.append(sig)
    signals.sort(key=lambda s: (-(abs(s["change_pct"]) if s["change_pct"] is not None else -1), s["metric"]))
    status = "INSTRUMENT_AUDIT_REQUIRED" if audit else (
        "COMPARABLE" if any(s["kind"] == "CHANGE" for s in signals) else "SINGLE_WINDOW" if signals else "NONE")
    if not signals and not audit:
        refusals.append("no usable recorded fact for the requested metric: insufficient evidence")
    out = seal(DiagnosedSignal, {"decision": "REFUSED" if refusals else "DIAGNOSED", "refusals": tuple(refusals),
                                 "source_execution_ids": ids, "data_status": status, "audit_reasons": tuple(audit),
                                 "signals": tuple(signals), "used_fact_ids": tuple(sorted(f["fact_id"] for f in facts)),
                                 "guardrails": tuple(guardrails)})
    if refusals:
        return HandlerResult(ResultStatus.HELD, out, tuple(refusals), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.8)


# ---- 2. A37 / C050 (W18): prioritized diagnostic hypotheses -----------------------------------------
class HypothesisInput(SkillModel):
    scope: ScopeRef
    signal: DiagnosedSignal


class Hypotheses(SkillModel):
    items: tuple[dict[str, Any], ...]
    cause_claimed: Literal[False] = False
    rule: str
    prior_sha256: str
    sha256: str


def diagnostic_hypotheses(rt: StepRuntime, inp: HypothesisInput) -> HandlerResult:
    rt.use_tool("review and recommendation queue")
    items = []
    n_metrics = len({s["metric"] for s in inp.signal.signals})
    for rank, s in enumerate(inp.signal.signals[:3], start=1):
        fam = FAMILY.get(s["metric"], "engagement")
        cands = list(HYPOTHESES[fam])
        if inp.signal.data_status == "INSTRUMENT_AUDIT_REQUIRED":
            cands.insert(0, "the measurement itself changed (instrument audit first)")
        for i, h in enumerate(cands):
            items.append({"hypothesis_id": f"hyp-{sha([s['current_fact_id'], h])[:12]}", "priority": rank,
                          "signal_metric": s["metric"], "platform": s["platform"], "channel_id": s["channel_id"],
                          "statement": f"{s['metric']} {('moved ' + str(s['change_pct']) + '%') if s['change_pct'] is not None else 'level'}"
                                       f" may relate to: {h}", "status": "UNTESTED",
                          "confidence": "low" if n_metrics < 2 else "moderate",
                          "supporting_fact_ids": [x for x in (s["current_fact_id"], s.get("previous_fact_id")) if x],
                          "needs_evidence": "a second, independent metric and a bounded experiment",
                          "candidate_variable": "cta" if "call to action" in h else "other", "order": i})
    out = seal(Hypotheses, {"items": tuple(items), "rule": "several hypotheses per signal; one metric never proves a "
                            "cause; every hypothesis stays UNTESTED until an approved experiment",
                            "prior_sha256": inp.signal.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.7)


# ---- 3. A04 / O04 (W18): recommendation and alternatives --------------------------------------------
class RecommendationInput(SkillModel):
    scope: ScopeRef
    regulated: bool
    signal: DiagnosedSignal
    hypotheses: Hypotheses


class Recommendation(SkillModel):
    recommendation: dict[str, Any]
    alternatives: tuple[dict[str, Any], ...]
    threshold_level: Literal["L1", "L2", "L3", "L4"]
    approval_level: Literal["sandbox_review", "L4_qualified_human"]
    compliance_hold: bool
    status: Literal["PROPOSED", "HELD_FOR_COMPLIANCE"]
    applied: Literal[False] = False
    prior_sha256: str
    sha256: str


def recommend(rt: StepRuntime, inp: RecommendationInput) -> HandlerResult:
    rt.use_tool("read-only evidence")
    rt.use_tool("decision register")
    audit = inp.signal.data_status == "INSTRUMENT_AUDIT_REQUIRED"
    cta = next((h for h in inp.hypotheses.items if h["candidate_variable"] == "cta"), None)
    top = cta or (inp.hypotheses.items[0] if inp.hypotheses.items else None)
    if audit or top is None:
        rec = {"action": "instrument_audit", "summary": "audit the measurement before any strategic conclusion",
               "hypothesis_id": None, "variable": None}
        level = "L1"
    elif inp.signal.guardrails:
        g = inp.signal.guardrails[0]
        rec = {"action": "hold_and_revert", "hypothesis_id": None, "variable": None,
               "summary": f"hold the change on {g['platform']} {g['channel_id']} and return to the earlier version:"
                          f" {', '.join(g['improved'])} improved but {g['metric']} got worse"}
        level = "L2"
    else:
        rec = {"action": "bounded_experiment", "hypothesis_id": top["hypothesis_id"],
               "variable": "cta_copy_and_placement" if top is cta else "single_content_variable",
               "summary": f"test one change on {top['platform']} {top['channel_id']}: {top['statement']}"}
        level = "L2"
    if inp.regulated:
        level = "L4"
    alts = ({"action": "continue_observing", "summary": "keep the current strategy; collect another like window"},
            {"action": "no_change", "summary": "record the signal only; no experiment"})
    out = seal(Recommendation, {"recommendation": rec, "alternatives": alts, "threshold_level": level,
                                "approval_level": "L4_qualified_human" if level == "L4" else "sandbox_review",
                                "compliance_hold": inp.regulated,
                                "status": "HELD_FOR_COMPLIANCE" if inp.regulated else "PROPOSED",
                                "prior_sha256": inp.hypotheses.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.7)


# ---- 4. A39 / C049: bounded experiment plan (proposed) ----------------------------------------------
class ExperimentInput(SkillModel):
    scope: ScopeRef
    signal: DiagnosedSignal
    recommendation: Recommendation


class ExperimentPlan(SkillModel):
    experiment_id: str | None
    status: Literal["PROPOSED_PENDING_APPROVAL", "NOT_PLANNED"]
    reason: str
    variable: str | None
    platform: str | None
    channel_id: str | None
    window_days: int
    min_observations_per_arm: int
    simultaneous_changes: int
    permitted_features: tuple[str, ...]
    prohibited: tuple[str, ...]
    stop_rules: tuple[str, ...]
    prior_sha256: str
    sha256: str


def experiment_plan(rt: StepRuntime, inp: ExperimentInput) -> HandlerResult:
    rt.use_tool("experiment registry")
    rec = inp.recommendation.recommendation
    planned = rec["action"] == "bounded_experiment"
    sig = next((s for s in inp.signal.signals), None)
    body = {"experiment_id": f"exp-{sha([inp.scope.brand_id, rec.get('hypothesis_id')])[:12]}" if planned else None,
            "status": "PROPOSED_PENDING_APPROVAL" if planned else "NOT_PLANNED",
            "reason": "one variable, predeclared window; runs only after a named human approves" if planned
            else "a guardrail got worse: the change is held, not tested further" if rec["action"] == "hold_and_revert"
            else "no experiment while the measurement needs an audit", "variable": rec.get("variable"),
            "platform": sig["platform"] if planned and sig else None,
            "channel_id": sig["channel_id"] if planned and sig else None,
            "window_days": EXPERIMENT_DEFAULTS["window_days"],
            "min_observations_per_arm": EXPERIMENT_DEFAULTS["min_observations_per_arm"],
            "simultaneous_changes": 1 if planned else 0,
            "permitted_features": ("organic variant on the same channel using native features only",),
            "prohibited": ("paid promotion or traffic purchase", "simultaneous changes", "exposure manipulation",
                           "automatic rollout"),
            "stop_rules": ("compliance harm -> stop", "instrumentation mismatch -> suspend interpretation",
                           "insufficient observations -> continue within the window or inconclusive"),
            "prior_sha256": inp.recommendation.sha256}
    return HandlerResult(ResultStatus.COMPLETED, seal(ExperimentPlan, body), (), 0.8)


# ---- 5. A35 / C044: versioned experimental variants (specifications) --------------------------------
class VariantInput(SkillModel):
    scope: ScopeRef
    plan: ExperimentPlan


class Variants(SkillModel):
    variants: tuple[dict[str, Any], ...]
    applied: Literal[False] = False
    traffic_purchase: Literal[False] = False
    prior_sha256: str
    sha256: str


def experimental_variants(rt: StepRuntime, inp: VariantInput) -> HandlerResult:
    rt.use_tool("CTA variant editor")
    rt.use_tool("experiment requests")
    vs: list[dict[str, Any]] = []
    if inp.plan.status == "PROPOSED_PENDING_APPROVAL":
        specs = [("control", "keep the current call to action unchanged (reference only, not copied)"),
                 ("variant_b", "move the call to action to the first line and phrase it as one clear next step"
                  if inp.plan.variable == "cta_copy_and_placement" else "change only the declared variable")]
        for arm, spec in specs:
            vs.append({"variant_id": f"{inp.plan.experiment_id}-{arm}", "arm": arm, "version": 1, "spec": spec,
                       "spec_sha256": sha([inp.plan.experiment_id, arm, spec]), "status": "SPECIFICATION",
                       "applied": False})
    out = seal(Variants, {"variants": tuple(vs), "prior_sha256": inp.plan.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.8)


# ---- 6. A40 / O40 (W18): validated or inconclusive experiment record --------------------------------
class RecordInput(SkillModel):
    scope: ScopeRef
    plan: ExperimentPlan
    variants: Variants
    guardrails: tuple[dict[str, Any], ...] = ()  # step 1: guardrail metrics that got worse


class ExperimentRecord(SkillModel):
    experiment_id: str | None
    outcome: Literal["INCONCLUSIVE_NOT_RUN", "NO_EXPERIMENT", "GUARDRAIL_BREACH"]
    observations_per_arm: None = None
    guardrail_breaches: tuple[dict[str, Any], ...] = ()
    reasons: tuple[str, ...]
    rule_promotion: Literal[False] = False
    prior_sha256: str
    sha256: str


def experiment_record(rt: StepRuntime, inp: RecordInput) -> HandlerResult:
    rt.use_tool("experiment evidence")
    rt.use_tool("learning registry")
    if inp.guardrails:
        why = [f"{g['metric']} moved from {g['previous_value']} to {g['current_value']} on {g['channel_id']} while"
               f" {', '.join(g['improved'])} improved" for g in inp.guardrails]
        out = seal(ExperimentRecord, {
            "experiment_id": None, "outcome": "GUARDRAIL_BREACH", "guardrail_breaches": inp.guardrails,
            "reasons": (*why, "the change is held for this brand and channel; no rule is promoted from it"),
            "prior_sha256": inp.variants.sha256})
        return HandlerResult(ResultStatus.COMPLETED, out, tuple(why), 0.9)
    ran = inp.plan.status == "PROPOSED_PENDING_APPROVAL"
    out = seal(ExperimentRecord, {
        "experiment_id": inp.plan.experiment_id, "outcome": "INCONCLUSIVE_NOT_RUN" if ran else "NO_EXPERIMENT",
        "reasons": ("the experiment has not run: nothing was exposed or measured (no result is invented)",
                    f"below the predeclared minimum of {inp.plan.min_observations_per_arm} observations per arm",
                    "no rule is promoted from an untested hypothesis"), "prior_sha256": inp.variants.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.9)


# ---- 7. A48 / C035 (W18): procedural memory update (proposal) ----------------------------------------
class MemoryInput(SkillModel):
    scope: ScopeRef
    signal: DiagnosedSignal
    recommendation: Recommendation
    record: ExperimentRecord


class MemoryProposal(SkillModel):
    proposal_id: str
    items: tuple[dict[str, Any], ...]
    namespace: str
    cross_brand: Literal[False] = False
    memory_write: Literal["NONE"] = "NONE"
    status: Literal["PROPOSED"] = "PROPOSED"
    prior_sha256: str
    sha256: str


def memory_proposal(rt: StepRuntime, inp: MemoryInput) -> HandlerResult:
    rt.use_tool("versioned memory store")
    pid = f"opt-{sha([inp.scope.tenant_id, inp.scope.brand_id, inp.signal.sha256, inp.recommendation.sha256])[:16]}"
    items = ({"kind": "procedural_note", "status": "HYPOTHESIS_UNDER_REVIEW",
              "text": f"{inp.recommendation.recommendation['summary']} (experiment {inp.record.outcome})",
              "source_execution_ids": list(inp.signal.source_execution_ids), "fact_ids": list(inp.signal.used_fact_ids)},)
    out = seal(MemoryProposal, {"proposal_id": pid, "items": items, "namespace": f"brand:{inp.scope.brand_id}",
                                "prior_sha256": inp.record.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.9)


def _t(name: str) -> str:
    return f"test_cb_analytics_skills::{name}"


W18 = frozenset({"W18"})
W18_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A38", "C048", W18, SignalInput, DiagnosedSignal, frozenset({"schema validation"}), diagnosed_signal,
                   (_t("test_w18_refuses_unapproved_self_approved_synthetic_and_insufficient_sources"),
                    _t("test_w18_signal_compares_like_windows_and_audits_measurement_changes")), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A37", "C050", W18, HypothesisInput, Hypotheses, frozenset({"review and recommendation queue"}),
                   diagnostic_hypotheses, (_t("test_w18_chain_and_finalize"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A04", "O04", W18, RecommendationInput, Recommendation,
                   frozenset({"read-only evidence", "decision register"}), recommend,
                   (_t("test_w18_regulated_property_needs_l4_and_compliance_hold"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A39", "C049", W18, ExperimentInput, ExperimentPlan, frozenset({"experiment registry"}),
                   experiment_plan, (_t("test_w18_chain_and_finalize"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A35", "C044", W18, VariantInput, Variants, frozenset({"CTA variant editor", "experiment requests"}),
                   experimental_variants, (_t("test_w18_chain_and_finalize"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A40", "O40", W18, RecordInput, ExperimentRecord,
                   frozenset({"experiment evidence", "learning registry"}), experiment_record,
                   (_t("test_w18_chain_and_finalize"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A48", "C035", W18, MemoryInput, MemoryProposal, frozenset({"versioned memory store"}),
                   memory_proposal, (_t("test_w18_chain_and_finalize"),), "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["W18_IMPLEMENTATIONS", "EXPERIMENT_DEFAULTS", "source_refusals", "SourceRef"]
