"""Times as every answer of the API gives them: UTC with milliseconds and a "Z" (Mission 45).

``WireTime`` for a field of an answer, ``WireDetail`` for a free record inside one: whatever form a time has where it was read
(a column, a stored record, a file of a script), the page gets the one form it accepts. A time that cannot be read is an error.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Annotated, Any

from pydantic import BeforeValidator

from brain_nexus.core.contracts import format_utc

_KEY = re.compile(r"(_at|_until)$")


def wire_time(v: Any) -> Any:
    if isinstance(v, str):
        v = datetime.fromisoformat(v)
    if isinstance(v, datetime):
        return format_utc(v if v.tzinfo else v.replace(tzinfo=timezone.utc))
    return v


def wire_detail(v: Any, key: str = "") -> Any:
    if isinstance(v, dict):
        return {k: wire_detail(x, str(k)) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [wire_detail(x) for x in v]
    return wire_time(v) if isinstance(v, datetime) or (isinstance(v, str) and _KEY.search(key)) else v


WireTime = Annotated[str, BeforeValidator(wire_time)]
WireDetail = Annotated[dict[str, Any], BeforeValidator(wire_detail)]

__all__ = ["WireDetail", "WireTime", "wire_detail", "wire_time"]
