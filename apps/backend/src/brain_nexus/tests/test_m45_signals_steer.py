"""Mission 45: what people noticed and approved changes the subject of the next piece, and the page says so (C002, C006, C011)."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import research_history as rh
from brain_nexus.agents.central_brain import topic_choice as TC
from brain_nexus.tests import m43_automation_support as A
from brain_nexus.tests import test_m44_learning_effect as L
from brain_nexus.tests import test_research_api as R

NOW, LATER = "2026-12-27T00:00:00.000Z", "2099-01-01T00:00:00.000Z"
W = L.bakeries("m45sg")
ONE, TWO = W.clients
c = L.c  # two bakeries with the same approved facts


def opp(**kw):
    return {"topic": "Bread dough hydration", "score": 0.9, "expires_at": LATER, "synthetic": False, **kw}


def test_only_real_signals_that_have_not_run_out_count_and_the_newest_run_speaks():
    run = lambda eid, *o: {"execution_id": eid, "result": {"opportunities": list(o)}}  # noqa: E731
    got = rh.wanted_now([run("new", opp(score=0.7)), run("old", opp(), opp(topic="Old fair", expires_at=NOW), opp(topic="Practice", synthetic=True))], NOW)
    assert [(s["topic"], s["score"], s["run_id"]) for s in got] == [("Bread dough hydration", 0.7, "new")]


@pytest.mark.parametrize("signal,fits", [("bread dough hydration", True), ("dough hydration", True), ("bread", True), ("bread prices abroad", False), ("oven steam", False)])
def test_a_signal_speaks_only_for_the_subject_it_names(signal, fits):
    assert bool(TC._signals_about([opp(topic=signal)], "Bread dough hydration", [])) is fits


def test_the_choice_without_the_signals_is_named():
    def cand(topic, demand, plain, signals):
        return {"topic": topic, "item_ref": topic, "excluded": None, "signals": signals, "demand_without_signals": plain,
                "components": {"relevance": 0.5, "freshness": None, "demand": demand, "novelty": None, "strategy": None, "performance": None}}
    ranked = [cand("Hydration", 0.9, None, [opp()]), cand("Starter", 0.6, 0.6, [])]
    e = TC._effect(ranked, ranked[0], None, {"pieces": []}, 0.0, "shorts")
    assert e["changed_by_signals"] and e["without_signals"] == "Starter" and e["summary"] == "approved signals changed the topic (without them: 'Starter')"
    ranked[0]["signals"], ranked[0]["components"]["demand"] = [], None
    e = TC._effect(ranked, ranked[1], None, {"pieces": []}, 0.0, "shorts")
    assert not e["changed_by_signals"] and "signal" not in e["summary"]


def signal(c, cid: str, topic: str) -> str:
    r = c.post(f"{R.RES}/signals", headers=W.h(f"{cid}-one:editor", idem=True), json={
        "brand_id": f"{cid}-one", "sources": [R.src(), R.src("s-news", category="news")], "signals": [{**R.sig("crumb"), "topic": topic, "urgency": "high"}]})
    assert r.status_code == 202 and r.json()["approval_id"], r.text
    return r.json()["approval_id"]


def test_an_approved_signal_changes_the_next_subject_and_a_waiting_one_does_not(c, db, settings):
    def pick(cid):
        return L.choose(db, settings, cid)

    before, neighbour = pick(ONE), pick(TWO)["selected"]["topic"]
    first = before["selected"]["topic"]
    other = next(x["topic"] for x in before["candidates"] if x["topic"] != first)
    aid = signal(c, ONE, other)
    waiting = pick(ONE)
    assert waiting["selected"]["topic"] == first and waiting["signals_used"] == []
    ok = R._decide(c, aid, W.h(f"{ONE}:approver"))
    assert ok.status_code == 200, ok.text
    after = pick(ONE)
    assert after["selected"]["topic"] == other and after["effect"]["changed_by_signals"] and after["effect"]["without_signals"] == first
    assert pick(TWO)["selected"]["topic"] == neighbour and pick(TWO)["signals_used"] == []  # another client's plan stays as it was
    v = L.produce(c, ONE)
    assert v["topic"] == other, L.stage(v, "topic_selection")
    why = A.ok(c.get(f"/sandbox/v1/category-knowledge/executions/{v['run_id']}/why", headers=W.h(f"{ONE}-one:editor"), params={"brand_id": f"{ONE}-one"}))
    assert why["influence"]["signals"][0]["topic"] == other and "topic" in why["influence"]["changed"] and "approved signals changed the topic" in why["rationale"]
    assert any(r["purpose"] == "approved_signal" and not r["claim_support"] for r in why["references"])  # a signal is never a proof
