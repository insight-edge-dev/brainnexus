"""Mission 45 (T43, V4C24, first part): another system of a client reads the list of the client's pieces with a key (throwaway database).

Off by default, the key in one answer only, one client and if wanted one brand, a limit that holds over every process, an end, and a
second client beside it all the time."""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core.clients import ClientError
from brain_nexus.core.commercial.client_interface import FLAG, ClientInterface, interface_on
from brain_nexus.sandbox.client_interface_router import InterfaceAbout, InterfacePiece, InterfacePieces
from brain_nexus.scenarios import inprocess

OP, A, B = "platform-operator", "m45ifa", "m45ifb"
TOK = {k: secrets.token_urlsafe(32) for k in ("padmin", *(f"{t}:{w}" for t in (A, B) for w in ("admin", "author", "viewer", "robot")))}
TABLE: dict[str, dict] = {TOK["padmin"]: {"actor_id": "m45if-padmin", "roles": ["platform_admin"], "tenant_id": OP, "human": True}}
for _t in (A, B):
    TABLE[TOK[f"{_t}:admin"]] = {"actor_id": f"{_t}-admin", "roles": ["tenant_admin"], "tenant_id": _t, "human": True}
    TABLE[TOK[f"{_t}:robot"]] = {"actor_id": f"{_t}-robot", "roles": ["tenant_admin"], "tenant_id": _t}
    TABLE[TOK[f"{_t}:author"]] = {"actor_id": f"{_t}-author", "roles": ["brand_editor", "publisher"], "tenant_id": _t, "human": True, "brand_id": f"{_t}-one"}
    TABLE[TOK[f"{_t}:viewer"]] = {"actor_id": f"{_t}-viewer", "roles": ["client_viewer"], "tenant_id": _t, "human": True, "brand_id": f"{_t}-one"}
KEYS, ABOUT, PIECES = "/sandbox/v1/my-data/keys", "/interface/v1/about", "/interface/v1/pieces"
ID = [f"pr-00000000-0000-4000-8000-{n:012d}" for n in range(4)]  # three pieces of A and one of B
T0 = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m45if-{uuid.uuid4()}"}


def K(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:500]}"
    return r.json()


def no(r, status: int, code: str):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:500]
    return r


@pytest.fixture(scope="module")
def c(db, settings, admin_engine):
    with inprocess.build_client(settings, db, TABLE) as client:
        have = {x["tenant_id"] for x in ok(client.get("/sandbox/v1/platform/clients", headers=H("padmin")))["items"]}
        if A not in have:
            ok(client.put("/sandbox/v1/platform/plans", headers=H("padmin"), json={"plan_id": "m45if-plan", "name": "Example plan", "limits": {
                "max_brands": 3, "max_accounts": 2, "max_automations": 1, "max_concurrent_runs": 1}, "expected_version": None}))
            for t in (A, B):
                made = ok(client.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
                    "tenant_id": t, "display_name": f"{t} (synthetic)", "plan_id": "m45if-plan",
                    "brands": [{"brand_id": f"{t}-one", "name": "One"}, {"brand_id": f"{t}-two", "name": "Two"}]}), 201)
                ok(client.post(f"/sandbox/v1/platform/clients/{t}/status", headers=H("padmin"), json={
                    "status": "active", "reason": "onboarded", "expected_version": made["version"]}))
        with admin_engine.begin() as conn:  # what the index would hold for three pieces of A and one of B
            for n, (t, b) in enumerate(((A, "one"), (A, "two"), (A, "one"), (B, "one"))):
                conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": t})
                conn.execute(text(
                    "INSERT INTO content_index (tenant_id, content_id, brand_id, status, platform, format, title, topic, origin, release, providers, created_at,"
                    " updated_at, indexed_at) VALUES (:t, :c, :b, 'draft', 'instagram', 'static', :c, 'a private thought', 'TEST_FIXTURE', 'NOT_APPROVED',"
                    " ARRAY['openai'], :at, :at, :ix) ON CONFLICT DO NOTHING"),
                    {"t": t, "c": ID[n], "b": f"{t}-{b}", "at": T0 - timedelta(days=n), "ix": T0 + timedelta(minutes=n)})
        yield client


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    monkeypatch.setenv(FLAG, "1")


@pytest.fixture(autouse=True)
def no_key_left(c, admin_engine):
    yield
    with admin_engine.begin() as conn:
        for t in (A, B):
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": t})
            conn.execute(text("DELETE FROM interface_keys WHERE tenant_id=:t"), {"t": t})


def make(c, who=f"{A}:admin", **over) -> dict:
    return ok(c.post(KEYS, headers=H(who), json={"name": "Example shop", **over}), 201)


def change(admin_engine, tenant: str, what: str) -> None:
    """Time passes: the only way a test can make a key old."""
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        assert conn.execute(text(f"UPDATE interface_keys SET {what} WHERE tenant_id=:t"), {"t": tenant}).rowcount == 1


def test_it_is_off_until_the_operator_switches_it_on(c, monkeypatch):
    key = make(c)["key"]
    for value in (None, "", "0", "true"):
        monkeypatch.delenv(FLAG) if value is None else monkeypatch.setenv(FLAG, value)
        assert interface_on() is False
        assert ok(c.get(KEYS, headers=H(f"{A}:admin")))["on"] is False
        no(c.post(KEYS, headers=H(f"{A}:admin"), json={"name": "Example shop"}), 409, "INTERFACE_OFF")
        no(c.get(PIECES, headers=K(key)), 403, "INTERFACE_OFF")
        monkeypatch.setenv(FLAG, "1")
    monkeypatch.delenv(FLAG)
    kid = ok(c.get(KEYS, headers=H(f"{A}:admin")))["items"][0]["key_id"]
    assert ok(c.post(f"{KEYS}/{kid}/withdraw", headers=H(f"{A}:admin")))["items"][0]["state"] == "withdrawn"  # taking away always works


def test_only_the_administrator_of_the_client_makes_and_withdraws_keys(c):
    kid = make(c)["items"][0]["key_id"]
    for who, code in ((f"{A}:author", "CLIENT_ADMIN_REQUIRED"), (f"{A}:viewer", "CLIENT_ADMIN_REQUIRED"), (f"{A}:robot", "CLIENT_ADMIN_REQUIRED"), ("padmin", "CLIENT_ONLY")):
        no(c.get(KEYS, headers=H(who)), 403, code)
        no(c.post(KEYS, headers=H(who), json={"name": "Example shop"}), 403, code)
        no(c.post(f"{KEYS}/{kid}/withdraw", headers=H(who)), 403, code)
    assert c.get(KEYS).status_code == 401
    assert ok(c.get(KEYS, headers=H(f"{B}:admin")))["items"] == []
    no(c.post(f"{KEYS}/{kid}/withdraw", headers=H(f"{B}:admin")), 404, "NOT_FOUND")
    no(c.post(KEYS, headers=H(f"{A}:admin"), json={"name": "Example shop", "brand_id": f"{B}-one"}), 404, "NOT_FOUND")
    for wrong in ({"name": "x"}, {"per_minute": 121}, {"per_minute": 0}, {"days": 367}, {"tenant_id": B}):
        assert c.post(KEYS, headers=H(f"{A}:admin"), json={"name": "Example shop", **wrong}).status_code == 422, wrong


def test_the_key_is_in_one_answer_and_only_its_hash_is_stored(c, admin_engine):
    made = make(c)
    key = made["key"]
    assert key.startswith(f"bnk.{A}.") and key not in c.get(KEYS, headers=H(f"{A}:admin")).text
    with admin_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": A})
        rows = conn.execute(text("SELECT row_to_json(k)::text FROM interface_keys k WHERE tenant_id=:t"), {"t": A}).scalars().all()
        audit = " ".join(conn.execute(text("SELECT event::text FROM audit_log WHERE event::text LIKE '%interface.key_made%'")).scalars())
    assert len(rows) == 1 and key not in rows[0] and hashlib.sha256(key.encode()).hexdigest() in rows[0]
    assert "Example shop" in audit and key not in audit and hashlib.sha256(key.encode()).hexdigest() not in audit


def test_a_key_reads_its_own_client_and_nothing_else(c):
    key, one = make(c)["key"], make(c, name="Only one brand", brand_id=f"{A}-one")["key"]
    seen = ok(c.get(PIECES, headers=K(key)))
    assert [x["piece_id"] for x in seen["items"]] == ID[:3] and seen["more"] is False and seen["complete"] is True
    assert {x["brand_id"] for x in ok(c.get(PIECES, headers=K(one)))["items"]} == {f"{A}-one"}
    text_ = json.dumps(seen)
    assert not [w for w in (B, "private thought", "openai", "provider", "cost", "actor") if w in text_.lower()]
    assert all(x["test_material"] and not x["approved_for_publication"] for x in seen["items"])
    # it is no sign-in: everything else refuses it, and nothing can be written with it
    for url in ("/sandbox/v1/content/items", KEYS, "/sandbox/v1/my-plan", "/sandbox/v1/platform/clients"):
        assert c.get(url, headers=K(key)).status_code == 401, url
    assert c.post(PIECES, headers=K(key), json={}).status_code == 405
    # and a sign-in is no key
    no(c.get(PIECES, headers=H(f"{A}:admin")), 401, "KEY_INVALID")


def test_a_system_that_keeps_the_cursor_gets_each_later_change_once(c, admin_engine):
    key = make(c)["key"]
    got, cursor = [], None
    for _ in range(3):
        page = ok(c.get(PIECES, headers=K(key), params={"limit": 1, **({"cursor": cursor} if cursor else {})}))
        got += [x["piece_id"] for x in page["items"]]
        cursor = page["next_cursor"]
    assert got == ID[:3] and page["more"] is False
    empty = ok(c.get(PIECES, headers=K(key), params={"cursor": cursor}))
    assert empty["items"] == [] and empty["next_cursor"] == cursor
    with admin_engine.begin() as conn:  # the index learns of a change whose own time is older than what was read
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": A})
        conn.execute(text("UPDATE content_index SET status='approved', indexed_at=:at WHERE tenant_id=:t AND content_id=:c"), {"t": A, "c": ID[2], "at": T0 + timedelta(hours=1)})
    assert [(x["piece_id"], x["status"]) for x in ok(c.get(PIECES, headers=K(key), params={"cursor": cursor}))["items"]] == [(ID[2], "approved")]
    assert [x["piece_id"] for x in ok(c.get(PIECES, headers=K(key), params={"changed_since": T0.isoformat()}))["items"]] == ID[:1]
    for wrong in ({"cursor": "abc"}, {"changed_since": "2026-12-01T09:00:00"}, {"limit": 101}, {"limit": 0}):
        no(c.get(PIECES, headers=K(key), params=wrong), 422, "VALIDATION_FAILED")  # one shape of refusal on every address


def test_the_limit_per_minute_holds_over_every_process(c, db, settings, admin_engine):
    key = make(c, per_minute=4)["key"]
    change(admin_engine, A, "minute=now() + interval '10 minutes', used_in_minute=0")  # one minute that does not end during the test

    def ask(_n: int) -> int:
        try:
            ClientInterface(db, settings).enter(f"Bearer {key}")  # each its own, as in another process
            return 200
        except ClientError as e:
            return e.status

    with ThreadPoolExecutor(5) as pool:
        assert sorted(pool.map(ask, range(9))) == [200] * 4 + [429] * 5
    r = no(c.get(PIECES, headers=K(key)), 429, "RATE_LIMITED")
    assert 1 <= int(r.headers["Retry-After"]) <= 60 and r.json()["retryable"] is True
    change(admin_engine, A, "minute=now() - interval '2 minutes'")
    assert ok(c.get(ABOUT, headers=K(key)))["left_in_this_minute"] == 3


def test_a_key_ends_and_a_stopped_client_reads_nothing(c, admin_engine):
    made = make(c)
    key = made["key"]
    ok(c.get(ABOUT, headers=K(key)))
    ok(c.post(f"{KEYS}/{made['items'][0]['key_id']}/withdraw", headers=H(f"{A}:admin")))
    no(c.get(ABOUT, headers=K(key)), 401, "KEY_INVALID")
    no(c.post(f"{KEYS}/{made['items'][0]['key_id']}/withdraw", headers=H(f"{A}:admin")), 404, "NOT_FOUND")
    late = make(c, who=f"{B}:admin", days=1)["key"]
    change(admin_engine, B, "created_at=created_at - interval '2 days', expires_at=expires_at - interval '2 days'")
    no(c.get(ABOUT, headers=K(late)), 401, "KEY_INVALID")
    assert ok(c.get(KEYS, headers=H(f"{B}:admin")))["items"][0]["state"] == "ended"
    for wrong in ("", "Bearer", f"Bearer {late}x", f"Bearer bnk.{A}.{late.split('.')[2]}", f"Bearer bnk.{B}.{secrets.token_urlsafe(32)}"):
        no(c.get(ABOUT, headers={"Authorization": wrong}), 401, "KEY_INVALID")
    good = make(c, who=f"{B}:admin")["key"]
    v = ok(c.get(f"/sandbox/v1/clients/{B}", headers=H("padmin")))["version"]
    after = ok(c.post(f"/sandbox/v1/platform/clients/{B}/status", headers=H("padmin"), json={"status": "suspended", "reason": "a pause", "expected_version": v}))
    try:
        no(c.get(PIECES, headers=K(good)), 403, "CLIENT_SUSPENDED")
    finally:
        ok(c.post(f"/sandbox/v1/platform/clients/{B}/status", headers=H("padmin"), json={"status": "active", "reason": "goes on", "expected_version": after["version"]}))


def test_at_most_five_keys_work_at_once(c):
    made = [make(c, name=f"System {n}") for n in range(5)]
    no(c.post(KEYS, headers=H(f"{A}:admin"), json={"name": "One more"}), 409, "TOO_MANY_KEYS")
    ok(c.post(f"{KEYS}/{made[-1]['items'][0]['key_id']}/withdraw", headers=H(f"{A}:admin")))
    make(c, name="One more")


def test_version_1_keeps_what_it_promised():
    """Systems nobody here controls read this: a name that goes or changes needs a version 2 beside it."""
    assert set(InterfacePieces.model_fields) == {"schema_version", "items", "more", "complete", "next_cursor"}
    assert set(InterfacePiece.model_fields) >= {"piece_id", "brand_id", "platform", "format", "title", "language", "status", "archived", "approved_for_publication",
                                                "test_material", "created_at", "updated_at", "scheduled_at"}
    assert set(InterfaceAbout.model_fields) >= {"schema_version", "client_id", "brand_id", "key_name", "expires_at", "per_minute", "left_in_this_minute", "reads"}
