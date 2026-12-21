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
        svc.require_client_executable(p.scope.tenant_id)  # Mission 37: suspended clients start nothing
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

    @r.get("/runs/{run_id}/presenter-script")
    def presenter_script(run_id: str, request: Request, provider_id: str = "heygen", avatar_id: str = "<avatar_id>",
                         voice_id: str = "<voice_id>", authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Home integration: the OpenAI/Central Brain script of a W08/W09 run, as validated by its stage-14 presenter
        gate, turned into ready-to-submit presenter requests (one per chunk; the script is exactly the validated chunk).
        Read-only: nothing is submitted, no provider is called; submission stays a separate, gated human action."""
        p = svc.principal(authorization)
        view = guarded(lambda: coordinator(request).get(p, run_id))
        s14 = next((s for s in view.get("stages") or [] if s.get("index") == 14), None) or {}
        seg = (s14.get("evidence") or {}).get("presenter_segment") or {}
        gate = seg.get("script_gate") or {}
        chunks = seg.get("validated_chunks") or []
        out: dict[str, Any] = {"run_id": run_id, "pipeline": view.get("pipeline"), "workflow_id": seg.get("workflow_id"),
                               "decision": gate.get("decision") or "NOT_AVAILABLE", "reasons": gate.get("reasons") or [],
                               "script_sha256": gate.get("script_sha256"), "claims_report_sha256":
                               gate.get("claims_report_sha256"), "chunks": [], "requests": [], "submitted": False,
                               "publish": "BLOCKED", "synthetic": True,
                               "note": "the script gate decides; consent, rate, approval and GO are checked again at "
                                       "submission by the gateway"}
        if out["decision"] != "READY":
            if not gate:
                out["reasons"] = ["NO_PRESENTER_SEGMENT: the run has no stage-14 presenter gate (only W08/W09 runs "
                                  "that reached composition)"]
            return out
        if not chunks:
            out["decision"], out["reasons"] = "NOT_AVAILABLE", ["VALIDATED_CHUNKS_ABSENT: run predates chunk recording; "
                                                               "start a new run"]
            return out
        import hashlib

        texts = ["".join(c.get("parts") or []) for c in chunks]
        if any(hashlib.sha256(x.encode("utf-8")).hexdigest() != c.get("sha256") or len(x) != c.get("chars")
               for x, c in zip(texts, chunks)):
            out["decision"], out["reasons"] = "NOT_AVAILABLE", ["CHUNK_INTEGRITY: a stored chunk does not match its "
                                                               "validated hash; start a new run"]
            return out
        chunks = [{**c, "text": x} for c, x in zip(chunks, texts)]
        shorts = seg.get("workflow_id") == "W09"
        tag = run_id[:8]
        out["chunks"] = [{k: c.get(k) for k in ("index", "chars", "sha256")} for c in chunks]
        out["requests"] = [{"brand_id": view.get("brand_id"), "provider_id": provider_id, "submit": False,
                            "workflow_id": seg.get("workflow_id"), "run_id": f"prod-{tag}",
                            "video": {"task_id": f"run-{tag}-presenter-{c['index']}", "script": c["text"],
                                      "avatar_id": avatar_id, "voice_id": voice_id,
                                      "aspect_ratio": "9:16" if shorts else "16:9",
                                      "use": "short_presenter" if shorts else "long_form_intro"}} for c in chunks]
        return out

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
