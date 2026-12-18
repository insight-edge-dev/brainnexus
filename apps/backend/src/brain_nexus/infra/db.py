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


class Database:
    def __init__(self, dsn: str):
        self.engine = create_engine(dsn, pool_pre_ping=True, pool_size=5, max_overflow=5)

    @contextmanager
    def scoped(self, tenant_id: str, brand_id: str | None = None) -> Iterator[Connection]:
        if not tenant_id:
            raise ValueError("tenant_id required for every transaction")
        with self.engine.begin() as conn:
            conn.execute(
                text("SELECT set_config('app.tenant_id', :t, true), set_config('app.brand_id', :b, true)"),
                {"t": tenant_id, "b": brand_id or ""},
            )
            yield conn

    def dispose(self) -> None:
        self.engine.dispose()
