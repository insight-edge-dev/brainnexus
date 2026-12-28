"""Read-only watchdog state for the API (/sandbox/v1/watchdog/state). DB-free: the state files are built in
tmp_path with the watchdog's own writer (as the independent watchdog process would), the environment is
monkeypatched, and the app is built without touching Postgres (authentication only).

Covers: MISSING / INVALID / STALE / OK reported honestly (staleness from the file's own timestamps), the
allowlist (no probe targets, hosts, named humans, paths, reasons), bounded reads, the file never written,
the path only from the environment, client principals refused, and the watchdog's independence."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path

import pytest

import brain_nexus
from brain_nexus.analytics.watchdog import heartbeat, incident, notify, registry
from brain_nexus.analytics.watchdog.store import WatchdogStore
from brain_nexus.sandbox import watchdog_router as wr
from brain_nexus.tests.wire_rules import wire_errors

T0 = 1_800_000_000_000  # fixed synthetic clock (ms)
SINKS = [notify.MockSink("test")]
SRC = Path(brain_nexus.__file__).resolve().parent


def _svc(service_id="backend-api", cadence=15, grace=15, scope="global"):
    return registry.ExpectedService.from_config({
        "service_id": service_id, "target": "http://127.0.0.1:8000/healthz", "cadence_s": cadence,
        "grace_s": grace, "start_delay_s": 0, "owner_role": "L01 guardian on-call (named owner PENDING)",
        "severity": "SEV1", "scope": scope, "escalation": ["L01 lane lead (PENDING)"], "ack_timeout_s": 300})


def _state(tmp_path: Path, beat_at: int | None = T0, services=None,
           registered_at: int = T0 - 60_000) -> tuple[Path, WatchdogStore]:
    path = tmp_path / "wd" / "watchdog.sqlite"
    store = WatchdogStore(path)
    for s in services if services is not None else [_svc()]:
        registry.register(store, s, actor="watchdog-config", now_ms=registered_at)
    if beat_at is not None and (services is None or services):
        heartbeat.record(store, "backend-api", at_ms=beat_at, source="probe")
    return path, store


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# ---- honest status -------------------------------------------------------------------------------------------
def test_missing_when_not_configured_or_absent(tmp_path):
    out = wr.read_watchdog_state(None, T0)
    assert out["status"] == "MISSING" and "not configured" in out["reason"] and out["services"] == []
    assert wr.read_watchdog_state("", T0)["status"] == "MISSING"
    gone = wr.read_watchdog_state(str(tmp_path / "nope.sqlite"), T0)
    assert gone["status"] == "MISSING" and str(tmp_path) not in json.dumps(gone)  # the path is never echoed
    assert not (tmp_path / "nope.sqlite").exists()  # nothing was created


def test_ok_then_stale_from_the_files_own_timestamps(tmp_path):
    path, _ = _state(tmp_path)
    ok = wr.read_watchdog_state(str(path), T0 + 10_000)
    assert ok["status"] == "OK" and ok["stale_after_s"] == 30 and ok["age_s"] == 10.0, ok
    assert ok["last_activity_at"] == "2027-01-15T08:00:00.000Z" and ok["frozen"] is False
    assert ok["services"] == [{"service_id": "backend-api", "scope": "global", "cadence_s": 15, "grace_s": 15,
                               "state": "OK", "last_heartbeat_at": "2027-01-15T08:00:00.000Z"}]
    os.utime(path, None)  # a fresh mtime does not make an old state current
    stale = wr.read_watchdog_state(str(path), T0 + 31_000)
    assert stale["status"] == "STALE" and "may not be running" in stale["reason"], stale
    assert stale["services"][0]["state"] == "STALE_HEARTBEAT" and not wire_errors(stale)


def test_stale_window_is_the_longest_registered_cadence_plus_grace(tmp_path):
    path, _ = _state(tmp_path, services=[_svc(), _svc("frontend-web", cadence=30, grace=30)])
    out = wr.read_watchdog_state(str(path), T0 + 45_000)
    assert out["status"] == "OK" and out["stale_after_s"] == 60
    assert {s["service_id"]: s["state"] for s in out["services"]} == {"backend-api": "STALE_HEARTBEAT",
                                                                        "frontend-web": "ABSENT_INITIAL_HEARTBEAT"}


def test_invalid_without_services_and_stale_when_the_watchdog_stopped_writing(tmp_path):
    path = tmp_path / "empty.sqlite"
    WatchdogStore(path)  # schema only: no service definitions
    empty = wr.read_watchdog_state(str(path), T0)
    assert empty["status"] == "INVALID" and "no registered service" in empty["reason"]
    path2, _ = _state(tmp_path / "b", beat_at=None)  # registered at T0-60s, no heartbeat yet
    fresh = wr.read_watchdog_state(str(path2), T0 - 50_000)
    assert fresh["status"] == "OK" and fresh["services"][0]["state"] == "AWAITING_FIRST", fresh
    late = wr.read_watchdog_state(str(path2), T0)
    assert late["status"] == "STALE" and late["services"][0]["state"] == "ABSENT_INITIAL_HEARTBEAT", late


@pytest.mark.parametrize("content", [b'{"status": "OK"}', b"", b"SQLite format 2\x00" + b"\x00" * 200])
def test_invalid_for_a_file_that_is_not_a_watchdog_state(tmp_path, content):
    p = tmp_path / "state.json"
    p.write_bytes(content)
    out = wr.read_watchdog_state(str(p), T0)
    assert out["status"] == "INVALID" and "SQLite header" in out["reason"], out


def test_invalid_for_a_directory_an_oversized_or_a_corrupt_file(tmp_path, monkeypatch):
    assert wr.read_watchdog_state(str(tmp_path), T0)["status"] == "INVALID"
    path, _ = _state(tmp_path)
    monkeypatch.setattr(wr, "MAX_STATE_BYTES", 1024)
    big = wr.read_watchdog_state(str(path), T0)
    assert big["status"] == "INVALID" and "read bound" in big["reason"]
    monkeypatch.undo()
    bad = tmp_path / "corrupt.sqlite"
    bad.write_bytes(wr.SQLITE_MAGIC + b"\xff" * 4096)
    out = wr.read_watchdog_state(str(bad), T0)
    assert out["status"] == "INVALID" and "could not be read" in out["reason"]


def test_the_journal_of_a_long_time_is_still_read(tmp_path):
    """The heartbeats are never deleted. After some weeks a working watchdog was called unreadable, and that is a critical alarm."""
    path, store = _state(tmp_path)
    with store.tx() as c:  # a hundred days of one service every 15 seconds
        c.execute("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 600000)"
                  " INSERT INTO heartbeats (service_id, at_ms, source) SELECT 'backend-api', ? - i * 15000, 'probe' FROM n", (T0,))
    assert path.stat().st_size > 32 * 1024 * 1024  # the old limit
    began = time.perf_counter()
    out = wr.read_watchdog_state(str(path), T0 + 10_000)
    assert out["status"] == "OK" and out["services"][0]["last_heartbeat_at"] == "2027-01-15T08:00:00.000Z", out["reason"]
    assert time.perf_counter() - began < 1  # through the index, not through every row


def test_invalid_for_values_outside_the_allowlist_and_a_future_timestamp(tmp_path):
    path, _ = _state(tmp_path)
    with sqlite3.connect(path) as c:  # a tampered row: never passed through
        c.execute("UPDATE services SET scope='global; token=abc' WHERE service_id='backend-api'")
    out = wr.read_watchdog_state(str(path), T0)
    assert out["status"] == "INVALID" and out["services"] == [] and "token" not in json.dumps(out)
    path2, _ = _state(tmp_path / "f", beat_at=T0 + 3_600_000)
    fut = wr.read_watchdog_state(str(path2), T0)
    assert fut["status"] == "INVALID" and "future" in fut["reason"]
    path3, store3 = _state(tmp_path / "g", beat_at=T0)
    svc = registry.services(store3)[0]
    incident.open_or_suppress(store3, SINKS, service=svc, kind="STALE_HEARTBEAT", at_ms=T0, detail={})
    with sqlite3.connect(path3) as c:
        c.execute("UPDATE freezes SET actions='[\"publish\", \"rm -rf\"]'")
    assert wr.read_watchdog_state(str(path3), T0)["status"] == "INVALID"


# ---- allowlist, bounds, read-only ---------------------------------------------------------------------------
def test_only_allowlisted_fields_and_no_humans_targets_or_paths(tmp_path):
    path, store = _state(tmp_path)
    svc = registry.services(store)[0]
    _, iid = incident.open_or_suppress(store, SINKS, service=svc, kind="STALE_HEARTBEAT", at_ms=T0, detail={})
    incident.ack(store, SINKS, iid, actor="Jordan Example-Operator", eta="30m", at_ms=T0 + 1_000)
    before = _sha(path)
    out = wr.read_watchdog_state(str(path), T0 + 2_000)
    assert _sha(path) == before  # the state file itself is never written
    blob = json.dumps(out)
    for leaked in ("127.0.0.1", "healthz", "Jordan", "Operator", "30m", tmp_path.name, "watchdog.sqlite",
                   "L01", "mock", "receipt", "pid", "token"):
        assert leaked not in blob, leaked
    assert out["status"] == "OK" and out["frozen"] is True and not wire_errors(out)
    assert out["open_incidents"] == [{"incident_id": iid, "service_id": "backend-api", "scope": "global",
                                      "kind": "STALE_HEARTBEAT", "severity": "SEV1", "status": "ACKED",
                                      "escalation_level": 0, "acknowledged": True, "service_recovered": False,
                                      "opened_at": "2027-01-15T08:00:00.000Z"}]
    assert out["active_freezes"] == [{"scope": "global", "incident_id": iid,
                                      "actions": ["approval_decision", "publish", "schedule"],
                                      "frozen_at": "2027-01-15T08:00:00.000Z"}]
    assert wr.WatchdogStateOut.model_validate(out).status == "OK"


def test_reads_are_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(wr, "MAX_ROWS", 2)
    svcs = [_svc(f"svc-{i}") for i in range(4)] + [_svc()]
    path, _ = _state(tmp_path, services=svcs)
    out = wr.read_watchdog_state(str(path), T0)
    assert len(out["services"]) == 2 and out["truncated"] is True


# ---- API ------------------------------------------------------------------------------------------------------
@pytest.fixture
def api(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("BN_PROTO_AUDIT_HMAC_KEY", os.environ.get("BN_PROTO_AUDIT_HMAC_KEY") or secrets.token_hex(32))
    monkeypatch.setenv("BN_PROTO_APP_PASSWORD", os.environ.get("BN_PROTO_APP_PASSWORD") or "db-free-test-only")
    from brain_nexus.app import create_app
    from brain_nexus.config.settings import load_settings
    from brain_nexus.core.authz import DevTokenAuthenticator

    ops, cli, team = (secrets.token_urlsafe(32) for _ in range(3))
    table = {ops: {"actor_id": "actor-wd-ops", "roles": ["platform_admin"], "tenant_id": "platform-operator",
                   "brand_id": None, "human": True},
             team: {"actor_id": "actor-wd-team", "roles": ["tenant_admin"], "tenant_id": "tenant-a", "brand_id": None,
                    "human": True},
             cli: {"actor_id": "actor-wd-client", "roles": ["client_viewer"], "tenant_id": "tenant-a",
                   "brand_id": "brand-a1"}}
    app = create_app(settings=load_settings(), authn=DevTokenAuthenticator(table))  # no DB is opened here
    return TestClient(app), {"Authorization": f"Bearer {ops}"}, {"Authorization": f"Bearer {cli}"}, {"Authorization": f"Bearer {team}"}


def test_api_internal_only_and_path_only_from_the_environment(api, tmp_path, monkeypatch):
    client, ops, cli, team = api
    url = "/sandbox/v1/watchdog/state"
    monkeypatch.delenv(wr.WATCHDOG_ENV, raising=False)
    assert client.get(url).status_code == 401
    assert client.get(url, headers=cli).status_code == 403  # client principals see no internal records
    assert client.get(url, headers=team).json()["error_code"] == "PLATFORM_ONLY"  # nor the team of a client (Mission 45)
    r = client.get(url, headers=ops)
    assert r.status_code == 200 and r.json()["status"] == "MISSING"
    now = int(time.time() * 1000)  # the API reads against the real clock
    path, _ = _state(tmp_path, beat_at=now, registered_at=now - 5_000)
    decoy = tmp_path / "decoy.sqlite"
    monkeypatch.setenv(wr.WATCHDOG_ENV, str(path))
    r = client.get(url, headers=ops, params={"path": str(decoy), "state": str(decoy)})  # ignored
    body = r.json()
    assert r.status_code == 200 and body["status"] == "OK" and body["services"][0]["service_id"] == \
        "backend-api", body
    assert not decoy.exists() and str(tmp_path) not in r.text and not wire_errors(body)
    assert client.post(url, headers=ops).status_code == 405  # nothing to write


def test_watchdog_stays_independent_and_the_router_never_writes_or_signals():
    for f in (SRC / "analytics" / "watchdog").glob("*.py"):
        imports = re.findall(r"^\s*(?:from|import)\s+(brain_nexus[\w.]*)", f.read_text(encoding="utf-8"), re.M)
        assert all(m.startswith("brain_nexus.analytics.watchdog") for m in imports), (f.name, imports)
    code = (SRC / "sandbox" / "watchdog_router.py").read_text(encoding="utf-8")
    code = code.split('"""', 2)[2]  # skip the module docstring
    for forbidden in ("INSERT", "UPDATE ", "DELETE", "DROP", "os.kill", "subprocess", "import signal",
                      "WatchdogStore", ".write(", "write_text", "write_bytes", "unlink", "request.query"):
        assert forbidden not in code, forbidden
    assert "mode=ro" in code and "query_only" in code
