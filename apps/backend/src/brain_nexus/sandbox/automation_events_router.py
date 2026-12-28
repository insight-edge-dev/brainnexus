"""Mission 43 (OP-12; PROPOSED beyond RC4; sandbox, pre-T00): events that start automations.

``POST /sandbox/v1/automation-events/research``: an internal author starts the brand's automations that listen for new
research. The knowledge collection schedules raise the same event themselves (``workflows/knowledge_schedules.py``).
Accepting a content request is ``AutomationStore.queue_requested_run``; the request record is not kept here.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header
from pydantic import Field

from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.intelligence_ops_router import _In, _Out, guarded


class ResearchEventIn(_In):
    brand_id: str = Field(max_length=128)
    reference: str = Field(min_length=3, max_length=100, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")


class EventRun(_Out):
    run_id: str
    automation_id: str
    brand_id: str
    status: str
    created: bool
    temporal_workflow_id: str | None = None


class EventRefusal(_Out):
    automation_id: str
    brand_id: str
    reason: str


class AutomationEventOut(_Out):
    event: str
    reference: str
    listeners: int
    runs: list[EventRun]
    refused: list[EventRefusal]


def build_automation_events_router(svc: Any) -> APIRouter:
    from brain_nexus.core.clients import target_tenant
    from brain_nexus.workflows.automation import events as EV
    from brain_nexus.workflows.automation.runs import start_run_workflow
    from brain_nexus.workflows.automation.store import AutomationStore

    r = APIRouter(tags=["automation-studio"], responses=STANDARD_ERRORS)
    autos = AutomationStore(svc.db, svc.settings)

    @r.post("/sandbox/v1/automation-events/research", response_model=AutomationEventOut)
    def automation_research_event(body: ResearchEventIn, tenant_id: str | None = None,
                                  authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        tid = guarded(target_tenant, p, tenant_id)
        guarded(autos._author, p, tid, body.brand_id)
        out = guarded(EV.queue_event, autos, tid, "research_opportunity", f"manual:{body.reference}", brand=body.brand_id)
        for x in out["runs"]:
            x["temporal_workflow_id"] = start_run_workflow(tid, x["run_id"]) if x["status"] == "queued" else None
        return out

    return r


__all__ = ["build_automation_events_router"]
