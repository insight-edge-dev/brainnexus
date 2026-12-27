"""Migration 0087 (profile of a channel, evidence a person adds during a takeover; throwaway database): down, up again, both refusals."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0087_channel_profile"
WALL = "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname = '{}'"
KINDS = "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'piece_control_events_event_check'"
RULE = "SELECT rule FROM privacy_rules WHERE table_name = 'channel_profiles'"
CONTENT = "pr-00000000-0000-4000-8000-000000000087"


def _parent() -> str:
    """Whatever stands before it: the place in the chain may change while the parts of this release are put together."""
    file = Path(__file__).resolve().parents[3] / f"migrations/versions/{REV}.py"
    spec = importlib.util.spec_from_file_location(REV, file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.down_revision


def test_round_trip_and_refusals(settings, admin_engine):
    parent = _parent()
    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", parent)
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT to_regclass('channel_profiles')")).scalar() is None and c.execute(text(RULE)).scalar() is None
            assert "evidence_added" not in c.execute(text(KINDS)).scalar() and c.execute(text(WALL.format("privacy_rules"))).scalar()
        _alembic("upgrade", REV)
        with admin_engine.connect() as c:
            assert c.execute(text(WALL.format("channel_profiles"))).scalar() and c.execute(text(RULE)).scalar() == "ERASE"
            assert "evidence_added" in c.execute(text(KINDS)).scalar() and c.execute(text(WALL.format("privacy_rules"))).scalar()
        for row in ("INSERT INTO channel_profiles (tenant_id, brand_id, account_id, version, description, looks_after, recovery_owner, recovery_second,"
                    " written_by) VALUES ('t', 'b', 'a', 1, 'What the channel says', 'x', 'y', 'z', 'x')",
                    "INSERT INTO piece_control_events (tenant_id, brand_id, content_id, fence, event, actor) VALUES"
                    f" ('t', 'b', '{CONTENT}', 1, 'evidence_added', 'x')"):
            with admin_engine.begin() as c:
                c.execute(text("SET LOCAL session_replication_role = replica"))
                c.execute(text(row))
            with pytest.raises(DBAPIError, match="CHANNEL_PROFILES_PRESENT"):
                _alembic("downgrade", parent)
            drop_m44_rows(admin_engine)
        with admin_engine.connect() as c:
            assert c.execute(text(WALL.format("channel_profiles"))).scalar() and c.execute(text(WALL.format("piece_control_events"))).scalar()
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
