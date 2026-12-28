"""Migration 0117 (records of connectors; throwaway database): down and up again leave the same table and rules; going back is refused
while a record exists."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows, forget_connectors, record_connector
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, T = "0117_connector_records", "connector_records"


def state(engine) -> tuple:
    with engine.connect() as c:
        one = lambda sql: c.execute(text(sql), {"t": T}).scalar()  # noqa: E731
        return (one("SELECT string_agg(conname || ' ' || pg_get_constraintdef(oid), '|' ORDER BY conname) FROM pg_constraint WHERE conrelid = to_regclass(:t)"),
                one("SELECT string_agg(policyname || ' ' || cmd || ' ' || coalesce(qual, '') || coalesce(with_check, ''), '|' ORDER BY policyname) FROM pg_policies WHERE tablename = :t AND policyname NOT LIKE 'privacy_erase_%'"),
                one("SELECT string_agg(tgname, '|' ORDER BY tgname) FROM pg_trigger WHERE tgrelid = to_regclass(:t) AND NOT tgisinternal"),
                one("SELECT string_agg(grantee || ' ' || privilege_type, '|' ORDER BY grantee, privilege_type) FROM information_schema.role_table_grants WHERE table_name = :t"),
                one("SELECT rule FROM privacy_rules WHERE table_name = :t"), one("SELECT count(*) FROM pg_proc WHERE proname = :t || '_second'"))


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", REV)
        up = state(admin_engine)
        assert all(up) and up[4:] == ("KEEP", 1)
        record_connector(admin_engine, "youtube")
        with pytest.raises(DBAPIError, match="CONNECTOR_RECORDS_PRESENT"):
            _alembic("downgrade", f"{REV}-1")
        assert state(admin_engine) == up
        forget_connectors(admin_engine)
        _alembic("downgrade", f"{REV}-1")
        assert state(admin_engine) == (None, None, None, None, None, 0)
        _alembic("upgrade", REV)
        assert state(admin_engine) == up
    finally:
        bootstrap.migrate(settings)
        forget_connectors(admin_engine)
