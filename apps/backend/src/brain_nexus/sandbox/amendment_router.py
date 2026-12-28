"""/sandbox/v1/platform/amendments: people accept an amendment of the specification, part by part (Mission 47, PROPOSED ADR-0080; ``core.amendments``).

* ``GET  ""``          what is in force now, what is missing, the history
* ``POST /decision``   the founder: exactly one file, yes or no for each part, who reviews
* ``POST /review``     L00 and L06, each the named person
* ``POST /evidence``   a person confirms the evidence of a part once; the server filled the list
* ``POST /withdrawal`` at once, one part or everything

Nobody of a client sees it.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.amendments import Amendments
from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import AnswerTimestamp
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call

Auth = Annotated[str | None, Header()]
Sha = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Part = Annotated[int, Field(ge=1, le=6)]
Name = Annotated[str, Field(min_length=3, max_length=120)]
Remarks = Annotated[str, Field(min_length=5, max_length=2000)]
Role = Literal["L00", "L06"]
Result = Literal["ACCEPTED", "NOT_ACCEPTED"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AmendmentAnswer(_In):
    part: Part
    accepted: bool


class AmendmentDecisionIn(_In):
    document_sha256: Sha = Field(description="of the file that was read")
    answers: list[AmendmentAnswer] = Field(min_length=1, max_length=6)
    l00_actor: str = Field(min_length=1, max_length=200, description="account of the integration lead")
    l06_actor: str = Field(min_length=1, max_length=200, description="account of the independent person")
    person_name: Name
    accept: bool = Field(description="the sentence was read and confirmed")


class AmendmentReviewIn(_In):
    role: Role
    decision_seq: int = Field(ge=1)
    decision_sha256: Sha
    document_sha256: Sha = Field(description="of the file that was read")
    result: Result
    remarks: Remarks
    person_name: Name
    accept: bool


class AmendmentPlace(_In):
    item: str = Field(pattern=r"^[A-Z_]{3,60}$")
    reference: str = Field(min_length=3, max_length=500, description="where it is")


class AmendmentEvidenceIn(_In):
    part: Part
    seen: Sha = Field(description="of the list that was shown (evidence_seen)")
    added: list[AmendmentPlace] = Field(default=[], max_length=6, description="only for what lies outside the software and has no record here")
    person_name: Name
    accept: bool


class AmendmentWithdrawalIn(_In):
    part: Part | None = Field(default=None, description="null: everything")
    reason: Remarks
    person_name: Name


class AmendmentEvidence(BaseModel):
    item: str
    title: str
    source: Literal["release", "record", "person"] | None = Field(description="null: open")
    reference: str | None
    digest: str | None
    at: AnswerTimestamp | None
    why: str | None = Field(description="why it is open")
    by_person: bool = Field(description="a person may name it while no record here holds it")


class AmendmentPart(BaseModel):
    part: int
    title: str
    in_force: bool
    since: AnswerTimestamp | None
    answer: bool | None = Field(description="of the founder; null: none that still counts")
    missing: list[str]
    evidence: list[AmendmentEvidence]
    evidence_seen: str
    evidence_confirmed_by: str | None
    evidence_confirmed_at: AnswerTimestamp | None


class AmendmentReview(BaseModel):
    role: Role
    person_name: str | None
    result: Result | None
    remarks: str | None
    at: AnswerTimestamp | None


class AmendmentDecision(BaseModel):
    seq: int
    document_sha256: str
    decision_sha256: str
    person_name: str
    created_at: AnswerTimestamp
    l00_actor: str
    l06_actor: str
    withdrawn: bool
    reviews: list[AmendmentReview]


class AmendmentEvent(BaseModel):
    seq: int
    kind: Literal["DECISION", "REVIEW", "EVIDENCE", "WITHDRAWN"]
    person_name: str
    created_at: AnswerTimestamp
    review_role: Role | None
    result: Result | None
    part: int | None
    remarks: str | None
    document_sha256: str
    parts: dict[str, bool] | None


class AmendmentStatements(BaseModel):
    DECISION: str
    L00: str
    L06: str
    EVIDENCE: str
    WITHDRAWN: str


class AmendmentState(BaseModel):
    parts: list[AmendmentPart]
    decision: AmendmentDecision | None
    history: list[AmendmentEvent]
    statements: AmendmentStatements
    people: list[str] = Field(description="accounts of the platform's team, for the Super Admin")
    may_decide: bool
    may_review: list[Role]
    may_confirm_evidence: bool
    may_withdraw: bool


def build_amendment_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/platform/amendments", tags=["ai-governance"], responses=STANDARD_ERRORS)
    a = Amendments(svc.db, svc.settings)

    def decide(p: Any, body: AmendmentDecisionIn) -> dict[str, Any]:
        v = body.model_dump()
        answers = v.pop("answers")
        if len({x["part"] for x in answers}) != len(answers):
            raise ClientError(422, "AMENDMENT_PART", "each part is answered once")
        return a.decide(p, parts={x["part"]: x["accepted"] for x in answers}, **v)

    @r.get("", response_model=AmendmentState)
    def amendment_state(authorization: Auth = None) -> dict[str, Any]:
        return _call(a.view, svc.principal(authorization))

    @r.post("/decision", response_model=AmendmentState, status_code=201)
    def amendment_decide(body: AmendmentDecisionIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(decide, svc.principal(authorization), body)

    @r.post("/review", response_model=AmendmentState, status_code=201)
    def amendment_review(body: AmendmentReviewIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(a.review, svc.principal(authorization), **body.model_dump())

    @r.post("/evidence", response_model=AmendmentState, status_code=201)
    def amendment_evidence(body: AmendmentEvidenceIn, authorization: Auth = None) -> dict[str, Any]:
        v = body.model_dump()
        return _call(a.confirm_evidence, svc.principal(authorization), **{**v, "added": {x["item"]: x["reference"] for x in v["added"]}})

    @r.post("/withdrawal", response_model=AmendmentState, status_code=201)
    def amendment_withdraw(body: AmendmentWithdrawalIn, authorization: Auth = None) -> dict[str, Any]:
        return _call(a.withdraw, svc.principal(authorization), **body.model_dump())

    return r


__all__ = ["build_amendment_router"]
