"""Credits of a piece that a person starts by hand (Mission 45). A run that an automation starts was paid for when the
automation run was queued; a test is free. The database gives the credits back or uses them when the run ends (0065)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.commercial import subscriptions, wallet
from brain_nexus.core.content_items import AUTOMATION_PREFIX


def hold_for_run(db: Any, p: Any, brand: str, key: str, pipeline: str, *, test: bool) -> bool:
    """True: credits were newly held for this run. ``ClientError`` when the subscription does not allow the piece."""
    if test:
        return False
    tenant = p.scope.tenant_id
    with db.scoped(tenant) as conn:
        if key.startswith(AUTOMATION_PREFIX) and conn.execute(text(  # only a run that is really going on; the name alone proves nothing
                "SELECT 1 FROM automation_runs WHERE tenant_id=:t AND run_id::text=:k AND status='running'"),
                {"t": tenant, "k": key.removeprefix(AUTOMATION_PREFIX)}).first():
            return False
        if conn.execute(text("SELECT 1 FROM brain_executions WHERE tenant_id=:t AND idempotency_key=:k"), {"t": tenant, "k": key}).first():
            return False  # asked again
        r = subscriptions.hold_piece(conn, tenant, brand, key, pipeline, p.actor_id, work_kind="production_run")
    return r is not None and r["decision"] == "RESERVED"


def keep_or_release(db: Any, p: Any, key: str, held: bool) -> None:
    """After the run was stored, or was not: without a run nothing stays held."""
    if not held:
        return
    with db.scoped(p.scope.tenant_id) as conn:
        if conn.execute(text("SELECT 1 FROM brain_executions WHERE tenant_id=:t AND idempotency_key=:k"),
                        {"t": p.scope.tenant_id, "k": key}).first() is None:
            wallet.release(conn, p.scope.tenant_id, key, p.actor_id)


def given_back(conn: Connection, tenant: str, run_id: str | None) -> bool:
    """The credits of this run's piece were held and are free again: nothing more may be ordered for it. ``False`` for a run
    that never held any (no subscription, a test) or whose credits are held or used."""
    try:
        run = str(uuid.UUID(run_id or ""))
    except ValueError:
        return False
    key = conn.execute(text("SELECT idempotency_key FROM brain_executions WHERE tenant_id=:t AND execution_id=CAST(:r AS uuid)"),
                       {"t": tenant, "r": run}).scalar()
    if key is None:
        return False
    if key.startswith(AUTOMATION_PREFIX):
        key = conn.execute(text("SELECT idempotency_key FROM automation_runs WHERE tenant_id=:t AND run_id::text=:k"),
                           {"t": tenant, "k": key.removeprefix(AUTOMATION_PREFIX)}).scalar()
    return conn.execute(text("SELECT state FROM credit_reservations WHERE tenant_id=:t AND brand_id IS NULL AND idempotency_key=:k FOR SHARE"),
                        {"t": tenant, "k": f"run:{key}"}).scalar() == "RELEASED"


__all__ = ["given_back", "hold_for_run", "keep_or_release"]
