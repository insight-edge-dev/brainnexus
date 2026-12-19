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
import math
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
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
_ROUTE_SOURCES = {"PENDING_OWNER", "OWNER_VERIFIED", "SYNTHETIC"}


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
    return (rate is not None and rate.source != "PENDING_OWNER"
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
    Images: one generated image. Seconds: not boundable -> ``None``.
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
    return None
