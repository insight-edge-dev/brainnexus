"""The whole platform in figures (Mission 45, T44; platform administrator only). Every figure says what it counts and where the
counted records are. Counted from stored records of every client when the page asks; test material never counts as real work, and
what could not be counted is ``None``, never zero."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import content_index
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientStore, operator_tenant, require_platform_admin
from brain_nexus.core.content_items import ContentCenter
from brain_nexus.core.contracts import format_utc

# key: label, what it counts, where the records are, and whether more than none needs somebody
WHAT = {
    "running": ("Work running now", "automated runs that are being made at this moment", "/operations", False),
    "waiting": ("Work waiting", "automated runs that wait for a free place or for their brand", "/platform/guardian/queue", False),
    "agents": ("Agent teams at work", "planned pieces whose agents work now, with news from the last hour", "/operations", False),
    "schedules": ("Schedules on", "times at which an active automation starts by itself", "/automations", False),
    "requests": ("Wishes of clients", "content clients asked for and nobody has answered yet", "/content/requests", True),
    "stopped": ("Failed or on hold", "pieces that do not go on by themselves", "/content?status=failed&status=held", True),
    "scheduled": ("Content with a date", "approved pieces that have a date; not published", "/content?status=scheduled", False),
    "published": ("Published", "pieces with a recorded publication", "/content?status=published", False),
    "files": ("Files made or added", "stored files that are real material, without test files", "/media/library", False),
    "connected": ("Connected accounts", "accounts with a real connection that works now, without test connections",
                  "/platform/guardian/connections", False),
    "alerts": ("Open alerts", "troubles that are not gone yet, also when somebody has seen them", "/platform/guardian#alerts", True),
    "refused": ("Refused by providers", "real orders of the last 24 hours that a provider refused or failed", "/platform/guardian/providers",
                True),
}
ONE = {
    "running": "SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND status='running'",
    "waiting": "SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND status='queued'",
    "agents": "SELECT count(*) FROM brain_executions WHERE tenant_id=:t AND status='RUNNING' AND updated_at >"
              " now() - interval '1 hour'",
    "schedules": "SELECT count(*) FROM automation_schedules s JOIN automations a ON a.tenant_id=s.tenant_id AND a.automation_id="
                 "s.automation_id WHERE s.tenant_id=:t AND s.status='active' AND a.status='active'",
    "requests": "SELECT count(*) FROM client_content_requests WHERE tenant_id=:t AND state='SUBMITTED'",
    "files": "SELECT count(*) FROM media_assets WHERE tenant_id=:t AND NOT synthetic",
    "connected": "SELECT (SELECT count(*) FROM youtube_connections WHERE tenant_id=:t AND status='connected' AND NOT synthetic)"
                 " + (SELECT count(*) FROM whatsapp_gateway_accounts WHERE tenant_id=:t AND connection_state='connected' AND NOT"
                 " synthetic) + (SELECT count(*) FROM channel_connections WHERE tenant_id=:t AND status='connected' AND NOT synthetic)",
    "alerts": "SELECT count(*) FROM guardian_alerts WHERE tenant_id=:t AND state='open'",
    "refused": "SELECT count(*) FROM provider_requests WHERE tenant_id=:t AND NOT synthetic AND provider_id <> 'mock' AND error_kind"
               " IS NOT NULL AND updated_at > now() - interval '24 hours'",
}
PIECES = {"stopped": ("failed", "held"), "scheduled": ("scheduled",), "published": ("published",)}


def _of(conn: Connection, tenant: str) -> dict[str, int]:
    out = {k: int(conn.execute(text(sql), {"t": tenant}).scalar_one()) for k, sql in ONE.items()}
    by = dict(conn.execute(text("SELECT status, count(*) FROM content_index WHERE tenant_id=:t GROUP BY 1"), {"t": tenant}).all())
    return {**out, **{k: sum(int(by.get(s, 0)) for s in states) for k, states in PIECES.items()}}


def figures(db: Any, settings: Any, p: Principal) -> dict[str, Any]:
    require_platform_admin(p)
    store, op = ClientStore(db, settings), operator_tenant()
    store._audit_platform_read(p, "platform.figures.viewed", {})
    center, total, complete, clients = ContentCenter(db, settings), dict.fromkeys(WHAT, 0), True, 0
    for tid in store.tenant_ids():
        if tid == op:
            continue
        clients += 1
        complete = content_index.refresh(center, tid) and complete
        with db.scoped(tid) as conn:
            for k, n in _of(conn, tid).items():
                total[k] += n
    with db.scoped(op) as conn:  # troubles of the platform itself belong to no client
        total["alerts"] += int(conn.execute(text(ONE["alerts"]), {"t": op}).scalar_one())
    return {"read_at": format_utc(datetime.now(timezone.utc)), "clients": clients, "complete": complete, "figures": [
        {"key": k, "label": label, "meaning": meaning, "href": href, "needs_somebody": needs and total[k] > 0,
         "value": None if k in PIECES and not complete else total[k]} for k, (label, meaning, href, needs) in WHAT.items()]}


__all__ = ["WHAT", "figures"]
