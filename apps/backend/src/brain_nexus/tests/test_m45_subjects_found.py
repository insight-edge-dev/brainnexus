"""Mission 45 (TR01-02): the twenty engines, and what every opportunity says about itself: how sure, which checks, what to do."""

from __future__ import annotations

from collections import Counter

import pytest

from brain_nexus.agents.central_brain import opportunity_engines as OE
from brain_nexus.agents.central_brain import skills_portfolio as SP
from brain_nexus.agents.central_brain import skills_research as SR
from brain_nexus.tests import m43_automation_support as A
from brain_nexus.tests import test_cb_portfolio_skills as P
from brain_nexus.tests import test_m44_learning_effect as L
from brain_nexus.tests import test_research_api as R
from brain_nexus.tests.test_m45_signal_pieces import no, notice
from brain_nexus.tests.wire_rules import wire_errors

W = L.bakeries("m45sf")
ONE, TWO = W.clients
c = L.c
G = OE.Gate


def test_all_twenty_engines_are_listed_and_the_ones_without_a_source_say_so():
    assert len(OE.ENGINES) == len(OE.BY_KEY) == 20
    assert Counter(e.family for e in OE.ENGINES) == {"demand": 6, "audience": 5, "compounding": 5, "conversion": 4}
    assert {OE.of_stream(s) for s in OE._OF_STREAM} | {OE.of_note(k) for k in (*OE._OF_NOTE, None)} <= {e.key for e in OE.ENGINES if e.source}
    v = OE.view([], [], "2026-12-28T00:00:00.000Z")
    assert len(v["engines"]) == 20 and v["items"] == [] and any(e["source"] is None for e in v["engines"])


@pytest.mark.parametrize("outcomes,later,decision", [
    (("passed", "passed"), False, "act"), (("passed", "passed"), True, "prepare"), (("passed", "open"), False, "prepare"),
    (("passed", "failed"), False, "observe"), (("open", "failed"), True, "observe"), ((), False, "observe")])
def test_the_checks_decide_and_a_failed_one_cannot_be_made_up_for(outcomes, later, decision):
    assert OE.decide(tuple(G(name="evidence", outcome=o, why="x") for o in outcomes), later=later) == decision


def test_the_streams_of_observations_all_belong_to_an_engine():
    from datetime import datetime, timedelta

    at = datetime(2026, 12, 1)
    z = lambda t: t.isoformat(timespec="milliseconds") + "Z"  # noqa: E731
    for kind in ("search_spike", "news_event", "community_question", "platform_trend", "scheduled_release"):
        for days in (1, 7, 30, 200):
            stream, _ = SR.traffic_stream(kind, z(at), z(at + timedelta(days=days)))
            assert OE.of_stream(stream) in OE.BY_KEY, (kind, days, stream)


def test_every_subject_of_a_plan_says_how_sure_it_is_and_what_to_do():
    out = P._disc().output
    assert out.opportunities
    for o in out.opportunities:
        assert 0 < o.confidence <= 1 and o.engine in OE.BY_KEY and o.score_profile == SP.PROFILE and o.decision == OE.decide(o.gates)
        assert {g.name for g in o.gates} == {"evidence", "wording", "repeat", "rules"}
        assert (next(g for g in o.gates if g.name == "rules").outcome == "open") is o.financial
        assert not o.trend_origin or o.decision != "act"  # one hint is never enough to act
    assert all(x.decision == "observe" and any(g.outcome == "failed" for g in x.gates) for x in out.observed)
    assert len(out.observed) == sum(1 for x in out.excluded if x.reason.startswith("unsupported hypothesis"))


def subjects(c, cid: str, who: str = "-one:editor") -> dict:
    v = A.ok(c.get(f"{R.RES}/subjects", headers=W.h(f"{cid}{who}"), params={"brand_id": f"{cid}-one"}))
    assert wire_errors(v) == []  # otherwise the page refuses the answer
    return v


def test_what_was_noticed_is_listed_with_its_checks_and_only_for_its_client(c):
    notice(c, ONE, "steam", "community_question", "Steam in a home oven", "Asked in three classes")
    single = {**R.sig("mill"), "topic": "A new stone mill", "claim": "One visitor spoke of it", "evidence": []}
    A.ok(c.post(f"{R.RES}/signals", headers=W.h(f"{ONE}-one:editor", idem=True), json={"brand_id": f"{ONE}-one", "sources": [R.src()], "signals": [single]}), 202)
    notice(c, ONE, "fair", "scheduled_release", "The bread fair in spring", "The bread fair takes place in April.", approve=False)
    v = subjects(c, ONE)
    got = {x["topic"]: x for x in v["items"]}
    asked, mill, fair = got["Steam in a home oven"], got["A new stone mill"], got["The bread fair in spring"]
    assert (asked["decision"], asked["engine"], asked["found_by"]) == ("act", "audience_questions", "observation")
    assert (fair["decision"], fair["engine"]) == ("prepare", "seasonal")
    assert mill["decision"] == "observe" and [g["name"] for g in mill["gates"] if g["outcome"] == "failed"] == ["evidence"]
    assert mill["confidence"] < asked["confidence"] and [x["decision"] for x in v["items"]] == sorted((x["decision"] for x in v["items"]), key=["act", "prepare", "observe"].index)
    assert next(e for e in v["engines"] if e["key"] == "audience_questions")["found"] == 1 and len(v["engines"]) == 20
    assert subjects(c, TWO)["items"] == []
    assert no(c.get(f"{R.RES}/subjects", headers=W.h(f"{TWO}-one:editor"), params={"brand_id": f"{ONE}-one"}))[0] == 403


def test_what_a_person_refused_is_not_listed(c):
    v = A.ok(c.post(f"{R.RES}/signals", headers=W.h(f"{TWO}-one:editor", idem=True), json={
        "brand_id": f"{TWO}-one", "sources": [R.src(), R.src("s-news", category="news")], "signals": [{**R.sig("x"), "topic": "Colder ovens"}]}), 202)
    assert [x["topic"] for x in subjects(c, TWO)["items"]] == ["Colder ovens"]
    A.ok(R._decide(c, v["approval_id"], W.h(f"{TWO}:approver"), "reject"))
    assert subjects(c, TWO)["items"] == []
