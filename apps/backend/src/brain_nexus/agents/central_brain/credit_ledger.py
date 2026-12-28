"""W30 NEXUS credit ledger: pure rules + SQL helpers (sandbox, SYNTHETIC TEST CREDITS ONLY).

Credits are a separate ledger from the provider budget (``spend_*`` tables, cap 0, unchanged). Nothing here bills,
collects a payment, issues an invoice, buys a top-up or holds a commercial price.

Tables (migration ``0009_credit_ledger``; forced RLS, brand-scoped):

* ``credit_wallets``: one checked balance row per brand, kept in the SAME transaction as its ledger entries.
  ``granted = available + reserved + consumed`` and every column ``>= 0`` are CHECK constraints, so a concurrent
  task can never overspend: :func:`reserve` takes the row lock (``FOR UPDATE``) and debits with a conditional
  ``UPDATE ... WHERE available >= amount``; the CHECK is the last backstop.
* ``credit_reservations``: one row per reservation, ``UNIQUE (tenant_id, idempotency_key)``; only
  ``RESERVED -> SETTLED | RELEASED`` may change (trigger). ``spend_reservation_id`` references
  ``spend_reservations`` where a provider reservation exists; ``usage_record_id`` is a nullable text reference to a
  W29 usage record (no foreign key, W29 owns that table).
* ``credit_ledger_entries``: append-only (GRANT SELECT, INSERT; UPDATE/DELETE/TRUNCATE refused by triggers).
  ``transaction_id`` is a server-generated UUID (``gen_random_uuid()``); ``UNIQUE (tenant_id, idempotency_key)``;
  one terminal entry (settle or release) per reservation.
* ``credit_price_book``: append-only, versioned per unit; ``rate_status`` is ``SYNTHETIC`` (labelled, a positive
  synthetic rate) or ``PENDING_OWNER`` (rate NULL). ``commercial`` is always false; ``effective_from >=
  recorded_at`` (prospective only). An entry is used for pricing only after a named human approved its run.

Mission 45 (migration 0065): a wallet without a brand is the client's own (``brand=None``; contract K20 allows it), with the
entries ``adjustment`` (a refund, or a correction by a named person) and ``expiry``. Its rules are in ``core.commercial.wallet``.

Reconciliation compares the sums of the entries with the balance row and reports discrepancies; it never fixes.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

RATE_STATUSES = ("SYNTHETIC", "PENDING_OWNER")
GROSS_SPREAD_LABEL = "gross spread per unit (rate minus synthetic supplier cost); NOT net profit"
NET_PROFIT_UNKNOWN = "UNKNOWN: overheads, taxes, fees, refunds and allocation are not modelled; never derived here"
DELTAS = ("granted_delta", "available_delta", "reserved_delta", "consumed_delta")
BALANCE_COLS = ("granted_microcredits", "available_microcredits", "reserved_microcredits", "consumed_microcredits")


# ---- pure rules -------------------------------------------------------------------------------------------
def price_entry_errors(e: dict[str, Any]) -> list[str]:
    """No negative or undefined rate: SYNTHETIC needs a positive integer rate; PENDING_OWNER has none."""
    errs: list[str] = []
    st, rate, cost = e.get("rate_status"), e.get("rate_microcredits"), e.get("supplier_cost_microcredits")
    if st not in RATE_STATUSES:
        errs.append(f"{e.get('unit_key')}: rate_status must be SYNTHETIC or PENDING_OWNER (no commercial price)")
    if st == "SYNTHETIC" and (not isinstance(rate, int) or isinstance(rate, bool) or rate <= 0):
        errs.append(f"{e.get('unit_key')}: a synthetic rate must be a positive integer (no negative/undefined rate)")
    if st == "PENDING_OWNER" and rate is not None:
        errs.append(f"{e.get('unit_key')}: a PENDING_OWNER entry has no rate (the owner sets it)")
    if cost is not None and (not isinstance(cost, int) or isinstance(cost, bool) or cost < 0):
        errs.append(f"{e.get('unit_key')}: supplier cost must be a non-negative integer or unknown")
    return errs


def _dt(v: Any) -> datetime:
    return v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def prospective_errors(e: dict[str, Any], as_of: str) -> list[str]:
    """A price change applies prospectively only: never back-dated before the moment it is recorded."""
    if _dt(e["effective_from"]) < _dt(as_of):
        return [f"{e['unit_key']}: effective_from {e['effective_from']} is before {as_of} (prospective only)"]
    return []


def next_version(book: list[dict[str, Any]], unit_key: str) -> int:
    return max((int(b["version"]) for b in book if b["unit_key"] == unit_key), default=0) + 1


def rate_at(book: list[dict[str, Any]], unit_key: str, at: str) -> dict[str, Any] | None:
    """The approved entry in force at ``at`` (latest effective_from <= at, then highest version). Unapproved or
    PENDING_OWNER entries never price anything; no entry -> None (MISSING, never zero)."""
    cands = [b for b in book if b["unit_key"] == unit_key and b.get("approval_decision") == "GO"
             and b.get("rate_status") == "SYNTHETIC" and _dt(b["effective_from"]) <= _dt(at)]
    if not cands:
        return None
    return max(cands, key=lambda b: (_dt(b["effective_from"]), int(b["version"])))


def gross_spread(rate: int | None, supplier_cost: int | None) -> dict[str, Any]:
    """Gross spread is not net profit: the spread is labelled and net profit stays UNKNOWN."""
    spread = None if rate is None or supplier_cost is None else rate - supplier_cost
    return {"gross_spread_microcredits": spread, "label": GROSS_SPREAD_LABEL,
            "status": "COMPUTED" if spread is not None else "MISSING: rate or supplier cost unknown",
            "net_profit_microcredits": None, "net_profit_status": NET_PROFIT_UNKNOWN, "synthetic": True}


def client_price_view(e: dict[str, Any]) -> dict[str, Any]:
    """What a client principal may see of a price-book entry: never the supplier cost or the spread."""
    return {k: e.get(k) for k in ("entry_id", "unit_key", "version", "rate_status", "rate_microcredits",
                                  "effective_from", "approval_decision", "synthetic")} | {
        "supplier_cost_microcredits": None, "supplier_cost_visibility": "REDACTED_FOR_CLIENT"}


def reconcile(wallet: dict[str, Any] | None, entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Entries must sum to the balance row. Discrepancies are reported, never auto-fixed."""
    sums = {d: sum(int(e[d]) for e in entries) for d in DELTAS}
    if wallet is None:
        disc = [{"field": c, "ledger_sum": sums[d], "balance": None} for d, c in zip(DELTAS, BALANCE_COLS)
                if sums[d] != 0]
        return {"state": "DISCREPANCY" if disc else "NO_WALLET", "entry_count": len(entries), "sums": sums,
                "discrepancies": disc, "auto_fixed": False, "synthetic": True}
    disc = [{"field": c, "ledger_sum": sums[d], "balance": int(wallet[c])}
            for d, c in zip(DELTAS, BALANCE_COLS) if sums[d] != int(wallet[c])]
    if int(wallet["granted_microcredits"]) != sum(int(wallet[c]) for c in BALANCE_COLS[1:]):
        disc.append({"field": "granted_identity", "ledger_sum": None, "balance": int(wallet["granted_microcredits"])})
    return {"state": "DISCREPANCY" if disc else "BALANCED", "entry_count": len(entries), "sums": sums,
            "discrepancies": disc, "auto_fixed": False, "synthetic": True}


def op_key(brand_id: str, key: str, kind: str = "op") -> str:
    """Idempotency key of one credit operation (UNIQUE per tenant in the DB)."""
    return f"credit:{brand_id}:{kind}:{key}"


# ---- SQL helpers (call inside ``db.scoped(tenant, brand)``: forced RLS hides every other scope) -------------
WALLET_COLS = ("wallet_id, tenant_id, brand_id, granted_microcredits, available_microcredits, reserved_microcredits,"
               " consumed_microcredits, synthetic, created_at")
RES_COLS = ("reservation_id, wallet_id, tenant_id, brand_id, idempotency_key, amount_microcredits, state,"
            " settled_microcredits, release_reason, spend_reservation_id, usage_record_id, synthetic, created_at,"
            " closed_at")
ENTRY_COLS = ("transaction_id, wallet_id, reservation_id, kind, idempotency_key, granted_delta, available_delta,"
              " reserved_delta, consumed_delta, reason, actor_id, execution_id, synthetic, created_at")


def names_errors(tenant: str | None, key: str | None, brand: str | None) -> str | None:
    """A missing or empty name never reaches the ledger (``brand`` None means the client's own wallet, "" means nothing)."""
    if not (tenant or "").strip() or not (key or "").strip() or (brand is not None and not brand.strip()):
        return "client, brand and key must be named"
    return None


def get_wallet(conn: Connection, tenant: str, brand: str | None, lock: bool = False) -> dict[str, Any] | None:
    r = conn.execute(text(f"SELECT {WALLET_COLS} FROM credit_wallets WHERE tenant_id=:t AND brand_id IS NOT DISTINCT FROM"
                          " CAST(:b AS text)" + (" FOR UPDATE" if lock else "")), {"t": tenant, "b": brand}).mappings().first()
    return dict(r) if r else None


def open_wallet(conn: Connection, tenant: str, brand: str | None, actor: str) -> dict[str, Any]:
    conn.execute(text("INSERT INTO credit_wallets (tenant_id, brand_id, created_by, synthetic)"
                      " VALUES (:t, :b, :a, true) ON CONFLICT DO NOTHING"),
                 {"t": tenant, "b": brand, "a": actor})
    w = get_wallet(conn, tenant, brand)
    assert w is not None
    return w


def _entry(conn: Connection, w: dict[str, Any], kind: str, key: str, deltas: tuple[int, int, int, int], actor: str,
           reason: str, execution_id: str | None, reservation_id: Any = None, grant_kind: str | None = None,
           expires_at: Any = None, expires_grant: Any = None) -> dict[str, Any] | None:
    r = conn.execute(text(
        "INSERT INTO credit_ledger_entries (tenant_id, brand_id, wallet_id, reservation_id, kind, idempotency_key,"
        " granted_delta, available_delta, reserved_delta, consumed_delta, reason, actor_id, execution_id, synthetic,"
        " grant_kind, expires_at, expires_grant, created_at)"
        " VALUES (:t, :b, :w, :r, :k, :i, :g, :av, :rs, :c, :why, :a, CAST(:e AS uuid), true, :gk, :ex, :eg,"
        " clock_timestamp())"  # taken under the wallet's lock: the order of the entries is the order of the times
        " ON CONFLICT (tenant_id, idempotency_key) DO NOTHING RETURNING " + ENTRY_COLS),
        {"t": w["tenant_id"], "b": w["brand_id"], "w": w["wallet_id"], "r": reservation_id, "k": kind, "i": key,
         "g": deltas[0], "av": deltas[1], "rs": deltas[2], "c": deltas[3], "why": reason[:300], "a": actor,
         "e": execution_id, "gk": grant_kind, "ex": expires_at, "eg": expires_grant}).mappings().first()
    return dict(r) if r else None


def _apply(conn: Connection, wallet_id: Any, d: tuple[int, int, int, int]) -> bool:
    """Balance row update in the same transaction; conditional so it never goes negative (CHECK backstop)."""
    r = conn.execute(text(
        "UPDATE credit_wallets SET granted_microcredits = granted_microcredits + :g,"
        " available_microcredits = available_microcredits + :av, reserved_microcredits = reserved_microcredits + :rs,"
        " consumed_microcredits = consumed_microcredits + :c"
        " WHERE wallet_id = :w AND available_microcredits + :av >= 0 AND reserved_microcredits + :rs >= 0"
        " RETURNING wallet_id"), {"w": wallet_id, "g": d[0], "av": d[1], "rs": d[2], "c": d[3]}).first()
    return r is not None


def grant(conn: Connection, tenant: str, brand: str | None, amount: int, key: str, actor: str,
          execution_id: str | None = None, reason: str = "synthetic test credit grant", *, grant_kind: str | None = None,
          expires_at: Any = None) -> dict[str, Any]:
    """A SYNTHETIC test grant (no purchase, no top-up, no payment). Duplicate key -> no second credit."""
    if amount <= 0:
        return {"decision": "DENIED", "reason": "a grant must be a positive amount"}
    if (why := names_errors(tenant, key, brand)) is not None:
        return {"decision": "DENIED", "reason": why}
    w = open_wallet(conn, tenant, brand, actor)
    w = get_wallet(conn, tenant, brand, lock=True) or w
    e = _entry(conn, w, "grant", key, (amount, amount, 0, 0), actor, reason, execution_id,
               grant_kind=grant_kind, expires_at=expires_at)
    if e is None:
        return {"decision": "DUPLICATE", "reason": "idempotency key already used; no second grant"}
    _apply(conn, w["wallet_id"], (amount, amount, 0, 0))
    return {"decision": "GRANTED", "transaction_id": str(e["transaction_id"]), "amount_microcredits": amount}


def find_reservation(conn: Connection, tenant: str, key: str, lock: bool = False) -> dict[str, Any] | None:
    r = conn.execute(text(f"SELECT {RES_COLS} FROM credit_reservations WHERE tenant_id=:t AND idempotency_key=:k"
                          + (" FOR UPDATE" if lock else "")), {"t": tenant, "k": key}).mappings().first()
    return dict(r) if r else None


def reserve(conn: Connection, tenant: str, brand: str | None, amount: int, key: str, actor: str,
            execution_id: str | None = None, spend_reservation_id: Any = None,
            usage_record_id: str | None = None, *, used_by_brand_id: str | None = None, work_kind: str | None = None,
            pipeline: str | None = None, price_version: int | None = None, unit: str | None = None, quantity: int | None = None,
            unit_microcredits: int | None = None, parent_reservation_id: Any = None) -> dict[str, Any]:
    """Atomic reservation. The wallet row lock serializes concurrent tasks; the conditional debit and the CHECK
    make an overspend impossible. Same key + same amount -> DUPLICATE (no second hold); different -> CONFLICT;
    insufficient available credits -> HELD_OVER_RESERVATION, no room in the limit of the brand -> HELD_OVER_BRAND_LIMIT
    (nothing written)."""
    if amount <= 0:
        return {"decision": "DENIED", "reason": "a reservation must be a positive amount"}
    if (why := names_errors(tenant, key, brand)) is not None:
        return {"decision": "DENIED", "reason": why}
    w = get_wallet(conn, tenant, brand, lock=True)
    if w is None or w["tenant_id"] != tenant:
        return {"decision": "DENIED", "reason": "no credit wallet in this scope (cross-tenant/brand reserve denied)"}
    if spend_reservation_id is not None and conn.execute(text(
            "SELECT 1 FROM spend_reservations WHERE reservation_id=:s AND tenant_id=:t"),
            {"s": spend_reservation_id, "t": tenant}).first() is None:
        return {"decision": "DENIED", "reason": "spend reservation not found in this tenant"}
    prior = find_reservation(conn, tenant, key)
    if prior is not None:
        same = int(prior["amount_microcredits"]) == amount and prior["wallet_id"] == w["wallet_id"]
        return {"decision": "DUPLICATE" if same else "CONFLICT", "reservation_id": str(prior["reservation_id"]),
                "reason": "idempotent replay; no second reservation" if same
                else "idempotency key reused with a different reservation"}
    if int(w["available_microcredits"]) < amount:
        return {"decision": "HELD_OVER_RESERVATION", "available_microcredits": int(w["available_microcredits"]),
                "reason": f"requested {amount} exceeds the available {w['available_microcredits']} synthetic credits"}
    if used_by_brand_id is not None:  # still under the lock of the wallet, so that no other piece takes the same room
        from brain_nexus.core.commercial.brand_limits import left

        room = left(conn, tenant, used_by_brand_id)
        if room is not None and room < amount:
            return {"decision": "HELD_OVER_BRAND_LIMIT", "available_microcredits": room,
                    "reason": f"requested {amount} exceeds what the brand may still use this month ({room})"}
    if not _apply(conn, w["wallet_id"], (0, -amount, amount, 0)):
        return {"decision": "HELD_OVER_RESERVATION", "reason": "conditional debit refused (concurrent spend)"}
    r = conn.execute(text(
        "INSERT INTO credit_reservations (tenant_id, brand_id, wallet_id, idempotency_key, amount_microcredits,"
        " spend_reservation_id, usage_record_id, created_by, execution_id, synthetic, used_by_brand_id, work_kind,"
        " pipeline, price_version, unit, quantity, unit_microcredits, parent_reservation_id) VALUES (:t, :b, :w, :k, :a, :s, :u, :by,"
        " CAST(:e AS uuid), true, :ub, :wk, :pl, :pv, :un, :qu, :um, :pa)"
        " RETURNING reservation_id"),
        {"t": tenant, "b": brand, "w": w["wallet_id"], "k": key, "a": amount, "s": spend_reservation_id,
         "u": usage_record_id, "by": actor, "e": execution_id, "ub": used_by_brand_id, "wk": work_kind, "pl": pipeline,
         "pv": price_version, "un": unit, "qu": quantity, "um": unit_microcredits, "pa": parent_reservation_id}).first()
    assert r is not None
    e = _entry(conn, w, "reserve", key, (0, -amount, amount, 0), actor, "reserve", execution_id, r[0])
    assert e is not None
    return {"decision": "RESERVED", "reservation_id": str(r[0]), "transaction_id": str(e["transaction_id"]),
            "amount_microcredits": amount}


def settle(conn: Connection, tenant: str, brand: str | None, reservation_key: str, amount: int | None, outcome: str,
           actor: str, execution_id: str | None = None, *, reason: str | None = None) -> dict[str, Any]:
    """Settle (accepted) or release (declined/cancelled) one reservation, once. A second settlement is a no-op
    (no second debit); a settlement above the reserved amount is HELD; a declined charge debits nothing."""
    res = find_reservation(conn, tenant, reservation_key, lock=True)
    if res is None:
        return {"decision": "DENIED", "reason": "no reservation with that key in this scope"}
    if res["state"] != "RESERVED":
        return {"decision": "DUPLICATE_SETTLEMENT" if res["state"] == "SETTLED" else "ALREADY_RELEASED",
                "reservation_id": str(res["reservation_id"]), "reason": "already closed; no second debit"}
    reserved = int(res["amount_microcredits"])
    if outcome == "accepted":
        if amount is None or amount < 0:
            return {"decision": "DENIED", "reason": "an accepted settlement needs a non-negative amount"}
        if amount > reserved:
            return {"decision": "HELD_OVER_RESERVATION", "reservation_id": str(res["reservation_id"]),
                    "reason": f"settlement {amount} exceeds the reservation {reserved}; held for a human"}
        kind, state, debit, why = "settle", "SETTLED", amount, "settled"
    else:
        kind, state, debit, why = "release", "RELEASED", 0, "declined" if outcome == "declined" else "cancelled"
    w = get_wallet(conn, tenant, brand, lock=True)
    assert w is not None
    d = (0, reserved - debit, -reserved, debit)
    e = _entry(conn, w, kind, f"{reservation_key}:close", d, actor, reason or why, execution_id, res["reservation_id"])
    if e is None:
        return {"decision": "DUPLICATE_SETTLEMENT", "reservation_id": str(res["reservation_id"]),
                "reason": "terminal entry already recorded; no second debit"}
    conn.execute(text("UPDATE credit_reservations SET state=:s, settled_microcredits=:d, release_reason=:r,"
                      " closed_at=now() WHERE reservation_id=:id AND state='RESERVED'"),
                 {"s": state, "d": debit if state == "SETTLED" else None, "r": None if state == "SETTLED" else why,
                  "id": res["reservation_id"]})
    _apply(conn, w["wallet_id"], d)
    return {"decision": state, "reservation_id": str(res["reservation_id"]), "transaction_id": str(e["transaction_id"]),
            "debited_microcredits": debit, "counted": state == "SETTLED"}


def entries(conn: Connection, tenant: str, brand: str | None, limit: int = 1000, *, used_by: str | None = None) -> list[dict[str, Any]]:
    """``used_by`` (the client's own wallet): only the entries of what this brand held, the newest of them."""
    if used_by is not None:
        return [dict(r) for r in conn.execute(text(
            f"SELECT * FROM (SELECT {ENTRY_COLS} FROM credit_ledger_entries WHERE tenant_id=:t AND brand_id IS NULL AND reservation_id IN (SELECT"
            " reservation_id FROM credit_reservations WHERE tenant_id=:t AND brand_id IS NULL AND used_by_brand_id=:u)"
            " ORDER BY created_at DESC, transaction_id LIMIT :n) x ORDER BY created_at, transaction_id"), {"t": tenant, "u": used_by, "n": limit}).mappings()]
    return [dict(r) for r in conn.execute(text(
        f"SELECT {ENTRY_COLS} FROM credit_ledger_entries WHERE tenant_id=:t AND brand_id IS NOT DISTINCT FROM CAST(:b AS text)"
        " ORDER BY created_at, transaction_id LIMIT :n"), {"t": tenant, "b": brand, "n": limit}).mappings()]


def reservations(conn: Connection, tenant: str, brand: str | None, limit: int = 500, *, used_by: str | None = None) -> list[dict[str, Any]]:
    if used_by is not None:
        return [dict(r) for r in conn.execute(text(
            f"SELECT * FROM (SELECT {RES_COLS} FROM credit_reservations WHERE tenant_id=:t AND brand_id IS NULL AND used_by_brand_id=:u"
            " ORDER BY created_at DESC LIMIT :n) x ORDER BY created_at"), {"t": tenant, "u": used_by, "n": limit}).mappings()]
    return [dict(r) for r in conn.execute(text(
        f"SELECT {RES_COLS} FROM credit_reservations WHERE tenant_id=:t AND brand_id IS NOT DISTINCT FROM CAST(:b AS text)"
        " ORDER BY created_at LIMIT :n"),
        {"t": tenant, "b": brand, "n": limit}).mappings()]


def price_book(conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
    rows = conn.execute(text(
        "SELECT p.entry_id, p.unit_key, p.version, p.rate_status, p.rate_microcredits, p.supplier_cost_microcredits,"
        " p.effective_from, p.recorded_at, p.supersedes, p.rollback_to, p.approval_id, p.execution_id, p.synthetic,"
        " a.decision AS approval_decision FROM credit_price_book p LEFT JOIN approvals a ON a.approval_id=p.approval_id"
        " WHERE p.tenant_id=:t AND p.brand_id=:b ORDER BY p.unit_key, p.version"), {"t": tenant, "b": brand})
    return [dict(r) for r in rows.mappings()]


def reconciliation(conn: Connection, tenant: str, brand: str | None) -> dict[str, Any]:
    return reconcile(get_wallet(conn, tenant, brand), entries(conn, tenant, brand, limit=100000))


__all__ = ["price_entry_errors", "prospective_errors", "next_version", "rate_at", "gross_spread", "client_price_view",
           "reconcile", "op_key", "open_wallet", "get_wallet", "grant", "reserve", "settle", "entries",
           "reservations", "price_book", "reconciliation", "find_reservation", "RATE_STATUSES", "GROSS_SPREAD_LABEL"]
