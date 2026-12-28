"""Which part of the specification amendment is in force (Mission 47). A SEAM: the governance part (migration 0129, PROPOSED ADR-0080) brings
the real answer with the same name and replaces this file. Until then nothing is accepted and the rules of RC4 apply.

``accepted(conn, part)``: the recorded acceptance of a part that is in force, or ``None``. It is asked on the server at the moment of the
action. No environment variable, setting or test helper changes it.
"""

from __future__ import annotations

from typing import Any

RELEASE_REVIEW, RELEASE_APPROVAL = 1, 2
FINANCIAL = 6  # financial content and trading signals


def accepted(conn: Any, part: int) -> Any | None:
    return None


__all__ = ["FINANCIAL", "RELEASE_APPROVAL", "RELEASE_REVIEW", "accepted"]
