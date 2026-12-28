"""``/sandbox/v1/platform/incidents``: acknowledge an incident of the watchdog (Mission 45; beyond RC4, PROPOSED).

Platform administrators only. The incident is read from the watchdog's own file at that moment, so nobody can acknowledge
one that does not exist or is closed. The file itself is never written (``core.incident_ack``).
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.clients import ClientError, require_platform_admin
from brain_nexus.core.incident_ack import IncidentAcks
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call
from brain_nexus.sandbox.watchdog_router import WATCHDOG_ENV, read_watchdog_state


class IncidentAckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    incident_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,119}$")
    reason: str = Field(min_length=5, max_length=500)


class IncidentAckOut(BaseModel):
    incident_id: str
    service_id: str
    kind: str
    opened_at: str
    service_recovered: bool = Field(description="whether the service was working again when it was acknowledged")
    reason: str
    acknowledged_by: str
    acknowledged_at: str


class IncidentAckList(BaseModel):
    items: list[IncidentAckOut]


def build_incident_ack_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/platform/incidents", tags=["platform"], responses=STANDARD_ERRORS)
    store = IncidentAcks(svc.db, svc.settings)

    @r.get("/acknowledgements", response_model=IncidentAckList)
    def acknowledgements(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.list, svc.principal(authorization))

    @r.post("/acknowledgements", response_model=IncidentAckList, status_code=201)
    def acknowledge(body: IncidentAckIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        def act() -> dict[str, Any]:
            p = svc.principal(authorization)
            require_platform_admin(p)
            now = read_watchdog_state(os.environ.get(WATCHDOG_ENV))
            if now["status"] in ("MISSING", "INVALID"):
                raise ClientError(503, "WATCHDOG_STATE_UNAVAILABLE", "the watchdog's incidents cannot be read right now")
            found = next((i for i in now["open_incidents"] if i["incident_id"] == body.incident_id), None)
            if found is None:
                raise ClientError(404, "NOT_FOUND", "this incident is not open")
            return store.acknowledge(p, found, body.reason)

        return _call(act)

    return r


__all__ = ["build_incident_ack_router"]
