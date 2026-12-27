"""Migration 0120 (the update of a day is a post of its own; throwaway database): down, up again, the refusal, and which rows may have no source."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from brain_nexus.infra import bootstrap
from brain_nexus.tests import test_m45_migration_0087 as before
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0120_day_digest"
RULE = "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'native_versions_source'"
ROW = ("INSERT INTO native_versions (native_id, revision, tenant_id, brand_id, content_id, content_version, platform, format, body, body_sha256, profile_ref, created_by)"
       " VALUES ('00000000-0000-4000-8000-0000000000ab', 1, 't', 'b', 'nv-00000000-0000-4000-8000-0000000000ab', 1, 'whatsapp', :f, '{}', :h, 'platform', 'x')")


def _put(admin_engine, fmt: str) -> None:
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(ROW), {"f": fmt, "h": "a" * 64})


def test_round_trip_and_refusal(settings, admin_engine, monkeypatch):
    monkeypatch.setattr(before, "REV", REV)
    parent = before._parent()
    drop_m44_rows(admin_engine)
    try:
        _put(admin_engine, "roundup")
        _alembic("downgrade", parent)  # an overview of a week does not stand in the way
        with admin_engine.connect() as c:
            assert "digest" not in c.execute(text(RULE)).scalar() and c.execute(text(before.WALL.format("native_versions"))).scalar()
        drop_m44_rows(admin_engine)
        with pytest.raises(IntegrityError, match="native_versions_source"):
            _put(admin_engine, "digest")
        _alembic("upgrade", REV)
        with pytest.raises(IntegrityError, match="native_versions_source"):
            _put(admin_engine, "text")
        _put(admin_engine, "digest")
        with pytest.raises(DBAPIError, match="DAY_DIGESTS_PRESENT"):
            _alembic("downgrade", parent)
        with admin_engine.connect() as c:
            assert "digest" in c.execute(text(RULE)).scalar() and c.execute(text(before.WALL.format("native_versions"))).scalar()
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
