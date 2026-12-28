"""Every order a provider gets becomes a usage line by itself, and the rate and exchange rate of that moment are kept with it
(T29, T30; migration 0065).

``record`` is called by the provider gateway whenever an order reaches an end (``ProviderGateway._pr_update``), in the same
transaction. It writes ``usage_records`` lines (contract K19): how many billable requests, and the units and credits the
provider reported. A quantity that nobody reported gets no line; an outcome that is not known has an unknown quantity, never
zero. Input that the provider served from its cache is a part of the input: it is kept as a figure of its own and never priced a
second time. When a person settles an unclear order later, new lines take the place of the old ones; nothing is changed.

Money is not in these lines. What an order cost is told by ``cost`` from the gateway's own records, in this order: corrected or
reconciled by a person, measured by the provider's figures, estimated, unknown. ``usage_price_locks`` keeps the exchange rate
(and, where the provider states no cost, the amount after the recorded rate) that counted first: a rate entered later never
changes an old order.
"""

from __future__ import annotations

import logging
import os
import re
import uuid
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.agents.central_brain import usage_meter as um
from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.commercial import second
from brain_nexus.core.commercial.common import GATEWAY_CURRENCY, MICRO, as_operator, half_up, to_micropaisa
from brain_nexus.core.contracts import format_utc

log = logging.getLogger(__name__)
RECORDER = "system:provider-gateway"
OUTCOME = {"SUCCEEDED": "SUCCEEDED", "FAILED_NOT_CHARGED": "FAILED", "UNCERTAIN": "INCOMPLETE", "RECONCILED": "SUCCEEDED"}
PRICED = ("SUCCEEDED", "RECONCILED")  # what was delivered is known: only then can a recorded rate price it
UNIT = {"speech": "character", "video": "second"}  # everything else is reported in tokens
ORDER_COLS = ("request_id, tenant_id, brand_id, provider_id, operation, model_id, idempotency_key, correlation_id, reservation_id,"
              " state, charge_status, attempts, error_kind, input_units, output_units, cost_microcredits, credits_used, synthetic,"
              " created_at, updated_at, started_at")
CARD_CURRENCIES = (GATEWAY_CURRENCY, "INR")
ACCOUNT_ENV = "BN_PROVIDER_ACCOUNT_"
ACCOUNT_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{1,39}")  # short and in small letters: a key does not pass as a name


def not_charged(o: dict[str, Any]) -> bool:
    return o["state"] == "FAILED_NOT_CHARGED" or (o["state"] == "RECONCILED" and o["charge_status"] == "NONE")


def began(o: dict[str, Any]) -> datetime:
    """When the order went out. One that never did, or is older than this figure: when it was made."""
    return o.get("started_at") or o["created_at"]


def run_and_step(o: dict[str, Any]) -> tuple[str | None, str | None]:
    """A task of the brain names its run and step in the key of the order (``<run>:<step>:<task>``)."""
    parts = o["idempotency_key"].split(":")
    try:
        return str(uuid.UUID(parts[0])), parts[1] if len(parts) > 2 else None
    except ValueError:
        return None, None


def trace_of(conn: Connection, o: dict[str, Any]) -> dict[str, Any]:
    """Run, step, role and file of an order, as far as the application stored them."""
    link = conn.execute(text("SELECT nullif(max(execution_id), '') AS run, max(asset_sha256) AS asset FROM provider_request_links"
                             " WHERE tenant_id=:t AND request_key=:k"), {"t": o["tenant_id"], "k": o["idempotency_key"]}).one()
    run, step = run_and_step(o)
    out = {"execution_id": link.run or run, "asset_sha256": link.asset, "step_id": step, "role_id": None, "capability_id": None}
    if step and step.startswith("production-"):  # the text steps of a production run have one role
        from brain_nexus.agents.central_brain.production_b9c_ai import ATTRIBUTION

        out |= {"role_id": ATTRIBUTION["role_id"], "capability_id": ATTRIBUTION["capability_id"]}
    elif run and step:
        s = conn.execute(text("SELECT s->>'role_id' AS role, s->>'capability_id' AS cap FROM brain_executions,"
                              " jsonb_array_elements(CASE jsonb_typeof(plan->'steps') WHEN 'array' THEN plan->'steps' ELSE '[]' END) s"
                              " WHERE tenant_id=:t AND execution_id=CAST(:e AS uuid) AND s->>'step_id'=:s LIMIT 1"),
                         {"t": o["tenant_id"], "e": run, "s": step}).first()
        if s:
            out |= {"role_id": s.role, "capability_id": s.cap}
    return out


def lines_of(o: dict[str, Any], trace: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    unit, again = UNIT.get(o["operation"], "token"), o["state"] == "RECONCILED"
    requests = 0 if not_charged(o) else None if o["state"] == "UNCERTAIN" else 1
    figures = [("order", "requests", "request", requests), ("input", "input_units", unit, o["input_units"]),
               ("cached", "cached_input_units", unit, o.get("cached_input_units")),
               ("output", "output_units", unit, o["output_units"]), ("credits", "provider_credits", "credit", o["credits_used"])]
    out = []
    for name, meter, u, q in figures:
        if q is None and name != "order":
            continue
        line = {"tenant_id": o["tenant_id"], "brand_id": o["brand_id"], "property_id": None, "provider_id": o["provider_id"],
                "request_id": str(o["request_id"]), "line_id": f"{name}-settled" if again else name, "meter": meter, "unit": u,
                "quantity": None if q is None else str(q), "outcome": "FAILED" if not_charged(o) else OUTCOME[o["state"]],
                "execution_id": None, "step_id": None, "role_id": None, "capability_id": None, "asset_sha256": None, **(trace or {}),
                "task_id": o["correlation_id"], "reservation_id": str(o["reservation_id"]) if o["reservation_id"] else None,
                "provider_account_ref": "mock" if o["synthetic"] else o.get("account"),
                "source": "MOCK_GATEWAY" if o["synthetic"] else "PROVIDER_GATEWAY", "synthetic": bool(o["synthetic"]),
                "occurred_at": format_utc(began(o))}
        ids = (o["tenant_id"], o["provider_id"], str(o["request_id"]))
        out.append({**line, "usage_record_id": um.usage_record_id(*ids, line["line_id"]), "record_sha256": um.record_sha256(line),
                    "replaces": um.usage_record_id(*ids, name) if again else None})
    return out


def account_of(provider_id: str, env: Mapping[str, str] | None = None) -> str | None:
    """The name a person gave the paid account whose key is in use (``BN_PROVIDER_ACCOUNT_<PROVIDER>``), never the key. Not named or
    not usable as a name: unknown."""
    name = (os.environ if env is None else env).get(ACCOUNT_ENV + re.sub(r"[^A-Za-z0-9]", "_", provider_id).upper(), "").strip()
    if name and not ACCOUNT_NAME.fullmatch(name):
        log.warning("the name of the paid account of %s is not usable and is left out", provider_id)  # never the value: it may be a key
        return None
    return name or None


def write(conn: Connection, request_id: Any, *, now: bool = False, cached: int | None = None) -> int:
    """The lines of one ended order, once. The transaction is in the scope of its client (and brand). Returns the new lines.
    ``now``: the order has just ended, so the account named today is the one it used; for an older order it stays unknown.
    ``cached``: the part of the input from the provider's cache, which only the answer itself tells; a later settlement keeps it."""
    r = conn.execute(text(f"SELECT {ORDER_COLS} FROM provider_requests WHERE request_id=:r"), {"r": request_id}).mappings().first()
    if r is None or r["state"] not in OUTCOME:
        return 0
    o, new = dict(r), 0
    if not o["synthetic"]:
        told = conn.execute(text("SELECT provider_account_ref FROM usage_records WHERE tenant_id=:t AND request_id=:r AND line_id='order'"),
                            {"t": o["tenant_id"], "r": str(o["request_id"])}).first()
        o["account"] = told[0] if told else account_of(o["provider_id"]) if now else None
    if cached is None and o["state"] == "RECONCILED":
        cached = conn.execute(text("SELECT CAST(quantity AS bigint) FROM usage_records WHERE tenant_id=:t AND request_id=:r AND line_id='cached'"),
                              {"t": o["tenant_id"], "r": str(o["request_id"])}).scalar()
    o["cached_input_units"] = cached
    for x in lines_of(o, trace_of(conn, o)):
        new += conn.execute(text(
            "INSERT INTO usage_records (usage_record_id, tenant_id, brand_id, property_id, provider_id, request_id, line_id, meter,"
            " unit, quantity, outcome, execution_id, task_id, step_id, role_id, capability_id, asset_sha256, reservation_id, source,"
            " synthetic, occurred_at, record_sha256, recorded_by, provider_account_ref, replaces) VALUES (:usage_record_id, :tenant_id, :brand_id,"
            " :property_id, :provider_id, :request_id, :line_id, :meter, :unit, CAST(:quantity AS numeric), :outcome, :execution_id,"
            " :task_id, :step_id, :role_id, :capability_id, :asset_sha256, CAST(:reservation_id AS uuid), :source, :synthetic,"
            " CAST(:occurred_at AS timestamptz), :record_sha256, :by, :provider_account_ref, (SELECT usage_record_id FROM usage_records WHERE"
            " usage_record_id=:replaces)) ON CONFLICT DO NOTHING"), {**x, "by": RECORDER}).rowcount
    if not o["synthetic"]:
        lock_prices(conn, o)
    return new


def record(conn: Connection, request_id: Any, cached: int | None = None) -> None:
    """For the gateway: a fault here never undoes what the gateway has to write about money. The page of the costs finds the
    order without its line and writes it (``catch_up``)."""
    try:
        with conn.begin_nested():
            write(conn, request_id, now=True, cached=cached)
    except Exception:  # noqa: BLE001 - see above
        log.exception("the usage line of provider request %s was not written", request_id)


def catch_up(db: Any, tenant: str) -> int:
    """Lines for ended orders that have none: those from before this version, and any that ``record`` could not write."""
    with db.scoped(tenant) as conn:
        missing = conn.execute(text(
            "SELECT p.request_id, p.brand_id FROM provider_requests p WHERE p.tenant_id=:t AND p.state = ANY(:s) AND NOT EXISTS ("
            "SELECT 1 FROM usage_records u WHERE u.tenant_id=p.tenant_id AND u.provider_id=p.provider_id AND u.request_id="
            "p.request_id::text AND u.line_id = CASE p.state WHEN 'RECONCILED' THEN 'order-settled' ELSE 'order' END)"
            " ORDER BY p.created_at LIMIT 5000"), {"t": tenant, "s": list(OUTCOME)}).all()
    n = 0
    for brand in {b for _, b in missing}:
        with db.scoped(tenant, brand) as conn:
            n += sum(1 for rid, b in missing if b == brand and write(conn, rid) > 0)
    return n


# ---- what an order cost ----------------------------------------------------------------------------------------------------
def staging_of(conn: Connection, tenant: str, keys: list[str]) -> dict[str, dict[str, Any]]:
    """What the gateway's own ledger says about each order: the reserved estimate, whether the cost is known, a correction."""
    out: dict[str, dict[str, Any]] = {}
    for u in conn.execute(text("SELECT request_key, kind, estimate_microcredits, cost_microcredits, cost_status, run_id FROM"
                               " staging_usage_records WHERE tenant_id=:t AND request_key = ANY(:k) ORDER BY seq"),
                          {"t": tenant, "k": keys}).mappings():
        x = out.setdefault(u["request_key"], {"estimate": None, "status": None, "corrected": None})
        if u["kind"] == "RESERVED":
            x["estimate"] = u["estimate_microcredits"]
        elif u["kind"] == "CORRECTION":
            x["corrected"] = u["cost_microcredits"]
        elif u["cost_status"]:
            x["status"] = u["cost_status"]
    return out


def cost(o: dict[str, Any], s: dict[str, Any] | None) -> tuple[str, int | None]:
    """``(class, micro US dollars)``. Classes: reconciled, measured, estimated, unknown, not_charged, simulated."""
    s = s or {}
    if o["synthetic"]:
        return "simulated", None
    if s.get("corrected") is not None:
        return "reconciled", int(s["corrected"])
    if not_charged(o):
        return "not_charged", 0
    if o["state"] == "RECONCILED":
        return ("unknown", None) if o["cost_microcredits"] is None else (
            "estimated" if s.get("status") == "ESTIMATED" else "reconciled", int(o["cost_microcredits"]))
    if o["state"] == "SUCCEEDED" and o["cost_microcredits"] is not None:
        return ("measured" if s.get("status") == "KNOWN" else "estimated"), int(o["cost_microcredits"])
    return ("unknown", None) if s.get("estimate") is None else ("estimated", int(s["estimate"]))


def _by_rate(cards: list[dict[str, Any]], o: dict[str, Any]) -> tuple[str, str, int, bool] | None:
    """``(reference, currency, amount in millionths, example)`` from the recorded rates of that moment, or nothing."""
    total, refs, currency, example = Decimal(0), [], None, False
    for x in lines_of(o):
        if x["meter"] in um.PART_OF:
            continue
        c = um.select_rate(cards, o["provider_id"], x["meter"], x["occurred_at"])
        if c is None or c["unit"] != x["unit"] or x["quantity"] is None or c["currency"] not in CARD_CURRENCIES:
            continue
        if currency not in (None, c["currency"]):
            return None
        currency, example = c["currency"], example or bool(c["synthetic"])
        total += Decimal(x["quantity"]) * Decimal(str(c["rate_per_unit"]))
        refs.append(f"{c['rate_card_id']}:v{c['version']}")
    return ("+".join(refs)[:300], currency, half_up(total * MICRO), example) if refs and currency else None


def lock_prices(conn: Connection, *found: dict[str, Any]) -> None:
    """Keep what counted at the moment of each order (all of one client). Rates belong to the operator; the lock belongs to the
    client's order. Asked once for all of them: a report over many orders must not ask the same for every single one."""
    if not found:
        return
    tenant = found[0]["tenant_id"]
    have: dict[str, set[str]] = {}
    for rid, kind in conn.execute(text("SELECT request_id, kind FROM usage_price_locks WHERE tenant_id=:t AND request_id = ANY(:r)"),
                                  {"t": tenant, "r": [o["request_id"] for o in found]}):
        have.setdefault(str(rid), set()).add(kind)
    staging = staging_of(conn, tenant, [o["idempotency_key"] for o in found])
    todo = []
    for o in found:
        klass, kinds = cost(o, staging.get(o["idempotency_key"]))[0], have.get(str(o["request_id"]), set())
        # A lock is final. An order on its way, or with an outcome nobody knows, has no final figures yet: it gets the rate when it
        # has them. The exchange rate is that of the day it went out: one that has not gone out has no such day yet.
        by_rate = klass in ("estimated", "unknown") and "RATE" not in kinds and o["state"] in PRICED
        need_fx = "FX" not in kinds and (o.get("started_at") is not None or o["state"] in OUTCOME)
        if klass not in ("simulated", "not_charged") and (need_fx or by_rate):
            todo.append((o, by_rate, need_fx))
    if not todo:
        return
    with as_operator(conn):
        cards = {p: evidence(conn, "usage_rate_cards", p) for p in {o["provider_id"] for o, by_rate, _ in todo if by_rate}}
        rates = evidence(conn, "usage_fx_records")
    for o, by_rate, need_fx in todo:
        fx = um.select_fx(rates, GATEWAY_CURRENCY, format_utc(began(o))) if need_fx else None
        by = _by_rate(cards[o["provider_id"]], o) if by_rate else None
        rows = []
        if fx is not None:
            rows.append({"k": "FX", "ref": fx["fx_id"], "c": GATEWAY_CURRENCY, "rate": str(fx["rate"]), "a": None, "e": bool(fx["synthetic"])})
        if by is not None:
            rows.append({"k": "RATE", "ref": by[0], "c": by[1], "rate": None, "a": by[2], "e": by[3]})
        for x in rows:
            conn.execute(text("INSERT INTO usage_price_locks (tenant_id, request_id, kind, ref, currency, rate, amount_micro, example)"
                              " VALUES (:t, :r, :k, :ref, :c, CAST(:rate AS numeric), :a, :e) ON CONFLICT DO NOTHING"),
                         {"t": tenant, "r": o["request_id"], **x})


def evidence(conn: Connection, table: str, provider: str | None = None, *, waiting: bool = False) -> list[dict[str, Any]]:
    """Rates or exchange rates of the operator, their times as text, the way ``usage_meter`` compares them. Only those that count;
    ``waiting``: also those that a second person has not approved."""
    count = None if waiting else second.table_counts(table)
    rows = conn.execute(text(f"SELECT e.* FROM {table} e WHERE e.tenant_id=:o" + (" AND e.provider_id=:p" if provider else "") + (f" AND {count}" if count else "")),
                        {"o": operator_tenant(), **({"p": provider} if provider else {})}).mappings()
    return [{k: format_utc(v) if isinstance(v, datetime) else v for k, v in r.items()} for r in rows]


def money(klass: str, micro: int | None, locks: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The cost in its currency and in rupees. A cost after a recorded rate counts where nothing better is known."""
    rate, fx, currency = locks.get("RATE"), locks.get("FX"), GATEWAY_CURRENCY
    if klass not in ("estimated", "unknown"):
        rate = None
    if rate is not None:
        klass, micro, currency = "estimated", int(rate["amount_micro"]), rate["currency"]
    if currency == "INR":
        fx = None
        inr = None if micro is None else micro * 100
    else:
        inr = 0 if klass == "not_charged" else to_micropaisa(micro, fx["rate"] if fx else None)
    return {"class": klass, "currency": currency, "micro": micro, "inr_micropaisa": inr, "rate_ref": rate["ref"] if rate else None,
            "fx_ref": fx["ref"] if fx else None, "fx_rate": format(Decimal(fx["rate"]).normalize(), "f") if fx else None,
            "example": bool((rate and rate["example"]) or (fx and fx["example"]))}


__all__ = ["ACCOUNT_ENV", "CARD_CURRENCIES", "ORDER_COLS", "RECORDER", "account_of", "catch_up", "cost", "evidence", "lines_of", "lock_prices", "money", "record",
           "run_and_step", "staging_of", "write"]
