"""Sandbox implementations for W16 "Native metrics collection and data quality" (+ helpers shared by W17/W18).

Starts at the planned time of an account, on an own event or with a permitted manual import. Nothing is fetched:
the request carries RECORDED observations (``recorded_export`` / ``manual_evidence``, each with an evidence
reference) or explicitly ``synthetic`` ones. Six steps in the spec's order:

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A42 Platform Compliance | C046 Source permission registry (pinned) | Metric entitlement matrix |
| 2 | A45 Systems Operations | C045 (W16 variant) | Raw observations with source IDs |
| 3 | A38 Analytics | C048 Metric definition registry (pinned) | Versioned metric fact |
| 4 | A09 Data Verification | C047 (W16 variant) | Data quality verdict |
| 5 | A48 Knowledge & Memory | C035 (W16 variant) | Metric snapshots and lineage |
| 6 | A37 Performance Director | C050 (W16 variant) | Platform-native reporting view |

Rules (deterministic code, never an LLM; no step calls a model provider or a connector):

* Entitlement: only the brand's authorized channels; the website is first-party with its scope PENDING (manual
  evidence or synthetic only); a platform the brand policy disables or that is OFF -> quarantine (unauthorized);
  Telegram is reporting-only and never AI-memory eligible; no platform-derived AI score (``*score*`` metrics).
* A missing value stays MISSING with its reason: never zero-filled, never interpolated.
* Parser errors (unit/dimension mismatch, impossible percent/ratio, fractional counts, window outside the
  reporting window), replays and rate-limit overflow are quarantined with a reason, never coerced.
* Native, first-party, calculated and estimated measures stay separate; unsupported metrics are excluded.
* A corrected observation (``revision_of``) appends a new fact version; the earlier one is retained (lineage).
* The reporting view is per platform and per channel: no universal rank, no totals, no summed reach/followers.
* Synthetic facts are labelled and can never make a run SUFFICIENT; no recorded facts -> INSUFFICIENT_EVIDENCE.

``METRIC_CATALOG`` is sandbox configuration (metric definitions), not a statement about what a platform exposes.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Literal

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime

# metric -> (dimension, default measure class). Dimensions: count | duration (s) | proportion (%).
METRIC_CATALOG: dict[str, tuple[str, str]] = {
    "views": ("count", "native"), "impressions": ("count", "native"), "reach": ("count", "native"),
    "followers": ("count", "native"), "subscribers": ("count", "native"), "reactions": ("count", "native"),
    "likes": ("count", "native"), "comments": ("count", "native"), "shares": ("count", "native"),
    "new_followers": ("count", "native"), "unfollows": ("count", "native"), "poll_votes": ("count", "native"),  # C103
    "forwards": ("count", "native"), "saves": ("count", "native"), "replies": ("count", "native"),
    "clicks": ("count", "native"), "watch_time": ("duration", "native"),
    "average_view_duration": ("duration", "native"), "click_through_rate": ("proportion", "native"),
    "retention_rate": ("proportion", "native"), "engagement_rate": ("proportion", "calculated"),
    "complaints": ("count", "native"), "corrections": ("count", "native"),  # guardrails of W18: fewer is better
    "qualified_visits": ("count", "first_party"), "verified_outcomes": ("count", "first_party"),
}
UNIT_DIMENSION = {"count": "count", "seconds": "duration", "minutes": "duration", "percent": "proportion",
                  "ratio": "proportion"}
CANONICAL_UNIT = {"count": "count", "duration": "seconds", "proportion": "percent"}
AUTHORIZED_STATES = frozenset({"PLANNING_SCOPE_LIVE_OFF"})
FIRST_PARTY_PLATFORM = "website"
REPORTING_ONLY_PLATFORMS = frozenset({"telegram"})  # "Telegram restricted metrics reporting-only"


def beyond_reporting(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The figures that may leave the report: into a recommendation, a comparison or the context of an AI step. A figure of one region does
    not speak for the channel, so it is only shown."""
    return [r for r in rows if str(r.get("platform") or "").strip().lower() not in REPORTING_ONLY_PLATFORMS and not r.get("region")]


MAX_PER_CHANNEL = 60  # sandbox rate limit per channel and run (the contract caps a run at 200 observations)
EVIDENCE_CLASS = {"recorded_export": "recorded", "signed_report": "recorded", "manual_evidence": "manual", "synthetic": "synthetic"}
W16_GATES = ("Restricted Telegram figures serve reports only and get no AI score, unless permission exists.", "Requests are limited, unreadable data is set aside, and gaps are not filled with "
                                "zero.",
             "Native, own, calculated and estimated figures stay apart; unsupported ones are left out.",
             "Correct the source or add a note; a missing value is never changed quietly.",
             "AI memory gets no restricted records, and withdrawn data is no longer read.",
             "No overall rank, and follower numbers are not added up to a reach.")


def sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def parse_ts(v: str) -> datetime:
    return datetime.strptime(v, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


def window_days(start: str, end: str) -> float:
    return round((parse_ts(end) - parse_ts(start)).total_seconds() / 86400, 3)


def seal(model: type[SkillModel], body: dict[str, Any]) -> Any:
    """Build ``model`` with ``sha256`` = digest of its own JSON body (recomputable by the finalizer)."""
    tmp = model(**body, sha256="0" * 64)
    return tmp.model_copy(update={"sha256": sha(tmp.model_dump(mode="json", exclude={"sha256"}))})


def sealed_ok(out: dict[str, Any]) -> bool:
    return bool(out) and out.get("sha256") == sha({k: v for k, v in out.items() if k != "sha256"})


def chain_ok(outs: list[dict[str, Any]]) -> bool:
    """Every output is sealed and names its predecessor's digest (``prior_sha256``)."""
    if not outs or not all(sealed_ok(o) for o in outs):
        return False
    return all(outs[i].get("prior_sha256") == outs[i - 1]["sha256"] for i in range(1, len(outs)))


# ---- shared models ----------------------------------------------------------------------------------
class ScopeRef(SkillModel):
    tenant_id: str
    brand_id: str
    property_id: str | None = None


class ChannelRef(SkillModel):
    channel_id: str
    platform: str
    state: str


class Observation(SkillModel):
    observation_id: str
    platform: str
    channel_id: str
    metric: str
    value: float | None = None
    unit: str
    measure_class: str
    window_start_at: str
    window_end_at: str
    observed_at: str
    source: Literal["recorded_export", "manual_evidence", "synthetic"]
    evidence_ref: str
    synthetic: bool
    missing_reason: str | None = None
    revision_of: str | None = None
    definition_version: int = 1
    numerator: float | None = None  # Mission 45 (K08): the two parts of a rate, when the source gives them
    denominator: float | None = None
    confidence: str | None = None  # of an estimate only, with its reason
    confidence_reason: str | None = None
    region: str | None = None  # C103: about one country or region only; none: the whole channel


class Window(SkillModel):
    start_at: str
    end_at: str


class MetricFact(SkillModel):
    """A versioned metric fact (shared by W16 step 3, the W17 funnel and the W18 inputs)."""

    fact_id: str
    version: int
    supersedes: str | None = None
    platform: str
    channel_id: str
    metric: str
    value: float | None
    unit: str
    status: Literal["RECORDED", "MISSING"]
    missing_reason: str | None = None
    measure_class: Literal["native", "first_party", "calculated", "estimated"]
    evidence_class: Literal["recorded", "manual", "synthetic"]
    synthetic: bool
    window_start_at: str
    window_end_at: str
    window_days: float
    observed_at: str
    definition_version: int
    record_id: str
    evidence_ref: str
    segment: str | None = None  # W17 funnel: origin/link tag/evidence class
    numerator: float | None = None
    denominator: float | None = None
    confidence: str | None = None
    confidence_reason: str | None = None
    region: str | None = None


# ---- 1. A42 / C046 (W16): metric entitlement matrix -------------------------------------------------
class EntitlementInput(SkillModel):
    scope: ScopeRef
    as_of: str
    channels: tuple[ChannelRef, ...]
    disabled_platforms: tuple[str, ...] = ()
    requested: tuple[dict[str, str], ...] = ()  # {"platform","channel_id","metric"} from the request


class EntitlementRow(SkillModel):
    platform: str
    channel_id: str
    status: Literal["AUTHORIZED", "REPORTING_ONLY", "FIRST_PARTY_MANUAL_ONLY", "NOT_AUTHORIZED", "DISABLED_BY_POLICY"]
    allowed_sources: tuple[str, ...]
    memory_eligible: bool
    reason: str


class MetricRule(SkillModel):
    metric: str
    status: Literal["DEFINED", "UNSUPPORTED", "AI_SCORE_NOT_ALLOWED"]
    reason: str


class EntitlementMatrix(SkillModel):
    rows: tuple[EntitlementRow, ...]
    metrics: tuple[MetricRule, ...]
    policy_disabled: tuple[str, ...]
    rules: tuple[str, ...]
    prior_sha256: None = None
    sha256: str


def entitlement_row(ch: ChannelRef, disabled: set[str]) -> EntitlementRow:
    if ch.platform in disabled:
        return EntitlementRow(platform=ch.platform, channel_id=ch.channel_id, status="DISABLED_BY_POLICY",
                              allowed_sources=(), memory_eligible=False,
                              reason="platform disabled by the brand policy: observations quarantined")
    if ch.platform == FIRST_PARTY_PLATFORM:
        return EntitlementRow(platform=ch.platform, channel_id=ch.channel_id, status="FIRST_PARTY_MANUAL_ONLY",
                              allowed_sources=("manual_evidence", "synthetic"), memory_eligible=False,
                              reason="website scope PENDING an owner decision: manual evidence or synthetic only, "
                                     "never tracked or inferred")
    if ch.state not in AUTHORIZED_STATES:
        return EntitlementRow(platform=ch.platform, channel_id=ch.channel_id, status="NOT_AUTHORIZED",
                              allowed_sources=(), memory_eligible=False,
                              reason=f"channel state {ch.state}: no authorized metric access"
                              + ("; Telegram stays reporting-only even when enabled"
                                 if ch.platform in REPORTING_ONLY_PLATFORMS else ""))
    if ch.platform in REPORTING_ONLY_PLATFORMS:
        return EntitlementRow(platform=ch.platform, channel_id=ch.channel_id, status="REPORTING_ONLY",
                              allowed_sources=("recorded_export", "manual_evidence", "synthetic"),
                              memory_eligible=False, reason="restricted metrics: reporting only, never AI memory")
    return EntitlementRow(platform=ch.platform, channel_id=ch.channel_id, status="AUTHORIZED",
                          allowed_sources=("recorded_export", "manual_evidence", "synthetic"), memory_eligible=True,
                          reason="authorized channel of the brand (planning scope; no live connector call)")


def metric_rule(metric: str) -> MetricRule:
    if "score" in metric:
        return MetricRule(metric=metric, status="AI_SCORE_NOT_ALLOWED",
                          reason="no platform-derived AI score unless explicitly allowed (none is)")
    if metric not in METRIC_CATALOG:
        return MetricRule(metric=metric, status="UNSUPPORTED", reason="not in the metric definition registry")
    dim, cls = METRIC_CATALOG[metric]
    return MetricRule(metric=metric, status="DEFINED", reason=f"{dim} ({CANONICAL_UNIT[dim]}), {cls}")


def entitlement_matrix(rt: StepRuntime, inp: EntitlementInput) -> HandlerResult:
    rt.use_tool("rule registry")
    rt.use_tool("access checks")
    disabled = set(inp.disabled_platforms)
    rows = tuple(entitlement_row(c, disabled) for c in sorted(inp.channels, key=lambda c: c.channel_id))
    metrics = tuple(metric_rule(m) for m in sorted({r["metric"] for r in inp.requested}))
    out = seal(EntitlementMatrix, {"rows": rows, "metrics": metrics, "policy_disabled": tuple(sorted(disabled)),
                                   "rules": W16_GATES[:1]})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 2. A45 / C045 (W16): raw observations with source IDs ------------------------------------------
class RawInput(SkillModel):
    scope: ScopeRef
    as_of: str
    window: Window
    observations: tuple[Observation, ...]
    seen_observation_ids: tuple[str, ...] = ()  # earlier non-failed W16 runs of this brand (replays)
    matrix: EntitlementMatrix


class RawRecord(SkillModel):
    record_id: str
    source_id: str
    observation: Observation
    status: Literal["ACCEPTED", "QUARANTINED"]
    reasons: tuple[str, ...] = ()


class RawObservations(SkillModel):
    records: tuple[RawRecord, ...]
    accepted: int
    quarantined: int
    rate_limit: dict[str, int]
    prior_sha256: str
    sha256: str


def parser_errors(o: Observation, window: Window) -> list[str]:
    errs: list[str] = []
    rule = METRIC_CATALOG.get(o.metric)
    if rule is not None and UNIT_DIMENSION[o.unit] != rule[0]:
        errs.append(f"unit {o.unit} does not match the {rule[0]} metric {o.metric}")
    if o.value is not None:
        if o.unit == "count" and o.value != int(o.value):
            errs.append("a count must be a whole number")
        if o.unit == "percent" and o.value > 100:
            errs.append("a percent cannot exceed 100")
        if o.unit == "ratio" and o.value > 1:
            errs.append("a ratio cannot exceed 1")
    if o.window_start_at < window.start_at or o.window_end_at > window.end_at:
        errs.append("observation window lies outside the reporting window")
    if o.observed_at < o.window_start_at:
        errs.append("observed before its window started")
    return errs


def raw_observations(rt: StepRuntime, inp: RawInput) -> HandlerResult:
    rt.use_tool("telemetry")
    rt.use_tool("queue and resource monitoring")
    rows = {r.channel_id: r for r in inp.matrix.rows}
    rules = {m.metric: m for m in inp.matrix.metrics}
    seen = set(inp.seen_observation_ids)
    in_run: set[str] = set()
    per_channel: dict[str, int] = {}
    records: list[RawRecord] = []
    for o in inp.observations:
        reasons: list[str] = []
        row = rows.get(o.channel_id)
        if row is None or row.platform != o.platform:
            reasons.append("channel is not an authorized channel of this brand on that platform (unauthorized)")
        elif o.source not in row.allowed_sources:
            reasons.append(f"{row.status}: source {o.source} not permitted (unauthorized, quarantined: {row.reason})")
        mr = rules.get(o.metric)
        if mr is not None and mr.status == "AI_SCORE_NOT_ALLOWED":
            reasons.append(mr.reason)
        if o.observation_id in in_run or o.observation_id in seen:
            reasons.append("replayed observation id: ignored (already recorded)")
        reasons.extend(parser_errors(o, inp.window))
        in_run.add(o.observation_id)
        if not reasons:
            n = per_channel.get(o.channel_id, 0) + 1
            per_channel[o.channel_id] = n
            if n > MAX_PER_CHANNEL:
                reasons.append(f"rate limit: more than {MAX_PER_CHANNEL} observations for this channel in one run")
        rid = f"raw-{sha([inp.scope.tenant_id, inp.scope.brand_id, o.observation_id, o.source, o.evidence_ref])[:16]}"
        records.append(RawRecord(record_id=rid, source_id=f"{o.source}:{o.evidence_ref}", observation=o,
                                 status="QUARANTINED" if reasons else "ACCEPTED", reasons=tuple(reasons)))
    acc = sum(1 for r in records if r.status == "ACCEPTED")
    out = seal(RawObservations, {"records": tuple(records), "accepted": acc, "quarantined": len(records) - acc,
                                 "rate_limit": {"max_per_channel": MAX_PER_CHANNEL, "max_per_run": 200},
                                 "prior_sha256": inp.matrix.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 3. A38 / C048 (W16): versioned metric facts ----------------------------------------------------
class FactInput(SkillModel):
    scope: ScopeRef
    raw: RawObservations


class Excluded(SkillModel):
    record_id: str
    reason: str


class MetricFacts(SkillModel):
    facts: tuple[MetricFact, ...]
    excluded: tuple[Excluded, ...]
    by_class: dict[str, int]
    definitions: tuple[dict[str, Any], ...]
    prior_sha256: str
    sha256: str


def normalize(value: float | None, unit: str) -> tuple[float | None, str]:
    if value is None:
        return None, CANONICAL_UNIT[UNIT_DIMENSION[unit]]
    if unit == "minutes":
        return round(value * 60, 3), "seconds"
    if unit == "ratio":
        return round(value * 100, 4), "percent"
    return value, unit


def metric_facts(rt: StepRuntime, inp: FactInput) -> HandlerResult:
    rt.use_tool("schema validation")
    facts: list[MetricFact] = []
    excluded: list[Excluded] = []
    by_obs: dict[str, MetricFact] = {}
    for r in inp.raw.records:
        if r.status != "ACCEPTED":
            continue
        o = r.observation
        if o.metric not in METRIC_CATALOG:
            excluded.append(Excluded(record_id=r.record_id, reason=f"unsupported metric {o.metric}: not reported"))
            continue
        cls = o.measure_class
        if (o.platform == FIRST_PARTY_PLATFORM) != (cls == "first_party"):
            excluded.append(Excluded(record_id=r.record_id, reason="first-party measures come from the website only "
                                     "and website measures are first-party (classes are never mixed)"))
            continue
        value, unit = normalize(o.value, o.unit)
        prev = by_obs.get(o.revision_of or "")
        fid = f"mf-{sha([o.platform, o.channel_id, o.metric, o.window_start_at, o.window_end_at, o.observation_id])[:16]}"
        f = MetricFact(fact_id=fid, version=(prev.version + 1) if prev else 1,
                       supersedes=prev.fact_id if prev else None, platform=o.platform, channel_id=o.channel_id,
                       metric=o.metric, value=value, unit=unit, status="MISSING" if value is None else "RECORDED",
                       missing_reason=o.missing_reason, measure_class=cls,  # type: ignore[arg-type]
                       evidence_class=EVIDENCE_CLASS[o.source],  # type: ignore[arg-type]
                       synthetic=o.synthetic, window_start_at=o.window_start_at, window_end_at=o.window_end_at,
                       window_days=window_days(o.window_start_at, o.window_end_at), observed_at=o.observed_at,
                       definition_version=o.definition_version, record_id=r.record_id, evidence_ref=o.evidence_ref,
                       numerator=o.numerator, denominator=o.denominator, confidence=o.confidence,
                       confidence_reason=o.confidence_reason, region=o.region)
        by_obs[o.observation_id] = f
        facts.append(f)
    by_class = {c: sum(1 for f in facts if f.measure_class == c)
                for c in ("native", "first_party", "calculated", "estimated")}
    defs = tuple({"metric": m, "dimension": METRIC_CATALOG[m][0], "canonical_unit": CANONICAL_UNIT[METRIC_CATALOG[m][0]],
                  "definition_versions": sorted({f.definition_version for f in facts if f.metric == m})}
                 for m in sorted({f.metric for f in facts}))
    out = seal(MetricFacts, {"facts": tuple(facts), "excluded": tuple(excluded), "by_class": by_class,
                             "definitions": defs, "prior_sha256": inp.raw.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 4. A09 / C047 (W16): data quality verdict ------------------------------------------------------
class QualityInput(SkillModel):
    scope: ScopeRef
    facts: MetricFacts
    quarantined: int


class FactQuality(SkillModel):
    fact_id: str
    flags: tuple[str, ...]
    usable: bool


class QualityVerdict(SkillModel):
    verdict: Literal["SUFFICIENT", "SYNTHETIC_ONLY", "INSUFFICIENT_EVIDENCE"]
    per_fact: tuple[FactQuality, ...]
    conflicts: tuple[dict[str, Any], ...]
    measurement_changed: bool
    missing: int
    quarantined: int
    usable_recorded: int
    usable_synthetic: int
    annotations: tuple[str, ...]
    prior_sha256: str
    sha256: str


def fact_key(f: MetricFact) -> tuple[str, ...]:
    return (f.platform, f.channel_id, f.metric, f.window_start_at, f.window_end_at, f.region or "")


def quality_verdict(rt: StepRuntime, inp: QualityInput) -> HandlerResult:
    rt.use_tool("source verification")
    rt.use_tool("conflict registry")
    facts = inp.facts.facts
    superseded = {f.supersedes for f in facts if f.supersedes}
    live = [f for f in facts if f.fact_id not in superseded and f.status == "RECORDED"]
    groups: dict[tuple[str, ...], list[MetricFact]] = {}
    for f in live:
        groups.setdefault(fact_key(f), []).append(f)
    conflicts = []
    conflicted: set[str] = set()
    for k, fs in sorted(groups.items()):
        if len({f.value for f in fs}) > 1:
            conflicts.append({"platform": k[0], "channel_id": k[1], "metric": k[2], "window_start_at": k[3],
                              "window_end_at": k[4], "region": k[5] or None, "fact_ids": sorted(f.fact_id for f in fs),
                              "values": sorted({f.value for f in fs if f.value is not None}),
                              "resolution": "UNRESOLVED: correct the source or annotate; never averaged or picked"})
            conflicted |= {f.fact_id for f in fs}
    versions: dict[str, set[int]] = {}
    for f in facts:
        versions.setdefault(f.metric, set()).add(f.definition_version)
    changed = {m for m, v in versions.items() if len(v) > 1}
    per: list[FactQuality] = []
    for f in facts:
        flags = []
        if f.status == "MISSING":
            flags.append(f"MISSING: {f.missing_reason}")
        if f.fact_id in superseded:
            flags.append("SUPERSEDED: a corrected version exists (retained for lineage)")
        if f.fact_id in conflicted:
            flags.append("CONFLICT: another source reports a different value")
        if f.synthetic:
            flags.append("SYNTHETIC: labelled; cannot satisfy a gate or stand for a recorded value")
        if f.evidence_class == "manual":
            flags.append("MANUAL: manually recorded evidence, not a live API value")
        if f.measure_class == "estimated":
            flags.append("ESTIMATED: kept apart from native measures")
        if f.observed_at < f.window_end_at:
            flags.append("PARTIAL_WINDOW: observed before the window closed (delayed data possible)")
        if f.metric in changed:
            flags.append("DEFINITION_CHANGED: several definition versions in one run (instrument audit)")
        usable = f.status == "RECORDED" and f.fact_id not in superseded and f.fact_id not in conflicted
        per.append(FactQuality(fact_id=f.fact_id, flags=tuple(flags), usable=usable))
    by_id = {f.fact_id: f for f in facts}
    rec = sum(1 for q in per if q.usable and not by_id[q.fact_id].synthetic)
    syn = sum(1 for q in per if q.usable and by_id[q.fact_id].synthetic)
    verdict: Literal["SUFFICIENT", "SYNTHETIC_ONLY", "INSUFFICIENT_EVIDENCE"] = (
        "SUFFICIENT" if rec else "SYNTHETIC_ONLY" if syn else "INSUFFICIENT_EVIDENCE")
    notes = []
    if verdict == "INSUFFICIENT_EVIDENCE":
        notes.append("insufficient evidence: no usable recorded or synthetic observation (nothing is estimated)")
    if verdict == "SYNTHETIC_ONLY":
        notes.append("synthetic observations only: labelled synthetic; no recorded evidence")
    out = seal(QualityVerdict, {
        "verdict": verdict, "per_fact": tuple(per), "conflicts": tuple(conflicts), "measurement_changed": bool(changed),
        "missing": sum(1 for f in facts if f.status == "MISSING"), "quarantined": inp.quarantined,
        "usable_recorded": rec, "usable_synthetic": syn, "annotations": tuple(notes),
        "prior_sha256": inp.facts.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 5. A48 / C035 (W16): metric snapshot and lineage ------------------------------------------------
class SnapshotInput(SkillModel):
    scope: ScopeRef
    as_of: str
    matrix: EntitlementMatrix
    raw: RawObservations
    facts: MetricFacts
    quality: QualityVerdict


class MetricSnapshot(SkillModel):
    snapshot_id: str
    as_of: str
    fact_ids: tuple[str, ...]
    lineage: tuple[dict[str, Any], ...]
    restricted_fact_ids: tuple[str, ...]
    quarantined_record_ids: tuple[str, ...]
    memory_eligible_fact_ids: tuple[str, ...]
    memory_write: Literal["NONE"] = "NONE"
    cross_brand: Literal[False] = False
    prior_sha256: str
    sha256: str


def metric_snapshot(rt: StepRuntime, inp: SnapshotInput) -> HandlerResult:
    rt.use_tool("versioned memory store")
    elig = {r.channel_id: r.memory_eligible for r in inp.matrix.rows}
    usable = {q.fact_id for q in inp.quality.per_fact if q.usable}
    restricted = tuple(f.fact_id for f in inp.facts.facts if not elig.get(f.channel_id, False))
    src = {r.record_id: r.source_id for r in inp.raw.records}
    lineage = tuple({"fact_id": f.fact_id, "version": f.version, "supersedes": f.supersedes, "record_id": f.record_id,
                     "source_id": src.get(f.record_id), "evidence_ref": f.evidence_ref} for f in inp.facts.facts)
    mem = tuple(f.fact_id for f in inp.facts.facts
                if f.fact_id in usable and elig.get(f.channel_id, False) and not f.synthetic)
    sid = f"msnap-{sha([inp.scope.tenant_id, inp.scope.brand_id, inp.facts.sha256])[:16]}"
    out = seal(MetricSnapshot, {
        "snapshot_id": sid, "as_of": inp.as_of, "fact_ids": tuple(f.fact_id for f in inp.facts.facts),
        "lineage": lineage, "restricted_fact_ids": restricted,
        "quarantined_record_ids": tuple(r.record_id for r in inp.raw.records if r.status == "QUARANTINED"),
        "memory_eligible_fact_ids": mem, "prior_sha256": inp.quality.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 6. A37 / C050 (W16): platform-native reporting view --------------------------------------------
class ViewInput(SkillModel):
    scope: ScopeRef
    window: Window
    facts: MetricFacts
    quality: QualityVerdict
    snapshot: MetricSnapshot


class ReportingView(SkillModel):
    platforms: tuple[dict[str, Any], ...]
    verdict: str
    insufficient_evidence: bool
    evidence_synthetic_only: bool
    statements: tuple[str, ...]
    ranking: None = None
    totals: None = None
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL"] = "HOLD_FOR_HUMAN_APPROVAL"
    prior_sha256: str
    sha256: str


def reporting_view(rt: StepRuntime, inp: ViewInput) -> HandlerResult:
    rt.use_tool("approved KPI dashboard")
    q = {x.fact_id: x for x in inp.quality.per_fact}
    plats: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for f in inp.facts.facts:
        plats.setdefault(f.platform, {}).setdefault(f.channel_id, []).append(
            {"fact_id": f.fact_id, "metric": f.metric, "value": f.value, "unit": f.unit, "status": f.status,
             "missing_reason": f.missing_reason, "measure_class": f.measure_class, "evidence_class": f.evidence_class,
             "synthetic": f.synthetic, "version": f.version, "flags": list(q[f.fact_id].flags),
             "window_start_at": f.window_start_at, "window_end_at": f.window_end_at, "region": f.region})
    platforms = tuple({"platform": p, "channels": [{"channel_id": c, "metrics": ms} for c, ms in sorted(chs.items())]}
                      for p, chs in sorted(plats.items()))
    v = inp.quality.verdict
    st = [f"{len(inp.facts.facts)} metric fact(s), {inp.quality.missing} missing (shown as MISSING, never 0), "
          f"{inp.quality.quarantined} observation(s) quarantined, {len(inp.quality.conflicts)} conflict(s).",
          "Reported per platform and channel: no cross-platform rank, no totals and no reach or follower sums."]
    if v == "INSUFFICIENT_EVIDENCE":
        st.insert(0, "INSUFFICIENT EVIDENCE: no usable recorded observation; nothing was estimated or filled in.")
    elif v == "SYNTHETIC_ONLY":
        st.insert(0, "SYNTHETIC ONLY: every usable value is synthetic test data, not a recorded measurement.")
    if inp.quality.measurement_changed:
        st.append("Measurement definition changed within the run: an instrument audit precedes any conclusion.")
    out = seal(ReportingView, {"platforms": platforms, "verdict": v, "insufficient_evidence": v == "INSUFFICIENT_EVIDENCE",
                               "evidence_synthetic_only": v == "SYNTHETIC_ONLY", "statements": tuple(st),
                               "prior_sha256": inp.snapshot.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.9)


def _t(name: str) -> str:
    return f"test_cb_analytics_skills::{name}"


W16 = frozenset({"W16"})
W16_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A42", "C046", W16, EntitlementInput, EntitlementMatrix, frozenset({"rule registry", "access checks"}),
                   entitlement_matrix, (_t("test_w16_entitlement_matrix_scope_telegram_and_ai_scores"),),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A45", "C045", W16, RawInput, RawObservations,
                   frozenset({"telemetry", "queue and resource monitoring"}), raw_observations,
                   (_t("test_w16_raw_quarantines_parser_errors_replays_and_unauthorized"),
                    _t("test_w16_rate_limit_quarantines_overflow")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A38", "C048", W16, FactInput, MetricFacts, frozenset({"schema validation"}), metric_facts,
                   (_t("test_w16_facts_normalize_keep_classes_separate_and_version_revisions"),),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A09", "C047", W16, QualityInput, QualityVerdict,
                   frozenset({"source verification", "conflict registry"}), quality_verdict,
                   (_t("test_w16_quality_missing_never_zero_conflicts_and_verdicts"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A48", "C035", W16, SnapshotInput, MetricSnapshot, frozenset({"versioned memory store"}),
                   metric_snapshot, (_t("test_w16_snapshot_isolates_restricted_and_synthetic_from_memory"),),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A37", "C050", W16, ViewInput, ReportingView, frozenset({"approved KPI dashboard"}), reporting_view,
                   (_t("test_w16_chain_and_finalize"), _t("test_w16_no_observations_is_insufficient_evidence")),
                   "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["W16_IMPLEMENTATIONS", "METRIC_CATALOG", "W16_GATES", "MetricFact", "sha", "seal", "sealed_ok", "chain_ok",
           "parse_ts", "window_days", "ScopeRef", "Window", "Observation", "ChannelRef"]
