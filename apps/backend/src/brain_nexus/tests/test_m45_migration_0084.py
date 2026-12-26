"""Migration 0084 (targets and limits per channel and format, meaning of figures; throwaway database): down, up again, both refusals."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, PARENT = "0084_channel_settings", "0073_edited_piece_credits"
WALL = "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname = '{}'"
KINDS = "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'registry_entries_registry_check'"


def test_round_trip_and_refusals(settings, admin_engine):
    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT to_regclass('channel_format_settings')")).scalar() is None
            assert "metric" not in c.execute(text(KINDS)).scalar() and c.execute(text(WALL.format("registry_entries"))).scalar()
        _alembic("upgrade", REV)
        with admin_engine.connect() as c:
            assert c.execute(text(WALL.format("channel_format_settings"))).scalar() and "metric" in c.execute(text(KINDS)).scalar()
        for row in ("INSERT INTO channel_format_settings (tenant_id, brand_id, account_id, format, version, level, per_day, reason, changed_by)"
                    " VALUES ('t', 'b', 'a', 'short_video', 1, 'main', 1, 'why', 'x')",
                    "INSERT INTO registry_entries (entry_id, tenant_id, brand_id, registry, subject_key, action, author_id, author_role,"
                    " author_human, synthetic, entry_sha256) VALUES (gen_random_uuid(), 't', 'b', 'metric', 'youtube:views', 'RECORD', 'x',"
                    " 'publisher', true, false, repeat('0', 64))"):
            with admin_engine.begin() as c:
                c.execute(text("SET LOCAL session_replication_role = replica"))
                c.execute(text(row))
            with pytest.raises(DBAPIError, match="CHANNEL_SETTINGS_PRESENT"):
                _alembic("downgrade", PARENT)
            drop_m44_rows(admin_engine)
        with admin_engine.connect() as c:
            assert c.execute(text(WALL.format("registry_entries"))).scalar() and c.execute(text(WALL.format("channel_format_settings"))).scalar()
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
