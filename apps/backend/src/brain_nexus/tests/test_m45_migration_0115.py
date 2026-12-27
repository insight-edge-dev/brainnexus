"""Migration 0115 (the preparation of a live broadcast; throwaway database): down and up again leave the same table and rules, and going
back is refused while a record exists."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0115_broadcast_plans"
ROW = ("INSERT INTO broadcast_plans (plan_id, revision, tenant_id, brand_id, step, body, body_sha256, checks, created_by, created_key) VALUES"
       " (gen_random_uuid(), 1, 't', 'b', 'content', '{}', repeat('a', 64), '{}', 'x', 'x')")


def there(engine) -> tuple:
    with engine.connect() as c:
        return (c.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = 'broadcast_plans'")).scalar_one(),
                c.execute(text("SELECT count(*) FROM pg_policies WHERE tablename = 'broadcast_plans'")).scalar_one(),
                c.execute(text("SELECT rule FROM privacy_rules WHERE table_name = 'broadcast_plans'")).scalar(),
                c.execute(text("SELECT count(*) FROM pg_proc WHERE proname = 'broadcast_plan_rules'")).scalar_one(),
                c.execute(text("SELECT coalesce(bool_and(relrowsecurity AND relforcerowsecurity), true) FROM pg_class WHERE relname = 'broadcast_plans'")).scalar_one())


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)  # rows that other files of the same run left would refuse the way down
    try:
        _alembic("downgrade", REV)  # later migrations may stand above it; everything is compared at this one
        up = there(admin_engine)
        assert up[0] == 12 and up[1] >= 1 and up[2:] == ("ERASE", 1, True)
        _alembic("downgrade", REV + "-1")
        assert there(admin_engine) == (0, 0, None, 0, True)
        _alembic("upgrade", REV)
        assert there(admin_engine) == up
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text(ROW))
        with pytest.raises(DBAPIError, match="BROADCASTS_PRESENT"):
            _alembic("downgrade", REV + "-1")
        assert there(admin_engine) == up  # nothing changed by the refusal
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
