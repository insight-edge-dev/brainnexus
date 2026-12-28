"""People rate finished pieces blind (Mission 45, PROPOSED beyond RC4; sandbox, pre-T00).

* ``GET  /sandbox/v1/creative/ratings/next``     the next piece this person has not rated, without its score
* ``POST /sandbox/v1/creative/ratings``          their answers; the first ones count
* ``GET  /sandbox/v1/creative/ratings/summary``  people beside the machine, per kind of piece, platform and language

A rating approves nothing and changes no rule of the quality check.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text

from brain_nexus.core.client_read import client_scope
from brain_nexus.core.contracts import AnswerTimestamp
from brain_nexus.media.creative import ratings as RT

RATE_ROLES = frozenset({"publisher", "brand_editor", "tenant_admin", "sandbox_approver"})


class RatingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = Field(default=None, max_length=128)
    report_id: str = Field(pattern=r"^qc-[0-9a-f]{16}$")
    answers: dict[Literal["start", "clear", "look", "fit", "trust"], Annotated[int, Field(ge=1, le=5)]]
    promise: Literal["kept", "partly", "broken", "none"]
    publish: bool
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ""


class RatingPiece(BaseModel):
    report_id: str
    format_key: str
    platform: str
    language: str
    headline: str
    synthetic: bool
    assets: list[dict[str, Any]]


class RatingNext(BaseModel):
    left: int
    piece: RatingPiece | None
    questions: dict[str, str]
    may_rate: bool


class RatingStored(BaseModel):
    stored: Literal[True] = True
    effect: Literal["NONE"] = "NONE"


class RatingGroup(BaseModel):
    format_key: str
    platform: str
    language: str
    answers: int
    people: float
    questions: dict[str, float]
    would_publish: float
    promise_broken: int
    machine_passed_people_refused: int
    machine_held_people_accepted: int
    weakest: str
    proposed_pass_mark: int | None


class RatingNote(BaseModel):
    report_id: str
    headline: str
    note: str
    publish: bool
    at: AnswerTimestamp


class RatingSummary(BaseModel):
    groups: list[RatingGroup]
    notes: list[RatingNote]
    answers: int
    enough: int
    questions: dict[str, str]
    synthetic: bool = True


def build_creative_ratings_router(svc: Any) -> APIRouter:
    from brain_nexus.core.clients import BRAND_REQUIRED
    from brain_nexus.sandbox.multiclient_router import STANDARD_ERRORS
    from brain_nexus.sandbox.service import SandboxError

    r = APIRouter(prefix="/sandbox/v1/creative/ratings", tags=["creative-ratings"], responses=STANDARD_ERRORS,
                  dependencies=[Depends(client_scope)])  # a platform administrator reads one client's pieces here and never rates
    ratings = RT.Ratings(svc.db)

    def scope(authorization: str | None, brand_id: str | None, *, rate: bool = False) -> tuple[Any, str, str]:
        p = svc.principal(authorization)
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        if rate and not (p.roles & RATE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "rating a piece needs a role in the team of this client")
        if rate and not p.human:
            raise SandboxError(403, "HUMAN_REQUIRED", "only a person rates a piece")
        t, b = p.scope.tenant_id, p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        with svc.db.scoped(t, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"), {"b": b, "t": t}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return p, t, b

    @r.get("/next", response_model=RatingNext)
    def upcoming(brand_id: str | None = Query(default=None, max_length=128), authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, t, b = scope(authorization, brand_id)
        return {**ratings.next(t, b, p.actor_id), "questions": RT.QUESTIONS, "may_rate": p.human and bool(p.roles & RATE_ROLES)}

    @r.post("", status_code=201, response_model=RatingStored)
    def rate(body: RatingIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, t, b = scope(authorization, body.brand_id, rate=True)
        svc.require_client_executable(t)
        try:
            ratings.add(t, b, p.actor_id, report_id=body.report_id, answers=dict(body.answers), promise=body.promise, publish=body.publish, note=body.note)
        except RT.RatingError as e:
            raise SandboxError(e.status, e.code, e.message) from None
        return {}

    @r.get("/summary", response_model=RatingSummary)
    def summary(brand_id: str | None = Query(default=None, max_length=128), authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _p, t, b = scope(authorization, brand_id)
        return {**ratings.summary(t, b), "questions": RT.QUESTIONS}

    return r


__all__ = ["build_creative_ratings_router"]
