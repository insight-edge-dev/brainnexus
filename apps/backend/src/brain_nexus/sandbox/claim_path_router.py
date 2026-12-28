"""``GET /sandbox/v1/content/items/{id}/path``: one piece from its claims to its results and follow-ups (Mission 45). Rules: ``core.claim_path``."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from brain_nexus.core.claim_path import ClaimPath
from brain_nexus.core.clients import ClientError
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.service import SandboxError


class PathSource(BaseModel):
    title: str
    url: str | None = None
    quote: str


class PathClaim(BaseModel):
    claim_id: str
    statement: str
    kind: Literal["fact", "number", "regulated"]
    state: str
    state_text: str
    sources: list[PathSource]
    calculated: bool = Field(description="the figure comes from a calculation that was done again")
    entered_by: str
    confirmed_by: list[str]


class PathKnowledge(BaseModel):
    title: str
    level: Literal["brand", "client", "shared"]
    source: str | None = None
    cited: bool = Field(description="a statement of the piece rests on it; else it was only given to an agent")
    practice: bool
    versions: list[int]


class PathClaimUse(PathKnowledge):
    claim: PathClaim


class PathVersion(BaseModel):
    version: int
    execution_id: str | None = None
    approval_id: str | None = None
    made_at: str | None = None
    decision: str | None = None
    decided_by: str | None = None
    decided_at: str | None = None
    passport_version: int | None = Field(default=None, description="the passport the decision was about")


class PathFigure(BaseModel):
    label: str
    value: float


class PathFigures(BaseModel):
    from_day: str
    to_day: str
    read_at: str
    practice: bool
    values: list[PathFigure]


class PathLinkResult(BaseModel):
    how: Literal["reported", "by_hand", "practice"]
    how_text: str
    clicks: int
    results: int
    last_at: str | None = None


class PathPublication(BaseModel):
    job_id: str
    platform: str
    version: int | None = None
    state: str
    practice: bool
    exact: bool = Field(description="it carried exactly the approved version")
    published_at: str | None = None
    platform_ref: str | None = None
    address: str | None = None
    placed_by: str | None = None
    figures: PathFigures | None = None
    link_results: list[PathLinkResult]


class PathFollowUp(BaseModel):
    direction: Literal["to", "from"] = Field(description="to: the other piece follows this one; from: this one follows it")
    kind_label: str
    state: Literal["proposed", "accepted"]
    reason: str
    content_id: str
    title: str
    format_label: str
    link: str | None = Field(default=None, description="its address, only while everybody can open it")


class PathMissing(BaseModel):
    step: Literal["claims", "sources", "versions", "publications", "figures", "follow_ups"]
    text: str


class ClaimPathView(BaseModel):
    content_id: str
    brand_id: str
    claims: list[PathClaimUse]
    other_knowledge: list[PathKnowledge]
    versions: list[PathVersion]
    publications: list[PathPublication]
    follow_ups: list[PathFollowUp]
    missing: list[PathMissing]


def build_claim_path_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1", tags=["content"], responses=STANDARD_ERRORS)
    paths = ClaimPath(svc.db, svc.settings)

    @r.get("/content/items/{content_id}/path", response_model=ClaimPathView)
    def path(content_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        try:
            return paths.view(svc.principal(authorization, client_ok=True), content_id, tenant_id)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    return r


__all__ = ["build_claim_path_router"]
