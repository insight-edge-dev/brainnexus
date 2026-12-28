"""/sandbox/v1/analytics: W16 metrics, W17 first-party attribution, W18 controlled optimization (PROTOTYPE, sandbox).

``POST /metrics`` (W16) takes RECORDED observations (``recorded_export`` / ``manual_evidence``, each with an
evidence reference) or explicitly ``synthetic`` ones: entitlement -> raw records (parser errors, replays and
unauthorized channels quarantined; missing stays MISSING) -> versioned facts -> quality verdict -> snapshot and
lineage -> per-platform view. ``POST /attribution`` (W17) takes first-party events (manual evidence or synthetic
only: the website scope is PENDING; with ``from_records`` the server reads the stored visits and results) -> accepted/rejected -> event facts (replays ignored) -> funnel -> attribution
with confidence and evidence -> outcome report. No usable evidence -> HELD with an explicit "insufficient
evidence" result. ``POST /optimizations`` (W18) names W16/W17 executions a human approved (GO of the exact report
hash) and ends with a PENDING optimization proposal; even after GO it is recorded only, never applied.

Every report and proposal is approved or rejected by a named human in Approvals (never the requester).
``GET /runs`` lists the brand's W16/W17/W18 runs and ``GET /proposals`` its W18 proposals, under forced RLS.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import AnalyticsParams
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.core.clients import ClientError
from brain_nexus.publishing import stored_results
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
WORKFLOWS = ("W16", "W17", "W18")
REPORT_KEYS = {
    "W16": ("facts", "quarantined", "conflicts", "entitlements", "view"),
    "W17": ("facts", "funnels", "attribution", "causality", "comparison", "rejection_log"),
    "W18": ("signals", "hypotheses", "recommendation", "alternatives", "threshold_level", "compliance_hold",
            "experiment", "variants", "experiment_record", "memory_proposal"),
}


def analytics_summary(view: dict[str, Any], decision: str | None = None,
                      approver: dict[str, Any] | None = None) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    a = (view.get("objective") or {}).get("analytics") or {}
    wf = view.get("spec_workflow_id") or a.get("workflow")
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "workflow": wf, "approval_id": view.get("approval_id"),
            "approval_decision": decision, "failure_code": fail.get("code") or fail.get("failure_class"),
            "failure_message": fail.get("message"), "kind": res.get("kind"), "verdict": res.get("verdict"),
            "insufficient_evidence": res.get("insufficient_evidence"),
            "evidence_synthetic_only": res.get("evidence_synthetic_only"), "data_status": res.get("data_status"),
            "proposal_id": res.get("proposal_id"),
            "proposal_status": (decision or "PENDING") if res.get("kind") == "optimization_proposal" else None,
            "source_execution_ids": list(res.get("source_execution_ids") or a.get("source_execution_ids") or []),
            "from_records": bool(a.get("from_records")), "approval_level": res.get("approval_level"), "payload": res.get("payload"),
            "report": {k: res.get(k) for k in REPORT_KEYS.get(wf or "", ())} if res else None,
            "created_at": view.get("created_at"),
            # Batch 5 lane D: the deciding approver, only once the approval is decided (never the requester)
            "approver_id": (approver or {}).get("approver_id") if decision in DECIDED else None,
            "approver_kind": (approver or {}).get("approver_kind") if decision in DECIDED else None,
            "applied": False, "published": False, "synthetic": True}


DECIDED = frozenset({"GO", "REJECTED"})  # Batch 5 lane D


def build_analytics_router(svc: SandboxService) -> APIRouter:
    # Mission 43: a platform administrator may read one client's brand here (GET only, audited; core/client_read.py)
    r = APIRouter(prefix="/sandbox/v1/analytics", dependencies=[Depends(client_scope)])

    def corr(request: Request) -> str:
        return getattr(request.state, "correlation_id", "missing-correlation-id")

    def brand_of(p: Principal, brand_id: str | None) -> str:
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": b, "t": p.scope.tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return b

    def decisions(tenant: str, brand: str, ids: list[Any]) -> dict[str, dict[str, Any]]:
        # Batch 5 lane D: decision plus the deciding approver's identity (approvals table, RLS-scoped)
        if not ids:
            return {}
        with svc.db.scoped(tenant, brand) as conn:
            return {str(r["approval_id"]): dict(r) for r in conn.execute(
                text("SELECT approval_id, decision, approver_id, approver_kind FROM approvals"
                     " WHERE approval_id = ANY(:ids)"), {"ids": ids}).mappings()}

    def key_of(request: Request) -> str:
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        return key

    def submit(workflow: str, body: Any, request: Request, authorization: str | None) -> JSONResponse:
        p = svc.principal(authorization)
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "analytics runs need the publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        given = body.model_dump(exclude={"brand_id"})
        if given.get("from_records"):
            if given["events"] or given["observations"]:
                raise SandboxError(422, "VALIDATION_FAILED", "from_records reads the events itself: send none")
            try:
                given["events"] = stored_results.events(
                    svc.db, p.scope.tenant_id, b, (body.window_start_at, body.window_end_at),
                    (body.comparison_window_start_at, body.comparison_window_end_at) if body.comparison_window_start_at else None)
            except ClientError as e:
                raise SandboxError(e.status, e.code, e.message) from None
        try:
            params = AnalyticsParams(workflow=workflow, **given)
        except ValidationError as e:
            raise SandboxError(422, "VALIDATION_FAILED", "; ".join(
                f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()[:5])) from e
        key = key_of(request)
        op = f"analytics_{workflow.lower()}"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(svc.brain.submit_analytics, p, b, params, key, corr(request))
            result = analytics_summary(view)
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    @r.post("/metrics", status_code=202, response_model=m.AnalyticsRunResult)
    def metrics(body: m.AnalyticsMetricsCreate, request: Request, authorization: str | None = Header(default=None)):
        return submit("W16", body, request, authorization)

    @r.post("/attribution", status_code=202, response_model=m.AnalyticsRunResult)
    def attribution(body: m.AnalyticsAttributionCreate, request: Request,
                    authorization: str | None = Header(default=None)):
        return submit("W17", body, request, authorization)

    @r.post("/optimizations", status_code=202, response_model=m.AnalyticsRunResult)
    def optimizations(body: m.AnalyticsOptimizationCreate, request: Request,
                      authorization: str | None = Header(default=None)):
        return submit("W18", body, request, authorization)

    def listing(p: Principal, b: str, workflows: tuple[str, ...], limit: int) -> dict[str, Any]:
        n = max(1, min(limit, 100))
        rows = [x for w in workflows for x in svc.brain.store.list(p.scope.tenant_id, b, limit=n, workflow_id=w)]
        rows.sort(key=lambda x: x["created_at"], reverse=True)
        rows = rows[:n]
        dec = decisions(p.scope.tenant_id, b, [x["approval_id"] for x in rows if x.get("approval_id")])
        items = []
        for x in rows:
            v = svc.brain.view(x, include_events=False)
            a = dec.get(v["approval_id"] or "")
            items.append(analytics_summary(v, a["decision"] if a else None, a))
        return {"items": items, "next_cursor": None, "synthetic": True}

    @r.get("/runs", response_model=m.AnalyticsRunList)
    def runs(brand_id: str | None = None, workflow: str | None = None, limit: int = 50,
             authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        if workflow is not None and workflow not in WORKFLOWS:
            raise SandboxError(422, "VALIDATION_FAILED", f"workflow must be one of {list(WORKFLOWS)}")
        return listing(p, b, (workflow,) if workflow else WORKFLOWS, limit)

    @r.get("/proposals", response_model=m.AnalyticsRunList)
    def proposals(brand_id: str | None = None, limit: int = 50,
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        return listing(p, brand_of(p, brand_id), ("W18",), limit)

    return r


__all__ = ["build_analytics_router", "analytics_summary"]
