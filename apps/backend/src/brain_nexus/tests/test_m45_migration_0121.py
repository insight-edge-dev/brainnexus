"""Migration 0121 (the words of a promotion leave with the client's text; throwaway database): only the guard changes, down and up again."""

from __future__ import annotations

from sqlalchemy import text

from brain_nexus.infra import bootstrap
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0121_taken_out_words"


def guard(engine) -> tuple[str, int]:
    with engine.connect() as c:
        return (c.execute(text("SELECT prosrc FROM pg_proc WHERE proname = 'knowledge_promotions_guard'")).scalar_one(),
                c.execute(text("SELECT count(*) FROM pg_trigger WHERE tgname = 'knowledge_promotions_guard' AND tgenabled = 'O'")).scalar_one())


def test_round_trip_keeps_every_rule_of_the_guard(settings, admin_engine):
    after, on = guard(admin_engine)
    try:
        _alembic("downgrade", REV + "-1")
        before, still = guard(admin_engine)
        assert (on, still) == (1, 1) and "(deleted)" in after and "(deleted)" not in before
        start = after.index("IF NEW.tenant_id <> OLD.tenant_id")
        assert after[start:].split() == before[before.index("IF NEW.tenant_id <> OLD.tenant_id"):].split()  # every rule of 0043 stands behind the new one
        _alembic("upgrade", REV)
        assert guard(admin_engine) == (after, 1)
    finally:
        bootstrap.migrate(settings)
