"""Migration 0092 (next step of a piece, where a channel was found, the audience; throwaway database): down, up again, and the refusal while one is recorded."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m45_migration_0086 import ENTRY

REV = "0092_publishing_rows"
WALL = "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname = 'registry_entries'"


def test_round_trip_and_both_refusals(settings, admin_engine):
    def add(kind):
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text(ENTRY.format(kind)))

    def walls():
        with admin_engine.connect() as c:
            return c.execute(text(WALL)).scalar()

    drop_m44_rows(admin_engine)
    try:
        for kind in ("next_step", "discovery", "audience", "origin"):
            add(kind)
            with pytest.raises(DBAPIError, match="PUBLISHING_ROWS_PRESENT"):
                _alembic("downgrade", f"{REV}-1")
            assert walls()
            drop_m44_rows(admin_engine)
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT rule FROM privacy_rules WHERE table_name='youtube_video_viewing'")).scalar() == "ERASE"
        _alembic("downgrade", f"{REV}-1")
        assert walls()
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT to_regclass('youtube_video_viewing')")).scalar() is None
            assert c.execute(text("SELECT count(*) FROM privacy_rules WHERE table_name='youtube_video_viewing'")).scalar() == 0
            assert c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE relname='privacy_rules'")).scalar()
        with pytest.raises(DBAPIError):
            add("next_step")
        _alembic("upgrade", REV)
        add("next_step")
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
