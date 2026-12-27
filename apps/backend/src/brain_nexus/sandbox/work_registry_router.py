"""``GET /sandbox/v1/work-registry``: workflows, agents, abilities and tools with their state and dependencies, and
``/work-registry/engines``: what each engine really delivered for one brand (Mission 45).

Internal people only. A Super Admin names the client whose use of each part is counted. Read only: nothing is switched on here.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from brain_nexus.core import role_changes
from brain_nexus.core.access_scope import READING
from brain_nexus.core.authz import AuthError, is_client
from brain_nexus.core.client_read import client_scope, for_client, is_reader, is_whole_client
from brain_nexus.core.clients import ClientError, is_platform_admin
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
    mission: str
    gets: list[str]
    gives: list[str]
    in_charge: str
    tests: int
    group: Literal["approved", "added"]
    own_steps_in: list[str]
    advises_in: list[str]
    used_text: str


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


class _Change(BaseModel):
    id: str
    setting: Literal["narration", "speech_model", "pictures", "broll"]
    from_value: str
    to_value: str
    saving_pct: int = Field(description="how much less one order (of a moving scene: one second) cost, in percent")


class EngineOption(_Change):
    """A cheaper engine for work the brand may choose the engine of, by real orders and the decisions of people."""
    state: Literal["ready", "not_open", "fewer_approved"]
    per: Literal["order", "second"] = Field(description="what the two charges below are for")
    charged_before_microcredits: int
    charged_after_microcredits: int
    approved_before_pct: int
    approved_after_pct: int
    reviewed_before: int
    reviewed_after: int


class TakenBack(BaseModel):
    by: str
    reason: str
    at: str


class EngineChange(_Change):
    execution_id: str
    applied: bool
    why: str
    own_before: str | None = None
    at: str
    taken_back: TakenBack | None = None
    can_go_back: bool = Field(description="this change is the last one and still in force")


class EngineResults(BaseModel):
    brand_id: str
    enough: int
    lines: list[EngineLine]
    options: list[EngineOption]
    changes: list[EngineChange]


class EngineBackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str = Field(min_length=1, max_length=128)
    execution_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    reason: str = Field(min_length=5, max_length=500)


class ResourceTotal(BaseModel):
    """Null: nothing was measured. It never stands for zero."""
    steps: int
    measured: int
    not_measured: int
    cpu_ms: float | None = Field(description="time the processor worked on the measured steps")
    most_cpu_ms: float | None = Field(description="the most one step used")
    memory_mb: float | None = Field(description="the most the whole worker held when a measured step ended; an upper limit, not a share")


class RoleResources(ResourceTotal):
    id: str
    name: str


class ClientResources(ResourceTotal):
    brands: int = Field(description="brands with a step in this period")


class ResourceUse(BaseModel):
    brand_id: str
    hours: int
    roles: list[RoleResources]
    without_role: ResourceTotal
    brand: ResourceTotal
    client: ClientResources | None = Field(description="null: the reader does not see every brand of the client")
    resting: list[str] = Field(description="roles without a step in this period")


def build_work_registry_router(svc: Any) -> APIRouter:
    from brain_nexus.agents.central_brain import work_registry
    from brain_nexus.core import engine_change, engine_results, resource_use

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
        tenant = scoped(authorization, brand_id)
        role_changes.apply(svc.db, svc.brain.registry)
        return work_registry.view(svc.db, svc.brain.registry, tenant, brand_id)

    @r.get("/work-registry/engines", response_model=EngineResults, dependencies=[Depends(client_scope)])
    def engines(brand_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """What each engine delivered, how long it took, what it charged and what people decided about its pieces."""
        return engine_view(scoped(authorization, brand_id), brand_id)

    def engine_view(tenant: str, brand: str) -> dict[str, Any]:
        with svc.db.scoped(tenant, brand) as conn:
            return {**engine_results.view(svc.db, tenant, brand), **engine_change.view(conn, tenant, brand)}

    @r.post("/work-registry/engines/back", response_model=EngineResults)
    def engine_back(body: EngineBackIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """The brand goes back to the engine it had before an approved change. For an administrator of the client, with a reason."""
        tenant = scoped(authorization, body.brand_id)
        try:
            engine_change.back(svc.db, svc.settings, svc.brain.store, svc.principal(authorization), tenant, body.brand_id, body.execution_id, body.reason.strip())
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        return engine_view(tenant, body.brand_id)

    @r.get("/work-registry/resources", response_model=ResourceUse, dependencies=[Depends(client_scope)])
    def resources(brand_id: str, hours: Annotated[Literal[24, 168, 720], BeforeValidator(int)] = 24,
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Processor and memory each role really used for the brand; the total of the client for people who see all of it."""
        tenant, p = scoped(authorization, brand_id), svc.principal(authorization)
        return resource_use.view(svc.db, {a.id: a.name for a in svc.brain.registry.agents.values()}, tenant, brand_id, hours,
                                 whole_client=is_platform_admin(p) or is_reader(p) or (is_whole_client(p) and READING.get() is None))

    return r


__all__ = ["build_work_registry_router"]
