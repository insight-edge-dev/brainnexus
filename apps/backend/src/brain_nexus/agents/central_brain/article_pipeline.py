"""W11 native article: context facts, step inputs, finalizer (sandbox, specification only).

Context (prepare), read in the requester's brand scope:

* ``article_request``: title, purpose, audience, keywords, requested sections, slug and schema type (caller text:
  sanitized, data only; an instruction-like section is quarantined and recorded) and the research notes the caller
  supplied (synthetic, untrusted hypotheses; an instruction-like note is quarantined and recorded, never used).
* ``article_knowledge``: the brand's approved knowledge, guideline and tone items through ``BrandMemory`` under
  forced RLS for this brand only (the same retrieval W07/W26 use). Instruction-like items are dropped and reported.
* ``article_existing``: this brand's existing content (content history) for the unique-purpose and duplicate-page
  checks.

Finalize: checks the brief -> draft -> fact-check -> search -> technical -> distribution -> record hash chain, then
writes one PENDING approval of the exact package hash (author = the requester, so the creator cannot approve it;
L4 qualified human when regulated) and records the article as pending, quarantined content history (never
knowledge). Nothing is published, submitted to a sitemap, indexed or crawled.
"""

from __future__ import annotations

import hashlib
import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ExecutionPlan,
    NormalizedObjective,
    ObjectiveRequest,
    PlanStep,
    Trust,
)
from brain_nexus.agents.central_brain.intent import sanitize
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

KNOWLEDGE_LIMIT = 60
EXISTING_LIMIT = 50
KNOWLEDGE_KINDS = ("knowledge", "guideline", "tone")
MANIFEST_SEPARATOR = "\n\n---\n"  # same separator the W26 re-check splits on (policy_pipeline)
QUARANTINE = "instruction_like_text_treated_as_data"


def _item(key: str, value: Any, source: str, trust: Trust = Trust.SYSTEM, ok: bool = True) -> ContextItem:
    return ContextItem(key=key, status=ContextStatus.AVAILABLE if ok else ContextStatus.MISSING, value=value,
                       source=source, trust=trust)


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


# ---- context ----------------------------------------------------------------------------------------
def request_item(req: ObjectiveRequest) -> ContextItem:
    a = req.article
    assert a is not None
    title, tn = sanitize(a.title)
    purpose, pn = sanitize(a.purpose)
    audience, _ = sanitize(a.audience)
    sections, qsec = [], []
    for i, s in enumerate(a.sections):
        clean, notes = sanitize(s)
        if QUARANTINE in notes or len(clean) < 3:
            qsec.append(i)
            continue
        sections.append(clean[:120])
    notes, qnotes = [], []
    for n in a.research_notes:
        clean, ns = sanitize(n.text)
        if QUARANTINE in ns or len(clean) < 3:
            qnotes.append(n.note_id)
            continue
        notes.append({"note_id": n.note_id, "text": clean[:600], "source_ref": sanitize(n.source_ref)[0][:200],
                      "synthetic": True})
    value = {"title": title, "purpose": purpose, "audience": audience or "general readers",
             "request_notes": sorted(set(tn + pn)), "resource_kind": a.resource_kind,
             "primary_keyword": sanitize(a.primary_keyword)[0], "secondary_keywords": [
                 sanitize(k)[0] for k in a.secondary_keywords], "sections": sections, "quarantined_sections": qsec,
             "knowledge_refs": list(a.knowledge_refs), "research_notes": notes, "quarantined_notes": qnotes,
             "slug": a.slug, "structured_data_type": a.structured_data_type,
             "distribution_platforms": list(a.distribution_platforms)}
    return _item("article_request", value, "request:article (caller text and research notes are synthetic data)",
                 Trust.UNTRUSTED)


def article_context(brain: CentralBrain, p: Principal, req: ObjectiveRequest, correlation_id: str | None = None) -> tuple[ContextItem, ...]:
    """``correlation_id``: a production run of an article asked for this. It looked for another article on the same subject itself, and only
    the frame of this text is used: its sample sentences are the brand's own notes, which its other pieces quote as well."""
    from brain_nexus.agents.central_brain.brand_voice import _run_of
    from brain_nexus.agents.central_brain.context import _instruction_like

    tenant, brand = p.scope.tenant_id, req.brand_id
    agent = Principal(actor_id="agent:A17", roles=frozenset({"agent"}),
                      scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None))
    rows = brain.memory.knowledge(agent, brand, KNOWLEDGE_KINDS, (), KNOWLEDGE_LIMIT)
    kept, dropped = [], []
    for r in rows:
        if _instruction_like(r["content"]):
            dropped.append(str(r["item_id"]))
            continue
        kept.append({"item_id": str(r["item_id"]), "brand_id": r["brand_id"], "kind": r["kind"],
                     "title": r["title"] or r["content"][:60], "text": r["content"], "source_ref": r["source_ref"],
                     "version": int(r["version"] or 1)})
    with brain.db.scoped(tenant, brand) as conn:
        made_by = _run_of(conn, brand, correlation_id).get("pipeline")
    existing = [] if made_by == "article" else [
        {"item_id": str(h["item_id"]), "title": h["title"] or "", "text": (h["content"] or "")[:4000]}
                for h in brain.memory.content_history(agent, brand, limit=EXISTING_LIMIT)]
    items = [request_item(req),
             _item("article_knowledge", kept or None, "db:memory_items (brand-scoped, RLS)", Trust.TRUSTED,
                   ok=bool(kept)),
             _item("article_existing", existing, "db:memory_items content_history (brand-scoped, RLS)",
                   Trust.TRUSTED)]
    if dropped:
        items.append(ContextItem(key="article_quarantine", status=ContextStatus.NOT_AUTHORIZED,
                                 value={"dropped_item_ids": dropped, "reason": "instruction-like retrieved text"},
                                 source="policy.retrieved_text_is_data", trust=Trust.SYSTEM))
    return tuple(items)


# ---- step inputs ------------------------------------------------------------------------------------
def w11_inputs(plan: ExecutionPlan, step: PlanStep, ctx: ExecutionContext, obj: NormalizedObjective,
               by_role: dict[str, Any]) -> dict[str, Any]:
    key = (step.role_id, step.capability_id)
    req = _val(ctx, "article_request", {})
    knowledge = _val(ctx, "article_knowledge", [])
    existing = _val(ctx, "article_existing", [])
    pol = _val(ctx, "brand_policy", {"version": 0, "rules": []})
    financial = obj.intent.domain.startswith("finance.")
    regulated = plan.approval.level == "L4_qualified_human"
    brief, draft, fc = by_role.get("A17") or {}, by_role.get("A15") or {}, by_role.get("A16") or {}
    search, tech, dist = by_role.get("A25") or {}, by_role.get("A24") or {}, by_role.get("A28") or {}
    if key == ("A17", "C014"):
        return {"brand_id": ctx.scope.brand_id or "", "title": req["title"], "purpose": req["purpose"],
                "resource_kind": req["resource_kind"], "audience": req["audience"],
                "primary_keyword": req["primary_keyword"], "secondary_keywords": req["secondary_keywords"],
                "sections": req["sections"], "quarantined_sections": req["quarantined_sections"],
                "knowledge_refs": req["knowledge_refs"], "knowledge": knowledge,
                "research_notes": req["research_notes"], "quarantined_notes": req["quarantined_notes"],
                "existing": existing, "financial": financial}
    if key == ("A15", "C065"):
        return {"brief": brief, "existing": existing, "financial": financial}
    if key == ("A16", "C038"):
        author = next(s.role_id for s in plan.steps if s.capability_id == "C065")
        return {"payload": draft.get("payload", ""), "payload_sha256": draft.get("payload_sha256", ""),
                "sentences": draft.get("sentences", []),
                "knowledge": [{"item_id": k["item_id"], "text": k["text"]} for k in brief.get("knowledge", [])],
                "author_role": author, "reviewer_role": step.role_id, "financial": financial,
                "regulated": regulated, "workflow_id": "W11"}
    if key == ("A25", "C066"):
        return {"draft": draft, "factcheck": fc, "primary_keyword": brief.get("primary_keyword", ""),
                "secondary_keywords": brief.get("secondary_keywords", []), "requested_slug": req.get("slug"),
                "structured_data_type": req.get("structured_data_type", "Article")}
    if key == ("A24", "C067"):
        return {"search": search, "section_count": len(draft.get("sections", []))}
    if key == ("A28", "C036"):
        chans = (_val(ctx, "channel", {}) or {}).get("channels", [])
        return {"title": draft.get("title", ""), "asset_sha256": draft.get("payload_sha256", ""),
                "meta_description": search.get("meta_description", ""), "technical": tech,
                "channels": chans, "requested_platforms": req.get("distribution_platforms", []),
                "financial": financial}
    if key == ("A41", "O41"):
        sources = tuple(dict.fromkeys(k["source_ref"] for k in brief.get("knowledge", [])))
        return {"article_text": draft.get("payload", ""), "asset_sha256": draft.get("payload_sha256", ""),
                "factcheck": fc, "search": search, "technical": tech, "distribution": dist,
                "author_role": next(s.role_id for s in plan.steps if s.capability_id == "C065"),
                "reviewer_role": step.role_id, "regulated": regulated, "financial": financial,
                "approver_role": plan.approval.approver_role, "policy_rules": list(pol.get("rules") or []),
                "policy_version": pol.get("version"), "source_refs": list(sources)}
    raise KeyError(key)


# ---- finalize ---------------------------------------------------------------------------------------
def _fail(message: str, failure_class: str = "OUTPUT_INVALID") -> tuple[str, dict[str, Any], dict[str, Any]]:
    return "HELD", {"failure": {"failure_class": failure_class, "message": message}}, {}


def approval_author(row: dict[str, Any]) -> str:
    """The person who asked for the article authors its approval, so they can never approve it (R16-02)."""
    return str(row["actor_id"])


def chain_ok(role_out: dict[str, Any]) -> bool:
    b, d, fc, s, t, dist, rec = (role_out.get(r) or {} for r in ("A17", "A15", "A16", "A25", "A24", "A28", "A41"))
    h = rec.get("hashes") or {}
    sha = d.get("payload_sha256")
    return bool(sha) and bool(rec.get("record_sha256")) and (
        d.get("brief_sha256") == b.get("brief_sha256") and b.get("hold_code") is None
        and fc.get("decision") == "PASS_TO_NEXT_OWNER"
        and sha == fc.get("asset_sha256") == s.get("asset_sha256") == t.get("asset_sha256")
        == dist.get("asset_sha256") == rec.get("asset_sha256") == h.get("article")
        and hashlib.sha256(str(d.get("payload", "")).encode("utf-8")).hexdigest() == sha
        and h.get("factcheck") == fc.get("report_sha256") and h.get("search") == s.get("search_sha256")
        and h.get("technical") == t.get("report_sha256") and h.get("distribution") == dist.get("plan_sha256")
        and t.get("indexing") == "NOT_ASSUMED" and rec.get("disposition") == "HOLD_FOR_HUMAN_APPROVAL"
        and rec.get("publish_authorized") is False)


def build_payload(draft: dict[str, Any], search: dict[str, Any], tech: dict[str, Any], dist: dict[str, Any],
                  record: dict[str, Any]) -> str:
    """The exact package a human approves: the verified article, then its search/technical/distribution spec."""
    schema = search.get("structured_data") or {}
    tail = [f"Verified copy sha256: {draft['payload_sha256']}",
            f"Meta title: {search['meta_title']}", f"Meta description: {search['meta_description']}",
            f"Slug: {search['slug']}. Canonical (site-relative): {tech['canonical_path']}",
            f"Structured data: {schema.get('type', 'none')} (specification only)",
            "Technical checks: " + "; ".join(f"{c['check']} {c['status']}" for c in tech["checks"]),
            "Indexing and ranking are not assumed. Website destination disabled (scope pending owner decision): "
            "no publishing, sitemap submission, indexing request or crawl.",
            "Distribution proposal: " + ("; ".join(f"{e['channel_id']} {e['format']} {e['status']}"
                                                   for e in dist["entries"]) or "no channel teaser proposed"),
            f"Approval: {record['approval_level']} by {record['approver_role']}; brand knowledge is not independent "
            "evidence; nothing is verified, produced or published."]
    return draft["payload"] + MANIFEST_SEPARATOR + "\n".join(tail)


def finalize_w11(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 role_out: dict[str, Any]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    eid, tenant, brand = str(row["execution_id"]), row["tenant_id"], row["brand_id"]
    if not chain_ok(role_out):
        return _fail("final validation failed: article hash chain or disposition mismatch")
    b, d, fc, s, t, dist, rec = (role_out[r] for r in ("A17", "A15", "A16", "A25", "A24", "A28", "A41"))
    payload = build_payload(d, s, t, dist, rec)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{psha}")
    level = "L4_qualified_human" if (rec["approval_level"] == "L4_qualified_human"
                                     or plan.approval.level == "L4_qualified_human") else "sandbox_review"
    approver = "release_human" if level == "L4_qualified_human" else plan.approval.approver_role
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, :au, :r, :l, 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"],
             "s": f"brain:{eid}:Article {d['title']}"[:500], "h": psha, "au": approval_author(row),
             "r": "regulated" if level == "L4_qualified_human" else "standard", "l": level})
    agent = Principal(actor_id="agent:central-brain", roles=frozenset({"agent"}),
                      scope=Scope(tenant_id=tenant, brand_id=brand, property_id=row["property_id"]))
    mem_id = brain.memory.record_content(agent, brand, title=d["title"], content=d["payload"],
                                         source_ref=f"brain:{eid}:{psha[:16]}", tags=("article",))
    result = {"kind": "article", "title": d["title"], "payload": payload, "payload_sha256": psha,
              "article_sha256": d["payload_sha256"], "article_id": d["article_id"], "brief_id": b["brief_id"],
              "purpose": b["purpose"], "opening": d["intro"], "closing": d.get("closing") or "", "uniqueness": dict(b["uniqueness"]),
              "outline": [{"section_id": x["section_id"], "heading": x["heading"],
                           "support_ids": list(x["support_ids"])} for x in b["outline"]],
              "sections": [{"section_id": x["section_id"], "heading": x["heading"],
                            "sentences": [{"text": y["text"], "support": list(y["support"])} for y in x["sentences"]]}
                           for x in d["sections"]],
              "evidence_ids": list(d["evidence_ids"]), "evidence_gaps": list(b["evidence_gaps"]),
              "research_context": list(b["research_context"]), "quarantined_notes": list(b["quarantined_notes"]),
              "rejected_refs": list(b["rejected_refs"]), "claims": list(fc["claims"]),
              "review_summary": fc["summary"], "independent_evidence": fc["independent_evidence"],
              "meta": {"title": s["meta_title"], "description": s["meta_description"], "slug": s["slug"],
                       "keyword": dict(s["keyword"]), "structured_data": s["structured_data"]},
              "technical": {"canonical_path": t["canonical_path"], "checks": list(t["checks"]),
                            "indexing": t["indexing"], "ranking": t["ranking"], "disposition": t["disposition"]},
              "distribution": {"website": dict(dist["website"]), "entries": list(dist["entries"]),
                               "rejected": list(dist["rejected"])},
              "record_id": rec["record_id"], "findings": list(rec["findings"]) + list(s["findings"]),
              "approval_level": level, "approver_role": approver, "memory_item_id": str(mem_id),
              "target_platform": "article", "published": False, "synthetic": True}
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "article_sha256": d["payload_sha256"]}


__all__ = ["article_context", "request_item", "w11_inputs", "finalize_w11", "approval_author", "chain_ok",
           "build_payload"]
