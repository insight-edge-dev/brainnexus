"""Detection: absent initial heartbeat and stale heartbeat. Pure decision from the registry + heartbeat
times and an injected clock; opening incidents is delegated to ``incident.open_or_suppress``."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from brain_nexus.analytics.watchdog import heartbeat, incident, registry
from brain_nexus.analytics.watchdog.notify import Sink
from brain_nexus.analytics.watchdog.store import WatchdogStore

ABSENT_INITIAL = "ABSENT_INITIAL_HEARTBEAT"
STALE = "STALE_HEARTBEAT"


@dataclass(frozen=True)
class Finding:
    service_id: str
    kind: str
    last_heartbeat_ms: int | None
    deadline_ms: int


def assess(service: dict[str, Any], last_ms: int | None, now_ms: int) -> Finding | None:
    window = (service["cadence_s"] + service["grace_s"]) * 1000
    if last_ms is None:
        deadline = service["start_time_ms"] + window
        return Finding(service["service_id"], ABSENT_INITIAL, None, deadline) if now_ms > deadline else None
    deadline = last_ms + window
    return Finding(service["service_id"], STALE, last_ms, deadline) if now_ms > deadline else None


def evaluate(store: WatchdogStore, sinks: list[Sink], now_ms: int) -> list[dict[str, Any]]:
    out = []
    for svc in registry.services(store):
        f = assess(svc, heartbeat.last_heartbeat_ms(store, svc["service_id"]), now_ms)
        if f is None:
            continue
        opened, iid = incident.open_or_suppress(
            store, sinks, service=svc, kind=f.kind, at_ms=now_ms,
            detail={"last_heartbeat_ms": f.last_heartbeat_ms, "deadline_ms": f.deadline_ms,
                    "cadence_s": svc["cadence_s"], "grace_s": svc["grace_s"]})
        out.append({"service_id": f.service_id, "kind": f.kind, "incident_id": iid, "opened": opened})
    return out
