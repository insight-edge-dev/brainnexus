"""Simulated invoices and credit notes of a client (T40; migration 0065).

A document is a draft until a named platform administrator issues it. An issued document never changes: a mistake is corrected
with a credit note, a new document. Whether it is paid is told by its events, which only the payment boundary writes
(``payments``). Every document says that it is simulated; nothing is sent to anybody.

No tax rate is assumed. A draft says "tax: not decided" until a person enters a rate and where it comes from; a document
without a decided tax can be issued, and then states its amount before tax and no total.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, _json, require_platform_admin, row
from brain_nexus.core.commercial.common import audit_both, client_of, half_up, known_client, sees_documents, words

COLS = ("invoice_id, subscription_id, kind, corrects, status, number, period_start, period_end, currency, price_version, lines,"
        " net_paisa, tax_rate_percent, tax_note, tax_paisa, total_paisa, due_on, simulated, created_at, issued_at")
PAYMENT_EVENTS = {"paid": "paid", "payment_waiting": "waiting", "payment_failed": "failed"}


def event(conn: Connection, tenant: str, invoice_id: Any, what: str, actor: str, detail: dict[str, Any] | None = None) -> None:
    conn.execute(text("INSERT INTO client_invoice_events (tenant_id, invoice_id, event, detail, actor_id) VALUES (:t, :i, :e,"
                      " CAST(:d AS jsonb), :a)"), {"t": tenant, "i": invoice_id, "e": what, "d": _json(detail or {}), "a": actor})


def draft(conn: Connection, tenant: str, actor: str, lines: list[dict[str, Any]], *, kind: str = "INVOICE", corrects: Any = None,
          subscription_id: Any = None, period_key: str | None = None, period: tuple[datetime, datetime] | None = None,
          price_version: int | None = None) -> str | None:
    """``lines``: ``{text, quantity, unit_paisa, amount_paisa, effect?}``. ``None``: this period has its document already."""
    net = sum(int(x["amount_paisa"]) for x in lines)
    if any(int(x["quantity"]) * int(x["unit_paisa"]) != int(x["amount_paisa"]) for x in lines):
        raise ValueError("a line does not multiply out")
    if period_key is not None and conn.execute(text("SELECT 1 FROM client_invoices WHERE tenant_id=:t AND period_key=:k AND status"
                                                    " <> 'DISCARDED'"), {"t": tenant, "k": period_key}).first():
        return None
    iid = conn.execute(text(
        "INSERT INTO client_invoices (tenant_id, subscription_id, kind, corrects, period_key, period_start, period_end, currency,"
        " price_version, lines, net_paisa, created_by) VALUES (:t, :s, :k, :c, :pk, :ps, :pe, 'INR', :pv, CAST(:l AS jsonb), :n, :a)"
        " RETURNING invoice_id"),
        {"t": tenant, "s": subscription_id, "k": kind, "c": corrects, "pk": period_key, "ps": period and period[0],
         "pe": period and period[1], "pv": price_version, "l": _json(lines), "n": net, "a": actor}).scalar_one()
    event(conn, tenant, iid, "drafted", actor)
    return str(iid)


def load(conn: Connection, tenant: str, invoice_id: str, *, lock: bool = False) -> dict[str, Any]:
    try:
        iid = uuid.UUID(str(invoice_id))
    except ValueError:
        raise ClientError(404, "NOT_FOUND", "document not found") from None
    r = conn.execute(text(f"SELECT {COLS} FROM client_invoices WHERE tenant_id=:t AND invoice_id=:i" + (" FOR UPDATE" if lock else "")),
                     {"t": tenant, "i": iid}).mappings().first()
    if r is None:
        raise ClientError(404, "NOT_FOUND", "document not found")
    return dict(r)


def amount_due(inv: dict[str, Any]) -> int:
    """What a payment must state: the total, or the amount before tax while no tax is decided."""
    return int(inv["total_paisa"] if inv["total_paisa"] is not None else inv["net_paisa"])


def _view(conn: Connection, tenant: str, r: dict[str, Any], *, client: bool) -> dict[str, Any]:
    events = [row(e) for e in conn.execute(text("SELECT event, detail, actor_id, created_at FROM client_invoice_events WHERE"
                                                " tenant_id=:t AND invoice_id=:i ORDER BY seq"), {"t": tenant, "i": r["invoice_id"]}).mappings()]
    credited = conn.execute(text("SELECT coalesce(sum(net_paisa), 0) FROM client_invoices WHERE tenant_id=:t AND corrects=:i AND"
                                 " status='ISSUED'"), {"t": tenant, "i": r["invoice_id"]}).scalar_one()
    pay = [PAYMENT_EVENTS[e["event"]] for e in events if e["event"] in PAYMENT_EVENTS]
    out = row(r)
    out["tax_rate_percent"] = None if r["tax_rate_percent"] is None else format(Decimal(r["tax_rate_percent"]).normalize(), "f")
    out["lines"] = [{k: x[k] for k in ("text", "quantity", "unit_paisa", "amount_paisa")} for x in r["lines"]]
    out["payment"] = "not_needed" if r["kind"] == "CREDIT_NOTE" else "paid" if "paid" in pay else pay[-1] if pay else "open"
    out["credited_paisa"] = int(credited)
    out["amount_due_paisa"] = amount_due(r)
    out["events"] = [{k: e[k] for k in (("event", "created_at") if client else ("event", "detail", "actor_id", "created_at"))}
                     for e in events if not client or e["event"] not in ("drafted", "changed")]
    return out


def of_client(conn: Connection, tenant: str, *, client: bool) -> list[dict[str, Any]]:
    only = " AND status='ISSUED'" if client else ""
    return [_view(conn, tenant, dict(r), client=client) for r in conn.execute(text(
        f"SELECT {COLS} FROM client_invoices WHERE tenant_id=:t{only} ORDER BY created_at DESC LIMIT 200"), {"t": tenant}).mappings()]


class Invoices:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    # ---- the client ----------------------------------------------------------------------------------------------
    def mine(self, p: Principal) -> dict[str, Any]:
        t = client_of(p)
        if not sees_documents(p):
            raise ClientError(403, "CLIENT_ADMIN_REQUIRED", "only the administrator of the client sees its invoices")
        with self.db.scoped(t) as conn:
            return {"items": of_client(conn, t, client=True)}

    def mine_one(self, p: Principal, invoice_id: str) -> dict[str, Any]:
        t = client_of(p)
        if not sees_documents(p):
            raise ClientError(403, "CLIENT_ADMIN_REQUIRED", "only the administrator of the client sees its invoices")
        with self.db.scoped(t) as conn:
            r = load(conn, t, invoice_id)
            if r["status"] != "ISSUED":
                raise ClientError(404, "NOT_FOUND", "document not found")
            return _view(conn, t, r, client=True)

    # ---- the platform administrator --------------------------------------------------------------------------------
    def list(self, p: Principal, tenant: str) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            return {"items": of_client(conn, tenant, client=False)}

    def _finish(self, conn: Connection, p: Principal, tenant: str, iid: Any, what: str, detail: dict[str, Any]) -> dict[str, Any]:
        event(conn, tenant, iid, what, p.actor_id, detail)
        audit_both(conn, self.settings, tenant, p.actor_id, f"commercial.invoice_{what}", f"invoice:{iid}", detail)
        return {"items": of_client(conn, tenant, client=False)}

    def set_tax(self, p: Principal, tenant: str, invoice_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """The rate comes from a person, with the source. ``rate`` None: not decided (again)."""
        require_platform_admin(p)
        with self.db.scoped(tenant) as conn:
            r = load(conn, tenant, invoice_id, lock=True)
            if r["status"] != "DRAFT":
                raise ClientError(409, "ALREADY_ISSUED", "an issued document never changes; write a credit note")
            rate = body.get("tax_rate_percent")
            note = None if rate is None else words(body.get("tax_note"), "where the tax rate comes from", 3, 300)
            tax = None if rate is None else half_up(Decimal(r["net_paisa"]) * Decimal(str(rate)) / 100)
            conn.execute(text("UPDATE client_invoices SET tax_rate_percent=:r, tax_note=:n, tax_paisa=:x, total_paisa=:s, due_on=:d"
                              " WHERE tenant_id=:t AND invoice_id=:i"),
                         {"r": rate, "n": note, "x": tax, "s": None if tax is None else r["net_paisa"] + tax,
                          "d": body.get("due_on"), "t": tenant, "i": r["invoice_id"]})
            return self._finish(conn, p, tenant, r["invoice_id"], "changed", {"tax_rate_percent": None if rate is None else str(rate),
                                                                              "source": note})

    def issue(self, p: Principal, tenant: str, invoice_id: str) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(tenant) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"bn-invoice-number:{tenant}"})
            r = load(conn, tenant, invoice_id, lock=True)
            if r["status"] != "DRAFT":
                raise ClientError(409, "ALREADY_ISSUED", "this document is not a draft")
            if r["kind"] == "CREDIT_NOTE":
                self._fits(conn, tenant, r["corrects"], int(r["net_paisa"]))
            year = conn.execute(text("SELECT extract(year FROM now() AT TIME ZONE 'Asia/Kolkata')::int")).scalar_one()
            head = f"SIM-{'INV' if r['kind'] == 'INVOICE' else 'CN'}-{year}-"
            n = conn.execute(text("SELECT count(*) FROM client_invoices WHERE tenant_id=:t AND number LIKE :h"),
                             {"t": tenant, "h": head + "%"}).scalar_one()
            number = f"{head}{n + 1:05d}"
            conn.execute(text("UPDATE client_invoices SET status='ISSUED', number=:n, issued_by=:a, issued_at=now() WHERE"
                              " tenant_id=:t AND invoice_id=:i"), {"n": number, "a": p.actor_id, "t": tenant, "i": r["invoice_id"]})
            if r["kind"] == "CREDIT_NOTE":
                event(conn, tenant, r["corrects"], "credited", p.actor_id, {"credit_note": number, "net_paisa": int(r["net_paisa"])})
            return self._finish(conn, p, tenant, r["invoice_id"], "issued", {"number": number})

    def discard(self, p: Principal, tenant: str, invoice_id: str, reason: str) -> dict[str, Any]:
        require_platform_admin(p)
        why = words(reason, "reason", 5)
        with self.db.scoped(tenant) as conn:
            r = load(conn, tenant, invoice_id, lock=True)
            if r["status"] != "DRAFT":
                raise ClientError(409, "ALREADY_ISSUED", "an issued document never disappears; write a credit note")
            conn.execute(text("UPDATE client_invoices SET status='DISCARDED' WHERE tenant_id=:t AND invoice_id=:i"),
                         {"t": tenant, "i": r["invoice_id"]})
            return self._finish(conn, p, tenant, r["invoice_id"], "discarded", {"reason": why})

    @staticmethod
    def _fits(conn: Connection, tenant: str, invoice_id: Any, amount: int) -> dict[str, Any]:
        """The invoice a credit note corrects, when the notes together stay within it. Locks it: two notes never overtake."""
        inv = load(conn, tenant, str(invoice_id), lock=True)
        if inv["kind"] != "INVOICE" or inv["status"] != "ISSUED":
            raise ClientError(409, "NOT_ISSUED", "only an issued invoice is corrected with a credit note; change the draft instead")
        so_far = conn.execute(text("SELECT coalesce(sum(net_paisa), 0) FROM client_invoices WHERE tenant_id=:t AND corrects=:i AND"
                                   " status='ISSUED'"), {"t": tenant, "i": inv["invoice_id"]}).scalar_one()
        if amount <= 0 or so_far + amount > inv["net_paisa"]:
            raise ClientError(409, "CREDIT_NOTE_TOO_LARGE", "the credit notes of an invoice cannot exceed it",
                              {"invoice_paisa": int(inv["net_paisa"]), "credited_paisa": int(so_far)})
        return inv

    def credit_note(self, p: Principal, tenant: str, invoice_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """A draft that takes back part or all of an issued invoice, with the tax rate of that invoice."""
        require_platform_admin(p)
        why, amount = words(body["reason"], "reason", 5), int(body["net_paisa"])
        with self.db.scoped(tenant) as conn:
            inv = self._fits(conn, tenant, invoice_id, amount)
            iid = draft(conn, tenant, p.actor_id, [{"text": f"Correction of {inv['number']}: {why}"[:300], "quantity": 1,
                                                    "unit_paisa": amount, "amount_paisa": amount}], kind="CREDIT_NOTE",
                        corrects=inv["invoice_id"], subscription_id=inv["subscription_id"], price_version=inv["price_version"])
            if inv["tax_rate_percent"] is not None:
                tax = half_up(Decimal(amount) * Decimal(inv["tax_rate_percent"]) / 100)
                conn.execute(text("UPDATE client_invoices SET tax_rate_percent=:r, tax_note=:n, tax_paisa=:x, total_paisa=:s WHERE"
                                  " tenant_id=:t AND invoice_id=CAST(:i AS uuid)"),
                             {"r": inv["tax_rate_percent"], "n": inv["tax_note"], "x": tax, "s": amount + tax, "t": tenant, "i": iid})
            audit_both(conn, self.settings, tenant, p.actor_id, "commercial.credit_note_drafted", f"invoice:{iid}",
                       {"corrects": inv["number"], "net_paisa": amount, "reason": why})
            return {"items": of_client(conn, tenant, client=False)}


def today(conn: Connection) -> date:
    return conn.execute(text("SELECT (now() AT TIME ZONE 'Asia/Kolkata')::date")).scalar_one()


__all__ = ["Invoices", "amount_due", "draft", "event", "load", "of_client", "today"]
