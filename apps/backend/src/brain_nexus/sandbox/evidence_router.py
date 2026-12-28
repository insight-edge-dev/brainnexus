"""/sandbox/v1/evidence: W04 permitted manual data fallback (PROTOTYPE, sandbox).

``POST /manual`` runs W04 through the Central Brain for one authorized channel: A42 checks the source
permission (method, purposes, fields; scraping and API claims are blocked), A09 validates and labels each
manual observation, A38 updates coverage against the metric definition registry (a gap stays missing,
never zero), A48 assembles the source snapshot (restricted data excluded from the AI index). A human then
approves or rejects the snapshot in Approvals. ``GET /definitions`` lists the sandbox metric definitions and
permitted methods; ``GET /snapshots`` the brand's W04 runs. Writes need the ``publisher`` or
``brand_editor`` role and an ``Idempotency-Key``. Nothing is fetched, scraped or published.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import ManualEvidenceParams, ManualObservationIn
from brain_nexus.agents.central_brain.skills_evidence import (
    FRESHNESS_DAYS,
    PERMITTED_METHODS,
    W04_GATES,
    _ts,
    definitions,
)
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.core.contracts import format_utc
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService, channels_for_brand

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
NOTE = ("These definitions and methods are our own settings for planning, not statements of any platform's current "
        "features, terms or metric definitions; verify them before any real use.")


def _tickets(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"ticket": t["ticket"], "metric": t["metric"], "window": list(t["window"]), "action": t["action"]}
            for t in items]


def _wire_ts(v: str | None) -> str | None:
    """A manual read time is accepted as ``YYYY-MM-DDTHH:MM[:SS]Z``; the wire carries RFC 3339 ms-Z (ADR-0016)."""
    return None if not v else format_utc(_ts(v))


def evidence_summary(view: dict[str, Any], decision: str | None = None) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    outs = {s.get("capability_id"): s.get("output") or {} for s in view.get("steps") or []}
    perm = outs.get("C046") or {}
    ev = outs.get("C047") or {}
    entries = [{"metric": e["metric"], "status": e["status"], "value": e["value"], "reason": e["reason"],
                "observed_at": _wire_ts((e.get("provenance") or {}).get("observed_at"))} for e in res.get("entries", [])]
    ai = res.get("ai_index") or {}
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "approval_id": view.get("approval_id"),
            "approval_decision": decision,
            "failure_code": fail.get("code") or fail.get("failure_class"), "failure_message": fail.get("message"),
            "channel_id": res.get("channel_id") or perm.get("channel_id") or "",
            "platform": res.get("platform") or perm.get("platform"),
            "window": list(res.get("window") or []), "snapshot_id": res.get("snapshot_id"),
            "coverage_ratio": res.get("coverage_ratio"), "entries": entries,
            "counts": {k.lower(): v  # snake_case wire keys
                       for k, v in (res.get("counts") or ev.get("counts") or {}).items()},
            "refresh_tickets": _tickets(res.get("refresh_tickets") or ev.get("refresh_tickets") or []),
            "conflict_tickets": _tickets(res.get("conflict_tickets") or ev.get("conflict_tickets") or []),
            "ai_index_eligible": ai.get("eligible"), "ai_index_reason": ai.get("reason"),
            "permission_decision": perm.get("decision"), "instruction": perm.get("instruction"),
            "created_at": view.get("created_at"), "published": False, "synthetic": True}


def build_evidence_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/evidence", dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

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

    @r.get("/definitions", response_model=m.EvidenceDefinitionsOut)
    def get_definitions(platform: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        if platform not in PERMITTED_METHODS:
            raise SandboxError(422, "VALIDATION_FAILED", "manual evidence is defined for whatsapp and youtube only")
        return {"platform": platform,
                "metrics": [{k: d[k] for k in ("key", "label", "unit", "aggregation", "people", "denominator")}
                            for d in definitions(platform).values()],
                "permitted_methods": [{"method": k, "description": v} for k, v in PERMITTED_METHODS[platform].items()],
                "freshness_days": FRESHNESS_DAYS, "gates": list(W04_GATES), "note": NOTE, "synthetic": True}

    @r.get("/snapshots", response_model=m.ManualEvidenceList)
    def list_snapshots(brand_id: str | None = None, limit: int = 50,
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        rows = svc.brain.store.list(p.scope.tenant_id, b, limit=max(1, min(limit, 100)), workflow_id="W04")
        ids = [x["approval_id"] for x in rows if x.get("approval_id")]
        decisions: dict[str, str] = {}
        if ids:
            with svc.db.scoped(p.scope.tenant_id, b) as conn:
                decisions = {str(a): d for a, d in conn.execute(
                    text("SELECT approval_id, decision FROM approvals WHERE approval_id = ANY(:ids)"),
                    {"ids": ids}).all()}
        items = []
        for x in rows:
            v = svc.brain.view(x, include_events=False)
            items.append(evidence_summary(v, decisions.get(v["approval_id"] or "")))
        return {"items": items, "next_cursor": None, "synthetic": True}

    @r.post("/manual", status_code=202, response_model=m.ManualEvidenceResult)
    def create(body: m.ManualEvidenceCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "manual evidence needs the publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        channel = next((c for c in channels_for_brand(b) if c["channel_id"] == body.channel_id), None)
        if channel is None:
            raise SandboxError(404, "NOT_FOUND", "channel not found for this brand")
        params = ManualEvidenceParams(
            access_reason=body.access_reason, method=body.method, collector_role=body.collector_role,
            purposes=tuple(body.purposes), restricted=body.restricted, ai_permission=body.ai_permission, source_description=body.source_description,
            window_start=body.window_start, window_end=body.window_end,
            observations=tuple(ManualObservationIn(**o.model_dump()) for o in body.observations),
            variant=body.variant)  # Mission 41 S7
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        op = "manual_evidence"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(svc.brain.submit_manual_evidence, p, b, channel["platform"],
                                      channel["channel_id"], params, key, corr(request))
            result = evidence_summary(view)
            if not result["channel_id"]:
                result["channel_id"] = channel["channel_id"]
            if not result["window"]:
                result["window"] = [body.window_start, body.window_end]
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    return r


__all__ = ["build_evidence_router"]
