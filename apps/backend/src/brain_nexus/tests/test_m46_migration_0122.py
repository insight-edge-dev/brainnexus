"""Migration 0122 (a run that waits for a person keeps its trail; throwaway database): down gives the rule of 0119 back, up again sets it."""

from __future__ import annotations

from sqlalchemy import text

from brain_nexus.infra import bootstrap
from brain_nexus.tests import test_m45_migration_0087 as before
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0122_undecided_runs"
NOW = ("SELECT position('event_keeping_undecided' IN pg_get_functiondef('event_keeping_clear(integer)'::regprocedure)) > 0,"
       " EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'event_keeping_undecided'), p.prosecdef, p.proowner, p.proacl::text FROM pg_proc p"
       " WHERE p.proname = 'event_keeping_clear'")


def test_round_trip(settings, admin_engine, monkeypatch):
    monkeypatch.setattr(before, "REV", REV)

    def state():
        with admin_engine.connect() as c:
            return tuple(c.execute(text(NOW)).one())

    drop_m44_rows(admin_engine)
    try:
        first = state()
        assert first[:3] == (True, True, True)
        _alembic("downgrade", before._parent())
        assert state() == (False, False, *first[2:])
        _alembic("upgrade", REV)
        assert state() == first
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
