"""What the reviewing agents said about exactly one release. ``core.release_ai_reviews`` asks them and keeps their answers.

``reviews`` is asked inside a transaction of the platform's own organization, for the exact commit and package. It gives every review of them, also the ones
that did not pass; ``release_gate.judge_reviews`` alone decides what they are worth. None = held.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Connection

ROLES = {"reviewer": "Reviewer", "verifier": "Verifier", "security": "Security reviewer"}
VERDICTS = ("pass", "hold", "block")


@dataclass(frozen=True)
class Review:
    role: str                    # one of ROLES
    agent: str                   # the registered identity of the agent
    verdict: str                 # one of VERDICTS
    commit: str
    package_sha256: str
    evidence: tuple[str, ...]    # what was looked at: files, runs, digests. Empty = the review counts as missing
    findings: str
    uncertainty: str
    at: datetime
    expires_at: datetime
    simulated: bool = False      # made by a stand-in model: no review


def reviews(conn: Connection, commit: str, package_sha256: str) -> list[Review]:
    from brain_nexus.core import release_ai_reviews

    return [Review(**r) for r in release_ai_reviews.rows(conn, commit, package_sha256)]


__all__ = ["ROLES", "Review", "VERDICTS", "reviews"]
