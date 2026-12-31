"""The topic queue of a brand (Mission 48, B-18; PROPOSED beyond RC4; sandbox, pre-T00). Rules live in ``workflows.automation.topic_desk``.

``GET  /topics``                             the subjects, page by page, with reason, sources and state; the automations that take from the queue
``POST /topics``                             add subjects (at most 200 at once; the queue has no limit); each waits for another person
``POST /topics/decisions``                   approve or refuse the subjects named (1 to 100)
``POST /topics/{id}/withdraw``               take one out
``POST /topics/{id}/put-back``               the subject of a run that stopped waits again
``POST /topics/{id}/order``                  priority, or one place up or down, first or last
``PUT  /topics/automations/{id}/level``      below how many approved subjects the program looks for new ones
``POST /topics/automations/{id}/suggestions`` look for new ones now; they wait like all others
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.clients import ClientError
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.service import SandboxError

State = Literal["proposed", "approved", "scheduled", "used", "rejected", "withdrawn", "expired"]
Source = Literal["person", "list", "knowledge", "intelligence", "calendar"]
Pipeline = Literal["whatsapp", "carousel", "shorts", "longform", "static"]


class TopicReference(BaseModel):
    ref: str
    title: str | None = None
    says: str | None = None
    source_label: str | None = None


class QueuedTopic(BaseModel):
    topic_id: str
    subject: str
    language: str
    pipeline: str | None = Field(default=None, description="the kind of piece; none: any kind")
    state: State
    state_note: str | None = None
    priority: int
    use_by: str | None = None
    source: Source
    source_label: str
    reason: str | None = None
    refs: list[TopicReference]
    property_id: str | None = None
    automation_id: str | None = Field(default=None, description="only this automation takes it; none: any that uses the queue")
    automation_name: str | None = None
    proposed_by: str
    asked_by: str | None = Field(default=None, description="who asked the program for suggestions")
    proposed_at: str
    decided_by: str | None = None
    decided_at: str | None = None
    decision_note: str | None = None
    run_id: str | None = None
    run_automation_id: str | None = Field(default=None, description="the automation whose run took it")
    run_status: str | None = None
    run_reason: str | None = None
    content_id: str | None = None
    taken_at: str | None = None
    used_at: str | None = None
    tries: int
    may_decide: bool
    why_not: str | None = None
    why_not_text: str | None = None
    may_withdraw: bool
    may_put_back: bool
    may_order: bool


class TopicAutomation(BaseModel):
    automation_id: str
    name: str
    status: str
    source: Literal["list", "queue"] = Field(description="list: its own list first; queue: also the subjects of the brand for any automation")
    left: int
    suggested: int = Field(description="proposals that wait for a decision")
    level: int | None = None
    level_to: int | None = None
    level_by: str | None = None
    may_set: bool


class TopicList(BaseModel):
    tenant_id: str
    brand_id: str
    items: list[QueuedTopic]
    total: int
    limit: int
    offset: int
    counts: dict[State, int]
    can_add: bool
    can_decide: bool
    automations: list[TopicAutomation]


class AddedTopic(BaseModel):
    topic_id: str
    subject: str


class NotAddedTopic(BaseModel):
    subject: str
    code: str
    why: str
    same_as: str | None = None


class TopicsAdded(BaseModel):
    added: list[AddedTopic]
    refused: list[NotAddedTopic]


class NotDecidedTopic(BaseModel):
    topic_id: str
    subject: str | None = None
    code: str
    why: str


class TopicsDecided(BaseModel):
    decision: Literal["approved", "rejected"]
    done: list[str]
    refused: list[NotDecidedTopic]


class TopicSuggestions(TopicsAdded):
    automation_id: str
    ready: int = Field(description="approved subjects that are left")
    waiting: int = Field(description="proposals that wait for a decision")
    level: int | None = None
    level_to: int | None = None
    reason: str | None = Field(default=None, description="why nothing, or not enough, was found")


class _TopicBrand(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    tenant_id: str | None = Field(default=None, max_length=63)
    brand_id: str = Field(min_length=1, max_length=128)


class TopicIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    subject: str = Field(min_length=1, max_length=400)
    reason: str | None = Field(default=None, min_length=3, max_length=1000)
    priority: int | None = Field(default=None, ge=1, le=3)
    use_by: date | None = Field(default=None, description="after this day the subject leaves the queue")


class TopicsIn(_TopicBrand):
    subjects: list[TopicIn] = Field(min_length=1, max_length=200)
    automation_id: str | None = Field(default=None, max_length=64)
    property_id: str | None = Field(default=None, max_length=128)
    pipeline: Pipeline | None = None
    language: str | None = Field(default=None, pattern=r"^[a-z]{2,3}$")
    reason: str | None = Field(default=None, min_length=3, max_length=1000)
    references: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(default=[], max_length=20, description="notes the subjects rest on")


class TopicDecisionIn(_TopicBrand):
    topic_ids: list[Annotated[str, Field(max_length=64)]] = Field(min_length=1, max_length=100, description="every subject by name; there is no approval of all")
    decision: Literal["approved", "rejected"]
    note: str | None = Field(default=None, max_length=500, description="needed for a refusal")


class TopicWithdrawIn(_TopicBrand):
    note: str = Field(min_length=3, max_length=500)


class TopicPutBackIn(_TopicBrand):
    pass


class TopicOrderIn(_TopicBrand):
    priority: int | None = Field(default=None, ge=1, le=3)
    move: Literal["first", "up", "down", "last"] | None = None
    automation_id: str | None = Field(default=None, max_length=64, description="move among the subjects of this automation")


class TopicLevelIn(_TopicBrand):
    level: int | None = Field(default=None, ge=1, le=500)
    level_to: int | None = Field(default=None, ge=1, le=1000)


class TopicSuggestionsIn(_TopicBrand):
    pass


def build_topics_router(svc: Any) -> APIRouter:
    from brain_nexus.workflows.automation.store import AutomationStore
    from brain_nexus.workflows.automation.topic_desk import TopicDesk

    r = APIRouter(prefix="/sandbox/v1/topics", tags=["topics"], responses=STANDARD_ERRORS)
    x = TopicDesk(AutomationStore(svc.db, svc.settings))

    def call(fn: Any, authorization: str | None, *a: Any, **kw: Any) -> Any:
        try:
            return fn(svc.principal(authorization, client_ok=True), *a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    @r.get("", response_model=TopicList)
    def topics(brand_id: str, tenant_id: str | None = None, state: Annotated[list[State], Query(max_length=7)] = [],  # noqa: B006 - FastAPI reads it once
               automation_id: str | None = None, q: Annotated[str | None, Query(max_length=100)] = None, limit: Annotated[int, Query(ge=1, le=200)] = 50,
               offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.view, authorization, brand_id, tenant_id, states=state, automation_id=automation_id, q=q, limit=limit, offset=offset)

    @r.post("", response_model=TopicsAdded, status_code=201)
    def add(body: TopicsIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.add, authorization, body.model_dump())

    @r.post("/decisions", response_model=TopicsDecided)
    def decide(body: TopicDecisionIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.decide, authorization, body.model_dump())

    @r.post("/{topic_id}/withdraw", response_model=QueuedTopic)
    def withdraw(topic_id: str, body: TopicWithdrawIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.withdraw, authorization, topic_id, body.model_dump())

    @r.post("/{topic_id}/put-back", response_model=QueuedTopic)
    def put_back(topic_id: str, body: TopicPutBackIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.put_back, authorization, topic_id, body.model_dump())

    @r.post("/{topic_id}/order", response_model=QueuedTopic)
    def order(topic_id: str, body: TopicOrderIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.order, authorization, topic_id, body.model_dump())

    @r.put("/automations/{automation_id}/level", response_model=TopicAutomation)
    def level(automation_id: str, body: TopicLevelIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.set_level, authorization, automation_id, body.model_dump())

    @r.post("/automations/{automation_id}/suggestions", response_model=TopicSuggestions)
    def suggestions(automation_id: str, body: TopicSuggestionsIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.refill, authorization, automation_id, body.model_dump())

    return r


__all__ = ["build_topics_router"]
