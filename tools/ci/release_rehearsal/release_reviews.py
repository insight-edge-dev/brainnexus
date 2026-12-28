"""REHEARSAL ONLY (tools/ci/release_walk.sh): takes the place of ``core/release_reviews.py`` in the images of a throwaway machine of GitHub. The opinions
come from a table that only that machine's database has; no model is asked."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import Connection, text

ROLES = {"reviewer": "Reviewer", "verifier": "Verifier", "security": "Security reviewer"}
VERDICTS = ("pass", "hold", "block")


@dataclass(frozen=True)
class Review:
    role: str
    agent: str
    verdict: str
    commit: str
    package_sha256: str
    evidence: tuple[str, ...]
    findings: str
    uncertainty: str
    at: datetime
    expires_at: datetime
    simulated: bool = False


def reviews(conn: Connection, commit: str, package_sha256: str) -> list[Review]:
    if conn.execute(text("SELECT to_regclass('rehearsal_reviews')")).scalar() is None:
        return []
    return [Review(role, f"REHEARSAL {role}", verdict, commit, package_sha256, ("rehearsal",), "a rehearsal, nobody looked", "everything", at, at + timedelta(days=1))
            for role, verdict, at in conn.execute(text("SELECT role, verdict, at FROM rehearsal_reviews WHERE commit_sha = :c"), {"c": commit})]


__all__ = ["ROLES", "Review", "VERDICTS", "reviews"]
