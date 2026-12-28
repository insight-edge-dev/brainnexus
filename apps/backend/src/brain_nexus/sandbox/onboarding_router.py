"""/sandbox/v1/onboarding: W01 universe and brand onboarding (PROTOTYPE, sandbox).

``POST /runs`` runs W01 through the Central Brain for the brand in the caller's scope: A02 proposes the universe and
measurable objectives (no commercial destination assumed), A46 the deny-by-default namespace and access manifest
with the isolation verdict, A41 the proposed versioned policy manifest (unclear eligibility blocked), A45 the
operational environment manifest (vault references only; connection tests NOT_RUN because real adapters are
disabled), A48 the versioned memory namespaces (caller knowledge proposed, rights recorded, instruction-like text
quarantined) and A01 the launch preparation plan with a PASS / MISSING / HELD / BLOCKED readiness checklist.
An independent human then approves or rejects it in Approvals; the requester cannot approve their own run, and a
new brand needs L4. ``GET /gates`` lists the steps and gates; ``GET /runs`` the brand's W01 runs. Writes need the
``publisher`` or ``brand_editor`` role and an ``Idempotency-Key``. Nothing is written to brand memory, no policy
version is created, nothing is activated or published and no provider is called.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain.skills_onboarding import (
    MANDATORY_RULES,
    PLANNING_OPERATIONS,
    W01_EXCEPTIONS,
    W01_GATES,
)
from brain_nexus.core.authz import Principal
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
STEP_OWNERS = (("A02", "O02", "Universe proposal and measurable objectives"),
               ("A46", "O46", "Namespace and access manifest"), ("A41", "O41", "Versioned policy manifest"),
               ("A45", "C045", "Operational environment manifest"), ("A48", "C035", "Versioned memory namespaces"),
               ("A01", "O01", "Launch preparation plan"))
NOTE = ("Proposals only: approving records the decision. Brand memory, policy versions (W26) and channel access are "
        "applied separately by a human. Connection tests are NOT_RUN in the sandbox; real publishing stays blocked.")


def onboarding_summary(view: dict[str, Any], decision: str | None = None) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    outs = {s.get("capability_id"): s.get("output") or {} for s in view.get("steps") or []}
    u = res.get("universe") or outs.get("O02") or {}
    ns = res.get("namespace") or outs.get("O46") or {}
    pol = res.get("policy") or outs.get("O41") or {}
    env = res.get("environment") or outs.get("C045") or {}
    mem = res.get("memory") or outs.get("C035") or {}
    lp = res.get("launch") or outs.get("O01") or {}
    iso = ns.get("isolation") or {}
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "approval_id": view.get("approval_id"),
            "approval_decision": decision, "failure_code": fail.get("code") or fail.get("failure_class"),
            "failure_message": fail.get("message"), "mode": u.get("mode"), "brand_id": view.get("brand_id"),
            "proposed_brand_name": u.get("proposed_brand_name"), "niche": u.get("niche"),
            "readiness": lp.get("readiness"), "checklist": [dict(c) for c in lp.get("checklist") or []],
            "actions": [dict(a) for a in lp.get("actions") or []], "objectives": list(u.get("objectives") or []),
            "commercial_destination": u.get("commercial_destination"), "namespace_id": ns.get("namespace_id"),
            "channels": list(ns.get("entries") or []), "held_routes": list(ns.get("held_routes") or []),
            "isolation_verdict": iso.get("verdict"), "isolation_findings": list(iso.get("findings") or []),
            "policy_mandatory": list(pol.get("mandatory") or []), "policy_rules": list(pol.get("rules") or []),
            "policy_blocked": list(pol.get("blocked") or []), "connectors": list(env.get("connectors") or []),
            "rejected_refs": list(env.get("rejected_refs") or []), "namespaces": list(mem.get("namespaces") or []),
            "proposed_knowledge": list(mem.get("proposed_items") or []),
            "quarantined_knowledge": list(mem.get("quarantined") or []), "preferences": mem.get("preferences"),
            "approval_level": res.get("approval_level"), "approver_role": res.get("approver_role"),
            "created_at": view.get("created_at"), "real_publish_ready": False, "memory_written": False,
            "policy_version_created": False, "activated": False, "published": False, "synthetic": True}


def build_onboarding_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/onboarding")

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

    @r.get("/gates", response_model=m.OnboardingGatesOut)
    def get_gates(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        return {"steps": [{"index": str(i), "role_id": ro, "capability_id": c, "output": o, "gate": W01_GATES[i - 1]}
                          for i, (ro, c, o) in enumerate(STEP_OWNERS, start=1)],
                "exceptions": W01_EXCEPTIONS,
                "mandatory_rules": [{"rule": k, "detail": d} for k, d in MANDATORY_RULES],
                "planning_operations": list(PLANNING_OPERATIONS), "note": NOTE, "synthetic": True}

    @r.get("/runs", response_model=m.OnboardingList)
    def list_runs(brand_id: str | None = None, limit: int = 50,
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        rows = svc.brain.store.list(p.scope.tenant_id, b, limit=max(1, min(limit, 100)), workflow_id="W01")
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
            items.append(onboarding_summary(v, decisions.get(v["approval_id"] or "")))
        return {"items": items, "next_cursor": None, "synthetic": True}

    @r.post("/runs", status_code=202, response_model=m.OnboardingResult)
    def create(body: m.OnboardingCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "onboarding needs the publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        params = body.to_params()
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        op = "brand_onboarding"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(svc.brain.submit_onboarding, p, b, params, key, corr(request))
            result = onboarding_summary(view)
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    return r


__all__ = ["build_onboarding_router", "onboarding_summary"]
