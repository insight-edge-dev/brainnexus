"""/sandbox/v1/factory: W22 Agent Factory and capacity scaling (PROTOTYPE, sandbox).

``POST /proposals`` runs W22 through the Central Brain for one target role: A63 diagnoses capacity from measured
windows (no count-based scaling without evidence), A61 proposes the expansion with its alternatives (reuse first;
a role definition is not a running process), A62 builds an immutable candidate (no secrets, no privilege
escalation), A64 evaluates it independently with fixtures, A65 records the bounded lifecycle change (hysteresis,
cool-down, hard caps) and A45 reports capacity and stability. A human then approves or rejects the proposal in
Approvals; an approval does not activate anything. ``GET /roles`` lists the registry roles with their status ladder
(logical roles, not running processes); ``GET /proposals`` the brand's W22 runs. Writes need the ``publisher`` or
``brand_editor`` role and an ``Idempotency-Key``. Nothing is registered, activated, spawned or published.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import (
    AgentFactoryParams,
    CapacityLimitsIn,
    FactoryTargetIn,
    RoleProposalIn,
    WorkloadSampleIn,
)
from brain_nexus.agents.central_brain.skills_factory import (
    MIN_EVIDENCE_MINUTES,
    MIN_WINDOWS,
    SANDBOX_MAX_WORKERS,
    SCALE_DOWN_AT,
    SCALE_UP_AT,
    W22_GATES,
)
from brain_nexus.core import role_changes
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.sandbox import brand_places_router
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService
from brain_nexus.sandbox.step_summary import execution_steps

WRITE_ROLES = frozenset({"publisher", "brand_editor"})


def factory_summary(view: dict[str, Any], decision: str | None = None, in_force: bool = False) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    outs = {s.get("capability_id"): s.get("output") or {} for s in view.get("steps") or []}
    diag, prop, cand, ev, rec, rep = (outs.get(c) or {} for c in ("O63", "O61", "O62", "O64", "O65", "C045"))
    r = diag.get("recommendation") or {}
    obj = ((view.get("objective") or {}).get("agent_factory") or {})
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "approval_id": view.get("approval_id"),
            "approval_decision": decision,
            "failure_code": fail.get("code") or fail.get("failure_class"), "failure_message": fail.get("message"),
            "steps": execution_steps(view),
            "trigger": diag.get("trigger") or obj.get("trigger"),
            "target_role_id": res.get("target_role_id") or diag.get("target_role_id") or obj.get("target_role_id", ""),
            "proposal_kind": res.get("proposal_kind") or (prop.get("kind") if prop.get("kind") != "none" else None),
            "load_pattern": diag.get("load_pattern"), "bottleneck": diag.get("bottleneck"), "action": r.get("action"),
            "current_workers": r.get("current_workers"), "recommended_workers": r.get("recommended_workers"),
            "measured": dict(diag.get("measured") or {}), "proposal_decision": prop.get("decision"),
            "alternatives": [{k: a[k] for k in ("option", "feasible", "reason", "requires")}
                             for a in prop.get("alternatives") or []],
            "problems": list(prop.get("problems") or []),
            "rejected_duplicative_roles": list(prop.get("rejected_duplicative_roles") or []),
            "candidate_id": cand.get("candidate_id"), "candidate_status": cand.get("status"),
            "denials": list(cand.get("denials") or []), "recommendation": ev.get("recommendation"),
            "evaluation_checks": [{k: t[k] for k in ("test", "result", "severity", "detail")}
                                  for t in ev.get("tests") or []],
            "lifecycle_state": rec.get("lifecycle_state"), "holds": list(rec.get("holds") or []),
            "approval_requirement": (rec.get("approval") or {}).get("production_level"),
            "capacity_label": rep.get("label"), "created_at": view.get("created_at"), "activated": in_force,
            "measured_here": obj.get("measured") == "stored_runs",
            "registry_changed": False, "published": False, "synthetic": True}


def build_factory_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/factory", dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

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

    @r.get("/roles", response_model=m.FactoryRolesOut)
    def get_roles(department: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        reg = svc.brain.registry
        role_changes.apply(svc.db, reg)
        roles = []
        for rid in sorted(reg.agents):
            a = reg.agents[rid]
            if department is not None and a.department != department:
                continue
            v = reg.view(rid)
            roles.append({"role_id": rid, "name": a.name, "department": a.department, "status": v.status.value,
                          "executable_capabilities": list(v.executable_capabilities),
                          "workflows": list(a.workflow_references)})
        return {"roles": roles, "counts": reg.counts(),
                "label": f"{len(reg.agents)} logical roles (registry data), not running processes",
                "envelope": {"sandbox_max_workers": SANDBOX_MAX_WORKERS, "scale_up_utilization": SCALE_UP_AT,
                             "scale_down_utilization": SCALE_DOWN_AT, "min_windows": MIN_WINDOWS,
                             "min_evidence_minutes": MIN_EVIDENCE_MINUTES, "real_spend_cap": 0},
                "gates": list(W22_GATES), "synthetic": True}

    @r.get("/proposals", response_model=m.AgentFactoryList)
    def list_proposals(brand_id: str | None = None, limit: int = 50,
                       authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        rows = svc.brain.store.list(p.scope.tenant_id, b, limit=max(1, min(limit, 100)), workflow_id="W22")
        ids = [x["approval_id"] for x in rows if x.get("approval_id")]
        decisions: dict[str, str] = {}
        if ids:
            with svc.db.scoped(p.scope.tenant_id, b) as conn:
                decisions = {str(a): d for a, d in conn.execute(
                    text("SELECT approval_id, decision FROM approvals WHERE approval_id = ANY(:ids)"),
                    {"ids": ids}).all()}
        with svc.db.scoped(p.scope.tenant_id, b) as conn:  # Mission 45: an approved number of this brand that is in force
            on = {str(e) for e in conn.execute(text("SELECT execution_id FROM brand_places WHERE tenant_id=:t AND brand_id=:b AND"
                                                    " ended_at IS NULL"), {"t": p.scope.tenant_id, "b": b}).scalars()}
        items = []
        for x in rows:
            v = svc.brain.view(x, include_events=False)
            items.append(factory_summary(v, decisions.get(v["approval_id"] or ""),
                                         str(v["execution_id"]) in on))
        return {"items": items, "next_cursor": None, "synthetic": True}

    @r.post("/proposals", status_code=202, response_model=m.AgentFactoryResult)
    def create(body: m.AgentFactoryCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "the agent factory needs the publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        try:
            params = AgentFactoryParams(
                trigger=body.trigger, summary=body.summary, target_role_id=body.target_role_id,
                samples=tuple(WorkloadSampleIn(**s.model_dump()) for s in body.samples),
                limits=CapacityLimitsIn(**body.limits.model_dump()), target=FactoryTargetIn(**body.target.model_dump()),
                proposal=RoleProposalIn(**body.proposal.model_dump()) if body.proposal else None)
        except ValueError as e:  # pydantic ValidationError is a ValueError
            raise SandboxError(422, "VALIDATION_FAILED", str(e).splitlines()[0][:300]) from e
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        op = "agent_factory"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(svc.brain.submit_agent_factory, p, b, params, key, corr(request))
            result = factory_summary(view)
            if not result["target_role_id"]:
                result["target_role_id"] = body.target_role_id
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    brand_places_router.add(r, svc, brand_of, WRITE_ROLES, factory_summary)
    return r


__all__ = ["build_factory_router", "factory_summary"]
