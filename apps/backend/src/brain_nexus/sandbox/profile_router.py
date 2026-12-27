"""``GET`` and ``PUT /sandbox/v1/me/profile`` (Mission 45; PROPOSED beyond RC4): the own name, client and brands."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.intelligence_ops_router import guarded


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProfileBrand(_Model):
    brand_id: str
    name: str


class OwnProfileOut(_Model):
    actor_id: str
    display_name: str | None
    version: int | None
    client_name: str | None
    every_brand: bool
    brands: list[ProfileBrand]
    may_rename: bool
    reason: str | None


class OwnNameIn(_Model):
    display_name: str = Field(min_length=1, max_length=200)
    expected_version: int = Field(ge=0)


def build_profile_router(svc: Any) -> APIRouter:
    from brain_nexus.core.own_profile import OwnProfile

    r = APIRouter(prefix="/sandbox/v1/me", tags=["account"], responses=STANDARD_ERRORS)
    store = OwnProfile(svc.db, svc.settings)

    @r.get("/profile", response_model=OwnProfileOut)
    def profile(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return guarded(store.read, svc.principal(authorization, client_ok=True))

    @r.put("/profile", response_model=OwnProfileOut)
    def rename(body: OwnNameIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return guarded(store.rename, svc.principal(authorization), body.display_name, body.expected_version)

    return r


__all__ = ["build_profile_router"]
