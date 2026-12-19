"""Minimal, dependency-free JSON Schema subset validator (batch 5 lane B).

Used to validate provider structured outputs against ``ProviderRequest.json_schema``. The app environment has no
``jsonschema`` package and lane rules forbid new dependencies, so this implements only the subset that structured
outputs need. **Fail closed:** a schema that uses any keyword outside the subset is rejected *before* a request is sent
(``SchemaUnsupported``), so an output is never accepted against a schema we could not fully check.

Supported: ``type`` (string or list), ``properties``, ``required``, ``additionalProperties`` (bool or schema),
``items``, ``enum``, ``const``, ``anyOf``, ``minLength``/``maxLength``, ``pattern``, ``minimum``/``maximum``,
``exclusiveMinimum``/``exclusiveMaximum``, ``minItems``/``maxItems``, local ``$ref`` (``#/$defs/<name>`` or
``#/definitions/<name>``) and the annotations ``title``/``description``/``$schema``/``$id``/``default``/``examples``.
"""

from __future__ import annotations

import math
import re
from typing import Any

_ANNOTATIONS = {"title", "description", "$schema", "$id", "default", "examples", "$comment"}
_KEYWORDS = {
    "type", "properties", "required", "additionalProperties", "items", "enum", "const", "anyOf",
    "minLength", "maxLength", "pattern", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum",
    "minItems", "maxItems", "$ref", "$defs", "definitions",
} | _ANNOTATIONS
_TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}
_MAX_DEPTH = 32


class SchemaUnsupported(ValueError):
    """The schema uses a construct this validator cannot check (refuse before sending)."""


class SchemaViolation(ValueError):
    """The instance does not satisfy the schema. ``path`` is a JSON pointer; never includes instance values."""

    def __init__(self, path: str, rule: str):
        super().__init__(f"{path or '/'}: {rule}")
        self.path = path
        self.rule = rule


def check_schema(schema: Any, *, _root: Any = None, _depth: int = 0) -> None:
    """Raise ``SchemaUnsupported`` unless every keyword in ``schema`` is in the supported subset."""
    root = schema if _root is None else _root
    if _depth > _MAX_DEPTH:
        raise SchemaUnsupported("schema nesting too deep")
    if isinstance(schema, bool):
        return
    if not isinstance(schema, dict):
        raise SchemaUnsupported("schema must be an object")
    unknown = set(schema) - _KEYWORDS
    if unknown:
        raise SchemaUnsupported(f"unsupported keywords: {sorted(unknown)}")
    t = schema.get("type")
    if t is not None:
        ts = t if isinstance(t, list) else [t]
        if not ts or any(x not in _TYPES for x in ts):
            raise SchemaUnsupported("invalid type")
    if "pattern" in schema:
        try:
            re.compile(schema["pattern"])
        except (re.error, TypeError) as e:
            raise SchemaUnsupported("invalid pattern") from e
    if "$ref" in schema:
        _resolve_ref(root, schema["$ref"])
    for key in ("properties", "$defs", "definitions"):
        sub = schema.get(key, {})
        if not isinstance(sub, dict):
            raise SchemaUnsupported(f"{key} must be an object")
        for v in sub.values():
            check_schema(v, _root=root, _depth=_depth + 1)
    if isinstance(schema.get("additionalProperties"), dict):
        check_schema(schema["additionalProperties"], _root=root, _depth=_depth + 1)
    if "items" in schema:
        check_schema(schema["items"], _root=root, _depth=_depth + 1)
    if "anyOf" in schema:
        if not isinstance(schema["anyOf"], list) or not schema["anyOf"]:
            raise SchemaUnsupported("anyOf must be a non-empty list")
        for v in schema["anyOf"]:
            check_schema(v, _root=root, _depth=_depth + 1)
    if "required" in schema and not (
        isinstance(schema["required"], list) and all(isinstance(x, str) for x in schema["required"])
    ):
        raise SchemaUnsupported("required must be a list of strings")


def _resolve_ref(root: Any, ref: Any) -> Any:
    if not isinstance(ref, str):
        raise SchemaUnsupported("$ref must be a string")
    m = re.fullmatch(r"#/(\$defs|definitions)/([A-Za-z0-9_.-]{1,128})", ref)
    if not m or not isinstance(root, dict) or m.group(2) not in root.get(m.group(1), {}):
        raise SchemaUnsupported("only resolvable local $ref (#/$defs/<name>) is supported")
    return root[m.group(1)][m.group(2)]


def _type_ok(value: Any, t: str) -> bool:
    if t == "object":
        return isinstance(value, dict)
    if t == "array":
        return isinstance(value, list)
    if t == "string":
        return isinstance(value, str)
    if t == "boolean":
        return isinstance(value, bool)
    if t == "null":
        return value is None
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    return False


def validate(instance: Any, schema: Any, *, _root: Any = None, _path: str = "", _depth: int = 0) -> None:
    """Raise ``SchemaViolation`` if ``instance`` does not satisfy ``schema`` (call ``check_schema`` first)."""
    root = schema if _root is None else _root
    if _depth > _MAX_DEPTH:
        raise SchemaViolation(_path, "nesting too deep")
    if schema is True:
        return
    if schema is False:
        raise SchemaViolation(_path, "false schema")
    if "$ref" in schema:
        validate(instance, _resolve_ref(root, schema["$ref"]), _root=root, _path=_path, _depth=_depth + 1)
    if "anyOf" in schema:
        for alt in schema["anyOf"]:
            try:
                validate(instance, alt, _root=root, _path=_path, _depth=_depth + 1)
                break
            except SchemaViolation:
                continue
        else:
            raise SchemaViolation(_path, "anyOf: no alternative matched")
    t = schema.get("type")
    if t is not None:
        ts = t if isinstance(t, list) else [t]
        if not any(_type_ok(instance, x) for x in ts):
            raise SchemaViolation(_path, f"type must be {ts}")
    if "enum" in schema and instance not in schema["enum"]:
        raise SchemaViolation(_path, "not in enum")
    if "const" in schema and instance != schema["const"]:
        raise SchemaViolation(_path, "const mismatch")
    if isinstance(instance, str):
        if "minLength" in schema and len(instance) < schema["minLength"]:
            raise SchemaViolation(_path, "minLength")
        if "maxLength" in schema and len(instance) > schema["maxLength"]:
            raise SchemaViolation(_path, "maxLength")
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            raise SchemaViolation(_path, "pattern")
    if _type_ok(instance, "number"):
        if "minimum" in schema and instance < schema["minimum"]:
            raise SchemaViolation(_path, "minimum")
        if "maximum" in schema and instance > schema["maximum"]:
            raise SchemaViolation(_path, "maximum")
        if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
            raise SchemaViolation(_path, "exclusiveMinimum")
        if "exclusiveMaximum" in schema and instance >= schema["exclusiveMaximum"]:
            raise SchemaViolation(_path, "exclusiveMaximum")
    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            raise SchemaViolation(_path, "minItems")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            raise SchemaViolation(_path, "maxItems")
        if "items" in schema:
            for i, item in enumerate(instance):
                validate(item, schema["items"], _root=root, _path=f"{_path}/{i}", _depth=_depth + 1)
    if isinstance(instance, dict):
        props = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in instance:
                raise SchemaViolation(f"{_path}/{name}", "required")
        addl = schema.get("additionalProperties", True)
        for k, v in instance.items():
            if k in props:
                validate(v, props[k], _root=root, _path=f"{_path}/{k}", _depth=_depth + 1)
            elif addl is False:
                # the unexpected key comes from provider output: report the parent path only
                raise SchemaViolation(_path, "additional property not allowed")
            elif isinstance(addl, dict):
                validate(v, addl, _root=root, _path=f"{_path}/{k}", _depth=_depth + 1)
