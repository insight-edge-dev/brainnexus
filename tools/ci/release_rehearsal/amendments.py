"""REHEARSAL ONLY (tools/ci/release_walk.sh): takes the place of ``core/amendments.py`` in the images of a throwaway machine of GitHub.

It reads a table that only that machine's database has. It accepts nothing for a real server: the images are never published, and the releases of that
machine carry the name REHEARSAL.
"""

from __future__ import annotations

from sqlalchemy import Connection, text

RELEASE_REVIEW, RELEASE_APPROVAL = 1, 2


def accepted(conn: Connection, part: int) -> bool | None:
    if conn.execute(text("SELECT to_regclass('rehearsal_acceptance')")).scalar() is None:
        return None
    return True if conn.execute(text("SELECT 1 FROM rehearsal_acceptance WHERE part = :p"), {"p": part}).first() else None
