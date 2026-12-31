"""Memory, disk, waiting work, workers, and automations that should have run (Mission 45, T28 and T09; sandbox, pre-T00).

Each value comes from its source: the operating system, the tables of runs and schedules, Temporal's list of workers. A value
nobody could read is stored as unknown. Zero waiting runs, counted, is zero and good.
"""

from __future__ import annotations

import os
import shutil
import socket
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.clients import ClientError, ClientStore, operator_tenant
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import measure as ME

SOURCE, MISSED = "capacity", "missed_run"
LIMITS = {"memory_used": (80.0, 90.0), "disk_used": (75.0, 90.0), "waiting_oldest": (15.0, 60.0)}
SUSTAINED = 3  # a full memory for one moment is no alert
DISK_SOON_DAYS = 7.0
GRACE = timedelta(minutes=10)
LOOK_BACK = timedelta(hours=24)


def memory_used() -> float | None:
    """Percent of the memory of this machine in use (Linux: what programs can no longer get; Windows: the system's own value)."""
    try:
        if os.name == "nt":
            import ctypes

            class S(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (n, ctypes.c_ulonglong) for n in ("tp", "ap", "tpf", "apf", "tv", "av", "aev")]

            s = S()
            s.length = ctypes.sizeof(S)
            return float(s.load) if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else None
        v = {k: int(x.split()[0]) for k, x in (ln.split(":", 1) for ln in Path("/proc/meminfo").read_text().splitlines() if ":" in ln)}
        return round(100.0 * (1 - v["MemAvailable"] / v["MemTotal"]), 1)
    except (OSError, KeyError, ValueError, ZeroDivisionError, AttributeError):
        return None


def disk_used(path: str) -> float | None:
    try:
        u = shutil.disk_usage(path)
        return round(100.0 * (u.total - u.free) / u.total, 1)
    except (OSError, ZeroDivisionError):
        return None


def days_to_full(points: list[tuple[datetime, float]]) -> float | None:
    """A straight line through the measured percent of a disk. ``None``: too few measurements, or it does not grow."""
    if len(points) < 12 or (points[-1][0] - points[0][0]) < timedelta(hours=24):
        return None
    t0 = points[0][0]
    xs = [(t - t0).total_seconds() / 86400 for t, _ in points]
    ys = [v for _, v in points]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / (sum((x - mx) ** 2 for x in xs) or 1.0)
    return round(max(0.0, (100.0 - ys[-1]) / slope), 1) if slope > 0.05 else None


def level(measure: str, values: list[float]) -> str:
    """The state of the newest value, when the last ``SUSTAINED`` agree that it is at least that bad."""
    warn, crit = LIMITS[measure]
    last = values[-SUSTAINED:]
    if len(last) == SUSTAINED and min(last) > crit:
        return "critical"
    return "warning" if len(last) == SUSTAINED and min(last) > warn else "ok"


def load(conn: Connection) -> list[dict[str, Any]]:
    """Running and waiting automated work of everybody, as counts per priority."""
    have = {int(r["priority"]): dict(r) for r in conn.execute(text("SELECT * FROM automation_load()")).mappings()}
    return [{"priority": n, "running": int(have[n]["running"]) if n in have else 0, "waiting": int(have[n]["waiting"]) if n in have else 0,
             "oldest_waiting_s": have[n]["oldest_waiting_s"] if n in have else None} for n in range(4)]


class Capacity:
    def __init__(self, db: Any, settings: Any, *, memory: Callable[[], float | None] = memory_used,
                 disk: Callable[[str], float | None] = disk_used, workers: Callable[[], tuple[str, bool | None]] | None = None,
                 disk_path: str | None = None, queues: Callable[[], dict[str, float | None] | None] | None = None):
        self.db, self.store = db, ClientStore(db, settings)
        self._memory, self._disk, self._workers = memory, disk, workers
        self._queues = queues if queues is not None or workers is None else (lambda: None)  # a stand-in for the workers never asks Temporal
        self.path = disk_path or str(Path(__file__).resolve().anchor)

    def check(self, now: datetime | None = None) -> int:
        at, op, host = now or datetime.now(timezone.utc), operator_tenant(), socket.gethostname()
        if self._workers is None:
            from brain_nexus.workflows.worker_heartbeat import HeartbeatProbe, queue_ages

            self._workers, self._queues = HeartbeatProbe().read, self._queues or queue_ages
        mem, disk = self._memory(), self._disk(self.path)
        words, alive = self._workers()  # asked before a transaction is open
        ages = self._queues() if self._queues else None
        self.store.ensure_operator()
        found: list[AL.Finding] = []
        keep: list[str] = []
        with self.db.scoped(op) as conn:
            for m, v, name in (("memory_used", mem, "memory"), ("disk_used", disk, "disk")):
                fp = f"capacity:{m}:{host}"
                if v is None:
                    ME.store(conn, op, m, host, None, "percent", "unknown", "operating system", at)
                    keep += [fp, f"{fp}:soon"]
                    continue
                past = ME.history(conn, op, m, host, 24 * 7 if m == "disk_used" else 2, at)
                st = level(m, [x for _, x in past] + [v])
                full = days_to_full([*past, (at, v)]) if m == "disk_used" else None
                ME.store(conn, op, m, host, v, "percent", st, "operating system", at, **({"full_in_days": full} if full else {}))
                if st != "ok":
                    found.append(AL.Finding(SOURCE, f"capacity.{m}", fp, st, f"The {name} of the server is {v:.0f} % full",
                                            f"Measured on {host} {SUSTAINED} times in a row.", "Stop work that can wait, or give the"
                                            " server more room.", "/platform/guardian/capacity", "host", host))
                if full is not None and full <= DISK_SOON_DAYS and st != "critical":
                    found.append(AL.Finding(SOURCE, "capacity.disk_soon", f"{fp}:soon", "warning",
                                            f"The disk of the server is full in about {full:g} day(s)", "If it keeps growing as in the"
                                            " last days.", "Look at what grows, before work stops.", "/platform/guardian/capacity",
                                            "host", host))
            q = load(conn)
            waits = max((x["oldest_waiting_s"] or 0.0) for x in q[:3]) / 60  # work that can wait may wait
            ME.store(conn, op, "waiting", "automation", sum(x["waiting"] for x in q), "runs", "ok", "table of runs", at, by_priority=q)
            ME.store(conn, op, "running", "automation", sum(x["running"] for x in q), "runs", "ok", "table of runs", at)
            st = "critical" if waits > LIMITS["waiting_oldest"][1] else "warning" if waits > LIMITS["waiting_oldest"][0] else "ok"
            ME.store(conn, op, "waiting_oldest", "automation", round(waits, 1), "minutes", st, "table of runs", at)
            if st != "ok":
                found.append(AL.Finding(SOURCE, "capacity.waiting", "capacity:waiting", st,
                                        f"Work has been waiting for {waits:.0f} minutes", f"{sum(x['waiting'] for x in q)} run(s) wait.",
                                        "Look at the queue: who uses the places, and do the workers run?", "/platform/guardian/queue"))
            for role, s in (ages or {}).items():  # Mission 48: an order nobody takes, also where no table of ours counts it
                fp, m = f"capacity:queue:{role}", None if s is None else round(s / 60, 1)
                st = "critical" if (m or 0) > LIMITS["waiting_oldest"][1] else "warning" if (m or 0) > LIMITS["waiting_oldest"][0] else "ok"
                ME.store(conn, op, "queue_age", role, m, "minutes", st, "Temporal's queue", at)
                if m is None:
                    keep.append(fp)
                elif st != "ok":
                    found.append(AL.Finding(SOURCE, "capacity.queue", fp, st, f"An order has been waiting for the {role} worker for {m:.0f} minutes",
                                            "It is not lost. Nobody has taken it.", "Look whether this worker runs, and how much waits before it.",
                                            "/platform/guardian/capacity", "queue", role))
            if ages is None:
                keep += [r[0] for r in conn.execute(text("SELECT fingerprint FROM guardian_alerts WHERE tenant_id=:t AND source=:s AND state='open' AND"
                                                         " fingerprint LIKE 'capacity:queue:%'"), {"t": op, "s": SOURCE})]
            ME.store(conn, op, "workers", "all", None if alive is None else float(alive), "alive", "ok" if alive else "critical",
                     "Temporal's list of workers", at, text=words)
            if alive is None:
                keep.append("capacity:workers")
            elif not alive:
                found.append(AL.Finding(SOURCE, "capacity.workers", "capacity:workers", "critical",
                                        "A worker does not run", words, "Start the worker again. Its work waits and is not lost.",
                                        "/platform/guardian/capacity"))
            AL.settle(conn, op, SOURCE, found, keep=keep)
        return len(found)

    # ---- automations that should have run -------------------------------------------------------------------------
    def missed(self, tenant: str, now: datetime | None = None) -> list[dict[str, Any]]:
        """Active schedules with a time that passed and left no record, or whose newest record says it came too late."""
        from brain_nexus.workflows.automation.schedule import slots_between

        at, out = now or datetime.now(timezone.utc), []
        with self.db.scoped(tenant) as conn:
            try:
                ClientStore.require_executable(conn, tenant)
            except ClientError:
                return []  # a client whose work is stopped on purpose misses nothing
            for s in conn.execute(text(
                    "SELECT s.*, a.name FROM automation_schedules s JOIN automations a ON a.automation_id = s.automation_id AND"
                    " a.tenant_id = s.tenant_id JOIN brands b ON b.brand_id = s.brand_id AND b.tenant_id = s.tenant_id WHERE"
                    " s.tenant_id=:t AND s.status='active' AND a.status='active' AND b.status='active'"), {"t": tenant}).mappings().all():
                fires = {r["slot"]: r for r in conn.execute(text(
                    "SELECT slot, outcome, reason FROM automation_schedule_fires WHERE tenant_id=:t AND schedule_id=:s AND slot > :f"
                    " ORDER BY slot"), {"t": tenant, "s": s["schedule_id"], "f": at - LOOK_BACK}).mappings()}
                start = max(at - LOOK_BACK, s["updated_at"], s["created_at"])
                try:
                    due = slots_between(s["kind"], s["spec"], s["timezone"], start, at - GRACE)
                except (KeyError, ValueError, TypeError):
                    continue
                lost = [x for x in due if x not in fires]
                last = fires[max(fires)] if fires else None
                late = last is not None and last["outcome"] == "skipped" and last["reason"] == "MISSED_SLOT"
                if lost or late:
                    out.append({"schedule_id": str(s["schedule_id"]), "automation_id": str(s["automation_id"]), "name": s["name"],
                                "brand_id": s["brand_id"], "count": len(lost) or 1,
                                "last_due_at": (lost[-1] if lost else max(fires)).isoformat(),
                                "why": "no_record" if lost else "too_late"})
        return out

    def check_missed(self, tenant: str, now: datetime | None = None) -> int:
        found = [AL.Finding(MISSED, "missed_run.schedule", f"missed:{m['schedule_id']}", "critical" if m["count"] > 1 else "warning",
                            f"\"{m['name'][:120]}\" should have run and did not",
                            f"{m['count']} time(s) in the last day, last at {m['last_due_at'][:16].replace('T', ' ')} UTC. "
                            + ("There is no record of a start." if m["why"] == "no_record" else "It was started too late and skipped."),
                            "Look whether the workers run, then start it by hand if it is still wanted.", "/automations",
                            "schedule", m["schedule_id"], m["brand_id"]) for m in self.missed(tenant, now)]
        with self.db.scoped(tenant) as conn:
            AL.settle(conn, tenant, MISSED, found, how="the automation ran again, or its schedule was changed")
        return len(found)



__all__ = ["Capacity", "days_to_full", "level", "load", "memory_used"]
