"""Provider-facing output schemas for Central Brain tasks (Batch 7 lane A; sandbox, pre-T00).

Integration finding: ``ModelTask.json_schema()`` is the raw pydantic schema (``$defs``/``$ref``, ``pattern``,
``default``, optional properties). The gateway's fail-closed subset (``gateway_policy.schema_problem``) refuses
``$defs``, so every one of the twelve intelligence tasks was refused with ``REQUEST_INVALID`` before reaching any
adapter; and a strict provider structured-output mode expects every property in ``required``.

``strict_schema`` derives the request schema deterministically: local ``$ref`` inlined; every object closed
(``additionalProperties: false``) with **all** properties required; a property that was optional becomes nullable
(``type: [t, "null"]``) unless it is a ``const``/``enum`` with a default (then it stays required and non-null: the
value is fixed anyway); only steering keywords kept (``type properties required additionalProperties items enum const
minimum maximum minItems maxItems title description``). Dropped constraints (``pattern``, ``minLength``,
``maxLength``, ``default``) are still enforced afterwards: the task output is always validated by its strict pydantic
model (``model_tasks.validate_output``) plus provenance, guard and semantic checks, so the relaxation never accepts
more. Anything outside this (``anyOf``, ``prefixItems``, free-form objects) raises ``SchemaNotConvertible``.

``drop_added_nulls`` removes the ``null`` values the nullable relaxation allowed, so pydantic defaults apply.
``GatewaySchemaHandle`` wraps any execute handle (``BudgetedHandle`` / ``RunExecuteHandle``) with both steps.
Which keywords a provider's strict mode accepts must be owner-verified against its current documentation.
"""

from __future__ import annotations

import copy
from typing import Any

from brain_nexus.connectors.provider_types import ErrorKind, ProviderError, ProviderRequest, ProviderResponse

_KEEP = {"type", "properties", "required", "additionalProperties", "items", "enum", "const", "minimum", "maximum",
         "minItems", "maxItems", "title", "description"}
_DROP = {"pattern", "minLength", "maxLength", "default", "examples", "$schema", "$id", "$comment", "$defs",
         "definitions"}
_MAX_DEPTH = 24


class SchemaNotConvertible(ValueError):
    """The output schema uses a construct that cannot be expressed in the provider/gateway subset."""


def _resolve(root: dict, ref: str) -> dict:
    for prefix in ("#/$defs/", "#/definitions/"):
        if isinstance(ref, str) and ref.startswith(prefix):
            target = (root.get(prefix[2:-1]) or {}).get(ref[len(prefix):])
            if isinstance(target, dict):
                return target
    raise SchemaNotConvertible("only local $defs references are supported")


def inline(schema: dict, root: dict | None = None, depth: int = 0) -> dict:
    """``schema`` with every local ``$ref`` replaced by its definition (recursive; bounded depth)."""
    root = schema if root is None else root
    if depth > _MAX_DEPTH:
        raise SchemaNotConvertible("schema nesting too deep (recursive $ref?)")
    if not isinstance(schema, dict):
        raise SchemaNotConvertible("schema must be an object")
    if "$ref" in schema:
        extra = {k: v for k, v in schema.items() if k != "$ref"}
        return inline({**_resolve(root, schema["$ref"]), **extra}, root, depth + 1)
    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k == "properties":
            out[k] = {name: inline(sub, root, depth + 1) for name, sub in v.items()}
        elif k in ("items", "additionalProperties") and isinstance(v, dict):
            out[k] = inline(v, root, depth + 1)
        elif k in ("$defs", "definitions"):
            continue
        else:
            out[k] = copy.deepcopy(v)
    return out


def _nullable(s: dict) -> dict:
    t = s.get("type")
    if t is None:
        raise SchemaNotConvertible("an optional property needs a type")
    ts = list(t) if isinstance(t, list) else [t]
    return {**s, "type": ts if "null" in ts else ts + ["null"]}


def _strict(s: dict, depth: int = 0) -> dict:
    if depth > _MAX_DEPTH:
        raise SchemaNotConvertible("schema nesting too deep")
    bad = set(s) - _KEEP - _DROP
    if bad:
        raise SchemaNotConvertible(f"unsupported keyword(s) {sorted(bad)}")
    out = {k: copy.deepcopy(v) for k, v in s.items() if k in _KEEP and k not in ("properties", "items",
                                                                              "additionalProperties", "required")}
    t = s.get("type")
    is_obj = t == "object" or (isinstance(t, list) and "object" in t) or "properties" in s
    if is_obj:
        if isinstance(s.get("additionalProperties"), dict):
            raise SchemaNotConvertible("free-form objects (additionalProperties schema) are not supported")
        props = s.get("properties") or {}
        req = set(s.get("required") or [])
        new_props = {}
        for name, sub in props.items():
            sub2 = _strict(sub, depth + 1)
            if name not in req and not ("const" in sub or "enum" in sub):
                sub2 = _nullable(sub2)
            new_props[name] = sub2
        out.update(type=t or "object", properties=new_props, required=list(props), additionalProperties=False)
    if "items" in s:
        if not isinstance(s["items"], dict):
            raise SchemaNotConvertible("tuple-form items are not supported")
        out["items"] = _strict(s["items"], depth + 1)
    return out


def strict_schema(schema: dict) -> dict:
    """The provider/gateway request schema for a pydantic output schema (see module docstring)."""
    return _strict(inline(schema))


def _allows_null(s: dict) -> bool:
    t = s.get("type")
    return t == "null" or (isinstance(t, list) and "null" in t)


def drop_added_nulls(value: Any, original: dict) -> Any:
    """Remove ``null`` values of properties that were optional and non-nullable in ``original`` (inlined)."""
    if isinstance(value, dict) and isinstance(original.get("properties"), dict):
        req = set(original.get("required") or [])
        out = {}
        for k, v in value.items():
            sub = original["properties"].get(k)
            if v is None and sub is not None and k not in req and not _allows_null(sub):
                continue
            out[k] = drop_added_nulls(v, sub) if isinstance(sub, dict) else v
        return out
    if isinstance(value, list) and isinstance(original.get("items"), dict):
        return [drop_added_nulls(v, original["items"]) for v in value]
    return value


class GatewaySchemaHandle:
    """Execute handle wrapper: strict request schema in, added nulls out. Everything else passes through."""

    def __init__(self, inner: Any):
        self.inner = inner

    def __getattr__(self, name: str) -> Any:  # used_units, reservation_id, halted, ... of the inner handle
        return getattr(self.inner, name)

    def execute(self, request: ProviderRequest, *, cancel: Any = None) -> ProviderResponse:
        if request.json_schema is None:
            return self.inner.execute(request, cancel=cancel)
        try:
            original = inline(request.json_schema)
            strict = _strict(original)
        except SchemaNotConvertible as e:
            raise ProviderError(ErrorKind.INVALID_REQUEST, f"output schema not convertible: {e}") from None
        resp = self.inner.execute(request.model_copy(update={"json_schema": strict}), cancel=cancel)
        if resp.output_json is not None:
            resp = resp.model_copy(update={"output_json": drop_added_nulls(resp.output_json, original)})
        return resp


__all__ = ["GatewaySchemaHandle", "SchemaNotConvertible", "drop_added_nulls", "inline", "strict_schema"]
