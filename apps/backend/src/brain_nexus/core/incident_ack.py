"""Seen incidents of the independent watchdog (Mission 45; beyond RC4, PROPOSED; sandbox, pre-T00). Migration 0063.

A platform administrator records that they saw an incident, and why it needs no action now. That is all it does: the
watchdog is a separate process whose file the API can only read (``sandbox.watchdog_router``), so its incident and its
warning stay open there until a named person closes them with its own command, after the service has recovered. Nothing in
the application waits for either. Rows are append-only, one per incident, with an audit record in the operator's chain.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, claim, operator_tenant, require_platform_admin, row

COLS = "incident_id, service_id, kind, opened_at, service_recovered, reason, acknowledged_by, acknowledged_at"


class IncidentAcks:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    @staticmethod
    def _items(conn: Connection) -> list[dict[str, Any]]:
        return [row(r) for r in conn.execute(text(f"SELECT {COLS} FROM incident_acknowledgements WHERE tenant_id=:t"
                                                  " ORDER BY acknowledged_at DESC LIMIT 200"),
                                             {"t": operator_tenant()}).mappings()]

    def list(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            return {"items": self._items(conn)}

    def acknowledge(self, p: Principal, incident: dict[str, Any], reason: str) -> dict[str, Any]:
        """``incident``: the open incident as the watchdog's file reports it now, never as a browser sent it."""
        require_platform_admin(p)
        why = (reason or "").strip()
        if len(why) < 5:
            raise ClientError(422, "VALIDATION_FAILED", "a reason of at least 5 characters is required")
        store = ClientStore(self.db, self.settings)
        store.ensure_operator()
        op = operator_tenant()
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            try:
                with conn.begin_nested():
                    conn.execute(text(
                        f"INSERT INTO incident_acknowledgements (tenant_id, {COLS.rpartition(',')[0]}) VALUES (:t, :i, :s,"
                        " :k, :o, :r, :why, :by)"),
                        {"t": op, "i": incident["incident_id"], "s": incident["service_id"], "k": incident["kind"],
                         "o": datetime.fromisoformat(incident["opened_at"].replace("Z", "+00:00")),
                         "r": incident["service_recovered"], "why": why, "by": p.actor_id})
            except IntegrityError:
                raise ClientError(409, "ALREADY_ACKNOWLEDGED", "somebody acknowledged this incident already") from None
            store._audit(conn, op, p.actor_id, "platform.incident_acknowledged", incident["incident_id"],
                         {k: incident[k] for k in ("incident_id", "service_id", "kind", "opened_at", "service_recovered")}
                         | {"reason": why})
            return {"items": self._items(conn)}


__all__ = ["IncidentAcks"]
