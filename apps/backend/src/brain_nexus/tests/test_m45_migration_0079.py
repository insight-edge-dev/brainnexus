"""Migration 0079 (the library; throwaway database): down, up again, and the refusal while the library holds something."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, PARENT = "0079_knowledge_feed", "0072_claims_and_withdrawals"
TABLES = "('knowledge_entries', 'knowledge_entry_versions', 'knowledge_feed_jobs', 'knowledge_tries')"
COUNT = f"SELECT count(*) FROM pg_class WHERE relkind='r' AND relname IN {TABLES}"
RLS = ("SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class WHERE relname IN"
       " ('client_intelligence_items', 'shared_knowledge_items', 'knowledge_chunks', 'knowledge_references')")


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text(COUNT)).scalar() == 0 and c.execute(text(RLS)).scalar()
            assert "brand_id" not in str(c.execute(text("SELECT string_agg(column_name, ',') FROM information_schema.columns WHERE table_name ="
                                                        " 'client_intelligence_items'")).scalar())
        _alembic("upgrade", REV)
        with admin_engine.connect() as c:
            assert c.execute(text(COUNT)).scalar() == 4 and c.execute(text(RLS)).scalar()
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO knowledge_entries (tenant_id, level, kind, title, owner, permission_basis, created_by) VALUES"
                           " ('t', 'client', 'text', 'x', 'x', 'licensed', 'x')"))
        with pytest.raises(DBAPIError, match="KNOWLEDGE_ENTRIES_PRESENT"):
            _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE relname='knowledge_entries'")).scalar()
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
