"""What happened, in order (Mission 45, T44/T45): alerts, incidents, stops, takeovers and who was given what, over all clients or
for one. Read only, from the append-only records; an entry is something that was stored, never something that was asked for.
The platform administrator reads every client, a member of a team only the own client and brand, a client account nothing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, operator_tenant
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.work_people import names

DAYS, LIMIT = (1, 7, 30), 300
PARTS = {
    "alert": "SELECT e.at, e.event, e.actor, a.alert_id::text AS ref, a.brand_id, a.title, a.severity, coalesce(e.detail->>'how', "
             "'') AS note, a.link FROM guardian_alert_events e JOIN guardian_alerts a ON a.tenant_id ="
             " e.tenant_id AND a.alert_id = e.alert_id WHERE e.tenant_id=:t AND e.at >= :f",
    "incident": "SELECT e.at, e.event, e.actor, i.incident_id::text AS ref, i.brand_id, i.title, i.severity, coalesce("
                "e.detail->>'reason', e.detail->>'note', e.detail->>'repair', e.detail->>'what_happened', '') AS note, NULL AS link"
                " FROM guardian_incident_events e JOIN guardian_incidents i ON i.tenant_id = e.tenant_id AND i.incident_id ="
                " e.incident_id WHERE e.tenant_id=:t AND e.at >= :f",
    "stop": "SELECT paused_at AS at, 'stopped' AS event, paused_by AS actor, pause_id::text AS ref, brand_id, level AS title,"
            " 'warning' AS severity, reason AS note, NULL AS link FROM work_pauses WHERE tenant_id=:t AND paused_at >= :f UNION ALL"
            " SELECT resumed_at, 'resumed', resumed_by, pause_id::text, brand_id, level, 'info', resume_reason, NULL FROM"
            " work_pauses WHERE tenant_id=:t AND resumed_at >= :f",
    "piece": "SELECT e.at, e.event, e.actor, e.content_id AS ref, e.brand_id, coalesce(c.title, '') AS title, 'info' AS severity,"
             " coalesce(e.reason, '') AS note, '/content/' || e.content_id AS link FROM piece_control_events e LEFT JOIN"
             " content_index c ON c.tenant_id = e.tenant_id AND c.content_id = e.content_id WHERE e.tenant_id=:t AND e.at >= :f",
    "given": "SELECT assigned_at AS at, 'given' AS event, assigned_by AS actor, kind || ':' || ref AS ref, brand_id, assignee AS"
             " title, 'info' AS severity, coalesce(note, '') AS note, NULL AS link FROM work_assignments WHERE tenant_id=:t AND"
             " assigned_at >= :f UNION ALL SELECT ended_at, outcome, ended_by, kind || ':' || ref, brand_id, assignee, 'info',"
             " coalesce(end_reason, ''), NULL FROM work_assignments WHERE tenant_id=:t AND ended_at >= :f AND outcome <> 'reassigned'",
}


def _of(conn: Connection, tenant: str, since: datetime, admin: bool, brand: str | None) -> list[dict[str, Any]]:
    label = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t"), {"t": tenant}).scalar()
    called, out = names(conn, tenant), []
    for part, sql in PARTS.items():
        for r in conn.execute(text(f"SELECT * FROM ({sql}) x WHERE CAST(:b AS text) IS NULL OR brand_id IS NULL OR brand_id=:b"
                                   " ORDER BY at DESC LIMIT :n"), {"t": tenant, "f": since, "b": brand, "n": LIMIT}).mappings():
            actor = r["actor"]
            link = f"{r['link']}?tenant={tenant}" if part == "piece" and admin and r["link"] else r["link"]
            title = called.get(r["title"], r["title"]) if part == "given" else r["title"]
            out.append({"at": format_utc(r["at"]), "part": part, "event": r["event"], "actor": called.get(actor, actor),
                        "by_program": ":" in actor or actor.startswith("system"), "ref": r["ref"], "tenant_id": tenant,
                        "client_name": label, "brand_id": r["brand_id"], "title": title[:200], "severity": r["severity"],
                        "note": (r["note"] or "")[:500], "link": link})
    return out


def timeline(db: Any, settings: Any, p: Principal, days: int = 7, tenant_id: str | None = None) -> dict[str, Any]:
    if is_client(p):
        raise ClientError(403, "FORBIDDEN", "only people of the team read this list")
    if days not in DAYS:
        raise ClientError(422, "VALIDATION_FAILED", "choose 1, 7 or 30 days")
    admin, store, op = is_platform_admin(p), ClientStore(db, settings), operator_tenant()
    if not admin and tenant_id not in (None, p.scope.tenant_id):
        raise ClientError(404, "NOT_FOUND", "this was not found")
    if admin:
        tenants = [tenant_id] if tenant_id else list(dict.fromkeys([op, *store.tenant_ids()]))
        if tenant_id not in (None, op) and tenant_id not in store.tenant_ids():
            raise ClientError(404, "NOT_FOUND", "this was not found")
        store._audit_platform_read(p, "platform.timeline.viewed", {"client": tenant_id, "days": days})
    else:
        tenants = [p.scope.tenant_id]
    now = datetime.now(timezone.utc)
    items: list[dict[str, Any]] = []
    for t in tenants:
        with db.scoped(t) as conn:
            items += _of(conn, t, now - timedelta(days=days), admin, None if admin else p.scope.brand_id)
    items.sort(key=lambda x: x["at"], reverse=True)
    if not admin:  # the reason of a stop is for the people who run the platform
        items = [{**x, "note": "" if x["part"] == "stop" else x["note"]} for x in items]
    return {"items": items[:LIMIT], "more": len(items) > LIMIT, "days": days, "read_at": format_utc(now)}


__all__ = ["timeline"]
