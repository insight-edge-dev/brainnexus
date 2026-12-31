"""T22 watchdog foundation (sandbox, pre-T00): detection, dedup, escalation, freeze, human reset, mock sinks,
process independence and a real out-of-process outage drill. No primary DB is used here.

Pack-required tests: no initial heartbeat → incident · stale heartbeat → incident · primary api+workers+DB all
stopped → watchdog still detects · missed ack → escalation · duplicate incident suppressed · open incident
freezes scope + pending approvals; publish intent in frozen scope denied · reset requires named human ·
a sink that carries a value or is not known → refuse (Telegram and webhook: test_m48_watchdog_delivery.py) · synthetic incident receipts rejected as gate evidence.
"""

from __future__ import annotations

import json
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

import brain_nexus
from brain_nexus.analytics.watchdog import detector, escalation, freeze, heartbeat, incident, notify, registry
from brain_nexus.analytics.watchdog.__main__ import load_config, main
from brain_nexus.analytics.watchdog.store import WatchdogStore
from brain_nexus.core.evidence import validate_gate_evidence

T0 = 1_800_000_000_000  # fixed synthetic clock (ms)
SINKS = [notify.MockSink("test")]
SRC_ROOT = str(Path(brain_nexus.__file__).resolve().parents[1])


def _env() -> dict[str, str]:
    import os

    return {**os.environ, "PYTHONPATH": SRC_ROOT}


def svc(**over) -> registry.ExpectedService:
    base = dict(service_id="backend-api", target="http://127.0.0.1:9/healthz", cadence_s=10, grace_s=5,
                start_delay_s=30, owner_role="L01 on-call", severity="SEV1", scope="tenant-a/brand-a1",
                escalation=("L01 lead", "L00 lead"), ack_timeout_s=60)
    base.update(over)
    return registry.ExpectedService(**base)


@pytest.fixture
def store() -> WatchdogStore:
    return WatchdogStore(":memory:")


def _registered(store, **over):
    registry.register(store, svc(**over), actor="test-config", now_ms=T0)
    return registry.get(store, over.get("service_id", "backend-api"))


# ---- registry -----------------------------------------------------------------------------------
def test_registration_is_before_startup_and_immutable(store):
    assert registry.register(store, svc(), actor="cfg", now_ms=T0) is True
    assert registry.register(store, svc(), actor="cfg", now_ms=T0 + 5) is False  # identical: no-op
    with pytest.raises(registry.RegistrationConflict):
        registry.register(store, svc(cadence_s=99), actor="cfg", now_ms=T0)
    with pytest.raises(heartbeat.UnknownService):
        heartbeat.record(store, "never-registered", at_ms=T0, source="probe")
    assert store.events("heartbeat.rejected")[0]["payload"]["service_id"] == "never-registered"
    s = registry.get(store, "backend-api")
    assert s["start_time_ms"] == T0 + 30_000 and s["escalation"] == ["L01 lead", "L00 lead"]


@pytest.mark.parametrize("over", [dict(target="http://10.0.0.5/healthz"), dict(target="file:///etc/passwd"),
                                  dict(service_id="Bad Id"), dict(scope="../x"), dict(severity="P0"),
                                  dict(escalation=()), dict(cadence_s=0)])
def test_registration_validation(store, over):
    with pytest.raises(registry.RegistrationError):
        registry.register(store, svc(**over), actor="cfg", now_ms=T0)


# ---- detection + dedup --------------------------------------------------------------------------
def test_absent_initial_heartbeat_opens_incident_and_freezes_scope(store):
    _registered(store)
    deadline = T0 + 30_000 + 15_000
    assert detector.evaluate(store, SINKS, deadline) == []  # exactly at the deadline: not yet
    out = detector.evaluate(store, SINKS, deadline + 1)
    assert len(out) == 1 and out[0]["kind"] == detector.ABSENT_INITIAL and out[0]["opened"]
    inc = incident.incidents(store)[0]
    assert (inc["severity"], inc["owner_role"], inc["eta"], inc["status"]) == ("SEV1", "L01 on-call", "PENDING", "OPEN")
    assert [f["scope"] for f in freeze.active(store)] == ["tenant-a/brand-a1"]


def test_stale_heartbeat_opens_incident(store):
    _registered(store)
    heartbeat.record(store, "backend-api", at_ms=T0 + 1_000, source="probe")
    assert detector.evaluate(store, SINKS, T0 + 16_000) == []
    out = detector.evaluate(store, SINKS, T0 + 16_001)
    assert out[0]["kind"] == detector.STALE and out[0]["opened"]


def test_duplicate_incident_suppressed(store):
    _registered(store)
    first = detector.evaluate(store, SINKS, T0 + 60_000)
    for k in range(1, 6):
        again = detector.evaluate(store, SINKS, T0 + 60_000 + k * 5_000)
        assert again[0]["incident_id"] == first[0]["incident_id"] and again[0]["opened"] is False
    incs = incident.incidents(store)
    assert len(incs) == 1 and incs[0]["suppressed_count"] == 5
    assert [r["event"] for r in notify.receipts(store)] == ["incident.opened"]  # suppressed repeats stay quiet
    with pytest.raises(sqlite3.IntegrityError):  # the store itself refuses a second active incident
        with store.tx() as c:
            c.execute("INSERT INTO incidents (incident_id, dedup_key, service_id, scope, kind, severity, owner_role,"
                      " status, opened_at_ms) VALUES ('x', ?, 'backend-api', 's', 'k', 'SEV1', 'o', 'OPEN', 1)",
                      (incs[0]["dedup_key"],))


# ---- escalation ---------------------------------------------------------------------------------
def test_missed_ack_escalates_up_the_chain_then_exhausts(store):
    _registered(store)
    t = T0 + 60_000
    iid = detector.evaluate(store, SINKS, t)[0]["incident_id"]
    assert escalation.escalate_due(store, SINKS, t + 59_999) == []
    assert escalation.escalate_due(store, SINKS, t + 60_000)[0]["level"] == 1
    assert escalation.escalate_due(store, SINKS, t + 120_000)[0]["level"] == 2
    assert escalation.escalate_due(store, SINKS, t + 180_000)[0]["exhausted"] is True
    assert escalation.escalate_due(store, SINKS, t + 240_000) == []  # exhausted is journalled once
    roles = [r["target_role"] for r in notify.receipts(store, iid)]
    assert roles == ["L01 on-call", "L01 lead", "L00 lead"]
    assert incident.incidents(store)[0]["status"] == "OPEN"  # escalation never acks or resolves


def test_ack_stops_escalation_and_sets_human_eta(store):
    _registered(store)
    iid = detector.evaluate(store, SINKS, T0 + 60_000)[0]["incident_id"]
    incident.ack(store, SINKS, iid, actor="Asha Verma", eta="45m (synthetic drill)", at_ms=T0 + 61_000)
    assert escalation.escalate_due(store, SINKS, T0 + 600_000) == []
    inc = incident.incidents(store)[0]
    assert (inc["status"], inc["acked_by"], inc["eta"]) == ("ACKED", "Asha Verma", "45m (synthetic drill)")


# ---- freeze + human reset -----------------------------------------------------------------------
def test_open_incident_freezes_publish_and_pending_approvals(store):
    _registered(store)
    assert freeze.check(store, "tenant-a/brand-a1/prop-1", "publish").allowed is True
    detector.evaluate(store, SINKS, T0 + 60_000)
    for action in ("publish", "schedule", "approval_decision", "something_new"):
        d = freeze.check(store, "tenant-a/brand-a1/prop-1", action)
        assert d.allowed is False and d.incident_ids
    assert freeze.check(store, "tenant-a/brand-a2", "publish").allowed is True  # other brand unaffected
    assert freeze.check(store, "tenant-b/brand-b1", "publish").allowed is True


def test_global_scope_freezes_everything(store):
    _registered(store, scope="global")
    detector.evaluate(store, SINKS, T0 + 60_000)
    assert freeze.check(store, "tenant-b/brand-b1", "publish").allowed is False


@pytest.mark.parametrize("actor", ["", "agent:A47", "watchdog", "system", "auto-reset", "root", "x", "admin",
                                   "Claude", "Claude Opus", "AI assistant", "GPT runner"])
def test_reset_and_ack_require_named_human(store, actor):
    _registered(store)
    iid = detector.evaluate(store, SINKS, T0 + 60_000)[0]["incident_id"]
    heartbeat.record(store, "backend-api", at_ms=T0 + 70_000, source="probe")
    with pytest.raises(incident.HumanRequired):
        incident.reset(store, SINKS, iid, actor=actor, reason="service back after drill", at_ms=T0 + 80_000)
    with pytest.raises(incident.HumanRequired):
        incident.ack(store, SINKS, iid, actor=actor, eta="10m", at_ms=T0 + 80_000)
    assert freeze.check(store, "tenant-a/brand-a1", "publish").allowed is False


def test_reset_refused_until_recovery_then_releases_freeze(store):
    _registered(store)
    iid = detector.evaluate(store, SINKS, T0 + 60_000)[0]["incident_id"]
    with pytest.raises(incident.IncidentError, match="not recovered"):
        incident.reset(store, SINKS, iid, actor="Asha Verma", reason="looks fine", at_ms=T0 + 61_000)
    heartbeat.record(store, "backend-api", at_ms=T0 + 70_000, source="probe")
    inc = incident.incidents(store)[0]
    assert inc["service_recovered_at_ms"] == T0 + 70_000 and inc["status"] == "OPEN"  # never auto-resolved
    assert freeze.check(store, "tenant-a/brand-a1", "publish").allowed is False
    incident.reset(store, SINKS, iid, actor="Asha Verma", reason="service recovered; drill closed", at_ms=T0 + 80_000)
    assert freeze.check(store, "tenant-a/brand-a1", "publish").allowed is True
    assert incident.incidents(store, unresolved_only=True) == []
    fr = store.rows("SELECT released_by FROM freezes")
    assert fr == [{"released_by": "Asha Verma"}]
    # a later outage opens a NEW incident (dedup only applies while one is unresolved)
    again = detector.evaluate(store, SINKS, T0 + 200_000)
    assert again[0]["opened"] and again[0]["incident_id"] != iid


# ---- notifications ------------------------------------------------------------------------------
@pytest.mark.parametrize("cfg", [[{"kind": "email", "name": "ops"}], [{"kind": "webhook"}],
                                 [{"kind": "mock", "url": "https://hooks.example.invalid/x"}],
                                 [{"kind": "mock", "token": "abc"}], [{"kind": "whatsapp"}], []])
def test_real_or_secret_bearing_sinks_refused(cfg):
    with pytest.raises(notify.RealSinkRefused):
        notify.build_sinks(cfg)


def test_mock_receipts_are_synthetic_and_rejected_as_gate_evidence(store):
    _registered(store)
    detector.evaluate(store, SINKS, T0 + 60_000)
    rec = notify.receipts(store)
    assert rec and all(r["synthetic"] is True and r["delivered_externally"] is False for r in rec)
    assert validate_gate_evidence(rec) == (False, "SYNTHETIC_EVIDENCE")


def test_journal_and_heartbeats_are_append_only(store):
    _registered(store)
    heartbeat.record(store, "backend-api", at_ms=T0, source="probe")
    for sql in ("UPDATE events SET kind='x'", "DELETE FROM events", "UPDATE heartbeats SET at_ms=0",
                "DELETE FROM heartbeats"):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            with store.tx() as c:
                c.execute(sql)


def test_dev_config_is_valid_and_mock_only():
    cfg = load_config(str(Path(__file__).resolve().parents[5] / "infra" / "watchdog" / "dev.json"))
    assert {s.service_id for s in cfg["_services"]} == {"backend-api", "frontend-web", "temporal-ui"}
    assert all(isinstance(s, notify.MockSink) for s in cfg["_sinks"])
    for s in cfg["_services"]:
        s.validate()


# ---- independence + out-of-process outage drill -------------------------------------------------
def test_watchdog_imports_no_primary_stack():
    code = ("import sys, brain_nexus.analytics.watchdog.__main__ as m; "
            "bad = [x for x in ('sqlalchemy','temporalio','fastapi','psycopg','pydantic','langgraph',"
            "'brain_nexus.core','brain_nexus.sandbox','brain_nexus.workflows','brain_nexus.memory') "
            "if any(k == x or k.startswith(x + '.') for k in sys.modules)]; print(bad)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=True,
                         env=_env())
    assert out.stdout.strip() == "[]"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_total_primary_outage_detected_by_separate_process(tmp_path):
    """Every registered primary target is down (closed loopback ports stand in for api, workers' host and DB);
    the watchdog runs as its own OS process with its own state file and still opens incidents."""
    dead = [_free_port() for _ in range(3)]
    cfg = {"tick_s": 1, "sinks": [{"kind": "mock", "name": "drill"}], "services": [
        {"service_id": name, "target": f"http://127.0.0.1:{p}/healthz", "cadence_s": 1, "grace_s": 1,
         "start_delay_s": 0, "owner_role": "L01 on-call", "severity": "SEV1", "scope": "global",
         "escalation": ["L01 lead"], "ack_timeout_s": 60}
        for name, p in zip(("backend-api", "temporal-worker", "primary-db"), dead, strict=True)]}
    cfg_path, state = tmp_path / "wd.json", tmp_path / "wd.sqlite"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    port = _free_port()
    proc = subprocess.Popen([sys.executable, "-m", "brain_nexus.analytics.watchdog", "run", "--config", str(cfg_path),
                             "--state", str(state), "--port", str(port)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=_env())
    try:
        deadline = time.time() + 30
        body: dict = {}
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as r:
                    body = json.loads(r.read())
                if len(body.get("open_incidents", [])) == 3:
                    break
            except OSError:
                pass
            time.sleep(0.5)
        assert proc.poll() is None, proc.stderr.read() if proc.stderr else ""
        assert {i["service_id"] for i in body["open_incidents"]} == {"backend-api", "temporal-worker", "primary-db"}
        assert body["monitoring_only"] is True and body["auto_restart"] is False
        assert body["active_freezes"] and body["active_freezes"][0]["scope"] == "global"
        req = urllib.request.Request(f"http://127.0.0.1:{port}/", method="POST", data=b"{}")
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=2)
        assert e.value.code == 405  # status page is read-only
    finally:
        proc.terminate()
        proc.wait(timeout=15)
    # operator CLI against the same independent state file: named human only, reset refused until recovery
    iid = WatchdogStore(state).rows("SELECT incident_id FROM incidents WHERE service_id='backend-api'")[0]["incident_id"]
    assert main(["ack", iid, "--actor", "agent:A47", "--eta", "5m", "--state", str(state)]) == 2
    assert main(["ack", iid, "--actor", "Asha Verma", "--eta", "5m (drill)", "--state", str(state)]) == 0
    assert main(["reset", iid, "--actor", "Asha Verma", "--reason", "drill reset", "--state", str(state)]) == 2
