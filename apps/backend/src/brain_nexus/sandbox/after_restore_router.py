"""What a person compares after a backup was put back (Mission 45, T081; sandbox, pre-T00): ``/sandbox/v1/after-restore``.

A publisher decides about posts and accounts, a billing approver of the client about orders and paid runs. Nothing is sent or ordered
here: a release only lets the usual gates decide again.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Path, Request
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.after_restore import AfterRestore
from brain_nexus.publishing.engine.factory import services_of
from brain_nexus.sandbox.category_router import STANDARD_ERRORS, UUID_RE
from brain_nexus.sandbox.owner_decision_router import _call

Auth = Annotated[str | None, Header()]


class RestoredItem(BaseModel):
    hold_id: str
    kind: Literal["publication", "account", "paid_run", "orders"]
    ref: str
    brand_id: str | None
    brand_name: str | None
    platform: str | None
    account_name: str | None
    handle: str | None
    planned_for: str | None
    file: str | None
    attempts: int | None = Field(description="how often it had been sent when the backup was made")
    started_by: str | None
    started_at: str | None
    most_micro_usd: int | None
    last_known_at: str | None = Field(description="the last post of this account, or the last order of this client, that the backup knows of")
    held_at: str
    state: Literal["waiting", "released", "done", "settled"] = Field(description="settled: the post was closed through its own work order")
    compared: str | None
    decided_by: str | None
    decided_at: str | None
    you_may_decide: bool


class RestoredList(BaseModel):
    checked: bool = Field(description="false: this database is a restored copy and post-restore has not run, so nothing goes out at all")
    waiting: list[RestoredItem]
    more: bool = Field(description="more than these wait")
    earlier: list[RestoredItem]


class RestoredDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["release", "done"]
    compared: str = Field(min_length=10, max_length=500, description="where the person looked and what was there")
    platform_ref: str | None = Field(default=None, min_length=1, max_length=120, description="done, for a post: its number on the platform, which the platform confirms")


def build_after_restore_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/after-restore", tags=["publishing"], responses=STANDARD_ERRORS)
    store = AfterRestore(svc.db, svc.settings)

    @r.get("", response_model=RestoredList)
    def after_restore(authorization: Auth = None) -> dict[str, Any]:
        return _call(store.view, svc.principal(authorization))

    @r.post("/{hold_id}/decide", response_model=RestoredItem)
    def decide_after_restore(hold_id: Annotated[str, Path(pattern=UUID_RE)], body: RestoredDecisionIn, request: Request, authorization: Auth = None) -> dict[str, Any]:
        engine = services_of(request.app, svc.db, svc.settings).engine
        return _call(store.decide, svc.principal(authorization), hold_id, engine, decision=body.decision, compared=body.compared, platform_ref=body.platform_ref)

    return r


__all__ = ["build_after_restore_router"]
