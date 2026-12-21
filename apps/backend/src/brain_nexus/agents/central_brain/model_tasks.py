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


class ModelTask(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    task_kind: str = Field(pattern=r"^[a-z_]{1,40}$")
    role_id: str = Field(pattern=r"^A\d{2}$")
    capability_id: str = Field(pattern=r"^C\d{3}$")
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

    @model_validator(mode="after")
    def _repair_bound(self) -> ModelTask:
        if self.on_invalid == "fallback" and self.repair_budget > MAX_REPAIR_BUDGET:
            raise ValueError(f"repair_budget above {MAX_REPAIR_BUDGET} needs on_invalid='hold'")
        return self

    def citable_ids(self, included: tuple[str, ...] | None = None) -> set[str]:
        ok = {e.evidence_id for e in self.evidence if e.trusted or self.citable == "all"}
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

    @property
    def repairs_used(self) -> int:
        return sum(1 for a in self.attempts if a.kind == "repair")

    def record(self) -> ModelTaskRecord:
        return ModelTaskRecord(
            task_kind=self.task.task_kind, schema_name=self.task.schema_name, mode=self.mode,
            provider_id=self.provider_id, model_id=self.model_id, fallback_used=self.fallback_used,
            fallback_reason=self.fallback_reason, attempts=self.attempts, repairs_used=self.repairs_used,
            usage=self.usage, prompt_sha256=self.prompt.sha256, evidence_ids=self.prompt.included_ids,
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
        return None, [f"{'.'.join(str(x) for x in err['loc']) or '$'}: {err['type']}" for err in e.errors()]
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


# ---- Mission 37 lane A1: bounded structured-output repair that HOLDs -------------------------------------------
class ModelTaskHeld(PermissionError):
    """A model task stopped HELD (``on_invalid="hold"``). Subclasses ``PermissionError`` so the step engine records
    ``POLICY_HOLD`` and the workflow is HELD (``service.HELD_FAILURES``). Carries every attempt; no output text."""

    def __init__(self, reason: str, attempts: tuple[AttemptRecord, ...], usage: UsageTotal,
                 outcome: so.StructuredOutcome | None = None, task_kind: str = "", model_id: str | None = None):
        self.reason, self.attempts, self.usage, self.outcome = reason, attempts, usage, outcome
        self.task_kind, self.model_id = task_kind, model_id
        summary = ", ".join(f"{a.attempt}:{a.kind}:{a.outcome}" for a in attempts) or "none sent"
        super().__init__(f"MODEL_TASK_HELD {task_kind}: {reason} [attempts {summary}]"[:480])

    def record(self) -> dict[str, Any]:
        """Audit/provenance view of the held task (attempt kinds, outcomes, costs, problem locations)."""
        o = self.outcome
        return {"task_kind": self.task_kind, "status": "HELD", "reason": self.reason, "model_id": self.model_id,
                "attempts": [a.model_dump() for a in self.attempts], "usage": self.usage.model_dump(),
                "reserved_total_microcredits": o.reserved_total_microcredits if o else 0,
                "charged_total_microcredits": o.charged_total_microcredits if o else 0,
                "calls": o.calls if o else 0, "synthetic": o.synthetic if o else True}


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
    cls: so.ProblemClass = _PYDANTIC_CLASS.get(rule, "WRONG_TYPE" if rule.endswith("_type") or
                                               rule.endswith("_parsing") else "OTHER")
    if "not valid JSON" in rule:
        cls = "MALFORMED_JSON"
    elif "not a JSON object" in rule:
        cls = "NOT_OBJECT"
    return so.Problem(cls, path[:200], rule[:200])


def _inner(handle: Any) -> Any:
    from brain_nexus.agents.central_brain.intelligence.provider_schema import GatewaySchemaHandle
    return handle.inner if isinstance(handle, GatewaySchemaHandle) else handle


def _remaining_budget(handle: Any) -> int | None:
    """What is left of the step reservation / run ceiling (µcr), as the handle reports it. None = unknown."""
    h = _inner(handle)
    rem = getattr(h, "remaining_microcredits", None)
    if callable(rem):
        v = rem()
        return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None
    cap = getattr(h, "max_microcredits", None)
    if isinstance(cap, int) and not isinstance(cap, bool):
        return max(0, cap - int(getattr(h, "spent_microcredits", 0) or 0))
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
    est = getattr(h, "estimate_microcredits", None)  # handles without a gateway (local fakes)
    if callable(est):
        return est(sent)
    gw = getattr(h, "gateway", None)
    return estimate_request(gw, sent) if gw is not None else None


def _run_bounded_hold(task: ModelTask, binding: TaskBinding, handle: Any, prompt: AssembledPrompt, allowed: set[str],
                      sanitize: OutputSanitizer | None, checks: OutputChecks | None,
                      hooks: dict[str, EvalHook] | None) -> ModelTaskResult:
    attempts: list[AttemptRecord] = []
    st: dict[str, Any] = {"errors": [], "resp": None, "out": None, "usage": UsageTotal(), "model_id": None,
                          "synthetic": False, "findings": [], "bounds": {}}

    def make_req(n: int) -> ProviderRequest:
        messages = list(prompt.messages) + ([repair_message(st["errors"])] if n > 0 else [])
        return ProviderRequest(
            idempotency_key=_key(binding, task, n), correlation_id=binding.correlation_id,
            tenant_id=binding.tenant_id, brand_id=binding.brand_id, provider_id=binding.provider_id,
            operation=task.operation, complexity=task.complexity, messages=tuple(messages),
            json_schema=task.json_schema(), schema_name=task.schema_name, max_output_units=task.max_output_units,
            run_id=binding.run_id, options={"purpose": task.purpose} if task.purpose else {})

    def bound(n: int, _repair_text: str | None) -> int | None:
        b = _attempt_bound(handle, make_req(n))
        st["bounds"][n] = b
        return b

    def call(n: int, _repair_text: str | None) -> so.AttemptResult:
        kind: Literal["initial", "repair"] = "initial" if n == 0 else "repair"
        reserved = st["bounds"].get(n)
        try:
            resp = handle.execute(make_req(n))
        except ProviderError as e:
            st["usage"] = _add_usage(st["usage"], None, e)
            attempts.append(AttemptRecord(attempt=n, kind=kind, outcome="provider_error",
                                          detail=f"{e.kind.value} charge={e.charge.value} reserved={reserved}"))
            raise
        except PermissionError as e:
            attempts.append(AttemptRecord(attempt=n, kind=kind, outcome="provider_error",
                                          detail=f"permission: {str(e)[:120]} reserved={reserved}"))
            raise _HandleRefused(str(e)[:200]) from e
        st["usage"] = _add_usage(st["usage"], resp, None)
        st["model_id"], st["synthetic"], st["resp"] = resp.model_id, resp.synthetic, resp
        cost = resp.usage.cost_microcredits
        return so.AttemptResult(raw=resp.output_text, cost_microcredits=cost)

    def validate(n: int, _res: so.AttemptResult) -> so.Validation:
        kind: Literal["initial", "repair"] = "initial" if n == 0 else "repair"
        resp: ProviderResponse = st["resp"]
        cost = f"reserved={st['bounds'].get(n)} settled={resp.usage.cost_microcredits}"
        out, errors = _validate_answer(task, resp, _key(binding, task, n), allowed, sanitize, checks, n,
                                       st["findings"])
        if out is not None:
            st["out"] = out
            attempts.append(AttemptRecord(attempt=n, kind=kind, outcome="valid", detail=cost))
            return so.Validation(True, {})
        st["errors"] = errors
        attempts.append(AttemptRecord(attempt=n, kind=kind, outcome="invalid",
                                      detail=(cost + "; " + "; ".join(errors[:3]))[:300]))
        return so.Validation(False, None, tuple(_problem(e) for e in errors[:10]))

    def held(reason: str, outcome: so.StructuredOutcome | None) -> ModelTaskHeld:
        return ModelTaskHeld(reason, tuple(attempts), st["usage"], outcome, task.task_kind, st["model_id"])

    try:
        outcome = so.run_with_repair(None, call, max_repairs=task.repair_budget, per_attempt_bound=bound,
                                     budget_microcredits=_remaining_budget(handle), synthetic=True,
                                     validate=validate)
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
    """Run one typed task on the step runtime ``rt`` (needs ``rt.binding`` and ``rt.handle`` for provider mode).

    A runtime without a binding (unit-test fakes, legacy runtimes) runs deterministically. Raises
    ``ContextIsolationError`` when evidence is outside the run's scope (never falls back over a scope breach)."""
    binding: TaskBinding | None = getattr(rt, "binding", None)
    tenant = binding.tenant_id if binding else (task.evidence[0].tenant_id if task.evidence else "")
    brand = binding.brand_id if binding else (task.evidence[0].brand_id if task.evidence else None)
    prompt = assemble(task.task_kind, task.parameters, task.evidence, tenant_id=tenant, brand_id=brand,
                      max_context_chars=binding.max_context_chars if binding else DEFAULT_MAX_CONTEXT_CHARS)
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
        return _run_bounded_hold(task, binding, handle, prompt, allowed, sanitize, checks, hooks)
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
           "ModelTask", "ModelTaskHeld", "ModelTaskRecord",
           "ModelTaskResult", "OutputChecks", "OutputSanitizer", "TaskBinding", "UsageTotal", "evidence_from_points", "provenance_errors",
           "run_evals", "run_model_task", "scope_of", "validate_output"]
