"""Migration 0113 (looks of a person at a page; throwaway database): down, up again, and the refusal while one is recorded."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m45_migration_0086 import ENTRY

REV = "0113_page_looks"
WALL = "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname = 'registry_entries'"
RULE = "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'registry_entries_registry_check'"


def test_round_trip_and_refusal(settings, admin_engine):
    def add(kind):
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text(ENTRY.format(kind)))

    def one(sql):
        with admin_engine.connect() as c:
            return c.execute(text(sql)).scalar()

    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", REV)  # the rule as this step leaves it
        up = one(RULE)
        add("page_look")
        with pytest.raises(DBAPIError, match="PAGE_LOOKS_PRESENT"):
            _alembic("downgrade", f"{REV}-1")
        assert one(WALL) and one(RULE) == up  # nothing changed by the refusal
        drop_m44_rows(admin_engine)
        _alembic("downgrade", f"{REV}-1")
        assert one(WALL) and one(RULE) == up.replace(", 'page_look'::text", "")
        with pytest.raises(DBAPIError):
            add("page_look")
        add("platform_rules")  # the older kinds stay
        _alembic("upgrade", REV)
        assert one(RULE) == up
        add("page_look")
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
