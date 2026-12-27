"""Separation of duties for human decisions (R16-02: the creator cannot approve itself).

One deterministic rule used wherever a human decision is recorded or relied on: an actor whose id equals the
recorded author of a subject can neither approve nor reject it. Exact string comparison of the authenticated
actor id with the stored ``approvals.author_id``; no LLM, no heuristics.

``author_id`` NULL (unknown author): there is no spec'd rule, so the existing behaviour is kept (not refused)
and the case is reported at read time as ``AUTHOR_UNKNOWN`` (owner decision pending; see the lane A report).
"""

from __future__ import annotations

from typing import Any

SELF_APPROVAL = "SELF_APPROVAL"
SELF_APPROVAL_MESSAGE = "the author of a submission can never approve or reject it (R16-02)"

# Read-time indicator values (additive, never stored; historical rows are not mutated).
SOD_OK = "OK"
SOD_VIOLATED_LEGACY = "VIOLATED_LEGACY"  # a recorded decision whose approver is the author (pre-fix record)
SOD_AUTHOR_UNKNOWN = "AUTHOR_UNKNOWN"  # no author recorded: separation cannot be shown


def is_self_decision(author_id: str | None, actor_id: str | None) -> bool:
    """True when the deciding actor is the recorded author (both known and identical)."""
    return bool(author_id) and bool(actor_id) and author_id == actor_id


def is_same_person(conn: Any, tenant_id: str, p: Any, *others: str | None) -> bool:
    """Mission 45: is the person who acts now one of ``others``, also under a second actor id of the same sign-in?

    Every place where a second person has to decide asks this; two accounts of one person are never two people."""
    from brain_nexus.core.approval_decision import human_key

    ids = {o for o in others if o}
    if p.actor_id in ids:
        return True
    me = human_key(conn, tenant_id, p.actor_id, getattr(p, "user_id", None))
    return any(human_key(conn, tenant_id, o) == me for o in ids)


def separation_state(author_id: str | None, approver_id: str | None) -> str:
    """Read-time view of a stored approval row."""
    if not author_id:
        return SOD_AUTHOR_UNKNOWN
    if is_self_decision(author_id, approver_id):
        return SOD_VIOLATED_LEGACY
    return SOD_OK


__all__ = ["SELF_APPROVAL", "SELF_APPROVAL_MESSAGE", "SOD_OK", "SOD_VIOLATED_LEGACY", "SOD_AUTHOR_UNKNOWN",
           "is_same_person", "is_self_decision", "separation_state"]
