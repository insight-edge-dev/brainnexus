"""Universal usage metering and cost DNA (W29): pure, deterministic functions (no DB, no clock, no provider).

Shared with other lanes (e.g. the W30 credit ledger, which references a usage record only by its text
``usage_record_id``). Every amount is a ``Decimal`` serialized as a string; a value that cannot be known is the
string ``"UNKNOWN"`` with a reason, never ``0``. No rate or FX value is ever invented: a cost is computed only
from a supplied rate-card version (source RECORDED or SYNTHETIC, with its ``source_ref``) and an INR amount only
from a supplied FX evidence record.

Public API (all pure):

* ``usage_record_id(tenant_id, provider_id, request_id, line_id) -> str`` - stable id ``ur-<24 hex>`` of one
  provider request + meter line; the dedup key.
* ``record_sha256(line) -> str`` - content hash of one usage line (identity + quantity + outcome + trace).
* ``dedup_lines(lines) -> DedupResult`` - first occurrence of each id wins; exact repeats are ``duplicates``,
  same id with different content are ``conflicts`` (never merged, never summed twice).
* ``spend_cap_decision(synthetic, quantity, cap_microcredits=0) -> (allowed, reason)`` - zero-spend rule: a
  non-synthetic line with a non-zero quantity is real spend and is denied while the cap is 0.
* ``select_rate(rates, provider_id, meter, at) -> dict | None`` - the rate-card version effective at ``at``
  (latest ``effective_from <= at``, highest version on ties). A newer version never re-prices older lines.
* ``select_fx(fx_records, currency, at) -> dict | None`` - latest FX evidence (currency -> INR) with
  ``as_of <= at``.
* ``price_line(line, rates, fx_records) -> dict`` - ``cost`` / ``cost_inr`` as decimal strings or UNKNOWN.
* ``cost_dna(priced_lines, group_by) -> dict`` - totals per group, counts of failed/incomplete/unknown lines,
  ``reconciled`` iff the per-group totals sum to the sum of unique lines.
* ``allocate(source_total, weights) -> dict`` - largest-remainder split at 6 decimals; shares sum exactly to the
  source total; an UNKNOWN total gives UNKNOWN shares.
* ``reconcile_invoice(entries, metered) -> dict`` - duplicate entries ignored, corrections (higher revision)
  supersede but keep the old entry, discrepancies listed for the billing owner (never resolved here).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from typing import Any

UNKNOWN = "UNKNOWN"
OUTCOMES = ("SUCCEEDED", "FAILED", "INCOMPLETE")
SOURCES = ("MOCK_GATEWAY", "RECORDED_EXPORT", "SYNTHETIC")  # what a person can enter; PROVIDER_GATEWAY is the system's own
RATE_SOURCES = ("RECORDED", "SYNTHETIC")
QUANT = Decimal("0.000001")
TARGET_CURRENCY = "INR"


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def dec(v: Any) -> Decimal | None:
    """A finite decimal, or None (missing/unknown). Never coerces a missing value to 0."""
    if v is None or v == UNKNOWN or v == "":
        return None
    try:
        d = Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


def fmt(d: Decimal | None) -> str:
    return UNKNOWN if d is None else str(d.quantize(QUANT))


def usage_record_id(tenant_id: str, provider_id: str, request_id: str, line_id: str) -> str:
    return "ur-" + _sha(["usage", tenant_id, provider_id, request_id, line_id])[:24]


PART_OF = {"cached_input_units": "input_units"}  # T29: counted inside the other meter already; kept as a figure, never charged again
IDENTITY = ("tenant_id", "provider_id", "request_id", "line_id")
CONTENT = ("brand_id", "meter", "unit", "quantity", "outcome", "execution_id", "task_id", "step_id", "role_id",
           "capability_id", "asset_sha256", "reservation_id", "source", "synthetic", "occurred_at")


def record_sha256(line: Mapping[str, Any]) -> str:
    q = dec(line.get("quantity"))
    body = {k: line.get(k) for k in IDENTITY + CONTENT}
    body["quantity"] = fmt(q)
    if line.get("provider_account_ref"):  # Mission 45: lines without one keep the digest they were stored with
        body["provider_account_ref"] = line["provider_account_ref"]
    return _sha(body)


@dataclass
class DedupResult:
    unique: list[dict[str, Any]] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)  # usage_record_ids repeated with identical content
    conflicts: list[str] = field(default_factory=list)  # same id, different content (first kept, flagged)


def dedup_lines(lines: Iterable[Mapping[str, Any]]) -> DedupResult:
    out, seen = DedupResult(), {}
    for ln in lines:
        rid = ln.get("usage_record_id") or usage_record_id(*(str(ln.get(k) or "") for k in IDENTITY))
        h = ln.get("record_sha256") or record_sha256(ln)
        if rid in seen:
            (out.duplicates if seen[rid] == h else out.conflicts).append(rid)
            continue
        seen[rid] = h
        out.unique.append({**ln, "usage_record_id": rid, "record_sha256": h})
    return out


def spend_cap_decision(synthetic: bool, quantity: Any, cap_microcredits: int = 0) -> tuple[bool, str]:
    q = dec(quantity)
    if synthetic:
        return True, "synthetic usage (never real spend)"
    if q is not None and q == 0:
        return True, "real usage line with zero quantity"
    if cap_microcredits <= 0:
        return False, "real spend denied: spend cap is 0 (paid usage OFF)" if q is not None else \
            "real usage with unknown quantity denied: spend cap is 0 (paid usage OFF)"
    return False, "real spend is never authorized in the sandbox"  # pragma: no cover - cap is 0 by policy


def select_rate(rates: Iterable[Mapping[str, Any]], provider_id: str, meter: str, at: str | None) -> dict | None:
    if not at:
        return None
    ok = [dict(r) for r in rates if r.get("provider_id") == provider_id and r.get("meter") == meter
          and r.get("source") in RATE_SOURCES and r.get("source_ref") and str(r.get("effective_from") or "") <= at
          and dec(r.get("rate_per_unit")) is not None]
    if not ok:
        return None
    return max(ok, key=lambda r: (str(r["effective_from"]), int(r.get("version") or 0)))


def select_fx(fx_records: Iterable[Mapping[str, Any]], currency: str | None, at: str | None) -> dict | None:
    if not currency or not at:
        return None
    ok = [dict(f) for f in fx_records if f.get("from_currency") == currency
          and f.get("to_currency") == TARGET_CURRENCY and f.get("source_ref") and str(f.get("as_of") or "") <= at
          and (dec(f.get("rate")) or Decimal(0)) > 0]
    return max(ok, key=lambda f: str(f["as_of"])) if ok else None


def price_line(line: Mapping[str, Any], rates: Iterable[Mapping[str, Any]],
               fx_records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Price one usage line by the rate version effective when it occurred; UNKNOWN (with reasons) otherwise."""
    reasons: list[str] = []
    q = dec(line.get("quantity"))
    if q is None:
        reasons.append("quantity missing")
    at = line.get("occurred_at")
    if not line.get("synthetic", True):  # Mission 45 (T30): an example rate never prices a real order
        rates, fx_records = ([x for x in xs if not x.get("synthetic", True)] for xs in (rates, fx_records))
    whole = PART_OF.get(str(line.get("meter")))
    rate = select_rate(rates, str(line.get("provider_id")), whole or str(line.get("meter")), at)
    if whole:
        reasons.append(f"a part of {whole}, which is priced on its own line")
    if rate is None:
        reasons.append("no supplied rate-card version effective at the usage time" if line.get("synthetic", True) else
                       "no rate that a second person approved; what real orders cost is counted for the platform administrator")
    elif rate.get("unit") and line.get("unit") and rate["unit"] != line["unit"]:
        reasons.append(f"unit mismatch ({line['unit']} vs rate {rate['unit']})")
        rate = None
    cost = None if q is None or rate is None else Decimal(0) if whole else q * dec(rate["rate_per_unit"])  # type: ignore[operator]
    currency = rate.get("currency") if rate else None
    cost_inr: Decimal | None = None
    fx = None
    if cost is not None:
        if currency == TARGET_CURRENCY:
            cost_inr = cost
        else:
            fx = select_fx(fx_records, currency, at)
            if fx is None:
                reasons.append(f"no FX evidence {currency}->INR at the usage time")
            else:
                cost_inr = cost * dec(fx["rate"])  # type: ignore[operator]
    return {"usage_record_id": line.get("usage_record_id"), "cost": fmt(cost), "currency": currency or UNKNOWN,
            "cost_inr": fmt(cost_inr),
            "rate": ({"rate_card_id": rate.get("rate_card_id"), "version": int(rate.get("version") or 0),
                      "rate_per_unit": str(rate["rate_per_unit"]), "source": rate["source"],
                      "source_ref": rate["source_ref"], "synthetic": bool(rate.get("synthetic", True))}
                     if rate else None),
            "fx": ({"fx_id": fx.get("fx_id"), "rate": str(fx["rate"]), "as_of": fx["as_of"],
                    "source_ref": fx["source_ref"], "synthetic": bool(fx.get("synthetic", True))} if fx else None),
            "known": cost_inr is not None, "reasons": reasons}


def cost_dna(priced: Iterable[Mapping[str, Any]], group_by: str = "execution_id") -> dict[str, Any]:
    """Totals per group (``execution_id``/``task_id``/``asset_sha256``) over unique priced lines.

    ``priced`` items carry the line fields plus ``cost_inr``/``known``. Unknown costs are counted, never summed
    as 0; failed and incomplete lines stay visible (their actual usage is still metered and priced)."""
    groups: dict[str, dict[str, Any]] = {}
    total, seen, n = Decimal(0), set(), 0
    unknown = failed = incomplete = 0
    for ln in priced:
        rid = ln.get("usage_record_id")
        if rid in seen:
            continue
        seen.add(rid)
        n += 1
        key = str(ln.get(group_by) or UNKNOWN)
        g = groups.setdefault(key, {"group": key, "lines": 0, "known_total_inr": Decimal(0), "unknown_lines": 0,
                                    "failed_lines": 0, "incomplete_lines": 0, "usage_record_ids": []})
        g["lines"] += 1
        g["usage_record_ids"].append(rid)
        c = dec(ln.get("cost_inr"))
        if c is None:
            g["unknown_lines"] += 1
            unknown += 1
        else:
            g["known_total_inr"] += c
            total += c
        if ln.get("outcome") == "FAILED":
            g["failed_lines"] += 1
            failed += 1
        elif ln.get("outcome") == "INCOMPLETE":
            g["incomplete_lines"] += 1
            incomplete += 1
    rows = []
    for g in sorted(groups.values(), key=lambda x: x["group"]):
        complete = g["unknown_lines"] == 0
        rows.append({**g, "known_total_inr": fmt(g["known_total_inr"]),
                     "total_inr": fmt(g["known_total_inr"]) if complete else UNKNOWN, "complete": complete})
    group_sum = sum((dec(r["known_total_inr"]) or Decimal(0) for r in rows), Decimal(0))
    group_lines = sum(r["lines"] for r in rows)
    return {"group_by": group_by, "groups": rows, "unique_lines": n, "known_total_inr": fmt(total),
            "total_inr": fmt(total) if unknown == 0 else UNKNOWN, "unknown_lines": unknown, "failed_lines": failed,
            "incomplete_lines": incomplete,
            "reconciled": group_lines == n and group_sum.quantize(QUANT) == total.quantize(QUANT)}


def allocate(source_total: Any, weights: Mapping[str, Any]) -> dict[str, Any]:
    """Split one shared-resource total across brands by explicit weights (largest remainder at 6 decimals)."""
    tot = dec(source_total)
    w = {b: dec(v) for b, v in weights.items()}
    if not w or any(v is None or v < 0 for v in w.values()) or sum(w.values()) <= 0:  # type: ignore[arg-type]
        return {"shares": {b: UNKNOWN for b in weights}, "sum": UNKNOWN, "source_total": fmt(tot),
                "balanced": False, "reason": "allocation basis missing or invalid (weights must be >= 0, sum > 0)"}
    if tot is None:
        return {"shares": {b: UNKNOWN for b in weights}, "sum": UNKNOWN, "source_total": UNKNOWN, "balanced": False,
                "reason": "source total unknown"}
    wsum = sum(w.values())  # type: ignore[arg-type]
    units = int((tot / QUANT).to_integral_value(rounding=ROUND_DOWN))
    raw = {b: Decimal(units) * v / wsum for b, v in w.items()}  # type: ignore[operator]
    base = {b: int(r.to_integral_value(rounding=ROUND_DOWN)) for b, r in raw.items()}
    rest = units - sum(base.values())
    for b in sorted(raw, key=lambda b: (-(raw[b] - base[b]), b))[:rest]:
        base[b] += 1
    shares = {b: Decimal(u) * QUANT for b, u in base.items()}
    s = sum(shares.values(), Decimal(0))
    return {"shares": {b: fmt(v) for b, v in sorted(shares.items())}, "sum": fmt(s), "source_total": fmt(tot),
            "balanced": s == tot.quantize(QUANT, rounding=ROUND_DOWN), "reason": None}


def invoice_entry_sha256(e: Mapping[str, Any]) -> str:
    return _sha({k: (fmt(dec(e.get(k))) if k in ("amount", "quantity") else e.get(k))
                 for k in ("provider_id", "invoice_id", "line_id", "revision", "meter", "quantity", "amount",
                           "currency", "period_start", "period_end")})


def reconcile_invoice(entries: Iterable[Mapping[str, Any]], metered: Mapping[tuple[str, str], Any],
                      tolerance: Any = "0") -> dict[str, Any]:
    """``metered`` maps (provider_id, currency) -> metered known total (decimal string or UNKNOWN).

    Duplicate entries (same content hash) are ignored; for each (provider, invoice, line) the highest revision is
    effective and earlier revisions are retained as ``superseded``. Each difference beyond ``tolerance`` and each
    UNKNOWN metered total is a discrepancy routed to the billing owner; nothing is adjusted automatically."""
    seen, dups, kept = set(), [], []
    for e in entries:
        h = e.get("entry_sha256") or invoice_entry_sha256(e)
        if h in seen:
            dups.append(h)
            continue
        seen.add(h)
        kept.append({**e, "entry_sha256": h})
    eff: dict[tuple[str, str, str], dict[str, Any]] = {}
    for e in kept:
        k = (str(e["provider_id"]), str(e["invoice_id"]), str(e["line_id"]))
        if k not in eff or int(e.get("revision") or 0) > int(eff[k].get("revision") or 0):
            eff[k] = e
    superseded = sorted(e["entry_sha256"] for e in kept if eff[(str(e["provider_id"]), str(e["invoice_id"]),
                                                                  str(e["line_id"]))] is not e)
    invoiced: dict[tuple[str, str], Decimal | None] = {}
    for e in eff.values():
        k = (str(e["provider_id"]), str(e.get("currency") or UNKNOWN))
        a, prev = dec(e.get("amount")), invoiced.get(k, Decimal(0))
        invoiced[k] = None if (a is None or prev is None) else prev + a
    tol = dec(tolerance) or Decimal(0)
    discrepancies = []
    for k in sorted(set(invoiced) | set(metered)):
        inv, met = invoiced.get(k), dec(metered.get(k)) if k in metered else None
        if k not in invoiced:
            discrepancies.append({"provider_id": k[0], "currency": k[1], "invoiced": UNKNOWN, "metered": fmt(met),
                                  "kind": "METERED_NOT_INVOICED"})
        elif inv is None or met is None:
            discrepancies.append({"provider_id": k[0], "currency": k[1], "invoiced": fmt(inv), "metered": fmt(met),
                                  "kind": "UNKNOWN_AMOUNT"})
        elif abs(inv - met) > tol:
            discrepancies.append({"provider_id": k[0], "currency": k[1], "invoiced": fmt(inv), "metered": fmt(met),
                                  "kind": "AMOUNT_MISMATCH", "difference": fmt(inv - met)})
    return {"entries_received": len(kept) + len(dups), "duplicates_ignored": dups,
            "effective": sorted((e["entry_sha256"] for e in eff.values())), "superseded_retained": superseded,
            "invoiced": {f"{k[0]}:{k[1]}": fmt(v) for k, v in sorted(invoiced.items())},
            "discrepancies": discrepancies,
            "routed_to": "billing_owner" if discrepancies else None, "auto_resolved": False}


__all__ = ["UNKNOWN", "OUTCOMES", "SOURCES", "RATE_SOURCES", "TARGET_CURRENCY", "dec", "fmt", "usage_record_id",
           "record_sha256", "DedupResult", "dedup_lines", "spend_cap_decision", "select_rate", "select_fx",
           "price_line", "cost_dna", "allocate", "invoice_entry_sha256", "reconcile_invoice"]
