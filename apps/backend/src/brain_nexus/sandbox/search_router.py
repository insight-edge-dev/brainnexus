"""``/sandbox/v1/search-figures`` and ``/sandbox/v1/client-studio/selections`` (Mission 45, T07 and UI 11): figures of Google about own
sites and keywords, and selections exported from the Client Studio.

Every POST needs an ``Idempotency-Key`` and a person of the client's own team. As shipped nothing here asks Google: a request is
refused and names what is missing. A selection becomes a draft and switches nothing on.
"""

from __future__ import annotations

import base64
import binascii
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.connectors.search_sources import MAX_FILE
from brain_nexus.core.authz import Principal
from brain_nexus.core.search_figures import SearchFigures
from brain_nexus.core.studio_receipts import MAX_CHARS, StudioReceipts
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.passport_router import call, posted
from brain_nexus.sandbox.service import SandboxError


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchChoice(_Out):
    key: str
    label: str


class SearchNeed(_Out):
    what: str
    who: str
    ok: bool


class SearchRun(_Out):
    run_id: str
    kind: Literal["upload", "fetch"]
    outcome: str
    message: str
    rows_received: int | None
    rows_new: int | None
    requests: int | None
    period_start: str | None
    period_end: str | None
    source_name: str | None
    exported_on: str | None
    synthetic: bool = Field(description="true: from a stand-in, never from Google")
    started_by: str
    created_at: str
    deleted_at: str | None


class SearchConnection(_Out):
    connection_id: str
    site: str
    rights: str
    rights_note: str
    registered_by: str
    state: Literal["registered", "confirmed", "withdrawn"]
    decided_by: str | None
    decided_at: str | None
    expires_on: str | None
    daily_quota: int
    fresh_for_hours: int
    cursor_day: str | None = Field(description="the last day that has been read; the next request starts after it")
    last_success_at: str | None
    last_outcome: str | None
    failures: int
    not_before: str | None
    created_at: str
    used_today: int
    ended: bool
    fresh: bool
    health: str
    rows: int
    newest_day: str | None
    runs: list[SearchRun]
    confirm_blocked: str | None


class SearchSource(_Out):
    key: str
    label: str
    what: str
    subject: str
    unit: str
    note: str | None
    export: str
    rights: list[SearchChoice]
    needs: list[SearchNeed]
    default_daily: int
    default_fresh_hours: int
    connections: list[SearchConnection]


class SearchView(_Out):
    brand_id: str
    sources: list[SearchSource]
    countries: list[SearchChoice]
    can_change: bool
    why_not: str | None
    can_decide: bool


class SearchFigure(_Out):
    kind: str
    observed_on: str
    subject: dict[str, Any]
    figures: dict[str, Any]
    practice: bool
    from_file: str | None


class SearchFigureList(_Out):
    connection_id: str
    source: str
    site: str
    rows: list[SearchFigure]


class SearchRegisterIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    source: str = Field(min_length=3, max_length=60)
    subject: str = Field(min_length=2, max_length=300)
    rights: str = Field(min_length=2, max_length=60)
    rights_note: str = Field(min_length=5, max_length=500)
    expires_on: date | None = None
    daily_quota: int | None = Field(default=None, ge=1, le=10_000)
    fresh_for_hours: int | None = Field(default=None, ge=1, le=8760)


class SearchDecisionIn(_In):
    confirm: bool
    note: str = Field(min_length=5, max_length=500)


class SearchFileIn(_In):
    filename: str = Field(min_length=3, max_length=200)
    exported_on: date
    content_base64: str = Field(min_length=4, max_length=MAX_FILE * 4 // 3 + 8)


class SearchAskIn(_In):
    pages: list[str] = Field(default_factory=list, max_length=50)
    terms: list[str] = Field(default_factory=list, max_length=50)
    country: str = Field(default="IN", min_length=2, max_length=10)
    language: str = Field(default="en", min_length=2, max_length=10)


class SelectionWish(_Out):
    property: str
    platform: str
    tier: str
    volume: str
    summary: str
    deliverables: list[str]


class SelectionDraft(_Out):
    wishes: list[SelectionWish]
    properties: int
    channels: int
    monthly_inr: int
    first_month_inr: int
    pricing_version: str
    live: Literal[False]
    paid: Literal[False]
    publish: Literal[False]
    budget_inr: Literal[0]


class ClientSelection(_Out):
    receipt_id: str
    reference: str
    receipt_sha256: str
    draft: SelectionDraft
    issued_at: str
    state: Literal["draft", "accepted", "rejected"]
    imported_by: str
    imported_at: str
    reviewed_by: str | None
    reviewed_at: str | None
    review_note: str | None
    review_blocked: str | None


class ClientSelectionView(_Out):
    items: list[ClientSelection]
    ready: bool
    can_import: bool
    why_not: str | None


class ClientSelectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")  # the text is kept exactly as it was read
    text: str = Field(min_length=2, max_length=MAX_CHARS)


class ClientSelectionDecisionIn(_In):
    accept: bool
    note: str = Field(min_length=5, max_length=1000)


def build_search_router(svc: Any, ways: Any = None) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1", tags=["content"], responses=STANDARD_ERRORS)
    search, studio = SearchFigures(svc.db, svc.settings, ways), StudioReceipts(svc.db, svc.settings)
    S, C, W = "/search-figures", "/search-figures/{connection_id}", "/client-studio/selections"

    def who(authorization: str | None) -> Principal:
        return svc.principal(authorization, client_ok=True)

    @r.get(S, response_model=SearchView)
    def search_figures_view(brand_id: str | None = Query(default=None, max_length=128), tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(search.view, who(authorization), brand_id, tenant_id)

    @r.post(S, response_model=SearchView)
    def search_figures_register(body: SearchRegisterIn, request: Request, authorization: str | None = Header(default=None)):
        """Name an own site or a list of keywords and the right to read its figures. Another person confirms the right."""
        p = who(authorization)
        return posted(svc, p, request, body, SearchView, lambda: search.register(p, **body.model_dump()))

    @r.get(C, response_model=SearchFigureList)
    def search_figures_rows(connection_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(search.figures, who(authorization), connection_id, tenant_id)

    @r.post(C + "/decision", response_model=SearchView)
    def search_figures_decide(connection_id: str, body: SearchDecisionIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, SearchView, lambda: search.decide(p, connection_id, body.confirm, body.note))

    @r.post(C + "/files", response_model=SearchView)
    def search_figures_upload(connection_id: str, body: SearchFileIn, request: Request, authorization: str | None = Header(default=None)):
        """Read an export somebody downloaded at Google, with the day of the export."""
        p = who(authorization)
        try:
            data = base64.b64decode(body.content_base64, validate=True)
        except (binascii.Error, ValueError):
            raise SandboxError(422, "VALIDATION_FAILED", "content_base64 is not valid base64") from None
        return posted(svc, p, request, body, SearchView, lambda: search.upload(p, connection_id, body.filename, data, body.exported_on))

    @r.post(C + "/files/{run_id}/remove", response_model=SearchView)
    def search_figures_remove(connection_id: str, run_id: str, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, None, SearchView, lambda: search.delete_upload(p, connection_id, run_id))

    @r.post(C + "/requests", response_model=SearchView)
    def search_figures_ask(connection_id: str, body: SearchAskIn, request: Request, authorization: str | None = Header(default=None)):
        """Ask Google for new figures. Refused while the connection is switched off; the answer names what is missing."""
        p = who(authorization)
        return posted(svc, p, request, body, SearchView, lambda: search.fetch(p, connection_id, **body.model_dump()))

    @r.get(W, response_model=ClientSelectionView)
    def client_selections(tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(studio.view, who(authorization), tenant_id)

    @r.post(W, response_model=ClientSelectionView)
    def client_selection_add(body: ClientSelectionIn, request: Request, authorization: str | None = Header(default=None)):
        """Read a selection of the Client Studio as a draft. It creates no brand, account, budget or permission."""
        p = who(authorization)
        return posted(svc, p, request, body, ClientSelectionView, lambda: studio.add(p, body.text))

    @r.post(W + "/{receipt_id}/decision", response_model=ClientSelectionView)
    def client_selection_decide(receipt_id: str, body: ClientSelectionDecisionIn, request: Request, authorization: str | None = Header(default=None)):
        p = who(authorization)
        return posted(svc, p, request, body, ClientSelectionView, lambda: studio.decide(p, receipt_id, body.accept, body.note))

    return r


__all__ = ["build_search_router"]
