"""Mission 45, W30 over the credits of a client: the run holds at the approved price, closes what the records prove and lets a second person
decide what a person said. And T30: a supplier rate that one person typed in never prices a real order. Throwaway database, everything
synthetic: no provider is asked, no price is one of the owner."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import credit_client as cc
from brain_nexus.agents.central_brain import usage_meter as um
from brain_nexus.agents.central_brain.contracts import UsageMeteringParams
from brain_nexus.agents.central_brain.usage_pipeline import usage_context
from brain_nexus.core.commercial import hold_records as hr
from brain_nexus.core.commercial import wallet
from brain_nexus.core.commercial import work_credits as wc
from brain_nexus.core.commercial.brand_limits import BrandLimits
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.test_m45_commercial_db import A, BOSS, B, M, credits, fresh, world  # noqa: F401
from brain_nexus.tests.test_m45_work_credits import ONE, UNITS, hold, priced  # noqa: F401
from brain_nexus.tests.wire_rules import wire_errors

CR, US = "/sandbox/v1/credits", "/sandbox/v1/usage"
TOK = {k: k * 43 for k in ("f", "g", "k")}


def head(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture
def api(db, settings, world):  # noqa: F811
    person = lambda actor, roles, t: {"actor_id": actor, "roles": roles, "tenant_id": t, "brand_id": f"{t}-one", "human": True}  # noqa: E731
    with inprocess.build_client(settings, db, {TOK["f"]: person("m45l-founder", ["founder", "brand_editor", "sandbox_approver"], A),
                                               TOK["g"]: person("m45l-second", ["sandbox_approver"], A),
                                               TOK["k"]: person("m45l-other", ["founder", "brand_editor"], B)}) as c:
        yield c


def run(api, *ops: dict, who: str = "f", **over) -> dict:
    r = api.post(f"{CR}/runs", headers=head(who), json={"trigger": "authorized_request", "operations": list(ops), "price_changes": [], **over})
    assert r.status_code == 202, r.text
    assert not wire_errors(r.json()), wire_errors(r.json())
    return r.json()


def lines(out: dict) -> dict[str, str]:
    return {x["op_key"]: x["decision"] for x in out["ledger_results"]}


def decide(api, out: dict, who: str = "g", decision: str = "approve"):
    a = next(i for i in api.get("/sandbox/v1/approvals", headers=head(who)).json()["items"] if i["approval_id"] == out["approval_id"])
    return api.post(f"/sandbox/v1/approvals/{out['approval_id']}/decision", headers=head(who),
                    json={"decision": decision, "asset_hash": a["asset_hash"], "note": "a test"})


def want(name: str, unit: str = "picture", n: int = 1, **k) -> dict:
    return {"op": "reserve", "op_key": name, "unit": unit, "quantity": n, **k}


def get(api, path: str, who: str = "f") -> dict:
    r = api.get(f"{CR}/{path}", headers=head(who))
    assert r.status_code == 200, r.text
    assert not wire_errors(r.json()), wire_errors(r.json())
    return r.json()


def test_a_run_holds_at_the_approved_price_and_nobody_types_an_amount(db, api, priced):  # noqa: F811
    out = run(api, want("fair", "picture", 3), want("fair-2", "voice_text", 2), want("typed", amount_microcredits=5),
              {"op": "grant", "op_key": "gift", "amount_microcredits": 5}, want("odd", "sculpture"), want("much", "clip_second", 99))
    assert out["wallet_of"] == "client" and out["status"] == "AWAITING_APPROVAL" and out["billed"] is False, out
    assert lines(out) == {"fair": "RESERVED", "fair-2": "RESERVED", "typed": "DENIED", "gift": "DENIED", "odd": "DENIED", "much": "HELD_OVER_RESERVATION"}
    assert credits(db) == {"available": 92 * M, "held": 8 * M, "used": 0} and out["reconciliation_state"] == "BALANCED"
    with db.scoped(A) as conn:
        r = conn.execute(text("SELECT used_by_brand_id, unit, quantity, unit_microcredits, price_version, execution_id FROM credit_reservations"
                              " WHERE tenant_id=:t AND unit='picture'"), {"t": A}).mappings().one()
    assert (r["used_by_brand_id"], r["quantity"], r["unit_microcredits"], r["price_version"]) == (ONE, 3, UNITS["picture"], priced)
    assert str(r["execution_id"]) == out["execution_id"]
    # the same name again: nothing is held twice, and it does not stand for something else
    assert lines(run(api, want("fair", "picture", 3))) == {"fair": "DUPLICATE"}
    assert lines(run(api, want("fair", "picture", 4))) == {"fair": "CONFLICT"}
    assert credits(db)["held"] == 8 * M
    # a price is not changed here
    no = run(api, price_changes=[{"unit_key": "picture", "rate_status": "SYNTHETIC", "rate_microcredits": 1, "effective_from": "2099-01-01T00:00:00.000Z"}])
    assert no["status"] == "HELD" and "approved by another one" in json.dumps(no), no
    # what the pages read: the wallet of the client and the holds and entries of this brand
    w = get(api, "wallet")
    assert w["wallet_of"] == "client" and w["available_microcredits"] == 92 * M and w["price_version"] == priced and w["stop"] is None
    assert {x["unit"]: x["microcredits"] for x in w["work"]} == {**UNITS, "article": None} and len(w["open_holds"]) == w["open_reservations"] == 2
    assert {h["says"] for h in w["open_holds"]} == {"UNKNOWN"}
    assert get(api, "reconciliation")["state"] == "BALANCED"
    assert [e["kind"] for e in get(api, "ledger")["items"]].count("reserve") == 2
    # another client sees and touches nothing of it, and works with test credits: it has neither a subscription nor credits
    other = get(api, "wallet", "k")
    assert other["wallet_of"] == "test" and other["wallet_exists"] is False
    test = run(api, {"op": "grant", "op_key": "t", "amount_microcredits": 10}, want("x"), who="k")
    assert test["wallet_of"] == "test" and lines(test) == {"t": "GRANTED", "x": "DENIED"} and credits(db)["held"] == 8 * M


def test_what_a_person_says_waits_for_a_second_person(db, api, priced):  # noqa: F811
    run(api, want("fair", "picture", 3), want("off", "picture", 2))
    out = run(api, {"op": "settle", "op_key": "fair.end", "reservation_op_key": "fair", "quantity": 2},
              {"op": "release", "op_key": "off.end", "reservation_op_key": "off"},
              {"op": "settle", "op_key": "ghost.end", "reservation_op_key": "ghost", "quantity": 1})
    assert lines(out) == {"fair.end": "WAITS_FOR_A_PERSON", "off.end": "WAITS_FOR_A_PERSON", "ghost.end": "DENIED"}
    assert credits(db) == {"available": 90 * M, "held": 10 * M, "used": 0}  # nothing yet
    assert decide(api, out, "f").json()["error_code"] == "SELF_APPROVAL" and credits(db)["used"] == 0
    r = decide(api, out)
    assert r.status_code == 200, r.text
    assert credits(db) == {"available": 96 * M, "held": 0, "used": 4 * M}  # two of three pictures
    again = run(api, {"op": "settle", "op_key": "fair.more", "reservation_op_key": "fair", "quantity": 3})
    assert lines(again) == {"fair.more": "DUPLICATE_SETTLEMENT"}
    decide(api, again)
    assert credits(db)["used"] == 4 * M
    # more than was held is refused, and a "no" gives back what the refused run held
    late = run(api, want("late", "picture", 1), {"op": "settle", "op_key": "late.end", "reservation_op_key": "late", "quantity": 2})
    assert lines(late) == {"late": "RESERVED", "late.end": "HELD_OVER_RESERVATION"} and credits(db)["held"] == 2 * M
    assert decide(api, late, decision="reject").status_code == 200
    assert credits(db) == {"available": 96 * M, "held": 0, "used": 4 * M}
    # one run that holds and says at once; the second person says no: nothing of it is used
    both = run(api, want("both", "picture", 1), {"op": "settle", "op_key": "both.end", "reservation_op_key": "both", "quantity": 1})
    assert lines(both) == {"both": "RESERVED", "both.end": "WAITS_FOR_A_PERSON"}
    decide(api, both, decision="reject")
    assert credits(db) == {"available": 96 * M, "held": 0, "used": 4 * M} and get(api, "reconciliation")["state"] == "BALANCED"


def test_without_a_price_or_over_the_limit_of_the_brand_nothing_is_held(db, settings, api, priced, admin_engine):  # noqa: F811
    BrandLimits(db, settings).set(BOSS, A, ONE, {"month_microcredits": 5 * M, "reason": "a limit of the test", "expected_version": 0})
    try:
        assert lines(run(api, want("a", "picture", 2), want("b", "picture", 1))) == {"a": "RESERVED", "b": "HELD_OVER_BRAND_LIMIT"}
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM brand_credit_limits WHERE tenant_id=:t"), {"t": A})
    with admin_engine.begin() as c:  # the approval of the price is taken away
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM price_decisions WHERE kind='CREDIT_PRICE' AND ref=:v"), {"v": str(priced)})
    out = run(api, want("c", "clip_second", 1))
    assert lines(out) == {"c": "HELD_NO_PRICE"} and credits(db)["held"] == 4 * M
    assert any(f["rule"] == "pricing.no_price" for f in out["findings"])


def record(admin_engine, sql: str, **p) -> None:
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(sql), {"t": A, "b": ONE, **p})


JOB = ("INSERT INTO media_jobs (job_id, tenant_id, brand_id, job_type, idempotency_key, request_sha256, state, workflow_id, params, output, output_sha256,"
       " error_code, correlation_id, created_by, finished_at, updated_at) VALUES (gen_random_uuid(), :t, :b, :kind, :k, repeat('0', 64), :s, :k, '{}',"
       " CAST(:o AS jsonb), CASE WHEN :s = 'SUCCEEDED' THEN repeat('a', 64) END, CASE WHEN :s = 'FAILED' THEN 'RENDER_FAILED' END, 'c', 'x', now(),"
       " now() - make_interval(mins => :ago))")
ORDER = ("INSERT INTO provider_requests (tenant_id, brand_id, provider_id, operation, model_id, idempotency_key, correlation_id, state, charge_status, attempts,"
         " synthetic, updated_at) VALUES (:t, :b, 'mock', 'image', 'm1', :k, 'c', :s, :c, 1, true, now() - interval '1 hour')")


def test_the_records_close_what_they_prove_and_leave_the_rest_to_a_person(db, api, priced, admin_engine):  # noqa: F811
    tag = uuid.uuid4().hex[:8]
    job, order = (lambda n: wc.job_base(f"m45l-{tag}-{n}")), (lambda n: f"order:m45l-{tag}-{n}")
    hold(db, wc.Work(job("film"), "film_minute", 3), kind="media_job")  # 12
    hold(db, wc.Work(job("bad"), "media_job", 1), kind="media_job")  # 1
    hold(db, wc.Work(job("now"), "media_job", 1), kind="media_job")  # 1
    hold(db, wc.Work(order("done"), "picture", 2), wc.Work(order("lost"), "picture", 1), wc.Work(order("old"), "picture", 1))  # 4 + 2 + 2
    record(admin_engine, "UPDATE credit_reservations SET created_at = now() - interval '2 hours' WHERE tenant_id=:t AND idempotency_key NOT LIKE :k",
           k=wc.name_of(order("old")) + ":%")
    try:
        for name, kind, state, ago in (("film", "video_render", "SUCCEEDED", 60), ("bad", "image_static", "FAILED", 60), ("now", "image_static", "SUCCEEDED", 1)):
            record(admin_engine, JOB, kind=kind, k=f"m45l-{tag}-{name}", s=state, ago=ago, o=json.dumps({"assets": [{"duration_ms": 61_000}]}))
        for name, state, charge in (("done", "SUCCEEDED", "CONFIRMED"), ("lost", "UNCERTAIN", "POSSIBLE"), ("old", "SUCCEEDED", "CONFIRMED")):
            record(admin_engine, ORDER, k=f"m45l-{tag}-{name}", s=state, c=charge)
        said = {(h["piece"], h["says"]) for h in get(api, "wallet")["open_holds"]}
        assert len(said) == 6 and {s for _, s in said} == {"MADE", "NOT_MADE", "GOES_ON", "UNKNOWN"}, said
        assert credits(db) == {"available": 78 * M, "held": 22 * M, "used": 0}  # looking changes nothing
        out = run(api, trigger="scheduled_reconciliation")
        # two started minutes of three (8) and two pictures (4); the failed job and the picture that was there before come back
        assert credits(db) == {"available": 85 * M, "held": 3 * M, "used": 12 * M}, out
        assert sorted(x["decision"] for x in out["ledger_results"]) == ["RELEASED", "RELEASED", "SETTLED", "SETTLED"]
        assert len(out["held"]) == 1 and "a person decides" in out["held"][0] and out["reconciliation_state"] == "BALANCED"
        # a second run, and the "no" of the second person, change nothing of what the records prove
        assert run(api, trigger="scheduled_reconciliation")["ledger_results"] == []
        decide(api, out, decision="reject")
        assert credits(db) == {"available": 85 * M, "held": 3 * M, "used": 12 * M}
        with db.scoped(A) as conn:
            assert {o.says for o in hr.look(conn, A, ONE, datetime.now(timezone.utc))} == {"UNKNOWN", "GOES_ON"}
            assert hr.look(conn, A, f"{A}-two", datetime.now(timezone.utc)) == []
    finally:
        record(admin_engine, "DELETE FROM media_jobs WHERE tenant_id=:t AND idempotency_key LIKE 'm45l-%'")
        record(admin_engine, "DELETE FROM provider_requests WHERE tenant_id=:t AND idempotency_key LIKE 'm45l-%'")


def test_a_piece_whose_run_failed_gives_its_credits_back(db, api, priced, admin_engine):  # noqa: F811
    keys = {s: f"m45l-{s}-{uuid.uuid4()}" for s in ("FAILED", "COMPLETED", "RUNNING")}
    for s, k in keys.items():
        record(admin_engine, "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256,"
               " temporal_workflow_id, spec_workflow_id, status, objective, result, updated_at) VALUES (gen_random_uuid(), :t, :b, 'x', 'c', :k, repeat('0', 64),"
               " :k, 'PROD', :s, '{\"kind\": \"production_run_b9c\"}', CAST(:r AS jsonb), now() - interval '1 hour')",
               k=k, s={"COMPLETED": "PREPARED"}.get(s, s), r=json.dumps({} if s == "RUNNING" else {"run_status": s}))
        with db.scoped(A) as conn:
            wallet.hold(conn, A, ONE, k, 5 * M, "x", work_kind="production_run", pipeline="static", price_version=1)
    try:
        assert credits(db)["held"] == 15 * M
        run(api, trigger="scheduled_reconciliation")
        assert credits(db) == {"available": 90 * M, "held": 5 * M, "used": 5 * M}
    finally:
        record(admin_engine, "DELETE FROM brain_executions WHERE tenant_id=:t AND idempotency_key LIKE 'm45l-%'")


# ---- the plan alone -------------------------------------------------------------------------------------------------------------
SNAP = {"wallet": {"granted_microcredits": 10, "available_microcredits": 10, "reserved_microcredits": 0, "consumed_microcredits": 0}, "price_version": 1,
        "charges": {"picture": 2, "voice_text": None}, "stop": None, "room": None, "own": {}, "open": []}


def test_the_plan_counts_down_and_a_stop_refuses_new_holds_only():
    ops = [want("a", "picture", 3), want("b", "picture", 3), want("c", "voice_text", 1), want("a", "picture", 3)]
    planned, refused, after = cc.plan_holds(SNAP, ops)
    assert [p["expected"] for p in planned] == ["RESERVED", "HELD_OVER_RESERVATION", "HELD_NO_PRICE", "DUPLICATE"] and len(refused) == 2
    assert (after["available_microcredits"], after["reserved_microcredits"]) == (4, 6)
    known = {"hold_id": "12345678-0", "key": "k", "piece": "Picture", "quantity": 2, "amount_microcredits": 4, "says": "MADE", "used_microcredits": 2, "why": "w"}
    stopped = {**SNAP, "stop": "it ended", "open": [known], "wallet": {**SNAP["wallet"], "available_microcredits": 6, "reserved_microcredits": 4}}
    planned, _, after = cc.plan_holds(stopped, ops[:1])
    assert planned[0]["expected"] == "DENIED" and planned[0]["reason"] == "it ended"
    closes, held, after = cc.plan_closes(stopped, planned, [], after)
    assert [(c["expected"], c["by"], c["debit_microcredits"]) for c in closes] == [("SETTLED", "records", 2)] and held == []
    assert (after["available_microcredits"], after["reserved_microcredits"], after["consumed_microcredits"]) == (8, 0, 2)


# ---- T30: rates of suppliers ----------------------------------------------------------------------------------------------------
RATE = {"rate_card_id": "m45l-rate", "provider_id": "mock", "meter": "units", "unit": "unit", "version": 1, "rate_per_unit": "0.5", "currency": "USD",
        "effective_from": "2026-12-01T00:00:00.000Z", "source": "SYNTHETIC", "source_ref": "an example", "synthetic": True}
DECISION = ("INSERT INTO price_decisions (tenant_id, kind, ref, outcome, person_name, reason, decided_by)"
            " VALUES (:t, 'SUPPLIER_RATE', 'mock:m45l:1', :o, 'Example Person', 'only a test', 'y')")


def test_one_person_cannot_enter_a_real_rate_for_a_client(api):
    fx = {"from_currency": "USD", "rate": "2", "as_of": "2026-12-01T00:00:00.000Z", "source": "RECORDED", "source_ref": "a letter", "synthetic": False}
    for path, body in (("rate-cards", {**RATE, "source": "RECORDED", "synthetic": False}), ("fx-records", fx)):
        r = api.post(f"{US}/{path}", headers=head("f"), json=body)
        assert r.status_code == 409 and r.json()["error_code"] == "SECOND_PERSON_NEEDED" and "another one approved" in r.text, r.text
    assert all(x["rate_card_id"] != "m45l-rate" for x in api.get(f"{US}/rate-cards", headers=head("f")).json()["items"])


def test_a_real_rate_of_before_counts_only_with_the_approval_of_a_second_person(db, admin_engine, world):  # noqa: F811
    record(admin_engine, "INSERT INTO usage_rate_cards (rate_card_id, tenant_id, provider_id, meter, unit, version, rate_per_unit, currency, effective_from,"
           " source, source_ref, synthetic, recorded_by) VALUES ('m45l-old', :t, 'mock', 'm45l', 'unit', 1, 0.5, 'USD', '2026-12-01', 'RECORDED', 'typed in', false, 'x')")
    req = NS(brand_id=ONE, usage_metering=UsageMeteringParams(period_start="2026-12-01T00:00:00.000Z", period_end="2026-12-02T00:00:00.000Z"))

    def rates() -> set[str]:
        items = usage_context(NS(db=db), NS(scope=NS(tenant_id=A)), req)
        return {r["rate_card_id"] for r in next(i for i in items if i.key == "usage_rates").value}

    try:
        assert "m45l-old" not in rates()
        for outcome, there in (("REFUSED", False), ("APPROVED", True)):
            record(admin_engine, "DELETE FROM price_decisions WHERE tenant_id=:t AND ref='mock:m45l:1'")
            record(admin_engine, DECISION, o=outcome)
            assert ("m45l-old" in rates()) is there
    finally:
        record(admin_engine, "DELETE FROM price_decisions WHERE tenant_id=:t AND ref='mock:m45l:1'")
        record(admin_engine, "DELETE FROM usage_rate_cards WHERE tenant_id=:t AND rate_card_id='m45l-old'")


def test_an_example_rate_prices_examples_only():
    line = {"provider_id": "mock", "meter": "units", "unit": "unit", "quantity": "4", "occurred_at": "2026-12-10T00:00:00.000Z", "outcome": "SUCCEEDED"}
    assert um.price_line({**line, "synthetic": True}, [RATE], [])["cost"] not in (None, "UNKNOWN")
    real = um.price_line({**line, "synthetic": False}, [RATE], [])
    assert real["cost"] in (None, "UNKNOWN") and "second person approved" in json.dumps(real, default=str)
