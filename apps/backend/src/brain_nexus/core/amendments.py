"""Which part of the proposed specification amendment is in force (local seam of the release lane; the governance lane brings the real one).

``None`` = not accepted: the rule of the specification holds as today. Nothing in this file can say anything else. The real answer comes from the record
``amendment_acceptances`` that signed-in people make; it replaces this file under the same name.
"""

from __future__ import annotations

from sqlalchemy import Connection

RELEASE_REVIEW, RELEASE_APPROVAL = 1, 2


def accepted(conn: Connection, part: int) -> object | None:
    del conn, part
    return None


__all__ = ["RELEASE_APPROVAL", "RELEASE_REVIEW", "accepted"]
