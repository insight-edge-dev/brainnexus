"""Deterministic provider-gateway policy (batch 5, lane A). Pure functions + settings; no I/O except the optional
local config loader. Nothing here authorizes spend or makes a network call.

* ``GatewaySettings``: timeouts, retry/backoff, circuit breaker, concurrency, mock budget limits, credential
  *references* and (only from an ignored local file) registry decision overrides. Safe defaults; real execution
  is never enabled by default.
* ``real_execution_enabled``: the environment emergency switch (``BN_PROVIDER_REAL_ENABLED=1``; ``BN_ENV=test``
  never enables real).
* cost estimation / actual cost from a ``RateSnapshot`` (unknown => ``None``, never 0).
* request and response validation (operation-specific; a small, fail-closed JSON-Schema subset validator).
* ``safe_text``: every message that may reach audit/logs/responses goes through ``core.redaction``.
"""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from brain_nexus.config.settings import REPO_ROOT
from brain_nexus.connectors.provider_types import (
    MediaKind,
    Operation,
    ProviderRequest,
    ProviderResponse,
    RateSnapshot,
    SecretRef,
    Usage,
)
from brain_nexus.core.redaction import redact

REAL_ENABLED_ENV = "BN_PROVIDER_REAL_ENABLED"
CONFIG_ENV = "BN_PROVIDER_GATEWAY_CONFIG"
DEFAULT_CONFIG_PATH = REPO_ROOT / ".local" / "provider_gateway.json"  # .local/ is git-ignored
MAX_MESSAGE_CHARS = 300


def safe_text(value: Any, limit: int = MAX_MESSAGE_CHARS) -> str:
    """Redacted, bounded text for audit details, logs and responses."""
    s = redact(str(value if value is not None else ""))
    return s if len(s) <= limit else s[: limit - 3] + "..."


def real_execution_enabled(environ: Mapping[str, str] | None = None) -> bool:
    """Emergency switch. Off unless BN_PROVIDER_REAL_ENABLED is exactly "1"; BN_ENV=test never enables real."""
    env = os.environ if environ is None else environ
    return env.get(REAL_ENABLED_ENV) == "1" and env.get("BN_ENV", "dev") != "test"


# ---- settings -------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class ProviderTimeouts:
    connect_timeout_s: float = 5.0
    request_timeout_s: float = 60.0


@dataclass(frozen=True)
class StagedLimits:
    """Mock-only optional limits (the real ones come from the approved ``spend_limits`` row). None = no limit."""

    per_request_max_microcredits: int | None = None
    per_run_max_microcredits: int | None = None
    daily_max_microcredits: int | None = None


@dataclass(frozen=True)
class GatewaySettings:
    timeouts: Mapping[str, ProviderTimeouts] = field(default_factory=dict)
    default_timeouts: ProviderTimeouts = ProviderTimeouts()
    total_deadline_s: float = 180.0          # whole logical request, all attempts + backoff
    max_attempts: int = 3                    # T23: three bounded attempts for transient failures
    backoff_base_s: float = 0.5
    backoff_max_s: float = 20.0
    retry_after_cap_s: float = 30.0
    circuit_failure_threshold: int = 5
    circuit_cooldown_s: float = 30.0
    max_concurrency: Mapping[str, int] = field(default_factory=dict)
    default_max_concurrency: int = 4
    mock_limits: StagedLimits = StagedLimits()
    credential_refs: Mapping[str, SecretRef] = field(default_factory=dict)  # names/refs only, never values
    # Only ever set from the ignored local file (see load_gateway_settings); empty by default.
    registry_decision_overrides: Mapping[str, str] = field(default_factory=dict)
    source: str = "DEFAULTS"

    def timeouts_for(self, provider_id: str) -> ProviderTimeouts:
        return self.timeouts.get(provider_id, self.default_timeouts)

    def concurrency_for(self, provider_id: str) -> int:
        return max(1, int(self.max_concurrency.get(provider_id, self.default_max_concurrency)))

    def __post_init__(self) -> None:
        if not 1 <= self.max_attempts <= 10:  # provider_requests.attempts CHECK <= 10
            raise ValueError("max_attempts must be in 1..10")
        if self.total_deadline_s <= 0 or self.backoff_base_s < 0 or self.backoff_max_s < 0:
            raise ValueError("deadline/backoff must be non-negative")


_ALLOWED_OVERRIDE_DECISIONS = {"APPROVED", "CORE_AFTER_APPROVAL", "DISABLED"}


def load_gateway_settings(path: str | Path | None = None, environ: Mapping[str, str] | None = None) -> GatewaySettings:
    """Settings from the git-ignored local JSON file (``.local/provider_gateway.json`` or ``BN_PROVIDER_GATEWAY_CONFIG``).

    Missing file => safe defaults. Under ``BN_ENV=test`` the implicit file is never read (only an explicit path).
    The file may hold timeouts, retry, concurrency, credential *references* and registry decision overrides; it
    must never hold a secret value (a value that looks like one is refused).
    """
    env = os.environ if environ is None else environ
    if path is None:
        if env.get("BN_ENV", "dev") == "test":
            return GatewaySettings()
        path = env.get(CONFIG_ENV) or DEFAULT_CONFIG_PATH
    p = Path(path)
    if not p.is_file():
        return GatewaySettings()
    raw = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("provider gateway config must be a JSON object")
    from brain_nexus.core.redaction import scan

    if scan(raw):
        raise ValueError("provider gateway config contains a secret-like value; store only env var names")
    kw: dict[str, Any] = {"source": "LOCAL_FILE"}
    for k in ("total_deadline_s", "backoff_base_s", "backoff_max_s", "retry_after_cap_s", "circuit_cooldown_s"):
        if k in raw:
            kw[k] = float(raw[k])
    for k in ("max_attempts", "circuit_failure_threshold", "default_max_concurrency"):
        if k in raw:
            kw[k] = int(raw[k])
    if "timeouts" in raw:
        kw["timeouts"] = {pid: ProviderTimeouts(float(v.get("connect_timeout_s", 5.0)),
                                                float(v.get("request_timeout_s", 60.0)))
                          for pid, v in dict(raw["timeouts"]).items()}
    if "max_concurrency" in raw:
        kw["max_concurrency"] = {pid: int(v) for pid, v in dict(raw["max_concurrency"]).items()}
    if "credential_refs" in raw:
        kw["credential_refs"] = {pid: SecretRef.model_validate(v) for pid, v in dict(raw["credential_refs"]).items()}
    if "registry_decision_overrides" in raw:
        ov = {str(pid): str(v) for pid, v in dict(raw["registry_decision_overrides"]).items()}
        bad = [v for v in ov.values() if v not in _ALLOWED_OVERRIDE_DECISIONS]
        if bad:
            raise ValueError(f"unsupported registry decision override(s): {sorted(set(bad))}")
        kw["registry_decision_overrides"] = ov
    return GatewaySettings(**kw)


# ---- retry / backoff ------------------------------------------------------------------------------------------
def backoff_delay(attempt: int, s: GatewaySettings, rand: float, retry_after_s: float | None = None) -> float:
    """Delay before attempt ``attempt + 1`` (attempt counts from 1). Full jitter; Retry-After honoured.

    Home lane A (2026-12-21), intentional behaviour change: a Retry-After longer than ``retry_after_cap_s`` used to be
    shortened to the cap, i.e. the gateway retried *before* the provider said it may. It now returns ``math.inf``
    (never retry earlier than told); the gateway's deadline check then stops with DEADLINE_EXCEEDED and releases the
    reservation (nothing was charged). The wait is therefore always max(jitter, Retry-After) and bounded by the cap.
    """
    ceiling = min(s.backoff_max_s, s.backoff_base_s * (2 ** max(0, attempt - 1)))
    delay = max(0.0, min(1.0, rand)) * ceiling
    if retry_after_s is not None and retry_after_s > 0:
        if float(retry_after_s) > s.retry_after_cap_s:
            return math.inf
        delay = max(delay, float(retry_after_s))
    return delay


def retry_after_exceeds_cap(retry_after_s: float | None, s: GatewaySettings) -> bool:
    return retry_after_s is not None and float(retry_after_s) > s.retry_after_cap_s


# ---- cost -----------------------------------------------------------------------------------------------------
def _text_chars(r: ProviderRequest) -> int:
    n = sum(len(t) for t in r.input_texts)
    for m in r.messages:
        n += sum(len(p.text or "") for p in m.parts)
    if r.json_schema is not None:
        n += len(json.dumps(r.json_schema, sort_keys=True))
    return n


def estimated_units(r: ProviderRequest, unit: str) -> tuple[int, int] | None:
    """Upper-bound (input, output) units for a request in ``unit``; ``None`` = cannot estimate (fail closed)."""
    chars = _text_chars(r)
    image_parts = sum(1 for m in r.messages for p in m.parts if p.kind == "image_ref")
    if unit in ("token", "1k_tokens"):
        if r.operation in (Operation.IMAGE, Operation.SPEECH, Operation.VIDEO):
            return None  # token pricing for media output is not estimable here
        # Conservative: one token per 2 chars (+ overhead per message), images need their own rate => refuse.
        if image_parts:
            return None
        tin = math.ceil(chars / 2) + 16 * max(1, len(r.messages))
        tout = 0 if r.operation is Operation.EMBEDDING else r.max_output_units
        if unit == "1k_tokens":
            return math.ceil(tin / 1000), math.ceil(tout / 1000)
        return tin, tout
    if unit == "character":
        return (chars, 0) if r.operation is Operation.SPEECH else None
    if unit == "image":
        if r.operation is not Operation.IMAGE:
            return None
        n = r.options.get("n", 1)
        return (0, int(n)) if isinstance(n, int) and 1 <= n <= 10 else None
    if unit == "second":
        d = r.options.get("max_duration_s")
        ok = isinstance(d, int) and not isinstance(d, bool) and 0 < d <= MAX_VIDEO_DURATION_S
        return (0, int(d)) if ok else None
    return None


def estimate_cost(r: ProviderRequest, rate: RateSnapshot | None) -> int | None:
    if rate is None:
        return None
    if rate.source != "SYNTHETIC" and rate.unit in ("token", "1k_tokens"):
        return strict_token_estimate(r, rate)  # Final mission fm-2-ai: real money => strict upper bound
    units = estimated_units(r, rate.unit)
    if units is None:
        return None
    tin, tout = units
    if (tin and rate.input_microcredits_per_unit is None) or (tout and rate.output_microcredits_per_unit is None):
        return None
    return tin * (rate.input_microcredits_per_unit or 0) + tout * (rate.output_microcredits_per_unit or 0)


# ---- Final mission fm-2-ai: strict token bound for non-synthetic (money) rates ----------------------------------
# ``estimated_units`` assumes ~2 characters per token. That is not an upper bound: digits, punctuation and non-Latin
# scripts can take one token per character or more, so an actual charge could exceed the reservation. For any rate
# that is not SYNTHETIC the input is bounded by UTF-8 BYTES instead (a byte-level BPE tokenizer never emits more
# tokens than input bytes), plus a fixed per-message framing allowance. Output is bounded by ``max_output_units``,
# which the adapter sends as the provider's hard output limit (Responses ``max_output_tokens`` includes reasoning
# tokens; Realtime ``max_output_tokens`` includes audio tokens). Image INPUT parts need the rate's owner-verified
# ``image_input_max_units_per_image``; SPEECH needs ``audio_output_microcredits_per_unit`` (Realtime speech), and its
# output is priced at max(text output, audio output). Image GENERATION is never token-estimable (per-image ceilings).
MESSAGE_FRAMING_UNITS = 16
SPEECH_FRAMING_UNITS = 256  # Realtime session framing + the adapter's fixed read-aloud instruction (< 200 bytes)


def _nonneg(v: int | None) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def strict_token_estimate(r: ProviderRequest, rate: RateSnapshot) -> int | None:
    i_rate, o_rate = _nonneg(rate.input_microcredits_per_unit), _nonneg(rate.output_microcredits_per_unit)
    if i_rate is None or o_rate is None or rate.unit not in ("token", "1k_tokens"):
        return None
    if r.operation in (Operation.IMAGE, Operation.VIDEO):
        return None  # media generation is priced per image / per second, never by tokens
    text_bytes = sum(len(t.encode("utf-8")) for t in r.input_texts)
    text_bytes += sum(len((p.text or "").encode("utf-8")) for m in r.messages for p in m.parts)
    if r.json_schema is not None:
        text_bytes += len(json.dumps(r.json_schema, sort_keys=True).encode("utf-8"))
    image_parts = sum(1 for m in r.messages for p in m.parts if p.kind == "image_ref")
    tin = text_bytes + MESSAGE_FRAMING_UNITS * max(1, len(r.messages))
    if image_parts:
        per_image = _nonneg(rate.image_input_max_units_per_image)
        if not per_image:
            return None  # no owner-verified bound for input images: refuse (COST_UNKNOWN)
        tin += image_parts * per_image
    out_rate = o_rate
    if r.operation is Operation.SPEECH:
        a_rate = _nonneg(rate.audio_output_microcredits_per_unit)
        if a_rate is None:
            return None  # token-priced speech without an audio output price: not boundable
        out_rate = max(o_rate, a_rate)
        tin += SPEECH_FRAMING_UNITS + len(str(r.options.get("instructions") or "").encode("utf-8"))
    tout = 0 if r.operation is Operation.EMBEDDING else r.max_output_units
    # Home lane A (2026-12-21): the bound must dominate ``usage_cost_b8a.actual_cost`` for EVERY usage split.
    # * Prompt-cache writes are billed ABOVE the input rate (gpt-6-luna 0.10 vs 0.125 USD/1M): price every input
    #   unit at the highest configured input-side rate (input, cache write, cached).
    # * ``1k_tokens``: settlement rounds each billed bucket up separately (fresh, cached, cache-write input; text and
    #   audio output), so the sum of ceilings can exceed the ceiling of the sum by (buckets - 1) units. Add that
    #   headroom (2 input units; 1 output unit when audio is priced separately).
    in_rate = max(i_rate, _nonneg(rate.cache_write_microcredits_per_unit) or 0,
                  _nonneg(rate.cached_input_microcredits_per_unit) or 0)
    if rate.unit == "1k_tokens":
        in_units = math.ceil(tin / 1000) + 2
        out_units = math.ceil(tout / 1000) + (1 if tout and r.operation is Operation.SPEECH else 0)
        return in_units * in_rate + out_units * out_rate
    return tin * in_rate + tout * out_rate


def actual_cost(u: Usage, rate: RateSnapshot | None) -> int | None:
    """Cost from reported usage x rate; ``None`` when usage or a needed rate is missing (=> keep the estimate)."""
    if rate is None or u.input_units is None or u.output_units is None:
        return None
    if (u.input_units and rate.input_microcredits_per_unit is None) or \
            (u.output_units and rate.output_microcredits_per_unit is None):
        return None
    return u.input_units * (rate.input_microcredits_per_unit or 0) + u.output_units * (rate.output_microcredits_per_unit or 0)


def rate_admissible(rate: RateSnapshot | None, *, real: bool) -> bool:
    """A real request needs an owner-verified rate; the mock path accepts its synthetic rate."""
    if rate is None:
        return False
    if real:
        return rate.source == "OWNER_VERIFIED"
    return rate.source == "SYNTHETIC"


# ---- JSON Schema subset (fail closed) -------------------------------------------------------------------------
_ANNOTATIONS = {"title", "description", "$schema", "$id", "default", "examples", "$comment"}
_SUPPORTED = _ANNOTATIONS | {"type", "properties", "required", "additionalProperties", "items", "enum", "const",
                             "minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems"}
_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def schema_problem(schema: Any, path: str = "$") -> str | None:
    """None when the schema only uses the supported subset, else the first problem (unsupported => refuse)."""
    if not isinstance(schema, dict):
        return f"{path}: schema must be an object"
    extra = set(schema) - _SUPPORTED
    if extra:
        return f"{path}: unsupported schema keyword(s) {sorted(extra)}"
    t = schema.get("type")
    for one in (t if isinstance(t, list) else [t] if t is not None else []):
        if one not in _TYPES and one not in ("integer", "number"):
            return f"{path}: unsupported type {one!r}"
    for k, sub in (schema.get("properties") or {}).items():
        if (p := schema_problem(sub, f"{path}.{k}")) is not None:
            return p
    ap = schema.get("additionalProperties")
    if isinstance(ap, dict) and (p := schema_problem(ap, f"{path}.*")) is not None:
        return p
    if "items" in schema and (p := schema_problem(schema["items"], f"{path}[]")) is not None:
        return p
    return None


def _type_ok(v: Any, t: str) -> bool:
    if t == "integer":
        return isinstance(v, int) and not isinstance(v, bool)
    if t == "number":
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    return isinstance(v, _TYPES[t])


def schema_errors(v: Any, schema: dict[str, Any], path: str = "$", limit: int = 5) -> list[str]:
    errs: list[str] = []
    t = schema.get("type")
    if t is not None:
        ts = t if isinstance(t, list) else [t]
        if not any(_type_ok(v, x) for x in ts):
            return [f"{path}: expected {ts}"]
    if "const" in schema and v != schema["const"]:
        errs.append(f"{path}: const mismatch")
    if "enum" in schema and v not in schema["enum"]:
        errs.append(f"{path}: not in enum")
    if isinstance(v, str):
        if len(v) < schema.get("minLength", 0) or len(v) > schema.get("maxLength", 10**9):
            errs.append(f"{path}: length out of range")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if ("minimum" in schema and v < schema["minimum"]) or ("maximum" in schema and v > schema["maximum"]):
            errs.append(f"{path}: value out of range")
    if isinstance(v, dict):
        props = schema.get("properties") or {}
        for k in schema.get("required") or []:
            if k not in v:
                errs.append(f"{path}: missing {k!r}")
        ap = schema.get("additionalProperties", True)
        for k, item in v.items():
            if k in props:
                errs.extend(schema_errors(item, props[k], f"{path}.{k}", limit))
            elif ap is False:
                errs.append(f"{path}: unexpected key")
            elif isinstance(ap, dict):
                errs.extend(schema_errors(item, ap, f"{path}.*", limit))
    if isinstance(v, list):
        if len(v) < schema.get("minItems", 0) or len(v) > schema.get("maxItems", 10**9):
            errs.append(f"{path}: item count out of range")
        if isinstance(schema.get("items"), dict):
            for i, item in enumerate(v):
                errs.extend(schema_errors(item, schema["items"], f"{path}[{i}]", limit))
                if len(errs) >= limit:
                    break
    return errs[:limit]


# ---- request / response validation ----------------------------------------------------------------------------
# 2026-12-21 (HeyGen lane): VIDEO bounds. HeyGen v3 documents a 5,000-character script limit and 30 minutes per
# scene (developers.heygen.com/docs/usage-limits, AI-read 2026-12-21); the sandbox pilot bound is far lower.
MAX_VIDEO_SCRIPT_CHARS = 5000
MAX_VIDEO_DURATION_S = 1800
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def video_request_problem(r: ProviderRequest) -> str | None:
    """Shape check for a VIDEO request: an avatar clip, or (Mission 44) a generated clip or composition."""
    if r.provider_id == "elevenlabs":  # Mission 45: the second engine for scenes
        from brain_nexus.connectors.adapters.elevenlabs_flows import problem

        return problem(r)
    if "clip_kind" in r.options:
        from brain_nexus.connectors.adapters.heygen_studio import clip_problem

        return clip_problem(r)
    if len(r.input_texts) != 1 or not r.input_texts[0].strip():
        return "a video request carries exactly one non-empty script in input_texts"
    if len(r.input_texts[0]) > MAX_VIDEO_SCRIPT_CHARS:
        return f"video script exceeds {MAX_VIDEO_SCRIPT_CHARS} characters"
    if r.messages:
        return "video requests carry the script in input_texts only"
    # Mission 39 lane E: an externally generated narration (``audio_asset_id``, HeyGen v3 "Mutually exclusive with
    # script") replaces the HeyGen voice; the script still travels as the transcript (bounds, captions, audit).
    # ``audio_sha256`` = brand-store narration the adapter uploads itself (inside the gateway call).
    audio = r.options.get("audio_asset_id")
    if audio is not None and (not isinstance(audio, str) or not _VIDEO_ID.match(audio)):
        return "options.audio_asset_id must be a provider id token"
    sha = r.options.get("audio_sha256")
    if sha is not None and (not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha)):
        return "options.audio_sha256 must be a sha256 hex digest"
    if audio is not None and sha is not None:
        return "give audio_asset_id or audio_sha256, not both"
    audio = audio if audio is not None else sha
    for k in ("avatar_id",) if audio is not None else ("avatar_id", "voice_id"):
        v = r.options.get(k)
        if not isinstance(v, str) or not _VIDEO_ID.match(v):
            return f"options.{k} is required and must be a provider id token"
    d = r.options.get("max_duration_s")
    if not (isinstance(d, int) and not isinstance(d, bool) and 0 < d <= MAX_VIDEO_DURATION_S):
        return "options.max_duration_s (bounded integer seconds) is required"
    return None


# Home lane A (2026-12-21): OpenAI strict Structured Outputs limits (guides/structured-outputs, AI-read 2026-12-21,
# partly from a fetched summary of the page; NOT owner-verified): "Schemas support up to 10 levels of nesting";
# "5,000 object properties" per root schema / definition; "1,000 values per schema" for enums; the root must be an
# object; strict mode needs every property listed in ``required`` and ``additionalProperties: false`` on every object.
# The adapter always sends ``strict: true``, so a schema outside these rules would only earn a 400 after the
# reservation: refuse it before anything is reserved or sent.
OPENAI_SCHEMA_MAX_DEPTH = 10
OPENAI_SCHEMA_MAX_PROPERTIES = 5000
OPENAI_SCHEMA_MAX_ENUM_VALUES = 1000


def openai_structured_schema_problem(schema: Any) -> str | None:
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return "SCHEMA_ROOT_NOT_OBJECT: the root of a strict schema must be an object"
    if "anyOf" in schema:
        return "SCHEMA_ROOT_ANYOF: root-level anyOf is not allowed"
    counts = {"props": 0, "enum": 0}

    def walk(node: Any, depth: int, path: str) -> str | None:
        if not isinstance(node, dict):
            return None
        if isinstance(node.get("enum"), list):
            counts["enum"] += len(node["enum"])
        props = node.get("properties")
        t = node.get("type")
        is_obj = t == "object" or (isinstance(t, list) and "object" in t) or isinstance(props, dict)
        # nesting levels = containers (objects / arrays); a scalar leaf adds no level (interpretation, documented)
        if (is_obj or isinstance(node.get("items"), dict)) and depth > OPENAI_SCHEMA_MAX_DEPTH:
            return f"SCHEMA_TOO_DEEP: more than {OPENAI_SCHEMA_MAX_DEPTH} nesting levels at {path}"
        if is_obj:
            props = props if isinstance(props, dict) else {}
            counts["props"] += len(props)
            if node.get("additionalProperties") is not False:
                return f"SCHEMA_NOT_STRICT: additionalProperties must be false at {path}"
            if set(node.get("required") or []) != set(props):
                return f"SCHEMA_NOT_STRICT: every property must be required at {path}"
            for k, sub in props.items():
                if (p := walk(sub, depth + 1, f"{path}.{k}")) is not None:
                    return p
        if isinstance(node.get("items"), dict) and (p := walk(node["items"], depth + 1, f"{path}[]")) is not None:
            return p
        for i, alt in enumerate(node.get("anyOf") or []):
            if (p := walk(alt, depth, f"{path}|{i}")) is not None:
                return p
        for name, d in (node.get("$defs") or node.get("definitions") or {}).items():
            if (p := walk(d, 1, f"$defs.{name}")) is not None:
                return p
        return None

    if (p := walk(schema, 1, "$")) is not None:
        return p
    if counts["props"] > OPENAI_SCHEMA_MAX_PROPERTIES:
        return f"SCHEMA_TOO_MANY_PROPERTIES: {counts['props']} > {OPENAI_SCHEMA_MAX_PROPERTIES}"
    if counts["enum"] > OPENAI_SCHEMA_MAX_ENUM_VALUES:
        return f"SCHEMA_TOO_MANY_ENUM_VALUES: {counts['enum']} > {OPENAI_SCHEMA_MAX_ENUM_VALUES}"
    return None


def request_problem(r: ProviderRequest, supported: frozenset[Operation] | None = None) -> tuple[str, str] | None:
    """(reason, message) when the request is inadmissible; None when valid."""
    if supported is not None and r.operation not in supported:
        return "UNSUPPORTED_OPERATION", f"operation {r.operation.value!r} is not supported by this adapter"
    op = r.operation
    if op in (Operation.TEXT, Operation.STRUCTURED, Operation.REASONING) and not r.messages:
        return "REQUEST_INVALID", "messages are required"
    if op in (Operation.EMBEDDING, Operation.SPEECH) and not r.input_texts:
        return "REQUEST_INVALID", "input_texts are required"
    if op is Operation.IMAGE and not (r.messages or r.input_texts):
        return "REQUEST_INVALID", "an image prompt is required"
    if op is Operation.IMAGE and r.provider_id == "openai":
        # Home lane A (2026-12-21): exactly the sizes/qualities/counts the GPT-image docs allow (AI-read 2026-12-21)
        from brain_nexus.connectors.model_routing import openai_image_request_problem

        if (p := openai_image_request_problem(dict(r.options))) is not None:
            return "REQUEST_INVALID", p
    if op is Operation.IMAGE and r.provider_id == "elevenlabs":
        from brain_nexus.connectors.adapters.elevenlabs_flows import problem

        if (p := problem(r)) is not None:
            return "REQUEST_INVALID", p
    if op is Operation.VIDEO and (p := video_request_problem(r)) is not None:
        return "REQUEST_INVALID", p
    if op is Operation.SPEECH and r.provider_id == "heygen":
        from brain_nexus.connectors.adapters.heygen_studio import speech_problem

        if (p := speech_problem(r)) is not None:
            return "REQUEST_INVALID", p
    if op is Operation.STRUCTURED and (r.json_schema is None or not r.schema_name):
        return "REQUEST_INVALID", "structured requests need json_schema and schema_name"
    if r.json_schema is not None and (p := schema_problem(r.json_schema)) is not None:
        return "REQUEST_INVALID", p
    if r.provider_id == "openai" and r.json_schema is not None and op in (Operation.STRUCTURED, Operation.REASONING) \
            and (p := openai_structured_schema_problem(r.json_schema)) is not None:
        return "REQUEST_INVALID", p
    if not all(m.trusted for m in r.messages if m.role in ("system", "developer")):
        return "REQUEST_INVALID", "system/developer messages must be trusted (untrusted input is never instructions)"
    return None


def response_problem(r: ProviderRequest, resp: ProviderResponse, *, synthetic: bool) -> str | None:
    """None when the response satisfies the request contract, else a short (non-secret) reason."""
    if resp.idempotency_key != r.idempotency_key or resp.provider_id != r.provider_id or resp.operation != r.operation:
        return "response does not match the request (key/provider/operation)"
    if resp.synthetic is not synthetic:
        return "response synthetic flag does not match the adapter"
    op = r.operation
    if op is Operation.TEXT and not (resp.output_text and resp.output_text.strip()):
        return "empty text output"
    if op is Operation.REASONING and not ((resp.output_text and resp.output_text.strip()) or resp.output_json):
        return "empty reasoning output"
    if op is Operation.STRUCTURED or (op is Operation.REASONING and r.json_schema is not None):
        if resp.output_json is None:
            return "structured output missing"
        if r.json_schema is not None and (errs := schema_errors(resp.output_json, r.json_schema)):
            return "structured output failed schema: " + "; ".join(errs)
    if op is Operation.EMBEDDING:
        e = resp.embeddings
        if not e or len(e) != len(r.input_texts):
            return "embedding count does not match input"
        dim = len(e[0])
        if dim == 0 or any(len(v) != dim for v in e) or any(not math.isfinite(x) for v in e for x in v):
            return "embedding vectors invalid"
    if op in (Operation.IMAGE, Operation.SPEECH, Operation.VIDEO):
        want = {Operation.IMAGE: MediaKind.IMAGE, Operation.SPEECH: MediaKind.AUDIO}.get(op, MediaKind.VIDEO)
        if resp.asset is None or resp.asset.kind is not want:
            return f"{want.value} asset reference missing"
        if resp.asset.synthetic is not synthetic:
            return "asset synthetic flag does not match the adapter"
    return None


__all__ = [
    "REAL_ENABLED_ENV", "CONFIG_ENV", "DEFAULT_CONFIG_PATH", "GatewaySettings", "ProviderTimeouts", "StagedLimits",
    "load_gateway_settings", "real_execution_enabled", "backoff_delay", "estimate_cost", "estimated_units",
    "strict_token_estimate", "video_request_problem", "MAX_VIDEO_SCRIPT_CHARS", "MAX_VIDEO_DURATION_S",
    "actual_cost", "rate_admissible", "schema_problem", "schema_errors", "request_problem", "response_problem",
    "safe_text", "openai_structured_schema_problem", "retry_after_exceeds_cap",
]
