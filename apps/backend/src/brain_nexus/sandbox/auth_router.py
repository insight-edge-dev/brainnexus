"""/auth/v1/*: OIDC login, session and logout endpoints (batch 6, lane E; sandbox, pre-T00).

No identity provider is approved yet. Without OIDC configuration every login endpoint answers 503
``IDP_DECISION_PENDING`` and ``GET /auth/v1/status`` says so; development/test keep the static dev tokens.
The browser only ever holds the opaque session cookie (``__Host-bn_session``: Secure, HttpOnly, SameSite=Lax,
Path=/); state, nonce and the PKCE verifier stay server-side.

Batch 7 lane B: ``install_auth`` wires the router into the app with DB-backed memberships and sessions
(``core.identity_store``), the httpx token exchanger to the configured issuer, and the principal-resolution hook
used by ``SandboxService.principal`` (``session_principal``): the ``__Host-bn_session`` cookie becomes a Principal;
dev bearer tokens keep working only in development/test; staging/production accept the session cookie only.
Cookie-authenticated unsafe requests must carry an allowlisted ``Origin`` (CSRF defence in depth on top of
SameSite=Lax).
"""

from __future__ import annotations

import contextvars
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Cookie, Header, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.authz import AuthError
from brain_nexus.core.contracts import ErrorCode, Scope
from brain_nexus.core.foreign_ids import MAX_BODY
from brain_nexus.core.oidc import IDP_DECISION_PENDING, OidcAuthenticator, OidcError
from brain_nexus.core.rate_limit import note_authenticated, note_issued_credential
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


class SessionUser(_Strict):  # batch 7 lane B
    user_id: str
    issuer: str | None


class SessionMembership(_Strict):  # batch 7 lane B
    tenant_id: str
    brand_id: str | None
    property_id: str | None
    roles: list[str]
    kind: str  # "internal" | "client"
    current: bool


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
    # batch 7 lane B (defaults keep older producers valid)
    mfa: bool = False
    acr: str | None = None
    amr: list[str] = Field(default_factory=list)
    user: SessionUser | None = None
    memberships: list[SessionMembership] = Field(default_factory=list)
    mfa_required_roles: list[str] = Field(default_factory=list)  # privileged roles withheld for lack of MFA


class AuthStatus(_Strict):
    oidc: str  # "CONFIGURED" | "PENDING"
    reason: str | None
    login_available: bool
    rp_logout_available: bool
    session_cookie: str
    dev_tokens_allowed: bool


class ReadinessCheck(_Strict):  # batch 8 lane D
    check_id: str
    status: str  # PASS | FAIL | PENDING
    reason: str


class IdpReadiness(_Strict):  # batch 8 lane D
    """Mission 45: only the people of the platform read more than whether it is ready."""
    status: str  # READY | NOT_READY | PENDING (the last one only for the people of the platform)
    env: str | None = None
    checks: list[ReadinessCheck] | None = None
    missing: list[str] | None = None


class LogoutResponse(_Strict):
    revoked: bool
    logout_url: str | None
    revoked_sessions: int = 0  # batch 7 lane B: > 1 with ?everywhere=true


def _error(status: int, code: str, reason: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error_code": code, "reason": reason, "message": message})


def _auth_error(e: AuthError) -> JSONResponse:
    reason = getattr(e, "reason", e.code.value)
    return _error(_STATUS.get(e.code, 401), e.code.value, reason, e.message)


def _pending() -> JSONResponse:
    return _error(503, "UNAVAILABLE", IDP_DECISION_PENDING,
                  "no identity provider is configured (owner decision pending)")


def build_auth_router(authenticator: OidcAuthenticator | None, sessions: Any, *,
                      env: str, memberships: Any = None, origins: frozenset[str] | None = None,
                      on_denied: Any = None, readiness: Any = None, sees_checks: Any = None) -> APIRouter:
    r = APIRouter(prefix="/auth/v1")
    dev_ok = env in ("development", "test")
    allowed_origins = origins if origins is not None else _default_origins(authenticator)

    def _view(rec: Any) -> dict[str, Any]:
        v = rec.public_view(sessions.clock())
        mv = getattr(sessions, "memberships_view", None)
        v["memberships"] = mv(rec) if mv else []
        if authenticator is not None and not rec.mfa:
            current = [m for m in v["memberships"] if m["current"]]
            held = set(current[0]["roles"]) if current else set()
            v["mfa_required_roles"] = sorted(held & authenticator.config.mfa.privileged_roles - set(v["roles"]))
        return v

    def _origin_ok(request: Request) -> bool:
        return request.headers.get("origin") in allowed_origins

    def _set_cookie(resp: Response, token: str) -> None:
        resp.set_cookie(SESSION_COOKIE, token, max_age=sessions.absolute_timeout_s, path="/", secure=True,
                        httponly=True, samesite="lax")
        note_issued_credential(token)  # Mission 40 recovery: a server-issued session is verified from its first use

    @r.get("/status", response_model=AuthStatus)
    def status() -> dict[str, Any]:
        a = authenticator
        return {"oidc": "CONFIGURED" if a else "PENDING", "reason": None if a else IDP_DECISION_PENDING,
                "login_available": a is not None,
                "rp_logout_available": bool(a and a.config.end_session_endpoint),
                "session_cookie": SESSION_COOKIE, "dev_tokens_allowed": dev_ok}

    @r.get("/readiness", response_model=IdpReadiness, response_model_exclude_none=True)
    def idp_readiness_view(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Batch 8 lane D: static IdP configuration checks (check ids and fixed reasons only, never values). Whoever does not
        work for the platform reads READY or NOT_READY and nothing else (Mission 45)."""
        if readiness is None:
            from brain_nexus.config.environment import bootstrap_environment
            from brain_nexus.core.identity_readiness import idp_readiness

            found = idp_readiness(bootstrap_environment())
        else:
            found = readiness()
        if sees_checks is not None and sees_checks(authorization):
            return found
        return {"status": "READY" if found["status"] == "READY" else "NOT_READY"}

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
            res, claims = authenticator.complete_login_detail(state=body.state, code=body.code,
                                                              redirect_uri=body.redirect_uri)
        except AuthError as e:
            if on_denied is not None:  # batch 8 lane D: denied-login audit (reason + subject hash only)
                on_denied(e)
            brands = getattr(e, "own_brands", None)
            if brands:  # Mission 45: which of their own brands; no session exists yet
                names = memberships.brand_names(e.login_scope.tenant_id, brands) if hasattr(memberships, "brand_names") else {}
                return JSONResponse(status_code=403, content={
                    "error_code": e.code.value, "reason": "BRAND_REQUIRED",
                    "message": "choose one of your brands of this client to sign in",
                    "brands": [{"brand_id": b, "name": names.get(b) or b} for b in brands]})
            return _auth_error(e)
        sessions.revoke(bn_session)  # never reuse a pre-login session (fixation)
        m = res.membership
        token, rec = sessions.create(res.principal, auth_method="oidc", issuer=authenticator.config.issuer,
                                     subject=claims.get("sub"), acr=res.acr, amr=res.amr, mfa=res.mfa,
                                     user_id=m.user_id, membership_id=m.membership_id)
        if memberships is not None and hasattr(memberships, "record_login"):
            memberships.record_login(issuer=m.issuer, subject=m.subject, tenant_id=m.tenant_id)
        resp = JSONResponse(content=SessionView(**_view(rec)).model_dump())
        _set_cookie(resp, token)
        return resp

    @r.get("/session", response_model=SessionView)
    def session(bn_session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
        try:
            rec = sessions.validate(bn_session)
        except SessionError as e:
            return _auth_error(e)
        note_authenticated()  # Mission 40 recovery: verified session (own rate-limit bucket)
        return _view(rec)

    @r.post("/session/rotate", response_model=SessionView)
    def rotate(request: Request, bn_session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
        """Batch 7 lane B: new opaque token for the same session (same deadline); the old cookie stops working."""
        if bn_session and not _origin_ok(request):
            return _error(403, "FORBIDDEN", "CSRF_ORIGIN_DENIED", "request origin is not allowed")
        try:
            token, rec = sessions.rotate(bn_session or "")
        except SessionError as e:
            return _auth_error(e)
        resp = JSONResponse(content=SessionView(**_view(rec)).model_dump())
        _set_cookie(resp, token)
        return resp

    @r.post("/logout", response_model=LogoutResponse)
    def logout(request: Request, everywhere: bool = False,
               bn_session: str | None = Cookie(default=None, alias=SESSION_COOKIE)):
        # No Origin check here: SameSite=Lax already withholds the cookie cross-site; a forced logout is harmless.
        count = 0
        if everywhere and bn_session:  # batch 7 lane B: revoke every session of this actor in this tenant
            try:
                rec = sessions.validate(bn_session, touch=False)
                count = sessions.revoke_actor(rec.principal.actor_id, tenant_id=rec.principal.scope.tenant_id,
                                              by=rec.principal.actor_id)
            except SessionError:
                count = 0
            revoked = count > 0
        else:
            revoked = sessions.revoke(bn_session)
            count = int(revoked)
        resp = JSONResponse(content={"revoked": revoked, "revoked_sessions": count,
                                     "logout_url": authenticator.logout_url() if authenticator else None})
        resp.delete_cookie(SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
        return resp

    return r


def _default_origins(authenticator: OidcAuthenticator | None) -> frozenset[str]:
    if authenticator is None:
        return frozenset()
    out = set()
    for u in authenticator.config.redirect_allowlist:
        p = urlsplit(u)
        out.add(f"{p.scheme}://{p.netloc}")
    return frozenset(out)


def build_default_auth_router() -> APIRouter:
    """App wiring: config from the single loader. Staging/production without an IdP raise IDP_DECISION_PENDING."""
    from brain_nexus.config.environment import bootstrap_environment
    from brain_nexus.core.oidc import InMemoryMembershipStore, build_authenticator

    src = bootstrap_environment()
    # Memberships are server-side and empty until the identity tables (0012_identity) and an admin flow exist.
    auth = build_authenticator(src, memberships=InMemoryMembershipStore())
    return build_auth_router(auth, SessionStore(), env=src.env)


# ---- Batch 7 lane B: app wiring + principal-resolution hook ---------------------------------------------------
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
from brain_nexus.core.access_scope import ASKED, asked_of  # noqa: E402  Mission 45
from brain_nexus.core.oidc import DEFAULT_PRIVILEGED_ROLES as _DEFAULT_PRIVILEGED  # noqa: E402  batch 8 lane D


@dataclass(frozen=True)
class _RequestAuth:
    cookie: str | None = field(repr=False)
    method: str
    origin: str | None
    activity: bool = True  # False: a program of the page looks, not the person; the sign-in may still end meanwhile


_REQUEST_AUTH: contextvars.ContextVar[_RequestAuth | None] = contextvars.ContextVar("bn_request_auth", default=None)


@contextmanager
def not_as_activity() -> Iterator[None]:
    """Mission 45: checks the sign-in in full without extending it (an open live stream)."""
    now = _REQUEST_AUTH.get()
    tok = _REQUEST_AUTH.set(replace(now, activity=False) if now else None)
    try:
        yield
    finally:
        _REQUEST_AUTH.reset(tok)


@dataclass
class AuthRuntime:
    env: str
    sessions: Any
    authenticator: OidcAuthenticator | None
    memberships: Any
    origins: frozenset[str]
    admin: Any = None  # batch 8 lane D: core.identity_admin.IdentityAdmin
    accounts: Any = None  # Mission 47: core.sign_in_accounts.SignInAccounts, None where accounts are made elsewhere


class RefuseBearerAuthenticator:
    """Staging/production stand-in for the dev-token authenticator: every bearer token is refused."""

    def authenticate(self, authorization: str | None):
        raise AuthError(ErrorCode.UNAUTHENTICATED, "bearer tokens are not accepted in this environment; sign in")


def _origins_from_env(src: Any, authenticator: OidcAuthenticator | None) -> frozenset[str]:
    raw = src.get("BN_AUTH_ALLOWED_ORIGINS")
    if not raw:
        return _default_origins(authenticator)
    try:
        val = json.loads(raw)
    except ValueError:
        val = None
    if not isinstance(val, list) or not all(isinstance(x, str) and x for x in val):
        from brain_nexus.config.environment import ConfigError

        raise ConfigError("BN_AUTH_ALLOWED_ORIGINS must be a JSON list of origins")
    return frozenset(val)


def _small_json(headers: Any) -> bool:
    size = headers.get("content-length", "")
    return "json" in headers.get("content-type", "") and size.isdigit() and int(size) <= MAX_BODY


def _parsed(body: bytes) -> Any:
    try:
        return json.loads(body) if body else None
    except ValueError:
        return None


def install_auth(app: Any, sandbox: Any, *, src: Any = None, transport: Any = None,
                 signs_in: bool = True) -> AuthRuntime:
    """Mount /auth/v1, register the cookie middleware and attach the runtime to the sandbox service.

    Sessions and memberships are DB-backed (migration 0013). Staging/production without an IdP raise
    ``IDP_DECISION_PENDING`` at startup (unchanged). ``signs_in=False``: see ``core.oidc.build_authenticator``."""
    from brain_nexus.config.environment import bootstrap_environment, canonical_env
    from brain_nexus.core.identity_store import DbMembershipStore, DbSessionStore
    from brain_nexus.core.oidc import build_authenticator

    src = src or bootstrap_environment(refresh=True)
    env = canonical_env(src.env)
    memberships = DbMembershipStore(sandbox.db)
    try:
        idle = int(src.get("BN_AUTH_SESSION_IDLE_S", "900"))
        absolute = int(src.get("BN_AUTH_SESSION_ABSOLUTE_S", "28800"))
    except ValueError:
        from brain_nexus.config.environment import ConfigError

        raise ConfigError("BN_AUTH_SESSION_IDLE_S / BN_AUTH_SESSION_ABSOLUTE_S must be integers") from None
    sessions = DbSessionStore(sandbox.db, sandbox.settings, idle_timeout_s=idle, absolute_timeout_s=absolute)
    auth = build_authenticator(src, memberships=memberships, transport=transport, signs_in=signs_in)
    rt = AuthRuntime(env=env, sessions=sessions, authenticator=auth, memberships=memberships,
                     origins=_origins_from_env(src, auth))
    sandbox.auth_runtime = rt
    # ---- Batch 8 lane D: denied-login audit, IdP readiness, tenant identity administration ----
    from brain_nexus.core.identity_admin import AdminPolicy, IdentityAdmin, record_login_denied
    from brain_nexus.core.identity_readiness import idp_readiness
    from brain_nexus.sandbox.auth_admin_router import build_auth_admin_router

    def _on_denied(e: AuthError) -> None:
        sc = getattr(e, "login_scope", None)
        reason = "MFA_REQUIRED" if getattr(e, "mfa_withheld", False) else getattr(e, "reason", e.code.value)
        record_login_denied(sandbox.db, sandbox.settings, reason=reason,
                            tenant_id=sc.tenant_id if sc else None, brand_id=sc.brand_id if sc else None,
                            property_id=sc.property_id if sc else None,
                            issuer=auth.config.issuer if auth else None, subject=getattr(e, "login_subject", None))

    def _sees_checks(authorization: str | None) -> bool:
        from brain_nexus.sandbox.service import SandboxError, platform_only

        ctx = _REQUEST_AUTH.get()
        if not authorization and not (ctx and ctx.cookie):
            return False
        try:
            platform_only(sandbox.principal(authorization, client_ok=True), also="team")
        except SandboxError:
            return False
        return True

    app.include_router(build_auth_router(auth, sessions, env=env, memberships=memberships, origins=rt.origins,
                                         on_denied=_on_denied, readiness=lambda: idp_readiness(src), sees_checks=_sees_checks))
    from brain_nexus.core.sign_in_accounts import AccountsConfig, SignInAccounts

    if (people := AccountsConfig.from_sources(src, auth)) is not None:
        rt.accounts = SignInAccounts(sandbox.db, sandbox.settings, people)
    rt.admin = IdentityAdmin(sandbox.db, sandbox.settings, sessions, AdminPolicy.from_sources(src, auth))
    app.include_router(build_auth_admin_router(sandbox, rt, rt.admin))
    # ---- end Batch 8 lane D ----

    from starlette.concurrency import run_in_threadpool

    from brain_nexus.core import access_refusals as AX
    from brain_nexus.core.rate_limit import internal_call

    refusals = AX.Refusals(sandbox.db, sandbox.settings)

    @app.middleware("http")
    async def _bn_session_cookie(request: Request, call_next):
        tok = _REQUEST_AUTH.set(_RequestAuth(cookie=request.cookies.get(SESSION_COOKIE),
                                             method=request.method.upper(), origin=request.headers.get("origin")))
        # Mission 45: the brand this request names; ``SandboxService.principal`` compares it with the person's access
        asked = ASKED.set(asked_of(request.method, request.url.path, request.query_params, request.headers))
        asker = AX.Asker()
        who = AX.ASKER.set(asker)
        body = b""
        try:
            if request.method in ("POST", "PUT", "PATCH", "DELETE") and _small_json(request.headers):
                body = await request.body()  # read once, kept for the route
            response = await call_next(request)
            code = getattr(request.state, "refusal", None)
            if response.status_code == 403 and code and asker.person is not None and not internal_call(request.scope):
                route = getattr(request.scope.get("route"), "path", None) or "unmatched"  # the pattern: no ids, no content
                await run_in_threadpool(refusals.record, asker.person, code, f"{request.method} {route}",
                                        AX.named_client(request.url.path, request.query_params, _parsed(body)))
                if (why := getattr(request.state, "not_theirs", None)):
                    await run_in_threadpool(refusals.not_theirs, asker.person, f"{request.method} {route}", why)
            elif response.status_code == 404 and asker.person is not None and not internal_call(request.scope) and (
                    route := getattr(request.scope.get("route"), "path", None)):
                sent = _parsed(body)
                refusals.not_found(asker.person, f"{request.method} {route}", AX.named_client(request.url.path, request.query_params, sent),
                                   dict(request.path_params), dict(request.query_params), sent)
            return response
        finally:
            AX.ASKER.reset(who)
            ASKED.reset(asked)
            _REQUEST_AUTH.reset(tok)

    return rt


def session_principal(svc: Any, authorization: str | None):
    """Principal-resolution hook for ``SandboxService.principal``. Returns a Principal from the session cookie,
    ``None`` to fall through to the dev-token path (development/test with a bearer token, or no cookie), or raises.

    * staging/production: a bearer token is refused outright; only a valid session cookie authenticates.
    * development/test: an ``Authorization`` header keeps the existing dev-token behaviour (tests unchanged).
    * cookie + unsafe method: the request ``Origin`` must be allowlisted (``CSRF_ORIGIN_DENIED``)."""
    from brain_nexus.config.environment import DEPLOYED, canonical_env
    from brain_nexus.sandbox.service import SandboxError

    deployed = canonical_env(svc.settings.env) in DEPLOYED
    rt: AuthRuntime | None = getattr(svc, "auth_runtime", None)
    ctx = _REQUEST_AUTH.get()
    if authorization:
        if deployed:
            raise SandboxError(401, "UNAUTHENTICATED", "bearer tokens are not accepted in this environment; sign in")
        return None
    if ctx is None or not ctx.cookie or rt is None:
        if deployed:
            raise SandboxError(401, "UNAUTHENTICATED", "no session: sign in")
        return None
    try:
        rec = rt.sessions.validate(ctx.cookie, touch=ctx.activity)
    except SessionError as e:
        raise SandboxError(401, "UNAUTHENTICATED", e.message, details={"reason": e.reason}) from None
    if ctx.method not in SAFE_METHODS and ctx.origin not in rt.origins:
        raise SandboxError(403, "CSRF_ORIGIN_DENIED", "cookie-authenticated request from a non-allowlisted origin")
    # Batch 8 lane D: privileged roles need MFA on every request, not only at login (defence in depth: a session
    # without MFA never carries them, whatever was stored).
    privileged = rt.authenticator.config.mfa.privileged_roles if rt.authenticator else _DEFAULT_PRIVILEGED
    sid = rec.session_id if isinstance(rec.session_id, str) and len(rec.session_id) <= 64 else None
    if not rec.mfa and rec.principal.roles & privileged:
        return replace(rec.principal, roles=rec.principal.roles - privileged, session_id=sid)
    return replace(rec.principal, session_id=sid)  # Mission 39 lane J: sign-offs record the session handle


__all__ = ["build_auth_router", "build_default_auth_router", "LoginStartRequest", "LoginStartResponse",
           "CallbackRequest", "SessionView", "AuthStatus", "LogoutResponse",
           # batch 7 lane B
           "SessionUser", "SessionMembership", "AuthRuntime", "RefuseBearerAuthenticator", "install_auth",
           "session_principal", "SAFE_METHODS",
           # batch 8 lane D
           "ReadinessCheck", "IdpReadiness"]
