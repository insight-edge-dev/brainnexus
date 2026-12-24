"""Migration 0047 (Mission 43): round trip with rows present, forced RLS, append-only records and pinned flags."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

PREV, HEAD = "0046_media_rights_decisions", "0047_intelligence_operations"
BR, BR2 = "m43-0047-brand", "m43-0047-other"
TABLES = ("knowledge_chunks", "knowledge_documents", "content_requests", "learning_shadow_runs", "learning_canaries",
          "learning_canary_samples", "drift_alerts")


@pytest.fixture(scope="module")
def rows(admin_engine):
    tag = uuid.uuid4().hex[:8]
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:a, :t, 'M43 0047'), (:b, :u, 'M43 0047 other') ON CONFLICT DO NOTHING"),
                  {"a": BR, "b": BR2, "t": T1, "u": T2})
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES ('platform-operator', 'Platform operator')"
                       " ON CONFLICT DO NOTHING"))
        node = c.execute(text("INSERT INTO taxonomy_nodes (tenant_id, level, slug, name, created_by, updated_by) VALUES"
                              " ('platform-operator', 'industry', :s, 'M43', 'm43', 'm43') RETURNING node_id"),
                         {"s": f"m43-{tag}"}).scalar_one()
        src = c.execute(text(
            "INSERT INTO knowledge_sources (tenant_id, level, node_id, name, source_type, collector, permission_basis,"
            " synthetic, created_by) VALUES (:t, 'client', :n, 'm43 doc', 'document', 'document_upload',"
            " 'client_supplied', false, 'm43') RETURNING source_id"), {"t": T1, "n": node}).scalar_one()
    return {"node": node, "src": src}


def test_round_trip_keeps_sources_and_restores_everything(settings, admin_engine, rows):
    q = text("SELECT collector, source_type, status FROM knowledge_sources WHERE source_id=:s")
    try:
        _alembic("downgrade", PREV)
        assert bootstrap.current_revision(settings) == PREV
        with admin_engine.connect() as c:
            assert tuple(c.execute(q, {"s": rows["src"]}).one()) == ("manual", "manual_entry", "paused")
            assert c.execute(text("SELECT count(*) FROM pg_class WHERE relname = ANY(:n)"), {"n": list(TABLES)}
                             ).scalar() == 0
            assert c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE oid='knowledge_sources'::regclass")
                             ).scalar() is True  # the mapping lifted FORCE only for itself
        _alembic("upgrade", HEAD)
    finally:
        _alembic("upgrade", "head")
    with admin_engine.connect() as c:
        for t in TABLES:
            assert tuple(c.execute(text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid ="
                                        " CAST(:t AS regclass)"), {"t": t}).one()) == (True, True), t


def test_content_requests_are_brand_scoped_and_immutable(db, rows):
    ins = ("INSERT INTO content_requests (tenant_id, brand_id, topic, idempotency_key, requested_by) VALUES"
           " (:t, :b, 'A topic', :k, 'm43') RETURNING request_id")
    with db.scoped(T1, BR) as c:
        rid = c.execute(text(ins), {"t": T1, "b": BR, "k": uuid.uuid4().hex}).scalar_one()
    with db.scoped(T2) as c:
        assert c.execute(text("SELECT count(*) FROM content_requests WHERE request_id=:r"), {"r": rid}).scalar() == 0
    for sql in ("UPDATE content_requests SET topic='Other topic' WHERE request_id=:r",
                "UPDATE content_requests SET run_id=gen_random_uuid() WHERE request_id=:r",
                "DELETE FROM content_requests WHERE request_id=:r"):
        with pytest.raises(DBAPIError), db.scoped(T1, BR) as c:
            c.execute(text(sql), {"r": rid})
    with pytest.raises(DBAPIError), db.scoped(T1) as c:  # a brand of another client
        c.execute(text(ins), {"t": T1, "b": BR2, "k": uuid.uuid4().hex})
    with db.scoped(T1, BR) as c:
        c.execute(text("UPDATE content_requests SET status='CANCELLED', decided_by='m43', decided_at=now() WHERE"
                       " request_id=:r"), {"r": rid})
    with pytest.raises(DBAPIError), db.scoped(T1, BR) as c:  # final
        c.execute(text("UPDATE content_requests SET status='ACCEPTED' WHERE request_id=:r"), {"r": rid})


def test_learning_guard_records_pin_no_promotion(db, rows):
    with pytest.raises(DBAPIError), db.scoped(T1, BR) as c:
        c.execute(text("INSERT INTO drift_alerts (tenant_id, scope_level, brand_id, metric_key, method, reference,"
                       " current, statistic, threshold, severity, window_key, created_by, auto_action) VALUES (:t,"
                       " 'brand', :b, 'quality.score', 'psi', '{}', '{}', 1, 0.2, 'warning', 'w', 'm43', true)"),
                  {"t": T1, "b": BR})
    with db.scoped(T1, BR) as c:
        c.execute(text("INSERT INTO drift_alerts (tenant_id, scope_level, brand_id, metric_key, method, reference,"
                       " current, statistic, threshold, severity, window_key, created_by) VALUES (:t, 'brand', :b,"
                       " 'quality.score', 'psi', '{}', '{}', 1, 0.2, 'warning', :w, 'm43')"),
                  {"t": T1, "b": BR, "w": uuid.uuid4().hex})
    with db.scoped(T2) as c:
        assert c.execute(text("SELECT count(*) FROM drift_alerts WHERE brand_id=:b"), {"b": BR}).scalar() == 0
