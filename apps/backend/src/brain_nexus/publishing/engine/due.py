"""The loops of the publisher worker for a server that uploads itself (Mission 47; PROPOSED; closed by default).

``send_due``: jobs whose time has come and that people released (a GO for exactly this, or a standing authorization) are given to
``PublishingEngine.execute``; the engine and the gate decide everything again. A job that has to wait (quiet hours, day limit, a missing
permission) is looked at again after ``AGAIN_S``, or at once after a new GO. As in ``workflows.publication`` a time that passed while no
worker ran is not made up: the job is held (``DATE_PASSED``) until a person chooses a new one. An upload with an unknown end is not found
here: ``receipts`` looks it up. Afterwards permissions that ran out unused are ended (``live_upload.tidy``).

Before each round ``routine.plan_due`` plans, on channels with a standing authorization, the pieces a person approved, and while part 4 of the
amendment is in force also the ordinary ones nobody was asked about. A planned piece still waits for its GO or that permission.

``read_figures``: the figures of really connected channels, read from YouTube and stored: the last 28 days of the channel and the 28 before,
and the first 7 and 28 days of every video that is out. What is compared, proposed and learned from them stays where it was
(``analytics``, ``performance``, ``core.observation_results``); nothing is changed by reading. The same loop reads what Telegram and Facebook
tell about really connected channels (``platforms.channel_figures``, Mission 48).

Each platform is left alone while its own switch (``BN_YOUTUBE_PUBLISH_ENABLED``, ``BN_TELEGRAM_PUBLISH_ENABLED``, ``BN_FACEBOOK_PUBLISH_ENABLED``) is
not 1 on a server.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.platforms.channel_figures import read_due
from brain_nexus.publishing.routine import plan_due

EVERY_S, AGAIN_S, LIMIT = 30.0, 600, 20
FIGURES_EVERY_S, DAYS, DELAY = 6 * 3600.0, 28, 2  # YouTube completes the figures of a day about two days later
_LOG = logging.getLogger(__name__)


def _warn(event: str, code: str) -> None:
    _LOG.warning(event.replace("_", " "), extra={"event": event, "code": code})


def _find(services: Any, call: str, **args: int) -> list[Any]:
    with services.engine.db.engine.begin() as conn:
        return list(conn.execute(text(f"SELECT * FROM {call}"), args).all())


def _date_passed(engine: Any, live: Any, p: Any, tenant: str, brand: str, job_id: str) -> bool:
    """Its time, the GO and the time of its next try are all long over: no worker was there."""
    from brain_nexus.workflows.publication import DATE_PASSED, LATE

    with engine.db.scoped(tenant, brand) as conn:
        job = engine._job(conn, tenant, job_id)
        said = conn.execute(text("SELECT max(updated_at) FROM manual_releases WHERE tenant_id=:t AND job_id=:j AND way='application' AND state IN"
                                 " ('GO', 'PLACED')"), {"t": tenant, "j": job["job_id"]}).scalar()
    if job["last_code"] == DATE_PASSED and (said is None or said < job["updated_at"]):
        return True
    if job["not_before"] is None or job["state"] == "HELD":
        return False  # no time was promised, or it was looked at in time and has to wait
    if engine.clock() - max(t for t in (job["not_before"], job["next_attempt_at"], said) if t is not None) <= LATE:
        return False
    engine.preflight_hold(p, job_id, DATE_PASSED, {"not_before": job["not_before"].isoformat()})
    return True


def send_due(services: Any, *, again_s: int = AGAIN_S, limit: int = LIMIT) -> dict[str, int]:
    """One pass. Returns how many jobs ended in which state."""
    from brain_nexus.workflows.publication import machine_principal

    engine, live, out = services.engine, services.live, {}
    if live is None or not live.sends_any():
        return out
    for tenant, brand, job_id in _find(services, "application_uploads_due(:a, :l)", a=again_s, l=limit):
        p = machine_principal(tenant, brand)
        try:
            if _date_passed(engine, live, p, tenant, brand, str(job_id)):
                continue
            key = str(engine.execute(p, str(job_id))["state"])
        except EngineError as e:  # e.g. DELIVERY_IN_PROGRESS: its workflow has it
            key = e.code
        except Exception as e:  # noqa: BLE001 - one client's job never stops the others
            key = "ERROR"
            _warn("application_upload", type(e).__name__)
        out[key] = out.get(key, 0) + 1
    for tenant, brand, job_id in _find(services, "application_uploads_open(:l)", l=200):
        try:
            with engine.db.scoped(tenant, brand) as conn:
                live.tidy(conn, engine._job(conn, tenant, str(job_id), lock=True))
        except Exception as e:  # noqa: BLE001
            _warn("application_upload_tidy", type(e).__name__)
    return out


def read_figures(services: Any, *, today: datetime | None = None) -> dict[str, int]:
    """One pass over every really connected channel. Returns how many channels were read and how many were not."""
    from brain_nexus.publishing.youtube.connections import YouTubeError
    from brain_nexus.publishing.youtube.performance import WINDOWS, PiecePerformance
    from brain_nexus.workflows.publication import machine_principal

    out = {"read": 0, "not_read": 0}
    if services.live is None or not services.live.on("youtube"):
        return out
    last = (today or datetime.now(timezone.utc)).date() - timedelta(days=DELAY + 1)
    figures = services.youtube_analytics
    for tenant, brand, account in _find(services, "youtube_channels_to_read(:l)", l=500):
        p = machine_principal(tenant, brand)
        try:
            for end in (last, last - timedelta(days=DAYS)):
                figures.ingest(p, account, start=end - timedelta(days=DAYS - 1), end=end)
            for days in WINDOWS:
                PiecePerformance(figures).fetch(p, account, days)
            out["read"] += 1
        except YouTubeError as e:  # e.g. "analytics" is off for the property, or the permission to read was not given
            out["not_read"] += 1
            _LOG.info("channel figures not read", extra={"event": "youtube_figures", "code": e.code})
        except Exception as e:  # noqa: BLE001
            out["not_read"] += 1
            _warn("youtube_figures", type(e).__name__)
    return out


def _loop(name: str, setting: str, default: float, low: float, once: Callable[[], Any], stop: threading.Event,
          get: Callable[[str], str | None], first: float | None = None) -> threading.Thread:
    try:
        every = min(24 * 3600.0, max(low, float(get(setting) or default)))
    except ValueError:
        every = default

    def run() -> None:
        wait = every if first is None else min(first, every)
        while not stop.wait(wait):
            wait = every
            try:
                once()
            except Exception as e:  # noqa: BLE001 - e.g. the database restarts: try again at the next round
                _warn(name.replace("-", "_"), type(e).__name__)

    t = threading.Thread(target=run, name=name, daemon=True)
    t.start()
    return t


def start_upload_loop(services: Any, stop: threading.Event, get: Callable[[str], str | None]) -> threading.Thread | None:
    if services.live is None or not services.live.sends_any():
        return None
    return _loop("application-uploads", "BN_PUBLISHER_SEND_EVERY_S", EVERY_S, 5.0, lambda: (plan_due(services), send_due(services)), stop, get)


def start_figures_loop(services: Any, stop: threading.Event, get: Callable[[str], str | None]) -> threading.Thread | None:
    if services.live is None or not services.live.sends_any():
        return None
    return _loop("youtube-figures", "BN_PUBLISHER_FIGURES_EVERY_S", FIGURES_EVERY_S, 600.0, lambda: (read_figures(services), read_due(services)), stop, get, first=120.0)


__all__ = ["read_figures", "send_due", "start_figures_loop", "start_upload_loop"]
