"""Typed model tasks (Batch 5 lane C, sandbox, pre-T00).

A handler that wants model output describes it as a ``ModelTask`` (what kind of task, which output schema, which
evidence from the run's Context Passport, how many output units, how many repair attempts) and calls
``run_model_task(rt, task, fallback=...)``. The task runner:

1. binds the run context **from the engine** (tenant/brand, workflow, step, run id, correlation id, provider and
   mode come from ``TaskBinding``; the handler cannot set them);
2. assembles a deterministic prompt (``prompt_assembly.assemble``: trusted instructions, delimited/neutralised data,
   brand isolation, context size limit with recorded truncation);
3. builds a ``ProviderRequest`` and calls ``handle.execute(request)`` (the budgeted gateway handle bound to the
   step's reservation; lane A). The provider decides nothing about authZ, scope, budget or approval;
4. validates the structured answer against the task's pydantic schema **and** evidence provenance (every
   ``evidence_ids`` field must be non-empty and reference only evidence ids of this task);
5. on an invalid answer, re-asks at most ``repair_budget`` times (default 1, max 2) with our own validation errors,
   each repair a new logical request under the same reservation; never retries a provider error (the gateway owns
   retries and uncertain charges);
6. otherwise falls back to the handler's deterministic output (today's behaviour) with ``fallback_used=True`` and a
   reason — or, for a task with ``on_invalid="hold"`` (Mission 37 lane A1, owner-authorized bounded repair), runs the
   ``connectors.structured_output.run_with_repair`` loop instead: at most ``repair_budget`` (≤ 3) re-asks, every
   attempt's own pre-call cost bound (the gateway's estimate) reserved against what is left of the step/run ceiling
   *before* it is sent (the request still goes through the gateway handle, which re-checks reservation and financial
   claims), and when the answer is still invalid, a bound is unknown or does not fit, a provider error occurs, or a
   charge settles over its bound, the step raises ``ModelTaskHeld`` (a ``PermissionError``: the engine records
   ``POLICY_HOLD`` and the workflow is HELD). The deterministic fallback never replaces model output on that path, and
   model output is never altered to make it pass; every attempt (kind, outcome, reserved/settled cost, problem
   locations) is carried on the exception and in its message;
7. runs the evaluation hooks (pure callables, no LLM judge) and returns a ``ModelTaskResult`` whose ``record()`` is
   stored in the step output (and so in the receipt digest), including usage.

Mission 38 lane C (hold path, sandbox, pre-T00): before **every** attempt's reservation the runner re-checks
cancellation (``rt.cancel`` / Temporal ``activity.is_cancelled``), a halted run handle, the gateway kill switch and
the staging shutdown (status unavailable -> HELD); a ``claim_gate`` ("standard" | "financial"; ``claim_gate.py``)
runs on every schema-valid (also repaired) answer and an unsupported financial claim or a claim citing no approved
evidence under the financial gate is **terminal** (HELD at once, never re-asked); a validator that raises is HELD
(``VALIDATOR_ERROR``) and the loop bound is a hard ``1 + repair_budget``; a duplicate request key is never sent twice;
``style_ids`` name trusted brand-style evidence that conditions the answer but may not be cited as a claim source.
``ModelTaskHeld.record()`` (attempts with request key, reserved/settled µcr, problems; prompt/evidence hashes; claim
gate; guard findings) is stored by ``CentralBrain.execute_step`` in the step event, view and audit
(``brain.model_task.held``); ``ModelTaskCancelled`` maps to ``CANCELLED``. See ``docs/sandbox/M38_CENTRAL_BRAIN.md``.

Mode: ``TaskBinding.mode`` is ``"deterministic"`` unless the engine is configured otherwise; in that mode no
provider request is made at all and the fallback is the output, so mock runs are byte-for-byte unchanged. ``"provider"``
mode is for an authorized staging evaluation once the gateway (lane A), adapter (lane B) and an approved budget
exist; with the zero cap the gateway refuses real calls and the task falls back.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from brain_nexus.agents.central_brain.prompt_assembly import (
    DEFAULT_MAX_CONTEXT_CHARS,
    AssembledPrompt,
    EvidenceItem,
    assemble,
    repair_message,
)
from brain_nexus.connectors import structured_output as so
from brain_nexus.connectors.provider_types import (
    ChargeStatus,
    Complexity,
    Operation,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
)

MAX_REPAIR_BUDGET = 2
# Mission 37 lane A1: a task that HOLDs on exhaustion (``on_invalid="hold"``) may use up to structured_output's hard
# maximum of 3 re-asks; the fallback path keeps its bound of 2.
MAX_HOLD_REPAIR_BUDGET = so.MAX_REPAIRS
TaskMode = Literal["deterministic", "provider"]


class ExecuteHandle(Protocol):
    """What the task runner needs from the gateway handle (lane A ``BudgetedHandle.execute``)."""

    def execute(self, request: ProviderRequest, *, cancel: Any = None) -> ProviderResponse: ...


@dataclass(frozen=True)
class TaskBinding:
    """Run context bound by the engine (deterministic code), never by a handler or a provider."""

    tenant_id: str
    brand_id: str | None
    workflow_id: str
    step_id: str
    run_id: str
    correlation_id: str
    provider_id: str = "mock"
    mode: TaskMode = "deterministic"
    max_context_chars: int = DEFAULT_MAX_CONTEXT_CHARS
    prompts: Any = None  # Mission 45: ``prompt_release.PromptReleases``: the approved prompt version of the brand


class ModelTask(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    task_kind: str = Field(pattern=r"^[a-z_]{1,40}$")
    role_id: str = Field(pattern=r"^A\d{2}$")
    capability_id: str = Field(pattern=r"^(?:C\d{3}|O\d{2})$")
    complexity: Complexity = Complexity.STANDARD
    operation: Literal[Operation.STRUCTURED, Operation.REASONING] = Operation.STRUCTURED
    output_model: type[BaseModel]
    max_output_units: int = Field(default=1024, ge=1, le=200_000)
    repair_budget: int = Field(default=1, ge=0, le=MAX_HOLD_REPAIR_BUDGET)
    # Mission 37 lane A1: what an answer that is still invalid after the repairs does. ``fallback`` (default, unchanged
    # behaviour): the handler's deterministic output. ``hold``: bounded repair with per-attempt reservation, then HOLD.
    on_invalid: Literal["fallback", "hold"] = "fallback"
    parameters: dict[str, str | int | bool] = Field(default_factory=dict)
    evidence: tuple[EvidenceItem, ...] = ()
    # Which evidence a claim may cite: approved/trusted items only (default) or every included item.
    citable: Literal["trusted", "all"] = "trusted"
    # Final mission fm-3-brain: the routing purpose (``model_routing.PURPOSES``), sent as ``options["purpose"]`` so
    # the gateway's route resolver uses the owner-verified purpose route; None = generic (operation, complexity).
    purpose: str | None = Field(default=None, pattern=r"^[a-z_]{1,40}$")
    # Mission 38 lane C: deterministic claim gate on the bounded-repair path (``claim_gate.gate_findings``): "none",
    # "standard" (signals, guarantees, unsupported figures) or "financial" (+ predictions, calls to action,
    # personalised allocation advice). A finding HOLDs at once; it is never re-asked ("repaired") away. On a
    # "financial" task an evidence-provenance failure (a claim without approved evidence) is terminal as well.
    claim_gate: Literal["none", "standard", "financial"] = "none"
    # Mission 38 lane C: trusted style/voice evidence (approved brand tone, guidelines). Sent as approved brand data,
    # never citable as claim support.
    style_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _repair_bound(self) -> ModelTask:
        if self.on_invalid == "fallback" and self.repair_budget > MAX_REPAIR_BUDGET:
            raise ValueError(f"repair_budget above {MAX_REPAIR_BUDGET} needs on_invalid='hold'")
        if self.claim_gate != "none" and self.on_invalid != "hold":
            raise ValueError("claim_gate applies to the bounded-repair path only (on_invalid='hold')")
        ids = {e.evidence_id for e in self.evidence}
        if any(s not in ids for s in self.style_ids):
            raise ValueError("style_ids must name evidence items of this task")
        if any(not e.trusted for e in self.evidence if e.evidence_id in self.style_ids):
            raise ValueError("style evidence must be trusted (approved brand data)")
        return self

    def citable_ids(self, included: tuple[str, ...] | None = None) -> set[str]:
        ok = {e.evidence_id for e in self.evidence if (e.trusted or self.citable == "all")
              and e.evidence_id not in self.style_ids}
        return ok if included is None else ok & set(included)

    @field_validator("output_model")
    @classmethod
    def _schema_model(cls, v: type[BaseModel]) -> type[BaseModel]:
        if not (isinstance(v, type) and issubclass(v, BaseModel)):
            raise ValueError("output_model must be a pydantic model class")
        return v

    def json_schema(self) -> dict[str, Any]:
        return self.output_model.model_json_schema()

    @property
    def schema_name(self) -> str:
        return self.output_model.__name__[:64]


class Claim(BaseModel):
    """A claim-bearing output item: text plus the evidence it relies on (non-empty)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str = Field(min_length=1, max_length=5000)
    evidence_ids: tuple[str, ...] = Field(min_length=1, max_length=10)


class UsageTotal(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    requests: int = 0
    input_units: int | None = 0
    output_units: int | None = 0
    cost_microcredits: int | None = 0
    cost_status: Literal["NONE", "KNOWN", "ESTIMATED", "UNKNOWN"] = "NONE"
    charge_uncertain: bool = False


class EvalRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    passed: bool
    detail: str = ""


class AttemptRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    attempt: int
    kind: Literal["initial", "repair"]
    outcome: Literal["valid", "invalid", "provider_error"]
    detail: str = ""
    # Mission 38 lane C (bounded-repair path; None/empty on the fallback path, where nothing is reserved per attempt):
    # the request's idempotency key, the attempt's own reserved pre-call bound, the settled cost the provider/gateway
    # reported (None = not reported, never 0), and the validator's problem locations/rule ids (never output values).
    request_key: str | None = None
    reserved_microcredits: int | None = None
    settled_microcredits: int | None = None
    problems: tuple[str, ...] = ()
    terminal: bool = False


class ModelTaskRecord(BaseModel):
    """What a step output stores about its model task (no prompt text, no provider payload)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_kind: str
    schema_name: str
    mode: TaskMode
    provider_id: str
    model_id: str | None
    fallback_used: bool
    fallback_reason: str | None
    attempts: tuple[AttemptRecord, ...]
    repairs_used: int
    usage: UsageTotal
    prompt_sha256: str
    # Mission 45: the approved prompt version this request was put together with; ``sent``: a model was asked with it
    prompt_version: dict[str, Any] | None = None
    # Mission 45 (TR08-04): the examples of the role that stood in the request; ``sent``: a model read them
    role_examples: dict[str, Any] | None = None
    # Mission 45: what the call was set to, next to its version and model; older records have none
    settings: dict[str, Any] | None = None
    evidence_ids: tuple[str, ...]
    dropped_evidence: tuple[str, ...]
    truncated_evidence: tuple[str, ...]
    neutralised_evidence: tuple[str, ...]
    approx_prompt_tokens: int
    evals: tuple[EvalRecord, ...]
    synthetic: bool


class ModelTaskResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    task: ModelTask
    output: BaseModel
    fallback_used: bool
    fallback_reason: str | None
    mode: TaskMode
    provider_id: str
    model_id: str | None
    attempts: tuple[AttemptRecord, ...]
    usage: UsageTotal
    prompt: AssembledPrompt
    synthetic: bool
    evals: tuple[EvalRecord, ...] = ()
    # Batch 6 lane B: what the output guard stripped/refused (paths + rule ids only, never output text).
    guard_findings: tuple[str, ...] = ()
    prompt_version: dict[str, Any] | None = None
    role_examples: dict[str, Any] | None = None

    @property
    def repairs_used(self) -> int:
        return sum(1 for a in self.attempts if a.kind == "repair")

    def record(self) -> ModelTaskRecord:
        return ModelTaskRecord(
            task_kind=self.task.task_kind, schema_name=self.task.schema_name, mode=self.mode,
            provider_id=self.provider_id, model_id=self.model_id, fallback_used=self.fallback_used,
            fallback_reason=self.fallback_reason, attempts=self.attempts, repairs_used=self.repairs_used,
            usage=self.usage, prompt_sha256=self.prompt.sha256, prompt_version=self.prompt_version, role_examples=self.role_examples,
            settings={"operation": self.task.operation.value, "complexity": self.task.complexity.value, "max_output_units": self.task.max_output_units,
                      "repair_budget": self.task.repair_budget, "on_invalid": self.task.on_invalid, "claim_gate": self.task.claim_gate},
            evidence_ids=self.prompt.included_ids,
            dropped_evidence=tuple(d.evidence_id for d in self.prompt.dropped if d.action == "dropped"),
            truncated_evidence=tuple(d.evidence_id for d in self.prompt.dropped if d.action == "truncated"),
            neutralised_evidence=tuple(sorted(self.prompt.flags)), approx_prompt_tokens=self.prompt.approx_tokens,
            evals=self.evals, synthetic=self.synthetic)


# ---- validation -----------------------------------------------------------------------------------
def _evidence_refs(obj: Any, path: str = "$") -> list[tuple[str, Any]]:
    """Every ``evidence_ids`` value in a validated output (claim-bearing items), with its path."""
    found: list[tuple[str, Any]] = []
    if isinstance(obj, BaseModel):
        obj = obj.model_dump(mode="python")
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "evidence_ids":
                found.append((f"{path}.{k}", v))
            else:
                found.extend(_evidence_refs(v, f"{path}.{k}"))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            found.extend(_evidence_refs(v, f"{path}[{i}]"))
    return found


def provenance_errors(output: BaseModel, allowed: set[str]) -> list[str]:
    errs = []
    for path, ids in _evidence_refs(output):
        if not ids:
            errs.append(f"{path}: claim has no evidence ids")
        for e in ids or ():
            if e not in allowed:
                errs.append(f"{path}: unknown evidence id (not in this task's evidence)")
    return errs


def _limit(err: Any) -> str:
    """The limit of our own schema that was missed: the provider's schema subset does not carry the length limits, so a
    repair would otherwise ask for something it cannot know (D-57). Never a value of the answer."""
    c = err.get("ctx") or {}
    said = [f"{word} {c[k]}" for k, word in (("min_length", "at least"), ("max_length", "at most"), ("ge", "at least"),
                                             ("le", "at most")) if isinstance(c.get(k), int)]
    unit = " characters" if str(err.get("type")).startswith("string_") else " items" if "length" in str(c) else ""
    return f" ({', '.join(said)}{unit})" if said else ""


def validate_output(task: ModelTask, resp: ProviderResponse, allowed: set[str]) -> tuple[BaseModel | None, list[str]]:
    """Schema + provenance validation. Error strings carry locations/types only (no output values)."""
    data: Any = resp.output_json
    if data is None and resp.output_text is not None:
        try:
            data = json.loads(resp.output_text)
        except ValueError:
            return None, ["$: answer is not valid JSON"]
    if not isinstance(data, dict):
        return None, ["$: answer is not a JSON object"]
    try:
        out = task.output_model.model_validate(data)
    except ValidationError as e:
        return None, [f"{'.'.join(str(x) for x in err['loc']) or '$'}: {err['type']}{_limit(err)}" for err in e.errors()]
    errs = provenance_errors(out, allowed)
    return (None, errs) if errs else (out, [])


# ---- evaluation hooks (pure, deterministic; no LLM judge) ---------------------------------------
EvalHook = Callable[[ModelTask, ModelTaskResult], EvalRecord]


def _eval_schema(task: ModelTask, res: ModelTaskResult) -> EvalRecord:
    try:
        task.output_model.model_validate(res.output.model_dump(mode="json"))
        return EvalRecord(name="schema_valid", passed=True)
    except ValidationError as e:
        return EvalRecord(name="schema_valid", passed=False, detail=f"{e.error_count()} errors")


def _eval_provenance(task: ModelTask, res: ModelTaskResult) -> EvalRecord:
    errs = provenance_errors(res.output, task.citable_ids())
    return EvalRecord(name="provenance_complete", passed=not errs, detail="; ".join(errs[:3]))


def _eval_length(task: ModelTask, res: ModelTaskResult) -> EvalRecord:
    n = len(json.dumps(res.output.model_dump(mode="json"), ensure_ascii=False))
    limit = task.max_output_units * 4  # approx chars per output unit (token); deterministic bound
    return EvalRecord(name="length_within_bound", passed=n <= limit, detail=f"{n} chars <= {limit}")


EVAL_HOOKS: dict[str, EvalHook] = {"schema_valid": _eval_schema, "provenance_complete": _eval_provenance,
                                   "length_within_bound": _eval_length}


def run_evals(task: ModelTask, res: ModelTaskResult, hooks: dict[str, EvalHook] | None = None) -> tuple[EvalRecord, ...]:
    out = []
    for name, hook in sorted((hooks or EVAL_HOOKS).items()):
        try:
            out.append(hook(task, res))
        except Exception as e:  # a broken hook is recorded, never fatal and never "passed"
            out.append(EvalRecord(name=name, passed=False, detail=f"hook error: {type(e).__name__}"))
    return tuple(out)


# ---- runner ---------------------------------------------------------------------------------------
def _add_usage(total: UsageTotal, resp: ProviderResponse | None, err: ProviderError | None) -> UsageTotal:
    d = total.model_dump()
    d["requests"] += 1
    if resp is not None:
        u = resp.usage
        for k, v in (("input_units", u.input_units), ("output_units", u.output_units),
                     ("cost_microcredits", u.cost_microcredits)):
            d[k] = None if d[k] is None or v is None else d[k] + v
        rank = {"NONE": 0, "KNOWN": 1, "ESTIMATED": 2, "UNKNOWN": 3}
        d["cost_status"] = max(d["cost_status"], u.cost_status, key=rank.__getitem__)
    elif err is not None and err.charge is not ChargeStatus.NONE:
        d["cost_microcredits"], d["cost_status"], d["charge_uncertain"] = None, "UNKNOWN", True
    return UsageTotal(**d)


def _key(binding: TaskBinding, task: ModelTask, attempt: int) -> str:
    base = f"{binding.run_id}:{binding.step_id}:{task.task_kind}"
    return base if attempt == 0 else f"{base}:repair{attempt}"


def _deterministic(task: ModelTask, binding: TaskBinding | None, prompt: AssembledPrompt, out: BaseModel,
                   reason: str, attempts: tuple[AttemptRecord, ...] = (), usage: UsageTotal | None = None,
                   model_id: str | None = None, synthetic: bool = True,
                   hooks: dict[str, EvalHook] | None = None) -> ModelTaskResult:
    res = ModelTaskResult(task=task, output=out, fallback_used=True, fallback_reason=reason,
                          mode=binding.mode if binding else "deterministic",
                          provider_id=binding.provider_id if binding else "none", model_id=model_id,
                          attempts=attempts, usage=usage or UsageTotal(), prompt=prompt, synthetic=synthetic)
    return res.model_copy(update={"evals": run_evals(task, res, hooks)})


# Batch 6 lane B: optional output guard + semantic checks (additive; default None = Batch 5 behaviour).
# ``sanitize(raw_json) -> (cleaned_json | None, findings)``: strips authority-bearing fields before schema validation;
# ``None`` refuses the answer. ``checks(output) -> errors``: deterministic semantic validation after the schema.
OutputSanitizer = Callable[[Any], tuple[Any, list[str]]]
OutputChecks = Callable[[BaseModel], list[str]]


# ---- Mission 37 lane A1 / Mission 38 lane C: bounded structured-output repair that HOLDs ------------------------
class ModelTaskHeld(PermissionError):
    """A model task stopped HELD (``on_invalid="hold"``). Subclasses ``PermissionError`` so the step engine records
    ``POLICY_HOLD`` and the workflow is HELD (``service.HELD_FAILURES``). Carries every attempt; no output text.

    Mission 38 lane C: also carries the provenance of the task (prompt digest, evidence ids and their sha256) so the
    step record of a held task can be audited without the exception."""

    status = "HELD"

    def __init__(self, reason: str, attempts: tuple[AttemptRecord, ...], usage: UsageTotal,
                 outcome: so.StructuredOutcome | None = None, task_kind: str = "", model_id: str | None = None,
                 provenance: dict[str, Any] | None = None):
        self.reason, self.attempts, self.usage, self.outcome = reason, attempts, usage, outcome
        self.task_kind, self.model_id = task_kind, model_id
        self.provenance = dict(provenance or {})
        summary = ", ".join(f"{a.attempt}:{a.kind}:{a.outcome}" for a in attempts) or "none sent"
        super().__init__(f"MODEL_TASK_{self.status} {task_kind}: {reason} [attempts {summary}]"[:480])

    def record(self) -> dict[str, Any]:
        """Audit/provenance view of the held task (attempt kinds, outcomes, costs, problem locations)."""
        o = self.outcome
        return {"task_kind": self.task_kind, "status": self.status, "reason": self.reason, "model_id": self.model_id,
                "attempts": [a.model_dump() for a in self.attempts], "usage": self.usage.model_dump(),
                "reserved_total_microcredits": o.reserved_total_microcredits if o else sum(
                    a.reserved_microcredits or 0 for a in self.attempts),
                "charged_total_microcredits": o.charged_total_microcredits if o else None,
                "calls": o.calls if o else len(self.attempts),
                "synthetic": o.synthetic if o else True, **self.provenance}


class ModelTaskCancelled(ModelTaskHeld):
    """Mission 38 lane C: the run was cancelled between attempts (nothing further sent). Still a ``PermissionError``
    (and a ``ModelTaskHeld``) for callers that only know HOLD; the step engine maps it to ``CANCELLED``."""

    status = "CANCELLED"


class _HandleRefused(Exception):
    """A ``PermissionError`` from the gateway handle (budget/hold) inside the bounded loop."""


_PYDANTIC_CLASS: dict[str, so.ProblemClass] = {
    "missing": "MISSING_FIELD", "extra_forbidden": "EXTRA_FIELD", "literal_error": "ENUM", "enum": "ENUM",
    "greater_than": "RANGE", "greater_than_equal": "RANGE", "less_than": "RANGE", "less_than_equal": "RANGE",
    "string_too_short": "LENGTH", "string_too_long": "LENGTH", "too_short": "LENGTH", "too_long": "LENGTH",
    "string_pattern_mismatch": "PATTERN",
}


def _problem(err: str) -> so.Problem:
    """An error string of our own validator (``"<location>: <type>"``) as a structured_output problem (no values)."""
    path, _, rule = err.partition(": ")
    rule = rule or err
    name = rule.split(" (", 1)[0]
    cls: so.ProblemClass = _PYDANTIC_CLASS.get(name, "WRONG_TYPE" if name.endswith("_type") or
                                               name.endswith("_parsing") else "OTHER")
    if "not valid JSON" in rule:
        cls = "MALFORMED_JSON"
    elif "not a JSON object" in rule:
        cls = "NOT_OBJECT"
    return so.Problem(cls, path[:200], rule[:200])


MAX_HANDLE_DEPTH = 8


def _chain(handle: Any) -> list[Any]:
    """The wrapper chain of an execute handle (outermost first), following ``.inner`` (``GatewaySchemaHandle``,
    ``SyntheticAnswerHandle``, recorders, ...) to the budgeted handle. Bounded depth; never calls the handle."""
    out: list[Any] = []
    h = handle
    while h is not None and len(out) < MAX_HANDLE_DEPTH and all(h is not x for x in out):
        out.append(h)
        h = getattr(h, "__dict__", {}).get("inner")
    return out


def _own(h: Any, name: str) -> Any:
    """An attribute defined by ``h`` itself (instance or class), never one forwarded by ``__getattr__``."""
    d = getattr(h, "__dict__", {})
    if name in d:
        return d[name]
    if any(name in k.__dict__ for k in type(h).__mro__):
        return getattr(h, name)
    return None


def _inner(handle: Any) -> Any:
    """The handle that owns the budget (reports a remaining ceiling or estimate, or has a gateway); else outermost."""
    for h in _chain(handle):
        if callable(_own(h, "remaining_microcredits")) or _own(h, "max_microcredits") is not None or \
                _own(h, "gateway") is not None or callable(_own(h, "estimate_microcredits")):
            return h
    return handle


def _remaining_budget(handle: Any) -> int | None:
    """What is left of the step reservation / run ceiling (µcr), as the handle reports it. None = unknown."""
    h = _inner(handle)
    rem = _own(h, "remaining_microcredits")
    if callable(rem):
        try:
            v = rem()
        except Exception:  # noqa: BLE001 - unknown remaining ceiling: fail closed (COST_UNKNOWN)
            return None
        return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None
    cap = _own(h, "max_microcredits")
    if isinstance(cap, int) and not isinstance(cap, bool):
        return max(0, cap - int(_own(h, "spent_microcredits") or 0))
    return None


def _attempt_bound(handle: Any, req: ProviderRequest) -> int | None:
    """The gateway's own pre-call estimate for this exact request (strict schema as sent). None = unknown."""
    from brain_nexus.agents.central_brain.intelligence.provider_schema import SchemaNotConvertible, strict_schema
    from brain_nexus.connectors.provider_gateway import estimate_request

    h = _inner(handle)
    sent = req
    if req.json_schema is not None:
        try:
            sent = req.model_copy(update={"json_schema": strict_schema(req.json_schema)})
        except SchemaNotConvertible:
            return None
    est = _own(h, "estimate_microcredits")  # handles without a gateway (local fakes)
    if callable(est):
        return est(sent)
    gw = _own(h, "gateway")
    return estimate_request(gw, sent) if gw is not None else None


def _cancelled(rt: Any) -> bool:
    """A cancellation request for this run: the runtime's cancel token / callable, or a Temporal activity cancel."""
    c = getattr(rt, "cancel", None)
    if c is not None:
        if hasattr(c, "cancelled"):
            if bool(c.cancelled):
                return True
        elif callable(c) and c():
            return True
    try:
        from temporalio import activity

        return bool(activity.in_activity() and activity.is_cancelled())
    except Exception:  # noqa: BLE001 - outside an activity: not cancelled
        return False


def _preflight(rt: Any, binding: TaskBinding, handle: Any) -> str | None:
    """Mission 38 lane C: checked before every attempt (initial and each repair), before its reservation and call.
    Cancellation -> ``CANCELLED``; a halted run handle, an active kill switch or (for a non-mock provider) the staging
    emergency shutdown -> HOLD. A status that cannot be read is a closed gate. Read-only: no reservation, no call."""
    if _cancelled(rt):
        return "CANCELLED: cancellation requested between attempts; nothing further sent"
    chain = _chain(handle)
    for h in chain:
        halted = _own(h, "halted")
        if isinstance(halted, str) and halted:
            return f"RUN_HALTED: {halted[:120]}; nothing further sent"
    gw = next((g for g in (_own(h, "gateway") for h in chain) if g is not None), None)
    status = getattr(gw, "kill_switch_status", None) if gw is not None else None
    if callable(status):
        try:
            ks = status(binding.tenant_id, binding.provider_id) or {}
        except Exception as e:  # noqa: BLE001
            return f"KILL_SWITCH_STATUS_UNAVAILABLE: {type(e).__name__}; nothing sent"
        if ks.get("kill_switch"):
            return f"KILL_SWITCH: {str(ks['kill_switch'])[:80]} active; nothing further sent"
        if ks.get("staging_shutdown") and binding.provider_id != "mock":
            return f"PROVIDER_SHUTDOWN: staging emergency shutdown ({ks['staging_shutdown']}); nothing further sent"
    return None


def _provenance(task: ModelTask, prompt: AssembledPrompt) -> dict[str, Any]:
    """Source ids and hashes of the task (the same for every attempt: repairs only append our own instruction)."""
    inc = set(prompt.included_ids)
    return {"prompt_sha256": prompt.sha256, "evidence_ids": list(prompt.included_ids),
            "evidence_sha256": {e.evidence_id: hashlib.sha256(e.text.encode()).hexdigest()
                                for e in task.evidence if e.evidence_id in inc},
            "trusted_evidence_ids": sorted(e.evidence_id for e in task.evidence
                                           if e.trusted and e.evidence_id in inc),
            "claim_gate": task.claim_gate, "repair_budget": task.repair_budget}


def _gate(task: ModelTask, out: BaseModel, evidence_text: dict[str, str]) -> list[str]:
    from brain_nexus.agents.central_brain.claim_gate import gate_findings

    return gate_findings(out, level=task.claim_gate, evidence_text=evidence_text)


def _run_bounded_hold(task: ModelTask, binding: TaskBinding, handle: Any, prompt: AssembledPrompt, allowed: set[str],
                      sanitize: OutputSanitizer | None, checks: OutputChecks | None,
                      hooks: dict[str, EvalHook] | None, rt: Any = None) -> ModelTaskResult:
    attempts: list[AttemptRecord] = []
    st: dict[str, Any] = {"errors": [], "resp": None, "out": None, "usage": UsageTotal(), "model_id": None,
                          "synthetic": False, "findings": [], "bounds": {}, "sent": set()}
    token = getattr(rt, "cancel", None)
    token = token if hasattr(token, "cancelled") else None
    evidence_text = {e.evidence_id: e.text for e in task.evidence if e.evidence_id in allowed}

    def make_req(n: int) -> ProviderRequest:
        messages = list(prompt.messages) + ([repair_message(st["errors"])] if n > 0 else [])
        return ProviderRequest(
            idempotency_key=_key(binding, task, n), correlation_id=binding.correlation_id,
            tenant_id=binding.tenant_id, brand_id=binding.brand_id, provider_id=binding.provider_id,
            operation=task.operation, complexity=task.complexity, messages=tuple(messages),
            json_schema=task.json_schema(), schema_name=task.schema_name, max_output_units=task.max_output_units,
            run_id=binding.run_id, options={"purpose": task.purpose} if task.purpose else {})

    def before(_n: int) -> str | None:
        return _preflight(rt, binding, handle)

    def bound(n: int, _repair_text: str | None) -> int | None:
        b = _attempt_bound(handle, make_req(n))
        st["bounds"][n] = b
        return b

    def call(n: int, _repair_text: str | None) -> so.AttemptResult:
        kind: Literal["initial", "repair"] = "initial" if n == 0 else "repair"
        reserved = st["bounds"].get(n)
        req = make_req(n)
        if req.idempotency_key in st["sent"]:  # defensive: an attempt is never re-sent under the same key
            raise _HandleRefused(f"DUPLICATE_ATTEMPT_KEY: attempt {n} key already sent")
        st["sent"].add(req.idempotency_key)
        base: dict[str, Any] = dict(attempt=n, kind=kind, request_key=req.idempotency_key,
                                    reserved_microcredits=reserved)
        try:
            resp = handle.execute(req, cancel=token) if token is not None else handle.execute(req)
        except ProviderError as e:
            st["usage"] = _add_usage(st["usage"], None, e)
            attempts.append(AttemptRecord(**base, outcome="provider_error",
                                          detail=f"{e.kind.value} charge={e.charge.value} reserved={reserved}",
                                          problems=(f"provider:{e.kind.value}",)))
            raise
        except PermissionError as e:
            attempts.append(AttemptRecord(**base, outcome="provider_error",
                                          detail=f"permission: {str(e)[:120]} reserved={reserved}",
                                          problems=("provider:permission",)))
            raise _HandleRefused(str(e)[:200]) from e
        st["usage"] = _add_usage(st["usage"], resp, None)
        st["model_id"], st["synthetic"], st["resp"] = resp.model_id, resp.synthetic, resp
        return so.AttemptResult(raw=resp.output_text, cost_microcredits=resp.usage.cost_microcredits)

    def validate(n: int, _res: so.AttemptResult) -> so.Validation:
        kind: Literal["initial", "repair"] = "initial" if n == 0 else "repair"
        resp: ProviderResponse = st["resp"]
        settled = resp.usage.cost_microcredits
        cost = f"reserved={st['bounds'].get(n)} settled={settled}"
        base: dict[str, Any] = dict(attempt=n, kind=kind, request_key=_key(binding, task, n),
                                    reserved_microcredits=st["bounds"].get(n), settled_microcredits=settled)
        out, errors = _validate_answer(task, resp, _key(binding, task, n), allowed, sanitize, checks, n,
                                       st["findings"])
        terminal: str | None = None
        if out is None and task.claim_gate == "financial" and errors and all(
                ("evidence id" in e) for e in errors):
            terminal = "UNSUPPORTED_FINANCIAL_CLAIM: a claim cites no approved evidence (never repaired)"
        if out is not None and task.claim_gate != "none":
            gate = _gate(task, out, evidence_text)
            if gate:
                rules = sorted({g.split(": ", 1)[-1].split(" ")[0] for g in gate})
                out, errors = None, gate
                terminal = f"UNSUPPORTED_FINANCIAL_CLAIM: deterministic claim gate ({', '.join(rules)}); never repaired"
        if out is not None:
            st["out"] = out
            attempts.append(AttemptRecord(**base, outcome="valid", detail=cost))
            return so.Validation(True, {})
        st["errors"] = errors
        attempts.append(AttemptRecord(**base, outcome="invalid", detail=(cost + "; " + "; ".join(errors[:3]))[:300],
                                      problems=tuple(e[:200] for e in errors[:10]), terminal=terminal is not None))
        return so.Validation(False, None, tuple(_problem(e) for e in errors[:10]), terminal=terminal)

    prov = _provenance(task, prompt)

    def held(reason: str, outcome: so.StructuredOutcome | None) -> ModelTaskHeld:
        cls = ModelTaskCancelled if reason.startswith("CANCELLED") else ModelTaskHeld
        return cls(reason, tuple(attempts), st["usage"], outcome, task.task_kind, st["model_id"],
                   {**prov, "guard_findings": list(st["findings"])})

    try:
        outcome = so.run_with_repair(None, call, max_repairs=task.repair_budget, per_attempt_bound=bound,
                                     budget_microcredits=_remaining_budget(handle), synthetic=True,
                                     validate=validate, before_attempt=before)
    except _HandleRefused as e:
        raise held(f"PROVIDER_DENIED: {e}", None) from None
    if outcome.status != "VALID" or st["out"] is None:
        raise held(outcome.reason, outcome)
    res = ModelTaskResult(task=task, output=st["out"], fallback_used=False, fallback_reason=None, mode=binding.mode,
                          provider_id=binding.provider_id, model_id=st["model_id"], attempts=tuple(attempts),
                          usage=st["usage"], prompt=prompt, synthetic=st["synthetic"],
                          guard_findings=tuple(st["findings"]))
    return res.model_copy(update={"evals": run_evals(task, res, hooks)})


def _validate_answer(task: ModelTask, resp: ProviderResponse, key: str, allowed: set[str],
                     sanitize: OutputSanitizer | None, checks: OutputChecks | None, n: int,
                     findings: list[str]) -> tuple[BaseModel | None, list[str]]:
    """Idempotency match, output guard, schema + provenance, semantic checks (same order as the fallback path)."""
    if resp.idempotency_key != key:
        return None, ["$: response does not match the request idempotency key"]
    cleaned_resp: ProviderResponse | None = resp
    if sanitize is not None:
        raw: Any = resp.output_json
        if raw is None and resp.output_text is not None:
            try:
                raw = json.loads(resp.output_text)
            except ValueError:
                raw = None
        if raw is not None:
            cleaned, found = sanitize(raw)
            findings.extend(f"attempt{n}:{f}" for f in found)
            cleaned_resp = None if cleaned is None else resp.model_copy(update={"output_json": cleaned,
                                                                                 "output_text": None})
    if cleaned_resp is None:
        return None, ["$: answer refused by the output guard (authority-bearing content)"]
    out, errors = validate_output(task, cleaned_resp, allowed)
    if out is not None and checks is not None:
        errors = list(checks(out))
        out = None if errors else out
    return out, errors


def run_model_task(rt: Any, task: ModelTask, *, fallback: Callable[[], BaseModel],
                   hooks: dict[str, EvalHook] | None = None, sanitize: OutputSanitizer | None = None,
                   checks: OutputChecks | None = None) -> ModelTaskResult:
    """Run one typed task with the approved prompt version of its brand, when there is one (Mission 45), and record it."""
    b: TaskBinding | None = getattr(rt, "binding", None)
    version = b.prompts.for_task(b.tenant_id, b.brand_id, task.task_kind, task.role_id, task.capability_id, b.run_id) \
        if b is not None and b.prompts is not None else None
    shown = b.prompts.examples(task.task_kind, task.role_id) if b is not None and hasattr(b.prompts, "examples") else None
    res = _run_model_task(rt, task, fallback=fallback, hooks=hooks, sanitize=sanitize, checks=checks, version=version, shown=shown)
    if shown is not None:
        res = res.model_copy(update={"role_examples": {"role_id": shown.role_id, "sha256": shown.sha256, "sent": bool(res.attempts)}})
    return res if version is None else res.model_copy(update={"prompt_version": {
        "version_id": version.version_id, "sha256": version.sha256, "release": version.execution_id,
        "sent": bool(res.attempts), **({"trial": version.trial_id} if version.trial_id else {})}})


def _run_model_task(rt: Any, task: ModelTask, *, fallback: Callable[[], BaseModel], hooks: dict[str, EvalHook] | None,
                    sanitize: OutputSanitizer | None, checks: OutputChecks | None, version: Any, shown: Any = None) -> ModelTaskResult:
    """Run one typed task on the step runtime ``rt`` (needs ``rt.binding`` and ``rt.handle`` for provider mode).

    A runtime without a binding (unit-test fakes, legacy runtimes) runs deterministically. Raises
    ``ContextIsolationError`` when evidence is outside the run's scope (never falls back over a scope breach)."""
    binding: TaskBinding | None = getattr(rt, "binding", None)
    tenant = binding.tenant_id if binding else (task.evidence[0].tenant_id if task.evidence else "")
    brand = binding.brand_id if binding else (task.evidence[0].brand_id if task.evidence else None)
    prompt = assemble(task.task_kind, task.parameters, task.evidence, tenant_id=tenant, brand_id=brand,
                      max_context_chars=binding.max_context_chars if binding else DEFAULT_MAX_CONTEXT_CHARS,
                      additions=version.additions if version is not None else None, examples=shown.text if shown is not None else None)
    fb = fallback()
    if not isinstance(fb, task.output_model):
        raise TypeError("fallback must return an instance of the task's output model")
    if binding is None:
        return _deterministic(task, None, prompt, fb, "RUNTIME_WITHOUT_BINDING", hooks=hooks)
    if binding.mode != "provider":
        return _deterministic(task, binding, prompt, fb, "MODEL_MODE_DETERMINISTIC", hooks=hooks)
    handle = getattr(rt, "handle", None)
    if handle is None or not callable(getattr(handle, "execute", None)):
        return _deterministic(task, binding, prompt, fb, "NO_PROVIDER_HANDLE", hooks=hooks)
    # Batch 7 integration: pydantic schemas carry $defs/refs that the gateway's supported subset refuses
    # (REQUEST_INVALID), so every provider-mode task sends the derived strict schema; the answer's added nulls are
    # removed and the task model still validates it below (found by B7 lane A).
    from brain_nexus.agents.central_brain.intelligence.provider_schema import GatewaySchemaHandle
    if not isinstance(handle, GatewaySchemaHandle):
        handle = GatewaySchemaHandle(handle)

    allowed = task.citable_ids(prompt.included_ids)  # dropped or non-citable evidence cannot be cited
    if task.on_invalid == "hold":  # Mission 37 lane A1: bounded repair with per-attempt reservation, then HOLD
        return _run_bounded_hold(task, binding, handle, prompt, allowed, sanitize, checks, hooks, rt)
    messages = list(prompt.messages)
    attempts: list[AttemptRecord] = []
    usage = UsageTotal()
    model_id: str | None = None
    synthetic = False
    errors: list[str] = []
    findings: list[str] = []
    for n in range(task.repair_budget + 1):
        req = ProviderRequest(
            idempotency_key=_key(binding, task, n), correlation_id=binding.correlation_id,
            tenant_id=binding.tenant_id, brand_id=binding.brand_id, provider_id=binding.provider_id,
            operation=task.operation, complexity=task.complexity, messages=tuple(messages),
            json_schema=task.json_schema(), schema_name=task.schema_name, max_output_units=task.max_output_units,
            run_id=binding.run_id, options={"purpose": task.purpose} if task.purpose else {})
        kind: Literal["initial", "repair"] = "initial" if n == 0 else "repair"
        try:
            resp = handle.execute(req)
        except ProviderError as e:
            usage = _add_usage(usage, None, e)
            attempts.append(AttemptRecord(attempt=n, kind=kind, outcome="provider_error",
                                          detail=f"{e.kind.value} charge={e.charge.value}"))
            return _deterministic(task, binding, prompt, fb, f"PROVIDER_ERROR:{e.kind.value}", tuple(attempts),
                                  usage, model_id, True, hooks)
        except PermissionError as e:  # budget/hold raised by the handle: deterministic output, recorded
            attempts.append(AttemptRecord(attempt=n, kind=kind, outcome="provider_error",
                                          detail=f"permission: {str(e)[:120]}"))
            return _deterministic(task, binding, prompt, fb, "PROVIDER_DENIED", tuple(attempts), usage, model_id,
                                  True, hooks)
        usage = _add_usage(usage, resp, None)
        model_id, synthetic = resp.model_id, resp.synthetic
        if resp.idempotency_key != req.idempotency_key:
            errors = ["$: response does not match the request idempotency key"]
        else:
            cleaned_resp: ProviderResponse | None = resp
            if sanitize is not None:  # Batch 6 lane B: output guard before schema validation
                raw: Any = resp.output_json
                if raw is None and resp.output_text is not None:
                    try:
                        raw = json.loads(resp.output_text)
                    except ValueError:
                        raw = None
                if raw is not None:
                    cleaned, found = sanitize(raw)
                    findings.extend(f"attempt{n}:{f}" for f in found)
                    cleaned_resp = (None if cleaned is None else
                                    resp.model_copy(update={"output_json": cleaned, "output_text": None}))
            if cleaned_resp is None:
                out, errors = None, ["$: answer refused by the output guard (authority-bearing content)"]
            else:
                out, errors = validate_output(task, cleaned_resp, allowed)
                if out is not None and checks is not None:
                    errors = list(checks(out))
                    out = None if errors else out
            if out is not None:
                attempts.append(AttemptRecord(attempt=n, kind=kind, outcome="valid"))
                res = ModelTaskResult(task=task, output=out, fallback_used=False, fallback_reason=None,
                                      mode=binding.mode, provider_id=binding.provider_id, model_id=model_id,
                                      attempts=tuple(attempts), usage=usage, prompt=prompt, synthetic=synthetic,
                                      guard_findings=tuple(findings))
                return res.model_copy(update={"evals": run_evals(task, res, hooks)})
        attempts.append(AttemptRecord(attempt=n, kind=kind, outcome="invalid", detail="; ".join(errors[:3])[:300]))
        messages = list(prompt.messages) + [repair_message(errors)]
    res = _deterministic(task, binding, prompt, fb, "OUTPUT_INVALID_AFTER_REPAIRS", tuple(attempts), usage,
                         model_id, synthetic, hooks)
    return res.model_copy(update={"guard_findings": tuple(findings)}) if findings else res


def evidence_from_points(points: Any, *, tenant_id: str, brand_id: str | None, provenance: dict[str, str] | None = None
                         ) -> tuple[EvidenceItem, ...]:
    """Approved brand knowledge points (``KnowledgePoint``) as trusted evidence items of the run's scope."""
    prov = provenance or {}
    seen: dict[str, Any] = {}
    for p in points:  # first occurrence wins (deterministic); empty texts carry no evidence
        if p.item_id not in seen and p.text:
            seen[p.item_id] = p
    return tuple(EvidenceItem(evidence_id=p.item_id, text=p.text, trusted=True, tenant_id=tenant_id,
                              brand_id=brand_id, provenance=prov.get(p.item_id, "db:memory_items (approved)"))
                 for p in seen.values())


def scope_of(rt: Any) -> tuple[str, str | None]:
    b: TaskBinding | None = getattr(rt, "binding", None)
    return (b.tenant_id, b.brand_id) if b else ("sandbox", None)


def digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


__all__ = ["Claim", "EVAL_HOOKS", "EvalRecord", "ExecuteHandle", "MAX_HOLD_REPAIR_BUDGET", "MAX_REPAIR_BUDGET",
           "ModelTask", "ModelTaskCancelled", "ModelTaskHeld", "ModelTaskRecord",
           "ModelTaskResult", "OutputChecks", "OutputSanitizer", "TaskBinding", "UsageTotal", "evidence_from_points", "provenance_errors",
           "run_evals", "run_model_task", "scope_of", "validate_output"]
