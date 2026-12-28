"""Migration 0050 (Mission 44, OP-11; throwaway database): up, down and up again; the refusals of its downgrade; the
billing limit moves to 15,000,000 microcredits and every other rule of the table stays."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m43_provider_selection import drop_selections

PREV, TN = "0049_provider_selection", "tenant-m44-0050"


def checks(engine) -> str:
    with engine.connect() as c:
        return "\n".join(c.execute(text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='provider_activation_records'::regclass AND"
            " contype='c' ORDER BY 1")).scalars())


def test_round_trip_guards_and_the_only_changed_rule(settings, admin_engine):
    drop_selections(admin_engine)
    drop_m44_rows(admin_engine)
    _alembic("downgrade", "0050_benchmark_limits")  # 0061 lowers the limit again
    up = checks(admin_engine)
    assert "max_microcredits <= 15000000" in up and "5000000)" not in up.replace("15000000)", "")
    try:
        _alembic("downgrade", PREV)
        old = checks(admin_engine)
        assert "max_microcredits <= 5000000" in old
        assert sorted(old.replace("5000000", "N").split("\n")) == sorted(up.replace("15000000", "N").split("\n"))
        with admin_engine.connect() as c:
            for t in ("client_provider_choices", "provider_request_links", "development_authorizations", "development_ledger",
                      "development_shutdowns", "internal_test_clients"):
                assert c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar() is None
        with admin_engine.begin() as c:  # a database that already has clients, as every installed one has
            c.execute(text("INSERT INTO tenants VALUES ('demo-forex', 'Demo'), (:t, 'Tenant 0050') ON CONFLICT DO NOTHING"), {"t": TN})
        _alembic("upgrade", "0050_benchmark_limits")
        assert checks(admin_engine) == up
        with admin_engine.connect() as c:
            marked = set(c.execute(text("SELECT tenant_id FROM internal_test_clients")).scalars())
            assert "demo-forex" in marked and TN not in marked
            assert c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE relname='tenants'")).scalar()
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO tenants VALUES (:t, 'Tenant 0050') ON CONFLICT DO NOTHING"), {"t": TN})
            c.execute(text("INSERT INTO client_provider_choices (choice_id, tenant_id, choice, updated_by) VALUES"
                           " (CAST(:i AS uuid), :t, '{\"quality\": \"economy\"}', 'olga')"), {"i": str(uuid.uuid4()), "t": TN})
        with pytest.raises(DBAPIError, match="nothing is deleted"):
            _alembic("downgrade", PREV)
        with admin_engine.connect() as c:  # the refusal changed nothing
            assert c.execute(text("SELECT count(*) FROM client_provider_choices WHERE tenant_id=:t"), {"t": TN}).scalar() == 1
            assert c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE relname='client_provider_choices'")).scalar()
        drop_m44_rows(admin_engine)
        with admin_engine.begin() as c:
            marked = set(c.execute(text("SELECT tenant_id FROM internal_test_clients")).scalars())
            assert marked <= {"tenant-synthetic-1", "tenant-synthetic-2", "demo-forex", "demo-bakery", "demo-fitness"}
            c.execute(text("INSERT INTO development_shutdowns (tenant_id, code) VALUES (:t, 'STOPPED_BY_PERSON')"), {"t": TN})
        with pytest.raises(DBAPIError, match="development testing records exist"):
            _alembic("downgrade", PREV)
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
