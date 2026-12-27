"""Mission 45: two calls to action compared by results on the client's own page (A39, C128, W18), and what each role is for
(R08-01). No database, no provider."""

from __future__ import annotations

import hashlib
from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain import role_contracts as RC
from brain_nexus.agents.central_brain import skills_m45_action_test as S
from brain_nexus.agents.central_brain import work_registry
from brain_nexus.agents.central_brain.registry import CentralRegistry, RegistryValidationError
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.memory.experiments import Experiments
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests.test_m45_work_registry import Rows

N = 10


def pieces(a, b, *, left_a=1.0, left_b=1.0, practice=False):
    out = []
    for i in range(N):
        for arm, value, left in (("A", a, left_a), ("B", b, left_b)):
            out.append({"place": len(out) + 1, "arm": arm, "value": None if value is None else value + i % 2,
                        "left": None if left is None else left + i % 2, "practice": practice})
    return out


def look(rows, **over):
    plan = {"experiment_id": "e-1", "tenant_id": "t", "brand_id": "b", "variable": "ending", "metric": "conversions", "window_days": 7,
            "pieces_per_version": N, **over}
    x = Experiments(SimpleNamespace(db=None, settings=None), brain=SimpleNamespace(registry=default_registry(), gateway=None))
    return x._action_test(plan, rows)


def test_the_step_runs_in_the_engine_for_a_stored_comparison():
    got = look(pieces(5, 20))
    assert got["state"] == "PROVEN" and got["may_be_put_forward"] and "A person decides" in got["text"]
    assert look(pieces(5, 20), variable="opening") is None and look(pieces(5, 20), metric="clicks") is None  # another comparison
    off = Experiments(SimpleNamespace(db=None, settings=None), brain=SimpleNamespace(
        registry=CentralRegistry(pinned_snapshot(), (), frozenset()), gateway=None))
    plan = {"experiment_id": "e", "tenant_id": "t", "brand_id": "b", "variable": "ending", "metric": "conversions", "window_days": 7, "pieces_per_version": N}
    assert off._action_test(plan, pieces(5, 20)) | {"text": ""} == {"state": "NOT_CHECKED", "text": "", "may_be_put_forward": False}


def test_only_a_difference_larger_than_chance_is_named():
    assert look(pieces(5, 5))["state"] == "NO_DIFFERENCE"
    early = pieces(5, 20)
    early[0]["value"] = None  # one page did not report: that is not nought
    assert look(early)["state"] == "COLLECTING" and not look(early)["may_be_put_forward"]
    assert look(pieces(5, 20, practice=True))["state"] == "PRACTICE_ONLY"


def test_people_who_leave_stop_the_better_call_to_action():
    assert look(pieces(5, 20, left_b=9.0))["state"] == "PEOPLE_LEAVE"
    assert look(pieces(5, 20, left_a=9.0))["state"] == "PROVEN"  # fewer leave
    unknown = look(pieces(5, 20, left_a=None))
    assert unknown["state"] == "LEAVING_NOT_MEASURED" and not unknown["may_be_put_forward"] and "not measured" in unknown["text"]


# ---- what each role is for ---------------------------------------------------------------------------------------------
KEPT = "57a0093f5bff3c8acd312baa8432f9c061e7cb226d3f0ec22b11a7dc41708190"


def test_all_65_roles_have_a_mission_an_owner_input_output_authority_and_tests():
    reg = default_registry()
    assert len(reg.agents) == 65 == len(RC.CONTRACTS) and set(reg.agents) == set(RC.CONTRACTS)
    for a in reg.agents.values():
        assert a.contract and len(a.contract.mission) > 20 and a.contract.gets and a.contract.gives and a.owner and a.authority and a.test_references, a.id
    assert len({a.contract.mission for a in reg.agents.values()}) == 65  # nobody has the text of another role


def test_the_48_approved_names_are_kept_and_17_were_added():
    reg = default_registry()
    kept = [a.name for a in reg.agents.values() if RC.group(a.id) == "approved"]
    added = [a.name for a in reg.agents.values() if RC.group(a.id) == "added"]
    assert (len(kept), len(added), len({*kept, *added})) == (48, 17, 65)
    assert hashlib.sha256("|".join(kept).encode()).hexdigest() == KEPT  # exactly these names, in this order


def test_a_role_without_a_mission_stops_the_registry(monkeypatch):
    monkeypatch.delitem(RC.CONTRACTS, "A20")
    with pytest.raises(RegistryValidationError, match="A20: no mission"):
        CentralRegistry(pinned_snapshot(), (), frozenset())


def test_no_role_deciding_about_a_change_is_the_one_that_makes_it():
    """The split of duties: who writes, builds or publishes is never the role that checks it."""
    owners = {(w.id, s.index): s.owner_id for w in default_registry().workflows.values() for s in w.steps}
    steps = {w.id: [s.owner_id for s in w.steps] for w in default_registry().workflows.values()}
    makers = {"A15", "A19", "A20", "A21", "A29", "A51", "A62"}
    checkers = {"A16", "A22", "A41", "A42", "A43", "A44", "A52", "A53", "A64"}
    assert owners and not makers & checkers
    for w, made_by in {"W12": "A15", "W21": "A51", "W22": "A62"}.items():
        assert made_by in steps[w] and checkers & set(steps[w]), w


def test_a_role_without_a_step_is_shown_as_used_by_no_workflow():
    got = {a["id"]: a for a in work_registry.view(Rows(), default_registry(), "t", "b")["agents"]}
    without = {i for i, a in got.items() if not a["own_steps_in"]}
    assert without == {"A07", "A30", "A31", "A49", "A56", "A57", "A58", "A59", "A60"}
    assert all(got[i]["used_text"].startswith("Used by no workflow") and got[i]["state"] != "works" for i in without)
    assert all(a["used_text"].startswith("Has a step") for i, a in got.items() if i not in without)
    assert got["A15"]["mission"] == RC.CONTRACTS["A15"].mission and sum(a["group"] == "added" for a in got.values()) == 17
