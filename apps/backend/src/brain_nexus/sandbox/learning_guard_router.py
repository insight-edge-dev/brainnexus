"""Mission 43 (RC4 T18; OP-15; sandbox, pre-T00): shadow comparison, canary and drift endpoints of the Learning Center.

Internal principals of the brand only (a client principal is refused). Records and alerts; nothing here activates a
version, changes a prompt, a permission or a safety rule.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Query
from pydantic import Field

from brain_nexus.sandbox.category_router import STANDARD_ERRORS, UUID_RE
from brain_nexus.sandbox.intelligence_ops_router import _In, _Out, guarded

BASE = "/sandbox/v1/learning"


class LearningScopeIn(_In):
    scope_level: Literal["brand", "shared"] = "brand"
    tenant_id: str | None = Field(default=None, max_length=63)
    brand_id: str | None = Field(default=None, max_length=128)


class ShadowIn(LearningScopeIn):
    proposal_id: str = Field(pattern=UUID_RE)
    corpus: Literal["benchmark", "recorded_references"] = "benchmark"


class CanaryIn(LearningScopeIn):
    proposal_id: str = Field(pattern=UUID_RE)
    percent: int = Field(default=10, ge=1, le=50)
    min_samples: int = Field(default=20, ge=2, le=1000)
    max_regression: float = Field(default=0.02, ge=0, le=0.5)


class CanarySample(_In):
    unit: str = Field(min_length=1, max_length=200)
    quality: float = Field(ge=0, le=1)


class CanarySamplesIn(LearningScopeIn):
    samples: list[CanarySample] = Field(min_length=1, max_length=500)


class CanaryStopIn(LearningScopeIn):
    reason: str = Field(min_length=3, max_length=500)


class DriftScanIn(LearningScopeIn):
    window_days: int = Field(default=7, ge=1, le=90)


class DriftAckIn(LearningScopeIn):
    note: str | None = Field(default=None, max_length=500)


class ShadowOut(_Out):
    shadow_id: str
    proposal_id: str
    baseline_ref: str
    corpus_id: str
    case_count: int
    baseline_metrics: dict[str, Any]
    candidate_metrics: dict[str, Any]
    comparison: dict[str, Any]
    verdict: Literal["no_regression", "regression", "insufficient_data"]
    created_by: str
    created_at: str
    synthetic: bool
    counts_as_evidence: bool
    auto_promote: bool
    label: str


class ShadowList(_Out):
    shadow_runs: list[ShadowOut]


class CanaryOut(_Out):
    canary_id: str
    proposal_id: str
    baseline_ref: str
    percent: int
    min_samples: int
    max_regression: float
    status: Literal["RUNNING", "PASSED", "FAILED", "STOPPED"]
    progress: dict[str, Any]
    verdict: dict[str, Any] | None = None
    started_by: str
    started_at: str
    ended_by: str | None = None
    ended_at: str | None = None
    end_reason: str | None = None
    auto_promote: bool
    activates_anything: bool
    label: str


class CanaryList(_Out):
    canaries: list[CanaryOut]


class DriftAlertOut(_Out):
    alert_id: str
    brand_id: str | None = None
    metric_key: str
    method: str
    reference: dict[str, Any]
    current: dict[str, Any]
    statistic: float
    threshold: float
    severity: Literal["warning", "critical"]
    window_key: str
    status: Literal["OPEN", "ACKNOWLEDGED"]
    acknowledged_by: str | None = None
    acknowledged_at: str | None = None
    note: str | None = None
    created_at: str
    auto_action: bool


class DriftAlertList(_Out):
    alerts: list[DriftAlertOut]


class DriftScanOut(_Out):
    tenant_id: str
    brand_id: str
    window_days: int
    checks: list[dict[str, Any]]
    alerts: list[DriftAlertOut]
    automatic_action: bool
    label: str


def build_learning_guard_router(svc: Any) -> APIRouter:
    from brain_nexus.memory.learning_guard import LearningGuard

    r = APIRouter(prefix=BASE, tags=["learning-center"], responses=STANDARD_ERRORS)
    g = LearningGuard(svc.db, svc.settings)
    who = svc.principal

    def scope(scope_level: Literal["brand", "shared"] = Query(default="brand"),
              tenant_id: str | None = Query(default=None, max_length=63),
              brand_id: str | None = Query(default=None, max_length=128)) -> dict[str, Any]:
        return {"scope_level": scope_level, "tenant_id": tenant_id, "brand_id": brand_id}

    @r.post("/shadow-runs", status_code=201, response_model=ShadowOut)
    def learning_shadow_compare(body: ShadowIn, authorization: str | None = Header(default=None)):
        return guarded(g.shadow, who(authorization), body.model_dump())

    @r.get("/shadow-runs", response_model=ShadowList)
    def learning_shadow_list(q: dict = Depends(scope), authorization: str | None = Header(default=None)):
        return {"shadow_runs": guarded(g.shadows, who(authorization), q)}

    @r.post("/canaries", status_code=201, response_model=CanaryOut)
    def learning_canary_start(body: CanaryIn, authorization: str | None = Header(default=None)):
        return guarded(g.start_canary, who(authorization), body.model_dump())

    @r.get("/canaries", response_model=CanaryList)
    def learning_canary_list(q: dict = Depends(scope), authorization: str | None = Header(default=None)):
        return {"canaries": guarded(g.canaries, who(authorization), q)}

    @r.post("/canaries/{canary_id}/samples", response_model=CanaryOut)
    def learning_canary_samples(canary_id: str, body: CanarySamplesIn, authorization: str | None = Header(default=None)):
        return guarded(g.add_samples, who(authorization), canary_id, body.model_dump())

    @r.post("/canaries/{canary_id}/stop", response_model=CanaryOut)
    def learning_canary_stop(canary_id: str, body: CanaryStopIn, authorization: str | None = Header(default=None)):
        return guarded(g.stop_canary, who(authorization), canary_id, body.model_dump())

    @r.post("/drift/scan", response_model=DriftScanOut)
    def learning_drift_scan(body: DriftScanIn, authorization: str | None = Header(default=None)):
        return guarded(g.scan, who(authorization), body.model_dump())

    @r.get("/drift/alerts", response_model=DriftAlertList)
    def learning_drift_alerts(q: dict = Depends(scope), authorization: str | None = Header(default=None)):
        return {"alerts": guarded(g.alerts, who(authorization), q)}

    @r.post("/drift/alerts/{alert_id}/acknowledge", response_model=DriftAlertOut)
    def learning_drift_acknowledge(alert_id: str, body: DriftAckIn, authorization: str | None = Header(default=None)):
        return guarded(g.acknowledge, who(authorization), alert_id, body.model_dump())

    return r


__all__ = ["build_learning_guard_router"]
