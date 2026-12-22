"""Structured model output: validation, bounded repair, HELD (home lane A, 2026-12-21; sandbox, pre-T00).

Deterministic code decides whether a model's JSON answer is acceptable; the model never does.

* ``validate_output(raw, schema)`` parses and validates against the fail-closed JSON-Schema subset
  (``json_subset``) and classifies the first problem: ``EMPTY``, ``TOO_LARGE``, ``MALFORMED_JSON``, ``TRUNCATED``,
  ``NOT_OBJECT``, ``EXTRA_FIELD``, ``MISSING_FIELD``, ``WRONG_TYPE``, ``ENUM``, ``RANGE``, ``LENGTH``, ``PATTERN``,
  ``OTHER``. Problems carry a JSON pointer and a rule, never output values.
* ``normalize_raw`` applies the only *local* repairs that cannot change meaning: strip a UTF-8 BOM, surrounding
  whitespace and one enclosing Markdown code fence. Nothing is ever invented: a truncated answer is never "closed",
  an extra field is never silently dropped, a wrong type is never coerced.
* ``run_with_repair`` asks once, then re-asks at most ``max_repairs`` times (configured, hard maximum
  ``MAX_REPAIRS`` = 3) with deterministic repair instructions built from the problems. **Every attempt, initial or
  repair, reserves its own pre-call cost bound** before it is made; when the next bound does not fit the budget, or the
  bound is unknown, the run stops HELD *before* calling. After the last repair fails: HELD
  ``OUTPUT_INVALID_AFTER_REPAIRS`` with the problem classes. Provider errors are never repaired or retried here
  (the gateway owns retries): ``UNCERTAIN`` dispositions stop HELD ``PROVIDER_UNCERTAIN`` (reconcile), others HELD
  ``PROVIDER_FAILED``. There is no unbounded loop: at most ``1 + max_repairs`` calls, ever.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from brain_nexus.connectors import json_subset
from brain_nexus.connectors.provider_types import ProviderError, ProviderRequest, RateSnapshot

MAX_REPAIRS = 3
DEFAULT_MAX_REPAIRS = 1
MAX_RAW_CHARS = 200_000

ProblemClass = Literal["EMPTY", "TOO_LARGE", "MALFORMED_JSON", "TRUNCATED", "NOT_OBJECT", "EXTRA_FIELD",
                       "MISSING_FIELD", "WRONG_TYPE", "ENUM", "RANGE", "LENGTH", "PATTERN", "OTHER"]
_FENCE = re.compile(r"^```(?:json|JSON)?[ \t]*\r?\n(?P<body>.*)\r?\n```$", re.DOTALL)


@dataclass(frozen=True)
class Problem:
    cls: ProblemClass
    path: str
    rule: str

    def as_dict(self) -> dict[str, str]:
        return {"class": self.cls, "path": self.path or "/", "rule": self.rule}


@dataclass(frozen=True)
class Validation:
    ok: bool
    value: dict[str, Any] | None
    problems: tuple[Problem, ...] = ()
    normalized_steps: tuple[str, ...] = ()
    # Mission 38 lane C: a deterministic finding that must never be "repaired" by re-asking the model (an unsupported
    # financial claim, a claim without approved evidence). On a failed validation the loop stops HELD with this reason
    # at once; no further attempt is sent.
    terminal: str | None = None


def normalize_raw(raw: str) -> tuple[str, tuple[str, ...]]:
    steps: list[str] = []
    t = raw
    if t.startswith("\ufeff"):
        t, _ = t[1:], steps.append("bom_stripped")
    s = t.strip()
    if s != t:
        steps.append("whitespace_stripped")
    m = _FENCE.match(s)
    if m:
        s = m.group("body").strip()
        steps.append("code_fence_stripped")
    return s, tuple(steps)


def _looks_truncated(s: str) -> bool:
    """Unbalanced braces/brackets or an unterminated string at the end: the answer was cut off."""
    depth, in_str, esc = 0, False, False
    for ch in s:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
    return in_str or depth > 0


def _classify_rule(rule: str) -> ProblemClass:
    if rule == "additional property not allowed":
        return "EXTRA_FIELD"
    if rule == "required":
        return "MISSING_FIELD"
    if rule.startswith("type must be") or rule == "anyOf: no alternative matched":
        return "WRONG_TYPE"
    if rule in ("not in enum", "const mismatch"):
        return "ENUM"
    if rule in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"):
        return "RANGE"
    if rule in ("minLength", "maxLength", "minItems", "maxItems"):
        return "LENGTH"
    if rule == "pattern":
        return "PATTERN"
    return "OTHER"


def validate_output(raw: Any, schema: dict[str, Any], *, max_raw_chars: int = MAX_RAW_CHARS) -> Validation:
    """Parse + validate one raw model answer. Raises ``json_subset.SchemaUnsupported`` for an unsupported schema."""
    json_subset.check_schema(schema)
    if not isinstance(raw, str) or not raw.strip():
        return Validation(False, None, (Problem("EMPTY", "", "empty output"),))
    if len(raw) > max_raw_chars:
        return Validation(False, None, (Problem("TOO_LARGE", "", f"output longer than {max_raw_chars} characters"),))
    text, steps = normalize_raw(raw)
    try:
        value = json.loads(text)
    except ValueError:
        cls: ProblemClass = "TRUNCATED" if _looks_truncated(text) else "MALFORMED_JSON"
        return Validation(False, None, (Problem(cls, "", "output is not complete JSON" if cls == "TRUNCATED"
                                                else "output is not valid JSON"),), steps)
    if not isinstance(value, dict):
        return Validation(False, None, (Problem("NOT_OBJECT", "", "top level must be a JSON object"),), steps)
    problems: list[Problem] = []
    try:
        json_subset.validate(value, schema)
    except json_subset.SchemaViolation as e:
        problems.append(Problem(_classify_rule(e.rule), e.path, e.rule))
    if problems:
        return Validation(False, None, tuple(problems), steps)
    return Validation(True, value, (), steps)


_INSTRUCTION = {
    "EMPTY": "The answer was empty. Return one JSON object.",
    "TOO_LARGE": "The answer was too long. Return a shorter JSON object that matches the schema.",
    "MALFORMED_JSON": "The answer was not valid JSON. Return only one JSON object, no prose and no code fence.",
    "TRUNCATED": "The answer was cut off. Return a complete, shorter JSON object.",
    "NOT_OBJECT": "The top level must be a JSON object.",
    "EXTRA_FIELD": "Remove fields that the schema does not define.",
    "MISSING_FIELD": "Add every required field.",
    "WRONG_TYPE": "Use the type the schema requires for each field.",
    "ENUM": "Use only the values the schema allows.",
    "RANGE": "Keep numbers inside the schema's range.",
    "LENGTH": "Respect the schema's length and item-count limits.",
    "PATTERN": "Match the schema's required format.",
    "OTHER": "Match the schema exactly.",
}


def repair_instructions(problems: tuple[Problem, ...]) -> str:
    """Deterministic, trusted repair text (our own words; the previous output is never echoed back)."""
    lines = [f"- {_INSTRUCTION[p.cls]} (at {p.path or '/'}: {p.rule})" for p in problems[:5]]
    return "Your previous answer was rejected by validation:\n" + "\n".join(lines) + \
        "\nAnswer again with only the corrected JSON object."


@dataclass(frozen=True)
class AttemptResult:
    raw: str | None
    cost_microcredits: int | None = None  # settled cost; None = unknown (the reserved bound is kept)


@dataclass(frozen=True)
class AttemptRecord:
    attempt: int
    kind: Literal["initial", "repair"]
    reserved_microcredits: int
    settled_microcredits: int | None
    problems: tuple[Problem, ...] = ()
    error_kind: str | None = None


@dataclass(frozen=True)
class StructuredOutcome:
    status: Literal["VALID", "HELD"]
    reason: str
    value: dict[str, Any] | None
    attempts: tuple[AttemptRecord, ...] = ()
    problems: tuple[Problem, ...] = ()
    reserved_total_microcredits: int = 0
    charged_total_microcredits: int = 0  # settled where known, else the reserved bound (never assumed 0)
    calls: int = 0
    synthetic: bool = field(default=True)

    @property
    def repairs_used(self) -> int:
        return sum(1 for a in self.attempts if a.kind == "repair")


def attempts_bound(request: ProviderRequest, rate: RateSnapshot | None, *, max_repairs: int) -> int | None:
    """Worst-case reservation for the initial attempt + ``max_repairs`` re-asks (None = unknown -> refuse)."""
    from brain_nexus.connectors.gateway_policy import estimate_cost

    if not 0 <= max_repairs <= MAX_REPAIRS:
        raise ValueError(f"max_repairs must be 0..{MAX_REPAIRS}")
    one = estimate_cost(request, rate)
    return None if one is None else one * (1 + max_repairs)


AttemptBound = int | None | Callable[[int, str | None], int | None]
AttemptValidator = Callable[[int, AttemptResult], Validation]
# Mission 38 lane C: ``before_attempt(attempt)`` runs before every attempt's reservation and call; a non-empty return
# value (e.g. ``"CANCELLED: ..."``, ``"KILL_SWITCH: ..."``) stops the loop HELD with that reason and nothing is sent.
BeforeAttempt = Callable[[int], str | None]


def run_with_repair(schema: dict[str, Any] | None, call: Callable[[int, str | None], AttemptResult], *,
                    max_repairs: int = DEFAULT_MAX_REPAIRS, per_attempt_bound: AttemptBound,
                    budget_microcredits: int | None, synthetic: bool = True,
                    validate: AttemptValidator | None = None,
                    before_attempt: BeforeAttempt | None = None) -> StructuredOutcome:
    """Bounded ask -> validate -> repair loop. ``call(attempt, repair_text)`` performs exactly one request (through
    the gateway in production; a fake in tests). ``per_attempt_bound`` is the pre-call cost bound of one attempt, or
    (Mission 37 lane A1) a callable ``bound(attempt, repair_text)`` giving each attempt's own bound (a repair request is
    longer than the initial one); ``budget_microcredits`` the reservation available to this task (None = unknown ->
    HELD before any call). ``validate(attempt, result)`` (Mission 37 lane A1) replaces the JSON-subset validation for
    callers with their own deterministic validator (``model_tasks``: pydantic schema + provenance + output guard);
    ``schema`` may then be None. The loop, the bounds and the HELD reasons are the same either way."""
    if not isinstance(max_repairs, int) or isinstance(max_repairs, bool) or not 0 <= max_repairs <= MAX_REPAIRS:
        raise ValueError(f"max_repairs must be an integer 0..{MAX_REPAIRS}")
    if validate is None:
        if schema is None:
            raise ValueError("schema is required without a validate callable")
        json_subset.check_schema(schema)
    records: list[AttemptRecord] = []
    reserved = charged = 0
    repair_text: str | None = None
    last: tuple[Problem, ...] = ()

    def held(reason: str) -> StructuredOutcome:
        return StructuredOutcome("HELD", reason, None, tuple(records), last, reserved, charged, len(records),
                                 synthetic)

    for n in range(1 + max_repairs):  # the only loop: at most 1 + max_repairs iterations, whatever the callbacks do
        if before_attempt is not None:
            try:
                stop = before_attempt(n)
            except Exception as e:  # noqa: BLE001 - a pre-flight that cannot answer is a closed gate
                stop = f"PREFLIGHT_UNAVAILABLE: {type(e).__name__}; nothing sent"
            if stop:
                return held(str(stop)[:300])
        try:
            bound = per_attempt_bound(n, repair_text) if callable(per_attempt_bound) else per_attempt_bound
        except Exception:  # noqa: BLE001 - an estimate that raises is an unknown bound (fail closed)
            bound = None
        if (bound is None or not isinstance(bound, int) or isinstance(bound, bool) or bound < 0
                or budget_microcredits is None):
            return held("COST_UNKNOWN: no pre-call bound or budget; nothing sent")
        if reserved + bound > budget_microcredits:
            return held(f"BUDGET_EXHAUSTED: attempt {n + 1} needs {bound} µcr, "
                        f"{budget_microcredits - reserved} left; nothing sent")
        reserved += bound
        kind: Literal["initial", "repair"] = "initial" if n == 0 else "repair"
        try:
            res = call(n, repair_text)
        except ProviderError as e:
            from brain_nexus.connectors.adapters.openai_errors import disposition_of

            disp = disposition_of(e)
            charged += bound if disp == "UNCERTAIN" else 0
            records.append(AttemptRecord(n, kind, bound, None, (), e.kind.value))
            return held("PROVIDER_UNCERTAIN: outcome unknown after submission; reconcile, never re-sent"
                        if disp == "UNCERTAIN" else f"PROVIDER_FAILED: {e.kind.value} (the gateway owns retries)")
        settled = res.cost_microcredits
        if settled is not None and (not isinstance(settled, int) or isinstance(settled, bool) or settled < 0):
            settled = None
        charged += bound if settled is None else settled
        try:
            v = validate(n, res) if validate is not None else validate_output(res.raw, schema or {})
        except Exception as e:  # noqa: BLE001 - a validator that raises never loops and never accepts
            records.append(AttemptRecord(n, kind, bound, settled, (Problem("OTHER", "", "validator error"),)))
            last = records[-1].problems
            return held(f"VALIDATOR_ERROR: {type(e).__name__}; the answer was not accepted and not repaired")
        records.append(AttemptRecord(n, kind, bound, settled, v.problems))
        if settled is not None and settled > bound:
            last = v.problems
            return held("SETTLED_OVER_BOUND: actual cost exceeded the pre-call bound; human reconciliation")
        if v.ok:
            return StructuredOutcome("VALID", "VALID" if n == 0 else f"VALID_AFTER_{n}_REPAIR(S)", v.value,
                                     tuple(records), (), reserved, charged, len(records), synthetic)
        last = v.problems
        if v.terminal:  # Mission 38 lane C: never re-ask the model to "repair" a deterministic claim finding
            return held(str(v.terminal)[:300])
        repair_text = repair_instructions(v.problems)
    classes = ",".join(sorted({p.cls for p in last}))
    return held(f"OUTPUT_INVALID_AFTER_REPAIRS: {max_repairs} repair(s) used; last problems {classes}")


__all__ = ["AttemptBound", "AttemptRecord", "BeforeAttempt", "AttemptResult", "AttemptValidator", "DEFAULT_MAX_REPAIRS", "MAX_REPAIRS", "Problem", "StructuredOutcome",
           "Validation", "attempts_bound", "normalize_raw", "repair_instructions", "run_with_repair",
           "validate_output"]
