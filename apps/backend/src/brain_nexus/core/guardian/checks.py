"""One pass of every Guardian check (Mission 45, T20 to T28; sandbox, pre-T00).

Temporal starts it every ``BN_GUARDIAN_CHECK_MINUTES`` (``workflows.guardian_schedule``); a platform administrator can start it
by hand. Each check stands alone: one that fails warns by itself, closes no alert, and the others go on. The pass records its own
time, so a page can say that the checks do not run instead of showing an old value as if it were new.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core.clients import ClientStore, operator_tenant
from brain_nexus.core.access_refusals import Refusals
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import access_records, backups, connections, ends_soon, feed, orchestration, planted, reviews, unusual, watchman, work_state
from brain_nexus.core.guardian import measure as ME
from brain_nexus.core.guardian.capacity import Capacity
from brain_nexus.core.guardian.destinations import Destinations
from brain_nexus.core.guardian.endings import Endings
from brain_nexus.core.guardian.event_keeping import EventKeeping
from brain_nexus.core.guardian.inventory import Inventory
from brain_nexus.core.guardian.open_orders import OpenOrders
from brain_nexus.core.guardian.plans import Plans
from brain_nexus.core.guardian.provider_errors import ProviderErrors
from brain_nexus.core.guardian.receivers import Receivers
from brain_nexus.core.guardian.runway import Runway
from brain_nexus.core.guardian.served_models import ServedModels
from brain_nexus.core.spending_budgets import SpendingBudgets

EVERY_ENV = "BN_GUARDIAN_CHECK_MINUTES"
SOURCE = "check"
LOG = logging.getLogger("brain_nexus.guardian")
NAMES = {"ai_reviews": "AI reviews of finished pieces", "content_rules": "Rules for content and evidence of releases",
         "renewals": "Renewals", "ends_soon": "What ends soon", "links": "Links", "connections": "Connections", "access_keys": "Dates of access keys", "refused_requests": "Refused requests", "missed_runs": "Automations that did not run",
         "waiting_runs": "Runs that wait too long", "budgets": "Budgets and what waits for them", "knowledge_feed": "Imports of knowledge", "planted_orders": "Hidden orders in sources", "runway": "Balances of the providers", "provider_errors": "Errors of the providers", "open_orders": "Orders without a known outcome",
         "served_models": "Models the providers used", "provider_plans": "Plans of the providers",
         "watchdog": "Watchdog", "unusual_figures": "Unusual figures of the day", "event_keeping": "Clearing of old events",
         "stuck_work": "Runs without progress", "failed_work": "Runs and posts that failed", "collection": "Sources that are read regularly",
         "backups": "Backups", "capacity": "Server and workers", "orchestration": "Hand-overs and double posts", "reminders": "Reminders", "receivers": "Sending of alerts"}


def every_minutes() -> int:
    try:
        return max(1, min(60, int(os.environ.get(EVERY_ENV) or 5)))
    except ValueError:
        return 5


def fresh_s() -> float:
    """How long a measurement counts: three missed passes make it old."""
    return every_minutes() * 60 * 3 + 60


def relaunch_waiting(db: Any, tenant: str, now: datetime, start: Callable[[str, str], Any] | None = None) -> int:
    """A run whose own workflow gave up waiting for a place gets a new one (T09: nothing that waits is lost)."""
    from brain_nexus.workflows.automation.runs import start_run_workflow

    with db.scoped(tenant) as conn:
        ids = [str(r[0]) for r in conn.execute(text(
            "SELECT run_id FROM automation_runs WHERE tenant_id=:t AND status='queued' AND created_at < :n AND"
            " coalesce(error_code, '') <> 'BUDGET_WAIT' ORDER BY priority,"
            " created_at LIMIT 20"), {"t": tenant, "n": now - timedelta(minutes=20)})]
    return sum(1 for r in ids if (start or start_run_workflow)(tenant, r))


class Checks:
    """``parts``: stand-ins for tests, by name."""

    def __init__(self, db: Any, settings: Any, **parts: Any):
        self.db, self.settings, self.store = db, settings, ClientStore(db, settings)
        self.inventory = Inventory(db, settings)
        self.links = parts.get("links") or Destinations(db)
        self.runway, self.errors = Runway(db, settings), ProviderErrors(db, settings)
        self.orders = OpenOrders(db, settings, parts.get("gateway"))
        self.capacity = parts.get("capacity") or Capacity(db, settings)
        self.receivers = parts.get("receivers") or Receivers(db, settings)
        self.endings = Endings(db, settings)
        self.refusals = Refusals(db, settings)
        self.models = ServedModels(db, settings)
        self.plans = Plans(db, settings)
        self.keeping = EventKeeping(db, settings)
        self.start_run = parts.get("start_run")
        self.budgets = SpendingBudgets(db, settings, self.start_run)

    def _one(self, name: str, tenant: str, fn: Callable[[], Any], failed: list[str]) -> Any:
        t0, error = time.monotonic(), None
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - said to a person below; the other checks go on
            error = type(e).__name__
            failed.append(f"{name}:{tenant}")
            LOG.exception("guardian check failed", extra={"event": "guardian_check_failed", "check": name})
            return None
        finally:
            with self.db.scoped(tenant) as conn:
                if error:
                    ME.store(conn, tenant, "check", name, None, "seconds", "unknown", "the check itself", error=error,
                             after_s=round(time.monotonic() - t0, 3))
                fp = f"check:{name}"
                if error:
                    AL.raise_alert(conn, tenant, AL.Finding(
                        SOURCE, "check.failed", fp, "critical", f"A check could not run: {NAMES[name]}",
                        f"It stopped with {error}. What it watches is unknown until it runs again.", "Look at the log of the worker.",
                        "/platform/guardian"))
                else:
                    AL.resolve(conn, tenant, fp, "the check runs again")

    def _brands(self, tenant: str) -> list[str]:
        with self.db.scoped(tenant) as conn:
            return [r[0] for r in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t AND status='active' ORDER BY brand_id"),
                                               {"t": tenant})]

    def run(self, now: datetime | None = None) -> dict[str, Any]:
        at, op = now or datetime.now(timezone.utc), operator_tenant()
        self.store.ensure_operator()
        failed: list[str] = []
        tenants = [t for t in self.store.tenant_ids() if t != op]
        for t in [op, *tenants]:
            self._one("renewals", t, lambda t=t: self.inventory.check(t, at), failed)
            self._one("ends_soon", t, lambda t=t: ends_soon.check(self.db, self.settings, t, at), failed)
            self._one("knowledge_feed", t, lambda t=t: feed.check(self.db, t, at), failed)
            self._one("planted_orders", t, lambda t=t: planted.check(self.db, t, self._brands(t), at), failed)
        for t in tenants:
            self._one("links", t, lambda t=t: [self.links.check_due(t, b, at) for b in self._brands(t)], failed)
            self._one("connections", t, lambda t=t: connections.check(self.db, t), failed)
            self._one("access_keys", t, lambda t=t: access_records.check(self.db, t, at), failed)
            self._one("missed_runs", t, lambda t=t: self.capacity.check_missed(t, at), failed)
            self._one("waiting_runs", t, lambda t=t: relaunch_waiting(self.db, t, at, self.start_run), failed)
            self._one("ai_reviews", t, lambda t=t: reviews.check(self.db, t, at), failed)
        self._one("content_rules", op, lambda: reviews.check_platform(self.db, self.settings, at), failed)
        self._one("budgets", op, self.budgets.check, failed)
        self._one("runway", op, lambda: self.runway.check(at), failed)
        self._one("open_orders", op, self.orders.check, failed)  # first: what it gives up belongs to the errors as well
        self._one("provider_errors", op, lambda: self.errors.check(at), failed)
        self._one("served_models", op, self.models.check, failed)
        self._one("provider_plans", op, self.plans.check, failed)
        self._one("backups", op, lambda: backups.check(self.db, at), failed)
        self._one("watchdog", op, lambda: watchman.check(self.db, at), failed)
        self._one("unusual_figures", op, lambda: unusual.check(self.db, tenants, at), failed)
        self._one("refused_requests", op, lambda: self.refusals.check(at), failed)
        self._one("capacity", op, lambda: self.capacity.check(at), failed)
        self._one("orchestration", op, lambda: orchestration.check(self.db, tenants, at), failed)
        self._one("stuck_work", op, lambda: work_state.check_stuck(self.db, tenants, at), failed)
        self._one("failed_work", op, lambda: work_state.check_failed(self.db, tenants, at), failed)
        self._one("collection", op, lambda: work_state.check_collection(self.db, tenants, at), failed)
        self._one("event_keeping", op, lambda: self.keeping.clear(tenants, at), failed)
        for t in [op, *tenants]:
            self._one("reminders", t, lambda t=t: self._remind(t, at), failed)
        self._one("receivers", op, lambda: self.receivers.deliver(at), failed)
        with self.db.scoped(op) as conn:
            ME.store(conn, op, "check_pass", "all", float(len(failed)), "failed", "critical" if failed else "ok", "the pass itself",
                     clients=len(tenants))
        return {"clients": len(tenants), "failed": failed}

    def _remind(self, tenant: str, now: datetime) -> None:
        with self.db.scoped(tenant) as conn:
            AL.remind(conn, tenant, now)
            ME.prune(conn, tenant)

    def last_pass(self, now: datetime | None = None) -> dict[str, Any]:
        """When the checks last ran. ``running`` False: what the pages show is old."""
        at = now or datetime.now(timezone.utc)
        with self.db.scoped(operator_tenant()) as conn:
            r = conn.execute(text("SELECT measured_at, value FROM guardian_measurements WHERE tenant_id=:t AND measure='check_pass'"
                                  " ORDER BY measured_at DESC LIMIT 1"), {"t": operator_tenant()}).first()
        return {"at": r[0].isoformat() if r else None, "every_minutes": every_minutes(), "failed": int(r[1]) if r else None,
                "running": bool(r and (at - r[0]).total_seconds() <= fresh_s())}


__all__ = ["Checks", "EVERY_ENV", "every_minutes", "fresh_s", "relaunch_waiting"]
