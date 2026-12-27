"""Migration 0056 (speech models, credits, Voice Library; throwaway database): down, up again, and the refusal while a request
holds credits."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

PREV, TN = "0055_avatar_voice_studio", "tenant-m44-0056"
TABLES = ("provider_speech_models", "provider_library_voices", "provider_credit_readings")


def columns(engine) -> set:
    with engine.connect() as c:
        return {tuple(r) for r in c.execute(text(  # these columns of provider_requests came with 0069 and 0065
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_name IN ('provider_requests',"
            " 'provider_people_syncs', 'provider_speech_models', 'provider_library_voices', 'provider_credit_readings')"
            " AND column_name NOT IN ('provider_code', 'http_status', 'retry_after_s', 'started_at')"))}


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)
    up = columns(admin_engine)
    try:
        _alembic("downgrade", PREV)
        down = columns(admin_engine)
        assert {("provider_requests", "credits_reserved"), ("provider_people_syncs", "next_page")} <= up - down
        assert not {t for t, _c in down} & set(TABLES)
        with admin_engine.connect() as c:
            assert not c.execute(text("SELECT count(*) FROM pg_proc WHERE proname='provider_credits'")).scalar()
            assert c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE relname='provider_requests'")).scalar()
        _alembic("upgrade", "0056_speech_models_and_credits")
        assert columns(admin_engine) == up
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO tenants VALUES (:t, 'Tenant 0056') ON CONFLICT DO NOTHING"), {"t": TN})
            c.execute(text("INSERT INTO provider_requests (tenant_id, provider_id, operation, idempotency_key, correlation_id, state,"
                           " synthetic, credits_reserved) VALUES (:t, 'elevenlabs', 'speech', 'k-0056', 'c', 'PENDING', false, 5)"),
                      {"t": TN})
        with pytest.raises(DBAPIError, match="CREDIT_RECORDS_PRESENT"):
            _alembic("downgrade", PREV)
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT credits_reserved FROM provider_requests WHERE tenant_id=:t"), {"t": TN}).scalar() == 5
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM provider_requests WHERE tenant_id=:t"), {"t": TN})
        drop_m44_rows(admin_engine)
        _alembic("upgrade", "head")
