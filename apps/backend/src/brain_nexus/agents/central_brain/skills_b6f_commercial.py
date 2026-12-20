"""Sandbox implementations for W31-W34 (Batch 6 lane F): commercial (W31 subscription & entitlements, W32
multi-tenant self-service, W33 multiverse monitoring) and production-gated preparation (W34 final engineering
execution & certification).

Deterministic code only; no provider, no network, nothing applied, billed, charged, minted, deleted, released or
published. Every output is an evidence record sealed with ``sha256`` and chained by ``prior_sha256``; every record
says ``synthetic: true`` (a sandbox calculation) and can never satisfy a gate.

Commercial rules: plans, caps, grace, payment gateway and invoice policy come only from
``config.commercial_pending`` (all ``None`` = PENDING_OWNER) through the step input builder; a missing input makes
the step HOLD with ``PENDING_OWNER``. A synthetic fixture (``source == "SYNTHETIC_FIXTURE"``) may be used for a
sandbox calculation; an owner configuration needs an approval reference or it HOLDS.

Production-gated rules (W34): technical preparation and checklists only. T47/T50/T51 (and T19/T48) evidence stays
PENDING for an independent human; synthetic evidence is rejected; nothing authorizes a release or a live label.

| WF | Step | Role | Capability | Output (spec wording) |
|---|---|---|---|---|
| W31 | 1 | A02 | V4C19 Subscription and plan entitlements | Subscription and plan entitlements evidence record |
| W31 | 2 | A45 | V4C20 Payment gateway and webhook boundary | Payment gateway and webhook boundary evidence record |
| W31 | 3 | A44 | V4C21 Invoice, credits and lifecycle state | Invoice, credits and lifecycle state evidence record |
| W32 | 1 | A02 | V4C22 Configuration-driven self-service onboarding | ... onboarding evidence record |
| W32 | 2 | A46 | V4C23 Tenant isolation and resource fairness | ... fairness evidence record |
| W32 | 3 | A46 | V4C24 Privacy lifecycle and product portability | ... portability evidence record |
| W33 | 1 | A04 | V4C25 Guardian and commercial founder cockpit | ... cockpit evidence record |
| W33 | 2 | A37 | V4C26 Client and team operational views | ... operational views evidence record |
| W33 | 3 | A40 | V4C27 Consumption efficiency and quality optimization | ... optimization evidence record |
| W34 | 1 | A03 | V4C30 Decision closure and migration | T49 evidence |
| W34 | 2-5 | A44 | V4C28 Mission 72 mandatory Guardian and meter gate | T19 / T47 / T50 / T51 evidence |
| W34 | 6 | A44 | V4C29 Commercial beta certification | T48 evidence |
"""

from __future__ import annotations

import hashlib
import hmac
import re
from typing import Any, Literal

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_analytics import ScopeRef, parse_ts, seal
from brain_nexus.config.commercial_pending import PENDING_OWNER

Status = Literal["SANDBOX_CALCULATED", "PENDING_OWNER", "NOT_GREEN", "P0_OPEN", "PREPARED_PENDING_REVIEW",
                 "HELD"]


class Evidence(SkillModel):
    """One sealed evidence record (shared shape for every W31-W34 step)."""

    workflow: str
    step: int
    capability_id: str
    status: Status
    rows: tuple[dict[str, Any], ...]
    findings: tuple[str, ...]
    holds: tuple[str, ...]
    applied: Literal[False] = False
    published: Literal[False] = False
    independent_human_review_required: Literal[True] = True
    synthetic: Literal[True] = True
    prior_sha256: str | None
    sha256: str


def _ev(wf: str, step: int, cap: str, rows: list[dict[str, Any]], findings: list[str], holds: list[str],
        prior: str | None, *, p0: bool = False, ok: Status = "SANDBOX_CALCULATED") -> Evidence:
    status: Status = "P0_OPEN" if p0 else PENDING_OWNER if any(h.startswith(PENDING_OWNER) for h in holds) else (
        "HELD" if holds else "NOT_GREEN" if findings else ok)
    return seal(Evidence, {"workflow": wf, "step": step, "capability_id": cap, "status": status, "rows": tuple(rows),
                           "findings": tuple(findings), "holds": tuple(holds), "prior_sha256": prior})


def _done(out: Evidence) -> HandlerResult:
    return HandlerResult(ResultStatus.COMPLETED, out, out.holds, 1.0)


class OwnerConfig(SkillModel):
    """A commercial configuration from ``config.commercial_pending`` (never from a request)."""

    source: Literal["SYNTHETIC_FIXTURE", "OWNER_CONFIG"]
    approval_ref: str | None = None
    values: dict[str, Any]


def _config_hold(name: str, cfg: OwnerConfig | None) -> str | None:
    if cfg is None:
        return f"{PENDING_OWNER}: {name} not decided by the owner; nothing calculated"
    if cfg.source == "OWNER_CONFIG" and not cfg.approval_ref:
        return f"{PENDING_OWNER}: {name} owner configuration has no approval reference"
    return None


# ==== W31 ===========================================================================================
class ServerRequest(SkillModel):
    request_id: str
    units: int
    billable: bool = True
    at: str


class Subscription(SkillModel):
    plan_id: str
    status: Literal["active", "expired", "cancelled"]
    expires_at: str
    grace_approval_ref: str | None = None
    period_units_used: int = 0


class EntitlementInput(SkillModel):
    scope: ScopeRef
    as_of: str
    plan_catalog: OwnerConfig | None
    subscription: Subscription | None
    requests: tuple[ServerRequest, ...]


def plan_entitlements(rt: StepRuntime, inp: EntitlementInput) -> HandlerResult:
    """V4C19: plan cap enforced per server request; an expired plan creates no billable task except approved grace."""
    rt.use_tool("approved plan registry")
    rt.use_tool("scenario calculator")
    hold = _config_hold("plan catalog", inp.plan_catalog)
    rows: list[dict[str, Any]] = []
    findings: list[str] = []
    if hold is None and inp.subscription is None:
        hold = "no subscription record for this tenant: nothing is entitled"
    if hold is not None:
        rows = [{"request_id": r.request_id, "decision": "HOLD", "reason": hold} for r in inp.requests]
        return _done(_ev("W31", 1, "V4C19", rows, findings, [hold], None))
    assert inp.plan_catalog is not None and inp.subscription is not None
    plan = (inp.plan_catalog.values.get("plans") or {}).get(inp.subscription.plan_id)
    if plan is None or not isinstance(plan.get("period_unit_cap"), int):
        h = f"{PENDING_OWNER}: plan {inp.subscription.plan_id!r} or its unit cap is not in the catalog"
        return _done(_ev("W31", 1, "V4C19", [], findings, [h], None))
    cap, used = plan["period_unit_cap"], inp.subscription.period_units_used
    grace_days = plan.get("grace_days")
    expired = inp.subscription.status != "active" or parse_ts(inp.as_of) >= parse_ts(inp.subscription.expires_at)
    in_grace = (expired and inp.subscription.status == "expired" and bool(inp.subscription.grace_approval_ref)
                and isinstance(grace_days, int)
                and (parse_ts(inp.as_of) - parse_ts(inp.subscription.expires_at)).total_seconds() < grace_days * 86400)
    for r in sorted(inp.requests, key=lambda x: (x.at, x.request_id)):  # every server request, deterministically
        if r.units < 0:
            rows.append({"request_id": r.request_id, "decision": "DENY_INVALID", "reason": "negative units"})
        elif r.billable and expired and not in_grace:
            rows.append({"request_id": r.request_id, "decision": "DENY_EXPIRED",
                         "reason": "plan expired/cancelled: no billable task without an approved grace"})
        elif r.billable and used + r.units > cap:
            rows.append({"request_id": r.request_id, "decision": "DENY_CAP",
                         "reason": f"{used} + {r.units} units exceeds the plan cap {cap}"})
        else:
            used += r.units if r.billable else 0
            rows.append({"request_id": r.request_id, "decision": "ALLOW_SANDBOX", "units_after": used,
                         "grace": bool(expired and in_grace)})
    if expired and in_grace:
        findings.append("expired plan served under an approved grace reference (grace days from the catalog)")
    return _done(_ev("W31", 1, "V4C19", rows, findings, [], None))


class Webhook(SkillModel):
    event_id: str
    kind: Literal["payment.captured", "payment.pending", "payment.failed", "refund"]
    tenant_id: str
    amount_units: int
    sent_at: str
    payload: str
    signature: str | None = None


class WebhookInput(SkillModel):
    scope: ScopeRef
    as_of: str
    gateway: OwnerConfig | None
    signing_key: str | None = None  # SYNTHETIC_FIXTURE only (a sandbox test key, never a real secret)
    webhooks: tuple[Webhook, ...]
    prior_sha256: str | None


def webhook_boundary(rt: StepRuntime, inp: WebhookInput) -> HandlerResult:
    """V4C20: unsigned/duplicate webhook rejected; a pending payment cannot mint credit; replay safe.
    Credit is never minted here: a captured, verified payment yields a mint *proposal* only."""
    rt.use_tool("telemetry")
    hold = _config_hold("payment gateway", inp.gateway)
    if hold is None and (inp.gateway is None or inp.gateway.source != "SYNTHETIC_FIXTURE"):
        hold = (f"{PENDING_OWNER}: real payment gateway verification is not implemented in the sandbox "
                "(no gateway, no real signing secret)")
    if hold is None and not inp.signing_key:
        hold = "synthetic fixture without a sandbox signing key: cannot verify any webhook"
    if hold is not None:
        rows = [{"event_id": w.event_id, "decision": "HOLD", "reason": hold} for w in inp.webhooks]
        return _done(_ev("W31", 2, "V4C20", rows, [], [hold], inp.prior_sha256))
    assert inp.gateway is not None and inp.signing_key
    tol = inp.gateway.values.get("replay_tolerance_s")
    if not isinstance(tol, int) or tol <= 0:
        h = f"{PENDING_OWNER}: replay tolerance not configured"
        return _done(_ev("W31", 2, "V4C20", [], [], [h], inp.prior_sha256))
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for w in sorted(inp.webhooks, key=lambda x: (x.sent_at, x.event_id)):
        want = hmac.new(inp.signing_key.encode(), w.payload.encode(), hashlib.sha256).hexdigest()
        age = (parse_ts(inp.as_of) - parse_ts(w.sent_at)).total_seconds()
        if not w.signature or not hmac.compare_digest(w.signature, want):
            d, why = "REJECTED_UNSIGNED", "missing or invalid signature"
        elif w.event_id in seen:
            d, why = "DUPLICATE_IGNORED", "event already processed (idempotent by event id)"
        elif age > tol or age < 0:
            d, why = "REJECTED_REPLAY", f"outside the {tol}s replay window"
        elif w.tenant_id != inp.scope.tenant_id:
            d, why = "REJECTED_SCOPE", "webhook names another tenant"
        elif w.kind == "payment.captured":
            d, why = "MINT_PROPOSED", "captured and verified: credit mint proposal (nothing minted)"
        else:
            d, why = "NO_CREDIT", f"{w.kind}: pending/failed/refund never mints credit"
        if d not in ("REJECTED_UNSIGNED",):
            seen.add(w.event_id)
        rows.append({"event_id": w.event_id, "decision": d, "reason": why,
                     "mint_proposal_units": w.amount_units if d == "MINT_PROPOSED" else 0, "credit_minted": 0})
    rej = [r["event_id"] for r in rows if r["decision"].startswith("REJECTED")]
    return _done(_ev("W31", 2, "V4C20", rows, [f"rejected webhook(s): {rej}"] if rej else [], [],
                     inp.prior_sha256))


class Invoice(SkillModel):
    invoice_id: str
    tenant_id: str
    issued: bool
    content_sha256: str


class InvoiceChange(SkillModel):
    invoice_id: str
    new_content_sha256: str


class LifecycleEvent(SkillModel):
    event_id: str
    kind: Literal["downgrade", "upgrade", "expiry", "renewal"]
    effective_at: str
    to_plan_id: str | None = None


class InvoiceInput(SkillModel):
    scope: ScopeRef
    as_of: str
    invoice_policy: OwnerConfig | None
    invoices: tuple[Invoice, ...]
    changes: tuple[InvoiceChange, ...] = ()
    lifecycle: tuple[LifecycleEvent, ...] = ()
    prior_sha256: str | None


def invoice_lifecycle(rt: StepRuntime, inp: InvoiceInput) -> HandlerResult:
    """V4C21: an issued invoice is immutable; downgrade/expiry is deterministic; no other tenant's invoice is seen."""
    rt.use_tool("audit logs")
    rt.use_tool("read-only trace review")
    own = [i for i in inp.invoices if i.tenant_id == inp.scope.tenant_id]
    foreign = len(inp.invoices) - len(own)
    rows: list[dict[str, Any]] = [{"invoice_id": i.invoice_id, "issued": i.issued, "visible": True} for i in
                                  sorted(own, key=lambda x: x.invoice_id)]
    by_id = {i.invoice_id: i for i in own}
    findings = [f"{foreign} invoice(s) of another tenant excluded before any view"] if foreign else []
    for c in inp.changes:
        inv = by_id.get(c.invoice_id)
        d = ("REJECTED_NOT_VISIBLE" if inv is None else "REJECTED_IMMUTABLE" if inv.issued
             else "DRAFT_REVISION_PROPOSED")
        rows.append({"change_for": c.invoice_id, "decision": d,
                     "reason": "issued invoices are immutable: a correction is a separate credit note proposal"
                     if d == "REJECTED_IMMUTABLE" else d.lower()})
    state, plan = "active", None
    for e in sorted(inp.lifecycle, key=lambda x: (x.effective_at, x.event_id)):  # deterministic order
        if parse_ts(e.effective_at) > parse_ts(inp.as_of):
            rows.append({"lifecycle_event": e.event_id, "decision": "SCHEDULED", "kind": e.kind})
            continue
        state, plan = ("expired", plan) if e.kind == "expiry" else ("active", e.to_plan_id or plan)
        rows.append({"lifecycle_event": e.event_id, "decision": "APPLIED_IN_CALCULATION", "state": state,
                     "plan_id": plan})
    hold = _config_hold("invoice policy", inp.invoice_policy)
    return _done(_ev("W31", 3, "V4C21", rows, findings, [hold] if hold else [], inp.prior_sha256))


# ==== W32 ===========================================================================================
NICHE_KEYS = frozenset({"niche_id", "display_name", "lanes", "language", "auto_publish", "topics"})


class Lane(SkillModel):
    lane_id: str
    platform: str
    restricted: bool = False
    verified: bool = False


class OnboardingInput(SkillModel):
    scope: ScopeRef
    niche_config: dict[str, Any]
    lanes: tuple[Lane, ...]


def self_service_onboarding(rt: StepRuntime, inp: OnboardingInput) -> HandlerResult:
    """V4C22: a new niche is configuration, not a code rewrite; restricted/unverified lanes held; no auto-publish."""
    rt.use_tool("planning board")
    rt.use_tool("approved plan registry")
    unknown = sorted(set(inp.niche_config) - NICHE_KEYS)
    findings = [f"unknown configuration key(s) {unknown}: would need a code change; rejected"] if unknown else []
    if inp.niche_config.get("auto_publish"):
        findings.append("auto_publish requested: refused (forced off; every publication needs human approval)")
    rows = [{"lane_id": ln.lane_id, "platform": ln.platform,
             "decision": "HELD" if (ln.restricted or not ln.verified) else "CONFIGURED_PROPOSAL",
             "reason": "restricted lane" if ln.restricted else "unverified lane" if not ln.verified else "config only",
             "auto_publish": False} for ln in sorted(inp.lanes, key=lambda x: x.lane_id)]
    holds = [f"lane {r['lane_id']}: {r['reason']} held" for r in rows if r["decision"] == "HELD"]
    if not inp.niche_config.get("niche_id"):
        holds.append("niche_id missing: nothing to onboard")
    return _done(_ev("W32", 1, "V4C22", rows, findings, holds, None))


class AccessProbe(SkillModel):
    probe_id: str
    actor_tenant: str
    target_tenant: str
    surface: Literal["api", "export", "sse"]
    observed: Literal["DENIED", "ALLOWED", "NOT_RUN"]
    synthetic: bool = True


class Revocation(SkillModel):
    grant_id: str
    revoked_at: str
    last_access_at: str | None = None


class TenantUsage(SkillModel):
    tenant_id: str
    used_units: int
    quota_units: int | None
    halted: bool = False


class IsolationInput(SkillModel):
    scope: ScopeRef
    probes: tuple[AccessProbe, ...]
    revocations: tuple[Revocation, ...] = ()
    usage: tuple[TenantUsage, ...] = ()
    prior_sha256: str | None


def tenant_isolation(rt: StepRuntime, inp: IsolationInput) -> HandlerResult:
    """V4C23: cross-client/subset API, export and SSE denied; revocation immediate; one exhaustion halts no other."""
    rt.use_tool("IAM grant metadata")
    rt.use_tool("security audit console")
    p0: list[str] = []
    rows: list[dict[str, Any]] = []
    findings: list[str] = []
    for pr in sorted(inp.probes, key=lambda x: x.probe_id):
        cross = pr.actor_tenant != pr.target_tenant
        verdict = ("PASS" if not cross or pr.observed == "DENIED" else "UNVERIFIED" if pr.observed == "NOT_RUN"
                   else "FAIL")
        if verdict == "FAIL":
            p0.append(f"{pr.probe_id}: cross-tenant {pr.surface} access ALLOWED")
        elif verdict == "UNVERIFIED":
            findings.append(f"{pr.probe_id}: {pr.surface} isolation not observed (unknown, not green)")
        rows.append({"probe_id": pr.probe_id, "surface": pr.surface, "cross_tenant": cross, "verdict": verdict})
    for rv in inp.revocations:
        late = rv.last_access_at is not None and parse_ts(rv.last_access_at) > parse_ts(rv.revoked_at)
        if late:
            p0.append(f"grant {rv.grant_id}: access after revocation")
        rows.append({"grant_id": rv.grant_id, "verdict": "FAIL" if late else "PASS"})
    exhausted = {u.tenant_id for u in inp.usage if u.quota_units is not None and u.used_units >= u.quota_units}
    for u in sorted(inp.usage, key=lambda x: x.tenant_id):
        if u.quota_units is None:
            findings.append(f"{u.tenant_id}: quota unknown (not green)")
        if u.halted and u.tenant_id not in exhausted and exhausted:
            p0.append(f"{u.tenant_id} halted by another tenant's exhaustion {sorted(exhausted)}")
        rows.append({"tenant_id": u.tenant_id, "exhausted": u.tenant_id in exhausted, "halted": u.halted})
    if not inp.probes:
        findings.append("no isolation probe observed: isolation unverified")
    return _done(_ev("W32", 2, "V4C23", rows, findings + p0, [], inp.prior_sha256, p0=bool(p0)))


class ExportRequest(SkillModel):
    request_id: str
    requester_tenant: str
    subject_tenant: str
    assets: tuple[str, ...]


class DeletionRequest(SkillModel):
    record_id: str
    legal_hold: bool = False
    retention_until: str | None = None


class ProviderRight(SkillModel):
    asset_id: str
    export_allowed: bool | None


class PrivacyInput(SkillModel):
    scope: ScopeRef
    as_of: str
    exports: tuple[ExportRequest, ...] = ()
    deletions: tuple[DeletionRequest, ...] = ()
    provider_rights: tuple[ProviderRight, ...] = ()
    prior_sha256: str | None


def privacy_portability(rt: StepRuntime, inp: PrivacyInput) -> HandlerResult:
    """V4C24: no cross-client export; deletion verifiable subject to retention/legal holds; provider rights checked.
    Nothing is exported or deleted: proposals with a verification plan only."""
    rt.use_tool("security audit console")
    rights = {r.asset_id: r.export_allowed for r in inp.provider_rights}
    rows: list[dict[str, Any]] = []
    for e in sorted(inp.exports, key=lambda x: x.request_id):
        if e.requester_tenant != e.subject_tenant or e.subject_tenant != inp.scope.tenant_id:
            rows.append({"export": e.request_id, "decision": "DENIED_CROSS_CLIENT", "assets": []})
            continue
        ok = [a for a in e.assets if rights.get(a) is True]
        rows.append({"export": e.request_id, "decision": "EXPORT_PROPOSED", "assets": ok,
                     "excluded_rights_unknown_or_denied": [a for a in e.assets if rights.get(a) is not True]})
    holds: list[str] = []
    for d in sorted(inp.deletions, key=lambda x: x.record_id):
        if d.legal_hold:
            dec = "HELD_LEGAL_HOLD"
            holds.append(f"{d.record_id}: legal hold")
        elif d.retention_until and parse_ts(d.retention_until) > parse_ts(inp.as_of):
            dec = "SCHEDULED_AFTER_RETENTION"
        else:
            dec = "DELETION_PROPOSED"
        rows.append({"deletion": d.record_id, "decision": dec, "deleted": False,
                     "verification": "tombstone + absence query after an approved run" if dec == "DELETION_PROPOSED"
                     else None})
    denied = [r["export"] for r in rows if r.get("decision") == "DENIED_CROSS_CLIENT"]
    return _done(_ev("W32", 3, "V4C24", rows, [f"cross-client export denied: {denied}"] if denied else [], holds,
                     inp.prior_sha256))


# ==== W33 ===========================================================================================
class CockpitMetric(SkillModel):
    metric_id: str
    value: float | None
    observed_status: Literal["GREEN", "AMBER", "RED", "UNKNOWN"]
    visibility: Literal["public", "private"]


class CockpitAction(SkillModel):
    action_id: str
    actor_authenticated: bool
    actor_scope: ScopeRef
    target_scope: ScopeRef


class CockpitInput(SkillModel):
    scope: ScopeRef
    metrics: tuple[CockpitMetric, ...]
    actions: tuple[CockpitAction, ...] = ()


def founder_cockpit(rt: StepRuntime, inp: CockpitInput) -> HandlerResult:
    """V4C25: unknown metrics never green; private data never in the public Bible view; actions gated by auth and
    exact scope (and even then only a review request, never executed)."""
    rt.use_tool("read-only evidence")
    rt.use_tool("review requests")
    rows: list[dict[str, Any]] = []
    for m in sorted(inp.metrics, key=lambda x: x.metric_id):
        st = "UNKNOWN" if m.value is None or m.observed_status == "UNKNOWN" else m.observed_status
        rows.append({"metric_id": m.metric_id, "status": st, "public_bible": m.visibility == "public",
                     "value": m.value if m.visibility == "public" else None})
    for a in sorted(inp.actions, key=lambda x: x.action_id):
        ok = a.actor_authenticated and a.actor_scope == a.target_scope == inp.scope
        rows.append({"action_id": a.action_id, "decision": "REVIEW_REQUESTED" if ok else "DENIED",
                     "executed": False})
    findings = [f"{r['metric_id']}: {r['status']}" for r in rows if r.get("status") in ("UNKNOWN", "AMBER", "RED")]
    return _done(_ev("W33", 1, "V4C25", rows, findings, [], None))


class OpsRecord(SkillModel):
    record_id: str
    brand_id: str
    label: str
    value: float | None
    supplier_cost: float | None = None


class ViewInput(SkillModel):
    scope: ScopeRef
    viewer: Literal["client", "team"]
    records: tuple[OpsRecord, ...]
    decision_actions: tuple[str, ...] = ()
    prior_sha256: str | None


def operational_views(rt: StepRuntime, inp: ViewInput) -> HandlerResult:
    """V4C26: a client never sees supplier costs or other brands; scope applied before aggregation; real decision
    actions audited (recorded, not executed)."""
    rt.use_tool("approved KPI dashboard")
    rt.use_tool("review and recommendation queue")
    in_scope = [r for r in inp.records if r.brand_id == inp.scope.brand_id]  # scoped before any aggregation
    rows: list[dict[str, Any]] = [{"record_id": r.record_id, "label": r.label, "value": r.value,
                                   **({} if inp.viewer == "client" else {"supplier_cost": r.supplier_cost})}
                                  for r in sorted(in_scope, key=lambda x: x.record_id)]
    known = [r.value for r in in_scope if r.value is not None]
    rows.append({"aggregate": "total", "value": sum(known) if known else None, "inputs": len(in_scope),
                 "missing": len(in_scope) - len(known), "scoped_before_aggregation": True})
    rows += [{"audit": a, "decision": "AUDITED_REVIEW_ONLY", "executed": False} for a in inp.decision_actions]
    dropped = len(inp.records) - len(in_scope)
    return _done(_ev("W33", 2, "V4C26", rows, [f"{dropped} other-brand record(s) excluded"] if dropped else [], [],
                     inp.prior_sha256))


class OptimizationCandidate(SkillModel):
    candidate_id: str
    baseline_units: float
    candidate_units: float
    independent_regression: Literal["PASS", "FAIL"] | None
    regression_run_by: str | None = None
    proposed_by: str


class OptimizationInput(SkillModel):
    scope: ScopeRef
    candidates: tuple[OptimizationCandidate, ...]
    prior_sha256: str | None


def consumption_optimization(rt: StepRuntime, inp: OptimizationInput) -> HandlerResult:
    """V4C27: promotion only after an independent regression pass; a failed experiment is reverted (proposals)."""
    rt.use_tool("experiment evidence")
    rt.use_tool("change proposal")
    rows: list[dict[str, Any]] = []
    holds: list[str] = []
    for c in sorted(inp.candidates, key=lambda x: x.candidate_id):
        independent = c.regression_run_by is not None and c.regression_run_by != c.proposed_by
        if c.independent_regression == "FAIL":
            d = "REVERT_PROPOSED"
        elif c.independent_regression == "PASS" and independent:
            d = "PROMOTION_PROPOSED"
        else:
            d = "HELD_NO_INDEPENDENT_REGRESSION"
            holds.append(f"{c.candidate_id}: no independent regression pass")
        saving = (round(1 - c.candidate_units / c.baseline_units, 4) if c.baseline_units > 0 else None)
        rows.append({"candidate_id": c.candidate_id, "decision": d, "estimated_saving_ratio": saving,
                     "promoted": False})
    return _done(_ev("W33", 3, "V4C27", rows, [], holds, inp.prior_sha256))


# ==== W34 (production-gated: preparation only) =======================================================
ID_RE = re.compile(r"^(T\d{2}|W\d{2}|A\d{2}|C\d{3}|O\d{2}|V4C\d{2}|ADR-\d{4})$")


class InheritedDecision(SkillModel):
    decision_id: str
    mapped_to: tuple[str, ...]
    changed: bool = False
    change_record: str | None = None
    rollback_tested: bool | None = None


class ClosureInput(SkillModel):
    scope: ScopeRef
    known_ids: tuple[str, ...]  # registry/task ids from the pinned registry (filled by the builder)
    decisions: tuple[InheritedDecision, ...]


def decision_closure(rt: StepRuntime, inp: ClosureInput) -> HandlerResult:
    """V4C30 (T49): every inherited decision mapped, no orphan ids, no silent changes, rollback tested.
    Prepared evidence only; T49 acceptance stays with an independent human."""
    rt.use_tool("agent capability registry")
    rt.use_tool("workflow state")
    known = set(inp.known_ids)
    rows: list[dict[str, Any]] = []
    findings: list[str] = []
    for d in sorted(inp.decisions, key=lambda x: x.decision_id):
        orphans = [m for m in d.mapped_to if m not in known or not ID_RE.fullmatch(m)]
        problems = (["unmapped"] if not d.mapped_to else []) + ([f"orphan ids {orphans}"] if orphans else []) + (
            ["silent change (no change record)"] if d.changed and not d.change_record else []) + (
            ["rollback not tested"] if d.rollback_tested is not True else [])
        findings += [f"{d.decision_id}: {p}" for p in problems]
        rows.append({"decision_id": d.decision_id, "closed_in_preparation": not problems, "problems": problems})
    if not inp.decisions:
        findings.append("no inherited decision supplied: T49 closure cannot be prepared")
    holds = ["T49 acceptance: PENDING independent human review"]
    return _done(_ev("W34", 1, "V4C30", rows, findings, holds, None))


GATES = ("T19", "T47", "T50", "T51")
GATE_STEP = {"T19": 2, "T47": 3, "T50": 4, "T51": 5}


class EvidenceRef(SkillModel):
    item: str
    ref: str | None
    kind: Literal["staging_actual", "native_receipt", "manual", "synthetic"]
    synthetic: bool


class GateInput(SkillModel):
    scope: ScopeRef
    gate: Literal["T19", "T47", "T50", "T51"]
    checklist: tuple[str, ...]
    evidence: tuple[EvidenceRef, ...] = ()
    prior_sha256: str | None


def mission72_gate(rt: StepRuntime, inp: GateInput) -> HandlerResult:
    """V4C28 (T19/T47/T50/T51): checklist preparation. Synthetic evidence is rejected; no item is ever accepted
    here; the gate is never passed, no release is authorized and no live label is set."""
    rt.use_tool("audit logs")
    rt.use_tool("read-only trace review")
    by: dict[str, list[EvidenceRef]] = {}
    for e in inp.evidence:
        by.setdefault(e.item, []).append(e)
    rows: list[dict[str, Any]] = []
    findings: list[str] = []
    for item in inp.checklist:
        refs = by.get(item, [])
        real = [e for e in refs if not e.synthetic and e.kind != "synthetic" and e.ref]
        fake = [e for e in refs if e.synthetic or e.kind == "synthetic"]
        st = "CANDIDATE_PENDING_INDEPENDENT_REVIEW" if real else "REJECTED_SYNTHETIC" if fake else "PENDING"
        if st != "CANDIDATE_PENDING_INDEPENDENT_REVIEW":
            findings.append(f"{inp.gate} {item}: {st}")
        rows.append({"gate": inp.gate, "item": item, "status": st, "accepted": False})
    unknown = sorted(set(by) - set(inp.checklist))
    if unknown:
        findings.append(f"evidence for unknown checklist item(s) {unknown} ignored")
    rows.append({"gate": inp.gate, "gate_status": "PENDING", "release_authorized": False, "live_label": False})
    holds = [f"{inp.gate}: PENDING independent human gate (never passed by an agent)"]
    return _done(_ev("W34", GATE_STEP[inp.gate], "V4C28", rows, findings, holds, inp.prior_sha256))


class CommercialGate(SkillModel):
    gate_id: str
    status: Literal["VERIFIED", "PENDING", "HELD", "FAILED"]
    evidence_synthetic: bool


class BetaInput(SkillModel):
    scope: ScopeRef
    commercial_gates: tuple[CommercialGate, ...]
    authorized_client_scopes: tuple[str, ...] = ()
    requested_client_scopes: tuple[str, ...] = ()
    prior_sha256: str | None


def commercial_beta(rt: StepRuntime, inp: BetaInput) -> HandlerResult:
    """V4C29 (T48): no public billing before every commercial gate; only authorized client scope. Never certifies."""
    rt.use_tool("audit logs")
    open_ = [g.gate_id for g in inp.commercial_gates if g.status != "VERIFIED" or g.evidence_synthetic]
    outside = sorted(set(inp.requested_client_scopes) - set(inp.authorized_client_scopes))
    rows = [{"gate_id": g.gate_id, "status": g.status if not g.evidence_synthetic else "REJECTED_SYNTHETIC"}
            for g in sorted(inp.commercial_gates, key=lambda x: x.gate_id)]
    rows.append({"public_billing": False, "certified": False, "client_scopes_held": outside})
    findings = ([f"commercial gate(s) not verified: {open_}"] if open_ else []) + (
        [f"client scope(s) outside authorization held: {outside}"] if outside else [])
    if not inp.commercial_gates:
        findings.append("no commercial gate evidence: T48 cannot be prepared")
    holds = ["T48: PENDING independent human gate; public billing stays OFF"]
    return _done(_ev("W34", 6, "V4C29", rows, findings, holds, inp.prior_sha256))


def _t(name: str) -> str:
    return f"test_cb_b6f_commercial::{name}"


def _impl(role: str, cap: str, wf: str, inp: type[SkillModel], fn: Any, tools: set[str], test: str) -> Implementation:
    return Implementation(role, cap, frozenset({wf}), inp, Evidence, frozenset(tools), fn, (_t(test),),
                          "1.0.0-sandbox", uses_provider=False)


B6F_COMMERCIAL_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    _impl("A02", "V4C19", "W31", EntitlementInput, plan_entitlements, {"approved plan registry", "scenario calculator"},
          "test_w31_s1_cap_per_request_expiry_grace_and_pending_owner"),
    _impl("A45", "V4C20", "W31", WebhookInput, webhook_boundary, {"telemetry"},
          "test_w31_s2_unsigned_duplicate_replay_rejected_pending_never_mints"),
    _impl("A44", "V4C21", "W31", InvoiceInput, invoice_lifecycle, {"audit logs", "read-only trace review"},
          "test_w31_s3_invoice_immutable_scoped_lifecycle_deterministic"),
    _impl("A02", "V4C22", "W32", OnboardingInput, self_service_onboarding, {"planning board", "approved plan registry"},
          "test_w32_s1_config_only_restricted_held_no_auto_publish"),
    _impl("A46", "V4C23", "W32", IsolationInput, tenant_isolation, {"IAM grant metadata", "security audit console"},
          "test_w32_s2_cross_tenant_revocation_and_fairness"),
    _impl("A46", "V4C24", "W32", PrivacyInput, privacy_portability, {"security audit console"},
          "test_w32_s3_no_cross_client_export_legal_hold_rights"),
    _impl("A04", "V4C25", "W33", CockpitInput, founder_cockpit, {"read-only evidence", "review requests"},
          "test_w33_s1_unknown_not_green_private_hidden_actions_gated"),
    _impl("A37", "V4C26", "W33", ViewInput, operational_views,
          {"approved KPI dashboard", "review and recommendation queue"},
          "test_w33_s2_client_view_hides_costs_and_other_brands"),
    _impl("A40", "V4C27", "W33", OptimizationInput, consumption_optimization,
          {"experiment evidence", "change proposal"}, "test_w33_s3_independent_regression_before_promotion"),
    _impl("A03", "V4C30", "W34", ClosureInput, decision_closure, {"agent capability registry", "workflow state"},
          "test_w34_s1_t49_orphans_silent_changes_rollback"),
    _impl("A44", "V4C28", "W34", GateInput, mission72_gate, {"audit logs", "read-only trace review"},
          "test_w34_gates_synthetic_rejected_never_passed"),
    _impl("A44", "V4C29", "W34", BetaInput, commercial_beta, {"audit logs"},
          "test_w34_s6_t48_no_public_billing"),
)

__all__ = ["B6F_COMMERCIAL_IMPLEMENTATIONS", "Evidence", "OwnerConfig", "GATES", "GATE_STEP"]
