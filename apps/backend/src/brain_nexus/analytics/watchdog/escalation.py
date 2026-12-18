"""Missed-ack escalation: an OPEN (unacknowledged) incident moves one step up its registered escalation
chain each ``ack_timeout_s``. At the top of the chain it is journalled once as exhausted and stays OPEN.
Escalation only notifies (mock sinks); it never acknowledges, resets or repairs anything."""

from __future__ import annotations

import json
from typing import Any

from brain_nexus.analytics.watchdog.notify import Sink, fan_out
from brain_nexus.analytics.watchdog.store import WatchdogStore


def escalate_due(store: WatchdogStore, sinks: list[Sink], now_ms: int) -> list[dict[str, Any]]:
    done: list[dict[str, Any]] = []
    with store.tx() as c:
        rows = c.execute(
            "SELECT i.incident_id, i.escalation_level, i.opened_at_ms, i.last_escalated_at_ms, s.escalation,"
            " s.ack_timeout_s, i.service_id FROM incidents i JOIN services s ON s.service_id=i.service_id"
            " WHERE i.status='OPEN'").fetchall()
        for r in rows:
            chain = json.loads(r["escalation"])
            since = r["last_escalated_at_ms"] or r["opened_at_ms"]
            if now_ms - since < r["ack_timeout_s"] * 1000:
                continue
            level = r["escalation_level"]  # escalations already sent; the owner was notified at open (level 0)
            if level >= len(chain):
                exhausted = c.execute("SELECT 1 FROM events WHERE kind='escalation.exhausted'"
                                      " AND json_extract(payload, '$.incident_id')=?", (r["incident_id"],)).fetchone()
                if exhausted is None:
                    store.journal(c, now_ms, "escalation.exhausted", {"incident_id": r["incident_id"],
                                                                      "level": level, "role": chain[-1]})
                    done.append({"incident_id": r["incident_id"], "level": level, "exhausted": True})
                continue
            new, role = level + 1, chain[level]
            c.execute("UPDATE incidents SET escalation_level=?, last_escalated_at_ms=? WHERE incident_id=?",
                      (new, now_ms, r["incident_id"]))
            store.journal(c, now_ms, "incident.escalated", {"incident_id": r["incident_id"], "from_level": level,
                                                            "to_level": new, "role": role})
            fan_out(store, c, sinks, event="incident.escalated", incident_id=r["incident_id"], target_role=role,
                    body={"service_id": r["service_id"], "reason": "acknowledgement missed", "level": new},
                    at_ms=now_ms)
            done.append({"incident_id": r["incident_id"], "level": new, "exhausted": False})
    return done
