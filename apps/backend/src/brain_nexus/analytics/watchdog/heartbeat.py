"""Heartbeats: recording (any source) and the dev pull-probe (a successful loopback HTTP 200 = heartbeat).

A heartbeat for a service that was not registered first is refused and journalled: monitoring
definitions are set before startup, never inferred from whoever happens to report in.
"""

from __future__ import annotations

import urllib.error
import urllib.request

from brain_nexus.analytics.watchdog.registry import require_loopback
from brain_nexus.analytics.watchdog.store import WatchdogStore


class UnknownService(LookupError):
    pass


def record(store: WatchdogStore, service_id: str, *, at_ms: int, source: str) -> None:
    with store.tx() as c:
        known = c.execute("SELECT 1 FROM services WHERE service_id=?", (service_id,)).fetchone() is not None
        if not known:  # commit the rejection record, then refuse
            store.journal(c, at_ms, "heartbeat.rejected", {"service_id": service_id, "reason": "not registered",
                                                          "source": source})
    if not known:
        raise UnknownService(service_id)
    with store.tx() as c:
        c.execute("INSERT INTO heartbeats (service_id, at_ms, source) VALUES (?,?,?)", (service_id, at_ms, source))
        rec = c.execute("SELECT incident_id FROM incidents WHERE service_id=? AND status!='RESOLVED'"
                        " AND service_recovered_at_ms IS NULL", (service_id,)).fetchall()
        for r in rec:  # recovery is recorded, never auto-resolved: a named human resets (incident.reset)
            c.execute("UPDATE incidents SET service_recovered_at_ms=? WHERE incident_id=?", (at_ms, r["incident_id"]))
            store.journal(c, at_ms, "incident.service_recovered", {"incident_id": r["incident_id"],
                                                                   "service_id": service_id})


def last_heartbeat_ms(store: WatchdogStore, service_id: str) -> int | None:
    rows = store.rows("SELECT max(at_ms) AS m FROM heartbeats WHERE service_id=?", (service_id,))
    return rows[0]["m"] if rows else None


def probe(target: str, timeout_s: float = 3.0) -> bool:
    """True only for HTTP 200 from a loopback target. Never follows a redirect off the machine."""
    require_loopback(target)

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):  # noqa: ANN002, ANN003
            return None

    opener = urllib.request.build_opener(_NoRedirect, urllib.request.ProxyHandler({}))
    try:
        with opener.open(urllib.request.Request(target, method="GET"), timeout=timeout_s) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False
