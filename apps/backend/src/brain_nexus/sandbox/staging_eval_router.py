"""/sandbox/v1/staging-eval: controlled OpenAI staging evaluation (Batch 7 lane A; sandbox, pre-T00).

Internal principals only (a client principal is refused). Paid execution is OFF: the approved cap is 0, so a
``mode: "real"`` evaluation is answered with a ``REFUSED`` report listing every missing gate and zero provider
requests. ``mode: "mock"`` runs the twelve Central Brain intelligence tasks through the gateway with the synthetic
adapter (``synthetic: true``; not evidence).

* ``GET  /readiness``: real-execution flag, every missing staging gate (``staging_readiness`` + config/adapter/
  credential *presence*), purpose routes with documentation candidates and deprecation warnings, task readiness.
* ``GET  /smoke-plan``: the first two-request smoke evaluation (plan + worst case; never sends).
* ``POST /evaluations`` (Idempotency-Key): run an evaluation; the report is persisted as a JSON artifact. Optional
  ``inputs`` (task_kind -> input object; at most 12 entries, 32 KiB, 8 levels; home lane A, gap G4).
* ``POST /modality-evaluations`` (Idempotency-Key): mock-only text/image/embedding/speech evaluation through the
  gateway with the synthetic provider (home lane A); never persisted as evidence.
* ``GET  /evaluations``, ``GET /evaluations/{report_id}``: the tenant's reports.
* ``GET  /usage``: NON_BILLABLE staging usage summary (W29 read model).
* ``POST /authorizations``, ``/authorizations/revoke``, ``/shutdown``, ``/resume``, ``/corrections``
  (Idempotency-Key): thin wrappers of ``connectors.staging_usage`` with its role rules and separation (named human
  authorizer; anyone may stop; resume by authorizer or billing_approver; corrections by an independent
  billing_approver). Nothing here approves spend: the spend limit is written only by a human billing approver
  outside the API.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from brain_nexus.connectors import model_routing as mr
from brain_nexus.connectors import staging_eval as se
from brain_nexus.connectors import staging_usage as su
from brain_nexus.core.contracts import format_utc, utc_now_ms
from brain_nexus.sandbox.service import SandboxError, SandboxService, platform_only, whole_brand

MAX_AUTH_DAYS_ENV = "BN_STAGING_EVAL_MAX_AUTH_DAYS"
DEFAULT_MAX_AUTH_DAYS = 7  # conservative default: an authorization expires within a week
_ERR_STATUS = {"NOT_AUTHORIZED": 403, "SELF_APPROVAL": 403, "NOT_FOUND": 404}
Ref = Annotated[str, Field(min_length=1, max_length=300)]
ModelId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]


# ---- request / response models ---------------------------------------------------------------------------------
class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StagingAuthorizationCreate(_In):
    provider_id: Literal["openai"] = "openai"
    allowed_models: Annotated[list[ModelId], Field(min_length=1, max_length=10)]
    expires_at: datetime
    evidence_ref: Ref


class StagingRevokeCreate(_In):
    provider_id: Literal["openai"] = "openai"
    reason: Ref


class StagingControlCreate(_In):
    reason: Ref


class StagingCorrectionCreate(_In):
    corrects_seq: Annotated[int, Field(ge=1)]
    cost_microcredits: Annotated[int, Field(ge=0)] | None
    input_units: Annotated[int, Field(ge=0)] | None = None
    output_units: Annotated[int, Field(ge=0)] | None = None
    reason: Ref
    evidence_ref: Ref


# Home lane A (2026-12-21, gap G4): optional per-task inputs, bounded (untrusted data; validated by each task's model)
MAX_EVAL_INPUTS_BYTES = 32_768
MAX_EVAL_INPUT_DEPTH = 8
TaskKind = Annotated[str, Field(pattern=r"^[a-z_]{1,40}$")]


def _depth(v: Any, d: int = 0) -> int:
    if isinstance(v, dict):
        return max([d + 1] + [_depth(x, d + 1) for x in v.values()])
    if isinstance(v, list):
        return max([d + 1] + [_depth(x, d + 1) for x in v])
    return d


def _bounded_inputs(inputs: dict[str, Any] | None, max_bytes: int = MAX_EVAL_INPUTS_BYTES) -> None:
    if inputs is None:
        return
    raw = json.dumps(inputs, sort_keys=True, separators=(",", ":"), default=str)
    if len(raw.encode("utf-8")) > max_bytes:
        raise ValueError(f"inputs exceed {max_bytes} bytes")
    if _depth(inputs) > MAX_EVAL_INPUT_DEPTH:
        raise ValueError(f"inputs nest deeper than {MAX_EVAL_INPUT_DEPTH} levels")


class StagingEvalRunCreate(_In):
    mode: Literal["mock", "real"] = "mock"
    task_kinds: Annotated[list[TaskKind], Field(max_length=12)] | None = None
    max_microcredits: Annotated[int, Field(ge=1)] | None = None
    # task_kind -> input object for that task (replaces its built-in synthetic sample). Every key must be a selected
    # task (or a known task when task_kinds is omitted); each value must validate against the task's input model.
    inputs: Annotated[dict[TaskKind, dict[str, Any]], Field(max_length=12)] | None = None

    @model_validator(mode="after")
    def _inputs_bounded(self) -> "StagingEvalRunCreate":
        _bounded_inputs(self.inputs)
        if self.inputs and self.task_kinds and (extra := sorted(set(self.inputs) - set(self.task_kinds))):
            raise ValueError(f"inputs given for unselected task kind(s): {', '.join(extra)[:200]}")
        return self


ModalityName = Literal["text", "image", "embedding", "speech"]


class ModalityEvalCreate(_In):
    """Home lane A: mock-only modality evaluation (text, image, embedding, speech) through the gateway."""

    mode: Literal["mock"] = "mock"
    modalities: Annotated[list[ModalityName], Field(min_length=1, max_length=4)] | None = None
    inputs: dict[ModalityName, dict[str, Any]] | None = None

    @model_validator(mode="after")
    def _inputs_bounded(self) -> "ModalityEvalCreate":
        _bounded_inputs(self.inputs)  # type: ignore[arg-type]
        if self.inputs and self.modalities and (extra := sorted(set(self.inputs) - set(self.modalities))):
            raise ValueError(f"inputs given for unselected modality(ies): {', '.join(extra)}")
        return self


class ModalityResultOut(BaseModel):
    modality: ModalityName
    status: Literal["PASS", "FAIL", "HELD", "ERROR"]
    checks: list[str]
    problems: list[str]
    request: dict[str, Any]
    synthetic: Literal[True] = True


class ModalityEvalReport(BaseModel):
    results: list[ModalityResultOut]
    counts: dict[str, int]
    synthetic: Literal[True] = True
    live_validated: Literal[False] = False
    evidence_effect: Literal["NONE"] = "NONE"
    approval_effect: Literal["NONE"] = "NONE"
    network_calls: int
    provider_id: Literal["mock"] = "mock"


class StagingControlResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    action: Literal["AUTHORIZE", "REVOKE", "SHUTDOWN", "RESUME", "CORRECTION"]
    seq: int
    tenant_id: str
    actor_id: str
    recorded_at: str
    synthetic: bool = False


class GateItemOut(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    detail: str


class PurposeCandidateOut(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    model_id: str
    status: str
    source_url: str | None
    read_at: str | None
    notes: str | None
    deprecated: bool
    shutdown_date: str | None
    replacement: str | None
    docs_read_usd_per_1m: dict[str, Any] | None


class PurposeRouteOut(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    purpose: str
    operation: str
    complexity: str
    status: Literal["OWNER_VERIFIED", "PENDING_OWNER", "NOT_CONFIGURED"]
    model_id: str | None
    verified_at: str | None
    candidates: list[PurposeCandidateOut]
    warnings: list[str]


class TaskRouteOut(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    task_kind: str
    purpose: str
    operation: str
    complexity: str
    model_id: str | None
    refused: str | None
    model_ready: bool


class StagingEvalReadiness(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    real_execution: Literal["DISABLED", "ENABLED"]
    ready_for_real_run: bool
    missing: list[GateItemOut]
    purposes: list[PurposeRouteOut]
    tasks: list[TaskRouteOut]
    warnings: list[str]
    approved_cap_microcredits: int
    proposed_initial_cap_usd: str
    real_calls_total: int
    sdk: dict[str, str]
    checked_at: str
    synthetic: Literal[True] = True


class SmokePlanRequestOut(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    operation: str
    complexity: str
    max_output_units: int
    model_id: str | None
    rate_source: str | None
    worst_case_microcredits: int | None
    refused: str | None
    indicative: dict[str, str | None]


class StagingSmokePlan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["smoke_plan"]
    run_id: str
    requests: list[SmokePlanRequestOut]
    request_count: int
    worst_case_total_microcredits: int | None
    worst_case_status: Literal["KNOWN", "UNKNOWN"]
    indicative_upper_bound_usd: str | None
    indicative_status: Literal["DOCS_READ_UNVERIFIED"]
    indicative_note: str
    proposed_initial_cap_usd: str
    approved_cap_microcredits: int
    refusals: list[str]
    local_checks_pass: bool
    network_calls: Literal[0]


class StagingEvalReportList(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    items: list[se.EvalReportSummary]
    synthetic: Literal[True] = True


class StagingUsageSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    purpose: str
    billing_scope: Literal["NON_BILLABLE"]
    commercial_billing: Literal["OFF"]
    requests: int
    records: int
    settled_cost_microcredits: int
    reserved_open_microcredits: int
    input_units: int
    output_units: int
    variance_microcredits: int
    uncertain_request_keys: list[str]
    corrected_requests: int
    items: list[dict[str, Any]]
    window_start: str
    window_end: str


# ---- helpers ---------------------------------------------------------------------------------------------------
def _sdk_version() -> str:
    try:
        import openai  # noqa: PLC0415 - introspection only (no client is built)

        return str(openai.__version__)
    except Exception:  # noqa: BLE001
        return "NOT_INSTALLED"


def _max_auth_days() -> int:
    try:
        return max(1, min(30, int(os.environ.get(MAX_AUTH_DAYS_ENV, DEFAULT_MAX_AUTH_DAYS))))
    except ValueError:
        return DEFAULT_MAX_AUTH_DAYS


def build_staging_eval_router(svc: SandboxService, *, gateway: Callable[[], Any] | None = None,
                              store: Callable[[], se.ReportStore] | None = None) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/staging-eval")

    def gw() -> Any:
        return gateway() if gateway is not None else svc.brain.gateway

    def reports() -> se.ReportStore:
        return store() if store is not None else se.ReportStore(se.report_dir())

    def team(authorization: str | None) -> Any:
        """What our models are, what they cost and how they did in a test: not for somebody signed in for a client."""
        return platform_only(svc.principal(authorization), also="team")

    def registry() -> Any:
        return getattr(svc.brain, "registry", None)

    def key_of(request: Request) -> str:
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip() or len(key) > 200:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        return key

    def idempotent(op: str, body: BaseModel, request: Request, authorization: str | None,
                   fn: Callable[[Any], tuple[int, dict]]) -> JSONResponse:
        p = svc.principal(authorization)
        key = key_of(request)
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            try:
                status, result = fn(p)
            except su.StagingUsageError as e:
                raise SandboxError(_ERR_STATUS.get(e.code, 422), e.code, e.message) from e
            svc._save_idem(p, op, key, h, status, result)
            return JSONResponse(status_code=status, content=result)

    def switch(action: str, p: Any, act: Callable[..., int], **kw: Any) -> tuple[int, dict]:
        whole_brand(p)  # Mission 46: it holds for the whole client
        return control(action, act(svc.db, svc.settings, p, **kw), p)

    def control(action: str, seq: int, p: Any) -> tuple[int, dict]:
        return 200, StagingControlResult(action=action, seq=seq, tenant_id=p.scope.tenant_id, actor_id=p.actor_id,
                                         recorded_at=format_utc(utc_now_ms())).model_dump(mode="json")

    # ---- reads ---------------------------------------------------------------------------------------------------
    @r.get("/readiness", response_model=StagingEvalReadiness)
    def readiness(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        from brain_nexus.agents.central_brain.intelligence import readiness_list
        from brain_nexus.agents.central_brain.intelligence.evaluation import TASK_PURPOSE

        p = team(authorization)
        g = gw()
        data, problem = se.load_provider_config()
        purposes = mr.purpose_readiness(data)
        ready = {t.task_kind: t.model_ready for t in readiness_list()}
        from brain_nexus.agents.central_brain.intelligence.tasks import BRAIN_TASKS

        tasks, refused, models = [], [], []
        for k, s in sorted(BRAIN_TASKS.items()):
            m, why = se.route_for(data, se.probe_request(p.scope.tenant_id, p.scope.brand_id, s.operation,
                                                         s.complexity, TASK_PURPOSE[k]))
            models.append(m)
            if why:
                refused.append(f"{k}: {why}")
            tasks.append({"task_kind": k, "purpose": TASK_PURPOSE[k], "operation": s.operation.value,
                          "complexity": s.complexity.value, "model_id": m, "refused": why,
                          "model_ready": ready.get(k, False)})
        missing = se.real_run_refusals(g, p, data, problem, sorted(set(models), key=str), refused, 1)
        missing = [x for x in missing if x.code not in ("MAX_MICROCREDITS_MISSING", "HUMAN_OPERATOR_REQUIRED")]
        if not g.real_execution_enabled():
            missing.insert(0, se.GateItem(code="REAL_EXECUTION_DISABLED", detail="BN_PROVIDER_REAL_ENABLED is not 1"))
        seen: set[tuple[str, str]] = set()
        uniq = []
        for x in missing:
            if (x.code, x.detail) not in seen:
                seen.add((x.code, x.detail))
                uniq.append({"code": x.code, "detail": x.detail})
        warns = sorted({w for row in purposes for w in row["warnings"]})
        return {"real_execution": "ENABLED" if g.real_execution_enabled() else "DISABLED",
                "ready_for_real_run": not uniq, "missing": uniq, "purposes": purposes, "tasks": tasks,
                "warnings": warns, "approved_cap_microcredits": int(g.approved_cap(p.scope.tenant_id, "openai")),
                "proposed_initial_cap_usd": se.PROPOSED_INITIAL_CAP_USD,
                "real_calls_total": int(g.real_calls.get("openai", 0)),
                "sdk": {"package": "openai", "installed_version": _sdk_version(), "pinned": "3.63.0"},
                "checked_at": format_utc(utc_now_ms()), "synthetic": True}

    @r.get("/smoke-plan", response_model=StagingSmokePlan)
    def smoke_plan(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = team(authorization)
        data, problem = se.load_provider_config()
        plan = se.smoke_plan(data, problem, p.scope.tenant_id)
        plan["approved_cap_microcredits"] = int(gw().approved_cap(p.scope.tenant_id, "openai"))
        return plan

    @r.get("/evaluations", response_model=StagingEvalReportList)
    def list_reports(limit: int = 50, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = team(authorization)
        rows = [se.summarize(x) for x in reports().list(p.scope.tenant_id, limit)
                if (p.brands is None or x.brand_id in p.brands) and (p.scope.brand_id is None or x.brand_id in (None, p.scope.brand_id))]
        return {"items": rows, "synthetic": True}

    @r.get("/evaluations/{report_id}", response_model=se.EvalReport)
    def get_report(report_id: str, authorization: str | None = Header(default=None)) -> se.EvalReport:
        p = team(authorization)
        rep = reports().get(p.scope.tenant_id, report_id)
        if rep is None or (p.brands is not None and rep.brand_id not in p.brands) or (
                p.scope.brand_id is not None and rep.brand_id not in (None, p.scope.brand_id)):
            raise SandboxError(404, "NOT_FOUND", "no evaluation report with this id in scope")
        return rep

    @r.get("/usage", response_model=StagingUsageSummary)
    def usage(days: int = 30, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = team(authorization)
        end = datetime.now(timezone.utc) + timedelta(minutes=1)
        start = end - timedelta(days=max(1, min(days, 366)))
        with svc.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            s = su.summary(conn, p.scope.tenant_id, p.scope.brand_id, start.isoformat(), end.isoformat())
        s["items"] = json.loads(json.dumps(s["items"], default=str))
        return {**s, "window_start": start.isoformat(), "window_end": end.isoformat()}

    # ---- evaluation run ---------------------------------------------------------------------------------------------
    @r.post("/evaluations", response_model=se.EvalReport)
    def run(body: StagingEvalRunCreate, request: Request, authorization: str | None = Header(default=None)):
        from brain_nexus.agents.central_brain.intelligence.evaluation import EvaluationError, evaluate_tasks

        team(authorization)

        def go(p: Any) -> tuple[int, dict]:
            data, problem = se.load_provider_config() if body.mode == "real" else (None, None)
            from brain_nexus.agents.central_brain.intelligence.tasks import BRAIN_TASKS

            if body.inputs and (unknown := sorted(set(body.inputs) - set(BRAIN_TASKS))):
                raise SandboxError(422, "UNKNOWN_TASK", f"inputs for unknown task kind(s): {', '.join(unknown)[:200]}")
            try:
                rep = evaluate_tasks(gw(), p, mode=body.mode, task_kinds=body.task_kinds,
                                     max_microcredits=body.max_microcredits, data=data, config_problem=problem,
                                     registry=registry(), inputs=body.inputs)
            except EvaluationError as e:
                raise SandboxError(422, e.code, e.message) from e
            reports().save(rep)
            return 200, rep.model_dump(mode="json")

        return idempotent(f"staging_eval_run_{body.mode}", body, request, authorization, go)

    # ---- home lane A: mock-only modality evaluation (text, image, embedding, speech) ------------------------------
    @r.post("/modality-evaluations", response_model=ModalityEvalReport)
    def run_modalities(body: ModalityEvalCreate, request: Request, authorization: str | None = Header(default=None)):
        from brain_nexus.analytics import content_eval_modalities as cem

        def go(p: Any) -> tuple[int, dict]:
            g = gw()
            before = int(getattr(g, "real_calls", {}).get("openai", 0))
            try:
                rep = cem.run_modalities(
                    cem.gateway_executor(g, p), tenant_id=p.scope.tenant_id, brand_id=p.scope.brand_id,
                    modalities=body.modalities, inputs=body.inputs,
                    network_calls=lambda: int(getattr(g, "real_calls", {}).get("openai", 0)) - before)
            except cem.ModalityInputError as e:
                raise SandboxError(422, "INPUT_INVALID", str(e)[:300]) from e
            return 200, ModalityEvalReport.model_validate(rep.as_dict()).model_dump(mode="json")

        return idempotent("staging_eval_modalities_mock", body, request, authorization, go)

    # ---- staging_usage controls (role rules live in connectors.staging_usage) --------------------------------------
    @r.post("/authorizations", response_model=StagingControlResult)
    def authorize(body: StagingAuthorizationCreate, request: Request,
                  authorization: str | None = Header(default=None)):
        def go(p: Any) -> tuple[int, dict]:
            whole_brand(p)
            exp = body.expires_at if body.expires_at.tzinfo else body.expires_at.replace(tzinfo=timezone.utc)
            now = datetime.now(timezone.utc)
            if exp <= now or exp > now + timedelta(days=_max_auth_days()):
                raise SandboxError(422, "EXPIRY_INVALID",
                                   f"expires_at must be in the future and within {_max_auth_days()} days")
            seq = su.authorize(svc.db, svc.settings, p, provider_id=body.provider_id,
                               allowed_models=list(body.allowed_models), expires_at=exp,
                               evidence_ref=body.evidence_ref)
            return control("AUTHORIZE", seq, p)

        return idempotent("staging_eval_authorize", body, request, authorization, go)

    @r.post("/authorizations/revoke", response_model=StagingControlResult)
    def revoke(body: StagingRevokeCreate, request: Request, authorization: str | None = Header(default=None)):
        return idempotent("staging_eval_revoke", body, request, authorization,
                          lambda p: switch("REVOKE", p, su.revoke, provider_id=body.provider_id, reason=body.reason))

    @r.post("/shutdown", response_model=StagingControlResult)
    def shutdown(body: StagingControlCreate, request: Request, authorization: str | None = Header(default=None)):
        return idempotent("staging_eval_shutdown", body, request, authorization,
                          lambda p: switch("SHUTDOWN", p, su.shutdown, reason=body.reason))

    @r.post("/resume", response_model=StagingControlResult)
    def resume(body: StagingControlCreate, request: Request, authorization: str | None = Header(default=None)):
        return idempotent("staging_eval_resume", body, request, authorization,
                          lambda p: switch("RESUME", p, su.resume, reason=body.reason))

    @r.post("/corrections", response_model=StagingControlResult)
    def corrections(body: StagingCorrectionCreate, request: Request,
                    authorization: str | None = Header(default=None)):
        return idempotent("staging_eval_correct", body, request, authorization,
                          lambda p: switch("CORRECTION", p, su.correct, corrects_seq=body.corrects_seq,
                              cost_microcredits=body.cost_microcredits, input_units=body.input_units,
                              output_units=body.output_units, reason=body.reason,
                              evidence_ref=body.evidence_ref))

    return r


__all__ = ["StagingAuthorizationCreate", "StagingControlCreate", "StagingControlResult", "StagingCorrectionCreate",
           "StagingEvalReadiness", "StagingEvalRunCreate", "StagingRevokeCreate", "StagingSmokePlan",
           "build_staging_eval_router"]
