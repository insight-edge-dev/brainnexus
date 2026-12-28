"""/sandbox/v1/pipeline: W06 standard cross-department content pipeline (PROTOTYPE, sandbox, pre-T00).

``POST /runs`` runs W06 for one approved calendar entry: A03 work plan + context passport, A14 editorial
strategy, A15 draft, A16 fact-check (one bounded deterministic redraft at most), A18 creative package, A28 publish
candidate and A41 approval/hold/block record, ending pending an independent named human approval of the exact
hash in Approvals (an agent or the creator cannot approve). Step 8 stays blocked: after a human GO,
``POST /runs/{execution_id}/schedule`` prepares the schedule through the existing W14 path (never submitted or
published). Steps 9-10 need a real publication and are never produced. ``GET /runs`` lists the brand's W06
runs, ``GET /runs/{execution_id}`` one run step by step. Writes need the ``publisher`` or ``brand_editor`` role
and an ``Idempotency-Key``; the same key never re-runs. No provider is called; outputs are synthetic.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain.standard_pipeline import pipeline_summary
from brain_nexus.core.authz import Principal, property_in_scope
from brain_nexus.core.client_read import client_scope
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

WRITE_ROLES = frozenset({"publisher", "brand_editor"})


def build_pipeline_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/pipeline", dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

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

    def writer(p: Principal) -> None:
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "the W06 pipeline needs the publisher or brand_editor role")

    def own(p: Principal, entry: dict[str, Any]) -> None:
        """Mission 46: somebody limited to one property works only on its entries."""
        if not property_in_scope(p, entry["property_id"]):
            raise SandboxError(403, "SCOPE_DENIED", "this entry does not belong to your property: somebody who works for the whole brand"
                                                    " looks after it")

    def decisions(p: Principal, b: str, ids: list[Any]) -> dict[str, str]:
        if not ids:
            return {}
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            return {str(a): d for a, d in conn.execute(
                text("SELECT approval_id, decision FROM approvals WHERE approval_id = ANY(:ids)"), {"ids": ids}).all()}

    def w06_row(p: Principal, b: str, execution_id: str) -> dict[str, Any]:
        try:
            row = svc.brain.store.get(p.scope.tenant_id, b, execution_id)
        except Exception:  # noqa: BLE001 - malformed id
            row = None
        if row is None or row.get("spec_workflow_id") != "W06":
            raise SandboxError(404, "NOT_FOUND", "W06 execution not found in this scope")
        return row

    def summary(p: Principal, b: str, row: dict[str, Any]) -> dict[str, Any]:
        v = svc.brain.view(row, include_events=False)
        return pipeline_summary(v, decisions(p, b, [row["approval_id"]] if row.get("approval_id") else []).get(
            v["approval_id"] or ""))

    def idem_post(p: Principal, request: Request, op: str, body: Any, status: int, fn) -> JSONResponse:
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        raw = body.model_dump(mode="json") if body is not None else None
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": raw}, sort_keys=True,
                                      separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:  # same key: the stored response, never a second run
                return JSONResponse(status_code=prior[0], content=prior[1])
            result = fn(key)
            svc._save_idem(p, op, key, h, status, result)
            return JSONResponse(status_code=status, content=result)

    @r.get("/runs", response_model=m.PipelineRunList)
    def list_runs(brand_id: str | None = None, limit: int = 50,
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        rows = svc.brain.store.list(p.scope.tenant_id, b, limit=max(1, min(limit, 100)), workflow_id="W06")
        dec = decisions(p, b, [x["approval_id"] for x in rows if x.get("approval_id")])
        items = []
        for x in rows:
            v = svc.brain.view(x, include_events=False)
            items.append(pipeline_summary(v, dec.get(v["approval_id"] or "")))
        return {"items": items, "next_cursor": None, "synthetic": True}

    @r.get("/runs/{execution_id}", response_model=m.PipelineRunOut)
    def get_run(execution_id: str, brand_id: str | None = None,
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        return summary(p, b, w06_row(p, b, execution_id))

    @r.post("/runs", status_code=202, response_model=m.PipelineRunResult)
    def create(body: m.PipelineRunCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        writer(p)
        b = brand_of(p, body.brand_id)
        entry = svc.brain.calendar.get_entry(p.scope.tenant_id, b, body.entry_id)
        if entry is None:
            raise SandboxError(404, "NOT_FOUND", "calendar entry not found")  # another brand's entry included
        own(p, entry)

        def run(key: str) -> dict[str, Any]:
            out = svc._brain_call(svc.brain.run_standard_pipeline, p, body.entry_id, key, corr(request))
            views = [pipeline_summary(v) for v in out["executions"]]
            e = svc.brain.calendar.get_entry(p.scope.tenant_id, b, body.entry_id)
            return {"entry_id": body.entry_id, "entry_status": (e or {}).get("status"), "executions": views,
                    "final": views[-1], "redraft": out["redraft"], "published": False, "synthetic": True}

        return idem_post(p, request, f"pipeline_run:{body.entry_id}", body, 202, run)

    @r.post("/runs/{execution_id}/schedule", status_code=202, response_model=m.PipelineScheduleResult)
    def schedule(execution_id: str, request: Request, brand_id: str | None = None,
                 authorization: str | None = Header(default=None)):
        """Step 8 after the human GO: prepare-only scheduling through W14 (the W14 preflight re-verifies the
        approval and the exact hash). Refused before approval; never submits or publishes."""
        p = svc.principal(authorization)
        writer(p)
        b = brand_of(p, brand_id)
        row = w06_row(p, b, execution_id)
        entry_id = ((row.get("objective") or {}).get("standard_pipeline") or {}).get("entry_id")
        entry = svc.brain.calendar.get_entry(p.scope.tenant_id, b, entry_id or "")
        if entry is None:
            raise SandboxError(404, "NOT_FOUND", "calendar entry not found")
        own(p, entry)
        if str(entry.get("content_execution_id") or "") != execution_id:
            raise SandboxError(409, "STALE_EXECUTION", "the entry's current content comes from another execution")
        if row["status"] != "AWAITING_APPROVAL" or entry["status"] != "APPROVED":
            raise SandboxError(409, "NOT_APPROVED", f"execution is {row['status']} and entry is {entry['status']}; "
                                                    "scheduling needs an independent human GO of the exact hash")

        def run(key: str) -> dict[str, Any]:
            _, view = svc._brain_call(svc.brain.schedule_entry, p, entry_id, f"w06:{execution_id}:{key}",
                                      corr(request))
            res, fail = view.get("result") or {}, view.get("failure") or {}
            e = svc.brain.calendar.get_entry(p.scope.tenant_id, b, entry_id)
            return {"execution_id": execution_id, "entry_id": entry_id, "entry_status": (e or {}).get("status"),
                    "schedule_execution_id": view["execution_id"], "schedule_status": view["status"],
                    "intent_id": res.get("intent_id"), "failure_code": fail.get("code") or fail.get("failure_class"),
                    "failure_message": fail.get("message"), "publish_state": "NOT_PUBLISHED", "published": False,
                    "synthetic": True}

        return idem_post(p, request, f"pipeline_schedule:{execution_id}", None, 202, run)

    return r


__all__ = ["build_pipeline_router"]
