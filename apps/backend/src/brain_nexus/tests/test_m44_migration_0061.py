"""Migration 0061 (the owner's test budget; throwaway database): only the figures of three rules change, down and up again."""

from __future__ import annotations

from sqlalchemy import text

from brain_nexus.connectors import development_mode as dev
from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, PARENT = "0061_owner_test_budget", "0061_owner_test_budget-1"
RULES = ("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname IN ('development_authorizations_limits',"
         " 'provider_activation_records_billing_limits') UNION ALL SELECT pg_get_functiondef("
         "'development_problems(bigint,bigint,text,bigint)'::regprocedure)")
RIGHTS = ("SELECT proacl::text, proowner::regrole::text, prosecdef, proconfig::text FROM pg_proc WHERE proname = 'development_problems'")


def rules(engine) -> tuple[list[str], tuple]:
    with engine.connect() as c:
        return sorted(c.execute(text(RULES)).scalars()), tuple(c.execute(text(RIGHTS)).one())


def test_the_wall_of_the_database_is_the_owners_budget(settings, admin_engine):
    drop_m44_rows(admin_engine)
    now, rights = rules(admin_engine)
    assert len(now) == 3 and all(str(dev.PROVIDER_CAP) in r for r in now) and any(str(dev.TOTAL_CAP) in r for r in now)
    assert not any("15000000" in r or "45000000" in r for r in now)
    try:
        _alembic("downgrade", PARENT)
        before, same = rules(admin_engine)
        assert same == rights
        assert before == sorted(r.replace("10000000", "15000000").replace("40000000", "45000000").replace(" NOT VALID", "")
                                for r in now)
        _alembic("upgrade", REV)
        assert rules(admin_engine) == (now, rights)
    finally:
        bootstrap.migrate(settings)
