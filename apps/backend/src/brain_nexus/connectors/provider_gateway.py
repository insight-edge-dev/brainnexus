"""The single provider gateway (PROTOTYPE of PROPOSED ADR-0017).

Deterministic order, first failure wins, every outcome audited with a K01 envelope:
  1. scope derived from the authenticated principal (payload scope is only a claim)
  2. kill switches: global -> tenant -> provider -> worker
  3. provider approved + rate card present (mock always admissible, synthetic cap only)
  4. approved spend cap > 0 (real: independent billing_approver, PRIVATE_ACTUAL, unexpired)
  5. atomic reservation (row lock; consumed + reserved + this <= cap; idempotent per key)
Then pre-start revalidation, invoke, settle once.

Real adapters exist only as disabled stubs that raise. No network code exists here.

Batch 5 (lane A) adds ``execute`` (typed ``ProviderRequest`` -> ``ProviderResponse``) on the same order, hardened:
routing, request/response validation, cost estimation from a ``RateSnapshot`` (unknown => DENY ``COST_UNKNOWN``),
per-request/per-run/daily/total budgets (real: staged limits on the approved row, fail closed), bounded retries
with full-jitter backoff and Retry-After, a per-provider circuit breaker and concurrency limit, cancellation,
idempotency over ``provider_requests``, UNCERTAIN charges (never retried; reconciled with evidence), secret
redaction and a health report. A real adapter factory is invoked only when every real-mode gate passes
(registry APPROVED, ``BN_PROVIDER_REAL_ENABLED=1`` outside tests, approved cap > 0 with staged limits and purpose
``staging_evaluation``, owner-verified rate, routed model id). Today no real cap exists, so no real call happens.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import random
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Protocol

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core import after_restore, audit
from brain_nexus.core import owner_toggles as ot  # Mission 41 lane H (QA501-Q03-03)
from brain_nexus.core.authz import AuthError, Principal, authorize_scope
from brain_nexus.core.contracts import Decision, EventStatus, ProviderResult, Scope
from brain_nexus.core.guardian import inventory as renewals
from brain_nexus.core.guardian import plans
from brain_nexus.core.guardian import served_models as sm
from brain_nexus.infra.db import Database

# Batch 5 lane A: hardened execute path (typed provider contract).
from brain_nexus.connectors import gateway_policy as gp
from brain_nexus.connectors import keyring
from brain_nexus.connectors import lost_orders as lo
from brain_nexus.connectors import speech_credits as sc
from brain_nexus.connectors import staging_usage as su
from brain_nexus.connectors import usage_cost_b8a as _b8a_cost  # Batch 8 lane A  # Batch 6 lane A: staging-evaluation usage accounting
from brain_nexus.connectors.circuit_breaker import CircuitBreaker, ConcurrencyLimiter
from brain_nexus.connectors.mock_adapter import MockAdapter, mock_model_for, synthetic_rates
from brain_nexus.connectors.provider_types import (
    CancelToken,
    ChargeStatus,
    ErrorKind,
    Operation,
    ProviderAdapter,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    RateSnapshot,
)
from brain_nexus.core.redaction import redact, secret_kinds
from brain_nexus.core.separation import SELF_APPROVAL, is_same_person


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
    # 2026-12-21 office HeyGen lane: mirrors reference P06 (SCOPE_AFTER_APPROVAL, owner L04), cap 0, no rate card.
    "heygen": ProviderSpec("heygen", "real", "SCOPE_AFTER_APPROVAL", None, None),
    # Mission 39 lane E: mirrors procurement row P07 ElevenLabs (SCOPE_AFTER_APPROVAL, owner L04), cap 0, no rate card.
    "elevenlabs": ProviderSpec("elevenlabs", "real", "SCOPE_AFTER_APPROVAL", None, None),
}
APPROVED_DECISIONS = {"APPROVED"}
STOPPED = {"ran_out": "the plan or key of this provider ran out and its renewal is not recorded",
           "plan_changed": "the plan of this provider changed: its orders wait until a person tested the right again"}


@dataclass
class GatewayOutcome:
    decision: Decision
    reason: str
    reservation_id: uuid.UUID | None = None
    result: ProviderResult | None = None
    duplicate: bool = False
    # Batch 5 lane A (execute): typed response or structured error; provider_requests row id.
    response: ProviderResponse | None = None
    error: ProviderError | None = None
    request_id: uuid.UUID | None = None


@dataclass
class ProviderGateway:
    db: Database
    settings: Settings
    registry: dict[str, ProviderSpec] = field(default_factory=lambda: dict(DEFAULT_REGISTRY))
    worker_id: str = "proto-worker"
    mock: MockProvider = field(default_factory=MockProvider)
    real_adapter_constructions: int = 0  # must stay 0
    # ---- Batch 5 lane A -------------------------------------------------------------------------------------
    gateway_settings: gp.GatewaySettings = field(default_factory=gp.GatewaySettings)
    rates: dict[tuple[str, str], RateSnapshot] = field(default_factory=synthetic_rates)
    model_ends: dict[tuple[str, str], date] = field(default_factory=dict)  # the day a provider switches a model off
    route_resolver: Callable[[ProviderRequest], ProviderRequest] | None = None
    mock_adapter: MockAdapter = field(default_factory=MockAdapter)
    environ: Mapping[str, str] | None = None  # None = os.environ (injectable for gate tests)
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    rand: Callable[[], float] = random.random
    real_calls: dict[str, int] = field(default_factory=dict)
    # Batch 9 lane 1: when True (set by provider_setup.configure_gateway and the smoke script) a real request also
    # needs the named-human activation records (owner verification of THIS config hash, provider approval,
    # independent BILLING_APPROVE record as the only spend limit, a live GO). Never relaxed by configuration.
    activation_required: bool = False
    provider_config_sha256: str | None = None
    paid_files: Any = field(default=None, repr=False)  # the files real providers answered with (``PaidFileStore``)
    paid_run: str | None = None  # Mission 45: the paid run of a client this gateway orders for (``client_spend.for_run``)
    _factories: dict[str, Callable[[], ProviderAdapter]] = field(default_factory=dict, repr=False)
    _factory_ops: dict[str, frozenset[Operation]] = field(default_factory=dict, repr=False)
    _real_adapters: dict[str, ProviderAdapter] = field(default_factory=dict, repr=False)
    _real_keys: dict[str, Any] = field(default_factory=dict, repr=False)  # which key each of them was made with, never the key
    _breakers: dict[str, CircuitBreaker] = field(default_factory=dict, repr=False)
    _limiters: dict[str, ConcurrencyLimiter] = field(default_factory=dict, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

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
                " (level='brand' AND key=current_setting('app.brand_id', true)) OR"  # Mission 45: the transaction's brand
                " (level='provider' AND key=:p) OR (level='worker' AND key=:w))"
                " ORDER BY array_position(ARRAY['global','tenant','brand','provider','platform','worker'], level) LIMIT 1"
            ),
            {"t": tenant_id, "p": provider_id, "w": self.worker_id},
        ).first()
        if row is None and self._is_real(provider_id) and renewals.blocked(conn, tenant_id, None, provider=provider_id):
            return f"ran_out:{provider_id}"  # Mission 45 (T25): its plan or key ran out and no renewal is recorded
        if row is None and self._is_real(provider_id) and plans.waits(conn, provider_id):
            return f"plan_changed:{provider_id}"  # Mission 45 (V4C08): nobody tested yet whether the new plan allows our orders
        return f"{row[0]}:{row[1]}" if row else None

    def _approved_cap(self, conn: Connection, tenant_id: str, provider_id: str) -> int:
        if self.activation_required:  # Batch 9 lane 1; a development authorization never backs a step reservation
            from brain_nexus.connectors import activation_b91 as act

            lim = act.billing_limit(conn, tenant_id, provider_id)
            return int(lim["max_microcredits"]) if lim else 0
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
            # Mission 41 lane H: an owner OFF of this provider route (client or brand) refuses before any reservation
            if off := ot.off_ref(conn, scope.tenant_id, scope.brand_id, "provider", provider_id, lock=True):
                self._audit(conn, p, "provider.denied", idempotency_key, EventStatus.rejected,
                            {**detail, "reason": ot.OFF_CODE, "toggle": off["event_id"]})
                return GatewayOutcome(Decision.DENY, ot.OFF_CODE)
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
            def same_key() -> GatewayOutcome | None:
                row = conn.execute(
                    text("SELECT reservation_id FROM spend_reservations WHERE tenant_id=:t AND idempotency_key=:k"),
                    {"t": scope.tenant_id, "k": idempotency_key},
                ).first()
                return GatewayOutcome(Decision.ALLOW, "RESERVED", row[0], duplicate=True) if row else None

            if (prior := same_key()) is not None:
                return prior
            if not mock and (no := self._over_budget(conn, provider_id, max_units * spec.rate_microcredits_per_unit)):
                self._audit(conn, p, "provider.denied", idempotency_key, EventStatus.rejected, {**detail, "reason": no[0]})
                return GatewayOutcome(Decision.DENY, no[0])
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
            if (prior := same_key()) is not None:  # a second caller with this key was first at the account row
                return prior
            amount = max_units * spec.rate_microcredits_per_unit
            if acct[1] + acct[2] + amount > min(acct[0], cap):
                self._audit(conn, p, "provider.denied", idempotency_key, EventStatus.rejected,
                            {**detail, "reason": "CAP_EXCEEDED"})
                return GatewayOutcome(Decision.DENY, "CAP_EXCEEDED")
            rid = uuid.uuid4()
            made = conn.execute(
                text(
                    "INSERT INTO spend_reservations (reservation_id, tenant_id, brand_id, provider_id, idempotency_key,"
                    " amount_microcredits, synthetic, state) VALUES (:r, :t, :b, :p, :k, :a, :s, 'RESERVED')"
                    " ON CONFLICT (tenant_id, idempotency_key) DO NOTHING RETURNING reservation_id"
                ),
                {"r": rid, "t": scope.tenant_id, "b": scope.brand_id, "p": provider_id, "k": idempotency_key,
                 "a": amount, "s": mock},
            ).first()
            if made is None:  # the same key on another provider's account, whose lock this caller does not wait for
                return same_key() or GatewayOutcome(Decision.DENY, "IDEMPOTENCY_CONFLICT")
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
            if off := ot.off_ref(conn, s.tenant_id, s.brand_id, "provider", provider_id, lock=True):
                raise PermissionError(f"{ot.OFF_CODE} {off['event_id']}")  # Mission 41 lane H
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

    # =================================================================================================================
    # Batch 5 lane A: hardened typed execute path
    # =================================================================================================================
    def register_adapter_factory(self, provider_id: str, factory: Callable[[], ProviderAdapter], *,
                                 supported_operations: frozenset[Operation] | None = None) -> None:
        """Register a real adapter factory. It is invoked only when every real-mode gate passes (``_real_gate``)."""
        with self._lock:
            self._factories[provider_id] = factory
            self._factory_ops[provider_id] = frozenset(supported_operations or ())
            self._real_adapters.pop(provider_id, None)

    def _env(self) -> Mapping[str, str]:
        return os.environ if self.environ is None else self.environ

    def real_execution_enabled(self) -> bool:
        return gp.real_execution_enabled(self._env())

    def _decision(self, spec: ProviderSpec) -> str:
        """Registry decision; an override may only come from the ignored local settings file (never a default)."""
        return self.gateway_settings.registry_decision_overrides.get(spec.provider_id, spec.decision)

    def breaker(self, provider_id: str) -> CircuitBreaker:
        with self._lock:
            b = self._breakers.get(provider_id)
            if b is None:
                s = self.gateway_settings
                b = self._breakers[provider_id] = CircuitBreaker(s.circuit_failure_threshold, s.circuit_cooldown_s,
                                                                 clock=self.clock)
            return b

    def limiter(self, provider_id: str) -> ConcurrencyLimiter:
        with self._lock:
            lim = self._limiters.get(provider_id)
            if lim is None:
                lim = self._limiters[provider_id] = ConcurrencyLimiter(self.gateway_settings.concurrency_for(provider_id))
            return lim

    def _rate(self, request: ProviderRequest) -> RateSnapshot | None:
        return self.rates.get((request.provider_id, request.model_id or ""))

    @staticmethod
    def _reservation_key(request: ProviderRequest) -> str:
        run = hashlib.sha256(request.run_id.encode()).hexdigest()[:16] if request.run_id else "-"
        return f"pr:{run}:{request.idempotency_key}"

    def _audit_req(self, conn: Connection, p: Principal, request: ProviderRequest, event_type: str,
                   status: EventStatus, detail: dict) -> None:
        base = {"provider_id": request.provider_id, "operation": request.operation.value,
                "model_id": request.model_id, "correlation_id": request.correlation_id,
                "task_id": request.run_id or "n/a"}
        clean = {k: (gp.safe_text(v) if isinstance(v, str) and k in ("message", "evidence_ref") else v)
                 for k, v in detail.items()}
        self._audit(conn, p, event_type, request.idempotency_key, status, {**base, **clean})

    def _refuse(self, p: Principal, request: ProviderRequest, reason: str, kind: ErrorKind, message: str,
                conn: Connection | None = None, decision: Decision = Decision.DENY,
                **detail: Any) -> GatewayOutcome:
        msg = gp.safe_text(message)
        if conn is None:
            with self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as c:
                self._audit_req(c, p, request, "provider.denied", EventStatus.rejected,
                                {"reason": reason, "message": msg, **detail})
        else:
            self._audit_req(conn, p, request, "provider.denied", EventStatus.rejected,
                            {"reason": reason, "message": msg, **detail})
        return GatewayOutcome(decision, reason, error=ProviderError(kind, f"{reason}: {msg}"))

    # ---- budgets ---------------------------------------------------------------------------------------------
    _SPENT_SQL = (
        "SELECT COALESCE(SUM(CASE WHEN r.state IN ('RESERVED','UNCERTAIN') THEN r.amount_microcredits"
        " WHEN r.state = 'SETTLED' THEN COALESCE((SELECT l.amount_microcredits FROM spend_ledger l"
        "  WHERE l.reservation_id = r.reservation_id AND l.kind IN ('settle','reconcile')"
        "  ORDER BY l.entry_id DESC LIMIT 1), r.amount_microcredits) ELSE 0 END), 0)"
        " FROM spend_reservations r WHERE r.tenant_id = :t AND r.provider_id = :p AND r.synthetic = :s"
    )

    def _spent_run(self, conn: Connection, tenant_id: str, request: ProviderRequest, synthetic: bool) -> int:
        if request.run_id is None:
            return 0
        prefix = f"pr:{hashlib.sha256(request.run_id.encode()).hexdigest()[:16]}:"
        return int(conn.execute(text(self._SPENT_SQL + " AND r.idempotency_key LIKE :k"),
                                {"t": tenant_id, "p": request.provider_id, "s": synthetic,
                                 "k": prefix + "%"}).scalar_one())

    def _spent_today(self, conn: Connection, tenant_id: str, provider_id: str, synthetic: bool) -> int:
        return int(conn.execute(text(self._SPENT_SQL + " AND r.created_at >= date_trunc('day', now())"),
                                {"t": tenant_id, "p": provider_id, "s": synthetic}).scalar_one())

    def development(self, conn: Connection, tenant_id: str, provider_id: str) -> dict | None:
        """The owner's development authorization that decides here (PROPOSED ADR-0072), or ``None``: staging rules, or a
        client's paid run (PROPOSED ADR-0076), for which neither counts."""
        if not self.activation_required or self.paid_run is not None:
            return None
        from brain_nexus.connectors import development_mode as dev

        return dev.current(conn, tenant_id, provider_id, environ=self._env(), settings=self.settings)

    def _approved_limit(self, conn: Connection, tenant_id: str, provider_id: str) -> dict | None:
        if self.activation_required:  # Batch 9 lane 1: the independent BILLING_APPROVE record, else a development test
            from brain_nexus.connectors import activation_b91 as act
            from brain_nexus.connectors import client_spend as cs
            from brain_nexus.connectors import development_mode as dev

            if self.paid_run is not None:  # Mission 45: a client's own content; the database holds what is left
                return cs.limit_of(conn, self, provider_id)
            if (lim := act.billing_limit(conn, tenant_id, provider_id)) is not None:
                return lim
            a = self.development(conn, tenant_id, provider_id)
            return None if a is None else dev.limit_of(a)
        row = conn.execute(
            text(
                "SELECT max_microcredits, per_request_max_microcredits, per_run_max_microcredits,"
                " daily_max_microcredits, purpose, requested_by, approved_by FROM spend_limits"
                " WHERE tenant_id=:t AND provider_id=:p"
                " AND decision='APPROVED' AND max_microcredits > 0 AND expires_at > now()"
                " AND source='PRIVATE_ACTUAL' AND synthetic = false AND approved_by IS NOT NULL"
                " AND approved_by <> requested_by AND approver_role='billing_approver'"
                " ORDER BY max_microcredits DESC LIMIT 1"
            ),
            {"t": tenant_id, "p": provider_id},
        ).mappings().first()
        return dict(row) if row else None

    def _refuse_development(self, conn: Connection, p: Principal, request: ProviderRequest, codes: list[str],
                            details: list[str], estimate: int) -> GatewayOutcome:
        """Refuse a development order; a reached limit, a changed price or a changed account also ends the test."""
        from brain_nexus.connectors import development_mode as dev

        if (code := dev.stop_for(codes)) is not None and "DEVELOPMENT_STOPPED" not in codes:
            seq = dev.stop(conn, code, provider_id=request.provider_id, detail="; ".join(details))
            self._audit_req(conn, p, request, "development_testing.stopped", EventStatus.accepted,
                            {"mode": dev.MODE, "code": code, "stop_seq": seq})
        kind = ErrorKind.BUDGET_EXCEEDED if codes[0] in dev.CAP_CODES or codes[0] == "DEVELOPMENT_REQUEST_LIMIT" \
            else ErrorKind.NOT_AUTHORIZED
        return self._refuse(p, request, codes[0], kind, "; ".join(details), conn, mode=dev.MODE, codes=codes,
                            estimate_microcredits=estimate)

    def _over_budget(self, conn: Connection, provider_id: str, amount: int) -> tuple[str, str] | None:
        """Mission 47: the budgets of the Super Admin count for tests and evaluation as well. Asked before the account row is locked; the
        database refuses the reservation in any case (0128)."""
        from brain_nexus.connectors import client_spend as cs
        from brain_nexus.core.spending_budgets import order_problems

        cs.asks(conn, self)
        no = order_problems(conn, provider_id, amount)
        return (no[0], cs.details(no)) if no else None

    def _refuse_client(self, conn: Connection, p: Principal, request: ProviderRequest, codes: list[str], estimate: int
                       ) -> GatewayOutcome:
        from brain_nexus.connectors import client_spend as cs

        kind = ErrorKind.BUDGET_EXCEEDED if codes[0] in cs.MONEY else ErrorKind.NOT_AUTHORIZED
        return self._refuse(p, request, codes[0], kind, cs.details(codes), conn, mode=cs.MODE, codes=codes,
                            paid_run=self.paid_run, estimate_microcredits=estimate)

    def _budget_problem(self, conn: Connection, tenant_id: str, request: ProviderRequest, estimate: int,
                        limits: gp.StagedLimits, synthetic: bool) -> str | None:
        if limits.per_request_max_microcredits is not None and estimate > limits.per_request_max_microcredits:
            return "BUDGET_REQUEST_EXCEEDED"
        if limits.per_run_max_microcredits is not None:
            if request.run_id is None:
                return "RUN_ID_REQUIRED" if not synthetic else None
            if self._spent_run(conn, tenant_id, request, synthetic) + estimate > limits.per_run_max_microcredits:
                return "BUDGET_RUN_EXCEEDED"
        if limits.daily_max_microcredits is not None and \
                self._spent_today(conn, tenant_id, request.provider_id, synthetic) + estimate > \
                limits.daily_max_microcredits:
            return "BUDGET_DAILY_EXCEEDED"
        return None

    # ---- real-mode gate ----------------------------------------------------------------------------------------
    def _real_gate(self, spec: ProviderSpec, request: ProviderRequest, rate: RateSnapshot | None,
                   limit: dict | None) -> str | None:
        """None only when EVERY real-mode condition holds; else the first failing reason (fail closed)."""
        if self._decision(spec) not in APPROVED_DECISIONS:
            return "PROVIDER_NOT_APPROVED"
        if not request.model_id:
            return "MODEL_NOT_ROUTED"
        if not gp.rate_admissible(rate, real=True):
            return "COST_UNKNOWN"
        if limit is None or int(limit["max_microcredits"]) <= 0:
            return "NO_APPROVED_SPEND_CAP"
        # a development authorization has its own purpose and is only ever offered by ``development``; so has a client's run
        want = {"development": "development_test", "client": "client_production"}.get(str(limit.get("mode")), "staging_evaluation")
        if limit.get("purpose") != want or any(
                limit.get(k) is None for k in ("per_request_max_microcredits", "per_run_max_microcredits",
                                               "daily_max_microcredits")):
            return "STAGED_LIMITS_MISSING"
        if not self.real_execution_enabled():
            return "REAL_EXECUTION_DISABLED"
        if spec.provider_id not in self._factories:
            return "ADAPTER_NOT_REGISTERED"
        return None

    def _real_adapter(self, provider_id: str) -> ProviderAdapter:
        with self._lock:
            a = self._real_adapters.get(provider_id)
            if a is None or self._real_keys.get(provider_id) != keyring.mark(provider_id):  # another key counts since (PROPOSED ADR-0085)
                self._real_keys[provider_id] = keyring.mark(provider_id)
                self.real_adapter_constructions += 1
                a = self._real_adapters[provider_id] = self._factories[provider_id]()
            return a

    # ---- provider_requests -------------------------------------------------------------------------------------
    def _existing_request(self, conn: Connection, tenant_id: str, key: str) -> dict | None:
        row = conn.execute(
            text("SELECT request_id, state, error_kind, charge_status, reservation_id, cost_microcredits,"
                 " provider_id, synthetic FROM provider_requests WHERE tenant_id=:t AND idempotency_key=:k"),
            {"t": tenant_id, "k": key}).mappings().first()
        return dict(row) if row else None

    @staticmethod
    def _pr_update(conn: Connection, request_id: uuid.UUID, *, cached_input_units: int | None = None, **cols: Any) -> None:
        sets = ", ".join(f"{k} = :{k}" for k in cols)
        conn.execute(text(f"UPDATE provider_requests SET {sets} WHERE request_id = :rid"), {"rid": request_id, **cols})
        if cols.get("state") not in (None, "SENT"):  # T29: every ended order is a usage line (contract K19)
            from brain_nexus.core.commercial.orders import record

            record(conn, request_id, cached_input_units)

    @staticmethod
    def _provider_said(err: ProviderError | None) -> dict[str, Any]:
        """Mission 45 (T20): what tells an empty account from a busy minute. Codes only, never the provider's text."""
        if err is None:
            return {}
        code = gp.safe_text(err.provider_code)[:80] if err.provider_code else None
        ok = isinstance(err.http_status, int) and 100 <= err.http_status <= 599
        return {"provider_code": code, "http_status": err.http_status if ok else None,
                "retry_after_s": max(0.0, float(err.retry_after_s)) if err.retry_after_s is not None else None}

    def _stored_response(self, conn: Connection, key: str) -> ProviderResponse | None:
        row = conn.execute(
            text("SELECT event->'detail'->'response' FROM audit_log WHERE"
                 " event->'envelope'->>'event_type' = 'provider.succeeded'"
                 " AND event->'envelope'->>'idempotency_key' = :k ORDER BY seq DESC LIMIT 1"), {"k": key}).first()
        if not row or not row[0] or row[0].get("truncated"):
            return None
        try:
            return ProviderResponse.model_validate(row[0]["body"])
        except Exception:  # noqa: BLE001 - a summary that no longer validates is simply not replayed
            return None

    @staticmethod
    def _response_summary(resp: ProviderResponse) -> dict:
        """Bounded, redacted copy kept in the audit record (replayed for duplicates). Never holds a secret."""
        body = resp.model_dump(mode="json")
        if body.get("output_text"):
            body["output_text"] = redact(body["output_text"])
        size = len(json.dumps(body, default=str))
        if size > 32_000 or (body.get("embeddings") and sum(len(v) for v in body["embeddings"]) > 4096):
            return {"truncated": True, "size": size}
        return {"truncated": False, "body": body}

    # ---- reservation primitives (own transaction of the caller) ------------------------------------------------
    def _reserve_amount(self, conn: Connection, scope: Scope, provider_id: str, key: str, amount: int,
                        synthetic: bool, cap: int) -> uuid.UUID | None:
        conn.execute(
            text("INSERT INTO spend_accounts (tenant_id, provider_id, synthetic, cap_microcredits)"
                 " VALUES (:t, :p, :s, :c) ON CONFLICT DO NOTHING"),
            {"t": scope.tenant_id, "p": provider_id, "s": synthetic, "c": cap})
        acct = conn.execute(
            text("SELECT cap_microcredits, reserved_microcredits, consumed_microcredits FROM spend_accounts"
                 " WHERE tenant_id=:t AND provider_id=:p AND synthetic=:s FOR UPDATE"),
            {"t": scope.tenant_id, "p": provider_id, "s": synthetic}).one()
        if acct[1] + acct[2] + amount > min(acct[0], cap):
            return None
        rid = uuid.uuid4()
        conn.execute(
            text("INSERT INTO spend_reservations (reservation_id, tenant_id, brand_id, provider_id, idempotency_key,"
                 " amount_microcredits, synthetic, state) VALUES (:r, :t, :b, :p, :k, :a, :s, 'RESERVED')"),
            {"r": rid, "t": scope.tenant_id, "b": scope.brand_id, "p": provider_id, "k": key, "a": amount,
             "s": synthetic})
        conn.execute(text("INSERT INTO spend_ledger (tenant_id, reservation_id, kind, amount_microcredits, synthetic)"
                          " VALUES (:t, :r, 'reserve', :a, :s)"),
                     {"t": scope.tenant_id, "r": rid, "a": amount, "s": synthetic})
        conn.execute(text("UPDATE spend_accounts SET reserved_microcredits = reserved_microcredits + :a"
                          " WHERE tenant_id=:t AND provider_id=:p AND synthetic=:s"),
                     {"a": amount, "t": scope.tenant_id, "p": provider_id, "s": synthetic})
        return rid

    @staticmethod
    def _lock_reservation(conn: Connection, rid: uuid.UUID) -> dict:
        return dict(conn.execute(
            text("SELECT tenant_id, provider_id, amount_microcredits, synthetic, state FROM spend_reservations"
                 " WHERE reservation_id=:r FOR UPDATE"), {"r": rid}).mappings().one())

    def _release(self, conn: Connection, rid: uuid.UUID) -> bool:
        return release_reservation(conn, rid)

    def _settle_cost(self, conn: Connection, rid: uuid.UUID, cost: int, kind: str = "settle",
                     expect_state: str = "RESERVED") -> str:
        """Settle ``cost`` against the reservation. Returns SETTLED, or OVER_CAP when it cannot fit the cap."""
        r = self._lock_reservation(conn, rid)
        if r["state"] != expect_state:
            return "NOT_" + expect_state
        acct = conn.execute(
            text("SELECT cap_microcredits, reserved_microcredits, consumed_microcredits FROM spend_accounts"
                 " WHERE tenant_id=:t AND provider_id=:p AND synthetic=:s FOR UPDATE"),
            {"t": r["tenant_id"], "p": r["provider_id"], "s": r["synthetic"]}).one()
        if acct[1] - r["amount_microcredits"] + acct[2] + cost > acct[0]:
            return "OVER_CAP"
        conn.execute(text("UPDATE spend_reservations SET state='SETTLED' WHERE reservation_id=:r"), {"r": rid})
        conn.execute(text("INSERT INTO spend_ledger (tenant_id, reservation_id, kind, amount_microcredits, synthetic)"
                          " VALUES (:t, :r, :kind, :a, :s)"),
                     {"t": r["tenant_id"], "r": rid, "kind": kind, "a": cost, "s": r["synthetic"]})
        conn.execute(text("UPDATE spend_accounts SET reserved_microcredits = reserved_microcredits - :amt,"
                          " consumed_microcredits = consumed_microcredits + :c"
                          " WHERE tenant_id=:t AND provider_id=:p AND synthetic=:s"),
                     {"amt": r["amount_microcredits"], "c": cost, "t": r["tenant_id"], "p": r["provider_id"],
                      "s": r["synthetic"]})
        return "SETTLED"

    def _release_uncertain(self, conn: Connection, rid: uuid.UUID) -> bool:
        """UNCERTAIN -> RELEASED: it is certain now that nothing was charged. False when the reservation is not UNCERTAIN."""
        r = self._lock_reservation(conn, rid)
        if r["state"] != "UNCERTAIN":
            return False
        conn.execute(text("UPDATE spend_reservations SET state='RELEASED' WHERE reservation_id=:r"), {"r": rid})
        conn.execute(text("INSERT INTO spend_ledger (tenant_id, reservation_id, kind, amount_microcredits, synthetic)"
                          " VALUES (:t, :r, 'reconcile', 0, :s)"), {"t": r["tenant_id"], "r": rid, "s": r["synthetic"]})
        conn.execute(text("UPDATE spend_accounts SET reserved_microcredits = reserved_microcredits - :a"
                          " WHERE tenant_id=:t AND provider_id=:p AND synthetic=:s"),
                     {"a": r["amount_microcredits"], "t": r["tenant_id"], "p": r["provider_id"], "s": r["synthetic"]})
        return True

    @staticmethod
    def _mark_uncertain(conn: Connection, rid: uuid.UUID) -> None:
        conn.execute(text("UPDATE spend_reservations SET state='UNCERTAIN' WHERE reservation_id=:r"
                          " AND state='RESERVED'"), {"r": rid})

    # ---- Batch 6 lane A: staging-evaluation accounting helpers --------------------------------------------------
    def _is_real(self, provider_id: str) -> bool:
        spec = self.registry.get(provider_id)
        return spec is not None and spec.kind != "mock"

    @staticmethod
    def _lock_account(conn: Connection, tenant_id: str, provider_id: str, synthetic: bool, cap: int) -> None:
        """Row-lock the spend account for the rest of the transaction (created on first use)."""
        conn.execute(text("INSERT INTO spend_accounts (tenant_id, provider_id, synthetic, cap_microcredits)"
                          " VALUES (:t, :p, :s, :c) ON CONFLICT DO NOTHING"),
                     {"t": tenant_id, "p": provider_id, "s": synthetic, "c": cap})
        conn.execute(text("SELECT 1 FROM spend_accounts WHERE tenant_id=:t AND provider_id=:p AND synthetic=:s"
                          " FOR UPDATE"), {"t": tenant_id, "p": provider_id, "s": synthetic})

    def _staging(self, conn: Connection, p: Principal, scope: Scope, request: ProviderRequest, kind: str,
                 req_id: uuid.UUID, rid: uuid.UUID, **vals: Any) -> None:
        if not self._is_real(request.provider_id):
            return
        su.record(conn, scope.tenant_id, su.UsageEvent(
            kind=kind, request_key=request.idempotency_key, provider_id=request.provider_id, actor_id=p.actor_id,
            synthetic=False, brand_id=scope.brand_id, model_id=request.model_id, run_id=request.run_id,
            request_id=req_id, reservation_id=rid, **vals))

    def approved_limit(self, tenant_id: str, provider_id: str) -> dict | None:
        with self.db.scoped(tenant_id) as conn:
            return self._approved_limit(conn, tenant_id, provider_id)

    def approved_cap(self, tenant_id: str, provider_id: str) -> int:
        with self.db.scoped(tenant_id) as conn:
            return self._approved_cap(conn, tenant_id, provider_id)

    def staging_readiness(self, tenant_id: str, provider_id: str, model_ids: list[str | None]) -> list[dict]:
        """Every missing staging-evaluation pre-condition (structured). Read-only; never builds an adapter."""
        from brain_nexus.connectors import activation_b91 as act

        with self.db.scoped(tenant_id) as conn:
            limit = act.billing_limit(conn, tenant_id, provider_id) if self.activation_required else \
                self._approved_limit(conn, tenant_id, provider_id)  # never a development authorization
            out = su.readiness(conn, tenant_id, provider_id, model_ids, limit, self._env())
            if self.activation_required:  # Batch 9 lane 1
                have = {m["code"] for m in out}
                out += [m for m in act.activation_problems(conn, tenant_id, provider_id,
                                                           config_sha256=self.provider_config_sha256,
                                                           model_ids=model_ids) if m["code"] not in have]
        spec = self.registry.get(provider_id)
        if spec is None or self._decision(spec) not in APPROVED_DECISIONS:
            out.insert(0, {"code": "PROVIDER_NOT_APPROVED", "detail": "registry decision is not APPROVED"})
        if not self.real_execution_enabled():
            out.insert(0, {"code": "REAL_EXECUTION_DISABLED", "detail": "BN_PROVIDER_REAL_ENABLED is not 1"})
        return out

    def kill_switch_status(self, tenant_id: str, provider_id: str) -> dict[str, str | None]:
        """Batch 8 lane A (read-only): ``{"kill_switch": "<level>:<key>" | None, "staging_shutdown": "env" |
        "tenant" | None}`` for the consolidated staging readiness."""
        with self.db.scoped(tenant_id) as conn:
            return {"kill_switch": self._killed(conn, tenant_id, provider_id),
                    "staging_shutdown": su.shutdown_active(conn, tenant_id, self._env())}

    # ---- execute -----------------------------------------------------------------------------------------------
    def execute(self, p: Principal, claim: Scope, request: ProviderRequest, *,
                cancel: CancelToken | None = None) -> GatewayOutcome:
        """One logical provider request with its own reservation (deterministic order; first failure wins)."""
        return self._execute_guarded(p, claim, request, cancel or CancelToken(), handle=None)

    def _execute_guarded(self, p: Principal, claim: Scope, request: ProviderRequest, cancel: CancelToken,
                         handle: "BudgetedHandle | None") -> GatewayOutcome:
        try:
            return self._execute(p, claim, request, cancel, handle)
        except IntegrityError:
            # A concurrent request with the same idempotency key won the UNIQUE race (its tx rolled ours back).
            return self._refuse(p, request, "DUPLICATE_IN_FLIGHT", ErrorKind.INVALID_REQUEST,
                                "a concurrent request with this idempotency key exists")

    def _execute(self, p: Principal, claim: Scope, request: ProviderRequest, cancel: CancelToken,
                 handle: "BudgetedHandle | None") -> GatewayOutcome:
        # 1. scope (authority = principal); the request's own tenant/brand must match it too
        try:
            scope = authorize_scope(p, claim)
        except AuthError as e:
            return self._refuse(p, request, e.code.value, ErrorKind.NOT_AUTHORIZED, e.message)
        if (request.tenant_id, request.brand_id) != (scope.tenant_id, scope.brand_id):
            return self._refuse(p, request, "SCOPE_MISMATCH", ErrorKind.NOT_AUTHORIZED,
                                "request tenant/brand does not match the authenticated scope")
        spec = self.registry.get(request.provider_id)
        mock = spec is not None and spec.kind == "mock"
        # routing (deterministic; a route that is not configured is refused by the resolver)
        if self.route_resolver is not None and request.model_id is None:
            try:
                request = self.route_resolver(request)
            except ProviderError as e:
                return self._refuse(p, request, "ROUTE_REFUSED", e.kind, e.message)
        if mock and request.model_id is None:
            request = request.model_copy(update={"model_id": mock_model_for(request.operation)})
        if (prob := gp.request_problem(request)) is not None:
            return self._refuse(p, request, prob[0], ErrorKind.INVALID_REQUEST, prob[1])
        if look := request.options.get("avatar_id"):  # the last gate: whatever way the order was made
            from brain_nexus.media import studio_minors as minors

            if minors.among(self.db, (look,)):
                return self._refuse(p, request, minors.CODE, ErrorKind.INVALID_REQUEST, minors.SAY)

        if not mock and keyring.gone(request.provider_id):
            return self._refuse(p, request, keyring.CLOSED, ErrorKind.PROVIDER_DISABLED, keyring.SAYS)
        limiter: ConcurrencyLimiter | None = None
        breaker: CircuitBreaker | None = None
        probe_taken = False
        try:
            with self.db.scoped(scope.tenant_id, scope.brand_id) as conn:
                # 2. kill switches
                if k := self._killed(conn, scope.tenant_id, request.provider_id):
                    return self._refuse(p, request, "KILL_SWITCH", ErrorKind.PROVIDER_DISABLED,
                                        STOPPED.get(k.partition(":")[0], "a kill switch is active"), conn, switch=k)
                # Batch 6 lane A: staging-evaluation emergency shutdown denies every real request immediately
                if not mock and (sd := su.shutdown_active(conn, scope.tenant_id, self._env())):
                    return self._refuse(p, request, "STAGING_SHUTDOWN", ErrorKind.PROVIDER_DISABLED,
                                        "staging evaluation emergency shutdown is in force", conn, shutdown=sd)
                # Mission 41 lane H (QA501-Q03-03): an owner OFF of this route refuses before any reservation
                if off := ot.off_ref(conn, scope.tenant_id, scope.brand_id, "provider", request.provider_id,
                                     lock=True):
                    return self._refuse(p, request, ot.OFF_CODE, ErrorKind.PROVIDER_DISABLED, ot.refusal(off), conn,
                                        toggle=off["event_id"])
                # idempotency: a repeat never makes a second call (replay, or a structured refusal)
                prior = self._existing_request(conn, scope.tenant_id, request.idempotency_key)
                if prior is not None:
                    return self._duplicate(conn, p, request, prior)
                # Mission 45 (T081): after a restore nothing with money leaves until a person compared the orders with the provider's
                if not mock and (why := after_restore.order_refusal(conn, scope.tenant_id, request.run_id)):
                    return self._refuse(p, request, why, ErrorKind.PROVIDER_DISABLED, after_restore.SAYS[why], conn)
                # 3. provider approved + routed model + known rate
                if spec is None or not (mock or self._decision(spec) in APPROVED_DECISIONS):
                    return self._refuse(p, request, "PROVIDER_NOT_APPROVED", ErrorKind.NOT_AUTHORIZED,
                                        "provider is not approved", conn)
                if not mock and not request.model_id:
                    return self._refuse(p, request, "MODEL_NOT_ROUTED", ErrorKind.NOT_AUTHORIZED,
                                        "no configured model route (PENDING_OWNER)", conn)
                if not mock and (gone := self.model_ends.get((request.provider_id, request.model_id or ""))) is not None \
                        and gone <= datetime.now(timezone.utc).date():  # Mission 48 (B-05): said here, not by an error of the provider
                    return self._refuse(p, request, "MODEL_ENDED", ErrorKind.NOT_AUTHORIZED,
                                        f"the provider has switched this model off on {gone:%Y-%m-%d}; another one has to be set up", conn)
                rate = self._rate(request)
                if not gp.rate_admissible(rate, real=not mock):
                    return self._refuse(p, request, "COST_UNKNOWN", ErrorKind.NOT_AUTHORIZED,
                                        "no admissible rate for this provider/model", conn)
                estimate = gp.estimate_cost(request, rate)
                if estimate is None:
                    return self._refuse(p, request, "COST_UNKNOWN", ErrorKind.NOT_AUTHORIZED,
                                        "cost cannot be estimated for this request", conn)
                estimate = max(1, estimate)
                # 4. approved cap (+ staged limits for real) and budgets
                test: dict | None = None  # the owner's development authorization, when it is the one that decides
                client = not mock and self.paid_run is not None  # a client's own content (Mission 45, PROPOSED ADR-0076)
                if mock:
                    cap, limits = self.settings.synthetic_cap_microcredits, self.gateway_settings.mock_limits
                    if cap <= 0:
                        return self._refuse(p, request, "NO_APPROVED_SPEND_CAP", ErrorKind.BUDGET_EXCEEDED,
                                            "synthetic cap is zero", conn)
                else:
                    limit = self._approved_limit(conn, scope.tenant_id, request.provider_id)
                    if (why := self._real_gate(spec, request, rate, limit)) is not None:
                        kind = ErrorKind.PROVIDER_DISABLED if why == "REAL_EXECUTION_DISABLED" \
                            else ErrorKind.NOT_AUTHORIZED
                        return self._refuse(p, request, why, kind, "real-mode gate closed", conn)
                    assert limit is not None
                    if limit.get("mode") == "development":
                        from brain_nexus.connectors import development_mode as dev

                        dev.lock(conn)  # one development order at a time; before the account row, never after it
                        test = self.development(conn, scope.tenant_id, request.provider_id)
                        if test is None or handle is not None:
                            return self._refuse(p, request, "DEVELOPMENT_NOT_AUTHORIZED", ErrorKind.NOT_AUTHORIZED,
                                                "development testing does not cover this order", conn)
                        if bad := dev.problems(conn, test, config_sha256=self.provider_config_sha256,
                                               model_ids=[request.model_id], actor_id=p.actor_id, human=bool(p.human),
                                               amount=estimate, run_id=request.run_id, facts=dev.facts_of(self)):
                            return self._refuse_development(conn, p, request, [x["code"] for x in bad],
                                                            [x["detail"] for x in bad], estimate)
                    elif client:
                        from brain_nexus.connectors import client_spend as cs

                        cs.development_lock(conn)  # one paid order at a time in the installation; before the account row
                        if handle is not None or limit.get("mode") != cs.MODE:
                            return self._refuse(p, request, "CLIENT_RUN_NOT_APPROVED", ErrorKind.NOT_AUTHORIZED,
                                                "a client's paid run does not cover this order", conn)
                        if no := cs.order_problems(conn, self, p, request.provider_id, estimate):
                            return self._refuse_client(conn, p, request, no, estimate)
                    # Batch 6 lane A: named-human authorization, independent billing approval, allow-lists
                    elif (why := su.authorization_problem(conn, scope.tenant_id, request.provider_id, request.model_id,
                                                          limit, self._env())) is not None:
                        kind = ErrorKind.PROVIDER_DISABLED if why == "STAGING_SHUTDOWN" else ErrorKind.NOT_AUTHORIZED
                        return self._refuse(p, request, why, kind, "staging-evaluation authorization closed", conn)
                    if self.activation_required and test is None and not client:  # Batch 9 lane 1: named-human activation records
                        from brain_nexus.connectors import activation_b91 as act

                        if (why := act.activation_problem(
                                conn, scope.tenant_id, request.provider_id, config_sha256=self.provider_config_sha256,
                                model_id=request.model_id, estimate_microcredits=estimate,
                                actor_id=p.actor_id)) is not None:
                            return self._refuse(p, request, why, ErrorKind.NOT_AUTHORIZED,
                                                "named-human activation record missing", conn)
                    if not client and handle is None and (no := self._over_budget(conn, request.provider_id, estimate)):
                        return self._refuse(p, request, no[0], ErrorKind.BUDGET_EXCEEDED, no[1], conn, estimate_microcredits=estimate)
                    # the account row outlives an authorization: it gets the fixed cap of the mode, the authorized
                    # amount is checked (and booked) by the development ledger
                    cap = dev.PROVIDER_CAP if test is not None else int(limit["max_microcredits"])
                    if client:  # a server whose two people approved more: the account follows them, never down (the smaller one counts anyway)
                        conn.execute(text("UPDATE spend_accounts SET cap_microcredits=:c WHERE tenant_id=:t AND provider_id=:p AND NOT synthetic"
                                          " AND cap_microcredits < :c"), {"c": cap, "t": scope.tenant_id, "p": request.provider_id})
                    limits = gp.StagedLimits(int(limit["per_request_max_microcredits"]),
                                             int(limit["per_run_max_microcredits"]),
                                             int(limit["daily_max_microcredits"]))
                if handle is not None:
                    remaining = handle.remaining_microcredits()
                    if estimate > remaining:
                        return self._refuse(p, request, "BUDGET_RUN_EXCEEDED", ErrorKind.BUDGET_EXCEEDED,
                                            "the step reservation cannot cover this request", conn)
                    if limits.per_request_max_microcredits is not None and \
                            estimate > limits.per_request_max_microcredits:
                        return self._refuse(p, request, "BUDGET_REQUEST_EXCEEDED", ErrorKind.BUDGET_EXCEEDED,
                                            "request exceeds the per-request limit", conn)
                else:
                    # Batch 6 lane A: serialize budget check + reservation per account (no concurrent over-reserve
                    # of the per-run/daily limits; the total cap is re-checked under the same lock at reservation).
                    self._lock_account(conn, scope.tenant_id, request.provider_id, mock, cap)
                if handle is None and \
                        (why := self._budget_problem(conn, scope.tenant_id, request, estimate, limits, mock)):
                    return self._refuse(p, request, why, ErrorKind.BUDGET_EXCEEDED, "budget limit reached", conn,
                                        estimate_microcredits=estimate)
                # circuit breaker + concurrency (refusals leak no reservation)
                breaker = self.breaker(request.provider_id)
                if not breaker.allow():
                    return self._refuse(p, request, "CIRCUIT_OPEN", ErrorKind.CIRCUIT_OPEN,
                                        "provider circuit is open", conn, circuit_state=breaker.state)
                probe_taken = True
                lim = self.limiter(request.provider_id)
                if not lim.try_acquire():
                    breaker.release_probe()
                    probe_taken = False
                    return self._refuse(p, request, "CONCURRENCY_LIMIT", ErrorKind.CONCURRENCY_LIMIT,
                                        "provider concurrency limit reached", conn)
                limiter = lim
                adapter: ProviderAdapter = self.mock_adapter if mock else self._real_adapter(request.provider_id)
                if (prob := gp.request_problem(request, adapter.supported_operations)) is not None:
                    return self._refuse(p, request, prob[0], ErrorKind.UNSUPPORTED, prob[1], conn)
                credits = None  # speech credits of the provider account, besides the money
                if not mock and request.provider_id == sc.PROVIDER and request.operation is Operation.SPEECH:
                    from brain_nexus.connectors.development_mode import facts_of

                    credits, have = sc.needed(conn, request), sc.balance(conn, facts_of(self), lock=True)
                    if have is None and not adapter.synthetic:
                        return self._refuse(p, request, sc.UNKNOWN, ErrorKind.NOT_AUTHORIZED,
                                            "nobody has read the credits of the ElevenLabs account yet", conn)
                    if have is not None and credits > have.left:
                        return self._refuse(p, request, sc.EXCEEDED, ErrorKind.BUDGET_EXCEEDED,
                                            f"needs up to {credits} credits, {have.left} are left in the account", conn,
                                            credits=credits, credits_left=have.left)
                # 5. atomic reservation (own) or the step's reservation (handle), then the request row
                if handle is None:
                    sp = conn.begin_nested() if test is not None or client else None
                    rid = self._reserve_amount(conn, scope, request.provider_id, self._reservation_key(request),
                                               estimate, mock, cap)
                    if client and sp is not None:  # the database checks once more and enters the order into the client's ledger
                        no = "OWNER_PROVIDER_LIMIT" if rid is None else cs.book(conn, self, rid)
                        if no is not None:
                            sp.rollback()
                            return self._refuse_client(conn, p, request, [no], estimate)
                        sp.commit()
                    elif test is not None and sp is not None:
                        from brain_nexus.connectors import development_mode as dev

                        # the database checks every development limit once more and enters the order into its ledger
                        no = "DEVELOPMENT_PROVIDER_LIMIT" if rid is None else dev.book(conn, test, rid, request.run_id)
                        if no is not None:
                            sp.rollback()
                            return self._refuse_development(conn, p, request, [no], [dev.TEXTS.get(no, no)], estimate)
                        sp.commit()
                    if rid is None:
                        return self._refuse(p, request, "CAP_EXCEEDED", ErrorKind.BUDGET_EXCEEDED,
                                            "total cap exceeded", conn, estimate_microcredits=estimate)
                else:
                    rid = handle.reservation_id
                    st = conn.execute(text("SELECT provider_id, state FROM spend_reservations"
                                           " WHERE reservation_id=:r"), {"r": rid}).first()
                    if st is None or st[1] != "RESERVED" or st[0] != request.provider_id:
                        return self._refuse(p, request, "RESERVATION_INVALID", ErrorKind.NOT_AUTHORIZED,
                                            "step reservation missing, not RESERVED or for another provider", conn)
                req_id = conn.execute(
                    text("INSERT INTO provider_requests (tenant_id, brand_id, provider_id, operation, model_id,"
                         " idempotency_key, correlation_id, reservation_id, state, synthetic, credits_reserved)"
                         " VALUES (:t, :b, :p, :o, :m, :k, :c, :r, 'PENDING', :s, :cr) RETURNING request_id"),
                    {"t": scope.tenant_id, "b": scope.brand_id, "p": request.provider_id,
                     "o": request.operation.value, "m": request.model_id, "k": request.idempotency_key,
                     "c": request.correlation_id, "r": rid, "s": mock, "cr": credits}).scalar_one()
                if not mock:  # Batch 6 lane A: append-only staging usage record (estimate reserved)
                    su.record(conn, scope.tenant_id, su.UsageEvent(
                        kind="RESERVED", request_key=request.idempotency_key, provider_id=request.provider_id,
                        actor_id=p.actor_id, synthetic=False, brand_id=scope.brand_id, model_id=request.model_id,
                        run_id=request.run_id, request_id=req_id, reservation_id=rid,
                        estimate_microcredits=estimate, reason="DEVELOPMENT_TEST" if test is not None else "CLIENT_CONTENT" if client else None))
                self._audit_req(conn, p, request, "provider.requested", EventStatus.accepted,
                                {"request_id": str(req_id), "reservation_id": str(rid),
                                 "estimate_microcredits": estimate, "own_reservation": handle is None,
                                 "requester_id": p.actor_id, "requester_human": bool(p.human), "synthetic": mock,
                                 **({} if credits is None else {"credits_reserved": credits}),
                                 **({"mode": "client", "paid_run": self.paid_run} if client else {}),
                                 **({} if test is None else {"mode": "development", "authorization_seq": test["seq"]})})
            out = self._attempts(p, scope, request, adapter, rate, cancel, req_id, rid, estimate, own=handle is None,
                                 breaker=breaker)
            probe_taken = False  # the attempt loop recorded a verdict (or released the probe)
            if handle is not None and out.response is not None:
                handle.charge(out.response.usage.cost_microcredits or estimate)
            return out
        finally:
            if limiter is not None:
                limiter.release()
            if probe_taken and breaker is not None:
                breaker.release_probe()

    def _duplicate(self, conn: Connection, p: Principal, request: ProviderRequest, prior: dict) -> GatewayOutcome:
        state = prior["state"]
        detail = {"request_id": str(prior["request_id"]), "prior_state": state}
        stored = self._stored_response(conn, request.idempotency_key) if state in ("SUCCEEDED", "RECONCILED") else None
        if state == "SUCCEEDED" or stored is not None:  # RECONCILED with an answer: it came after the order had been given up
            self._audit_req(conn, p, request, "provider.duplicate", EventStatus.accepted, detail)
            return GatewayOutcome(Decision.ALLOW, "DUPLICATE_SUCCEEDED", prior["reservation_id"], duplicate=True,
                                  response=stored, request_id=prior["request_id"])
        reason, decision = {
            "PENDING": ("DUPLICATE_IN_FLIGHT", Decision.DENY), "SENT": ("DUPLICATE_IN_FLIGHT", Decision.DENY),
            "UNCERTAIN": ("UNCERTAIN", Decision.HOLD), "RECONCILED": ("DUPLICATE_RECONCILED", Decision.DENY),
        }.get(state, ("DUPLICATE_FAILED", Decision.DENY))
        self._audit_req(conn, p, request, "provider.duplicate", EventStatus.rejected, {**detail, "reason": reason})
        kind = ErrorKind(prior["error_kind"]) if prior.get("error_kind") in {e.value for e in ErrorKind} \
            else ErrorKind.INVALID_REQUEST
        charge = ChargeStatus(prior["charge_status"]) if state == "UNCERTAIN" else ChargeStatus.NONE
        return GatewayOutcome(decision, reason, prior["reservation_id"], duplicate=True, request_id=prior["request_id"],
                              error=ProviderError(kind, f"{reason}: a request with this idempotency key exists",
                                                  charge=charge))

    def _attempts(self, p: Principal, scope: Scope, request: ProviderRequest, adapter: ProviderAdapter,
                  rate: RateSnapshot | None, cancel: CancelToken, req_id: uuid.UUID, rid: uuid.UUID, estimate: int,
                  *, own: bool, breaker: CircuitBreaker) -> GatewayOutcome:
        s = self.gateway_settings
        to = s.timeouts_for(request.provider_id)
        started = self.clock()
        attempts = 0
        sent = False
        last: ProviderError | None = None
        while True:
            # cancellation / kill switch / deadline before every attempt (and therefore between backoffs)
            stop: tuple[str, ErrorKind, str] | None = None
            if cancel.cancelled:
                stop = ("CANCELLED", ErrorKind.CANCELLED, "request cancelled")
                remaining = s.total_deadline_s - (self.clock() - started)
            elif not adapter.synthetic and keyring.gone(request.provider_id):
                stop = (keyring.CLOSED, ErrorKind.PROVIDER_DISABLED, keyring.SAYS)
                remaining = s.total_deadline_s - (self.clock() - started)
            else:
                # Mission 41 lane H: the gate checks and the SENT mark share one transaction under the shared owner
                # toggle lock, so an owner OFF either commits first (refused here) or sees this attempt in flight
                with self.db.scoped(scope.tenant_id, scope.brand_id) as conn:
                    if k := self._killed(conn, scope.tenant_id, request.provider_id):
                        stop = ("KILL_SWITCH", ErrorKind.PROVIDER_DISABLED, f"kill switch {k} active")
                    elif not adapter.synthetic and su.shutdown_active(conn, scope.tenant_id, self._env()):
                        stop = ("STAGING_SHUTDOWN", ErrorKind.PROVIDER_DISABLED, "staging emergency shutdown")
                    elif not adapter.synthetic and (held := after_restore.order_refusal(conn, scope.tenant_id, request.run_id)):
                        stop = (held, ErrorKind.PROVIDER_DISABLED, after_restore.SAYS[held])
                    elif off := ot.off_ref(conn, scope.tenant_id, scope.brand_id, "provider", request.provider_id,
                                           lock=True):
                        stop = (ot.OFF_CODE, ErrorKind.PROVIDER_DISABLED, ot.refusal(off))
                    elif not adapter.synthetic and (ended := self._ended(conn, rid, request.provider_id)) is not None:
                        stop = (ended, ErrorKind.PROVIDER_DISABLED, "what allowed this order is no longer valid")
                    elif self._given_back(conn, scope.tenant_id, request.run_id, rid):  # Mission 45: checked under its lock
                        why = "what was reserved for this order was given back before it started"
                        if conn.execute(text("SELECT state FROM provider_requests WHERE request_id=:r"), {"r": req_id}).scalar_one() \
                                == "FAILED_NOT_CHARGED":  # ``cancel_unsent`` wrote the end of the order already
                            if attempts == 0:
                                breaker.release_probe()
                            return GatewayOutcome(Decision.DENY, "RESERVATION_REVOKED", rid, request_id=req_id,
                                                  error=ProviderError(ErrorKind.NOT_AUTHORIZED, f"RESERVATION_REVOKED: {why}"))
                        stop = ("RESERVATION_REVOKED", ErrorKind.NOT_AUTHORIZED, why)
                    remaining = s.total_deadline_s - (self.clock() - started)
                    if stop is None and remaining > 0:
                        attempts += 1
                        self._pr_update(conn, req_id, state="SENT", attempts=attempts)
                        self._audit_req(conn, p, request, "provider.attempt_started", EventStatus.accepted,
                                        {"request_id": str(req_id), "attempt": attempts, "answer_by_s": round(remaining, 1)})
            if stop is None and remaining <= 0:
                stop = ("DEADLINE_EXCEEDED", last.kind if last else ErrorKind.CONNECT_TIMEOUT, "total deadline reached")
            if stop is not None:
                if attempts == 0:
                    breaker.release_probe()
                return self._finish_not_charged(p, scope, request, req_id, rid, own, stop[0], stop[1], stop[2],
                                                attempts, sent_before=sent)
            sent = True
            timeout = min(request.timeout_s or to.request_timeout_s, max(0.001, remaining))
            t0 = self.clock()
            try:
                resp = adapter.execute(request, timeout_s=timeout, cancel=cancel)
            except ProviderError as e:
                err = ProviderError(e.kind, gp.safe_text(e.message), charge=e.charge, retry_after_s=e.retry_after_s,
                                    http_status=e.http_status, provider_request_ref=e.provider_request_ref,
                                    provider_code=e.provider_code)
            except Exception as e:  # noqa: BLE001 - an unclassified failure after send is an uncertain charge
                err = ProviderError(ErrorKind.SERVER_ERROR, f"unclassified adapter failure ({type(e).__name__})",
                                    charge=ChargeStatus.UNKNOWN)
            else:
                if not adapter.synthetic:
                    with self._lock:
                        self.real_calls[request.provider_id] = self.real_calls.get(request.provider_id, 0) + 1
                problem = gp.response_problem(request, resp, synthetic=adapter.synthetic)
                if problem is not None:
                    breaker.record_success()  # the provider answered; the output is the problem
                    return self._finish_uncertain(
                        p, scope, request, req_id, rid, attempts,
                        ProviderError(ErrorKind.RESPONSE_INVALID, gp.safe_text(problem), charge=ChargeStatus.CONFIRMED,
                                      provider_request_ref=resp.provider_request_ref))
                breaker.record_success()
                return self._finish_success(p, scope, request, req_id, rid, own, attempts, resp, rate, estimate,
                                            int((self.clock() - t0) * 1000))
            if not adapter.synthetic:
                with self._lock:
                    self.real_calls[request.provider_id] = self.real_calls.get(request.provider_id, 0) + 1
            breaker.record_failure(err.kind)
            last = err
            uncertain = err.kind is ErrorKind.READ_TIMEOUT or err.charge is not ChargeStatus.NONE
            if uncertain:
                return self._finish_uncertain(p, scope, request, req_id, rid, attempts, err)
            with self.db.scoped(scope.tenant_id, scope.brand_id) as conn:
                if (lo.lock(conn, req_id) or {}).get("state") == "SENT":  # else it was given up meanwhile; the end below says so
                    self._pr_update(conn, req_id, error_kind=err.kind.value, **self._provider_said(err))
                self._audit_req(conn, p, request, "provider.attempt_failed", EventStatus.rejected,
                                {"request_id": str(req_id), "attempt": attempts, "error_kind": err.kind.value,
                                 "retryable": err.retryable, "message": err.message})
            if not err.retryable or attempts >= s.max_attempts:
                reason = "PROVIDER_FAILED" if not err.retryable else "RETRIES_EXHAUSTED"
                return self._finish_not_charged(p, scope, request, req_id, rid, own, reason, err.kind, err.message,
                                                attempts, sent_before=True, error=err)
            delay = gp.backoff_delay(attempts, s, self.rand(), err.retry_after_s)
            if self.clock() - started + delay >= s.total_deadline_s:
                return self._finish_not_charged(p, scope, request, req_id, rid, own, "DEADLINE_EXCEEDED", err.kind,
                                                "no time left for another attempt", attempts, sent_before=True,
                                                error=err)
            if not breaker.allow():
                return self._finish_not_charged(p, scope, request, req_id, rid, own, "CIRCUIT_OPEN",
                                                ErrorKind.CIRCUIT_OPEN, "provider circuit opened", attempts,
                                                sent_before=True, error=err)
            self.sleep(delay)

    def _given_back(self, conn: Connection, tenant_id: str, run_id: str | None, rid: uuid.UUID) -> bool:
        """The money of the order, or the client's credits of its piece, are not reserved any more. The row stays locked until
        the start is written, so a cancellation comes before it (and refuses the start) or after it (and is refused)."""
        from brain_nexus.core.commercial.run_credits import given_back

        return self._lock_reservation(conn, rid)["state"] != "RESERVED" or given_back(conn, tenant_id, run_id)

    def cancel_unsent(self, actor: Principal, tenant_id: str, request_id: uuid.UUID, reason: str) -> str:
        """End an order that never went out and give its reservation back, once. Mission 45. ``CANCELLED``, ``NOT_FOUND``,
        ``STARTED`` (it went out, or nobody knows: the money stays reserved until evidence settles it), ``SHARED`` (another
        order used the same reservation) or ``ENDED``. The caller has checked who may do this."""
        with self.db.scoped(tenant_id) as conn:
            o = conn.execute(text("SELECT brand_id, reservation_id FROM provider_requests WHERE tenant_id=:t AND request_id=:r"),
                             {"t": tenant_id, "r": request_id}).mappings().first()
        if o is None:
            return "NOT_FOUND"
        with self.db.scoped(tenant_id, o["brand_id"]) as conn:
            rid = o["reservation_id"]
            self._lock_reservation(conn, rid)  # the same lock as the start of an attempt
            row = conn.execute(text("SELECT state, attempts, idempotency_key, provider_id, correlation_id FROM provider_requests WHERE"
                                    " request_id=:r FOR UPDATE"), {"r": request_id}).mappings().one()
            if row["state"] in ("SENT", "UNCERTAIN"):
                return "STARTED"
            if row["state"] != "PENDING":
                return "ENDED"
            if conn.execute(text("SELECT 1 FROM provider_requests WHERE reservation_id=:v AND request_id<>:r AND state <> 'FAILED_NOT_CHARGED'"),
                            {"v": rid, "r": request_id}).first():
                return "SHARED"
            released = self._release(conn, rid)
            self._pr_update(conn, request_id, state="FAILED_NOT_CHARGED", error_kind=ErrorKind.CANCELLED.value, charge_status="NONE")
            if self._is_real(row["provider_id"]):
                su.record(conn, tenant_id, su.UsageEvent(
                    kind="RELEASED", request_key=row["idempotency_key"], provider_id=row["provider_id"], actor_id=actor.actor_id,
                    synthetic=False, brand_id=o["brand_id"], request_id=request_id, reservation_id=rid, charge_status="NONE",
                    reason="CANCELLED_BEFORE_START"))
            env = audit.audit_envelope(
                tenant_id=tenant_id, brand_id=o["brand_id"], property_id=None, actor_id=actor.actor_id, event_type="provider.cancelled",
                task_id=str(request_id), correlation_id=row["correlation_id"], idempotency_key=row["idempotency_key"],
                payload_ref=f"provider_request:{request_id}", status=EventStatus.accepted)
            audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env,
                         {"request_id": str(request_id), "sent": False, "released": released, "reason": gp.safe_text(reason)})
        return "CANCELLED"

    def _ended(self, conn: Connection, rid: uuid.UUID, provider_id: str) -> str | None:
        if not self.activation_required:
            return None
        if self.paid_run is not None:
            from brain_nexus.connectors import client_spend as cs

            return cs.ended(conn, self, provider_id)
        from brain_nexus.connectors import development_mode as dev

        return dev.ended(conn, rid) or next(iter(self._over_budget(conn, provider_id, 0) or ()), None)

    def _failed_in_development(self, conn: Connection, p: Principal, scope: Scope, request: ProviderRequest,
                               rid: uuid.UUID) -> None:
        """Three failures of a provider in a row end the development test."""
        from brain_nexus.connectors import development_mode as dev

        a = dev.authorization_of(conn, rid)
        if a is None or dev.failures_in_a_row(conn, scope.tenant_id, a) < dev.MAX_FAILURES or \
                "DEVELOPMENT_STOPPED" in dev.database_problems(conn, a):
            return
        seq = dev.stop(conn, "PROVIDER_FAILURES", provider_id=request.provider_id)
        self._audit_req(conn, p, request, "development_testing.stopped", EventStatus.accepted,
                        {"mode": dev.MODE, "code": "PROVIDER_FAILURES", "stop_seq": seq})

    def _finish_not_charged(self, p: Principal, scope: Scope, request: ProviderRequest, req_id: uuid.UUID,
                            rid: uuid.UUID, own: bool, reason: str, kind: ErrorKind, message: str, attempts: int, *,
                            sent_before: bool, error: ProviderError | None = None) -> GatewayOutcome:
        """Every attempt failed without a possible charge (or nothing was sent): release, record, refuse."""
        with self.db.scoped(scope.tenant_id, scope.brand_id) as conn:
            now = lo.lock(conn, req_id)
            if now is not None and now["state"] in ("UNCERTAIN", "RECONCILED"):  # given up while this program was only slow
                lo.late_refusal(self, conn, now, own, reason)
                return GatewayOutcome(Decision.DENY, reason, rid, request_id=req_id,
                                      error=error or ProviderError(kind, f"{reason}: {gp.safe_text(message)}"))
            self._pr_update(conn, req_id, state="FAILED_NOT_CHARGED", error_kind=kind.value, charge_status="NONE",
                            attempts=attempts, **self._provider_said(error))
            released = self._release(conn, rid) if own else False
            self._staging(conn, p, scope, request, "RELEASED", req_id, rid, charge_status="NONE", reason=reason)
            self._audit_req(conn, p, request, "provider.cancelled" if reason == "CANCELLED" else "provider.failed",
                            EventStatus.rejected,
                            {"request_id": str(req_id), "reason": reason, "error_kind": kind.value,
                             "attempts": attempts, "sent": sent_before, "released": released,
                             "message": gp.safe_text(message)})
            if own and attempts and self.activation_required and self._is_real(request.provider_id):
                self._failed_in_development(conn, p, scope, request, rid)
        err = error or ProviderError(kind, f"{reason}: {gp.safe_text(message)}")
        return GatewayOutcome(Decision.DENY, reason, rid, error=err, request_id=req_id)

    def _finish_uncertain(self, p: Principal, scope: Scope, request: ProviderRequest, req_id: uuid.UUID,
                          rid: uuid.UUID, attempts: int, err: ProviderError) -> GatewayOutcome:
        """The provider may have charged: stop, never retry, keep the amount reserved, require reconciliation."""
        charge = err.charge if err.charge is not ChargeStatus.NONE else ChargeStatus.UNKNOWN
        with self.db.scoped(scope.tenant_id, scope.brand_id) as conn:
            if (lo.lock(conn, req_id) or {}).get("state") == "RECONCILED":  # a person settled it while this program was only slow
                return GatewayOutcome(Decision.HOLD, "UNCERTAIN", rid, request_id=req_id, error=ProviderError(
                    err.kind, err.message, charge=charge, provider_request_ref=err.provider_request_ref))
            self._pr_update(conn, req_id, state="UNCERTAIN", error_kind=err.kind.value, charge_status=charge.value,
                            attempts=attempts, provider_request_ref=err.provider_request_ref, **self._provider_said(err))
            self._mark_uncertain(conn, rid)
            self._staging(conn, p, scope, request, "UNCERTAIN", req_id, rid, charge_status=charge.value,
                          reason=err.kind.value)
            self._audit_req(conn, p, request, "provider.uncertain", EventStatus.rejected,
                            {"request_id": str(req_id), "reservation_id": str(rid), "error_kind": err.kind.value,
                             "charge_status": charge.value, "attempts": attempts, "message": err.message})
        return GatewayOutcome(Decision.HOLD, "UNCERTAIN", rid, request_id=req_id,
                              error=ProviderError(err.kind, err.message, charge=charge,
                                                  provider_request_ref=err.provider_request_ref))

    def _finish_success(self, p: Principal, scope: Scope, request: ProviderRequest, req_id: uuid.UUID,
                        rid: uuid.UUID, own: bool, attempts: int, resp: ProviderResponse, rate: RateSnapshot | None,
                        estimate: int, latency_ms: int) -> GatewayOutcome:
        # Batch 8 lane A: unit-aware cost with cached-input / cache-write / reasoning detail (usage_cost_b8a)
        cost = _b8a_cost.actual_cost(resp.usage, rate)
        status = "KNOWN" if cost is not None else "ESTIMATED"
        if cost is None:
            cost = estimate  # usage missing: keep the reserved amount (never assume 0)
        usage = resp.usage.model_copy(update={"cost_microcredits": cost, "cost_status": status})
        resp = resp.model_copy(update={"usage": usage, "latency_ms": resp.latency_ms if resp.latency_ms is not None
                                       else latency_ms})
        with self.db.scoped(scope.tenant_id, scope.brand_id) as conn:
            now = lo.lock(conn, req_id)
            late = None
            if now is not None and now["state"] in ("UNCERTAIN", "RECONCILED"):  # given up while this program was only slow
                late = lo.late_success(self, conn, now, own, cost, status, attempts=attempts, provider_request_ref=resp.provider_request_ref,
                                       input_units=usage.input_units, output_units=usage.output_units, credits_used=sc.used(resp),
                                       cached_input_units=usage.cached_input_units)
                if late not in ("SETTLED", "DECIDED"):
                    return GatewayOutcome(Decision.HOLD, "UNCERTAIN", rid, request_id=req_id, error=ProviderError(
                        ErrorKind.BUDGET_EXCEEDED, "the late answer waits for a person", charge=ChargeStatus.CONFIRMED))
            elif own:
                settled = self._settle_cost(conn, rid, cost)
                if settled != "SETTLED":
                    # actual cost does not fit the cap: keep everything reserved for human reconciliation
                    self._pr_update(conn, req_id, state="UNCERTAIN", charge_status="CONFIRMED", attempts=attempts,
                                    error_kind=ErrorKind.BUDGET_EXCEEDED.value,
                                    provider_request_ref=resp.provider_request_ref, input_units=usage.input_units,
                                    output_units=usage.output_units, cost_microcredits=cost, credits_used=sc.used(resp),
                                    cached_input_units=usage.cached_input_units)
                    self._mark_uncertain(conn, rid)
                    self._staging(conn, p, scope, request, "UNCERTAIN", req_id, rid, charge_status="CONFIRMED",
                                  reason="ACTUAL_COST_OVER_CAP", input_units=usage.input_units,
                                  output_units=usage.output_units, cost_microcredits=cost, cost_status=status,
                                  variance_microcredits=cost - estimate)
                    self._audit_req(conn, p, request, "provider.uncertain", EventStatus.rejected,
                                    {"request_id": str(req_id), "reason": "ACTUAL_COST_OVER_CAP",
                                     "cost_microcredits": cost, "estimate_microcredits": estimate})
                    return GatewayOutcome(Decision.HOLD, "UNCERTAIN", rid, request_id=req_id,
                                          error=ProviderError(ErrorKind.BUDGET_EXCEEDED, "actual cost exceeds the cap",
                                                              charge=ChargeStatus.CONFIRMED))
            if late is None:
                self._pr_update(conn, req_id, state="SUCCEEDED", charge_status="CONFIRMED" if not resp.synthetic else "NONE",
                                attempts=attempts, provider_request_ref=resp.provider_request_ref,
                                input_units=usage.input_units, output_units=usage.output_units, cost_microcredits=cost,
                                credits_used=sc.used(resp), cached_input_units=usage.cached_input_units)
                # Batch 6 lane A: provider-reported tokens + cost vs. the reserved estimate (variance)
                self._staging(conn, p, scope, request, "SETTLED", req_id, rid, charge_status="CONFIRMED",
                              input_units=usage.input_units, output_units=usage.output_units, cost_microcredits=cost,
                              cost_status=status, variance_microcredits=cost - estimate)
            self._audit_req(conn, p, request, "provider.succeeded", EventStatus.accepted,
                            {"request_id": str(req_id), "reservation_id": str(rid), "attempts": attempts,
                             "cost_microcredits": cost, "cost_status": status, "estimate_microcredits": estimate,
                             "synthetic": resp.synthetic, "served_model": resp.served_model, **({"late": late} if late else {}),
                             "response": self._response_summary(resp)})
        self._note_model(scope, request, resp, req_id)
        return GatewayOutcome(Decision.ALLOW, "SUCCEEDED", rid, response=resp, request_id=req_id)

    def _note_model(self, scope: Scope, request: ProviderRequest, resp: ProviderResponse, req_id: uuid.UUID) -> None:
        """T27: did the provider use the ordered model? In a transaction of its own: the paid order is settled already."""
        if resp.synthetic or not request.model_id:
            return
        try:
            with self.db.scoped(scope.tenant_id) as conn:
                sm.note(conn, scope.tenant_id, request.provider_id, request.model_id, resp.served_model, str(req_id))
        except Exception:  # noqa: BLE001 - the answer is kept; the audit record names the model as well
            logging.getLogger("brain_nexus.gateway").exception("the model of an answer was not noted",
                                                               extra={"event": "served_model_not_noted", "request_id": str(req_id)})

    # ---- reconciliation ----------------------------------------------------------------------------------------
    def reconcile(self, p: Principal, request_idempotency_key: str, *, actual_cost_microcredits: int | None,
                  evidence_ref: str, actor: Principal | None = None) -> GatewayOutcome:
        """Resolve an UNCERTAIN request with evidence: settle the actual cost, or release (evidence of no charge).

        Deterministic authorization: the actor needs ``billing_approver``; a human requester can never reconcile
        its own request (R16-02); evidence is mandatory. ``p`` gives the tenant scope; ``actor`` defaults to ``p``.
        """
        actor = actor or p
        s = p.scope
        key = request_idempotency_key

        def deny(reason: str, msg: str, conn: Connection) -> GatewayOutcome:
            self._audit(conn, actor if actor.scope.tenant_id == s.tenant_id else p, "provider.reconcile_denied", key,
                        EventStatus.rejected, {"reason": reason, "message": gp.safe_text(msg)})
            return GatewayOutcome(Decision.DENY, reason, error=ProviderError(ErrorKind.NOT_AUTHORIZED, msg))

        with self.db.scoped(s.tenant_id, s.brand_id) as conn:
            if actor.scope.tenant_id != s.tenant_id:
                return deny("SCOPE_MISMATCH", "actor is outside the request tenant", conn)
            if "billing_approver" not in actor.roles:
                return deny("NOT_AUTHORIZED", "reconciliation requires the billing_approver role", conn)
            if not evidence_ref or not evidence_ref.strip() or secret_kinds(evidence_ref):
                return deny("EVIDENCE_REQUIRED", "a non-secret evidence reference is required", conn)
            if actual_cost_microcredits is not None and actual_cost_microcredits < 0:
                return deny("INVALID_COST", "actual cost cannot be negative", conn)
            found = conn.execute(text("SELECT request_id FROM provider_requests WHERE tenant_id=:t AND idempotency_key=:k"),
                                 {"t": s.tenant_id, "k": key}).scalar()
            row = lo.lock(conn, found) if found is not None else None  # the reservation first, as every other writer
            if row is None:
                return deny("NOT_FOUND", "no provider request with this key", conn)
            if row["state"] != "UNCERTAIN":
                return deny("NOT_UNCERTAIN", f"request is {row['state']}, not UNCERTAIN", conn)
            req = conn.execute(
                text("SELECT event->'detail' FROM audit_log WHERE event->'envelope'->>'event_type'='provider.requested'"
                     " AND event->'envelope'->>'idempotency_key' = :k ORDER BY seq LIMIT 1"), {"k": key}).first()
            requester = (req[0] or {}) if req else {}
            if requester.get("requester_human") and is_same_person(conn, s.tenant_id, actor, requester.get("requester_id")):
                return deny(SELF_APPROVAL, "the requester cannot reconcile its own request (R16-02)", conn)
            rid = row["reservation_id"]
            if actual_cost_microcredits is None:
                if not self._release_uncertain(conn, rid):
                    return deny("RESERVATION_STATE", "reservation is not UNCERTAIN", conn)
                charge, cost = "NONE", 0
            else:
                st = self._settle_cost(conn, rid, actual_cost_microcredits, kind="reconcile", expect_state="UNCERTAIN")
                if st != "SETTLED":
                    return deny("RECONCILE_EXCEEDS_CAP" if st == "OVER_CAP" else "RESERVATION_STATE",
                                "the actual cost cannot be settled within the cap; owner decision required"
                                if st == "OVER_CAP" else "reservation is not UNCERTAIN", conn)
                charge, cost = "CONFIRMED", actual_cost_microcredits
            self._pr_update(conn, row["request_id"], state="RECONCILED", charge_status=charge, cost_microcredits=cost,
                            **({"credits_used": 0} if actual_cost_microcredits is None else {}))  # evidence of no charge
            if self._is_real(row["provider_id"]):  # Batch 6 lane A: append-only reconciliation record
                est = conn.execute(text("SELECT estimate_microcredits FROM staging_usage_records WHERE tenant_id=:t"
                                        " AND request_key=:k AND kind='RESERVED'"), {"t": s.tenant_id, "k": key}
                                   ).scalar_one_or_none()
                su.record(conn, s.tenant_id, su.UsageEvent(
                    kind="RECONCILED", request_key=key, provider_id=row["provider_id"], actor_id=actor.actor_id,
                    synthetic=False, brand_id=s.brand_id, request_id=row["request_id"], reservation_id=rid,
                    cost_microcredits=cost, cost_status="KNOWN", charge_status=charge,
                    variance_microcredits=(cost - int(est)) if est is not None else None,
                    evidence_ref=gp.safe_text(evidence_ref), reason="RECONCILED"))
            self._audit(conn, actor, "provider.reconciled", key, EventStatus.accepted,
                        {"request_id": str(row["request_id"]), "reservation_id": str(rid),
                         "provider_id": row["provider_id"], "correlation_id": row["correlation_id"],
                         "actual_cost_microcredits": actual_cost_microcredits, "charge_status": charge,
                         "evidence_ref": gp.safe_text(evidence_ref), "reconciled_by": actor.actor_id})
        return GatewayOutcome(Decision.ALLOW, "RECONCILED", rid, request_id=row["request_id"])

    # ---- health ------------------------------------------------------------------------------------------------
    def health_report(self, tenant_id: str | None = None) -> list[dict]:
        """Static state only (never calls a provider). ``configured`` = a credential *reference* exists."""
        caps: dict[str, int] = {}
        if tenant_id:
            with self.db.scoped(tenant_id) as conn:
                for pid, spec in self.registry.items():
                    caps[pid] = self.settings.synthetic_cap_microcredits if spec.kind == "mock" \
                        else self._approved_cap(conn, tenant_id, pid)
        items = []
        for pid, spec in sorted(self.registry.items()):
            mock = spec.kind == "mock"
            decision = self._decision(spec)
            b = self.breaker(pid)
            ops = self.mock_adapter.supported_operations if mock else self._factory_ops.get(pid, frozenset())
            items.append({
                "provider_id": pid, "kind": "mock" if mock else "real", "decision": decision,
                "enabled": True if mock else (decision in APPROVED_DECISIONS and self.real_execution_enabled()
                                              and pid in self._factories and caps.get(pid, 0) > 0),
                "configured": True if mock else pid in self.gateway_settings.credential_refs,
                "circuit_state": b.state, "last_error_kind": b.last_error_kind,
                "supported_operations": sorted(o.value for o in ops),
                "approved_cap_microcredits": int(caps.get(pid, 0)),
                "real_calls_total": int(self.real_calls.get(pid, 0)), "synthetic": mock,
            })
        return items


def release_reservation(conn: Connection, rid: uuid.UUID) -> bool:
    """RESERVED -> RELEASED with its ledger row and the account's reserved total; False when not RESERVED (a
    release never happens twice). Mission 41 lane H: one definition, also used by an owner toggle OFF."""
    r = ProviderGateway._lock_reservation(conn, rid)
    if r["state"] != "RESERVED":
        return False
    conn.execute(text("UPDATE spend_reservations SET state='RELEASED' WHERE reservation_id=:r"), {"r": rid})
    conn.execute(text("INSERT INTO spend_ledger (tenant_id, reservation_id, kind, amount_microcredits, synthetic)"
                      " VALUES (:t, :r, 'release', :a, :s)"),
                 {"t": r["tenant_id"], "r": rid, "a": r["amount_microcredits"], "s": r["synthetic"]})
    conn.execute(text("UPDATE spend_accounts SET reserved_microcredits = reserved_microcredits - :a"
                      " WHERE tenant_id=:t AND provider_id=:p AND synthetic=:s"),
                 {"a": r["amount_microcredits"], "t": r["tenant_id"], "p": r["provider_id"], "s": r["synthetic"]})
    return True


@dataclass
class BudgetedHandle:
    """Handle given to a LangGraph graph: bound to ONE reservation; nodes cannot build adapters."""

    gateway: ProviderGateway
    principal: Principal
    reservation_id: uuid.UUID
    budget_units: int
    used_units: int = 0
    _provider: str | None = field(default=None, repr=False)  # of the reservation; it never changes

    def generate(self, prompt: str) -> ProviderResult:
        remaining = self.budget_units - self.used_units
        if remaining <= 0:
            raise PermissionError("HOLD: reservation budget exhausted")
        res = self.gateway.call_reserved(self.principal, self.reservation_id, prompt, remaining)
        self.used_units += res.units
        return res

    # ---- Batch 5 lane A: typed execute bound to this step's reservation -----------------------------------------
    def _unit_rate(self) -> int:
        if self._provider is None:
            with self.gateway.db.scoped(self.principal.scope.tenant_id, self.principal.scope.brand_id) as conn:
                self._provider = conn.execute(text("SELECT provider_id FROM spend_reservations WHERE reservation_id=:r"),
                                              {"r": self.reservation_id}).scalar_one_or_none()
        spec = self.gateway.registry.get(self._provider or "")
        return max(1, int(spec.rate_microcredits_per_unit or 1)) if spec else 1

    def remaining_microcredits(self) -> int:
        return max(0, self.budget_units - self.used_units) * self._unit_rate()

    def charge(self, cost_microcredits: int) -> None:
        """Count a typed request's cost against this handle (the engine settles ``used_units`` once)."""
        self.used_units += math.ceil(max(0, cost_microcredits) / self._unit_rate())

    def execute(self, request: ProviderRequest, *, cancel: CancelToken | None = None) -> ProviderResponse:
        """One typed provider request under this step's reservation. Raises ``ProviderError`` on any refusal."""
        self._unit_rate()  # read now: the gateway asks for it while it holds a connection
        out = self.gateway._execute_guarded(self.principal, self.principal.scope, request, cancel or CancelToken(),
                                            handle=self)
        if out.decision is Decision.ALLOW and out.response is not None:
            return out.response
        if out.error is not None:
            raise out.error
        raise ProviderError(ErrorKind.INVALID_REQUEST, f"{out.reason}: no replayable response")


# =====================================================================================================================
# Batch 7 lane A: execute-only handle for a staging-evaluation run (each request takes its OWN reservation)
# =====================================================================================================================
def estimate_request(gateway: ProviderGateway, request: ProviderRequest) -> int | None:
    """The gateway's own estimate for ``request`` (routing + rate + ``estimate_cost``); ``None`` = UNKNOWN.

    Read-only: no DB, no reservation, no adapter. A route refusal is UNKNOWN (the gateway refuses it anyway)."""
    req = request
    if gateway.route_resolver is not None and req.model_id is None:
        try:
            req = gateway.route_resolver(req)
        except ProviderError:
            return None
    spec = gateway.registry.get(req.provider_id)
    if spec is not None and spec.kind == "mock" and req.model_id is None:
        req = req.model_copy(update={"model_id": mock_model_for(req.operation)})
    rate = gateway.rates.get((req.provider_id, req.model_id or ""))
    if not gp.rate_admissible(rate, real=not (spec is not None and spec.kind == "mock")):
        return None
    est = gp.estimate_cost(req, rate)
    return None if est is None else max(1, est)


@dataclass
class RunExecuteHandle:
    """``execute(request)`` for typed model tasks where every request goes through ``ProviderGateway.execute`` with
    its own reservation: the full ADR-0017 order, the staging-evaluation gates (shutdown, named-human authorization,
    independent billing approval, allow-lists), staged per-request/per-run/daily limits keyed by ``run_id``, settle
    with provider-reported usage, UNCERTAIN -> reconciliation. Used for the real staging-evaluation path, where the
    legacy step reservation (``reserve``) does not apply.

    Additional fail-closed client-side ceiling: ``max_microcredits`` for the whole run (the gateway's estimate of the
    next request must fit what is left). After any refusal, failure or uncertain charge the handle halts: no further
    request is sent in this run (an uncertain charge is reconciled, never retried)."""

    gateway: ProviderGateway
    principal: Principal
    scope: Scope
    run_id: str
    max_microcredits: int | None = None
    spent_microcredits: int = 0
    halted: str | None = None
    outcomes: list[GatewayOutcome] = field(default_factory=list)

    def execute(self, request: ProviderRequest, *, cancel: CancelToken | None = None) -> ProviderResponse:
        if self.halted is not None:
            raise ProviderError(ErrorKind.CANCELLED, f"RUN_HALTED: {self.halted}")
        if request.run_id != self.run_id:
            request = request.model_copy(update={"run_id": self.run_id})
        if self.max_microcredits is not None:
            est = estimate_request(self.gateway, request)
            if est is None or self.spent_microcredits + est > self.max_microcredits:
                self.halted = "RUN_CEILING"
                raise ProviderError(ErrorKind.BUDGET_EXCEEDED,
                                    "RUN_CEILING: the estimate is unknown or exceeds what is left of the run ceiling")
        out = self.gateway.execute(self.principal, self.scope, request, cancel=cancel)
        self.outcomes.append(out)
        if out.decision is Decision.ALLOW and out.response is not None:
            self.spent_microcredits += int(out.response.usage.cost_microcredits or 0)
            return out.response
        self.halted = out.reason
        if out.error is not None:
            raise out.error
        raise ProviderError(ErrorKind.INVALID_REQUEST, f"{out.reason}: no replayable response")

