"""Mission 45 (V4C19): without a valid subscription no paid work starts, unless a platform administrator recorded an exception for this client
(throwaway database; every client and figure is an example). Reading, taking data along and free tests stay open."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore
from brain_nexus.core.commercial import subscriptions, work_exceptions
from brain_nexus.core.commercial.work_exceptions import WorkExceptions
from brain_nexus.core.contracts import Scope
from brain_nexus.infra import bootstrap
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

OP, A, B = "platform-operator", "m45wa", "m45wb"  # clients of this file alone
REV = "0124_work_exceptions"
WHY = "a trial of four weeks was agreed by telephone"
BOSS = Principal(actor_id="m45w-boss", roles=frozenset({"platform_admin"}), scope=Scope(tenant_id=OP, brand_id=None, property_id=None), human=True)
TOK = {k: secrets.token_urlsafe(32) for k in ("boss", *(f"{c}:{r}" for c in (A, B) for r in ("tenant_admin", "publisher", "sandbox_approver")))}
TABLE = {TOK["boss"]: {"actor_id": BOSS.actor_id, "roles": ["platform_admin"], "tenant_id": OP, "human": True},
         **{TOK[k]: {"actor_id": k.replace(":", "-"), "roles": [k.split(":")[1]], "tenant_id": k.split(":")[0], "human": True} for k in TOK if ":" in k}}
P = "/sandbox/v1/platform/commercial/clients"


def H(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[key]}", "Idempotency-Key": str(uuid.uuid4())}


def day(n: float) -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=n)


@pytest.fixture(scope="module")
def c(db, settings, admin_engine):
    with inprocess.build_client(settings, db, TABLE) as client:
        ClientStore(db, settings).ensure_operator()  # the platform's own organization, as in every installation
        with admin_engine.begin() as conn:
            for t in (A, B):
                if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": t}).first() is None:
                    conn.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :t)"), {"t": t})
                    conn.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, 'One')"), {"b": f"{t}-one", "t": t})
        yield client


@pytest.fixture
def bare(c, admin_engine):
    """Both clients as a new client is in the product: no subscription and no exception."""
    forget(admin_engine)
    yield c
    forget(admin_engine)


def forget(engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("work_exceptions", "client_subscription_events", "client_subscriptions"):
            conn.execute(text(f"DELETE FROM {t} WHERE tenant_id = ANY(:t)"), {"t": [A, B]})


def may(db, tenant: str, now: datetime | None = None) -> str:
    """How the server answers the start of new work: ``yes`` or the code of the refusal."""
    try:
        with db.scoped(tenant) as conn:
            if now is None:
                ClientStore.require_executable(conn, tenant)
            assert subscriptions.allowed(conn, tenant, now) is None
        return "yes"
    except ClientError as e:
        assert e.status == 403
        return e.code


def ended_subscription(engine, tenant: str, created: datetime) -> None:
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text(
            "INSERT INTO client_subscriptions (subscription_id, tenant_id, plan_id, plan_version, terms, charges, price_version, billing_period, state,"
            " period_start, period_end, payment_needed, after_end, created_by, created_at) VALUES (gen_random_uuid(), :t, 'x', 1, '{\"grace_days\": 1,"
            " \"credits_month_microcredits\": 0, \"price_month_paisa\": null}', '{}', 1, 'month', 'expired', :c, :e, false, 'STOP', 'x', :c)"),
            {"t": tenant, "c": created, "e": created + timedelta(minutes=1)})


def test_refused_without_and_told_what_to_do(bare, db, monkeypatch):
    assert may(db, A) == may(db, B) == "SUBSCRIPTION_MISSING"
    with db.scoped(A) as conn, pytest.raises(ClientError) as e:
        subscriptions.hold_piece(conn, A, f"{A}-one", "k", "static", "x", work_kind="production_run")
    assert e.value.code == "SUBSCRIPTION_MISSING" and "Ask the platform team" in e.value.message
    r = bare.post("/sandbox/v1/production/runs", headers=H(f"{A}:publisher"), json={"brand_id": f"{A}-one", "pipeline": "static", "topic": "Calm markets"})
    assert (r.status_code, r.json()["error_code"]) == (403, "SUBSCRIPTION_MISSING"), r.text
    with db.scoped(A) as conn:  # a free test of a draft and work that was accepted before are not new paid work
        ClientStore.require_executable(conn, A, synthetic_test=True)
        ClientStore.require_executable(conn, A, new_work=False)
    with db.scoped(OP) as conn:  # the platform's own brands have no subscription and need none
        assert subscriptions.allowed(conn, OP) is None


def test_reading_and_taking_data_along_stay_open(bare):
    mine = bare.get("/sandbox/v1/my-plan", headers=H(f"{A}:tenant_admin"))
    assert mine.status_code == 200 and (mine.json()["may_work"], mine.json()["exception"], mine.json()["subscription"]) == (False, None, None)
    assert bare.get("/sandbox/v1/content/items", headers=H(f"{A}:publisher"), params={"brand_id": f"{A}-one"}).status_code == 200
    assert bare.post("/sandbox/v1/my-data/export", headers=H(f"{A}:tenant_admin"), json={"with_files": False}).status_code == 200
    asked = bare.post("/sandbox/v1/my-data/deletion", headers=H(f"{A}:tenant_admin"), json={"reason": "we want to leave"})
    assert asked.status_code == 201, asked.text
    for x in asked.json()["requests"]:  # taken back: this client goes on in the next test
        if x["kind"] == "DELETION" and x["state"] == "requested":
            assert bare.post(f"/sandbox/v1/my-data/deletion/{x['request_id']}/withdraw", headers=H(f"{A}:tenant_admin"), json={}).status_code == 200


def test_allowed_with_one_until_its_end_and_only_for_the_named_client(bare, db, settings, admin_engine):
    until = day(28)
    r = bare.post(f"{P}/{A}/work-exception", headers=H("boss"), json={"reason": WHY, "valid_until": until.isoformat()})
    assert r.status_code == 201, r.text
    e = r.json()["exception"]
    assert (e["state"], e["origin"], e["reason"], e["actor_id"]) == ("in_force", "person", WHY, BOSS.actor_id) and r.json()["may_work"] is True
    assert may(db, A) == "yes" and may(db, B) == "SUBSCRIPTION_MISSING"
    assert may(db, A, until + timedelta(seconds=1)) == "SUBSCRIPTION_MISSING"  # it is over by itself
    seen = bare.get("/sandbox/v1/my-plan", headers=H(f"{A}:tenant_admin")).json()["exception"]
    assert (seen["state"], seen["reason"], seen["actor_id"]) == ("in_force", None, None) and seen["valid_until"]  # who and why is for the platform
    with admin_engine.connect() as conn:
        events = conn.execute(text("SELECT tenant_id, event->'envelope'->>'actor_id' FROM audit_log WHERE tenant_id IN (:a, :o) AND event::text LIKE :e"
                                   " AND event::text LIKE :c"), {"a": A, "o": OP, "e": "%commercial.work_exception_given%", "c": f"%client:{A}%"}).all()
    assert {t for t, _ in events} == {A, OP} and {a for _, a in events} == {BOSS.actor_id}  # in the client's chain and in the platform's


def test_withdrawn_and_every_step_stays_on_record(bare, db, settings, admin_engine):
    ex = WorkExceptions(db, settings)
    ex.give(BOSS, A, WHY, day(28))
    out = bare.post(f"{P}/{A}/work-exception/withdraw", headers=H("boss"), json={"reason": "the trial was ended early"})
    assert out.status_code == 200 and out.json()["exception"]["state"] == "withdrawn" and out.json()["may_work"] is False
    assert may(db, A) == "SUBSCRIPTION_MISSING"
    with pytest.raises(ClientError) as e:
        ex.withdraw(BOSS, A, "a second time")
    assert e.value.code == "NO_EXCEPTION"
    with db.scoped(A) as conn:
        assert conn.execute(text("SELECT array_agg(step ORDER BY seq) FROM work_exceptions WHERE tenant_id=:t"), {"t": A}).scalar() == ["given", "withdrawn"]
    for sql in ("UPDATE work_exceptions SET valid_until = now() + interval '1 year'", "DELETE FROM work_exceptions"):
        with admin_engine.begin() as conn, pytest.raises(DBAPIError):
            conn.execute(text(sql))
    ex.give(BOSS, A, WHY, day(3))  # and it can be given again
    assert may(db, A) == "yes"


@pytest.mark.parametrize("role", ["tenant_admin", "publisher", "sandbox_approver"])
def test_nobody_of_a_client_gives_or_withdraws_one(bare, db, role):
    body = {"reason": WHY, "valid_until": day(5).isoformat()}
    for tenant in (A, B):
        assert bare.post(f"{P}/{tenant}/work-exception", headers=H(f"{A}:{role}"), json=body).status_code == 403
        assert bare.post(f"{P}/{tenant}/work-exception/withdraw", headers=H(f"{A}:{role}"), json={"reason": WHY}).status_code == 403
    assert may(db, A) == may(db, B) == "SUBSCRIPTION_MISSING"


def test_an_exception_needs_a_reason_and_an_end_within_a_year(bare, db):
    for body in ({"reason": WHY}, {"reason": "x", "valid_until": day(5).isoformat()}, {"reason": WHY, "valid_until": day(-1).isoformat()},
                 {"reason": WHY, "valid_until": day(400).isoformat()}, {"reason": WHY, "valid_until": "2030-01-01T00:00:00"}):
        assert bare.post(f"{P}/{A}/work-exception", headers=H("boss"), json=body).status_code == 422, body
    assert may(db, A) == "SUBSCRIPTION_MISSING"


def test_row_security_of_the_records(bare, db):
    row = "INSERT INTO work_exceptions (tenant_id, step, origin, valid_until, reason, actor_id) VALUES (:t, 'given', :o, {u}, 'not allowed at all', :a)"
    for tenant, origin, until, actor in ((B, "person", "now() + interval '1 day'", "x"), (A, "system", "NULL", "system:x")):
        with db.scoped(A) as conn, pytest.raises(DBAPIError, match="row-level security"):  # another client; a record of the system
            conn.execute(text(row.format(u=until)), {"t": tenant, "o": origin, "a": actor})
    with db.scoped(A) as conn, pytest.raises(DBAPIError, match="check constraint"):  # a person's record always has an end
        conn.execute(text(row.format(u="NULL")), {"t": A, "o": "person", "a": "x"})
    with db.scoped(B) as conn:
        assert conn.execute(text("SELECT count(*) FROM work_exceptions WHERE tenant_id=:t"), {"t": A}).scalar_one() == 0


def test_an_ended_subscription_ends_the_exceptions_from_before_it(bare, db, settings, admin_engine):
    ex = WorkExceptions(db, settings)
    ex.give(BOSS, A, WHY, day(28))
    ended_subscription(admin_engine, A, day(0))
    assert may(db, A) == "SUBSCRIPTION_ENDED"
    with db.scoped(A) as conn:
        assert work_exceptions.view(conn, A, subscriptions.advance(conn, A), client=False)["state"] == "replaced"
    ex.give(BOSS, A, "goes on until the new contract is signed", day(7))
    assert may(db, A) == "yes"


def test_a_client_of_before_works_on_after_the_upgrade_and_no_record_is_doubled(bare, db, settings, admin_engine):
    """Down and up again, twice. ``A`` never had a subscription, the one of ``B`` has ended: ``B`` was refused before and stays refused."""
    drop_m44_rows(admin_engine)
    forget(admin_engine)

    def records() -> list[tuple]:
        with admin_engine.connect() as conn:
            return [tuple(r) for r in conn.execute(text("SELECT step, origin, valid_until, reason, actor_id FROM work_exceptions WHERE tenant_id = :t"), {"t": A})]

    try:
        for _ in range(2):
            _alembic("downgrade", REV + "-1")
            with admin_engine.connect() as conn:
                assert conn.execute(text("SELECT to_regclass('work_exceptions'), (SELECT count(*) FROM privacy_rules WHERE table_name = 'work_exceptions')")).one() == (None, 0)
            with admin_engine.begin() as conn:
                conn.execute(text("SET LOCAL session_replication_role = replica"))
                conn.execute(text("DELETE FROM client_subscriptions WHERE tenant_id = :t"), {"t": B})
            ended_subscription(admin_engine, B, day(-1))
            _alembic("upgrade", REV)
            assert records() == [("given", "system", None, "existing client when the rule started", "system:migration-0124")]
            assert may(db, A) == "yes" and may(db, B) == "SUBSCRIPTION_ENDED"
            with admin_engine.connect() as conn:
                assert conn.execute(text("SELECT count(*) FROM work_exceptions WHERE tenant_id = :o"), {"o": OP}).scalar_one() == 0
                assert conn.execute(text("SELECT max(n) FROM (SELECT count(*) AS n FROM work_exceptions GROUP BY tenant_id) x")).scalar_one() == 1
                assert conn.execute(text("SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class WHERE relname IN ('work_exceptions', 'tenants',"
                                         " 'client_subscriptions', 'privacy_rules')")).scalar_one() is True
                assert conn.execute(text("SELECT rule FROM privacy_rules WHERE table_name = 'work_exceptions'")).scalar_one() == "KEEP"
        WorkExceptions(db, settings).withdraw(BOSS, A, "the client gets a subscription now")  # a person can end it as well
        assert may(db, A) == "SUBSCRIPTION_MISSING"
        with pytest.raises((RuntimeError, DBAPIError), match="WORK_EXCEPTIONS_PRESENT"):  # a decision of a person is not deleted
            _alembic("downgrade", REV + "-1")
        assert len(records()) == 2
    finally:
        forget(admin_engine)
        bootstrap.migrate(settings)
