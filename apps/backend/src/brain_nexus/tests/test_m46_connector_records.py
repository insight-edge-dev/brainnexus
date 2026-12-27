"""Mission 46 (T07, PLAN-08): one approved record for each connector, asked by the code that lets it run. Nothing leaves this computer:
the other side is a stand-in, and the terms are made up."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.connectors import egress as eg
from brain_nexus.core import connector_records as CR
from brain_nexus.publishing.youtube.transport import ConnectOnlyTransport, TransportDisabled
from brain_nexus.sandbox import knowledge_collectors as KC
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.m44_support import forget_connectors, record_connector
from brain_nexus.tests.test_m45_guardian_db import OP, TABLE, A, G, H, ok

FEED = "knowledge_rss"
SERVER = {"BN_ENV": "production"}
TOKEN, REVOKE = "https://oauth2.googleapis.com/token", "https://oauth2.googleapis.com/revoke"


def today():
    return datetime.now(timezone.utc).date()


def entry(**kw) -> dict:
    return {"may": ["read"], "what": "Headlines of public feeds.", "terms_url": "https://terms.example/feeds", "terms_read_on": today().isoformat(),
            "terms": "Allowed with the name of the source.", "until": (today() + timedelta(days=90)).isoformat(), "person_name": "Test Person", **kw}


@pytest.fixture(autouse=True)
def clean(admin_engine):
    forget_connectors(admin_engine)
    yield
    forget_connectors(admin_engine)


@pytest.fixture(scope="module")
def c(db, settings):
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client


def state(c, key=FEED, who="one") -> dict:
    return next(x for x in ok(c.get(f"{G}/connectors", headers=H(who)))["items"] if x["connector_id"] == key)


def send(c, what: str, body: dict, who="one", key=FEED, code=200) -> dict:
    return ok(c.post(f"{G}/connectors/{key}/{what}", headers=H(who), json=body), code)


def test_one_records_another_approves_and_one_is_enough_to_stop(c, db):
    ask = CR.asker(db)
    assert {x["state"] for x in ok(c.get(f"{G}/connectors", headers=H("one")))["items"]} == {"none"}  # nothing is approved as shipped
    assert ask(FEED, "read")[0] == CR.NONE
    x = send(c, "records", entry(), code=201)
    assert (x["state"], x["you_may_decide"], x["counts"]) == ("waiting", False, None) and ask(FEED, "read")[0] == CR.NONE
    review = {"record_id": x["waits"]["record_id"], "approve": True, "person_name": "Second Person", "reason": "I read the terms too"}
    assert send(c, "review", review, code=403)["error_code"] == "SELF_APPROVAL"
    assert send(c, "records", entry(), who="two", code=409)["error_code"] == "ALREADY_WAITING"
    assert state(c, who="two")["you_may_decide"]
    x = send(c, "review", review, who="two")
    assert (x["state"], x["counts"]["decided_person"], x["waits"]) == ("approved", "Second Person", None) and ask(FEED, "read") is None
    assert ask(FEED, "send")[0] == CR.NOT_THIS and ask("knowledge_public_api", "read")[0] == CR.NONE and ask("made_up_one", "read")[0] == CR.UNKNOWN
    assert send(c, "review", review, who="three", code=409)["error_code"] == "ALREADY_DECIDED"
    # a renewal that waits or is refused changes nothing about the one that counts
    n = send(c, "records", entry(terms="Read again: the same."), who="two", code=201)
    assert n["state"] == "approved" and n["waits"] and ask(FEED, "read") is None
    send(c, "review", {**review, "record_id": n["waits"]["record_id"], "approve": False}, who="one")
    assert ask(FEED, "read") is None
    x = send(c, "stop", {"person_name": "Test Person", "reason": "The terms changed"})
    assert (x["state"], x["counts"], x["history"][-1]["stopped_person"]) == ("stopped", None, "Test Person") and ask(FEED, "read")[0] == CR.NONE
    assert send(c, "stop", {"person_name": "Test Person", "reason": "The terms changed"}, code=409)["error_code"] == "NOTHING_TO_STOP"
    x = send(c, "records", entry(), code=201)
    send(c, "stop", {"person_name": "Test Person", "reason": "Not like this"})
    assert send(c, "review", {**review, "record_id": x["waits"]["record_id"]}, who="two", code=409)["error_code"] == "ALREADY_DECIDED"


def test_who_and_what_is_refused(c):
    for who in (f"{A}:admin", f"{A}:author", f"{A}:viewer", "bot"):
        assert c.get(f"{G}/connectors", headers=H(who)).status_code == 403
        assert c.post(f"{G}/connectors/{FEED}/records", headers=H(who), json=entry()).status_code == 403
    day = lambda n: (today() + timedelta(days=n)).isoformat()  # noqa: E731
    for bad in ({"may": ["send"]}, {"may": []}, {"terms_url": "http://terms.example/x"}, {"terms_url": "https://a:b@terms.example/"}, {"terms_read_on": day(-31)}, {"terms_read_on": day(3)},
                {"until": day(-1)}, {"until": day(367)}, {"terms": "short"}, {"person_name": " "}, {"more": 1}):
        send(c, "records", entry(**bad), code=422)
    send(c, "records", entry(), key="made_up_one", code=404)
    assert state(c)["history"] == []


def test_the_last_day_counts_and_the_day_after_does_not(db, admin_engine, c):
    record_connector(admin_engine, FEED, until=today())
    with db.scoped(OP) as conn:
        assert CR.refusal(conn, FEED, "read") is None and CR.refusal(conn, FEED, "read", today() + timedelta(days=1))[0] == CR.ENDED
    assert state(c)["state"] == "ends_soon"
    forget_connectors(admin_engine)
    record_connector(admin_engine, FEED, until=today() - timedelta(days=1))
    assert state(c)["state"] == "ended" and CR.asker(db)(FEED, "read")[0] == CR.ENDED


def test_records_that_cannot_be_read_are_a_no():
    class Broken:
        def scoped(self, *_a):
            raise RuntimeError("no database")

    assert CR.asker(Broken())(FEED, "read")[0] == CR.NONE


# ---- the code that lets a connector run --------------------------------------------------------------------------------------------------
class Feed:
    def __init__(self):
        self.asked = 0

    def request(self, **_kw):
        self.asked += 1
        return eg.RawResponse(200, {"content-type": "application/xml"}, b"<rss/>")


def test_a_reader_of_feeds_asks_for_its_record_at_every_request(db, admin_engine, monkeypatch):
    monkeypatch.setenv(eg.ENABLE_ENV, "1")
    f, feed = KC.default_egress(db), Feed()
    f.policies = {FEED: eg.ConnectorEgressPolicy(FEED, frozenset({"news.example.org"}))}
    f.transport, f.resolver = feed, lambda _h, _p: ["93.184.216.34"]
    fetch = lambda: f.fetch(FEED, "https://news.example.org/feed")  # noqa: E731
    for back, code in ((None, CR.NONE), ({"decision": None}, CR.NONE), ({"decision": "REFUSED"}, CR.NONE), ({"until": today() - timedelta(days=1)}, CR.ENDED), ({"may": ("send",)}, CR.NOT_THIS)):
        forget_connectors(admin_engine)
        if back is not None:
            record_connector(admin_engine, FEED, **back)
        with pytest.raises(eg.EgressRefused) as e:
            fetch()
        assert e.value.code == code and feed.asked == 0
    record_connector(admin_engine, FEED)
    assert fetch().status == 200 and feed.asked == 1
    forget_connectors(admin_engine)
    with pytest.raises(eg.EgressRefused):
        fetch()
    assert feed.asked == 1


def test_a_real_way_out_that_names_no_record_sends_nothing(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setenv("BN_ENV", "development")
    f = eg.EgressFetcher({FEED: eg.ConnectorEgressPolicy(FEED, frozenset({"news.example.org"}))}, resolver=lambda _h, _p: pytest.fail("asked for an address"), enabled=True)
    with pytest.raises(eg.EgressRefused) as e:
        f.fetch(FEED, "https://news.example.org/feed")
    assert e.value.code == CR.NONE


def test_connecting_a_channel_needs_the_record_and_giving_it_back_does_not(db, admin_engine):
    seen = []

    def google(method, url, **_kw):
        seen.append(url)

    t = ConnectOnlyTransport(True, SERVER, send=google, record=CR.asker(db))
    renew = lambda way: way.request("POST", TOKEN, form={"grant_type": "refresh_token", "refresh_token": "x"})  # noqa: E731
    for way in (t, ConnectOnlyTransport(True, SERVER, send=google)):
        with pytest.raises(TransportDisabled, match="record"):
            renew(way)
        way.request("POST", REVOKE, form={"token": "x"})
    assert seen == [REVOKE, REVOKE]
    record_connector(admin_engine, "youtube")
    renew(t)
    assert seen == [REVOKE, REVOKE, TOKEN]


# ---- the database itself -----------------------------------------------------------------------------------------------------------------
def test_the_database_keeps_records_and_the_second_person(db, admin_engine, c):
    i = record_connector(admin_engine, FEED, decision=None)
    review = ("INSERT INTO connector_records (tenant_id, connector_id, kind, of_record, outcome, reason, person_name, recorded_by) VALUES"
              " (:t, :k, 'review', :i, 'APPROVED', 'a reason', 'Test Person', :by)")
    for key, by, says in ((FEED, "record-writer", "never decide"), ("youtube", "somebody", "no such record")):
        with pytest.raises(DBAPIError, match=says), db.scoped(OP) as conn:
            conn.execute(text(review), {"t": OP, "k": key, "i": i, "by": by})
    for sql in ("UPDATE connector_records SET until = until + 1", "DELETE FROM connector_records"):
        with pytest.raises(DBAPIError), db.scoped(OP) as conn:
            conn.execute(text(sql))
    with db.scoped(A) as conn:
        assert conn.execute(text("SELECT count(*) FROM connector_records")).scalar() == 0  # no client sees them
