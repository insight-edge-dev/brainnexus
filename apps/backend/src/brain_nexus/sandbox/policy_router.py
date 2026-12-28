"""/sandbox/v1/policy: versioned brand policy and W26 policy/rights changes (PROTOTYPE, sandbox).

``POST /changes`` runs W26 through the Central Brain: a new append-only policy version, the approvals it
invalidates revoked, linked calendar entries held, prepared schedules cancelled, memory built on expired
sources retracted, then one PENDING approval for a human to confirm (or revert) the version. Writes need
the ``publisher`` or ``brand_editor`` role and an ``Idempotency-Key``. Nothing here publishes.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain.compliance import disabled_platforms
from brain_nexus.agents.central_brain.contracts import PolicyChangeParams, PolicyRule
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
VERSION_KEYS = tuple(k for k in m.PolicyVersionOut.model_fields if k != "synthetic")
IMPACT_KEYS = tuple(m.PolicyImpactOut.model_fields)


def version_out(v: dict[str, Any]) -> dict[str, Any]:
    return {**{k: v.get(k) for k in VERSION_KEYS}, "rules": [
        {k: r.get(k) for k in ("rule_id", "rule", "platform", "value", "limit")} for r in v.get("rules") or []],
        "synthetic": True}


def change_summary(view: dict[str, Any]) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "approval_id": view.get("approval_id"),
            "failure_code": fail.get("code") or fail.get("failure_class"), "failure_message": fail.get("message"),
            "policy_id": res.get("policy_id"), "version": res.get("version"), "policy_sha256": res.get("policy_sha256"),
            "revoked_approval_ids": list(res.get("revoked_approval_ids", [])),
            "held_entry_ids": list(res.get("held_entry_ids", [])),
            "cancelled_intent_ids": list(res.get("cancelled_intent_ids", [])),
            "retracted_item_ids": [r["item_id"] for r in res.get("retracted", [])],
            "flagged_approval_ids": list(res.get("flagged_approval_ids", [])), "kept_count": res.get("kept_count", 0),
            "override_requested": bool(res.get("override_requested")),
            "override_refused": bool(res.get("override_refused")), "published": False, "synthetic": True}


def build_policy_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/policy", dependencies=[Depends(client_scope)])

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

    @r.get("", response_model=m.PolicyState)
    def state(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        versions = svc.brain.policy.versions(p.scope.tenant_id, b)
        cur = versions[0] if versions else None
        return {"brand_id": b, "current": version_out(cur) if cur else None,
                "versions": [version_out(v) for v in versions],
                "disabled_platforms": sorted(disabled_platforms((cur or {}).get("rules") or [])), "synthetic": True}

    @r.get("/impacts", response_model=m.PolicyImpactList)
    def impacts(brand_id: str | None = None, policy_id: str | None = None,
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        try:
            rows = svc.brain.policy.impacts(p.scope.tenant_id, b, policy_id)
        except ValueError as e:
            raise SandboxError(422, "VALIDATION_FAILED", "policy_id must be a UUID") from e
        return {"items": [{k: i.get(k) for k in IMPACT_KEYS} for i in rows], "next_cursor": None, "synthetic": True}

    @r.post("/changes", status_code=202, response_model=m.PolicyChangeResult)
    def change(body: m.PolicyChangeCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "policy changes need the publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        try:
            params = PolicyChangeParams(kind=body.kind, summary=body.summary, source_ref=body.source_ref,
                                        rules=tuple(PolicyRule(**x.model_dump()) for x in body.rules),
                                        override_veto=body.override_veto)
        except ValueError as e:
            raise SandboxError(422, "VALIDATION_FAILED", str(e).splitlines()[-1][:300]) from e
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        op = "policy_change"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(svc.brain.submit_policy_change, p, b, params, key, corr(request))
            result = change_summary(view)
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    return r


__all__ = ["build_policy_router"]
