"""Home lane B (2026-12-21): durable presenter video jobs (migration 0022), DB-backed on the disposable test DB.

The real ``HeyGenAdapter`` runs only on scripted in-process transports (no socket, no key, no spend). Proves:
duplicate billable prevention (sequential and under parallel calls: one gateway submission), the deterministic
state machine through the gateway (COMPLETED / SUBMITTED / FAILED / REFUSED / HELD), consent at every submission
path incl. retries and mid-flight expiry, reconciliation by provider video id without re-submission, cancellation
semantics, provider provenance of retrieved assets, the Content Studio API and tenant/brand isolation.
"""

from __future__ import annotations

import secrets
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.connectors.adapters.heygen_adapter import HeyGenAdapterConfig, HeyGenClient, HttpResponse
from brain_nexus.media import video_jobs as vj
from brain_nexus.media.render import engine
from brain_nexus.media.render import presenter_video as pv
from brain_nexus.media.render.pipelines import RenderContext
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.media.video_tasks import AvatarConsent, AvatarVideoTask
from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.tests.conftest import B1, T1, T2, TOKENS, principal
from brain_nexus.tests.test_b8c_media_api import B, H, M, client  # noqa: F401 - module-scoped app fixture
from brain_nexus.tests.test_gateway_db import clean_limits, insert_limit, make_gw  # noqa: F401
from brain_nexus.tests.test_heygen_adapter import FakeTransport, ok
from brain_nexus.tests.test_heygen_gateway_db import ENGINE, ENV_ON, RATE, heygen_auth, real_gw  # noqa: F401
from brain_nexus.tests.wire_rules import wire_errors

needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")
H_T2 = {"Authorization": f"Bearer {TOKENS['publisher_t2']}"}
H_A1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}
FAKE_SHA = "ab" * 32


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    real = socket.socket.connect

    def only_loopback(self, address, *a, **k):
        if isinstance(address, tuple) and address[0] in ("127.0.0.1", "localhost", "::1"):
            return real(self, address, *a, **k)
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", only_loopback)


@pytest.fixture(autouse=True)
def _store_dir(tmp_path, monkeypatch):
    monkeypatch.setenv(STORE_ENV, str(tmp_path / "store"))


def uniq(prefix="Diversification spreads risk"):
    return f"{prefix} {secrets.token_hex(4)}. Educational content only, not advice."


def ctx_for(tmp_path, gw, p=None):
    p = p or principal()
    return RenderContext(store=LocalAssetStore(tmp_path / "ctx-store"), tenant_id=p.scope.tenant_id,
                         brand_id=p.scope.brand_id, as_of="2026-12-21T00:00:00Z", recorded_by=p.actor_id,
                         gateway=gw, principal=p, correlation_id="corr-home-b")


def consent(**kw):
    base = dict(avatar_id="look_abc", consent_ref="consent-test-only", subject="self", recorded_by="Owner Name",
                brands=(B1,), voice_ids=("voice_xyz",), expires_on=datetime.now(timezone.utc).date() +
                timedelta(days=30), allowed_uses=("presenter_segment", "long_form_intro"))
    base.update(kw)
    return AvatarConsent(**base)


def htask(script=None, **kw):
    return AvatarVideoTask(task_id=kw.pop("task_id", "seg-b"), script=script or uniq(), avatar_id="look_abc",
                           voice_id="voice_xyz", **kw)


def mtask(script=None, **kw):
    return AvatarVideoTask(task_id=kw.pop("task_id", "seg-m"), script=script or uniq(), avatar_id="mock-avatar",
                           voice_id="mock-voice", **kw)


def pr_count(admin_engine, like):
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM provider_requests WHERE idempotency_key LIKE :k"),
                         {"k": like + "%"}).scalar_one()


def events(admin_engine, job_id):
    with admin_engine.connect() as c:
        return [tuple(r) for r in c.execute(text("SELECT from_state, to_state FROM video_job_events"
                                                 " WHERE job_id=:j ORDER BY seq"), {"j": job_id}).all()]


def fake_assets(monkeypatch):
    monkeypatch.setattr(pv, "mock_assets", lambda ctx, task, d: {"asset_sha256": FAKE_SHA, "duration_ms": 1000,
                                                                  "warnings": ["SYNTHETIC_PLACEHOLDER"]})


def jpeg() -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (32, 18), (10, 20, 30)).save(buf, format="JPEG")
    return buf.getvalue()


def real_mp4(tmp_path) -> bytes:
    c = RenderContext(store=LocalAssetStore(tmp_path / "mp4"), tenant_id=T1, brand_id=B1, as_of="x",
                      workdir=tmp_path)
    return pv.synthetic_clip(c, 160, 90, 2)


def heygen_gw(db, settings, routes):
    # 1 microcredit/s: these tests must not consume the daily heygen budget other test modules rely on
    gw, t, built = real_gw(db, settings, routes, rate=RATE.model_copy(update={"output_microcredits_per_unit": 1}))
    gw.route_resolver = lambda r: r.model_copy(update={"model_id": ENGINE}) if r.provider_id == "heygen" else r
    return gw, t, built


def limit(admin_engine):
    insert_limit(admin_engine, provider_id="heygen", max_microcredits=900_000_000,
                 per_request_max_microcredits=10_000, per_run_max_microcredits=100_000, daily_max_microcredits=800_000_000)


def created(vid):
    return ok({"data": {"video_id": vid, "status": "waiting"}})


def done(vid, **extra):
    return ok({"data": {"id": vid, "status": "completed", "video_url": f"https://files2.heygen.ai/x/{vid}.mp4?s=1",
                        "duration": 2.0, **extra}})


# ---- 6. duplicate billable prevention ---------------------------------------------------------------------------
def test_identical_request_returns_the_first_job_and_never_reaches_the_gateway_twice(db, settings, admin_engine,
                                                                                      tmp_path, monkeypatch):
    fake_assets(monkeypatch)
    gw, _ = make_gw(db, settings)
    ctx = ctx_for(tmp_path, gw)
    t = mtask()
    first = pv.submit_job(ctx, db, t, provider_id="mock", workflow_id="W08", consents={}, increment=60,
                          retry=False, actor_id="actor-a1")
    assert first["job"]["state"] == "COMPLETED" and first["duplicate"] is False
    again = pv.submit_job(ctx, db, t.model_copy(update={"task_id": "another-task"}), provider_id="mock",
                          workflow_id="W08", consents={}, increment=60, retry=False, actor_id="actor-a1")
    assert again["duplicate"] is True and again["gateway"] is None
    assert str(again["job"]["job_id"]) == str(first["job"]["job_id"])
    key = first["job"]["idempotency_key"]
    assert pr_count(admin_engine, key) == 1
    # a deliberate re-take is a new variant (new key, new job)
    retake = pv.submit_job(ctx, db, t.model_copy(update={"variant": 1}), provider_id="mock", workflow_id="W08",
                           consents={}, increment=60, retry=False, actor_id="actor-a1")
    assert retake["duplicate"] is False and retake["job"]["idempotency_key"] != key
    assert events(admin_engine, first["job"]["job_id"]) == [(None, "PREPARED"), ("PREPARED", "COMPLETED")]


def test_parallel_identical_requests_submit_exactly_once(db, settings, admin_engine, tmp_path, monkeypatch):
    fake_assets(monkeypatch)
    gw, _ = make_gw(db, settings)
    calls, lock = [], threading.Lock()
    real_execute = gw.execute

    def slow_execute(*a, **k):
        with lock:
            calls.append(1)
        threading.Event().wait(0.3)  # widen the race window
        return real_execute(*a, **k)

    gw.execute = slow_execute
    t = mtask()
    barrier = threading.Barrier(8)

    def one(i):
        barrier.wait()
        return pv.submit_job(ctx_for(tmp_path / f"c{i}", gw), db, t.model_copy(update={"task_id": f"p{i}"}),
                             provider_id="mock", workflow_id=None, consents={}, increment=60, retry=False,
                             actor_id="actor-a1")

    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(one, range(8)))
    assert len(calls) == 1
    assert sum(1 for r in results if not r["duplicate"]) == 1
    ids = {str(r["job"]["job_id"]) for r in results}
    assert len(ids) == 1
    key = next(r["job"]["idempotency_key"] for r in results if not r["duplicate"])
    assert pr_count(admin_engine, key) == 1
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM video_jobs WHERE idempotency_key=:k"), {"k": key}).scalar_one() == 1


# ---- 2/5. real adapter path (scripted transport): provenance, sidecars, mid-flight consent ---------------------------
@pytest.mark.usefixtures("clean_limits", "heygen_auth")
@needs_ffmpeg
def test_real_path_completes_with_provider_provenance_thumbnail_and_captions(db, settings, admin_engine, tmp_path):
    limit(admin_engine)
    vid = "vb" + secrets.token_hex(4)
    mp4 = real_mp4(tmp_path)
    gw, t, built = heygen_gw(db, settings, {
        ("POST", "/v3/videos"): [created(vid)],
        ("GET", f"/v3/videos/{vid}"): [done(vid, thumbnail_url="https://files2.heygen.ai/x/t.jpg",
                                            subtitle_url="https://files2.heygen.ai/x/c.srt")],
        ("GET", "t.jpg"): [HttpResponse(200, {}, jpeg())],
        ("GET", "c.srt"): [HttpResponse(200, {}, b"1\n00:00:00,000 --> 00:00:01,500\nHello\n")],
        ("GET", f"{vid}.mp4"): [HttpResponse(200, {}, mp4)]})
    ctx = ctx_for(tmp_path, gw)
    r = pv.submit_job(ctx, db, htask(), provider_id="heygen", workflow_id="W08", consents={"look_abc": consent()},
                      increment=60, retry=False, actor_id="actor-a1", run_id="run-home-b-1")
    job = r["job"]
    assert job["state"] == "COMPLETED", (job["state"], job["failure_code"], r["gateway"])
    assert job["provider_video_id"] == vid and job["synthetic"] is False
    assert job["thumbnail_sha256"] and job["captions_sha256"] and job["asset_sha256"]
    assert (job["rights_status"], job["publish_status"]) == ("UNKNOWN", "BLOCKED")
    rec = ctx.store.head(T1, B1, job["asset_sha256"])
    assert rec.provenance.source == "provider_generated" and rec.provenance.synthetic is False
    assert rec.provenance.license_status == "UNKNOWN" and rec.provenance.provider_id == "heygen"
    assert len([c for c in t.calls if c["method"] == "POST"]) == 1 and len(built) == 1


@pytest.mark.usefixtures("clean_limits", "heygen_auth")
def test_consent_expiring_mid_flight_holds_the_finished_render(db, settings, admin_engine, tmp_path):
    limit(admin_engine)
    vid = "vm" + secrets.token_hex(4)
    gw, t, _ = heygen_gw(db, settings, {("POST", "/v3/videos"): [created(vid)],
                                        ("GET", f"/v3/videos/{vid}"): [done(vid)],
                                        ("GET", f"{vid}.mp4"): [HttpResponse(200, {}, b"\x00\x00\x00\x18ftypmp42" +
                                                                             b"\x00" * 64)]})
    cons = {"look_abc": consent()}
    real_execute = gw.execute

    def expire_during(*a, **k):
        out = real_execute(*a, **k)
        cons["look_abc"] = consent(expires_on=date(2020, 1, 1))  # consent lapses while the render was in flight
        return out

    gw.execute = expire_during
    task = htask()
    r = pv.submit_job(ctx_for(tmp_path, gw), db, task, provider_id="heygen", workflow_id="W08", consents=cons,
                      increment=60, retry=False, actor_id="actor-a1", run_id="run-home-b-2")
    job = r["job"]
    assert job["state"] == "HELD" and job["hold_reason"].startswith("MIDFLIGHT_AVATAR_CONSENT_EXPIRED")
    assert job["asset_sha256"] is None and job["provider_video_id"] == vid
    # a HELD job that already has a provider video can never be re-sent
    again = pv.submit_job(ctx_for(tmp_path, gw), db, task, provider_id="heygen", workflow_id="W08",
        consents={"look_abc": consent()}, increment=60, retry=True, actor_id="actor-a1", run_id="run-home-b-2")
    assert again["duplicate"] is True and len([c for c in t.calls if c["method"] == "POST"]) == 1


def test_missing_consent_is_held_before_any_request_and_reclaimable(db, settings, tmp_path):
    gw, _ = make_gw(db, settings)
    task = htask()
    r = pv.submit_job(ctx_for(tmp_path, gw), db, task, provider_id="heygen", workflow_id=None, consents={},
                      increment=60, retry=False, actor_id="actor-a1")
    assert r["job"]["state"] == "HELD" and r["gateway"] is None
    assert r["job"]["hold_reason"].startswith("AVATAR_CONSENT_MISSING")
    # nothing was sent: the same key is re-claimed once consent exists; the (closed) gateway then refuses
    r2 = pv.submit_job(ctx_for(tmp_path, gw), db, task, provider_id="heygen", workflow_id=None,
                       consents={"look_abc": consent()}, increment=60, retry=False, actor_id="actor-a1")
    assert r2["duplicate"] is False and r2["job"]["state"] == "REFUSED"
    assert str(r2["job"]["job_id"]) == str(r["job"]["job_id"]) and r2["job"]["attempt"] == 1


# ---- 4. timeout -> SUBMITTED -> reconcile by id (never re-submitted); failure + retry; cancel -------------------------
@pytest.mark.usefixtures("clean_limits", "heygen_auth")
@needs_ffmpeg
def test_unfinished_render_is_submitted_then_completed_by_id_without_resubmission(db, settings, admin_engine,
                                                                                  tmp_path):
    limit(admin_engine)
    vid = "vs" + secrets.token_hex(4)
    gw, t, _ = heygen_gw(db, settings, {("POST", "/v3/videos"): [created(vid)],
                                        ("GET", f"/v3/videos/{vid}"): [ok({"data": {"status": "processing"}})]})
    ctx = ctx_for(tmp_path, gw)
    cons = {"look_abc": consent()}
    r = pv.submit_job(ctx, db, htask(), provider_id="heygen", workflow_id="W08", consents=cons, increment=60,
                      retry=False, actor_id="actor-a1", run_id="run-home-b-3")
    assert r["job"]["state"] == "SUBMITTED" and r["job"]["provider_video_id"] == vid
    store = vj.VideoJobStore(db)
    # provider reads disabled -> skipped, nothing changes
    out = vj.reconcile(store, T1, B1, reader_for=lambda pid: None, ingest=lambda j, g: {},
                       consent_check=vj.consent_checker(cons), actor_id="billing-human-1",
                       only={str(r["job"]["job_id"])})
    assert {i["result"] for i in out["items"] if i["job_id"] == str(r["job"]["job_id"])} == \
        {"SKIPPED_PROVIDER_READS_DISABLED"}
    rt = FakeTransport({("GET", f"/v3/videos/{vid}"): [ok({"data": {"status": "processing"}}), done(vid)],
                        ("GET", f"{vid}.mp4"): [HttpResponse(200, {}, real_mp4(tmp_path))]})
    client_ = HeyGenClient(HeyGenAdapterConfig(enabled=True, engine_resolutions={ENGINE: "1080p"}), transport=rt,
                           environ=ENV_ON)
    reader, asset_reader = pv.heygen_reader(client_)

    def run():
        return vj.reconcile(store, T1, B1, reader_for=lambda pid: reader if pid == "heygen" else None,
                            ingest=pv.reconcile_ingest(ctx, "heygen", asset_reader),
                            consent_check=vj.consent_checker(cons), actor_id="billing-human-1",
                            only={str(r["job"]["job_id"])})

    first = next(i for i in run()["items"] if i["job_id"] == str(r["job"]["job_id"]))
    assert (first["to"], first["result"]) == ("PROCESSING", "STILL_RENDERING")
    second = next(i for i in run()["items"] if i["job_id"] == str(r["job"]["job_id"]))
    assert (second["to"], second["result"]) == ("COMPLETED", "COMPLETED_BY_ID")
    job = store.get(T1, B1, str(r["job"]["job_id"]))
    assert job["asset_sha256"] and job["status_reads"] >= 2 and job["state"] == "COMPLETED"
    assert all(c["method"] == "GET" for c in rt.calls)
    assert len([c for c in t.calls if c["method"] == "POST"]) == 1  # the original submission only
    assert [s for _f, s in events(admin_engine, r["job"]["job_id"])] == ["PREPARED", "SUBMITTED", "PROCESSING",
                                                                          "COMPLETED"]


@pytest.mark.usefixtures("clean_limits", "heygen_auth")
def test_failed_render_needs_explicit_retry_and_the_retry_rechecks_consent(db, settings, admin_engine, tmp_path):
    limit(admin_engine)
    vid = "vf" + secrets.token_hex(4)
    gw, t, _ = heygen_gw(db, settings, {("POST", "/v3/videos"): [created(vid)],
                                        ("GET", f"/v3/videos/{vid}"): [ok({"data": {"status": "failed",
                                                                                    "failure_code": "x_err"}})]})
    task = htask()
    kw = dict(provider_id="heygen", workflow_id="W08", increment=60, actor_id="actor-a1", run_id="run-home-b-4")
    r = pv.submit_job(ctx_for(tmp_path, gw), db, task, consents={"look_abc": consent()}, retry=False, **kw)
    assert r["job"]["state"] == "FAILED"
    dup = pv.submit_job(ctx_for(tmp_path, gw), db, task, consents={"look_abc": consent()}, retry=False, **kw)
    assert dup["duplicate"] is True and dup["duplicate_reason"].startswith("DUPLICATE_FAILED")
    held = pv.submit_job(ctx_for(tmp_path, gw), db, task, consents={}, retry=True, **kw)
    assert held["job"]["state"] == "HELD" and held["job"]["attempt"] == 2
    assert held["job"]["idempotency_key"].endswith(":r2")
    assert len([c for c in t.calls if c["method"] == "POST"]) == 1  # neither the duplicate nor the held retry sent


def test_cancel_semantics(db, settings, admin_engine, tmp_path):
    gw, _ = make_gw(db, settings)
    store = vj.VideoJobStore(db)
    refused = pv.submit_job(ctx_for(tmp_path, gw), db, htask(), provider_id="heygen", workflow_id=None,
                            consents={"look_abc": consent()}, increment=60, retry=False, actor_id="actor-a1")
    assert refused["job"]["state"] == "REFUSED"
    out = vj.cancel(store, T1, B1, str(refused["job"]["job_id"]), actor_id="actor-a1")
    assert out["effect"] == "CANCELLED_NOT_SENT" and out["job"]["state"] == "CANCELLED"
    with pytest.raises(vj.JobError) as e:
        vj.cancel(store, T1, B1, str(refused["job"]["job_id"]), actor_id="actor-a1")
    assert e.value.code == "JOB_TERMINAL"
    # a submitted render: cancel is only a request (no provider cancel endpoint); reconciliation then CANCELs
    vid = "vc" + secrets.token_hex(4)
    with db.scoped(T1, B1) as conn:
        job = vj.VideoJobStore.insert(conn, tenant_id=T1, brand_id=B1, provider_id="heygen",
                                      key="media:video:test-cancel-" + secrets.token_hex(6), attempt=1, task=htask(),
                                      spec_sha256="c" * 64, bound_s=60, cost_bound=None, consent=consent(),
                                      workflow_id=None, run_id=None, correlation_id="c", actor_id="actor-a1",
                                      synthetic=False)
        vj.VideoJobStore.transition(conn, job, "SUBMITTED", cause="test", actor_id="actor-a1", provider_video_id=vid)
    out = vj.cancel(store, T1, B1, str(job["job_id"]), actor_id="actor-a1")
    assert out["effect"] == "CANCEL_REQUESTED_PROVIDER_MAY_STILL_BILL" and out["job"]["state"] == "SUBMITTED"

    class Got:
        video = object()

    res = vj.reconcile(store, T1, B1, reader_for=lambda pid: (lambda j: vj.Observation(status="completed",
                                                                                         assets=Got())),
                       ingest=lambda j, g: pytest.fail("a cancelled render is never ingested"),
                       consent_check=lambda j: None, actor_id="actor-a1", only={str(job["job_id"])})
    item = next(i for i in res["items"] if i["job_id"] == str(job["job_id"]))
    assert (item["to"], item["result"]) == ("CANCELLED", "FINISHED_AFTER_CANCEL_NOT_USED")
    assert res["resubmitted"] == 0


def test_illegal_transitions_and_rls(db, admin_engine):
    with db.scoped(T1, B1) as conn:
        job = vj.VideoJobStore.insert(conn, tenant_id=T1, brand_id=B1, provider_id="mock",
                                      key="media:video:test-rls-" + secrets.token_hex(6), attempt=1, task=mtask(),
                                      spec_sha256="d" * 64, bound_s=60, cost_bound=1, consent=None, workflow_id=None,
                                      run_id=None, correlation_id="c", actor_id="actor-a1", synthetic=True)
        with pytest.raises(vj.JobError):
            vj.VideoJobStore.transition(conn, job, "PREPARED", cause="x", actor_id="a")  # PREPARED -> PREPARED
    with db.scoped(T2) as conn:
        assert conn.execute(text("SELECT count(*) FROM video_jobs WHERE job_id=:j"), {"j": job["job_id"]}
                            ).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM video_job_events WHERE job_id=:j"), {"j": job["job_id"]}
                            ).scalar_one() == 0
    from sqlalchemy.exc import DBAPIError

    with pytest.raises(DBAPIError):  # append-only history
        with db.scoped(T1, B1) as conn:
            conn.execute(text("DELETE FROM video_job_events WHERE job_id=:j"), {"j": job["job_id"]})
    with pytest.raises(DBAPIError):  # rights/publish pinned
        with db.scoped(T1, B1) as conn:
            conn.execute(text("UPDATE video_jobs SET publish_status='READY' WHERE job_id=:j"), {"j": job["job_id"]})


# ---- 7/8. Content Studio API ----------------------------------------------------------------------------------
def body(**kw):
    video = {"task_id": f"pv-{secrets.token_hex(3)}", "script": uniq("Index funds pool money"),
             "avatar_id": "mock-avatar", "voice_id": "mock-voice", "aspect_ratio": "16:9", "use": "long_form_intro"}
    video.update(kw.pop("video", {}))
    return {"video": video, **kw}


@needs_ffmpeg
def test_studio_mock_end_to_end_preview_download_and_duplicate(client):  # noqa: F811
    b = body(submit=True, workflow_id="W08")
    r = client.post(f"{M}/video/presenter", headers=H, json=b)
    assert r.status_code == 200, r.text
    j = r.json()
    job = j["job"]
    assert job["state"] == "COMPLETED" and job["synthetic"] is True and j["synthetic"] is True
    assert j["asset_is_mock"] is True and j["provider_generated_video"] is False and j["publish"] == "BLOCKED"
    assert job["preview_path"] and job["thumbnail_path"] and job["captions_path"] and job["download_path"]
    assert j["cost_bound_microcredits"] == 60 and j["cost_note"].startswith("synthetic")
    pv_ = client.get(job["preview_path"], headers=H)
    assert pv_.status_code == 200 and pv_.headers["content-type"].startswith("video/mp4")
    assert pv_.headers["x-synthetic"] == "true"
    assert client.get(job["captions_path"], headers=H).text.count("-->") >= 1
    again = client.post(f"{M}/video/presenter", headers=H, json={**b, "video": {**b["video"], "task_id": "other"}})
    aj = again.json()
    assert aj["duplicate"] is True and aj["job"]["job_id"] == job["job_id"] and aj["asset"] is None
    lst = client.get(f"{M}/video/presenter/jobs", headers=H).json()
    assert any(i["job_id"] == job["job_id"] for i in lst["items"])
    det = client.get(f"{M}/video/presenter/jobs/{job['job_id']}", headers=H).json()
    assert [e["to_state"] for e in det["events"]] == ["PREPARED", "COMPLETED"]
    assert wire_errors(lst) == [] and wire_errors(det) == []  # the console refuses a time in any other form
    # brand and tenant isolation
    assert client.get(f"{M}/video/presenter/jobs/{job['job_id']}", headers=H_A1).status_code in (403, 404)
    assert client.get(f"{M}/video/presenter/jobs/{job['job_id']}", headers=H_T2).status_code in (403, 404)


def test_studio_without_ffmpeg_never_fabricates(client, monkeypatch):  # noqa: F811
    from brain_nexus.media.render.engine import RendererUnavailable

    def unavailable(*a, **k):
        raise RendererUnavailable("no ffmpeg (test)")

    monkeypatch.setattr(pv, "synthetic_clip", unavailable)
    j = client.post(f"{M}/video/presenter", headers=H, json=body(submit=True)).json()
    assert j["job"]["state"] == "UNCERTAIN" and j["job"]["failure_code"].startswith("RENDERER_UNAVAILABLE")
    assert j["job"]["asset_sha256"] is None and j["job"]["preview_path"] is None


def test_studio_heygen_is_held_without_consent_and_readiness_is_honest(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(pv, "_consents", lambda: {})
    j = client.post(f"{M}/video/presenter", headers=H, json=body(
        provider_id="heygen", submit=True, video={"avatar_id": "look_unconsented", "voice_id": "voice_x"})).json()
    assert j["job"]["state"] == "HELD" and j["decision"] == "HOLD" and j["cost_bound_microcredits"] is None
    assert j["cost_note"].startswith("PENDING_OWNER")
    rd = client.get(f"{M}/video/presenter/readiness", headers=H).json()
    assert rd["real_execution_enabled"] is False and rd["rate_configured"] is False
    assert any(x.startswith("REAL_EXECUTION_DISABLED") for x in rd["blockers"])
    assert any(x.startswith("AVATAR_CONSENT_MISSING") for x in rd["blockers"]) and rd["publish"] == "BLOCKED"
    c = client.post(f"{M}/video/presenter/jobs/{j['job']['job_id']}/cancel", headers=H, json={}).json()
    assert c["effect"] == "CANCELLED_NOT_SENT" and c["billing"] == "NONE"
    rec = client.post(f"{M}/video/presenter/jobs/reconcile", headers=H, json={}).json()
    assert rec["provider_reads"] == "DISABLED" and rec["resubmitted"] == 0


def test_job_routes_validate_and_authorize(client):  # noqa: F811
    assert client.get(f"{M}/video/presenter/jobs/not-a-uuid", headers=H).status_code == 404
    assert client.post(f"{M}/video/presenter/jobs/00000000-0000-0000-0000-000000000000/cancel", headers=H,
                       json={}).status_code == 404
    from brain_nexus.tests.test_b8c_media_api import H_CL, H_VIEW

    assert client.post(f"{M}/video/presenter/jobs/reconcile", headers=H_VIEW, json={}).status_code == 403
    assert client.get(f"{M}/video/presenter/jobs", headers=H_CL).status_code in (401, 403)
    assert client.post(f"{M}/video/presenter", headers=H, json=body(video={"variant": 100})).status_code == 422
