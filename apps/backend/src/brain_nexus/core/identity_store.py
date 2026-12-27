"""DB-backed identity: users, tenant memberships and server-side sessions (batch 7 lane B; sandbox, pre-T00).

Tables from migration ``0013_identity`` (forced RLS). Same interfaces as the in-memory ``InMemoryMembershipStore``
and ``SessionStore``, so ``core.oidc`` / ``sandbox.auth_router`` do not change.

* Memberships are read tenant-scoped (the login request names the tenant), joined to ``users`` through the
  transaction-local identity settings ``app.oidc_issuer`` / ``app.oidc_subject``. They are created only by
  ``DbMembershipStore.grant`` (server-side administration; there is no API for it yet).
* Sessions: the token never touches the database, only its SHA-256 digest. A request carries only the cookie, so
  the tenant is unknown until ``auth_session_lookup(digest)`` (SECURITY DEFINER, owner role, fixed search_path)
  returns the minimal ``(session_row_id, tenant_id)``; every other statement then runs under the tenant predicate.
* Every validation re-checks: not revoked, absolute and idle deadline (the injected clock decides; the database
  stores the instants), membership still active, user not disabled. Expiry and membership loss revoke the row.
* Login, logout, rotation and revocation are appended to the HMAC-chained ``audit_log`` in the same transaction
  (fail closed: no audit key, no session).
"""

from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import audit
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import EventStatus, Scope
from brain_nexus.core.oidc import ACCOUNT_DISABLED, ACCOUNT_SUSPENDED, Membership, OidcError
from brain_nexus.core.contracts import ErrorCode
from brain_nexus.core.sessions import (DEFAULT_ABSOLUTE_S, DEFAULT_IDLE_S, SessionError, SessionRecord,
                                       check_timeouts)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _ts(t: float) -> datetime:
    return datetime.fromtimestamp(t, timezone.utc)


def _epoch(d: datetime) -> float:
    return d.timestamp()


def _identity(conn: Connection, issuer: str, subject: str) -> None:
    conn.execute(text("SELECT set_config('app.oidc_issuer', :i, true), set_config('app.oidc_subject', :s, true)"),
                 {"i": issuer, "s": subject})


def _scope(conn: Connection, tenant_id: str, brand_id: str | None = None) -> None:
    conn.execute(text("SELECT set_config('app.tenant_id', :t, true), set_config('app.brand_id', :b, true)"),
                 {"t": tenant_id, "b": brand_id or ""})


def _audit(conn: Connection, settings: Any, *, tenant_id: str, brand_id: str | None, property_id: str | None,
           actor_id: str, event_type: str, session_id: str, detail: dict[str, Any],
           status: EventStatus = EventStatus.accepted) -> None:
    env = audit.audit_envelope(
        tenant_id=tenant_id, brand_id=brand_id, property_id=property_id, actor_id=actor_id or "anonymous",
        event_type=event_type, task_id=f"auth-session:{session_id}", correlation_id=f"auth:{session_id}",
        idempotency_key=f"auth:{session_id}:{event_type}:{uuid.uuid4()}", payload_ref=f"auth_session:{session_id}",
        status=status)
    audit.append(conn, settings.audit_hmac_key, settings.audit_key_id, env, detail)


# Mission 39 lane H: members of a suspended or archived client hold no session (login refused, sessions revoked at
# suspension and refused on every validation).
CLIENT_SUSPENDED = "CLIENT_SUSPENDED"
INACTIVE_CLIENT = ("suspended", "archived")


def client_status(db: Any, tenant_id: str, conn: Connection | None = None) -> str | None:
    if conn is not None:
        return conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tenant_id}).scalar()
    with db.engine.begin() as c:
        _scope(c, tenant_id)
        return c.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tenant_id}).scalar()


def revoke_sessions_where(conn: Connection, settings: Any, tenant_id: str, *, actor_id: str | None = None,
                          user_id: str | None = None, by: str, cause: str) -> int:
    """Revoke live sessions of a tenant (all of them, one actor, or one IdP user) inside the caller's transaction.
    One audit event per revoked session (``auth.actor_sessions_revoked``); never token contents."""
    where, args = ["tenant_id = :t", "revoked_at IS NULL"], {"t": tenant_id}
    if actor_id is not None:
        where.append("actor_id = :a")
        args["a"] = actor_id
    if user_id is not None:
        where.append("user_id = :u")
        args["u"] = user_id
    rows = conn.execute(text(f"SELECT {_COLS} FROM auth_sessions WHERE {' AND '.join(where)} FOR UPDATE"),
                        args).mappings().all()
    for r in rows:
        conn.execute(text("UPDATE auth_sessions SET revoked_at = greatest(now(), last_seen_at),"
                          " revoked_reason = 'actor_revoked' WHERE session_row_id = :id AND revoked_at IS NULL"),
                     {"id": r["session_row_id"]})
        _audit(conn, settings, tenant_id=r["tenant_id"], brand_id=r["brand_id"], property_id=r["property_id"],
               actor_id=by, event_type="auth.actor_sessions_revoked", session_id=r["session_id"],
               detail={"reason": "actor_revoked", "cause": cause[:120], "subject_actor_id": r["actor_id"]})
    return len(rows)


# ---- memberships ---------------------------------------------------------------------------------------------
class DbMembershipStore:
    def __init__(self, db: Any):
        self.db = db

    def memberships_for(self, issuer: str, subject: str, *, tenant_id: str | None = None) -> list[Membership]:
        if not tenant_id:  # memberships are tenant-owned: without a tenant there is nothing to read
            return []
        with self.db.engine.begin() as conn:
            _scope(conn, tenant_id)
            _identity(conn, issuer, subject)
            rows = conn.execute(text(
                "SELECT m.membership_id, m.user_id, m.tenant_id, m.brand_id, m.property_id, m.actor_id, m.roles,"
                " m.kind, m.human FROM tenant_memberships m JOIN users u ON u.user_id = m.user_id"
                " WHERE u.issuer = :i AND u.subject = :s AND u.disabled_at IS NULL AND m.active"
                " AND m.tenant_id = :t"), {"i": issuer, "s": subject, "t": tenant_id}).mappings().all()
            # batch 8 lane D: account status (per tenant; migration 0017) and the global disable flag
            st = conn.execute(text(
                "SELECT u.disabled_at IS NOT NULL AS gone, s.status FROM users u LEFT JOIN tenant_account_status s"
                " ON s.user_id = u.user_id AND s.tenant_id = :t WHERE u.issuer = :i AND u.subject = :s"),
                {"i": issuer, "s": subject, "t": tenant_id}).mappings().first()
        if st is not None and (st["gone"] or st["status"] == "disabled"):
            raise OidcError(ACCOUNT_DISABLED, "this account is disabled", ErrorCode.FORBIDDEN)
        if st is not None and st["status"] == "suspended":
            raise OidcError(ACCOUNT_SUSPENDED, "this account is suspended in this tenant", ErrorCode.FORBIDDEN)
        if rows and client_status(self.db, tenant_id) in INACTIVE_CLIENT:  # Mission 39 lane H
            raise OidcError(CLIENT_SUSPENDED, "this client organization is suspended or archived", ErrorCode.FORBIDDEN)
        return [Membership(issuer=issuer, subject=subject, actor_id=r["actor_id"], tenant_id=r["tenant_id"],
                           brand_id=r["brand_id"], property_id=r["property_id"], roles=frozenset(r["roles"]),
                           kind=r["kind"], human=r["human"], membership_id=str(r["membership_id"]),
                           user_id=str(r["user_id"])) for r in rows]

    def brand_names(self, tenant_id: str, brand_ids: list[str]) -> dict[str, str]:
        """Names of brands the caller has already shown to be the person's own (Mission 45)."""
        with self.db.engine.begin() as conn:
            _scope(conn, tenant_id)
            return {r[0]: r[1] for r in conn.execute(text(
                "SELECT brand_id, name FROM brands WHERE tenant_id=:t AND brand_id = ANY(:b)"), {"t": tenant_id, "b": brand_ids})}

    def grant(self, *, issuer: str, subject: str, actor_id: str, tenant_id: str, brand_id: str | None,
              property_id: str | None, roles: Iterable[str], kind: str = "internal", human: bool = True,
              created_by: str) -> Membership:
        """Server-side administration only (no endpoint). Validates like ``Membership`` before writing."""
        m = Membership(issuer=issuer, subject=subject, actor_id=actor_id, tenant_id=tenant_id, brand_id=brand_id,
                       property_id=property_id, roles=frozenset(roles), kind=kind, human=human)
        with self.db.engine.begin() as conn:
            _scope(conn, tenant_id)
            _identity(conn, issuer, subject)
            conn.execute(text("INSERT INTO users (issuer, subject) VALUES (:i, :s) ON CONFLICT (issuer, subject)"
                              " DO NOTHING"), {"i": issuer, "s": subject})
            uid = conn.execute(text("SELECT user_id FROM users WHERE issuer=:i AND subject=:s"),
                               {"i": issuer, "s": subject}).scalar_one()
            mid = conn.execute(text(
                "INSERT INTO tenant_memberships (user_id, tenant_id, brand_id, property_id, actor_id, roles, kind,"
                " human, created_by) VALUES (:u, :t, :b, :p, :a, :r, :k, :h, :c) RETURNING membership_id"),
                {"u": uid, "t": tenant_id, "b": brand_id, "p": property_id, "a": actor_id,
                 "r": sorted(m.roles), "k": kind, "h": human, "c": created_by}).scalar_one()
        return Membership(**{**m.__dict__, "membership_id": str(mid), "user_id": str(uid)})

    def revoke(self, membership_id: str, *, tenant_id: str, by: str) -> bool:
        with self.db.engine.begin() as conn:
            _scope(conn, tenant_id)
            n = conn.execute(text("UPDATE tenant_memberships SET active=false, revoked_at=now(), revoked_by=:by"
                                  " WHERE membership_id=:m AND active"), {"m": membership_id, "by": by}).rowcount
        return n == 1

    def record_login(self, *, issuer: str, subject: str, tenant_id: str) -> None:
        with self.db.engine.begin() as conn:
            _scope(conn, tenant_id)
            _identity(conn, issuer, subject)
            conn.execute(text("UPDATE users SET last_login_at = now() WHERE issuer=:i AND subject=:s"),
                         {"i": issuer, "s": subject})


# ---- sessions ------------------------------------------------------------------------------------------------
_COLS = ("session_row_id, session_id, tenant_id, brand_id, property_id, user_id, membership_id, actor_id, roles,"
         " human, auth_method, issuer, acr, amr, mfa, created_at, last_seen_at, idle_timeout_s,"
         " absolute_expires_at, revoked_at")


class DbSessionStore:
    """``SessionStore`` on ``auth_sessions``. Times come from the injected clock (tests advance it)."""

    def __init__(self, db: Any, settings: Any, *, idle_timeout_s: int = DEFAULT_IDLE_S,
                 absolute_timeout_s: int = DEFAULT_ABSOLUTE_S, clock: Callable[[], float] = time.time):
        check_timeouts(idle_timeout_s, absolute_timeout_s)
        self.db, self.settings = db, settings
        self.idle_timeout_s, self.absolute_timeout_s = idle_timeout_s, absolute_timeout_s
        self.clock = clock

    # -- helpers ---------------------------------------------------------------------------------------------
    @staticmethod
    def _record(r: Any, subject: str | None = None) -> SessionRecord:
        p = Principal(actor_id=r["actor_id"], roles=frozenset(r["roles"]),
                      scope=Scope(tenant_id=r["tenant_id"], brand_id=r["brand_id"], property_id=r["property_id"]),
                      human=r["human"], user_id=str(r["user_id"]) if r["user_id"] else None)
        return SessionRecord(session_id=r["session_id"], principal=p, created_at=_epoch(r["created_at"]),
                             last_seen_at=_epoch(r["last_seen_at"]),
                             absolute_expires_at=_epoch(r["absolute_expires_at"]),
                             idle_timeout_s=r["idle_timeout_s"], auth_method=r["auth_method"], issuer=r["issuer"],
                             subject=subject, acr=r["acr"], amr=tuple(r["amr"] or ()), mfa=r["mfa"],
                             user_id=str(r["user_id"]) if r["user_id"] else None,
                             membership_id=str(r["membership_id"]) if r["membership_id"] else None,
                             row_id=str(r["session_row_id"]))

    def _find(self, conn: Connection, token: str | None) -> Any:
        """Digest lookup (SECURITY DEFINER) -> tenant -> full row under the tenant predicate. None if unknown."""
        if not token or not isinstance(token, str) or len(token) > 256:
            return None
        d = _digest(token)
        hit = conn.execute(text("SELECT session_row_id, tenant_id FROM auth_session_lookup(:d)"), {"d": d}).first()
        if hit is None:
            return None
        _scope(conn, hit[1])
        return conn.execute(text(f"SELECT {_COLS} FROM auth_sessions WHERE session_row_id=:r AND token_sha256=:d"
                                 " AND revoked_at IS NULL FOR UPDATE"), {"r": hit[0], "d": d}).mappings().first()

    def _revoke_row(self, conn: Connection, row: Any, reason: str, event: str, by: str | None = None) -> None:
        conn.execute(text("UPDATE auth_sessions SET revoked_at=:t, revoked_reason=:r WHERE session_row_id=:id"
                          " AND revoked_at IS NULL"), {"t": _ts(max(self.clock(), _epoch(row["last_seen_at"]))),
                                                       "r": reason, "id": row["session_row_id"]})
        _audit(conn, self.settings, tenant_id=row["tenant_id"], brand_id=row["brand_id"],
               property_id=row["property_id"], actor_id=by or row["actor_id"], event_type=event,
               session_id=row["session_id"], detail={"reason": reason, "subject_actor_id": row["actor_id"]})

    # -- SessionStore interface ------------------------------------------------------------------------------
    def _insert(self, conn: Connection, principal: Principal, *, token: str, session_id: str, created: float,
                absolute: float, auth_method: str, issuer: str | None, acr: str | None, amr: tuple[str, ...],
                mfa: bool, user_id: str | None, membership_id: str | None, rotated_from: Any = None) -> Any:
        s = principal.scope
        _scope(conn, s.tenant_id, s.brand_id)
        return conn.execute(text(
            f"INSERT INTO auth_sessions (session_id, token_sha256, tenant_id, brand_id, property_id, user_id,"
            f" membership_id, actor_id, roles, human, auth_method, issuer, acr, amr, mfa, created_at,"
            f" last_seen_at, idle_timeout_s, absolute_expires_at, rotated_from) VALUES (:sid, :d, :t, :b, :p,"
            f" :u, :m, :a, :roles, :h, :am, :iss, :acr, :amr, :mfa, :c, :seen, :idle, :abs, :rf)"
            f" RETURNING {_COLS}"),
            {"sid": session_id, "d": _digest(token), "t": s.tenant_id, "b": s.brand_id, "p": s.property_id,
             "u": user_id, "m": membership_id, "a": principal.actor_id, "roles": sorted(principal.roles),
             "h": principal.human, "am": auth_method, "iss": issuer, "acr": acr, "amr": list(amr)[:16],
             "mfa": mfa, "c": _ts(created), "seen": _ts(self.clock()), "idle": self.idle_timeout_s,
             "abs": _ts(absolute), "rf": rotated_from}).mappings().one()

    # -- SessionStore interface ------------------------------------------------------------------------------
    def create(self, principal: Principal, *, auth_method: str, issuer: str | None = None,
               subject: str | None = None, acr: str | None = None, amr: tuple[str, ...] = (), mfa: bool = False,
               user_id: str | None = None, membership_id: str | None = None) -> tuple[str, SessionRecord]:
        if auth_method not in ("oidc", "dev_token"):
            raise ValueError("unknown auth method")
        now = self.clock()
        token = secrets.token_urlsafe(32)
        session_id = secrets.token_hex(12)
        s = principal.scope
        with self.db.engine.begin() as conn:
            row = self._insert(conn, principal, token=token, session_id=session_id, created=now,
                               absolute=now + self.absolute_timeout_s, auth_method=auth_method, issuer=issuer,
                               acr=acr, amr=tuple(amr), mfa=mfa, user_id=user_id, membership_id=membership_id)
            _audit(conn, self.settings, tenant_id=s.tenant_id, brand_id=s.brand_id, property_id=s.property_id,
                   actor_id=principal.actor_id, event_type="auth.login", session_id=session_id,
                   detail={"auth_method": auth_method, "roles": sorted(principal.roles), "mfa": mfa,
                           "acr": acr, "amr": list(amr)[:16]})
        return token, self._record(row, subject)

    def validate(self, token: str | None, *, touch: bool = True) -> SessionRecord:
        failure: SessionError | None = None
        rec: SessionRecord | None = None
        with self.db.engine.begin() as conn:
            row = self._find(conn, token)
            if row is None:
                raise SessionError("NO_SESSION", "unknown or revoked session")
            now = self.clock()
            if now >= _epoch(row["absolute_expires_at"]):
                self._revoke_row(conn, row, "expired", "auth.session_expired")
                failure = SessionError("SESSION_EXPIRED", "session reached its absolute lifetime")
            elif now >= _epoch(row["last_seen_at"]) + row["idle_timeout_s"]:
                self._revoke_row(conn, row, "idle", "auth.session_expired")
                failure = SessionError("SESSION_IDLE", "session expired after inactivity")
            elif row["membership_id"] is not None and not conn.execute(text(
                    "SELECT m.active AND u.disabled_at IS NULL FROM tenant_memberships m JOIN users u"
                    " ON u.user_id = m.user_id WHERE m.membership_id = :m"),
                    {"m": row["membership_id"]}).scalar():
                self._revoke_row(conn, row, "revoked", "auth.session_revoked")
                failure = SessionError("NO_SESSION", "the membership behind this session was revoked")
            elif client_status(self.db, row["tenant_id"], conn) in INACTIVE_CLIENT:  # Mission 39 lane H
                self._revoke_row(conn, row, "revoked", "auth.session_revoked")
                failure = SessionError(CLIENT_SUSPENDED, "this client organization is suspended or archived")
            elif row["user_id"] is not None and (conn.execute(text(  # batch 8 lane D: account status
                    "SELECT status FROM tenant_account_status WHERE tenant_id = :t AND user_id = :u"),
                    {"t": row["tenant_id"], "u": row["user_id"]}).scalar() or "active") != "active":
                self._revoke_row(conn, row, "revoked", "auth.session_revoked")
                failure = SessionError("ACCOUNT_SUSPENDED", "this account is suspended or disabled in this tenant")
            else:
                if touch and now > _epoch(row["last_seen_at"]):
                    row = conn.execute(text(f"UPDATE auth_sessions SET last_seen_at=:t WHERE session_row_id=:r"
                                            f" RETURNING {_COLS}"),
                                       {"t": _ts(now), "r": row["session_row_id"]}).mappings().one()
                rec = self._record(row)
        if failure is not None:  # the revocation above is committed; then refuse
            raise failure
        assert rec is not None
        return rec

    def rotate(self, token: str, *, principal: Principal | None = None) -> tuple[str, SessionRecord]:
        """New token for the same session (same ``session_id`` and absolute deadline); the old row is revoked
        (``rotated``) and linked by ``rotated_from``, in one transaction."""
        self.validate(token, touch=False)  # expiry / membership checks first
        with self.db.engine.begin() as conn:
            row = self._find(conn, token)
            if row is None:
                raise SessionError("NO_SESSION", "session was revoked concurrently")
            p = principal or self._record(row).principal
            if p.scope != self._record(row).principal.scope or p.actor_id != row["actor_id"]:
                raise ValueError("rotation cannot change the actor or the scope")
            self._revoke_row(conn, row, "rotated", "auth.session_rotated")
            new_token = secrets.token_urlsafe(32)
            new = self._insert(conn, p, token=new_token, session_id=row["session_id"],
                               created=_epoch(row["created_at"]), absolute=_epoch(row["absolute_expires_at"]),
                               auth_method=row["auth_method"], issuer=row["issuer"], acr=row["acr"],
                               amr=tuple(row["amr"] or ()), mfa=row["mfa"], user_id=row["user_id"],
                               membership_id=row["membership_id"], rotated_from=row["session_row_id"])
        return new_token, self._record(new)

    def revoke(self, token: str | None) -> bool:
        with self.db.engine.begin() as conn:
            row = self._find(conn, token)
            if row is None:
                return False
            self._revoke_row(conn, row, "logout", "auth.logout")
        return True

    def revoke_session(self, session_id: str, *, tenant_id: str, by: str | None = None) -> int:
        with self.db.engine.begin() as conn:
            _scope(conn, tenant_id)
            rows = conn.execute(text(f"SELECT {_COLS} FROM auth_sessions WHERE session_id=:s AND revoked_at IS NULL"
                                     " FOR UPDATE"), {"s": session_id}).mappings().all()
            for r in rows:
                self._revoke_row(conn, r, "revoked", "auth.session_revoked", by)
        return len(rows)

    def revoke_actor(self, actor_id: str, *, tenant_id: str | None = None, by: str | None = None) -> int:
        if not tenant_id:
            raise ValueError("revoke_actor needs the tenant (actor ids are tenant-local)")
        with self.db.engine.begin() as conn:
            _scope(conn, tenant_id)
            rows = conn.execute(text(f"SELECT {_COLS} FROM auth_sessions WHERE actor_id=:a AND revoked_at IS NULL"
                                     " FOR UPDATE"), {"a": actor_id}).mappings().all()
            for r in rows:
                self._revoke_row(conn, r, "actor_revoked", "auth.actor_sessions_revoked", by)
        return len(rows)

    def active_count(self, tenant_id: str | None = None) -> int:
        if not tenant_id:
            raise ValueError("active_count needs the tenant")
        now = _ts(self.clock())
        with self.db.engine.begin() as conn:
            _scope(conn, tenant_id)
            return int(conn.execute(text(
                "SELECT count(*) FROM auth_sessions WHERE revoked_at IS NULL AND absolute_expires_at > :n"
                " AND last_seen_at + make_interval(secs => idle_timeout_s) > :n"), {"n": now}).scalar_one())

    def memberships_view(self, rec: SessionRecord) -> list[dict[str, Any]]:
        """The session user's active memberships in the session tenant (RLS: never another tenant's)."""
        if not rec.user_id:
            return []
        with self.db.engine.begin() as conn:
            _scope(conn, rec.principal.scope.tenant_id)
            rows = conn.execute(text(
                "SELECT membership_id, tenant_id, brand_id, property_id, roles, kind FROM tenant_memberships"
                " WHERE user_id = :u AND active ORDER BY brand_id NULLS FIRST, property_id NULLS FIRST"),
                {"u": rec.user_id}).mappings().all()
        return [{"tenant_id": r["tenant_id"], "brand_id": r["brand_id"], "property_id": r["property_id"],
                 "roles": sorted(r["roles"]), "kind": r["kind"],
                 "current": str(r["membership_id"]) == rec.membership_id} for r in rows]


__all__ = ["DbMembershipStore", "DbSessionStore", "CLIENT_SUSPENDED", "INACTIVE_CLIENT", "client_status",
           "revoke_sessions_where"]
