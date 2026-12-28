"""Mission 45: a piece made from an approved observation (C097: news becomes a channel update; C012: a question gets an answer)."""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import signal_piece as SP
from brain_nexus.core import approval_decision as AD
from brain_nexus.tests import m43_automation_support as A
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests import test_m44_learning_effect as L
from brain_nexus.tests import test_research_api as R
from brain_nexus.tests.conftest import T1

W = L.bakeries("m45sp")
ONE, TWO = W.clients
c = L.c  # two bakeries with the same approved facts
API = "/sandbox/v1"
SEEN, LATER, NOW = "2026-12-18T00:00:00.000Z", "2099-01-01T00:00:00.000Z", "2026-12-27T00:00:00.000Z"
NEWS = "The town market opens a new hall for bakers on Monday."


def run(kind="news_event", topic="A new market hall", claim=NEWS, *, synthetic=False, expires=LATER, verified=True, ai_use="allowed") -> dict:
    x = {"signal_id": "s:1", "source_id": "town-page", "kind": kind, "topic": topic, "claim": claim, "observed_at": SEEN, "expires_at": expires,
         "synthetic": synthetic, "evidence": [{"evidence_ref": "e", "source_id": "local-paper", "stance": "supports"}]}
    o = {"signal_id": "s:1", "topic": topic, "expires_at": expires, "synthetic": synthetic, "score": 0.9, "source_refs": []}
    places = [{"source_id": p, "synthetic": synthetic, "ai_use": ai_use} for p in ("town-page", "local-paper")]
    return {"execution_id": "3f2b1c00-0000-4000-8000-000000000001", "result": {"sources": places, "candidates": [x], "opportunities": [o] if verified else []}}


def test_only_what_two_places_confirmed_becomes_a_piece():
    assert SP.of_run(run(verified=False)) == []
    (s,) = SP.of_run(run())
    assert (s["make"], s["code"], s["seen_by"]) == ("update", None, ["local-paper", "town-page"])
    assert SP.of_run(run("community_question"))[0]["make"] == "answer"


@pytest.mark.parametrize("made,code", [
    (run(synthetic=True), "SIGNAL_PRACTICE"), (run("search_spike"), "SIGNAL_NO_PIECE"), (run(claim="BUY EURUSD @ 1.0850"), "SIGNAL_TRADE_CALL"),
    (run("community_question", claim="Asked by meera@example.com"), "SIGNAL_PERSONAL"), (run(expires=NOW), "SIGNAL_RAN_OUT"),
    (run(ai_use=None), "SIGNAL_NO_AI_ANSWER"), (run(ai_use="unknown"), "SIGNAL_NO_AI_ANSWER"), (run(ai_use="refused"), "SIGNAL_AI_REFUSED")])
def test_practice_calls_to_trade_personal_details_and_old_news_never_do(made, code):
    with pytest.raises(SP.SignalRefused) as e:
        SP.usable(SP.of_run(made)[0], NOW)
    assert e.value.code == code


def test_news_is_a_fact_until_it_runs_out_and_a_question_never_is():
    news, asked = SP.of_run(run())[0], SP.of_run(run("community_question"))[0]
    assert [f["text"] for f in SP.fact(news)] == [NEWS] and SP.fact(asked) == [] and SP.fact(None) == []
    assert SP.reference(news)["claim_support"] and not SP.reference(asked)["claim_support"]
    assert SP.ended({"from_signal": {**news, "expires_at": NOW}}, NOW) == "The news this piece reports ran out on 27 December 2026, 00:00 UTC."
    assert SP.ended({"from_signal": news}, NOW) is None and SP.ended({"from_signal": {**asked, "expires_at": NOW}}, NOW) is None and SP.ended({}, NOW) is None


def test_the_key_of_a_request_names_the_observation_also_with_a_colon_in_it():
    s = SP.of_run(run())[0]
    ref = SP.of_key(SP.key(s, 12))
    assert ref and (str(ref.run_id), ref.signal_id) == (s["run_id"], "s:1")
    assert SP.of_key("content-request-1") is None and SP.of_key("signal:no-run:x:1") is None and SP.of_key(None) is None


# ---- over the API ------------------------------------------------------------------------------------------------------------------
def notice(c, cid: str, sid: str, kind: str, topic: str, claim: str, *, approve: bool = True) -> str:
    """One observation, seen at two places, entered by the editor and approved by another person. Its run."""
    h = L.WORLDS[cid].h  # another file of the same run has its own bakeries
    v = A.ok(c.post(f"{R.RES}/signals", headers=h(f"{cid}-one:editor", idem=True), json={
        "brand_id": f"{cid}-one", "sources": [R.src(), R.src("s-news", category="news")],
        "signals": [{**R.sig(sid), "kind": kind, "topic": topic, "claim": claim, "urgency": "high"}]}), 202)
    if approve:
        A.ok(R._decide(c, v["approval_id"], h(f"{cid}:approver")))
    return v["execution_id"]


def seen(c, cid: str) -> dict:
    return A.ok(c.get(f"{R.RES}/history", headers=L.WORLDS[cid].h(f"{cid}-one:editor"), params={"brand_id": f"{cid}-one"}))


def ask(c, cid: str, run_id: str, sid: str, who: str = "-one:editor", **body):
    return c.post(f"{API}/content/requests/from-signal", headers=L.WORLDS[cid].h(f"{cid}{who}", idem=True), json={
        "brand_id": f"{cid}-one", "run_id": run_id, "signal_id": sid, **body})


def no(r) -> tuple[int, str]:
    return r.status_code, r.json()["error_code"]


def take_back(engine, which: str, x: str) -> None:
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        assert conn.execute(text(f"UPDATE approvals SET decision = 'REVOKED' WHERE approval_id = {which}"), {"x": x}).rowcount == 1


def accept(c, cid: str, rid: str, **body):
    return c.post(f"{API}/content/requests/{rid}/accept", headers=L.WORLDS[cid].h(f"{cid}-one:editor", idem=True), json=body)


def test_approved_news_becomes_a_text_update_that_reports_exactly_it(c, db):
    waiting = notice(c, ONE, "hall", "news_event", "A new hall for bakers", NEWS, approve=False)
    assert no(ask(c, ONE, waiting, "hall")) == (404, "SIGNAL_NOT_FOUND") and seen(c, ONE)["pieces"] == []
    rid = notice(c, ONE, "hall2", "news_event", "A new hall for bakers", NEWS)
    (x,) = seen(c, ONE)["pieces"]
    assert (x["make"], x["claim"], x["seen_by"], x["why_not"], x["request_state"]) == ("update", NEWS, ["s-man", "s-news"], None, None)
    # a Super Admin who looks at this client reads the same news, without the button: only the client's own people ask
    look = A.ok(c.get(f"{R.RES}/history", headers=W.h("padmin1"), params={"brand_id": f"{ONE}-one", "tenant_id": ONE}))
    assert look["pieces"] == seen(c, ONE)["pieces"] and (look["can_ask"], seen(c, ONE)["can_ask"]) == (False, True)
    for body in ({"run_id": str(uuid.uuid4()), "sid": "hall2"}, {"run_id": rid, "sid": "nothing"}):
        assert no(ask(c, ONE, **body)) == (404, "SIGNAL_NOT_FOUND")
    assert no(ask(c, TWO, rid, "hall2")) == (404, "SIGNAL_NOT_FOUND") and seen(c, TWO)["pieces"] == []  # another client sees nothing of it

    q = A.ok(ask(c, ONE, rid, "hall2", format="longform"), 201)
    assert (q["format"], q["topic"], q["from_signal"]) == ("whatsapp", "A new hall for bakers", {"make": "update", "expires_at": LATER, "in_force": True})
    assert NEWS in q["details"] and "s-man, s-news" in q["details"] and q["can_accept"]
    assert A.ok(ask(c, ONE, rid, "hall2"))["request_id"] == q["request_id"]  # asked twice: the same request
    assert seen(c, ONE)["pieces"][0]["request_state"] == "SUBMITTED"
    assert no(accept(c, ONE, q["request_id"], automation_id=str(uuid.uuid4()))) == (409, "SIGNAL_ALONE")

    done = A.ok(accept(c, ONE, q["request_id"]))
    v = A.ok(c.get(f"{API}/production/runs/{done['content_id'][3:]}", headers=W.h(f"{ONE}-one:editor")))
    with db.scoped(ONE, f"{ONE}-one") as conn:
        o, state = conn.execute(text("SELECT objective, result->'state' FROM brain_executions WHERE execution_id = CAST(:e AS uuid)"), {"e": v["run_id"]}).one()
    assert o["text_only"] is True and o["from_signal"]["claim"] == NEWS and o["from_signal"]["run_id"] == rid
    assert state["knowledge"][0]["text"] == NEWS and state["knowledge"][0]["item_id"] == f"signal:{rid}:hall2"
    refs = A.ok(c.get(f"{API}/category-knowledge/executions/{v['run_id']}/why", headers=W.h(f"{ONE}-one:editor"), params={"brand_id": f"{ONE}-one"}))["references"]
    assert [(r["claim_support"], r["usage"]) for r in refs if r["purpose"] == "approved_signal"] == [(True, "cited")]
    assert seen(c, ONE)["pieces"][0]["content_id"] == done["content_id"]


def test_a_question_is_answered_in_the_chosen_format_and_proves_nothing(c, db):
    rid = notice(c, TWO, "crust", "community_question", "Steam for a crisp crust", "Asked in three classes")
    q = A.ok(ask(c, TWO, rid, "crust", format="carousel"), 201)
    assert q["format"] == "carousel" and q["from_signal"]["make"] == "answer" and "name nobody who asked" in q["details"]
    assert no(c.post(f"{API}/content/requests/{q['request_id']}/accept", headers=W.h(f"{ONE}-one:editor", idem=True), json={})) == (404, "NOT_FOUND")
    A.ok(c.post(f"{API}/content/requests/{q['request_id']}/decline", headers=W.h(f"{TWO}-one:editor", idem=True), json={"reason": "Covered last week."}))
    again = A.ok(ask(c, TWO, rid, "crust"), 201)  # a declined one can be asked for again
    assert again["request_id"] != q["request_id"] and again["format"] == "whatsapp"
    done = A.ok(accept(c, TWO, again["request_id"]))
    with db.scoped(TWO, f"{TWO}-one") as conn:
        o, state = conn.execute(text("SELECT objective, result->'state' FROM brain_executions WHERE execution_id = CAST(:e AS uuid)"), {"e": done["content_id"][3:]}).one()
    assert "text_only" not in o and all("Asked in three classes" not in k["text"] for k in state["knowledge"])


def test_news_that_ran_out_is_not_made_any_more(c, monkeypatch):
    rid = notice(c, ONE, "fair", "news_event", "The bread fair is moved", "The bread fair takes place one week later.")
    q = A.ok(ask(c, ONE, rid, "fair"), 201)
    monkeypatch.setattr(SP, "now_z", lambda: "2099-02-01T00:00:00.000Z")
    assert no(accept(c, ONE, q["request_id"])) == (409, "SIGNAL_RAN_OUT")
    assert no(ask(c, ONE, rid, "fair")) == (409, "SIGNAL_RAN_OUT")
    assert no(c.post(f"{API}/production/runs", headers=W.h(f"{ONE}-one:editor", idem=True), json={
        "brand_id": f"{ONE}-one", "pipeline": "whatsapp", "topic": "The bread fair is moved", "from_signal": {"run_id": rid, "signal_id": "fair"}})) == (409, "SIGNAL_RAN_OUT")
    row = next(x for x in A.ok(c.get(f"{API}/content/requests", headers=W.h(f"{ONE}-one:editor")))["items"] if x["request_id"] == q["request_id"])
    assert row["state"] == "SUBMITTED" and not row["can_accept"] and row["can_decline"] and row["from_signal"]["in_force"] is False


def test_the_cost_of_a_request_is_not_shown_any_more_when_its_news_does_not_count(c, monkeypatch, admin_engine):
    """The way that only asks for the cost answered with a server error instead of the reason."""
    def offer(rid: str):
        return c.post(f"{API}/content/requests/{rid}/offer", headers=W.h(f"{ONE}-one:editor", idem=True))

    rid = notice(c, ONE, "oven", "news_event", "A shared oven for bakers", "The town lends a shared oven to small bakeries.")
    q = A.ok(ask(c, ONE, rid, "oven"), 201)
    assert offer(q["request_id"]).status_code != 500
    with monkeypatch.context() as m:
        m.setattr(SP, "now_z", lambda: "2099-02-01T00:00:00.000Z")
        assert no(offer(q["request_id"])) == (409, "SIGNAL_RAN_OUT")
    take_back(admin_engine, "(SELECT approval_id FROM brain_executions WHERE execution_id = CAST(:x AS uuid))", rid)
    r = offer(q["request_id"])
    assert no(r) == (409, "SIGNAL_NOT_FOUND") and r.json()["message"]
    assert no(accept(c, ONE, q["request_id"])) == (409, "SIGNAL_NOT_FOUND")


def test_the_kept_key_cannot_be_used_for_an_ordinary_request(c):
    r = c.post(f"{API}/content/requests", headers={**W.h(f"{ONE}-one:editor"), "Idempotency-Key": f"signal:{uuid.uuid4()}:x:1"},
               json={"brand_id": f"{ONE}-one", "topic": "Anything at all", "format": "whatsapp"})
    assert no(r) == (422, "VALIDATION_FAILED")


@pytest.fixture(scope="module")
def pieces(db, settings, tmp_path_factory, admin_engine):
    with S.app(db, settings, tmp_path_factory) as client:
        yield client
    S.wipe(admin_engine)


def reports(engine, piece: dict, news_run, **over) -> None:
    """The piece reports the news of this run."""
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE brain_executions SET objective = objective || CAST(:o AS jsonb) WHERE execution_id = CAST(:e AS uuid)"),
                     {"o": json.dumps({"from_signal": {**SP.of_run(run())[0], "run_id": str(news_run), **over}}), "e": piece["run"]})


def approved_news(pieces, engine) -> dict:
    """A run whose approval a second person gave; it names that approval, as every run of observations does."""
    news = S.finished(engine)
    S.approve(pieces, "approver", news)
    with engine.begin() as conn:  # an observation names its approval in its own row
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE brain_executions SET approval_id = CAST(:a AS uuid) WHERE execution_id = :e"), {"a": str(news["approval"]), "e": news["run"]})
    return news


def may_go_out(db, p) -> str | None:
    with db.scoped(T1, S.A) as conn:
        return AD.publish_authorization(conn, AD.load(conn, p["approval"]), None)


def test_an_approved_update_stops_counting_when_its_news_runs_out(pieces, db, admin_engine):
    news = approved_news(pieces, admin_engine)["run"]
    p = S.finished(admin_engine)
    reports(admin_engine, p, news, expires_at=LATER)
    S.approve(pieces, "approver", p)
    assert may_go_out(db, p) is None  # approved and nobody took it back
    reports(admin_engine, p, news, expires_at="2026-01-01T00:00:00.000Z")
    assert may_go_out(db, p) == "NEWS_RAN_OUT"
    late = S.finished(admin_engine)
    reports(admin_engine, late, news, expires_at="2026-01-01T00:00:00.000Z")
    S.approve(pieces, "approver", late, code=409, error="PASSPORT_CHECKS_FAILED")


def test_an_approved_update_stops_counting_when_the_approval_of_its_news_is_taken_back(pieces, db, admin_engine):
    news, p, q = approved_news(pieces, admin_engine), S.finished(admin_engine), S.finished(admin_engine)
    for piece, make in ((p, "update"), (q, "answer")):
        reports(admin_engine, piece, news["run"], make=make)
        S.approve(pieces, "approver", piece)
        assert may_go_out(db, piece) is None
    take_back(admin_engine, "CAST(:x AS uuid)", str(news["approval"]))
    assert may_go_out(db, p) == "NEWS_TAKEN_BACK"
    assert may_go_out(db, q) is None  # an answer reports nothing of what was asked


def test_an_update_without_an_approval_of_its_news_never_goes_out(pieces, db, admin_engine):
    news, p, q = approved_news(pieces, admin_engine), S.finished(admin_engine), S.finished(admin_engine)
    reports(admin_engine, p, news["run"])
    S.approve(pieces, "approver", p)
    assert may_go_out(db, p) is None
    for run_id in (S.finished(admin_engine)["run"], uuid.uuid4()):  # a run without an approval, and one that does not exist
        reports(admin_engine, p, run_id)
        assert may_go_out(db, p) == "NEWS_NOT_APPROVED"
        reports(admin_engine, q, run_id)
        S.approve(pieces, "approver", q, code=409, error="PASSPORT_CHECKS_FAILED")
        with db.scoped(T1, S.A) as conn:
            objective = conn.execute(text("SELECT objective FROM brain_executions WHERE execution_id = :e"), {"e": q["run"]}).scalar_one()
            assert SP.unapproved(conn, T1, S.A, objective) == ("NEWS_NOT_APPROVED", "No approval is recorded for the news this piece reports.")
    reports(admin_engine, q, uuid.uuid4(), make="answer")  # a question proves nothing and needs none
    S.approve(pieces, "approver", q)
    assert may_go_out(db, q) is None


def test_a_piece_approved_without_a_passport_is_asked_about_its_news_too(pieces, db, admin_engine):
    """An approval from before the passports, or one that has none on record: nothing to compare, but its news must hold all the same."""
    news, p, plain = approved_news(pieces, admin_engine), S.finished(admin_engine), S.finished(admin_engine)
    reports(admin_engine, p, news["run"], expires_at=LATER)
    for piece in (p, plain):
        S.approve(pieces, "approver", piece)
        with admin_engine.begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            assert conn.execute(text("DELETE FROM content_passport_approvals WHERE approval_id = CAST(:a AS uuid)"), {"a": piece["approval"]}).rowcount == 1
        assert may_go_out(db, piece) is None
    reports(admin_engine, p, news["run"], expires_at="2026-01-01T00:00:00.000Z")
    assert may_go_out(db, p) == "NEWS_RAN_OUT"
    reports(admin_engine, p, uuid.uuid4(), expires_at=LATER)
    assert may_go_out(db, p) == "NEWS_NOT_APPROVED"
    reports(admin_engine, p, news["run"], expires_at=LATER)
    take_back(admin_engine, "CAST(:x AS uuid)", str(news["approval"]))
    assert may_go_out(db, p) == "NEWS_TAKEN_BACK"
    assert may_go_out(db, plain) is None  # it reports no news
