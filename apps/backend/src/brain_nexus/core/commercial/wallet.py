"""A client's credits (T35, T36). One wallet per client in the ledger of 0009, extended by 0065; the money of a supplier is
not in it. The rules:

* Work holds its credits when it starts, under a row lock: ``held``. When the piece is delivered they are used, when it is
  not they come back; database triggers do this at the end of the run, in its own transaction, once.
* Credits that end first are used first. What is left of them at their end leaves the wallet as an ``expiry`` entry.
* A refund or a correction is a new entry by a named person. Nothing in the ledger ever changes.
* A failed supplier order costs us, never the client.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, NoReturn

from sqlalchemy import Connection, text

from brain_nexus.agents.central_brain import credit_ledger as cl
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, require_platform_admin, row
from brain_nexus.core.commercial.common import MICRO, PIPELINES, WORK_UNITS, audit_both, known_client, now_utc, words

_ORDER = {"expiry": 0, "grant": 1, "reserve": 2, "settle": 3, "release": 3, "adjustment": 4}
PIECES = {**PIPELINES, **WORK_UNITS}
KIND_TEXT = {"included": "credits of the plan", "trial": "credits of the trial", "promotional": "extra credits as a gift",
             "add_on": "credits bought in addition", "manual": "credits given by the platform"}


class Lot:
    def __init__(self, gid: str, left: int, ends: datetime | None, kind: str | None):
        self.id, self.left, self.ends, self.kind = gid, left, ends, kind


def lots(entries: list[dict[str, Any]]) -> list[Lot]:
    """What is left of each grant, worked out from the entries alone. Its sum is always the available balance."""
    out: list[Lot] = []
    drawn: dict[str, list[tuple[Lot, int]]] = {}

    def draw(n: int) -> list[tuple[Lot, int]]:
        got = []
        for lot in sorted(out, key=lambda x: (x.ends is None, x.ends.timestamp() if x.ends else 0)):
            take = min(lot.left, n)
            if take > 0:
                lot.left -= take
                n -= take
                got.append((lot, take))
        return got

    def back(rid: str, n: int) -> None:
        for i in range(len(drawn.get(rid, [])) - 1, -1, -1):
            lot, had = drawn[rid][i]
            give = min(had, n)
            lot.left += give
            n -= give
            drawn[rid][i] = (lot, had - give)

    for e in sorted(entries, key=lambda e: (e["created_at"], _ORDER[e["kind"]])):
        n, rid = int(e["available_delta"]), str(e["reservation_id"])
        if e["kind"] == "grant":
            out.append(Lot(str(e["transaction_id"]), n, e["expires_at"], e["grant_kind"]))
        elif e["kind"] == "reserve":
            drawn[rid] = draw(-n)
        elif e["kind"] in ("settle", "release") or (e["kind"] == "adjustment" and e["reservation_id"]):
            back(rid, n)
        elif e["kind"] == "expiry":
            next(x for x in out if x.id == str(e["expires_grant"])).left += n
        elif n > 0:
            out.append(Lot(str(e["transaction_id"]), n, None, "manual"))
        else:
            draw(-n)
    return out


def _entries(conn: Connection, tenant: str) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(
        "SELECT transaction_id, reservation_id, kind, available_delta, reserved_delta, consumed_delta, granted_delta, reason,"
        " grant_kind, expires_at, expires_grant, created_at FROM credit_ledger_entries WHERE tenant_id=:t AND brand_id IS NULL"),
        {"t": tenant}).mappings()]


def expire_due(conn: Connection, tenant: str, now: datetime) -> int:
    """Take credits whose end has passed out of the wallet. Returns how many microcredits ended."""
    if conn.execute(text("SELECT 1 FROM credit_ledger_entries WHERE tenant_id=:t AND brand_id IS NULL AND kind='grant' AND"
                         " expires_at <= :n LIMIT 1"), {"t": tenant, "n": now}).first() is None:
        return 0
    w = cl.get_wallet(conn, tenant, None, lock=True)
    assert w is not None
    ended = 0
    for lot in lots(_entries(conn, tenant)):
        if lot.ends is None or lot.ends > now or lot.left <= 0:
            continue
        d = (-lot.left, -lot.left, 0, 0)
        cl._entry(conn, w, "expiry", f"expiry:{lot.id}:{uuid.uuid4().hex[:12]}", d, "system:credits",
                  f"{KIND_TEXT.get(lot.kind or '', 'credits')} ended", None, expires_grant=uuid.UUID(lot.id))
        cl._apply(conn, w["wallet_id"], d)
        ended += lot.left
    return ended


def give(conn: Connection, tenant: str, amount: int, key: str, actor: str, kind: str, reason: str,
         ends: datetime | None = None) -> bool:
    """Once per key. ``False``: given before."""
    r = cl.grant(conn, tenant, None, amount, key, actor, reason=reason, grant_kind=kind, expires_at=ends)
    if r["decision"] == "DENIED":
        raise ClientError(422, "VALIDATION_FAILED", r["reason"])
    return r["decision"] == "GRANTED"


def available(conn: Connection, tenant: str) -> int:
    w = cl.get_wallet(conn, tenant, None)
    return int(w["available_microcredits"]) if w else 0


def hold(conn: Connection, tenant: str, brand: str, key: str, amount: int, actor: str, *, work_kind: str, pipeline: str,
         price_version: int) -> dict[str, Any]:
    """Hold the credits of one piece. ``ClientError`` when they are not there: then nothing was written."""
    cl.open_wallet(conn, tenant, None, "system:credits")
    r = cl.reserve(conn, tenant, None, amount, f"run:{key}", actor, used_by_brand_id=brand, work_kind=work_kind,
                   pipeline=pipeline, price_version=price_version)
    if r["decision"] in ("RESERVED", "DUPLICATE"):
        return r
    refuse(conn, tenant, amount, r)


def refuse(conn: Connection, tenant: str, amount: int, r: dict[str, Any]) -> NoReturn:
    """Why the ledger did not hold the credits, in the words of a page."""
    if r["decision"] == "HELD_OVER_RESERVATION":
        raise ClientError(402, "CLIENT_CREDITS_USED_UP", "the client's credits are not enough for this piece",
                          {"needed": amount, "available": available(conn, tenant)})
    if r["decision"] == "HELD_OVER_BRAND_LIMIT":
        raise ClientError(402, "BRAND_CREDITS_USED_UP", "the brand has reached its limit of credits for this month",
                          {"needed": amount, "available": r["available_microcredits"]})
    raise ClientError(409, "CREDITS_REFUSED", r["reason"])


def used_by(conn: Connection, tenant: str, brand: str, start: Any, end: Any) -> list[dict[str, Any]]:
    """What the client's credits of one brand were used for in a window. The transaction is scoped to the client, not to the brand."""
    return [{"work": PIECES.get(r.pipeline, r.pipeline), "count": int(r.n), "microcredits": int(r.used)} for r in conn.execute(text(
        "SELECT pipeline, sum(CASE WHEN unit_microcredits IS NULL THEN 1 ELSE settled_microcredits / unit_microcredits END) AS n, sum(settled_microcredits) AS used FROM credit_reservations WHERE tenant_id=:t AND brand_id"
        " IS NULL AND used_by_brand_id=:b AND state='SETTLED' AND settled_microcredits > 0 AND closed_at >= CAST(:s AS timestamptz) AND closed_at <"
        " CAST(:e AS timestamptz) GROUP BY pipeline ORDER BY pipeline"), {"t": tenant, "b": brand, "s": start, "e": end})]


def release(conn: Connection, tenant: str, key: str, actor: str) -> None:
    """Give a hold back when its work never came into being."""
    cl.get_wallet(conn, tenant, None, lock=True)  # the wallet first, like everybody else
    cl.settle(conn, tenant, None, f"run:{key}", None, "cancelled", actor)


def wallet_view(conn: Connection, tenant: str, *, since: datetime | None, limit: int = 100, brands: frozenset[str] | None = None) -> dict[str, Any]:
    """The client's credits in the words of a page. Holds nothing of a supplier's cost. ``brands``: only their pieces are listed; the totals
    stay those of the client."""
    w = cl.get_wallet(conn, tenant, None)
    if w is None:
        return {"exists": False, "available_microcredits": None, "held_microcredits": None, "used_microcredits": None,
                "used_this_period_microcredits": None, "ending": [], "entries": [], "holds": [], "balanced": None}
    es = _entries(conn, tenant)
    holds = {str(r["reservation_id"]): dict(r) for r in conn.execute(text(
        "SELECT reservation_id, amount_microcredits, state, settled_microcredits, used_by_brand_id, pipeline, price_version,"
        " work_kind, parent_reservation_id, unit, quantity, created_at, closed_at FROM credit_reservations WHERE tenant_id=:t AND brand_id IS NULL"),
        {"t": tenant}).mappings()}
    seen = {k: h for k, h in holds.items() if brands is None or h["used_by_brand_id"] in brands}
    left = lots(es)
    refunds: dict[str, int] = {}
    for e in es:
        if e["kind"] == "adjustment" and e["reservation_id"]:
            refunds[str(e["reservation_id"])] = refunds.get(str(e["reservation_id"]), 0) + int(e["available_delta"])

    def entry(e: dict[str, Any]) -> dict[str, Any]:
        h = holds.get(str(e["reservation_id"])) or {}
        return row({"entry_id": e["transaction_id"], "kind": e["kind"], "available_change": int(e["available_delta"]),
                    "held_change": int(e["reserved_delta"]), "used_change": int(e["consumed_delta"]), "reason": e["reason"],
                    "grant_kind": e["grant_kind"], "ends_at": e["expires_at"], "brand_id": h.get("used_by_brand_id"),
                    "piece": PIECES.get(h.get("pipeline") or "", h.get("pipeline")), "price_version": h.get("price_version"),
                    "hold_id": e["reservation_id"], "created_at": e["created_at"]})

    newest = sorted((e for e in es if brands is None or str(e["reservation_id"]) in seen), key=lambda e: (e["created_at"], _ORDER[e["kind"]]), reverse=True)[:limit]
    return {"exists": True, "available_microcredits": int(w["available_microcredits"]),
            "held_microcredits": int(w["reserved_microcredits"]), "used_microcredits": int(w["consumed_microcredits"]),
            "used_this_period_microcredits": sum(int(e["consumed_delta"]) for e in es if since is None or e["created_at"] >= since),
            "ending": [row({"microcredits": x.left, "ends_at": x.ends, "kind": x.kind}) for x in
                       sorted((x for x in left if x.ends is not None and x.left > 0), key=lambda x: x.ends or now_utc())],
            "entries": [entry(e) for e in newest],
            "holds": [row({**h, "piece": PIECES.get(h["pipeline"], h["pipeline"]), "refunded_microcredits": refunds.get(k, 0)})
                      for k, h in sorted(seen.items(), key=lambda kv: kv[1]["created_at"], reverse=True)[:limit]],
            "balanced": cl.reconcile(w, es)["state"] == "BALANCED" and sum(x.left for x in left) == int(w["available_microcredits"])}


class WalletDesk:
    """What a platform administrator does by hand. Every action names a reason and is in both audit chains."""

    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    def view(self, p: Principal, tenant: str) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            return wallet_view(conn, tenant, since=None, limit=300)

    def _done(self, conn: Connection, p: Principal, tenant: str, event: str, ref: str, detail: dict[str, Any]) -> dict[str, Any]:
        audit_both(conn, self.settings, tenant, p.actor_id, event, ref, detail)
        return wallet_view(conn, tenant, since=None, limit=300)

    def give(self, p: Principal, tenant: str, body: dict[str, Any], key: str) -> dict[str, Any]:
        require_platform_admin(p)
        why = words(body["reason"], "reason", 5)
        ends = body.get("ends_at")
        if ends is not None and ends <= now_utc():
            raise ClientError(422, "VALIDATION_FAILED", "the end of the credits lies in the past")
        with self.db.scoped(tenant) as conn:
            if known_client(conn, tenant) == "archived":
                raise ClientError(409, "CLIENT_ARCHIVED", "an archived client gets no credits")
            if not give(conn, tenant, body["microcredits"], f"desk:{key}", p.actor_id, body["kind"], why, ends):
                return wallet_view(conn, tenant, since=None, limit=300)
            return self._done(conn, p, tenant, "commercial.credits_given", f"credits:{tenant}",
                              {"microcredits": body["microcredits"], "kind": body["kind"], "reason": why})

    def correct(self, p: Principal, tenant: str, body: dict[str, Any], key: str) -> dict[str, Any]:
        """A correction of the balance, up or down, by a new entry. Never below what is free."""
        require_platform_admin(p)
        why, n = words(body["reason"], "reason", 5), int(body["microcredits"])
        if n == 0:
            raise ClientError(422, "VALIDATION_FAILED", "a correction of zero changes nothing")
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            w = cl.get_wallet(conn, tenant, None, lock=True)
            if w is None:
                raise ClientError(409, "NO_WALLET", "this client has no credits yet")
            if int(w["available_microcredits"]) + n < 0:
                raise ClientError(409, "NOT_ENOUGH_CREDITS", "the correction is larger than the free credits",
                                  {"available": int(w["available_microcredits"])})
            d = (n, n, 0, 0)
            if cl._entry(conn, w, "adjustment", f"desk:{key}", d, p.actor_id, why, None) is None:
                return wallet_view(conn, tenant, since=None, limit=300)
            cl._apply(conn, w["wallet_id"], d)
            return self._done(conn, p, tenant, "commercial.credits_corrected", f"credits:{tenant}", {"microcredits": n, "reason": why})

    def _hold_row(self, conn: Connection, tenant: str, hold_id: str) -> dict[str, Any]:
        try:
            hid = uuid.UUID(hold_id)
        except ValueError:
            raise ClientError(404, "NOT_FOUND", "there is no such piece") from None
        r = conn.execute(text("SELECT * FROM credit_reservations WHERE reservation_id=:r AND tenant_id=:t AND brand_id IS NULL"),
                         {"r": hid, "t": tenant}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "there is no such piece")
        return dict(r)

    def refund(self, p: Principal, tenant: str, hold_id: str, body: dict[str, Any], key: str) -> dict[str, Any]:
        require_platform_admin(p)
        why, n = words(body["reason"], "reason", 5), int(body["microcredits"])
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            w = cl.get_wallet(conn, tenant, None, lock=True)
            h = self._hold_row(conn, tenant, hold_id)
            if conn.execute(text("SELECT 1 FROM credit_ledger_entries WHERE tenant_id=:t AND idempotency_key=:k"),
                            {"t": tenant, "k": f"desk:{key}"}).first():
                return wallet_view(conn, tenant, since=None, limit=300)
            back = conn.execute(text("SELECT coalesce(sum(available_delta), 0) FROM credit_ledger_entries WHERE reservation_id=:r"
                                     " AND kind='adjustment'"), {"r": h["reservation_id"]}).scalar_one()
            if h["state"] != "SETTLED" or n <= 0 or back + n > h["settled_microcredits"]:
                raise ClientError(409, "REFUND_TOO_LARGE", "only credits that this piece used can come back",
                                  {"used": h["settled_microcredits"] or 0, "refunded": int(back)})
            assert w is not None
            d = (0, n, 0, -n)
            cl._entry(conn, w, "adjustment", f"desk:{key}", d, p.actor_id, why, None, h["reservation_id"])
            cl._apply(conn, w["wallet_id"], d)
            return self._done(conn, p, tenant, "commercial.credits_refunded", f"credits:{hold_id}", {"microcredits": n, "reason": why})

    def let_go(self, p: Principal, tenant: str, hold_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Give back a hold whose work ended without telling anybody. Refused while the work still exists and goes on."""
        require_platform_admin(p)
        why = words(body["reason"], "reason", 5)
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            cl.get_wallet(conn, tenant, None, lock=True)
            h = self._hold_row(conn, tenant, hold_id)
            if h["state"] != "RESERVED":
                raise ClientError(409, "ALREADY_CLOSED", "these credits are not held any more")
            from brain_nexus.core.commercial.work_credits import still_going

            key = h["idempotency_key"].removeprefix("run:")
            going = conn.execute(text(
                "SELECT 1 FROM automation_runs WHERE tenant_id=:t AND idempotency_key=:k AND status IN ('queued', 'running',"
                " 'awaiting_approval') UNION ALL SELECT 1 FROM brain_executions WHERE tenant_id=:t AND idempotency_key=:k AND"
                " status IN ('RECEIVED', 'PLANNED', 'RUNNING', 'AWAITING_APPROVAL')"), {"t": tenant, "k": key}).first()
            if going is not None or still_going(conn, tenant, h["idempotency_key"]):
                raise ClientError(409, "WORK_GOES_ON", "the piece is still being made or waits for approval; stop it first")
            r = cl.settle(conn, tenant, None, h["idempotency_key"], None, "cancelled", p.actor_id)
            if r["decision"] != "RELEASED":
                raise ClientError(409, "ALREADY_CLOSED", "these credits are not held any more")
            return self._done(conn, p, tenant, "commercial.credits_let_go", f"credits:{hold_id}", {"reason": why})


__all__ = ["Lot", "MICRO", "WalletDesk", "available", "expire_due", "give", "hold", "lots", "release", "wallet_view"]
