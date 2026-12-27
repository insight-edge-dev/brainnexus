"""``GET /sandbox/v1/command-overview``, ``GET /sandbox/v1/universe`` and ``GET /sandbox/v1/activity`` (Mission 45; PROPOSED beyond RC4; reads only)."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.intelligence_ops_router import guarded


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class MadeFigure(_Out):
    value: int
    before: int
    series: list[int]
    series_before: list[int]
    test_fixture: int


class HealthFigure(_Out):
    """Of the pieces of the period that ended or wait for a person: the share that did not fail and was not stopped."""

    value: float | None
    before: float | None
    good: int
    ended: int


class ReachFigure(_Out):
    value: int | None
    before: int | None
    reason: str


class RightNow(_Out):
    running: int
    silent: int
    stuck: int
    waiting: int
    scheduled: int
    manual: int


class ChannelNow(_Out):
    platform: Literal["youtube", "instagram", "x", "whatsapp", "telegram", "google"]
    accounts: int
    active: int
    stuck: int
    made: int


class BrandNow(_Out):
    tenant_id: str
    client_name: str | None
    brand_id: str
    brand_name: str
    made: int
    health: float | None
    ended: int
    running: int
    stuck: int
    waiting: int
    manual_by: str | None
    last_change_at: str | None


class WaitingDecision(_Out):
    content_id: str
    title: str
    status: str
    tenant_id: str
    client_name: str | None
    brand_id: str | None
    brand_name: str | None
    level: Literal["high", "normal"]
    since: str | None
    test_fixture: bool
    may_decide: bool = Field(description="it waits for an approval and the caller may give it")


class Deciding(_Out):
    """Who may decide about the pieces that wait for an approval."""

    may_decide: bool = Field(description="the caller's account may decide; never about a piece they made themselves")
    roles: list[str] = Field(description="the roles that may decide")
    people: int | None = Field(description="people of the client's team with one of these roles; null: not told here")


class CommandOverviewOut(_Out):
    days: int
    from_: str = Field(alias="from")
    to: str
    bucket: Literal["hour", "day"]
    buckets: list[str]
    made: MadeFigure
    health: HealthFigure
    reach: ReachFigure
    now: RightNow
    oldest_waiting_at: str | None
    channels: list[ChannelNow]
    brands: list[BrandNow]
    brands_total: int
    decisions: list[WaitingDecision]
    decisions_total: int
    deciding: Deciding
    truncated: bool
    clients: int


class Place(_Out):
    """Where the view stands: everything, a client, a brand or a channel. A channel's name is the page's own word."""

    kind: Literal["all", "client", "brand", "channel"]
    id: str | None
    name: str | None


class UniversePart(_Out):
    kind: Literal["client", "brand", "channel", "piece"]
    id: str
    tenant_id: str
    name: str | None
    status: str | None
    status_label: str | None
    at: str | None
    test_fixture: bool
    made: int
    running: int
    stuck: int
    waiting: int
    accounts: int | None = Field(description="connected or prepared accounts of a channel; null where it has no meaning")


class UniverseOut(_Out):
    level: Literal["client", "brand", "channel", "piece"]
    days: int
    path: list[Place]
    parts: list[UniversePart]
    total: int
    truncated: bool


class ActivityEntry(_Out):
    seq: int
    tenant_id: str
    client_name: str
    action: str
    actor_id: str | None
    actor_name: str | None
    brand_id: str | None
    subject: str | None
    at: str


class ActivityPerson(_Out):
    actor_id: str
    name: str | None  # as the client's team list names the person; none for programs and people outside it


class ActivityList(_Out):
    items: list[ActivityEntry]
    total: int
    people: list[ActivityPerson]
    days: int


def build_overview_router(svc: Any) -> APIRouter:
    from brain_nexus.core.command_overview import CommandOverview
    from brain_nexus.core.content_items import ContentCenter

    r = APIRouter(prefix="/sandbox/v1", tags=["overview"], responses=STANDARD_ERRORS)

    def service() -> CommandOverview:
        return CommandOverview(ContentCenter(svc.db, svc.settings))

    @r.get("/command-overview", response_model=CommandOverviewOut)
    def command_overview(days: int = Query(default=7), tenant_id: str | None = Query(default=None, max_length=63),
                         brand_id: str | None = Query(default=None, max_length=128),
                         authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return guarded(service().read, svc.principal(authorization, client_ok=True), days=days, tenant_id=tenant_id,
                       brand_id=brand_id)

    @r.get("/universe", response_model=UniverseOut)
    def universe(days: int = Query(default=7), tenant_id: str | None = Query(default=None, max_length=63),
                 brand_id: str | None = Query(default=None, max_length=128), channel: str | None = Query(default=None, max_length=32),
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return guarded(service().universe, svc.principal(authorization, client_ok=True), days=days, tenant_id=tenant_id,
                       brand_id=brand_id, channel=channel)

    @r.get("/activity", response_model=ActivityList)
    def activity(tenant_id: str | None = Query(default=None, max_length=63), actor: str | None = Query(default=None, max_length=128),
                 days: int = Query(default=30), limit: int = Query(default=50, ge=1, le=100),
                 offset: int = Query(default=0, ge=0, le=2000), technical: bool = Query(default=False),
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return guarded(service().activity, svc.principal(authorization, client_ok=True), tenant_id=tenant_id, actor=actor,
                       days=days, limit=limit, offset=offset, technical=technical)

    return r


__all__ = ["build_overview_router"]
