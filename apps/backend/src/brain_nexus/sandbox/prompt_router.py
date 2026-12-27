"""/sandbox/v1/prompts: W21 prompt optimization and controlled promotion (PROTOTYPE, sandbox).

``POST /optimizations`` runs W21 through the Central Brain for one (role, capability) instruction: A50 records
the hypothesis (permitted evaluation data only; no change may circumvent a restriction), A51 builds a new
challenger version with a limited, defect-mapped diff, A52 compares it independently with the incumbent on the
predeclared fixtures (any regression or safety failure rejects; inconclusive -> a bounded re-evaluation), A53
classifies risk and holds it, A54 writes the immutable release with its rollback target, A40 the scoped
learning record. A human other than the requester approves or rejects the release in Approvals; nothing is
promoted automatically. ``GET /registry`` resolves the baseline, the active version and the release lineage;
``POST /releases/{execution_id}/rollback`` lets a human quarantine an approved release (the pointer returns to
its rollback target). Writes need the ``publisher`` or ``brand_editor`` role (rollback also
``sandbox_approver``) and an ``Idempotency-Key``. No model is called; fixture results are synthetic.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain import prompt_models, prompt_release
from brain_nexus.agents.central_brain.contracts import (
    PromptChangeIn,
    PromptDefectIn,
    PromptEvalCaseIn,
    PromptOptimizationParams,
)
from brain_nexus.agents.central_brain.prompt_pipeline import (
    RollbackRefused,
    load_releases,
    resolve_active,
    target_binding,
)
from brain_nexus.agents.central_brain.skills_prompt import W21_GATES, registered_prompt
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope, for_client
from brain_nexus.core.clients import ClientError, is_platform_admin
from brain_nexus.core.contracts import format_utc
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService
from brain_nexus.sandbox.step_summary import execution_steps

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
ROLLBACK_ROLES = WRITE_ROLES | {"sandbox_approver"}
NOTE = ("An approved version is used from the next model call of this brand on, or only for a share of its pieces while it is "
        "on trial: it is added to the fixed rules of the task and "
        "never replaces them. A rollback counts from the next call on as well, and "
        "a piece written with it that is not published needs a new approval. The test results are typed in by a person and "
        "are marked as synthetic; they never count as proof for a release.")


def _ts(v: Any) -> str | None:
    if v is None or isinstance(v, str):
        return v
    return format_utc(v)


def prompt_summary(view: dict[str, Any], decision: str | None = None) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    outs = {s.get("capability_id"): s.get("output") or {} for s in view.get("steps") or []}
    dossier, cand, ev = outs.get("O50") or {}, outs.get("O51") or {}, outs.get("O52") or {}
    gov, rel = outs.get("O53") or {}, outs.get("O54") or {}
    po = (view.get("objective") or {}).get("prompt_optimization") or {}
    rel = res.get("release") or rel
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "approval_id": view.get("approval_id"),
            "approval_decision": decision,
            "failure_code": fail.get("code") or fail.get("failure_class"), "failure_message": fail.get("message"),
            "steps": execution_steps(view),
            "target_role_id": res.get("target_role_id") or po.get("target_role_id") or "",
            "target_capability_id": res.get("target_capability_id") or po.get("target_capability_id") or "",
            "research_decision": dossier.get("decision"), "candidate_version_id": cand.get("candidate_version_id"),
            "incumbent_version_id": cand.get("parent_version_id") or (dossier.get("baseline") or {}).get("version_id"),
            "recommendation": ev.get("recommendation"), "scorecard": ev.get("scorecard"),
            "regressions": [x["case_id"] for x in ev.get("regression_report") or []], "retest": ev.get("retest"),
            "governance_decision": gov.get("decision"), "risk_class": gov.get("risk_class"),
            "approval_level": gov.get("approval_level"), "release_id": rel.get("release_id"),
            "version_id": rel.get("version_id"), "prompt_sha256": rel.get("prompt_sha256"),
            "rollback_target_version_id": (rel.get("rollback") or {}).get("target_version_id"),
            "active_pointer_moved": False, "created_at": view.get("created_at"), "published": False,
            "synthetic": True}


def models_of(conn: Any, tenant: str, brand: str, execution_id: str, role: str, cap: str) -> list[dict[str, Any]]:
    return [{"task": prompt_release.TITLES[m["task_kind"]], **{k: v for k, v in m.items() if k != "task_kind"}} for m in
            prompt_models.state(conn, tenant, brand, execution_id, prompt_release.tasks_of(role, cap))]


def _version(v: Any) -> dict[str, Any]:
    return {"version_id": v.version_id, "prompt_sha256": v.prompt_sha256, "source": v.source,
            "parent_version_id": v.parent_version_id, "sections": dict(v.sections)}


def build_prompt_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/prompts")
    reads = [Depends(client_scope)]  # Mission 45: an administrator of the platform reads one client's brand (GET only, recorded)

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

    def idem_key(request: Request) -> str:
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        return key

    def body_hash(op: str, request: Request, body: Any) -> str:
        return hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                         sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def decisions_for(p: Principal, b: str, ids: list[Any]) -> dict[str, str]:
        if not ids:
            return {}
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            return {str(a): d for a, d in conn.execute(
                text("SELECT approval_id, decision FROM approvals WHERE approval_id = ANY(:ids)"), {"ids": ids}).all()}

    @r.get("/targets", response_model=m.PromptTargetList, dependencies=reads)
    def targets(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """The instructions a model call follows, with the version this brand uses now."""
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        reg, find = svc.brain.registry, prompt_release.PromptReleases(svc.db, svc.brain.registry)
        out = []
        for role, cap in dict.fromkeys(prompt_release.TARGET_OF.values()):
            now = find.active(p.scope.tenant_id, b, role, cap)
            with svc.db.scoped(p.scope.tenant_id, b) as conn:
                waits = [m["task"] for m in models_of(conn, p.scope.tenant_id, b, now.execution_id, role, cap) if m["test_needed"]] if now else []
            out.append({"role_id": role, "capability_id": cap, "role_name": reg.agents[role].name,
                        "used_for": [prompt_release.TITLES[k] for k in prompt_release.tasks_of(role, cap)],
                        "active_version_id": now.version_id if now else None, "not_used_for": waits})
        return {"items": out, "synthetic": True}

    @r.get("/registry", response_model=m.PromptRegistryOut, dependencies=reads)
    def get_registry(role_id: str, capability_id: str, brand_id: str | None = None,
                     authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        reg = svc.brain.registry
        try:
            target = target_binding(reg, role_id, capability_id)
        except Exception as e:  # noqa: BLE001 - ContextScopeError: unknown role or not its capability
            raise SandboxError(422, "VALIDATION_FAILED", f"{role_id} does not own {capability_id}") from e
        baseline = registered_prompt(reg.snapshot, role_id, capability_id)
        releases = load_releases(svc.brain, p.scope.tenant_id, b, role_id, capability_id)
        active = resolve_active(baseline, releases)
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            runs = prompt_release.uses(conn, b, [x["version_id"] for x in releases if x.get("version_id")])
            models = {x["execution_id"]: models_of(conn, p.scope.tenant_id, b, x["execution_id"], role_id, capability_id) for x in releases if x.get("version_id")}
        items = [{"models": models.get(x["execution_id"], []), "trial": x.get("trial"), "used_by_runs": runs.get(x.get("version_id") or "", 0)} | {k: x.get(k) for k in ("execution_id", "status", "state", "release_id", "version_id",
                                        "parent_version_id", "prompt_sha256", "rollback_target_version_id",
                                        "risk_class", "approval_id", "reason")} | {"created_at": _ts(x.get("created_at"))}
                 for x in releases]
        return {"role_id": role_id, "capability_id": capability_id, "registry_sha256": baseline.registry_sha256,
                "baseline": _version(baseline), "active": _version(active), "releases": items,
                "implemented": target["implemented"],
                "used_for": [prompt_release.TITLES[k] for k in prompt_release.tasks_of(role_id, capability_id)], "gates": list(W21_GATES), "note": NOTE, "synthetic": True}

    @r.get("/optimizations", response_model=m.PromptOptimizationList, dependencies=reads)
    def list_optimizations(brand_id: str | None = None, limit: int = 50,
                           authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        rows = svc.brain.store.list(p.scope.tenant_id, b, limit=max(1, min(limit, 100)), workflow_id="W21")
        decisions = decisions_for(p, b, [x["approval_id"] for x in rows if x.get("approval_id")])
        items = []
        for x in rows:
            v = svc.brain.view(x, include_events=False)
            items.append(prompt_summary(v, decisions.get(v["approval_id"] or "")))
        return {"items": items, "next_cursor": None, "synthetic": True}

    @r.post("/optimizations", status_code=202, response_model=m.PromptOptimizationResult)
    def create(body: m.PromptOptimizationCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "prompt optimization needs the publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        a = svc.brain.registry.agents.get(body.target_role_id)
        if a is None or body.target_capability_id not in a.owned_capabilities:
            raise SandboxError(422, "VALIDATION_FAILED", f"{body.target_role_id} does not own "
                                                         f"{body.target_capability_id}")
        try:
            params = PromptOptimizationParams(
                target_role_id=body.target_role_id, target_capability_id=body.target_capability_id,
                trigger=body.trigger, hypothesis=body.hypothesis, data_source=body.data_source,
                defects=tuple(PromptDefectIn(**d.model_dump()) for d in body.defects),
                changes=tuple(PromptChangeIn(**c.model_dump()) for c in body.changes),
                evaluation=tuple(PromptEvalCaseIn(**c.model_dump()) for c in body.evaluation),
                evaluated_by=body.evaluated_by, evaluation_round=body.evaluation_round,
                min_held_out=body.min_held_out)
        except ValueError as e:
            raise SandboxError(422, "VALIDATION_FAILED", str(e).split("\n")[0][:200]) from e
        key = idem_key(request)
        op = "prompt_optimization"
        h = body_hash(op, request, body)
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(svc.brain.submit_prompt_optimization, p, b, params, key, corr(request))
            result = prompt_summary(view)
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    @r.post("/releases/{execution_id}/rollback", response_model=m.PromptRollbackResult)
    def rollback(execution_id: str, body: m.PromptRollbackCreate, request: Request, brand_id: str | None = None,
                 tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        admin = is_platform_admin(p) and bool(tenant_id)
        if tenant_id and brand_id:  # Mission 45: an administrator of the platform names the client
            try:
                p = for_client(svc.db, p, tenant_id, brand_id)
            except ClientError as e:
                raise SandboxError(e.status, e.code, e.message) from None
        if not (admin or p.roles & ROLLBACK_ROLES):
            raise SandboxError(403, "FORBIDDEN", "rollback needs the publisher, brand_editor or sandbox_approver role")
        b = brand_of(p, brand_id)
        key = idem_key(request)
        op = "prompt_rollback"
        h = body_hash(op, request, body)
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            try:
                out = svc.brain.rollback_prompt_release(p, b, execution_id, body.reason)
            except RollbackRefused as e:
                raise SandboxError(e.status, e.code, e.message) from e
            result = {"execution_id": execution_id, **{k: out[k] for k in (
                "release_id", "quarantined_version_id", "rolled_back_to", "rolled_back_to_sha256", "actor_id",
                "reason", "at", "held")}, "synthetic": True}
            svc._save_idem(p, op, key, h, 200, result)
            return JSONResponse(status_code=200, content=result)

    return r


__all__ = ["build_prompt_router", "prompt_summary"]
