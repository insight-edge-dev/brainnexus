"""/sandbox/v1/think-tank: W07 Creative Think Tank and multidisciplinary decision (PROTOTYPE, sandbox).

``POST /sessions`` runs W07 through the Central Brain for one brand: A03 plans the session (mode, participants
from the existing pool, decision owner), A55 records one independent, evidence-linked position per participant
(the brand's approved knowledge only), A04 builds the challenge matrix (at most two rounds; a compliance veto;
evidence, not votes, leads), A18 proposes one plan with alternatives and dissent, A44 reviews it independently,
and A48 keeps a bounded session record. A named human then approves or rejects the decision in Approvals; the
requester cannot approve their own session. ``GET /pool`` lists the participant pool and the gates;
``GET /sessions`` the brand's W07 runs. Writes need the ``publisher`` or ``brand_editor`` role and an
``Idempotency-Key``. Nothing is produced or published, no provider is called.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import ThinkTankOptionIn, ThinkTankParams
from brain_nexus.agents.central_brain.skills_thinktank import (
    COUNCIL_LENSES,
    MANDATORY_LENSES,
    MAX_OPTIONS,
    MAX_PARTICIPANTS,
    MAX_ROUNDS,
    MIN_GROUNDING_ITEMS,
    PARTICIPANT_POOL,
    UNMEASURED_METRICS,
    W07_GATES,
)
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService
from brain_nexus.sandbox.step_summary import execution_steps, vote_counts

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
NOTE = ("Participants are deterministic lenses of existing registry roles evaluated inside one step, not separate "
        "agents or LLM calls. Brand knowledge is not independent evidence: every decision is a recommendation "
        f"for a named human. The evidence lens joins an executive council ({', '.join(COUNCIL_LENSES)}).")


def think_tank_summary(view: dict[str, Any], decision: str | None = None) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    outs = {s.get("capability_id"): s.get("output") or {} for s in view.get("steps") or []}
    sess, rec, mx = outs.get("O03") or {}, outs.get("O55") or {}, outs.get("O04") or {}
    plan, review = outs.get("C022") or {}, outs.get("C042") or {}
    rows = {r["option_id"]: r for r in mx.get("matrix") or []}
    recs = {r["option_id"]: r for r in rec.get("options") or []}
    options = []
    for o in sess.get("options") or []:
        r, rr = rows.get(o["option_id"]) or {}, recs.get(o["option_id"]) or {}
        options.append({"option_id": o["option_id"], "title": o["title"], "status": r.get("status"),
                        "evidence_items": len(rr.get("support_ids") or []),
                        "evidence_sources": len(rr.get("support_sources") or []),
                        "support_ids": list(rr.get("support_ids") or []),
                        "rejected_refs": [dict(x) for x in rr.get("rejected_refs") or []],
                        "findings": [dict(x) for x in rr.get("findings") or []]})
    dissent = res.get("dissent") or [
        {"kind": d["kind"], "lens": d["lens"], "role_id": d["role_id"], "preferred_option_id": d["preferred_option_id"],
         "reason": "; ".join(d.get("reasons") or [])[:200]} for d in mx.get("dissent") or []]
    decided = res.get("decision") or {}
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "approval_id": view.get("approval_id"),
            "approval_decision": decision, "failure_code": fail.get("code") or fail.get("failure_class"),
            "failure_message": fail.get("message"),
            "steps": execution_steps(view), "session_id": res.get("session_id") or sess.get("session_id"),
            "mode": res.get("mode") or sess.get("mode"), "question": res.get("question") or sess.get("question"),
            "participants": [{k: p[k] for k in ("lens", "role_id", "role_name", "allocated_by")}
                             for p in sess.get("participants") or []],
            "options": options, "outcome": mx.get("outcome"), "leading_option_id": mx.get("leading_option_id"),
            "decision_title": decided.get("title") or plan.get("title"),
            "direction": decided.get("direction") if res else plan.get("direction"),
            "rounds_used": mx.get("rounds_used"), "max_rounds": mx.get("max_rounds") or sess.get("max_rounds"),
            "votes": vote_counts(mx.get("votes")), "majority_option_id": mx.get("majority_option_id"),
            "votes_decide": False,  # evidence decides, never a majority vote
            "dissent": dissent,
            "alternatives": [{k: str(a[k]) for k in ("option_id", "title", "status", "reason")}
                             for a in (res.get("alternatives") or plan.get("alternatives") or [])],
            "tradeoffs": list(res.get("tradeoffs") or plan.get("tradeoffs") or []),
            "uncertainty": list(res.get("uncertainty") or plan.get("uncertainty") or []),
            "required_validation": list(res.get("required_validation") or plan.get("required_validation") or []),
            "review_disposition": review.get("disposition"), "approval_level": res.get("approval_level"),
            "approver_role": res.get("approver_role"), "record_id": res.get("record_id"),
            "excluded_evidence": [dict(x) for x in rec.get("excluded_evidence") or []],
            "unavailable_metrics": list(UNMEASURED_METRICS), "created_at": view.get("created_at"),
            "published": False, "synthetic": True}


def build_thinktank_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/think-tank", dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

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

    @r.get("/pool", response_model=m.ThinkTankPoolOut)
    def get_pool(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        return {"participants": [{"lens": k, "role_id": v[0], "role_name": v[1], "mandatory": k in MANDATORY_LENSES}
                                 for k, v in PARTICIPANT_POOL.items()],
                "max_participants": MAX_PARTICIPANTS, "max_rounds": MAX_ROUNDS, "max_options": MAX_OPTIONS,
                "min_grounding_items": MIN_GROUNDING_ITEMS, "gates": list(W07_GATES),
                "unavailable_metrics": list(UNMEASURED_METRICS), "note": NOTE, "synthetic": True}

    @r.get("/sessions", response_model=m.ThinkTankList)
    def list_sessions(brand_id: str | None = None, limit: int = 50,
                      authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        rows = svc.brain.store.list(p.scope.tenant_id, b, limit=max(1, min(limit, 100)), workflow_id="W07")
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
            items.append(think_tank_summary(v, decisions.get(v["approval_id"] or "")))
        return {"items": items, "next_cursor": None, "synthetic": True}

    @r.post("/sessions", status_code=202, response_model=m.ThinkTankResult)
    def create(body: m.ThinkTankCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "a think tank session needs the publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        params = ThinkTankParams(
            question=body.question, trigger=body.trigger, session_kind=body.session_kind, impact=body.impact,
            perspectives=tuple(body.perspectives),
            options=tuple(ThinkTankOptionIn(title=o.title, summary=o.summary, knowledge_refs=tuple(o.knowledge_refs))
                          for o in body.options),
            outcome_criteria=tuple(body.outcome_criteria), max_rounds=body.max_rounds,
            target_platform=body.target_platform, target_format=body.target_format)
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        op = "think_tank"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(svc.brain.submit_think_tank, p, b, params, key, corr(request))
            result = think_tank_summary(view)
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    return r


__all__ = ["build_thinktank_router", "think_tank_summary"]
