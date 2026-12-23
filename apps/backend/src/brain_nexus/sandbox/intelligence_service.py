"""Client Intelligence & Research Hub service (Mission 40, sandbox, pre-T00).

Implements CRUD operations for competitors, research sources, research items,
intelligence briefs, and trend signals. All queries run through forced RLS
(tenant_id set at connection scope) and application-level brand authorization.

No external data fetching is performed. Source collection workflows are
Temporal activities (W02/W03 extended) — this service manages the data model
and aggregation layer.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from brain_nexus.core.authz import AuthError, Principal, authorize_brand
from brain_nexus.core.contracts import format_utc
from brain_nexus.infra.db import Database
from brain_nexus.sandbox.intelligence_models import (
    BriefRequest,
    CompetitorCreate,
    CompetitorUpdate,
    IntelligenceDashboard,
    ResearchItemCreate,
    SourceCreate,
    SourceUpdate,
)
from brain_nexus.sandbox.service import SandboxError

WRITE_ROLES = frozenset({"publisher", "brand_editor", "platform_admin"})


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _wire(row: Any) -> dict[str, Any]:
    """DB row -> response dict; timestamps in the wire format (RFC 3339 UTC, ms, Z), not Python isoformat."""
    return {k: format_utc(v) if isinstance(v, datetime) else v for k, v in dict(row).items()}


def _require_write(p: Principal) -> None:
    if not p.roles & WRITE_ROLES:
        raise SandboxError(403, "FORBIDDEN", "write access requires publisher, brand_editor or platform_admin role")


class IntelligenceService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def _scoped(self, p: Principal, brand_id: str) -> Connection:
        authorize_brand(p, p.scope.tenant_id, brand_id)
        return self.db.scoped(p.scope.tenant_id, brand_id)

    # ---- Competitors ----

    def list_competitors(self, p: Principal, brand_id: str, *, status: str | None = None,
                         limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        with self._scoped(p, brand_id) as conn:
            where = "tenant_id=:t AND brand_id=:b"
            params: dict[str, Any] = {"t": p.scope.tenant_id, "b": brand_id, "lim": limit, "off": offset}
            if status:
                where += " AND status=:s"
                params["s"] = status
            rows = conn.execute(text(
                f"SELECT c.*, (SELECT count(*) FROM competitor_sources cs WHERE cs.competitor_id=c.competitor_id) AS source_count "
                f"FROM competitors c WHERE {where} ORDER BY name LIMIT :lim OFFSET :off"), params).mappings().all()
            return [_wire(r) for r in rows]

    def get_competitor(self, p: Principal, brand_id: str, competitor_id: str) -> dict[str, Any]:
        with self._scoped(p, brand_id) as conn:
            row = conn.execute(text(
                "SELECT c.*, (SELECT count(*) FROM competitor_sources cs WHERE cs.competitor_id=c.competitor_id) AS source_count "
                "FROM competitors c WHERE competitor_id=:id AND tenant_id=:t AND brand_id=:b"),
                {"id": competitor_id, "t": p.scope.tenant_id, "b": brand_id}).mappings().first()
            if not row:
                raise SandboxError(404, "NOT_FOUND", "competitor not found")
            return _wire(row)

    def create_competitor(self, p: Principal, brand_id: str, body: CompetitorCreate) -> dict[str, Any]:
        _require_write(p)
        cid = str(uuid.uuid4())
        with self._scoped(p, brand_id) as conn:
            conn.execute(text(
                "INSERT INTO competitors (competitor_id, tenant_id, brand_id, name, display_name, description, "
                "category, website_url, tags, created_by) "
                "VALUES (:id, :t, :b, :n, :dn, :d, :cat, :url, CAST(:tags AS jsonb), :cb)"),
                {"id": cid, "t": p.scope.tenant_id, "b": brand_id, "n": body.name,
                 "dn": body.display_name or body.name, "d": body.description, "cat": body.category,
                 "url": body.website_url, "tags": _json(body.tags), "cb": p.actor_id})

        return self.get_competitor(p, brand_id, cid)

    def update_competitor(self, p: Principal, brand_id: str, competitor_id: str,
                          body: CompetitorUpdate) -> dict[str, Any]:
        _require_write(p)
        sets: list[str] = []
        params: dict[str, Any] = {"id": competitor_id, "t": p.scope.tenant_id, "b": brand_id, "now": _now()}
        for field in ("display_name", "description", "category", "website_url", "status"):
            val = getattr(body, field, None)
            if val is not None:
                sets.append(f"{field}=:{field}")
                params[field] = val
        if body.tags is not None:
            sets.append("tags=CAST(:tags AS jsonb)")
            params["tags"] = _json(body.tags)
        if not sets:
            return self.get_competitor(p, brand_id, competitor_id)
        sets.append("updated_at=:now")
        with self._scoped(p, brand_id) as conn:
            result = conn.execute(text(
                f"UPDATE competitors SET {', '.join(sets)} WHERE competitor_id=:id AND tenant_id=:t AND brand_id=:b"),
                params)
            if result.rowcount == 0:
                raise SandboxError(404, "NOT_FOUND", "competitor not found")

        return self.get_competitor(p, brand_id, competitor_id)

    def delete_competitor(self, p: Principal, brand_id: str, competitor_id: str) -> None:
        _require_write(p)
        with self._scoped(p, brand_id) as conn:
            result = conn.execute(text(
                "UPDATE competitors SET status='archived', updated_at=:now "
                "WHERE competitor_id=:id AND tenant_id=:t AND brand_id=:b"),
                {"id": competitor_id, "t": p.scope.tenant_id, "b": brand_id, "now": _now()})
            if result.rowcount == 0:
                raise SandboxError(404, "NOT_FOUND", "competitor not found")


    # ---- Research Sources ----

    def list_sources(self, p: Principal, brand_id: str, *, status: str | None = None,
                     limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        with self._scoped(p, brand_id) as conn:
            where = "tenant_id=:t AND brand_id=:b"
            params: dict[str, Any] = {"t": p.scope.tenant_id, "b": brand_id, "lim": limit, "off": offset}
            if status:
                where += " AND status=:s"
                params["s"] = status
            rows = conn.execute(text(
                f"SELECT * FROM research_sources WHERE {where} ORDER BY name LIMIT :lim OFFSET :off"),
                params).mappings().all()
            return [_wire(r) for r in rows]

    def create_source(self, p: Principal, brand_id: str, body: SourceCreate) -> dict[str, Any]:
        _require_write(p)
        sid = str(uuid.uuid4())
        with self._scoped(p, brand_id) as conn:
            conn.execute(text(
                "INSERT INTO research_sources (source_id, tenant_id, brand_id, source_type, name, url, config, "
                "fetch_interval_minutes, created_by) "
                "VALUES (:id, :t, :b, :st, :n, :url, CAST(:cfg AS jsonb), :fi, :cb)"),
                {"id": sid, "t": p.scope.tenant_id, "b": brand_id, "st": body.source_type,
                 "n": body.name, "url": body.url, "cfg": _json(body.config),
                 "fi": body.fetch_interval_minutes, "cb": p.actor_id})
            for cid in dict.fromkeys(body.competitor_ids):
                # Only a competitor visible under this brand's RLS scope can be linked; anything else is refused
                # (the whole create rolls back) instead of being linked or silently dropped.
                linked = conn.execute(text(
                    "INSERT INTO competitor_sources (competitor_id, source_id, tenant_id, brand_id) "
                    "SELECT competitor_id, :sid, tenant_id, brand_id FROM competitors WHERE competitor_id = :cid "
                    "ON CONFLICT DO NOTHING RETURNING competitor_id"),
                    {"cid": str(cid), "sid": sid}).first()
                if linked is None:
                    raise SandboxError(404, "NOT_FOUND", "competitor not found for this brand")

            row = conn.execute(text("SELECT * FROM research_sources WHERE source_id=:id"), {"id": sid}).mappings().first()
            return _wire(row) if row else {"source_id": sid}

    def update_source(self, p: Principal, brand_id: str, source_id: str, body: SourceUpdate) -> dict[str, Any]:
        _require_write(p)
        sets: list[str] = []
        params: dict[str, Any] = {"id": source_id, "t": p.scope.tenant_id, "b": brand_id, "now": _now()}
        for field in ("name", "url", "status", "fetch_interval_minutes"):
            val = getattr(body, field, None)
            if val is not None:
                sets.append(f"{field}=:{field}")
                params[field] = val
        if body.config is not None:
            sets.append("config=CAST(:config AS jsonb)")
            params["config"] = _json(body.config)
        if not sets:
            raise SandboxError(422, "VALIDATION_FAILED", "no fields to update")
        sets.append("updated_at=:now")
        with self._scoped(p, brand_id) as conn:
            result = conn.execute(text(
                f"UPDATE research_sources SET {', '.join(sets)} WHERE source_id=:id AND tenant_id=:t AND brand_id=:b"),
                params)
            if result.rowcount == 0:
                raise SandboxError(404, "NOT_FOUND", "source not found")

            row = conn.execute(text("SELECT * FROM research_sources WHERE source_id=:id"), {"id": source_id}).mappings().first()
            return _wire(row) if row else {}

    def revoke_source(self, p: Principal, brand_id: str, source_id: str, reason: str) -> None:
        _require_write(p)
        with self._scoped(p, brand_id) as conn:
            result = conn.execute(text(
                "UPDATE research_sources SET status='revoked', updated_at=:now "
                "WHERE source_id=:id AND tenant_id=:t AND brand_id=:b"),
                {"id": source_id, "t": p.scope.tenant_id, "b": brand_id, "now": _now()})
            if result.rowcount == 0:
                raise SandboxError(404, "NOT_FOUND", "source not found")
            conn.execute(text(
                "INSERT INTO source_revocations (tenant_id, brand_id, source_id, reason, revoked_by) "
                "VALUES (:t, :b, :sid, :r, :by)"),
                {"t": p.scope.tenant_id, "b": brand_id, "sid": source_id,
                 "r": reason, "by": p.actor_id})


    # ---- Research Items ----

    def list_items(self, p: Principal, brand_id: str, *, item_type: str | None = None,
                   competitor_id: str | None = None, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        with self._scoped(p, brand_id) as conn:
            where = "tenant_id=:t AND brand_id=:b"
            params: dict[str, Any] = {"t": p.scope.tenant_id, "b": brand_id, "lim": limit, "off": offset}
            if item_type:
                where += " AND item_type=:it"
                params["it"] = item_type
            if competitor_id:
                where += " AND competitor_id=:cid"
                params["cid"] = competitor_id
            rows = conn.execute(text(
                f"SELECT * FROM research_items WHERE {where} ORDER BY created_at DESC LIMIT :lim OFFSET :off"),
                params).mappings().all()
            return [_wire(r) for r in rows]

    def create_item(self, p: Principal, brand_id: str, body: ResearchItemCreate) -> dict[str, Any]:
        _require_write(p)
        iid = str(uuid.uuid4())
        with self._scoped(p, brand_id) as conn:
            conn.execute(text(
                "INSERT INTO research_items (item_id, tenant_id, brand_id, item_type, title, content, url, "
                "published_at, source_id, competitor_id, tags, extracted_data, synthetic) "
                "VALUES (:id, :t, :b, :it, :title, :content, :url, :pub, :sid, :cid, CAST(:tags AS jsonb), CAST(:ed AS jsonb), :syn)"),
                {"id": iid, "t": p.scope.tenant_id, "b": brand_id, "it": body.item_type,
                 "title": body.title, "content": body.content, "url": body.url,
                 "pub": body.published_at, "sid": str(body.source_id) if body.source_id else None,
                 "cid": str(body.competitor_id) if body.competitor_id else None,
                 "tags": _json(body.tags), "ed": _json(body.extracted_data), "syn": body.synthetic})

            row = conn.execute(text("SELECT * FROM research_items WHERE item_id=:id"), {"id": iid}).mappings().first()
            return _wire(row) if row else {"item_id": iid}

    # ---- Intelligence Briefs ----

    def list_briefs(self, p: Principal, brand_id: str, *, brief_type: str | None = None,
                    limit: int = 20, offset: int = 0) -> list[dict[str, Any]]:
        with self._scoped(p, brand_id) as conn:
            where = "tenant_id=:t AND brand_id=:b"
            params: dict[str, Any] = {"t": p.scope.tenant_id, "b": brand_id, "lim": limit, "off": offset}
            if brief_type:
                where += " AND brief_type=:bt"
                params["bt"] = brief_type
            rows = conn.execute(text(
                f"SELECT * FROM intelligence_briefs WHERE {where} ORDER BY created_at DESC LIMIT :lim OFFSET :off"),
                params).mappings().all()
            return [_wire(r) for r in rows]

    def generate_brief(self, p: Principal, brand_id: str, body: BriefRequest) -> dict[str, Any]:
        _require_write(p)
        bid = str(uuid.uuid4())
        now = _now()
        sections = self._build_brief_sections(p, brand_id, body.brief_type)
        summary = f"Intelligence brief: {body.title} ({body.brief_type})"
        with self._scoped(p, brand_id) as conn:
            conn.execute(text(
                "INSERT INTO intelligence_briefs (brief_id, tenant_id, brand_id, brief_type, title, summary, "
                "sections, status, generated_at, synthetic) "
                "VALUES (:id, :t, :b, :bt, :title, :sum, CAST(:sec AS jsonb), 'generated', :now, true)"),
                {"id": bid, "t": p.scope.tenant_id, "b": brand_id, "bt": body.brief_type,
                 "title": body.title, "sum": summary, "sec": _json(sections), "now": now})

            row = conn.execute(text("SELECT * FROM intelligence_briefs WHERE brief_id=:id"),
                               {"id": bid}).mappings().first()
            return _wire(row) if row else {"brief_id": bid}

    def _build_brief_sections(self, p: Principal, brand_id: str, brief_type: str) -> list[dict[str, Any]]:
        sections: list[dict[str, Any]] = []
        with self._scoped(p, brand_id) as conn:
            since = datetime.now(timezone.utc) - timedelta(days=1 if brief_type == "daily" else 7)
            items = conn.execute(text(
                "SELECT item_type, count(*) as cnt FROM research_items "
                "WHERE tenant_id=:t AND brand_id=:b AND created_at >= :since "
                "GROUP BY item_type ORDER BY cnt DESC"),
                {"t": p.scope.tenant_id, "b": brand_id, "since": since}).mappings().all()
            if items:
                sections.append({"title": "Research Activity",
                                 "content": [{"type": r["item_type"], "count": r["cnt"]} for r in items]})

            trends = conn.execute(text(
                "SELECT signal_type, title, confidence, urgency FROM trend_signals "
                "WHERE tenant_id=:t AND brand_id=:b AND status='active' "
                "ORDER BY confidence DESC LIMIT 5"),
                {"t": p.scope.tenant_id, "b": brand_id}).mappings().all()
            if trends:
                sections.append({"title": "Active Trends",
                                 "content": [dict(r) for r in trends]})

            competitors = conn.execute(text(
                "SELECT c.name, count(ri.item_id) as mentions FROM competitors c "
                "LEFT JOIN research_items ri ON ri.competitor_id=c.competitor_id AND ri.created_at >= :since "
                "WHERE c.tenant_id=:t AND c.brand_id=:b AND c.status='active' "
                "GROUP BY c.name ORDER BY mentions DESC LIMIT 5"),
                {"t": p.scope.tenant_id, "b": brand_id, "since": since}).mappings().all()
            if competitors:
                sections.append({"title": "Competitor Activity",
                                 "content": [dict(r) for r in competitors]})

        if not sections:
            sections.append({"title": "No Activity", "content": "No research items collected in this period."})
        return sections

    # ---- Trend Signals ----

    def list_trends(self, p: Principal, brand_id: str, *, signal_type: str | None = None,
                    status: str = "active", limit: int = 20) -> list[dict[str, Any]]:
        with self._scoped(p, brand_id) as conn:
            where = "tenant_id=:t AND brand_id=:b AND status=:s"
            params: dict[str, Any] = {"t": p.scope.tenant_id, "b": brand_id, "s": status, "lim": limit}
            if signal_type:
                where += " AND signal_type=:st"
                params["st"] = signal_type
            rows = conn.execute(text(
                f"SELECT * FROM trend_signals WHERE {where} ORDER BY confidence DESC, created_at DESC LIMIT :lim"),
                params).mappings().all()
            return [_wire(r) for r in rows]

    # ---- Dashboard ----

    def dashboard(self, p: Principal, brand_id: str) -> dict[str, Any]:
        with self._scoped(p, brand_id) as conn:
            t, b = p.scope.tenant_id, brand_id
            now = datetime.now(timezone.utc)

            comp_count = _scalar(conn, "SELECT count(*) FROM competitors WHERE tenant_id=:t AND brand_id=:b AND status='active'",
                                 {"t": t, "b": b})
            src_count = _scalar(conn, "SELECT count(*) FROM research_sources WHERE tenant_id=:t AND brand_id=:b", {"t": t, "b": b})
            active_src = _scalar(conn, "SELECT count(*) FROM research_sources WHERE tenant_id=:t AND brand_id=:b AND status='active'",
                                 {"t": t, "b": b})
            items_total = _scalar(conn, "SELECT count(*) FROM research_items WHERE tenant_id=:t AND brand_id=:b", {"t": t, "b": b})
            items_24h = _scalar(conn, "SELECT count(*) FROM research_items WHERE tenant_id=:t AND brand_id=:b AND created_at >= :since",
                                {"t": t, "b": b, "since": now - timedelta(hours=24)})
            items_7d = _scalar(conn, "SELECT count(*) FROM research_items WHERE tenant_id=:t AND brand_id=:b AND created_at >= :since",
                               {"t": t, "b": b, "since": now - timedelta(days=7)})
            briefs = _scalar(conn, "SELECT count(*) FROM intelligence_briefs WHERE tenant_id=:t AND brand_id=:b", {"t": t, "b": b})
            trends = _scalar(conn, "SELECT count(*) FROM trend_signals WHERE tenant_id=:t AND brand_id=:b AND status='active'",
                             {"t": t, "b": b})

            sentiment_rows = conn.execute(text(
                "SELECT sentiment, count(*) as cnt FROM research_items "
                "WHERE tenant_id=:t AND brand_id=:b AND sentiment IS NOT NULL "
                "GROUP BY sentiment"), {"t": t, "b": b}).mappings().all()
            sentiment = {r["sentiment"]: r["cnt"] for r in sentiment_rows}

            return IntelligenceDashboard(
                competitor_count=comp_count, source_count=src_count, active_sources=active_src,
                items_total=items_total, items_last_24h=items_24h, items_last_7d=items_7d,
                briefs_generated=briefs, active_trends=trends,
                sentiment_distribution=sentiment,
            ).model_dump()


def _scalar(conn: Connection, sql: str, params: dict[str, Any]) -> int:
    row = conn.execute(text(sql), params).scalar()
    return int(row) if row else 0


def _json(obj: Any) -> str:
    import json
    return json.dumps(obj, default=str)
