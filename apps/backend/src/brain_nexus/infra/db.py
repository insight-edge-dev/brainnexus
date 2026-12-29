"""DB access with per-transaction RLS claims (PROTOTYPE).

Every unit of work runs in one transaction that first calls
``set_config('app.tenant_id', ..., true)`` / ``set_config('app.brand_id', ..., true)``
(``is_local=true`` == ``SET LOCAL``): the claim dies with the transaction, so a pooled
connection never leaks a previous tenant's scope.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Connection, create_engine, text
from sqlalchemy.pool import QueuePool
from sqlalchemy.util import queue  # its own ``Empty``, not the one of the standard library

from brain_nexus.core.access_scope import READING

CONNECT_TIMEOUT_S = 15  # the driver's own default is 130 s: a wrong port looked like a hanging program (D-55)
# Compiling a query took up to 5 s for reads that need 0.06 s (row security makes the estimates far too high): the content list
NO_JIT = "-c jit=off"


class ScopePool(QueuePool):
    """At most ``pool_size + max_overflow`` pieces of work at a time, as in ``QueuePool``. But whoever already holds a connection
    and needs another one never waits for it: it gets one beyond the limit. Otherwise ten pieces of work that hold one each
    and need a second one wait for each other until the time is over (seen with four clients ordering at the same moment).
    ``nested`` counts these second connections: a busy path should not need any."""

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self._mine = threading.local()  # .held: a list with how many connections this thread holds
        self._holder: dict[Any, list[int]] = {}  # connection record -> that list; it may be given back by another thread
        self.nested = 0

    def _do_get(self) -> Any:
        held = getattr(self._mine, "held", None)
        if held is None:
            held = self._mine.held = [0]
        record = self._beyond() if held[0] > 0 else super()._do_get()
        with self._overflow_lock:
            if record not in self._holder:  # ``QueuePool`` calls this method again from within itself
                held[0] += 1
                self._holder[record] = held
        return record

    def _beyond(self) -> Any:
        with self._overflow_lock:
            self.nested += 1
        try:
            return self._pool.get(False)
        except queue.Empty:
            pass
        with self._overflow_lock:
            self._overflow += 1
        try:
            return self._create_connection()
        except BaseException:
            self._dec_overflow()
            raise

    def _do_return_conn(self, record: Any) -> None:
        with self._overflow_lock:
            held = self._holder.pop(record, None)
            if held is not None:
                held[0] -= 1
        super()._do_return_conn(record)


class Database:
    def __init__(self, dsn: str):
        self.engine = create_engine(dsn, poolclass=ScopePool, pool_pre_ping=True, pool_size=5, max_overflow=5,
                                    connect_args={"connect_timeout": CONNECT_TIMEOUT_S, "options": NO_JIT})

    @contextmanager
    def scoped(self, tenant_id: str, brand_id: str | None = None) -> Iterator[Connection]:
        if not tenant_id:
            raise ValueError("tenant_id required for every transaction")
        with self.engine.begin() as conn:
            conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true), set_config('app.brand_id', :b, true)"),
                {"t": tenant_id, "b": brand_id or ""},
            )
            if (reading := READING.get()) is not None:  # Mission 45: a person with chosen brands reads only those
                conn.execute(text("SELECT set_config(k, v, true) FROM unnest(CAST(:k AS text[]), CAST(:v AS text[])) AS s(k, v)"),
                             {"k": list(reading.settings()), "v": list(reading.settings().values())})
            yield conn

    def dispose(self) -> None:
        self.engine.dispose()
