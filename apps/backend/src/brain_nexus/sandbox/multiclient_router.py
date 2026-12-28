"""Mission 37 multi-client SaaS API (sandbox, pre-T00; PROPOSED beyond RC4). Migration 0023_multi_client.

| Prefix | What | Who |
|---|---|---|
| ``/sandbox/v1/platform`` | overview, clients (create / list / lifecycle / limits), plans | platform admin (human, operator tenant, MFA on sessions) |
| ``/sandbox/v1/clients/{tenant_id}`` | client profile, settings, brands, lifecycle history | own tenant (read); ``tenant_admin`` (write); platform admin |
| ``/sandbox/v1/clients/{tenant_id}/team``, ``/notifications``, ``/audit``, ``/media``, ``/analytics``, ``/brands/{b}/policies`` | Mission 38 lane E (0027): team roster, in-app notifications, audit history, media library, monthly analytics, effective brand policies | humans of the tenant (brand-scoped see their brand); ``tenant_admin`` writes the team; client viewers read only |
| ``/sandbox/v1/accounts`` | social account registry | brand scope (read); human ``tenant_admin``/``publisher`` (write) |
| ``/sandbox/v1/automations`` | Automation Studio: templates, catalogue, definitions, validation, approval, schedules, runs, scheduler tick | brand scope; authors/approvers/runner per ``workflows.automation.store`` |

Client principals (``client_viewer``) may read their own client profile, brands, accounts and automation history
(``client_ok``); they can never mutate. Nothing here publishes, spends or calls a real provider: execution goes through
the production-run pipeline in mock mode and every publication is PREPARED_HELD.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from brain_nexus.core.authz import Principal
from brain_nexus.core.client_insights import ClientInsights
from brain_nexus.core.clients import ClientError, ClientStore, target_tenant
from brain_nexus.core.service_names import OriginRecord
from brain_nexus.core.team import TeamStore
from brain_nexus.publishing.accounts import AccountStore
from brain_nexus.sandbox.models import ErrorBody
from brain_nexus.sandbox.people_sign_in import SignInResult, follow, managed
from brain_nexus.sandbox.service import SandboxError
from brain_nexus.workflows.automation import definition as D
from brain_nexus.workflows.automation import schedule_proposal as SP
from brain_nexus.workflows.automation.store import AutomationStore, for_reader

Slug = Field(min_length=2, max_length=63, pattern=r"^[a-z0-9][a-z0-9-]{1,62}$")

STANDARD_ERRORS: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorBody, "description": "Bad request (malformed input, constraint violation)"},
    401: {"model": ErrorBody, "description": "Unauthenticated (missing or invalid token)"},
    403: {"model": ErrorBody, "description": "Forbidden (insufficient permissions or scope)"},
    404: {"model": ErrorBody, "description": "Resource not found"},
    409: {"model": ErrorBody, "description": "Conflict (idempotency key reuse, state violation)"},
    422: {"model": ErrorBody, "description": "Validation failed (contract schema mismatch)"},
    503: {"model": ErrorBody, "description": "Service unavailable (dependency down or degraded)"},
}


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


# ---- requests -------------------------------------------------------------------------------------------------
class BrandIn(_In):
    brand_id: str = Slug
    name: str = Field(min_length=1, max_length=200)
    regulated: bool = False
    settings: dict[str, Any] = Field(default_factory=dict)


class ClientCreate(_In):
    tenant_id: str = Slug
    display_name: str = Field(min_length=1, max_length=200)
    plan_id: str | None = Field(default=None, max_length=63)
    settings: dict[str, Any] = Field(default_factory=dict)
    brands: list[BrandIn] = Field(default_factory=list, max_length=20)
    credit_allocation_microcredits: int = Field(default=0, ge=0, le=10**12)
    spend_limit_microcredits: int = Field(default=0, ge=0, le=10**12)
    max_brands: int | None = Field(default=None, ge=0, le=1000)
    max_accounts: int | None = Field(default=None, ge=0, le=10000)
    max_automations: int | None = Field(default=None, ge=0, le=10000)
    max_concurrent_runs: int | None = Field(default=None, ge=0, le=100)
    reason: str | None = Field(default=None, max_length=500)


class ClientUpdate(_In):
    expected_version: int = Field(ge=0)
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    plan_id: str | None = Field(default=None, max_length=63)
    settings: dict[str, Any] | None = None


class ClientTransition(_In):
    status: Literal["active", "suspended", "archived"]
    reason: str = Field(min_length=3, max_length=500)
    expected_version: int = Field(ge=0)


class ClientLimits(_In):
    expected_version: int = Field(ge=0)
    credit_allocation_microcredits: int | None = Field(default=None, ge=0, le=10**12)
    spend_limit_microcredits: int | None = Field(default=None, ge=0, le=10**12)
    max_brands: int | None = Field(default=None, ge=0, le=1000)
    max_accounts: int | None = Field(default=None, ge=0, le=10000)
    max_automations: int | None = Field(default=None, ge=0, le=10000)
    max_concurrent_runs: int | None = Field(default=None, ge=0, le=100)
    overrides: dict[str, Any] | None = None


class PlanChangeIn(_In):
    """Mission 45: what the person read before confirming. Anything else since then is refused."""

    plan_id: str | None = Field(max_length=63, description="null: no plan; the limits then stay as they are")
    confirmed_limits: dict[str, int] = Field(description="the new values of plan-preview, exactly")
    expected_client_version: int = Field(ge=0)
    expected_limits_version: int = Field(ge=0)
    reason: str = Field(min_length=3, max_length=500)


class BrandUpdate(_In):
    expected_version: int = Field(ge=0)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    status: Literal["active", "paused", "archived"] | None = None
    settings: dict[str, Any] | None = None


class PlanIn(_In):
    plan_id: str = Slug
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    entitlements: dict[str, Any] = Field(default_factory=dict)
    limits: dict[str, int] = Field(default_factory=dict)
    active: bool = True
    expected_version: int | None = Field(default=None, ge=0)


class AccountCreate(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    platform: str = Field(min_length=1, max_length=32)
    handle: str = Field(min_length=1, max_length=200)
    display_name: str = Field(min_length=1, max_length=200)
    account_id: str | None = Field(default=None, max_length=64)
    property_id: str | None = Field(default=None, max_length=128)
    owner_actor_id: str | None = Field(default=None, max_length=128)
    credential_ref: str | None = Field(default=None, max_length=270)
    language: str | None = Field(default=None, max_length=16)
    timezone: str | None = Field(default=None, max_length=64)
    target_audience: str | None = Field(default=None, max_length=1000)
    content_categories: list[str] = Field(default_factory=list, max_length=30)
    posting_frequency: dict[str, Any] = Field(default_factory=dict)
    approved_formats: list[str] = Field(default_factory=list, max_length=20)
    instructions: str | None = Field(default=None, max_length=4000)
    approval_required: bool = True
    budget_microcredits: int | None = Field(default=None, ge=0, le=10**12)


class AccountUpdate(_In):
    expected_version: int = Field(ge=0)
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    property_id: str | None = Field(default=None, max_length=128)
    owner_actor_id: str | None = Field(default=None, max_length=128)
    credential_ref: str | None = Field(default=None, max_length=270)
    language: str | None = Field(default=None, max_length=16)
    timezone: str | None = Field(default=None, max_length=64)
    target_audience: str | None = Field(default=None, max_length=1000)
    content_categories: list[str] | None = Field(default=None, max_length=30)
    posting_frequency: dict[str, Any] | None = None
    approved_formats: list[str] | None = Field(default=None, max_length=20)
    instructions: str | None = Field(default=None, max_length=4000)
    approval_required: bool | None = None
    budget_microcredits: int | None = Field(default=None, ge=0, le=10**12)


class AccountTransition(_In):
    status: Literal["draft", "pending_authorization", "connected_synthetic", "suspended", "disabled", "archived"]
    expected_version: int = Field(ge=0)
    reason: str = Field(min_length=3, max_length=500)


class AutomationCreate(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=160)
    template_id: str = Field(min_length=2, max_length=63)
    definition: dict[str, Any] | None = None
    settings: dict[str, Any] | None = None


class AutomationVersionIn(_In):
    expected_latest_version: int = Field(ge=1)
    definition: dict[str, Any]
    name: str | None = Field(default=None, min_length=1, max_length=160)


class DefinitionCheck(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    definition: dict[str, Any]
    automation_id: str | None = Field(default=None, max_length=64)  # Mission 43: finds a sub-workflow loop


class ApproveIn(_In):
    note: str = Field(min_length=3, max_length=500)


class StatusIn(_In):
    status: Literal["active", "paused", "archived"]
    expected_version: int = Field(ge=0)


class CloneIn(_In):
    name: str = Field(min_length=1, max_length=160)


class ScheduleIn(_In):
    kind: Literal["daily", "weekly", "interval", "sandbox_interval"]  # sandbox_interval: Mission 38, dev/test only
    spec: dict[str, Any]
    timezone: str | None = Field(default=None, min_length=1, max_length=64)  # absent: of the account, the brand or the client
    account_id: str | None = Field(default=None, max_length=64)
    missed_policy: Literal["skip", "run_once"] = "skip"
    overlap_policy: Literal["skip", "buffer_one", "cancel_other"] = "skip"  # Mission 38 -> Temporal overlap policy


class ScheduleProposalOut(BaseModel):
    brand_id: str
    account_id: str | None = None
    per_day: int | None = None
    kind: Literal["daily", "interval"]
    spec: dict[str, Any] | None = None  # None: the account should not post
    timezone: str
    timezone_from: Literal["account", "brand", "client", "default"]
    reason: str


class RunIn(_In):
    trigger: Literal["manual", "test"] = "manual"
    account_id: str | None = Field(default=None, max_length=64)


class CancelIn(_In):
    reason: str = Field(min_length=3, max_length=500)


class TickIn(_In):
    execute: bool = True
    max_execute: int | None = Field(default=None, ge=0, le=50)
    now: datetime | None = None  # tests/dry-runs only: refused outside development/test


# ---- responses ------------------------------------------------------------------------------------------------
class ClientCounts(BaseModel):
    brands: int
    accounts: int
    connected_accounts: int
    automations: int
    running_runs: int
    failed_runs: int
    pending_approvals: int
    members: int


class ClientSummary(_Out):
    tenant_id: str
    name: str
    display_name: str | None
    status: str
    status_reason: str | None
    plan_id: str | None
    version: int
    created_at: str
    updated_at: str
    counts: ClientCounts


class ClientList(BaseModel):
    items: list[ClientSummary]
    total: int
    limit: int
    offset: int


class BrandProperty(BaseModel):
    property_id: str
    slug: str
    risk_class: str
    name: str
    kind: str
    status: str


class BrandOut(_Out):
    brand_id: str
    name: str
    status: str
    settings: dict[str, Any]
    version: int
    properties: list[BrandProperty] = Field(default_factory=list)  # Mission 45; empty in lists


class EntitlementsOut(_Out):
    plan_id: str | None
    credit_allocation_microcredits: int
    spend_limit_microcredits: int
    max_brands: int
    max_accounts: int
    max_automations: int
    max_concurrent_runs: int
    version: int


class PlanLimitChange(BaseModel):
    limit: Literal["max_brands", "max_accounts", "max_automations", "max_concurrent_runs"]
    old: int
    new: int
    in_use: int | None = Field(description="what the client has now; null where nothing is counted")
    too_low: bool = Field(description="the client has more than the new limit: it stays, but nothing can be added")


class PlanChangePreview(BaseModel):
    tenant_id: str
    old_plan_id: str | None
    new_plan_id: str | None
    new_plan_name: str | None
    client_version: int
    limits_version: int
    limits: list[PlanLimitChange]
    changes: int


class ClientOut(_Out):
    tenant_id: str
    name: str
    display_name: str | None
    status: str
    status_reason: str | None
    plan_id: str | None
    settings: dict[str, Any]
    paid_execution_enabled: Literal[False]
    publishing_enabled: Literal[False]
    version: int
    entitlements: EntitlementsOut | None
    brands: list[BrandOut]


class LifecycleEventOut(_Out):
    event_id: str
    from_status: str | None
    to_status: str
    reason: str
    actor_id: str
    created_at: str


class LifecycleList(BaseModel):
    items: list[LifecycleEventOut]


class PlanOut(_Out):
    plan_id: str
    name: str
    description: str | None
    entitlements: dict[str, Any]
    limits: dict[str, Any]
    price_status: Literal["PENDING_OWNER"]
    active: bool
    version: int


class PlanList(BaseModel):
    items: list[PlanOut]


class PlanCatalogueOut(_Out):
    """Mission 38: the non-sensitive shared catalogue a client may read (no prices exist; no audit fields)."""
    plan_id: str
    name: str
    description: str | None
    entitlements: dict[str, Any]
    limits: dict[str, Any]
    price_status: Literal["PENDING_OWNER"]


class PlanCatalogue(BaseModel):
    items: list[PlanCatalogueOut]


class PlatformOverview(BaseModel):
    clients: dict[str, int]
    active_plans: int
    totals: dict[str, int]
    provider_requests: dict[str, int]
    credits: dict[str, int]
    recent_audit: list[dict[str, Any]]
    infrastructure: dict[str, Any]
    governance: dict[str, Any]


class UsageOut(_Out):
    tenant_id: str
    month: str | None
    credit_allocation_microcredits: int | None
    spend_limit_microcredits: int | None
    reserved_ceiling_microcredits: int
    by_brand: list[dict[str, Any]]
    by_account: list[dict[str, Any]]
    by_automation: list[dict[str, Any]]
    wallets: list[dict[str, Any]]
    supplier_costs: list[OriginRecord] | None
    supplier_costs_visible: bool
    alerts: list[dict[str, Any]]
    prices: Literal["PENDING_OWNER"]
    real_spend_authorized: bool
    limits_withheld: bool = False  # the limits of the whole client are not shown to a person with chosen brands


class AccountOut(_Out):
    account_id: str
    tenant_id: str
    brand_id: str
    platform: str
    handle: str
    display_name: str
    status: str
    authorization_state: str
    credential_configured: bool
    platform_state: str
    connection_state: str = Field(description="what is really there: connected, renewal_failed, needs_sign_in, permission_missing, disconnected, test, by_hand,"
                                  " not_ready, waiting, not_connected, paused, off, closed, unavailable or archived")
    connection_text: str
    next_statuses: list[str] = Field(description="where this account can go from here")
    live_enabled: Literal[False]
    version: int


class AccountList(BaseModel):
    items: list[AccountOut]
    total: int
    limit: int
    offset: int


class AutomationOut(_Out):
    automation_id: str
    tenant_id: str
    brand_id: str
    name: str
    template_id: str
    status: str
    latest_version: int
    approved_version: int | None
    production_enabled: Literal[False]
    version: int


class AutomationList(BaseModel):
    items: list[AutomationOut]
    total: int
    limit: int
    offset: int


class ValidationOut(_Out):
    valid: bool
    issues: list[dict[str, Any]]
    warnings: list[dict[str, Any]] = []
    order: list[str]
    estimate: dict[str, Any] | None


class RunOut(_Out):
    run_id: str
    automation_id: str
    automation_version: int
    trigger: str
    status: str
    synthetic: bool
    idempotency_key: str
    estimated_cost_microcredits: int | None
    actual_cost_microcredits: int | None
    error_code: str | None
    timing: dict[str, Any] | None = None  # Mission 40 PB: start delay vs the nominal slot, duration (run lists)

    @model_validator(mode="after")
    def _made_for_real(self) -> "RunOut":
        """The stored flag is fixed to true; a run that was paid for says so in its result (Mission 45)."""
        if (((self.model_extra or {}).get("detail") or {}).get("result") or {}).get("paid"):
            self.synthetic = False
        return self


class RunList(BaseModel):
    items: list[RunOut]
    total: int
    limit: int
    offset: int


class ScheduleOut(_Out):
    schedule_id: str
    automation_id: str
    kind: str
    spec: dict[str, Any]
    timezone: str
    status: str
    next_run_at: str | None
    production_enabled: Literal[False]
    version: int


class TickOut(_Out):
    tenant_id: str
    queued: list[str]
    skipped: list[dict[str, Any]]
    missed: int
    executed: list[dict[str, Any]]
    refused: str | None


# ---- Mission 38 lane E: team, notifications, audit, media library, analytics, brand policies ----------------------
class TeamMemberIn(_In):
    actor_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]{1,128}$")
    display_name: str = Field(min_length=1, max_length=200)
    roles: list[str] = Field(min_length=1, max_length=8)
    brand_id: str | None = Field(default=None, max_length=128)
    # Mission 39 lane H: optional social-account scope (null = every account the brand scope allows)
    account_ids: list[str] | None = Field(default=None, min_length=1, max_length=50)
    choose_access: bool = False  # Mission 45: starts with no brand, until brands and properties are chosen


class TeamMemberPatch(_In):
    expected_version: int = Field(ge=0)
    roles: list[str] | None = Field(default=None, min_length=1, max_length=8)
    brand_id: str | None = Field(default=None, max_length=128)
    status: Literal["active", "disabled"] | None = None
    account_ids: list[str] | None = Field(default=None, min_length=1, max_length=50)  # Mission 39 lane H


class TeamMember(BaseModel):
    actor_id: str
    display_name: str
    roles: list[str]
    brand_id: str | None
    # Mission 39 lane H: lifecycle invited -> active -> suspended -> removed ("disabled" from Mission 38)
    status: Literal["invited", "active", "suspended", "removed", "disabled"]
    account_ids: list[str] | None = None
    # Mission 45: "selected" works from chosen brands and properties (GET …/team/{actor_id}/access)
    access_mode: Literal["all", "selected"]
    include_new_brands: bool
    access_expires_at: str | None
    status_reason: str | None = None
    version: int
    created_at: str
    updated_at: str


class TeamMemberChanged(TeamMember):
    sign_in: SignInResult | None = None  # Mission 47: what happened at the sign-in service


class TeamList(BaseModel):
    items: list[TeamMember]
    total: int


class NotificationOut(BaseModel):
    notification_id: str
    kind: str
    severity: Literal["info", "warning", "critical"]
    title: str
    detail: str
    subject_type: str | None
    subject_id: str | None
    brand_id: str | None
    created_at: str
    read_at: str | None


class NotificationList(BaseModel):
    items: list[NotificationOut]
    total: int


class AuditItem(BaseModel):
    seq: int
    action: str
    actor_id: str | None
    subject_type: str | None
    subject_id: str | None
    brand_id: str | None
    created_at: str


class AuditList(BaseModel):
    items: list[AuditItem]
    total: int


class MediaItem(BaseModel):
    sha256: str
    kind: Literal["image", "video", "audio", "subtitle", "document"]
    mime: str | None
    bytes: int
    brand_id: str
    created_at: str | None
    source: Literal["render", "provider", "upload"]
    synthetic: bool
    run_id: str | None


class MediaList(BaseModel):
    items: list[MediaItem]
    total: int


class RunCounts(BaseModel):
    total: int | None
    succeeded: int | None
    failed: int | None
    held: int | None


class ProviderCounts(BaseModel):
    mock: int | None
    real: int | None


class AnalyticsFigures(BaseModel):
    runs: RunCounts
    content_packages: int | None
    approvals_pending: int | None
    provider_requests: ProviderCounts


class BrandAnalytics(AnalyticsFigures):
    brand_id: str


class ClientAnalytics(BaseModel):
    month: str
    brands: list[BrandAnalytics]
    totals: AnalyticsFigures


class BrandPolicies(_Out):
    brand_id: str
    approval_policy: str
    language: str
    tone: str | None
    timezone: str
    source: dict[str, str]
    brand_version: int


# ---- router ---------------------------------------------------------------------------------------------------
def build_multiclient_routers(svc: Any) -> list[APIRouter]:
    clients = ClientStore(svc.db, svc.settings)
    accounts = AccountStore(svc.db, svc.settings)
    autos = AutomationStore(svc.db, svc.settings)
    team = TeamStore(svc.db, svc.settings)
    from brain_nexus.core.notifications import register_escalation_hook

    register_escalation_hook()  # no-op until lane A's ESCALATION_HOOKS exists on this base
    insights = ClientInsights(svc.db, svc.settings)

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    def executor_for(request: Request):
        from brain_nexus.agents.central_brain.production_b9c_dispatch import forwarded_headers
        from brain_nexus.workflows.automation.execution import make_production_executor

        return make_production_executor(svc, request.app, forwarded_headers(request.headers),
                                        getattr(request.state, "correlation_id", None))

    # ---- platform --------------------------------------------------------------------------------------------
    plat = APIRouter(prefix="/sandbox/v1/platform", tags=["platform-admin"], responses=STANDARD_ERRORS)

    @plat.get("/overview", response_model=PlatformOverview)
    def overview(authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        out = call(clients.overview, p)
        health = svc.system_health()
        out["infrastructure"] = {k: health.get(k) for k in ("status", "database", "temporal", "objectstore",
                                                            "worker_heartbeat", "watchdog_last_seen")}
        out["governance"] = {"production": "HOLD", "live_publishing": False, "paid_execution": False,
                             "commercial_activation": False}
        return out

    @plat.get("/clients", response_model=ClientList)
    def list_clients(status: str | None = None, q: str | None = None, limit: int = 50, offset: int = 0,
                     authorization: str | None = Header(default=None)):
        return call(clients.list_clients, svc.principal(authorization), status=status, q=q, limit=limit,
                    offset=offset)

    @plat.post("/clients", status_code=201, response_model=ClientOut)
    def create_client(body: ClientCreate, authorization: str | None = Header(default=None)):
        data = body.model_dump()
        data["brands"] = [b.model_dump() for b in body.brands]
        for k in ("max_brands", "max_accounts", "max_automations", "max_concurrent_runs"):
            if data[k] is None:
                data.pop(k)
        return call(clients.create, svc.principal(authorization), data)

    @plat.post("/clients/{tenant_id}/status", response_model=ClientOut)
    def transition(tenant_id: str, body: ClientTransition, authorization: str | None = Header(default=None)):
        return call(clients.transition, svc.principal(authorization), tenant_id, body.status, body.reason,
                    body.expected_version)

    @plat.put("/clients/{tenant_id}/limits", response_model=ClientOut)
    def limits(tenant_id: str, body: ClientLimits, authorization: str | None = Header(default=None)):
        return call(clients.set_limits, svc.principal(authorization), tenant_id, body.model_dump())

    @plat.get("/clients/{tenant_id}/plan-preview", response_model=PlanChangePreview)
    def plan_preview(tenant_id: str, plan_id: str | None = None, authorization: str | None = Header(default=None)):
        """Mission 45: the old and the new limits of a plan change. Changes nothing. Without ``plan_id``: no plan."""
        return call(clients.plan_preview, svc.principal(authorization), tenant_id, plan_id)

    @plat.post("/clients/{tenant_id}/plan", response_model=ClientOut)
    def change_plan(tenant_id: str, body: PlanChangeIn, authorization: str | None = Header(default=None)):
        """Mission 45: the plan and its limits, as confirmed (``PLAN_LIMITS_CHANGED`` / ``VERSION_CONFLICT`` otherwise)."""
        return call(clients.change_plan, svc.principal(authorization), tenant_id, body.model_dump())

    @plat.get("/plans", response_model=PlanList)
    def plans(authorization: str | None = Header(default=None)):
        return {"items": call(clients.plans, svc.principal(authorization))}

    @plat.put("/plans", response_model=PlanOut)
    def save_plan(body: PlanIn, authorization: str | None = Header(default=None)):
        return call(clients.upsert_plan, svc.principal(authorization), body.model_dump())

    # ---- client workspace ------------------------------------------------------------------------------------
    cl = APIRouter(prefix="/sandbox/v1/clients", tags=["clients"], responses=STANDARD_ERRORS)

    @cl.get("/{tenant_id}", response_model=ClientOut)
    def get_client(tenant_id: str, authorization: str | None = Header(default=None)):
        return call(clients.get, svc.principal(authorization, client_ok=True), tenant_id)

    @cl.patch("/{tenant_id}", response_model=ClientOut)
    def update_client(tenant_id: str, body: ClientUpdate, authorization: str | None = Header(default=None)):
        return call(clients.update, svc.principal(authorization), tenant_id, body.model_dump(exclude_unset=True))

    @cl.get("/{tenant_id}/lifecycle", response_model=LifecycleList)
    def lifecycle(tenant_id: str, authorization: str | None = Header(default=None)):
        return {"items": call(clients.lifecycle_events, svc.principal(authorization), tenant_id)}

    @cl.get("/{tenant_id}/plans", response_model=PlanCatalogue)
    def plan_catalogue(tenant_id: str, authorization: str | None = Header(default=None)):
        """Mission 38: active plans of the shared catalogue, readable by any principal of the client."""
        p = svc.principal(authorization, client_ok=True)
        call(target_tenant, p, tenant_id)
        return {"items": call(clients.plan_catalogue, p)}

    @cl.get("/{tenant_id}/usage", response_model=UsageOut)
    def usage(tenant_id: str, month: str | None = None, authorization: str | None = Header(default=None)):
        return call(clients.usage, svc.principal(authorization, client_ok=True), tenant_id, month=month)

    @cl.post("/{tenant_id}/brands", status_code=201, response_model=BrandOut)
    def add_brand(tenant_id: str, body: BrandIn, authorization: str | None = Header(default=None)):
        return call(clients.add_brand, svc.principal(authorization), tenant_id, body.model_dump())

    @cl.get("/{tenant_id}/brands/{brand_id}", response_model=BrandOut)
    def get_brand(tenant_id: str, brand_id: str, authorization: str | None = Header(default=None)):
        return call(clients.brand, svc.principal(authorization, client_ok=True), tenant_id, brand_id)

    @cl.patch("/{tenant_id}/brands/{brand_id}", response_model=BrandOut)
    def update_brand(tenant_id: str, brand_id: str, body: BrandUpdate,
                     authorization: str | None = Header(default=None)):
        return call(clients.update_brand, svc.principal(authorization), tenant_id, brand_id,
                    body.model_dump(exclude_unset=True))

    # ---- Mission 38 lane E: team, notifications, audit, media library, analytics, brand policies --------------
    @cl.get("/{tenant_id}/brands/{brand_id}/policies", response_model=BrandPolicies)
    def brand_policies(tenant_id: str, brand_id: str, authorization: str | None = Header(default=None)):
        return call(insights.brand_policies, svc.principal(authorization, client_ok=True), tenant_id, brand_id)

    @cl.get("/{tenant_id}/team", response_model=TeamList)
    def list_team(tenant_id: str, authorization: str | None = Header(default=None)):
        return call(team.list, svc.principal(authorization, client_ok=True), tenant_id)

    @cl.post("/{tenant_id}/team", status_code=201, response_model=TeamMember)
    def add_member(tenant_id: str, body: TeamMemberIn, authorization: str | None = Header(default=None)):
        return call(team.add, svc.principal(authorization), tenant_id, body.model_dump())

    @cl.patch("/{tenant_id}/team/{actor_id}", response_model=TeamMemberChanged)
    def update_member(tenant_id: str, actor_id: str, body: TeamMemberPatch,
                      authorization: str | None = Header(default=None)):
        p, acc = svc.principal(authorization), managed(svc, authorization)
        if acc and body.status == "active":
            call(acc.may_give, p)
        out = call(team.update, p, tenant_id, actor_id, body.model_dump(exclude_unset=True))
        return {**out, "sign_in": follow(svc, p, tenant_id, actor_id) if body.roles is not None or body.status is not None else None}

    @cl.get("/{tenant_id}/notifications", response_model=NotificationList)
    def notifications(tenant_id: str, limit: int = 50, offset: int = 0, unread: bool | None = None,
                      authorization: str | None = Header(default=None)):
        return call(insights.notifications, svc.principal(authorization, client_ok=True), tenant_id, limit=limit,
                    offset=offset, unread=unread)

    @cl.post("/{tenant_id}/notifications/{notification_id}/read", response_model=NotificationOut)
    def read_notification(tenant_id: str, notification_id: str, authorization: str | None = Header(default=None)):
        return call(insights.mark_read, svc.principal(authorization), tenant_id, notification_id)

    @cl.get("/{tenant_id}/audit", response_model=AuditList)
    def audit_history(tenant_id: str, limit: int = 50, offset: int = 0, action: str | None = None,
                      authorization: str | None = Header(default=None)):
        return call(insights.audit, svc.principal(authorization, client_ok=True), tenant_id, limit=limit,
                    offset=offset, action=action)

    @cl.get("/{tenant_id}/media", response_model=MediaList)
    def media_library(tenant_id: str, brand_id: str | None = None, kind: str | None = None, limit: int = 50,
                      offset: int = 0, authorization: str | None = Header(default=None)):
        return call(insights.media, svc.principal(authorization, client_ok=True), tenant_id, brand_id=brand_id,
                    kind=kind, limit=limit, offset=offset)

    @cl.get("/{tenant_id}/analytics", response_model=ClientAnalytics)
    def client_analytics(tenant_id: str, month: str | None = None, authorization: str | None = Header(default=None)):
        return call(insights.analytics, svc.principal(authorization, client_ok=True), tenant_id, month=month)

    # ---- accounts --------------------------------------------------------------------------------------------
    ac = APIRouter(prefix="/sandbox/v1/accounts", tags=["accounts"], responses=STANDARD_ERRORS)

    @ac.get("", response_model=AccountList)
    def list_accounts(tenant_id: str | None = None, brand_id: str | None = None, platform: str | None = None,
                      status: str | None = None, q: str | None = None, limit: int = 50, offset: int = 0,
                      authorization: str | None = Header(default=None)):
        return call(accounts.list, svc.principal(authorization, client_ok=True), tenant_id, brand_id,
                    platform=platform, status=status, q=q, limit=limit, offset=offset)

    @ac.post("", status_code=201, response_model=AccountOut)
    def create_account(body: AccountCreate, tenant_id: str | None = None,
                       authorization: str | None = Header(default=None)):
        return call(accounts.create, svc.principal(authorization), tenant_id, body.model_dump())

    @ac.get("/{account_id}", response_model=AccountOut)
    def get_account(account_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(accounts.get, svc.principal(authorization, client_ok=True), tenant_id, account_id)

    @ac.patch("/{account_id}", response_model=AccountOut)
    def update_account(account_id: str, body: AccountUpdate, tenant_id: str | None = None,
                       authorization: str | None = Header(default=None)):
        return call(accounts.update, svc.principal(authorization), tenant_id, account_id,
                    body.model_dump(exclude_unset=True))

    @ac.post("/{account_id}/status", response_model=AccountOut)
    def account_status(account_id: str, body: AccountTransition, tenant_id: str | None = None,
                       authorization: str | None = Header(default=None)):
        return call(accounts.transition, svc.principal(authorization), tenant_id, account_id, body.status,
                    body.expected_version, body.reason)

    # ---- automations -----------------------------------------------------------------------------------------
    au = APIRouter(prefix="/sandbox/v1/automations", tags=["automation-studio"], responses=STANDARD_ERRORS)

    @au.get("/templates")
    def templates(authorization: str | None = Header(default=None)):
        svc.principal(authorization)
        return {"items": autos.templates()}

    @au.get("/catalog")
    def catalog(authorization: str | None = Header(default=None)):
        svc.principal(authorization)
        return {"schema_version": D.SCHEMA_VERSION, "nodes": D.catalog_view(),
                "mandatory_controls": D.mandatory_controls(), "providers": sorted(D.PROVIDERS)}

    @au.get("/schedule-proposal", response_model=ScheduleProposalOut)
    def schedule_proposal(brand_id: str, account_id: str | None = None, tenant_id: str | None = None,
                          authorization: str | None = Header(default=None)):
        """A schedule from the account's posting frequency and local time. It is only proposed: a person saves it."""
        return call(SP.propose, autos, svc.principal(authorization), tenant_id, brand_id, account_id)

    @au.post("/validate", response_model=ValidationOut)
    def validate_draft(body: DefinitionCheck, tenant_id: str | None = None,
                       authorization: str | None = Header(default=None)):
        return call(autos.validate_draft, svc.principal(authorization), tenant_id, body.brand_id, body.definition,
                    body.automation_id)

    @au.get("", response_model=AutomationList)
    def list_automations(tenant_id: str | None = None, brand_id: str | None = None, status: str | None = None,
                         q: str | None = None, limit: int = 50, offset: int = 0,
                         authorization: str | None = Header(default=None)):
        return call(autos.list, svc.principal(authorization, client_ok=True), tenant_id, brand_id=brand_id,
                    status=status, q=q, limit=limit, offset=offset)

    @au.post("", status_code=201, response_model=AutomationOut)
    def create_automation(body: AutomationCreate, tenant_id: str | None = None,
                          authorization: str | None = Header(default=None)):
        return call(autos.create, svc.principal(authorization), tenant_id, body.model_dump())

    @au.get("/runs", response_model=RunList)
    def all_runs(tenant_id: str | None = None, brand_id: str | None = None, status: str | None = None,
                 automation_id: str | None = None, limit: int = 50, offset: int = 0,
                 authorization: str | None = Header(default=None)):
        return call(autos.runs, svc.principal(authorization, client_ok=True), tenant_id, status=status,
                    brand_id=brand_id, automation_id=automation_id, limit=limit, offset=offset)

    @au.post("/runs/{run_id}/cancel", response_model=RunOut)
    def cancel(run_id: str, body: CancelIn, tenant_id: str | None = None,
               authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        return for_reader(p, call(autos.cancel_run, p, tenant_id, run_id, body.reason))

    @au.post("/runs/{run_id}/retry", response_model=RunOut)
    def retry(run_id: str, request: Request, tenant_id: str | None = None,
              authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        return for_reader(p, call(autos.retry_run, p, tenant_id, run_id, executor_for(request)))

    @au.post("/scheduler/tick", response_model=TickOut)
    def tick(body: TickIn, request: Request, tenant_id: str | None = None,
             authorization: str | None = Header(default=None)):
        from brain_nexus.config.environment import DEPLOYED, canonical_env

        if body.now is not None and canonical_env(svc.settings.env) in DEPLOYED:
            raise SandboxError(422, "VALIDATION_FAILED", "an explicit clock is accepted only in development/test")
        return call(autos.tick, svc.principal(authorization), tenant_id,
                    executor_for(request) if body.execute else None, now=body.now, max_execute=body.max_execute)

    @au.post("/schedules/{schedule_id}/status", response_model=ScheduleOut)
    def schedule_status(schedule_id: str, body: StatusIn, tenant_id: str | None = None,
                        authorization: str | None = Header(default=None)):
        return call(autos.set_schedule_status, svc.principal(authorization), tenant_id, schedule_id, body.status,
                    body.expected_version)

    @au.get("/{automation_id}", response_model=AutomationOut)
    def get_automation(automation_id: str, tenant_id: str | None = None,
                       authorization: str | None = Header(default=None)):
        return call(autos.get, svc.principal(authorization, client_ok=True), tenant_id, automation_id)

    @au.post("/{automation_id}/versions", status_code=201, response_model=AutomationOut)
    def save_version(automation_id: str, body: AutomationVersionIn, tenant_id: str | None = None,
                     authorization: str | None = Header(default=None)):
        return call(autos.save_version, svc.principal(authorization), tenant_id, automation_id, body.model_dump())

    @au.post("/{automation_id}/versions/{version}/validate", response_model=ValidationOut)
    def validate_version(automation_id: str, version: int, tenant_id: str | None = None,
                         authorization: str | None = Header(default=None)):
        return call(autos.validate_version, svc.principal(authorization), tenant_id, automation_id, version)

    @au.post("/{automation_id}/versions/{version}/approve", response_model=AutomationOut)
    def approve(automation_id: str, version: int, body: ApproveIn, tenant_id: str | None = None,
                authorization: str | None = Header(default=None)):
        return call(autos.approve_version, svc.principal(authorization), tenant_id, automation_id, version,
                    body.note)

    @au.post("/{automation_id}/status", response_model=AutomationOut)
    def automation_status(automation_id: str, body: StatusIn, tenant_id: str | None = None,
                          authorization: str | None = Header(default=None)):
        return call(autos.set_status, svc.principal(authorization), tenant_id, automation_id, body.status,
                    body.expected_version)

    @au.post("/{automation_id}/clone", status_code=201, response_model=AutomationOut)
    def clone(automation_id: str, body: CloneIn, tenant_id: str | None = None,
              authorization: str | None = Header(default=None)):
        return call(autos.clone, svc.principal(authorization), tenant_id, automation_id, body.name)

    @au.post("/{automation_id}/schedules", status_code=201, response_model=ScheduleOut)
    def add_schedule(automation_id: str, body: ScheduleIn, tenant_id: str | None = None,
                     authorization: str | None = Header(default=None)):
        return call(autos.add_schedule, svc.principal(authorization), tenant_id, automation_id, body.model_dump())

    @au.post("/{automation_id}/runs", status_code=202, response_model=RunOut)
    def start_run(automation_id: str, body: RunIn, request: Request, tenant_id: str | None = None,
                  authorization: str | None = Header(default=None)):
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip() or len(key) > 200:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        p = svc.principal(authorization)
        run, created = call(autos.start_run, p, tenant_id, automation_id,
                            body.model_dump(), key.strip(), executor_for(request))
        return JSONResponse(status_code=202 if created else 200, content=RunOut.model_validate(for_reader(p, run)).model_dump(
            mode="json"))

    from brain_nexus.sandbox.access_router import build_access_routers  # Mission 39 lane H

    return [plat, cl, ac, au, *build_access_routers(svc)]
