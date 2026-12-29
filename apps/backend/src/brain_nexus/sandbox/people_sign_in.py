"""The sign-in side of the team and administration routes (Mission 47, PROPOSED ADR-0086; sandbox, pre-T00). The rules are in
``core.sign_in_accounts``. Without ``BN_IDP_PEOPLE_URL`` (every development computer) nothing here does anything and the routes work as before.

| Route | Who |
|---|---|
| ``GET  /sandbox/v1/clients/{tenant_id}/sign-in-service`` | administrator of the client / platform administrator |
| ``POST /sandbox/v1/clients/{tenant_id}/team/{actor_id}/roles`` | same; gives and takes roles on both sides |
| ``GET  /sandbox/v1/clients/{tenant_id}/team/{actor_id}/sign-in`` | same; asks the sign-in service now |
| ``POST /sandbox/v1/clients/{tenant_id}/team/{actor_id}/sign-in`` | same; ``repeat`` a step that failed, ``renew`` after a lost phone |
| ``GET  /sandbox/v1/clients/{tenant_id}/people-activity`` | same; what administrators did, from the audit chain (the platform: of every client) |

Every change needs a person who is signed in at the sign-in service with a second step.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.core.clients import PLATFORM_ADMIN_ROLE, ClientError, is_platform_admin, require_client_admin, target_tenant
from brain_nexus.core.contracts import AnswerTimestamp
from brain_nexus.core.sign_in_accounts import SignInAccounts
from brain_nexus.core.team import BY_PLATFORM, TEAM_ROLES, TeamStore
from brain_nexus.sandbox.service import SandboxError

NO_STORE = {"Cache-Control": "no-store"}


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SignInResult(BaseModel):
    done: bool = Field(description="false: the application did its part, the sign-in service did not; it can be repeated")
    text: str
    one_time_password: str | None = Field(description="only without an e-mail service, only here and only once")


class SignInService(BaseModel):
    managed: bool = Field(description="false: this installation does not make accounts at the sign-in service")
    mail: bool
    roles: list[str] = Field(description="roles that can be given here")
    may_invite: bool = Field(description="false: without an e-mail service the platform administrator does it")


class SignInState(BaseModel):
    managed: bool
    mail: bool
    account: Literal["unknown", "none", "invited", "waiting", "ready", "off", "administrator"]
    second_step: bool | None
    fits: bool = Field(description="the sign-in service gives exactly what the application says")
    may_repair: bool
    may_renew: bool
    text: str


class RolesIn(_In):
    roles: list[str] = Field(min_length=1, max_length=8)
    expected_version: int = Field(ge=0)


class RolesOut(BaseModel):
    actor_id: str
    roles: list[str]
    version: int
    revoked_sessions: int
    sign_in: SignInResult | None


class SignInAction(_In):
    action: Literal["repeat", "renew"]
    spoke_with_person: bool = False
    address_checked: bool = False


class PeopleActivityItem(BaseModel):
    seq: int
    at: AnswerTimestamp
    by: str | None
    action: str
    person: str | None
    client: str | None
    roles: list[str] | None
    reason: str | None


class PeopleActivityList(BaseModel):
    items: list[PeopleActivityItem]
    total: int


def accounts_of(svc: Any) -> SignInAccounts | None:
    return getattr(getattr(svc, "auth_runtime", None), "accounts", None)


def person_only(svc: Any, authorization: str | None) -> None:
    """Never a development token, never a session without the second step."""
    from brain_nexus.core.sessions import SessionError
    from brain_nexus.sandbox.auth_router import _REQUEST_AUTH

    ctx = _REQUEST_AUTH.get()
    if authorization or ctx is None or not ctx.cookie:
        raise SandboxError(403, "ADMIN_SESSION_REQUIRED", "people are managed only by somebody who is signed in with a personal account")
    try:
        rec = svc.auth_runtime.sessions.validate(ctx.cookie)
    except SessionError as e:
        raise SandboxError(401, "UNAUTHENTICATED", e.message, details={"reason": e.reason}) from None
    if rec.auth_method != "oidc" or not rec.principal.human:
        raise SandboxError(403, "ADMIN_SESSION_REQUIRED", "people are managed only by somebody who is signed in with a personal account")
    # a Super Admin whom this deployment lets in with the password alone (BN_OIDC_MFA_EXEMPT_ROLES); everybody else needs the second step
    needs = svc.auth_runtime.authenticator.config.mfa.privileged_roles
    if not rec.mfa and not (is_platform_admin(rec.principal) and PLATFORM_ADMIN_ROLE not in needs):
        raise SandboxError(403, "MFA_REQUIRED", "sign in again with the second step to manage people")


def managed(svc: Any, authorization: str | None) -> SignInAccounts | None:
    """For a change: the accounts, after the check of the person; None where this installation has none."""
    acc = accounts_of(svc)
    if acc is not None:
        person_only(svc, authorization)
    return acc


def follow(svc: Any, p: Any, tenant_id: str, actor_id: str) -> dict[str, Any] | None:
    acc = accounts_of(svc)
    return acc.follow(p, target_tenant(p, tenant_id), actor_id) if acc else None


def build_sign_in_router(svc: Any) -> APIRouter:
    team = TeamStore(svc.db, svc.settings)
    r = APIRouter(prefix="/sandbox/v1/clients", tags=["client-onboarding"])

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    def admin(authorization: str | None, tenant_id: str) -> tuple[Any, str]:
        p = svc.principal(authorization)
        tid = call(target_tenant, p, tenant_id)
        call(require_client_admin, p, tid)
        return p, tid

    @r.get("/{tenant_id}/sign-in-service", response_model=SignInService)
    def service(tenant_id: str, authorization: str | None = Header(default=None)):
        p, _tid = admin(authorization, tenant_id)
        acc, may = accounts_of(svc), TEAM_ROLES if is_platform_admin(p) else TEAM_ROLES - BY_PLATFORM
        if acc is None:
            return {"managed": False, "mail": False, "roles": sorted(may), "may_invite": True}
        return {"managed": True, "mail": acc.cfg.mail, "roles": sorted(may & set(acc.cfg.groups)), "may_invite": acc.cfg.mail or is_platform_admin(p)}

    @r.post("/{tenant_id}/team/{actor_id}/roles", response_model=RolesOut)
    def roles(tenant_id: str, actor_id: str, body: RolesIn, authorization: str | None = Header(default=None)):
        p, tid = admin(authorization, tenant_id)
        acc = managed(svc, authorization)
        if acc:
            call(acc.check_change, p, tid, actor_id, body.roles)
        out = call(team.set_roles, p, tid, actor_id, body.roles, body.expected_version)
        return {**out, "sign_in": acc.follow(p, tid, actor_id) if acc else None}

    @r.get("/{tenant_id}/team/{actor_id}/sign-in", response_model=SignInState)
    def state(tenant_id: str, actor_id: str, authorization: str | None = Header(default=None)):
        p, tid = admin(authorization, tenant_id)
        acc, status = accounts_of(svc), call(team.status_of, tid, actor_id)
        if acc is None:
            return {"managed": False, "mail": False, "account": "unknown", "second_step": None, "fits": True, "may_repair": False, "may_renew": False,
                    "text": "Accounts at the sign-in service are not managed by this installation."}
        return {"managed": True, **acc.state(p, tid, actor_id, status)}

    @r.post("/{tenant_id}/team/{actor_id}/sign-in", response_model=SignInResult)
    def act(tenant_id: str, actor_id: str, body: SignInAction, authorization: str | None = Header(default=None)):
        p, tid = admin(authorization, tenant_id)
        acc, status = managed(svc, authorization), call(team.status_of, tid, actor_id)
        if acc is None:
            raise SandboxError(409, "SIGN_IN_NOT_MANAGED", "accounts at the sign-in service are not managed by this installation")
        if call(team.is_self, p, tid, actor_id):
            raise SandboxError(403, "SELF_ADMINISTRATION", "nobody changes their own access; another administrator does it")
        if body.action == "renew":
            if status != "active":
                raise SandboxError(409, "NO_SIGN_IN", "this person has no sign-in that could be renewed")
            out = call(acc.renew, p, tid, actor_id, spoke_with_person=body.spoke_with_person)
        else:
            out = call(acc.follow, p, tid, actor_id, first=status in ("invited", "active"), address_checked=body.address_checked)
        return JSONResponse(SignInResult(**out).model_dump(), headers=NO_STORE)

    @r.get("/{tenant_id}/people-activity", response_model=PeopleActivityList)
    def activity(tenant_id: str, limit: int = Query(default=25, ge=1, le=100), offset: int = Query(default=0, ge=0, le=1_000_000),
                 authorization: str | None = Header(default=None)):
        _p, tid = admin(authorization, tenant_id)
        where = ("FROM audit_log WHERE tenant_id = :t AND event->'envelope'->>'event_type' ~ '^((team|identity)[.]|client[.](created|"
                 "activated|suspended|reactivated|archived|updated|exported|brand_added|brand_updated|plan_changed|limits_changed)$)'")
        with svc.db.scoped(tid) as conn:
            total = conn.execute(text(f"SELECT count(*) {where}"), {"t": tid}).scalar_one()
            rows = conn.execute(text(f"SELECT chain_index, created_at, event->'envelope' AS e, event->'detail' AS d {where}"
                                     " ORDER BY chain_index DESC LIMIT :n OFFSET :o"), {"t": tid, "n": limit, "o": offset}).mappings().all()
        items = []
        for x in rows:
            d = x["d"] if isinstance(x["d"], dict) else {}
            who = next((d[k] for k in ("person_name", "member", "target_actor_id", "granted_actor_id") if isinstance(d.get(k), str)), None)
            given = d.get("roles")
            items.append({"seq": x["chain_index"], "at": x["created_at"], "by": x["e"].get("actor_id"), "action": x["e"].get("event_type"), "person": who,
                          "client": d.get("client"), "roles": given if isinstance(given, list) else None, "reason": d.get("reason") or d.get("note")})
        return {"items": items, "total": total}

    return r


__all__ = ["NO_STORE", "SignInResult", "SignInState", "accounts_of", "build_sign_in_router", "follow", "managed"]
