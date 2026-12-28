"""Which option of the proposed change of the specification is in force (Mission 47). A seam: the GOVERNANCE lane brings the records and the real
answer (migration 0129) and replaces this file. Until then, and as long as nobody has accepted anything, the answer is ``None``: the rule of the
specification as it is. No environment variable and no setting changes it.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection


def accepted(conn: Connection, part: int) -> Any | None:  # noqa: ARG001 - the questions of the other lanes are asked with both
    """The acceptance of this part, or ``None``. In the database the same question is ``amendment_accepted(part) IS NOT NULL``. Asked on the server at the moment of the action."""
    return None


__all__ = ["accepted"]
