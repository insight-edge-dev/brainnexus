"""/sandbox/v1/articles: W11 native articles, knowledge hub and searchable resources (PROTOTYPE, sandbox).

``POST /sandbox/v1/articles`` runs W11 through the Central Brain for one brand: A17 builds the master knowledge
brief (unique purpose vs existing content; the brand's approved knowledge only; caller research notes are synthetic
hypotheses, never support), A15 drafts the structured article (every sentence keeps the ID of the approved item it
restates), A16 fact-checks it (C038), A25 derives title/description from the verified copy (no stuffing, no
misleading schema, no backlinks), A24 checks URL/canonical of the specification (live-site checks NOT_RUN; indexing
never assumed), A28 proposes distribution (website disabled: scope pending) and A41 records the compliance
disposition. A named human then approves or rejects the exact package in Approvals; the requester cannot approve
it. ``GET /rules`` lists the gates and limits; ``GET /sandbox/v1/articles`` the brand's W11 runs. Writes need the
``publisher`` or ``brand_editor`` role and an ``Idempotency-Key``. Nothing is published, submitted, indexed or
crawled; no provider is called.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import ArticleParams, ArticleResearchNoteIn
from brain_nexus.agents.central_brain.skills_article import (
    DUPLICATE_PURPOSE_THRESHOLD,
    MIN_KNOWLEDGE_ITEMS,
    MIN_SECTIONS,
    MIN_WORDS,
    NOT_RUN_CHECKS,
    W11_GATES,
    WEBSITE_SCOPE,
)
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
NOTE = ("Articles are specifications grounded in the brand's approved knowledge; brand knowledge is not independent "
        "evidence, so nothing is marked verified. Research notes are synthetic hypotheses and never support a claim. "
        "The website destination is pending an owner decision: no publishing, sitemap submission, indexing request "
        "or crawl.")


def article_summary(view: dict[str, Any], decision: str | None = None) -> dict[str, Any]:
    res, fail = view.get("result") or {}, view.get("failure") or {}
    outs = {s.get("capability_id"): s.get("output") or {} for s in view.get("steps") or []}
    brief, draft, fc = outs.get("C014") or {}, outs.get("C065") or {}, outs.get("C038") or {}
    seo, tech = outs.get("C066") or {}, outs.get("C067") or {}
    dist = next((s.get("output") or {} for s in view.get("steps") or []  # Mission 41 S7: or the A28 C027 variant
                 if s.get("capability_id") == "C036" or (s.get("role_id"), s.get("capability_id")) == ("A28", "C027")),
                {})
    meta, tres, dres = res.get("meta") or {}, res.get("technical") or {}, res.get("distribution") or {}
    sections = res.get("sections") or [
        {"section_id": x["section_id"], "heading": x["heading"],
         "sentences": [{"text": y["text"], "support": list(y["support"])} for y in x.get("sentences") or []]}
        for x in draft.get("sections") or []]
    return {"execution_id": view["execution_id"], "status": view["status"],
            "spec_workflow_id": view.get("spec_workflow_id"), "approval_id": view.get("approval_id"),
            "approval_decision": decision, "failure_code": fail.get("code") or fail.get("failure_class"),
            "failure_message": fail.get("message"), "hold_code": brief.get("hold_code"),
            "title": res.get("title") or draft.get("title") or brief.get("title"),
            "purpose": res.get("purpose") or brief.get("purpose"),
            "opening": res.get("opening") or draft.get("intro"), "closing": res.get("closing") or draft.get("closing"),
            "uniqueness": dict(res.get("uniqueness") or brief.get("uniqueness") or {}), "sections": sections,
            "evidence_ids": list(res.get("evidence_ids") or draft.get("evidence_ids") or []),
            "evidence_gaps": list(res.get("evidence_gaps") or brief.get("evidence_gaps") or []),
            "research_context": list(res.get("research_context") or brief.get("research_context") or []),
            "quarantined_notes": list(res.get("quarantined_notes") or brief.get("quarantined_notes") or []),
            "rejected_refs": [dict(x) for x in (res.get("rejected_refs") or brief.get("rejected_refs") or [])],
            "factcheck_decision": fc.get("decision"), "claims": list(res.get("claims") or fc.get("claims") or []),
            "meta_title": meta.get("title") or seo.get("meta_title"),
            "meta_description": meta.get("description") or seo.get("meta_description"),
            "slug": meta.get("slug") or seo.get("slug"),
            "canonical_path": tres.get("canonical_path") or tech.get("canonical_path"),
            "structured_data": meta.get("structured_data") if res else seo.get("structured_data"),
            "technical_checks": [dict(c) for c in (tres.get("checks") or tech.get("checks") or [])],
            "indexing": "NOT_ASSUMED", "ranking": "NOT_ASSUMED",
            "distribution": list(dres.get("entries") or dist.get("entries") or []),
            "distribution_rejected": [dict(x) for x in (dres.get("rejected") or dist.get("rejected") or [])],
            "findings": [dict(f) for f in (res.get("findings") or list(seo.get("findings") or [])
                                           + list(draft.get("findings") or []))],
            "approval_level": res.get("approval_level"), "approver_role": res.get("approver_role"),
            "payload_sha256": res.get("payload_sha256"),
            "article_sha256": res.get("article_sha256") or draft.get("payload_sha256"),
            "website_publishing_enabled": False, "created_at": view.get("created_at"), "published": False,
            "synthetic": True}


def build_article_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/articles", dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client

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

    @r.get("/rules", response_model=m.ArticleRulesOut)
    def get_rules(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        svc.principal(authorization)
        return {"gates": list(W11_GATES), "min_knowledge_items": MIN_KNOWLEDGE_ITEMS, "min_sections": MIN_SECTIONS,
                "min_words": MIN_WORDS, "duplicate_purpose_threshold": DUPLICATE_PURPOSE_THRESHOLD,
                "not_run_checks": [{"check": c, "capability_id": cap, "status": "NOT_RUN", "detail": why}
                                   for c, cap, why in NOT_RUN_CHECKS],
                "website_scope": WEBSITE_SCOPE, "website_publishing_enabled": False, "note": NOTE, "synthetic": True}

    @r.get("", response_model=m.ArticleList)
    def list_articles(brand_id: str | None = None, limit: int = 50,
                      authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        rows = svc.brain.store.list(p.scope.tenant_id, b, limit=max(1, min(limit, 100)), workflow_id="W11")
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
            items.append(article_summary(v, decisions.get(v["approval_id"] or "")))
        return {"items": items, "next_cursor": None, "synthetic": True}

    @r.post("", status_code=202, response_model=m.ArticleResult)
    def create(body: m.ArticleCreate, request: Request, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        if not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "an article needs the publisher or brand_editor role")
        b = brand_of(p, body.brand_id)
        params = ArticleParams(
            title=body.title, purpose=body.purpose, resource_kind=body.resource_kind, audience=body.audience,
            primary_keyword=body.primary_keyword, secondary_keywords=tuple(body.secondary_keywords),
            sections=tuple(body.sections), knowledge_refs=tuple(body.knowledge_refs),
            research_notes=tuple(ArticleResearchNoteIn(note_id=n.note_id, text=n.text, source_ref=n.source_ref)
                                 for n in body.research_notes),
            slug=body.slug, structured_data_type=body.structured_data_type,
            distribution_platforms=tuple(body.distribution_platforms), variant=body.variant)  # Mission 41 S7
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        op = "article"
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            _, view = svc._brain_call(svc.brain.submit_article, p, b, params, key, corr(request))
            result = article_summary(view)
            svc._save_idem(p, op, key, h, 202, result)
            return JSONResponse(status_code=202, content=result)

    return r


__all__ = ["build_article_router", "article_summary"]
