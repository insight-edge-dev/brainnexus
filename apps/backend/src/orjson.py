"""Stand-in for the package ``orjson``, which is not installed (open advisories, no corrected release).

``langgraph`` imports one type from ``langgraph_sdk``, and that client of a remote LangGraph server imports ``orjson`` when it
is loaded. We never use that client. This module lets the import succeed and does the little the client could ask for with
Python's own ``json``. ``langsmith`` asks for more names than these, does not find them and takes its own ``json`` way.

When ``langgraph_sdk`` no longer needs ``orjson``: delete this file and ``exclude-dependencies`` in ``pyproject.toml``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from json import JSONDecodeError
from typing import Any

OPT_NON_STR_KEYS = 4      # Python's json always writes such keys as text
OPT_SERIALIZE_NUMPY = 16  # accepted; an array goes to ``default`` like every unknown object


def loads(data: bytes | bytearray | memoryview | str, /) -> Any:
    return json.loads(bytes(data) if isinstance(data, memoryview) else data)


def dumps(obj: Any, /, default: Callable[[Any], Any] | None = None, option: int | None = None) -> bytes:
    return json.dumps(obj, default=default, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


__all__ = ["JSONDecodeError", "OPT_NON_STR_KEYS", "OPT_SERIALIZE_NUMPY", "dumps", "loads"]
