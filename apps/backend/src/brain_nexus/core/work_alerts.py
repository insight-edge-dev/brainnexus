"""Open alerts and unfinished incidents beside the map of the work (Mission 45, T44/T45).
Read only, inside the scope the map has set.

An alert or incident of one brand belongs to that brand; one without a brand belongs to the whole client and is seen on every brand
of it. A serious one that is open makes the place "wrong"; an incident that was repaired and not yet looked at by a second person
still needs a person. Having seen an alert changes neither."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.contracts import format_utc

SHOWN = 6
RANK = {"critical": 0, "warning": 1, "info": 2}
SQL = """SELECT * FROM (
 SELECT 'alert' AS kind, alert_id::text AS ref, brand_id, title, detail, action, severity, link, 'open' AS state, last_seen_at AS at,
        seen_at IS NOT NULL AS seen FROM guardian_alerts WHERE tenant_id=:t AND state='open'
 UNION ALL
 SELECT 'incident', incident_id::text, brand_id, title, what_happened, '', severity, NULL, state, coalesce(repaired_at, opened_at), true
   FROM guardian_incidents WHERE tenant_id=:t AND state <> 'closed') x
 WHERE CAST(:b AS text) IS NULL OR brand_id IS NULL OR brand_id=:b"""


def of(conn: Connection, tenant: str, brand: str | None = None, *, client_name: str | None = None) -> list[dict[str, Any]]:
    return [{"kind": r["kind"], "ref": r["ref"], "tenant_id": tenant, "client_name": client_name, "brand_id": r["brand_id"],
             "title": r["title"], "detail": (r["detail"] or "")[:300], "action": r["action"], "severity": r["severity"],
             "link": r["link"], "state": r["state"], "at": format_utc(r["at"]), "seen": r["seen"]}
            for r in conn.execute(text(SQL), {"t": tenant, "b": brand}).mappings()]


def state_of(found: list[dict[str, Any]]) -> str | None:
    """What the open troubles alone say about the place; ``None``: nothing."""
    if any(a["severity"] == "critical" and a["state"] == "open" for a in found):
        return "wrong"
    return "person" if any(a["kind"] == "incident" for a in found) else None


def shown(found: list[dict[str, Any]], *, admin: bool) -> dict[str, Any]:
    """The worst and newest first. The pages of the platform are for the people who run it; others get no link to them."""
    order = sorted(sorted(found, key=lambda a: a["at"], reverse=True), key=lambda a: (RANK[a["severity"]], a["state"] != "open"))
    return {"total": len(found), "serious": sum(a["severity"] == "critical" and a["state"] == "open" for a in found),
            "items": [{**a, "link": a["link"] if admin or not (a["link"] or "").startswith("/platform") else None}
                      for a in order[:SHOWN]]}


__all__ = ["of", "shown", "state_of"]
