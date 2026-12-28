"""Migration 0058 (origin and release in the content index; throwaway database) over filled tables: every production and
automation run of every client is queued, forced row security is back afterwards, and down and up again is clean."""

from __future__ import annotations

import uuid

from sqlalchemy import text

from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

PREV, TS = "0057_final_directive", ("tenant-m44-0058a", "tenant-m44-0058b")
FORCED = ("brain_executions", "automation_runs", "content_index_dirty")


def columns(engine) -> set:
    with engine.connect() as c:
        return {r[0] for r in c.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name='content_index'"))}


def test_the_backfill_reaches_every_client_and_row_security_is_restored(settings, admin_engine):
    drop_m44_rows(admin_engine)
    ids: dict[str, tuple[str, str]] = {}
    try:
        _alembic("downgrade", PREV)
        assert not {"origin", "release", "language", "providers"} & columns(admin_engine)
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            for t in TS:
                run, auto = str(uuid.uuid4()), str(uuid.uuid4())
                ids[t] = (run, auto)
                c.execute(text("INSERT INTO tenants VALUES (:t, :t) ON CONFLICT DO NOTHING"), {"t": t})
                c.execute(text(
                    "INSERT INTO brain_executions SELECT (jsonb_populate_record(NULL::brain_executions, jsonb_build_object("
                    "'execution_id', CAST(:r AS text), 'tenant_id', CAST(:t AS text), 'brand_id', 'b', 'temporal_workflow_id', 'w', 'steps', '[]'::jsonb, 'actor_id', 'x', 'status',"
                    " 'PREPARED', 'idempotency_key', CAST(:r AS text), 'request_sha256', repeat('0', 64), 'correlation_id', 'c',"
                    " 'objective', jsonb_build_object('kind', 'production_run_b9c'), 'created_at', now(), 'updated_at', now(),"
                    " 'synthetic', true))).*"), {"r": run, "t": t})
                c.execute(text(
                    "INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, trigger,"
                    " idempotency_key, status, created_by) VALUES (CAST(:a AS uuid), :t, 'b', CAST(:a AS uuid), 1, 'schedule', CAST(:a AS text), 'succeeded', 'x')"),
                    {"a": auto, "t": t})
            c.execute(text("DELETE FROM content_index_dirty WHERE tenant_id = ANY(:t)"), {"t": list(TS)})
        _alembic("upgrade", "0058_media_status")
        assert {"origin", "release", "language", "providers"} <= columns(admin_engine)
        with admin_engine.connect() as c:
            for t in TS:
                got = {(r[0], r[1]) for r in c.execute(text("SELECT kind, ref FROM content_index_dirty WHERE tenant_id=:t"), {"t": t})}
                assert got == {("run", ids[t][0]), ("automation_run", ids[t][1])}
            assert all(tuple(r) == (True, True) for r in c.execute(text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = ANY(:n)"), {"n": list(FORCED)}))
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            for table in (*FORCED, "content_index"):
                c.execute(text(f"DELETE FROM {table} WHERE tenant_id = ANY(:t)"), {"t": list(TS)})
        drop_m44_rows(admin_engine)
        _alembic("upgrade", "head")
