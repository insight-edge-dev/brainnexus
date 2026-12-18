"""Scope freeze: an open incident freezes its scope (publish, schedule, approval decisions on pending items).

``check`` is deterministic code, never an LLM. Release happens only through ``incident.reset`` by a named
human after the service has recovered. Wiring this check into the publish gateway and the approvals
service is a later step that needs the publishing owner (T22 pack: coordinate; PENDING). Until then this
module is the decision function those consumers will call, and tests prove its denials.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from brain_nexus.analytics.watchdog.store import WatchdogStore

FROZEN_ACTIONS = ("publish", "schedule", "approval_decision")


@dataclass(frozen=True)
class FreezeDecision:
    allowed: bool
    reason: str
    incident_ids: tuple[str, ...] = ()


def covers(freeze_scope: str, target_scope: str) -> bool:
    return freeze_scope == "global" or target_scope == freeze_scope or target_scope.startswith(freeze_scope + "/")


def open_freeze(store: WatchdogStore, conn: Any, *, scope: str, incident_id: str, at_ms: int) -> str:
    fid = str(uuid.uuid4())
    conn.execute("INSERT INTO freezes (freeze_id, scope, incident_id, actions, frozen_at_ms) VALUES (?,?,?,?,?)",
                 (fid, scope, incident_id, json.dumps(list(FROZEN_ACTIONS)), at_ms))
    store.journal(conn, at_ms, "freeze.opened", {"freeze_id": fid, "scope": scope, "incident_id": incident_id,
                                                 "actions": list(FROZEN_ACTIONS)})
    return fid


def active(store: WatchdogStore, target_scope: str | None = None) -> list[dict[str, Any]]:
    rows = store.rows("SELECT * FROM freezes WHERE released_at_ms IS NULL ORDER BY frozen_at_ms")
    for r in rows:
        r["actions"] = json.loads(r["actions"])
    return [r for r in rows if target_scope is None or covers(r["scope"], target_scope)]


def check(store: WatchdogStore, target_scope: str, action: str) -> FreezeDecision:
    """Fail closed: an unknown action inside a frozen scope is denied too."""
    hits = active(store, target_scope)
    if not hits:
        return FreezeDecision(True, "no active freeze")
    if action not in FROZEN_ACTIONS and all(action not in h["actions"] for h in hits):
        return FreezeDecision(False, f"scope frozen; unknown action {action!r} denied (fail closed)",
                              tuple(h["incident_id"] for h in hits))
    return FreezeDecision(False, f"scope {target_scope!r} frozen by open incident(s); {action} denied",
                          tuple(h["incident_id"] for h in hits))
