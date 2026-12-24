"""Mission 43: an executable path, or the reason there is none, for all 65 agents, 185 capabilities and 34 workflows.

Pure (no DB, nothing executed). The states come from the real router and the declared entry points; the exact lists of
everything that is NOT executable are pinned here, so a lost path or an unnoticed new one fails the test. Being
registered never counts as implemented, and an executable path is sandbox evidence, not an acceptance."""

from __future__ import annotations

import csv
import re
from functools import lru_cache
from pathlib import Path

from brain_nexus.agents.central_brain import execution_audit as ea
from brain_nexus.agents.central_brain import planner as P
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

REPO = Path(__file__).resolve().parents[5]
AGENTS = {"PROPOSED_ONLY": {"A07", "A30", "A31", "A49", "A56", "A57", "A58", "A59", "A60"}, "BLOCKED_BY_POLICY": {"A32"}}
CAPABILITIES = {
    "PROPOSED_ONLY": {"C010", "C055", "C057", "C061", "C095", "O49", "O56", "O57", "O58", "O59", "O60"},
    "BLOCKED_BY_POLICY": {"C012", "C054", "C098", "C102"},  # after, or part of, a real publication
    "NO_PATH": {"C053", "C097", "C099", "C100", "C120", "C123", "C124", "C128", "C129"}}  # external input or decision
WORKFLOWS = {"W06": (7, 10), "W12": (4, 6), "W14": (3, 6)}  # every step before the publication runs


@lru_cache(maxsize=1)
def reg():
    return default_registry()


@lru_cache(maxsize=1)
def result():
    return ea.audit(reg())


def _by_state(kind: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for i, v in result()[kind].items():
        assert v["state"] in ea.ORDER and v["why"], (kind, i)
        out.setdefault(v["state"], set()).add(i)
    return out


def test_every_agent_capability_and_workflow_has_a_state():
    a, c, w = _by_state("agents"), _by_state("capabilities"), _by_state("workflows")
    assert [sum(map(len, x.values())) for x in (a, c, w)] == [65, 185, 34]
    assert {k: v for k, v in a.items() if k != "EXECUTABLE"} == AGENTS and len(a["EXECUTABLE"]) == 55
    off = c.pop("DISABLED_BY_SCOPE")
    assert off == {i for i, x in reg().capabilities.items() if x.platform in ea.DISABLED_PLATFORMS} and len(off) == 31
    assert {k: v for k, v in c.items() if k != "EXECUTABLE"} == CAPABILITIES and len(c["EXECUTABLE"]) == 130
    blocked = {i: (v["executable_steps"], v["steps"]) for i, v in result()["workflows"].items() if v["state"] != "EXECUTABLE"}
    assert blocked == WORKFLOWS and w["BLOCKED_BY_POLICY"] == set(WORKFLOWS) and len(w["EXECUTABLE"]) == 31


def test_an_executable_state_is_authorized_and_backed_by_existing_tests():
    tests = Path(__file__).parent
    seen: dict[str, str] = {}
    n = 0
    for (r, c, w), (state, why) in ea.triples(reg()).items():
        if state != "EXECUTABLE":
            continue
        n += 1
        assert reg().authorize_step(r, c, w).decision.value == "ALLOW" and why, (r, c, w)
        impl = reg().implementation(r, c, w)
        assert impl is not None and impl.tests, (r, c, w)
        for t in impl.tests:
            mod, fn = t.split("::")[:2]
            src = seen.setdefault(mod, (tests / Path(mod).name).with_suffix(".py").read_text(encoding="utf-8"))
            assert re.search(rf"def {re.escape(fn.split('[')[0])}\b", src), t
    assert n == 239


def test_registered_only_is_reported_as_no_path():
    """Without handlers the same 65 / 185 / 34 ids stay registered, and nothing is executable."""
    bare = CentralRegistry(pinned_snapshot(), (), frozenset())
    states = ea.triples(bare)
    assert len(states) == len(reg().mappings) and "EXECUTABLE" not in {s for s, _ in states.values()}
    assert {v["state"] for v in ea.audit(bare)["workflows"].values()} <= {"NO_PATH", "BLOCKED_BY_POLICY"}
    # a handler that no step, format, endpoint or proposal reaches is not executable either
    fewer = CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY, frozenset({"A38"}))
    assert ea.audit(fewer)["agents"]["A38"]["state"] != "EXECUTABLE"


def test_the_status_matrix_says_the_same():
    """docs/sandbox/TRACEABILITY_MATRIX.csv (generated) never claims a path the audit does not find."""
    want = {"EXECUTABLE": {"EXECUTABLE", "PROPOSED_ONLY"}, "EXECUTABLE_PROPOSED_ANNEX": {"PROPOSED_ONLY"},
            "NOT_IMPLEMENTED": {"DISABLED_BY_SCOPE", "BLOCKED_BY_POLICY", "NO_PATH"},
            "IMPLEMENTED_OTHER_WORKFLOWS": {"BLOCKED_BY_POLICY", "NO_PATH"}}
    states = ea.triples(reg())
    with (REPO / "docs/sandbox/TRACEABILITY_MATRIX.csv").open(encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r["row_type"] == "triple"]
    assert len(rows) == len(states)
    for r in rows:
        t = (r["role_id"], r["capability_id"], r["workflow_id"])
        assert states[t][0] in want[r["execution_status"]], (t, r["execution_status"], states[t])
        assert (states[t][0] == "PROPOSED_ONLY") == ("PROPOSED" in r["external_dependency"]), t
    assert P.PUBLISH_ROLES  # the publishing roles come from the planner's own policy
