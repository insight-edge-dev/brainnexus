"""Cascade pause causes and automatic resume of cascade-paused schedules (Mission 39 lane J; sandbox, pre-T00;
PROPOSED beyond RC4).

A *cascade* pause is one that deterministic code applies to ``automation_schedules`` because something the schedule
depends on stopped being eligible, never because a human paused the schedule:

* ``CASCADE:ACCOUNT_<STATUS>``  the social account became suspended / disabled / archived (``publishing.accounts``);
* ``CASCADE:BRAND_<STATUS>``    the brand was paused / archived (``core.clients.update_brand``);
* ``CASCADE:YOUTUBE_REVOKED``   the YouTube channel connection was revoked (``publishing.youtube.connections``);
* ``CASCADE:CHANNEL_REVOKED``   the same for a Telegram channel or a Facebook Page (``publishing.platforms.channel_store``).

The cause is written to ``status_reason`` (0024; free text <= 300) in the same statement that pauses the row; only
rows that were ``active`` are touched, so a schedule a human paused, or one escalated after consecutive failures
(``ESCALATED_CONSECUTIVE_FAILURES``), is never marked and never resumed here.

``resume_cleared`` runs in the caller's transaction when a cause may have cleared (account eligible again, brand
active again, channel reconnected). A row resumes only when **every** guard is clear: the client is ``active``, the
brand is ``active``, the schedule's account (if any) is eligible, and, for ``CASCADE:YOUTUBE_REVOKED``, a live
``connected`` channel connection exists. A row whose cause has not cleared keeps its reason. Each resume is audited
(``automation.schedule_auto_resumed``) and the caller pushes the rows to Temporal after commit
(``core.schedule_sync.sync_after_cascade``). The fire-time guards still apply to every fire regardless.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Connection, text

PREFIX = "CASCADE:"
INELIGIBLE_ACCOUNT = ("suspended", "disabled", "archived")
YOUTUBE_REVOKED = PREFIX + "YOUTUBE_REVOKED"
CHANNEL_REVOKED = PREFIX + "CHANNEL_REVOKED"  # Mission 48: the connection of a Telegram channel or a Facebook Page


def account_cause(status: str) -> str:
    return f"{PREFIX}ACCOUNT_{status.upper()}"


def brand_cause(status: str) -> str:
    return f"{PREFIX}BRAND_{status.upper()}"


def _blocker(conn: Connection, tid: str, row: dict[str, Any]) -> str | None:
    client = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
    if client != "active":
        return f"CLIENT_{str(client).upper()}"
    brand = conn.execute(text("SELECT status FROM brands WHERE tenant_id=:t AND brand_id=:b"),
                         {"t": tid, "b": row["brand_id"]}).scalar()
    if brand != "active":
        return f"BRAND_{str(brand).upper()}"
    if row["account_id"] is not None:
        acct = conn.execute(text("SELECT status FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                            {"t": tid, "a": row["account_id"]}).scalar()
        if acct is None or acct in INELIGIBLE_ACCOUNT:
            return f"ACCOUNT_{str(acct).upper()}"
        if row["status_reason"] == YOUTUBE_REVOKED and not conn.execute(text(
                "SELECT 1 FROM youtube_connections WHERE tenant_id=:t AND account_id=:a AND status='connected'"),
                {"t": tid, "a": row["account_id"]}).first():
            return "YOUTUBE_NOT_CONNECTED"
        if row["status_reason"] == CHANNEL_REVOKED and not conn.execute(text(
                "SELECT 1 FROM channel_connections WHERE tenant_id=:t AND account_id=:a AND status='connected'"),
                {"t": tid, "a": row["account_id"]}).first():
            return "CHANNEL_NOT_CONNECTED"
    return None


def resume_cleared(conn: Connection, tid: str, *, actor: str, audit_fn: Any, account_id: str | None = None,
                   brand_id: str | None = None, tenant_wide: bool = False) -> list[str]:
    """Resume the cascade-paused schedules of ``account_id`` / ``brand_id`` whose every cause has cleared.

    ``tenant_wide`` (Mission 40 PB) considers every cascade-paused schedule of the client: used when the client is
    reactivated, because a brand / account cause that cleared while the client was not ``active`` was left paused.
    ``audit_fn(conn, brand_id, event, ref, detail)`` writes the audit record in this transaction. Returns the
    resumed schedule ids (push them to Temporal after commit)."""
    if account_id is None and brand_id is None and not tenant_wide:
        return []
    where = ["tenant_id=:t", "status='paused'", "status_reason LIKE 'CASCADE:%'"]
    args: dict[str, Any] = {"t": tid}
    if account_id is not None:
        where.append("account_id=:a")
        args["a"] = account_id
    if brand_id is not None:
        where.append("brand_id=:b")
        args["b"] = brand_id
    rows = [dict(r) for r in conn.execute(text(
        f"SELECT schedule_id, brand_id, account_id, status_reason FROM automation_schedules WHERE {' AND '.join(where)}"
        " ORDER BY created_at FOR UPDATE"), args).mappings()]
    resumed: list[str] = []
    for r in rows:
        if _blocker(conn, tid, r) is not None:
            continue
        conn.execute(text("UPDATE automation_schedules SET status='active', status_reason=NULL, version=version+1,"
                          " temporal_state='pending', consecutive_failures=0, updated_at=now()"
                          " WHERE schedule_id=:s AND status='paused'"), {"s": uuid.UUID(str(r["schedule_id"]))})
        audit_fn(conn, r["brand_id"], "automation.schedule_auto_resumed", str(r["schedule_id"]),
                 {"schedule_id": str(r["schedule_id"]), "cleared_cause": r["status_reason"],
                  "account_id": r["account_id"], "synthetic": True})
        resumed.append(str(r["schedule_id"]))
    return resumed


__all__ = ["CHANNEL_REVOKED", "PREFIX", "YOUTUBE_REVOKED", "account_cause", "brand_cause", "resume_cleared"]
