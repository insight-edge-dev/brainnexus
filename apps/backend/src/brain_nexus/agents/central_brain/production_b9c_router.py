"""/sandbox/v1/production: Central Brain content-production runs (Batch 9 lane 3; sandbox, pre-T00).

* ``GET  /stages``                    the stage model (19 stages, pipelines, statuses, provenance kinds)
* ``POST /runs``                      start a run (``Idempotency-Key`` required; same key + body => same run)
* ``GET  /runs``                      runs in the caller's scope (summaries)
* ``GET  /runs/{run_id}``             one run: stages with status, reason, provenance, evidence, media references
* ``POST /runs/{run_id}/advance``     resume after an independent decision / with recorded observations (requester)
* ``POST /runs/{run_id}/recovery``    W24 bounded-recovery assessment of a FAILED/HELD run's generation execution
* ``GET  /runs/{run_id}/presenter-pipeline``  Mission 38: read-only progress of the automatic presenter pipeline

Internal principals only (a client principal is refused by ``svc.principal``). Tenant/brand/property scope comes
from the principal; every stage calls the existing endpoints with the caller's own credentials. Nothing is approved,
published or paid for here.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Request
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
from brain_nexus.core.authz import why_not_property
from brain_nexus.core.client_read import client_scope
from brain_nexus.core.client_words import record
from brain_nexus.core.clients import is_client_person
from brain_nexus.core.supplier_costs import without_amounts
from brain_nexus.media import presenter_timeline_models as TM  # Mission 37 lane A3/I


def told(p: Any, view: dict[str, Any]) -> dict[str, Any]:
    """A run as this person may read it: what the suppliers took, and who they are, is not for somebody signed in for a client."""
    if not is_client_person(p):
        return view
    if view.get("invariants"):  # that nothing was published or spent is theirs to see, the platform's figures behind it are not
        view = {**view, "invariants": {k: {"passed": v.get("passed")} for k, v in view["invariants"].items()}}
    return record(without_amounts(view))


def build_production_router(svc: Any) -> APIRouter:
    from brain_nexus.sandbox.service import SandboxError

    r = APIRouter(prefix="/sandbox/v1/production", dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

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
        created, view = guarded(lambda: coordinator(request).start(p, body, key.strip(), cid, durable=True))
        out = ProductionRunOut.model_validate(told(p, view)).model_dump(mode="json")
        return JSONResponse(status_code=202 if created else 200, content=out)

    @r.get("/runs", response_model=ProductionRunList)
    def runs(request: Request, limit: int = 50, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return {"items": [told(p, x) for x in coordinator(request).list(p, max(1, min(limit, 100)))], "synthetic": True}

    @r.get("/runs/{run_id}", response_model=ProductionRunOut)
    def get(run_id: str, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return told(p, guarded(lambda: coordinator(request).get(p, run_id)))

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

    # ---- Mission 37 lane A3/I: OpenAI/Central Brain script -> presenter jobs -> W08/W09 timeline -------------------
    def _gate_chunks(view: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
        """The run's stage-14 presenter gate and its validated chunks, each re-hashed (CHUNK_INTEGRITY on mismatch).
        Chunks come only from the server-side run record (never from the caller)."""
        import hashlib

        s14 = next((s for s in view.get("stages") or [] if s.get("index") == 14), None) or {}
        seg = (s14.get("evidence") or {}).get("presenter_segment") or {}
        gate = seg.get("script_gate") or {}
        if gate.get("decision") != "READY":
            raise SandboxError(409, "PRESENTER_SCRIPT_NOT_READY", "the run's presenter script gate is not READY",
                               details={"reasons": list(gate.get("reasons") or ["NO_PRESENTER_SEGMENT"])[:10]})
        chunks = seg.get("validated_chunks") or []
        if not chunks:
            raise SandboxError(409, "VALIDATED_CHUNKS_ABSENT", "run predates chunk recording; start a new run")
        out = []
        for c in chunks:
            t = "".join(c.get("parts") or [])
            if hashlib.sha256(t.encode("utf-8")).hexdigest() != c.get("sha256") or len(t) != c.get("chars"):
                raise SandboxError(409, "CHUNK_INTEGRITY", "a stored chunk does not match its validated hash")
            out.append({"index": c.get("index"), "sha256": c.get("sha256"), "chars": c.get("chars"), "text": t})
        return seg, gate, out

    def _orchestrate(request: Request, authorization: str | None, run_id: str, body: TM.ProductionPresenterVideoBody,
                     dry_run: bool) -> dict[str, Any]:
        from brain_nexus.agents.central_brain.production_b9c_dispatch import AsgiClient

        p = svc.principal(authorization)
        view = guarded(lambda: coordinator(request).get(p, run_id))
        seg, gate, chunks = _gate_chunks(view)
        tag = run_id[:8]
        payload = {"brand_id": view.get("brand_id"), "workflow_id": seg.get("workflow_id"), "run_id": f"prod-{tag}",
                   "task_prefix": f"run-{tag}", "script_sha256": gate.get("script_sha256"),
                   "expected_script_sha256": body.expected_script_sha256, "chunks": chunks,
                   "provider_id": body.provider_id, "avatar_id": body.avatar_id, "voice_id": body.voice_id,
                   "retry_failed": body.retry_failed, "assemble": body.assemble, "burn_in": body.burn_in,
                   "dry_run": dry_run}
        cid = getattr(request.state, "correlation_id", "missing-correlation-id")
        # the media endpoint runs with exactly the caller's credentials (same scope, role and gateway checks)
        res = AsgiClient(request.app).request("POST", "/sandbox/v1/creative/video/presenter/orchestrate",
                                              headers={**forwarded_headers(request.headers),
                                                       "X-Correlation-ID": str(cid)[:120]}, json=payload)
        try:
            data = res.json()
        except ValueError:
            data = None
        if res.status_code != 200 or not isinstance(data, dict):
            d = data if isinstance(data, dict) else {}
            raise SandboxError(res.status_code if res.status_code >= 400 else 502,
                               str(d.get("error_code") or "PRESENTER_ORCHESTRATION_FAILED"),
                               str(d.get("message") or "presenter orchestration failed")[:400],
                               details=d.get("details"))
        return {**data, "script_source": "production_run_gate"}

    @r.post("/runs/{run_id}/presenter-video", response_model=TM.PresenterOrchestrationResult)
    def presenter_video(run_id: str, body: TM.ProductionPresenterVideoBody, request: Request,
                        authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Mission 37: submit the run's gate-validated, hash-checked script chunks as presenter jobs through the single
        gateway (mock in the sandbox; a real provider stays held by consent, readiness, approval and GO), complete
        in-flight segments by id, and assemble the W08/W09 timeline when every segment is COMPLETED. Idempotent:
        re-invocation never duplicates a job (billable key), and a stage-14 mock clip of the same chunk is reused."""
        p = svc.principal(authorization)
        row = guarded(lambda: coordinator(request)._row(p, run_id))  # noqa: SLF001 - scope-checked read
        if (why := why_not_property(p, row["property_id"])) is not None:  # Mission 46
            raise SandboxError(403, "SCOPE_DENIED", why)
        return _orchestrate(request, authorization, run_id, body, dry_run=False)

    @r.get("/runs/{run_id}/presenter-video", response_model=TM.PresenterOrchestrationResult)
    def presenter_video_status(run_id: str, request: Request, provider_id: str = "mock",
                               avatar_id: str = "mock-avatar", voice_id: str = "mock-voice",
                               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Read-only per-segment state of the run's presenter timeline (no submission, no reconciliation, no render)."""
        try:
            body = TM.ProductionPresenterVideoBody(provider_id=provider_id, avatar_id=avatar_id, voice_id=voice_id)
        except ValueError as e:
            raise SandboxError(422, "VALIDATION_FAILED", "invalid provider/avatar/voice id") from e
        return _orchestrate(request, authorization, run_id, body, dry_run=True)

    # ---- Mission 38 lane F: read-only progress of the automatic presenter pipeline (stage 14) --------------------
    from brain_nexus.agents.central_brain import production_b9c_presenter as PP

    @r.get("/runs/{run_id}/presenter-pipeline", response_model=PP.PresenterPipelineOut)
    def presenter_pipeline(run_id: str, request: Request, authorization: str | None = Header(default=None)
                           ) -> dict[str, Any]:
        """The stored sub-stage progress (gate, consent, reservation, submission, polling, assets, timeline, render,
        QC, package), per-segment state, reservations and provenance. Read-only: nothing is submitted, reconciled
        or rendered; the run itself drives the pipeline (``advance`` resumes a WAITING one)."""
        p = svc.principal(authorization)
        co = coordinator(request)
        row = guarded(lambda: co._row(p, run_id))  # noqa: SLF001 - scope-checked read (404 outside the scope)
        state = ((row.get("result") or {}).get("state") or {}).get("presenter_pipeline")
        return told(p, PP.progress_view(str(row["execution_id"]), row["objective"]["pipeline"], state))

    @r.post("/runs/{run_id}/advance", response_model=ProductionRunOut)
    def advance(run_id: str, body: ProductionAdvance, request: Request,
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return told(p, guarded(lambda: coordinator(request).advance(p, run_id, body)))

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
