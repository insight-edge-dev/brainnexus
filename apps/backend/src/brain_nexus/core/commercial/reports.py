"""Two reports that never share a figure (T37): what running the business cost and delivered, and what was done to grow it.

An order is operation when it belongs to a piece of a client; without a piece the department of the agent that ordered decides: research,
strategy, search, audience, conversion and learning are growth, every other department is operation. An order that names neither a piece
nor an agent is in no report's sum: it is counted by itself in the report about operation, so that nobody misses it. A shared cost
is where a person put it. There is no total over both reports, and no total over amounts that are not known.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import claim, operator_tenant, require_platform_admin, row
from brain_nexus.core.commercial import second
from brain_nexus.core.commercial.books import Books
from brain_nexus.core.commercial.costs import Orders, add_up, window

GROWTH = frozenset({"Research & Data Intelligence", "Growth & Content Strategy", "Organic SEO & Authority", "Audience & Community", "CTA & Conversion",
                    "Performance & Experimentation"})


def purpose(o: dict[str, Any]) -> str | None:
    if o["content_id"]:
        return "OPERATION"
    if o["department"] is None:
        return None
    return "GROWTH" if o["department"] in GROWTH else "OPERATION"


class Reports:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings, self.orders = db, settings, Orders(db, settings)

    def _read(self, p: Principal, name: str, start: date | None, end: date | None) -> tuple[Any, Any, dict[str, str], list[dict[str, Any]]]:
        require_platform_admin(p)
        s, e = window(start, end)
        self.orders.store.ensure_operator()
        self.orders.store._audit_platform_read(p, "commercial.report_viewed", {"report": name})
        return s, e, {"start": s.date().isoformat(), "end": (e - timedelta(days=1)).date().isoformat()}, self.orders.all(s, e)

    def _shared(self, s: Any, e: Any, *purposes: str | None) -> list[dict[str, Any]]:
        """Shared costs that count and whose period touches the report, each whole: they are not cut to its days."""
        op = operator_tenant()
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            return [row(r) for r in conn.execute(text(
                "SELECT c.cost_id, c.name, c.category, c.purpose, c.currency, c.amount_micro, c.tax_micro, c.fee_micro, c.period_start, c.period_end, c.example"
                f" FROM shared_costs c WHERE c.tenant_id=:o AND {second.counts('SHARED_COST', 'c')} AND NOT EXISTS (SELECT 1 FROM shared_costs n WHERE"
                f" n.replaces = c.cost_id AND {second.counts('SHARED_COST', 'n')}) AND c.period_start < :e AND c.period_end >= :s ORDER BY c.period_start,"
                " c.name"), {"o": op, "s": s.date(), "e": e.date()}).mappings() if r["purpose"] in purposes]

    def operation(self, p: Principal, *, start: date | None, end: date | None) -> dict[str, Any]:
        s, e, span, items = self._read(p, "operation", start, end)
        mine, clients = [o for o in items if purpose(o) == "OPERATION"], []
        for t in self.orders.store.tenant_ids():
            with self.db.scoped(t) as conn:
                name = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id=:t"), {"t": t}).scalar_one()
                used = conn.execute(text("SELECT coalesce(sum(consumed_delta), 0) FROM credit_ledger_entries WHERE tenant_id=:t AND brand_id IS NULL AND"
                                         " created_at >= :s AND created_at < :e"), {"t": t, "s": s, "e": e}).scalar_one()
            own = [o for o in mine if o["tenant_id"] == t]
            pieces = {o["content_id"]: o["delivered"] for o in own if o["content_id"] and not o["synthetic"]}
            if own or used:
                clients.append({"tenant_id": t, "client_name": name, "costs": add_up(own), "pieces": len(pieces),
                                "pieces_delivered": sum(bool(d) for d in pieces.values()), "credits_used_microcredits": int(used)})
        return {**span, "costs": add_up(mine), "without_a_purpose": add_up([o for o in items if purpose(o) is None]), "clients": clients,
                "shared_costs": self._shared(s, e, "OPERATION", None), "beside_the_price": Books(self.db, self.settings).beside_the_price(s, e)}

    def growth(self, p: Principal, *, start: date | None, end: date | None) -> dict[str, Any]:
        s, e, span, items = self._read(p, "growth", start, end)
        work: dict[str, list[dict[str, Any]]] = {}
        for o in items:
            if purpose(o) == "GROWTH":
                work.setdefault(o["department"], []).append(o)
        clients, new, running, events = 0, 0, 0, {}  # type: ignore[var-annotated]
        for t in self.orders.store.tenant_ids():
            with self.db.scoped(t) as conn:
                c = conn.execute(text("SELECT status, created_at >= :s AND created_at < :e AS new FROM tenants WHERE tenant_id=:t"), {"t": t, "s": s, "e": e}).one()
                clients, new = clients + (c.status == "active"), new + bool(c.new)
                running += conn.execute(text("SELECT count(*) FROM (SELECT DISTINCT ON (tenant_id) state FROM client_subscriptions WHERE tenant_id=:t ORDER BY"
                                             " tenant_id, created_at DESC) x WHERE state IN ('trial', 'active', 'grace')"), {"t": t}).scalar_one()
                for r in conn.execute(text("SELECT event, count(*) AS n FROM client_subscription_events WHERE tenant_id=:t AND happened_at >= :s AND"
                                           " happened_at < :e GROUP BY event"), {"t": t, "s": s, "e": e}):
                    events[r.event] = events.get(r.event, 0) + r.n
        op = operator_tenant()
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            asked = {r.state: r.n for r in conn.execute(text("SELECT state, count(*) AS n FROM signup_requests WHERE tenant_id=:o AND created_at >= :s AND"
                                                             " created_at < :e GROUP BY state"), {"o": op, "s": s, "e": e})}
        return {**span, "costs": add_up([o for g in work.values() for o in g]),
                "departments": [{"department": k, "costs": add_up(work[k])} for k in sorted(work)], "shared_costs": self._shared(s, e, "GROWTH"),
                "active_clients": clients, "new_clients": new, "running_subscriptions": running, "subscription_events": events,
                "applications": {k: asked.get(k, 0) for k in ("waiting", "approved", "refused")}}


__all__ = ["GROWTH", "Reports", "purpose"]
