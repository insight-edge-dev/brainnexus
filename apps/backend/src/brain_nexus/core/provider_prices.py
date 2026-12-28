"""The prices of the providers, and what each provider costs (Mission 47, PROPOSED ADR-0079; beyond RC4; sandbox, pre-T00). Migration 0128.

**Where a price comes from.** From the price list of this installation, a file that a person compared with the page of the provider. No provider in use
offers a price service we could rely on, so this program looks no price up and invents none: a price nobody confirmed is never ordered with.

* **Versions**: each list is kept by its digest (``provider_price_lists``), so the page can say which price changed, from what to what.
* **Ceilings**: a Super Admin sets the most for each unit price of a provider and how far a price or a bill may move (``provider_price_ceilings``).
  The provider is held, and only this one, when a price is above its ceiling, when a price is new and has none, or when an order cost more than was
  reserved for it by more than the tolerance. Setting the ceilings again after a look at it is the way on.
* **A changed list inside the ceilings**: without an accepted change of the specification it waits for the second person, as before
  (``core.amendments``, part 3, answers ``None``). With it, work goes on without a new confirmation. The database decides at each order.

``ProviderMoney`` is the page: for each provider what is approved, estimated, spent, reserved, unclear and left, the balance of the account (always
apart from our own limit), the prices in use, its state and whether it may order.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, operator_tenant, require_platform_admin

FIELDS = {"input_microcredits_per_unit": "sent", "output_microcredits_per_unit": "made", "cached_input_microcredits_per_unit": "sent again (cached)",
          "cache_write_microcredits_per_unit": "kept for later (cache)", "audio_output_microcredits_per_unit": "made as sound"}
UNITS = {"token": "token", "1k_tokens": "1,000 tokens", "image": "picture", "character": "character", "second": "second"}
CONFIRMED = ("OWNER_VERIFIED", "SYNTHETIC")
SOURCE_NOTE = ("The prices come from the price list of this installation. A person compared it with the pages of the providers. No provider offers a "
               "price service, so the program cannot look a price up by itself.")
PAGES = {"cloudinary": "https://cloudinary.com/pricing"}
STATE = {"confirmed": "These are the prices that were confirmed.",
         "within": "A price changed. It is inside what was approved, so work goes on.",
         "waits": "A price changed. Orders wait until the new list is confirmed on the page Spending approvals.",
         "above": "A price is higher than the most that was approved for it. Nothing is ordered from this provider.",
         "unknown": "A price is new and has no approved maximum. Nothing is ordered from this provider.",
         "cost": "An order cost more than expected. Nothing is ordered from this provider until somebody has looked and set the maximums again.",
         "none": "No confirmed price is on record. Nothing with a price is ordered from this provider."}
HOLDS = ("above", "unknown", "cost")


def lines_of(data: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every price of a price list, one line for each model and unit."""
    from brain_nexus.connectors import model_routing as mr

    out = []
    for r in mr.rates_from(dict(data)).values():
        got = r.model_dump()
        out.append({"provider_id": r.provider_id, "model_id": r.model_id, "unit": r.unit, "version": r.version, "source": r.source,
                    "prices": {f"{name}, one {UNITS[r.unit]}": got[f] for f, name in FIELDS.items() if got[f] is not None}})
    for c in mr.image_ceilings_from(dict(data)).values():
        if c.max_microcredits_per_image is not None:
            out.append({"provider_id": c.provider_id, "model_id": c.model_id, "unit": "image", "version": "", "source": c.source,
                        "prices": {f"one picture {c.size}, {c.quality}, at most": c.max_microcredits_per_image}})
    return out


def _file(config_sha256: str) -> list[dict[str, Any]] | None:
    """The lines of the price list with this digest, if this program still reads it."""
    from brain_nexus.connectors.provider_setup import provider_config_path

    try:
        raw = provider_config_path(None).read_bytes()
        return lines_of(json.loads(raw)) if hashlib.sha256(raw).hexdigest() == config_sha256 else None
    except (OSError, ValueError):
        return None


def seen(conn: Connection, config_sha256: str | None) -> None:
    """Keep this price list, once for each digest. Asked before the database judges prices. A new list is written in a short transaction of its own:
    nobody who orders at the same time waits for the end of a longer one."""
    if config_sha256 is None:
        return
    conn.execute(text("SELECT set_config('app.price_operator', :o, true)"), {"o": operator_tenant()})
    ask = text("SELECT spending_price_list_seen(:c, CAST(:l AS jsonb))")
    if not conn.execute(ask, {"c": config_sha256, "l": None}).scalar_one() and (lines := _file(config_sha256)) is not None:
        with conn.engine.begin() as own:
            own.execute(text("SELECT set_config('app.price_operator', :o, true)"), {"o": operator_tenant()})
            own.execute(ask, {"c": config_sha256, "l": json.dumps(lines)})


def accepted(conn: Connection, provider_id: str | None, now: str | None, confirmed: str | None) -> bool:
    """May the prices of ``now`` be used where those of ``confirmed`` were approved? Only with an accepted change of the specification."""
    return bool(now and confirmed and conn.execute(text("SELECT spending_prices_accepted(:p, :n, :c)"), {
        "p": provider_id, "n": now, "c": confirmed}).scalar_one())


def _flat(lines: Iterable[Mapping[str, Any]], provider: str) -> dict[tuple[str, str], int]:
    return {(x["model_id"], n): int(v) for x in lines if x["provider_id"] == provider and x["source"] in CONFIRMED for n, v in x["prices"].items()}


class ProviderMoney:
    """``budgets``: the ``SpendingBudgets`` of the same page; it knows who may decide."""

    def __init__(self, budgets: Any):
        self.b, self.db, self.settings = budgets, budgets.db, budgets.settings

    # ---- reading -------------------------------------------------------------------------------------------------------------------
    @staticmethod
    def _ceilings(conn: Connection) -> dict[str, dict[str, Any]]:
        return {r["provider_id"]: dict(r) for r in conn.execute(text(
            "SELECT DISTINCT ON (provider_id) * FROM provider_price_ceilings WHERE tenant_id=:t ORDER BY provider_id, seq DESC"),
            {"t": operator_tenant()}).mappings()}

    def states(self, conn: Connection) -> dict[str, dict[str, Any]]:
        """For each provider: its prices, what changed since the list before, the ceilings and what follows from it. The caller has the claim."""
        from brain_nexus.core import generation_activation as ga
        from brain_nexus.core.spending_budgets import PROVIDERS

        now = ga.price_list()
        seen(conn, now)
        lists = [dict(r) for r in conn.execute(text("SELECT config_sha256, lines, recorded_at FROM provider_price_lists WHERE tenant_id=:t"
                                                    " ORDER BY seq DESC LIMIT 200"), {"t": operator_tenant()}).mappings()]
        by = {x["config_sha256"]: x for x in lists}
        here = by.get(now or "", {"lines": [], "recorded_at": None})
        approval = conn.execute(text("SELECT x.config_sha256 FROM generation_activations x WHERE x.kind='OWNER_APPROVE' AND x.environment=:e AND EXISTS"
                                     " (SELECT 1 FROM generation_activations c WHERE c.approval_seq=x.seq) ORDER BY x.seq DESC LIMIT 1"),
                                {"e": ga.server(self.settings)}).scalar()
        # on a development computer the owner confirms the file itself (OWNER_VERIFIED); on a server two people confirm its digest
        base = approval or (now if ga.server(self.settings) is None else None)
        before = next((x for x in lists if x["config_sha256"] not in (now, approval)), None) if base == now else by.get(base or "")
        most, out = self._ceilings(conn), {}
        for p in PROVIDERS:
            cur, old = _flat(here["lines"], p), _flat((before or {"lines": []})["lines"], p)
            c = most.get(p)
            c = c if c is not None and c["kind"] == "SET" else None
            no = conn.execute(text("SELECT spending_price_state(:p, :c)"), {"p": p, "c": now}).scalar()
            if no is not None:
                state = str(no).lower()
            elif not cur:
                state = "none"
            elif base == now or (base is not None and old == cur):
                state = "confirmed"
            else:
                state = "within" if accepted(conn, p, now, base) else "waits"
            caps = {(m, n): int(v) for m, f in (c["lines"] if c else {}).items() for n, v in f.items()}
            versions = {(x["model_id"], n): x["version"] for x in here["lines"] if x["provider_id"] == p for n in x["prices"]}
            out[p] = {"state": state, "words": STATE[state], "in_use_since": here["recorded_at"], "ceilings": c,
                      "lines": [{"model_id": m, "name": n, "microcredits": v, "most_microcredits": caps.get((m, n)), "version": versions.get((m, n), ""),
                                 "before_microcredits": old.get((m, n)) if before and old.get((m, n)) != v else None} for (m, n), v in sorted(cur.items())],
                      "not_confirmed": sum(x["provider_id"] == p and x["source"] not in CONFIRMED for x in here["lines"])}
        return out

    def view(self, p: Principal) -> dict[str, Any]:
        from brain_nexus.connectors import client_spend as cs
        from brain_nexus.connectors import keyring
        from brain_nexus.core import amendments, provider_keys
        from brain_nexus.core import generation_activation as ga
        from brain_nexus.core.guardian.open_orders import OpenOrders
        from brain_nexus.core.guardian.plans import Plans
        from brain_nexus.core.guardian.runway import Runway
        from brain_nexus.core.spending_budgets import PROVIDERS

        require_platform_admin(p)
        self.b._clients.ensure_operator()
        names = self.b._names()
        with self.db.scoped(operator_tenant()) as conn:
            self.b._claim(conn)
            walls, prices, stops = self.b._ceilings(conn), self.states(conn), self.b.stops(conn)
            usage = [dict(r) for r in conn.execute(text("SELECT * FROM spending_provider_usage('month', 12)")).mappings()]
            ever = dict(conn.execute(text("SELECT * FROM generation_activation_used()")).mappings().one())
            budgets = [x for x in self.b._state(conn) if x["scope"] == "provider"]
            alerts = [dict(r) for r in conn.execute(text("SELECT subject_id, severity, title, action FROM guardian_alerts WHERE tenant_id=:t AND"
                                                         " state='open' AND subject_type='provider' ORDER BY severity, first_seen_at"),
                                                    {"t": operator_tenant()}).mappings()]
            closed = cs.closed(None, self.settings, conn, ga.price_list())
            self.b._claim(conn)
            auto = amendments.accepted(conn, 3) is not None
            keys = provider_keys.read(conn)
        wallets = {x["provider_id"]: x for x in Runway(self.db, self.settings).read()}
        plans = {x["provider_id"]: x for x in Plans(self.db, self.settings).read()}
        unclear = OpenOrders(self.db, self.settings).read()["items"]
        items = []
        for x in PROVIDERS:
            months = sorted((u for u in usage if u["provider_id"] == x), key=lambda u: u["period_start"], reverse=True)
            w, bad = wallets.get(x), [a for a in alerts if a["subject_id"] == x]
            why = [cs.problem(c)["detail"] for c in ([closed] if closed and x != "cloudinary" else [])]
            if None in stops:
                why.append(cs.TEXTS["LIMIT_GLOBAL_STOPPED"][0])
            if x in stops:
                why.append(cs.TEXTS["LIMIT_PROVIDER_STOPPED"][0])
            if prices[x]["state"] in (*HOLDS, "waits") or (prices[x]["state"] == "none" and x != "cloudinary"):
                why.append(prices[x]["words"])
            if x in provider_keys.ENV_NAME and provider_keys.standing(x, keys).source == "closed":
                why.append(keyring.SAYS)
            if plans.get(x, {}).get("orders_wait"):
                why.append("The plan of the account changed; a person has to look at it first (page Providers).")
            health = "problem" if any(a["severity"] == "critical" for a in bad) else "look" if bad else "ok" if months else "not_used"
            c = prices[x]["ceilings"]
            mine = [self.b._shown(b, names) for b in budgets if b["provider_id"] == x]
            items.append({
                "provider_id": x, "name": cs.NAMES[x], "approved_microcredits": walls.get(x), "ever_microcredits": int(ever[x]) if x in ever else None,
                "budgets": mine, "renews_at": min((b["period_end"] for b in mine if b["period_end"]), default=None),
                "usage": [{"period_start": u["period_start"], "orders": u["orders"], "finished": u["finished"], "estimated_microcredits": u["estimated"],
                           "actual_microcredits": u["actual"], "reserved_microcredits": u["reserved"], "unclear_microcredits": u["unclear"],
                           "higher": u["higher"]} for u in months],
                "wallet": None if w is None else {"unit": w["unit"], "balance": w["balance"], "left": w["left"], "as_of": w["as_of"], "source": w["source"],
                                                  "days_left": w["days_left"], "state": w["state"], "reason": w["reason"]},
                "price_state": prices[x]["state"], "price_words": prices[x]["words"], "price_page": ga.PAGES.get(x) or PAGES[x],
                "prices_since": prices[x]["in_use_since"], "prices": prices[x]["lines"], "prices_not_confirmed": prices[x]["not_confirmed"],
                "ceilings_version": int(c["version"]) if c else 0, "tolerance_percent": int(c["tolerance_percent"]) if c else None,
                "ceilings_by": c["human_name"] if c else None, "ceilings_at": c["created_at"] if c else None,
                "health": health, "health_notes": [a["title"] for a in bad][:5], "stopped": x in stops, "may_order": not why, "why_not": why,
                "unclear": [{k: u[k] for k in ("request_id", "client_name", "brand_name", "operation", "sent_at", "reserved_micro_usd", "why")}
                            for u in unclear if u["provider_id"] == x and u["needs_person"]][:20]})
        everything = stops.get(None)
        return {"now": datetime.now(timezone.utc), "source_note": SOURCE_NOTE, "automatic": auto,
                "stopped": None if everything is None else {"by": everything["human_name"], "at": everything["created_at"], "reason": everything["reason"]},
                "providers": items}

    # ---- the most for each price ------------------------------------------------------------------------------------------------------
    def approve(self, p: Principal, provider_id: str, *, lines: list[Mapping[str, Any]], tolerance_percent: int, version: int, reason: str,
                full_name: str | None = None, confirmation: str | None = None, code: str | None = None) -> dict[str, Any]:
        """The most for every price of this provider in the list that is in use. Higher or new values need the person and the provider's name typed."""
        from brain_nexus.connectors.client_spend import NAMES

        require_platform_admin(p)
        why = self.b._reason(reason)
        with self.db.scoped(operator_tenant()) as conn:
            self.b._claim(conn)
            st, newest = self.states(conn)[provider_id], self._ceilings(conn).get(provider_id)
            sha = conn.execute(text("SELECT current_setting('app.price_list', true)")).scalar()
        want = {(x["model_id"], x["name"]): int(x["most_microcredits"]) for x in lines}
        have = {(x["model_id"], x["name"]) for x in st["lines"]}
        if not have or not sha:
            raise ClientError(409, "CLIENT_PRICES_NOT_CONFIRMED", "there is no confirmed price of this provider yet")
        if set(want) != have:
            raise ClientError(409, "SPENDING_BUDGET_CHANGED", "the price list changed since this page was opened; load it again")
        old = st["ceilings"]
        if (int(old["version"]) if old else 0) != version:
            raise ClientError(409, "SPENDING_BUDGET_CHANGED", "somebody changed this meanwhile; load the page again")
        caps = {(m, n): int(v) for m, f in (old["lines"] if old else {}).items() for n, v in f.items()}
        more = old is None or tolerance_percent > old["tolerance_percent"] or st["state"] == "cost" or any(v > caps.get(k, -1) for k, v in want.items())
        how = self._proof(p, more, full_name, code, confirmation, NAMES[provider_id])
        doc: dict[str, dict[str, int]] = {}
        for (m, n), v in want.items():
            doc.setdefault(m, {})[n] = v
        return self._add(p, provider_id, "SET", int(newest["version"]) if newest else 0, doc, tolerance_percent, why, full_name, how, confirmation, sha)

    def remove(self, p: Principal, provider_id: str, *, version: int, reason: str, full_name: str, confirmation: str, code: str | None = None) -> dict[str, Any]:
        """No own maximum any more: then every change of the list waits for the second person again."""
        require_platform_admin(p)
        why = self.b._reason(reason)
        with self.db.scoped(operator_tenant()) as conn:
            self.b._claim(conn)
            old = self._ceilings(conn).get(provider_id)
        if old is None or old["kind"] == "END" or old["version"] != version:
            raise ClientError(409, "SPENDING_BUDGET_CHANGED", "somebody changed this meanwhile; load the page again")
        how = self._proof(p, True, full_name, code, confirmation, "REMOVE")
        return self._add(p, provider_id, "END", version, old["lines"], old["tolerance_percent"], why, full_name, how, confirmation, old["config_sha256"])

    def _proof(self, p: Principal, more: bool, full_name: str | None, code: str | None, confirmation: str | None, word: str) -> str | None:
        if not more:
            return None
        how: str = self.b._decides(p, full_name, code)
        if (confirmation or "").strip().upper() != word.upper():
            raise ClientError(422, "CONFIRMATION_REQUIRED", f"type {word} to confirm it")
        return how

    def _add(self, p: Principal, provider_id: str, kind: str, version: int, lines: Mapping[str, Any], tolerance: int, reason: str, full_name: str | None, how: str | None,
             confirmation: str | None, sha: str) -> dict[str, Any]:
        self.b._write(p, "provider_price_ceilings", {"provider_id": provider_id, "kind": kind, "version": version + 1, "config_sha256": sha,
                      "lines": json.dumps(lines), "tolerance_percent": tolerance}, reason, full_name, how, confirmation,
                      "provider_prices." + ("ceilings_set" if kind == "SET" else "ceilings_removed"), provider_id)
        self.b.check()
        return self.view(p)


__all__ = ["HOLDS", "PAGES", "ProviderMoney", "SOURCE_NOTE", "STATE", "accepted", "lines_of", "seen"]
