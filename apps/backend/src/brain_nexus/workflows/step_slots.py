"""How many Central Brain steps of one client may run at the same time (Mission 44; beyond RC4; sandbox, pre-T00).

Steps of one run now start as soon as what they read exists (``agents.central_brain.step_dependencies``). A run is
bounded by ``BN_BRAIN_MAX_PARALLEL_STEPS``; this module bounds the client over all its runs and all worker processes
with ``BN_BRAIN_MAX_CLIENT_STEPS``, so one client can never take every slot of the workers.

A slot is a PostgreSQL session advisory lock on a connection of its own (never one of the application pool, which the
step itself needs). It is released when the step ends, and by the server when the worker dies: no lease to expire, no
row to clean up. Without a free slot nothing waits inside an activity: the step answers ``BUSY`` and the workflow tries
again after a durable timer, without using up one of the step's attempts.
"""

from __future__ import annotations

import os
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

NAMESPACE = 0x424E5354  # "BNST": the first key of the two-key advisory lock; steps of Central Brain runs
RUNS = 0x424E5352  # "BNSR": one process per production run
STAGES = 0x424E5347  # "BNSG": stages of production runs (a pool of their own: a stage may wait for brain steps)


def _bounded(get: Callable[[str], str | None], key: str, default: int, hi: int) -> int:
    try:
        v = int((get(key) or "").strip() or default)
    except ValueError:
        return default
    return min(hi, max(1, v))


def max_parallel(get: Callable[[str], str | None] = os.environ.get) -> int:
    """Steps of one run at the same time (1..8, default 3; 1 = one after another)."""
    return _bounded(get, "BN_BRAIN_MAX_PARALLEL_STEPS", 3, 8)


def client_limit(get: Callable[[str], str | None] = os.environ.get) -> int:
    """Steps of one client at the same time, over all its runs (1..64, default 6)."""
    return _bounded(get, "BN_BRAIN_MAX_CLIENT_STEPS", 6, 64)


class StepSlots:
    def __init__(self, dsn: Any, limit: int | None = None, namespace: int = NAMESPACE):
        self._limit, self._ns = limit, namespace
        self._engine = create_engine(dsn, poolclass=NullPool, isolation_level="AUTOCOMMIT")

    @property
    def limit(self) -> int:
        return self._limit if self._limit is not None else client_limit()

    @contextmanager
    def acquire(self, tenant_id: str) -> Iterator[bool]:
        """True while one of the client's slots is held; False when all are taken."""
        base = zlib.crc32(tenant_id.encode("utf-8")) & 0x3FFFFFC0  # room for 64 slots; stays a positive int4
        with self._engine.connect() as conn:
            got = next((n for n in range(self.limit) if conn.execute(
                text("SELECT pg_try_advisory_lock(:ns, :k)"), {"ns": self._ns, "k": base + n}).scalar()), None)
            try:
                yield got is not None
            finally:
                if got is not None:
                    conn.execute(text("SELECT pg_advisory_unlock(:ns, :k)"), {"ns": self._ns, "k": base + got})



@contextmanager
def exclusive(dsn: Any, key: str) -> Iterator[bool]:
    """True while this process alone works on ``key`` (a production run); False when another process does. Released by the
    server when the process dies."""
    engine = create_engine(dsn, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    k = zlib.crc32(key.encode("utf-8")) & 0x7FFFFFFF
    with engine.connect() as conn:
        got = bool(conn.execute(text("SELECT pg_try_advisory_lock(:ns, :k)"), {"ns": RUNS, "k": k}).scalar())
        try:
            yield got
        finally:
            if got:
                conn.execute(text("SELECT pg_advisory_unlock(:ns, :k)"), {"ns": RUNS, "k": k})


__all__ = ["StepSlots", "client_limit", "exclusive", "max_parallel"]
