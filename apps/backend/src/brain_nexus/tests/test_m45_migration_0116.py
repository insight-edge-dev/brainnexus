"""Migration 0116 (who said whether AI may read a source; throwaway database): what was there stays without an answer, down and up again leave the
same columns, and going back is refused while a person's answer is recorded."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows, forget_ai_use
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0116_ai_use_permission"
TABLES = ("research_sources", "research_items", "knowledge_sources", "knowledge_entries", "client_intelligence_items", "shared_knowledge_items")
ENTRY = ("INSERT INTO knowledge_entries (tenant_id, level, kind, title, owner, permission_basis, created_by{more}) VALUES"
         " ('t-0116', 'client', 'text', 'from before', 'x', 'licensed', 'x'{values})")


def there(engine) -> tuple:
    with engine.connect() as c:
        return (c.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = ANY(:t) AND column_name LIKE 'ai\\_use%'"), {"t": list(TABLES)}).scalar_one(),
                c.execute(text("SELECT count(*) FROM pg_class WHERE relname = ANY(:t) AND relforcerowsecurity"), {"t": list(TABLES)}).scalar_one(),
                c.execute(text("SELECT count(*) FROM pg_trigger WHERE tgname LIKE '%\\_ai\\_use\\_%' AND NOT tgisinternal")).scalar_one(),
                c.execute(text("SELECT count(*) FROM pg_proc WHERE proname IN ('ai_use_of_origin', 'ai_use_to_items')")).scalar_one())


def put(engine, more: str = "", values: str = "") -> None:
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(ENTRY.format(more=more, values=values)))


def answers(engine) -> list[str]:
    with engine.connect() as c:
        return list(c.execute(text("SELECT ai_use FROM knowledge_entries WHERE tenant_id = 't-0116'")).scalars())


def test_round_trip_refusal_and_nothing_is_allowed_by_itself(settings, admin_engine):
    drop_m44_rows(admin_engine)
    with admin_engine.begin() as c:
        forget_ai_use(c)  # what other files of this run answered
    assert there(admin_engine) == (24, 6, 4, 2)
    try:
        _alembic("downgrade", REV + "-1")
        assert there(admin_engine) == (0, 6, 0, 0)
        put(admin_engine)  # a source from before the rule
        _alembic("upgrade", REV)
        assert there(admin_engine) == (24, 6, 4, 2) and answers(admin_engine) == ["unknown"]
        for more, values in ((", ai_use", ", 'allowed'"), (", ai_use, ai_use_by, ai_use_at", ", 'yes', 'x', now()"), (", ai_use_by", ", 'x'")):
            with pytest.raises(IntegrityError):  # no answer without the person and the time, and no other word
                put(admin_engine, more, values)
        put(admin_engine, ", ai_use, ai_use_by, ai_use_at", ", 'refused', 'x', now()")
        with pytest.raises(RuntimeError, match="recorded decision"):
            _alembic("downgrade", REV + "-1")
        assert there(admin_engine) == (24, 6, 4, 2) and sorted(answers(admin_engine)) == ["refused", "unknown"]
    finally:
        drop_m44_rows(admin_engine)
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM knowledge_entries WHERE tenant_id = 't-0116'"))
        bootstrap.migrate(settings)
