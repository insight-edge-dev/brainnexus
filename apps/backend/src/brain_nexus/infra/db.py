"""DB access with per-transaction RLS claims (PROTOTYPE).

Every unit of work runs in one transaction that first calls
``set_config('app.tenant_id', ..., true)`` / ``set_config('app.brand_id', ..., true)``
(``is_local=true`` == ``SET LOCAL``): the claim dies with the transaction, so a pooled
connection never leaks a previous tenant's scope.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, create_engine, text

from brain_nexus.core.access_scope import READING

CONNECT_TIMEOUT_S = 15  # the driver's own default is 130 s: a wrong port looked like a hanging program (D-55)
# Compiling a query took up to 5 s for reads that need 0.06 s (row security makes the estimates far too high): the content list
NO_JIT = "-c jit=off"


class Database:
    def __init__(self, dsn: str):
        self.engine = create_engine(dsn, pool_pre_ping=True, pool_size=5, max_overflow=5,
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
