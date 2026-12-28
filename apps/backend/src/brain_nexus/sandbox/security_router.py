"""/sandbox/v1/security: W23 security isolation and credentials lifecycle (PROTOTYPE, sandbox).

``POST /credential-events`` runs W23 through the Central Brain for one connector of the brand: A46 proposes a
least-privilege grant of a vault *reference* (or denies and logs the attempt), A45 records the credential
status and health event (expired -> connector paused, overdue rotation flagged), A44 runs deny-path probes
(isolation verdict), A47 writes the incident and containment plan on a suspected exposure, and A46 reviews
recovery without removing any control. An independent human then approves or rejects the plan in
Approvals (the requester cannot). ``GET /credentials`` derives each connector's credential state from the
human-approved W23 records; ``GET /events`` lists the brand's W23 runs; ``GET /controls`` the sandbox
operation registry, gates and rotation rules.

Writes need the ``publisher`` or ``brand_editor`` role and an ``Idempotency-Key``. Mission 45: a platform administrator may record
an event for one named brand of one named client (``tenant_id``): it is kept with that client under the administrator's name, noted in
the audit chains of both, and an approver of that client decides. Every other write about a client stays refused. No secret value is
accepted, stored, logged or returned (references and fingerprints only); nothing is applied to a vault,
provider or connector, and nothing is published.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import CredentialLifecycleParams
from brain_nexus.agents.central_brain.security_pipeline import brand_history
from brain_nexus.agents.central_brain.skills_security import (
    CONTROLS_KEPT,
    EVENTS,
    EXPIRY_WARNING_DAYS,
    NOTIFY_ROLES,
    OPERATIONS,
    REFUSED_OPERATIONS,
    ROTATION_MAX_DAYS,
    W23_EXCEPTIONS,
    W23_GATES,
    credential_state,
    fingerprint,
    wire_ts,
)
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope, for_client
from brain_nexus.core.clients import ClientError, ClientStore
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService, channels_for_brand
from brain_nexus.sandbox.step_summary import execution_steps

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
NOTE = ("Sandbox operation registry and rotation rules are planning configuration, not any provider's scopes or "
        "rotation policy; verify them against the provider's official documentation before real use. Credentials "
        "are vault references only; nothing is applied to a vault, provider or connector.")


def security_summary(view: dict[str, Any], decision: str | None = None) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    by_step = {s.get("step_id"): s.get("output") or {} for s in view.get("steps") or []}
    s1 = by_step.get("s1") or {}
    g = res.get("grant") or s1.get("grant") or {}
    audit = res.get("audit") or s1.get("audit") or {}
    cs = res.get("credential") or by_step.get("s2") or {}
    v = res.get("isolation") or by_step.get("s3") or {}
    c = res.get("containment") or by_step.get("s4") or {}
    rec = res.get("recovery") or (by_step.get("s5") or {}).get("recovery") or {}
    inc = c.get("incident") or {}
    probes = v.get("probes") or []
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "approval_id": view.get("approval_id"),
            "approval_decision": decision, "failure_code": fail.get("code") or fail.get("failure_class"),
            "failure_message": fail.get("message"),
            "steps": execution_steps(view), "event": res.get("event") or g.get("event"),
            "connector_id": res.get("connector_id") or g.get("connector_id") or "",
            "platform": res.get("platform") or g.get("platform"), "grantee_role_id": g.get("grantee_role_id"),
            "grant_id": g.get("grant_id"), "grant_decision": g.get("decision"), "grant_action": g.get("action"),
            "denied_attempt": audit.get("denied_attempt"), "reasons": list(g.get("reasons") or []),
            "operations": list(g.get("operations") or []), "tools": list(g.get("tools") or []),
            "privilege_expansion": g.get("privilege_expansion"), "ref_fingerprint": g.get("ref_fingerprint"),
            "credential_status": cs.get("status"), "credential_flags": list(cs.get("flags") or []),
            "connector_action": cs.get("connector_action"), "isolation_verdict": v.get("verdict"),
            "probes_passed": sum(1 for p in probes if p.get("passed")) if probes else None,
            "probes_total": len(probes) if probes else None, "incident_id": inc.get("incident_id"),
            "incident_severity": inc.get("severity"),
            "containment_actions": [{k: a.get(k) for k in ("action", "target", "requires_human", "irreversible",
                                                             "status", "applied")} for a in c.get("actions") or []],
            "restore_state": rec.get("restore_state"),
            "refused_overrides": [r["override"] for r in rec.get("refused_overrides") or []],
            "created_at": view.get("created_at"), "applied_to_real_system": False, "published": False,
            "synthetic": True}


def _flags(issued: str | None, expires: str | None, now: datetime) -> tuple[list[str], str | None]:
    def ts(s: str) -> datetime:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))

    flags: list[str] = []
    due = None
    if issued:
        d = ts(issued) + timedelta(days=ROTATION_MAX_DAYS)
        due = wire_ts(d.isoformat())
        if now > d:
            flags.append("ROTATION_OVERDUE")
    else:
        flags.append("ROTATION_DATE_UNKNOWN")
    if expires:
        left = ts(expires) - now
        if left <= timedelta(0):
            flags.append("EXPIRED")
        elif left <= timedelta(days=EXPIRY_WARNING_DAYS):
            flags.append("EXPIRING_SOON")
    else:
        flags.append("EXPIRY_UNKNOWN")
    return flags, due


def build_security_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/security")
    reads = [Depends(client_scope)]  # an administrator of the platform reads one client's brand (GET only, recorded)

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

    @r.get("/controls", response_model=m.SecurityControlsOut, dependencies=reads)
    def controls(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        ops = [{"operation": k, "description": v, "grantable": True} for k, v in OPERATIONS.items()]
        ops += [{"operation": k, "description": v, "grantable": False} for k, v in REFUSED_OPERATIONS.items()]
        return {"events": list(EVENTS), "operations": ops, "gates": list(W23_GATES), "exceptions": W23_EXCEPTIONS,
                "rotation_max_days": ROTATION_MAX_DAYS, "expiry_warning_days": EXPIRY_WARNING_DAYS,
                "notify_roles": list(NOTIFY_ROLES), "controls_kept": list(CONTROLS_KEPT), "note": NOTE,
                "synthetic": True}

    @r.get("/credentials", response_model=m.CredentialRegistryOut, dependencies=reads)
    def credentials(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        history = brand_history(svc.brain, p.scope.tenant_id, b)
        now = datetime.now(timezone.utc)
        platform = {c["channel_id"]: c["platform"] for c in channels_for_brand(b)}
        out = []
        for cid in sorted({h["connector_id"] for h in history if h.get("connector_id")}):
            st = credential_state([h for h in history if h["connector_id"] == cid])
            cur, last = st["current"], st["last"]
            row: dict[str, Any] = {"connector_id": cid, "platform": platform.get(cid),
                                   "pending_events": len(st["pending_execution_ids"]),
                                   "revoked_references": len(st["revoked_refs"])}
            if cur is not None:
                flags, due = _flags(cur.get("issued_at"), cur.get("expires_at"), now)
                row.update(state="ACTIVE", ref_fingerprint=fingerprint(cur.get("credential_ref")),
                           grantee_role_id=cur.get("grantee_role_id"), operations=cur["operations"],
                           tools=cur["tools"], issued_at=wire_ts(cur.get("issued_at")),
                           expires_at=wire_ts(cur.get("expires_at")),
                           rotation_due_at=due, flags=flags)
            else:
                row.update(state="REVOKED" if last is not None else "NO_CREDENTIAL",
                           ref_fingerprint=fingerprint((last or {}).get("credential_ref")))
            out.append(row)
        return {"brand_id": b, "connectors": out, "rotation_max_days": ROTATION_MAX_DAYS, "note": NOTE,
                "synthetic": True}

    @r.get("/events", response_model=m.CredentialEventList, dependencies=reads)
    def events(brand_id: str | None = None, limit: int = 50,
               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        rows = svc.brain.store.list(p.scope.tenant_id, b, limit=max(1, min(limit, 100)), workflow_id="W23")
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
            items.append(security_summary(v, decisions.get(v["approval_id"] or "")))
        return {"items": items, "next_cursor": None, "synthetic": True}

    @r.post("/credential-events", status_code=202, response_model=m.CredentialEventResult)
    def create(body: m.CredentialEventCreate, request: Request,
               tenant_id: str | None = Query(default=None, min_length=1, max_length=128, description=(
                   "Platform administrators only: record it for this client. The brand is the one of the body.")),
               brand_id: str | None = Query(default=None, max_length=128), authorization: str | None = Header(default=None)):
        who = p = svc.principal(authorization)
        client = tenant_id is not None and tenant_id != who.scope.tenant_id
        if brand_id not in (None, body.brand_id):
            raise SandboxError(422, "VALIDATION_FAILED", "the address and the record name different brands")
        if client:
            try:
                p = for_client(svc.db, who, tenant_id, body.brand_id)  # nobody but a platform administrator gets past this
            except ClientError as e:
                raise SandboxError(e.status, e.code, e.message) from None
        elif not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "credential lifecycle events need the publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        if not any(c["channel_id"] == body.connector_id for c in channels_for_brand(b)):
            raise SandboxError(404, "NOT_FOUND", "connector not found for this brand")
        params = CredentialLifecycleParams(**body.model_dump(exclude={"brand_id"}))
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        op = "credential_lifecycle"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(svc.brain.submit_credential_lifecycle, p, b, params, key, corr(request))
            result = security_summary(view)
            if not result["connector_id"]:
                result["connector_id"] = body.connector_id
            if not result["event"]:
                result["event"] = body.event
            if client:
                with svc.db.scoped(p.scope.tenant_id, b) as conn:
                    ClientStore(svc.db, svc.settings)._audit_both(conn, who, p.scope.tenant_id, "platform.credential_event_recorded", {
                        "execution_id": result["execution_id"], "event": body.event, "connector_id": body.connector_id}, brand=b)
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    return r


__all__ = ["build_security_router", "security_summary"]
