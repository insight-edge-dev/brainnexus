"""/sandbox/v1/intelligence: Client Intelligence & Research Hub API (Mission 40, sandbox, pre-T00).

Competitor management, source registry, research items, intelligence briefs,
trend signals, and dashboard aggregation. All endpoints require authentication
and enforce tenant/brand isolation through forced RLS.

No external data fetching. Source collection runs through Temporal workflows
(W02/W03 extended). Real connectors remain disabled stubs.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Query

from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.intelligence_models import (
    BriefOut,
    CompetitorOut,
    IntelligenceDashboard,
    ResearchItemOut,
    FeedApproval,
    SourceOut,
    TrendSignalOut,
    AnalysisRequest,
    AnalysisRunResult,
    BriefReviewRequest,
    CompetitorAnalysis,
    CreativeReferenceReport,
    FreshnessReport,
    OpportunityReport,
    PromoteResult,
    RetentionResult,
    TrendReport,
    BriefRequest,
    CollectionRun,
    CollectRequest,
    CompetitorCreate,
    CompetitorUpdate,
    ReconcileReport,
    ResearchItemCreate,
    ResearchItemDetail,
    ScheduleStatus,
    SourceBulkCreate,
    SourceBulkResult,
    SourceCreate,
    SourceRevokeResult,
    SourceUpdate,
)
from brain_nexus.sandbox.intelligence_service import IntelligenceService, _require_brand_write, _uuid_or_404
from brain_nexus.sandbox.service import SandboxError, SandboxService

STANDARD_ERRORS = {
    400: {"model": m.ErrorBody, "description": "Bad request"},
    401: {"model": m.ErrorBody, "description": "Unauthorized"},
    403: {"model": m.ErrorBody, "description": "Forbidden"},
    404: {"model": m.ErrorBody, "description": "Not found"},
    422: {"model": m.ErrorBody, "description": "Validation error"},
}


def build_intelligence_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/intelligence", responses=STANDARD_ERRORS,
                  dependencies=[Depends(client_scope)])
    isvc = IntelligenceService(svc.db, svc.settings)

    def _p(authorization: str | None) -> Principal:
        return svc.principal(authorization)

    def _uuid(v: str) -> str:
        return _uuid_or_404(v, "source")

    def _brand(p: Principal, brand_id: str | None) -> str:
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand outside authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, "VALIDATION_FAILED", "brand_id required")
        return b

    # ---- Dashboard ----

    @r.get("/dashboard", response_model=IntelligenceDashboard)
    def dashboard(brand_id: str = Query(...),
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.dashboard(p, _brand(p, brand_id))

    # ---- Competitors ----

    @r.get("/competitors", response_model=list[CompetitorOut])
    def list_competitors(brand_id: str = Query(...),
                         status: str | None = Query(None),
                         limit: int = Query(50, ge=1, le=200),
                         offset: int = Query(0, ge=0),
                         authorization: str | None = Header(default=None)) -> list[dict[str, Any]]:
        p = _p(authorization)
        return isvc.list_competitors(p, _brand(p, brand_id),
                                     status=status, limit=limit, offset=offset)

    @r.post("/competitors", status_code=201, response_model=CompetitorOut)
    def create_competitor(body: CompetitorCreate,
                          brand_id: str = Query(...),
                          authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.create_competitor(p, _brand(p, brand_id), body)

    @r.get("/competitors/{competitor_id}/analysis", response_model=CompetitorAnalysis)
    def competitor_analysis(competitor_id: str,
                            brand_id: str = Query(...),
                            window_days: int = Query(28, ge=1, le=90),
                            authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.competitor_analysis(p, _brand(p, brand_id), competitor_id, window_days)

    @r.get("/competitors/{competitor_id}", response_model=CompetitorOut)
    def get_competitor(competitor_id: str,
                       brand_id: str = Query(...),
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.get_competitor(p, _brand(p, brand_id), competitor_id)

    @r.patch("/competitors/{competitor_id}", response_model=CompetitorOut)
    def update_competitor(competitor_id: str, body: CompetitorUpdate,
                          brand_id: str = Query(...),
                          authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.update_competitor(p, _brand(p, brand_id), competitor_id, body)

    @r.delete("/competitors/{competitor_id}", status_code=204)
    def delete_competitor(competitor_id: str,
                          brand_id: str = Query(...),
                          authorization: str | None = Header(default=None)) -> None:
        p = _p(authorization)
        isvc.delete_competitor(p, _brand(p, brand_id), competitor_id)

    # ---- Research Sources ----

    @r.get("/sources", response_model=list[SourceOut])
    def list_sources(brand_id: str = Query(...),
                     status: str | None = Query(None),
                     limit: int = Query(50, ge=1, le=200),
                     offset: int = Query(0, ge=0),
                     authorization: str | None = Header(default=None)) -> list[dict[str, Any]]:
        p = _p(authorization)
        return isvc.list_sources(p, _brand(p, brand_id),
                                 status=status, limit=limit, offset=offset)

    @r.post("/sources", status_code=201, response_model=SourceOut)
    def create_source(body: SourceCreate,
                      brand_id: str = Query(...),
                      authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.create_source(p, _brand(p, brand_id), body)

    @r.post("/sources/bulk", status_code=201, response_model=SourceBulkResult)
    def bulk_create_sources(body: SourceBulkCreate,
                            brand_id: str = Query(...),
                            authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Register up to 50 sources in one transaction (pasted rows); one invalid row refuses all of them."""
        p = _p(authorization)
        return isvc.bulk_create_sources(p, _brand(p, brand_id), body)

    @r.get("/sources/{source_id}", response_model=SourceOut)
    def get_source(source_id: str,
                   brand_id: str = Query(...),
                   authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.get_source(p, _brand(p, brand_id), source_id)

    @r.post("/sources/{source_id}/feed-approval", response_model=SourceOut)
    def approve_feed(source_id: str, body: FeedApproval,
                     brand_id: str = Query(...),
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Mission 46: a second person approves the address of a feed. Until then, and after the address changed, it is not read."""
        p = _p(authorization)
        return isvc.approve_feed(p, _brand(p, brand_id), source_id, body.url)

    @r.post("/sources/{source_id}/collect", response_model=CollectionRun)
    def collect_source(source_id: str, body: CollectRequest,
                       brand_id: str = Query(...),
                       authorization: str | None = Header(default=None),
                       idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> dict[str, Any]:
        """Collect now (``incremental``), backfill the last ``days`` (bounded by the source), or import pasted
        entries into a manual source (``manual``). Runs in-process; the run row records counts or the error."""
        p = _p(authorization)
        return isvc.collect(p, _brand(p, brand_id), source_id, body, idempotency_key)

    @r.get("/sources/{source_id}/schedule", response_model=ScheduleStatus)
    def source_schedule(source_id: str,
                        brand_id: str = Query(...),
                        authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        b = _brand(p, brand_id)
        isvc._authz(p, b)
        got = isvc.schedules.status(p.scope.tenant_id, b, _uuid(source_id))
        if got is None:
            raise SandboxError(404, "NOT_FOUND", "source not found")
        return got

    @r.post("/schedules/reconcile", response_model=ReconcileReport)
    def reconcile_schedules(brand_id: str = Query(...),
                            authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Repair drift between this brand's sources and their Temporal schedules (create / update / pause /
        delete, orphans included). Deterministic; recorded on each source."""
        p = _p(authorization)
        b = _brand(p, brand_id)
        _require_brand_write(p)
        isvc._authz(p, b)
        return isvc.schedules.reconcile(p.scope.tenant_id, b)

    # ---- Collection history ----

    @r.get("/collections", response_model=list[CollectionRun])
    def list_collections(brand_id: str = Query(...),
                         source_id: str | None = Query(None),
                         status: str | None = Query(None),
                         limit: int = Query(50, ge=1, le=200),
                         offset: int = Query(0, ge=0),
                         authorization: str | None = Header(default=None)) -> list[dict[str, Any]]:
        p = _p(authorization)
        return isvc.list_collections(p, _brand(p, brand_id), source_id=source_id, status=status,
                                     limit=limit, offset=offset)

    @r.get("/collections/{collection_id}", response_model=CollectionRun)
    def get_collection(collection_id: str,
                       brand_id: str = Query(...),
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.get_collection(p, _brand(p, brand_id), collection_id)

    @r.patch("/sources/{source_id}", response_model=SourceOut)
    def update_source(source_id: str, body: SourceUpdate,
                      brand_id: str = Query(...),
                      authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.update_source(p, _brand(p, brand_id), source_id, body)

    @r.post("/sources/{source_id}/revoke", response_model=SourceRevokeResult)
    def revoke_source(source_id: str,
                      brand_id: str = Query(...),
                      reason: str = Query("manual revocation", max_length=500),
                      authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Revoke a source everywhere: items, raw evidence, trend signals, promoted knowledge, schedule."""
        p = _p(authorization)
        return isvc.revoke_source(p, _brand(p, brand_id), source_id, reason)

    # ---- Research Items ----

    @r.get("/items", response_model=list[ResearchItemOut])
    def list_items(brand_id: str = Query(...),
                   item_type: str | None = Query(None),
                   competitor_id: str | None = Query(None),
                   source_id: str | None = Query(None),
                   processing_status: str | None = Query(None),
                   limit: int = Query(50, ge=1, le=200),
                   offset: int = Query(0, ge=0),
                   authorization: str | None = Header(default=None)) -> list[dict[str, Any]]:
        p = _p(authorization)
        return isvc.list_items(p, _brand(p, brand_id),
                               item_type=item_type, competitor_id=competitor_id, source_id=source_id,
                               processing_status=processing_status, limit=limit, offset=offset)

    @r.post("/items/{item_id}/promote", response_model=PromoteResult)
    def promote_item(item_id: str,
                     brand_id: str = Query(...),
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """A person promotes a research item to brand knowledge: stored PENDING until an independent human review."""
        p = _p(authorization)
        return isvc.promote_item(p, _brand(p, brand_id), item_id)

    @r.get("/items/{item_id}", response_model=ResearchItemDetail)
    def get_item(item_id: str,
                 brand_id: str = Query(...),
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """One item with its raw evidence exactly as received (while retained), source and knowledge state."""
        p = _p(authorization)
        return isvc.get_item(p, _brand(p, brand_id), item_id)

    @r.post("/items", status_code=201, response_model=ResearchItemOut)
    def create_item(body: ResearchItemCreate,
                    brand_id: str = Query(...),
                    authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.create_item(p, _brand(p, brand_id), body)

    # ---- Intelligence Briefs ----

    @r.get("/briefs", response_model=list[BriefOut])
    def list_briefs(brand_id: str = Query(...),
                    brief_type: str | None = Query(None),
                    limit: int = Query(20, ge=1, le=100),
                    offset: int = Query(0, ge=0),
                    authorization: str | None = Header(default=None)) -> list[dict[str, Any]]:
        p = _p(authorization)
        return isvc.list_briefs(p, _brand(p, brand_id),
                                brief_type=brief_type, limit=limit, offset=offset)

    @r.post("/briefs/{brief_id}/review", response_model=BriefOut,
            responses={409: {"model": m.ErrorBody, "description": "Not reviewable (BRIEF_NOT_REVIEWABLE) or no "
                                                                  "recorded requester (REQUESTER_UNKNOWN)"}})
    def review_brief(brief_id: str, body: BriefReviewRequest,
                     brand_id: str = Query(...),
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """A person marks a generated brief reviewed (or rejected: archived). Never the person who requested it
        (403 SELF_APPROVAL, R16-02); a brief without a recorded requester cannot be reviewed (409 REQUESTER_UNKNOWN).
        Every refusal is audited."""
        p = _p(authorization)
        return isvc.review_brief(p, _brand(p, brand_id), brief_id, body.decision, body.note)

    # ---- Analysis (deterministic, explainable) ----

    @r.post("/analysis/run", response_model=AnalysisRunResult)
    def run_analysis(body: AnalysisRequest,
                     brand_id: str = Query(...),
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Recompute trends and opportunities and replace this analyzer's active trend signals."""
        p = _p(authorization)
        return isvc.run_analysis(p, _brand(p, brand_id), body.window_days)

    @r.get("/analysis/trends", response_model=TrendReport)
    def trend_report(brand_id: str = Query(...),
                     window_days: int = Query(7, ge=1, le=30),
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.trend_report(p, _brand(p, brand_id), window_days)

    @r.get("/opportunities", response_model=OpportunityReport)
    def opportunities(brand_id: str = Query(...),
                      window_days: int = Query(14, ge=1, le=60),
                      authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.opportunity_report(p, _brand(p, brand_id), window_days)

    @r.get("/creative-references", response_model=CreativeReferenceReport)
    def creative_references(brand_id: str = Query(...),
                            window_days: int = Query(28, ge=1, le=90),
                            authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.creative_reference_report(p, _brand(p, brand_id), window_days)

    @r.get("/freshness", response_model=FreshnessReport)
    def freshness(brand_id: str = Query(...),
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.freshness(p, _brand(p, brand_id))

    @r.post("/retention/apply", response_model=RetentionResult)
    def apply_retention(brand_id: str = Query(...),
                        authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Purge expired raw evidence and items; promoted items are kept (archived). Audited."""
        p = _p(authorization)
        return isvc.apply_retention(p, _brand(p, brand_id))

    @r.post("/briefs/generate", status_code=201, response_model=BriefOut)
    def generate_brief(body: BriefRequest,
                       brand_id: str = Query(...),
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = _p(authorization)
        return isvc.generate_brief(p, _brand(p, brand_id), body)

    # ---- Trend Signals ----

    @r.get("/trends", response_model=list[TrendSignalOut])
    def list_trends(brand_id: str = Query(...),
                    signal_type: str | None = Query(None),
                    status: str = Query("active"),
                    limit: int = Query(20, ge=1, le=100),
                    authorization: str | None = Header(default=None)) -> list[dict[str, Any]]:
        p = _p(authorization)
        return isvc.list_trends(p, _brand(p, brand_id),
                                signal_type=signal_type, status=status, limit=limit)

    return r
