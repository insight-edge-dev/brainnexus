"""Reusable Central Brain intelligence task layer (Batch 6 lane B, sandbox, pre-T00).

A ``BrainTaskSpec`` is one model-backed task: typed input, strict output schema, versioned trusted template
(``prompt_assembly.BRAIN_TEMPLATES``), output-unit / context / step bounds, deterministic fallback and deterministic
semantic checks. ``run_brain_task`` turns a validated input into a ``ModelTask`` and runs it with
``model_tasks.run_model_task`` (so every provider call goes through ``rt.handle.execute`` -- lane A's
``BudgetedHandle.execute`` -- and nothing else), with:

* the output guard (``guard.guard_output``): authority-bearing fields stripped, authority instructions refused,
  every finding audited (``audit`` sink or ``rt.audit``) and recorded in the provenance;
* user-supplied text passed only as *untrusted evidence* (delimited, neutralised data; never instructions);
* a ``BrainProvenance`` record: task, template id/version/sha, model route (model id or ``"deterministic"``),
  synthetic flag, input and evidence hashes, prompt digest, fallback reason, guard findings.

Handlers (other lanes) call ``run_brain_task(SPEC, inp, rt)``; they do not register new (role, capability) pairs here.
The run's tenant/brand always come from the engine's ``TaskBinding``; a spec cannot set them.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from types import SimpleNamespace
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.agents.central_brain.intelligence.guard import guard_output
from brain_nexus.agents.central_brain.intelligence.mock_answers import SyntheticAnswerHandle
from brain_nexus.agents.central_brain.model_tasks import (
    ModelTask,
    ModelTaskHeld,
    ModelTaskRecord,
    TaskBinding,
    run_model_task,
)
from brain_nexus.agents.central_brain.prompt_assembly import (
    BRAIN_TEMPLATES,
    DEFAULT_MAX_CONTEXT_CHARS,
    TASK_INSTRUCTIONS,
    EvidenceItem,
    neutralise,
    template_ref,
)
from brain_nexus.connectors.provider_types import Complexity, Operation

MAX_BRAIN_OUTPUT_UNITS = 4000
MAX_BRAIN_REPAIRS = 1


def sha256_json(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str,
                                     ensure_ascii=False).encode()).hexdigest()


@dataclass(frozen=True)
class BrainContext:
    """Deterministic, code-supplied context for a task (registry for agent selection; never model-controlled)."""

    tenant_id: str
    brand_id: str | None
    registry: Any = None

    def evidence(self, evidence_id: str, text: str, *, trusted: bool, provenance: str) -> EvidenceItem:
        return EvidenceItem(evidence_id=evidence_id, text=text, trusted=trusted, provenance=provenance,
                            tenant_id=self.tenant_id, brand_id=self.brand_id)


Prepare = Callable[[Any, BrainContext], tuple[dict[str, str | int | bool], tuple[EvidenceItem, ...]]]
Fallback = Callable[[Any, BrainContext], BaseModel]
Checks = Callable[[BaseModel, Any, BrainContext], list[str]]


@dataclass(frozen=True)
class BrainTaskSpec:
    task_kind: str
    title: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    prepare: Prepare            # input -> (deterministic parameters, evidence items)
    fallback: Fallback          # deterministic output (no model)
    checks: Checks = field(default=lambda out, inp, ctx: [])  # deterministic semantic validation
    operation: Operation = Operation.STRUCTURED
    complexity: Complexity = Complexity.STANDARD
    max_output_units: int = 1024
    max_context_chars: int = 8000
    repair_budget: int = 1
    citable: Literal["trusted", "all"] = "all"
    tests: tuple[str, ...] = ()  # "<test module>::<test name>" proving the mock path (model_ready)
    # Mission 38 lane C (owner-authorized bounded repair): "hold" = an answer still invalid after the repairs, an
    # unknown/over-ceiling cost bound, a provider error or a claim-gate finding HOLDs the task (``ModelTaskHeld``);
    # the deterministic fallback never replaces the model answer. "fallback" = the documented advisory behaviour.
    on_invalid: Literal["fallback", "hold"] = "fallback"
    claim_gate: Literal["none", "standard", "financial"] = "none"  # only with on_invalid="hold"

    def __post_init__(self) -> None:
        if self.task_kind not in BRAIN_TEMPLATES or self.task_kind not in TASK_INSTRUCTIONS:
            raise ValueError(f"no versioned trusted template for {self.task_kind!r}")
        if not (1 <= self.max_output_units <= MAX_BRAIN_OUTPUT_UNITS):
            raise ValueError("max_output_units outside the brain bound")
        if not (0 <= self.repair_budget <= MAX_BRAIN_REPAIRS):
            raise ValueError("repair_budget outside the brain bound")
        if not (1000 <= self.max_context_chars <= DEFAULT_MAX_CONTEXT_CHARS):
            raise ValueError("max_context_chars outside the brain bound")
        if self.claim_gate != "none" and self.on_invalid != "hold":
            raise ValueError("claim_gate needs on_invalid='hold'")


class BrainProvenance(BaseModel):
    """Stored with every intelligence output (no prompt text, no model text)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_kind: str
    template_id: str
    template_version: str
    template_sha256: str
    model_route: str          # resolved model id, or "deterministic" when the fallback produced the output
    provider_id: str
    mode: str
    synthetic: bool
    fallback_used: bool
    fallback_reason: str | None
    input_sha256: str
    evidence_sha256: dict[str, str]
    prompt_sha256: str
    attempts: int
    guard_findings: tuple[str, ...]
    live_validated: Literal[False] = False
    # Final mission fm-3-brain: where the accepted output came from (never "provider" for a synthetic answer).
    answer_source: Literal["deterministic_fallback", "mock_synthetic_template", "mock_adapter", "provider"] = (
        "deterministic_fallback")


class BrainTaskResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    output: BaseModel
    provenance: BrainProvenance
    record: ModelTaskRecord


def _rt_role(rt: Any, role_id: str | None, capability_id: str | None) -> tuple[str, str]:
    step = getattr(rt, "step", None)
    r = role_id or getattr(step, "role_id", None)
    c = capability_id or getattr(step, "capability_id", None)
    if not r or not c:
        raise ValueError("the calling (role_id, capability_id) is required (from the step or explicitly)")
    return r, c


def _audit(rt: Any, audit: Callable[[dict], None] | None, event: dict) -> None:
    sink = audit or getattr(rt, "audit", None)
    if callable(sink):
        sink(event)


def run_brain_task(spec: BrainTaskSpec, inp: BaseModel | dict, rt: Any, *, role_id: str | None = None,
                   capability_id: str | None = None, registry: Any = None,
                   audit: Callable[[dict], None] | None = None, mock_answers: bool = True) -> BrainTaskResult:
    """Run one intelligence task on the step runtime ``rt`` (binding + handle from the engine).

    ``mock_answers`` (final mission fm-3-brain): a synthetic answer of the ``mock`` provider is replaced by the task's
    schema-valid synthetic template (``mock_answers.SyntheticAnswerHandle``) so mock runs exercise the real guard /
    validation path; real (non-synthetic) answers are never touched."""
    data = inp if isinstance(inp, spec.input_model) else spec.input_model.model_validate(
        inp.model_dump() if isinstance(inp, BaseModel) else inp)
    binding: TaskBinding | None = getattr(rt, "binding", None)
    tenant, brand = (binding.tenant_id, binding.brand_id) if binding else ("sandbox", None)
    ctx = BrainContext(tenant_id=tenant, brand_id=brand, registry=registry)
    params, evidence = spec.prepare(data, ctx)
    role, cap = _rt_role(rt, role_id, capability_id)
    task = ModelTask(task_kind=spec.task_kind, role_id=role, capability_id=cap, complexity=spec.complexity,
                     operation=spec.operation, output_model=spec.output_model, purpose=task_purpose(spec.task_kind),
                     max_output_units=spec.max_output_units, repair_budget=spec.repair_budget,
                     parameters=params, evidence=evidence, citable=spec.citable, on_invalid=spec.on_invalid,
                     claim_gate=spec.claim_gate)
    bounded = rt
    handle = getattr(rt, "handle", None)
    synth: SyntheticAnswerHandle | None = None
    if mock_answers and handle is not None and callable(getattr(handle, "execute", None)):
        synth = SyntheticAnswerHandle(handle, lambda: spec.fallback(data, ctx).model_dump(mode="json"))
        handle = synth
    if binding is not None:  # context bound: the stricter of the engine's and the spec's
        bounded = SimpleNamespace(
            binding=replace(binding, max_context_chars=min(binding.max_context_chars, spec.max_context_chars)),
            handle=handle, step=getattr(rt, "step", None))
    if binding is not None and getattr(rt, "cancel", None) is not None:
        bounded.cancel = rt.cancel  # Mission 38 lane C: cancellation is checked between repair attempts
    try:
        res = run_model_task(bounded, task, fallback=lambda: spec.fallback(data, ctx), sanitize=guard_output,
                             checks=lambda out: spec.checks(out, data, ctx))
    except ModelTaskHeld as held:  # Mission 38 lane C: every attempt of a held task reaches the audit sink
        _audit(rt, audit, {"event_type": "brain.model_task_held", "task_kind": spec.task_kind, "role_id": role,
                           "capability_id": cap, "run_id": binding.run_id if binding else None,
                           "correlation_id": binding.correlation_id if binding else None, **held.record()})
        raise
    if res.guard_findings:
        _audit(rt, audit, {"event_type": "brain.output_guard", "task_kind": spec.task_kind,
                           "role_id": role, "capability_id": cap,
                           "run_id": binding.run_id if binding else None,
                           "correlation_id": binding.correlation_id if binding else None,
                           "findings": list(res.guard_findings), "fallback_used": res.fallback_used})
    tid, ver, tsha = template_ref(spec.task_kind)
    prov = BrainProvenance(
        task_kind=spec.task_kind, template_id=tid, template_version=ver, template_sha256=tsha,
        model_route=(res.model_id or "unknown") if not res.fallback_used else "deterministic",
        provider_id=res.provider_id, mode=res.mode, synthetic=res.synthetic or res.fallback_used,
        fallback_used=res.fallback_used, fallback_reason=res.fallback_reason,
        input_sha256=sha256_json(data.model_dump(mode="json")),
        evidence_sha256={e.evidence_id: hashlib.sha256(e.text.encode()).hexdigest() for e in evidence},
        prompt_sha256=res.prompt.sha256, attempts=len(res.attempts), guard_findings=res.guard_findings,
        answer_source=("deterministic_fallback" if res.fallback_used else
                       "mock_synthetic_template" if synth is not None and synth.substituted else
                       "mock_adapter" if res.synthetic else "provider"))
    return BrainTaskResult(output=res.output, provenance=prov, record=res.record())


def task_purpose(task_kind: str) -> str | None:
    """Final mission fm-3-brain: the routing purpose of a brain task (``evaluation.TASK_PURPOSE`` plus the claims
    tasks); None for an unknown kind (generic routing). Lazy import: ``evaluation`` imports this module."""
    from brain_nexus.agents.central_brain.intelligence.claims_tasks import CLAIMS_TASK_PURPOSE
    from brain_nexus.agents.central_brain.intelligence.evaluation import TASK_PURPOSE
    from brain_nexus.agents.central_brain.intelligence.company_tasks import COMPANY_TASK_PURPOSE
    from brain_nexus.agents.central_brain.intelligence.release_tasks import RELEASE_TASK_PURPOSE
    from brain_nexus.agents.central_brain.intelligence.review_tasks import REVIEW_TASK_PURPOSE
    from brain_nexus.agents.central_brain.intelligence.script_task import SCRIPT_TASK_PURPOSE

    return {**TASK_PURPOSE, **CLAIMS_TASK_PURPOSE, **SCRIPT_TASK_PURPOSE, **REVIEW_TASK_PURPOSE, **RELEASE_TASK_PURPOSE,
            **COMPANY_TASK_PURPOSE}.get(task_kind)


# ---- helpers shared by task definitions -------------------------------------------------------------------
def clean(text: str, limit: int) -> str:
    """Neutralised, single-line, bounded text for deterministic fallbacks (never raw input)."""
    t = " ".join(neutralise(text).text.split())
    return t[:limit].rstrip() or "(empty)"


def first_sentence(text: str, limit: int = 300) -> str:
    t = clean(text, 2000)
    for sep in (". ", "! ", "? "):
        if sep in t:
            t = t.split(sep, 1)[0] + sep.strip()
            break
    return t[:limit]


# ---- readiness ----------------------------------------------------------------------------------------------
class BrainTaskReadiness(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    task_kind: str
    title: str
    template_id: str
    template_version: str
    operation: str
    complexity: str
    max_output_units: int = Field(ge=1)
    max_context_chars: int = Field(ge=1)
    repair_budget: int = Field(ge=0)
    input_schema: str
    output_schema: str
    fallback: Literal["deterministic"] = "deterministic"
    tests: tuple[str, ...]
    model_ready: bool
    live_validated: Literal[False] = False
    blockers: tuple[str, ...]


LIVE_BLOCKER = ("live validation needs an owner-verified model route, an approved spend limit (real cap is 0) and "
                "an authorized staging run; no real provider call has been made")


def readiness(spec: BrainTaskSpec) -> BrainTaskReadiness:
    tid, ver, _ = template_ref(spec.task_kind)
    try:
        spec.output_model.model_json_schema()
        schema_ok = True
    except Exception:  # noqa: BLE001 - readiness never raises
        schema_ok = False
    ready = schema_ok and spec.task_kind in TASK_INSTRUCTIONS and callable(spec.fallback) and bool(spec.tests)
    return BrainTaskReadiness(
        task_kind=spec.task_kind, title=spec.title, template_id=tid, template_version=ver,
        operation=spec.operation.value, complexity=spec.complexity.value, max_output_units=spec.max_output_units,
        max_context_chars=spec.max_context_chars, repair_budget=spec.repair_budget,
        input_schema=spec.input_model.__name__, output_schema=spec.output_model.__name__, tests=spec.tests,
        model_ready=ready, live_validated=False,
        blockers=(LIVE_BLOCKER,) if ready else ("mock-path tests missing", LIVE_BLOCKER))


__all__ = ["BrainContext", "BrainProvenance", "BrainTaskReadiness", "BrainTaskResult", "BrainTaskSpec",
           "LIVE_BLOCKER", "MAX_BRAIN_OUTPUT_UNITS", "clean", "task_purpose", "first_sentence", "readiness", "run_brain_task",
           "sha256_json"]
