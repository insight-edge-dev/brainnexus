"""Migration 0105 (playlists; throwaway database): down, up again, and the refusal while a playlist is recorded."""

from __future__ import annotations

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0105_playlists"
CHECK = "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'registry_entries_registry_check'"
ROW = ("INSERT INTO registry_entries (entry_id, tenant_id, brand_id, registry, subject_key, action, value, author_id, author_role,"
       " author_human, synthetic, entry_sha256) VALUES"
       " (gen_random_uuid(), 't-0105', 'b-0105', 'playlist', 'm45-0105', 'RECORD', '{}', 'x', 'publisher', true, false, repeat('a', 64))")


def test_round_trip_and_the_refusal_while_a_playlist_exists(settings, admin_engine):
    cfg = Config(str(bootstrap.BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(bootstrap.BACKEND_ROOT / "migrations"))
    parent = ScriptDirectory.from_config(cfg).get_revision(REV).down_revision

    def put(sql: str) -> None:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text(sql))

    def one(sql: str):
        with admin_engine.connect() as c:
            return c.execute(text(sql)).scalar()

    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", REV)  # later revisions add registries of their own
        before = one(CHECK)
        _alembic("downgrade", parent)
        old = one(CHECK)
        assert "'playlist'" in before and "'playlist'" not in old and "'origin'" in old
        with pytest.raises(DBAPIError):
            put(ROW)
        _alembic("upgrade", REV)
        assert one(CHECK) == before and one("SELECT relforcerowsecurity FROM pg_class WHERE relname='registry_entries'")
        put(ROW)
        with pytest.raises(DBAPIError, match="PLAYLISTS_PRESENT"):
            _alembic("downgrade", parent)
        assert one("SELECT relforcerowsecurity FROM pg_class WHERE relname='registry_entries'")  # the refusal leaves the wall up
    finally:
        put("DELETE FROM registry_entries WHERE brand_id = 'b-0105'")
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
