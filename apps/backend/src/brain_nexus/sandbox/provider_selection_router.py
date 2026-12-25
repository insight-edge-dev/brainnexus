"""Provider selections API (Mission 43, operator OP-11, beyond RC4; sandbox, pre-T00). Migration ``0049``.

``/sandbox/v1/platform/provider-selections``: a human platform administrator chooses which provider writes, narrates
and presents, for the platform, a client, a brand, an automation, or by language, content type and length; every change
is versioned and audited. ``/preview`` shows what one piece would use and which selection decided it. A selection never
activates a provider, approves spending or records a consent.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.audit import AuditUnavailable
from brain_nexus.core.clients import ClientError, require_platform_admin
from brain_nexus.core.taxonomy import db_message
from brain_nexus.media import provider_pipeline as pp
from brain_nexus.media.provider_selection import ClientChoices, ProviderSelections
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.service import SandboxError

NAME = r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,59}$"
Level = Literal["platform", "client", "brand", "rule", "automation"]


class ProviderChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Literal["openai", "mock"] | None = None
    narration: pp.Narration | None = None
    presenter: pp.Presenter | None = None
    presenter_audio: pp.PresenterAudio | None = None
    presenter_engine: pp.PresenterEngine | None = None
    broll: pp.Broll | None = None
    motion: pp.Motion | None = None
    quality: pp.Quality | None = None
    voices: dict[str, str] = Field(default_factory=dict, max_length=20)
    client_may: dict[str, list[str]] | None = Field(default=None, max_length=10, description="setting -> options the client "
                                                    "may choose itself (see client_options)")


class ProviderSelectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=NAME)
    tenant_id: str | None = Field(default=None, min_length=1, max_length=128)
    brand_id: str | None = Field(default=None, min_length=1, max_length=128)
    automation_id: str | None = Field(default=None, min_length=1, max_length=128)
    language: str | None = Field(default=None, pattern=r"^[a-z]{2}$")
    content_type: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,39}$")
    min_seconds: int | None = Field(default=None, ge=1, le=86_400)
    max_seconds: int | None = Field(default=None, ge=1, le=86_400)
    selection: ProviderChoice
    reason: str = Field(min_length=3, max_length=500)


class ProviderSelectionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, pattern=NAME)
    selection: ProviderChoice | None = None
    reason: str = Field(min_length=3, max_length=500)


class ProviderSelectionRetire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=500)


class ProviderSelectionOut(BaseModel):
    rule_id: str
    name: str
    level: Level
    tenant_id: str | None
    brand_id: str | None
    automation_id: str | None
    language: str | None
    content_type: str | None
    min_seconds: int | None
    max_seconds: int | None
    selection: ProviderChoice
    status: Literal["active", "retired"]
    version: int
    reason: str
    updated_by: str
    created_at: datetime
    updated_at: datetime


class ProviderCapability(BaseModel):
    key: str
    name: str
    status: Literal["used", "optional", "not_used"]
    note: str


class ProviderSelectionList(BaseModel):
    items: list[ProviderSelectionOut]
    levels: list[Level]
    choices: dict[str, list[str]]
    client_options: dict[str, list[str]]
    capabilities: list[ProviderCapability]


class ProviderSelectionVersion(BaseModel):
    version: int
    recorded_at: datetime
    record: dict[str, Any]


class ProviderSelectionHistory(BaseModel):
    rule_id: str
    items: list[ProviderSelectionVersion]


class ProviderSelectionPreview(BaseModel):
    text: str
    narration: str
    presenter: str
    presenter_audio: str
    presenter_engine: str
    broll: str
    motion: str
    quality: str
    client_may: dict[str, list[str]]
    voices: dict[str, str]
    decided_by: list[str]
    problem: str | None
    note: str


class ProviderOptionsChoice(BaseModel):
    """A client's own choices; only settings and options the Super Admin opened are accepted."""

    model_config = ConfigDict(extra="forbid")

    narration: str | None = Field(default=None, max_length=40)
    presenter: str | None = Field(default=None, max_length=40)
    presenter_engine: str | None = Field(default=None, max_length=40)
    broll: str | None = Field(default=None, max_length=40)
    motion: str | None = Field(default=None, max_length=40)
    quality: str | None = Field(default=None, max_length=40)


class ProviderOptionsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    choice: ProviderOptionsChoice
    expected_version: int = Field(ge=0)


class ProviderOption(BaseModel):
    key: str
    options: list[str]
    chosen: str | None
    in_use: str


class ProviderOptionsOut(BaseModel):
    tenant_id: str
    brand_id: str | None
    problem: str | None
    settings: list[ProviderOption]
    version: int
    updated_by: str | None
    updated_at: datetime | None


def _caller(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except ClientError as e:
        raise SandboxError(e.status, e.code, e.message, details=e.details) from None
    except AuditUnavailable:
        raise SandboxError(503, "AUDIT_UNAVAILABLE", "the audit chain is unavailable; nothing was changed",
                           retryable=True) from None


def build_provider_options_router(svc: Any) -> APIRouter:
    """``/sandbox/v1/provider-options``: a client's limited settings. It names no price, account or activation."""
    r = APIRouter(prefix="/sandbox/v1/provider-options", tags=["clients"], responses=STANDARD_ERRORS)
    store = ClientChoices(svc.db, svc.settings)

    @r.get("", response_model=ProviderOptionsOut)
    def get(tenant_id: str | None = Query(default=None, max_length=128), brand_id: str | None = Query(default=None, max_length=128),
            authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _caller(store.get, svc.principal(authorization, client_ok=True), tenant_id=tenant_id, brand_id=brand_id)

    @r.put("", response_model=ProviderOptionsOut)
    def put(body: ProviderOptionsUpdate, tenant_id: str | None = Query(default=None, max_length=128),
            brand_id: str | None = Query(default=None, max_length=128),
            authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _caller(store.put, svc.principal(authorization), tenant_id=tenant_id, brand_id=brand_id,
                       choice=body.choice.model_dump(), expected_version=body.expected_version)

    return r


def build_provider_selection_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/platform/provider-selections", tags=["platform"], responses=STANDARD_ERRORS)
    store = ProviderSelections(svc.db, svc.settings)

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        except AuditUnavailable:
            raise SandboxError(503, "AUDIT_UNAVAILABLE", "the audit chain is unavailable; nothing was changed",
                               retryable=True) from None
        except DBAPIError as e:
            state = getattr(getattr(e, "orig", None), "sqlstate", None)
            if state == "42501":
                raise SandboxError(403, "RLS_DENIED", "the database refused this change") from None
            if state == "23505":
                raise SandboxError(409, "SELECTION_EXISTS", "an active selection already covers exactly this case; edit "
                                   "or retire it") from None
            if state in ("23514", "23503"):
                raise SandboxError(409, "CONSTRAINT_VIOLATION", db_message(e)) from None
            raise

    @r.get("", response_model=ProviderSelectionList)
    def list_selections(tenant_id: str | None = Query(default=None, max_length=128), include_retired: bool = False,
                        authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(store.list, svc.principal(authorization), tenant_id=tenant_id, include_retired=include_retired)

    @r.get("/preview", response_model=ProviderSelectionPreview)
    def preview(tenant_id: str = Query(min_length=1, max_length=128), brand_id: str = Query(min_length=1, max_length=128),
                automation_id: str | None = Query(default=None, max_length=128),
                language: str | None = Query(default=None, pattern=r"^[a-z]{2}$"),
                content_type: str | None = Query(default=None, pattern=r"^[a-z][a-z0-9_]{1,39}$"),
                seconds: int | None = Query(default=None, ge=1, le=86_400),
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        call(require_platform_admin, svc.principal(authorization))
        sel, problem = store.resolve(tenant_id, brand_id, automation_id, language=language, content_type=content_type,
                                     seconds=seconds)
        return {**sel.model_dump(mode="json", exclude={"source"}), "decided_by": list(sel.source), "problem": problem,
                "note": "This is the configured choice. A paid request still needs its activation, budget and consent; "
                        "a test run always uses the simulated provider."}

    @r.post("", response_model=ProviderSelectionOut, status_code=201)
    def create(body: ProviderSelectionCreate, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        d = body.model_dump(exclude={"selection"})
        return call(store.create, svc.principal(authorization), selection=body.selection.model_dump(exclude_none=True), **d)

    @r.patch("/{rule_id}", response_model=ProviderSelectionOut)
    def update(rule_id: str, body: ProviderSelectionUpdate, authorization: str | None = Header(default=None)
               ) -> dict[str, Any]:
        return call(store.update, svc.principal(authorization), rule_id, expected_version=body.expected_version,
                    name=body.name, reason=body.reason,
                    selection=body.selection.model_dump(exclude_none=True) if body.selection else None)

    @r.post("/{rule_id}/retire", response_model=ProviderSelectionOut)
    def retire(rule_id: str, body: ProviderSelectionRetire, authorization: str | None = Header(default=None)
               ) -> dict[str, Any]:
        return call(store.update, svc.principal(authorization), rule_id, expected_version=body.expected_version,
                    reason=body.reason, retire=True)

    @r.get("/{rule_id}/history", response_model=ProviderSelectionHistory)
    def history(rule_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(store.history, svc.principal(authorization), rule_id)

    return r


__all__ = ["build_provider_options_router", "build_provider_selection_router"]
