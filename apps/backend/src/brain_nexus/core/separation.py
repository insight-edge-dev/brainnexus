"""Separation of duties for human decisions (R16-02: the creator cannot approve itself).

One deterministic rule used wherever a human decision is recorded or relied on: an actor whose id equals the
recorded author of a subject can neither approve nor reject it. Exact string comparison of the authenticated
actor id with the stored ``approvals.author_id``; no LLM, no heuristics.

``author_id`` NULL (unknown author): there is no spec'd rule, so the existing behaviour is kept (not refused)
and the case is reported at read time as ``AUTHOR_UNKNOWN`` (owner decision pending; see the lane A report).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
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


def own_accounts(conn: Any, tenant_id: str, p: Any, others: Iterable[str | None]) -> frozenset[str]:
    """Which of ``others`` are this person: ``is_same_person`` for a whole page with one question to the database."""
    ids = {o for o in others if o}
    return among(p, ids, sign_ins(conn, tenant_id, ids | {p.actor_id})) if ids else frozenset()


def sign_ins(conn: Any, tenant_id: str, actors: Iterable[str]) -> dict[str, str]:
    """The person (sign-in) behind each of these accounts, as far as the team list of ``tenant_id`` or the platform's own knows it."""
    from sqlalchemy import text

    from brain_nexus.core.approval_decision import platform_sign_ins

    found = {a: str(u) for a, u in conn.execute(text(
        "SELECT DISTINCT ON (actor_id) actor_id, user_id FROM tenant_memberships WHERE tenant_id=:t AND actor_id = ANY(:i)"
        " ORDER BY actor_id, created_at"), {"t": tenant_id, "i": sorted(set(actors))}) if u}
    return found | platform_sign_ins(conn, tenant_id, set(actors) - found.keys())


def among(p: Any, ids: Iterable[str], users: Mapping[str, str]) -> frozenset[str]:
    """Which of ``ids`` are ``p``, with what ``sign_ins`` found."""
    me = getattr(p, "user_id", None) or users.get(p.actor_id)
    return frozenset(o for o in ids if o == p.actor_id or (me is not None and users.get(o) == str(me)))


def verdict(why_not: str | None) -> dict[str, Any]:
    """The two fields an answer carries about the second person's decision (``sandbox.second_person``)."""
    return {"may_decide": why_not is None, "why_not": why_not}


def signed_in(db: Any, p: Any) -> Any:
    """The same person with the sign-in their own team list knows, when the session does not name it: an account of the platform
    is not in the list of the client it decides about, so a comparison there would not find it."""
    from brain_nexus.core.approval_decision import human_key

    if getattr(p, "user_id", None):
        return p
    with db.scoped(p.scope.tenant_id) as conn:
        key = human_key(conn, p.scope.tenant_id, p.actor_id) or ""
    return replace(p, user_id=key.removeprefix("user:")) if key.startswith("user:") else p


def separation_state(author_id: str | None, approver_id: str | None) -> str:
    """Read-time view of a stored approval row."""
    if not author_id:
        return SOD_AUTHOR_UNKNOWN
    if is_self_decision(author_id, approver_id):
        return SOD_VIOLATED_LEGACY
    return SOD_OK


__all__ = ["SELF_APPROVAL", "SELF_APPROVAL_MESSAGE", "SOD_OK", "SOD_VIOLATED_LEGACY", "SOD_AUTHOR_UNKNOWN",
           "among", "is_same_person", "is_self_decision", "own_accounts", "separation_state", "sign_ins", "signed_in",
           "verdict"]
