"""Migration 0070 (passports, relations, corrections, native versions, quality, search data; throwaway database): down, up again,
forced RLS on every table, and the refusal while a record exists."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.tests.m44_support import CONTENT, drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

THIS = "0070_content_passports"
MADE = [t for t in CONTENT if t != "broadcast_plans"]  # 0115 makes that one; its own test looks at it


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", THIS)
        _alembic("downgrade", "-1")
        with admin_engine.connect() as c:
            assert not [t for t in MADE if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar()]
        _alembic("upgrade", THIS)
        with admin_engine.begin() as c:
            for t in MADE:
                assert c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname=:t"), {"t": t}).scalar(), t
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO quality_rubrics (rubric_id, tenant_id, brand_id, content_type, version, criteria, created_by) VALUES"
                           " (:i, 't', 'b', 'shorts', 1, '[]', 'x')"), {"i": uuid.uuid4()})
        with pytest.raises(DBAPIError, match="CONTENT_RECORDS_PRESENT"):
            _alembic("downgrade", "-1")
    finally:
        drop_m44_rows(admin_engine)
        _alembic("upgrade", "head")
