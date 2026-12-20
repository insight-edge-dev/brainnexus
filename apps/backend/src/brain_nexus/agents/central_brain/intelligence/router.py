"""GET /sandbox/v1/brain/intelligence/tasks: read-only readiness of the intelligence tasks (Batch 6 lane B).

Static data only (no provider, DB or registry write). Internal principals only, like ``/sandbox/v1/providers``.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict

from brain_nexus.agents.central_brain.intelligence import BrainTaskReadiness, readiness_list
from brain_nexus.core.contracts import format_utc, utc_now_ms


class BrainTaskReadinessList(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    items: tuple[BrainTaskReadiness, ...]
    model_ready: int
    live_validated: int
    real_provider_calls: Literal[0] = 0
    checked_at: str
    synthetic: Literal[True] = True


def build_brain_intelligence_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/brain/intelligence")

    @r.get("/tasks", response_model=BrainTaskReadinessList)
    def tasks(authorization: str | None = Header(default=None)) -> BrainTaskReadinessList:
        svc.principal(authorization)  # internal principals only (a client principal is refused)
        items = tuple(readiness_list())
        return BrainTaskReadinessList(items=items, model_ready=sum(i.model_ready for i in items),
                                      live_validated=sum(i.live_validated for i in items),
                                      checked_at=format_utc(utc_now_ms()))

    return r


__all__ = ["BrainTaskReadinessList", "build_brain_intelligence_router"]
