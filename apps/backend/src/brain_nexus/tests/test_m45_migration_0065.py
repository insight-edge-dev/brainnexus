"""Migration 0065 (commercial functions; throwaway database): down and up again without records, refused while records exist."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import COMMERCIAL, drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, PARENT = "0065_commercial", "0065_commercial-1"
SHAPE = ("SELECT table_name, column_name, data_type, is_nullable FROM information_schema.columns WHERE table_schema='public' AND (table_name = ANY(:t))"
         " ORDER BY 1, 2")
TOUCHED = ["credit_wallets", "credit_reservations", "credit_ledger_entries", "usage_records", "provider_requests"]


def shape(engine) -> list[tuple]:
    with engine.connect() as c:
        rules = c.execute(text("SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid::regclass::text = ANY(:t)"
                               " AND contype IN ('c', 'u') ORDER BY 1, 2"), {"t": TOUCHED}).all()
        return [tuple(r) for r in (*c.execute(text(SHAPE), {"t": TOUCHED}).all(), *rules)]


def test_0065_goes_down_and_up_and_never_over_records(settings, admin_engine):
    drop_m44_rows(admin_engine)
    now = shape(admin_engine)
    try:
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO legal_holds (tenant_id, kind, reason, person_name, recorded_by) SELECT tenant_id, 'PLACED', 'for the test', 'Example Person',"
                           " 'm45' FROM tenants LIMIT 1"))
        with pytest.raises(DBAPIError, match="COMMERCIAL_RECORDS_PRESENT"):
            _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM legal_holds")).scalar_one() == 1  # nothing was deleted
        drop_m44_rows(admin_engine)
        _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert [t for t in (*COMMERCIAL, "privacy_rules") if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar()] == []
            assert c.execute(text("SELECT count(*) FROM pg_proc WHERE proname IN ('privacy_erase', 'client_credits_close', 'usage_records_order')")).scalar_one() == 0
        assert not [r for r in shape(admin_engine) if r[:2] == ("provider_requests", "started_at")]
        _alembic("upgrade", "head")  # the shape kept above is the newest one: later steps add columns to the same tables
        assert shape(admin_engine) == now
    finally:
        bootstrap.migrate(settings)
