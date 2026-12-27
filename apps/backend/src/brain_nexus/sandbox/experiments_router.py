"""Planned comparisons of two versions (Mission 45, blocker RL07). Rules live in ``memory.experiments``.

``GET /learning/experiments`` · ``POST /learning/experiments`` (plan) · ``/{id}/approve`` (another person) · ``/{id}/pieces`` (a prepared
publication joins; the system drew its version) · ``/{id}/promote`` (only when the platform's figures carry it) · ``/{id}/stop``.
No body has a field for a result, a group or a sample: an extra field is refused.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.clients import ClientError
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.service import SandboxError

Arm = Literal["A", "B"]


class ExperimentPiece(BaseModel):
    place: int
    arm: Arm
    job_id: str
    title: str | None = None
    state: str
    practice: bool
    published_on: str | None = None
    counts_through: str | None = Field(default=None, description="the last day that counts, YYYY-MM-DD")
    value: float | None = Field(default=None, description="from the platform's own report for exactly these days; null: not there")


class ExperimentResult(BaseModel):
    state: Literal["collecting", "no_difference", "difference"]
    text: str
    measured_a: int
    measured_b: int
    needed: int
    practice: bool
    mean_a: float | None = None
    mean_b: float | None = None
    difference: float | None = None
    low: float | None = None
    high: float | None = None
    better: Arm | None = None
    may_be_put_forward: bool


class ActionTest(BaseModel):
    """Only for two calls to action compared by results: the same figures with the people who left."""
    state: Literal["COLLECTING", "NO_DIFFERENCE", "PEOPLE_LEAVE", "LEAVING_NOT_MEASURED", "PRACTICE_ONLY", "PROVEN", "NOT_THIS_TEST", "NOT_CHECKED"]
    text: str
    may_be_put_forward: bool


class ExperimentEvent(BaseModel):
    kind: Literal["approved", "stopped", "promoted"]
    note: str
    by: str
    at: str


class Experiment(BaseModel):
    experiment_id: str
    tenant_id: str
    brand_id: str
    account_id: str
    format: str
    question: str
    variable: str
    variable_label: str
    version_a: str
    version_b: str
    metric: str
    metric_label: str
    window_days: int
    pieces_per_version: int
    created_by: str
    created_at: str
    state: Literal["waiting_for_approval", "collecting", "no_difference", "difference", "stopped", "put_forward"]
    next_version: Arm | None = None
    pieces: list[ExperimentPiece]
    result: ExperimentResult
    action_test: ActionTest | None = None
    events: list[ExperimentEvent]
    proposal_id: str | None = None


class ExperimentChoice(BaseModel):
    key: str
    label: str


class ExperimentAccount(BaseModel):
    account_id: str
    name: str


class ExperimentJob(BaseModel):
    job_id: str
    account_id: str
    format: str
    title: str | None = None
    practice: bool


class ExperimentList(BaseModel):
    tenant_id: str
    brand_id: str
    items: list[Experiment]
    can_join: list[ExperimentJob]
    accounts: list[ExperimentAccount]
    variables: list[ExperimentChoice]
    metrics: list[ExperimentChoice]
    fewest_pieces: int


class _Brand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: str | None = Field(default=None, max_length=63)
    brand_id: str = Field(min_length=1, max_length=128)


class ExperimentIn(_Brand):
    account_id: str = Field(min_length=1, max_length=128)
    format: str = Field(min_length=1, max_length=40)
    question: str = Field(min_length=10, max_length=500)
    variable: str = Field(max_length=40)
    version_a: str = Field(min_length=5, max_length=300)
    version_b: str = Field(min_length=5, max_length=300)
    metric: str = Field(max_length=64)
    window_days: int = Field(ge=1, le=28)
    pieces_per_version: int = Field(ge=2, le=200)


class ExperimentNoteIn(_Brand):
    note: str = Field(min_length=3, max_length=500)


class ExperimentPieceIn(_Brand):
    job_id: uuid.UUID


def build_experiments_router(svc: Any) -> APIRouter:
    from brain_nexus.memory.experiments import Experiments
    from brain_nexus.memory.learning_center import LearningCenter

    r = APIRouter(prefix="/sandbox/v1/learning/experiments", tags=["learning"], responses=STANDARD_ERRORS)
    x = Experiments(LearningCenter(svc.db, svc.settings), brain=svc.brain)

    def call(fn: Any, authorization: str | None, *a: Any, **kw: Any) -> Any:
        try:
            return fn(svc.principal(authorization), *a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    @r.get("", response_model=ExperimentList)
    def items(brand_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.view, authorization, brand_id, tenant_id)

    @r.post("", response_model=Experiment, status_code=201)
    def plan(body: ExperimentIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.create, authorization, body.model_dump())

    @r.post("/{experiment_id}/approve", response_model=Experiment)
    def approve(experiment_id: str, body: ExperimentNoteIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.approve, authorization, experiment_id, body.model_dump())

    @r.post("/{experiment_id}/pieces", response_model=Experiment)
    def join(experiment_id: str, body: ExperimentPieceIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.join, authorization, experiment_id, body.model_dump(mode="json"))

    @r.post("/{experiment_id}/promote", response_model=Experiment)
    def promote(experiment_id: str, body: ExperimentNoteIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.promote, authorization, experiment_id, body.model_dump())

    @r.post("/{experiment_id}/stop", response_model=Experiment)
    def stop(experiment_id: str, body: ExperimentNoteIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(x.stop, authorization, experiment_id, body.model_dump())

    return r


__all__ = ["build_experiments_router"]
