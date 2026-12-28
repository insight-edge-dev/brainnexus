"""/sandbox/v1/benchmark: the real-provider benchmark path (Mission 41 Lane E, operator-approved beyond RC4).

* ``GET  /definition``             the typed, versioned benchmark definition (12 deliverables, samples, stages)
* ``GET  /plan``                   maximum cost per operation of a stage (ESTIMATED / PENDING_OWNER) + conflicts
* ``POST /runs``                   run a stage for a brand (``Idempotency-Key``; mock by default; live is gated)
* ``GET  /runs``                   benchmark runs in the caller's scope
* ``GET  /runs/{run_id}``          one run: samples, deliverables (QC), plan, preflight, result
* ``GET  /runs/{run_id}/evidence`` per-deliverable evidence records from the authoritative tables (read-only)
* ``GET  /readiness``              the provider readiness matrix (generated offline) + this stack's activation records

Internal principals only (a client principal is refused by ``svc.principal``). Tenant / brand / property scope comes
from the principal; a run chains the existing endpoints with the caller's own credentials. A live run is refused
before anything is submitted unless every activation record, approved cap and remaining budget holds
(``network_calls: 0``). Nothing is approved, published or uploaded to a platform here.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from brain_nexus.core.client_read import client_scope
from brain_nexus.core.clients import is_client_person
from brain_nexus.core.service_names import plain, told, told_all
from brain_nexus.media import media_status
from brain_nexus.media.media_status import MediaStatus
from brain_nexus.media.benchmark import LABEL
from brain_nexus.media.benchmark.definition import BenchmarkDefinition
from brain_nexus.media.benchmark.runner import BenchmarkError, BenchmarkRunCreate, BenchmarkRunner
from brain_nexus.sandbox.service import SandboxError, SandboxService, platform_only

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
RUN_ID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
READINESS_FILE = ("docs", "sandbox", "M41_PROVIDER_READINESS.json")


_MONEY = re.compile(r"cost|usd|price|microcredit|ledger|charge|budget|stage_maximum")
_AMOUNT = re.compile(r"\busd\b|microcredit|[$€₹]\s?\d", re.I)


def without_prices(x: Any) -> Any:
    """A run or its evidence without what the services cost us: for the people of a client."""
    if isinstance(x, dict):
        return {k: without_prices(v) for k, v in x.items() if not _MONEY.search(k)}
    if isinstance(x, list):
        return [without_prices(v) for v in x]
    return "not shown here" if isinstance(x, str) and _AMOUNT.search(x) else x


_SERVICES = frozenset({"preflight", "providers", "calls_by_provider", "model_id"})  # the accounts, their limits and models are the platform's

# what the server itself wrote about a step; what people wrote (a script, a title, a brief) is never changed
_WRITTEN_HERE = frozenset({"provider_id", "op", "engine", "media_store", "media_store_problem", "reason", "reasons", "message", "note",
                           "provider", "generation_reason", "stored_asset_id"})
_FIELDS = {"cloudinary_asset_id": "stored_asset_id"}  # a field that carries the name of a service itself


def for_client(x: Any) -> Any:
    """A run or its evidence for the people of a client, on its own addresses and as a stored run of the brain (``/brain/executions``):
    no price, no account, and what a service does in place of its name."""
    def of(v: Any, here: bool = False) -> Any:
        if isinstance(v, dict):
            return {(n := _FIELDS.get(k, k)): of(y, n in _WRITTEN_HERE) for k, y in v.items() if k not in _SERVICES}
        if isinstance(v, (list, tuple)):
            return [of(y, here) for y in v]
        return plain(v) if here and isinstance(v, str) else v

    return without_prices(of(x))


class _Open(BaseModel):
    model_config = ConfigDict(extra="allow")


class BenchmarkPlanOut(_Open):
    label: str
    stage: str
    mode: str
    brand_id: str | None
    providers: dict[str, str]
    media_store: str
    stage_maximum: str
    lines: list[dict[str, Any]]
    conflicts: list[dict[str, Any]]
    pending_owner: list[str]
    by_provider: list[dict[str, Any]] = []
    left_out: list[dict[str, Any]] = []
    fits: bool = True
    max_usd: str | None = None
    store_uploads: dict[str, Any] | None = None  # Cloudinary only: planned uploads vs the GO's request ceiling
    live_command: str | None = None
    synthetic: bool = True


class BenchmarkAssetStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sha256: str
    media_status: MediaStatus


class BenchmarkRunOut(_Open):
    label: str
    run_id: str
    tenant_id: str
    brand_id: str
    property_id: str | None
    stage: str | None
    mode: str | None
    status: str
    definition_sha256: str | None
    definition_version: str | None
    requested_by: str
    plan: dict[str, Any]
    samples: list[dict[str, Any]]
    deliverables: list[dict[str, Any]]
    result: dict[str, Any]
    failure: dict[str, Any] | None
    human_acceptance: Literal["PENDING"] = "PENDING"
    publish: Literal["BLOCKED"] = "BLOCKED"
    approval_effect: Literal["NONE"] = "NONE"
    synthetic: bool
    asset_statuses: list[BenchmarkAssetStatus] | None = None  # answered for one run only
    created_at: str
    updated_at: str


class BenchmarkRunSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str
    brand_id: str
    stage: str | None
    mode: str | None
    status: str
    deliverables: int
    completed: int
    synthetic: bool
    created_at: str
    updated_at: str


class BenchmarkRunList(BaseModel):
    items: list[BenchmarkRunSummary]
    label: str = LABEL
    synthetic: bool = True


class BenchmarkEvidenceOut(_Open):
    label: str
    run_id: str
    stage: str | None
    mode: str | None
    status: str
    items: list[dict[str, Any]]
    not_reported: str
    human_acceptance: Literal["PENDING"] = "PENDING"
    publish: Literal["BLOCKED"] = "BLOCKED"
    synthetic: bool


class BenchmarkReadinessCount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str
    count: int


class BenchmarkActivationPresence(BaseModel):
    """Presence only (never an actor, a limit or a timestamp); the gateway re-checks every record per request."""

    model_config = ConfigDict(extra="forbid")
    provider_id: str
    owner_verify: bool
    provider_approve: bool
    billing_approve: bool
    go: bool


class BenchmarkReadinessOut(_Open):
    label: str
    available: bool
    providers: list[str]
    checks: list[dict[str, Any]]
    rows: list[dict[str, Any]]
    counts: list[BenchmarkReadinessCount]
    pending_owner: list[str]
    held: list[str]
    ready_for_live_first_stage: bool
    generated_on: str | None
    activation_records: list[BenchmarkActivationPresence]
    network_calls: int = 0


def _sql(q: str) -> Any:
    from sqlalchemy import text

    return text(q)


def _ts(v: Any) -> str:
    """UTC ms-Z (the console's wire rule for every *_at value)."""
    from datetime import datetime

    from brain_nexus.core.contracts import format_utc

    return format_utc(v) if isinstance(v, datetime) else str(v)


def build_benchmark_router(svc: SandboxService, *, gateway: Callable[[], Any] | None = None,
                           inputs: Callable[[], Any] | None = None) -> APIRouter:
    """``gateway`` / ``inputs``: injectable factories (tests use fake transports; the default is the configured
    provider gateway with every real-mode gate and the owner's consent registries)."""
    r = APIRouter(prefix="/sandbox/v1/benchmark", dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

    def gw(tenant: str | None = None, brand: str | None = None) -> Any:
        """``tenant`` / ``brand``: whose bought speech a presenter clip may be lip-synced to. A plan needs none."""
        if gateway is not None:
            return gateway()
        from brain_nexus.connectors.provider_gateway import ProviderGateway
        from brain_nexus.connectors.provider_setup import configure_gateway

        def speech(sha: str) -> tuple[bytes, str]:
            from brain_nexus.media import media_jobs as mj

            st = mj.job_store(db=svc.db)
            if st is None:
                raise LookupError("the media store is not configured")
            return st.get(tenant, brand, sha), st.head(tenant, brand, sha).info.mime_type

        return configure_gateway(ProviderGateway(svc.db, svc.settings), audio_source=speech if brand else None)

    def runner(request: Request) -> BenchmarkRunner:
        from brain_nexus.agents.central_brain.production_b9c_dispatch import forwarded_headers

        return BenchmarkRunner(svc, request.app, forwarded_headers(request.headers), gateway_factory=gw,
                               inputs_factory=inputs)

    def guarded(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except BenchmarkError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from e

    def out(p: Any, view: dict[str, Any]) -> dict[str, Any]:
        v = for_client(view) if is_client_person(p) else dict(view)
        v["created_at"], v["updated_at"] = _ts(v.get("created_at")), _ts(v.get("updated_at"))
        return BenchmarkRunOut.model_validate(v).model_dump(mode="json")

    def statuses(p: Any, view: dict[str, Any]) -> list[dict[str, Any]]:
        """What every file of the run is (the one derivation of ``media.media_status``)."""
        files: dict[str, bool] = {}

        def walk(x: Any, syn: bool) -> None:
            if isinstance(x, dict):
                syn = bool(x.get("synthetic", syn))
                for k in ("sha256", "primary_sha256", "asset_sha256"):
                    v = x.get(k)
                    if isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v):
                        files[v] = files.get(v, False) or syn
            for v in x.values() if isinstance(x, dict) else x if isinstance(x, list) else ():
                walk(v, syn)

        walk([view["samples"], view["deliverables"]], bool(view["synthetic"]))
        with svc.db.scoped(p.scope.tenant_id, view["brand_id"]) as conn:
            found = media_status.of(conn, p.scope.tenant_id, view["brand_id"], files, recorded=files)
        return [{"sha256": k, "media_status": v} for k, v in found.items()]

    @r.get("/definition", response_model=BenchmarkDefinition)
    def definition_view(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        from brain_nexus.media.benchmark.definition import definition

        svc.principal(authorization)
        d = definition().model_dump(mode="json")
        for s in d["samples"]:  # a client's people read what a sample is for, not who would make it
            s["live_provider"] = s["live_provider"] if told(s["live_provider"] or "") == (s["live_provider"] or "") else None
        for x in d["deliverables"]:
            for s in x["steps"]:
                s["note"] = told(s["note"])
        return d

    @r.get("/plan", response_model=BenchmarkPlanOut)
    def plan(stage: Literal["smoke", "full", "first"] = Query(default="smoke", description="first = smoke (old name)"),
             mode: Literal["mock", "live"] = Query(default="live"),
             brand_id: str | None = Query(default=None, max_length=128),
             authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Maximum cost per operation. ``live`` = the providers the live stage is defined for (the brand's provider
        pipeline must resolve to them) and the media store Cloudinary; ``mock`` = the brand's mock selection."""
        from brain_nexus.media import provider_pipeline as pp
        from brain_nexus.media.benchmark import costs
        from brain_nexus.media.benchmark import live as L
        from brain_nexus.media.benchmark import real as R
        from brain_nexus.media.benchmark.definition import definition

        p = platform_only(svc.principal(authorization), also="team")  # what the services cost us is not for a client's people
        b = p.scope.brand_id or brand_id
        d = definition()
        if mode == "live":
            providers = {s.role: s.live_provider for s in d.samples if s.live_provider}
            backend = "cloudinary"
        else:
            pipe, _prob = pp.resolve_safe(b or "", tenant_id=p.scope.tenant_id, db=svc.db)
            providers = {k: v for k, v in L.providers_for(pipe, "mock").items() if k != "presenter_audio"}
            backend = "local"
        name = "full" if stage == "full" else "smoke"
        prices, step = R.confirmed_prices(gw()) if mode == "live" else ({}, 1)
        res = costs.stage_plan(name, providers, backend=backend, live_scope=mode == "live", prices=prices,
                               increment_s=step)
        cmd = None
        if mode == "live":
            cmd = (f"./dev.sh benchmark run --stage {name} --mode live --tenant <tenant> --brand <brand> --operator-id "
                   "<operator actor id> --confirm-spend --max-microcredits <N> --avatar-id <consented avatar> "
                   "--narration-voice-id <English voice> --hindi-voice-id <Hindi voice>")
        return told_all({"label": LABEL, "mode": mode, "brand_id": b, "live_command": cmd, "synthetic": True, **res})

    @r.post("/runs", status_code=202, response_model=BenchmarkRunOut)
    def start(body: BenchmarkRunCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "a benchmark run needs the publisher or brand_editor role")
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip() or len(key) > 200:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        svc.require_client_executable(p.scope.tenant_id)  # suspended clients start nothing
        cid = getattr(request.state, "correlation_id", "missing-correlation-id")
        created, view = guarded(lambda: runner(request).start(p, body, key.strip(), cid))
        status = 202 if created else 200
        if view.get("status") == "DENIED":
            status = 409  # the live preflight refused: every code is in failure.codes; network_calls 0
        return JSONResponse(status_code=status, content=out(p, view))

    def finished_later(p: Any, view: dict[str, Any]) -> None:
        """A piece the run paid for but could not put together, and that was put together afterwards from the same brief and
        the same bought files: shown with that file, its report and its open checks. Only a real one; the run's own record
        stays as it is (``finished_after_run``)."""
        from brain_nexus.agents.central_brain.production_design import deliverable_files, findings

        stopped = {str(r): d for d in view["deliverables"] if d.get("status") == "BLOCKED"
                   and (r := (d.get("content") or {}).get("production_run_id"))}
        if not stopped:
            return
        with svc.db.scoped(p.scope.tenant_id, view["brand_id"]) as conn:
            left = {b: stopped[e] for e, b in conn.execute(_sql(  # the brief its files were ordered for
                "SELECT DISTINCT CAST(execution_id AS text), brief_id FROM provider_request_links WHERE tenant_id=:t AND "
                "brand_id=:b AND CAST(execution_id AS text)=ANY(:e) AND asset_sha256 IS NOT NULL"),
                {"t": p.scope.tenant_id, "b": view["brand_id"], "e": list(stopped)})}
            rows = conn.execute(_sql(
                "SELECT DISTINCT ON (brief_id) brief_id, report_id, verdict, score, report FROM creative_qc_reports WHERE "
                "tenant_id=:t AND brand_id=:b AND brief_id=ANY(:i) AND NOT synthetic ORDER BY brief_id, created_at DESC"),
                {"t": p.scope.tenant_id, "b": view["brand_id"], "i": list(left)}).all()
        for brief, report_id, verdict, score, report in rows:
            made, d = report.get("production") or {}, left[brief]
            files = deliverable_files(made.get("assets") or [])
            if made.get("synthetic") is not False or made.get("fixture") or not files or any(f["synthetic"] for f in files):
                continue
            d.update(status="PRODUCED", verdict=verdict, score=None if score is None else float(score), report_id=report_id,
                     primary_sha256=made.get("primary_sha256") or files[0]["sha256"], assets=files, finished_after_run=True,
                     mandatory_holds=findings(report, simulated=False)[0], synthetic=False)

    def recorded(p: Any, view: dict[str, Any]) -> None:
        """What the records of the same client know about the pieces of this run and the run itself did not keep: the type of
        a file, and the words that were written and paid for (also of a piece that could not be finished)."""
        if view["mode"] == "live":  # a live run makes its own pieces, not those of the mock definition
            from brain_nexus.media.benchmark.pieces import BY_ID

            for d in view["deliverables"]:
                if (piece := BY_ID.get(str(d.get("deliverable_id")))) is not None:
                    d.setdefault("title", piece.title)
            finished_later(p, view)
        files = [a for s in (*view["samples"], *view["deliverables"]) for a in s.get("assets") or []
                 if a.get("sha256") and not a.get("mime_type")]
        made = {str((d.get("content") or {}).get("production_run_id") or ""): d for d in view["deliverables"]}
        if not files and not any(made):
            return
        with svc.db.scoped(p.scope.tenant_id, view["brand_id"]) as conn:
            types = {r[0]: r[1:] for r in conn.execute(_sql(
                "SELECT sha256, mime_type, duration_ms FROM media_assets WHERE tenant_id=:t AND brand_id=:b AND sha256=ANY(:s)"),
                {"t": p.scope.tenant_id, "b": view["brand_id"], "s": [a["sha256"] for a in files]})}
            words = conn.execute(_sql(
                "SELECT CAST(execution_id AS text), result->'state'->'script' FROM brain_executions WHERE tenant_id=:t AND "
                "brand_id=:b AND CAST(execution_id AS text)=ANY(:e)"),
                {"t": p.scope.tenant_id, "b": view["brand_id"], "e": [e for e in made if e]}).all()
        for a in files:
            if a["sha256"] in types:
                a["mime_type"], a["duration_ms"] = types[a["sha256"]][0], a.get("duration_ms") or types[a["sha256"]][1]
        for e, s in words:
            if isinstance(s, dict) and (made[e].get("script") or {}).get("sha256") == s.get("sha256"):
                made[e]["words"] = {k: s.get(k) for k in ("title", "hook", "key_message", "closing", "notice", "pictures")} | {
                    "points": [{k: x.get(k) for k in ("heading", "text")} for x in s.get("points") or []]}

    @r.get("/runs", response_model=BenchmarkRunList)
    def runs(request: Request, limit: int = Query(default=50, ge=1, le=100),
             authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        items = [{**x, "created_at": _ts(x["created_at"]), "updated_at": _ts(x["updated_at"])}
                 for x in runner(request).list(p, limit)]
        return {"items": items, "label": LABEL, "synthetic": True}

    @r.get("/runs/{run_id}", response_model=BenchmarkRunOut)
    def get(request: Request, run_id: str = Path(pattern=RUN_ID),
            authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        v = out(p, guarded(lambda: runner(request).get(p, run_id)))
        recorded(p, v)
        return {**v, "asset_statuses": statuses(p, v)}

    @r.get("/runs/{run_id}/evidence", response_model=BenchmarkEvidenceOut)
    def evidence(request: Request, run_id: str = Path(pattern=RUN_ID),
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        from brain_nexus.media.benchmark import evidence as ev

        p = svc.principal(authorization)
        view = guarded(lambda: runner(request).get(p, run_id))
        found = ev.build(svc, p, view)
        return for_client(found) if is_client_person(p) else found

    @r.get("/readiness", response_model=BenchmarkReadinessOut)
    def readiness(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """The committed matrix (``scripts/m41_provider_readiness.py``, offline tools) re-derived with this stack's
        activation records for the caller's tenant (presence only, read-only). Zero network."""
        from brain_nexus.config.environment import REPO_ROOT
        from brain_nexus.connectors import activation_b91 as act
        from brain_nexus.media.benchmark import readiness as rd

        p = platform_only(svc.principal(authorization), also="team")
        t = p.scope.tenant_id
        overlay: dict[str, dict[str, bool]] = {}
        with svc.db.scoped(t) as conn:
            for prov in rd.FIRST_STAGE_PROVIDERS:
                st = act.status(conn, t, prov)
                overlay[prov] = {k: bool(st.get(k)) for k in act.KINDS}
        # wire shape: ids and statuses are values, never object keys (the console's snake_case key rule)
        presence = [{"provider_id": prov, **{k.lower(): v for k, v in rec.items()}} for prov, rec in overlay.items()]

        def counted(m: dict[str, Any]) -> list[dict[str, Any]]:
            return [{"status": k, "count": int(v)} for k, v in sorted((m.get("counts") or {}).items())]

        path = REPO_ROOT.joinpath(*READINESS_FILE)
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = None
        if not isinstance(saved, dict) or not isinstance(saved.get("tools_reduced"), dict):
            m = rd.matrix({}, live_records=overlay)
            return {**m, "counts": counted(m), "available": False, "activation_records": presence,
                    "detail": "matrix not generated: run apps/backend/scripts/m41_provider_readiness.py"}
        m = rd.matrix(saved["tools_reduced"], plan={"lines": []} if not saved.get("plan_lines") else
                      {"lines": saved["plan_lines"]}, live_records=overlay, generated_on=saved.get("generated_on"))
        return {**m, "counts": counted(m), "available": True, "activation_records": presence,
                "first_stage_plan": saved.get("first_stage_plan"), "definition": saved.get("definition"),
                "detail": "tool outputs from the generator's environment (codes only); activation records from "
                          "this stack's database for your tenant (presence only)"}

    return r


__all__ = ["build_benchmark_router"]
