"""Migration 0078 (archive of pieces and the lifecycle step in the index; throwaway database): the pieces of every client are
queued again, row security is back, and nothing recorded is ever dropped by a downgrade."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m44_migration_0058 import FORCED, columns

REV, PARENT = "0078_content_archive", "0062_client_spending"
T = "tenant-m45-0078"
WIPE = ("content_archive_events", "brain_executions", "content_index_dirty", "content_index")


def test_down_and_up_again_and_a_recorded_archive_is_never_dropped(settings, admin_engine):
    drop_m44_rows(admin_engine)
    run = str(uuid.uuid4())
    try:
        _alembic("downgrade", PARENT)
        assert not {"phase", "archived"} & columns(admin_engine)
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO tenants VALUES (:t, :t) ON CONFLICT DO NOTHING"), {"t": T})
            c.execute(text(
                "INSERT INTO brain_executions SELECT (jsonb_populate_record(NULL::brain_executions, jsonb_build_object("
                "'execution_id', CAST(:r AS text), 'tenant_id', CAST(:t AS text), 'brand_id', 'b', 'temporal_workflow_id', 'w',"
                " 'steps', '[]'::jsonb, 'actor_id', 'x', 'status', 'PREPARED', 'idempotency_key', CAST(:r AS text), 'request_sha256',"
                " repeat('0', 64), 'correlation_id', 'c', 'objective', jsonb_build_object('kind', 'production_run_b9c'),"
                " 'created_at', now(), 'updated_at', now(), 'synthetic', true))).*"), {"r": run, "t": T})
            c.execute(text("DELETE FROM content_index_dirty WHERE tenant_id = :t"), {"t": T})
        _alembic("upgrade", REV)
        assert {"phase", "archived"} <= columns(admin_engine)
        with admin_engine.connect() as c:
            assert [tuple(r) for r in c.execute(text("SELECT kind, ref FROM content_index_dirty WHERE tenant_id = :t"), {"t": T})] == [("run", run)]
            assert all(tuple(r) == (True, True) for r in c.execute(text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = ANY(:n)"),
                {"n": [*FORCED, "content_archive_events"]}))
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO content_archive_events (tenant_id, brand_id, content_id, event, content_version, actor_id,"
                           " actor_human) VALUES (:t, 'b', :c, 'archive', 1, 'x', true)"), {"t": T, "c": f"pr-{run}"})
        with pytest.raises(Exception, match="CONTENT_ARCHIVE_PRESENT"):
            _alembic("downgrade", PARENT)
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            for table in WIPE:
                c.execute(text(f"DELETE FROM {table} WHERE tenant_id = :t"), {"t": T})
        _alembic("upgrade", "head")
