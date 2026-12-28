"""/sandbox/v1/context: W20 context handoffs and their durable task records (PROTOTYPE, sandbox).

``POST /handoffs`` runs W20 through the Central Brain. A48 builds a Context Passport from the brand's
authorized memory and decisions. A46 narrows it to a deny-by-default envelope for the registry-resolved
receiver. A03 writes the durable task record and checks the receipt. A48 records memory feedback. A
human then accepts or rejects the handoff in Approvals. Writes need the ``publisher`` or
``brand_editor`` role and an ``Idempotency-Key``. Nothing here publishes.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import ContextHandoffParams
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
REF_KEYS = tuple(m.HandoffRefOut.model_fields)
DECISION_KEYS = tuple(m.HandoffDecisionOut.model_fields)
CONFLICT_KEYS = tuple(m.HandoffConflictOut.model_fields)


def handoff_out(r: dict[str, Any]) -> dict[str, Any]:
    pp, rec, rcpt = r.get("passport") or {}, r.get("record") or {}, r.get("receipt") or {}
    return {k: r.get(k) for k in (
        "task_id", "brand_id", "property_id", "niche_id", "status", "origin_workflow_id", "target_workflow_id",
        "receiver_role_id", "receiver_capability_id", "subject_kind", "subject_id", "execution_id", "approval_id",
        "originating_owner", "passport_sha256", "envelope_sha256", "record_sha256", "receipt_sha256",
        "context_version", "policy_version", "decided_by", "decided_at", "created_at")} | {
        "due_date": rec.get("due_date"), "expired": bool(r.get("expired")),
        "objective": rec.get("objective") or "", "passport_id": pp.get("passport_id") or "",
        "seal_kind": rcpt.get("seal_kind") or "",
        "sources": [{k: s.get(k) for k in REF_KEYS} for s in pp.get("sources", [])],
        "hypotheses": [{k: s.get(k) for k in REF_KEYS} for s in pp.get("hypotheses", [])],
        "decisions": [{k: d.get(k) for k in DECISION_KEYS} for d in pp.get("decisions", [])],
        "excluded": [{"item_id": e["item_id"], "reason": e["reason"]} for e in pp.get("excluded", [])],
        "conflicts": [{k: c.get(k) for k in CONFLICT_KEYS} for c in pp.get("conflicts", [])],
        "trimmed": int(pp.get("trimmed") or 0), "limit": int(pp.get("limit") or 0),
        "receipt_checks": dict(rcpt.get("checks") or {}), "synthetic": True}


def handoff_summary(view: dict[str, Any]) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    pp = res.get("passport") or {}
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "approval_id": view.get("approval_id"),
            "failure_code": fail.get("code") or fail.get("failure_class"), "failure_message": fail.get("message"),
            "task_id": res.get("task_id"), "target_workflow_id": res.get("target_workflow_id"),
            "receiver_role_id": res.get("receiver_role_id"),
            "receiver_capability_id": res.get("receiver_capability_id"),
            "passport_sha256": pp.get("passport_sha256"), "sources": len(pp.get("sources", [])),
            "hypotheses": len(pp.get("hypotheses", [])), "decisions": len(pp.get("decisions", [])),
            "excluded": len(pp.get("excluded", [])), "conflicts": len(pp.get("conflicts", [])),
            "published": False, "synthetic": True}


def build_context_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/context", dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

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

    @r.get("/handoffs", response_model=m.ContextHandoffList)
    def list_handoffs(brand_id: str | None = None, status: str | None = None, limit: int = 50,
                      authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        if status is not None and status not in ("PENDING_ACCEPTANCE", "ACCEPTED", "REJECTED"):
            raise SandboxError(422, "VALIDATION_FAILED", "unknown status")
        rows = svc.brain.handoffs.list(p.scope.tenant_id, b, status=status, limit=limit)
        return {"items": [handoff_out(x) for x in rows], "next_cursor": None, "synthetic": True}

    @r.get("/handoffs/{task_id}", response_model=m.ContextHandoffOut)
    def get_handoff(task_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        row = svc.brain.handoffs.get(p.scope.tenant_id, p.scope.brand_id, task_id)
        if row is None:  # foreign or unknown ID: indistinguishable on purpose
            raise SandboxError(404, "NOT_FOUND", "handoff not found")
        return handoff_out(row)

    @r.post("/handoffs", status_code=202, response_model=m.ContextHandoffResult)
    def create(body: m.ContextHandoffCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "context handoffs need the publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        params = ContextHandoffParams(subject_kind=body.subject_kind, subject_id=body.subject_id,
                                      target_workflow_id=body.target_workflow_id, purpose=body.purpose,
                                      due_date=body.due_date)
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        op = "context_handoff"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(svc.brain.submit_context_handoff, p, b, params, key, corr(request))
            result = handoff_summary(view)
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    return r


__all__ = ["build_context_router"]
