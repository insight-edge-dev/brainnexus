"""/sandbox/v1/platform/media-store: the second place of finished media on a server (Mission 47; PROPOSED ADR-0084; beyond RC4).

The Super Admin connects the account once and sees what is used. From then on every finished piece is stored there by itself; nobody confirms
a file. No key and no account name is answered."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.media import store_activation as sa
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call


class StoreProblem(BaseModel):
    code: str
    text: str


class StoreLimits(BaseModel):
    max_uploads: int
    max_total_bytes: int
    max_file_bytes: int
    expires_at: str | None
    created_at: str


class MediaStoreView(BaseModel):
    switched_on: bool = Field(description="the switch and the place for the keys belong to whoever runs the server")
    keys_present: bool
    open: bool = Field(description="finished pieces are stored there now")
    problems: list[StoreProblem]
    limits: StoreLimits | None
    uploads_used: int
    bytes_stored: int


class MediaStoreConnect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    uploads: int = Field(ge=1, le=1_000_000)
    total_gb: float = Field(ge=0.001, le=10_000)
    file_mb: int = Field(ge=1, le=67)
    plan_costs_nothing_extra: bool = Field(description="stated by the person; another plan is refused")
    reason: str = Field(min_length=5, max_length=500)


class MediaStoreStop(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=5, max_length=500)


def build_media_store_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/platform/media-store", tags=["platform"], responses=STANDARD_ERRORS)

    @r.get("", response_model=MediaStoreView)
    def look(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(sa.view, svc.db, svc.principal(authorization))

    @r.post("", response_model=MediaStoreView, status_code=201)
    def connect(body: MediaStoreConnect, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Connect the account, or set new limits."""
        return _call(sa.connect, svc.db, svc.settings, svc.principal(authorization), uploads=body.uploads, total_gb=body.total_gb, file_mb=body.file_mb,
                     no_extra_cost=body.plan_costs_nothing_extra, reason=body.reason)

    @r.post("/stop", response_model=MediaStoreView, status_code=201)
    def stop(body: MediaStoreStop, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """No further upload from now on. What lies there stays readable."""
        return _call(sa.disconnect, svc.db, svc.settings, svc.principal(authorization), reason=body.reason)

    return r


__all__ = ["build_media_store_router"]
