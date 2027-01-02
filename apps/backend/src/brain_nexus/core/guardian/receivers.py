"""Where alerts go besides the application: a Telegram chat or a webhook (Mission 45, UI 38; sandbox, pre-T00).

A person sets a receiver up by the *names* of settings (``BN_ALERT_...``); the values stay in the environment of the worker.
A receiver is off until a person switches it on, and nothing leaves this computer before ``BN_ALERT_DELIVERY_ENABLED=1``.
Only the title, the severity and the page are sent: no text of a client, no detail. Every attempt leaves a receipt; a failed
one is tried again at the next pass, at most ``TRIES`` times per notice. Under tests the real transport is refused.

Mission 48 (B-21, PROPOSED): a receiver of the *second step* is another person. It hears of an alert only when nobody has said "I have seen
it" so many minutes after its first notice, also when the first step could not be reached at all. "Seen" on the page, or the read message in the application, ends that
at once. Sending that does not work is an alert of its own (``alert_delivery``) and goes to every other receiver; so is a switched on
sending without anybody to send to.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import socket
import ssl
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, operator_tenant, row
from brain_nexus.core.guardian import alerts as AL

ENABLED_ENV, ORIGIN_ENV = "BN_ALERT_DELIVERY_ENABLED", "BN_PUBLIC_ORIGIN"
TRIES, PER_PASS = 5, 20
SOURCE, BROKEN = "alert_delivery", 2  # so many messages in a row that did not arrive
_TOKEN = re.compile(r"^[0-9]{5,15}:[A-Za-z0-9_-]{20,80}$")
Post = Callable[[str, str, dict[str, Any]], tuple[int, dict[str, Any]]]  # (host, path, body) -> (status, answer)


def enabled() -> bool:
    return (os.environ.get(ENABLED_ENV) or "0").strip() == "1"


def _post(host: str, path: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """HTTPS to a public address, checked with the system's certificates. The connection goes to exactly the address that was
    checked. No redirect is followed."""
    if "PYTEST_CURRENT_TEST" in os.environ or os.environ.get("BN_ENV") == "test":
        raise RuntimeError("the real transport is refused in tests")
    from brain_nexus.connectors.egress import address_problem, system_resolver

    ips = system_resolver(host, 443)
    if not ips or any(address_problem(ip) for ip in ips):
        raise PermissionError("the address is not public")
    c = http.client.HTTPConnection(host, 443, timeout=10)  # never connects itself: the checked connection is given to it
    c.sock = ssl.create_default_context().wrap_socket(socket.create_connection((ips[0], 443), timeout=10), server_hostname=host)
    try:
        c.request("POST", path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        r = c.getresponse()
        raw = r.read(20000)
    finally:
        c.close()
    try:
        out = json.loads(raw)
    except ValueError:
        out = {}
    return r.status, out if isinstance(out, dict) else {}


def message(a: dict[str, Any], waited: int | None = None) -> str:
    """``waited``: minutes without an answer; the message of the second step."""
    origin = (os.environ.get(ORIGIN_ENV) or "").rstrip("/")
    page = a["link"] or "/platform/guardian"
    return (f"[{a['severity']}] " + (f"Nobody has answered for {waited} minutes: " if waited is not None else "") + a["title"]
            + (f"\n{origin}{page}" + ("" if page == "/platform/guardian" else f"\nSay that you have seen it: {origin}/platform/guardian") if origin.startswith("https://") else ""))


class Receivers:
    def __init__(self, db: Any, settings: Any, *, post: Post | None = None):
        self.db, self.store, self._post, self.stand_in = db, ClientStore(db, settings), post or _post, post is not None

    @staticmethod
    def _admin(p: Principal) -> None:
        if not is_platform_admin(p):
            raise ClientError(403, "PLATFORM_ADMIN_REQUIRED", "only a platform administrator sets up receivers of alerts")

    def add(self, p: Principal, *, kind: str, name: str, secret_name: str, target_name: str | None, min_severity: str, step: int = 1,
            after_minutes: int | None = None) -> dict[str, Any]:
        self._admin(p)
        if (step == 2) != (after_minutes is not None):
            raise ClientError(422, "VALIDATION_FAILED", "The second step needs the minutes it waits; the first step does not wait.")
        if (kind == "telegram") != bool(target_name):
            raise ClientError(422, "VALIDATION_FAILED", "Telegram needs the setting of the chat; a webhook needs none")
        self.store.ensure_operator()
        with self.db.scoped(operator_tenant()) as conn:
            r = conn.execute(text(
                "INSERT INTO guardian_receivers (tenant_id, kind, name, secret_name, target_name, min_severity, step, after_minutes, updated_by) VALUES"
                " (:t, :k, :n, :s, :g, :m, :st, :af, :by) ON CONFLICT (tenant_id, name) DO NOTHING RETURNING *"),
                {"t": operator_tenant(), "k": kind, "n": name.strip(), "s": secret_name, "g": target_name, "m": min_severity, "st": step, "af": after_minutes,
                 "by": p.actor_id}).mappings().first()
            if r is None:
                raise ClientError(409, "ALREADY_THERE", "a receiver of this name exists")
            self.store._audit(conn, operator_tenant(), p.actor_id, "guardian.receiver_added", str(r["receiver_id"]), {"kind": kind, "step": step})
            return self.view(dict(r))

    def change(self, p: Principal, receiver_id: str, *, enabled_: bool, min_severity: str, version: int, after_minutes: int | None = None) -> dict[str, Any]:
        """``after_minutes`` left out: as it is. A receiver keeps its step; another step is another receiver."""
        self._admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            if after_minutes is not None and conn.execute(text("SELECT step FROM guardian_receivers WHERE tenant_id=:t AND receiver_id=:r"),
                                                          {"t": operator_tenant(), "r": uuid.UUID(receiver_id)}).scalar() == 1:
                raise ClientError(422, "VALIDATION_FAILED", "The first step does not wait.")
            r = conn.execute(text(
                "UPDATE guardian_receivers SET enabled=:e, min_severity=:m, after_minutes=coalesce(:af, after_minutes), version=version+1, updated_by=:by,"
                " updated_at=clock_timestamp() WHERE tenant_id=:t AND receiver_id=:r AND version=:v RETURNING *"),
                {"e": enabled_, "m": min_severity, "af": after_minutes, "by": p.actor_id, "t": operator_tenant(), "r": uuid.UUID(receiver_id),
                 "v": version}).mappings().first()
            if r is None:
                raise ClientError(409, "VERSION_CONFLICT", "somebody changed this receiver; load it again")
            self.store._audit(conn, operator_tenant(), p.actor_id, "guardian.receiver_changed", receiver_id, {"enabled": enabled_})
            return self.view(dict(r))

    @staticmethod
    def view(r: dict[str, Any], last: dict[str, Any] | None = None) -> dict[str, Any]:
        return {**row(r), "last_delivery": last}

    def list(self, p: Principal) -> dict[str, Any]:
        self._admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            last = {r["receiver_id"]: row(r) for r in conn.execute(text(
                "SELECT DISTINCT ON (receiver_id) receiver_id, result, code, receipt, stand_in, at FROM guardian_deliveries WHERE"
                " tenant_id=:t ORDER BY receiver_id, seq DESC"), {"t": operator_tenant()}).mappings()}
            return {"delivery_enabled": enabled(), "items": [self.view(dict(r), last.get(r["receiver_id"])) for r in conn.execute(text(
                "SELECT * FROM guardian_receivers WHERE tenant_id=:t ORDER BY step, name"), {"t": operator_tenant()}).mappings()]}

    # ---- sending -----------------------------------------------------------------------------------------------
    def _send(self, r: dict[str, Any], words: str) -> tuple[str, str, str | None]:
        """(result, code, receipt). Never raises and never repeats a secret."""
        if not enabled():
            return "not_sent", "DELIVERY_OFF", None
        secret = (os.environ.get(r["secret_name"]) or "").strip()
        target = (os.environ.get(r["target_name"]) or "").strip() if r["target_name"] else None
        if not secret or (r["target_name"] and not target):
            return "not_sent", "SETTING_MISSING", None
        if r["kind"] == "telegram":
            if not _TOKEN.match(secret):
                return "not_sent", "SETTING_INVALID", None
            host, path, body = "api.telegram.org", f"/bot{secret}/sendMessage", {"chat_id": target, "text": words}
        else:
            u = urlsplit(secret)
            if u.scheme != "https" or not u.hostname or u.username or u.port not in (None, 443):
                return "not_sent", "SETTING_INVALID", None
            host, path, body = u.hostname, (u.path or "/") + (f"?{u.query}" if u.query else ""), {"text": words}
        try:
            status, answer = self._post(host, path, body)
        except Exception as e:  # noqa: BLE001 - the text of the error may repeat the address, so only its name is kept
            return "failed", type(e).__name__[:60], None
        if not 200 <= status < 300 or (r["kind"] == "telegram" and answer.get("ok") is not True):
            return "failed", f"HTTP_{status}", None
        mid = (answer.get("result") or {}).get("message_id") if isinstance(answer.get("result"), dict) else None
        return "delivered", "OK", f"message {mid}" if mid is not None else f"status {status}"

    def _store(self, r: dict[str, Any], out: tuple[str, str, str | None], alert: str | None, tenant: str | None) -> None:
        with self.db.scoped(operator_tenant()) as conn:
            conn.execute(text("INSERT INTO guardian_deliveries (tenant_id, receiver_id, alert_id, alert_tenant, result, code, receipt,"
                              " stand_in, step) VALUES (:t, :r, :a, :at, :re, :c, :rc, :s, :st)"),
                         {"t": operator_tenant(), "r": r["receiver_id"], "a": uuid.UUID(alert) if alert else None, "at": tenant,
                          "re": out[0], "c": out[1], "rc": out[2], "s": self.stand_in, "st": r["step"]})

    def test(self, p: Principal, receiver_id: str) -> dict[str, Any]:
        self._admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            r = conn.execute(text("SELECT * FROM guardian_receivers WHERE tenant_id=:t AND receiver_id=:r"),
                             {"t": operator_tenant(), "r": uuid.UUID(receiver_id)}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "receiver not found")
        out = self._send(dict(r), "Test message of the application. Nothing is wrong.")
        self._store(dict(r), out, None, None)
        return {"result": out[0], "code": out[1], "receipt": out[2], "stand_in": self.stand_in}

    def deliver(self, now: datetime | None = None) -> dict[str, int]:
        """Send every notice of an open alert that a receiver did not get yet. One notice, one message. The second step: only what nobody
        has answered in time."""
        at, op = now or datetime.now(timezone.utc), operator_tenant()
        with self.db.scoped(op) as conn:
            rs = [dict(r) for r in conn.execute(text("SELECT * FROM guardian_receivers WHERE tenant_id=:t AND enabled ORDER BY step, name"), {"t": op}).mappings()]
        n = {"delivered": 0, "failed": 0}
        if not rs or not enabled():
            self._tell(rs)
            return n
        waiting = []
        for t in dict.fromkeys([op, *self.store.tenant_ids()]):
            with self.db.scoped(t) as conn:
                waiting += [dict(a) for a in conn.execute(text(  # ``since``: the first notice after a person last saw it, or of all
                    "SELECT alert_id, tenant_id, severity, title, link, notified_at, (SELECT min(e.at) FROM guardian_alert_events e WHERE e.tenant_id=:t AND"
                    " e.alert_id = a.alert_id AND e.event='notified' AND e.seq > coalesce((SELECT max(s.seq) FROM guardian_alert_events s WHERE s.tenant_id=:t"
                    " AND s.alert_id = a.alert_id AND s.event='seen'), 0)) AS since FROM guardian_alerts a WHERE tenant_id=:t AND"
                    " state='open' AND seen_at IS NULL AND severity <> 'info' AND notified_at IS NOT NULL ORDER BY notified_at"
                    " LIMIT 100"), {"t": t}).mappings()]
        for r in rs:
            sent = 0
            for a in waiting:
                if sent >= PER_PASS or AL.RANK[a["severity"]] < AL.RANK[r["min_severity"]]:
                    continue
                waited = int((at - (a["since"] or a["notified_at"])).total_seconds() // 60)
                if r["step"] == 2 and waited < r["after_minutes"]:
                    continue
                with self.db.scoped(op) as conn:
                    had = conn.execute(text(
                        "SELECT count(*) FILTER (WHERE result='delivered'), count(*) FROM guardian_deliveries WHERE tenant_id=:t AND"
                        " receiver_id=:r AND alert_id=:a AND at >= :n"),
                        {"t": op, "r": r["receiver_id"], "a": a["alert_id"], "n": a["notified_at"]}).one()
                if had[0] or had[1] >= TRIES:
                    continue
                out = self._send(r, message(a, waited if r["step"] == 2 else None))
                self._store(r, out, str(a["alert_id"]), a["tenant_id"])
                sent += 1
                n["delivered" if out[0] == "delivered" else "failed"] += 1
                if r["step"] == 2 and out[0] == "delivered":
                    with self.db.scoped(a["tenant_id"]) as conn:  # a client's people read that somebody else was told, not who
                        AL.event(conn, a["tenant_id"], a["alert_id"], "escalated", waited_minutes=waited)
        self._tell(rs)
        return n

    def _tell(self, rs: list[dict[str, Any]]) -> None:
        """Sending that does not work is trouble itself. The receiver that is broken is tried again with each new notice."""
        op, found = operator_tenant(), []
        with self.db.scoped(op) as conn:
            for r in rs if enabled() else []:
                last = conn.execute(text("SELECT result, code, at FROM guardian_deliveries WHERE tenant_id=:t AND receiver_id=:r ORDER BY seq DESC LIMIT :n"),
                                    {"t": op, "r": r["receiver_id"], "n": BROKEN}).all()
                if len(last) == BROKEN and all(x[0] != "delivered" for x in last):
                    found.append(AL.Finding(SOURCE, "alert_delivery.failed", f"alert_delivery:{r['receiver_id']}", "critical", f"Alerts do not reach \"{r['name'][:120]}\"",
                                            f"The last {BROKEN} messages did not arrive ({last[0][1]}, {last[0][2]:%d %b %H:%M} UTC). The alerts themselves stand in the application.",
                                            "Open the receivers, correct the setting on the server, and send a test.", "/platform/guardian/receivers", "receiver", str(r["receiver_id"])))
            if enabled() and not any(r["step"] == 1 for r in rs):
                found.append(AL.Finding(SOURCE, "alert_delivery.nobody", "alert_delivery:nobody", "critical", "Sending of alerts is switched on, and nobody gets them at once",
                                        "No receiver of the first step is switched on.", "Add a receiver, send a test, then switch it on.", "/platform/guardian/receivers"))
            AL.settle(conn, op, SOURCE, found, how="the messages arrive again, or the receiver was switched off")


__all__ = ["Receivers", "enabled", "message"]
