"""Mission 45 (TR15-01): approved figures and observations count only while AI may read where they come from.

Two bakeries, everything entered and approved through the application. What was approved before the question "May AI read it?"
existed carries no answer: here the answer is taken out of the stored run, as such a run has none."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from brain_nexus.core import day_digest
from brain_nexus.tests import m43_automation_support as A
from brain_nexus.tests import test_m44_learning_effect as L
from brain_nexus.tests import test_m45_signal_pieces as N
from brain_nexus.tests import test_research_api as R

W = L.bakeries("m45ea")
ONE, TWO = W.clients
c = L.c
BOTH = [{"source_id": "s-man", "ai_use": "unknown"}, {"source_id": "s-news", "ai_use": "unknown"}]


@pytest.fixture(autouse=True)
def empty(c, admin_engine):
    yield
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE approvals SET decision = 'REJECTED' WHERE tenant_id = ANY(:t) AND decision = 'GO'"), {"t": list(W.clients)})
        conn.execute(text("DELETE FROM research_sources WHERE tenant_id = ANY(:t)"), {"t": list(W.clients)})


def without_answer(engine, run_id: str) -> None:
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        assert conn.execute(text("UPDATE brain_executions SET result = jsonb_set(result, '{sources}', (SELECT jsonb_agg(s - 'ai_use') FROM"
                                 " jsonb_array_elements(result -> 'sources') s)) WHERE execution_id = CAST(:e AS uuid)"), {"e": run_id}).rowcount == 1


def told(db, cid: str) -> list[str | None]:
    with db.scoped(cid, f"{cid}-one") as conn:
        return [s["code"] for s in day_digest.approved(conn, cid, f"{cid}-one")]


def test_news_approved_before_the_question_is_not_used_until_it_is_entered_again_with_the_answer(c, db, admin_engine):
    old, other = (N.notice(c, cid, "hall", "news_event", "A new hall for bakers", N.NEWS) for cid in (ONE, TWO))
    before = N.seen(c, ONE)
    assert before["pieces"][0]["why_not"] is None and len(before["signals"]) == 1 and before["held_back"] == [] and told(db, ONE) == [None]
    without_answer(admin_engine, old)

    held = N.seen(c, ONE)
    assert "Nobody recorded that AI may read" in held["pieces"][0]["why_not"] and held["signals"] == [] and held["held_back"] == BOTH
    assert N.no(N.ask(c, ONE, old, "hall")) == (409, "SIGNAL_NO_AI_ANSWER") and told(db, ONE) == ["SIGNAL_NO_AI_ANSWER"]
    found = A.ok(c.get(f"{R.RES}/subjects", headers=W.h(f"{ONE}-one:editor"), params={"brand_id": f"{ONE}-one"}))["items"]
    assert [(x["decision"], [g["name"] for g in x["gates"] if g["outcome"] == "failed"]) for x in found] == [("observe", ["rights"])]
    assert N.seen(c, TWO)["pieces"][0]["why_not"] is None and N.seen(c, TWO)["held_back"] == [] and told(db, TWO) == [None]  # the other client keeps its own
    A.ok(N.ask(c, TWO, other, "hall"), 201)

    new = N.notice(c, ONE, "hall-again", "news_event", "A new hall for bakers", N.NEWS)  # the held one does not stand in its way
    again = N.seen(c, ONE)
    assert [(x["run_id"], x["why_not"]) for x in again["pieces"]] == [(new, None)] and again["held_back"] == []
    A.ok(N.ask(c, ONE, new, "hall-again"), 201)


def test_a_request_sent_before_is_not_accepted_any_more(c, admin_engine):
    run = N.notice(c, ONE, "steam", "community_question", "How long do I steam a loaf", "Asked in three classes")
    q = A.ok(N.ask(c, ONE, run, "steam"), 201)
    assert q["from_signal"]["in_force"] is True
    without_answer(admin_engine, run)
    assert N.no(N.accept(c, ONE, q["request_id"])) == (409, "SIGNAL_NO_AI_ANSWER")
    mine = A.ok(c.get(f"{N.API}/content/requests", headers=W.h(f"{ONE}-one:editor"), params={"brand_id": f"{ONE}-one"}))["items"]
    assert next(x for x in mine if x["request_id"] == q["request_id"])["from_signal"]["in_force"] is False


def test_an_observation_without_an_answer_chooses_no_subject(c, db, settings, admin_engine):
    first = L.choose(db, settings, ONE)
    other = next(x["topic"] for x in first["candidates"] if x["topic"] != first["selected"]["topic"])
    run = N.notice(c, ONE, "rising", "search_spike", other, "Asked in three classes")
    assert L.choose(db, settings, ONE)["signals_used"] != []
    without_answer(admin_engine, run)
    after = L.choose(db, settings, ONE)
    assert after["signals_used"] == [] and after["selected"]["topic"] == first["selected"]["topic"]


def test_a_later_no_for_a_source_of_the_same_name_holds_for_what_was_approved(c):
    N.notice(c, ONE, "hall", "news_event", "A new hall for bakers", N.NEWS)
    N.notice(c, TWO, "hall", "news_event", "A new hall for bakers", N.NEWS)
    ed, brand = W.h(f"{ONE}-one:editor"), f"{ONE}-one"
    src = A.ok(c.post("/sandbox/v1/intelligence/sources", headers=ed, params={"brand_id": brand}, json={
        "source_type": "manual_entry", "name": "S News", "permission_basis": "own_property", "ai_use": "refused"}), 201)
    v = N.seen(c, ONE)
    assert v["pieces"][0]["why_not"].startswith("AI may not read a place") and v["held_back"] == [{"source_id": "s-news", "ai_use": "refused"}]
    assert N.seen(c, TWO)["pieces"][0]["why_not"] is None
    A.ok(c.post(f"/sandbox/v1/clients/{ONE}/library/ai-use", headers=W.h(f"{ONE}:admin1"), json={
        "items": [{"kind": "research_source", "id": src["source_id"], "brand_id": brand}], "answer": "allowed", "note": "the paper agreed"}))
    assert N.seen(c, ONE)["pieces"][0]["why_not"] is None


def test_figures_without_an_answer_leave_the_calculation(c, admin_engine):
    for cid in (ONE, TWO):
        v = A.ok(R._backfill(c, headers=W.h(f"{cid}-one:editor"), brand_id=f"{cid}-one", sources=[R.src("till")],
                             records=[R.rec(f"{cid}-m{n}", n, sid="till", value=float(n + 1)) for n in (0, 1)]), 202)
        A.ok(R._decide(c, v["approval_id"], W.h(f"{cid}:approver")))
        assert [len(s["points"]) for s in N.seen(c, cid)["series"]] == [2]
        if cid == ONE:
            without_answer(admin_engine, v["execution_id"])
    mine, theirs = N.seen(c, ONE), N.seen(c, TWO)
    assert mine["series"] == [] and mine["held_back"] == [{"source_id": "till", "ai_use": "unknown"}]
    assert len(theirs["series"]) == 1 and theirs["held_back"] == []
