"""Migration 0055 (Avatar & Voice Studio; throwaway database): down, up again, and the refusal while a record exists."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m43_provider_selection import drop_selections

PREV, TN = "0054_learning_and_limits", "tenant-m44-0055"
TABLES = ("provider_people", "provider_people_syncs", "provider_catalogue_switch", "studio_collections", "studio_collection_items",
          "studio_collection_clients", "studio_favourites", "studio_rights", "studio_selections")


def shape(engine) -> list:
    with engine.connect() as c:
        return [tuple(r) for r in c.execute(text(
            "SELECT 'index', indexdef FROM pg_indexes WHERE tablename IN ('provider_selection_rules','client_provider_choices')"
            " UNION ALL SELECT table_name, column_name FROM information_schema.columns WHERE table_name IN"
            " ('provider_selection_rules','client_provider_choices') ORDER BY 1, 2"))]


def test_round_trip_and_refusal(settings, admin_engine):
    drop_selections(admin_engine)
    drop_m44_rows(admin_engine)
    up = shape(admin_engine)
    try:
        _alembic("downgrade", PREV)
        down = shape(admin_engine)
        assert ("provider_selection_rules", "account_id") not in down and ("provider_selection_rules", "account_id") in up
        with admin_engine.connect() as c:
            assert not [t for t in TABLES if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar()]
        _alembic("upgrade", "0055_avatar_voice_studio")
        assert shape(admin_engine) == up
        with admin_engine.connect() as c:
            for t in TABLES:
                assert c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname=:t"), {"t": t}).scalar(), t
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO tenants VALUES (:t, 'Tenant 0055') ON CONFLICT DO NOTHING"), {"t": TN})
            c.execute(text("INSERT INTO studio_collections (collection_id, tenant_id, name, updated_by) VALUES"
                           " (CAST(:i AS uuid), :t, 'Kept', 'olga')"), {"i": str(uuid.uuid4()), "t": TN})
        with pytest.raises(DBAPIError, match="STUDIO_RECORDS_PRESENT"):
            _alembic("downgrade", PREV)
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM studio_collections WHERE name='Kept'")).scalar() == 1
            assert c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE relname='studio_collections'")).scalar()
    finally:
        drop_m44_rows(admin_engine)
        _alembic("upgrade", "head")
