"""/sandbox/v1/telegram and /sandbox/v1/facebook (Mission 48, T07, T51; PROPOSED, beyond RC4; switched off as shipped).

| Method | Path below ``/telegram`` and ``/facebook`` | Who |
|---|---|---|
| GET | ``/connections`` · ``/accounts/{account_id}/health`` | internal: what is connected; what is missing, each with a plain sentence |
| POST | ``/accounts/{account_id}/check`` · ``/accounts/{account_id}/revoke`` | signed-in ``tenant_admin`` / ``publisher``; a platform administrator with ``tenant_id`` |
| POST | ``/telegram/accounts/{account_id}/connect`` | the same: the key of a bot and the channel. The key is never returned |
| POST | ``/facebook/accounts/{account_id}/oauth/start`` · ``/oauth/callback`` · ``/oauth/{session_id}/choose`` · ``/give-up`` | the person who signs in at Facebook |
| POST | ``/facebook/oauth/practice-consent`` | the same person; only with the stand-in |
| POST | ``/jobs/preview`` · ``/jobs/from-approval`` (Idempotency-Key 8-200) | signed-in ``publisher``: exactly what would be sent; a job from an approved piece |
| GET | ``/jobs/{job_id}/package`` | internal: exactly what the reviewers decide about |
| … | ``/jobs/{job_id}/release`` · ``/releases/{release_id}/…`` | ``release_routes``: the application posts after a named GO; there is no way by hand |
| GET · POST | ``/accounts/{account_id}/figures`` | internal · ``publisher`` / ``brand_editor``: what the platform reports |

Jobs are read, checked, settled and cancelled under ``/publishing/jobs``, as for every platform. No answer ever holds a key, a token or a code.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from brain_nexus.core.authz import Principal
from brain_nexus.publishing.platforms import channel_posts
from brain_nexus.publishing.platforms.channel_figures import ChannelFigures
from brain_nexus.sandbox.release_routes import release_routes
from brain_nexus.sandbox.service import SandboxError, SandboxService

_SHA = r"^[0-9a-f]{64}$"
Platform = Literal["telegram", "facebook"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChannelReason(_M):
    code: str
    detail: str


class ChannelConnectionView(_M):
    connection_id: str
    account_id: str
    brand_id: str
    platform: Platform
    external_id: str = Field(description="the id of the channel or Page at the platform; the account is bound to exactly this one")
    title: str | None
    username: str | None
    operator_id: str = Field(description="the bot, or the person at Facebook, through whom the application posts")
    operator_name: str | None
    status: Literal["connected", "needs_reauth", "revoked"]
    granted: list[str]
    token_expires_at: str | None
    data_access_expires_at: str | None
    synthetic: bool
    transport: Literal["mock", "real"]
    live_enabled: Literal[False]
    connected_by: str
    connected_at: str
    last_checked_at: str | None
    last_health_code: str | None
    revoked_by: str | None
    revoked_at: str | None
    version: int
    updated_at: str
    token_stored: bool
    paused_schedules: int | None = None
    at_the_platform: str | None = Field(default=None, description="after taking the access back: what a person still does at the platform")


class ChannelConnectionList(_M):
    items: list[ChannelConnectionView]


class ChannelHealthView(_M):
    account_id: str
    brand_id: str
    platform: Platform
    account_status: str
    connection: ChannelConnectionView | None
    healthy: bool
    readiness: Literal["SANDBOX_PUBLISH_READY", "CONNECTED_PUBLISHING_OFF", "CONNECTED_RELEASE_NEEDED", "HELD", "UNHEALTHY", "NOT_CONNECTED"]
    live_enabled: Literal[False]
    blockers: list[ChannelReason]
    transport: str
    synthetic: bool
    can_connect: bool = Field(description="false: connecting is switched off on this installation")


class TelegramConnectBody(_M):
    bot_token: SecretStr = Field(max_length=200, description="the key of the bot, as BotFather shows it. It is stored encrypted and never returned")
    channel: str = Field(min_length=4, max_length=200, description="@name, the link of the channel, or its id that begins with -100")


class FacebookStartBody(_M):
    redirect_uri: str | None = Field(default=None, max_length=300)
    with_figures: bool = Field(default=False, description="also ask for the permission to read the figures of posts")


class FacebookStartView(_M):
    session_id: str
    account_id: str
    purpose: Literal["connect", "reconnect"]
    state: str
    scopes: list[str]
    redirect_uri: str
    expires_at: str
    authorization_url: str
    transport: str
    synthetic: bool


class FacebookCallbackBody(_M):
    state: str = Field(min_length=16, max_length=200)
    code: str | None = Field(default=None, min_length=1, max_length=2000)
    error: str | None = Field(default=None, min_length=1, max_length=200)


class FacebookPage(_M):
    page_id: str
    name: str | None
    may_post: bool


class FacebookPages(_M):
    session_id: str
    account_id: str
    choose_until: str
    synthetic: bool
    pages: list[FacebookPage]


class FacebookChooseBody(_M):
    page_id: str = Field(pattern=r"^[0-9]{5,20}$")


class FacebookPracticeBody(_M):
    state: str = Field(min_length=16, max_length=200)


class FacebookPracticeView(_M):
    code: str
    state: str
    synthetic: Literal[True]


class ChannelReasonBody(_M):
    reason: str = Field(min_length=3, max_length=500)


class ChannelDecisions(_M):
    """What a person decides about an approved piece. Words, files and facts are read from the records."""

    approval_id: str = Field(min_length=36, max_length=36)
    account_id: str = Field(min_length=1, max_length=64)
    paid_promotion: bool
    privacy_status: Literal["private", "public"] | None = Field(default=None, description="Facebook only; private: not published on the Page. A Telegram post is public at once")
    contains_synthetic_media: bool | None = Field(default=None, description="only for a reel on Facebook")
    not_before: datetime | None = None


class ChannelPlanBody(ChannelDecisions):
    content_sha256: str = Field(pattern=_SHA, description="the fingerprint of the preview the person agreed to")


class ChannelTarget(_M):
    external_id: str
    title: str | None
    username: str | None
    status: str
    synthetic: bool


class ChannelPostFile(_M):
    sha256: str
    mime_type: str
    file_size_bytes: int
    width: int | None
    height: int | None
    duration_seconds: float | None


class _ChannelShown(_M):
    platform: Platform
    format: str
    text: str
    characters: int
    media_type: Literal["none", "image", "album", "video"]
    files: list[ChannelPostFile]
    paid_promotion: bool | None
    visibility: Literal["private", "public"]
    contains_synthetic_media: bool | None
    account_id: str
    channel: ChannelTarget | None
    asset_sha256: str
    content_sha256: str
    planned_at: datetime | None


class ChannelPreview(_ChannelShown):
    approval_id: str
    warnings: list[str]


class ChannelPackage(_ChannelShown):
    job_id: str
    account_name: str | None


class ChannelReading(_M):
    level: Literal["channel", "post"]
    post_url: str | None
    job_id: str | None
    figures: dict[str, Any] = Field(description="null: the platform gave none, and ``not_reported`` says why")
    not_reported: dict[str, str]
    synthetic: bool
    read_at: str


class ChannelFiguresView(_M):
    account_id: str
    platform: Platform
    items: list[ChannelReading]


def reference(s: Any, p: Principal, job_id: str, said: str) -> str:
    """What a person gives after looking at the channel, as the engine keeps it: for Telegram and Facebook also the link of the post."""
    job = s.engine.get(p, job_id)
    ad = s.engine.adapter(job["platform"])
    if not hasattr(ad, "reference") or (c := ad.store.connection(p.scope.tenant_id, job["account_id"])) is None:
        return said
    if (ref := ad.reference(c, said)) is None:
        raise SandboxError(422, "POST_LINK_INVALID", f"this is not the link of a post in the {ad.store.unit} of this account")
    return ref


def channel_routers(svc: SandboxService, S: Callable[[Request], Any], call: Callable[..., Any], acting: Callable[..., Principal], key: Callable[[Request], str],
                    brand_ok: Callable[..., str | None], JobView: type[BaseModel]) -> list[APIRouter]:
    tg, fb = APIRouter(prefix="/sandbox/v1/telegram"), APIRouter(prefix="/sandbox/v1/facebook")
    for r, platform in ((tg, "telegram"), (fb, "facebook")):
        _shared(r, platform, svc, S, call, acting, key, brand_ok, JobView)

    @tg.post("/accounts/{account_id}/connect", status_code=201, response_model=ChannelConnectionView)
    def connect(account_id: str, body: TelegramConnectBody, request: Request, tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = acting(svc.principal(authorization), tenant_id, "telegram.connect", account_id, role="tenant_admin")
        return call(S(request).telegram.connect, p, account_id, bot_token=body.bot_token.get_secret_value(), channel=body.channel)

    @fb.post("/accounts/{account_id}/oauth/start", status_code=201, response_model=FacebookStartView)
    def oauth_start(account_id: str, body: FacebookStartBody, request: Request, tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = acting(svc.principal(authorization), tenant_id, "facebook.connect", account_id, role="tenant_admin")
        return call(S(request).facebook.start, p, account_id, **body.model_dump())

    @fb.post("/oauth/callback", response_model=FacebookPages)
    def oauth_callback(body: FacebookCallbackBody, request: Request, tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = acting(svc.principal(authorization), tenant_id, "facebook.signed_in", role="tenant_admin")
        return call(S(request).facebook.callback, p, **body.model_dump())

    @fb.post("/oauth/practice-consent", response_model=FacebookPracticeView)
    def practice_consent(body: FacebookPracticeBody, request: Request, tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = acting(svc.principal(authorization), tenant_id, "facebook.practice_consent", role="tenant_admin")
        return call(S(request).facebook.stand_in_consent, p, body.state)

    @fb.post("/oauth/{session_id}/choose", response_model=ChannelConnectionView)
    def choose_page(session_id: str, body: FacebookChooseBody, request: Request, tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = acting(svc.principal(authorization), tenant_id, "facebook.connected", role="tenant_admin")
        return call(S(request).facebook.choose, p, session_id, body.page_id)

    @fb.post("/oauth/{session_id}/give-up", status_code=204)
    def give_up(session_id: str, request: Request, tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> None:
        p = acting(svc.principal(authorization), tenant_id, "facebook.not_chosen", role="tenant_admin")
        call(S(request).facebook.give_up, p, session_id)

    return [tg, fb]


def _shared(r: APIRouter, platform: str, svc: SandboxService, S: Callable[[Request], Any], call: Callable[..., Any], acting: Callable[..., Principal],
            key: Callable[[Request], str], brand_ok: Callable[..., str | None], JobView: type[BaseModel]) -> None:
    def store(request: Request) -> Any:
        return getattr(S(request), platform)

    def figures(request: Request) -> ChannelFigures:
        return ChannelFigures(getattr(S(request), f"{platform}_adapter"))

    def decided(b: ChannelDecisions) -> dict[str, Any]:
        return b.model_dump(exclude={"approval_id", "account_id", "not_before", "content_sha256"}, exclude_none=True)

    @r.get("/connections", response_model=ChannelConnectionList)
    def connections(request: Request, brand_id: str | None = None, tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = acting(svc.principal(authorization), tenant_id, f"{platform}.connections")
        return {"items": call(store(request).listed, p, brand_ok(p, brand_id))}

    @r.get("/accounts/{account_id}/health", response_model=ChannelHealthView)
    def health(account_id: str, request: Request, tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = acting(svc.principal(authorization), tenant_id, f"{platform}.health", account_id)
        return call(store(request).health, p, account_id)

    @r.post("/accounts/{account_id}/check", response_model=ChannelHealthView)
    def check(account_id: str, request: Request, tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Ask the platform again: does the key count, is it the same channel, may we post there?"""
        p = acting(svc.principal(authorization), tenant_id, f"{platform}.check", account_id, role="tenant_admin")
        return call(store(request).check, p, account_id)

    @r.post("/accounts/{account_id}/revoke", response_model=ChannelConnectionView)
    def revoke(account_id: str, body: ChannelReasonBody, request: Request, tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = acting(svc.principal(authorization), tenant_id, f"{platform}.revoke", account_id, role="tenant_admin")
        return call(store(request).revoke, p, account_id, body.reason)

    @r.post("/jobs/preview", response_model=ChannelPreview)
    def preview(body: ChannelDecisions, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(channel_posts.preview, S(request).engine, svc.principal(authorization), platform, approval_id=body.approval_id, account_id=body.account_id,
                    decisions=decided(body), not_before=body.not_before)

    @r.post("/jobs/from-approval", status_code=201, response_model=JobView)
    def from_approval(body: ChannelPlanBody, request: Request, authorization: str | None = Header(default=None)) -> JSONResponse:
        created, view = call(channel_posts.plan, S(request).engine, svc.principal(authorization), platform, approval_id=body.approval_id, account_id=body.account_id,
                             idempotency_key=key(request), decisions=decided(body), not_before=body.not_before, seen=body.content_sha256)
        return JSONResponse(status_code=201 if created else 200, content=JobView.model_validate(view).model_dump(mode="json"))

    @r.get("/jobs/{job_id}/package", response_model=ChannelPackage)
    def package(job_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        pack, job = call(S(request).release.package, svc.principal(authorization), job_id)
        if job["platform"] != platform:
            raise SandboxError(409, f"NOT_A_{platform.upper()}_JOB", "this publication job is for another platform")
        return {k: v for k, v in pack.items() if k in ChannelPackage.model_fields}

    @r.get("/accounts/{account_id}/figures", response_model=ChannelFiguresView)
    def read_figures(account_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(figures(request).view, svc.principal(authorization), account_id)

    @r.post("/accounts/{account_id}/figures", response_model=ChannelFiguresView)
    def fetch_figures(account_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(figures(request).fetch, svc.principal(authorization), account_id)

    release_routes(r, svc, S, call)


__all__ = ["channel_routers", "reference"]
