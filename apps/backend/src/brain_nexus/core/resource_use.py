"""Processor and memory the roles really used, per brand and client (Mission 45, TR07-01).

A role is no program of its own: several roles work one after another in the same worker. So each step is measured while it
runs, and the figure is kept with the record of that step:

* processor: the time the processor really worked on the step (waiting for a model or the database is not part of it);
* memory: what the whole worker held when the step ended. It is an upper limit for the role, never its own share.

A step without a figure is counted as "not measured" and never estimated: older steps, a stage of the production line (it
belongs to no single role), and films made by the separate media worker.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from sqlalchemy import text

from brain_nexus.core.clients import row

HOURS = (24, 168, 720)


def worker_memory_mb() -> float | None:
    """Memory this program holds now. None where the system does not tell it."""
    try:
        return round(int(Path("/proc/self/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1_048_576, 1)  # type: ignore[attr-defined]
    except (OSError, ValueError, IndexError, AttributeError):
        return None


class Meter:
    """Started and read by the thread that does the step."""

    def __init__(self) -> None:
        self._from = time.thread_time_ns()

    def read(self) -> dict[str, float | None]:
        return {"cpu_ms": round((time.thread_time_ns() - self._from) / 1e6, 1), "memory_mb": worker_memory_mb()}


USE = text(
    "SELECT x.brand_id, e.role_id, count(*) AS steps, count(*) FILTER (WHERE jsonb_typeof(e.payload #> '{use,cpu_ms}') = 'number') AS measured,"
    " (sum((e.payload #>> '{use,cpu_ms}')::numeric))::float8 AS cpu_ms, (max((e.payload #>> '{use,cpu_ms}')::numeric))::float8 AS most_cpu_ms,"
    " (max((e.payload #>> '{use,memory_mb}')::numeric))::float8 AS memory_mb"
    " FROM brain_execution_events e JOIN brain_executions x ON x.execution_id = e.execution_id AND x.tenant_id = e.tenant_id"
    " WHERE e.tenant_id = :t AND e.kind = 'step' AND e.created_at > now() - make_interval(hours => :h) AND (CAST(:b AS text) IS NULL OR x.brand_id = :b)"
    " GROUP BY 1, 2")


def _sum(rows: list[dict[str, Any]]) -> dict[str, Any]:
    some = [r for r in rows if r["measured"]]
    held = [r["memory_mb"] for r in some if r["memory_mb"] is not None]
    steps, measured = sum(r["steps"] for r in rows), sum(r["measured"] for r in rows)
    return {"steps": steps, "measured": measured, "not_measured": steps - measured,
            "cpu_ms": round(sum(r["cpu_ms"] for r in some), 1) if some else None,
            "most_cpu_ms": max((r["most_cpu_ms"] for r in some), default=None), "memory_mb": max(held, default=None)}


def view(db: Any, names: dict[str, str], tenant: str, brand: str, hours: int, *, whole_client: bool) -> dict[str, Any]:
    """``whole_client``: the reader may see every brand of the client, so the total of the client is counted too."""
    with db.scoped(tenant, brand) as conn:
        mine = [row(r) for r in conn.execute(USE, {"t": tenant, "b": brand, "h": hours}).mappings()]
    every = None
    if whole_client:
        with db.scoped(tenant) as conn:
            every = [row(r) for r in conn.execute(USE, {"t": tenant, "b": None, "h": hours}).mappings()]
    roles = [{"id": r["role_id"], "name": names[r["role_id"]], **_sum([r])} for r in mine if r["role_id"] in names]
    seen = {r["id"] for r in roles}
    return {"brand_id": brand, "hours": hours, "roles": sorted(roles, key=lambda r: (-(r["cpu_ms"] or 0), -r["steps"], r["name"])),
            "without_role": _sum([r for r in mine if r["role_id"] not in names]), "brand": _sum(mine),
            "client": None if every is None else {**_sum(every), "brands": len({r["brand_id"] for r in every})},
            "resting": sorted(n for i, n in names.items() if i not in seen)}


__all__ = ["HOURS", "Meter", "view", "worker_memory_mb"]
