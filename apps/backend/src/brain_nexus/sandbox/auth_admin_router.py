"""/sandbox/v1/admin/*: tenant identity administration (batch 8 lane D; sandbox, pre-T00).

Mounted by ``sandbox.auth_router.install_auth``. Every call is authorized here, deterministically, on every request:
an OIDC session cookie (never a dev bearer token), MFA proven on that session, ``tenant_admin`` on a tenant-wide
membership, human, internal; unsafe methods need an allowlisted ``Origin``. Rules for the changes themselves live in
``core.identity_admin`` (no self-administration, configured role maxima, admin/approver separation, session
revocation on removal/role change/suspension, audit chain).

* ``GET  /access``: whether the caller may administer, and why not (for a disabled-with-reason UI).
* ``GET  /memberships[?include_inactive=true]``, ``POST /memberships``, ``PUT /memberships/{id}/roles``,
  ``POST /memberships/{id}/remove``
* ``PUT  /accounts/{user_id}/status`` (active | suspended | disabled; disabled is terminal)
* ``GET  /sessions``, ``POST /sessions/{session_id}/revoke``, ``POST /actors/{actor_id}/sessions/revoke``
* ``GET  /login-denials``: recent ``auth.login_denied`` audit records (reason + subject hash only).

Mission 45 (``core.platform_admins``): the platform administrators themselves. Same session rules, but the caller holds
``platform_admin`` in the platform organization; ``tenant_admin`` is not enough there, and never sees these paths work.

* ``GET  /platform-administrators``: who they are, their open sessions, and the requests for a further one
* ``POST /platform-administrators/requests/{id}/decision`` (confirm | refuse; the request itself is made on the server)
* ``POST /platform-administrators/{membership_id}/sessions/end`` and ``/remove`` (never oneself, never the last one)
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.core.authz import is_client
from brain_nexus.core.clients import PLATFORM_ADMIN_ROLE, ClientError, is_platform_admin
from brain_nexus.core.contracts import UtcTimestamp
from brain_nexus.core.identity_admin import ADMIN_ROLE, STATUSES, AdminContext, AdminError, IdentityAdmin
from brain_nexus.core.platform_admins import PlatformAdmins
from brain_nexus.core.sessions import SessionError
from brain_nexus.sandbox.people_sign_in import SignInResult, accounts_of, follow
from brain_nexus.sandbox.service import SandboxError

Id = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MembershipCreate(_In):
    subject: str = Field(min_length=1, max_length=255)
    actor_id: str = Id
    brand_id: str | None = Field(default=None, max_length=128)
    property_id: str | None = Field(default=None, max_length=128)
    roles: list[str] = Field(min_length=1, max_length=16)
    kind: Literal["internal", "client"] = "internal"
    issuer: str | None = Field(default=None, max_length=512)


class RolesUpdate(_In):
    roles: list[str] = Field(min_length=1, max_length=16)


class StatusUpdate(_In):
    status: Literal["active", "suspended", "disabled"]
    reason: str = Field(min_length=1, max_length=256)


class AdminAccess(BaseModel):
    can_administer: bool
    reason: str | None
    actor_id: str
    tenant_id: str
    auth_method: str
    mfa: bool
    assignable_roles: list[str]
    privileged_roles: list[str]
    statuses: list[str]
    issuer_configured: bool


class MembershipOut(BaseModel):
    membership_id: str
    user_id: str
    tenant_id: str
    brand_id: str | None
    property_id: str | None
    actor_id: str
    roles: list[str]
    kind: str
    human: bool
    active: bool
    created_by: str
    created_at: UtcTimestamp
    revoked_at: UtcTimestamp | None
    revoked_by: str | None
    subject: str
    last_login_at: UtcTimestamp | None
    account_status: str
    account_status_reason: str | None
    mfa_required_roles: list[str]
    revoked_sessions: int = 0
    previous_membership_id: str | None = None
    sign_in: SignInResult | None = None  # Mission 47: what happened at the sign-in service


class MembershipList(BaseModel):
    items: list[MembershipOut]


class AccountStatusOut(BaseModel):
    user_id: str
    tenant_id: str
    status: str
    previous_status: str
    revoked_sessions: int
    sign_in: SignInResult | None = None


class AdminSessionOut(BaseModel):
    session_id: str
    actor_id: str
    user_id: str | None
    brand_id: str | None
    property_id: str | None
    roles: list[str]
    auth_method: str
    mfa: bool
    created_at: UtcTimestamp
    last_seen_at: UtcTimestamp
    idle_expires_at: UtcTimestamp
    absolute_expires_at: UtcTimestamp


class AdminSessionList(BaseModel):
    items: list[AdminSessionOut]


class RevokeResult(BaseModel):
    revoked_sessions: int


class LoginDenialOut(BaseModel):
    chain_index: int
    recorded_at: UtcTimestamp
    reason: str | None
    subject_hash: str | None
    brand_id: str | None
    property_id: str | None


class LoginDenialList(BaseModel):
    items: list[LoginDenialOut]


class PlatformAdminOut(BaseModel):
    membership_id: str
    actor_id: str
    added_by: str
    added_at: UtcTimestamp
    last_sign_in_at: UtcTimestamp | None
    account_status: str
    open_sessions: int
    you: bool


class PlatformAdminRequestOut(BaseModel):
    request_id: str
    actor_id: str
    person_name: str
    requested_by: str
    reason: str
    requested_at: UtcTimestamp
    expires_at: UtcTimestamp
    server_confirmation_from: UtcTimestamp = Field(description="from then on a second person can confirm it on the server")
    state: Literal["open", "confirmed", "refused", "expired"]
    closed_by: str | None
    closed_in: Literal["app", "server"] | None
    closed_note: str | None
    closed_at: UtcTimestamp | None
    for_you: bool = Field(description="the signed-in person is the one it is for, and cannot confirm it")


class PlatformAdminList(BaseModel):
    items: list[PlatformAdminOut]
    requests: list[PlatformAdminRequestOut]
    able_to_act: int = Field(description="administrators with an active account; never less than one after a change")
    wait_hours: int


class PlatformAdminDecision(_In):
    decision: Literal["confirm", "refuse"]
    note: str = Field(min_length=5, max_length=500)


class PlatformAdminReason(_In):
    reason: str = Field(min_length=5, max_length=500)


def build_auth_admin_router(svc: Any, rt: Any, admin: IdentityAdmin) -> APIRouter:
    from brain_nexus.sandbox.auth_router import SAFE_METHODS, _REQUEST_AUTH

    r = APIRouter(prefix="/sandbox/v1/admin", tags=["identity-admin"])

    def _why_not(rec: Any) -> str | None:
        p = rec.principal
        if rec.auth_method != "oidc":
            return "ADMIN_SESSION_REQUIRED"
        current = [m for m in rt.sessions.memberships_view(rec) if m["current"]]
        if not current or ADMIN_ROLE not in current[0]["roles"]:
            return "ADMIN_ROLE_REQUIRED"
        if is_client(p) or not p.human:
            return "FORBIDDEN"
        if not rec.mfa or ADMIN_ROLE not in p.roles:
            return "MFA_REQUIRED"  # held by the membership, withheld without MFA (checked on every request)
        if p.scope.brand_id is not None:
            return "ADMIN_SCOPE_REQUIRED"
        return None

    def _session(authorization: str | None) -> Any:
        if authorization:
            raise SandboxError(403, "ADMIN_SESSION_REQUIRED",
                               "identity administration needs a signed-in OIDC session (dev tokens never administer)")
        ctx = _REQUEST_AUTH.get()
        if ctx is None or not ctx.cookie:
            raise SandboxError(401, "UNAUTHENTICATED", "no session: sign in")
        try:
            rec = rt.sessions.validate(ctx.cookie)
        except SessionError as e:
            raise SandboxError(401, "UNAUTHENTICATED", e.message, details={"reason": e.reason}) from None
        from brain_nexus.core.rate_limit import note_authenticated  # Mission 40 recovery: verified session

        note_authenticated()
        if ctx.method not in SAFE_METHODS and ctx.origin not in rt.origins:
            raise SandboxError(403, "CSRF_ORIGIN_DENIED", "cookie-authenticated request from a non-allowlisted origin")
        return rec

    def _admin(authorization: str | None) -> AdminContext:
        rec = _session(authorization)
        why = _why_not(rec)
        if why is not None:
            raise SandboxError(403, why, {
                "ADMIN_SESSION_REQUIRED": "identity administration needs an OIDC session",
                "FORBIDDEN": "only a human internal principal may administer",
                "ADMIN_ROLE_REQUIRED": "role 'tenant_admin' required",
                "MFA_REQUIRED": "sign in again with MFA to administer",
                "ADMIN_SCOPE_REQUIRED": "tenant administration needs a tenant-wide membership (no brand)",
            }[why])
        p = rec.principal
        return AdminContext(actor_id=p.actor_id, tenant_id=p.scope.tenant_id, user_id=rec.user_id,
                            session_id=rec.session_id)

    admins = PlatformAdmins(svc.db, svc.settings)

    def _platform_admin(authorization: str | None) -> AdminContext:
        rec = _session(authorization)
        p = rec.principal
        if rec.auth_method != "oidc" or not is_platform_admin(p):
            held = [m for m in rt.sessions.memberships_view(rec) if m["current"] and PLATFORM_ADMIN_ROLE in m["roles"]]
            if held and not rec.mfa:
                raise SandboxError(403, "MFA_REQUIRED", "sign in again with MFA to administer the platform")
            raise SandboxError(403, "PLATFORM_ADMIN_REQUIRED", "only a signed-in platform administrator may do this")
        return AdminContext(actor_id=p.actor_id, tenant_id=p.scope.tenant_id, user_id=rec.user_id,
                            session_id=rec.session_id)

    def _run(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except AdminError as e:
            raise SandboxError(e.status, e.code, e.message) from None

    def _gives(authorization: str | None, roles: list[str]) -> None:
        """Mission 47: before something is given that the sign-in service has to give too."""
        if (acc := accounts_of(svc)) is not None:
            try:
                acc.may_give(svc.principal(authorization))
                acc.check_roles(roles)
            except ClientError as e:
                raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    def _followed(authorization: str | None, a: AdminContext, out: dict[str, Any], actor_id: str | None) -> dict[str, Any]:
        """``a``: the person who did it. Somebody who took away their own last access is not here."""
        return {**out, "sign_in": follow(svc, svc.principal(authorization), a.tenant_id, actor_id) if actor_id else None}

    @r.get("/access", response_model=AdminAccess)
    def access(authorization: str | None = Header(default=None)):
        pol = admin.policy
        base = {"assignable_roles": sorted(pol.assignable_roles), "privileged_roles": sorted(pol.privileged_roles),
                "statuses": list(STATUSES), "issuer_configured": bool(pol.issuer)}
        if authorization:  # dev bearer token (development/test only): authenticate, then explain
            p = svc.principal(authorization, client_ok=True)
            return {**base, "can_administer": False, "reason": "ADMIN_SESSION_REQUIRED", "actor_id": p.actor_id,
                    "tenant_id": p.scope.tenant_id, "auth_method": "dev_token", "mfa": False}
        rec = _session(None)
        p = rec.principal
        return {**base, "can_administer": _why_not(rec) is None, "reason": _why_not(rec), "actor_id": p.actor_id,
                "tenant_id": p.scope.tenant_id, "auth_method": rec.auth_method, "mfa": bool(rec.mfa)}

    @r.get("/memberships", response_model=MembershipList)
    def memberships(include_inactive: bool = False, authorization: str | None = Header(default=None)):
        a = _admin(authorization)
        return {"items": admin.list_memberships(a.tenant_id, include_inactive=include_inactive)}

    @r.post("/memberships", response_model=MembershipOut, status_code=201)
    def create(body: MembershipCreate, authorization: str | None = Header(default=None)):
        a = _admin(authorization)
        _gives(authorization, body.roles)
        out = _run(admin.grant, a, subject=body.subject, actor_id=body.actor_id, brand_id=body.brand_id,
                   property_id=body.property_id, roles=body.roles, kind=body.kind, issuer=body.issuer)
        out = _followed(authorization, a, out, out["actor_id"])
        return JSONResponse(status_code=201, content=MembershipOut(**out).model_dump(mode="json"))

    @r.put("/memberships/{membership_id}/roles", response_model=MembershipOut)
    def update_roles(membership_id: str, body: RolesUpdate, authorization: str | None = Header(default=None)):
        a = _admin(authorization)
        _gives(authorization, body.roles)
        out = _run(admin.update_roles, a, membership_id, body.roles)
        return _followed(authorization, a, out, out["actor_id"])

    @r.post("/memberships/{membership_id}/remove", response_model=MembershipOut)
    def remove(membership_id: str, authorization: str | None = Header(default=None)):
        a = _admin(authorization)
        out = _run(admin.remove, a, membership_id)
        return _followed(authorization, a, out, out["actor_id"])

    @r.put("/accounts/{user_id}/status", response_model=AccountStatusOut)
    def status(user_id: str, body: StatusUpdate, authorization: str | None = Header(default=None)):
        a = _admin(authorization)
        if body.status == "active":
            _gives(authorization, [])
        out = _run(admin.set_status, a, user_id, body.status, body.reason)
        with svc.db.scoped(a.tenant_id) as conn:
            actor = conn.execute(text("SELECT actor_id FROM tenant_memberships WHERE tenant_id = :t AND user_id = CAST(:u AS uuid) ORDER BY active"
                                      " DESC, created_at DESC LIMIT 1"), {"t": a.tenant_id, "u": user_id}).scalar()
        return _followed(authorization, a, out, actor)

    @r.get("/sessions", response_model=AdminSessionList)
    def sessions(authorization: str | None = Header(default=None)):
        a = _admin(authorization)
        return {"items": admin.list_sessions(a.tenant_id)}

    @r.post("/sessions/{session_id}/revoke", response_model=RevokeResult)
    def revoke_session(session_id: str, authorization: str | None = Header(default=None)):
        a = _admin(authorization)
        if not session_id.isalnum() or len(session_id) > 64:
            raise SandboxError(404, "NOT_FOUND", "no active session with this id in this tenant")
        return {"revoked_sessions": _run(admin.revoke_session, a, session_id)}

    @r.post("/actors/{actor_id}/sessions/revoke", response_model=RevokeResult)
    def revoke_actor(actor_id: str, authorization: str | None = Header(default=None)):
        a = _admin(authorization)
        return {"revoked_sessions": _run(admin.revoke_actor, a, actor_id)}

    @r.get("/login-denials", response_model=LoginDenialList)
    def denials(limit: int = 100, authorization: str | None = Header(default=None)):
        a = _admin(authorization)
        return {"items": admin.list_denials(a.tenant_id, limit=limit)}

    # ---- Mission 45: platform administrators --------------------------------------------------------------------
    @r.get("/platform-administrators", response_model=PlatformAdminList)
    def platform_admins(authorization: str | None = Header(default=None)):
        return _run(admins.view, _platform_admin(authorization))

    @r.post("/platform-administrators/requests/{request_id}/decision", response_model=PlatformAdminList)
    def decide_platform_admin(request_id: str, body: PlatformAdminDecision,
                              authorization: str | None = Header(default=None)):
        return _run(admins.decide, _platform_admin(authorization), request_id, confirm=body.decision == "confirm",
                    note=body.note)

    @r.post("/platform-administrators/{membership_id}/sessions/end", response_model=RevokeResult)
    def end_platform_admin_sessions(membership_id: str, body: PlatformAdminReason,
                                    authorization: str | None = Header(default=None)):
        a = _platform_admin(authorization)
        return {"revoked_sessions": _run(admins.end_sessions, membership_id=membership_id, by=a.actor_id,
                                         reason=body.reason, admin=a)}

    @r.post("/platform-administrators/{membership_id}/remove", response_model=PlatformAdminList)
    def remove_platform_admin(membership_id: str, body: PlatformAdminReason,
                              authorization: str | None = Header(default=None)):
        return _run(admins.remove, _platform_admin(authorization), membership_id, reason=body.reason)

    return r


__all__ = ["build_auth_admin_router", "MembershipCreate", "RolesUpdate", "StatusUpdate", "AdminAccess",
           "MembershipOut", "MembershipList", "AccountStatusOut", "AdminSessionOut", "AdminSessionList",
           "RevokeResult", "LoginDenialOut", "LoginDenialList"]
