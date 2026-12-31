"""Notification fan-out behind one interface: a mock sink, and messages to a person by Telegram or a webhook.

A mock sink writes a local receipt marked ``synthetic: true``; it proves the fan-out path, not independent
notification receipt, and gates reject these receipts as evidence.

Real sinks (Mission 48, B-21, PROPOSED; off as shipped). The configuration names only settings (``BN_ALERT_...``), never a value: any
other channel, an address or a key in the configuration is refused when the watchdog starts. The values are read from the watchdog's
own environment, and nothing leaves before ``BN_ALERT_DELIVERY_ENABLED=1``. The watchdog may run on another computer and shares no
code, database or setting with the application it watches; so the few lines that send are here a second time, on purpose.

* The notice is written down together with the incident. It is sent afterwards (``deliver``) by a thread for each receiver: one that
  hangs never delays the watching, and never another receiver.
* HTTPS on port 443 to a public IPv4 address, certificate checked, connected to exactly the address that was checked; no redirect, no
  proxy, ``DEADLINE_S`` seconds for all of it.
* ``TRIES`` attempts with growing pauses, each written down (``deliveries``). Of an error only its name is kept: its text could
  repeat the address, which is a secret.
* ``step`` 2 is another person, told only of what nobody answered (``incident.escalated``).
* Under tests the real transport is refused.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlsplit

from brain_nexus.analytics.watchdog.store import WatchdogStore

REAL_SINK_KINDS = {"email", "smtp", "sms", "whatsapp", "slack", "teams", "telegram", "webhook", "pagerduty",
                   "opsgenie", "push", "voice", "discord"}
SECRET_LIKE_KEYS = {"url", "webhook", "token", "api_key", "password", "secret", "dsn", "phone", "address", "to"}
ENABLED_ENV = "BN_ALERT_DELIVERY_ENABLED"
TRIES, PAUSE_MS, DEADLINE_S, RESOLVE_S = 5, 30_000, 10.0, 5.0
KEEP_MS = 86_400_000  # a notice nobody could be told of for a day is no news any more; the incident itself stays open
OPENED, ESCALATED = "incident.opened", "incident.escalated"
_SETTING = re.compile(r"BN_ALERT_[A-Z0-9_]{2,60}")
_TOKEN = re.compile(r"[0-9]{5,15}:[A-Za-z0-9_-]{20,80}")
Post = Callable[[str, str, dict[str, Any]], tuple[int, dict[str, Any]]]  # (host, path, body) -> (status, answer)


class RealSinkRefused(ValueError):
    pass


class Sink(Protocol):
    name: str

    def send(self, store: WatchdogStore, conn: Any, *, event: str, incident_id: str | None, target_role: str | None,
             body: dict[str, Any], at_ms: int) -> dict[str, Any] | None: ...


def _write(conn: Any, receipt: dict[str, Any]) -> dict[str, Any]:
    conn.execute("INSERT INTO notifications (incident_id, sink, event, target_role, at_ms, receipt) VALUES (?,?,?,?,?,?)",
                 (receipt["incident_id"], receipt["sink"], receipt["event"], receipt["target_role"], receipt["at_ms"], json.dumps(receipt, sort_keys=True)))
    return receipt


@dataclass(frozen=True)
class MockSink:
    name: str

    def send(self, store: WatchdogStore, conn: Any, *, event: str, incident_id: str | None, target_role: str | None,
             body: dict[str, Any], at_ms: int) -> dict[str, Any]:
        return _write(conn, {"receipt_id": f"MOCK-{uuid.uuid4()}", "sink": f"mock:{self.name}", "event": event,
                             "incident_id": incident_id, "target_role": target_role, "at_ms": at_ms, "delivered_externally": False,
                             "synthetic": True, "evidence_status": "SYNTHETIC_NOT_EVIDENCE",
                             "note": "local mock sink; independent notification receipt HELD (B-13)", "body": body})


# ---- real sinks ------------------------------------------------------------------------------------------------------------------------
def enabled() -> bool:
    return (os.environ.get(ENABLED_ENV) or "0").strip() == "1"


@dataclass(frozen=True)
class PersonSink:
    """Holds the names of the settings only; a value is read at the moment it is used."""
    name: str
    kind: str
    secret_name: str
    target_name: str | None = None
    step: int = 1

    @property
    def sink(self) -> str:
        return f"{self.kind}:{self.name}"

    def _values(self) -> tuple[str, str | None]:
        return (os.environ.get(self.secret_name) or "").strip(), (os.environ.get(self.target_name) or "").strip() if self.target_name else None

    def problem(self) -> str | None:
        """Why it cannot be used, or None. Never says a value."""
        secret, target = self._values()
        if not secret or (self.target_name and not target):
            return "SETTING_MISSING"
        if self.kind == "telegram":
            return None if _TOKEN.fullmatch(secret) else "SETTING_INVALID"
        try:
            u = urlsplit(secret)
            good = u.scheme == "https" and bool(u.hostname) and not u.username and u.port in (None, 443) and not re.search(r"\s", secret)
        except ValueError:
            good = False
        return None if good else "SETTING_INVALID"

    def send(self, store: WatchdogStore, conn: Any, *, event: str, incident_id: str | None, target_role: str | None,
             body: dict[str, Any], at_ms: int) -> dict[str, Any] | None:
        """Only writes the notice down, in the transaction of the incident. What happens while sending is off is never sent later."""
        if event not in ((ESCALATED,) if self.step == 2 else (OPENED, ESCALATED)) or not enabled() or self.problem() == "SETTING_MISSING":
            return None
        return _write(conn, {"receipt_id": f"NOTICE-{uuid.uuid4()}", "sink": self.sink, "event": event, "incident_id": incident_id,
                             "target_role": target_role, "at_ms": at_ms, "delivered_externally": False, "synthetic": False,
                             "evidence_status": "NOT_EVIDENCE_OF_RECEIPT", "note": "the attempts to send it are in the table deliveries", "body": body})

    def give(self, words: str, post: Post | None = None) -> tuple[str, str, str | None]:
        """(result, code, receipt). Never raises and never repeats a secret."""
        if not enabled():
            return "not_sent", "DELIVERY_OFF", None
        if (why := self.problem()) is not None:
            return "not_sent", why, None
        secret, target = self._values()
        if self.kind == "telegram":
            host, path, body = "api.telegram.org", f"/bot{secret}/sendMessage", {"chat_id": target, "text": words}
        else:
            u = urlsplit(secret)
            host, path, body = str(u.hostname), (u.path or "/") + (f"?{u.query}" if u.query else ""), {"text": words}
        try:
            status, answer = (post or _post)(host, path, body)
        except Exception as e:  # noqa: BLE001 - its text may repeat the address
            return "failed", type(e).__name__[:60], None
        if not 200 <= status < 300 or (self.kind == "telegram" and answer.get("ok") is not True):
            return "failed", f"HTTP_{int(status)}", None
        got = answer.get("result")
        mid = got.get("message_id") if isinstance(got, dict) else None
        return "delivered", "OK", f"message {int(mid)}" if isinstance(mid, int) else f"status {int(status)}"


def public_ipv4(addr: str) -> bool:
    try:
        ip = ipaddress.IPv4Address(addr)
    except ValueError:
        return False
    return ip.is_global and not (ip.is_multicast or ip.is_reserved or ip in ipaddress.IPv4Network("192.0.0.0/24") or ip in ipaddress.IPv4Network("192.88.99.0/24"))


def _resolve(host: str) -> list[str]:
    """Asked in a thread of its own: the system's resolver knows no time limit."""
    out: list[str] = []

    def ask() -> None:
        try:
            out.extend(dict.fromkeys(i[4][0] for i in socket.getaddrinfo(host, 443, family=socket.AF_INET, type=socket.SOCK_STREAM)))
        except OSError:
            pass

    t = threading.Thread(target=ask, daemon=True)
    t.start()
    t.join(RESOLVE_S)
    return list(out)


def _post(host: str, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if "PYTEST_CURRENT_TEST" in os.environ or os.environ.get("BN_ENV") == "test":
        raise RuntimeError("the real transport is refused in tests")
    ips = _resolve(host)
    if not ips or not all(public_ipv4(ip) for ip in ips):
        raise PermissionError("the address is not public")
    return _exchange(ips[0], 443, host, path, body, ssl.create_default_context())


def _exchange(ip: str, port: int, host: str, path: str, body: dict[str, Any], tls: ssl.SSLContext, deadline_s: float = DEADLINE_S) -> tuple[int, dict[str, Any]]:
    """One request to exactly this address, over after ``deadline_s`` whatever the other side does. A redirect is an answer like any other."""
    end = time.monotonic() + deadline_s
    raw = socket.create_connection((ip, port), timeout=deadline_s)

    def cut() -> None:  # also a server that answers one byte at a time
        try:
            raw.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    timer = threading.Timer(max(0.1, end - time.monotonic()), cut)
    timer.daemon = True
    timer.start()
    c = http.client.HTTPConnection(host, port, timeout=deadline_s)  # never connects itself: the checked connection is given to it
    sock: socket.socket = raw
    try:
        # the handshake comes later: until then the timer holds the very socket that is waiting
        sock = tls.wrap_socket(raw, server_hostname=host, do_handshake_on_connect=False)
        raw = sock
        sock.do_handshake()
        c.sock = sock
        c.request("POST", path, json.dumps(body).encode(), {"Content-Type": "application/json", "Connection": "close"})
        r = c.getresponse()
        said = r.read(20_000)
    finally:
        timer.cancel()
        c.close()
        sock.close()
    try:
        out = json.loads(said)
    except ValueError:
        out = {}
    return r.status, out if isinstance(out, dict) else {}


# ---- configuration ---------------------------------------------------------------------------------------------------------------------
def build_sinks(configs: list[dict[str, Any]]) -> list[Sink]:
    if not configs:
        raise RealSinkRefused("at least one sink is required so incidents are never silent")
    sinks: list[Sink] = []
    for cfg in configs:
        kind = str(cfg.get("kind", "")).lower()
        if kind in ("telegram", "webhook"):
            sinks.append(_person(kind, cfg))
            continue
        if kind != "mock":
            raise RealSinkRefused(f"sink kind {kind!r} refused: only mock, telegram and webhook")
        extra = {k.lower() for k in cfg} - {"kind", "name"}
        if extra:
            raise RealSinkRefused(f"mock sink takes only kind and name; refused keys: {sorted(extra)}")
        sinks.append(MockSink(name=str(cfg.get("name") or "local")))
    if len({s.sink for s in real(sinks)}) != len(real(sinks)):
        raise RealSinkRefused("two sinks of the same kind have the same name")
    return sinks


def _person(kind: str, cfg: dict[str, Any]) -> PersonSink:
    keys = {"kind", "name", "secret_name", "step"} | ({"target_name"} if kind == "telegram" else set())
    if extra := {str(k).lower() for k in cfg} - keys:
        raise RealSinkRefused(f"{kind} sink takes only {sorted(keys)}; refused keys: {sorted(extra)}")
    need = ("secret_name", *(("target_name",) if kind == "telegram" else ()))
    if any(not isinstance(cfg.get(k), str) or not _SETTING.fullmatch(cfg[k]) for k in need):  # the value itself is not repeated: it may be a key
        raise RealSinkRefused(f"{kind} sink needs {' and '.join(need)}: names of settings that begin with BN_ALERT_, never a value")
    name, step = cfg.get("name"), cfg.get("step", 1)
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,39}", name) or step not in (1, 2) or isinstance(step, bool):
        raise RealSinkRefused(f"{kind} sink needs a short name, and step 1 or 2")
    return PersonSink(name=name, kind=kind, secret_name=cfg["secret_name"], target_name=cfg.get("target_name"), step=step)


def real(sinks: list[Sink] | None) -> list[PersonSink]:
    return [s for s in sinks or [] if isinstance(s, PersonSink)]


def fan_out(store: WatchdogStore, conn: Any, sinks: list[Sink], *, event: str, incident_id: str | None,
            target_role: str | None, body: dict[str, Any], at_ms: int) -> list[dict[str, Any]]:
    out = [s.send(store, conn, event=event, incident_id=incident_id, target_role=target_role, body=body, at_ms=at_ms) for s in sinks]
    return [r for r in out if r is not None]


def receipts(store: WatchdogStore, incident_id: str | None = None) -> list[dict[str, Any]]:
    q, args = "SELECT receipt FROM notifications", ()
    if incident_id:
        q, args = q + " WHERE incident_id=?", (incident_id,)
    return [json.loads(r["receipt"]) for r in store.rows(q + " ORDER BY seq", args)]


# ---- sending ---------------------------------------------------------------------------------------------------------------------------
def message(n: dict[str, Any]) -> str:
    """No text of a client and no name of one: only which program does not answer."""
    body = json.loads(n["receipt"])["body"]
    now = "It has answered again since then. The place stays closed until a person opens it." if n["recovered"] else "It still does not answer."
    if n["event"] == ESCALATED:
        head = f"[{n['severity']}] Nobody has answered. The watchdog reported {body.get('service_id')} as not working. {now}"
    else:
        head = f"[{n['severity']}] The watchdog: {body.get('service_id')} does not answer." + (" It has answered again since then." if n["recovered"] else "")
    return f"{head}\nIncident {n['incident_id']}. Say on the server that you take care of it (watchdog ack)."


def _pending(store: WatchdogStore, sink: str, now_ms: int) -> list[dict[str, Any]]:
    """Notices of an incident nobody has answered yet that did not arrive, whose next attempt is due."""
    rows = store.rows(
        "SELECT n.seq, n.event, n.incident_id, n.receipt, i.severity, i.service_recovered_at_ms AS recovered,"
        " (SELECT count(*) FROM deliveries d WHERE d.notification_seq=n.seq) AS tried, (SELECT max(d.at_ms) FROM deliveries d WHERE d.notification_seq=n.seq) AS last_ms"
        " FROM notifications n JOIN incidents i ON i.incident_id=n.incident_id WHERE n.sink=? AND n.at_ms > ? AND i.status='OPEN' AND NOT EXISTS"
        " (SELECT 1 FROM deliveries d WHERE d.notification_seq=n.seq AND d.result='delivered') ORDER BY n.seq LIMIT 100", (sink, now_ms - KEEP_MS))
    return [r for r in rows if r["tried"] < TRIES and (r["last_ms"] is None or now_ms - r["last_ms"] >= PAUSE_MS * 2 ** (r["tried"] - 1))]


def _record(store: WatchdogStore, sink: str, seq: int | None, out: tuple[str, str, str | None], at_ms: int, stand_in: bool) -> None:
    with store.tx() as c:
        c.execute("INSERT INTO deliveries (notification_seq, sink, at_ms, result, code, receipt, stand_in) VALUES (?,?,?,?,?,?,?)",
                  (seq, sink, at_ms, *out, int(stand_in)))


def deliver(store: WatchdogStore, sinks: list[Sink], now_ms: int, post: Post | None = None) -> dict[str, int]:
    """One round. The first failure of a receiver ends its turn, so a dead one costs the others one deadline and no more."""
    n = {"delivered": 0, "failed": 0}
    for s in real(sinks) if enabled() else []:
        for item in _pending(store, s.sink, now_ms):
            out = s.give(message(item), post)
            _record(store, s.sink, item["seq"], out, now_ms, post is not None)
            n["delivered" if out[0] == "delivered" else "failed"] += 1
            if out[0] != "delivered":
                break
    return n


def test(store: WatchdogStore, sinks: list[Sink], now_ms: int, post: Post | None = None) -> list[dict[str, Any]]:
    """A person asks on the server: does it arrive? Receivers without settings are named, not tried."""
    out = []
    for s in real(sinks):
        r = s.give("Test message of the watchdog. Nothing is wrong.", post)
        if r[0] != "not_sent":
            _record(store, s.sink, None, r, now_ms, post is not None)
        out.append({"receiver": s.sink, "step": s.step, "result": r[0], "code": r[1], "receipt": r[2]})
    return out


test.__test__ = False  # not a test of pytest


def setup(sinks: list[Sink]) -> dict[str, Any]:
    """Who would be told now. ``somebody``: at least one person hears of an incident at once."""
    rs = [{"receiver": s.sink, "step": s.step, "code": s.problem() or "READY"} for s in real(sinks)]
    return {"on": enabled(), "receivers": rs, "somebody": enabled() and any(r["step"] == 1 and r["code"] == "READY" for r in rs)}


def last_deliveries(store: WatchdogStore) -> list[dict[str, Any]]:
    """The newest attempt of each receiver."""
    return store.rows("SELECT sink AS receiver, at_ms, result, code, receipt, stand_in FROM deliveries WHERE seq IN (SELECT max(seq) FROM deliveries GROUP BY sink) ORDER BY sink")
