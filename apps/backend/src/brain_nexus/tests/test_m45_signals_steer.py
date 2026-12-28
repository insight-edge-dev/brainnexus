"""Mission 45: what people noticed and approved changes the subject of the next piece, and the page says so (C002, C006, C011)."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import research_history as rh
from brain_nexus.agents.central_brain import topic_choice as TC
from brain_nexus.agents.central_brain.trade_calls import is_trade_call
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
    def run(eid, *found, **said):
        found = [{**o, "signal_id": f"s{n}"} for n, o in enumerate(found)]
        return {"execution_id": eid, "result": {"sources": [{"source_id": "a", "ai_use": "allowed", **said}], "opportunities": found,
                                                "candidates": [{"signal_id": o["signal_id"], "source_id": "a", "topic": o["topic"], "claim": "Asked in three classes"} for o in found]}}

    got = rh.wanted_now([run("new", opp(score=0.7)), run("old", opp(), opp(topic="Old fair", expires_at=NOW), opp(topic="Practice", synthetic=True))], NOW)
    assert [(s["topic"], s["score"], s["run_id"]) for s in got] == [("Bread dough hydration", 0.7, "new")]
    for no in ("unknown", "refused", None):  # approved, but AI may not read where it was seen
        assert rh.wanted_now([run("new", opp(), ai_use=no)], NOW) == []


@pytest.mark.parametrize("signal,fits", [("bread dough hydration", True), ("dough hydration", True), ("bread", True), ("bread prices abroad", False), ("oven steam", False)])
def test_a_signal_speaks_only_for_the_subject_it_names(signal, fits):
    assert bool(TC._signals_about([opp(topic=signal)], "Bread dough hydration", [])) is fits


CALLS = ["BUY EURUSD @ 1.0850", "Gold: SL 2380, TP 2420", "EUR/USD short", "Buy gold before Friday", "Time to sell your Nifty futures", "Go long bitcoin above 60000",
         "Nifty target 25000", "Buy signal on silver", "B\u200buy gold now", "ＢＵＹ gold now", "अभी खरीदें", "सोना खरीदें", "शेयर बेचें 450", "Reliance shares kharido at 2900",
         "Guaranteed returns this week"]
HARMLESS = ["Bread dough hydration", "What is a stop-loss order", "Why gold prices move", "How forex spreads work", "People ask how to buy flour in bulk", "We sell olive oil and rye bread",
            "Gold jewellery for weddings", "Bookings for 3 courses", "शेयर बाजार क्या है", "Is it safe to invest in shares"]


@pytest.mark.parametrize("said", CALLS)
def test_a_call_to_buy_or_sell_is_recognised_in_the_subject_and_in_the_words(said):
    assert is_trade_call(said, "Asked in three classes") and is_trade_call("Market question", said)


@pytest.mark.parametrize("said", HARMLESS)
def test_an_ordinary_subject_is_not_taken_for_a_call(said):
    assert not is_trade_call(said, "Asked in three classes")


def test_a_call_split_over_subject_and_words_is_recognised_too():
    assert is_trade_call("Buy", "EURUSD before the news")


def test_a_call_approved_before_the_check_existed_steers_nothing():
    seen = {"signal_id": "s1", "source_id": "a", "topic": "Gold this week", "claim": "BUY XAUUSD @ 2400", "status": "CANDIDATE", "observed_at": NOW, "expires_at": LATER, "synthetic": False}
    old = [{"execution_id": "old", "result": {"sources": [{"source_id": "a", "ai_use": "allowed"}], "candidates": [seen], "opportunities": [opp(topic="Gold this week", signal_id="s1"), opp(topic="Sell EURUSD")]}}]
    assert rh.wanted_now(old, NOW) == [] and rh.signals_of(old) == []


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


@pytest.mark.parametrize("subject,words", [("BUY EURUSD @ 1.0850", "Seen in a chat"), ("Gold this week", "Buy gold now, SL 2380")])
def test_a_call_to_buy_or_sell_gets_no_approval_and_steers_nothing(c, db, settings, subject, words):
    before = L.choose(db, settings, TWO)["selected"]["topic"]
    r = c.post(f"{R.RES}/signals", headers=W.h(f"{TWO}-one:editor", idem=True), json={
        "brand_id": f"{TWO}-one", "sources": [R.src(), R.src("s-news", category="news")],
        "signals": [{**R.sig(f"call-{len(subject)}"), "topic": subject, "claim": words, "urgency": "high"}]})
    assert r.status_code == 202, r.text
    assert (r.json()["status"], r.json()["failure_code"], r.json()["approval_id"]) == ("HELD", "TRADE_CALL_REFUSED", None), r.text
    after = L.choose(db, settings, TWO)
    assert after["selected"]["topic"] == before and after["signals_used"] == []


def test_a_call_beside_an_ordinary_observation_is_left_out_of_what_is_approved(c, db, settings):
    r = c.post(f"{R.RES}/signals", headers=W.h(f"{TWO}-one:editor", idem=True), json={
        "brand_id": f"{TWO}-one", "sources": [R.src(), R.src("s-news", category="news")],
        "signals": [{**R.sig("both-ok"), "topic": "Rye starter questions"}, {**R.sig("both-call"), "topic": "Sell bitcoin above 60000"}]})
    assert r.status_code == 202 and r.json()["approval_id"] and r.json()["queued"] == 1, r.text
    assert {x["signal_id"]: x["status"] for x in r.json()["report"]["candidates"]} == {"both-ok": "CANDIDATE", "both-call": "REJECTED"}
    assert "bitcoin" not in str(r.json()["report"]["queue"]).lower()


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
