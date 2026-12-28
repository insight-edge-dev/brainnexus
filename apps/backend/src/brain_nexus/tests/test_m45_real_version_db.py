"""Mission 45: the next version of a piece. It costs nothing unless a person confirms exactly the highest cost that was shown;
that the version before was made with real providers starts nothing by itself. Throwaway database, stand-in providers, no spend."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from brain_nexus.connectors.provider_types import ErrorKind, ProviderError
from brain_nexus.tests.m45_paid import paid_client
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, fakes, inputs, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_client_spending_db import change

ITEMS = "/sandbox/v1/content/items"


@pytest.fixture
def stopped(client, monkeypatch, db, settings):  # noqa: F811
    """A client whose real picture stopped because OpenAI did not answer: its piece can get a new version."""
    x = paid_client(client, monkeypatch, db, settings, "again")

    def away(*_a):
        raise ProviderError(ErrorKind.CONNECT_TIMEOUT, "no connection")

    x.allow()
    x.fake.rule = away
    x.rid = x.pay()["run_id"]
    x.work(x.rid)
    x.fake.rule = None
    x.asked = len(x.fake.seen)
    x.cid = f"pr-{x.rid}"
    x.item = lambda k="maker": x.call(k, "GET", f"{ITEMS}/{x.cid}")
    x.look = lambda k="maker", status=200, v=1: x.call(k, "POST", f"{ITEMS}/{x.cid}/regenerate/offer", {"expected_version": v}, status)
    x.again = lambda body=None, k="maker", status=200, key=None: x.call(
        k, "POST", f"{ITEMS}/{x.cid}/regenerate", {"expected_version": 1, **(body or {})}, status, key)
    x.runs = lambda: rows_of(db, x)
    assert x.item()["actions"]["regenerate"]["allowed"], x.item()["status_reason"]
    return x


def rows_of(db, x):
    with db.scoped(x.tn, x.b) as c:
        return [tuple(r) for r in c.execute(text(
            "SELECT objective->>'ai_mode', objective->'design'->>'format', execution_id::text FROM brain_executions WHERE tenant_id=:t"
            " AND idempotency_key LIKE 'production-b9c:%' ORDER BY created_at"), {"t": x.tn})]


def objectives(admin_engine, x):
    return [r[0] for r in rows(admin_engine, "SELECT objective FROM brain_executions WHERE tenant_id=:t AND idempotency_key"
                               " LIKE 'production-b9c:%' ORDER BY created_at", t=x.tn)]


@pytest.mark.parametrize("real", [False, True])
def test_the_next_version_is_told_what_the_reviewer_and_the_writer_asked(stopped, admin_engine, real):
    x = stopped
    change(admin_engine, "UPDATE brain_executions SET objective = objective || CAST(:w AS jsonb) WHERE execution_id = CAST(:r AS uuid)",
           w='{"wishes": "Use a calm voice."}', r=x.rid)
    change(admin_engine, "INSERT INTO content_revisions (revision_id, tenant_id, brand_id, property_id, content_id, kind, source_run_id,"
           " source_version, feedback, requested_by, requested_human, synthetic) SELECT gen_random_uuid(), tenant_id, brand_id, property_id,"
           " :c, 'revision_requested', execution_id, 1, 'The headline is too long.', 'reviewer', true, true FROM brain_executions"
           " WHERE execution_id = CAST(:r AS uuid)", c=x.cid, r=x.rid)
    paid = {"paid": {"confirm": True, "max_microcredits": x.look()["max_microcredits"], "code": x.codes["maker"]}} if real else {}
    x.again({"feedback": "Shorter, please.\nUse a calm voice.", **paid})
    assert objectives(admin_engine, x)[1]["wishes"].splitlines() == ["Shorter, please.", "Use a calm voice.", "The headline is too long."]


def test_a_new_version_of_a_real_piece_costs_nothing_by_itself(stopped, admin_engine):
    x = stopped
    got = x.again({"feedback": "Shorter, please"})
    assert got["new_version"] == 2
    first, second = x.runs()
    assert (first[0], second[0]) == ("real", "mock") and first[1] == second[1]  # what was chosen for the piece stays
    assert len(x.fake.seen) == x.asked
    assert rows(admin_engine, "SELECT count(*) FROM client_paid_runs WHERE tenant_id=:t", t=x.tn) == [(1,)]


def test_a_real_version_needs_exactly_the_amount_that_was_shown(stopped, admin_engine):
    x = stopped
    o = x.look()
    assert o["possible"] and o["max_microcredits"] > 0 and o["code_needed"]
    yes = {"confirm": True, "max_microcredits": o["max_microcredits"], "code": x.codes["maker"]}
    assert x.again({"paid": {**yes, "confirm": False}}, status=409)["error_code"] == "CONFIRM_SPEND_REQUIRED"
    assert x.again({"paid": {**yes, "max_microcredits": yes["max_microcredits"] + 1}}, status=409)["error_code"] == "CLIENT_FIGURE_CHANGED"
    assert x.again({"paid": {**yes, "code": None}}, status=409)["error_code"] == "START_CODE_REQUIRED"
    assert x.again({"paid": {**yes, "code": x.codes["second"]}}, status=409)["error_code"] == "START_CODE_INVALID"
    x.look("reader", 403)
    x.again({"paid": yes}, "reader", 403)
    x.look(status=409, v=2)
    assert len(x.runs()) == 1 and x.item()["version"] == 1  # a refusal leaves the piece as it was
    key = uuid.uuid4().hex
    got = x.again({"paid": yes}, key=key)
    assert got["new_version"] == 2 and x.again({"paid": yes}, key=key) == got
    assert x.again({"paid": yes}, status=409)["error_code"] == "VERSION_CHANGED"
    assert [r[0] for r in x.runs()] == ["real", "real"] and len(x.fake.seen) == x.asked  # the worker orders, not the request
    b = x.see()["budgets"][0]
    assert b["held_microcredits"] == o["max_microcredits"]
    assert rows(admin_engine, "SELECT count(*) FROM client_paid_runs WHERE tenant_id=:t", t=x.tn) == [(2,)]
    assert all(o_.get("wishes") is None for o_ in objectives(admin_engine, x))  # nobody asked for anything
    piece = x.item()
    assert piece["version"] == 2 and [v["version"] for v in piece["versions"]] == [1, 2]


def test_without_money_the_piece_keeps_its_version_and_its_planned_time(stopped, admin_engine):
    x = stopped

    def planned():
        return rows(admin_engine, "SELECT entry_id::text, status, planned_date FROM content_calendar_entries WHERE tenant_id=:t", t=x.tn)

    # a held run gives its planned time back by itself; a finished piece that needs a new version still has it
    change(admin_engine, "UPDATE content_calendar_entries SET status='PLANNED' WHERE tenant_id=:t", t=x.tn)
    before = planned()
    assert [e[1] for e in before] == ["PLANNED"]
    x.call("boss", "POST", f"/sandbox/v1/client-spending/{x.see()['budgets'][0]['seq']}/end", {"reason": "enough for now"})
    o = x.look()
    assert not o["possible"] and x.missing(o) == {"CLIENT_BUDGET_ENDED"}
    said = x.again({"paid": {"confirm": True, "max_microcredits": o["max_microcredits"], "code": x.codes["maker"]}}, status=409)
    assert said["error_code"] == "CLIENT_RUN_NOT_POSSIBLE" and said["details"]["missing"]
    assert len(x.runs()) == 1 and len(x.fake.seen) == x.asked
    assert planned() == before
    x.again()  # a version that can start takes the topic over, so the planned time of the one before is free again
    assert dict((e[0], e[1]) for e in planned())[before[0][0]] == "CANCELLED"
