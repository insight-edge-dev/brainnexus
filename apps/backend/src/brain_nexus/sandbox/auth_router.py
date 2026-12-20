"""/auth/v1/*: OIDC login, session and logout endpoints (batch 6, lane E; sandbox, pre-T00).

No identity provider is approved yet. Without OIDC configuration every login endpoint answers 503
``IDP_DECISION_PENDING`` and ``GET /auth/v1/status`` says so; development/test keep the static dev tokens.
The browser only ever holds the opaque session cookie (``__Host-bn_session``: Secure, HttpOnly, SameSite=Lax,
Path=/); state, nonce and the PKCE verifier stay server-side. Nothing here performs a network call: the token
exchange is injected (the shipped exchanger refuses).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Cookie, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.authz import AuthError
from brain_nexus.core.contracts import ErrorCode, Scope
from brain_nexus.core.oidc import IDP_DECISION_PENDING, OidcAuthenticator, OidcError
from brain_nexus.core.sessions import SESSION_COOKIE, SessionError, SessionStore

_STATUS = {ErrorCode.UNAUTHENTICATED: 401, ErrorCode.FORBIDDEN: 403, ErrorCode.VALIDATION_FAILED: 422}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginStartRequest(_Strict):
    redirect_uri: str = Field(min_length=1, max_length=2048)
    tenant_id: str = Field(min_length=1, max_length=128)
    brand_id: str | None = Field(default=None, max_length=128)
    property_id: str | None = Field(default=None, max_length=128)


class LoginStartResponse(_Strict):
    authorization_url: str
    state: str
    expires_in_s: int


class CallbackRequest(_Strict):
    state: str = Field(min_length=1, max_length=256)
    code: str = Field(min_length=1, max_length=2048)
    redirect_uri: str = Field(min_length=1, max_length=2048)


class SessionScope(_Strict):
    tenant_id: str
    brand_id: str | None
    property_id: str | None


class SessionView(_Strict):
    session_id: str
    actor_id: str
    roles: list[str]
    scope: SessionScope
    audience: str  # "internal" | "client"
    human: bool
    auth_method: str
    idle_expires_in_s: int
    absolute_expires_in_s: int


class AuthStatus(_Strict):
    oidc: str  # "CONFIGURED" | "PENDING"
    reason: str | None
    login_available: bool
    rp_logout_available: bool
    session_cookie: str
    dev_tokens_allowed: bool


class LogoutResponse(_Strict):
    revoked: bool
    logout_url: str | None


def _error(status: int, code: str, reason: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error_code": code, "reason": reason, "message": message})


def _auth_error(e: AuthError) -> JSONResponse:
    reason = getattr(e, "reason", e.code.value)
    return _error(_STATUS.get(e.code, 401), e.code.value, reason, e.message)


def _pending() -> JSONResponse:
    return _error(503, "UNAVAILABLE", IDP_DECISION_PENDING,
                  "no identity provider is configured (owner decision pending)")


def build_auth_router(authenticator: OidcAuthenticator | None, sessions: SessionStore, *,
                      env: str) -> APIRouter:
    r = APIRouter(prefix="/auth/v1")
    dev_ok = env in ("development", "test")

    def _set_cookie(resp: Response, token: str) -> None:
        resp.set_cookie(SESSION_COOKIE, token, max_age=sessions.absolute_timeout_s, path="/", secure=True,
                        httponly=True, samesite="lax")

    @r.get("/status", response_model=AuthStatus)
    def status() -> dict[str, Any]:
        a = authenticator
        return {"oidc": "CONFIGURED" if a else "PENDING", "reason": None if a else IDP_DECISION_PENDING,
                "login_available": a is not None,
                "rp_logout_available": bool(a and a.config.end_session_endpoint),
                "session_cookie": SESSION_COOKIE, "dev_tokens_allowed": dev_ok}

    @r.post("/login", response_model=LoginStartResponse)
    def login(body: LoginStartRequest):
        if authenticator is None:
            return _pending()
        try:
            start = authenticator.begin_login(body.redirect_uri, Scope(tenant_id=body.tenant_id,
                                                                       brand_id=body.brand_id,
                                                                       property_id=body.property_id))
        except AuthError as e:
            return _auth_error(e)
        return {"authorization_url": start.authorization_url, "state": start.state,
                "expires_in_s": int(start.expires_at - authenticator.clock())}

    @r.post("/callback", response_model=SessionView)
    def callback(body: CallbackRequest, bn_session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
        if authenticator is None:
            return _pending()
        try:
            principal, claims = authenticator.complete_login(state=body.state, code=body.code,
                                                             redirect_uri=body.redirect_uri)
        except AuthError as e:
            return _auth_error(e)
        sessions.revoke(bn_session)  # never reuse a pre-login session (fixation)
        token, rec = sessions.create(principal, auth_method="oidc", issuer=authenticator.config.issuer,
                                     subject=claims.get("sub"))
        resp = JSONResponse(content=SessionView(**rec.public_view(sessions.clock())).model_dump())
        _set_cookie(resp, token)
        return resp

    @r.get("/session", response_model=SessionView)
    def session(bn_session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
        try:
            rec = sessions.validate(bn_session)
        except SessionError as e:
            return _auth_error(e)
        return rec.public_view(sessions.clock())

    @r.post("/logout", response_model=LogoutResponse)
    def logout(bn_session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
        revoked = sessions.revoke(bn_session)
        resp = JSONResponse(content={"revoked": revoked,
                                     "logout_url": authenticator.logout_url() if authenticator else None})
        resp.delete_cookie(SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
        return resp

    return r


def build_default_auth_router() -> APIRouter:
    """App wiring: config from the single loader. Staging/production without an IdP raise IDP_DECISION_PENDING."""
    from brain_nexus.config.environment import bootstrap_environment
    from brain_nexus.core.oidc import InMemoryMembershipStore, build_authenticator

    src = bootstrap_environment()
    # Memberships are server-side and empty until the identity tables (0012_identity) and an admin flow exist.
    auth = build_authenticator(src, memberships=InMemoryMembershipStore())
    return build_auth_router(auth, SessionStore(), env=src.env)


__all__ = ["build_auth_router", "build_default_auth_router", "LoginStartRequest", "LoginStartResponse",
           "CallbackRequest", "SessionView", "AuthStatus", "LogoutResponse"]
