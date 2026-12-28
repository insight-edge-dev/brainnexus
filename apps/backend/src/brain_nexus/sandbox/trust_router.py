"""``/sandbox/v1/claims`` and ``/sandbox/v1/withdrawals``: what the content may rely on, and what waits (Mission 45, UI 13/15).

* ``GET  /claims``                       the claims of a brand: sources, decisions, state, where they are used
* ``POST /claims``                       a person enters a claim (at least two independent sources, their words)
* ``POST /claims/{id}/decision``         another person supports, confirms, rejects, doubts, upholds or withdraws it
* ``GET  /withdrawals``                  everything withdrawn in a brand and the pieces that wait because of it
* ``POST /withdrawals/{id}/release``     an independent editor releases these pieces
* ``POST /platform/knowledge/shared/{id}/restore`` and ``POST /clients/{c}/client-intelligence/{id}/restore``
                                         another administrator puts a withdrawn entry back; it needs a new review

Rules live in ``memory.claims``, ``memory.withdrawals`` and ``memory.revocation``.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.authz import AuthError
from brain_nexus.core.client_read import client_scope, own_brand
from brain_nexus.core.clients import ClientError
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.service import SandboxError, whole_brand

Decision = Literal["supported", "expert_confirmed", "rejected", "challenged", "upheld", "withdrawn"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClaimSourceIn(_In):
    title: str = Field(min_length=3, max_length=200)
    url: str | None = Field(default=None, max_length=500, pattern=r"^https?://[^\s/]+\.[^\s]+$")
    published_on: date | None = None
    quote: str = Field(min_length=10, max_length=1000, description="the words of the source that support the statement")


class ClaimCalculationIn(_In):
    expression: str = Field(min_length=3, max_length=200)
    result: Decimal


class ClaimIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    statement: str = Field(min_length=10, max_length=500)
    kind: Literal["fact", "number", "regulated"]
    topic: str | None = Field(default=None, min_length=3, max_length=200)
    jurisdiction: str | None = Field(default=None, min_length=2, max_length=80)
    sources: list[ClaimSourceIn] = Field(min_length=2, max_length=10)
    calculation: ClaimCalculationIn | None = None
    expires_at: datetime | None = None


class ClaimDecisionIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    decision: Decision
    note: str = Field(min_length=3, max_length=500)
    checked: list[Literal["sources_opened", "words_support_it", "figures_correct"]] = Field(default_factory=list, max_length=3)


class ClaimSourceOut(BaseModel):
    title: str
    url: str | None = None
    published_on: str | None = None
    quote: str


class ClaimCalculationOut(BaseModel):
    expression: str
    result: str


class ClaimDecisionOut(BaseModel):
    decision: Decision
    actor_id: str
    note: str
    checked: list[str]
    decided_at: str


class ClaimOut(BaseModel):
    claim_id: str
    brand_id: str
    statement: str
    kind: Literal["fact", "number", "regulated"]
    topic: str | None = None
    jurisdiction: str | None = None
    sources: list[ClaimSourceOut]
    calculation: ClaimCalculationOut | None = None
    expires_at: str | None = None
    chunk_id: str
    submitted_by: str
    submitted_at: str
    state: Literal["waiting_for_review", "waiting_for_second_review", "in_use", "challenged", "expired", "rejected", "withdrawn"]
    decisions: list[ClaimDecisionOut]
    options: list[Decision] = Field(description="what the person asking may do with it now")
    used_by: int = Field(description="runs that were given or cited it")
    waiting: int = Field(description="runs that wait because of it")


class ClaimList(BaseModel):
    brand_id: str
    items: list[ClaimOut]


class HeldPieceOut(BaseModel):
    execution_id: str
    title: str | None = None
    status: str
    created_at: str


class WithdrawalOut(BaseModel):
    tombstone_id: str
    what: str
    title: str | None = None
    subject_kind: str
    actor_id: str
    created_at: str
    released_by: str | None = None
    released_at: str | None = None
    pieces: list[HeldPieceOut]
    approvals_waiting: int
    can_release: bool


class WithdrawalList(BaseModel):
    brand_id: str
    items: list[WithdrawalOut]


class WithdrawalReleaseIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=3, max_length=500)


class WithdrawalReleaseOut(BaseModel):
    tombstone_id: str
    released_by: str


class WithdrawalRestoreIn(_In):
    reason: str = Field(min_length=3, max_length=500)


class WithdrawalRestoreOut(BaseModel):
    item_id: str
    status: str
    review_state: str
    brands_released: int


def build_trust_router(svc: Any) -> APIRouter:
    from brain_nexus.memory import revocation, withdrawals
    from brain_nexus.memory.claims import Claims

    r = APIRouter(prefix="/sandbox/v1", tags=["claims"], responses=STANDARD_ERRORS)
    claims = Claims(svc.db, svc.settings)
    reads = [Depends(client_scope)]  # a Super Admin reads one client's brand (GET only, recorded)

    def call(fn: Any, *a: Any, **kw: Any) -> Any:
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        except AuthError as e:
            status = {"NOT_FOUND": 404, "IDEMPOTENCY_CONFLICT": 409}.get(e.code.value, 403)
            raise SandboxError(status, e.code.value, e.message) from None
        except ValueError as e:
            raise SandboxError(422, "VALIDATION_FAILED", str(e)[:300]) from None

    def of_brand(authorization: str | None, brand_id: str) -> Any:
        p = call(own_brand, svc.db, svc.principal(authorization), brand_id)
        if p.scope.brand_id != brand_id:
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        return p

    @r.get("/claims", response_model=ClaimList, dependencies=reads)
    def list_claims(brand_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return {"brand_id": brand_id, "items": call(claims.list, of_brand(authorization, brand_id), brand_id)}

    @r.post("/claims", response_model=ClaimOut, status_code=201)
    def submit(body: ClaimIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        said = body.model_dump()
        for s in said["sources"]:
            s["published_on"] = s["published_on"].isoformat() if s["published_on"] else None
        if said["expires_at"] is not None and said["expires_at"].tzinfo is None:
            raise SandboxError(422, "VALIDATION_FAILED", "the end date needs a time zone")
        return call(claims.submit, of_brand(authorization, body.brand_id), body.brand_id, said)

    @r.post("/claims/{claim_id}/decision", response_model=ClaimOut)
    def decide(claim_id: uuid.UUID, body: ClaimDecisionIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, body.brand_id)
        whole_brand(p)
        return call(claims.decide, p, body.brand_id, claim_id, body.decision, body.note, body.checked)

    @r.get("/withdrawals", response_model=WithdrawalList, dependencies=reads)
    def list_withdrawals(brand_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return {"brand_id": brand_id, "items": call(withdrawals.listing, svc.db, of_brand(authorization, brand_id), brand_id)}

    @r.post("/withdrawals/{tombstone_id}/release", response_model=WithdrawalReleaseOut)
    def release(tombstone_id: uuid.UUID, body: WithdrawalReleaseIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, body.brand_id)
        whole_brand(p)
        call(withdrawals.not_a_doubt, svc.db, p, body.brand_id, tombstone_id)
        done = call(revocation.reinstate, svc.db, svc.settings, p, body.brand_id, str(tombstone_id), body.reason,
                    revocation.TombstoneLedger.from_settings(svc.settings))
        return {"tombstone_id": str(tombstone_id), "released_by": done["reviewer_id"]}

    @r.post("/platform/knowledge/shared/{item_id}/restore", response_model=WithdrawalRestoreOut)
    def restore_shared(item_id: str, body: WithdrawalRestoreIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(withdrawals.restore_item, svc.db, svc.settings, svc.principal(authorization), "shared", "", item_id, body.reason)

    @r.post("/clients/{tenant_id}/client-intelligence/{item_id}/restore", response_model=WithdrawalRestoreOut)
    def restore_client(tenant_id: str, item_id: str, body: WithdrawalRestoreIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(withdrawals.restore_item, svc.db, svc.settings, svc.principal(authorization), "client", tenant_id, item_id, body.reason)

    return r


__all__ = ["build_trust_router"]
