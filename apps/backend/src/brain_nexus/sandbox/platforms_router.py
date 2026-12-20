"""/sandbox/v1/platforms: platform connector engineering surface (Final mission fm-5-connectors; sandbox, pre-T00).

| Method | Path | Who |
|---|---|---|
| GET | ``/connectors`` · ``/format-limits`` · ``/readiness`` · ``/health`` · ``/channels`` | any internal principal |
| POST | ``/validate/{platform}`` · ``/quota-check`` | any internal principal (pure, offline) |
| PUT | ``/channels/{channel_id}/config`` (``expected_version``) | human ``publisher`` |
| GET | ``/channels/{channel_id}/config-events`` | any internal principal |
| POST | ``/channels/{channel_id}/oauth/start`` · ``/oauth/callback`` | human ``publisher`` (exchange disabled) |
| POST | ``/work-orders`` (Idempotency-Key) | ``publisher`` / ``brand_editor`` |
| GET | ``/work-orders`` · ``/work-orders/{id}`` | any internal principal |
| POST | ``/work-orders/{id}/dispatch`` | human ``publisher``; always refused (live OFF) |
| POST | ``/work-orders/{id}/receipts`` · ``/requeue`` | human ``publisher``; synthetic receipts only |
| POST | ``/work-orders/{id}/cancel`` | ``publisher`` / ``brand_editor`` |
| POST/GET | ``/imports`` | ``publisher`` / ``brand_editor`` (synthetic only) / any internal |
| GET | ``/native/{platform}/analytics`` · ``/native/{platform}/feedback`` | any internal principal |

Client principals are refused everywhere. Instagram, Facebook, X, Telegram and Google SEO are refused with
``PLATFORM_DISABLED`` and the website with ``WEBSITE_SCOPE_PENDING`` at every platform- or channel-addressed endpoint.
Nothing here sends, publishes or calls a platform.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.analytics.platform_imports import RecordedImportAnalytics
from brain_nexus.core.authz import Principal
from brain_nexus.publishing.platforms import formats
from brain_nexus.publishing.platforms.descriptors import DESCRIPTORS, PlatformDenied, require_enabled
from brain_nexus.publishing.platforms.limits import QUOTA_URL, youtube_quota_check
from brain_nexus.publishing.platforms.store import PlatformError, PlatformStore
from brain_nexus.sandbox.service import SandboxError, SandboxService


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- views ----------------------------------------------------------------------------------------------------
class SourceView(_M):
    url: str
    accessed: str
    note: str


class ConnectorView(_M):
    platform: str
    label: str
    state: Literal["ENABLED_PLANNING", "DISABLED_BY_SCOPE", "EXCLUDED", "PENDING_SCOPE"]
    planning_channel_count: int
    publishing_method: Literal["MANUAL_ADMIN", "API_PREPARED_DISABLED", "NONE"]
    fallback_method: Literal["MANUAL_ADMIN", "API_PREPARED_DISABLED", "NONE"]
    oauth_supported: bool
    analytics_source: Literal["DISABLED", "NONE"]
    feedback_source: Literal["DISABLED", "NONE"]
    live_enabled: Literal[False]
    reason: str
    sources: list[SourceView]


class ConnectorList(_M):
    items: list[ConnectorView]
    live_publishing_enabled: Literal[False] = False


class LimitView(_M):
    platform: str
    field: str
    value: int | None
    unit: str
    source_url: str
    accessed: str
    status: Literal["VERIFIED", "PENDING"]
    note: str


class LimitList(_M):
    items: list[LimitView]


class IssueView(_M):
    code: str
    field: str
    severity: Literal["error", "warning"]
    message: str
    source_url: str | None = None


class FormatResultView(_M):
    platform: str
    verdict: Literal["VALID", "VALID_WITH_PENDING_LIMITS", "INVALID"]
    issues: list[IssueView]


class CredentialRefView(_M):
    kind: str
    ref: str


class ChannelConfigView(_M):
    channel_id: str
    platform: Literal["whatsapp", "youtube"]
    label: str
    configured: bool
    property_id: str | None
    display_name: str
    timezone: str
    credential_refs: list[CredentialRefView]
    oauth_scopes: list[str]
    oauth_redirect_uri: str | None
    publishing_method: Literal["MANUAL_ADMIN", "API_PREPARED_DISABLED"]
    manual_daily_capacity: int | None
    live_enabled: Literal[False]
    version: int
    updated_by: str | None
    updated_at: str | None
    synthetic: bool


class ChannelConfigList(_M):
    items: list[ChannelConfigView]


class ChannelConfigUpdate(_M):
    brand_id: str | None = Field(default=None, min_length=1, max_length=120)
    expected_version: int = Field(ge=0)
    display_name: str = Field(min_length=1, max_length=120)
    timezone: str = Field(min_length=1, max_length=64)
    property_id: str | None = Field(default=None, min_length=1, max_length=120)
    credential_refs: list[CredentialRefView] = Field(default_factory=list, max_length=6)
    oauth_scopes: list[str] = Field(default_factory=list, max_length=8)
    oauth_redirect_uri: str | None = Field(default=None, max_length=300)
    manual_daily_capacity: int | None = Field(default=None, ge=1, le=200)


class ConfigEventView(_M):
    channel_id: str
    version: int
    actor_id: str
    change: dict[str, Any]
    created_at: str


class ConfigEventList(_M):
    items: list[ConfigEventView]


class OAuthStartBody(_M):
    brand_id: str | None = Field(default=None, min_length=1, max_length=120)


class OAuthStartView(_M):
    state_id: str
    channel_id: str
    state: str
    code_challenge: str
    code_challenge_method: Literal["S256"]
    scopes: list[str]
    redirect_uri: str
    expires_at: str
    authorization_url_template: str
    client_id_ref: str
    client_id_resolved: Literal[False]
    exchange_enabled: Literal[False]
    token_stored: Literal[False]


class OAuthCallbackBody(_M):
    brand_id: str | None = Field(default=None, min_length=1, max_length=120)
    state: str = Field(min_length=16, max_length=200)
    code: str | None = Field(default=None, min_length=1, max_length=2000)
    error: str | None = Field(default=None, min_length=1, max_length=200)


class OAuthStatusView(_M):
    connected: Literal[False]
    token_stored: Literal[False]
    exchange_enabled: Literal[False]
    last_attempt_outcome: str | None


class CredentialStatusView(_M):
    kind: str
    ref: str
    status: Literal["NOT_CONFIGURED", "UNRESOLVED", "RESOLVABLE"]


class StateCount(_M):
    state: str
    count: int


class BlockerView(_M):
    code: str
    dependency: str


class ChannelHealthView(_M):
    channel_id: str
    platform: Literal["whatsapp", "youtube"]
    label: str
    configured: bool
    adapter: Literal["DISABLED"]
    publishing_method: Literal["MANUAL_ADMIN", "API_PREPARED_DISABLED"]
    credentials: list[CredentialStatusView]
    oauth: OAuthStatusView | None
    kill_switch_engaged: bool
    work_orders: list[StateCount]
    analytics_source: Literal["DISABLED"]
    feedback_source: Literal["DISABLED"]
    live_enabled: Literal[False]
    readiness: Literal["PREPARATION_READY", "NOT_CONFIGURED"]
    blockers: list[BlockerView]


class ChannelHealthList(_M):
    items: list[ChannelHealthView]


class PlatformReadinessView(_M):
    platform: str
    state: str
    planning_channel_count: int
    configured_count: int
    live_enabled: Literal[False]
    publish_path: str
    blockers: list[BlockerView]


class ReadinessView(_M):
    brand_id: str
    items: list[PlatformReadinessView]
    live_publishing_enabled: Literal[False] = False
    production: Literal["HOLD"] = "HOLD"


class ValidateBody(_M):
    content: dict[str, Any] = Field(max_length=20)


class QuotaOp(_M):
    method: str = Field(min_length=1, max_length=40)
    at: datetime


class QuotaBody(_M):
    operations: list[QuotaOp] = Field(min_length=1, max_length=1000)


class QuotaDay(_M):
    day: str
    units: int
    uploads: int
    fits: bool


class QuotaView(_M):
    ok: bool
    code: str
    days: list[QuotaDay]
    quota_source: Literal["DOCUMENTED_DEFAULT"]
    source_url: str


class WorkOrderCreate(_M):
    brand_id: str | None = Field(default=None, min_length=1, max_length=120)
    channel_id: str = Field(min_length=1, max_length=120)
    asset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    intent_id: str | None = Field(default=None, max_length=64)
    content: dict[str, Any] = Field(max_length=20)


class ReceiptView(_M):
    receipt_id: str
    kind: Literal["PUBLISHED", "FAILED"]
    placement_url: str | None
    asset_sha256: str
    observed_at: str
    failure_code: str | None
    verdict: Literal["MATCHED", "MISMATCH", "FAILURE_RECORDED"]
    recorded_by: str
    recorded_human: bool
    note: str | None
    synthetic: Literal[True]
    created_at: str


class RetryDecisionView(_M):
    action: Literal["RETRY", "RECONCILE", "STOP"]
    delay_seconds: float | None
    reason: str


class WorkOrderView(_M):
    work_order_id: str
    channel_id: str
    platform: Literal["whatsapp", "youtube"]
    idempotency_key: str
    request_sha256: str
    asset_sha256: str
    intent_id: str | None
    method: Literal["manual_admin_work_order", "videos.insert"]
    prepared_request: dict[str, Any]
    format_verdict: Literal["VALID", "VALID_WITH_PENDING_LIMITS"]
    state: Literal["PREPARED_HELD", "RECEIPT_RECORDED", "FAILED_RETRYABLE", "FAILED_TERMINAL", "RECONCILE_REQUIRED",
                   "CANCELLED"]
    attempts: int
    max_attempts: int
    last_failure: str | None
    sent: Literal[False]
    created_by: str
    synthetic: bool
    created_at: str
    updated_at: str
    receipts: list[ReceiptView]
    retry_decision: RetryDecisionView | None = None
    published: Literal[False] = False


class WorkOrderList(_M):
    items: list[WorkOrderView]


class ReceiptCreate(_M):
    brand_id: str | None = Field(default=None, min_length=1, max_length=120)
    kind: Literal["PUBLISHED", "FAILED"]
    placement_url: str | None = Field(default=None, max_length=300)
    asset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    observed_at: datetime
    failure_code: Literal["RATE_LIMITED", "TEMPORARY_UNAVAILABLE", "TIMEOUT", "QUOTA_EXCEEDED", "PERMISSION_DENIED",
                          "CREDENTIAL_MISSING", "FORMAT_REJECTED", "CHANNEL_NOT_FOUND", "POLICY_REJECTED",
                          "UNKNOWN_OUTCOME"] | None = None
    note: str | None = Field(default=None, max_length=1000)
    synthetic: bool


class RequeueBody(_M):
    brand_id: str | None = Field(default=None, min_length=1, max_length=120)
    reconciled_not_published: bool = False
    reason: str = Field(min_length=3, max_length=1000)


class CancelBody(_M):
    brand_id: str | None = Field(default=None, min_length=1, max_length=120)
    reason: str = Field(min_length=3, max_length=1000)


class ImportCreate(_M):
    brand_id: str | None = Field(default=None, min_length=1, max_length=120)
    channel_id: str = Field(min_length=1, max_length=120)
    kind: Literal["analytics", "feedback"]
    period_start: date
    period_end: date
    rows: list[dict[str, Any]] = Field(min_length=1, max_length=500)
    synthetic: bool


class ImportView(_M):
    import_id: str
    channel_id: str
    platform: Literal["whatsapp", "youtube"]
    kind: Literal["analytics", "feedback"]
    period_start: str
    period_end: str
    rows: list[dict[str, Any]]
    row_count: int
    removed_pii: int
    content_sha256: str
    recorded_by: str
    synthetic: Literal[True]
    created_at: str


class ImportList(_M):
    items: list[ImportView]


class MetricView(_M):
    metric: str
    value: float | None
    segment: str | None
    definition: str
    synthetic: bool


class NativeAnalyticsView(_M):
    platform: Literal["whatsapp", "youtube"]
    coverage: Literal["NONE", "SYNTHETIC", "AUTHORIZED"]
    reason: str
    metrics: list[MetricView]
    synthetic: bool


class FeedbackItemView(_M):
    kind: Literal["question", "feedback", "poll_response", "community_note"]
    text: str
    count: int
    synthetic: bool


class NativeFeedbackView(_M):
    platform: Literal["whatsapp", "youtube"]
    coverage: Literal["NONE", "SYNTHETIC", "AUTHORIZED"]
    reason: str
    items: list[FeedbackItemView]
    synthetic: bool


def _cfg_view(c: dict[str, Any]) -> dict[str, Any]:
    return {**c, "credential_refs": [{"kind": k, "ref": v} for k, v in sorted((c.get("credential_refs") or {}).items())]}


def build_platforms_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/platforms")
    store = PlatformStore(svc.db, svc.settings)

    def brand_of(p: Principal, brand_id: str | None) -> str:
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, "VALIDATION_FAILED", "brand_id is required for a multi-brand principal")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": b, "t": p.scope.tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return b

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except PlatformError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        except PlatformDenied as e:
            raise SandboxError(403, e.code, e.message) from None

    def enabled(platform: str) -> None:
        call(require_enabled, platform)

    # ---- catalog ----------------------------------------------------------------------------------------------
    @r.get("/connectors", response_model=ConnectorList)
    def connectors(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        return {"items": [d.model_dump() for d in DESCRIPTORS.values()], "live_publishing_enabled": False}

    @r.get("/format-limits", response_model=LimitList)
    def format_limits(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        return {"items": [x.model_dump() for x in formats.LIMITS]}

    @r.post("/validate/{platform}", response_model=FormatResultView)
    def validate(platform: str, body: ValidateBody, authorization: str | None = Header(default=None)):
        svc.principal(authorization)
        enabled(platform)
        return call(store.validate_content, platform, body.content).model_dump()

    @r.post("/quota-check", response_model=QuotaView)
    def quota_check(body: QuotaBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        res = youtube_quota_check([(o.method, o.at) for o in body.operations])
        if res["code"] == "UNKNOWN_METHOD":
            raise SandboxError(422, "UNKNOWN_METHOD", "unknown YouTube Data API method in the plan")
        return res | {"source_url": QUOTA_URL}

    # ---- channels -----------------------------------------------------------------------------------------
    @r.get("/channels", response_model=ChannelConfigList)
    def channels(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        return {"items": [_cfg_view(c) for c in store.configs(p.scope.tenant_id, b)]}

    @r.put("/channels/{channel_id}/config", response_model=ChannelConfigView)
    def set_config(channel_id: str, body: ChannelConfigUpdate, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        b = brand_of(p, body.brand_id)
        refs = {}
        for x in body.credential_refs:
            if x.kind in refs:
                raise SandboxError(422, "VALIDATION_FAILED", "duplicate credential kind")
            refs[x.kind] = x.ref
        data = body.model_dump() | {"credential_refs": refs}
        return _cfg_view(call(store.set_config, p, b, channel_id, data))

    @r.get("/channels/{channel_id}/config-events", response_model=ConfigEventList)
    def config_events(channel_id: str, brand_id: str | None = None,
                      authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        return {"items": call(store.config_events, p.scope.tenant_id, b, channel_id)}

    @r.post("/channels/{channel_id}/oauth/start", status_code=201, response_model=OAuthStartView)
    def oauth_start(channel_id: str, body: OAuthStartBody, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        return call(store.oauth_start, p, brand_of(p, body.brand_id), channel_id)

    @r.post("/channels/{channel_id}/oauth/callback", response_model=OAuthStatusView)
    def oauth_callback(channel_id: str, body: OAuthCallbackBody, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        return call(store.oauth_callback, p, brand_of(p, body.brand_id), channel_id, state=body.state,
                    code=body.code, error=body.error)

    # ---- health / readiness ------------------------------------------------------------------------------
    @r.get("/health", response_model=ChannelHealthList)
    def health(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return {"items": store.health(p.scope.tenant_id, brand_of(p, brand_id))}

    @r.get("/readiness", response_model=ReadinessView)
    def readiness(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        cfgs = store.configs(p.scope.tenant_id, b)
        items = []
        for d in DESCRIPTORS.values():
            n = sum(1 for c in cfgs if c["platform"] == d.platform and c["configured"])
            if d.state == "ENABLED_PLANNING":
                path = ("manual admin work order + synthetic receipt (no official Channels API)"
                        if d.platform == "whatsapp" else "prepared videos.insert request (never sent) + manual "
                        "fallback")
                bl = [{"code": "LIVE_PUBLISHING_OFF", "dependency": "T19 -> T47 -> T50 named human GO -> T51"},
                      {"code": "NATIVE_ACCOUNT_ENTITLEMENT_PENDING",
                       "dependency": "private exact-scope account entitlement (CLIENT_SCOPE_CONFIRMATION)"}]
                if d.platform == "youtube":
                    bl.append({"code": "OAUTH_CLIENT_PENDING", "dependency": "Google OAuth client + channel consent"})
                else:
                    bl.append({"code": "CHANNEL_ADMIN_ACCESS_PENDING", "dependency": "private channel admin access"})
            else:
                path = "none (denied)"
                bl = [{"code": "PLATFORM_DISABLED" if d.state != "PENDING_SCOPE" else "WEBSITE_SCOPE_PENDING",
                       "dependency": d.reason}]
            items.append({"platform": d.platform, "state": d.state, "planning_channel_count": d.planning_channel_count,
                          "configured_count": n, "live_enabled": False, "publish_path": path, "blockers": bl})
        return {"brand_id": b, "items": items, "live_publishing_enabled": False, "production": "HOLD"}

    # ---- work orders ------------------------------------------------------------------------------------
    @r.post("/work-orders", status_code=201, response_model=WorkOrderView)
    def create_work_order(body: WorkOrderCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        key = (request.headers.get("Idempotency-Key") or "").strip()
        if not 8 <= len(key) <= 200:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header (8-200 chars) is required")
        b = brand_of(p, body.brand_id)
        created, view = call(store.create_work_order, p, b, idempotency_key=key, channel_id=body.channel_id,
                             asset_sha256=body.asset_sha256, content=body.content, intent_id=body.intent_id)
        return JSONResponse(status_code=201 if created else 200,
                            content=WorkOrderView.model_validate(view).model_dump(mode="json"))

    @r.get("/work-orders", response_model=WorkOrderList)
    def work_orders(brand_id: str | None = None, channel_id: str | None = None, limit: int = 100,
                    authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        if channel_id:
            call(store.channel, b, channel_id)
        return {"items": store.work_orders(p.scope.tenant_id, b, channel_id, limit)}

    @r.get("/work-orders/{work_order_id}", response_model=WorkOrderView)
    def work_order(work_order_id: str, brand_id: str | None = None,
                   authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return call(store.work_order, p.scope.tenant_id, brand_of(p, brand_id), work_order_id)

    @r.post("/work-orders/{work_order_id}/dispatch", response_model=WorkOrderView)
    def dispatch(work_order_id: str, body: CancelBody, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        return call(store.dispatch, p, brand_of(p, body.brand_id), work_order_id)

    @r.post("/work-orders/{work_order_id}/receipts", status_code=201, response_model=WorkOrderView)
    def receipt(work_order_id: str, body: ReceiptCreate, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        return call(store.record_receipt, p, brand_of(p, body.brand_id), work_order_id, body.model_dump())

    @r.post("/work-orders/{work_order_id}/requeue", response_model=WorkOrderView)
    def requeue(work_order_id: str, body: RequeueBody, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        return call(store.requeue, p, brand_of(p, body.brand_id), work_order_id,
                    reconciled_not_published=body.reconciled_not_published, reason=body.reason)

    @r.post("/work-orders/{work_order_id}/cancel", response_model=WorkOrderView)
    def cancel(work_order_id: str, body: CancelBody, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        return call(store.cancel, p, brand_of(p, body.brand_id), work_order_id, body.reason)

    # ---- imports / native views -------------------------------------------------------------------------
    @r.post("/imports", status_code=201, response_model=ImportView)
    def create_import(body: ImportCreate, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        created, view = call(store.record_import, p, brand_of(p, body.brand_id), body.model_dump())
        return JSONResponse(status_code=201 if created else 200,
                            content=ImportView.model_validate(view).model_dump(mode="json"))

    @r.get("/imports", response_model=ImportList)
    def imports(brand_id: str | None = None, channel_id: str | None = None,
                kind: Literal["analytics", "feedback"] | None = None, limit: int = 100,
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        if channel_id:
            call(store.channel, b, channel_id)
        return {"items": store.imports(p.scope.tenant_id, b, channel_id=channel_id, kind=kind, limit=limit)}

    @r.get("/native/{platform}/analytics", response_model=NativeAnalyticsView)
    def native_analytics(platform: str, brand_id: str | None = None,
                         authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        enabled(platform)
        s = RecordedImportAnalytics(store, p.scope.tenant_id).snapshot(p.scope.tenant_id, brand_of(p, brand_id),
                                                                        platform)  # type: ignore[arg-type]
        return s.model_dump(exclude={"tenant_id", "brand_id"})

    @r.get("/native/{platform}/feedback", response_model=NativeFeedbackView)
    def native_feedback(platform: str, brand_id: str | None = None,
                        authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        enabled(platform)
        s = RecordedImportAnalytics(store, p.scope.tenant_id).feedback(p.scope.tenant_id, brand_of(p, brand_id),
                                                                        platform)  # type: ignore[arg-type]
        return s.model_dump(exclude={"tenant_id", "brand_id"})

    return r


__all__ = ["build_platforms_router"]
