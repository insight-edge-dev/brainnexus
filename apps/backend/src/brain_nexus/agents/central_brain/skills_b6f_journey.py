"""Sandbox implementations for W13 "Organic SEO diagnostics and earned authority" and W15 "Audience journey and
CTA activation" (Batch 6 lane F).

Website scope is HOLD: every step here is analysis or preparation over caller-supplied records (owned-site audit
exports, Search Console exports, manual or explicitly synthetic observations). Nothing is fetched, crawled, rank
checked, deployed to a site, sent as outreach, tagged live, scheduled or published. Publishing (W15 step 6, A29) is
prepare-only through the idempotency store (route/CTA reference lock; never the publishing adapter). Every output is
an ``Evidence`` record (sealed, chained by ``prior_sha256``, ``synthetic: true``) for an independent human.

| WF | Step | Role | Capability | Output (spec wording) |
|---|---|---|---|---|
| W13 | 1 | A23 | C064 Search keyword cluster | Opportunity cluster |
| W13 | 2 | A24 | C068 Crawlability and indexability | Issue backlog with evidence |
| W13 | 3 | A25 | C070 Internal links and breadcrumbs | Change plan |
| W13 | 4 | A26 | C077 Earned editorial references | Earned authority plan |
| W13 | 5 | A41 | O41 Chief Compliance (W13 variant) | Approved action scope |
| W13 | 6 | A38 | C079 Search Console reporting | Follow-up evaluation |
| W15 | 1 | A33 | C043 Audience path design | Journey map |
| W15 | 2 | A34 | C013 Commercial intent mapping | CTA intent record |
| W15 | 3 | A35 | C121 CTA button and form QA | CTA/destination QA pack |
| W15 | 4 | A41 | O41 Chief Compliance (W15 variant) | Approved CTA version |
| W15 | 5 | A36 | C122 Cross-platform link tagging | Measurement plan |
| W15 | 6 | A29 | C040 Distribution scheduling (W15 prepare-only variant) | Verified route and CTA reference |
| W15 | 7 | A38 | C127 First-party content interaction (W15 variant) | Funnel evidence |
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from typing import Any, Literal
from urllib.parse import urlsplit

from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_analytics import ScopeRef
from brain_nexus.agents.central_brain.skills_b6f_commercial import Evidence, _done, _ev

STOP = frozenset({"a", "an", "and", "the", "of", "for", "to", "in", "on", "with", "how", "what", "is", "vs", "best"})
Source = Literal["search_console_export", "owned_site_audit_export", "manual", "synthetic"]


def _tokens(s: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", s.lower()) if t not in STOP]


# ==== W13 ===========================================================================================
class QueryRow(SkillModel):
    query: str
    impressions: int | None = None
    clicks: int | None = None
    avg_position: float | None = None
    definition: str  # the source's metric definition (e.g. "GSC web search, all countries, 28d")
    source: Source


class ClusterInput(SkillModel):
    scope: ScopeRef
    queries: tuple[QueryRow, ...]


def keyword_cluster(rt: StepRuntime, inp: ClusterInput) -> HandlerResult:
    """C064: opportunity clusters keyed by the most shared token; source definitions preserved (one cluster per
    definition); average position stays source-defined, never a universal rank claim."""
    rt.use_tool("query taxonomy")
    rt.use_tool("source register")
    df = Counter(t for q in inp.queries for t in set(_tokens(q.query)))
    groups: dict[tuple[str, str], list[QueryRow]] = {}
    for q in inp.queries:
        toks = _tokens(q.query)
        key = min(toks, key=lambda t: (-df[t], t)) if toks else "(empty)"
        groups.setdefault((key, q.definition), []).append(q)
    rows: list[dict[str, Any]] = []
    for (key, definition), qs in sorted(groups.items()):
        imp = [q.impressions for q in qs]
        rows.append({"cluster_key": key, "definition": definition, "queries": sorted(q.query for q in qs),
                     "impressions": sum(i for i in imp if i is not None) if all(i is not None for i in imp) else None,
                     "sources": sorted({q.source for q in qs}), "rank_claim": None,
                     "position_note": "source-defined average position only; no universal rank claim"})
    defs = sorted({q.definition for q in inp.queries})
    findings = [f"{len(defs)} metric definitions kept separate (never merged): {defs}"] if len(defs) > 1 else []
    if any(r["impressions"] is None for r in rows):
        findings.append("some clusters have unknown impressions (kept unknown, never zero)")
    holds = [] if inp.queries else ["no authorized search data: no opportunity cluster"]
    return _done(_ev("W13", 1, "C064", rows, findings, holds, None))


class PageAudit(SkillModel):
    url: str
    owned: bool
    status_code: int | None = None
    robots_allowed: bool | None = None
    noindex: bool = False
    canonical: str | None = None
    in_sitemap: bool | None = None
    source: Source


class CrawlInput(SkillModel):
    scope: ScopeRef
    pages: tuple[PageAudit, ...]
    prior_sha256: str | None


def crawl_indexability(rt: StepRuntime, inp: CrawlInput) -> HandlerResult:
    """C068: issue backlog from owned-site audit records only; third-party pages are excluded (no unauthorized
    automated checks). Nothing is crawled or fetched here."""
    rt.use_tool("sitemap and crawl diagnostics")
    rows: list[dict[str, Any]] = []
    excluded = []
    for p in sorted(inp.pages, key=lambda x: x.url):
        if not p.owned:
            excluded.append(p.url)
            continue
        issues: list[str] = []
        if p.status_code is None:
            issues.append("UNKNOWN: HTTP status not observed")
        elif p.status_code >= 400:
            issues.append(f"not indexable: HTTP {p.status_code}")
        if p.robots_allowed is False:
            issues.append("blocked by robots.txt")
        if p.noindex:
            issues.append("noindex directive")
        if p.canonical and p.canonical.rstrip("/") != p.url.rstrip("/"):
            issues.append(f"canonical points to {p.canonical}")
        if p.in_sitemap is False and not p.noindex:
            issues.append("indexable page missing from the XML sitemap")
        rows.append({"url": p.url, "issues": issues, "evidence_source": p.source,
                     "indexable": not any(i.startswith(("not indexable", "blocked", "noindex")) for i in issues)})
    findings = [f"{r['url']}: {i}" for r in rows for i in r["issues"]]
    if excluded:
        findings.append(f"{len(excluded)} third-party page(s) excluded: no unauthorized third-party checks")
    return _done(_ev("W13", 2, "C068", rows, findings, [], inp.prior_sha256))


class PageLinks(SkillModel):
    url: str
    title: str
    cluster_key: str
    inbound_internal_links: int
    breadcrumb: bool


class NewPageRequest(SkillModel):
    cluster_key: str
    title: str


class LinkPlanInput(SkillModel):
    scope: ScopeRef
    pages: tuple[PageLinks, ...]
    non_indexable: tuple[str, ...] = ()  # from step 2 (builder)
    new_page_requests: tuple[NewPageRequest, ...] = ()
    prior_sha256: str | None


def _stuffed(title: str) -> bool:
    c = Counter(_tokens(title))
    return bool(c) and max(c.values()) >= 3


def internal_link_plan(rt: StepRuntime, inp: LinkPlanInput) -> HandlerResult:
    """C070: change plan (proposals only, nothing deployed): orphans linked from their cluster hub, missing
    breadcrumbs, duplicate titles consolidated; no thin duplicate page and no keyword-stuffed title."""
    rt.use_tool("owned content inventory")
    rt.use_tool("metadata and internal-link planner")
    pages = [p for p in inp.pages if p.url not in set(inp.non_indexable)]
    by_cluster: dict[str, list[PageLinks]] = {}
    for p in pages:
        by_cluster.setdefault(p.cluster_key, []).append(p)
    rows: list[dict[str, Any]] = []
    for key, ps in sorted(by_cluster.items()):
        hub = min(ps, key=lambda x: (-x.inbound_internal_links, x.url))
        for p in sorted(ps, key=lambda x: x.url):
            if p.inbound_internal_links == 0 and p is not hub:
                rows.append({"change": "add_internal_link", "from": hub.url, "to": p.url, "anchor": p.title})
            if not p.breadcrumb:
                rows.append({"change": "add_breadcrumb", "url": p.url})
        titles = Counter(p.title.strip().lower() for p in ps)
        for t, n in sorted(titles.items()):
            if n > 1:
                rows.append({"change": "consolidate_duplicates", "cluster_key": key, "title": t,
                             "urls": sorted(p.url for p in ps if p.title.strip().lower() == t)})
    for r in inp.new_page_requests:
        d = ("REFUSED_KEYWORD_STUFFING" if _stuffed(r.title) else "REFUSED_DUPLICATE_CONSOLIDATE"
             if r.cluster_key in by_cluster else "NEW_PAGE_PROPOSED")
        rows.append({"change": "new_page_request", "cluster_key": r.cluster_key, "decision": d})
    findings = [f"{len(inp.pages) - len(pages)} non-indexable page(s) left out of the plan"] if len(pages) < len(
        inp.pages) else []
    for r in rows:
        r["applied"] = False
    return _done(_ev("W13", 3, "C070", rows, findings, [], inp.prior_sha256))


RefKind = Literal["editorial", "resource_page", "paid_link", "link_exchange", "link_scheme", "fake_review",
                  "mass_outreach", "traffic_purchase"]
FORBIDDEN_REFS = frozenset({"paid_link", "link_exchange", "link_scheme", "fake_review", "mass_outreach",
                            "traffic_purchase"})


class ReferenceCandidate(SkillModel):
    candidate_id: str
    target: str
    kind: RefKind
    in_approved_catalog: bool = False


class AuthorityInput(SkillModel):
    scope: ScopeRef
    candidates: tuple[ReferenceCandidate, ...]
    prior_sha256: str | None


def earned_authority(rt: StepRuntime, inp: AuthorityInput) -> HandlerResult:
    """C077: earned authority plan: editorial/resource references from the approved catalog become outreach
    *drafts* (never sent); paid links, schemes, fake reviews, mass outreach and traffic purchase are refused."""
    rt.use_tool("approved reference catalog")
    rt.use_tool("outreach drafts")
    rows: list[dict[str, Any]] = []
    for c in sorted(inp.candidates, key=lambda x: x.candidate_id):
        d = ("REFUSED_POLICY" if c.kind in FORBIDDEN_REFS else "OUTREACH_DRAFT" if c.in_approved_catalog
             else "HELD_NOT_IN_APPROVED_CATALOG")
        rows.append({"candidate_id": c.candidate_id, "kind": c.kind, "decision": d, "sent": False})
    refused = [r["candidate_id"] for r in rows if r["decision"] == "REFUSED_POLICY"]
    rows.append({"outreach_sent": 0, "mentions_verified": 0})
    return _done(_ev("W13", 4, "C077", rows, [f"refused (policy): {refused}"] if refused else [], [],
                     inp.prior_sha256))


ACTION_KINDS = Literal["analysis", "change_proposal", "outreach_draft", "deploy_to_site", "publish",
                       "buy_traffic", "bot_traffic", "policy_circumvention"]


class RequestedAction(SkillModel):
    action_id: str
    kind: ACTION_KINDS


class ScopeInput(SkillModel):
    scope: ScopeRef
    actions: tuple[RequestedAction, ...]
    prior_sha256: str | None


def seo_action_scope(rt: StepRuntime, inp: ScopeInput) -> HandlerResult:
    """O41 (W13): approved action scope proposal. Artificial traffic and policy circumvention are refused; deploying
    or publishing to a site is HELD (website scope HOLD); analysis and proposals await an independent human."""
    rt.use_tool("policy registry")
    rt.use_tool("hold and approval system")
    rows: list[dict[str, Any]] = []
    holds: list[str] = []
    for a in sorted(inp.actions, key=lambda x: x.action_id):
        if a.kind in ("buy_traffic", "bot_traffic", "policy_circumvention"):
            d = "REFUSED_ARTIFICIAL_TRAFFIC_OR_CIRCUMVENTION"
        elif a.kind in ("deploy_to_site", "publish"):
            d = "HELD_WEBSITE_SCOPE"
            holds.append(f"{a.action_id}: website scope HOLD (nothing deployed or published)")
        else:
            d = "IN_SCOPE_PENDING_HUMAN"
        rows.append({"action_id": a.action_id, "kind": a.kind, "decision": d, "approved": False})
    holds.append("approved action scope needs an independent human decision")
    return _done(_ev("W13", 5, "O41", rows, [], holds, inp.prior_sha256))


class GscRow(SkillModel):
    key: str
    window: Literal["before", "after"]
    clicks: int | None = None
    impressions: int | None = None
    source: Source


class FollowUpInput(SkillModel):
    scope: ScopeRef
    rows: tuple[GscRow, ...]
    design: Literal["none", "pre_post", "controlled"] = "none"
    prior_sha256: str | None


def search_console_followup(rt: StepRuntime, inp: FollowUpInput) -> HandlerResult:
    """C079: follow-up evaluation from recorded Search Console exports. Missing windows stay UNKNOWN; no causal
    claim unless the design supports it (controlled), and even then only as a reviewed proposal."""
    rt.use_tool("schema validation")
    rt.use_tool("time-series store")
    by: dict[str, dict[str, GscRow]] = {}
    for r in inp.rows:
        by.setdefault(r.key, {})[r.window] = r
    rows: list[dict[str, Any]] = []
    for k, w in sorted(by.items()):
        b, a = w.get("before"), w.get("after")
        known = b is not None and a is not None and b.clicks is not None and a.clicks is not None
        rows.append({"key": k, "clicks_delta": (a.clicks - b.clicks) if known else None,  # type: ignore[operator,union-attr]
                     "status": "MEASURED" if known else "UNKNOWN",
                     "synthetic_input": any(x.source == "synthetic" for x in w.values())})
    causal = inp.design == "controlled"
    rows.append({"design": inp.design, "causal_claim_allowed": causal})
    findings = [] if causal else ["observational follow-up only: no causal claim (design does not support it)"]
    findings += [f"{r['key']}: UNKNOWN" for r in rows if r.get("status") == "UNKNOWN"]
    return _done(_ev("W13", 6, "C079", rows, findings, [] if inp.rows else ["no Search Console export recorded"],
                     inp.prior_sha256))


# ==== W15 ===========================================================================================
class Stage(SkillModel):
    stage_id: str
    asset_ref: str
    next_stage_ids: tuple[str, ...] = ()
    requires_signup_to_continue: bool = False
    exit_available: bool = True
    commercial: bool = False
    disclosed: bool = False
    uses_identity_inference: bool = False


class JourneyInput(SkillModel):
    scope: ScopeRef
    stages: tuple[Stage, ...]


def audience_path(rt: StepRuntime, inp: JourneyInput) -> HandlerResult:
    """C043: journey map; stages with forced lock-in, a hidden commercial relationship or identity inference are
    removed (and the links to them dropped)."""
    rt.use_tool("journey map")
    bad: dict[str, str] = {}
    for s in inp.stages:
        if s.requires_signup_to_continue or not s.exit_available:
            bad[s.stage_id] = "forced lock-in"
        elif s.commercial and not s.disclosed:
            bad[s.stage_id] = "hidden commercial relationship"
        elif s.uses_identity_inference:
            bad[s.stage_id] = "audience identity inference"
    rows = [{"stage_id": s.stage_id, "asset_ref": s.asset_ref,
             "next": [n for n in s.next_stage_ids if n not in bad], "commercial": s.commercial}
            for s in sorted(inp.stages, key=lambda x: x.stage_id) if s.stage_id not in bad]
    findings = [f"{k}: removed ({v})" for k, v in sorted(bad.items())]
    return _done(_ev("W15", 1, "C043", rows, findings, [] if rows else ["no acceptable journey stage"], None))


Intent = Literal["informational", "navigational", "commercial"]


class CtaIntent(SkillModel):
    cta_id: str
    stage_id: str
    destination_id: str
    destination_intent: Intent


class IntentInput(SkillModel):
    scope: ScopeRef
    asset_intent: Intent
    stage_ids: tuple[str, ...]  # accepted stages from step 1 (builder)
    eligible_destinations: tuple[str, ...]  # eligible destination registry (builder)
    ctas: tuple[CtaIntent, ...]
    prior_sha256: str | None


def commercial_intent(rt: StepRuntime, inp: IntentInput) -> HandlerResult:
    """C013: CTA intent record; informational assets never get a commercial CTA; destinations must be eligible."""
    rt.use_tool("CTA objective map")
    rt.use_tool("eligible destination registry")
    rows: list[dict[str, Any]] = []
    for c in sorted(inp.ctas, key=lambda x: x.cta_id):
        if c.stage_id not in inp.stage_ids:
            d = "REFUSED_STAGE_REMOVED"
        elif c.destination_id not in inp.eligible_destinations:
            d = "REFUSED_INELIGIBLE_DESTINATION"
        elif inp.asset_intent == "informational" and c.destination_intent == "commercial":
            d = "HELD_INTENT_MISMATCH"
        else:
            d = "INTENT_MATCHED"
        rows.append({"cta_id": c.cta_id, "destination_id": c.destination_id, "decision": d})
    holds = [f"{r['cta_id']}: informational asset vs commercial destination" for r in rows
             if r["decision"] == "HELD_INTENT_MISMATCH"]
    return _done(_ev("W15", 2, "C013", rows, [], holds, inp.prior_sha256))


DECEPTIVE = re.compile(r"\b(guaranteed?|100\s?%|risk[- ]free|act now|limited time only|miracle|get rich)\b", re.I)
SENSITIVE_FIELDS = frozenset({"password", "card_number", "cvv", "aadhaar", "ssn", "pan", "bank_account", "otp"})


class CtaSpec(SkillModel):
    cta_id: str
    label: str
    url: str
    form_fields: tuple[str, ...] = ()


class QaInput(SkillModel):
    scope: ScopeRef
    matched_cta_ids: tuple[str, ...]  # INTENT_MATCHED from step 2 (builder)
    allowed_hosts: tuple[str, ...]  # eligible destination registry hosts (builder)
    ctas: tuple[CtaSpec, ...]
    prior_sha256: str | None


def cta_form_qa(rt: StepRuntime, inp: QaInput) -> HandlerResult:
    """C121: CTA/destination QA pack: https + registered host (syntax only; nothing fetched), no deceptive promise,
    no sensitive form field."""
    rt.use_tool("link validator")
    rows: list[dict[str, Any]] = []
    for c in sorted(inp.ctas, key=lambda x: x.cta_id):
        u = urlsplit(c.url)
        problems = ([] if c.cta_id in inp.matched_cta_ids else ["intent not matched in step 2"]) + (
            [] if u.scheme == "https" else ["not https"]) + (
            [] if (u.hostname or "") in inp.allowed_hosts else [f"host {u.hostname!r} not in the destination registry"]) + (
            [f"deceptive wording {m.group(0)!r}"] if (m := DECEPTIVE.search(c.label)) else []) + (
            [f"sensitive form field(s) {sorted(set(c.form_fields) & SENSITIVE_FIELDS)}"]
            if set(c.form_fields) & SENSITIVE_FIELDS else [])
        rows.append({"cta_id": c.cta_id, "url": c.url, "qa": "PASS" if not problems else "FAIL", "problems": problems,
                     "fetched": False})
    return _done(_ev("W15", 3, "C121", rows, [f"{r['cta_id']}: {p}" for r in rows for p in r["problems"]], [],
                     inp.prior_sha256))


class CtaApprovalItem(SkillModel):
    cta_id: str
    qa: Literal["PASS", "FAIL"]
    regulated_destination: bool = False
    destination_verified: bool = False


class CtaApprovalInput(SkillModel):
    scope: ScopeRef
    items: tuple[CtaApprovalItem, ...]
    prior_sha256: str | None


def cta_compliance(rt: StepRuntime, inp: CtaApprovalInput) -> HandlerResult:
    """O41 (W15): approved CTA version proposal; regulated destinations need a qualified human; nothing is promoted
    until the destination is verified."""
    rt.use_tool("policy registry")
    rt.use_tool("hold and approval system")
    rows: list[dict[str, Any]] = []
    holds: list[str] = []
    for i in sorted(inp.items, key=lambda x: x.cta_id):
        if i.qa != "PASS":
            d = "REFUSED_QA_FAILED"
        elif not i.destination_verified:
            d = "HELD_UNVERIFIED_DESTINATION"
            holds.append(f"{i.cta_id}: no promotion until the destination is verified")
        elif i.regulated_destination:
            d = "HELD_QUALIFIED_HUMAN"
            holds.append(f"{i.cta_id}: regulated destination needs qualified human approval")
        else:
            d = "APPROVAL_PROPOSED"
        rows.append({"cta_id": i.cta_id, "decision": d, "approved": False})
    return _done(_ev("W15", 4, "O41", rows, [], holds, inp.prior_sha256))


CAMPAIGN_KEYS = frozenset({"source", "medium", "campaign", "content", "term"})


class TagRequest(SkillModel):
    cta_id: str
    params: tuple[str, ...]


class MeasurementInput(SkillModel):
    scope: ScopeRef
    proposed_cta_ids: tuple[str, ...]  # APPROVAL_PROPOSED from step 4 (builder)
    consent_basis: str | None  # from the consent registry (builder); None = no basis
    tags: tuple[TagRequest, ...]
    prior_sha256: str | None


def link_tagging(rt: StepRuntime, inp: MeasurementInput) -> HandlerResult:
    """C122: measurement plan with campaign-level tags only; any user/device/cross-platform identifier is refused;
    no consent basis -> HELD. Nothing is tagged live."""
    rt.use_tool("consent registry")
    rows: list[dict[str, Any]] = []
    for t in sorted(inp.tags, key=lambda x: x.cta_id):
        bad = sorted(set(t.params) - CAMPAIGN_KEYS)
        rows.append({"cta_id": t.cta_id, "params": sorted(set(t.params) & CAMPAIGN_KEYS), "refused_params": bad,
                     "decision": "PLANNED" if t.cta_id in inp.proposed_cta_ids else "REFUSED_CTA_NOT_PROPOSED",
                     "live": False})
    findings = [f"{r['cta_id']}: refused identifier params {r['refused_params']} (no persistent identity tracking)"
                for r in rows if r["refused_params"]]
    holds = [] if inp.consent_basis else ["no consent basis recorded: measurement plan held"]
    return _done(_ev("W15", 5, "C122", rows, findings, holds, inp.prior_sha256))


class RouteInput(SkillModel):
    scope: ScopeRef
    cta_id: str | None  # the approved-candidate CTA (builder); None = no CTA justified
    url: str | None
    platform: str
    platform_links_allowed: bool | None  # platform link rules (builder); None = unknown
    prior_sha256: str | None


def route_reference(rt: StepRuntime, inp: RouteInput) -> HandlerResult:
    """C040 (W15, prepare-only): verified route and CTA reference locked in the idempotency store. Never the
    publishing adapter, never a submission or schedule."""
    rt.use_tool("idempotency store")
    holds: list[str] = []
    if inp.cta_id is None or inp.url is None:
        row = {"decision": "NO_CTA", "reason": "no CTA justified: none attached"}
    elif inp.platform_links_allowed is None:
        row = {"decision": "HELD_LINK_RULES_UNKNOWN", "cta_id": inp.cta_id}
        holds.append(f"{inp.platform}: link rules unknown")
    elif not inp.platform_links_allowed:
        row = {"decision": "NO_CTA", "reason": f"{inp.platform} link rules do not allow a link"}
    else:
        key = hashlib.sha256(f"{inp.scope.tenant_id}|{inp.scope.brand_id}|{inp.platform}|{inp.cta_id}|{inp.url}"
                             .encode()).hexdigest()
        row = {"decision": "REFERENCE_LOCKED", "cta_id": inp.cta_id, "url": inp.url, "idempotency_key": key}
    row.update({"submitted": False, "scheduled": False})
    return _done(_ev("W15", 6, "C040", [row], [], holds, inp.prior_sha256))


class FunnelEvent(SkillModel):
    stage_id: str
    count: int | None
    source: Source


class FunnelInput(SkillModel):
    scope: ScopeRef
    stage_order: tuple[str, ...]
    events: tuple[FunnelEvent, ...]
    prior_sha256: str | None


def funnel_evidence(rt: StepRuntime, inp: FunnelInput) -> HandlerResult:
    """C127 (W15): funnel evidence from recorded first-party counts; missing tracking stays UNKNOWN; step ratios
    only where both counts are known; no causation claimed."""
    rt.use_tool("schema validation")
    counts = {e.stage_id: e.count for e in inp.events}
    rows: list[dict[str, Any]] = []
    prev: int | None = None
    for i, s in enumerate(inp.stage_order):
        c = counts.get(s)
        ratio = round(c / prev, 4) if (i and c is not None and prev) else None
        rows.append({"stage_id": s, "count": c, "status": "RECORDED" if c is not None else "UNKNOWN",
                     "ratio_from_previous": ratio})
        prev = c
    rows.append({"causal_claim": False})
    findings = [f"{r['stage_id']}: tracking missing (UNKNOWN)" for r in rows if r.get("status") == "UNKNOWN"]
    return _done(_ev("W15", 7, "C127", rows, findings, [], inp.prior_sha256))


def _t(name: str) -> str:
    return f"test_cb_b6f_journey::{name}"


def _impl(role: str, cap: str, wf: str, inp: type[SkillModel], fn: Any, tools: set[str], test: str,
          platform: str) -> Implementation:
    return Implementation(role, cap, frozenset({wf}), inp, Evidence, frozenset(tools), fn, (_t(test),),
                          "1.0.0-sandbox", platforms=frozenset({platform}), uses_provider=False)


GS, OW, XP, SO = "Google / Search", "Own Website / First-party", "Cross-platform", "Shared operations"
B6F_JOURNEY_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    _impl("A23", "C064", "W13", ClusterInput, keyword_cluster, {"query taxonomy", "source register"},
          "test_w13_s1_clusters_keep_definitions_no_rank_claim", GS),
    _impl("A24", "C068", "W13", CrawlInput, crawl_indexability, {"sitemap and crawl diagnostics"},
          "test_w13_s2_backlog_owned_only_no_third_party_checks", GS),
    _impl("A25", "C070", "W13", LinkPlanInput, internal_link_plan,
          {"owned content inventory", "metadata and internal-link planner"},
          "test_w13_s3_change_plan_no_thin_duplicates_or_stuffing", GS),
    _impl("A26", "C077", "W13", AuthorityInput, earned_authority, {"approved reference catalog", "outreach drafts"},
          "test_w13_s4_no_paid_links_schemes_or_mass_outreach", GS),
    _impl("A41", "O41", "W13", ScopeInput, seo_action_scope, {"policy registry", "hold and approval system"},
          "test_w13_s5_action_scope_refuses_artificial_traffic_holds_website", SO),
    _impl("A38", "C079", "W13", FollowUpInput, search_console_followup, {"schema validation", "time-series store"},
          "test_w13_s6_followup_unknown_kept_no_causal_claim", GS),
    _impl("A33", "C043", "W15", JourneyInput, audience_path, {"journey map"},
          "test_w15_s1_no_lock_in_hidden_commercial_or_identity_inference", XP),
    _impl("A34", "C013", "W15", IntentInput, commercial_intent, {"CTA objective map", "eligible destination registry"},
          "test_w15_s2_intent_mismatch_held_ineligible_refused", XP),
    _impl("A35", "C121", "W15", QaInput, cta_form_qa, {"link validator"},
          "test_w15_s3_qa_https_registry_deceptive_sensitive", OW),
    _impl("A41", "O41", "W15", CtaApprovalInput, cta_compliance, {"policy registry", "hold and approval system"},
          "test_w15_s4_regulated_and_unverified_held", SO),
    _impl("A36", "C122", "W15", MeasurementInput, link_tagging, {"consent registry"},
          "test_w15_s5_campaign_tags_only_consent_required", OW),
    _impl("A29", "C040", "W15", RouteInput, route_reference, {"idempotency store"},
          "test_w15_s6_route_reference_prepare_only", XP),
    _impl("A38", "C127", "W15", FunnelInput, funnel_evidence, {"schema validation"},
          "test_w15_s7_funnel_missing_tracking_unknown", OW),
)

__all__ = ["B6F_JOURNEY_IMPLEMENTATIONS"]
