"""Receipt lookup for publications whose outcome is unknown (Mission 44; beyond RC4; sandbox, pre-T00).

A loop of the publisher worker. A job is looked up when its attempt stopped without a result (``DELIVERING`` and stale:
the worker died) or when an earlier lookup could not decide (``RECONCILE_REQUIRED``). ``PublishingEngine.reconcile`` asks
the platform; it never uploads. Afterwards the job is PUBLISHED, or FAILED_RETRYABLE when the platform confirms that no
video exists. A new attempt is started by the job's workflow or by a person, never by this loop. After ``TRIES`` lookups
without an answer a person decides (``POST /publishing/jobs/{job_id}/resolve``).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from sqlalchemy import text

from brain_nexus.publishing.engine.service import STALE_DELIVERY, EngineError

EVERY_S, RETRY_S, TRIES, LIMIT = 60.0, 900, 24, 50
_LOG = logging.getLogger(__name__)


def look_up(services: Any, *, stale_s: int | None = None, retry_s: int = RETRY_S, tries: int = TRIES,
            limit: int = LIMIT) -> dict[str, int]:
    """One pass over every client's unknown publications. Returns how many jobs ended in which state."""
    from brain_nexus.workflows.publication import machine_principal

    engine = services.engine
    with engine.db.engine.begin() as conn:
        rows = conn.execute(text("SELECT tenant_id, brand_id, job_id FROM publication_jobs_to_look_up(:s, :r, :t, :l)"),
                            {"s": int(STALE_DELIVERY.total_seconds()) if stale_s is None else stale_s, "r": retry_s,
                             "t": tries, "l": limit}).all()
    out: dict[str, int] = {}
    for tenant, brand, job_id in rows:
        try:
            key = str(engine.reconcile(machine_principal(tenant, brand), str(job_id))["state"])
        except EngineError as e:  # e.g. DELIVERY_IN_PROGRESS: the attempt is alive after all
            key = e.code
        except Exception as e:  # noqa: BLE001 - one client's job never stops the others
            key = "ERROR"
            _LOG.warning("publication lookup failed", extra={"event": "publication_lookup", "code": type(e).__name__})
        out[key] = out.get(key, 0) + 1
    return out


def start_receipt_loop(services: Any, stop: threading.Event, get: Callable[[str], str | None]) -> threading.Thread:
    try:
        every = min(3600.0, max(5.0, float(get("BN_PUBLISHER_LOOKUP_EVERY_S") or EVERY_S)))
    except ValueError:
        every = EVERY_S

    def run() -> None:
        while not stop.wait(every):
            try:
                if (done := look_up(services)):
                    _LOG.info("publication lookup", extra={"event": "publication_lookup", "count": sum(done.values())})
            except Exception as e:  # noqa: BLE001 - e.g. the database restarts: try again at the next round
                _LOG.warning("publication lookup pass failed", extra={"event": "publication_lookup",
                                                                      "code": type(e).__name__})

    t = threading.Thread(target=run, name="publication-lookup", daemon=True)
    t.start()
    return t


__all__ = ["look_up", "start_receipt_loop"]
