"""Mission 45: the money rules that must never give way (throwaway database, no provider, all figures synthetic).

* An order that never went out can be cancelled, once, and gives its amount back. One that went out, or that nobody can tell,
  stays reserved. A start and a cancellation at the same moment: exactly one of them wins.
* What was given back before the start refuses the start: no provider is asked.
* A charge is never dated before the start of its order; the start and the price of an order never change.
* Several invoices of one period, also negative ones, are compared together; what a person accepted is not counted twice."""

from __future__ import annotations

import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.connectors.provider_types import ErrorKind, ProviderError
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError
from brain_nexus.core.commercial import wallet
from brain_nexus.core.commercial.books import Books
from brain_nexus.core.commercial.costs import Costs
from brain_nexus.core.contracts import Scope
from brain_nexus.tests import test_gateway_db as gwt
from brain_nexus.tests.conftest import T1, T2, principal
from brain_nexus.tests.m44_support import approve_waiting
from brain_nexus.tests.test_staging_usage_db import FakeReal, gateway, limits, oreq, staging_auth  # noqa: F401

C, BRAND = "m45b", "m45b-one"
BOSS = Principal(actor_id="m45b-boss", roles=frozenset({"platform_admin"}), human=True,
                 scope=Scope(tenant_id="platform-operator", brand_id=None, property_id=None))


class Crash(Exception):
    """The process ends between the reservation and the start."""


def before_start(monkeypatch, gw, act) -> None:
    """``act(request_id)`` runs after an order was reserved and before it goes out."""
    go_on = gw._attempts

    def attempts(p, scope, request, adapter, rate, cancel, req_id, rid, estimate, **kw):
        act(req_id)
        return go_on(p, scope, request, adapter, rate, cancel, req_id, rid, estimate, **kw)
    monkeypatch.setattr(gw, "_attempts", attempts)


def left_behind(db, settings, monkeypatch, admin_engine):
    """An order that was reserved and never went out."""
    gw, _ = gwt.make_gw(db, settings)
    r = gwt.req()
    with monkeypatch.context() as mp:
        def crash(_req_id):
            raise Crash
        before_start(mp, gw, crash)
        with pytest.raises(Crash):
            gw.execute(principal(), principal().scope, r)
    row = order(admin_engine, r.idempotency_key)
    assert (row["state"], row["started_at"]) == ("PENDING", None)
    return gw, r, row


def order(admin_engine, key: str) -> dict:
    with admin_engine.connect() as c:
        return dict(c.execute(text("SELECT * FROM provider_requests WHERE idempotency_key=:k"), {"k": key}).mappings().one())


def account(admin_engine) -> tuple[int, int]:
    """What the stand-in provider's account of T1 has reserved and used."""
    with admin_engine.connect() as c:
        return tuple(c.execute(text("SELECT reserved_microcredits, consumed_microcredits FROM spend_accounts WHERE tenant_id=:t AND provider_id='mock'"
                                    " AND synthetic"), {"t": T1}).one())


def code(fn, *a) -> str:
    with pytest.raises(ClientError) as e:
        fn(*a)
    return e.value.code


# ---- cancel an order that was never sent ----------------------------------------------------------------------------------------
def test_an_order_that_never_went_out_is_cancelled_once_and_gives_its_amount_back(db, settings, admin_engine, monkeypatch):
    gw, r, row = left_behind(db, settings, monkeypatch, admin_engine)
    costs, rid = Costs(db, settings), str(row["request_id"])
    held, used = account(admin_engine)
    assert code(costs.cancel_order, principal(), gw, T1, rid, "not needed") == "PLATFORM_ADMIN_REQUIRED"
    assert code(costs.cancel_order, BOSS, gw, T2, rid, "not needed") == "NOT_FOUND"  # under another client it does not exist
    assert code(costs.cancel_order, BOSS, gw, T1, "none", "not needed") == "NOT_FOUND"
    assert account(admin_engine) == (held, used)
    assert costs.cancel_order(BOSS, gw, T1, rid, "the server stopped") == {"state": "CANCELLED"}
    assert gwt.res_state(admin_engine, row["reservation_id"]) == "RELEASED"
    assert [k for k, _ in gwt.ledger(admin_engine, row["reservation_id"])] == ["reserve", "release"]
    after = account(admin_engine)
    assert after[0] < held and after[1] == used
    assert code(costs.cancel_order, BOSS, gw, T1, rid, "once more") == "ALREADY_CLOSED"  # a second time gives nothing back
    assert account(admin_engine) == after
    assert "provider.cancelled" in gwt.audit_text(admin_engine, r.idempotency_key)
    out = gw.execute(principal(), principal().scope, r)  # the same order asked again: it has ended, nothing goes out
    assert out.duplicate and out.reason == "DUPLICATE_FAILED" and account(admin_engine) == after
    assert gw.execute(principal(), principal().scope, gwt.req()).reason == "SUCCEEDED"  # a new one reserves again
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT quantity, outcome FROM usage_records WHERE request_id=:r"), {"r": rid}).all() == [(0, "FAILED")]


def test_an_order_that_may_have_gone_out_stays_reserved(db, settings, admin_engine):
    costs = Costs(db, settings)
    for step, state in ((ProviderError(ErrorKind.READ_TIMEOUT, "lost"), "UNCERTAIN"), (None, "SUCCEEDED")):
        gw, _ = gwt.make_gw(db, settings, [step] if step else None)
        r = gwt.req()
        gw.execute(principal(), principal().scope, r)
        row = order(admin_engine, r.idempotency_key)
        before = account(admin_engine)
        assert row["state"] == state and row["started_at"] is not None
        assert code(costs.cancel_order, BOSS, gw, T1, str(row["request_id"]), "try it") == ("ORDER_STARTED" if step else "ALREADY_CLOSED")
        assert account(admin_engine) == before
        assert gwt.res_state(admin_engine, row["reservation_id"]) == ("UNCERTAIN" if step else "SETTLED")  # UNCERTAIN counts as held


def test_an_order_on_its_way_is_not_cancelled(db, settings, admin_engine, limits, staging_auth):  # noqa: F811
    limits()
    gate = threading.Event()
    fake = FakeReal(gate=gate)
    gw, _ = gateway(db, settings, fake)
    r, out = oreq(), []
    t = threading.Thread(target=lambda: out.append(gw.execute(principal(), principal().scope, r)))
    t.start()
    try:
        for _ in range(200):
            if fake.calls:
                break
            threading.Event().wait(0.05)
        row = order(admin_engine, r.idempotency_key)
        assert row["state"] == "SENT"
        assert code(Costs(db, settings).cancel_order, BOSS, gw, T1, str(row["request_id"]), "too late") == "ORDER_STARTED"
        assert gwt.res_state(admin_engine, row["reservation_id"]) == "RESERVED"
    finally:
        gate.set()
        t.join(30)
    assert out[0].reason == "SUCCEEDED" and gwt.res_state(admin_engine, row["reservation_id"]) == "SETTLED"


def test_start_and_cancellation_at_the_same_moment_have_one_winner(db, settings, admin_engine, limits, staging_auth, monkeypatch):  # noqa: F811
    limits()
    seen = set()
    for i in range(16):
        fake = FakeReal()
        gw, _ = gateway(db, settings, fake)
        r, both, answer, worker = oreq(run_id=f"race-{uuid.uuid4()}"), threading.Barrier(2), [], []

        def cancel(req_id, gw=gw, both=both, answer=answer):
            both.wait(20)
            answer.append(gw.cancel_unsent(BOSS, T1, req_id, "at the same moment"))

        def at_once(req_id, both=both, worker=worker, late=i % 4 == 0):
            t = threading.Thread(target=cancel, args=(req_id,))
            t.start()
            worker.append(t)
            both.wait(20)
            if late:  # some rounds let the cancellation go first, so that both ends are seen
                t.join(20)
        with monkeypatch.context() as mp:
            before_start(mp, gw, at_once)
            out = gw.execute(principal(), principal().scope, r)
        worker[0].join(20)
        row = order(admin_engine, r.idempotency_key)
        kinds = [k for k, _ in gwt.ledger(admin_engine, row["reservation_id"])]
        if answer == ["CANCELLED"]:
            assert (out.reason, fake.calls, row["state"], row["started_at"]) == ("RESERVATION_REVOKED", 0, "FAILED_NOT_CHARGED", None)
            assert kinds == ["reserve", "release"]
        else:
            assert answer[0] in ("STARTED", "ENDED") and (out.reason, fake.calls, row["state"]) == ("SUCCEEDED", 1, "SUCCEEDED")
            assert kinds == ["reserve", "settle"]
        seen.add(answer[0] == "CANCELLED")
    assert True in seen


# ---- a revoked reservation refuses the start ------------------------------------------------------------------------------------
def test_a_reservation_that_was_given_back_refuses_the_start(db, settings, admin_engine, limits, staging_auth, monkeypatch):  # noqa: F811
    limits()
    fake = FakeReal()
    gw, _ = gateway(db, settings, fake)
    r = oreq()

    def revoke(req_id):
        with db.scoped(T1, r.brand_id) as conn:
            assert gw._release(conn, conn.execute(text("SELECT reservation_id FROM provider_requests WHERE request_id=:r"), {"r": req_id}).scalar_one())
    before_start(monkeypatch, gw, revoke)
    out = gw.execute(principal(), principal().scope, r)
    row = order(admin_engine, r.idempotency_key)
    assert (out.reason, out.decision.value, fake.calls) == ("RESERVATION_REVOKED", "DENY", 0)
    assert (row["state"], row["started_at"], row["attempts"]) == ("FAILED_NOT_CHARGED", None, 0)
    assert [k for k, _ in gwt.ledger(admin_engine, row["reservation_id"])] == ["reserve", "release"]  # given back once, not twice


@pytest.fixture
def piece(db, admin_engine):
    """A client with credits and a run whose piece holds some of them."""
    run, key = uuid.uuid4(), f"piece-{uuid.uuid4()}"
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants VALUES (:t, 'Blockers (synthetic)') ON CONFLICT DO NOTHING"), {"t": C})
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'One') ON CONFLICT DO NOTHING"), {"b": BRAND, "t": C})
        c.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256,"
                       " temporal_workflow_id, spec_workflow_id, status, objective) VALUES (:e, :t, :b, 'seed', 'seed', :k, repeat('0', 64), :w, 'W09',"
                       " 'RUNNING', '{}')"), {"e": run, "t": C, "b": BRAND, "k": key, "w": f"wf-{run}"})
    with db.scoped(C) as conn:
        wallet.give(conn, C, 1000, f"gift-{key}", "m45b-boss", "manual", "for the test")
        assert wallet.hold(conn, C, BRAND, key, 400, "seed", work_kind="production_run", pipeline="static", price_version=1)["decision"] == "RESERVED"
    return str(run), key


def test_credits_of_a_piece_that_were_given_back_refuse_every_further_order(db, settings, admin_engine, piece):
    run, key = piece
    gw, _ = gwt.make_gw(db, settings)
    p = principal(tenant=C, brand=BRAND, prop=None)
    ask = lambda: gwt.req(tenant=C, brand=BRAND, run_id=run)  # noqa: E731
    assert gw.execute(p, p.scope, ask()).reason == "SUCCEEDED"
    with db.scoped(C) as conn:
        wallet.release(conn, C, key, "m45b-boss")
    r = ask()
    assert gw.execute(p, p.scope, r).reason == "RESERVATION_REVOKED"
    row = order(admin_engine, r.idempotency_key)
    assert (row["state"], row["started_at"]) == ("FAILED_NOT_CHARGED", None) and gwt.res_state(admin_engine, row["reservation_id"]) == "RELEASED"
    r = gwt.req(tenant=C, brand=BRAND, run_id=str(uuid.uuid4()))  # a run that never held credits is not touched by this
    assert gw.execute(p, p.scope, r).reason == "SUCCEEDED"


# ---- a charge has a start, and what counted stays -------------------------------------------------------------------------------
def test_a_charge_is_never_dated_before_its_start(db, settings, admin_engine):
    gw, _ = gwt.make_gw(db, settings)
    r = gwt.req()
    gw.execute(principal(), principal().scope, r)
    row = order(admin_engine, r.idempotency_key)
    assert row["created_at"] <= row["started_at"] <= row["updated_at"]
    add = text("INSERT INTO usage_records (usage_record_id, tenant_id, brand_id, provider_id, request_id, line_id, meter, unit, quantity, outcome, task_id,"
               " source, synthetic, occurred_at, record_sha256, recorded_by) VALUES (:id, :t, :b, 'mock', :r, :l, 'requests', 'request', 1, 'SUCCEEDED', 'task',"
               " 'MOCK_GATEWAY', true, :at, repeat('a', 64), 'system:provider-gateway')")
    x = {"t": T1, "b": r.brand_id, "r": str(row["request_id"])}
    with db.scoped(T1, r.brand_id) as conn:
        dated = conn.execute(text("SELECT DISTINCT occurred_at FROM usage_records WHERE request_id=:r"), x).scalars().all()
        assert len(dated) == 1 and abs(dated[0] - row["started_at"]) < timedelta(milliseconds=2)
    with pytest.raises(DBAPIError, match="before its order started"), db.scoped(T1, r.brand_id) as conn:
        conn.execute(add, {**x, "id": f"ur-{uuid.uuid4().hex[:24]}", "l": "early", "at": row["started_at"] - timedelta(seconds=1)})
    with db.scoped(T1, r.brand_id) as conn:
        conn.execute(add, {**x, "id": f"ur-{uuid.uuid4().hex[:24]}", "l": "later", "at": row["started_at"] + timedelta(seconds=1)})
    for change in ("started_at = NULL", "started_at = started_at - interval '1 hour'"):  # the start is written once
        with pytest.raises(DBAPIError, match="never changes|is immutable"), db.scoped(T1, r.brand_id) as conn:
            conn.execute(text(f"UPDATE provider_requests SET {change} WHERE request_id=:r"), {"r": row["request_id"]})


def test_an_order_from_before_without_a_start_keeps_the_time_it_was_made(db, settings, admin_engine):
    from brain_nexus.core.commercial import orders

    gw, _ = gwt.make_gw(db, settings)
    r = gwt.req()
    gw.execute(principal(), principal().scope, r)
    row = order(admin_engine, r.idempotency_key)
    orders.catch_up(db, T1)  # orders of other test files of this client get their lines first
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE provider_requests SET started_at=NULL WHERE request_id=:r"), {"r": row["request_id"]})
        c.execute(text("DELETE FROM usage_records WHERE request_id=:r"), {"r": str(row["request_id"])})
    assert orders.catch_up(db, T1) == 1
    with admin_engine.connect() as c:
        at = c.execute(text("SELECT max(occurred_at) FROM usage_records WHERE request_id=:r"), {"r": str(row["request_id"])}).scalar_one()
    assert abs(at - row["created_at"]) < timedelta(milliseconds=2)


def test_the_price_of_an_order_is_kept_and_resends_are_one_charge(db, settings, admin_engine, limits, staging_auth):  # noqa: F811
    limits()
    Books(db, settings).add_fx(BOSS, {"from_currency": "USD", "rate": Decimal("70"), "as_of": datetime.now(timezone.utc) - timedelta(days=30),
                                      "source_ref": "example rate", "example": True})
    approve_waiting(db, settings)
    fake = FakeReal([ProviderError(ErrorKind.RATE_LIMITED, "slow down")])
    gw, _ = gateway(db, settings, fake)
    r = oreq()
    assert gw.execute(principal(), principal().scope, r).reason == "SUCCEEDED"
    row = order(admin_engine, r.idempotency_key)
    assert (fake.calls, row["attempts"]) == (2, 2)
    assert [k for k, _ in gwt.ledger(admin_engine, row["reservation_id"])] == ["reserve", "settle"]  # two sends, one charge
    assert gw.execute(principal(), principal().scope, r).duplicate and fake.calls == 2  # and none for the same order again
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM usage_records WHERE request_id=:r AND line_id='order'"), {"r": str(row["request_id"])}).scalar_one() == 1
        assert c.execute(text("SELECT count(*) FROM usage_price_locks WHERE request_id=:r AND kind='FX'"), {"r": row["request_id"]}).scalar_one() == 1
    for change in ("UPDATE usage_price_locks SET rate=1 WHERE request_id=:r", "DELETE FROM usage_price_locks WHERE request_id=:r"):
        with pytest.raises(DBAPIError), admin_engine.begin() as c:  # not even the owner of the database changes it by accident
            c.execute(text(change), {"r": row["request_id"]})


# ---- several and negative invoices of one period ----------------------------------------------------------------------------------
def test_partial_and_negative_invoices_of_one_period_are_one_comparison(db, settings, admin_engine, limits, staging_auth):  # noqa: F811
    limits()
    gw, _ = gateway(db, settings, FakeReal())
    keys = []
    for _ in range(2):
        r = oreq()
        assert gw.execute(principal(), principal().scope, r).reason == "SUCCEEDED"
        keys.append(r.idempotency_key)
    day = date(2025, 3, 5)  # a period of its own, so that no other test has orders in it
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE provider_requests SET created_at='2025-03-05T06:00Z', started_at='2025-03-05T06:00:01Z' WHERE idempotency_key = ANY(:k)"),
                  {"k": keys})
        cost = c.execute(text("SELECT sum(cost_microcredits) FROM provider_requests WHERE idempotency_key = ANY(:k)"), {"k": keys}).scalar_one()
    assert cost == 40
    books, tag = Books(db, settings), uuid.uuid4().hex[:8]

    def bill(name: str, micro: int, revision: int = 1) -> dict:
        v = books.enter_invoice(BOSS, {"provider_id": "openai", "invoice_id": f"{name}-{tag}", "revision": revision, "currency": "USD", "period_start": day,
                                       "period_end": day, "example": True,
                                       "lines": [{"line_id": "1", "meter": "requests", "quantity": None, "amount": Decimal(micro) / 1_000_000}]})
        mine = [c for c in v["cases"] if c["invoice_id"].endswith(tag)]
        assert sum(c["open"] for c in mine) <= 1  # however many invoices: never two open cases for one period
        return {**v, "case": next(c for c in mine if c["latest"]), "mine": mine}

    v = bill("A", 25)
    assert (v["case"]["kind"], v["case"]["difference_micro"], v["case"]["open"]) == ("DIFFERENCE", -15, True)
    v = bill("B", 25)  # the second part of the same period: both together
    assert (v["case"]["invoiced_micro"], v["case"]["difference_micro"]) == (50, 10)
    first = v["case"]["case_id"]
    v = bill("C", -10)  # the provider gives something back
    assert (v["case"]["kind"], v["case"]["invoiced_micro"], v["case"]["difference_micro"], v["case"]["open"]) == ("MATCH", 40, 0, False)
    again = bill("C", -10)
    assert (again["new_lines"], again["ignored_lines"], len(again["mine"])) == (0, 1, len(v["mine"]))  # the same invoice again changes nothing
    say = {"outcome": "INVOICE_ACCEPTED", "person_name": "Example Person", "reason": "the invoice is right"}
    assert code(books.decide, BOSS, first, say) == "CASE_CLOSED"  # an old comparison cannot be decided any more
    v = bill("D", 7)
    assert v["case"]["difference_micro"] == 7
    books.decide(BOSS, v["case"]["case_id"], say)
    v = bill("E", -3)  # the 7 are in the books already: only what is new is left to decide
    assert (v["case"]["booked_micro"], v["case"]["difference_micro"]) == (7, -3)
    books.decide(BOSS, v["case"]["case_id"], say)
    v = books.check_invoice(BOSS, "openai", f"E-{tag}")
    newest = next(c for c in v["cases"] if c["invoice_id"].endswith(tag) and c["latest"])
    assert (newest["booked_micro"], newest["difference_micro"], newest["open"]) == (4, 0, False)
    rep = Costs(db, settings).report(BOSS, start=day, end=day, group="provider")
    assert sum(a["adjustment_micro"] for a in rep["adjustments"] if a["invoice_id"].endswith(tag)) == 4
