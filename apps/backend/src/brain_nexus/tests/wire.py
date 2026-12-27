"""The check every page makes of every answer (``apps/frontend/src/contracts/validate.ts``), for tests of the server."""

from __future__ import annotations

import re
from typing import Any

SNAKE = re.compile(r"[a-z][a-z0-9]*(_[a-z0-9]+)*")
UTC_MS_Z = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z")


def wire_errors(v: Any, path: str = "$") -> list[str]:
    if isinstance(v, list):
        return [e for i, x in enumerate(v) for e in wire_errors(x, f"{path}[{i}]")]
    if not isinstance(v, dict):
        return []
    out = [f"{path}.{k}: key is not snake_case" for k in v if not SNAKE.fullmatch(k)]
    out += [f"{path}.{k}: {x!r} is no time in UTC with milliseconds" for k, x in v.items()
            if re.search(r"(_at|_until)$", k) and x is not None and not (isinstance(x, str) and UTC_MS_Z.fullmatch(x))]
    return out + [e for k, x in v.items() for e in wire_errors(x, f"{path}.{k}")]
