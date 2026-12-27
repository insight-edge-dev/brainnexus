"""Mission 45 (PROPOSED): what each piece asks its reader to do, with the counted clicks and results beside it. Read only; the entries are
written through ``/sandbox/v1/registries/next_step``. Nothing is published."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text

from brain_nexus.publishing import next_steps
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

Purpose = Literal["none", "resource", "comparison", "inquiry", "registration"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StepFigures(_M):
    how: Literal["reported", "by_hand"]
    clicks: int
    results: int


class StepValue(_M):
    purpose: Purpose
    need: str
    step: str | None = None
    words: str | None = None
    where: Literal["text", "description", "spoken"] | None = None
    destination: str | None = None
    notice: str | None = None


class StepEntry(_M):
    entry_id: str
    status: Literal["ACTIVE", "PENDING_REVIEW", "REJECTED"]
    value: StepValue
    author_id: str
    created_at: str


class StepPiece(_M):
    content_id: str
    title: str
    platform: Literal["whatsapp", "youtube"]
    format: str | None
    says: str | None
    entry: StepEntry | None
    figures: list[StepFigures] | None


class StepGroup(_M):
    purpose: Purpose
    label: str
    pieces: int
    measured: int
    figures: list[StepFigures]


class StepWord(_M):
    key: str
    label: str


class NextSteps(_M):
    brand_id: str
    pieces: list[StepPiece]
    purposes: list[StepWord]
    places: list[StepWord]
    groups: list[StepGroup]


def build_growth_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1", tags=["growth"])

    @r.get("/next-steps", response_model=NextSteps)
    def steps(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"), {"b": b, "t": p.scope.tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return next_steps.view(svc.db, p.scope.tenant_id, b)

    return r
