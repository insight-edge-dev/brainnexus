"""How the work is organised, for people (Mission 45, UI contract "Agents & work"; read only).

Every workflow with its steps, every agent with the agents it waits for, every ability with its owner and version, every
tool with who may use it. The state of each comes from ``execution_audit`` (what the planner really reaches), never from a
typed list, and the use from the stored runs of one brand. A refused tool is read from the failure the engine recorded.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import content_parts, execution_audit, role_contracts, supporting_requests
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.core.clients import row

STATE = {"EXECUTABLE": ("works", "Works"),
         "PROPOSED_ONLY": ("proposal", "Built, waits for a decision to use it"),
         "BLOCKED_BY_POLICY": ("stopped", "Stops before publication, which is switched off"),
         "DISABLED_BY_SCOPE": ("out_of_scope", "The platform is not in use"),
         "NO_PATH": ("not_built", "Not built yet")}
USE = text("SELECT s ->> 'role_id' AS role_id, s ->> 'capability_id' AS capability_id, count(*) AS runs, max(e.updated_at) AS last_at FROM brain_executions e,"
           " jsonb_array_elements(CASE WHEN jsonb_typeof(e.steps) = 'array' THEN e.steps ELSE '[]'::jsonb END) s WHERE e.tenant_id = :t AND e.brand_id = :b"
           " AND s ->> 'status' = 'COMPLETED' GROUP BY 1, 2")
RUNS = text("SELECT spec_workflow_id AS id, count(*) AS runs, max(updated_at) AS last_at FROM brain_executions WHERE tenant_id = :t AND brand_id = :b"
            " AND spec_workflow_id IS NOT NULL GROUP BY 1")
REFUSED = text("SELECT execution_id, spec_workflow_id AS workflow_id, failure ->> 'message' AS message, updated_at AS at FROM brain_executions WHERE tenant_id = :t"
               " AND brand_id = :b AND failure ->> 'failure_class' = 'TOOL_DENIED' ORDER BY updated_at DESC LIMIT 50")


def _state(found: tuple[str, str] | dict[str, Any]) -> dict[str, str]:
    key = found["state"] if isinstance(found, dict) else found[0]
    return dict(zip(("state", "state_text"), STATE[key], strict=True))


def _used(r: dict[str, Any] | None) -> dict[str, Any]:
    return {"runs": (r or {}).get("runs") or 0, "last_at": (r or {}).get("last_at")}


def _add(a: dict[str, Any] | None, b: dict[str, Any]) -> dict[str, Any]:
    if a is None:
        return {"runs": b["runs"], "last_at": b["last_at"]}
    return {"runs": a["runs"] + b["runs"], "last_at": max(a["last_at"], b["last_at"])}


def _flows(own: list[str], advises: list[str], retired: bool = False) -> str:
    """Whether a workflow uses this role, in one sentence. A role without a step is not made to look used."""
    if retired:
        return "Retired. It gets no new work until an administrator puts it back."
    if own:
        return "Has a step of its own in the workflows below."
    if advises:
        return "Used by no workflow. A person can ask it for advice on a finished run; its answer changes nothing by itself."
    return "Used by no workflow."


def view(db: Any, registry: CentralRegistry, tenant: str, brand: str) -> dict[str, Any]:
    found, steps = execution_audit.audit(registry), execution_audit.workflow_steps(registry)
    with db.scoped(tenant, brand) as conn:
        one = {"t": tenant, "b": brand}
        pairs = [row(r) for r in conn.execute(USE, one).mappings()]
        runs = {r["id"]: row(r) for r in conn.execute(RUNS, one).mappings()}
        refused = [row(r) for r in conn.execute(REFUSED, one).mappings()]
    by_role: dict[str, Any] = {}
    by_cap: dict[str, Any] = {}
    for p in pairs:
        by_role[p["role_id"]] = _add(by_role.get(p["role_id"]), p)
        by_cap[p["capability_id"]] = _add(by_cap.get(p["capability_id"]), p)
    name = {a.id: a.name for a in registry.agents.values()}
    impls: dict[str, list[Any]] = {}
    for (_r, c, _w), i in sorted(registry.variants.items()):
        seen = impls.setdefault(c, [])
        if all(i is not x for x in seen):
            seen.append(i)
    in_flow: dict[str, set[str]] = {}
    of_role: dict[str, set[str]] = {}
    for r, c, w in registry.mappings:
        in_flow.setdefault(c, set()).add(w)
        of_role.setdefault(r, set()).add(w)
    waited_by: dict[str, list[str]] = {}
    for a in registry.agents.values():
        for d in a.dependencies:
            waited_by.setdefault(d, []).append(a.id)
    own: dict[str, set[str]] = {}
    for w in registry.workflows.values():
        for s in w.steps:
            own.setdefault(s.owner_id, set()).add(w.id)
    advises: dict[str, set[str]] = {}
    for (r, c, wid) in supporting_requests.on_request() if supporting_requests.available() else ():
        if registry.authorize_step(r, c, wid).decision.value == "ALLOW":
            advises.setdefault(r, set()).add(wid)
    workflows = [{"id": w.id, "name": w.name, "starts_when": w.trigger, "when_it_fails": w.exceptions, **_state(found["workflows"][w.id]), **_used(runs.get(w.id)),
                  "steps_that_work": found["workflows"][w.id]["executable_steps"],
                  "steps": [{"place": s.index, "agent_id": s.owner_id, "agent": name[s.owner_id], "result": s.output, "condition": s.gate,
                             **_state(steps[w.id][s.index])} for s in w.steps]} for w in registry.workflows.values()]
    agents = [{"id": a.id, "name": a.name, "department": a.department, "may_decide": a.authority, "tools": sorted(a.allowed_tools),
               "waits_for": sorted(a.dependencies), "waited_for_by": sorted(waited_by.get(a.id, [])), "abilities": sorted(
                   {*a.owned_capabilities, *(c.id for c in registry.capabilities.values() if c.owner_id == a.id)}), "workflows": sorted(of_role.get(a.id, ())),
               "mission": a.contract.mission, "gets": list(a.contract.gets), "gives": list(a.contract.gives), "in_charge": a.owner,
               "tests": len(a.test_references), "group": role_contracts.group(a.id), "own_steps_in": sorted(own.get(a.id, ())),
               "advises_in": sorted(advises.get(a.id, ())), "used_text": _flows(sorted(own.get(a.id, ())), sorted(advises.get(a.id, ())), a.id in registry.retired_roles),
               **_state(found["agents"][a.id]), **_used(by_role.get(a.id))} for a in registry.agents.values()]
    abilities = [{"id": c.id, "name": c.name, "platform": c.platform, "department": c.department, "agent_id": c.owner_id, "agent": name[c.owner_id],
                  "priority": c.priority, "workflows": sorted(in_flow.get(c.id, ())), "tools": sorted({t for i in impls.get(c.id, []) for t in i.tools}),
                  "versions": sorted({i.version for i in impls.get(c.id, [])}), "tests": len({t for i in impls.get(c.id, []) for t in i.tests}),
                  "asks_a_model": any(i.uses_provider for i in impls.get(c.id, [])), "formats": content_parts.formats(c.id),
                  "figures": content_parts.figures(c.id), "checked_by": content_parts.checkers(waited_by.get(c.owner_id, [])), **_state(found["capabilities"][c.id]), **_used(by_cap.get(c.id))}
                 for c in registry.capabilities.values()]
    tools = [{"name": t, "agents": sorted(a["name"] for a in agents if t in a["tools"]), "used_by": sorted(c["name"] for c in abilities if t in c["tools"])}
             for t in sorted({t for a in agents for t in a["tools"]})]
    return {"brand_id": brand, "version": registry.sha256, "workflows": workflows, "agents": agents, "abilities": abilities, "tools": tools,
            "formats": [{"key": k, "platform": p, "name": n} for k, (p, n) in content_parts.FORMATS.items()],
            "refused_tools": refused}
