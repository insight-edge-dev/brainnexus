"""Mission 45 (PROPOSED): what each piece asks its reader to do, with the counted clicks and results beside it, and how the channels of a brand
develop, and its playlists. Read only; the entries are written through ``/sandbox/v1/registries``. Nothing is published."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.publishing import channel_growth, next_steps, platform_rules, playlists, result_origin
from brain_nexus.publishing.registries.store import RegistryStore
from brain_nexus.sandbox.second_person import SecondPerson
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

Purpose = Literal["none", "resource", "comparison", "inquiry", "registration", "follow"]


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
    account_id: str | None = None


class StepEntry(_M, SecondPerson):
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


class GrowthPoint(_M):
    start_at: str
    end_at: str
    value: float | None
    reason: str | None
    run_id: str


class GrowthSeries(_M):
    channel_id: str
    platform: str
    metric: str
    kind: str
    unit: str
    practice: bool
    region: str | None = Field(description="the figure is about this country or region only; null: the whole channel")
    days: int | None
    stands: bool
    points: list[GrowthPoint]
    change: float | None


class GrowthChannel(_M):
    channel_id: str
    platform: str
    label: str | None
    unknown: list[str]
    series: list[GrowthSeries]


class AudienceValue(_M):
    what_was_seen: str
    seen_on: str
    until: str


class AudienceEntry(_M, SecondPerson):
    entry_id: str
    status: Literal["ACTIVE", "PENDING_REVIEW", "REJECTED"]
    value: AudienceValue
    author_id: str
    created_at: str


class AudienceWithdrawn(_M):
    by: str
    at: str
    note: str | None


class AutomaticFormat(_M):
    format: str
    missing: list[Literal["TIMES", "DAY", "AUDIENCE"]]


class GrowthAccount(_M):
    account_id: str
    platform: str
    name: str
    last_day: str | None
    audience: AudienceEntry | None
    withdrawn: AudienceWithdrawn | None
    rules: str | None = None  # why the official rules of the platform hold every real post, or nothing
    automatic: list[AutomaticFormat]


class Invitation(_M):
    content_id: str
    title: str
    platform: Literal["whatsapp", "youtube"]
    status: Literal["ACTIVE", "PENDING_REVIEW", "REJECTED"]
    account_id: str
    words: str
    destination: str
    figures: list[StepFigures] | None


class OriginPiece(_M):
    job_id: str
    platform: str
    title: str
    went_out_at: str | None


class OriginWord(_M, SecondPerson):
    result_id: str
    entry_id: str
    status: Literal["ACTIVE", "PENDING_REVIEW", "REJECTED"]
    job_id: str
    piece: str | None
    basis: str
    author_id: str
    created_at: str


class FoundLater(_M):
    job_id: str
    piece: str | None
    results: int


class ResultOrigins(_M):
    """What people found out later about results of unknown origin. It is in no counted figure."""

    brand_id: str
    pieces: list[OriginPiece]
    words: list[OriginWord]
    found_later: list[FoundLater]


class RulesSeen(_M):
    """What our AI saw on the page. Without a day nobody could read it."""

    platform: str
    topic: Literal["content", "tools"]
    source_url: str
    looked_on: str | None
    sha256: str | None
    read: str
    follows: str | None
    looked_by: str
    reviewed_by: str | None


class RulesValue(_M):
    source_url: str
    looked_on: str
    until: str
    sha256: str
    follows: str
    applies_to: str | None = None
    trading_calls: Literal["allowed", "not_allowed"] | None = Field(default=None, description="whether the rules allow trading signals; null: nobody knows, and then none goes out")


class RulesRecord(_M, SecondPerson):
    entry_id: str
    status: Literal["ACTIVE", "PENDING_REVIEW", "REJECTED"]
    value: RulesValue
    recorded_by: str
    recorded_at: str
    reviewed_by: str | None
    reviewed_at: str | None


class RulesItem(_M):
    platform: str
    platform_label: str
    in_use: bool
    topic: Literal["content", "tools"]
    topic_label: str
    subject_key: str
    hosts: list[str]
    seen: RulesSeen | None
    record: RulesRecord | None
    hold: Literal["PLATFORM_RULES_UNKNOWN", "PLATFORM_RULES_TOO_OLD", "PLATFORM_RULES_CHANGED"] | None
    why: str | None


class PlatformRules(_M):
    """The official rules of each platform (G46-01): who looked, on which day, and what follows for us."""

    brand_id: str
    max_days: int
    items: list[RulesItem]


class ChannelGrowth(_M):
    brand_id: str
    accounts: list[GrowthAccount]
    channels: list[GrowthChannel]
    invitations: list[Invitation]


class PlaylistVideo(_M):
    job_id: str
    account_id: str
    title: str
    practice: bool
    active: bool
    why_not: str | None
    content_id: str | None
    link: str | None


class PlaylistAccount(_M):
    account_id: str
    name: str


class Playlist(_M, SecondPerson):
    """``in_force``: approved, and at least two of its videos are still active."""

    key: str
    entry_id: str
    status: Literal["ACTIVE", "PENDING_REVIEW", "REJECTED"]
    author_id: str
    created_at: str
    decided_by: str | None
    title: str
    about: str
    account_id: str
    videos: list[PlaylistVideo]
    practice: bool
    active_videos: int
    in_force: bool


class PlaylistSuggestion(_M):
    account_id: str
    practice: bool
    title: str
    why: str
    videos: list[str]


class Playlists(_M):
    brand_id: str
    accounts: list[PlaylistAccount]
    videos: list[PlaylistVideo]
    playlists: list[Playlist]
    suggestions: list[PlaylistSuggestion]
    smallest: int
    largest: int


def build_growth_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1", tags=["growth"], dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

    store = RegistryStore(svc.db)

    def where(authorization: str | None, brand_id: str | None) -> tuple[Principal, str, str]:
        p = svc.principal(authorization)
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"), {"b": b, "t": p.scope.tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return p, p.scope.tenant_id, b

    @r.get("/next-steps", response_model=NextSteps)
    def steps(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, tenant, b = where(authorization, brand_id)
        out = next_steps.view(svc.db, tenant, b)
        store.say(p, tenant, b, (x["entry"] for x in out["pieces"]))
        return out

    @r.get("/platform-rules", response_model=PlatformRules)
    def rules(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, tenant, b = where(authorization, brand_id)
        out = platform_rules.view(svc.db, tenant, b)
        store.say(p, tenant, b, (x["record"] for x in out["items"]))
        return out

    @r.get("/result-origins", response_model=ResultOrigins)
    def origins(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, tenant, b = where(authorization, brand_id)
        out = result_origin.view(svc.db, tenant, b)
        store.say(p, tenant, b, out["words"])
        return out

    @r.get("/playlists", response_model=Playlists)
    def kept_playlists(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Nothing is read from or made at YouTube."""
        p, tenant, b = where(authorization, brand_id)
        out = playlists.view(svc.db, tenant, b)
        store.say(p, tenant, b, out["playlists"])
        return out

    @r.get("/channel-growth", response_model=ChannelGrowth)
    def growth(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        from brain_nexus.sandbox.service import channels_for_brand

        p, tenant, b = where(authorization, brand_id)
        out = channel_growth.view(svc.db, tenant, b, channels_for_brand(b))
        store.say(p, tenant, b, (x["audience"] for x in out["accounts"]))
        return out

    return r
