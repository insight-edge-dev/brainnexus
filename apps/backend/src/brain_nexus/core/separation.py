"""Separation of duties for human decisions (R16-02: the creator cannot approve itself).

One deterministic rule used wherever a human decision is recorded or relied on: an actor whose id equals the
recorded author of a subject can neither approve nor reject it. Exact string comparison of the authenticated
actor id with the stored ``approvals.author_id``; no LLM, no heuristics.

``author_id`` NULL (unknown author): there is no spec'd rule, so the existing behaviour is kept (not refused)
and the case is reported at read time as ``AUTHOR_UNKNOWN`` (owner decision pending; see the lane A report).
"""

from __future__ import annotations

SELF_APPROVAL = "SELF_APPROVAL"
SELF_APPROVAL_MESSAGE = "the author of a submission can never approve or reject it (R16-02)"

# Read-time indicator values (additive, never stored; historical rows are not mutated).
SOD_OK = "OK"
SOD_VIOLATED_LEGACY = "VIOLATED_LEGACY"  # a recorded decision whose approver is the author (pre-fix record)
SOD_AUTHOR_UNKNOWN = "AUTHOR_UNKNOWN"  # no author recorded: separation cannot be shown


def is_self_decision(author_id: str | None, actor_id: str | None) -> bool:
    """True when the deciding actor is the recorded author (both known and identical)."""
    return bool(author_id) and bool(actor_id) and author_id == actor_id


def separation_state(author_id: str | None, approver_id: str | None) -> str:
    """Read-time view of a stored approval row."""
    if not author_id:
        return SOD_AUTHOR_UNKNOWN
    if is_self_decision(author_id, approver_id):
        return SOD_VIOLATED_LEGACY
    return SOD_OK


__all__ = ["SELF_APPROVAL", "SELF_APPROVAL_MESSAGE", "SOD_OK", "SOD_VIOLATED_LEGACY", "SOD_AUTHOR_UNKNOWN",
           "is_self_decision", "separation_state"]
