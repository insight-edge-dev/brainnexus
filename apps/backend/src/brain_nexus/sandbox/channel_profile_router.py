"""``/sandbox/v1/accounts/{account_id}/profile``: what a channel says about itself, who looks after it and who can get it back
(Mission 45, C045). The rules are in ``core.channel_profiles``."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.channel_profiles import ChannelProfiles
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call
from brain_nexus.sandbox.work_control_router import ID


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0, description="the newest version the person saw; 0: there is none")
    description: str = Field(min_length=10, max_length=1000)
    promise: str | None = Field(default=None, max_length=300, description="what people get from the channel; empty: not written yet")
    rhythm: str | None = Field(default=None, max_length=200, description="how often it posts, in words")
    series: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(default_factory=list, max_length=10, description="names of its recurring series")
    behind_it: str | None = Field(default=None, max_length=300, description="who runs the channel and whom it works with")
    links: list[str] = Field(default_factory=list, max_length=10, description="pages the brand has approved")
    platform_identity: str | None = Field(default=None, min_length=3, max_length=200, description="the name or number of the account at the platform")
    looks_after: str = Field(pattern=ID)
    recovery_owner: str = Field(pattern=ID)
    recovery_second: str = Field(pattern=ID)


class ProfileDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    approve: bool
    note: str | None = Field(default=None, max_length=500)


class ProfilePerson(BaseModel):
    part: Literal["looks_after", "recovery_owner", "recovery_second"]
    actor_id: str
    name: str
    active: bool = Field(description="false: has left the team or may not work for this brand any more")


class ProfileVersion(BaseModel):
    version: int
    description: str
    promise: str | None
    rhythm: str | None
    series: list[str]
    behind_it: str | None
    links: list[str]
    platform_identity: str | None
    people: list[ProfilePerson]
    state: Literal["proposed", "approved", "refused", "replaced"]
    written_by: str
    written_by_name: str
    written_at: str
    decided_by_name: str | None
    decided_at: str | None
    decision_note: str | None


class ProfilePick(BaseModel):
    actor_id: str
    name: str


class ProfilePage(BaseModel):
    url: str
    state: str


class ProfileConnected(BaseModel):
    identity: str
    title: str | None


class ProfileDraft(BaseModel):
    """Words a work run has suggested. They count for nothing until a person writes them into a version and another one approves it."""

    promise: str
    rhythm: str | None
    series: list[str]
    names_who_is_behind_it: bool | None = Field(description="whether the approved guidelines of the brand say who is behind it; null: not known")
    run: str
    at: str


class ProfileAllowed(BaseModel):
    allowed: bool
    reason: str | None


class ProfileActions(BaseModel):
    write: ProfileAllowed
    decide: ProfileAllowed


class ChannelProfileOut(BaseModel):
    account_id: str
    name: str
    platform: str
    handle: str
    brand_id: str
    version: int = Field(description="of the newest text, whatever was decided about it; 0: there is none")
    current: ProfileVersion | None
    proposed: ProfileVersion | None
    earlier: list[ProfileVersion]
    people: list[ProfilePick]
    pages: list[ProfilePage]
    draft: ProfileDraft | None = Field(description="the newest suggestion of a work run for a channel of this platform; null: none")
    connected_as: ProfileConnected | None = Field(description="the account that is really connected; null: none")
    identity_fits: bool | None = Field(description="null: nothing to compare")
    actions: ProfileActions


def build_channel_profile_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/accounts/{account_id}/profile", tags=["accounts"], responses=STANDARD_ERRORS)
    of = ChannelProfiles(svc.db, svc.settings)

    @r.get("", response_model=ChannelProfileOut)
    def profile(account_id: str, authorization: str | None = Header(default=None)):
        return _call(of.view, svc.principal(authorization), account_id)

    @r.post("", response_model=ChannelProfileOut)
    def write(account_id: str, body: ProfileIn, authorization: str | None = Header(default=None)):
        return _call(of.write, svc.principal(authorization), account_id, **body.model_dump())

    @r.post("/decision", response_model=ChannelProfileOut)
    def decide(account_id: str, body: ProfileDecisionIn, authorization: str | None = Header(default=None)):
        return _call(of.decide, svc.principal(authorization), account_id, **body.model_dump())

    return r


__all__ = ["build_channel_profile_router"]
