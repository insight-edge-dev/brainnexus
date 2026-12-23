"""Central Brain ↔ Intelligence Hub integration (Mission 40, sandbox, pre-T00).

Provides research context to the content planning and generation pipeline:

1. ``research_context_for_brand``: competitor landscape, active trends, recent items
2. ``evidence_for_topic``: research items relevant to a specific content topic
3. ``brief_context``: latest intelligence brief sections for a brand
4. ``competitor_mentions``: items mentioning a specific competitor

This feeds into the existing W05 opportunity scoring (``agents/central_brain/skills_research.py``)
and content planning pipeline (``agents/central_brain/pipeline.py``).

All queries run through forced RLS. No LLM calls — deterministic data retrieval only.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import ContextItem, Trust
from brain_nexus.infra.db import Database


def _item(key: str, data: Any, provenance: str, trust: Trust = Trust.SYSTEM) -> ContextItem:
    return ContextItem(key=key, data=data, provenance=provenance, trust=trust)


def research_context_for_brand(db: Database, tenant_id: str, brand_id: str,
                                *, lookback_days: int = 7) -> tuple[ContextItem, ...]:
    """Full research context for content planning: competitors, sources, trends, recent items."""
    items: list[ContextItem] = []
    since = datetime.now(timezone.utc) - timedelta(days=lookback_days)

    with db.scoped(tenant_id, brand_id) as conn:
        competitors = conn.execute(text(
            "SELECT competitor_id, name, category, status FROM competitors "
            "WHERE tenant_id=:t AND brand_id=:b AND status IN ('active', 'monitoring') "
            "ORDER BY name"),
            {"t": tenant_id, "b": brand_id}).mappings().all()
        if competitors:
            items.append(_item("competitors", [dict(c) for c in competitors],
                               "db:competitors (active/monitoring for this brand)"))

        active_trends = conn.execute(text(
            "SELECT signal_type, title, confidence, urgency, description FROM trend_signals "
            "WHERE tenant_id=:t AND brand_id=:b AND status='active' "
            "ORDER BY confidence DESC LIMIT 10"),
            {"t": tenant_id, "b": brand_id}).mappings().all()
        if active_trends:
            items.append(_item("active_trends", [dict(t) for t in active_trends],
                               "db:trend_signals (active, by confidence)"))

        recent_items = conn.execute(text(
            "SELECT item_type, count(*) as cnt, "
            "array_agg(DISTINCT COALESCE(sentiment, 'unknown')) as sentiments "
            "FROM research_items "
            "WHERE tenant_id=:t AND brand_id=:b AND created_at >= :since "
            "GROUP BY item_type ORDER BY cnt DESC"),
            {"t": tenant_id, "b": brand_id, "since": since}).mappings().all()
        if recent_items:
            items.append(_item("recent_research_summary",
                               [dict(r) for r in recent_items],
                               f"db:research_items (last {lookback_days} days, by type)"))

        source_health = conn.execute(text(
            "SELECT source_type, count(*) as total, "
            "count(*) FILTER (WHERE status='active') as active, "
            "count(*) FILTER (WHERE status='error') as errored "
            "FROM research_sources "
            "WHERE tenant_id=:t AND brand_id=:b "
            "GROUP BY source_type"),
            {"t": tenant_id, "b": brand_id}).mappings().all()
        if source_health:
            items.append(_item("source_health", [dict(s) for s in source_health],
                               "db:research_sources (health by type)"))

    return tuple(items)


def evidence_for_topic(db: Database, tenant_id: str, brand_id: str,
                        topic_keywords: list[str], *, limit: int = 10) -> tuple[ContextItem, ...]:
    """Research items relevant to a content topic (keyword match in title/content/tags)."""
    if not topic_keywords:
        return ()

    pattern = "|".join(kw.replace("'", "''") for kw in topic_keywords[:10])
    with db.scoped(tenant_id, brand_id) as conn:
        rows = conn.execute(text(
            "SELECT item_id, item_type, title, content, url, relevance_score, sentiment, tags, synthetic "
            "FROM research_items "
            "WHERE tenant_id=:t AND brand_id=:b "
            "AND processing_status NOT IN ('quarantined', 'archived') "
            "AND (title ~* :pat OR content ~* :pat OR tags::text ~* :pat) "
            "ORDER BY relevance_score DESC, created_at DESC LIMIT :lim"),
            {"t": tenant_id, "b": brand_id, "pat": pattern, "lim": limit}).mappings().all()
        if rows:
            return (_item("topic_evidence", [dict(r) for r in rows],
                          f"db:research_items (keyword match: {', '.join(topic_keywords[:3])})",
                          Trust.UNTRUSTED),)
    return ()


def brief_context(db: Database, tenant_id: str, brand_id: str) -> tuple[ContextItem, ...]:
    """Latest intelligence brief for the brand."""
    with db.scoped(tenant_id, brand_id) as conn:
        row = conn.execute(text(
            "SELECT brief_id, brief_type, title, summary, sections, generated_at "
            "FROM intelligence_briefs "
            "WHERE tenant_id=:t AND brand_id=:b AND status IN ('generated', 'reviewed') "
            "ORDER BY created_at DESC LIMIT 1"),
            {"t": tenant_id, "b": brand_id}).mappings().first()
        if row:
            return (_item("latest_brief", dict(row),
                          "db:intelligence_briefs (most recent generated/reviewed)"),)
    return ()


def competitor_mentions(db: Database, tenant_id: str, brand_id: str,
                         competitor_id: str, *, limit: int = 10) -> tuple[ContextItem, ...]:
    """Research items tagged to a specific competitor."""
    with db.scoped(tenant_id, brand_id) as conn:
        rows = conn.execute(text(
            "SELECT ri.item_id, ri.item_type, ri.title, ri.sentiment, ri.relevance_score, "
            "c.name as competitor_name "
            "FROM research_items ri JOIN competitors c ON ri.competitor_id = c.competitor_id "
            "WHERE ri.tenant_id=:t AND ri.brand_id=:b AND ri.competitor_id=:cid "
            "AND ri.processing_status NOT IN ('quarantined', 'archived') "
            "ORDER BY ri.created_at DESC LIMIT :lim"),
            {"t": tenant_id, "b": brand_id, "cid": competitor_id, "lim": limit}).mappings().all()
        if rows:
            return (_item("competitor_items", [dict(r) for r in rows],
                          f"db:research_items (competitor {competitor_id})"),)
    return ()


__all__ = [
    "brief_context",
    "competitor_mentions",
    "evidence_for_topic",
    "research_context_for_brand",
]
