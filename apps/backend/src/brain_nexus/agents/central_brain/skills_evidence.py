"""Sandbox implementations for W04 "Permitted manual data fallback".

The trigger is a missing connector, an exhausted quota, denied access, delayed or restricted data. The
sandbox has **no** analytics connector, so a human-supplied manual observation is the only honest way a
channel metric gets in. Four (role, capability) handlers in the spec's order:

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A42 Platform Compliance | C046 Source permission registry (W04 variant) | manual research instruction or block |
| 2 | A09 Data Verification | C047 Manual fallback (new) | validated manual evidence |
| 3 | A38 Analytics | C048 Metric definition registry (new) | coverage update |
| 4 | A48 Knowledge & Memory | C035 Asset naming and versioning (W04 variant) | approved source snapshot |

Rules (deterministic code, never an LLM), from the spec gates and the C046/C047/C048 build entries:

* No restriction bypass and no assumed AI ingestion: scraping is never a method; an "API export" cannot be
  filed as manual evidence; an independent source needs a human source-permission review (held).
  Collection, AI use and retention are authorized **separately**; restricted data is never AI-eligible and
  is not transformed.
* A manual observation is labelled manual with its method, collector role and the time it was read. It is
  never presented as live API data, exact full-market data, or data from an inaccessible surface.
* A missing value stays **missing** (``null``), never zero. Counts of people (followers, subscribers) are
  never summed into unique people, and no metric is declared comparable across platforms.
* Stale evidence is not accepted: it becomes a refresh ticket. Conflicting values for the same metric and
  window are both rejected and a conflict ticket is opened.
* The snapshot waits for a human; nothing is written to the brand-memory AI index by this workflow.

``PERMITTED_METHODS`` and ``METRIC_DEFINITIONS`` are sandbox planning configuration, not statements of any
platform's current features, terms or metric definitions: verify them against the platform's own
documentation and terms before any real use.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import Field

from brain_nexus.agents.central_brain.compliance import disabled_platforms
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime

ACCESS_REASONS = ("connector_missing", "quota_exhausted", "access_denied", "data_delayed", "restricted")
METHODS = ("native_ui_export", "native_ui_reading", "owner_report", "independent_source", "api_export", "scrape")
PURPOSES = ("reporting", "ai_analysis", "retention")
COLLECTOR_ROLES = ("account_owner", "brand_editor", "analyst")
FRESHNESS_DAYS = 7  # sandbox rule: a manual reading older than this is stale (refresh ticket)
RETENTION_DAYS = 90  # sandbox retention when retention is an authorized purpose (0 otherwise)
MAX_WINDOW_DAYS = 92
PERMITTED_METHODS: dict[str, dict[str, str]] = {  # sandbox method registry (verify against platform terms)
    "whatsapp": {"native_ui_reading": "read from the platform's own insights screen by an authorized person",
                 "owner_report": "reported in writing by the account owner from the platform's own screens"},
    "youtube": {"native_ui_export": "exported from the platform's own analytics screen by an authorized person",
                "native_ui_reading": "read from the platform's own analytics screen by an authorized person",
                "owner_report": "reported in writing by the channel owner from the platform's own screens"},
}
# Sandbox metric definition registry (C048). aggregation: sum (additive over windows), latest (a level;
# never summed), ratio (recomputed from parts; never averaged). people=True: counts people, so it is never
# summed across channels as unique people.
_D = dict[str, Any]
METRIC_DEFINITIONS: dict[str, tuple[_D, ...]] = {
    "whatsapp": (
        {"key": "followers", "label": "Followers", "unit": "count", "aggregation": "latest", "people": True},
        {"key": "posts_published", "label": "Posts published", "unit": "count", "aggregation": "sum"},
        {"key": "views", "label": "Post views", "unit": "count", "aggregation": "sum"},
        {"key": "reactions", "label": "Reactions", "unit": "count", "aggregation": "sum"},
    ),
    "youtube": (
        {"key": "subscribers", "label": "Subscribers", "unit": "count", "aggregation": "latest", "people": True},
        {"key": "views", "label": "Views", "unit": "count", "aggregation": "sum"},
        {"key": "watch_time_hours", "label": "Watch time", "unit": "hours", "aggregation": "sum"},
        {"key": "impressions", "label": "Impressions", "unit": "count", "aggregation": "sum"},
        {"key": "impression_ctr", "label": "Impression click-through rate", "unit": "ratio_0_1",
         "aggregation": "ratio", "denominator": "impressions"},
    ),
}
W04_GATES = ("Restrictions are respected, and nobody presumes that AI may read the data.",
             "What a person noted is not presented as live or complete market data.",
             "A gap is shown as a gap, never as zero; restricted data stays as it is.",
             "Restricted raw data does not enter the AI index.")


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def definitions(platform: str) -> dict[str, _D]:
    return {d["key"]: {"people": False, "denominator": None, **d} for d in METRIC_DEFINITIONS.get(platform, ())}


# ---- shared request shapes ---------------------------------------------------------------------------
class Observation(SkillModel):
    obs_id: str
    metric: str
    value: float | None  # None: not shown / not read -> stays missing, never zero
    window_start: str
    window_end: str
    observed_at: str  # when the person read or exported it (UTC, ISO 8601)
    note: str = ""


# ---- 1. A42 / C046 (W04 variant) source permission -> manual research instruction or block -----------
class PermissionInput(SkillModel):
    platform: str
    channel_id: str
    channel_state: dict[str, Any]
    access_reason: Literal["connector_missing", "quota_exhausted", "access_denied", "data_delayed", "restricted"]
    method: Literal["native_ui_export", "native_ui_reading", "owner_report", "independent_source", "api_export",
                    "scrape"]
    collector_role: Literal["account_owner", "brand_editor", "analyst"]
    purposes: tuple[Literal["reporting", "ai_analysis", "retention"], ...] = Field(min_length=1)
    restricted: bool
    ai_permission: Literal["unknown", "allowed", "refused"] = "unknown"  # what a person recorded about AI and this source
    requested_metrics: tuple[str, ...] = Field(min_length=1)
    window_start: str
    window_end: str
    policy_rules: tuple[dict[str, Any], ...] = ()
    policy_version: int | None = None
    as_of: str


class PermissionOutput(SkillModel):
    permission_id: str
    decision: Literal["ALLOW", "BLOCK", "HOLD"]
    reasons: tuple[str, ...]
    platform: str
    channel_id: str
    method: str
    method_description: str | None
    access_reason: str
    collector_role: str
    allowed_purposes: tuple[str, ...]
    denied_purposes: tuple[dict[str, str], ...]
    fields: tuple[str, ...]
    denied_fields: tuple[dict[str, str], ...]
    transformation: Literal["aggregate_by_definition", "none"]
    restricted: bool
    ai_use_permitted: bool
    retention_days: int
    expires_at: str | None
    instruction: str | None
    gates: tuple[str, ...]
    policy_version: int | None
    permission_sha256: str


def source_permission(rt: StepRuntime, inp: PermissionInput) -> HandlerResult:
    """Default deny on uncertainty: a method is allowed only if the sandbox registry permits it for the
    platform; scraping and API claims are blocked; an independent source is held for a human."""
    rt.use_tool("rule registry")
    rt.use_tool("access checks")
    rt.use_tool("policy receipts")
    reasons: list[str] = []
    decision: Literal["ALLOW", "BLOCK", "HOLD"] = "ALLOW"
    allowed_methods = PERMITTED_METHODS.get(inp.platform, {})
    if inp.platform in disabled_platforms(list(inp.policy_rules)):
        decision = "BLOCK"
        reasons.append(f"{inp.platform} is disabled by brand policy v{inp.policy_version}: no collection")
    if not inp.channel_state.get("planning_scope"):
        decision = "BLOCK"
        reasons.append("channel is outside the authorized planning scope")
    if inp.method == "scrape":
        decision = "BLOCK"
        reasons.append("scraping is not a permitted method (no restriction bypass)")
    elif inp.method == "api_export":
        decision = "BLOCK"
        reasons.append("an API export cannot be filed as manual evidence; it needs an authorized connector "
                       "(none exists in the sandbox)")
    elif inp.method == "independent_source":
        if decision == "ALLOW":
            decision = "HOLD"
        reasons.append("no permitted independent source is registered: a human must review the source's "
                       "permission, purpose and retention first")
    elif inp.method not in allowed_methods:
        decision = "BLOCK"
        reasons.append(f"method {inp.method!r} is not permitted for {inp.platform} in the method registry")
    try:
        start, end = date.fromisoformat(inp.window_start), date.fromisoformat(inp.window_end)
        bad_window = end < start or (end - start).days > MAX_WINDOW_DAYS
    except ValueError:
        bad_window = True
    if bad_window:
        decision = "BLOCK"
        reasons.append(f"the reporting window must be a valid date range of at most {MAX_WINDOW_DAYS} days")
    defs = definitions(inp.platform)
    fields = tuple(m for m in dict.fromkeys(inp.requested_metrics) if m in defs)
    denied_fields = tuple({"field": m, "reason": "not in the metric definition registry (no invented metrics)"}
                          for m in dict.fromkeys(inp.requested_metrics) if m not in defs)
    if not fields and decision == "ALLOW":
        decision = "BLOCK"
        reasons.append("none of the requested metrics is defined for this platform")
    allowed_p: list[str] = []
    denied_p: list[dict[str, str]] = []
    for pur in dict.fromkeys(inp.purposes):
        if pur == "ai_analysis" and (inp.restricted or inp.access_reason == "restricted"):
            denied_p.append({"purpose": pur, "reason": "restricted data is never AI-eligible"})
        elif pur == "ai_analysis" and inp.ai_permission != "allowed":
            denied_p.append({"purpose": pur, "reason": "the source does not allow AI use" if inp.ai_permission == "refused" else
                             "nobody recorded whether AI may use this source, so it may not"})
        else:
            allowed_p.append(pur)
    if "reporting" not in allowed_p and decision == "ALLOW":
        decision = "HOLD"
        reasons.append("collection without an authorized reporting purpose needs a human decision")
    restricted = inp.restricted or inp.access_reason == "restricted"
    retention = RETENTION_DAYS if "retention" in allowed_p else 0
    expires = (_ts(inp.as_of) + timedelta(days=retention)).isoformat().replace("+00:00", "Z") if retention else None
    method_desc = allowed_methods.get(inp.method)
    instruction = None
    if decision == "ALLOW":
        labels = ", ".join(defs[f]["label"] for f in fields)
        instruction = (
            f"Manual collection for channel {inp.channel_id} ({inp.platform}), window {inp.window_start} to "
            f"{inp.window_end}: {labels}. Method: {method_desc}. Record each value with the time it was read; "
            "leave a value empty when the screen does not show it (never enter 0 for missing). Use only screens "
            "the collector is entitled to; do not copy raw exports into notes"
            + ("; this data is restricted: it is not used for AI analysis and is not transformed." if restricted
               else "."))
    body = {"platform": inp.platform, "channel_id": inp.channel_id, "method": inp.method, "decision": decision,
            "fields": fields, "purposes": allowed_p, "restricted": restricted, "window": [inp.window_start,
                                                                                          inp.window_end],
            "retention_days": retention, "policy_version": inp.policy_version}
    sha = _sha(body)
    out = PermissionOutput(
        permission_id=f"perm-{sha[:16]}", decision=decision, reasons=tuple(reasons), platform=inp.platform,
        channel_id=inp.channel_id, method=inp.method, method_description=method_desc,
        access_reason=inp.access_reason, collector_role=inp.collector_role, allowed_purposes=tuple(allowed_p),
        denied_purposes=tuple(denied_p), fields=fields, denied_fields=denied_fields,
        transformation="none" if restricted else "aggregate_by_definition", restricted=restricted,
        ai_use_permitted="ai_analysis" in allowed_p, retention_days=retention, expires_at=expires,
        instruction=instruction, gates=W04_GATES, policy_version=inp.policy_version, permission_sha256=sha)
    if decision == "BLOCK":
        return HandlerResult(ResultStatus.HELD, out, ("manual collection blocked: " + "; ".join(reasons),), 0.0)
    if decision == "HOLD":
        return HandlerResult(ResultStatus.HELD, out, ("manual collection held for a human: " + "; ".join(reasons),),
                             0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.9)


# ---- 2. A09 / C047 Manual fallback -> validated manual evidence ------------------------------------
class EvidenceInput(SkillModel):
    permission: PermissionOutput
    observations: tuple[Observation, ...] = Field(min_length=1, max_length=50)
    source_description: str
    window_start: str
    window_end: str
    as_of: str


class CheckedObservation(SkillModel):
    obs_id: str
    metric: str
    value: float | None
    window_start: str
    window_end: str
    observed_at: str
    status: Literal["ACCEPTED", "MISSING", "STALE", "REJECTED", "CONFLICT"]
    reasons: tuple[str, ...]
    provenance: dict[str, Any]


class EvidenceOutput(SkillModel):
    observations: tuple[CheckedObservation, ...]
    counts: dict[str, int]
    refresh_tickets: tuple[dict[str, Any], ...]
    conflict_tickets: tuple[dict[str, Any], ...]
    checks: dict[str, bool]
    label: str
    permission_sha256: str
    evidence_sha256: str


def manual_fallback(rt: StepRuntime, inp: EvidenceInput) -> HandlerResult:
    """Validate every observation against the permission record and the definitions; label it manual."""
    rt.use_tool("source verification")
    rt.use_tool("conflict registry")
    perm = inp.permission
    if perm.decision != "ALLOW":
        raise PermissionError("manual evidence needs an ALLOW permission record from step 1")
    defs = definitions(perm.platform)
    now = _ts(inp.as_of)
    w_start, w_end = date.fromisoformat(inp.window_start), date.fromisoformat(inp.window_end)
    provenance = {"source_kind": "MANUAL", "method": perm.method, "method_description": perm.method_description,
                  "collector_role": perm.collector_role, "access_reason": perm.access_reason,
                  "source_description": inp.source_description[:300], "permission_id": perm.permission_id,
                  "live_api": False, "full_market": False}
    seen: dict[tuple[str, str, str], list[int]] = {}
    rows: list[dict[str, Any]] = []
    for o in inp.observations:
        reasons: list[str] = []
        status = "ACCEPTED"
        d = defs.get(o.metric)
        try:
            ws, we, at = date.fromisoformat(o.window_start), date.fromisoformat(o.window_end), _ts(o.observed_at)
        except ValueError:
            ws = we = None  # type: ignore[assignment]
            at = None  # type: ignore[assignment]
            status = "REJECTED"
            reasons.append("window dates or the observation time are not valid ISO 8601")
        if o.metric not in perm.fields:
            status = "REJECTED"
            reasons.append("metric is not an authorized field of the permission record")
        if status == "ACCEPTED" and ws is not None and we is not None and at is not None:
            if we < ws or ws < w_start or we > w_end:
                status = "REJECTED"
                reasons.append("observation window lies outside the permitted reporting window")
            elif at > now:
                status = "REJECTED"
                reasons.append("observation time is in the future")
            elif at.date() <= we:  # the window includes its whole last day (UTC)
                status = "REJECTED"
                reasons.append("read before the window ended: a partial window cannot be filed as complete")
        if status == "ACCEPTED" and o.value is not None and d is not None:
            if d["unit"] == "count" and o.value != int(o.value):
                status = "REJECTED"
                reasons.append("a count must be a whole number")
            if d["unit"] == "ratio_0_1" and o.value > 1:
                status = "REJECTED"
                reasons.append("a ratio is entered as a fraction between 0 and 1")
        if status == "ACCEPTED" and at is not None and (now - at).days > FRESHNESS_DAYS:
            status = "STALE"
            reasons.append(f"read more than {FRESHNESS_DAYS} days ago: refresh before use")
        if status == "ACCEPTED" and o.value is None:
            status = "MISSING"
            reasons.append("not shown or not read: kept as missing, never zero")
        rows.append({"obs": o, "status": status, "reasons": reasons})
        if status in ("ACCEPTED",):
            seen.setdefault((o.metric, o.window_start, o.window_end), []).append(len(rows) - 1)
    conflicts: list[dict[str, Any]] = []
    for (metric, ws_, we_), idx in seen.items():
        values = {rows[i]["obs"].value for i in idx}
        if len(values) > 1:
            for i in idx:
                rows[i]["status"] = "CONFLICT"
                rows[i]["reasons"].append("another observation gives a different value for the same metric and window")
            conflicts.append({"ticket": f"conflict-{_sha([metric, ws_, we_, sorted(values)])[:12]}", "metric": metric,
                              "window": [ws_, we_], "obs_ids": [rows[i]["obs"].obs_id for i in idx],
                              "action": "a human confirms the correct reading; both stay rejected until then"})
        elif len(idx) > 1:  # the same value twice: keep the first, mark the rest as duplicates
            for i in idx[1:]:
                rows[i]["status"] = "REJECTED"
                rows[i]["reasons"].append("duplicate of an earlier observation")
    checked = tuple(CheckedObservation(
        obs_id=r["obs"].obs_id, metric=r["obs"].metric, value=r["obs"].value, window_start=r["obs"].window_start,
        window_end=r["obs"].window_end, observed_at=r["obs"].observed_at, status=r["status"],
        reasons=tuple(r["reasons"]), provenance={**provenance, "observed_at": r["obs"].observed_at})
        for r in rows)
    refresh = tuple({"ticket": f"refresh-{_sha([c.obs_id, c.observed_at])[:12]}", "obs_id": c.obs_id,
                     "metric": c.metric, "window": [c.window_start, c.window_end], "observed_at": c.observed_at,
                     "action": "re-read the value from the permitted source and file it again"}
                    for c in checked if c.status == "STALE")
    counts = {s: sum(1 for c in checked if c.status == s) for s in ("ACCEPTED", "MISSING", "STALE", "REJECTED",
                                                                    "CONFLICT")}
    checks = {"labelled_manual": all(c.provenance["source_kind"] == "MANUAL" for c in checked),
              "no_live_api_claim": all(c.provenance["live_api"] is False for c in checked),
              "no_full_market_claim": all(c.provenance["full_market"] is False for c in checked),
              "missing_kept_null": all(c.value is None for c in checked if c.status == "MISSING"),
              "any_usable": counts["ACCEPTED"] + counts["MISSING"] > 0}
    body = {"permission": perm.permission_sha256, "obs": [c.model_dump(mode="json") for c in checked]}
    out = EvidenceOutput(observations=checked, counts=counts, refresh_tickets=refresh,
                         conflict_tickets=tuple(conflicts), checks=checks,
                         label="Manual observation: not live API data, not full-market data",
                         permission_sha256=perm.permission_sha256, evidence_sha256=_sha(body))
    if not checks["any_usable"]:
        return HandlerResult(ResultStatus.HELD, out, (
            "no observation passed validation: nothing to snapshot (see refresh and conflict tickets)",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.85)


# ---- 3. A38 / C048 Metric definition registry -> coverage update ----------------------------------
class CoverageInput(SkillModel):
    permission: PermissionOutput
    evidence: EvidenceOutput
    window_start: str
    window_end: str


class CoverageRow(SkillModel):
    metric: str
    definition: dict[str, Any]
    status: Literal["COVERED_MANUAL", "MISSING", "NOT_REQUESTED"]
    value: float | None
    obs_ids: tuple[str, ...]
    reason: str


class CoverageOutput(SkillModel):
    platform: str
    window: tuple[str, str]
    rows: tuple[CoverageRow, ...]
    coverage_ratio: float
    comparability: str
    refresh_due: str | None
    checks: dict[str, bool]
    evidence_sha256: str
    coverage_sha256: str


def coverage_update(rt: StepRuntime, inp: CoverageInput) -> HandlerResult:
    """One row per defined metric. Only an accepted observation of the whole window covers a metric;
    anything else is MISSING with ``value: null``. Ratios are never averaged; levels never summed."""
    rt.use_tool("schema validation")
    perm, ev = inp.permission, inp.evidence
    if ev.permission_sha256 != perm.permission_sha256:
        raise ValueError("evidence does not belong to this permission record")
    defs = definitions(perm.platform)
    rows: list[CoverageRow] = []
    for key, d in defs.items():
        public = {k: d[k] for k in ("label", "unit", "aggregation", "people", "denominator")}
        public["source"] = "manual observation (W04); sandbox definition, verify against native definitions"
        if key not in perm.fields:
            rows.append(CoverageRow(metric=key, definition=public, status="NOT_REQUESTED", value=None, obs_ids=(),
                                    reason="not requested in this manual collection"))
            continue
        whole = [o for o in ev.observations if o.metric == key and o.status == "ACCEPTED"
                 and o.window_start == inp.window_start and o.window_end == inp.window_end]
        if whole:
            rows.append(CoverageRow(metric=key, definition=public, status="COVERED_MANUAL", value=whole[0].value,
                                    obs_ids=(whole[0].obs_id,), reason="accepted manual observation of the whole window"))
            continue
        others = [o for o in ev.observations if o.metric == key]
        why = ("no accepted observation of the whole window"
               + (f" ({', '.join(sorted({o.status.lower() for o in others}))} observations exist)" if others else "")
               + ": missing, not zero")
        if d["aggregation"] in ("latest", "ratio") and any(o.status == "ACCEPTED" for o in others):
            why += f"; a {d['aggregation']} metric is never summed or averaged from sub-windows"
        rows.append(CoverageRow(metric=key, definition=public, status="MISSING", value=None,
                                obs_ids=tuple(o.obs_id for o in others), reason=why))
    requested = [r for r in rows if r.status != "NOT_REQUESTED"]
    covered = [r for r in requested if r.status == "COVERED_MANUAL"]
    ratio = round(len(covered) / len(requested), 3) if requested else 0.0
    reads = [o.observed_at for o in ev.observations if o.status == "ACCEPTED"]
    due = ((min(_ts(x) for x in reads) + timedelta(days=FRESHNESS_DAYS)).isoformat().replace("+00:00", "Z")
           if reads else None)
    checks = {"missing_not_zero": all(r.value is None for r in rows if r.status != "COVERED_MANUAL"),
              # registry guard: a count of people is a level, never summed into unique people
              "no_people_sum": all(not (r.definition["people"] and r.definition["aggregation"] == "sum") for r in rows),
              "restricted_untransformed": (not perm.restricted) or perm.transformation == "none"}
    body = {"evidence": ev.evidence_sha256, "rows": [r.model_dump(mode="json") for r in rows]}
    out = CoverageOutput(platform=perm.platform, window=(inp.window_start, inp.window_end), rows=tuple(rows),
                         coverage_ratio=ratio,
                         comparability=f"{perm.platform} native definitions only: not comparable with other platforms",
                         refresh_due=due, checks=checks, evidence_sha256=ev.evidence_sha256, coverage_sha256=_sha(body))
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"coverage checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.85)


# ---- 4. A48 / C035 (W04 variant) approved source snapshot ------------------------------------------
class SnapshotInput(SkillModel):
    permission: PermissionOutput
    evidence: EvidenceOutput
    coverage: CoverageOutput
    brand_id: str
    channel_id: str


class SnapshotOutput(SkillModel):
    snapshot_id: str
    version_name: str
    channel_id: str
    window: tuple[str, str]
    entries: tuple[dict[str, Any], ...]
    ai_index: dict[str, Any]
    retention: dict[str, Any]
    checks: dict[str, bool]
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL"]
    hashes: dict[str, str]
    snapshot_sha256: str


def source_snapshot(rt: StepRuntime, inp: SnapshotInput) -> HandlerResult:
    """A versioned snapshot of what was accepted (and what stays missing), with provenance, for a human.
    Restricted data and data without an authorized AI purpose are excluded from the AI index."""
    rt.use_tool("versioned memory store")
    perm, ev, cov = inp.permission, inp.evidence, inp.coverage
    if cov.evidence_sha256 != ev.evidence_sha256 or ev.permission_sha256 != perm.permission_sha256:
        raise ValueError("snapshot inputs do not form one hash chain")
    by_id = {o.obs_id: o for o in ev.observations}
    entries = tuple({"metric": r.metric, "status": r.status, "value": r.value,
                     "provenance": by_id[r.obs_ids[0]].provenance if r.status == "COVERED_MANUAL" else None,
                     "reason": r.reason} for r in cov.rows if r.status != "NOT_REQUESTED")
    eligible = perm.ai_use_permitted and not perm.restricted
    ai_index = {"eligible": eligible, "written": False,
                "reason": ("authorized for AI analysis; nothing is indexed until a human approves the snapshot"
                           if eligible else "excluded from the AI index: "
                           + ("restricted data" if perm.restricted else "AI analysis is not an authorized purpose"))}
    hashes = {"permission": perm.permission_sha256, "evidence": ev.evidence_sha256, "coverage": cov.coverage_sha256}
    sha = _sha({"hashes": hashes, "entries": entries, "ai_index": ai_index})
    checks = {"restricted_excluded_from_ai_index": (not perm.restricted) or not ai_index["eligible"],
              "missing_not_zero": all(e["value"] is None for e in entries if e["status"] != "COVERED_MANUAL"),
              "labelled_manual": all(e["provenance"] is None or e["provenance"]["source_kind"] == "MANUAL"
                                     for e in entries),
              "hash_chain_ok": True}
    out = SnapshotOutput(
        snapshot_id=f"snap-{sha[:16]}", version_name=f"manual-evidence/{inp.channel_id}/{cov.window[0]}_{cov.window[1]}",
        channel_id=inp.channel_id, window=cov.window, entries=entries, ai_index=ai_index,
        retention={"days": perm.retention_days, "expires_at": perm.expires_at,
                   "note": "kept only for the authorized retention; expiry is recorded, not yet enforced by a job"},
        checks=checks, decision="HOLD_FOR_HUMAN_APPROVAL", hashes=hashes, snapshot_sha256=sha)
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"snapshot checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (), 0.85)


def _t(name: str) -> str:
    return f"test_cb_evidence_skills::{name}"


W04 = frozenset({"W04"})
EVIDENCE_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A42", "C046", W04, PermissionInput, PermissionOutput,
                   frozenset({"rule registry", "access checks", "policy receipts"}), source_permission,
                   (_t("test_permission_allows_registered_method_and_writes_instruction"),
                    _t("test_permission_blocks_scrape_api_policy_and_holds_independent_source"),
                    _t("test_permission_separates_purposes_for_restricted_data")), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A09", "C047", W04, EvidenceInput, EvidenceOutput,
                   frozenset({"source verification", "conflict registry"}), manual_fallback,
                   (_t("test_manual_fallback_labels_and_keeps_missing_null"),
                    _t("test_manual_fallback_stale_conflict_and_invalid_rows"),
                    _t("test_manual_fallback_refuses_without_allow")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A38", "C048", W04, CoverageInput, CoverageOutput, frozenset({"schema validation"}),
                   coverage_update,
                   (_t("test_coverage_missing_not_zero_and_no_sub_window_sums"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A48", "C035", W04, SnapshotInput, SnapshotOutput, frozenset({"versioned memory store"}),
                   source_snapshot,
                   (_t("test_snapshot_excludes_restricted_from_ai_index_and_holds"),), "1.0.0-sandbox",
                   uses_provider=False),
)

__all__ = ["EVIDENCE_IMPLEMENTATIONS", "METRIC_DEFINITIONS", "PERMITTED_METHODS", "definitions", "FRESHNESS_DAYS",
           "W04_GATES", "ACCESS_REASONS", "METHODS", "PURPOSES", "COLLECTOR_ROLES"]
