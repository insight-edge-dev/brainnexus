"""Owner decisions API (Mission 44; beyond RC4; sandbox, pre-T00): ``/sandbox/v1/platform/decisions``. Migration 0052.

Read and record what the owner decided about the prepared list. Human platform administrators only. A record changes
nothing else: it activates no provider, spends nothing and passes no gate.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.audit import AuditUnavailable
from brain_nexus.core.clients import ClientError
from brain_nexus.core.owner_decisions import OwnerDecisions
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.service import SandboxError

Outcome = Literal["recommendation", "other", "later"]


class OwnerDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Outcome = Field(description="follow the recommendation, decide something else (say what in the note), or later")
    note: str = Field(min_length=3, max_length=1000)
    person_name: str = Field(min_length=3, max_length=120, description="who decided")
    item_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="the wording that was read")
    replaces: str | None = Field(default=None, pattern=r"^[0-9a-f-]{36}$", description="the decision shown on the page")


class OwnerDecisionRecord(BaseModel):
    decision_id: str
    outcome: Outcome
    note: str
    person_name: str
    decided_by: str
    decided_at: datetime
    replaces: str | None
    same_wording: bool = Field(description="false: the text of the question changed after this decision")


class OwnerDecisionItem(BaseModel):
    item_id: str
    group: str
    title: str
    question: str
    recommendation: str
    effect: str
    where: str
    link: str | None
    refs: list[str]
    recordable: bool = Field(description="false: this decision is typed in a terminal")
    item_sha256: str
    decision: OwnerDecisionRecord | None
    earlier: list[OwnerDecisionRecord]


class OwnerDecisionGroup(BaseModel):
    key: str
    title: str


class OwnerDecisionList(BaseModel):
    groups: list[OwnerDecisionGroup]
    items: list[OwnerDecisionItem]
    open: int
    decided: int
    effect: Literal["NONE"] = "NONE"


def _call(fn: Any, *a: Any, **kw: Any) -> Any:
    try:
        return fn(*a, **kw)
    except ClientError as e:
        raise SandboxError(e.status, e.code, e.message, details=e.details) from None
    except AuditUnavailable:
        raise SandboxError(503, "AUDIT_UNAVAILABLE", "the audit chain is unavailable; nothing was recorded",
                           retryable=True) from None


def build_owner_decision_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/platform/decisions", tags=["platform"], responses=STANDARD_ERRORS)
    store = OwnerDecisions(svc.db, svc.settings)

    @r.get("", response_model=OwnerDecisionList)
    def decisions(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.list, svc.principal(authorization))

    @r.post("/{item_id}", response_model=OwnerDecisionItem, status_code=201)
    def record(item_id: str, body: OwnerDecisionIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.record, svc.principal(authorization), item_id, **body.model_dump())

    return r


__all__ = ["build_owner_decision_router"]
