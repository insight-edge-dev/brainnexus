"""Mission 47 (PROPOSED ADR-0079): what each provider costs, the prices in use and the most for each, the emergency stop, and the finer budgets (one property,
one single piece, from one date to another, the most for one video or one automatic run). Invented prices, throwaway database: no key, no provider, no spend."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.connectors import client_spend as cs
from brain_nexus.core import amendments, provider_prices
from brain_nexus.core import generation_activation as GA
from brain_nexus.core.spending_budgets import SpendingBudgets
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.m47_budgets import ADMIN, RATES, budgets_page, order, price_file, prices_follow
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, calls, fakes, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_client_spending_db import change, paid  # noqa: F401 - fixture

T, B, P = "m47-money", "m47-money-b", "m47-money-p"


def limits(codes) -> set[str]:
    return {c for c in codes if c.startswith("LIMIT_")}


@pytest.fixture
def x(tmp_path, monkeypatch, db, settings, admin_engine):
    """One client with an approved budget for each of three providers, and a price list of invented prices."""
    monkeypatch.setenv("BN_CLIENT_SPENDING_ENABLED", "1")
    drop_m44_rows(admin_engine)

    write = price_file(monkeypatch, tmp_path)
    sha = write()
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'Money Test') ON CONFLICT DO NOTHING"), {"t": T})
        c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, 'Brand') ON CONFLICT DO NOTHING"), {"t": T, "b": B})
        c.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class) VALUES (:p, :t, :b, 'channel-one', 'STANDARD')"
                       " ON CONFLICT DO NOTHING"), {"t": T, "b": B, "p": P})
        for p in RATES:
            c.execute(text("INSERT INTO client_spend_approvals (tenant_id, provider_id, kind, period, max_microcredits, per_run_max_microcredits, config_sha256,"
                           " actor_id, human_name, human_role, human, attestation, reason) VALUES (:t, :p, 'APPROVE', 'month', 5000000, 5000000, :c, 'a',"
                           " 'Test Person', 'billing_approver', true, 'SIGNED_IN', 'test')"), {"t": T, "p": p, "c": sha})

    def asks(planned, *, kind="static", prop=None, auto=None) -> list[str]:
        with db.scoped(T, B) as conn:
            return cs.run_problems(conn, settings, planned, GA.price_list(), auto, kind, prop)

    yield SimpleNamespace(page=budgets_page(monkeypatch, db, settings), write=write, sha=sha, asks=asks)
    drop_m44_rows(admin_engine)


def on(days: int) -> str:
    return str(datetime.now(timezone.utc).date() + timedelta(days=days))


# ---- finer budgets --------------------------------------------------------------------------------------------------------------------------
def test_one_property_and_the_most_for_a_video_and_an_automatic_run(x):
    assert x.asks({"openai": 1000}) == []
    x.page.put("property", 999, client_id=T, brand_id=B, property_id=P)
    assert x.page.find("property", property_id=P)["label"] == "Money Test · Brand · channel-one"
    assert x.asks({"openai": 1000}, prop=P) == ["LIMIT_PROPERTY_USED_UP"]
    assert x.asks({"openai": 1000}) == [] and x.asks({"openai": 999}, prop=P) == []
    x.page.put("client", 100_000, client_id=T, per_video_max_microcredits=2000, per_run_max_microcredits=1000)
    assert x.asks({"openai": 2000}, kind="shorts") == [] and x.asks({"openai": 2001}, kind="static") == []
    assert x.asks({"openai": 2001}, kind="shorts") == x.asks({"openai": 1000, "heygen": 1001}, kind="longform") == ["LIMIT_CLIENT_VIDEO"]
    assert limits(x.asks({"openai": 1001}, auto="auto-1")) == {"LIMIT_CLIENT_RUN"} and not limits(x.asks({"openai": 1000}, auto="auto-1"))
    # higher or none is more money
    b = {"client_id": T, "per_run_max_microcredits": 1000}
    assert x.page.put("client", 100_000, status=422, full_name=None, per_video_max_microcredits=2001, **b)["error_code"] == "FULL_NAME_REQUIRED"
    assert x.page.put("client", 100_000, status=422, full_name=None, **b)["error_code"] == "FULL_NAME_REQUIRED"
    x.page.put("client", 100_000, full_name=None, confirmation=None, code=None, per_video_max_microcredits=1999, **b)
    assert x.page.put("client", 1000, status=422, client_id=T, per_video_max_microcredits=1001)["error_code"] == "SPENDING_BUDGET_INVALID"
    assert x.page.put("property", client_id=T, brand_id=B, property_id="nobody", status=404)["error_code"] == "NOT_FOUND"


def test_from_one_date_to_another(x, admin_engine):
    who = {"client_id": T}
    for wrong in ({"starts_on": None, "ends_on": on(3)}, {"starts_on": on(0), "ends_on": None}, {"starts_on": on(3), "ends_on": on(2)}):
        assert x.page.put("client", 1000, "custom", status=422, **who, **wrong)["error_code"] == "SPENDING_BUDGET_INVALID"
    assert x.page.put("client", 1000, "month", status=422, starts_on=on(0), ends_on=on(1), **who)["error_code"] == "SPENDING_BUDGET_INVALID"
    x.page.put("client", 1000, "custom", starts_on=on(2), ends_on=on(4), **who)
    assert x.page.find("client", "custom", **who)["state"] == "planned" and x.asks({"openai": 1001}) == []  # not yet
    x.page.put("client", 1000, "custom", full_name=None, confirmation=None, code=None, starts_on=on(0), ends_on=on(4), **who)  # earlier holds more
    b = x.page.find("client", "custom", **who)
    assert (b["state"], b["period_start"][:10], b["period_end"][:10]) == ("active", on(0), on(5))  # the last day itself still counts
    assert x.asks({"openai": 1001}) == ["LIMIT_CLIENT_USED_UP"] and x.asks({"openai": 1000}) == []
    for later in ({"starts_on": on(1), "ends_on": on(4)}, {"starts_on": on(0), "ends_on": on(5)}):
        assert x.page.put("client", 1000, "custom", status=422, full_name=None, **who, **later)["error_code"] == "FULL_NAME_REQUIRED"
    assert len(x.page.call("admin", "GET", f"/{b['seq']}/periods")["items"]) == 1
    change(admin_engine, "UPDATE spending_budgets SET starts_at = starts_at - interval '9 days', ends_at = now() - interval '1 second' WHERE client_id=:t", t=T)
    assert x.asks({"openai": 1}) == ["LIMIT_CLIENT_EXPIRED"]  # nothing goes on by itself after a budget with an end


def test_one_single_piece(paid, monkeypatch, db, settings, admin_engine):  # noqa: F811
    c = paid("one")
    c.allow()
    page = budgets_page(monkeypatch, db, settings)
    first, second = (c.pay()["run_id"] for _ in range(2))
    b = next(x for x in page.call("admin", "GET")["options"]["clients"] if x["client_id"] == c.tn)["brands"]
    assert {first, second} <= {x["task_id"] for y in b for x in y["pieces"]}
    who = {"client_id": c.tn, "brand_id": c.b, "task_id": first}
    assert page.put("task", 10, "month", status=422, **who)["error_code"] == "SPENDING_BUDGET_INVALID"
    page.put("task", 10, "once", **who)
    config = rows(admin_engine, "SELECT config_sha256 FROM client_paid_runs WHERE execution_id = CAST(:e AS uuid)", e=first)[0][0]

    def may(run: str, amount: int) -> set[str]:
        with db.scoped(c.tn, c.b) as conn:
            GA.claim(conn, settings, config)
            return limits(conn.execute(text("SELECT client_spend_problems(CAST(:e AS uuid), 'openai', :a, :c)"), {"e": run, "a": amount, "c": config}).scalar_one())

    assert may(first, 10) == set() and may(first, 11) == {"LIMIT_TASK_USED_UP"} and may(second, 11) == set()
    got = page.find("task", "once", client_id=c.tn, brand_id=c.b, task_id=first)
    assert got["period_end"] is None and got["held_microcredits"] > 0
    page.step("pause", got)
    assert may(first, 1) == {"LIMIT_TASK_PAUSED"}
    assert page.put("task", 10, "once", status=404, **{**who, "task_id": str(uuid.uuid4())})["error_code"] == "NOT_FOUND"


def test_cloudinary_has_a_budget_as_well(x, admin_engine):
    x.page.put("provider", 1000, provider_id="cloudinary")
    with pytest.raises(DBAPIError, match="LIMIT_PROVIDER_USED_UP"):
        order(admin_engine, T, B, 1001, "cloudinary")
    order(admin_engine, T, B, 1000, "cloudinary")
    m = x.page.money("cloudinary")
    assert m["usage"][0]["reserved_microcredits"] == 1000 and m["budgets"][0]["left_microcredits"] == 0
    assert (m["price_state"], m["prices"], m["wallet"]) == ("none", [], None)  # nobody recorded a price or a balance: it is said, not invented


# ---- the emergency stop ---------------------------------------------------------------------------------------------------------------------
def test_the_emergency_stop_works_at_once_and_only_a_person_lifts_it(x, admin_engine, monkeypatch):
    for k in ("bot", "checker"):
        x.page.stop(k=k, status=403)
    with monkeypatch.context() as m:
        m.setenv("CI", "1")  # to stop needs no proof
        x.page.stop("heygen")
        assert x.page.release("heygen", status=409)["error_code"] == "AGENT_OR_CI_SESSION"
    assert x.asks({"heygen": 1, "openai": 1}) == ["LIMIT_PROVIDER_STOPPED:heygen"] and x.asks({"openai": 1}) == []  # the others go on
    x.page.stop()
    assert set(x.asks({"openai": 1})) == {"LIMIT_GLOBAL_STOPPED"} and x.page.stop(status=409)["error_code"] == "SPENDING_BUDGET_CHANGED"
    for p in ("openai", "cloudinary"):
        with pytest.raises(DBAPIError, match="LIMIT_GLOBAL_STOPPED"):
            order(admin_engine, T, B, 1, p)
    v = x.page.call("admin", "GET")
    assert [s["name"] for s in v["stops"]] == ["Everything", "HeyGen"] and x.page.money()["may_order"] is False
    titles = {r[0] for r in rows(admin_engine, "SELECT title FROM guardian_alerts WHERE source='budget' AND state='open'")}
    assert titles == {"Emergency stop: everything", "Emergency stop: HeyGen"}
    assert x.page.release(status=422, confirmation="yes")["error_code"] == "CONFIRMATION_REQUIRED"
    assert x.page.release(status=422, full_name="Olga")["error_code"] == "FULL_NAME_REQUIRED"
    x.page.release()
    assert x.asks({"openai": 1}) == [] and x.asks({"heygen": 1}) == ["LIMIT_PROVIDER_STOPPED:heygen"]
    x.page.release("heygen")
    assert x.asks({"heygen": 1}) == [] and rows(admin_engine, "SELECT count(*) FROM guardian_alerts WHERE source='budget' AND state='open'") == [(0,)]
    kept = x.page.call("admin", "GET", "/decisions")["items"]
    assert [(k["change"], k["name"]) for k in kept] == [("released", "HeyGen"), ("released", "Everything"), ("stopped", "Everything"), ("stopped", "HeyGen")]
    for sql in ("UPDATE spending_stops SET reason = 'other'", "DELETE FROM spending_stops", "TRUNCATE provider_price_lists"):
        with pytest.raises(DBAPIError), admin_engine.begin() as c:
            c.execute(text(sql))


# ---- prices ------------------------------------------------------------------------------------------------------------------------------------
def test_the_page_says_where_a_price_comes_from_and_keeps_every_list(x):
    m = x.page.money()
    assert [(p["model_id"], p["name"], p["microcredits"], p["version"]) for p in m["prices"]] == [
        ("words-1", "made, one 1,000 tokens", 9000, "2026-12"), ("words-1", "sent, one 1,000 tokens", 1500, "2026-12")]
    assert m["price_state"] == "confirmed" and m["price_page"] == GA.PAGES["openai"] and m["tolerance_percent"] is None
    v = x.page.call("admin", "GET", "/providers")
    assert "A person compared it" in v["source_note"] and v["automatic"] is False
    x.write(openai=("words-1", "1k_tokens", 1500, 9900))
    now = {p["name"]: (p["microcredits"], p["before_microcredits"]) for p in x.page.money()["prices"]}
    assert now == {"made, one 1,000 tokens": (9900, 9000), "sent, one 1,000 tokens": (1500, None)}
    x.write(source="AI_DOCS_READ")  # nobody confirmed them: not a price
    m = x.page.money()
    assert (m["price_state"], m["prices"], m["prices_not_confirmed"], m["may_order"]) == ("none", [], 1, False)
    for k in ("bot", "checker"):
        x.page.call(k, "GET", "/providers", status=403)


def test_a_price_above_its_maximum_or_a_new_one_holds_only_this_provider(x, admin_engine):
    x.page.prices("openai", factor=1.1)
    x.page.prices("heygen", factor=1.0)
    assert x.asks({"openai": 1, "heygen": 1}) == []
    x.write(heygen=("face-1", "second", 0, 100_001))
    got = x.asks({"openai": 1, "heygen": 1})
    assert limits(got) == {"LIMIT_PRICE_ABOVE:heygen"} and not limits(x.asks({"openai": 1}))
    with pytest.raises(DBAPIError, match="LIMIT_PRICE_UNKNOWN"):  # an order that does not say with which prices
        order(admin_engine, T, B, 1, "heygen")
    m = x.page.money("heygen")
    assert (m["price_state"], m["may_order"]) == ("above", False) and x.page.money()["price_state"] == "confirmed"
    x.write(heygen=("face-2", "second", 0, 1))
    assert limits(x.asks({"heygen": 1})) == {"LIMIT_PRICE_UNKNOWN:heygen"}
    x.write(heygen=("face-1", "1k_tokens", 0, 1))  # the same number for another unit is another price
    assert limits(x.asks({"heygen": 1})) == {"LIMIT_PRICE_UNKNOWN:heygen"}
    SpendingBudgets.check(provider_check(x))
    (title, detail), = rows(admin_engine, "SELECT title, detail FROM guardian_alerts WHERE source='budget' AND state='open'")
    assert title == "Prices of HeyGen: orders wait" and "no approved maximum" in detail
    x.write()
    assert x.asks({"openai": 1, "heygen": 1}) == []


def provider_check(x):
    return SpendingBudgets(x.page.http.app.state.sandbox.db, x.page.http.app.state.sandbox.settings)


def test_who_sets_the_most_for_a_price(x, monkeypatch):
    for k in ("bot", "checker"):
        x.page.call(k, "POST", "/providers/openai/prices", {"lines": [{"model_id": "a", "name": "b", "most_microcredits": 1}], "tolerance_percent": 0, "version": 0,
                                                            "reason": "mine"}, 403)
    assert x.page.prices(status=422, confirmation="yes")["error_code"] == "CONFIRMATION_REQUIRED"
    assert x.page.prices(status=422, full_name=None)["error_code"] == "FULL_NAME_REQUIRED"
    assert x.page.prices(status=409, version=3)["error_code"] == "SPENDING_BUDGET_CHANGED"
    assert x.page.prices(status=409, lines=[{"model_id": "words-1", "name": "made, one 1,000 tokens", "most_microcredits": 1}])["error_code"] == "SPENDING_BUDGET_CHANGED"
    with monkeypatch.context() as m:
        m.setenv("CLAUDECODE", "1")
        assert x.page.prices(status=409)["error_code"] == "AGENT_OR_CI_SESSION"
    x.page.prices(factor=2.0, tolerance=20)
    m = x.page.money()
    assert (m["ceilings_version"], m["ceilings_by"], m["tolerance_percent"]) == (1, ADMIN, 20) and [p["most_microcredits"] for p in m["prices"]] == [18_000, 3000]
    nobody = {"full_name": None, "confirmation": None, "code": None}
    x.page.prices(factor=1.5, tolerance=10, **nobody)  # less works at once
    for more in ({"factor": 1.6, "tolerance": 10}, {"factor": 1.5, "tolerance": 11}):
        assert x.page.prices(status=422, **{**more, **nobody})["error_code"] == "FULL_NAME_REQUIRED"
    gone = {"version": 2, "reason": "a test", "full_name": ADMIN, "confirmation": "remove", "code": x.page.code()}
    x.page.call("admin", "POST", "/providers/openai/prices/remove", gone, 201)
    assert x.page.money()["tolerance_percent"] is None and x.page.call("admin", "GET", "/decisions")["items"][0]["change"] == "prices_removed"


def test_a_bill_above_the_tolerance_holds_the_provider_until_somebody_looked(x, admin_engine):
    x.page.prices("openai", tolerance=10)

    def billed(amount: int, reserved: int = 1000) -> None:
        with admin_engine.begin() as c:
            c.execute(text("SELECT set_config('app.price_list', :c, true)"), {"c": x.sha})
            rid = str(uuid.uuid4())
            c.execute(text("INSERT INTO spend_reservations (reservation_id, tenant_id, brand_id, provider_id, idempotency_key, amount_microcredits, synthetic, state)"
                           " VALUES (:r, :t, :b, 'openai', :k, :a, false, 'SETTLED')"), {"r": rid, "t": T, "b": B, "k": rid, "a": reserved})
            c.execute(text("INSERT INTO spend_ledger (tenant_id, reservation_id, kind, amount_microcredits, synthetic) VALUES (:t, :r, 'settle', :a, false)"),
                      {"t": T, "r": rid, "a": amount})

    keys = ("finished", "estimated_microcredits", "actual_microcredits", "higher")  # other files of this shared database have orders of this month too
    first = (x.page.money()["usage"] or [dict.fromkeys(keys, 0)])[0]
    billed(700)
    billed(1100)
    assert x.asks({"openai": 1}) == []
    billed(1101)
    assert x.asks({"openai": 1}) == ["LIMIT_PRICE_COST:openai"] and x.asks({"heygen": 1}) == []
    m = x.page.money()
    u = m["usage"][0]
    assert [u[k] - first[k] for k in keys] == [3, 3000, 2901, 2] and m["price_state"] == "cost"
    assert x.page.prices("openai", status=422, full_name=None)["error_code"] == "FULL_NAME_REQUIRED"  # the same maximums, but a person looks
    x.page.prices("openai")
    assert x.asks({"openai": 1}) == []


# ---- a changed list -----------------------------------------------------------------------------------------------------------------------------
def test_a_changed_list_waits_for_a_person_and_goes_on_by_itself_only_with_the_accepted_change(x, db, admin_engine, monkeypatch):
    x.page.prices("openai", factor=1.5, tolerance=10)
    x.page.prices("heygen", factor=1.0, tolerance=10)
    x.write(openai=("words-1", "1k_tokens", 1500, 9900))  # 10 % more, below its maximum
    for p in RATES:
        assert x.asks({p: 1}) == [f"CLIENT_PRICES_CHANGED:{p}"], p  # the rule of today, whatever the maximums say
    with db.scoped(T, B) as conn:
        assert amendments.accepted(conn, 3) is None
        assert provider_prices.accepted(conn, "openai", GA.price_list(), x.sha) is False
    with prices_follow(admin_engine, monkeypatch):
        _inside(x)
    for p in RATES:
        assert set(x.asks({p: 1})) >= {f"CLIENT_PRICES_CHANGED:{p}"}, p  # withdrawn: a person again, at once


def _inside(x) -> None:
    for p in RATES:
        assert x.asks({p: 1}) == [], p
    assert x.page.call("admin", "GET", "/providers")["automatic"] is True
    x.write(openai=("words-1", "1k_tokens", 1500, 9901))  # further than the tolerance: a person
    assert x.asks({"openai": 1}) == ["CLIENT_PRICES_CHANGED:openai"] and x.asks({"heygen": 1}) == []
    x.write(elevenlabs=("voice-1", "character", 101, 0))  # nobody set a maximum for this one
    assert x.asks({"elevenlabs": 1}) == ["CLIENT_PRICES_CHANGED:elevenlabs"] and x.asks({"openai": 1}) == []
    x.write(openai=("words-1", "1k_tokens", 1500, 9900), source="AI_DOCS_READ")
    assert x.page.money()["price_state"] == "none" and x.page.money()["may_order"] is False
    x.write(heygen=("face-1", "second", 0, 100_001))
    assert set(x.asks({"heygen": 1})) == {"CLIENT_PRICES_CHANGED:heygen", "LIMIT_PRICE_ABOVE:heygen"}


def test_on_a_server_the_approval_of_the_two_people_follows_the_same_rule(x, db, settings, admin_engine, monkeypatch):
    from brain_nexus.tests.m45_paid import server_people

    two = server_people(monkeypatch, db, settings)
    monkeypatch.setenv("BN_ENV", "staging")
    two.open(days=None)
    no = {"code": None}
    x.page.prices("openai", factor=1.5, tolerance=10, **no)
    x.page.prices("heygen", factor=1.5, tolerance=10, **no)

    def shut():
        with db.scoped(T) as conn:
            return cs.closed(None, settings, conn, GA.price_list())

    assert shut() is None and x.asks({"openai": 1}) == []
    x.write(openai=("words-1", "1k_tokens", 1500, 9900))
    assert shut() == "ACTIVATION_PRICES_CHANGED" and x.page.money()["price_state"] == "waits"
    with prices_follow(admin_engine, monkeypatch):
        assert shut() is None and x.asks({"openai": 1}) == [] and x.page.money()["price_state"] == "within"
        x.write(openai=("words-1", "1k_tokens", 1500, 12_000), heygen=("face-1", "second", 0, 105_000))
        assert x.asks({"heygen": 1}) == [] and shut() is None  # one provider waits, the others go on
        assert "ACTIVATION_PRICES_CHANGED" in x.asks({"openai": 1}) and x.page.money()["price_state"] == "waits"
        two.end()
        assert shut() == "ACTIVATION_ENDED"
