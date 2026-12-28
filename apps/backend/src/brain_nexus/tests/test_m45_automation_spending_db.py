"""Mission 45 (PROPOSED ADR-0076): an automation spends only under the standing approval of a named person. Throwaway database,
stand-in providers in this process: no key, no provider, no spend."""

from __future__ import annotations

import threading
import time
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from brain_nexus.media.client_spending import ClientSpending
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, calls, fakes, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client, needs_renderer  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_client_spending_db import change, ledger, paid  # noqa: F401 - fixture
from brain_nexus.workflows.automation import events as EV
from brain_nexus.workflows.automation import execution as EX
from brain_nexus.workflows.automation.runner_identity import runner_principal

PLAN = {"pipeline": "static", "topic_hint": "Why a stop loss is planned before the trade", "budget_microcredits": 1_000_000}


@pytest.fixture
def robot(paid, admin_engine):  # noqa: F811
    def make(tag: str):
        x = paid(tag)
        x.autos = [str(uuid.uuid4()) for _ in range(2)]
        with admin_engine.begin() as c:
            for i, a in enumerate(x.autos):
                c.execute(text("INSERT INTO automations (automation_id, tenant_id, brand_id, name, template_id, status, created_by)"
                               " VALUES (:a, :t, :b, :n, 'static-weekly', 'active', 'test')"),
                          {"a": a, "t": x.tn, "b": x.b, "n": f"Weekly picture {i}"})
        x.runner = runner_principal(x.tn, x.b, "schedule-1")
        x.body = EX.run_create(PLAN, brand_id=x.b, property_id=None, automation_id=x.autos[0])

        def asks(trigger="schedule", body=None):
            """({provider: most} | None, codes): would this run be real?"""
            go, why = ClientSpending(x.svc).for_automation(x.runner, body or x.body, trigger)
            return go and go.planned, {w["code"] for w in why}

        x.asks = asks
        return x
    return make


def test_only_a_standing_approval_in_force_makes_it_real(robot, admin_engine, monkeypatch):
    x = robot("arb")
    x.allow()  # the budget for pieces that a person starts is no permission for an automation
    assert x.asks() == (None, {"CLIENT_STANDING_MISSING"})
    x.standing(x.autos[0])
    planned, why = x.asks()
    assert set(planned) == {"openai"} and not why
    most = sum(planned.values())
    assert x.asks("event")[0] == planned
    assert x.asks("test") == (None, set()) and x.asks("manual") == (None, {"CLIENT_STANDING_NOT_BY_HAND"})
    other = EX.run_create(PLAN, brand_id=x.b, property_id=None, automation_id=x.autos[1])
    assert x.asks(body=other) == (None, {"CLIENT_STANDING_MISSING"})  # it is for one automation
    with monkeypatch.context() as m:
        m.setenv("CLAUDECODE", "1")
        assert x.asks() == (None, {"AGENT_OR_CI_SESSION"})
        m.delenv("CLAUDECODE")
        m.delenv("BN_CLIENT_SPENDING_ENABLED")
        assert x.asks() == (None, {"CLIENT_SPENDING_OFF"})
    x.standing(x.autos[0], most=most - 1)
    assert "CLIENT_STANDING_USED_UP" in x.asks()[1]
    x.standing(x.autos[0], per_run_max_microcredits=most - 1)
    assert x.asks()[1] == {"CLIENT_STANDING_RUN_LIMIT"}
    seq = x.standing(x.autos[0])["seq"]
    x.call("boss", "POST", f"/sandbox/v1/client-spending/{seq}/end", {"reason": "no more"})
    assert x.asks() == (None, {"CLIENT_STANDING_ENDED"})
    x.standing(x.autos[0])
    change(admin_engine, "UPDATE client_spend_approvals SET created_at = now() - interval '40 days', expires_at = now() -"
                         " interval '1 day' WHERE tenant_id=:t AND automation_id IS NOT NULL", t=x.tn)
    assert x.asks() == (None, {"CLIENT_STANDING_EXPIRED"}) and not x.fake.calls


def test_who_may_give_it_and_that_it_has_an_end(robot):
    x = robot("arw")
    for k in ("maker", "reader", "brand_boss"):
        assert x.call(k, "POST", "/sandbox/v1/client-spending/standing", {
            "automation_id": x.autos[0], "brand_id": x.b, "max_microcredits": 10, "per_run_max_microcredits": 10, "days": 1,
            "full_name": "Maya Maker", "reason": "mine", "code": x.codes["maker"]}, 403)["error_code"] == "CLIENT_APPROVER_REQUIRED"
    assert x.standing(str(uuid.uuid4()), status=404)["error_code"] == "NOT_FOUND"
    x.standing(x.autos[0], days=3661, status=422)
    assert x.standing(x.autos[0], most=41_000_000, status=422)["error_code"] == "CLIENT_LIMIT_INVALID"  # above the owner's wall
    s = x.standing(x.autos[0])
    assert s["period"] == "total" and s["expires_at"] and x.see()["standing"][0]["automation_name"] == "Weekly picture 0"


@needs_renderer
def test_a_scheduled_run_is_made_for_real_once_and_in_the_name_of_the_approver(robot, admin_engine, monkeypatch):
    x = robot("arr")
    x.standing(x.autos[0])
    assert x.asks() == (None, {"CLIENT_BUDGET_MISSING"})  # the standing approval spends within the client's budget, never beside it
    x.allow()
    run = {"run_id": str(uuid.uuid4()), "automation_id": x.autos[0], "brand_id": x.b, "trigger": "schedule", "account_id": None}

    def worker(_s):  # while the core worker waits, the generation worker carries the run out
        for (rid,) in rows(admin_engine, "SELECT execution_id::text FROM client_paid_runs WHERE tenant_id=:t", t=x.tn):
            other = threading.Thread(target=x.work, args=(rid,))  # another process in life: it has none of this one's session
            other.start()
            other.join(240)

    monkeypatch.setattr(EX, "time", SimpleNamespace(monotonic=time.monotonic, sleep=worker))
    with EX.runner_executor(x.svc, x.app, x.runner) as go:
        out = go(x.runner, PLAN, run)
        assert out.get("paid") and "simulated_because" not in out and out["run_status"] != "FAILED", out
        assert x.fake.calls == {"openai": 2}
        again = go(x.runner, PLAN, run)  # a second attempt of the activity follows the same run
    assert again["run_id"] == out["run_id"] and x.fake.calls == {"openai": 2}
    assert ledger(admin_engine, x.tn) == [("openai", "reserve", 2), ("openai", "settle", 2)]
    d = x.see()
    assert (d["runs"][0]["origin"], d["runs"][0]["started_by"]) == ("AUTOMATION", f"boss-{x.tn}")
    assert d["standing"][0]["spent_microcredits"] > 0 and d["standing"][0]["held_microcredits"] == 0
    assert d["budgets"][0]["spent_microcredits"] == d["standing"][0]["spent_microcredits"]
    # a run that could spend is never repeated by itself; a simulated one still is
    failed = {"attempt": 1, "detail": {"plan": {"failure_policy": {"max_attempts": 3}}, "result": {"paid": True}}}
    assert EV.retry_delay(failed) is None and EV.retry_delay({**failed, "detail": {**failed["detail"], "result": {}}}) is not None


def test_the_labels_of_an_automation_run_tell_the_truth():
    from brain_nexus.sandbox.multiclient_router import RunOut

    base = {"run_id": "r", "automation_id": "a", "automation_version": 1, "trigger": "schedule", "status": "succeeded",
            "synthetic": True, "idempotency_key": "k" * 8, "estimated_cost_microcredits": None, "actual_cost_microcredits": None,
            "error_code": None}
    assert RunOut.model_validate({**base, "detail": {"result": {"paid": True}}}).synthetic is False
    assert RunOut.model_validate({**base, "detail": {"result": {}}}).synthetic is True and RunOut.model_validate(base).synthetic


def test_on_a_server_a_scheduled_run_is_real_only_with_the_two_people_a_budget_and_the_standing_approval(robot, db, settings, monkeypatch):
    from brain_nexus.tests.m45_paid import server_people

    x = robot("ars")
    page = server_people(monkeypatch, db, settings)
    monkeypatch.setenv("BN_ENV", "staging")
    assert x.standing(x.autos[0], code=None, status=409)["error_code"] == "ACTIVATION_MISSING" and x.asks() == (None, {"CLIENT_STANDING_MISSING"})
    page.open()
    x.standing(x.autos[0], code=None)
    assert x.asks() == (None, {"CLIENT_BUDGET_MISSING"})
    x.allow(code=None)
    planned, why = x.asks()
    assert set(planned) == {"openai"} and not why
    assert x.asks("manual") == (None, {"CLIENT_STANDING_NOT_BY_HAND"})
    page.end()
    assert x.asks() == (None, {"ACTIVATION_ENDED"}) and not x.fake.calls
