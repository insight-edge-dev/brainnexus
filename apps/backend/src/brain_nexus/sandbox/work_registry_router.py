"""``GET /sandbox/v1/work-registry``: workflows, agents, abilities and tools with their state and dependencies, and
``/work-registry/engines``: what each engine really delivered for one brand (Mission 45).

Internal people only. A Super Admin names the client whose use of each part is counted. Read only: nothing is switched on here.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel

from brain_nexus.core.authz import AuthError, is_client
from brain_nexus.core.client_read import client_scope, for_client
from brain_nexus.core.clients import ClientError
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.service import SandboxError

State = Literal["works", "proposal", "stopped", "out_of_scope", "not_built"]


class _Part(BaseModel):
    id: str
    name: str
    state: State
    state_text: str
    runs: int
    last_at: str | None = None


class WorkStep(BaseModel):
    place: int
    agent_id: str
    agent: str
    result: str
    condition: str
    state: State
    state_text: str


class WorkFlow(_Part):
    starts_when: str
    when_it_fails: str
    steps_that_work: int
    steps: list[WorkStep]


class WorkAgent(_Part):
    department: str
    may_decide: str
    tools: list[str]
    waits_for: list[str]
    waited_for_by: list[str]
    abilities: list[str]
    workflows: list[str]


class WorkAbility(_Part):
    platform: str
    department: str
    agent_id: str
    agent: str
    priority: str
    workflows: list[str]
    tools: list[str]
    versions: list[str]
    tests: int
    asks_a_model: bool


class WorkTool(BaseModel):
    name: str
    agents: list[str]
    used_by: list[str]


class ToolRefusal(BaseModel):
    execution_id: str
    workflow_id: str | None = None
    message: str | None = None
    at: str


class WorkRegistry(BaseModel):
    brand_id: str
    version: str
    workflows: list[WorkFlow]
    agents: list[WorkAgent]
    abilities: list[WorkAbility]
    tools: list[WorkTool]
    refused_tools: list[ToolRefusal]


class EngineLine(BaseModel):
    provider_id: str
    model_id: str | None = None
    operation: str
    practice: bool
    orders: int
    delivered: int
    failed: int
    unclear: int
    usual_ms: int | None = None
    charged_microcredits: int | None = None
    charged_per_order_microcredits: int | None = None
    pieces: int
    reviewed: int
    approved: int
    sent_back: int
    rejected: int
    comparable: bool
    note: str
    first_at: str
    last_at: str


class EngineResults(BaseModel):
    brand_id: str
    enough: int
    lines: list[EngineLine]


def build_work_registry_router(svc: Any) -> APIRouter:
    from brain_nexus.agents.central_brain import work_registry
    from brain_nexus.core import engine_results

    r = APIRouter(prefix="/sandbox/v1", tags=["intelligence"], responses=STANDARD_ERRORS)

    def scoped(authorization: str | None, brand_id: str) -> str:
        """The client whose brand is read; refuses clients and other brands."""
        try:
            p = for_client(svc.db, svc.principal(authorization), None, brand_id)
            if is_client(p):
                raise SandboxError(403, "FORBIDDEN", "only the team of Brain Nexus sees how the agents work")
            if p.scope.brand_id != brand_id:
                raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
            return p.scope.tenant_id
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        except AuthError as e:
            raise SandboxError({"NOT_FOUND": 404}.get(e.code.value, 403), e.code.value, e.message) from None

    @r.get("/work-registry", response_model=WorkRegistry, dependencies=[Depends(client_scope)])
    def registry(brand_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return work_registry.view(svc.db, svc.brain.registry, scoped(authorization, brand_id), brand_id)

    @r.get("/work-registry/engines", response_model=EngineResults, dependencies=[Depends(client_scope)])
    def engines(brand_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """What each engine delivered, how long it took, what it charged and what people decided about its pieces."""
        return engine_results.view(svc.db, scoped(authorization, brand_id), brand_id)

    return r


__all__ = ["build_work_registry_router"]
