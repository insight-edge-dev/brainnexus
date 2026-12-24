"""Cascade hook: DB schedule changes made outside the automation store -> Temporal (Mission 38 lane E).

Account disable/suspend/archive, brand pause/archive and client suspend/reactivate/archive change
``automation_schedules`` rows directly. After the DB transaction **commits**, ``sync_after_cascade`` asks the
automation store to push those schedules to Temporal (lane A's ``AutomationStore._sync``). It never raises: a
Temporal outage, or a base without lane A's scheduler (no ``_sync`` yet), must never block or undo the DB change.
The fire-time guards (client status, brand, account, automation) and lane A's ``reconcile`` repair any drift.

Mission 41 Lane G: ``sync_collection_after_lifecycle`` does the same for a client's research and knowledge collection
schedules after a client lifecycle change (suspend / archive pause them, reactivation resumes them).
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


def sync_collection_after_lifecycle(db: Any, tenant_id: str) -> dict[str, str]:
    """Mission 41 Lane G (finding 8; operator-approved beyond RC4): after a client lifecycle change **commits**,
    re-apply the desired state of the client's research (Intelligence Hub) and client-level knowledge collection
    schedules: paused while the client is suspended or archived, running again after reactivation (the desired state
    is derived from the client's status, so it cannot drift from it). Returns ``{"research": ..., "knowledge": ...}``
    with ``synced:<n>`` / ``skipped`` (sync disabled or nothing scheduled) / ``failed`` (logged). Never raises: the
    fire-time refusal (``CLIENT_SUSPENDED`` / ``CLIENT_ARCHIVED``) still applies and ``reconcile`` repairs drift."""
    from sqlalchemy import text

    out: dict[str, str] = {}
    try:
        from brain_nexus.workflows import research_schedules as R

        if not R.sync_enabled():
            out["research"] = "skipped"
        else:
            with db.scoped(tenant_id) as conn:
                brands = [str(r[0]) for r in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t"),
                                                          {"t": tenant_id})]
            n = 0
            for b in brands:
                with db.scoped(tenant_id, b) as conn:  # research sources are brand-scoped (FORCE RLS)
                    ids = [str(r[0]) for r in conn.execute(text(
                        "SELECT source_id FROM research_sources WHERE tenant_id=:t AND brand_id=:b AND"
                        " status <> 'revoked' AND collector = 'fixture'"), {"t": tenant_id, "b": b})]
                if ids:
                    n += len(R.ResearchSchedules(db).sync(tenant_id, b, ids))
            out["research"] = f"synced:{n}" if n else "skipped"
    except Exception as e:  # noqa: BLE001 - never block the committed lifecycle change
        log.warning("research schedule sync after a client lifecycle change failed (%s); reconcile will repair",
                    type(e).__name__)
        out["research"] = "failed"
    try:
        from brain_nexus.workflows import knowledge_schedules as KS

        if not KS.sync_enabled():
            out["knowledge"] = "skipped"
        else:
            with db.scoped(tenant_id) as conn:
                ids = [str(r[0]) for r in conn.execute(text(
                    "SELECT source_id FROM knowledge_sources WHERE tenant_id=:t AND level='client' AND"
                    " status <> 'revoked' AND collector = 'fixture'"), {"t": tenant_id})]
            out["knowledge"] = f"synced:{len(KS.KnowledgeSchedules(db).sync(tenant_id, ids))}" if ids else "skipped"
    except Exception as e:  # noqa: BLE001
        log.warning("knowledge schedule sync after a client lifecycle change failed (%s); reconcile will repair",
                    type(e).__name__)
        out["knowledge"] = "failed"
    return out


__all__ = ["sync_after_cascade", "sync_collection_after_lifecycle"]
