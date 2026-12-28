"""The look back 7 and 30 days after a confirmed publication (Mission 45, TR13-06). Rules: ``publishing.look_back``.

* ``GET  /analytics/look-back``  every published piece of a brand with its two dates, figures, starting figures and what was written
* ``POST /analytics/look-back``  a person writes the finding, the next step, who does it and until when; a correction is a new version

Internal people only. Nothing is fetched, published or changed here.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.authz import AuthError, Principal, is_client
from brain_nexus.core.client_read import client_scope, own_brand
from brain_nexus.core.clients import ClientError
from brain_nexus.publishing.look_back import LookBack
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.service import SandboxError

NextStep = Literal["go_on", "compare", "change", "stop", "wait", "more"]
State = Literal["measured", "running", "not_fetched", "private", "withdrawn", "no_platform_figures"]


class StartingFigures(BaseModel):
    pieces: int = Field(description="comparable pieces that went out before; 0: there are no starting figures")
    metrics: dict[str, float | None]


class CountedResults(BaseModel):
    how: Literal["reported", "by_hand", "practice"]
    visits: int
    results: int


class LookBackFigures(BaseModel):
    published_at: str
    period_start: str
    period_end: str
    state: State
    metrics: dict[str, float | None]
    baseline: StartingFigures
    results: list[CountedResults]


class LookBackCapacity(BaseModel):
    """What the brand worked off in these hours, counted from its stored runs."""
    hours: int
    places: int = Field(description="pieces that may be made at the same time")
    running: int
    waiting: int
    came_in: int
    finished: int
    failed: int
    late: int = Field(description="begun later than two hours after they came in")
    hours_per_piece: float | None = Field(description="null: nothing was finished, so it is not known")
    state: Literal["not_measured", "full", "room"]


class LookBackKept(LookBackFigures):
    capacity: LookBackCapacity | None = Field(default=None, description="null in a review written before this was kept")


class LookBackReview(BaseModel):
    version: int
    figures: LookBackKept = Field(description="as they stood when it was written")
    limits: list[str]
    finding: str
    next_step: NextStep
    next_label: str
    next_text: str
    person: str
    person_name: str
    do_by: str
    written_by: str
    written_by_name: str
    written_at: str


class LookBackItem(LookBackFigures):
    job_id: str
    account_id: str
    platform: str
    video_id: str | None
    format: str
    title: str
    synthetic: bool
    days: Literal[7, 30]
    due_on: str
    step: Literal["not_yet", "figures_missing", "to_write", "written", "not_counted"]
    state_text: str
    limits: list[str]
    version: int
    review: LookBackReview | None
    earlier: list[LookBackReview]
    not_yours: str | None = Field(default=None, description="why this person may not write it: the piece belongs to another property")


class LookBackChoice(BaseModel):
    key: NextStep
    label: str


class LookBackPerson(BaseModel):
    actor_id: str
    name: str


class LookBackView(BaseModel):
    brand_id: str
    days: list[int]
    items: list[LookBackItem]
    practice: bool
    next_steps: list[LookBackChoice]
    people: list[LookBackPerson]
    capacity: LookBackCapacity
    may_write: bool
    why_not: str | None
    waiting: int


class LookBackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: str = Field(min_length=1, max_length=128)
    job_id: uuid.UUID
    days: Literal[7, 30]
    expected_version: int = Field(ge=0)
    finding: str = Field(min_length=10, max_length=1000)
    next_step: NextStep
    next_text: str = Field(min_length=5, max_length=500)
    person: str = Field(min_length=1, max_length=200)
    do_by: date


def build_look_back_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1", tags=["intelligence"], responses=STANDARD_ERRORS)

    def center(request: Request) -> LookBack:
        from brain_nexus.publishing.engine.factory import services_of

        return LookBack(svc.db, svc.settings, services_of(request.app, svc.db, svc.settings).youtube_analytics)

    def call(fn: Any, *a: Any, **kw: Any) -> Any:
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        except AuthError as e:
            raise SandboxError({"NOT_FOUND": 404}.get(e.code.value, 403), e.code.value, e.message) from None

    def of_brand(authorization: str | None, brand_id: str) -> Principal:
        p = call(own_brand, svc.db, svc.principal(authorization), brand_id)
        if is_client(p):
            raise SandboxError(403, "FORBIDDEN", "only the team of the platform writes and reads the look back")
        if p.scope.brand_id != brand_id:
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        return p

    @r.get("/analytics/look-back", response_model=LookBackView, dependencies=[Depends(client_scope)])
    def view(brand_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, brand_id)
        return call(center(request).view, p, p.scope.tenant_id, brand_id)

    @r.post("/analytics/look-back", response_model=LookBackView, status_code=201)
    def write(body: LookBackIn, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, body.brand_id)
        return call(center(request).write, p, p.scope.tenant_id, body.brand_id, **{**body.model_dump(exclude={"brand_id"}), "job_id": str(body.job_id)})

    return r


__all__ = ["build_look_back_router"]
