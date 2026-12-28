"""/sandbox/v1/release-center: the releases of this server, for a signed-in Super Admin (Mission 47, PROPOSED ADR-0082; sandbox, pre-T00).
The rules are in ``core.release_center`` and ``core.release_gate``; the database holds the ones nobody may pass (migration 0131).

* ``GET  ""``                          releases, what is proven, what is missing, the authorization, what was installed
* ``POST /releases/{id}/decision``     install exactly this one, confirm the check on the test server, or refuse it for ever
* ``POST /stop``                       stop at once · ``POST /reopen`` open automatic releases again after a stop, a return or an incident
* ``POST /authorization``              releases that start by themselves, within limits (only while the amendment is accepted) · ``POST /authorization/end``

Nothing here installs anything: the program on the server asks for a release by itself.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.contracts import AnswerTimestamp
from brain_nexus.core.release_center import ReleaseCenter
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.client_spending_router import call

RunState = Literal["running", "installed", "stopped", "went_back", "needs_person", "settled"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReleaseReasonIn(_In):
    reason: str | None = Field(default=None, min_length=5, max_length=500)


class ReleaseDecisionIn(ReleaseReasonIn):
    decision: Literal["go", "checked", "refused"]
    accept: bool


class ReleaseAuthorizationIn(_In):
    kinds: list[str] = Field(min_length=1, max_length=20)
    first_production: bool
    timezone: str = Field(min_length=1, max_length=64)
    weekdays: list[int] = Field(min_length=1, max_length=7, description="1 is Monday, 7 is Sunday")
    from_minute: int = Field(ge=0, le=1439)
    to_minute: int = Field(ge=0, le=1439, description="the same as from_minute: the whole day")
    per_week: int = Field(ge=1, le=50)
    trial_minutes: int = Field(ge=5, le=240)
    days: int | None = Field(default=None, ge=1, le=3650, description="null: until somebody ends it")
    accept: bool


class ReleaseKind(BaseModel):
    id: str
    title: str
    sensitive: bool


class ReleaseKindFound(ReleaseKind):
    files: list[str]


class ReleaseCondition(BaseModel):
    id: str
    group: Literal["origin", "checks", "reviews", "permission"]
    title: str
    state: Literal["ok", "missing", "failed", "waiting", "person"]
    text: str


class ReleaseStep(BaseModel):
    text: str
    at: AnswerTimestamp
    detail: str


class ReleaseCandidateOut(BaseModel):
    candidate_id: str
    commit: str
    from_commit: str
    at: AnswerTimestamp
    valid_until: AnswerTimestamp
    kinds: list[ReleaseKindFound]
    state: Literal["ready", "waiting", "held", "older"] | RunState
    conditions: list[ReleaseCondition]
    images: dict[str, str]
    package_sha256: str
    origin: str
    events: list[ReleaseStep]
    may_install: bool
    may_check: bool
    may_refuse: bool


class ReleaseRunOut(BaseModel):
    run_id: str
    commit: str
    from_commit: str
    at: AnswerTimestamp
    first_production: bool
    state: RunState
    allowed_by: str
    ordered: bool = Field(description="a person ordered exactly this one; false: the standing authorization")
    trust: str
    real: bool = Field(description="false: the proof came from the authority of a rehearsal")
    events: list[ReleaseStep]


class ReleaseAuthorizationOut(BaseModel):
    seq: int
    kinds: list[str]
    first_production: bool
    timezone: str
    weekdays: list[int]
    from_minute: int
    to_minute: int
    per_week: int
    trial_minutes: int
    expires_at: AnswerTimestamp | None
    human_name: str
    at: AnswerTimestamp


class ReleaseStopped(BaseModel):
    by: str
    at: AnswerTimestamp
    reason: str


class ReleaseCenterOut(BaseModel):
    server: bool = Field(description="false on a development computer: nothing is installed by itself there")
    environment: str | None
    accepted: bool = Field(description="parts 1 and 2 of the amendment are accepted")
    needs_people: str
    state: Literal["people", "off", "on"]
    why: list[str]
    policy: ReleaseAuthorizationOut | None
    stopped: ReleaseStopped | None
    releases: list[ReleaseCandidateOut]
    runs: list[ReleaseRunOut]
    statement: str
    order_statement: str
    checked_statement: str
    kinds: list[ReleaseKind]
    always_person: list[str]
    may_grant: bool
    may_stop: bool
    may_end: bool
    may_reopen: bool


def build_release_center_router(svc: Any, center: ReleaseCenter | None = None) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/release-center", tags=["release-center"], responses=STANDARD_ERRORS)
    c = center or ReleaseCenter(svc.db, svc.settings)

    @r.get("", response_model=ReleaseCenterOut)
    def view_releases(authorization: str | None = Header(default=None)):
        return call(c.view, svc.principal(authorization))

    @r.post("/releases/{candidate_id}/decision", status_code=201, response_model=ReleaseCenterOut)
    def decide_release(candidate_id: uuid.UUID, body: ReleaseDecisionIn, authorization: str | None = Header(default=None)):
        return call(c.decide, svc.principal(authorization), str(candidate_id), **body.model_dump())

    @r.post("/stop", status_code=201, response_model=ReleaseCenterOut)
    def stop_releases(body: ReleaseReasonIn, authorization: str | None = Header(default=None)):
        return call(c.stop, svc.principal(authorization), reason=body.reason)

    @r.post("/reopen", status_code=201, response_model=ReleaseCenterOut)
    def reopen_releases(body: ReleaseReasonIn, authorization: str | None = Header(default=None)):
        return call(c.reopen, svc.principal(authorization), reason=body.reason)

    @r.post("/authorization", status_code=201, response_model=ReleaseCenterOut)
    def grant_releases(body: ReleaseAuthorizationIn, authorization: str | None = Header(default=None)):
        given = body.model_dump()
        return call(c.grant, svc.principal(authorization), timezone_name=given.pop("timezone"), **given)

    @r.post("/authorization/end", status_code=201, response_model=ReleaseCenterOut)
    def end_releases(body: ReleaseReasonIn, authorization: str | None = Header(default=None)):
        return call(c.end, svc.principal(authorization), reason=body.reason)

    return r


__all__ = ["build_release_center_router"]
