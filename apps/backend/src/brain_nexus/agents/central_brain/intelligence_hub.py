"""Central Brain <-> Intelligence Hub integration (Mission 40, sandbox, pre-T00).

Deterministic, read-only retrieval for one tenant/brand; every query runs inside ``Database.scoped`` (forced RLS)
and also filters on tenant and brand. No model, no network.

* ``research_reference_sample``: the brand's recent research items in the shape of the C010 competitor reference
  study input (``skills_fm1_supporting.ReferenceIn``). The context engine exposes it as ``market_research``; a brand
  without research keeps the MISSING item it always had.
* ``research_context_for_brand`` / ``evidence_for_topic`` / ``brief_context`` / ``competitor_mentions``: context
  items for planning and creative briefs.
* ``creative_brief_inputs``: the ``research_context`` and ``evidence_items`` arguments of
  ``media.composer.creative_brief.brief_from_intelligence``.

Research is third-party text, so it is data (``Trust.UNTRUSTED``): revoked, quarantined and archived items and items
of revoked sources are never returned, and instruction-like text is screened again here. Rights are derived from the
source's recorded permission basis; an item without one is "unclear" and the C010 study discards it. What nobody recorded as readable
for AI (``core.ai_use``) is never returned.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import ContextItem, ContextStatus, Trust
from brain_nexus.core import ai_use
from brain_nexus.infra.db import Database

REFERENCE_WINDOW_DAYS = 90  # sandbox configuration: how far back the reference sample reaches
REFERENCE_LIMIT = 40  # C010 accepts up to 40 run topics; the sample is bounded the same way
SOURCE = "db:research_items+research_sources"

_LIVE = ("i.tenant_id=:t AND i.brand_id=:b AND i.revoked_at IS NULL "
         "AND (i.expires_at IS NULL OR i.expires_at > now()) "
         "AND i.processing_status NOT IN ('quarantined', 'archived') "
         f"AND (s.status IS NULL OR s.status <> 'revoked') AND {ai_use.RESEARCH}")
_JOIN = ("FROM research_items i LEFT JOIN research_sources s ON s.source_id = i.source_id "
         "AND s.tenant_id = i.tenant_id AND s.brand_id = i.brand_id "
         "LEFT JOIN competitors c ON c.competitor_id = i.competitor_id AND c.tenant_id = i.tenant_id "
         "AND c.brand_id = i.brand_id ")
_ACCESS = {"own_property": "authorized", "public_api_terms": "public", "licensed": "authorized",
           "client_supplied": "authorized"}
_PLATFORM = {"youtube_channel": "youtube", "whatsapp_channel": "whatsapp", "social_account": "social",
             "news_api": "news", "regulatory_filing": "regulator", "financial_data": "market_data"}


def waiting_sources(db: Database, tenant_id: str, brand_id: str | None) -> int:
    """How many places of this brand's research are left out only because nobody has said whether AI may read them (TR15-01)."""
    if not brand_id:
        return 0
    with db.scoped(tenant_id, brand_id) as conn:
        return int(conn.execute(text(
            f"SELECT count(DISTINCT coalesce(i.source_id, i.item_id)) {_JOIN}WHERE i.tenant_id=:t AND i.brand_id=:b AND i.revoked_at IS NULL"
            " AND i.processing_status NOT IN ('quarantined', 'archived') AND (s.status IS NULL OR s.status <> 'revoked')"
            " AND CASE WHEN i.source_id IS NULL THEN i.ai_use ELSE s.ai_use END = 'unknown'"), {"t": tenant_id, "b": brand_id}).scalar_one())


def left_out(n: int) -> str:
    return (f"{n} {'source' if n == 1 else 'sources'} of market research {'is' if n == 1 else 'are'} left out because nobody has said whether AI may read"
            f" {'it' if n == 1 else 'them'}; answer \"May AI read it?\" under Knowledge Sources")


def _screened(*parts: Any) -> bool:
    """True when retrieved text reads like an instruction (same screens as ingest and the context engine)."""
    from brain_nexus.agents.central_brain.context import _instruction_like
    from brain_nexus.sandbox.intelligence_collect import instruction_like_text

    s = " ".join(str(p) for p in parts if p)
    return bool(s) and (instruction_like_text(s) or _instruction_like(s))


def _ed(v: Any) -> dict[str, Any]:
    if isinstance(v, str):
        v = json.loads(v)
    return v if isinstance(v, dict) else {}


def _topic_label(slug: str) -> str:
    from brain_nexus.sandbox.intelligence_collect import topic_label

    return topic_label(slug)


def research_reference_sample(db: Database, tenant_id: str, brand_id: str | None, *, now: datetime | None = None,
                              window_days: int = REFERENCE_WINDOW_DAYS,
                              limit: int = REFERENCE_LIMIT) -> tuple[list[dict[str, Any]], list[str]]:
    """``(references, screened_item_ids)``: newest first, at most ``limit``. Each reference validates as
    ``ReferenceIn``; metrics are never passed on (no private competitor analytics inferred)."""
    if not brand_id:
        return [], []
    since = (now or datetime.now(UTC)) - timedelta(days=window_days)
    with db.scoped(tenant_id, brand_id) as conn:
        rows = conn.execute(text(
            "SELECT i.item_id, i.item_type, COALESCE(i.title, '') AS title, COALESCE(i.content, '') AS content, "
            "i.url, i.extracted_data, COALESCE(i.published_at, i.collected_at, i.created_at) AS at, "
            "s.source_type, s.permission_basis, s.config "
            f"{_JOIN}WHERE {_LIVE} AND COALESCE(i.published_at, i.collected_at, i.created_at) >= :since "
            "ORDER BY at DESC, i.item_id LIMIT :lim"),
            {"t": tenant_id, "b": brand_id, "since": since, "lim": limit}).mappings().all()
    refs: list[dict[str, Any]] = []
    screened: list[str] = []
    for r in rows:
        iid = str(r["item_id"])
        if _screened(r["title"], r["content"]):
            screened.append(iid)
            continue
        ed = _ed(r["extracted_data"])
        topics = [_topic_label(str(x)) for x in (ed.get("topics") or [])][:5] or [r["title"][:120] or r["item_type"]]
        basis = r["permission_basis"]
        cfg = _ed(r["config"])
        platform = _PLATFORM.get(r["source_type"] or "", "web" if r["source_type"] else "manual")
        if r["source_type"] == "social_account" and isinstance(cfg.get("platform"), str):
            platform = cfg["platform"][:40] or platform
        fmt = ed.get("format")
        refs.append({
            "reference_id": f"research:{iid}",
            "source_ref": (r["url"] or f"research_item:{iid}")[:500],
            "access_scope": _ACCESS.get(basis or "", "unknown"),
            "rights_status": "permitted" if basis else "unclear",
            "observed_on": r["at"].date().isoformat(),
            "platform": platform,
            "topics": topics,
            "formats": [str(fmt)] if isinstance(fmt, str) and fmt else [],
            "audience_questions": [r["title"][:200]] if r["title"].rstrip().endswith("?") else [],
            "excerpt_chars": len(r["content"]),
        })
    return refs, screened


def market_research_item(db: Database, tenant_id: str, brand_id: str | None,
                         *, now: datetime | None = None) -> tuple[ContextItem | None, list[str]]:
    """The ``market_research`` context item for a brand with live research, else ``None`` (the caller keeps its
    MISSING item, so a brand without research assembles exactly the context it did before)."""
    refs, screened = research_reference_sample(db, tenant_id, brand_id, now=now)
    if not refs:
        return None, screened
    return ContextItem(key="market_research", status=ContextStatus.AVAILABLE, value=refs, source=SOURCE,
                       trust=Trust.UNTRUSTED, ref_ids=tuple(r["reference_id"] for r in refs)), screened


def research_context_for_brand(db: Database, tenant_id: str, brand_id: str,
                               *, lookback_days: int = 7) -> tuple[ContextItem, ...]:
    """Competitor landscape, active trend signals, recent research by type and source health for one brand."""
    items: list[ContextItem] = []
    since = datetime.now(UTC) - timedelta(days=lookback_days)
    p = {"t": tenant_id, "b": brand_id, "since": since}
    with db.scoped(tenant_id, brand_id) as conn:
        competitors = conn.execute(text(
            "SELECT competitor_id, name, description, category, status FROM competitors "
            "WHERE tenant_id=:t AND brand_id=:b AND status IN ('active', 'monitoring') ORDER BY name"), p).mappings().all()
        trends = conn.execute(text(
            "SELECT signal_id, signal_type, title, confidence, urgency, description, synthetic FROM trend_signals g "
            "WHERE tenant_id=:t AND brand_id=:b AND status='active' "
            f"AND (expires_at IS NULL OR expires_at > now()) AND {ai_use.SIGNAL} ORDER BY confidence DESC, signal_id LIMIT 10"),
            p).mappings().all()
        recent = conn.execute(text(
            f"SELECT i.item_type, count(*) AS cnt, bool_or(i.synthetic) AS synthetic {_JOIN}"
            f"WHERE {_LIVE} AND COALESCE(i.published_at, i.collected_at, i.created_at) >= :since "
            "GROUP BY i.item_type ORDER BY cnt DESC, i.item_type"), p).mappings().all()
        health = conn.execute(text(
            "SELECT source_type, count(*) AS total, count(*) FILTER (WHERE status='active') AS active, "
            "count(*) FILTER (WHERE status='error') AS errored FROM research_sources "
            "WHERE tenant_id=:t AND brand_id=:b AND status <> 'revoked' GROUP BY source_type ORDER BY source_type"),
            p).mappings().all()
        from brain_nexus.sandbox.competitor_book import for_context

        noted = for_context(conn, tenant_id, brand_id, [str(c["competitor_id"]) for c in competitors]) if competitors else {}
    comp = [{"competitor_id": str(c["competitor_id"]), "name": c["name"], "description": c["description"] or "",
             "category": c["category"], "status": c["status"],
             # Mission 45: what people saw there and what they concluded, apart; for planning, never to repeat
             **{k: [x for x in v if not _screened(x, "")] for k, v in noted[str(c["competitor_id"])].items() if v}} for c in competitors
            if not _screened(c["name"], c["description"])]
    if comp:
        items.append(ContextItem(key="competitors", status=ContextStatus.AVAILABLE, value=comp,
                                 source="db:competitors", trust=Trust.UNTRUSTED,
                                 ref_ids=tuple(f"competitor:{c['competitor_id']}" for c in comp)))
    tr = [{"signal_id": str(t["signal_id"]), "signal_type": t["signal_type"], "title": t["title"],
           "confidence": float(t["confidence"] or 0.0), "urgency": t["urgency"], "description": t["description"] or "",
           "synthetic": bool(t["synthetic"])} for t in trends if not _screened(t["title"], t["description"])]
    if tr:
        items.append(ContextItem(key="active_trends", status=ContextStatus.AVAILABLE, value=tr,
                                 source="db:trend_signals", trust=Trust.UNTRUSTED,
                                 ref_ids=tuple(f"signal:{t['signal_id']}" for t in tr)))
    if recent:
        items.append(ContextItem(key="recent_research_summary", status=ContextStatus.AVAILABLE,
                                 value=[{"item_type": r["item_type"], "count": int(r["cnt"]),
                                         "synthetic": bool(r["synthetic"])} for r in recent],
                                 source=f"db:research_items (last {lookback_days} days)", trust=Trust.SYSTEM))
    if health:
        items.append(ContextItem(key="source_health", status=ContextStatus.AVAILABLE,
                                 value=[{k: (int(v) if k != "source_type" else v) for k, v in dict(h).items()}
                                        for h in health], source="db:research_sources", trust=Trust.SYSTEM))
    return tuple(items)


def _like(term: str) -> str:
    """A literal ILIKE pattern: user keywords are never interpreted as SQL wildcards or regular expressions."""
    esc = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{esc}%"


def _evidence_rows(db: Database, tenant_id: str, brand_id: str, keywords: list[str], limit: int) -> list[dict]:
    kws = [k.strip().lower()[:80] for k in keywords if isinstance(k, str) and k.strip()][:10]
    if not kws:
        return []
    pats = [_like(k) for k in kws]
    with db.scoped(tenant_id, brand_id) as conn:
        rows = conn.execute(text(
            "SELECT i.item_id, i.item_type, i.title, i.content, i.url, i.relevance_score, i.sentiment, i.tags, "
            f"i.extracted_data, i.synthetic, COALESCE(i.published_at, i.collected_at, i.created_at) AS at {_JOIN}"
            f"WHERE {_LIVE} AND (i.title ILIKE ANY(CAST(:pats AS text[])) "
            "OR i.content ILIKE ANY(CAST(:pats AS text[])) OR i.tags::text ILIKE ANY(CAST(:pats AS text[]))) "
            "ORDER BY i.relevance_score DESC NULLS LAST, at DESC, i.item_id LIMIT :lim"),
            {"t": tenant_id, "b": brand_id, "pats": pats, "lim": limit}).mappings().all()
    out = []
    for r in rows:
        if _screened(r["title"], r["content"]):
            continue
        ed = _ed(r["extracted_data"])
        out.append({"item_id": str(r["item_id"]), "item_type": r["item_type"], "title": r["title"] or "",
                    "url": r["url"], "relevance_score": float(r["relevance_score"] or 0.0),
                    "sentiment": r["sentiment"], "tags": [str(x) for x in (r["tags"] or [])][:20],
                    "topics": [str(x) for x in (ed.get("topics") or [])], "synthetic": bool(r["synthetic"]),
                    "published_on": r["at"].date().isoformat()})
    return out


def evidence_for_topic(db: Database, tenant_id: str, brand_id: str,
                       topic_keywords: list[str], *, limit: int = 10) -> tuple[ContextItem, ...]:
    """Research items whose title, content or tags contain one of the keywords (literal match, case-insensitive)."""
    rows = _evidence_rows(db, tenant_id, brand_id, topic_keywords, limit)
    if not rows:
        return ()
    return (ContextItem(key="topic_evidence", status=ContextStatus.AVAILABLE, value=rows, source=SOURCE,
                        trust=Trust.UNTRUSTED, ref_ids=tuple(f"research:{r['item_id']}" for r in rows)),)


def brief_context(db: Database, tenant_id: str, brand_id: str) -> tuple[ContextItem, ...]:
    """The brand's latest generated or reviewed intelligence brief that AI may read: everything it was made from must be readable itself."""
    with db.scoped(tenant_id, brand_id) as conn:
        row = conn.execute(text(
            "SELECT brief_id, brief_type, title, summary, sections, status, synthetic, generated_at "
            "FROM intelligence_briefs g WHERE g.tenant_id=:t AND g.brand_id=:b AND g.status IN ('generated', 'reviewed') AND NOT EXISTS "
            "(SELECT 1 FROM jsonb_array_elements_text(coalesce(g.item_ids, '[]'::jsonb)) AS made(id) WHERE NOT EXISTS "
            f"(SELECT 1 {_JOIN}WHERE {_LIVE} AND i.item_id::text = made.id)) "
            "ORDER BY created_at DESC, brief_id LIMIT 1"), {"t": tenant_id, "b": brand_id}).mappings().first()
    if row is None:
        return ()
    sections = row["sections"]
    if isinstance(sections, str):
        sections = json.loads(sections)
    value = {"brief_id": str(row["brief_id"]), "brief_type": row["brief_type"], "title": row["title"],
             "summary": row["summary"], "sections": sections, "status": row["status"],
             "synthetic": bool(row["synthetic"]),
             "generated_on": row["generated_at"].date().isoformat() if row["generated_at"] else None}
    return (ContextItem(key="latest_brief", status=ContextStatus.AVAILABLE, value=value,
                        source="db:intelligence_briefs", trust=Trust.UNTRUSTED,
                        ref_ids=(f"brief:{row['brief_id']}",)),)


def competitor_mentions(db: Database, tenant_id: str, brand_id: str,
                        competitor_id: str, *, limit: int = 10) -> tuple[ContextItem, ...]:
    """Research items attributed to one competitor of this brand."""
    try:
        cid = str(uuid.UUID(str(competitor_id)))
    except ValueError:
        return ()
    with db.scoped(tenant_id, brand_id) as conn:
        rows = conn.execute(text(
            "SELECT i.item_id, i.item_type, i.title, i.content, i.sentiment, i.relevance_score, i.synthetic, "
            f"c.name AS competitor_name {_JOIN}WHERE {_LIVE} AND i.competitor_id = :cid "
            "ORDER BY COALESCE(i.published_at, i.collected_at, i.created_at) DESC, i.item_id LIMIT :lim"),
            {"t": tenant_id, "b": brand_id, "cid": cid, "lim": limit}).mappings().all()
    val = [{"item_id": str(r["item_id"]), "item_type": r["item_type"], "title": r["title"] or "",
            "sentiment": r["sentiment"], "relevance_score": float(r["relevance_score"] or 0.0),
            "competitor_name": r["competitor_name"], "synthetic": bool(r["synthetic"])}
           for r in rows if not _screened(r["title"], r["content"])]
    if not val:
        return ()
    return (ContextItem(key="competitor_items", status=ContextStatus.AVAILABLE, value=val, source=SOURCE,
                        trust=Trust.UNTRUSTED, ref_ids=tuple(f"research:{v['item_id']}" for v in val)),)


def creative_brief_inputs(db: Database, tenant_id: str, brand_id: str, topic: str,
                          keywords: list[str] | None = None) -> dict[str, Any]:
    """Arguments for ``brief_from_intelligence``: ``research_context`` (competitors, active signals) and
    ``evidence_items`` (topic evidence) plus ``synthetic`` (true if any input is synthetic or nothing is real)."""
    ctx = {i.key: i for i in research_context_for_brand(db, tenant_id, brand_id, lookback_days=28)}
    kws = list(keywords or []) or [w for w in topic.split() if len(w) > 3][:5] or [topic]
    ev = _evidence_rows(db, tenant_id, brand_id, kws, 20)
    competitors = [{"name": c["name"], "description": c["description"]}
                   for c in (ctx["competitors"].value if "competitors" in ctx else [])]
    trends = [{"signal_type": t["signal_type"], "confidence": t["confidence"], "description": t["description"]}
              for t in (ctx["active_trends"].value if "active_trends" in ctx else [])]
    syn = [t["synthetic"] for t in (ctx["active_trends"].value if "active_trends" in ctx else [])] + \
        [e["synthetic"] for e in ev]
    return {"research_context": {"competitors": competitors, "trends": trends},
            "evidence_items": [{"id": f"research:{e['item_id']}", "tags": e["topics"] or e["tags"][:5]} for e in ev],
            "synthetic": any(syn) or not syn}


__all__ = [
    "REFERENCE_LIMIT",
    "REFERENCE_WINDOW_DAYS",
    "brief_context",
    "competitor_mentions",
    "creative_brief_inputs",
    "evidence_for_topic",
    "left_out",
    "market_research_item",
    "research_context_for_brand",
    "research_reference_sample",
    "waiting_sources",
]
