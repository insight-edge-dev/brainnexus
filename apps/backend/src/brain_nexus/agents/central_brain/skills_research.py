"""Sandbox implementations for W02 "Historical source ingestion and backfill" and W03 "Live signal monitoring and
verification" (Batch 4 lane E).

Nothing is fetched from the network. Records and signals are manual exports or explicitly synthetic fixtures carried
by the request; every source is admitted (or refused) through ``connectors.source_connectors.SourceConnectorGateway``,
whose real adapters are disabled stubs (entitlement unknown; no provider-gateway approval). Deterministic code only.

W02 (P0):

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A46 Security & Access | O46 (W02 variant) | Source authorization record |
| 2 | A05 Historical Intelligence | C005 Seasonality and calendar (pinned) | Backfill queue grouped by source/window |
| 3 | A45 Systems Operations | C045 (W02 variant) | Raw manifests + fetch provenance |
| 4 | A09 Data Verification | C047 (W02 variant) | Validated records and coverage map |
| 5 | A48 Knowledge & Memory | C035 (W02 variant) | Searchable approved evidence; exclusions registry |
| 6 | A05 Historical Intelligence | C001 Evergreen demand (pinned) | Demand baseline and research brief |

W03 (P1):

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A06 Real-Time Intelligence | C002 Daily trend detection (pinned) | Candidate trend signal |
| 2 | A09 Data Verification | C047 (W03 variant) | Verified trend dossier or pending evidence |
| 3 | A08 Audience Intelligence | C008 Adjacent demand mapping (pinned) | Audience context |
| 4 | A11 Opportunity Intelligence | C015 Opportunity scoring (pinned) | Opportunity with rationale and expiry |
| 5 | A03 Orchestration | O03 (W03 variant) | Queued opportunity with SLA and dependencies |

Gates (each enforced and tested): rankings are not checked or scraped without permission, and no paid source is taken
for granted; history of 12-24 months for demand and 30-90 days for content is wished for, not required; retries have a
limit, a late or failed value is never written as zero, and logs hold no secret; counters of today say nothing about
the past; restricted Telegram data is only used in its own reporting layer; missing history alone does not stop Day 1;
polling follows the real entitlement; an unchecked claim is not passed on as fact; signals are grouped or consented
and nobody is profiled; nothing publishes itself or claims a ranking without proof; risk comes before urgency.
Exceptions: unauthorized/incomplete source -> stop the connector / mark a gap and route to W04; conflicting
evidence -> hold for clarification; unavailable connector -> W04; expired trend -> revalidate or archive.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import timedelta
from statistics import median
from typing import Any, Literal

from brain_nexus.agents.central_brain.research_history import covers, region_key, with_history
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.opportunity_engines import Decision, Gate, Observed, decide, of_stream, rules_gate, site, voices
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_analytics import ScopeRef, parse_ts, seal, sha
from brain_nexus.agents.central_brain.trade_calls import is_trade_call, only_a_place
from brain_nexus.config import provisional_defaults as provisional
from brain_nexus.connectors.source_connectors import FetchRequest, SourceConnectorGateway
from brain_nexus.core.ai_use import WHY_NOT
from brain_nexus.core.redaction import secret_kinds

DEMAND_TARGET_MONTHS = (12, 24)  # launch target, not a hard gate
CONTENT_TARGET_DAYS = (30, 90)
# Batch 5 lane E: thresholds come from config.provisional_defaults (PROVISIONAL; same values as batch 4)
MIN_BASELINE_PERIODS = provisional.MIN_BASELINE_PERIODS  # fewer usable periods -> INSUFFICIENT_HISTORY
MIN_COHORT = provisional.W03_MIN_COHORT  # an audience aggregate below this size could identify people
SENSITIVE_ATTRIBUTES = frozenset({"health", "religion", "caste", "ethnicity", "political", "politics",
                                  "sexual_orientation", "biometric", "precise_location", "minor", "children",
                                  "income", "personal_finance", "disability", "immigration", "trade_union"})
RANK_CLAIM = re.compile(r"(?i)(#\s?1\b|\bnumber one\b|\bno\.\s?1\b|\branks? (first|top)\b|\btop[- ]ranked\b|"
                        r"\branked #?\d+\b|\bguaranteed (ranking|reach|views)\b)")
SLA_HOURS = dict(provisional.RESPONSE_WINDOW_HOURS)
VERIFIED_MIN_SOURCES = provisional.VERIFIED_SIGNAL_MIN_SOURCES
DEMAND_CATEGORIES = frozenset({"search_demand", "news", "community", "manual_research"})
CONTENT_CATEGORIES = frozenset({"platform_history", "telegram"})
REPORTING_ONLY = frozenset({"telegram"})
GATEWAY = SourceConnectorGateway()


def months(start: str, end: str) -> float:
    return round((parse_ts(end) - parse_ts(start)).total_seconds() / (86400 * 30.4375), 2)


def days(start: str, end: str) -> float:
    return round((parse_ts(end) - parse_ts(start)).total_seconds() / 86400, 2)


def uncovered(start: str, end: str, periods: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """The parts of ``start``..``end`` that no period touches. Periods may overlap, repeat or reach over the edges."""
    out, at = [], start
    for a, b in sorted(periods, key=lambda p: parse_ts(p[0])):
        if parse_ts(a) >= parse_ts(end):
            break
        if parse_ts(a) > parse_ts(at):
            out.append((at, a))
        if parse_ts(b) > parse_ts(at):
            at = b
    return [*out, (at, end)] if parse_ts(at) < parse_ts(end) else out


class SourceIn(SkillModel):
    source_id: str
    category: str
    connector_id: str
    method: str
    authorization: str
    authorization_ref: str | None = None
    ai_use: str = "unknown"
    permission_revoked: bool = False
    paid: bool = False
    simulate: str = "ok"
    poll_interval_minutes: int | None = None


class SourceRow(SkillModel):
    source_id: str
    category: str
    connector_id: str
    method: str
    status: Literal["AUTHORIZED", "REPORTING_ONLY", "GAP", "REFUSED", "REVOKED"]
    code: str
    reason: str
    route_to: Literal["W04"] | None = None
    memory_eligible: bool
    synthetic: bool
    # by what right it is used: the claim, the proof it names, and what a person said about AI
    authorization: str | None = None
    authorization_ref: str | None = None
    ai_use: str = "unknown"


def authorize_source(s: SourceIn) -> SourceRow:
    """Deterministic source admission (shared by W02 step 1 and W03 step 1)."""
    adm = GATEWAY.admit(s.connector_id, s.method)
    kind = adm.spec.kind if adm.spec else None
    synthetic = kind == "mock"

    def row(status: str, code: str, reason: str, route: bool = True) -> SourceRow:
        return SourceRow(source_id=s.source_id, category=s.category, connector_id=s.connector_id, method=s.method,
                         status=status, code=code, reason=reason,  # type: ignore[arg-type]
                         route_to="W04" if route else None,
                         memory_eligible=status == "AUTHORIZED" and not synthetic, synthetic=synthetic,
                         authorization=s.authorization, authorization_ref=s.authorization_ref, ai_use=s.ai_use)

    if adm.code == "METHOD_FORBIDDEN":
        return row("REFUSED", adm.code, adm.reason)
    if s.paid:
        return row("REFUSED", "PAID_CONNECTOR_NOT_ASSUMED",
                   "a paid connector is never assumed: no approved spend cap (paid usage OFF); route to W04")
    if s.permission_revoked:
        return row("REVOKED", "PERMISSION_REVOKED", "permission revoked: connector stopped; records quarantined "
                   "per policy (never retrieved)")
    if s.authorization == "none":
        return row("GAP", "SOURCE_NOT_AUTHORIZED", "no authorization basis: connector stopped, gap routed to W04")
    if not adm.admitted:
        return row("GAP", adm.code, adm.reason)
    if (s.authorization == "synthetic_fixture") != synthetic:
        return row("GAP", "AUTHORIZATION_MISMATCH",
                   "synthetic_fixture authorization is valid for the synthetic connector only (and only it)")
    if s.authorization != "synthetic_fixture" and not s.authorization_ref:
        return row("GAP", "INCOMPLETE_SOURCE", "authorization reference missing: incomplete source, gap routed to W04")
    if s.category in REPORTING_ONLY:
        return row("REPORTING_ONLY", "REPORTING_ONLY", "Telegram restricted data: isolated reporting-only layer "
                   "(no applicable permission for AI memory or search)", route=False)
    if not synthetic and s.ai_use != "allowed":  # TR15-01: these runs exist for AI, so a source without that permission is not taken at all
        return row("REFUSED" if s.ai_use == "refused" else "GAP", "AI_USE_REFUSED" if s.ai_use == "refused" else "AI_USE_NOT_RECORDED",
                   f"{WHY_NOT.get(s.ai_use, WHY_NOT['unknown'])}: not taken", route=False)
    return row("AUTHORIZED", "ADMITTED", adm.reason + ("; synthetic fixture (labelled)" if synthetic else ""),
               route=False)


def _usable(r: SourceRow) -> bool:
    return r.status in ("AUTHORIZED", "REPORTING_ONLY")


# ==== W02 ===========================================================================================
class Windows(SkillModel):
    demand_start_at: str
    demand_end_at: str
    content_start_at: str | None = None
    content_end_at: str | None = None


# ---- 1. A46 / O46 (W02): source authorization record ----------------------------------------------
class AuthInput(SkillModel):
    scope: ScopeRef
    as_of: str
    sources: tuple[SourceIn, ...]


class AuthorizationRecord(SkillModel):
    rows: tuple[SourceRow, ...]
    authorized: int
    gaps: int
    refused: int
    route_to_w04: tuple[str, ...]
    rules: tuple[str, ...]
    prior_sha256: None = None
    sha256: str


def source_authorization(rt: StepRuntime, inp: AuthInput) -> HandlerResult:
    rt.use_tool("IAM grant metadata")
    rt.use_tool("security audit console")
    rows = tuple(authorize_source(s) for s in sorted(inp.sources, key=lambda s: s.source_id))
    out = seal(AuthorizationRecord, {
        "rows": rows, "authorized": sum(1 for r in rows if _usable(r)),
        "gaps": sum(1 for r in rows if r.status in ("GAP", "REVOKED")),
        "refused": sum(1 for r in rows if r.status == "REFUSED"),
        "route_to_w04": tuple(r.source_id for r in rows if r.route_to == "W04"),
        "rules": ("No automatic rank checks, scraping or paid connectors that nobody permitted.",)})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 2. A05 / C005 (W02): backfill queue grouped by source/window ---------------------------------
class QueueInput(SkillModel):
    scope: ScopeRef
    windows: Windows
    authorization: AuthorizationRecord


class QueueItem(SkillModel):
    queue_id: str
    source_id: str
    connector_id: str
    window_kind: Literal["demand", "content"]
    start_at: str
    end_at: str
    span: float
    span_unit: Literal["months", "days"]
    target: str
    target_status: Literal["MEETS_TARGET", "BELOW_TARGET", "ABOVE_TARGET"]


class BackfillQueue(SkillModel):
    items: tuple[QueueItem, ...]
    skipped: tuple[dict[str, str], ...]
    hard_gate: Literal[False] = False
    notes: tuple[str, ...]
    prior_sha256: str
    sha256: str


def _target(span: float, lo: float, hi: float) -> str:
    return "BELOW_TARGET" if span < lo else "ABOVE_TARGET" if span > hi else "MEETS_TARGET"


def backfill_queue(rt: StepRuntime, inp: QueueInput) -> HandlerResult:
    rt.use_tool("source register")
    w = inp.windows
    items: list[QueueItem] = []
    skipped: list[dict[str, str]] = []
    for r in inp.authorization.rows:
        if not _usable(r):
            skipped.append({"source_id": r.source_id, "reason": f"{r.status}: {r.code}"})
            continue
        if r.category in CONTENT_CATEGORIES:
            if w.content_start_at is None or w.content_end_at is None:
                skipped.append({"source_id": r.source_id, "reason": "no content window requested: not queued"})
                continue
            span = days(w.content_start_at, w.content_end_at)
            items.append(QueueItem(queue_id=f"bq-{sha([r.source_id, 'content', w.content_start_at])[:12]}",
                                   source_id=r.source_id, connector_id=r.connector_id, window_kind="content",
                                   start_at=w.content_start_at, end_at=w.content_end_at, span=span, span_unit="days",
                                   target="30-90 days content where available",
                                   target_status=_target(span, *CONTENT_TARGET_DAYS)))  # type: ignore[arg-type]
        else:
            span = months(w.demand_start_at, w.demand_end_at)
            items.append(QueueItem(queue_id=f"bq-{sha([r.source_id, 'demand', w.demand_start_at])[:12]}",
                                   source_id=r.source_id, connector_id=r.connector_id, window_kind="demand",
                                   start_at=w.demand_start_at, end_at=w.demand_end_at, span=span, span_unit="months",
                                   target="12-24 months demand", target_status=_target(span, *DEMAND_TARGET_MONTHS)))
    items.sort(key=lambda i: i.start_at, reverse=True)  # the most recent time first
    notes = ["The 12-24 month demand / 30-90 day content windows are launch targets, not a hard gate."]
    if any(i.target_status == "BELOW_TARGET" for i in items):
        notes.append("At least one window is below its target: recorded as a coverage note, never blocking.")
    out = seal(BackfillQueue, {"items": tuple(items), "skipped": tuple(skipped), "notes": tuple(notes),
                               "prior_sha256": inp.authorization.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 3. A45 / C045 (W02): raw manifests + fetch provenance -----------------------------------------
class ManifestInput(SkillModel):
    scope: ScopeRef
    as_of: str
    sources: tuple[SourceIn, ...]
    records: tuple[dict[str, Any], ...]
    queue: BackfillQueue


class Manifest(SkillModel):
    queue_id: str
    source_id: str
    connector_id: str
    window_kind: str
    window_start_at: str
    window_end_at: str
    outcome: str
    attempts: int
    backoff_s: tuple[int, ...]
    record_count: int | None
    records: tuple[dict[str, Any], ...]
    withheld: tuple[dict[str, str], ...]
    synthetic: bool
    reason: str
    fetched_at: str
    manifest_sha256: str


class RawManifests(SkillModel):
    manifests: tuple[Manifest, ...]
    by_outcome: dict[str, int]
    secrets_withheld: int
    prior_sha256: str
    sha256: str


def _secret_fields(rec: dict[str, Any]) -> tuple[str, ...]:
    return tuple(k for k, v in rec.items() if isinstance(v, str) and secret_kinds(v))


def raw_manifests(rt: StepRuntime, inp: ManifestInput) -> HandlerResult:
    rt.use_tool("telemetry")
    rt.use_tool("queue and resource monitoring")
    srcs = {s.source_id: s for s in inp.sources}
    out_m: list[Manifest] = []
    withheld_total = 0
    for q in inp.queue.items:
        s = srcs[q.source_id]
        recs = tuple(r for r in inp.records if r.get("source_id") == q.source_id
                     and r.get("kind") == q.window_kind)
        res = GATEWAY.fetch(FetchRequest(connector_id=s.connector_id, source_id=s.source_id, method=s.method,  # type: ignore[arg-type]
                                         window_start_at=q.start_at, window_end_at=q.end_at, records=recs,
                                         simulate=s.simulate))  # type: ignore[arg-type]
        kept, withheld = [], []
        for r in res.records:
            bad = _secret_fields(r)
            if bad:  # no secret in logs: the record is withheld; only the field names are recorded
                withheld.append({"record_id": str(r.get("record_id")), "reason": "secret-like content in "
                                 + ", ".join(bad) + ": withheld (value never logged)"})
            else:
                kept.append(r)
        withheld_total += len(withheld)
        out_m.append(Manifest(queue_id=q.queue_id, source_id=q.source_id, connector_id=s.connector_id,
                              window_kind=q.window_kind, window_start_at=q.start_at, window_end_at=q.end_at,
                              outcome=res.outcome, attempts=res.attempts,
                              backoff_s=res.backoff_s,
                              record_count=len(kept) if res.record_count is not None else None,
                              records=tuple(kept), withheld=tuple(withheld), synthetic=res.synthetic,
                              reason=res.reason, fetched_at=inp.as_of, manifest_sha256=res.manifest_sha256))
    by: dict[str, int] = {}
    for m in out_m:
        by[m.outcome] = by.get(m.outcome, 0) + 1
    out = seal(RawManifests, {"manifests": tuple(out_m), "by_outcome": by, "secrets_withheld": withheld_total,
                              "prior_sha256": inp.queue.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 4. A09 / C047 (W02): validated records and coverage map ---------------------------------------
class ValidatedRecord(SkillModel):
    record_id: str
    source_id: str
    kind: str
    metric: str
    value: float | None
    unit: str
    period_start_at: str
    period_end_at: str
    status: Literal["VALID", "MISSING", "REJECTED", "CONFLICT"]
    reasons: tuple[str, ...]
    synthetic: bool
    evidence_ref: str
    usable: bool
    region: str | None = None
    observed_at: str | None = None  # when it was read off; the period says what time it is about


class ValidateInput(SkillModel):
    scope: ScopeRef
    as_of: str
    seen_record_ids: tuple[str, ...] = ()
    manifests: RawManifests
    history: tuple[ValidatedRecord, ...] = ()  # what approved runs of this brand hold already


class Missing(SkillModel):
    start_at: str
    end_at: str  # the first moment that is no longer missing


class Coverage(SkillModel):
    source_id: str
    window_kind: str
    fetch_outcome: str
    status: Literal["COVERED", "PARTIAL", "GAP", "DELAYED", "UNAVAILABLE", "FAILED", "RATE_LIMITED", "REFUSED"]
    periods_usable: int | None  # None when nothing was fetched (never 0 for a failed fetch)
    months_covered: float | None
    route_to: Literal["W04"] | None = None
    days_covered: float | None = None  # the time itself: two figures for the same week are one week
    days_asked: float | None = None
    periods_known: int = 0  # held already by an approved run: a repeated entry adds nothing and loses nothing
    missing: tuple[Missing, ...] = ()  # which part of the asked time has no figure


class ValidatedRecords(SkillModel):
    records: tuple[ValidatedRecord, ...]
    coverage: tuple[Coverage, ...]
    usable: int
    rejected: int
    missing: int
    conflicts: int
    prior_sha256: str
    sha256: str


def validated_records(rt: StepRuntime, inp: ValidateInput) -> HandlerResult:
    rt.use_tool("source verification")
    rt.use_tool("conflict registry")
    seen = set(inp.seen_record_ids)
    in_run: set[str] = set()
    out: list[ValidatedRecord] = []
    coverage: list[Coverage] = []
    for m in inp.manifests.manifests:
        mine: list[ValidatedRecord] = []
        for r in m.records:
            reasons: list[str] = []
            rid = str(r["record_id"])
            if r.get("basis") == "current_counter":
                reasons.append("value read from today's post counter: never inferred as a historical metric")
            if rid in in_run or rid in seen:
                reasons.append("replayed record id: already ingested (not double counted)")
            if bool(r.get("synthetic")) != m.synthetic:
                reasons.append("synthetic label does not match the connector (synthetic is never presented as real)")
            if r["period_start_at"] < m.window_start_at or r["period_end_at"] > m.window_end_at:
                reasons.append("period lies outside the queued window")
            in_run.add(rid)
            status = "REJECTED" if reasons else ("MISSING" if r.get("value") is None else "VALID")
            if status == "MISSING":
                reasons.append(f"MISSING: {r.get('missing_reason')} (never 0, never interpolated)")
            mine.append(ValidatedRecord(
                record_id=rid, source_id=m.source_id, kind=str(r["kind"]), metric=str(r["metric"]),
                value=r.get("value"), unit=str(r["unit"]), period_start_at=r["period_start_at"],
                period_end_at=r["period_end_at"], status=status, reasons=tuple(reasons),  # type: ignore[arg-type]
                synthetic=bool(r.get("synthetic")), evidence_ref=str(r["evidence_ref"]), usable=status == "VALID",
                region=r.get("region"), observed_at=r.get("observed_at")))
        groups: dict[tuple[str, ...], list[int]] = {}
        for i, x in enumerate(mine):
            if x.status == "VALID":
                groups.setdefault((x.metric, x.period_start_at, x.period_end_at, region_key(x.region)), []).append(i)
        for idxs in groups.values():
            if len({mine[i].value for i in idxs}) > 1:
                for i in idxs:
                    mine[i] = mine[i].model_copy(update={
                        "status": "CONFLICT", "usable": False,
                        "reasons": mine[i].reasons + ("conflicting values for the same period: annotated, never "
                                                      "averaged",)})
        out.extend(mine)
        periods = {(x.period_start_at, x.period_end_at) for x in mine if x.usable}
        known = {(x.period_start_at, x.period_end_at) for x in inp.history if x.usable and x.source_id == m.source_id and (x.kind == "demand") ==
                 (m.window_kind == "demand") and x.period_start_at < m.window_end_at and x.period_end_at > m.window_start_at} - periods
        holes = uncovered(m.window_start_at, m.window_end_at, periods | known)
        asked = days(m.window_start_at, m.window_end_at)
        window: dict[str, Any] = {"days_asked": asked, "periods_known": len(known), "missing": tuple(Missing(start_at=a, end_at=b) for a, b in holes)}
        if m.outcome != "FETCHED":
            coverage.append(Coverage(source_id=m.source_id, window_kind=m.window_kind, fetch_outcome=m.outcome,
                                     status=m.outcome, periods_usable=None, months_covered=None,  # type: ignore[arg-type]
                                     route_to="W04" if m.outcome in ("UNAVAILABLE", "REFUSED", "FAILED") else None, **window))
            continue
        cov_d = max(0.0, round(asked - sum(days(a, b) for a, b in holes), 2))
        cov_m = round(cov_d / 30.4375, 2)
        enough = cov_m >= (DEMAND_TARGET_MONTHS[0] if m.window_kind == "demand" else CONTENT_TARGET_DAYS[0] / 30.4375)
        status = "GAP" if not (periods or known) else "COVERED" if enough and not holes else "PARTIAL"
        coverage.append(Coverage(source_id=m.source_id, window_kind=m.window_kind, fetch_outcome=m.outcome,
                                 status=status, periods_usable=len(periods), months_covered=cov_m, days_covered=cov_d,  # type: ignore[arg-type]
                                 route_to="W04" if status == "GAP" else None, **window))
    res = seal(ValidatedRecords, {
        "records": tuple(out), "coverage": tuple(coverage), "usable": sum(1 for x in out if x.usable),
        "rejected": sum(1 for x in out if x.status == "REJECTED"), "missing": sum(1 for x in out if x.status == "MISSING"),
        "conflicts": sum(1 for x in out if x.status == "CONFLICT"), "prior_sha256": inp.manifests.sha256})
    return HandlerResult(ResultStatus.COMPLETED, res, (), 1.0)


# ---- 5. A48 / C035 (W02): searchable approved evidence + exclusions registry -----------------------
class EvidenceInput(SkillModel):
    scope: ScopeRef
    as_of: str
    authorization: AuthorizationRecord
    validated: ValidatedRecords


class EvidenceRegistry(SkillModel):
    registry_id: str
    searchable_after_approval: tuple[str, ...]
    reporting_only: tuple[str, ...]
    synthetic_labelled: tuple[str, ...]
    exclusions: tuple[dict[str, str], ...]
    search_status: Literal["PENDING_HUMAN_APPROVAL"] = "PENDING_HUMAN_APPROVAL"
    memory_write: Literal["NONE"] = "NONE"
    cross_brand: Literal[False] = False
    prior_sha256: str
    sha256: str


def evidence_registry(rt: StepRuntime, inp: EvidenceInput) -> HandlerResult:
    rt.use_tool("versioned memory store")
    rows = {r.source_id: r for r in inp.authorization.rows}
    searchable, reporting, synthetic, excl = [], [], [], []
    for r in inp.authorization.rows:
        if not _usable(r):
            excl.append({"ref": f"source:{r.source_id}", "reason": f"{r.status}: {r.reason}"})
    for x in inp.validated.records:
        src = rows.get(x.source_id)
        if not x.usable:
            excl.append({"ref": f"record:{x.record_id}", "reason": f"{x.status}: " + "; ".join(x.reasons)})
        elif x.synthetic:
            synthetic.append(x.record_id)
        elif src is not None and src.status == "REPORTING_ONLY":
            reporting.append(x.record_id)
        else:
            searchable.append(x.record_id)
    out = seal(EvidenceRegistry, {
        "registry_id": f"evreg-{sha([inp.scope.tenant_id, inp.scope.brand_id, inp.validated.sha256])[:16]}",
        "searchable_after_approval": tuple(searchable), "reporting_only": tuple(reporting),
        "synthetic_labelled": tuple(synthetic), "exclusions": tuple(excl), "prior_sha256": inp.validated.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 6. A05 / C001 (W02): demand baseline and research brief ---------------------------------------
class BaselineInput(SkillModel):
    scope: ScopeRef
    as_of: str
    windows: Windows
    validated: ValidatedRecords
    registry: EvidenceRegistry
    route_to_w04: tuple[str, ...]
    history: tuple[ValidatedRecord, ...] = ()  # Mission 45: approved entries of earlier runs of this brand

    def counted(self) -> tuple[tuple[ValidatedRecord, ...], int]:
        """The entries the calculation rests on, and how many of them come from earlier runs."""
        eligible = {*self.registry.searchable_after_approval, *self.registry.synthetic_labelled}
        own = tuple(x for x in self.validated.records if x.record_id in eligible)
        both = with_history(own, self.history, self.windows.demand_start_at, self.windows.demand_end_at)
        return both, len(both) - len(own)


class Baseline(SkillModel):
    source_id: str
    metric: str
    unit: str
    periods: int
    status: Literal["BASELINE", "INSUFFICIENT_HISTORY"]
    median: float | None
    minimum: float | None
    maximum: float | None
    evidence_class: Literal["recorded", "synthetic"]
    covers: str = ""  # Mission 45: a day, a week, a month; figures of different lengths have their own baseline
    region: str | None = None


class ResearchBrief(SkillModel):
    baselines: tuple[Baseline, ...]
    evidence_status: Literal["RECORDED", "SYNTHETIC_ONLY", "NO_USABLE_RECORDS"]
    coverage_gaps: tuple[str, ...]
    day1_hold: Literal[False] = False
    statements: tuple[str, ...]
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL"] = "HOLD_FOR_HUMAN_APPROVAL"
    prior_sha256: str
    sha256: str


def gap_text(c: Coverage) -> str:
    said = f"{c.source_id}/{c.window_kind}: {c.status}"
    if c.days_covered is not None and c.days_asked is not None:
        said += f", {c.days_covered:g} of {c.days_asked:g} days"
    gone = [f"{m.start_at[:10]} until before {m.end_at[:10]}" for m in c.missing]
    return said + (f"; missing: {', '.join(gone[:12])}" + (f" and {len(gone) - 12} more" if len(gone) > 12 else "") if gone else "")


def demand_baseline(rt: StepRuntime, inp: BaselineInput) -> HandlerResult:
    rt.use_tool("normalizer")
    rt.use_tool("source register")
    counted, earlier = inp.counted()
    groups: dict[tuple[str, str, str, bool, str, str], list[float]] = {}
    said: dict[str, str | None] = {}  # a region as it was first written
    for x in counted:
        if x.kind == "demand" and x.value is not None:
            said.setdefault(region_key(x.region), x.region)
            groups.setdefault((x.source_id, x.metric, x.unit, x.synthetic, covers(x.period_start_at, x.period_end_at), region_key(x.region)),
                              []).append(x.value)
    bases = []
    for (src, metric, unit, syn, span, region), vals in sorted(groups.items()):
        ok = len(vals) >= MIN_BASELINE_PERIODS
        bases.append(Baseline(source_id=src, metric=metric, unit=unit, periods=len(vals),
                              status="BASELINE" if ok else "INSUFFICIENT_HISTORY",
                              median=round(median(vals), 4) if ok else None, minimum=min(vals) if ok else None,
                              maximum=max(vals) if ok else None, evidence_class="synthetic" if syn else "recorded",
                              covers=span, region=said[region]))
    real = [b for b in bases if b.evidence_class == "recorded"]
    status = "RECORDED" if real else "SYNTHETIC_ONLY" if bases else "NO_USABLE_RECORDS"
    gaps = tuple(gap_text(c) for c in inp.validated.coverage if c.status != "COVERED")
    st = [f"Demand window {inp.windows.demand_start_at} to {inp.windows.demand_end_at} "
          f"({months(inp.windows.demand_start_at, inp.windows.demand_end_at)} months; target 12-24, not a hard gate).",
          f"{len([b for b in bases if b.status == 'BASELINE'])} baseline(s); "
          f"{len([b for b in bases if b.status == 'INSUFFICIENT_HISTORY'])} with insufficient history (null, never "
          "estimated); no historical metric was inferred from today's counters.",
          "Day 1 is not held for missing backfill: coverage gaps are recorded and routed to W04 manual evidence."]
    if earlier:
        st.append(f"{earlier} approved figure(s) of earlier runs of this brand are counted as well.")
    if status == "SYNTHETIC_ONLY":
        st.insert(0, "SYNTHETIC ONLY: every baseline is synthetic test data, not a recorded measurement.")
    if status == "NO_USABLE_RECORDS":
        st.insert(0, "NO USABLE RECORDS: no baseline could be computed (nothing was estimated or filled in).")
    if inp.route_to_w04:
        st.append("Sources routed to W04: " + ", ".join(inp.route_to_w04) + ".")
    out = seal(ResearchBrief, {"baselines": tuple(bases), "evidence_status": status, "coverage_gaps": gaps,
                               "statements": tuple(st), "prior_sha256": inp.registry.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.9)


# ==== W03 ===========================================================================================
# ---- 1. A06 / C002 (W03): candidate trend signal --------------------------------------------------
class SignalsInput(SkillModel):
    scope: ScopeRef
    as_of: str
    sources: tuple[SourceIn, ...]
    signals: tuple[dict[str, Any], ...]
    seen_signal_ids: tuple[str, ...] = ()
    earlier: tuple[dict[str, Any], ...] = ()  # Mission 45: signals approved runs of this brand accepted
    entered: dict[str, dict[str, str]] = {}  # id or announcement -> the earlier entry: its state, its title and since when


class Candidate(SkillModel):
    signal_id: str
    source_id: str
    kind: str
    topic: str
    claim: str
    observed_at: str
    expires_at: str
    risk: str
    urgency: str
    evidence: tuple[dict[str, Any], ...]
    synthetic: bool
    status: Literal["CANDIDATE", "EXPIRED", "REJECTED", "DUPLICATE", "NOT_FETCHED"]
    reasons: tuple[str, ...]
    same_as: str | None = None  # the entry of this run that stands for the same announcement
    source_refs: tuple[dict[str, str], ...] = ()  # every place this announcement came through


def announcement_keys(x: dict[str, Any]) -> tuple[str, ...]:
    """Two notes are one announcement when they say the same and name the same first source. The same words alone are not
    enough (two places may report independently), and the same source alone is not (one report holds many statements)."""
    said = re.sub(r"\W+", " ", f"{x['topic']} {x['claim']}").strip().casefold()
    first = sorted({" ".join(str(e["evidence_ref"]).split()).casefold() for e in x.get("evidence") or () if e.get("stance") == "supports"})
    return tuple(f"same:{sha([said, r])[:32]}" for r in first)


TRADE_CALL = "reads like a call to buy or sell: never used as an observation"
ENTERED_BEFORE = "entered before: it counts once"


def entered_before(topic: str, entry: dict[str, str] | None) -> str:
    """What the person who enters something again has to know: what became of the first entry, and where it stands."""
    e = entry or {}
    if e.get("state") == "waiting":
        return (f'"{topic}" was entered before and still waits for the decision of a second person. It stands under Approvals as "{e["title"]}",'
                f' since {e["since"]}. It can be entered again if it is refused there.')
    if e.get("state") == "approved":
        return f'"{topic}" was entered before and is approved already. It stands under Approvals as "{e["title"]}", since {e["since"]}.'
    if e.get("state") == "running":
        return f'"{topic}" was entered before and is being checked right now.'
    return f'"{topic}" was entered before.'


class CandidateSignals(SkillModel):
    candidates: tuple[Candidate, ...]
    sources: tuple[SourceRow, ...]
    polling_targets: tuple[dict[str, Any], ...]
    fetches: tuple[dict[str, Any], ...]
    route_to_w04: tuple[str, ...]
    prior_sha256: None = None
    sha256: str


def _join(first: dict[str, Any], again: dict[str, Any]) -> None:
    """The second note of one announcement: the first one stands for both and names both places. A place that only repeats
    the same first source confirms nothing, so it never counts as a further source; the higher risk holds for both."""
    first["source_refs"] = (*first["source_refs"], *again["source_refs"])
    known = {(e.get("evidence_ref"), e.get("source_id"), e.get("stance")) for e in first["evidence"]}
    first["evidence"] = (*first["evidence"], *(e for e in again["evidence"] if (e.get("evidence_ref"), e.get("source_id"), e.get("stance")) not in known))
    order = ("low", "medium", "high")
    first["risk"] = max(first["risk"], again["risk"], key=lambda r: order.index(r) if r in order else 2)
    first["synthetic"] = first["synthetic"] or again["synthetic"]
    again.update(status="DUPLICATE", same_as=first["signal_id"],
                 reasons=(f"the same announcement from the same first source as \"{first['topic']}\": it counts once, with both places",))


def candidate_signals(rt: StepRuntime, inp: SignalsInput) -> HandlerResult:
    rt.use_tool("authorized trend and news connectors")
    rt.use_tool("event deduplication")
    rt.use_tool("expiry scheduler")
    rows = {s.source_id: authorize_source(s) for s in inp.sources}
    srcs = {s.source_id: s for s in inp.sources}
    fetched: dict[str, set[str]] = {}
    fetches: list[dict[str, Any]] = []
    route: set[str] = {r.source_id for r in rows.values() if r.route_to == "W04"}
    for sid, r in sorted(rows.items()):
        if not _usable(r):
            continue
        s = srcs[sid]
        recs = tuple(x for x in inp.signals if x.get("source_id") == sid)
        res = GATEWAY.fetch(FetchRequest(connector_id=s.connector_id, source_id=sid, method=s.method,  # type: ignore[arg-type]
                                         window_start_at=inp.as_of, window_end_at=inp.as_of, records=recs,
                                         simulate=s.simulate))  # type: ignore[arg-type]
        fetches.append({"source_id": sid, "outcome": res.outcome, "attempts": res.attempts,
                        "backoff_s": list(res.backoff_s), "record_count": res.record_count,
                        "synthetic": res.synthetic, "reason": res.reason})
        if res.outcome == "FETCHED":
            fetched[sid] = {str(x["signal_id"]) for x in res.records}
        elif res.outcome in ("UNAVAILABLE", "FAILED", "REFUSED"):
            route.add(sid)  # unavailable connector -> W04
    seen = set(inp.seen_signal_ids)
    in_run: set[str] = set()
    lead: dict[str, dict[str, Any]] = {}  # announcement -> the candidate that stands for it
    out: list[dict[str, Any]] = []
    for x in inp.signals:
        sid, src = str(x["signal_id"]), str(x["source_id"])
        r = rows.get(src)
        reasons: list[str] = []
        status = "CANDIDATE"
        if r is None or not _usable(r):
            status = "REJECTED"
            reasons.append("polling target not allowed by actual entitlement: "
                           + (f"{r.status} {r.code}" if r else "unknown source"))
        elif sid not in fetched.get(src, set()):
            status = "NOT_FETCHED"
            reasons.append("source fetch did not return this signal (delayed/unavailable/failed; not zero)")
        elif r.status == "REPORTING_ONLY":
            status = "REJECTED"
            reasons.append("Telegram restricted data is reporting-only: never a trend trigger")
        elif is_trade_call(x["topic"], x["claim"], *(r for e in x.get("evidence") or () if (r := e.get("evidence_ref")) and not only_a_place(r))):
            status = "REJECTED"
            reasons.append(TRADE_CALL)
        elif sid in in_run or sid in seen:
            status = "DUPLICATE"
            reasons.extend((ENTERED_BEFORE, entered_before(str(x["topic"]), inp.entered.get(sid))) if sid not in in_run else
                           ("duplicate signal id: deduplicated (already observed)",))
        elif x["expires_at"] <= inp.as_of:
            status = "EXPIRED"
            reasons.append("expired trend: revalidate with fresh evidence or archive")
        in_run.add(sid)
        me: dict[str, Any] = dict(
            signal_id=sid, source_id=src, kind=str(x["kind"]), topic=str(x["topic"]), claim=str(x["claim"]), observed_at=x["observed_at"],
            expires_at=x["expires_at"], risk=str(x.get("risk", "low")), urgency=str(x.get("urgency", "low")), evidence=tuple(x.get("evidence") or ()),
            synthetic=bool(x.get("synthetic")), status=status, reasons=tuple(reasons), source_refs=({"source_id": src, "signal_id": sid},))
        if status == "CANDIDATE":
            keys = announcement_keys(x)
            twin = next((lead[k] for k in keys if k in lead), None)
            if twin is not None:
                _join(twin, me)
            elif again := [k for k in keys if k in seen]:
                me.update(status="DUPLICATE", reasons=(ENTERED_BEFORE, entered_before(me["topic"], inp.entered.get(again[0]))))
            for k in keys if me["status"] == "CANDIDATE" or twin is not None else ():
                lead.setdefault(k, twin or me)
        out.append(me)
    targets = tuple({"source_id": s.source_id, "connector_id": s.connector_id,
                     "poll_interval_minutes": s.poll_interval_minutes, "entitled": True}
                    for s in inp.sources if _usable(rows[s.source_id]) and s.poll_interval_minutes)
    res_out = seal(CandidateSignals, {"candidates": tuple(Candidate(**c) for c in out), "sources": tuple(rows[k] for k in sorted(rows)),
                                      "polling_targets": targets, "fetches": tuple(fetches),
                                      "route_to_w04": tuple(sorted(route))})
    return HandlerResult(ResultStatus.COMPLETED, res_out, (), 1.0)


# ---- 2. A09 / C047 (W03): verified trend dossier or pending evidence -------------------------------
class VerifyInput(SkillModel):
    scope: ScopeRef
    candidates: CandidateSignals


class Dossier(SkillModel):
    dossier_id: str
    signal_id: str
    topic: str
    claim: str
    claim_status: Literal["VERIFIED", "UNVERIFIED", "CONTESTED"]
    status: Literal["VERIFIED", "PENDING_EVIDENCE", "CONFLICTING"]
    supporting_sources: tuple[str, ...]
    voices: int | None = None  # Mission 46: the independent ones among them; None only on records made before
    contradicting: tuple[str, ...]
    evidence_refs: tuple[str, ...]
    confidence: float
    synthetic: bool
    next_action: str
    source_refs: tuple[dict[str, str], ...] = ()


class Verification(SkillModel):
    dossiers: tuple[Dossier, ...]
    verified: int
    pending: int
    conflicting: int
    prior_sha256: str
    sha256: str


def verify_signals(rt: StepRuntime, inp: VerifyInput) -> HandlerResult:
    rt.use_tool("source verification")
    rt.use_tool("conflict registry")
    ok_src = {r.source_id for r in inp.candidates.sources if r.status == "AUTHORIZED"}
    out: list[Dossier] = []
    for c in inp.candidates.candidates:
        if c.status != "CANDIDATE":
            continue
        ev = [e for e in c.evidence if e.get("source_id") in ok_src]
        sup = sorted({e["source_id"] for e in ev if e.get("stance") == "supports"} | {c.source_id})
        # two places on one website, or with the same proof, are one publisher; a place without a proof stands for itself
        seen_at = {s: {site(e["evidence_ref"]) or e["evidence_ref"] for e in ev if e["source_id"] == s and e.get("stance") == "supports"} for s in sup}
        said = voices(at or {f"source:{s}"} for s, at in seen_at.items())
        con = sorted({e["evidence_ref"] for e in ev if e.get("stance") == "contradicts"})
        synthetic = c.synthetic or any(e.get("synthetic") for e in ev)
        if con:
            status, claim, nxt = "CONFLICTING", "CONTESTED", "hold and request clarification (conflicting evidence)"
        elif said >= VERIFIED_MIN_SOURCES:
            status, claim, nxt = "VERIFIED", "VERIFIED", "eligible for opportunity scoring"
        else:
            status, claim, nxt = "PENDING_EVIDENCE", "UNVERIFIED", ("pending evidence: corroborate from an independent "
                                                                     "authorized source or W04 manual evidence")
        conf = round(min(0.95, 0.25 + 0.2 * said) - (0.3 if con else 0.0), 2)
        out.append(Dossier(dossier_id=f"dos-{sha([c.signal_id, sup, con])[:12]}", signal_id=c.signal_id,
                           topic=c.topic, claim=c.claim, claim_status=claim, status=status,  # type: ignore[arg-type]
                           supporting_sources=tuple(sup), voices=said, contradicting=tuple(con),
                           evidence_refs=tuple(sorted(e["evidence_ref"] for e in ev)), confidence=max(conf, 0.0),
                           synthetic=synthetic, next_action=nxt, source_refs=c.source_refs))
    res = seal(Verification, {"dossiers": tuple(out), "verified": sum(1 for d in out if d.status == "VERIFIED"),
                              "pending": sum(1 for d in out if d.status == "PENDING_EVIDENCE"),
                              "conflicting": sum(1 for d in out if d.status == "CONFLICTING"),
                              "prior_sha256": inp.candidates.sha256})
    return HandlerResult(ResultStatus.COMPLETED, res, (), 1.0)


# ---- 3. A08 / C008 (W03): audience context ---------------------------------------------------------
class AudienceInput(SkillModel):
    scope: ScopeRef
    audience: tuple[dict[str, Any], ...]
    verification: Verification


class AudienceContext(SkillModel):
    accepted: tuple[dict[str, Any], ...]
    rejected: tuple[dict[str, Any], ...]
    by_signal: dict[str, tuple[str, ...]]
    individual_profiles: Literal[0] = 0
    prior_sha256: str
    sha256: str


def audience_context(rt: StepRuntime, inp: AudienceInput) -> HandlerResult:
    rt.use_tool("aggregate audience analytics")
    rt.use_tool("anonymizer")
    known = {i: d.signal_id for d in inp.verification.dossiers for i in (d.signal_id, *(r["signal_id"] for r in d.source_refs))}
    acc, rej = [], []
    by: dict[str, list[str]] = {}
    for a in inp.audience:
        reasons = []
        if not a.get("aggregate"):
            reasons.append("not an aggregate signal (no individual-level data)")
        if not a.get("consented"):
            reasons.append("no recorded consent for this signal")
        size = a.get("cohort_size")
        if size is None or size < MIN_COHORT:
            reasons.append(f"cohort size {'unknown' if size is None else size} below {MIN_COHORT}: could identify people")
        sens = sorted(set(a.get("attributes") or ()) & SENSITIVE_ATTRIBUTES)
        if sens:
            reasons.append("sensitive attribute(s) " + ", ".join(sens) + ": no sensitive profiling")
        if a.get("signal_id") not in known:
            reasons.append("no verified or pending dossier for this signal")
        item = {"audience_id": a["audience_id"], "signal_id": a.get("signal_id"), "segment": a.get("segment"),
                "synthetic": bool(a.get("synthetic"))}
        if reasons:
            rej.append({**item, "reasons": reasons})
        else:
            acc.append({**item, "cohort_size": size, "evidence_ref": a.get("evidence_ref")})
            by.setdefault(known[a["signal_id"]], []).append(str(a.get("segment")))
    res = seal(AudienceContext, {"accepted": tuple(acc), "rejected": tuple(rej),
                                 "by_signal": {k: tuple(v) for k, v in sorted(by.items())},
                                 "prior_sha256": inp.verification.sha256})
    return HandlerResult(ResultStatus.COMPLETED, res, (), 1.0)


# ---- 4. A11 / C015 (W03): opportunity with rationale and expiry ------------------------------------
class OpportunityInput(SkillModel):
    scope: ScopeRef
    as_of: str
    regulated: bool = False
    candidates: CandidateSignals
    verification: Verification
    audience: AudienceContext


# Mission 45: the twelve traffic streams an opportunity can belong to (contract K04)
Stream = Literal["evergreen", "seasonal", "monthly_trends", "weekly_trends", "breaking_trends", "predictive",
                 "adjacent_audiences", "general_mass", "underserved_questions", "community_led", "commercial_intent",
                 "original_resources"]


def traffic_stream(kind: str, observed_at: str, expires_at: str) -> tuple[Stream, str]:
    """The stream of one verified signal, from what was observed: its kind and how long it lasts. No model decides."""
    days = (parse_ts(expires_at) - parse_ts(observed_at)).total_seconds() / 86400
    if kind == "scheduled_release":
        return "predictive", "a scheduled release that is known in advance"
    if kind == "community_question":
        return "underserved_questions", "a question the audience asked"
    if kind == "news_event" or days <= 2:
        return "breaking_trends", f"{kind.replace('_', ' ')}, current for {days:.0f} day(s)"
    if days <= 10:
        return "weekly_trends", f"{kind.replace('_', ' ')}, current for {days:.0f} days"
    if days <= 45:
        return "monthly_trends", f"{kind.replace('_', ' ')}, current for {days:.0f} days"
    return "seasonal", f"{kind.replace('_', ' ')}, current for {days:.0f} days"


class Opportunity(SkillModel):
    opportunity_id: str
    signal_id: str
    dossier_id: str
    topic: str
    rationale: tuple[str, ...]
    score: float
    risk: str
    urgency: str
    expires_at: str
    synthetic: bool
    auto_publish: Literal[False] = False
    ranking_claim: None = None
    status: Literal["PROPOSED"] = "PROPOSED"
    stream: Stream | None = None  # None only on records made before Mission 45
    stream_reason: str | None = None
    source_refs: tuple[dict[str, str], ...] = ()  # every place the announcement came through
    # Mission 45 (TR01-02): what it says about itself; None only on records made before
    engine: str | None = None
    confidence: float | None = None
    score_profile: str | None = None
    decision: Decision | None = None
    gates: tuple[Gate, ...] = ()


class Opportunities(SkillModel):
    opportunities: tuple[Opportunity, ...]
    observed: tuple[Observed, ...] = ()  # seen, but a check failed: only watched
    not_scored: tuple[dict[str, str], ...]
    prior_sha256: str
    sha256: str


URGENCY_W = {"high": 1.0, "medium": 0.6, "low": 0.3}
PROFILE = "observed-demand-v1"  # the name of the weights below; other weights get another name


def gates_of(d: Dossier, c: Candidate, as_of: str, regulated: bool) -> tuple[Gate, ...]:
    """The checks of one observation. Each stands for itself; no score makes up for one that failed."""
    said, against = d.voices or len(d.supporting_sources), len(d.contradicting)
    promise = bool(RANK_CLAIM.search(d.claim) or RANK_CLAIM.search(d.topic))
    return (
        Gate(name="evidence", outcome="passed" if d.status == "VERIFIED" else "failed", why=(
            f"{said} places say so." if d.status == "VERIFIED" else f"{against} places say otherwise." if against
            else f"Only {said} place says so. {VERIFIED_MIN_SOURCES} are needed.")),
        Gate(name="current", outcome="passed" if c.expires_at > as_of else "failed",
             why="It still holds." if c.expires_at > as_of else "It ran out. Look again."),
        Gate(name="wording", outcome="failed" if promise else "passed",
             why="It promises a rank or a result that nobody can prove." if promise else "No call to trade and no promise."),
        Gate(name="rights", outcome="passed", why="Every place it came from may be used."),
        rules_gate(regulated or c.risk == "high"))


def score_opportunities(rt: StepRuntime, inp: OpportunityInput) -> HandlerResult:
    rt.use_tool("opportunity scorecard")
    rt.use_tool("expiry registry")
    cand = {c.signal_id: c for c in inp.candidates.candidates}
    opps, skipped, observed = [], [], []
    for d in inp.verification.dossiers:
        c = cand[d.signal_id]
        stream, basis = traffic_stream(c.kind, c.observed_at, c.expires_at)
        engine, gates = of_stream(stream) or "emerging", gates_of(d, c, inp.as_of, inp.regulated)
        decision = decide(gates, later=c.kind == "scheduled_release")
        if decision == "observe":
            observed.append(Observed(topic=d.topic, engine=engine, confidence=d.confidence, gates=gates, synthetic=d.synthetic))
        if d.status != "VERIFIED":
            skipped.append({"signal_id": d.signal_id, "reason": f"{d.status}: {d.next_action}"})
            continue
        if RANK_CLAIM.search(d.claim) or RANK_CLAIM.search(d.topic):
            skipped.append({"signal_id": d.signal_id, "reason": "unsupported ranking claim: not scored (never a basis "
                            "for an opportunity or a publication)"})
            continue
        if c.expires_at <= inp.as_of:
            skipped.append({"signal_id": d.signal_id, "reason": "expired: revalidate or archive"})
            continue
        seg = inp.audience.by_signal.get(d.signal_id, ())
        score = round(0.6 * d.confidence + 0.3 * URGENCY_W.get(c.urgency, 0.3) + (0.1 if seg else 0.0), 3)
        rationale = (f"verified by {len(d.supporting_sources)} authorized source(s); confidence {d.confidence}",
                     f"urgency {c.urgency}, risk {c.risk}",
                     ("aggregate audience context: " + ", ".join(seg)) if seg else
                     "no admissible audience context (not inferred)",
                     f"expires {c.expires_at}: revalidate or archive after expiry")
        places = sorted({r["source_id"] for r in d.source_refs})
        if len(d.source_refs) > 1:
            rationale += (f"the same announcement came in {len(d.source_refs)} times through {', '.join(places)}: one subject, counted once",)
        opps.append(Opportunity(engine=engine, confidence=d.confidence, score_profile=PROFILE, decision=decision, gates=gates, stream=stream, stream_reason=basis, opportunity_id=f"opp-{sha([d.dossier_id, c.expires_at])[:12]}", signal_id=d.signal_id,
                                dossier_id=d.dossier_id, topic=d.topic, rationale=rationale, score=score, risk=c.risk,
                                urgency=c.urgency, expires_at=c.expires_at, synthetic=d.synthetic, source_refs=d.source_refs))
    res = seal(Opportunities, {"opportunities": tuple(sorted(opps, key=lambda o: (-o.score, o.opportunity_id))),
                               "observed": tuple(observed), "not_scored": tuple(skipped), "prior_sha256": inp.audience.sha256})
    return HandlerResult(ResultStatus.COMPLETED, res, (), 0.9)


# ---- 5. A03 / O03 (W03): queued opportunity with SLA and dependencies ------------------------------
class QueueOppInput(SkillModel):
    scope: ScopeRef
    as_of: str
    regulated: bool
    opportunities: Opportunities
    audience: AudienceContext


class QueuedOpportunity(SkillModel):
    queue_id: str
    opportunity_id: str
    priority: Literal["RISK_REVIEW_FIRST", "HIGH", "MEDIUM", "LOW"]
    urgency_overridden_by_risk: bool
    sla_hours: int
    sla_due_at: str
    requires_human_approval: Literal[True] = True
    approval_level: Literal["sandbox_review", "L4_qualified_human"]
    dependencies: tuple[str, ...]
    expires_at: str
    dispatch: Literal["NOT_DISPATCHED"] = "NOT_DISPATCHED"


class OpportunityQueue(SkillModel):
    items: tuple[QueuedOpportunity, ...]
    statements: tuple[str, ...]
    published: Literal[False] = False
    prior_sha256: str
    sha256: str


def queue_opportunities(rt: StepRuntime, inp: QueueOppInput) -> HandlerResult:
    rt.use_tool("task queue")
    rt.use_tool("workflow state")
    now = parse_ts(inp.as_of)
    items = []
    for o in inp.opportunities.opportunities:
        risky = o.risk == "high" or inp.regulated
        sla = SLA_HOURS["low"] if risky else SLA_HOURS.get(o.urgency, SLA_HOURS["low"])
        due = (now + timedelta(hours=sla)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        if due > o.expires_at:
            due = o.expires_at
        deps = [f"verified dossier {o.dossier_id}", "independent human approval of this queue"]
        if risky:
            deps.append("risk review (L4 qualified human): risk overrides urgency")
        if o.signal_id not in inp.audience.by_signal:
            deps.append("audience context missing: not inferred")
        prio = "RISK_REVIEW_FIRST" if risky else o.urgency.upper()
        items.append(QueuedOpportunity(
            queue_id=f"oq-{sha([o.opportunity_id])[:12]}", opportunity_id=o.opportunity_id, priority=prio,  # type: ignore[arg-type]
            urgency_overridden_by_risk=risky and o.urgency != "low", sla_hours=sla, sla_due_at=due,
            approval_level="L4_qualified_human" if risky else "sandbox_review", dependencies=tuple(deps),
            expires_at=o.expires_at))
    order = {"RISK_REVIEW_FIRST": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    items.sort(key=lambda q: (order[q.priority], q.sla_due_at, q.queue_id))
    st = (f"{len(items)} opportunity(ies) queued pending an independent human; nothing dispatched or published.",
          "Risk overrides urgency: a high-risk or regulated opportunity is reviewed first, never fast-tracked.")
    res = seal(OpportunityQueue, {"items": tuple(items), "statements": st, "prior_sha256": inp.opportunities.sha256})
    return HandlerResult(ResultStatus.COMPLETED, res, (), 0.9)


def _t(name: str) -> str:
    return f"test_cb_research_skills::{name}"


W02, W03 = frozenset({"W02"}), frozenset({"W03"})
W02_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A46", "O46", W02, AuthInput, AuthorizationRecord,
                   frozenset({"IAM grant metadata", "security audit console"}), source_authorization,
                   (_t("test_w02_authorization_refuses_scraping_rank_checks_paid_and_unauthorized"),),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A05", "C005", W02, QueueInput, BackfillQueue, frozenset({"source register"}), backfill_queue,
                   (_t("test_w02_queue_groups_by_source_and_window_targets_not_hard_gate"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A45", "C045", W02, ManifestInput, RawManifests,
                   frozenset({"telemetry", "queue and resource monitoring"}), raw_manifests,
                   (_t("test_w02_manifests_bounded_retries_never_zero_and_no_secrets"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A09", "C047", W02, ValidateInput, ValidatedRecords,
                   frozenset({"source verification", "conflict registry"}), validated_records,
                   (_t("test_w02_validation_rejects_current_counters_replays_and_flags_conflicts"),),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A48", "C035", W02, EvidenceInput, EvidenceRegistry, frozenset({"versioned memory store"}),
                   evidence_registry, (_t("test_w02_evidence_isolates_telegram_and_synthetic"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A05", "C001", W02, BaselineInput, ResearchBrief, frozenset({"normalizer", "source register"}),
                   demand_baseline, (_t("test_w02_chain_and_finalize"), _t("test_w02_day1_not_held_for_missing_backfill")),
                   "1.0.0-sandbox", uses_provider=False),
)
W03_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A06", "C002", W03, SignalsInput, CandidateSignals,
                   frozenset({"authorized trend and news connectors", "event deduplication", "expiry scheduler"}),
                   candidate_signals, (_t("test_w03_candidates_entitlement_dedup_expiry_and_w04_route"),),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A09", "C047", W03, VerifyInput, Verification,
                   frozenset({"source verification", "conflict registry"}), verify_signals,
                   (_t("test_w03_verification_never_unverified_as_fact_and_conflicts_hold"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A08", "C008", W03, AudienceInput, AudienceContext,
                   frozenset({"aggregate audience analytics", "anonymizer"}), audience_context,
                   (_t("test_w03_audience_only_aggregate_consented_no_sensitive_profiling"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A11", "C015", W03, OpportunityInput, Opportunities,
                   frozenset({"opportunity scorecard", "expiry registry"}), score_opportunities,
                   (_t("test_w03_opportunities_no_auto_publish_no_ranking_claim_with_expiry"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A03", "O03", W03, QueueOppInput, OpportunityQueue, frozenset({"task queue", "workflow state"}),
                   queue_opportunities, (_t("test_w03_queue_risk_overrides_urgency"), _t("test_w03_chain_and_finalize")),
                   "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["W02_IMPLEMENTATIONS", "W03_IMPLEMENTATIONS", "authorize_source", "GATEWAY", "SENSITIVE_ATTRIBUTES"]
