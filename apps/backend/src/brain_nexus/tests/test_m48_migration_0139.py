"""Migration 0139 (a second person for an alert nobody answers; throwaway database): down and up again, and no way down that would send every alert at once
to somebody who only waits for the unanswered ones."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from brain_nexus.core.clients import operator_tenant
from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

PARENT = "0135_release_roles"
COLUMNS = ("SELECT table_name || '.' || column_name FROM information_schema.columns WHERE table_name IN ('guardian_receivers', 'guardian_deliveries') AND column_name IN"
           " ('step', 'after_minutes') ORDER BY 1")
PUT = ("INSERT INTO guardian_receivers (tenant_id, kind, name, secret_name, step, after_minutes, updated_by) VALUES (:t, 'webhook', :n, 'BN_ALERT_WEBHOOK', :s, :a, 'm48')")


def _forget(engine) -> None:
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM guardian_receivers WHERE updated_by='m48'"))


def test_down_and_up_again_and_a_second_step_stops_the_way_down(settings, admin_engine):
    drop_m44_rows(admin_engine)
    op = operator_tenant()
    try:
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'Operator') ON CONFLICT DO NOTHING"), {"t": op})
            c.execute(text(PUT), {"t": op, "n": "second", "s": 2, "a": 30})
        with pytest.raises(Exception, match="ALERT_STEPS_PRESENT"):
            _alembic("downgrade", PARENT)
        _forget(admin_engine)
        with admin_engine.begin() as c:
            c.execute(text(PUT), {"t": op, "n": "first", "s": 1, "a": None})
        _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text(COLUMNS)).scalars().all() == [] and c.execute(text("SELECT count(*) FROM guardian_receivers WHERE updated_by='m48'")).scalar() == 1
        bootstrap.migrate(settings)
        with admin_engine.connect() as c:
            assert c.execute(text(COLUMNS)).scalars().all() == ["guardian_deliveries.step", "guardian_receivers.after_minutes", "guardian_receivers.step"]
            assert c.execute(text("SELECT step, after_minutes FROM guardian_receivers WHERE updated_by='m48'")).one() == (1, None)
            assert c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE relname='guardian_receivers'")).scalar()
    finally:
        _forget(admin_engine)
        bootstrap.migrate(settings)
