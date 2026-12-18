"""Notification fan-out behind one interface — MOCK SINKS ONLY.

Real automated channels (email, SMS, WhatsApp, Slack, webhooks, paging) are HELD (B-13,
COMMUNICATION_STATUS.md): any such sink configuration is refused when the watchdog starts. A mock sink
writes a local receipt marked ``synthetic: true``; it proves the fan-out path, not independent
notification receipt. That proof stays HELD, and gates reject these receipts as evidence.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from brain_nexus.analytics.watchdog.store import WatchdogStore

REAL_SINK_KINDS = {"email", "smtp", "sms", "whatsapp", "slack", "teams", "telegram", "webhook", "pagerduty",
                   "opsgenie", "push", "voice", "discord"}
SECRET_LIKE_KEYS = {"url", "webhook", "token", "api_key", "password", "secret", "dsn", "phone", "address", "to"}


class RealSinkRefused(ValueError):
    pass


class Sink(Protocol):
    name: str

    def send(self, store: WatchdogStore, conn: Any, *, event: str, incident_id: str | None, target_role: str | None,
             body: dict[str, Any], at_ms: int) -> dict[str, Any]: ...


@dataclass(frozen=True)
class MockSink:
    name: str

    def send(self, store: WatchdogStore, conn: Any, *, event: str, incident_id: str | None, target_role: str | None,
             body: dict[str, Any], at_ms: int) -> dict[str, Any]:
        receipt = {"receipt_id": f"MOCK-{uuid.uuid4()}", "sink": f"mock:{self.name}", "event": event,
                   "incident_id": incident_id, "target_role": target_role, "at_ms": at_ms, "delivered_externally": False,
                   "synthetic": True, "evidence_status": "SYNTHETIC_NOT_EVIDENCE",
                   "note": "local mock sink; independent notification receipt HELD (B-13)", "body": body}
        conn.execute("INSERT INTO notifications (incident_id, sink, event, target_role, at_ms, receipt)"
                     " VALUES (?,?,?,?,?,?)", (incident_id, receipt["sink"], event, target_role, at_ms,
                                               json.dumps(receipt, sort_keys=True)))
        return receipt


def build_sinks(configs: list[dict[str, Any]]) -> list[Sink]:
    if not configs:
        raise RealSinkRefused("at least one (mock) sink is required so incidents are never silent")
    sinks: list[Sink] = []
    for cfg in configs:
        kind = str(cfg.get("kind", "")).lower()
        if kind != "mock":
            raise RealSinkRefused(f"sink kind {kind!r} refused: only mock sinks are allowed (real channels HELD, B-13)")
        extra = {k.lower() for k in cfg} - {"kind", "name"}
        if extra & SECRET_LIKE_KEYS or extra:
            raise RealSinkRefused(f"mock sink takes only kind and name; refused keys: {sorted(extra)}")
        sinks.append(MockSink(name=str(cfg.get("name") or "local")))
    return sinks


def fan_out(store: WatchdogStore, conn: Any, sinks: list[Sink], *, event: str, incident_id: str | None,
            target_role: str | None, body: dict[str, Any], at_ms: int) -> list[dict[str, Any]]:
    return [s.send(store, conn, event=event, incident_id=incident_id, target_role=target_role, body=body,
                   at_ms=at_ms) for s in sinks]


def receipts(store: WatchdogStore, incident_id: str | None = None) -> list[dict[str, Any]]:
    q, args = "SELECT receipt FROM notifications", ()
    if incident_id:
        q, args = q + " WHERE incident_id=?", (incident_id,)
    return [json.loads(r["receipt"]) for r in store.rows(q + " ORDER BY seq", args)]
