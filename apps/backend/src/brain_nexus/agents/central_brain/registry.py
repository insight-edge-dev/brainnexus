"""Agent, capability and workflow registries for the Central Brain (sandbox, pre-T00).

Source of truth: the pinned snapshot of ``TEAM_REQUIREMENTS_TREE_RC3.json`` (65 roles, 185
capabilities, 34 workflows, 504 role-capability-workflow mappings). The 65 roles are *registry data*
run by one shared engine (ADR-0005); no per-agent classes exist.

Status ladder (see ``AgentStatus``): every spec role is DEFINED; it is REGISTERED once the registry
validates; IMPLEMENTED when a sandbox handler exists for one of its capabilities; TESTED when that
handler declares acceptance tests in the backend suite; EXECUTABLE only when, in addition, the
sandbox execution policy authorizes the exact (role, capability) pair. Every reference manifest says
"registered design; disabled until tested", so nothing executes by default.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from brain_nexus.agents.central_brain import role_contracts
from brain_nexus.agents.central_brain.contracts import AgentStatus, AgentView, PolicyDecision
from brain_nexus.core.contracts import Decision


class RegistryValidationError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems[:10]) + (f" (+{len(problems) - 10} more)" if len(problems) > 10 else ""))
        self.problems = problems


@dataclass(frozen=True)
class AgentDef:
    id: str
    name: str
    department: str
    authority: str
    allowed_tools: tuple[str, ...]
    owned_capabilities: tuple[str, ...]
    dependencies: tuple[str, ...]
    workflow_references: tuple[str, ...]
    manifest_version: str | None
    execution_status: str | None
    owner: str | None = None
    test_references: tuple[str, ...] = ()
    contract: role_contracts.Contract | None = None  # what the role is for, gets and gives (Mission 45)


@dataclass(frozen=True)
class CapabilityDef:
    id: str
    name: str
    platform: str
    department: str
    owner_id: str
    priority: str


@dataclass(frozen=True)
class WorkflowStepDef:
    index: int
    owner_id: str
    output: str
    gate: str


@dataclass(frozen=True)
class WorkflowDef:
    id: str
    name: str
    trigger: str
    exceptions: str
    steps: tuple[WorkflowStepDef, ...]


@dataclass(frozen=True)
class Implementation:
    """A sandbox handler for one (role, capability). Inputs/outputs are validated by the engine."""

    role_id: str
    capability_id: str
    workflows: frozenset[str]
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    tools: frozenset[str]  # tools the handler uses; must be a subset of the role's allowlist
    handler: Callable[[Any, Any], Any]
    tests: tuple[str, ...]  # "<test module>::<test function>" in apps/backend tests
    version: str
    platforms: frozenset[str] = frozenset({"Cross-platform"})
    uses_provider: bool = True


@dataclass
class CentralRegistry:
    snapshot: dict[str, Any]
    implementations: Iterable[Implementation] = ()
    authorized: frozenset[tuple[str, str]] = frozenset()  # sandbox execution policy (role, capability)
    disabled_roles: frozenset[str] = frozenset()  # kill switch per role
    retired_roles: frozenset[str] = frozenset()  # Mission 45: read again before new work is planned (core.role_changes)
    agents: dict[str, AgentDef] = field(init=False)
    capabilities: dict[str, CapabilityDef] = field(init=False)
    workflows: dict[str, WorkflowDef] = field(init=False)
    mappings: frozenset[tuple[str, str, str]] = field(init=False)
    impls: dict[tuple[str, str], Implementation] = field(init=False)  # first declared variant per pair
    variants: dict[tuple[str, str, str], Implementation] = field(init=False)  # (role, capability, workflow)
    _groups: dict[tuple[str, str], list[Implementation]] = field(init=False, repr=False)
    _mapped: dict[tuple[str, str], list[str]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        s = self.snapshot
        problems: list[str] = []
        self.agents = {}
        for a in s.get("agents", []):
            if a["id"] in self.agents:
                problems.append(f"duplicate agent {a['id']}")
            self.agents[a["id"]] = AgentDef(
                a["id"], a["name"], a["department"], a["authority"], tuple(a["allowed_tools"]),
                tuple(a["owned_capabilities"]), tuple(a["dependencies"]), tuple(a["workflow_references"]),
                a.get("manifest_version"), a.get("execution_status"), a.get("reporting_to"),
                tuple(a.get("test_references") or ()), role_contracts.CONTRACTS.get(a["id"]))
            problems += role_contracts.problems(a["id"], owner=a.get("reporting_to"), authority=a["authority"],
                                                tests=tuple(a.get("test_references") or ()))
        self.capabilities = {}
        for c in s.get("capabilities", []):
            if c["id"] in self.capabilities:
                problems.append(f"duplicate capability {c['id']}")
            self.capabilities[c["id"]] = CapabilityDef(c["id"], c["name"], c["platform"], c["department"],
                                                       c["owner_id"], c["priority"])
        self.workflows = {}
        for w in s.get("workflows", []):
            if w["id"] in self.workflows:
                problems.append(f"duplicate workflow {w['id']}")
            steps = tuple(WorkflowStepDef(st["index"], st["owner_id"], st["output"], st["gate"]) for st in w["steps"])
            self.workflows[w["id"]] = WorkflowDef(w["id"], w["name"], w["trigger"], w["exceptions"], steps)
        self.mappings = frozenset((m["role"], m["capability"], m["workflow"]) for m in s.get("role_mappings", []))

        for a in self.agents.values():
            for dep in a.dependencies:
                if dep not in self.agents:
                    problems.append(f"{a.id}: unknown dependency {dep}")
            for cid in a.owned_capabilities:
                cap = self.capabilities.get(cid)
                if cap is None:
                    problems.append(f"{a.id}: owns unknown capability {cid}")
                elif cap.owner_id != a.id:
                    problems.append(f"{a.id}: owns {cid} but capability owner is {cap.owner_id}")
        for c in self.capabilities.values():
            if c.owner_id not in self.agents:
                problems.append(f"{c.id}: unknown owner {c.owner_id}")
        for w in self.workflows.values():
            for st in w.steps:
                if st.owner_id not in self.agents:
                    problems.append(f"{w.id} step {st.index}: unknown owner {st.owner_id}")
        for r, c, w in self.mappings:
            if r not in self.agents or c not in self.capabilities or w not in self.workflows:
                problems.append(f"mapping ({r},{c},{w}) references an unknown id")

        # One (role, capability) pair may have several implementations, one per workflow, when the
        # spec maps the same capability into workflows with different inputs (e.g. A28 C036 adapts a
        # W12 text message and a W10 static/carousel package). A workflow is never served by two.
        self.impls = {}
        self.variants = {}
        for impl in self.implementations:
            problems.extend(self._check_impl(impl))
            key = (impl.role_id, impl.capability_id)
            for w in sorted(impl.workflows):
                if (*key, w) in self.variants:
                    problems.append(f"duplicate implementation {key} for workflow {w}")
                self.variants[(*key, w)] = impl
            self.impls.setdefault(key, impl)
        # Mission 44: read-only indexes (nothing above changes after start; the lookups below ran over every mapping)
        self._groups = {}
        for (r, c, _w), impl in sorted(self.variants.items()):
            seen = self._groups.setdefault((r, c), [])
            if all(impl is not x for x in seen):
                seen.append(impl)
        self._mapped = {}
        for r, c, w in sorted(self.mappings):
            self._mapped.setdefault((r, w), []).append(c)
        for key in self.authorized:
            group = self._group(key)
            if not group:
                problems.append(f"policy authorizes {key} but no implementation exists")
            elif not all(i.tests for i in group):
                problems.append(f"policy authorizes {key} but an implementation declares no tests")
        if problems:
            raise RegistryValidationError(problems)

    def _check_impl(self, impl: Implementation) -> list[str]:
        out: list[str] = []
        a = self.agents.get(impl.role_id)
        if a is None:
            return [f"implementation for unknown role {impl.role_id}"]
        if impl.capability_id not in self.capabilities:
            return [f"implementation for unknown capability {impl.capability_id}"]
        # The V4 extension capabilities (V4C01-V4C30) name their owner only in the capability record
        # (``owner_id``); no agent's ``owned_capabilities`` lists them. Ownership is either, never neither.
        if (impl.capability_id not in a.owned_capabilities
                and self.capabilities[impl.capability_id].owner_id != impl.role_id):
            out.append(f"{impl.role_id} does not own {impl.capability_id}")
        extra = set(impl.tools) - set(a.allowed_tools)
        if extra:
            out.append(f"{impl.role_id}/{impl.capability_id}: tools outside the role allowlist {sorted(extra)}")
        if not impl.workflows:
            out.append(f"{impl.role_id}/{impl.capability_id}: no workflow declared")
        for w in impl.workflows:
            if (impl.role_id, impl.capability_id, w) not in self.mappings:
                out.append(f"{impl.role_id}/{impl.capability_id}: no spec mapping for workflow {w}")
        return out

    # ---- queries ------------------------------------------------------------------------------
    @property
    def sha256(self) -> str:
        return self.snapshot.get("_sha256", "0" * 64)

    def is_mapped(self, role_id: str, capability_id: str, workflow_id: str) -> bool:
        return (role_id, capability_id, workflow_id) in self.mappings

    def mapped_capabilities(self, role_id: str, workflow_id: str) -> list[str]:
        return list(self._mapped.get((role_id, workflow_id), ()))

    def _group(self, key: tuple[str, str]) -> list[Implementation]:
        return self._groups.get(key, [])

    def implementation(self, role_id: str, capability_id: str, workflow_id: str | None = None) -> Implementation | None:
        """The implementation declared for ``workflow_id``; without a workflow, the first declared one."""
        if workflow_id is not None:
            return self.variants.get((role_id, capability_id, workflow_id))
        return self.impls.get((role_id, capability_id))

    def declared_workflows(self, role_id: str, capability_id: str) -> tuple[str, ...]:
        return tuple(sorted(w for r, c, w in self.variants if (r, c) == (role_id, capability_id)))

    def _tested(self, key: tuple[str, str]) -> bool:
        group = self._group(key)
        return bool(group) and all(i.tests for i in group)

    def executable_pair(self, role_id: str, capability_id: str) -> bool:
        key = (role_id, capability_id)
        return key in self.authorized and self._tested(key) and role_id not in self.disabled_roles | self.retired_roles

    def agent_status(self, role_id: str) -> AgentStatus:
        if role_id not in self.agents:
            raise KeyError(role_id)
        keys = [k for k in self.impls if k[0] == role_id]
        if any(self.executable_pair(*k) for k in keys):
            return AgentStatus.EXECUTABLE
        if any(self._tested(k) for k in keys):
            return AgentStatus.TESTED
        if keys:
            return AgentStatus.IMPLEMENTED
        return AgentStatus.REGISTERED

    def view(self, role_id: str) -> AgentView:
        a = self.agents[role_id]
        impl = sorted(c for r, c in self.impls if r == role_id)
        return AgentView(
            role_id=a.id, name=a.name, department=a.department, authority=a.authority,
            allowed_tools=a.allowed_tools, owned_capabilities=a.owned_capabilities,
            manifest_version=a.manifest_version, spec_execution_status=a.execution_status,
            status=self.agent_status(role_id), implemented_capabilities=tuple(impl),
            executable_capabilities=tuple(c for c in impl if self.executable_pair(role_id, c)),
        )

    def counts(self) -> dict[str, int]:
        statuses = [self.agent_status(r) for r in self.agents]
        order = list(AgentStatus)

        def at_least(s: AgentStatus) -> int:
            return sum(1 for x in statuses if order.index(x) >= order.index(s))

        return {
            "defined": len(self.agents), "registered": at_least(AgentStatus.REGISTERED),
            "implemented": at_least(AgentStatus.IMPLEMENTED), "tested": at_least(AgentStatus.TESTED),
            "executable": at_least(AgentStatus.EXECUTABLE), "capabilities": len(self.capabilities),
            "workflows": len(self.workflows), "role_mappings": len(self.mappings),
            "implemented_capabilities": len(self.impls),
            "executable_capabilities": sum(1 for k in self.impls if self.executable_pair(*k)),
        }

    def authorize_step(self, role_id: str, capability_id: str | None, workflow_id: str) -> PolicyDecision:
        """Deterministic execution authorization for one plan step (never decided by an LLM)."""

        def deny(policy: str, reason: str) -> PolicyDecision:
            return PolicyDecision(decision=Decision.DENY, policy_id=policy, reason=reason,
                                  details={"role_id": role_id, "capability_id": capability_id,
                                           "workflow_id": workflow_id})

        if role_id not in self.agents:
            return deny("registry.unknown_role", "unknown receiver role")
        if workflow_id not in self.workflows:
            return deny("registry.unknown_workflow", "unknown workflow")
        if capability_id is None or capability_id not in self.capabilities:
            return deny("registry.unknown_capability", "capability missing or unknown")
        if not self.is_mapped(role_id, capability_id, workflow_id):
            return deny("registry.unmapped", "no exact role-capability-workflow mapping in the spec registry")
        if role_id in self.disabled_roles:
            return deny("policy.role_disabled", "role disabled by kill switch")
        if role_id in self.retired_roles:
            return deny("policy.role_retired", "this role is retired and gets no new work")
        if self.implementation(role_id, capability_id) is None:
            return deny("registry.not_implemented", "capability has no sandbox implementation")
        if self.implementation(role_id, capability_id, workflow_id) is None:
            return deny("registry.workflow_not_declared", "implementation is not declared for this workflow")
        if not self.executable_pair(role_id, capability_id):
            return deny("policy.not_authorized", "role/capability not authorized by the sandbox execution policy")
        return PolicyDecision(decision=Decision.ALLOW, policy_id="policy.sandbox_execution", reason="authorized",
                              details={"role_id": role_id, "capability_id": capability_id,
                                       "workflow_id": workflow_id})
