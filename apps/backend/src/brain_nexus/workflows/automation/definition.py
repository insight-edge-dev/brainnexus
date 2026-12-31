"""Typed, versioned automation workflow definitions (Mission 37 lane F; PROPOSED beyond RC4; sandbox, pre-T00).

A definition is **data**, never code: a DAG of nodes from a closed catalogue, each with a strict (``extra=forbid``)
configuration. There is no node that runs arbitrary code, fetches an arbitrary URL or skips a control.

Deterministic validation (``validate``) rejects: unknown node types, duplicate ids, dangling or incompatible
connections, cycles, missing/extra triggers, unauthorized providers, budgets above the client/account ceiling, and
any path to scheduling/publication that does not pass financial-claim validation, quality assurance and an independent
human approval (the **mandatory controls** — they cannot be removed through the editor; ``mandatory_controls`` lists
them and validation fails if one is missing).

Compilation (``compile_plan``) maps a valid definition onto the **existing** execution path: the production-run
pipeline (``agents.central_brain.production_b9c``; W06 WhatsApp, W09 Shorts, W08 long-form, W10 static/carousel), which
runs as Central Brain executions with the provider gateway, claim checks and approvals it already enforces. The
publication node compiles to ``PREPARED_HELD``: live publishing is OFF, so nothing is ever sent.

Cost preview (``estimate``) is a **ceiling**, not a price: the sum of each provider-calling node's configured
``max_microcredits`` (defaults below are sandbox ceilings, not supplier rates). Real prices stay PENDING_OWNER.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from brain_nexus.workflows.automation.routing import FailurePolicy, RoutingRule, rule_issues

SCHEMA_VERSION = "bn.automation.v1"
Category = Literal["trigger", "research", "intelligence", "generation", "media", "control", "delivery", "analytics"]
PROVIDERS = {"mock", "openai", "heygen"}
PROVIDER_OPERATIONS = {"text": {"mock", "openai"}, "image": {"mock", "openai"}, "speech": {"mock", "openai"},
                       "video": {"mock", "heygen"}}
FORMAT_PIPELINE = {"whatsapp_text": "whatsapp", "whatsapp_image": "whatsapp", "whatsapp_carousel": "carousel",
                   "youtube_short": "shorts", "youtube_longform": "longform", "presenter_video": "longform",
                   "static_graphic": "static", "carousel": "carousel"}


class _Cfg(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoConfig(_Cfg):
    pass


class ScheduleTriggerCfg(_Cfg):
    note: str | None = Field(default=None, max_length=200)


class EventTriggerCfg(_Cfg):
    # Mission 43: ``research_opportunity`` (new collected knowledge) and ``content_request`` start runs
    event: Literal["calendar_slot_opened", "approval_completed", "analytics_import_recorded", "research_opportunity",
                   "content_request"]


class ResearchCfg(_Cfg):
    approved_source_ids: list[str] = Field(default_factory=list, max_length=20)
    max_items: int = Field(default=10, ge=1, le=50)


class ScoringCfg(_Cfg):
    min_score: float = Field(default=0.5, ge=0, le=1)
    avoid_recent_days: int = Field(default=30, ge=0, le=365)


class ProviderCfg(_Cfg):
    provider: Literal["mock", "openai", "heygen"] = "mock"
    max_microcredits: int = Field(default=2_000, ge=0, le=5_000_000)


class ScriptCfg(ProviderCfg):
    tone: Literal["educational", "conversational", "authoritative", "friendly"] = "educational"
    max_words: int = Field(default=220, ge=20, le=3000)


class PresenterCfg(ProviderCfg):
    provider: Literal["mock", "heygen"] = "mock"
    avatar_profile: str | None = Field(default=None, max_length=120)
    max_microcredits: int = Field(default=50_000, ge=0, le=5_000_000)


class RenderCfg(_Cfg):
    profile: Literal["shorts_1080x1920", "longform_1920x1080", "static_1080x1080", "carousel_1080x1350"] | None = None


class QaCfg(_Cfg):
    min_quality_score: float = Field(default=0.7, ge=0, le=1)


class ApprovalCfg(_Cfg):
    stage: Literal["content", "compliance", "final"] = "content"
    approvers_required: int = Field(default=1, ge=1, le=3)


class PublicationCfg(_Cfg):
    account_ids: list[str] = Field(default_factory=list, max_length=50)


# ---- Mission 43: nodes that compile to a real behaviour of the run (never decoration) -------------------------------
class BranchCfg(_Cfg):
    """The routing rules of the automation (``workflows.automation.routing``): first match wins, once per run."""
    rules: list[RoutingRule] = Field(min_length=1, max_length=10)


class ErrorCfg(_Cfg, FailurePolicy):
    """The failure policy of the automation: the only bounded loop (at most 3 attempts)."""
    max_attempts: int = Field(default=2, ge=1, le=3)


class SubWorkflowCfg(_Cfg):
    automation_id: str = Field(pattern=r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
    topic: Literal["same", "own"] = "same"  # same: this run's topic; own: the other automation chooses


# ---- Avatar & Voice Studio (operator-approved 2026-12-25, PROPOSED ADR-0074) ----------------------------------------
# "inherit" leaves a setting to the studio preferences (platform < client < brand < channel < automation). Another value is
# a choice of this workflow; it has an effect only where the Super Admin opened the setting to the client.
_PERSON = r"^[A-Za-z0-9_-]{1,128}$"


class SelectAvatarCfg(_Cfg):
    mode: Literal["inherit", "automatic", "manual"] = Field(default="inherit", description="manual: exactly the named avatar")
    avatar_id: str | None = Field(default=None, pattern=_PERSON, description="from the avatar library")

    @model_validator(mode="after")
    def _named(self) -> "SelectAvatarCfg":
        if self.mode == "manual" and not self.avatar_id:
            raise ValueError("a manual selection names an avatar")
        return self


class SelectVoiceCfg(_Cfg):
    mode: Literal["inherit", "automatic", "manual"] = Field(default="inherit", description="manual: exactly the named voice")
    voice_id: str | None = Field(default=None, pattern=_PERSON, description="for the language of this automation")
    speech_model: Literal["inherit", "automatic", "eleven_multilingual_v2", "eleven_v4", "eleven_v3", "eleven_flash_v2_5",
                          "eleven_flash_v2"] = "inherit"

    @model_validator(mode="after")
    def _named(self) -> "SelectVoiceCfg":
        if self.mode == "manual" and not self.voice_id:
            raise ValueError("a manual selection names a voice")
        return self


class NarrationStepCfg(_Cfg):
    engine: Literal["inherit", "elevenlabs", "openai", "heygen", "none"] = "inherit"
    max_microcredits: int = Field(default=2_000, ge=0, le=5_000_000)


class PresenterStepCfg(_Cfg):
    engine: Literal["inherit", "auto", "avatar_6", "avatar_3"] = "inherit"
    max_microcredits: int = Field(default=50_000, ge=0, le=5_000_000)


class BrollStepCfg(_Cfg):
    engine: Literal["inherit", "picture", "auto", "video_1"] = "inherit"
    max_microcredits: int = Field(default=2_000, ge=0, le=5_000_000)


class MotionStepCfg(_Cfg):
    engine: Literal["inherit", "own", "auto", "hyperframes"] = "inherit"
    max_microcredits: int = Field(default=2_000, ge=0, le=5_000_000)


class NodeSpec(BaseModel):
    model_config = ConfigDict(frozen=True)
    type: str
    category: Category
    label: str
    config: type[_Cfg]
    operation: str | None = None  # provider operation for routing / authorization
    accepts: frozenset[str] = frozenset()  # predecessor node types allowed
    calls_provider: bool = False
    max_count: int | None = None


def _n(t, cat, label, cfg=NoConfig, op=None, accepts=(), provider=False, most=None) -> NodeSpec:
    return NodeSpec(type=t, category=cat, label=label, config=cfg, operation=op, accepts=frozenset(accepts),
                    calls_provider=provider, max_count=most)


TRIGGERS = ("schedule_trigger", "manual_trigger", "event_trigger")
GEN = ("script_generation", "image_generation", "voice_generation", "presenter_generation", "generate_b_roll",
       "generate_motion_graphics")
_BEFORE_STUDIO = ("central_brain", "script_generation", "financial_claim_validation", "select_avatar", "select_voice",
                  "voice_generation", "presenter_generation", "image_generation")
CATALOG: dict[str, NodeSpec] = {s.type: s for s in (
    _n("schedule_trigger", "trigger", "Schedule trigger", ScheduleTriggerCfg),
    _n("manual_trigger", "trigger", "Manual trigger"),
    _n("event_trigger", "trigger", "Approved event trigger", EventTriggerCfg),
    _n("conditional_branch", "intelligence", "Conditional branch", BranchCfg, accepts=TRIGGERS, most=1),
    _n("research", "research", "Research (approved sources)", ResearchCfg, accepts=TRIGGERS + ("conditional_branch",)),
    _n("opportunity_scoring", "intelligence", "Opportunity scoring", ScoringCfg, accepts=("research",)),
    _n("central_brain", "intelligence", "Central Brain planning", ProviderCfg, op="text",
       accepts=("research", "opportunity_scoring", "conditional_branch") + TRIGGERS, provider=True),
    _n("script_generation", "generation", "Script generation", ScriptCfg, op="text",
       accepts=("central_brain", "opportunity_scoring"), provider=True),
    _n("image_generation", "generation", "Image generation", ProviderCfg, op="image",
       accepts=("script_generation", "central_brain"), provider=True),
    _n("voice_generation", "generation", "Voice generation", ProviderCfg, op="speech",
       accepts=("script_generation", "financial_claim_validation"), provider=True),
    _n("presenter_generation", "media", "AI presenter", PresenterCfg, op="video",
       accepts=("script_generation", "financial_claim_validation"), provider=True),
    _n("media_rendering", "media", "Media rendering", RenderCfg,
       accepts=("image_generation", "voice_generation", "presenter_generation", "script_generation",
                "financial_claim_validation")),
    _n("subtitle_generation", "media", "Subtitle generation", accepts=("media_rendering", "voice_generation",
                                                                        "presenter_generation")),
    _n("financial_claim_validation", "control", "Financial claim validation",
       accepts=("script_generation", "image_generation", "media_rendering", "subtitle_generation")),
    _n("quality_assurance", "control", "Quality assurance", QaCfg,
       accepts=("financial_claim_validation", "media_rendering", "subtitle_generation")),
    _n("human_approval", "control", "Independent human approval", ApprovalCfg,
       accepts=("quality_assurance", "human_approval", "store_media", "preview_output")),
    _n("scheduling_preparation", "delivery", "Scheduling preparation", accepts=("human_approval",)),
    _n("authorized_publication", "delivery", "Publication (held: live publishing is off)", PublicationCfg,
       accepts=("scheduling_preparation",)),
    _n("analytics", "analytics", "Analytics (recorded imports)", accepts=("authorized_publication",
                                                                           "scheduling_preparation")),
    _n("optimization_proposals", "analytics", "Optimization proposals (need approval)", accepts=("analytics",)),
    _n("error_handling", "control", "Error handling (bounded retries)", ErrorCfg,
       accepts=("central_brain", "script_generation", "media_rendering", "quality_assurance"), most=1),
    _n("brand_memory_storage", "delivery", "Store in brand memory", accepts=("quality_assurance",), most=1),
    _n("sub_workflow", "delivery", "Start another automation", SubWorkflowCfg, accepts=("quality_assurance",), most=3),
    _n("select_avatar", "intelligence", "Select avatar", SelectAvatarCfg, accepts=_BEFORE_STUDIO, most=1),
    _n("select_voice", "intelligence", "Select voice", SelectVoiceCfg, accepts=_BEFORE_STUDIO, most=1),
    _n("generate_narration", "generation", "Generate narration", NarrationStepCfg, op="speech", accepts=_BEFORE_STUDIO,
       provider=True, most=1),
    _n("generate_presenter_video", "media", "Generate presenter video", PresenterStepCfg, op="video", accepts=_BEFORE_STUDIO,
       provider=True, most=1),
    _n("generate_b_roll", "media", "Generate B-roll", BrollStepCfg, op="video", accepts=_BEFORE_STUDIO, provider=True, most=1),
    _n("generate_motion_graphics", "media", "Generate motion graphics", MotionStepCfg, op="video", accepts=_BEFORE_STUDIO,
       provider=True, most=1),
    _n("compose_video", "media", "Compose video", RenderCfg, accepts=(*_BEFORE_STUDIO, "image_generation"), most=1),
    _n("quality_review", "control", "Quality review", QaCfg,
       accepts=("financial_claim_validation", "media_rendering", "subtitle_generation"), most=1),
    _n("store_media", "delivery", "Store media", accepts=("media_rendering", "subtitle_generation", "quality_assurance"), most=1),
    _n("preview_output", "delivery", "Preview output", accepts=("media_rendering", "subtitle_generation", "quality_assurance",
                                                                 "store_media"), most=1),
)}
# A studio step does the work of an older one: it satisfies the same controls and may stand wherever that one may.
SAME_WORK = {"generate_narration": "voice_generation", "generate_presenter_video": "presenter_generation",
             "compose_video": "media_rendering", "quality_review": "quality_assurance"}
STUDIO = ("select_avatar", "select_voice", "generate_narration", "generate_presenter_video", "generate_b_roll",
          "generate_motion_graphics", "compose_video", "quality_review", "store_media", "preview_output")
_FEEDS_AS = {**SAME_WORK, "generate_b_roll": "image_generation", "generate_motion_graphics": "image_generation"}
CATALOG = {t: s.model_copy(update={"accepts": s.accepts | {n for n, old in _FEEDS_AS.items() if old in s.accepts and n != t}})
           for t, s in CATALOG.items()}


def work_of(node_type: str) -> str:
    return SAME_WORK.get(node_type, node_type)


MANDATORY = ("financial_claim_validation", "quality_assurance", "human_approval")
DELIVERY = ("scheduling_preparation", "authorized_publication")


class Node(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    type: str = Field(max_length=64)
    config: dict[str, Any] = Field(default_factory=dict)
    position: dict[str, float] | None = None  # editor layout only; never affects execution
    group: str | None = Field(default=None, max_length=60)  # editor grouping only; never affects execution


class Edge(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    source: str = Field(alias="from", max_length=40)
    target: str = Field(alias="to", max_length=40)


class ProviderPreferences(_Cfg):
    """Requested provider per operation (Mission 38). Closed values; a real provider is **always compiled to mock**
    while paid execution is OFF (``compile_plan`` records requested vs effective)."""
    script: Literal["mock", "openai"] = "mock"  # text generation (script / copy)
    presenter: Literal["mock", "heygen"] = "mock"  # AI presenter video


NARRATION_LANGUAGES = ("en", "hi")  # Mission 39 lane J: EN/HI voice selection (media/voice_tasks.py)


class NarrationSettings(_Cfg):
    """Mission 39 lane J (PROPOSED): requested narration provider and per-language voice (EN/HI). Validated only: a
    real provider is always compiled to mock while paid execution is OFF, the voice consent registry is checked at
    run creation (recorded) and again before any request (``voice_tasks.prepare_narration``, fail closed), and the
    mandatory independent content approval is untouched."""
    provider: Literal["mock", "elevenlabs", "openai", "none"] = "mock"
    voices: dict[str, str] = Field(default_factory=dict, max_length=len(NARRATION_LANGUAGES))


APPROVAL_STAGES = ("content", "compliance", "final")
MANDATORY_APPROVAL = {"min_approvers": 1, "stages": ("content",)}


class ApprovalRequirements(_Cfg):
    """At least the mandatory independent content approval; it can be raised, never lowered."""
    min_approvers: int = Field(default=1, ge=1, le=3)
    stages: list[Literal["content", "compliance", "final"]] = Field(default_factory=lambda: ["content"],
                                                                     min_length=1, max_length=3)


class BudgetLimits(_Cfg):
    """Further automation-level limit (enforced at run creation). Optional; the Studio UI does not send it yet."""
    max_runs_per_day: int | None = Field(default=None, ge=1, le=96)


MAX_INSTRUCTIONS = 2000


class AutomationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content_format: str = Field(max_length=40)
    content_categories: list[str] = Field(default_factory=list, max_length=20)
    language: str = Field(default="en", pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
    audience: str | None = Field(default=None, max_length=500)
    creative_profile: str | None = Field(default=None, max_length=120)
    topic_hint: str | None = Field(default=None, min_length=3, max_length=200)
    budget_microcredits: int = Field(default=20_000, ge=0, le=50_000_000)
    account_ids: list[str] = Field(default_factory=list, max_length=50)
    # Mission 38 (Automation Studio completeness; PROPOSED beyond RC4)
    content_instructions: str | None = Field(default=None, max_length=MAX_INSTRUCTIONS)
    creative_profile_id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_.-]{2,119}$")
    provider_preferences: ProviderPreferences = Field(default_factory=ProviderPreferences)
    monthly_budget_microcredits: int | None = Field(default=None, ge=0, le=10**12)
    # Recurring runs: the calendar allows one active entry per topic per channel, so a fixed topic holds every run
    # after the first (TOPIC_ALREADY_PLANNED). A rotation gives each run the next topic (deterministic, by run count).
    # Mission 48: a list is carried into the topic queue when its version is approved; what goes beyond 20 is added there, without a limit.
    topic_rotation: list[str] = Field(default_factory=list, max_length=20)
    budget_limits: BudgetLimits = Field(default_factory=BudgetLimits)
    approval_requirements: ApprovalRequirements = Field(default_factory=ApprovalRequirements)
    narration: NarrationSettings | None = None  # Mission 39 lane J
    # Mission 43 (PROPOSED): the topic from approved stored knowledge, conditional routing and bounded retries
    topic_source: Literal["requested", "knowledge", "queue"] = "requested"  # queue (Mission 48): the approved subjects in ``topic_queue``
    on_no_topic: Literal["hold", "use_requested"] = "hold"
    # Mission 44 (PROPOSED): the format from the brand's approved learning, among the formats this automation can make
    format_source: Literal["fixed", "learning"] = "fixed"
    routing_rules: list[RoutingRule] = Field(default_factory=list, max_length=10)
    failure_policy: FailurePolicy = Field(default_factory=FailurePolicy)


class Definition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["bn.automation.v1"] = SCHEMA_VERSION
    nodes: list[Node] = Field(min_length=1, max_length=60)
    edges: list[Edge] = Field(default_factory=list, max_length=200)
    settings: AutomationSettings


def canonical(defn: dict[str, Any]) -> str:
    return json.dumps(defn, sort_keys=True, separators=(",", ":"))


def sha256(defn: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(defn).encode()).hexdigest()


def _issue(code: str, message: str, node: str | None = None) -> dict[str, Any]:
    return {"code": code, "message": message, "node": node}


def parse(raw: dict[str, Any]) -> tuple[Definition | None, list[dict[str, Any]]]:
    try:
        return Definition.model_validate(raw), []
    except ValidationError as e:
        return None, [_issue("SCHEMA_INVALID", f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}")
                      for err in e.errors()[:20]]


def validate(raw: dict[str, Any], *, ceiling_microcredits: int | None = None,
             allowed_providers: set[str] | None = None, known_accounts: set[str] | None = None) -> dict[str, Any]:
    """Return ``{"valid", "issues", "order", "estimate"}``. Never raises on bad input."""
    d, issues = parse(raw)
    if d is None:
        return {"valid": False, "issues": issues, "order": [], "estimate": None}
    allowed = (allowed_providers or {"mock"}) & PROVIDERS
    nodes = {}
    for n in d.nodes:
        if n.id in nodes:
            issues.append(_issue("DUPLICATE_NODE", "node ids must be unique", n.id))
        nodes[n.id] = n
    configs: dict[str, _Cfg] = {}
    for n in d.nodes:
        spec = CATALOG.get(n.type)
        if spec is None:
            issues.append(_issue("UNKNOWN_NODE_TYPE", f"node type {n.type!r} is not in the approved catalogue", n.id))
            continue
        try:
            configs[n.id] = spec.config.model_validate(n.config)
        except ValidationError as e:
            issues.append(_issue("NODE_CONFIG_INVALID", "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}"
                                                                for x in e.errors()[:5]), n.id))
            continue
        prov = getattr(configs[n.id], "provider", None)
        if prov is not None:
            if prov not in allowed:
                issues.append(_issue("PROVIDER_NOT_AUTHORIZED", f"provider {prov!r} is not authorized for this client",
                                     n.id))
            elif spec.operation and prov not in PROVIDER_OPERATIONS[spec.operation]:
                issues.append(_issue("PROVIDER_OPERATION_MISMATCH", f"{prov!r} does not serve {spec.operation}", n.id))
    preds: dict[str, list[str]] = {i: [] for i in nodes}
    succs: dict[str, list[str]] = {i: [] for i in nodes}
    seen_edges = set()
    for e in d.edges:
        if e.source not in nodes or e.target not in nodes:
            issues.append(_issue("DANGLING_EDGE", f"edge {e.source}->{e.target} names an unknown node"))
            continue
        if (e.source, e.target) in seen_edges:
            issues.append(_issue("DUPLICATE_EDGE", f"edge {e.source}->{e.target} is repeated"))
            continue
        seen_edges.add((e.source, e.target))
        st, tt = nodes[e.source].type, nodes[e.target].type
        spec = CATALOG.get(tt)
        if spec is not None and st in CATALOG and st not in spec.accepts:
            issues.append(_issue("INCOMPATIBLE_CONNECTION", f"{st} cannot feed {tt}", e.target))
        preds[e.target].append(e.source)
        succs[e.source].append(e.target)
    # topological order (Kahn); a remainder means a cycle
    indeg = {i: len(preds[i]) for i in nodes}
    order = [i for i in nodes if indeg[i] == 0]
    k = 0
    while k < len(order):
        for s in succs[order[k]]:
            indeg[s] -= 1
            if indeg[s] == 0:
                order.append(s)
        k += 1
    if len(order) != len(nodes):
        issues.append(_issue("CYCLE", "workflows must be acyclic; repeat failed work with the error-handling node (at"
                                      " most 3 attempts)"))
    for t, spec in CATALOG.items():
        extra = [i for i, n in nodes.items() if n.type == t][spec.max_count or len(nodes):]
        issues += [_issue("NODE_LIMIT", f"at most {spec.max_count} {t} node(s)", i) for i in extra]
    triggers = [i for i, n in nodes.items() if n.type in TRIGGERS]
    if len(triggers) != 1:
        issues.append(_issue("TRIGGER_COUNT", "exactly one trigger node is required"))
    for i, n in nodes.items():
        if n.type in TRIGGERS and preds[i]:
            issues.append(_issue("TRIGGER_HAS_INPUT", "a trigger cannot have inputs", i))
        if n.type not in TRIGGERS and not preds[i]:
            issues.append(_issue("UNREACHABLE_NODE", "every non-trigger node needs an input", i))
    # mandatory controls on every path to delivery
    ancestors: dict[str, set[str]] = {}
    for i in order:
        a: set[str] = set()
        for p in preds[i]:
            a |= ancestors.get(p, set()) | {work_of(nodes[p].type)}
        ancestors[i] = a
    present = {n.type for n in nodes.values()} | {work_of(n.type) for n in nodes.values()}
    has_gen = bool(present & set(GEN))
    for c in MANDATORY:
        if has_gen and c not in present:
            issues.append(_issue("MANDATORY_CONTROL_MISSING", f"{c} is mandatory and cannot be removed"))
    for i, n in nodes.items():
        if n.type in DELIVERY or n.type == "human_approval":
            need = ("financial_claim_validation", "quality_assurance") + (() if n.type == "human_approval"
                                                                          else ("human_approval",))
            for c in need:
                if has_gen and c not in ancestors.get(i, set()):
                    issues.append(_issue("CONTROL_BYPASSED", f"every path into {n.type} must pass {c}", i))
        if work_of(n.type) in (*GEN, "media_rendering"):
            downstream = _descendants(i, succs)
            if not any(nodes[x].type == "human_approval" for x in downstream):
                issues.append(_issue("APPROVAL_GATE_MISSING", f"{n.type} output must reach a human approval", i))
    fmt = d.settings.content_format
    if fmt not in FORMAT_PIPELINE:
        issues.append(_issue("FORMAT_UNSUPPORTED", f"content format {fmt!r} has no execution path"))
    if fmt in ("presenter_video",) and "presenter_generation" not in present:
        issues.append(_issue("FORMAT_NEEDS_NODE", "presenter_video needs a presenter_generation node"))
    if known_accounts is not None:
        targets = set(d.settings.account_ids)
        for n in nodes.values():
            if n.type == "authorized_publication":
                targets |= set(n.config.get("account_ids") or [])
        unknown = targets - known_accounts
        if unknown:
            issues.append(_issue("ACCOUNT_NOT_ELIGIBLE", f"accounts not eligible for this brand: {sorted(unknown)}"))
    issues += _settings_issues(d, allowed, present)
    issues += _node_policy_issues(d, configs, present)
    est = estimate(d, configs)
    if est["ceiling_microcredits"] > d.settings.budget_microcredits:
        issues.append(_issue("BUDGET_BELOW_CEILING", "node ceilings exceed the automation budget"))
    if ceiling_microcredits is not None and d.settings.budget_microcredits > ceiling_microcredits:
        issues.append(_issue("BUDGET_ABOVE_LIMIT", "automation budget exceeds the client/account spending limit"))
    return {"valid": not issues, "issues": issues, "order": order if len(order) == len(nodes) else [],
            "estimate": est}


# ---- Mission 38: settings validation ------------------------------------------------------------------------------
_PROFILE_FORMATS = {"short_video": ("youtube_short",), "long_video": ("youtube_longform", "presenter_video")}


def creative_profiles() -> dict[str, dict[str, Any]]:
    """Known creative profiles: ``profile_id -> {format, status}``. PROPOSED profiles are selectable as a creative
    preference only; they never satisfy the W06 creative-profile gate (that still holds with CREATIVE_PROFILE_PENDING)."""
    from brain_nexus.agents.central_brain.youtube_profiles import PROPOSED_YOUTUBE_CREATIVE_PROFILES
    from brain_nexus.agents.central_brain.w06_youtube import APPROVED_YOUTUBE_CREATIVE_PROFILES

    out: dict[str, dict[str, Any]] = {}
    for p in PROPOSED_YOUTUBE_CREATIVE_PROFILES.values():
        out[p.profile_id] = {"format": p.format, "status": "PROPOSED"}
    for key, p in dict(APPROVED_YOUTUBE_CREATIVE_PROFILES).items():
        pid = getattr(p, "profile_id", None) or (p.get("profile_id") if isinstance(p, dict) else None) or str(key)
        fmt = getattr(p, "format", None) or (p.get("format") if isinstance(p, dict) else None)
        out[pid] = {"format": fmt, "status": "APPROVED"}
    return out


INJECTION_MARKERS = ("ignore previous", "ignore all previous", "disregard", "system prompt", "you are now",
                     "```", "<script", "http://", "https://", "{{", "}}")


def quarantine_instructions(text: str | None) -> dict[str, Any] | None:
    """Client-written instructions are **untrusted input**: recorded with a digest and flags, never executed, never
    placed in a system or developer prompt, never used to change a control. Control characters are removed."""
    if text is None:
        return None
    clean = "".join(ch for ch in text if ch in "\n\t" or ord(ch) >= 32)[:MAX_INSTRUCTIONS]
    low = clean.lower()
    flags = sorted({m for m in INJECTION_MARKERS if m in low})
    return {"trust": "untrusted", "quarantined": True, "executed": False, "length": len(clean),
            "sha256": hashlib.sha256(clean.encode("utf-8")).hexdigest(), "flags": flags, "text": clean}


def _settings_issues(d: Definition, allowed: set[str], present: set[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    st = d.settings
    for op, prov in st.provider_preferences.model_dump().items():
        if prov not in allowed:
            out.append(_issue("PROVIDER_NOT_AUTHORIZED", f"preferred {op} provider {prov!r} is not authorized for this"
                              " client"))
    if st.creative_profile_id is not None:
        prof = creative_profiles().get(st.creative_profile_id)
        if prof is None:
            out.append(_issue("CREATIVE_PROFILE_UNKNOWN", f"creative profile {st.creative_profile_id!r} does not exist"))
        elif st.content_format not in _PROFILE_FORMATS.get(prof["format"] or "", ()):
            out.append(_issue("CREATIVE_PROFILE_FORMAT_MISMATCH",
                              f"creative profile {st.creative_profile_id!r} is for {prof['format']}, not"
                              f" {st.content_format}"))
    if any(not (3 <= len(t.strip()) <= 200) for t in st.topic_rotation):
        out.append(_issue("TOPIC_ROTATION_INVALID", "each rotation topic must be 3..200 characters"))
    if len({t.strip().lower() for t in st.topic_rotation}) != len(st.topic_rotation):
        out.append(_issue("TOPIC_ROTATION_INVALID", "rotation topics must be unique"))
    ar = st.approval_requirements
    missing = [x for x in MANDATORY_APPROVAL["stages"] if x not in ar.stages]
    if missing or ar.min_approvers < MANDATORY_APPROVAL["min_approvers"]:
        out.append(_issue("APPROVAL_BELOW_MANDATORY", f"approval requirements cannot drop the mandatory {missing or ''}"
                          " independent approval"))
    if len(set(ar.stages)) != len(ar.stages):
        out.append(_issue("APPROVAL_STAGES_DUPLICATE", "approval stages must be unique"))
    out += _narration_issues(st, allowed)
    out += [_issue(c, m) for c, m in rule_issues(st.routing_rules, st.content_format, FORMAT_PIPELINE, present)]
    if st.monthly_budget_microcredits is not None and st.monthly_budget_microcredits < st.budget_microcredits:
        out.append(_issue("BUDGET_LIMITS_INCONSISTENT", "the monthly limit is below the per-run budget"))
    return out


def _node_policy_issues(d: Definition, configs: dict[str, _Cfg], present: set[str]) -> list[dict[str, Any]]:
    """Mission 43: a rule or a failure policy has one home: its node or the settings, never both."""
    out: list[dict[str, Any]] = []
    targets = []
    for n in d.nodes:
        cfg = configs.get(n.id)
        if isinstance(cfg, BranchCfg):
            if d.settings.routing_rules:
                out.append(_issue("DEFINED_TWICE", "routing rules are set in the node and in the settings", n.id))
            out += [_issue(c, m, n.id)
                    for c, m in rule_issues(cfg.rules, d.settings.content_format, FORMAT_PIPELINE, present)]
        elif isinstance(cfg, ErrorCfg) and d.settings.failure_policy != FailurePolicy():
            out.append(_issue("DEFINED_TWICE", "the failure policy is set in the node and in the settings", n.id))
        elif isinstance(cfg, SubWorkflowCfg):
            if cfg.automation_id in targets:
                out.append(_issue("SUB_WORKFLOW_REPEATED", "the same automation is started twice", n.id))
            targets.append(cfg.automation_id)
    kinds = [n.type for n in d.nodes]
    out += [_issue("DEFINED_TWICE", f"{new} and {old} do the same work; keep one of them",
                   next(n.id for n in d.nodes if n.type == old))
            for new, old in SAME_WORK.items() if new in kinds and old in kinds]
    face, said = (next((configs[n.id] for n in d.nodes if n.type == t and n.id in configs), None)
                  for t in ("select_avatar", "select_voice"))
    if face and said and "inherit" not in (face.mode, said.mode) and face.mode != said.mode:  # type: ignore[attr-defined]
        out.append(_issue("SELECTION_MODES_DIFFER", "presenter and voice are both chosen manually or both automatically",
                          next(n.id for n in d.nodes if n.type == "select_voice")))
    narration = next((configs[n.id] for n in d.nodes if n.type == "generate_narration" and n.id in configs), None)
    if narration and "generate_presenter_video" in kinds and getattr(narration, "engine", None) == "none":
        out.append(_issue("PRESENTER_WITHOUT_SPEECH", "a presenter video needs its narration",
                          next(n.id for n in d.nodes if n.type == "generate_narration")))
    return out


def studio_plan(d: Definition) -> dict[str, Any] | None:
    """What the studio steps of a workflow say about presenter, voice and engines (``production_b9c.StudioRun``)."""
    by = {n.type: n for n in d.nodes if n.type in STUDIO}
    if not by:
        return None
    cfg = {t: CATALOG[t].config.model_validate(n.config).model_dump() for t, n in by.items()}
    pref: dict[str, Any] = {}
    for node, field, setting in (("select_avatar", "mode", "mode"), ("select_voice", "mode", "mode"),
                                 ("select_avatar", "avatar_id", "avatar"), ("select_voice", "speech_model", "speech_model"),
                                 ("generate_narration", "engine", "narration"),
                                 ("generate_presenter_video", "engine", "presenter_engine"),
                                 ("generate_b_roll", "engine", "broll"), ("generate_motion_graphics", "engine", "motion")):
        if (v := cfg.get(node, {}).get(field)) not in (None, "inherit"):
            pref[setting] = v
    if voice := cfg.get("select_voice", {}).get("voice_id"):
        pref["voices"] = {d.settings.language.split("-")[0]: voice}
    return {"preferences": pref or None,
            "presenter": None if {"generate_presenter_video", "presenter_generation"} & {n.type for n in d.nodes} else False}


def sub_workflows(raw: dict[str, Any]) -> list[tuple[str, str]]:
    """``(node id, automation id)`` of every sub-workflow node of a stored definition."""
    return [(str(n.get("id")), str((n.get("config") or {}).get("automation_id")))
            for n in raw.get("nodes") or [] if isinstance(n, dict) and n.get("type") == "sub_workflow"]


_VOICE_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def _narration_issues(st: AutomationSettings, allowed: set[str]) -> list[dict[str, Any]]:
    n = st.narration
    if n is None:
        return []
    out: list[dict[str, Any]] = []
    for lang, voice in n.voices.items():
        if lang not in NARRATION_LANGUAGES:
            out.append(_issue("NARRATION_LANGUAGE_UNSUPPORTED", f"narration voices support {list(NARRATION_LANGUAGES)},"
                              f" not {lang!r}"))
        if not isinstance(voice, str) or not _VOICE_ID.match(voice):
            out.append(_issue("NARRATION_VOICE_INVALID", f"voice id for {lang!r} is not a provider voice id"))
    if n.provider == "openai" and "openai" not in allowed:
        out.append(_issue("PROVIDER_NOT_AUTHORIZED", "narration provider 'openai' is not authorized for this client"))
    if n.provider in ("mock", "none") and n.voices:
        out.append(_issue("NARRATION_VOICE_WITHOUT_PROVIDER", "voices are only used by a narration provider"))
    lang = st.language.split("-")[0]
    if n.provider == "elevenlabs" and lang not in NARRATION_LANGUAGES:
        out.append(_issue("NARRATION_LANGUAGE_UNSUPPORTED", f"automation language {st.language!r} has no EN/HI voice"))
    return out


def narration_plan(st: AutomationSettings) -> dict[str, Any] | None:
    """The run plan's narration block: requested vs effective (always mock while paid execution is OFF)."""
    n = st.narration
    if n is None:
        return None
    lang = st.language.split("-")[0]
    return {"requested_provider": n.provider, "effective_provider": "none" if n.provider == "none" else "mock",
            "language": lang, "voice_id": n.voices.get(lang), "voices": dict(sorted(n.voices.items())),
            "held": [] if n.provider in ("mock", "none") else [f"narration:{n.provider}"],
            "consent": "NOT_CHECKED", "paid_execution": False,
            "reason": "paid provider execution is OFF: narration runs on the mock provider"}


def requested_real_providers(raw_or_def: dict[str, Any] | Definition) -> list[str]:
    d = raw_or_def if isinstance(raw_or_def, Definition) else Definition.model_validate(raw_or_def)
    return sorted(f"{op}:{p}" for op, p in d.settings.provider_preferences.model_dump().items() if p != "mock")


def _descendants(i: str, succs: dict[str, list[str]]) -> set[str]:
    out, stack = set(), list(succs.get(i, []))
    while stack:
        x = stack.pop()
        if x not in out:
            out.add(x)
            stack.extend(succs.get(x, []))
    return out


def estimate(d: Definition, configs: dict[str, _Cfg] | None = None) -> dict[str, Any]:
    lines = []
    for n in d.nodes:
        spec = CATALOG.get(n.type)
        if spec is None or not spec.calls_provider:
            continue
        cfg = (configs or {}).get(n.id)
        if cfg is None:
            try:
                cfg = spec.config.model_validate(n.config)
            except ValidationError:
                continue
        lines.append({"node": n.id, "type": n.type, "provider": getattr(cfg, "provider", "mock"),
                      "ceiling_microcredits": int(getattr(cfg, "max_microcredits", 0))})
    total = sum(x["ceiling_microcredits"] for x in lines)
    real = any(x["provider"] != "mock" for x in lines)
    return {"basis": "CONFIGURED_CEILING_NOT_A_PRICE", "lines": lines, "ceiling_microcredits": total,
            "mock_cost_microcredits": 0 if not real else None, "real_execution_authorized": False}


def mandatory_controls() -> list[str]:
    return list(MANDATORY)


def possible_formats(own: str, present: set[str]) -> list[str]:
    """The formats an automation with these nodes can produce: its own, and every other one a routing rule could take."""
    from brain_nexus.workflows.automation.routing import RouteThen, RouteWhen

    return [f for f in FORMAT_PIPELINE if f == own or not rule_issues(
        [RoutingRule(name="learned", when=RouteWhen(trigger="manual"), then=RouteThen(content_format=f))], own,
        FORMAT_PIPELINE, present)]


def compile_plan(raw: dict[str, Any], validation: dict[str, Any]) -> dict[str, Any]:
    """Compile a **valid** definition onto the production-run pipeline. Refuses an invalid one."""
    if not validation.get("valid"):
        raise ValueError("cannot compile an invalid definition")
    d = Definition.model_validate(raw)
    nodes = {n.id: n for n in d.nodes}
    steps = [{"node": i, "type": nodes[i].type, "category": CATALOG[nodes[i].type].category,
              "execution": _binding(nodes[i].type)} for i in validation["order"]]
    st = d.settings
    approvals = max([st.approval_requirements.min_approvers]
                    + [int(n.config.get("approvers_required", 1)) for n in d.nodes if n.type == "human_approval"])
    prefs = st.provider_preferences.model_dump()
    m43: dict[str, Any] = {}  # Mission 43: only what is configured, so an older definition compiles unchanged
    if st.topic_source == "knowledge":  # the opportunity-scoring node's own floor, when a person set one
        floor = next((n.config["min_score"] for n in d.nodes if n.type == "opportunity_scoring"
                      and "min_score" in n.config), 0.0)
        m43["topic_selection"] = {"source": "knowledge", "on_no_topic": st.on_no_topic, "min_score": floor}
    elif st.topic_source == "queue":
        m43["topic_from"] = "queue"
    if st.format_source == "learning":
        have = {n.type for n in d.nodes}
        m43["format_selection"] = {"source": "learning", "own": st.content_format,
                                   "possible": possible_formats(st.content_format, have)}
    if st.routing_rules:
        m43["routing_rules"] = [r.model_dump(mode="json") for r in st.routing_rules]
    if st.failure_policy != FailurePolicy():
        m43["failure_policy"] = st.failure_policy.model_dump()
    by_type = {n.type: n for n in d.nodes}  # the node forms of the same two policies
    if (n := by_type.get("conditional_branch")) is not None:
        m43["routing_rules"] = [r.model_dump(mode="json") for r in BranchCfg.model_validate(n.config).rules]
    if (n := by_type.get("error_handling")) is not None:
        m43["failure_policy"] = ErrorCfg.model_validate(n.config).model_dump()
    after = [{"node": i, "type": nodes[i].type, **(SubWorkflowCfg.model_validate(nodes[i].config).model_dump()
                                                 if nodes[i].type == "sub_workflow" else {})}
             for i in validation["order"] if nodes[i].type in AFTER_RUN]
    if after:
        m43["after_run"] = after
    if (studio := studio_plan(d)) is not None:
        m43["studio"] = studio
    event = next((n.config.get("event") for n in d.nodes if n.type == "event_trigger"), None)
    if event:
        m43["event"] = event
    return {**m43, "engine": "production_run", "pipeline": FORMAT_PIPELINE[st.content_format],
            "ai_mode": "mock", "topic_hint": st.topic_hint, "budget_microcredits": st.budget_microcredits,
            "presenter": any(work_of(n.type) == "presenter_generation" for n in d.nodes), "steps": steps,
            "publication": "PREPARED_HELD", "definition_sha256": sha256(raw),
            # Mission 38: what the pipeline consumes vs what is recorded as context only (honest about support)
            "pipeline_inputs": {"pipeline": FORMAT_PIPELINE[st.content_format], "ai_mode": "mock",
                                "topic": st.topic_hint, "max_microcredits": st.budget_microcredits},
            "topic_rotation": [t.strip() for t in st.topic_rotation],
            "context_only": {"language": st.language, "audience": st.audience,
                             "creative_profile_id": st.creative_profile_id,
                             "content_categories": list(st.content_categories),
                             "content_instructions": quarantine_instructions(st.content_instructions),
                             "note": "language, audience and content instructions shape the piece; the instructions are untrusted "
                                     "wishes about wording and emphasis and never change a control"},
            "providers": {"requested": prefs, "effective": {k: "mock" for k in prefs},
                          "held": sorted(f"{k}:{v}" for k, v in prefs.items() if v != "mock"),
                          "reason": "paid provider execution is OFF: every operation runs on the mock provider"},
            "approval": {"min_approvers": approvals,
                         "stages": list(dict.fromkeys(list(MANDATORY_APPROVAL["stages"])
                                                      + list(st.approval_requirements.stages))),
                         "independent": True, "mandatory_minimum": {"min_approvers": 1, "stages": ["content"]}},
            "budget_limits": {"monthly_budget_microcredits": st.monthly_budget_microcredits,
                              **st.budget_limits.model_dump()},
            "narration": narration_plan(st)}  # Mission 39 lane J (None when not configured)


def _binding(t: str) -> str:
    return {
        "schedule_trigger": "automation_scheduler", "manual_trigger": "api", "event_trigger": "approved_event",
        "research": "production.stage.research", "opportunity_scoring": "production.stage.opportunities",
        "central_brain": "production.stage.topic_selection", "script_generation": "production.stage.script",
        "image_generation": "production.stage.creative_assets", "voice_generation": "production.stage.voice",
        "presenter_generation": "production.stage.presenter (video_jobs)",
        "media_rendering": "media.render (media worker)", "subtitle_generation": "media.subtitles",
        "financial_claim_validation": "production.stage.claims_check",
        "quality_assurance": "production.stage.qa", "human_approval": "approvals (independent human)",
        "scheduling_preparation": "calendar.schedule_intent", "authorized_publication": "platform.work_order (HELD)",
        "analytics": "analytics.recorded_imports", "optimization_proposals": "analytics.proposals (approval)",
        "conditional_branch": "automation.routing (once, when the run is created)",
        "error_handling": "automation.failure_policy (Temporal timers)",
        "brand_memory_storage": "memory.content_history (quarantined, pending approval)",
        "sub_workflow": "automation.child_run (Temporal)",
        "select_avatar": "studio.selection (stored with the run)", "select_voice": "studio.selection (stored with the run)",
        "generate_narration": "production.stage.voice", "generate_presenter_video": "production.stage.presenter (video_jobs)",
        "generate_b_roll": "production.stage.composition (scene clips)",
        "generate_motion_graphics": "production.stage.composition (motion graphics)",
        "compose_video": "media.render (media worker)", "quality_review": "production.stage.qa",
        "store_media": "media.store (brand library)", "preview_output": "media.library (dashboard preview)",
    }[t]


AFTER_RUN = ("brand_memory_storage", "sub_workflow")
_SIMULATED = (" An automation always uses the simulated provider in development mode: a schedule cannot place a paid order."
              " Real media are ordered in a run that a named person starts in real mode.")
# What each node really does, in words a person reads in the editor. "when": create = as the run is created; run =
# a stage of the production run; after = after the run ended without a failure; approved = only after a person
# approved the content, outside the run; later = nothing during the run.
EXECUTES: dict[str, tuple[str, str]] = {
    "schedule_trigger": ("create", "Starts a run at each slot of the automation's schedules."),
    "manual_trigger": ("create", "A person starts each run."),
    "event_trigger": ("create", "New research or an accepted content request starts a run."),
    "conditional_branch": ("create", "The first matching rule sets the format, sets where the topic comes from, or holds"
                                     " the run for a person. The decision is recorded with the run."),
    "research": ("run", "The production run's research stage, on approved stored sources."),
    "opportunity_scoring": ("run", "Ranks topic candidates. Its minimum score applies when the topic comes from stored"
                                   " knowledge."),
    "central_brain": ("run", "Chooses the topic and plans the run."),
    "script_generation": ("run", "Writes the script or copy. Mock provider in this sandbox."),
    "image_generation": ("run", "Creates the images. Mock provider in this sandbox."),
    "voice_generation": ("run", "Creates the narration. Mock provider in this sandbox."),
    "presenter_generation": ("run", "Creates the presenter video. Mock provider in this sandbox."),
    "media_rendering": ("run", "Renders the media file on the media worker."),
    "subtitle_generation": ("run", "Creates the subtitles with the media."),
    "financial_claim_validation": ("run", "Checks every claim. Always runs."),
    "quality_assurance": ("run", "Checks quality. Always runs."),
    "human_approval": ("run", "The run stops here until an independent person decides."),
    "scheduling_preparation": ("approved", "Prepares a calendar slot for the approved content."),
    "authorized_publication": ("approved", "Prepares the publication and holds it. Nothing is sent: live publishing is"
                                           " off."),
    "analytics": ("later", "Nothing during the run. Imported results are linked to the content later."),
    "optimization_proposals": ("later", "Nothing during the run. Results lead to proposals that a person decides on."),
    "error_handling": ("after", "After a failed scheduled or event run: waits, then tries again, at most 3 attempts in"
                                " total. A held run is never repeated."),
    "brand_memory_storage": ("after", "Adds the run's topic to the brand's content history, marked as pending approval."
                                      " It never becomes knowledge by itself."),
    "sub_workflow": ("after", "Starts one run of another active, approved automation of this brand. That run has its own"
                              " checks, budget and approval."),
    "select_avatar": ("run", "Chooses the presenter from the studio preferences: the named one, or the best match with its"
                             " reasons. The choice is stored with the run and can be replaced until something is ordered."),
    "select_voice": ("run", "Chooses the voice for the language of the automation, to fit the presenter. The choice is stored"
                            " with the run and can be replaced until something is ordered."),
    "generate_narration": ("run", "Creates the spoken narration." + _SIMULATED),
    "generate_presenter_video": ("run", "Creates the presenter video with the chosen avatar and engine." + _SIMULATED),
    "generate_b_roll": ("run", "Creates moving background scenes, or animates the pictures." + _SIMULATED),
    "generate_motion_graphics": ("run", "Creates charts and motion graphics. Our own engine draws financial figures."
                                        + _SIMULATED),
    "compose_video": ("run", "Puts words, pictures, clips and sound together on the media worker."),
    "quality_review": ("run", "Checks quality. Always runs."),
    "store_media": ("run", "Keeps the files in the brand's media library, each with its fingerprint and origin."),
    "preview_output": ("run", "Shows the finished files here and in the Content Command Center."),
}


# ---- version comparison ---------------------------------------------------------------------------------------------
def _flat(v: Any, at: str = "") -> dict[str, Any]:
    if isinstance(v, dict):  # an empty block says nothing
        out: dict[str, Any] = {}
        for k in v:
            out |= _flat(v[k], f"{at}.{k}" if at else str(k))
        return out
    return {at: v}


def _changes(a: dict[str, Any], b: dict[str, Any]) -> list[dict[str, Any]]:
    x, y = (_flat(v) if v else {} for v in (a, b))
    return [{"field": k, "kind": "added" if k not in x else "removed" if k not in y else "changed",
             "from": x.get(k), "to": y.get(k)} for k in sorted(set(x) | set(y))
            if (k in x) != (k in y) or x.get(k) != y.get(k)]


def diff(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """What changes from definition ``a`` to ``b``. Layout and grouping are reported apart: they change nothing a run does."""
    na, nb = ({n["id"]: n for n in d.get("nodes") or []} for d in (a, b))
    ea, eb = ({(e["from"], e["to"]) for e in d.get("edges") or []} for d in (a, b))
    both = [i for i in na if i in nb]
    changed = []
    for i in both:
        c = _changes({"type": na[i]["type"], "config": na[i].get("config") or {}},
                     {"type": nb[i]["type"], "config": nb[i].get("config") or {}})
        if c:
            changed.append({"id": i, "type": nb[i]["type"], "changes": c})
    def node(n):
        return {"id": n["id"], "type": n["type"], "config": n.get("config") or {}}
    out = {"nodes": {"added": [node(nb[i]) for i in nb if i not in na], "removed": [node(na[i]) for i in na if i not in nb],
                     "changed": changed},
           "edges": {"added": [{"from": s, "to": t} for s, t in sorted(eb - ea)],
                     "removed": [{"from": s, "to": t} for s, t in sorted(ea - eb)]},
           "settings": _changes(a.get("settings") or {}, b.get("settings") or {}),
           "layout_changed": [i for i in both if any(na[i].get(k) != nb[i].get(k) for k in ("position", "group"))]}
    out["identical"] = not (out["nodes"]["added"] or out["nodes"]["removed"] or changed or ea ^ eb or out["settings"])
    return out


# ---- templates ----------------------------------------------------------------------------------------------------
def _linear(types: list[tuple[str, dict[str, Any]]]) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    nodes, edges = [], []
    for i, (t, cfg) in enumerate(types):
        nid = f"{t}_{i}" if t not in [x[0] for x in types[:i]] else f"{t}_{i}b"
        nodes.append({"id": nid, "type": t, "config": cfg, "position": {"x": 40.0 + 220 * i, "y": 120.0}})
        if i:
            edges.append({"from": nodes[i - 1]["id"], "to": nid})
    return nodes, edges


_CORE = [("research", {}), ("opportunity_scoring", {}), ("central_brain", {}), ("script_generation", {})]
_TAIL = [("financial_claim_validation", {}), ("quality_assurance", {}), ("human_approval", {}),
         ("scheduling_preparation", {}), ("authorized_publication", {})]
TEMPLATES: dict[str, dict[str, Any]] = {
    "whatsapp_educational": {"label": "WhatsApp educational post", "format": "whatsapp_text",
                             "chain": _CORE + _TAIL},
    "youtube_short": {"label": "YouTube Short", "format": "youtube_short",
                      "chain": _CORE + [("voice_generation", {}), ("media_rendering", {"profile": "shorts_1080x1920"}),
                                        ("subtitle_generation", {})] + _TAIL},
    "youtube_longform_presenter": {"label": "YouTube long-form with AI presenter", "format": "presenter_video",
                                   "chain": _CORE + [("financial_claim_validation", {}), ("presenter_generation", {}),
                                                     ("media_rendering", {"profile": "longform_1920x1080"}),
                                                     ("subtitle_generation", {}), ("quality_assurance", {}),
                                                     ("human_approval", {}), ("scheduling_preparation", {}),
                                                     ("authorized_publication", {})]},
    "youtube_short_resilient": {"label": "YouTube Short with retries and brand memory", "format": "youtube_short",
                                "chain": _CORE + [("voice_generation", {}),
                                                  ("media_rendering", {"profile": "shorts_1080x1920"}),
                                                  ("subtitle_generation", {})] + _TAIL,
                                "side": [("quality_assurance", "error_handling", {"max_attempts": 3}),
                                         ("quality_assurance", "brand_memory_storage", {})]},
    "static_graphic": {"label": "Static graphic", "format": "static_graphic",
                       "chain": _CORE + [("image_generation", {}), ("media_rendering", {"profile": "static_1080x1080"})]
                       + _TAIL},
    "youtube_short_studio": {"label": "YouTube Short with Avatar & Voice Studio", "format": "youtube_short",
                             "chain": _CORE + [(t, {}) for t in STUDIO[:6]] + [
                                 ("compose_video", {"profile": "shorts_1080x1920"}), ("financial_claim_validation", {}),
                                 ("quality_review", {}), ("store_media", {}), ("preview_output", {})] + _TAIL[2:]},
    "carousel": {"label": "Carousel", "format": "carousel",
                 "chain": _CORE + [("image_generation", {}), ("media_rendering", {"profile": "carousel_1080x1350"})]
                 + _TAIL},
}


def template_definition(template_id: str, *, trigger: str = "schedule_trigger", **settings: Any) -> dict[str, Any]:
    t = TEMPLATES.get(template_id)
    if t is None:
        raise KeyError(template_id)
    chain = [(trigger, {})] + t["chain"]
    nodes, edges = _linear(chain)
    for k, (after, kind, cfg) in enumerate(t.get("side", ())):  # nodes beside the main line
        src = next(n for n in nodes if n["type"] == after)
        nodes.append({"id": kind, "type": kind, "config": cfg,
                      "position": {"x": src["position"]["x"], "y": 280.0 + 140 * k}})
        edges.append({"from": src["id"], "to": kind})
    budget = sum(int(CATALOG[n["type"]].config.model_validate(n["config"]).max_microcredits)  # type: ignore[attr-defined]
                 for n in nodes if CATALOG[n["type"]].calls_provider)
    return {"schema_version": SCHEMA_VERSION, "nodes": nodes, "edges": edges,
            "settings": {"content_format": t["format"], "budget_microcredits": max(budget, 1), **settings}}


def catalog_view() -> list[dict[str, Any]]:
    return [{"type": s.type, "category": s.category, "label": s.label, "operation": s.operation,
             "accepts": sorted(s.accepts), "calls_provider": s.calls_provider, "mandatory": s.type in MANDATORY,
             "config_schema": s.config.model_json_schema(), "execution": _binding(s.type),
             "executes": EXECUTES[s.type][1], "when": EXECUTES[s.type][0], "max_count": s.max_count,
             "feeds": sorted(t.type for t in CATALOG.values() if s.type in t.accepts)} for s in CATALOG.values()]
