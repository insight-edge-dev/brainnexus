"""/sandbox/v1/spending-budgets: the budgets of the Super Admin (Mission 47, PROPOSED ADR-0079; beyond RC4; sandbox, pre-T00). The rules are in
``core.spending_budgets``; the database decides about every order (migration 0128).

* ``GET  ""``              what is spent, reserved and left, every budget, what waits, what a budget can be for
* ``GET  /history``        every decision with the old and the new values
* ``GET  /{seq}/periods``  this period and the ones before it
* ``POST ""``              a new amount; more money needs a named person and the amount typed again
* ``POST /{seq}/pause``    at once
* ``POST /{seq}/continue`` and ``/{seq}/remove``   a named person, typed again

Only for the platform administrator. Nothing here orders anything or raises the approved limit of the installation.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.contracts import AnswerTimestamp
from brain_nexus.core.spending_budgets import SpendingBudgets
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.client_spending_router import CODE, ID, call

Scope = Literal["global", "provider", "client", "brand", "automation", "workflow"]
Period = Literal["day", "week", "month"]
Provider = Literal["openai", "elevenlabs", "heygen"]
Kind = Literal["whatsapp", "shorts", "longform", "static", "carousel"]
MOST = 1_500_000_000  # the database refuses more (0128)


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SpendingBudgetSet(_In):
    scope: Scope
    provider_id: Provider | None = None
    client_id: str | None = Field(default=None, pattern=ID)
    brand_id: str | None = Field(default=None, pattern=ID)
    automation_id: str | None = Field(default=None, pattern=ID)
    workflow_kind: Kind | None = None
    period: Period
    max_microcredits: int = Field(ge=1, le=MOST)
    per_piece_max_microcredits: int | None = Field(default=None, ge=1, le=MOST, description="the most one piece may cost of it; absent: no own limit")
    warn_percents: list[int] = Field(default_factory=list, max_length=5, description="1 to 99; a warning once for each in a period")
    ends_on: date | None = Field(default=None, description="its last day (UTC); absent: it begins again with each period")
    version: int = Field(ge=0, description="the version that was shown; 0: there is no budget for this now")
    reason: str = Field(min_length=3, max_length=300)
    full_name: str | None = Field(default=None, max_length=120, description="needed when more money is allowed")
    confirmation: str | None = Field(default=None, max_length=60, description="the amount in USD typed again; needed when more money is allowed")
    code: str | None = CODE


class SpendingBudgetPause(_In):
    reason: str = Field(min_length=3, max_length=300)


class SpendingBudgetLoosen(SpendingBudgetPause):
    full_name: str = Field(min_length=3, max_length=120)
    confirmation: str = Field(min_length=1, max_length=60, description="CONTINUE or REMOVE")
    code: str | None = CODE


class SpendingSums(BaseModel):
    spent_microcredits: int
    reserved_microcredits: int = Field(description="ordered, the bill is not known yet")
    unclear_microcredits: int = Field(description="ordered, and nobody knows yet whether it was charged; counts as spent")
    held_microcredits: int = Field(description="set aside for pieces that are being made")


class SpendingNamedSums(SpendingSums):
    id: str
    name: str


class SpendingPeriodTotals(SpendingSums):
    period: Period
    period_start: AnswerTimestamp
    period_end: AnswerTimestamp
    providers: list[SpendingNamedSums]
    clients: list[SpendingNamedSums]
    workflows: list[SpendingNamedSums]
    tests: SpendingSums = Field(description="real orders that belong to no client: tests of the owner and evaluation")


class SpendingCeilings(BaseModel):
    openai_microcredits: int
    elevenlabs_microcredits: int
    heygen_microcredits: int
    total_microcredits: int


class SpendingBudget(SpendingSums):
    seq: int
    version: int
    scope: Scope
    label: str
    provider_id: str | None
    client_id: str | None
    client_brand_id: str | None
    automation_id: str | None
    workflow_kind: str | None
    period: Period
    max_microcredits: int
    per_piece_max_microcredits: int | None
    warn_percents: list[int]
    ends_at: AnswerTimestamp | None
    paused: bool
    state: Literal["active", "reached", "paused", "over"]
    period_start: AnswerTimestamp
    period_end: AnswerTimestamp
    left_microcredits: int
    used_percent: int
    human_name: str
    reason: str
    created_at: AnswerTimestamp


class SpendingWait(BaseModel):
    client: str
    kind: str
    since: AnswerTimestamp
    reasons: list[str]


class SpendingChoice(BaseModel):
    id: str
    name: str


class SpendingAutomationChoice(BaseModel):
    automation_id: str
    name: str


class SpendingBrandChoice(BaseModel):
    brand_id: str
    name: str
    automations: list[SpendingAutomationChoice]


class SpendingClientChoice(BaseModel):
    client_id: str
    name: str
    brands: list[SpendingBrandChoice]


class SpendingOptions(BaseModel):
    clients: list[SpendingClientChoice]
    workflows: list[SpendingChoice]
    providers: list[SpendingChoice]


class SpendingBudgetsOut(BaseModel):
    now: AnswerTimestamp
    totals: list[SpendingPeriodTotals]
    ceilings: SpendingCeilings = Field(description="what the owner or the two people of this server approved, for everything ever ordered; no budget raises it")
    server: bool
    budgets: list[SpendingBudget]
    not_set: list[str]
    waiting: list[SpendingWait]
    options: SpendingOptions
    may_raise: bool
    why_not: str | None
    code_needed: bool
    command: str | None


class SpendingBudgetValues(BaseModel):
    max_microcredits: int
    per_piece_max_microcredits: int | None
    warn_percents: list[int]
    ends_at: AnswerTimestamp | None
    paused: bool


class SpendingDecision(BaseModel):
    seq: int
    label: str
    scope: Scope
    period: Period
    version: int
    change: Literal["set", "raised", "lowered", "changed", "paused", "continued", "removed"]
    more_money: bool
    human_name: str
    reason: str
    created_at: AnswerTimestamp
    before: SpendingBudgetValues | None
    after: SpendingBudgetValues | None


class SpendingHistory(BaseModel):
    items: list[SpendingDecision]
    next_before: int | None


class SpendingPastPeriod(BaseModel):
    period_start: AnswerTimestamp
    period_end: AnswerTimestamp
    max_microcredits: int | None
    used_microcredits: int


class SpendingPastPeriods(BaseModel):
    items: list[SpendingPastPeriod]


def build_spending_budgets_router(svc: Any, budgets: SpendingBudgets | None = None) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/spending-budgets", tags=["spending-budgets"], responses=STANDARD_ERRORS)
    b = budgets or SpendingBudgets(svc.db, svc.settings)

    @r.get("", response_model=SpendingBudgetsOut)
    def view(authorization: str | None = Header(default=None)):
        return call(b.view, svc.principal(authorization))

    @r.get("/history", response_model=SpendingHistory)
    def history(before: int | None = Query(default=None, ge=1), limit: int = Query(default=50, ge=1, le=200),
                authorization: str | None = Header(default=None)):
        return call(b.history, svc.principal(authorization), before, limit)

    @r.get("/{seq}/periods", response_model=SpendingPastPeriods)
    def periods(seq: int, count: int = Query(default=12, ge=1, le=60), authorization: str | None = Header(default=None)):
        return call(b.periods, svc.principal(authorization), seq, count)

    @r.post("", status_code=201, response_model=SpendingBudgetsOut)
    def set_budget(body: SpendingBudgetSet, authorization: str | None = Header(default=None)):
        return call(b.set, svc.principal(authorization), **body.model_dump())

    @r.post("/{seq}/pause", status_code=201, response_model=SpendingBudgetsOut)
    def pause(seq: int, body: SpendingBudgetPause, authorization: str | None = Header(default=None)):
        return call(b.pause, svc.principal(authorization), seq, reason=body.reason)

    @r.post("/{seq}/continue", status_code=201, response_model=SpendingBudgetsOut)
    def resume(seq: int, body: SpendingBudgetLoosen, authorization: str | None = Header(default=None)):
        return call(b.resume, svc.principal(authorization), seq, **body.model_dump())

    @r.post("/{seq}/remove", status_code=201, response_model=SpendingBudgetsOut)
    def remove(seq: int, body: SpendingBudgetLoosen, authorization: str | None = Header(default=None)):
        return call(b.end, svc.principal(authorization), seq, **body.model_dump())

    return r


__all__ = ["build_spending_budgets_router"]
