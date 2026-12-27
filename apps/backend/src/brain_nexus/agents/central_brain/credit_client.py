"""W30 over the wallet of a client (Mission 45). For a client with a subscription, or with credits of its own, a run of W30 does not
calculate over typed figures: it reads the client's wallet, the price that was approved and what the records say about every open hold,
and writes the wallet through the same functions as every order (``core.commercial.work_credits``, ``hold_records``).

* **What the records prove** is written when the run ends: a hold whose work was made is used, one whose work failed comes back.
* **A hold that a person asks for** names a kind of work and how many. Its credits follow from the approved price; without one nothing is held.
* **What a person says was made** (or was not needed) waits for a second person. When that person says no, the holds of the run come back.
* What no record knows stays held and is named in the review.

Nothing here enters, changes or approves a price: a platform administrator does that under Prices and another one approves it.
Without a subscription and without a wallet of the client a run works with test credits as before (``skills_credit``).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import credit_ledger as cl
from brain_nexus.core.clients import ClientError
from brain_nexus.core.commercial import hold_records as hr
from brain_nexus.core.commercial import subscriptions
from brain_nexus.core.commercial import work_credits as wc
from brain_nexus.core.commercial.brand_limits import left
from brain_nexus.core.commercial.common import WORK_UNITS, now_utc
from brain_nexus.core.contracts import format_utc

PRICE_ELSEWHERE = ("the price of a client's credits is entered by a platform administrator under Prices and approved by another one;"
                   " a run of the ledger cannot change it")
USE_DAYS = 30  # the average use is that of the last days, or of the time since the first credits when that is shorter
OP_TEXT = {"RESERVED": "held", "DUPLICATE": "was held before", "SETTLED": "used", "RELEASED": "came back"}


def base_of(brand: str, op_key: str) -> str:
    """The name of a hold that a person asked for."""
    return f"ledger:{brand}:{op_key}"


def snapshot(db: Any, tenant: str, brand: str, op_keys: list[str]) -> dict[str, Any] | None:
    """What the steps of a run work with. ``None``: this client has no credits of its own, the run uses test credits."""
    with db.scoped(tenant) as conn:
        stop = None
        try:
            sub = subscriptions.allowed(conn, tenant)
        except ClientError as e:  # suspended or ended: nothing new is held, what is open is still closed
            sub, stop = None, e.message
        w = cl.get_wallet(conn, tenant, None)
        if sub is None and w is None and stop is None:
            return None
        if sub is None and stop is None:
            stop = "the client has no running subscription"
        charges: dict[str, int | None] = dict.fromkeys(WORK_UNITS)
        version = None
        for u in charges if sub is not None else ():
            try:
                charges[u], version = wc.price_of(conn, sub, u)
            except ClientError:
                pass
        own = {}
        for k in dict.fromkeys(op_keys):
            r = conn.execute(text("SELECT idempotency_key, state, unit, quantity, unit_microcredits, amount_microcredits FROM credit_reservations"
                                  " WHERE tenant_id=:t AND brand_id IS NULL AND used_by_brand_id=:b AND idempotency_key LIKE :k"
                                  " ORDER BY created_at DESC, idempotency_key DESC LIMIT 1"),
                             {"t": tenant, "b": brand, "k": wc.name_of(base_of(brand, k)) + ":%"}).mappings().first()
            if r is not None:
                own[k] = dict(r)
        return {"wallet": {k: int(w[k]) for k in cl.BALANCE_COLS} if w else None, "price_version": version, "charges": charges, "stop": stop,
                "room": left(conn, tenant, brand), "own": own, "open": [o.as_dict() for o in hr.look(conn, tenant, brand, now_utc())],
                "reconciliation": cl.reconciliation(conn, tenant, None)}


# ---- how long the credits last (W27) -----------------------------------------------------------------------------------------------
def health_of(*, free: int, used: int, days: float, stop: str | None, balanced: bool, more_at: datetime | None, now: datetime,
              low_days: float) -> dict[str, Any]:
    """The state of a client's credits in words, without an amount: a person of one brand reads it too. ``more_at``: when the plan
    gives credits again."""
    left_days = round(free * days / used, 1) if used > 0 else None
    out_before_more = left_days is not None and (more_at is None or now + timedelta(days=left_days) < more_at)
    if stop:
        status, why = "STOPPED", stop
    elif not balanced:
        status, why = "UNBALANCED", "the wallet and its entries do not agree: a person has to look at it"
    elif free <= 0:
        status, why = "NO_CREDITS", "no free credits are left: no new piece can start"
    elif out_before_more and left_days is not None and left_days < low_days:
        status, why = "LOW", f"at the use of the last days the free credits last {left_days} more days, and no new ones come before that"
    else:
        status = "GREEN"
        why = "no credits were used lately" if left_days is None else (
            f"at the use of the last days the free credits last {left_days} more days" + ("" if out_before_more else ", and new ones come before that"))
    return {"status": status, "why": why, "days_left": left_days, "more_at": format_utc(more_at) if more_at else None}


def health(db: Any, tenant: str, low_days: float, now: datetime | None = None) -> dict[str, Any] | None:
    """``None``: the client has neither a subscription nor credits of its own (its brands work with test credits)."""
    now = now or now_utc()
    with db.scoped(tenant) as conn:
        stop = None
        try:
            sub = subscriptions.allowed(conn, tenant, now)
        except ClientError as e:
            sub, stop = None, e.message
        w = cl.get_wallet(conn, tenant, None)
        if sub is None and stop is None:
            return None if w is None else {"status": "GREEN", "why": "the client works without a subscription: no piece needs credits",
                                           "days_left": None, "more_at": None}
        r = conn.execute(text("SELECT coalesce(sum(consumed_delta) FILTER (WHERE created_at > :s), 0) AS used, min(created_at) AS first FROM"
                              " credit_ledger_entries WHERE tenant_id=:t AND brand_id IS NULL"),
                         {"t": tenant, "s": now - timedelta(days=USE_DAYS)}).one()
        days = min(float(USE_DAYS), max(1.0, (now - r.first).total_seconds() / 86400)) if r.first else 1.0
        gives = sub is not None and not sub["ends_at_period_end"] and int(sub["terms"].get(f"credits_{sub['billing_period']}_microcredits") or 0) > 0
        return health_of(free=int(w["available_microcredits"]) if w else 0, used=int(r.used), days=days, stop=stop,
                         balanced=cl.reconciliation(conn, tenant, None)["state"] != "DISCREPANCY",
                         more_at=sub["period_end"] if gives and sub is not None else None, now=now, low_days=low_days)


# ---- the plan (pure) -----------------------------------------------------------------------------------------------------------
def plan_holds(snap: dict[str, Any], ops: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str], dict[str, int]]:
    """Step 2: what will be held, what is refused and why, and the wallet as it will be."""
    proj = dict(snap["wallet"] or dict.fromkeys(cl.BALANCE_COLS, 0))
    room = snap["room"]
    planned, refused, seen = [], [], {}
    for o in ops:
        if o["op"] not in ("grant", "reserve"):
            continue
        unit, n, amount = o.get("unit"), o.get("quantity"), None
        prior = seen.get(o["op_key"]) or snap["own"].get(o["op_key"])
        if o["op"] == "grant":
            exp, why = "DENIED", "a client gets credits from its plan or from a platform administrator, never from a run"
        elif o.get("amount_microcredits") is not None:
            exp, why = "DENIED", "no amount is typed here: name the kind of work and how many, the approved price does the rest"
        elif unit not in WORK_UNITS or not n:
            exp, why = "DENIED", "name the kind of work and how many"
        elif snap["stop"]:
            exp, why = "DENIED", snap["stop"]
        elif prior is not None and prior["state"] != "RELEASED":
            same = (prior["unit"], int(prior["quantity"])) == (unit, n)
            exp, why = ("DUPLICATE", "these credits are held already; nothing is held twice") if same else (
                "CONFLICT", "this name belongs to another hold")
        elif (price := snap["charges"].get(unit)) is None:
            exp, why = "HELD_NO_PRICE", (f"there is no credit price yet for: {WORK_UNITS[unit]}. A platform administrator enters it and another"
                                         " one approves it")
        else:
            amount = price * n
            if amount > proj["available_microcredits"]:
                exp, why = "HELD_OVER_RESERVATION", "the client's credits are not enough"
            elif room is not None and amount > room:
                exp, why = "HELD_OVER_BRAND_LIMIT", "the brand has reached its limit of credits for this month"
            else:
                exp, why = "RESERVED", f"{n} x {WORK_UNITS[unit]} at the approved price"
                proj["available_microcredits"] -= amount
                proj["reserved_microcredits"] += amount
                room = None if room is None else room - amount
                seen[o["op_key"]] = {"state": "RESERVED", "unit": unit, "quantity": n, "unit_microcredits": price, "amount_microcredits": amount}
        if exp not in ("RESERVED", "DUPLICATE"):
            refused.append(f"{o['op_key']}: {why}")
        planned.append({"op": o["op"], "op_key": o["op_key"], "idempotency_key": o["op_key"], "amount_microcredits": amount,
                        "expected": exp, "reason": why, "unit": unit, "quantity": n})
    return planned, refused, proj


def plan_closes(snap: dict[str, Any], planned: list[dict[str, Any]], ops: list[dict[str, Any]],
                projected: dict[str, int]) -> tuple[list[dict[str, Any]], list[str], dict[str, int]]:
    """Step 3: first what the records prove, then what a person says (it waits for a second person)."""
    proj = dict(projected)
    closes, held = [], []

    def moved(amount: int, used: int) -> None:
        proj["reserved_microcredits"] -= amount
        proj["consumed_microcredits"] += used
        proj["available_microcredits"] += amount - used

    mine = {k: dict(v) for k, v in snap["own"].items()}
    for p in planned:
        if p["expected"] == "RESERVED":
            mine[p["op_key"]] = {"state": "RESERVED", "unit": p["unit"], "quantity": p["quantity"], "amount_microcredits": p["amount_microcredits"],
                                 "unit_microcredits": p["amount_microcredits"] // p["quantity"]}
    asked = {o.get("reservation_op_key") for o in ops if o["op"] in ("settle", "release")}
    own_keys = {v["idempotency_key"]: k for k, v in snap["own"].items()}
    for o in snap["open"]:
        used = o["used_microcredits"]
        if o["says"] in (hr.MADE, hr.NOT_MADE):
            made = o["says"] == hr.MADE
            moved(o["amount_microcredits"], used)
            closes.append({"op": "settle" if made else "release", "op_key": f"records:{o['hold_id'][:8]}", "reservation_key": o["key"],
                           "outcome": "accepted" if made else "cancelled", "amount_microcredits": used, "expected": "SETTLED" if made else "RELEASED",
                           "debit_microcredits": used, "counted": made, "reason": f"{o['piece']}: {o['why']}", "by": "records"})
        elif o["says"] == hr.UNKNOWN and own_keys.get(o["key"]) not in asked:
            held.append(f"{o['piece']} ({o['hold_id'][:8]}): {o['why']}")
    for o in ops:
        if o["op"] not in ("settle", "release"):
            continue
        k, n, used, counted = o.get("reservation_op_key") or "", o.get("quantity"), 0, False
        h = mine.get(k)
        outcome = o.get("outcome") or ("accepted" if o["op"] == "settle" else "cancelled")
        if o["op"] == "release" and outcome == "accepted":
            outcome = "cancelled"
        if h is None:
            exp, why = "DENIED", "no hold of this name was asked for by a run; a hold of an order is closed by its own records"
        elif h["state"] != "RESERVED":
            exp, why = ("DUPLICATE_SETTLEMENT" if h["state"] == "SETTLED" else "ALREADY_RELEASED"), "closed before; nothing is used twice"
        elif o.get("amount_microcredits") is not None:
            exp, why = "DENIED", "no amount is typed here: say how many were made"
        elif outcome == "accepted" and not n:
            exp, why = "DENIED", "say how many were made"
        elif outcome == "accepted" and n > int(h["quantity"]):
            exp, why = "HELD_OVER_RESERVATION", f"{n} is more than the {h['quantity']} that were held"
        else:
            used, counted = (n * int(h["unit_microcredits"]), True) if outcome == "accepted" else (0, False)
            exp = "SETTLED" if counted else "RELEASED"
            why = (f"{n} of {h['quantity']} made" if counted else "not needed or not made: everything comes back") + "; waits for a second person"
            moved(int(h["amount_microcredits"]), used)
            h["state"] = exp
        if exp in ("DENIED", "HELD_OVER_RESERVATION"):
            held.append(f"{o['op_key']}: {why}")
        closes.append({"op": o["op"], "op_key": o["op_key"], "reservation_key": k, "outcome": outcome, "amount_microcredits": used if counted else None,
                       "expected": exp, "debit_microcredits": used, "counted": counted, "reason": why, "by": "person", "quantity": n if counted else None})
    return closes, held, proj


# ---- what is written -----------------------------------------------------------------------------------------------------------
def write(db: Any, tenant: str, brand: str, actor: str, eid: str, w: dict[str, Any], s: dict[str, Any]) -> list[dict[str, Any]]:
    """When the run ends: close what the records prove, hold what was asked for. Each in its own transaction and safe to repeat; the
    ledger decides again under the lock of the wallet, whatever the plan said. Statements of a person are only listed."""
    out = []
    with db.scoped(tenant) as conn:
        for c in hr.close_known(conn, tenant, brand, now_utc(), actor, eid):
            out.append({"op": "settle" if c["says"] == hr.MADE else "release", "op_key": f"records:{c['hold_id'][:8]}", "decision": c["decision"],
                        "applied": c["decision"] in ("SETTLED", "RELEASED"), "microcredits": c["used_microcredits"],
                        "text": f"{c['piece']}: {OP_TEXT.get(c['decision'], 'was closed before')}, {c['why']}"})
    for p in w.get("planned") or []:
        line = {"op": p["op"], "op_key": p["op_key"], "microcredits": p["amount_microcredits"], "unit": p["unit"], "quantity": p["quantity"]}
        if p["expected"] != "RESERVED":
            out.append({**line, "decision": p["expected"], "applied": False, "text": f"{p['op_key']}: {p['reason']}"})
            continue
        try:
            with db.scoped(tenant) as conn:
                h = wc.hold(conn, tenant, brand, [wc.Work(base_of(brand, p["op_key"]), p["unit"], int(p["quantity"]))], actor, work_kind="generation",
                            execution_id=eid)
        except ClientError as e:
            out.append({**line, "decision": e.code, "applied": False, "text": f"{p['op_key']}: {e.message}"})
            continue
        if not h:
            out.append({**line, "decision": "DENIED", "applied": False, "text": f"{p['op_key']}: the subscription ended in between; nothing is held"})
            continue
        d = "RESERVED" if h[0].new else "DUPLICATE"
        out.append({**line, "decision": d, "applied": h[0].new, "text": f"{p['op_key']}: {OP_TEXT[d]}, {p['reason']}"})
    for c in s.get("closes") or []:
        if c["by"] == "person":
            waits = c["expected"] in ("SETTLED", "RELEASED")
            out.append({"op": c["op"], "op_key": c["op_key"], "decision": "WAITS_FOR_A_PERSON" if waits else c["expected"], "applied": False,
                        "microcredits": c["debit_microcredits"] if waits else None, "text": f"{c['op_key']}: {c['reason']}"})
    return out


def decided(db: Any, row: dict[str, Any], actor: str, go: bool) -> list[dict[str, Any]]:
    """The second person decided. Yes: what the first one said was made is used. No: the holds of this run come back."""
    tenant, brand, eid = row["tenant_id"], row["brand_id"], str(row["execution_id"])
    out = []
    with db.scoped(tenant) as conn:
        closes = [c for c in row["result"]["settlement"].get("closes") or [] if c.get("by") == "person" and c["expected"] in ("SETTLED", "RELEASED")]
        if go:
            for c in closes:
                r = wc.close(conn, tenant, base_of(brand, c["reservation_key"]), int(c["quantity"] or 0) if c["counted"] else 0,
                             "a run said so and a second person approved it", actor, eid)
                out.append({"op_key": c["op_key"], "decision": r["decision"] if r else "NOT_HELD"})
        else:
            for p in row["result"]["wallet"].get("planned") or []:
                if p["expected"] != "RESERVED" or conn.execute(text(
                        "SELECT 1 FROM credit_reservations WHERE tenant_id=:t AND state='RESERVED' AND execution_id=CAST(:e AS uuid) AND idempotency_key LIKE :k"),
                        {"t": tenant, "e": eid, "k": wc.name_of(base_of(brand, p["op_key"])) + ":%"}).first() is None:
                    continue
                r = wc.close(conn, tenant, base_of(brand, p["op_key"]), 0, "a second person refused the run", actor, eid)
                out.append({"op_key": p["op_key"], "decision": r["decision"] if r else "NOT_HELD"})
    return out


__all__ = ["PRICE_ELSEWHERE", "base_of", "decided", "health", "health_of", "plan_closes", "plan_holds", "snapshot", "write"]
