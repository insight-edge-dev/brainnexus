"""Migration 0057 (throwaway database): down and up again on a database that already holds clients and knowledge, and the
refusal while paid vectors are stored."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

PREV, TN = "0056_speech_models_and_credits", "tenant-m44-0057"
TABLES = {"content_strategies", "search_terms", "semantic_vectors", "semantic_queries", "semantic_index_jobs"}


def shape(engine) -> dict[str, set]:
    with engine.connect() as c:
        get = lambda q: {tuple(r) for r in c.execute(text(q))}  # noqa: E731
        return {"columns": get("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='public'"),
                "indexes": get("SELECT indexname FROM pg_indexes WHERE schemaname='public'"),
                "policies": get("SELECT tablename, policyname FROM pg_policies WHERE schemaname='public'"),
                "functions": get("SELECT proname FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE nspname='public'"
                                 " AND proname IN ('search_text', 'register_embedding_space',"
                                 " 'content_strategies_guard', 'approvals_decided_at')"),
                "forced": get("SELECT relname FROM pg_class WHERE relforcerowsecurity")}


def test_round_trip_on_a_filled_database_and_the_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants VALUES (:t, 'Tenant 0057') ON CONFLICT DO NOTHING"), {"t": TN})
        for t in ("semantic_vectors", "semantic_queries", "content_strategies"):
            c.execute(text(f"DELETE FROM {t}"))
        c.execute(text("DELETE FROM memory_embedding_spaces WHERE provider <> 'local'"))
    up = shape(admin_engine)
    assert TABLES <= {t for (t,) in up["forced"]}
    try:
        _alembic("downgrade", PREV)
        down = shape(admin_engine)
        assert not {t for t, _c in down["columns"]} & TABLES and not down["functions"]
        _alembic("upgrade", "head")
        assert shape(admin_engine) == up
        with admin_engine.begin() as c:
            assert c.execute(text("SELECT search_text(:s)"), {"s": "MAHँगाई पढ़ाई ज़"}).scalar() == "mahंगाई पढाई ज"
            c.execute(text("INSERT INTO memory_embedding_spaces (space_id, provider, model_id, dim, normalization, status, synthetic,"
                           " verified_by, verified_at) VALUES ('openai:x:3', 'openai', 'x', 3, 'l2', 'VERIFIED', false, 'test', now())"))
            c.execute(text("INSERT INTO semantic_vectors (tenant_id, level, item_id, seq, item_sha256, passage_sha256, space_id, dim,"
                           " embedding, synthetic) VALUES (:t, 'client', :i, 0, :h, :h, 'openai:x:3', 3, '[1,0,0]', false)"),
                      {"t": TN, "i": uuid.uuid4(), "h": "a" * 64})
        with pytest.raises(DBAPIError, match="PAID_VECTORS_PRESENT"):
            _alembic("downgrade", PREV)
        assert shape(admin_engine) == up  # nothing was changed by the refusal
    finally:
        with admin_engine.begin() as c:
            c.execute(text("DELETE FROM semantic_vectors WHERE tenant_id=:t"), {"t": TN})
            c.execute(text("DELETE FROM memory_embedding_spaces WHERE space_id='openai:x:3'"))
        _alembic("upgrade", "head")
