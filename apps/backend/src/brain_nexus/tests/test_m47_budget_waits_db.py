"""Mission 47 (PROPOSED ADR-0079): what happens when a budget is reached. An automation waits with a plain reason and goes on by itself in a new period
or when a person raises the amount; a person's pause never ends by itself; each warning is given once. Throwaway database, stand-in providers in this
process: no key, no provider, no spend."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian.checks import relaunch_waiting
from brain_nexus.core.spending_budgets import WAIT, SpendingBudgets, waits_for_money
from brain_nexus.tests.m47_budgets import budgets_page, clear, order
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, calls, fakes, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_automation_spending_db import PLAN, robot  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_client_spending_db import change, paid  # noqa: F401 - fixture
from brain_nexus.workflows.automation import execution as EX
from brain_nexus.workflows.automation.places import Queue
from brain_nexus.workflows.automation.store import AutomationStore


@pytest.fixture
def page(monkeypatch, db, settings, admin_engine):
    clear(admin_engine)
    yield budgets_page(monkeypatch, db, settings)
    clear(admin_engine)


@pytest.fixture
def waiting(page, robot, admin_engine, db, settings):  # noqa: F811
    """An automation with everything it needs but room in a budget: one scheduled run of it was started and waits."""
    def make(tag: str, period: str = "month", scope_: str = "client"):
        x = robot(tag)
        x.allow()
        x.standing(x.autos[0])
        x.most = sum(x.asks()[0].values())
        x.target = {"client": {"client_id": x.tn}, "automation": {"client_id": x.tn, "brand_id": x.b, "automation_id": x.autos[0]}}[scope_]
        page.put(scope_, x.most - 1, period, **x.target)
        x.store, x.run = AutomationStore(db, settings), str(uuid.uuid4())
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO client_entitlements (tenant_id, updated_by) VALUES (:t, 'm47') ON CONFLICT DO NOTHING"), {"t": x.tn})
            c.execute(text("UPDATE automations SET approved_version = 1 WHERE automation_id = :a"), {"a": x.autos[0]})
            c.execute(text("INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, trigger, idempotency_key, created_by,"
                           " detail) VALUES (:r, :t, :b, :a, 1, 'schedule', :k, 'm47', CAST(:d AS jsonb))"),
                      {"r": x.run, "t": x.tn, "b": x.b, "a": x.autos[0], "k": f"m47-{x.run}", "d": __import__("json").dumps({"plan": PLAN, "takeover_fence": 0})})

        def execute(executor=None):
            if executor is not None:
                return x.store.execute(x.runner, x.tn, x.run, executor)
            with EX.runner_executor(x.svc, x.app, x.runner) as go:
                return x.store.execute(x.runner, x.tn, x.run, go)

        x.execute, x.started = execute, []
        x.check = lambda: SpendingBudgets(db, settings, lambda t, r: x.started.append((t, r))).check()
        x.state = lambda: rows(admin_engine, "SELECT status, error_code FROM automation_runs WHERE run_id = CAST(:r AS uuid)", r=x.run)[0]
        return x
    return make


def alerts(admin_engine) -> list:
    return rows(admin_engine, "SELECT kind, severity, state, level, notify_count, title, detail FROM guardian_alerts WHERE source='budget' ORDER BY first_seen_at")


def test_a_run_waits_with_a_plain_reason_and_goes_on_when_a_person_raises_the_amount(waiting, page, admin_engine, db, settings):
    x = waiting("wra", scope_="automation")
    assert x.asks() == (None, {"LIMIT_AUTOMATION_USED_UP"})
    got = x.execute()
    assert (got["status"], got["error_code"]) == ("queued", WAIT), got
    assert got["detail"]["result"]["waiting_for"]["stage"] == "budget" and "simulated_because" not in got["detail"]["result"]
    said = str(got["detail"]["result"])
    assert "USD" not in said and "openai" not in said.lower()  # the client reads this
    assert rows(admin_engine, "SELECT count(*) FROM brain_executions WHERE tenant_id=:t", t=x.tn) == [(0,)] and not x.fake.calls
    # once more by hand: still one wait
    assert x.execute()["error_code"] == WAIT
    w = page.call("admin", "GET")["waiting"]
    assert len(w) == 1 and w[0]["kind"] == "Pictures" and "Weekly picture 0" in w[0]["client"] and "this automation" in w[0]["reasons"][0]
    # one alert, however often it is looked at
    for _ in range(3):
        assert x.check() == {"resumed": 0, "waiting": 1, "alerts": 1}
    (kind, severity, state, level, notices, title, detail), = alerts(admin_engine)
    assert (kind, severity, state, level, notices) == ("budget.reached", "critical", "open", "100", 1), title
    assert "1 automatic piece waits" in detail and x.started == []
    # nobody else starts it meanwhile, and the page of the queue says why
    assert relaunch_waiting(db, x.tn, datetime.now(timezone.utc) + timedelta(days=1), lambda *_: pytest.fail("started")) == 0
    (item,) = Queue(db, settings)._client(x.tn, None)
    assert item["why"] == WAIT and "error_code" not in item
    # not enough more: it waits on; enough: it goes on, once
    page.put("automation", x.most, per_piece_max_microcredits=x.most - 1, **x.target)
    assert x.state() == ("queued", WAIT)
    SpendingBudgets.check, real = (lambda self: {}), SpendingBudgets.check  # the change is looked at below, with a start of our own
    try:
        page.put("automation", x.most, **x.target)
    finally:
        SpendingBudgets.check = real
    assert x.check()["resumed"] == 1 and x.started == [(x.tn, x.run)] and x.state() == ("queued", None)
    assert x.check()["resumed"] == 0 and len(x.started) == 1
    assert [a[2] for a in alerts(admin_engine)] == ["resolved"] and page.call("admin", "GET")["waiting"] == []
    seen = []
    x.execute(lambda _p, _plan, _r: seen.append(1) or {"run_status": "COMPLETED"})
    assert seen == [1] and x.state() == ("succeeded", None)


@pytest.mark.parametrize("period", ["day", "week", "month"])
def test_it_goes_on_by_itself_when_a_new_period_begins(waiting, page, admin_engine, period):
    x = waiting(f"wn{period[0]}", period)
    page.put("client", x.most, period, **x.target)
    rid = x.pay(x.piece())["run_id"]  # a person's piece holds the room
    assert x.execute()["error_code"] == WAIT and x.check()["waiting"] == 1
    # the piece was made and billed in full in the period before this one
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("INSERT INTO client_paid_run_ends (execution_id, tenant_id, brand_id) VALUES (:e, :t, :b)"), {"e": rid, "t": x.tn, "b": x.b})
        c.execute(text("INSERT INTO client_spend_ledger (tenant_id, brand_id, execution_id, provider_id, reservation_id, kind, amount_microcredits, created_at)"
                       " VALUES (:t, :b, :e, 'openai', :r, 'reserve', :a, now())"), {"t": x.tn, "b": x.b, "e": rid, "r": uuid.uuid4(), "a": x.most})
    assert x.check() == {"resumed": 0, "waiting": 1, "alerts": 1}
    change(admin_engine, "UPDATE client_spend_ledger SET created_at = date_trunc(:p, now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' - interval '1 second'"
                         " WHERE tenant_id=:t", p=period, t=x.tn)
    assert x.check()["resumed"] == 1 and x.started == [(x.tn, x.run)] and x.state() == ("queued", None)


def test_a_pause_by_a_person_never_ends_by_itself(waiting, page, admin_engine):
    x = waiting("wpa", "day")
    page.put("client", 5 * x.most, "day", **x.target)
    page.step("pause", page.find("client", "day", **x.target))
    assert x.asks() == (None, {"LIMIT_CLIENT_PAUSED"}) and x.execute()["error_code"] == WAIT
    change(admin_engine, "UPDATE spending_budgets SET created_at = created_at - interval '40 days' WHERE client_id=:t", t=x.tn)  # many periods later
    assert x.check()["resumed"] == 0 and x.state() == ("queued", WAIT)
    assert alerts(admin_engine) == [] or all(a[2] == "resolved" for a in alerts(admin_engine))  # who paused it knows it
    page.put("client", 6 * x.most, "day", **x.target)
    assert x.check()["resumed"] == 0 and x.state() == ("queued", WAIT)
    page.step("continue", page.find("client", "day", **x.target))
    assert x.state() == ("queued", None)


def test_something_else_that_is_missing_is_not_waited_for(waiting, page, robot):  # noqa: F811
    assert waits_for_money(["LIMIT_CLIENT_USED_UP", "CLIENT_BUDGET_USED_UP:openai"]) and not waits_for_money([])
    for other in ("CLIENT_STANDING_ENDED", "CLIENT_PRICES_CHANGED:openai", "OWNER_TOTAL_LIMIT", "CLIENT_BUDGET_EXPIRED:openai"):
        assert not waits_for_money(["LIMIT_CLIENT_USED_UP", other]), other
    x = waiting("wel")
    seq = x.see()["standing"][0]["seq"]
    assert x.execute()["error_code"] == WAIT
    x.call("boss", "POST", f"/sandbox/v1/client-spending/{seq}/end", {"reason": "no more"})
    assert x.check()["resumed"] == 1  # there is nothing to wait for: the run goes on and says itself why it is simulated
    assert x.asks() == (None, {"CLIENT_STANDING_ENDED"})


def test_while_one_piece_waits_a_new_slot_does_not_queue_another(waiting, admin_engine, monkeypatch):
    x = waiting("wsl")
    x.execute()
    sid, slot = str(uuid.uuid4()), datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=1)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO automation_schedules (schedule_id, tenant_id, brand_id, automation_id, kind, spec, timezone, status, created_by)"
                       " VALUES (:s, :t, :b, :a, 'daily', CAST(:p AS jsonb), 'UTC', 'active', 'm47')"),
                  {"s": sid, "t": x.tn, "b": x.b, "a": x.autos[0], "p": f'{{"times": ["{slot:%H:%M}"]}}'})
    fired = x.store.fire(x.tn, sid, slot, source="temporal", now=slot + timedelta(seconds=5))
    assert (fired["outcome"], fired["reason"]) == ("skipped", WAIT), fired
    assert rows(admin_engine, "SELECT count(*) FROM automation_runs WHERE tenant_id=:t", t=x.tn) == [(1,)]


def test_a_cancelled_run_waits_no_more(waiting, page, admin_engine):
    x = waiting("wca")
    x.execute()
    change(admin_engine, "UPDATE automation_runs SET status='cancelled' WHERE run_id = CAST(:r AS uuid)", r=x.run)
    assert x.check()["waiting"] == 0 and page.call("admin", "GET")["waiting"] == [] and x.started == []


def test_each_warning_is_given_once_in_a_period(page, paid, admin_engine, db, settings):  # noqa: F811
    x, b = paid("wwo"), SpendingBudgets(db, settings, lambda *_: None)
    base = page.used(provider="openai")
    unit = base + 100_000
    order(admin_engine, x.tn, x.b, 100_000)  # exactly half of the budget
    page.put("provider", 2 * unit, provider_id="openai", warn_percents=[50, 80])
    (first,) = alerts(admin_engine)
    assert first[:5] == ("budget.warning", "warning", "open", "50", 1) and first[5].startswith("50 % used: OpenAI")
    b.check()
    with db.scoped(operator_tenant()) as conn:  # nobody looked at it: a budget does not repeat itself every day
        AL.remind(conn, operator_tenant(), datetime.now(timezone.utc) + timedelta(days=3))
    assert alerts(admin_engine)[0][1:5] == ("warning", "open", "50", 1)
    order(admin_engine, x.tn, x.b, (6 * unit + 9) // 10)
    b.check(), b.check()
    assert [a[1:5] for a in alerts(admin_engine)] == [("warning", "open", "80", 2)]
    left = page.find("provider", provider_id="openai")["left_microcredits"]
    order(admin_engine, x.tn, x.b, left)
    b.check(), b.check()
    assert [a[1:5] for a in alerts(admin_engine)] == [("critical", "open", "100", 3)]
    assert rows(admin_engine, "SELECT percent FROM spending_budget_notices ORDER BY 1") == [(50,), (80,), (100,)]
    page.put("provider", 10_000_000, provider_id="openai", warn_percents=[99])
    assert [a[2] for a in alerts(admin_engine)] == ["resolved"] or page.find("provider", provider_id="openai")["used_percent"] >= 99


def test_the_guardian_looks_at_the_budgets_in_its_own_pass(db, settings, monkeypatch):
    from brain_nexus.core.guardian import checks

    assert checks.NAMES["budgets"]
    asked = []
    c = checks.Checks(db, settings, capacity=SimpleNamespace(check=lambda *_: None, check_missed=lambda *_: None),
                      receivers=SimpleNamespace(deliver=lambda *_: None))
    monkeypatch.setattr(c.budgets, "check", lambda: asked.append(1), raising=False)
    c.run()
    assert asked == [1]
