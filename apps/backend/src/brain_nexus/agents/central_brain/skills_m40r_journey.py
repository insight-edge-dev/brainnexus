"""Mission 40 recovery S6B: journey and attribution format variants on W15 / W17 (sandbox, pre-T00).

Each capability is RC4-mapped to the workflow step its role owns (``roleMappings`` (role, capability, workflow);
``workflows[...].steps[i].owner``) and was implemented for another workflow only. It runs here only when the request's
format names it; every other format keeps the existing pins (W15 step 3 C121, W15 step 5 C122, W17 step 1 C125), so
default plans select the same capabilities.

Every variant is a *superset* of the pinned default at that step: it runs the default handler first (same checks, same
holds) and only adds rows, findings and holds, so it can never pass something the default would refuse. The output
model is the default's (``Evidence`` / ``EventAcceptance``), so the downstream steps consume it unchanged.

- W15 step 3, A35 C044 CTA copy and placement, format ``cta_copy_placement``: C121 QA + honest copy, disclosures,
  permitted surface, link clickability, explicit none.
- W15 step 5, A36 C125 Verified conversion ingestion, format ``conversion_ingestion``: C122 tags + verified
  first-party confirmation rules per proposed CTA.
- W15 step 5, A36 C126 Attribution journey and privacy, format ``attribution_privacy``: C122 tags + journey path
  coverage, aggregate-only, opt-out, retention.
- W17 step 1, A36 C122 Cross-platform link tagging, format ``link_tag_validation``: C125 acceptance + tracking
  identifiers refused, unverifiable tags unlinked.

Facts come from the run only (request data already read by the default path, the accepted step-1 stages, brand-policy
disabled platforms and ACTIVE registry entries resolved in the requester's scope). Unknown facts fail closed (HOLD or
unlinked), never assumed. Nothing is placed, tagged live, ingested, published or fetched.
"""

from __future__ import annotations

import re
from typing import Any

from brain_nexus.agents.central_brain.b6f_params import CtaIntent, CtaSpec, FunnelEvent, Intent, TagRequest
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_analytics import ScopeRef, Window, seal
from brain_nexus.agents.central_brain.skills_attribution import (
    AcceptInput,
    Event,
    EventAcceptance,
    EventDecision,
    accept_events,
)
from brain_nexus.agents.central_brain.skills_b6f_commercial import Evidence, _done, _ev
from brain_nexus.agents.central_brain.skills_b6f_journey import MeasurementInput, QaInput, cta_form_qa, link_tagging
from brain_nexus.config.commercial_pending import PENDING_OWNER
from brain_nexus.publishing.platforms.descriptors import PlatformDenied, require_enabled

FORMAT_VARIANTS: dict[tuple[str, int], dict[str, str]] = {
    ("W15", 3): {"cta_copy_placement": "C044"},
    ("W15", 5): {"conversion_ingestion": "C125", "attribution_privacy": "C126"},
    ("W17", 1): {"link_tag_validation": "C122"},
}


def _platform_refusal(platform: str, disabled: tuple[str, ...]) -> str | None:
    """The single deny point (``require_enabled``) first, then the brand policy."""
    try:
        require_enabled(platform)
    except PlatformDenied as e:
        return f"{platform or 'no platform'} refused ({e.code})"
    if platform in disabled:
        return f"{platform} is disabled by brand policy"
    return None


# ==== W15 step 3: A35 C044 CTA copy and placement =================================================================
AGGRESSIVE = re.compile(r"\b(hurry|last chance|only \d+ (?:left|remaining)|today only|ends (?:today|tonight|soon)|"
                        r"don'?t miss(?: out)?|before it'?s too late|while (?:stocks?|supplies) last|now or never)\b"
                        r"|!{2,}", re.I)
COMMERCIAL_WORDS = re.compile(r"\b(buy|order|purchase|shop|pay|checkout|book now|add to cart)\b", re.I)
INDUCEMENT = re.compile(r"\b(win|prize|bonus|cash ?back|gift card|discount|coupon|reward)\b|\d+\s?% off", re.I)
FEATURE_SURFACES = ("end_screen", "related_video", "profile_link")  # YouTube features gated by account eligibility


class CtaCopyInput(SkillModel):
    scope: ScopeRef
    matched_cta_ids: tuple[str, ...]  # INTENT_MATCHED from step 2 (builder, as for C121)
    allowed_hosts: tuple[str, ...]  # destination registry hosts (builder, as for C121)
    ctas: tuple[CtaSpec, ...]
    prior_sha256: str | None
    asset_intent: Intent
    cta_intents: tuple[CtaIntent, ...]  # request CTA intents (stage, destination intent)
    accepted_stage_ids: tuple[str, ...]  # step-1 journey stages that survived the C043 gates (builder)
    target_platform: str
    disabled_platforms: tuple[str, ...]  # brand policy (builder)
    links_allowed: bool | None  # ACTIVE link-rule entry for the target platform (builder); None = unknown


def _copy_problems(c: CtaSpec, intent: CtaIntent | None) -> list[str]:
    p: list[str] = []
    if m := AGGRESSIVE.search(c.label):
        p.append(f"aggressive or pressure wording {m.group(0)!r}")
    dest = intent.destination_intent if intent else None
    if dest != "commercial" and (m := COMMERCIAL_WORDS.search(c.label)):
        p.append(f"commercial wording {m.group(0)!r} on a {dest or 'unknown-intent'} CTA (misleading inducement)")
    if (m := INDUCEMENT.search(c.label)) and not c.disclosed:
        p.append(f"inducement {m.group(0)!r} without a disclosure")
    if dest == "commercial" and not c.disclosed:
        p.append("commercial CTA without a disclosure")
    if c.disclosure_required and not c.disclosed:
        p.append("required disclosure missing")
    return p


def _placement(c: CtaSpec, platform: str, refusal: str | None,
               links_allowed: bool | None) -> tuple[list[str], list[str]]:
    p: list[str] = []
    holds: list[str] = []
    if refusal is not None:
        return [f"target platform {refusal}: no CTA placement"], holds
    if platform == "youtube":
        if c.surface is None:
            p.append("no YouTube placement surface declared")
        elif c.surface == "end_screen" and c.video_format != "long":
            p.append("end screens are for long-form videos only" if c.video_format == "short"
                     else "video format unknown: end-screen placement not established")
        elif c.surface == "description" and c.video_format == "short":
            p.append("links in Shorts descriptions are not clickable (platform link limitation)")
        elif c.surface == "description" and c.video_format is None:
            holds.append(f"{c.cta_id}: video format unknown: description link clickability not established")
        if c.surface in FEATURE_SURFACES:
            if c.account_feature_eligible is None:
                holds.append(f"{c.cta_id}: account eligibility for {c.surface} not verified (no account connector)")
            elif not c.account_feature_eligible:
                p.append(f"account not eligible for {c.surface}")
    elif c.surface is not None:
        p.append(f"surface {c.surface!r} does not exist on {platform}")
    if links_allowed is False:
        p.append(f"links are not allowed on {platform} (ACTIVE link rule): no clickable CTA")
    elif links_allowed is None:
        holds.append(f"{c.cta_id}: link rules for {platform} unknown (no ACTIVE link rule): clickability not "
                     "established")
    return p, holds


def cta_copy_placement(rt: StepRuntime, inp: CtaCopyInput) -> HandlerResult:
    """C044: the C121 CTA/destination QA pack (run first, unchanged) plus copy and placement: no aggressive or
    pressure wording, no commercial wording or undisclosed inducement on a non-commercial CTA, disclosures present,
    a permitted surface on an enabled target platform (YouTube surface rules: Shorts link limitation, verified account
    eligibility for end screen / related video / profile link), link clickability from the ACTIVE link rule (unknown
    holds), and an explicit "no CTA" for stages without one. Nothing is placed (``applied: false``)."""
    base = cta_form_qa(rt, QaInput(scope=inp.scope, matched_cta_ids=inp.matched_cta_ids,
                                   allowed_hosts=inp.allowed_hosts, ctas=inp.ctas, prior_sha256=inp.prior_sha256))
    rt.use_tool("CTA variant editor")
    qa = {r["cta_id"]: r for r in base.output.rows}
    intents = {i.cta_id: i for i in inp.cta_intents}
    platform = inp.target_platform.strip().lower()
    refusal = _platform_refusal(platform, inp.disabled_platforms)
    rows: list[dict[str, Any]] = []
    holds: list[str] = list(base.output.holds)
    for c in sorted(inp.ctas, key=lambda x: x.cta_id):
        intent = intents.get(c.cta_id)
        place, h = _placement(c, platform, refusal, inp.links_allowed)
        problems = list(qa[c.cta_id]["problems"]) + _copy_problems(c, intent) + place
        holds += h
        rows.append({"cta_id": c.cta_id, "url": c.url, "qa": "FAIL" if problems else "PASS", "problems": problems,
                     "fetched": False, "surface": c.surface, "placement": f"{platform}:{c.surface or 'message link'}",
                     "destination_intent": intent.destination_intent if intent else None, "disclosed": c.disclosed,
                     "applied": False})
    findings = [f"{r['cta_id']}: {x}" for r in rows for x in r["problems"]]
    with_cta = {i.stage_id for i in inp.cta_intents}
    findings += [f"stage {s}: no CTA (explicit none)" for s in sorted(set(inp.accepted_stage_ids) - with_cta)]
    if not any(r["qa"] == "PASS" for r in rows):
        findings.append("no CTA passes copy and placement QA: explicit none (nothing is attached)")
    return _done(_ev("W15", 3, "C044", rows, findings, holds, inp.prior_sha256))


# ==== W15 step 5: A36 C125 verified conversion ingestion / C126 attribution journey and privacy ===================
PURPOSE_TERMS = ("measurement", "measure", "analytics", "attribution", "conversion")


class ConversionDestination(SkillModel):
    cta_id: str
    url: str | None
    verified: bool  # ACTIVE destination registry entry for the exact url (builder)
    regulated: bool


class ConversionPlanInput(SkillModel):
    scope: ScopeRef
    proposed_cta_ids: tuple[str, ...]  # APPROVAL_PROPOSED from step 4 (builder, as for C122)
    consent_basis: str | None  # ACTIVE consent registry entry (builder, as for C122)
    tags: tuple[TagRequest, ...]
    prior_sha256: str | None
    consent_purpose: str | None  # purpose of that ACTIVE consent entry (builder)
    destinations: tuple[ConversionDestination, ...]
    outcome_stage: str | None  # last stage of the request's funnel order (the verified outcome), None = undeclared
    funnel_events: tuple[FunnelEvent, ...]


def _measurement(rt: StepRuntime, inp: ConversionPlanInput | AttributionPlanInput) -> HandlerResult:
    return link_tagging(rt, MeasurementInput(scope=inp.scope, proposed_cta_ids=inp.proposed_cta_ids,
                                             consent_basis=inp.consent_basis, tags=inp.tags,
                                             prior_sha256=inp.prior_sha256))


def _purpose_holds(basis: str | None, purpose: str | None, use: str) -> list[str]:
    if basis is None:
        return []  # the C122 hold already says that no consent basis is recorded
    if purpose is None or not any(t in purpose.lower() for t in PURPOSE_TERMS):
        return [f"consent purpose {purpose!r} does not name measurement: {use} needs a human to confirm the purpose"]
    return []


def _planned(rows: tuple[dict[str, Any], ...]) -> set[str]:
    return {r["cta_id"] for r in rows if r.get("decision") == "PLANNED" and r.get("params")}


def conversion_ingestion(rt: StepRuntime, inp: ConversionPlanInput) -> HandlerResult:
    """C125: the C122 measurement plan (run first, unchanged) plus, per proposed CTA, how a conversion is ingested:
    only a first-party confirmation from a verified destination (ACTIVE registry entry; unverified or regulated holds),
    recorded evidence only (synthetic never counts), a unique event id with replay audit, the recorded consent basis
    whose purpose names measurement (else held), identity fields rejected, attributable only through a planned
    campaign tag (else counted unattributed). Nothing is ingested in W15 (W17 ingests); nothing is tracked live."""
    base = _measurement(rt, inp)
    rt.use_tool("event reconciler")
    tagged = _planned(base.output.rows)
    dest = {d.cta_id: d for d in inp.destinations}
    holds = list(base.output.holds) + _purpose_holds(inp.consent_basis, inp.consent_purpose, "conversion ingestion")
    findings = list(base.output.findings)
    rows = list(base.output.rows)
    for cid in sorted(inp.proposed_cta_ids):
        d = dest.get(cid)
        if d is None or not d.verified:
            decision = "HELD_UNVERIFIED_CONFIRMATION_SOURCE"
            holds.append(f"{cid}: no verified destination: there is no first-party confirmation source")
        elif d.regulated:
            decision = "HELD_QUALIFIED_HUMAN"
            holds.append(f"{cid}: regulated destination: conversion data needs qualified human approval first")
        else:
            decision = "INGESTION_PLANNED"
        attribution = "TAGGED_LINK" if cid in tagged else "UNATTRIBUTED_ONLY"
        if attribution == "UNATTRIBUTED_ONLY":
            findings.append(f"{cid}: no planned campaign tag: its conversions are counted but never attributed")
        rows.append({"cta_id": cid, "kind": "conversion_ingestion", "decision": decision,
                     "confirmation_source": "first-party destination (verified registry entry)" if d and d.verified
                     else None, "outcome_stage": inp.outcome_stage, "accepted_sources": ["manual_evidence"],
                     "synthetic_counts_as_evidence": False, "unique_event_id_required": True,
                     "replay": "a repeated event id is ignored with an audit entry (never double counted)",
                     "consent_basis": inp.consent_basis, "withdrawn_consent": "processing stops",
                     "identity_fields": "rejected (no email, phone or person-level identifier)",
                     "attribution": attribution, "ingested": False, "live": False})
    if not inp.proposed_cta_ids:
        findings.append("no proposed CTA: no conversion ingestion is planned (explicit none)")
    if inp.outcome_stage is None:
        findings.append("no funnel stage order: the verified-outcome stage is not declared")
    for e in sorted(inp.funnel_events, key=lambda x: x.stage_id):
        if e.source != "manual":
            findings.append(f"stage {e.stage_id}: {e.source} counts are not verified conversions (never evidence)")
    return _done(_ev("W15", 5, "C125", rows, findings, holds, inp.prior_sha256))


class CtaStage(SkillModel):
    cta_id: str
    stage_id: str


class AttributionPlanInput(SkillModel):
    scope: ScopeRef
    proposed_cta_ids: tuple[str, ...]
    consent_basis: str | None
    tags: tuple[TagRequest, ...]
    prior_sha256: str | None
    consent_purpose: str | None
    stage_order: tuple[str, ...]  # request funnel order
    cta_stages: tuple[CtaStage, ...]  # request CTA intents: which stage each CTA sits on
    accepted_stage_ids: tuple[str, ...]  # step-1 stages that survived the C043 gates (builder)
    funnel_events: tuple[FunnelEvent, ...]


def attribution_privacy(rt: StepRuntime, inp: AttributionPlanInput) -> HandlerResult:
    """C126: the C122 measurement plan (run first, unchanged) plus the attribution journey: per funnel stage, whether
    it is measurable (a planned campaign tag on a proposed CTA, or recorded aggregate counts only) or a coverage gap
    (UNKNOWN, never zero); stages that are not accepted journey stages get no attribution; aggregate campaign-level
    data only, never a person-level or cross-platform identity; withdrawn consent stops processing; the consent
    purpose must name measurement; the retention period is PENDING_OWNER (the consent registry records none)."""
    base = _measurement(rt, inp)
    rt.use_tool("event reconciler")
    tagged = _planned(base.output.rows)
    counts = {e.stage_id: e.count for e in inp.funnel_events}
    accepted = set(inp.accepted_stage_ids)
    holds = list(base.output.holds) + _purpose_holds(inp.consent_basis, inp.consent_purpose, "attribution")
    findings = list(base.output.findings)
    rows = list(base.output.rows)
    measured = 0
    for pos, s in enumerate(inp.stage_order, start=1):
        ctas = sorted(c.cta_id for c in inp.cta_stages if c.stage_id == s and c.cta_id in tagged)
        if s not in accepted:
            status = "NOT_AN_ACCEPTED_STAGE"
            findings.append(f"stage {s}: not an accepted journey stage: no attribution")
        elif ctas:
            status = "TAGGED_CAMPAIGN_LINK"
        elif counts.get(s) is not None:
            status = "AGGREGATE_COUNT_ONLY"
        else:
            status = "UNMEASURED"
            findings.append(f"stage {s}: unmeasured: the attribution path is incomplete (reported UNKNOWN, never zero)")
        measured += status in ("TAGGED_CAMPAIGN_LINK", "AGGREGATE_COUNT_ONLY")
        rows.append({"kind": "attribution_path", "stage_id": s, "position": pos, "tagged_cta_ids": ctas,
                     "measurement": status, "aggregate_only": True, "person_level": False})
    if not inp.stage_order:
        findings.append("no funnel stage order: the attribution journey is not declared")
    holds.append(f"{PENDING_OWNER}: no retention period is recorded for attribution data (the consent registry "
                 "records a basis and a purpose only)")
    rows.append({"kind": "attribution_coverage", "stages": len(inp.stage_order), "measured": measured,
                 "path_complete": bool(inp.stage_order) and measured == len(inp.stage_order),
                 "method": "last tagged click before a verified outcome, same window (W17 C126)",
                 "causality": "correlation only, never proof of causation",
                 "identity": "none: campaign-level tags only; no person-level or cross-platform identity",
                 "cross_platform": "joined only through campaign tags on first-party arrivals, never by identity",
                 "opt_out": "withdrawn consent stops processing; withdrawn events are excluded",
                 "retention": PENDING_OWNER, "live": False})
    return _done(_ev("W15", 5, "C126", rows, findings, holds, inp.prior_sha256))


# ==== W17 step 1: A36 C122 cross-platform link tagging ============================================================
CLICK_IDS = frozenset({"gclid", "fbclid", "msclkid", "ttclid", "dclid", "gbraid", "wbraid", "yclid", "twclid",
                       "igshid"})
ID_KEYS = frozenset({"uid", "userid", "visitorid", "deviceid", "clientid", "sessionid"})
ID_PAIRS = frozenset({("user", "id"), ("visitor", "id"), ("device", "id"), ("client", "id"), ("session", "id")})
_OPAQUE = re.compile(r"^(?:[0-9a-f]{16,}|(?=[a-z0-9]*\d)[a-z0-9]{20,})$")


def tracking_identifier(tag: str) -> str | None:
    """The identifier-like token of a link tag (click id, user/device/session id, opaque id), or None."""
    tokens = re.split(r"[._-]", tag.lower())
    for i, t in enumerate(tokens):
        if t in CLICK_IDS or t in ID_KEYS or _OPAQUE.match(t):
            return t
        if i + 1 < len(tokens) and (t, tokens[i + 1]) in ID_PAIRS:
            return f"{t}-{tokens[i + 1]}"
    return None


class TagAcceptInput(SkillModel):
    scope: ScopeRef
    as_of: str
    window: Window
    comparison: Window | None = None
    events: tuple[Event, ...]
    link_rules: dict[str, bool]  # ACTIVE link-rule entries for the events' origin platforms (builder); absent = unknown
    disabled_platforms: tuple[str, ...]  # brand policy (builder)


def _unverifiable(origin: str | None, inp: TagAcceptInput) -> str | None:
    if origin is None:
        return "no origin platform"
    refusal = _platform_refusal(origin, inp.disabled_platforms)
    if refusal is not None:
        return refusal
    allowed = inp.link_rules.get(origin)
    if allowed is None:
        return f"no ACTIVE link rule for {origin}"
    if not allowed:
        return f"links are not allowed on {origin} (ACTIVE link rule)"
    return None


def link_tag_validation(rt: StepRuntime, inp: TagAcceptInput) -> HandlerResult:
    """C122 (W17): C125's acceptance (run first, unchanged: consent, identity-like content, time, window) plus link-tag
    validation: a tag carrying a click, user, device or session identifier is rejected (unauthorized tracking); a tag
    that cannot be verified as a permitted brand link (no origin platform, platform refused, no ACTIVE link rule or
    links not allowed there) is dropped from the accepted event, which then counts as unlinked (source unknown, never
    guessed). Only tags verified through an ACTIVE link rule on an enabled platform stay linked."""
    base = accept_events(rt, AcceptInput(scope=inp.scope, as_of=inp.as_of, window=inp.window,
                                         comparison=inp.comparison, events=inp.events))
    out: list[EventDecision] = []
    for d in base.output.decisions:
        tag = d.event.link_tag
        if d.decision != "ACCEPTED" or tag is None:
            out.append(d)
            continue
        if (tok := tracking_identifier(tag)) is not None:
            out.append(d.model_copy(update={"decision": "REJECTED", "linked": False, "reasons": (
                f"link tag carries a tracking identifier ({tok!r}): rejected, campaign-level tags only "
                "(no unauthorized tracking)",)}))
            continue
        why = _unverifiable(d.event.origin_platform, inp)
        if why is not None:
            out.append(d.model_copy(update={"event": d.event.model_copy(update={"link_tag": None}), "linked": False,
                                            "reasons": (f"link tag {tag!r} not verifiable ({why}): counted unlinked "
                                                        "(source unknown)",)}))
            continue
        out.append(d)
    acc = sum(1 for d in out if d.decision == "ACCEPTED")
    res = seal(EventAcceptance, {"decisions": tuple(out), "accepted": acc, "rejected": len(out) - acc})
    return HandlerResult(base.status, res, (), 1.0)


# ==== implementations =============================================================================================
def _t(name: str) -> str:
    return f"test_m40r_s6b_placements::{name}"


def _a(name: str) -> str:
    return f"test_m40r_s6b_api::{name}"


_ROUTING = (_t("test_variant_routes_exactly_one_step"), _t("test_default_plans_select_the_same_capabilities"),
            _t("test_disabled_platform_capabilities_never_route_with_s6b_formats"))
S6B_JOURNEY_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A35", "C044", frozenset({"W15"}), CtaCopyInput, Evidence,
                   frozenset({"link validator", "CTA variant editor"}), cta_copy_placement,
                   (_t("test_c044_superset_of_c121_and_passes_an_honest_cta"), _t("test_c044_refusals"),
                    _t("test_c044_holds_unverified_eligibility_and_unknown_link_rules"), *_ROUTING,
                    _t("test_w15_variant_full_plan_is_sealed_and_chained"), _a("test_w15_variants_over_the_api")),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A36", "C125", frozenset({"W15"}), ConversionPlanInput, Evidence,
                   frozenset({"consent registry", "event reconciler"}), conversion_ingestion,
                   (_t("test_c125_conversion_ingestion_plan"), _t("test_c125_holds"), *_ROUTING,
                    _t("test_w15_variant_full_plan_is_sealed_and_chained"), _a("test_w15_variants_over_the_api")),
                   "1.0.0-sandbox", platforms=frozenset({"Own Website / First-party"}), uses_provider=False),
    Implementation("A36", "C126", frozenset({"W15"}), AttributionPlanInput, Evidence,
                   frozenset({"consent registry", "event reconciler"}), attribution_privacy,
                   (_t("test_c126_attribution_path_coverage_and_privacy"), _t("test_c126_holds"), *_ROUTING,
                    _t("test_w15_variant_full_plan_is_sealed_and_chained"), _a("test_w15_variants_over_the_api")),
                   "1.0.0-sandbox", platforms=frozenset({"Own Website / First-party"}), uses_provider=False),
    Implementation("A36", "C122", frozenset({"W17"}), TagAcceptInput, EventAcceptance,
                   frozenset({"consent registry", "event reconciler"}), link_tag_validation,
                   (_t("test_c122_w17_keeps_only_verified_tags"), _t("test_c122_w17_refusals"), *_ROUTING,
                    _t("test_w17_variant_full_plan_is_sealed_and_chained"),
                    _a("test_w17_link_tag_validation_over_the_api")),
                   "1.0.0-sandbox", platforms=frozenset({"Own Website / First-party"}), uses_provider=False),
)

__all__ = ["FORMAT_VARIANTS", "S6B_JOURNEY_IMPLEMENTATIONS", "tracking_identifier"]
