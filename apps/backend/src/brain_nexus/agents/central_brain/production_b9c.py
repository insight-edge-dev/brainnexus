"""Central Brain content-production runs (Batch 9 lane 3; sandbox, pre-T00).

A production run is the Central Brain coordinating one complete piece of content, end to end, as a first-class
backend capability. It chains EXISTING workflows, services and contracts (nothing here re-implements a gate):

  1 research (W02/W03)            2 opportunity discovery       3 topic selection          4 content strategy
  5 agent delegation (registry plan + generation run)           6 script / copy generation 7 brand memory retrieval
  8 claim extraction              9 evidence matching (claims_b8b)                     10 compliance assistance
 11 creative direction           12 image generation (gateway image task)             13 voiceover (gateway speech)
 14 video composition / rendering (existing local renderers)                            15 content evaluation
 16 independent approval (never decided here)                17 scheduling preparation (W14, NOT_PUBLISHED)
 18 performance analysis (W16, recorded evidence only)       19 optimization proposal (W18; HELD on synthetic)

Pipelines: ``whatsapp`` (W06), ``shorts`` (W09), ``longform`` (W08), ``static`` (W10), ``carousel`` (W10 carousel).

Each stage records ``status`` (PASS / HELD / BLOCKED / FAILED / WAITING / NOT_APPLICABLE / PENDING), a reason,
evidence, artifacts, rendered media references and its **provenance**: ``deterministic`` | ``mock`` (synthetic, never
AI output) | ``real`` (provider + model + provider request ref; only when every real gate passed).

Waiting points: stage 16 waits for an INDEPENDENT approver to decide the generated asset through the existing
``/sandbox/v1/approvals`` endpoint (the coordinator never approves; self-approval stays refused there); stage 18 waits
for recorded first-party observations (``advance`` with ``observations``) and then for the W16 report's independent
decision. ``advance`` resumes from the first unfinished stage. The run's durable record is a row of the Central Brain
execution projection (``brain_executions``: forced RLS, append-only events, HMAC-chained audit); every downstream
workflow keeps its own Temporal-backed execution. Nothing here publishes, spends real money or approves anything.
"""

from __future__ import annotations

import contextvars
import dataclasses
import hashlib
import json
import logging
import os
import re
import tempfile
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text

from brain_nexus.agents.central_brain import brand_voice, production_script, role_context, signal_piece, wording
from brain_nexus.agents.central_brain.contracts import ExecutionStatus
from brain_nexus.agents.central_brain.model_tasks import ModelTaskCancelled, ModelTaskHeld
from brain_nexus.agents.central_brain.production_b9c_ai import ORIGIN, StageAI
from brain_nexus.agents.central_brain.production_b9c_dispatch import STAGE, AsgiClient, CallerApi
from brain_nexus.agents.central_brain.production_package import build_package, pipeline_view, stage_cost
from brain_nexus.agents.central_brain.signal_piece import SignalRef
from brain_nexus.agents.central_brain.skills_analytics import beyond_reporting
from brain_nexus.connectors import client_spend
from brain_nexus.core import brand_words, content_strategy, property_gate, work_control
from brain_nexus.core.authz import why_not_property
from brain_nexus.media.provider_pipeline import PipelineOverride
from brain_nexus.scenarios.api import ApiError, Identity
from brain_nexus.scenarios.records import StageRecord, StageStatus
from brain_nexus.scenarios.runner import ARTICLE, SCENARIOS, ScenarioRunner, ScenarioSpec, _Held, is_financial
from brain_nexus.workflows import step_slots

log = logging.getLogger(__name__)

KIND = "production_run_b9c"
VERSION = "b9c-1"
STAGES: tuple[tuple[int, str, str], ...] = (
    (1, "research", "Research (W02/W03)"),
    (2, "opportunity_discovery", "Opportunity discovery"),
    (3, "topic_selection", "Topic selection"),
    (4, "content_strategy", "Content strategy"),
    (5, "agent_delegation", "Agent delegation (registry plan)"),
    (6, "script_generation", "Script / copy generation"),
    (7, "brand_memory", "Brand memory retrieval"),
    (8, "claim_extraction", "Claim extraction"),
    (9, "evidence_matching", "Evidence matching"),
    (10, "compliance", "Compliance assistance"),
    (11, "creative_direction", "Creative direction"),
    (12, "image_generation", "Image generation"),
    (13, "voiceover", "Voiceover generation"),
    (14, "video_composition", "Video composition / media rendering"),
    (15, "evaluation", "Content evaluation"),
    (16, "approval", "Independent approval"),
    (17, "scheduling", "Scheduling preparation (W14)"),
    (18, "performance", "Performance analysis (W16)"),
    (19, "optimization", "Optimization proposal (W18)"),
)
StageState = Literal["PENDING", "PASS", "HELD", "BLOCKED", "FAILED", "WAITING", "NOT_APPLICABLE"]
FINAL = frozenset({"PASS", "HELD", "BLOCKED", "FAILED", "NOT_APPLICABLE"})
Pipeline = Literal["whatsapp", "shorts", "longform", "static", "carousel", "article"]
SPECS: dict[str, ScenarioSpec] = {**SCENARIOS, "article": ARTICLE}  # what a production run makes
RunStatus = Literal["QUEUED", "RUNNING", "AWAITING_APPROVAL", "AWAITING_EVIDENCE", "AWAITING_REVIEW", "COMPLETED",
                    "COMPLETED_WITH_HOLDS", "REJECTED", "FAILED"]
DETERMINISTIC = {"kind": "deterministic", "synthetic": True, "ai_generated": False}


def runs_dir() -> Path:
    """Artifacts of production runs: ``BN_PRODUCTION_RUNS_DIR`` (never the repository)."""
    return Path(os.environ.get("BN_PRODUCTION_RUNS_DIR") or Path(tempfile.gettempdir()) / "brain_nexus_production")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


# ---- API models ------------------------------------------------------------------------------------------------
class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Observation(_In):
    """A recorded first-party observation (W16 contract fields). ``synthetic`` must be stated honestly."""

    observation_id: str = Field(min_length=1, max_length=128)
    platform: str = Field(min_length=1, max_length=32)
    metric: str = Field(min_length=1, max_length=64)
    value: float
    unit: str = Field(default="count", max_length=32)
    measure_class: str = Field(default="native", max_length=32)
    window_start_at: str
    window_end_at: str
    observed_at: str
    source: str = Field(min_length=1, max_length=64)
    evidence_ref: str = Field(min_length=1, max_length=300)
    synthetic: bool
    missing_reason: str | None = None


class StudioRun(_In):
    """Avatar & Voice Studio (PROPOSED ADR-0074): what the steps of the workflow or the person who starts the run say about
    presenter and voice. Only what the client may choose has an effect."""

    selection_id: str | None = Field(default=None, pattern=r"^[0-9a-f-]{36}$", description="a choice stored beforehand")
    account_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$", description="the channel")
    category: str | None = Field(default=None, max_length=120)
    audience: str | None = Field(default=None, max_length=300)
    presenter: bool | None = None  # False: no step of the workflow makes a presenter video
    preferences: PipelineOverride | None = None


DesignFormat = Literal["faceless_short", "presenter_short", "hybrid_short", "motion_graphic", "longform_education", "carousel",
                       "educational_graphic", "social_static", "financial_infographic", "youtube_thumbnail"]


Background = Literal["auto", "studio", "category_place", "motion_graphics", "brand_colour"]


class DesignAsk(_In):
    """Mission 44: which kind of piece of the pipeline is made, the calculation its figures come from, and what is behind
    the presenter and the words. ``category_place``: a working environment of the brand's own category."""

    format: DesignFormat | None = None
    calc_kind: str | None = Field(default=None, max_length=40)
    calc_inputs: dict[str, float] | None = Field(default=None, max_length=8)
    background: Background = "auto"  # auto: the creative engine decides scene by scene


class ProductionRunCreate(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    property_id: str | None = Field(default=None, max_length=128)
    pipeline: Pipeline
    topic: str = Field(default="Risk management basics for forex beginners", min_length=3, max_length=200)
    # Mission 43: "knowledge" = the topic is chosen from the brand's approved stored knowledge, with ``topic`` as the
    # theme (``topic_choice``); without a qualifying item the run HOLDs or uses the requested topic, as set here
    topic_source: Literal["requested", "knowledge"] = "requested"
    on_no_topic: Literal["hold", "use_requested"] = "hold"
    min_topic_score: float = Field(default=0.0, ge=0, le=1)
    planned_date: date | None = None
    slot_local: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    ai_mode: Literal["deterministic", "mock", "real"] = "mock"
    max_microcredits: int | None = Field(default=None, ge=1)
    # Mission 39 lane E: the automation that started the run (selects its provider pipeline: OpenAI -> ElevenLabs ->
    # HeyGen, ``media/provider_pipeline``). Optional; absent = the brand / default selection.
    automation_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
    # Mission 39 lane J: the automation's narration language / voice (EN/HI). Optional; consent is checked by the
    # voiceover route before any provider request (fail closed); a mock run stays mock.
    narration_language: Literal["en", "hi"] | None = None
    # Mission 44: the language of the whole piece (text, narration, captions, media). Absent = not asked for. A run
    # that cannot be made in it HOLDs with the reason; it never returns another language instead.
    language: Literal["en", "hi"] | None = None
    narration_voice_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,128}$")
    studio: StudioRun | None = None
    design: DesignAsk | None = None
    # what a real run asks the language model for: everything it can answer, or only the words of the piece
    ai_scope: Literal["all", "script"] = "all"
    # Mission 45: how the client would like the piece (untrusted; ``brand_voice``): wording, emphasis and order only
    wishes: str | None = Field(default=None, max_length=2000)
    # Mission 45 (PROPOSED): an update for a WhatsApp channel that is words and no file; nothing is drawn, spoken or rendered.
    # Mission 47 (C065, PROPOSED): an article is always words only; it is set here, whatever was sent
    text_only: bool = False
    # Mission 45 (C012, C097): the approved observation this piece is made from; what it says is read from the stored run
    from_signal: SignalRef | None = None
    # Mission 45 (T015): what this piece is for although one about nearly the same subject is planned; a person says it
    other_purpose: str | None = Field(default=None, min_length=3, max_length=300)

    @model_validator(mode="before")
    @classmethod
    def _an_article_is_words(cls, v: Any) -> Any:
        return {**v, "text_only": True} if isinstance(v, dict) and v.get("pipeline") == "article" else v

    @model_validator(mode="after")
    def _made_by_pipeline(self) -> "ProductionRunCreate":
        if self.text_only and (self.pipeline not in ("whatsapp", "article") or self.design or self.studio):
            raise ValueError("only a WhatsApp update or an article can be text only, and it has no design, presenter or voice")
        if self.pipeline == "article" and (self.planned_date or self.slot_local):
            raise ValueError("an article has no day in the calendar: publishing on the website is switched off")
        from brain_nexus.agents.central_brain.production_design import FORMAT, MAKES

        want = self.design.format if self.design else None
        if want and want != FORMAT[self.pipeline][0] and want not in MAKES.get(self.pipeline, ()):
            raise ValueError(f"the pipeline {self.pipeline} does not make a {want}")
        return self


class ProductionAdvance(_In):
    observations: list[Observation] = Field(default_factory=list, max_length=50)


class ProductionRecoveryRequest(_In):
    """Final mission fm-3-brain: ask W24 (bounded recovery) to assess the run's generation execution."""

    trigger: Literal["worker_failure", "lost_heartbeat", "timeout", "connector_error", "service_restart",
                     "corrupted_job", "storage_failure"] = "worker_failure"
    requested_action: Literal["assess", "resume", "rollback"] = "assess"
    note: str | None = Field(default=None, min_length=3, max_length=500)


class StageOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    key: str
    name: str
    status: StageState
    reason: str
    provenance: dict[str, Any]
    evidence: dict[str, Any]
    artifacts: list[str]
    media: list[dict[str, Any]]
    started_at: str | None
    finished_at: str | None
    # home lane C (2026-12-21): per-stage timing, input/output refs, error + recovery, estimated provider cost bound
    duration_ms: int | None = None
    inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    error: dict[str, Any] | None = None
    cost: dict[str, Any] = Field(default_factory=dict)


# ---- home lane C (2026-12-21): content pipeline, package, assets, approval and cost views (additive) -------------
class ProductionPipelineStage(BaseModel):
    """One of the fifteen content-pipeline stages (derived from the nineteen run stages + the package)."""

    model_config = ConfigDict(extra="forbid")

    index: int
    key: str
    name: str
    status: StageState
    reason: str
    source_stages: list[int]
    started_at: str | None
    finished_at: str | None
    duration_ms: int | None
    errors: list[dict[str, Any]]
    outputs: list[str]
    package_items: list[str]
    provider_requests: int
    estimated_upper_bound_units: int
    real_spent_microcredits: int | None
    synthetic: bool = True  # False: a run in real mode


class ProductionAsset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage_key: str
    role: str | None
    mime_type: str | None
    asset_sha256: str | None
    file: str | None
    synthetic: bool
    publish: str | None


class ProductionApprovalView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: StageState
    approval_id: str | None
    decision: str | None
    approver_kind: str | None
    asset_hash: str | None
    endpoint: str | None
    decided_by_this_run: Literal[False] = False
    rule: str = ("an independent approver decides; the requester is refused SELF_APPROVAL; a SANDBOX_SYNTHETIC "
                 "approval never satisfies the release_human gate")


class ProductionCostEstimate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_requests: int
    mock_requests: int
    real_requests: int
    reserved_units: int
    estimated_upper_bound_units: int
    estimated_upper_bound_microcredits: int | None
    real_spent_microcredits: int | None
    real_rate_status: str
    per_stage: list[dict[str, Any]]
    real_spend_authorized: bool = False
    synthetic: bool = True  # False: a run in real mode


# ---- Final mission fm-3-brain: "what the AI is doing" (typed, snake_case, derived from the stored stages) ----------
class ProductionActivityStage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    key: str
    name: str
    status: StageState


class ProductionActivityRole(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_id: str | None
    role_id: str | None
    capability_id: str | None
    status: str | None


class ProductionActivityOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage_index: int
    stage_key: str
    status: StageState
    summary: str
    provenance_kind: str
    origin: str
    ai_generated: bool


class ProductionActivityAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["independent_approval", "recorded_observations"]
    stage_key: str
    approval_id: str | None
    endpoint: str
    rule: str


class ProductionActivityHold(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage_index: int
    stage_key: str
    status: StageState
    reason: str


class ProductionStatusCount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    count: int


class ProductionOriginCount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str
    count: int


class ProductionActivityBudget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mock_reserved_units: int
    mock_used_units: int
    provider_requests: int
    mock_requests: int
    real_requests: int
    real_spent_microcredits: int | None
    run_ceiling_microcredits: int | None
    real_spend_authorized: bool = False


class ProductionModelAuthority(BaseModel):
    """Model output never decides these (ADR-0029 output guard + deterministic gates); constant by design."""

    model_config = ConfigDict(extra="forbid")

    can_approve: Literal[False] = False
    can_publish: Literal[False] = False
    can_authorize_spend: Literal[False] = False
    can_change_scope: Literal[False] = False
    guard_findings: int = 0


class ProductionRunActivity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phase: Literal["running", "waiting_for_human", "waiting_for_evidence", "finished"]
    headline: str
    current_stage: ProductionActivityStage | None
    active_component: str
    active_task_kind: str | None
    active_roles: list[ProductionActivityRole]
    workflow_id: str
    workflow_execution_id: str | None
    latest_output: ProductionActivityOutput | None
    required_action: ProductionActivityAction | None
    holds: list[ProductionActivityHold]
    budget: ProductionActivityBudget
    status_counts: list[ProductionStatusCount]
    origin_counts: list[ProductionOriginCount]
    ai_generated_stages: int
    model_authority: ProductionModelAuthority
    ai_mode: dict[str, Any]
    recovery_endpoint: str | None = None
    synthetic: bool = True  # False: a run in real mode


class ProductionRunOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    status: str                     # the execution-projection status (RUNNING / PREPARED / HELD / FAILED)
    run_status: RunStatus
    pipeline: Pipeline
    workflow_id: str
    brand_id: str
    property_id: str | None
    topic: str
    requested_topic: str | None = None                             # Mission 43: the theme when knowledge chose the topic
    topic_source: Literal["requested", "knowledge"] = "requested"
    channel_id: str
    requested_by: str
    waiting_for: dict[str, Any] | None
    ai: dict[str, Any]
    stages: list[StageOut]
    invariants: dict[str, Any]
    activity: ProductionRunActivity
    version: str
    created_at: str
    updated_at: str
    # home lane C (2026-12-21): additive views for the frontend (older clients ignore them)
    language: str | None = None  # Mission 44: the requested language (None: not asked for)
    test_run: bool = False  # Mission 44: a sandbox test of a workflow definition: no approval, no calendar, no content
    test: dict[str, Any] | None = None  # what was tested: definition hash, automation, version, topic
    pipeline_stages: list[ProductionPipelineStage] = Field(default_factory=list)
    package: dict[str, Any] | None = None
    assets: list[ProductionAsset] = Field(default_factory=list)
    approval: ProductionApprovalView | None = None
    cost_estimate: ProductionCostEstimate | None = None
    errors: list[dict[str, Any]] = Field(default_factory=list)
    published: Literal[False] = False
    real_spend_authorized: bool = False
    synthetic: bool = True  # False: a run in real mode


class ProductionRunSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    run_status: RunStatus
    pipeline: Pipeline
    brand_id: str
    topic: str
    counts: dict[str, int]
    status_counts: list[ProductionStatusCount] = Field(default_factory=list)  # fm-3-brain: list form of ``counts``
    package_complete: bool | None = None  # home lane C: None until the package is assembled (stage 14)
    language: str | None = None  # Mission 44
    test_run: bool = False  # Mission 44
    created_at: str
    synthetic: bool = True  # False: a run in real mode


class ProductionRunList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[ProductionRunSummary]
    synthetic: Literal[True] = True


class StageDef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    key: str
    name: str


class ProductionStageModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stages: list[StageDef]
    pipelines: dict[str, dict[str, Any]]
    statuses: list[str]
    provenance_kinds: list[str]
    synthetic: Literal[True] = True


def stage_model() -> dict[str, Any]:
    return {"stages": [{"index": i, "key": k, "name": n} for i, k, n in STAGES],
            "pipelines": {k: {"title": s.title, "workflow_id": s.workflow_id, "platform": s.platform,
                              "channel_no": s.channel_no, "format": s.fmt} for k, s in SPECS.items()},
            "statuses": ["PENDING", "PASS", "HELD", "BLOCKED", "FAILED", "WAITING", "NOT_APPLICABLE"],
            "provenance_kinds": ["deterministic", "mock", "real"], "synthetic": True}


class ProductionError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# ---- stage plumbing --------------------------------------------------------------------------------------------
@dataclass
class _Stage:
    index: int
    key: str
    name: str
    status: str = "PENDING"
    reason: str = ""
    provenance: dict[str, Any] = field(default_factory=lambda: dict(DETERMINISTIC))
    evidence: dict[str, Any] = field(default_factory=dict)
    artifacts: list[str] = field(default_factory=list)
    media: list[dict[str, Any]] = field(default_factory=list)
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None                       # home lane C
    inputs: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    error: dict[str, Any] | None = None
    cost: dict[str, Any] = field(default_factory=dict)


class _Waiting(Exception):
    def __init__(self, reason: str, waiting_for: dict[str, Any]):
        super().__init__(reason)
        self.reason, self.waiting_for = reason, waiting_for


class _NotApplicable(Exception):
    pass


def _trim(v: Any, depth: int = 0) -> Any:
    """Bounded evidence for the run record (full artifacts are files)."""
    if depth > 6:
        return "…"
    if isinstance(v, dict):
        return {k: _trim(x, depth + 1) for k, x in list(v.items())[:60]}
    if isinstance(v, (list, tuple)):
        return [_trim(x, depth + 1) for x in list(v)[:40]]
    if isinstance(v, str) and len(v) > 2000:
        return v[:2000] + "…"
    return v


# Persisted cross-stage state (ids only; everything else is re-read through the API).
LEAD_DAYS = 2  # a run without a requested date plans the first free slot from here on (time for the approval)
_STATE_KEYS = ("channel", "tenant_id", "entry", "run", "approval_id", "payload_sha256", "w16", "schedule",
               "knowledge", "spend_baseline", "title", "storyboard_ready",
               "package", "image_asset", "image_request",  # home lane C
               "selected_topic", "topic_choice",  # Mission 43: a resumed run keeps the topic it chose
               "delegation", "pass", "planned_on", "near", "language_hold",  # Mission 44: run by a worker, resumable without duplicates
               "draft_wording",  # sentences no named person has approved: such a piece can never be published
               "notices_used",  # Mission 47: digests of the approved notices the piece shows; one that ends holds it
               "design",  # Mission 43: brief, quality report and score of the designed media
               "script", "real_hold",  # Mission 44: the words of a real run, or why it stopped
               "text_only",  # Mission 45: the piece is words and no file (``media_status.TEXT_ONLY``)
               "ai_review",  # Mission 47: what the independent agents said about exactly this piece
               "paid", "media_cost",  # Mission 45: the confirmed maximum of a client's paid run; what its media cost
               "presenter_pipeline")  # Mission 38 lane F: automatic presenter pipeline (resumable)


def brand_theme(db: Any, tenant: str, brand: str) -> str | None:
    """Mission 43: the subject of a run that names no topic: the brand's own niche, never another client's."""
    with db.scoped(tenant, brand) as conn:
        return conn.execute(text("SELECT n.name FROM brand_niche_selections s JOIN taxonomy_nodes n USING (node_id)"
                                 " WHERE s.tenant_id=:t AND s.brand_id=:b AND s.status='active'"
                                 " ORDER BY s.is_primary DESC, s.selected_at LIMIT 1"),
                            {"t": tenant, "b": brand}).scalar()


def simulated(row: dict[str, Any]) -> bool:
    """A run in real mode has no stand-ins: what it cannot make for real it does not make. It is never a simulation."""
    return (row.get("objective") or {}).get("ai_mode") != "real"


def spends(res: dict[str, Any]) -> bool:
    """Was real money allowed for this run: confirmed as a paid run, or its script was bought (a development test)."""
    st = res.get("state") or {}
    return bool(st.get("paid") or st.get("script"))


@dataclasses.dataclass(frozen=True)
class PaidStart:
    """What a person confirmed, or a standing approval allows (``media.client_spending``; PROPOSED ADR-0076): the most the run
    may order from each provider. The database decides once more when the run is opened, and at every order."""

    planned: dict[str, int]
    config_sha256: str | None
    attestation: str
    automation_id: str | None = None


def _own_automation(p: Any, row: dict[str, Any]) -> bool:
    """Mission 43: the brand's automation runner continues a run its automation started, also one a person triggered."""
    from brain_nexus.workflows.automation.runner_identity import RUNNER_ROLE, runner_actor_id

    return (not p.human and RUNNER_ROLE in p.roles and p.actor_id == runner_actor_id(row["brand_id"])
            and str(row.get("idempotency_key") or "").startswith("production-b9c:automation:"))


def _run_stage(ctx: "_Ctx", s: _Stage, st: dict[str, Any], reuse_hold: str | None
               ) -> tuple[_Stage, dict[str, Any] | None]:
    """One stage: its record and, when it waits, what for."""
    fn = getattr(ctx, f"s_{s.key}")
    STAGE.set(s.key)  # part of the idempotency keys of its requests (this thread's own context)
    t0 = time.perf_counter()
    waiting: dict[str, Any] | None = None
    s.inputs = [*(f"state:{n}" for n in getattr(fn, "needs", ())), *STAGE_INPUTS.get(s.key, ())]
    missing = [n for n in getattr(fn, "needs", ()) if not st.get(n)]
    hold = reuse_hold or st.get("language_hold")
    if ctx.req.get("test") and s.key in AFTER_TEST:  # Mission 44
        s.status, s.reason = "NOT_APPLICABLE", "TEST_RUN: a draft test is never approved, scheduled or measured"
        s.provenance = dict(DETERMINISTIC)
    elif ctx.req.get("pipeline") == "article" and s.key in AFTER_TEST and s.key != "approval":  # C065
        s.status, s.reason = "NOT_APPLICABLE", ("WEBSITE_OFF: a person reviews the article; publishing on a website is switched off, so it is "
                                                "not scheduled or measured")
        s.provenance = dict(DETERMINISTIC)
    elif st.get("script") and s.key in AFTER_TEST and s.key != "approval":  # Mission 44: made by real providers
        s.status, s.reason = "NOT_APPLICABLE", ("PUBLISHING_OFF: a piece made by real providers is reviewed only; it is not "
                                                "scheduled or measured while publishing is off")
        s.provenance = dict(DETERMINISTIC)
    elif st.get("real_hold") and {"full", "approval_id"} & set(getattr(fn, "needs", ())):  # no stand-in: it ends here
        s.status, s.reason = "BLOCKED", st["real_hold"]
        s.provenance = dict(DETERMINISTIC)
    elif hold and {"full", "approval_id"} & set(getattr(fn, "needs", ())):
        s.status, s.reason = "HELD", hold
        s.provenance = dict(DETERMINISTIC)
    elif missing:
        s.status, s.reason = "BLOCKED", f"needs {', '.join(missing)} from an earlier stage"
        s.provenance = dict(DETERMINISTIC)
    else:
        rec = StageRecord(index=s.index, name=s.name)
        prov: dict[str, Any] = {}
        try:
            prov = fn(rec) or {}
            s.status, s.reason = "PASS", rec.reason
        except _Waiting as w:
            s.status, s.reason, waiting = "WAITING", w.reason, {"stage": s.key, **w.waiting_for}
        except _NotApplicable as n:
            s.status, s.reason = "NOT_APPLICABLE", str(n)
        except _Held as h:  # a real piece that lacks something real is BLOCKED, not only held for a look
            s.status, s.reason = "BLOCKED" if st.get("real_hold") == h.reason else "HELD", h.reason
            rec.evidence.update(h.evidence)
        except ModelTaskHeld as e:  # M38 lane C hook: a hold-policy model task HOLDs the stage (not FAILED)
            cancelled = isinstance(e, ModelTaskCancelled)
            s.status = "HELD"
            s.reason = (("MODEL_TASK_CANCELLED: " if cancelled else "MODEL_TASK_HELD: ") + str(e.reason))[:600]
            rec.evidence["model_task"] = {**e.record(), "cancelled": cancelled}
        except ApiError as e:  # Mission 45: a function switched off while the run was under way is a hold, not a defect
            off = next((c for c in property_gate.CODES if f" {c}: " in str(e)), None)
            s.status, s.reason = ("HELD", str(e)[str(e).index(off):]) if off else ("FAILED", str(e))
        except Exception as e:  # noqa: BLE001 - a defect in one stage is recorded, never hidden
            s.status, s.reason = "FAILED", f"STAGE_ERROR {type(e).__name__}: {str(e)[:300]}"
        prov = prov or rec.evidence.pop("_provenance", None) or {}
        s.provenance = {**DETERMINISTIC, **prov}
        # Final mission fm-3-brain: one UI-facing origin label per stage (real_provider | mock_provider |
        # deterministic | human_approved_knowledge | human_decision | recorded_observations).
        s.provenance.setdefault("origin", ORIGIN.get(str(s.provenance.get("kind")), "deterministic"))
        s.evidence = _trim({k: v for k, v in rec.evidence.items() if k != "_provenance"})
        s.artifacts = list(dict.fromkeys(rec.artifacts))
        s.media = st.pop("_media", []) if s.key in MEDIA_STAGES else []  # never the media of a stage next to it
    if s.status != "WAITING":
        s.finished_at = _now()
    _finish_stage(s, t0, st)
    return s, waiting


class ProductionCoordinator:
    """One coordinator per request. ``app`` is the ASGI application; ``forward`` the caller's credential headers."""

    def __init__(self, svc: Any, app: Any, forward: dict[str, str], *,
                 ai_factory: Callable[..., StageAI] | None = None):
        self.svc, self.app, self.forward = svc, app, forward
        self.ai_factory = ai_factory or StageAI

    # ---- persistence ----------------------------------------------------------------------------------------------
    @property
    def store(self) -> Any:
        return self.svc.brain.store

    def _row(self, p: Any, run_id: str) -> dict[str, Any]:
        row = self.store.get(p.scope.tenant_id, p.scope.brand_id, run_id)
        if row is None or (row.get("objective") or {}).get("kind") != KIND:
            raise ProductionError(404, "NOT_FOUND", "production run not found in this scope")
        return row

    def _save(self, row: dict[str, Any], result: dict[str, Any]) -> None:
        with self.svc.db.scoped(row["tenant_id"], row["brand_id"]) as conn:
            conn.execute(text("UPDATE brain_executions SET result=CAST(:r AS jsonb), updated_at=now()"
                              " WHERE execution_id=:e AND status='RUNNING'"),
                         {"r": json.dumps(result, default=str), "e": row["execution_id"]})

    def _event(self, row: dict[str, Any], s: _Stage) -> None:
        self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "step",
                          {"production_stage": s.key, "status": s.status, "reason": s.reason[:300],
                           "provenance": s.provenance.get("kind")}, step_id=f"S{s.index}",
                          audit_type="brain.production.stage")

    def _figures(self, p: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        """The installation's own spending and AI services, read by the run itself (closed to a client's people)."""
        gw = self.svc.brain.gateway
        return self.svc.spend(p), {"items": gw.health_report(p.scope.tenant_id),
                                   "real_execution": "ENABLED" if gw.real_execution_enabled() else "DISABLED"}

    # ---- views ----------------------------------------------------------------------------------------------------
    @staticmethod
    def view(row: dict[str, Any]) -> dict[str, Any]:
        from brain_nexus.core.contracts import format_utc

        obj, res = row["objective"], row.get("result") or {}
        stages = res.get("stages") or [dataclasses.asdict(_Stage(i, k, n)) for i, k, n in STAGES]
        return {"run_id": str(row["execution_id"]), "status": row["status"],
                "run_status": res.get("run_status", "RUNNING"), "pipeline": obj["pipeline"],
                "workflow_id": SPECS[obj["pipeline"]].workflow_id, "brand_id": row["brand_id"],
                "property_id": row["property_id"],
                "topic": (res.get("state") or {}).get("selected_topic") or obj["topic"], "requested_topic": obj["topic"],
                "topic_source": obj.get("topic_source") or "requested",
                "channel_id": (res.get("state") or {}).get("channel") or "",
                "requested_by": row["actor_id"], "waiting_for": res.get("waiting_for"), "ai": res.get("ai") or {},
                "stages": stages, "invariants": res.get("invariants") or {},
                "activity": activity(stages, res, obj, row), "version": VERSION,
                "created_at": format_utc(row["created_at"]), "updated_at": format_utc(row["updated_at"]),
                "language": obj.get("language"), "test_run": bool(obj.get("test")), "test": obj.get("test"),
                **content_views(stages, res, obj, row),
                "published": False, "real_spend_authorized": spends(res), "synthetic": simulated(row)}

    @staticmethod
    def summary(row: dict[str, Any]) -> dict[str, Any]:
        from brain_nexus.core.contracts import format_utc

        res = row.get("result") or {}
        counts: dict[str, int] = {}
        for s in res.get("stages") or []:
            counts[s["status"]] = counts.get(s["status"], 0) + 1
        return {"run_id": str(row["execution_id"]), "run_status": res.get("run_status", "RUNNING"),
                "pipeline": row["objective"]["pipeline"], "brand_id": row["brand_id"],
                "topic": (res.get("state") or {}).get("selected_topic") or row["objective"]["topic"], "counts": counts,
                "status_counts": [{"status": k, "count": v} for k, v in sorted(counts.items())],
                "package_complete": ((res.get("state") or {}).get("package") or {}).get("complete"),
                "language": row["objective"].get("language"), "test_run": bool(row["objective"].get("test")),
                "created_at": format_utc(row["created_at"]),
                "synthetic": simulated(row)}

    def list(self, p: Any, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.store.list(p.scope.tenant_id, p.scope.brand_id, limit=500)
        return [self.summary(r) for r in rows if (r.get("objective") or {}).get("kind") == KIND][:limit]

    def get(self, p: Any, run_id: str) -> dict[str, Any]:
        return self.view(self._row(p, run_id))

    # ---- start / advance -------------------------------------------------------------------------------------------
    def start(self, p: Any, body: ProductionRunCreate, idem: str, correlation_id: str, *, durable: bool = False,
              test: dict[str, Any] | None = None, paid: PaidStart | None = None) -> tuple[bool, dict[str, Any]]:
        """``durable``: the caller is a person's request; the run is stored and handed to a worker when there is one
        (``production_b9c_handover``), so this returns at once with ``run_status`` QUEUED. ``test``: what a sandbox test
        of a workflow definition tests (``workflows.automation.draft_test``); mock providers only. ``paid``: a real run of a
        client with its own money; it is opened in the database first and only the generation worker carries it out."""
        from brain_nexus.agents.central_brain import production_b9c_handover as HO
        from brain_nexus.agents.central_brain.store import IdempotencyConflict
        from brain_nexus.core.clients import ClientError
        from brain_nexus.core.commercial import run_credits as CR

        if p.scope.brand_id is not None and p.scope.brand_id != body.brand_id:
            raise ProductionError(403, "SCOPE_DENIED", "brand outside the caller's scope")
        p = self._maker(p, body.brand_id)
        if p.scope.property_id is not None and body.property_id is None:  # Mission 46: their own property
            body = body.model_copy(update={"property_id": p.scope.property_id})
        if (why := why_not_property(p, body.property_id)) is not None:
            raise ProductionError(403, "SCOPE_DENIED", why)
        if "topic" not in body.model_fields_set:
            theme = brand_theme(self.svc.db, p.scope.tenant_id, body.brand_id)
            if theme and len(theme.strip()) >= 3:
                body = body.model_copy(update={"topic": theme.strip()[:200]})
        with self.svc.db.scoped(p.scope.tenant_id, body.brand_id) as conn:  # Mission 45: the switches of the property
            may = property_gate.check(conn, p.scope.tenant_id, body.brand_id, "content", body.property_id,
                                      rehearsal=test is not None)
        if not may.allowed:
            raise ProductionError(404 if may.code == property_gate.NO_PROPERTY and body.property_id else 409, str(may.code),
                                  str(may.message))
        # Mission 39 lane E: ``automation_id`` joins the objective only when set (unchanged hashes for older runs)
        drop = set() if body.automation_id else {"automation_id"}
        if test is not None and body.ai_mode != "mock":
            raise ProductionError(409, "TEST_IS_MOCK_ONLY", "a test run uses mock providers only")
        if not body.language:  # Mission 45: not asked for: the brand's own language, when it writes another than English
            body = brand_voice.in_brand_language(self.svc.db, p.scope.tenant_id, body)
        if not body.language:  # Mission 44: likewise
            drop |= {"language"}
        if not body.wishes:
            drop |= {"wishes"}
        if not body.text_only:
            drop |= {"text_only"}
        if body.from_signal is None:
            drop |= {"from_signal"}
        if not body.other_purpose:
            drop |= {"other_purpose"}
        if body.studio is None:
            drop |= {"studio"}
        drop |= {k for k in ("design",) if body.design is None} | ({"ai_scope"} if body.ai_scope == "all" else set())
        if body.topic_source == "requested":  # Mission 43: likewise unchanged for a run with a requested topic
            drop |= {"topic_source", "on_no_topic", "min_topic_score"}
        with self.svc.db.scoped(p.scope.tenant_id, body.brand_id) as conn:
            if (no := work_control.stop(conn, p.scope.tenant_id, body.brand_id)) is not None:  # Mission 45
                raise ProductionError(409, no["code"], no["message"])
        objective = {"kind": KIND, "version": VERSION, **body.model_dump(mode="json", exclude=drop),
                     **({"test": test} if test else {})}
        if body.from_signal is not None:
            try:
                objective["from_signal"] = signal_piece.for_run(self.svc.db, p.scope.tenant_id, body.brand_id, body.from_signal)
            except signal_piece.SignalRefused as e:
                raise ProductionError(404 if e.code == "SIGNAL_NOT_FOUND" else 409, e.code, e.message) from None
        if (objective.get("design") or {}).get("background") == "auto":  # likewise unchanged when it is not asked for
            objective["design"] = {k: v for k, v in objective["design"].items() if k != "background"}
        sha = hashlib.sha256(json.dumps({"actor": p.actor_id, **objective}, sort_keys=True).encode()).hexdigest()
        if test is None and body.from_signal is None and body.topic_source == "requested":  # Mission 46: the entry this subject is, kept from the beginning and never added later
            from brain_nexus.core.observation_results import entry_of

            with self.svc.db.scoped(p.scope.tenant_id, body.brand_id) as conn:
                if (e := entry_of(conn, p.scope.tenant_id, body.brand_id, body.topic)) is not None:
                    objective["from_entry"] = e
        key = f"production-b9c:{idem}"
        try:
            credits = CR.hold_for_run(self.svc.db, p, body.brand_id, key, body.pipeline, test=test is not None)
        except ClientError as e:
            raise ProductionError(e.status, e.code, e.message) from None
        try:
            row, created = self.store.create(
                tenant_id=p.scope.tenant_id, brand_id=body.brand_id, property_id=body.property_id,
                actor_id=p.actor_id, correlation_id=correlation_id, idempotency_key=key,
                request_sha256=sha, objective=objective)
        except IdempotencyConflict as e:
            raise ProductionError(409, "IDEMPOTENCY_CONFLICT", str(e)) from e
        except Exception as e:  # noqa: BLE001 - RLS/scope refusal surfaces as a scope error
            raise ProductionError(403, "SCOPE_DENIED", f"brand not writable in this scope ({type(e).__name__})") from e
        finally:
            CR.keep_or_release(self.svc.db, p, key, credits)
        if paid is not None and row["status"] == "RECEIVED":  # new, or an earlier request died before it was handed over
            return created, self.view(self._open_paid(p, row, objective, paid))
        if not created:
            row = self.store.get(p.scope.tenant_id, body.brand_id, str(row["execution_id"])) or row
            if durable and row["status"] == "PLANNED" and HO.waits_for_worker(row):
                HO.hand_over(row)  # asked again: the first hand-over may not have reached Temporal
            return False, self.view(row)
        eid = str(row["execution_id"])
        studio_choice(self.svc, p, eid, objective)  # early, so that a person can still replace it
        planned = f"production run planned: {len(STAGES)} stages, pipeline {body.pipeline}"
        real = body.ai_mode == "real"
        if durable and HO.wanted(p, body.ai_mode):
            row = self.store.transition(p.scope.tenant_id, body.brand_id, eid, ExecutionStatus.PLANNED,
                                        reason=planned + ("; queued for the generation worker" if real
                                                          else "; queued for a worker"), fields={"result": {
                                            "kind": KIND, "version": VERSION, "run_status": "QUEUED", "waiting_for": None,
                                            "state": {"delegation": HO.delegation(p)}, "ai": {}, "synthetic": not real}})
            HO.hand_over(row)
            return True, self.view(row)
        self.store.transition(p.scope.tenant_id, body.brand_id, eid, ExecutionStatus.PLANNED, reason=planned)
        row = self.store.transition(p.scope.tenant_id, body.brand_id, eid, ExecutionStatus.RUNNING,
                                    reason="production run started")
        with self._carried(p) as (co, who):
            row = co._execute_once(who, row, {**body.model_dump(mode="json"), **({"test": test} if test else {}),
                                              **{k: v for k, v in objective.items() if k == "from_signal"}})  # with what it says
        return True, self.view(row)

    def _maker(self, p: Any, brand_id: str) -> Any:
        """Mission 47: who may start a piece: the content roles, and the client's owner and managers, in the one brand it is for.
        Anybody else is refused here, before a piece exists; earlier it was begun and failed at its first stage."""
        from brain_nexus.agents.central_brain.production_b9c_handover import delegation
        from brain_nexus.core.approval_decision import is_workload
        from brain_nexus.core.client_read import own_brand
        from brain_nexus.core.clients import ClientError

        try:
            p = own_brand(self.svc.db, p, brand_id)
        except ClientError as e:
            raise ProductionError(e.status, e.code, e.message) from None
        if not is_workload(p) and delegation(p) is None:
            raise ProductionError(403, "FORBIDDEN", "making a piece needs the publisher or brand_editor role, or that of the client's owner")
        return p

    @contextmanager
    def _carried(self, p: Any) -> Iterator[tuple["ProductionCoordinator", Any]]:
        """Mission 47: without a worker the request itself runs the stages. A person with a content role does so with their own
        sign-in; the client's owner never with their wide rights, but as the workload identity of this one brand, exactly as
        the worker would (``production_b9c_handover.execute``)."""
        from brain_nexus.agents.central_brain import production_b9c_handover as HO
        from brain_nexus.core.approval_decision import is_workload
        from brain_nexus.core.authz import Principal
        from brain_nexus.workflows.automation.runner_identity import runner_actor_id, runner_session

        if p.roles & HO.DELEGABLE or is_workload(p) or (given := HO.delegation(p)) is None:
            yield self, p
            return
        who = Principal(actor_id=runner_actor_id(p.scope.brand_id), roles=frozenset(given["roles"]), human=False, scope=p.scope)
        with runner_session(who) as authorization:
            yield ProductionCoordinator(self.svc, self.app, {"authorization": authorization}, ai_factory=self.ai_factory), who

    def _open_paid(self, p: Any, row: dict[str, Any], objective: dict[str, Any], paid: PaidStart) -> dict[str, Any]:
        """Set the money of the run aside and hand it to the generation worker. When the database refuses (another start took
        the money in the meantime) the run is HELD and nothing was ordered."""
        from brain_nexus.agents.central_brain import production_b9c_handover as HO

        t, b, eid = row["tenant_id"], row["brand_id"], str(row["execution_id"])
        given = HO.delegation(p)
        if given is None:
            raise ProductionError(403, "PAID_START_NOT_ALLOWED", client_spend.details(["PAID_START_NOT_ALLOWED"]))
        with self.svc.db.scoped(t, b) as conn:
            no = [] if client_spend.paid_run(conn, eid) else client_spend.open_run(
                conn, self.svc.settings, eid, actor_id=p.actor_id, attestation=paid.attestation, planned=paid.planned,
                config_sha256=paid.config_sha256, automation_id=paid.automation_id)
        base = {"kind": KIND, "version": VERSION, "waiting_for": None, "ai": {}, "synthetic": False}
        if no:
            why = f"{no[0].split(':')[0]}: {client_spend.details(no)}; nothing was ordered"
            return self.store.transition(t, b, eid, ExecutionStatus.HELD, reason=why, fields={"result": {
                **base, "run_status": "COMPLETED_WITH_HOLDS", "state": {"real_hold": why}}})
        studio_choice(self.svc, p, eid, objective)
        row = self.store.transition(t, b, eid, ExecutionStatus.PLANNED, reason="paid production run planned; queued for the "
                                    "generation worker", fields={"result": {**base, "run_status": "QUEUED", "state": {
                                        "delegation": given, "paid": {"max_microcredits": sum(paid.planned.values()),
                                                                      "planned": paid.planned,
                                                                      "standing_approval": paid.automation_id is not None}}}})
        HO.hand_over(row)
        return row

    def carry_out(self, p: Any, row: dict[str, Any], *, repeated: bool = True) -> dict[str, Any]:
        """Mission 44, worker side: start a queued run or resume one whose worker died. ``repeated``: the caller comes back
        after an error (Temporal), so the run stays open for it."""
        if row["status"] == "PLANNED":
            row = self.store.transition(row["tenant_id"], row["brand_id"], str(row["execution_id"]),
                                        ExecutionStatus.RUNNING, reason="production run started by a worker")
        if not repeated:
            return self._execute_once(p, row, row["objective"])
        return self._execute(p, row, row["objective"], None)

    def advance(self, p: Any, run_id: str, body: ProductionAdvance) -> dict[str, Any]:
        row = self._row(p, run_id)
        if row["actor_id"] != p.actor_id and not _own_automation(p, row):
            raise ProductionError(403, "NOT_RUN_REQUESTER", "only the requester of a production run can advance it")
        if row["status"] != "RUNNING":
            raise ProductionError(409, "RUN_FINISHED", f"the run is {row['status']}; nothing to advance")
        with self._carried(self._maker(p, row["brand_id"])) as (co, who):
            row = co._execute(who, row, row["objective"], body)
        return self.view(row)

    def recover(self, p: Any, run_id: str, body: ProductionRecoveryRequest) -> dict[str, Any]:
        """Final mission fm-3-brain: bounded recovery (W24) for a FAILED/HELD run's generation execution.

        Calls the EXISTING ``POST /sandbox/v1/recovery/events`` with the caller's credentials (role check, recovery
        claim uniqueness, classification, bounded backoff, incident report and the named-human approval all apply
        there). Nothing is retried, resumed or published here; the W24 result is a proposal pending a human."""
        row = self._row(p, run_id)
        if row["actor_id"] != p.actor_id:
            raise ProductionError(403, "NOT_RUN_REQUESTER", "only the requester of a production run can ask for "
                                                            "its recovery assessment")
        if row["status"] not in ("FAILED", "HELD"):
            raise ProductionError(409, "RUN_NOT_RECOVERABLE", f"the run is {row['status']}; only a FAILED or HELD "
                                                              "run is assessed by W24")
        subject = (((row.get("result") or {}).get("state") or {}).get("run") or {}).get("execution_id")
        if not subject:
            raise ProductionError(409, "NO_RECOVERY_SUBJECT", "the run has no generation execution to recover "
                                                              "(it stopped before stage 5)")
        api = CallerApi(AsgiClient(self.app), self.forward, run_id=str(row["execution_id"]))
        payload = {"brand_id": row["brand_id"], "subject_execution_id": subject, "trigger": body.trigger,
                   "requested_action": body.requested_action,
                   "event_ref": f"production-{str(row['execution_id'])[:8]}-{body.trigger}"[:120]}
        if body.note:
            payload["note"] = body.note
        code, out = api.post("/sandbox/v1/recovery/events", Identity("caller", "<forwarded>"), payload)
        if code != 202:
            msg = out.get("message") if isinstance(out, dict) else str(out)[:200]
            err = out.get("error_code") if isinstance(out, dict) else None
            raise ProductionError(code if 400 <= code < 600 else 502, err or "RECOVERY_REFUSED", str(msg))
        self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "handoff",
                          {"production_recovery": out.get("execution_id"), "subject_execution_id": subject,
                           "trigger": body.trigger, "requested_action": body.requested_action,
                           "status": out.get("status")}, audit_type="brain.production.recovery")
        return {"run_id": str(row["execution_id"]), "subject_execution_id": subject, "recovery": out,
                "decided_by_this_run": False, "synthetic": True}

    # ---- the stage loop --------------------------------------------------------------------------------------------
    def _execute_once(self, p: Any, row: dict[str, Any], req: dict[str, Any]) -> dict[str, Any]:
        """A pass that nobody repeats (Mission 46): when the program ends it with an error, the piece says that it failed. It
        would say "running" for good otherwise, next to an automation run that says "failed"."""
        try:
            return self._execute(p, row, req, None)
        except ProductionError:
            raise  # another process works on it, or it was refused: that is said by whoever refused
        except Exception as e:
            try:
                self._ended_by_error(row, type(e).__name__)
            except Exception:  # noqa: BLE001 - the first error is the one to report
                log.exception("the production run %s could not be ended", row["execution_id"])
            raise

    def _ended_by_error(self, row: dict[str, Any], what: str) -> None:
        t, b, eid = row["tenant_id"], row["brand_id"], str(row["execution_id"])
        now = self.store.get(t, b, eid) or row
        if now["status"] != "RUNNING" or (now.get("objective") or {}).get("ai_mode") == "real":
            return  # what a real run ordered is paid for: it stays open, so that a later pass can collect it
        res = {**(now.get("result") or {}), "kind": KIND, "version": VERSION, "run_status": "FAILED", "waiting_for": None}
        self.store.transition(t, b, eid, ExecutionStatus.FAILED, reason=f"production run FAILED: STAGE_ERROR {what}",
                              fields={"result": res})

    def _execute(self, p: Any, row: dict[str, Any], req: dict[str, Any], adv: ProductionAdvance | None
                 ) -> dict[str, Any]:
        with step_slots.exclusive(self.svc.db.engine.url, str(row["execution_id"])) as mine:  # in any process
            if not mine:
                raise ProductionError(409, "RUN_BUSY", "this production run is being advanced by another request or a worker")
            row = self.store.get(row["tenant_id"], row["brand_id"], str(row["execution_id"])) or row
            if row["status"] != "RUNNING":  # another process ended it in the meantime
                return row
            return self._execute_locked(p, row, req, adv)

    def _execute_locked(self, p: Any, row: dict[str, Any], req: dict[str, Any],
                        adv: ProductionAdvance | None) -> dict[str, Any]:
        res = dict(row.get("result") or {})
        stages = [_Stage(**s) for s in res.get("stages") or []] or [_Stage(i, k, n) for i, k, n in STAGES]
        spec = SPECS[req["pipeline"]]
        if req.get("slot_local"):
            spec = dataclasses.replace(spec, slot=req["slot_local"])
        rid = str(row["execution_id"])
        out_dir = runs_dir() / rid
        # Mission 44: one pass = one start or advance. A pass that never ended (a worker died) is repeated under its own
        # number, so its requests carry the idempotency keys they had.
        last = (res.get("state") or {}).get("pass") or {"n": 0, "open": False}
        this = {"n": last["n"] + (0 if last["open"] else 1), "open": True}
        api = CallerApi(AsgiClient(self.app), self.forward, run_id=rid, attempt=this["n"])
        who = Identity("caller", "<forwarded>")
        planned = date.fromisoformat(req["planned_date"]) if req.get("planned_date") \
            else date.today() + timedelta(days=LEAD_DAYS)
        runner = ScenarioRunner(api, author=who, approver=who, brand_id=row["brand_id"],
                                property_id=row["property_id"], out_dir=out_dir, planned_date=planned,
                                topic=req["topic"], run_tag=rid[:8])
        runner.language, runner.test_run = req.get("language"), bool(req.get("test"))  # Mission 44
        runner.figures = lambda: self._figures(p)
        runner._actors = {"author": row["actor_id"], "approver": "(independent approver: not this run)"}
        st: dict[str, Any] = {"spec": spec, "dir": out_dir / spec.key, **(res.get("state") or {})}
        st["pass"] = this
        (st["dir"] / "artifacts").mkdir(parents=True, exist_ok=True)
        st.setdefault("channel", f"{row['brand_id']}-website" if spec is ARTICLE else f"{row['brand_id']}-{spec.platform}-{spec.channel_no}")
        if st.get("selected_topic"):
            req = {**req, "topic": st["selected_topic"]}
            runner.topic = st["selected_topic"]
        if "spend_baseline" not in st:
            st["spend_baseline"] = runner._real_spend_totals()
        if st.get("run") and "full" not in st:
            code, full = api.get(f"/sandbox/v1/brain/executions/{st['run']['execution_id']}", who)
            if code == 200:
                st["full"] = full
        from brain_nexus.media.piece_limits import SCRIPTS

        asks: dict[str, Any] = {}
        most = req.get("max_microcredits")
        if req.get("ai_scope") == "script":  # the run's ceiling pays for its media too: the words get their own part of it
            asks, most = {"tasks": frozenset({"script"})}, min(int(most or 0), SCRIPTS * 100_000) or None
        gateway = self.svc.brain.gateway
        if st.get("paid"):  # Mission 45: only the client's own money pays for the orders of this run
            gateway = client_spend.for_run(gateway, rid)
        ai = self.ai_factory(gateway, self._orders_as(p, row, req), _scope(p, row), run_id=rid,
                             mode=req.get("ai_mode", "mock"), **asks,
                             max_microcredits=most, registry=getattr(self.svc.brain, "registry", None))
        ai.language = req.get("language")
        ctx = _Ctx(self, p, api, who, runner, spec, st, ai, adv, req)

        def checkpoint(pipeline_state: dict[str, Any]) -> None:
            # Mission 38 lane F: persist the presenter pipeline mid-stage so a restarted API/worker resumes it
            res.setdefault("state", {})["presenter_pipeline"] = pipeline_state
            self._save(row, res)

        def remember(key: str, value: Any) -> None:
            """Mission 44: a fact that must survive a crash in the middle of a stage."""
            st[key] = value
            res["state"] = {**(res.get("state") or {}), key: value}
            self._save(row, res)

        ctx.checkpoint, ctx.remember = checkpoint, remember
        # M38 lane I hook: a resumed run reuses its generation execution (a derived artefact); refuse the reuse when
        # it is held by a revocation (every remaining stage HOLDs; nothing is forced).
        reuse_hold = ctx.reuse_problem("brain_execution", str((st.get("run") or {}).get("execution_id") or "")) \
            if st.get("run") else None
        waiting = self._run_stages(row, res, stages, st, ai, ctx, reuse_hold,
                                   stage_waits(req.get("topic_source") == "knowledge"))
        final = waiting is None
        if ai.requested_mode == "real":
            from brain_nexus.media import generation as gen

            t, b = row["tenant_id"], row["brand_id"]
            used = gen.usage(self.svc.db, t, b, gen.briefs_of_run(self.svc.db, t, b, rid))
            st["media_cost"] = {"requests": len(used["items"]), "microcredits": used["cost_microcredits"] or 0}
        if st.get("paid") and (final or waiting.get("stage") in ("approval", "performance")):  # it orders nothing more
            client_spend.end_run(self.svc.db, row["tenant_id"], row["brand_id"], rid)
        # Mission 45: a stopped pass is not over; it goes on under its own number, so nothing is ordered twice
        st["pass"] = {**this, "open": bool(waiting and waiting["stage"] in work_control.STOP_STAGES)}
        res.update(self._result(stages, st, ai, waiting, ctx, final=final))
        if not final:
            self._save(row, res)
            return self.store.get(row["tenant_id"], row["brand_id"], str(row["execution_id"])) or row
        sts = {s.status for s in stages}
        target = ExecutionStatus.FAILED if "FAILED" in sts else (
            ExecutionStatus.PREPARED if stages[16].status == "PASS" or ((req.get("test") or st.get("script")) and res["run_status"] == "COMPLETED")
            else ExecutionStatus.HELD)
        self.store.transition(row["tenant_id"], row["brand_id"], str(row["execution_id"]), target,
                              reason=f"production run {res['run_status']}", fields={"result": res})
        return self.store.get(row["tenant_id"], row["brand_id"], str(row["execution_id"])) or row

    def _orders_as(self, p: Any, row: dict[str, Any], req: dict[str, Any]) -> Any:
        """Who orders the words. A worker does it for a real run in the name of the person who started it, as it does the
        media. Everybody orders within the piece: a sign-in for the whole brand or client is narrowed to the brand and the
        property of the piece, because the gateway wants the exact scope. Another brand or property stays as it is and is
        refused there."""
        from brain_nexus.core.approval_decision import is_workload
        from brain_nexus.media import generation as gen

        if req.get("ai_mode") != "real" or not is_workload(p):
            return _within(p, row)
        try:
            return gen.starter_of_run(self.svc.db, self.svc.settings, row["tenant_id"], row["brand_id"], str(row["execution_id"]))
        except gen.GenerationRefused:
            return _within(p, row)  # the gate refuses a workload: the run says so

    def _run_stages(self, row: dict[str, Any], res: dict[str, Any], stages: list[_Stage], st: dict[str, Any], ai: StageAI,
                    ctx: "_Ctx", reuse_hold: str | None, waits: dict[str, tuple[str, ...]]) -> dict[str, Any] | None:
        """Mission 44: every open stage starts when the stages it waits for are done, in stage order and at most
        ``step_slots.max_parallel`` at a time; a stage next to another one also needs a free slot of the client. The run
        record is written by this thread only: stages work on a copy that is taken over when they end. Returns what the
        run waits for (a person, evidence), or None when every stage is done."""
        done = {s.key for s in stages if s.status in FINAL}
        waiting: dict[str, Any] | None = None
        running: dict[Future, tuple[_Stage, Any]] = {}
        limit = step_slots.max_parallel()
        slots = step_slots.StepSlots(self.svc.db.engine.url, namespace=step_slots.STAGES)

        def save() -> None:
            res.update(self._result(stages, st, ai, waiting, ctx))
            self._save(row, res)

        def stopped() -> dict[str, Any] | None:
            with self.svc.db.scoped(row["tenant_id"], row["brand_id"]) as conn:
                return work_control.run_stop(conn, row["tenant_id"], row["brand_id"], str(row["execution_id"]))

        with ThreadPoolExecutor(limit, thread_name_prefix="production-stage") as pool, ExitStack() as held:
            while True:
                fresh = False
                if waiting is None and len(done) < len(stages):
                    waiting = stopped()  # Mission 45: no new stage starts; what runs now is finished
                for s in stages if waiting is None else ():
                    if s.key in done or any(r.key == s.key for r, _ in running.values()) \
                            or not set(waits[s.key]) <= done or len(running) >= limit:
                        continue
                    slot = None
                    if running:
                        slot = ExitStack()
                        if not slot.enter_context(slots.acquire(row["tenant_id"])):
                            slot.close()
                            break  # the client's other work uses every slot: this stage runs when one ends
                        held.callback(slot.close)  # also when this loop ends with an error; a second close does nothing
                    s.started_at, fresh = s.started_at or _now(), True
                    # the caller's identity (a context variable for the automation runner) goes with the stage
                    f = pool.submit(contextvars.copy_context().run, _run_stage, ctx, dataclasses.replace(s), st, reuse_hold)
                    running[f] = (s, slot)
                if not running:
                    return waiting
                if fresh:
                    save()  # what runs now is visible while it runs
                ended, _ = wait(running, return_when=FIRST_COMPLETED)
                for f in sorted(ended, key=lambda x: running[x][0].index):
                    s, slot = running.pop(f)
                    if slot is not None:
                        slot.close()
                    got, w = f.result()
                    for k in _Stage.__dataclass_fields__:
                        setattr(s, k, getattr(got, k))
                    if s.status == "WAITING":
                        waiting = w
                    elif s.status in ("FAILED", "HELD", "BLOCKED") and (no := stopped()) and no["stage"] == "paused":
                        # the stop reached into this stage (every order is refused meanwhile): it runs again afterwards
                        waiting = no
                        if st.get("real_hold") == got.reason:  # a real piece remembers why it ended; a stop is no end
                            st.pop("real_hold")
                        for k, v in dataclasses.asdict(_Stage(s.index, s.key, s.name)).items():
                            setattr(s, k, v)
                        save()
                        continue
                    else:
                        done.add(s.key)
                    self._event(row, s)
                    save()

    def _result(self, stages: list[_Stage], st: dict[str, Any], ai: StageAI, waiting: dict[str, Any] | None,
                ctx: "_Ctx", *, final: bool = False) -> dict[str, Any]:
        sts = [s.status for s in stages]
        if waiting is not None:
            run_status = {"approval": "AWAITING_APPROVAL", "performance": waiting.get("run_status",
                                                                                     "AWAITING_EVIDENCE")}.get(
                waiting["stage"], "RUNNING")
        elif not final:
            run_status = "RUNNING"
        elif "FAILED" in sts:
            run_status = "FAILED"
        elif stages[15].status == "HELD" and stages[15].evidence.get("decision") not in (None, "PENDING", "GO"):
            run_status = "REJECTED"
        elif all(x in ("PASS", "NOT_APPLICABLE") for x in sts):
            run_status = "COMPLETED"
        else:
            run_status = "COMPLETED_WITH_HOLDS"
        state = {k: st[k] for k in _STATE_KEYS if k in st}
        out = {"kind": KIND, "version": VERSION, "run_status": run_status, "waiting_for": waiting,
               "stages": [dataclasses.asdict(s) for s in stages], "state": state, "ai": ai.summary(),
               "synthetic": ai.requested_mode != "real"}
        if final:
            out["invariants"] = ctx.invariants()
        return out


STAGE_COMPONENTS: dict[str, tuple[str, str | None]] = {
    "research": ("Central Brain research: W02/W03 source records + research planning (advisory)", "brain_research_plan"),
    "opportunity_discovery": ("Central Brain opportunity discovery (advisory)", "brain_opportunity_discovery"),
    "topic_selection": ("Central Brain topic prioritization (the calendar topic policy decides)", "brain_topic_ideation"),
    "content_strategy": ("Central Brain brand content strategy (advisory)", "brain_content_strategy"),
    "agent_delegation": ("Central Brain planner: deterministic registry plan; decomposition + agent selection "
                         "proposals admitted by registry policy", "brain_decomposition"),
    "script_generation": ("workflow agents of the generation run (shared engine)", None),
    "brand_memory": ("brand memory retrieval (human-approved knowledge; similarity + duplicate detection)", None),
    "claim_extraction": ("claim ledger + claim extraction (all UNVERIFIED)", "brain_financial_claims"),
    "evidence_matching": ("deterministic claim-to-evidence mapping (claims pipeline)", None),
    "compliance": ("deterministic content policy + financial compliance assistance (advisory)",
                   "brain_compliance_assist"),
    "creative_direction": ("creative direction (advisory) + creative specification", "brain_creative_direction"),
    "image_generation": ("provider gateway image task", None),
    "voiceover": ("provider gateway speech task + local voiceover", None),
    "video_composition": ("local renderers (synthetic SANDBOX layouts)", None),
    "evaluation": ("structured content evaluation (advisory, never a gate)", "brain_evaluation"),
    "approval": ("independent human approver (existing approval service)", None),
    "scheduling": ("W14 scheduling preparation (publish BLOCKED_BY_POLICY)", None),
    "performance": ("W16 performance analysis on recorded observations", None),
    "optimization": ("W18 optimization + optimization proposals (advisory, never applied)", "brain_optimization"),
}
# ---- home lane C (2026-12-21): stage records (timing, refs, errors, cost) and the content views ------------------
STAGE_INPUTS: dict[str, tuple[str, ...]] = {
    "research": ("request:topic", "source:W02/W03 synthetic fixture"),
    "opportunity_discovery": ("request:topic", "source:approved knowledge"),
    "topic_selection": ("request:topic", "source:approved knowledge"),
    "content_strategy": ("stage:topic_selection",), "agent_delegation": ("stage:content_strategy",),
    "script_generation": ("stage:agent_delegation",), "brand_memory": ("stage:research", "stage:agent_delegation"),
    "claim_extraction": ("stage:script_generation",), "evidence_matching": ("stage:script_generation",),
    "compliance": ("stage:script_generation",),
    "creative_direction": ("stage:script_generation",), "image_generation": ("stage:creative_direction",),
    "voiceover": ("stage:script_generation", "step:C022 storyboard"),
    "video_composition": ("stage:script_generation", "stage:image_generation", "stage:voiceover"),
    "evaluation": ("stage:script_generation",), "approval": ("stage:video_composition",),
    "scheduling": ("stage:approval",), "performance": ("stage:scheduling", "request:observations"),
    "optimization": ("stage:performance",),
}
AFTER_TEST = frozenset({"approval", "scheduling", "performance", "optimization"})  # Mission 44: not part of a test
MEDIA_STAGES = frozenset({"voiceover", "video_composition"})
# Mission 44: what each stage waits for = what it reads (above), and the controls: the generation run (which reserves
# budget) starts after all planning, nothing is made or bought before the compliance check, and the quality review, the
# approval and everything after it run one after another as before.
STAGE_WAITS: dict[str, tuple[str, ...]] = {
    "research": (), "opportunity_discovery": (), "topic_selection": (), "content_strategy": ("topic_selection",),
    "agent_delegation": ("research", "opportunity_discovery", "content_strategy"),
    "script_generation": ("agent_delegation",), "brand_memory": ("agent_delegation",),
    "claim_extraction": ("script_generation",), "evidence_matching": ("script_generation",),
    "compliance": ("brand_memory", "claim_extraction", "evidence_matching"),
    "creative_direction": ("compliance",), "voiceover": ("compliance",), "image_generation": ("creative_direction",),
    "video_composition": ("image_generation", "voiceover"), "evaluation": ("video_composition",),
    "approval": ("evaluation",), "scheduling": ("approval",), "performance": ("scheduling",),
    "optimization": ("performance",),
}


def stage_waits(knowledge_topic: bool = False) -> dict[str, tuple[str, ...]]:
    """A topic chosen from stored knowledge replaces the search of the research stage and the topic of the run."""
    return {**STAGE_WAITS, "topic_selection": ("research", "opportunity_discovery")} if knowledge_topic else STAGE_WAITS


_CODE = re.compile(r"^([A-Z][A-Z0-9_]{2,})\b")


def _stage_error(s: "_Stage", st: dict[str, Any]) -> dict[str, Any] | None:
    """A visible error with its recovery path per contract (nothing is retried or forced here)."""
    if s.status not in ("FAILED", "HELD", "BLOCKED"):
        return None
    m = _CODE.match(s.reason or "")
    code = m.group(1) if m else {"FAILED": "STAGE_FAILED", "HELD": "STAGE_HELD", "BLOCKED": "UPSTREAM_MISSING"}[
        s.status]
    if s.status == "FAILED":
        recovery = ("POST /sandbox/v1/production/runs/{run_id}/recovery (W24 bounded-recovery assessment; a human "
                    "decides)" if (st.get("run") or {}).get("execution_id") else
                    "start a new run (new Idempotency-Key) after fixing the cause; no generation execution to recover")
    elif s.status == "HELD":
        recovery = ("a human / owner resolves the hold; the run finishes COMPLETED_WITH_HOLDS and a new run is "
                    "started (a hold is never forced to PASS)")
    else:
        recovery = "resolve the earlier stage this stage needs; then start a new run"
    return {"code": code, "status": s.status, "message": (s.reason or "")[:300], "recoverable": True,
            "recovery": recovery, "stage_key": s.key, "stage_index": s.index}


def _finish_stage(s: "_Stage", t0: float, st: dict[str, Any]) -> None:
    s.duration_ms = int(round((time.perf_counter() - t0) * 1000))
    s.outputs = [*s.artifacts, *(f"asset:{m['asset_sha256']}" for m in s.media if m.get("asset_sha256"))][:40]
    s.error = _stage_error(s, st)
    s.cost = stage_cost(dataclasses.asdict(s))


def content_views(stages: list[dict[str, Any]], res: dict[str, Any], obj: dict[str, Any], row: dict[str, Any]
                  ) -> dict[str, Any]:
    """Home lane C: the content pipeline (15 stages), package, assets, approval, cost estimate and errors, derived
    only from the stored record (older records without the new stage fields are handled)."""
    state = res.get("state") or {}
    package = state.get("package")
    costs = [s.get("cost") or stage_cost(s) for s in stages]
    by = {s["key"]: s for s in stages}
    assets: list[dict[str, Any]] = []
    for s in stages:
        for m in s.get("media") or []:
            assets.append({"stage_key": s["key"], "role": m.get("role"), "mime_type": m.get("mime_type"),
                           "asset_sha256": m.get("asset_sha256"), "file": m.get("file"),
                           "synthetic": bool(m.get("synthetic", True)), "publish": m.get("publish")})
    ap = by.get("approval") or {}
    ev = ap.get("evidence") or {}
    aid = ev.get("approval_id") or state.get("approval_id")
    totals = {k: sum(int(c.get(k) or 0) for c in costs) for k in ("provider_requests", "mock_requests",
                                                                   "real_requests", "reserved_units",
                                                                   "estimated_upper_bound_units",
                                                                   "real_spent_microcredits")}
    media = state.get("media_cost") or {}  # Mission 45: ordered for the whole piece, not by one stage
    for k, v in (("provider_requests", "requests"), ("real_requests", "requests"), ("real_spent_microcredits", "microcredits")):
        totals[k] += int(media.get(v) or 0)
    unknown = any(c.get("estimated_upper_bound_microcredits") is None for c in costs)
    return {
        "pipeline_stages": [{**x, "synthetic": simulated(row)} for x in pipeline_view(stages, package, obj["pipeline"])],
        "package": package,
        "assets": assets[:80],
        "approval": {"status": ap.get("status", "PENDING"), "approval_id": aid, "decision": ev.get("decision"),
                     "approver_kind": ev.get("approver_kind"), "asset_hash": ev.get("asset_hash"),
                     "endpoint": f"POST /sandbox/v1/approvals/{aid}/decision" if aid else None,
                     "decided_by_this_run": False},
        "cost_estimate": {**totals,
                          "estimated_upper_bound_microcredits": None if unknown else totals["real_spent_microcredits"],
                          "real_rate_status": "UNKNOWN_PENDING_OWNER_RATES",
                          "per_stage": [{"stage_key": s["key"], **c} for s, c in zip(stages, costs, strict=True)
                                        if c.get("bound_status") != "NO_PROVIDER_CALL"],
                          "real_spend_authorized": spends(res), "synthetic": simulated(row)},
        "errors": [s["error"] for s in stages if isinstance(s.get("error"), dict)],
    }


_ROLE_STAGES = frozenset({"agent_delegation", "script_generation", "brand_memory", "claim_extraction",
                          "evidence_matching", "compliance", "creative_direction", "evaluation"})


def _provs(stage: dict[str, Any]) -> list[dict[str, Any]]:
    p = stage.get("provenance") or {}
    return [p, *[a for a in p.get("advisory_tasks") or [] if isinstance(a, dict)]]


def activity(stages: list[dict[str, Any]], res: dict[str, Any], obj: dict[str, Any], row: dict[str, Any]
             ) -> dict[str, Any]:
    """Final mission fm-3-brain: the run's current activity for the UI, derived only from the stored record."""
    waiting = res.get("waiting_for") or None
    by_key = {s["key"]: s for s in stages}
    stop = waiting if waiting and waiting["stage"] in work_control.STOP_STAGES else None  # Mission 45
    cur = by_key.get(waiting["stage"]) if waiting and not stop else \
        next((s for s in stages if s["status"] == "PENDING"), None)
    finished = res.get("run_status") not in (None, "RUNNING") and not waiting and cur is None
    if waiting and waiting.get("kind") == "presenter_pipeline":
        phase = "running"  # Mission 38 lane F: presenter segments still rendering; no human action required
    elif waiting:
        phase = "waiting_for_evidence" if waiting.get("run_status") == "AWAITING_EVIDENCE" else "waiting_for_human"
    else:
        phase = "finished" if finished or cur is None else "running"
    done = [s for s in stages if s["status"] in FINAL and s["status"] != "NOT_APPLICABLE"]
    last = done[-1] if done else None
    roles = ((by_key.get("agent_delegation") or {}).get("evidence") or {}).get("plan_steps") or []
    action = None
    if waiting and not stop and waiting.get("kind") != "presenter_pipeline":
        aid = waiting.get("approval_id")
        if aid:
            action = {"kind": "independent_approval", "stage_key": waiting["stage"], "approval_id": aid,
                      "endpoint": f"POST /sandbox/v1/approvals/{aid}/decision",
                      "rule": "an independent approver decides; the requester is refused SELF_APPROVAL; the run "
                              "never decides"}
        else:
            action = {"kind": "recorded_observations", "stage_key": waiting["stage"], "approval_id": None,
                      "endpoint": f"POST /sandbox/v1/production/runs/{row['execution_id']}/advance",
                      "rule": "recorded first-party observations only, synthetic flag stated honestly"}
    budget = {"mock_reserved_units": 0, "mock_used_units": 0, "provider_requests": 0, "mock_requests": 0,
              "real_requests": 0, "real_spent_microcredits": 0}
    origins: dict[str, int] = {}
    guard = 0
    for s in stages:
        if s["status"] == "PENDING":
            continue
        o = str((s.get("provenance") or {}).get("origin") or "deterministic")
        origins[o] = origins.get(o, 0) + 1
        for p in _provs(s):
            r = p.get("reservation") or {}
            budget["mock_reserved_units"] += int(r.get("units") or 0)
            budget["mock_used_units"] += int(r.get("units_used") or 0)
            guard += len(p.get("guard_findings") or [])
            for q in p.get("requests") or []:
                if not isinstance(q, dict):
                    continue
                budget["provider_requests"] += 1
                if q.get("synthetic", True):
                    budget["mock_requests"] += 1
                else:
                    budget["real_requests"] += 1
                    budget["real_spent_microcredits"] += int(q.get("cost_microcredits") or 0)
    state = res.get("state") or {}
    for k, v in (("provider_requests", "requests"), ("real_requests", "requests"), ("real_spent_microcredits", "microcredits")):
        budget[k] += int((state.get("media_cost") or {}).get(v) or 0)  # Mission 45: ordered for the whole piece
    counts: dict[str, int] = {}
    for s in stages:
        counts[s["status"]] = counts.get(s["status"], 0) + 1
    comp, task_kind = STAGE_COMPONENTS.get(cur["key"], ("", None)) if cur else ("none (run finished)", None)
    if waiting and waiting.get("kind") == "presenter_pipeline" and cur is not None:
        headline = f"Stage {cur['index']} of {len(STAGES)}: {cur['name']} (presenter segments rendering)"
    elif waiting and action:
        headline = (f"Waiting for {action['kind'].replace('_', ' ')} at stage {cur['index']} ({cur['name']})"
                    if cur else "Waiting")
    elif stop:
        headline = str(stop.get("message") or "Stopped")
    elif cur is not None:
        headline = f"Stage {cur['index']} of {len(STAGES)}: {cur['name']}"
    else:
        headline = f"Finished: {res.get('run_status', 'RUNNING')}"
    ai = res.get("ai") or {}
    return {
        "phase": phase, "headline": headline,
        "current_stage": ({k: cur[k] for k in ("index", "key", "name", "status")} if cur else None),
        "active_component": comp, "active_task_kind": task_kind,
        "active_roles": ([{"step_id": r.get("step_id"), "role_id": r.get("role_id"),
                           "capability_id": r.get("capability_id"), "status": r.get("status")} for r in roles]
                         if cur is not None and cur["key"] in _ROLE_STAGES else []),
        "workflow_id": SPECS[obj["pipeline"]].workflow_id,
        "workflow_execution_id": ((res.get("state") or {}).get("run") or {}).get("execution_id"),
        "latest_output": ({"stage_index": last["index"], "stage_key": last["key"], "status": last["status"],
                           "summary": str(last.get("reason") or "")[:400],
                           "provenance_kind": str((last.get("provenance") or {}).get("kind") or "deterministic"),
                           "origin": str((last.get("provenance") or {}).get("origin") or "deterministic"),
                           "ai_generated": bool((last.get("provenance") or {}).get("ai_generated"))}
                          if last else None),
        "required_action": action,
        "holds": [{"stage_index": s["index"], "stage_key": s["key"], "status": s["status"],
                   "reason": str(s.get("reason") or "")[:400]} for s in stages
                  if s["status"] in ("HELD", "BLOCKED", "FAILED")],
        "budget": {**budget, "run_ceiling_microcredits": (state.get("paid") or {}).get("max_microcredits") or ai.get("max_microcredits"),
                   "real_spend_authorized": spends(res)},
        "status_counts": [{"status": k, "count": v} for k, v in sorted(counts.items())],
        "origin_counts": [{"kind": k, "count": v} for k, v in sorted(origins.items())],
        "ai_generated_stages": sum(1 for s in stages if (s.get("provenance") or {}).get("ai_generated") is True),
        "model_authority": {"can_approve": False, "can_publish": False, "can_authorize_spend": False,
                            "can_change_scope": False, "guard_findings": guard},
        "recovery_endpoint": (f"POST /sandbox/v1/production/runs/{row['execution_id']}/recovery"
                              if row.get("status") in ("FAILED", "HELD")
                              and ((res.get("state") or {}).get("run") or {}).get("execution_id") else None),
        "ai_mode": {"requested_mode": ai.get("requested_mode", obj.get("ai_mode")),
                    "effective_mode": ai.get("effective_mode"),
                    "real_gate_refusals": [r.get("code") for r in ai.get("real_gate_refusals") or []]},
        "synthetic": simulated(row),
    }


def _within(p: Any, row: dict[str, Any]) -> Any:
    """The principal narrowed to the piece. It only fills what the sign-in leaves open and never moves it anywhere else."""
    from dataclasses import replace

    s, want = p.scope, _scope(p, row)
    inside = s.tenant_id == want.tenant_id and s.brand_id in (None, want.brand_id) and s.property_id in (None, want.property_id)
    return replace(p, scope=want) if inside else p


def _scope(p: Any, row: dict[str, Any]) -> Any:
    from brain_nexus.core.contracts import Scope

    return Scope(tenant_id=row["tenant_id"], brand_id=row["brand_id"], property_id=row["property_id"])


def _knowledge(svc: Any, p: Any, brand: str, topic: str = "", language: str | None = None) -> list[dict[str, str]]:
    """Approved brand knowledge (trusted, code-supplied) for the intelligence tasks, in the language of the run. Hindi
    knowledge is used when it is about the topic; there is no English tag to tell what else belongs to it."""
    try:
        from brain_nexus.memory import semantic
        from brain_nexus.memory.brand_memory import about, rank_by_topic

        rows = wording.keep(svc.brain.memory.knowledge(p, brand, ("knowledge",), limit=2000), language)
        near = semantic.look(svc.brain.db, svc.brain.settings, p, brand, topic, levels=("brand",)) if topic else None
        rows = about(rows, topic, meaning=near) if language == "hi" and topic else rank_by_topic(rows, topic, near)
    except Exception:  # noqa: BLE001 - no knowledge => tasks report insufficient evidence
        return []
    out = []
    for r in rows[:8]:
        content = str(r.get("content") or "").strip()
        if content:
            out.append({"item_id": str(r.get("item_id")), "text": content[:600], "title": str(r.get("title") or "")[:120],
                        "source_ref": str(r.get("source_ref") or "")[:500]})
    return out


def _metric_points(obs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Recorded observations as ``MetricPoint`` inputs (name normalised; at most 30)."""
    import re

    out = []
    for n, o in enumerate(obs[:30]):
        name = re.sub(r"[^a-z0-9_]", "_", str(o.get("metric") or "metric").lower()).strip("_") or "metric"
        if not name[0].isalpha():
            name = "m_" + name
        out.append({"item_id": f"obs{n + 1}", "name": name[:61], "value": float(o.get("value") or 0.0),
                    "period": f"{str(o.get('window_start_at'))[:10]}..{str(o.get('window_end_at'))[:10]}"[:40]})
    return out


def _hold_on_unavailable(code: int, body: Any) -> None:
    """A media service that is not configured (e.g. no local media store) is an honest hold, not a defect."""
    if code == 503 and isinstance(body, dict):
        raise _Held(f"{body.get('error_code') or 'UNAVAILABLE'}: {body.get('message') or 'service unavailable'}")


def _needs(*names: str) -> Callable[[Callable], Callable]:
    def deco(fn: Callable) -> Callable:
        fn.needs = names  # type: ignore[attr-defined]
        return fn
    return deco


class _Ctx:
    """The nineteen stages. Each returns its provenance (or None for deterministic) and fills ``rec``."""

    def __init__(self, co: ProductionCoordinator, p: Any, api: CallerApi, who: Identity, runner: ScenarioRunner,
                 spec: ScenarioSpec, st: dict[str, Any], ai: StageAI, adv: ProductionAdvance | None,
                 req: dict[str, Any]):
        self.co, self.p, self.api, self.who, self.runner, self.spec, self.st = co, p, api, who, runner, spec, st
        self.ai, self.adv, self.req = ai, adv, req

    def remember(self, key: str, value: Any) -> None:
        """Replaced by the coordinator with a version that also stores the fact at once."""
        self.st[key] = value

    def _words_only(self) -> None:
        """Ends a stage that makes no part of a piece of words only. The run says itself that it was meant to have no file."""
        if not self.req.get("text_only"):
            return
        from brain_nexus.media.creative.language import draft, for_brand, used

        notice, lang = (self.st.get("script") or {}).get("notice"), self.req.get("language") or "en"
        self.st["text_only"] = True
        sentence = notice.splitlines()[-1] if notice else ""  # under its approved words stands the English sentence (``notice_in``)
        p = getattr(self, "p", None)  # the brand's own notice comes first
        with for_brand(*((p.scope.tenant_id, self.runner.brand_id) if p is not None else (None, None))):
            self.st["draft_wording"] = [f"notice:{lang}"] if sentence and draft(lang, sentence) else []
            self.st["notices_used"] = [n.sha256 for n in used(lang, [sentence])] if sentence else []
        raise _NotApplicable("TEXT_ONLY: this piece is words only; nothing is drawn, spoken or rendered")

    # helpers
    def reuse_problem(self, kind: str, artifact_id: str) -> str | None:
        """M38 lane I hook: ``None`` if the derived artefact may be reused, else a coded hold reason."""
        if not artifact_id:
            return None
        from brain_nexus.memory import revocation

        try:
            with self.co.svc.db.scoped(self.p.scope.tenant_id, self.runner.brand_id) as conn:
                revocation.assert_reusable(conn, self.runner.brand_id, kind, artifact_id)
        except revocation.TombstoneRefused as e:
            return f"DERIVED_ARTIFACT_HELD: {e} (tombstone {e.tombstone_id})"[:400]
        return None

    def consent_revoked(self, avatar_id: str) -> bool:
        """M38 lane I hook: an active presenter-consent tombstone for this avatar (fails closed on error)."""
        from brain_nexus.memory import revocation

        try:
            return revocation.presenter_consent_revoked(self.co.svc.db, self.p.scope.tenant_id, self.runner.brand_id,
                                                        avatar_id)
        except Exception:  # noqa: BLE001 - an unreadable revocation state is treated as revoked
            return True

    def _payload(self) -> str:
        return str(((self._full().get("result")) or {}).get("payload") or "")

    def _full(self) -> dict[str, Any]:
        """The generation run with the words of this piece (Mission 44: those of the real script, once written)."""
        return production_script.overlay(self.st.get("full") or {}, self.st.get("script"))

    def _checked(self, fn: Any, rec: StageRecord) -> None:
        """A check of the scenario runner on the words of this piece."""
        st = {**self.st, "full": self._full()}
        fn(self.spec, st, rec)
        self.st.update({k: v for k, v in st.items() if k != "full"})

    def _facts(self) -> list[dict[str, str]]:
        """What a real script may say: approved knowledge on the topic; for a Hindi piece the English facts as well."""
        got = self._kn_full()
        if not got and self.req.get("language") == "hi":  # there is no English topic to rank by: the writer picks
            got = _knowledge(self.co.svc, self.p, self.runner.brand_id, "", "en")
        return [{"item_id": k["item_id"], "text": k["text"]} for k in got]

    def _kn_full(self) -> list[dict[str, str]]:
        if "knowledge" not in self.st:
            self.st["knowledge"] = _knowledge(
                self.co.svc, self.p, self.runner.brand_id,
                "" if self.req.get("topic_source") == "knowledge" and not self.st.get("selected_topic")
                else str(self.req["topic"]), self.req.get("language"))
            self.st["knowledge"] = role_context.nearest_first(  # Mission 45: approved industry and client knowledge
                [*self.st["knowledge"], *role_context.facts_for(self)], str(self.req["topic"]))
            # the approved news an update reports comes first
            self.st["knowledge"] = [*signal_piece.fact(self.req.get("from_signal")), *self.st["knowledge"]]
        return self.st["knowledge"]

    def _is_real(self) -> bool:
        return getattr(self.ai, "requested_mode", "mock") == "real"

    # Mission 44: the language of the run
    def _wording_exists(self, rec: StageRecord) -> None:
        """Nothing is translated: without approved words in the language the run stops before anything is planned."""
        lang, topic = self.req.get("language"), str(self.req["topic"])
        if not lang:
            return
        name = "Hindi" if lang == "hi" else "English"
        rec.evidence["language"] = lang
        if not wording.matches(topic, lang):
            raise _Held(f"WORDING_MISSING: the piece is asked for in {name} but its topic '{topic[:80]}' is not written in "
                        f"{name}; give the topic in {name} (nothing was translated or planned)", rec.evidence)
        if lang == "hi" and not (self._facts() if self._is_real() else self._kn_full()):
            raise _Held(f"WORDING_MISSING: no approved Hindi knowledge about '{topic[:80]}'; add and approve Hindi "
                        "knowledge on it (nothing was translated or planned)", rec.evidence)

    def _language_problem(self) -> list[str]:
        """The run's own words that are not in the requested language."""
        lang, steps = self.req.get("language"), self._steps()
        said = [{"text": self.st.get("title") or ""}]
        for cap in ("C096", "C036", "C021", "C058", "C027", "C026", "C065"):
            out = (steps.get(cap) or {}).get("output") or {}
            said += [x for k in ("sentences", "beats") for x in out.get(k) or [] if isinstance(x, dict)]
            said += [{"text": s.get(k)} for s in out.get("slides") or [] for k in ("headline", "body", "alt_text")]
        return wording.problems(said, lang)

    def _withdraw(self, rec: StageRecord, by: str, why: str) -> None:
        """No draft for anyone: its approval is withdrawn, its slot and topic are given back."""
        from brain_nexus.core import takeover

        with self.co.svc.db.scoped(self.p.scope.tenant_id, self.runner.brand_id) as conn:
            takeover.revoke_pending(conn, self.st.get("approval_id"), by, why[:500])
        eid = (self.st.get("entry") or {}).get("entry_id")
        if eid:
            code, _ = self.api.post(f"/sandbox/v1/calendar/entries/{eid}/cancel", self.who, {"reason": why[:300]})
            rec.evidence["calendar_entry_released"] = code == 200

    def _end_real(self, rec: StageRecord, why: str) -> None:
        """Mission 44: a real piece that lacks something real ends here; the same topic can be asked for again."""
        self.remember(production_script.HOLD, why)
        self._withdraw(rec, "system:real-run", why)

    def _refuse_language(self, rec: StageRecord, bad: list[str]) -> None:
        why = f"LANGUAGE_NOT_HONOURED: {len(bad)} text(s) are not in the requested language, e.g. '{bad[0][:80]}'"
        self._withdraw(rec, "system:language-check", why)
        self.st["language_hold"] = why
        raise _Held(why, {**rec.evidence, "language": self.req.get("language"), "texts": bad[:5]})

    def _brand_words(self, rec: StageRecord) -> None:
        """Mission 45: before anything is made or bought, the words of the piece against the word list of its brand."""
        words = brand_words.of_brand(self.co.svc.db, self.p.scope.tenant_id, self.runner.brand_id)
        if not words:
            return
        found = brand_words.look(f"{self.st.get('title') or ''}\n{self._payload()}", words)
        rec.evidence["brand_words"] = {"in_the_list": len(words), **found}
        if found["written"]:
            rec.reason += "; the brand writes it differently: " + ", ".join(f"{x['word']} (here: {x['found']})" for x in found["written"][:5])
        if found["never"]:
            why = "BRAND_WORD_NOT_ALLOWED: the brand never uses: " + ", ".join(
                x["found"] + (f" (instead: {x['instead']})" if x["instead"] else "") for x in found["never"][:5])
            self._withdraw(rec, "system:brand-words", why)
            self.st["language_hold"] = why[:500]
            raise _Held(why[:500], rec.evidence)

    def _media_language(self, rec: StageRecord) -> None:
        """Captions and picture texts of the finished media are in the requested language too."""
        lang = self.req.get("language")
        if not lang:
            return
        texts = [str(t) for t in (self.st.get("design") or {}).get("alt_texts") or []]
        for f in (f for b in rec.evidence.get("bundles") or [] for f in b.get("files") or []):
            if f.get("mime_type") in ("application/x-subrip", "text/vtt") and f.get("file"):
                path = self.st["dir"] / "artifacts" / "media" / str(f["file"])
                texts += [wording.subtitle_text(path.read_text(encoding="utf-8"))] if path.is_file() else []
        bad = [t for t in texts if not wording.matches(t, lang) and not (lang == "hi" and wording.share(t) >= 0.3)]
        if bad:
            raise _Held(f"LANGUAGE_NOT_HONOURED: captions or picture texts are not in the requested language, e.g. "
                        f"'{bad[0][:80]}'", {**rec.evidence, "language": lang})

    def _kn(self) -> list[dict[str, str]]:
        """Knowledge points for the intelligence tasks (id + text only)."""
        return [{"item_id": k["item_id"], "text": k["text"]} for k in self._kn_full()]

    def _task(self, rec: StageRecord, key: str, inp: dict[str, Any], name: str) -> tuple[dict[str, Any], dict]:
        out, prov = self.ai.run(key, inp)
        kn = [k.get("item_id") for k in (inp.get("knowledge") or [])]
        prov["knowledge_basis"] = {"human_approved_items": len(kn), "item_ids": kn[:8],
                                   "source": "db:memory_items (human APPROVED, trusted, code-supplied)"}
        self.runner._art(self.st, rec, f"{name}.json", {"output": out, "provenance": prov})
        rec.evidence["output"] = out
        return out, prov

    def _advisory(self, rec: StageRecord, key: str, inp: dict[str, Any], name: str) -> tuple[dict[str, Any], dict]:
        """Final mission fm-3-brain: an advisory task next to a deterministic stage (its output never decides)."""
        out, prov = self.ai.run(key, inp)
        self.runner._art(self.st, rec, f"{name}.json", {"output": out, "provenance": prov})
        rec.evidence.setdefault("advisory", {})[name] = out
        return out, {k: prov[k] for k in ("kind", "origin", "task_kind", "answer_source", "model_id", "provider_id",
                                          "synthetic", "ai_generated", "fallback_reason", "guard_findings",
                                          "reservation", "budget", "requests") if k in prov}

    def _steps(self) -> dict[str, dict[str, Any]]:
        return {s["capability_id"]: s for s in (self.st.get("full") or {}).get("steps", [])}

    # 1 ------------------------------------------------------------------------------------------------------------
    def s_research(self, rec: StageRecord) -> dict[str, Any]:
        sel = StageRecord(index=0, name="selection")
        self.runner._s1_select(self.spec, self.st, sel)
        try:
            self.runner._s2_research(self.spec, self.st, rec)
        except _Held as h:
            if not h.reason.startswith("NO_RETRIEVAL_HITS"):
                raise
            rec.reason = "W02/W03 ran; brand memory search returned no hit (see stage 7)"
        self.st["memory_search"] = rec.evidence.pop("memory_search", None)
        if self.req.get("test"):  # Mission 44: a test asks nobody to approve its fixture research
            from brain_nexus.core import takeover

            with self.co.svc.db.scoped(self.p.scope.tenant_id, self.runner.brand_id) as conn:
                for w in ("w02", "w03"):
                    takeover.revoke_pending(conn, (rec.evidence.get(w) or {}).get("approval_id"), "system:test-run",
                                            "TEST_RUN: a draft test is never approved, scheduled or published")
        rec.evidence["selection"] = sel.evidence
        rec.reason = rec.reason.split("; memory search")[0] + " (synthetic fixture research records, labelled)"
        plan, aprov = self._advisory(rec, "research", {"question": self.req["topic"], "max_steps": 4,
                                                       "knowledge": self._kn()}, "research_plan")
        rec.reason += f"; research plan {len(plan['questions'])} question(s) ({aprov['kind']}, advisory)"
        return {**DETERMINISTIC, "inputs": "synthetic_fixture (W02/W03 through the source connector gateway)",
                "advisory_tasks": [aprov]}

    # 2 ------------------------------------------------------------------------------------------------------------
    def s_opportunity_discovery(self, rec: StageRecord) -> dict[str, Any]:
        sig = [{"item_id": "w03", "text": f"interest in '{self.req['topic']}' rose (synthetic W03 fixture signal)"}]
        out, prov = self._task(rec, "opportunity_discovery", {"focus": self.req["topic"], "signals": sig,
                                                              "knowledge": self._kn(), "max_items": 5},
                               "opportunities")
        rec.reason = f"{len(out['opportunities'])} opportunity(ies), {prov['kind']} output (advisory)"
        return prov

    # 3 ------------------------------------------------------------------------------------------------------------
    def s_topic_selection(self, rec: StageRecord) -> dict[str, Any]:
        out, prov = self._task(rec, "topic_selection", {"theme": self.req["topic"], "platform": self.spec.platform,
                                                        "max_items": 3, "knowledge": self._kn()}, "topics")
        if self.req.get("topic_source") == "knowledge":
            return self._knowledge_topic(rec, prov, len(out["ideas"]))
        if (sig := self.req.get("from_signal")) is not None:
            from brain_nexus.agents.central_brain import category_knowledge as ck

            if why := signal_piece.ended(self.req):
                raise _Held(f"{signal_piece.ENDED}: {why}", rec.evidence)
            ck.record(self.co.svc.db, self.p.scope.tenant_id, self.runner.brand_id, self.runner.out_dir.name, [signal_piece.reference(sig)])
            rec.evidence["from_signal"] = sig
        rec.evidence["selected_topic"] = self.req["topic"]
        rec.evidence["selection_rule"] = ("deterministic: the requested calendar topic is used; model ideas are "
                                          "advisory alternatives (topic policy is enforced by the calendar)")
        rec.reason = f"selected '{self.req['topic']}' (deterministic); {len(out['ideas'])} advisory idea(s)"
        return prov

    def _knowledge_topic(self, rec: StageRecord, prov: dict[str, Any], ideas: int) -> dict[str, Any]:
        """Mission 43: the topic chosen from the brand's approved stored knowledge (deterministic; the model's ideas
        stay advisory). The choice and its candidates are recorded as knowledge references of this run."""
        from brain_nexus.agents.central_brain import topic_choice

        svc, tenant, brand = self.co.svc, self.p.scope.tenant_id, self.runner.brand_id
        theme, run_id = self.req["topic"], self.runner.out_dir.name
        choice = topic_choice.choose(svc.db, svc.settings, self.p, tenant, brand, theme, self.spec.key,
                                     memory=svc.brain.memory, run_id=run_id,
                                     min_score=float(self.req.get("min_topic_score") or 0.0))
        rec.evidence["topic_choice"] = {k: v for k, v in choice.items() if k != "candidates"}
        rec.evidence["candidates"] = [{k: c[k] for k in ("topic", "item_ref", "level", "score", "components", "excluded")}
                                      for c in choice["candidates"][:8]]
        rec.evidence["references_recorded"] = topic_choice.record_choice(svc.db, tenant, brand, run_id, choice)
        rec.evidence["selection_rule"] = choice["method"]
        pick = choice["selected"]
        if pick is None and self.req.get("on_no_topic") != "use_requested":
            raise _Held(f"NO_KNOWLEDGE_TOPIC: {choice['reason']}; nothing was planned", rec.evidence)
        topic = pick["topic"] if pick else theme
        self.st["selected_topic"] = topic
        self.st.pop("knowledge", None)  # the later stages read what is known about the chosen topic
        self.st["topic_choice"] = {"item_ref": pick["item_ref"] if pick else None, "level": pick["level"] if pick else None,
                                   "score": pick["score"] if pick else None, "reason": choice["reason"], "theme": theme}
        self.req = {**self.req, "topic": topic}
        self.runner.topic = topic
        if pick:  # stage 1 searched for the theme; stage 7 reports what the memory holds about the topic itself
            from brain_nexus.scenarios import retrieval_adapter

            self.st["memory_search"] = retrieval_adapter.search(self.api, self.who, brand_id=brand, query=topic)
        rec.evidence["selected_topic"] = topic
        rec.reason = f"selected '{topic}': {choice['reason']}"[:600] + f"; {ideas} advisory idea(s)"
        return prov

    # 4 ------------------------------------------------------------------------------------------------------------
    def _need_topic(self, rec: StageRecord) -> None:
        """A run whose topic stored knowledge must choose plans nothing without one (later stages hold on it)."""
        if self.req.get("topic_source") == "knowledge" and not self.st.get("selected_topic"):
            raise _Held("NO_KNOWLEDGE_TOPIC: no topic was chosen, so nothing is planned", rec.evidence)

    def s_content_strategy(self, rec: StageRecord) -> dict[str, Any]:
        self._need_topic(rec)
        svc, tenant, brand = self.co.svc, self.p.scope.tenant_id, self.runner.brand_id
        with svc.db.scoped(tenant, brand) as conn:
            plan = content_strategy.in_force(conn, tenant, brand)
        goal = plan["payload"]["goals"][0] if plan else "educate beginners"
        out, prov = self._task(rec, "content_strategy", {"objective": f"{goal}: {self.req['topic']}",
                                                         "knowledge": self._kn()}, "strategy")
        if plan:  # Mission 44, D-11: the approved version decides; what the task suggests stays a suggestion
            part = content_strategy.pillar_of(plan["payload"], self.st.get("selected_topic") or self.req["topic"])
            self.remember("content_strategy", {"ref": plan["ref"], "version": plan["version"], "approved_by": plan["decided_by"],
                                               "pillar": part["name"] if part else None})
            rec.reason = (f"follows the approved content strategy, version {plan['version']}"
                          + (f": {part['name']}, {part['share']} percent of all pieces" if part else "; the subject is in none of its pillars"))
        else:
            rec.reason = f"{len(out['pillars'])} pillar(s) suggested; the brand has no approved content strategy"
        return prov

    def _free_calendar_slot(self, rec: StageRecord) -> str | None:
        """Batch 9 integration: a long-lived sandbox already holds earlier runs' entries. A topic may be active only
        once per channel (calendar policy), so a planned topic holds the run with guidance (topics go into the copy
        verbatim and are never altered here; nothing is cancelled). Without a requested date, the first free date
        for the slot is used (the runner's negative check also probes date + 1, refused before insert). Returns a planned
        subject that has many of the same words: no reason to stop, the stage names it for the person who decides."""
        from brain_nexus.agents.central_brain import topic_choice
        from brain_nexus.core.plain_reasons import NEARLY_PLANNED
        from brain_nexus.publishing.calendar import topic_key

        rows = self.api.all_items("/sandbox/v1/calendar/entries", self.who,
                                  {"channel_id": self.st["channel"], "brand_id": self.runner.brand_id,
                                   "include_inactive": "false"})
        topic = self.runner._topic(self.spec)
        if topic_key(topic) in {r.get("topic_key") for r in rows}:
            raise _Held(f"TOPIC_ALREADY_PLANNED: '{topic}' already has an active entry on {self.st['channel']}; "
                        "start a run with another topic (nothing was cancelled or changed)",
                        {"channel_id": self.st["channel"], "topic": topic})
        near = next((str(r["topic"]) for r in rows if topic_choice.same_topic(str(r.get("topic") or ""), topic)), None)
        if near:  # Mission 45 (T015): asked before anything is written; an automation waits here for a person
            why = self.req.get("other_purpose")
            rec.evidence["nearly_same_subject"] = {"planned": near, "other_purpose": why}
            self.remember("near", rec.evidence["nearly_same_subject"])
            if not why:
                raise _Held(f"{NEARLY_PLANNED}: Nearly the same subject is already planned on this channel: \"{near[:200]}\". "
                            "Nothing was written yet.", {"channel_id": self.st["channel"], "topic": topic, **rec.evidence})
        if not self.req.get("planned_date"):
            self.runner.planned_date = self._free_day(rows, self.runner.planned_date, step=2)
        return None if near else next((str(r["topic"]) for r in rows if topic_choice.alike(str(r.get("topic") or ""), topic)), None)

    def _free_article(self, rec: StageRecord) -> str | None:
        """The same question for an article (C065). It is in no calendar, so the brand's other articles that wait for a person or
        were approved are asked. Returns a similar one for the person who decides."""
        from brain_nexus.agents.central_brain import topic_choice
        from brain_nexus.core.plain_reasons import NEARLY_PLANNED

        topic, why = self.runner.topic, self.req.get("other_purpose")
        with self.co.svc.db.scoped(self.p.scope.tenant_id, self.runner.brand_id) as conn:
            have = [str(x) for x in conn.execute(text(
                "SELECT coalesce(e.result->'state'->>'selected_topic', e.objective->>'topic') FROM brain_executions e JOIN approvals a ON"
                " a.tenant_id = e.tenant_id AND a.approval_id::text = e.result->'state'->>'approval_id' WHERE e.tenant_id = :t AND"
                " e.brand_id = :b AND e.objective->>'kind' = :k AND e.objective->>'pipeline' = 'article' AND a.decision IN ('PENDING', 'GO')"
                " AND e.execution_id <> CAST(:e AS uuid) ORDER BY e.created_at DESC"),
                {"t": self.p.scope.tenant_id, "b": self.runner.brand_id, "k": KIND, "e": self.runner.out_dir.name}).scalars()]
        near = next((x for x in have if topic_choice.same_topic(x, topic)), None)
        if near:
            rec.evidence["nearly_same_subject"] = {"planned": near, "other_purpose": why}
            self.remember("near", rec.evidence["nearly_same_subject"])
            if not why:
                raise _Held(f"{NEARLY_PLANNED}: The brand already has an article on nearly the same subject: \"{near[:200]}\". Nothing was"
                            " written yet.", {"topic": topic, **rec.evidence})
        return None if near else next((x for x in have if topic_choice.alike(x, topic)), None)

    def _free_day(self, rows: list[dict[str, Any]], d: date, *, step: int = 1) -> date:
        slots = {(r.get("planned_date"), r.get("slot_local")) for r in rows}
        while (d.isoformat(), self.spec.slot) in slots:
            d += timedelta(days=step)
        return d

    def _move_past_day(self, rec: StageRecord) -> dict[str, Any] | None:
        """The approval came after the planned day: the entry moves to the next free day (the calendar records it). A
        date that a person asked for is never moved: its preparation is held by the schedule check."""
        first = datetime.now(timezone.utc).date() + timedelta(days=1)
        eid = self.st["entry"]["entry_id"]
        rows = self.api.all_items("/sandbox/v1/calendar/entries", self.who,
                                  {"channel_id": self.st["channel"], "brand_id": self.runner.brand_id,
                                   "include_inactive": "false"})
        e = next((r for r in rows if r.get("entry_id") == eid), None)
        if self.req.get("planned_date") or e is None or date.fromisoformat(e["planned_date"]) >= first:
            return None
        day = self._free_day(rows, first)
        code, got = self.api.post(f"/sandbox/v1/calendar/entries/{eid}/reschedule", self.who, {
            "planned_date": day.isoformat(), "slot_local": e["slot_local"], "timezone": e["timezone"],
            "expected_version": e["version"]})
        self.api.ok(code, got, 200)
        return {"from": e["planned_date"], "to": day.isoformat(), "reason": "approved after the planned day"}

    # 5 ------------------------------------------------------------------------------------------------------------
    def s_agent_delegation(self, rec: StageRecord) -> dict[str, Any]:
        self._need_topic(rec)
        self._wording_exists(rec)
        similar = None
        article = self.spec is ARTICLE
        if self.req.get("test"):  # in no calendar: it takes no slot or topic from the client
            pass
        elif article:
            similar = self._free_article(rec)
            self.runner.article_refs = tuple(k["item_id"] for k in self._facts())
        elif self.st.get("planned_on"):  # Mission 44: this stage was interrupted; its own entry is not a conflict
            self.runner.planned_date = date.fromisoformat(self.st["planned_on"])
        else:
            similar = self._free_calendar_slot(rec)
            self.remember("planned_on", self.runner.planned_date.isoformat())
        with self._plan_words(rec):
            self.runner._s3_plan(self.spec, self.st, rec)
        rec.evidence["planned_date"] = None if article else self.runner.planned_date.isoformat()
        if self.st.get("near"):  # the record of the plan replaced what was noted before it
            rec.evidence["nearly_same_subject"] = self.st["near"]
        if similar:
            rec.evidence["similar_subject"] = similar
            rec.reason = f"{rec.reason or ''}; a similar subject is planned {'as an article' if article else 'on this channel'}: \"{similar[:200]}\"".lstrip("; ")
        full = self.st["full"]
        if not article:
            self.st["entry"] = {"entry_id": self.st["entry"]["entry_id"]}
        self.st["run"] = {"execution_id": full["execution_id"]}
        self.st["approval_id"] = full.get("approval_id")
        self.st["payload_sha256"] = (full.get("result") or {}).get("payload_sha256")
        spend = (full.get("plan") or {}).get("spend") or {}
        advisory = self._delegation_advice(rec, full)
        return {**DETERMINISTIC, "planner": "deterministic registry plan (pinned registry)",
                "execution_id": full["execution_id"], "generation_provider": spend.get("provider"),
                "advisory_tasks": advisory}

    @contextmanager
    def _plan_words(self, rec: StageRecord) -> Iterator[None]:
        """A real Hindi piece may rest on English facts: the language model writes its words later. The plan's own sample
        words come from templates and need knowledge in their language, so they are made in English and thrown away."""
        run = self.runner
        if not (self._is_real() and self.req.get("language") == "hi" and (self.spec is ARTICLE or not self._kn_full())):
            yield
            return
        rows = wording.keep(self.co.svc.brain.memory.knowledge(self.p, run.brand_id, ("knowledge",), limit=200), "en")
        titles = sorted({" ".join(str(r["title"] or "").split()) for r in rows} - {""})
        n = int(hashlib.sha256(str(self.req["topic"]).encode("utf-8")).hexdigest(), 16)
        asked = run.topic, run.language
        if titles:
            run.topic, run.language = titles[n % len(titles)], None
            rec.evidence["planned_from_fact"] = run.topic
        try:
            yield
        finally:
            run.topic, run.language = asked

    def _delegation_advice(self, rec: StageRecord, full: dict[str, Any]) -> list[dict[str, Any]]:
        """Final mission fm-3-brain: goal decomposition + agent selection (advisory) and the deterministic admission
        of the proposal (``admit_delegation`` = ``CentralRegistry.authorize_step`` per pair). The executed plan is
        the deterministic registry plan; a proposal never changes it."""
        from brain_nexus.agents.central_brain.intelligence.tasks import AgentSelectionOut, admit_delegation

        wf = self.spec.workflow_id
        plan_steps = [{"step_id": s.get("step_id"), "role_id": s.get("role_id"), "capability_id": s.get("capability_id"),
                       "disposition": s.get("disposition")} for s in (full.get("plan") or {}).get("steps") or []]
        ran = {s.get("step_id"): s.get("status") for s in full.get("steps") or []}
        for s in plan_steps:
            s["status"] = ran.get(s["step_id"])
        rec.evidence["plan_steps"] = plan_steps[:30]
        dec, p1 = self._advisory(rec, "agent_delegation", {"goal": f"educate beginners: {self.req['topic']}",
                                                           "workflow_id": wf, "max_steps": 5,
                                                           "knowledge": self._kn()}, "decomposition")
        sel, p2 = self._advisory(rec, "agent_selection", {"need": f"{self.req['topic']} ({self.spec.platform})",
                                                          "workflow_id": wf, "max_roles": 3}, "agent_selection")
        reg = getattr(self.co.svc.brain, "registry", None)
        planned = {(s["role_id"], s["capability_id"]) for s in plan_steps}
        if reg is not None:
            decision = admit_delegation(AgentSelectionOut.model_validate(sel), reg, wf).model_dump(mode="json")
            for it in decision["items"]:
                it["in_executed_plan"] = (it["role_id"], it["capability_id"]) in planned
        else:
            decision = {"workflow_id": wf, "items": [], "decided_by": "deterministic_registry_policy",
                        "note": "registry unavailable: nothing admitted"}
        rec.evidence["delegation_admission"] = decision
        rec.evidence["coordination"] = {"subtasks": len(dec.get("subtasks") or []),
                                        "proposed_pairs": len(sel.get("selections") or []),
                                        "admitted_pairs": sum(1 for i in decision["items"] if i["decision"] == "ALLOW"),
                                        "executed_plan_pairs": len(planned),
                                        "plan_changed_by_model": False}
        return [p1, p2]

    # 6 ------------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_script_generation(self, rec: StageRecord) -> dict[str, Any]:
        if self._is_real():
            return self._real_script(rec)
        self.runner._s4_content(self.spec, self.st, rec)
        res = self.st["full"]["result"]
        self.st["title"] = res.get("title")
        if bad := self._language_problem():
            self._refuse_language(rec, bad)
        prov = (self.st["full"]["plan"].get("spend") or {}).get("provider")
        kind = "mock" if prov == "mock" else ("deterministic" if not prov else "real")
        return {"kind": kind, "provider_id": prov or "none", "model_id": "mock" if kind == "mock" else None,
                "synthetic": kind != "real", "ai_generated": False if kind != "real" else None,
                "note": "the Central Brain run's draft steps (mock provider: synthetic, not AI output)"
                if kind == "mock" else "see the run's step records"}

    def _real_script(self, rec: StageRecord) -> dict[str, Any]:
        """Mission 44: a real piece says what the language model wrote from approved facts, or it is not made."""
        from brain_nexus.agents.central_brain import production_design as pd

        try:
            if (s := self.st.get("script")) is None:
                fmt, platform, _aspect = pd.format_of(self)
                prov = production_script.write(self, rec, format_key=fmt, platform=platform,
                                               language=self.req.get("language") or "en")
                self.st["title"] = self.st["script"]["title"]
                return prov
        except _Held as h:
            self._end_real(rec, h.reason)
            raise
        rec.evidence["script"], rec.reason = s, "script written before"
        return {**production_script.written_by(s), "note": "written in an earlier pass of this run; not ordered again"}

    # 7 ------------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_brand_memory(self, rec: StageRecord) -> dict[str, Any]:
        from brain_nexus.scenarios import retrieval_adapter

        mem = self.st.get("memory_search") or {}
        rec.evidence = {"memory_search": mem, "plan_retrieval": retrieval_adapter.plan_evidence(self.st["full"]),
                        "approved_knowledge_items": len(self._kn())}
        self.runner._art(self.st, rec, "memory.json", rec.evidence)
        if not mem.get("hits"):
            raise _Held("NO_RETRIEVAL_HITS: brand memory search returned nothing for the topic", rec.evidence)
        rec.reason = (f"memory search {mem['hits']} hit(s) (synthetic local embeddings); "
                      f"{len(self._kn())} approved knowledge item(s) used as trusted context")
        dups = ((rec.evidence["plan_retrieval"].get("result_memory_evidence") or {}).get("prior_content_duplicates")
                or {})
        rec.evidence["duplicate_detection"] = {"objective": len(dups.get("objective") or []),
                                               "draft": len(dups.get("draft") or []),
                                               "method": "exact hash / cosine distance on synthetic local embeddings",
                                               "effect": "INFO finding only"}
        return {**DETERMINISTIC, "embedder": mem.get("embedder_id"), "real_embeddings": mem.get("real_embeddings"),
                "origin": "human_approved_knowledge",
                "knowledge_basis": {"human_approved_items": len(self._kn()),
                                    "item_ids": [k["item_id"] for k in self._kn()][:8],
                                    "source": "db:memory_items (human APPROVED) + memory search (context only)"}}

    # 8 ------------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_claim_extraction(self, rec: StageRecord) -> dict[str, Any]:
        self._checked(self.runner._s5_claims, rec)
        out, prov = self._task(rec, "claim_extraction", {"text": self._payload()[:20_000]}, "claims_model")
        if not out.get("all_unverified") or any(c.get("verification_status") != "UNVERIFIED"
                                                for c in out.get("claims", [])):
            raise ApiError("expectation failed: every extracted claim UNVERIFIED")
        rec.reason += f"; stage task: {len(out['claims'])} claim(s) ({prov['kind']}), all UNVERIFIED"
        return prov

    # 9 ------------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_evidence_matching(self, rec: StageRecord) -> dict[str, Any]:
        reports = [(s["capability_id"], (s.get("output") or {}).get("claims_pipeline"))
                   for s in self.st["full"].get("steps", []) if (s.get("output") or {}).get("claims_pipeline")
                   and not self.st.get("script")]  # those steps read other words than the real script's
        origin = "run step"
        if reports:
            cap, rep = reports[-1]
        else:  # e.g. W10: no claims step is wired; run the same deterministic pipeline on the generated copy
            from brain_nexus.agents.central_brain.claims_b8b import run_claims_pipeline
            from brain_nexus.agents.central_brain.production_script import stated

            ev = [{"item_id": k["item_id"], "text": k["text"], "source_ref": k.get("source_ref", ""),
                   "origin": "human", "approval": "APPROVED", "store": k.get("store", "memory_items")} for k in self._kn_full()]
            cap, origin = "production-stage-9", "production stage (no claims step in this workflow)"
            rep = run_claims_pipeline(SimpleNamespace(binding=None, handle=None, step=None),
                                      {"text": stated(self.st.get("script"), self._payload())[:20_000] or "(empty)", "evidence": ev},
                                      role_id="A16", capability_id="C038").model_dump(mode="json")
        verdicts: dict[str, int] = {}
        for c in rep.get("claims", []):
            verdicts[c["verdict"]] = verdicts.get(c["verdict"], 0) + 1
        if any(c.get("independently_verified") for c in rep.get("claims", [])):
            raise ApiError("expectation failed: no claim independently verified by the pipeline")
        rec.evidence = {"capability_id": cap, "report_origin": origin, "mode": rep.get("mode"), "verdicts": verdicts,
                        "sources": len(rep.get("sources", [])), "summary": rep.get("summary"),
                        "requires_human_approval": rep.get("requires_human_approval"),
                        "model_can_verify": rep.get("model_can_verify"), "report_sha256": rep.get("report_sha256"),
                        # Mission 45: which statement rests on which knowledge entry (the content passport names them)
                        "claims": [{"claim_id": c["claim_id"], "verdict": c["verdict"], "sources": [
                            s["evidence_id"] for s in c.get("sources") or [] if s.get("usage") == "claim_support"][:10]}
                            for c in rep.get("claims", [])[:60]]}
        self.runner._art(self.st, rec, "evidence_matching.json", rep)
        rec.reason = (f"{sum(verdicts.values())} claim(s) mapped {verdicts} by deterministic code; SUPPORTED means "
                      "approved evidence found, never independently verified; human approval still required")
        kind = {"deterministic": "deterministic", "mock_assisted": "mock", "model_assisted": "real"}.get(
            rep.get("mode"), "deterministic")
        return {"kind": kind, "synthetic": bool(rep.get("synthetic", True)),
                "ai_generated": bool(rep.get("ai_generated")), "verdict_source": "deterministic",
                "report": f"{cap}.claims_pipeline"}

    # 10 -----------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_compliance(self, rec: StageRecord) -> dict[str, Any]:
        self._checked(self.runner._s6_compliance, rec)
        self._brand_words(rec)
        # Mission 41 Lane G (finding 11): the advisory assist sees the run's own classification too (unknown: financial)
        out, prov = self._task(rec, "compliance", {"text": self._payload()[:20_000],
                                                   "financial": is_financial(self.st.get("full"))},
                               "compliance_assist")
        rec.evidence["advisory_flags"] = len(out.get("flags") or [])
        rec.evidence["decision_by"] = "deterministic content policy + the run's review step (advisory model output)"
        rec.reason += f"; advisory assist {prov['kind']} ({rec.evidence['advisory_flags']} flag(s))"
        return prov

    # 11 -----------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_creative_direction(self, rec: StageRecord) -> dict[str, Any]:
        self._words_only()
        if (who := studio_choice(self.co.svc, self.p, self.runner.out_dir.name, self.req)) is not None:
            rec.evidence["presenter_and_voice"] = {k: who[k] for k in (
                "selection_id", "status", "mode", "avatar_id", "voice_id", "presenter_engine", "simulated")}
        self.runner._s7_creative(self.spec, self.st, rec)
        medium = {"short_video": "video", "long_video": "video"}.get(self.spec.render_kind, "image")
        if self.spec.key == "carousel":
            medium = "carousel"
        out, prov = self._task(rec, "creative_direction", {"brief": f"{self.st.get('title') or self.req['topic']}",
                                                           "medium": medium, "knowledge": self._kn()}, "direction")
        self.st["direction"] = out
        self.st["storyboard_ready"] = bool(self._steps().get("C022", {}).get("output"))
        rec.reason += f"; creative direction {prov['kind']} ({medium})"
        return prov

    # 12 -----------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_image_generation(self, rec: StageRecord) -> dict[str, Any]:
        self._words_only()
        from brain_nexus.agents.central_brain import production_design as pd
        from brain_nexus.media.provider_tasks import provider_image_size

        if pd.orders_real_media(self):  # Mission 44: bought once, by the creative engine
            raise _NotApplicable("real media are ordered once, at stage 14, by the creative engine")
        video = self.spec.render_kind in ("short_video", "long_video")
        # home lane C (G1): the delivery frame is composed at stage 14; the provider is asked for its own size
        frame = ((1280, 720) if self.spec.key == "longform" else (1080, 1920)) if video else (1080, 1080)
        w, h = provider_image_size(*frame)
        real = self.ai.requested_mode == "real"
        provider = "openai" if real else "mock"
        tone = ", ".join((self.st.get("direction") or {}).get("tone") or ["clear", "neutral"])
        brief = f"{(self.st.get('title') or self.req['topic'])[:160]}. Tone: {tone}. No text, no logos, no people."
        body = {"brand_id": self.runner.brand_id, "provider_id": provider, "submit": True,
                "image": {"task_id": f"prod-{self.runner.run_tag}-img", "brief": brief[:900], "width": w, "height": h,
                          "purpose": "thumbnail" if video else "feed_visual"}}
        code, r = self.api.post("/sandbox/v1/creative/image/generate", self.who, body)
        _hold_on_unavailable(code, r)
        r = self.api.ok(code, r, 200)
        rec.evidence = {k: r.get(k) for k in ("task_id", "decision", "reason", "error_kind", "asset_is_mock",
                                              "presented_as", "provider_generated_pixels", "spec_sha256")}
        rec.evidence.update({"delivery_frame": f"{frame[0]}x{frame[1]}", "provider_size": f"{w}x{h}",
                             "composition": "cover-fit into the delivery frame at stage 14 (when a stored provider "
                                            "image exists)"})
        self.st["image_request"] = {"delivery_frame": list(frame), "provider_size": [w, h]}
        ing = r.get("ingested") or {}
        if r.get("provider_generated_pixels") and ing.get("sha256"):
            self.st["image_asset"] = ing["sha256"]  # G3: fed into composition at stage 14
        self.runner._art(self.st, rec, "image_task.json", r)
        asset = r.get("asset") or {}
        if r.get("decision") != "ALLOW":
            raise _Held(f"IMAGE_GENERATION_REFUSED: {r.get('reason') or r.get('decision')} (real image generation "
                        "needs every real gate; the local SANDBOX render of stage 14 is used instead)",
                        {**rec.evidence, "_provenance": {**DETERMINISTIC, "provider_id": provider,
                                                         "fallback": "local SANDBOX layout render (stage 14)"}})
        mock = bool(r.get("asset_is_mock"))
        rec.reason = (f"image task {r.get('decision')} via the gateway; "
                      + ("mock reference only (synthetic, not AI output); local SANDBOX render used" if mock
                         else "provider asset reference recorded"))
        return {"kind": "mock" if mock else "real", "provider_id": asset.get("provider_id") or provider,
                "model_id": asset.get("model_id") or ("mock" if mock else None), "synthetic": mock,
                "ai_generated": not mock, "request_ref": asset.get("provider_request_ref") or asset.get("storage_ref")}

    # 13 -----------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_voiceover(self, rec: StageRecord) -> dict[str, Any]:
        if self.spec.render_kind not in ("short_video", "long_video"):
            raise _NotApplicable(f"{self.spec.key}: no voiceover in this format")
        from brain_nexus.agents.central_brain import production_design as pd

        if pd.orders_real_media(self):  # Mission 44: bought once, by the creative engine
            raise _NotApplicable("real media are ordered once, at stage 14, by the creative engine")
        sb = self._steps().get("C022", {}).get("output")
        if not sb:
            raise _Held("NO_STORYBOARD: the run produced no storyboard (C022) for the voiceover script")
        real = self.ai.requested_mode == "real"
        # Mission 39 lane E: configurable narration provider (automation > brand > default); mock runs stay mock
        from brain_nexus.media import provider_pipeline

        # Mission 43: also by client, language, content type and length, and from the Super Admin's selections
        sel, sel_problem = provider_pipeline.resolve_safe(
            self.runner.brand_id, self.req.get("automation_id"), tenant_id=self.p.scope.tenant_id, db=self.co.svc.db,
            language=self.req.get("narration_language") or self.req.get("language"), content_type=self.spec.key,
            seconds=sb.get("duration_s"), **_studio_layers(self.req))
        if real and sel_problem:  # never fall back to another paid provider than the one configured
            raise _Held(f"PROVIDER_SELECTION_UNREADABLE: {sel_problem[:120]}")
        who = studio_choice(self.co.svc, self.p, self.runner.out_dir.name, self.req) if real else None
        if who is not None:
            from brain_nexus.media.studio_choice import narrated

            sel = narrated(sel, who["result"].get("narration"))
        sel = sel.for_mode("real" if real else "mock")
        self.st["provider_pipeline"] = {**sel.model_dump(mode="json"), "problem": sel_problem,
                                        "lip_sync": sel.lip_sync()}
        if sel.narration == "none":
            raise _NotApplicable("provider pipeline: narration disabled for this brand/automation")
        narrator = sel.narration if real else "mock"
        body = {"brand_id": self.runner.brand_id, "task_id": f"prod-{self.runner.run_tag}-vo", "storyboard": sb,
                "workflow_id": self.spec.workflow_id, "provider_id": narrator, "submit": True}
        if voice := self.req.get("narration_language") or self.req.get("language"):  # Mission 39 lane J; Mission 44
            body["language"] = voice
        if self.req.get("narration_voice_id"):
            body["voice_id"] = self.req["narration_voice_id"]
        elif who is not None and who["voice_provider"] == narrator:
            body["voice_id"] = who["voice_id"]
        if who is not None and narrator == "elevenlabs" and (model := who["result"].get("speech_model")):
            body["speech_model"] = model
        if who is not None and narrator == "elevenlabs" and who["result"].get("direction"):  # Mission 44
            body["direction"] = who["result"]["direction"]
        code, r = self.api.post("/sandbox/v1/creative/voiceover/prepare", self.who, body)
        _hold_on_unavailable(code, r)
        r = self.api.ok(code, r, 200)
        tasks = list(r.get("provider_tasks") or [])
        rec.evidence = {"status": r.get("status"), "reason": r.get("reason"), "provider_tasks": tasks,
                        "speech_chunks": (r.get("checks") or {}).get("speech_chunks"),  # home lane C (G2)
                        "provider_pipeline": self.st["provider_pipeline"],  # Mission 39 lane E
                        "assets": [{"role": a.get("role"), "mime_type": a.get("mime_type"),
                                    "asset_sha256": a.get("asset_sha256")} for a in r.get("assets") or []]}
        self.st["_media"] = [{"asset_sha256": a.get("asset_sha256"), "mime_type": a.get("mime_type"),
                              "role": a.get("role"), "synthetic": True, "publish": "BLOCKED"}
                             for a in r.get("assets") or [] if a.get("asset_sha256")]
        self.runner._art(self.st, rec, "voiceover.json", r)
        if r.get("status") not in ("RENDERED", "RENDERED_WITH_ISSUES"):
            raise _Held(f"VOICEOVER_{r.get('status')}: {r.get('reason')}", rec.evidence)
        decisions = {str(t.get("decision")) for t in tasks}
        real_ok = real and "ALLOW" in decisions and not any(t.get("synthetic", True) for t in tasks)
        rec.reason = (f"voiceover prepared ({r.get('status')}); speech task {', '.join(sorted(decisions)) or 'n/a'}; "
                      "local synthetic tone bed + timed script (not AI speech)" if not real_ok else
                      "voiceover prepared with a provider speech task")
        return {"kind": "real" if real_ok else ("mock" if "ALLOW" in decisions else "deterministic"),
                "provider_id": narrator, "synthetic": not real_ok, "ai_generated": real_ok,
                "speech_tasks": tasks[:4]}

    # 14 -----------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_video_composition(self, rec: StageRecord) -> dict[str, Any]:
        if self.req.get("text_only"):
            self.st["package"] = self._package(rec, [])
            self._words_only()
        composed: list[dict[str, Any]] = []
        rendered = False
        try:
            self._render_media(rec)
            rendered = True
        finally:
            composed = self._compose_provider_image(rec)
            composed += self._carousel_manifest(rec)
            self.st["_media"] = [{"asset_sha256": f.get("sha256") or f.get("asset_sha256"),
                                  "mime_type": f.get("mime_type"), "file": f.get("file"), "role": f.get("role"),
                                  "synthetic": f.get("synthetic", True), "publish": b.get("publish")}
                                 for b in rec.evidence.get("bundles") or [] for f in b.get("files") or []]
            self.st["_media"] += [{"asset_sha256": f["sha256"], "mime_type": f.get("mime_type"), "file": None,
                                   "role": f.get("role"), "synthetic": f.get("synthetic", True), "publish": "BLOCKED"}
                                  for f in composed]
            # home lane B: W08/W09 presenter segment (see presenter_segment_b), only after a successful render; it
            # runs before the package so lane C's optional presenter slot reflects it.
            # Mission 38 lane F: the automatic presenter pipeline (gate -> consent -> reservation -> jobs -> polling
            # -> assets -> timeline -> render -> QC -> package) replaces the operator call.
            if rendered and self.spec.key in ("longform", "shorts"):
                presenter_pipeline_b(self, rec.evidence)
                self.st["presenter"] = rec.evidence.get("presenter_segment")
            self.st["package"] = self._package(rec, composed)
            if rendered and self.spec.key in ("longform", "shorts"):
                presenter_package_items(self.st["package"], self.st.get("presenter_pipeline"))
            rec.evidence["package"] = {k: self.st["package"].get(k) for k in ("content_type", "complete", "missing",
                                                                              "failing")}
        pp = self.st.get("presenter_pipeline") if rendered and self.spec.key in ("longform", "shorts") else None
        if pp and pp.get("status") == "WAITING":
            raise _Waiting(f"{pp.get('code')}: {pp.get('reason')}",
                           {"kind": "presenter_pipeline", "code": pp.get("code"),
                            "resume": "POST /sandbox/v1/production/runs/{run_id}/advance (or the queue-mode activity); "
                                      "in-flight segments are reconciled by id, never re-submitted"})
        if pp and pp.get("status") == "HELD":
            raise _Held(f"{pp.get('code')}: {pp.get('reason')}", {**rec.evidence,
                                                                 "_provenance": {**DETERMINISTIC,
                                                                                 "renderer": rec.evidence.get("renderer")}})
        self._media_language(rec)
        if pp and pp.get("status") == "READY_FOR_APPROVAL":
            rec.reason = (rec.reason + "; " if rec.reason else "") + str(pp.get("reason"))
        return {**DETERMINISTIC, "renderer": rec.evidence.get("renderer"),
                "note": "creative engine render, inspected by the quality checks (brand kit not yet approved)"
                        if self.st.get("design") else
                        "local Pillow/FFmpeg renders of synthetic SANDBOX layouts (not brand approved)"}

    def _render_media(self, rec: StageRecord) -> None:
        """Mission 43: the creative engine makes the media (``production_design``); the plain layout cards only when it
        cannot, and then the record says why."""
        from brain_nexus.agents.central_brain import production_design as pd

        declined = None
        try:
            design = pd.render(self, rec)
            if design is not None:
                self.st["design"], self.st["draft_wording"] = design, design["draft_wording"]
                self.st["notices_used"] = design["notices_used"]
                if design["holds"]:
                    raise _Held("DESIGN_QUALITY_HELD: " + "; ".join(design["holds"])[:400], rec.evidence)
                return
        except pd.Blocked as e:
            self._end_real(rec, e.reason)
            raise _Held(e.reason, {**rec.evidence, **e.evidence}) from e
        except pd.Declined as e:
            if self._is_real():  # plain cards are a stand-in as well
                self._end_real(rec, why := f"REAL_PIECE_NOT_MADE: {e.code}: {e.message[:300]}")
                raise _Held(why, {**rec.evidence, "design": {"status": "NOT_MADE", "code": e.code, "reason": e.message}}) from e
            declined = {"status": "NOT_MADE", "code": e.code, "reason": e.message}
        if self._is_real():  # the creative engine is switched off: the plain cards are no real piece
            self._end_real(rec, why := "REAL_PIECE_NOT_MADE: the creative engine is switched off here")
            raise _Held(why, rec.evidence)
        if self.req.get("language") == "hi":  # the plain cards' font has no Devanagari: empty boxes are no media
            raise _Held("HINDI_LAYOUT_UNAVAILABLE: only the creative engine can draw Hindi text and it made nothing"
                        + (f" ({declined['code']}: {declined['reason'][:160]})" if declined else " (it is switched off)"),
                        {**rec.evidence, "design": declined})
        self.runner._s8_render(self.spec, self.st, rec)
        if declined:
            rec.evidence["design"] = declined
            rec.reason += f"; plain layout used ({declined['code']}: {declined['reason'][:160]})"

    def _carousel_manifest(self, rec: StageRecord) -> list[dict[str, Any]]:
        """Home integration: the W10 carousel sequence manifest for a connected run (the creative render stores the
        slides only). Deterministic JSON of the rendered slide order and hashes, stored next to the run media;
        synthetic, publish BLOCKED. Nothing is written when no slide was rendered or a manifest already exists."""
        if self.spec.key != "carousel":
            return []
        files = [f for b in rec.evidence.get("bundles") or [] for f in b.get("files") or []]
        if any(str(f.get("role") or "") == "sequence_manifest" for f in files):
            return []
        slides = sorted((f for f in files if str(f.get("role") or "").startswith("slide_")),
                        key=lambda f: int(str(f.get("role")).split("_", 1)[1]) if str(f.get("role")).split("_", 1)[1].isdigit() else 0)
        if not slides:
            return []
        seq = {"kind": "carousel_sequence_manifest", "workflow_id": "W10", "run_id": self.st.get("run_id"),
               "slides": [{"index": i, "role": f.get("role"), "asset_sha256": f.get("sha256") or f.get("asset_sha256"),
                           "mime_type": f.get("mime_type"), "file": f.get("file")} for i, f in enumerate(slides, 1)],
               "count": len(slides), "synthetic": True, "publish": "BLOCKED"}
        body = json.dumps(seq, sort_keys=True, indent=1).encode("utf-8")
        name = "w10_sequence_manifest.json"
        media_dir = self.st["dir"] / "artifacts" / "media"
        media_dir.mkdir(parents=True, exist_ok=True)
        (media_dir / name).write_bytes(body)
        sha = hashlib.sha256(body).hexdigest()
        rec.evidence["sequence_manifest"] = {"sha256": sha, "slides": len(slides), "file": name, "synthetic": True}
        return [{"sha256": sha, "role": "sequence_manifest", "mime_type": "application/json", "file": name,
                 "synthetic": True}]

    def _compose_provider_image(self, rec: StageRecord) -> list[dict[str, Any]]:
        """Home lane C (G3): a stored NON-mock stage-12 image is cover-fitted into the delivery frame through the
        existing compose endpoint (caller's credentials; rights UNKNOWN => publish BLOCKED). Mock references never
        are: the local SANDBOX layout render stands."""
        base = self.st.get("image_asset")
        variant = {"shorts": "9:16", "longform": "16:9"}.get(self.spec.key, "1:1")
        if not base:
            rec.evidence["provider_image_composition"] = {
                "status": "NOT_APPLICABLE", "variant": variant,
                "reason": "stage 12 stored no provider image (mock reference or refused); local SANDBOX layout used"}
            return []
        code, r = self.api.post("/sandbox/v1/creative/render/thumbnail/compose", self.who,
                                {"brand_id": self.runner.brand_id, "variant": variant, "image_format": "png",
                                 "headline": str(self.st.get("title") or self.req["topic"])[:200],
                                 "base_asset_sha256": base})
        if code != 200 or not isinstance(r, dict):
            rec.evidence["provider_image_composition"] = {"status": "FAILED", "variant": variant, "http": code,
                                                          "reason": str((r or {}).get("message") if isinstance(
                                                              r, dict) else r)[:300]}
            return []
        files = [{"role": a.get("role"), "mime_type": a.get("mime_type"), "sha256": a.get("asset_sha256"),
                  "width": a.get("width"), "height": a.get("height"), "synthetic": a.get("synthetic"),
                  "derived_from": (a.get("provenance") or {}).get("derived_from")} for a in r.get("assets") or []]
        rec.evidence["provider_image_composition"] = {"status": r.get("status"), "variant": variant,
                                                      "base_asset_sha256": base, "files": files,
                                                      "publish": "BLOCKED"}
        return files

    def _package(self, rec: StageRecord, composed: list[dict[str, Any]]) -> dict[str, Any]:
        """Home lane C: the content type's output package, checked for completeness (never an approval)."""
        try:
            steps = {cap: (s.get("output") or {}) for cap, s in self._steps().items()}
            media_dir = self.st["dir"] / "artifacts" / "media"
            files, statuses = [], []
            for b in rec.evidence.get("bundles") or []:
                statuses.append(str(b.get("status")))
                for f in b.get("files") or []:
                    ff = dict(f)
                    if f.get("mime_type") in ("application/x-subrip", "text/vtt") and f.get("file"):
                        p = media_dir / str(f["file"])
                        ff["text"] = p.read_text(encoding="utf-8") if p.is_file() else None
                    files.append(ff)
            files += composed
            meta = steps.get("C027") or None
            design = steps.get("C024") or None
            palette = (steps.get("C023") or {}).get("palette")
            caption = (steps.get("C026") or {}).get("caption")
            made = self.st.get("design") or {}
            if meta and made.get("chapters"):  # the video's own times, not the plan's
                from brain_nexus.agents.central_brain.production_design import with_chapters

                meta = {**meta, "description": with_chapters(str(meta.get("description") or ""),
                                                             [(int(a), str(t)) for a, t in made["chapters"]])}
            script = self.st.get("script")
            if self.spec is ARTICLE:
                meta = production_script.search_view(script) if script else (self.st["full"].get("result") or {}).get("meta")
            elif script:  # a real piece is described with its own words, never with those of the simulated text
                meta = {**(meta or {}), "title": script["title"], "description": production_script.description(
                    script, [(int(a), str(t)) for a, t in made.get("chapters") or []])}
            text = caption if self.spec.key in ("static", "carousel") and caption and not script else self._payload()
            return build_package(self.spec.key, title=str(self.st.get("title") or ""), text=text, files=files,
                                 metadata=meta, design=design, palette=palette,
                                 alt_texts=made.get("alt_texts") or [a.get("alt_text", "") for a in
                                                                     (design or {}).get("assets") or []],
                                 design_quality=made or None,
                                 presenter=self.st.get("presenter"), render_status=statuses or None,
                                 financial=is_financial(self.st.get("full")), text_only=bool(self.req.get("text_only")))
        except Exception as e:  # noqa: BLE001 - a package defect is recorded, never hidden
            return {"content_type": self.spec.key, "complete": False, "missing": [], "failing": ["package_error"],
                    "error": f"{type(e).__name__}: {str(e)[:300]}", "items": [], "synthetic": True,
                    "publish": "BLOCKED"}

    # 15 -----------------------------------------------------------------------------------------------------------
    @_needs("full")
    def s_evaluation(self, rec: StageRecord) -> dict[str, Any]:
        out, prov = self._task(rec, "evaluation", {"candidate": self._payload()[:20_000] or "(empty)",
                                                   "knowledge": self._kn()}, "evaluation")
        scores = {s["criterion"]: s["score"] for s in out.get("scores", [])}
        rec.evidence["scores"] = scores
        rec.reason = f"advisory scores {scores} ({prov['kind']}); never a gate or an approval"
        return prov

    def _all_items(self, path: str) -> list[dict[str, Any]]:
        return self.api.all_items(path, self.who)  # every page (Batch 9 integration)

    # 16 -----------------------------------------------------------------------------------------------------------
    @_needs("approval_id")
    def s_approval(self, rec: StageRecord) -> dict[str, Any]:
        if real := bool(self.st.get("script")):
            self._ask_for_the_piece(rec)
        aid = self.st["approval_id"]
        item = next((i for i in self._all_items("/sandbox/v1/approvals") if i["approval_id"] == aid), None)
        if item is None:
            raise ApiError("expectation failed: the run's approval is visible in scope")
        rec.evidence = {**(rec.evidence or {}), "approval_id": aid, "decision": item.get("decision"), "asset_hash": item.get("asset_hash"),
                        "approver_id": item.get("approver_id"), "approver_kind": item.get("approver_kind"),
                        "separation_of_duties": item.get("separation_of_duties"),
                        "decided_by_this_run": False}
        if item["asset_hash"] != self.st.get("payload_sha256"):
            raise ApiError("expectation failed: the approval is bound to the generated asset hash")
        if item["decision"] == "PENDING" and (looked := self._ai_review(rec)) is not None and looked["goes_on"]:
            # Mission 47 (PROPOSED ADR-0080): the approval stays open. Only the preparation of the schedule goes on; publishing asks a person
            self.st["approval"] = True
            rec.reason = (f"checked by independent AI agents; it goes on under the routine operation that {looked['allowed_by']} switched on"
                          + (" (rehearsal of a simulated piece)" if looked["rehearsal"] else "") + ". This is no approval; publishing stays off")
            return {**DETERMINISTIC, "decided_by": "routine operation of the brand (core.ai_governance)", "origin": "ai_review"}
        if item["decision"] == "PENDING" and real:
            raise _Waiting("READY_FOR_REVIEW: another person of the team looks at the finished piece and approves or rejects "
                           "exactly these words and files. Publishing stays off",
                           {"approval_id": aid, "asset_hash": item["asset_hash"]})
        if item["decision"] == "PENDING":
            raise _Waiting("AWAITING_INDEPENDENT_APPROVAL: an independent approver decides via "
                           f"POST /sandbox/v1/approvals/{aid}/decision (the requester is refused SELF_APPROVAL)",
                           {"approval_id": aid, "asset_hash": item["asset_hash"]})
        if item["approver_id"] == self.co_actor():
            raise ApiError("expectation failed: the approver differs from the requester")
        if item["decision"] != "GO":
            raise _Held(f"APPROVAL_{item['decision']}: the independent approver did not approve", rec.evidence)
        self.st["approval"] = True
        rec.reason = (f"{item['decision']} by {item.get('approver_id')} ({item.get('approver_kind')}); "
                      "SANDBOX_SYNTHETIC approvals never satisfy the release_human gate")
        return {**DETERMINISTIC, "decided_by": "independent approver (existing approval service)",
                "origin": "human_decision"}

    def _ai_review(self, rec: StageRecord) -> dict[str, Any] | None:
        """Mission 47: the independent agents look at the finished piece, if the brand asks for it. Whatever fails here leaves the piece
        waiting for a person, as before."""
        from brain_nexus.agents.central_brain import ai_review

        try:
            looked = ai_review.of_piece(self)
        except Exception as e:  # noqa: BLE001 - no review is no reason to stop: a person decides
            logging.getLogger("brain_nexus.ai_review").exception("ai review failed", extra={"event": "ai_review_failed"})
            looked = {"goes_on": False, "rehearsal": False, "failed": type(e).__name__, "why": ["The AI review could not be made. A person decides."]}
        if looked is not None:
            rec.evidence = {**(rec.evidence or {}), "ai_review": looked}
            self.remember("ai_review", looked)
        return looked

    def _ask_for_the_piece(self, rec: StageRecord) -> None:
        """Mission 44: the generation run's approval is about its sample words, so it says nothing about a real piece and is
        withdrawn. A person decides on this piece: exactly the words of the script and exactly the finished files. The
        rules of a decision are the usual ones (never the person who started the run; a financial review where due)."""
        from brain_nexus.core import takeover

        files = sorted((self.st.get("design") or {}).get("main_sha256") or [])
        if not files and self.st.get("text_only") is not True:
            raise _Held("NOTHING_TO_REVIEW: no finished file was made", rec.evidence)
        words = self.st["script"]["sha256"]
        sha = production_script.piece_sha(words, files)
        rec.evidence = {"script_sha256": words, "files": files}
        if self.st.get("payload_sha256") == sha:
            return
        rid, sample = self.runner.out_dir.name, self.st["approval_id"]
        aid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"bn-production:piece:{self.p.scope.tenant_id}:{rid}:{sha}"))
        with self.co.svc.db.scoped(self.p.scope.tenant_id, self.runner.brand_id) as conn:
            made = conn.execute(text(
                "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id,"
                " risk_class, level, decision, source, synthetic) SELECT CAST(:a AS uuid), tenant_id, brand_id, coalesce(property_id, :p), :s,"
                " :h, author_id, risk_class, level, 'PENDING', source, synthetic FROM approvals"
                " WHERE approval_id = CAST(:old AS uuid) ON CONFLICT (approval_id) DO NOTHING"),
                {"a": aid, "s": f"brain:{rid}:{self.st.get('title') or self.req['topic']}"[:500], "h": sha, "old": sample,
                 "p": self.runner.property_id})  # W11 makes its sample for the whole brand
            if made.rowcount:
                takeover.revoke_pending(conn, sample, "system:real-run", "SAMPLE_WORDS: the real piece is decided on its own")
        self.remember("approval_id", aid)
        self.remember("payload_sha256", sha)

    def co_actor(self) -> str:
        return self.runner._actors["author"]

    # 17 -----------------------------------------------------------------------------------------------------------
    @_needs("approval", "entry", "run")
    def s_scheduling(self, rec: StageRecord) -> dict[str, Any]:
        moved = self._move_past_day(rec)
        self.runner._s10_schedule(self.spec, self.st, rec)
        rec.evidence["moved"] = moved
        got = [i for i in self._all_items("/sandbox/v1/receipts") if i.get("asset_sha256") == self.st["payload_sha256"]]
        rec.evidence["receipts"] = [{"receipt_id": g["receipt_id"], "delivery": g["delivery"],
                                     "synthetic": g["synthetic"]} for g in got]
        if any(g["delivery"] != "SANDBOX_NO_EXTERNAL_CALL" or not g["synthetic"] for g in got):
            raise ApiError("expectation failed: only synthetic SANDBOX_NO_EXTERNAL_CALL receipts")
        rec.reason += f"; {len(got)} synthetic receipt(s), NOT_PUBLISHED"
        return {**DETERMINISTIC, "publish": "BLOCKED_BY_POLICY (A29)"}

    # 18 -----------------------------------------------------------------------------------------------------------
    @_needs("schedule")
    def s_performance(self, rec: StageRecord) -> dict[str, Any]:
        w16 = self.st.get("w16")
        if not w16:
            obs = [o.model_dump(mode="json") for o in (self.adv.observations if self.adv else [])]
            if not obs:
                raise _Waiting("AWAITING_RECORDED_EVIDENCE: W16 runs only on recorded first-party observations "
                               "(none exist while publishing is OFF); advance with recorded observations",
                               {"run_status": "AWAITING_EVIDENCE"})
            for o in obs:
                o.setdefault("channel_id", self.st["channel"])
            starts = sorted(o["window_start_at"] for o in obs)
            ends = sorted(o["window_end_at"] for o in obs)
            code, w = self.api.post("/sandbox/v1/analytics/metrics", self.who,
                                    {"brand_id": self.runner.brand_id, "window_start_at": starts[0],
                                     "window_end_at": ends[-1], "observations": obs})
            w = self.api.ok(code, w, 202)
            w16 = {"execution_id": w["execution_id"], "approval_id": w.get("approval_id"), "status": w["status"],
                   "verdict": w.get("verdict"), "evidence_synthetic_only": w.get("evidence_synthetic_only"),
                   "failure": f"{w.get('failure_code')}: {w.get('failure_message')}",
                   "synthetic_observations": sum(1 for o in obs if o["synthetic"]),
                   # Final mission fm-3-brain: compact metric points for the stage-19 optimization task.
                   "metrics": _metric_points(beyond_reporting(obs))}
            self.st["w16"] = w16
            self.runner._art(self.st, rec, "performance.json", w)
        rec.evidence = dict(w16)
        if w16["status"] == "HELD":
            raise _Held(f"W16 HELD: {w16['failure']}", rec.evidence)
        if w16.get("approval_id"):
            item = next((i for i in self._all_items("/sandbox/v1/approvals")
                         if i["approval_id"] == w16["approval_id"]), None)
            dec = (item or {}).get("decision")
            rec.evidence["report_decision"] = dec
            if dec == "PENDING":
                raise _Waiting("AWAITING_INDEPENDENT_REVIEW: the W16 report is decided by an independent approver",
                               {"approval_id": w16["approval_id"], "run_status": "AWAITING_REVIEW"})
            if dec != "GO":
                raise _Held(f"W16 report {dec}", rec.evidence)
        rec.reason = (f"W16 {w16['status']}, verdict {w16.get('verdict')}; "
                      f"{w16['synthetic_observations']} synthetic (labelled) observation(s); recorded evidence only")
        return {**DETERMINISTIC, "inputs": "caller-recorded observations (synthetic flag preserved)",
                "origin": "recorded_observations"}

    # 19 -----------------------------------------------------------------------------------------------------------
    @_needs("w16")
    def s_optimization(self, rec: StageRecord) -> dict[str, Any]:
        self.runner._s13_optimization(self.spec, self.st, rec)
        metrics = (self.st.get("w16") or {}).get("metrics") or []
        advisory: list[dict[str, Any]] = []
        if metrics:
            out, aprov = self._advisory(rec, "optimization", {"objective": f"improve: {self.req['topic']}",
                                                              "metrics": metrics, "max_items": 4}, "optimization")
            rec.evidence["advisory_proposals"] = {"count": len(out.get("proposals") or []), "applied": False,
                                                  "requires_human_decision": True}
            advisory.append(aprov)
        return {**DETERMINISTIC, "applied": False, "advisory_tasks": advisory}

    # invariants -----------------------------------------------------------------------------------------------------
    def invariants(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name, fn in (("publishing", self.runner._neg_publishing), ("spending", self.runner._neg_spend)):
            chk = fn(self.spec, self.st)
            out[name] = {"passed": chk.passed, "detail": _trim(chk.detail)}
        return out



# ---- home lane B (2026-12-21): W08/W09 presenter segment hook -------------------------------------------------------
# Self-contained: called once from stage 14 for the longform (W08, 16:9, long_form_intro) and shorts (W09, 9:16,
# short_presenter) pipelines. The presenter script IS the run's script-stage output (``_payload``): the deterministic
# claims pipeline and content policy are re-run on exactly that text and ``presenter_script_gate`` refuses an
# unvalidated, blocked, unreviewed or over-long script (chunks <= 5,000 chars). Each chunk is submitted through the
# Content Studio endpoint (durable, idempotent video job) with the MOCK provider only: a production run never selects
# a paid provider by itself (HeyGen needs consent naming the use + every activation record + a human's request).
# A problem here is recorded as evidence and never fails, holds or changes the stage verdict.
def _presenter_gate(ctx: Any, out: dict[str, Any]) -> dict[str, Any] | None:
    """The stage-14 presenter script gate on exactly the run's script (home lane B). Fills ``out`` (script_gate,
    validated_chunks, claims_source) and returns the gate (with its chunks) when READY, else None (status REFUSED)."""
    from brain_nexus.agents.central_brain.claims_b8b import run_claims_pipeline
    from brain_nexus.agents.central_brain.compliance import claim_ledger
    from brain_nexus.agents.central_brain.production_script import stated
    from brain_nexus.media.presenter_script import presenter_script_gate
    from brain_nexus.scenarios import claims_adapter

    shorts = ctx.spec.key == "shorts"
    script = stated(ctx.st.get("script"), ctx._payload())  # a presenter does not read out the added web address
    # the run's own claims report (what stage 9 shows the approver) counts only if it covers every material
    # sentence of exactly this script; otherwise the deterministic pipeline is re-run on the script itself
    run_rep = next((r for r in reversed([(s.get("output") or {}).get("claims_pipeline")
                                         for s in ctx._steps().values()]) if r), None)
    material = [c.statement for c in claim_ledger(script) if c.status != "NO_MATERIAL_CLAIM"]
    texts = {c.get("text") for c in (run_rep or {}).get("claims", [])}
    covered = bool(run_rep) and all(m in texts for m in material)
    if covered:
        rep, out["claims_source"] = run_rep, "run_report"
    else:
        ev = [{"item_id": k["item_id"], "text": k["text"], "source_ref": k.get("source_ref", ""),
               "origin": "human", "approval": "APPROVED", "store": k.get("store", "memory_items")} for k in ctx._kn_full()]
        rep = run_claims_pipeline(SimpleNamespace(binding=None, handle=None, step=None),
                                  {"text": " ".join(script.split())[:20_000] or "(empty)", "evidence": ev},
                                  role_id="A16", capability_id="C038").model_dump(mode="json")
        out["claims_source"] = "presenter_recheck" + ("" if run_rep is None else " (run report incomplete)")
    if rep.get("decision_effect") == "BLOCK":
        rep = {**rep, "claims": [*rep.get("claims", []), {"verdict": "PROHIBITED"}]}
    comp_path = ctx.st["dir"] / "artifacts" / "compliance.json"
    review = (json.loads(comp_path.read_text(encoding="utf-8")).get("review") or {}) if comp_path.is_file() else {}
    from brain_nexus.agents.central_brain.production_b9c_presenter import max_clip_s, max_segments

    gate = presenter_script_gate(script, claims_report=rep, validated_text=" ".join(script.split())[:20_000],
                                 policy_findings=claims_adapter.policy_findings(
                                     script, financial=is_financial(ctx.st.get("full"))),
                                 review_decision=review.get("decision"),
                                 max_clips=max_segments("W09" if shorts else "W08"), max_clip_s=max_clip_s())
    out["script_gate"] = {k: gate[k] for k in ("decision", "reasons", "script_sha256", "chars",
                                               "chunk_limit_chars", "claim_verdicts", "claims_pending_human",
                                               "claims_report_sha256", "source", "blocking_claims")}
    if gate["decision"] != "READY":
        out["status"] = "REFUSED"
        return None
    # home integration: the validated chunks themselves (bounded: <= 3 x chunk limit; stored as <= 1,500-char parts
    # because run evidence trims strings over 2,000 chars) so a human-run real HeyGen
    # job can be built from exactly what the gate approved (GET /production/runs/{id}/presenter-script).
    out["validated_chunks"] = [{"index": i, "parts": [c[j:j + 1500] for j in range(0, len(c), 1500)], "chars": len(c),
                                "sha256": hashlib.sha256(c.encode("utf-8")).hexdigest()}
                               for i, c in enumerate(gate["chunks"])]
    return gate


def presenter_segment_b(ctx: Any, evidence: dict[str, Any]) -> None:
    """Home lane B hook (kept for direct callers): gate, then one MOCK clip per validated chunk through the Content
    Studio endpoint. A problem here is recorded as evidence and never fails the stage. Production runs use
    ``presenter_pipeline_b`` (Mission 38), which adds consent, reservation, polling, recovery, timeline, QC."""
    from brain_nexus.agents.central_brain.production_b9c_presenter import _legacy_clip

    shorts = ctx.spec.key == "shorts"
    out: dict[str, Any] = {"workflow_id": "W09" if shorts else "W08", "provider_id": "mock", "publish": "BLOCKED",
                           "synthetic": True, "used_in_render": False, "clips": []}
    evidence["presenter_segment"] = out
    try:
        gate = _presenter_gate(ctx, out)
        if gate is None:
            return
        for i, chunk in enumerate(gate["chunks"]):
            body = {"brand_id": ctx.runner.brand_id, "provider_id": "mock", "submit": True,
                    "workflow_id": out["workflow_id"], "run_id": f"prod-{ctx.runner.run_tag}",
                    "video": {"task_id": f"prod-{ctx.runner.run_tag}-presenter-{i}", "script": chunk,
                              "avatar_id": "mock-avatar", "voice_id": "mock-voice",
                              "aspect_ratio": "9:16" if shorts else "16:9",
                              "use": "short_presenter" if shorts else "long_form_intro"}}
            code, r = ctx.api.post("/sandbox/v1/creative/video/presenter", ctx.who, body)
            clip = _legacy_clip(i, len(chunk), code, r)
            out["clips"].append(clip)
            if clip["status"] == "COMPLETED" and clip["asset_sha256"]:
                ctx.st.setdefault("_media", []).append({"asset_sha256": clip["asset_sha256"], "mime_type": "video/mp4",
                                                        "role": "presenter_segment", "synthetic": True,
                                                        "publish": "BLOCKED"})
        done = [c for c in out["clips"] if c["status"] == "COMPLETED" and c["qa_pass"]]
        out["status"] = "COMPLETED" if out["clips"] and len(done) == len(out["clips"]) else "INCOMPLETE"
        out["note"] = ("synthetic placeholder clip(s) (no avatar, no AI video) rendered from the validated script; "
                       "composited manually in the sandbox; the run's human approval still decides")
    except Exception as e:  # noqa: BLE001 - evidence only
        out["status"], out["reason"] = "ERROR", f"{type(e).__name__}"[:120]


def _studio_layers(req: dict[str, Any]) -> dict[str, Any]:
    """The channel and the workflow's own choices for ``provider_pipeline.resolve``."""
    s = req.get("studio") or {}
    return {"account_id": s.get("account_id"),
            "steps": PipelineOverride.model_validate(s["preferences"]) if s.get("preferences") else None}


def studio_choice(svc: Any, p: Any, run_id: str, req: dict[str, Any]) -> dict[str, Any] | None:
    """Presenter and voice of the run, chosen once and stored with it (``media.studio_choice``). ``None``: the format has
    neither, or the choice could not be made; that never stops a simulated run, and a real order checks it again."""
    from sqlalchemy.exc import SQLAlchemyError

    from brain_nexus.core.audit import AuditUnavailable
    from brain_nexus.core.clients import ClientError
    from brain_nexus.media.studio_choice import Ask, Studio

    s, key = req.get("studio") or {}, str(req["pipeline"])
    ask = Ask(content_format=key, category=s.get("category"), language=req.get("narration_language") or req.get("language")
              or "en", audience=s.get("audience"), account_id=s.get("account_id"), automation_id=req.get("automation_id"),
              presenter=s.get("presenter"), simulated=req.get("ai_mode") != "real", test=True if req.get("test") else None)
    if not ask.form()[2]:
        return None
    try:
        return Studio(svc.db, svc.settings).for_run(p, brand_id=str(req["brand_id"]), execution_id=run_id, ask=ask,
                                                    steps=_studio_layers(req)["steps"], selection_id=s.get("selection_id"))
    except (ClientError, SQLAlchemyError, AuditUnavailable, ValueError) as e:
        log.warning("no presenter and voice stored for run %s: %s", run_id, getattr(e, "code", type(e).__name__))
        return None


def _presenter_identity(ctx: Any) -> tuple[str, str, str]:
    """(provider, avatar, voice). A ``real`` run asks for HeyGen with an owner-consented avatar (deterministic: the
    first consent covering this brand and use); every gate still applies. Otherwise the mock."""
    from brain_nexus.media import video_tasks
    from brain_nexus.media.render import presenter_video as pv

    if getattr(ctx.ai, "requested_mode", "mock") != "real":
        return "mock", video_tasks.MOCK_AVATAR, video_tasks.MOCK_VOICE
    use = "short_presenter" if ctx.spec.key == "shorts" else "long_form_intro"
    cons = pv.consents_for(ctx.co.svc.db, ctx.p.scope.tenant_id, ctx.runner.brand_id, "heygen")
    who = studio_choice(ctx.co.svc, ctx.p, ctx.runner.out_dir.name, ctx.req)
    if who is not None and who["avatar_provider"] == "heygen":
        c = cons.get(who["avatar_id"])
        return "heygen", who["avatar_id"], sorted(c.voice_ids)[0] if c and c.voice_ids else "no-approved-voice"
    for aid in sorted(set(cons) & set(pv.load_consents_safe("heygen", None))):  # unasked only a presenter of the owner's registry
        c = cons[aid]
        if ctx.runner.brand_id in c.brands and use in c.allowed_uses and c.voice_ids:
            return "heygen", aid, sorted(c.voice_ids)[0]
    return "heygen", "no-consented-avatar", "no-approved-voice"


def _presenter_narration(ctx: Any) -> Any:
    """Mission 39 lane F: per-chunk narration for the ``external_audio_lipsync`` route, through the existing voiceover
    route (ElevenLabs via the sole gateway in a real run; the mock narrator otherwise). ``None`` result = hold."""
    sel = ctx.st.get("provider_pipeline") or {}
    from brain_nexus.media.presenter_script import chunk_script

    narrator = str(sel.get("narration") or "mock")
    if narrator not in ("elevenlabs", "mock"):
        return None

    def narration_for(i: int, text: str) -> dict[str, Any] | None:
        body = {"brand_id": ctx.runner.brand_id, "task_id": f"prod-{ctx.runner.run_tag}-presenter-{i}-vo",
                "segments": [{"text": s} for s in chunk_script(text, 2000)],  # a part of a long lesson is longer than one segment may be
                "workflow_id": ctx.spec.workflow_id, "provider_id": narrator, "submit": True}
        code, r = ctx.api.post("/sandbox/v1/creative/voiceover/prepare", ctx.who, body)
        if code != 200 or not isinstance(r, dict) or r.get("status") not in ("RENDERED", "RENDERED_WITH_ISSUES"):
            return None
        audio = [a for a in r.get("assets") or [] if str(a.get("mime_type", "")).startswith("audio/")
                 and a.get("duration_ms")]
        if not audio:
            return None
        return {"audio_sha256": audio[0]["asset_sha256"], "audio_duration_ms": int(audio[0]["duration_ms"]),
                "audio_provider": "elevenlabs" if narrator == "elevenlabs" else "mock"}

    return narration_for


def presenter_pipeline_b(ctx: Any, evidence: dict[str, Any]) -> None:
    """Mission 38 lane F: the automatic presenter pipeline of stage 14 (see ``production_b9c_presenter``). The state
    lives in ``ctx.st["presenter_pipeline"]`` (persisted in the run record) and is resumed on the next pass."""
    from brain_nexus.agents.central_brain import production_b9c_presenter as pp
    from brain_nexus.agents.central_brain import production_design as pd
    from brain_nexus.media import video_tasks
    from brain_nexus.media.render import presenter_video as pv

    if pd.orders_real_media(ctx):  # Mission 44: the creative engine orders the presenter clip as well
        return
    shorts = ctx.spec.key == "shorts"
    wf = "W09" if shorts else "W08"
    provider, avatar, voice = _presenter_identity(ctx)
    out: dict[str, Any] = {"workflow_id": wf, "provider_id": provider, "publish": "BLOCKED",
                           "synthetic": provider == "mock", "used_in_render": False, "clips": []}
    evidence["presenter_segment"] = out
    state = ctx.st.get("presenter_pipeline")
    if not state or (state.get("provider_id"), state.get("avatar_id"), state.get("voice_id")) != (provider, avatar,
                                                                                                 voice):
        state = pp.new_state(workflow_id=wf, provider_id=provider, avatar_id=avatar, voice_id=voice)
    ctx.st["presenter_pipeline"] = state
    try:
        gate = _presenter_gate(ctx, out) or {"decision": "REFUSED", "reasons": out["script_gate"]["reasons"],
                                             "blocking_claims": out["script_gate"].get("blocking_claims")}
    except Exception as e:  # noqa: BLE001 - a gate defect holds the presenter, never passes it
        gate = {"decision": "REFUSED", "reasons": [f"GATE_ERROR {type(e).__name__}"]}
        out["status"] = "ERROR"
    probe: dict[str, Any] = {}

    def cost_of(script: str, bound: int) -> dict[str, Any]:
        if "gw" not in probe:
            try:
                from brain_nexus.connectors.provider_gateway import ProviderGateway
                from brain_nexus.connectors.provider_setup import configure_gateway

                probe["gw"] = configure_gateway(ProviderGateway(ctx.co.svc.db, ctx.co.svc.settings))  # read-only rate
            except Exception:  # noqa: BLE001 - no rate source => unknown cost (fails closed for a real provider)
                probe["gw"] = None
        return pv.cost_bound(probe["gw"], ctx.p.scope.tenant_id, ctx.runner.brand_id, provider, bound)

    def consent_problems(items: list[dict[str, Any]]) -> list[str]:
        from brain_nexus.media import studio_minors as minors

        if minors.among(ctx.co.svc.db, (avatar,)):
            return [f"{minors.CODE}: {minors.SAY}"]
        cons = pv.consents_for(ctx.co.svc.db, ctx.p.scope.tenant_id, ctx.runner.brand_id, provider)
        return [f"segment {it['index']}: {prob[0]}" for it in items
                if (prob := video_tasks.consent_problem(it["task"], ctx.runner.brand_id, cons)) is not None]

    clips: list[dict[str, Any]] = []
    try:
        spent = int((ctx.ai.summary() or {}).get("real_spent_microcredits") or 0)
    except Exception:  # noqa: BLE001
        spent = 0
    narration_for = _presenter_narration(ctx) if (ctx.st.get("provider_pipeline") or {}).get("lip_sync") else None
    out["audio_route"] = "external_audio_lipsync" if narration_for else "presenter_tts"
    pp.run_pipeline(pp.ApiOps(ctx.api, ctx.who), state, gate=gate, tenant_id=ctx.p.scope.tenant_id,
                    brand_id=ctx.runner.brand_id, run_tag=ctx.runner.run_tag, cost_of=cost_of,
                    consent_problems=consent_problems, ceiling=ctx.req.get("max_microcredits"),
                    spent_elsewhere=spent, checkpoint=getattr(ctx, "checkpoint", None), clips_out=clips,
                    consent_revoked=(lambda: ctx.consent_revoked(avatar)) if hasattr(ctx, "consent_revoked") else None,
                    reuse_problem=getattr(ctx, "reuse_problem", None), narration_for=narration_for)
    # legacy clip view: the latest submission response per chunk this pass, else the stored segment facts
    last = {c["index"]: c for c in clips}
    for seg in state.get("segments") or []:
        i = int(seg["index"])
        c = last.get(i) or {"index": i, "chars": seg.get("chars"), "http_status": None,
                            "status": seg.get("state") or "NOT_SUBMITTED", "job_id": seg.get("job_id"),
                            "asset_sha256": seg.get("clip_sha256"), "thumbnail_sha256": seg.get("thumbnail_sha256"),
                            "captions_sha256": seg.get("captions_sha256"), "duplicate": True, "cost_estimate": None,
                            "qa": {"video": bool(seg.get("clip_sha256")), "captions": bool(seg.get("captions_sha256")),
                                   "thumbnail": bool(seg.get("thumbnail_sha256")), "publish_blocked": True,
                                   "rights_unknown": provider != "mock"}}
        c["status"] = seg.get("state") or c["status"]
        c.setdefault("qa_pass", all((c.get("qa") or {}).values()))
        out["clips"].append(c)
        if seg.get("state") == "COMPLETED" and seg.get("clip_sha256"):
            ctx.st.setdefault("_media", []).append({"asset_sha256": seg["clip_sha256"], "mime_type": "video/mp4",
                                                    "role": "presenter_segment", "synthetic": provider == "mock",
                                                    "publish": "BLOCKED"})
    if out.get("status") not in ("REFUSED", "ERROR"):
        done = [c for c in out["clips"] if c["status"] == "COMPLETED" and c["qa_pass"]]
        out["status"] = "COMPLETED" if out["clips"] and len(done) == len(out["clips"]) else "INCOMPLETE"
    tl = state.get("timeline") or {}
    if state.get("status") == "READY_FOR_APPROVAL":
        out["used_in_render"] = True
        for role, sha, mime in (("presenter_timeline", tl.get("video_sha256"), "video/mp4"),
                                ("presenter_timeline_srt", tl.get("srt_sha256"), "application/x-subrip"),
                                ("presenter_timeline_vtt", tl.get("vtt_sha256"), "text/vtt"),
                                ("presenter_timeline_manifest", tl.get("manifest_sha256"), "application/json")):
            if sha:
                ctx.st.setdefault("_media", []).append({"asset_sha256": sha, "mime_type": mime, "role": role,
                                                        "synthetic": bool(tl.get("synthetic", True)),
                                                        "publish": "BLOCKED"})
    out["note"] = ("automatic presenter pipeline (Mission 38): " + str(state.get("status")) +
                   ("; SYNTHETIC mock placeholders (no avatar, no AI video)" if provider == "mock" else ""))
    evidence["presenter_pipeline"] = pp.progress_view("-", ctx.spec.key, state)


def presenter_package_items(package: dict[str, Any], state: dict[str, Any] | None) -> None:
    """Mission 38 lane F: the presenter deliverables as REQUIRED package items (video, captions, manifest, QC); an
    incomplete presenter pipeline makes the package incomplete (visible, never hidden)."""
    if not isinstance(package, dict) or not isinstance(package.get("items"), list):
        return
    st = state or {}
    tl = st.get("timeline") or {}
    qc = st.get("qc") or {}
    ready = st.get("status") == "READY_FOR_APPROVAL"
    why = f"{st.get('status')}: {st.get('code') or ''} {st.get('reason') or ''}".strip()[:300]

    def item(key: str, present: bool, ok: bool, detail: str, refs: list[str]) -> dict[str, Any]:
        return {"key": key, "group": "presenter", "required": True, "present": bool(present),
                "ok": bool(present and ok), "detail": detail[:400], "refs": [r for r in refs if r][:12]}

    failing_qc = [k for k, v in (qc.get("checks") or {}).items() if not v.get("ok")]
    new = [item("presenter_video", bool(tl.get("video_sha256")), ready,
                f"presenter timeline {tl.get('frame')} {tl.get('duration_ms')} ms" if tl else why,
                [tl.get("video_sha256")]),
           item("presenter_captions", bool(tl.get("srt_sha256") and tl.get("vtt_sha256")), ready, "SRT + WebVTT",
                [tl.get("srt_sha256"), tl.get("vtt_sha256")]),
           item("presenter_manifest", bool(tl.get("manifest_sha256")), ready, "bn.presenter_timeline.v1 provenance",
                [tl.get("manifest_sha256")]),
           item("presenter_qc", bool(qc), ready and not failing_qc,
                f"failing {failing_qc}" if failing_qc else ("QC passed" if qc else why), [])]
    keys = {i["key"] for i in new}
    package["items"] = [i for i in package["items"] if i.get("key") not in keys] + new
    if st.get("provenance"):
        package["presenter_provenance"] = st["provenance"]
    required = [i for i in package["items"] if i.get("required")]
    package["missing"] = [i["key"] for i in required if not i["present"]]
    package["failing"] = [i["key"] for i in required if i["present"] and not i["ok"]]
    package["complete"] = not package["missing"] and not package["failing"]


# Stage method names are derived from the stage keys.
for _i, _k, _n in STAGES:
    assert hasattr(_Ctx, f"s_{_k}"), _k

__all__ = ["KIND", "STAGES", "ProductionRecoveryRequest", "ProductionRunActivity", "activity", "ProductionAdvance", "ProductionCoordinator", "ProductionError", "ProductionRunCreate",
           "ProductionRunList", "ProductionRunOut", "ProductionStageModel", "runs_dir", "stage_model"]
