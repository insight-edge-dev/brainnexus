"""Compliance notices API (Mission 47; beyond RC4; sandbox, pre-T00): ``/sandbox/v1/platform/notices``. Migration 0126.

Versions of the sentences that must stand on a piece, by category and language, for everybody or for one brand. Written as a draft, approved
by a named person. Only a human Super Admin or a financial reviewer of the platform's own team. Nothing here approves a piece.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core import compliance_notices as CN
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call

Decision = Literal["approved", "refused", "withdrawn"]
_ID = r"^[0-9a-f-]{36}$"


class NoticeDecision(BaseModel):
    event_id: str
    decision: Decision
    person_name: str
    qualification_stated: str = Field(description="as stated by whoever recorded it; nobody checked it")
    reason: str
    valid_until: str | None = Field(description="UTC; only an approval has an end")
    role: Literal["platform_admin", "financial_reviewer"]
    decided_at: str = Field(description="UTC")


class NoticeVersion(BaseModel):
    version: int
    text: str
    notice_sha256: str = Field(description="the digest a decision is about")
    state: Literal["draft", "in_force", "replaced", "refused", "withdrawn", "ended"]
    origin: Literal["built_in", "page"]
    for_brand: str | None
    written_by: str | None = Field(description="null: a text of the software")
    written_at: str | None
    decision: NoticeDecision | None


class NoticeLanguage(BaseModel):
    language: str
    name: str


class NoticeSide(BaseModel):
    language: str
    language_name: str
    in_force: str | None = Field(description="the digest of the version in force for this place")
    missing: str | None = Field(description="why none is in force")
    versions: list[NoticeVersion] = Field(description="newest first; the brand's own come before those for everybody")


class NoticeCategory(BaseModel):
    category: str
    name: str
    sides: list[NoticeSide]


class ComplianceNotices(BaseModel):
    categories: list[NoticeCategory]
    languages: list[NoticeLanguage] = Field(description="what a notice can be written in")
    missing: int
    max_days: int
    longest: int
    tenant_id: str | None
    brand_id: str | None


class _Place(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant_id: str | None = Field(default=None, min_length=1, max_length=128, description="with brand_id: only for this brand")
    brand_id: str | None = Field(default=None, min_length=1, max_length=128)


class NoticeIn(_Place):
    category: str = Field(min_length=2, max_length=40)
    language: str = Field(pattern=r"^[a-z]{2}$", description="one of ``languages``")
    text: str = Field(min_length=5, max_length=CN.LONGEST)
    reason: str = Field(min_length=5, max_length=1000)


class NoticeDecisionIn(_Place):
    decision: Decision
    person_name: str = Field(min_length=3, max_length=120, description="who read the notice and decided")
    qualification: str = Field(min_length=5, max_length=300, description="as this person states it")
    reason: str = Field(min_length=5, max_length=1000)
    days: int | None = Field(default=None, ge=1, le=CN.DAYS, description="how long an approval counts; null: until it is withdrawn or replaced")
    after: str | None = Field(default=None, pattern=_ID, description="the decision shown on the page")


def build_compliance_notice_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/platform/notices", tags=["platform"], responses=STANDARD_ERRORS)

    @r.get("", response_model=ComplianceNotices)
    def notices(tenant_id: str | None = None, brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(CN.view, svc.db, svc.principal(authorization), tenant_id, brand_id)

    @r.post("", response_model=ComplianceNotices, status_code=201)
    def write(body: NoticeIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """A new version as a draft. It changes nothing until another person approves it."""
        p = svc.principal(authorization)
        _call(CN.write, svc.db, svc.settings, p, tenant=body.tenant_id, brand=body.brand_id, category=body.category, language=body.language, wording=body.text,
              reason=body.reason)
        return _call(CN.view, svc.db, p, body.tenant_id, body.brand_id)

    @r.post("/{notice_sha256}/decision", response_model=ComplianceNotices, status_code=201)
    def decide(notice_sha256: str, body: NoticeDecisionIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        _call(CN.decide, svc.db, svc.settings, p, tenant=body.tenant_id, brand=body.brand_id, notice_sha256=notice_sha256,
              **body.model_dump(exclude={"tenant_id", "brand_id"}))
        return _call(CN.view, svc.db, p, body.tenant_id, body.brand_id)

    return r


__all__ = ["build_compliance_notice_router"]
