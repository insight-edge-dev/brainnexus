"""/sandbox/v1/continuity (W27) and /sandbox/v1/lifecycle (W28): NEXUS Guardian (Batch 5 lane E; PROTOTYPE, sandbox).

``POST /continuity/checks`` (W27): provider error classification (429 quota no retry; Retry-After honoured;
ambiguous acceptance never duplicated) -> credit runway and billing health (stale/unknown not green; low runway
alert; payment failure isolated; no recharge) -> independent watchdog and incident fan-out (read-only state; never
acked or reset) -> provider failover (affected lanes held; unauthorized fallback held; no restriction bypass) ->
backup/DR/security (checksums from ``BN_BACKUP_DIR``, read-only; a manual restore receipt; P0 if unverified).

``POST /lifecycle/checks`` (W28): asset/renewal inventory (expired blocked, unknown flagged) -> recorded TLS/DNS/
endpoint observations (never probed; an unhealthy CTA destination blocks new publishing) -> credential/permission/
subscription lifecycle (vault/env references only; revoked/expired stops the lane; rights do not grow and a
weaker model is never used unnoticed) -> capacity (old data is not a true zero, nothing is green by mistake).

With ``from_records`` (Mission 45) the server reads every observation from the stored records of the brand
(``core.guardian.records``) and the caller sends none; otherwise they are what a person or a test sent.

Each run ends PENDING an independent named human in Approvals (never the requester) or HELD. ``GET .../runs`` lists
the brand's runs under the authenticated scope. Client principals are refused on every endpoint.
"""

# no "from __future__ import annotations": FastAPI must see the per-workflow body model object

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import GuardianParams
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.core.guardian import records as guardian_records
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
REPORT_KEYS = {"W27": ("provider_errors", "billing", "watchdog", "failover", "backup"),
               "W28": ("assets", "endpoints", "credentials", "capacity")}


def guardian_summary(view: dict[str, Any], decision: str | None = None) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    g = (view.get("objective") or {}).get("guardian") or {}
    wf = view.get("spec_workflow_id") or g.get("workflow")
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "workflow": wf, "approval_id": view.get("approval_id"),
            "approval_decision": decision, "failure_code": fail.get("code") or fail.get("failure_class"),
            "failure_message": fail.get("message"), "guardian_status": res.get("status"), "from_records": bool(g.get("from_records")),
            "p0": list(res.get("p0") or []), "approval_level": res.get("approval_level"), "payload": res.get("payload"),
            "report": {k: res.get(k) for k in REPORT_KEYS.get(wf or "", ())} if res else None,
            "created_at": view.get("created_at"), "probed": False, "restored": False, "recharged": False,
            "applied": False, "published": False, "synthetic": True}


def _build(svc: SandboxService, prefix: str, workflow: str, body_model: Any) -> APIRouter:
    r = APIRouter(prefix=prefix, dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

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

    @r.post("/checks", status_code=202, response_model=m.GuardianRunResult)
    def checks(body: body_model, request: Request, authorization: str | None = Header(default=None)):  # type: ignore[valid-type]
        p = svc.principal(authorization)
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "Guardian runs need the publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        given = body.model_dump(exclude={"brand_id"})
        if body.from_records:
            if any(v for k, v in given.items() if k not in ("trigger", "note", "from_records")):
                raise SandboxError(422, "VALIDATION_FAILED", "from_records reads the observations itself: send none")
            given |= guardian_records.read(svc.db, svc.settings, workflow, p.scope.tenant_id, b)
        try:
            params = GuardianParams(workflow=workflow, **given)
        except ValidationError as e:
            raise SandboxError(422, "VALIDATION_FAILED", "; ".join(
                f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()[:5])) from e
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        op = f"guardian_{workflow.lower()}"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(svc.brain.submit_guardian, p, b, params, key, corr(request))
            result = guardian_summary(view)
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    @r.get("/runs", response_model=m.GuardianRunList)
    def runs(brand_id: str | None = None, limit: int = 50,
             authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        rows = svc.brain.store.list(p.scope.tenant_id, b, limit=max(1, min(limit, 100)), workflow_id=workflow)
        ids = [x["approval_id"] for x in rows if x.get("approval_id")]
        dec: dict[str, str] = {}
        if ids:
            with svc.db.scoped(p.scope.tenant_id, b) as conn:
                dec = {str(a): d for a, d in conn.execute(
                    text("SELECT approval_id, decision FROM approvals WHERE approval_id = ANY(:ids)"),
                    {"ids": ids}).all()}
        items = []
        for x in rows:
            v = svc.brain.view(x, include_events=False)
            items.append(guardian_summary(v, dec.get(v["approval_id"] or "")))
        return {"items": items, "next_cursor": None, "synthetic": True}

    return r


def build_guardian_routers(svc: SandboxService) -> list[APIRouter]:
    return [_build(svc, "/sandbox/v1/continuity", "W27", m.ContinuityCheckCreate),
            _build(svc, "/sandbox/v1/lifecycle", "W28", m.LifecycleCheckCreate)]


__all__ = ["build_guardian_routers", "guardian_summary"]
