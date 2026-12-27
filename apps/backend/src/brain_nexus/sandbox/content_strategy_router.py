"""``/sandbox/v1/content-strategy``: the content strategy of a brand, and ``/sandbox/v1/contract-records`` (Mission 44).

* ``GET  /content-strategy``                      every version of the brand's strategy and which one is in force
* ``GET  /content-strategy/proposal``             suggested values from stored knowledge, with their origin
* ``PUT  /content-strategy/draft``                write the next version, or change the open draft
* ``POST /content-strategy/{id}/submit``          hand it to the client's approver
* ``POST /content-strategy/{id}/decision``        approve or refuse it (never one's own version)
* ``POST /content-strategy/{id}/withdraw``        take a version back; an approved one stops counting at once
* ``GET  /platform/content-strategies``           where every client's brands stand (platform administrator)
* ``GET  /platform/priorities``                  steps, goals and open launches of all clients in one order, with their conflicts (Mission 45)
* ``GET  /content-strategy/priorities``          the same for the brands of the own client
* ``POST /content-strategy/steps``              a step is done, with what shows it, or taken up again
* ``GET  /content-strategy/questions``           which priorities stand against each other, open and decided; ``POST`` asks
* ``POST /content-strategy/questions/{id}/end``  another person decides, or the person who asked takes it back
* ``GET  /content-strategy/days``                the kept plans of the last days; ``POST`` keeps today's again if it changed
* ``GET  /content-strategy/scenarios``           ways to do the plan with the measured numbers, and the kept forecasts with what came
* ``POST /content-strategy/forecasts``           keep one way as the forecast
* ``GET  /platform/release``                     where this installation comes from; unsigned is said as unsigned
* ``GET  /contract-records/{contract}``           stored records in the form of their RC4 contract, with a reason for every
                                                  field that is empty (PROPOSED: the L00 contract review is open)

Rules: ``core.content_strategy`` and ``core.rc4_projection``. Nothing here publishes, calls a provider or costs money.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.audit import AuditUnavailable
from brain_nexus.core.authz import CLIENT_ROLES, Principal
from brain_nexus.core.clients import ClientError, require_platform_admin, target_tenant
from brain_nexus.core.contracts import AnswerTimestamp
from brain_nexus.core.content_strategy import ContentStrategies, Rhythm, Strategy
from brain_nexus.core.plan_records import PlanRecords
from brain_nexus.core.priorities import PriorityList
from brain_nexus.core.taxonomy import db_message
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.service import SandboxError

Contract = Literal["K02", "K03", "K04", "K05", "K06", "K07", "K08", "K09", "K10", "K11", "K15", "K16", "K17", "K18", "K19",
                   "K20", "K21", "K22", "K23", "K24"]
Status = Literal["DRAFT", "SUBMITTED", "APPROVED", "REJECTED", "WITHDRAWN"]


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class StrategyDraftIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    tenant_id: str | None = Field(default=None, min_length=1, max_length=128)
    strategy: Strategy
    valid_from: date | None = None
    valid_to: date | None = None
    from_proposal: bool = False


class StrategyTargetIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    tenant_id: str | None = Field(default=None, min_length=1, max_length=128)


class StrategyDecisionIn(StrategyTargetIn):
    approve: bool
    note: str | None = Field(default=None, min_length=3, max_length=1000)


class StrategyCan(_Out):
    edit: bool
    submit: bool
    decide: bool
    withdraw: bool


class StrategyVersion(_Out):
    strategy_id: str
    ref: str
    tenant_id: str
    brand_id: str
    version: int
    status: Status
    payload: Strategy
    payload_sha256: str
    source: Literal["person", "proposal"]
    basis: dict[str, Any]
    valid_from: str | None
    valid_to: str | None
    expired: bool
    created_by: str
    edited_by: str
    created_at: str
    updated_at: str
    submitted_at: str | None
    decided_by: str | None
    decided_at: str | None
    decision_note: str | None
    can: StrategyCan
    waits_for: str | None
    gaps: list[str] = Field(description="what the plan leaves open")


class StepMarkIn(StrategyTargetIn):
    ref: str = Field(min_length=1, max_length=64)
    done: bool
    evidence: str = Field(min_length=3, max_length=1000, description="what shows it, or why it is open again")
    result: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class QuestionIn(_In):
    tenant_id: str | None = Field(default=None, min_length=1, max_length=128)
    first: str = Field(min_length=1, max_length=300)
    second: str = Field(min_length=1, max_length=300)
    question: str = Field(min_length=3, max_length=500)
    evidence: str = Field(min_length=3, max_length=1000)


class QuestionEndIn(_In):
    tenant_id: str | None = Field(default=None, min_length=1, max_length=128)
    outcome: Literal["first", "second", "both", "withdrawn"]
    reason: str = Field(min_length=3, max_length=1000)


class ForecastIn(StrategyTargetIn):
    strategy_id: str = Field(min_length=1, max_length=64)
    way: Literal["as_planned", "as_measured", "later"]
    reason: str = Field(min_length=3, max_length=1000)


class StepConflict(_Out):
    text: str
    evidence: str


class StepDone(_Out):
    at: str
    by: str
    evidence: str
    result: float | None


class PlanStep(_Out):
    ref: str
    after: list[str]
    waits_for: list[str] = Field(description="the steps before it that are not done")
    done: StepDone | None
    can_mark: bool
    question_id: str | None
    behind: str | None
    tenant_id: str
    brand_id: str
    rank: int
    title: str
    goal: str
    owner: str
    owner_name: str
    due: str
    metric: str
    target: float | None
    state: Literal["late", "this_week", "later", "stopped", "done"]
    strategy_version: int
    approved_by: str
    conflicts: list[StepConflict]


class Priority(_Out):
    ref: str
    waits_for: list[str]
    question_id: str | None = Field(description="the open question that stands against it")
    behind: str | None = Field(description="the priority that comes before it by a decision")
    kind: Literal["step", "goal", "launch", "trial"] = Field(description="trial: a held trial of an instruction, only in the list of the platform")
    tenant_id: str
    client_name: str
    brand_id: str
    brand_name: str
    property_id: str | None
    rank: int
    title: str
    goal: str
    owner: str | None
    owner_name: str | None
    due: str | None
    metric: str
    target: float | None
    unit: str | None
    state: Literal["open", "late", "this_week", "later", "stopped"]
    strategy_version: int | None
    approved_by: str | None
    conflicts: list[StepConflict]
    gaps: list[str] = Field(description="what it lacks to be somebody's task")


class Priorities(_Out):
    as_of: str
    items: list[Priority]
    more: int
    brands_without_steps: int
    incomplete: int = Field(description="how many have no person or no date")


class QuestionCan(_Out):
    decide: bool
    take_back: bool


class PriorityQuestion(_Out):
    question_id: str
    brand_id: str
    first: str
    second: str
    question: str
    evidence: str
    opened_by: str
    opened_at: str
    outcome: Literal["first", "second", "both", "withdrawn"] | None
    reason: str | None
    decided_by: str | None
    decided_at: str | None
    gone: list[str] = Field(description="which of the two are not on the list any more")
    can: QuestionCan
    waits_for: str | None


class PriorityQuestions(_Out):
    open: list[PriorityQuestion]
    ended: list[PriorityQuestion]
    can_ask: bool


class DayItem(_Out):
    ref: str
    kind: Literal["step", "goal", "launch"]
    title: str
    goal: str
    owner: str | None
    owner_name: str | None
    due: str | None
    state: Literal["open", "late", "this_week", "later", "stopped"]
    gaps: list[str]
    waits_for: list[str]
    conflicts: list[StepConflict]
    metric: str
    target: float | None


class DayPlan(_Out):
    day: str
    version: int
    items: list[DayItem]
    kept_by: str
    kept_at: str
    steps: int
    done: int = Field(description="how many of its steps were done by the end of that day")


class DayPlans(_Out):
    brand_id: str
    today: str
    days: list[DayPlan]
    kept: bool | None = Field(description="false: nothing changed since the last one")


class PlanMeasure(_Out):
    days: int
    pieces: int
    per_week: float | None
    why_not: str | None
    branded: int
    other: int = Field(description="for pages without the brand's name")
    unknown: int


class PlanWay(_Out):
    way: Literal["as_planned", "as_measured", "later"]
    per_week: float
    pieces: int
    last_day: str
    fits: bool | None
    channels: list[Rhythm]
    gives_up: str


class PlanBalance(_Out):
    wanted: int | None
    measured: int | None
    pieces: int
    unknown: int
    far_off: bool


class PlanForecast(_Out):
    forecast_id: str
    strategy_version: int
    way: Literal["as_planned", "as_measured", "later"]
    pieces: int
    first_day: str
    last_day: str
    reason: str
    kept_by: str
    kept_at: str
    came: int
    expected_by_now: int
    over: bool


class PlanScenarios(_Out):
    brand_id: str
    strategy_id: str | None
    version: int | None
    first_day: str | None
    last_day: str | None
    measured: PlanMeasure
    ways: list[PlanWay]
    balance: PlanBalance
    forecasts: list[PlanForecast]
    can_keep: bool


class PlanPerson(_Out):
    actor_id: str
    name: str


class StrategyOverview(_Out):
    tenant_id: str
    brand_id: str
    in_force: str | None
    versions: list[StrategyVersion]
    used_by_runs: int
    planned_items: int
    can_write: bool
    next_steps: list[PlanStep] = Field(description="the steps of the version in force")
    team: list[PlanPerson] = Field(description="who can be given a step; empty for a reader")
    note: str


class StrategyBasis(_Out):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    origin: str = Field(alias="from")
    refs: list[str]


class StrategyProposal(_Out):
    tenant_id: str
    brand_id: str
    is_proposal: Literal[True]
    suggested: dict[str, Any]
    basis: dict[str, StrategyBasis]
    open: dict[str, str]
    valid_from: str
    valid_to: str
    note: str


class StrategyRow(_Out):
    tenant_id: str
    client_name: str
    brand_id: str
    brand_name: str
    in_force_version: int | None
    valid_to: str | None
    latest_version: int | None
    latest_status: Status | None


class StrategyRows(_Out):
    items: list[StrategyRow]


class ReleaseNumber(_Out):
    part: Literal["server", "manifest", "specification", "open_work"]
    release: str | None
    text: str


class ReleaseState(_Out):
    release: str
    one_number: bool | None
    numbers: list[ReleaseNumber]
    state: Literal["NO_MANIFEST", "UNSIGNED", "VALID", "INVALID", "CHANGED", "UNKNOWN_KEY", "REVOKED_KEY"]
    text: str
    manifest: dict[str, Any] | None
    signed_at: AnswerTimestamp | None
    key_id: str | None


class ContractRecord(_Out):
    contract: Contract
    record_ref: str
    synthetic: bool
    fields: dict[str, Any]
    not_known: dict[str, str]
    state: str | None = None


class ContractRecords(_Out):
    contract: Contract
    version: str
    review: Literal["PROPOSED: the L00 contract review is open"] = "PROPOSED: the L00 contract review is open"
    sources: dict[str, str]
    items: list[ContractRecord]


def build_content_strategy_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1", tags=["content strategy"], responses=STANDARD_ERRORS)
    store = ContentStrategies(svc.db, svc.settings)
    plans = PlanRecords(svc.db, svc.settings)

    def run(authorization: str | None, fn: Callable[[Principal], Any]) -> Any:
        p = svc.principal(authorization)
        try:
            return fn(p)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        except AuditUnavailable:
            raise SandboxError(503, "AUDIT_UNAVAILABLE", "the audit chain is unavailable; nothing was changed", retryable=True) from None
        except DBAPIError as e:  # the database refused what the code allowed: said plainly, never a 500 with SQL
            if getattr(getattr(e, "orig", None), "sqlstate", None) in ("P0001", "23505", "23514"):
                raise SandboxError(409, "STATE_REFUSED", db_message(e)) from None
            raise

    @r.get("/content-strategy", response_model=StrategyOverview)
    def strategies(brand_id: str = Query(min_length=1, max_length=128), tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: store.overview(p, tenant_id, brand_id))

    @r.get("/content-strategy/proposal", response_model=StrategyProposal)
    def proposal(brand_id: str = Query(min_length=1, max_length=128), tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> Any:
        def go(p: Any) -> Any:
            if p.roles & CLIENT_ROLES:
                raise ClientError(403, "FORBIDDEN", "a viewer reads the strategy; a proposal is for the people who write it")
            return store.proposal(p, tenant_id, brand_id)
        return run(authorization, go)

    @r.put("/content-strategy/draft", response_model=StrategyVersion)
    def save(body: StrategyDraftIn, authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: store.save(p, body.tenant_id, body.brand_id, body.strategy, valid_from=body.valid_from,
                                                      valid_to=body.valid_to, from_proposal=body.from_proposal))

    @r.post("/content-strategy/{strategy_id}/submit", response_model=StrategyVersion)
    def submit(strategy_id: str, body: StrategyTargetIn, authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: store.submit(p, body.tenant_id, body.brand_id, strategy_id))

    @r.post("/content-strategy/{strategy_id}/decision", response_model=StrategyVersion)
    def decide(strategy_id: str, body: StrategyDecisionIn, authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: store.decide(p, body.tenant_id, body.brand_id, strategy_id, body.approve, body.note))

    @r.post("/content-strategy/{strategy_id}/withdraw", response_model=StrategyVersion)
    def withdraw(strategy_id: str, body: StrategyTargetIn, authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: store.withdraw(p, body.tenant_id, body.brand_id, strategy_id))

    @r.get("/platform/content-strategies", response_model=StrategyRows)
    def all_strategies(authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: {"items": store.platform_list(p)})

    @r.get("/platform/priorities", response_model=Priorities)
    def priorities(authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, PriorityList(svc.db, svc.settings).platform)

    @r.get("/content-strategy/priorities", response_model=Priorities)
    def own_priorities(tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: PriorityList(svc.db, svc.settings).own(p, tenant_id))

    @r.post("/content-strategy/steps", response_model=PlanStep)
    def mark_step(body: StepMarkIn, authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: plans.mark(p, body.tenant_id, body.brand_id, body.ref, done=body.done, evidence=body.evidence, result=body.result))

    @r.get("/content-strategy/questions", response_model=PriorityQuestions)
    def questions(tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: plans.questions(p, tenant_id))

    @r.post("/content-strategy/questions", response_model=PriorityQuestions)
    def ask(body: QuestionIn, authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: plans.ask(p, body.tenant_id, body.first, body.second, body.question, body.evidence))

    @r.post("/content-strategy/questions/{question_id}/end", response_model=PriorityQuestions)
    def end_question(question_id: str, body: QuestionEndIn, authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: plans.end(p, body.tenant_id, question_id, body.outcome, body.reason))

    @r.get("/content-strategy/days", response_model=DayPlans)
    def days(brand_id: str = Query(min_length=1, max_length=128), tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: plans.days(p, tenant_id, brand_id))

    @r.post("/content-strategy/days", response_model=DayPlans)
    def keep_day(body: StrategyTargetIn, authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: plans.keep_day(p, body.tenant_id, body.brand_id))

    @r.get("/content-strategy/scenarios", response_model=PlanScenarios)
    def scenarios(brand_id: str = Query(min_length=1, max_length=128), strategy_id: str | None = Query(default=None, max_length=64), tenant_id: str | None = None,
                  authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: plans.scenarios(p, tenant_id, brand_id, strategy_id))

    @r.post("/content-strategy/forecasts", response_model=PlanScenarios)
    def keep_forecast(body: ForecastIn, authorization: str | None = Header(default=None)) -> Any:
        return run(authorization, lambda p: plans.keep_forecast(p, body.tenant_id, body.brand_id, body.strategy_id, body.way, body.reason))

    @r.get("/platform/release", response_model=ReleaseState)
    def release(authorization: str | None = Header(default=None)) -> Any:
        from brain_nexus.core import release_manifest

        def go(p: Any) -> Any:
            require_platform_admin(p)
            return release_manifest.status()
        return run(authorization, go)

    @r.get("/contract-records/{contract}", response_model=ContractRecords)
    def contract_records(contract: Contract, brand_id: str | None = Query(default=None, max_length=128),
                         tenant_id: str | None = None, limit: int = Query(default=20, ge=1, le=100), authorization: str | None = Header(default=None)) -> Any:
        from brain_nexus.core import rc4_projection as rp
        from brain_nexus.core.release_manifest import installed

        def go(p: Any) -> Any:
            if p.roles & CLIENT_ROLES or not p.human:
                raise ClientError(403, "FORBIDDEN", "contract records are for the client's team and the platform administrator")
            t = target_tenant(p, tenant_id)
            if p.scope.brand_id not in (None, brand_id):
                raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
            with svc.db.scoped(t, brand_id) as conn:
                rows = rp.records(conn, t, brand_id, contract, limit=limit, env=svc.settings.env, manifest=installed())
            return {"contract": contract, "version": rp.VERSION, "sources": rp.SOURCES[contract], "items": rows}
        return run(authorization, go)

    return r


__all__ = ["build_content_strategy_router"]
