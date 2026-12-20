"""Commercial inputs for W31-W33 (Batch 6 lane F): every value is PENDING_OWNER.

No plan, price, payment gateway, invoice policy or grace policy has been decided by the owner. Code reads these
constants (through the W31-W33 step input builders) instead of taking them from a request; while a value is
``None`` the step that needs it HOLDS with ``PENDING_OWNER``. Nothing here may be filled with invented values:
only an owner decision (recorded outside Git, with an approval reference) replaces ``None``.
"""

from __future__ import annotations

from typing import Any

PENDING_OWNER = "PENDING_OWNER"

PLAN_CATALOG: dict[str, Any] | None = None  # plans, per-period unit caps, grace days: PENDING_OWNER
PAYMENT_GATEWAY: dict[str, Any] | None = None  # gateway, signing-key reference, replay tolerance: PENDING_OWNER
INVOICE_POLICY: dict[str, Any] | None = None  # invoice numbering, downgrade/expiry rules: PENDING_OWNER

__all__ = ["PENDING_OWNER", "PLAN_CATALOG", "PAYMENT_GATEWAY", "INVOICE_POLICY"]
