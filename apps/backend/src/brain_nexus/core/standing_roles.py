"""Who builds, checks and lets go of a release until somebody ends it (Mission 47, PROPOSED ADR-0080; migration 0129).

RC4 names the people for each release anew. With part 5 of the amendment in force (``core.amendments``) a person keeps a duty until it is withdrawn, and the
record of each release takes its people from here. Without it this list is a plan and decides nothing (``holder`` answers ``None``).

* Checked at least every 30 days by the Guardian, and before each use: the account is active, it signs in with a second factor, the right for the duty is there,
  no two duties that do not go together. A failed check, or 90 days without a sign-in, suspends the duty until a Super Admin confirms it.
* A withdrawal counts at once. Every step is a new line that nobody changes. A program can check and suspend, never appoint or confirm.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.amendments import ROLES as PART
from brain_nexus.core.amendments import accepted
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, claim, operator_tenant, require_platform_admin

DUTIES = {"builder": "Builds the release", "first_check": "Checks it on the test server (T19)", "second_check": "Checks it independently (T47)", "release_go": "Gives the GO (T50)"}
NEEDS = {"builder": frozenset(), "first_check": frozenset({"release_reviewer", "platform_admin"}), "second_check": frozenset({"release_reviewer", "platform_admin"}),
         "release_go": frozenset({"release_human", "platform_admin"})}
OF_RELEASE = {"builder": "builder", "qa": "first_check", "human": "second_check"}  # the names of a release record
EVERY, ABSENT = timedelta(days=30), timedelta(days=90)
PROGRAM = "agent:A46@standing-roles"
WHY = {"ACCOUNT": "The account is switched off or was removed.", "SECOND_FACTOR": "The last sign-in was without a second factor, or there was none.",
       "RIGHT": "The account does not have the right for this duty any more.", "CONFLICT": "This person now holds another duty that does not go together with it.",
       "ABSENT": "This person has not signed in for 90 days."}
SAID = {"ROLE_CONFLICT": "these two duties belong to two different people", "ROLE_CHANGED": "somebody changed this duty at the same moment; load the page again"}


def _last(conn: Connection, duty: str | None = None) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(
        "SELECT * FROM (SELECT DISTINCT ON (duty) * FROM standing_roles WHERE tenant_id = :t AND (CAST(:d AS text) IS NULL OR duty = :d) ORDER BY duty, seq DESC) x"
        " WHERE event <> 'WITHDRAWN'"), {"t": operator_tenant(), "d": duty}).mappings()]


def problems(conn: Connection, r: dict[str, Any], now: datetime | None = None) -> list[str]:
    """What is wrong with this duty now, read from the accounts themselves. ``conn``: the platform's organization, claimed."""
    at, op = now or datetime.now(timezone.utc), operator_tenant()
    m = conn.execute(text(
        "SELECT m.roles, u.last_login_at, u.disabled_at, coalesce(s.status, 'active') AS status, (SELECT a.mfa FROM auth_sessions a WHERE a.user_id = m.user_id AND a.tenant_id = m.tenant_id"
        " AND a.auth_method = 'oidc' ORDER BY a.created_at DESC LIMIT 1) AS mfa FROM tenant_memberships m JOIN users u ON u.user_id = m.user_id LEFT JOIN tenant_account_status s"
        " ON s.tenant_id = m.tenant_id AND s.user_id = m.user_id WHERE m.tenant_id = :t AND m.user_id = :u AND m.actor_id = :a AND m.active AND m.human ORDER BY m.created_at DESC LIMIT 1"),
        {"t": op, "u": r["user_id"], "a": r["account"]}).mappings().first()
    if m is None or m["disabled_at"] or m["status"] != "active":
        return ["ACCOUNT"]
    out = [] if m["mfa"] else ["SECOND_FACTOR"]
    if NEEDS[r["duty"]] and not NEEDS[r["duty"]] & set(m["roles"]):
        out.append("RIGHT")
    pair = {"first_check", "release_go"}
    if any(o["user_id"] == r["user_id"] and o["duty"] != r["duty"] and not {o["duty"], r["duty"]} <= pair for o in _last(conn)):
        out.append("CONFLICT")
    confirmed = conn.execute(text("SELECT max(created_at) FROM standing_roles WHERE tenant_id = :t AND duty = :d AND user_id = :u AND event = 'CONFIRMED'"),
                             {"t": op, "d": r["duty"], "u": r["user_id"]}).scalar()  # a confirmation answers the absence, for another 90 days
    if max((x for x in (m["last_login_at"], confirmed) if x), default=at - 2 * ABSENT) < at - ABSENT:
        out.append("ABSENT")
    return out


def _write(conn: Connection, event: str, r: dict[str, Any], by: str, name: str | None = None, why: list[str] | None = None) -> dict[str, Any]:
    claim(conn, operator_tenant(), platform=True)
    return dict(conn.execute(text(
        "INSERT INTO standing_roles (tenant_id, duty, event, user_id, account, person_name, why, given_by, given_name) VALUES (:t, :d, :e, :u, :a, :n, CAST(:w AS jsonb), :by, :bn) RETURNING *"),
        {"t": operator_tenant(), "d": r["duty"], "e": event, "u": r["user_id"], "a": r["account"], "n": r["person_name"], "w": json.dumps(why or []), "by": by, "bn": name}).mappings().one())


def check(conn: Connection, r: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """Look at one duty now and write down what was found. Suspended stays suspended until a person confirms it."""
    if r["event"] == "SUSPENDED":
        return r
    claim(conn, operator_tenant(), platform=True)
    bad = problems(conn, r, now)
    return _write(conn, "SUSPENDED" if bad else "CHECKED", r, PROGRAM, why=bad)


def holder(conn: Connection, duty: str) -> dict[str, Any] | None:
    """Who holds this duty at this moment, checked now. ``None``: nobody, suspended, or part 5 is not in force (then people are named for each release)."""
    if accepted(conn, PART) is None:
        return None
    r = next(iter(_last(conn, duty)), None)
    r = check(conn, r) if r else None
    return r if r and r["event"] != "SUSPENDED" else None


def refuse_suspended(conn: Connection, duty: str, account: str) -> str | None:
    """Before a person acts in a duty: the code of a refusal when this person holds it here and it does not count now."""
    if accepted(conn, PART) is None:
        return None
    r = next((x for x in _last(conn, duty) if x["account"].lower() == account.lower()), None)
    return "ROLE_SUSPENDED" if r and check(conn, r)["event"] == "SUSPENDED" else None


def check_all(db: Any, now: datetime) -> list[dict[str, Any]]:
    """The regular look of the Guardian: what was not looked at for a day. Returns the suspended duties."""
    out = []
    with db.scoped(operator_tenant()) as conn:
        for r in _last(conn):
            if r["event"] != "SUSPENDED" and (r["created_at"] < now - timedelta(days=1) or problems(conn, r, now)):
                r = check(conn, r, now)
            out += [r] if r["event"] == "SUSPENDED" else []
    return out


class StandingRoles:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings, self.store = db, settings, ClientStore(db, settings)

    def view(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            on, last = accepted(conn, PART) is not None, {r["duty"]: r for r in _last(conn)}
            people = [{"account": x[0], "user_id": str(x[1])} for x in conn.execute(text(
                "SELECT DISTINCT m.actor_id, m.user_id FROM tenant_memberships m WHERE m.tenant_id = :t AND m.active AND m.human ORDER BY 1 LIMIT 200"), {"t": operator_tenant()})]
            since = {r[0]: r[1] for r in conn.execute(text("SELECT duty, max(created_at) FROM standing_roles WHERE tenant_id = :t AND event = 'APPOINTED' GROUP BY duty"), {"t": operator_tenant()})}
        return {"in_force": on, "people": [x["account"] for x in people], "duties": [
            {"duty": k, "title": v, "state": "open" if (r := last.get(k)) is None else "suspended" if r["event"] == "SUSPENDED" else "active", "account": r and r["account"],
             "person_name": r and r["person_name"], "since": since.get(k) if r else None, "looked_at": r and r["created_at"], "why": [WHY[w] for w in r["why"]] if r else []}
            for k, v in DUTIES.items()]}

    def change(self, p: Principal, duty: str, *, action: str, account: str | None, person_name: str | None, own_name: str, accept: bool) -> dict[str, Any]:
        """``appoint``, ``confirm`` or ``withdraw``, by a Super Admin in person."""
        from brain_nexus.connectors.activation_b91 import valid_full_name
        from brain_nexus.core import generation_activation as ga
        from brain_nexus.core.approval_decision import is_workload
        from brain_nexus.core.human_session import is_agent_session

        require_platform_admin(p)
        if is_workload(p):
            raise ClientError(403, "WORKLOAD_IDENTITY_REFUSED", "only a person does this")
        if action != "withdraw" and ga.server(self.settings) is not None and is_agent_session(os.environ):
            raise ClientError(409, "AGENT_OR_CI_SESSION", "the program was started by an AI or test session, in which nobody is appointed")
        if not accept:
            raise ClientError(422, "CONFIRMATION_REQUIRED", "read the sentence and confirm it")
        if not valid_full_name(own_name) or (action == "appoint" and not valid_full_name(person_name or "")):
            raise ClientError(422, "FULL_NAME_REQUIRED", "give the first and last name")
        op = operator_tenant()
        try:
            with self.db.scoped(op) as conn:
                claim(conn, op, platform=True)
                r = next(iter(_last(conn, duty)), None)
                if action == "appoint":
                    if r:
                        raise ClientError(409, "ROLE_TAKEN", "somebody holds this duty; withdraw it first")
                    u = conn.execute(text("SELECT user_id FROM tenant_memberships WHERE tenant_id = :t AND lower(actor_id) = lower(:a) AND active AND human ORDER BY created_at DESC LIMIT 1"),
                                     {"t": op, "a": (account or "").strip()}).scalar()
                    if u is None:
                        raise ClientError(404, "NOT_FOUND", "no active account of the platform's team has this name")
                    r = {"duty": duty, "user_id": u, "account": (account or "").strip(), "person_name": " ".join((person_name or "").split())}
                elif r is None:
                    raise ClientError(404, "NOT_FOUND", "nobody holds this duty")
                if action != "withdraw":
                    bad = [w for w in problems(conn, r) if w != "ABSENT" or action == "appoint"]  # the confirmation is the answer to a long absence
                    if bad:
                        raise ClientError(409, "ROLE_CONFLICT" if bad == ["CONFLICT"] else "ROLE_CHECK_FAILED", " ".join(WHY[w] for w in bad))
                _write(conn, {"appoint": "APPOINTED", "confirm": "CONFIRMED", "withdraw": "WITHDRAWN"}[action], r, p.actor_id, " ".join(own_name.split()))
                self.store._audit(conn, op, p.actor_id, f"standing_role.{action}", duty, {"account": r["account"]})
        except DBAPIError as e:
            code = next((k for k in SAID if k in str(getattr(e, "orig", e))), None)
            if code is None:
                raise
            raise ClientError(409, code, SAID[code]) from None
        return self.view(p)


__all__ = ["DUTIES", "OF_RELEASE", "StandingRoles", "WHY", "check", "check_all", "holder", "problems", "refuse_suspended"]
