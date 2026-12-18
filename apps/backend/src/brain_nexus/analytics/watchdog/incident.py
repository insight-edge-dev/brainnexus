"""Incidents: opened by the detector, deduplicated, acknowledged and reset by named humans.

* Dedup: at most one unresolved incident per (service_id, scope) — a partial unique index enforces it;
  repeats only increment ``suppressed_count`` and are journalled, without notifying anyone again.
* Owner and severity come from the registration. ETA stays ``PENDING`` until the acknowledging human
  sets it (it is never invented).
* Ack and reset need a named human actor. Agents, the watchdog and generic system names are refused.
  In this dev foundation the CLI actor name is self-asserted; binding it to authenticated identity is
  part of the real T22 build (PENDING).
* Reset (resolve + release the freeze) is refused until the service has recovered by itself
  (a fresh heartbeat after the incident). The watchdog never restarts anything.
"""

from __future__ import annotations

import re
import sqlite3
import uuid
from typing import Any

from brain_nexus.analytics.watchdog.freeze import open_freeze
from brain_nexus.analytics.watchdog.notify import Sink, fan_out
from brain_nexus.analytics.watchdog.store import WatchdogStore

HUMAN_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9 ._'-]{1,63}$")
NOT_HUMAN = ("agent:", "bot:", "llm", "watchdog", "system", "automation", "auto", "root", "admin", "service:",
             "ai:", "ai ", "claude", "gpt", "assistant", "copilot", "codex")


class IncidentError(ValueError):
    pass


class HumanRequired(IncidentError):
    pass


def require_named_human(actor: str) -> str:
    a = (actor or "").strip()
    if not HUMAN_NAME.match(a) or a.lower().startswith(NOT_HUMAN):
        raise HumanRequired(f"a named human actor is required, got {actor!r}")
    return a


def open_or_suppress(store: WatchdogStore, sinks: list[Sink], *, service: dict[str, Any], kind: str,
                     at_ms: int, detail: dict[str, Any]) -> tuple[bool, str]:
    """Returns (opened, incident_id)."""
    key = f"{service['service_id']}|{service['scope']}"
    with store.tx() as c:
        row = c.execute("SELECT incident_id FROM incidents WHERE dedup_key=? AND status!='RESOLVED'", (key,)).fetchone()
        if row is not None:
            c.execute("UPDATE incidents SET suppressed_count=suppressed_count+1 WHERE incident_id=?",
                      (row["incident_id"],))
            store.journal(c, at_ms, "incident.suppressed", {"incident_id": row["incident_id"], "kind": kind})
            return False, row["incident_id"]
        iid = str(uuid.uuid4())
        try:
            c.execute("INSERT INTO incidents (incident_id, dedup_key, service_id, scope, kind, severity, owner_role,"
                      " status, opened_at_ms) VALUES (?,?,?,?,?,?,?, 'OPEN', ?)",
                      (iid, key, service["service_id"], service["scope"], kind, service["severity"],
                       service["owner_role"], at_ms))
        except sqlite3.IntegrityError as e:  # concurrent opener won; still exactly one incident
            raise IncidentError("duplicate incident race") from e
        store.journal(c, at_ms, "incident.opened", {"incident_id": iid, "service_id": service["service_id"],
                                                    "scope": service["scope"], "kind": kind, "detail": detail})
        fid = open_freeze(store, c, scope=service["scope"], incident_id=iid, at_ms=at_ms)
        fan_out(store, c, sinks, event="incident.opened", incident_id=iid, target_role=service["owner_role"],
                body={"service_id": service["service_id"], "kind": kind, "severity": service["severity"],
                      "owner_role": service["owner_role"], "eta": "PENDING", "scope": service["scope"],
                      "freeze_id": fid, "detail": detail}, at_ms=at_ms)
    return True, iid


def ack(store: WatchdogStore, sinks: list[Sink], incident_id: str, *, actor: str, eta: str, at_ms: int) -> None:
    who = require_named_human(actor)
    if not eta or not eta.strip():
        raise IncidentError("an ETA is required when acknowledging")
    with store.tx() as c:
        row = c.execute("SELECT status FROM incidents WHERE incident_id=?", (incident_id,)).fetchone()
        if row is None:
            raise IncidentError("incident not found")
        if row["status"] != "OPEN":
            raise IncidentError(f"incident is {row['status']}, not OPEN")
        c.execute("UPDATE incidents SET status='ACKED', acked_at_ms=?, acked_by=?, eta=? WHERE incident_id=?",
                  (at_ms, who, eta.strip(), incident_id))
        store.journal(c, at_ms, "incident.acked", {"incident_id": incident_id, "by": who, "eta": eta.strip()})
        fan_out(store, c, sinks, event="incident.acked", incident_id=incident_id, target_role=None,
                body={"by": who, "eta": eta.strip()}, at_ms=at_ms)


def reset(store: WatchdogStore, sinks: list[Sink], incident_id: str, *, actor: str, reason: str, at_ms: int) -> None:
    who = require_named_human(actor)
    if not reason or len(reason.strip()) < 5:
        raise IncidentError("a reset reason is required")
    with store.tx() as c:
        row = c.execute("SELECT status, service_recovered_at_ms FROM incidents WHERE incident_id=?",
                        (incident_id,)).fetchone()
        if row is None:
            raise IncidentError("incident not found")
        if row["status"] == "RESOLVED":
            raise IncidentError("incident already resolved")
        if row["service_recovered_at_ms"] is None:
            raise IncidentError("service has not recovered (no heartbeat since the incident); reset refused")
        c.execute("UPDATE incidents SET status='RESOLVED', resolved_at_ms=?, resolved_by=?, resolution_reason=?"
                  " WHERE incident_id=?", (at_ms, who, reason.strip(), incident_id))
        c.execute("UPDATE freezes SET released_at_ms=?, released_by=?, release_reason=? WHERE incident_id=?"
                  " AND released_at_ms IS NULL", (at_ms, who, reason.strip(), incident_id))
        store.journal(c, at_ms, "incident.reset", {"incident_id": incident_id, "by": who, "reason": reason.strip()})
        fan_out(store, c, sinks, event="incident.reset", incident_id=incident_id, target_role=None,
                body={"by": who, "reason": reason.strip()}, at_ms=at_ms)


def incidents(store: WatchdogStore, *, unresolved_only: bool = False) -> list[dict[str, Any]]:
    q = "SELECT * FROM incidents" + (" WHERE status!='RESOLVED'" if unresolved_only else "")
    return store.rows(q + " ORDER BY opened_at_ms")
