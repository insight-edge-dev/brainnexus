"""Mission 45, O46: a request the API refuses is counted per person, client and quarter of an hour, and repeated ones warn."""

from __future__ import annotations

import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import access_refusals as AX
from brain_nexus.core import foreign_ids as FI
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.infra import bootstrap
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.m44_support import GUARDIAN, drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.wire import wire_errors

OP, A, B = "platform-operator", "m45x-alpha", "m45x-beta"
TOK = {k: secrets.token_urlsafe(32) for k in ("boss", "bot", "admin", "viewer", "other", "asker", "editor", "maker")}
TABLE = {
    TOK["boss"]: {"actor_id": "m45x-boss", "roles": ["platform_admin"], "tenant_id": OP, "human": True},
    TOK["bot"]: {"actor_id": "m45x-bot", "roles": ["platform_admin"], "tenant_id": OP},
    TOK["admin"]: {"actor_id": f"{A}-admin", "roles": ["tenant_admin"], "tenant_id": A, "human": True},
    TOK["viewer"]: {"actor_id": f"{A}-viewer", "roles": ["client_viewer"], "tenant_id": A, "human": True},
    TOK["asker"]: {"actor_id": f"{B}-asker", "roles": ["sandbox_approver"], "tenant_id": B, "human": True},
    TOK["editor"]: {"actor_id": f"{A}-editor", "roles": ["publisher", "brand_editor"], "tenant_id": A, "brand_id": f"{A}-one", "human": True},
    TOK["maker"]: {"actor_id": f"{A}-maker", "roles": ["sandbox_approver"], "tenant_id": A, "human": True},
    TOK["other"]: {"actor_id": f"{B}-admin", "roles": ["tenant_admin"], "tenant_id": B, "human": True},
}
U = "/sandbox/v1/clients"
LIST = "/sandbox/v1/guardian/refused-requests"


MINE: list[AX.Refusals] = []  # those the application made, to wait for what they look at away from the request
REAL_INIT = AX.Refusals.__init__


def looked() -> None:
    for x in MINE:
        x.looked()


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}"}


def clear(admin_engine) -> None:
    looked()
    with admin_engine.begin() as a:
        a.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("access_refusals", *GUARDIAN):
            a.execute(text(f"DELETE FROM {t}"))


@pytest.fixture(scope="module")
def c(db, settings, admin_engine, tmp_path_factory, _refusals_are_not_counted):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m45x-runs")))
    mp.setattr(AX.Refusals, "record", _refusals_are_not_counted)  # the real one
    mp.setattr(AX.Refusals, "not_found", AX.Refusals.really_not_found)
    MINE.clear()
    mp.setattr(AX.Refusals, "__init__", lambda self, *a: (REAL_INIT(self, *a), MINE.append(self)) and None)
    with inprocess.build_client(settings, db, TABLE) as client:
        for cid in (A, B):
            r = client.post("/sandbox/v1/platform/clients", headers=H("boss"), json={
                "tenant_id": cid, "display_name": "The same name", "brands": [{"brand_id": f"{cid}-one", "name": "Brand"}]})
            assert r.status_code == 201, r.text
        yield client
    mp.undo()
    clear(admin_engine)


@pytest.fixture(autouse=True)
def empty(c, admin_engine):
    clear(admin_engine)


def rows(admin_engine) -> list[tuple]:
    with admin_engine.connect() as a:
        return [tuple(r) for r in a.execute(text(
            "SELECT person_tenant, actor_id, aimed_client, sort, sum(refused)::int, max(last_route) FROM access_refusals GROUP BY 1, 2, 3, 4"
            " ORDER BY 2, 3, 4"))]


def test_a_refused_request_is_counted_and_answers_the_same(c, admin_engine):
    for _ in range(3):
        r = c.get(f"{U}/{B}", headers=H("admin"))
        assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
    assert c.get(f"{U}/{A}", headers=H("admin")).status_code == 200  # what is allowed leaves nothing
    assert c.get(f"{U}/{B}").status_code == 401  # nobody is known: that is the sign-in's record, not this one
    got = rows(admin_engine)
    assert got == [(A, f"{A}-admin", B, "outside", 3, "GET /sandbox/v1/clients/{tenant_id}")]


def test_invented_clients_make_one_row_and_a_missing_right_is_another_sort(c, admin_engine):
    for n in range(6):
        assert c.get(f"{U}/m45x-invented-{n}", headers=H("admin")).status_code == 403
    assert c.get("/sandbox/v1/platform/overview", headers=H("admin")).status_code == 403
    got = rows(admin_engine)
    assert [(r[2], r[4]) for r in got if r[3] == "outside"] == [("", 6)]
    assert [(r[2], r[4]) for r in got if r[3] == "power"] == [("", 1)]
    assert "invented" not in str(got)


REQ = "/sandbox/v1/content/requests"


@pytest.fixture(scope="module")
def foreign(c, db, settings, admin_engine):
    """A request for content of client B."""
    inprocess.seed_brand(settings, db, tenant_id=B, brand_id=f"{B}-two", property_id=f"{B}-place")
    r = c.post(REQ, headers={**H("asker"), "Idempotency-Key": secrets.token_hex(8)},
               json={"brand_id": f"{B}-two", "topic": "What a stop loss does", "format": "whatsapp"})
    assert r.status_code == 201, r.text
    yield r.json()["request_id"]
    with admin_engine.begin() as a:
        a.execute(text("SET LOCAL session_replication_role = replica"))
        a.execute(text("DELETE FROM client_content_requests WHERE tenant_id = :t"), {"t": B})


def test_an_id_of_another_client_is_counted_and_answered_like_one_that_does_not_exist(c, foreign, admin_engine):
    def answer(rid: str) -> tuple:
        r = c.post(f"{REQ}/{rid}/cancel", headers=H("editor"))
        body = {k: v for k, v in r.json().items() if k != "correlation_id"}
        return r.status_code, str(body).replace(rid, "<id>")

    nobodys = [answer(str(uuid.uuid4())) for _ in range(3)]
    looked()
    assert rows(admin_engine) == []  # an old link or a slip of the pen is nothing
    theirs = [answer(foreign) for _ in range(2)]
    looked()
    assert set(theirs) == set(nobodys) and theirs[0][0] == 404
    got = rows(admin_engine)
    assert got == [(A, f"{A}-editor", B, "outside", 2, "POST /sandbox/v1/content/requests/{request_id}/cancel")]
    assert foreign not in str(got)
    assert c.post(f"{REQ}/{foreign}/cancel", headers=H("boss")).status_code in (403, 404)
    looked()
    assert not [r for r in rows(admin_engine) if r[1] == "m45x-boss" and r[2] == B]  # every client is the platform's own


def test_a_client_or_brand_named_in_the_content_is_counted_for_that_client(c, admin_engine):
    r = c.post(REQ, headers={**H("maker"), "Idempotency-Key": secrets.token_hex(8)},
               json={"brand_id": f"{B}-one", "topic": "What a stop loss does", "format": "whatsapp"})
    assert r.status_code == 404, r.text
    r = c.post(f"/sandbox/v1/content-strategy/{uuid.uuid4()}/withdraw", headers=H("maker"), json={"tenant_id": B, "brand_id": f"{B}-one"})
    assert r.status_code in (403, 404), r.text
    looked()
    got = rows(admin_engine)
    assert {(r[1], r[2], r[3]) for r in got} == {(f"{A}-maker", B, "outside")} and sum(r[4] for r in got) == 2


def test_what_a_request_names():
    u = str(uuid.uuid4())
    uuids, words = FI.ids_of({"run_id": f"run:{u}"}, {"brand_id": "other-one", "q": "other-one"}, {"items": [{"asset_id": u.upper()}], "title": "x y"})
    assert uuids == [u] and "other-one" in words and "x y" not in words
    assert FI.client_in({"a": {"tenant_id": B}}) == B and FI.client_in({"client": "Not A Client"}) is None and FI.client_in(None) is None
    assert AX.named_client("/sandbox/v1/x", {}, {"tenant_id": B}) == B and AX.named_client(f"/clients/{A}", {}, {"tenant_id": B}) == A
    assert AX.sort_of(person(), "NOT_FOUND", B) == "outside" and AX.sort_of(person(), "NOT_FOUND", A) is None


def test_the_search_sees_only_ids_that_name_one_record_in_all_clients(db):
    with db.scoped(OP) as conn:
        got = {(r[0], r[1]) for r in conn.execute(text(FI.CATALOGUE))}
    assert {("client_content_requests", "request_id"), ("brands", "brand_id"), ("properties", "property_id")} <= got
    assert not [x for x in got if x[1] in ("tenant_id", "slug", "actor_id", "idempotency_key")]
    assert len(got) > 60
    FI.ForeignIds(db).owner(A, [B], [str(uuid.uuid4())], ["nobody-has-this"])  # every table can be asked


def test_only_the_platform_reads_them(c, db, admin_engine):
    assert c.get(f"{U}/{B}", headers=H("viewer")).status_code == 403
    out = c.get(LIST, headers=H("boss"))
    assert out.status_code == 200 and wire_errors(out.json()) == []
    it = next(x for x in out.json()["items"] if x["actor_id"] == f"{A}-viewer")
    assert (it["person_tenant"], it["aimed_client"], it["sort"], it["refused"]) == (A, B, "outside", 1)
    for who in ("admin", "other", "viewer"):
        assert c.get(LIST, headers=H(who)).status_code == 403
    for t in (A, B):
        with db.scoped(t) as conn:
            assert conn.execute(text("SELECT count(*) FROM access_refusals")).scalar() == 0


def person(n: str = "x") -> Principal:
    return Principal(actor_id=f"{A}-{n}", roles=frozenset({"tenant_admin"}), scope=Scope(tenant_id=A, brand_id=None, property_id=None), human=True)


def test_repeated_requests_for_data_of_others_warn_and_end(c, db, settings):
    ax, now = AX.Refusals(db, settings), datetime.now(timezone.utc)

    def alerts() -> list[tuple]:
        with db.scoped(OP) as conn:
            return [tuple(r) for r in conn.execute(text(
                "SELECT subject_id, severity, state, detail FROM guardian_alerts WHERE tenant_id=:t AND source=:s ORDER BY 1"),
                {"t": OP, "s": AX.SOURCE})]

    for i in range(AX.WARN - 1):
        assert ax.record(person(), "SCOPE_DENIED", "GET /x", B, now)
    for i in range(40):  # a page that asks for something this person has no right to is no attack
        assert ax.record(person("clerk"), "FORBIDDEN", "GET /y", None, now)
    assert ax.check(now) == 0 and alerts() == []
    assert ax.record(person(), "SCOPE_DENIED", "GET /x", B, now)
    assert ax.check(now) == 1
    who, severity, state, detail = alerts()[0]
    assert (who, severity, state) == (f"{A}-x", "warning", "open") and B in detail and f"{AX.WARN} requests" in detail
    for _ in range(AX.ACT):
        ax.record(person(), "SCOPE_DENIED", "GET /x", B, now)
    ax.check(now)
    assert alerts()[0][1] == "critical"
    assert ax.check(now + timedelta(hours=25)) == 0 and alerts()[0][2] == "resolved"


def test_the_count_is_exact_when_requests_come_together(c, db, settings, admin_engine):
    ax, now = AX.Refusals(db, settings), datetime.now(timezone.utc)
    with ThreadPoolExecutor(8) as pool:
        assert all(pool.map(lambda _i: ax.record(person("many"), "SCOPE_DENIED", "GET /x", B, now), range(40)))
    assert [r[4] for r in rows(admin_engine)] == [40]
    ax.record(person("many"), "SCOPE_DENIED", "GET /x", B, now + timedelta(minutes=15))
    with admin_engine.connect() as a:
        assert a.execute(text("SELECT count(*) FROM access_refusals")).scalar() == 2


def test_the_refusal_stands_when_it_cannot_be_counted(c, monkeypatch, admin_engine):
    monkeypatch.setattr(AX, "operator_tenant", lambda: (_ for _ in ()).throw(RuntimeError("no database")))
    r = c.get(f"{U}/{B}", headers=H("admin"))
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED" and rows(admin_engine) == []


def test_ordinary_refusals_of_the_work_are_not_counted():
    assert AX.sort_of(person(), "SECOND_PERSON_REQUIRED", None) is None
    assert AX.sort_of(person(), "PLATFORM_DISABLED", B) is None
    assert AX.sort_of(person(), "FORBIDDEN", B) == "outside" and AX.sort_of(person(), "FORBIDDEN", A) == "power"
    boss = Principal(actor_id="b", roles=frozenset({"platform_admin"}), scope=Scope(tenant_id=OP, brand_id=None, property_id=None), human=True)
    assert AX.sort_of(boss, "FORBIDDEN", B) == "power"  # a platform administrator may name any client


def test_the_database_keeps_the_count(c, db, settings, admin_engine):
    AX.Refusals(db, settings).record(person(), "SCOPE_DENIED", "GET /x", B)
    for sql in ("UPDATE access_refusals SET refused = 1", "UPDATE access_refusals SET actor_id = 'somebody'", "DELETE FROM access_refusals"):
        with pytest.raises(DBAPIError):
            with db.scoped(OP) as conn:
                conn.execute(text(sql))
    with pytest.raises(DBAPIError):
        with db.scoped(A) as conn:  # a client writes none for the platform
            conn.execute(text("INSERT INTO access_refusals (tenant_id, person_tenant, actor_id, aimed_client, sort, quarter, last_code, last_route)"
                              " VALUES (:t, 'a', 'b', '', 'power', to_timestamp(0), 'FORBIDDEN', 'x')"), {"t": OP})


def test_0085_down_and_up_and_a_refusal_while_records_exist(c, db, settings, admin_engine):
    drop_m44_rows(admin_engine)
    AX.Refusals(db, settings).record(person(), "SCOPE_DENIED", "GET /x", B)
    try:
        with pytest.raises(DBAPIError, match="ACCESS_REFUSALS_PRESENT"):
            _alembic("downgrade", "0084_channel_settings")
        with admin_engine.connect() as a:  # the refused way down changed nothing
            assert a.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE relname='access_refusals'")).scalar() is True
        drop_m44_rows(admin_engine)
        _alembic("downgrade", "0084_channel_settings")
        with admin_engine.connect() as a:
            assert a.execute(text("SELECT to_regclass('access_refusals')")).scalar() is None
            assert a.execute(text("SELECT count(*) FROM pg_proc WHERE proname='access_refusals_guard'")).scalar() == 0
        _alembic("upgrade", "0085_access_refusals")
        with admin_engine.connect() as a:
            assert a.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname='access_refusals'")).scalar() is True
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
