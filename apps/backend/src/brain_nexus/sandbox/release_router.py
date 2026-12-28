"""Releases: named people, checks and the one trial (Mission 45; sandbox, pre-T00). For the platform's administrators."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Path
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from brain_nexus.core.release_records import ReleaseRecords
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call
from brain_nexus.sandbox.wire_times import WireDetail, WireTime

Auth = Annotated[str | None, Header()]
Id = Annotated[str, Path(pattern=r"^[0-9a-fA-F-]{36}$")]
Platform = Literal["youtube", "whatsapp", "facebook", "instagram", "linkedin", "x", "telegram"]
Gate = Literal["T19", "T47"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReleaseRecordIn(_In):
    name: str = Field(min_length=5, max_length=160)
    scope_tenant: str = Field(min_length=1, max_length=64)
    scope_brand: str = Field(min_length=1, max_length=64)
    scope_property: str = Field(min_length=1, max_length=128)
    platform: Platform
    builder: str | None = Field(default=None, min_length=1, max_length=128, description="sign-in name of who built it")
    qa: str | None = Field(default=None, min_length=1, max_length=128, description="sign-in name of who checks it on the test server")
    human: str | None = Field(default=None, min_length=1, max_length=128, description="sign-in name of the independent person")
    expires_at: AwareDatetime


class ReleaseGateDecisionIn(_In):
    gate: Gate
    decision: Literal["GO", "HOLD"]
    evidence_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_name: str = Field(min_length=3, max_length=300, description="where the evidence is kept")
    intent: str = Field(min_length=5, max_length=1000, description="what was checked and what follows")


class ReleaseReasonIn(_In):
    reason: str = Field(min_length=5, max_length=500)


class ReleaseObservationIn(_In):
    what: str = Field(min_length=5, max_length=1000)
    evidence: str = Field(min_length=5, max_length=500, description="where it can be seen: address, report, receipt")


class ReleaseFinishIn(ReleaseReasonIn):
    result: Literal["passed", "rolled_back", "withdrawn"]


class ReleaseGateDecision(BaseModel):
    gate: Gate
    decision: Literal["GO", "HOLD"]
    evidence_sha256: str
    evidence_name: str
    intent: str
    decided_by: str
    decided_at: WireTime
    for_this_build: bool = Field(description="false: made for another build, it does not count here")


class ReleaseEvent(BaseModel):
    event: str
    detail: WireDetail
    actor: str
    at: WireTime


class ReleaseMissing(BaseModel):
    code: str
    text: str
    href: str | None = None


class ReleaseRecord(BaseModel):
    release_id: str
    name: str
    scope_tenant: str
    scope_brand: str
    scope_property: str
    platform: str
    builder: str
    qa: str
    human: str
    expires_at: WireTime
    state: Literal["open", "canary", "passed", "rolled_back", "withdrawn"]
    manifest_sha256: str | None
    created_by: str
    created_at: WireTime
    started_at: WireTime | None
    ended_at: WireTime | None
    decisions: list[ReleaseGateDecision]
    events: list[ReleaseEvent]
    missing: list[ReleaseMissing] = Field(description="what still stands between this release and its trial")


class ReleaseRecordList(BaseModel):
    me: str
    items: list[ReleaseRecord]


def build_release_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/platform/releases", tags=["platform"], responses=STANDARD_ERRORS)
    rec = ReleaseRecords(svc.db, svc.settings)

    @r.get("", response_model=ReleaseRecordList)
    def release_records(authorization: Auth = None) -> dict[str, Any]:
        return _call(rec.list, svc.principal(authorization))

    @r.post("", response_model=ReleaseRecord, status_code=201)
    def release_record(body: ReleaseRecordIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(rec.record, svc.principal(authorization), body.model_dump())

    @r.post("/{release_id}/decisions", response_model=ReleaseRecord, status_code=201)
    def release_decide(release_id: Id, body: ReleaseGateDecisionIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(rec.decide, svc.principal(authorization), release_id, **body.model_dump())

    @r.post("/{release_id}/canary", response_model=ReleaseRecord)
    def release_canary(release_id: Id, body: ReleaseReasonIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(rec.start, svc.principal(authorization), release_id, body.reason)

    @r.post("/{release_id}/observations", response_model=ReleaseRecord)
    def release_observe(release_id: Id, body: ReleaseObservationIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(rec.observe, svc.principal(authorization), release_id, body.what, body.evidence)

    @r.post("/{release_id}/finish", response_model=ReleaseRecord)
    def release_finish(release_id: Id, body: ReleaseFinishIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(rec.finish, svc.principal(authorization), release_id, body.result, body.reason)

    return r


__all__ = ["build_release_router"]
