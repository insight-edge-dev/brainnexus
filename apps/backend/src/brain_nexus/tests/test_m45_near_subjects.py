"""Mission 45 (T015): nearly the same subject on the same channel is asked about before anything is written. A person goes on with
a reason; without one nothing is made."""

from __future__ import annotations

from sqlalchemy import text

from brain_nexus.tests import m43_automation_support as A
from brain_nexus.tests import test_m44_learning_effect as L

W = L.bakeries("m45ns")
ONE, TWO = W.clients
c = L.c
API = "/sandbox/v1"
PURPOSE = "For people who bake with a gas oven"


def make(c, cid: str, topic: str, **body) -> dict:
    return A.ok(c.post(f"{API}/production/runs", headers=W.h(f"{cid}-one:editor", idem=True), json={
        "brand_id": f"{cid}-one", "property_id": f"{cid}-prop", "pipeline": "whatsapp", "topic": topic, **body}), 202)


def item(c, cid: str, run: dict) -> dict:
    return A.ok(c.get(f"{API}/content/items/pr-{run['run_id']}", headers=W.h(f"{cid}-one:editor")))


def planned(db, cid: str) -> list[str]:
    with db.scoped(cid, f"{cid}-one") as conn:
        return list(conn.execute(text("SELECT topic FROM content_calendar_entries WHERE brand_id = :b AND status <> 'CANCELLED' ORDER BY created_at"),
                                 {"b": f"{cid}-one"}).scalars())


def test_nearly_equal_questions_make_one_piece_until_a_person_says_what_another_is_for(c, db):
    first = make(c, ONE, "Feeding a sourdough starter")
    assert L.stage(first, "agent_delegation")["status"] == "PASS"
    for asked in ("Sourdough starter feeding", "How feeding a sourdough starter works", "Feeding the sourdough starter daily"):
        run = make(c, ONE, asked)
        held = L.stage(run, "agent_delegation")
        assert held["status"] == "HELD" and held["reason"].startswith("TOPIC_"), held["reason"]
        assert "execution_id" not in held["evidence"]  # no words were written
    assert planned(db, ONE) == ["Feeding a sourdough starter"]

    it = item(c, ONE, run)
    assert it["status"] == "held" and it["actions"]["needs_purpose"] and it["actions"]["regenerate"]["allowed"]
    assert "Feeding a sourdough starter" in it["selected_reason_text"] and "TOPIC_" not in it["selected_reason_text"]
    assert "say what this one is for" in it["selected_next_step"]
    assert not item(c, ONE, first)["actions"]["needs_purpose"]

    url, body = f"{API}/content/items/pr-{run['run_id']}/regenerate", {"expected_version": 1}
    assert c.post(url, headers=W.h(f"{ONE}-one:editor", idem=True), json={**body, "other_purpose": "x"}).status_code == 422
    again = A.ok(c.post(url, headers=W.h(f"{ONE}-one:editor", idem=True), json={**body, "other_purpose": PURPOSE}))
    v = A.ok(c.get(f"{API}/production/runs/{again['production_run_id']}", headers=W.h(f"{ONE}-one:editor")))
    s = L.stage(v, "agent_delegation")
    assert s["status"] == "PASS" and s["evidence"]["nearly_same_subject"] == {"planned": "Feeding a sourdough starter", "other_purpose": PURPOSE}
    assert planned(db, ONE) == ["Feeding a sourdough starter", "Feeding the sourdough starter daily"]
    # exactly the same subject stays refused, whatever is said about it
    same = L.stage(make(c, ONE, "Feeding a sourdough starter", other_purpose=PURPOSE), "agent_delegation")
    assert same["status"] == "HELD" and same["reason"].startswith("TOPIC_ALREADY_PLANNED")


def test_another_subject_and_another_client_are_not_asked(c, db):
    assert L.stage(make(c, ONE, "Steam in a home oven for bread"), "agent_delegation")["status"] == "PASS"
    assert L.stage(make(c, TWO, "Sourdough starter feeding"), "agent_delegation")["status"] == "PASS"
    # many of the same words and another subject: it is made, and the person who decides sees the other one
    s = L.stage(make(c, TWO, "Feeding a sourdough starter in winter"), "agent_delegation")
    assert s["status"] == "PASS" and 'a similar subject is planned on this channel: "Sourdough starter feeding"' in s["reason"], s["reason"]
