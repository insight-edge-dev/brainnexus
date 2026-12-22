"""Cascade hook: DB schedule changes made outside the automation store -> Temporal (Mission 38 lane E).

Account disable/suspend/archive, brand pause/archive and client suspend/reactivate/archive change
``automation_schedules`` rows directly. After the DB transaction **commits**, ``sync_after_cascade`` asks the
automation store to push those schedules to Temporal (lane A's ``AutomationStore._sync``). It never raises: a
Temporal outage, or a base without lane A's scheduler (no ``_sync`` yet), must never block or undo the DB change.
The fire-time guards (client status, brand, account, automation) and lane A's ``reconcile`` repair any drift.
"""

from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger("brain_nexus.schedule_sync")


def sync_after_cascade(db: Any, settings: Any, tenant_id: str, schedule_ids: list[str]) -> str:
    """Returns ``synced`` / ``skipped`` (nothing to do or no Temporal sync on this base) / ``failed`` (logged)."""
    if not schedule_ids:
        return "skipped"
    try:
        from brain_nexus.workflows.automation.store import AutomationStore

        store = AutomationStore(db, settings)
        sync = getattr(store, "_sync", None)
        if sync is None:  # lane A's Temporal scheduler is not on this base: fire-time guards still apply
            return "skipped"
        sync(tenant_id, [str(s) for s in schedule_ids])
        return "synced"
    except Exception as e:  # noqa: BLE001 - never block the DB change; reconcile repairs drift
        log.warning("temporal schedule sync after cascade failed (%s); reconcile will repair", type(e).__name__)
        return "failed"


__all__ = ["sync_after_cascade"]
