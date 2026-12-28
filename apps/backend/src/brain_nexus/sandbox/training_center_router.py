"""``GET /sandbox/v1/training-center`` and ``/training-center/feedback`` (Mission 45; PROPOSED): read only, one brand.

Rules in ``memory.training_center``. The caller is narrowed to the brand as in the playground: a platform administrator names the client,
and that look is recorded; anybody else reads a brand of their own organization.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.memory import training_center as T
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.intelligence_ops_router import guarded
from brain_nexus.sandbox.knowledge_playground import reader
from brain_nexus.sandbox.service import SandboxError

About = Literal["piece", "reference", "knowledge", "instruction"]
State = Literal["open", "waiting", "applied", "closed", "counted"]


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CenterDocuments(_Out):
    in_use: int
    expired: int
    not_yet_valid: int
    archived: int
    not_ready: int
    to_approve: int
    failed: int
    ai_undecided: int  # in use, but nobody said yet whether AI may read it: AI does not
    changed_at: str | None


class CenterWork(_Out):
    running: int
    last_finished_at: str | None


class CenterSources(_Out):
    active: int
    paused: int
    failing: int
    last_read_at: str | None = Field(description="null: no source was ever read")


class CenterKnown(_Out):
    category: int
    client: int
    brand: int
    market: int
    rules: int
    voice: bool
    learning: int
    results: int
    plans: int  # approved calendar entries, search words and seasons


class CenterPiece(_Out):
    execution_id: str
    title: str | None
    used_at: str
    given: int
    named: int


class CenterQuestions(_Out):
    n: int
    last_at: str | None


class CenterReferences(_Out):
    approved: int
    waiting: int


class CenterLearning(_Out):
    waiting: int
    applied: int


class CenterFeedback(_Out):
    total: int
    open: int
    more: bool = Field(description="true: there is more than was counted here; the figures are 'at least'")


class TrainingCenter(_Out):
    tenant_id: str
    brand_id: str
    team: bool = Field(description="false: a read-only account of the client; null figures are kept for the team")
    documents: CenterDocuments
    work: CenterWork
    sources: CenterSources
    client_knowledge_allowed: bool
    known: CenterKnown | None
    last_pieces: list[CenterPiece]
    questions_30_days: CenterQuestions
    references: CenterReferences
    memory_waiting: int | None
    instruction_drafts: int | None
    learning: CenterLearning | None
    feedback: CenterFeedback


class FeedbackLedTo(_Out):
    state: State
    text: str
    to: str | None
    ref: str | None


class FeedbackRow(_Out):
    id: str
    about: About
    kind: str
    kind_text: str
    said: str | None
    at: str
    practice: bool
    yours: bool
    subject: str | None
    version: int | None
    ref: str | None
    led_to: FeedbackLedTo


class AllFeedback(_Out):
    tenant_id: str
    brand_id: str
    team: bool
    items: list[FeedbackRow]
    matching: int
    total: int
    open: int
    counts: dict[str, int]
    more: bool


def build_training_center_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/training-center", tags=["intelligence"], responses=STANDARD_ERRORS)

    def who(authorization: str | None, tenant_id: str | None, brand_id: str) -> tuple[Any, str]:
        p, tenant = guarded(reader, svc.db, svc.settings, svc.principal(authorization, client_ok=True), tenant_id, brand_id)
        with svc.db.scoped(tenant, brand_id) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE tenant_id = :t AND brand_id = :b"), {"t": tenant, "b": brand_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return p, tenant

    @r.get("", response_model=TrainingCenter, operation_id="training_center")
    def training_center(brand_id: Annotated[str, Query(min_length=1, max_length=128)], tenant_id: Annotated[str | None, Query(max_length=128)] = None,
                        authorization: Annotated[str | None, Header()] = None) -> Any:
        p, tenant = who(authorization, tenant_id, brand_id)
        return guarded(T.overview, svc.db, svc.settings, p, tenant, brand_id)

    @r.get("/feedback", response_model=AllFeedback, operation_id="all_feedback")
    def all_feedback(brand_id: Annotated[str, Query(min_length=1, max_length=128)], tenant_id: Annotated[str | None, Query(max_length=128)] = None,
                     about: About | None = None, state: State | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 50,
                     offset: Annotated[int, Query(ge=0, le=5000)] = 0, authorization: Annotated[str | None, Header()] = None) -> Any:
        p, tenant = who(authorization, tenant_id, brand_id)
        out = guarded(T.feedback, svc.db, p, tenant, brand_id, about=about, state=state, limit=limit, offset=offset)
        agents = svc.brain.registry.agents
        for x in out["items"]:
            if x["about"] == "instruction":  # the page names the agent, not its number
                x["subject"] = agents[x["ref"]].name if x["ref"] in agents else None
        return out

    return r


__all__ = ["build_training_center_router"]
