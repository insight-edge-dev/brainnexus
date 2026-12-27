"""The registry is in our own words (M46): the wording file and the snapshot agree, and plans and prompt releases that
were made with the earlier wording stay valid. No text of the reference is used here."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from brain_nexus.agents.central_brain import skills_prompt as sp
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, plan_digest, validate_plan
from brain_nexus.agents.central_brain.prompt_release import additions
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.agents.central_brain.skills_b7d_prompt_review import _compatibility
from brain_nexus.prompt_registry.snapshot import WORDING_ONLY_PREDECESSORS, pinned_snapshot, same_registry
from brain_nexus.tests import test_cb_article_skills as at

REPO = Path(__file__).resolve().parents[5]
SNAP = pinned_snapshot()
OLD = next(iter(WORDING_ONLY_PREDECESSORS))
# Made-up lines with the form of the earlier clauses (first words and length); not the clauses themselves.
EARLIER = tuple(start + "z" * (n - len(start)) for start, n in sp.EARLIER_CLAUSES)


def test_the_snapshot_has_the_sentences_of_the_wording_file():
    own = json.loads((REPO / "tools/central_brain/registry_wording.json").read_text(encoding="utf-8"))
    assert {a["id"]: a["authority"] for a in SNAP["agents"]} == own["authority"]
    assert {w["id"]: {"trigger": w["trigger"], "exceptions": w["exceptions"], "gates": [s["gate"] for s in w["steps"]]}
            for w in SNAP["workflows"]} == own["workflows"]
    assert len(own["authority"]) == 65 and len(own["workflows"]) == 34


def test_only_the_named_predecessor_counts_as_the_same_registry():
    now = SNAP["_sha256"]
    assert now not in WORDING_ONLY_PREDECESSORS
    assert same_registry(now, now) and same_registry(OLD, now)
    for recorded, current in (("0" * 64, now), (OLD, "0" * 64), (now, OLD), ("", now), (None, now), (None, None)):
        assert not same_registry(recorded, current)


@pytest.mark.parametrize("digest,valid", [(OLD, True), ("0" * 64, False)])
def test_a_plan_of_the_earlier_wording_stays_valid_and_any_other_digest_does_not(digest, valid):
    reg = default_registry()
    req = at._req()
    plan = Planner(reg).plan(normalize(req), at._ctx(req))
    assert validate_plan(plan, reg).valid
    moved = plan.model_copy(update={"registry_sha256": digest, "plan_sha256": None})
    moved = moved.model_copy(update={"plan_sha256": plan_digest(moved)})
    res = validate_plan(moved, reg)
    assert res.valid is valid, res.errors
    assert ("plan was built against a different registry snapshot" in res.errors) is not valid


def _with_policy(p, policy):
    return p.model_copy(update={"sections": {**p.sections, "policy": "\n".join(policy)}})


def test_an_older_release_adds_nothing_through_the_earlier_clauses_but_real_additions_are_kept():
    base = sp.registered_prompt(SNAP, "A16", "C038")
    old = _with_policy(base, EARLIER[:3])
    assert additions(base, old) == ""
    assert additions(base, _with_policy(base, (*EARLIER[:3], "Name the source of every number."))).endswith(
        "\nName the source of every number.")


def test_the_shared_clauses_have_to_stay_in_both_wordings():
    base = sp.registered_prompt(SNAP, "A16", "C038")
    old = _with_policy(base, EARLIER[:3])
    assert sp.shared_clauses(base.sections) == sp.POLICY_CLAUSES and sp.shared_clauses(old.sections) == EARLIER[:3]
    for b, clauses in ((base, sp.POLICY_CLAUSES), (old, EARLIER[:3])):
        assert _compatibility(b, dict(b.sections))["shared_policy_clauses_kept"]
        fewer = {**b.sections, "policy": b.sections["policy"].replace(clauses[1], "")}
        assert not _compatibility(b, fewer)["shared_policy_clauses_kept"]
