"""Mission 45, QA501-Q09-04: the weekly challenge of the watchdog with its recorded result, who notices when it fails or does
not happen, and the daily look for unusual figures. The decoy is a real service that is really stopped."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.analytics.watchdog import __main__ as W
from brain_nexus.analytics.watchdog import challenge as CH
from brain_nexus.analytics.watchdog import detector, freeze, incident, registry
from brain_nexus.analytics.watchdog.store import WatchdogStore
from brain_nexus.core.clients import ClientStore
from brain_nexus.core.guardian import measure as ME
from brain_nexus.core.guardian import unusual as UN
from brain_nexus.core.guardian import watchman as WM
from brain_nexus.sandbox.watchdog_router import read_last_challenge, read_watchdog_state
from brain_nexus.tests.m44_support import GUARDIAN

T0 = 1_800_000_000_000
OP, T, NEW = "platform-operator", "m45w", "m45w-new"
STEPS = ["quiet", "noticed", "named", "frozen", "once", "escalated", "person_only", "held"]


# ---- the challenge ----------------------------------------------------------------------------------------------------
def test_the_watchdog_finds_the_outage_it_is_given_and_writes_it_down(tmp_path):
    store = WatchdogStore(tmp_path / "w.sqlite")
    assert CH.last(store) is None and CH.due(store, T0) and W.status(store)["challenge"] is None and "challenge" not in W.metrics_text(store, None)
    r = CH.run(store, T0)
    assert r["passed"] and [s["step"] for s in r["steps"]] == STEPS and all(s["ok"] for s in r["steps"]), r
    # nothing of the real watchdog was touched: one entry of the journal and no service, incident, freeze or message
    assert [e["kind"] for e in store.events()] == [CH.PASSED]
    assert registry.services(store) == incident.incidents(store) == freeze.active(store) == store.rows("SELECT * FROM notifications") == []
    assert CH.last(store) == {"at_ms": T0, "passed": True, "failed_steps": []} == W.status(store)["challenge"]
    assert not CH.due(store, T0 + CH.EVERY_MS - 1) and CH.due(store, T0 + CH.EVERY_MS)
    assert "bn_watchdog_challenge_passed 1" in W.metrics_text(store, None)
    with pytest.raises(sqlite3.DatabaseError), store.tx() as c:  # the result cannot be changed afterwards
        c.execute("UPDATE events SET kind = 'challenge.failed'")


def test_a_watchdog_that_does_not_notice_fails_and_is_tried_again_the_next_day(monkeypatch):
    store = WatchdogStore(":memory:")
    monkeypatch.setattr(detector, "assess", lambda *_a: None)  # blind
    r = CH.run(store, T0)
    assert r["passed"] is False and [(s["step"], s["ok"]) for s in r["steps"]] == [("quiet", True), ("noticed", False)]
    assert CH.last(store) == {"at_ms": T0, "passed": False, "failed_steps": ["noticed"]} and "bn_watchdog_challenge_passed 0" in W.metrics_text(store, None)
    assert not CH.due(store, T0 + CH.AGAIN_MS - 1) and CH.due(store, T0 + CH.AGAIN_MS)
    monkeypatch.undo()

    monkeypatch.setattr(freeze, "covers", lambda *_a: True)  # closes everything instead of one place
    assert CH.run(store, T0 + 1)["passed"] is False
    assert CH.last(store)["failed_steps"] == ["frozen"]
    monkeypatch.undo()

    class Broken:
        def start(self):
            raise OSError("no port")

        def stop(self):
            return None

    r = CH.run(store, T0 + 2, decoy=Broken())
    assert r["passed"] is False and r["steps"] == [{"step": "stopped", "ok": False, "text": "the challenge broke off with OSError"}]
    assert CH.run(store, T0 + 3)["passed"]


def test_the_running_watchdog_challenges_itself_once_and_a_person_can_ask_for_it(tmp_path, monkeypatch, capsys):
    cfg, state = tmp_path / "c.json", tmp_path / "w.sqlite"
    cfg.write_text(json.dumps({"tick_s": 0.01, "sinks": [{"kind": "mock", "name": "t"}], "services": []}))
    ticks = []

    def tick(*_a):
        ticks.append(1)
        if len(ticks) == 4:
            raise KeyboardInterrupt
        return {"findings": [], "escalations": [], "at_ms": W.now_ms()}

    monkeypatch.setattr(W, "tick", tick)
    monkeypatch.setattr(W.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(W, "serve_status", lambda *_a: None)
    with pytest.raises(KeyboardInterrupt):
        W.run(WatchdogStore(state), W.load_config(str(cfg)), 0, once=False)
    assert capsys.readouterr().out.count(CH.PASSED) == 1 and len(WatchdogStore(state).events(CH.PASSED)) == 1  # due once, not at every turn
    assert W.main(["challenge", "--config", str(cfg), "--state", str(state)]) == 0
    assert json.loads(capsys.readouterr().out)["passed"] and len(WatchdogStore(state).events(CH.PASSED)) == 2
    monkeypatch.setattr(detector, "assess", lambda *_a: None)
    assert W.main(["challenge", "--config", str(cfg), "--state", str(state)]) == 1


def test_the_journal_is_read_where_the_folder_cannot_be_written(tmp_path):
    """On a server the application sees the watchdog's folder read only."""
    folder = tmp_path / "ro"
    store = WatchdogStore(folder / "w.sqlite")
    registry.register(store, registry.ExpectedService(service_id="api", target="http://127.0.0.1:9/", cadence_s=60, grace_s=60, start_delay_s=0,
                                                      owner_role="somebody", escalation=("next",)), actor="t", now_ms=T0)
    CH.run(store, T0)
    path = folder / "w.sqlite"
    assert not (folder / "w.sqlite-wal").exists()
    os.chmod(path, 0o444)
    os.chmod(folder, 0o555)
    try:
        assert read_last_challenge(str(path)) == (True, {"at": datetime.fromtimestamp(T0 / 1000, tz=timezone.utc), "passed": True, "failed_steps": []})
        assert read_watchdog_state(str(path), T0 + 1000)["status"] == "OK"
    finally:
        os.chmod(folder, 0o755)
        os.chmod(path, 0o644)


# ---- who notices ----------------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def clients(db, settings, admin_engine):
    ClientStore(db, settings).ensure_operator()
    with admin_engine.begin() as c:
        for t, days in ((T, 60), (NEW, 5)):
            c.execute(text("INSERT INTO tenants (tenant_id, name, created_at) VALUES (:t, :t, now() - make_interval(days => :d)) ON CONFLICT DO NOTHING"),
                      {"t": t, "d": days})
            c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, :b) ON CONFLICT DO NOTHING"), {"b": f"{t}-one", "t": t})
    yield [T, NEW]
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for table in ("access_refusals", "provider_requests", *GUARDIAN):
            c.execute(text(f"DELETE FROM {table} WHERE tenant_id IN (:o, :a, :b)"), {"o": OP, "a": T, "b": NEW})


def alerts(db, source: str) -> dict[str, dict]:
    with db.scoped(OP) as conn:
        return {r["fingerprint"]: dict(r) for r in conn.execute(text(
            "SELECT * FROM guardian_alerts WHERE tenant_id=:t AND source=:s AND state='open'"), {"t": OP, "s": source}).mappings()}


def newest(db, *names: str, now: datetime | None = None) -> dict[str, dict]:
    with db.scoped(OP) as conn:
        return {f"{r['measure']}": r for r in ME.latest(conn, OP, list(names), fresh_s=1e9, now=now)}


def test_a_failed_or_missing_challenge_warns_and_a_passed_one_closes_it(clients, db, tmp_path):
    now = datetime.now(timezone.utc)
    ms, path = int(now.timestamp() * 1000), tmp_path / "w.sqlite"
    env = {"BN_WATCHDOG_STATE": str(path)}
    # not told where the watchdog is: not known, which is not "fine" and not an alarm either
    assert WM.check(db, now, {}) == 0 and alerts(db, WM.SOURCE) == {}
    assert {k: v["state"] for k, v in newest(db, "watchdog_alive", "watchdog_challenge").items()} == {"watchdog_alive": "unknown", "watchdog_challenge": "unknown"}
    # told, but it is not there
    assert WM.check(db, now, env) == 1 and alerts(db, WM.SOURCE)["watchdog:alive"]["severity"] == "critical"
    store = WatchdogStore(path)
    registry.register(store, registry.ExpectedService(service_id="api", target="http://127.0.0.1:9/", cadence_s=60, grace_s=60, start_delay_s=0,
                                                      owner_role="somebody", escalation=("next",)), actor="t", now_ms=ms)
    WM.check(db, now, env)
    a = alerts(db, WM.SOURCE)
    assert set(a) == {"watchdog:challenge"} and "never put to the test" in a["watchdog:challenge"]["detail"]
    with store.tx() as c:
        store.journal(c, ms, CH.FAILED, {"steps": [{"step": "noticed", "ok": False, "text": "x"}]})
    WM.check(db, now, env)
    a = alerts(db, WM.SOURCE)["watchdog:challenge"]
    assert a["severity"] == "critical" and "a stopped service was not noticed" in a["detail"]
    path.rename(path.with_suffix(".away"))  # what cannot be read is not good again
    WM.check(db, now, env)
    assert set(alerts(db, WM.SOURCE)) == {"watchdog:alive", "watchdog:challenge"}
    path.with_suffix(".away").rename(path)
    assert CH.run(store, ms)["passed"] and WM.check(db, now, env) == 0 and alerts(db, WM.SOURCE) == {}
    assert newest(db, "watchdog_challenge")["watchdog_challenge"]["state"] == "ok"
    # nine days later the watchdog has been silent and no challenge took place
    assert WM.check(db, now + timedelta(days=9), env) == 2
    a = alerts(db, WM.SOURCE)
    assert a["watchdog:challenge"]["severity"] == "warning" and "overdue" in a["watchdog:challenge"]["detail"] and a["watchdog:alive"]["severity"] == "critical"
    WM.check(db, now, env)


# ---- the daily look -----------------------------------------------------------------------------------------------------
def test_the_rule_for_unusual():
    steady = [10.0, 12, 9, 11, 10, 13, 8, 10, 11, 12, 10, 9, 10, 11]
    assert UN.judge(steady, 40, 10) == ("high", 10) and UN.judge(steady, 29, 10) == ("ok", 10)  # less than three times
    assert UN.judge(steady, 0, 10) == ("low", 10) and UN.judge(steady, 1, 10)[0] == "ok"
    assert UN.judge([0.0] * 14, 4, 5)[0] == "ok" and UN.judge([0.0] * 14, 5, 5)[0] == "high"  # a few of something new are no question
    assert UN.judge([*steady, 50], 45, 10)[0] == "ok"  # such a day was there before
    week = [10.0, 10, 10, 10, 10, 0, 0] * 4
    assert UN.judge(week, 0, 5)[0] == "ok"  # it rests every weekend
    assert UN.judge(steady[:13], 1000, 1) == ("unknown", None)


def orders(admin_engine, tenant: str, day, n: int, cost: int = 100_000) -> None:
    at = datetime(day.year, day.month, day.day, 12, tzinfo=timezone.utc)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO provider_requests (tenant_id, brand_id, provider_id, operation, idempotency_key, correlation_id, state, charge_status,"
                       " cost_microcredits, synthetic, created_at, updated_at) SELECT :t, :b, 'openai', 'text', :k || g, 'm45w', 'SUCCEEDED', 'CONFIRMED', :c,"
                       " false, :at, :at FROM generate_series(1, :n) g"), {"t": tenant, "b": f"{tenant}-one", "k": f"m45w-{uuid.uuid4()}-", "c": cost, "at": at, "n": n})


def test_an_unusual_day_is_named_once_and_missed_days_are_looked_at_later(clients, db, admin_engine):
    today = datetime(2026, 12, 20, 3, tzinfo=timezone.utc)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE tenants SET created_at = CASE tenant_id WHEN :a THEN CAST('2026-10-01' AS timestamptz) ELSE '2026-12-12' END"
                       " WHERE tenant_id IN (:a, :b)"), {"a": T, "b": NEW})
    y = today.date() - timedelta(days=1)
    for n in range(1, 29):
        orders(admin_engine, T, y - timedelta(days=n), 4)
    orders(admin_engine, T, y, 40)  # ten times the usual
    orders(admin_engine, NEW, y, 500)  # five days old: nobody can say what is usual there
    assert UN.check(db, clients, today) == 2
    a = alerts(db, UN.SOURCE)
    assert set(a) == {f"unusual:{T}:orders", f"unusual:{T}:spent"} and a[f"unusual:{T}:orders"]["severity"] == "warning"
    assert "40 on this day, 4 is usual" in a[f"unusual:{T}:orders"]["detail"] and a[f"unusual:{T}:orders"]["title"] == f"Unusual on 19 December: orders to providers of {T}"
    look = newest(db, UN.LOOK, now=today)[UN.LOOK]
    assert (look["value"], look["state"], look["detail"]["day"]) == (2, "warning", "2026-12-19") and look["detail"]["not_judged"] == len(UN.NAMES)
    assert "6 not judged: these clients have less than 14 days" in look["detail"]["text"]
    with db.scoped(OP) as conn:
        kept = {(r[0], r[1]): r for r in conn.execute(text("SELECT measure, subject, value, state, detail FROM guardian_measurements WHERE"
                                                           " tenant_id=:o AND measure LIKE 'day\\_%'"), {"o": OP})}
    assert len(kept) == len(UN.NAMES) * 2 and kept[("day_orders", T)].value == 40 and kept[("day_orders", T)].detail["usual"] == 4
    assert kept[("day_orders", NEW)].state == "unknown" and kept[("day_orders", NEW)].value == 500

    # the next passes of the same day look at nothing again, and close nothing
    orders(admin_engine, T, y, 500)
    assert UN.check(db, clients, today + timedelta(hours=5)) == 2 and set(alerts(db, UN.SOURCE)) == set(a)
    with db.scoped(OP) as conn:
        assert conn.execute(text("SELECT count(*) FROM guardian_measurements WHERE tenant_id=:o AND measure='day_orders'"), {"o": OP}).scalar() == 2

    # the checks stood still for two days, and on the first of them everything had stopped
    orders(admin_engine, T, y + timedelta(days=2), 4)
    assert UN.check(db, clients, today + timedelta(days=2)) == 0  # 4 orders are too few for "nothing at all" to be a question
    assert alerts(db, UN.SOURCE) == {}
    with db.scoped(OP) as conn:
        assert conn.execute(text("SELECT count(*) FROM guardian_measurements WHERE tenant_id=:o AND measure='day_orders' AND subject=:t"),
                            {"o": OP, "t": T}).scalar() == 3
    # after a long pause the last week is looked at, and what was not is said
    UN.check(db, clients, today + timedelta(days=20))
    look = newest(db, UN.LOOK, now=today)[UN.LOOK]
    assert look["detail"]["skipped"] == 11 and "11 earlier day(s) were not looked at" in look["detail"]["text"]
