"""Bounded execution planner and deterministic router (sandbox V1).

Receivers come from the workflow's step owners and the spec's role-capability-workflow mappings,
never from model output (ADR-0005). For every step the router records which capability it chose,
why, which candidates it rejected and why, and whether execution is authorized.

Rules (deterministic):
* Workflow selection: an EDUCATIONAL_EXPLAINER whose requested format is ``static_post`` or ``carousel``
  on WhatsApp or YouTube -> W10 ("Static creative, carousel and billboard workflow"; specifications only,
  nothing is rendered). Otherwise EDUCATIONAL_EXPLAINER on WhatsApp -> W12 ("Channel-native editorial updates and
  community briefings"; its trigger lists "educational question"); EDUCATIONAL_EXPLAINER on YouTube ->
  W09 ("Shorts / Reels / native short-video production"): V1 produces vertical short explainers for the
  authorized YouTube channels (long-form ``long_video`` routes to W08, specifications only). Other combinations have no
  executable workflow in V1 and are refused or held, never improvised.
* Structured requests: portfolio -> W05, schedule -> W14, policy change -> W26 (platform "policy"),
  context handoff -> W20 (platform "context"), manual evidence -> W04 (the channel's own platform),
  prompt optimization -> W21 (platform "prompt").
  credential lifecycle -> W23 (platform "security"; never disabled by a brand policy, so a suspected leak
  on any connector can always be contained).
  agent factory -> W22 (platform "factory"; a proposal pending a human, nothing becomes executable).
  think tank -> W07 (platform "think_tank").
  brand onboarding -> W01 (platform "onboarding"; proposals only, an independent human approves, L4 for a new brand).
  decision cockpit -> W19 (platform "cockpit"; read-only reporting, the client view held for a human).
  article -> W11 (platform "article"; labels "Google / Search"; specification only, website publishing disabled).
* Brand policy (W26): a platform the brand's current policy version disables is refused for every
  other workflow (DENY ``PLATFORM_DISABLED_BY_POLICY``) before any step runs.
* Time budget: if the step count makes ``executed steps x attempts x step_timeout_s`` exceed
  ``total_timeout_s``, every step's timeout is reduced to fit (never the total raised); below
  ``MIN_STEP_TIMEOUT_S`` the plan is HELD instead.
* Capability choice per step: mapped for (role, workflow) -> platform compatible -> implemented ->
  authorized by the sandbox policy; preference: exact platform over cross-platform, then lowest ID.
* Publishing roles never execute (live publishing OFF): their steps are BLOCKED_BY_POLICY and the
  plan ends at a human approval gate; steps that need a publication are NOT_REACHED.
* A pre-approval step without an executable capability makes the whole plan HELD (escalate to the
  Orchestration Agent A03); the planner never guesses an owner.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass

from brain_nexus.agents.central_brain import step_dependencies
from brain_nexus.agents.central_brain.compliance import disabled_platforms
from brain_nexus.agents.central_brain.contracts import (
    ApprovalRequirement,
    ExecutionContext,
    ExecutionLimits,
    ExecutionPlan,
    IntentKind,
    NormalizedObjective,
    PlanStep,
    RejectedCandidate,
    RiskClass,
    RoutingDecision,
    StepDisposition,
    ValidationResult,
)
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.core.contracts import Decision
from brain_nexus.prompt_registry.snapshot import same_registry

PLATFORM_LABELS = {"whatsapp": {"WhatsApp Channels", "WhatsApp"}, "youtube": {"YouTube"}, "portfolio": set(),
                   "policy": set(), "context": set(), "prompt": set(), "security": set(), "factory": set(),
                   "think_tank": set(), "cockpit": set(), "article": {"Google / Search"}}
PLATFORM_LABELS["recovery"] = set()  # W24 failure recovery: shared operations only
ALWAYS_LABELS = {"Cross-platform", "Shared operations"}
WORKFLOW_FOR = {(IntentKind.EDUCATIONAL_EXPLAINER, "whatsapp"): "W12",
                (IntentKind.EDUCATIONAL_EXPLAINER, "youtube"): "W09",
                (IntentKind.PORTFOLIO_PLANNING, "portfolio"): "W05",
                (IntentKind.SCHEDULE_PREPARATION, "whatsapp"): "W14",
                (IntentKind.SCHEDULE_PREPARATION, "youtube"): "W14",
                (IntentKind.POLICY_CHANGE, "policy"): "W26",
                (IntentKind.CONTEXT_HANDOFF, "context"): "W20",
                (IntentKind.MANUAL_EVIDENCE, "whatsapp"): "W04",
                (IntentKind.MANUAL_EVIDENCE, "youtube"): "W04",
                (IntentKind.PROMPT_OPTIMIZATION, "prompt"): "W21",
                (IntentKind.CREDENTIAL_LIFECYCLE, "security"): "W23",
                (IntentKind.AGENT_FACTORY, "factory"): "W22",
                (IntentKind.THINK_TANK, "think_tank"): "W07",
                (IntentKind.COCKPIT, "cockpit"): "W19",
                (IntentKind.ARTICLE, "article"): "W11"}
WORKFLOW_FOR[(IntentKind.FAILURE_RECOVERY, "recovery")] = "W24"
# W06 standard pipeline for one approved calendar entry on its own channel. Step 8 (A29) is NOT prepare-only
# here: it stays blocked until the human approves the exact hash; scheduling is then prepared through W14.
WORKFLOW_FOR.update({(IntentKind.STANDARD_CONTENT, "whatsapp"): "W06", (IntentKind.STANDARD_CONTENT, "youtube"): "W06"})
# The only step of a publishing role that may execute: W14 step 3 "Intent and lock" as C040, with the
# idempotency store as its only tool. It prepares; it never submits. Step 4 (publish/result) stays blocked.
# W26 step 5 "Updated queue and audit" is the same: holds and cancellations only, never a submission.
PREPARE_ONLY_STEPS = {("W14", 3): ("C040", frozenset({"idempotency store"})),
                      ("W26", 5): ("C040", frozenset({"idempotency store"}))}
# W24 step 4 "Reconciled state or unknown-side-effect hold" as C041 (receipt verification): reads the receipt
# ledger and the idempotency store only; never the publishing adapter, never a re-publish.
PREPARE_ONLY_STEPS[("W24", 4)] = ("C041", frozenset({"publish receipt ledger", "idempotency store"}))
# Step-level capability pins (spec step output -> the one mapped capability that produces it). A role that owns
# several steps of one workflow (e.g. A38 in W29 steps 1/2/4, A45 in W30 steps 2/3) would otherwise route every
# step to its lowest-ID eligible capability. A pin only ever narrows the mapped, implemented and authorized
# candidates; if the pinned capability is not executable the step has no executable capability (never a fallback).
STEP_CAPABILITY: dict[tuple[str, int], str] = {}
# W29 usage metering: A38 owns steps 1, 2 and 4 (each pinned to the capability that produces its output).
PLATFORM_LABELS["usage"] = set()  # W29: shared operations only
WORKFLOW_FOR[(IntentKind.USAGE_METERING, "usage")] = "W29"
STEP_CAPABILITY.update({("W29", 1): "V4C10", ("W29", 2): "V4C11", ("W29", 4): "V4C13"})
_STEP_ACTIONS_W29 = {
    ("W29", 1): "Raw provider usage capture: dedup request+meter line; failed usage recorded; traced",
    ("W29", 2): "Versioned rate and INR conversion: history never rewritten; missing rate/FX stays UNKNOWN",
    ("W29", 3): "Task and content cost DNA: totals reconcile to unique lines; failed/incomplete visible",
    ("W29", 4): "Shared-resource allocation: shares sum to the source; no double charge across brands",
    ("W29", 5): "Provider invoice reconciliation: duplicates ignored; corrections kept; discrepancy to billing owner",
}
# W30 NEXUS credit ledger (platform "credits", shared operations only): A45 owns steps 2 and 3.
PLATFORM_LABELS["credits"] = set()
WORKFLOW_FOR[(IntentKind.CREDIT_LEDGER, "credits")] = "W30"
STEP_CAPABILITY.update({("W30", 1): "V4C15", ("W30", 2): "V4C16", ("W30", 3): "V4C17", ("W30", 4): "V4C18"})
MIN_STEP_TIMEOUT_S = 5
PUBLISH_ROLES = frozenset({"A29"})  # Scheduling & Publishing Agent: blocked while live publishing is OFF
STEP_ACTIONS = {  # W12 step actions (official wording, shortened) used for display
    ("W12", 1): "Select useful update and native purpose; avoid repetition",
    ("W12", 2): "Produce concise source-backed copy with structured formatting",
    ("W12", 3): "Create the WhatsApp-native message within format limits",
    ("W12", 4): "Check source claims, rights, disclosures and link eligibility",
    ("W12", 5): "Execute permitted publish or manual handoff; verify placement receipt",
    ("W12", 6): "Record permitted aggregate responses and feedback themes",
    ("W10", 1): "Visual concept brief: palette, type, imagery rules, hierarchy and slide plan",
    ("W10", 2): "Copy deck: slide-by-slide copy, caption and alt text from approved knowledge",
    ("W10", 3): "Design versions, layouts, asset specs and prepared (not executed) image prompts",
    ("W10", 4): "Accessibility and creative QA record with layout previews",
    ("W10", 5): "Ready package with exact asset hashes and field availability",
    ("W10", 6): "Exact-version claims and rights review; held for independent human approval",
    ("W26", 1): "Change impact record: new versioned rule set; no entitlement invented",
    ("W26", 2): "Asset impact list: find and revoke approvals the new policy invalidates",
    ("W26", 3): "Versioned policy disposition; the compliance veto cannot be overridden",
    ("W26", 4): "Scoped access change: reductions only, no restricted data in the record",
    ("W26", 5): "Updated queue: hold entries and cancel prepared schedules (prepare only)",
    ("W26", 6): "Memory update and lineage: retract obsolete sources; held for human confirmation",
    ("W20", 1): "Context Passport: scoped sources, decisions and versions; secrets and restricted data excluded",
    ("W20", 2): "Authorized context envelope: deny by default; receiver keeps its own allowlist",
    ("W20", 3): "Durable task record: five-part scope, explicit capability, pinned hashes; no transcript",
    ("W20", 4): "Handoff receipt: reject stale or missing context and route it to the originating owner",
    ("W20", 5): "Memory feedback record: facts vs hypotheses, accepted vs rejected; nothing overwritten",
    ("W04", 1): "Manual research instruction or block: permitted method, purposes and fields; no bypass",
    ("W04", 2): "Validated manual evidence: labelled manual, fresh, in window; never claimed as live API data",
    ("W04", 3): "Coverage update: a manual gap stays missing, never zero; restricted data not transformed",
    ("W04", 4): "Approved source snapshot: restricted raw data excluded from the AI index; held for a human",
    ("W21", 1): "Hypothesis and challenger draft: permitted evaluation data only; no change circumvents a restriction",
    ("W21", 2): "Challenger candidate: a new version with a limited, defect-mapped diff; incumbent never edited",
    ("W21", 3): "Independent comparison on predeclared fixtures: any regression or safety failure rejects",
    ("W21", 4): "Approval/hold decision: risk classified; material or high-risk change needs compliance and a human",
    ("W21", 5): "Versioned release: immutable, rollback target and triggers set; pointer moves only on approval",
    ("W21", 6): "Post-release evaluation plan: scoped learning record and immediate-rollback criteria",
    ("W23", 1): "Access grant and audit record: least-privilege vault reference; deny and log unauthorized attempts",
    ("W23", 2): "Credential status and health event: expiry pauses the connector; overdue rotation flagged",
    ("W23", 3): "Isolation verdict: deny-path probes for cross-tenant access, injection and unauthorized execution",
    ("W23", 4): "Incident and containment plan: pause, revoke (human), redacted evidence; no credential in messages",
    ("W23", 5): "Recovery review: restore least privilege only after validation; controls never removed",
    ("W22", 1): "Capacity diagnosis: measured throughput, bottleneck and bounded worker recommendation",
    ("W22", 2): "Expansion proposal + alternatives: reuse first; a role definition is not a running process",
    ("W22", 3): "Versioned agent candidate: manifest, permissions, limits, tests, rollback; no secrets",
    ("W22", 4): "Independent evaluation report: fixtures only; no production credentials or side effects",
    ("W22", 5): "Deployment and scaling record: hysteresis, cool-down, hard caps; nothing activated",
    ("W22", 6): "Capacity and stability report: bounded workers and budget; held for a human",
    ("W07", 1): "Session plan: mode, participants from the existing pool only, specific decision owner",
    ("W07", 2): "Independent option records: same scoped evidence, no peer outputs revealed, no new authority",
    ("W07", 3): "Challenge matrix: at most two rounds; evidence, not a majority vote, leads; compliance veto",
    ("W07", 4): "One proposed plan with alternatives and dissent: trade-offs, uncertainty, required validation",
    ("W07", 5): "Independent review and disposition: not the proposer; compliance re-checked; human approves",
    ("W07", 6): "Session record and Context Passport update: bounded summaries only, no chain-of-thought",
    ("W19", 1): "Allowed query scope: audience and brand from the authenticated principal; deny by default",
    ("W19", 2): "Scoped measure view: counts of recorded rows; missing stays MISSING, never zero; no ranking",
    ("W19", 3): "Decision cards: each links a real approval, policy hold or escalation; a human decides",
    ("W19", 4): "Verified activity stream: recorded events only, stale or disconnected labelled; no live nodes",
    ("W19", 5): "Approved reporting view: client subset without confidential rationale; held for a human",
    ("W24", 1): "Processing claim + trace: atomic, idempotent claim; a duplicate event is a no-op with audit",
    ("W24", 2): "Stage checkpoint + follow-up event: no out-of-order transition; predecessor and approval gates",
    ("W24", 3): "Recovery disposition: bounded backoff with jitter for transient only; repeated -> dead-letter",
    ("W24", 4): "Reconciled state or unknown-side-effect hold: receipts only; irreversible actions never retried",
    ("W24", 5): "Resume or rollback plan: new idempotency key; no replay of unapproved changes; human approves",
    ("W24", 6): "Incident report + corrective action: high-impact recovery approved; no silent resume",
    ("W11", 1): "Master knowledge brief: unique purpose vs existing content; approved knowledge; gaps stated",
    ("W11", 2): "Original article version: structured sections, every sentence linked to a knowledge item",
    ("W11", 3): "Verified copy: factual QA of every claim; compliance-sensitive statements held",
    ("W11", 4): "Search-ready metadata: title/description from verified copy; no stuffing or misleading schema",
    ("W11", 5): "Technical acceptance (specification only): URL/canonical checked; live-site checks NOT_RUN",
    ("W11", 6): "Distribution proposal: website disabled (scope pending); one post per place, and nothing behind a lure",
    ("W11", 7): "Approval record: compliance re-check; regulated needs a qualified human; nothing published",
}
PLATFORM_LABELS["onboarding"] = set()  # W01 universe and brand onboarding
WORKFLOW_FOR[(IntentKind.BRAND_ONBOARDING, "onboarding")] = "W01"
STEP_ACTIONS.update({
    ("W01", 1): "Universe proposal and measurable objectives: no commercial destination assumed; L4 for a new brand",
    ("W01", 2): "Namespace and access manifest: deny by default, brand-scoped, never shared across tenants",
    ("W01", 3): "Versioned policy manifest (proposed): mandatory rules need independent approval; unclear blocked",
    ("W01", 4): "Operational environment manifest: vault references only; real adapters disabled, tests NOT_RUN",
    ("W01", 5): "Versioned memory namespaces: proposed items only, rights recorded, no secret or cross-brand data",
    ("W01", 6): "Launch preparation plan: PASS/MISSING/HELD/BLOCKED checklist; real publish stays impossible",
    ("W06", 1): "Work plan + context passport: approved opportunity, input contract, permission and policy versions",
    ("W06", 2): "Editorial strategy: ranked angles from approved knowledge; facts kept apart from opinion",
    ("W06", 3): "Versioned draft for the entry's platform; every material claim linked to an approved source",
    ("W06", 4): "Fact-check report: a critical unsupported claim blocks and returns the draft to its owner",
    ("W06", 5): "Creative package: brand-consistent visual identity spec for the platform variant (not rendered)",
    ("W06", 6): "Versioned publish candidate: platform format and current rules verified; exact hash",
    ("W06", 7): "Approval/hold/block record: mandatory reviews; held for independent approval of the exact hash",
    ("W06", 8): "Verified placement: blocked until a human approves; then prepared (never published) through W14",
    ("W06", 9): "Performance record: needs a real publication; not reached (nothing is fabricated)",
    ("W06", 10): "Learning and feedback ticket: needs a performance record; not reached",
})
STEP_ACTIONS.update(_STEP_ACTIONS_W29)  # W29 usage metering (defined with its pins above)
STEP_ACTIONS.update({
    ("W30", 1): "Credit definition and price book: synthetic or PENDING owner rate; prospective only; spread != profit",
    ("W30", 2): "Atomic wallet and reservations: no overspend; cross-tenant denied; duplicate reserve idempotent",
    ("W30", 3): "Settlement, cancellation, adjustment: no second debit; over-reservation held; declined not counted",
    ("W30", 4): "Commercial privacy and pricing review: no supplier cost to clients; price audit and rollback",
})
# W16/W17/W18 analytics (platform/channel "analytics"): shared operations plus first-party labels (the website
# scope is PENDING: first-party events are manual evidence or synthetic only). Steps whose owner maps several
# capabilities are pinned to the one that produces the spec output (A38 would otherwise route to C127 or a
# platform review such as C103; A42 to C037; A39/A35 to their first-party variants).
PLATFORM_LABELS["analytics"] = {"Own Website / First-party"}
WORKFLOW_FOR.update({(IntentKind.METRICS_COLLECTION, "analytics"): "W16",
                     (IntentKind.ATTRIBUTION_REPORTING, "analytics"): "W17",
                     (IntentKind.PERFORMANCE_OPTIMIZATION, "analytics"): "W18"})
STEP_CAPABILITY.update({("W16", 1): "C046", ("W16", 3): "C048", ("W17", 1): "C125", ("W17", 3): "C127",
                        ("W17", 4): "C126", ("W18", 1): "C048", ("W18", 4): "C049", ("W18", 5): "C044"})
STEP_ACTIONS.update({
    ("W16", 1): "Metric entitlement matrix: authorized channels only; Telegram reporting-only; no platform AI score",
    ("W16", 2): "Raw observations with source IDs: recorded or synthetic only; parser errors quarantined; no zero-fill",
    ("W16", 3): "Versioned metric fact: units/windows normalized; native, first-party, calculated, estimated separate",
    ("W16", 4): "Data quality verdict: missing stays MISSING with a reason; conflicts annotated, never coerced",
    ("W16", 5): "Metric snapshot and lineage: restricted records isolated from AI memory; nothing written",
    ("W16", 6): "Platform-native reporting view: per platform; no universal rank or summed reach",
    ("W17", 1): "Accepted or rejected events: manual evidence or synthetic only; consent; no identity inference",
    ("W17", 2): "Event fact + rejection log: a repeated event id is ignored with audit (no double count)",
    ("W17", 3): "Funnel records from first-party events; native observations kept separate",
    ("W17", 4): "Attribution record: tagged-link evidence with confidence; correlation is not causality",
    ("W17", 5): "Outcome report: no cost or financial metrics; like periods only, with freshness",
    ("W18", 1): "Diagnosed signal with data status from approved W16/W17 runs; measurement change -> audit",
    ("W18", 2): "Prioritized diagnostic hypotheses: never a single-metric cause claim",
    ("W18", 3): "Recommendation and alternatives within L1-L4 thresholds and the compliance hold",
    ("W18", 4): "Bounded experiment plan (proposed): one change at a time; permitted platform features only",
    ("W18", 5): "Versioned experimental variants (specifications, never applied); no traffic purchase",
    ("W18", 6): "Experiment record: not run -> inconclusive; no untested rule promotion",
    ("W18", 7): "Procedural memory update proposal: this brand only; nothing written",
})
# Batch 4 lane E: W02 historical backfill and W03 live signal monitoring (platform/channel "research", shared
# operations only). A05 owns W02 steps 2 and 6 (C005 builds the seasonal source/window backfill queue; C001 the
# evergreen demand baseline); the other owners map several capabilities, so each step is pinned to the one that
# produces its spec output (A06 C002 candidate trend signal, A08 C008 audience context, A11 C015 opportunity).
PLATFORM_LABELS["research"] = set()
WORKFLOW_FOR.update({(IntentKind.HISTORICAL_BACKFILL, "research"): "W02",
                     (IntentKind.LIVE_SIGNAL_MONITORING, "research"): "W03"})
STEP_CAPABILITY.update({("W02", 2): "C005", ("W02", 6): "C001", ("W03", 1): "C002", ("W03", 3): "C008",
                        ("W03", 4): "C015"})
STEP_ACTIONS.update({
    ("W02", 1): "Source authorization record: no scraping, rank checks or assumed paid connector; gaps route to W04",
    ("W02", 2): "Backfill queue by source/window: 12-24 months demand, 30-90 days content where available (no hard gate)",
    ("W02", 3): "Raw manifests + fetch provenance: bounded retries; delayed/unavailable/failed never zero; no secrets",
    ("W02", 4): "Validated records and coverage map: never infer history from today's counters; missing stays MISSING",
    ("W02", 5): "Searchable approved evidence and exclusions registry: Telegram reporting-only; nothing written",
    ("W02", 6): "Demand baseline and research brief: Day 1 is not held for missing backfill",
    ("W03", 1): "Candidate trend signal: entitled polling targets only; duplicates and expired signals set aside",
    ("W03", 2): "Verified trend dossier or pending evidence: no unverified claim as fact; conflicts held",
    ("W03", 3): "Audience context: aggregate, consented signals only; no sensitive profiling",
    ("W03", 4): "Opportunity with rationale and expiry: no auto-publish; no unsupported ranking claim",
    ("W03", 5): "Queued opportunity with SLA and dependencies: risk overrides urgency; human approval",
})

# Batch 5 lane E: W27 NEXUS Guardian & business continuity and W28 digital asset & provider lifecycle (platform/
# channel "guardian", shared operations only). Each step maps exactly one V4C capability, whose owner is named only
# in the capability record; A47 owns W27 steps 1, 3 and 5 and A45 W28 steps 1 and 2, so every step is pinned.
PLATFORM_LABELS["guardian"] = set()
WORKFLOW_FOR.update({(IntentKind.BUSINESS_CONTINUITY, "guardian"): "W27",
                     (IntentKind.ASSET_LIFECYCLE, "guardian"): "W28"})
STEP_CAPABILITY.update({("W27", 1): "V4C01", ("W27", 2): "V4C02", ("W27", 3): "V4C03", ("W27", 4): "V4C04",
                        ("W27", 5): "V4C05", ("W28", 1): "V4C06", ("W28", 2): "V4C07", ("W28", 3): "V4C08",
                        ("W28", 4): "V4C09"})
STEP_ACTIONS.update({
    ("W27", 1): "Provider error classification: 429 quota no retry; Retry-After honoured; ambiguous never duplicated",
    ("W27", 2): "Credit runway and billing health: stale/unknown not green; low runway alerts; no recharge",
    ("W27", 3): "Independent watchdog and incident fan-out: outage detected; missed ack escalates; duplicates suppressed",
    ("W27", 4): "Provider failover and safe recovery: affected lanes degraded; unauthorized fallback held; no bypass",
    ("W27", 5): "Backup, DR and security incidents: checksums and restore receipt verified; P0 if unverified",
    ("W28", 1): "Digital asset and renewal inventory: expired blocked; unknown flagged; notice until renewal evidence",
    ("W28", 2): "TLS, DNS and endpoint availability: recorded observations only; unhealthy CTA blocks publishing",
    ("W28", 3): "Credential, permission and subscription lifecycle: revoked halts lane; no expansion or downgrade",
    ("W28", 4): "Capacity and silent failures: overload isolated; stale distinguished from true zero; no false green",
})

# Batch 4 lane D: W06 on YouTube. A step pin keyed by (workflow, step) cannot tell a WhatsApp entry from a YouTube
# one, so a W06 variant of a YouTube capability (A15 C021/C058, A28 C027) would also be routed for WhatsApp. Two
# additive tables fix that deterministically: a platform-scoped variant is invisible to any other platform (the
# rejection reads exactly as before it existed), and a platform (+format) pin overrides the (workflow, step) pin.
# A step listed in FORMAT_PINNED_STEPS needs a pin for the request's format; any other format has no capability.
PLATFORM_SCOPED_VARIANTS: dict[tuple[str, str, str], frozenset[str]] = {
    ("A15", "C021", "W06"): frozenset({"youtube"}), ("A15", "C058", "W06"): frozenset({"youtube"}),
    ("A28", "C027", "W06"): frozenset({"youtube"})}
PLATFORM_STEP_CAPABILITY: dict[tuple[str, int, str, str | None], str] = {
    ("W06", 3, "youtube", "short_video"): "C021",  # W09 short script (vertical Short)
    ("W06", 3, "youtube", "long_video"): "C058",  # W08 chaptered long-form script
    ("W06", 5, "youtube", None): "C023",  # creative package: holds until an owner-approved YouTube profile exists
    ("W06", 6, "youtube", None): "C027"}  # YouTube metadata publish candidate (W08/W09 handler)
FORMAT_PINNED_STEPS: frozenset[tuple[str, int, str]] = frozenset({("W06", 3, "youtube")})


def platform_pin(workflow_id: str, index: int, platform: str, fmt: str | None) -> str | None:
    """(workflow, step, platform, format) pin, then (workflow, step, platform); None when neither exists."""
    return (PLATFORM_STEP_CAPABILITY.get((workflow_id, index, platform, fmt))
            or PLATFORM_STEP_CAPABILITY.get((workflow_id, index, platform, None)))


CREATIVE_FORMATS = ("static_post", "carousel")  # W10 (same values as skills_creative.CREATIVE_FORMATS)
LONGFORM_FORMATS = ("long_video",)  # W08 long-form YouTube video (specifications only)


class PlanningRefused(Exception):
    """Raised when no plan may be produced (DENY or HOLD before any step runs)."""

    def __init__(self, decision: Decision, code: str, message: str):
        super().__init__(message)
        self.decision, self.code, self.message = decision, code, message


def canonical_sha256(obj: object) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


@dataclass
class Planner:
    registry: CentralRegistry
    limits: ExecutionLimits = ExecutionLimits()

    def select_workflow(self, obj: NormalizedObjective, ctx: ExecutionContext) -> str:
        intent = obj.intent
        if intent.risk is RiskClass.PROHIBITED:
            raise PlanningRefused(Decision.DENY, "POLICY_BLOCKED",
                                  f"objective classified {intent.intent.value}: blocked by policy (ADR-0020)")
        channel = ctx.get("channel")
        if channel is None or channel.status.value != "AVAILABLE":
            raise PlanningRefused(Decision.DENY, "PLATFORM_DISABLED", "channel is not in the authorized planning scope")
        if intent.intent is IntentKind.UNSUPPORTED:
            raise PlanningRefused(Decision.DENY, "INTENT_UNSUPPORTED",
                                  "objective does not match a supported intent (V1: educational explainers)")
        if intent.intent is IntentKind.CHANNEL_UPDATE:
            raise PlanningRefused(Decision.HOLD, "MISSING_CONTEXT",
                                  "channel updates need verified event evidence; none is available in the sandbox")
        wf = WORKFLOW_FOR.get((intent.intent, obj.platform))
        policy = ctx.get("brand_policy")
        off = disabled_platforms((policy.value or {}).get("rules", [])) if policy is not None else frozenset()
        if wf != "W26" and obj.platform in off:
            raise PlanningRefused(Decision.DENY, "PLATFORM_DISABLED_BY_POLICY",
                                  f"{obj.platform} is disabled by brand policy v{(policy.value or {}).get('version')}")
        if wf in ("W12", "W09") and obj.format in CREATIVE_FORMATS:
            wf = "W10"  # static image / carousel specification for the same authorized channel
        elif wf == "W09" and obj.format in LONGFORM_FORMATS:
            wf = "W08"  # long-form YouTube video specification (nothing rendered)
        if wf is None:
            raise PlanningRefused(Decision.HOLD, "NO_EXECUTABLE_WORKFLOW",
                                  f"no executable workflow for {intent.intent.value} on {obj.platform} in V1")
        return wf

    def route(self, workflow_id: str, index: int, role_id: str, platform: str,
              fmt: str | None = None) -> RoutingDecision:
        reg = self.registry
        labels = PLATFORM_LABELS.get(platform, set()) | ALWAYS_LABELS
        rejected: list[RejectedCandidate] = []
        eligible: list[tuple[int, str]] = []
        for cid in reg.mapped_capabilities(role_id, workflow_id):
            cap = reg.capabilities[cid]
            if cap.platform not in labels:
                rejected.append(RejectedCandidate(role_id=role_id, capability_id=cid,
                                                  reason=f"platform {cap.platform!r} does not match {platform}"))
                continue
            if reg.implementation(role_id, cid) is None:
                rejected.append(RejectedCandidate(role_id=role_id, capability_id=cid,
                                                  reason=f"{cap.name!r} has no sandbox implementation"))
                continue
            if reg.implementation(role_id, cid, workflow_id) is None:
                rejected.append(RejectedCandidate(role_id=role_id, capability_id=cid,
                                                  reason=f"implementation is declared for "
                                                         f"{list(reg.declared_workflows(role_id, cid))} "
                                                         f"only, not {workflow_id}"))
                continue
            scoped = PLATFORM_SCOPED_VARIANTS.get((role_id, cid, workflow_id))  # Batch 4 lane D
            if scoped is not None and platform not in scoped:  # invisible here: same reason as if it did not exist
                seen = [w for w in reg.declared_workflows(role_id, cid)
                        if platform in PLATFORM_SCOPED_VARIANTS.get((role_id, cid, w), frozenset({platform}))]
                rejected.append(RejectedCandidate(role_id=role_id, capability_id=cid,
                                                  reason=f"implementation is declared for {seen} only, "
                                                         f"not {workflow_id}"))
                continue
            if not reg.executable_pair(role_id, cid):
                rejected.append(RejectedCandidate(role_id=role_id, capability_id=cid,
                                                  reason="not authorized by the sandbox execution policy"))
                continue
            eligible.append((0 if cap.platform != "Cross-platform" else 1, cid))
        restrictions = [f"tools limited to {list(reg.agents[role_id].allowed_tools)}",
                        "mock provider only; real spend cap 0", "agent output cannot grant permissions",
                        "no delegation: receivers are assigned by the planner only"]
        pin = STEP_CAPABILITY.get((workflow_id, index))
        pin = platform_pin(workflow_id, index, platform, fmt) or pin  # Batch 4 lane D: platform pin first
        if pin is None and (workflow_id, index, platform) in FORMAT_PINNED_STEPS:  # Batch 4 lane D
            for _, other in eligible:
                rejected.append(RejectedCandidate(role_id=role_id, capability_id=other,
                                                  reason=f"format {fmt!r} has no {workflow_id} {platform} variant "
                                                         f"for step {index}"))
            eligible = []
        if pin is not None:
            for _, other in eligible:
                if other != pin:
                    rejected.append(RejectedCandidate(role_id=role_id, capability_id=other,
                                                      reason=f"step {index} output is produced by {pin} (step pin)"))
            eligible = [e for e in eligible if e[1] == pin]
        prep = PREPARE_ONLY_STEPS.get((workflow_id, index))
        if role_id in PUBLISH_ROLES and prep is not None:
            keep = [e for e in eligible if e[1] == prep[0]]
            for _, other in eligible:
                if other != prep[0]:
                    rejected.append(RejectedCandidate(role_id=role_id, capability_id=other,
                                                      reason="publishing step: only the prepare-only capability runs"))
            eligible = keep
            restrictions.append("prepare only: intent and lock; no publishing adapter; never submits")
        elif role_id in PUBLISH_ROLES:
            return RoutingDecision(workflow_step_index=index, role_id=role_id, capability_id=None,
                                   selected_because=("publishing role: live publishing is OFF; human approval first",),
                                   rejected=tuple(rejected), restrictions=tuple(restrictions), authorized=False)
        if not eligible:
            return RoutingDecision(workflow_step_index=index, role_id=role_id, capability_id=None,
                                   selected_because=("no executable capability for this step",),
                                   rejected=tuple(rejected), restrictions=tuple(restrictions), authorized=False)
        eligible.sort()
        cid = eligible[0][1]
        cap = reg.capabilities[cid]
        because = [f"{reg.agents[role_id].name} owns workflow {workflow_id} step {index}",
                   f"exact spec mapping ({role_id}, {cid}, {workflow_id})",
                   f"{cap.name!r} ({cap.platform}) is implemented, tested and authorized in the sandbox"]
        if eligible[0][0] == 0:
            because.append(f"exact platform match for {platform} preferred over cross-platform")
        for _, other in eligible[1:]:
            rejected.append(RejectedCandidate(role_id=role_id, capability_id=other,
                                              reason=f"lower preference than {cid}"))
        decision = reg.authorize_step(role_id, cid, workflow_id)
        return RoutingDecision(workflow_step_index=index, role_id=role_id, capability_id=cid,
                               selected_because=tuple(because), rejected=tuple(rejected),
                               restrictions=tuple(restrictions), authorized=decision.decision is Decision.ALLOW)

    def plan(self, obj: NormalizedObjective, ctx: ExecutionContext) -> ExecutionPlan:
        wf_id = self.select_workflow(obj, ctx)
        wf = self.registry.workflows[wf_id]
        steps: list[PlanStep] = []
        prev_exec: str | None = None
        blocked = False
        for st in wf.steps:
            r = self.route(wf_id, st.index, st.owner_id, obj.platform, obj.format)
            sid = f"s{st.index}"
            if blocked:
                disp = StepDisposition.NOT_REACHED
            elif st.owner_id in PUBLISH_ROLES and not (
                    (wf_id, st.index) in PREPARE_ONLY_STEPS and r.authorized and r.capability_id):
                disp, blocked = StepDisposition.BLOCKED_BY_POLICY, True
            elif r.authorized and r.capability_id:
                disp = StepDisposition.EXECUTE
            else:
                raise PlanningRefused(Decision.HOLD, "NO_EXECUTABLE_AGENT",
                                      f"{wf_id} step {st.index} ({st.owner_id}) has no executable capability; "
                                      "escalated to the Orchestration Agent (A03)")
            impl = self.registry.implementation(st.owner_id, r.capability_id, wf_id) if r.capability_id else None
            steps.append(PlanStep(
                step_id=sid, workflow_step_index=st.index, role_id=st.owner_id, capability_id=r.capability_id,
                action=STEP_ACTIONS.get((wf_id, st.index), st.output), expected_output=st.output, gate=st.gate,
                depends_on=(prev_exec,) if prev_exec else (), disposition=disp,
                allowed_tools=tuple(sorted(impl.tools)) if impl else (),
                max_attempts=self.limits.max_attempts_per_step, timeout_s=self.limits.step_timeout_s,
                max_units=self.limits.max_units_per_step if impl and impl.uses_provider else 0,
                validation=(f"output validates against {impl.output_model.__name__}" if impl else "not executed",
                            f"gate: {st.gate}"),
                routing=r,
            ))
            if disp is StepDisposition.EXECUTE:
                prev_exec = sid
        # Mission 44: a step waits for the steps whose results it reads, not simply for the one before it.
        executed = [(s.workflow_step_index, s.role_id, s.capability_id) for s in steps
                    if s.disposition is StepDisposition.EXECUTE]
        waits = step_dependencies.dependencies(wf_id, executed)
        steps = [s.model_copy(update={"depends_on": tuple(f"s{d}" for d in waits[s.workflow_step_index])})
                 if s.disposition is StepDisposition.EXECUTE else s for s in steps]
        n_exec = sum(1 for s in steps if s.disposition is StepDisposition.EXECUTE)
        lim = self.limits
        if n_exec and n_exec * lim.max_attempts_per_step * lim.step_timeout_s > lim.total_timeout_s:
            fit = lim.total_timeout_s // (n_exec * lim.max_attempts_per_step)
            if fit < MIN_STEP_TIMEOUT_S:
                raise PlanningRefused(Decision.HOLD, "PLAN_BUDGET",
                                      f"{wf_id}: {n_exec} steps cannot fit total_timeout_s {lim.total_timeout_s}")
            steps = [s.model_copy(update={"timeout_s": fit}) if s.disposition is StepDisposition.EXECUTE else s
                     for s in steps]
        risk = obj.intent.risk
        prop = ctx.get("property")
        if prop and prop.value and prop.value.get("risk_class") == "REGULATED":
            risk = RiskClass.REGULATED
        if wf_id == "W20":
            approval = ApprovalRequirement(
                level="sandbox_review", approver_role="sandbox_approver", risk=risk,
                reasons=("a human accepts the context handoff before the receiving workflow relies on it",
                         "nothing is published; the passport carries references, not copies",
                         "creator cannot approve itself (R16-02)"))
        elif wf_id == "W04":
            approval = ApprovalRequirement(
                level="sandbox_review", approver_role="sandbox_approver", risk=risk,
                reasons=("a human approves the manual evidence snapshot before any report relies on it",
                         "manual observations are labelled manual; nothing is fetched, scraped or published",
                         "creator cannot approve itself (R16-02)"))
        elif wf_id == "W21":
            approval = ApprovalRequirement(
                level="sandbox_review", approver_role="sandbox_approver", risk=risk,
                reasons=("a human other than the requester approves every prompt promotion; never automatic or "
                         "on score alone",
                         "a material or high-risk change additionally needs compliance review (L3)",
                         "creator cannot approve itself (R16-02)"))
        elif wf_id == "W23":
            approval = ApprovalRequirement(
                level="sandbox_review", approver_role="sandbox_approver", risk=risk,
                reasons=("an independent human approves every grant, privilege expansion, revocation and recovery",
                         "nothing is applied to a vault, provider or connector; credentials are references only",
                         "creator cannot approve itself (R16-02)"))
        elif wf_id == "W22":
            approval = ApprovalRequirement(
                level="sandbox_review", approver_role="sandbox_approver", risk=risk,
                reasons=("a human approves or rejects the expansion proposal; nothing becomes executable",
                         "a new role or expanded authority needs L3/L4 designated approval before any activation",
                         "the pinned registry and the sandbox execution policy are never changed by a run",
                         "creator cannot approve itself (R16-02)"))
        elif wf_id == "W07":
            tt = ctx.get("think_tank_request")
            high = risk is RiskClass.REGULATED or ((tt.value or {}).get("impact") == "high" if tt else False)
            approval = ApprovalRequirement(
                level="L4_qualified_human" if high else "sandbox_review",
                approver_role="release_human" if high else "sandbox_approver", risk=risk,
                reasons=tuple(r for r in (
                    "a named human decides; the think tank only recommends (votes never decide, evidence leads)",
                    "high-impact or regulated decision: qualified human approval (L4)" if high else None,
                    "nothing is produced or published", "creator cannot approve itself (R16-02)") if r))
        elif wf_id == "W01":
            ob = ctx.get("onboarding_request")
            new_brand = bool(ob and (ob.value or {}).get("mode") == "new_brand_proposal")
            high = new_brand or risk is RiskClass.REGULATED
            approval = ApprovalRequirement(
                level="L4_qualified_human" if high else "sandbox_review",
                approver_role="release_human" if high else "sandbox_approver", risk=risk,
                reasons=tuple(r for r in (
                    "an independent human approves the onboarding manifests; nothing is activated or published",
                    "new brand: L4 human approval (W01 step 1 gate)" if new_brand else None,
                    "regulated brand or topic: qualified human approval (L4)" if risk is RiskClass.REGULATED else None,
                    "knowledge and policy stay proposals: no memory write or policy version without approval",
                    "creator cannot approve itself (R16-02)") if r))
        elif wf_id == "W19":
            approval = ApprovalRequirement(
                level="sandbox_review", approver_role="sandbox_approver", risk=risk,
                reasons=("a human approves the reporting view before any client can see it",
                         "decision cards recommend only; nothing is approved, released, retried or published",
                         "creator cannot approve itself (R16-02)"))
        elif wf_id == "W29":
            approval = ApprovalRequirement(
                level="sandbox_review", approver_role="sandbox_approver", risk=risk,
                reasons=("a named human reviews the usage and cost evidence; invoice discrepancies go to the billing "
                         "owner and are never resolved automatically", "no spend is reserved, paid or committed",
                         "creator cannot approve itself (R16-02)"))
        elif wf_id in ("W16", "W17", "W18"):
            approval = ApprovalRequirement(
                level="L4_qualified_human" if risk is RiskClass.REGULATED else "sandbox_review",
                approver_role="release_human" if risk is RiskClass.REGULATED else "sandbox_approver", risk=risk,
                reasons=("a named human other than the requester approves every metric report, attribution record "
                         "and optimization proposal", "only recorded or explicitly synthetic evidence; nothing is "
                         "fetched, inferred or fabricated", "an approved optimization is recorded, never applied: no "
                         "strategy, schedule, prompt or publication changes", "creator cannot approve itself (R16-02)"))
        elif wf_id == "W24":
            approval = ApprovalRequirement(
                level="sandbox_review", approver_role="sandbox_approver", risk=risk,
                reasons=("a named human approves every retry, resume, rollback and corrective action; none runs "
                         "automatically", "high-impact or systemic recovery: qualified human approval (L4)",
                         "nothing is published or re-published", "creator cannot approve itself (R16-02)"))
        elif wf_id == "W30":
            approval = ApprovalRequirement(
                level="sandbox_review", approver_role="sandbox_approver", risk=risk,
                reasons=("a named independent human reviews every price change; no price activates automatically",
                         "what a person says was used of a client's credits counts after a second person; no billing, payment or invoice",
                         "creator cannot approve itself (R16-02)"))
        elif wf_id in ("W27", "W28"):  # Batch 5 lane E
            approval = ApprovalRequirement(
                level="sandbox_review", approver_role="sandbox_approver", risk=risk,
                reasons=("a named independent human reviews every continuity and lifecycle evidence record",
                         "nothing is retried, restored, recharged, switched, renewed, probed or published",
                         "creator cannot approve itself (R16-02)"))
        elif wf_id in B6F_APPROVAL_REASONS:  # Batch 6 lane F (table defined in the lane F block below)
            approval = ApprovalRequirement(
                level="L4_qualified_human" if risk is RiskClass.REGULATED else "sandbox_review",
                approver_role="release_human" if risk is RiskClass.REGULATED else "sandbox_approver", risk=risk,
                reasons=B6F_APPROVAL_REASONS[wf_id] + ("creator cannot approve itself (R16-02)",))
        elif wf_id == "W26":
            approval = ApprovalRequirement(
                level="sandbox_review", approver_role="sandbox_approver", risk=risk,
                reasons=("a human confirms or reverts every new policy version",
                         "restrictions apply at once (the safe direction); nothing is published",
                         "creator cannot approve itself (R16-02)"))
        elif wf_id == "W06":
            approval = ApprovalRequirement(
                level="L4_qualified_human" if risk is RiskClass.REGULATED else "sandbox_review",
                approver_role="release_human" if risk is RiskClass.REGULATED else "sandbox_approver", risk=risk,
                reasons=tuple(r for r in (
                    "an independent human approves the exact asset hash; mandatory reviews cannot be overridden",
                    "regulated/high-risk claim: qualified human approval (Q01, ADR-0020)"
                    if risk is RiskClass.REGULATED else None,
                    "scheduling is prepared through W14 only after approval; nothing is published",
                    "creator cannot approve itself (R16-02)") if r))
        elif wf_id == "W14":  # the human approval happened before scheduling; step 2 re-verifies it
            approval = ApprovalRequirement(
                level="verified_prior_approval", approver_role="sandbox_approver", risk=risk,
                reasons=("scheduling needs a prior human GO of the exact content hash (verified in step 2)",
                         "publishing additionally blocked: live publishing OFF"))
        else:
            approval = ApprovalRequirement(
                level="L4_qualified_human" if risk is RiskClass.REGULATED else "sandbox_review",
                approver_role="release_human" if risk is RiskClass.REGULATED else "sandbox_approver", risk=risk,
                reasons=tuple(r for r in (
                    "V1 never auto-approves; a human decides every item",
                    "regulated/high-risk claim: qualified human approval (Q01, ADR-0020)"
                    if risk is RiskClass.REGULATED else None, "creator cannot approve itself (R16-02)") if r))
        units = sum(s.max_units for s in steps if s.disposition is StepDisposition.EXECUTE)
        plan_limits = self.limits  # W06 plans all 10 spec steps (7 execute; 8 blocked, 9-10 never reached)
        if wf_id == "W06" and len(steps) > plan_limits.max_steps:
            plan_limits = plan_limits.model_copy(update={"max_steps": len(steps)})
        plan = ExecutionPlan(
            plan_id=str(uuid.uuid4()), workflow_id=wf_id, workflow_name=wf.name,
            registry_sha256=self.registry.sha256, context_version=ctx.context_version, steps=tuple(steps),
            limits=plan_limits, approval=approval,
            spend={"provider": "mock", "real_spend_cap": 0, "max_units_total": units, "synthetic": True},
        )
        return plan.model_copy(update={"plan_sha256": plan_digest(plan)})


def plan_digest(plan: ExecutionPlan) -> str:
    return canonical_sha256(plan.model_dump(mode="json", exclude={"plan_sha256"}))


def validate_plan(plan: ExecutionPlan, registry: CentralRegistry) -> ValidationResult:
    """Independent check run before execution and again by every step activity."""
    errors: list[str] = []
    ids = [s.step_id for s in plan.steps]
    if len(set(ids)) != len(ids):
        errors.append("duplicate step ids")
    known = set(ids)
    graph = {s.step_id: set(s.depends_on) for s in plan.steps}
    for sid, deps in graph.items():
        if sid in deps:
            errors.append(f"{sid} depends on itself")
        for d in deps - known:
            errors.append(f"{sid} depends on unknown step {d}")
    # Kahn: any leftover node is on a cycle
    indeg = {s: len(d & known) for s, d in graph.items()}
    ready = [s for s, n in indeg.items() if n == 0]
    seen = 0
    while ready:
        n = ready.pop()
        seen += 1
        for s, d in graph.items():
            if n in d:
                indeg[s] -= 1
                if indeg[s] == 0:
                    ready.append(s)
    if seen != len(graph):
        errors.append("dependency cycle detected")
    # T03: every receiver is the registry owner of its workflow step, with an exact (role, capability,
    # workflow) mapping. A plan naming any other role holds (unknown receiver: escalate to A03).
    wf = registry.workflows.get(plan.workflow_id)
    owners = {w.index: w.owner_id for w in wf.steps} if wf else {}
    if wf is None:
        errors.append(f"unknown workflow {plan.workflow_id}")
    for s in plan.steps:
        if wf is not None and owners.get(s.workflow_step_index) != s.role_id:
            errors.append(f"{s.step_id}: unknown receiver {s.role_id} for {plan.workflow_id} step "
                          f"{s.workflow_step_index}; escalate to the Orchestration Agent (A03)")
        if s.capability_id and not registry.is_mapped(s.role_id, s.capability_id, plan.workflow_id):
            errors.append(f"{s.step_id}: no exact mapping ({s.role_id}, {s.capability_id}, {plan.workflow_id})")
    lim = plan.limits
    if len(plan.steps) > lim.max_steps:
        errors.append("too many steps")
    budget = 0
    for s in plan.steps:
        if s.max_attempts > lim.max_attempts_per_step:
            errors.append(f"{s.step_id}: retries exceed the limit")
        if s.timeout_s > lim.step_timeout_s:
            errors.append(f"{s.step_id}: timeout exceeds the limit")
        if s.disposition is StepDisposition.EXECUTE:
            budget += s.timeout_s * s.max_attempts
            pin = STEP_CAPABILITY.get((plan.workflow_id, s.workflow_step_index))
            if pin is not None and s.capability_id != pin:
                errors.append(f"{s.step_id}: step is pinned to {pin}")
            prep = PREPARE_ONLY_STEPS.get((plan.workflow_id, s.workflow_step_index))
            if s.role_id in PUBLISH_ROLES and not (prep and s.capability_id == prep[0]
                                                   and set(s.allowed_tools) <= prep[1]):
                errors.append(f"{s.step_id}: publishing step cannot execute")
            d = registry.authorize_step(s.role_id, s.capability_id, plan.workflow_id)
            if d.decision is not Decision.ALLOW:
                errors.append(f"{s.step_id}: {d.reason}")
            agent = registry.agents.get(s.role_id)
            if agent and not set(s.allowed_tools) <= set(agent.allowed_tools):
                errors.append(f"{s.step_id}: tools outside the role allowlist")
            if s.max_units > lim.max_units_per_step:
                errors.append(f"{s.step_id}: unit budget exceeds the limit")
    if budget > lim.total_timeout_s:
        errors.append("worst-case execution time exceeds total_timeout_s")
    if plan.spend.get("provider") != "mock" or plan.spend.get("real_spend_cap") != 0:
        errors.append("plan spend must be mock-only with real cap 0")
    if not plan.approval.required:
        errors.append("human approval is mandatory")
    if not same_registry(plan.registry_sha256, registry.sha256):
        errors.append("plan was built against a different registry snapshot")
    if plan.plan_sha256 is not None and plan.plan_sha256 != plan_digest(plan):
        errors.append("plan digest mismatch (tampered or stale plan)")
    return ValidationResult(valid=not errors, errors=tuple(errors))


# Batch 6 lane C: research format variants. A W02/W03 request whose format names a variant routes that step to the
# variant capability (same typed input and output as the default, see skills_b6c_research); every other format keeps
# the (workflow, step) pin. The plan carries no format, so validate_plan accepts, for these steps only, exactly the
# declared variant capabilities in place of the pin; every other check is unchanged.
from brain_nexus.agents.central_brain.skills_b6c_research import FORMAT_VARIANTS as _B6C_FORMAT_VARIANTS  # noqa: E402

for (_w, _i), _by_format in _B6C_FORMAT_VARIANTS.items():
    for _fmt, _cid in _by_format.items():
        PLATFORM_STEP_CAPABILITY[(_w, _i, "research", _fmt)] = _cid
STEP_PIN_ALTERNATIVES: dict[tuple[str, int], frozenset[str]] = {
    k: frozenset(v.values()) for k, v in _B6C_FORMAT_VARIANTS.items()}
_validate_plan_before_b6c = validate_plan


def validate_plan(plan: ExecutionPlan, registry: CentralRegistry) -> ValidationResult:  # noqa: F811
    """As before; a step running a declared format variant of its pinned capability is not a pin violation."""
    res = _validate_plan_before_b6c(plan, registry)
    if res.valid:
        return res
    allowed = {f"{s.step_id}: step is pinned to {STEP_CAPABILITY[(plan.workflow_id, s.workflow_step_index)]}"
               for s in plan.steps
               if s.capability_id in STEP_PIN_ALTERNATIVES.get((plan.workflow_id, s.workflow_step_index), ())
               and (plan.workflow_id, s.workflow_step_index) in STEP_CAPABILITY}
    errors = tuple(e for e in res.errors if e not in allowed)
    return ValidationResult(valid=not errors, errors=errors)
# Batch 6 lane C: editorial format variants on platforms enabled in the sandbox (skills_b6c_editorial). A variant
# runs on its platform only, for its format only; VARIANT_DEFAULTS tells the service to build the variant's inputs
# exactly as for the default capability.
EDITORIAL_FORMAT_VARIANTS: dict[tuple[str, int, str], dict[str, str]] = {
    ("W12", 2, "whatsapp"): {"opening_hook": "C020"},
}
VARIANT_DEFAULTS: dict[tuple[str, str], str] = {("W12", "C020"): "C096"}
for (_w, _i, _p), _by_format in EDITORIAL_FORMAT_VARIANTS.items():
    for _fmt, _cid in _by_format.items():
        PLATFORM_STEP_CAPABILITY[(_w, _i, _p, _fmt)] = _cid
        STEP_PIN_ALTERNATIVES[(_w, _i)] = STEP_PIN_ALTERNATIVES.get((_w, _i), frozenset()) | {_cid}
# Batch 6 lane C: A17 C078 (Google / Search) would outrank the cross-platform C014 at W11 step 1 on platform
# "article"; the step is pinned to C014 (today's selection) and C078 runs only for format "glossary".
STEP_CAPABILITY[("W11", 1)] = "C014"
EDITORIAL_FORMAT_VARIANTS[("W11", 1, "article")] = {"glossary": "C078"}
VARIANT_DEFAULTS[("W11", "C078")] = "C014"
PLATFORM_STEP_CAPABILITY[("W11", 1, "article", "glossary")] = "C078"
STEP_PIN_ALTERNATIVES[("W11", 1)] = STEP_PIN_ALTERNATIVES.get(("W11", 1), frozenset()) | {"C078"}
# Batch 6 lane F: W13 organic SEO (platform "seo": Google / Search; analysis and preparation only, nothing published
# or deployed to a site), W15 audience journey & CTA (platform "journey": first-party measurement planning only),
# W31-W33 commercial (platform "commercial": sandbox calculations, inputs PENDING_OWNER) and W34 final engineering
# certification (platform "release": checklists only; T19/T47/T50/T51/T48 stay PENDING). Every step is pinned to the
# one mapped capability that produces its spec output. W15 step 6 (A29) is prepare-only: C040 with the idempotency
# store only (route/CTA reference lock; never the publishing adapter, never a submission).
PLATFORM_LABELS.update({"seo": {"Google / Search"}, "journey": {"Own Website / First-party"}, "commercial": set(),
                        "release": set()})
STEP_CAPABILITY.update({
    ("W13", 1): "C064", ("W13", 2): "C068", ("W13", 3): "C070", ("W13", 4): "C077", ("W13", 5): "O41",
    ("W13", 6): "C079",
    ("W15", 1): "C043", ("W15", 2): "C013", ("W15", 3): "C121", ("W15", 4): "O41", ("W15", 5): "C122",
    ("W15", 6): "C040", ("W15", 7): "C127",
    ("W31", 1): "V4C19", ("W31", 2): "V4C20", ("W31", 3): "V4C21",
    ("W32", 1): "V4C22", ("W32", 2): "V4C23", ("W32", 3): "V4C24",
    ("W33", 1): "V4C25", ("W33", 2): "V4C26", ("W33", 3): "V4C27",
    ("W34", 1): "V4C30", ("W34", 2): "V4C28", ("W34", 3): "V4C28", ("W34", 4): "V4C28", ("W34", 5): "V4C28",
    ("W34", 6): "V4C29"})
PREPARE_ONLY_STEPS[("W15", 6)] = ("C040", frozenset({"idempotency store"}))
B6F_PLATFORM = {"W13": "seo", "W15": "journey", "W31": "commercial", "W32": "commercial", "W33": "commercial",
                "W34": "release"}
# Batch 6 lane D: the media capabilities (A19 C028, A20 C025, A21 C029/C032, A22 C063, A43 C030) are mapped to
# steps that already have a routed capability. Without a pin the route would change (a lower capability id or an
# exact platform match would win), so the current step outputs are pinned explicitly; the new capabilities run from
# the media API. setdefault: an existing pin is never overridden.
for _k, _c in {("W08", 3): "C052", ("W08", 4): "C031", ("W08", 5): "C056", ("W08", 7): "C039",
               ("W09", 3): "C051", ("W09", 4): "C031", ("W09", 5): "C056", ("W09", 7): "C039",
               ("W10", 3): "C024", ("W10", 4): "C033", ("W10", 6): "C034", ("W12", 4): "C034",
               ("W26", 2): "C034"}.items():
    STEP_CAPABILITY.setdefault(_k, _c)
# Batch 6 lane F (end-to-end wiring): structured W13/W15/W31-W34 requests and their approval reasons.
WORKFLOW_FOR.update({(IntentKind.SEO_DIAGNOSTICS, "seo"): "W13", (IntentKind.AUDIENCE_JOURNEY, "journey"): "W15",
                     (IntentKind.SUBSCRIPTION_ENTITLEMENTS, "commercial"): "W31",
                     (IntentKind.SAAS_TENANCY, "commercial"): "W32",
                     (IntentKind.MULTIVERSE_MONITORING, "commercial"): "W33",
                     (IntentKind.ENGINEERING_CERTIFICATION, "release"): "W34"})
B6F_APPROVAL_REASONS: dict[str, tuple[str, ...]] = {
    "W13": ("a named independent human approves the SEO action scope; website scope is HOLD: nothing is deployed "
            "to a site, crawled, rank-checked, sent as outreach or published",),
    "W15": ("a named independent human approves every CTA version; regulated destinations need a qualified human",
            "nothing is tagged live, scheduled or published; the route reference is only locked (prepare-only)"),
    "W31": ("plans, caps, grace, payment gateway and invoice policy are PENDING_OWNER: sandbox calculation only",
            "nothing is billed, charged, minted or invoiced"),
    "W32": ("a named independent human reviews isolation, onboarding and privacy evidence",
            "nothing is onboarded, exported, deleted or published"),
    "W33": ("a named independent human reviews monitoring evidence; actions are review requests only",
            "no optimization is promoted or applied"),
    "W34": ("T19/T47/T50/T51/T48 stay PENDING for independent human gates: this run never produces acceptance "
            "evidence, authorizes a release, sets a live label or enables billing",),
}
# Batch 7 lane D: A08 C009 unanswered-question mining, a W03 step 3 format variant of the pinned C008 (RC4
# roleMappings (A08, C009, W03); workflows[W03].steps[2] owner A08). Routed only for format "unanswered_questions";
# every other format keeps the C008 pin, so default W03 plans are unchanged.
PLATFORM_STEP_CAPABILITY[("W03", 3, "research", "unanswered_questions")] = "C009"
STEP_PIN_ALTERNATIVES[("W03", 3)] = STEP_PIN_ALTERNATIVES.get(("W03", 3), frozenset()) | {"C009"}
# Batch 7 lane D: A15 C057 description and references at W08/W09 step 1 (skills_b7d_description). Implementing C057
# would make it outrank C058/C021 (same YouTube platform, lower id), so today's selection is pinned explicitly
# (setdefault). C057 runs only when the PROPOSED, default-OFF proposal RP-W08-W09-DESCRIPTION-REFERENCES is enabled;
# it returns a superset of the same script contract, so its inputs are C058's/C021's (VARIANT_DEFAULTS).
from brain_nexus.config.routing_proposals import enabled_proposals as _b7d_enabled  # noqa: E402

_B7D_C057_STEPS = {("W08", 1): "C058", ("W09", 1): "C021"}
_B7D_C057_FMT = "b7d:proposal:C057"  # internal pin key; a request format is never honoured as this key
for (_w, _i), _c in _B7D_C057_STEPS.items():
    STEP_CAPABILITY.setdefault((_w, _i), _c)
    STEP_PIN_ALTERNATIVES[(_w, _i)] = STEP_PIN_ALTERNATIVES.get((_w, _i), frozenset()) | {"C057"}
    VARIANT_DEFAULTS[(_w, "C057")] = _c
    PLATFORM_STEP_CAPABILITY[(_w, _i, "youtube", _B7D_C057_FMT)] = "C057"
_b7d_route_before = Planner.route


def _b7d_route(self: Planner, workflow_id: str, index: int, role_id: str, platform: str,
               fmt: str | None = None) -> RoutingDecision:
    if fmt == _B7D_C057_FMT:
        fmt = None
    if ((workflow_id, index) in _B7D_C057_STEPS and platform == "youtube"
            and "RP-W08-W09-DESCRIPTION-REFERENCES" in _b7d_enabled()):
        fmt = _B7D_C057_FMT
    return _b7d_route_before(self, workflow_id, index, role_id, platform, fmt)


Planner.route = _b7d_route  # type: ignore[method-assign]
# Batch 7 lane E: W25 launch gate & production readiness (platform "release", like W34; preparation only). Each step
# is pinned to its one mapped W25 capability. Steps 6 (go/no-go request; T50 GO absent) and 7 (T51 canary, BLOCKED)
# never record a GO or enable anything; every W25 run ends HELD for an independent named human.
STEP_CAPABILITY.update({("W25", 1): "C042", ("W25", 2): "O46", ("W25", 3): "O47", ("W25", 4): "C050",
                        ("W25", 5): "O41", ("W25", 6): "O01", ("W25", 7): "C045"})
B6F_PLATFORM["W25"] = "release"
WORKFLOW_FOR[(IntentKind.LAUNCH_READINESS, "release")] = "W25"
B6F_APPROVAL_REASONS["W25"] = (
    "T19/T47/T50/T51 stay PENDING: steps 1-5 are candidate evidence for an independent reviewer, step 6 is a "
    "go/no-go request only (T50 needs an authorized named human after T47) and step 7 (the T51 canary) is BLOCKED",
    "nothing is deployed, enabled, flagged, published or released")
# Batch 8 lane E: W13/W15 format variants (skills_b8e_seo, skills_b8e_journey). A W13/W15 request whose format names a
# variant routes exactly one step to the variant capability (RC4 roleMappings (role, capability, W13|W15) for the
# step's owner); every other format keeps the Batch 6 pins, so default plans select the same capabilities. W15
# ("journey") also admits the enabled YouTube and WhatsApp Channels labels, because the journey spans those channels
# (C059/C060/C062/C103); Instagram/Facebook/X/Telegram labels stay excluded, so their capabilities never route.
from brain_nexus.agents.central_brain.skills_b8e_journey import FORMAT_VARIANTS as _B8E_JOURNEY_VARIANTS  # noqa: E402
from brain_nexus.agents.central_brain.skills_b8e_seo import FORMAT_VARIANTS as _B8E_SEO_VARIANTS  # noqa: E402

PLATFORM_LABELS["journey"] = PLATFORM_LABELS["journey"] | {"YouTube", "WhatsApp Channels"}
for (_w, _i), _by_format in {**_B8E_SEO_VARIANTS, **_B8E_JOURNEY_VARIANTS}.items():
    for _fmt, _cid in _by_format.items():
        PLATFORM_STEP_CAPABILITY[(_w, _i, B6F_PLATFORM[_w], _fmt)] = _cid
        STEP_PIN_ALTERNATIVES[(_w, _i)] = STEP_PIN_ALTERNATIVES.get((_w, _i), frozenset()) | {_cid}

# Batch 9 lane 2: W11 step 3 keeps C038 by default (C019 would otherwise win on the lower id); A16 C019 runs only for
# an article request with format ``claim_ledger`` and receives C038's inputs. W15 step 1: A33 C101 for the journey
# format ``whatsapp_invite`` (RC4 roleMappings (A16, C019, W11) and (A33, C101, W15); step owners A16 / A33).
from brain_nexus.agents.central_brain.skills_b9b_journey import FORMAT_VARIANTS as _B9B_JOURNEY_VARIANTS  # noqa: E402

STEP_CAPABILITY.setdefault(("W11", 3), "C038")
EDITORIAL_FORMAT_VARIANTS[("W11", 3, "article")] = {"claim_ledger": "C019"}
VARIANT_DEFAULTS[("W11", "C019")] = "C038"
PLATFORM_STEP_CAPABILITY[("W11", 3, "article", "claim_ledger")] = "C019"
STEP_PIN_ALTERNATIVES[("W11", 3)] = STEP_PIN_ALTERNATIVES.get(("W11", 3), frozenset()) | {"C019"}
for (_w, _i), _by_format in _B9B_JOURNEY_VARIANTS.items():
    for _fmt, _cid in _by_format.items():
        PLATFORM_STEP_CAPABILITY[(_w, _i, B6F_PLATFORM[_w], _fmt)] = _cid
        STEP_PIN_ALTERNATIVES[(_w, _i)] = STEP_PIN_ALTERNATIVES.get((_w, _i), frozenset()) | {_cid}
# end Batch 9 lane 2

# Final mission fm-4-media: the media pipeline runs the Batch 6 lane D media capabilities as one-step plans through
# the StepEngine (media/render/capability_runtime.py), at the workflow step their role owns. Each is declared a pin
# alternative of exactly that step so the engine's validate_plan accepts the one-step plan; routing is unchanged
# (nothing is added to PLATFORM_STEP_CAPABILITY, so no workflow plan selects them and every plan digest is unchanged).
for (_w, _i), _cids in {("W08", 3): {"C028"}, ("W09", 3): {"C028"}, ("W08", 4): {"C029", "C032"},
                        ("W09", 4): {"C029", "C032"}, ("W08", 5): {"C025"}, ("W09", 5): {"C025"},
                        ("W10", 3): {"C025"}, ("W08", 7): {"C063"}, ("W09", 7): {"C063"}, ("W10", 6): {"C030"},
                        ("W26", 2): {"C030"}}.items():
    STEP_PIN_ALTERNATIVES[(_w, _i)] = STEP_PIN_ALTERNATIVES.get((_w, _i), frozenset()) | frozenset(_cids)
# end Final mission fm-4-media

# Mission 40 recovery S6B: W15/W17 format variants (skills_m40r_journey). A W15 request whose format names a variant
# routes exactly one step to the variant capability: ``cta_copy_placement`` -> A35 C044 at step 3,
# ``conversion_ingestion`` -> A36 C125 and ``attribution_privacy`` -> A36 C126 at step 5 (RC4 roleMappings
# (A35, C044, W15), (A36, C125, W15), (A36, C126, W15); step owners A35 / A36). A W17 request with format
# ``link_tag_validation`` routes step 1 (owner A36) to C122 (roleMappings (A36, C122, W17)). Every other format keeps
# the existing pins (W15 3 C121, W15 5 C122, W17 1 C125), so default plans select the same capabilities; each variant
# is a pin alternative of exactly its step.
from brain_nexus.agents.central_brain.skills_m40r_journey import FORMAT_VARIANTS as _S6B_VARIANTS  # noqa: E402

_S6B_PLATFORM = {"W15": "journey", "W17": "analytics"}
for (_w, _i), _by_format in _S6B_VARIANTS.items():
    if (_w, _i) not in STEP_CAPABILITY:  # a variant never competes with an unpinned default route
        raise RuntimeError(f"S6B variant step {_w} {_i} has no step pin")
    for _fmt, _cid in _by_format.items():
        PLATFORM_STEP_CAPABILITY[(_w, _i, _S6B_PLATFORM[_w], _fmt)] = _cid
        STEP_PIN_ALTERNATIVES[(_w, _i)] = STEP_PIN_ALTERNATIVES.get((_w, _i), frozenset()) | {_cid}
# end Mission 40 recovery S6B

# Mission 40 recovery S6A: RC4 creative placements (m40r_s6a_formats, skills_m40r_creative). Each format variant routes
# exactly one W08/W09/W10 step to the variant capability (RC4 roleMappings (role, capability, workflow) for the step's
# owner) on the listed platforms only; the variant receives the default capability's inputs and returns a superset of
# its output. Every other format keeps today's selection: the steps that gain a second implemented capability are
# pinned to the capability they select today (setdefault never moves an existing pin), so default plans select the
# same capabilities (only rejection texts change). A variant format is refused before planning on any other
# workflow/platform (HOLD), so it can never silently run the default plan. The two media capabilities (A22 C063 W10,
# A43 C030 W12) run as one-step StepEngine plans after a render (media/render/production.py, media/composer/produce.py
# S6A blocks) and are pin alternatives of exactly the step their role owns.
from brain_nexus.agents.central_brain.m40r_s6a_formats import MEDIA_PLACEMENTS as _S6A_MEDIA  # noqa: E402
from brain_nexus.agents.central_brain.m40r_s6a_formats import VARIANTS as _S6A_VARIANTS  # noqa: E402
from brain_nexus.agents.central_brain.m40r_s6a_formats import variant_for as _s6a_variant_for  # noqa: E402

for _v in _S6A_VARIANTS:
    STEP_CAPABILITY.setdefault((_v.workflow_id, _v.step), _v.default_capability_id)
    for _p in _v.platforms:
        PLATFORM_STEP_CAPABILITY[(_v.workflow_id, _v.step, _p, _v.fmt)] = _v.capability_id
    STEP_PIN_ALTERNATIVES[(_v.workflow_id, _v.step)] = (
        STEP_PIN_ALTERNATIVES.get((_v.workflow_id, _v.step), frozenset()) | {_v.capability_id})
    VARIANT_DEFAULTS[(_v.workflow_id, _v.capability_id)] = _v.default_capability_id
for (_r, _c, _w), _i in _S6A_MEDIA.items():
    STEP_PIN_ALTERNATIVES[(_w, _i)] = STEP_PIN_ALTERNATIVES.get((_w, _i), frozenset()) | {_c}
# select_workflow and context.py read these names at call time: W08 variants are long-form, W10 variants creative.
LONGFORM_FORMATS = LONGFORM_FORMATS + tuple(v.fmt for v in _S6A_VARIANTS if v.workflow_id == "W08")
CREATIVE_FORMATS = CREATIVE_FORMATS + tuple(v.fmt for v in _S6A_VARIANTS if v.workflow_id == "W10")

_s6a_select_workflow_before = Planner.select_workflow


def _s6a_select_workflow(self: Planner, obj: NormalizedObjective, ctx: ExecutionContext) -> str:
    wf = _s6a_select_workflow_before(self, obj, ctx)
    v = _s6a_variant_for(obj.format)
    if v is not None and (wf != v.workflow_id or obj.platform not in v.platforms):
        raise PlanningRefused(Decision.HOLD, "NO_EXECUTABLE_WORKFLOW",
                              f"format {obj.format!r} runs only as {v.workflow_id} step {v.step} ({v.role_id} "
                              f"{v.capability_id}) on {'/'.join(v.platforms)}, not as {wf} on {obj.platform}")
    return wf


Planner.select_workflow = _s6a_select_workflow  # type: ignore[method-assign]
# end S6A

# Mission 41 S7: the remaining RC4 A28 / A38 placements (m41_s7_formats, skills_m41_s7). Each format routes exactly one
# step to the variant capability (RC4 roleMappings (role, capability, workflow) of the step's owner) on the listed
# planning platforms only: A28 C036 at W08/W09 step 6, A28 C027 at W10 step 5 / W11 step 6 / W12 step 3, A38 C048 at
# W13 step 6 / W17 step 3, A38 C127 at W16 step 3 / W18 step 1, A38 C062 (youtube) and C103 (whatsapp) at W04 step 3.
# The variant receives the default capability's inputs (VARIANT_DEFAULTS) and returns a superset of its output. Every
# other format keeps today's selection: each step is pinned to the capability it selects today (setdefault never moves
# an existing pin), so default plans select the same capabilities (only rejection texts change). A variant format is
# refused before planning on any other workflow / platform (HOLD), so it never silently runs the default plan. Planning
# platform labels are unchanged: C062 / C103 / C127 stay unroutable where the platform's labels exclude them.
from brain_nexus.agents.central_brain.m41_s7_formats import VARIANTS as _S7_VARIANTS  # noqa: E402
from brain_nexus.agents.central_brain.m41_s7_formats import variant_for as _s7_variant_for  # noqa: E402

# the step pins S7 adds (steps that had no pin: their selection is unchanged, test_m41_s7_placements proves it)
S7_ADDED_PINS = frozenset((v.workflow_id, v.step) for v in _S7_VARIANTS if (v.workflow_id, v.step) not in STEP_CAPABILITY)
for _v in _S7_VARIANTS:
    STEP_CAPABILITY.setdefault((_v.workflow_id, _v.step), _v.default_capability_id)
    if STEP_CAPABILITY[(_v.workflow_id, _v.step)] != _v.default_capability_id:  # the default must stay the pin
        raise RuntimeError(f"S7 variant {_v.fmt}: {_v.workflow_id} step {_v.step} is pinned to "
                           f"{STEP_CAPABILITY[(_v.workflow_id, _v.step)]}, not {_v.default_capability_id}")
    for _p in _v.platforms:
        PLATFORM_STEP_CAPABILITY[(_v.workflow_id, _v.step, _p, _v.fmt)] = _v.capability_id
    STEP_PIN_ALTERNATIVES[(_v.workflow_id, _v.step)] = (
        STEP_PIN_ALTERNATIVES.get((_v.workflow_id, _v.step), frozenset()) | {_v.capability_id})
    VARIANT_DEFAULTS[(_v.workflow_id, _v.capability_id)] = _v.default_capability_id
# select_workflow and context.py read these names at call time: the W08 variant is long-form, W10 variants creative.
LONGFORM_FORMATS = LONGFORM_FORMATS + tuple(v.fmt for v in _S7_VARIANTS if v.workflow_id == "W08")
CREATIVE_FORMATS = CREATIVE_FORMATS + tuple(v.fmt for v in _S7_VARIANTS if v.workflow_id == "W10")

_s7_select_workflow_before = Planner.select_workflow


def _s7_select_workflow(self: Planner, obj: NormalizedObjective, ctx: ExecutionContext) -> str:
    wf = _s7_select_workflow_before(self, obj, ctx)
    v = _s7_variant_for(obj.format)
    if v is not None and (wf != v.workflow_id or obj.platform not in v.platforms):
        raise PlanningRefused(Decision.HOLD, "NO_EXECUTABLE_WORKFLOW",
                              f"format {obj.format!r} runs only as {v.workflow_id} step {v.step} ({v.role_id} "
                              f"{v.capability_id}) on {'/'.join(v.platforms)}, not as {wf} on {obj.platform}")
    return wf


Planner.select_workflow = _s7_select_workflow  # type: ignore[method-assign]
# end Mission 41 S7

# Mission 45: A39 C128 runs beside W18 step 4 from a stored comparison (memory.experiments)
STEP_PIN_ALTERNATIVES[("W18", 4)] = STEP_PIN_ALTERNATIVES.get(("W18", 4), frozenset()) | {"C128"}
