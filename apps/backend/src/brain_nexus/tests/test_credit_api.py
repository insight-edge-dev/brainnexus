"""W30 NEXUS credit ledger over the sandbox API and the database (DB-backed; brand-cr30 and brand-cr30b, inserted here).
SYNTHETIC TEST CREDITS ONLY.

A founder grants synthetic test credits, reserves, settles and proposes a price change -> four executable steps ->
one PENDING pricing-review approval (the requester cannot approve it). The database enforces the ledger: a duplicate
reserve or settlement is a no-op (no second debit), an over-reservation is held, a declined charge is not counted,
two concurrent connections cannot overspend (row lock + conditional debit + CHECK), another tenant cannot reserve on
the wallet (forced RLS), ledger entries and price-book rows are append-only, a back-dated or negative price is
refused, entries reconcile with the balance row, and a client principal never sees supplier cost.
"""

from __future__ import annotations

import secrets
import threading
import time
import uuid
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain import credit_ledger as cl
from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests.conftest import T1, T2, TOKEN_TABLE
from brain_nexus.tests.wire_rules import wire_errors

B, BC = "brand-cr30", "brand-cr30b"  # API brand; concurrency/helper brand
FOUNDER, ED, APPR, BOTH, CLIENT, OTHER = (secrets.token_urlsafe(32) for _ in range(6))
TABLE = {
    **TOKEN_TABLE,
    FOUNDER: {"actor_id": "actor-cr-founder", "roles": ["founder"], "tenant_id": T1, "brand_id": B},
    ED: {"actor_id": "actor-cr-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    APPR: {"actor_id": "actor-cr-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    BOTH: {"actor_id": "actor-cr-both", "roles": ["brand_editor", "sandbox_approver"], "tenant_id": T1, "brand_id": B},
    CLIENT: {"actor_id": "actor-cr-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B},
    OTHER: {"actor_id": "actor-cr-other", "roles": ["founder"], "tenant_id": T2, "brand_id": None},
}
H_F, H_ED, H_APP, H_BOTH, H_CL, H_OT = ({"Authorization": f"Bearer {t}"} for t in (FOUNDER, ED, APPR, BOTH, CLIENT,
                                                                                   OTHER))
CR = "/sandbox/v1/credits"
FUTURE = "2099-01-01T00:00:00.000Z"


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


def _tag() -> str:
    return uuid.uuid4().hex[:10]


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        for b in (B, BC):
            c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand CR30 (credit tests)') ON CONFLICT DO NOTHING"),
                      {"b": b, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _run(client, headers, ops=(), changes=(), status=202):
    r = client.post(f"{CR}/runs", headers={**headers, **_idem()},
                    json={"trigger": "authorized_request", "operations": list(ops), "price_changes": list(changes)})
    assert r.status_code == status, r.text
    out = r.json()
    if status == 202:
        assert not wire_errors(out), wire_errors(out)
    return out


def _wallet(client, headers=H_F):
    r = client.get(f"{CR}/wallet", headers=headers)
    assert r.status_code == 200, r.text
    assert not wire_errors(r.json())
    return r.json()


def _results(out):
    return {x["op_key"]: x for x in out["ledger_results"]}


def _decide(client, approval_id: str, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "credit test"})


def test_run_reserves_settles_and_ends_pending_independent_approval(client):
    t = _tag()
    out = _run(client, H_F, ops=[{"op": "grant", "op_key": f"g-{t}", "amount_microcredits": 1000},
                                 {"op": "reserve", "op_key": f"r1-{t}", "amount_microcredits": 600,
                                  "usage_record_id": f"usage-{t}"}],
               changes=[{"unit_key": f"text.draft{t[:4]}", "rate_status": "SYNTHETIC", "rate_microcredits": 120,
                         "supplier_cost_microcredits": 70, "effective_from": FUTURE}])
    assert out["status"] == "AWAITING_APPROVAL" and out["approval_id"] and out["activated"] is False, out
    assert out["billed"] is False and out["review_decision"] == "HOLD_FOR_HUMAN_APPROVAL"
    res = _results(out)
    assert res[f"g-{t}"]["decision"] == "GRANTED" and res[f"r1-{t}"]["decision"] == "RESERVED"
    uuid.UUID(res[f"r1-{t}"]["transaction_id"])  # server-generated UUID
    w = _wallet(client)
    assert w["reserved_microcredits"] >= 600 and w["synthetic"] is True
    # duplicate reserve (same op key, new request) is idempotent: no second hold
    before = _wallet(client)
    dup = _run(client, H_F, ops=[{"op": "reserve", "op_key": f"r1-{t}", "amount_microcredits": 600}])
    assert _results(dup)[f"r1-{t}"]["decision"] == "DUPLICATE"
    assert _wallet(client) == before
    # settle 200 of 600; a second settlement is a no-op (no second debit)
    s = _run(client, H_ED, ops=[{"op": "settle", "op_key": f"s1-{t}", "reservation_op_key": f"r1-{t}",
                                 "amount_microcredits": 200}])
    assert _results(s)[f"s1-{t}"]["decision"] == "SETTLED"
    after = _wallet(client)
    assert after["consumed_microcredits"] == before["consumed_microcredits"] + 200
    assert after["available_microcredits"] == before["available_microcredits"] + 400
    s2 = _run(client, H_ED, ops=[{"op": "settle", "op_key": f"s1b-{t}", "reservation_op_key": f"r1-{t}",
                                  "amount_microcredits": 200}])
    assert s2["ledger_results"][0]["decision"] == "DUPLICATE_SETTLEMENT" and _wallet(client) == after
    # self-approval refused; an independent approver can approve
    mine = _run(client, H_BOTH, changes=[{"unit_key": f"img.spec{t[:4]}", "rate_status": "PENDING_OWNER",
                                          "effective_from": FUTURE}])
    assert _decide(client, mine["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"], H_APP).status_code == 200


def test_over_reservation_held_and_declined_charge_not_counted(client):
    t = _tag()
    _run(client, H_F, ops=[{"op": "grant", "op_key": f"g-{t}", "amount_microcredits": 100}])
    w0 = _wallet(client)
    big = _run(client, H_ED, ops=[{"op": "reserve", "op_key": f"big-{t}",
                                   "amount_microcredits": w0["available_microcredits"] + 1}])
    assert _results(big)[f"big-{t}"]["decision"] == "HELD_OVER_RESERVATION" and big["held"]
    assert _wallet(client) == w0  # nothing written
    d = _run(client, H_ED, ops=[{"op": "reserve", "op_key": f"r-{t}", "amount_microcredits": 50},
                                {"op": "settle", "op_key": f"d-{t}", "reservation_op_key": f"r-{t}",
                                 "outcome": "declined"}])
    assert _results(d)[f"d-{t}"]["decision"] == "RELEASED" and _results(d)[f"d-{t}"]["counted"] is False
    assert _wallet(client)["consumed_microcredits"] == w0["consumed_microcredits"]
    over = _run(client, H_ED, ops=[{"op": "reserve", "op_key": f"r2-{t}", "amount_microcredits": 10},
                                   {"op": "settle", "op_key": f"o-{t}", "reservation_op_key": f"r2-{t}",
                                    "amount_microcredits": 11}])
    assert _results(over)[f"o-{t}"]["decision"] == "HELD_OVER_RESERVATION"


def test_ledger_and_reconciliation_and_access(client):
    led = client.get(f"{CR}/ledger", headers=H_ED)
    assert led.status_code == 200 and not wire_errors(led.json())
    assert all(e["synthetic"] is True for e in led.json()["items"])
    rec = client.get(f"{CR}/reconciliation", headers=H_ED).json()
    assert rec["state"] == "BALANCED" and rec["auto_fixed"] is False, rec
    for path in ("/wallet", "/ledger", "/reconciliation", "/runs"):
        assert client.get(f"{CR}{path}", headers=H_CL).status_code == 403  # client: deny by default
    assert client.post(f"{CR}/runs", headers={**H_CL, **_idem()}, json={}).status_code == 403
    assert client.post(f"{CR}/runs", headers={**H_ED, **_idem()},  # a grant needs the founder role
                       json={"operations": [{"op": "grant", "op_key": "x", "amount_microcredits": 1}]}).status_code == 403
    assert client.get(f"{CR}/wallet?brand_id={B}", headers=H_OT).status_code in (403, 404)  # other tenant
    assert client.post(f"{CR}/runs", headers=H_F, json={}).status_code == 400  # Idempotency-Key required


def test_client_never_reads_supplier_cost(client):
    t = _tag()
    out = _run(client, H_F, changes=[{"unit_key": f"vid.short{t[:4]}", "rate_status": "SYNTHETIC",
                                      "rate_microcredits": 300, "supplier_cost_microcredits": 200,
                                      "effective_from": FUTURE}])
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    internal = client.get(f"{CR}/price-book", headers=H_ED).json()
    assert not wire_errors(internal)
    mine = next(e for e in internal["items"] if e["unit_key"] == f"vid.short{t[:4]}")
    assert mine["supplier_cost_microcredits"] == 200 and mine["gross_spread"]["net_profit_microcredits"] is None
    assert "NOT net profit" in mine["gross_spread"]["label"]
    cv = client.get(f"{CR}/price-book", headers=H_CL)
    assert cv.status_code == 200 and cv.json()["audience"] == "client"
    seen = [e for e in cv.json()["items"] if e["unit_key"] == f"vid.short{t[:4]}"]
    assert seen and all(e["supplier_cost_microcredits"] is None and e["gross_spread"] is None for e in seen)
    assert '"supplier_cost_microcredits":200' not in cv.text.replace(" ", "")  # never in the client body
    assert '"supplier_cost_microcredits":null' in cv.text.replace(" ", "")
    # whoever is signed in for a client reads the client's price book, whatever they do there (Mission 45)
    authn = client.app.state.sandbox.authn
    known = authn.authenticate
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(authn, "authenticate", lambda a: replace(known(a), session_id="signed-in"))
        for who in (H_ED, H_APP, H_F):
            said = client.get(f"{CR}/price-book", headers=who)
            assert said.status_code == 200 and said.json()["audience"] == "client", said.text
            assert all(e["supplier_cost_microcredits"] is None and e["gross_spread"] is None for e in said.json()["items"])
            assert '"supplier_cost_microcredits":200' not in said.text.replace(" ", "")


def test_nobody_signed_in_for_a_client_reads_supplier_cost(client, monkeypatch):
    """The page is in the menu of a client's team (Mission 45): its editor and its approver get the client's price list."""
    from dataclasses import replace

    from brain_nexus.sandbox import auth_router

    t = _tag()
    out = _run(client, H_F, changes=[{"unit_key": f"vid.team{t[:4]}", "rate_status": "SYNTHETIC", "rate_microcredits": 300,
                                      "supplier_cost_microcredits": 200, "effective_from": FUTURE}])
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    monkeypatch.setattr(auth_router, "session_principal", lambda svc, a: replace(svc.authn.authenticate(a), human=True, session_id="s-cr"))
    for who in (H_ED, H_APP, H_F):
        r = client.get(f"{CR}/price-book", headers=who)
        assert r.status_code == 200 and r.json()["audience"] == "client", r.text
        seen = [e for e in r.json()["items"] if e["unit_key"] == f"vid.team{t[:4]}"]
        assert seen and all(e["supplier_cost_microcredits"] is None and e["gross_spread"] is None for e in r.json()["items"])


def test_concurrent_reservations_cannot_overspend(db):
    t = _tag()
    with db.scoped(T1, BC) as conn:
        cl.grant(conn, T1, BC, 1000, cl.op_key(BC, f"g-{t}", "grant"), "actor-test")
    with db.scoped(T1, BC) as conn:
        avail = int(cl.get_wallet(conn, T1, BC)["available_microcredits"])
    amount = avail // 2 + 1  # two of these cannot both fit
    first_done = threading.Event()
    results: dict[str, dict] = {}

    def second():
        with db.scoped(T1, BC) as conn2:  # blocks on the wallet row lock until the first commits
            results["b"] = cl.reserve(conn2, T1, BC, amount, cl.op_key(BC, f"b-{t}", "reserve"), "actor-b")
            results["b_after_first"] = {"v": first_done.is_set()}

    with db.scoped(T1, BC) as conn1:
        results["a"] = cl.reserve(conn1, T1, BC, amount, cl.op_key(BC, f"a-{t}", "reserve"), "actor-a")
        th = threading.Thread(target=second)
        th.start()
        time.sleep(0.5)
        assert "b" not in results  # the second connection is waiting on the row lock
        first_done.set()
    th.join(timeout=10)
    assert results["a"]["decision"] == "RESERVED"
    assert results["b"]["decision"] == "HELD_OVER_RESERVATION" and results["b_after_first"]["v"] is True
    with db.scoped(T1, BC) as conn:
        w = cl.get_wallet(conn, T1, BC)
        assert int(w["available_microcredits"]) == avail - amount
        assert cl.reconciliation(conn, T1, BC)["state"] == "BALANCED"


def test_db_enforces_ledger_rules(db, admin_engine, settings):
    t = _tag()
    with db.scoped(T1, BC) as conn:
        cl.grant(conn, T1, BC, 50, cl.op_key(BC, f"g-{t}", "grant"), "actor-test")
        assert cl.grant(conn, T1, BC, 50, cl.op_key(BC, f"g-{t}", "grant"), "actor-test")["decision"] == "DUPLICATE"
        k = cl.op_key(BC, f"r-{t}", "reserve")
        assert cl.reserve(conn, T1, BC, 10, k, "actor-test")["decision"] == "RESERVED"
        assert cl.settle(conn, T1, BC, k, 10, "accepted", "actor-test")["decision"] == "SETTLED"
        assert cl.settle(conn, T1, BC, k, 10, "accepted", "actor-test")["decision"] == "DUPLICATE_SETTLEMENT"
    # cross-tenant reserve denied: the wallet is invisible under RLS
    with db.scoped(T2, BC) as conn:
        assert cl.reserve(conn, T2, BC, 1, cl.op_key(BC, f"x-{t}", "reserve"), "actor-other")["decision"] == "DENIED"
    # CHECK backstop: the balance can never go negative, even with a direct update
    with pytest.raises(DBAPIError):
        with db.scoped(T1, BC) as conn:
            conn.execute(text("UPDATE credit_wallets SET available_microcredits = -1,"
                              " granted_microcredits = granted_microcredits - available_microcredits - 1"
                              " WHERE tenant_id=:t AND brand_id=:b"), {"t": T1, "b": BC})
    # append-only: ledger entries and price book cannot be updated or deleted (no grant + trigger)
    for stmt in ("UPDATE credit_ledger_entries SET reason='x' WHERE tenant_id=:t",
                 "DELETE FROM credit_ledger_entries WHERE tenant_id=:t",
                 "UPDATE credit_price_book SET rate_microcredits=1 WHERE tenant_id=:t"):
        with pytest.raises(DBAPIError):
            with db.scoped(T1, BC) as conn:
                conn.execute(text(stmt), {"t": T1})
    with admin_engine.begin() as c:
        privs = {(r[0], r[1]) for r in c.execute(text(
            "SELECT table_name, privilege_type FROM information_schema.role_table_grants WHERE table_name IN"
            " ('credit_ledger_entries','credit_price_book') AND grantee = :g"), {"g": settings.db.app_role})}
        assert privs and {p for _, p in privs} <= {"SELECT", "INSERT"}, privs
        for tbl in ("credit_wallets", "credit_reservations", "credit_ledger_entries", "credit_price_book"):
            rls = c.execute(text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname=:n"),
                            {"n": tbl}).one()
            assert tuple(rls) == (True, True), tbl
    # price book: back-dated, negative, undefined or commercial rates are refused by the database
    base = {"t": T1, "b": BC, "u": f"unit.{t}", "a": uuid.uuid4(), "e": uuid.uuid4()}
    for rate_status, rate, eff, commercial in (("SYNTHETIC", 10, "2000-01-01T00:00:00Z", False),
                                               ("SYNTHETIC", -1, FUTURE, False),
                                               ("SYNTHETIC", None, FUTURE, False),
                                               ("PENDING_OWNER", 5, FUTURE, False),
                                               ("SYNTHETIC", 10, FUTURE, True)):
        with pytest.raises(DBAPIError):
            with db.scoped(T1, BC) as conn:
                conn.execute(text(
                    "INSERT INTO credit_price_book (tenant_id, brand_id, unit_key, version, rate_status,"
                    " rate_microcredits, effective_from, approval_id, execution_id, created_by, commercial)"
                    " VALUES (:t, :b, :u, 1, :s, :r, CAST(:ef AS timestamptz), :a, :e, 'actor-test', :c)"),
                    {**base, "s": rate_status, "r": rate, "ef": eff, "c": commercial})
