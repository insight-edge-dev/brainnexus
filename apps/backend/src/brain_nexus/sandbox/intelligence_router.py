"""/sandbox/v1/intelligence: Client Intelligence & Research Hub API (Mission 40, sandbox, pre-T00).

Competitor management, source registry, research items, intelligence briefs,
trend signals, and dashboard aggregation. All endpoints require authentication
and enforce tenant/brand isolation through forced RLS.

No external data fetching. Source collection runs through Temporal workflows
(W02/W03 extended). Real connectors remain disabled stubs.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse

from brain_nexus.core.authz import Principal
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.intelligence_models import (
    BriefRequest,
    CompetitorCreate,
    CompetitorUpdate,
    ResearchItemCreate,
    SourceCreate,
    SourceUpdate,
)
from brain_nexus.sandbox.intelligence_service import IntelligenceService
from brain_nexus.sandbox.service import SandboxError, SandboxService

STANDARD_ERRORS = {
    400: {"model": m.ErrorBody, "description": "Bad request"},
    401: {"model": m.ErrorBody, "description": "Unauthorized"},
    403: {"model": m.ErrorBody, "description": "Forbidden"},
    404: {"model": m.ErrorBody, "description": "Not found"},
    422: {"model": m.ErrorBody, "description": "Validation error"},
}


def build_intelligence_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/intelligence", responses=STANDARD_ERRORS)
    isvc = IntelligenceService(svc.db)

    def _p(request: Request) -> Principal:
        return request.state.principal

    def _brand(request: Request, brand_id: str | None) -> str:
        p = _p(request)
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand outside authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, "VALIDATION_FAILED", "brand_id required")
        return b

    # ---- Dashboard ----

    @r.get("/dashboard")
    def dashboard(request: Request, brand_id: str = Query(...)) -> dict[str, Any]:
        return isvc.dashboard(_p(request), _brand(request, brand_id))

    # ---- Competitors ----

    @r.get("/competitors")
    def list_competitors(request: Request, brand_id: str = Query(...),
                         status: str | None = Query(None),
                         limit: int = Query(50, ge=1, le=200),
                         offset: int = Query(0, ge=0)) -> list[dict[str, Any]]:
        return isvc.list_competitors(_p(request), _brand(request, brand_id),
                                     status=status, limit=limit, offset=offset)

    @r.post("/competitors", status_code=201)
    def create_competitor(request: Request, body: CompetitorCreate,
                          brand_id: str = Query(...)) -> dict[str, Any]:
        return isvc.create_competitor(_p(request), _brand(request, brand_id), body)

    @r.get("/competitors/{competitor_id}")
    def get_competitor(request: Request, competitor_id: str,
                       brand_id: str = Query(...)) -> dict[str, Any]:
        return isvc.get_competitor(_p(request), _brand(request, brand_id), competitor_id)

    @r.patch("/competitors/{competitor_id}")
    def update_competitor(request: Request, competitor_id: str, body: CompetitorUpdate,
                          brand_id: str = Query(...)) -> dict[str, Any]:
        return isvc.update_competitor(_p(request), _brand(request, brand_id), competitor_id, body)

    @r.delete("/competitors/{competitor_id}", status_code=204)
    def delete_competitor(request: Request, competitor_id: str,
                          brand_id: str = Query(...)) -> None:
        isvc.delete_competitor(_p(request), _brand(request, brand_id), competitor_id)

    # ---- Research Sources ----

    @r.get("/sources")
    def list_sources(request: Request, brand_id: str = Query(...),
                     status: str | None = Query(None),
                     limit: int = Query(50, ge=1, le=200),
                     offset: int = Query(0, ge=0)) -> list[dict[str, Any]]:
        return isvc.list_sources(_p(request), _brand(request, brand_id),
                                 status=status, limit=limit, offset=offset)

    @r.post("/sources", status_code=201)
    def create_source(request: Request, body: SourceCreate,
                      brand_id: str = Query(...)) -> dict[str, Any]:
        return isvc.create_source(_p(request), _brand(request, brand_id), body)

    @r.patch("/sources/{source_id}")
    def update_source(request: Request, source_id: str, body: SourceUpdate,
                      brand_id: str = Query(...)) -> dict[str, Any]:
        return isvc.update_source(_p(request), _brand(request, brand_id), source_id, body)

    @r.post("/sources/{source_id}/revoke")
    def revoke_source(request: Request, source_id: str,
                      brand_id: str = Query(...),
                      reason: str = Query("manual revocation")) -> dict[str, str]:
        isvc.revoke_source(_p(request), _brand(request, brand_id), source_id, reason)
        return {"status": "revoked", "source_id": source_id}

    # ---- Research Items ----

    @r.get("/items")
    def list_items(request: Request, brand_id: str = Query(...),
                   item_type: str | None = Query(None),
                   competitor_id: str | None = Query(None),
                   limit: int = Query(50, ge=1, le=200),
                   offset: int = Query(0, ge=0)) -> list[dict[str, Any]]:
        return isvc.list_items(_p(request), _brand(request, brand_id),
                               item_type=item_type, competitor_id=competitor_id,
                               limit=limit, offset=offset)

    @r.post("/items", status_code=201)
    def create_item(request: Request, body: ResearchItemCreate,
                    brand_id: str = Query(...)) -> dict[str, Any]:
        return isvc.create_item(_p(request), _brand(request, brand_id), body)

    # ---- Intelligence Briefs ----

    @r.get("/briefs")
    def list_briefs(request: Request, brand_id: str = Query(...),
                    brief_type: str | None = Query(None),
                    limit: int = Query(20, ge=1, le=100),
                    offset: int = Query(0, ge=0)) -> list[dict[str, Any]]:
        return isvc.list_briefs(_p(request), _brand(request, brand_id),
                                brief_type=brief_type, limit=limit, offset=offset)

    @r.post("/briefs/generate", status_code=201)
    def generate_brief(request: Request, body: BriefRequest,
                       brand_id: str = Query(...)) -> dict[str, Any]:
        return isvc.generate_brief(_p(request), _brand(request, brand_id), body)

    # ---- Trend Signals ----

    @r.get("/trends")
    def list_trends(request: Request, brand_id: str = Query(...),
                    signal_type: str | None = Query(None),
                    status: str = Query("active"),
                    limit: int = Query(20, ge=1, le=100)) -> list[dict[str, Any]]:
        return isvc.list_trends(_p(request), _brand(request, brand_id),
                                signal_type=signal_type, status=status, limit=limit)

    return r
