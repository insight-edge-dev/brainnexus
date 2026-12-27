"""What a brand plans with (Mission 45). Rules live in ``memory.brand_planning``.

``GET  /planning``                         events, search words and seasons of a brand, with who wrote and who approved each
``GET  /planning/seasons?subject=``        all year, seasonal or not known, for the subjects asked (a client may read it)
``POST /planning/entries``                 write one, with its source
``POST /planning/seasons/from-figures``    work a season out from at least twelve months of figures; it waits for a person
``POST /planning/entries/{id}/decision``   approve or refuse (another person), or withdraw
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from brain_nexus.core.clients import ClientError
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.service import SandboxError

Kind = Literal["event", "word", "season"]
Intent = Literal["learn", "compare", "do", "find"]
Place = Literal["title", "description", "words", "article", "tags"]
DAY = r"^(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$"


class PlanningDate(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    start: str = Field(alias="from")
    end: str = Field(alias="to")


class PlanningMonth(BaseModel):
    month: str = Field(description="year and month, 2026-01")
    views: float = Field(description="views per day and video")


class PlanningFigures(BaseModel):
    months: list[PlanningMonth]
    videos: int
    asked_by: str


class PlanningEntry(BaseModel):
    entry_id: str
    kind: Kind
    kind_label: str
    title: str
    language: str
    dates: list[PlanningDate]
    lead_days: int | None = Field(default=None, description="so many days before the event its subjects are preferred")
    all_year: bool | None = None
    from_day: str | None = Field(default=None, description="MM-DD, of a season")
    to_day: str | None = None
    intent: Intent | None = Field(default=None, description="what people want with a search word")
    place: Place | None = Field(default=None, description="the part of a piece a search word is meant for")
    source: str
    remark: str | None = None
    basis: Literal["person", "figures"]
    figures: PlanningFigures | None = None
    state: Literal["waiting", "approved", "rejected", "withdrawn"]
    now: bool = Field(description="counts for the choice of a topic today")
    own: bool = Field(description="written by the reader, who cannot approve it")
    created_by: str
    created_at: str
    decided_by: str | None = None
    decided_at: str | None = None
    note: str | None = None


class PlanningList(BaseModel):
    tenant_id: str
    brand_id: str
    items: list[PlanningEntry]
    can_write: bool
    can_approve: bool


class SubjectSeason(BaseModel):
    subject: str
    state: Literal["all_year", "seasonal", "not_known"]
    from_day: str | None = Field(default=None, description="MM-DD; the season may run over the new year")
    to_day: str | None = None
    in_season: bool | None = None
    text: str
    source: str | None = None
    basis: Literal["person", "figures"] | None = None
    confirmed_by: str | None = None
    confirmed_at: str | None = None
    waiting: bool = Field(description="an entry exists that nobody confirmed yet")


class SubjectSeasonList(BaseModel):
    brand_id: str
    items: list[SubjectSeason]


class _Brand(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    tenant_id: str | None = Field(default=None, max_length=63)
    brand_id: str = Field(min_length=1, max_length=128)


class PlanningDateIn(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    start: date = Field(alias="from")
    end: date = Field(alias="to")


class PlanningSeasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    all_year: bool
    from_day: str | None = Field(default=None, pattern=DAY)
    to_day: str | None = Field(default=None, pattern=DAY)

    @model_validator(mode="after")
    def _one_of_them(self) -> PlanningSeasonIn:
        if self.all_year == (self.from_day is not None) or (self.from_day is None) != (self.to_day is None):
            raise ValueError("say all year, or from which day to which day")
        return self


class PlanningEntryIn(_Brand):
    kind: Kind
    title: str = Field(min_length=2, max_length=120)
    language: str = Field(default="en", pattern=r"^[a-z]{2,3}$")
    dates: list[PlanningDateIn] = Field(default=[], max_length=12)
    lead_days: int | None = Field(default=None, ge=0, le=120)
    season: PlanningSeasonIn | None = None
    intent: Intent | None = Field(default=None, description="needed for a search word")
    place: Place | None = Field(default=None, description="needed for a search word")
    source: str = Field(min_length=5, max_length=500, description="where the person knows it from")
    remark: str | None = Field(default=None, max_length=500)


class PlanningFiguresIn(_Brand):
    title: str = Field(min_length=2, max_length=120, description="the subject")
    language: str = Field(default="en", pattern=r"^[a-z]{2,3}$")


class PlanningDecisionIn(_Brand):
    decision: Literal["approved", "rejected", "withdrawn"]
    note: str = Field(min_length=3, max_length=500)


def build_planning_router(svc: Any) -> APIRouter:
    from brain_nexus.memory.brand_planning import BrandPlanning
    from brain_nexus.memory.learning_center import LearningCenter

    r = APIRouter(prefix="/sandbox/v1/planning", tags=["planning"], responses=STANDARD_ERRORS)
    x = BrandPlanning(LearningCenter(svc.db, svc.settings))

    def call(fn: Any, authorization: str | None, *a: Any, **kw: Any) -> Any:
        try:
            return fn(svc.principal(authorization, client_ok=True), *a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    @r.get("", response_model=PlanningList)
    def entries(brand_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.view, authorization, brand_id, tenant_id)

    @r.get("/seasons", response_model=SubjectSeasonList)
    def seasons(brand_id: str, subject: Annotated[list[str], Query(min_length=1, max_length=50)], tenant_id: str | None = None,
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.seasons, authorization, brand_id, [s[:200] for s in subject], tenant_id)

    @r.post("/entries", response_model=PlanningEntry, status_code=201)
    def add(body: PlanningEntryIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.add, authorization, {**body.model_dump(), "dates": [{"from": d.start, "to": d.end} for d in body.dates]})

    @r.post("/seasons/from-figures", response_model=PlanningEntry, status_code=201)
    def from_figures(body: PlanningFiguresIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.from_figures, authorization, body.model_dump())

    @r.post("/entries/{entry_id}/decision", response_model=PlanningEntry)
    def decide(entry_id: str, body: PlanningDecisionIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.decide, authorization, entry_id, body.model_dump())

    return r


__all__ = ["build_planning_router"]
