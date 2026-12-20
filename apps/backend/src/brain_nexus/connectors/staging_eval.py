"""Staging-evaluation reports, gates and the two-request smoke plan (Batch 7 lane A; sandbox, pre-T00).

Authorizes nothing. Paid execution stays OFF: the approved cap is 0, so every real evaluation is REFUSED with the
structured list of what is missing (and ``real_provider_calls == 0``). Mock evaluations run through the same gateway
path with the synthetic adapter; their reports say ``synthetic: true`` and ``evidence_eligible: false`` and can never
satisfy a gate.

* ``EvalItemReport`` / ``EvalAggregate`` / ``EvalReport``: per request (task) and aggregate output schema validity,
  deterministic quality checks (task checks, evidence provenance, length, output guard findings), latency, tokens,
  cost (from rates; unknown => ``UNKNOWN``, never 0 by default), failure classification (``FailureClass``).
* ``ReportStore``: JSON artifacts under a configured directory (``BN_STAGING_EVAL_DIR``, default the git-ignored
  ``.local/staging_eval``), one subdirectory per tenant (hashed name), never in the repository tree in tests.
* ``real_run_refusals``: every pre-condition of a real run at once (config, adapter flag, credential *presence*,
  routes and OWNER_VERIFIED rates, the gateway's ``staging_readiness``, approved cap vs. the run ceiling).
* ``smoke_plan``: the first two-request smoke evaluation (one TEXT, one STRUCTURED, 16 output units each): routes,
  worst-case cost from owner-verified rates (``None`` = UNKNOWN), and an *indicative* figure from docs-read prices
  labelled ``DOCS_READ_UNVERIFIED`` (never read by a gate).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import statistics
import uuid
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.connectors import model_routing as mr
from brain_nexus.connectors.provider_types import (
    Complexity,
    ContentPart,
    ErrorKind,
    Message,
    Operation,
    ProviderError,
    ProviderRequest,
)

REPORT_DIR_ENV = "BN_STAGING_EVAL_DIR"
DEFAULT_REPORT_DIR = ".local/staging_eval"
PROPOSED_INITIAL_CAP_USD = "5.00"  # PROPOSAL only; never read by any gate. The approved cap is 0.
SMOKE_MAX_OUTPUT_UNITS = 16
_REPORT_ID = re.compile(r"^ser-[0-9a-f]{32}$")
Mode = Literal["mock", "real"]

SMOKE_SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"],
                "additionalProperties": False}


# ---- report models -------------------------------------------------------------------------------------------------
class QualityCheck(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    passed: bool
    detail: str = ""


class GateItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    detail: str


class EvalItemReport(BaseModel):
    """One evaluated task (one logical model task; up to 1 + repair_budget provider requests)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_kind: str
    purpose: str
    operation: str
    complexity: str
    provider_id: str
    model_id: str | None
    outcome: Literal["MODEL_OUTPUT_VALID", "FALLBACK", "NOT_RUN"]
    schema_valid: bool                 # the provider answer validated against the strict output schema
    checks: tuple[QualityCheck, ...]
    guard_findings: tuple[str, ...]
    fallback_used: bool
    fallback_reason: str | None
    failure_class: str | None          # FailureClass value, None when the model output was valid
    error_kind: str | None
    charge_status: str | None
    gateway_reasons: tuple[str, ...]
    requests: int = Field(ge=0)
    latency_ms: int | None
    input_units: int | None
    output_units: int | None
    cost_microcredits: int | None
    cost_status: Literal["NONE", "KNOWN", "ESTIMATED", "UNKNOWN"]
    synthetic: bool


class EvalAggregate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    items: int
    model_output_valid: int
    fallbacks: int
    not_run: int
    schema_valid_rate: float | None
    checks_passed: int
    checks_total: int
    guard_findings: int
    requests: int
    latency_ms_p50: int | None
    latency_ms_max: int | None
    input_units: int | None
    output_units: int | None
    cost_microcredits: int | None
    cost_status: Literal["NONE", "KNOWN", "ESTIMATED", "UNKNOWN"]
    failure_classes: dict[str, int]
    real_provider_calls: int


class EvalReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    kind: Literal["brain_tasks", "smoke"]
    mode: Mode
    status: Literal["COMPLETED", "REFUSED", "HALTED"]
    tenant_id: str
    brand_id: str | None
    requested_by: str
    run_id: str
    created_at: str
    max_microcredits: int | None
    gate_refusals: tuple[GateItem, ...]
    items: tuple[EvalItemReport, ...]
    aggregate: EvalAggregate
    attribution: dict[str, str]
    synthetic: bool
    evidence_eligible: bool            # False for synthetic or refused runs: never gate evidence
    notes: tuple[str, ...] = ()


class EvalReportSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    report_id: str
    kind: str
    mode: str
    status: str
    created_at: str
    requested_by: str
    items: int
    model_output_valid: int
    real_provider_calls: int
    cost_microcredits: int | None
    cost_status: str
    synthetic: bool


def summarize(r: EvalReport) -> EvalReportSummary:
    a = r.aggregate
    return EvalReportSummary(report_id=r.report_id, kind=r.kind, mode=r.mode, status=r.status,
                             created_at=r.created_at, requested_by=r.requested_by, items=a.items,
                             model_output_valid=a.model_output_valid, real_provider_calls=a.real_provider_calls,
                             cost_microcredits=a.cost_microcredits, cost_status=a.cost_status, synthetic=r.synthetic)


def new_report_id() -> str:
    return f"ser-{uuid.uuid4().hex}"


# ---- failure classification ---------------------------------------------------------------------------------------
_KIND_TO_FAILURE: dict[str, str] = {
    ErrorKind.BUDGET_EXCEEDED.value: "SPEND_DENIED",
    ErrorKind.QUOTA_EXHAUSTED.value: "SPEND_DENIED",
    ErrorKind.NOT_AUTHORIZED.value: "POLICY_BLOCKED",
    ErrorKind.PROVIDER_DISABLED.value: "POLICY_BLOCKED",
    ErrorKind.AUTHENTICATION.value: "POLICY_BLOCKED",
    ErrorKind.CONTENT_POLICY.value: "POLICY_BLOCKED",
    ErrorKind.CIRCUIT_OPEN.value: "TRANSIENT",
    ErrorKind.CONCURRENCY_LIMIT.value: "TRANSIENT",
    ErrorKind.RATE_LIMITED.value: "TRANSIENT",
    ErrorKind.SERVER_ERROR.value: "TRANSIENT",
    ErrorKind.CONNECT_TIMEOUT.value: "TRANSIENT",
    ErrorKind.READ_TIMEOUT.value: "TIMEOUT",
    ErrorKind.CANCELLED.value: "CANCELLED",
    ErrorKind.RESPONSE_INVALID.value: "OUTPUT_INVALID",
    ErrorKind.INVALID_REQUEST.value: "CAPABILITY_UNSUPPORTED",
    ErrorKind.UNSUPPORTED.value: "CAPABILITY_UNSUPPORTED",
}


def classify_failure(fallback_reason: str | None) -> tuple[str | None, str | None]:
    """(FailureClass value, ErrorKind value) for a model-task fallback reason; (None, None) when no failure."""
    from brain_nexus.agents.central_brain.contracts import FailureClass

    if fallback_reason is None:
        return None, None
    if fallback_reason.startswith("PROVIDER_ERROR:"):
        kind = fallback_reason.split(":", 1)[1]
        return FailureClass(_KIND_TO_FAILURE.get(kind, "INTERNAL")).value, kind
    fc = {"OUTPUT_INVALID_AFTER_REPAIRS": "OUTPUT_INVALID", "PROVIDER_DENIED": "SPEND_DENIED",
          "NO_PROVIDER_HANDLE": "MISSING_CONTEXT", "MODEL_MODE_DETERMINISTIC": "POLICY_BLOCKED",
          "RUNTIME_WITHOUT_BINDING": "MISSING_CONTEXT"}.get(fallback_reason, "INTERNAL")
    return FailureClass(fc).value, None


def aggregate(items: list[EvalItemReport] | tuple[EvalItemReport, ...], real_provider_calls: int) -> EvalAggregate:
    items = list(items)
    lat = [i.latency_ms for i in items if i.latency_ms is not None]
    ran = [i for i in items if i.outcome != "NOT_RUN"]

    def total(field: str) -> int | None:
        vals = [getattr(i, field) for i in ran]
        return None if any(v is None for v in vals) else sum(vals)

    costs = [i.cost_microcredits for i in ran]
    statuses = {i.cost_status for i in ran if i.requests > 0}
    if not ran or all(i.requests == 0 for i in ran):
        cost, cstatus = 0, "NONE"
    elif any(c is None for c in costs) or "UNKNOWN" in statuses:
        cost, cstatus = None, "UNKNOWN"
    else:
        cost, cstatus = sum(c or 0 for c in costs), ("ESTIMATED" if "ESTIMATED" in statuses else "KNOWN")
    fcs: dict[str, int] = {}
    for i in items:
        if i.failure_class:
            fcs[i.failure_class] = fcs.get(i.failure_class, 0) + 1
    return EvalAggregate(
        items=len(items), model_output_valid=sum(i.outcome == "MODEL_OUTPUT_VALID" for i in items),
        fallbacks=sum(i.outcome == "FALLBACK" for i in items), not_run=sum(i.outcome == "NOT_RUN" for i in items),
        schema_valid_rate=(round(sum(i.schema_valid for i in ran) / len(ran), 4) if ran else None),
        checks_passed=sum(c.passed for i in items for c in i.checks),
        checks_total=sum(len(i.checks) for i in items), guard_findings=sum(len(i.guard_findings) for i in items),
        requests=sum(i.requests for i in items),
        latency_ms_p50=int(statistics.median(lat)) if lat else None, latency_ms_max=max(lat) if lat else None,
        input_units=total("input_units"), output_units=total("output_units"), cost_microcredits=cost,
        cost_status=cstatus, failure_classes=dict(sorted(fcs.items())), real_provider_calls=real_provider_calls)


# ---- persistence -------------------------------------------------------------------------------------------------
def report_dir(environ: Mapping[str, str] | None = None) -> Path:
    from brain_nexus.config.environment import REPO_ROOT

    env = os.environ if environ is None else environ
    p = Path(env.get(REPORT_DIR_ENV) or DEFAULT_REPORT_DIR)
    return p if p.is_absolute() else REPO_ROOT / p


class ReportStore:
    """JSON artifact per report: ``<root>/<sha256(tenant)[:16]>/<report_id>.json``. Tenant-scoped reads."""

    def __init__(self, root: str | Path):
        self.root = Path(root)

    def _dir(self, tenant_id: str) -> Path:
        return self.root / hashlib.sha256(tenant_id.encode()).hexdigest()[:16]

    def save(self, report: EvalReport) -> Path:
        d = self._dir(report.tenant_id)
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{report.report_id}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(report.model_dump(mode="json"), sort_keys=True, indent=1), encoding="utf-8")
        tmp.replace(path)
        return path

    def get(self, tenant_id: str, report_id: str) -> EvalReport | None:
        if not _REPORT_ID.fullmatch(report_id or ""):
            return None
        path = self._dir(tenant_id) / f"{report_id}.json"
        if not path.is_file():
            return None
        r = EvalReport.model_validate_json(path.read_text(encoding="utf-8"))
        return r if r.tenant_id == tenant_id else None

    def list(self, tenant_id: str, limit: int = 50) -> list[EvalReport]:
        d = self._dir(tenant_id)
        if not d.is_dir():
            return []
        out = []
        for path in d.glob("ser-*.json"):
            try:
                r = EvalReport.model_validate_json(path.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if r.tenant_id == tenant_id:
                out.append(r)
        out.sort(key=lambda r: (r.created_at, r.report_id), reverse=True)
        return out[: max(1, min(limit, 200))]


# ---- config + gates --------------------------------------------------------------------------------------------
def load_provider_config(environ: Mapping[str, str] | None = None) -> tuple[dict[str, Any] | None, str | None]:
    """(config data, problem). Absent file = (None, "PROVIDER_CONFIG_MISSING"). Never echoes values."""
    from brain_nexus.connectors.provider_setup import provider_config_path

    path = provider_config_path(environ)
    if not path.is_file():
        return None, "PROVIDER_CONFIG_MISSING"
    try:
        return mr.load_config(path), None
    except mr.ProviderConfigError as e:
        return None, f"PROVIDER_CONFIG_INVALID: {e}"


def probe_request(tenant_id: str, brand_id: str | None, operation: Operation, complexity: Complexity,
                  purpose: str | None, max_output_units: int = SMOKE_MAX_OUTPUT_UNITS) -> ProviderRequest:
    msg = (Message(role="user", trusted=True, parts=(ContentPart(kind="text", text="probe"),)),)
    return ProviderRequest(
        idempotency_key="probe-routing-0000", correlation_id="probe", tenant_id=tenant_id, brand_id=brand_id,
        provider_id="openai", operation=operation, complexity=complexity, messages=msg,
        input_texts=("probe",) if operation in (Operation.EMBEDDING, Operation.SPEECH) else (),
        json_schema=SMOKE_SCHEMA if operation is Operation.STRUCTURED else None,
        schema_name="bn_probe" if operation is Operation.STRUCTURED else None, max_output_units=max_output_units,
        options={mr.PURPOSE_OPTION: purpose} if purpose else {})


def route_for(data: dict[str, Any] | None, request: ProviderRequest) -> tuple[str | None, str | None]:
    """(model_id, refusal) for a request under the config (budget-aware: an unknown rate refuses)."""
    if data is None:
        return None, "PROVIDER_CONFIG_MISSING"
    try:
        routed = mr.resolve_purpose(request, mr.purpose_routes_from(data), mr.routes_from(data), mr.rates_from(data))
    except mr.ProviderConfigError as e:
        return None, f"config: {e}"
    except ProviderError as e:
        return None, f"{e.kind.value}: {e.message}"
    return routed.model_id, None


def real_run_refusals(gateway: Any, principal: Any, data: dict[str, Any] | None, config_problem: str | None,
                      model_ids: list[str | None], route_refusals: list[str], max_microcredits: int | None,
                      environ: Mapping[str, str] | None = None) -> list[GateItem]:
    """Every missing pre-condition of a REAL staging-evaluation run (not only the first). Empty = all local and DB
    gates pass; the gateway still re-checks everything per request. Never builds an adapter or calls a provider."""
    from brain_nexus.config import environment as cfg_env

    env = os.environ if environ is None else environ
    out: list[GateItem] = []

    def miss(code: str, detail: str) -> None:
        out.append(GateItem(code=code, detail=detail[:300]))

    try:
        is_test = cfg_env.canonical_env(env.get("BN_ENV")) == cfg_env.TEST
    except cfg_env.ConfigError:
        is_test = True  # an unknown environment is treated as the most restrictive one
    if is_test:
        miss("TEST_ENVIRONMENT", "BN_ENV=test (or an unknown BN_ENV) refuses real provider calls")
    if not getattr(principal, "human", False):
        miss("HUMAN_OPERATOR_REQUIRED", "a real staging evaluation is requested by a named human operator")
    if config_problem:
        miss(config_problem.split(":", 1)[0], config_problem)
    else:
        from brain_nexus.connectors.adapters.openai_adapter import adapter_config_from

        prov = ((data or {}).get("providers", {}) or {}).get("openai", {}) or {}
        try:
            if not adapter_config_from(data or {}, provider_id="openai").enabled:
                miss("ADAPTER_DISABLED", "providers.openai.enabled is false in the provider config")
        except ValueError:
            miss("ADAPTER_CONFIG_INVALID", "providers.openai is invalid")
        key_env = prov.get("api_key_env") or "OPENAI_API_KEY"
        if not env.get(key_env):  # presence only; the value is never read into any output
            miss("CREDENTIAL_ABSENT", f"{key_env} absent")
    for r in route_refusals:
        miss("ROUTE_OR_PRICE_UNKNOWN", r)
    if max_microcredits is None or max_microcredits <= 0:
        miss("MAX_MICROCREDITS_MISSING", "a positive run ceiling (max_microcredits) is required")
    tenant = principal.scope.tenant_id
    try:
        cap = int(gateway.approved_cap(tenant, "openai"))
    except Exception:  # noqa: BLE001 - an unreadable cap is no cap
        cap = 0
    if cap <= 0:
        miss("NO_APPROVED_SPEND_CAP", "no APPROVED staging spend limit (the approved cap is 0)")
    elif max_microcredits is not None and max_microcredits > cap:
        miss("CEILING_EXCEEDS_APPROVED_CAP", "max_microcredits exceeds the approved spend limit")
    try:
        for m in gateway.staging_readiness(tenant, "openai", model_ids):
            if not any(g.code == m["code"] for g in out):
                miss(m["code"], m["detail"])
    except Exception as e:  # noqa: BLE001
        miss("STAGING_READINESS_UNAVAILABLE", type(e).__name__)
    if "openai" not in getattr(gateway, "_factories", {}):
        miss("ADAPTER_NOT_REGISTERED", "no OpenAI adapter factory is registered on the gateway")
    return out


# ---- two-request smoke plan ---------------------------------------------------------------------------------------
def smoke_requests(tenant: str, run_id: str) -> list[ProviderRequest]:
    """The first smoke evaluation: exactly one TEXT and one STRUCTURED request, SIMPLE route, 16 output units."""
    common = {"tenant_id": tenant, "brand_id": None, "provider_id": "openai", "complexity": Complexity.SIMPLE,
              "max_output_units": SMOKE_MAX_OUTPUT_UNITS, "timeout_s": 30.0, "run_id": run_id,
              "correlation_id": f"smoke-{run_id}"}
    return [
        ProviderRequest(idempotency_key=f"smoke-{run_id}-text", operation=Operation.TEXT, messages=(
            Message(role="user", trusted=True, parts=(ContentPart(kind="text", text="Reply with the single word: ok"),)),),
            **common),
        ProviderRequest(idempotency_key=f"smoke-{run_id}-structured", operation=Operation.STRUCTURED,
                        json_schema=SMOKE_SCHEMA, schema_name="bn_smoke", messages=(
                            Message(role="user", trusted=True,
                                    parts=(ContentPart(kind="text", text='Return {"ok": true}.'),)),), **common),
    ]


def _indicative_usd(request: ProviderRequest, prices: dict[str, Any] | None) -> Decimal | None:
    """Upper bound in USD from docs-read per-1M-token prices (input bytes bound input tokens). Informational."""
    if not prices or "input" not in prices or "output" not in prices:
        return None
    try:
        pin, pout = Decimal(str(prices["input"])), Decimal(str(prices["output"]))
    except ArithmeticError:
        return None
    text_bytes = sum(len((p.text or "").encode()) for m in request.messages for p in m.parts)
    if request.json_schema is not None:
        text_bytes += len(json.dumps(request.json_schema, sort_keys=True))
    return (Decimal(text_bytes) * pin + Decimal(request.max_output_units) * pout) / Decimal(1_000_000)


def smoke_plan(data: dict[str, Any] | None, config_problem: str | None, tenant: str,
               run_id: str | None = None) -> dict[str, Any]:
    """Plan (never sends): per request the route, rate source and worst case; totals; indicative docs-read bound."""
    run_id = run_id or uuid.uuid4().hex[:12]
    rows: list[dict[str, Any]] = []
    refusals: list[str] = [config_problem] if config_problem else []
    total: int | None = 0
    indicative: Decimal | None = Decimal(0)
    prs = {}
    if data is not None:
        try:
            prs = {p.purpose: p for p in mr.purpose_routes_from(data)}
        except mr.ProviderConfigError as e:
            refusals.append(f"config: {e}")
    for req, purpose in zip(smoke_requests(tenant, run_id), ("economical_generation", "structured_output"),
                            strict=True):
        row: dict[str, Any] = {"operation": req.operation.value, "complexity": req.complexity.value,
                               "max_output_units": req.max_output_units, "model_id": None, "rate_source": None,
                               "worst_case_microcredits": None, "refused": None}
        if data is not None:
            try:
                routes, rates = mr.routes_from(data), mr.rates_from(data)
                routed = mr.resolve(req, routes, rates)
                rate = rates[("openai", routed.model_id or "")]
                wc = mr.worst_case_microcredits(routed, rate)
                row.update(model_id=routed.model_id, rate_source=rate.source, worst_case_microcredits=wc)
                if rate.source != "OWNER_VERIFIED":
                    refusals.append(f"{req.operation.value}: rate source {rate.source} is not OWNER_VERIFIED")
                if wc is None:
                    refusals.append(f"{req.operation.value}: worst case cannot be bounded")
            except (ProviderError, mr.ProviderConfigError) as e:
                msg = f"{e.kind.value}: {e.message}" if isinstance(e, ProviderError) else f"config: {e}"
                row["refused"] = msg
                refusals.append(f"{req.operation.value}: {msg}")
        if row["worst_case_microcredits"] is None:
            total = None
        elif total is not None:
            total += row["worst_case_microcredits"]
        cand = next(iter(prs[purpose].candidates), None) if purpose in prs else None
        usd = _indicative_usd(req, cand.docs_read_usd_per_1m if cand else None)
        row["indicative"] = {"candidate_model_id": cand.model_id if cand else None,
                             "status": cand.status if cand else None,
                             "source_url": cand.source_url if cand else None,
                             "upper_bound_usd": f"{usd:.8f}" if usd is not None else None}
        indicative = None if usd is None or indicative is None else indicative + usd
        rows.append(row)
    return {
        "kind": "smoke_plan", "run_id": run_id, "requests": rows, "request_count": len(rows),
        "worst_case_total_microcredits": total, "worst_case_status": "KNOWN" if total is not None else "UNKNOWN",
        "indicative_upper_bound_usd": f"{indicative:.8f}" if indicative is not None else None,
        "indicative_status": "DOCS_READ_UNVERIFIED",
        "indicative_note": "from AI-read official docs prices of the first documentation candidate; informational, "
                           "never used by any gate; the owner verifies prices and records OWNER_VERIFIED rates",
        "proposed_initial_cap_usd": PROPOSED_INITIAL_CAP_USD, "approved_cap_microcredits": 0,
        "refusals": refusals, "local_checks_pass": not refusals and total is not None,
        "network_calls": 0,
    }


__all__ = ["DEFAULT_REPORT_DIR", "EvalAggregate", "EvalItemReport", "EvalReport", "EvalReportSummary", "GateItem",
           "PROPOSED_INITIAL_CAP_USD", "QualityCheck", "REPORT_DIR_ENV", "ReportStore", "SMOKE_SCHEMA", "aggregate",
           "classify_failure", "load_provider_config", "new_report_id", "probe_request", "real_run_refusals",
           "report_dir", "route_for", "smoke_plan", "smoke_requests", "summarize"]
