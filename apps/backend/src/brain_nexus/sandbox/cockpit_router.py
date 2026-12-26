"""/sandbox/v1/cockpit: W19 Decision cockpit and scoped reporting (PROTOTYPE, sandbox).

``GET /snapshot`` is the read path: the audience comes from the authenticated roles (server side, never from the
browser): ``founder`` and team roles (``publisher``, ``brand_editor``, ``sandbox_approver``, ``sandbox_reviewer``)
get the internal cockpit for one brand in scope (workflow status, pending approvals, policy holds, failures,
evidence gaps, content priorities, decision cards, verified activity stream, data freshness); a ``client_viewer``
gets only the latest reporting view a human approved, else nothing. Any other principal is refused.

``POST /reports`` runs W19 through the Central Brain (A46 -> A38 -> A04 -> A45 -> A37) and ends with the client
reporting view PENDING a human approval in Approvals (the requester cannot approve it). It needs a founder,
``publisher`` or ``brand_editor`` role and an ``Idempotency-Key``. ``GET /reports`` lists the brand's W19 runs
(internal audiences only). Nothing here approves, releases, retries or publishes anything, and no provider is
called; every number is a count of recorded rows in the caller's scope.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain import cockpit_pipeline
from brain_nexus.agents.central_brain.contracts import CockpitParams
from brain_nexus.agents.central_brain.skills_cockpit import audience_for
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope, is_client_owner, is_reader
from brain_nexus.core.clients import is_platform_admin
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

RUN_ROLES = frozenset({"founder", "publisher", "brand_editor"})


def report_summary(view: dict[str, Any], decision: str | None = None) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    outs = {s.get("capability_id"): s.get("output") or {} for s in view.get("steps") or []}
    scope, stream, rep = outs.get("O46") or {}, outs.get("C045") or {}, outs.get("C050") or {}
    cards, meas = outs.get("O04") or {}, outs.get("C048") or {}
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "approval_id": view.get("approval_id"),
            "approval_decision": decision, "failure_code": fail.get("code") or fail.get("failure_class"),
            "failure_message": fail.get("message"), "audience": res.get("audience") or scope.get("audience"),
            "stream_status": res.get("stream_status") or stream.get("stream_status"),
            "card_count": res.get("card_count", len(cards.get("cards") or []) if cards else None),
            "measure_count": res.get("measure_count", len(meas.get("measures") or []) if meas else None),
            "exceptions": list(res.get("exceptions") or rep.get("exceptions") or []),
            "client_view": res.get("client_view") or rep.get("client_view"),
            "client_view_sha256": res.get("client_view_sha256") or rep.get("client_view_sha256"),
            "created_at": view.get("created_at"), "performs_actions": False, "published": False, "synthetic": True}


def build_cockpit_router(svc: SandboxService) -> APIRouter:
    # Mission 43: a platform administrator may read one client's brand here (GET only, audited; core/client_read.py)
    r = APIRouter(prefix="/sandbox/v1/cockpit", dependencies=[Depends(client_scope)])

    def corr(request: Request) -> str:
        return getattr(request.state, "correlation_id", "missing-correlation-id")

    def audience(p: Principal) -> str:
        # a platform administrator and the client's own administrator see the team's view
        a = "team" if is_reader(p) or is_client_owner(p) else audience_for(p.roles)
        if a is None and is_platform_admin(p):  # not refused: the page asks which client and brand to open
            raise SandboxError(422, BRAND_REQUIRED, "choose the client and brand to read")
        if a is None:
            raise SandboxError(403, "FORBIDDEN", "no cockpit view for the authenticated roles (deny by default)")
        return a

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

    @r.get("/snapshot", response_model=m.CockpitSnapshotOut)
    def get_snapshot(brand_id: str | None = None, window_days: int = Query(default=7, ge=1, le=90),
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization, client_ok=True)
        a = audience(p)
        b = brand_of(p, brand_id)
        return cockpit_pipeline.snapshot(svc.db, p, a, b, window_days)

    @r.get("/reports", response_model=m.CockpitReportList)
    def list_reports(brand_id: str | None = None, limit: int = 20,
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization, client_ok=True)
        if audience(p) == "client":
            raise SandboxError(403, "FORBIDDEN", "clients see the approved reporting view in the snapshot only")
        b = brand_of(p, brand_id)
        rows = svc.brain.store.list(p.scope.tenant_id, b, limit=max(1, min(limit, 100)), workflow_id="W19")
        ids = [x["approval_id"] for x in rows if x.get("approval_id")]
        decisions: dict[str, str] = {}
        if ids:
            with svc.db.scoped(p.scope.tenant_id, b) as conn:
                decisions = {str(a): d for a, d in conn.execute(
                    text("SELECT approval_id, decision FROM approvals WHERE approval_id = ANY(:ids) AND brand_id=:b"),
                    {"ids": ids, "b": b}).all()}
        items = [report_summary(v, decisions.get(v["approval_id"] or ""))
                 for v in (svc.brain.view(x, include_events=False) for x in rows)]
        return {"items": items, "next_cursor": None, "synthetic": True}

    @r.post("/reports", status_code=202, response_model=m.CockpitReportResult)
    def create(body: m.CockpitReportCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization, client_ok=True)
        a = audience(p)
        if a == "client" or not (p.roles & RUN_ROLES):
            raise SandboxError(403, "FORBIDDEN", "a cockpit report run needs the founder, publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        params = CockpitParams(trigger=body.trigger, window_days=body.window_days, audience=a,
                               requester_roles=tuple(sorted(p.roles)), tenant_wide=p.scope.brand_id is None)
        op = "cockpit_report"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(svc.brain.submit_cockpit_report, p, b, params, key, corr(request))
            result = report_summary(view)
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    return r


__all__ = ["build_cockpit_router", "report_summary"]
