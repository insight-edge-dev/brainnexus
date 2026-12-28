"""``/sandbox/v1/work/pieces`` and ``/sandbox/v1/work/assignments``: one piece in the hands of a person, and who has which
piece of work (Mission 45, T03/T15/T45). The rules are in ``core.piece_control`` and ``core.work_people``."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.decision_card import DecisionCards
from brain_nexus.core.piece_control import PieceControl
from brain_nexus.core.work_people import Assignments
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call
from brain_nexus.sandbox.work_control_router import ID

CONTENT = r"^(pr|ar)-[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$"
Kind = Literal["approval", "incident", "alert", "hold", "task"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TakeIn(_In):
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=5, max_length=500)


class EditIn(_In):
    fence: int = Field(ge=1)
    expected_version: int = Field(ge=1)
    title: str = Field(min_length=3, max_length=100)
    text: str = Field(min_length=1, max_length=20_000)
    call_to_action: str = Field(default="", max_length=200)
    note: str | None = Field(default=None, max_length=500, description="for the reviewer: what was changed and why")


class PassOnIn(_In):
    fence: int = Field(ge=1)
    to: str = Field(pattern=ID)
    reason: str = Field(min_length=5, max_length=500)


class HandBackIn(_In):
    fence: int = Field(ge=1)
    outcome: Literal["go_on", "stop"]
    note: str = Field(min_length=5, max_length=500, description="what the person saw")


class EvidenceIn(_In):
    fence: int = Field(ge=1)
    source: str = Field(min_length=3, max_length=200, description="what it is and who says it")
    url: str | None = Field(default=None, max_length=500, pattern=r"^https://")
    note: str | None = Field(default=None, max_length=500, description="what it shows")


class Allowed(BaseModel):
    allowed: bool
    reason: str | None


class PieceActions(BaseModel):
    take: Allowed
    edit: Allowed
    reassign: Allowed
    evidence: Allowed
    hand_back: Allowed


class PieceWords(BaseModel):
    title: str
    text: str
    call_to_action: str


class PieceLimits(BaseModel):
    title: int
    text: int
    call_to_action: int


class WorkPerson(BaseModel):
    actor_id: str
    name: str
    roles: list[str] | None = None


class PieceEvent(BaseModel):
    event: Literal["taken", "edited", "reassigned", "evidence_added", "handed_back"]
    actor: str
    actor_name: str
    to_actor: str | None
    to_name: str | None
    reason: str | None
    detail: dict[str, Any]
    fence: int
    at: str


class UnclearOrders(BaseModel):
    count: int
    since: str
    providers: list[str] | None = Field(description="null: not shown to the people of a client")
    text: str


class PieceControlOut(BaseModel):
    content_id: str
    tenant_id: str
    brand_id: str
    active: bool
    mine: bool
    fence: int
    holder: str | None
    holder_name: str | None
    reason: str | None
    since: str | None
    edited: bool
    version: int
    words: PieceWords | None
    limits: PieceLimits
    people: list[WorkPerson]
    events: list[PieceEvent]
    unclear: UnclearOrders | None = Field(description="orders without a known outcome; until they are settled the piece can only be stopped")
    actions: PieceActions


class WorkAssignment(BaseModel):
    assignment_id: str
    tenant_id: str
    brand_id: str | None
    kind: Kind
    ref: str
    assignee: str
    assignee_name: str | None = None
    due_at: str | None
    note: str | None
    assigned_by: str
    assigned_at: str
    accepted_at: str | None
    ended_at: str | None
    ended_by: str | None
    end_reason: str | None
    outcome: Literal["reassigned", "done", "returned"] | None


class SameSubject(BaseModel):
    assignment_id: str
    ref: str
    subject: str
    assignee: str
    assignee_name: str
    due_at: str | None


class AssignmentView(BaseModel):
    kind: Kind
    ref: str
    not_yours: str | None = Field(default=None, description="why somebody limited to one property does not hand this out")
    current: WorkAssignment | None
    history: list[WorkAssignment]
    people: list[WorkPerson]
    same_subject: list[SameSubject] = Field(description="other open work of this kind and brand about the same subject, on any channel")


class AssignmentList(BaseModel):
    items: list[WorkAssignment]


class AssignIn(_In):
    kind: Kind
    ref: str = Field(min_length=1, max_length=160)
    assignee: str = Field(pattern=ID)
    due_at: datetime | None = None
    note: str | None = Field(default=None, max_length=500)
    replaces: str | None = Field(default=None, max_length=64, description="the open assignment this page showed; null: none")
    same: Literal["together", "separate"] | None = Field(default=None, description=(
        "when somebody else has work about the same subject: this person gets all of it, or two people do it and the note says why"))
    others: list[str] = Field(default_factory=list, max_length=200, description="the assignments about the same subject this page showed")


class AnswerIn(_In):
    kind: Kind
    ref: str = Field(min_length=1, max_length=160)
    assignment_id: str = Field(max_length=64)
    answer: Literal["accept", "done", "return"]
    reason: str | None = Field(default=None, max_length=500)


class DecisionBinding(BaseModel):
    version: int
    asset_hash: str | None
    client: str | None
    brand: str | None
    property: str | None
    piece_version: int | None
    files: int | None
    changed_since: str | None = Field(description="when an earlier decision about it became invalid")


class DecisionPoint(BaseModel):
    key: str
    label: str
    state: Literal["ok", "warn", "bad", "unknown"]
    detail: str
    link: str | None


class DecisionAdvice(BaseModel):
    option: Literal["approve", "look", "wait", "request_revision", "reject"] | None
    headline: str
    because: list[str]


class DecisionOption(BaseModel):
    key: Literal["approve", "approve_for_publication", "request_revision", "reject", "wait"]
    label: str
    effect: str
    undo: str
    allowed: bool
    reason: str | None


class DecisionRisk(BaseModel):
    level: Literal["low", "medium", "high"]
    because: list[str]


class DecisionOwner(BaseModel):
    assignment: WorkAssignment | None
    people: list[WorkPerson] = Field(description="people who may decide this one")


class DecisionDeadline(BaseModel):
    assigned: str | None
    planned_for: str | None
    expires_at: str | None


class DecisionSignatures(BaseModel):
    needed: int
    have: int
    missing: list[str]


class EarlierDecision(BaseModel):
    approval_id: str
    title: str
    same_piece: bool
    approved: bool
    counts: bool = Field(description="this decision is still the one in force; false: replaced, withdrawn or for an earlier version")
    by: str
    at: str
    note: str | None


class DecisionNow(BaseModel):
    label: str
    detail: str


class DecisionCard(BaseModel):
    approval_id: str
    tenant_id: str
    title: str
    group: Literal["content", "draft", "working_step"]
    content_id: str | None
    text: str | None = Field(default=None, description="all the words of a draft that has no page of its own")
    state: Literal["open", "approved", "rejected", "withdrawn", "expired", "superseded"]
    state_reason: str
    requested_at: str
    requested_by: str
    decided_by: str | None
    note: str | None
    for_publication: bool
    bound_to: DecisionBinding
    evidence: list[DecisionPoint]
    worst: Literal["ok", "warn", "bad", "unknown"]
    recommendation: DecisionAdvice
    options: list[DecisionOption]
    effect: str
    uncertainty: list[str]
    risk: DecisionRisk
    owner: DecisionOwner
    deadline: DecisionDeadline
    signatures: DecisionSignatures
    earlier: list[EarlierDecision] = Field(description="about this piece first, then the last ones of the brand")
    now: DecisionNow | None = Field(description="what happens with the piece at this moment")
    nothing_happened: str


def build_piece_control_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/work", tags=["work control"], responses=STANDARD_ERRORS)
    cards = DecisionCards(svc.db, svc.settings)
    pieces, given = PieceControl(svc.db, svc.settings), Assignments(svc.db, svc.settings)
    Tenant = Query(default=None, pattern=ID)

    @r.get("/pieces/{content_id}", response_model=PieceControlOut)
    def piece(content_id: str, tenant_id: str | None = Tenant, authorization: str | None = Header(default=None)):
        return _call(pieces.view, svc.principal(authorization), content_id, tenant_id)

    @r.post("/pieces/{content_id}/take", response_model=PieceControlOut)
    def take(content_id: str, body: TakeIn, authorization: str | None = Header(default=None)):
        return _call(pieces.take, svc.principal(authorization), content_id, **body.model_dump())

    @r.post("/pieces/{content_id}/edit", response_model=PieceControlOut)
    def edit(content_id: str, body: EditIn, authorization: str | None = Header(default=None)):
        return _call(pieces.edit, svc.principal(authorization), content_id, fence=body.fence, expected_version=body.expected_version,
                     title=body.title, post_text=body.text, cta=body.call_to_action, note=body.note)

    @r.post("/pieces/{content_id}/reassign", response_model=PieceControlOut)
    def reassign(content_id: str, body: PassOnIn, authorization: str | None = Header(default=None)):
        return _call(pieces.reassign, svc.principal(authorization), content_id, **body.model_dump())

    @r.post("/pieces/{content_id}/evidence", response_model=PieceControlOut)
    def evidence(content_id: str, body: EvidenceIn, authorization: str | None = Header(default=None)):
        return _call(pieces.add_evidence, svc.principal(authorization), content_id, **body.model_dump())

    @r.post("/pieces/{content_id}/hand-back", response_model=PieceControlOut)
    def hand_back(content_id: str, body: HandBackIn, authorization: str | None = Header(default=None)):
        return _call(pieces.hand_back, svc.principal(authorization), content_id, fence=body.fence, go_on=body.outcome == "go_on",
                     note=body.note)

    @r.get("/decisions/{approval_id}", response_model=DecisionCard)
    def decision(approval_id: str, tenant_id: str | None = Tenant, authorization: str | None = Header(default=None)):
        return _call(cards.card, svc.principal(authorization), approval_id, tenant_id)

    @r.get("/assignments/mine", response_model=AssignmentList)
    def mine(authorization: str | None = Header(default=None)):
        return _call(given.mine, svc.principal(authorization))

    @r.get("/assignments", response_model=AssignmentView)
    def who(kind: Kind, ref: str = Query(min_length=1, max_length=160), tenant_id: str | None = Tenant,
            authorization: str | None = Header(default=None)):
        return _call(given.who, svc.principal(authorization), kind, ref, tenant_id)

    @r.post("/assignments", response_model=AssignmentView)
    def assign(body: AssignIn, tenant_id: str | None = Tenant, authorization: str | None = Header(default=None)):
        return _call(given.assign, svc.principal(authorization), tenant_id=tenant_id, **body.model_dump())

    @r.post("/assignments/answer", response_model=AssignmentView)
    def answer(body: AnswerIn, tenant_id: str | None = Tenant, authorization: str | None = Header(default=None)):
        return _call(given.answer, svc.principal(authorization), tenant_id=tenant_id, **body.model_dump())

    return r


__all__ = ["build_piece_control_router"]
