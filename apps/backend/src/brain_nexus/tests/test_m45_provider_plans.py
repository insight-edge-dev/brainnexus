"""Mission 45 (V4C08): the plan of a provider as a record. After a change its orders wait until the right was tested again.

The real gateway of the application with an in-process stand-in for the provider: nothing is sent and nothing is paid."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.contracts import Decision
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import plans as P
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, principal
from brain_nexus.tests.test_m45_guardian_db import OP, TABLE, G, H, ok
from brain_nexus.tests.test_staging_usage_db import FakeReal, gateway, limits, oreq, staging_auth  # noqa: F401 - fixtures

NOTE = {"person_name": "Test Person", "proof": "account page, seen today"}
WHO = "one"


@pytest.fixture(autouse=True)
def clean(admin_engine):
    def wipe():
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM provider_plan_waits"))
            c.execute(text("DELETE FROM provider_plan_records"))
            c.execute(text("DELETE FROM guardian_alert_events WHERE alert_id IN (SELECT alert_id FROM guardian_alerts WHERE source = 'provider_plan')"))
            c.execute(text("DELETE FROM guardian_alerts WHERE source = 'provider_plan'"))
    wipe()
    yield
    wipe()


@pytest.fixture(scope="module")
def c(db, settings):
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client


def state(c, plan: str, *, who=WHO, provider="openai", other=False, code=201) -> dict:
    return ok(c.post(f"{G}/plans", headers=H(who), json={"provider_id": provider, "plan": plan, "other_conditions": other, **NOTE}), code)


def found(c, record: str, orders: bool, use: bool, *, who=WHO, provider="openai", code=200) -> dict:
    return ok(c.post(f"{G}/plans/{provider}/test", headers=H(who),
                     json={"record_id": record, "orders_included": orders, "commercial_use": use, **NOTE}), code)


def alerts(db) -> list[tuple[str, str]]:
    with db.scoped(OP) as conn:
        return [(a["kind"], a["severity"]) for a in AL.rows(conn, OP, "open") if a["source"] == P.SOURCE]


def reservations(admin_engine) -> int:
    with admin_engine.connect() as conn:
        return conn.execute(text("SELECT count(*) FROM spend_reservations WHERE NOT synthetic")).scalar_one()


def test_after_a_change_the_orders_wait_until_the_right_was_tested(c, db, settings, admin_engine, limits, staging_auth):  # noqa: F811
    limits()
    fake = FakeReal()
    gw, _ = gateway(db, settings, fake)
    me = principal()

    def order_waits() -> None:
        calls, held = fake.calls, reservations(admin_engine)
        out = gw.execute(me, me.scope, oreq(run_id=f"run-{uuid.uuid4()}"))
        assert out.decision is not Decision.ALLOW and out.reason == "KILL_SWITCH" and "tested the right again" in str(out.error), out
        assert (fake.calls, reservations(admin_engine)) == (calls, held)  # refused before anything was reserved or sent

    def order_goes() -> None:
        calls = fake.calls
        out = gw.execute(me, me.scope, oreq(run_id=f"run-{uuid.uuid4()}"))
        assert out.decision is Decision.ALLOW and fake.calls == calls + 1, out

    order_goes()  # no plan on record: nothing is stopped, and the page says "not recorded"
    first = state(c, "Plan A")
    assert (first["state"], first["orders_wait"], alerts(db)) == ("recorded", False, [])
    order_goes()
    assert state(c, " plan  a ", code=409)["error_code"] == "PLAN_UNCHANGED"

    changed = state(c, "Plan B")
    assert (changed["state"], changed["orders_wait"], changed["plan"]) == ("changed", True, "Plan B")
    assert alerts(db) == [("provider_plan.changed", "critical")]
    order_waits()
    with db.scoped(T1) as conn:  # only this provider waits, and every client sees that it does
        assert [P.waits(conn, x) for x in P.PROVIDERS] == [True, False, False]

    assert found(c, first["record_id"], True, True, code=409)["error_code"] == "VERSION_CONFLICT"  # a test of the plan before
    order_waits()
    no = found(c, changed["record_id"], True, False)
    assert (no["state"], no["orders_wait"], alerts(db)) == ("refused", True, [("provider_plan.refused", "critical")])
    order_waits()
    yes = found(c, changed["record_id"], True, True)
    assert (yes["state"], yes["orders_wait"], alerts(db)) == ("tested", False, [])
    order_goes()

    again = state(c, "Plan B", other=True)  # the same name with other conditions is a change too
    assert (again["state"], again["orders_wait"]) == ("changed", True)
    order_waits()
    found(c, again["record_id"], True, True)
    order_goes()
    view = {x["provider_id"]: x for x in ok(c.get(f"{G}/providers", headers=H(WHO)))["plans"]}
    assert [(h["kind"], h["person_name"]) for h in view["openai"]["history"]] == [("test", "Test Person"), ("plan", "Test Person")] + [
        ("test", "Test Person"), ("test", "Test Person"), ("plan", "Test Person"), ("plan", "Test Person")]
    assert (view["heygen"]["state"], view["heygen"]["history"]) == ("not_recorded", [])


def test_only_named_people_of_the_platform_record_and_no_secret_is_stored(c, db):
    for who in ("m45g:admin", "m45g:author", "bot"):
        assert c.post(f"{G}/plans", headers=H(who), json={"provider_id": "openai", "plan": "Plan A", **NOTE}).status_code == 403
    assert found(c, str(uuid.uuid4()), True, True, code=409)["error_code"] == "NO_PLAN"
    first = state(c, "Plan A")
    for who in ("m45g:admin", "bot"):
        r = c.post(f"{G}/plans/openai/test", headers=H(who), json={"record_id": first["record_id"], "orders_included": True, "commercial_use": True, **NOTE})
        assert r.status_code == 403
    assert state(c, "Plan A", provider="another", code=404)["error_code"] == "NOT_FOUND"
    secret = c.post(f"{G}/plans", headers=H(WHO), json={"provider_id": "heygen", "plan": "Plan A", "person_name": "Test Person", "proof": "api_key=" + "sk-" + "a1B2" * 10})
    assert (secret.status_code, secret.json()["error_code"]) == (422, "SECRET_REFUSED")
    with db.scoped(OP) as conn:
        assert conn.execute(text("SELECT count(*) FROM provider_plan_records")).scalar_one() == 1


def test_the_answer_of_the_provider_shows_a_change_by_itself(c, db):
    def answer(plan) -> bool:
        with db.scoped(OP) as conn:
            return P.seen(conn, "elevenlabs", plan, "m45g-one")

    assert answer(None) is False and answer("creator") is False
    assert answer("Creator") is False  # the same plan
    assert answer("starter") is True
    view = next(x for x in ok(c.get(f"{G}/providers", headers=H(WHO)))["plans"] if x["provider_id"] == "elevenlabs")
    assert (view["state"], view["orders_wait"], view["plan"], view["history"][0]["source"], view["history"][0]["person_name"]) == (
        "changed", True, "starter", "provider", None)
    assert answer("starter") is False  # said again: one record, one alert, it still waits
    assert alerts(db) == [("provider_plan.changed", "critical")]
    assert found(c, view["record_id"], True, True, provider="elevenlabs")["orders_wait"] is False


def test_the_database_itself_keeps_the_orders_waiting(c, db):
    state(c, "Plan A")
    state(c, "Plan B")
    with pytest.raises(DBAPIError, match="PLAN_NOT_TESTED"), db.scoped(OP) as conn:
        conn.execute(text("UPDATE provider_plan_waits SET waits=false WHERE provider_id='openai'"))
    with db.scoped(T1) as conn:  # a client sees the wait, never the records, and cannot end it
        assert P.waits(conn, "openai") is True
        assert conn.execute(text("SELECT count(*) FROM provider_plan_records")).scalar_one() == 0
        assert conn.execute(text("UPDATE provider_plan_waits SET waits=false")).rowcount == 0
    for wrong in ("UPDATE provider_plan_records SET plan='Plan C'", "DELETE FROM provider_plan_records", "DELETE FROM provider_plan_waits"):
        with pytest.raises(DBAPIError), db.scoped(OP) as conn:
            conn.execute(text(wrong))
