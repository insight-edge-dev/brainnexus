"""Persistent-sandbox isolation, audit key rotation and sandbox state persistence (PROTOTYPE)."""

from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import datetime, timezone

import pytest
from psycopg import sql

from brain_nexus.config.settings import PERSISTENT_MARKER, SANDBOX_DB, TEST_DB, load_settings
from brain_nexus.core import audit
from brain_nexus.infra import bootstrap
from brain_nexus.sandbox.service import SandboxState

# ---- database targets and destructive guards --------------------------------------------------


def test_env_selects_distinct_targets(monkeypatch):
    monkeypatch.setenv("BN_ENV", "dev")
    dev = load_settings().db
    monkeypatch.setenv("BN_ENV", "test")
    test = load_settings().db
    assert dev == SANDBOX_DB and dev.persistent and dev.name == "bn_sandbox_dev"
    assert test == TEST_DB and not test.persistent
    assert {dev.name, dev.owner_role, dev.app_role}.isdisjoint({test.name, test.owner_role, test.app_role})


def test_destructive_setup_refuses_persistent_target(settings):
    with pytest.raises(bootstrap.DestructiveOperationRefused):
        bootstrap.recreate_database(replace(settings, db=SANDBOX_DB), "x" * 24)
    with pytest.raises(bootstrap.DestructiveOperationRefused):
        bootstrap.teardown(replace(settings, db=SANDBOX_DB))


def test_destructive_setup_needs_disposable_flag(settings, monkeypatch):
    monkeypatch.delenv("BN_TEST_PG_DISPOSABLE", raising=False)
    with pytest.raises(bootstrap.DestructiveOperationRefused, match="throwaway Postgres"):
        bootstrap.assert_disposable_cluster(settings)


def test_destructive_setup_refuses_cluster_with_persistent_db(settings, admin_engine, monkeypatch):
    """A cluster that holds any marked database (like the dev stack) is never a test cluster."""
    monkeypatch.setenv("BN_TEST_PG_DISPOSABLE", "1")
    bootstrap.assert_disposable_cluster(settings)  # the throwaway cluster passes
    name = "bn_guard_probe"
    with bootstrap._admin_conn(settings, settings.pg_admin_db or "postgres") as c, c.cursor() as cur:
        cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        cur.execute(sql.SQL("COMMENT ON DATABASE {} IS {}").format(sql.Identifier(name),
                                                                   sql.Literal(PERSISTENT_MARKER + " probe")))
    try:
        with pytest.raises(bootstrap.DestructiveOperationRefused, match=name):
            bootstrap.assert_disposable_cluster(settings)
        with pytest.raises(bootstrap.DestructiveOperationRefused):
            bootstrap.recreate_database(settings, os.environ["BN_PROTO_APP_PASSWORD"])
    finally:
        with bootstrap._admin_conn(settings, settings.pg_admin_db or "postgres") as c, c.cursor() as cur:
            cur.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
    bootstrap.assert_disposable_cluster(settings)


def test_reset_requires_double_confirmation(settings, monkeypatch):
    sandbox = replace(settings, env="dev", db=SANDBOX_DB)
    monkeypatch.delenv("BN_SANDBOX_RESET_CONFIRMED", raising=False)
    for confirm in (None, "", "bn_proto_test", SANDBOX_DB.name):
        with pytest.raises(bootstrap.DestructiveOperationRefused):
            bootstrap.reset_database(sandbox, confirm)
    monkeypatch.setenv("BN_SANDBOX_RESET_CONFIRMED", SANDBOX_DB.name)
    with pytest.raises(bootstrap.DestructiveOperationRefused):
        bootstrap.reset_database(sandbox, "wrong")
    with pytest.raises(bootstrap.DestructiveOperationRefused, match="only for the persistent"):
        bootstrap.reset_database(settings, TEST_DB.name)


def test_init_database_is_non_destructive(settings, admin_engine):
    """init on an existing DB creates nothing and keeps data and the app password."""
    from sqlalchemy import text

    with admin_engine.connect() as c:
        before = c.execute(text("SELECT count(*) FROM tenants")).scalar_one()
    created = bootstrap.init_database(settings, None)
    assert created == {"owner_role": False, "app_role": False, "database": False}
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM tenants")).scalar_one() == before


# ---- audit key rotation -------------------------------------------------------------------------

OLD, NEW = b"o" * 32, b"n" * 32


def _row(key, key_id, idx, prev, event, tenant="t1"):
    h = audit.record_hash(key, tenant_id=tenant, chain_index=idx, prev_hash=prev, event=event, key_id=key_id)
    return {"tenant_id": tenant, "chain_index": idx, "event": event, "prev_hash": prev, "record_hash": h,
            "key_id": key_id}


def _ev(event_type="x.event", detail=None):
    return {"envelope": {"event_type": event_type}, "detail": detail or {}}


def _rotated_chain(n_old=3, n_new=2):
    rows, prev = [], audit.GENESIS
    for i in range(1, n_old + 1):
        rows.append(_row(OLD, "dev-ephemeral", i, prev, _ev(detail={"i": i})))
        prev = rows[-1]["record_hash"]
    detail = audit.rotation_detail(rows, {"chain_valid": True, "verified_by": "test"})
    rows.append(_row(NEW, "sandbox-dev-1", n_old + 1, prev, _ev(audit.ROTATION_EVENT, detail)))
    prev = rows[-1]["record_hash"]
    for i in range(n_old + 2, n_old + 2 + n_new):
        rows.append(_row(NEW, "sandbox-dev-1", i, prev, _ev(detail={"i": i})))
        prev = rows[-1]["record_hash"]
    return rows


def test_rotation_anchors_retired_segment():
    rows = _rotated_chain()
    ok, why = audit.verify_chain_keys(rows, {"sandbox-dev-1": NEW})
    assert ok, why
    assert "retired key dev-ephemeral" in why
    assert audit.verify_chain_keys(rows, {"sandbox-dev-1": NEW, "dev-ephemeral": OLD}) == (True, "ok")


def test_rotation_detects_tampered_retired_row():
    rows = _rotated_chain()
    rows[1] = {**rows[1], "event": _ev(detail={"i": 999})}  # content edit, stored hashes untouched
    assert audit.verify_chain_keys(rows, {"sandbox-dev-1": NEW})[0] is False


def test_rotation_detects_deleted_or_reordered_retired_rows():
    rows = _rotated_chain()
    assert audit.verify_chain_keys(rows[1:], {"sandbox-dev-1": NEW})[0] is False
    swapped = [rows[1], rows[0], *rows[2:]]
    assert audit.verify_chain_keys(swapped, {"sandbox-dev-1": NEW})[0] is False


def test_unknown_key_without_rotation_record_fails():
    rows, prev = [], audit.GENESIS
    for i in range(1, 4):
        rows.append(_row(OLD, "dev-ephemeral", i, prev, _ev()))
        prev = rows[-1]["record_hash"]
    ok, why = audit.verify_chain_keys(rows, {"sandbox-dev-1": NEW})
    assert not ok and "no key-rotation record" in why
    rows.append(_row(NEW, "sandbox-dev-1", 4, prev, _ev("x.event")))  # plain row, not a rotation record
    assert audit.verify_chain_keys(rows, {"sandbox-dev-1": NEW})[0] is False


def test_forged_rotation_record_with_wrong_key_fails():
    rows = _rotated_chain()
    assert audit.verify_chain_keys(rows, {"sandbox-dev-1": b"z" * 32})[0] is False


# ---- sandbox state persistence ------------------------------------------------------------------


def test_state_file_round_trip(tmp_path):
    path = tmp_path / "state.json"
    s = SandboxState(str(path))
    s.requests["r1"] = {"request_id": "r1", "tenant_id": "t1", "brand_id": "b1"}
    s.assets["a1"] = {"asset_id": "a1", "content": "draft"}
    s.receipts["x1"] = {"receipt_id": "x1", "created_at": datetime(2026, 12, 18, 11, 0, 0, 123000, tzinfo=timezone.utc)}
    s.workflows.append({"id": "w1"})
    s.idempotency[("t1", "create_content_request", "k1")] = ("h", 202, {"request_id": "r1"})
    s.save()
    again = SandboxState(str(path))
    assert again.requests == s.requests and again.assets == s.assets and again.receipts == s.receipts
    assert again.workflows == s.workflows and again.idempotency == s.idempotency
    assert not (tmp_path / "state.json.tmp").exists()


def test_state_file_bad_version_stops_startup(tmp_path):
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"version": 99}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="unsupported"):
        SandboxState(str(path))
    assert json.loads(path.read_text(encoding="utf-8")) == {"version": 99}  # not overwritten


def test_state_in_memory_without_path(tmp_path):
    s = SandboxState(None)
    s.requests["r"] = {}
    s.save()  # no-op
    assert list(tmp_path.iterdir()) == []
