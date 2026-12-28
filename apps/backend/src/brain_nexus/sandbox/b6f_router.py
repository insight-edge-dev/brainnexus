"""Batch 6 lane F (PROTOTYPE, sandbox): evidence runs for W13, W15 and W31-W34, mirroring the Guardian router.

| Prefix | Workflow |
|---|---|
| ``/sandbox/v1/seo-diagnostics`` | W13 organic SEO diagnostics (analysis only; website scope HOLD) |
| ``/sandbox/v1/journeys`` | W15 audience journey and CTA (preparation only; step 6 prepare-only) |
| ``/sandbox/v1/subscriptions`` | W31 subscription & entitlements (sandbox calculation; inputs PENDING_OWNER); with ``from_records``
  (Mission 45) the plan, payments and documents of the client as they are stored |
| ``/sandbox/v1/tenancy`` | W32 multi-tenant self-service (isolation, onboarding, privacy evidence); ``from_records`` likewise |
| ``/sandbox/v1/monitoring`` | W33 multiverse monitoring (cockpit, views, optimization proposals); with ``from_records``
  (Mission 45) the server reads everything from the stored records of the brand |
| ``/sandbox/v1/certification`` | W34 final engineering certification (checklists; T19/T47/T50/T51/T48 PENDING) |
| ``/sandbox/v1/launch-readiness`` | W25 launch gate preparation (Batch 7 lane E; go/no-go request only, canary BLOCKED) |

``POST <prefix>/runs`` (202, Idempotency-Key required) starts one run; ``GET <prefix>/runs`` lists the brand's runs.
Each run ends PENDING an independent named human in Approvals (never the requester) or HELD. Client principals are
refused on every endpoint. Nothing is applied, billed, minted, deployed, released or published, except that the approval of a
W33 run read ``from_records`` may put a cheaper engine into force for its brand (``core.engine_change``).
"""

# no "from __future__ import annotations": FastAPI must see the per-workflow body model object

import hashlib
import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import text

from brain_nexus.agents.central_brain.b6f_params import (
    INPUT_FIELD,
    B6FParams,
    W13Input,
    W15Input,
    W31Input,
    W32Input,
    W33Input,
    W34Input,
    W25Input,
)
from brain_nexus.core import engine_change, monitoring_records
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.core.client_words import record
from brain_nexus.core.clients import is_client_person
from brain_nexus.core.commercial import commercial_records
from brain_nexus.core.service_names import Told
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

READ = {"W33": monitoring_records.read, **commercial_records.READ}
WRITE_ROLES = frozenset({"publisher", "brand_editor"})


class _Brand(BaseModel):
    brand_id: str | None = Field(default=None, min_length=1, max_length=120)
    note: str | None = Field(default=None, min_length=3, max_length=500)


class SeoDiagnosticsRunCreate(W13Input, _Brand):
    """W13 run body: caller data only (owned-site audit exports, Search Console exports, manual or synthetic)."""


class JourneyRunCreate(W15Input, _Brand):
    """W15 run body: journey, CTA and measurement inputs (caller data)."""


class SubscriptionRunCreate(W31Input, _Brand):
    """W31 run body: subscription, requests, webhooks, invoices (caller data). Plans/caps/gateway/invoice policy
    are never accepted here: they come from ``config.commercial_pending`` (PENDING_OWNER)."""


class TenancyRunCreate(W32Input, _Brand):
    """W32 run body: niche configuration, lanes, isolation probes, privacy requests (caller data)."""


class MonitoringRunCreate(W33Input, _Brand):
    """W33 run body: metrics, actions, operational records, optimization candidates (caller data)."""


class CertificationRunCreate(W34Input, _Brand):
    """W34 run body: inherited decisions and gate checklists (preparation only; never acceptance evidence)."""


class LaunchReadinessRunCreate(W25Input, _Brand):
    """W25 run body (Batch 7 lane E): launch lanes, recorded test/drill/metric/rights evidence, activation phases and
    a canary plan. Preparation only: steps 6/7 never record a GO or enable a canary (T47/T50/T51 PENDING)."""


class B6FStepSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: int
    capability_id: str
    status: str
    findings: list[str] = []
    holds: list[str] = []
    checks: list[str] = Field(default=[], description="what the server read from the records and found good (W31 and W32 from_records)")
    compared: list[Told] = Field(default=[], description="W33 from_records: every engine that was compared, and why it is not put forward")


class B6FRunResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    execution_id: str
    status: str
    spec_workflow_id: str | None = None
    workflow: str | None = None
    approval_id: str | None = None
    approval_decision: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    evidence_status: str | None = None
    approval_level: str | None = None
    payload: str | None = None
    steps: list[B6FStepSummary] = []
    holds: list[str] = []
    gates_pending: list[str] = []
    created_at: str | None = None
    acceptance_evidence: Literal[False] = False
    applied: bool = Field(default=False, description="true only for a cheaper engine that an approval put into force (Mission 45)")
    engine_change: Told | None = Field(default=None, description="what the approval of this run changes, in one sentence")
    published: Literal[False] = False
    from_records: bool = False
    synthetic: Literal[True] = True


class B6FRunList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[B6FRunResult]
    next_cursor: str | None = None
    synthetic: Literal[True] = True


def told(p: Principal, run: dict[str, Any]) -> dict[str, Any]:
    """A run as this person may read it: which services the platform uses is not for somebody signed in for a client."""
    return record(B6FRunResult.model_validate(run).model_dump(mode="json")) if is_client_person(p) else run


def run_summary(view: dict[str, Any], decision: str | None = None) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    wf = view.get("spec_workflow_id") or ((view.get("objective") or {}).get("b6f") or {}).get("workflow")
    steps = [{"step": o.get("step"), "capability_id": o.get("capability_id"), "status": o.get("status"),
              "findings": list(o.get("findings") or [])[:20], "holds": list(o.get("holds") or []),
              "checks": [f"{r['what']}: {r['text']}" for r in o.get("rows") or [] if r.get("state") == "GOOD" and "what" in r],
              "compared": [r["text"] for r in o.get("rows") or [] if "comparison_id" in r]}
             for o in res.get("steps") or []]
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "workflow": wf, "approval_id": view.get("approval_id"),
            "approval_decision": decision, "failure_code": fail.get("code") or fail.get("failure_class"),
            "failure_message": fail.get("message"), "evidence_status": res.get("status"),
            "approval_level": res.get("approval_level"), "payload": res.get("payload"), "steps": steps,
            "holds": list(res.get("holds") or []), "gates_pending": list(res.get("gates_pending") or []),
            "created_at": view.get("created_at"), "acceptance_evidence": False, "applied": False,
            "engine_change": (res.get("engine_change") or {}).get("text"), "published": False, "from_records": bool((((view.get("objective") or {}).get("b6f") or {}).get(INPUT_FIELD.get(wf or "", "")) or {}).get("from_records")),
            "synthetic": True}


def _build(svc: SandboxService, prefix: str, workflow: str, body_model: Any) -> APIRouter:
    r = APIRouter(prefix=prefix, dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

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

    @r.post("/runs", status_code=202, response_model=B6FRunResult)
    def create(body: body_model, request: Request, authorization: str | None = Header(default=None)):  # type: ignore[valid-type]
        p = svc.principal(authorization)  # client principals refused
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", f"{workflow} runs need the publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        data = body.model_dump(exclude={"brand_id", "note"})
        if data.get("from_records"):
            if body.model_fields_set - {"brand_id", "note", "from_records"}:
                raise SandboxError(422, "VALIDATION_FAILED", "from_records reads everything itself: send nothing else")
            data |= READ[workflow](svc.db, svc.settings, p.scope.tenant_id, b)
        try:
            params = B6FParams.model_validate({"workflow": workflow, "note": body.note, INPUT_FIELD[workflow]: data})
        except ValidationError as e:
            raise SandboxError(422, "VALIDATION_FAILED", "; ".join(
                f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()[:5])) from e
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        op = f"b6f_{workflow.lower()}"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=told(p, prior[1]) if prior[0] == 202 else prior[1])
            _, view = svc._brain_call(svc.brain.submit_b6f, p, b, params, key, corr(request))
            result = run_summary(view)
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=told(p, result))

    @r.get("/runs", response_model=B6FRunList)
    def runs(brand_id: str | None = None, limit: int = 50,
             authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)  # client principals refused
        b = brand_of(p, brand_id)
        rows = svc.brain.store.list(p.scope.tenant_id, b, limit=max(1, min(limit, 100)), workflow_id=workflow)
        ids = [x["approval_id"] for x in rows if x.get("approval_id")]
        dec: dict[str, str] = {}
        if ids:
            with svc.db.scoped(p.scope.tenant_id, b) as conn:
                dec = {str(a): d for a, d in conn.execute(
                    text("SELECT approval_id, decision FROM approvals WHERE approval_id = ANY(:ids)"),
                    {"ids": ids}).all()}
        items = []
        for x in rows:
            v = svc.brain.view(x, include_events=False)
            items.append(run_summary(v, dec.get(v["approval_id"] or "")))
        if any(x["engine_change"] and x["approval_decision"] == "GO" for x in items):
            with svc.db.scoped(p.scope.tenant_id, b) as conn:
                done = {x["execution_id"] for x in engine_change.history(conn, p.scope.tenant_id, b) if x["applied"]}
            for x in items:
                x["applied"] = x["execution_id"] in done
        return {"items": [told(p, x) for x in items], "next_cursor": None, "synthetic": True}

    return r


ROUTES = (("/sandbox/v1/seo-diagnostics", "W13", SeoDiagnosticsRunCreate),
          ("/sandbox/v1/journeys", "W15", JourneyRunCreate),
          ("/sandbox/v1/subscriptions", "W31", SubscriptionRunCreate),
          ("/sandbox/v1/tenancy", "W32", TenancyRunCreate),
          ("/sandbox/v1/monitoring", "W33", MonitoringRunCreate),
          ("/sandbox/v1/certification", "W34", CertificationRunCreate),
          ("/sandbox/v1/launch-readiness", "W25", LaunchReadinessRunCreate))  # Batch 7 lane E


def build_b6f_routers(svc: SandboxService) -> list[APIRouter]:
    return [_build(svc, prefix, wf, model) for prefix, wf, model in ROUTES]


__all__ = ["build_b6f_routers", "run_summary", "B6FRunResult", "B6FRunList", "ROUTES"]
