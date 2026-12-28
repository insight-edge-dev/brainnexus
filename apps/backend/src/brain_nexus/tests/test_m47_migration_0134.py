"""Migration 0134 (which platform is open; throwaway database): it opens and closes nothing, down and up give the same table with the walls between
clients, and a recorded switch is never dropped."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.clients import operator_tenant
from brain_nexus.infra import bootstrap
from brain_nexus.tests import test_m45_migration_0087 as before
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0134_platform_switches"
SHAPE = """SELECT (SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = to_regclass('platform_switches')),
                  (SELECT string_agg(policyname, ',' ORDER BY policyname) FROM pg_policies WHERE tablename = 'platform_switches'),
                  (SELECT count(*) FROM pg_trigger WHERE tgrelid = to_regclass('platform_switches') AND NOT tgisinternal),
                  (SELECT rule FROM privacy_rules WHERE table_name = 'platform_switches')"""
THERE = (True, "platform_switches_everyone,platform_switches_insert,platform_switches_read", 2, "KEEP")


def test_round_trip_and_a_kept_switch(settings, admin_engine, monkeypatch):
    monkeypatch.setattr(before, "REV", REV)
    parent = before._parent()

    def shape():
        with admin_engine.connect() as c:
            return tuple(c.execute(text(SHAPE)).one())

    drop_m44_rows(admin_engine)
    try:
        assert shape() == THERE
        _alembic("downgrade", parent)
        assert shape() == (None, None, 0, None)
        _alembic("upgrade", REV)
        with admin_engine.begin() as c:
            assert c.execute(text("SELECT count(*) FROM platform_switches")).scalar() == 0
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO platform_switches (tenant_id, level, platform, version, open, reason, set_by) VALUES"
                           " (:t, 'installation', 'youtube', 1, false, 'closed in a test', 'x')"), {"t": operator_tenant()})
        with pytest.raises(DBAPIError, match="PLATFORM_SWITCHES_PRESENT"):
            _alembic("downgrade", parent)
        assert shape() == THERE  # a refused downgrade changes nothing
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
