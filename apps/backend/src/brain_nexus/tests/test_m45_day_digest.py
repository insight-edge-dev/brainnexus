"""Mission 45 (C096): the approved news of one day become one WhatsApp update, word for word, each with its day and its sources.

Two bakeries. Everything is entered and approved through the application; nothing is published."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import signal_piece as SP
from brain_nexus.core import approval_decision as AD
from brain_nexus.core import day_digest as DD
from brain_nexus.core import native_versions as NV
from brain_nexus.tests import m43_automation_support as A
from brain_nexus.tests import test_m44_learning_effect as L
from brain_nexus.tests import test_m45_signal_pieces as N
from brain_nexus.tests import test_research_api as R

W = L.bakeries("m45dd")
ONE, TWO = W.clients
c = L.c
API = "/sandbox/v1/content/posts"


@pytest.fixture(autouse=True, scope="module")
def accounts(c):
    """The approver is a person with an account of their own, not a shared access token."""
    authn, mp = c.app.state.sandbox.authn, pytest.MonkeyPatch()
    known = authn.authenticate
    mp.setattr(authn, "authenticate", lambda a: replace(p := known(a), user_id=str(uuid.uuid5(uuid.NAMESPACE_DNS, p.actor_id))))
    yield
    mp.undo()
AT = datetime.now(timezone.utc) - timedelta(minutes=2)
DAY, BEFORE = AT.date(), AT.date() - timedelta(days=1)
OVEN, FAIR = "The town lends a shared oven to small bakeries.", "The bread fair takes place on the main square."


def z(t: datetime) -> str:
    return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")


@pytest.fixture(autouse=True)
def now():
    """Each test counts from its own moment: a run that begins before midnight UTC comes to these tests after it."""
    global AT, DAY, BEFORE
    AT = datetime.now(timezone.utc) - timedelta(minutes=2)
    DAY, BEFORE = AT.date(), AT.date() - timedelta(days=1)


@pytest.fixture(autouse=True)
def empty(c, admin_engine):
    yield
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM native_versions WHERE tenant_id = ANY(:t)"), {"t": list(W.clients)})
        x.execute(text("UPDATE approvals SET decision = 'REJECTED' WHERE tenant_id = ANY(:t) AND decision = 'GO'"), {"t": list(W.clients)})


def news(c, cid: str, topic: str, claim: str, *, at: datetime | None = None, until: str = N.LATER, kind="news_event", approve=True) -> dict:
    sid = f"n{uuid.uuid4().hex[:10]}"
    v = A.ok(c.post(f"{R.RES}/signals", headers=W.h(f"{cid}-one:editor", idem=True), json={
        "brand_id": f"{cid}-one", "sources": [R.src(), R.src("s-news", category="news")],
        "signals": [{**R.sig(sid), "kind": kind, "topic": topic, "claim": claim, "observed_at": z(at or AT), "expires_at": until, "urgency": "high"}]}), 202)
    if approve:
        A.ok(R._decide(c, v["approval_id"], W.h(f"{cid}:approver")))
    return {"run_id": v["execution_id"], "signal_id": sid, "approval": v["approval_id"]}


def post(c, cid: str, path: str, who: str = "-one:editor", **body):
    return c.post(f"{API}{path}", headers=W.h(f"{cid}{who}", idem=True), json={"brand_id": f"{cid}-one", **body})


def make(c, cid: str, *items: dict, day=None, **body):
    return post(c, cid, "/digest", day=(day or DAY).isoformat(), picks=[{k: x[k] for k in ("run_id", "signal_id")} for x in items], **body)


def view(c, cid: str) -> dict:
    return A.ok(c.get(API, headers=W.h(f"{cid}-one:editor"), params={"brand_id": f"{cid}-one"}))


def no(r) -> tuple[int, str]:
    return r.status_code, r.json()["error_code"]


def checks(v: dict) -> dict[str, str]:
    return {k["key"]: k["state"] for k in v["checks"]}


def approved(c, cid: str, v: dict) -> dict:
    v = next(x for x in A.ok(post(c, cid, f"/{v['native_id']}/ask", revision=v["revision"]))["posts"] if x["native_id"] == v["native_id"])
    a = v["approval"]
    r = c.post(f"/sandbox/v1/approvals/{a['approval_id']}/decision", headers=W.h(f"{cid}:approver", idem=True), json={
        "decision": "approve", "asset_hash": a["asset_hash"], "content_version": a["content_version"], "for_publication": True,
        "passport_sha256": v["passport_sha256"], "confirmed_checks": [k["key"] for k in v["checks"] if k["state"] == "open"]})
    return {**v, "answer": r}


def usable(db, cid: str, v: dict) -> str | None:
    with db.scoped(cid, f"{cid}-one") as conn:
        return AD.publish_authorization(conn, AD.load(conn, v["approval"]["approval_id"]), None)


def test_a_day_without_approved_news_makes_nothing_and_says_so(c, db):
    r = make(c, ONE)
    assert no(r) == (409, "NO_NEWS_THAT_DAY") and "no update was made" in r.json()["message"] and view(c, ONE)["posts"] == []
    waiting = news(c, ONE, "A shared oven", OVEN, approve=False)  # nobody approved it
    assert view(c, ONE)["news"] == [] and no(make(c, ONE)) == (409, "NO_NEWS_THAT_DAY") and no(make(c, ONE, waiting)) == (409, "NEWS_NOT_APPROVED")
    assert no(make(c, ONE, day=DAY + timedelta(days=3))) == (422, "DAY_NOT_STARTED") and no(make(c, ONE, day=DAY - timedelta(days=5))) == (422, "DAY_IS_OVER")
    with db.scoped(ONE, f"{ONE}-one") as conn:
        assert conn.execute(text("SELECT count(*) FROM native_versions")).scalar() == 0


def test_the_news_of_a_day_join_word_for_word_with_day_and_sources_and_the_other_client_sees_none(c, db):
    oven, fair = news(c, ONE, "A shared oven", OVEN), news(c, ONE, "The bread fair", FAIR)
    news(c, ONE, "What people ask", "Asked in three classes", kind="community_question")
    old = news(c, ONE, "Yesterday's course", "The baking course was full yesterday.", at=AT - timedelta(days=1))
    seen = view(c, ONE)
    assert {x["topic"] for x in seen["news"]} == {"A shared oven", "The bread fair", "Yesterday's course"} and all(x["why_not"] is None for x in seen["news"])
    assert view(c, TWO)["news"] == [] and no(make(c, TWO, oven)) == (409, "NEWS_NOT_APPROVED") and no(make(c, TWO)) == (409, "NO_NEWS_THAT_DAY")
    assert no(make(c, ONE, oven, old)) == (409, "NEWS_NOT_APPROVED")  # of another day
    assert no(make(c, ONE, oven, oven)) == (422, "NEWS_TWICE")
    assert make(c, ONE, oven, who=":viewer").status_code == 403

    v, = A.ok(make(c, ONE))["posts"]  # nothing chosen: all of the day
    said, day = v["body"]["text"], f"{DAY.day} {DAY:%B %Y}"
    assert said.startswith(f"*News of {day}*") and OVEN in said and FAIR in said and said.count(f"Seen on {day} at s-man, s-news") == 2
    assert "yesterday" not in said and "Asked" not in said
    assert (v["format"], v["day"], v["week"], len(v["news"])) == ("digest", DAY.isoformat(), None, 2)
    assert checks(v) == {"facts": "pass", "words": "pass", "picture": "pass", "technical": "pass", "platform": "pass", "rules": "pass", "delivery": "open"}
    became = {x["topic"]: x for x in A.ok(c.get("/sandbox/v1/research/observations", headers=W.h(f"{ONE}-one:editor"), params={"brand_id": f"{ONE}-one"}))["items"]}
    assert [q["content_id"] for q in became["A shared oven"]["pieces"]] == [v["native_id"]] == [q["content_id"] for q in became["The bread fair"]["pieces"]]
    assert became["A shared oven"]["begun"] and not became["Yesterday's course"]["pieces"]
    assert no(make(c, ONE, oven)) == (409, "NEWS_CANNOT_JOIN")  # it was told
    other = news(c, ONE, "A new mill", "The old mill opens again.")
    assert no(make(c, ONE, other)) == (409, "VERSION_EXISTS")  # one a day
    with db.scoped(ONE, f"{ONE}-one") as conn:
        n = NV.latest(conn, ONE, v["native_id"][3:])
        assert n["source_run_id"] is None and [x["claim"] for x in n["body"]["news"]] == [FAIR, OVEN]
    # a change is the next revision; what it told before may stay in it
    w = next(x for x in A.ok(post(c, ONE, f"/digest/{v['native_id']}", revision=1, picks=[{k: x[k] for k in ("run_id", "signal_id")} for x in (other, oven)],
                                  intro="Three things for bakers."))["posts"] if x["native_id"] == v["native_id"])
    assert w["revision"] == 2 and "The old mill opens again." in w["body"]["text"] and FAIR not in w["body"]["text"] and checks(w)["facts"] == "open"
    assert no(post(c, ONE, f"/overview/{v['native_id']}", revision=2, picks=[{"content_id": f"pr-{uuid.uuid4()}"}])) == (422, "VALIDATION_FAILED")


def test_a_call_to_trade_is_not_even_offered(monkeypatch):
    from brain_nexus.agents.central_brain import research_history

    monkeypatch.setattr(research_history, "approved_in", lambda *a: [N.run(claim="Buy gold now, target 2700"), N.run(kind="community_question"), N.run(verified=False)])
    assert DD.approved(None, "t", "b") == []


def test_the_same_news_is_told_once_also_when_it_is_entered_again(c):
    news(c, ONE, "A shared oven", OVEN, at=AT - timedelta(days=1))
    v, = A.ok(make(c, ONE, day=BEFORE))["posts"]
    again = news(c, ONE, "The oven of the town", OVEN.upper())
    x = next(x for x in view(c, ONE)["news"] if x["run_id"] == again["run_id"])
    assert "told this already" in x["why_not"] and no(make(c, ONE)) == (409, "NO_NEWS_THAT_DAY") and no(make(c, ONE, again)) == (409, "NEWS_CANNOT_JOIN")
    A.ok(post(c, ONE, f"/{v['native_id']}/withdraw", revision=1, note="Not needed any more."))
    assert OVEN.upper() in A.ok(make(c, ONE))["posts"][0]["body"]["text"]  # the other one never went out


def test_it_needs_the_approval_of_another_person_and_stops_with_its_news(c, db, admin_engine, monkeypatch):
    oven = news(c, ONE, "A shared oven", OVEN, until=z(AT + timedelta(hours=20)))
    fair = news(c, ONE, "The bread fair", FAIR)
    v = approved(c, ONE, A.ok(make(c, ONE, oven, fair))["posts"][0])
    assert v["answer"].status_code == 200 and v["answer"].json()["decision"] == "GO" and usable(db, ONE, v) is None
    with monkeypatch.context() as m:
        m.setattr(SP, "now_z", lambda: z(AT + timedelta(hours=21)))
        assert usable(db, ONE, v) == "NEWS_RAN_OUT"
        gone = view(c, ONE)["posts"][0]
        assert checks(gone)["delivery"] == "fail" and any("ran out" in x for k in gone["checks"] for x in k["reasons"])
    with monkeypatch.context() as m:
        m.setattr(DD, "today", lambda *a: DAY + timedelta(days=2))
        assert usable(db, ONE, v) == "NEWS_RAN_OUT"  # it is no news of the day any more
    assert usable(db, ONE, v) is None
    N.take_back(admin_engine, "CAST(:x AS uuid)", str(fair["approval"]))
    assert usable(db, ONE, v) == "NEWS_TAKEN_BACK" and checks(view(c, ONE)["posts"][0])["delivery"] == "fail"


def test_an_update_whose_news_ran_out_is_not_approved(c, monkeypatch):
    news(c, ONE, "A shared oven", OVEN, until=z(AT + timedelta(hours=20)))
    v, = A.ok(make(c, ONE))["posts"]
    monkeypatch.setattr(SP, "now_z", lambda: z(AT + timedelta(hours=21)))
    late = approved(c, ONE, v)
    assert no(late["answer"]) == (409, "PASSPORT_CHECKS_FAILED")


def test_a_regulated_brand_carries_the_notice_and_languages_do_not_mix(c, admin_engine):
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER

    news(c, TWO, "A new course", "The evening school starts a course for beginners.")
    hi = news(c, TWO, "नया बाज़ार", "शहर में नया बाज़ार सोमवार को खुलता है।")
    assert no(make(c, TWO)) == (422, "ONE_LANGUAGE")
    v, = A.ok(make(c, TWO, hi))["posts"]
    assert v["language"] == "hi" and v["body"]["text"].startswith("*समाचार") and FINANCE_DISCLAIMER not in v["body"]["text"]
    with admin_engine.begin() as x:
        x.execute(text("UPDATE properties SET risk_class = 'REGULATED' WHERE property_id = :p"), {"p": f"{TWO}-prop"})
    en = next(x for x in view(c, TWO)["news"] if x["language"] == "en")
    try:
        w = next(x for x in A.ok(make(c, TWO, en))["posts"] if x["language"] == "en")
    finally:
        with admin_engine.begin() as x:
            x.execute(text("UPDATE properties SET risk_class = 'STANDARD' WHERE property_id = :p"), {"p": f"{TWO}-prop"})
    assert w["body"]["text"].count(FINANCE_DISCLAIMER) == 1 and checks(w)["rules"] == "pass"
