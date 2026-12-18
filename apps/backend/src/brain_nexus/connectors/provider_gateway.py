"""The single provider gateway (PROTOTYPE of PROPOSED ADR-0017).

Deterministic order, first failure wins, every outcome audited with a K01 envelope:
  1. scope derived from the authenticated principal (payload scope is only a claim)
  2. kill switches: global -> tenant -> provider -> worker
  3. provider approved + rate card present (mock always admissible, synthetic cap only)
  4. approved spend cap > 0 (real: independent billing_approver, PRIVATE_ACTUAL, unexpired)
  5. atomic reservation (row lock; consumed + reserved + this <= cap; idempotent per key)
Then pre-start revalidation, invoke, settle once.

Real adapters exist only as disabled stubs that raise. No network code exists here.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from typing import Protocol

from sqlalchemy import Connection, text

from brain_nexus.config.settings import Settings
from brain_nexus.core import audit
from brain_nexus.core.authz import AuthError, Principal, authorize_scope
from brain_nexus.core.contracts import Decision, EventStatus, ProviderResult, Scope
from brain_nexus.infra.db import Database


class RealProviderDisabled(RuntimeError):
    """Raised by every real adapter stub. Real adapters ship disabled."""


class ProviderPort(Protocol):
    provider_id: str
    synthetic: bool

    def invoke(self, prompt: str, max_units: int) -> tuple[str, int]: ...


class MockProvider:
    """Deterministic, no network. Every result is synthetic."""

    synthetic = True
    account_ref = "mock"

    def __init__(self, provider_id: str = "mock"):
        self.provider_id = provider_id
        self.calls = 0

    def invoke(self, prompt: str, max_units: int) -> tuple[str, int]:
        self.calls += 1
        digest = hashlib.sha256(prompt.encode()).hexdigest()[:12]
        out = f"[synthetic draft {digest}] {prompt[:80]}"
        return out, min(max_units, max(1, len(prompt) // 40))


class DisabledRealAdapter:
    """Stub for a real paid provider. Construction itself raises."""

    synthetic = False

    def __init__(self, provider_id: str):
        raise RealProviderDisabled(f"real adapter {provider_id!r} is disabled (zero-spend; no approved cap)")

    def invoke(self, prompt: str, max_units: int) -> tuple[str, int]:  # pragma: no cover
        raise RealProviderDisabled("unreachable")


@dataclass(frozen=True)
class ProviderSpec:
    provider_id: str
    kind: str  # "mock" | "real"
    decision: str
    rate_card_id: str | None
    rate_microcredits_per_unit: int | None


# Registry data. "openai" mirrors reference P02 state: CORE_AFTER_APPROVAL, cap 0, no rate card.
DEFAULT_REGISTRY: dict[str, ProviderSpec] = {
    "mock": ProviderSpec("mock", "mock", "MOCK_ALLOWED", "synthetic-rate-v0", 1),
    "openai": ProviderSpec("openai", "real", "CORE_AFTER_APPROVAL", None, None),
}
APPROVED_DECISIONS = {"APPROVED"}


@dataclass
class GatewayOutcome:
    decision: Decision
    reason: str
    reservation_id: uuid.UUID | None = None
    result: ProviderResult | None = None
    duplicate: bool = False


@dataclass
class ProviderGateway:
    db: Database
    settings: Settings
    registry: dict[str, ProviderSpec] = field(default_factory=lambda: dict(DEFAULT_REGISTRY))
    worker_id: str = "proto-worker"
    mock: MockProvider = field(default_factory=MockProvider)
    real_adapter_constructions: int = 0  # must stay 0

    # ---- helpers -------------------------------------------------------------------
    def _audit(self, conn: Connection, p: Principal, event_type: str, key: str, status: EventStatus, detail: dict):
        s = p.scope
        env = audit.audit_envelope(
            tenant_id=s.tenant_id,
            brand_id=s.brand_id,
            property_id=s.property_id,
            actor_id=p.actor_id,
            event_type=event_type,
            task_id=detail.get("task_id", "n/a"),
            correlation_id=detail.get("correlation_id", key),
            idempotency_key=key,
            payload_ref=f"provider_gateway:{key}",
            status=status,
        )
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    def _deny(self, p: Principal, key: str, decision: Decision, reason: str, detail: dict) -> GatewayOutcome:
        with self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            self._audit(conn, p, "provider.denied", key, EventStatus.rejected, {**detail, "reason": reason})
        return GatewayOutcome(decision, reason)

    def _killed(self, conn: Connection, tenant_id: str, provider_id: str) -> str | None:
        row = conn.execute(
            text(
                "SELECT level, key FROM kill_switches WHERE enabled = false AND ("
                " (level='global' AND key='*') OR (level='tenant' AND key=:t) OR"
                " (level='provider' AND key=:p) OR (level='worker' AND key=:w))"
                " ORDER BY array_position(ARRAY['global','tenant','provider','platform','worker'], level) LIMIT 1"
            ),
            {"t": tenant_id, "p": provider_id, "w": self.worker_id},
        ).first()
        return f"{row[0]}:{row[1]}" if row else None

    def _approved_cap(self, conn: Connection, tenant_id: str, provider_id: str) -> int:
        row = conn.execute(
            text(
                "SELECT max_microcredits FROM spend_limits WHERE tenant_id=:t AND provider_id=:p"
                " AND decision='APPROVED' AND max_microcredits > 0 AND expires_at > now()"
                " AND source='PRIVATE_ACTUAL' AND synthetic = false AND approved_by IS NOT NULL"
                " AND approved_by <> requested_by AND approver_role='billing_approver'"
                " ORDER BY max_microcredits DESC LIMIT 1"
            ),
            {"t": tenant_id, "p": provider_id},
        ).first()
        return int(row[0]) if row else 0

    # ---- step 1..5 -----------------------------------------------------------------
    def reserve(
        self, p: Principal, claim: Scope, provider_id: str, max_units: int, idempotency_key: str, detail: dict | None = None
    ) -> GatewayOutcome:
        detail = {"provider_id": provider_id, "max_units": max_units, **(detail or {})}
        # 1. scope (authority = principal)
        try:
            scope = authorize_scope(p, claim)
        except AuthError as e:
            return self._deny(p, idempotency_key, Decision.DENY, e.code.value, detail)
        with self.db.scoped(scope.tenant_id, scope.brand_id) as conn:
            # 2. kill switches
            if k := self._killed(conn, scope.tenant_id, provider_id):
                self._audit(conn, p, "provider.denied", idempotency_key, EventStatus.rejected,
                            {**detail, "reason": "KILL_SWITCH", "switch": k})
                return GatewayOutcome(Decision.DENY, "KILL_SWITCH")
            # 3. provider registry + rate card
            spec = self.registry.get(provider_id)
            mock = spec is not None and spec.kind == "mock"
            if spec is None or not (mock or spec.decision in APPROVED_DECISIONS) or not spec.rate_card_id \
                    or not spec.rate_microcredits_per_unit:
                self._audit(conn, p, "provider.denied", idempotency_key, EventStatus.rejected,
                            {**detail, "reason": "PROVIDER_NOT_APPROVED"})
                return GatewayOutcome(Decision.DENY, "PROVIDER_NOT_APPROVED")
            # 4. cap > 0 (synthetic cap for mock; approved real cap otherwise)
            cap = self.settings.synthetic_cap_microcredits if mock else self._approved_cap(conn, scope.tenant_id, provider_id)
            if cap <= 0:
                self._audit(conn, p, "provider.denied", idempotency_key, EventStatus.rejected,
                            {**detail, "reason": "NO_APPROVED_SPEND_CAP"})
                return GatewayOutcome(Decision.DENY, "NO_APPROVED_SPEND_CAP")
            # 5. atomic, idempotent reservation
            existing = conn.execute(
                text("SELECT reservation_id FROM spend_reservations WHERE tenant_id=:t AND idempotency_key=:k"),
                {"t": scope.tenant_id, "k": idempotency_key},
            ).first()
            if existing:
                return GatewayOutcome(Decision.ALLOW, "RESERVED", existing[0], duplicate=True)
            conn.execute(
                text(
                    "INSERT INTO spend_accounts (tenant_id, provider_id, synthetic, cap_microcredits)"
                    " VALUES (:t, :p, :s, :c) ON CONFLICT DO NOTHING"
                ),
                {"t": scope.tenant_id, "p": provider_id, "s": mock, "c": cap},
            )
            acct = conn.execute(
                text(
                    "SELECT cap_microcredits, reserved_microcredits, consumed_microcredits FROM spend_accounts"
                    " WHERE tenant_id=:t AND provider_id=:p AND synthetic=:s FOR UPDATE"
                ),
                {"t": scope.tenant_id, "p": provider_id, "s": mock},
            ).one()
            amount = max_units * spec.rate_microcredits_per_unit
            if acct[1] + acct[2] + amount > min(acct[0], cap):
                self._audit(conn, p, "provider.denied", idempotency_key, EventStatus.rejected,
                            {**detail, "reason": "CAP_EXCEEDED"})
                return GatewayOutcome(Decision.DENY, "CAP_EXCEEDED")
            rid = uuid.uuid4()
            conn.execute(
                text(
                    "INSERT INTO spend_reservations (reservation_id, tenant_id, brand_id, provider_id, idempotency_key,"
                    " amount_microcredits, synthetic, state) VALUES (:r, :t, :b, :p, :k, :a, :s, 'RESERVED')"
                ),
                {"r": rid, "t": scope.tenant_id, "b": scope.brand_id, "p": provider_id, "k": idempotency_key,
                 "a": amount, "s": mock},
            )
            conn.execute(
                text("INSERT INTO spend_ledger (tenant_id, reservation_id, kind, amount_microcredits, synthetic)"
                     " VALUES (:t, :r, 'reserve', :a, :s)"),
                {"t": scope.tenant_id, "r": rid, "a": amount, "s": mock},
            )
            conn.execute(
                text("UPDATE spend_accounts SET reserved_microcredits = reserved_microcredits + :a"
                     " WHERE tenant_id=:t AND provider_id=:p AND synthetic=:s"),
                {"a": amount, "t": scope.tenant_id, "p": provider_id, "s": mock},
            )
            self._audit(conn, p, "provider.reserved", idempotency_key, EventStatus.accepted,
                        {**detail, "reservation_id": str(rid), "amount_microcredits": amount, "synthetic": mock})
            return GatewayOutcome(Decision.ALLOW, "RESERVED", rid)

    def _adapter(self, spec: ProviderSpec) -> ProviderPort:
        if spec.kind == "mock":
            return self.mock
        self.real_adapter_constructions += 1
        return DisabledRealAdapter(spec.provider_id)  # raises

    def call_reserved(self, p: Principal, reservation_id: uuid.UUID, prompt: str, max_units: int) -> ProviderResult:
        """Pre-start revalidation + invoke under an existing reservation (no new reservation)."""
        s = p.scope
        with self.db.scoped(s.tenant_id, s.brand_id) as conn:
            row = conn.execute(
                text("SELECT provider_id, state FROM spend_reservations WHERE reservation_id=:r"),
                {"r": reservation_id},
            ).first()
            if row is None or row[1] != "RESERVED":
                raise PermissionError("reservation missing or not RESERVED")
            provider_id = row[0]
            if k := self._killed(conn, s.tenant_id, provider_id):
                raise PermissionError(f"KILL_SWITCH {k}")
            adapter = self._adapter(self.registry[provider_id])
            out, units = adapter.invoke(prompt, max_units)
            self._audit(conn, p, "provider.invoked", f"invoke:{reservation_id}:{adapter.calls}", EventStatus.accepted,
                        {"reservation_id": str(reservation_id), "units": units, "synthetic": adapter.synthetic})
        return ProviderResult(
            provider_id=provider_id,
            output=out,
            synthetic=adapter.synthetic,
            provider_account_ref=getattr(adapter, "account_ref", "mock"),
            units=units,
            reservation_id=reservation_id,
        )

    def settle(self, p: Principal, reservation_id: uuid.UUID, units_used: int) -> bool:
        """Settle exactly once. Returns False when already settled (no second debit)."""
        s = p.scope
        with self.db.scoped(s.tenant_id, s.brand_id) as conn:
            row = conn.execute(
                text("SELECT provider_id, amount_microcredits, synthetic, state FROM spend_reservations"
                     " WHERE reservation_id=:r FOR UPDATE"),
                {"r": reservation_id},
            ).one()
            if row[3] != "RESERVED":
                return False
            spec = self.registry[row[0]]
            cost = min(row[1], units_used * (spec.rate_microcredits_per_unit or 0))
            conn.execute(text("UPDATE spend_reservations SET state='SETTLED' WHERE reservation_id=:r"),
                         {"r": reservation_id})
            conn.execute(
                text("INSERT INTO spend_ledger (tenant_id, reservation_id, kind, amount_microcredits, synthetic)"
                     " VALUES (:t, :r, 'settle', :a, :s)"),
                {"t": s.tenant_id, "r": reservation_id, "a": cost, "s": row[2]},
            )
            conn.execute(
                text("UPDATE spend_accounts SET reserved_microcredits = reserved_microcredits - :amt,"
                     " consumed_microcredits = consumed_microcredits + :c"
                     " WHERE tenant_id=:t AND provider_id=:p AND synthetic=:s"),
                {"amt": row[1], "c": cost, "t": s.tenant_id, "p": row[0], "s": row[2]},
            )
            self._audit(conn, p, "provider.settled", f"settle:{reservation_id}", EventStatus.accepted,
                        {"reservation_id": str(reservation_id), "cost_microcredits": cost, "synthetic": row[2]})
            return True

    def invoke(
        self, p: Principal, claim: Scope, provider_id: str, prompt: str, max_units: int, idempotency_key: str
    ) -> GatewayOutcome:
        out = self.reserve(p, claim, provider_id, max_units, idempotency_key)
        if out.decision is not Decision.ALLOW:
            return out
        result = self.call_reserved(p, out.reservation_id, prompt, max_units)
        self.settle(p, out.reservation_id, result.units)
        out.result = result
        return out


@dataclass
class BudgetedHandle:
    """Handle given to a LangGraph graph: bound to ONE reservation; nodes cannot build adapters."""

    gateway: ProviderGateway
    principal: Principal
    reservation_id: uuid.UUID
    budget_units: int
    used_units: int = 0

    def generate(self, prompt: str) -> ProviderResult:
        remaining = self.budget_units - self.used_units
        if remaining <= 0:
            raise PermissionError("HOLD: reservation budget exhausted")
        res = self.gateway.call_reserved(self.principal, self.reservation_id, prompt, remaining)
        self.used_units += res.units
        return res
