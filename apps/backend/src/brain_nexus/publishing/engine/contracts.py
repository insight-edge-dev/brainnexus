"""Platform-neutral publishing engine contracts (Mission 39 lane YT; sandbox, pre-T00; PROPOSED beyond RC4).

A platform plugs in by implementing ``PlatformAdapter`` and registering a factory in ``engine.registry``. The engine
(``engine.service``) owns everything platform-neutral: destination resolution, idempotency (request key + billable
key), schedule validation, takeover fences, approval verification, the call into the sole delivery gateway
(``publishing.gate``), retry vs reconciliation, receipts, hooks and audit history. Central Brain is never touched.

Capabilities are **declared** by the adapter (with sources), never assumed by the engine: an operation the adapter
does not declare is refused before any side effect.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict

# REFUSED (Mission 44): a check made right before sending said no while nothing could exist on the platform yet.
Outcome = Literal["SUCCEEDED", "FAILED_RETRYABLE", "FAILED_TERMINAL", "AMBIGUOUS", "REFUSED"]
# The gate delivers in sandbox mode only. An adapter whose transport is not synthetic refuses with this code before
# anything leaves the process (Mission 42); a real send needs the live gate (T19 -> T47 -> T50 named human GO -> T51). Mission 47: that gate is
# ``publishing.live_upload``; only its permission sets ``DeliveryContext.live``.
REAL_SEND_REFUSED = "REAL_SEND_REQUIRES_LIVE_GATE"


class SendRefused(RuntimeError):
    """Raised by ``DeliveryContext.check``: the send must not go on. ``decision`` is HOLD (may be tried again after the
    cause is gone) or DENY."""

    def __init__(self, decision: str, code: str):
        super().__init__(code)
        self.decision, self.code = decision, code


class Capabilities(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    platform: str
    adapter: str
    formats: tuple[str, ...]
    native_scheduling: bool  # the platform itself can hold a publish time (e.g. YouTube status.publishAt)
    receipt_lookup: bool  # the adapter can verify a receipt against the platform
    reconcile_by_lookup: bool  # an ambiguous outcome can be resolved by asking the platform
    resumable_upload: bool
    thumbnails: bool
    analytics: bool
    oauth: bool
    delivery_queue: Literal["core", "media", "publisher"]
    max_attempts: int
    transport: str
    synthetic: bool
    sources: tuple[str, ...] = ()


@dataclass(frozen=True)
class AccountCheck:
    ok: bool
    code: str = "OK"
    detail: str = ""


@dataclass
class DeliveryContext:
    tenant_id: str
    brand_id: str
    property_id: str | None
    account_id: str
    job_id: str
    attempt: int
    asset_sha256: str
    content: dict[str, Any]
    format: str
    actor_id: str
    synthetic: bool = True
    live: bool = False  # Mission 47: people released exactly this send; without it an adapter on a real way out refuses
    # Mission 44: the approval, asset hash, channel, kill switch, owner toggle and live flag, read again from the
    # database. An adapter calls ``check`` before every request that could make the publication exist.
    guard: Callable[[], None] | None = field(default=None, repr=False, compare=False)
    receipt: dict[str, Any] | None = field(default=None, repr=False, compare=False)  # what the last attempt recorded

    def check(self) -> None:
        if self.guard is not None:
            self.guard()


@dataclass
class DeliveryResult:
    outcome: Outcome
    code: str = "OK"
    platform_ref: str | None = None
    receipt: dict[str, Any] | None = None
    retry_after_s: float | None = None
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class ReconcileResult:
    found: bool | None  # True: published (platform_ref set); False: verifiably not published; None: still unknown
    platform_ref: str | None = None
    receipt: dict[str, Any] | None = None
    code: str = "OK"


@dataclass(frozen=True)
class Issue:
    code: str
    field: str
    severity: Literal["error", "warning"]
    message: str


class PlatformAdapter(Protocol):
    platform: str

    def capabilities(self) -> Capabilities: ...

    def check_account(self, tenant_id: str, account_id: str) -> AccountCheck: ...

    def validate(self, content: dict[str, Any], fmt: str, *, now: datetime) -> list[Issue]: ...

    def policy(self, content: dict[str, Any], fmt: str) -> list[Issue]: ...

    def budget_check(self, ctx: DeliveryContext, *, now: datetime) -> str | None: ...

    def deliver(self, ctx: DeliveryContext) -> DeliveryResult: ...

    def reconcile(self, ctx: DeliveryContext, *, platform_ref: str | None = None) -> ReconcileResult: ...

    def verify_receipt(self, ctx: DeliveryContext, receipt: dict[str, Any]) -> tuple[bool, str]: ...


__all__ = ["SendRefused", "Capabilities", "AccountCheck", "DeliveryContext", "DeliveryResult", "ReconcileResult", "Issue",
           "PlatformAdapter", "Outcome"]
