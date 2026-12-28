"""Migration 0062 (a client's normal spending; throwaway database): down and up again, the owner's wall counts what it counted, and
nothing is deleted."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from brain_nexus.infra import bootstrap
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, PARENT = "0062_client_spending", "0080_sources_and_competitors"
NEW = ("client_spend_approvals", "client_paid_runs", "client_paid_run_ends", "client_spend_ledger", "paid_start_codes",
       "studio_records", "api_replays")


def _orders(engine) -> str:
    with engine.connect() as c:
        return c.execute(text("SELECT pg_get_functiondef('development_orders()'::regprocedure)")).scalar_one()


def test_down_and_up_again(settings, admin_engine):
    drop_m44_rows(admin_engine)
    assert "client_spend_orders" in _orders(admin_engine)
    try:
        _alembic("downgrade", "0061_owner_test_budget-1")
        _alembic("upgrade", PARENT)
        with admin_engine.connect() as c:
            assert not [t for t in NEW if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar()]
            assert not c.execute(text("SELECT proname FROM pg_proc WHERE proname LIKE 'client_spend%'")).all()
        plain = _orders(admin_engine)
        assert "client_spend" not in plain and "development_ledger" in plain
        _alembic("upgrade", REV)
        with admin_engine.connect() as c:
            for t in NEW:  # row security holds for the owner as well
                assert c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname=:t"), {"t": t}).scalar()
    finally:
        bootstrap.migrate(settings)


def test_a_recorded_approval_stops_the_way_down(settings, admin_engine):
    drop_m44_rows(admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO client_spend_approvals (tenant_id, provider_id, kind, actor_id, human_name, human_role, human,"
                       " reason) VALUES (:t, 'openai', 'END', 'a', 'Test Person', 'platform_admin', true, 'test')"), {"t": T1})
    try:
        with pytest.raises(Exception):  # noqa: B017 - alembic's own error type
            _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM client_spend_approvals")).scalar_one() == 1
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)


def test_the_application_role_writes_no_run_and_no_order(db):
    for table in ("client_paid_runs", "client_paid_run_ends", "client_spend_ledger"):
        with pytest.raises(Exception, match="permission denied"), db.scoped(T1) as c:
            c.execute(text(f"INSERT INTO {table} (tenant_id) VALUES ('{T1}')"))
    for f in ("client_spend_orders()", "client_spend_holds()", "client_spend_wall('openai', 1, true)", "development_orders()"):
        with pytest.raises(Exception, match="permission denied"), db.scoped(T1) as c:
            c.execute(text(f"SELECT * FROM {f}"))


@pytest.mark.parametrize("change", [
    {"human": False}, {"human_role": "'publisher'"}, {"human_role": "'client_admin'"}, {"attestation": "NULL"}, {"attestation": "'WORD'"},
    {"expires_at": "NULL"}, {"expires_at": "now() + interval '93 days'"}, {"expires_at": "now() - interval '1 second'"},
    {"max_microcredits": "10000001"}, {"per_run_max_microcredits": "0"}, {"per_run_max_microcredits": "2000001"},
    {"config_sha256": "NULL"}, {"period": "'total'"}, {"automation_id": "'auto-1'"}, {"provider_id": "NULL"}, {"provider_id": "'mock'"}])
def test_what_no_code_can_record(admin_engine, change):
    row = {"tenant_id": f"'{T1}'", "provider_id": "'openai'", "kind": "'APPROVE'", "period": "'month'", "max_microcredits": "2000000",
           "per_run_max_microcredits": "500000", "config_sha256": f"'{'a' * 64}'", "actor_id": "'a'", "human_name": "'Test Person'",
           "human_role": "'billing_approver'", "human": True, "attestation": "'SIGNED_IN'", "reason": "'test'",
           "expires_at": "now() + interval '30 days'"}
    sql = "INSERT INTO client_spend_approvals ({}) VALUES ({})"
    with admin_engine.connect() as c, c.begin() as tx:
        c.execute(text(sql.format(", ".join(row), ", ".join(map(str, row.values())))))
        bad = {**row, **change}
        with pytest.raises(Exception, match="violates check constraint"):
            c.execute(text(sql.format(", ".join(bad), ", ".join(map(str, bad.values())))))
        tx.rollback()
