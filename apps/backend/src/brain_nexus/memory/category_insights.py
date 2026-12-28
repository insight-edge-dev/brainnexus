"""Mission 43 (operator OP-06, OP-15; beyond RC4; sandbox, pre-T00): what the stored category knowledge says.

* ``insights``: trends, competitor activity and opportunities over the knowledge ONE caller may read: a brand (shared
  items of its selected and authorized nodes + client items its grants allow), a client (its authorized taxonomy + its
  own items) or the platform (shared items). The formulas are ``sandbox.intelligence_analysis`` (unchanged): counts and
  fixed weights, missing data named. Quarantined, revoked, expired and near-duplicate items never count.
* ``source_report``: freshness and an explainable reliability score per source.
* ``quarantine`` / ``decide_quarantine``: the human review of instruction-like text. A release never changes the stored
  text into trusted text: it stores a cleaned copy, which must pass the same screen and still needs the ordinary
  independent review before it can support a claim.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core import ai_use
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import (ClientError, claim, is_platform_admin, operator_tenant, require_client_admin,
                                      require_platform_admin, row)
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.separation import SELF_APPROVAL, is_same_person
from brain_nexus.core.taxonomy import (LABEL, audit_both, audit_event, authorized_roots, authorized_set,
                                       brand_principal, brand_selected_nodes, children_map, lineage, node_index,
                                       path_label, subtree, tenant_reader, uuid_or_422)
from brain_nexus.infra.db import Database
from brain_nexus.memory import enrichment
from brain_nexus.memory.embeddings import SyntheticHashingEmbedder, vec_literal
from brain_nexus.sandbox import intelligence_analysis as ia

UTC = timezone.utc
MAX_ROWS = 5000
_COLS = ("i.item_id, i.node_id, i.source_id, i.title, coalesce(i.published_at, i.collected_at) AS at, i.topics,"
         " i.classification, i.synthetic, i.permission_basis, i.review_state, s.name AS source_name, s.source_type,"
         " s.competitor_label")
_LIVE = ("i.tenant_id = :t AND i.status = 'active' AND {first} AND (i.expires_at IS NULL OR"
         " i.expires_at > :now) AND (s.status IS NULL OR s.status <> 'revoked')")
_FIRST = "i.semantic_duplicate_of IS NULL"  # a near duplicate never counts; for AI it does when AI may not read the text it repeats
_FIRST_FOR_AI = (f"({_FIRST} OR EXISTS (SELECT 1 FROM {{table}} o WHERE o.item_id = i.semantic_duplicate_of AND NOT "
                 + ai_use.KNOWLEDGE.replace("i.", "o.") + "))")


def brand_scope(conn: Any, tenant_id: str, brand_id: str) -> tuple[dict[str, Any], set[str]]:
    """The taxonomy index and the shared nodes a brand may read (selected lineage + subtree, inside the authorization)."""
    index = node_index(conn)
    allowed = authorized_set(index, authorized_roots(conn, tenant_id))
    kids, nodes = children_map(index), set()
    for s in brand_selected_nodes(conn, index, tenant_id, brand_id, allowed):
        sid = str(s["node_id"])
        nodes |= set(lineage(index, sid)) | subtree(index, sid, kids)
    return index, nodes & set(allowed)


def _load(conn: Any, table: str, tenant: str, since: datetime, now: datetime, nodes: set[str] | None,
          level: str, for_ai: bool = False) -> list[tuple[ia.Row, dict[str, Any]]]:
    if nodes is not None and not nodes:
        return []
    live = _LIVE.format(first=_FIRST_FOR_AI.format(table=table) if for_ai else _FIRST)
    rows = conn.execute(text(
        f"SELECT {_COLS} FROM {table} i LEFT JOIN knowledge_sources s ON s.source_id = i.source_id AND"
        f" s.tenant_id = i.tenant_id WHERE {live} AND coalesce(i.published_at, i.collected_at) >= :since"
        + (" AND i.node_id = ANY(CAST(:nodes AS uuid[]))" if nodes is not None else "") + (f" AND {ai_use.KNOWLEDGE}" if for_ai else "")
        + " ORDER BY at DESC, i.item_id LIMIT :l"),
        {"t": tenant, "now": now, "since": since, "nodes": sorted(nodes or ()), "l": MAX_ROWS}).mappings()
    out = []
    for r in rows:
        label = r["competitor_label"]
        cl = r["classification"] or {}
        out.append((ia.Row(item_id=f"kn:{level}:{r['item_id']}",
                           source_id=str(r["source_id"]) if r["source_id"] else None, source_name=r["source_name"],
                           competitor_id=label.strip().lower() if label else None, competitor_name=label,
                           item_type=r["source_type"] or "manual_entry", title=r["title"], at=r["at"],
                           topics=tuple(r["topics"] or ()), attrs={"format": cl.get("content_type")},
                           synthetic=bool(r["synthetic"]), own=r["permission_basis"] == "own_property"), dict(r)))
    return out


def rows_for(db: Database, p: Principal, tenant_id: str | None, brand_id: str | None, *, since: datetime,
             now: datetime, node_id: str | None = None, for_ai: bool = False) -> tuple[list[tuple[ia.Row, dict[str, Any]]], dict[str, Any]]:
    """Authorization first (the caller's own RLS scope), then the rows of the levels it may read."""
    op = operator_tenant()
    if tenant_id in (None, op):
        require_platform_admin(p)
        with db.scoped(op) as conn:
            index = node_index(conn)
            nodes = subtree(index, node_id) if node_id else None
            if node_id and node_id not in index:
                raise ClientError(404, "NOT_FOUND", "taxonomy node not found")
            return _load(conn, "shared_knowledge_items", op, since, now, nodes, "shared", for_ai), index
    if brand_id is not None and not is_platform_admin(p):  # who reads the whole client also reads one brand of it
        brand_principal(p, tenant_id, brand_id)
    else:
        tenant_reader(p, tenant_id)
        if p.scope.brand_id is not None and not is_platform_admin(p):
            raise ClientError(403, "BRAND_REQUIRED", "a brand member reads the insights of its own brand")
    with db.scoped(tenant_id, brand_id) as conn:
        if brand_id is not None:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": brand_id, "t": tenant_id}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            index, nodes = brand_scope(conn, tenant_id, brand_id)
        else:
            index = node_index(conn)
            nodes = set(authorized_set(index, authorized_roots(conn, tenant_id)))
        if node_id is not None:
            if node_id not in index:
                raise ClientError(404, "NOT_FOUND", "taxonomy node not found")
            nodes &= subtree(index, node_id)
        own = _load(conn, "client_intelligence_items", tenant_id, since, now, nodes if node_id else None, "client", for_ai)
    with db.scoped(op) as conn:
        shared = _load(conn, "shared_knowledge_items", op, since, now, nodes, "shared", for_ai)
    return shared + own, index


def insights(db: Database, p: Principal, *, tenant_id: str | None = None, brand_id: str | None = None,
             node_id: str | None = None, window_days: int = 30, now: datetime | None = None, for_ai: bool = False) -> dict[str, Any]:
    """``for_ai``: only what AI may read (``core.ai_use``); the figures people look at count everything."""
    if not 1 <= window_days <= 180:
        raise ClientError(422, "VALIDATION_FAILED", "window_days must be 1..180")
    node = uuid_or_422(node_id, "node_id") if node_id else None
    now = now or datetime.now(UTC)
    pairs, index = rows_for(db, p, tenant_id, brand_id, since=now - timedelta(days=2 * window_days + 1), now=now,
                            node_id=node, for_ai=for_ai)
    rows = [r for r, _ in pairs]
    first = min((r.at for r in rows), default=None)
    competitors = []
    for cid, name in sorted({(r.competitor_id, r.competitor_name) for r in rows if r.competitor_id}):
        srcs = {(r.source_id, r.source_name) for r in rows if r.competitor_id == cid}
        a = ia.competitor_analysis(rows, {"competitor_id": cid, "name": name}, now, window_days, [])
        competitors.append({**a, "sources": [{"source_id": s, "name": n} for s, n in sorted(srcs, key=str)]})
    seen, unique = set(), []
    for c in competitors:
        if c["competitor_id"] not in seen:
            seen.add(c["competitor_id"])
            unique.append(c)
    return {"tenant_id": tenant_id or operator_tenant(), "brand_id": brand_id, "node_id": node,
            "node_path": path_label(index, node) if node else None, "generated_at": format_utc(now),
            "window_days": window_days, "items_considered": len(rows),
            "trends": ia.trends(rows, now, window_days, first),
            "opportunities": ia.opportunities(rows, now, window_days, sum(r.own for r in rows)),
            "competitors": unique, "competitor_basis": "sources registered with a competitor label" if unique
            else "not_reported (no competitor source)", "method": "deterministic counts, no model",
            "synthetic": any(r.synthetic for r in rows), "label": LABEL}


# ---- source freshness + reliability -----------------------------------------------------------------------------------
def source_report(db: Database, p: Principal, level: str, tenant_id: str | None = None,
                  now: datetime | None = None) -> dict[str, Any]:
    from brain_nexus.sandbox.knowledge_acquisition import freshness_label

    tenant = operator_tenant() if level == "shared" else (tenant_id or "")
    if level == "shared":
        require_platform_admin(p)
    else:
        tenant_reader(p, tenant)
    now = now or datetime.now(UTC)
    table = enrichment.ITEM_TABLE[level]
    with db.scoped(tenant) as conn:
        rows = [row(r) for r in conn.execute(text(
            "SELECT s.source_id, s.name, s.source_type, s.collector, s.status, s.competitor_label, s.last_collected_at,"
            " s.fetch_interval_minutes, s.sandbox_interval_seconds, s.consecutive_failures, s.next_retry_at,"
            " s.last_error_code, r.completed, r.failed, i.near_duplicates, i.approved, i.rejected, i.quarantined, i.stored,"
            " i.newest FROM knowledge_sources s"
            " LEFT JOIN LATERAL (SELECT count(*) FILTER (WHERE status='completed') AS completed,"
            "  count(*) FILTER (WHERE status='failed' AND error_code <> ALL(:cfg)) AS failed"
            "  FROM knowledge_collection_runs WHERE source_id = s.source_id AND tenant_id = s.tenant_id) r ON true"
            " LEFT JOIN LATERAL (SELECT count(*) FILTER (WHERE review_state='approved') AS approved,"
            "  count(*) FILTER (WHERE review_state='rejected') AS rejected,"
            "  count(*) FILTER (WHERE status='quarantined' OR quarantine_decision IS NOT NULL) AS quarantined,"
            "  count(*) FILTER (WHERE semantic_duplicate_of IS NOT NULL) AS near_duplicates,"
            "  count(*) AS stored, max(coalesce(published_at, collected_at)) AS newest"
            f"  FROM {table} WHERE source_id = s.source_id AND tenant_id = s.tenant_id) i ON true"
            " WHERE s.tenant_id = :t AND s.level = :lv ORDER BY s.name, s.source_id LIMIT 500"),
            {"t": tenant, "lv": level, "cfg": sorted(_config_codes())}).mappings()]
    out = []
    for r in rows:
        rel = enrichment.reliability(completed=int(r["completed"]), failed=int(r["failed"]), approved=int(r["approved"]),
                                     rejected=int(r["rejected"]), quarantined=int(r["quarantined"]),
                                     stored=int(r["stored"]), near_duplicates=int(r["near_duplicates"]))
        out.append({"source_id": r["source_id"], "name": r["name"], "source_type": r["source_type"],
                    "collector": r["collector"], "status": r["status"], "competitor_label": r["competitor_label"],
                    "freshness": freshness_label(r, now), "last_collected_at": r["last_collected_at"],
                    "newest_item_at": r["newest"], "reliability": rel, "consecutive_failures": r["consecutive_failures"],
                    "next_retry_at": r["next_retry_at"], "last_error_code": r["last_error_code"]})
    return {"level": level, "tenant_id": tenant, "generated_at": format_utc(now), "sources": out, "label": LABEL}


def _config_codes() -> frozenset[str]:
    from brain_nexus.sandbox.knowledge_acquisition import NOT_A_FAILURE

    return NOT_A_FAILURE


# ---- quarantine review ------------------------------------------------------------------------------------------------
def _scope(p: Principal, level: str, tenant_id: str | None) -> str:
    if level == "shared":
        require_platform_admin(p)
        return operator_tenant()
    if level != "client" or not tenant_id:
        raise ClientError(422, "VALIDATION_FAILED", "level is 'shared' or 'client' (with tenant_id)")
    require_client_admin(p, tenant_id)
    return tenant_id


def quarantine(db: Database, p: Principal, level: str, tenant_id: str | None = None) -> dict[str, Any]:
    tenant = _scope(p, level, tenant_id)
    with db.scoped(tenant) as conn:
        index = node_index(conn)
        rows = [row(r) for r in conn.execute(text(
            "SELECT item_id, node_id, title, left(content, 1200) AS content, source_label, external_ref, collected_at,"
            f" quarantine_reason, created_by, synthetic FROM {enrichment.ITEM_TABLE[level]} WHERE tenant_id=:t AND"
            " status='quarantined' AND entry_id IS NULL ORDER BY collected_at DESC, item_id LIMIT 200"), {"t": tenant}).mappings()]
    for r in rows:
        r["node_path"] = path_label(index, r["node_id"]) if r["node_id"] in index else None
    return {"level": level, "tenant_id": tenant, "items": rows,
            "rule": "quarantined text is data: it is never retrieved, never an instruction", "label": LABEL}


def decide_quarantine(db: Database, settings: Settings, p: Principal, level: str, tenant_id: str | None, item_id: str,
                      decision: str, *, cleaned_content: str | None = None, reason: str | None = None) -> dict[str, Any]:
    """``confirm`` keeps the text out for good; ``release`` stores a cleaned copy (unreviewed) and retires the original."""
    from brain_nexus.core.redaction import secret_kinds
    from brain_nexus.sandbox.intelligence_collect import instruction_like_text

    tenant = _scope(p, level, tenant_id)
    if not p.human:
        raise ClientError(403, "HUMAN_REQUIRED", "a quarantine decision needs a human")
    if decision not in ("confirm", "release"):
        raise ClientError(422, "VALIDATION_FAILED", "decision must be confirm or release")
    iid, table = uuid_or_422(item_id, "item_id"), enrichment.ITEM_TABLE[level]
    new_id = None
    with db.scoped(tenant) as conn:
        if level == "shared":
            claim(conn, tenant, platform=True)
        cur = conn.execute(text(f"SELECT node_id, title, content, status, created_by, synthetic FROM {table}"
                                " WHERE item_id=:i AND tenant_id=:t FOR UPDATE"), {"i": iid, "t": tenant}
                           ).mappings().first()
        if cur is None:
            raise ClientError(404, "NOT_FOUND", "knowledge item not found")
        if conn.execute(text(f"SELECT entry_id FROM {table} WHERE item_id=:i"), {"i": iid}).scalar() is not None:
            raise ClientError(409, "DECIDE_IN_THE_LIBRARY", "this text belongs to an entry of the library; decide about the entry there")
        if cur["status"] != "quarantined":
            raise ClientError(409, "INVALID_STATE", f"the item is {cur['status']}")
        if is_same_person(conn, tenant, p, cur["created_by"]):
            raise ClientError(403, SELF_APPROVAL, "the person who added the text cannot decide its quarantine")
        if decision == "release":
            body = (cleaned_content or cur["content"]).strip()
            if not 1 <= len(body) <= 20000:
                raise ClientError(422, "VALIDATION_FAILED", "cleaned_content must be 1-20000 characters")
            if instruction_like_text(f"{cur['title']}\n{body}"):
                raise ClientError(409, "STILL_INSTRUCTION_LIKE", "the text still contains instruction-like passages; "
                                  "supply cleaned_content without them, or confirm the quarantine")
            if secret_kinds(body):
                raise ClientError(422, "SECRET_REFUSED", "the text looks like it contains a credential")
        conn.execute(text(f"UPDATE {table} SET status='revoked', quarantine_decision=:d, quarantine_decided_by=:a,"
                          " quarantine_decided_at=now() WHERE item_id=:i"),
                     {"d": "released" if decision == "release" else "confirmed", "a": p.actor_id, "i": iid})
        if decision == "release":
            v = SyntheticHashingEmbedder().embed([f"{cur['title']}\n{body}"]).vectors[0]
            kind = "source_kind, promotion_id" if level == "shared" else "origin"
            digest = hashlib.sha256(re.sub(r"\s+", " ", f"{cur['title']}\n{body}".strip().lower()).encode()).hexdigest()
            if body == cur["content"].strip():
                raise ClientError(409, "CLEANED_CONTENT_REQUIRED", "a release stores a cleaned copy; supply "
                                  "cleaned_content")
            try:
                with conn.begin_nested():
                    new_id = str(conn.execute(text(
                        f"INSERT INTO {table} (tenant_id, node_id, title, content, content_sha256, {kind}, source_id,"
                        " run_id, source_label, permission_basis, external_ref, published_at, collected_at, expires_at,"
                        f" synthetic, created_by, embedding, space_id, dim, embedding_synthetic, {ai_use.COLUMNS}) SELECT tenant_id,"
                        f" node_id, title, :c, :h, {kind}, source_id, run_id, source_label, permission_basis,"
                        " external_ref, published_at, collected_at, expires_at, synthetic, :a, CAST(:v AS vector),"
                        f" space_id, dim, embedding_synthetic, {ai_use.COLUMNS} FROM {table} WHERE item_id=:i RETURNING item_id"),
                        {"c": body, "h": digest, "a": p.actor_id, "v": vec_literal(v, len(v)), "i": iid}).scalar_one())
            except IntegrityError:
                raise ClientError(409, "DUPLICATE", "the cleaned text already exists for this node") from None
            enrichment.apply(conn, level=level, tenant=tenant, item_id=new_id,
                             node_id=str(cur["node_id"]) if cur["node_id"] else None, title=cur["title"], content=body,
                             synthetic=bool(cur["synthetic"]))
        detail = {"item_id": iid, "decision": decision, "released_item_id": new_id, "reason": (reason or "")[:500]}
        if level == "shared":
            audit_event(conn, settings, tenant=tenant, actor=p.actor_id, ref=iid,
                        event_type="platform.knowledge.quarantine_decided", detail=detail)
        else:
            audit_both(conn, settings, p, tenant, "client.knowledge.quarantine_decided", iid, detail)
    return {"item_id": iid, "decision": decision, "released_item_id": new_id,
            "next": "independent review of the cleaned copy" if new_id else None}


__all__ = ["brand_scope", "decide_quarantine", "insights", "quarantine", "rows_for", "source_report"]
