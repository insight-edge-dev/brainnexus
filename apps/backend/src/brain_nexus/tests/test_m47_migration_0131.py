"""Migration 0131 (releases of a server; throwaway database): down and up again, and nothing recorded is deleted on the way down."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from brain_nexus.core.clients import operator_tenant
from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import AUTOMATIC, drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, PARENT = "0131_release_automation", "0125_generation_activation"
LEFT = ("SELECT (SELECT count(*) FROM information_schema.tables WHERE table_name = ANY(:t)), (SELECT count(*) FROM privacy_rules WHERE table_name = ANY(:t)),"
        " (SELECT count(*) FROM pg_policies WHERE policyname = 'guardian_incidents_release'), (SELECT count(*) FROM pg_proc WHERE proname IN"
        " ('release_run_open', 'release_incidents', 'release_policy_now', 'release_runs_guard', 'release_policies_guard', 'release_candidate_events_guard'))")


def left(engine) -> tuple:
    with engine.begin() as c:
        c.execute(text("ALTER TABLE privacy_rules NO FORCE ROW LEVEL SECURITY"))
        got = tuple(c.execute(text(LEFT), {"t": list(AUTOMATIC)}).one())
        c.execute(text("ALTER TABLE privacy_rules FORCE ROW LEVEL SECURITY"))
        return got


def test_down_and_up_again(settings, admin_engine):
    drop_m44_rows(admin_engine)
    try:
        assert left(admin_engine) == (5, 5, 1, 6)
        _alembic("downgrade", PARENT)
        assert left(admin_engine) == (0, 0, 0, 0)
        _alembic("upgrade", REV)
        assert left(admin_engine) == (5, 5, 1, 6)
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM pg_class WHERE relname = ANY(:t) AND relrowsecurity AND relforcerowsecurity"), {"t": list(AUTOMATIC)}).scalar_one() == 5
    finally:
        bootstrap.migrate(settings)


def test_a_record_stops_the_way_down(settings, admin_engine):
    drop_m44_rows(admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'x') ON CONFLICT DO NOTHING"), {"t": operator_tenant()})
        c.execute(text("INSERT INTO release_policies (tenant_id, environment, kind, words, actor_id, human_name) VALUES (:t, 'staging', 'STOP', 'stopped', 'o', 'Olga Owner')"),
                  {"t": operator_tenant()})
    try:
        with pytest.raises(Exception):  # noqa: B017 - alembic's own error type
            _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM release_policies")).scalar_one() == 1
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
