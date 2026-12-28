"""Deterministic authN/authZ STUB (PROTOTYPE, dev/test only — NOT production authentication).

* Bearer tokens come from ``BN_PROTO_DEV_TOKENS`` (JSON: token -> principal). Only SHA-256
  digests are kept in memory; comparison is constant-time.
* Scope is derived from the authenticated principal, never from the payload. A payload
  scope is a claim that must match exactly, otherwise DENY.
* Deny by default: anything missing, malformed, unknown or ambiguous is denied.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from dataclasses import dataclass

from brain_nexus.config.environment import canonical_env
from brain_nexus.config.settings import ALLOWED_ENVS
from brain_nexus.core.contracts import ErrorCode, Scope


class AuthError(Exception):
    def __init__(self, code: ErrorCode, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Principal:
    actor_id: str
    roles: frozenset[str]
    scope: Scope
    human: bool = False
    # Mission 39 lane H (additive, default = unchanged behaviour): the IdP user behind an OIDC session (one human
    # across sessions / roles / actor ids) and an optional social-account scope narrowed by the client team roster
    # (None = every account the brand scope allows).
    user_id: str | None = None
    accounts: frozenset[str] | None = None
    # Mission 39 lane J (additive): the opaque, loggable session handle of a cookie session (never the token). Set
    # only by ``sandbox.auth_router.session_principal``; recorded on approval sign-offs. ``None`` for bearer/workload.
    session_id: str | None = None
    # Mission 45 (T17): a person with chosen access. ``brands`` / ``properties``: what the grants in force name (None = not
    # limited this way); ``access_role``: the role of the grant that applies; ``rostered``: a dev token judged by the client's
    # team list like a real session (development/test only).
    brands: frozenset[str] | None = None
    properties: frozenset[str] | None = None
    access_role: str | None = None
    rostered: bool = False


def sees_brand(principal: Principal, brand_id: str | None) -> bool:
    """May this person see something of ``brand_id``? For records that are not in the database (its own policy judges those).
    A record without a brand belongs to the whole client: a person with chosen brands does not see it."""
    if principal.scope.brand_id is not None:
        return brand_id == principal.scope.brand_id
    return principal.brands is None or brand_id in principal.brands


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


class DevTokenAuthenticator:
    """Static dev bearer tokens. Refuses to exist outside BN_ENV in {dev,test}."""

    def __init__(self, table: dict[str, dict]):
        named = (os.environ.get("BN_ENV") or "").strip()
        if not named:
            # A server whose BN_ENV was forgotten must not become a development machine by itself (Mission 45).
            raise RuntimeError("BN_ENV is not set: development sign-in exists only where BN_ENV names "
                               "development or test")
        env = canonical_env(named)
        if env not in ALLOWED_ENVS:
            # Staging/production need a real identity provider (not specified yet): refuse, never fall back.
            raise RuntimeError("dev token authenticator is forbidden outside development/test")
        self._entries: list[tuple[bytes, Principal]] = []
        for token, spec in table.items():
            if len(token) < 24:
                raise ValueError("dev tokens must be >= 24 chars")
            principal = Principal(
                actor_id=spec["actor_id"],
                roles=frozenset(spec.get("roles", [])),
                scope=Scope(
                    tenant_id=spec["tenant_id"],
                    brand_id=spec.get("brand_id"),
                    property_id=spec.get("property_id"),
                ),
                human=bool(spec.get("human", False)),
                # Mission 39 lane J (dev/test only): an optional social-account scope, like a roster-narrowed session
                accounts=frozenset(spec["accounts"]) if spec.get("accounts") is not None else None,
                rostered=bool(spec.get("rostered", False)),
            )
            self._entries.append((_digest(token), principal))

    @classmethod
    def from_env(cls) -> "DevTokenAuthenticator":
        raw = os.environ.get("BN_PROTO_DEV_TOKENS", "{}")
        return cls(json.loads(raw))

    def authenticate(self, authorization: str | None) -> Principal:
        if not authorization:
            raise AuthError(ErrorCode.UNAUTHENTICATED, "missing bearer token")
        parts = authorization.split(" ")
        if len(parts) != 2 or parts[0] != "Bearer" or not parts[1]:
            raise AuthError(ErrorCode.UNAUTHENTICATED, "malformed authorization header")
        d = _digest(parts[1])
        match: Principal | None = None
        for known, principal in self._entries:  # constant-time per entry, scan all
            if hmac.compare_digest(known, d):
                match = principal
        if match is None:
            raise AuthError(ErrorCode.UNAUTHENTICATED, "unknown token")
        return match


def authorize_scope(principal: Principal, claim: Scope) -> Scope:
    """Exact-scope check. Returns the principal-derived scope (the authority)."""
    s = principal.scope
    if (claim.tenant_id, claim.brand_id, claim.property_id) != (s.tenant_id, s.brand_id, s.property_id):
        raise AuthError(ErrorCode.SCOPE_MISMATCH, "claimed scope does not match authenticated scope")
    return s


def authorize_brand(principal: Principal, tenant_id: str, brand_id: str) -> None:
    """Brand-level access (memory reads): exact tenant and brand required."""
    s = principal.scope
    if s.tenant_id != tenant_id or s.brand_id is None or s.brand_id != brand_id:
        raise AuthError(ErrorCode.FORBIDDEN, "cross-brand access denied")


def authorize_account(principal: Principal, account_id: str | None) -> None:
    """Account-level access (Mission 39 lane H): a principal narrowed to specific social accounts may only touch
    those. ``None`` account (no account involved) is allowed; deny by default otherwise."""
    if principal.accounts is None or account_id is None:
        return
    if account_id not in principal.accounts:
        raise AuthError(ErrorCode.FORBIDDEN, "account is outside the member's account scope")


def account_in_scope(principal: Principal, account_id: str | None) -> bool:
    """Mission 39 lane J: the boolean form of ``authorize_account`` (lists filter with it, routes refuse with it)."""
    return principal.accounts is None or account_id is None or account_id in principal.accounts


NOT_YOUR_PROPERTY = "this account does not belong to your property: somebody who works for the whole brand changes it"

WHOLE_BRAND = "This belongs to the whole brand; somebody with access to the whole brand changes it."


def property_in_scope(principal: Principal, property_id: str | None) -> bool:
    """Mission 46: somebody limited to one property changes only what belongs to it. What belongs to no property (``None``) is for
    people of the whole brand."""
    return principal.scope.property_id in (None, property_id)


OTHER_PROPERTY = "This belongs to another property. You work for one property and change only what belongs to it."


def why_not_property(principal: Principal, property_id: str | None) -> str | None:
    """Mission 46: why somebody limited to one property may not change a piece or a run of this property; ``None``: they may. What names
    no property (``None``) belongs to the whole brand. People of the whole brand and of the platform are never refused here."""
    return None if property_in_scope(principal, property_id) else WHOLE_BRAND if property_id is None else OTHER_PROPERTY


def require_role(principal: Principal, role: str) -> None:
    if role not in principal.roles:
        raise AuthError(ErrorCode.FORBIDDEN, f"role {role!r} required")


# ---- Batch 6 lane E: identity separation + client/internal boundary (additive) -------------------------------
from brain_nexus.core.separation import SELF_APPROVAL, SELF_APPROVAL_MESSAGE, is_self_decision  # noqa: E402

CLIENT_ROLES = frozenset({"client_viewer"})
APPROVER_ROLES = frozenset({"sandbox_approver"})


def is_client(principal: Principal) -> bool:
    """A principal holding any client role is a client, whatever else it holds (most restrictive wins)."""
    return bool(principal.roles & CLIENT_ROLES)


def require_internal(principal: Principal) -> None:
    if is_client(principal):
        raise AuthError(ErrorCode.FORBIDDEN, "client principals have no internal powers")


def authorize_approval(principal: Principal, *, operator_id: str | None, author_id: str | None = None) -> None:
    """The approver of an item must be a human internal approver and never its operator or author (R16-02).

    Exact actor-id comparison (``core.separation.is_self_decision``); identities come from the server-side
    membership, never from token claims, so one person cannot hold two ids for the same tenant by claim alone.
    """
    require_internal(principal)
    if not principal.human:
        raise AuthError(ErrorCode.FORBIDDEN, "approvals require a human principal")
    if not (principal.roles & APPROVER_ROLES):
        raise AuthError(ErrorCode.FORBIDDEN, "approver role required")
    if is_self_decision(operator_id, principal.actor_id) or is_self_decision(author_id, principal.actor_id):
        raise AuthError(ErrorCode.FORBIDDEN, f"{SELF_APPROVAL}: {SELF_APPROVAL_MESSAGE}")
