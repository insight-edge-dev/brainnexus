"""Configurable model routing (batch 5 lane B).

Model ids and prices are **configuration, never code**. The committed template
``apps/backend/config/providers.example.json`` has every ``model_id`` and rate ``null`` (``source: PENDING_OWNER``);
the owner-verified copy lives in the git-ignored ``.local/providers.json`` (``BN_PROVIDER_CONFIG``).

Routing rule (deterministic; the LLM never chooses its model):

1. ``target`` = the request's ``complexity``, lowered to ``options["max_complexity"]`` when that is given
   (order SIMPLE < STANDARD < COMPLEX; an invalid value is ``INVALID_REQUEST``).
2. Candidates are the configured routes for (provider, operation) at ``target``, then each lower complexity in turn.
   Routing **never steps up** to a more capable (more expensive) model.
3. A candidate is skipped when its ``model_id`` is ``null`` (PENDING_OWNER). When ``rates`` are supplied
   (budget-aware mode, which the gateway and the smoke script use), a candidate is also skipped when its model has no
   rate snapshot, a ``null`` rate, or a ``PENDING_OWNER`` rate (unknown price is inadmissible, never priced at 0).
4. First admissible candidate wins. Otherwise: no route for (provider, operation) -> ``UNSUPPORTED``; routes exist but
   none has a model -> ``NOT_AUTHORIZED "route PENDING_OWNER"``; models exist but no known rate ->
   ``NOT_AUTHORIZED "rate UNKNOWN"``.
5. A request that already carries ``model_id`` is accepted only if that id is a configured, non-pending route for the
   same (provider, operation) (callers cannot smuggle a model in).
"""

from __future__ import annotations

import json
import re
import math
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from brain_nexus.connectors.provider_types import (
    Complexity,
    ErrorKind,
    ModelRoute,
    Operation,
    ProviderError,
    ProviderRequest,
    RateSnapshot,
)

_ORDER = [Complexity.SIMPLE, Complexity.STANDARD, Complexity.COMPLEX]
# Batch 9 lane 1: AI_DOCS_READ = a route generated from AI-read official docs (scripts/prepare_provider_config.py).
# It is never routable: its model id is withheld from routing until a named owner verifies it (OWNER_VERIFIED).
AI_DOCS_READ = "AI_DOCS_READ"
_ROUTE_SOURCES = {"PENDING_OWNER", "OWNER_VERIFIED", "SYNTHETIC", AI_DOCS_READ}


class ProviderConfigError(ValueError):
    """The provider configuration file is malformed (never echoes values)."""


def load_config(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError as e:
        raise ProviderConfigError(f"provider config unreadable: {p.name}") from e
    try:
        data = tomllib.loads(raw.decode("utf-8")) if p.suffix == ".toml" else json.loads(raw)
    except (ValueError, UnicodeDecodeError) as e:
        raise ProviderConfigError(f"provider config is not valid {'TOML' if p.suffix == '.toml' else 'JSON'}") from e
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        raise ProviderConfigError("provider config schema_version must be 1")
    return data


def routes_from(data: dict[str, Any]) -> tuple[ModelRoute, ...]:
    out = []
    for i, r in enumerate(data.get("routes", [])):
        if not isinstance(r, dict):
            raise ProviderConfigError(f"routes[{i}] must be an object")
        r = dict(r)
        source = r.pop("source", "PENDING_OWNER")
        if source not in _ROUTE_SOURCES:
            raise ProviderConfigError(f"routes[{i}].source invalid")
        try:
            route = ModelRoute(**r)
        except Exception as e:  # noqa: BLE001 - pydantic detail may echo values
            raise ProviderConfigError(f"routes[{i}] invalid") from e
        if route.model_id is not None and source == "PENDING_OWNER":
            raise ProviderConfigError(f"routes[{i}] has a model_id but source PENDING_OWNER")
        if source == AI_DOCS_READ:  # Batch 9 lane 1: proposal only, never routed (fail closed)
            route = route.model_copy(update={"model_id": None})
        out.append(route)
    keys = [(r.provider_id, r.operation, r.complexity) for r in out]
    if len(keys) != len(set(keys)):
        raise ProviderConfigError("duplicate route (provider, operation, complexity)")
    return tuple(out)


def rates_from(data: dict[str, Any]) -> dict[tuple[str, str], RateSnapshot]:
    """Complete rate snapshots keyed by (provider_id, model_id). Entries without a model id are pending and skipped."""
    out: dict[tuple[str, str], RateSnapshot] = {}
    for i, r in enumerate(data.get("rates", [])):
        if not isinstance(r, dict):
            raise ProviderConfigError(f"rates[{i}] must be an object")
        if r.get("model_id") is None:
            continue  # PENDING_OWNER placeholder
        try:
            snap = RateSnapshot(**r)
        except Exception as e:  # noqa: BLE001
            raise ProviderConfigError(f"rates[{i}] invalid") from e
        key = (snap.provider_id, snap.model_id)
        if key in out:
            raise ProviderConfigError("duplicate rate snapshot")
        out[key] = snap
    return out


def load_routes(path: str | Path) -> tuple[ModelRoute, ...]:
    return routes_from(load_config(path))


def load_rate_snapshots(path: str | Path) -> dict[tuple[str, str], RateSnapshot]:
    return rates_from(load_config(path))


def rate_known(rate: RateSnapshot | None) -> bool:
    # Batch 9 lane 1: only OWNER_VERIFIED / SYNTHETIC rates are known (AI_DOCS_READ and PENDING_OWNER are not)
    return (rate is not None and rate.source in ("OWNER_VERIFIED", "SYNTHETIC")
            and rate.input_microcredits_per_unit is not None and rate.output_microcredits_per_unit is not None)


@dataclass(frozen=True)
class RouteDecision:
    route: ModelRoute | None
    reason: str              # "ROUTED", "STEPPED_DOWN", or the refusal reason
    target: Complexity


def _target(request: ProviderRequest) -> Complexity:
    cap = request.options.get("max_complexity")
    if cap is None:
        return request.complexity
    try:
        cap_c = Complexity(cap)
    except ValueError:
        raise ProviderError(ErrorKind.INVALID_REQUEST, "max_complexity invalid") from None
    return min(request.complexity, cap_c, key=_ORDER.index)


def decide(request: ProviderRequest, routes: Iterable[ModelRoute],
           rates: dict[tuple[str, str], RateSnapshot] | None = None) -> RouteDecision:
    """Pure routing decision (see module docstring). Raises ``ProviderError`` on refusal."""
    target = _target(request)
    mine = {r.complexity: r for r in routes if r.provider_id == request.provider_id and r.operation == request.operation}
    if not mine:
        raise ProviderError(ErrorKind.UNSUPPORTED, f"no route for {request.provider_id}/{request.operation.value}")
    if request.model_id is not None:
        match = [r for r in mine.values() if r.model_id == request.model_id]
        if not match:
            raise ProviderError(ErrorKind.NOT_AUTHORIZED, "model_id is not a configured route")
        if rates is not None and not rate_known(rates.get((request.provider_id, request.model_id))):
            raise ProviderError(ErrorKind.NOT_AUTHORIZED, "rate UNKNOWN for routed model")
        return RouteDecision(match[0], "ROUTED", target)
    saw_model = False
    for c in reversed(_ORDER[: _ORDER.index(target) + 1]):
        r = mine.get(c)
        if r is None or r.model_id is None:
            continue
        saw_model = True
        if rates is not None and not rate_known(rates.get((r.provider_id, r.model_id))):
            continue
        return RouteDecision(r, "ROUTED" if c == target else "STEPPED_DOWN", target)
    if saw_model:
        raise ProviderError(ErrorKind.NOT_AUTHORIZED, "rate UNKNOWN for every admissible route")
    raise ProviderError(ErrorKind.NOT_AUTHORIZED, "route PENDING_OWNER")


def resolve(request: ProviderRequest, routes: Iterable[ModelRoute],
            rates: dict[tuple[str, str], RateSnapshot] | None = None) -> ProviderRequest:
    """Return ``request`` with ``model_id`` set by the routing rule, or raise ``ProviderError``."""
    d = decide(request, routes, rates)
    assert d.route is not None and d.route.model_id is not None
    return request.model_copy(update={"model_id": d.route.model_id})


def worst_case_microcredits(request: ProviderRequest, rate: RateSnapshot) -> int | None:
    """Conservative upper bound of the cost of ``request`` at ``rate``; ``None`` = cannot bound (refuse).

    Token units: input bounded by the UTF-8 byte length of all text (a byte-level tokenizer never emits more tokens
    than bytes), output by ``max_output_units`` (which, for the Responses API, includes reasoning tokens). Image
    inputs add provider-side tokens that cannot be bounded here -> ``None``. Characters: input character count.
    Images: one generated image. Seconds: VIDEO ``options["max_duration_s"]`` x the output rate, else ``None``.
    """
    if not rate_known(rate):
        return None
    i_rate, o_rate = rate.input_microcredits_per_unit, rate.output_microcredits_per_unit
    assert i_rate is not None and o_rate is not None
    if any(p.kind != "text" for m in request.messages for p in m.parts):
        return None
    text_bytes = sum(len((p.text or "").encode("utf-8")) for m in request.messages for p in m.parts)
    text_bytes += sum(len(t.encode("utf-8")) for t in request.input_texts)
    out_units = 0 if request.operation is Operation.EMBEDDING else request.max_output_units
    if rate.unit == "token":
        return text_bytes * i_rate + out_units * o_rate
    if rate.unit == "1k_tokens":
        return math.ceil(text_bytes / 1000) * i_rate + math.ceil(out_units / 1000) * o_rate
    if rate.unit == "character":
        chars = sum(len(t) for t in request.input_texts) + sum(len(p.text or "") for m in request.messages for p in m.parts)
        return chars * i_rate
    if rate.unit == "image":
        return 1 * o_rate if request.operation is Operation.IMAGE else None
    if rate.unit == "second":  # 2026-12-21 HeyGen lane: VIDEO carries a computed duration bound (media/video_tasks)
        d = request.options.get("max_duration_s")
        ok = request.operation is Operation.VIDEO and isinstance(d, int) and not isinstance(d, bool) and d > 0
        return d * o_rate if ok else None
    return None


# =====================================================================================================================
# Batch 7 lane A: purpose routing (configurable; candidates from provider docs are never used until OWNER_VERIFIED)
# =====================================================================================================================
# A *purpose* names what a request is for; each maps to one (operation, default complexity). The owner configures a
# purpose route in the ignored ``.local/providers.json`` (``purpose_routes``). A route's ``model_id`` is used only when
# its ``source`` is ``OWNER_VERIFIED``; documentation candidates (``candidates[]``, status ``DOCS_READ_UNVERIFIED``) are
# commentary for the owner and readiness warnings: no code path routes to a candidate.
PURPOSES: dict[str, tuple[Operation, Complexity]] = {
    "economical_generation": (Operation.TEXT, Complexity.SIMPLE),
    "advanced_reasoning": (Operation.REASONING, Complexity.COMPLEX),
    "research_planning": (Operation.REASONING, Complexity.COMPLEX),
    "structured_output": (Operation.STRUCTURED, Complexity.STANDARD),
    "financial_claim_extraction": (Operation.STRUCTURED, Complexity.STANDARD),
    "compliance_assistance": (Operation.STRUCTURED, Complexity.STANDARD),
    "creative_direction": (Operation.STRUCTURED, Complexity.STANDARD),
    "image_generation": (Operation.IMAGE, Complexity.STANDARD),
    "speech_generation": (Operation.SPEECH, Complexity.STANDARD),
    "embeddings": (Operation.EMBEDDING, Complexity.SIMPLE),
}
# Mission 44: what a HeyGen clip is for. Strict: without its own OWNER_VERIFIED route such a request is refused, never
# sent to another (dearer or unfit) engine. ``presenter_premium`` may use the provider's general video route.
CLIP_PURPOSES: dict[str, tuple[Operation, Complexity]] = {
    "presenter_premium": (Operation.VIDEO, Complexity.STANDARD),
    "presenter_economy": (Operation.VIDEO, Complexity.SIMPLE),
    "generated_clip": (Operation.VIDEO, Complexity.STANDARD),
    "motion_graphics": (Operation.VIDEO, Complexity.STANDARD),
}
# The words of a real piece: only the model the owner verified for it writes them, never the general route.
SCRIPT_PURPOSES: dict[str, tuple[Operation, Complexity]] = {"script_writing": (Operation.STRUCTURED, Complexity.COMPLEX)}
# Mission 47: who checks a piece that a model wrote. A model of its own when the owner verified one for it; else the one that writes the
# scripts (the record then says that it is the same), else the general route. Never an unverified one.
REVIEW_PURPOSES: dict[str, tuple[Operation, Complexity]] = {
    k: (Operation.STRUCTURED, Complexity.COMPLEX) for k in ("content_review", "review_check", "policy_check", "release_review", "release_check", "release_security")}
_ALL_PURPOSES = {**PURPOSES, **CLIP_PURPOSES, **SCRIPT_PURPOSES, **REVIEW_PURPOSES}
PURPOSE_OPTION = "purpose"
CANDIDATE_STATUSES = frozenset({"DOCS_READ_UNVERIFIED", "OWNER_REJECTED", "OWNER_VERIFIED"})
_PURPOSE_SOURCES = frozenset({"PENDING_OWNER", "OWNER_VERIFIED", "AI_DOCS_READ"})  # AI_DOCS_READ: Batch 9 lane 1
# Request operations a purpose route may serve (a reasoning-capable structured route also serves REASONING asks).
_COMPATIBLE: dict[Operation, frozenset[Operation]] = {
    Operation.TEXT: frozenset({Operation.TEXT, Operation.STRUCTURED}),  # economical structured generation
    Operation.STRUCTURED: frozenset({Operation.STRUCTURED, Operation.REASONING}),
    Operation.REASONING: frozenset({Operation.REASONING, Operation.STRUCTURED}),
    Operation.IMAGE: frozenset({Operation.IMAGE}),
    Operation.SPEECH: frozenset({Operation.SPEECH}),
    Operation.VIDEO: frozenset({Operation.VIDEO}),
    Operation.EMBEDDING: frozenset({Operation.EMBEDDING}),
}


@dataclass(frozen=True)
class RouteCandidate:
    """A model named by provider documentation (AI-read or human-read). Never routed to unless OWNER_VERIFIED is
    copied into the purpose route's ``model_id`` by the owner."""

    model_id: str
    status: str
    source_url: str | None = None
    read_at: str | None = None
    notes: str | None = None
    deprecated: bool = False
    shutdown_date: str | None = None
    replacement: str | None = None
    docs_read_usd_per_1m: dict[str, Any] | None = None  # informational only; never a rate (rates are RateSnapshot)


@dataclass(frozen=True)
class PurposeRoute:
    purpose: str
    provider_id: str
    operation: Operation
    complexity: Complexity
    model_id: str | None          # used only when source == OWNER_VERIFIED
    source: str = "PENDING_OWNER"
    verified_at: str | None = None
    candidates: tuple[RouteCandidate, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def usable(self) -> bool:
        return self.model_id is not None and self.source == "OWNER_VERIFIED"


def purpose_routes_from(data: dict[str, Any]) -> tuple[PurposeRoute, ...]:
    """Parse ``purpose_routes`` (absent = none). Fail closed on anything ambiguous (never echoes values)."""
    out: list[PurposeRoute] = []
    for i, r in enumerate(data.get("purpose_routes", []) or []):
        if not isinstance(r, dict):
            raise ProviderConfigError(f"purpose_routes[{i}] must be an object")
        purpose = r.get("purpose")
        if purpose not in _ALL_PURPOSES:
            raise ProviderConfigError(f"purpose_routes[{i}].purpose unknown")
        op_default, cx_default = _ALL_PURPOSES[purpose]
        try:
            op = Operation(r.get("operation", op_default.value))
            cx = Complexity(r.get("complexity", cx_default.value))
        except ValueError:
            raise ProviderConfigError(f"purpose_routes[{i}] operation/complexity invalid") from None
        if op is not op_default:
            raise ProviderConfigError(f"purpose_routes[{i}].operation does not match the purpose")
        source = r.get("source", "PENDING_OWNER")
        if source not in _PURPOSE_SOURCES:
            raise ProviderConfigError(f"purpose_routes[{i}].source invalid (PENDING_OWNER or OWNER_VERIFIED)")
        model_id = r.get("model_id")
        if model_id is not None and (not isinstance(model_id, str) or not model_id.strip()):
            raise ProviderConfigError(f"purpose_routes[{i}].model_id invalid")
        if model_id is not None and source not in ("OWNER_VERIFIED", AI_DOCS_READ):
            raise ProviderConfigError(f"purpose_routes[{i}] has a model_id but source is not OWNER_VERIFIED")
        if source == "OWNER_VERIFIED" and (model_id is None or not r.get("verified_at")):
            raise ProviderConfigError(f"purpose_routes[{i}] OWNER_VERIFIED needs model_id and verified_at")
        cands: list[RouteCandidate] = []
        for j, c in enumerate(r.get("candidates", []) or []):
            if not isinstance(c, dict) or not isinstance(c.get("model_id"), str) or not c["model_id"].strip():
                raise ProviderConfigError(f"purpose_routes[{i}].candidates[{j}] invalid")
            if c.get("status", "DOCS_READ_UNVERIFIED") not in CANDIDATE_STATUSES:
                raise ProviderConfigError(f"purpose_routes[{i}].candidates[{j}].status invalid")
            cands.append(RouteCandidate(
                model_id=c["model_id"], status=c.get("status", "DOCS_READ_UNVERIFIED"),
                source_url=c.get("source_url"), read_at=c.get("read_at"), notes=c.get("notes"),
                deprecated=bool(c.get("deprecated", False)), shutdown_date=c.get("shutdown_date"),
                replacement=c.get("replacement"),
                docs_read_usd_per_1m=c.get("docs_read_usd_per_1m") if isinstance(c.get("docs_read_usd_per_1m"),
                                                                                  dict) else None))
        warns = tuple(str(w)[:300] for w in (r.get("warnings") or []) if isinstance(w, str))
        out.append(PurposeRoute(purpose=purpose, provider_id=str(r.get("provider_id", "openai")), operation=op,
                                complexity=cx, model_id=model_id, source=source, verified_at=r.get("verified_at"),
                                candidates=tuple(cands), warnings=warns))
    keys = [(p.provider_id, p.purpose) for p in out]
    if len(keys) != len(set(keys)):
        raise ProviderConfigError("duplicate purpose route (provider, purpose)")
    return tuple(out)


def resolve_purpose(request: ProviderRequest, purpose_routes: Iterable[PurposeRoute], routes: Iterable[ModelRoute],
                    rates: dict[tuple[str, str], RateSnapshot] | None = None) -> ProviderRequest:
    """Route by ``options["purpose"]`` when given, else by the generic rule (``resolve``). The purpose option is
    removed from the routed request (adapters never see it).

    * unknown purpose -> ``INVALID_REQUEST``; a request operation the purpose cannot serve -> ``INVALID_REQUEST``;
    * an OWNER_VERIFIED purpose route (with a known rate in budget-aware mode) sets ``model_id``;
    * otherwise the generic (operation, complexity) routing applies, which still refuses PENDING_OWNER routes and
      unknown rates. A documentation candidate is never used.
    """
    opts = dict(request.options)
    purpose = opts.pop(PURPOSE_OPTION, None)
    stripped = request.model_copy(update={"options": opts})
    if purpose is None:
        return resolve(stripped, routes, rates)
    if purpose not in _ALL_PURPOSES:
        raise ProviderError(ErrorKind.INVALID_REQUEST, "unknown purpose")
    op, _ = _ALL_PURPOSES[purpose]
    if request.operation not in _COMPATIBLE[op]:
        raise ProviderError(ErrorKind.INVALID_REQUEST, f"purpose {purpose} cannot serve {request.operation.value}")
    mine = [p for p in purpose_routes if p.provider_id == request.provider_id]
    pr = next((p for p in mine if p.purpose == purpose), None)
    if purpose in REVIEW_PURPOSES and (pr is None or not pr.usable):
        pr = next((p for p in mine if p.purpose in SCRIPT_PURPOSES and p.usable), pr)
    if pr is not None and pr.usable and request.model_id is None:
        if rates is not None and not rate_known(rates.get((request.provider_id, pr.model_id or ""))):
            raise ProviderError(ErrorKind.NOT_AUTHORIZED, f"rate UNKNOWN for the {purpose} route")
        return stripped.model_copy(update={"model_id": pr.model_id})
    if purpose in SCRIPT_PURPOSES or (purpose in CLIP_PURPOSES and purpose != "presenter_premium"):
        raise ProviderError(ErrorKind.NOT_AUTHORIZED, f"route PENDING_OWNER for {purpose}")
    return resolve(stripped, routes, rates)


def _date(s: str | None):
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def model_ends(data: dict[str, Any], *, routed: bool = False) -> dict[tuple[str, str], date]:
    """(provider, model) -> the day the provider announced to switch this model off. From that day the gateway refuses it (Mission 48).
    ``routed``: only the models an order would go to now."""
    prs = purpose_routes_from(data)
    ends = {(p.provider_id, c.model_id): d for p in prs for c in p.candidates if (d := _date(c.shutdown_date)) is not None}
    if not routed:
        return ends
    now = {(p.provider_id, p.model_id) for p in prs if p.usable} | {(r.provider_id, r.model_id) for r in routes_from(data) if r.model_id}
    return {k: d for k, d in ends.items() if k in now}


def purpose_readiness(data: dict[str, Any] | None, today: str | None = None,
                      warn_days: int = 60) -> list[dict[str, Any]]:
    """One row per purpose: routing status, documentation candidates and warnings (deprecations, naming notes).

    ``status``: ``OWNER_VERIFIED`` (usable route), ``PENDING_OWNER`` (route configured without a verified model) or
    ``NOT_CONFIGURED``. Never makes a call; a candidate is reported, not routed to."""
    now = _date(today) or date.today()
    try:
        prs = {p.purpose: p for p in purpose_routes_from(data or {}) if p.provider_id == "openai"}
        err = None
    except ProviderConfigError as e:
        prs, err = {}, str(e)
    rows: list[dict[str, Any]] = []
    for purpose, (op, cx) in PURPOSES.items():
        pr = prs.get(purpose)
        warns: list[str] = [f"config: {err}"] if err else []
        if pr is not None:
            warns.extend(pr.warnings)
            for c in pr.candidates:
                sd = _date(c.shutdown_date)
                if c.deprecated or sd is not None:
                    when = "" if sd is None else (f" shutdown {sd.isoformat()}" + (
                        " (PASSED)" if sd <= now else f" (in {(sd - now).days} days)" if (sd - now).days <= warn_days
                        else ""))
                    warns.append(f"candidate {c.model_id} is deprecated{when}"
                                 + (f"; documented replacement {c.replacement}" if c.replacement else ""))
            if pr.usable:
                for c in pr.candidates:
                    sd = _date(c.shutdown_date)
                    if c.model_id == pr.model_id and sd is not None and sd <= now:
                        warns.append(f"routed model {pr.model_id} is past its documented shutdown date")
        if op is Operation.IMAGE:
            warns.append("cost bound: the gateway bounds image cost only with a per-image rate (unit 'image'); "
                         "token-priced image output is refused as COST_UNKNOWN")
            warns.append("response_format is unsupported for GPT image models (Images API reference, AI-read "
                         "2026-12-20): keep providers.openai.image_response_format null")
        if purpose == "economical_generation":
            warns.append("economical_generation also serves structured asks: the routed model must support strict "
                         "structured outputs (json_schema)")
        if op is Operation.SPEECH:
            warns.append("cost bound: the gateway bounds speech cost with a per-character rate (unit 'character') or, "
                         "for Realtime speech models, a token rate WITH audio_output_microcredits_per_unit (output <= "
                         "max_output_units <= 4096); any other token-priced speech is refused as COST_UNKNOWN")
        if pr is not None and pr.source == AI_DOCS_READ and pr.model_id:  # Batch 9 lane 1
            warns.insert(0, f"OWNER_VERIFICATION_PENDING: AI_DOCS_READ proposal {pr.model_id} (not routed until a "
                            "named owner runs ./dev.sh openai owner-verify)")
        status = "NOT_CONFIGURED" if pr is None else ("OWNER_VERIFIED" if pr.usable else "PENDING_OWNER")
        rows.append({
            "purpose": purpose, "operation": op.value, "complexity": (pr.complexity if pr else cx).value,
            "status": status, "model_id": pr.model_id if pr is not None and pr.usable else None,
            "verified_at": _wire_ts(pr.verified_at) if pr is not None and pr.usable else None,
            "candidates": [{"model_id": c.model_id, "status": c.status, "source_url": c.source_url,
                            "read_at": _wire_ts(c.read_at), "notes": c.notes, "deprecated": c.deprecated,
                            "shutdown_date": c.shutdown_date, "replacement": c.replacement,
                            "docs_read_usd_per_1m": c.docs_read_usd_per_1m}
                           for c in (pr.candidates if pr else ())],
            "warnings": warns,
        })
    return rows


# =====================================================================================================================
# Batch 9 lane 1: per-image cost ceilings (size x quality). Unknown => refuse (fail closed)
# =====================================================================================================================
# The gateway prices an image request with a per-image rate snapshot (unit ``image``): estimate = n x rate. A GPT image
# model is token-priced and its output tokens depend on size and quality, so a single per-image rate is a valid upper
# bound only for (size, quality) pairs whose own documented ceiling is <= that rate. ``image_cost_ceilings`` lists the
# pairs; an IMAGE request is admitted only for an explicit (size, quality) with an OWNER_VERIFIED ceiling that fits
# under the model's OWNER_VERIFIED per-image rate. ``auto`` size/quality is never admitted (its cost is unbounded).
IMAGE_CEILING_SOURCES = frozenset({"PENDING_OWNER", "AI_DOCS_READ", "OWNER_VERIFIED"})


@dataclass(frozen=True)
class ImageCeiling:
    provider_id: str
    model_id: str
    size: str
    quality: str
    max_microcredits_per_image: int | None
    source: str
    source_url: str | None = None


def image_ceilings_from(data: dict[str, Any] | None) -> dict[tuple[str, str, str, str], ImageCeiling]:
    out: dict[tuple[str, str, str, str], ImageCeiling] = {}
    for i, c in enumerate((data or {}).get("image_cost_ceilings", []) or []):
        if not isinstance(c, dict):
            raise ProviderConfigError(f"image_cost_ceilings[{i}] must be an object")
        try:
            ceil = ImageCeiling(provider_id=str(c.get("provider_id", "openai")), model_id=str(c["model_id"]),
                                size=str(c["size"]), quality=str(c["quality"]),
                                max_microcredits_per_image=c.get("max_microcredits_per_image"),
                                source=str(c.get("source", "PENDING_OWNER")), source_url=c.get("source_url"))
        except KeyError:
            raise ProviderConfigError(f"image_cost_ceilings[{i}] needs model_id, size, quality") from None
        v = ceil.max_microcredits_per_image
        if ceil.source not in IMAGE_CEILING_SOURCES or (v is not None and (not isinstance(v, int) or isinstance(
                v, bool) or v <= 0)):
            raise ProviderConfigError(f"image_cost_ceilings[{i}] invalid")
        key = (ceil.provider_id, ceil.model_id, ceil.size, ceil.quality)
        if key in out:
            raise ProviderConfigError("duplicate image cost ceiling")
        out[key] = ceil
    return out


def image_ceiling_problem(request: ProviderRequest, ceilings: dict[tuple[str, str, str, str], ImageCeiling],
                          rates: dict[tuple[str, str], RateSnapshot]) -> str | None:
    """None when an (already routed) IMAGE request is bounded; else a stable refusal code. Non-image => None."""
    if request.operation is not Operation.IMAGE:
        return None
    size, quality = request.options.get("size"), request.options.get("quality")
    if not isinstance(size, str) or not isinstance(quality, str) or "auto" in (size, quality):
        return "IMAGE_SIZE_QUALITY_REQUIRED"
    n = request.options.get("n", 1)
    # Final mission fm-2-ai: the adapter always sends n=1 and returns one asset; n>1 would be silently ignored
    if not isinstance(n, int) or isinstance(n, bool) or n != 1:
        return "IMAGE_COUNT_INVALID"
    c = ceilings.get((request.provider_id, request.model_id or "", size, quality))
    if c is None or c.max_microcredits_per_image is None or c.source != "OWNER_VERIFIED":
        return "IMAGE_CEILING_UNKNOWN"
    rate = rates.get((request.provider_id, request.model_id or ""))
    if rate is None or rate.unit != "image" or rate.source != "OWNER_VERIFIED" or \
            rate.output_microcredits_per_unit is None:
        return "IMAGE_RATE_UNKNOWN"
    if c.max_microcredits_per_image > rate.output_microcredits_per_unit:
        return "IMAGE_CEILING_EXCEEDS_RATE"
    return None


# ---- Final mission integration: wire timestamps ----------------------------------------------------------------------
def _wire_ts(value: str | None) -> str | None:
    """API ``*_at`` fields are RFC 3339 UTC (``YYYY-MM-DDTHH:MM:SS.mmmZ``); a docs read date (``YYYY-MM-DD``) in the
    config is reported as that day's 00:00 UTC (the connected /providers check found the bare date)."""
    if value and len(value) == 10 and value[4] == "-" and value[7] == "-":
        return f"{value}T00:00:00.000Z"
    return value


# =====================================================================================================================
# Home lane A (2026-12-21): OpenAI GPT-image size rules + delivery-frame mapping (gap G1). Pure; no I/O.
# =====================================================================================================================
# AI-read 2026-12-21 (web fetch, public pages only; NOT owner-verified):
#   developers.openai.com/api/reference/resources/images/methods/generate and .../docs/guides/image-generation:
#   "Use `auto` (default) or a standard size such as `1024x1024`, `1536x1024` or `1024x1536`."
#   "Sunburst and Flare also support custom `WIDTHxHEIGHT` sizes such as `1536x864`."
#   "Both edges must be multiples of 16 and at most 3840 pixels. The aspect ratio must be between 1:3 and 3:1, with
#    655,360 to 8,294,400 pixels in total."  quality: low|medium|high (+ xhigh|max for 2.6/2.5 Sunburst/Flare)|auto.
#   n "Must be between 1 and 10."  response_format: "Unsupported for GPT image models".
# Cost ceilings (``image_cost_ceilings``) exist only for the three standard sizes, so the default mapping returns a
# standard size; a custom size is valid for the provider but stays IMAGE_CEILING_UNKNOWN until the owner records one.
OPENAI_STANDARD_IMAGE_SIZES: tuple[str, ...] = ("1024x1024", "1536x1024", "1024x1536")
OPENAI_IMAGE_QUALITIES = frozenset({"low", "medium", "high", "xhigh", "max", "auto"})
OPENAI_IMAGE_OUTPUT_FORMATS = frozenset({"png", "jpeg", "webp", "gif"})  # the adapter supports these four (svg: no)
OPENAI_IMAGE_EDGE_MULTIPLE = 16
OPENAI_IMAGE_MAX_EDGE = 3840
OPENAI_IMAGE_MIN_PIXELS = 655_360
OPENAI_IMAGE_MAX_PIXELS = 8_294_400
OPENAI_IMAGE_MAX_ASPECT = 3.0
IMAGE_SIZE_RULES_SOURCE = {"verification": "AI_DOCS_READ", "read_at": "2026-12-21", "owner_verified": False,
                           "source_urls": ["https://developers.openai.com/api/reference/resources/images/methods/generate",
                                           "https://developers.openai.com/api/docs/guides/image-generation"]}
_SIZE_RX = re.compile(r"^([1-9][0-9]{1,4})x([1-9][0-9]{1,4})$")


def parse_image_size(size: Any) -> tuple[int, int] | None:
    m = _SIZE_RX.match(size) if isinstance(size, str) else None
    return (int(m.group(1)), int(m.group(2))) if m else None


def openai_image_size_problem(size: Any, *, allow_auto: bool = True) -> str | None:
    """None when ``size`` is a size the OpenAI GPT-image docs allow, else a stable, explicit reason."""
    if size == "auto":
        return None if allow_auto else "IMAGE_SIZE_AUTO_NOT_ALLOWED: auto has no cost bound"
    if size in OPENAI_STANDARD_IMAGE_SIZES:
        return None
    wh = parse_image_size(size)
    if wh is None:
        return "IMAGE_SIZE_FORMAT: size must be 'auto' or WIDTHxHEIGHT"
    w, h = wh
    if w % OPENAI_IMAGE_EDGE_MULTIPLE or h % OPENAI_IMAGE_EDGE_MULTIPLE:
        return f"IMAGE_SIZE_NOT_MULTIPLE_OF_16: {w}x{h} (both edges must be multiples of 16)"
    if max(w, h) > OPENAI_IMAGE_MAX_EDGE:
        return f"IMAGE_SIZE_EDGE_TOO_LARGE: {w}x{h} (max edge {OPENAI_IMAGE_MAX_EDGE})"
    if max(w, h) / min(w, h) > OPENAI_IMAGE_MAX_ASPECT:
        return f"IMAGE_SIZE_ASPECT_OUT_OF_RANGE: {w}x{h} (aspect must be between 1:3 and 3:1)"
    if not OPENAI_IMAGE_MIN_PIXELS <= w * h <= OPENAI_IMAGE_MAX_PIXELS:
        return (f"IMAGE_SIZE_PIXELS_OUT_OF_RANGE: {w}x{h} ({w * h} px; allowed {OPENAI_IMAGE_MIN_PIXELS}.."
                f"{OPENAI_IMAGE_MAX_PIXELS})")
    return None


def openai_image_request_problem(options: dict[str, Any]) -> str | None:
    """Option checks for an OpenAI IMAGE request (size, quality, n, output_format, response_format)."""
    if "size" in options and (p := openai_image_size_problem(options["size"])) is not None:
        return p
    q = options.get("quality")
    if q is not None and q not in OPENAI_IMAGE_QUALITIES:
        return f"IMAGE_QUALITY_INVALID: allowed {sorted(OPENAI_IMAGE_QUALITIES)}"
    n = options.get("n", 1)
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 10:
        return "IMAGE_COUNT_INVALID: n must be an integer 1..10"
    fmt = options.get("output_format")
    if fmt is not None and fmt not in OPENAI_IMAGE_OUTPUT_FORMATS:
        return f"IMAGE_OUTPUT_FORMAT_INVALID: allowed {sorted(OPENAI_IMAGE_OUTPUT_FORMATS)}"
    if options.get("response_format") is not None:
        return "IMAGE_RESPONSE_FORMAT_UNSUPPORTED: GPT image models always return base64"
    return None


def _ratio(w: int, h: int) -> str:
    g = math.gcd(w, h)
    return f"{w // g}:{h // g}"


@dataclass(frozen=True)
class ImageSizeChoice:
    """Provider image size to request for a delivery frame, and how to fit it into the frame afterwards."""

    frame: str                  # delivery frame "WxH"
    frame_aspect_ratio: str     # reduced, e.g. "9:16"
    size: str                   # provider ``size`` option, e.g. "1024x1536"
    width: int
    height: int
    aspect_ratio: str           # reduced provider aspect, e.g. "2:3"
    exact_aspect: bool          # provider aspect == frame aspect
    fit: str                    # "exact" | "scale" | "cover_crop" (scale to cover the frame, centre-crop the excess)
    scale: float                # cover scale factor provider -> frame (> 1 = upscale)
    upscale: bool
    standard: bool              # one of the three standard sizes (the only ones with cost ceilings today)
    source: str = "AI_DOCS_READ 2026-12-21"

    def as_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in ("frame", "frame_aspect_ratio", "size", "width", "height",
                                              "aspect_ratio", "exact_aspect", "fit", "scale", "upscale", "standard",
                                              "source")}


def _custom_size(w: int, h: int) -> tuple[int, int]:
    r = max(1 / OPENAI_IMAGE_MAX_ASPECT, min(OPENAI_IMAGE_MAX_ASPECT, w / h))
    tw, th = (float(w), w / r) if w / h >= r else (h * r, float(h))  # clamp aspect, keep the frame's larger box
    px = tw * th
    if px < OPENAI_IMAGE_MIN_PIXELS:
        k = math.sqrt(OPENAI_IMAGE_MIN_PIXELS / px)
        tw, th = tw * k, th * k
    k = min(1.0, OPENAI_IMAGE_MAX_EDGE / max(tw, th), math.sqrt(OPENAI_IMAGE_MAX_PIXELS / (tw * th)))
    tw, th = tw * k, th * k
    m = OPENAI_IMAGE_EDGE_MULTIPLE
    cw, ch = max(m, round(tw / m) * m), max(m, round(th / m) * m)
    # rounding may leave the pixel window or the edge cap: step by one multiple until valid (bounded loop)
    for _ in range(64):
        if openai_image_size_problem(f"{cw}x{ch}") is None:
            return cw, ch
        if cw * ch < OPENAI_IMAGE_MIN_PIXELS:
            cw, ch = (cw + m, ch) if cw <= ch else (cw, ch + m)
        else:
            cw, ch = (cw - m, ch) if cw >= ch else (cw, ch - m)
    raise ValueError("no valid custom size")  # pragma: no cover - unreachable for frames within the edge bounds


def provider_image_size_for_frame(width: int, height: int, *, provider_id: str = "openai",
                                  allow_custom: bool = False) -> ImageSizeChoice:
    """Map a delivery frame (e.g. 1080x1080, 720x1280, 1280x720, 1920x1080) to the provider size to request.

    Stable API for the production pipeline (lane C). Default: the nearest of the three standard sizes by aspect ratio
    (log-ratio distance; ties go to the square), because only standard sizes carry cost ceilings. ``allow_custom``:
    the closest docs-valid custom WIDTHxHEIGHT (multiples of 16, aspect 1:3..3:1, 655,360..8,294,400 px). The caller
    composes the provider image into the frame with ``fit`` (cover + centre crop when the aspects differ).
    """
    if provider_id != "openai":
        raise ValueError("only the openai image size rules are known")
    if not (isinstance(width, int) and isinstance(height, int)) or isinstance(width, bool) or \
            isinstance(height, bool) or not (1 <= width <= 16384 and 1 <= height <= 16384):
        raise ValueError("frame width/height must be integers 1..16384")
    r = width / height
    if allow_custom:
        pw, ph = _custom_size(width, height)
        standard = f"{pw}x{ph}" in OPENAI_STANDARD_IMAGE_SIZES
    else:
        def dist(s: str) -> tuple[float, int]:
            w, h = parse_image_size(s) or (1, 1)
            return abs(math.log(r) - math.log(w / h)), 0 if w == h else 1
        best = min(OPENAI_STANDARD_IMAGE_SIZES, key=dist)
        pw, ph = parse_image_size(best) or (1024, 1024)
        standard = True
    exact = pw * height == ph * width
    scale = max(width / pw, height / ph)
    fit = "exact" if exact and (pw, ph) == (width, height) else ("scale" if exact else "cover_crop")
    return ImageSizeChoice(frame=f"{width}x{height}", frame_aspect_ratio=_ratio(width, height), size=f"{pw}x{ph}",
                           width=pw, height=ph, aspect_ratio=_ratio(pw, ph), exact_aspect=exact, fit=fit,
                           scale=round(scale, 4), upscale=scale > 1.0, standard=standard)
