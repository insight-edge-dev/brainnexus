"""The boundary to a payment gateway (T39; migration 0065). No gateway is chosen, no money moves, no card data is accepted.

``PaymentGateway`` is what a real one will have to do. The only implementation is ``StandInGateway``: it signs its events
like a real gateway would, and everything it touches is marked simulated. An event counts only when its signature is right,
it is at most five minutes old, it was never seen before, and it states exactly the amount and currency of a waiting payment.
Only then is a document paid, and only a paid document gives credits. A waiting or failed payment gives nothing.

``BN_PAYMENTS_ENABLED`` is off by default and cannot be switched on in production in this version, because there is no
gateway. While it is off the public address for events answers "not found"; a platform administrator can still play through
a simulated payment, which takes the same way through ``receive``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Protocol

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.environment import canonical_env
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, require_platform_admin
from brain_nexus.core.commercial import invoices, subscriptions
from brain_nexus.core.commercial.common import audit_both, known_client
from brain_nexus.core.notifications import notify

FLAG, SECRET_ENV = "BN_PAYMENTS_ENABLED", "BN_PAYMENT_WEBHOOK_SECRET"
TOLERANCE_S = 300
MAX_BODY = 64 * 1024
TYPES = {"payment.pending": "pending", "payment.failed": "failed", "payment.succeeded": "succeeded"}
ACTOR = "system:payment-gateway"
_SIGNATURE = re.compile(r"^t=(\d{10}),v1=([0-9a-f]{64})$")
_CARD = re.compile(r'"(card|card_number|pan|cvv|cvc|account_number|iban)"\s*:', re.I)


def payments_on(env: Any = None) -> bool:
    e = os.environ if env is None else env
    return e.get(FLAG) == "1" and canonical_env(e.get("BN_ENV")) != "production"


class PaymentGateway(Protocol):
    name: str
    simulated: bool

    def open(self, amount_paisa: int, currency: str, reference: str) -> str: ...

    def verify(self, body: bytes, signature: str | None, now: float) -> bool: ...


class StandInGateway:
    """Behaves like a gateway and moves nothing. Its key lives in this process, or in ``BN_PAYMENT_WEBHOOK_SECRET``."""

    name, simulated = "stand-in", True

    def __init__(self, key: str | None = None):
        self._key = (key or os.environ.get(SECRET_ENV) or secrets.token_urlsafe(32)).encode()

    def open(self, amount_paisa: int, currency: str, reference: str) -> str:
        return f"standin_{uuid.uuid4().hex}"

    def sign(self, body: bytes, at: float) -> str:
        t = f"{int(at):010d}"
        return f"t={t},v1={hmac.new(self._key, t.encode() + b'.' + body, hashlib.sha256).hexdigest()}"

    def verify(self, body: bytes, signature: str | None, now: float) -> bool:
        m = _SIGNATURE.match(signature or "")
        return bool(m and abs(now - int(m[1])) <= TOLERANCE_S and hmac.compare_digest(self.sign(body, int(m[1])), signature or ""))

    def event(self, kind: str, ref: str, amount_paisa: int, currency: str, at: float) -> bytes:
        return json.dumps({"id": f"evt_{uuid.uuid4().hex}", "type": kind, "created": int(at),
                           "payment": {"ref": ref, "amount_paisa": amount_paisa, "currency": currency}}, sort_keys=True).encode()


class Payments:
    def __init__(self, db: Any, settings: Any, gateway: StandInGateway | None = None):
        self.db, self.settings, self.gateway = db, settings, gateway or StandInGateway()

    def ask(self, p: Principal, tenant: str, invoice_id: str) -> dict[str, Any]:
        """Open a simulated payment for an issued invoice. After a failed one this is the next attempt."""
        require_platform_admin(p)
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            inv = invoices.load(conn, tenant, invoice_id, lock=True)
            if inv["kind"] != "INVOICE" or inv["status"] != "ISSUED":
                raise ClientError(409, "NOT_ISSUED", "only an issued invoice can be paid")
            last = conn.execute(text("SELECT state, attempt FROM payment_intents WHERE tenant_id=:t AND invoice_id=:i ORDER BY attempt"
                                     " DESC LIMIT 1"), {"t": tenant, "i": inv["invoice_id"]}).mappings().first()
            if last and last["state"] in ("pending", "succeeded"):
                raise ClientError(409, "PAYMENT_EXISTS", "a payment for this invoice waits already" if last["state"] == "pending"
                                  else "this invoice is paid")
            amount, attempt = invoices.amount_due(inv), (last["attempt"] if last else 0) + 1
            ref = self.gateway.open(amount, inv["currency"], inv["number"])
            conn.execute(text("INSERT INTO payment_intents (tenant_id, invoice_id, gateway, gateway_ref, amount_paisa, currency, attempt,"
                              " created_by) VALUES (:t, :i, :g, :r, :a, :c, :n, :by)"),
                         {"t": tenant, "i": inv["invoice_id"], "g": self.gateway.name, "r": ref, "a": amount, "c": inv["currency"],
                          "n": attempt, "by": p.actor_id})
            invoices.event(conn, tenant, inv["invoice_id"], "payment_waiting", p.actor_id, {"attempt": attempt})
            audit_both(conn, self.settings, tenant, p.actor_id, "commercial.payment_asked", f"invoice:{inv['invoice_id']}",
                       {"amount_paisa": amount, "simulated": True})
            return {"items": invoices.of_client(conn, tenant, client=False)}

    def simulate(self, p: Principal, tenant: str, invoice_id: str, kind: str) -> dict[str, Any]:
        """The stand-in gateway answers: the event is signed and taken in like one from outside."""
        require_platform_admin(p)
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            inv = invoices.load(conn, tenant, invoice_id)
            r = conn.execute(text("SELECT gateway_ref, amount_paisa, currency FROM payment_intents WHERE tenant_id=:t AND invoice_id=:i"
                                  " AND state='pending'"), {"t": tenant, "i": inv["invoice_id"]}).mappings().first()
            if r is None:
                raise ClientError(409, "NO_PAYMENT_WAITS", "no payment waits for this invoice; ask for one first")
            audit_both(conn, self.settings, tenant, p.actor_id, "commercial.payment_simulated", f"invoice:{inv['invoice_id']}", {"answer": kind})
        now = time.time()
        body = self.gateway.event(kind, r["gateway_ref"], int(r["amount_paisa"]), r["currency"], now)
        self.receive(tenant, body, self.gateway.sign(body, now))
        with self.db.scoped(tenant) as conn:
            return {"items": invoices.of_client(conn, tenant, client=False)}

    def receive(self, tenant: str, body: bytes, signature: str | None, *, now: float | None = None) -> dict[str, Any]:
        """One event of the gateway. Nothing of the body is repeated in an answer or a log; only its hash is stored."""
        if len(body) > MAX_BODY:
            raise ClientError(413, "BODY_TOO_LARGE", "the event is too large")
        if not self.gateway.verify(body, signature, time.time() if now is None else now):
            raise ClientError(401, "SIGNATURE_INVALID", "the event is not signed by the gateway, or is too old")
        try:
            raw = body.decode()
            e = json.loads(raw)
            pay = e["payment"]
            eid, kind, ref, amount, cur = str(e["id"]), str(e["type"]), str(pay["ref"]), pay["amount_paisa"], str(pay["currency"])
            at = datetime.fromtimestamp(int(e["created"]), timezone.utc)
            if type(amount) is not int or not 8 <= len(eid) <= 200:
                raise ValueError
        except (ValueError, KeyError, TypeError, OverflowError, OSError):
            raise ClientError(400, "EVENT_INVALID", "the event cannot be read") from None
        if _CARD.search(raw):
            raise ClientError(400, "CARD_DATA_REFUSED", "an event with card or account data is refused; the gateway keeps those")
        sha = hashlib.sha256(body).hexdigest()
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            conn.execute(text("SELECT 1 FROM client_entitlements WHERE tenant_id=:t FOR UPDATE"), {"t": tenant})  # the usual order of locks
            it = conn.execute(text("SELECT * FROM payment_intents WHERE tenant_id=:t AND gateway=:g AND gateway_ref=:r FOR UPDATE"),
                              {"t": tenant, "g": self.gateway.name, "r": ref}).mappings().first()
            to = TYPES.get(kind)
            outcome = ("IGNORED_TYPE" if to is None else "UNKNOWN_PAYMENT" if it is None else
                       "AMOUNT_DIFFERS" if (amount, cur) != (it["amount_paisa"], it["currency"]) else
                       "ALREADY_CLOSED" if it["state"] != "pending" else "STILL_WAITING" if to == "pending" else "ACCEPTED")
            try:
                with conn.begin_nested():
                    conn.execute(text("INSERT INTO payment_events (tenant_id, gateway, event_id, type, gateway_ref, amount_paisa, currency,"
                                      " occurred_at, body_sha256, outcome) VALUES (:t, :g, :e, :k, :r, :a, :c, :at, :h, :o)"),
                                 {"t": tenant, "g": self.gateway.name, "e": eid, "k": kind[:80], "r": ref[:200], "a": amount, "c": cur[:8],
                                  "at": at, "h": sha, "o": outcome})
            except IntegrityError:
                seen = conn.execute(text("SELECT body_sha256 FROM payment_events WHERE gateway=:g AND event_id=:e"),
                                    {"g": self.gateway.name, "e": eid}).scalar()
                if seen != sha:
                    raise ClientError(409, "EVENT_REUSED", "this event id was used for another event") from None
                return {"outcome": "DUPLICATE", "acted": False}
            acted = outcome == "ACCEPTED"
            if acted:
                assert it is not None
                conn.execute(text("UPDATE payment_intents SET state=:s WHERE intent_id=:i"), {"s": to, "i": it["intent_id"]})
                inv = invoices.load(conn, tenant, str(it["invoice_id"]))
                invoices.event(conn, tenant, inv["invoice_id"], "paid" if to == "succeeded" else "payment_failed", ACTOR,
                               {"event": eid, "attempt": it["attempt"], "simulated": True})
                if to == "succeeded":
                    subscriptions.paid(conn, self.settings, tenant, inv, ACTOR)
            if (acted and to == "failed") or outcome in ("AMOUNT_DIFFERS", "ALREADY_CLOSED"):
                notify(conn, tenant, "payment.problem", "warning", "A payment needs attention",
                       "The payment failed; it can be tried again." if acted else "A payment does not fit the invoice; nothing was changed.",
                       "payment", ref[:200], dedup_key=f"payment:{eid}")
            audit_both(conn, self.settings, tenant, ACTOR, "commercial.payment_event", f"payment:{ref[:100]}",
                       {"event": eid, "type": kind[:80], "outcome": outcome, "body_sha256": sha})
        return {"outcome": outcome, "acted": acted}


__all__ = ["FLAG", "PaymentGateway", "Payments", "SECRET_ENV", "StandInGateway", "payments_on"]
