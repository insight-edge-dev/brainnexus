"""Mission 48 (B-21): an alert reaches a person outside the application, a person says that they have seen it, and when nobody does another person
hears of it. The way out is real HTTP to a stand-in receiver on this computer; no outside address is asked. Also what is watched since then:
workers a person switched on, how long an order waits in a queue, failed work, and sources that are no longer read."""

from __future__ import annotations

import asyncio
import http.client
import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import receivers as RC
from brain_nexus.core.guardian import work_state as WS
from brain_nexus.core.guardian.capacity import Capacity
from brain_nexus.core.guardian.checks import NAMES, Checks
from brain_nexus.tests.test_m45_guardian_db import G, H, OP, c, no, ok, open_alerts, people, two_clients  # noqa: F401 - fixture
from brain_nexus.workflows import worker_heartbeat as WH

A, B = "m48aa", "m48ab"
people(A, B)
FIRST, SECOND, MINUTE = "first.test", "second.test", timedelta(minutes=1)


def now_() -> datetime:
    return datetime.now(timezone.utc)


@pytest.fixture(scope="module")
def world(c):  # noqa: F811
    return two_clients(c, A, B)


class StandIn:
    """Somebody else's server, on this computer. ``down``: hosts that answer with a fault."""

    def __init__(self):
        self.got: list[tuple[str, str]] = []
        self.down: set[str] = set()
        me = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - the name http.server asks for
                host, words = self.headers["Host"], json.loads(self.rfile.read(int(self.headers["Content-Length"])))["text"]
                bad = host in me.down
                if not bad:
                    me.got.append((host, words))
                self.send_response(500 if bad else 200)
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def post(self, host: str, path: str, body: dict) -> tuple[int, dict]:
        con = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        try:
            con.request("POST", path, json.dumps(body).encode(), {"Content-Type": "application/json", "Host": host})
            r = con.getresponse()
            return r.status, json.loads(r.read())
        finally:
            con.close()

    def words(self, host: str, about: str) -> list[str]:
        return [w for h, w in self.got if h == host and about in w]


def forget(admin_engine) -> None:
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("guardian_deliveries", "guardian_receivers", "guardian_alert_events", "guardian_alerts", "guardian_measurements"):
            x.execute(text(f"DELETE FROM {t}"))


@pytest.fixture
def there(admin_engine, world, monkeypatch):
    forget(admin_engine)
    s = StandIn()
    monkeypatch.setenv(RC.ENABLED_ENV, "1")
    monkeypatch.setenv("BN_ALERT_WEBHOOK", f"https://{FIRST}/hook")
    monkeypatch.setenv("BN_ALERT_WEBHOOK_SECOND", f"https://{SECOND}/hook")
    monkeypatch.setenv(RC.ORIGIN_ENV, "https://app.test")
    yield s
    s.server.shutdown()
    forget(admin_engine)


def add(c, name: str, setting: str, *, on: bool = True, **kw) -> dict:  # noqa: F811
    r = ok(c.post(f"{G}/receivers", headers=H("one"), json={"kind": "webhook", "name": name, "secret_name": setting, "min_severity": "critical", **kw}), 201)
    assert r["enabled"] is False
    return ok(c.post(f"{G}/receivers/{r['receiver_id']}", headers=H("one"), json={"version": 1, "enabled": True, "min_severity": "critical"})) if on else r


STILL = "A worker does not run"


def pass_of(db, settings, there):
    """The whole pass of the Guardian as the worker runs it, with a worker that stands still or runs again."""
    alive = {"now": False}
    parts = {"capacity": Capacity(db, settings, memory=lambda: 50.0, disk=lambda _: 40.0, workers=lambda: ("queue workers: core=0", alive["now"])),
             "receivers": RC.Receivers(db, settings, post=there.post)}
    return alive, Checks(db, settings, **parts)


def test_an_alert_arrives_is_acknowledged_by_a_person_and_otherwise_goes_to_another_one(c, there, db, settings):  # noqa: F811
    add(c, "First person", "BN_ALERT_WEBHOOK")
    two = add(c, "Second person", "BN_ALERT_WEBHOOK_SECOND", step=2, after_minutes=30)
    assert (two["step"], two["after_minutes"]) == (2, 30)
    alive, checks = pass_of(db, settings, there)
    at = now_()
    assert "receivers:" + OP not in checks.run(at)["failed"]
    assert there.words(FIRST, STILL) == [f"[critical] {STILL}\nhttps://app.test/platform/guardian/capacity\nSay that you have seen it: https://app.test/platform/guardian"]
    assert there.words(SECOND, STILL) == []
    checks.run(at + 20 * MINUTE)
    assert len(there.words(FIRST, STILL)) == 1 and there.words(SECOND, STILL) == []  # one notice, one message; the second person still sleeps
    checks.run(at + 32 * MINUTE)
    told = there.words(SECOND, STILL)
    assert len(told) == 1 and told[0].startswith("[critical] Nobody has answered for 3") and STILL in told[0]
    [a] = [x for x in open_alerts(db, OP, "capacity")]
    history = ok(c.get(f"{G}/alerts/{a['alert_id']}", headers=H("two")))["events"]
    assert [e["event"] for e in history] == ["opened", "notified", "escalated"] and history[-1]["detail"]["waited_minutes"] >= 30
    checks.run(at + 40 * MINUTE)
    assert len(there.words(SECOND, STILL)) == 1
    # only a person answers; then nobody is asked again, although the trouble is still there
    no(c.post(f"{G}/alerts/{a['alert_id']}/seen", headers=H("bot")), 403, "HUMAN_REQUIRED")
    seen = ok(c.post(f"{G}/alerts/{a['alert_id']}/seen", headers=H("two")))
    assert seen["seen_by"] == "m45g-two" and seen["state"] == "open"
    before = len(there.words(FIRST, STILL)), len(there.words(SECOND, STILL))
    for h in (2, 5, 30):
        checks.run(at + timedelta(hours=h))
    assert (len(there.words(FIRST, STILL)), len(there.words(SECOND, STILL))) == before
    # the trouble ends by a measurement, comes back as a new alert, and a person who answers in time spares the second one
    alive["now"] = True
    checks.run(at + timedelta(hours=31))
    assert open_alerts(db, OP, "capacity") == []
    alive["now"] = False
    later = now_()
    checks.run(later)
    [b] = open_alerts(db, OP, "capacity")
    assert b["alert_id"] != a["alert_id"] and len(there.words(FIRST, STILL)) == before[0] + 1
    ok(c.post(f"{G}/alerts/{b['alert_id']}/seen", headers=H("one")))
    checks.run(later + 45 * MINUTE)
    assert len(there.words(SECOND, STILL)) == before[1]


def test_a_message_that_does_not_arrive_is_an_alert_and_the_second_person_still_hears(c, there, db, settings):  # noqa: F811
    add(c, "First person", "BN_ALERT_WEBHOOK")
    add(c, "Second person", "BN_ALERT_WEBHOOK_SECOND", step=2, after_minutes=10)
    rc, at = RC.Receivers(db, settings, post=there.post), now_()
    with db.scoped(OP) as conn:
        AL.raise_alert(conn, OP, AL.Finding("sample", "sample.kind", "sample:1", "critical", "Something is wrong"))
    there.down = {FIRST}
    rc.deliver(at)
    assert open_alerts(db, OP, RC.SOURCE) == []  # once can happen
    rc.deliver(at)
    [a] = open_alerts(db, OP, RC.SOURCE)
    assert (a["severity"], a["title"], a["link"]) == ("critical", 'Alerts do not reach "First person"', "/platform/guardian/receivers") and "HTTP_500" in a["detail"]
    item = next(x for x in ok(c.get(f"{G}/receivers", headers=H("one")))["items"] if x["name"] == "First person")
    assert (item["last_delivery"]["result"], item["last_delivery"]["code"]) == ("failed", "HTTP_500")
    for _ in range(RC.TRIES + 2):
        rc.deliver(at)
    with db.scoped(OP) as conn:
        tried = conn.execute(text("SELECT count(*) FROM guardian_deliveries d JOIN guardian_alerts a USING (alert_id) WHERE a.fingerprint='sample:1'")).scalar()
    assert tried == RC.TRIES  # it gives up and says so, it does not knock for ever
    rc.deliver(at + 11 * MINUTE)
    assert len(there.words(SECOND, "Something is wrong")) == 1 and len(there.words(SECOND, "Alerts do not reach")) == 1
    # repaired: the next message arrives and the alert closes by itself
    there.down = set()
    with db.scoped(OP) as conn:
        AL.raise_alert(conn, OP, AL.Finding("sample", "sample.kind", "sample:2", "critical", "Something else is wrong"))
    rc.deliver(at)
    assert there.words(FIRST, "Something else is wrong") and open_alerts(db, OP, RC.SOURCE) == []


def test_sending_without_anybody_to_send_to_is_said_and_off_sends_nothing(c, there, db, settings, monkeypatch):  # noqa: F811
    r = add(c, "First person", "BN_ALERT_WEBHOOK", on=False)
    add(c, "Second person", "BN_ALERT_WEBHOOK_SECOND", step=2, after_minutes=5)
    rc = RC.Receivers(db, settings, post=there.post)
    rc.deliver()
    [a] = open_alerts(db, OP, RC.SOURCE)
    assert a["kind"] == "alert_delivery.nobody" and a["severity"] == "critical"
    ok(c.post(f"{G}/receivers/{r['receiver_id']}", headers=H("one"), json={"version": 1, "enabled": True, "min_severity": "critical"}))
    rc.deliver()
    assert open_alerts(db, OP, RC.SOURCE) == []
    monkeypatch.delenv(RC.ENABLED_ENV)  # as shipped
    with db.scoped(OP) as conn:
        AL.raise_alert(conn, OP, AL.Finding("sample", "sample.kind", "sample:3", "critical", "Something is wrong"))
    there.got.clear()
    assert rc.deliver(now_() + timedelta(hours=3)) == {"delivered": 0, "failed": 0} and there.got == []


def test_a_setting_that_is_missing_is_a_message_that_did_not_arrive(c, there, db, settings, monkeypatch):  # noqa: F811
    add(c, "First person", "BN_ALERT_WEBHOOK")
    monkeypatch.delenv("BN_ALERT_WEBHOOK")
    rc = RC.Receivers(db, settings, post=there.post)
    with db.scoped(OP) as conn:
        AL.raise_alert(conn, OP, AL.Finding("sample", "sample.kind", "sample:4", "critical", "Something is wrong"))
    rc.deliver()
    rc.deliver()
    assert "SETTING_MISSING" in open_alerts(db, OP, RC.SOURCE)[0]["detail"] and there.got == []


def test_a_second_step_waits_a_first_step_does_not(c, there, db):  # noqa: F811
    body = {"kind": "webhook", "name": "Somebody", "secret_name": "BN_ALERT_WEBHOOK"}
    for wrong in ({"step": 2}, {"step": 1, "after_minutes": 30}):
        no(c.post(f"{G}/receivers", headers=H("one"), json={**body, **wrong}), 422, "VALIDATION_FAILED")
    for wrong in ({"step": 2, "after_minutes": 1}, {"step": 3, "after_minutes": 30}, {"step": 2, "after_minutes": 2000}):
        assert c.post(f"{G}/receivers", headers=H("one"), json={**body, **wrong}).status_code == 422
    r = add(c, "Somebody", "BN_ALERT_WEBHOOK", on=False, step=2, after_minutes=15)
    at = f"{G}/receivers/{r['receiver_id']}"
    assert ok(c.post(at, headers=H("one"), json={"version": 1, "enabled": False, "min_severity": "warning", "after_minutes": 60}))["after_minutes"] == 60
    assert ok(c.post(at, headers=H("one"), json={"version": 2, "enabled": True, "min_severity": "warning"}))["after_minutes"] == 60  # left out: as it is
    first = add(c, "At once", "BN_ALERT_WEBHOOK", on=False)
    no(c.post(f"{G}/receivers/{first['receiver_id']}", headers=H("one"), json={"version": 1, "enabled": True, "min_severity": "critical", "after_minutes": 10}), 422,
       "VALIDATION_FAILED")
    for sql in ("UPDATE guardian_receivers SET step = 1", "UPDATE guardian_deliveries SET step = 2", "UPDATE guardian_receivers SET after_minutes = NULL WHERE step = 2"):
        with pytest.raises(DBAPIError), db.scoped(OP) as conn:
            conn.execute(text(sql))


# ---- workers and queues ----------------------------------------------------------------------------------------------------------------
def test_a_worker_that_was_switched_on_is_missed_and_one_that_is_off_is_not(monkeypatch):
    for k in ("BN_WATCH_WORKER_GENERATION", "BN_WATCH_WORKER_PUBLISHER", "BN_RESEARCH_COLLECTION", *(n for _, n in WH.SWITCHED.values())):
        monkeypatch.delenv(k, raising=False)
    assert set(WH._queues()) == set(WH.ROLES)
    monkeypatch.setenv("BN_RESEARCH_COLLECTION", "1")
    monkeypatch.setenv("BN_WATCH_WORKER_GENERATION", "1")
    monkeypatch.setenv("BN_WATCH_WORKER_PUBLISHER", "0")
    q = WH._queues()
    assert (q["research"], q["generation"], "publisher" in q) == ("proto-research", "proto-generation", False)
    words, alive = WH.summarize("queue", {"core": 1, "scheduler": 1, "media": 1, "research": 0})
    assert alive is False and words == "queue workers: core=1 scheduler=1 media=1 research=0 (no live poller: research)"
    assert WH.summarize("queue", {"core": 1, "scheduler": 1, "media": 1, "research": 1})[1] is True


def test_how_long_an_order_waits_is_read_from_temporal():
    from brain_nexus.workflows.worker import connect

    queue, wid = f"proto-m48-{uuid.uuid4().hex[:10]}", f"m48-wait-{uuid.uuid4().hex[:10]}"

    async def go():
        client = await connect()
        h = await client.start_workflow("NobodyDoesThis", id=wid, task_queue=queue, execution_timeout=timedelta(seconds=60))
        try:
            for _ in range(60):
                got = await WH.oldest_waiting(client, client.namespace, {"research": queue, "empty": f"{queue}-none"})
                if got["research"]:
                    return got
                await asyncio.sleep(0.5)
            return got
        finally:
            await h.terminate()

    got = asyncio.run(go())
    assert got["empty"] == 0.0 and got["research"] > 0


def test_an_order_nobody_takes_warns_and_an_unknown_age_closes_nothing(db, settings, there):
    ages: dict = {"now": {"core": 0.0, "research": 20 * 60.0}}
    cap = Capacity(db, settings, memory=lambda: 50.0, disk=lambda _: 40.0, workers=lambda: ("all run", True), queues=lambda: ages["now"])

    def waits() -> list[tuple[str, str]]:
        return [(a["subject_id"], a["severity"]) for a in open_alerts(db, OP, "capacity")]

    cap.check()
    assert waits() == [("research", "warning")]
    for unknown in ({"core": 0.0, "research": None}, None):
        ages["now"] = unknown
        cap.check()
        assert waits() == [("research", "warning")]
    ages["now"] = {"core": 0.0, "research": 61 * 60.0}
    cap.check()
    assert waits() == [("research", "critical")]
    ages["now"] = {"core": 0.0, "research": 0.0}
    cap.check()
    assert waits() == []


# ---- failed work -----------------------------------------------------------------------------------------------------------------------
def test_several_failed_runs_of_a_day_are_an_alert_of_their_client(db, admin_engine, world, there):
    assert [WS.judge(*x) for x in ((0, 0), (2, 2), (3, 20), (3, 11), (5, 12), (5, 9))] == ["ok", "ok", "ok", "warning", "warning", "critical"]
    at = now_()

    def runs(cid: str, status: str, n: int, ago: timedelta = timedelta(hours=1)) -> None:
        with admin_engine.begin() as x:
            for _ in range(n):
                x.execute(text("INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, trigger, idempotency_key, status, created_by, finished_at)"
                               " VALUES (:r, :t, :b, :a, 1, 'manual', :k, :s, 'm48', :f)"),
                          {"r": uuid.uuid4(), "t": cid, "b": f"{cid}-one", "a": world[cid]["automation"], "k": f"m48-{uuid.uuid4()}", "s": status, "f": at - ago})

    runs(A, "failed", 9, timedelta(days=2))  # an older day is another question
    runs(A, "succeeded", 1)
    assert WS.check_failed(db, [A, B], at) == 0
    runs(A, "failed", 3)
    runs(B, "failed", 1)
    assert WS.check_failed(db, [A, B], at) == 1
    [a] = open_alerts(db, A, WS.FAILED)
    assert (a["title"], a["severity"]) == ("3 of 4 runs failed in the last day", "warning") and open_alerts(db, B, WS.FAILED) == []
    with db.scoped(OP) as conn:
        v = conn.execute(text("SELECT value, state FROM guardian_measurements WHERE measure='failed_work' ORDER BY seq DESC LIMIT 1")).one()
    assert (v[0], v[1]) == (4.0, "warning")
    WS.check_failed(db, [A, B], at + timedelta(days=2))
    assert open_alerts(db, A, WS.FAILED) == []


# ---- sources ---------------------------------------------------------------------------------------------------------------------------
def test_a_source_counts_as_late_only_after_a_fair_time():
    now, h = now_(), timedelta(hours=1)
    r = {"last": now - 2 * h, "moved": now - 2 * h, "seconds": 3600, "days": None, "failures": 0}
    assert WS.late(r, now) is None and WS.late({**r, "last": now - 4 * h, "moved": now - 4 * h}, now).startswith("last read")
    assert WS.late({**r, "last": None, "moved": now - 4 * h}, now) == "never read" and WS.late({**r, "last": None}, now) is None
    assert WS.late({**r, "last": now - 90 * h, "moved": now - 90 * h}, now, on_since=now - h) is None  # collection was switched on an hour ago
    assert WS.late({**r, "last": now - 9 * h, "moved": now - 9 * h, "days": 2}, now) is None  # a person said two days
    assert WS.late({**r, "failures": 3}, now) == "failed 3 times in a row"
    assert WS.collecting({}) is False and WS.collecting({"BN_RESEARCH_COLLECTION": "1"}) is True


def test_a_source_nobody_reads_any_more_is_an_alert_only_while_collection_is_on(db, admin_engine, world, there):
    at = now_()
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("INSERT INTO research_sources (tenant_id, brand_id, source_type, name, url, collector, status, fetch_interval_minutes, last_collected_at, created_at, updated_at,"
                       " permission_basis) VALUES (:t, :b, 'rss_feed', 'Fixture feed', 'https://feed.test/x', 'rss', 'active', 60, :l, :l, :l, 'client_supplied')"), {"t": A, "b": f"{A}-one", "l": at - timedelta(hours=9)})
    try:
        def state() -> tuple:
            with db.scoped(OP) as conn:
                return tuple(conn.execute(text("SELECT value, state, detail->>'text' FROM guardian_measurements WHERE measure='collection' ORDER BY seq DESC LIMIT 1")).one())

        assert WS.check_collection(db, [A, B], at - timedelta(hours=5), on=False) == 0
        assert state() == (None, "unknown", "Collection is switched off on this server.") and open_alerts(db, A, WS.COLLECTION) == []
        assert WS.check_collection(db, [A, B], at - timedelta(hours=3), on=True) == 0  # it was switched on two hours before
        assert WS.check_collection(db, [A, B], at, on=True) == 1
        [a] = open_alerts(db, A, WS.COLLECTION)
        assert a["title"] == "1 of 1 sources are not read in time" and "Fixture feed: last read" in a["detail"] and a["brand_id"] == f"{A}-one"
        assert open_alerts(db, B, WS.COLLECTION) == [] and state()[:2] == (1.0, "warning")
        WS.check_collection(db, [A, B], at, on=False)
        assert open_alerts(db, A, WS.COLLECTION) == []
    finally:
        with admin_engine.begin() as x:
            x.execute(text("DELETE FROM research_sources WHERE name='Fixture feed'"))


def test_the_new_checks_have_names_a_person_understands():
    assert {"ends_soon", "failed_work", "collection", "receivers"} <= set(NAMES)
