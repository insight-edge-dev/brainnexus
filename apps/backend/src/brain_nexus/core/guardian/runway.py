"""How long the balance of a provider lasts (Mission 45, T21; sandbox, pre-T00). Migration 0069.

The balance is what a person stated, with its date and a proof, or what the provider's own answer said (ElevenLabs credits).
The use is what our orders recorded since then and in the last seven days. Money and credits are never mixed.

An unknown balance is unknown: no statement, one older than ``STATED_DAYS``, or orders whose cost nobody knows never give a
green value. Nothing here buys or tops up anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.connectors import speech_credits
from brain_nexus.connectors.client_spend import NAMES
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, operator_tenant, row
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import measure as ME
from brain_nexus.core.redaction import redact

SOURCE = "runway"
STATED_DAYS, USE_DAYS = 7, 7
PROVIDERS = ("openai", "elevenlabs", "heygen")
SPIKE = 3.0
LEVELS = ((1.0, "24h", "critical"), (3.0, "3d", "critical"), (7.0, "7d", "warning"))


@dataclass
class Use:
    """What the orders of every client used of one provider. ``None`` never stands for zero here: zero was counted."""
    since: int = 0          # since the balance was stated, with what is held for open or unclear orders
    days: float = 0.0       # total of the last USE_DAYS days
    last_day: float = 0.0
    unknown_cost: int = 0   # finished orders without a recorded cost since the balance
    first_at: datetime | None = None
    orders: int = 0


def judge(amount: int | None, as_of: datetime | None, use: Use, now: datetime) -> dict[str, Any]:
    """Pure. state: ok | warning | critical | unknown."""
    if amount is None or as_of is None:
        return {"state": "unknown", "level": None, "left": None, "days_left": None, "per_day": None,
                "reason": "Nobody has stated the balance."}
    age = (now - as_of).total_seconds() / 86400
    left = max(0, amount - use.since)
    span = USE_DAYS if use.first_at is None else min(USE_DAYS, max(1.0, (now - use.first_at).total_seconds() / 86400))
    per_day = use.days / span
    out = {"left": left, "per_day": round(per_day, 2), "days_left": round(left / per_day, 1) if per_day > 0 else None}
    if left <= 0:
        return {**out, "days_left": 0.0, "state": "critical", "level": "used_up", "reason": "The balance is used up."}
    if age > STATED_DAYS:
        return {**out, "state": "unknown", "level": None, "days_left": None,
                "reason": f"The balance was stated {int(age)} days ago. State it again."}
    if use.unknown_cost:
        return {**out, "state": "unknown", "level": None, "days_left": None,
                "reason": f"The cost of {use.unknown_cost} order(s) since then is not known."}
    if per_day <= 0:
        return {**out, "state": "ok", "level": None, "reason": f"Nothing was used in the last {USE_DAYS} days."}
    for limit, level, sev in LEVELS:
        if left / per_day <= limit:
            return {**out, "state": sev, "level": level, "reason": "At the use of the last days it ends soon."}
    return {**out, "state": "ok", "level": None, "reason": "Enough at the use of the last days."}


def spike(use: Use, now: datetime) -> float | None:
    """How many times more the last day used than an average day of the days before it (``None``: no real jump)."""
    if use.first_at is None:
        return None
    span = min(USE_DAYS - 1.0, (now - use.first_at).total_seconds() / 86400 - 1.0)
    before = use.days - use.last_day
    if span < 2 or before <= 0:
        return None
    x = use.last_day / (before / span)
    return round(x, 1) if x >= SPIKE else None


class Runway:
    def __init__(self, db: Any, settings: Any):
        self.db, self.store = db, ClientStore(db, settings)

    def _tenants(self) -> list[str]:
        return list(dict.fromkeys([operator_tenant(), *self.store.tenant_ids()]))

    def state_balance(self, p: Principal, provider: str, *, unit: str, amount: int, as_of: datetime, person_name: str,
                      proof: str) -> dict[str, Any]:
        if not is_platform_admin(p):
            raise ClientError(403, "PLATFORM_ADMIN_REQUIRED", "only a platform administrator states a balance")
        if redact(proof) != proof or redact(person_name) != person_name:
            raise ClientError(422, "SECRET_REFUSED", "the text looks like it contains a key or a password")
        if as_of > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ClientError(422, "VALIDATION_FAILED", "the balance cannot be of a later time")
        if unit != self.unit(provider):
            raise ClientError(422, "VALIDATION_FAILED", f"the balance of {provider} is counted in "
                              + ("credits" if self.unit(provider) == "credits" else "US dollars"))
        self.store.ensure_operator()
        with self.db.scoped(operator_tenant()) as conn:
            r = conn.execute(text(
                "INSERT INTO guardian_balances (tenant_id, provider_id, unit, amount, as_of, person_name, proof, recorded_by)"
                " VALUES (:t, :p, :u, :a, :o, :n, :pr, :by) RETURNING *"),
                {"t": operator_tenant(), "p": provider, "u": unit, "a": amount, "o": as_of, "n": person_name.strip(),
                 "pr": proof.strip(), "by": p.actor_id}).mappings().one()
            self.store._audit(conn, operator_tenant(), p.actor_id, "guardian.balance_stated", provider,
                              {"amount": amount, "unit": unit, "as_of": as_of.isoformat()})
        self.check()
        return row(r)

    @staticmethod
    def unit(provider: str) -> str:
        return "credits" if provider == "elevenlabs" else "usd_micro"

    @staticmethod
    def _use(conn: Connection, tenant: str, provider: str, unit: str, since: datetime, now: datetime, into: Use) -> None:
        """Real orders of one client only (``synthetic`` ones cost nothing). An unclear order counts with its reserved amount."""
        amount = ("coalesce(r.credits_used, r.credits_reserved)" if unit == "credits" else
                  "CASE WHEN r.state IN ('SENT', 'UNCERTAIN') THEN coalesce(r.cost_microcredits, s.amount_microcredits)"
                  " ELSE r.cost_microcredits END")
        x = conn.execute(text(
            f"SELECT coalesce(sum({amount}) FILTER (WHERE r.updated_at > :s), 0),"
            f" coalesce(sum({amount}) FILTER (WHERE r.created_at > :w), 0),"
            f" coalesce(sum({amount}) FILTER (WHERE r.created_at > :d), 0),"
            f" count(*) FILTER (WHERE r.updated_at > :s AND {amount} IS NULL), min(r.created_at), count(*)"
            " FROM provider_requests r LEFT JOIN spend_reservations s ON s.reservation_id = r.reservation_id"
            " AND s.tenant_id = r.tenant_id WHERE r.tenant_id=:t AND r.provider_id=:p AND NOT r.synthetic"
            " AND r.state IN ('SENT', 'SUCCEEDED', 'UNCERTAIN', 'RECONCILED') AND r.created_at <= :n"),
            {"t": tenant, "p": provider, "s": since, "w": now - timedelta(days=USE_DAYS), "d": now - timedelta(days=1),
             "n": now}).one()
        into.since += int(x[0])
        into.days += float(x[1])
        into.last_day += float(x[2])
        into.unknown_cost += int(x[3])
        into.orders += int(x[5])
        if x[4] is not None:
            into.first_at = x[4] if into.first_at is None else min(into.first_at, x[4])

    def read(self, now: datetime | None = None) -> list[dict[str, Any]]:
        from brain_nexus.media import provider_accounts

        at, op = now or datetime.now(timezone.utc), operator_tenant()
        with self.db.scoped(op) as conn:
            stated = {r["provider_id"]: dict(r) for r in conn.execute(text(
                "SELECT DISTINCT ON (provider_id) * FROM guardian_balances WHERE tenant_id=:t ORDER BY provider_id, as_of DESC,"
                " seq DESC"), {"t": op}).mappings()}
            told = speech_credits.balance(conn, provider_accounts.load())  # a reading in the account file counts like one in the database
        out = []
        for provider in dict.fromkeys([*PROVIDERS, *stated]):
            unit = self.unit(provider)
            b, src = stated.get(provider), "person"
            amount, as_of = (int(b["amount"]), b["as_of"]) if b else (None, None)
            if provider == speech_credits.PROVIDER and told is not None and (as_of is None or told.read_at > as_of):
                amount, as_of, src = told.allowed - told.used, told.read_at, "provider"
            use = Use()
            for t in self._tenants():
                with self.db.scoped(t) as conn:
                    self._use(conn, t, provider, unit, as_of or at, at, use)
            j = judge(None if amount is None else max(0, amount), as_of, use, at)
            out.append({"provider_id": provider, "unit": unit, "balance": amount, "as_of": as_of.isoformat() if as_of else None,
                        "source": src if as_of else None, "person_name": b["person_name"] if b and src == "person" else None,
                        "proof": b["proof"] if b and src == "person" else None, "used_since": use.since if as_of else None,
                        "used_last_day": use.last_day, "orders_total": use.orders, "spike": spike(use, at), **j})
        return out

    def check(self, now: datetime | None = None) -> int:
        """Measure, store and warn. A provider nobody ever used and nobody stated anything about is shown, not warned about."""
        items, found = self.read(now), []
        for x in items:
            pid = x["provider_id"]
            name = NAMES.get(pid, pid)
            if x["state"] in ("warning", "critical"):
                title = (f"The balance of {name} is used up" if x["level"] == "used_up" else
                         f"The balance of {name} lasts about {x['days_left']:g} more day(s)")
                found.append(AL.Finding(SOURCE, "runway.low", f"runway:{pid}", x["state"], title,
                                        f"Stated on {x['as_of'][:10]}; the use of the last {USE_DAYS} days is counted.",
                                        "Top up with the provider yourself, then state the new balance. Nothing is bought automatically.",
                                        "/platform/guardian/providers", "provider", pid, None, x["level"]))
            elif x["state"] == "unknown" and (x["orders_total"] or x["as_of"]):
                found.append(AL.Finding(SOURCE, "runway.unknown", f"runway:{pid}", "warning",
                                        f"Nobody knows how long the balance of {name} lasts", x["reason"],
                                        "Look at the account of the provider and state the balance with its date.",
                                        "/platform/guardian/providers", "provider", pid, None, "unknown"))
            if x["spike"]:
                found.append(AL.Finding(SOURCE, "runway.spike", f"runway:{pid}:spike", "warning",
                                        f"{name} used {x['spike']:g} times more in the last day than usual",
                                        "Compared with an average day of the week before.", "See which work ordered it.",
                                        "/platform/guardian/providers", "provider", pid))
        op = operator_tenant()
        self.store.ensure_operator()
        with self.db.scoped(op) as conn:
            for x in items:
                ME.store(conn, op, "runway_days", x["provider_id"], x["days_left"], "days", x["state"],
                         "stated by the provider" if x["source"] == "provider" else "stated by a person" if x["source"] else "none",
                         reason=x["reason"], level=x["level"], left=x["left"], counted_in=x["unit"])
            AL.settle(conn, op, SOURCE, found, how="the balance is enough again")
        return len(found)

    def statements(self, provider: str) -> list[dict[str, Any]]:
        with self.db.scoped(operator_tenant()) as conn:
            return [row(r) for r in conn.execute(text(
                "SELECT provider_id, unit, amount, as_of, person_name, proof, recorded_by, recorded_at FROM guardian_balances"
                " WHERE tenant_id=:t AND provider_id=:p ORDER BY as_of DESC, seq DESC LIMIT 50"),
                {"t": operator_tenant(), "p": provider}).mappings()]


__all__ = ["Runway", "Use", "judge", "spike"]
