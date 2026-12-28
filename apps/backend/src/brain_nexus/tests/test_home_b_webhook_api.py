"""Home lane B (2026-12-21): authenticated HeyGen webhook route with DURABLE, tenant-scoped dedup (migration 0022).
Disposable test DB; no network. The secret is a runtime-built fake injected through the env var NAMED by config."""

from __future__ import annotations

import json
import secrets

import pytest
from sqlalchemy import text

from brain_nexus.connectors.heygen_webhook import MAX_BODY_BYTES, compute_signature
from brain_nexus.media import video_jobs as vj
from brain_nexus.sandbox.webhooks_router import DEFAULT_SECRET_ENV
from brain_nexus.tests.conftest import B1, T1, T2
from brain_nexus.tests.test_b8c_media_api import client  # noqa: F401 - module-scoped app fixture
from brain_nexus.tests.test_home_b_video_jobs_db import htask

SECRET = "whk-" + "Zq9" * 11  # fake, built at runtime
URL = f"/sandbox/v1/webhooks/heygen/{T1}"


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setenv(DEFAULT_SECRET_ENV, SECRET)


@pytest.fixture
def known_job(db):
    vid = "vw" + secrets.token_hex(5)
    with db.scoped(T1, B1) as conn:
        job = vj.VideoJobStore.insert(conn, tenant_id=T1, brand_id=B1, provider_id="heygen",
                                      key="media:video:test-webhook-" + secrets.token_hex(6), attempt=1, task=htask(),
                                      spec_sha256="e" * 64, bound_s=60, cost_bound=None, consent=None,
                                      workflow_id=None, run_id=None, correlation_id="c", actor_id="actor-a1",
                                      synthetic=False)
        job = vj.VideoJobStore.transition(conn, job, "SUBMITTED", cause="test", actor_id="actor-a1",
                                          provider_video_id=vid)
    return vid, job


def payload(vid, etype="avatar_video.success"):
    return json.dumps({"event_type": etype, "event_data": {"video_id": vid, "url": "https://files.example/x.mp4",
                                                           "callback_id": "cb"}}).encode()


def post(client, raw, *, sig=None, event_id=None, url=URL):  # noqa: F811
    h = {"content-type": "application/json", "x-heygen-event-id": event_id or "ev-" + secrets.token_hex(6)}
    if sig is not False:
        h["signature"] = sig or compute_signature(raw, SECRET)
    return client.post(url, content=raw, headers=h)


def audit_count(admin_engine, event_type, tenant=T1):
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t"
                              " AND event->'envelope'->>'event_type' = :e"), {"t": tenant, "e": event_type}
                         ).scalar_one()


def stored(admin_engine, event_id):
    with admin_engine.connect() as c:
        return c.execute(text("SELECT tenant_id, outcome, job_id FROM video_webhook_events WHERE event_id=:e"),
                         {"e": event_id}).all()


def test_signed_event_for_a_known_video_signals_once_and_replays_are_durable_noops(client, db, admin_engine,  # noqa: F811
                                                                                   known_job):
    vid, job = known_job
    raw, ev = payload(vid), "ev-" + secrets.token_hex(6)
    r = post(client, raw, event_id=ev)
    assert r.status_code == 200, r.text
    assert r.json() == {"outcome": "ACCEPTED", "event_id": ev, "acted": True, "signal_only": True,
                        "publish_effect": "NONE"}
    got = vj.VideoJobStore(db).get(T1, B1, str(job["job_id"]))
    assert got["last_signal"] == "success" and got["reconcile_requested_at"] and got["state"] == "SUBMITTED"
    for _ in range(3):  # HeyGen retries up to 5x with the same event id
        d = post(client, raw, event_id=ev)
        assert d.status_code == 200 and d.json()["outcome"] == "DUPLICATE" and d.json()["acted"] is False
    rows = stored(admin_engine, ev)
    assert len(rows) == 1 and rows[0][1] == "ACCEPTED"
    assert audit_count(admin_engine, "provider.webhook.duplicate") >= 3


def test_fail_event_is_a_signal_only(client, db, known_job):  # noqa: F811
    vid, job = known_job
    assert post(client, payload(vid, "avatar_video.fail")).json()["outcome"] == "ACCEPTED"
    got = vj.VideoJobStore(db).get(T1, B1, str(job["job_id"]))
    assert got["last_signal"] == "fail" and got["state"] == "SUBMITTED"  # state changes only after a status read


@pytest.mark.parametrize("sig,code", [(False, "WEBHOOK_SIGNATURE_INVALID"), ("0" * 64, "WEBHOOK_SIGNATURE_INVALID"),
                                      ("not-hex", "WEBHOOK_SIGNATURE_INVALID")])
def test_unsigned_or_wrongly_signed_deliveries_are_rejected_and_audited(client, admin_engine, known_job, sig,  # noqa: F811
                                                                        code):
    vid, _ = known_job
    before = audit_count(admin_engine, "provider.webhook.rejected")
    ev = "ev-" + secrets.token_hex(6)
    r = post(client, payload(vid), sig=sig, event_id=ev)
    assert r.status_code == 401 and r.json()["error_code"] == code
    assert audit_count(admin_engine, "provider.webhook.rejected") == before + 1
    assert stored(admin_engine, ev) == []  # an unauthenticated delivery never enters the dedup store


def test_signature_over_a_different_body_is_rejected(client, known_job):  # noqa: F811
    vid, _ = known_job
    raw = payload(vid)
    assert post(client, raw + b" ", sig=compute_signature(raw, SECRET)).status_code == 401


def test_unknown_video_and_ignored_events_are_stored_but_never_acted_on(client, admin_engine):  # noqa: F811
    ev = "ev-" + secrets.token_hex(6)
    r = post(client, payload("v-not-ours-" + secrets.token_hex(3)), event_id=ev)
    assert r.status_code == 200 and r.json()["outcome"] == "UNKNOWN_VIDEO" and r.json()["acted"] is False
    assert stored(admin_engine, ev)[0][1:] == ("UNKNOWN_VIDEO", None)
    ev2 = "ev-" + secrets.token_hex(6)
    assert post(client, payload("v1", "video_translate.success"), event_id=ev2).json()["outcome"] == "IGNORED_EVENT"


def test_cross_tenant_delivery_cannot_touch_another_tenants_job(client, db, admin_engine, known_job):  # noqa: F811
    vid, job = known_job
    ev = "ev-" + secrets.token_hex(6)
    r = post(client, payload(vid), event_id=ev, url=f"/sandbox/v1/webhooks/heygen/{T2}")
    assert r.status_code == 200 and r.json()["outcome"] == "UNKNOWN_VIDEO"
    assert stored(admin_engine, ev)[0][0] == T2
    assert vj.VideoJobStore(db).get(T1, B1, str(job["job_id"]))["last_signal"] is None
    # the same event id is independent per tenant (dedup is tenant-scoped)
    assert post(client, payload(vid), event_id=ev).json()["outcome"] == "ACCEPTED"


def test_fail_closed_paths(client, monkeypatch, admin_engine):  # noqa: F811
    raw = payload("v1")
    assert post(client, raw, url="/sandbox/v1/webhooks/heygen/tenant-does-not-exist").status_code == 404
    assert post(client, raw, url="/sandbox/v1/webhooks/heygen/..%2Fx").status_code == 404
    big = b"{" + b" " * (MAX_BODY_BYTES + 10) + b"}"
    assert post(client, big).status_code == 413
    assert client.post(URL, content=raw, headers={"signature": compute_signature(raw, SECRET)}).status_code == 400
    assert post(client, b"not json").status_code == 400
    monkeypatch.delenv(DEFAULT_SECRET_ENV)
    before = audit_count(admin_engine, "provider.webhook.rejected")
    r = post(client, raw)
    assert r.status_code == 503 and r.json()["error_code"] == "WEBHOOK_SECRET_NOT_CONFIGURED"
    assert audit_count(admin_engine, "provider.webhook.rejected") == before + 1
    assert SECRET not in r.text


def test_webhook_tables_are_append_only_and_tenant_scoped(db, client, known_job):  # noqa: F811
    from sqlalchemy.exc import DBAPIError

    vid, _ = known_job
    ev = "ev-" + secrets.token_hex(6)
    post(client, payload(vid), event_id=ev)
    with db.scoped(T2) as conn:
        assert conn.execute(text("SELECT count(*) FROM video_webhook_events WHERE event_id=:e AND tenant_id=:t"),
                            {"e": ev, "t": T1}).scalar_one() == 0
    with pytest.raises(DBAPIError):
        with db.scoped(T1) as conn:
            conn.execute(text("DELETE FROM video_webhook_events WHERE event_id=:e"), {"e": ev})
