"""Orders to providers without a known outcome: given up after a stated time, asked for at the provider, named to a person and settled
by one with evidence (Mission 45; PROPOSED, beyond RC4 where it names no rule; sandbox, pre-T00). The rules: ``connectors/lost_orders.py``.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import text

from brain_nexus.connectors import lost_orders as lo
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, ClientStore, is_platform_admin, operator_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.core.guardian import alerts as AL

LOG = logging.getLogger(__name__)
SOURCE, MICRO, NAMED = "open_order", 1_000_000, 25
NAME = {"openai": "OpenAI", "elevenlabs": "ElevenLabs", "heygen": "HeyGen"}
SAYS = {"NOT_FOUND": (404, "This order does not exist."), "NOT_UNCERTAIN": (409, "Somebody has settled this order already, or its answer came."),
        "SELF_APPROVAL": (403, "You asked for this order yourself. Another person has to settle it."),
        "EVIDENCE_REQUIRED": (422, "Say where the outcome can be seen. Never write a key or a password here."),
        "RECONCILE_EXCEEDS_CAP": (409, "This cost does not fit the approved limit of the provider. The limit has to be decided first."),
        "NOT_AUTHORIZED": (403, "Only a billing approver of this client may settle its orders."),
        "SCOPE_MISMATCH": (403, "Only a billing approver of this client may settle its orders.")}


def _approves(p: Principal, tenant_id: str) -> bool:
    """The rule of ``ProviderGateway.reconcile``, which checks it again: administrators are kept apart from approvers."""
    return p.human and not is_client(p) and p.scope.brand_id is None and p.scope.tenant_id == tenant_id and "billing_approver" in p.roles


class OpenOrders:
    def __init__(self, db: Any, settings: Any, gateway: Callable[[], Any] | None = None):
        from brain_nexus.connectors.provider_gateway import ProviderGateway

        self.db, self.store = db, ClientStore(db, settings)
        self.plain = ProviderGateway(db, settings)  # writes the records; it can order nothing
        self._configured, self._real = gateway, None

    def _asking(self) -> Any:
        """The gateway with the providers of this installation. Without their settings nobody is asked."""
        if self._real is None:
            from brain_nexus.connectors.provider_setup import configure_gateway

            self._real = self._configured() if self._configured else configure_gateway(type(self.plain)(self.db, self.plain.settings))
        elif self._configured is None:
            from brain_nexus.connectors.provider_setup import in_force

            self._real = in_force(self._real)
        return self._real

    def _tenants(self) -> list[str]:
        return list(dict.fromkeys([operator_tenant(), *self.store.tenant_ids()]))

    def view(self, p: Principal) -> dict[str, Any]:
        """The platform administrator sees every order; a billing approver those of the own organization."""
        if not is_platform_admin(p) and not _approves(p, p.scope.tenant_id):
            raise ClientError(403, "NOT_AUTHORIZED", "Your account may not see these orders.")
        out = self.read(None if is_platform_admin(p) else [p.scope.tenant_id])
        for x in out["items"]:
            x["you_may_settle"] = x["needs_person"] and _approves(p, x["tenant_id"])
        return out

    def read(self, tenants: list[str] | None = None) -> dict[str, Any]:
        """Every order that waits for a person, and those whose answer is still awaited longer than usual. Practice orders are left out."""
        items: list[dict[str, Any]] = []
        for t in tenants or self._tenants():
            with self.db.scoped(t) as conn:
                for r in conn.execute(text(
                        "SELECT o.request_id, o.brand_id, o.provider_id, o.operation, o.model_id, o.state, o.charge_status, o.error_kind,"
                        " o.provider_request_ref, coalesce(o.started_at, o.created_at) AS sent_at, o.updated_at, r.amount_microcredits,"
                        " (SELECT b.name FROM brands b WHERE b.brand_id=o.brand_id) AS brand_name, (SELECT x.name FROM tenants x WHERE"
                        " x.tenant_id=o.tenant_id) AS client_name FROM provider_requests o LEFT JOIN spend_reservations r ON"
                        " r.reservation_id=o.reservation_id WHERE o.tenant_id=:t AND NOT o.synthetic AND (o.state='UNCERTAIN' OR o.state='SENT'"
                        " AND o.updated_at < clock_timestamp() - make_interval(secs => :s)) ORDER BY sent_at LIMIT 200"),
                        {"t": t, "s": lo.limit_s()}).mappings():
                    waits = r["state"] == "UNCERTAIN"
                    items.append({
                        "request_id": str(r["request_id"]), "tenant_id": t, "client_name": r["client_name"], "brand_id": r["brand_id"],
                        "brand_name": r["brand_name"], "provider_id": r["provider_id"], "operation": r["operation"], "model_id": r["model_id"],
                        "sent_at": r["sent_at"].isoformat(), "since": r["updated_at"].isoformat(), "needs_person": waits,
                        "charged": {"CONFIRMED": "yes", "NONE": "no"}.get(r["charge_status"], "unknown"),
                        "provider_ref": r["provider_request_ref"], "reserved_micro_usd": r["amount_microcredits"],
                        "why": ("Our program stopped before the answer came." if r["error_kind"] == lo.LOST else "The answer was not clear.")
                        if waits else "The answer is late. It is given up when the program can no longer be waiting for it."})
        items.sort(key=lambda x: x["sent_at"])
        return {"items": items, "answer_limit_minutes": lo.limit_s() // 60}

    def settle(self, p: Principal, request_id: str, tenant_id: str, charged_usd: str | None, evidence: str) -> dict[str, Any]:
        """A person says what the provider's bill shows: ``None`` = nothing was charged. Settled once; never by who asked for the order."""
        if not is_platform_admin(p) and not _approves(p, tenant_id):
            raise ClientError(403, "NOT_AUTHORIZED", SAYS["NOT_AUTHORIZED"][1])
        cost = None
        if charged_usd is not None:
            try:
                d = Decimal(charged_usd)
            except InvalidOperation:
                raise ClientError(422, "VALIDATION_FAILED", "The cost is an amount in US dollars.") from None
            if not d.is_finite() or not 0 < d < 100_000 or (d * MICRO) % 1:
                raise ClientError(422, "VALIDATION_FAILED", "The cost is more than zero, with at most six decimals. Nothing charged is its own choice.")
            cost = int(d * MICRO)
        with self.db.scoped(tenant_id) as conn:
            o = conn.execute(text("SELECT brand_id, idempotency_key FROM provider_requests WHERE tenant_id=:t AND request_id=:r AND NOT synthetic"),
                             {"t": tenant_id, "r": uuid.UUID(request_id)}).mappings().first()
        if o is None:
            raise ClientError(404, "NOT_FOUND", SAYS["NOT_FOUND"][1])
        there = Principal(actor_id=lo.ACTOR, roles=frozenset(), human=False, scope=Scope(tenant_id=tenant_id, brand_id=o["brand_id"], property_id=None))
        out = self.plain.reconcile(there, o["idempotency_key"], actual_cost_microcredits=cost, evidence_ref=evidence, actor=p)
        if out.reason != "RECONCILED":
            status, words = SAYS.get(out.reason, (409, "This order cannot be settled now."))
            raise ClientError(status, out.reason, words)
        with self.db.scoped(operator_tenant()) as conn:
            AL.resolve(conn, operator_tenant(), f"open-order:{request_id}", "a person settled the order")
        return {"request_id": request_id, "settled": True, "charged_micro_usd": cost or 0}

    def check(self) -> dict[str, Any]:
        """One pass. What is over its time is given up first; then the providers are asked; then the rest is named."""
        lost = sum(lo.lose_all(self.plain, t) for t in self._tenants())
        asked: dict[str, int] = {}
        try:
            gw = self._asking()
            for t in self._tenants():
                for k, n in lo.ask_all(gw, t).items():
                    asked[k] = asked.get(k, 0) + n
        except Exception as e:  # noqa: BLE001 - without the providers' settings a person settles it; the alert below says so
            LOG.warning("no provider can be asked for its orders", extra={"event": "lost_order_lookup", "code": type(e).__name__})
        wait = [x for x in self.read()["items"] if x["needs_person"]]
        found = [AL.Finding(
            SOURCE, "order.outcome_unknown", f"open-order:{x['request_id']}", "warning",
            f"An order at {NAME.get(x['provider_id'], x['provider_id'])} has no known outcome",
            f"{x['client_name'] or x['tenant_id']}{', ' + x['brand_name'] if x['brand_name'] else ''}: {x['operation']}, sent {x['sent_at'][:16].replace('T', ' ')}"
            f" UTC. {x['why']} It is not sent again, and its amount stays reserved.",
            "Look at the bill or the list of the provider and ask a billing approver of the client to settle the order.", "/platform/guardian/providers", "provider_order",
            x["request_id"]) for x in wait[:NAMED]]
        if len(wait) > NAMED:
            found.append(AL.Finding(SOURCE, "order.outcome_unknown", "open-order:more", "warning", f"{len(wait) - NAMED} more orders have no known outcome",
                                    "The oldest are named one by one.", "Settle the orders on the page of the providers.",
                                    "/platform/guardian/providers", "provider_order", None))
        self.store.ensure_operator()
        with self.db.scoped(operator_tenant()) as conn:
            AL.settle(conn, operator_tenant(), SOURCE, found, how="the outcome of the order is known now")
        return {"given_up": lost, "asked": asked, "waiting": len(wait)}


__all__ = ["OpenOrders"]
