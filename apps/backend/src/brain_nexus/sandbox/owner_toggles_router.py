"""Mission 41 lane H: owner toggles API (RC4 QA501-Q03-03, task T15; sandbox, pre-T00).

| Method | Path | What | Who |
|---|---|---|---|
| GET | ``/sandbox/v1/owner-toggles`` | the four states (requested, approved, staged, live) per governed scope + recent events | human internal principals of the client (a brand-scoped one: its brand) |
| POST | ``/sandbox/v1/owner-toggles`` | record an owner ON/OFF (Idempotency-Key); OFF cancels the scope's queued work | human tenant-wide ``tenant_admin`` or a platform admin naming the client |

Every decision is made by ``core.owner_toggle_service`` (deterministic code) and again by FORCE RLS; this module only
maps refusals to the sandbox error body. Nothing here calls a provider or a platform.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header, Response
from pydantic import BaseModel, ConfigDict, Field, field_serializer

from brain_nexus.core.audit import AuditUnavailable
from brain_nexus.core.clients import ClientError
from brain_nexus.core.service_names import told
from brain_nexus.sandbox.models import ErrorBody
from brain_nexus.sandbox.service import SandboxError

ERRORS: dict[int | str, dict[str, Any]] = {
    400: {"model": ErrorBody, "description": "Bad request (Idempotency-Key missing)"},
    401: {"model": ErrorBody, "description": "Unauthenticated"},
    403: {"model": ErrorBody, "description": "Forbidden (role, human, scope)"},
    404: {"model": ErrorBody, "description": "Not found (or outside the caller's scope)"},
    409: {"model": ErrorBody, "description": "Conflict (idempotency)"},
    422: {"model": ErrorBody, "description": "Validation failed"},
    503: {"model": ErrorBody, "description": "Audit unavailable"},
}


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class OwnerToggleIn(_In):
    tenant_id: str | None = Field(default=None, max_length=63)
    brand_id: str | None = Field(default=None, max_length=128)
    scope_kind: Literal["all", "provider", "platform", "automation"]
    scope_key: str = Field(default="*", min_length=1, max_length=100)
    requested: Literal["ON", "OFF"]
    reason: str = Field(min_length=3, max_length=500)


class OwnerToggleEvent(_Out):
    event_id: str
    tenant_id: str
    brand_id: str | None = None
    scope_kind: str
    scope_key: str
    scope: str
    requested: Literal["ON", "OFF"]
    reason: str
    actor_id: str
    created_at: str | None = None
    effects: dict[str, Any]
    created: bool | None = None

    @field_serializer("scope")
    def _scope(self, v: str) -> str:  # the name of an automation is a person's own word and stays
        return told(v) if self.scope_kind == "provider" else v


class ToggleScope(_Out):
    kind: Literal["client", "brand", "provider", "platform", "automation"]
    scope_kind: str
    scope_key: str
    brand_id: str | None = None
    label: str

    @field_serializer("label")
    def _label(self, v: str) -> str:
        return told(v) if self.kind == "provider" else v


class ToggleRequested(_Out):
    state: Literal["ON", "OFF", "NOT_RECORDED"]
    effective: Literal["ON", "OFF", "NOT_RECORDED"]
    event_id: str | None = None
    actor_id: str | None = None
    reason: str | None = None
    recorded_at: str | None = None
    inherited_off: dict[str, Any] | None = None


class ToggleLive(_Out):
    state: Literal["LIVE", "SANDBOX_ONLY", "OFF"]
    real_admitted: bool
    sandbox_work: Literal["ADMITTED", "REFUSED", "NOT_APPLICABLE"]
    real_blocked_by: list[str]
    sandbox_blocked_by: list[str]


class ToggleScopeState(_Out):
    scope: ToggleScope
    requested: ToggleRequested
    approved: dict[str, Any]
    staged: dict[str, Any]
    live: ToggleLive


class OwnerToggleStatus(_Out):
    tenant_id: str
    brand_id: str | None = None
    generated_at: str
    env: dict[str, Any]
    scopes: list[ToggleScopeState]
    events: list[OwnerToggleEvent]
    rules: list[str]


def build_owner_toggles_router(svc: Any) -> APIRouter:
    from brain_nexus.core.owner_toggle_service import OwnerToggles

    toggles = OwnerToggles(svc.db, svc.settings)
    r = APIRouter(prefix="/sandbox/v1/owner-toggles", tags=["owner-toggles"], responses=ERRORS)

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        except AuditUnavailable:
            raise SandboxError(503, "AUDIT_UNAVAILABLE", "the audit chain is unavailable; nothing was changed",
                               retryable=True) from None

    @r.get("", response_model=OwnerToggleStatus, operation_id="owner_toggles_status")
    def status(tenant_id: str | None = None, brand_id: str | None = None,
               authorization: str | None = Header(default=None)):
        return call(toggles.status, svc.principal(authorization), tenant_id, brand_id)

    @r.post("", status_code=201, response_model=OwnerToggleEvent, operation_id="owner_toggles_set")
    def set_toggle(body: OwnerToggleIn, response: Response, authorization: str | None = Header(default=None),
                   idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
        out = call(toggles.set, svc.principal(authorization), body.model_dump(), idempotency_key)
        if not out.get("created", True):
            response.status_code = 200  # replay of the same request: nothing changed again
        return out

    return r


__all__ = ["build_owner_toggles_router"]
