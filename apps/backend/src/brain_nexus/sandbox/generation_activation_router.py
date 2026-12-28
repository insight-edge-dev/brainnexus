"""/sandbox/v1/generation-activation: two people open real AI content on this server (Mission 45, PROPOSED ADR-0078; sandbox, pre-T00).
The rules are in ``core.generation_activation``; the database holds them (migration 0125).

* ``GET  ""``          whether it is open, what is missing and who gives it, the price list to compare
* ``POST /approve``    the Super Admin: the most for each provider and for all, an end date
* ``POST /confirm``    the reviewer, another person: exactly that approval, every point checked
* ``POST /end``        either of them, at once

Nothing here orders anything, and nobody of a client sees it.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.contracts import AnswerTimestamp
from brain_nexus.core.generation_activation import MAX_DAYS, MAX_PROVIDER, MAX_TOTAL, GenerationActivation
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.client_spending_router import SpendingMissing, call

Part = Literal["owner", "reviewer"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ActivationApprove(_In):
    openai_microcredits: int = Field(ge=0, le=MAX_PROVIDER)
    elevenlabs_microcredits: int = Field(ge=0, le=MAX_PROVIDER)
    heygen_microcredits: int = Field(ge=0, le=MAX_PROVIDER)
    total_microcredits: int = Field(ge=1, le=MAX_TOTAL)
    days: int | None = Field(default=None, ge=1, le=MAX_DAYS, description="absent: it has no end")
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="the price list that was shown")
    full_name: str = Field(min_length=3, max_length=120)
    accept: bool


class ActivationConfirm(_In):
    approval_seq: int = Field(ge=1)
    checks: list[str] = Field(min_length=1, max_length=20)
    full_name: str = Field(min_length=3, max_length=120)
    accept: bool


class ActivationEnd(_In):
    reason: str = Field(min_length=5, max_length=300)


class ActivationAmounts(BaseModel):
    openai_microcredits: int
    elevenlabs_microcredits: int
    heygen_microcredits: int
    total_microcredits: int


class ActivationRecord(ActivationAmounts):
    seq: int
    expires_at: AnswerTimestamp | None
    approved_by: str
    approved_at: AnswerTimestamp
    confirmed_by: str | None
    confirmed_at: AnswerTimestamp | None


class ActivationEnded(BaseModel):
    by: str
    at: AnswerTimestamp
    reason: str


class ActivationPrice(BaseModel):
    provider_id: str
    model: str
    unit: str
    usd_in: str | None
    usd_out: str | None
    page: str


class ActivationMost(BaseModel):
    provider_microcredits: int
    total_microcredits: int
    days: int


class ActivationCheck(BaseModel):
    id: str
    text: str


class GenerationActivationOut(BaseModel):
    server: bool = Field(description="false on a development computer: there is nothing to open")
    environment: str | None
    organization: str = Field(description="the platform's own organization, into which the reviewer is invited")
    open: bool
    you: Part
    missing: list[SpendingMissing]
    in_force: ActivationRecord | None
    waiting: ActivationRecord | None = Field(description="approved, the reviewer has not confirmed it yet")
    ended: ActivationEnded | None
    prices: list[ActivationPrice]
    config_sha256: str | None
    used: ActivationAmounts = Field(description="what this installation ever ordered; the limits count from there")
    most: ActivationMost
    owner_statement: str
    review_statement: str
    checks: list[ActivationCheck]
    may_approve: bool
    may_confirm: bool
    may_end: bool
    why_not: str | None
    accounts_read_at: AnswerTimestamp | None
    accounts_fresh: bool


def build_generation_activation_router(svc: Any, activation: GenerationActivation | None = None) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/generation-activation", tags=["generation-activation"], responses=STANDARD_ERRORS)
    a = activation or GenerationActivation(svc)

    @r.get("", response_model=GenerationActivationOut)
    def view(authorization: str | None = Header(default=None)):
        return call(a.view, svc.principal(authorization))

    @r.post("/approve", status_code=201, response_model=GenerationActivationOut)
    def approve(body: ActivationApprove, authorization: str | None = Header(default=None)):
        return call(a.approve, svc.principal(authorization), **body.model_dump())

    @r.post("/confirm", status_code=201, response_model=GenerationActivationOut)
    def confirm(body: ActivationConfirm, authorization: str | None = Header(default=None)):
        return call(a.confirm, svc.principal(authorization), **body.model_dump())

    @r.post("/end", status_code=201, response_model=GenerationActivationOut)
    def end(body: ActivationEnd, authorization: str | None = Header(default=None)):
        return call(a.end, svc.principal(authorization), reason=body.reason)

    return r


__all__ = ["build_generation_activation_router"]
