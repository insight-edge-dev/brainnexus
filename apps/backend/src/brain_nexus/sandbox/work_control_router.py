"""``/sandbox/v1/work/stops``: stop all clients, one client or one brand, and end the stop (Mission 45, T15/T44).

Only a human platform administrator stops or resumes. Everyone signed in reads the stops that concern them, a client
without the reason and the name behind it (``core.work_control``).
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.work_control import WorkStops
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call

ID = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$"
Level = Literal["global", "tenant", "brand"]


class StopIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: Level
    tenant_id: str | None = Field(default=None, pattern=ID)
    brand_id: str | None = Field(default=None, pattern=ID)
    reason: str = Field(min_length=5, max_length=500)
    client_message: str | None = Field(default=None, min_length=3, max_length=300, description="what the client may read")
    confirm: str = Field(max_length=128, description="ALL, or the id of the client or brand that is stopped")


class StopEndIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=5, max_length=500)


class StopAffected(BaseModel):
    running: int = Field(description="runs in progress: they finish the step they are in, then wait")
    waiting: int
    schedules: int = Field(description="active schedules: their slots are skipped during a stop")
    publications: int


class StopPreview(BaseModel):
    level: Level
    tenant_id: str | None
    brand_id: str | None
    affected: StopAffected


class WorkStop(BaseModel):
    pause_id: str
    level: Literal["global", "tenant", "brand", "platform", "provider"]
    key: str
    tenant_id: str
    client_name: str | None
    brand_id: str | None
    brand_name: str | None
    reason: str | None = Field(description="only for the platform administrator")
    client_message: str | None
    ref: str | None = Field(description="incident:<id> when an incident holds this stop")
    paused_by: str | None
    paused_at: str
    resumed_by: str | None
    resumed_at: str | None
    resume_reason: str | None
    may_end: bool
    affected: StopAffected | None = None


class ServerStop(BaseModel):
    level: str
    key: str


class WorkStopList(BaseModel):
    active: list[WorkStop]
    recent: list[WorkStop]
    on_the_server: list[ServerStop] = Field(description="stopped on the server; only the server starts these again")
    may_stop: bool


class HandedBack(BaseModel):
    runs: int
    decided: int
    productions: int


class StopEnded(BaseModel):
    pause_id: str
    resumed_at: str
    handed_back: HandedBack


def build_work_control_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/work/stops", tags=["work control"], responses=STANDARD_ERRORS)
    store = WorkStops(svc.db, svc.settings)

    @r.get("", response_model=WorkStopList)
    def stops(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.list, svc.principal(authorization, client_ok=True))

    @r.get("/preview", response_model=StopPreview)
    def preview(level: Level, tenant_id: str | None = Query(default=None, pattern=ID),
                brand_id: str | None = Query(default=None, pattern=ID),
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.preview, svc.principal(authorization), level, tenant_id, brand_id)

    @r.post("", response_model=WorkStop, status_code=201)
    def begin(body: StopIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.begin, svc.principal(authorization), **body.model_dump())

    @r.post("/{pause_id}/end", response_model=StopEnded)
    def end(pause_id: str, body: StopEndIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.end, svc.principal(authorization), pause_id, body.reason)

    return r


__all__ = ["build_work_control_router"]
