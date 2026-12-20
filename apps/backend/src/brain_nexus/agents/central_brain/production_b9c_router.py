"""/sandbox/v1/production: Central Brain content-production runs (Batch 9 lane 3; sandbox, pre-T00).

* ``GET  /stages``                    the stage model (19 stages, pipelines, statuses, provenance kinds)
* ``POST /runs``                      start a run (``Idempotency-Key`` required; same key + body => same run)
* ``GET  /runs``                      runs in the caller's scope (summaries)
* ``GET  /runs/{run_id}``             one run: stages with status, reason, provenance, evidence, media references
* ``POST /runs/{run_id}/advance``     resume after an independent decision / with recorded observations (requester)
* ``POST /runs/{run_id}/recovery``    W24 bounded-recovery assessment of a FAILED/HELD run's generation execution

Internal principals only (a client principal is refused by ``svc.principal``). Tenant/brand/property scope comes
from the principal; every stage calls the existing endpoints with the caller's own credentials. Nothing is approved,
published or paid for here.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse

from brain_nexus.agents.central_brain.production_b9c import (
    ProductionAdvance,
    ProductionCoordinator,
    ProductionError,
    ProductionRecoveryRequest,
    ProductionRunCreate,
    ProductionRunList,
    ProductionRunOut,
    ProductionStageModel,
    stage_model,
)
from brain_nexus.agents.central_brain.production_b9c_dispatch import forwarded_headers


def build_production_router(svc: Any) -> APIRouter:
    from brain_nexus.sandbox.service import SandboxError

    r = APIRouter(prefix="/sandbox/v1/production")

    def coordinator(request: Request) -> ProductionCoordinator:
        return ProductionCoordinator(svc, request.app, forwarded_headers(request.headers))

    def guarded(fn):
        try:
            return fn()
        except ProductionError as e:
            raise SandboxError(e.status, e.code, e.message) from e

    @r.get("/stages", response_model=ProductionStageModel)
    def stages(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        return stage_model()

    @r.post("/runs", status_code=202, response_model=ProductionRunOut)
    def start(body: ProductionRunCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip() or len(key) > 200:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        cid = getattr(request.state, "correlation_id", "missing-correlation-id")
        created, view = guarded(lambda: coordinator(request).start(p, body, key.strip(), cid))
        out = ProductionRunOut.model_validate(view).model_dump(mode="json")
        return JSONResponse(status_code=202 if created else 200, content=out)

    @r.get("/runs", response_model=ProductionRunList)
    def runs(request: Request, limit: int = 50, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return {"items": coordinator(request).list(p, max(1, min(limit, 100))), "synthetic": True}

    @r.get("/runs/{run_id}", response_model=ProductionRunOut)
    def get(run_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return guarded(lambda: coordinator(request).get(p, run_id))

    @r.post("/runs/{run_id}/advance", response_model=ProductionRunOut)
    def advance(run_id: str, body: ProductionAdvance, request: Request,
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return guarded(lambda: coordinator(request).advance(p, run_id, body))

    # Final mission fm-3-brain: bounded recovery (W24) of a FAILED/HELD run's generation execution.
    from pydantic import BaseModel, ConfigDict

    from brain_nexus.sandbox.models import RecoveryEventResult

    class ProductionRecoveryOut(BaseModel):
        model_config = ConfigDict(extra="forbid")

        run_id: str
        subject_execution_id: str
        recovery: RecoveryEventResult
        decided_by_this_run: bool = False
        synthetic: bool = True

    @r.post("/runs/{run_id}/recovery", status_code=202, response_model=ProductionRecoveryOut)
    def recovery(run_id: str, body: ProductionRecoveryRequest, request: Request,
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip() or len(key) > 200:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        return guarded(lambda: coordinator(request).recover(p, run_id, body))

    return r


__all__ = ["build_production_router"]
