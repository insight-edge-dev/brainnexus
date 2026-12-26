"""Migration 0074 (release records; throwaway database): down, up again, and the refusal while records exist."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import RELEASES, drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0074_release_records"


def tables(engine) -> set[str]:
    with engine.connect() as c:
        return {r[0] for r in c.execute(text("SELECT table_name FROM information_schema.tables WHERE table_name = ANY(:n)"), {"n": list(RELEASES)})}


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)
    assert tables(admin_engine) == set(RELEASES)
    try:
        _alembic("downgrade", REV + "-1")
        assert tables(admin_engine) == set()
        _alembic("upgrade", REV)
        assert tables(admin_engine) == set(RELEASES)
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO tenants VALUES ('tenant-m45-0074', 'Tenant 0074') ON CONFLICT DO NOTHING"))
            c.execute(text("INSERT INTO release_records (tenant_id, name, scope_tenant, scope_brand, scope_property, platform, builder, qa, human,"
                           " expires_at) VALUES ('tenant-m45-0074', 'A release', 'tenant-m45-0074', 'b', 'p', 'youtube', 'one', 'two', 'three',"
                           " now() + interval '1 day')".replace("expires_at)", "expires_at, created_by)").replace("'1 day')", "'1 day', 'one')")))
        with pytest.raises(DBAPIError, match="RELEASE_RECORDS_PRESENT"):
            _alembic("downgrade", REV + "-1")
        with pytest.raises(DBAPIError):  # no release passes without its checks and its trial
            with admin_engine.begin() as c:
                c.execute(text("UPDATE release_records SET state='passed'"))
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
