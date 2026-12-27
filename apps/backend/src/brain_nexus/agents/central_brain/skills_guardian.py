"""Sandbox implementations for W27 "NEXUS Guardian & Business Continuity" and W28 "Digital Asset & Provider
Lifecycle" (Batch 5 lane E).

Deterministic code only. Every observation is caller data (manual or explicitly synthetic) or a read-only local
fact (the independent watchdog's state file, the backup directory's checksums, the client's credits or, for a client without any,
the brand's test credits of W30).
Nothing is probed over a network, retried, restored, recharged, switched, acknowledged or reset by these steps:
they produce evidence records and proposals for an independent named human. Unknown stays UNKNOWN, never green.
Thresholds come from ``config.provisional_defaults`` (PROVISIONAL).

W27 (P0):

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A47 Reliability & Recovery | V4C01 Provider error classification | Provider error classification evidence record |
| 2 | A45 Systems Operations | V4C02 Credit runway and billing health | Credit runway and billing health evidence record |
| 3 | A47 Reliability & Recovery | V4C03 Independent watchdog and incident fanout | Independent watchdog and incident fanout evidence record |
| 4 | A03 Orchestration | V4C04 Provider failover and safe recovery | Provider failover and safe recovery evidence record |
| 5 | A47 Reliability & Recovery | V4C05 Backup, disaster recovery and security incidents | Backup, disaster recovery and security incidents evidence record |

W28 (P0):

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A45 Systems Operations | V4C06 Digital asset and renewal inventory | Digital asset and renewal inventory evidence record |
| 2 | A45 Systems Operations | V4C07 TLS, DNS and endpoint availability | TLS, DNS and endpoint availability evidence record |
| 3 | A46 Security & Access | V4C08 Credential, permission and subscription lifecycle | Credential, permission and subscription lifecycle evidence record |
| 4 | A63 Workload Intelligence | V4C09 Capacity and silent failures | Capacity and silent failures evidence record |

The provider error vocabulary is ``connectors.provider_types`` (``ErrorKind``, ``ChargeStatus``,
``ProviderError.retryable``): an uncertain charge is never retryable, whatever the kind.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any, Literal

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_analytics import ScopeRef, parse_ts, seal
from brain_nexus.config import provisional_defaults as pd
from brain_nexus.connectors.provider_types import ChargeStatus, ErrorKind, ProviderError
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.redaction import secret_kinds

OUTAGE_KINDS = frozenset({ErrorKind.SERVER_ERROR, ErrorKind.CONNECT_TIMEOUT, ErrorKind.READ_TIMEOUT,
                          ErrorKind.CIRCUIT_OPEN})
RESTRICTION_KINDS = {ErrorKind.QUOTA_EXHAUSTED: "QUOTA_EXHAUSTED", ErrorKind.AUTHENTICATION: "ACCOUNT_RESTRICTED",
                     ErrorKind.NOT_AUTHORIZED: "ACCOUNT_RESTRICTED", ErrorKind.PROVIDER_DISABLED: "ACCOUNT_RESTRICTED"}
SECRET_REF = re.compile(r"^(vault:[A-Za-z0-9_./:-]{3,190}|env:[A-Z][A-Z0-9_]{1,63})$")
GREEN: Literal["GREEN"] = "GREEN"


def _age_h(as_of: str, ts: str | None) -> float | None:
    return None if ts is None else (parse_ts(as_of) - parse_ts(ts)).total_seconds() / 3600


def _plus_s(ts: str, seconds: float) -> str:
    return format_utc(parse_ts(ts) + timedelta(seconds=seconds))


# ==== W27 ===========================================================================================
# ---- 1. A47 / V4C01: provider error classification ------------------------------------------------
class ProviderEvent(SkillModel):
    event_id: str
    provider_id: str
    lane_id: str | None = None
    kind: str
    charge: str = "NONE"
    http_status: int | None = None
    retry_after_s: float | None = None
    idempotency_key: str
    observed_at: str
    synthetic: bool = False


class ClassifyInput(SkillModel):
    scope: ScopeRef
    as_of: str
    events: tuple[ProviderEvent, ...]


class ErrorRow(SkillModel):
    event_id: str
    provider_id: str
    lane_id: str | None
    kind: str
    charge: str
    decision: Literal["RETRY_AFTER", "RETRY_BACKOFF", "NO_RETRY", "RECONCILE_NO_RETRY", "DUPLICATE_SUPPRESSED"]
    retryable: bool
    retry_not_before: str | None
    reason: str
    synthetic: bool


class ProviderState(SkillModel):
    provider_id: str
    state: Literal["OUTAGE", "QUOTA_EXHAUSTED", "ACCOUNT_RESTRICTED", "RATE_LIMITED", "DEGRADED", "NO_EVENTS"]
    events: int
    uncertain_charges: int


class ErrorEvidence(SkillModel):
    rows: tuple[ErrorRow, ...]
    providers: tuple[ProviderState, ...]
    uncertain_keys: tuple[str, ...]
    retries_executed: Literal[0] = 0
    rules: tuple[str, ...]
    prior_sha256: None = None
    sha256: str


def classify_event(e: ProviderEvent, seen: dict[str, str]) -> ErrorRow:
    kind, charge = ErrorKind(e.kind), ChargeStatus(e.charge)
    err = ProviderError(kind, "observed", charge=charge, retry_after_s=e.retry_after_s, http_status=e.http_status)

    def row(decision: str, reason: str, not_before: str | None = None) -> ErrorRow:
        return ErrorRow(event_id=e.event_id, provider_id=e.provider_id, lane_id=e.lane_id, kind=e.kind,
                        charge=e.charge, decision=decision, retryable=decision.startswith("RETRY"),  # type: ignore[arg-type]
                        retry_not_before=not_before, reason=reason, synthetic=e.synthetic)

    prior = seen.get(e.idempotency_key)
    if prior is not None:
        return row("DUPLICATE_SUPPRESSED", f"same logical request (idempotency key) already {prior}: an ambiguous "
                   "acceptance is never duplicated; the earlier outcome is reconciled instead")
    if kind is ErrorKind.READ_TIMEOUT or charge is not ChargeStatus.NONE:
        return row("RECONCILE_NO_RETRY", f"charge {charge.value if charge is not ChargeStatus.NONE else 'UNCERTAIN'}"
                   f" after {kind.value}: reconcile usage; never blind-retry an uncertain billable operation")
    if kind is ErrorKind.QUOTA_EXHAUSTED:
        return row("NO_RETRY", "429 quota/billing exhausted: cannot retry; owner action required (no recharge)")
    if err.retryable and kind is ErrorKind.RATE_LIMITED and e.retry_after_s is not None:
        return row("RETRY_AFTER", f"rate limited: honour Retry-After {e.retry_after_s:g}s (bounded retry, proposal)",
                   _plus_s(e.observed_at, e.retry_after_s))
    if err.retryable:
        return row("RETRY_BACKOFF", f"{kind.value}: retryable with bounded exponential backoff and jitter "
                   "(no charge; proposal, nothing retried here)")
    return row("NO_RETRY", f"{kind.value}: not retryable (retrying cannot change the outcome)")


def provider_error_classification(rt: StepRuntime, inp: ClassifyInput) -> HandlerResult:
    rt.use_tool("retry")
    rt.use_tool("dead-letter")
    seen: dict[str, str] = {}
    rows: list[ErrorRow] = []
    for e in sorted(inp.events, key=lambda x: (x.observed_at, x.event_id)):
        r = classify_event(e, seen)
        rows.append(r)
        if r.decision != "DUPLICATE_SUPPRESSED":
            seen[e.idempotency_key] = r.decision
    provs: list[ProviderState] = []
    for pid in sorted({r.provider_id for r in rows}):
        mine = [r for r in rows if r.provider_id == pid and r.decision != "DUPLICATE_SUPPRESSED"]
        kinds = [ErrorKind(r.kind) for r in mine]
        restricted = [RESTRICTION_KINDS[k] for k in kinds if k in RESTRICTION_KINDS]
        state = ("QUOTA_EXHAUSTED" if "QUOTA_EXHAUSTED" in restricted else "ACCOUNT_RESTRICTED" if restricted
                 else "OUTAGE" if sum(1 for k in kinds if k in OUTAGE_KINDS) >= pd.PROVIDER_OUTAGE_EVENTS
                 else "RATE_LIMITED" if ErrorKind.RATE_LIMITED in kinds else "DEGRADED" if kinds else "NO_EVENTS")
        provs.append(ProviderState(provider_id=pid, state=state, events=len(mine),  # type: ignore[arg-type]
                                   uncertain_charges=sum(1 for r in mine if r.decision == "RECONCILE_NO_RETRY")))
    out = seal(ErrorEvidence, {
        "rows": tuple(rows), "providers": tuple(provs),
        "uncertain_keys": tuple(sorted({e.idempotency_key for e, r in zip(
            sorted(inp.events, key=lambda x: (x.observed_at, x.event_id)), rows) if r.decision == "RECONCILE_NO_RETRY"})),
        "rules": ("429 quota cannot retry", "rate limit honours Retry-After",
                  "ambiguous acceptance never duplicates (one idempotency key, one outcome)")})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 2. A45 / V4C02: credit runway and billing health ---------------------------------------------
class BillingObs(SkillModel):
    provider_id: str
    balance_microcredits: int | None = None
    observed_at: str | None = None
    burn_microcredits_per_day: int | None = None
    payment_status: str = "unknown"
    recharge_requested: bool = False
    source: str


class ClientCredits(SkillModel):
    """The client's own credits (``credit_client.health``). No amount: a person of one brand reads this too."""

    status: Literal["GREEN", "LOW", "NO_CREDITS", "STOPPED", "UNBALANCED"]
    why: str
    days_left: float | None = None
    more_at: str | None = None


class BillingInput(SkillModel):
    scope: ScopeRef
    as_of: str
    billing: tuple[BillingObs, ...]
    wallet: dict[str, Any] | None = None
    client_credits: ClientCredits | None = None
    errors: ErrorEvidence


class BillingRow(SkillModel):
    provider_id: str
    status: Literal["GREEN", "UNKNOWN", "STALE", "LOW_RUNWAY", "RUNWAY_UNKNOWN", "PAYMENT_FAILED", "QUOTA_EXHAUSTED"]
    balance_microcredits: int | None
    runway_days: float | None
    payment: Literal["OK", "FAILED_ISOLATED", "UNKNOWN"]
    recharge: Literal["NOT_REQUESTED", "REFUSED_UNAUTHORIZED"]
    alerts: tuple[str, ...]
    source: str


class BillingEvidence(SkillModel):
    rows: tuple[BillingRow, ...]
    isolated_providers: tuple[str, ...]
    alerts: int
    all_green: bool
    synthetic_wallet: dict[str, Any] | None
    client_credits: ClientCredits | None = None
    recharges_executed: Literal[0] = 0
    prior_sha256: str
    sha256: str


def billing_health(rt: StepRuntime, inp: BillingInput) -> HandlerResult:
    rt.use_tool("telemetry")
    quota = {p.provider_id for p in inp.errors.providers if p.state == "QUOTA_EXHAUSTED"}
    rows: list[BillingRow] = []
    for b in sorted(inp.billing, key=lambda x: x.provider_id):
        alerts: list[str] = []
        age = _age_h(inp.as_of, b.observed_at)
        runway = (round(b.balance_microcredits / b.burn_microcredits_per_day, 2)
                  if b.balance_microcredits is not None and b.burn_microcredits_per_day else None)
        if b.balance_microcredits is None or b.observed_at is None:
            status = "UNKNOWN"
            alerts.append("balance unknown: not green")
        elif age is not None and age > pd.BILLING_BALANCE_MAX_AGE_HOURS:
            status = "STALE"
            alerts.append(f"balance observed {age:.0f} h ago (> {pd.BILLING_BALANCE_MAX_AGE_HOURS} h): stale, not green")
        elif runway is None:
            status = "RUNWAY_UNKNOWN"
            alerts.append("burn rate unknown: runway unknown, not green")
        elif runway < pd.LOW_RUNWAY_DAYS:
            status = "LOW_RUNWAY"
            alerts.append(f"runway {runway} d below {pd.LOW_RUNWAY_DAYS} d: low runway alert to the billing owner")
        else:
            status = GREEN
        payment = {"ok": "OK", "failed": "FAILED_ISOLATED"}.get(b.payment_status, "UNKNOWN")
        if payment == "FAILED_ISOLATED":
            status = "PAYMENT_FAILED"
            alerts.append("payment failed: isolated to this provider's lanes; other providers unaffected")
        elif payment == "UNKNOWN" and status == GREEN:
            status = "UNKNOWN"
            alerts.append("payment status unknown: not green")
        if b.provider_id in quota:
            status = "QUOTA_EXHAUSTED"
            alerts.append("provider reported quota exhausted (W27 s1): no retry, no recharge")
        recharge = "REFUSED_UNAUTHORIZED" if b.recharge_requested else "NOT_REQUESTED"
        if b.recharge_requested:
            alerts.append("recharge requested: refused (no payment authority; paid usage OFF, real cap 0)")
        rows.append(BillingRow(provider_id=b.provider_id, status=status, balance_microcredits=b.balance_microcredits,  # type: ignore[arg-type]
                               runway_days=runway, payment=payment, recharge=recharge, alerts=tuple(alerts),  # type: ignore[arg-type]
                               source=b.source))
    for p in sorted(quota - {r.provider_id for r in rows}):
        rows.append(BillingRow(provider_id=p, status="QUOTA_EXHAUSTED", balance_microcredits=None, runway_days=None,
                               payment="UNKNOWN", recharge="NOT_REQUESTED", source="provider_error",
                               alerts=("quota exhausted (W27 s1) and no balance observation: unknown, not green",)))
    credits = inp.client_credits
    short = credits is not None and credits.status != GREEN
    out = seal(BillingEvidence, {
        "rows": tuple(rows), "isolated_providers": tuple(r.provider_id for r in rows if r.payment == "FAILED_ISOLATED"),
        "alerts": sum(len(r.alerts) for r in rows) + short,
        "all_green": bool(rows) and all(r.status == GREEN for r in rows) and not short, "client_credits": credits,
        "synthetic_wallet": ({**inp.wallet, "note": "synthetic test credits (W30), never a provider balance"}
                             if inp.wallet else None),
        "prior_sha256": inp.errors.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 3. A47 / V4C03: independent watchdog and incident fan-out --------------------------------------
class WatchdogInput(SkillModel):
    scope: ScopeRef
    as_of: str
    watchdog: dict[str, Any]
    billing: BillingEvidence


class IncidentRow(SkillModel):
    incident_id: str
    service_id: str
    scope: str
    kind: str
    severity: str
    ack_state: Literal["ACKED", "ESCALATED", "ACK_PENDING"]
    fanout: Literal["FAN_OUT_ONCE", "DUPLICATE_SUPPRESSED"]


class WatchdogEvidence(SkillModel):
    watchdog_status: str
    detection: Literal["INDEPENDENT_WATCHDOG_OBSERVING", "OUTAGE_DETECTED", "TOTAL_OUTAGE_DETECTED",
                       "WATCHDOG_UNOBSERVABLE"]
    services: tuple[dict[str, Any], ...]
    incidents: tuple[IncidentRow, ...]
    duplicates_suppressed: int
    escalated: int
    findings: tuple[dict[str, str], ...]
    acked_or_reset_by_api: Literal[False] = False
    notifications_sent_by_api: Literal[0] = 0
    prior_sha256: str
    sha256: str


def watchdog_fanout(rt: StepRuntime, inp: WatchdogInput) -> HandlerResult:
    rt.use_tool("workflow checkpoint")
    wd = inp.watchdog
    status = str(wd.get("status") or "MISSING")
    services = tuple({k: s.get(k) for k in ("service_id", "scope", "state", "last_heartbeat_at")}
                     for s in wd.get("services") or [])
    findings: list[dict[str, str]] = []
    if status != "OK":
        detection = "WATCHDOG_UNOBSERVABLE"
        findings.append({"rule": "watchdog.unobservable", "severity": "P0",
                         "detail": f"independent watchdog state {status}: a total outage could go undetected; "
                                   f"UNKNOWN, never green ({wd.get('reason', '')})"})
    else:
        down = [s for s in services if s["state"] not in ("OK", "AWAITING_FIRST")]
        detection = ("TOTAL_OUTAGE_DETECTED" if services and len(down) == len(services)
                     else "OUTAGE_DETECTED" if down else "INDEPENDENT_WATCHDOG_OBSERVING")
    rows: list[IncidentRow] = []
    groups: set[tuple[str, str, str]] = set()
    for i in sorted(wd.get("open_incidents") or [], key=lambda x: (x.get("opened_at", ""), x["incident_id"])):
        g = (i["service_id"], i["kind"], i["scope"])
        ack = "ACKED" if i.get("acknowledged") else "ESCALATED" if int(i.get("escalation_level") or 0) > 0 \
            else "ACK_PENDING"
        rows.append(IncidentRow(incident_id=i["incident_id"], service_id=i["service_id"], scope=i["scope"],
                                kind=i["kind"], severity=i["severity"], ack_state=ack,  # type: ignore[arg-type]
                                fanout="DUPLICATE_SUPPRESSED" if g in groups else "FAN_OUT_ONCE"))
        groups.add(g)
    for r in rows:
        if r.ack_state == "ACK_PENDING":
            findings.append({"rule": "incident.ack_pending", "severity": "WARN",
                             "detail": f"{r.incident_id}: not acknowledged; the watchdog escalates on its ack "
                                       "timeout (the API never acknowledges or resets)"})
    out = seal(WatchdogEvidence, {
        "watchdog_status": status, "detection": detection, "services": services, "incidents": tuple(rows),
        "duplicates_suppressed": sum(1 for r in rows if r.fanout == "DUPLICATE_SUPPRESSED"),
        "escalated": sum(1 for r in rows if r.ack_state == "ESCALATED"), "findings": tuple(findings),
        "prior_sha256": inp.billing.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 4. A03 / V4C04: provider failover and safe recovery ------------------------------------------
class Lane(SkillModel):
    lane_id: str
    provider_id: str
    fallback_provider_id: str | None = None
    fallback_same_account_group: bool = False
    fallback_approval_ref: str | None = None


class FailoverInput(SkillModel):
    scope: ScopeRef
    lanes: tuple[Lane, ...]
    errors: ErrorEvidence
    billing: BillingEvidence
    watchdog: WatchdogEvidence


class LaneRow(SkillModel):
    lane_id: str
    provider_id: str
    provider_state: str
    lane_state: Literal["DEGRADED_HELD", "UNAFFECTED", "NOT_OBSERVED"]
    fallback: Literal["NONE", "FALLBACK_HELD", "FALLBACK_REFUSED", "FALLBACK_PROPOSED", "NOT_NEEDED"]
    reason: str


class FailoverEvidence(SkillModel):
    lanes: tuple[LaneRow, ...]
    degraded: int
    switched: Literal[0] = 0
    prior_sha256: str
    sha256: str


def provider_failover(rt: StepRuntime, inp: FailoverInput) -> HandlerResult:
    rt.use_tool("task queue")
    rt.use_tool("workflow state")
    states = {p.provider_id: p.state for p in inp.errors.providers}
    for pid in inp.billing.isolated_providers:
        states[pid] = "PAYMENT_FAILED"
    for r in inp.billing.rows:
        if r.status == "QUOTA_EXHAUSTED":
            states[r.provider_id] = "QUOTA_EXHAUSTED"
    restricted = {"QUOTA_EXHAUSTED", "ACCOUNT_RESTRICTED", "PAYMENT_FAILED"}
    bad = restricted | {"OUTAGE", "RATE_LIMITED", "DEGRADED"}
    rows: list[LaneRow] = []
    for ln in sorted(inp.lanes, key=lambda x: x.lane_id):
        st = states.get(ln.provider_id)
        if st is None or st == "NO_EVENTS":
            rows.append(LaneRow(lane_id=ln.lane_id, provider_id=ln.provider_id, provider_state=st or "NOT_OBSERVED",
                                lane_state="NOT_OBSERVED", fallback="NOT_NEEDED",
                                reason="no failure observed for this provider (not a green signal by itself)"))
            continue
        if st not in bad:
            rows.append(LaneRow(lane_id=ln.lane_id, provider_id=ln.provider_id, provider_state=st,
                                lane_state="UNAFFECTED", fallback="NOT_NEEDED", reason="provider not degraded"))
            continue
        if ln.fallback_provider_id is None:
            fb, why = "NONE", "no fallback configured: lane held until the provider recovers"
        elif st in restricted and (ln.fallback_provider_id == ln.provider_id or ln.fallback_same_account_group):
            fb, why = "FALLBACK_REFUSED", (f"{st}: a fallback to the same provider/account group would bypass a "
                                           "quota or account restriction (refused)")
        elif states.get(ln.fallback_provider_id) in bad:
            fb, why = "FALLBACK_REFUSED", f"fallback provider {ln.fallback_provider_id} is itself degraded"
        elif ln.fallback_approval_ref is None:
            fb, why = "FALLBACK_HELD", "unauthorized fallback held: no approval reference for this fallback"
        else:
            fb, why = "FALLBACK_PROPOSED", ("fallback proposed pending a named human; paid execution OFF: nothing "
                                            "is switched by this step")
        rows.append(LaneRow(lane_id=ln.lane_id, provider_id=ln.provider_id, provider_state=st,
                            lane_state="DEGRADED_HELD", fallback=fb, reason=why))  # type: ignore[arg-type]
    out = seal(FailoverEvidence, {"lanes": tuple(rows), "degraded": sum(1 for r in rows if r.lane_state ==
                                                                          "DEGRADED_HELD"),
                                  "prior_sha256": inp.watchdog.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 5. A47 / V4C05: backup, disaster recovery and security incidents -----------------------------
class RestoreReceipt(SkillModel):
    backup_id: str
    restored_into: str
    row_counts_match: bool
    audit_chain_valid: bool
    receipt_ref: str
    verified_at: str
    synthetic: bool = False


class SecurityIncident(SkillModel):
    incident_id: str
    kind: str
    severity: str
    contained: bool | None = None
    synthetic: bool = False


class BackupInput(SkillModel):
    scope: ScopeRef
    as_of: str
    backup: dict[str, Any]
    restore_receipt: RestoreReceipt | None = None
    security_incidents: tuple[SecurityIncident, ...] = ()
    failover: FailoverEvidence


class BackupEvidence(SkillModel):
    backup_status: str
    latest_backup_id: str | None
    checksums_verified: bool
    restore: Literal["VERIFIED_BY_RECEIPT", "UNVERIFIED"]
    restore_receipt: dict[str, Any] | None
    security: tuple[dict[str, Any], ...]
    p0: tuple[str, ...]
    external_effects_replayed: Literal[0] = 0
    restore_executed: Literal[False] = False
    rules: tuple[str, ...]
    prior_sha256: str
    sha256: str


def backup_dr(rt: StepRuntime, inp: BackupInput) -> HandlerResult:
    rt.use_tool("restore tooling")  # read-only metadata and checksums; a restore is never run here
    rt.use_tool("workflow checkpoint")
    b = inp.backup
    status, latest = str(b.get("status") or "MISSING"), b.get("latest_backup_id")
    ok = status == "OK"
    p0: list[str] = []
    rc = inp.restore_receipt
    verified = bool(ok and rc and rc.backup_id == latest and rc.row_counts_match and rc.audit_chain_valid)
    if not ok:
        p0.append(f"backup {status}: {b.get('reason', 'no verified backup')} (P0)")
    if not verified:
        p0.append("restore not verified by a receipt for the latest verified backup (P0 until a human drill proves it)")
    sec: list[dict[str, Any]] = []
    for s in sorted(inp.security_incidents, key=lambda x: x.incident_id):
        state = "CONTAINED" if s.contained else "CONTAINMENT_UNKNOWN" if s.contained is None else "OPEN"
        sec.append({"incident_id": s.incident_id, "kind": s.kind, "severity": s.severity, "state": state,
                    "synthetic": s.synthetic})
        if s.severity == "P0" and state != "CONTAINED":
            p0.append(f"security incident {s.incident_id} ({s.kind}) {state}")
    out = seal(BackupEvidence, {
        "backup_status": status, "latest_backup_id": latest, "checksums_verified": ok,
        "restore": "VERIFIED_BY_RECEIPT" if verified else "UNVERIFIED",
        "restore_receipt": rc.model_dump(mode="json") if rc else None, "security": tuple(sec), "p0": tuple(p0),
        "rules": ("recovery never repeats an external effect: publish receipts are reconciled (W24), never re-sent",
                  "the API never restores, deletes or rewrites a backup; it reads metadata and checksums only"),
        "prior_sha256": inp.failover.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ==== W28 ===========================================================================================
# ---- 1. A45 / V4C06: digital asset and renewal inventory -------------------------------------------
class Asset(SkillModel):
    asset_id: str
    kind: str
    owner_role: str | None = None
    expires_at: str | None = None
    status_observed: str = "unknown"
    renewal_evidence_ref: str | None = None
    synthetic: bool = False


class AssetInput(SkillModel):
    scope: ScopeRef
    as_of: str
    assets: tuple[Asset, ...]


class AssetRow(SkillModel):
    asset_id: str
    kind: str
    status: Literal["ACTIVE", "NOTICE", "BLOCKED_EXPIRED", "FLAGGED_UNKNOWN"]
    notice: str | None
    expires_at: str | None
    renewal_evidence_ref: str | None
    synthetic: bool


class AssetInventory(SkillModel):
    rows: tuple[AssetRow, ...]
    blocked: tuple[str, ...]
    flagged: tuple[str, ...]
    notices: tuple[str, ...]
    prior_sha256: None = None
    sha256: str


def asset_inventory(rt: StepRuntime, inp: AssetInput) -> HandlerResult:
    rt.use_tool("telemetry")
    rows: list[AssetRow] = []
    for a in sorted(inp.assets, key=lambda x: x.asset_id):
        expired = a.status_observed == "expired" or (a.expires_at is not None and a.expires_at <= inp.as_of)
        days_left = None if a.expires_at is None else (parse_ts(a.expires_at) - parse_ts(inp.as_of)).days
        if expired:
            st, note = "BLOCKED_EXPIRED", ("expired: blocked; renewal evidence " + (
                f"{a.renewal_evidence_ref} recorded, pending human verification" if a.renewal_evidence_ref
                else "missing"))
        elif a.expires_at is None and a.status_observed != "active":
            st, note = "FLAGGED_UNKNOWN", "status and expiry unknown: flagged (never assumed active)"
        elif a.expires_at is None:
            st, note = "FLAGGED_UNKNOWN", "active but expiry unknown: flagged until an expiry date is recorded"
        elif days_left is not None and days_left <= pd.RENEWAL_NOTICE_DAYS and not a.renewal_evidence_ref:
            st, note = "NOTICE", f"expires in {days_left} d: renewal notice persists until renewal evidence"
        else:
            st, note = "ACTIVE", None
        rows.append(AssetRow(asset_id=a.asset_id, kind=a.kind, status=st, notice=note,  # type: ignore[arg-type]
                             expires_at=a.expires_at, renewal_evidence_ref=a.renewal_evidence_ref,
                             synthetic=a.synthetic))
    out = seal(AssetInventory, {"rows": tuple(rows),
                                "blocked": tuple(r.asset_id for r in rows if r.status == "BLOCKED_EXPIRED"),
                                "flagged": tuple(r.asset_id for r in rows if r.status == "FLAGGED_UNKNOWN"),
                                "notices": tuple(r.asset_id for r in rows if r.status == "NOTICE")})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 2. A45 / V4C07: TLS, DNS and endpoint availability --------------------------------------------
class Endpoint(SkillModel):
    endpoint_id: str
    check: str
    result: str
    observed_at: str | None = None
    certificate_expires_at: str | None = None
    cta_destination: bool = False
    method: str


class EndpointInput(SkillModel):
    scope: ScopeRef
    as_of: str
    endpoints: tuple[Endpoint, ...]
    assets: AssetInventory


class EndpointRow(SkillModel):
    endpoint_id: str
    check: str
    status: Literal["HEALTHY", "ALERT", "UNKNOWN"]
    reason: str
    cta_destination: bool
    new_publishing: Literal["ALLOWED_BY_THIS_CHECK", "BLOCKED", "NOT_APPLICABLE"]
    method: str


class EndpointEvidence(SkillModel):
    rows: tuple[EndpointRow, ...]
    alerts: int
    publishing_blocked_destinations: tuple[str, ...]
    probed: Literal[False] = False
    prior_sha256: str
    sha256: str


def endpoint_availability(rt: StepRuntime, inp: EndpointInput) -> HandlerResult:
    rt.use_tool("telemetry")  # recorded observations only: the API never probes TLS, DNS or HTTP
    rows: list[EndpointRow] = []
    for e in sorted(inp.endpoints, key=lambda x: (x.endpoint_id, x.check)):
        age = _age_h(inp.as_of, e.observed_at)
        if e.observed_at is None or e.result == "unknown":
            st, why = "UNKNOWN", "no current observation: unknown, never green"
        elif age is not None and age > pd.OBSERVATION_MAX_AGE_HOURS:
            st, why = "UNKNOWN", f"observation {age:.0f} h old (> {pd.OBSERVATION_MAX_AGE_HOURS} h): stale, unknown"
        elif e.result != "ok":
            st, why = "ALERT", f"{e.check} {e.result}: alert to the asset owner"
        elif e.certificate_expires_at is not None and e.certificate_expires_at <= inp.as_of:
            st, why = "ALERT", "certificate expired (by its recorded expiry): alert"
        else:
            st, why = "HEALTHY", "recorded observation healthy"
        pub = ("NOT_APPLICABLE" if not e.cta_destination else "ALLOWED_BY_THIS_CHECK" if st == "HEALTHY"
               else "BLOCKED")
        rows.append(EndpointRow(endpoint_id=e.endpoint_id, check=e.check, status=st, reason=why,  # type: ignore[arg-type]
                                cta_destination=e.cta_destination, new_publishing=pub, method=e.method))  # type: ignore[arg-type]
    out = seal(EndpointEvidence, {
        "rows": tuple(rows), "alerts": sum(1 for r in rows if r.status != "HEALTHY"),
        "publishing_blocked_destinations": tuple(sorted({r.endpoint_id for r in rows if r.new_publishing ==
                                                         "BLOCKED"})),
        "prior_sha256": inp.assets.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 3. A46 / V4C08: credential, permission and subscription lifecycle -----------------------------
class Credential(SkillModel):
    credential_id: str
    lane_id: str
    secret_ref: str
    status: str
    expires_at: str | None = None
    granted_scopes: tuple[str, ...] = ()
    requested_scopes: tuple[str, ...] = ()
    subscription_status: str = "unknown"
    configured_model_ref: str | None = None
    observed_model_ref: str | None = None
    synthetic: bool = False


class CredentialInput(SkillModel):
    scope: ScopeRef
    as_of: str
    credentials: tuple[Credential, ...]
    endpoints: EndpointEvidence


class CredentialRow(SkillModel):
    credential_id: str
    lane_id: str
    secret_ref: str | None
    lane_action: Literal["CONTINUE", "HALT_LANE", "HOLD_LANE"]
    findings: tuple[str, ...]
    synthetic: bool


class CredentialEvidence(SkillModel):
    rows: tuple[CredentialRow, ...]
    halted_lanes: tuple[str, ...]
    held_lanes: tuple[str, ...]
    privilege_expansions_refused: int
    model_downgrades: int
    secrets_withheld: int
    prior_sha256: str
    sha256: str


def credential_lifecycle(rt: StepRuntime, inp: CredentialInput) -> HandlerResult:
    rt.use_tool("IAM grant metadata")
    rt.use_tool("secret-reference resolver")  # names/references only; a secret value is never resolved here
    rows: list[CredentialRow] = []
    exp = down = withheld = 0
    for c in sorted(inp.credentials, key=lambda x: x.credential_id):
        f: list[str] = []
        halt = hold = False
        ref: str | None = c.secret_ref
        if secret_kinds(c.secret_ref) or not SECRET_REF.fullmatch(c.secret_ref):
            ref, halt = None, True
            withheld += 1
            f.append("secret_ref is not a vault/env reference (value withheld, never logged): lane halted")
        expired = c.status == "expired" or (c.expires_at is not None and c.expires_at <= inp.as_of)
        if c.status == "revoked" or expired:
            halt = True
            f.append(f"credential {'revoked' if c.status == 'revoked' else 'expired'}: lane halted")
        elif c.status == "unknown":
            hold = True
            f.append("credential status unknown: lane held (never assumed valid)")
        extra = sorted(set(c.requested_scopes) - set(c.granted_scopes))
        if extra:
            exp += 1
            hold = True
            f.append(f"privilege expansion refused ({', '.join(extra)}): L4 approval needed; granted scope unchanged")
        if c.subscription_status == "lapsed":
            halt = True
            f.append("subscription lapsed: lane halted")
        elif c.subscription_status == "unknown":
            hold = True
            f.append("subscription status unknown: lane held")
        if c.configured_model_ref is not None:
            if c.observed_model_ref is None:
                hold = True
                f.append("served model unknown: lane held (no silent model downgrade)")
            elif c.observed_model_ref != c.configured_model_ref:
                down += 1
                halt = True
                f.append("served model differs from the configured model: silent downgrade refused, lane halted")
        action = "HALT_LANE" if halt else "HOLD_LANE" if hold else "CONTINUE"
        rows.append(CredentialRow(credential_id=c.credential_id, lane_id=c.lane_id, secret_ref=ref,
                                  lane_action=action, findings=tuple(f), synthetic=c.synthetic))  # type: ignore[arg-type]
    halted = tuple(sorted({r.lane_id for r in rows if r.lane_action == "HALT_LANE"}))
    out = seal(CredentialEvidence, {
        "rows": tuple(rows), "halted_lanes": halted,
        "held_lanes": tuple(sorted({r.lane_id for r in rows if r.lane_action == "HOLD_LANE"} - set(halted))),
        "privilege_expansions_refused": exp, "model_downgrades": down, "secrets_withheld": withheld,
        "prior_sha256": inp.endpoints.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


# ---- 4. A63 / V4C09: capacity and silent failures --------------------------------------------------
class Capacity(SkillModel):
    metric_id: str
    lane_id: str
    value: float | None = None
    observed_at: str | None = None
    max_age_minutes: int
    queue_depth: int | None = None
    capacity_limit: int | None = None
    synthetic: bool = False


class CapacityInput(SkillModel):
    scope: ScopeRef
    as_of: str
    capacity: tuple[Capacity, ...]
    assets: AssetInventory
    endpoints: EndpointEvidence
    credentials: CredentialEvidence


class CapacityRow(SkillModel):
    metric_id: str
    lane_id: str
    reading: Literal["CURRENT", "TRUE_ZERO", "STALE", "MISSING"]
    value: float | None
    overload: Literal["OVERLOADED_ISOLATED", "WITHIN_CAPACITY", "UNKNOWN"]
    synthetic: bool


class CapacityEvidence(SkillModel):
    rows: tuple[CapacityRow, ...]
    isolated_lanes: tuple[str, ...]
    overall: Literal["GREEN", "NOT_GREEN", "UNKNOWN"]
    reasons: tuple[str, ...]
    prior_sha256: str
    sha256: str


def capacity_silent_failures(rt: StepRuntime, inp: CapacityInput) -> HandlerResult:
    rt.use_tool("queue telemetry")
    rows: list[CapacityRow] = []
    for m in sorted(inp.capacity, key=lambda x: x.metric_id):
        age_min = None if m.observed_at is None else _age_h(inp.as_of, m.observed_at) * 60  # type: ignore[operator]
        if m.value is None:
            reading, val = "MISSING", None  # missing is never reported as 0
        elif age_min is None or age_min > m.max_age_minutes:
            reading, val = "STALE", None  # a stale reading is not a current value (and never a zero)
        else:
            reading, val = ("TRUE_ZERO" if m.value == 0 else "CURRENT"), m.value
        over = ("UNKNOWN" if m.queue_depth is None or m.capacity_limit is None
                else "OVERLOADED_ISOLATED" if m.queue_depth > m.capacity_limit else "WITHIN_CAPACITY")
        rows.append(CapacityRow(metric_id=m.metric_id, lane_id=m.lane_id, reading=reading, value=val,  # type: ignore[arg-type]
                                overload=over, synthetic=m.synthetic))  # type: ignore[arg-type]
    reasons: list[str] = []
    if not rows:
        reasons.append("no capacity metric observed: unknown")
    for r in rows:
        if r.reading in ("STALE", "MISSING"):
            reasons.append(f"{r.metric_id}: {r.reading} (stale/missing data is not a true zero)")
        if r.overload != "WITHIN_CAPACITY":
            reasons.append(f"{r.metric_id}: {r.overload}")
    upstream = (len(inp.assets.blocked) + len(inp.assets.flagged) + inp.endpoints.alerts
                + len(inp.credentials.halted_lanes) + len(inp.credentials.held_lanes))
    if upstream:
        reasons.append(f"{upstream} upstream lifecycle finding(s) (assets/endpoints/credentials): not green")
    overall = ("UNKNOWN" if not rows or all(r.reading in ("STALE", "MISSING") for r in rows)
               else "NOT_GREEN" if reasons else GREEN)
    out = seal(CapacityEvidence, {
        "rows": tuple(rows), "isolated_lanes": tuple(sorted({r.lane_id for r in rows
                                                             if r.overload == "OVERLOADED_ISOLATED"})),
        "overall": overall, "reasons": tuple(reasons), "prior_sha256": inp.credentials.sha256})
    return HandlerResult(ResultStatus.COMPLETED, out, (), 1.0)


def _t(name: str) -> str:
    return f"test_cb_guardian_skills::{name}"


W27, W28 = frozenset({"W27"}), frozenset({"W28"})
W27_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A47", "V4C01", W27, ClassifyInput, ErrorEvidence, frozenset({"retry", "dead-letter"}),
                   provider_error_classification,
                   (_t("test_w27_s1_quota_no_retry_retry_after_and_ambiguous_never_duplicates"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A45", "V4C02", W27, BillingInput, BillingEvidence, frozenset({"telemetry"}), billing_health,
                   (_t("test_w27_s2_stale_unknown_not_green_low_runway_payment_isolated_no_recharge"),),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A47", "V4C03", W27, WatchdogInput, WatchdogEvidence, frozenset({"workflow checkpoint"}),
                   watchdog_fanout, (_t("test_w27_s3_watchdog_detects_outage_escalates_and_suppresses_duplicates"),),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A03", "V4C04", W27, FailoverInput, FailoverEvidence, frozenset({"task queue", "workflow state"}),
                   provider_failover, (_t("test_w27_s4_outage_degrades_fallback_held_no_restriction_bypass"),),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A47", "V4C05", W27, BackupInput, BackupEvidence, frozenset({"restore tooling",
                                                                                "workflow checkpoint"}),
                   backup_dr, (_t("test_w27_s5_backup_checksums_restore_receipt_and_p0"),
                               _t("test_w27_chain_and_finalize")), "1.0.0-sandbox", uses_provider=False),
)
W28_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A45", "V4C06", W28, AssetInput, AssetInventory, frozenset({"telemetry"}), asset_inventory,
                   (_t("test_w28_s1_expired_blocked_unknown_flagged_notice_persists"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A45", "V4C07", W28, EndpointInput, EndpointEvidence, frozenset({"telemetry"}),
                   endpoint_availability, (_t("test_w28_s2_alerts_and_unhealthy_cta_blocks_publishing"),),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A46", "V4C08", W28, CredentialInput, CredentialEvidence,
                   frozenset({"IAM grant metadata", "secret-reference resolver"}), credential_lifecycle,
                   (_t("test_w28_s3_revoked_halts_no_privilege_expansion_no_silent_downgrade"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A63", "V4C09", W28, CapacityInput, CapacityEvidence, frozenset({"queue telemetry"}),
                   capacity_silent_failures, (_t("test_w28_s4_stale_vs_true_zero_no_false_green"),
                                              _t("test_w28_chain_and_finalize")), "1.0.0-sandbox",
                   uses_provider=False),
)

__all__ = ["W27_IMPLEMENTATIONS", "W28_IMPLEMENTATIONS", "classify_event", "SECRET_REF"]
