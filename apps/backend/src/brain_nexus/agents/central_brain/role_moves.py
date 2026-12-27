"""What still depends on a role, and whether another role could take its work over (Mission 45, TR07-05; sandbox, pre-T00).

Everything here is worked out from the registry that is running, never from a typed list. ``dependents`` names the work the program still
gives to a role; while there is any, the role stays. ``moved`` builds the registry in which that work belongs to another role and lets the
registry check itself: a tool the other role may not use, or a double claim, is a reason against the move. Nothing here changes the
registry in use: the work moves with a new version of the program.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import replace
from typing import Any

from brain_nexus.agents.central_brain.registry import CentralRegistry, RegistryValidationError

RELEASE = "release"  # only a new version of the program moves this work


def _level(authority: str) -> int:
    """What a role may decide, as a number. A checking role stands outside the ladder and is never swapped for one inside it."""
    head = authority[:2]
    return int(head[1]) if head[0] == "L" and head[1:].isdigit() else -1


def _item(kind: str, count: int, text: str, which: list[str]) -> dict[str, Any]:
    return {"kind": kind, "count": count, "text": text, "which": which, "moved_by": RELEASE}


def dependents(reg: CentralRegistry, role: str) -> list[dict[str, Any]]:
    """The work the running program gives to ``role``. Empty: nothing waits for it and nothing is done by it."""
    steps = [f"{w.name}, step {s.index}" for w in reg.workflows.values() for s in w.steps if s.owner_id == role]
    done = sorted({c for r, c, _w in reg.variants if r == role})
    owns = sorted({c.id for c in reg.capabilities.values() if c.owner_id == role} - set(done))
    waits = [a.name for a in reg.agents.values() if role in a.dependencies and a.id != role]
    leads = [a.name for a in reg.agents.values() if a.owner == role and a.id != role]
    name = lambda ids: [reg.capabilities[c].name for c in ids]  # noqa: E731
    return [x for x in (
        _item("steps", len(steps), "steps of workflows are done by this role", steps),
        _item("abilities", len(done), "abilities run under this role", name(done)),
        _item("duties", len(owns), "abilities belong to this role and are not built yet", name(owns)),
        _item("waited_for", len(waits), "roles wait for its results", waits),
        _item("in_charge", len(leads), "roles report to it", leads)) if x["count"]]


def moved(reg: CentralRegistry, role: str, to: str) -> CentralRegistry:
    """The same registry with the work of ``role`` given to ``to``. Raises ``RegistryValidationError`` with every reason against it."""
    s = copy.deepcopy({k: v for k, v in reg.snapshot.items() if k != "_sha256"})
    at = lambda r: to if r == role else r  # noqa: E731
    for a in s["agents"]:
        a["dependencies"] = [] if a["id"] == role else list(dict.fromkeys(at(d) for d in a["dependencies"] if at(d) != a["id"]))
        if a.get("reporting_to") == role:
            a["reporting_to"] = reg.agents[role].owner if a["id"] == to else to
    by_id = {a["id"]: a for a in s["agents"]}
    by_id[to]["owned_capabilities"] = [*by_id[to]["owned_capabilities"], *by_id[role]["owned_capabilities"]]
    by_id[role]["owned_capabilities"] = []
    for c in s["capabilities"]:
        c["owner_id"] = at(c["owner_id"])
    for w in s["workflows"]:
        for st in w["steps"]:
            st["owner_id"] = at(st["owner_id"])
    s["role_mappings"] = [{**m, "role": at(m["role"])} for m in s["role_mappings"]]
    s["_sha256"] = hashlib.sha256(json.dumps(s, sort_keys=True, default=str).encode()).hexdigest()
    return CentralRegistry(s, [replace(i, role_id=at(i.role_id)) for i in reg.implementations],
                           frozenset((at(r), c) for r, c in reg.authorized), frozenset(at(r) for r in reg.disabled_roles))


def misfits(reg: CentralRegistry, role: str, to: str) -> list[str]:
    """Why ``to`` could not take over what ``role`` still does. Empty when nothing is left to take over."""
    if not dependents(reg, role):
        return []
    a, b = reg.agents[role], reg.agents[to]
    out = []
    if _level(b.authority) < _level(a.authority) or (_level(a.authority) < 0) != (_level(b.authority) < 0):
        out.append(f"{b.name} may not decide what {a.name} decides")
    lacks = sorted({t for (r, _c, _w), i in reg.variants.items() if r == role for t in i.tools} - set(b.allowed_tools))
    if lacks:
        out.append(f"{b.name} may not use these tools: {', '.join(lacks)}")
    try:
        moved(reg, role, to)
    except RegistryValidationError as e:
        if not lacks:
            out.append("the list of roles would no longer be complete: " + "; ".join(e.problems[:3]))
    return out


__all__ = ["RELEASE", "dependents", "misfits", "moved"]
