"""Mission 45 (T43, V4C24): another system of a client reads with a key and asks for content (throwaway database).

Off by default, the key in one answer only, one client and if wanted one brand, a limit that holds over every process, an end, and a
second client beside it all the time. A key ends with the role of the person who made it, and a wish of another system waits for a person."""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core.clients import ClientError
from brain_nexus.core.commercial.client_interface import FLAG, LEFT, ClientInterface, interface_on
from brain_nexus.sandbox.client_interface_router import (
    InterfaceAbout,
    InterfaceCalendar,
    InterfacePiece,
    InterfacePieces,
    InterfacePlanned,
    InterfaceResult,
    InterfaceResults,
    InterfaceScheduled,
    InterfaceWish,
)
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
RESULTS, CALENDAR, WISH = "/interface/v1/results", "/interface/v1/calendar", "/interface/v1/content-requests"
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
        conn.execute(text("SET LOCAL session_replication_role = replica"))  # none of it is ever deleted by the application
        for t in (A, B):
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": t})
            for table in ("interface_key_days", "interface_keys", "client_content_requests", "client_team_members", "client_notifications"):
                conn.execute(text(f"DELETE FROM {table} WHERE tenant_id=:t"), {"t": t})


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


# ---- the person who made a key, and what it is used for ------------------------------------------------------------------------------
def sql(admin_engine, tenant: str, q: str, **a):
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        r = conn.execute(text(q), {"t": tenant, **a})
        return r.mappings().all() if r.returns_rows else r.rowcount


def told(admin_engine, kind: str) -> int:
    return len(sql(admin_engine, A, "SELECT 1 FROM client_notifications WHERE tenant_id=:t AND kind=:k", k=kind))


ROSTER = ("INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, created_by, updated_by) VALUES (:t, :a, 'Example person', ARRAY['tenant_admin'],"
          " 'm45if', 'm45if') ON CONFLICT (tenant_id, actor_id) DO UPDATE SET roles=ARRAY['tenant_admin'], status='active', access_expires_at=NULL")


@pytest.mark.parametrize("change_", ["status='disabled'", "roles=ARRAY['publisher']", "access_expires_at=now() - interval '1 minute'"])
def test_a_key_ends_when_its_maker_leaves_or_loses_the_role(c, admin_engine, change_):
    sql(admin_engine, A, ROSTER, a=f"{A}-admin")
    key = make(c)["key"]
    ok(c.get(ABOUT, headers=K(key)))
    sql(admin_engine, A, f"UPDATE client_team_members SET {change_} WHERE tenant_id=:t")
    no(c.get(ABOUT, headers=K(key)), 401, "KEY_INVALID")
    assert [x["revoked_by"] for x in sql(admin_engine, A, "SELECT revoked_by FROM interface_keys WHERE tenant_id=:t")] == [LEFT]
    assert told(admin_engine, "interface.key_ended") == 1
    sql(admin_engine, A, ROSTER, a=f"{A}-admin")  # back again: the key is not
    no(c.get(ABOUT, headers=K(key)), 401, "KEY_INVALID")
    assert ok(c.get(KEYS, headers=H(f"{A}:admin")))["items"][0]["state"] == "maker_left"
    ok(c.get(ABOUT, headers=K(make(c)["key"])))


def test_a_key_ends_with_the_membership_behind_the_sign_in(c, db, settings, admin_engine):
    key = make(c)["key"]
    uid = sql(admin_engine, A, "INSERT INTO users (issuer, subject) VALUES ('https://example.test', :s) RETURNING user_id", s=uuid.uuid4().hex)[0]["user_id"]
    try:
        sql(admin_engine, A, "INSERT INTO tenant_memberships (user_id, tenant_id, actor_id, roles, kind, created_by) VALUES (:u, :t, :a, ARRAY['tenant_admin'], 'internal', 'x')",
            u=uid, a=f"{A}-admin")
        ok(c.get(ABOUT, headers=K(key)))
        sql(admin_engine, A, "UPDATE tenant_memberships SET active=false, revoked_at=now(), revoked_by='x' WHERE tenant_id=:t AND user_id=:u", u=uid)
        with db.scoped(A) as conn:  # the pass of the worker, not a request, finds it
            assert ClientInterface(db, settings).settle(conn, A) == 1 and ClientInterface(db, settings).settle(conn, A) == 0
        no(c.get(ABOUT, headers=K(key)), 401, "KEY_INVALID")
    finally:
        sql(admin_engine, A, "DELETE FROM tenant_memberships WHERE tenant_id=:t AND user_id=:u", u=uid)
        sql(admin_engine, A, "DELETE FROM users WHERE user_id=:u", u=uid)


def test_the_end_of_a_key_is_told_once_per_step(c, db, settings, admin_engine):
    make(c)
    own = ClientInterface(db, settings)

    def remind() -> int:
        with db.scoped(A) as conn:
            return own.remind(conn, A)

    assert remind() == 0
    for days, new in ((12, 1), (12, 0), (2, 1), (2, 0)):
        change(admin_engine, A, f"created_at=now() - interval '80 days', expires_at=now() + interval '{days} days'")
        assert remind() == new, days
    assert told(admin_engine, "interface.key_ends_soon") == 2
    x = ok(c.get(KEYS, headers=H(f"{A}:admin")))["items"][0]
    assert x["ends_soon"] is True and x["state"] == "works"


def test_the_use_of_a_key_is_counted_per_day(c, admin_engine):
    key = make(c, per_minute=2)["key"]
    change(admin_engine, A, "minute=now() + interval '10 minutes', used_in_minute=0")
    assert [c.get(ABOUT, headers=K(key)).status_code for _ in range(3)] == [200, 200, 429]
    x = ok(c.get(KEYS, headers=H(f"{A}:admin")))["items"][0]
    assert [(u["asked"], u["refused"]) for u in x["used"]] == [(3, 1)] and x["used"][0]["day"] == datetime.now(timezone.utc).date().isoformat()
    assert make(c, name="Another")["items"][0]["used"] == []


def test_a_key_opens_only_what_it_was_made_for(c):
    may = {"pieces": (PIECES, {}), "results": (RESULTS, {}), "calendar": (CALENDAR, {"from": "2026-12-01", "to": "2026-12-31"})}
    for one in may:
        key = make(c, name=f"Only {one}", may=[one])["key"]
        assert ok(c.get(ABOUT, headers=K(key)))["reads"] == [one]
        for other, (url, q) in may.items():
            r = c.get(url, headers=K(key), params=q)
            assert r.status_code == (200 if other == one else 403), (one, other, r.text[:200])
        no(c.post(WISH, headers={**K(key), "Idempotency-Key": "a"}, json={"brand_id": f"{A}-one", "topic": "A topic", "format": "static"}), 403, "NOT_FOR_THIS_KEY")
    assert make(c)["items"][0]["may"] == ["pieces"]  # nothing more without a choice
    for wrong in ([], ["everything"], ["publish"]):
        assert c.post(KEYS, headers=H(f"{A}:admin"), json={"name": "Example shop", "may": wrong}).status_code == 422, wrong


# ---- results, the calendar, and a wish ---------------------------------------------------------------------------------------------
def test_results_are_the_stored_ones_and_unknown_is_not_zero(c, admin_engine):
    key, one = make(c, may=["results"])["key"], make(c, name="Brand two", may=["results"], brand_id=f"{A}-two")["key"]
    job, acc = str(uuid.uuid4()), f"m45if-{uuid.uuid4().hex[:8]}"
    sql(admin_engine, A, "INSERT INTO social_accounts (account_id, tenant_id, brand_id, platform, handle, display_name, created_by) VALUES (:a, :t, :b, 'whatsapp', :a, :a, 'x')",
        a=acc, b=f"{A}-one")
    sql(admin_engine, A, "INSERT INTO publication_jobs (job_id, tenant_id, brand_id, platform, account_id, idempotency_key, billable_key, request_sha256, asset_sha256,"
        " content_version, format, content, state, platform_ref, receipt, automated, synthetic, created_by) VALUES (CAST(:j AS uuid), :t, :b, 'whatsapp', :a, :j, :h, :h, :h, 1,"
        " 'channel_update', CAST(:c AS jsonb), 'PUBLISHED', 'ref', CAST(:r AS jsonb), false, true, 'x')", j=job, b=f"{A}-one", a=acc, h=uuid.uuid4().hex * 2,
        c=json.dumps({"title": "Example", "text": "the words of the piece"}), r=json.dumps({"synthetic": True, "observed_at": "2026-11-01T09:00:00Z"}))
    try:
        seen = ok(c.get(RESULTS, headers=K(key)))
        assert [(x["publication_id"], x["state"], x["practice"], x["visits"], x["results"]) for x in seen["items"]] == [(job, "no_figures", True, None, None)]
        assert seen["days"] == 30 and set(seen["items"][0]["metrics"].values()) == {None} and seen["items"][0]["period_end"] == "2026-11-30"
        assert ok(c.get(RESULTS, headers=K(key), params={"days": 7}))["items"][0]["period_end"] == "2026-11-07"
        assert not [w for w in ("the words of the piece", acc, "ref", "cost") if w in json.dumps(seen)]
        assert ok(c.get(RESULTS, headers=K(one)))["items"] == []
        assert ok(c.get(RESULTS, headers=K(make(c, who=f"{B}:admin", may=["results"])["key"])))["items"] == []
        assert c.get(RESULTS, headers=K(key), params={"days": 14}).status_code == 422
    finally:
        sql(admin_engine, A, "DELETE FROM publication_jobs WHERE job_id=CAST(:j AS uuid)", j=job)
        sql(admin_engine, A, "DELETE FROM social_accounts WHERE account_id=:a", a=acc)


def test_the_calendar_shows_plans_and_times_of_these_days_only(c, admin_engine):
    key = make(c, may=["calendar"])["key"]
    for n, (day, status) in enumerate((("2026-12-03", "PLANNED"), ("2026-12-04", "CANCELLED"), ("2027-01-05", "PLANNED"))):
        sql(admin_engine, A, "INSERT INTO content_calendar_entries (entry_id, tenant_id, brand_id, channel_id, platform, planned_date, slot_local, timezone, topic, topic_key,"
            " category, format, priority, status, source, created_by) VALUES (:e, :t, :b, 'x', 'whatsapp', CAST(:d AS date), '09:30', 'UTC', :o, :o, 'education', 'note', 3, :s,"
            " 'manual', 'a-person')", e=uuid.uuid4(), b=f"{A}-one", d=day, s=status, o=f"Topic {n}")
    sql(admin_engine, A, "UPDATE content_index SET scheduled_at='2026-12-10T08:00:00Z' WHERE tenant_id=:t AND content_id=:c", c=ID[1])
    q = {"from": "2026-12-01", "to": "2026-12-31"}
    try:
        seen = ok(c.get(CALENDAR, headers=K(key), params=q))
        assert [(x["topic"], x["planned_date"], x["slot_local"], x["status"]) for x in seen["planned"]] == [("Topic 0", "2026-12-03", "09:30", "planned")]
        assert [(x["piece_id"], x["brand_id"]) for x in seen["scheduled"]] == [(ID[1], f"{A}-two")] and (seen["from"], seen["to"]) == ("2026-12-01", "2026-12-31")
        assert "a-person" not in json.dumps(seen)
        two = ok(c.get(CALENDAR, headers=K(make(c, name="Brand two", may=["calendar"], brand_id=f"{A}-two")["key"]), params=q))
        assert two["planned"] == [] and len(two["scheduled"]) == 1
        for wrong in ({"from": "2026-12-31", "to": "2026-12-01"}, {"from": "2026-01-01", "to": "2026-12-31"}, {"from": "2026-12-01"}, {"from": "x", "to": "y"}):
            no(c.get(CALENDAR, headers=K(key), params=wrong), 422, "VALIDATION_FAILED")
    finally:
        sql(admin_engine, A, "DELETE FROM content_calendar_entries WHERE tenant_id=:t")
        sql(admin_engine, A, "UPDATE content_index SET scheduled_at=NULL WHERE tenant_id=:t")


def test_another_system_asks_and_a_person_answers(c, admin_engine):
    key, other = make(c, may=["pieces", "ask"])["key"], make(c, name="Another system", may=["ask"], brand_id=f"{A}-two")["key"]
    want = {"brand_id": f"{A}-one", "topic": "How a stop order works", "details": "For people who start.", "format": "static", "language": "en"}

    def ask(body, idem="order-1", k=key):
        return c.post(WISH, headers={**K(k), "Idempotency-Key": idem}, json=body)

    made = ok(ask(want), 201)
    assert (made["state"], made["piece_id"], made["brand_id"]) == ("waiting", None, f"{A}-one")
    assert ok(ask(want)) == made  # asked twice, one wish
    no(ask({**want, "topic": "Something else"}), 409, "IDEMPOTENCY_CONFLICT")
    rows = sql(admin_engine, A, "SELECT requested_by, requested_human, state FROM client_content_requests WHERE tenant_id=:t")
    assert [dict(r) for r in rows] == [{"requested_by": "Example shop (another system)", "requested_human": False, "state": "SUBMITTED"}]
    # it waits where the wish of a person waits, and nothing was started by it
    listed = ok(c.get("/sandbox/v1/content/requests", headers=H(f"{A}:author")))["items"]
    assert [x["request_id"] for x in listed] == [made["request_id"]] and sql(admin_engine, A, "SELECT 1 FROM brain_executions WHERE tenant_id=:t") == []
    # only the key that asked sees it; the brand of a key holds; no person's rights come with it
    no(c.get(f"{WISH}/{made['request_id']}", headers=K(other)), 404, "NOT_FOUND")
    no(ask(want, k=other), 404, "NOT_FOUND")
    assert ok(ask({**want, "brand_id": None}, k=other), 201)["brand_id"] == f"{A}-two"
    no(ask({**want, "brand_id": None}, idem="order-2"), 422, "BRAND_REQUIRED")
    no(ask({**want, "brand_id": f"{B}-one"}, idem="order-3"), 404, "NOT_FOUND")
    no(c.post(WISH, headers=K(key), json=want), 400, "IDEMPOTENCY_KEY_REQUIRED")
    no(ask({**want, "wanted_by": (date.today() - timedelta(days=3)).isoformat()}, idem="order-4"), 422, "VALIDATION_FAILED")
    for wrong in ({"format": "poster"}, {"approve": True}, {"publish_at": "2026-12-30"}, {"topic": "x"}):
        no(ask({**want, **wrong}, idem="order-5"), 422, "VALIDATION_FAILED")
    ok(c.post(f"/sandbox/v1/content/requests/{made['request_id']}/decline", headers=H(f"{A}:author"), json={"reason": "We have one already."}))
    after = ok(c.get(f"{WISH}/{made['request_id']}", headers=K(key)))
    assert (after["state"], after["reason"]) == ("declined", "We have one already.") and f"{A}-author" not in json.dumps(after)


def test_the_wishes_of_a_system_do_not_pile_up(c, monkeypatch):
    from brain_nexus.core.commercial import client_interface

    monkeypatch.setattr(client_interface, "MAX_OPEN_WISHES", 2)
    key = make(c, may=["ask"], brand_id=f"{A}-one")["key"]
    codes = [c.post(WISH, headers={**K(key), "Idempotency-Key": f"n-{n}"}, json={"topic": f"Topic {n}", "format": "static"}).status_code for n in range(3)]
    assert codes == [201, 201, 409]


def test_version_1_keeps_what_it_promised():
    """Systems nobody here controls read this: a name that goes or changes needs a version 2 beside it."""
    assert set(InterfacePieces.model_fields) == {"schema_version", "items", "more", "complete", "next_cursor"}
    assert set(InterfacePiece.model_fields) >= {"piece_id", "brand_id", "platform", "format", "title", "language", "status", "archived", "approved_for_publication",
                                                "test_material", "created_at", "updated_at", "scheduled_at"}
    assert set(InterfaceAbout.model_fields) >= {"schema_version", "client_id", "brand_id", "key_name", "expires_at", "per_minute", "left_in_this_minute", "reads",
                                                "may_ask_for_content"}
    assert set(InterfaceResults.model_fields) >= {"schema_version", "days", "items", "complete"}
    assert set(InterfaceResult.model_fields) >= {"publication_id", "brand_id", "platform", "format", "title", "published_at", "period_start", "period_end", "state",
                                                 "practice", "metrics", "visits", "results"}
    assert {f.alias or n for n, f in InterfaceCalendar.model_fields.items()} >= {"schema_version", "from", "to", "planned", "scheduled", "complete"}
    assert set(InterfacePlanned.model_fields) >= {"entry_id", "brand_id", "platform", "planned_date", "slot_local", "timezone", "topic", "format", "status"}
    assert set(InterfaceScheduled.model_fields) >= {"piece_id", "brand_id", "platform", "format", "title", "status", "scheduled_at"}
    assert set(InterfaceWish.model_fields) >= {"schema_version", "request_id", "brand_id", "topic", "format", "state", "reason", "piece_id", "asked_at", "decided_at"}
