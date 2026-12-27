"""Migration 0107 (the plan of a provider; throwaway database): down and up again leave the same tables and rules, and going back is
refused while a record exists."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import forget_ai_use
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, T = "0107_provider_plans", "tenant-m45-0107"
TABLES = ("provider_plan_waits", "provider_plan_records")


def state(engine) -> list[tuple]:
    out = []
    with engine.connect() as c:
        for t in TABLES:
            out.append((
                c.execute(text("SELECT string_agg(conname || ' ' || pg_get_constraintdef(oid), '|' ORDER BY conname) FROM pg_constraint WHERE conrelid = to_regclass(:t)"), {"t": t}).scalar(),
                c.execute(text("SELECT string_agg(policyname || ' ' || cmd || ' ' || coalesce(qual, '') || coalesce(with_check, ''), '|' ORDER BY policyname) FROM pg_policies WHERE tablename = :t"), {"t": t}).scalar(),
                c.execute(text("SELECT string_agg(tgname, '|' ORDER BY tgname) FROM pg_trigger WHERE tgrelid = to_regclass(:t) AND NOT tgisinternal"), {"t": t}).scalar(),
                c.execute(text("SELECT string_agg(grantee || ' ' || privilege_type || ' ' || column_name, '|' ORDER BY grantee, privilege_type, column_name)"
                               " FROM information_schema.column_privileges WHERE table_name = :t"), {"t": t}).scalar(),
                c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:t)"), {"t": t}).scalar(),
                c.execute(text("SELECT count(*) FROM pg_proc WHERE proname = :t || '_guard'"), {"t": t}).scalar()))
    return out


def drop(engine) -> None:
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in TABLES:
            if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar():
                c.execute(text(f"DELETE FROM {t}"))


def test_round_trip_and_refusal(settings, admin_engine):
    with admin_engine.begin() as c:
        forget_ai_use(c)  # 0116 stands above
    drop(admin_engine)
    up = state(admin_engine)
    assert all(x[0] and x[1] and x[2] and x[3] and x[4] is True for x in up) and [x[5] for x in up] == [1, 0]
    try:
        _alembic("downgrade", REV + "-1")
        assert state(admin_engine) == [(None, None, None, None, None, 0)] * 2
        _alembic("upgrade", REV)
        assert state(admin_engine) == up
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :t) ON CONFLICT DO NOTHING"), {"t": T})
            c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": T})
            c.execute(text("INSERT INTO provider_plan_records (tenant_id, provider_id, kind, plan, source, proof, person_name, recorded_by)"
                           " VALUES (:t, 'openai', 'plan', 'Plan A', 'person', 'a proof', 'Test Person', 'x')"), {"t": T})
        with pytest.raises(DBAPIError, match="PROVIDER_PLANS_PRESENT"):
            _alembic("downgrade", REV + "-1")
        assert state(admin_engine) == up  # nothing changed by the refusal
    finally:
        drop(admin_engine)
        bootstrap.migrate(settings)
