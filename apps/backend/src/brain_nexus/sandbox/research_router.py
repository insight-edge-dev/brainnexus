"""/sandbox/v1/research: W02 historical source ingestion/backfill and W03 live signal monitoring (Batch 4 lane E;
PROTOTYPE, sandbox).

``POST /backfills`` (W02) takes research sources and historical records (manual exports or explicitly synthetic
fixtures): source authorization (no scraping, rank checks or assumed paid connector; gaps routed to W04) -> backfill
queue by source/window (12-24 months demand / 30-90 days content are targets, not a hard gate) -> raw manifests with
fetch provenance (bounded retries; delayed/unavailable/failed never zero; no secrets) -> validated records and a
coverage map (today's counters never stand for history) -> searchable-after-approval evidence and an exclusions
registry (Telegram reporting-only) -> demand baseline and research brief (Day 1 never held for missing backfill).

``POST /signals`` (W03) takes entitled sources, candidate signals and aggregate/consented audience context:
candidates (deduplicated, expired set aside) -> verified dossier or pending evidence (conflicts held) -> audience
context (no sensitive profiling) -> opportunities with rationale and expiry (no auto-publish, no ranking claim) ->
queue with SLA and dependencies (risk overrides urgency).

Every source goes through the source connector gateway: real connectors are disabled stubs. Each run ends PENDING an
independent named human in Approvals (never the requester) or HELD. ``GET /runs`` lists the brand's W02/W03 runs and
``GET /history`` the approved figures and signals the next run counts as well (Mission 45),
``GET /observations`` what became of each approved observation (Mission 46), and
``GET /connectors`` the connector registry (names only, never a secret), under the authenticated scope. Client
principals are refused on every endpoint.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from sqlalchemy import text

from brain_nexus.agents.central_brain import opportunity_engines, research_history
from brain_nexus.agents.central_brain.opportunity_engines import Decision, Family, Gate
from brain_nexus.agents.central_brain.contracts import ResearchParams
from brain_nexus.connectors.source_connectors import readiness_rows
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope, is_reader
from brain_nexus.core.clients import is_platform_admin
from brain_nexus.core.observation_results import ObservationResults
from brain_nexus.sandbox import intelligence_analysis
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
WORKFLOWS = ("W02", "W03")
REPORT_KEYS = {
    "W02": ("sources", "queue", "manifests", "coverage", "records", "evidence_registry", "baselines", "coverage_gaps"),
    "W03": ("candidates", "sources", "polling_targets", "fetches", "dossiers", "audience", "opportunities",
            "observed", "not_scored", "queue", "held_for_clarification"),
}


def research_summary(view: dict[str, Any], decision: str | None = None) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    a = (view.get("objective") or {}).get("research") or {}
    wf = view.get("spec_workflow_id") or a.get("workflow")
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "workflow": wf, "approval_id": view.get("approval_id"),
            "approval_decision": decision, "failure_code": fail.get("code") or fail.get("failure_class"),
            "failure_message": fail.get("message"), "route_to": fail.get("route_to"), "kind": res.get("kind"),
            "evidence_status": res.get("evidence_status"), "evidence_synthetic_only": res.get("evidence_synthetic_only"),
            "queued": len(res["queue"]) if wf == "W03" and isinstance(res.get("queue"), list) else None,
            "route_to_w04": list(res.get("route_to_w04") or []), "approval_level": res.get("approval_level"),
            "payload": res.get("payload"),
            "report": {k: res.get(k) for k in REPORT_KEYS.get(wf or "", ())} if res else None,
            "created_at": view.get("created_at"), "day1_hold": False, "applied": False, "published": False,
            "synthetic": True}


class HistoryPoint(BaseModel):
    start_at: str
    end_at: str
    value: float
    run_id: str


class HistorySeries(BaseModel):
    source_id: str
    metric: str
    unit: str
    kind: str
    practice: bool
    covers: str  # a day, a week, a month or so many days
    region: str | None = None
    points: list[HistoryPoint]


class HistorySignal(BaseModel):
    topic: str
    source_id: str
    observed_at: str
    expires_at: str
    run_id: str
    practice: bool
    in_force: bool


class SignalPiece(BaseModel):
    """What can be made of one approved observation, and the request that was sent for it."""

    run_id: str
    signal_id: str
    make: Literal["update", "answer"]
    topic: str
    claim: str
    seen_by: list[str]
    observed_at: str
    expires_at: str
    why_not: str | None
    request_state: Literal["SUBMITTED", "ACCEPTED", "DECLINED", "CANCELLED"] | None
    content_id: str | None


class HistoryHeld(BaseModel):
    source_id: str
    ai_use: Literal["unknown", "refused"]


class ResearchHistory(BaseModel):
    brand_id: str
    approved_runs: int
    series: list[HistorySeries]
    signals: list[HistorySignal]
    pieces: list[SignalPiece]
    can_ask: bool  # may this person send a request for a piece
    held_back: list[HistoryHeld] = []  # places of approved entries that do not count, because AI may not read them or nobody said that it may


class SubjectEngine(BaseModel):
    """One of the twenty ways to look for subjects; ``source`` is empty while nothing is connected."""

    key: str
    family: Family
    name: str
    meaning: str  # no name in "_at": the pages read such a field as a time and refuse the answer
    source: str | None
    found: int


class SubjectFound(BaseModel):
    topic: str
    engine: str
    engine_name: str
    confidence: float
    decision: Decision
    gates: list[Gate]
    found_by: Literal["plan", "observation", "market"]
    run_id: str | None
    expires_at: str | None
    practice: bool


class SubjectsFound(BaseModel):
    brand_id: str
    engines: list[SubjectEngine]
    items: list[SubjectFound]


class ObservationFigure(BaseModel):
    label: str
    value: float
    platform: str


class ObservationPiece(BaseModel):
    content_id: str
    title: str
    state: Literal["approved", "in_work", "refused", "taken_back"]
    approved_at: str | None
    results: list[ObservationFigure]
    why: str | None  # why there are no results


class ObservationResult(BaseModel):
    """What became of one observation. A time that was not measured is null, never zero."""

    how: Literal["entered", "taken_over", "found"]  # by a person; from a source into the knowledge; by the analysis, which no person approved
    ref: str
    topic: str
    seen_by: list[str]
    practice: bool
    confirmed_at: str | None
    begun: bool
    first_step_minutes: int | None  # to the first request, brief or start of a piece
    piece_minutes: int | None  # to the first approved piece
    why_no_piece: str | None
    pieces: list[ObservationPiece]


class ObservationSource(BaseModel):
    """The approved observations of one source. One that several sources saw counts for each of them."""

    source: str
    practice: bool
    approved: int
    with_piece: int
    usual_step_minutes: int | None
    usual_piece_minutes: int | None
    read_every_minutes: int | None  # what is set for a source that is read by itself
    read_after_minutes: int | None  # how long after its publication an entry was usually read


class ObservationResultList(BaseModel):
    brand_id: str
    limited: bool  # the person sees one property only, so pieces and requests of others are left out
    items: list[ObservationResult]
    more: int
    sources: list[ObservationSource]
    pieces_not_recorded: int  # approved pieces that name no observation


def build_research_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/research", dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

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

    def key_of(request: Request) -> str:
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        return key

    def submit(workflow: str, body: Any, request: Request, authorization: str | None) -> JSONResponse:
        p = svc.principal(authorization)
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "research runs need the publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        try:
            params = ResearchParams(workflow=workflow, **body.model_dump(exclude={"brand_id"}))
        except ValidationError as e:
            raise SandboxError(422, "VALIDATION_FAILED", "; ".join(
                f"{'.'.join(str(x) for x in err['loc'])}: {err['msg']}" for err in e.errors()[:5])) from e
        key = key_of(request)
        op = f"research_{workflow.lower()}"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(svc.brain.submit_research, p, b, params, key, corr(request))
            result = research_summary(view)
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    @r.post("/backfills", status_code=202, response_model=m.ResearchRunResult)
    def backfills(body: m.ResearchBackfillCreate, request: Request, authorization: str | None = Header(default=None)):
        return submit("W02", body, request, authorization)

    @r.post("/signals", status_code=202, response_model=m.ResearchRunResult)
    def signals(body: m.ResearchSignalsCreate, request: Request, authorization: str | None = Header(default=None)):
        return submit("W03", body, request, authorization)

    @r.get("/runs", response_model=m.ResearchRunList)
    def runs(brand_id: str | None = None, workflow: str | None = None, limit: int = 50,
             authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        if workflow is not None and workflow not in WORKFLOWS:
            raise SandboxError(422, "VALIDATION_FAILED", f"workflow must be one of {list(WORKFLOWS)}")
        n = max(1, min(limit, 100))
        rows = [x for w in ((workflow,) if workflow else WORKFLOWS)
                for x in svc.brain.store.list(p.scope.tenant_id, b, limit=n, workflow_id=w)]
        rows.sort(key=lambda x: x["created_at"], reverse=True)
        rows = rows[:n]
        dec = decisions(p.scope.tenant_id, b, [x["approval_id"] for x in rows if x.get("approval_id")])
        items = []
        for x in rows:
            v = svc.brain.view(x, include_events=False)
            items.append(research_summary(v, dec.get(v["approval_id"] or "")))
        return {"items": items, "next_cursor": None, "synthetic": True}

    @r.get("/history", response_model=ResearchHistory)
    def history(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """The approved figures and signals of this brand: what the next calculation counts as well."""
        p = svc.principal(authorization)
        now = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        may = bool(p.human) and not is_platform_admin(p) and not is_reader(p)  # who only reads gets no button: the start refuses them
        return {**research_history.view(svc.db, p.scope.tenant_id, brand_of(p, brand_id), now), "can_ask": may}

    @r.get("/subjects", response_model=SubjectsFound)
    def subjects(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Every subject found in the last 30 days: how sure it is, which checks it passed and what to do with it; and the twenty
        engines that look for subjects, also those without a source (Mission 45, TR01-02)."""
        p = svc.principal(authorization)
        b, now = brand_of(p, brand_id), datetime.now(UTC)
        t = p.scope.tenant_id
        with svc.db.scoped(t, b) as conn:
            rows = intelligence_analysis.load_rows(conn, t, b, now - timedelta(days=30))
            market = intelligence_analysis.opportunities(rows, now, 30, intelligence_analysis.own_source_count(conn, t, b))["opportunities"]
        return {"brand_id": b, **opportunity_engines.view(opportunity_engines.recent(svc.db, t, b), market,
                                                           now.isoformat(timespec="milliseconds").replace("+00:00", "Z"))}

    @r.get("/observations", response_model=ObservationResultList)
    def observations(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """What became of each approved observation: the time to the first request or brief, the time to the approved piece, and what
        the pieces achieved, with a count per source."""
        p = svc.principal(authorization)
        return ObservationResults(svc.db, svc.settings).view(p, p.scope.tenant_id, brand_of(p, brand_id))

    @r.get("/connectors", response_model=m.ResearchConnectorList)
    def connectors(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)  # internal principals only (a client principal is refused)
        return {"items": readiness_rows(), "real_adapters_enabled": False, "synthetic": True}

    return r


__all__ = ["build_research_router", "research_summary"]
