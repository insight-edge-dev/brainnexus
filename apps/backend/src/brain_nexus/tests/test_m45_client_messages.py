"""Mission 45 (T43, V4C24): signed messages to another system when pieces changed (throwaway database).

The other system is a stand-in on this computer: a real small web server that checks the signature over the bytes it received. The guard for
outside addresses is the real one; only its last step, the connection to the public address it settled on, ends at the stand-in. Nothing
here reaches the internet."""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import secrets
import threading
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from sqlalchemy import text

from brain_nexus.connectors.egress import EgressFetcher, RawResponse, db_kill_switch
from brain_nexus.core.clients import ClientError
from brain_nexus.core.commercial import client_messages as CM
from brain_nexus.core.commercial.client_messages import ClientMessages, checked_address, messages_on, signing_key, start_interface_loop
from brain_nexus.scenarios import inprocess

OP, A, B = "platform-operator", "m45msa", "m45msb"
TOK = {k: secrets.token_urlsafe(32) for k in ("padmin", "bot", *(f"{t}:{w}" for t in (A, B) for w in ("admin", "author")))}
TABLE: dict[str, dict] = {TOK["padmin"]: {"actor_id": "m45ms-padmin", "roles": ["platform_admin"], "tenant_id": OP, "human": True},
                          TOK["bot"]: {"actor_id": "m45ms-bot", "roles": ["platform_admin"], "tenant_id": OP}}
for _t in (A, B):
    TABLE[TOK[f"{_t}:admin"]] = {"actor_id": f"{_t}-admin", "roles": ["tenant_admin"], "tenant_id": _t, "human": True}
    TABLE[TOK[f"{_t}:author"]] = {"actor_id": f"{_t}-author", "roles": ["brand_editor", "publisher"], "tenant_id": _t, "human": True, "brand_id": f"{_t}-one"}
MINE, DESK = "/sandbox/v1/my-data/messages", "/sandbox/v1/platform/commercial/messages"
SHOP, PUBLIC = "https://hooks.example.com/pieces", "93.184.216.34"
ON = {"BN_CLIENT_INTERFACE": "1", "BN_CLIENT_MESSAGES": "1", "BN_CLIENT_MESSAGES_KEY": "an-example-key-for-this-test-only-0123456789", "BN_CONNECTOR_EGRESS_ENABLED": "1"}
YES = {"outcome": "allow", "person_name": "Example Person", "reason": "This is their own shop."}


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m45ms-{uuid.uuid4()}"}


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:500]}"
    return r.json()


def no(r, status: int, code: str):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:500]


class StandIn:
    """The other system. ``answer``: status, content type and headers of what it says next."""

    def __init__(self):
        self.got, self.answer, own = [], (200, "application/json", {}), self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                own.got.append({"path": self.path, "headers": dict(self.headers), "body": self.rfile.read(int(self.headers["Content-Length"]))})
                status, ctype, more = own.answer
                self.send_response(status)
                for k, v in {"Content-Type": ctype, "Content-Length": "2", **more}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def request(self, *, scheme, ip, port, host, path, headers, method="GET", body=None, **_limits) -> RawResponse:
        assert (scheme, ip, port, method) == ("https", PUBLIC, 443, "POST")  # what the guard settled on
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            c.request(method, path, body=body, headers=dict(headers))
            r = c.getresponse()
            return RawResponse(r.status, {k.lower(): v for k, v in r.getheaders()}, r.read())
        finally:
            c.close()


@pytest.fixture
def shop():
    s = StandIn()
    yield s
    s.server.shutdown()
    s.server.server_close()


@pytest.fixture
def own(db, settings, shop):
    """The sender with the stand-in behind the guard; ``own.leads_to``: where the name leads."""
    m = ClientMessages(db, settings, lambda host: EgressFetcher({CM.CONNECTOR: CM._policy(host)}, transport=shop, resolver=lambda h, p: m.leads_to, kill_switch=db_kill_switch(db)))
    m.leads_to = [PUBLIC]
    return m


@pytest.fixture(scope="module")
def c(db, settings):
    with inprocess.build_client(settings, db, TABLE) as client:
        ok(client.put("/sandbox/v1/platform/plans", headers=H("padmin"), json={"plan_id": "m45ms-plan", "name": "Example plan", "limits": {
            "max_brands": 3, "max_accounts": 2, "max_automations": 1, "max_concurrent_runs": 1}, "expected_version": None}))
        for t in (A, B):
            made = ok(client.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
                "tenant_id": t, "display_name": f"{t} (synthetic)", "plan_id": "m45ms-plan", "brands": [{"brand_id": f"{t}-one", "name": "One"}, {"brand_id": f"{t}-two", "name": "Two"}]}), 201)
            ok(client.post(f"/sandbox/v1/platform/clients/{t}/status", headers=H("padmin"), json={"status": "active", "reason": "onboarded", "expected_version": made["version"]}))
        yield client


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    for k, v in ON.items():
        monkeypatch.setenv(k, v)


def sql(admin_engine, tenant: str, q: str, **a):
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": tenant})
        r = conn.execute(text(q), {"t": tenant, **a})
        return [dict(x) for x in r.mappings()] if r.returns_rows else r.rowcount


@pytest.fixture(autouse=True)
def nothing_left(c, admin_engine):
    yield
    for t in (A, B):
        for table in ("interface_messages", "interface_targets", "interface_key_days", "interface_keys", "content_index", "client_notifications"):
            sql(admin_engine, t, f"DELETE FROM {table} WHERE tenant_id=:t")


def change(admin_engine, n: int, *, tenant=A, brand="one") -> str:
    """The index learns that a piece changed."""
    cid = f"pr-00000000-0000-4000-9000-{n:012d}"
    sql(admin_engine, tenant, "INSERT INTO content_index (tenant_id, content_id, brand_id, status, platform, format, title, origin, release, providers, created_at, updated_at,"
        " indexed_at) VALUES (:t, :c, :b, 'draft', 'instagram', 'static', 'A private title', 'TEST_FIXTURE', 'NOT_APPROVED', ARRAY['openai'], now(), now(), clock_timestamp())"
        " ON CONFLICT (tenant_id, content_id) DO UPDATE SET indexed_at=clock_timestamp()", c=cid, b=f"{tenant}-{brand}")
    return cid


def allowed(c, tenant=A, **over) -> str:
    tid = ok(c.post(MINE, headers=H(f"{tenant}:admin"), json={"name": "Example shop", "address": SHOP, **over}), 201)["items"][0]["target_id"]
    ok(c.post(f"{DESK}/{tenant}/{tid}", headers=H("padmin"), json=YES))
    return tid


def due(admin_engine, tenant=A) -> None:
    assert sql(admin_engine, tenant, "UPDATE interface_messages SET next_at=now() - interval '1 second' WHERE tenant_id=:t AND state='waiting'") == 1


def first(c, tenant=A) -> dict:
    return ok(c.get(MINE, headers=H(f"{tenant}:admin")))["items"][0]


# ---- the switches and the list -------------------------------------------------------------------------------------------------------
def test_it_is_off_unless_every_switch_is_on(c, own, shop, admin_engine, monkeypatch, db, settings):
    allowed(c)
    change(admin_engine, 1)
    assert messages_on() and not messages_on({}) and not messages_on({**ON, "BN_CLIENT_MESSAGES_KEY": "short"})
    for k in ("BN_CLIENT_INTERFACE", "BN_CLIENT_MESSAGES", "BN_CLIENT_MESSAGES_KEY", "BN_CONNECTOR_EGRESS_ENABLED"):
        with monkeypatch.context() as m:
            m.delenv(k)
            assert not messages_on() and own.run()["made"] == 0 and shop.got == []
            assert ok(c.get(MINE, headers=H(f"{A}:admin")))["on"] is False
            no(c.post(MINE, headers=H(f"{A}:admin"), json={"name": "Another", "address": "https://other.example.com/"}), 409, "MESSAGES_OFF")
    assert start_interface_loop(db, settings, threading.Event(), {}.get) is None  # by default there is not even a loop
    assert ClientMessages(db, settings).collect(A) == 1 and ClientMessages(db, settings).send(A) == {"sent": 0, "again": 1, "given_up": 0}  # a test never connects by itself


def test_only_a_person_of_the_operator_puts_an_address_on_the_list(c, own, shop, admin_engine):
    asked = ok(c.post(MINE, headers=H(f"{A}:admin"), json={"name": "Example shop", "address": "https://HOOKS.example.com/pieces"}), 201)["items"][0]
    tid = asked["target_id"]
    assert (asked["state"], asked["address"]) == ("asked", SHOP)
    no(c.post(MINE, headers=H(f"{A}:admin"), json={"name": "Example shop", "address": SHOP}), 409, "ADDRESS_EXISTS")
    change(admin_engine, 1)
    assert own.run()["made"] == 0 and shop.got == []  # asked is not allowed
    no(c.post(f"{MINE}/{tid}/signing-key", headers=H(f"{A}:admin")), 404, "NOT_FOUND")
    for who in (f"{A}:admin", f"{A}:author", "bot"):
        assert c.post(f"{DESK}/{A}/{tid}", headers=H(who), json=YES).status_code == 403, who
    assert c.get(DESK, headers=H(f"{A}:admin")).status_code == 403 and c.get(DESK).status_code == 401
    no(c.post(f"{DESK}/{B}/{tid}", headers=H("padmin"), json=YES), 409, "ALREADY_DECIDED")
    listed = ok(c.get(DESK, headers=H("padmin")))["items"]
    assert [(x["tenant_id"], x["state"]) for x in listed] == [(A, "asked")]
    ok(c.post(f"{DESK}/{A}/{tid}", headers=H("padmin"), json=YES))
    assert (first(c)["state"], first(c)["decided_person"]) == ("allowed", "Example Person")
    no(c.post(f"{DESK}/{A}/{tid}", headers=H("padmin"), json={**YES, "outcome": "refuse"}), 409, "ALREADY_DECIDED")
    assert own.run()["made"] == 0  # what changed before it was allowed is not told
    ok(c.post(f"{DESK}/{A}/{tid}", headers=H("padmin"), json={**YES, "outcome": "stop"}))
    change(admin_engine, 2)
    assert first(c)["state"] == "stopped" and own.run()["made"] == 0 and shop.got == []
    for who in (f"{A}:author", "padmin"):
        assert c.get(MINE, headers=H(who)).status_code == 403
        assert c.post(MINE, headers=H(who), json={"name": "Example shop", "address": SHOP}).status_code == 403


@pytest.mark.parametrize("address", ["http://hooks.example.com/", "https://127.0.0.1/x", "https://[::1]/", "https://2130706433/", "https://0x7f.1/", "https://localhost/x",
                                     "https://intern/x", "https://db.internal/x", "https://hooks.example.com:8443/x", "https://a:b@hooks.example.com/", "https://hooks.example.com/?key=1",
                                     "https://hooks.example.com/#a", "https://hooks.example.com/\u00e4", "https://a..b/x", "ftp://hooks.example.com/"])
def test_an_address_that_is_not_public_is_refused_before_anybody_is_asked(address):
    with pytest.raises(ClientError) as e:
        checked_address(address)
    assert e.value.code == "ADDRESS_REFUSED"


def test_at_most_three_addresses_and_another_client_sees_none(c):
    ids = [allowed(c, address=f"https://hooks{n}.example.com/") for n in range(3)]
    no(c.post(MINE, headers=H(f"{A}:admin"), json={"name": "One more", "address": SHOP}), 409, "TOO_MANY_ADDRESSES")
    assert ok(c.get(MINE, headers=H(f"{B}:admin")))["items"] == []
    for path in ("stop", "signing-key"):
        no(c.post(f"{MINE}/{ids[0]}/{path}", headers=H(f"{B}:admin")), 404, "NOT_FOUND")
    no(c.post(MINE, headers=H(f"{A}:admin"), json={"name": "Foreign brand", "address": SHOP, "brand_id": f"{B}-one"}), 404, "NOT_FOUND")


# ---- a message -----------------------------------------------------------------------------------------------------------------------
def test_a_change_is_told_once_and_signed_over_the_bytes_that_arrive(c, own, shop, admin_engine):
    tid = allowed(c)
    assert own.run()["made"] == 0  # nothing changed, nothing is sent
    one, two = change(admin_engine, 1), change(admin_engine, 2, brand="two")
    change(admin_engine, 3, tenant=B)
    done = own.run()
    assert (done["made"], done["sent"], done["failed"]) == (1, 1, 0) and len(shop.got) == 1
    m, key = shop.got[0], ok(c.post(f"{MINE}/{tid}/signing-key", headers=H(f"{A}:admin")))["key"]
    h, body = m["headers"], json.loads(m["body"])
    want = "v1=" + hmac.new(key.encode(), h["BN-Timestamp"].encode() + b"." + m["body"], hashlib.sha256).hexdigest()  # as the receiver does it
    assert hmac.compare_digest(want, h["BN-Signature"]) and abs(int(h["BN-Timestamp"]) - datetime.now(timezone.utc).timestamp()) < 60
    assert (m["path"], h["Host"], h["Content-Type"]) == ("/pieces", "hooks.example.com", "application/json")
    assert set(body) == {"schema_version", "message_id", "kind", "client_id", "brand_id", "made_at", "piece_ids"}
    assert (body["schema_version"], body["kind"], body["client_id"], body["brand_id"], body["piece_ids"]) == ("1", "pieces.changed", A, None, [one, two])
    assert body["message_id"] == h["BN-Message-Id"] and b"private" not in m["body"] and key not in json.dumps(h)
    assert own.run()["made"] == 0 and len(shop.got) == 1
    x = first(c)
    assert (x["sent"], x["tries"], x["problem"]) == (1, 0, None) and x["last_sent_at"]
    audit = " ".join(str(r["event"]) for r in sql(admin_engine, A, "SELECT event::text AS event FROM audit_log WHERE tenant_id=:t"))
    assert "interface.signing_key_shown" in audit and key not in audit
    assert key != signing_key(str(uuid.uuid4()))  # each address its own


def test_an_address_of_one_brand_hears_of_that_brand_only(c, own, shop, admin_engine):
    allowed(c, brand_id=f"{A}-two")
    change(admin_engine, 1)
    assert own.run()["made"] == 0
    two = change(admin_engine, 2, brand="two")
    own.run()
    assert [json.loads(m["body"])["piece_ids"] for m in shop.got] == [[two]]


@pytest.mark.parametrize(("answer", "code"), [((302, "text/html", {"Location": "http://127.0.0.1/"}), "REDIRECT_REFUSED"), ((307, "text/html", {"Location": SHOP}), "REDIRECT_REFUSED"),
                                             ((500, "text/html", {}), "HTTP_STATUS"), ((404, "application/json", {}), "HTTP_STATUS")])
def test_a_redirect_is_not_followed_and_an_error_is_tried_again(c, own, shop, admin_engine, answer, code):
    allowed(c)
    one = change(admin_engine, 1)
    shop.answer = answer
    done = own.run()
    assert (done["sent"], done["again"]) == (0, 1) and len(shop.got) == 1  # one connection: nothing was followed
    w = sql(admin_engine, A, "SELECT attempts, last_code, next_at - now() AS wait FROM interface_messages WHERE tenant_id=:t")[0]
    assert (w["attempts"], w["last_code"]) == (1, code) and timedelta(seconds=30) < w["wait"] <= timedelta(minutes=1)
    assert first(c)["problem"] == CM.WORDS[code]
    assert own.run()["again"] == 0 and len(shop.got) == 1  # not before its time
    two = change(admin_engine, 2)  # what changes while one waits is in the next one
    shop.answer = (204, "text/plain", {})  # any success is a receipt
    due(admin_engine)
    assert own.send(A)["sent"] == 1
    own.run()
    ids = [json.loads(m["body"]) for m in shop.got]
    assert [m["piece_ids"] for m in ids] == [[one], [one], [two]] and ids[0]["message_id"] == ids[1]["message_id"] != ids[2]["message_id"]


@pytest.mark.parametrize("leads_to", [["127.0.0.1"], ["10.0.0.5"], ["192.168.1.4"], ["169.254.169.254"], ["::1"], ["fd00::1"], [PUBLIC, "10.0.0.5"], []])
def test_a_name_that_leads_to_a_private_address_is_never_connected_to(c, own, shop, admin_engine, leads_to):
    allowed(c)
    change(admin_engine, 1)
    own.leads_to = leads_to
    done = own.run()
    assert (done["sent"], done["again"]) == (0, 1) and shop.got == []


def test_it_is_given_up_after_six_tries_and_the_client_hears_it(c, own, shop, admin_engine):
    allowed(c)
    change(admin_engine, 1)
    shop.answer = (503, "text/plain", {})
    assert own.run()["again"] == 1
    for n in range(2, 7):
        due(admin_engine)
        assert own.send(A) == {"sent": 0, "again": int(n < 6), "given_up": int(n == 6)}, n
    assert len(shop.got) == 6 and first(c)["given_up"] == 1
    assert len(sql(admin_engine, A, "SELECT 1 FROM client_notifications WHERE tenant_id=:t AND kind='interface.message_given_up'")) == 1
    shop.answer = (200, "application/json", {})
    two = change(admin_engine, 2)  # a later change goes out again
    assert own.run()["sent"] == 1 and json.loads(shop.got[-1]["body"])["piece_ids"] == [two]


def test_the_stop_of_the_operator_costs_no_try_and_a_stopped_address_gets_nothing(c, own, shop, admin_engine):
    tid = allowed(c)
    change(admin_engine, 1)
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO kill_switches (level, key, enabled) VALUES ('provider', 'connector:client_messages', false)"
                          " ON CONFLICT (level, key) DO UPDATE SET enabled=false"))
    try:
        assert own.run()["again"] == 1 and shop.got == [] and first(c)["tries"] == 0
    finally:
        with admin_engine.begin() as conn:
            conn.execute(text("DELETE FROM kill_switches WHERE key='connector:client_messages'"))
    due(admin_engine)
    ok(c.post(f"{MINE}/{tid}/stop", headers=H(f"{A}:admin")))
    assert own.send(A)["sent"] == 0 and shop.got == [] and first(c)["state"] == "stopped"


def test_a_suspended_client_sends_nothing(c, own, shop, admin_engine):
    allowed(c, tenant=B)
    v = ok(c.get(f"/sandbox/v1/clients/{B}", headers=H("padmin")))["version"]
    after = ok(c.post(f"/sandbox/v1/platform/clients/{B}/status", headers=H("padmin"), json={"status": "suspended", "reason": "a pause", "expected_version": v}))
    try:
        change(admin_engine, 1, tenant=B)
        assert own.run()["made"] == 0 and shop.got == []
    finally:
        ok(c.post(f"/sandbox/v1/platform/clients/{B}/status", headers=H("padmin"), json={"status": "active", "reason": "goes on", "expected_version": after["version"]}))
    assert own.run()["sent"] == 1  # and hears of it afterwards


def test_one_client_that_fails_does_not_stop_the_others(c, own, shop, admin_engine, monkeypatch):
    allowed(c)
    allowed(c, tenant=B)
    change(admin_engine, 1)
    change(admin_engine, 2, tenant=B)
    real = own.collect
    monkeypatch.setattr(own, "collect", lambda t: 1 / 0 if t == A else real(t))
    done = own.run()
    assert done["failed"] == 1 and [json.loads(m["body"])["client_id"] for m in shop.got] == [B]
