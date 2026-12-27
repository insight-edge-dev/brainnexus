"""What went wrong with orders to providers, and what the system did about it (Mission 45, T20; sandbox, pre-T00).

Read from the recorded orders (``provider_requests``): the kind the gateway stored, the provider's own code and the HTTP
status. A code nobody knows is "unknown", never "a passing problem". Only real orders count; test orders are left out.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.clients import ClientStore, operator_tenant
from brain_nexus.core.guardian import alerts as AL

SOURCE = "provider_error"
BILLING = frozenset({"payment_required", "payment_issue", "billing_not_active", "subscription_required", "workspace_payment_required",
                     "account_deactivated"})
QUOTA = frozenset({"insufficient_quota", "quota_exceeded", "insufficient_credits", "insufficient_credit",
                   "credit_balance_exhausted"})
HARD_LIMIT = frozenset({"billing_hard_limit_reached", "project_spend_limit_exceeded", "organization_spend_limit_exceeded",
                        "api_key_spend_limit_exceeded", "organization_usage_limit_exceeded", "usage_limit_reached"})
KINDS = {"authentication": "sign_in", "rate_limited": "rate", "concurrency_limit": "rate", "connect_timeout": "transient",
         "read_timeout": "transient", "server_error": "transient", "circuit_open": "transient", "invalid_request": "order",
         "content_policy": "order", "unsupported": "order", "response_invalid": "order", "budget_exceeded": "own_stop",
         "answer_lost": "own_stop", "provider_disabled": "own_stop", "not_authorized": "own_stop", "cancelled": "own_stop"}
CLASSES = ("billing", "quota", "hard_limit", "sign_in", "rate", "transient", "order", "own_stop", "unknown")
LASTING = ("billing", "quota", "hard_limit", "sign_in")  # nothing but a person ends these
TITLE = {"billing": "{p} refuses orders because of a payment", "quota": "The credit of {p} is used up",
         "hard_limit": "A spending limit at {p} is reached", "sign_in": "{p} refuses our key",
         "rate": "{p} often says: too many orders at once", "transient": "{p} often does not answer",
         "unknown": "{p} answers with an error nobody has classified"}
ACTION = {"billing": "Look at the payment in the account of the provider.", "quota": "Top up yourself, then state the new balance.",
          "hard_limit": "Look at the limit in the account of the provider.",
          "sign_in": "Check in the account of the provider whether the key still works.",
          "rate": "Let fewer orders run at the same time.", "transient": "Look at the provider's own status page.",
          "unknown": "Read the code and tell the team what it means."}
OFTEN = 5  # passing errors in one hour before a person hears of them
WINDOW = timedelta(days=7)


def classify(kind: str | None, code: str | None, http_status: int | None) -> str:
    c = (code or "").lower()
    if c in BILLING or http_status == 402 and c not in QUOTA | HARD_LIMIT:
        return "billing"
    if c in HARD_LIMIT:
        return "hard_limit"
    if c in QUOTA or kind == "quota_exhausted":
        return "quota"
    return KINDS.get(kind or "", "unknown")


def what_happened(state: str, attempts: int) -> str:
    """What the gateway did, from the stored state of the order."""
    again = f" after {attempts} attempts" if attempts > 1 else ""
    return {"SUCCEEDED": f"It was tried again and worked{again}.",
            "FAILED_NOT_CHARGED": f"It stopped{again}. Nothing was charged and the reserved amount was given back."
            if attempts else "It was not sent. Nothing was charged.",
            "UNCERTAIN": "Its answer did not arrive or was not clear. It stopped without another try, because the provider may have charged it. The"
                         " amount stays reserved until a person settles it.",
            "RECONCILED": "A person settled it with the provider's bill."}.get(state, "It is still open.")


def _rows(conn: Connection, tenant: str, since: datetime, limit: int) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text(
        "SELECT request_id, brand_id, provider_id, operation, model_id, state, charge_status, attempts, error_kind, provider_code,"
        " http_status, retry_after_s, created_at, updated_at FROM provider_requests WHERE tenant_id=:t AND NOT synthetic AND"
        " error_kind IS NOT NULL AND updated_at > :s ORDER BY updated_at DESC LIMIT :l"),
        {"t": tenant, "s": since, "l": limit}).mappings()]


def view(r: dict[str, Any], tenant: str) -> dict[str, Any]:
    return {"request_id": str(r["request_id"]), "tenant_id": tenant, "brand_id": r["brand_id"], "provider_id": r["provider_id"],
            "operation": r["operation"], "model_id": r["model_id"],
            "error_class": classify(r["error_kind"], r["provider_code"], r["http_status"]), "provider_code": r["provider_code"],
            "http_status": r["http_status"], "attempts": r["attempts"], "at": r["updated_at"].isoformat(),
            "retry_after_s": r["retry_after_s"], "needs_settling": r["state"] == "UNCERTAIN",
            "what_happened": what_happened(r["state"], r["attempts"])}


class ProviderErrors:
    def __init__(self, db: Any, settings: Any):
        self.db, self.store = db, ClientStore(db, settings)

    def read(self, tenants: list[str] | None = None, *, brand: str | None = None, days: int = 7, now: datetime | None = None,
             limit: int = 200) -> dict[str, Any]:
        at = now or datetime.now(timezone.utc)
        items: list[dict[str, Any]] = []
        for t in tenants if tenants is not None else self._tenants():
            with self.db.scoped(t) as conn:
                items += [view(r, t) for r in _rows(conn, t, at - timedelta(days=days), 1000) if brand is None or r["brand_id"] == brand]
        items.sort(key=lambda x: x["at"], reverse=True)
        n: dict[tuple[str, str], int] = defaultdict(int)
        for x in items:
            n[(x["provider_id"], x["error_class"])] += 1
        return {"days": days, "items": items[:limit], "total": len(items),
                "counts": [{"provider_id": p, "error_class": c, "count": k} for (p, c), k in sorted(n.items())]}

    def _tenants(self) -> list[str]:
        return list(dict.fromkeys([operator_tenant(), *self.store.tenant_ids()]))

    def check(self, now: datetime | None = None) -> int:
        """Lasting errors warn at once and stay until a later order of the provider worked; passing ones when there are many."""
        at, op = now or datetime.now(timezone.utc), operator_tenant()
        last_ok: dict[str, datetime] = {}
        errors: dict[tuple[str, str], list[datetime]] = defaultdict(list)
        for t in self._tenants():
            with self.db.scoped(t) as conn:
                for p, when in conn.execute(text(
                        "SELECT provider_id, max(updated_at) FROM provider_requests WHERE tenant_id=:t AND NOT synthetic AND"
                        " state='SUCCEEDED' GROUP BY provider_id"), {"t": t}):
                    last_ok[p] = max(when, last_ok.get(p, when))
                for r in _rows(conn, t, at - WINDOW, 2000):
                    if r["state"] != "SUCCEEDED":
                        errors[(r["provider_id"], classify(r["error_kind"], r["provider_code"], r["http_status"]))].append(r["updated_at"])
        found = []
        for (p, cls), when in errors.items():
            after = [w for w in when if p not in last_ok or w > last_ok[p]]
            hour = [w for w in when if at - w <= timedelta(hours=1)]
            if cls in LASTING and after:
                n, sev, since = len(after), "critical", "since the last order that worked"
            elif cls in ("rate", "transient") and len(hour) >= OFTEN:
                n, sev, since = len(hour), "warning", "in the last hour"
            elif cls == "unknown" and after:
                n, sev, since = len(after), "warning", "since the last order that worked"
            else:
                continue
            found.append(AL.Finding(SOURCE, f"provider_error.{cls}", f"provider-error:{p}:{cls}", sev, TITLE[cls].format(p=p),
                                    f"{n} order(s) {since}. Other providers go on.", ACTION[cls], "/platform/guardian/providers",
                                    "provider", p))
        self.store.ensure_operator()
        with self.db.scoped(op) as conn:
            AL.settle(conn, op, SOURCE, found, how="a later order of this provider worked, or the errors stopped")
        return len(found)


__all__ = ["CLASSES", "ProviderErrors", "classify", "what_happened"]
