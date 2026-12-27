"""Signed messages to another system of a client when pieces changed (T43, V4C24; migration 0103). Switched off by default.

Three switches have to be on, each set by the operator: ``BN_CLIENT_INTERFACE=1``, ``BN_CLIENT_MESSAGES=1`` with a signing key of at least 32
characters in ``BN_CLIENT_MESSAGES_KEY``, and the general one for requests to outside addresses (``BN_CONNECTOR_EGRESS_ENABLED=1``).

**Where to.** Only to addresses on the list: the client's administrator asks for one, a named person of the operator allows it. Every
sending goes through ``connectors.egress``: https and its usual port only, never a number instead of a name, never a private, local or
otherwise not public address (looked up once and then connected to exactly that one), no redirect, a kill switch, short time limits.

**What.** Only that something changed: the ids of the pieces and the brand of the address. No title, no text, no figure, no person. The other
system then reads with its key. One message per address waits at a time; what changes meanwhile is in the next one.

**Signed.** ``BN-Signature: v1=<hex>`` is HMAC-SHA256 over ``<BN-Timestamp>.<body>`` with the signing key of the address, which is derived and
not stored. The receiver checks it, refuses an old timestamp and remembers the ``message_id``: after a lost answer a message comes twice.

**Repeated.** After 1, 5, 30, 120 and 720 minutes; then it is given up and the client is told. Nothing is lost by it: the list of pieces
still names every change.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import threading
import time
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import text

from brain_nexus.connectors.egress import ENABLE_ENV, ConnectorEgressPolicy, EgressFetcher, EgressRefused, db_kill_switch
from brain_nexus.core import content_index
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, operator_tenant, require_platform_admin, row
from brain_nexus.core.commercial.client_interface import VERSION, ClientInterface, interface_on
from brain_nexus.core.commercial.common import audit_both, known_client, now_utc, words
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.notifications import notify

FLAG, KEY_ENV, CONNECTOR = "BN_CLIENT_MESSAGES", "BN_CLIENT_MESSAGES_KEY", "client_messages"
MAX_TARGETS, MAX_IDS, KEEP_DAYS = 3, 100, 90
AGAIN_MINUTES = (1, 5, 30, 120, 720)
EVERY_S, LEASE_MINUTES = 30.0, 2
NOT_PUBLIC = {"local", "localhost", "internal", "intranet", "lan", "home", "corp", "test", "invalid", "arpa", "onion"}
_LOG = logging.getLogger("brain_nexus.client_messages")
WORDS = {"TIMEOUT": "It did not answer in time.", "HTTP_STATUS": "It answered with an error.", "REDIRECT_REFUSED": "It sends on to another address; that is not followed.",
         "DNS_FAILED": "The name was not found.", "DNS_EMPTY": "The name was not found.", "KILL_SWITCH": "The operator has stopped all messages.", "INTERNAL": "It was not sent because of a fault here; it is tried again.",
         "RESTORED": "A backup was put back, so this message was not sent again. Read the list of pieces once."}


def messages_on(env: Any = None) -> bool:
    e = os.environ if env is None else env
    return (interface_on(e) and e.get(FLAG) == "1" and len(e.get(KEY_ENV) or "") >= 32
            and (e.get(ENABLE_ENV) or "0").strip().lower() in {"1", "true", "yes", "on"})


def signing_key(target_id: str, env: Any = None) -> str:
    own = ((os.environ if env is None else env).get(KEY_ENV) or "").encode()
    if len(own) < 32:
        raise ClientError(409, "MESSAGES_OFF", "the operator has not switched messages on")
    return "bns_" + base64.urlsafe_b64encode(hmac.new(own, f"client-messages:1:{target_id}".encode(), hashlib.sha256).digest()).decode().rstrip("=")


def signature(key: str, timestamp: str, body: bytes) -> str:
    return "v1=" + hmac.new(key.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


def _policy(host: str) -> ConnectorEgressPolicy:
    return ConnectorEgressPolicy.from_dict(CONNECTOR, {"hosts": [host], "methods": ["POST"], "max_redirects": 0, "max_bytes": 65536, "connect_timeout_s": 3,
                                                       "read_timeout_s": 5, "total_timeout_s": 8, "rate_limit": 30})


def checked_address(address: str) -> str:
    """The address as it is stored, or a refusal that says why. Whether its name leads to a public address is looked at with every sending."""
    a = address.strip()
    try:
        u = urlsplit(a)
        host = (u.hostname or "").lower()
        if u.query or u.fragment or "?" in a or "#" in a:
            raise ValueError("no question mark and no #: the signature proves who sends, so no password belongs into the address")
        if u.port is not None:
            raise ValueError("without a port")
        if not a.isascii():
            raise ValueError("without letters such as \u00e4; write them the way a browser sends them")
        if "." not in host or host.rsplit(".", 1)[-1] in NOT_PUBLIC:
            raise ValueError("no name of an own network; only an address in the public web")
        EgressFetcher({CONNECTOR: _policy(host)})._validate_url(a, _policy(host), None)
    except EgressRefused as e:
        raise ClientError(422, "ADDRESS_REFUSED", "address: " + {"SCHEME_REFUSED": "it has to start with https://", "CREDENTIALS_IN_URL": "no name and no password in it",
                                                                "IP_LITERAL_REFUSED": "a name, not a number"}.get(e.code, "this is no address of a web server")) from None
    except ValueError as e:
        said = str(e)
        raise ClientError(422, "ADDRESS_REFUSED", "address: " + (said if said.startswith(("no ", "without")) else "a name of a public web server is needed, not a number")) from None
    return f"https://{host}{u.path or '/'}"


class ClientMessages:
    """``fetcher``: one that may reach exactly this host; tests give a stand-in, nothing else ever does."""

    def __init__(self, db: Any, settings: Any, fetcher: Callable[[str], EgressFetcher] | None = None):
        self.db, self.settings, self.clients = db, settings, ClientStore(db, settings)
        self.fetcher = fetcher or (lambda host: EgressFetcher({CONNECTOR: _policy(host)}, kill_switch=db_kill_switch(db),
                                                                record=lambda _key, _act: None))  # a second person approved this very address

    # ---- what the pages show -----------------------------------------------------------------------------------------------------
    @staticmethod
    def _items(conn: Any, tenant: str) -> list[dict[str, Any]]:
        out = []
        for r in conn.execute(text(
                "SELECT t.target_id, t.name, t.address, t.brand_id, b.name AS brand_name, t.state, t.asked_by, t.asked_at, t.decided_person, t.decided_reason, t.decided_at,"
                " t.stopped_at, (SELECT max(m.ended_at) FROM interface_messages m WHERE m.target_id=t.target_id AND m.state='sent') AS last_sent_at,"
                " (SELECT count(*) FROM interface_messages m WHERE m.target_id=t.target_id AND m.state='sent' AND m.ended_at > now() - interval '30 days') AS sent,"
                " (SELECT count(*) FROM interface_messages m WHERE m.target_id=t.target_id AND m.state='given_up' AND m.ended_at > now() - interval '30 days') AS given_up,"
                " w.attempts AS tries, w.last_code, w.next_at FROM interface_targets t LEFT JOIN brands b ON b.brand_id=t.brand_id AND b.tenant_id=t.tenant_id LEFT JOIN"
                " interface_messages w ON w.target_id=t.target_id AND w.state='waiting' WHERE t.tenant_id=:t ORDER BY t.asked_at DESC LIMIT 50"), {"t": tenant}).mappings():
            x = row(r)
            code = x.pop("last_code")
            out.append({**x, "tries": x["tries"] or 0, "problem": None if not code else WORDS.get(code, "It could not be reached.")})
        return out

    def _view(self, conn: Any, tenant: str) -> dict[str, Any]:
        return {"on": messages_on(), "items": self._items(conn, tenant), "most": MAX_TARGETS,
                "brands": [dict(r) for r in conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id=:t AND status <> 'archived' ORDER BY name, brand_id"),
                                                         {"t": tenant}).mappings()]}

    # ---- the client's administrator ----------------------------------------------------------------------------------------------
    def mine(self, p: Principal) -> dict[str, Any]:
        t = ClientInterface._admin(p)
        with self.db.scoped(t) as conn:
            return self._view(conn, t)

    def ask(self, p: Principal, b: dict[str, Any]) -> dict[str, Any]:
        t = ClientInterface._admin(p)
        if not messages_on():
            raise ClientError(409, "MESSAGES_OFF", "the operator has not switched messages on")
        name, address = words(b["name"], "name", 3, 80), checked_address(b["address"])
        with self.db.scoped(t) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"bn-interface-targets:{t}"})
            if known_client(conn, t) != "active":
                raise ClientError(409, "CLIENT_NOT_ACTIVE", "the client is not active")
            if b["brand_id"] is not None and conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b AND status <> 'archived'"),
                                                          {"t": t, "b": b["brand_id"]}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            open_ = conn.execute(text("SELECT address, brand_id FROM interface_targets WHERE tenant_id=:t AND state IN ('asked', 'allowed')"), {"t": t}).all()
            if (address, b["brand_id"]) in [tuple(r) for r in open_]:
                raise ClientError(409, "ADDRESS_EXISTS", "this address is on the list already")
            if len(open_) >= MAX_TARGETS:
                raise ClientError(409, "TOO_MANY_ADDRESSES", f"at most {MAX_TARGETS} addresses; stop one first")
            tid = conn.execute(text("INSERT INTO interface_targets (tenant_id, brand_id, name, address, asked_by) VALUES (:t, :b, :n, :a, :by) RETURNING target_id"),
                               {"t": t, "b": b["brand_id"], "n": name, "a": address, "by": p.actor_id}).scalar_one()
            audit_both(conn, self.settings, t, p.actor_id, "interface.address_asked", f"interface_target:{tid}", {"name": name, "address": address, "brand": b["brand_id"]})
            return self._view(conn, t)

    def key(self, p: Principal, target_id: str) -> dict[str, Any]:
        """The signing key of an allowed address, for the system behind it. Every look at it is recorded."""
        t = ClientInterface._admin(p)
        with self.db.scoped(t) as conn:
            if conn.execute(text("SELECT state FROM interface_targets WHERE tenant_id=:t AND target_id::text=:i"), {"t": t, "i": target_id}).scalar() != "allowed":
                raise ClientError(404, "NOT_FOUND", "there is no such allowed address")
            key = signing_key(target_id)
            audit_both(conn, self.settings, t, p.actor_id, "interface.signing_key_shown", f"interface_target:{target_id}", {})
        return {"target_id": target_id, "key": key}

    def stop(self, p: Principal, target_id: str) -> dict[str, Any]:
        """Always possible, also while everything is off."""
        t = ClientInterface._admin(p)
        with self.db.scoped(t) as conn:
            self._stop(conn, t, target_id, p.actor_id)
            return self._view(conn, t)

    def _stop(self, conn: Any, tenant: str, target_id: str, by: str) -> None:
        name = conn.execute(text("UPDATE interface_targets SET state='stopped', stopped_by=:a, stopped_at=clock_timestamp() WHERE tenant_id=:t AND target_id::text=:i AND"
                                 " state IN ('asked', 'allowed') RETURNING name"), {"t": tenant, "i": target_id, "a": by}).scalar()
        if name is None:
            raise ClientError(404, "NOT_FOUND", "there is no such address that could be stopped")
        conn.execute(text("UPDATE interface_messages SET state='given_up', last_code='STOPPED', ended_at=clock_timestamp() WHERE tenant_id=:t AND target_id::text=:i AND"
                          " state='waiting'"), {"t": tenant, "i": target_id})
        audit_both(conn, self.settings, tenant, by, "interface.address_stopped", f"interface_target:{target_id}", {"name": name})

    # ---- the operator ------------------------------------------------------------------------------------------------------------
    def all(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        out = []
        for t in self.clients.tenant_ids():
            if t == operator_tenant():
                continue
            with self.db.scoped(t) as conn:
                if items := self._items(conn, t):
                    name = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t"), {"t": t}).scalar_one()
                    out += [{**x, "tenant_id": t, "client_name": name} for x in items]
        out.sort(key=lambda x: (x["state"] != "asked", x["client_name"], x["asked_at"]))
        return {"on": messages_on(), "items": out}

    def decide(self, p: Principal, tenant: str, target_id: str, b: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        if not p.human:
            raise ClientError(403, "HUMAN_REQUIRED", "a person decides which addresses are allowed")
        person, why = words(b["person_name"], "person_name", 3, 120), words(b["reason"], "reason", 5)
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            if b["outcome"] == "stop":
                self._stop(conn, tenant, target_id, p.actor_id)
            else:
                state = "allowed" if b["outcome"] == "allow" else "refused"
                r = conn.execute(text(
                    "UPDATE interface_targets SET state=:s, decided_by=:a, decided_person=:n, decided_reason=:w, decided_at=clock_timestamp(), cursor_at=CASE WHEN :s='allowed'"
                    " THEN clock_timestamp() END WHERE tenant_id=:t AND target_id::text=:i AND state='asked' RETURNING name, address"),
                    {"t": tenant, "i": target_id, "s": state, "a": p.actor_id, "n": person, "w": why}).first()
                if r is None:
                    raise ClientError(409, "ALREADY_DECIDED", "this address does not wait for a decision")
                audit_both(conn, self.settings, tenant, p.actor_id, f"interface.address_{state}", f"interface_target:{target_id}",
                           {"name": r.name, "address": r.address, "person_name": person, "reason": why})
                notify(conn, tenant, "interface.address_decided", "info" if state == "allowed" else "warning", f"The address for {r.name} was {state}", why,
                       "interface_target", target_id, dedup_key=f"interface-target:{target_id}:{state}")
        return self.all(p)

    # ---- the loop ----------------------------------------------------------------------------------------------------------------
    def collect(self, tenant: str) -> int:
        """One message per address with something new, while none of it waits. The place that was read moves in the same transaction."""
        from brain_nexus.core.content_items import ContentCenter

        with self.db.scoped(tenant) as conn:
            if conn.execute(text("SELECT 1 FROM interface_targets WHERE tenant_id=:t AND state='allowed' LIMIT 1"), {"t": tenant}).first() is None or known_client(
                    conn, tenant) != "active":
                return 0
        content_index.refresh(ContentCenter(self.db, self.settings), tenant)
        made = 0
        with self.db.scoped(tenant) as conn:
            for x in conn.execute(text("SELECT target_id, brand_id, cursor_at, cursor_id FROM interface_targets t WHERE tenant_id=:t AND state='allowed' AND NOT EXISTS (SELECT 1"
                                       " FROM interface_messages m WHERE m.target_id=t.target_id AND m.state='waiting') FOR UPDATE SKIP LOCKED"), {"t": tenant}).all():
                new = conn.execute(text(
                    "SELECT content_id, indexed_at FROM content_index WHERE tenant_id=:t AND brand_id IS NOT NULL AND (CAST(:b AS text) IS NULL OR brand_id=:b) AND"
                    " (indexed_at, content_id) > (:at, :c) ORDER BY indexed_at, content_id LIMIT :n"),
                    {"t": tenant, "b": x.brand_id, "at": x.cursor_at, "c": x.cursor_id, "n": MAX_IDS}).all()
                if not new:
                    continue
                mid = str(uuid.uuid4())
                body = {"schema_version": VERSION, "message_id": mid, "kind": "pieces.changed", "client_id": tenant, "brand_id": x.brand_id, "made_at": format_utc(now_utc()),
                        "piece_ids": [r.content_id for r in new]}
                conn.execute(text("INSERT INTO interface_messages (message_id, tenant_id, target_id, body) VALUES (CAST(:m AS uuid), :t, :i, CAST(:b AS jsonb))"),
                             {"m": mid, "t": tenant, "i": x.target_id, "b": json.dumps(body)})
                conn.execute(text("UPDATE interface_targets SET cursor_at=:at, cursor_id=:c WHERE target_id=:i"),
                             {"at": new[-1].indexed_at, "c": new[-1].content_id, "i": x.target_id})
                made += 1
            conn.execute(text("DELETE FROM interface_messages WHERE tenant_id=:t AND state <> 'waiting' AND ended_at < now() - make_interval(days => :d)"),
                         {"t": tenant, "d": KEEP_DAYS})
        return made

    def send(self, tenant: str) -> dict[str, int]:
        """Everything that is due, each claimed before it goes out, so two processes never send the same one at once."""
        done = {"sent": 0, "again": 0, "given_up": 0}
        for _ in range(MAX_TARGETS):
            with self.db.scoped(tenant) as conn:
                if known_client(conn, tenant) != "active":
                    return done
                m = conn.execute(text(
                    "UPDATE interface_messages m SET attempts=attempts + 1, next_at=clock_timestamp() + make_interval(mins => :l) FROM interface_targets t WHERE m.message_id=("
                    "SELECT w.message_id FROM interface_messages w JOIN interface_targets g ON g.target_id=w.target_id AND g.state='allowed' WHERE w.tenant_id=:t AND"
                    " w.state='waiting' AND w.next_at <= clock_timestamp() ORDER BY w.next_at LIMIT 1 FOR UPDATE OF w SKIP LOCKED) AND t.target_id=m.target_id RETURNING"
                    " m.message_id::text AS id, m.target_id::text AS target, m.body, m.attempts, t.address, t.name"), {"t": tenant, "l": LEASE_MINUTES}).mappings().first()
            if m is None:
                return done
            done[self._finish(tenant, m, self._post(m))] += 1
        return done

    def _post(self, m: Any) -> str | None:
        """None: it was received. Otherwise why not."""
        body, stamp = json.dumps(m["body"], ensure_ascii=False).encode(), str(int(time.time()))
        try:
            self.fetcher(urlsplit(m["address"]).hostname or "").fetch(CONNECTOR, m["address"], method="POST", json_body=m["body"], correlation_id=f"client-message-{m['id']}", secret_headers={
                "BN-Message-Id": m["id"], "BN-Timestamp": stamp, "BN-Signature": signature(signing_key(m["target"]), stamp, body)})
        except EgressRefused as e:  # any 2xx is a receipt, whatever the answer looks like
            if e.status is None or e.code == "REDIRECT_REFUSED":
                return e.code[:64]
            return None if 200 <= e.status < 300 else "HTTP_STATUS"
        except Exception as e:  # noqa: BLE001 - a fault of ours is a failed attempt, never a lost message
            _LOG.warning("a message was not sent: %s", type(e).__name__)
            return "INTERNAL"
        return None

    def _finish(self, tenant: str, m: Any, why: str | None) -> str:
        held = why in ("KILL_SWITCH", "EGRESS_DISABLED", "INTERNAL")  # not the fault of the address: the attempt does not count
        tries = m["attempts"] - held
        over = why is not None and not held and tries > len(AGAIN_MINUTES)
        with self.db.scoped(tenant) as conn:
            if why is None or over:
                ended = conn.execute(text("UPDATE interface_messages SET state=:s, last_code=:c, ended_at=clock_timestamp() WHERE message_id::text=:i AND state='waiting'"),
                             {"i": m["id"], "s": "given_up" if over else "sent", "c": why}).rowcount
                over = over and ended == 1  # stopped while it was on its way: nobody needs to hear of it
            else:
                conn.execute(text("UPDATE interface_messages SET attempts=:n, last_code=:c, next_at=:at WHERE message_id::text=:i AND state='waiting'"),
                             {"i": m["id"], "n": tries, "c": why, "at": now_utc() + timedelta(minutes=5 if held else AGAIN_MINUTES[tries - 1])})
            if over:
                notify(conn, tenant, "interface.message_given_up", "warning", f"{m['name']} did not receive a message",
                       f"{WORDS.get(why or '', 'It could not be reached.')} Nothing is lost: the list of pieces names every change. Later changes are sent again.",
                       "interface_target", m["target"], dedup_key=f"interface-given-up:{m['target']}:{now_utc().date()}")
        return "sent" if why is None else "given_up" if tries > len(AGAIN_MINUTES) and not held else "again"

    def run(self, *, remind: bool = True) -> dict[str, int]:
        """One pass over every client. A client that fails does not stop the others."""
        done = {"clients": 0, "failed": 0, "ended": 0, "reminded": 0, "made": 0, "sent": 0, "again": 0, "given_up": 0}
        if not interface_on():
            return done
        keys, sends = ClientInterface(self.db, self.settings), messages_on()
        for t in self.clients.tenant_ids():
            if t == operator_tenant():
                continue
            done["clients"] += 1
            try:
                if remind:
                    with self.db.scoped(t) as conn:
                        done["ended"] += keys.settle(conn, t)
                        done["reminded"] += keys.remind(conn, t)
                if sends:
                    done["made"] += self.collect(t)
                    for k, n in self.send(t).items():
                        done[k] += n
            except Exception as e:  # noqa: BLE001
                done["failed"] += 1
                _LOG.warning("the pass over the systems of a client failed: %s", type(e).__name__)
        return done


def start_interface_loop(db: Any, settings: Any, stop: threading.Event, get: Callable[[str], str | None] = os.environ.get) -> threading.Thread | None:
    """In the core worker. Without the switch there is no loop at all."""
    if db is None or get("BN_CLIENT_INTERFACE") != "1":
        return None

    def loop() -> None:
        own, reminded = ClientMessages(db, settings), 0.0
        while not stop.is_set():
            hourly = time.monotonic() - reminded > 3600 or not reminded
            try:
                own.run(remind=hourly)
                reminded = time.monotonic() if hourly else reminded
            except Exception as e:  # noqa: BLE001 - the loop must survive a restart of the database
                _LOG.warning("the pass over the systems of the clients failed: %s", type(e).__name__)
            stop.wait(EVERY_S)

    t = threading.Thread(target=loop, name="client-interface", daemon=True)
    t.start()
    return t


__all__ = ["ClientMessages", "FLAG", "KEY_ENV", "checked_address", "messages_on", "signature", "signing_key", "start_interface_loop"]
