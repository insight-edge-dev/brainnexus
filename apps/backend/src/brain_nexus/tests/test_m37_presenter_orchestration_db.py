"""Mission 37 lane A3/I: script -> presenter jobs -> W08/W09 timeline orchestration, DB-backed (disposable test DB).

Proves through the API (mock provider only; no socket, no key, no spend, nothing published):
* end to end: hash-checked chunks -> one durable job per chunk through the gateway -> assembled, decodable MP4 with
  the right duration and resolution, provenance per segment;
* idempotent re-invocation: every segment REUSED, no new gateway request, same timeline;
* hash mismatch refusal (chunk integrity, script hash, pinned hash) before any job exists;
* partial failure recovery: only the FAILED segment is re-requested (explicit ``retry_failed``); an in-flight /
  uncertain segment is only reconciled by id and never re-submitted;
* consent pre-flight for a real provider (nothing submitted without consent for every chunk) and the real path
  staying held by the gateway even with consent;
* the timeline endpoint's ordering / duplicate / missing / hash refusals and role checks;
* the production-run entry point (chunks only from the run's stage-14 gate record): W08 via a run view, and a real
  W09 production run whose stage-14 mock clip is reused.
"""

from __future__ import annotations

import hashlib
import secrets
import socket
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import production_b9c
from brain_nexus.media import video_tasks
from brain_nexus.media.render import engine
from brain_nexus.media.render import presenter_orchestration as po
from brain_nexus.media.render import presenter_timeline as ptl
from brain_nexus.media.render import presenter_video as pv
from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_b8c_media_api import B, H, H_CL, H_VIEW, M, client  # noqa: F401 - module app fixture
from brain_nexus.tests.test_home_b_activation import consent

AV, VO = "look_abc", "voice_xyz"  # the consent() defaults (avatar look_abc, voice voice_xyz)

needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")
ORCH, TL = f"{M}/video/presenter/orchestrate", f"{M}/video/presenter/timeline"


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


def sha(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def texts(n=3):
    tag = secrets.token_hex(4)
    base = [f"Saving a little every month builds a habit {tag}.", f"A written plan helps you stay consistent {tag}.",
            f"Educational content only, not advice {tag}."]
    return base[:n]


def chunks_of(ts):
    return [{"index": i, "text": t, "sha256": sha(t), "chars": len(t)} for i, t in enumerate(ts)]


def obody(ts, **kw):
    return {"brand_id": B, "workflow_id": "W08", "run_id": f"m37-{secrets.token_hex(3)}", "task_prefix": "m37",
            "script_sha256": sha(" ".join(ts)), "chunks": chunks_of(ts), **kw}


def keys_for(ts, provider="mock", avatar="mock-avatar", voice="mock-voice", wf="W08"):
    out = []
    for c in po.verify_chunks(chunks_of(ts), sha(" ".join(ts))):
        t = po.chunk_task(c, workflow_id=wf, task_prefix="m37", avatar_id=avatar, voice_id=voice)
        out.append(video_tasks.billable_key(T1, B, provider, t))
    return out


def pr_rows(admin_engine, key):
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM provider_requests WHERE idempotency_key = :k"
                              " OR idempotency_key LIKE :p"), {"k": key, "p": key + ":r%"}).scalar_one()


def job_rows(admin_engine, ts):
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM video_jobs WHERE script_sha256 = ANY(:s)"),
                         {"s": [sha(t) for t in ts]}).scalar_one()


def real_requests(admin_engine):
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM provider_requests WHERE synthetic = false")).scalar_one()


def decode(client, sha_, tmp_path):  # noqa: F811
    r = client.get(f"{M}/assets/{sha_}/download?brand_id={B}", headers=H)
    assert r.status_code == 200 and r.headers["X-Content-SHA256"] == sha_
    d = tmp_path / f"dec-{sha_[:8]}"
    d.mkdir()
    (d / "t.mp4").write_bytes(r.content)
    engine.run_ffmpeg(["-v", "error", "-i", "t.mp4", "-f", "null", "-"], cwd=d)  # every frame decodes
    return engine.probe(d / "t.mp4")


# ---- end to end + idempotency -----------------------------------------------------------------------------------
@needs_ffmpeg
def test_orchestrate_mock_end_to_end_then_reinvocation_is_idempotent(client, admin_engine, tmp_path):  # noqa: F811
    ts = texts()
    before_real = real_requests(admin_engine)
    r = client.post(ORCH, headers=H, json=obody(ts))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "ASSEMBLED", out
    assert [s["action"] for s in out["segments"]] == ["SUBMITTED"] * 3
    assert all(s["state"] == "COMPLETED" and s["synthetic"] for s in out["segments"])
    tl = out["timeline"]
    assert tl["status"] == "RENDERED" and tl["publish"] == "BLOCKED" and tl["synthetic"] is True
    assert [s["chunk_sha256"] for s in tl["segments"]] == [sha(t) for t in ts]
    assert [s["job_id"] for s in tl["segments"]] == [s["job_id"] for s in out["segments"]]
    total = sum(s["duration_ms"] for s in tl["segments"])
    pi = decode(client, tl["video_sha256"], tmp_path)
    assert (pi.width, pi.height, pi.video_codec, pi.audio_codec) == (640, 360, "h264", "aac")
    assert abs(pi.duration_ms - total) <= tl["checks"]["duration_tolerance_ms"]
    assert total == sum(s["duration_ms"] for s in out["segments"])  # frame-snapped clip durations (10 fps mock)
    keys = keys_for(ts)
    assert [pr_rows(admin_engine, k) for k in keys] == [1, 1, 1]
    # re-invocation: no new job, no new gateway request, the same ordered timeline
    again = client.post(ORCH, headers=H, json=obody(ts)).json()
    assert again["status"] == "ASSEMBLED" and [s["action"] for s in again["segments"]] == ["REUSED"] * 3
    assert [s["job_id"] for s in again["segments"]] == [s["job_id"] for s in out["segments"]]
    assert again["timeline"]["segments_sha256"] == tl["segments_sha256"]
    assert [pr_rows(admin_engine, k) for k in keys] == [1, 1, 1] and job_rows(admin_engine, ts) == 3
    assert real_requests(admin_engine) == before_real  # zero real provider requests


def test_dry_run_reports_without_submitting(client, admin_engine):  # noqa: F811
    ts = texts(2)
    out = client.post(ORCH, headers=H, json=obody(ts, dry_run=True)).json()
    assert out["status"] == "INCOMPLETE" and out["dry_run"] is True
    assert [(s["action"], s["state"], s["next_step"]) for s in out["segments"]] == [("STATUS_ONLY", "MISSING",
                                                                                     "SUBMIT")] * 2
    assert job_rows(admin_engine, ts) == 0 and [pr_rows(admin_engine, k) for k in keys_for(ts)] == [0, 0]


# ---- hash checks ------------------------------------------------------------------------------------------------
def test_hash_mismatch_refuses_before_any_job(client, admin_engine):  # noqa: F811
    ts = texts()
    bad = obody(ts)
    bad["chunks"][1]["text"] = bad["chunks"][1]["text"].replace("plan", "pIan")
    r = client.post(ORCH, headers=H, json=bad)
    assert r.status_code == 409 and r.json()["error_code"] == "CHUNK_INTEGRITY"
    r = client.post(ORCH, headers=H, json=obody(ts, script_sha256=sha("a different script")))
    assert r.status_code == 409 and r.json()["error_code"] == "SCRIPT_HASH_MISMATCH"
    r = client.post(ORCH, headers=H, json=obody(ts, expected_script_sha256="0" * 64))
    assert r.status_code == 409 and r.json()["error_code"] == "SCRIPT_HASH_MISMATCH"
    reordered = obody(ts)
    reordered["chunks"] = list(reversed(reordered["chunks"]))
    r = client.post(ORCH, headers=H, json=reordered)
    assert r.status_code == 409 and r.json()["error_code"] == "CHUNK_ORDER_INVALID"
    assert job_rows(admin_engine, ts) == 0


# ---- partial failure recovery -----------------------------------------------------------------------------------
@needs_ffmpeg
def test_partial_failure_recovery_rerequests_only_the_failed_segment(client, admin_engine, monkeypatch):  # noqa: F811
    ts = texts()
    real_assets = pv.mock_assets

    def fail_second(ctx, task, d):
        if task.task_id.endswith("-presenter-1"):
            return {"failure_code": "INGEST_REFUSED: TEST_INJECTED_FAILURE"}
        return real_assets(ctx, task, d)

    monkeypatch.setattr(pv, "mock_assets", fail_second)
    first = client.post(ORCH, headers=H, json=obody(ts)).json()
    assert first["status"] == "INCOMPLETE" and first["timeline"] is None
    assert [s["state"] for s in first["segments"]] == ["COMPLETED", "FAILED", "COMPLETED"]
    assert first["segments"][1]["next_step"].startswith("RETRY_WITH_retry_failed")
    monkeypatch.setattr(pv, "mock_assets", real_assets)
    keys = keys_for(ts)
    # without retry_failed: nothing is re-requested (a re-take is a new billable attempt)
    second = client.post(ORCH, headers=H, json=obody(ts)).json()
    assert [s["action"] for s in second["segments"]] == ["REUSED", "FAILED_RETRY_NOT_REQUESTED", "REUSED"]
    assert [pr_rows(admin_engine, k) for k in keys] == [1, 1, 1]
    third = client.post(ORCH, headers=H, json=obody(ts, retry_failed=True)).json()
    assert third["status"] == "ASSEMBLED", third
    assert [s["action"] for s in third["segments"]] == ["REUSED", "RETRIED", "REUSED"]
    assert [s["attempt"] for s in third["segments"]] == [1, 2, 1]
    assert [pr_rows(admin_engine, k) for k in keys] == [1, 2, 1]  # only the failed segment got a new request
    assert [s["job_id"] for s in third["segments"]][::2] == [s["job_id"] for s in first["segments"]][::2]


def test_uncertain_segment_is_reconciled_by_id_and_never_resubmitted(client, admin_engine, monkeypatch):  # noqa: F811
    ts = texts(2)
    monkeypatch.setattr(pv, "mock_assets", lambda ctx, task, d: {"_uncertain": "RENDERER_UNAVAILABLE: test"})
    first = client.post(ORCH, headers=H, json=obody(ts)).json()
    assert [s["state"] for s in first["segments"]] == ["UNCERTAIN", "UNCERTAIN"]
    keys = keys_for(ts)
    assert [pr_rows(admin_engine, k) for k in keys] == [1, 1]
    again = client.post(ORCH, headers=H, json=obody(ts, retry_failed=True)).json()
    assert [s["action"] for s in again["segments"]] == ["RECONCILE_BY_ID"] * 2
    assert {i["result"] for i in again["reconciliation"]["items"]} == {"NEEDS_HUMAN_NO_VIDEO_ID"}
    assert again["reconciliation"]["resubmitted"] == 0 and again["resubmitted_in_flight"] == 0
    assert [pr_rows(admin_engine, k) for k in keys] == [1, 1]  # never re-sent
    assert all(s["next_step"].startswith("NEEDS_HUMAN_NO_VIDEO_ID") for s in again["segments"])


# ---- consent + the real path stays gated --------------------------------------------------------------------------
def test_real_provider_needs_consent_for_every_chunk_and_stays_gated(client, admin_engine, monkeypatch):  # noqa: F811
    ts = texts()
    hb = dict(provider_id="heygen", avatar_id=AV, voice_id=VO)
    before_real = real_requests(admin_engine)
    monkeypatch.setattr(pv, "_consents", lambda: {})
    r = client.post(ORCH, headers=H, json=obody(ts, **hb))
    assert r.status_code == 409 and r.json()["error_code"] == "CONSENT_NOT_IN_FORCE"
    assert r.json()["details"]["problems"][0].startswith("AVATAR_CONSENT_MISSING")
    assert job_rows(admin_engine, ts) == 0
    wrong_use = consent(brands=(B,), allowed_uses=("short_presenter",))
    monkeypatch.setattr(pv, "_consents", lambda: {AV: wrong_use})
    r = client.post(ORCH, headers=H, json=obody(ts, **hb))
    assert r.status_code == 409 and r.json()["details"]["problems"][0].startswith("AVATAR_USE_NOT_COVERED")
    assert job_rows(admin_engine, ts) == 0
    ok = consent(brands=(B,), allowed_uses=("long_form_intro",))
    monkeypatch.setattr(pv, "_consents", lambda: {AV: ok})
    out = client.post(ORCH, headers=H, json=obody(ts, **hb)).json()
    assert out["status"] == "INCOMPLETE" and out["timeline"] is None
    states = [s["state"] for s in out["segments"]]
    assert states[0] in ("REFUSED", "HELD"), out["segments"][0]  # gateway: P06 not approved / no GO / paid OFF
    assert [s["action"] for s in out["segments"][1:]] == ["NOT_ATTEMPTED", "NOT_ATTEMPTED"]
    assert real_requests(admin_engine) == before_real  # nothing real was sent
    monkeypatch.setattr(pv, "_consents", lambda: {})
    r = client.post(ORCH, headers=H, json=obody(ts, provider_id="mock", avatar_id=AV, voice_id=VO))
    assert r.status_code == 422  # the mock renders the mock avatar/voice only


# ---- the timeline endpoint ----------------------------------------------------------------------------------------
@needs_ffmpeg
def test_timeline_endpoint_refusals_and_roles(client):  # noqa: F811
    ts = texts()
    done = client.post(ORCH, headers=H, json=obody(ts, assemble=False)).json()
    assert done["status"] == "SEGMENTS_COMPLETE" and done["timeline"] is None
    segs = [{"index": s["index"], "chunk_sha256": s["chunk_sha256"], "job_id": s["job_id"]} for s in done["segments"]]
    chunks = chunks_of(ts)

    def tl(seglist, **kw):
        return client.post(TL, headers=kw.pop("h", H), json={"brand_id": B, "workflow_id": "W08", "chunks": chunks,
                                                             "segments": seglist, **kw})

    cases = {"TIMELINE_SEGMENT_OUT_OF_ORDER": [segs[1], segs[0], segs[2]],
             "TIMELINE_SEGMENT_DUPLICATE": [segs[0], segs[0], segs[1], segs[2]],
             "TIMELINE_SEGMENT_MISSING": [segs[0], segs[2]],
             "TIMELINE_SEGMENT_HASH_MISMATCH": [{**segs[0], "job_id": segs[1]["job_id"]},
                                                {**segs[1], "job_id": segs[0]["job_id"]}, segs[2]]}
    for code, seglist in cases.items():
        r = tl(seglist)
        assert r.status_code == 409 and r.json()["error_code"] == code, (code, r.text)
        assert r.json()["details"]["errors"]
    r = tl([{**segs[0], "job_id": "00000000-0000-0000-0000-000000000000"}, segs[1], segs[2]])
    assert r.json()["error_code"] == "TIMELINE_SEGMENT_MISSING"
    r = tl(segs, workflow_id="W09")
    assert r.status_code == 409 and r.json()["error_code"] == "TIMELINE_SEGMENT_RESOLUTION_MISMATCH"
    assert tl(segs, h=H_VIEW).status_code == 403  # media writes need publisher/brand_editor
    assert tl(segs, h=H_CL).status_code in (401, 403)  # a client principal is refused
    ok = tl(segs)
    assert ok.status_code == 200 and ok.json()["status"] == "RENDERED"
    assert [s["index"] for s in ok.json()["segments"]] == [0, 1, 2]


# ---- production-run entry point -----------------------------------------------------------------------------------
def _run_view(ts, *, decision="READY", tamper=False):
    vc = [{"index": i, "parts": [t[j:j + 1500] for j in range(0, len(t), 1500)], "chars": len(t), "sha256": sha(t)}
          for i, t in enumerate(ts)]
    if tamper:
        vc[0]["parts"] = [vc[0]["parts"][0] + " (edited)"]
    gate = {"decision": decision, "reasons": [] if decision == "READY" else ["SCRIPT_BLOCKED: test"],
            "script_sha256": sha(" ".join(ts))}
    return {"run_id": "r" * 36, "pipeline": "longform", "brand_id": B,
            "stages": [{"index": 14, "evidence": {"presenter_segment": {"workflow_id": "W08", "script_gate": gate,
                                                                        "validated_chunks": vc}}}]}


@needs_ffmpeg
def test_production_presenter_video_uses_only_the_run_gate_chunks(client, admin_engine, monkeypatch):  # noqa: F811
    ts = texts()
    rid = "0e3f1c2a-0000-4000-8000-" + secrets.token_hex(6)
    view = _run_view(ts)
    monkeypatch.setattr(production_b9c.ProductionCoordinator, "get", lambda self, p, run_id: view)
    # the run exists only here, not in the database; its record names no property (whose run it is: test_m46_property_holes.py)
    monkeypatch.setattr(production_b9c.ProductionCoordinator, "_row", lambda self, p, run_id: {"property_id": None})
    url = f"/sandbox/v1/production/runs/{rid}/presenter-video"
    status = client.get(url, headers=H).json()
    assert status["dry_run"] is True and {s["action"] for s in status["segments"]} == {"STATUS_ONLY"}
    assert job_rows(admin_engine, ts) == 0
    r = client.post(url, headers=H, json={"expected_script_sha256": "1" * 64})
    assert r.status_code == 409 and r.json()["error_code"] == "SCRIPT_HASH_MISMATCH"
    r = client.post(url, headers=H, json={"expected_script_sha256": sha(" ".join(ts))})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "ASSEMBLED" and out["script_source"] == "production_run_gate"
    assert out["run_id"] == f"prod-{rid[:8]}" and out["workflow_id"] == "W08"
    assert [s["task_id"] for s in out["segments"]] == [f"run-{rid[:8]}-presenter-{i}" for i in range(3)]
    after = client.get(url, headers=H).json()
    assert [s["state"] for s in after["segments"]] == ["COMPLETED"] * 3 and after["status"] == "SEGMENTS_COMPLETE"
    again = client.post(url, headers=H, json={}).json()
    assert [s["action"] for s in again["segments"]] == ["REUSED"] * 3
    view_t = _run_view(ts, tamper=True)
    monkeypatch.setattr(production_b9c.ProductionCoordinator, "get", lambda self, p, run_id: view_t)
    r = client.post(url, headers=H, json={})
    assert r.status_code == 409 and r.json()["error_code"] == "CHUNK_INTEGRITY"
    view_r = _run_view(ts, decision="REFUSED")
    monkeypatch.setattr(production_b9c.ProductionCoordinator, "get", lambda self, p, run_id: view_r)
    r = client.post(url, headers=H, json={})
    assert r.status_code == 409 and r.json()["error_code"] == "PRESENTER_SCRIPT_NOT_READY"
    assert r.json()["details"]["reasons"] == ["SCRIPT_BLOCKED: test"]
    assert client.post(url, headers=H_CL, json={}).status_code in (401, 403)


BP, PP = "brand-m37-pres", "prop-m37-pres"


@pytest.fixture(scope="module")
def shorts_run(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m37-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m37-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m37-cfg") / "absent.json"))
    pr = inprocess.principals(T1, BP, PP, "tm37")
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=BP, property_id=PP)
    h = {"Authorization": f"Bearer {pr.author.token}"}
    out: dict = {}
    with inprocess.build_client(settings, db, pr.table) as c:
        body = {"brand_id": BP, "property_id": PP, "pipeline": "shorts",
                "planned_date": (date.today() + timedelta(days=320)).isoformat()}
        r = c.post("/sandbox/v1/production/runs", json=body, headers={**h, "Idempotency-Key": "m37-shorts"})
        assert r.status_code in (200, 202), r.text
        out["run"] = r.json()
        rid = r.json()["run_id"]
        out["post"] = c.post(f"/sandbox/v1/production/runs/{rid}/presenter-video", headers=h, json={})
        out["again"] = c.post(f"/sandbox/v1/production/runs/{rid}/presenter-video", headers=h, json={})
        out["status"] = c.get(f"/sandbox/v1/production/runs/{rid}/presenter-video", headers=h)
    mp.undo()
    return out


@needs_ffmpeg
def test_real_w09_production_run_feeds_its_validated_script_into_an_assembled_timeline(shorts_run, admin_engine):
    """OpenAI/Central Brain (mock) script -> claims -> stage-14 gate -> POST .../presenter-video: the stage-14 mock clip
    of the same chunk is the same billable render (REUSED, no second request) and the 9:16 timeline is assembled."""
    seg = {s["index"]: s for s in shorts_run["run"]["stages"]}[14]["evidence"]["presenter_segment"]
    r = shorts_run["post"]
    if seg["script_gate"]["decision"] != "READY":
        assert r.status_code == 409 and r.json()["error_code"] == "PRESENTER_SCRIPT_NOT_READY"
        pytest.skip(f"the seeded W09 script was refused by its gate: {seg['script_gate']['reasons']}")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "ASSEMBLED" and out["workflow_id"] == "W09" and out["script_source"] == "production_run_gate"
    assert [s["action"] for s in out["segments"]] == ["REUSED"]  # stage 14 already rendered this exact chunk
    assert out["segments"][0]["job_id"] == seg["clips"][0]["job_id"]
    assert out["script_sha256"] == seg["script_gate"]["script_sha256"]
    tl = out["timeline"]
    assert tl["checks"]["frame"] == [360, 640] and tl["checks"]["duration_ok"] and tl["checks"]["codec_ok"]
    assert tl["publish"] == "BLOCKED" and tl["synthetic"] is True
    assert [s["action"] for s in shorts_run["again"].json()["segments"]] == ["REUSED"]
    assert shorts_run["status"].json()["status"] == "SEGMENTS_COMPLETE"
    with admin_engine.connect() as c:
        real = c.execute(text("SELECT count(*) FROM provider_requests WHERE brand_id=:b AND synthetic=false"),
                         {"b": BP}).scalar_one()
        n = c.execute(text("SELECT count(*) FROM provider_requests WHERE brand_id=:b AND idempotency_key LIKE"
                           " 'media:video:%'"), {"b": BP}).scalar_one()
    assert real == 0 and n == 1  # one presenter request in total for this run (stage 14), none added


def test_orchestration_rejects_bad_inputs(client):  # noqa: F811
    ts = texts(2)
    assert client.post(ORCH, headers=H, json={**obody(ts), "workflow_id": "W10"}).status_code == 422
    assert client.post(ORCH, headers=H, json={**obody(ts), "extra": 1}).status_code == 422
    one = obody(texts(2), workflow_id="W09")
    r = client.post(ORCH, headers=H, json=one)
    assert r.status_code == 409 and r.json()["error_code"] == "SCRIPT_TOO_LONG"
    assert client.post(ORCH, headers=H_VIEW, json=obody(ts)).status_code == 403
    assert ptl.MAX_SEGMENTS == 8
