"""/sandbox/v1/recovery: W24 durable event processing and failure recovery (PROTOTYPE, sandbox).

``POST /events`` runs W24 through the Central Brain for one failed/held execution of the brand. The failure is
first claimed in ``recovery_claims`` (unique per failure, in the transaction that creates the run): a second or
concurrent event for the same failure gets 409 ``RECOVERY_ALREADY_CLAIMED`` naming the existing claim, creates
nothing and is recorded in the audit log. A45 then records the processing claim (defence in depth), A03 checkpoints the subject
(out-of-order recovery refused), A47 classifies it (bounded backoff with jitter for transient failures only,
dead-letter when repeated, block when permanent/unauthorized, reconcile when a side effect is possible, hold
on a watchdog freeze), A29 reconciles receipts (C041; never a re-publish), A47 plans the resume or rollback and
A44 writes the incident report. A named human then approves or rejects it in Approvals (the requester cannot).

``POST /events/{execution_id}/resume`` is the only way a recovery acts, and only in the sandbox: after a human
GO of a plan whose resume is allowed, with the watchdog re-checked (fail closed), it re-submits the subject's
objective under the plan's NEW derived idempotency key. The resumed run gets a fresh plan through every gate
(no earlier, unapproved output is replayed) and ends at its own human approval; nothing is published.
``GET /events`` lists the brand's W24 runs (or those of one run), each with the run it was continued as; ``GET /controls`` the classification table and backoff settings.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import RECOVERY_TRIGGERS, FailureRecoveryParams, ObjectiveRequest
from brain_nexus.agents.central_brain.recovery_pipeline import (
    CLAIM_CONFLICT,
    RecoveryClaimConflict,
    recovery_rows,
    watchdog_fact,
)
from brain_nexus.agents.central_brain.skills_recovery import (
    BACKOFF,
    DISPOSITIONS,
    ESCALATE_ON_TIMEOUT,
    RECONCILE_STATES,
    W24_EXCEPTIONS,
    W24_GATES,
)
from brain_nexus.core.authz import WHOLE_BRAND, Principal, property_in_scope
from brain_nexus.core.client_read import client_scope
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
OTHER_RUN = "This run belongs to another property; somebody with access to the whole brand resumes it."
NOTE = ("Backoff values and the classification table are sandbox configuration. Every retry, resume, rollback and "
        "corrective action is a proposal pending a named human; nothing is retried automatically, applied to an "
        "external system or published.")


def recovery_summary(view: dict[str, Any], decision: str | None = None) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    by_step = {s.get("step_id"): s.get("output") or {} for s in view.get("steps") or []}
    c = res.get("claim") or by_step.get("s1") or {}
    cp = res.get("checkpoint") or by_step.get("s2") or {}
    d = res.get("disposition") or (by_step.get("s3") or {}).get("disposition") or {}
    rec = res.get("reconciliation") or by_step.get("s4") or {}
    pl = res.get("plan") or (by_step.get("s5") or {}).get("plan") or {}
    inc = res.get("incident") or by_step.get("s6") or {}
    wd = inc.get("watchdog") or {}
    obj = ((view.get("objective") or {}).get("failure_recovery") or {})
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "approval_id": view.get("approval_id"),
            "approval_decision": decision, "failure_code": fail.get("code") or fail.get("failure_class"),
            "failure_message": fail.get("message"),
            "subject_execution_id": res.get("subject_execution_id") or obj.get("subject_execution_id") or "",
            "subject_workflow_id": res.get("subject_workflow_id") or (c.get("trace") or {}).get("subject_workflow_id"),
            "trigger": res.get("trigger") or obj.get("trigger"), "event_key": c.get("event_key"),
            "claim_decision": c.get("decision"), "duplicate_of": c.get("duplicate_of"),
            "checkpoint_decision": cp.get("decision"), "checkpoint_problems": list(cp.get("problems") or []),
            "failed_step": cp.get("failed_step"), "disposition": d.get("disposition"), "category": d.get("category"),
            "retry_attempt": d.get("attempt"), "retry_schedule_s": list(d.get("schedule_s") or []),
            "reconcile_state": rec.get("state"), "plan_kind": pl.get("kind"), "resume_allowed": pl.get("resume_allowed"),
            "refusals": list(pl.get("refusals") or []), "incident_id": inc.get("incident_id"),
            "severity": inc.get("severity"), "approval_level": res.get("approval_level"),
            "corrective_actions": [{k: a.get(k) for k in ("action", "owner_role", "requires_human", "irreversible",
                                                           "status")} for a in inc.get("corrective_actions") or []],
            "watchdog_available": wd.get("available"), "watchdog_frozen": wd.get("frozen"),
            "resumed_execution_id": None, "created_at": view.get("created_at"), "applied": False,
            "published": False, "synthetic": True}


def build_recovery_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/recovery", dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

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

    def decisions(tenant: str, brand: str, ids: list[Any]) -> dict[str, str]:
        if not ids:
            return {}
        with svc.db.scoped(tenant, brand) as conn:
            return {str(a): d for a, d in conn.execute(
                text("SELECT approval_id, decision FROM approvals WHERE approval_id = ANY(:ids)"), {"ids": ids}).all()}

    def continued(tenant: str, brand: str, rows: list[dict[str, Any]]) -> dict[str, str]:
        """The run each approved plan was continued as. The stored run under the plan's own key says so, also when the
        caller of the resume never got its answer."""
        keys = {k: str(x["execution_id"]) for x in rows
                if (k := ((x.get("result") or {}).get("plan") or {}).get("new_idempotency_key"))}
        if not keys:
            return {}
        with svc.db.scoped(tenant, brand) as conn:
            return {keys[k]: str(e) for e, k in conn.execute(
                text("SELECT execution_id, idempotency_key FROM brain_executions WHERE tenant_id=:t AND brand_id=:b"
                     " AND idempotency_key = ANY(:k)"), {"t": tenant, "b": brand, "k": list(keys)}).all()}

    def submit(*args: Any) -> tuple[bool, dict[str, Any]]:
        """A concurrent or repeated event for an already claimed failure: 409 naming the existing claim (the
        DB constraint decided; nothing was created; the refusal is in the audit log)."""
        try:
            return svc.brain.submit_failure_recovery(*args)
        except RecoveryClaimConflict as e:
            raise SandboxError(409, CLAIM_CONFLICT, str(e), details=e.details) from e

    def key_of(request: Request) -> str:
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        return key

    @r.get("/controls", response_model=m.RecoveryControlsOut)
    def controls(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        return {"triggers": list(RECOVERY_TRIGGERS), "dispositions": list(DISPOSITIONS),
                "reconcile_states": list(RECONCILE_STATES), "backoff": dict(BACKOFF), "gates": list(W24_GATES),
                "exceptions": W24_EXCEPTIONS, "escalate_on_timeout": sorted(ESCALATE_ON_TIMEOUT), "note": NOTE,
                "synthetic": True}

    @r.get("/events", response_model=m.RecoveryEventList)
    def events(brand_id: str | None = None, limit: int = 50,
               subject_execution_id: str | None = Query(default=None, max_length=36,
                                                        description="Only the checks of this one run, the newest first."),
               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        n = max(1, min(limit, 100))
        if subject_execution_id:  # also a check that has only just begun
            rows = recovery_rows(svc.brain, p.scope.tenant_id, b, subject_execution_id)[::-1][:n]
        else:
            rows = svc.brain.store.list(p.scope.tenant_id, b, limit=n, workflow_id="W24")
        dec = decisions(p.scope.tenant_id, b, [x["approval_id"] for x in rows if x.get("approval_id")])
        later = continued(p.scope.tenant_id, b, rows)
        items = []
        for x in rows:
            v = svc.brain.view(x, include_events=False)
            items.append({**recovery_summary(v, dec.get(v["approval_id"] or "")),
                          "resumed_execution_id": later.get(v["execution_id"])})
        wd = watchdog_fact(p.scope.tenant_id, b)
        return {"items": items, "next_cursor": None, "synthetic": True,
                "may_continue_now": wd.get("status") == "OK" and not wd["frozen"] and not wd["systemic"]}

    @r.post("/events", status_code=202, response_model=m.RecoveryEventResult)
    def create(body: m.RecoveryEventCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "failure recovery needs the publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        params = FailureRecoveryParams(**body.model_dump(exclude={"brand_id"}))
        key = key_of(request)
        op = "failure_recovery"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(submit, p, b, params, key, corr(request))
            result = recovery_summary(view)
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    @r.post("/events/{execution_id}/resume", status_code=202, response_model=m.RecoveryResumeResult)
    def resume(execution_id: str, request: Request, brand_id: str | None = None,
               authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "a resume needs the publisher or brand_editor role")
        b = brand_of(p, brand_id)
        key_of(request)  # required on every POST; the resume key itself is the plan's derived key
        t = p.scope.tenant_id
        row = svc.brain.store.get(t, b, execution_id)
        if row is None or row.get("spec_workflow_id") != "W24":
            raise SandboxError(404, "NOT_FOUND", "recovery execution not found")
        res = row.get("result") or {}
        plan = res.get("plan") or {}
        if row["status"] != "AWAITING_APPROVAL" or not row.get("approval_id"):
            raise SandboxError(409, "RESUME_NOT_APPROVED", f"recovery is {row['status']}; nothing to resume")
        if decisions(t, b, [row["approval_id"]]).get(str(row["approval_id"])) != "GO":
            raise SandboxError(409, "RESUME_NOT_APPROVED", "a named human has not approved this recovery plan")
        if not plan.get("resume_allowed") or not plan.get("new_idempotency_key"):
            raise SandboxError(409, "RESUME_NOT_ALLOWED", "the approved plan does not allow a resume: "
                               + "; ".join(plan.get("refusals") or ["no resume in this plan"]))
        wd = watchdog_fact(t, b)
        if wd["frozen"] or wd["systemic"]:
            raise SandboxError(409, "WATCHDOG_FROZEN", f"resume refused: {wd['reason']}")
        if wd.get("status") != "OK":  # Batch 5 lane E (PROVISIONAL): MISSING / STALE / INVALID watchdog -> hold
            raise SandboxError(409, "WATCHDOG_UNHEALTHY", f"resume refused: watchdog {wd.get('status')}: "
                               f"{wd['reason']}")
        subject = svc.brain.store.get(t, b, res["subject_execution_id"])
        if subject is not None and not property_in_scope(p, subject["property_id"]):
            raise SandboxError(403, "SCOPE_DENIED", OTHER_RUN if subject["property_id"] else WHOLE_BRAND)
        if subject is not None and subject["status"] == "CANCELLED":  # defence in depth (A47 blocks it too)
            raise SandboxError(409, "RESUME_NOT_ALLOWED", "a cancelled execution is never resumed")
        if subject is None or subject["status"] not in ("FAILED", "HELD"):
            raise SandboxError(409, "SUBJECT_CHANGED", "the subject execution is no longer in a recoverable state")
        req = ObjectiveRequest.model_validate(subject["objective"])
        if req.failure_recovery is not None:
            raise SandboxError(409, "RESUME_NOT_ALLOWED", "a recovery run is never resumed by W24")
        new_key = plan["new_idempotency_key"]
        created, view = svc._brain_call(svc.brain.submit, p, req, new_key, corr(request))
        if created:
            # event kind "handoff" (brain_execution_events allows a fixed set): the work moves to a new execution
            svc.brain.store.record(t, b, execution_id, "handoff",
                                   {"event": "recovery_resume", "resumed_execution_id": view["execution_id"], "new_idempotency_key": new_key,
                                    "subject_execution_id": res["subject_execution_id"], "actor_id": p.actor_id},
                                   audit_type="brain.recovery.resumed")
        out = {"recovery_execution_id": execution_id, "subject_execution_id": res["subject_execution_id"],
               "resumed_execution_id": view["execution_id"], "resumed_status": view["status"],
               "new_idempotency_key": new_key, "created": created, "published": False, "synthetic": True}
        return JSONResponse(status_code=202, content=out)

    return r


__all__ = ["build_recovery_router", "recovery_summary"]
