"""Central Brain facade (sandbox V1): prepare -> execute steps -> finalize, plus API views.

The three activity bodies live here; ``workflows/central_brain.py`` runs them under Temporal (the sole
durable scheduler). The API runs the workflow with an in-process worker, the same pattern as the
existing Studio workflow ("sandbox-in-api"). Nothing publishes: the best possible outcome is
AWAITING_APPROVAL with a pending human approval for the exact payload hash.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import wording
from brain_nexus.agents.central_brain.context import ContextEngine, ContextScopeError, for_person, topic_tags
from brain_nexus.agents.central_brain.contracts import (
    ExecutionContext,
    ExecutionLimits,
    ExecutionPlan,
    ExecutionStatus,
    FailureClass,
    NormalizedObjective,
    ObjectiveRequest,
    StepDisposition,
)
from brain_nexus.agents.central_brain.engine import StepEngine, StepFailure, StepRequest
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain import evidence_pipeline, handoff_pipeline, pipeline, policy_pipeline
from brain_nexus.agents.central_brain import prompt_pipeline
from brain_nexus.agents.central_brain import security_pipeline
from brain_nexus.agents.central_brain import factory_pipeline
from brain_nexus.agents.central_brain import thinktank_pipeline
from brain_nexus.agents.central_brain import onboarding_pipeline
from brain_nexus.agents.central_brain import cockpit_pipeline
from brain_nexus.agents.central_brain import recovery_pipeline
from brain_nexus.agents.central_brain import usage_pipeline  # W29
from brain_nexus.agents.central_brain import standard_pipeline
from brain_nexus.agents.central_brain import article_pipeline
from brain_nexus.agents.central_brain import credit_pipeline
from brain_nexus.agents.central_brain import analytics_pipeline
from brain_nexus.agents.central_brain import research_pipeline  # Batch 4 lane E: W02/W03
from brain_nexus.agents.central_brain import guardian_pipeline  # Batch 5 lane E: W27/W28
from brain_nexus.agents.central_brain import b6f_pipeline  # Batch 6 lane F: W13/W15/W31-W34
from brain_nexus.agents.central_brain.planner import Planner, PlanningRefused, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.agents.central_brain.store import BrainStore
from brain_nexus.agents.handoff.repository import HandoffStore
from brain_nexus.config.settings import Settings
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.core import brand_places, engine_change, property_gate, resource_use, role_judgements, step_leases, takeover
from brain_nexus.core.authz import WHOLE_BRAND, Principal, property_in_scope
from brain_nexus.core.contracts import Decision, Scope
from brain_nexus.core.policy import PolicyStore
from brain_nexus.core import role_changes
from brain_nexus.infra.db import Database
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.publishing.calendar import CalendarError, CalendarStore
from brain_nexus.workflows import step_slots

# Review steps that also apply the brand's current versioned policy (W26) to the exact candidate.
POLICY_REVIEW_STEPS = frozenset({("W12", "A43", "C034"), ("W09", "A22", "C039"), ("W10", "A43", "C034"),
                                 ("W08", "A22", "C039")})
DUPLICATE_THRESHOLD = 0.8  # Jaccard over normalized tokens (memory.brand_memory.similarity); advisory only
HELD_FAILURES = {FailureClass.POLICY_HOLD, FailureClass.MISSING_CONTEXT, FailureClass.SPEND_DENIED}
DENIED_FAILURES = {FailureClass.SCOPE_DENIED, FailureClass.POLICY_BLOCKED, FailureClass.TOOL_DENIED,
                   FailureClass.AGENT_NOT_EXECUTABLE, FailureClass.CAPABILITY_UNSUPPORTED}


@lru_cache(maxsize=1)
def default_registry() -> CentralRegistry:
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


# Workflows whose spec exceptions turn a step TIMEOUT into an escalation to a human (HELD), never FAILED
# (W07: "Timeout ... -> escalate/hold; failed agent output not silently ignored"). Single source: skills_recovery.
from brain_nexus.agents.central_brain.skills_recovery import ESCALATE_ON_TIMEOUT  # noqa: E402


def _clock() -> str:
    from brain_nexus.core.contracts import format_utc, utc_now_ms

    return format_utc(utc_now_ms())


def status_for_failure(cls: FailureClass, workflow_id: str | None = None) -> ExecutionStatus:
    """Terminal status for a failure class; workflow-aware where the spec's exceptions say so."""
    if cls is FailureClass.TIMEOUT and workflow_id in ESCALATE_ON_TIMEOUT:
        return ExecutionStatus.HELD
    if cls in HELD_FAILURES:
        return ExecutionStatus.HELD
    if cls in DENIED_FAILURES:
        return ExecutionStatus.DENIED
    if cls is FailureClass.CANCELLED:
        return ExecutionStatus.CANCELLED
    return ExecutionStatus.FAILED


def request_sha256(actor_id: str, req: ObjectiveRequest) -> str:
    # Mission 44: the language and the test mark join the hash only when set (unchanged for every other request)
    drop = {k for k in ("language", "test_run") if getattr(req, k) is None}
    body = {"op": "brain_execution", "actor": actor_id, "request": req.model_dump(mode="json", exclude=drop)}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@dataclass
class CentralBrain:
    db: Database
    settings: Settings
    registry: CentralRegistry = field(default_factory=default_registry)
    limits: ExecutionLimits = field(default_factory=ExecutionLimits)
    worker_id: str = "central-brain-sandbox-in-api"

    @property
    def gateway(self) -> ProviderGateway:
        """With the prices and models in force now (Mission 45): whoever asks, a production, a page or a test order, never works
        with the list this program happened to start with."""
        from brain_nexus.connectors.provider_setup import in_force

        self._gateway = in_force(self._gateway)
        return self._gateway

    @gateway.setter
    def gateway(self, gw: ProviderGateway) -> None:
        self._gateway = gw

    def __post_init__(self) -> None:
        self.gateway = ProviderGateway(self.db, self.settings, worker_id=self.worker_id)
        # Batch 5 integration: local (git-ignored) routes, rates and the OpenAI factory; registration only, the
        # gateway's real-mode gate still refuses every real call (no-op under BN_ENV=test).
        from brain_nexus.connectors.provider_setup import configure_gateway
        configure_gateway(self.gateway)
        self.store = BrainStore(self.db, self.settings)
        self.context_engine = ContextEngine(self.db, settings=self.settings)
        self.planner = Planner(self.registry, self.limits)
        self.engine = StepEngine(self.registry, self.gateway)
        self.step_slots = step_slots.StepSlots(self.db.engine.url)  # Mission 44: parallel steps per client
        self.memory = BrandMemory(self.db)
        self.calendar = CalendarStore(self.db, self.settings)
        self.policy = PolicyStore(self.db, self.settings)
        self.handoffs = HandoffStore(self.db, self.settings)

    # ---- helpers ----------------------------------------------------------------------------------
    def _row(self, tenant_id: str, brand_id: str, execution_id: str, *, events: bool = True) -> dict[str, Any]:
        row = self.store.get(tenant_id, brand_id, execution_id, events=events)
        if row is None:
            raise StepFailure(FailureClass.SCOPE_DENIED, None, "execution not found in this scope")
        return row

    def workflow_capabilities(self, workflow_id: str | None = None) -> list[dict[str, Any]]:
        out = []
        for r, c in sorted(self.registry.impls):
            wfs = self.registry.declared_workflows(r, c)
            if (workflow_id is None or workflow_id in wfs) and self.registry.executable_pair(r, c):
                out.append({"role_id": r, "capability_id": c, "name": self.registry.capabilities[c].name,
                            "workflows": list(wfs)})
        return out

    # ---- activity: prepare ------------------------------------------------------------------------
    def prepare(self, execution_id: str, tenant_id: str, brand_id: str) -> dict[str, Any]:
        row = self._row(tenant_id, brand_id, execution_id)
        status = ExecutionStatus(row["status"])
        if status is not ExecutionStatus.RECEIVED:  # activity retry after a crash: return the stored outcome
            return self._prepared(row)
        role_changes.apply(self.db, self.registry)  # Mission 45: a retired role gets no new work
        req = ObjectiveRequest.model_validate(row["objective"])
        p = Principal(actor_id=row["actor_id"], roles=frozenset({"requester"}),
                      scope=Scope(tenant_id=tenant_id, brand_id=brand_id, property_id=row["property_id"]))
        try:
            _, rows = self.context_engine.resolve_scope(p, req)
            regulated = bool(rows["property"] and rows["property"]["risk_class"] == "REGULATED")
            obj = normalize(req, regulated)
            extra, knowledge = pipeline.extra_context(self, p, req, obj)
            if req.standard_pipeline is not None:  # W06: the entry, its opportunity and passport, the directive
                extra, knowledge = standard_pipeline.w06_context(self, p, req)
            extra = tuple(extra) + (policy_pipeline.policy_context(self, tenant_id, brand_id),)
            if req.article is not None:  # W11: approved knowledge, existing content, the request
                extra = extra + article_pipeline.article_context(self, p, req, row.get("correlation_id"))
            ctx = self.context_engine.assemble(p, req, obj, self.workflow_capabilities(), self.limits.model_dump(),
                                               extra_items=extra, knowledge=knowledge, correlation_id=row.get("correlation_id"))
            plan = self.planner.plan(obj, ctx)
        except ContextScopeError as e:
            row = self.store.transition(tenant_id, brand_id, execution_id, ExecutionStatus.DENIED, reason=e.message,
                                        fields={"failure": {"failure_class": "SCOPE_DENIED", "code": e.code,
                                                            "message": e.message}})
            return self._prepared(row)
        except PlanningRefused as e:
            new = ExecutionStatus.DENIED if e.decision is Decision.DENY else ExecutionStatus.HELD
            fields: dict[str, Any] = {"failure": {"failure_class": "POLICY_BLOCKED" if new is ExecutionStatus.DENIED
                                                  else "POLICY_HOLD", "code": e.code, "message": e.message}}
            if "obj" in locals():
                fields["normalized"] = obj.model_dump(mode="json")
            row = self.store.transition(tenant_id, brand_id, execution_id, new, reason=e.message, fields=fields)
            return self._prepared(row)
        v = validate_plan(plan, self.registry)
        if not v.valid:
            row = self.store.transition(tenant_id, brand_id, execution_id, ExecutionStatus.HELD,
                                        reason="plan failed validation",
                                        fields={"failure": {"failure_class": "PLAN_INVALID", "errors": list(v.errors)}})
            return self._prepared(row)
        row = self.store.transition(  # Mission 46: the routing of every step and the plan are one record, not one each
            tenant_id, brand_id, execution_id, ExecutionStatus.PLANNED,
            reason=f"plan {plan.workflow_id} validated ({len(plan.steps)} steps)",
            fields={"normalized": obj.model_dump(mode="json"), "context": ctx.model_dump(mode="json"),
                    "plan": plan.model_dump(mode="json"), "spec_workflow_id": plan.workflow_id},
            detail={"plan_sha256": plan.plan_sha256, "missing_context": list(ctx.missing)},
            first=[("routing", s.routing.model_dump(mode="json"),
                    {"step_id": s.step_id, "role_id": s.role_id, "capability_id": s.capability_id}) for s in plan.steps])
        return self._prepared(row)

    @staticmethod
    def _prepared(row: dict[str, Any]) -> dict[str, Any]:
        plan = row.get("plan")
        return {"status": row["status"], "plan_sha256": plan.get("plan_sha256") if plan else None,
                "steps": [{"step_id": s["step_id"], "disposition": s["disposition"], "timeout_s": s["timeout_s"],
                           "max_attempts": s["max_attempts"], "depends_on": list(s.get("depends_on") or [])}
                          for s in (plan or {}).get("steps", [])],
                "reason": (row.get("failure") or {}).get("message"),
                "max_parallel": step_slots.max_parallel()}  # Mission 44: stored in the workflow history

    # ---- activity: execute one step ---------------------------------------------------------------
    def build_inputs(self, plan: ExecutionPlan, step_id: str, ctx: ExecutionContext, obj: NormalizedObjective,
                     prior: dict[str, dict[str, Any]], execution_id: str = "") -> dict[str, Any]:
        step = next(s for s in plan.steps if s.step_id == step_id)
        if plan.workflow_id == "W20":  # by step, not by role: A48 and A03 each own two W20 steps
            try:
                return handoff_pipeline.w20_inputs(plan, step, ctx, prior, execution_id)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, "no W20 input builder") from e
        if plan.workflow_id == "W24":  # by step, not by role: A47 owns steps 3 and 5
            try:
                return recovery_pipeline.w24_inputs(plan, step, ctx, prior, execution_id)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, "no W24 input builder") from e
        if plan.workflow_id == "W29":  # by step, not by role: A38 owns steps 1, 2 and 4
            try:
                return usage_pipeline.w29_inputs(plan, step, ctx, prior, execution_id)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, "no W29 input builder") from e
        if plan.workflow_id == "W30":  # by step, not by role: A45 owns steps 2 and 3
            try:
                return credit_pipeline.w30_inputs(plan, step, ctx, prior, execution_id)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, "no W30 input builder") from e
        if plan.workflow_id in ("W16", "W17", "W18"):  # by step: A38/A37/A36/A45 own steps in several of them
            try:
                return analytics_pipeline.step_inputs(plan, step, ctx, prior, execution_id)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, "no analytics input builder") from e
        if plan.workflow_id in ("W02", "W03"):  # Batch 4 lane E: by step (A05 owns W02 steps 2 and 6)
            try:
                return research_pipeline.step_inputs(plan, step, ctx, prior, execution_id)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, "no research input builder") from e
        if plan.workflow_id in ("W27", "W28"):  # Batch 5 lane E: by step (A47/A45 own several steps)
            try:
                return guardian_pipeline.step_inputs(plan, step, ctx, prior, execution_id)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, "no Guardian input builder") from e
        if plan.workflow_id in b6f_pipeline.WORKFLOWS:  # Batch 6 lane F: by step (several roles own 2+ steps)
            try:
                return b6f_pipeline.step_inputs(plan, step, ctx, prior, execution_id)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, "no lane F input builder") from e
        if plan.workflow_id == "W23":  # by step, not by role: A46 owns steps 1 and 5
            try:
                return security_pipeline.w23_inputs(plan, step, ctx, prior, execution_id)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, "no W23 input builder") from e
        inputs = self._build_inputs(plan, step_id, ctx, obj, prior)
        if (plan.workflow_id, step.role_id, step.capability_id) in POLICY_REVIEW_STEPS:
            policy = ctx.get("brand_policy")
            inputs = {**inputs, "platform": obj.platform,
                      "policy_rules": list(((policy.value or {}).get("rules") or []) if policy else [])}
        return inputs

    def _build_inputs(self, plan: ExecutionPlan, step_id: str, ctx: ExecutionContext, obj: NormalizedObjective,
                      prior: dict[str, dict[str, Any]]) -> dict[str, Any]:
        step = next(s for s in plan.steps if s.step_id == step_id)
        by_role = {s.role_id: prior.get(s.step_id) for s in plan.steps}
        knowledge = (ctx.get("topic_knowledge").value or []) if ctx.get("topic_knowledge") else []
        guidelines = (ctx.get("brand_guidelines").value or []) if ctx.get("brand_guidelines") else []
        history = (ctx.get("content_history").value or []) if ctx.get("content_history") else []
        limit = (ctx.get("execution_constraints").value or {}).get("format_limit_chars", 1000)
        financial = obj.intent.domain.startswith("finance.")
        key = (step.role_id, step.capability_id)
        if plan.workflow_id == "W08":  # long-form video: W08 variants of the W09 roles
            return self._w08_inputs(plan, step, key, obj, by_role, knowledge, guidelines, limit, financial)
        if plan.workflow_id == "W10":  # before the W12 branches: A28 C036 / A43 C034 have W10 variants
            return self._w10_inputs(plan, step, key, ctx, obj, by_role, knowledge, guidelines, limit, financial)
        if plan.workflow_id == "W04":  # A42 C046 / A48 C035 also have W26 / W20 variants
            try:
                return evidence_pipeline.w04_inputs(plan, key, ctx, by_role, ctx.scope.brand_id or "")
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, f"no input builder for {key}") from e
        if plan.workflow_id == "W21":  # A40 O40 also has W06 / W18 mappings
            try:
                return prompt_pipeline.w21_inputs(plan, key, ctx, by_role)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, f"no input builder for {key}") from e
        if plan.workflow_id == "W22":  # A45 C045 has W22 as one of its workflows; read-only registry view
            try:
                return factory_pipeline.w22_inputs(plan, key, ctx, by_role, self.registry)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, f"no input builder for {key}") from e
        if plan.workflow_id == "W07":  # A03 O03 / A04 O04 / A18 C022 / A48 C035 have other variants
            try:
                return thinktank_pipeline.w07_inputs(plan, step, ctx, obj, by_role)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, f"no input builder for {key}") from e
        if plan.workflow_id == "W01":  # A46 O46 / A41 O41 / A45 C045 / A48 C035 have other variants
            try:
                return onboarding_pipeline.w01_inputs(plan, step, ctx, obj, by_role)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, f"no input builder for {key}") from e
        if plan.workflow_id == "W19":  # A46 O46 / A38 C048 / A04 O04 / A45 C045 have other variants
            try:
                return cockpit_pipeline.w19_inputs(plan, step, ctx, by_role)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, f"no input builder for {key}") from e
        if plan.workflow_id == "W06":  # before the W12 branches: A14 C018 / A15 C096 / A28 C036 have W06 variants
            try:
                return standard_pipeline.w06_inputs(plan, step, ctx, obj, prior, self.registry.sha256)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, f"no input builder for {key}") from e
        if plan.workflow_id == "W11":  # A15 / A16 / A28 / A41 have other workflow variants
            try:
                return article_pipeline.w11_inputs(plan, step, ctx, obj, by_role)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, f"no input builder for {key}") from e
        if plan.workflow_id == "W26":  # before the W12 branches: A43 C034 / A29 C040 have W26 variants
            try:
                return policy_pipeline.w26_inputs(plan, key, ctx, by_role, ctx.scope.tenant_id)
            except KeyError as e:
                raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, f"no input builder for {key}") from e
        if key == ("A14", "C018"):
            return {"topic": obj.intent.topic, "keywords": list(obj.keywords), "financial": financial,
                    "platform": obj.platform, "history_titles": [h["title"] for h in history if h.get("title")],
                    "knowledge": [{"item_id": k["item_id"], "text": k["content"]} for k in knowledge],
                    "guidelines": [g["content"] for g in guidelines], "max_ideas": 4}
        if key == ("A15", "C096"):
            brief = by_role.get("A14") or {}
            title = next((i["title"] for i in brief.get("ideas", []) if i["idea_id"] == brief.get("selected_idea_id")),
                         obj.intent.topic)
            return {"title": title, "topic": obj.intent.topic, "key_points": brief.get("key_points", []),
                    "tone": [g["content"] for g in guidelines if g["kind"] == "tone"], "platform": obj.platform}
        if key == ("A28", "C036"):
            d = by_role.get("A15") or {}
            return {"body": d.get("body", ""), "sentences": d.get("sentences", []), "platform": obj.platform,
                    "format_limit_chars": limit, "financial": financial,
                    "max_rounds": plan.limits.max_optimization_rounds}
        if key == ("A43", "C034"):
            a = by_role.get("A28") or {}
            author = next(s.role_id for s in plan.steps if s.capability_id == "C096")
            return {"payload": a.get("payload", ""), "payload_sha256": a.get("payload_sha256", ""),
                    "sentences": a.get("sentences", []), "financial": financial,
                    "regulated": plan.approval.level == "L4_qualified_human", "format_limit_chars": limit,
                    "author_role": author, "reviewer_role": step.role_id,
                    "source_refs": {k["item_id"]: k["source_ref"] for k in knowledge}}
        try:
            if plan.workflow_id == "W05":
                return pipeline.w05_inputs(plan, key, ctx, by_role, ctx.scope.brand_id or "")
            if plan.workflow_id == "W14":
                return pipeline.w14_inputs(plan, key, ctx, by_role, ctx.scope.tenant_id)
        except KeyError as e:
            raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, f"no input builder for {key}") from e
        if plan.workflow_id == "W09":
            return self._w09_inputs(plan, step, key, obj, by_role, knowledge, guidelines, limit, financial)
        raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step_id, f"no input builder for {key}")

    @staticmethod
    def _w09_inputs(plan: ExecutionPlan, step: Any, key: tuple[str, str | None], obj: NormalizedObjective,
                    by_role: dict[str, Any], knowledge: list, guidelines: list, limit: int,
                    financial: bool) -> dict[str, Any]:
        """W09 short-video inputs: every value comes from the plan, the context or an earlier step."""
        from brain_nexus.agents.central_brain.skills_video import CAPTION_RULES, SHORTS_PROFILE

        script, board = by_role.get("A15") or {}, by_role.get("A18") or {}
        cut, caps, cover = by_role.get("A19") or {}, by_role.get("A21") or {}, by_role.get("A20") or {}
        meta = by_role.get("A28") or {}
        style = [g["content"] for g in guidelines]
        title = script.get("title") or (obj.intent.topic[:1].upper() + obj.intent.topic[1:] + wording.line(": the basics"))
        if key == ("A15", "C021"):
            return {"title": title, "topic": obj.intent.topic, "financial": financial, "platform": obj.platform,
                    "key_points": [{"item_id": k["item_id"], "text": k["content"]} for k in knowledge[:10]],  # at most 5 are used
                    "max_duration_s": int(SHORTS_PROFILE["max_duration_s"]) - 5}
        if key == ("A18", "C022"):
            return {"title": title, "beats": script.get("beats", []), "brand_style": style, "profile": SHORTS_PROFILE}
        if key == ("A19", "C051"):
            return {"title": title, "shots": board.get("shots", []),
                    "storyboard_sha256": board.get("storyboard_sha256", ""), "profile": SHORTS_PROFILE}
        if key == ("A21", "C031"):
            return {"beats": script.get("beats", []), "shots": board.get("shots", []), "rules": CAPTION_RULES}
        if key == ("A20", "C056"):
            return {"title": title, "topic": obj.intent.topic, "keywords": list(obj.keywords), "brand_style": style,
                    "profile": SHORTS_PROFILE}
        if key == ("A28", "C027"):
            return {"title": title, "topic": obj.intent.topic, "keywords": list(obj.keywords),
                    "beats": script.get("beats", []), "financial": financial, "format_limit_chars": limit,
                    "max_rounds": plan.limits.max_optimization_rounds,
                    "assets": {"storyboard": board.get("storyboard_sha256", ""),
                               "render_manifest": cut.get("manifest_sha256", ""),
                               "captions": caps.get("captions_sha256", ""), "cover": cover.get("cover_sha256", "")}}
        if key == ("A22", "C039"):
            author = next(s.role_id for s in plan.steps if s.capability_id == "C021")
            return {"payload": meta.get("payload", ""), "payload_sha256": meta.get("payload_sha256", ""),
                    "sentences": meta.get("sentences", []), "financial": financial,
                    "regulated": plan.approval.level == "L4_qualified_human", "format_limit_chars": limit,
                    "author_role": author, "reviewer_role": step.role_id,
                    "upstream_checks": {name: out["checks"] for name, out in (
                        ("storyboard", board), ("render", cut), ("captions", caps), ("cover", cover),
                        ("metadata", meta)) if out.get("checks") is not None},
                    "caption_cue_count": len(caps.get("cues", [])),
                    "source_refs": {k["item_id"]: k["source_ref"] for k in knowledge}}
        raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step.step_id, f"no input builder for {key}")

    @staticmethod
    def _w08_inputs(plan: ExecutionPlan, step: Any, key: tuple[str, str | None], obj: NormalizedObjective,
                    by_role: dict[str, Any], knowledge: list, guidelines: list, limit: int,
                    financial: bool) -> dict[str, Any]:
        """W08 long-form inputs: every value comes from the plan, the context or an earlier step."""
        from brain_nexus.agents.central_brain.skills_longform import CHAPTER_RULES, LONGFORM_PROFILE, THUMBNAIL_PROFILE
        from brain_nexus.agents.central_brain.skills_video import CAPTION_RULES

        script, board = by_role.get("A15") or {}, by_role.get("A18") or {}
        cut, caps, cover = by_role.get("A19") or {}, by_role.get("A21") or {}, by_role.get("A20") or {}
        meta = by_role.get("A28") or {}
        style = [g["content"] for g in guidelines]
        topic = obj.intent.topic
        title = script.get("title") or (topic[:1].upper() + topic[1:] + wording.line(": explained"))
        if key == ("A15", "C058"):
            return {"title": title, "topic": topic, "financial": financial, "platform": obj.platform,
                    "points": [{"item_id": k["item_id"], "title": (k.get("title") or k["content"][:60])[:120],
                                "text": k["content"]} for k in knowledge[:10]],
                    "profile": LONGFORM_PROFILE, "chapter_rules": CHAPTER_RULES}
        if key == ("A18", "C022"):
            return {"title": title, "beats": script.get("beats", []), "brand_style": style, "profile": LONGFORM_PROFILE}
        if key == ("A19", "C052"):
            return {"title": title, "shots": board.get("shots", []),
                    "storyboard_sha256": board.get("storyboard_sha256", ""),
                    "chapters": script.get("chapters", []), "profile": LONGFORM_PROFILE}
        if key == ("A21", "C031"):
            return {"beats": script.get("beats", []), "shots": board.get("shots", []), "rules": CAPTION_RULES}
        if key == ("A20", "C056"):
            return {"title": title, "topic": topic, "keywords": list(obj.keywords), "brand_style": style,
                    "profile": THUMBNAIL_PROFILE}
        if key == ("A28", "C027"):
            return {"title": title, "topic": topic, "keywords": list(obj.keywords), "beats": script.get("beats", []),
                    "financial": financial, "format_limit_chars": limit,
                    "max_rounds": plan.limits.max_optimization_rounds,
                    "long_form": True, "chapters": [{"title": c["title"], "start_s": c["start_s"]}
                                                    for c in script.get("chapters", [])],
                    "assets": {"storyboard": board.get("storyboard_sha256", ""),
                               "render_manifest": cut.get("manifest_sha256", ""),
                               "captions": caps.get("captions_sha256", ""), "cover": cover.get("cover_sha256", "")}}
        if key == ("A22", "C039"):
            author = next(s.role_id for s in plan.steps if s.capability_id == "C058")
            return {"payload": meta.get("payload", ""), "payload_sha256": meta.get("payload_sha256", ""),
                    "sentences": meta.get("sentences", []), "financial": financial,
                    "regulated": plan.approval.level == "L4_qualified_human", "format_limit_chars": limit,
                    "author_role": author, "reviewer_role": step.role_id,
                    "upstream_checks": {name: out["checks"] for name, out in (
                        ("storyboard", board), ("render", cut), ("captions", caps), ("cover", cover),
                        ("metadata", meta)) if out.get("checks") is not None},
                    "caption_cue_count": len(caps.get("cues", [])),
                    "source_refs": {k["item_id"]: k["source_ref"] for k in knowledge}}
        raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step.step_id, f"no input builder for {key}")

    @staticmethod
    def _w10_inputs(plan: ExecutionPlan, step: Any, key: tuple[str, str | None], ctx: ExecutionContext,
                    obj: NormalizedObjective, by_role: dict[str, Any], knowledge: list, guidelines: list, limit: int,
                    financial: bool) -> dict[str, Any]:
        """W10 static image / carousel inputs: every value comes from the plan, the context or an earlier step."""
        from brain_nexus.agents.central_brain.skills_creative import graphic_title, profile_for

        profile = profile_for(obj.platform, obj.format)
        if profile is None:
            raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step.step_id,
                              f"no creative profile for {obj.platform}/{obj.format}")
        concept, deck = by_role.get("A18") or {}, by_role.get("A15") or {}
        design, qa, pkg = by_role.get("A20") or {}, by_role.get("A22") or {}, by_role.get("A28") or {}
        topic = obj.intent.topic
        title = concept.get("title") or graphic_title(topic, wording.line(
            ": a visual guide" if obj.format == "carousel" else ": the basics"))
        points = [{"item_id": k["item_id"], "title": (k.get("title") or k["content"][:60])[:120], "text": k["content"]}
                  for k in knowledge[:5]]
        aud = ctx.get("audience")
        if key == ("A18", "C023"):
            return {"title": title, "topic": topic, "platform": obj.platform, "format": obj.format,
                    "profile": profile, "brand_style": [g["content"] for g in guidelines],
                    "point_ids": [p["item_id"] for p in points], "financial": financial,
                    "audience_available": aud is not None and aud.value is not None}
        if key == ("A15", "C026"):
            return {"title": title, "topic": topic, "platform": obj.platform, "format": obj.format,
                    "slide_plan": concept.get("slide_plan", []), "points": points, "financial": financial,
                    "caption_limit_chars": limit}
        if key == ("A20", "C024"):
            return {"title": title, "format": obj.format, "profile": profile, "palette": concept.get("palette", {}),
                    "typography": concept.get("typography", {}), "mood": concept.get("mood", []),
                    "imagery": concept.get("imagery", {}), "slides": deck.get("slides", []),
                    "concept_sha256": concept.get("concept_sha256", ""), "copy_sha256": deck.get("copy_sha256", "")}
        if key == ("A22", "C033"):
            designer = next(s.role_id for s in plan.steps if s.capability_id == "C024")
            return {"profile": profile, "layouts": design.get("layouts", []), "slides": deck.get("slides", []),
                    "assets": design.get("assets", []), "image_prompts": design.get("image_prompts", []),
                    "design_sha256": design.get("design_sha256", ""), "financial": financial,
                    "author_role": designer, "reviewer_role": step.role_id}
        if key == ("A28", "C036"):
            return {"title": title, "platform": obj.platform, "format": obj.format, "profile": profile,
                    "caption": deck.get("caption", ""), "slides": deck.get("slides", []),
                    "assets": design.get("assets", []), "selected_version_id": design.get("selected_version_id", ""),
                    "design_sha256": design.get("design_sha256", ""), "qa_decision": qa.get("decision", "HOLD"),
                    "qa_sha256": qa.get("qa_sha256", ""), "financial": financial, "format_limit_chars": limit,
                    "max_rounds": plan.limits.max_optimization_rounds, "sentences": deck.get("sentences", [])}
        if key == ("A43", "C034"):
            author = next(s.role_id for s in plan.steps if s.capability_id == "C026")
            return {"payload": pkg.get("payload", ""), "payload_sha256": pkg.get("payload_sha256", ""),
                    "caption": pkg.get("caption", ""), "slides": deck.get("slides", []),
                    "assets": design.get("assets", []), "image_prompts": design.get("image_prompts", []),
                    "sentences": pkg.get("sentences", []), "financial": financial,
                    "regulated": plan.approval.level == "L4_qualified_human", "format_limit_chars": limit,
                    "author_role": author, "reviewer_role": step.role_id,
                    "source_refs": {k["item_id"]: k["source_ref"] for k in knowledge},
                    "version_pins": {"concept_sha256": concept.get("concept_sha256", ""),
                                     "copy_sha256": deck.get("copy_sha256", ""),
                                     "design_sha256": design.get("design_sha256", ""),
                                     "qa_sha256": qa.get("qa_sha256", "")}}
        raise StepFailure(FailureClass.CAPABILITY_UNSUPPORTED, step.step_id, f"no input builder for {key}")

    def lease_step(self, execution_id: str, tenant_id: str, brand_id: str, step_id: str, attempt: int) -> None:
        """Mission 45 (K06): this worker holds the step from now on. Recorded once per attempt and worker, also when the
        step then has to wait for a free slot, so a worker that dies between taking and starting it leaves a trace.
        T03: when the worker before left no result, the row names it as lost (``core.step_leases``)."""
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = [dict(r) for r in conn.execute(text(
                "SELECT kind, payload, created_at FROM brain_execution_events WHERE execution_id = CAST(:e AS uuid)"
                " AND step_id = :s AND kind = ANY(:k) ORDER BY seq"),
                {"e": execution_id, "s": step_id, "k": list(step_leases.KINDS)}).mappings()]
            now = datetime.now(timezone.utc)
            before = step_leases.lease(rows, timeout_s=0, run_status="RUNNING", now=now)
            mine = before.state in ("held", "expired") and not before.began and before.taken_at is not None and (
                before.attempt, before.worker_id) == (attempt, self.worker_id)
            if mine and now - before.taken_at < step_leases.RENEW_AFTER:
                return
            said: dict[str, Any] = {"attempt": attempt, "worker_id": self.worker_id, "at": _clock()}
            after = step_leases.lease([*rows, {"kind": "step_leased", "payload": said}], timeout_s=0, run_status="RUNNING", now=now)
            if len(after.lost) > len(before.lost):
                said["lost"] = after.lost[-1]
            self.store.note(conn, execution_id, "step_leased", said, step_id=step_id)

    def execute_step(self, execution_id: str, tenant_id: str, brand_id: str, step_id: str, plan_sha256: str,
                     prior: dict[str, dict[str, Any]], attempt: int, inject: dict | None = None) -> dict[str, Any]:
        row = self._row(tenant_id, brand_id, execution_id, events=False)
        token = wording.LANGUAGE.set((row.get("objective") or {}).get("language"))  # Mission 44: the wording of this step
        try:
            with role_judgements.one_step():  # Mission 45: asked once for the step's record and its model
                return self._execute_step_of(row, execution_id, tenant_id, brand_id, step_id, plan_sha256, prior, attempt,
                                             inject)
        finally:
            wording.LANGUAGE.reset(token)

    def _execute_step_of(self, row: dict[str, Any], execution_id: str, tenant_id: str, brand_id: str, step_id: str,
                         plan_sha256: str, prior: dict[str, dict[str, Any]], attempt: int,
                         inject: dict | None) -> dict[str, Any]:
        started_at = _clock()
        plan = ExecutionPlan.model_validate(row["plan"])
        if plan.plan_sha256 != plan_sha256:
            raise StepFailure(FailureClass.PLAN_INVALID, step_id, "stale plan: digest differs from the workflow's")
        status = ExecutionStatus(row["status"])
        if status is ExecutionStatus.PLANNED:
            try:
                self.store.transition(tenant_id, brand_id, execution_id, ExecutionStatus.RUNNING,
                                      reason="first executable step started")
            except ValueError:  # Mission 44: a step that started at the same time was first
                now = ExecutionStatus(self._row(tenant_id, brand_id, execution_id)["status"])
                if now is not ExecutionStatus.RUNNING:
                    raise StepFailure(FailureClass.POLICY_BLOCKED, step_id, f"execution is {now.value}") from None
        elif status is not ExecutionStatus.RUNNING:
            raise StepFailure(FailureClass.POLICY_BLOCKED, step_id, f"execution is {status.value}")
        ctx = ExecutionContext.model_validate(row["context"])
        obj = NormalizedObjective.model_validate(row["normalized"])
        step = next((s for s in plan.steps if s.step_id == step_id), None)
        if step is None:
            raise StepFailure(FailureClass.PLAN_INVALID, step_id, "unknown step")
        self.store.record(tenant_id, brand_id, execution_id, "step_started",
                          {"attempt": attempt, "at": started_at, "worker_id": self.worker_id},
                          step_id=step_id, role_id=step.role_id, capability_id=step.capability_id)
        inputs = self.build_inputs(plan, step_id, ctx, obj, prior, execution_id)
        scope = Scope(tenant_id=tenant_id, brand_id=brand_id, property_id=row["property_id"])
        meter = resource_use.Meter()  # Mission 45: what the role really used, kept with its step
        try:
            out = self.engine.execute(StepRequest(
                execution_id=execution_id, correlation_id=row["correlation_id"], scope=scope, plan=plan, step=step,
                inputs=inputs, attempt=attempt, worker_id=self.worker_id, inject=(inject or {}).get(step_id)))
        except StepFailure as f:
            times = {"started_at": started_at, "finished_at": _clock()}  # Mission 44: the real times of the attempt
            payload: dict[str, Any] = {"attempt": attempt, "failure": f.failure.model_dump(mode="json"), "use": meter.read(), **times}
            view: dict[str, Any] = {"step_id": step_id, "role_id": step.role_id, "capability_id": step.capability_id,
                                    "status": "FAILED", "attempt": attempt, **times,
                                    "failure": f.failure.model_dump(mode="json")}
            detail = getattr(f, "detail", None)
            if detail:  # Mission 38 lane C: every repair attempt of a held model task, in the step record + audit
                payload["model_task"] = view["model_task"] = detail
            self.store.record(tenant_id, brand_id, execution_id, "step", payload, step_view=view,
                              step_id=step_id, role_id=step.role_id, capability_id=step.capability_id,
                              audit_type="brain.model_task.held" if detail else None)
            raise
        r, use = out.result, meter.read()
        times = {"started_at": started_at, "finished_at": _clock()}
        view = {"step_id": step_id, "role_id": step.role_id, "capability_id": step.capability_id,
                "status": r.status.value, "attempt": attempt, "warnings": list(r.warnings),
                "evidence_ids": list(r.evidence_ids), "tools_used": list(out.tools_used),
                "reservation_id": out.reservation_id, "confidence": r.confidence, "next_handoff": r.next_handoff,
                "output": r.output, "created_at": r.model_dump(mode="json")["created_at"], **times}
        self.store.record(tenant_id, brand_id, execution_id, "step",
                          {"status": r.status.value, "attempt": attempt, "evidence": out.receipt.model_dump(mode="json"),
                           "tools_used": list(out.tools_used), "warnings": list(r.warnings), "use": use, **times},
                          step_view=view, step_id=step_id, role_id=step.role_id, capability_id=step.capability_id,
                          audit_type=f"brain.step.{r.status.value.lower()}",
                          then=("handoff", out.handoff.model_dump(mode="json")))
        return {"status": r.status.value, "output": r.output, "warnings": list(r.warnings),
                "evidence_id": r.evidence_ids[0]}

    # ---- activity: finalize -----------------------------------------------------------------------
    def finalize(self, execution_id: str, tenant_id: str, brand_id: str, status: str, failure: dict | None,
                 outputs: dict[str, dict[str, Any]]) -> dict[str, Any]:
        row = self._row(tenant_id, brand_id, execution_id)
        current = ExecutionStatus(row["status"])
        if current in {ExecutionStatus.AWAITING_APPROVAL, ExecutionStatus.HELD, ExecutionStatus.DENIED,
                       ExecutionStatus.FAILED, ExecutionStatus.CANCELLED, ExecutionStatus.PREPARED}:
            return {"status": current.value, "approval_id": str(row["approval_id"]) if row["approval_id"] else None}
        target = ExecutionStatus(status)
        if target is ExecutionStatus.FAILED:
            target, failure = self._failure_disposition(row, target, failure)
        if target is not ExecutionStatus.AWAITING_APPROVAL:
            new = self.store.transition(tenant_id, brand_id, execution_id, target,
                                        reason=(failure or {}).get("message", target.value), fields={"failure": failure})
            return {"status": new["status"], "approval_id": None}
        plan = ExecutionPlan.model_validate(row["plan"])
        role_out = {s.role_id: outputs[s.step_id] for s in plan.steps if outputs.get(s.step_id) is not None}
        if plan.workflow_id == "W29":  # outputs by step: A38 owns steps 1, 2 and 4
            st, fields, detail = usage_pipeline.finalize_w29(self, row, plan, outputs)
            reason = ("usage and cost DNA evidence recorded; pending human approval (no spend committed)"
                      if st == "AWAITING_APPROVAL" else (fields.get("failure") or {}).get("message", st))
            new = self.store.transition(tenant_id, brand_id, execution_id, ExecutionStatus(st), reason=reason,
                                        fields=fields, detail=detail)
            return {"status": new["status"],
                    "approval_id": str(new["approval_id"]) if new.get("approval_id") else None}
        if plan.workflow_id == "W30":  # outputs by step: A45 owns steps 2 and 3
            st, fields, detail = credit_pipeline.finalize_w30(self, row, plan, outputs)
            reason = ("credit ledger run recorded; pending independent human approval (no price "
                      "activated, nothing billed)") if st == "AWAITING_APPROVAL" else (
                (fields.get("failure") or {}).get("message", st))
            new = self.store.transition(tenant_id, brand_id, execution_id, ExecutionStatus(st), reason=reason,
                                        fields=fields, detail=detail)
            return {"status": new["status"],
                    "approval_id": str(new["approval_id"]) if new.get("approval_id") else None}
        if plan.workflow_id in ("W16", "W17", "W18"):  # analytics: outputs by step; insufficient evidence -> HELD
            st, fields, detail = analytics_pipeline.finalize_analytics(self, row, plan, outputs)
            reason = analytics_pipeline.PENDING_TEXT[plan.workflow_id] if st == "AWAITING_APPROVAL" else \
                (fields.get("failure") or {}).get("message", st)
            new = self.store.transition(tenant_id, brand_id, execution_id, ExecutionStatus(st), reason=reason,
                                        fields=fields, detail=detail)
            return {"status": new["status"],
                    "approval_id": str(new["approval_id"]) if new.get("approval_id") else None}
        if plan.workflow_id in b6f_pipeline.WORKFLOWS:  # Batch 6 lane F: outputs by step; any hold/P0 -> HELD
            st, fields, detail = b6f_pipeline.finalize_b6f(self, row, plan, outputs)
            new_engine = (fields.get("result") or {}).get("engine_change")
            reason = (new_engine or {}).get("text") or b6f_pipeline.PENDING_TEXT[plan.workflow_id] if st == "AWAITING_APPROVAL" else \
                (fields.get("failure") or {}).get("message", st)
            new = self.store.transition(tenant_id, brand_id, execution_id, ExecutionStatus(st), reason=reason,
                                        fields=fields, detail=detail)
            return {"status": new["status"],
                    "approval_id": str(new["approval_id"]) if new.get("approval_id") else None}
        if plan.workflow_id in ("W27", "W28"):  # Batch 5 lane E: Guardian; outputs by step; open P0 -> HELD
            st, fields, detail = guardian_pipeline.finalize_guardian(self, row, plan, outputs)
            reason = guardian_pipeline.PENDING_TEXT[plan.workflow_id] if st == "AWAITING_APPROVAL" else \
                (fields.get("failure") or {}).get("message", st)
            new = self.store.transition(tenant_id, brand_id, execution_id, ExecutionStatus(st), reason=reason,
                                        fields=fields, detail=detail)
            return {"status": new["status"],
                    "approval_id": str(new["approval_id"]) if new.get("approval_id") else None}
        if plan.workflow_id in ("W02", "W03"):  # Batch 4 lane E: research; outputs by step; nothing admissible -> HELD
            st, fields, detail = research_pipeline.finalize_research(self, row, plan, outputs)
            reason = research_pipeline.PENDING_TEXT[plan.workflow_id] if st == "AWAITING_APPROVAL" else \
                (fields.get("failure") or {}).get("message", st)
            new = self.store.transition(tenant_id, brand_id, execution_id, ExecutionStatus(st), reason=reason,
                                        fields=fields, detail=detail)
            return {"status": new["status"],
                    "approval_id": str(new["approval_id"]) if new.get("approval_id") else None}
        if plan.workflow_id in ("W05", "W14", "W26", "W20", "W04", "W21", "W23", "W22", "W07", "W01", "W19", "W24", "W11"):
            if plan.workflow_id == "W01":  # W01 universe and brand onboarding
                st, fields, detail = onboarding_pipeline.finalize_w01(self, row, plan, role_out)
            elif plan.workflow_id == "W20":  # outputs by step: A48 and A03 each own two steps
                st, fields, detail = handoff_pipeline.finalize_w20(self, row, plan, outputs)
            elif plan.workflow_id == "W24":  # outputs by step: A47 owns steps 3 and 5
                st, fields, detail = recovery_pipeline.finalize_w24(self, row, plan, outputs)
            elif plan.workflow_id == "W23":  # outputs by step: A46 owns steps 1 and 5
                st, fields, detail = security_pipeline.finalize_w23(self, row, plan, outputs)
            else:
                fin = {"W05": pipeline.finalize_w05, "W14": pipeline.finalize_w14,
                       "W26": policy_pipeline.finalize_w26, "W04": evidence_pipeline.finalize_w04,
                       "W21": prompt_pipeline.finalize_w21,
                       "W22": factory_pipeline.finalize_w22,
                       "W07": thinktank_pipeline.finalize_w07,
                       "W19": cockpit_pipeline.finalize_w19,
                       "W11": article_pipeline.finalize_w11}[plan.workflow_id]
                st, fields, detail = fin(self, row, plan, role_out)
            pending = {"W26": "policy version applied; pending human confirmation",
                       "W20": "context handoff recorded; pending human acceptance",
                       "W04": "manual evidence snapshot recorded; pending human approval",
                       "W21": "prompt release recorded; pending human approval (never promoted automatically)",
                       "W23": "credential lifecycle plan recorded; pending independent human approval",
                       "W22": "agent factory proposal recorded; pending human approval (nothing activated)",
                       "W07": "think tank decision recorded; pending human approval",
                       "W19": "cockpit reporting view recorded; pending human approval before any client sees it",
                       "W24": "recovery plan and incident report recorded; pending human approval (nothing retried)",
                       "W11": "article specification recorded; pending human approval (website publishing disabled)"}
            pending["W01"] = "onboarding manifests recorded; pending independent human approval (nothing activated)"
            reason = {"AWAITING_APPROVAL": pending.get(plan.workflow_id, "portfolio proposed; pending human approval"),
                      "PREPARED": "schedule prepared (NOT published; publishing blocked)"}.get(
                st, (fields.get("failure") or {}).get("message", st))
            new = self.store.transition(tenant_id, brand_id, execution_id, ExecutionStatus(st), reason=reason,
                                        fields=fields, detail=detail)
            return {"status": new["status"],
                    "approval_id": str(new["approval_id"]) if new.get("approval_id") else None}
        executed = [s for s in plan.steps if s.disposition is StepDisposition.EXECUTE]
        # The candidate is the Platform Adaptation output (W12 C036 / W09 C027); the verdict is the
        # last executed step's (W12 A43 provenance review / W09 A22 creative QA).
        brief, adapted = role_out.get("A14") or {}, role_out.get("A28") or {}
        review = (outputs.get(executed[-1].step_id) if executed else None) or {}
        payload, sha = adapted.get("payload", ""), adapted.get("payload_sha256", "")
        if not payload or review.get("asset_sha256") != sha or review.get("decision") != "HOLD_FOR_HUMAN_APPROVAL":
            new = self.store.transition(tenant_id, brand_id, execution_id, ExecutionStatus.HELD,
                                        reason="final validation failed: reviewed hash or decision mismatch",
                                        fields={"failure": {"failure_class": "OUTPUT_INVALID",
                                                            "message": "final validation failed"}})
            return {"status": new["status"], "approval_id": None}
        title = adapted.get("title") or next(
            (i["title"] for i in brief.get("ideas", []) if i["idea_id"] == brief.get("selected_idea_id")),
            "Central Brain draft")
        approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{execution_id}:{sha}")
        regulated = plan.approval.level == "L4_qualified_human"
        test = bool(row["objective"].get("test_run"))  # Mission 44: a sandbox test of a workflow draft
        with self.db.scoped(tenant_id, brand_id) as conn:
            conn.execute(text(
                "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
                " author_id, risk_class, level, decision, source, synthetic)"
                " VALUES (:a, :t, :b, :p, :s, :h, :au, :r, :l, 'PENDING', 'SYNTHETIC', true)"
                " ON CONFLICT (approval_id) DO NOTHING"),
                {"a": approval_id, "t": tenant_id, "b": brand_id, "p": row["property_id"],
                 "s": f"brain:{execution_id}:{title}"[:500], "h": sha, "au": "agent:A15",
                 "r": "regulated" if regulated else "standard", "l": plan.approval.level})
            if test:  # same transaction: a test never waits in the approvals queue and can never be approved
                takeover.revoke_pending(conn, str(approval_id), "system:test-run",
                                        "TEST_RUN: a draft test is never approved, scheduled or published")
        agent = Principal(actor_id="agent:central-brain", roles=frozenset({"agent"}),
                          scope=Scope(tenant_id=tenant_id, brand_id=brand_id, property_id=row["property_id"]))
        obj = NormalizedObjective.model_validate(row["normalized"])
        # Repetition check against this brand's prior drafts (before recording this one). Advisory only:
        # it is shown to the human reviewer, who decides; it never approves or blocks by itself.
        similar = self.memory.duplicates(agent, brand_id, payload, threshold=DUPLICATE_THRESHOLD)
        findings = list(review.get("findings", []))
        if similar:
            findings.append({"rule": "memory.near_duplicate", "severity": "INFO",
                             "detail": "near-duplicate of prior brand content: " + "; ".join(
                                 f"{s['title']} ({s['similarity']}, {s['review']})" for s in similar[:3])})
            self.store.record(tenant_id, brand_id, execution_id, "memory",
                              {"near_duplicates": similar[:5], "threshold": DUPLICATE_THRESHOLD})
        mem_id = None  # a test leaves no trace in the brand's memory
        if not test:
            mem_id = str(self.memory.record_content(agent, brand_id, title=title, content=payload,
                                                    source_ref=f"brain:{execution_id}:{sha[:16]}",
                                                    tags=topic_tags(obj.keywords)[:8]))
            self.store.record(tenant_id, brand_id, execution_id, "memory",
                              {"memory_item_id": mem_id, "kind": "content_history", "status": "pending_approval",
                               "trust": "quarantined"})
        result = {"title": title, "payload": payload, "payload_sha256": sha, "review_summary": review.get("summary"),
                  "claims": review.get("claims", []), "findings": findings, "similar_prior_content": similar[:5],
                  "approval_level": plan.approval.level, "approver_role": plan.approval.approver_role,
                  "memory_item_id": mem_id, "media": self._media_summary(plan, role_out), "synthetic": True}
        new = self.store.transition(tenant_id, brand_id, execution_id, ExecutionStatus.AWAITING_APPROVAL,
                                    reason=f"pending human approval ({plan.approval.level})",
                                    fields={"approval_id": approval_id, "result": result},
                                    detail={"approval_id": str(approval_id), "asset_sha256": sha})
        return {"status": new["status"], "approval_id": str(approval_id)}

    def _failure_disposition(self, row: dict[str, Any], target: ExecutionStatus,
                             failure: dict | None) -> tuple[ExecutionStatus, dict | None]:
        """Workflow-aware failure disposition (``status_for_failure``): a W07 step TIMEOUT ends HELD with an
        explicit escalation to a human recorded on the execution, instead of FAILED."""
        cls = (failure or {}).get("failure_class")
        wf = row.get("spec_workflow_id")
        if cls not in FailureClass._value2member_map_:
            return target, failure
        held = status_for_failure(FailureClass(cls), wf)
        if held is not ExecutionStatus.HELD:
            return target, failure
        approver = ((row.get("plan") or {}).get("approval") or {}).get("approver_role") or "sandbox_approver"
        escalation = {"escalated_to": "human", "approver_role": approver, "step_id": (failure or {}).get("step_id"),
                      "reason": f"{wf} exception: {cls.lower()} -> escalate/hold; failed agent output is not "
                                "silently ignored", "automatic_retry": False, "status": "PENDING_HUMAN_REVIEW"}
        failure = {**(failure or {}), "escalation": escalation}
        # event kind "approval" (brain_execution_events allows a fixed set): the execution waits for a human
        self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                          {"event": "escalation", **escalation},
                          step_id=escalation["step_id"], audit_type="brain.escalation.recorded")
        return ExecutionStatus.HELD, failure

    @staticmethod
    def _media_summary(plan: ExecutionPlan, role_out: dict[str, Any]) -> dict[str, Any] | None:
        """W08 / W09 / W10: what the human reviewer approves besides the text (specs, not rendered media)."""
        if plan.workflow_id == "W10":
            return CentralBrain._creative_summary(role_out)
        if plan.workflow_id not in ("W09", "W08"):
            return None
        board, cut = role_out.get("A18") or {}, role_out.get("A19") or {}
        caps, cover, meta = role_out.get("A21") or {}, role_out.get("A20") or {}, role_out.get("A28") or {}
        selected = next((v for v in cover.get("variants", []) if v["variant_id"] == cover.get("selected_variant_id")),
                        None)
        if plan.workflow_id == "W08":
            script = role_out.get("A15") or {}
            return {"format": "long-form video 16:9 (manifest only, not rendered)",
                    "profile": board.get("destination_profile"), "duration_s": cut.get("duration_s"),
                    "shots": len(board.get("shots", [])), "render_id": cut.get("render_id"), "rendered": False,
                    "version": cut.get("version"), "chapters": list(cut.get("chapter_markers", [])),
                    "merged_chapters": list(script.get("merged_chapters", [])),
                    "caption_cues": len(caps.get("cues", [])), "srt": caps.get("srt"),
                    "cover_headline": (selected or {}).get("headline"), "hashtags": meta.get("hashtags", []),
                    "assets": meta.get("assets", {}), "synthetic": True}
        return {"format": "vertical short (manifest only, not rendered)", "profile": board.get("destination_profile"),
                "duration_s": cut.get("duration_s"), "shots": len(board.get("shots", [])),
                "render_id": cut.get("render_id"), "rendered": False, "caption_cues": len(caps.get("cues", [])),
                "srt": caps.get("srt"), "cover_headline": (selected or {}).get("headline"),
                "hashtags": meta.get("hashtags", []), "assets": meta.get("assets", {}), "synthetic": True}

    @staticmethod
    def _creative_summary(role_out: dict[str, Any]) -> dict[str, Any]:
        concept, deck = role_out.get("A18") or {}, role_out.get("A15") or {}
        design, qa, pkg = role_out.get("A20") or {}, role_out.get("A22") or {}, role_out.get("A28") or {}
        manifest = pkg.get("manifest") or {}
        typo = concept.get("typography") or {}
        return {"kind": "static_creative", "format": manifest.get("format"),
                "format_note": "specifications only: no image was rendered, generated or exported",
                "profile": manifest.get("profile_id"), "delivery": manifest.get("delivery"),
                "canvas": manifest.get("canvas"), "concept_id": concept.get("concept_id"),
                "palette": concept.get("palette", {}),
                "palette_from_brand": bool((concept.get("brand_consistency") or {}).get("palette_from_brand")),
                "brand_notes": (concept.get("brand_consistency") or {}).get("notes", []),
                "typeface": typo.get("family"), "typeface_license": typo.get("license"),
                "imagery_prohibited": (concept.get("imagery") or {}).get("prohibited", []),
                "slides": [{k: s.get(k) for k in ("slide_no", "role", "index_label", "headline", "body", "footer",
                                                   "alt_text")} for s in deck.get("slides", [])],
                "selected_version": design.get("selected_version_id"),
                "versions": [{k: v.get(k) for k in ("version_id", "label", "background", "min_contrast",
                                                     "contrast_ok")} for v in design.get("versions", [])],
                "image_prompts": [{k: p.get(k) for k in ("prompt_id", "slide_no", "prompt", "status", "executed")}
                                  for p in design.get("image_prompts", [])],
                "assets": [{k: a.get(k) for k in ("slide_no", "file_name", "mime", "width", "height", "spec_sha256",
                                                   "status")} for a in design.get("assets", [])],
                "previews": qa.get("previews", []), "qa_decision": qa.get("decision"),
                "qa_checks": qa.get("checks", {}), "field_availability": pkg.get("field_availability", {}),
                "design_sha256": design.get("design_sha256"), "rendered": False, "synthetic": True}

    # ---- approval feedback (brand memory) ---------------------------------------------------------
    def on_approval_decision(self, p: Principal, approval_id: str, decision: str, note: str | None) -> None:
        row = self.store.find_by_approval(p.scope.tenant_id, p.scope.brand_id, approval_id)
        if row is None or not row.get("result"):
            return
        if row.get("spec_workflow_id") == "W05":
            changed = pipeline.on_portfolio_decision(self, p.actor_id, row, approval_id, decision)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "calendar_entries": changed},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") == "W20":
            out = handoff_pipeline.on_handoff_decision(self, p.actor_id, row, decision)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "handoff": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") == "W04":
            out = evidence_pipeline.on_evidence_decision(row, decision)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "evidence": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") == "W21":
            out = prompt_pipeline.on_prompt_decision(row, decision)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "prompt_release": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") == "W23":
            out = security_pipeline.on_security_decision(row, decision)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "credential": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") == "W22":
            out = factory_pipeline.on_factory_decision(row, decision)
            if factory_pipeline.takes_effect(row):  # Mission 45: figures of this server, a real change of the queue
                out = {"candidate_id": out["candidate_id"], **brand_places.on_decision(self.db, self.settings, row, decision, p.actor_id)}
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "factory": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") == "W07":
            out = thinktank_pipeline.on_think_tank_decision(row, p.actor_id, decision)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "think_tank": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") == "W01":
            out = onboarding_pipeline.on_onboarding_decision(row, p.actor_id, decision)
            if decision == "GO":  # Mission 45: the approved proposal becomes a draft property with regions and rights
                from brain_nexus.core import onboarding_records

                out["records"] = onboarding_records.create(self.db, self.settings, row, p.actor_id)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "onboarding": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") == "W19":
            out = cockpit_pipeline.on_cockpit_decision(row, p.actor_id, decision)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "cockpit": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") == "W29":
            out = usage_pipeline.on_usage_decision(row, p.actor_id, decision)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "usage": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") == "W30":
            out = credit_pipeline.on_credit_decision(row, p.actor_id, decision, self.db)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "credit": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") == "W24":
            out = recovery_pipeline.on_recovery_decision(row, p.actor_id, decision)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "recovery": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") in ("W16", "W17", "W18"):
            out = analytics_pipeline.on_analytics_decision(row, p.actor_id, decision)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "analytics": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") in b6f_pipeline.WORKFLOWS:  # Batch 6 lane F: recorded only
            out = b6f_pipeline.on_b6f_decision(row, p.actor_id, decision)
            if (done := engine_change.on_decision(self.db, self.settings, row, decision, p.actor_id, person=p.human)) is not None:  # Mission 45
                out |= {"engine_change": done, "applied": done["applied"], "recorded_only": not done["applied"]}
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "b6f": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") in ("W27", "W28"):  # Batch 5 lane E: recorded only
            out = guardian_pipeline.on_guardian_decision(row, p.actor_id, decision)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "guardian": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") in ("W02", "W03"):  # Batch 4 lane E: recorded only
            out = research_pipeline.on_research_decision(row, p.actor_id, decision)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "research": out},
                              audit_type="brain.approval.recorded")
            return
        if row.get("spec_workflow_id") == "W26":
            out = policy_pipeline.on_policy_decision(self, p.actor_id, row, decision, note)
            self.store.record(row["tenant_id"], row["brand_id"], str(row["execution_id"]), "approval",
                              {"approval_id": approval_id, "decision": decision, "policy": out},
                              audit_type="brain.approval.recorded")
            return
        pipeline.on_content_decision(self, p.actor_id, row, approval_id, decision)
        brand = row["brand_id"]
        reviewer = Principal(actor_id=p.actor_id, roles=p.roles,
                             scope=Scope(tenant_id=row["tenant_id"], brand_id=brand, property_id=row["property_id"]),
                             human=p.human)
        fid = self.memory.record_feedback(reviewer, brand, content_item=uuid.UUID(row["result"]["memory_item_id"]),
                                          decision="approved" if decision == "GO" else "rejected",
                                          note=note or "", source_ref=f"approval:{approval_id}")
        self.store.record(row["tenant_id"], brand, str(row["execution_id"]), "approval",
                          {"approval_id": approval_id, "decision": decision, "feedback_item_id": str(fid)},
                          audit_type="brain.approval.recorded")

    # ---- integrated pipeline (calendar) --------------------------------------------------------------
    def plan_portfolio(self, p: Principal, brand_id: str, property_id: str | None, params: Any, idem: str,
                       correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W05: opportunity scoring + ideation -> proposed calendar entries pending one human approval."""
        req = ObjectiveRequest(
            objective=f"Plan the content portfolio and calendar from {params.start_date} for {params.horizon_days} days",
            brand_id=brand_id, property_id=property_id, platform="portfolio", channel_id="portfolio",
            format="portfolio", portfolio=params)
        return self.submit(p, req, f"calendar-plan:{idem}", correlation_id)

    def interrupted(self, p: Principal, brand_id: str, entry: dict[str, Any], idempotency_key: str) -> bool:
        """Mission 44: is this the repetition of a drafting request whose caller died? Then the entry is DRAFTING (or its
        finished draft already waits for a person) because of this request, or the execution exists; the request goes on."""
        if entry["status"] not in ("DRAFTING", "AWAITING_APPROVAL"):
            return False
        if self.calendar.started_by(p.scope.tenant_id, brand_id, str(entry["entry_id"]), entry["status"], idempotency_key):
            return True
        if entry["status"] != "DRAFTING":
            return False
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            return conn.execute(text("SELECT 1 FROM brain_executions WHERE tenant_id=:t AND idempotency_key=:k"),
                                {"t": p.scope.tenant_id, "k": idempotency_key}).first() is not None

    def generate_for_entry(self, p: Principal, entry_id: str, idem: str, correlation_id: str) -> dict[str, Any]:
        """W12 (WhatsApp) or W09 (YouTube) for one planned entry, grounded in the entry's knowledge."""
        t, b = p.scope.tenant_id, p.scope.brand_id
        entry = self.calendar.get_entry(t, b, entry_id)
        if entry is None:
            raise CalendarError(404, "NOT_FOUND", "calendar entry not found")
        brand = entry["brand_id"]
        key = f"calendar-generate:{entry_id}:{idem}"
        again = self.interrupted(p, brand, entry, key)
        if entry["status"] not in ("PLANNED", "REJECTED") and not again:
            raise CalendarError(409, "ILLEGAL_TRANSITION", f"entry is {entry['status']}; drafting needs PLANNED or "
                                                           "REJECTED (approve the portfolio first)")
        if not again:
            self.calendar.transition(t, brand, entry_id, "DRAFTING", actor=p.actor_id, reason="drafting requested",
                                     expected_version=entry["version"], correlation_id=correlation_id, request=key)
        req = ObjectiveRequest(
            objective=(f"Topic: {entry['topic']}\n\nCreate educational {entry['platform']} content explaining "
                       f"{entry['topic']}. Angle: {entry['angle'] or 'the basics'}. Category: {entry['category']}."),
            brand_id=brand, property_id=entry["property_id"], platform=entry["platform"],
            channel_id=entry["channel_id"], format=entry["format"], calendar_entry_id=entry_id,
            language=entry.get("language"), test_run=entry.get("test_run") or None)
        try:
            _, view = self.submit(p, req, key, correlation_id)
        except Exception as e:  # noqa: BLE001 - recover the entry; the caller sees the error
            self.calendar.transition(t, brand, entry_id, "PLANNED", actor="central-brain",
                                     reason="drafting failed to start", fields={"last_error": type(e).__name__},
                                     correlation_id=correlation_id)
            raise
        fields = {"content_execution_id": uuid.UUID(view["execution_id"])}
        if entry["status"] == "AWAITING_APPROVAL":
            pass  # the interrupted request had come this far
        elif view["status"] == "AWAITING_APPROVAL" and view.get("approval_id"):
            self.calendar.transition(t, brand, entry_id, "AWAITING_APPROVAL", actor="central-brain",
                                     reason=f"{view['spec_workflow_id']} draft pending human approval",
                                     fields={**fields, "approval_id": uuid.UUID(view["approval_id"]),
                                             "last_error": None}, correlation_id=correlation_id, request=key)
        else:
            msg = ((view.get("failure") or {}).get("message") or view["status"])[:300]
            self.calendar.transition(t, brand, entry_id, "PLANNED", actor="central-brain",
                                     reason=f"drafting ended {view['status']}", fields={**fields, "last_error": msg},
                                     correlation_id=correlation_id)
        return view

    def run_standard_pipeline(self, p: Principal, entry_id: str, idem: str, correlation_id: str) -> dict[str, Any]:
        """W06 for one approved calendar entry (at most one bounded redraft); ends pending a human, never published."""
        return standard_pipeline.run_for_entry(self, p, entry_id, idem, correlation_id)

    def schedule_entry(self, p: Principal, entry_id: str, idem: str, correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W14 scheduling preparation for an APPROVED entry. Never publishes."""
        entry = self.calendar.get_entry(p.scope.tenant_id, p.scope.brand_id, entry_id)
        if entry is None:
            raise CalendarError(404, "NOT_FOUND", "calendar entry not found")
        if entry.get("test_run"):
            raise CalendarError(409, "TEST_RUN", "a test run is never scheduled or published")
        if entry["status"] != "APPROVED":
            raise CalendarError(409, "NOT_APPROVED", f"entry is {entry['status']}; scheduling needs human approval")
        from brain_nexus.agents.central_brain.contracts import ScheduleParams

        req = ObjectiveRequest(objective=f"Prepare the publication schedule for calendar entry {entry_id}",
                               brand_id=entry["brand_id"], property_id=entry["property_id"],
                               platform=entry["platform"], channel_id=entry["channel_id"], format=entry["format"],
                               schedule=ScheduleParams(entry_id=entry_id))
        return self.submit(p, req, f"calendar-schedule:{entry_id}:{idem}", correlation_id)

    def submit_policy_change(self, p: Principal, brand_id: str, params: Any, idem: str,
                             correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W26: version the brand policy and take what it invalidates out of the production path."""
        if not property_in_scope(p, None):  # the new rules hold at once, for every property
            raise ContextScopeError("SCOPE_DENIED", WHOLE_BRAND)
        req = ObjectiveRequest(objective=f"Apply a {params.kind} policy and rights change for brand {brand_id}",
                               brand_id=brand_id, platform="policy", channel_id="policy", format="policy",
                               policy_change=params)
        return self.submit(p, req, f"policy-change:{idem}", correlation_id)

    def submit_context_handoff(self, p: Principal, brand_id: str, params: Any, idem: str,
                               correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W20: Context Passport + authorized envelope + durable task record + receipt for one subject."""
        req = ObjectiveRequest(objective=f"Hand off the context of {params.subject_kind} {params.subject_id} to "
                                         f"{params.target_workflow_id} for brand {brand_id}",
                               brand_id=brand_id, platform="context", channel_id="context", format="context",
                               context_handoff=params)
        return self.submit(p, req, f"context-handoff:{idem}", correlation_id)

    def submit_manual_evidence(self, p: Principal, brand_id: str, platform: str, channel_id: str, params: Any,
                               idem: str, correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W04: permitted manual data fallback for one authorized channel (labelled manual, held for a human)."""
        req = ObjectiveRequest(objective=f"File permitted manual evidence for channel {channel_id} of brand {brand_id}",
                               brand_id=brand_id, platform=platform, channel_id=channel_id, format="evidence",
                               manual_evidence=params)
        return self.submit(p, req, f"manual-evidence:{idem}", correlation_id)

    def submit_prompt_optimization(self, p: Principal, brand_id: str, params: Any, idem: str,
                                   correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W21: challenger -> independent evaluation -> governance -> versioned release, held for a human."""
        req = ObjectiveRequest(objective=f"Optimize the prompt of {params.target_role_id}/{params.target_capability_id}"
                                         f" for brand {brand_id} ({params.trigger})",
                               brand_id=brand_id, platform="prompt", channel_id="prompt", format="prompt",
                               prompt_optimization=params)
        return self.submit(p, req, f"prompt-optimization:{idem}", correlation_id)

    def rollback_prompt_release(self, p: Principal, brand_id: str, execution_id: str, reason: str) -> dict[str, Any]:
        """W21 rollback by a human: quarantine an approved release; the pointer returns to its rollback target."""
        return prompt_pipeline.rollback_release(self, p, brand_id, execution_id, reason)

    def submit_credential_lifecycle(self, p: Principal, brand_id: str, params: Any, idem: str,
                                    correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W23: one credential lifecycle event for one connector (references only; held for a human)."""
        req = ObjectiveRequest(objective=f"Credential lifecycle {params.event} for connector {params.connector_id} "
                                         f"of brand {brand_id}",
                               brand_id=brand_id, platform="security", channel_id="security", format="security",
                               credential_lifecycle=params)
        return self.submit(p, req, f"credential-lifecycle:{idem}", correlation_id)

    def submit_agent_factory(self, p: Principal, brand_id: str, params: Any, idem: str,
                             correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W22: capacity diagnosis + expansion proposal for one role; a proposal pending a human, never activated."""
        req = ObjectiveRequest(objective=f"Assess {params.trigger} for role {params.target_role_id} of brand {brand_id}",
                               brand_id=brand_id, platform="factory", channel_id="factory", format="factory",
                               agent_factory=params)
        return self.submit(p, req, f"agent-factory:{idem}", correlation_id)

    def submit_think_tank(self, p: Principal, brand_id: str, params: Any, idem: str,
                          correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W07: bounded multidisciplinary deliberation -> one proposed decision pending a named human."""
        req = ObjectiveRequest(objective=f"Hold a think tank session for brand {brand_id}: {params.question}"[:2000],
                               brand_id=brand_id, platform="think_tank", channel_id="think_tank", format="decision",
                               think_tank=params)
        return self.submit(p, req, f"think-tank:{idem}", correlation_id)

    def submit_onboarding(self, p: Principal, brand_id: str, params: Any, idem: str,
                          correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W01: universe proposal -> namespace -> policy -> environment -> memory -> launch plan, held for a human."""
        req = ObjectiveRequest(objective=f"Onboard brand {brand_id} into the universe: {params.niche}"[:2000],
                               brand_id=brand_id, platform="onboarding", channel_id="onboarding", format="onboarding",
                               onboarding=params)
        return self.submit(p, req, f"onboarding:{idem}", correlation_id)

    def submit_cockpit_report(self, p: Principal, brand_id: str, params: Any, idem: str,
                              correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W19: scoped measures, decision cards, activity stream and a client reporting view pending a human."""
        req = ObjectiveRequest(objective=f"Prepare the decision cockpit report for brand {brand_id} ({params.trigger})",
                               brand_id=brand_id, platform="cockpit", channel_id="cockpit", format="report",
                               cockpit=params)
        return self.submit(p, req, f"cockpit-report:{idem}", correlation_id)

    def submit_failure_recovery(self, p: Principal, brand_id: str, params: Any, idem: str,
                                correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W24: claim -> checkpoint -> disposition -> reconcile -> resume/rollback plan -> incident, pending a
        named human. Nothing is retried, resumed or published by the run itself."""
        req = ObjectiveRequest(objective=f"Recover from {params.trigger} of execution {params.subject_execution_id} "
                                         f"for brand {brand_id}",
                               brand_id=brand_id, platform="recovery", channel_id="recovery", format="recovery",
                               failure_recovery=params)
        # The run is created together with its DB-enforced failure claim (recovery_claims, one transaction).
        return recovery_pipeline.submit_claimed(self, p, req, f"failure-recovery:{idem}", correlation_id)

    def submit_usage_metering(self, p: Principal, brand_id: str, params: Any, idem: str,
                              correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W29: capture -> versioned rates/INR -> cost DNA -> shared allocation -> invoice reconciliation, pending a
        named human. Nothing is reserved, paid or committed; discrepancies are escalated to the billing owner."""
        req = ObjectiveRequest(objective=f"Meter usage and cost DNA for brand {brand_id} "
                                         f"({params.period_start} to {params.period_end})",
                               brand_id=brand_id, platform="usage", channel_id="usage", format="usage",
                               usage_metering=params)
        return self.submit(p, req, f"usage-metering:{idem}", correlation_id)

    def submit_credit_ledger(self, p: Principal, brand_id: str, params: Any, idem: str,
                             correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W30: price book -> wallet/reservations -> settlement -> privacy and pricing review, pending a named
        human. SYNTHETIC TEST CREDITS ONLY: nothing is billed, collected, invoiced, bought or activated."""
        req = ObjectiveRequest(objective=f"Run the NEXUS credit ledger for brand {brand_id} ({params.trigger})",
                               brand_id=brand_id, platform="credits", channel_id="credits", format="credits",
                               credit_ledger=params)
        return self.submit(p, req, f"credit-ledger:{idem}", correlation_id)

    def submit_article(self, p: Principal, brand_id: str, params: Any, idem: str,
                       correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W11: native article specification -> one package pending a named human; never published."""
        req = ObjectiveRequest(objective=f"Write a native article for brand {brand_id}: {params.title}. "
                                         f"Purpose: {params.purpose}"[:2000],
                               brand_id=brand_id, platform="article", channel_id="article", format="article",
                               article=params)
        return self.submit(p, req, f"article:{idem}", correlation_id)

    def submit_analytics(self, p: Principal, brand_id: str, params: Any, idem: str,
                         correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W16 metric report / W17 attribution report / W18 optimization proposal, each pending a named human.
        Recorded or synthetic evidence only; nothing is fetched, applied or published."""
        what = {"W16": "Collect and verify recorded metrics", "W17": "Report first-party attribution",
                "W18": "Diagnose performance and propose a controlled optimization"}[params.workflow]
        req = ObjectiveRequest(objective=f"{what} for brand {brand_id} ({params.trigger})", brand_id=brand_id,
                               platform="analytics", channel_id="analytics", format=params.workflow.lower(),
                               analytics=params)
        return self.submit(p, req, f"analytics-{params.workflow.lower()}:{idem}", correlation_id)

    # Batch 4 lane E
    def submit_research(self, p: Principal, brand_id: str, params: Any, idem: str,
                        correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W02 historical backfill / W03 live signal queue, each pending a named human. Manual exports or synthetic
        fixtures only, admitted through the source connector gateway (real connectors disabled); nothing published."""
        what = {"W02": "Ingest historical sources and backfill demand", "W03": "Monitor and verify live signals"}[
            params.workflow]
        req = ObjectiveRequest(objective=f"{what} for brand {brand_id} ({params.trigger})", brand_id=brand_id,
                               platform="research", channel_id="research",
                               format=params.variant or params.workflow.lower(),  # Mission 43: a format variant
                               research=params)
        return self.submit(p, req, f"research-{params.workflow.lower()}:{idem}", correlation_id)

    # Batch 5 lane E
    def submit_guardian(self, p: Principal, brand_id: str, params: Any, idem: str,
                        correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W27 continuity / W28 lifecycle evidence, each pending a named human or HELD. Manual or synthetic
        observations and read-only local facts only; nothing probed, restored, recharged, switched or published."""
        what = {"W27": "Check provider errors, billing runway, watchdog, failover and backups",
                "W28": "Check digital assets, endpoints, credentials and capacity"}[params.workflow]
        req = ObjectiveRequest(objective=f"{what} for brand {brand_id} ({params.trigger})", brand_id=brand_id,
                               platform="guardian", channel_id="guardian", format=params.workflow.lower(),
                               guardian=params)
        return self.submit(p, req, f"guardian-{params.workflow.lower()}:{idem}", correlation_id)

    # Batch 6 lane F
    def submit_b6f(self, p: Principal, brand_id: str, params: Any, idem: str,
                   correlation_id: str) -> tuple[bool, dict[str, Any]]:
        """W13/W15/W31-W34 evidence runs, each pending an independent named human or HELD. Caller data only;
        commercial inputs from config (PENDING_OWNER); nothing applied, billed, deployed, released or published."""
        from brain_nexus.agents.central_brain.b6f_params import PLATFORM

        wf, plat = params.workflow, PLATFORM[params.workflow]
        req = ObjectiveRequest(objective=f"{b6f_pipeline.TITLES[wf]} evidence run for brand {brand_id}",
                               brand_id=brand_id, platform=plat, channel_id=plat, format=wf.lower(), b6f=params)
        return self.submit(p, req, f"b6f-{wf.lower()}:{idem}", correlation_id)

    # ---- submit (API) -----------------------------------------------------------------------------
    def submit(self, p: Principal, req: ObjectiveRequest, idempotency_key: str, correlation_id: str,
               inject: dict | None = None) -> tuple[bool, dict[str, Any]]:
        """Idempotent: the same key + same request returns the stored execution without re-running; one that has
        not ended (Mission 44: its caller died, or asked twice) is waited for, never started a second time;
        the same key with a different request raises ``IdempotencyConflict``. Scope is checked before
        anything is stored (``ContextScopeError``)."""
        req = for_person(p, req)
        self.context_engine.resolve_scope(p, req)
        if (function := property_gate.function_of(req)) is not None:  # Mission 45: the switches of the property
            with self.db.scoped(p.scope.tenant_id, req.brand_id) as conn:
                a = property_gate.check(conn, p.scope.tenant_id, req.brand_id, function, req.property_id,
                                        rehearsal=bool(req.test_run))
            if not a.allowed:
                raise ContextScopeError(str(a.code), str(a.message), 409)
        row, created = self.store.create(
            tenant_id=p.scope.tenant_id, brand_id=req.brand_id, property_id=req.property_id, actor_id=p.actor_id,
            correlation_id=correlation_id, idempotency_key=idempotency_key,
            request_sha256=request_sha256(p.actor_id, req), objective=req.model_dump(mode="json"))
        eid = str(row["execution_id"])
        if created:
            self.run(eid, p.scope.tenant_id, req.brand_id, correlation_id, inject)
        elif row["status"] in ("RECEIVED", "PLANNED", "RUNNING"):
            from temporalio.client import WorkflowFailureError

            try:
                self.run(eid, p.scope.tenant_id, req.brand_id, str(row["correlation_id"]), inject)
            except WorkflowFailureError:
                pass  # it ended without a result: the stored execution says what is known
        return created, self.view(self.store.get(p.scope.tenant_id, req.brand_id, eid) or row)

    # ---- run (API) --------------------------------------------------------------------------------
    def run(self, execution_id: str, tenant_id: str, brand_id: str, correlation_id: str,
            inject: dict | None = None) -> dict[str, Any]:
        from contextlib import asynccontextmanager

        from brain_nexus.workflows.central_brain import BrainRunInput, BrainRunResult, CentralBrainWorkflow
        from brain_nexus.workflows.central_brain import build_brain_worker
        from brain_nexus.workflows.dispatch import run_dispatch

        inp = BrainRunInput(execution_id=execution_id, tenant_id=tenant_id, brand_id=brand_id,
                            correlation_id=correlation_id, inject=inject)

        @asynccontextmanager
        async def _inprocess(client, queue: str):
            with ThreadPoolExecutor(max_workers=4) as ex:
                async with build_brain_worker(client, queue, self, ex):
                    yield

        # Mission 37 A2 (I-2): ``central-brain-<execution_id>`` is deterministic per (tenant, idempotency key) because
        # the store creates one execution per key (unique constraint). Dispatch never starts a second run for that id
        # (USE_EXISTING while open, REJECT_DUPLICATE once closed); in queue mode the proto-core worker executes it.
        res: BrainRunResult = run_dispatch(CentralBrainWorkflow.run, inp, workflow_id=f"central-brain-{execution_id}",
                                           result_type=BrainRunResult, inprocess_worker=_inprocess)
        return {"status": res.status, "approval_id": res.approval_id, "reason": res.reason}

    # ---- API view ---------------------------------------------------------------------------------
    def view(self, row: dict[str, Any], include_events: bool = True) -> dict[str, Any]:
        def ts(v: Any) -> str | None:
            from brain_nexus.core.contracts import format_utc

            return format_utc(v) if v is not None else None

        ctx = row.get("context") or {}
        norm = row.get("normalized") or {}
        context_summary = [{"key": i["key"], "status": i["status"], "source": i["source"], "trust": i["trust"],
                            "ref_ids": i.get("ref_ids", [])} for i in ctx.get("items", [])]
        return {
            "execution_id": str(row["execution_id"]), "status": row["status"], "brand_id": row["brand_id"],
            "property_id": row["property_id"], "correlation_id": row["correlation_id"],
            "temporal_workflow_id": row["temporal_workflow_id"], "spec_workflow_id": row["spec_workflow_id"],
            "objective": row["objective"], "intent": norm.get("intent"),
            "sanitization_notes": norm.get("sanitization_notes", []),
            "context": {"context_version": ctx.get("context_version"), "items": context_summary,
                        "missing": ctx.get("missing", []), "policies": ctx.get("policies", [])} if ctx else None,
            "plan": row.get("plan"), "steps": row.get("steps") or [], "result": row.get("result"),
            "failure": row.get("failure"), "approval_id": str(row["approval_id"]) if row["approval_id"] else None,
            "events": [{"seq": e["seq"], "kind": e["kind"], "from_status": e["from_status"],
                        "to_status": e["to_status"], "step_id": e["step_id"], "role_id": e["role_id"],
                        "capability_id": e["capability_id"], "payload": e["payload"],
                        "created_at": ts(e["created_at"])} for e in row.get("events", [])] if include_events else [],
            "created_at": ts(row["created_at"]), "updated_at": ts(row["updated_at"]), "synthetic": True,
        }


# Batch 6 lane C: a format variant (planner.VARIANT_DEFAULTS) receives exactly the inputs its default capability
# would receive; the builders see the default capability ID in the variant's place (author lookups included).
from brain_nexus.agents.central_brain.planner import VARIANT_DEFAULTS as _B6C_VARIANT_DEFAULTS  # noqa: E402

_b6c_build_inputs_before = CentralBrain._build_inputs


def _b6c_build_inputs(self: CentralBrain, plan: ExecutionPlan, step_id: str, ctx: ExecutionContext,
                      obj: NormalizedObjective, prior: dict[str, dict[str, Any]]) -> dict[str, Any]:
    subs = {s.step_id: _B6C_VARIANT_DEFAULTS[(plan.workflow_id, s.capability_id)] for s in plan.steps
            if (plan.workflow_id, s.capability_id) in _B6C_VARIANT_DEFAULTS}
    if subs:
        plan = plan.model_copy(update={"steps": tuple(
            s.model_copy(update={"capability_id": subs[s.step_id]}) if s.step_id in subs else s for s in plan.steps)})
    return _b6c_build_inputs_before(self, plan, step_id, ctx, obj, prior)


CentralBrain._build_inputs = _b6c_build_inputs  # type: ignore[method-assign]


# Batch 7 lane F: the Central Brain reads brand memory intelligence (memory.retrieval). The context engine adds one
# ``memory_evidence`` item for whatsapp/youtube objectives when the brand has relevant memory (absent otherwise, so
# context hashes and step inputs are unchanged for an empty memory). W12/W09/W08 step builders additionally see the
# evidence's claim-support items (human-approved, non-model, non-content chunks only) appended to ``topic_knowledge``
# as ``mem:<chunk_id>`` points, so drafts cite them and the reviewer resolves their provenance. At finalize the draft
# is checked against prior content chunks, recorded as a quarantined model-origin content chunk (PENDING, never
# knowledge) and the result gains a ``memory_evidence`` summary (ids, hashes, usage, duplicates, grounding).
from brain_nexus.agents.central_brain.contracts import ContextItem as _B7FContextItem  # noqa: E402
from brain_nexus.agents.central_brain.contracts import ContextStatus as _B7FContextStatus  # noqa: E402
from brain_nexus.agents.central_brain.contracts import Trust as _B7FTrust  # noqa: E402
from brain_nexus.memory.embeddings import normalize as _b7f_norm  # noqa: E402
from brain_nexus.memory.intelligence import MemoryIntelligence as _B7FMemoryIntelligence  # noqa: E402
from brain_nexus.memory.retrieval import BrainMemoryRetrieval as _B7FRetrieval  # noqa: E402
from brain_nexus.memory.retrieval import claim_points as _b7f_claim_points  # noqa: E402

B7F_WORKFLOWS = frozenset({"W12", "W09", "W08"})
B7F_DRAFT_MODEL_ID = "provider:mock (synthetic sandbox draft)"  # provenance of the sandbox mock provider's output

_b7f_post_init_before = CentralBrain.__post_init__


def _b7f_post_init(self: CentralBrain) -> None:
    _b7f_post_init_before(self)
    self.memory_retrieval = _B7FRetrieval(self.db)
    self.memory_intelligence = _B7FMemoryIntelligence(self.db, self.settings)
    self.context_engine.memory_retrieval = self.memory_retrieval


def b7f_with_memory_knowledge(ctx: ExecutionContext) -> ExecutionContext:
    """``ctx`` with the evidence's claim-support chunks appended to ``topic_knowledge`` (existing items first;
    a chunk whose normalized text equals an existing item is not added twice). Unchanged without evidence."""
    ev = ctx.get("memory_evidence")
    pts = _b7f_claim_points(ev.value if ev else None)
    if not pts:
        return ctx
    tk = ctx.get("topic_knowledge")
    existing = list((tk.value or []) if tk else [])
    seen = {_b7f_norm(k.get("content") or "") for k in existing}
    vals = existing + [p for p in pts if _b7f_norm(p["content"]) not in seen]
    new = _B7FContextItem(key="topic_knowledge", status=_B7FContextStatus.AVAILABLE if vals else
                          _B7FContextStatus.MISSING, value=vals or None,
                          source=(tk.source if tk else "db:memory_items") + "+db:memory_chunks",
                          trust=_B7FTrust.TRUSTED, ref_ids=tuple(k["item_id"] for k in vals))
    items = tuple(new if i.key == "topic_knowledge" else i for i in ctx.items) if tk else ctx.items + (new,)
    return ctx.model_copy(update={"items": items})


_b7f_build_inputs_before = CentralBrain._build_inputs


def _b7f_build_inputs(self: CentralBrain, plan: ExecutionPlan, step_id: str, ctx: ExecutionContext,
                      obj: NormalizedObjective, prior: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if plan.workflow_id in B7F_WORKFLOWS:
        ctx = b7f_with_memory_knowledge(ctx)
    return _b7f_build_inputs_before(self, plan, step_id, ctx, obj, prior)


def b7f_result_summary(ev: dict[str, Any], result: dict[str, Any], draft_duplicates: list[dict[str, Any]],
                       draft_chunk_ids: list[str]) -> dict[str, Any]:
    """What a W12/W09/W08 result shows about the memory it used (ids + hashes; no chunk text)."""
    claims = list(result.get("claims") or [])
    mem_ids = {f"mem:{c}" for c in ev.get("claim_support_ids", [])}
    cited = sorted({s for c in claims for s in (c.get("support") or []) if s in mem_ids})
    material = [c for c in claims if c.get("status") != "NO_MATERIAL_CLAIM"]
    return {
        "version": ev.get("version"), "evidence_sha256": ev.get("evidence_sha256"), "query_sha256": ev.get("query_sha256"),
        "space_id": (ev.get("space") or {}).get("space_id"),
        "items": [{"chunk_id": i["chunk_id"], "content_sha256": i["content_sha256"], "usage": i["usage"],
                   "verification": i["verification"], "domain": i["domain"], "score": i["score"],
                   "origin": i["provenance"]["origin"], "source_ref": i["provenance"]["source_ref"],
                   "verified_financial_knowledge": i["verified_financial_knowledge"]} for i in ev.get("items", [])],
        "claim_support_ids": sorted(mem_ids), "cited_memory_ids": cited,
        "prior_content_duplicates": {"objective": ev.get("prior_content_duplicates", []), "draft": draft_duplicates},
        "learning": ev.get("learning", []), "proposals": ev.get("proposals", []),
        "quality": {**(ev.get("quality") or {}), "material_claims": len(material),
                    "material_claims_citing_memory": sum(1 for c in material
                                                         if set(c.get("support") or []) & mem_ids),
                    "unsupported_claims": sum(1 for c in claims if c.get("status") == "UNSUPPORTED")},
        "draft_memory_chunk_ids": draft_chunk_ids, "draft_memory_state": "PENDING_QUARANTINED_MODEL_ORIGIN",
        "synthetic": True,
    }


_b7f_finalize_before = CentralBrain.finalize


def _b7f_finalize(self: CentralBrain, execution_id: str, tenant_id: str, brand_id: str, status: str,
                  failure: dict | None, outputs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    out = _b7f_finalize_before(self, execution_id, tenant_id, brand_id, status, failure, outputs)
    if out.get("status") != "AWAITING_APPROVAL":
        return out
    row = self._row(tenant_id, brand_id, execution_id)
    if row.get("spec_workflow_id") not in B7F_WORKFLOWS:
        return out
    ev = next((i.get("value") for i in (row.get("context") or {}).get("items", [])
               if i.get("key") == "memory_evidence"), None)
    result = dict(row.get("result") or {})
    if not ev or not result.get("payload") or "memory_evidence" in result:  # no evidence, or already done (retry)
        return out
    agent = Principal(actor_id="agent:central-brain", roles=frozenset({"agent"}),
                      scope=Scope(tenant_id=tenant_id, brand_id=brand_id, property_id=row["property_id"]))
    draft_dups = self.memory_retrieval.similar_content(agent, brand_id, result["payload"])
    obj = NormalizedObjective.model_validate(row["normalized"])
    ing = self.memory_intelligence.ingest(
        agent, brand_id, result["payload"], source_kind="content",
        source_ref=f"brain:{execution_id}:{result.get('payload_sha256', '')[:16]}", origin="model",
        model_id=B7F_DRAFT_MODEL_ID, trusted=False, property_id=row["property_id"],
        domain="financial" if obj.intent.domain.startswith("finance.") else "general",
        tags=tuple(topic_tags(obj.keywords)[:8]))
    summary = b7f_result_summary(ev, result, draft_dups, [str(c) for c in ing.chunk_ids])
    result["memory_evidence"] = summary
    with self.db.scoped(tenant_id, brand_id) as conn:
        conn.execute(text("UPDATE brain_executions SET result=CAST(:r AS jsonb), updated_at=now()"
                          " WHERE execution_id=:e AND status='AWAITING_APPROVAL'"),
                     {"r": json.dumps(result, default=str), "e": row["execution_id"]})
    self.store.record(tenant_id, brand_id, execution_id, "memory",
                      {"memory_evidence_sha256": summary["evidence_sha256"],
                       "claim_support_ids": summary["claim_support_ids"], "cited_memory_ids": summary["cited_memory_ids"],
                       "draft_duplicates": len(draft_dups), "draft_memory_chunk_ids": summary["draft_memory_chunk_ids"]})
    return out


CentralBrain.__post_init__ = _b7f_post_init  # type: ignore[method-assign]
CentralBrain._build_inputs = _b7f_build_inputs  # type: ignore[method-assign]
CentralBrain.finalize = _b7f_finalize  # type: ignore[method-assign]
# end Batch 7 lane F


# Batch 7 lane D: supporting-role annexes (config/routing_proposals.py, PROPOSED, default OFF). After an owner step
# completes, every enabled proposal for that step runs its supporting (role, capability) pairs through
# skills_b7d_routing.run_supporting and records each result as a ``routing`` event. The step's return value, the
# plan, the approval and the final status are unchanged; with BN_ROUTING_PROPOSALS unset nothing runs at all.
from brain_nexus.config.routing_proposals import enabled_proposals as _b7d_enabled  # noqa: E402

_b7d_execute_step_before = CentralBrain.execute_step


def _b7d_execute_step(self: CentralBrain, execution_id: str, tenant_id: str, brand_id: str, step_id: str,
                      plan_sha256: str, prior: dict[str, dict[str, Any]], attempt: int,
                      inject: dict | None = None) -> dict[str, Any]:
    res = _b7d_execute_step_before(self, execution_id, tenant_id, brand_id, step_id, plan_sha256, prior, attempt,
                                   inject)
    if not _b7d_enabled():
        return res
    from brain_nexus.agents.central_brain.skills_b7d_routing import supporting_runs
    row = self._row(tenant_id, brand_id, execution_id)
    plan = ExecutionPlan.model_validate(row["plan"])
    step = next(s for s in plan.steps if s.step_id == step_id)
    ctx = ExecutionContext.model_validate(row["context"])
    for proposal, run in supporting_runs(self.registry, plan.workflow_id, step.workflow_step_index, ctx,
                                         res["status"], res["output"]):
        self.store.record(tenant_id, brand_id, execution_id, "routing",
                          {"routing_proposal": proposal.proposal_id, "proposal_status": proposal.status,
                           "after_step": step_id, "advisory": True, "supporting_run": run},
                          step_id=step_id, role_id=run["role_id"], capability_id=run["capability_id"],
                          audit_type="brain.supporting.recorded")
    return res


CentralBrain.execute_step = _b7d_execute_step  # type: ignore[method-assign]
# Batch 7 lane D: A08 C009 receives C008's W03 step-3 inputs plus a snapshot of the brand's published-content index
# (``CentralBrain.published_index``; default NoPublishedIndex = coverage NONE, so no question is ever reported
# unanswered without an index). Every other step's inputs are unchanged.
from brain_nexus.agents.central_brain.skills_b7d_research import NoPublishedIndex as _B7DNoIndex  # noqa: E402

CentralBrain.published_index = _B7DNoIndex()  # type: ignore[attr-defined]  # class default; tests may override
_b7d_build_inputs_before = CentralBrain.build_inputs


def _b7d_build_inputs(self: CentralBrain, plan: ExecutionPlan, step_id: str, ctx: ExecutionContext,
                      obj: NormalizedObjective, prior: dict[str, dict[str, Any]],
                      execution_id: str = "") -> dict[str, Any]:
    inputs = _b7d_build_inputs_before(self, plan, step_id, ctx, obj, prior, execution_id)
    step = next(s for s in plan.steps if s.step_id == step_id)
    if plan.workflow_id == "W03" and step.capability_id == "C009":
        snap = self.published_index.snapshot(ctx.scope.tenant_id, ctx.scope.brand_id or "")  # type: ignore[attr-defined]
        inputs = {**inputs, "published_index": snap.model_dump(mode="json")}
    if plan.workflow_id in ("W08", "W09") and step.capability_id == "C057":  # C058/C021 inputs + recorded sources
        knowledge = (ctx.get("topic_knowledge").value or []) if ctx.get("topic_knowledge") else []
        inputs = {**inputs, "source_refs": {k["item_id"]: k["source_ref"] for k in knowledge if k.get("source_ref")}}
    return inputs


CentralBrain.build_inputs = _b7d_build_inputs  # type: ignore[method-assign]


# Batch 8 lane B: inputs and result of the claims pipeline (claims_b8b_wiring.WIRED_STEPS). The wired steps also
# receive the run's approved knowledge + retrieval-adapter items (``claims_evidence``), the objective text as data
# (``claims_brief``) and prior brand content similar to the candidate (``prior_content``: memory_items content history
# and memory_chunks content; advisory). At AWAITING_APPROVAL the step's ``claims_pipeline`` report is copied to
# ``result.claims_pipeline`` and a ``policy`` event records its summary. Nothing here approves or relaxes anything.
from brain_nexus.agents.central_brain.claims_b8b_wiring import WIRED_STEPS as _B8B_WIRED  # noqa: E402
from brain_nexus.agents.central_brain.claims_b8b_wiring import evidence_from_context as _b8b_evidence  # noqa: E402
from brain_nexus.agents.central_brain.claims_b8b_wiring import prior_content as _b8b_prior  # noqa: E402

_b8b_build_inputs_before = CentralBrain.build_inputs


def _b8b_build_inputs(self: CentralBrain, plan: ExecutionPlan, step_id: str, ctx: ExecutionContext,
                      obj: NormalizedObjective, prior: dict[str, dict[str, Any]],
                      execution_id: str = "") -> dict[str, Any]:
    inputs = _b8b_build_inputs_before(self, plan, step_id, ctx, obj, prior, execution_id)
    step = next(s for s in plan.steps if s.step_id == step_id)
    if (plan.workflow_id, step.role_id, step.capability_id) not in _B8B_WIRED:
        return inputs
    c = b7f_with_memory_knowledge(ctx) if plan.workflow_id in B7F_WORKFLOWS else ctx
    payload, brand = str(inputs.get("payload") or ""), ctx.scope.brand_id or ""
    agent = Principal(actor_id="agent:central-brain", roles=frozenset({"agent"}), scope=ctx.scope)
    dup_items: list[dict[str, Any]] = []
    dup_chunks: list[dict[str, Any]] = []
    if payload.strip():
        try:
            dup_items = self.memory.duplicates(agent, brand, payload, threshold=DUPLICATE_THRESHOLD)
        except Exception:  # noqa: BLE001 - advisory only; absent rather than failing the review step
            dup_items = []
        try:
            dup_chunks = self.memory_retrieval.similar_content(agent, brand, payload)
        except Exception:  # noqa: BLE001
            dup_chunks = []
    objective = ctx.get("objective")
    return {**inputs, "claims_evidence": _b8b_evidence(c),
            "claims_brief": str(((objective.value or {}).get("text") if objective else "") or "")[:20_000],
            "prior_content": _b8b_prior(dup_items, dup_chunks)}


_b8b_finalize_before = CentralBrain.finalize


def _b8b_finalize(self: CentralBrain, execution_id: str, tenant_id: str, brand_id: str, status: str,
                  failure: dict | None, outputs: dict[str, dict[str, Any]]) -> dict[str, Any]:
    out = _b8b_finalize_before(self, execution_id, tenant_id, brand_id, status, failure, outputs)
    if out.get("status") != "AWAITING_APPROVAL":
        return out
    row = self._row(tenant_id, brand_id, execution_id)
    plan = row.get("plan") or {}
    rep = next(((outputs.get(s["step_id"]) or {}).get("claims_pipeline") for s in plan.get("steps", [])
                if (plan.get("workflow_id"), s.get("role_id"), s.get("capability_id")) in _B8B_WIRED
                and (outputs.get(s["step_id"]) or {}).get("claims_pipeline")), None)
    result = dict(row.get("result") or {})
    if not rep or not result or "claims_pipeline" in result:
        return out
    result["claims_pipeline"] = rep
    with self.db.scoped(tenant_id, brand_id) as conn:
        conn.execute(text("UPDATE brain_executions SET result=CAST(:r AS jsonb), updated_at=now()"
                          " WHERE execution_id=:e AND status='AWAITING_APPROVAL'"),
                     {"r": json.dumps(result, default=str), "e": row["execution_id"]})
    self.store.record(tenant_id, brand_id, execution_id, "policy",
                      {"claims_pipeline_sha256": rep.get("report_sha256"), "mode": rep.get("mode"),
                       "summary": rep.get("summary"), "ai_generated": rep.get("ai_generated"),
                       "requires_human_approval": True})
    return out


CentralBrain.build_inputs = _b8b_build_inputs  # type: ignore[method-assign]
CentralBrain.finalize = _b8b_finalize  # type: ignore[method-assign]
# end Batch 8 lane B

# Batch 8 lane E: a W13/W15 request may name one format variant (``W13Input.variant`` / ``W15Input.variant``); the
# run's format is then that variant, which the planner maps to the variant capability for exactly one step. Without
# a variant the request (format = workflow id) is unchanged.
_b8e_submit_b6f_before = CentralBrain.submit_b6f


def _b8e_submit_b6f(self: CentralBrain, p: Principal, brand_id: str, params: Any, idem: str,
                    correlation_id: str) -> tuple[bool, dict[str, Any]]:
    variant = getattr(params.data(), "variant", None) if params.workflow in ("W13", "W15") else None
    if variant is None:
        return _b8e_submit_b6f_before(self, p, brand_id, params, idem, correlation_id)
    from brain_nexus.agents.central_brain.b6f_params import PLATFORM

    wf, plat = params.workflow, PLATFORM[params.workflow]
    req = ObjectiveRequest(objective=f"{b6f_pipeline.TITLES[wf]} evidence run for brand {brand_id}",
                           brand_id=brand_id, platform=plat, channel_id=plat, format=variant, b6f=params)
    return self.submit(p, req, f"b6f-{wf.lower()}:{idem}", correlation_id)


CentralBrain.submit_b6f = _b8e_submit_b6f  # type: ignore[method-assign]

# Mission 40 recovery S6B: a W17 request may name the format variant ``link_tag_validation``
# (``AnalyticsParams.variant``); the run's format is then that variant, which the planner maps to A36 C122 for step 1
# only. Without a variant the request (format = workflow id) is unchanged.
_s6b_submit_analytics_before = CentralBrain.submit_analytics


def _s6b_submit_analytics(self: CentralBrain, p: Principal, brand_id: str, params: Any, idem: str,
                          correlation_id: str) -> tuple[bool, dict[str, Any]]:
    variant = getattr(params, "variant", None)
    if variant is None:
        return _s6b_submit_analytics_before(self, p, brand_id, params, idem, correlation_id)
    req = ObjectiveRequest(objective=f"Report first-party attribution for brand {brand_id} ({params.trigger})",
                           brand_id=brand_id, platform="analytics", channel_id="analytics", format=variant,
                           analytics=params)
    return self.submit(p, req, f"analytics-{params.workflow.lower()}:{idem}", correlation_id)


CentralBrain.submit_analytics = _s6b_submit_analytics  # type: ignore[method-assign]
# end Mission 40 recovery S6B

# Mission 40 recovery S6A: RC4 creative format variants (planner S6A block, skills_m40r_creative). A variant step
# receives its default capability's inputs (Batch 6 lane C substitution); W10 builders see the variant's base format
# (carousel / static_post: same creative profile); the W08/W09 A22 C033 accessibility review is a review step like
# the C039 inspection it extends (brand policy rules, claims-pipeline inputs and report) and also receives the
# package's caption cues, shots, cut list and visual identity. The reviewer's media summary names the variant step.
from brain_nexus.agents.central_brain.m40r_s6a_formats import BASE_FORMAT as _S6A_BASE_FORMAT  # noqa: E402
from brain_nexus.agents.central_brain.m40r_s6a_formats import variant_steps as _s6a_variant_steps  # noqa: E402
from brain_nexus.agents.central_brain.skills_m40r_creative import A11Y_STEPS as _S6A_A11Y_STEPS  # noqa: E402
from brain_nexus.agents.central_brain.skills_m40r_creative import a11y_extras as _s6a_a11y_extras  # noqa: E402
from brain_nexus.agents.central_brain.skills_m40r_creative import variant_summary as _s6a_variant_summary  # noqa: E402

POLICY_REVIEW_STEPS = POLICY_REVIEW_STEPS | _S6A_A11Y_STEPS  # read at call time by CentralBrain.build_inputs
_B8B_WIRED = _B8B_WIRED | _S6A_A11Y_STEPS  # read at call time by _b8b_build_inputs / _b8b_finalize
_s6a_w10_inputs_before = CentralBrain._w10_inputs
_s6a_media_summary_before = CentralBrain._media_summary
_s6a_build_inputs_before = CentralBrain.build_inputs


def _s6a_w10_inputs(plan: ExecutionPlan, step: Any, key: tuple[str, str | None], ctx: ExecutionContext,
                    obj: NormalizedObjective, by_role: dict[str, Any], knowledge: list, guidelines: list, limit: int,
                    financial: bool) -> dict[str, Any]:
    base = _S6A_BASE_FORMAT.get(obj.format or "")
    if base is not None:
        obj = obj.model_copy(update={"format": base})
    return _s6a_w10_inputs_before(plan, step, key, ctx, obj, by_role, knowledge, guidelines, limit, financial)


def _s6a_media_summary(plan: ExecutionPlan, role_out: dict[str, Any]) -> dict[str, Any] | None:
    out = _s6a_media_summary_before(plan, role_out)
    if out is None:
        return out
    # the base format the run produced: W10's ready package manifest (carousel / static_post); W08/W09 have one
    base = {"W08": "long_video", "W09": "short_video"}.get(plan.workflow_id) or out.get("format")
    steps = _s6a_variant_steps(plan.workflow_id)
    v = next((steps[(s.workflow_step_index, s.capability_id, base)] for s in plan.steps
              if (s.workflow_step_index, s.capability_id, base) in steps), None)
    if v is None:
        return out
    return {**out, "format_variant": _s6a_variant_summary(v, role_out.get(v.role_id) or {})}


def _s6a_build_inputs(self: CentralBrain, plan: ExecutionPlan, step_id: str, ctx: ExecutionContext,
                      obj: NormalizedObjective, prior: dict[str, dict[str, Any]],
                      execution_id: str = "") -> dict[str, Any]:
    inputs = _s6a_build_inputs_before(self, plan, step_id, ctx, obj, prior, execution_id)
    step = next(s for s in plan.steps if s.step_id == step_id)
    if (plan.workflow_id, step.role_id, step.capability_id) in _S6A_A11Y_STEPS:
        by_role = {s.role_id: prior.get(s.step_id) for s in plan.steps}
        inputs = {**inputs, **_s6a_a11y_extras(plan.workflow_id, by_role)}
    return inputs


CentralBrain._w10_inputs = staticmethod(_s6a_w10_inputs)  # type: ignore[method-assign,assignment]
CentralBrain._media_summary = staticmethod(_s6a_media_summary)  # type: ignore[method-assign,assignment]
CentralBrain.build_inputs = _s6a_build_inputs  # type: ignore[method-assign]
# end S6A

# Mission 41 Lane D (operator-approved beyond RC4; OP-08/OP-09): category knowledge in the context, per-execution
# knowledge references (prepare / build_inputs / execute_step wrappers). See agents/central_brain/category_knowledge.py.
from brain_nexus.agents.central_brain.category_knowledge import install as _m41ld_install  # noqa: E402

_m41ld_install(CentralBrain)
# end Mission 41 Lane D

# Mission 41 S7: the remaining RC4 A28 / A38 placements (planner S7 block, m41_s7_formats, skills_m41_s7). A variant
# step receives its default capability's inputs (Batch 6 lane C substitution / the by-step builders) plus facts this run
# already holds, never request text: W08 / W09 step 6 the run's render manifest, captions and destination profile;
# W10 step 5 / W12 step 3 the objective's topic and keywords; W11 step 6 the brief's keywords; W13 step 6 / W17 step 3
# the run's as-of. W10 builders see the variant's base format (carousel / static_post: same creative profile). The
# reviewer's media summary names the variant step (W08 / W09 / W10). The typed endpoints (W04 manual evidence, W11
# articles, W16 / W18 analytics) make the request's ``variant`` the run's format; W17 goes through the S6B wrapper and
# W13 through the Batch 8 lane E wrapper (both already do). Without a variant every request is unchanged.
from brain_nexus.agents.central_brain.m41_s7_formats import BASE_FORMAT as _S7_BASE_FORMAT  # noqa: E402
from brain_nexus.agents.central_brain.m41_s7_formats import S7Variant as _S7Variant  # noqa: E402
from brain_nexus.agents.central_brain.m41_s7_formats import variant_for as _s7_variant_for  # noqa: E402
from brain_nexus.agents.central_brain.m41_s7_formats import variant_steps as _s7_variant_steps  # noqa: E402
from brain_nexus.agents.central_brain.skills_m41_s7 import variant_summary as _s7_variant_summary  # noqa: E402

_s7_w10_inputs_before = CentralBrain._w10_inputs
_s7_media_summary_before = CentralBrain._media_summary
_s7_build_inputs_before = CentralBrain.build_inputs
_s7_submit_manual_evidence_before = CentralBrain.submit_manual_evidence
_s7_submit_article_before = CentralBrain.submit_article
_s7_submit_analytics_before = CentralBrain.submit_analytics
_S7_ANALYTICS_WHAT = {"W16": "Collect and verify recorded metrics",
                      "W18": "Diagnose performance and propose a controlled optimization"}


def _s7_step_variant(plan: ExecutionPlan, step: Any, fmt: str | None) -> _S7Variant | None:
    """The S7 variant this step runs: the run's format names it and the step is its step (else None)."""
    v = _s7_variant_for(fmt)
    if v is None or (plan.workflow_id, step.workflow_step_index, step.capability_id) != (
            v.workflow_id, v.step, v.capability_id):
        return None
    return v


def _s7_extras(v: _S7Variant, plan: ExecutionPlan, ctx: ExecutionContext, obj: NormalizedObjective,
               prior: dict[str, dict[str, Any]]) -> dict[str, Any]:
    by_role = {s.role_id: prior.get(s.step_id) or {} for s in plan.steps}
    if v.capability_id == "C036":  # W08 / W09 step 6: what A19 rendered (manifest only) and A21 captioned
        from brain_nexus.agents.central_brain.skills_longform import LONGFORM_PROFILE
        from brain_nexus.agents.central_brain.skills_video import SHORTS_PROFILE

        cut, caps = by_role.get("A19") or {}, by_role.get("A21") or {}
        return {"render": {k: cut.get(k) for k in ("width", "height", "aspect", "fps", "container", "duration_s",
                                                   "manifest_sha256")},
                "captions": {"captions_sha256": caps.get("captions_sha256"), "language": caps.get("language"),
                             "cue_count": len(caps.get("cues") or [])},
                "profile": dict(LONGFORM_PROFILE if v.workflow_id == "W08" else SHORTS_PROFILE)}
    if v.capability_id == "C027" and v.workflow_id == "W11":  # the brief's approved keywords
        brief = by_role.get("A17") or {}
        return {"primary_keyword": str(brief.get("primary_keyword") or ""),
                "secondary_keywords": [str(k) for k in brief.get("secondary_keywords") or []]}
    if v.capability_id == "C027":  # W10 / W12: the objective's query intent
        return {"topic": obj.intent.topic, "keywords": list(obj.keywords)}
    if v.capability_id == "C048":  # W13 / W17: the run's clock
        item = ctx.get("as_of")
        return {"as_of": str(((item.value or {}) if item is not None else {}).get("utc") or "")}
    return {}


def _s7_build_inputs(self: CentralBrain, plan: ExecutionPlan, step_id: str, ctx: ExecutionContext,
                     obj: NormalizedObjective, prior: dict[str, dict[str, Any]],
                     execution_id: str = "") -> dict[str, Any]:
    inputs = _s7_build_inputs_before(self, plan, step_id, ctx, obj, prior, execution_id)
    step = next(s for s in plan.steps if s.step_id == step_id)
    v = _s7_step_variant(plan, step, obj.format)
    return {**inputs, **_s7_extras(v, plan, ctx, obj, prior)} if v is not None else inputs


def _s7_w10_inputs(plan: ExecutionPlan, step: Any, key: tuple[str, str | None], ctx: ExecutionContext,
                   obj: NormalizedObjective, by_role: dict[str, Any], knowledge: list, guidelines: list, limit: int,
                   financial: bool) -> dict[str, Any]:
    base = _S7_BASE_FORMAT.get(obj.format or "")
    if base is not None:
        obj = obj.model_copy(update={"format": base})
    return _s7_w10_inputs_before(plan, step, key, ctx, obj, by_role, knowledge, guidelines, limit, financial)


def _s7_media_summary(plan: ExecutionPlan, role_out: dict[str, Any]) -> dict[str, Any] | None:
    out = _s7_media_summary_before(plan, role_out)
    if out is None:
        return out
    steps = _s7_variant_steps(plan.workflow_id)
    for s in plan.steps:
        vs = steps.get((s.workflow_step_index, s.capability_id))
        if vs:  # W10: the base format the run produced (ready package manifest) decides which variant ran
            v = next((x for x in vs if x.base_format is None or x.base_format == out.get("format")), vs[0])
            return {**out, "format_variant": _s7_variant_summary(v, role_out.get(v.role_id) or {})}
    return out


def _s7_submit_manual_evidence(self: CentralBrain, p: Principal, brand_id: str, platform: str, channel_id: str,
                               params: Any, idem: str, correlation_id: str) -> tuple[bool, dict[str, Any]]:
    variant = getattr(params, "variant", None)
    if variant is None:
        return _s7_submit_manual_evidence_before(self, p, brand_id, platform, channel_id, params, idem,
                                                 correlation_id)
    req = ObjectiveRequest(objective=f"File permitted manual evidence for channel {channel_id} of brand {brand_id}",
                           brand_id=brand_id, platform=platform, channel_id=channel_id, format=variant,
                           manual_evidence=params)
    return self.submit(p, req, f"manual-evidence:{idem}", correlation_id)


def _s7_submit_article(self: CentralBrain, p: Principal, brand_id: str, params: Any, idem: str,
                       correlation_id: str) -> tuple[bool, dict[str, Any]]:
    variant = getattr(params, "variant", None)
    if variant is None:
        return _s7_submit_article_before(self, p, brand_id, params, idem, correlation_id)
    req = ObjectiveRequest(objective=f"Write a native article for brand {brand_id}: {params.title}. "
                                     f"Purpose: {params.purpose}"[:2000],
                           brand_id=brand_id, platform="article", channel_id="article", format=variant,
                           article=params)
    return self.submit(p, req, f"article:{idem}", correlation_id)


def _s7_submit_analytics(self: CentralBrain, p: Principal, brand_id: str, params: Any, idem: str,
                         correlation_id: str) -> tuple[bool, dict[str, Any]]:
    variant = getattr(params, "variant", None)
    if variant is None or params.workflow not in _S7_ANALYTICS_WHAT:  # W17 (and no variant): unchanged path
        return _s7_submit_analytics_before(self, p, brand_id, params, idem, correlation_id)
    req = ObjectiveRequest(objective=f"{_S7_ANALYTICS_WHAT[params.workflow]} for brand {brand_id} ({params.trigger})",
                           brand_id=brand_id, platform="analytics", channel_id="analytics", format=variant,
                           analytics=params)
    return self.submit(p, req, f"analytics-{params.workflow.lower()}:{idem}", correlation_id)


CentralBrain.build_inputs = _s7_build_inputs  # type: ignore[method-assign]
CentralBrain._w10_inputs = staticmethod(_s7_w10_inputs)  # type: ignore[method-assign,assignment]
CentralBrain._media_summary = staticmethod(_s7_media_summary)  # type: ignore[method-assign,assignment]
CentralBrain.submit_manual_evidence = _s7_submit_manual_evidence  # type: ignore[method-assign]
CentralBrain.submit_article = _s7_submit_article  # type: ignore[method-assign]
CentralBrain.submit_analytics = _s7_submit_analytics  # type: ignore[method-assign]
# end Mission 41 S7
