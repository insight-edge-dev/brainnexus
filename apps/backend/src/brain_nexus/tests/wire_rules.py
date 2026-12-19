"""Python mirror of the console's ``validateWire`` (apps/frontend/src/contracts/validate.ts) for DB-free tests:
every key snake_case at any depth, every ``*_at``/``*_until`` value null or RFC 3339 UTC ``...:SS.mmmZ``."""

from __future__ import annotations

import json
import re
from typing import Any

SNAKE_KEY = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")
UTC_MS_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
TIMESTAMP_KEY = re.compile(r"(_at|_until)$")


def wire_errors(value: Any, path: str = "$") -> list[str]:
    value = json.loads(json.dumps(value, default=str)) if path == "$" else value
    errors: list[str] = []
    if isinstance(value, list):
        for i, v in enumerate(value):
            errors += wire_errors(v, f"{path}[{i}]")
    elif isinstance(value, dict):
        for k, v in value.items():
            p = f"{path}.{k}"
            if not SNAKE_KEY.match(k):
                errors.append(f"{p}: key is not snake_case")
            if TIMESTAMP_KEY.search(k) and v is not None and not (isinstance(v, str) and UTC_MS_Z.match(v)):
                errors.append(f"{p}: timestamp must be RFC 3339 UTC YYYY-MM-DDTHH:MM:SS.mmmZ")
            errors += wire_errors(v, p)
    return errors


__all__ = ["wire_errors"]
