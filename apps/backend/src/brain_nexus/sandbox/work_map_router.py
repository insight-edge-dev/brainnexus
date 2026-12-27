"""``/sandbox/v1/work/map``, ``/holds`` and ``/timeline``: where all work is, what waits for a person, and what happened
(Mission 45, T44/T45). Rules: ``core.work_map``, ``core.work_holds`` and ``core.work_timeline``."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, Field

from brain_nexus.core.agency_figures import figures
from brain_nexus.core.work_holds import holds
from brain_nexus.core.work_map import WorkMap
from brain_nexus.core.work_timeline import timeline
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call
from brain_nexus.sandbox.piece_control_router import WorkAssignment
from brain_nexus.sandbox.work_control_router import ID

Level = Literal["agency", "subject", "client", "brand", "property", "platform", "role", "automation", "piece"]
State = Literal["stopped", "wrong", "unknown", "person", "decision", "working", "ok", "empty"]


class MapStep(BaseModel):
    level: Level
    id: str = Field(description="'-' where nothing is recorded for this level")
    label: str


class MapCounts(BaseModel):
    working: int
    silent: int = Field(description="in the making, but without news for 30 minutes")
    decision: int
    person: int
    wrong: int
    approved: int
    scheduled: int
    published: int
    ended: int


class MapNode(BaseModel):
    level: Level
    id: str
    label: str
    state: State
    counts: MapCounts
    last_news: str | None
    status: str | None = None
    standing: Literal["suspended", "archived"] | None = Field(
        default=None, description="a client that takes no part now: nothing starts for it and it is not counted above")


class MapPlatform(MapNode):
    accounts: int | None = Field(description="connected or planned accounts; null: not counted on this level")


class MapAdvice(BaseModel):
    headline: str
    text: str
    may_go_on: bool


class MapStop(BaseModel):
    message: str
    level: str


class MapPlan(BaseModel):
    brand_id: str
    brand_name: str
    planned: int | None = Field(description="planned pieces this month; null: nothing is planned")
    proposed: int
    approved: int
    staged: int
    live: int
    accepted: int


class MapMoney(BaseModel):
    estimated_microcredits: int | None
    runs: int
    runs_without_estimate: int
    used_microcredits: int | None
    real_requests: int
    requests_without_cost: int


class MapBasis(BaseModel):
    key: Literal["search", "relations", "links", "channels", "rules"]
    label: str
    state: Literal["good", "attention", "unknown"] = Field(description="unknown: not recorded, not checked lately or only a stand-in")
    text: str
    at: str | None = Field(description="how old the oldest or newest record behind it is; null: there is none")
    link: str | None


class MapPieceStep(BaseModel):
    key: str
    label: str
    status: str
    reason: str
    at: str | None


class MapRequest(BaseModel):
    what: str | None
    provider: str
    model: str | None
    state: str
    at: str | None
    note: str | None
    real: bool
    cost_microcredits: int | None
    reserved_microcredits: int | None


class MapPerson(BaseModel):
    part: str
    who: str


class MapPiece(BaseModel):
    content_id: str
    status: str
    status_label: str
    reason: str
    required_action: str | None
    version: int
    broken: str | None = Field(description="the stored steps contradict each other; nothing about the piece is then taken as known")
    approval_id: str | None
    steps: list[MapPieceStep]
    requests: list[MapRequest] | None = Field(description="null: not shown to a client account")
    costs_visible: bool
    people: list[MapPerson] | None = Field(description="who has to do with it now; null: not shown to a client account")
    execution: str | None


class MapAlert(BaseModel):
    kind: Literal["alert", "incident"]
    ref: str
    tenant_id: str
    client_name: str | None
    brand_id: str | None = Field(description="null: it concerns the whole client")
    title: str
    detail: str
    action: str
    severity: Literal["info", "warning", "critical"]
    link: str | None
    state: Literal["open", "repaired"] = Field(description="repaired: a second person has not confirmed it yet")
    at: str
    seen: bool = Field(description="somebody has seen it; it is still open")


class MapAlerts(BaseModel):
    total: int
    serious: int
    items: list[MapAlert] = Field(description="the worst and newest first, not all")


class MapReached(BaseModel):
    how: Literal["reported", "by_hand", "practice"] = Field(description="by the website, by a person, or practice; never added up")
    visits: int
    results: int


class MapStream(BaseModel):
    key: str
    label: str
    meaning: str
    found: int = Field(description="different opportunities of this kind in the research that is read")
    open: int = Field(description="those that have not run out")
    practice: int = Field(description="those that come from test material")
    pieces: int = Field(description="pieces about the same subject")
    published: int
    figures: list[MapReached] | None = Field(description="null: no source has reported any, see why")
    why: str | None


class WorkMapOut(BaseModel):
    path: list[MapStep]
    level: Level
    state: State
    advice: MapAdvice
    stop: MapStop | None
    alerts: MapAlerts | None = Field(description="open alerts and unfinished incidents of this place; null: not shown to a client account")
    counts: MapCounts
    last_news: str | None
    read_at: str
    complete: bool = Field(description="false: the list of a client is still being built")
    below: Level | None
    children: list[MapNode]
    platforms: list[MapPlatform]
    plan: list[MapPlan] | None
    money: MapMoney | None
    basis: list[MapBasis] | None = Field(description="what the work of this client or brand stands on; null: not shown here")
    piece: MapPiece | None
    subjects: list[MapNode] | None = Field(description="the work of all clients by the main subject of the brand; null: only for all clients")
    streams: list[MapStream] | None = Field(description="the twelve kinds of demand; null: not counted on this level or not shown to a client account")


class AgencyFigure(BaseModel):
    key: str
    label: str
    meaning: str = Field(description="what exactly is counted")
    value: int | None = Field(description="null: it could not be counted completely yet")
    href: str = Field(description="where the counted records are")
    needs_somebody: bool


class AgencyFigures(BaseModel):
    read_at: str
    clients: int
    complete: bool
    figures: list[AgencyFigure]


class HoldOut(BaseModel):
    content_id: str
    tenant_id: str
    client_name: str | None
    brand_id: str | None
    brand_name: str | None
    title: str
    status: str
    label: str
    reason: str
    required_action: str | None
    since: str | None
    hours: int
    assignment: WorkAssignment | None


class HoldList(BaseModel):
    items: list[HoldOut]
    total: int
    complete: bool


class WorkEvent(BaseModel):
    at: str
    part: Literal["alert", "incident", "stop", "piece", "given"]
    event: str
    actor: str
    by_program: bool = Field(description="written by a program, not by a person")
    ref: str
    tenant_id: str
    client_name: str | None
    brand_id: str | None
    title: str
    severity: Literal["info", "warning", "critical"]
    note: str
    link: str | None


class WorkTimelineOut(BaseModel):
    items: list[WorkEvent]
    more: bool = Field(description="true: there are older entries in this period that are not listed")
    days: int
    read_at: str


def build_work_map_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/work", tags=["work control"], responses=STANDARD_ERRORS)
    m = WorkMap(svc.db, svc.settings)

    @r.get("/map", response_model=WorkMapOut)
    def work_map(tenant_id: str | None = Query(default=None, pattern=ID), brand_id: str | None = Query(default=None, max_length=128),
                 property_id: str | None = Query(default=None, max_length=128), platform: str | None = Query(default=None, max_length=64),
                 automation_id: str | None = Query(default=None, max_length=64), content_id: str | None = Query(default=None, max_length=64),
                 role: str | None = Query(default=None, max_length=16), subject: str | None = Query(default=None, max_length=64),
                 authorization: str | None = Header(default=None)):
        return _call(m.read, svc.principal(authorization, client_ok=True), tenant_id=tenant_id, brand_id=brand_id,
                     property_id=property_id, platform=platform, automation_id=automation_id, content_id=content_id, role=role, subject=subject)

    @r.get("/figures", response_model=AgencyFigures)
    def agency_figures(authorization: str | None = Header(default=None)):
        return _call(figures, svc.db, svc.settings, svc.principal(authorization))

    @r.get("/holds", response_model=HoldList)
    def on_hold(tenant_id: str | None = Query(default=None, pattern=ID), brand_id: str | None = Query(default=None, pattern=ID),
                authorization: str | None = Header(default=None)):
        return _call(holds, svc.db, svc.settings, svc.principal(authorization), tenant_id, brand_id)

    @r.get("/timeline", response_model=WorkTimelineOut)
    def happened(days: int = Query(default=7, ge=1, le=30), tenant_id: str | None = Query(default=None, pattern=ID),
                 authorization: str | None = Header(default=None)):
        return _call(timeline, svc.db, svc.settings, svc.principal(authorization), days, tenant_id)

    return r


__all__ = ["build_work_map_router"]
