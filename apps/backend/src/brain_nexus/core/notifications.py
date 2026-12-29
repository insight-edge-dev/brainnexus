"""In-app client notifications (Mission 38 lane E; migration 0027 ``client_notifications``; sandbox, pre-T00;
PROPOSED beyond RC4).

Delivery is **in-app records only**: no email, SMS, push or webhook is sent anywhere. Notifications are written in
the caller's transaction (so they commit or roll back with the event they describe) and read through
``GET /sandbox/v1/clients/{tenant_id}/notifications``.

Emitters
* ``core.clients.ClientStore.transition``: client suspended / reactivated / archived.
* ``publishing.accounts.AccountStore.transition``: social account status changes.
* DB trigger ``automation_runs_notify`` (0027): automation run ``failed`` / ``held`` and budget alerts when the
  month-to-date reserved ceilings reach 80 % / 100 % of the client's spending limit (deduplicated per month).
* ``publishing.notices``: whose turn it is on the way of a piece to its publication (Mission 48).
* Lane A (scheduler): ``escalation_hook`` registered in ``ESCALATION_HOOKS`` (``register_escalation_hook()``, called
  when the API routers are built) writes ``schedule.escalated``; any other caller uses ``notify(conn, ...)``.

Rules (deterministic): the transaction must already carry the tenant's RLS claim (``app.tenant_id``) and it must be
the same tenant; otherwise ``NotificationError`` (fail closed: a notification can never be written into another
client). Title/detail are scanned for credential-like text and redacted; they are never allowed to carry secrets.
Read state is per client organization (one ``read_at``/``read_by`` per notification, set once).
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.redaction import redact

SEVERITIES = ("info", "warning", "critical")
KIND = re.compile(r"^[a-z][a-z0-9_.]{2,63}$")
SUBJECT_TYPE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


class NotificationError(ValueError):
    pass


def notify(conn: Connection, tenant: str, kind: str, severity: str, title: str, detail: str = "",
           subject_type: str | None = None, subject_id: str | None = None, brand_id: str | None = None, *,
           dedup_key: str | None = None) -> str | None:
    """Record one in-app notification for ``tenant`` in the current transaction.

    Returns the new ``notification_id``, or ``None`` when ``dedup_key`` was already used for this tenant (the
    event was already notified; nothing is written twice)."""
    if not KIND.match(kind or ""):
        raise NotificationError("kind must match ^[a-z][a-z0-9_.]{2,63}$")
    if severity not in SEVERITIES:
        raise NotificationError("severity must be info, warning or critical")
    if subject_type is not None and not SUBJECT_TYPE.match(subject_type):
        raise NotificationError("subject_type must be a short lowercase identifier")
    claim = conn.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar()
    if not tenant or claim != tenant:
        raise NotificationError("the transaction is not scoped to this tenant")
    nid = uuid.uuid4()
    r = conn.execute(text(
        "INSERT INTO client_notifications (notification_id, tenant_id, brand_id, kind, severity, title, detail,"
        " subject_type, subject_id, dedup_key) VALUES (:n, :t, :b, :k, :s, :ti, :d, :st, :si, :dk)"
        " ON CONFLICT (tenant_id, dedup_key) DO NOTHING RETURNING notification_id"),
        {"n": nid, "t": tenant, "b": brand_id, "k": kind, "s": severity, "ti": redact(title or kind)[:200] or kind,
         "d": redact(detail or "")[:2000], "st": subject_type, "si": (subject_id or None) and str(subject_id)[:200],
         "dk": dedup_key}).first()
    return str(r[0]) if r else None


def escalation_hook(conn: Connection, tenant_id: str, brand_id: str | None, schedule_id: str,
                    detail: dict[str, Any]) -> None:
    """Adapter for lane A's ``workflows.automation.store.ESCALATION_HOOKS`` (called in the escalation transaction
    as ``hook(conn, tenant_id, brand_id, schedule_id, detail)``): one critical in-app notification per escalation,
    deduplicated by schedule + last run."""
    n = detail.get("consecutive_failures")
    err = detail.get("last_error_code")
    notify(conn, tenant_id, "schedule.escalated", "critical", "Schedule paused after repeated failures",
           f"{n if n is not None else 'several'} consecutive failed run(s)" + (f", last error {err}" if err else "")
           + "; a human must review and resume it", "automation_schedule", schedule_id, brand_id,
           dedup_key=f"escalation:{schedule_id}:{detail.get('last_run_id') or 'unknown'}")


def register_escalation_hook() -> bool:
    """Append ``escalation_hook`` to lane A's ``ESCALATION_HOOKS`` once. False when that list is absent (base without
    lane A's scheduler); idempotent otherwise."""
    try:
        from brain_nexus.workflows.automation import store
    except Exception:  # noqa: BLE001
        return False
    hooks = getattr(store, "ESCALATION_HOOKS", None)
    if hooks is None:
        return False
    if escalation_hook not in hooks:
        hooks.append(escalation_hook)
    return True


def view(r: Any) -> dict[str, Any]:
    from brain_nexus.core.clients import _iso

    return {"notification_id": str(r["notification_id"]), "kind": r["kind"], "severity": r["severity"],
            "title": r["title"], "detail": r["detail"], "subject_type": r["subject_type"],
            "subject_id": r["subject_id"], "brand_id": r["brand_id"], "created_at": _iso(r["created_at"]),
            "read_at": _iso(r["read_at"])}


__all__ = ["notify", "view", "escalation_hook", "register_escalation_hook", "NotificationError", "SEVERITIES"]
