"""Migration 0080 (sources, guides, notes about competitors; throwaway database): down, up again, and both refusals."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, PARENT = "0080_sources_and_competitors", "0079_knowledge_feed"
COLUMNS = ("SELECT count(*) FROM information_schema.columns WHERE (table_name IN ('knowledge_entries', 'client_intelligence_items',"
           " 'shared_knowledge_items') AND column_name = 'purpose') OR (table_name = 'knowledge_sources' AND column_name IN"
           " ('trust', 'fresh_for_days'))")
WALL = "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname = '{}'"


def test_round_trip_and_refusals(settings, admin_engine):
    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text(COLUMNS)).scalar() == 0 and c.execute(text("SELECT to_regclass('competitor_notes')")).scalar() is None
            assert c.execute(text(WALL.format("knowledge_entries"))).scalar()
        _alembic("upgrade", REV)
        with admin_engine.connect() as c:
            assert c.execute(text(COLUMNS)).scalar() == 5 and c.execute(text(WALL.format("competitor_notes"))).scalar()
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO knowledge_entries (tenant_id, level, kind, title, owner, permission_basis, created_by, purpose) VALUES"
                           " ('t', 'client', 'text', 'x', 'x', 'licensed', 'x', 'guide')"))
        with pytest.raises(DBAPIError, match="COMPETITOR_NOTES_PRESENT"):
            _alembic("downgrade", PARENT)
        drop_m44_rows(admin_engine)
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO competitor_notes (tenant_id, brand_id, competitor_id, kind, aspect, body, evidence_url, observed_on,"
                           " created_by) VALUES ('t', 'b', gen_random_uuid(), 'observed', 'hooks', 'xxx', 'https://x.example', '2026-01-01', 'x')"))
        with pytest.raises(DBAPIError, match="COMPETITOR_NOTES_PRESENT"):
            _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text(WALL.format("competitor_notes"))).scalar()
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
