"""Mission 47: work that holds a connection and needs another one never waits for itself (``infra.db.ScopePool``)."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text
from sqlalchemy.exc import TimeoutError as PoolTimeout

from brain_nexus.infra.db import Database

LIMIT = 10


@pytest.fixture
def own(db, settings):
    d = Database(settings.app_dsn())
    d.engine.pool._timeout = 2.0
    yield d
    d.dispose()


def test_ten_pieces_of_work_that_each_need_a_second_connection_all_finish(own):
    together = threading.Barrier(LIMIT, timeout=20)

    def work(n: int) -> int:
        with own.scoped(f"t-{n}") as a:
            together.wait()  # every regular connection is taken now
            with own.scoped(f"u-{n}") as b:
                assert b.execute(text("SELECT current_setting('app.tenant_id')")).scalar_one() == f"u-{n}"
            return int(a.execute(text("SELECT current_setting('app.tenant_id') = :t"), {"t": f"t-{n}"}).scalar_one())

    with ThreadPoolExecutor(LIMIT) as pool:
        assert sum(pool.map(work, range(LIMIT))) == LIMIT
    p = own.engine.pool
    assert p.nested == LIMIT and p.checkedout() == 0 and not p._holder and p.overflow() <= 0


def test_new_work_still_waits_when_all_connections_are_taken(own):
    """The limit protects the database: only a second connection of the same work goes beyond it."""
    ready, end = threading.Barrier(LIMIT + 1, timeout=20), threading.Event()

    def hold(n: int) -> None:
        with own.scoped("t"):
            ready.wait()
            end.wait(20)

    with ThreadPoolExecutor(LIMIT) as pool:
        jobs = [pool.submit(hold, n) for n in range(LIMIT)]
        ready.wait()
        try:
            with pytest.raises(PoolTimeout), own.scoped("t"):
                pass
        finally:
            end.set()
        [j.result() for j in jobs]
    with own.scoped("t") as conn:  # nothing is lost afterwards
        assert conn.execute(text("SELECT 1")).scalar_one() == 1
    assert own.engine.pool.nested == 0 and own.engine.pool.checkedout() == 0


def test_a_connection_given_back_by_another_thread_or_lost_is_not_counted_any_more(own):
    p = own.engine.pool
    conn = own.engine.connect()
    t = threading.Thread(target=conn.close)
    t.start()
    t.join(20)
    with own.engine.connect() as conn:
        conn.invalidate()
    with own.scoped("t"):
        pass
    assert p.nested == 0 and p.checkedout() == 0 and not p._holder
