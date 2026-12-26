"""Migration 0071 (journeys, sources, conversions; throwaway database): down, up again, and the refusal while a record needs it."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, PARENT = "0071_conversions", "0071_conversions-1"
WALLS = ("SELECT count(*) FROM pg_class WHERE relrowsecurity AND relforcerowsecurity AND relname IN ('registry_entries',"
         " 'conversion_events', 'callback_accounts')")
ROW = ("INSERT INTO registry_entries (entry_id, tenant_id, brand_id, registry, subject_key, action, author_id, author_role, author_human,"
       " synthetic, entry_sha256) VALUES (:i, 't', 'b', 'journey', 'x', 'RECORD', 'a', 'brand_editor', true, false, :h)")


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)

    def walls():
        with admin_engine.connect() as c:
            return c.execute(text(WALLS)).scalar()

    def add():
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text(ROW), {"i": uuid.uuid4(), "h": "a" * 64})

    try:
        _alembic("downgrade", PARENT)
        assert walls() == 1
        with pytest.raises(DBAPIError):  # the older table knows no journey
            add()
        _alembic("upgrade", REV)
        assert walls() == 3
        add()
        with pytest.raises(DBAPIError, match="CONVERSIONS_PRESENT"):
            _alembic("downgrade", PARENT)
        assert walls() == 3
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
