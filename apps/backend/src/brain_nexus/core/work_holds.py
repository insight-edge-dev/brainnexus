"""Everything that waits for a person because something is on hold (Mission 45, T44/T45): one list for the people who look
after quality, oldest first, with the reason, what has to happen and who has it. Read only; the platform administrator reads
all clients, everybody else their own client or brand."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import content_index
from brain_nexus.core.access_scope import whole_client
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, operator_tenant
from brain_nexus.core.work_people import open_for

WHY = {"held": "On hold", "revision_required": "Needs a new version", "failed": "Failed"}
LIMIT = 300


CLEAR = {  # what the code of a stage means, and what a person does
    "TOPIC_ALREADY_PLANNED": ("This topic is already in the brand's calendar, so nothing was made twice.", "start a piece with another topic"),
    "CATEGORY_NOT_ON_RECORD": ("No category is set for this brand, so nobody knows which rules count.",
                               "the platform allows a category for the client, then the client chooses the niche of the brand"),
    "CALENDAR_CONFLICT": ("The time is taken, or the topic is already planned on this channel.", "choose another time or topic, then ask for a new version"),
    "ILLEGAL_TRANSITION": ("The plan of this piece was not approved when the work on it began.", "approve the plan, then ask for a new version"),
}
_LEAD = re.compile(r"^(?:HTTP \d{3} (?:\(expected \([\d, ]*\)\) )?)?([A-Z][A-Z0-9_]{3,60}): (.*)$", re.S)
_CHECKS = re.compile(r"^(copy|cover) checks failing: (.*)$", re.S)


def clear(reason: str, action: str | None) -> tuple[str, str | None]:
    """The stored reason of a stage in words for people. An unknown reason stays as it is, without its code."""
    m = _LEAD.match(reason)
    code, said = (m[1], m[2]) if m else ("", reason)
    if code in CLEAR:
        return CLEAR[code]
    nxt = "find the cause, then ask for a new version" if action and "regenerate" in action else action
    claims = len(re.findall(r"\bclaim \S+ unsupported", said))
    if claims:
        return (f"{claims} statements in the text have no approved source." if claims > 1 else "A statement in the text has no approved source.",
                "add an approved source or change the words, then ask for a new version")
    if re.match(r"expectation failed: ", said, re.I):
        return "The run checked its own result, the check failed, and it stopped.", nxt
    c = _CHECKS.match(said)
    if c:
        found = ", ".join(x.replace("_", " ") for x in re.findall(r"'([^']+)'", c[2])) or "a fault"
        return f"The check of the {'words' if c[1] == 'copy' else 'title picture'} found: {found}.", nxt
    return said[:1].upper() + said[1:], nxt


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
    w = ("tenant_id=:t AND status = ANY(:s) AND (CAST(:b AS text) IS NULL OR brand_id=:b) AND (CAST(:p AS text) IS NULL"
         " OR property_id IS NULL OR property_id=:p)")

    def look(conn: Connection, tid: str) -> tuple[list[Any], dict[str, dict[str, Any]], str | None]:
        rows = list(conn.execute(text(f"SELECT content_id, updated_at, count(*) OVER () AS n FROM content_index WHERE {w}"
                                      " ORDER BY updated_at LIMIT :n"),
                                 {"t": tid, "b": brand, "s": list(WHY), "n": LIMIT, "p": None if admin else p.scope.property_id}))
        if not rows:
            return [], {}, None
        name = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
        return rows, open_for(conn, tid, "hold", [r.content_id for r in rows]), name

    for tid in tenants:
        with db.scoped(tid) as conn:
            seen = None if content_index.pending(conn, tid) else look(conn, tid)
        if seen is None:
            with whole_client():  # the index of a client is kept as a whole; what is shown is limited when it is read
                complete = content_index.refresh(center, tid) and complete
            with db.scoped(tid) as conn:
                seen = look(conn, tid)
        rows, who, name = seen
        if not rows:
            continue
        total += rows[0].n
        since = {r.content_id: r.updated_at for r in rows}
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
    return {"items": out[:LIMIT], "total": total, "complete": complete and total <= LIMIT}


__all__ = ["holds"]
