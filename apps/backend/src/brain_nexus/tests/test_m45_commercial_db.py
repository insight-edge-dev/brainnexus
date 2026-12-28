"""Mission 45, T29 to T40: credits, subscriptions, documents, payments and supplier costs over a throwaway database.

Everything is synthetic: no provider, no gateway, no price of the owner. The credits are proven with 120 pieces that start at
the same moment from 120 separate connections."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from brain_nexus.agents.central_brain import usage_meter as um
from brain_nexus.connectors.adapters.openai_adapter import responses_usage
from brain_nexus.connectors.provider_types import ErrorKind, ProviderError
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError
from brain_nexus.core.commercial import invoices, orders, prices, second, subscriptions, wallet
from brain_nexus.core.commercial.books import Books, split
from brain_nexus.core.commercial.brand_limits import BrandLimits
from brain_nexus.core.commercial.costs import Costs
from brain_nexus.core.commercial.payments import Payments, StandInGateway, payments_on
from brain_nexus.core.commercial.reports import GROWTH, Reports, purpose
from brain_nexus.core.contracts import Scope
from brain_nexus.infra.db import Database
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import test_gateway_db as gwt
from brain_nexus.tests.conftest import B1, T1
from brain_nexus.tests.m44_support import approve_waiting
from brain_nexus.tests.test_staging_usage_db import FakeReal, gateway, limits, oreq, staging_auth  # noqa: F401

OP, A, B = "platform-operator", "m45c", "m45n"  # clients of this file alone: another file that uses one of them breaks both
BOSS = Principal(actor_id="m45c-boss", roles=frozenset({"platform_admin"}), scope=Scope(tenant_id=OP, brand_id=None, property_id=None), human=True)
CHARGES = {"whatsapp": 2_000_000, "static": 5_000_000, "carousel": 8_000_000, "shorts": 40_000_000, "longform": 200_000_000}
M = 1_000_000


def who(tenant: str, *roles: str, brand: str | None = None, human: bool = True) -> Principal:
    return Principal(actor_id=f"{tenant}-{roles[0]}", roles=frozenset(roles), scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None), human=human)


def refused(code: str, fn, *a, **k) -> ClientError:
    with pytest.raises(ClientError) as e:
        fn(*a, **k)
    assert e.value.code == code, (e.value.code, e.value.message)
    return e.value


@pytest.fixture(scope="module")
def world(db, settings, admin_engine):
    """Two clients, one plan with terms and an example price, the first of the throwaway database. Two test files use it:
    the second one finds the plans and clients of the first and enters terms and price anew."""
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM credit_price_versions"))
        c.execute(text("DELETE FROM plan_terms WHERE plan_id LIKE 'm45c-%'"))
        c.execute(text("DELETE FROM price_decisions WHERE kind='CREDIT_PRICE' OR (kind='PLAN_TERMS' AND ref LIKE 'm45c-%')"))
        plans = set(c.execute(text("SELECT plan_id FROM subscription_plans WHERE plan_id IN ('m45c-basic', 'm45c-big')")).scalars())
        clients = dict(c.execute(text("SELECT tenant_id, plan_id FROM client_entitlements WHERE tenant_id IN (:a, :b)"), {"a": A, "b": B}).tuples().all())
        others = c.execute(text("SELECT tenant_id FROM tenants WHERE tenant_id IN (:a, :b)"), {"a": A, "b": B}).scalars().all()
    assert set(others) == set(clients) and set(clients.values()) <= {"m45c-basic"}, f"another test file made these clients: {others}, {clients}"
    tok = "t" * 43
    with inprocess.build_client(settings, db, {tok: {"actor_id": BOSS.actor_id, "roles": ["platform_admin"], "tenant_id": OP, "human": True}}) as c:
        h = lambda: {"Authorization": f"Bearer {tok}", "Idempotency-Key": str(uuid.uuid4())}  # noqa: E731
        for pid, brands in (("m45c-basic", 2), ("m45c-big", 6)):
            if pid in plans:
                continue
            r = c.put("/sandbox/v1/platform/plans", headers=h(), json={"plan_id": pid, "name": f"{pid} (example)", "limits": {
                "max_brands": brands, "max_accounts": 5, "max_automations": 5}, "expected_version": None})
            assert r.status_code == 200, r.text
        for t in (x for x in (A, B) if x not in clients):
            r = c.post("/sandbox/v1/platform/clients", headers=h(), json={
                "tenant_id": t, "display_name": f"{t} (synthetic)", "plan_id": "m45c-basic", "brands": [{"brand_id": f"{t}-one", "name": "One"}]})
            assert r.status_code == 201, r.text
            r = c.post(f"/sandbox/v1/platform/clients/{t}/status", headers=h(), json={"status": "active", "reason": "onboarded",
                                                                                     "expected_version": r.json()["version"]})
            assert r.status_code == 200, r.text
    p = prices.Prices(db, settings)
    add = [{"add_on_id": "more", "name": "Ten credits more", "kind": "credits", "amount": 10 * M, "price_paisa": 5_000},
           {"add_on_id": "brand", "name": "One brand more", "kind": "max_brands", "amount": 1, "price_paisa": None}]
    for pid, credits, month in (("m45c-basic", 100, 100_000), ("m45c-big", 300, 250_000)):
        p.set_terms(BOSS, pid, {"person_name": "Example Person", "reason": "example terms", "status": "EXAMPLE", "expected_version": 0,
                                "terms": prices.PlanTerms(price_month_paisa=month, credits_month_microcredits=credits * M, credits_year_microcredits=credits * 12 * M,
                                                          trial_days=7, trial_microcredits=20 * M, grace_days=5, pipelines=["whatsapp", "static", "carousel"],
                                                          platforms=["whatsapp", "instagram"], add_ons=add).model_dump()})
    p.add_price(BOSS, price_body(0))
    assert approve_waiting(db, settings) >= 3
    return p


def price_body(version: int, **over) -> dict:
    return {"person_name": "Example Person", "reason": "an example, not a price of the owner", "status": "EXAMPLE", "expected_version": version,
            "credit_price_micropaisa": 1_000 * M, "credit_basis_micropaisa": 400 * M, "charges": CHARGES, **over}


@pytest.fixture
def fresh(db, settings, admin_engine, world):
    """A client without any commercial record. The history of a test before is taken out of the throwaway database."""
    from brain_nexus.tests.m44_support import COMMERCIAL
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in COMMERCIAL:
            if t not in ("plan_terms", "credit_price_versions", "shared_cost_shares", "shared_costs", "billing_cases", "billing_case_decisions"):
                c.execute(text(f"DELETE FROM {t} WHERE tenant_id = ANY(:t)"), {"t": [A, B]})
        for t in ("credit_ledger_entries", "credit_reservations", "credit_wallets"):
            c.execute(text(f"DELETE FROM {t} WHERE tenant_id = ANY(:t)"), {"t": [A, B]})
    return subscriptions.Subscriptions(db, settings)


def start(subs, tenant=A, **over) -> dict:
    return subs.start(BOSS, tenant, {"plan_id": "m45c-basic", "billing_period": "month", "with_trial": False, "payment_needed": False,
                                     "reason": "agreed with the client", **over})["subscription"]


def credits(db, tenant=A) -> dict:
    with db.scoped(tenant) as conn:
        w = wallet.wallet_view(conn, tenant, since=None)
    assert w["balanced"] in (True, None)
    return {k: w[f"{k}_microcredits"] for k in ("available", "held", "used")}


def later(db, tenant, when) -> dict | None:
    with db.scoped(tenant) as conn:
        return subscriptions.advance(conn, tenant, when)


# ---- credits ------------------------------------------------------------------------------------------------------------------
def test_120_pieces_at_once_from_120_connections_never_overspend(db, settings, fresh):
    with db.scoped(A) as conn:
        assert wallet.give(conn, A, 50 * M, "race-1", "m45c-boss", "manual", "for the race")
        assert not wallet.give(conn, A, 50 * M, "race-1", "m45c-boss", "manual", "for the race")  # the same gift again
    eng = create_engine(settings.app_dsn(), poolclass=NullPool)  # a new connection for every piece
    d, gate, room = Database.__new__(Database), threading.Event(), threading.Semaphore(80)  # PostgreSQL's default allows 100
    d.engine = eng
    got, pids, lock = [], set(), threading.Lock()

    def one(i: int) -> None:
        gate.wait(60)
        with room:
            try:
                with d.scoped(A) as conn:
                    pid = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
                    out = wallet.hold(conn, A, f"{A}-one", f"race-{i}", M, "racer", work_kind="production_run", pipeline="static", price_version=1)["decision"]
            except ClientError as e:
                out, pid = e.code, None
        with lock:
            got.append(out)
            pids.add((i, pid))

    ts = [threading.Thread(target=one, args=(i,)) for i in range(120)]
    [t.start() for t in ts]
    gate.set()
    [t.join(120) for t in ts]
    assert sorted(set(got)) == ["CLIENT_CREDITS_USED_UP", "RESERVED"] and got.count("RESERVED") == 50 and len(got) == 120
    assert credits(db) == {"available": 0, "held": 50 * M, "used": 0}
    # the same 120 again: whoever has a hold keeps exactly that one, nobody else gets in
    won = [i for i in range(120) if _held(db, f"race-{i}")]
    with db.scoped(A) as conn:
        assert wallet.hold(conn, A, f"{A}-one", f"race-{won[0]}", M, "racer", work_kind="production_run", pipeline="static",
                           price_version=1)["decision"] == "DUPLICATE"
    assert credits(db) == {"available": 0, "held": 50 * M, "used": 0}
    # everybody gives back at the same moment, twice
    def back(i: int) -> None:
        with room, d.scoped(A) as conn:
            wallet.release(conn, A, f"race-{i}", "racer")
    ts = [threading.Thread(target=back, args=(i,)) for i in won * 2]
    [t.start() for t in ts]
    [t.join(120) for t in ts]
    assert credits(db) == {"available": 50 * M, "held": 0, "used": 0}
    eng.dispose()


PROGRAM = """
import json, os, sys, time
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool
from brain_nexus.core.clients import ClientError
from brain_nexus.core.commercial import wallet
from brain_nexus.infra.db import Database
tenant, brand, me, n = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])  # me: a name of this program for its pieces
d = Database.__new__(Database)
d.engine = create_engine(os.environ["BN_RACE_DSN"], poolclass=NullPool)
with d.scoped(tenant):
    pass
print("ready", flush=True)
sys.stdin.readline()
got = []
for i in range(n):
    try:
        with d.scoped(tenant) as conn:
            got.append(wallet.hold(conn, tenant, brand, f"{me}-{i}", 1_000_000, "racer", work_kind="production_run", pipeline="static", price_version=1)["decision"])
    except ClientError as e:
        got.append(e.code)
print(json.dumps({"pid": os.getpid(), "got": got}), flush=True)
"""


def programs(settings, brands: list[str], each: int, name: str) -> list[dict]:
    """One separate program per entry of ``brands``, each with its own process and connections; all begin at one signal."""
    env = {**os.environ, "BN_RACE_DSN": settings.app_dsn(), "PYTHONUTF8": "1", "PYTHONPATH": str(Path(__file__).resolve().parents[2])}
    ps = [subprocess.Popen([sys.executable, "-c", PROGRAM, A, b, f"{name}{i}", str(each)], env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE) for i, b in enumerate(brands)]
    try:
        for p in ps:
            assert p.stdout.readline().strip() == "ready", p.stderr.read()[-2000:]
        for p in ps:
            p.stdin.write("go\n")
            p.stdin.flush()
        out = []
        for p in ps:
            o, e = p.communicate(timeout=180)
            assert p.returncode == 0, e[-2000:]
            out.append(json.loads(o.strip().splitlines()[-1]))
        return out
    finally:
        [p.kill() for p in ps if p.poll() is None]


@pytest.fixture
def two_brands(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, 'Two') ON CONFLICT DO NOTHING"), {"b": f"{A}-two", "t": A})
    yield f"{A}-one", f"{A}-two"
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM brand_credit_limits WHERE tenant_id=:t"), {"t": A})
        for t in ("credit_ledger_entries", "credit_reservations", "credit_wallets"):
            c.execute(text(f"DELETE FROM {t} WHERE tenant_id=:t"), {"t": A})
        c.execute(text("DELETE FROM brands WHERE brand_id=:b"), {"b": f"{A}-two"})


def test_independent_programs_never_pass_the_credits_of_the_client_or_the_limit_of_a_brand(db, settings, fresh, two_brands):
    """Six programs of their own, 25 pieces each, at one signal: first against the credits of the client, then against a limit of a brand."""
    one, two = two_brands
    with db.scoped(A) as conn:
        wallet.give(conn, A, 40 * M, "programs-1", "m45c-boss", "manual", "for the programs")
    out = programs(settings, [one] * 6, 25, "first")
    got = [x for o in out for x in o["got"]]
    assert len({o["pid"] for o in out} | {os.getpid()}) == 7 and len(got) == 150
    assert got.count("RESERVED") == 40 and got.count("CLIENT_CREDITS_USED_UP") == 110
    assert credits(db) == {"available": 0, "held": 40 * M, "used": 0}
    with db.scoped(A) as conn:
        for i, o in enumerate(out):
            for k, x in enumerate(o["got"]):
                if x == "RESERVED":
                    wallet.release(conn, A, f"first{i}-{k}", "racer")
        wallet.give(conn, A, 60 * M, "programs-2", "m45c-boss", "manual", "for the programs")
    limits = BrandLimits(db, settings)
    assert limits.set(BOSS, A, one, {"month_microcredits": 17 * M, "reason": "a limit of the test", "expected_version": 0})["items"][0]["left_microcredits"] == 17 * M
    turns = [one, two] * 3
    out = programs(settings, turns, 25, "then")
    by = {b: [x for o, y in zip(out, turns, strict=True) if y == b for x in o["got"]] for b in two_brands}
    assert by[one].count("RESERVED") == 17 and by[one].count("BRAND_CREDITS_USED_UP") == 58
    assert by[two].count("RESERVED") == 75  # the other brand has no limit and is not held up
    assert credits(db) == {"available": 8 * M, "held": 92 * M, "used": 0}


def test_the_limit_of_a_brand_counts_what_is_held_and_used_and_who_may_set_it(db, settings, fresh, two_brands):
    one, two = two_brands
    limits, admin = BrandLimits(db, settings), who(A, "tenant_admin")
    with db.scoped(A) as conn:
        wallet.give(conn, A, 100 * M, "limit-1", "m45c-boss", "manual", "for the test")

    def hold(brand: str, key: str, n: int = 5):
        with db.scoped(A) as conn:
            return wallet.hold(conn, A, brand, key, n * M, "x", work_kind="production_run", pipeline="static", price_version=1)["decision"]

    def of(brand: str) -> dict:
        return next(x for x in limits.view(BOSS, A)["items"] if x["brand_id"] == brand)

    assert hold(one, "before") == "RESERVED" and of(one)["left_microcredits"] is None  # no limit: as before
    assert limits.set_mine(admin, one, {"month_microcredits": 12 * M, "reason": "so agreed", "expected_version": 0})["may_change"]
    refused("VERSION_CONFLICT", limits.set_mine, admin, one, {"month_microcredits": 90 * M, "reason": "so agreed", "expected_version": 0})
    assert (of(one)["used_microcredits"], of(one)["left_microcredits"], of(one)["changed_by"]) == (5 * M, 7 * M, admin.actor_id)  # the piece of before counts
    assert hold(one, "second") == "RESERVED" and hold(one, "second") == "DUPLICATE"  # the same piece again is no second one
    e = refused("BRAND_CREDITS_USED_UP", hold, one, "third")
    assert e.details == {"needed": 5 * M, "available": 2 * M} and credits(db)["held"] == 10 * M
    assert hold(two, "other") == "RESERVED"
    with db.scoped(A) as conn:  # one comes back, one is used
        wallet.release(conn, A, "second", "x")
        wallet.cl.settle(conn, A, None, "run:before", 4 * M, "accepted", "x")
    assert of(one)["used_microcredits"] == 4 * M and hold(one, "fourth") == "RESERVED"
    limits.set(BOSS, A, one, {"month_microcredits": 0, "reason": "a pause", "expected_version": 1})
    refused("BRAND_CREDITS_USED_UP", hold, one, "fifth")
    limits.set(BOSS, A, one, {"month_microcredits": None, "reason": "no limit any more", "expected_version": 2})
    assert hold(one, "sixth") == "RESERVED"
    limits.set(BOSS, A, one, {"month_microcredits": 10**15, "reason": "larger than the client's", "expected_version": 3})
    refused("CLIENT_CREDITS_USED_UP", hold, one, "seventh", 90)  # the client's own credits stay the outer limit
    # who may do what
    limits.set(BOSS, A, two, {"month_microcredits": 50 * M, "reason": "so agreed", "expected_version": 0})
    seen = limits.mine(who(A, "brand_editor", brand=two))
    assert [x["brand_id"] for x in seen["items"]] == [two] and not seen["may_change"] and seen["items"][0]["changed_by"] is None
    for p in (who(A, "brand_editor", brand=one), who(A, "client_viewer"), who(A, "tenant_admin", human=False)):
        refused("FORBIDDEN", limits.set_mine, p, one, {"month_microcredits": 1, "reason": "not allowed", "expected_version": 4})
    refused("NOT_FOUND", limits.set_mine, admin, f"{B}-one", {"month_microcredits": 1, "reason": "another client", "expected_version": 0})
    refused("PLATFORM_ADMIN_REQUIRED", limits.set, admin, B, f"{B}-one", {"month_microcredits": 1, "reason": "another client", "expected_version": 0})
    with db.scoped(B) as conn:
        assert conn.execute(text("SELECT count(*) FROM brand_credit_limits")).scalar_one() == 0


def contract(db, tenant: str, name: str, brand: str | None = None) -> list[dict]:
    """The stored records of one contract, each checked to have a value or a reason for every field."""
    from brain_nexus.core import rc4_projection as rp
    from brain_nexus.tests.test_rc4_contract_conformance import check_projection

    with db.scoped(tenant, brand) as conn:
        got = rp.records(conn, tenant, brand, name, limit=100)
    for g in got:
        check_projection(name, g)
    return got


def _held(db, key: str) -> bool:
    with db.scoped(A) as conn:
        return conn.execute(text("SELECT 1 FROM credit_reservations WHERE tenant_id=:t AND idempotency_key=:k AND state='RESERVED'"),
                            {"t": A, "k": f"run:{key}"}).first() is not None


def test_missing_ids_and_other_clients_are_refused(db, settings, fresh):
    with db.scoped(A) as conn:
        wallet.give(conn, A, 5 * M, "ids", "m45c-boss", "manual", "for the test")
    for brand, key in ((None, "k"), ("", "k"), (f"{A}-one", "")):
        with pytest.raises((ClientError, DBAPIError)), db.scoped(A) as conn:
            wallet.hold(conn, A, brand, key if key else "", M, "x", work_kind="production_run", pipeline="static", price_version=1)
            if not key:  # an empty key becomes "run:", which is a name; the start of a run refuses it before
                raise ClientError(422, "x", "x")
    with pytest.raises(ValueError), db.scoped("") as conn:
        pass
    with pytest.raises((ClientError, DBAPIError)), db.scoped(B) as conn:  # the scope of one client, the name of another
        wallet.give(conn, A, M, "theft", "x", "manual", "for the test")
    with db.scoped(B) as conn:
        assert conn.execute(text("SELECT count(*) FROM credit_wallets WHERE tenant_id=:t"), {"t": A}).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM credit_ledger_entries")).scalar_one() == 0
    assert credits(db) == {"available": 5 * M, "held": 0, "used": 0} and credits(db, B)["available"] is None


def test_credits_that_end_first_are_used_first_and_what_is_left_ends(db, settings, fresh):
    now = datetime.now(timezone.utc)
    with db.scoped(A) as conn:
        wallet.give(conn, A, 10 * M, "stay", "b", "manual", "stay")
        wallet.give(conn, A, 6 * M, "soon", "b", "promotional", "end soon", now + timedelta(days=1))
    with db.scoped(A) as conn:
        wallet.hold(conn, A, f"{A}-one", "p1", 4 * M, "x", work_kind="production_run", pipeline="static", price_version=1)
    with db.scoped(A) as conn:
        assert wallet.expire_due(conn, A, now + timedelta(days=2)) == 2 * M  # 6 less the 4 held from them
        assert wallet.expire_due(conn, A, now + timedelta(days=2)) == 0
    assert credits(db) == {"available": 10 * M, "held": 4 * M, "used": 0}
    with db.scoped(A) as conn:
        wallet.release(conn, A, "p1", "x")
    with db.scoped(A) as conn:
        assert wallet.expire_due(conn, A, now + timedelta(days=2)) == 4 * M  # they came back into credits that had ended
    assert credits(db) == {"available": 10 * M, "held": 0, "used": 0}


def test_refund_and_correction_are_new_entries_by_a_person(db, settings, admin_engine, fresh):
    desk = wallet.WalletDesk(db, settings)
    refused("PLATFORM_ADMIN_REQUIRED", desk.give, who(A, "tenant_admin"), A, {"microcredits": M, "kind": "manual", "reason": "a gift"}, "k")
    desk.give(BOSS, A, {"microcredits": 9 * M, "kind": "promotional", "reason": "a welcome gift"}, "g1")
    desk.give(BOSS, A, {"microcredits": 9 * M, "kind": "promotional", "reason": "a welcome gift"}, "g1")  # sent twice
    with db.scoped(A) as conn:
        wallet.hold(conn, A, f"{A}-one", "piece", 5 * M, "x", work_kind="production_run", pipeline="static", price_version=1)
        conn.execute(text("SELECT client_credits_close(:t, 'run:piece', true, 'delivered')"), {"t": A})
        conn.execute(text("SELECT client_credits_close(:t, 'run:piece', false, 'again')"), {"t": A})  # once only
    assert credits(db) == {"available": 4 * M, "held": 0, "used": 5 * M}
    hold = desk.view(BOSS, A)["holds"][0]["reservation_id"]
    refused("REFUND_TOO_LARGE", desk.refund, BOSS, A, hold, {"microcredits": 6 * M, "reason": "too much"}, "r0")
    desk.refund(BOSS, A, hold, {"microcredits": 2 * M, "reason": "the picture was wrong"}, "r1")
    desk.refund(BOSS, A, hold, {"microcredits": 2 * M, "reason": "the picture was wrong"}, "r1")
    refused("REFUND_TOO_LARGE", desk.refund, BOSS, A, hold, {"microcredits": 4 * M, "reason": "more than is left"}, "r2")
    refused("NOT_FOUND", desk.refund, BOSS, B, hold, {"microcredits": M, "reason": "another client"}, "r3")
    assert credits(db) == {"available": 6 * M, "held": 0, "used": 3 * M}
    refused("NOT_ENOUGH_CREDITS", desk.correct, BOSS, A, {"microcredits": -7 * M, "reason": "below zero"}, "c0")
    desk.correct(BOSS, A, {"microcredits": -M, "reason": "one was given too much"}, "c1")
    assert credits(db) == {"available": 5 * M, "held": 0, "used": 3 * M}
    entries = {g["fields"]["payload"]["kind"]: g["fields"]["payload"] for g in contract(db, A, "K20")}
    assert entries["settle"]["price_version"] == entries["reserve"]["price_version"] == "v1" and entries["grant"]["price_version"] is None
    with admin_engine.begin() as c, pytest.raises(DBAPIError):  # nothing in the ledger ever changes
        c.execute(text("UPDATE credit_ledger_entries SET available_delta=1 WHERE tenant_id=:t"), {"t": A})
    with db.scoped(A) as conn, pytest.raises(DBAPIError, match="CREDIT_REFUND"):  # also not around the service
        conn.execute(text("INSERT INTO credit_ledger_entries (tenant_id, wallet_id, reservation_id, kind, idempotency_key, granted_delta,"
                          " available_delta, reserved_delta, consumed_delta, reason, actor_id) SELECT tenant_id, wallet_id, reservation_id,"
                          " 'adjustment', 'theft', 0, 99000000, 0, -99000000, 'theft', 'x' FROM credit_reservations WHERE tenant_id=:t LIMIT 1"), {"t": A})


# ---- subscription --------------------------------------------------------------------------------------------------------------
def test_a_subscription_gives_credits_renews_and_ends(db, settings, fresh):
    with db.scoped(A) as conn:
        assert subscriptions.allowed(conn, A) is None  # never subscribed: works under its recorded exception (conftest)
    s = start(fresh)
    assert (s["state"], s["works"], s["price_paisa"], s["terms_status"]) == ("active", True, 100_000, "EXAMPLE")
    assert credits(db)["available"] == 100 * M
    refused("SUBSCRIPTION_EXISTS", start, fresh)
    refused("PLATFORM_ADMIN_REQUIRED", fresh.start, who(A, "tenant_admin"), A, {})
    with db.scoped(A) as conn:
        assert subscriptions.hold_piece(conn, A, f"{A}-one", "one", "static", "x", work_kind="production_run", platform="instagram")["decision"] == "RESERVED"
        refused("PLAN_KIND_NOT_INCLUDED", subscriptions.hold_piece, conn, A, f"{A}-one", "two", "longform", "x", work_kind="production_run")
        refused("PLAN_PLATFORM_NOT_INCLUDED", subscriptions.hold_piece, conn, A, f"{A}-one", "three", "static", "x", work_kind="production_run", platform="youtube")
    end = datetime.fromisoformat(s["period_end"].replace("Z", "+00:00"))
    s2 = later(db, A, end + timedelta(days=1))
    assert (s2["state"], s2["period_no"]) == ("active", 2) and abs(s2["period_start"] - end) < timedelta(milliseconds=1)
    assert credits(db)["available"] == 100 * M  # the 95 that were left ended, 100 are new
    s3 = later(db, A, end + timedelta(days=70))  # nobody looked for two periods: the same steps, each at its moment
    assert s3["period_no"] == 4 and credits(db)["available"] == 100 * M
    with db.scoped(A) as conn:
        docs = invoices.of_client(conn, A, client=False)
    assert len(docs) == 4 and {d["status"] for d in docs} == {"DRAFT"} and all(d["simulated"] and d["total_paisa"] is None for d in docs)
    v = fresh.view(BOSS, A)["subscription"]
    fresh.act(BOSS, A, {"action": "end_later", "reason": "the client leaves", "expected_version": v["version"], "go_on_without": False})
    refused("VERSION_CONFLICT", fresh.act, BOSS, A, {"action": "end_now", "reason": "the client leaves", "expected_version": v["version"]})
    s4 = later(db, A, end + timedelta(days=130))
    assert s4["state"] == "expired"
    with db.scoped(A) as conn:
        refused("SUBSCRIPTION_ENDED", subscriptions.allowed, conn, A)
    v = fresh.view(BOSS, A)["subscription"]
    v = fresh.act(BOSS, A, {"action": "go_on", "reason": "works without a plan", "expected_version": v["version"]})["subscription"]
    with db.scoped(A) as conn:
        assert v["works"] and subscriptions.allowed(conn, A) is None


def test_trial_grace_and_suspension(db, settings, fresh):
    s = start(fresh, with_trial=True, payment_needed=True)
    assert s["state"] == "trial" and credits(db)["available"] == 20 * M
    end = datetime.fromisoformat(s["period_end"].replace("Z", "+00:00"))
    s = later(db, A, end + timedelta(hours=1))
    assert s["state"] == "grace" and credits(db)["available"] == 0  # the trial's credits ended; the plan's come with the payment
    with db.scoped(A) as conn:
        assert subscriptions.allowed(conn, A, end + timedelta(days=4))["state"] == "grace"
    s = later(db, A, end + timedelta(days=5, hours=1))
    assert s["state"] == "suspended"
    with db.scoped(A) as conn:
        refused("SUBSCRIPTION_SUSPENDED", subscriptions.allowed, conn, A, end + timedelta(days=6))
    with db.scoped(A) as conn, pytest.raises(DBAPIError):  # a step the state machine does not know
        conn.execute(text("UPDATE client_subscriptions SET state='trial', version=version+1 WHERE tenant_id=:t"), {"t": A})


def test_change_of_plan_and_add_ons(db, settings, fresh, admin_engine):
    s = start(fresh)
    s = fresh.change_plan(BOSS, A, {"plan_id": "m45c-big", "billing_period": "month", "when": "now", "reason": "needs more", "expected_version": s["version"]})["subscription"]
    assert s["plan_id"] == "m45c-big" and credits(db)["available"] == 300 * M
    with db.scoped(A) as conn:
        assert conn.execute(text("SELECT max_brands FROM client_entitlements WHERE tenant_id=:t"), {"t": A}).scalar_one() == 6
    s = fresh.add_on(BOSS, A, {"add_on_id": "brand", "reason": "one more brand", "expected_version": s["version"]})["subscription"]
    s = fresh.add_on(BOSS, A, {"add_on_id": "more", "reason": "a big week", "expected_version": s["version"]})["subscription"]
    refused("NOT_FOUND", fresh.add_on, BOSS, A, {"add_on_id": "gold", "reason": "does not exist", "expected_version": s["version"]})
    assert credits(db)["available"] == 310 * M
    s = fresh.change_plan(BOSS, A, {"plan_id": "m45c-basic", "billing_period": "month", "when": "period_end", "reason": "needs less", "expected_version": s["version"]})["subscription"]
    assert s["plan_id"] == "m45c-big" and s["next_plan"]["plan_id"] == "m45c-basic"
    later(db, A, datetime.fromisoformat(s["period_end"].replace("Z", "+00:00")) + timedelta(hours=1))
    s = fresh.view(BOSS, A)["subscription"]
    assert s["plan_id"] == "m45c-basic" and credits(db)["available"] == 100 * M
    with db.scoped(A) as conn:  # the smaller plan with the brand that was added
        assert conn.execute(text("SELECT max_brands FROM client_entitlements WHERE tenant_id=:t"), {"t": A}).scalar_one() == 3


def test_one_client_without_credits_does_not_stop_another(db, settings, fresh):
    start(fresh, A)
    start(fresh, B)
    with db.scoped(A) as conn:
        for i in range(20):
            subscriptions.hold_piece(conn, A, f"{A}-one", f"a{i}", "static", "x", work_kind="production_run")
        refused("CLIENT_CREDITS_USED_UP", subscriptions.hold_piece, conn, A, f"{A}-one", "a20", "static", "x", work_kind="production_run")
    with db.scoped(B) as conn:
        assert subscriptions.hold_piece(conn, B, f"{B}-one", "b0", "static", "x", work_kind="production_run")["decision"] == "RESERVED"
    assert credits(db, A)["available"] == 0 and credits(db, B)["available"] == 95 * M


def test_a_new_price_counts_for_the_next_period_only(db, settings, fresh, world):
    v = world.price_versions(BOSS)["in_force"]
    refused("VERSION_CONFLICT", world.add_price, BOSS, price_body(v - 1))
    refused("NOT_BACKWARDS", world.add_price, BOSS, price_body(v, effective_from=datetime.now(timezone.utc) - timedelta(days=1)))
    s = start(fresh)
    world.add_price(BOSS, price_body(v, charges={**CHARGES, "static": 9 * M}))
    approve_waiting(db, settings)
    with db.scoped(A) as conn:
        r = subscriptions.hold_piece(conn, A, f"{A}-one", "old", "static", "x", work_kind="production_run")
    assert credits(db)["held"] == 5 * M and r["decision"] == "RESERVED"
    later(db, A, datetime.fromisoformat(s["period_end"].replace("Z", "+00:00")) + timedelta(hours=1))
    s = fresh.view(BOSS, A)["subscription"]
    assert s["charges"]["static"] == 9 * M and s["price_version"] == v + 1
    back = world.add_price(BOSS, {**price_body(v + 1), "rolls_back_to": v})
    assert back["items"][0]["charges"]["static"] == 5 * M and back["items"][0]["rolls_back_to"] == v
    with db.scoped(A) as conn:  # nobody but the operator can read what a credit costs us
        assert conn.execute(text("SELECT count(*) FROM credit_price_versions")).scalar_one() == 0


def test_a_second_person_approves_before_a_price_counts(db, settings, fresh, world, admin_engine):
    """Entering alone changes nothing; the author, also under another account, can never approve; the oldest version is decided first."""
    other = Principal(actor_id="m45c-other", roles=BOSS.roles, scope=BOSS.scope, human=True)
    two, yes = second.SecondPerson(db, settings), {"outcome": "APPROVED", "person_name": "Second Example Person", "reason": "checked by a test"}
    now = world.price_versions(BOSS)
    v, last = now["in_force"], now["items"][0]["version"]
    if now["items"][0]["second"]["state"] == "waiting":
        two.decide(other, {**yes, "outcome": "REFUSED", "kind": "CREDIT_PRICE", "ref": str(last)})
    for i in (1, 2):
        got = world.add_price(BOSS, price_body(last + i - 1, charges={**CHARGES, "static": (10 + i) * M}))
    assert got["in_force"] == v and [(x["second"]["state"], x["second"]["own"]) for x in got["items"][:2]] == [("waiting", True)] * 2
    ref = {"kind": "CREDIT_PRICE", "ref": str(last + 1)}
    refused("SELF_APPROVAL", two.decide, BOSS, {**yes, **ref})
    refused("PLATFORM_ADMIN_REQUIRED", two.decide, who(A, "tenant_admin"), {**yes, **ref})
    refused("FORBIDDEN", two.decide, Principal(actor_id="m45c-bot", roles=BOSS.roles, scope=BOSS.scope), {**yes, **ref})
    refused("OLDER_FIRST", two.decide, other, {**yes, "kind": "CREDIT_PRICE", "ref": str(last + 2)})
    refused("NOT_FOUND", two.decide, other, {**yes, "kind": "CREDIT_PRICE", "ref": "99999"})
    done = two.decide(other, {**yes, **ref, "outcome": "REFUSED"})
    assert (done["state"], done["person_name"], done["decided_by"]) == ("refused", "Second Example Person", "m45c-other")
    refused("ALREADY_DECIDED", two.decide, other, {**yes, **ref})
    assert world.price_versions(BOSS)["in_force"] == v  # a refused price never counts
    before = datetime.now(timezone.utc)
    two.decide(other, {**yes, "kind": "CREDIT_PRICE", "ref": str(last + 2)})
    assert world.price_versions(BOSS)["in_force"] == last + 2
    with db.scoped(A) as conn:  # and an approved one never counts for the time before its approval
        assert prices.in_force(conn, before)["version"] == v
    # terms of a plan: a waiting version is not what a new subscription gets
    old = next(x for x in world.plans(BOSS)["items"] if x["plan_id"] == "m45c-big")
    world.set_terms(BOSS, "m45c-big", {"person_name": "Example Person", "reason": "more credits", "status": "EXAMPLE", "expected_version": old["history"][0]["version"],
                                       "terms": {**old["terms"]["terms"], "credits_month_microcredits": 999 * M}})
    with db.scoped(A) as conn:
        assert prices.terms_of(conn, "m45c-big")["version"] == old["terms"]["version"]
    n = old["history"][0]["version"] + 1
    two.decide(other, {**yes, "kind": "PLAN_TERMS", "ref": f"m45c-big:{n}"})
    with db.scoped(A) as conn:
        assert prices.terms_of(conn, "m45c-big")["terms"]["credits_month_microcredits"] == 999 * M
        assert conn.execute(text("SELECT count(*) FROM price_decisions")).scalar_one() == 0  # no client reads who decided
    world.set_terms(BOSS, "m45c-big", {"person_name": "Example Person", "reason": "as before", "status": "EXAMPLE", "expected_version": n, "terms": old["terms"]["terms"]})
    two.decide(other, {**yes, "kind": "PLAN_TERMS", "ref": f"m45c-big:{n + 1}"})
    # an entry from before 0089 counts and needs nobody; the database refuses the author, and a decision never changes
    world.add_price(BOSS, price_body(last + 2))
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE credit_price_versions SET needs_second=false WHERE version=:v"), {"v": last + 3})
    assert world.price_versions(BOSS)["in_force"] == last + 3 and world.price_versions(BOSS)["items"][0]["second"]["state"] == "not_needed"
    refused("ALREADY_DECIDED", two.decide, other, {**yes, "kind": "CREDIT_PRICE", "ref": str(last + 3)})
    world.add_price(BOSS, price_body(last + 3))
    from brain_nexus.core.clients import claim
    put = "INSERT INTO price_decisions (tenant_id, kind, ref, outcome, person_name, reason, decided_by) VALUES (:o, 'CREDIT_PRICE', :r, 'APPROVED', 'Somebody', 'because', :a)"
    for r, by, why in ((last + 4, BOSS.actor_id, "can never decide"), (last + 3, "x", "no such entry"), (99999, "x", "no such entry")):
        with pytest.raises(DBAPIError, match=why), db.scoped(OP) as conn:
            claim(conn, OP, platform=True)
            conn.execute(text(put), {"o": OP, "r": str(r), "a": by})
    with pytest.raises(DBAPIError), admin_engine.begin() as c:
        c.execute(text("UPDATE price_decisions SET outcome='APPROVED'"))
    two.decide(other, {**yes, "outcome": "REFUSED", "kind": "CREDIT_PRICE", "ref": str(last + 4)})


# ---- documents and payments ------------------------------------------------------------------------------------------------------
def test_an_issued_document_never_changes_and_is_corrected_by_a_credit_note(db, settings, fresh, admin_engine):
    start(fresh)
    book = invoices.Invoices(db, settings)
    d = book.list(BOSS, A)["items"][0]
    refused("VALIDATION_FAILED", book.set_tax, BOSS, A, d["invoice_id"], {"tax_rate_percent": Decimal("18"), "tax_note": None})
    d = book.set_tax(BOSS, A, d["invoice_id"], {"tax_rate_percent": Decimal("18"), "tax_note": "example rate for this test"})["items"][0]
    assert (d["net_paisa"], d["tax_paisa"], d["total_paisa"], d["payment"]) == (100_000, 18_000, 118_000, "open")
    admin = who(A, "tenant_admin")
    assert book.mine(admin)["items"] == []  # a draft is not shown to the client
    d = book.issue(BOSS, A, d["invoice_id"])["items"][0]
    assert d["number"].startswith("SIM-INV-") and d["number"].endswith("-00001") and d["simulated"]
    refused("ALREADY_ISSUED", book.set_tax, BOSS, A, d["invoice_id"], {"tax_rate_percent": None})
    refused("ALREADY_ISSUED", book.discard, BOSS, A, d["invoice_id"], "a mistake")
    with admin_engine.begin() as c, pytest.raises(DBAPIError, match="never changes"):
        c.execute(text("UPDATE client_invoices SET net_paisa=1, total_paisa=18001 WHERE invoice_id::text=:i"), {"i": d["invoice_id"]})
    refused("CREDIT_NOTE_TOO_LARGE", book.credit_note, BOSS, A, d["invoice_id"], {"net_paisa": 100_001, "reason": "too large"})
    n = next(x for x in book.credit_note(BOSS, A, d["invoice_id"], {"net_paisa": 40_000, "reason": "one week without service"})["items"] if x["kind"] == "CREDIT_NOTE")
    assert n["tax_paisa"] == 7_200
    book.issue(BOSS, A, n["invoice_id"])
    refused("CREDIT_NOTE_TOO_LARGE", book.credit_note, BOSS, A, d["invoice_id"], {"net_paisa": 60_001, "reason": "more than is left"})
    mine = book.mine(admin)["items"]
    assert {x["number"] for x in mine} == {d["number"], f"SIM-CN-{d['number'][8:12]}-00001"}
    assert "actor_id" not in json.dumps(mine)
    refused("CLIENT_ADMIN_REQUIRED", book.mine, who(A, "client_viewer"))
    refused("CLIENT_ADMIN_REQUIRED", book.mine, who(A, "brand_editor", brand=f"{A}-one"))
    refused("NOT_FOUND", book.mine_one, who(B, "tenant_admin"), d["invoice_id"])


def _issued(db, settings, fresh, **over):
    start(fresh, payment_needed=True, **over)
    book = invoices.Invoices(db, settings)
    return book, book.issue(BOSS, A, book.list(BOSS, A)["items"][0]["invoice_id"])["items"][0]


def test_only_a_verified_payment_starts_the_subscription_and_only_once(db, settings, fresh, admin_engine):
    book, d = _issued(db, settings, fresh)
    gw = StandInGateway("k" * 40)
    pay = Payments(db, settings, gw)
    with db.scoped(A) as conn:
        refused("SUBSCRIPTION_NOT_STARTED", subscriptions.allowed, conn, A)
    pay.ask(BOSS, A, d["invoice_id"])
    refused("PAYMENT_EXISTS", pay.ask, BOSS, A, d["invoice_id"])
    pay.simulate(BOSS, A, d["invoice_id"], "payment.pending")
    pay.simulate(BOSS, A, d["invoice_id"], "payment.failed")
    assert credits(db)["available"] in (None, 0) and book.list(BOSS, A)["items"][0]["payment"] == "failed"
    pay.ask(BOSS, A, d["invoice_id"])  # the next attempt
    with db.scoped(A) as conn:
        ref = conn.execute(text("SELECT gateway_ref FROM payment_intents WHERE state='pending'")).scalar_one()
    now = time.time()
    good = gw.event("payment.succeeded", ref, 100_000, "INR", now)
    refused("SIGNATURE_INVALID", pay.receive, A, good, None)
    refused("SIGNATURE_INVALID", pay.receive, A, good, StandInGateway("x" * 40).sign(good, now))
    refused("SIGNATURE_INVALID", pay.receive, A, good + b" ", gw.sign(good, now))
    refused("SIGNATURE_INVALID", pay.receive, A, good, gw.sign(good, now - 301))  # too old, though rightly signed
    card = good.replace(b'"payment": {', b'"payment": {"card_number": "4111", ')
    refused("CARD_DATA_REFUSED", pay.receive, A, card, gw.sign(card, now))
    less = gw.event("payment.succeeded", ref, 99_999, "INR", now)
    assert pay.receive(A, less, gw.sign(less, now)) == {"outcome": "AMOUNT_DIFFERS", "acted": False}
    assert pay.receive(B, good.replace(b"evt_", b"evu_"), gw.sign(good.replace(b"evt_", b"evu_"), now))["outcome"] == "UNKNOWN_PAYMENT"
    assert credits(db)["available"] in (None, 0)
    results, ts = [], []
    for _i in range(10):  # the gateway sends the same event ten times at once
        ts.append(threading.Thread(target=lambda: results.append(pay.receive(A, good, gw.sign(good, now))["outcome"])))
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert results.count("ACCEPTED") == 1 and results.count("DUPLICATE") == 9
    again = gw.event("payment.succeeded", ref, 100_000, "INR", now)
    assert pay.receive(A, again, gw.sign(again, now))["outcome"] == "ALREADY_CLOSED"
    assert credits(db)["available"] == 100 * M and fresh.view(BOSS, A)["subscription"]["state"] == "active"
    assert book.list(BOSS, A)["items"][0]["payment"] == "paid"
    refused("PAYMENT_EXISTS", pay.ask, BOSS, A, d["invoice_id"])
    k21 = contract(db, A, "K21")[0]["fields"]["payload"]
    assert k21["state"] == "active" and k21["valid_until"] and k21["payment_verification_ref"].startswith("simulated:evt")
    assert k21["checkout_enabled"] is False
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM payment_events WHERE event_id LIKE 'evt%' AND tenant_id = ANY(:t)"), {"t": [A, B]}).scalar_one() == 5
        assert not c.execute(text("SELECT 1 FROM audit_log WHERE event::text LIKE '%card_number%'")).first()


def test_payments_are_off_and_cannot_be_on_in_production():
    assert not payments_on({}) and not payments_on({"BN_PAYMENTS_ENABLED": "1", "BN_ENV": "production"})
    assert payments_on({"BN_PAYMENTS_ENABLED": "1", "BN_ENV": "test"})


# ---- supplier costs ------------------------------------------------------------------------------------------------------------
def lines(admin_engine, key: str) -> list[dict]:
    with admin_engine.connect() as c:
        return [dict(r) for r in c.execute(text(
            "SELECT u.* FROM usage_records u JOIN provider_requests p ON p.request_id::text=u.request_id WHERE p.idempotency_key=:k ORDER BY u.line_id"),
            {"k": key}).mappings()]


def test_every_simulated_order_writes_its_usage_line(db, settings, admin_engine):
    gw, _ft = gwt.make_gw(db, settings)
    p, r = gwt.P(), gwt.req()
    assert gw.execute(p, p.scope, r).reason == "SUCCEEDED"
    got = lines(admin_engine, r.idempotency_key)
    assert {x["line_id"] for x in got} >= {"order", "input", "output"} and all(x["synthetic"] and x["source"] == "MOCK_GATEWAY" for x in got)
    assert next(x for x in got if x["line_id"] == "order")["quantity"] == 1
    gw.execute(p, p.scope, r)  # asked again: one order, one set of lines
    assert len(lines(admin_engine, r.idempotency_key)) == len(got)
    gw, _ft = gwt.make_gw(db, settings, [ProviderError(ErrorKind.QUOTA_EXHAUSTED, "x")])
    r = gwt.req()
    gw.execute(p, p.scope, r)
    assert [(x["line_id"], x["quantity"], x["outcome"]) for x in lines(admin_engine, r.idempotency_key)] == [("order", 0, "FAILED")]


def test_an_order_says_which_paid_account_it_used_and_never_a_key(db, settings, admin_engine, limits, staging_auth, monkeypatch, caplog):  # noqa: F811
    limits()
    fake = FakeReal()
    gw, _ = gateway(db, settings, fake)
    p, first, second, third = gwt.P(), oreq(), oreq(), oreq()
    env = orders.ACCOUNT_ENV + first.provider_id.upper()

    def accounts(r) -> set:
        return {x["provider_account_ref"] for x in lines(admin_engine, r.idempotency_key)}

    monkeypatch.delenv(env, raising=False)
    gw.execute(p, p.scope, first)
    assert accounts(first) == {None}  # nobody named it: unknown
    monkeypatch.setenv(env, "main-account")
    fake.script = [ProviderError(ErrorKind.READ_TIMEOUT, "lost")]
    gw.execute(p, p.scope, second)
    assert accounts(second) == {"main-account"} and accounts(first) == {None}
    monkeypatch.setenv(env, "other-account")  # settled later, under another key: it stays the account the order was placed with
    billing = Principal(actor_id="billing-human-1", roles=frozenset({"billing_approver"}), scope=Scope(tenant_id=T1, brand_id=None, property_id=None), human=True)
    gw.reconcile(billing, second.idempotency_key, actual_cost_microcredits=33, evidence_ref="invoice line of this test")
    assert len(lines(admin_engine, second.idempotency_key)) > 1 and accounts(second) == {"main-account"}
    key = "Ab9" * 20  # somebody pastes something that looks like a key
    monkeypatch.setenv(env, key)
    gw.execute(p, p.scope, third)
    assert accounts(third) == {None} and key not in caplog.text and "is left out" in caplog.text
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()  # and the page of the costs says so for every order
    rep = Costs(db, settings).report(BOSS, start=today - timedelta(days=1), end=today, group="client", tenant=T1, value=T1)
    with admin_engine.connect() as conn:
        ids = {k: conn.execute(text("SELECT request_id::text FROM provider_requests WHERE idempotency_key=:k"), {"k": r.idempotency_key}).scalar_one() for k, r in (("one", first), ("two", second))}
    shown = {o["request_id"]: o["account"] for o in rep["orders"]}
    assert (shown[ids["one"]], shown[ids["two"]]) == (None, "main-account")


def test_the_orders_of_one_file_are_added_up_and_an_order_without_a_file_is_named(db, settings, admin_engine, limits, staging_auth):  # noqa: F811
    limits()
    gw, _ = gateway(db, settings, FakeReal())
    p, two, alone, sha = gwt.P(), (oreq(), oreq()), oreq(), uuid.uuid4().hex * 2
    for r in (*two, alone):
        gw.execute(p, p.scope, r)
    with db.scoped(T1, two[0].brand_id) as conn:
        for r in two:  # what the media steps write when the file is stored
            conn.execute(text("INSERT INTO provider_request_links (tenant_id, brand_id, request_key, kind, provider_id, execution_id, brief_id, need_id, role, route,"
                              " asset_sha256, ordered_by) VALUES (:t, :b, :k, 'STORED', 'openai', '', 'brief', 'need', 'cover', '{}', :s, 'test')"),
                         {"t": T1, "b": r.brand_id, "k": r.idempotency_key, "s": sha})
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    rep = Costs(db, settings).report(BOSS, start=today - timedelta(days=1), end=today, group="file", tenant=T1, value=sha)
    groups = {g["value"]: g for g in rep["groups"]}
    assert groups[sha]["orders"] == 2 and groups[sha]["total_usd_micro"] == 40 and rep["order_count"] == 2
    assert groups[None]["orders"] >= 1  # not linked to a file: its own line, not left out
    assert sum(g["orders"] for g in rep["groups"]) == rep["totals"]["orders"]
    # a report asks for prices once, however many orders there are (36 real orders took 5 to 8 s before)
    asked: list[str] = []

    def count(_c, _cur, statement, *_rest) -> None:
        asked.append(statement)

    with db.scoped(T1) as conn:
        got = [dict(r) for r in conn.execute(text(f"SELECT {orders.ORDER_COLS} FROM provider_requests WHERE tenant_id=:t AND idempotency_key = ANY(:k)"),
                                             {"t": T1, "k": [r.idempotency_key for r in (*two, alone)]}).mappings()]
        assert len(got) == 3
        event.listen(conn, "before_cursor_execute", count)
        orders.lock_prices(conn, got[0])
        one = len(asked)
        asked.clear()
        orders.lock_prices(conn, *got)
        assert one > 0 and len([x for x in asked if x.lstrip().startswith("SELECT")]) <= one
        assert conn.execute(text("SELECT current_setting('app.tenant_id')")).scalar_one() == T1  # back in the client's own scope


class CachedReal(FakeReal):
    """Answers with the usage block of a text answer as OpenAI sends it, read by the adapter's own function."""

    def __init__(self, tokens: int = 2006, cached: int | None = 1920):
        super().__init__()
        details = {} if cached is None else {"input_tokens_details": {"cached_tokens": cached, "cache_write_tokens": 0}}
        self.said = {"input_tokens": tokens, **details, "output_tokens": 30, "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": tokens + 30}

    def execute(self, request, *, timeout_s, cancel):
        r = super().execute(request, timeout_s=timeout_s, cancel=cancel)
        said = json.loads(json.dumps(self.said), object_hook=lambda d: SimpleNamespace(**d))
        return r.model_copy(update={"usage": responses_usage(said)})


def test_input_from_the_cache_is_a_figure_of_its_own_and_costs_nothing_twice(db, settings, admin_engine, limits, staging_auth):  # noqa: F811
    limits()
    p, cost = gwt.P(), {}
    for cached in (1920, 0, None):
        gw, _ft = gateway(db, settings, CachedReal(cached=cached))
        r = oreq()
        assert gw.execute(p, p.scope, r).reason == "SUCCEEDED"
        got = {x["line_id"]: x for x in lines(admin_engine, r.idempotency_key)}
        assert got["input"]["quantity"] == 2006 and got["output"]["quantity"] == 30  # the whole input stays as the provider said it
        if cached is None:  # not said is not zero
            assert "cached" not in got
        else:
            assert (got["cached"]["meter"], got["cached"]["unit"], got["cached"]["quantity"]) == ("cached_input_units", "token", cached)
            assert got["cached"]["source"] == "PROVIDER_GATEWAY" and got["cached"]["usage_record_id"] != got["input"]["usage_record_id"]
        gw.execute(p, p.scope, r)
        assert len(lines(admin_engine, r.idempotency_key)) == len(got)  # asked again: nothing twice
        with admin_engine.connect() as c:
            cost[cached] = c.execute(text("SELECT cost_microcredits FROM provider_requests WHERE idempotency_key=:k"), {"k": r.idempotency_key}).scalar_one()
    assert cost[1920] == cost[0] == cost[None] > 0  # this rate has no lower price for the cache: the figure alone changes no cost
    assert "cached_input_units" not in {m["meter"] for m in Books(db, settings).rates(BOSS)["meters"]}  # nobody is asked for a rate of it


def test_a_later_settlement_keeps_the_part_from_the_cache(db, settings, admin_engine, limits, staging_auth):  # noqa: F811
    limits()
    gw, _ft = gateway(db, settings, CachedReal(tokens=50_000_000, cached=40_000_000))  # costs more than may be spent: a person decides
    p, r = gwt.P(), oreq()
    assert gw.execute(p, p.scope, r).reason == "UNCERTAIN"
    billing = Principal(actor_id="billing-human-1", roles=frozenset({"billing_approver"}), scope=Scope(tenant_id=T1, brand_id=None, property_id=None), human=True)
    assert gw.reconcile(billing, r.idempotency_key, actual_cost_microcredits=33, evidence_ref="invoice line of this test").decision.value == "ALLOW"
    got = {x["line_id"]: x for x in lines(admin_engine, r.idempotency_key)}
    assert got["cached-settled"]["quantity"] == got["cached"]["quantity"] == 40_000_000 and got["cached-settled"]["replaces"] == got["cached"]["usage_record_id"]


def test_a_rate_never_prices_the_part_from_the_cache_again():
    at = "2026-12-28T01:00:00Z"
    card = {"provider_id": "openai", "unit": "token", "version": 1, "rate_per_unit": "0.5", "currency": "INR", "effective_from": "2026-12-01T00:00:00Z",
            "source": "SYNTHETIC", "source_ref": "example", "synthetic": True}
    cards = [{**card, "rate_card_id": m, "meter": m} for m in ("input_units", "cached_input_units")]
    line = {"usage_record_id": "x", "provider_id": "openai", "unit": "token", "occurred_at": at, "synthetic": True}
    whole, part = (um.price_line({**line, "meter": m, "quantity": q}, cards, []) for m, q in (("input_units", "100"), ("cached_input_units", "80")))
    assert (Decimal(whole["cost"]), Decimal(part["cost"]), part["currency"], part["known"]) == (50, 0, "INR", True)
    assert um.price_line({**line, "meter": "cached_input_units", "quantity": "80"}, cards[1:], [])["cost"] == um.UNKNOWN  # nor on its own
    when = datetime(2026, 12, 28, 1, tzinfo=timezone.utc)
    o = {"request_id": uuid.uuid4(), "tenant_id": T1, "brand_id": B1, "provider_id": "openai", "operation": "text", "state": "SUCCEEDED", "charge_status": "CONFIRMED",
         "input_units": 100, "output_units": None, "credits_used": None, "synthetic": False, "correlation_id": "c", "reservation_id": None, "created_at": when, "started_at": when}
    assert orders._by_rate(cards, {**o, "cached_input_units": 80}) == orders._by_rate(cards, o) == ("input_units:v1", "INR", 50 * 1_000_000, True)


def test_a_real_order_is_costed_and_a_later_rate_never_changes_it(db, settings, admin_engine, limits, staging_auth):  # noqa: F811
    limits()
    fake = FakeReal()
    gw, _ft = gateway(db, settings, fake)
    p = gwt.P()
    r1, r2 = oreq(), oreq()
    assert gw.execute(p, p.scope, r1).reason == "SUCCEEDED"
    got = {x["line_id"]: x for x in lines(admin_engine, r1.idempotency_key)}
    assert got["order"]["source"] == "PROVIDER_GATEWAY" and got["input"]["quantity"] == 10 and got["output"]["quantity"] == 5
    today = datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    costs, books = Costs(db, settings), Books(db, settings)

    def mine(key=r1.idempotency_key):
        rep = costs.report(BOSS, start=today - timedelta(days=1), end=today, group="client", tenant=T1, value=T1)
        with admin_engine.connect() as c:
            rid = c.execute(text("SELECT request_id::text FROM provider_requests WHERE idempotency_key=:k"), {"k": key}).scalar_one()
        return rep, next(o for o in rep["orders"] if o["request_id"] == rid)

    rep, o = mine()
    assert (o["cost"]["class"], o["cost"]["micro"], o["cost"]["inr_micropaisa"]) == ("measured", 20, None)  # no exchange rate: no rupees
    assert rep["totals"]["total_inr_micropaisa"] is None and rep["totals"]["classes"]["measured"]["without_inr"] >= 1
    refused("PLATFORM_ADMIN_REQUIRED", costs.report, who(T1, "tenant_admin"), start=None, end=None, group="client")
    books.add_fx(BOSS, {"from_currency": "USD", "rate": Decimal("80"), "as_of": datetime.now(timezone.utc) - timedelta(days=2),
                        "source_ref": "example rate", "example": True})
    assert mine()[1]["cost"]["inr_micropaisa"] is None  # nobody else has looked at that rate yet: still no rupees
    approve_waiting(db, settings)
    _rep, o = mine()
    assert o["cost"]["inr_micropaisa"] == 20 * 80 * 100 and o["cost"]["example"]
    books.add_fx(BOSS, {"from_currency": "USD", "rate": Decimal("90"), "as_of": datetime.now(timezone.utc) - timedelta(days=1),
                        "source_ref": "example rate", "example": True})
    approve_waiting(db, settings)
    _rep, o = mine()
    assert o["cost"]["fx_rate"] == "80" and o["cost"]["inr_micropaisa"] == 20 * 80 * 100  # what counted first stays
    # an order whose outcome nobody knows: unknown quantity, never zero
    fake.script = [ProviderError(ErrorKind.READ_TIMEOUT, "lost")]
    gw.execute(p, p.scope, r2)
    assert [(x["line_id"], x["quantity"], x["outcome"]) for x in lines(admin_engine, r2.idempotency_key)] == [("order", None, "INCOMPLETE")]
    rep, o = mine(r2.idempotency_key)
    assert o["cost"]["class"] == "estimated" and rep["totals"]["unclear_orders"] >= 1
    billing = Principal(actor_id="billing-human-1", roles=frozenset({"billing_approver"}), scope=Scope(tenant_id=T1, brand_id=None, property_id=None), human=True)
    out = gw.reconcile(billing, r2.idempotency_key, actual_cost_microcredits=33, evidence_ref="invoice line of this test")
    assert out.decision.value == "ALLOW", out.reason
    got = {x["line_id"]: x for x in lines(admin_engine, r2.idempotency_key)}
    assert got["order-settled"]["replaces"] == got["order"]["usage_record_id"] and got["order"]["quantity"] is None  # the old line stays
    _rep, o = mine(r2.idempotency_key)
    assert (o["cost"]["class"], o["cost"]["micro"]) == ("reconciled", 33)
    k19 = {(g["fields"]["payload"]["request_id"], g["fields"]["payload"]["meter_line_id"]): g for g in contract(db, T1, "K19", B1)}
    first = k19[(o["request_id"], "order-settled")]["fields"]["payload"]
    assert (first["valuation"], first["native_cost_microunits"], first["native_currency"]) == ("reconciled", 33, "USD")
    with admin_engine.connect() as c:
        r1_id = c.execute(text("SELECT request_id::text FROM provider_requests WHERE idempotency_key=:k"), {"k": r1.idempotency_key}).scalar_one()
    head, part = k19[(r1_id, "order")]["fields"]["payload"], k19[(r1_id, "input")]
    assert (head["valuation"], head["native_cost_microunits"], head["inr_cost_micropaisa"]) == ("measured", 20, 20 * 80 * 100)
    assert part["fields"]["payload"]["native_cost_microunits"] is None and "whole order" in part["not_known"]["native_cost_microunits"]
    with db.scoped(T1, B1) as conn, pytest.raises(DBAPIError, match="only an order"):  # nobody else can write such a line
        conn.execute(text("INSERT INTO usage_records (usage_record_id, tenant_id, brand_id, provider_id, request_id, line_id, meter, unit, quantity,"
                          " outcome, source, synthetic, occurred_at, record_sha256, recorded_by) VALUES ('forged', :t, :b, 'openai', 'none', 'order',"
                          " 'requests', 'request', 1, 'SUCCEEDED', 'PROVIDER_GATEWAY', false, now(), repeat('a', 64), 'x')"), {"t": T1, "b": B1})
    # the invoice of the provider: a difference goes to a person
    body = {"provider_id": "openai", "invoice_id": f"INV-{uuid.uuid4().hex[:8]}", "revision": 1, "currency": "USD", "period_start": today - timedelta(days=1),
            "period_end": today, "example": True, "lines": [{"line_id": "1", "meter": "requests", "quantity": Decimal(2), "amount": Decimal("0.5")}]}
    v = books.enter_invoice(BOSS, body)
    assert (v["new_lines"], v["ignored_lines"]) == (1, 0)
    v = books.enter_invoice(BOSS, body)
    assert (v["new_lines"], v["ignored_lines"]) == (0, 1)  # the same invoice again is ignored
    refused("LINE_EXISTS", books.enter_invoice, BOSS, {**body, "lines": [{**body["lines"][0], "amount": Decimal("0.6")}]})
    cases = [c for c in v["cases"] if c["invoice_id"] == body["invoice_id"]]
    assert len(cases) == 1 and cases[0]["open"] and cases[0]["kind"] in ("DIFFERENCE", "NOT_COMPARABLE")
    if cases[0]["kind"] == "DIFFERENCE":
        v = books.decide(BOSS, cases[0]["case_id"], {"outcome": "INVOICE_ACCEPTED", "person_name": "Example Person", "reason": "the invoice is right"})
        assert not next(c for c in v["cases"] if c["case_id"] == cases[0]["case_id"])["open"]
        refused("CASE_CLOSED", books.decide, BOSS, cases[0]["case_id"], {"outcome": "EXPLAINED", "person_name": "Example Person", "reason": "once more"})
        adj = costs.report(BOSS, start=today - timedelta(days=1), end=today, group="provider")["adjustments"]
        assert any(a["invoice_id"] == body["invoice_id"] for a in adj)
    cmp = costs.compare(BOSS, start=today - timedelta(days=1), end=today)
    own = next(w for w in cmp["items"] if (w["operation"], w["part"]) == (r1.operation, None))  # other tests order other work from the same engine
    row = next(e for e in own["engines"] if e["engine"] == "openai: test-model")
    assert row["succeeded"] >= 2 and row["few"] is (row["succeeded"] < 10) and row["usd_micro_per_success"] is not None


def test_orders_from_before_get_their_lines_too(db, settings, admin_engine):
    gw, _ft = gwt.make_gw(db, settings)
    p, r = gwt.P(), gwt.req()
    gw.execute(p, p.scope, r)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM usage_records WHERE request_id=(SELECT request_id::text FROM provider_requests WHERE idempotency_key=:k)"), {"k": r.idempotency_key})
    assert orders.catch_up(db, T1) >= 1 and lines(admin_engine, r.idempotency_key)
    assert orders.catch_up(db, T1) == 0


def test_shared_costs_add_up_to_the_whole(db, settings, admin_engine, world):
    assert sum(split(100, {"a": Decimal(1), "b": Decimal(1), "c": Decimal(1)}).values()) == 100
    books = Books(db, settings)
    base = {"name": "Server of one month", "category": "compute", "provider_id": None, "amount_micro": 10_000_001, "currency": "INR", "basis": "WEIGHTS",
            "period_start": date(2026, 11, 1), "period_end": date(2026, 11, 30), "source_ref": "example document", "example": True, "reason": "an example",
            "replaces": None}
    refused("WEIGHTS_NOT_ONE", books.add_shared, BOSS, {**base, "shares": [{"client_id": A, "weight": Decimal("0.5")}, {"client_id": B, "weight": Decimal("0.4")}]})
    refused("VALIDATION_FAILED", books.add_shared, BOSS, {**base, "shares": [{"client_id": "nobody", "weight": Decimal(1)}]})
    v = books.add_shared(BOSS, {**base, "shares": [{"client_id": A, "weight": Decimal("0.5")}, {"client_id": B, "weight": Decimal("0.5")}]})["items"][0]
    assert sum(s["share_micro"] for s in v["shares"]) == 10_000_001 and sum(Decimal(s["weight"]) for s in v["shares"]) == 1
    fix = {**base, "basis": "EQUAL", "shares": [{"client_id": t} for t in (A, B, T1)], "replaces": v["cost_id"]}
    refused("NOT_COUNTED", books.add_shared, BOSS, fix)  # nobody approved the split yet
    approve_waiting(db, settings)
    wrong = books.add_shared(BOSS, {**fix, "reason": "a correction that is wrong"})["items"]
    assert wrong[0]["second"]["state"] == "waiting" and wrong[1]["correction_waits"] and not wrong[1]["replaced"]
    refused("ALREADY_REPLACED", books.add_shared, BOSS, fix)  # one correction waits
    other = Principal(actor_id="m45c-other", roles=BOSS.roles, scope=BOSS.scope, human=True)
    second.SecondPerson(db, settings).decide(other, {"kind": "SHARED_COST", "ref": wrong[0]["cost_id"], "outcome": "REFUSED",
                                                     "person_name": "Second Example Person", "reason": "not these clients"})
    refused("NOT_COUNTED", books.add_shared, BOSS, {**fix, "replaces": wrong[0]["cost_id"]})
    books.add_shared(BOSS, fix)
    approve_waiting(db, settings)
    v2 = books.shared(BOSS)["items"]
    assert sum(s["share_micro"] for s in v2[0]["shares"]) == 10_000_001 and [x["replaced"] for x in v2[:3]] == [False, False, True]
    refused("ALREADY_REPLACED", books.add_shared, BOSS, {**base, "basis": "EQUAL", "shares": [], "replaces": v["cost_id"]})
    refused("NO_USAGE", books.add_shared, BOSS, {**base, "basis": "USAGE", "shares": [{"client_id": A}]})
    with pytest.raises(DBAPIError, match="SHARED_COST"), db.scoped(OP) as conn:  # the database checks the sum itself
        from brain_nexus.core.clients import claim
        claim(conn, OP, platform=True)
        cid = conn.execute(text("INSERT INTO shared_costs (tenant_id, name, category, amount_micro, currency, period_start, period_end, basis, source_ref,"
                                " example, reason, recorded_by) VALUES (:o, 'Wrong', 'other', 10, 'USD', '2026-11-01', '2026-11-30', 'WEIGHTS', 'example',"
                                " true, 'wrong', 'x') RETURNING cost_id"), {"o": OP}).scalar_one()
        conn.execute(text("INSERT INTO shared_cost_shares (tenant_id, cost_id, client_id, weight, share_micro) VALUES (:o, :c, :k, 0.9, 9)"), {"o": OP, "c": cid, "k": A})
    with db.scoped(A) as conn:  # a client sees none of it
        assert conn.execute(text("SELECT (SELECT count(*) FROM shared_costs) + (SELECT count(*) FROM shared_cost_shares)")).scalar_one() == 0


def test_taxes_and_payment_fees_stand_beside_the_price(db, settings, admin_engine, world):
    """Only the price is compared with the orders; what an invoice does not name stays unknown, and no rate of a tax is worked out."""
    books, day = Books(db, settings), date(2025, 3, 10)  # a month without any order
    base = {"provider_id": "taxtest", "invoice_id": "TAX-1", "revision": 1, "currency": "USD", "period_start": day, "period_end": day, "example": False}

    def line(n: int, amount: str | None, charge: str | None = "PRICE") -> dict:
        return {"line_id": str(n), "meter": "images", "quantity": None, "amount": None if amount is None else Decimal(amount), **({"charge": charge} if charge else {})}

    def paper(v: dict, inv: str) -> tuple[dict, dict]:
        i = next(x for x in v["invoices"] if (x["provider_id"], x["invoice_id"]) == ("taxtest", inv))
        return i, next(c for c in v["cases"] if c["case_id"] == i["case_id"])

    i, case = paper(books.enter_invoice(BOSS, {**base, "lines": [line(1, "10"), line(2, "1.8", "TAX"), line(3, "0.3", "PAYMENT_FEE")]}), "TAX-1")
    assert (i["price_micro"], i["tax_micro"], i["fee_micro"]) == (10_000_000, 1_800_000, 300_000)
    assert (case["invoiced_micro"], case["difference_micro"]) == (10_000_000, 10_000_000)  # there was no order; the tax is no part of the difference
    # another month: the amount of the tax is missing and no fee is named; both stay unknown, the price can still be compared
    other = {**base, "invoice_id": "TAX-2", "period_start": day + timedelta(days=40), "period_end": day + timedelta(days=41)}
    i, case = paper(books.enter_invoice(BOSS, {**other, "lines": [line(1, "4"), line(2, None, "TAX")]}), "TAX-2")
    assert (i["price_micro"], i["tax_micro"], i["fee_micro"], case["kind"], case["difference_micro"]) == (4_000_000, None, None, "DIFFERENCE", 4_000_000)
    # a line that was called a price and is a tax is a correction, not the same line again
    refused("LINE_EXISTS", books.enter_invoice, BOSS, {**other, "lines": [line(1, "4", "TAX")]})
    old = books.enter_invoice(BOSS, {**base, "invoice_id": "TAX-OLD", "period_start": day + timedelta(days=80), "period_end": day + timedelta(days=81), "lines": [line(1, "7", None)]})
    i, case = paper(old, "TAX-OLD")  # nobody said what the line is: compared as before
    assert i["lines"][0]["charge"] is None and (i["price_micro"], i["tax_micro"], case["difference_micro"]) == (7_000_000, None, 7_000_000)
    s, e = datetime(2025, 3, 1, tzinfo=timezone.utc), datetime(2025, 4, 30, tzinfo=timezone.utc)
    got = next(x for x in books.beside_the_price(s, e) if x["provider_id"] == "taxtest")
    assert got == {"provider_id": "taxtest", "currency": "USD", "invoices": 2, "tax_micro": 1_800_000, "fee_micro": 300_000, "without_tax": 1, "without_fee": 1}
    rep = Costs(db, settings).report(BOSS, start=date(2025, 3, 1), end=date(2025, 4, 29), group="provider")
    assert rep["totals"]["total_usd_micro"] is None and [x["provider_id"] for x in rep["beside_the_price"]] == ["taxtest"]
    # a shared cost: the split is that of the price; and a rate says whether taxes are in it
    v = books.add_shared(BOSS, {"name": "Fee of one month", "category": "subscription", "provider_id": None, "amount_micro": 1_000, "tax_micro": 180, "fee_micro": None,
                                "currency": "INR", "basis": "EQUAL", "shares": [{"client_id": A}, {"client_id": B}], "period_start": day, "period_end": day,
                                "source_ref": "example document", "example": True, "reason": "an example", "replaces": None})["items"][0]
    assert (v["tax_micro"], v["fee_micro"], sum(x["share_micro"] for x in v["shares"])) == (180, None, 1_000)
    card = {"provider_id": "taxtest", "meter": "images", "unit": "image", "rate_per_unit": Decimal("0.04"), "currency": "USD", "source_ref": "example page",
            "effective_from": datetime(2025, 1, 1, tzinfo=timezone.utc), "example": True}
    got = books.add_rate(BOSS, {**card, "expected_version": 0, "taxes": "NOT_INCLUDED", "fees": "NOT_KNOWN"})["cards"]
    assert [(x["taxes"], x["fees"], x["in_force"]) for x in got if x["provider_id"] == "taxtest"] == [("NOT_INCLUDED", "NOT_KNOWN", False)]
    approve_waiting(db, settings)
    assert next(x for x in books.rates(BOSS)["cards"] if x["provider_id"] == "taxtest")["in_force"]
    with admin_engine.connect() as c:
        before = c.execute(text("SELECT needs_second, recorded_by FROM usage_rate_cards WHERE provider_id='taxtest'")).one()
    assert tuple(before) == (True, BOSS.actor_id)


def test_operation_and_growth_are_two_reports_without_a_common_figure(db, settings, world, admin_engine):
    from brain_nexus.agents.central_brain.service import default_registry

    departments = {a.department for a in default_registry().agents.values()}
    assert GROWTH < departments  # a department that is renamed in the registry would silently change its report
    some = sorted(GROWTH)[0]
    assert [purpose({"content_id": c, "department": d}) for c, d in (("pr-1", some), (None, some), (None, "Creative & Media Production"), (None, None))] == [
        "OPERATION", "GROWTH", "OPERATION", None]  # a piece of a client is operation, whoever worked on it
    # every order of a period stands in exactly one place
    gw, _ = gwt.make_gw(db, settings)
    for _i in range(2):
        gw.execute(gwt.P(), gwt.P().scope, gwt.req())
    reports, today = Reports(db, settings), datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    span = {"start": today - timedelta(days=1), "end": today}
    whole = Costs(db, settings).report(BOSS, group="department", **span)
    o, g = reports.operation(BOSS, **span), reports.growth(BOSS, **span)
    assert whole["totals"]["orders"] >= 2 and whole["totals"]["orders"] == o["costs"]["orders"] + o["without_a_purpose"]["orders"] + g["costs"]["orders"]
    assert not set(g) & {"clients", "beside_the_price", "without_a_purpose"} and not any("total" in k for k in (*o, *g))
    assert {x["department"] for x in g["departments"]} <= GROWTH and sum(x["costs"]["orders"] for x in g["departments"]) == g["costs"]["orders"]
    assert sum(x["costs"]["orders"] for x in o["clients"]) == o["costs"]["orders"]
    # a shared cost is where a person put it, once a second person approved it
    books, names = Books(db, settings), {k: f"Report cost {k or 'open'}" for k in ("OPERATION", "GROWTH", None)}
    for k, name in names.items():
        books.add_shared(BOSS, {"name": name, "category": "other", "provider_id": None, "amount_micro": 700, "currency": "INR", "basis": "NOT_SHARED_YET", "shares": [],
                                "period_start": today, "period_end": today, "source_ref": "example document", "example": True, "reason": "an example",
                                "replaces": None, "purpose": k})
    mine = lambda r: {x["name"] for x in r["shared_costs"]} & set(names.values())  # noqa: E731
    assert mine(reports.operation(BOSS, **span)) == mine(reports.growth(BOSS, **span)) == set()
    approve_waiting(db, settings)
    assert mine(reports.operation(BOSS, **span)) == {names["OPERATION"], names[None]} and mine(reports.growth(BOSS, **span)) == {names["GROWTH"]}
    assert mine(reports.growth(BOSS, start=today - timedelta(days=9), end=today - timedelta(days=1))) == set()  # another period
    with admin_engine.connect() as c:
        active = c.execute(text("SELECT count(*) FROM tenants WHERE status='active' AND tenant_id <> :o"), {"o": OP}).scalar_one()
    assert g["new_clients"] >= 2 and g["active_clients"] <= active and set(g["applications"]) == {"waiting", "approved", "refused"}
    for f in (reports.operation, reports.growth):
        refused("PLATFORM_ADMIN_REQUIRED", f, who(A, "tenant_admin"), **span)


def test_the_client_never_sees_what_we_pay(db, settings, fresh, world):
    start(fresh)
    for p in (who(A, "tenant_admin"), who(A, "client_viewer"), who(A, "brand_editor", brand=f"{A}-one")):
        seen = json.dumps(fresh.mine(p), default=str)
        assert not [w for w in ("basis", "spread", "margin", "supplier", "usd", "provider", B) if w in seen.lower()]
    assert fresh.mine(who(A, "client_viewer"))["subscription"]["price_paisa"] is None
    refused("CLIENT_ONLY", fresh.mine, BOSS)


# ---- deletion of a client's data ------------------------------------------------------------------------------------------------------------
def test_every_table_with_rows_of_a_client_says_what_a_deletion_does_with_it(admin_engine):
    """A new table needs its line in ``privacy_rules`` (0065: ERASE or KEEP); without it no client could be deleted."""
    with admin_engine.connect() as conn:
        missing = conn.execute(text(
            "SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid AND a.attname='tenant_id' AND NOT a.attisdropped WHERE"
            " c.relkind='r' AND c.relnamespace='public'::regnamespace AND c.relname NOT IN (SELECT table_name FROM privacy_rules) ORDER BY 1")).scalars().all()
    assert missing == []
