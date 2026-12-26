"""Further platform administrators, and the last one (Mission 45; beyond RC4, PROPOSED; sandbox, pre-T00). Migration 0063.

``identity_admin.bootstrap_platform_admin`` makes the first platform administrator of a server, once. This module adds the
others, without ever letting one person promote themselves:

* **Ask** (``ask``; server only, ``scripts/deploy_identity.py request-admin``): names the new person, who asks and why.
  It gives nothing. It is open for ``OPEN_DAYS`` days, and every administrator sees it in the application.
* **Confirm in the application** (``decide``): another platform administrator, signed in with MFA. Never the new person.
* **Confirm on the server** (``confirm_on_server``): for a lost administrator. A second named person confirms, who is
  neither the one who asked nor the new person. While an administrator who could still answer exists, this opens only
  ``WAIT_HOURS`` hours after the request, so that a present administrator can refuse it in the application first.
  The names typed on a server are statements of the people with access to it; they are recorded, not proven.
* **End sessions** (``end_sessions``): every open session of one administrator, in every organization, from the server or by
  another administrator.
* **Remove** (``remove``): another administrator only, and never the last one. ``keep_one`` guards the same rule in
  ``core.identity_admin`` (remove, change roles, suspend, disable): somebody who can act always remains.

Every step is one transaction with its audit record in the operator's chain, serialized by one advisory lock.
A subject is stored in ``users`` only; audit records carry its keyed hash.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.clients import PLATFORM_ADMIN_ROLE, claim, operator_tenant
from brain_nexus.core.identity_admin import AdminContext, AdminError, _audit, _identity, _ms, subject_hash
from brain_nexus.core.identity_store import revoke_sessions_where

OPEN_DAYS = 7
WAIT_HOURS = 24
SERVER = "deploy-identity"
NOT_A_PERSON = re.compile(r"^(admin|administrator|root|system|user|operator|automation|assistant|unknown|test|ai|bot|agent)$"
                          r"|^(agent|bot|service|system)\s*:", re.I)
_ACTIVE = ("FROM tenant_memberships m JOIN users u ON u.user_id = m.user_id LEFT JOIN tenant_account_status s"
           " ON s.tenant_id = m.tenant_id AND s.user_id = m.user_id WHERE m.tenant_id = :t AND :r = ANY(m.roles) AND m.active")
_USABLE = f"{_ACTIVE} AND m.human AND m.brand_id IS NULL AND u.disabled_at IS NULL AND coalesce(s.status, 'active') = 'active'"
_REQ = ("request_id, user_id, actor_id, person_name, requested_by, reason, requested_at, expires_at, state, closed_by,"
        " closed_in, closed_note, closed_at")


def person(name: str, what: str) -> str:
    """A person's name as typed, with single spaces. Not proven; refused when it plainly names no person."""
    n = " ".join(unicodedata.normalize("NFC", name or "").split())
    if not 3 <= len(n) <= 120 or sum(c.isalpha() for c in n) < 3 or not n.isprintable() or NOT_A_PERSON.search(n):
        raise AdminError(422, "NAMED_PERSON_REQUIRED", f"{what}: write the full name of a person")
    return n


def _why(reason: str) -> str:
    r = (reason or "").strip()
    if not 5 <= len(r) <= 500:
        raise AdminError(422, "REASON_REQUIRED", "a reason of 5 to 500 characters is required")
    return r


def _begin(conn: Connection) -> str:
    """Operator scope, and one change of the administrators at a time."""
    op = operator_tenant()
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('platform-admin-bootstrap'))"))
    claim(conn, op, platform=True)
    return op


def _usable(conn: Connection, op: str, *, without: str | None = None) -> int:
    return conn.execute(text(f"SELECT count(DISTINCT m.user_id) {_USABLE} AND (CAST(:u AS uuid) IS NULL OR m.user_id <>"
                             " CAST(:u AS uuid))"), {"t": op, "r": PLATFORM_ADMIN_ROLE, "u": without}).scalar_one()


def keep_one(conn: Connection, tenant_id: str, user_id: str) -> None:
    """Refuses a change that would leave this installation without a platform administrator who can act. No effect on any
    other tenant or on a person who is no platform administrator."""
    if tenant_id != operator_tenant():
        return
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('platform-admin-bootstrap'))"))
    args = {"t": tenant_id, "r": PLATFORM_ADMIN_ROLE, "u": user_id}
    if conn.execute(text(f"SELECT 1 {_ACTIVE} AND m.user_id = CAST(:u AS uuid)"), args).first() is None:
        return
    if _usable(conn, tenant_id, without=user_id) == 0:
        raise AdminError(409, "LAST_PLATFORM_ADMIN", "the last platform administrator can never be removed or suspended;"
                         " add another one first")


def not_in_a_team_list(conn: Connection, tenant_id: str, actor_id: str, user_id: Any = None) -> None:
    """The team list of an organization narrows, suspends and removes people. In the platform organization that would be a
    second way to lock out its administrators, without the rules above: refused for them."""
    from brain_nexus.core.clients import ClientError

    if tenant_id == operator_tenant() and conn.execute(text(
            f"SELECT 1 {_ACTIVE} AND (m.actor_id = :a OR m.user_id = CAST(:u AS uuid)) LIMIT 1"),
            {"t": tenant_id, "r": PLATFORM_ADMIN_ROLE, "a": actor_id, "u": str(user_id) if user_id else None}).first():
        raise ClientError(409, "PLATFORM_ADMIN_NOT_IN_TEAM", "a platform administrator is not managed in a team list; use"
                          " the list of platform administrators")


def _request_view(r: Any, me: str | None = None) -> dict[str, Any]:
    return {"request_id": str(r["request_id"]), "actor_id": r["actor_id"], "person_name": r["person_name"],
            "requested_by": r["requested_by"], "reason": r["reason"], "requested_at": _ms(r["requested_at"]),
            "expires_at": _ms(r["expires_at"]), "state": r["state"], "closed_by": r["closed_by"],
            "closed_in": r["closed_in"], "closed_note": r["closed_note"], "closed_at": _ms(r["closed_at"]),
            "server_confirmation_from": _ms(r["requested_at"] + timedelta(hours=WAIT_HOURS)),
            "for_you": me is not None and str(r["user_id"]) == me}


class PlatformAdmins:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    # ---- reading ---------------------------------------------------------------------------------------------
    def view(self, admin: AdminContext) -> dict[str, Any]:
        with self.db.engine.begin() as conn:
            op = operator_tenant()
            claim(conn, op, platform=True)
            rows = conn.execute(text(
                "SELECT m.membership_id, m.user_id, m.actor_id, m.created_by, m.created_at, u.last_login_at,"
                " coalesce(s.status, 'active') AS status, u.disabled_at IS NOT NULL AS gone, (SELECT count(*) FROM"
                " auth_sessions a WHERE a.user_id = m.user_id AND a.tenant_id = m.tenant_id AND a.revoked_at IS NULL AND"
                " a.absolute_expires_at > now() AND a.last_seen_at + make_interval(secs => a.idle_timeout_s) > now())"
                f" AS sessions {_ACTIVE} ORDER BY m.created_at, m.actor_id"),
                {"t": op, "r": PLATFORM_ADMIN_ROLE}).mappings().all()
            requests = conn.execute(text(
                f"SELECT {_REQ} FROM platform_admin_requests WHERE tenant_id = :t ORDER BY (state = 'open' AND expires_at >"
                " now()) DESC, requested_at DESC LIMIT 20"), {"t": op}).mappings().all()
            usable = _usable(conn, op)
            now = conn.execute(text("SELECT now()")).scalar_one()
        return {"items": [{"membership_id": str(r["membership_id"]), "actor_id": r["actor_id"],
                           "added_by": r["created_by"], "added_at": _ms(r["created_at"]),
                           "last_sign_in_at": _ms(r["last_login_at"]),
                           "account_status": "disabled" if r["gone"] else r["status"], "open_sessions": r["sessions"],
                           "you": str(r["user_id"]) == admin.user_id} for r in rows],
                "able_to_act": usable, "wait_hours": WAIT_HOURS,
                "requests": [_request_view({**r, "state": "expired" if r["state"] == "open" and r["expires_at"] <= now
                                            else r["state"]}, admin.user_id) for r in requests]}

    # ---- asking (server only) ----------------------------------------------------------------------------------
    def ask(self, *, issuer: str, subject: str, actor_id: str, person_name: str, requested_by: str,
            reason: str) -> dict[str, Any]:
        from brain_nexus.core.oidc import Membership

        name, asks, why = person(person_name, "the new administrator"), person(requested_by, "who asks"), _why(reason)
        Membership(issuer=issuer, subject=subject, actor_id=actor_id, tenant_id=operator_tenant(), brand_id=None,
                   property_id=None, roles=frozenset({PLATFORM_ADMIN_ROLE}))  # same validation as every other grant
        with self.db.engine.begin() as conn:
            op = _begin(conn)
            if conn.execute(text("SELECT 1 FROM tenant_memberships WHERE tenant_id = :t AND :r = ANY(roles) LIMIT 1"),
                            {"t": op, "r": PLATFORM_ADMIN_ROLE}).first() is None:
                raise AdminError(409, "NO_FIRST_ADMIN", "this server has no platform administrator yet: use bootstrap-admin")
            _identity(conn, issuer, subject)
            conn.execute(text("INSERT INTO users (issuer, subject) VALUES (:i, :s) ON CONFLICT (issuer, subject)"
                              " DO NOTHING"), {"i": issuer, "s": subject})
            uid = str(conn.execute(text("SELECT user_id FROM users WHERE issuer = :i AND subject = :s"),
                                   {"i": issuer, "s": subject}).scalar_one())
            self._can_become(conn, op, uid, actor_id)
            conn.execute(text("UPDATE platform_admin_requests SET state = 'expired', closed_at = clock_timestamp() WHERE"
                              " tenant_id = :t AND user_id = :u AND state = 'open' AND expires_at <= now()"),
                         {"t": op, "u": uid})
            if conn.execute(text("SELECT 1 FROM platform_admin_requests WHERE tenant_id = :t AND user_id = :u AND"
                                 " state = 'open'"), {"t": op, "u": uid}).first():
                raise AdminError(409, "REQUEST_EXISTS", "there is an open request for this person already")
            r = conn.execute(text(
                "INSERT INTO platform_admin_requests (tenant_id, user_id, actor_id, person_name, requested_by, reason,"
                " expires_at) VALUES (:t, :u, :a, :n, :by, :why, clock_timestamp() + make_interval(days => :d))"
                f" RETURNING {_REQ}"), {"t": op, "u": uid, "a": actor_id, "n": name, "by": asks, "why": why,
                                        "d": OPEN_DAYS}).mappings().one()
            self._log(conn, op, SERVER, "identity.platform_admin_requested", str(r["request_id"]),
                      {"granted_actor_id": actor_id, "person_name": name, "requested_by": asks, "reason": why,
                       "subject_hash": subject_hash(self.settings.audit_hmac_key, issuer, subject)})
            usable = _usable(conn, op)
        return {**_request_view(r), "able_to_act": usable}

    @staticmethod
    def _can_become(conn: Connection, op: str, user_id: str, actor_id: str) -> None:
        args = {"t": op, "u": user_id, "a": actor_id}
        if conn.execute(text("SELECT 1 FROM tenant_memberships WHERE tenant_id = :t AND user_id = :u AND active AND"
                             " brand_id IS NULL AND property_id IS NULL"), args).first():
            raise AdminError(409, "MEMBERSHIP_EXISTS", "this person already has a membership for the whole platform"
                             " organization; remove it first if it is another role")
        if conn.execute(text("SELECT 1 FROM tenant_memberships WHERE tenant_id = :t AND actor_id = :a AND user_id <> :u"),
                        args).first():
            raise AdminError(409, "ACTOR_TAKEN", "this actor id belongs to another person")
        if conn.execute(text("SELECT status FROM tenant_account_status WHERE tenant_id = :t AND user_id = :u"),
                        args).scalar() in ("suspended", "disabled"):
            raise AdminError(409, "ACCOUNT_NOT_ACTIVE", "the account of this person is suspended or disabled")

    # ---- closing -----------------------------------------------------------------------------------------------
    def _open_request(self, conn: Connection, op: str, request_id: str) -> Any:
        try:
            uuid.UUID(request_id)
        except ValueError:
            raise AdminError(404, "NOT_FOUND", "no such request") from None
        r = conn.execute(text(f"SELECT {_REQ}, expires_at <= now() AS late, requested_at + make_interval(hours => :w) >"
                              " now() AS waiting FROM platform_admin_requests WHERE tenant_id = :t AND request_id = :i"
                              " FOR UPDATE"), {"t": op, "i": request_id, "w": WAIT_HOURS}).mappings().first()
        if r is None:
            raise AdminError(404, "NOT_FOUND", "no such request")
        if r["state"] != "open" or r["late"]:
            raise AdminError(409, "REQUEST_CLOSED", "this request is already closed or has expired; make a new one")
        return r

    def _close(self, conn: Connection, op: str, r: Any, *, state: str, by: str, where: str, note: str | None) -> str | None:
        mid = None
        if state == "confirmed":
            self._can_become(conn, op, str(r["user_id"]), r["actor_id"])
            mid = str(conn.execute(text(
                "INSERT INTO tenant_memberships (user_id, tenant_id, actor_id, roles, kind, human, created_by) VALUES"
                " (:u, :t, :a, :r, 'internal', true, :c) RETURNING membership_id"),
                {"u": r["user_id"], "t": op, "a": r["actor_id"], "r": [PLATFORM_ADMIN_ROLE],
                 "c": by if where == "app" else SERVER}).scalar_one())
            if conn.execute(text("SELECT disabled_at FROM users WHERE user_id = :u"), {"u": r["user_id"]}).scalar():
                raise AdminError(409, "ACCOUNT_NOT_ACTIVE", "the account of this person is disabled")
        conn.execute(text(
            "UPDATE platform_admin_requests SET state = :s, closed_by = :by, closed_in = :w, closed_note = :n, closed_at ="
            " clock_timestamp(), membership_id = :m WHERE tenant_id = :t AND request_id = :i"),
            {"s": state, "by": by, "w": where, "n": note, "m": mid, "t": op, "i": r["request_id"]})
        self._log(conn, op, by if where == "app" else SERVER, f"identity.platform_admin_{state}", str(r["request_id"]),
                  {"membership_id": mid, "granted_actor_id": r["actor_id"], "person_name": r["person_name"],
                   "requested_by": r["requested_by"], "closed_by": by, "closed_in": where, "note": note,
                   "roles": [PLATFORM_ADMIN_ROLE] if mid else []})
        return mid

    def decide(self, admin: AdminContext, request_id: str, *, confirm: bool, note: str) -> dict[str, Any]:
        """The answer of another platform administrator in the application."""
        note = _why(note)
        with self.db.engine.begin() as conn:
            op = _begin(conn)
            r = self._open_request(conn, op, request_id)
            if confirm and (str(r["user_id"]) == admin.user_id or r["actor_id"] == admin.actor_id):
                raise AdminError(403, "SELF_ADMINISTRATION", "nobody makes themselves a platform administrator")
            self._close(conn, op, r, state="confirmed" if confirm else "refused", by=admin.actor_id, where="app", note=note)
        return self.view(admin)

    def confirm_on_server(self, request_id: str, *, confirmed_by: str) -> dict[str, Any]:
        """The second named person, on the server. See the module text for when this is open."""
        name = person(confirmed_by, "who confirms")
        with self.db.engine.begin() as conn:
            op = _begin(conn)
            r = self._open_request(conn, op, request_id)
            if name.casefold() == r["person_name"].casefold():
                raise AdminError(403, "SELF_ADMINISTRATION", "nobody makes themselves a platform administrator")
            if name.casefold() == r["requested_by"].casefold():
                raise AdminError(403, "SECOND_PERSON_REQUIRED", "the person who asked cannot confirm; two people are needed")
            if r["waiting"] and _usable(conn, op) > 0:
                raise AdminError(409, "ADMINISTRATOR_MAY_ANSWER", "a platform administrator exists and can confirm or refuse"
                                 f" this in the application; on the server it opens {WAIT_HOURS} hours after the request")
            mid = self._close(conn, op, r, state="confirmed", by=name, where="server", note=None)
        return {"membership_id": mid, "tenant_id": op, "actor_id": r["actor_id"], "roles": [PLATFORM_ADMIN_ROLE]}

    # ---- sessions and removal -----------------------------------------------------------------------------------
    def _target(self, conn: Connection, op: str, *, actor_id: str | None = None, membership_id: str | None = None) -> Any:
        try:
            mid = str(uuid.UUID(membership_id)) if membership_id else None
        except ValueError:
            raise AdminError(404, "NOT_FOUND", "no such platform administrator") from None
        # also a removed one: its sessions can still be ended
        r = conn.execute(text(
            "SELECT membership_id, user_id, actor_id, active FROM tenant_memberships WHERE tenant_id = :t AND :r = ANY(roles)"
            " AND (CAST(:a AS text) IS NULL OR actor_id = :a) AND (CAST(:m AS uuid) IS NULL OR membership_id ="
            " CAST(:m AS uuid)) ORDER BY active DESC, created_at DESC LIMIT 1"),
            {"t": op, "r": PLATFORM_ADMIN_ROLE, "a": actor_id, "m": mid}).mappings().first()
        if r is None:
            raise AdminError(404, "NOT_FOUND", "no such platform administrator")
        return r

    def _end_everywhere(self, conn: Connection, op: str, user_id: str, *, by: str, cause: str) -> int:
        """In the operator's organization and in every client's, each in its own row-security scope; one transaction."""
        tenants = [op, *conn.execute(text("SELECT * FROM platform_client_ids(:op)"), {"op": op}).scalars()]
        n = 0
        for t in tenants:
            claim(conn, t)
            n += revoke_sessions_where(conn, self.settings, t, user_id=user_id, by=by, cause=cause)
        claim(conn, op, platform=True)
        return n

    def end_sessions(self, *, actor_id: str | None = None, membership_id: str | None = None, by: str, reason: str,
                     admin: AdminContext | None = None) -> int:
        """``admin`` is None on the server, where ``by`` names the person."""
        why = _why(reason)
        with self.db.engine.begin() as conn:
            op = _begin(conn)
            r = self._target(conn, op, actor_id=actor_id, membership_id=membership_id)
            if admin is not None and (str(r["user_id"]) == admin.user_id or r["actor_id"] == admin.actor_id):
                raise AdminError(403, "SELF_ADMINISTRATION", "end your own sessions with Sign out everywhere")
            actor = admin.actor_id if admin else SERVER
            n = self._end_everywhere(conn, op, str(r["user_id"]), by=actor, cause="platform administrator: end all sessions")
            self._log(conn, op, actor, "identity.platform_admin_sessions_ended", str(r["membership_id"]),
                      {"target_actor_id": r["actor_id"], "ended_by": admin.actor_id if admin else person(by, "who ends them"),
                       "reason": why, "revoked_sessions": n})
        return n

    def remove(self, admin: AdminContext, membership_id: str, *, reason: str) -> dict[str, Any]:
        why = _why(reason)
        with self.db.engine.begin() as conn:
            op = _begin(conn)
            r = self._target(conn, op, membership_id=membership_id)
            if str(r["user_id"]) == admin.user_id or r["actor_id"] == admin.actor_id:
                raise AdminError(403, "SELF_ADMINISTRATION", "an administrator cannot remove themselves")
            if not r["active"]:
                raise AdminError(409, "MEMBERSHIP_INACTIVE", "this administrator was already removed")
            keep_one(conn, op, str(r["user_id"]))
            conn.execute(text("UPDATE tenant_memberships SET active = false, revoked_at = now(), revoked_by = :by WHERE"
                              " membership_id = :m AND active"), {"m": r["membership_id"], "by": admin.actor_id})
            n = self._end_everywhere(conn, op, str(r["user_id"]), by=admin.actor_id, cause="platform administrator removed")
            self._log(conn, op, admin.actor_id, "identity.platform_admin_removed", str(r["membership_id"]),
                      {"target_actor_id": r["actor_id"], "reason": why, "revoked_sessions": n})
        return self.view(admin)

    def _log(self, conn: Connection, op: str, actor: str, event: str, ref: str, detail: dict[str, Any]) -> None:
        _audit(conn, self.settings, tenant_id=op, actor_id=actor, event_type=event, ref=ref, detail=detail)


__all__ = ["OPEN_DAYS", "WAIT_HOURS", "PlatformAdmins", "keep_one", "not_in_a_team_list", "person"]
