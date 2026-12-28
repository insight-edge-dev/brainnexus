"""Mission 45 (V4C19): a recorded exception lets one client start paid work without a valid subscription.

The rule is the refusal (``subscriptions.allowed``). Only a platform administrator makes an exception, for a named client, with a reason and
an end, and can withdraw it. Clients that existed when the rule started have a record of the system (migration 0124), which is no decision of
a person. An exception does not outlive a subscription: when the client gets one, the exceptions from before it no longer count.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, operator_tenant, require_platform_admin, row
from brain_nexus.core.commercial.common import audit_both, known_client, now_utc, words

LONGEST_DAYS = 366
COLS = "seq, step, origin, valid_until, reason, actor_id, recorded_at"


def newest(conn: Connection, tenant: str) -> dict[str, Any] | None:
    r = conn.execute(text(f"SELECT {COLS} FROM work_exceptions WHERE tenant_id=:t ORDER BY seq DESC LIMIT 1"), {"t": tenant}).mappings().first()
    return dict(r) if r else None


def state(e: Mapping[str, Any] | None, sub: Mapping[str, Any] | None, now: datetime) -> str:
    """``none`` | ``withdrawn`` | ``replaced`` (a subscription came after it) | ``over`` | ``in_force``."""
    if e is None:
        return "none"
    if e["step"] == "withdrawn":
        return "withdrawn"
    if sub is not None and e["recorded_at"] <= sub["created_at"]:
        return "replaced"
    return "over" if e["valid_until"] is not None and e["valid_until"] <= now else "in_force"


def in_force(conn: Connection, tenant: str, sub: Mapping[str, Any] | None, now: datetime) -> bool:
    """May this client start paid work although no subscription allows it? The platform's own brands have no subscription and need none."""
    return tenant == operator_tenant() or state(newest(conn, tenant), sub, now) == "in_force"


def seeded(conn: Connection, tenant: str) -> None:
    """A synthetic client that a seed of the sandbox makes may work. Only the owner of the database can write a record of the system."""
    conn.execute(text("INSERT INTO work_exceptions (tenant_id, step, origin, reason, actor_id) SELECT :t, 'given', 'system', 'synthetic client of the"
                      " sandbox', 'system:sandbox-seed' WHERE NOT EXISTS (SELECT 1 FROM work_exceptions WHERE tenant_id=:t)"), {"t": tenant})


def view(conn: Connection, tenant: str, sub: Mapping[str, Any] | None, *, client: bool) -> dict[str, Any] | None:
    """The newest exception. A client reads whether it counts and until when; who gave it and why is for the platform."""
    e = newest(conn, tenant)
    if e is None:
        return None
    s = row(e)
    out = {"state": state(e, sub, now_utc()), "origin": s["origin"], "valid_until": s["valid_until"], "recorded_at": s["recorded_at"]}
    return {**out, "reason": None if client else s["reason"], "actor_id": None if client else s["actor_id"]}


class WorkExceptions:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    def _write(self, conn: Connection, p: Principal, tenant: str, step: str, why: str, until: datetime | None) -> None:
        conn.execute(text("INSERT INTO work_exceptions (tenant_id, step, origin, valid_until, reason, actor_id) VALUES (:t, :s, 'person', :u, :r, :a)"),
                     {"t": tenant, "s": step, "u": until, "r": why, "a": p.actor_id})
        audit_both(conn, self.settings, tenant, p.actor_id, f"commercial.work_exception_{step}", f"client:{tenant}",
                   {"reason": why, "valid_until": until.isoformat() if until else None})

    def give(self, p: Principal, tenant: str, reason: str, until: datetime) -> dict[str, Any]:
        from brain_nexus.core.commercial import subscriptions

        require_platform_admin(p)
        why = words(reason, "reason", 5)
        with self.db.scoped(tenant) as conn:
            if known_client(conn, tenant) == "archived":
                raise ClientError(409, "CLIENT_ARCHIVED", "an archived client starts no work")
            conn.execute(text("SELECT 1 FROM client_entitlements WHERE tenant_id=:t FOR UPDATE"), {"t": tenant})  # same order as a subscription
            now, sub = now_utc(), subscriptions.advance(conn, tenant)
            if sub is not None and sub["state"] != "expired":
                raise ClientError(409, "SUBSCRIPTION_EXISTS", "the client has a subscription, which decides about its work; change that one")
            if until.tzinfo is None or not now < until <= now + timedelta(days=LONGEST_DAYS):
                raise ClientError(422, "VALIDATION_FAILED", f"the end of an exception lies in the future, at most {LONGEST_DAYS} days ahead")
            self._write(conn, p, tenant, "given", why, until)
            return subscriptions.view_of(conn, tenant, sub, client=False)

    def withdraw(self, p: Principal, tenant: str, reason: str) -> dict[str, Any]:
        from brain_nexus.core.commercial import subscriptions

        require_platform_admin(p)
        why = words(reason, "reason", 5)
        with self.db.scoped(tenant) as conn:
            known_client(conn, tenant)
            conn.execute(text("SELECT 1 FROM client_entitlements WHERE tenant_id=:t FOR UPDATE"), {"t": tenant})
            sub = subscriptions.advance(conn, tenant)
            if state(newest(conn, tenant), sub, now_utc()) != "in_force":
                raise ClientError(409, "NO_EXCEPTION", "no exception is in force for this client")
            self._write(conn, p, tenant, "withdrawn", why, None)
            return subscriptions.view_of(conn, tenant, sub, client=False)


__all__ = ["LONGEST_DAYS", "WorkExceptions", "in_force", "newest", "seeded", "state", "view"]
