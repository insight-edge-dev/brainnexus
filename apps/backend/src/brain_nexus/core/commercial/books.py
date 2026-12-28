"""What a platform administrator enters about the suppliers: rates and exchange rates (T30), shared costs (T32), invoices of
providers and the decision about every difference (T33). Stored for the operator; nothing entered is changed later, a
correction is a new row. Migrations 0008 and 0065.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.agents.central_brain import usage_meter as um
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, claim, operator_tenant, require_platform_admin, row
from brain_nexus.core.commercial import orders, second
from brain_nexus.core.commercial.common import GATEWAY_CURRENCY, MICRO, audit_row, half_up, now_utc, to_micropaisa, words
from brain_nexus.core.commercial.costs import IST, Orders, window
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.notifications import notify

WEIGHT_UNITS = 10**12  # the weights are stored with twelve decimals and must sum to exactly one


def split(total: int, weights: dict[str, Decimal]) -> dict[str, int]:
    """Whole units, largest remainder first: the shares always add up to the whole."""
    s = sum(weights.values())
    raw = {k: Decimal(total) * w / s for k, w in weights.items()}
    out = {k: int(v.to_integral_value(rounding=ROUND_DOWN)) for k, v in raw.items()}
    for k in sorted(raw, key=lambda k: (-(raw[k] - out[k]), k))[:total - sum(out.values())]:
        out[k] += 1
    return out


def _time(v: str) -> datetime:
    return datetime.fromisoformat(v.replace("Z", "+00:00"))


def _plain(v: Any) -> str | None:
    return None if v is None else format(Decimal(v).normalize(), "f")


def _micro(v: Any) -> int | None:
    d = um.dec(v)
    return None if d is None else half_up(d * MICRO)


class Books:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings, self.clients = db, settings, ClientStore(db, settings)

    def _conn(self) -> Any:
        self.clients.ensure_operator()
        return self.db.scoped(operator_tenant())

    # ---- rates -------------------------------------------------------------------------------------------------------------
    def rates(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        now = format_utc(now_utc())
        with self._conn() as conn:
            claim(conn, operator_tenant(), platform=True)
            cards, fx = (orders.evidence(conn, t, waiting=True) for t in ("usage_rate_cards", "usage_fx_records"))
            by, by_fx = (second.states(conn, k, p) for k in ("SUPPLIER_RATE", "EXCHANGE_RATE"))
        meters: set[tuple[str, str, str]] = set()
        for t in self.clients.tenant_ids():
            with self.db.scoped(t) as conn:
                meters |= {(r[0], r[1], r[2]) for r in conn.execute(text(
                    "SELECT DISTINCT provider_id, meter, unit FROM usage_records WHERE tenant_id=:t AND source='PROVIDER_GATEWAY'"), {"t": t})
                    if r[1] not in um.PART_OF}
        done = ("not_needed", "approved")
        for c in cards:
            c["second"] = by[f"{c['provider_id']}:{c['meter']}:{c['version']}"]
        for f in fx:
            f["second"] = by_fx[f["fx_id"]]
        good = [c for c in cards if c["second"]["state"] in done]
        used = um.select_fx([f for f in fx if f["second"]["state"] in done], GATEWAY_CURRENCY, now)
        cards.sort(key=lambda c: (c["provider_id"], c["meter"], -c["version"]))
        fx.sort(key=lambda f: f["as_of"], reverse=True)
        return {"cards": [{**{k: c[k] for k in ("rate_card_id", "provider_id", "meter", "unit", "version", "currency", "effective_from", "source_ref",
                                                "recorded_by", "created_at", "second")},
                           "taxes": c["taxes"], "fees": c["fees"], "rate_per_unit": _plain(c["rate_per_unit"]), "example": bool(c["synthetic"]),
                           "in_force": (um.select_rate(good, c["provider_id"], c["meter"], now) or {}).get("version") == c["version"]}
                          for c in cards],
                "fx": [{**{k: f[k] for k in ("fx_id", "from_currency", "as_of", "source_ref", "recorded_by", "created_at", "second")}, "rate": _plain(f["rate"]),
                        "example": bool(f["synthetic"]), "in_force": bool(used and used["fx_id"] == f["fx_id"])} for f in fx],
                "meters": [{"provider_id": a, "meter": b, "unit": c} for a, b, c in sorted(meters)]}

    def add_rate(self, p: Principal, b: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        src, op = words(b["source_ref"], "where the rate comes from", 3, 300), operator_tenant()
        with self._conn() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('bn-supplier-rates'))"))
            last = conn.execute(text("SELECT coalesce(max(version), 0) FROM usage_rate_cards WHERE tenant_id=:o AND provider_id=:p AND meter=:m"),
                                {"o": op, "p": b["provider_id"], "m": b["meter"]}).scalar_one()
            if b["expected_version"] != last:
                raise ClientError(409, "VERSION_CONFLICT", "somebody entered a newer rate; read it first", {"version": last})
            conn.execute(text(
                "INSERT INTO usage_rate_cards (rate_card_id, tenant_id, provider_id, meter, unit, version, rate_per_unit, currency, effective_from,"
                " source, source_ref, synthetic, recorded_by, taxes, fees) VALUES (:i, :o, :p, :m, :u, :v, CAST(:r AS numeric), :c, :f, :s, :sr, :ex, :a,"
                " :tx, :fe)"),
                {"i": f"{b['provider_id']}-{b['meter']}", "o": op, "p": b["provider_id"], "m": b["meter"], "u": b["unit"], "v": last + 1,
                 "r": str(b["rate_per_unit"]), "c": b["currency"], "f": b["effective_from"], "s": "SYNTHETIC" if b["example"] else "RECORDED",
                 "sr": src, "ex": b["example"], "a": p.actor_id, "tx": b.get("taxes"), "fe": b.get("fees")})
            audit_row(conn, self.settings, op, p.actor_id, "commercial.rate_added", f"rate:{b['provider_id']}:{b['meter']}",
                      {"taxes": b.get("taxes"), "fees": b.get("fees"), "version": last + 1, "rate_per_unit": str(b["rate_per_unit"]), "currency": b["currency"], "source": src, "example": b["example"]})
            second.ask(conn, "SUPPLIER_RATE", f"{b['provider_id']}:{b['meter']}:{last + 1}", p.actor_id)
        return self.rates(p)

    def add_fx(self, p: Principal, b: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        src, op, at = words(b["source_ref"], "where the rate comes from", 3, 300), operator_tenant(), format_utc(b["as_of"])
        if b["as_of"] > now_utc() + timedelta(minutes=5):
            raise ClientError(422, "VALIDATION_FAILED", "an exchange rate of the future is not known")
        fid = "fx-" + hashlib.sha256(json.dumps([op, b["from_currency"], "INR", at]).encode()).hexdigest()[:24]
        with self._conn() as conn:
            if not conn.execute(text(
                    "INSERT INTO usage_fx_records (fx_id, tenant_id, from_currency, to_currency, rate, as_of, source, source_ref, synthetic,"
                    " recorded_by) VALUES (:i, :o, :f, 'INR', CAST(:r AS numeric), CAST(:at AS timestamptz), :s, :sr, :ex, :a) ON CONFLICT DO NOTHING"),
                    {"i": fid, "o": op, "f": b["from_currency"], "r": str(b["rate"]), "at": at, "s": "SYNTHETIC" if b["example"] else "RECORDED",
                     "sr": src, "ex": b["example"], "a": p.actor_id}).rowcount:
                raise ClientError(409, "FX_EXISTS", "an exchange rate for this moment is stored already and never changes; enter a later one")
            audit_row(conn, self.settings, op, p.actor_id, "commercial.fx_added", f"fx:{fid}",
                      {"rate": str(b["rate"]), "as_of": at, "source": src, "example": b["example"]})
            second.ask(conn, "EXCHANGE_RATE", fid, p.actor_id)
        return self.rates(p)

    # ---- shared costs --------------------------------------------------------------------------------------------------------
    def _names(self) -> dict[str, str]:
        out = {}
        for t in self.clients.tenant_ids():
            with self.db.scoped(t) as conn:
                r = conn.execute(text("SELECT coalesce(display_name, name) AS n, status FROM tenants WHERE tenant_id=:t"), {"t": t}).one()
                if r.status != "archived":
                    out[t] = r.n
        return out

    def shared(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        op, names = operator_tenant(), self._names()
        with self._conn() as conn:
            claim(conn, op, platform=True)
            costs = [row(r) for r in conn.execute(text(
                "SELECT cost_id, name, category, provider_id, amount_micro, currency, inr_micropaisa, fx_id, period_start, period_end, basis,"
                f" source_ref, example, replaces, tax_micro, fee_micro, purpose, reason, recorded_by, recorded_at, EXISTS (SELECT 1 FROM shared_costs n WHERE n.replaces=c.cost_id"
                f" AND {second.counts('SHARED_COST', 'n')}) AS replaced FROM shared_costs c WHERE tenant_id=:o ORDER BY recorded_at DESC LIMIT 200"), {"o": op}).mappings()]
            by = second.states(conn, "SHARED_COST", p)
            correcting = {c["replaces"] for c in costs if c["replaces"] and by[str(c["cost_id"])]["state"] == "waiting"}
            shares: dict[str, list[dict[str, Any]]] = {}
            for r in conn.execute(text("SELECT cost_id, client_id, weight, share_micro, share_inr_micropaisa FROM shared_cost_shares WHERE"
                                       " tenant_id=:o ORDER BY client_id"), {"o": op}).mappings():
                shares.setdefault(str(r["cost_id"]), []).append({
                    "client_id": r["client_id"], "client_name": names.get(r["client_id"], r["client_id"]), "weight": _plain(r["weight"]),
                    "share_micro": int(r["share_micro"]), "share_inr_micropaisa": r["share_inr_micropaisa"]})
        return {"items": [{**c, "shares": shares.get(str(c["cost_id"]), []), "second": by[str(c["cost_id"])],
                           "correction_waits": c["cost_id"] in correcting} for c in costs],
                "clients": [{"tenant_id": k, "name": v} for k, v in names.items()]}

    def _weights(self, b: dict[str, Any]) -> dict[str, Decimal]:
        names = self._names()
        given = {x["client_id"]: x.get("weight") for x in b.get("shares") or []}
        if set(given) - set(names):
            raise ClientError(422, "VALIDATION_FAILED", "an unknown or archived client was named")
        if b["basis"] == "WEIGHTS":
            w = {k: Decimal(str(v)) for k, v in given.items() if v is not None}
            if not w or len(w) != len(given) or sum(w.values()) != 1 or min(w.values()) < 0:
                raise ClientError(422, "WEIGHTS_NOT_ONE", "the parts must add up to exactly 1", {"sum": str(sum(w.values()))})
            return w
        ids = list(given) or list(names)
        if not ids:
            raise ClientError(409, "NO_CLIENTS", "there is no client to share a cost with")
        if b["basis"] == "EQUAL":
            return {k: Decimal(1) for k in ids}
        s, e = window(b["period_start"], b["period_end"])
        spent, book = {}, Orders(self.db, self.settings)
        for k in ids:
            mine = [o["cost"] for o in book.of_client(k, s, e) if not o["synthetic"] and b.get("provider_id") in (None, o["provider_id"])]
            if any(m["micro"] is None or m["currency"] != GATEWAY_CURRENCY for m in mine):
                raise ClientError(409, "USAGE_NOT_KNOWN", f"the cost of some orders of {names[k]} is not known, so the use cannot be compared;"
                                  " choose equal parts or your own parts")
            spent[k] = Decimal(sum(m["micro"] for m in mine))
        if sum(spent.values()) == 0:
            raise ClientError(409, "NO_USAGE", "nobody used anything in this period; choose equal parts or your own parts")
        return spent

    def add_shared(self, p: Principal, b: dict[str, Any]) -> dict[str, Any]:
        """``replaces``: the earlier entry that this one corrects; it stays and is marked as replaced."""
        require_platform_admin(p)
        name, why, src = words(b["name"], "name", 3, 200), words(b["reason"], "reason"), words(b["source_ref"], "document", 3, 300)
        end = window(b["period_start"], b["period_end"])[1]
        units = {} if b["basis"] == "NOT_SHARED_YET" else split(WEIGHT_UNITS, self._weights(b))
        op, old = operator_tenant(), b.get("replaces")
        with self._conn() as conn:
            claim(conn, op, platform=True)
            if old is not None:
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"bn-shared-cost:{old}"})
                was = conn.execute(text(
                    f"SELECT {second.counts('SHARED_COST', 'c')} AS counts, EXISTS (SELECT 1 FROM shared_costs n LEFT JOIN price_decisions d ON"
                    " d.tenant_id = n.tenant_id AND d.kind = 'SHARED_COST' AND d.ref = n.cost_id::text WHERE n.replaces = c.cost_id AND d.outcome IS"
                    " DISTINCT FROM 'REFUSED') AS corrected FROM shared_costs c WHERE tenant_id=:o AND cost_id::text=:c"),
                    {"o": op, "c": old}).mappings().first()
                if was is None or was["corrected"]:
                    raise ClientError(409, "ALREADY_REPLACED", "this cost was replaced already, its correction waits for a second person, or it does"
                                      " not exist")
                if not was["counts"]:
                    raise ClientError(409, "NOT_COUNTED", "this entry does not count, so there is nothing to correct; enter the cost again")
            fx = None if b["currency"] == "INR" else um.select_fx(orders.evidence(conn, "usage_fx_records"), b["currency"],
                                                                  format_utc(min(end, now_utc())))
            inr = b["amount_micro"] * 100 if b["currency"] == "INR" else to_micropaisa(b["amount_micro"], fx["rate"] if fx else None)
            cid = conn.execute(text(
                "INSERT INTO shared_costs (tenant_id, name, category, provider_id, amount_micro, currency, inr_micropaisa, fx_id, period_start,"
                " period_end, basis, source_ref, example, replaces, reason, recorded_by, tax_micro, fee_micro, purpose) VALUES (:o, :n, :ca, :p, :a, :c, :inr,"
                " :fx, :s, :e, :b, :sr, :ex, CAST(:old AS uuid), :w, :by, :tax, :fee, :pu) RETURNING cost_id"),
                {"o": op, "n": name, "ca": b["category"], "p": b.get("provider_id"), "a": b["amount_micro"], "c": b["currency"], "inr": inr,
                 "fx": fx["fx_id"] if fx else None, "s": b["period_start"], "e": b["period_end"], "b": b["basis"], "sr": src, "ex": b["example"],
                 "old": old, "w": why, "by": p.actor_id, "tax": b.get("tax_micro"), "fee": b.get("fee_micro"), "pu": b.get("purpose")}).scalar_one()
            parts = {k: Decimal(v) for k, v in units.items()}
            money = split(b["amount_micro"], parts) if parts else {}
            rupees = split(inr, parts) if parts and inr is not None else {}
            for k, u in units.items():
                conn.execute(text("INSERT INTO shared_cost_shares (tenant_id, cost_id, client_id, weight, share_micro, share_inr_micropaisa)"
                                  " VALUES (:o, :c, :k, :w, :m, :r)"),
                             {"o": op, "c": cid, "k": k, "w": Decimal(u) / WEIGHT_UNITS, "m": money[k], "r": rupees.get(k)})
            audit_row(conn, self.settings, op, p.actor_id, "commercial.shared_cost_added", f"shared:{cid}",
                      {"name": name, "amount_micro": b["amount_micro"], "currency": b["currency"], "basis": b["basis"], "replaces": old, "reason": why,
                       "purpose": b.get("purpose"), "tax_micro": b.get("tax_micro"), "fee_micro": b.get("fee_micro")})
            second.ask(conn, "SHARED_COST", str(cid), p.actor_id)
        return self.shared(p)

    # ---- invoices of the suppliers -------------------------------------------------------------------------------------------
    def enter_invoice(self, p: Principal, b: dict[str, Any]) -> dict[str, Any]:
        """The lines of one invoice. A line that is stored already is ignored; a corrected line needs the next revision."""
        require_platform_admin(p)
        op, new, known = operator_tenant(), 0, 0
        s, e = window(b["period_start"], b["period_end"])
        with self._conn() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"bn-supplier-invoice:{b['provider_id']}:{b['invoice_id']}"})
            for x in b["lines"]:
                line = {"provider_id": b["provider_id"], "invoice_id": b["invoice_id"], "line_id": x["line_id"], "revision": b["revision"],
                        "meter": x["meter"], "quantity": None if x.get("quantity") is None else str(x["quantity"]),
                        "amount": None if x.get("amount") is None else str(x["amount"]), "currency": b["currency"],
                        "period_start": format_utc(s), "period_end": format_utc(e)}
                sha = um.invoice_entry_sha256(line)
                if x.get("charge"):  # said by a person: a line that turns out to be a tax is another line
                    line["charge"] = x["charge"]
                    sha = hashlib.sha256(f"{sha}:{x['charge']}".encode()).hexdigest()
                stored = conn.execute(text("SELECT entry_sha256 FROM usage_invoice_entries WHERE tenant_id=:o AND provider_id=:provider_id AND"
                                           " invoice_id=:invoice_id AND line_id=:line_id AND revision=:revision"), {"o": op, **line}).scalar()
                if stored == sha:
                    known += 1
                    continue
                if stored is not None:
                    raise ClientError(409, "LINE_EXISTS", f"line {x['line_id']} is stored with other figures; enter the corrected invoice as revision"
                                      f" {b['revision'] + 1}")
                conn.execute(text(
                    "INSERT INTO usage_invoice_entries (entry_id, tenant_id, provider_id, invoice_id, line_id, revision, meter, quantity, amount,"
                    " currency, period_start, period_end, source, synthetic, entry_sha256, recorded_by, charge) VALUES (:id, :o, :provider_id, :invoice_id,"
                    " :line_id, :revision, :meter, CAST(:quantity AS numeric), CAST(:amount AS numeric), :currency, CAST(:period_start AS timestamptz),"
                    " CAST(:period_end AS timestamptz), :src, :ex, :h, :by, :charge)"),
                    {"charge": None, **line, "id": f"inv-{sha[:24]}", "o": op, "src": "SYNTHETIC" if b["example"] else "RECORDED_EXPORT", "ex": b["example"], "h": sha,
                     "by": p.actor_id})
                new += 1
            audit_row(conn, self.settings, op, p.actor_id, "commercial.supplier_invoice_entered", f"supplier-invoice:{b['invoice_id']}",
                      {"provider_id": b["provider_id"], "revision": b["revision"], "new_lines": new, "known_lines": known, "example": b["example"]})
        self._match(p, b["provider_id"], b["invoice_id"])
        return {**self.invoices(p), "new_lines": new, "ignored_lines": known}

    def check_invoice(self, p: Principal, provider: str, invoice: str) -> dict[str, Any]:
        """Compare again, for example after unclear orders were settled."""
        require_platform_admin(p)
        self._match(p, provider, invoice)
        return self.invoices(p)

    @staticmethod
    def _papers(entries: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
        """Every invoice with the lines that count now, and its span: provider, currency and period. A provider may bill one
        period with several invoices, or give something back with a negative one; those of one span are compared together."""
        eff: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
        for x in entries:
            mine = eff.setdefault((x["provider_id"], x["invoice_id"]), {})
            if x["line_id"] not in mine or x["revision"] > mine[x["line_id"]]["revision"]:
                mine[x["line_id"]] = x
        out = {}
        for k, v in eff.items():
            lines = list(v.values())
            newest = max(lines, key=lambda x: x["revision"])
            out[k] = {"lines": lines, "span": (k[0], newest["currency"], min(x["period_start"] for x in lines), max(x["period_end"] for x in lines))}
        return out

    @staticmethod
    def _apart(lines: list[dict[str, Any]]) -> dict[str, int | None]:
        """The price, the taxes and the payment fees of an invoice, each by itself. ``None``: the invoice names none, or not its amount;
        that is not zero, and nothing is worked out from a rate of a tax."""
        out: dict[str, int | None] = {}
        for k, kinds in (("price", (None, "PRICE")), ("tax", ("TAX",)), ("fee", ("PAYMENT_FEE",))):
            found = [_micro(x["amount"]) for x in lines if x["charge"] in kinds]
            out[k] = None if not found or None in found else sum(found)  # type: ignore[arg-type]
        return out

    def beside_the_price(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        """Taxes and payment fees of the invoices that touch the period, per provider and currency; real invoices only."""
        with self._conn() as conn:
            claim(conn, operator_tenant(), platform=True)
            papers = self._papers([x for x in orders.evidence(conn, "usage_invoice_entries") if not x["synthetic"]])
        sums: dict[tuple[str, str], dict[str, Any]] = {}
        for p in papers.values():
            provider, currency, s, e = p["span"]
            if _time(s) >= end or _time(e) <= start:
                continue
            a = self._apart(p["lines"])
            t = sums.setdefault((provider, currency), {"provider_id": provider, "currency": currency, "invoices": 0, "tax_micro": None, "fee_micro": None,
                                                       "without_tax": 0, "without_fee": 0})
            t["invoices"] += 1
            for k in ("tax", "fee"):
                if a[k] is None:
                    t[f"without_{k}"] += 1
                else:
                    t[f"{k}_micro"] = (t[f"{k}_micro"] or 0) + a[k]
        return [sums[k] for k in sorted(sums)]

    @staticmethod
    def _booked(conn: Connection, op: str, provider: str, currency: str, invoices: list[str]) -> int:
        """Differences of these invoices that a person accepted before: they are in the books and are not counted again."""
        return int(conn.execute(text(
            "SELECT coalesce(sum(d.adjustment_micro), 0) FROM billing_case_decisions d JOIN billing_cases c USING (case_id) WHERE c.tenant_id=:o AND"
            " c.provider_id=:p AND c.currency=:c AND c.invoice_id = ANY(:i) AND d.outcome='INVOICE_ACCEPTED'"),
            {"o": op, "p": provider, "c": currency, "i": invoices}).scalar_one())

    def _match(self, p: Principal, provider: str, invoice: str) -> None:
        op = operator_tenant()
        with self._conn() as conn:
            papers = self._papers(orders.evidence(conn, "usage_invoice_entries", provider))
            if (provider, invoice) not in papers:
                raise ClientError(404, "NOT_FOUND", "there is no such invoice")
            span = papers[provider, invoice]["span"]
            same_span = [k[1] for k, v in papers.items() if v["span"] == span]
            claim(conn, op, platform=True)
            booked = self._booked(conn, op, provider, span[1], same_span)
        lines = [x for i in same_span for x in papers[provider, i]["lines"]]
        cur = span[1]
        # taxes and payment fees are no part of what an order costs: only the price is compared with the orders
        amounts = [_micro(x["amount"]) if x["currency"] == cur else None for x in lines if x["charge"] in (None, "PRICE")]
        invoiced = None if None in amounts else sum(amounts)  # type: ignore[arg-type]
        found = [o["cost"] for o in Orders(self.db, self.settings).all(_time(span[2]), _time(span[3]))
                 if o["provider_id"] == provider and not o["synthetic"] and o["cost"]["class"] != "not_charged"]
        unknown = sum(c["micro"] is None or c["currency"] != cur for c in found)
        same = [c for c in found if c["currency"] == cur and c["micro"] is not None]
        exact = sum(c["micro"] for c in same if c["class"] in ("reconciled", "measured"))
        guess = sum(c["micro"] for c in same if c["class"] == "estimated")
        diff = None if invoiced is None or unknown else invoiced - exact - guess - booked
        kind = "NOT_COMPARABLE" if diff is None else "DIFFERENCE" if diff else "MATCH"
        state = hashlib.sha256(json.dumps([sorted(x["entry_sha256"] for x in lines), exact, guess, unknown, *([booked] if booked else [])]).encode()).hexdigest()
        with self._conn() as conn:
            claim(conn, op, platform=True)
            cid = conn.execute(text(
                "INSERT INTO billing_cases (tenant_id, provider_id, invoice_id, invoice_state_sha256, currency, kind, invoiced_micro, measured_micro,"
                " estimated_micro, unknown_orders, booked_micro, difference_micro, opened_by) VALUES (:o, :p, :i, :h, :c, :k, :inv, :m, :g, :u, :bk, :d, :by)"
                " ON CONFLICT DO NOTHING RETURNING case_id"),
                {"o": op, "p": provider, "i": invoice, "h": state, "c": cur, "k": kind, "inv": invoiced, "m": exact, "g": guess, "u": unknown, "bk": booked,
                 "d": diff, "by": p.actor_id}).scalar()
            if cid is not None:
                audit_row(conn, self.settings, op, p.actor_id, "commercial.supplier_invoice_compared", f"billing-case:{cid}",
                          {"provider_id": provider, "invoice_id": invoice, "kind": kind, "difference_micro": diff})
                if kind != "MATCH":
                    notify(conn, op, "billing.case_opened", "warning", "An invoice of a provider needs a decision",
                           f"{provider}, invoice {invoice}: " + ("it differs from what was measured" if kind == "DIFFERENCE" else "it cannot be compared yet"),
                           "billing_case", str(cid), dedup_key=f"billing-case:{cid}")

    def _take_over(self, clients: list[str]) -> None:
        """Differences that a metering run (W29) found for a client become cases too, so that a person reads and closes them."""
        op, rows = operator_tenant(), []
        for t in clients:
            with self.db.scoped(t) as conn:
                rows += [dict(r) for r in conn.execute(text("SELECT escalation_id, detail, created_at FROM usage_escalations WHERE tenant_id=:t"),
                                                       {"t": t}).mappings()]
        if not rows:
            return
        with self._conn() as conn:
            claim(conn, op, platform=True)
            for r in rows:
                d = r["detail"]
                a, m, cur = _micro(d.get("invoiced")), _micro(d.get("metered")), str(d.get("currency") or "")
                diff = a - m if a is not None and m is not None else None
                conn.execute(text(
                    "INSERT INTO billing_cases (tenant_id, provider_id, invoice_id, invoice_state_sha256, currency, kind, invoiced_micro,"
                    " measured_micro, unknown_orders, difference_micro, opened_by, opened_at) VALUES (:o, :p, :i, :h, :c, :k, :inv, :m, 0, :d,"
                    " 'system:w29', :at) ON CONFLICT DO NOTHING"),
                    {"o": op, "p": str(d.get("provider_id") or "unknown"), "i": f"w29:{r['escalation_id']}",
                     "h": hashlib.sha256(str(r["escalation_id"]).encode()).hexdigest(),
                     "c": cur if len(cur) == 3 and cur.isascii() and cur.isupper() else "XXX",
                     "k": "NOT_COMPARABLE" if diff is None else "DIFFERENCE" if diff else "MATCH", "inv": a, "m": m, "d": diff, "at": r["created_at"]})

    def invoices(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        op, ids = operator_tenant(), self.clients.tenant_ids()
        self._take_over(ids)
        with self._conn() as conn:
            claim(conn, op, platform=True)
            entries = orders.evidence(conn, "usage_invoice_entries")
            cases = [row(r) for r in conn.execute(text(
                "SELECT case_id, provider_id, invoice_id, currency, kind, invoiced_micro, measured_micro, estimated_micro, unknown_orders,"
                " booked_micro, difference_micro, owner_role, opened_by, opened_at FROM billing_cases WHERE tenant_id=:o ORDER BY opened_at DESC, case_id LIMIT 300"),
                {"o": op}).mappings()]
            made: dict[str, list[dict[str, Any]]] = {}
            for r in conn.execute(text("SELECT case_id, outcome, adjustment_micro, person_name, reason, decided_by, decided_at FROM"
                                       " billing_case_decisions WHERE tenant_id=:o ORDER BY decided_at"), {"o": op}).mappings():
                made.setdefault(str(r["case_id"]), []).append(row(r))
        docs: dict[tuple[str, str], dict[str, Any]] = {}
        for x in sorted(entries, key=lambda x: (x["created_at"], x["line_id"])):
            d = docs.setdefault((x["provider_id"], x["invoice_id"]), {
                **{k: x[k] for k in ("provider_id", "invoice_id", "currency", "period_start", "period_end")}, "example": bool(x["synthetic"]),
                "revision": 1, "lines": []})
            d["revision"] = max(d["revision"], x["revision"])
            d["lines"].append({"line_id": x["line_id"], "revision": x["revision"], "meter": x["meter"], "quantity": _plain(x["quantity"]),
                               "amount": _plain(x["amount"]), "charge": x["charge"]})
        for d in docs.values():
            for x in d["lines"]:
                x["replaced"] = any(y["line_id"] == x["line_id"] and y["revision"] > x["revision"] for y in d["lines"])
        papers = self._papers(entries)
        newest: dict[Any, str] = {}  # one open case for all invoices of one span: the newest comparison
        for c in cases:
            key = (c["provider_id"], c["invoice_id"])
            span = papers[key]["span"] if key in papers else key
            c["decisions"], c["latest"] = made.get(str(c["case_id"]), []), span not in newest
            newest.setdefault(span, str(c["case_id"]))
        for key, d in docs.items():
            d["case_id"] = newest.get(papers[key]["span"])
            d |= {f"{k}_micro": v for k, v in self._apart(papers[key]["lines"]).items()}
        for c in cases:
            c["open"] = c["latest"] and c["kind"] != "MATCH" and all(x["outcome"] == "ASKED_PROVIDER" for x in c["decisions"])
        return {"invoices": list(docs.values())[::-1], "cases": cases, "waiting": self._waiting(ids, entries), "new_lines": None, "ignored_lines": None}

    def _waiting(self, clients: list[str], entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Months with real orders at a provider for which no invoice was entered."""
        months: dict[tuple[str, str], int] = {}
        for t in clients:
            with self.db.scoped(t) as conn:
                for r in conn.execute(text(
                        "SELECT provider_id, to_char(created_at AT TIME ZONE 'Asia/Kolkata', 'YYYY-MM') AS month, count(*) AS n FROM provider_requests"
                        " WHERE tenant_id=:t AND NOT synthetic AND state <> 'FAILED_NOT_CHARGED' GROUP BY 1, 2"), {"t": t}):
                    months[(r.provider_id, r.month)] = months.get((r.provider_id, r.month), 0) + r.n
        have = {(x["provider_id"], _time(x["period_start"]).astimezone(IST).strftime("%Y-%m")) for x in entries}
        return [{"provider_id": a, "month": m, "orders": n} for (a, m), n in sorted(months.items()) if (a, m) not in have]

    def decide(self, p: Principal, case_id: str, b: dict[str, Any]) -> dict[str, Any]:
        """A person decides about a difference. Accepting the invoice writes the difference as a correction of its own."""
        require_platform_admin(p)
        name, why, op = words(b["person_name"], "name", 3, 120), words(b["reason"], "reason", 5), operator_tenant()
        with self._conn() as conn:
            claim(conn, op, platform=True)
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"bn-billing-case:{case_id}"})
            c = conn.execute(text("SELECT * FROM billing_cases WHERE tenant_id=:o AND case_id::text=:c"), {"o": op, "c": case_id}).mappings().first()
            if c is None:
                raise ClientError(404, "NOT_FOUND", "there is no such case")
            papers = self._papers(orders.evidence(conn, "usage_invoice_entries", c["provider_id"]))
            mine = papers.get((c["provider_id"], c["invoice_id"]))
            together = [k[1] for k, v in papers.items() if mine and v["span"] == mine["span"]] or [c["invoice_id"]]
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"bn-billing-span:{c['provider_id']}:{min(together)}"})
            newer = conn.execute(text("SELECT 1 FROM billing_cases WHERE tenant_id=:o AND provider_id=:p AND invoice_id = ANY(:i) AND opened_at > :at"),
                                 {"o": op, "p": c["provider_id"], "i": together, "at": c["opened_at"]}).first()
            closed = conn.execute(text("SELECT 1 FROM billing_case_decisions WHERE case_id=:c AND outcome <> 'ASKED_PROVIDER'"), {"c": c["case_id"]}).first()
            if c["kind"] == "MATCH" or newer or closed:
                raise ClientError(409, "CASE_CLOSED", "there is nothing left to decide here; a newer comparison may exist")
            if b["outcome"] == "INVOICE_ACCEPTED" and c["difference_micro"] is None:
                raise ClientError(409, "NOT_COMPARABLE", "the difference is not known yet: settle the unclear orders or enter the missing amount, then"
                                  " compare again")
            conn.execute(text("INSERT INTO billing_case_decisions (tenant_id, case_id, outcome, adjustment_micro, person_name, reason, decided_by)"
                              " VALUES (:o, :c, :x, :a, :n, :w, :by)"),
                         {"o": op, "c": c["case_id"], "x": b["outcome"], "a": c["difference_micro"] if b["outcome"] == "INVOICE_ACCEPTED" else None,
                          "n": name, "w": why, "by": p.actor_id})
            audit_row(conn, self.settings, op, p.actor_id, "commercial.billing_case_decided", f"billing-case:{case_id}",
                      {"outcome": b["outcome"], "person": name, "reason": why})
        return self.invoices(p)

    def adjustments(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        """Accepted differences of invoices that touch the period. They belong to a provider, not to a client or a piece."""
        op = operator_tenant()
        with self._conn() as conn:
            claim(conn, op, platform=True)
            return [row(r) for r in conn.execute(text(
                "SELECT c.provider_id, c.invoice_id, c.currency, d.adjustment_micro, d.person_name, d.decided_at FROM billing_case_decisions d JOIN"
                " billing_cases c USING (case_id) WHERE d.tenant_id=:o AND d.outcome='INVOICE_ACCEPTED' AND EXISTS (SELECT 1 FROM"
                " usage_invoice_entries e WHERE e.tenant_id=c.tenant_id AND e.provider_id=c.provider_id AND e.invoice_id=c.invoice_id AND"
                " e.period_start < :e AND e.period_end > :s) ORDER BY d.decided_at DESC"), {"o": op, "s": start, "e": end}).mappings()]


__all__ = ["Books", "split"]
