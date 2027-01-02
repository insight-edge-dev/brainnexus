"""Mission 47 (PROPOSED ADR-0079): the budgets of the Super Admin. Who may set what, every scope and period to the last microcredit, two orders at the
last cent, a new period, the history, and that nothing that was refused before is allowed now. Throwaway database, stand-in providers in this process:
no key, no provider, no spend."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import spending_budgets as SB
from brain_nexus.core.clients import claim, operator_tenant
from brain_nexus.tests.m47_budgets import ADMIN, budgets_page, clear, fresh_codes, order, price_file, usd
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, calls, fakes, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client, needs_renderer  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_automation_spending_db import robot  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_client_spending_db import change, paid  # noqa: F401 - fixture


@pytest.fixture
def page(monkeypatch, db, settings, admin_engine):
    clear(admin_engine)
    yield budgets_page(monkeypatch, db, settings)
    clear(admin_engine)


def targets(x, kind="static") -> dict[str, dict]:
    """What each scope is for, for a picture of this client that openai makes."""
    return {"global": {}, "provider": {"provider_id": "openai"}, "client": {"client_id": x.tn}, "brand": {"client_id": x.tn, "brand_id": x.b},
            "workflow": {"workflow_kind": kind}}


# ---- without a budget ------------------------------------------------------------------------------------------------------------------
def test_not_set_is_said_and_changes_nothing(page, paid):  # noqa: F811
    v = page.call("admin", "GET")
    assert v["not_set"] == ["Everything together", "OpenAI", "ElevenLabs", "HeyGen", "Cloudinary"] and v["budgets"] == [] and v["waiting"] == []
    assert v["ceilings"] == {"openai_microcredits": 10_000_000, "elevenlabs_microcredits": 10_000_000, "heygen_microcredits": 10_000_000,
                             "total_microcredits": 40_000_000}
    x = paid("bns")
    assert x.missing(x.offer(x.piece())) == {"CLIENT_BUDGET_MISSING"}  # refused before, refused now
    page.put(most=40_000_000)
    assert x.missing(x.offer(x.piece())) == {"CLIENT_BUDGET_MISSING"}  # a budget gives nobody money
    x.allow()
    assert x.offer(x.piece())["possible"]


# ---- who may -----------------------------------------------------------------------------------------------------------------------------
def test_only_a_proven_super_admin_lets_more_money_out(page, paid, monkeypatch):  # noqa: F811
    x = paid("bwh")
    for k in ("boss", "maker", "reader"):
        assert x.call(k, "GET", "/sandbox/v1/spending-budgets", status=403)["error_code"] == "PLATFORM_ADMIN_REQUIRED"
    for k in ("bot", "checker"):
        page.call(k, "GET", status=403)
        page.put(k=k, version=0, status=403)
    for wrong, code, status in (({"full_name": "Olga"}, "FULL_NAME_REQUIRED", 422), ({"full_name": None}, "FULL_NAME_REQUIRED", 422),
                                ({"code": None}, "START_CODE_REQUIRED", 409), ({"code": "AAAA-BBBB-CCCC"}, "START_CODE_INVALID", 409),
                                ({"confirmation": None}, "CONFIRMATION_REQUIRED", 422), ({"confirmation": "2.00"}, "CONFIRMATION_REQUIRED", 422),
                                ({"confirmation": "yes"}, "CONFIRMATION_REQUIRED", 422)):
        assert page.put(status=status, **wrong)["error_code"] == code, wrong
    with monkeypatch.context() as m:
        m.setenv("CLAUDECODE", "1")
        assert page.put(status=409)["error_code"] == "AGENT_OR_CI_SESSION"
        assert page.call("admin", "GET")["may_raise"] is False
    assert page.call("admin", "GET")["budgets"] == []
    page.put(most=2_000_000, per_piece_max_microcredits=500_000, ends_on=str(datetime.now(timezone.utc).date() + timedelta(days=20)))
    b = page.find()
    assert (b["version"], b["human_name"], b["state"], b["max_microcredits"]) == (1, ADMIN, "active" if b["left_microcredits"] else "reached", 2_000_000)
    # less money works at once: no name, no code, also in a session of a program
    nobody = {"full_name": None, "confirmation": None, "code": None, "ends_on": b["ends_at"][:10]}
    last_day = str(datetime.fromisoformat(b["ends_at"].replace("Z", "+00:00")).date() - timedelta(days=1))
    nobody["ends_on"] = last_day
    monkeypatch.setenv("CI", "1")
    page.put(most=1_000_000, per_piece_max_microcredits=500_000, **nobody)
    page.put(most=1_000_000, per_piece_max_microcredits=400_000, **nobody)
    page.step("pause", page.find())
    monkeypatch.delenv("CI")
    b = page.find()
    assert (b["version"], b["state"], b["max_microcredits"], b["per_piece_max_microcredits"]) == (4, "paused", 1_000_000, 400_000)
    # each way to more money needs the person
    for more in ({"most": 1_000_001, "per_piece_max_microcredits": 400_000}, {"most": 1_000_000}, {"most": 1_000_000, "per_piece_max_microcredits": 400_001},
                 {"most": 1_000_000, "per_piece_max_microcredits": 400_000, "ends_on": None}):
        assert page.put(status=422, **{**nobody, **more})["error_code"] == "FULL_NAME_REQUIRED", more
    assert page.step("continue", b, 422, confirmation="yes")["error_code"] == "CONFIRMATION_REQUIRED"
    assert page.step("remove", b, 422, full_name="Olga")["error_code"] == "FULL_NAME_REQUIRED"
    page.put(most=3_000_000)
    assert page.find()["state"] == "paused"  # another amount never lifts a pause
    page.step("continue", page.find())
    assert page.find()["state"] in ("active", "reached")
    page.step("remove", page.find())
    assert page.find() is None and "Everything together" in page.call("admin", "GET")["not_set"]


def test_the_second_of_two_people_is_told_and_nothing_passes_the_approved_limit(page):
    page.put(version=0)
    assert page.put(most=2_000_000, version=0, status=409)["error_code"] == "SPENDING_BUDGET_CHANGED"
    b = page.find()
    page.step("pause", b)
    assert page.step("continue", b, 409)["error_code"] == "SPENDING_BUDGET_CHANGED"  # the line that was shown is not the newest any more
    assert page.put(most=40_000_001, status=422)["error_code"] == "SPENDING_BUDGET_ABOVE_CEILING"
    assert page.put("provider", 10_000_001, provider_id="openai", status=422)["error_code"] == "SPENDING_BUDGET_ABOVE_CEILING"
    page.put("provider", 10_000_000, provider_id="openai")
    for wrong in ({"provider_id": "openai"}, {"client_id": "x"}):
        assert page.put(status=422, version=0, **wrong)["error_code"] == "VALIDATION_FAILED"
    assert page.put("client", client_id="no-such-client", status=404)["error_code"] == "NOT_FOUND"
    assert page.put(per_piece_max_microcredits=1_000_001, status=422)["error_code"] == "SPENDING_BUDGET_INVALID"
    assert page.put(ends_on="2026-01-01", status=422)["error_code"] == "SPENDING_BUDGET_INVALID"
    page.put(warn_percents=[100], status=422)


def test_on_a_server_nothing_is_allowed_before_the_two_people_and_never_more_than_they_approved(page, monkeypatch, db, settings, admin_engine, tmp_path):
    from brain_nexus.tests.m45_paid import server_people

    price_file(monkeypatch, tmp_path)()
    drop_m44_rows(admin_engine)
    two = server_people(monkeypatch, db, settings)
    monkeypatch.setenv("BN_ENV", "staging")
    assert page.put(code=None, status=422)["error_code"] == "SPENDING_BUDGET_ABOVE_CEILING"
    two.open(openai=30_000_000, total=60_000_000)
    assert page.call("admin", "GET")["ceilings"]["openai_microcredits"] == 30_000_000
    assert page.put("provider", 30_000_001, provider_id="openai", code=None, status=422)["error_code"] == "SPENDING_BUDGET_ABOVE_CEILING"
    page.put("provider", 30_000_000, provider_id="openai", code=None)  # signed in: no code of a terminal
    page.put(most=60_000_000, code=None)
    two.end()
    page.put(most=50_000_000, code=None)  # less is always possible
    assert page.put(most=50_000_001, code=None, status=422)["error_code"] == "SPENDING_BUDGET_ABOVE_CEILING"
    drop_m44_rows(admin_engine)


# ---- how much ------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("period", SB.PERIODS)
def test_every_scope_counts_to_the_last_microcredit(page, paid, period):  # noqa: F811
    other, x = paid(f"bo{period[0]}"), paid(f"bs{period[0]}")  # a new client of this fixture clears the approvals of the one before
    x.allow()
    body = x.piece()
    most = x.offer(body)["max_microcredits"]
    kind = body["pipeline"]
    assert {b["provider_id"] for b in x.offer(body)["by_provider"]} in ({"openai"}, set())
    for scope_, target in targets(x, kind).items():
        base = page.used(period, "openai" if scope_ == "provider" else None, held=True) if scope_ in ("global", "provider") else 0
        if scope_ == "workflow":
            t = next(y for y in page.call("admin", "GET")["totals"] if y["period"] == period)
            base = sum(sum(v for k, v in w.items() if k.endswith("_microcredits")) for w in t["workflows"] if w["id"] == kind)
        page.put(scope_, base + most - 1, period, **target)
        assert x.missing(x.offer(body)) == {f"LIMIT_{scope_.upper()}_USED_UP"}, scope_
        page.put(scope_, base + most, period, **target)
        assert x.offer(body)["possible"], scope_
        page.put(scope_, base + most, period, per_piece_max_microcredits=most - 1, **target)
        assert x.missing(x.offer(body)) == {f"LIMIT_{scope_.upper()}_PIECE"}, scope_
        page.step("pause", page.find(scope_, period, **target))
        assert x.missing(x.offer(body)) == {f"LIMIT_{scope_.upper()}_PAUSED"}, scope_
        page.step("remove", page.find(scope_, period, **target))
        assert x.offer(body)["possible"], scope_
    # another client, another brand of it, another kind and another provider are not touched
    for scope_, target in (("client", {"client_id": other.tn}), ("workflow", {"workflow_kind": "longform"}), ("provider", {"provider_id": "heygen"})):
        page.put(scope_, 1, period, **target)
    assert x.offer(body)["possible"]
    assert not x.fake.calls


def test_the_words_of_a_refusal_name_the_page_and_no_supplier(page, paid):  # noqa: F811
    x = paid("bwd")
    x.allow()
    page.put("provider", 1, provider_id="openai")
    page.put("client", 1, client_id=x.tn)
    got = {m["code"]: m for m in x.offer(x.piece())["missing"]}
    assert set(got) == {"LIMIT_PROVIDER_USED_UP", "LIMIT_CLIENT_USED_UP"}
    for m in got.values():
        assert m["who"].endswith("on the page Budgets") and "LIMIT" not in m["detail"]
    for m in x.offer(x.piece(), "maker")["missing"]:
        assert "USD" not in m["detail"]


def test_a_budget_of_several_periods_and_scopes_holds_by_the_narrowest(page, paid):  # noqa: F811
    x = paid("bnr")
    x.allow()
    most = x.offer(x.piece())["max_microcredits"]
    page.put("client", 10 * most, "month", client_id=x.tn)
    page.put("client", 5 * most, "week", client_id=x.tn)
    page.put("client", most - 1, "day", client_id=x.tn)
    assert x.missing(x.offer(x.piece())) == {"LIMIT_CLIENT_USED_UP"}
    page.put("client", most, "day", client_id=x.tn)
    first = x.pay()
    assert x.missing(x.offer(x.piece())) == {"LIMIT_CLIENT_USED_UP"}  # the open run may still order it
    b = page.find("client", "day", client_id=x.tn)
    assert (b["held_microcredits"], b["left_microcredits"], b["state"]) == (most, 0, "reached")
    assert page.find("client", "month", client_id=x.tn)["left_microcredits"] == 9 * most
    assert first["run_status"] == "QUEUED"


def test_an_end_date_holds_everything_until_a_person_sets_it_again(page, paid, admin_engine):  # noqa: F811
    x = paid("bex")
    x.allow()
    page.put("client", client_id=x.tn, ends_on=str(datetime.now(timezone.utc).date()))
    assert x.offer(x.piece())["possible"]  # its last day still counts
    change(admin_engine, "UPDATE spending_budgets SET ends_at = now() - interval '1 minute' WHERE client_id=:t", t=x.tn)
    assert x.missing(x.offer(x.piece())) == {"LIMIT_CLIENT_EXPIRED"} and page.find("client", client_id=x.tn)["state"] == "over"
    page.put("client", client_id=x.tn)
    assert x.offer(x.piece())["possible"]


# ---- each order ------------------------------------------------------------------------------------------------------------------------------
@needs_renderer
@pytest.mark.parametrize("how", ["lowered", "paused"])
def test_an_open_run_orders_nothing_more_when_the_budget_ends(page, paid, how):  # noqa: F811
    x = paid(f"bo{how[0]}")
    x.allow()
    page.put("client", client_id=x.tn)
    rid = x.pay()["run_id"]
    if how == "lowered":
        page.put("client", 1, client_id=x.tn)
    else:
        page.step("pause", page.find("client", client_id=x.tn))
    x.work(rid)
    v = x.get_run(rid)
    want = "LIMIT_CLIENT_USED_UP" if how == "lowered" else "LIMIT_CLIENT_PAUSED"
    assert v["run_status"] == "COMPLETED_WITH_HOLDS" and want in json.dumps(v), v["ai"]
    assert how == "lowered" or v["ai"]["real_gate_refusals"][0]["code"] == want  # paused: nothing was even tried; lowered: each order is asked
    assert not x.fake.calls


@needs_renderer
def test_what_was_ordered_is_shown_as_spent_and_a_new_period_makes_room(page, paid, admin_engine):  # noqa: F811
    x = paid("bnp")
    x.allow()
    most = x.offer(x.piece())["max_microcredits"]
    for d in SB.PERIODS:
        page.put("client", most, d, client_id=x.tn)
    x.work(x.pay()["run_id"])
    assert x.fake.calls == {"openai": 2}
    b = page.find("client", "day", client_id=x.tn)
    assert 0 < b["spent_microcredits"] <= most and (b["reserved_microcredits"], b["held_microcredits"]) == (0, 0)
    spent, wf = b["spent_microcredits"], page.call("admin", "GET")["totals"][0]
    assert next(c for c in wf["clients"] if c["id"] == x.tn)["spent_microcredits"] == spent
    assert x.missing(x.offer(x.piece())) == {"LIMIT_CLIENT_USED_UP"}
    now = datetime.now(timezone.utc)
    # the last moment of the period before. The earliest start comes last: a month can begin in the middle of a week, and what was spent then counts for that week
    for d in sorted(SB.PERIODS, key=lambda d: SB.period_of(d, now)[0], reverse=True):
        before = SB.period_of(d, now)[0] - timedelta(seconds=1)
        change(admin_engine, "UPDATE client_spend_ledger SET created_at = :a WHERE tenant_id=:t", a=before, t=x.tn)
        change(admin_engine, "UPDATE spending_budgets SET created_at = :a WHERE client_id=:t", a=before - timedelta(days=1), t=x.tn)
        got = page.find("client", d, client_id=x.tn)
        assert (got["spent_microcredits"], got["left_microcredits"]) == (0, most), d
        past = page.call("admin", "GET", f"/{got['seq']}/periods")["items"]
        assert [(p["used_microcredits"], p["max_microcredits"]) for p in past[:2]] == [(0, most), (spent, most)], d
        assert past[0]["period_start"] == past[1]["period_end"] == got["period_start"]
    assert x.offer(x.piece())["possible"]


def test_two_starts_of_two_clients_never_share_the_last_cent(page, paid, admin_engine):  # noqa: F811
    xs = [paid("bt1"), paid("bt2")]
    bodies = [x.piece() for x in xs]
    for x in xs:
        fresh_codes(x)
        x.allow()
    most = xs[0].offer(bodies[0])["max_microcredits"]
    page.put(most=page.used(held=True) + most)
    got, gate = [], threading.Barrier(2)

    def go(x, body):
        gate.wait()
        r = x.http.post("/sandbox/v1/client-spending/runs", headers={"Authorization": x.http_head("maker"), "Idempotency-Key": uuid.uuid4().hex},
                        json={**body, "confirm": True, "max_microcredits": most, "code": x.codes["maker"]})
        got.append((r.status_code, r.json().get("run_status") or r.json()["error_code"]))

    ts = [threading.Thread(target=go, args=a) for a in zip(xs, bodies, strict=True)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert sum(g == (202, "QUEUED") for g in got) == 1, got
    assert rows(admin_engine, "SELECT count(*) FROM client_paid_runs WHERE tenant_id IN (:a, :b)", a=xs[0].tn, b=xs[1].tn) == [(1,)]


def test_two_orders_without_a_client_never_share_the_last_cent(page, paid, admin_engine):  # noqa: F811
    """The database itself, below every program: also for a test of the owner and an evaluation on a staging server."""
    x = paid("bt3")
    page.put("provider", page.used(provider="openai") + 1000, provider_id="openai")
    got, gate = [], threading.Barrier(2)

    def go():
        gate.wait()
        try:
            got.append(order(admin_engine, x.tn, x.b, 1000))
        except DBAPIError as e:
            got.append("SPENDING_BUDGET: LIMIT_PROVIDER_USED_UP" in str(e))

    ts = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert sorted(g is True for g in got) == [False, True], got
    b = page.find("provider", provider_id="openai")
    assert b["left_microcredits"] == 0 and page.call("admin", "GET")["totals"][2]["tests"]["reserved_microcredits"] >= 1000
    with pytest.raises(DBAPIError, match="LIMIT_PROVIDER_USED_UP"):
        order(admin_engine, x.tn, x.b, 1)
    page.step("pause", b)
    with pytest.raises(DBAPIError, match="LIMIT_PROVIDER_PAUSED"):
        order(admin_engine, x.tn, x.b, 1)
    order(admin_engine, x.tn, x.b, 1, "heygen")


# ---- what is kept ------------------------------------------------------------------------------------------------------------------------------
def test_the_history_names_who_when_the_old_and_the_new_amount_and_never_changes(page, admin_engine, db):
    page.put(most=1_000_000, warn_percents=[90, 50])
    page.put(most=2_000_000, warn_percents=[80], reason="more pieces in spring")
    page.put(most=1_500_000, warn_percents=[80])
    page.step("pause", page.find())
    page.step("remove", page.find())
    h = page.call("admin", "GET", "/history")["items"]
    assert [i["change"] for i in h] == ["removed", "paused", "lowered", "raised", "set"] and [i["more_money"] for i in h] == [True, False, False, True, True]
    raised = h[3]
    assert (raised["before"]["max_microcredits"], raised["after"]["max_microcredits"]) == (1_000_000, 2_000_000)
    assert (raised["before"]["warn_percents"], raised["after"]["warn_percents"]) == ([50, 90], [80])
    assert (raised["human_name"], raised["reason"], raised["label"]) == (ADMIN, "more pieces in spring", "Everything together")
    assert h[4]["before"] is None and h[0]["after"] is None and h[0]["before"]["paused"]
    first = page.call("admin", "GET", "/history?limit=2")
    assert [i["seq"] for i in page.call("admin", "GET", f"/history?limit=3&before={first['next_before']}")["items"]] == [i["seq"] for i in h[2:]]
    assert rows(admin_engine, "SELECT count(*) FROM audit_log WHERE event->'envelope'->>'event_type' LIKE 'spending_budget.%' AND tenant_id=:t", t=operator_tenant())[0][0] >= 5
    for sql in ("UPDATE spending_budgets SET max_microcredits = 2", "DELETE FROM spending_budgets", "TRUNCATE spending_budgets CASCADE"):
        with pytest.raises(DBAPIError), admin_engine.begin() as c:
            c.execute(text(sql))


def test_a_client_reads_and_writes_nothing_of_it_and_the_database_judges_each_line(page, paid, db):  # noqa: F811
    x, op = paid("bis"), operator_tenant()
    page.put("client", client_id=x.tn)
    with db.scoped(x.tn, x.b) as conn:
        assert conn.execute(text("SELECT count(*) FROM spending_budgets")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM spending_budgets_state()")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM spending_totals('month')")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM spending_budget_periods((SELECT 1), 3)")).scalar_one() == 0
    line = ("INSERT INTO spending_budgets (tenant_id, scope, period, kind, version, max_microcredits, actor_id, human_name, human_role, human, reason{0})"
            " VALUES (:t, 'global', 'day', 'SET', 1, 5, 'x', 'X Y', 'platform_admin', true, 'mine'{1})")
    ok = (", attestation, confirmation, loosens", ", 'SIGNED_IN', '0.000005', false")
    for tenant, platform, more, why in ((x.tn, False, ok, "row-level security"), (op, False, ok, "row-level security"),
                                        (op, True, (", loosens", ", false"), "spending_budgets_confirmed")):  # the database does not believe "not more"
        with pytest.raises(DBAPIError, match=why), db.scoped(tenant) as conn:
            claim(conn, tenant, platform=platform)
            conn.execute(text(line.format(*more)), {"t": tenant})
    with db.scoped(x.tn, x.b) as conn, pytest.raises(DBAPIError):
        conn.execute(text("SELECT * FROM spending_orders()"))  # rows are for nobody


def test_the_periods_of_the_page_are_those_of_the_database(page, db):
    for d in SB.PERIODS:
        page.put(most=1_000_000, period=d)
        b = page.find(period=d)
        start, end = SB.period_of(d)
        assert (datetime.fromisoformat(b["period_start"]), datetime.fromisoformat(b["period_end"])) == (start, end), d
    at = datetime(2027, 1, 3, 23, 59, 59, tzinfo=timezone.utc)  # a Sunday
    assert SB.period_of("week", at) == (datetime(2026, 12, 28, tzinfo=timezone.utc), datetime(2027, 1, 4, tzinfo=timezone.utc))
    assert SB.period_of("month", datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc))[1] == datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert usd(1_500_000) == "1.500000"
