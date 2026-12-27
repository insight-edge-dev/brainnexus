"""Migration 0088 (trials of prompt versions, calendar and search words; throwaway database): down, up again, and the refusal
while a record exists."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import PLANS, drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0088_prompt_trials_and_calendars"
T, B = "tenant-m45-0088", "brand-m45-0088"


def shape(engine) -> tuple[set, int, int]:
    with engine.connect() as c:
        cols = {tuple(r) for r in c.execute(text("SELECT table_name, column_name, data_type FROM information_schema.columns WHERE table_name = ANY(:t)"), {"t": list(PLANS)})}
        fns = c.execute(text("SELECT count(*) FROM pg_proc WHERE proname IN ('prompt_trial_event_rules', 'prompt_trial_piece_rules', 'brand_planning_decision_rules')")).scalar()
        safe = c.execute(text("SELECT count(*) FROM pg_class WHERE relname = ANY(:t) AND relkind = 'r' AND relrowsecurity AND relforcerowsecurity"), {"t": list(PLANS)}).scalar()
        return cols, fns, safe


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)
    up = shape(admin_engine)
    assert {t for t, *_ in up[0]} == set(PLANS) and up[1:] == (3, len(PLANS))
    try:
        _alembic("downgrade", REV + "-1")
        assert shape(admin_engine) == (set(), 0, 0)
        _alembic("upgrade", REV)
        assert shape(admin_engine) == up
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :t) ON CONFLICT DO NOTHING"), {"t": T})
            c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, :b) ON CONFLICT DO NOTHING"), {"t": T, "b": B})
            c.execute(text("SELECT set_config('app.tenant_id', :t, true), set_config('app.brand_id', :b, true)"), {"t": T, "b": B})
            c.execute(text("INSERT INTO brand_planning_entries (entry_id, tenant_id, brand_id, kind, title, language, intent, place, source, created_by) VALUES (:i, :t, :b, 'word',"
                           " 'rye bread', 'en', 'learn', 'title', 'typed in by a test', 'x')"), {"i": uuid.uuid4(), "t": T, "b": B})
        with pytest.raises(DBAPIError, match="BRAIN_RECORDS_PRESENT"):
            _alembic("downgrade", REV + "-1")
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
