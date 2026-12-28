"""Sandbox implementations for W17 "First-party attribution and conversion reporting".

Trigger: a permitted click or journey event, a qualified visit, or an outcome that was confirmed. The website scope is
PENDING an owner decision, so every first-party event is manually recorded evidence or explicitly synthetic (never
tracked, fetched or inferred), and it carries no personal identity. Five steps in the spec's order:

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A36 Attribution Intelligence | C125 Verified conversion ingestion (pinned) | Accepted or rejected events |
| 2 | A45 Systems Operations | C045 (W17 variant) | Event fact + rejection log |
| 3 | A38 Analytics | C127 First-party content interaction (pinned) | Funnel records |
| 4 | A36 Attribution Intelligence | C126 Attribution journey and privacy (pinned) | Attribution record |
| 5 | A37 Performance Director | C050 (W17 variant) | Outcome report |

Rules: consent withdrawn -> rejected (processing stops); no recorded consent -> rejected (no unauthorized
tracking); identity-like content -> rejected (no sensitive identity inference); a repeated event id is ignored with
an audit entry (never double counted); a missing link tag -> explicitly unlinked; native observations stay apart
from first-party events; attribution rests on tagged-link evidence only, carries a confidence and says that
correlation is not causation; never an identity across platforms; no cost, contribution or financial metric;
comparisons only between like periods (same length, no overlap, same evidence classes, fresh).
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any, Literal

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_analytics import (
    EVIDENCE_CLASS,
    MetricFact,
    Observation,
    ScopeRef,
    Window,
    parse_ts,
    seal,
    sha,
    window_days,
)

FRESHNESS_DAYS = 30  # sandbox configuration: a report window older than this is stale for comparison
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[a-z]{2,}", re.I)
_PHONE = re.compile(r"\+\d[\d\s().-]{7,}\d|\b\d{9,}\b")  # international number or 9+ digits
STAGES = ("click", "qualified_visit", "verified_outcome")
STAGE_METRIC = {"click": "clicks", "qualified_visit": "qualified_visits", "verified_outcome": "verified_outcomes"}


class Event(SkillModel):
    event_id: str
    kind: Literal["click", "qualified_visit", "verified_outcome"]
    occurred_at: str
    source: Literal["manual_evidence", "synthetic", "signed_report"]
    evidence_ref: str
    synthetic: bool
    consent: Literal["granted", "withdrawn", "not_recorded"]
    link_tag: str | None = None
    origin_platform: str | None = None
    content_ref: str | None = None
    outcome_label: str | None = None


# ---- 1. A36 / C125: accepted or rejected events -----------------------------------------------------
class AcceptInput(SkillModel):
    scope: ScopeRef
    as_of: str
    window: Window
    comparison: Window | None = None
    events: tuple[Event, ...]


class EventDecision(SkillModel):
    event: Event
    decision: Literal["ACCEPTED", "REJECTED"]
    period: Literal["current", "comparison", "none"]
    linked: bool
    reasons: tuple[str, ...] = ()


class EventAcceptance(SkillModel):
    decisions: tuple[EventDecision, ...]
    accepted: int
    rejected: int
    first_party_scope: Literal["PENDING"] = "PENDING"
    inferred: Literal[False] = False
    prior_sha256: None = None
    sha256: str


def _period(ts: str, w: Window, c: Window | None) -> Literal["current", "comparison", "none"]:
    if w.start_at <= ts < w.end_at:
        return "current"
    if c is not None and c.start_at <= ts < c.end_at:
        return "comparison"
    return "none"


def accept_events(rt: StepRuntime, inp: AcceptInput) -> HandlerResult:
    rt.use_tool("consent registry")
    rt.use_tool("event reconciler")
    out: list[EventDecision] = []
    for e in inp.events:
        reasons: list[str] = []
        if e.consent == "withdrawn":
            reasons.append("consent withdrawn: processing stopped (deletion per policy)")
        elif e.consent == "not_recorded":
            reasons.append("no recorded consent: not processed (no unauthorized tracking)")
        text = " ".join(x for x in (e.content_ref, e.outcome_label, e.link_tag) if x)
        if _EMAIL.search(text) or _PHONE.search(text):
            reasons.append("identity-like content (email/phone): rejected, no sensitive identity inference")
        if e.occurred_at > inp.as_of:
            reasons.append("event time is in the future")
        per = _period(e.occurred_at, inp.window, inp.comparison)
        if per == "none":
            reasons.append("event outside the reporting and comparison windows")
        out.append(EventDecision(event=e, decision="REJECTED" if reasons else "ACCEPTED", period=per,
                                 linked=e.link_tag is not None, reasons=tuple(reasons)))
    acc = sum(1 for d in out if d.decision == "ACCEPTED")
    res = seal(EventAcceptance, {"decisions": tuple(out), "accepted": acc, "rejected": len(out) - acc})
    return HandlerResult(ResultStatus.COMPLETED, res, (), 1.0)


# ---- 2. A45 / C045 (W17): event facts + rejection log -----------------------------------------------
class EventFactInput(SkillModel):
    scope: ScopeRef
    as_of: str
    acceptance: EventAcceptance
    seen_event_ids: tuple[str, ...] = ()


class EventFact(SkillModel):
    fact_id: str
    event: Event
    period: Literal["current", "comparison"]
    evidence_class: Literal["manual", "synthetic", "recorded"]
    unlinked: bool


class EventFacts(SkillModel):
    facts: tuple[EventFact, ...]
    rejection_log: tuple[dict[str, Any], ...]
    replays_ignored: int
    prior_sha256: str
    sha256: str


def event_facts(rt: StepRuntime, inp: EventFactInput) -> HandlerResult:
    rt.use_tool("telemetry")
    seen, in_run = set(inp.seen_event_ids), set()
    facts: list[EventFact] = []
    log: list[dict[str, Any]] = []
    replays = 0
    for d in inp.acceptance.decisions:
        e = d.event
        if d.decision == "REJECTED":
            log.append({"event_id": e.event_id, "kind": "REJECTED", "reasons": list(d.reasons), "at": inp.as_of})
            continue
        if e.event_id in in_run or e.event_id in seen:
            replays += 1
            log.append({"event_id": e.event_id, "kind": "REPLAY_IGNORED", "at": inp.as_of,
                        "reasons": ["repeated event id: ignored with audit (no double count)"]})
            continue
        in_run.add(e.event_id)
        facts.append(EventFact(fact_id=f"ef-{sha([inp.scope.tenant_id, inp.scope.brand_id, e.event_id])[:16]}",
                               event=e, period=d.period,  # type: ignore[arg-type]
                               evidence_class=EVIDENCE_CLASS[e.source],  # type: ignore[arg-type]
                               unlinked=e.link_tag is None))
    res = seal(EventFacts, {"facts": tuple(facts), "rejection_log": tuple(log), "replays_ignored": replays,
                            "prior_sha256": inp.acceptance.sha256})
    return HandlerResult(ResultStatus.COMPLETED, res, (), 1.0)


# ---- 3. A38 / C127: funnel records ------------------------------------------------------------------
class FunnelInput(SkillModel):
    scope: ScopeRef
    window: Window
    comparison: Window | None = None
    events: EventFacts
    native_observations: tuple[Observation, ...] = ()


class FunnelRecords(SkillModel):
    funnels: tuple[dict[str, Any], ...]
    facts: tuple[MetricFact, ...]
    native_context: tuple[dict[str, Any], ...]
    separation: str
    prior_sha256: str
    sha256: str


def funnel_records(rt: StepRuntime, inp: FunnelInput) -> HandlerResult:
    rt.use_tool("schema validation")
    groups: dict[tuple[str, str, str, str], dict[str, list[EventFact]]] = {}
    for f in inp.events.facts:
        k = (f.period, f.event.origin_platform or "unknown", f.event.link_tag or "unlinked", f.evidence_class)
        groups.setdefault(k, {s: [] for s in STAGES})[f.event.kind].append(f)
    funnels, facts = [], []
    for (per, origin, tag, ev), st in sorted(groups.items()):
        w = inp.window if per == "current" else inp.comparison
        assert w is not None
        counts = {s: len(st[s]) for s in STAGES}
        ratios = {}
        for a, b in (("click", "qualified_visit"), ("qualified_visit", "verified_outcome")):
            ratios[f"{b}_per_{a}"] = round(counts[b] / counts[a], 4) if counts[a] else None
        funnels.append({"period": per, "origin_platform": origin, "link_tag": tag, "evidence_class": ev,
                        "synthetic": ev == "synthetic", "counts": counts, "calculated_ratios": ratios,
                        "event_ids": sorted(x.event.event_id for s in STAGES for x in st[s])})
        for s in STAGES:
            refs = sorted(x.event.evidence_ref for x in st[s])
            facts.append(MetricFact(
                fact_id=f"mf-{sha([per, origin, tag, ev, s, w.start_at, w.end_at])[:16]}", version=1,
                platform="website", channel_id=f"{inp.scope.brand_id}-website", metric=STAGE_METRIC[s],
                value=float(counts[s]), unit="count", status="RECORDED", measure_class="first_party",
                evidence_class=ev, synthetic=ev == "synthetic",  # type: ignore[arg-type]
                window_start_at=w.start_at, window_end_at=w.end_at, window_days=window_days(w.start_at, w.end_at),
                observed_at=w.end_at, definition_version=1, record_id=f"funnel:{per}:{origin}:{tag}", segment=f"{origin}/{tag}/{ev}",
                evidence_ref=";".join(refs)[:200] or "no events recorded for this stage"))
    native = tuple({"observation_id": o.observation_id, "platform": o.platform, "metric": o.metric, "value": o.value,
                    "source": o.source, "region": o.region, "kept_separate": True} for o in inp.native_observations)
    res = seal(FunnelRecords, {"funnels": tuple(funnels), "facts": tuple(facts), "native_context": native,
                               "separation": "native observations are listed as context only and never merged "
                                             "into first-party funnel counts", "prior_sha256": inp.events.sha256})
    return HandlerResult(ResultStatus.COMPLETED, res, (), 1.0)


# ---- 4. A36 / C126: attribution record --------------------------------------------------------------
class AttributionInput(SkillModel):
    scope: ScopeRef
    events: EventFacts
    funnel: FunnelRecords


class AttributionRecord(SkillModel):
    claims: tuple[dict[str, Any], ...]
    attributed: int
    unattributed: int
    method: str
    causality: str
    identity: str
    prior_sha256: str
    sha256: str


def attribution_record(rt: StepRuntime, inp: AttributionInput) -> HandlerResult:
    rt.use_tool("event reconciler")
    rt.use_tool("consent registry")
    cur = [f for f in inp.events.facts if f.period == "current"]
    claims = []
    for o in sorted((f for f in cur if f.event.kind == "verified_outcome"), key=lambda f: f.event.occurred_at):
        tag = o.event.link_tag
        clicks = sorted((f for f in cur if f.event.kind == "click" and tag and f.event.link_tag == tag
                         and f.event.occurred_at <= o.event.occurred_at), key=lambda f: f.event.occurred_at)
        if not clicks:
            claims.append({"outcome_event_id": o.event.event_id, "status": "UNATTRIBUTED", "link_tag": tag,
                           "confidence": "none", "evidence": [{"event_id": o.event.event_id,
                                                               "evidence_ref": o.event.evidence_ref}],
                           "reason": "no tagged click before this outcome: explicitly unlinked (never guessed)"})
            continue
        c = clicks[-1]
        visit = any(f.event.kind == "qualified_visit" and f.event.link_tag == tag
                    and c.event.occurred_at <= f.event.occurred_at <= o.event.occurred_at for f in cur)
        chain = [c, o]
        synthetic = any(f.evidence_class == "synthetic" for f in chain)
        conf = "none_synthetic" if synthetic else "medium" if visit else "low"
        claims.append({"outcome_event_id": o.event.event_id, "status": "ATTRIBUTED_TAGGED_LINK", "link_tag": tag,
                       "origin_platform": c.event.origin_platform, "content_ref": c.event.content_ref,
                       "confidence": conf, "qualified_visit_on_path": visit, "synthetic": synthetic,
                       "evidence": [{"event_id": f.event.event_id, "evidence_ref": f.event.evidence_ref}
                                    for f in chain],
                       "reason": "last tagged click before the outcome (correlation, not proof of causation)"})
    att = sum(1 for c in claims if c["status"] == "ATTRIBUTED_TAGGED_LINK")
    res = seal(AttributionRecord, {
        "claims": tuple(claims), "attributed": att, "unattributed": len(claims) - att,
        "method": "tagged link, last tagged click before the outcome, same reporting window",
        "causality": "correlation only: an attribution claim does not prove that the content caused the outcome",
        "identity": "no person-level identity; nothing is linked across platforms", "prior_sha256": inp.funnel.sha256})
    return HandlerResult(ResultStatus.COMPLETED, res, (), 0.8)


# ---- 5. A37 / C050 (W17): outcome report ------------------------------------------------------------
class OutcomeInput(SkillModel):
    scope: ScopeRef
    as_of: str
    window: Window
    comparison: Window | None = None
    funnel: FunnelRecords
    attribution: AttributionRecord


class OutcomeReport(SkillModel):
    outcomes: tuple[dict[str, Any], ...]
    comparison: dict[str, Any]
    financial_metrics: None = None
    insufficient_evidence: bool
    evidence_synthetic_only: bool
    statements: tuple[str, ...]
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL"] = "HOLD_FOR_HUMAN_APPROVAL"
    prior_sha256: str
    sha256: str


def comparability(w: Window, c: Window | None, as_of: str, classes_cur: set[str], classes_cmp: set[str]) -> dict:
    if c is None:
        return {"status": "NOT_REQUESTED", "reasons": []}
    reasons = []
    if window_days(w.start_at, w.end_at) != window_days(c.start_at, c.end_at):
        reasons.append("windows differ in length (not like periods)")
    if not (c.end_at <= w.start_at or w.end_at <= c.start_at):
        reasons.append("windows overlap")
    if parse_ts(as_of) - parse_ts(w.end_at) > timedelta(days=FRESHNESS_DAYS):
        reasons.append(f"reporting window ended more than {FRESHNESS_DAYS} days ago (stale)")
    if classes_cur != classes_cmp:
        reasons.append(f"evidence classes differ ({sorted(classes_cur)} vs {sorted(classes_cmp)})")
    if not classes_cur or not classes_cmp:
        reasons.append("one of the windows has no accepted events")
    return {"status": "NOT_COMPARABLE" if reasons else "COMPARABLE", "reasons": reasons}


def outcome_report(rt: StepRuntime, inp: OutcomeInput) -> HandlerResult:
    rt.use_tool("approved KPI dashboard")
    rows = [{"period": f["period"], "origin_platform": f["origin_platform"], "link_tag": f["link_tag"],
             "evidence_class": f["evidence_class"], "verified_outcomes": f["counts"]["verified_outcome"],
             "qualified_visits": f["counts"]["qualified_visit"], "clicks": f["counts"]["click"]}
            for f in inp.funnel.funnels]
    cur = {f["evidence_class"] for f in inp.funnel.funnels if f["period"] == "current"}
    cmp_ = {f["evidence_class"] for f in inp.funnel.funnels if f["period"] == "comparison"}
    comp = comparability(inp.window, inp.comparison, inp.as_of, cur, cmp_)
    if comp["status"] == "COMPARABLE":
        tot = {p: sum(r["verified_outcomes"] for r in rows if r["period"] == p) for p in ("current", "comparison")}
        comp["verified_outcomes"] = tot
    insufficient = not cur
    synthetic_only = bool(cur) and cur == {"synthetic"}
    st = [f"{inp.attribution.attributed} outcome(s) attributed to a tagged link, {inp.attribution.unattributed} "
          "explicitly unattributed.", inp.attribution.causality,
          "No cost, contribution or financial metric is reported.",
          f"Comparison: {comp['status']}" + (": " + "; ".join(comp["reasons"]) if comp["reasons"] else ".")]
    if insufficient:
        st.insert(0, "INSUFFICIENT EVIDENCE: no accepted first-party event in the reporting window.")
    elif synthetic_only:
        st.insert(0, "SYNTHETIC ONLY: every accepted event is synthetic test data.")
    res = seal(OutcomeReport, {"outcomes": tuple(rows), "comparison": comp, "insufficient_evidence": insufficient,
                               "evidence_synthetic_only": synthetic_only, "statements": tuple(st),
                               "prior_sha256": inp.attribution.sha256})
    return HandlerResult(ResultStatus.COMPLETED, res, (), 0.9)


def _t(name: str) -> str:
    return f"test_cb_analytics_skills::{name}"


W17 = frozenset({"W17"})
W17_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A36", "C125", W17, AcceptInput, EventAcceptance, frozenset({"consent registry", "event reconciler"}),
                   accept_events, (_t("test_w17_accept_rejects_consent_identity_and_out_of_window"),),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A45", "C045", W17, EventFactInput, EventFacts, frozenset({"telemetry"}), event_facts,
                   (_t("test_w17_replayed_event_ids_are_ignored_with_audit"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A38", "C127", W17, FunnelInput, FunnelRecords, frozenset({"schema validation"}), funnel_records,
                   (_t("test_w17_funnel_keeps_native_separate_and_classes_apart"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A36", "C126", W17, AttributionInput, AttributionRecord,
                   frozenset({"event reconciler", "consent registry"}), attribution_record,
                   (_t("test_w17_attribution_needs_tagged_evidence_and_states_correlation"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A37", "C050", W17, OutcomeInput, OutcomeReport, frozenset({"approved KPI dashboard"}),
                   outcome_report, (_t("test_w17_comparison_only_between_like_fresh_periods"),
                                    _t("test_w17_chain_and_finalize")), "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["W17_IMPLEMENTATIONS", "FRESHNESS_DAYS", "comparability", "Event"]
