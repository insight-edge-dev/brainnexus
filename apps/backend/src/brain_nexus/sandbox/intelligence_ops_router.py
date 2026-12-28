"""Mission 43 (operator OP-05, OP-06, OP-15; beyond RC4; sandbox, pre-T00): intelligence operations API.

Added to the Mission 41 source / knowledge endpoints (``category_router``), same principals and error body:

| Path | What | Who |
|---|---|---|
| ``.../knowledge-sources/{id}/documents`` | import one authorized file (base64) / list what was imported | as the source's other writes |
| ``.../knowledge-sources/{id}/runs/{run_id}/retry`` | collect a failed run's window again (bounded attempts) | same |
| ``.../knowledge-quarantine`` | instruction-like items and the human decision | client admin / platform admin |
| ``.../knowledge-source-health`` | freshness and explainable reliability per source | members / platform admin |
| ``/sandbox/v1/category-knowledge/insights`` | trends, competitors, opportunities of what the caller may read | brand, client or platform |
"""

from __future__ import annotations

import base64
import binascii
from typing import Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.audit import AuditUnavailable
from brain_nexus.core.clients import ClientError
from brain_nexus.core.taxonomy import db_message
from brain_nexus.sandbox.category_router import STANDARD_ERRORS, UUID_RE, KnowledgeRunOut
from brain_nexus.sandbox.knowledge_collectors import MAX_IMPORT_BYTES
from brain_nexus.sandbox.service import SandboxError

CLIENT, PLATFORM = "/sandbox/v1/clients/{tenant_id}", "/sandbox/v1/platform"


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class KnowledgeDocumentIn(_In):
    filename: str = Field(min_length=3, max_length=200)
    content_base64: str = Field(min_length=4, max_length=MAX_IMPORT_BYTES * 4 // 3 + 8)


class KnowledgeDocumentRow(_Out):
    document_id: str
    run_id: str
    filename: str
    media_type: str
    byte_size: int
    sha256: str
    extractor: str
    char_count: int
    part_count: int
    truncated: bool
    uploaded_by: str
    created_at: str | None = None


class KnowledgeDocumentList(_Out):
    source_id: str
    documents: list[KnowledgeDocumentRow]


class QuarantineItem(_Out):
    item_id: str
    node_id: str | None = None
    node_path: str | None = None
    title: str
    content: str
    source_label: str
    external_ref: str | None = None
    collected_at: str | None = None
    quarantine_reason: str | None = None
    created_by: str
    synthetic: bool


class QuarantineList(_Out):
    level: str
    tenant_id: str
    items: list[QuarantineItem]
    rule: str
    label: str


class QuarantineDecisionIn(_In):
    decision: Literal["confirm", "release"]
    cleaned_content: str | None = Field(default=None, min_length=1, max_length=20000)
    reason: str | None = Field(default=None, max_length=500)


class QuarantineDecisionOut(_Out):
    item_id: str
    decision: str
    released_item_id: str | None = None
    next: str | None = None


class SourceReliability(_Out):
    score: float | None = None
    components: dict[str, float | None]
    weights: dict[str, float]
    missing: list[str]
    basis: str


class SourceHealthRow(_Out):
    source_id: str
    name: str
    source_type: str
    collector: str
    status: str
    competitor_label: str | None = None
    freshness: str
    last_collected_at: str | None = None
    newest_item_at: str | None = None
    reliability: SourceReliability
    consecutive_failures: int
    next_retry_at: str | None = None
    last_error_code: str | None = None


class SourceHealthList(_Out):
    level: str
    tenant_id: str
    generated_at: str
    sources: list[SourceHealthRow]
    label: str


class KnowledgeInsights(_Out):
    tenant_id: str
    brand_id: str | None = None
    node_id: str | None = None
    node_path: str | None = None
    generated_at: str
    window_days: int
    items_considered: int
    trends: dict[str, Any]
    opportunities: dict[str, Any]
    competitors: list[dict[str, Any]]
    competitor_basis: str
    method: str
    synthetic: bool
    label: str


def guarded(fn: Any, *a: Any, **kw: Any) -> Any:
    """Store refusals as the sandbox error body (never a 500 with SQL)."""
    try:
        return fn(*a, **kw)
    except ClientError as e:
        raise SandboxError(e.status, e.code, e.message, details=e.details) from None
    except AuditUnavailable:
        raise SandboxError(503, "AUDIT_UNAVAILABLE", "the audit chain is unavailable; nothing was changed",
                           retryable=True) from None
    except DBAPIError as e:
        state = getattr(getattr(e, "orig", None), "sqlstate", None)
        if state == "42501":
            raise SandboxError(403, "RLS_DENIED", "the database row-level security policy refused this change") from None
        if state in ("23505", "23514", "23503", "23P01", "P0001"):
            raise SandboxError(409, "CONSTRAINT_VIOLATION", db_message(e)) from None
        raise


def idem(v: str | None) -> str | None:
    return (v or "").strip()[:200] or None


def build_intelligence_ops_router(svc: Any) -> APIRouter:
    from brain_nexus.memory import category_insights as ci
    from brain_nexus.sandbox.knowledge_acquisition import KnowledgeAcquisition

    r = APIRouter(tags=["category-intelligence"], responses=STANDARD_ERRORS)

    def acq() -> KnowledgeAcquisition:
        return KnowledgeAcquisition(svc.db, svc.settings, egress=getattr(svc, "knowledge_egress", None))

    def do_import(p: Any, level: str, tenant: str | None, source_id: str, body: KnowledgeDocumentIn,
                  key: str | None) -> dict[str, Any]:
        try:
            data = base64.b64decode(body.content_base64, validate=True)
        except (binascii.Error, ValueError):
            raise SandboxError(422, "VALIDATION_FAILED", "content_base64 is not valid base64") from None
        return guarded(acq().import_document, p, level, tenant, source_id, body.filename, data, idem(key))

    # ---- client ----
    @r.post(CLIENT + "/knowledge-sources/{source_id}/documents", response_model=KnowledgeRunOut, status_code=201)
    def client_document_import(tenant_id: str, source_id: str, body: KnowledgeDocumentIn,
                               idempotency_key: str | None = Header(default=None),
                               authorization: str | None = Header(default=None)):
        return do_import(svc.principal(authorization), "client", tenant_id, source_id, body, idempotency_key)

    @r.get(CLIENT + "/knowledge-sources/{source_id}/documents", response_model=KnowledgeDocumentList)
    def client_document_list(tenant_id: str, source_id: str, authorization: str | None = Header(default=None)):
        return guarded(acq().documents, svc.principal(authorization, client_ok=True), "client", tenant_id, source_id)

    @r.post(CLIENT + "/knowledge-sources/{source_id}/runs/{run_id}/retry", response_model=KnowledgeRunOut)
    def client_run_retry(tenant_id: str, source_id: str, run_id: str,
                         idempotency_key: str | None = Header(default=None),
                         authorization: str | None = Header(default=None)):
        return guarded(acq().retry_run, svc.principal(authorization), "client", tenant_id, source_id, run_id,
                       idem(idempotency_key))

    @r.get(CLIENT + "/knowledge-quarantine", response_model=QuarantineList)
    def client_quarantine(tenant_id: str, authorization: str | None = Header(default=None)):
        return guarded(ci.quarantine, svc.db, svc.principal(authorization), "client", tenant_id)

    @r.post(CLIENT + "/knowledge-quarantine/{item_id}/decision", response_model=QuarantineDecisionOut)
    def client_quarantine_decision(tenant_id: str, item_id: str, body: QuarantineDecisionIn,
                                   authorization: str | None = Header(default=None)):
        return guarded(ci.decide_quarantine, svc.db, svc.settings, svc.principal(authorization), "client", tenant_id,
                       item_id, body.decision, cleaned_content=body.cleaned_content, reason=body.reason)

    @r.get(CLIENT + "/knowledge-source-health", response_model=SourceHealthList)
    def client_source_health(tenant_id: str, authorization: str | None = Header(default=None)):
        return guarded(ci.source_report, svc.db, svc.principal(authorization, client_ok=True), "client", tenant_id)

    # ---- platform (shared knowledge) ----
    @r.post(PLATFORM + "/knowledge/sources/{source_id}/documents", response_model=KnowledgeRunOut, status_code=201)
    def platform_document_import(source_id: str, body: KnowledgeDocumentIn,
                                 idempotency_key: str | None = Header(default=None),
                                 authorization: str | None = Header(default=None)):
        return do_import(svc.principal(authorization), "shared", None, source_id, body, idempotency_key)

    @r.get(PLATFORM + "/knowledge/sources/{source_id}/documents", response_model=KnowledgeDocumentList)
    def platform_document_list(source_id: str, authorization: str | None = Header(default=None)):
        return guarded(acq().documents, svc.principal(authorization), "shared", None, source_id)

    @r.post(PLATFORM + "/knowledge/sources/{source_id}/runs/{run_id}/retry", response_model=KnowledgeRunOut)
    def platform_run_retry(source_id: str, run_id: str, idempotency_key: str | None = Header(default=None),
                           authorization: str | None = Header(default=None)):
        return guarded(acq().retry_run, svc.principal(authorization), "shared", None, source_id, run_id,
                       idem(idempotency_key))

    @r.get(PLATFORM + "/knowledge/quarantine", response_model=QuarantineList)
    def platform_quarantine(authorization: str | None = Header(default=None)):
        return guarded(ci.quarantine, svc.db, svc.principal(authorization), "shared")

    @r.post(PLATFORM + "/knowledge/quarantine/{item_id}/decision", response_model=QuarantineDecisionOut)
    def platform_quarantine_decision(item_id: str, body: QuarantineDecisionIn,
                                     authorization: str | None = Header(default=None)):
        return guarded(ci.decide_quarantine, svc.db, svc.settings, svc.principal(authorization), "shared", None, item_id,
                       body.decision, cleaned_content=body.cleaned_content, reason=body.reason)

    @r.get(PLATFORM + "/knowledge/source-health", response_model=SourceHealthList)
    def platform_source_health(authorization: str | None = Header(default=None)):
        return guarded(ci.source_report, svc.db, svc.principal(authorization), "shared")

    # ---- insights ----
    @r.get("/sandbox/v1/category-knowledge/insights", response_model=KnowledgeInsights)
    def insights(tenant_id: str | None = Query(default=None, max_length=63),
                 brand_id: str | None = Query(default=None, max_length=128),
                 node_id: str | None = Query(default=None, pattern=UUID_RE),
                 window_days: int = Query(default=30, ge=1, le=180), authorization: str | None = Header(default=None)):
        p = svc.principal(authorization, client_ok=True)
        return guarded(ci.insights, svc.db, p, tenant_id=tenant_id or p.scope.tenant_id,
                       brand_id=brand_id or p.scope.brand_id, node_id=node_id, window_days=window_days)

    return r


__all__ = ["build_intelligence_ops_router", "guarded", "idem"]
