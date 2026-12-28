"""Known issue 20: the studio's requests, files and receipts and the answers of repeated requests are rows of the database, seen
by every process of the API, and one request with a key works at a time in all of them (throwaway database, no network)."""

from __future__ import annotations

import json
import threading
import time
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.infra.db import Database
from brain_nexus.sandbox.api_state import ApiState
from brain_nexus.tests.conftest import B1, B2, B3, T1, T2


@pytest.fixture(autouse=True)
def as_before(admin_engine):
    """The records of these tests are not whole ones and nothing in the application deletes them: other tests of the same client must not read them."""
    ids = "SELECT tenant_id, kind, record_id FROM studio_records"
    with admin_engine.connect() as c:
        had = {tuple(r) for r in c.execute(text(ids))}
    yield
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))  # the table takes no deletion, only this throwaway one
        for t, k, i in {tuple(r) for r in c.execute(text(ids))} - had:
            c.execute(text("DELETE FROM studio_records WHERE tenant_id = :t AND kind = :k AND record_id = :i"), {"t": t, "k": k, "i": i})


@pytest.fixture
def two(db, settings):
    """Two API processes: nothing shared but the database."""
    other = Database(settings.app_dsn())
    yield ApiState(db), ApiState(other)
    other.dispose()


def test_a_second_process_knows_what_the_first_one_stored(two):
    a, b = two
    k = uuid.uuid4().hex
    a.put("request", T1, B1, k, {"request_id": k, "tenant_id": T1, "brand_id": B1})
    assert b.get("request", T1, B1, k)["request_id"] == k
    assert any(r.get("request_id") == k for r in b.all("request", T1, None))
    a.remember(T1, "op", k, "f" * 64, 202, {"z": 1, "a": [1, 2]})
    assert b.replay(T1, "op", k) == ("f" * 64, 202, {"z": 1, "a": [1, 2]})
    b.remember(T1, "op", k, "e" * 64, 500, {})  # the first answer stays
    assert a.replay(T1, "op", k)[1] == 202


def test_another_client_or_brand_reads_nothing(two):
    a, _b = two
    k = uuid.uuid4().hex
    a.put("asset", T1, B1, k, {"content": "private"})
    a.remember(T1, "op", k, "f" * 64, 200, {"private": True})
    assert a.get("asset", T2, B3, k) is None and a.get("asset", T1, B2, k) is None
    assert a.replay(T2, "op", k) is None
    assert not any(r.get("content") == "private" for r in (*a.all("asset", T2, None), *a.all("asset", T1, B2)))
    assert a.exists("asset", T2, k) and not a.exists("asset", T2, "unknown")  # refused, not "not found": as before


def test_what_is_stored_cannot_be_changed(two, db):
    a, _b = two
    k = uuid.uuid4().hex
    a.put("receipt", T1, B1, k, {"n": 1})
    for sql in ("UPDATE studio_records SET record='{}'", "DELETE FROM studio_records", "UPDATE api_replays SET status=500"):
        with pytest.raises(Exception, match="permission denied"), db.scoped(T1, B1) as c:
            c.execute(text(sql))


def test_one_request_with_a_key_works_at_a_time_in_all_processes(two):
    a, b = two
    key, order = uuid.uuid4().hex, []

    def second():
        with b.key_lock(T1, "op", key):
            order.append("second")

    with a.key_lock(T1, "op", key):
        t = threading.Thread(target=second)
        t.start()
        with b.key_lock(T1, "op", key + "x"), b.key_lock(T2, "op", key):  # another key, another client: no waiting
            pass
        time.sleep(0.5)
        order.append("first")
    t.join(20)
    assert order == ["first", "second"] and not a._threads and not b._threads


def test_the_state_file_of_an_older_version_is_taken_over_once_and_left_alone(db, tmp_path):
    k, day = uuid.uuid4().hex, "2026-12-01T10:00:00+00:00"
    f = tmp_path / "sandbox_state.json"
    f.write_text(json.dumps({
        "version": 1, "requests": {k: {"request_id": k, "tenant_id": T1, "brand_id": B1}}, "assets": {},
        "receipts": {k: {"receipt_id": k, "_tenant_id": T1, "brand_id": B1, "created_at": {"$datetime": day}}},
        "workflows": [{"id": k, "tenant_id": T1, "brand_id": B1}],
        "idempotency": [{"tenant_id": T1, "operation": "op", "key": k, "body_sha256": "a" * 64, "status": 200, "body": {"ok": 1}}]}),
        encoding="utf-8")
    was = f.read_bytes()
    for _start in range(2):
        s = ApiState(db, str(f))
        assert s.get("request", T1, B1, k) and s.replay(T1, "op", k) == ("a" * 64, 200, {"ok": 1})
        got = [r for r in s.all("receipt", T1, B1) if r.get("receipt_id") == k]
        assert len(got) == 1 and got[0]["created_at"].isoformat() == day
        assert [w["id"] for w in s.all("workflow", T1, B1)].count(k) == 1
    assert f.read_bytes() == was
    f.write_text('{"version": 9}', encoding="utf-8")
    with pytest.raises(RuntimeError, match="unsupported"):
        ApiState(db, str(f))
