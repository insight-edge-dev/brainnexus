"""Who holds a step of a Central Brain run, and who lost it (Mission 45, T03; sandbox, pre-T00).

The rows are the ones the run writes anyway: ``step_leased`` (a worker took the step), ``step_started`` (it began) and ``step``
(it left a result, good or bad). This module only reads them, so the state is the same after every reload and restart:

* ``held``     a worker has it and its time is not over
* ``expired``  its time is over, no result came, and nobody else has taken it yet
* ``lost``     the run ended, or the next worker took the step, without a result of the one who had it
* ``released`` the worker gave it back before it began (no free slot), or the run was cancelled
* ``ended``    there is a result; ``free``: nobody has taken it yet

A result that a lost worker brings after the next one took over changes nothing: only the holder's result ends the lease.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from brain_nexus.core.contracts import format_utc

KINDS = ("step_leased", "step_started", "step")
OVER = frozenset({"AWAITING_APPROVAL", "PREPARED", "HELD", "DENIED", "FAILED", "CANCELLED"})
RENEW_AFTER = timedelta(seconds=60)  # a worker that still waits for a free slot says so once a minute


@dataclass
class Lease:
    state: str = "free"
    attempt: int | None = None
    worker_id: str | None = None
    taken_at: datetime | None = None
    began: bool = False
    until: datetime | None = None
    lost: list[dict[str, Any]] = field(default_factory=list)  # in order; ``noticed_at`` None: when the run ended

    def _loss(self, noticed: datetime | None) -> dict[str, Any]:
        return {"attempt": self.attempt, "worker_id": self.worker_id, "began": self.began,
                "taken_at": format_utc(self.taken_at) if self.taken_at else None,
                "noticed_at": format_utc(noticed) if noticed else None}


def _time(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None


def lease(events: Iterable[Mapping[str, Any]], *, timeout_s: int, run_status: str, now: datetime | None = None) -> Lease:
    """The lease of one step from its rows, oldest first."""
    x = Lease()
    for e in events:
        said = e.get("payload") or {}
        n, at = int(said.get("attempt") or 1), _time(said.get("at") or e.get("created_at"))
        if e["kind"] == "step_leased":
            # a new attempt after an unfinished one, or anybody after a start without a result: that worker is gone.
            # The same or a lower number before a start: it was given back because no slot was free
            if x.state == "held" and (x.began or n > (x.attempt or 0)):
                x.lost.append(x._loss(at))
            x.state, x.attempt, x.worker_id, x.taken_at, x.began = "held", n, said.get("worker_id"), at, False
        elif e["kind"] == "step_started":
            if x.state == "held" and x.began:  # written before leases were kept
                x.lost.append(x._loss(at))
            if x.state == "held" and not x.began and x.attempt is not None and n < x.attempt:
                continue  # the worker that was given up on
            x.state, x.attempt, x.worker_id, x.taken_at, x.began = "held", n, said.get("worker_id"), at, True
        elif e["kind"] == "step" and (x.state != "held" or n == x.attempt):
            x.state, x.attempt = "ended", n
    if x.state == "held":
        x.until = x.taken_at + timedelta(seconds=timeout_s) if x.taken_at else None
        if run_status == "CANCELLED":
            x.state = "released"
        elif run_status in OVER:
            x.lost.append(x._loss(None))
            x.state = "lost"
        elif x.until is not None and (now or datetime.now(timezone.utc)) > x.until:
            x.state = "expired"
    return x


__all__ = ["KINDS", "Lease", "RENEW_AFTER", "lease"]
