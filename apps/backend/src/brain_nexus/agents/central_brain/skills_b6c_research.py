"""Batch 6 lane C: research capability variants for W02 and W03 (sandbox, pre-T00).

Each capability here is a *format variant* of an existing, pinned W02/W03 step: it consumes exactly the same typed
input as the default capability of that step and produces exactly the same typed (sealed, hash-chained) output, so
the downstream steps, the step input builder (``research_pipeline``) and the finalizers run unchanged. The planner
routes a variant only when the research request names its format (``planner`` Batch 6 lane C block); any other
format keeps the default capability.

| Workflow step | Default (unchanged) | Variant (format) | Role / capability |
|---|---|---|---|
| W02 6 Demand baseline and research brief | C001 | ``weekly_trend_synthesis`` | A05 C003 Weekly trend synthesis |
| W02 6 Demand baseline and research brief | C001 | ``monthly_theme_synthesis`` | A05 C004 Monthly theme synthesis |
| W03 1 Candidate trend signal | C002 | ``emerging_signals`` | A06 C006 Emerging signals |
| W03 4 Opportunity with rationale and expiry | C015 | ``predictive_hypotheses`` | A11 C007 Predictive hypotheses |

Deterministic code only; no provider call, no network, nothing published. Every gate of the default step still
applies because the variant runs the default handler first and only *adds* to its output:

* C003/C004 add a synthesis of the *recorded* (or synthetic-labelled) demand records that the evidence registry
  admitted. A record is placed in a week/month bucket only when its whole period lies inside that bucket; a
  record spanning several buckets is counted and reported, never split or interpolated. Fewer than two buckets
  -> INSUFFICIENT_HISTORY (no direction). The direction compares the two latest buckets' medians and is labelled
  "direction of recorded values only, not a forecast"; no threshold is invented (FLAT means equal).
* C006 keeps every C002 status (entitlement, deduplication, expiry, Telegram reporting-only) and marks each
  admitted CANDIDATE as EMERGING (one admitted source for its topic in this run, corroboration pending) or
  ESTABLISHED (two or more admitted sources). It never upgrades a signal: A09 still verifies it.
* C007 keeps every C015 rule (verified only, no ranking claim, expiry) and states each opportunity as a labelled,
  falsifiable hypothesis with the revalidation deadline; it never states an outcome as a prediction or fact, and
  the hypothesis can only be tested through a W18 bounded experiment (not run here).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median
from typing import Literal

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, StepRuntime
from brain_nexus.agents.central_brain.research_history import covers, region_key
from brain_nexus.agents.central_brain.skills_analytics import parse_ts, seal
from brain_nexus.agents.central_brain.skills_research import (
    BaselineInput,
    Candidate,
    CandidateSignals,
    OpportunityInput,
    Opportunities,
    ResearchBrief,
    SignalsInput,
    candidate_signals,
    demand_baseline,
    score_opportunities,
)

Grain = Literal["week", "month"]
MAX_SERIES_STATEMENTS = 10  # payload bound; the remainder is counted, never dropped silently

# Formats that select a variant (also used by the planner block); keys are (workflow, step index).
FORMAT_VARIANTS: dict[tuple[str, int], dict[str, str]] = {
    ("W02", 6): {"weekly_trend_synthesis": "C003", "monthly_theme_synthesis": "C004"},
    ("W03", 1): {"emerging_signals": "C006"},
    ("W03", 4): {"predictive_hypotheses": "C007"},
}


def bucket_of(start: str, end: str, grain: Grain) -> str | None:
    """The single ISO week / calendar month containing the whole period [start, end), or None if it spans more."""
    a = parse_ts(start)
    b = parse_ts(end) - timedelta(milliseconds=1)
    if grain == "week":
        ka, kb = a.isocalendar()[:2], b.isocalendar()[:2]
        return f"{ka[0]}-W{ka[1]:02d}" if ka == kb else None
    return f"{a.year}-{a.month:02d}" if (a.year, a.month) == (b.year, b.month) else None


def _adjacent(prev: str, last: str, grain: Grain) -> bool:
    if grain == "month":
        py, pm = map(int, prev.split("-"))
        ly, lm = map(int, last.split("-"))
        return (ly * 12 + lm) - (py * 12 + pm) == 1
    py, pw = prev.split("-W")
    ly, lw = last.split("-W")
    d1 = datetime.fromisocalendar(int(py), int(pw), 1)
    d2 = datetime.fromisocalendar(int(ly), int(lw), 1)
    return (d2 - d1).days == 7


def synthesize(inp: BaselineInput, grain: Grain) -> tuple[list[str], int]:
    """Synthesis statements for admitted demand records, and the number of records not resolvable at ``grain``."""
    label = "week" if grain == "week" else "month"
    series: dict[tuple[str, ...], dict[str, list[float]]] = {}
    sources: dict[tuple[str, ...], set[str]] = {}
    unresolved = 0
    for x in inp.counted()[0]:
        if x.kind != "demand" or x.value is None:
            continue
        b = bucket_of(x.period_start_at, x.period_end_at, grain)
        if b is None:
            unresolved += 1
            continue
        # weekly trend: one series per source and metric; monthly theme: one theme per metric across sources
        # another region, or a day beside a week, is a series of its own and is named so
        span = covers(x.period_start_at, x.period_end_at)
        own = (*((region_key(x.region),) if x.region else ()), *((f"per {span}",) if span != label else ()))
        key = ((x.source_id, x.metric, *own, x.unit, "synthetic" if x.synthetic else "recorded") if grain == "week"
               else (x.metric, *own, x.unit, "synthetic" if x.synthetic else "recorded"))
        series.setdefault(key, {}).setdefault(b, []).append(x.value)
        sources.setdefault(key, set()).add(x.source_id)
    title = "Weekly trend synthesis" if grain == "week" else "Monthly theme synthesis"
    out: list[str] = []
    for key in sorted(series)[:MAX_SERIES_STATEMENTS]:
        buckets = sorted(series[key].items())
        name = "/".join(key[:-2]) + f" ({key[-1]}, {key[-2]})"
        if grain == "month":
            name = f"theme '{'/'.join(key[:-2])}' ({key[-1]}, {key[-2]}; {len(sources[key])} source(s))"
        if len(buckets) < 2:
            out.append(f"{title}: {name}: {len(buckets)} {label}(s): INSUFFICIENT_HISTORY (no direction stated).")
            continue
        (pk, pv), (lk, lv) = buckets[-2], buckets[-1]
        pm, lm = round(median(pv), 4), round(median(lv), 4)
        change = round(lm - pm, 4)
        direction = "UP" if change > 0 else "DOWN" if change < 0 else "FLAT"
        gap = "" if _adjacent(pk, lk, grain) else f"; {pk} and {lk} are not consecutive (gap not filled)"
        out.append(f"{title}: {name}: {len(buckets)} {label}(s); latest {lk} median {lm} vs {pk} median {pm}: "
                   f"{direction} ({change:+}){gap}. Direction of recorded values only, not a forecast.")
    if len(series) > MAX_SERIES_STATEMENTS:
        out.append(f"{title}: {len(series) - MAX_SERIES_STATEMENTS} further series not listed (bounded payload).")
    if not series:
        out.append(f"{title}: no admitted demand record fits a single {label}: nothing synthesized "
                   "(nothing estimated or filled in).")
    if unresolved:
        out.append(f"{title}: {unresolved} record(s) span more than one {label}: not split or interpolated.")
    return out, unresolved


def _synthesis_brief(rt: StepRuntime, inp: BaselineInput, grain: Grain) -> HandlerResult:
    base = demand_baseline(rt, inp)  # every C001 rule (Day 1 not held, insufficient history null) still applies
    brief: ResearchBrief = base.output
    lines, _ = synthesize(inp, grain)
    out = seal(ResearchBrief, {"baselines": brief.baselines, "evidence_status": brief.evidence_status,
                               "coverage_gaps": brief.coverage_gaps, "statements": (*brief.statements, *lines),
                               "prior_sha256": brief.prior_sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, base.warnings, 0.9)


def weekly_trend_synthesis(rt: StepRuntime, inp: BaselineInput) -> HandlerResult:
    """A05 C003 (W02 step 6, format ``weekly_trend_synthesis``)."""
    return _synthesis_brief(rt, inp, "week")


def monthly_theme_synthesis(rt: StepRuntime, inp: BaselineInput) -> HandlerResult:
    """A05 C004 (W02 step 6, format ``monthly_theme_synthesis``)."""
    return _synthesis_brief(rt, inp, "month")


def emerging_signals(rt: StepRuntime, inp: SignalsInput) -> HandlerResult:
    """A06 C006 (W03 step 1, format ``emerging_signals``): C002 plus an emerging/established flag per candidate."""
    base: CandidateSignals = candidate_signals(rt, inp).output
    topic_sources: dict[str, set[str]] = {}
    for c in base.candidates:
        if c.status == "CANDIDATE":
            topic_sources.setdefault(c.topic.strip().lower(), set()).add(c.source_id)
    marked: list[Candidate] = []
    for c in base.candidates:
        if c.status != "CANDIDATE":
            marked.append(c)
            continue
        topic = c.topic.strip().lower()
        n = len(topic_sources[topic])
        # Mission 45: other sources that observed the subject in approved runs, as long as their signal has not run out;
        # practice never supports a real signal
        before = {str(e["source_id"]) for e in inp.earlier if str(e["topic"]).strip().lower() == topic and e["expires_at"] > inp.as_of
                  and (c.synthetic or not e["synthetic"])} - topic_sources[topic]
        note = (f"ESTABLISHED: {n + len(before)} admitted sources observed this topic, {len(before)} of them in earlier approved runs" if before
                else "EMERGING: 1 admitted source for this topic in this run; corroboration pending (A09 verifies)"
                if n == 1 else f"ESTABLISHED: {n} admitted sources observed this topic in this run")
        marked.append(c.model_copy(update={"reasons": (*c.reasons, note)}))
    out = seal(CandidateSignals, {"candidates": tuple(marked), "sources": base.sources,
                                  "polling_targets": base.polling_targets, "fetches": base.fetches,
                                  "route_to_w04": base.route_to_w04})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


def predictive_hypotheses(rt: StepRuntime, inp: OpportunityInput) -> HandlerResult:
    """A11 C007 (W03 step 4, format ``predictive_hypotheses``): C015 opportunities stated as labelled hypotheses."""
    base: Opportunities = score_opportunities(rt, inp).output
    opps = []
    for o in base.opportunities:
        h = (f"HYPOTHESIS (not a prediction or a fact): interest in '{o.topic}' remains supported by verified "
             f"evidence until {o.expires_at}; falsified if revalidation at or after that time finds no supporting "
             "authorized source; testable only through a W18 bounded experiment (not run here)")
        opps.append(o.model_copy(update={"rationale": (*o.rationale, h)}))
    out = seal(Opportunities, {"opportunities": tuple(opps), "observed": base.observed, "not_scored": base.not_scored,
                               "prior_sha256": base.prior_sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.9)


def _t(name: str) -> str:
    return f"test_cb_b6c_research::{name}"


W02, W03 = frozenset({"W02"}), frozenset({"W03"})
B6C_RESEARCH_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A05", "C003", W02, BaselineInput, ResearchBrief, frozenset({"normalizer", "source register"}),
                   weekly_trend_synthesis,
                   (_t("test_c003_weekly_buckets_direction_and_no_interpolation"), _t("test_c003_c004_w02_chain"),
                    _t("test_synthesis_insufficient_history_and_synthetic_label")), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A05", "C004", W02, BaselineInput, ResearchBrief, frozenset({"normalizer", "source register"}),
                   monthly_theme_synthesis,
                   (_t("test_c004_monthly_themes_across_sources_and_gap"), _t("test_c003_c004_w02_chain"),
                    _t("test_synthesis_insufficient_history_and_synthetic_label")), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A06", "C006", W03,
                   SignalsInput, CandidateSignals,
                   frozenset({"authorized trend and news connectors", "event deduplication", "expiry scheduler"}),
                   emerging_signals, (_t("test_c006_emerging_vs_established_keeps_c002_gates"),
                                      _t("test_c006_c007_w03_chain")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A11", "C007", W03, OpportunityInput, Opportunities,
                   frozenset({"opportunity scorecard", "expiry registry"}), predictive_hypotheses,
                   (_t("test_c007_hypotheses_labelled_never_predictions"), _t("test_c006_c007_w03_chain")),
                   "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["B6C_RESEARCH_IMPLEMENTATIONS", "FORMAT_VARIANTS", "bucket_of", "synthesize"]
