"""Migration 0069 (Guardian; throwaway database): down, up again, and the refusal while records exist."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import GUARDIAN, drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0069_guardian"


def shape(engine) -> tuple[set, bool]:
    with engine.connect() as c:
        cols = {tuple(r) for r in c.execute(text(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_name LIKE 'guardian_%' OR table_name IN"
            " ('automation_runs', 'provider_requests')")) if r[1] not in ("started_at", "step", "after_minutes")}  # 0065 and 0139 come later and add them
        return cols, bool(c.execute(text("SELECT count(*) FROM pg_proc WHERE proname='automation_load'")).scalar())


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)
    up = shape(admin_engine)
    assert {t for t, _c in up[0]} == {*(t for t in GUARDIAN if t.startswith("guardian_")), "automation_runs", "provider_requests"} and up[1]
    try:
        _alembic("downgrade", REV + "-1")
        cols, fn = shape(admin_engine)
        assert {t for t, _c in cols} == {"automation_runs", "provider_requests"} and not fn
        assert up[0] - cols >= {("automation_runs", "priority"), ("provider_requests", "provider_code")}
        _alembic("upgrade", REV)
        assert shape(admin_engine) == up
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO tenants VALUES ('tenant-m45-0069', 'Tenant 0069') ON CONFLICT DO NOTHING"))
            c.execute(text("INSERT INTO guardian_measurements (tenant_id, measure, subject, value, unit, state, source) VALUES"
                           " ('tenant-m45-0069', 'memory_used', 'x', NULL, 'percent', 'unknown', 'test')"))
        with pytest.raises(DBAPIError, match="GUARDIAN_RECORDS_PRESENT"):
            _alembic("downgrade", REV + "-1")
        with pytest.raises(DBAPIError):  # a value nobody read is never "ok"
            with admin_engine.begin() as c:
                c.execute(text("INSERT INTO guardian_measurements (tenant_id, measure, subject, value, unit, state, source) VALUES"
                               " ('tenant-m45-0069', 'memory_used', 'x', NULL, 'percent', 'ok', 'test')"))
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
