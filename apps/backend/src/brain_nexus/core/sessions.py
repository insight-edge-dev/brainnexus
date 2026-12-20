"""Server-side sessions (batch 6, lane E; sandbox, pre-T00).

* A session token is 256 bits from ``secrets``; only its SHA-256 digest is stored, so a store dump cannot be
  replayed. Lookup is a dict access by digest (the digest of an unknown token reveals nothing).
* Idle timeout and absolute timeout are both enforced server-side; the absolute deadline never moves (rotation
  keeps it), so a session cannot be extended forever by activity or by rotating.
* Rotation (``rotate``) issues a new token and revokes the old one atomically; callers rotate on login and on
  any privilege change. Re-using a rotated-away token fails.
* Logout revokes; ``revoke_actor`` revokes every session of an actor (membership removed, account disabled).
* ``SessionAuthenticator`` exposes the same ``authenticate(authorization) -> Principal`` shape as
  ``core.authz.DevTokenAuthenticator`` so routers do not change.

``SessionStore`` is process-local (DB-free tests). Batch 7 lane B: ``core.identity_store.DbSessionStore`` is the
same interface on the ``auth_sessions`` table (migration 0013) and is what the app uses when a database is wired.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from brain_nexus.core.authz import AuthError, Principal
from brain_nexus.core.contracts import ErrorCode

# Conservative defaults (owner may tighten; loosening above the caps is refused).
DEFAULT_IDLE_S = 15 * 60
DEFAULT_ABSOLUTE_S = 8 * 3600
MAX_IDLE_S = 60 * 60
MAX_ABSOLUTE_S = 24 * 3600
SESSION_COOKIE = "__Host-bn_session"  # Secure, HttpOnly, SameSite=Lax, Path=/ (no Domain): see lane doc


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SessionRecord:
    session_id: str  # opaque, loggable handle (not the token)
    principal: Principal
    created_at: float
    last_seen_at: float
    absolute_expires_at: float
    idle_timeout_s: int
    auth_method: str  # "oidc" | "dev_token"
    issuer: str | None = None
    subject: str | None = field(default=None, repr=False)
    # batch 7 lane B
    acr: str | None = None
    amr: tuple[str, ...] = ()
    mfa: bool = False
    user_id: str | None = None
    membership_id: str | None = None
    row_id: str | None = None  # DB row of the current token (rotation chain); None in memory

    def idle_expires_at(self) -> float:
        return self.last_seen_at + self.idle_timeout_s

    def public_view(self, now: float) -> dict:
        p = self.principal
        return {"session_id": self.session_id, "actor_id": p.actor_id, "roles": sorted(p.roles),
                "scope": {"tenant_id": p.scope.tenant_id, "brand_id": p.scope.brand_id,
                          "property_id": p.scope.property_id},
                "audience": "client" if "client_viewer" in p.roles else "internal",
                "human": p.human, "auth_method": self.auth_method,
                "idle_expires_in_s": max(0, int(self.idle_expires_at() - now)),
                "absolute_expires_in_s": max(0, int(self.absolute_expires_at - now)),
                # batch 7 lane B
                "mfa": self.mfa, "acr": self.acr, "amr": list(self.amr),
                "user": ({"user_id": self.user_id, "issuer": self.issuer} if self.user_id else None)}


class SessionError(AuthError):
    def __init__(self, reason: str, message: str):
        super().__init__(ErrorCode.UNAUTHENTICATED, message)
        self.reason = reason


def check_timeouts(idle_timeout_s: int, absolute_timeout_s: int) -> None:
    if not 60 <= idle_timeout_s <= MAX_IDLE_S:
        raise ValueError(f"idle timeout must be between 60 and {MAX_IDLE_S} seconds")
    if not idle_timeout_s <= absolute_timeout_s <= MAX_ABSOLUTE_S:
        raise ValueError(f"absolute timeout must be between the idle timeout and {MAX_ABSOLUTE_S} seconds")


class SessionStore:
    def __init__(self, *, idle_timeout_s: int = DEFAULT_IDLE_S, absolute_timeout_s: int = DEFAULT_ABSOLUTE_S,
                 clock: Callable[[], float] = time.time):
        check_timeouts(idle_timeout_s, absolute_timeout_s)
        self.idle_timeout_s = idle_timeout_s
        self.absolute_timeout_s = absolute_timeout_s
        self.clock = clock
        self._by_digest: dict[str, SessionRecord] = {}
        self._lock = threading.Lock()

    def _purge(self, now: float) -> None:
        dead = [d for d, r in self._by_digest.items()
                if now >= r.absolute_expires_at or now >= r.idle_expires_at()]
        for d in dead:
            del self._by_digest[d]

    def create(self, principal: Principal, *, auth_method: str, issuer: str | None = None,
               subject: str | None = None, acr: str | None = None, amr: tuple[str, ...] = (), mfa: bool = False,
               user_id: str | None = None, membership_id: str | None = None) -> tuple[str, SessionRecord]:
        if auth_method not in ("oidc", "dev_token"):
            raise ValueError("unknown auth method")
        now = self.clock()
        token = secrets.token_urlsafe(32)
        rec = SessionRecord(session_id=secrets.token_hex(12), principal=principal, created_at=now,
                            last_seen_at=now, absolute_expires_at=now + self.absolute_timeout_s,
                            idle_timeout_s=self.idle_timeout_s, auth_method=auth_method, issuer=issuer,
                            subject=subject, acr=acr, amr=tuple(amr), mfa=mfa, user_id=user_id,
                            membership_id=membership_id)
        with self._lock:
            self._purge(now)
            self._by_digest[_digest(token)] = rec
        return token, rec

    def validate(self, token: str | None, *, touch: bool = True) -> SessionRecord:
        if not token or not isinstance(token, str) or len(token) > 256:
            raise SessionError("NO_SESSION", "no session")
        now = self.clock()
        d = _digest(token)
        with self._lock:
            rec = self._by_digest.get(d)
            if rec is None:
                raise SessionError("NO_SESSION", "unknown or revoked session")
            if now >= rec.absolute_expires_at:
                del self._by_digest[d]
                raise SessionError("SESSION_EXPIRED", "session reached its absolute lifetime")
            if now >= rec.idle_expires_at():
                del self._by_digest[d]
                raise SessionError("SESSION_IDLE", "session expired after inactivity")
            if touch:
                rec = replace(rec, last_seen_at=now)
                self._by_digest[d] = rec
            return rec

    def rotate(self, token: str, *, principal: Principal | None = None) -> tuple[str, SessionRecord]:
        """New token for the same session (optionally new principal); the old token is revoked atomically.
        The absolute deadline is preserved."""
        rec = self.validate(token, touch=False)
        new_token = secrets.token_urlsafe(32)
        new = replace(rec, principal=principal or rec.principal, last_seen_at=self.clock())
        with self._lock:
            if self._by_digest.pop(_digest(token), None) is None:
                raise SessionError("NO_SESSION", "session was revoked concurrently")
            self._by_digest[_digest(new_token)] = new
        return new_token, new

    def revoke(self, token: str | None) -> bool:
        if not token or not isinstance(token, str):
            return False
        with self._lock:
            return self._by_digest.pop(_digest(token), None) is not None

    def revoke_actor(self, actor_id: str, *, tenant_id: str | None = None, by: str | None = None) -> int:
        with self._lock:
            dead = [d for d, r in self._by_digest.items() if r.principal.actor_id == actor_id
                    and (tenant_id is None or r.principal.scope.tenant_id == tenant_id)]
            for d in dead:
                del self._by_digest[d]
            return len(dead)

    def active_count(self, tenant_id: str | None = None) -> int:
        with self._lock:
            self._purge(self.clock())
            return sum(1 for r in self._by_digest.values()
                       if tenant_id is None or r.principal.scope.tenant_id == tenant_id)

    def memberships_view(self, rec: SessionRecord) -> list[dict]:  # batch 7 lane B (DB store lists real rows)
        p = rec.principal
        return [{"tenant_id": p.scope.tenant_id, "brand_id": p.scope.brand_id, "property_id": p.scope.property_id,
                 "roles": sorted(p.roles), "kind": "client" if "client_viewer" in p.roles else "internal",
                 "current": True}]


class SessionAuthenticator:
    """``Authorization: Bearer <session token>`` (or the session cookie value) -> Principal."""

    def __init__(self, store: SessionStore):
        self.store = store

    def authenticate(self, authorization: str | None) -> Principal:
        if not authorization:
            raise AuthError(ErrorCode.UNAUTHENTICATED, "missing bearer token")
        parts = authorization.split(" ")
        if len(parts) != 2 or parts[0] != "Bearer" or not parts[1]:
            raise AuthError(ErrorCode.UNAUTHENTICATED, "malformed authorization header")
        return self.store.validate(parts[1]).principal

    def authenticate_cookie(self, cookie_value: str | None) -> Principal:
        return self.store.validate(cookie_value).principal


__all__ = ["check_timeouts", "DEFAULT_IDLE_S", "DEFAULT_ABSOLUTE_S", "MAX_IDLE_S", "MAX_ABSOLUTE_S", "SESSION_COOKIE",
           "SessionRecord", "SessionError", "SessionStore", "SessionAuthenticator"]
