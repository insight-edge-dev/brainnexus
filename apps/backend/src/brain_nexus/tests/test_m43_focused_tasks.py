"""Mission 43: every implemented format variant can be started by a request (pure; no database)."""

from __future__ import annotations

from brain_nexus.agents.central_brain import planner as P
from brain_nexus.agents.central_brain.focused_tasks import accepted_variants, focused_tasks
from brain_nexus.agents.central_brain.runtime_paths import known_formats
from brain_nexus.agents.central_brain.service import default_registry


def test_no_variant_is_a_dead_end():
    tasks, dead = focused_tasks(default_registry())
    assert dead == []
    assert {t["format"] for t in tasks} == known_formats()


def test_a_variant_no_request_accepts_is_reported(monkeypatch):
    monkeypatch.setitem(P.PLATFORM_STEP_CAPABILITY, ("W13", 2, "seo", "made_up_review"), "C069")
    _, dead = focused_tasks(default_registry())
    assert dead == ["W13 step 2 on seo format made_up_review"]


def test_each_task_says_how_it_is_started():
    tasks, _ = focused_tasks(default_registry())
    for t in tasks:
        assert (t["prefix"] is not None) == (t["start"] == "evidence_run")
        assert (t["page"] is not None) == (t["start"] == "page")
        if t["start"] == "objective":
            assert t["workflow_id"] in ("W08", "W09", "W10", "W12") and set(t["platforms"]) <= {"whatsapp", "youtube"}
    assert accepted_variants()["W02"] >= {"weekly_trend_synthesis"}
