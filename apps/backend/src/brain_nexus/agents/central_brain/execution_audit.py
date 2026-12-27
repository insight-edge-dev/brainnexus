"""Mission 43: for every RC4 agent, capability and workflow, does an executable path exist? (sandbox, pre-T00; pure.)

Derived from the registry, the real router and the declared entry points (``runtime_paths``), never from a hand-kept
list. Being registered, or having a handler no path reaches, is not implemented. States:

* ``EXECUTABLE``: a plan step, a request format or a typed endpoint reaches it and the policy allows it;
* ``PROPOSED_ONLY``: only an opt-in PROPOSED entry point reaches it (owner/L00 acceptance pending);
* ``BLOCKED_BY_POLICY``: it publishes, or it comes after a publication, and live publishing is OFF;
* ``DISABLED_BY_SCOPE``: its platform is outside the client scope;
* ``NO_PATH``: nothing reaches it.

An executable path is sandbox evidence, not an acceptance.
"""

from __future__ import annotations

from typing import Any

from brain_nexus.agents.central_brain import planner as P
from brain_nexus.agents.central_brain.proposed_annex import BY_TRIPLE
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.runtime_paths import entry_points, workflow_platforms
from brain_nexus.config.routing_proposals import enabled_proposals

DISABLED_PLATFORMS = frozenset({"Instagram", "Facebook", "X", "Telegram"})
REAL_KINDS = frozenset({"plan_step", "format_variant", "typed_endpoint"})
ORDER = ("EXECUTABLE", "PROPOSED_ONLY", "BLOCKED_BY_POLICY", "DISABLED_BY_SCOPE", "NO_PATH")


def _routes(reg: CentralRegistry) -> dict[str, dict[int, str | None]]:
    """Per workflow and step, what the default plan runs there on a platform that selects the workflow."""
    planner, plats = P.Planner(reg), workflow_platforms()
    out: dict[str, dict[int, str | None]] = {}
    for wid, wf in sorted(reg.workflows.items()):
        out[wid] = {}
        for s in wf.steps:
            hits = ((p, planner.route(wid, s.index, s.owner_id, p, None)) for p in sorted(plats.get(wid, ())))
            out[wid][s.index] = next((f"{s.owner_id} {d.capability_id} on {p}" for p, d in hits
                                      if d.capability_id and d.authorized), None)
    return out


def _blocked_from(reg: CentralRegistry, routes: dict[str, dict[int, str | None]]) -> dict[str, int | None]:
    """The first step that would really publish: owned by a publishing role and executed by nothing. A publishing
    role's prepare-only step (an intent, a stop, a recall record) runs and blocks nothing."""
    return {wid: min((s.index for s in wf.steps if s.owner_id in P.PUBLISH_ROLES and routes[wid][s.index] is None),
                     default=None) for wid, wf in reg.workflows.items()}


def triples(reg: CentralRegistry) -> dict[tuple[str, str, str], tuple[str, str]]:
    """(state, why) of every mapped (role, capability, workflow)."""
    eps, pub = entry_points(reg), _blocked_from(reg, _routes(reg))
    out: dict[tuple[str, str, str], tuple[str, str]] = {}
    for t in sorted(reg.mappings):
        r, c, w = t
        real = [e for e in eps.get(t, []) if e.kind in REAL_KINDS]
        steps = [s.index for s in reg.workflows[w].steps if s.owner_id == r]
        if real and reg.authorize_step(r, c, w).decision.value == "ALLOW":
            out[t] = ("EXECUTABLE", f"{real[0].kind}: {real[0].detail}")
        elif eps.get(t):
            out[t] = ("PROPOSED_ONLY", f"{eps[t][0].kind}: {eps[t][0].detail}")
        elif t in BY_TRIPLE:
            out[t] = ("PROPOSED_ONLY", f"proposed_annex: {BY_TRIPLE[t].proposal_id}")
        elif reg.capabilities[c].platform in DISABLED_PLATFORMS:
            out[t] = ("DISABLED_BY_SCOPE", f"platform {reg.capabilities[c].platform} is out of the client scope")
        elif steps and pub[w] is not None and min(steps) >= pub[w]:
            out[t] = ("BLOCKED_BY_POLICY", f"{w} step {min(steps)}: publication is step {pub[w]} and is OFF")
        else:
            out[t] = ("NO_PATH", "no step, format, endpoint or proposal reaches it" if steps else
                      f"{r} owns no step of {w}")
    return out


def _best(states: list[tuple[str, str]]) -> tuple[str, str]:
    return min(states, key=lambda s: ORDER.index(s[0])) if states else ("NO_PATH", "no role mapping")


def workflow_steps(reg: CentralRegistry) -> dict[str, dict[int, tuple[str, str]]]:
    """Per workflow, the state of each step in the default plan."""
    routes = _routes(reg)
    pub = _blocked_from(reg, routes)
    out: dict[str, dict[int, tuple[str, str]]] = {}
    for wid, steps in routes.items():
        out[wid] = {}
        for i, hit in steps.items():
            if pub[wid] is not None and i >= pub[wid]:
                out[wid][i] = ("BLOCKED_BY_POLICY", f"publication is step {pub[wid]} and is OFF")
            else:
                out[wid][i] = ("EXECUTABLE", hit) if hit else ("NO_PATH", "no executable capability of its owner")
    return out


def audit(reg: CentralRegistry) -> dict[str, dict[str, dict[str, Any]]]:
    """``{"agents"|"capabilities"|"workflows": {id: {"state", "why", ...}}}`` for every registered id. Mission 44:
    computed once per registry and set of switched-on proposals and disabled roles, because the brain monitor asks at
    every refresh. Callers read it and never change it."""
    key = (enabled_proposals(), reg.disabled_roles | reg.retired_roles)
    kept = getattr(reg, "_audit_kept", None)
    if kept is None or kept[0] != key:
        kept = (key, _audit(reg))
        reg._audit_kept = kept  # type: ignore[attr-defined]
    return kept[1]


def _audit(reg: CentralRegistry) -> dict[str, dict[str, dict[str, Any]]]:
    tr = triples(reg)
    out: dict[str, dict[str, dict[str, Any]]] = {"agents": {}, "capabilities": {}, "workflows": {}}
    for a in sorted(reg.agents):
        st, why = _best([v for (r, _, _), v in tr.items() if r == a])
        out["agents"][a] = {"state": st, "why": why}
    for c in sorted(reg.capabilities):
        mine = {t: v for t, v in tr.items() if t[1] == c}
        st, why = _best(list(mine.values()))
        out["capabilities"][c] = {"state": st, "why": why, "workflows": {
            s: sorted({t[2] for t, v in mine.items() if v[0] == s}) for s in ORDER if any(v[0] == s for v in mine.values())}}
    for wid, steps in workflow_steps(reg).items():
        states = [s for s, _ in steps.values()]
        st = "EXECUTABLE" if set(states) == {"EXECUTABLE"} else next(s for s in ("NO_PATH", "BLOCKED_BY_POLICY")
                                                                   if s in states)
        out["workflows"][wid] = {"state": st, "why": "; ".join(f"step {i}: {w}" for i, (s, w) in steps.items()
                                                               if s != "EXECUTABLE") or "every step executable",
                                 "executable_steps": states.count("EXECUTABLE"), "steps": len(states)}
    return out


__all__ = ["ORDER", "audit", "triples", "workflow_steps"]
