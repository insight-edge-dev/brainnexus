"""Migration 0096 (keys for a client's other systems; throwaway database): down and up again leave the same table and rules, the table
protects itself, and going back is refused while a key exists."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import forget_ai_use
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, T, OTHER = "0096_interface_keys", "tenant-m45-0096", "tenant-m45-0096b"


def state(engine) -> tuple:
    with engine.connect() as c:
        return (
            c.execute(text("SELECT string_agg(conname || ' ' || pg_get_constraintdef(oid), '|' ORDER BY conname) FROM pg_constraint WHERE conrelid = to_regclass('interface_keys')")).scalar(),
            c.execute(text("SELECT string_agg(policyname || ' ' || permissive || ' ' || coalesce(qual, ''), '|' ORDER BY policyname) FROM pg_policies WHERE tablename = 'interface_keys'")).scalar(),
            c.execute(text("SELECT string_agg(privilege_type || ' ' || column_name, '|' ORDER BY privilege_type, column_name) FROM information_schema.column_privileges"
                           " WHERE table_name = 'interface_keys'")).scalar(),
            c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = to_regclass('interface_keys')")).scalar(),
            c.execute(text("SELECT count(*) FROM pg_proc WHERE proname = 'interface_keys_guard'")).scalar())


def drop(engine) -> None:
    with engine.begin() as c:
        if c.execute(text("SELECT to_regclass('interface_keys')")).scalar():
            c.execute(text("ALTER TABLE interface_keys NO FORCE ROW LEVEL SECURITY"))
            c.execute(text("DELETE FROM interface_keys"))
            c.execute(text("ALTER TABLE interface_keys FORCE ROW LEVEL SECURITY"))


def add(engine, *, days: int = 5) -> None:
    with engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :t), (:o, :o) ON CONFLICT DO NOTHING"), {"t": T, "o": OTHER})
        c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": T})
        c.execute(text("INSERT INTO interface_keys (tenant_id, name, secret_sha256, per_minute, expires_at, created_by) VALUES (:t, 'Example', :h, 5,"
                       " now() + make_interval(days => :d), 'x')"), {"t": T, "h": "a" * 64, "d": days})


def test_round_trip_and_refusal(settings, admin_engine):
    with admin_engine.begin() as c:
        forget_ai_use(c)  # 0116 stands above
    drop(admin_engine)
    _alembic("downgrade", REV)  # as it was made; 0103 adds to the table
    up = state(admin_engine)
    assert up[0] and up[1] and up[3] is True and up[4] == 1
    try:
        _alembic("downgrade", REV + "-1")
        assert state(admin_engine) == (None, None, None, None, 0)
        _alembic("upgrade", REV)
        assert state(admin_engine) == up
        add(admin_engine)
        with pytest.raises(DBAPIError, match="KEYS_PRESENT"):
            _alembic("downgrade", REV + "-1")
        assert state(admin_engine) == up  # nothing changed by the refusal
    finally:
        drop(admin_engine)
        bootstrap.migrate(settings)


def test_the_table_protects_itself(db, admin_engine):
    drop(admin_engine)
    try:
        with pytest.raises(DBAPIError):
            add(admin_engine, days=400)  # a key always ends within a year
        add(admin_engine)
        with db.scoped(OTHER) as c:
            assert c.execute(text("SELECT count(*) FROM interface_keys")).scalar_one() == 0
        for wrong in ("name='Another'", "expires_at=now() + interval '90 days'"):
            with pytest.raises(DBAPIError), db.scoped(T) as c:  # not granted
                c.execute(text(f"UPDATE interface_keys SET {wrong}"))
        with pytest.raises(DBAPIError, match="may reach never changes"), admin_engine.begin() as c:
            c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": T})
            c.execute(text("UPDATE interface_keys SET per_minute=100"))
        with db.scoped(T) as c:
            c.execute(text("UPDATE interface_keys SET revoked_at=now(), revoked_by='x'"))
        with pytest.raises(DBAPIError, match="withdrawn key never changes"), db.scoped(T) as c:
            c.execute(text("UPDATE interface_keys SET revoked_at=NULL, revoked_by=NULL"))
        with pytest.raises(DBAPIError), db.scoped(T) as c:
            c.execute(text("DELETE FROM interface_keys"))
    finally:
        drop(admin_engine)
