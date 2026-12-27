"""Migration 0114 (promise, rhythm, series and who is behind a channel; throwaway database): down, up again, the refusal, and what the table
refuses by itself."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests import test_m45_migration_0087 as before
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0114_channel_promise"
COLUMNS = "SELECT array_agg(attname::text ORDER BY attname) FROM pg_attribute WHERE attrelid='channel_profiles'::regclass AND attname IN ('promise', 'rhythm', 'series', 'behind_it') AND NOT attisdropped"
ROW = ("INSERT INTO channel_profiles (tenant_id, brand_id, account_id, version, description, looks_after, recovery_owner, recovery_second, written_by{0})"
       " VALUES ('t', 'b', 'a', 1, 'What the channel says', 'x', 'y', 'z', 'x'{1})")


def _put(admin_engine, column: str = "", value: str = "") -> None:
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(ROW.format(f", {column}" if column else "", f", {value}" if column else "")))


def test_round_trip_and_refusals(settings, admin_engine, monkeypatch):
    monkeypatch.setattr(before, "REV", REV)
    parent = before._parent()
    drop_m44_rows(admin_engine)
    try:
        _put(admin_engine)
        _alembic("downgrade", parent)  # a version without the new parts does not stand in the way
        with admin_engine.connect() as c:
            assert c.execute(text(COLUMNS)).scalar() is None and c.execute(text(before.WALL.format("channel_profiles"))).scalar()
        _alembic("upgrade", REV)
        with admin_engine.connect() as c:
            assert c.execute(text(COLUMNS)).scalar() == ["behind_it", "promise", "rhythm", "series"]
            assert tuple(c.execute(text("SELECT promise, rhythm, series, behind_it FROM channel_profiles")).one()) == (None, None, [], None)
        for column, good, bad in (("promise", "'Short lessons about money'", "'short'"), ("rhythm", "'every Monday'", "'  '"),
                                  ("series", "ARRAY['Money on Monday']", "ARRAY['']"), ("behind_it", "'Run by the example team'", "''")):
            drop_m44_rows(admin_engine)
            with pytest.raises(DBAPIError):
                _put(admin_engine, column, bad)
            _put(admin_engine, column, good)
            with pytest.raises(DBAPIError, match="CHANNEL_PROMISES_PRESENT"):
                _alembic("downgrade", parent)
        with admin_engine.connect() as c:
            assert c.execute(text(before.WALL.format("channel_profiles"))).scalar()
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
