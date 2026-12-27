"""Journeys and conversions over HTTP (Mission 45). Journeys and callback sources are recorded and approved through
``/sandbox/v1/registries``; here are their events and figures.

| Method | Path | Who |
|---|---|---|
| GET | ``/sandbox/v1/conversions`` | the client's own team: figures of a period, sources, the last events |
| GET | ``/sandbox/v1/conversions/choices`` | the same: what a new journey can be made of |
| GET | ``/sandbox/v1/conversions/learning`` | the same: which piece stands out by a fixed rule, or what is missing for an answer |
| POST | ``/sandbox/v1/conversions/learning`` | a proposer of the Learning Center: one finding as a proposal; nothing is applied |
| POST | ``/sandbox/v1/conversions/events`` | a person (``publisher`` / ``brand_editor``): one event with its evidence |
| POST | ``/sandbox/v1/webhooks/conversions/{tenant_id}/{brand_id}/{source}`` | a registered source, by its signature |

A source signs ``<timestamp>.<body>`` with HMAC-SHA256: headers ``x-bn-timestamp`` (seconds) and ``x-bn-signature`` (hex). The
proxy of a server does not let ``/webhooks`` through by default.
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from brain_nexus.core import audit
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import EventStatus
from brain_nexus.memory.learning_center import LearningCenter
from brain_nexus.memory.result_learning import ResultLearning
from brain_nexus.publishing.conversions import ConversionError, Conversions
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

MAX_BODY = 4096
Kind = Literal["click", "qualified", "conversion", "reversal"]
Report = Literal["click", "qualified", "conversion", "reversal", "opt_out"]
Kept = Literal["click", "qualified", "conversion", "reversal", "opt_out", "page"]
How = Literal["reported", "by_hand", "practice"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ConversionFigures(_M):
    how: How
    clicks: int
    conversions: int
    taken_back: int
    last_at: str | None


class QualifiedVisits(_M):
    """Visits counted under one definition. Two definitions are never added."""

    how: How
    definition: str
    visits: int


class VisitDefinition(_M):
    definition: str
    label: str
    meaning: str
    recorded_at: str
    in_force: bool


class UnknownResult(_M):
    result_id: str
    recorded_via: Literal["callback", "person"]
    source: str
    reported_as: str | None
    occurred_at: str
    evidence_ref: str | None
    taken_back: bool


class UnknownResults(_M):
    """Results whose piece nobody knows. They are in no other figure."""

    reported: int
    by_hand: int
    taken_back: int
    items: list[UnknownResult]


class PageVisits(_M):
    page: str
    visits: int


class PageMove(_M):
    came_from: str
    page: str
    visits: int


class JourneyPath(_M):
    """The registered pages that visits opened after the page of the journey, as sums."""

    how: Literal["reported", "practice"]
    visits: int = Field(description="visits that went on to another registered page")
    pages: list[PageVisits]
    moves: list[PageMove]
    rare: int = Field(description="pages that too few visits opened to be listed")


class Helped(_M):
    how: How
    results: int = Field(description="results that count for another piece and came through this one before")


class HelpedBy(_M):
    how: How
    journey: str
    name: str
    results: int


class ConversionJourney(_M):
    journey: str
    name: str
    platform: str
    job_id: str
    piece: str
    destination: str
    source: str | None
    expires_on: str
    practice: bool
    stopped: str | None
    paths: list[JourneyPath]
    helped: list[Helped]
    helped_by: list[HelpedBy] = Field(description="other pieces that visits of this one's results came through before; never added to a figure")
    qualified: list[QualifiedVisits]
    figures: list[ConversionFigures]


class ConversionSource(_M):
    source: str
    provider: str
    provider_account: str
    destination: str
    key_ref: str
    key_present: bool


class ConversionEventRow(_M):
    event_id: str
    journey: str
    visit: str
    kind: Kind
    occurred_at: str
    recorded_via: Literal["callback", "person"]
    practice: bool
    evidence_ref: str | None


class EstimateBefore(_M):
    """The same rule applied to what was stored four weeks ago, beside what came since."""

    start: str
    end: str
    value: int
    low: int
    high: int
    came: int
    inside: bool


class ResultEstimate(_M):
    """An estimate, not a result (C124). Its numbers are null when there is too little to go by."""

    how: How
    state: Literal["estimated", "too_few", "too_short"]
    start: str
    end: str
    value: int | None
    low: int | None
    high: int | None
    from_start: str
    from_end: str
    results: int = Field(description="counted results it is made from")
    assumption: str
    text: str
    before: EstimateBefore | None = Field(description="null: four weeks ago there was too little for an estimate")


class ConversionReport(_M):
    brand_id: str
    start: str
    end: str
    journeys: list[ConversionJourney]
    sources: list[ConversionSource]
    definitions: list[VisitDefinition]
    unknown: UnknownResults
    opted_out: int = Field(description="visits of the period that asked not to be measured; they are in no other figure")
    events: list[ConversionEventRow]
    totals: list[ConversionFigures]
    estimates: list[ResultEstimate] = Field(description="the next four weeks, apart from every figure and never added; it does not depend on the period asked for")


class JourneyPiece(_M):
    job_id: str
    platform: str
    title: str
    practice: bool
    destinations: list[str]


class JourneySource(_M):
    source: str
    destination: str


class JourneyChoices(_M):
    pieces: list[JourneyPiece]
    destinations: list[str]
    sources: list[JourneySource]
    consents: list[str]


class ConversionEventBody(_M):
    brand_id: str | None = Field(default=None, min_length=1, max_length=120)
    journey: str | None = Field(default=None, min_length=3, max_length=60, description="empty: a result of which nobody knows the piece")
    visit: str | None = Field(default=None, min_length=8, max_length=64)
    kind: Report
    occurred_at: datetime
    evidence_ref: str = Field(min_length=3, max_length=300)
    reverses: str | None = Field(default=None, min_length=1, max_length=200)
    definition: str | None = Field(default=None, min_length=1, max_length=64, description="a qualified visit names the definition in force")


class ConversionAck(_M):
    event_id: str
    kind: Kept
    counted: bool
    duplicate: bool
    practice: bool
    origin: Literal["known", "unknown"]


class ResultProposal(_M):
    proposal_id: str
    status: str


class ResultFinding(_M):
    job_id: str
    run_id: str
    topic: str
    visits: int
    results: int
    text: str
    proposal: ResultProposal | None


class ResultGroup(_M):
    platform: str
    how: How
    pieces: int
    visits: int
    results: int
    state: Literal["too_few", "no_difference", "found"]
    text: str
    findings: list[ResultFinding]


class ResultLearningView(_M):
    brand_id: str
    groups: list[ResultGroup]
    applied_by_itself: Literal[False]
    rule: str


class ResultProposeIn(_M):
    brand_id: str = Field(min_length=1, max_length=120)
    job_id: str = Field(min_length=1, max_length=64)
    how: How
    note: str | None = Field(default=None, max_length=1000)


def build_conversions_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1", tags=["conversions"])
    store = Conversions(svc.db)
    learning = ResultLearning(LearningCenter(svc.db, svc.settings))

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ConversionError as e:
            raise SandboxError(e.status, e.code, e.message) from None

    def learned(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, str(e)) from None

    def brand_of(p: Principal, brand_id: str | None) -> str:
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": b, "t": p.scope.tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return b

    def note(tenant: str, brand: str, actor: str, key: str, status: EventStatus, detail: dict[str, Any]) -> None:
        env = audit.audit_envelope(tenant_id=tenant, brand_id=brand, property_id=None, actor_id=actor, event_type="conversion.received",
                                   task_id="n/a", correlation_id=key[:128], idempotency_key=key[:200],
                                   payload_ref=f"conversion:{key[:64]}", status=status)
        with svc.db.scoped(tenant, brand) as conn:
            audit.append(conn, svc.settings.audit_hmac_key, svc.settings.audit_key_id, env, detail)

    @r.get("/conversions", response_model=ConversionReport, dependencies=[Depends(client_scope)])
    def report(brand_id: str | None = None, start: date | None = None, end: date | None = None,
               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        last = end or datetime.now(timezone.utc).date()
        return call(store.report, p.scope.tenant_id, b, start or last - timedelta(days=29), last)

    @r.get("/conversions/choices", response_model=JourneyChoices, dependencies=[Depends(client_scope)])
    def choices(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return call(store.choices, p.scope.tenant_id, brand_of(p, brand_id))

    @r.get("/conversions/learning", response_model=ResultLearningView, dependencies=[Depends(client_scope)])
    def suggestions(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Which piece stands out by its visits and results, by a fixed rule. Nothing is written."""
        p = svc.principal(authorization)
        return learned(learning.view, p, brand_of(p, brand_id))

    @r.post("/conversions/learning", response_model=ResultProposal, dependencies=[Depends(client_scope)])
    def suggest(body: ResultProposeIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """One finding as a proposal in the Learning Center. The same piece gives one proposal, whatever became of it."""
        p = svc.principal(authorization)
        got, _new = learned(learning.propose, p, brand_id=brand_of(p, body.brand_id), job_id=body.job_id, how=body.how, note=body.note)
        return {"proposal_id": str(got["proposal_id"]), "status": got["status"]}

    @r.post("/conversions/events", response_model=ConversionAck, dependencies=[Depends(client_scope)])
    def event(body: ConversionEventBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """No key of the request is needed: the same event a second time counts nothing and says so."""
        p = svc.principal(authorization)
        b = brand_of(p, body.brand_id)
        out = call(store.record, p, b, **body.model_dump(exclude={"brand_id"}))
        note(p.scope.tenant_id, b, p.actor_id, f"conversion:{out['event_id']}",
             EventStatus.duplicate if out["duplicate"] else EventStatus.accepted, {"via": "person", **out})
        return out

    def _receive(tenant: str, brand: str, source: str, raw: bytes, h: dict[str, str | None]) -> dict[str, Any]:
        with svc.db.scoped(tenant, brand) as conn:
            known = conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"), {"b": brand, "t": tenant}).first()
        digest = hashlib.sha256(raw).hexdigest()
        try:
            out = store.receive(tenant, brand, source, raw, h["timestamp"], h["signature"])
        except ConversionError as e:
            if known is not None:
                note(tenant, brand, "source:unverified" if e.status == 401 else f"source:{source}", f"conversion:{digest[:40]}",
                     EventStatus.rejected, {"via": "callback", "source": source, "code": e.code, "body_sha256": digest})
            raise SandboxError(e.status, e.code, e.message) from None
        note(tenant, brand, f"source:{source}", f"conversion:{out['event_id']}",
             EventStatus.duplicate if out["duplicate"] else EventStatus.accepted, {"via": "callback", "source": source, **out})
        return out

    @r.post("/webhooks/conversions/{tenant_id}/{brand_id}/{source}", response_model=ConversionAck,
            responses={401: {"description": "unknown source or signature (nothing is recorded)"},
                       409: {"description": "the event does not fit the registered journey"},
                       413: {"description": "body too large"}, 503: {"description": "no key on this server"}})
    async def callback(tenant_id: str, brand_id: str, source: str, request: Request) -> dict[str, Any]:
        if max(len(tenant_id), len(brand_id), len(source)) > 120:
            raise SandboxError(401, "CALLBACK_NOT_ACCEPTED", "unknown source, or the signature does not fit")
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_BODY:
                raise SandboxError(413, "CALLBACK_TOO_LARGE", "an event is at most 4096 bytes")
        h = {"timestamp": request.headers.get("x-bn-timestamp"), "signature": request.headers.get("x-bn-signature")}
        return await run_in_threadpool(_receive, tenant_id, brand_id, source, raw, h)

    return r


__all__ = ["ConversionReport", "JourneyChoices", "build_conversions_router"]
