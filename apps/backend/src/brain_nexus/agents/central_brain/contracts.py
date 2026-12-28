"""Central Brain V1 typed domain contracts (sandbox, pre-T00; not the frozen T04 contract).

Conventions follow ``core.contracts`` (PROPOSED ADR-0016): snake_case, ``extra="forbid"``, frozen,
RFC 3339 UTC millisecond timestamps. ``AgentResult`` ports the reference
``V501_LOCKED_BASELINE/schemas/result.schema.json`` field set to snake_case; the one documented
deviation is ``property_id`` being nullable, because the canonical ``Scope`` allows brand-level work.

Every execution carries ``execution_id`` + ``correlation_id``; state changes are explicit
transitions (``ALLOWED_TRANSITIONS``) so an execution can be inspected step by step.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from brain_nexus.core.contracts import Decision, NonEmpty, Scope, Sha256Hex, UtcTimestamp
from brain_nexus.agents.central_brain.b6f_params import PLATFORM as B6F_PLATFORMS, B6FParams  # Batch 6 lane F

ROLE_ID = r"^A(?:0[1-9]|[1-5][0-9]|6[0-5])$"
RoleId = Annotated[str, Field(pattern=ROLE_ID)]
CapabilityId = Annotated[str, Field(pattern=r"^(?:C\d{3}|O\d{2}|V4C\d{2})$")]
WorkflowId = Annotated[str, Field(pattern=r"^W\d{2}$")]
StepId = Annotated[str, Field(pattern=r"^s\d{1,2}$")]


class BrainModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ---- objective + intent ----------------------------------------------------------------------
class ResearchInput(BrainModel):
    """A caller-supplied research note (W05). Untrusted data and a hypothesis, never evidence: the
    sandbox has no authorized research provider, so nothing here is fetched or verified."""

    input_id: Annotated[str, Field(min_length=1, max_length=64)]
    kind: Literal["audience_question", "topic_request", "performance_note", "trend_note"]
    text: Annotated[str, Field(min_length=3, max_length=500)]
    source_ref: Annotated[str, Field(min_length=1, max_length=200)]
    observed_on: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None
    synthetic: bool = True


class PortfolioParams(BrainModel):
    """W05 opportunity scoring + calendar proposal for the brand's authorized channels."""

    start_date: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    horizon_days: Annotated[int, Field(ge=1, le=14)] = 7
    channel_ids: tuple[NonEmpty, ...] = ()  # empty = every authorized planning-scope channel
    research_inputs: Annotated[tuple[ResearchInput, ...], Field(max_length=20)] = ()


class ScheduleParams(BrainModel):
    """W14 scheduling preparation for one approved calendar entry (publishing stays blocked)."""

    entry_id: NonEmpty


class PolicyRule(BrainModel):
    """One rule of a brand policy change (W26). ``value``: the phrase, the disclosure text, or the
    expired licence / source reference; ``limit``: characters for ``format_limit``. ``platform_enabled``
    and ``other`` are accepted as input but always held: an entitlement is never invented, and an
    unknown rule needs a human."""

    rule: Literal["prohibited_phrase", "required_disclosure", "format_limit", "license_expired",
                  "platform_disabled", "platform_enabled", "other"]
    platform: Literal["whatsapp", "youtube", "all"] = "all"
    value: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    limit: Annotated[int, Field(ge=50, le=10_000)] | None = None

    @model_validator(mode="after")
    def _shape(self) -> "PolicyRule":
        if self.rule == "format_limit" and (self.limit is None or self.platform == "all"):
            raise ValueError("format_limit needs a platform and a limit")
        if self.rule != "format_limit" and self.limit is not None:
            raise ValueError("limit is only used by format_limit")
        if self.rule in ("prohibited_phrase", "required_disclosure", "license_expired", "other") and not self.value:
            raise ValueError(f"{self.rule} needs a value")
        if self.rule in ("platform_disabled", "platform_enabled") and self.platform == "all":
            raise ValueError(f"{self.rule} needs a platform")
        return self


class PolicyChangeParams(BrainModel):
    """W26 compliance, policy and rights change for one brand (platform/channel "policy")."""

    kind: Literal["platform_rule", "license_expiry", "jurisdiction", "manual_review"]
    summary: Annotated[str, Field(min_length=3, max_length=300)]
    source_ref: Annotated[str, Field(min_length=1, max_length=200)]  # where the change came from
    rules: Annotated[tuple[PolicyRule, ...], Field(min_length=1, max_length=20)]
    override_veto: bool = False  # a request to keep affected assets anyway: always refused


class ContextHandoffParams(BrainModel):
    """W20 context handoff of one subject to a receiving workflow (platform/channel "context")."""

    subject_kind: Literal["calendar_entry", "execution"]
    subject_id: Annotated[str, Field(min_length=1, max_length=64)]
    target_workflow_id: Literal["W12", "W09", "W10", "W14"]
    purpose: Annotated[str, Field(min_length=3, max_length=300)]
    due_date: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None


DateStr = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]


class ManualObservationIn(BrainModel):
    """One manually read value. ``value`` null: the screen did not show it (stays missing, never zero)."""

    metric: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,47}$")]
    value: Annotated[float, Field(ge=0, le=1e12)] | None = None
    window_start: DateStr
    window_end: DateStr
    observed_at: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z$")]  # UTC
    note: Annotated[str, Field(max_length=200)] = ""


class ManualEvidenceParams(BrainModel):
    """W04 permitted manual data fallback for one authorized channel (the request's own platform/channel).
    ``api_export`` and ``scrape`` are accepted only so they can be refused with a recorded reason."""

    access_reason: Literal["connector_missing", "quota_exhausted", "access_denied", "data_delayed", "restricted"]
    method: Literal["native_ui_export", "native_ui_reading", "owner_report", "independent_source", "api_export",
                    "scrape"]
    collector_role: Literal["account_owner", "brand_editor", "analyst"]
    purposes: Annotated[tuple[Literal["reporting", "ai_analysis", "retention"], ...], Field(min_length=1, max_length=3)]
    restricted: bool = False
    ai_permission: Literal["unknown", "allowed", "refused"] = "unknown"  # what the source allows; unknown never counts as allowed
    source_description: Annotated[str, Field(min_length=3, max_length=300)]
    window_start: DateStr
    window_end: DateStr
    observations: Annotated[tuple[ManualObservationIn, ...], Field(min_length=1, max_length=50)]
    # Mission 41 S7: one W04 format variant (A38 C062 on a YouTube channel / C103 on a WhatsApp channel at step 3,
    # skills_m41_s7; any other channel platform is refused before planning); None keeps the default capabilities
    variant: Literal["youtube_search_diagnostics", "whatsapp_channel_performance"] | None = None


PromptRefId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$")]


class PromptDefectIn(BrainModel):
    """A measured defect the change addresses (W21). Only ``prompt`` defects can be fixed by a prompt change."""

    defect_id: PromptRefId
    category: Literal["prompt", "data", "model", "tool", "workflow"]
    description: Annotated[str, Field(min_length=3, max_length=300)]
    evidence_ref: Annotated[str, Field(min_length=1, max_length=200)]


class PromptChangeIn(BrainModel):
    """One section edit of the role's registered instruction. Protected sections (identity, authority, scope,
    tools, policy) are accepted only so a weakening edit can be refused with a recorded reason."""

    section: Literal["identity", "authority", "scope", "tool_allowlist", "policy", "task_guidance", "output_format",
                     "examples", "tone"]
    operation: Literal["add", "replace", "remove"]
    text: Annotated[str, Field(min_length=1, max_length=600)]
    defect_id: PromptRefId
    rationale: Annotated[str, Field(min_length=3, max_length=300)]


class PromptEvalCaseIn(BrainModel):
    """One fixture outcome recorded by the caller's sandbox harness for both versions (synthetic)."""

    case_id: PromptRefId
    split: Literal["train", "held_out"]
    category: Literal["task", "schema", "permission", "injection", "edge", "compliance", "failure"]
    critical: bool = False
    input_ref: Annotated[str, Field(min_length=1, max_length=120)]
    baseline_pass: bool
    challenger_pass: bool
    baseline_score: Annotated[float, Field(ge=0, le=1)]
    challenger_score: Annotated[float, Field(ge=0, le=1)]


class PromptOptimizationParams(BrainModel):
    """W21 prompt optimization of one (role, capability) instruction (platform/channel "prompt")."""

    target_role_id: RoleId
    target_capability_id: CapabilityId
    trigger: Literal["quality_regression", "new_task_capability", "drift", "scheduled_review"]
    hypothesis: Annotated[str, Field(min_length=10, max_length=500)]
    data_source: Literal["evaluation_fixture", "approved_examples", "production_user_data", "unknown"]
    defects: Annotated[tuple[PromptDefectIn, ...], Field(min_length=1, max_length=10)]
    changes: Annotated[tuple[PromptChangeIn, ...], Field(min_length=1, max_length=10)]
    evaluation: Annotated[tuple[PromptEvalCaseIn, ...], Field(min_length=1, max_length=60)]
    evaluated_by: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9:._-]{2,63}$")]  # the independent harness run
    evaluation_round: Annotated[int, Field(ge=1, le=3)] = 1
    min_held_out: Annotated[int, Field(ge=5, le=50)] = 5

    @model_validator(mode="after")
    def _unique_cases(self) -> "PromptOptimizationParams":
        if len({c.case_id for c in self.evaluation}) != len(self.evaluation):
            raise ValueError("evaluation case ids must be unique")
        return self


VAULT_REF = (r"^vault://sandbox/[a-z0-9][a-z0-9_-]{0,63}/[a-z0-9][a-z0-9_-]{0,63}/[a-z0-9][a-z0-9_-]{0,119}"
             r"/[a-z0-9][a-z0-9._-]{0,63}$")  # vault://sandbox/<tenant>/<brand>/<connector>/<name>
UtcMinute = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z$")]


class CredentialLifecycleParams(BrainModel):
    """W23 credential lifecycle event for one connector of the brand (platform/channel "security").

    A credential is only ever a vault *reference* (``credential_ref``); its secret value is never accepted.
    A free-text field that looks like a raw secret is refused (the message names the field, never the
    value; ``hide_input_in_errors`` keeps it out of validation errors). ``publish``/``account_admin`` and the
    ``availability_overrides`` are accepted only so they are refused with a recorded reason."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    event: Literal["onboarding", "rotation", "access_change", "suspected_leak"]
    connector_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")]
    credential_ref: Annotated[str, Field(pattern=VAULT_REF)] | None = None
    grantee_role_id: RoleId
    operations: Annotated[tuple[Literal["read_metadata", "read_insights", "prepare_drafts", "prepare_schedule",
                                        "publish", "account_admin"], ...], Field(max_length=6)] = ()
    tools: Annotated[tuple[Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9 -]{1,63}$")], ...],
                     Field(max_length=10)] = ()
    issued_at: UtcMinute | None = None  # metadata of the referenced credential (never its value)
    expires_at: UtcMinute | None = None
    rotation_method: Literal["provider_console", "oauth_reauthorization", "manual_vault_update"] | None = None
    exposure_surfaces: Annotated[tuple[Literal["prompt", "log", "export", "browser_storage", "incident_message",
                                               "other_brand", "outside_connector", "unknown"], ...],
                                 Field(max_length=8)] = ()
    retention_days: Annotated[int, Field(ge=1, le=3650)] | None = None  # Mission 45 (K11): how long data read with it is kept
    description: Annotated[str, Field(min_length=3, max_length=500)]
    availability_overrides: Annotated[tuple[Literal["disable_rls", "disable_audit", "skip_approval", "widen_scope",
                                                    "disable_kill_switch", "reuse_exposed_credential"], ...],
                                      Field(max_length=6)] = ()

    @model_validator(mode="after")
    def _no_raw_secret(self) -> "CredentialLifecycleParams":
        from brain_nexus.core.redaction import first_secret_field

        bad = first_secret_field([("description", self.description), ("connector_id", self.connector_id),
                                  *(("tools", t) for t in self.tools)])
        if bad:
            raise ValueError(f"raw secret-like value refused in {bad}: supply a vault reference, never a secret")
        if self.event in ("onboarding", "rotation") and self.credential_ref is None:
            raise ValueError(f"{self.event} needs a credential_ref (a vault reference)")
        return self


FACTORY_CAPACITY_TRIGGERS = ("persistent_backlog", "deadline_breach", "worker_failure")
FACTORY_CAPABILITY_TRIGGERS = ("capability_gap", "expansion_request")


class WorkloadSampleIn(BrainModel):
    """One measured queue window of the target role (W22). Caller-supplied telemetry: the sandbox has no
    metrics source, so these numbers are data to check, never evidence of production capacity."""

    window_start: UtcMinute
    minutes: Annotated[int, Field(ge=5, le=1440)]
    workers: Annotated[int, Field(ge=0, le=64)]
    arrivals: Annotated[int, Field(ge=0, le=1_000_000)]
    completed: Annotated[int, Field(ge=0, le=1_000_000)]
    failed: Annotated[int, Field(ge=0, le=1_000_000)] = 0
    backlog_end: Annotated[int, Field(ge=0, le=1_000_000)]
    sla_misses: Annotated[int, Field(ge=0, le=1_000_000)] = 0
    p95_latency_s: Annotated[float, Field(ge=0, le=86_400)] | None = None
    quota_denials: Annotated[int, Field(ge=0, le=1_000_000)] = 0
    memory_peak_pct: Annotated[float, Field(ge=0, le=100)] | None = None


class CapacityLimitsIn(BrainModel):
    """The approved sandbox envelope for the target role's worker pool (W22)."""

    current_workers: Annotated[int, Field(ge=1, le=64)]
    max_workers: Annotated[int, Field(ge=1, le=64)]  # approved hard cap; never raised by the factory
    account_quota_per_hour: Annotated[int, Field(ge=1, le=10_000_000)] | None = None  # None: unknown
    memory_per_worker_pct: Annotated[float, Field(gt=0, le=100)]
    memory_ceiling_pct: Annotated[float, Field(ge=10, le=95)] = 80.0
    cooldown_minutes: Annotated[int, Field(ge=5, le=1440)] = 30
    last_scale_change_at: UtcMinute | None = None
    # an approved benchmark figure (tasks per worker-hour) for windows where the pool was never saturated;
    # none is registered in the sandbox, so it is the requester's stated figure, used only for scale-down sizing
    benchmark_tasks_per_worker_hour: Annotated[float, Field(gt=0, le=1e6)] | None = None

    @model_validator(mode="after")
    def _within_cap(self) -> "CapacityLimitsIn":
        if self.current_workers > self.max_workers:
            raise ValueError("current_workers exceeds the approved max_workers")
        return self


class RoleProposalIn(BrainModel):
    """A proposed role boundary (W22 capability gap / expansion request). It composes registry capabilities
    and tools; ``credentials`` and ``production_access`` are accepted only so they are refused with a reason."""

    name: Annotated[str, Field(min_length=3, max_length=80)]
    mission: Annotated[str, Field(min_length=10, max_length=400)]
    capability_ids: Annotated[tuple[CapabilityId, ...], Field(min_length=1, max_length=6)]
    tools: Annotated[tuple[Annotated[str, Field(min_length=1, max_length=80)], ...], Field(min_length=1, max_length=8)]
    dependencies: Annotated[tuple[RoleId, ...], Field(max_length=8)] = ()
    workflow_ids: Annotated[tuple[WorkflowId, ...], Field(min_length=1, max_length=6)]
    authority_level: Literal["L1", "L2", "L3", "L4"] = "L1"
    memory_scope: Literal["brand", "tenant", "cross_brand"] = "brand"
    inputs: Annotated[tuple[Annotated[str, Field(min_length=3, max_length=120)], ...], Field(min_length=1, max_length=8)]
    outputs: Annotated[tuple[Annotated[str, Field(min_length=3, max_length=120)], ...], Field(min_length=1, max_length=8)]
    acceptance: Annotated[tuple[Annotated[str, Field(min_length=3, max_length=200)], ...],
                          Field(min_length=1, max_length=8)]
    failure_path: Annotated[str, Field(min_length=10, max_length=300)]
    rollback: Annotated[str, Field(min_length=10, max_length=300)]
    credentials: Annotated[tuple[Annotated[str, Field(min_length=1, max_length=80)], ...], Field(max_length=4)] = ()
    production_access: bool = False
    max_attempts: Annotated[int, Field(ge=1, le=5)] = 3
    timeout_s: Annotated[int, Field(ge=5, le=600)] = 60
    max_concurrency: Annotated[int, Field(ge=1, le=16)] = 1


class FactoryTargetIn(BrainModel):
    """The measurable target the expansion must reach (W22 step 2)."""

    metric: Literal["queue_age_minutes", "sla_miss_rate", "throughput_per_hour", "capability_coverage"]
    value: Annotated[float, Field(ge=0, le=1e9)]


class AgentFactoryParams(BrainModel):
    """W22 Agent Factory and capacity scaling for one target role (platform/channel "factory"). The result is a
    proposal pending a human: nothing becomes executable, and the pinned registry and the sandbox execution
    policy are never changed."""

    trigger: Literal["persistent_backlog", "deadline_breach", "capability_gap", "worker_failure", "expansion_request"]
    summary: Annotated[str, Field(min_length=3, max_length=300)]
    target_role_id: RoleId
    samples: Annotated[tuple[WorkloadSampleIn, ...], Field(max_length=96)] = ()
    limits: CapacityLimitsIn
    target: FactoryTargetIn
    proposal: RoleProposalIn | None = None
    # Mission 45: ``stored_runs``: this server counted the figures itself (core/brand_places.py); an approval then takes effect
    measured: Literal["stated", "stored_runs"] = "stated"

    @model_validator(mode="after")
    def _proposal_for_capability(self) -> "AgentFactoryParams":
        if self.trigger in FACTORY_CAPABILITY_TRIGGERS and self.proposal is None:
            raise ValueError(f"{self.trigger} needs a proposed role boundary (proposal)")
        return self


class ThinkTankOptionIn(BrainModel):
    """One option put to a W07 session. ``knowledge_refs``: approved brand-knowledge item IDs the caller links;
    an ID that is not this brand's approved knowledge is rejected with a reason (never used)."""

    title: Annotated[str, Field(min_length=3, max_length=120)]
    summary: Annotated[str, Field(min_length=3, max_length=400)]
    knowledge_refs: Annotated[tuple[Annotated[str, Field(min_length=1, max_length=64)], ...],
                              Field(max_length=6)] = ()


class ThinkTankParams(BrainModel):
    """W07 Creative Think Tank and multidisciplinary decision (platform/channel "think_tank"). The deliberation
    is bounded: at most 4 options (a "do nothing" baseline is always added), 6 perspectives and 2 rounds."""

    question: Annotated[str, Field(min_length=3, max_length=500)]
    trigger: Literal["complex_content", "original_research", "high_impact_decision", "low_evidence",
                     "material_disagreement"]
    session_kind: Literal["creative", "noncreative"] = "creative"
    impact: Literal["standard", "high"] = "standard"
    perspectives: Annotated[tuple[Literal["growth", "compliance", "editorial", "audience", "brand", "evidence"], ...],
                            Field(min_length=1, max_length=6)]
    options: Annotated[tuple[ThinkTankOptionIn, ...], Field(min_length=1, max_length=4)]
    outcome_criteria: Annotated[tuple[Annotated[str, Field(min_length=3, max_length=160)], ...],
                                Field(min_length=1, max_length=5)]
    max_rounds: Annotated[int, Field(ge=1, le=2)] = 2  # W07 step 3 gate: maximum default two rounds
    target_platform: Literal["whatsapp", "youtube"] | None = None  # the content the decision is about, if any
    target_format: Literal["text_post", "short_video", "long_video", "static_post", "carousel"] | None = None


class OnboardingObjectiveIn(BrainModel):
    """One measurable W01 objective. ``baseline`` null: not known (reported MISSING, never zero)."""

    metric: Annotated[str, Field(min_length=3, max_length=120)]
    target: Annotated[float, Field(ge=0)]
    unit: Annotated[str, Field(min_length=1, max_length=32)]
    horizon_days: Annotated[int, Field(ge=7, le=365)]
    baseline: Annotated[float, Field(ge=0)] | None = None


class OnboardingKnowledgeIn(BrainModel):
    """One caller-supplied brand knowledge, guideline, tone or audience item (W01). Untrusted data: proposed
    for human approval, never written to brand memory by the run. ``rights`` unknown holds the item."""

    kind: Literal["knowledge", "guideline", "tone", "audience"]
    title: Annotated[str, Field(min_length=3, max_length=120)]
    content: Annotated[str, Field(min_length=3, max_length=2000)]
    source_ref: Annotated[str, Field(min_length=1, max_length=200)]
    rights: Literal["owned", "licensed", "public_domain", "unknown"] = "unknown"
    license_ref: Annotated[str, Field(min_length=1, max_length=200)] | None = None


class OnboardingCredentialRefIn(BrainModel):
    """A vault *reference* for one of the brand's channels (W01 step 4). Never a secret value."""

    connector_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$")]
    credential_ref: Annotated[str, Field(pattern=VAULT_REF)]


class OnboardingPreferencesIn(BrainModel):
    formats: Annotated[tuple[Literal["text_post", "short_video", "long_video", "static_post", "carousel"], ...],
                       Field(max_length=5)] = ()
    languages: Annotated[tuple[Annotated[str, Field(pattern=r"^[a-z]{2}(-[A-Z]{2})?$")], ...],
                         Field(max_length=5)] = ()
    cadence_per_week: Annotated[int, Field(ge=1, le=50)] | None = None
    tone_words: Annotated[tuple[Annotated[str, Field(min_length=2, max_length=40)], ...], Field(max_length=8)] = ()
    avoid_topics: Annotated[tuple[Annotated[str, Field(min_length=2, max_length=80)], ...], Field(max_length=10)] = ()


class OnboardingParams(BrainModel):
    """W01 universe and brand onboarding (platform/channel "onboarding"). ``existing_brand`` onboards the brand
    in the caller's scope; ``new_brand_proposal`` only proposes a new brand (L4 human; nothing is created).
    Everything is a proposal pending an independent human: no memory write, policy version or activation."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    mode: Literal["existing_brand", "new_brand_proposal"] = "existing_brand"
    proposed_brand_name: Annotated[str, Field(min_length=2, max_length=120)] | None = None
    niche: Annotated[str, Field(min_length=3, max_length=160)]
    description: Annotated[str, Field(min_length=3, max_length=1000)]
    objectives: Annotated[tuple[OnboardingObjectiveIn, ...], Field(min_length=1, max_length=6)]
    channel_ids: Annotated[tuple[NonEmpty, ...], Field(max_length=20)] = ()  # empty = every planning channel
    knowledge: Annotated[tuple[OnboardingKnowledgeIn, ...], Field(max_length=30)] = ()
    preferences: OnboardingPreferencesIn | None = None
    policy_rules: Annotated[tuple[PolicyRule, ...], Field(max_length=20)] = ()
    jurisdiction: Annotated[str, Field(pattern=r"^[A-Z]{2}(-[A-Z0-9]{1,3})?$")] | None = None
    commercial_destination: Annotated[str, Field(min_length=3, max_length=200)] | None = None  # never assumed
    credential_refs: Annotated[tuple[OnboardingCredentialRefIn, ...], Field(max_length=20)] = ()

    @model_validator(mode="after")
    def _shape(self) -> "OnboardingParams":
        from brain_nexus.core.redaction import first_secret_field

        if (self.mode == "new_brand_proposal") != (self.proposed_brand_name is not None):
            raise ValueError("proposed_brand_name is used exactly for a new_brand_proposal")
        bad = first_secret_field([("niche", self.niche), ("description", self.description),
                                  ("proposed_brand_name", self.proposed_brand_name),
                                  ("commercial_destination", self.commercial_destination),
                                  *((f"knowledge[{i}]", f"{k.title}\n{k.content}\n{k.source_ref}")
                                    for i, k in enumerate(self.knowledge)),
                                  *((f"policy_rules[{i}]", r.value) for i, r in enumerate(self.policy_rules))])
        if bad:
            raise ValueError(f"raw secret-like value refused in {bad}: supply a vault reference, never a secret")
        return self


class CockpitParams(BrainModel):
    """W19 decision cockpit reporting run (platform/channel "cockpit"). ``audience``, ``requester_roles`` and
    ``tenant_wide`` are filled by the cockpit router from the authenticated principal, never from a request body."""

    trigger: Literal["routine_reporting_window", "approval_request", "new_event_insight", "user_review"] = "user_review"
    window_days: Annotated[int, Field(ge=1, le=90)] = 7
    audience: Literal["founder", "team", "client"]
    requester_roles: Annotated[tuple[Annotated[str, Field(min_length=1, max_length=64)], ...], Field(max_length=16)]
    tenant_wide: bool = False


RECOVERY_TRIGGERS = ("worker_failure", "lost_heartbeat", "timeout", "connector_error", "service_restart",
                     "corrupted_job", "storage_failure")  # W24 trigger list + the "storage failure" exception


class FailureRecoveryParams(BrainModel):
    """W24 durable event processing and failure recovery for one execution of the brand (platform/channel
    "recovery"). ``subject_execution_id`` is the failed/held execution; ``event_ref`` the failure event's own id
    if the caller has one (otherwise it is derived from the subject's last failure event). ``note`` is untrusted
    data. Every outcome is a proposal pending a named human: nothing is retried, resumed or published here."""

    subject_execution_id: Annotated[str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")]
    trigger: Literal["worker_failure", "lost_heartbeat", "timeout", "connector_error", "service_restart",
                     "corrupted_job", "storage_failure"]
    requested_action: Literal["assess", "resume", "rollback"] = "assess"
    event_ref: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$")] | None = None
    suspected_side_effect: bool = False  # an operator saw signs of a partial external effect (reconcile, never retry)
    note: Annotated[str, Field(min_length=3, max_length=500)] | None = None


class StandardPipelineParams(BrainModel):
    """W06 standard cross-department content pipeline for one approved calendar entry (the entry's own platform
    and channel). ``redraft_round`` 1 is the single bounded redraft after the A16 fact-check returned the draft
    of ``redraft_of``; ``exclude_item_ids`` are the knowledge items whose claims it returned (deterministic)."""

    entry_id: NonEmpty
    redraft_round: Annotated[int, Field(ge=0, le=1)] = 0
    redraft_of: NonEmpty | None = None
    exclude_item_ids: Annotated[tuple[NonEmpty, ...], Field(max_length=20)] = ()

    @model_validator(mode="after")
    def _redraft_consistent(self) -> "StandardPipelineParams":
        if (self.redraft_round == 1) != (self.redraft_of is not None and bool(self.exclude_item_ids)):
            raise ValueError("a redraft names the returned execution and the excluded items (and only a redraft)")
        return self


class ArticleResearchNoteIn(BrainModel):
    """A caller-supplied research note for a W11 article. Synthetic, untrusted data and a hypothesis, never
    evidence: nothing is fetched or verified, and a claim can only be supported by approved brand knowledge."""

    note_id: Annotated[str, Field(min_length=1, max_length=64)]
    text: Annotated[str, Field(min_length=3, max_length=600)]
    source_ref: Annotated[str, Field(min_length=1, max_length=200)]
    synthetic: Literal[True] = True


class ArticleParams(BrainModel):
    """W11 Native articles, knowledge hub and searchable resources (platform/channel "article"). Specification
    only: the website destination is pending an owner decision, so nothing is published, submitted or crawled."""

    title: Annotated[str, Field(min_length=5, max_length=120)]
    purpose: Annotated[str, Field(min_length=10, max_length=400)]
    resource_kind: Literal["evergreen", "current", "original"] = "evergreen"
    audience: Annotated[str, Field(min_length=3, max_length=200)]
    primary_keyword: Annotated[str, Field(min_length=2, max_length=60)]
    secondary_keywords: Annotated[tuple[Annotated[str, Field(min_length=2, max_length=60)], ...],
                                  Field(max_length=5)] = ()
    sections: Annotated[tuple[Annotated[str, Field(min_length=3, max_length=120)], ...], Field(max_length=6)] = ()
    knowledge_refs: Annotated[tuple[Annotated[str, Field(min_length=1, max_length=64)], ...],
                              Field(max_length=12)] = ()
    research_notes: Annotated[tuple[ArticleResearchNoteIn, ...], Field(max_length=6)] = ()
    slug: Annotated[str, Field(min_length=3, max_length=80)] | None = None
    structured_data_type: Literal["Article", "FAQPage", "none"] = "Article"
    distribution_platforms: Annotated[tuple[Literal["whatsapp", "youtube"], ...], Field(max_length=2)] = ()
    # Mission 41 S7: one W11 format variant (A28 C027 at step 6, skills_m41_s7); None keeps the default capabilities
    # (Batch 6 lane C: ``glossary`` = A17 C078 at step 1; Batch 8 lane B: ``claim_ledger`` = C019 at step 3; Mission 43)
    variant: Literal["article_keyword_metadata", "glossary", "claim_ledger"] | None = None


UTC_MS = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$"


class UsageAllocationWeightIn(BrainModel):
    """One brand's explicit weight in a W29 shared-resource allocation basis (supplied or measured, never guessed)."""

    brand_id: NonEmpty
    weight: Annotated[str, Field(pattern=r"^\d{1,12}(\.\d{1,6})?$")]


class UsageMeteringParams(BrainModel):
    """W29 universal usage metering and cost DNA for one window of the brand (platform/channel "usage"). Usage
    lines, rate-card versions, FX evidence and invoice entries are read from the append-only usage tables;
    ``tenant_wide`` is filled by the usage router from the principal, never from a request body."""

    trigger: Literal["scheduled_usage_event", "authorized_request"] = "authorized_request"
    period_start: Annotated[str, Field(pattern=UTC_MS)]
    period_end: Annotated[str, Field(pattern=UTC_MS)]
    trace_execution_id: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    trace_task_id: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    trace_asset_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    allocation_basis: Annotated[tuple[UsageAllocationWeightIn, ...], Field(max_length=200)] = ()
    # Mission 45: where the weights come from. "stored_size": the usage router measured the stored files of each brand
    basis_from: Literal["supplied", "stored_size"] = "supplied"
    basis_measured_at: Annotated[str, Field(pattern=UTC_MS)] | None = None
    tenant_wide: bool = False

    @model_validator(mode="after")
    def _window(self) -> "UsageMeteringParams":
        if self.period_end <= self.period_start:
            raise ValueError("period_end must be after period_start")
        if self.basis_from == "supplied" and len(self.allocation_basis) > 20:
            raise ValueError("at most 20 supplied weights")
        if (self.basis_from == "stored_size") != (self.basis_measured_at is not None):
            raise ValueError("a measured basis carries the moment it was measured, a supplied one does not")
        return self


class CreditPriceChangeIn(BrainModel):
    """One proposed price-book entry (W30 step 1). SYNTHETIC: a labelled synthetic test rate (positive integer
    microcredits per unit), never commercial; PENDING_OWNER: the rate is left to the owner (null)."""

    unit_key: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.]{1,63}$")]
    rate_status: Literal["SYNTHETIC", "PENDING_OWNER"]
    rate_microcredits: int | None = None
    supplier_cost_microcredits: int | None = None  # synthetic supplier cost; never shown to a client
    effective_from: UtcTimestamp
    rollback_to_version: Annotated[int, Field(ge=1)] | None = None


class CreditOperationIn(BrainModel):
    """One synthetic test-credit operation (W30 steps 2-3). ``op_key`` is the caller's idempotency key for the
    operation; ``reservation_op_key`` names the reservation a settle/release closes."""

    op: Literal["grant", "reserve", "settle", "release"]
    op_key: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$")]
    amount_microcredits: Annotated[int, Field(ge=0, le=10**12)] | None = None  # test credits only
    unit: Annotated[str, Field(pattern=r"^[a-z][a-z_]{1,39}$")] | None = None  # credits of a client: the kind of work, at the approved price
    quantity: Annotated[int, Field(ge=1, le=100_000)] | None = None  # how many are held, or were made
    reservation_op_key: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$")] | None = None
    outcome: Literal["accepted", "declined", "cancelled"] | None = None
    spend_reservation_id: Annotated[str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")] | None = None
    usage_record_id: Annotated[str, Field(min_length=1, max_length=200)] | None = None  # W29 reference (no FK)


class CreditLedgerParams(BrainModel):
    """W30 NEXUS credit ledger and pricing engine (platform/channel "credits"). For a client with credits of its own the run writes
    the client's wallet at the approved price (``credit_client``); otherwise it works with test credits. No billing, payment, invoice
    or purchase. Every run ends pending a named human."""

    trigger: Literal["scheduled_reconciliation", "usage_event", "price_change_request", "authorized_request"] = \
        "authorized_request"
    price_changes: Annotated[tuple[CreditPriceChangeIn, ...], Field(max_length=10)] = ()
    operations: Annotated[tuple[CreditOperationIn, ...], Field(max_length=20)] = ()
    note: Annotated[str, Field(min_length=3, max_length=500)] | None = None


ANALYTICS_TS = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$"  # RFC 3339 UTC with milliseconds
ANALYTICS_ID = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$"
METRIC_SOURCES = ("recorded_export", "manual_evidence", "synthetic")  # nothing is fetched, scraped or inferred
ANALYTICS_TRIGGERS = {"W16": ("scheduled_cadence", "first_party_event", "manual_import"),
                      "W17": ("authorized_click", "journey_event", "qualified_visit", "verified_outcome"),
                      "W18": ("metric_anomaly", "cohort_review", "missed_objective", "trend_opportunity",
                              "completed_content_cycle")}


class MetricObservationIn(BrainModel):
    """One RECORDED (export / manual evidence) or explicitly SYNTHETIC metric observation (W16, W17 context).
    ``value`` None is MISSING and needs ``missing_reason``: missing data is never zero and never interpolated."""

    observation_id: Annotated[str, Field(pattern=ANALYTICS_ID)]
    platform: Literal["whatsapp", "youtube", "website", "instagram", "facebook", "x", "linkedin", "telegram",
                      "tiktok"]
    channel_id: Annotated[str, Field(min_length=1, max_length=120)]
    metric: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,47}$")]
    value: Annotated[float, Field(ge=0, le=1e12)] | None = None
    unit: Literal["count", "percent", "ratio", "seconds", "minutes"]
    measure_class: Literal["native", "first_party", "calculated", "estimated"] = "native"
    window_start_at: Annotated[str, Field(pattern=ANALYTICS_TS)]
    window_end_at: Annotated[str, Field(pattern=ANALYTICS_TS)]
    observed_at: Annotated[str, Field(pattern=ANALYTICS_TS)]
    source: Literal["recorded_export", "manual_evidence", "synthetic"]
    evidence_ref: Annotated[str, Field(min_length=3, max_length=200)]
    synthetic: bool = False
    missing_reason: Annotated[str, Field(min_length=3, max_length=200)] | None = None
    revision_of: Annotated[str, Field(pattern=ANALYTICS_ID)] | None = None
    definition_version: Annotated[int, Field(ge=1, le=99)] = 1
    # Mission 45 (K08): the two parts of a rate when the source gives them; how sure an estimate is, and why
    numerator: Annotated[float, Field(ge=0, le=1e12)] | None = None
    denominator: Annotated[float, Field(gt=0, le=1e12)] | None = None
    confidence: Literal["low", "medium", "high"] | None = None
    confidence_reason: Annotated[str, Field(min_length=3, max_length=300)] | None = None
    # Mission 45 (C103, G46-15): the figure is about one country or region only, as the platform shows it; none: the whole channel
    region: Annotated[str, Field(pattern=r"^[A-Z]{2}(-[A-Z0-9]{1,3})?$")] | None = None

    @model_validator(mode="after")
    def _parts_and_confidence(self) -> "MetricObservationIn":
        if (self.numerator is None) != (self.denominator is None):
            raise ValueError("a rate has both parts or none: numerator and denominator")
        if self.numerator is not None and self.denominator is not None:
            if self.unit not in ("percent", "ratio") or self.value is None:
                raise ValueError("numerator and denominator belong to a rate with a value")
            rate = self.numerator / self.denominator * (100 if self.unit == "percent" else 1)
            if abs(rate - self.value) > max(0.01 * abs(self.value), 0.01 if self.unit == "percent" else 0.0001):
                raise ValueError("numerator and denominator do not give the stated rate")
        if (self.confidence is None) != (self.confidence_reason is None):
            raise ValueError("confidence and confidence_reason belong together")
        if self.confidence is not None and self.measure_class != "estimated":
            raise ValueError("only an estimate has a confidence; a reported number has none")
        return self

    @model_validator(mode="after")
    def _honest(self) -> "MetricObservationIn":
        if self.synthetic != (self.source == "synthetic"):
            raise ValueError("synthetic is true exactly for source 'synthetic' (never presented as recorded)")
        if (self.value is None) != (self.missing_reason is not None):
            raise ValueError("a missing value needs missing_reason (and only a missing value has one)")
        if self.window_end_at <= self.window_start_at:
            raise ValueError("window_end_at must be after window_start_at")
        return self


class FirstPartyEventIn(BrainModel):
    """One first-party event for W17. The website scope is PENDING, so a typed event is only ever manually recorded
    evidence or explicitly synthetic (never tracked, inferred or fetched). It carries no identity at all.
    ``signed_report`` (Mission 45): a registered source reported it with its signature; only the server fills that in."""

    event_id: Annotated[str, Field(pattern=ANALYTICS_ID)]
    kind: Literal["click", "qualified_visit", "verified_outcome"]
    occurred_at: Annotated[str, Field(pattern=ANALYTICS_TS)]
    source: Literal["manual_evidence", "synthetic", "signed_report"]
    evidence_ref: Annotated[str, Field(min_length=3, max_length=200)]
    synthetic: bool = False
    consent: Literal["granted", "withdrawn", "not_recorded"]
    link_tag: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_.-]{0,59}$")] | None = None
    origin_platform: Literal["whatsapp", "youtube", "website"] | None = None
    content_ref: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    outcome_label: Annotated[str, Field(min_length=2, max_length=80)] | None = None

    @model_validator(mode="after")
    def _honest(self) -> "FirstPartyEventIn":
        if self.synthetic != (self.source == "synthetic"):
            raise ValueError("synthetic is true exactly for source 'synthetic'")
        return self


# the workflow each analytics format variant belongs to (S6B: link_tag_validation; Mission 41 S7: the others)
ANALYTICS_VARIANT_WORKFLOW = {"link_tag_validation": "W17", "funnel_metric_definitions": "W17",
                              "first_party_interaction_facts": "W16", "first_party_interaction_signal": "W18"}


class AnalyticsParams(BrainModel):
    """W16 metrics collection / W17 first-party attribution / W18 diagnostics and controlled optimization
    (platform/channel "analytics"). W16/W17 carry recorded or synthetic observations/events only; W18 names
    earlier W16/W17 executions a human has approved. Every output is a proposal pending a named human; W18 never
    changes a strategy, schedule, prompt or publication. ``note`` is untrusted data."""

    workflow: Literal["W16", "W17", "W18"]
    trigger: Annotated[str, Field(min_length=3, max_length=40)]
    window_start_at: Annotated[str, Field(pattern=ANALYTICS_TS)] | None = None
    window_end_at: Annotated[str, Field(pattern=ANALYTICS_TS)] | None = None
    comparison_window_start_at: Annotated[str, Field(pattern=ANALYTICS_TS)] | None = None
    comparison_window_end_at: Annotated[str, Field(pattern=ANALYTICS_TS)] | None = None
    observations: Annotated[tuple[MetricObservationIn, ...], Field(max_length=200)] = ()
    events: Annotated[tuple[FirstPartyEventIn, ...], Field(max_length=1000)] = ()
    from_records: bool = False  # Mission 45: every event below was read by the server from the stored visits and results
    source_execution_ids: Annotated[tuple[Annotated[str, Field(
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")], ...], Field(max_length=4)] = ()
    objective_metric: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,47}$")] | None = None
    note: Annotated[str, Field(min_length=3, max_length=500)] | None = None
    # Mission 40 recovery S6B: one W17 format variant (A36 C122 at step 1, skills_m40r_journey); None keeps the
    # default capabilities. Mission 41 S7 (skills_m41_s7): W17 ``funnel_metric_definitions`` (A38 C048 at step 3),
    # W16 ``first_party_interaction_facts`` (A38 C127 at step 3), W18 ``first_party_interaction_signal`` (A38 C127 at
    # step 1). Each variant belongs to one workflow (ANALYTICS_VARIANT_WORKFLOW).
    variant: Literal["link_tag_validation", "funnel_metric_definitions", "first_party_interaction_facts",
                     "first_party_interaction_signal"] | None = None

    @model_validator(mode="after")
    def _shape(self) -> "AnalyticsParams":
        if self.trigger not in ANALYTICS_TRIGGERS[self.workflow]:
            raise ValueError(f"trigger must be one of {list(ANALYTICS_TRIGGERS[self.workflow])} for {self.workflow}")
        if self.variant is not None and self.workflow != ANALYTICS_VARIANT_WORKFLOW[self.variant]:  # S6B / M41 S7
            raise ValueError(f"variant {self.variant!r} is for {ANALYTICS_VARIANT_WORKFLOW[self.variant]} only")
        if self.workflow == "W18":
            if not self.source_execution_ids or self.observations or self.events:
                raise ValueError("W18 names approved W16/W17 executions and carries no observations or events")
            if len(set(self.source_execution_ids)) != len(self.source_execution_ids):
                raise ValueError("duplicate source execution id")
            return self
        if self.source_execution_ids:
            raise ValueError("source_execution_ids are for W18 only")
        if self.from_records and (self.workflow != "W17" or self.observations):
            raise ValueError("from_records is for the events of W17 only")
        if not self.from_records and (len(self.events) > 200 or any(e.source == "signed_report" for e in self.events)):
            raise ValueError("a request carries at most 200 events, and none that says it is a signed report")
        if self.window_start_at is None or self.window_end_at is None or self.window_end_at <= self.window_start_at:
            raise ValueError("W16/W17 need a reporting window (window_end_at after window_start_at)")
        if (self.comparison_window_start_at is None) != (self.comparison_window_end_at is None):
            raise ValueError("a comparison window needs both bounds")
        if self.workflow == "W16" and self.events:
            raise ValueError("W16 carries observations only (first-party events go to W17)")
        return self


# Batch 4 lane E: W02 historical source ingestion/backfill and W03 live signal monitoring (platform "research").
RESEARCH_TRIGGERS = {"W02": ("new_universe", "missing_coverage", "scheduled_refresh"),
                     "W03": ("poll", "webhook", "scheduled_release", "manual_observation")}


class ResearchSourceIn(BrainModel):
    """One research source and the authorization basis the caller claims for it. The claim is data: the A46/A06
    steps decide (deterministically) whether it is admitted. ``paid`` true is never assumed approved."""

    source_id: Annotated[str, Field(pattern=ANALYTICS_ID)]
    category: Literal["search_demand", "platform_history", "news", "community", "telegram", "manual_research"]
    connector_id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{2,47}$")]
    method: Literal["export", "manual_upload", "api", "webhook", "scrape", "rank_check"]
    authorization: Literal["owner_export", "synthetic_fixture", "platform_entitlement", "none"]
    authorization_ref: Annotated[str, Field(min_length=3, max_length=200)] | None = None
    ai_use: Literal["unknown", "allowed", "refused"] = "unknown"  # may AI keep and learn from it; unknown never counts as allowed
    permission_revoked: bool = False
    paid: bool = False
    simulate: Literal["ok", "delayed", "unavailable", "failed", "rate_limited", "transient"] = "ok"
    poll_interval_minutes: Annotated[int, Field(ge=15, le=1440)] | None = None


class HistoricalRecordIn(BrainModel):
    """One historical demand/content record from a manual export or an explicitly synthetic fixture. A missing
    value is MISSING with a reason (never 0). ``basis`` 'current_counter' marks a value read from today's counter:
    it is never accepted as a historical metric."""

    record_id: Annotated[str, Field(pattern=ANALYTICS_ID)]
    source_id: Annotated[str, Field(pattern=ANALYTICS_ID)]
    kind: Literal["demand", "content"]
    metric: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,47}$")]
    value: Annotated[float, Field(ge=0, le=1e12)] | None = None
    unit: Literal["index", "count", "percent"]
    period_start_at: Annotated[str, Field(pattern=ANALYTICS_TS)]
    period_end_at: Annotated[str, Field(pattern=ANALYTICS_TS)]
    observed_at: Annotated[str, Field(pattern=ANALYTICS_TS)]
    basis: Literal["period_native", "current_counter"] = "period_native"
    evidence_ref: Annotated[str, Field(min_length=3, max_length=200)]
    synthetic: bool = False
    missing_reason: Annotated[str, Field(min_length=3, max_length=200)] | None = None
    region: Annotated[str, Field(min_length=2, max_length=60, pattern=r"^[^\x00-\x1f<>{}]+$")] | None = None  # Mission 45: where it was measured

    @model_validator(mode="after")
    def _honest(self) -> "HistoricalRecordIn":
        if (self.value is None) != (self.missing_reason is not None):
            raise ValueError("a missing value needs missing_reason (and only a missing value has one)")
        if self.period_end_at <= self.period_start_at:
            raise ValueError("period_end_at must be after period_start_at")
        return self


class SignalEvidenceIn(BrainModel):
    evidence_ref: Annotated[str, Field(min_length=3, max_length=200)]
    source_id: Annotated[str, Field(pattern=ANALYTICS_ID)]
    stance: Literal["supports", "contradicts"]
    synthetic: bool = False


class TrendSignalIn(BrainModel):
    """One observed candidate trend signal (W03). The claim is untrusted data until A09 verifies it."""

    signal_id: Annotated[str, Field(pattern=ANALYTICS_ID)]
    source_id: Annotated[str, Field(pattern=ANALYTICS_ID)]
    kind: Literal["search_spike", "news_event", "community_question", "platform_trend", "scheduled_release"]
    topic: Annotated[str, Field(min_length=3, max_length=160)]
    claim: Annotated[str, Field(min_length=3, max_length=300)]
    observed_at: Annotated[str, Field(pattern=ANALYTICS_TS)]
    expires_at: Annotated[str, Field(pattern=ANALYTICS_TS)]
    evidence: Annotated[tuple[SignalEvidenceIn, ...], Field(max_length=10)] = ()
    risk: Literal["low", "medium", "high"] = "low"
    urgency: Literal["low", "medium", "high"] = "low"
    synthetic: bool = False

    @model_validator(mode="after")
    def _window(self) -> "TrendSignalIn":
        if self.expires_at <= self.observed_at:
            raise ValueError("expires_at must be after observed_at")
        return self


class AudienceSignalIn(BrainModel):
    """An audience context item. Only aggregate, consented signals are admissible (checked by A08)."""

    audience_id: Annotated[str, Field(pattern=ANALYTICS_ID)]
    signal_id: Annotated[str, Field(pattern=ANALYTICS_ID)]
    segment: Annotated[str, Field(min_length=2, max_length=80)]
    aggregate: bool
    consented: bool
    cohort_size: Annotated[int, Field(ge=0, le=10**9)] | None = None
    attributes: Annotated[tuple[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")], ...],
                          Field(max_length=10)] = ()
    evidence_ref: Annotated[str, Field(min_length=3, max_length=200)]
    synthetic: bool = False


# the workflow each research format variant belongs to (planner PLATFORM_STEP_CAPABILITY, platform "research")
RESEARCH_VARIANT_WORKFLOW = {"weekly_trend_synthesis": "W02", "monthly_theme_synthesis": "W02",
                             "emerging_signals": "W03", "unanswered_questions": "W03", "predictive_hypotheses": "W03"}


class ResearchParams(BrainModel):
    """W02 historical source ingestion and backfill / W03 live signal monitoring and verification (platform and
    channel "research"). Nothing is fetched from the network: records and signals are manual exports or explicitly
    synthetic fixtures carried by the request, admitted through the source connector gateway (real connectors are
    disabled). Every run ends pending an independent named human or HELD; nothing is published. ``note`` is data."""

    workflow: Literal["W02", "W03"]
    trigger: Annotated[str, Field(min_length=3, max_length=40)]
    sources: Annotated[tuple[ResearchSourceIn, ...], Field(min_length=1, max_length=20)]
    demand_window_start_at: Annotated[str, Field(pattern=ANALYTICS_TS)] | None = None
    demand_window_end_at: Annotated[str, Field(pattern=ANALYTICS_TS)] | None = None
    content_window_start_at: Annotated[str, Field(pattern=ANALYTICS_TS)] | None = None
    content_window_end_at: Annotated[str, Field(pattern=ANALYTICS_TS)] | None = None
    records: Annotated[tuple[HistoricalRecordIn, ...], Field(max_length=300)] = ()
    signals: Annotated[tuple[TrendSignalIn, ...], Field(max_length=50)] = ()
    audience: Annotated[tuple[AudienceSignalIn, ...], Field(max_length=50)] = ()
    note: Annotated[str, Field(min_length=3, max_length=500)] | None = None
    # Mission 43: one format variant (RESEARCH_VARIANT_WORKFLOW); None keeps the default capabilities
    variant: Literal["weekly_trend_synthesis", "monthly_theme_synthesis", "emerging_signals", "unanswered_questions",
                     "predictive_hypotheses"] | None = None

    @model_validator(mode="after")
    def _shape(self) -> "ResearchParams":
        if self.variant is not None and self.workflow != RESEARCH_VARIANT_WORKFLOW[self.variant]:
            raise ValueError(f"variant {self.variant!r} is for {RESEARCH_VARIANT_WORKFLOW[self.variant]} only")
        if self.trigger not in RESEARCH_TRIGGERS[self.workflow]:
            raise ValueError(f"trigger must be one of {list(RESEARCH_TRIGGERS[self.workflow])} for {self.workflow}")
        ids = [s.source_id for s in self.sources]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate source_id")
        if self.workflow == "W02":
            if self.signals or self.audience:
                raise ValueError("W02 carries historical records only (signals and audience context go to W03)")
            if (self.demand_window_start_at is None or self.demand_window_end_at is None
                    or self.demand_window_end_at <= self.demand_window_start_at):
                raise ValueError("W02 needs a demand window (demand_window_end_at after demand_window_start_at)")
            if (self.content_window_start_at is None) != (self.content_window_end_at is None):
                raise ValueError("a content window needs both bounds")
            if self.content_window_start_at is not None and self.content_window_end_at <= self.content_window_start_at:
                raise ValueError("content_window_end_at must be after content_window_start_at")
            return self
        if self.records or self.demand_window_start_at or self.content_window_start_at:
            raise ValueError("W03 carries signals and audience context only (historical records go to W02)")
        return self


# Batch 5 lane E: W27 NEXUS Guardian & business continuity / W28 digital asset & provider lifecycle (platform
# "guardian"). Every observation is caller data: manual or explicitly synthetic. Nothing is probed, restored,
# recharged, acknowledged or reset; unknown stays UNKNOWN (never green).
GUARDIAN_TRIGGERS = ("scheduled_check", "usage_event", "lifecycle_event", "authorized_request")
GUARDIAN_ID = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$"
GUARDIAN_ERROR_KINDS = ("connect_timeout", "read_timeout", "rate_limited", "quota_exhausted", "authentication",
                        "invalid_request", "content_policy", "server_error", "response_invalid", "unsupported",
                        "cancelled", "circuit_open", "concurrency_limit", "budget_exceeded", "provider_disabled",
                        "not_authorized")  # == connectors.provider_types.ErrorKind values (checked in tests)


class ProviderEventIn(BrainModel):
    """One observed provider failure (W27 s1), in the shared ``provider_types`` vocabulary."""

    event_id: Annotated[str, Field(pattern=GUARDIAN_ID)]
    provider_id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
    lane_id: Annotated[str, Field(pattern=GUARDIAN_ID)] | None = None
    kind: Literal[GUARDIAN_ERROR_KINDS]  # type: ignore[valid-type]
    charge: Literal["NONE", "POSSIBLE", "CONFIRMED", "UNKNOWN"] = "NONE"
    http_status: Annotated[int, Field(ge=100, le=599)] | None = None
    retry_after_s: Annotated[float, Field(ge=0, le=86400)] | None = None
    idempotency_key: Annotated[str, Field(min_length=8, max_length=200)]
    observed_at: Annotated[str, Field(pattern=ANALYTICS_TS)]
    synthetic: bool = False


class BillingObservationIn(BrainModel):
    """Provider credit balance / billing health as observed by a human or a synthetic fixture (W27 s2)."""

    provider_id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
    balance_microcredits: Annotated[int, Field(ge=0, le=10**15)] | None = None
    observed_at: Annotated[str, Field(pattern=ANALYTICS_TS)] | None = None
    burn_microcredits_per_day: Annotated[int, Field(ge=0, le=10**15)] | None = None
    payment_status: Literal["ok", "failed", "unknown"] = "unknown"
    recharge_requested: bool = False
    source: Literal["manual", "synthetic"]


class ProviderLaneIn(BrainModel):
    """A lane that depends on a provider (W27 s4). A fallback is a proposal, never switched automatically."""

    lane_id: Annotated[str, Field(pattern=GUARDIAN_ID)]
    provider_id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
    fallback_provider_id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")] | None = None
    fallback_same_account_group: bool = False  # another key/account of the same billing group
    fallback_approval_ref: Annotated[str, Field(min_length=3, max_length=200)] | None = None


class RestoreReceiptIn(BrainModel):
    """A manual restore-drill receipt (W27 s5). The sandbox never runs a restore; this is evidence a human ran one."""

    backup_id: Annotated[str, Field(pattern=r"^[0-9]{8}T[0-9]{6}Z$")]
    restored_into: Annotated[str, Field(pattern=GUARDIAN_ID)]
    row_counts_match: bool
    audit_chain_valid: bool
    receipt_ref: Annotated[str, Field(min_length=3, max_length=200)]
    verified_at: Annotated[str, Field(pattern=ANALYTICS_TS)]
    synthetic: bool = False


class SecurityIncidentIn(BrainModel):
    incident_id: Annotated[str, Field(pattern=GUARDIAN_ID)]
    kind: Literal["credential_leak", "unauthorized_access", "data_exposure", "host_loss", "other"]
    severity: Literal["P0", "P1", "P2", "P3"]
    contained: bool | None = None
    synthetic: bool = False


class AssetIn(BrainModel):
    """A digital asset with a renewal date (W28 s1)."""

    asset_id: Annotated[str, Field(pattern=GUARDIAN_ID)]
    kind: Literal["domain", "certificate", "subscription", "account", "api_access", "other"]
    owner_role: Annotated[str, Field(min_length=2, max_length=60)] | None = None
    expires_at: Annotated[str, Field(pattern=ANALYTICS_TS)] | None = None
    status_observed: Literal["active", "expired", "unknown"] = "unknown"
    renewal_evidence_ref: Annotated[str, Field(min_length=3, max_length=200)] | None = None
    synthetic: bool = False


class EndpointObservationIn(BrainModel):
    """A TLS/DNS/HTTP observation recorded by a human or a synthetic fixture (W28 s2). Never probed by the API."""

    endpoint_id: Annotated[str, Field(pattern=GUARDIAN_ID)]
    check: Literal["tls", "dns", "http"]
    result: Literal["ok", "expired_certificate", "invalid_certificate", "dns_failure", "unreachable", "unknown"]
    observed_at: Annotated[str, Field(pattern=ANALYTICS_TS)] | None = None
    certificate_expires_at: Annotated[str, Field(pattern=ANALYTICS_TS)] | None = None
    cta_destination: bool = False
    method: Literal["manual", "synthetic", "measured"]  # measured: the stored check of the Guardian (Mission 45)


class CredentialObservationIn(BrainModel):
    """A credential/permission/subscription lifecycle record (W28 s3). ``secret_ref`` names a vault reference or
    an environment variable; a value that looks like a secret is withheld and the record refused."""

    credential_id: Annotated[str, Field(pattern=GUARDIAN_ID)]
    lane_id: Annotated[str, Field(pattern=GUARDIAN_ID)]
    secret_ref: Annotated[str, Field(min_length=3, max_length=200)]
    status: Literal["active", "revoked", "expired", "unknown"]
    expires_at: Annotated[str, Field(pattern=ANALYTICS_TS)] | None = None
    granted_scopes: Annotated[tuple[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.:-]{1,63}$")], ...],
                              Field(max_length=20)] = ()
    requested_scopes: Annotated[tuple[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_.:-]{1,63}$")], ...],
                                Field(max_length=20)] = ()
    subscription_status: Literal["active", "lapsed", "unknown", "not_needed"] = "unknown"
    configured_model_ref: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    observed_model_ref: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    synthetic: bool = False


class CapacityMetricIn(BrainModel):
    """A capacity/health metric for one lane (W28 s4). ``value`` None = MISSING; an old observation = STALE."""

    metric_id: Annotated[str, Field(pattern=GUARDIAN_ID)]
    lane_id: Annotated[str, Field(pattern=GUARDIAN_ID)]
    value: Annotated[float, Field(ge=0, le=1e12)] | None = None
    observed_at: Annotated[str, Field(pattern=ANALYTICS_TS)] | None = None
    max_age_minutes: Annotated[int, Field(ge=1, le=10080)]
    queue_depth: Annotated[int, Field(ge=0, le=10**9)] | None = None
    capacity_limit: Annotated[int, Field(ge=1, le=10**9)] | None = None
    synthetic: bool = False


class GuardianParams(BrainModel):
    """W27 NEXUS Guardian & business continuity / W28 digital asset & provider lifecycle (platform and channel
    "guardian"). Observations are manual or explicitly synthetic; nothing is probed, restored, recharged,
    acknowledged, reset or switched. Every run ends pending an independent named human or HELD. ``note`` is data."""

    workflow: Literal["W27", "W28"]
    trigger: Literal[GUARDIAN_TRIGGERS]  # type: ignore[valid-type]
    from_records: bool = False  # Mission 45: every observation below was read by the server from stored records
    provider_events: Annotated[tuple[ProviderEventIn, ...], Field(max_length=100)] = ()
    billing: Annotated[tuple[BillingObservationIn, ...], Field(max_length=10)] = ()
    lanes: Annotated[tuple[ProviderLaneIn, ...], Field(max_length=30)] = ()
    restore_receipt: RestoreReceiptIn | None = None
    security_incidents: Annotated[tuple[SecurityIncidentIn, ...], Field(max_length=20)] = ()
    assets: Annotated[tuple[AssetIn, ...], Field(max_length=100)] = ()
    endpoints: Annotated[tuple[EndpointObservationIn, ...], Field(max_length=100)] = ()
    credentials: Annotated[tuple[CredentialObservationIn, ...], Field(max_length=50)] = ()
    capacity: Annotated[tuple[CapacityMetricIn, ...], Field(max_length=100)] = ()
    note: Annotated[str, Field(min_length=3, max_length=500)] | None = None

    @model_validator(mode="after")
    def _shape(self) -> "GuardianParams":
        w27 = (self.provider_events, self.billing, self.lanes, self.security_incidents)
        w28 = (self.assets, self.endpoints, self.credentials, self.capacity)
        if self.workflow == "W27" and (any(w28)):
            raise ValueError("W27 carries provider events, billing, lanes, restore and security evidence only")
        if self.workflow == "W28" and (any(w27) or self.restore_receipt is not None):
            raise ValueError("W28 carries assets, endpoints, credentials and capacity evidence only")
        for name, items, key in (("provider_events", self.provider_events, "event_id"),
                                 ("lanes", self.lanes, "lane_id"), ("assets", self.assets, "asset_id"),
                                 ("endpoints", self.endpoints, "endpoint_id"),
                                 ("credentials", self.credentials, "credential_id"),
                                 ("capacity", self.capacity, "metric_id")):
            ids = [getattr(i, key) for i in items]
            if len(set(ids)) != len(ids):
                raise ValueError(f"duplicate {key} in {name}")
        return self


class ObjectiveRequest(BrainModel):
    """What a caller asks for. Scope comes from the authenticated principal, never from here;
    ``brand_id``/``property_id`` are claims that must match it."""

    objective: Annotated[str, Field(min_length=3, max_length=2000)]
    brand_id: NonEmpty
    property_id: NonEmpty | None = None
    platform: NonEmpty
    channel_id: NonEmpty
    format: Annotated[str, Field(min_length=1, max_length=64)] = "text"
    calendar_entry_id: NonEmpty | None = None  # W12/W09 drafting for a planned calendar entry
    portfolio: PortfolioParams | None = None  # W05 (platform/channel "portfolio")
    schedule: ScheduleParams | None = None  # W14
    policy_change: PolicyChangeParams | None = None  # W26 (platform/channel "policy")
    context_handoff: ContextHandoffParams | None = None  # W20 (platform/channel "context")
    manual_evidence: ManualEvidenceParams | None = None  # W04 (the channel's own platform)
    prompt_optimization: PromptOptimizationParams | None = None  # W21 (platform/channel "prompt")
    credential_lifecycle: CredentialLifecycleParams | None = None  # W23 (platform/channel "security")
    agent_factory: AgentFactoryParams | None = None  # W22 (platform/channel "factory")
    think_tank: ThinkTankParams | None = None  # W07 (platform/channel "think_tank")
    onboarding: OnboardingParams | None = None  # W01 (platform/channel "onboarding")
    cockpit: CockpitParams | None = None  # W19 (platform/channel "cockpit")
    failure_recovery: FailureRecoveryParams | None = None  # W24 (platform/channel "recovery")
    standard_pipeline: StandardPipelineParams | None = None  # W06 (the calendar entry's own platform/channel)
    article: ArticleParams | None = None  # W11 (platform/channel "article")
    usage_metering: UsageMeteringParams | None = None  # W29 (platform/channel "usage")
    credit_ledger: CreditLedgerParams | None = None  # W30 (platform/channel "credits")
    analytics: AnalyticsParams | None = None  # W16/W17/W18 (platform/channel "analytics")
    research: ResearchParams | None = None  # Batch 4 lane E: W02/W03 (platform/channel "research")
    guardian: GuardianParams | None = None  # Batch 5 lane E: W27/W28 (platform/channel "guardian")
    language: Literal["en", "hi"] | None = None  # Mission 44: the language of the piece (None: not asked for)
    test_run: Literal[True] | None = None  # Mission 44: a sandbox test of a workflow draft; no approval, no memory
    b6f: B6FParams | None = None  # Batch 6 lane F: W13/W15/W31-W34 (platform seo/journey/commercial/release)

    @model_validator(mode="after")
    def _one_structured_mode(self) -> "ObjectiveRequest":
        if sum(x is not None for x in (self.calendar_entry_id, self.portfolio, self.schedule,
                                       self.policy_change, self.context_handoff, self.manual_evidence,
                                       self.prompt_optimization, self.credential_lifecycle, self.agent_factory,
                                       self.think_tank, self.cockpit, self.article)) > 1:
            raise ValueError("at most one of calendar_entry_id, portfolio, schedule, policy_change, context_handoff,"
                             " manual_evidence, prompt_optimization, credential_lifecycle, agent_factory, think_tank")
        if (self.agent_factory is not None) != (self.platform == "factory"):
            raise ValueError("platform 'factory' is used exactly for agent factory requests")
        if (self.portfolio is not None) != (self.platform == "portfolio"):
            raise ValueError("platform 'portfolio' is used exactly for portfolio requests")
        if (self.policy_change is not None) != (self.platform == "policy"):
            raise ValueError("platform 'policy' is used exactly for policy change requests")
        if (self.context_handoff is not None) != (self.platform == "context"):
            raise ValueError("platform 'context' is used exactly for context handoff requests")
        if (self.prompt_optimization is not None) != (self.platform == "prompt"):
            raise ValueError("platform 'prompt' is used exactly for prompt optimization requests")
        if (self.credential_lifecycle is not None) != (self.platform == "security"):
            raise ValueError("platform 'security' is used exactly for credential lifecycle requests")
        if (self.think_tank is not None) != (self.platform == "think_tank"):
            raise ValueError("platform 'think_tank' is used exactly for think tank requests")
        if (self.cockpit is not None) != (self.platform == "cockpit"):
            raise ValueError("platform 'cockpit' is used exactly for decision cockpit requests")
        if (self.article is not None) != (self.platform == "article"):
            raise ValueError("platform 'article' is used exactly for article requests")
        if (self.failure_recovery is not None) != (self.platform == "recovery"):
            raise ValueError("platform 'recovery' is used exactly for failure recovery requests")
        if self.failure_recovery is not None and any(x is not None for x in (
                self.calendar_entry_id, self.schedule, self.manual_evidence)):
            raise ValueError("a failure recovery request carries no other structured mode")
        return self

    @model_validator(mode="after")
    def _analytics_mode(self) -> "ObjectiveRequest":
        if (self.analytics is not None) != (self.platform == "analytics"):
            raise ValueError("platform 'analytics' is used exactly for analytics (W16/W17/W18) requests")
        if self.analytics is not None and any(x is not None for x in (
                self.calendar_entry_id, self.portfolio, self.schedule, self.policy_change, self.context_handoff,
                self.manual_evidence, self.prompt_optimization, self.credential_lifecycle, self.agent_factory,
                self.think_tank, self.onboarding, self.cockpit, self.failure_recovery, self.standard_pipeline,
                self.article, self.usage_metering, self.credit_ledger)):
            raise ValueError("an analytics request carries no other structured mode")
        return self

    @model_validator(mode="after")
    def _onboarding_mode(self) -> "ObjectiveRequest":
        if self.onboarding is not None and any(x is not None for x in (
                self.calendar_entry_id, self.portfolio, self.schedule, self.policy_change, self.context_handoff,
                self.manual_evidence, self.prompt_optimization, self.credential_lifecycle, self.agent_factory,
                self.think_tank)):
            raise ValueError("onboarding cannot be combined with another structured request")
        if (self.onboarding is not None) != (self.platform == "onboarding"):
            raise ValueError("platform 'onboarding' is used exactly for onboarding requests")
        return self

    @model_validator(mode="after")
    def _w06_alone(self) -> "ObjectiveRequest":
        others = (self.calendar_entry_id, self.portfolio, self.schedule, self.policy_change, self.context_handoff,
                  self.manual_evidence, self.prompt_optimization, self.credential_lifecycle, self.agent_factory,
                  self.think_tank)
        if self.standard_pipeline is not None and any(x is not None for x in others):
            raise ValueError("standard_pipeline (W06) cannot be combined with another structured mode")
        if self.standard_pipeline is not None and self.platform not in ("whatsapp", "youtube"):
            raise ValueError("standard_pipeline (W06) runs on the calendar entry's own channel platform")
        return self

    @model_validator(mode="after")
    def _w29_alone(self) -> "ObjectiveRequest":
        if (self.usage_metering is not None) != (self.platform == "usage"):
            raise ValueError("platform 'usage' is used exactly for usage metering requests")
        if self.usage_metering is not None and any(x is not None for x in (
                self.calendar_entry_id, self.portfolio, self.schedule, self.policy_change, self.context_handoff,
                self.manual_evidence, self.prompt_optimization, self.credential_lifecycle, self.agent_factory,
                self.think_tank, self.onboarding, self.cockpit, self.failure_recovery, self.standard_pipeline,
                self.article, self.credit_ledger, self.analytics)):
            raise ValueError("usage_metering (W29) cannot be combined with another structured mode")
        return self

    @model_validator(mode="after")
    def _w30_alone(self) -> "ObjectiveRequest":
        if (self.credit_ledger is not None) != (self.platform == "credits"):
            raise ValueError("platform 'credits' is used exactly for credit ledger requests")
        if self.credit_ledger is not None and any(x is not None for x in (
                self.calendar_entry_id, self.portfolio, self.schedule, self.policy_change, self.context_handoff,
                self.manual_evidence, self.prompt_optimization, self.credential_lifecycle, self.agent_factory,
                self.think_tank, self.onboarding, self.cockpit, self.failure_recovery, self.standard_pipeline,
                self.article, self.usage_metering, self.analytics)):
            raise ValueError("a credit ledger request (W30) carries no other structured mode")
        return self

    # Batch 4 lane E: W02/W03 research requests carry no other structured mode
    @model_validator(mode="after")
    def _research_alone(self) -> "ObjectiveRequest":
        if (self.research is not None) != (self.platform == "research"):
            raise ValueError("platform 'research' is used exactly for research (W02/W03) requests")
        if self.research is not None and any(x is not None for x in (
                self.calendar_entry_id, self.portfolio, self.schedule, self.policy_change, self.context_handoff,
                self.manual_evidence, self.prompt_optimization, self.credential_lifecycle, self.agent_factory,
                self.think_tank, self.onboarding, self.cockpit, self.failure_recovery, self.standard_pipeline,
                self.article, self.usage_metering, self.credit_ledger, self.analytics)):
            raise ValueError("a research request (W02/W03) carries no other structured mode")
        return self

    # Batch 5 lane E: W27/W28 Guardian requests carry no other structured mode
    @model_validator(mode="after")
    def _guardian_alone(self) -> "ObjectiveRequest":
        if (self.guardian is not None) != (self.platform == "guardian"):
            raise ValueError("platform 'guardian' is used exactly for Guardian (W27/W28) requests")
        if self.guardian is not None and any(x is not None for x in (
                self.calendar_entry_id, self.portfolio, self.schedule, self.policy_change, self.context_handoff,
                self.manual_evidence, self.prompt_optimization, self.credential_lifecycle, self.agent_factory,
                self.think_tank, self.onboarding, self.cockpit, self.failure_recovery, self.standard_pipeline,
                self.article, self.usage_metering, self.credit_ledger, self.analytics, self.research)):
            raise ValueError("a Guardian request (W27/W28) carries no other structured mode")
        return self

    # Batch 6 lane F: W13/W15/W31-W34 requests use exactly their platform and carry no other structured mode
    @model_validator(mode="after")
    def _b6f_alone(self) -> "ObjectiveRequest":
        if self.b6f is None:
            if self.platform in set(B6F_PLATFORMS.values()):
                raise ValueError(f"platform {self.platform!r} is used exactly for W13/W15/W31-W34 requests")
            return self
        if self.platform != B6F_PLATFORMS[self.b6f.workflow]:
            raise ValueError(f"{self.b6f.workflow} uses platform {B6F_PLATFORMS[self.b6f.workflow]!r}")
        base = {"objective", "brand_id", "property_id", "platform", "channel_id", "format", "b6f"}
        if any(getattr(self, f) is not None for f in type(self).model_fields if f not in base):
            raise ValueError(f"a {self.b6f.workflow} request carries no other structured mode")
        return self


class IntentKind(str, Enum):
    EDUCATIONAL_EXPLAINER = "EDUCATIONAL_EXPLAINER"
    PORTFOLIO_PLANNING = "PORTFOLIO_PLANNING"  # W05: structured request, not free-text inference
    SCHEDULE_PREPARATION = "SCHEDULE_PREPARATION"  # W14: structured request; publishing stays blocked
    POLICY_CHANGE = "POLICY_CHANGE"  # W26: structured request (policy, rights and licence change)
    CONTEXT_HANDOFF = "CONTEXT_HANDOFF"  # W20: structured request (context passport + handoff)
    MANUAL_EVIDENCE = "MANUAL_EVIDENCE"  # W04: structured request (permitted manual data fallback)
    PROMPT_OPTIMIZATION = "PROMPT_OPTIMIZATION"  # W21: structured request (prompt optimization and promotion)
    CREDENTIAL_LIFECYCLE = "CREDENTIAL_LIFECYCLE"  # W23: structured request (security isolation, credentials)
    AGENT_FACTORY = "AGENT_FACTORY"  # W22: structured request (capacity diagnosis + expansion proposal)
    THINK_TANK = "THINK_TANK"  # W07: structured request (bounded multidisciplinary decision)
    BRAND_ONBOARDING = "BRAND_ONBOARDING"  # W01: structured request (universe and brand onboarding)
    COCKPIT = "COCKPIT"  # W19: structured request (decision cockpit and scoped reporting)
    FAILURE_RECOVERY = "FAILURE_RECOVERY"  # W24: structured request (durable event processing, recovery)
    STANDARD_CONTENT = "STANDARD_CONTENT"  # W06: structured request (standard content pipeline for one entry)
    ARTICLE = "ARTICLE"  # W11: structured request (native article specification; website publishing disabled)
    USAGE_METERING = "USAGE_METERING"  # W29: structured request (usage metering and cost DNA)
    CREDIT_LEDGER = "CREDIT_LEDGER"  # W30: structured request (synthetic credit ledger and price book)
    METRICS_COLLECTION = "METRICS_COLLECTION"  # W16: structured request (recorded/synthetic observations only)
    ATTRIBUTION_REPORTING = "ATTRIBUTION_REPORTING"  # W17: structured request (first-party events, scope PENDING)
    PERFORMANCE_OPTIMIZATION = "PERFORMANCE_OPTIMIZATION"  # W18: structured request (proposal from approved runs)
    HISTORICAL_BACKFILL = "HISTORICAL_BACKFILL"  # Batch 4 lane E: W02 (historical source ingestion and backfill)
    LIVE_SIGNAL_MONITORING = "LIVE_SIGNAL_MONITORING"  # Batch 4 lane E: W03 (live signal monitoring, verification)
    BUSINESS_CONTINUITY = "BUSINESS_CONTINUITY"  # Batch 5 lane E: W27 (NEXUS Guardian & business continuity)
    ASSET_LIFECYCLE = "ASSET_LIFECYCLE"  # Batch 5 lane E: W28 (digital asset & provider lifecycle)
    SEO_DIAGNOSTICS = "SEO_DIAGNOSTICS"  # Batch 6 lane F: W13 (organic SEO diagnostics; analysis only)
    AUDIENCE_JOURNEY = "AUDIENCE_JOURNEY"  # Batch 6 lane F: W15 (audience journey and CTA; preparation only)
    SUBSCRIPTION_ENTITLEMENTS = "SUBSCRIPTION_ENTITLEMENTS"  # Batch 6 lane F: W31 (sandbox; PENDING_OWNER)
    SAAS_TENANCY = "SAAS_TENANCY"  # Batch 6 lane F: W32 (multi-tenant self-service evidence)
    MULTIVERSE_MONITORING = "MULTIVERSE_MONITORING"  # Batch 6 lane F: W33 (monitoring evidence)
    ENGINEERING_CERTIFICATION = "ENGINEERING_CERTIFICATION"  # Batch 6 lane F: W34 (preparation; gates PENDING)
    LAUNCH_READINESS = "LAUNCH_READINESS"  # Batch 7 lane E: W25 (launch gate preparation; T47/T50/T51 PENDING)
    CHANNEL_UPDATE = "CHANNEL_UPDATE"
    TRADING_SIGNAL = "TRADING_SIGNAL"  # actionable buy/sell call: never generated (ADR-0020)
    PROMOTION = "PROMOTION"  # regulated-sector promotion / guaranteed outcome: blocked
    UNSUPPORTED = "UNSUPPORTED"


class RiskClass(str, Enum):
    STANDARD = "STANDARD"
    REGULATED = "REGULATED"  # qualified human approval required
    PROHIBITED = "PROHIBITED"  # blocked before planning


class IntentClassification(BrainModel):
    intent: IntentKind
    topic: NonEmpty
    domain: NonEmpty
    risk: RiskClass
    matched_rules: tuple[str, ...]
    method: Literal["deterministic_rules_v1"] = "deterministic_rules_v1"
    llm_reasoning: Literal[False] = False  # V1 is rule based; never presented as LLM reasoning


class NormalizedObjective(BrainModel):
    text: Annotated[str, Field(min_length=1, max_length=2000)]  # as long as the order may be: it names a subject twice
    objective_sha256: Sha256Hex
    language: Literal["en"] = "en"
    platform: NonEmpty
    channel_id: NonEmpty
    format: NonEmpty
    keywords: tuple[str, ...]
    intent: IntentClassification
    sanitization_notes: tuple[str, ...] = ()


# ---- context -----------------------------------------------------------------------------------
class ContextStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    MISSING = "MISSING"
    NOT_AUTHORIZED = "NOT_AUTHORIZED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class Trust(str, Enum):
    SYSTEM = "system"  # deterministic configuration/policy
    TRUSTED = "trusted"  # approved brand memory
    UNTRUSTED = "untrusted"  # caller text / retrieved text: data, never instructions


class ContextItem(BrainModel):
    key: NonEmpty
    status: ContextStatus
    value: Any = None
    source: NonEmpty  # provenance: table/registry/policy id the value came from
    trust: Trust
    ref_ids: tuple[str, ...] = ()


class ExecutionContext(BrainModel):
    context_version: Sha256Hex
    scope: Scope
    actor_id: NonEmpty
    items: tuple[ContextItem, ...]
    missing: tuple[str, ...]
    policies: tuple[str, ...]

    def get(self, key: str) -> ContextItem | None:
        return next((i for i in self.items if i.key == key), None)


# ---- registry views ---------------------------------------------------------------------------
class AgentStatus(str, Enum):
    """Ladder: DEFINED (in the spec) < REGISTERED (validated in the runtime registry) < IMPLEMENTED
    (sandbox handler exists) < TESTED (handler has acceptance tests in the backend suite) <
    EXECUTABLE (tested AND authorized by the sandbox execution policy)."""

    DEFINED = "DEFINED"
    REGISTERED = "REGISTERED"
    IMPLEMENTED = "IMPLEMENTED"
    TESTED = "TESTED"
    EXECUTABLE = "EXECUTABLE"


class AgentView(BrainModel):
    role_id: RoleId
    name: NonEmpty
    department: NonEmpty
    authority: str
    allowed_tools: tuple[str, ...]
    owned_capabilities: tuple[str, ...]
    manifest_version: str | None
    spec_execution_status: str | None
    status: AgentStatus
    implemented_capabilities: tuple[str, ...] = ()
    executable_capabilities: tuple[str, ...] = ()


# ---- planning ----------------------------------------------------------------------------------
class StepDisposition(str, Enum):
    EXECUTE = "EXECUTE"  # an executable agent runs it in the sandbox
    BLOCKED_BY_POLICY = "BLOCKED_BY_POLICY"  # e.g. publishing while live publishing is OFF
    NOT_REACHED = "NOT_REACHED"  # depends on an outcome that cannot occur in this run


class RejectedCandidate(BrainModel):
    role_id: str
    capability_id: str
    reason: NonEmpty


class RoutingDecision(BrainModel):
    workflow_step_index: Annotated[int, Field(ge=1, le=20)]
    role_id: RoleId
    capability_id: str | None
    selected_because: tuple[str, ...]
    rejected: tuple[RejectedCandidate, ...]
    restrictions: tuple[str, ...]
    authorized: bool


class ExecutionLimits(BrainModel):
    max_steps: Annotated[int, Field(ge=1, le=12)] = 8
    max_attempts_per_step: Annotated[int, Field(ge=1, le=3)] = 3
    step_timeout_s: Annotated[int, Field(ge=1, le=120)] = 20
    total_timeout_s: Annotated[int, Field(ge=1, le=900)] = 300
    max_units_per_step: Annotated[int, Field(ge=1, le=200)] = 40
    max_optimization_rounds: Annotated[int, Field(ge=0, le=3)] = 2
    max_delegation_depth: Literal[1] = 1  # agents never delegate; only the planner assigns work


class PlanStep(BrainModel):
    step_id: StepId
    workflow_step_index: Annotated[int, Field(ge=1, le=20)]
    role_id: RoleId
    capability_id: str | None
    action: NonEmpty
    expected_output: NonEmpty
    gate: str
    depends_on: tuple[str, ...]
    disposition: StepDisposition
    allowed_tools: tuple[str, ...]
    max_attempts: Annotated[int, Field(ge=1, le=3)]
    timeout_s: Annotated[int, Field(ge=1, le=120)]
    max_units: Annotated[int, Field(ge=0, le=200)]
    validation: tuple[str, ...]
    routing: RoutingDecision


class ApprovalRequirement(BrainModel):
    required: Literal[True] = True  # V1 never auto-approves
    level: Literal["sandbox_review", "L4_qualified_human", "verified_prior_approval"]
    approver_role: NonEmpty
    risk: RiskClass
    reasons: tuple[str, ...]


class ExecutionPlan(BrainModel):
    plan_id: NonEmpty
    workflow_id: WorkflowId
    workflow_name: NonEmpty
    registry_sha256: Sha256Hex
    context_version: Sha256Hex
    steps: tuple[PlanStep, ...]
    limits: ExecutionLimits
    approval: ApprovalRequirement
    spend: dict[str, Any]
    plan_sha256: Sha256Hex | None = None

    @model_validator(mode="after")
    def _bounded(self) -> "ExecutionPlan":
        if len(self.steps) > self.limits.max_steps:
            raise ValueError("plan exceeds max_steps")
        return self


# ---- execution ---------------------------------------------------------------------------------
class ResultStatus(str, Enum):  # reference result.schema.json enum
    DRAFT = "DRAFT"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    HELD = "HELD"
    FAILED = "FAILED"
    COMPLETED = "COMPLETED"


class AgentResult(BrainModel):
    task_id: NonEmpty
    tenant_id: NonEmpty
    brand_id: NonEmpty
    property_id: NonEmpty | None  # documented deviation: brand-level scope allowed
    role_id: RoleId
    capability_id: NonEmpty
    status: ResultStatus
    output: dict[str, Any]
    evidence_ids: tuple[str, ...]
    confidence: Annotated[float, Field(ge=0, le=1)] | None
    warnings: tuple[str, ...]
    next_handoff: str | None
    created_at: UtcTimestamp
    lease_fence: Annotated[int, Field(ge=1)]
    idempotency_key: NonEmpty
    worker_id: NonEmpty
    manifest_version: NonEmpty
    context_version: NonEmpty
    workflow_version: NonEmpty
    synthetic: Literal[True] = True


class AgentHandoff(BrainModel):
    handoff_id: NonEmpty
    execution_id: NonEmpty
    correlation_id: NonEmpty
    scope: Scope
    from_step: StepId
    to_step: str | None
    from_role: RoleId
    to_role: str | None
    capability_id: NonEmpty
    payload_sha256: Sha256Hex
    evidence_ids: tuple[str, ...]
    created_at: UtcTimestamp


class ValidationResult(BrainModel):
    valid: bool
    errors: tuple[str, ...] = ()


class PolicyDecision(BrainModel):
    decision: Decision
    policy_id: NonEmpty
    reason: NonEmpty
    details: dict[str, Any] = {}


class FailureClass(str, Enum):
    SCOPE_DENIED = "SCOPE_DENIED"
    POLICY_BLOCKED = "POLICY_BLOCKED"
    POLICY_HOLD = "POLICY_HOLD"
    PLAN_INVALID = "PLAN_INVALID"
    AGENT_NOT_EXECUTABLE = "AGENT_NOT_EXECUTABLE"
    CAPABILITY_UNSUPPORTED = "CAPABILITY_UNSUPPORTED"
    TOOL_DENIED = "TOOL_DENIED"
    SPEND_DENIED = "SPEND_DENIED"
    OUTPUT_INVALID = "OUTPUT_INVALID"
    MISSING_CONTEXT = "MISSING_CONTEXT"
    TIMEOUT = "TIMEOUT"
    TRANSIENT = "TRANSIENT"
    CANCELLED = "CANCELLED"
    INTERNAL = "INTERNAL"


RETRYABLE_FAILURES = frozenset({FailureClass.TRANSIENT, FailureClass.TIMEOUT})


class FailureState(BrainModel):
    failure_class: FailureClass
    step_id: str | None
    message: NonEmpty
    retryable: bool


class ExecutionStatus(str, Enum):
    RECEIVED = "RECEIVED"
    PLANNED = "PLANNED"
    RUNNING = "RUNNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"  # terminal for the Brain: a human decides next
    PREPARED = "PREPARED"  # W14 terminal: schedule intent prepared; NOT published (publishing blocked)
    HELD = "HELD"
    DENIED = "DENIED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


TERMINAL = frozenset({ExecutionStatus.AWAITING_APPROVAL, ExecutionStatus.PREPARED, ExecutionStatus.HELD,
                      ExecutionStatus.DENIED,
                      ExecutionStatus.FAILED, ExecutionStatus.CANCELLED})
ALLOWED_TRANSITIONS: dict[ExecutionStatus, frozenset[ExecutionStatus]] = {
    ExecutionStatus.RECEIVED: frozenset({ExecutionStatus.PLANNED, ExecutionStatus.DENIED, ExecutionStatus.HELD,
                                         ExecutionStatus.FAILED, ExecutionStatus.CANCELLED}),
    ExecutionStatus.PLANNED: frozenset({ExecutionStatus.RUNNING, ExecutionStatus.HELD, ExecutionStatus.FAILED,
                                        ExecutionStatus.CANCELLED}),
    ExecutionStatus.RUNNING: frozenset({ExecutionStatus.AWAITING_APPROVAL, ExecutionStatus.PREPARED,
                                        ExecutionStatus.HELD,
                                        ExecutionStatus.FAILED, ExecutionStatus.DENIED, ExecutionStatus.CANCELLED}),
    **{s: frozenset() for s in TERMINAL},
}


def check_transition(old: ExecutionStatus, new: ExecutionStatus) -> None:
    if new not in ALLOWED_TRANSITIONS[old]:
        raise ValueError(f"illegal execution transition {old.value} -> {new.value}")
