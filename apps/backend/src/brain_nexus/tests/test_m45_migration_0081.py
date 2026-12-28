"""Migration 0081 (creative references; throwaway database): down and up again."""

from __future__ import annotations

from sqlalchemy import text

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

HAS = "SELECT count(*) FROM pg_class WHERE relname IN ('creative_references', 'creative_reference_events', 'creative_ratings') AND relkind = 'r'"
RULES = "SELECT count(*) FROM privacy_rules WHERE rule = 'ERASE' AND table_name IN ('creative_references', 'creative_reference_events', 'creative_ratings')"
BOUND = "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname = 'privacy_rules'"


def test_round_trip(settings, admin_engine):
    drop_m44_rows(admin_engine)  # what other files of the same run left in later tables
    try:
        _alembic("downgrade", "0081_creative_references-1")
        with admin_engine.connect() as c:
            assert c.execute(text(HAS)).scalar() == 0
            assert c.execute(text(RULES)).scalar() == 0
        _alembic("upgrade", "0081_creative_references")
        with admin_engine.connect() as c:
            assert c.execute(text(HAS)).scalar() == 3
            assert c.execute(text(RULES)).scalar() == 3
            assert c.execute(text(BOUND)).scalar() is True  # the table's owner is bound again
    finally:
        bootstrap.migrate(settings)
