"""Everything that waits for a person because something is on hold (Mission 45, T44/T45): one list for the people who look
after quality, oldest first, with the reason, what has to happen and who has it. Read only; the platform administrator reads
all clients, everybody else their own client or brand."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core import content_index
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, operator_tenant
from brain_nexus.core.work_people import open_for

WHY = {"held": "On hold", "revision_required": "Needs a new version", "failed": "Failed"}
LIMIT = 300


def holds(db: Any, settings: Any, p: Principal, tenant_id: str | None = None, brand_id: str | None = None) -> dict[str, Any]:
    from brain_nexus.core.content_items import ContentCenter

    if is_client(p):
        raise ClientError(403, "FORBIDDEN", "only people of the team see what is on hold")
    admin, center, store = is_platform_admin(p), ContentCenter(db, settings), ClientStore(db, settings)
    if not admin and (tenant_id not in (None, p.scope.tenant_id) or p.scope.brand_id and brand_id not in (None, p.scope.brand_id)):
        raise ClientError(404, "NOT_FOUND", "this was not found")
    brand = brand_id or (None if admin else p.scope.brand_id)
    tenants = [tenant_id] if tenant_id else [t for t in store.tenant_ids() if t != operator_tenant()] if admin else [p.scope.tenant_id]
    if admin:
        store._audit_platform_read(p, "platform.holds.viewed", {"client": tenant_id})
    out, complete, total, now = [], True, 0, datetime.now(timezone.utc)
    for tid in tenants:
        complete = content_index.refresh(center, tid) and complete
        with db.scoped(tid) as conn:
            a = {"t": tid, "b": brand, "s": list(WHY), "n": LIMIT, "p": None if admin else p.scope.property_id}
            w = ("tenant_id=:t AND status = ANY(:s) AND (CAST(:b AS text) IS NULL OR brand_id=:b) AND (CAST(:p AS text) IS NULL"
                 " OR property_id IS NULL OR property_id=:p)")
            total += conn.execute(text(f"SELECT count(*) FROM content_index WHERE {w}"), a).scalar_one()
            since = dict(conn.execute(text(f"SELECT content_id, updated_at FROM content_index WHERE {w} ORDER BY updated_at"
                                           " LIMIT :n"), a).all())
            who = open_for(conn, tid, "hold", list(since))
            name = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
        found = center.summaries(p, tid, list(since), brand=brand) if since else {}
        for cid, at in since.items():
            it = found.get(cid)
            if it is None or it["status"] not in WHY:
                continue  # solved while this list was read
            out.append({"content_id": cid, "tenant_id": tid, "client_name": name, "brand_id": it["brand_id"],
                        "brand_name": it["brand_name"], "title": it["title"], "status": it["status"], "label": WHY[it["status"]],
                        "reason": it["status_reason"], "required_action": it["required_action"], "since": it["updated_at"],
                        "hours": max(0, int((now - at).total_seconds() // 3600)), "assignment": who.get(cid)})
    out.sort(key=lambda x: x["since"] or "")
    return {"items": out[:LIMIT], "total": total, "complete": complete and total <= LIMIT}


__all__ = ["holds"]
