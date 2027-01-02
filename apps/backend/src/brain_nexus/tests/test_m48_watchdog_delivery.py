"""Mission 48 (B-21, R3.15): the independent watchdog tells people by itself. The receiver is a stand-in on this computer; no message leaves it.
Off as shipped, no secret in any record, no way to an inside address, and one dead receiver stops neither the other nor the watching."""

from __future__ import annotations

import datetime as dt
import http.client
import json
import os
import socket
import sqlite3
import ssl
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from brain_nexus.analytics.watchdog import __main__ as W
from brain_nexus.analytics.watchdog import challenge, detector, escalation, heartbeat, incident, notify, registry
from brain_nexus.analytics.watchdog.store import WatchdogStore

T0 = 1_800_000_000_000
KEY = "1234567:" + "k" * 35
HOOK = "https://hooks.test/in/very-secret-path?key=hidden"
REPO = Path(__file__).resolve().parents[5]
CONFIG = json.loads((REPO / "infra/watchdog/deploy.json").read_text(encoding="utf-8"))["sinks"]
PHONE, PHONE2, ADDRESS = "telegram:first person", "telegram:second person", "webhook:first address"


class StandIn:
    def __init__(self):
        self.got, self.down = [], set()
        me = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body, host = json.loads(self.rfile.read(int(self.headers["Content-Length"]))), self.headers["Host"]
                who = body.get("chat_id") or host
                if who not in me.down:
                    me.got.append((who, body["text"]))
                self.send_response(500 if who in me.down else 200)
                self.end_headers()
                self.wfile.write(b'{"ok": true, "result": {"message_id": 7}}')

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def post(self, host, path, body):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        try:
            c.request("POST", path, json.dumps(body).encode(), {"Host": host})
            r = c.getresponse()
            return r.status, json.loads(r.read())
        finally:
            c.close()

    def to(self, who):
        return [w for x, w in self.got if x == who]


@pytest.fixture
def out():
    s = StandIn()
    yield s
    s.server.shutdown()


@pytest.fixture(autouse=True)
def bare(monkeypatch):
    for k in [k for k in os.environ if k.startswith("BN_ALERT_")]:
        monkeypatch.delenv(k)


@pytest.fixture
def on(monkeypatch):
    for k, v in {notify.ENABLED_ENV: "1", "BN_ALERT_SENDER": KEY, "BN_ALERT_CHAT": "-1001", "BN_ALERT_CHAT_SECOND": "-1002", "BN_ALERT_WEBHOOK": HOOK}.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def store(tmp_path):
    s = WatchdogStore(tmp_path / "w.sqlite")
    registry.register(s, registry.ExpectedService(service_id="backend-api", target="http://127.0.0.1:9/", cadence_s=10, grace_s=5, start_delay_s=0, owner_role="first",
                                                  severity="SEV1", scope="tenant-a/brand-a1", escalation=("second",), ack_timeout_s=300), actor="t", now_ms=T0)
    return s


def outage(store, sinks, at=T0 + 60_000) -> str:
    return detector.evaluate(store, sinks, at)[0]["incident_id"]


def test_an_outage_reaches_the_first_person_and_unanswered_the_second(store, on, out):
    sinks, t = notify.build_sinks(CONFIG), T0 + 60_000
    iid = outage(store, sinks)
    assert out.got == []  # written down with the incident, sent afterwards
    assert notify.deliver(store, sinks, t, out.post) == {"delivered": 2, "failed": 0}
    [said] = out.to("-1001")
    assert said.startswith("[SEV1] The watchdog: backend-api does not answer.") and iid in said and "tenant-a" not in said
    assert out.to("hooks.test") == [said] and out.to("-1002") == []
    notify.deliver(store, sinks, t + 100_000, out.post)
    assert len(out.got) == 2  # one notice, one message
    heartbeat.record(store, "backend-api", at_ms=t + 200_000, source="probe")
    escalation.escalate_due(store, sinks, t + 300_000)
    notify.deliver(store, sinks, t + 300_000, out.post)
    assert len(out.to("-1002")) == 1 and "Nobody has answered" in out.to("-1002")[0] and "answered again since then" in out.to("-1002")[0]
    assert len(out.to("-1001")) == 2
    assert {(r["result"], r["code"], r["stand_in"]) for r in store.rows("SELECT * FROM deliveries")} == {("delivered", "OK", 1)}


def test_an_answer_of_a_person_ends_the_messages(store, on, out):
    sinks, t = notify.build_sinks(CONFIG), T0 + 60_000
    iid = outage(store, sinks)
    out.down = {"-1001", "hooks.test"}
    notify.deliver(store, sinks, t, out.post)
    incident.ack(store, sinks, iid, actor="Fixture Person", eta="30m", at_ms=t + 1)
    out.down = set()
    assert notify.deliver(store, sinks, t + 3_600_000, out.post) == {"delivered": 0, "failed": 0} and escalation.escalate_due(store, sinks, t + 3_600_000) == []


def test_one_dead_receiver_stops_neither_the_other_nor_the_watching(store, on, out):
    sinks, t = notify.build_sinks(CONFIG), T0 + 60_000
    out.down = {"-1001"}
    outage(store, sinks)
    assert notify.deliver(store, sinks, t, out.post) == {"delivered": 1, "failed": 1}
    for k in range(1, 40):
        notify.deliver(store, sinks, t + k * 30_000, out.post)
    tries = store.rows("SELECT at_ms, code FROM deliveries WHERE sink=? ORDER BY seq", (PHONE,))
    assert [r["code"] for r in tries] == ["HTTP_500"] * notify.TRIES and [(r["at_ms"] - t) // 1000 for r in tries] == [0, 30, 90, 210, 450]
    assert len(out.to("hooks.test")) == 1
    with pytest.raises(sqlite3.DatabaseError, match="append-only"), store.tx() as c:
        c.execute("DELETE FROM deliveries")

    def broken(*_a):
        raise OSError(f"cannot reach {HOOK} with {KEY}")

    notify.test(store, sinks, t, broken)
    everything = Path(store.path).read_bytes() + json.dumps([store.events(), store.rows("SELECT * FROM deliveries"), W.status(store, None, sinks)]).encode() + repr(sinks).encode()
    assert b"OSError" in everything and all(x not in everything for x in (b"kkkk", b"very-secret-path", b"hidden", b"-1001"))


def test_off_as_shipped_and_nothing_of_that_time_is_sent_later(store, out, monkeypatch, on):
    sinks = notify.build_sinks(CONFIG)
    monkeypatch.delenv(notify.ENABLED_ENV)
    outage(store, sinks)
    assert notify.deliver(store, sinks, T0 + 61_000, out.post) == {"delivered": 0, "failed": 0}
    assert {x["code"] for x in notify.test(store, sinks, T0, out.post)} == {"DELIVERY_OFF"}
    assert [r["sink"] for r in notify.receipts(store)] == ["mock:local"] and "HELD" in W.status(store, None, sinks)["notification_receipt"]
    assert "bn_watchdog_alerts_enabled 0" in W.metrics_text(store, None, sinks)
    monkeypatch.setenv(notify.ENABLED_ENV, "1")
    notify.deliver(store, sinks, T0 + 62_000, out.post)
    assert out.got == [] and store.rows("SELECT * FROM deliveries") == []


def test_who_can_be_told_is_said_and_a_receiver_without_a_value_is_left_out(store, out, monkeypatch):
    sinks = notify.build_sinks(CONFIG)
    monkeypatch.setenv(notify.ENABLED_ENV, "1")
    s = notify.setup(sinks)
    assert s["on"] and not s["somebody"] and {r["code"] for r in s["receivers"]} == {"SETTING_MISSING"}
    monkeypatch.setenv("BN_ALERT_WEBHOOK_SECOND", HOOK)
    assert not notify.setup(sinks)["somebody"]  # the second person alone hears nothing at once
    monkeypatch.setenv("BN_ALERT_WEBHOOK", "http://hooks.test/x")
    assert {r["receiver"]: r["code"] for r in notify.setup(sinks)["receivers"]}[ADDRESS] == "SETTING_INVALID"
    for bad in ("https://a:b@hooks.test/", "https://hooks.test:8443/", "https:///x", "https://hooks.test/a\nb"):
        monkeypatch.setenv("BN_ALERT_WEBHOOK", bad)
        assert notify.setup(sinks)["somebody"] is False, bad
    monkeypatch.setenv("BN_ALERT_WEBHOOK", HOOK)
    assert notify.setup(sinks)["somebody"]
    outage(store, sinks)
    assert notify.deliver(store, sinks, T0 + 60_000, out.post) == {"delivered": 1, "failed": 0}


@pytest.mark.parametrize("cfg", [
    {"kind": "webhook", "name": "x", "url": HOOK}, {"kind": "webhook", "name": "x", "secret_name": HOOK}, {"kind": "telegram", "name": "x", "secret_name": "BN_ALERT_SENDER"},
    {"kind": "telegram", "name": "x", "secret_name": KEY, "target_name": "BN_ALERT_CHAT"}, {"kind": "webhook", "name": "x", "secret_name": "OPENAI_API_KEY"},
    {"kind": "webhook", "name": "x", "secret_name": "BN_ALERT_WEBHOOK", "step": 3}, {"kind": "email", "name": "x", "secret_name": "BN_ALERT_MAIL"}])
def test_the_configuration_takes_names_only_and_repeats_no_value(cfg):
    with pytest.raises(notify.RealSinkRefused) as e:
        notify.build_sinks([cfg])
    assert "secret-path" not in str(e.value) and "kkkk" not in str(e.value)


def test_no_sink_at_all_is_refused_and_two_of_one_name_too():
    with pytest.raises(notify.RealSinkRefused):
        notify.build_sinks([])
    one = {"kind": "webhook", "name": "x", "secret_name": "BN_ALERT_WEBHOOK"}
    with pytest.raises(notify.RealSinkRefused):
        notify.build_sinks([one, one])


def test_the_weekly_challenge_passes_and_tells_nobody(store, on, out):
    sinks = notify.build_sinks(CONFIG)
    assert challenge.run(store, T0, sinks)["passed"]
    assert notify.deliver(store, sinks, T0 + 1000, out.post) == {"delivered": 0, "failed": 0} and out.got == []


# ---- the way out -----------------------------------------------------------------------------------------------------------------------
def test_the_real_transport_is_refused_in_tests(store, on):
    assert {x["code"] for x in notify.test(store, notify.build_sinks(CONFIG), T0) if x["result"] != "not_sent"} == {"RuntimeError"}


def test_only_public_addresses_as_the_application_judges_them(monkeypatch):
    from brain_nexus.connectors.egress import address_problem

    for ip in ("127.0.0.1", "10.0.0.5", "172.30.240.2", "192.168.1.1", "169.254.169.254", "100.64.0.1", "0.0.0.0", "224.0.0.1", "240.0.0.1", "255.255.255.255", "192.0.0.9",
               "198.18.0.1", "203.0.113.5", "8.8.8.8", "149.154.167.220"):
        assert notify.public_ipv4(ip) == (address_problem(ip) is None), ip
    assert not notify.public_ipv4("192.88.99.1")  # a retired range; the firewall of the server refuses it too
    assert not notify.public_ipv4("::1") and not notify.public_ipv4("::ffff:127.0.0.1")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setenv("BN_ENV", "staging")
    monkeypatch.setattr(notify, "_exchange", lambda *a: pytest.fail("it was asked"))
    for ips in ([], ["10.0.0.5"], ["8.8.8.8", "127.0.0.1"]):
        monkeypatch.setattr(notify, "_resolve", lambda _h, ips=ips: ips)
        with pytest.raises(PermissionError):
            notify._post("hooks.test", "/", {})


@pytest.fixture(scope="module")
def tls(tmp_path_factory):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key, name, now = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "hooks.test")]), dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=1)).add_extension(x509.SubjectAlternativeName([x509.DNSName("hooks.test")]), False).sign(key, hashes.SHA256()))
    f = tmp_path_factory.mktemp("tls") / "c.pem"
    f.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return f


def one_answer(tls, answer) -> int:
    """A server for one connection. ``answer`` gets the socket after the request was read; None: it never begins with TLS."""
    srv, ctx = socket.create_server(("127.0.0.1", 0)), ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(tls)

    def serve():
        raw, _ = srv.accept()
        try:
            if answer is None:
                time.sleep(5)
                return
            with ctx.wrap_socket(raw, server_side=True) as s:
                s.recv(65536)
                answer(s)
        except OSError:
            pass
        finally:
            raw.close()
            srv.close()

    threading.Thread(target=serve, daemon=True).start()
    return srv.getsockname()[1]


def test_https_with_a_checked_certificate_no_redirect_and_a_time_limit(tls):
    trust = ssl.create_default_context(cafile=str(tls))

    def ask(port, ctx=trust, host="hooks.test", s=5.0):
        return notify._exchange("127.0.0.1", port, host, "/in", {"text": "x"}, ctx, s)

    assert ask(one_answer(tls, lambda s: s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 12\r\n\r\n{\"ok\": true}"))) == (200, {"ok": True})
    assert ask(one_answer(tls, lambda s: s.sendall(b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/\r\nContent-Length: 0\r\n\r\n")))[0] == 302  # an answer, and no success
    with pytest.raises(ssl.SSLError):
        ask(one_answer(tls, lambda s: None), ssl.create_default_context())
    with pytest.raises(ssl.SSLError):
        ask(one_answer(tls, lambda s: None), host="other.test")

    def drip(s):
        for _ in range(60):
            s.sendall(b"H")
            time.sleep(0.1)

    for slow in (None, drip):
        t = time.monotonic()
        with pytest.raises((OSError, http.client.HTTPException)):
            ask(one_answer(tls, slow), s=1.0)
        assert time.monotonic() - t < 3


# ---- the program -----------------------------------------------------------------------------------------------------------------------
def test_the_running_watchdog_sends_in_a_thread_of_its_own_and_a_person_can_test_it(tmp_path, on, out, monkeypatch, capsys):
    cfg, state = tmp_path / "c.json", tmp_path / "w.sqlite"
    cfg.write_text(json.dumps({"tick_s": 0.05, "sinks": CONFIG, "services": [
        {"service_id": "backend-api", "target": "http://127.0.0.1:9/", "cadence_s": 1, "grace_s": 0, "start_delay_s": 0, "owner_role": "first", "severity": "SEV1", "escalation": ["second"]}]}))
    hang, ticks, real_tick = threading.Event(), [], W.tick

    def post(host, path, body):
        if host == "api.telegram.org":
            hang.wait(20)  # a receiver that hangs
        return out.post(host, path, body)

    def tick(*a):
        ticks.append((bool(out.to("hooks.test")), hang.is_set()))
        if len([1 for told, _ in ticks if told]) == 10:
            hang.set()
        if len(ticks) > 1500 or out.to("-1001"):
            raise KeyboardInterrupt
        return real_tick(*a)

    monkeypatch.setattr(notify, "_post", post)
    monkeypatch.setattr(heartbeat, "probe", lambda *_a: False)
    monkeypatch.setattr(W, "COURIER_S", 0.05)
    monkeypatch.setattr(W, "tick", tick)
    monkeypatch.setattr(W.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(W, "serve_status", lambda *_a: None)
    with pytest.raises(KeyboardInterrupt):
        W.run(WatchdogStore(state), W.load_config(str(cfg)), 0, once=False)
    assert ticks.count((True, False)) == 10  # one receiver hung: the other had its message, and the watching went on
    assert len(out.to("hooks.test")) == 1 == len(out.to("-1001"))
    said = capsys.readouterr().out
    assert '"somebody": true' in said and "kkkk" not in said and "secret-path" not in said
    assert W.main(["test-alert", "--config", str(cfg), "--state", str(state)]) == 0
    assert any("Nothing is wrong" in w for w in out.to("-1001"))
    out.down = {"-1001", "hooks.test"}
    assert W.main(["test-alert", "--config", str(cfg), "--state", str(state)]) == 1


def test_the_application_says_that_messages_of_the_watchdog_do_not_arrive(store, on, out, db, settings, monkeypatch):
    from brain_nexus.core.clients import ClientStore
    from brain_nexus.core.guardian import watchman as WM
    from brain_nexus.tests.test_m45_watch import alerts
    from brain_nexus.sandbox.watchdog_router import WATCHDOG_ENV, read_alerts

    ClientStore(db, settings).ensure_operator()
    sinks, now = notify.build_sinks(CONFIG), dt.datetime.fromtimestamp((T0 + 60_000) / 1000, tz=dt.timezone.utc)

    def said():
        WM.check(db, now, {WATCHDOG_ENV: store.path})
        return alerts(db, "watchdog").get("watchdog:alerts")

    try:
        assert read_alerts(store.path) == {"on": False, "somebody": False, "broken": []} and said() is None  # off: nobody expects a message
        with store.tx() as c:
            store.journal(c, T0, "alerts.setup", notify.setup(sinks))
        assert said() is None
        out.down = {"-1001"}
        for _ in range(2):
            notify.test(store, sinks, T0, out.post)
        a = said()
        assert a["severity"] == "critical" and "telegram:first person" in a["detail"] and "HTTP_500" in a["detail"] and "webhook" not in a["detail"]
        out.down = set()
        notify.test(store, sinks, T0, out.post)
        assert said() is None
        monkeypatch.delenv("BN_ALERT_CHAT")
        monkeypatch.delenv("BN_ALERT_WEBHOOK")
        with store.tx() as c:
            store.journal(c, T0, "alerts.setup", notify.setup(sinks))
        assert said()["title"] == "The watchdog cannot tell anybody"
    finally:
        WM.check(db, now, {})
