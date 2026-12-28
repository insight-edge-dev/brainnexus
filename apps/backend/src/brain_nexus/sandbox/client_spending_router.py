"""/sandbox/v1/client-spending: a client's money for real AI content, and its paid starts (Mission 45, PROPOSED ADR-0076;
beyond RC4; sandbox, pre-T00). The rules are in ``media.client_spending``; the database holds the money (migration 0062).

* ``GET  ""``              budgets and standing approvals of one client, what is used, and what keeps real content closed
* ``POST /budgets``        a named approver allows one provider so much a day, week or month
* ``POST /standing``       a named approver allows one automation one total until a date
* ``POST /{seq}/end``      stop one of them at once
* ``POST /offer``          what a piece may cost at most and what is missing; nothing is started
* ``POST /runs``           start the piece for the confirmed amount (``Idempotency-Key`` required)

Everything is off by default. No route here orders anything from a provider: the generation worker does, order by order, and
the gateway asks the database each time.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain.production_b9c import (
    DesignAsk,
    Pipeline,
    ProductionCoordinator,
    ProductionError,
    ProductionRunCreate,
    ProductionRunOut,
    StudioRun,
)
from brain_nexus.agents.central_brain.production_b9c_dispatch import forwarded_headers
from brain_nexus.agents.central_brain.production_b9c_router import told
from brain_nexus.core.audit import AuditUnavailable
from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import AnswerTimestamp
from brain_nexus.media.client_spending import ClientSpending
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.service import SandboxError

ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"
CODE = Field(default=None, max_length=40, description="the code from ./dev.sh paid-starts code; not needed on a server")
Provider = Literal["openai", "elevenlabs", "heygen"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Allow(_In):
    tenant_id: str | None = Field(default=None, pattern=ID, description="the client; needed for a platform administrator only")
    max_microcredits: int = Field(ge=1)
    per_run_max_microcredits: int = Field(ge=1, description="the most one piece may cost of it")
    days: int | None = Field(default=None, ge=1, le=3660, description="after so many days it ends by itself; absent: it has no end")
    full_name: str = Field(min_length=3, max_length=120)
    reason: str = Field(min_length=3, max_length=300)
    code: str | None = CODE


class BudgetAllow(_Allow):
    provider_id: Provider
    brand_id: str | None = Field(default=None, pattern=ID, description="absent: every brand of the client")
    period: Literal["day", "week", "month"]


class StandingAllow(_Allow):
    automation_id: str = Field(pattern=ID)
    brand_id: str = Field(pattern=ID)


class ApprovalEnd(_In):
    tenant_id: str | None = Field(default=None, pattern=ID)
    reason: str = Field(min_length=3, max_length=300)


class PaidPiece(_In):
    """The piece, in the fields of a production run. Mode, providers and limits are not the caller's choice."""

    brand_id: str = Field(min_length=1, max_length=128)
    property_id: str | None = Field(default=None, max_length=128)
    pipeline: Pipeline
    topic: str | None = Field(default=None, min_length=3, max_length=200)
    planned_date: date | None = None
    slot_local: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    language: Literal["en", "hi"] | None = None
    studio: StudioRun | None = None
    design: DesignAsk | None = None
    text_only: bool = Field(default=False, description="a WhatsApp update of words only: no picture is ordered. An article is always words only")

    def run(self) -> ProductionRunCreate:
        fields = self.model_dump(exclude_none=True, exclude={"confirm", "max_microcredits", "code"})
        try:
            return ProductionRunCreate.model_validate({**fields, "ai_mode": "real", "ai_scope": "script"})
        except ValueError:
            raise SandboxError(422, "VALIDATION_FAILED", f"the pipeline {self.pipeline} does not make this kind of piece") from None


class PaidStartBody(PaidPiece):
    confirm: bool = Field(description="the person has read the highest cost and wants the piece")
    max_microcredits: int = Field(ge=1, description="exactly the highest cost that was shown")
    code: str | None = CODE


class SpendingMissing(BaseModel):
    code: str
    provider_id: str | None
    detail: str
    who: str = Field(description="who can give what is missing")


class SpendingApproval(BaseModel):
    seq: int
    brand_id: str | None
    provider_id: str | None
    automation_id: str | None
    automation_name: str | None = None
    period: Literal["day", "week", "month", "total"] | None
    max_microcredits: int | None
    per_run_max_microcredits: int | None
    human_name: str
    human_role: str
    reason: str
    expires_at: AnswerTimestamp | None
    created_at: AnswerTimestamp
    state: Literal["in_force", "used_up", "expired", "prices_changed", "ended"]
    spent_microcredits: int
    reserved_microcredits: int = Field(description="ordered, the bill is not in yet")
    unclear_microcredits: int = Field(description="may have been charged; nobody knows yet")
    held_microcredits: int = Field(description="set aside for pieces that are being made")
    left_microcredits: int


class ClientPaidRun(BaseModel):
    execution_id: str
    brand_id: str
    topic: str | None
    origin: Literal["PERSON", "AUTOMATION"]
    started_by: str = Field(description="the person who answers for the orders of this run")
    max_microcredits: int
    reserved_microcredits: int
    created_at: AnswerTimestamp
    ended_at: AnswerTimestamp | None


class OwnerLimits(BaseModel):
    by_provider: dict[Provider, int] = Field(description="microcredits")
    total_microcredits: int
    note: str


class SpendingAutomation(BaseModel):
    automation_id: str
    name: str


class SpendingInForce(BaseModel):
    budget: bool
    standing: int


class ClientSpendingOut(BaseModel):
    tenant_id: str
    open: bool = Field(description="real content for clients is switched on here")
    closed_because: SpendingMissing | None
    may_approve: bool
    code_needed: bool
    command: str | None = Field(description="where the person gets the code")
    budgets: list[SpendingApproval]
    standing: list[SpendingApproval]
    runs: list[ClientPaidRun]
    automations: list[SpendingAutomation]
    owner_limits: OwnerLimits | None
    in_force: SpendingInForce | None = Field(default=None, description="instead of every amount, for somebody who approves no spending")


class OfferProvider(BaseModel):
    provider_id: str
    max_microcredits: int
    max_usd: str


class PaidOffer(BaseModel):
    possible: bool
    missing: list[SpendingMissing]
    format: str
    max_microcredits: int | None = Field(description="empty for somebody of the client who may not start the piece")
    max_usd: str | None
    by_provider: list[OfferProvider] = Field(description="empty for the people of a client")
    code_needed: bool
    command: str | None


def call(fn: Any, *a: Any, **kw: Any) -> Any:
    """The refusals of ``ClientSpending`` as answers of this API."""
    try:
        return fn(*a, **kw)
    except ClientError as e:
        raise SandboxError(e.status, e.code, e.message, details=e.details) from None
    except ProductionError as e:
        raise SandboxError(e.status, e.code, e.message) from None
    except AuditUnavailable:
        raise SandboxError(503, "AUDIT_UNAVAILABLE", "the audit chain is unavailable; nothing was changed",
                           retryable=True) from None
    except DBAPIError as e:
        state = getattr(getattr(e, "orig", None), "sqlstate", None)
        if state in ("42501", "23514", "23503"):
            raise SandboxError(409, "CLIENT_LIMIT_INVALID", "the database refused this record") from None
        raise


def build_client_spending_router(svc: Any, spending: ClientSpending | None = None) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/client-spending", tags=["client-spending"], responses=STANDARD_ERRORS)
    money = spending or ClientSpending(svc)

    @r.get("", response_model=ClientSpendingOut)
    def overview(tenant_id: str | None = Query(default=None, max_length=128), authorization: str | None = Header(default=None)):
        return call(money.overview, svc.principal(authorization), tenant_id)

    @r.post("/budgets", status_code=201, response_model=SpendingApproval)
    def allow_budget(body: BudgetAllow, authorization: str | None = Header(default=None)):
        return call(money.allow, svc.principal(authorization), **body.model_dump())

    @r.post("/standing", status_code=201, response_model=SpendingApproval)
    def allow_standing(body: StandingAllow, authorization: str | None = Header(default=None)):
        return call(money.allow, svc.principal(authorization), period="total", **body.model_dump())

    @r.post("/{seq}/end", response_model=SpendingApproval)
    def end(seq: int, body: ApprovalEnd, authorization: str | None = Header(default=None)):
        return call(money.end, svc.principal(authorization), body.tenant_id, seq, reason=body.reason)

    @r.post("/offer", response_model=PaidOffer)
    def offer(body: PaidPiece, authorization: str | None = Header(default=None)):
        return call(money.offer, svc.principal(authorization), body.run())

    @r.post("/runs", status_code=202, response_model=ProductionRunOut)
    def start(body: PaidStartBody, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        key = (request.headers.get("Idempotency-Key") or "").strip()
        if not key or len(key) > 160:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        svc.require_client_executable(p.scope.tenant_id)
        co = ProductionCoordinator(svc, request.app, forwarded_headers(request.headers))
        created, view = call(money.start, p, body.run(), co, f"paid:{key}",
                             getattr(request.state, "correlation_id", "missing-correlation-id"),
                             max_microcredits=body.max_microcredits, confirm=body.confirm, code=body.code)
        return JSONResponse(status_code=202 if created else 200,
                            content=ProductionRunOut.model_validate(told(p, view)).model_dump(mode="json"))

    return r


__all__ = ["PaidOffer", "build_client_spending_router", "call"]
