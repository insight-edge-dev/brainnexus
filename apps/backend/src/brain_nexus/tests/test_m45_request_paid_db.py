"""Mission 45: a client's request made for real. Accepting stays free unless an editor confirms exactly the highest cost shown;
what the person wrote reaches the production. Throwaway database, stand-in providers, no spend."""

from __future__ import annotations

import pytest

from brain_nexus.tests.m45_paid import paid_client
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, fakes, inputs, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture

URL = "/sandbox/v1/content/requests"


@pytest.fixture
def asked(client, monkeypatch, db, settings, admin_engine):  # noqa: F811
    x = paid_client(client, monkeypatch, db, settings, "asked")
    x.allow()
    x.ask = lambda topic="What a stop loss is for": x.call("reader", "POST", URL, {
        "brand_id": x.b, "topic": topic, "format": "static", "details": "Please keep it short.\nUse a calm voice."}, 201)["request_id"]
    x.look = lambda rid, k="maker", status=200: x.call(k, "POST", f"{URL}/{rid}/offer", {}, status)
    x.accept = lambda rid, body=None, k="maker", status=200: x.call(k, "POST", f"{URL}/{rid}/accept", body or {}, status)
    x.yes = lambda rid, **kw: {"paid": {"confirm": True, "max_microcredits": x.look(rid)["max_microcredits"], "code": x.codes["maker"], **kw}}
    x.runs = lambda: rows(admin_engine, "SELECT objective->>'ai_mode', objective->>'wishes', execution_id::text FROM brain_executions"
                                        " WHERE tenant_id=:t AND idempotency_key LIKE 'production-b9c:%' ORDER BY created_at", t=x.tn)
    x.paid = lambda: rows(admin_engine, "SELECT count(*) FROM client_paid_runs WHERE tenant_id=:t", t=x.tn)[0][0]
    return x


def test_accepting_is_free_and_carries_the_words_of_the_person_who_asked(asked):
    x = asked
    got = x.accept(x.ask())
    assert got["state"] == "ACCEPTED"
    assert [(r[0], r[1]) for r in x.runs()] == [("mock", "Please keep it short.\nUse a calm voice.")]
    assert x.paid() == 0 and x.fake.seen == []


def test_a_real_piece_for_a_request_needs_exactly_the_amount_that_was_shown(asked):
    x, rid = asked, asked.ask()
    o = x.look(rid)
    assert o["possible"] and o["max_microcredits"] > 0, o["missing"]
    for bad, code in (({"confirm": False}, "CONFIRM_SPEND_REQUIRED"), ({"max_microcredits": o["max_microcredits"] + 1}, "CLIENT_FIGURE_CHANGED"),
                      ({"code": None}, "START_CODE_REQUIRED"), ({"code": x.codes["second"]}, "START_CODE_INVALID")):
        assert x.accept(rid, x.yes(rid, **bad), status=409)["error_code"] == code
    x.look(rid, "reader", 403)
    x.accept(rid, x.yes(rid), "reader", 403)
    assert x.accept(rid, {**x.yes(rid), "automation_id": "11111111-1111-4111-8111-111111111111"}, status=422)
    assert x.runs() == [] and x.paid() == 0  # a refusal leaves the request open for another answer
    yes = x.yes(rid)
    got = x.accept(rid, yes)
    assert got["state"] == "ACCEPTED" and x.accept(rid, yes)["content_id"] == got["content_id"]
    assert [r[0] for r in x.runs()] == ["real"] and x.paid() == 1
    assert got["content_id"] == f"pr-{x.runs()[0][2]}" and x.fake.seen == []  # the worker orders, not the request
    assert x.see()["budgets"][0]["held_microcredits"] == o["max_microcredits"]
    assert x.look(rid, status=409)["error_code"] == "REQUEST_ANSWERED"


def test_without_a_budget_the_request_stays_open_and_can_be_made_for_free(asked):
    x, rid = asked, asked.ask()
    yes = x.yes(rid)
    x.call("boss", "POST", f"/sandbox/v1/client-spending/{x.see()['budgets'][0]['seq']}/end", {"reason": "enough for now"})
    o = x.look(rid)
    assert not o["possible"] and x.missing(o) == {"CLIENT_BUDGET_ENDED"}
    assert x.accept(rid, yes, status=409)["error_code"] == "CLIENT_RUN_NOT_POSSIBLE"
    assert x.runs() == [] and x.accept(rid)["state"] == "ACCEPTED" and x.runs()[0][0] == "mock"
