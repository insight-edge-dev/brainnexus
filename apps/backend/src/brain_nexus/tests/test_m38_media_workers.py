"""Mission 38 lane B: durable media jobs on dedicated Temporal media workers (sandbox, pre-T00).

Pure tests (limits, parameters, FFmpeg job control, staged commit, every job handler on a DB-free context) need no
service. The API / topology tests use the throwaway Postgres + Temporal of ``./dev.sh test backend``: the media worker is
a REAL separate OS process (``worker_main run --role media``, clean environment: no database, no credential) and the
core worker runs in this process (the real ``worker_main`` factory); every test uses its own queue names. Mock provider
only, nothing published, every output synthetic.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from brain_nexus.config.environment import ConfigError
from brain_nexus.media import media_job_exec as X
from brain_nexus.media import media_jobs as mj
from brain_nexus.media.render import engine, remote, samples
from brain_nexus.media.render.pipelines import RenderContext
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import AssetNotFound, LocalAssetStore
from brain_nexus.tests.test_m37_a2_distributed_workers import CoreWorkerThread, MediaWorkerProcess, _activity_runs
from brain_nexus.tests.wire_rules import wire_errors

needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")
J = "/sandbox/v1/media/jobs"


# ---- pure: limits, parameters, fingerprints -------------------------------------------------------------------------
def test_limits_defaults_and_fail_closed():
    lim = mj.load_limits({}.get)
    assert lim.timeouts_s == mj.DEFAULT_TIMEOUT_S and lim.ffmpeg_threads == 2 and lim.disk_quota_mb == 2048
    assert mj.load_limits({"BN_MEDIA_JOB_TIMEOUT_VIDEO_RENDER_S": "120"}.get).timeouts_s["video_render"] == 120
    for bad in ({"BN_MEDIA_FFMPEG_THREADS": "0"}, {"BN_MEDIA_JOB_DISK_QUOTA_MB": "lots"},
                {"BN_MEDIA_JOB_TIMEOUT_SUBTITLES_S": "5"}):
        with pytest.raises(ConfigError):
            mj.load_limits(bad.get)


def test_params_are_validated_and_fingerprinted():
    with pytest.raises(mj.MediaJobError) as e:
        mj.validate_params("transcode_everything", {})
    assert e.value.code == "UNKNOWN_JOB_TYPE"
    with pytest.raises(mj.MediaJobError) as e:
        mj.validate_params("subtitles", {"segments": [], "speech_results": {}})
    assert e.value.code == "VALIDATION_FAILED"  # extra fields (e.g. forged gateway answers) are refused
    p = mj.validate_params("subtitles", {"segments": [{"text": "a"}]})
    assert mj.request_sha256("subtitles", "b1", p) == mj.request_sha256("subtitles", "b1", dict(p))
    assert mj.request_sha256("subtitles", "b1", p) != mj.request_sha256("subtitles", "b2", p)
    assert set(mj.JOB_TYPES) == set(X.HANDLERS) == set(mj.PARAM_MODELS) == set(mj.DEFAULT_TIMEOUT_S)
    assert mj.TRANSITIONS["SUCCEEDED"] == frozenset() and "QUEUED" in mj.TRANSITIONS["FAILED"]


def test_registration_guard_places_media_jobs_on_their_roles():
    from brain_nexus.workflows import worker_main as wm
    from brain_nexus.workflows.media_activities import media_job_execute
    from brain_nexus.workflows.media_job import MediaJobCore, MediaJobWorkflow

    fin = MediaJobCore(None).core_media_job_finalize
    assert wm.check_registration("core", *wm._names([MediaJobWorkflow], [fin])) == []
    assert wm.check_registration("media", *wm._names([], [media_job_execute])) == []
    assert any("must not register media activities: media_job_execute" in v
               for v in wm.check_registration("core", *wm._names([], [media_job_execute])))
    assert any("must not register core" in v for v in wm.check_registration("media", *wm._names([MediaJobWorkflow],
                                                                                                [fin])))


def test_pipelines_dispatch_only_in_queue_mode_and_never_on_a_media_worker(monkeypatch):
    monkeypatch.delenv("BN_TEMPORAL_DISPATCH", raising=False)
    assert remote.should_dispatch() is False  # development default: inprocess
    monkeypatch.setenv("BN_TEMPORAL_DISPATCH", "queue")
    assert remote.should_dispatch() is True
    tok = remote.bind_local_only()
    try:
        assert remote.should_dispatch() is False  # inside media_job_execute
    finally:
        remote.unbind_local_only(tok)


# ---- FFmpeg job control -----------------------------------------------------------------------------------------------
def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,  # noqa: S603,S607
                             check=False).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_job_control_caps_threads():
    ctl = engine.JobControl(threads=2)
    assert ctl.apply_threads(["-i", "a", "-threads", "8", "o.mp4"]) == ["-i", "a", "-threads", "2", "o.mp4"]
    assert ctl.apply_threads(["-threads", "1", "o"]) == ["-threads", "1", "o"]
    assert ctl.apply_threads(["-i", "a", "o"]) == ["-i", "a", "o"]


@needs_ffmpeg
def test_cancel_kills_the_running_ffmpeg_process_tree(tmp_path):
    import threading

    ctl = engine.JobControl(threads=1)
    box: dict = {}

    def go():
        tok = engine.bind_job_control(ctl)
        try:
            engine.run_ffmpeg(["-re", "-f", "lavfi", "-i", "nullsrc=s=16x16:r=5:d=600", "-f", "null", "-"],
                              cwd=tmp_path, timeout_s=600)
        except engine.RenderError as e:
            box["err"] = str(e)
        finally:
            engine.unbind_job_control(tok)

    t = threading.Thread(target=go, daemon=True)
    t.start()
    deadline = time.monotonic() + 30
    while ctl.running() == 0 and time.monotonic() < deadline:
        time.sleep(0.05)
    pids = [p.pid for p in list(ctl._procs)]
    assert len(pids) == 1 and _alive(pids[0])
    assert ctl.cancel("test cancel") == 1
    t.join(30)
    assert "cancelled" in box.get("err", "") and not _alive(pids[0]) and ctl.killed == 1


@needs_ffmpeg
def test_job_deadline_bounds_ffmpeg(tmp_path):
    ctl = engine.JobControl(threads=1, deadline=time.monotonic() + 1.0)
    tok = engine.bind_job_control(ctl)
    try:
        t0 = time.monotonic()
        with pytest.raises(engine.RenderError, match="timed out"):
            engine.run_ffmpeg(["-re", "-f", "lavfi", "-i", "nullsrc=s=16x16:r=5:d=600", "-f", "null", "-"],
                              cwd=tmp_path, timeout_s=600)
        assert time.monotonic() - t0 < 15
    finally:
        engine.unbind_job_control(tok)


# ---- staged commit + tenant-scoped storage -------------------------------------------------------------------------
def _prov() -> Provenance:
    return Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True, recorded_by="test-m38")


def test_staged_objects_are_invisible_until_commit_and_scope_is_enforced(tmp_path):
    real = LocalAssetStore(tmp_path / "store")
    st = X.StagedStore(real, LocalAssetStore(tmp_path / "stage"))
    rec = st.put("t-a", "b-a", b"staged bytes", _prov(), label="x")
    assert st.get("t-a", "b-a", rec.sha256) == b"staged bytes"
    with pytest.raises(AssetNotFound):
        real.get("t-a", "b-a", rec.sha256)  # half-finished job: nothing in the brand store
    assert st.commit("t-a", "b-a") == [rec.sha256]
    assert real.get("t-a", "b-a", rec.sha256) == b"staged bytes"
    with pytest.raises(AssetNotFound):
        real.get("t-b", "b-a", rec.sha256)  # another tenant can never read it (path-scoped, same content hash)
    with pytest.raises(AssetNotFound):
        X.StagedStore(real, LocalAssetStore(tmp_path / "s2")).get("t-b", "b-b", rec.sha256)
    X.write_commit(real, "t-a", "b-a", "j1", 1, {"outputs": [rec.sha256], "output_sha256": rec.sha256})
    assert X.load_commit(real, "t-a", "b-a", "j1", 1)["outputs"] == [rec.sha256]
    assert X.load_commit(real, "t-b", "b-a", "j1", 1) is None  # commit records are tenant/brand scoped too
    obj = tmp_path / "store" / "t-a" / "b-a" / "objects" / rec.sha256[:2] / rec.sha256
    obj.write_bytes(b"tampered")
    assert X.load_commit(real, "t-a", "b-a", "j1", 1) is None  # a corrupted output is never reused


# ---- every handler on a DB-free context (what the media worker runs) ------------------------------------------------
def _ctx(tmp_path, tenant="t-m38", brand="b-m38"):
    real = LocalAssetStore(tmp_path / "store")
    st = X.StagedStore(real, LocalAssetStore(tmp_path / "stage"))
    return RenderContext(store=st, tenant_id=tenant, brand_id=brand, as_of="2026-12-22T00:00:00Z",
                         workdir=tmp_path / "work", recorded_by="test-m38"), real, st


def _run(ctx, jt, p, internal=None):
    return X.run_handler(jt, mj.validate_params(jt, p), internal or {}, ctx, lambda *_: None)


def test_subtitles_static_package_and_validation_handlers(tmp_path):
    ctx, real, st = _ctx(tmp_path)
    out, prim = _run(ctx, "subtitles", {"segments": [{"text": "Saving builds a habit.", "start_ms": 0, "end_ms": 1500}]})
    assert out["cues"] == 1 and prim == out["assets"][0]["asset_sha256"]
    img, isha = _run(ctx, "image_static", {"headline": "Index funds explained"})
    assert img["bundle"]["status"] == "RENDERED" and img["bundle"]["publish"] == "BLOCKED"
    pkg, psha = _run(ctx, "content_package", {"content_type": "whatsapp", "title": "t",
                                              "text": "Index funds. Educational content only, not financial advice.",
                                              "assets": [{"asset_sha256": isha, "role": "image_card"}]})
    assert pkg["package"]["content_type"] == "whatsapp" and psha == pkg["package_sha256"]
    val, vsha = _run(ctx, "media_validation", {"asset_sha256": isha, "format": "short_video", "role": "cover"})
    assert val["asset_sha256"] == isha and val["report"] is not None and vsha
    with pytest.raises(X.JobFailure) as e:  # an input outside this tenant/brand is not found (never read)
        _run(_ctx(tmp_path, tenant="t-other")[0], "media_validation", {"asset_sha256": isha})
    assert e.value.code == "INPUT_ASSET_NOT_FOUND"
    assert real.list(ctx.tenant_id, ctx.brand_id) == []  # nothing committed yet: everything is staged
    assert len(st.commit(ctx.tenant_id, ctx.brand_id)) >= 5


def test_carousel_and_voiceover_handlers(tmp_path):
    ctx, _real, _st = _ctx(tmp_path)
    car, csha = _run(ctx, "carousel", {"design": samples.w10_design("carousel").model_dump(mode="json")})
    assert car["bundle"]["kind"] == "carousel" and car["bundle"]["status"] == "RENDERED"
    assert any(a["role"] == "sequence_manifest" and a["asset_sha256"] == csha for a in car["bundle"]["assets"])
    vo, _ = _run(ctx, "audio_voiceover", {"task_id": "m38-vo", "workflow_id": "W09",
                                          "segments": [{"text": "Hello there.", "start_ms": 0, "end_ms": 1500}]})
    b = vo["bundle"]
    assert b["kind"] == "voiceover" and b["status"] in ("RENDERED", "RENDERED_WITH_ISSUES")
    assert [t["decision"] for t in b["provider_tasks"]] == ["NOT_SENT"]  # the media worker holds no gateway


@needs_ffmpeg
def test_video_render_handler_on_a_small_frame(tmp_path):
    ctx, _real, _st = _ctx(tmp_path)
    sb, cap, _cover = samples.w09_outputs()
    out, prim = _run(ctx, "video_render", {"format": "short_video", "storyboard": sb.model_dump(mode="json"),
                                           "captions": cap.model_dump(mode="json"), "width": 180, "height": 320,
                                           "fps": 10})
    vid = next(a for a in out["bundle"]["assets"] if a["role"] == "video")
    assert prim == vid["asset_sha256"] and (vid["width"], vid["height"], vid["video_codec"]) == (180, 320, "h264")


@needs_ffmpeg
def test_presenter_clip_and_timeline_handlers(tmp_path):
    from brain_nexus.media.render import presenter_timeline as ptl
    from brain_nexus.media.render import presenter_video as pv
    from brain_nexus.media.video_tasks import AvatarVideoTask

    ctx, real, _st = _ctx(tmp_path)
    plain = RenderContext(store=real, tenant_id=ctx.tenant_id, brand_id=ctx.brand_id, as_of=ctx.as_of)
    texts = ["Saving a little every month builds a habit.", "Educational content only, not advice."]
    planned = []
    for i, t in enumerate(texts):
        a = pv.mock_assets(plain, AvatarVideoTask(task_id=f"m38-{i}", script=t, avatar_id="mock-avatar",
                                                  voice_id="mock-voice", aspect_ratio="16:9"), 1000)
        planned.append(ptl.PlannedSegment(index=i, chunk_sha256=hashlib.sha256(t.encode()).hexdigest(),
                                          chunk_chars=len(t), job_id=str(uuid.uuid4()), provider_id="mock",
                                          provider_video_id=None, clip_sha256=a["asset_sha256"],
                                          captions_sha256=a["captions_sha256"], bound_seconds=60, synthetic=True,
                                          text=t))
    clip, rsha = _run(ctx, "presenter_clip", {"video_job_id": planned[0].job_id},
                      {"clip": {"asset_sha256": planned[0].clip_sha256, "captions_sha256": planned[0].captions_sha256,
                                "bound_seconds": 60, "synthetic": True}})
    assert clip["valid"] is True and clip["checks"]["captions"] >= 1 and clip["report_sha256"] == rsha
    params = ptl.timeline_job_params(planned, workflow_id="W08", burn_in=False, run_id="m38")
    tl, vsha = _run(ctx, "presenter_timeline", params, {"planned": ptl.planned_to_json(planned)})
    assert tl["timeline"]["status"] == "RENDERED" and tl["timeline"]["video_sha256"] == vsha
    with pytest.raises(X.JobFailure) as e:  # refusals keep their explicit codes
        _run(ctx, "presenter_timeline", {**params, "workflow_id": "W09"}, {"planned": ptl.planned_to_json(planned)})
    assert e.value.code == "TIMELINE_REFUSED" and e.value.details["code"] == "SEGMENT_RESOLUTION_MISMATCH"


PLATFORM = "m38-platform-" + uuid.uuid4().hex + uuid.uuid4().hex


# ---- API: in-process mode (development default) -------------------------------------------------------------------
@pytest.fixture
def api(db, settings, admin_engine, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app
    from brain_nexus.core.authz import DevTokenAuthenticator
    from brain_nexus.tests.test_b8c_media_api import TABLE

    monkeypatch.setenv("BN_MEDIA_STORE_DIR", str(tmp_path / "store"))
    monkeypatch.setenv("BN_MEDIA_SCRATCH_DIR", str(tmp_path / "scratch"))
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES ('brand-b8c', :t, 'Brand B8C (media tests)') ON CONFLICT DO NOTHING"),
                  {"t": "tenant-a"})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator({**TABLE, PLATFORM: {
        "actor_id": "actor-m38-platform", "roles": ["platform_admin"], "tenant_id": "platform-operator", "brand_id": None,
        "human": True}})))


def _h(token_key="ED", key=None):
    from brain_nexus.tests import test_b8c_media_api as b8c

    tok = {"ED": b8c.ED, "VIEW": b8c.VIEW}[token_key]
    h = {"Authorization": f"Bearer {tok}"}
    if key is not False:
        h["Idempotency-Key"] = key or f"m38-{uuid.uuid4()}"
    return h


B = "brand-b8c"
SUBS = {"brand_id": B, "job_type": "subtitles",
        "params": {"segments": [{"text": "Saving builds a habit.", "start_ms": 0, "end_ms": 1500}], "language": "en"}}


def test_inprocess_submit_runs_the_job_and_is_idempotent(api, admin_engine):
    from brain_nexus.tests.conftest import TOKENS

    h = _h()
    r = api.post(J, headers=h, json=SUBS)
    assert r.status_code == 200, r.text
    job = r.json()
    assert job["state"] == "SUCCEEDED" and job["outcome"] == "created" and job["progress_pct"] == 100
    assert job["output_sha256"] in job["output_assets"] and job["publish"] == "BLOCKED" and job["synthetic"] is True
    dl = api.get(f"/sandbox/v1/creative/assets/{job['output_sha256']}/download?brand_id={B}", headers=h)
    assert dl.status_code == 200 and dl.headers["X-Content-SHA256"] == job["output_sha256"]
    again = api.post(J, headers=h, json=SUBS).json()
    assert again["job_id"] == job["job_id"] and again["outcome"] == "existing"
    c409 = api.post(J, headers=h, json={**SUBS, "params": {"segments": [{"text": "other"}]}})
    assert c409.status_code == 409 and c409.json()["error_code"] == "IDEMPOTENCY_CONFLICT"
    assert api.post(J, headers=_h(key=False), json=SUBS).status_code == 400
    assert api.post(J, headers=_h("VIEW"), json=SUBS).status_code == 403  # read-only role cannot submit
    got = api.get(f"{J}/{job['job_id']}?brand_id={B}", headers=h).json()
    assert [e["to_state"] for e in got["events"]] == ["QUEUED", "SUCCEEDED"]
    assert got["finished_at"] and wire_errors(got) == []  # the console refuses a time in any other form
    lst = api.get(f"{J}?brand_id={B}", headers=h)
    assert lst.status_code == 200, lst.text
    assert any(x["job_id"] == job["job_id"] for x in lst.json()["items"])
    # another tenant never sees it (forced RLS): 404, and absent from its list
    t2 = {"Authorization": f"Bearer {TOKENS['publisher_t2']}"}
    assert api.get(f"{J}/{job['job_id']}", headers=t2).status_code == 404
    assert all(x["job_id"] != job["job_id"] for x in api.get(J, headers=t2).json()["items"])
    assert api.post(f"{J}/{job['job_id']}/cancel", headers=t2, json={}).status_code == 404
    with admin_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM media_assets WHERE sha256 = ANY(:s)"),
                      {"s": job["output_assets"]}).scalar_one()
    assert n == len(job["output_assets"])  # outputs registered in the media lifecycle by the core finalize


def test_inprocess_failure_is_recorded_and_retry_is_a_new_attempt(api):
    h = _h()
    body = {"brand_id": B, "job_type": "media_validation", "params": {"asset_sha256": "ab" * 32}}
    r = api.post(J, headers=h, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "FAILED" and r.json()["error_code"] == "INPUT_ASSET_NOT_FOUND"
    again = api.post(J, headers=h, json={**body, "retry": True}).json()
    assert again["attempt"] == 2 and again["outcome"] == "requeued" and again["state"] == "FAILED"
    assert again["workflow_id"] != r.json()["workflow_id"]


# ---- queue mode: API + core worker + separate media worker process --------------------------------------------------
@pytest.fixture
def queued(monkeypatch, tmp_path):
    q = {"BN_TEMPORAL_CORE_QUEUE": f"proto-core-m38-{uuid.uuid4().hex[:12]}",
         "BN_TEMPORAL_MEDIA_QUEUE": f"proto-media-m38-{uuid.uuid4().hex[:12]}"}
    for k, v in q.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("BN_TEMPORAL_DISPATCH", "queue")
    monkeypatch.setenv("BN_MEDIA_JOB_START_WAIT_S", "20")
    return q


def _media(queued, tmp_path, name="m"):
    return MediaWorkerProcess(queued, tmp_path / "scratch", tmp_path / f"{name}.status.json",
                              BN_MEDIA_STORE_DIR=str(tmp_path / "store"))


def _poll(api, job_id, h, *, until=mj.TERMINAL, timeout_s=180):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        j = api.get(f"{J}/{job_id}?brand_id={B}", headers=h).json()
        if j["state"] in until:
            return j
        time.sleep(0.3)
    raise AssertionError(f"job {job_id} did not reach {sorted(until)}: {j}")


def test_queue_mode_without_workers_queues_and_sync_render_is_503(api, queued):
    h = _h()
    r = api.post(J, headers=h, json=SUBS)
    assert r.status_code == 202, r.text
    assert r.json()["state"] == "QUEUED" and r.json()["terminal"] is False
    time.sleep(1.0)
    st = api.get(f"{J}/{r.json()['job_id']}?brand_id={B}", headers=h).json()
    assert st["state"] == "QUEUED"  # nobody executes it; it stays durable until a worker polls
    s = api.post("/sandbox/v1/creative/render/static", headers=h, json={"brand_id": B, "headline": "No worker"})
    assert s.status_code == 503 and s.json()["error_code"] == "MEDIA_WORKER_UNAVAILABLE"
    assert s.json()["retryable"] is True and s.json()["details"]["job_id"]
    w = api.get("/sandbox/v1/media/workers", headers={"Authorization": f"Bearer {PLATFORM}"}).json()
    assert w["dispatch"] == "queue" and w["media_queue"] == queued["BN_TEMPORAL_MEDIA_QUEUE"]
    assert w["media_pollers"] == 0


def test_queue_mode_submit_runs_on_the_media_worker_and_resubmission_attaches(api, queued, tmp_path):
    from brain_nexus.workflows.worker import connect

    media = _media(queued, tmp_path)
    h = _h()
    body = {"brand_id": B, "job_type": "image_static", "params": {"headline": "Index funds explained"}}
    try:
        media.start()
        with CoreWorkerThread():
            r = api.post(J, headers=h, json=body)
            assert r.status_code == 202, r.text
            job = _poll(api, r.json()["job_id"], h)
            dup = api.post(J, headers=h, json=body)
            # the synchronous creative route now renders on the media worker too (never in this process)
            s = api.post("/sandbox/v1/creative/render/static", headers=_h(),
                         json={"brand_id": B, "headline": "Queue mode render"})
    finally:
        media.stop()
    assert job["state"] == "SUCCEEDED", job
    assert job["worker_identity"].startswith(f"media:{media.pid}@") and media.pid != os.getpid()
    assert dup.status_code == 200 and dup.json()["job_id"] == job["job_id"] and dup.json()["outcome"] == "existing"
    assert s.status_code == 200, s.text
    assert s.json()["checks"]["media_job"]["worker_identity"].startswith(f"media:{media.pid}@")

    async def inspect():
        c = await connect()
        return await _activity_runs(c, job["workflow_id"])

    runs = {x["activity"]: x for x in asyncio.run(inspect())}
    assert runs["media_job_execute"]["task_queue"] == queued["BN_TEMPORAL_MEDIA_QUEUE"]
    assert runs["core_media_job_finalize"]["task_queue"] == queued["BN_TEMPORAL_CORE_QUEUE"]
    assert runs["core_media_job_finalize"]["identity"].startswith(f"core:{os.getpid()}@")


@needs_ffmpeg
def test_cancel_kills_ffmpeg_on_the_media_worker_and_commits_nothing(api, db, queued, tmp_path):
    from brain_nexus.tests.conftest import T1

    media = _media(queued, tmp_path)
    p = mj.validate_params("subtitles", SUBS["params"])
    try:
        media.start()
        with CoreWorkerThread():
            row, _ = remote.submit(db, T1, B, job_type="subtitles", params=p, idempotency_key=f"m38-{uuid.uuid4()}",
                                   actor_id="actor-b8c-editor", correlation_id="corr-m38-cancel",
                                   inject={"ffmpeg_hold_s": 600})
            marker = tmp_path / "scratch" / "markers" / f"{row['job_id']}.ffmpeg"
            deadline = time.monotonic() + 90
            while not marker.is_file() and time.monotonic() < deadline:
                time.sleep(0.2)
            pids = json.loads(marker.read_text(encoding="utf-8"))["pids"]
            assert pids and all(_alive(x) for x in pids)
            running = _poll(api, row["job_id"], _h(), until={"RUNNING"}, timeout_s=30)
            c = api.post(f"{J}/{row['job_id']}/cancel", headers=_h(), json={"brand_id": B})
            job = _poll(api, row["job_id"], _h(), timeout_s=60)
    finally:
        media.stop()
    assert running["live"]["activity"]["state"] == "STARTED" and running["live"]["activity"]["stage"]
    assert c.status_code == 200 and job["state"] == "CANCELLED" and job["error_code"] == "CANCELLED"
    assert job["cancel_requested_at"] and job["output_assets"] == [] and job["output_sha256"] is None
    assert not any(_alive(x) for x in pids)  # the FFmpeg process tree was killed
    assert not (tmp_path / "scratch" / "jobs" / T1 / B).exists() or not any((tmp_path / "scratch" / "jobs" / T1 /
                                                                              B).iterdir())  # temp dirs removed


def _provider_requests(admin_engine) -> int:
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM provider_requests")).scalar_one()


def _mock_clips(api, n=2):
    tag = secrets.token_hex(4)
    ts = [f"Saving a little every month builds a habit {tag}.", f"Educational content only, not advice {tag}."][:n]
    chunks = [{"index": i, "text": t, "sha256": hashlib.sha256(t.encode()).hexdigest(), "chars": len(t)}
              for i, t in enumerate(ts)]
    body = {"brand_id": B, "workflow_id": "W08", "run_id": f"m38-{tag}", "task_prefix": "m38",
            "script_sha256": hashlib.sha256(" ".join(ts).encode()).hexdigest(), "chunks": chunks, "assemble": False}
    r = api.post("/sandbox/v1/creative/video/presenter/orchestrate", headers=_h(), json=body)
    assert r.status_code == 200, r.text
    segs = [{"index": s["index"], "chunk_sha256": chunks[s["index"]]["sha256"], "job_id": s["job_id"]}
            for s in r.json()["segments"]]
    assert all(s["state"] == "COMPLETED" for s in r.json()["segments"])
    return chunks, segs, body


@needs_ffmpeg
def test_killed_media_worker_mid_presenter_timeline_recovers_without_provider_spend(api, db, admin_engine, queued,
                                                                                   tmp_path, monkeypatch):
    from brain_nexus.media import video_jobs as vjobs
    from brain_nexus.media.render import presenter_timeline as ptl
    from brain_nexus.tests.conftest import T1

    monkeypatch.setenv("BN_TEMPORAL_DISPATCH", "inprocess")
    chunks, segs, _ = _mock_clips(api)  # mock presenter clips (video_jobs COMPLETED; billable-key idempotent)
    monkeypatch.setenv("BN_TEMPORAL_DISPATCH", "queue")
    monkeypatch.setenv("BN_WORKER_HEARTBEAT_S", "0.5")
    monkeypatch.setenv("BN_WORKER_HEARTBEAT_TIMEOUT_S", "3")
    before = _provider_requests(admin_engine)
    with admin_engine.connect() as c:  # other suite tests seed non-synthetic rows; assert the delta
        real_before = c.execute(text("SELECT count(*) FROM provider_requests WHERE synthetic = false")).scalar_one()
    st = vjobs.VideoJobStore(db)
    planned = ptl.plan_timeline([ptl.ExpectedChunk(index=c["index"], sha256=c["sha256"], chars=c["chars"],
                                                   text=c["text"]) for c in chunks],
                                [ptl.SegmentRef(**s) for s in segs], {s["job_id"]: st.get(T1, B, s["job_id"])
                                                                      for s in segs})
    params = mj.validate_params("presenter_timeline", {"workflow_id": "W08", "chunks": chunks, "segments": segs})
    a, b = _media(queued, tmp_path, "a"), _media(queued, tmp_path, "b")
    try:
        a.start()
        with CoreWorkerThread():
            row, _ = remote.submit(db, T1, B, job_type="presenter_timeline", params=params,
                                   idempotency_key=f"m38-{uuid.uuid4()}", actor_id="actor-b8c-editor",
                                   correlation_id="corr-m38-crash", internal={"planned": ptl.planned_to_json(planned)},
                                   inject={"hold_after_commit_s": 120})
            marker = tmp_path / "scratch" / "markers" / f"{row['job_id']}.holding"
            deadline = time.monotonic() + 120
            while not marker.is_file() and time.monotonic() < deadline:
                time.sleep(0.2)
            assert json.loads(marker.read_text(encoding="utf-8")) == {"pid": a.pid, "attempt": 1}
            commit = json.loads((tmp_path / "store" / T1 / B / "jobs" / f"mj-{row['job_id']}-a1.json")
                                .read_text(encoding="utf-8"))
            a.kill()  # hard crash after the commit, before Temporal heard about the result
            b.start()
            job = _poll(api, row["job_id"], _h(), timeout_s=120)
    finally:
        a.stop()
        b.stop()
    assert job["state"] == "SUCCEEDED", job
    assert job["reused_output"] is True and job["activity_attempts"] >= 2
    assert job["worker_identity"].startswith(f"media:{b.pid}@")
    assert job["output_sha256"] == commit["output_sha256"] == job["output"]["result"]["timeline"]["video_sha256"]
    ledger = [json.loads(x) for x in (tmp_path / "scratch" / "media_jobs.log").read_text(encoding="utf-8").splitlines()
              if json.loads(x)["job_id"] == row["job_id"]]
    assert [x["pid"] for x in ledger] == [a.pid]  # exactly one real assembly
    assert _provider_requests(admin_engine) == before  # 0 extra provider requests (no spend) across crash + retry
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM provider_requests WHERE synthetic = false")).scalar_one() == real_before


@needs_ffmpeg
def test_presenter_orchestration_assembles_on_the_media_worker_in_queue_mode(api, admin_engine, queued, tmp_path,
                                                                             monkeypatch):
    """Lane F's path: ``presenter_timeline.assemble_timeline`` (public interface) dispatches in queue mode."""
    monkeypatch.setenv("BN_TEMPORAL_DISPATCH", "inprocess")
    _chunks, _segs, body = _mock_clips(api)
    monkeypatch.setenv("BN_TEMPORAL_DISPATCH", "queue")
    before = _provider_requests(admin_engine)
    media = _media(queued, tmp_path)
    try:
        media.start()
        with CoreWorkerThread():
            r = api.post("/sandbox/v1/creative/video/presenter/orchestrate", headers=_h(),
                         json={**body, "assemble": True})
            again = api.post("/sandbox/v1/creative/video/presenter/orchestrate", headers=_h(),
                             json={**body, "assemble": True})
    finally:
        media.stop()
    assert r.status_code == 200, r.text
    tl = r.json()["timeline"]
    assert r.json()["status"] == "ASSEMBLED" and tl["status"] == "RENDERED"
    mjob = tl["checks"]["media_job"]
    assert mjob["worker_identity"].startswith(f"media:{media.pid}@") and mjob["output_sha256"] == tl["video_sha256"]
    assert again.json()["timeline"]["video_sha256"] == tl["video_sha256"]  # same job, same committed output
    assert again.json()["timeline"]["checks"]["media_job"]["job_id"] == mjob["job_id"]
    assert _provider_requests(admin_engine) == before  # every segment REUSED: no provider request
