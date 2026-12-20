"""Single byte-range parsing for media playback (RFC 9110 §14) (final mission fm-4-media, sandbox).

``parse_range(header, size, if_range, etag)`` returns:

* ``None``                      serve the full representation (no Range, a syntactically invalid Range (ignored, as
                                RFC 9110 allows), a multi-range request (not supported: full 200, never multipart),
                                a non-``bytes`` unit, or an ``If-Range`` validator that does not match the ETag);
* ``(start, end)``              inclusive byte positions of one satisfiable range (206);
* ``UNSATISFIABLE``             a valid single range none of whose bytes exist (416, ``Content-Range: bytes */size``).

The caller authorizes the principal, checks the brand scope and verifies the content hash BEFORE it calls this and
before any byte is returned.
"""

from __future__ import annotations

import re
from typing import Final, Literal

UNSATISFIABLE: Final = "UNSATISFIABLE"
_SPEC = re.compile(r"^\s*(\d*)\s*-\s*(\d*)\s*$")
MAX_HEADER = 200


def parse_range(header: str | None, size: int, *, if_range: str | None = None,
                etag: str | None = None) -> tuple[int, int] | Literal["UNSATISFIABLE"] | None:
    if not header or len(header) > MAX_HEADER:
        return None
    if if_range is not None and (etag is None or if_range.strip() != etag):
        return None  # weak/date validators or a changed representation: send it whole
    unit, _, spec = header.partition("=")
    if unit.strip().lower() != "bytes" or not spec or "," in spec:
        return None
    m = _SPEC.match(spec)
    if m is None or (m.group(1) == "" and m.group(2) == ""):
        return None
    first, last = m.group(1), m.group(2)
    if first == "":  # suffix range: the last N bytes
        n = int(last)
        if n == 0 or size == 0:
            return UNSATISFIABLE
        return (max(0, size - n), size - 1)
    start = int(first)
    end = int(last) if last != "" else size - 1
    if last != "" and end < start:
        return None  # invalid: ignored
    if start >= size:
        return UNSATISFIABLE
    return (start, min(end, size - 1))


__all__ = ["UNSATISFIABLE", "parse_range"]
