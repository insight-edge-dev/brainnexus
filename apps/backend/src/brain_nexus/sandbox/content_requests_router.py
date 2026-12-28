"""``/sandbox/v1/content/requests``: a client asks for content, its editors accept or decline (Mission 43; beyond RC4).

* ``GET  /content/requests``               the requests in the caller's scope with counts per state
* ``POST /content/requests``               ask for a piece of content (any person of the client except a viewer)
* ``POST /content/requests/from-signal``   ask for a piece made from one approved observation (Mission 45)
* ``POST /content/requests/{id}/accept``   start one production run, or one run of the named automation (publisher,
                                           brand editor); simulated and free unless ``paid`` confirms the highest cost
* ``POST /content/requests/{id}/offer``    what the piece costs at most when real providers make it; orders nothing
* ``POST /content/requests/{id}/decline``  decline with a reason (publisher, brand editor)
* ``POST /content/requests/{id}/cancel``   withdraw an unanswered request (the person who asked)

Rules and scope: ``core.content_requests``. Nothing here approves, schedules or publishes.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError
from brain_nexus.core.content_items import ContentCenter
from brain_nexus.core.content_requests import ContentRequests, StartAutomation
from brain_nexus.media.client_spending import ClientSpending
from brain_nexus.sandbox.client_spending_router import PaidOffer
from brain_nexus.sandbox.client_spending_router import call as paid_call
from brain_nexus.sandbox.content_router import ContentPaidVersion

RequestState = Literal["SUBMITTED", "ACCEPTED", "DECLINED", "CANCELLED"]
RequestFormat = Literal["whatsapp", "shorts", "longform", "static", "carousel"]


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ClientContentRequestIn(_In):
    brand_id: str | None = Field(default=None, min_length=1, max_length=128)
    topic: str = Field(min_length=3, max_length=200)
    details: str | None = Field(default=None, min_length=1, max_length=4000)
    format: RequestFormat
    wanted_by: date | None = None
    language: str | None = Field(default=None, pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")


class ContentRequestFromSignal(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    run_id: UUID
    signal_id: str = Field(min_length=1, max_length=80)
    format: RequestFormat = Field(default="whatsapp", description="of an answer; a news update is always a text for the channel")


class ClientContentRequestAccept(_In):
    """Without an automation the request becomes one ordinary production run."""

    automation_id: UUID | None = None
    # Mission 45: a production costs nothing unless a person confirms exactly the highest cost that was shown
    paid: ContentPaidVersion | None = None

    @model_validator(mode="after")
    def _one_way(self) -> ClientContentRequestAccept:
        if self.paid is not None and self.automation_id is not None:
            raise ValueError("an automation spends under its own standing approval; confirm a price for one production only")
        return self


class ClientContentRequestDecline(_In):
    reason: str = Field(min_length=3, max_length=1000)


class RequestSignal(_Out):
    make: Literal["update", "answer"]
    expires_at: str
    in_force: bool


class ClientContentRequest(_Out):
    request_id: str
    tenant_id: str
    client_name: str | None
    brand_id: str
    brand_name: str | None
    topic: str
    details: str | None
    format: RequestFormat
    format_label: str
    wanted_by: str | None
    language: str | None
    state: RequestState
    starting: bool  # somebody accepted it and its production is being started right now
    requested_by: str
    decided_by: str | None
    decided_at: str | None
    decision_note: str | None
    content_id: str | None
    automation_run_id: str | None
    content_status: str | None
    content_status_label: str | None
    content_status_reason: str | None
    from_signal: RequestSignal | None  # Mission 45: the approved observation it was made from
    can_accept: bool
    can_decline: bool
    can_cancel: bool
    created_at: str
    updated_at: str


class ClientContentRequestStateCount(_Out):
    state: RequestState
    count: int


class ClientContentRequestList(_Out):
    items: list[ClientContentRequest]
    total: int
    limit: int
    offset: int
    state_counts: list[ClientContentRequestStateCount]
    can_submit: bool
    can_accept_with_automation: bool


def build_content_requests_router(svc: Any, start_automation: StartAutomation | None = None) -> APIRouter:
    """``start_automation`` queues one automation run for a topic; without it only production runs can be started."""
    from brain_nexus.sandbox.multiclient_router import STANDARD_ERRORS
    from brain_nexus.sandbox.service import SandboxError

    requests = ContentRequests(ContentCenter(svc.db, svc.settings), start_automation)
    money = ClientSpending(svc)
    r = APIRouter(prefix="/sandbox/v1/content/requests", tags=["content"], responses=STANDARD_ERRORS)

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    def who(authorization: str | None) -> Principal:
        return svc.principal(authorization, client_ok=True)

    @r.get("", response_model=ClientContentRequestList)
    def listing(tenant_id: str | None = None, brand_id: str | None = None, state: RequestState | None = None,
                limit: int = Query(default=25, ge=1, le=100), offset: int = Query(default=0, ge=0, le=100_000),
                authorization: str | None = Header(default=None)):
        return call(requests.list, who(authorization), tenant_id=tenant_id, brand_id=brand_id, state=state,
                    limit=limit, offset=offset)

    @r.post("", response_model=ClientContentRequest, status_code=201)
    def submit(body: ClientContentRequestIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        key = (request.headers.get("Idempotency-Key") or "").strip()
        if not key or len(key) > 200:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        created, view = call(requests.submit, p, brand_id=body.brand_id, topic=body.topic, details=body.details,
                             fmt=body.format, wanted_by=body.wanted_by, language=body.language, idem=key)
        return JSONResponse(status_code=201 if created else 200,
                            content=ClientContentRequest.model_validate(view).model_dump(mode="json"))

    @r.post("/from-signal", response_model=ClientContentRequest, status_code=201)
    def from_signal(body: ContentRequestFromSignal, authorization: str | None = Header(default=None)):
        """Ask for a piece made from one approved observation: a news update for the channel, or an answer to what people ask.
        Asking again answers with the request that exists."""
        from brain_nexus.agents.central_brain.signal_piece import SignalRef

        created, view = call(requests.ask_from_signal, who(authorization), brand_id=body.brand_id, fmt=body.format,
                             ref=SignalRef(run_id=body.run_id, signal_id=body.signal_id))
        return JSONResponse(status_code=201 if created else 200,
                            content=ClientContentRequest.model_validate(view).model_dump(mode="json"))

    def _run_of(row: dict[str, Any]) -> Any:
        """The production run that a request asks for: its topic, format, date, language and the words of the person who
        asked (untrusted: ``brand_voice`` follows them in wording and emphasis only)."""
        from brain_nexus.agents.central_brain import signal_piece, wording
        from brain_nexus.agents.central_brain.production_b9c import ProductionRunCreate

        wanted = row["wanted_by"]
        try:
            language = wording.of_tag(row.get("language"))
        except ValueError as e:
            raise SandboxError(409, "REQUEST_LANGUAGE_UNSUPPORTED", str(e)) from None
        ref = signal_piece.of_key(row["idempotency_key"])
        try:  # also when only the cost is asked: what the request came from is still approved and true
            made = signal_piece.for_run(svc.db, row["tenant_id"], row["brand_id"], ref) if ref is not None else None
        except signal_piece.SignalRefused as e:
            raise SandboxError(409, e.code, e.message) from None
        return ProductionRunCreate(
            brand_id=row["brand_id"], property_id=row["property_id"], pipeline=row["format"], topic=row["topic"],
            language=language, from_signal=ref, text_only=made is not None and made["make"] == "update", wishes=(row.get("details") or "")[:2000].strip() or None,
            planned_date=wanted if wanted and wanted > datetime.now(timezone.utc).date() else None)

    @r.post("/{request_id}/offer", response_model=PaidOffer)
    def offer(request_id: str, authorization: str | None = Header(default=None)):
        p = who(authorization)
        row = call(requests.waiting, p, request_id)
        svc.require_client_executable(p.scope.tenant_id)
        return paid_call(money.offer, p, _run_of(row))

    @r.post("/{request_id}/accept", response_model=ClientContentRequest)
    def accept(request_id: str, request: Request, body: ClientContentRequestAccept | None = None,
               authorization: str | None = Header(default=None)):
        from brain_nexus.agents.central_brain.production_b9c import ProductionCoordinator, ProductionError
        from brain_nexus.agents.central_brain.production_b9c_dispatch import forwarded_headers

        p = who(authorization)
        paid = body.paid if body else None

        def start(row: dict[str, Any], key: str) -> str:
            svc.require_client_executable(p.scope.tenant_id)
            create = _run_of(row)
            co = ProductionCoordinator(svc, request.app, forwarded_headers(request.headers))
            corr = getattr(request.state, "correlation_id", "missing-correlation-id")
            try:
                if paid is not None:
                    checked = paid_call(money.check, p, create, key, **paid.model_dump())
                    _, view = paid_call(checked.start, co, corr)
                else:
                    _, view = co.start(p, create, key, corr, durable=True)
            except ProductionError as e:
                raise SandboxError(e.status, e.code, e.message) from None
            return view["run_id"]

        chosen = str(body.automation_id) if body and body.automation_id else None
        return call(requests.accept, p, request_id, start, chosen)

    @r.post("/{request_id}/decline", response_model=ClientContentRequest)
    def decline(request_id: str, body: ClientContentRequestDecline, authorization: str | None = Header(default=None)):
        return call(requests.decline, who(authorization), request_id, body.reason)

    @r.post("/{request_id}/cancel", response_model=ClientContentRequest)
    def cancel(request_id: str, authorization: str | None = Header(default=None)):
        return call(requests.cancel, who(authorization), request_id)

    return r


__all__ = ["build_content_requests_router"]
