"""Everything that waits for a person because something is on hold (Mission 45, T44/T45): one list for the people who look
after quality, oldest first, with the reason, what has to happen and who has it. Read only; the platform administrator reads
all clients, everybody else their own client or brand.

Which pieces are listed is known from the index of each client alone. What stands in the list (reason, title, person) is then
read for these pieces only, so a client without anything on hold costs one short transaction."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import content_index
from brain_nexus.core.access_scope import whole_client
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, operator_tenant
from brain_nexus.core.plain_reasons import clear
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
    first, complete, total, now = [], True, 0, datetime.now(timezone.utc)
    w = ("tenant_id=:t AND status = ANY(:s) AND (CAST(:b AS text) IS NULL OR brand_id=:b) AND (CAST(:p AS text) IS NULL"
         " OR property_id IS NULL OR property_id=:p)")

    def look(conn: Connection, tid: str) -> list[Any]:
        return list(conn.execute(text(f"SELECT content_id, updated_at, count(*) OVER () AS n FROM content_index WHERE {w}"
                                      " ORDER BY updated_at LIMIT :n"),
                                 {"t": tid, "b": brand, "s": list(WHY), "n": LIMIT, "p": None if admin else p.scope.property_id}))

    for tid in tenants:
        with db.scoped(tid) as conn:
            rows = None if content_index.pending(conn, tid) else look(conn, tid)
        if rows is None:
            with whole_client():  # the index of a client is kept as a whole; what is shown is limited when it is read
                complete = content_index.refresh(center, tid) and complete
            with db.scoped(tid) as conn:
                rows = look(conn, tid)
        total += rows[0].n if rows else 0
        first += [(r.updated_at, tid, r.content_id) for r in rows]
    listed: dict[str, dict[str, datetime]] = {}
    for at, tid, cid in sorted(first)[:LIMIT]:
        listed.setdefault(tid, {})[cid] = at
    out = []
    for tid, since in listed.items():
        with db.scoped(tid) as conn:
            name = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
            who = open_for(conn, tid, "hold", list(since))
        found = center.standing(p, tid, list(since), brand=brand)  # not the files and costs: this list shows none
        for cid, at in since.items():
            it = found.get(cid)
            if it is None or it["status"] not in WHY:
                continue  # solved while this list was read
            why, nxt = clear(it["status_reason"] or "", it["required_action"])
            out.append({"content_id": cid, "tenant_id": tid, "client_name": name, "brand_id": it["brand_id"],
                        "brand_name": it["brand_name"], "title": it["title"], "status": it["status"], "label": WHY[it["status"]],
                        "reason": why, "required_action": nxt, "since": it["updated_at"],
                        "hours": max(0, int((now - at).total_seconds() // 3600)), "assignment": who.get(cid)})
    out.sort(key=lambda x: x["since"] or "")
    return {"items": out, "total": total, "complete": complete and total <= LIMIT}


__all__ = ["clear", "holds"]
