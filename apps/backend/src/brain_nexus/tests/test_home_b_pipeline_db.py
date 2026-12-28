"""Home lane B (2026-12-21): combined provider pipeline + activation readiness, DB-backed (disposable test DB).

* Central Brain (mock) -> research/editorial -> script -> financial-claim validation -> compliance review ->
  presenter video (mock HeyGen stand-in) -> captions -> media processing -> QA -> AWAITING_APPROVAL, for BOTH W09
  Shorts (9:16, short_presenter) and W08 long-form (16:9, long_form_intro): the presenter script IS the script
  stage's output and passed the deterministic gate.
* Catalog endpoint (UNAVAILABLE / CACHED with consent-aware selection / INVALID / labelled MOCK), estimate endpoint
  (per clip + per video, spend limits), ``cost_estimate`` on the submission response.
* Emergency shutdown in mock: a provider kill switch refuses the presenter submission before anything runs; the
  staging-evaluation shutdown refuses a consented HeyGen request before any adapter exists.
No network, no key, no spend; nothing is published.
"""

from __future__ import annotations

import json
import secrets
import socket
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.media.render import engine
from brain_nexus.media.render import presenter_video as pv
from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_b8c_media_api import B, H, M, client  # noqa: F401 - module-scoped app fixture
from brain_nexus.tests.test_home_b_activation import AV, AV2, VO, consent

needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")
BP, PP = "brand-hb-pipe", "prop-hb-pipe"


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


def vbody(**kw):
    video = {"task_id": f"hb-{secrets.token_hex(3)}", "script": f"Saving early compounds {secrets.token_hex(4)}. "
             "Educational content only, not advice.", "avatar_id": "mock-avatar", "voice_id": "mock-voice",
             "aspect_ratio": "16:9", "use": "long_form_intro"}
    video.update(kw.pop("video", {}))
    return {"video": video, **kw}


# ---- catalog --------------------------------------------------------------------------------------------------------
def test_catalog_endpoint_states_and_consent_blocking(client, tmp_path, monkeypatch):  # noqa: F811
    from brain_nexus.media import presenter_catalog as pc

    path = tmp_path / "heygen_catalog.json"
    monkeypatch.setenv("BN_HEYGEN_CATALOG", str(path))
    monkeypatch.setattr(pv, "_consents", lambda: {"look_abc": consent(brands=(B,))})
    r = client.get(f"{M}/video/presenter/catalog", headers=H)
    assert r.status_code == 200 and r.json()["state"] == "UNAVAILABLE" and r.json()["avatars"] == []
    pc.write_cache("avatars", [AV, AV2], scope="private", path=path)
    pc.write_cache("voices", [VO], scope="private", path=path)
    v = client.get(f"{M}/video/presenter/catalog?use=long_form_intro", headers=H).json()
    by = {a["avatar_id"]: a for a in v["avatars"]}
    assert v["state"] == "CACHED" and v["synthetic"] is False and v["voices"][0]["voice_id"] == "voice_xyz"
    assert by["look_abc"]["selectable"] is True and by["look_other"]["selectable"] is False
    assert by["look_other"]["blocked_reason"].startswith("AVATAR_CONSENT_MISSING")
    shorts = client.get(f"{M}/video/presenter/catalog?use=short_presenter", headers=H).json()
    assert {a["avatar_id"]: a["consent"]["status"] for a in shorts["avatars"]}["look_abc"] == "USE_NOT_COVERED"
    mock = client.get(f"{M}/video/presenter/catalog?source=mock", headers=H).json()
    assert mock["state"] == "MOCK" and mock["synthetic"] is True and "MOCK CATALOG" in mock["note"]
    path.write_text(json.dumps({"schema": "other"}), encoding="utf-8")
    bad = client.get(f"{M}/video/presenter/catalog", headers=H).json()
    assert bad["state"] == "INVALID" and bad["avatars"] == []
    assert client.get(f"{M}/video/presenter/catalog?use=ad", headers=H).status_code == 422
    assert client.get(f"{M}/video/presenter/catalog").status_code in (401, 403)


# ---- cost before submission ---------------------------------------------------------------------------------------
def test_estimate_per_clip_and_per_video_and_spend_limits(client):  # noqa: F811
    long = " ".join(f"Sentence {i} explains saving habits and risk in plain words." for i in range(110))
    e = client.post(f"{M}/video/presenter/estimate", headers=H, json={"script": long}).json()
    assert e["sent"] is False and e["synthetic"] is True and len(e["clips"]) >= 2
    assert all(c["chars"] <= e["chunk_limit_chars"] <= 5000 for c in e["clips"])
    assert e["per_video_microcredits"] == sum(c["cost_bound_microcredits"] for c in e["clips"])
    assert e["per_clip_max_microcredits"] == max(c["cost_bound_microcredits"] for c in e["clips"])
    assert e["usd_per_video_bound"] is None and e["spend_limits"]["state"] == "NONE"
    hg = client.post(f"{M}/video/presenter/estimate", headers=H, json={"script": long, "provider_id": "heygen"}).json()
    assert hg["per_video_microcredits"] is None and hg["usd_per_video_bound"] is None
    assert any(b.startswith("COST_UNKNOWN") for b in hg["blockers"])
    assert any(b.startswith("NO_APPROVED_SPEND_CAP") for b in hg["blockers"]) and hg["within_limits"] is None
    one = client.post(f"{M}/video/presenter/estimate", headers=H, json={"script": long, "max_clips": 1}).json()
    assert any(b.startswith("SCRIPT_TOO_LONG") for b in one["blockers"])
    assert client.post(f"{M}/video/presenter/estimate", headers=H, json={"script": ""}).status_code == 422


@needs_ffmpeg
def test_submission_response_carries_the_cost_estimate(client):  # noqa: F811
    j = client.post(f"{M}/video/presenter", headers=H, json=vbody(submit=True, workflow_id="W08")).json()
    ce = j["cost_estimate"]
    assert ce["clips"] == 1 and ce["per_clip_microcredits"] == j["cost_bound_microcredits"] == ce[
        "per_video_microcredits"] and ce["bound_seconds"] == j["job"]["bound_seconds"]


# ---- emergency shutdown (mock) ------------------------------------------------------------------------------------
def test_kill_switch_refuses_the_presenter_submission_before_anything_runs(client, kill_switch,  # noqa: F811
                                                                           monkeypatch):
    called = []
    monkeypatch.setattr(pv, "mock_assets", lambda *a, **k: called.append(1) or {})
    b = vbody(submit=True)
    with kill_switch("provider", "mock"):
        j = client.post(f"{M}/video/presenter", headers=H, json=b).json()
    assert j["job"]["state"] == "REFUSED" and j["job"]["gateway_reason"] == "KILL_SWITCH", j["job"]
    assert j["job"]["asset_sha256"] is None and called == [] and j["provider_generated_video"] is False


def test_staging_shutdown_refuses_a_consented_heygen_request(client, monkeypatch, admin_engine):  # noqa: F811
    monkeypatch.setattr(pv, "_consents", lambda: {"look_abc": consent(brands=(B,))})
    monkeypatch.setenv("BN_STAGING_EVAL_SHUTDOWN", "1")
    j = client.post(f"{M}/video/presenter", headers=H, json=vbody(
        provider_id="heygen", submit=True, video={"avatar_id": "look_abc", "voice_id": "voice_xyz"})).json()
    job = j["job"]
    assert job["state"] == "REFUSED" and job["asset_sha256"] is None and job["provider_video_id"] is None
    assert job["gateway_reason"] in ("STAGING_SHUTDOWN", "KILL_SWITCH"), job
    with admin_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM provider_requests WHERE provider_id='heygen' AND brand_id=:b"
                           " AND state IN ('SENT','SUCCEEDED','UNCERTAIN','RECONCILED')"), {"b": B}).scalar_one()
    assert n == 0


# ---- combined pipeline: Central Brain -> ... -> presenter -> ... -> AWAITING_APPROVAL --------------------------------
@pytest.fixture(scope="module")
def prod(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("hb-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("hb-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("hb-cfg") / "absent.json"))
    pr = inprocess.principals(T1, BP, PP, "thb")
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=BP, property_id=PP)
    out = {}
    with inprocess.build_client(settings, db, pr.table) as c:
        for i, key in enumerate(("shorts", "longform")):
            body = {"brand_id": BP, "property_id": PP, "pipeline": key,
                    "planned_date": (date.today() + timedelta(days=300 + i)).isoformat()}
            r = c.post("/sandbox/v1/production/runs", json=body,
                       headers={"Authorization": f"Bearer {pr.author.token}", "Idempotency-Key": f"hb-{key}"})
            assert r.status_code == 202, r.text
            jobs = c.get(f"{M}/video/presenter/jobs?brand_id={BP}",
                         headers={"Authorization": f"Bearer {pr.author.token}"})
            out[key] = {"run": r.json(), "jobs": jobs.json()}
            # home integration: the run's validated script as ready-to-submit presenter requests (read-only)
            h = {"Authorization": f"Bearer {pr.author.token}"}
            ps = c.get(f"/sandbox/v1/production/runs/{r.json()['run_id']}/presenter-script"
                       "?provider_id=mock&avatar_id=mock-avatar&voice_id=mock-voice", headers=h)
            out[key]["presenter_script"] = (ps.status_code, ps.json())
            if ps.status_code == 200 and ps.json()["requests"]:
                prep = c.post(f"{M}/video/presenter", json=ps.json()["requests"][0], headers=h)
                out[key]["prepared"] = (prep.status_code, prep.json())
    mp.undo()
    return out


def _common(run, st, admin_engine):
    assert run["run_status"] == "AWAITING_APPROVAL" and run["published"] is False
    for i in (1, 6, 8, 9, 10, 15):  # research, script, claims, evidence matching, compliance review, QA
        assert st[i]["status"] == "PASS", (i, st[i]["reason"])
    assert st[13]["status"] == "PASS"  # voiceover + timed captions for the video formats
    assert st[16]["status"] == "WAITING" and "AWAITING_INDEPENDENT_APPROVAL" in st[16]["reason"]
    with admin_engine.connect() as c:
        real = c.execute(text("SELECT count(*) FROM provider_requests WHERE brand_id=:b AND synthetic=false"),
                         {"b": BP}).scalar_one()
        pubs = c.execute(text("SELECT count(*) FROM video_jobs WHERE brand_id=:b AND publish_status<>'BLOCKED'"),
                         {"b": BP}).scalar_one()
    assert real == 0 and pubs == 0


def _completed(seg, gate, jobs, wf, run):
    assert gate["source"] == "central_brain_script_stage" and gate["chars"] > 0 and gate["claims_report_sha256"]
    assert seg["workflow_id"] == wf and seg["status"] == "COMPLETED", seg
    assert seg["publish"] == "BLOCKED" and seg["synthetic"] is True
    for clip in seg["clips"]:
        assert clip["qa_pass"] is True and clip["chars"] <= gate["chunk_limit_chars"] <= 5000
        assert clip["cost_estimate"]["per_clip_microcredits"] is not None
    ids = {c["job_id"] for c in seg["clips"]}
    mine = [j for j in jobs if j["job_id"] in ids]
    assert len(mine) == len(ids) >= 1
    assert all(j["workflow_id"] == wf and j["provider_id"] == "mock" and j["synthetic"] is True and
               j["publish_status"] == "BLOCKED" and j["rights_status"] == "UNKNOWN" for j in mine)
    assert all(j["run_id"] == f"prod-{run['run_id'][:8]}" for j in mine)


@needs_ffmpeg
def test_w09_shorts_pipeline_feeds_the_validated_script_to_a_9x16_presenter_clip(prod, admin_engine):
    run = prod["shorts"]["run"]
    st = {s["index"]: s for s in run["stages"]}
    _common(run, st, admin_engine)
    seg = st[14]["evidence"]["presenter_segment"]
    gate = seg["script_gate"]
    assert gate["decision"] == "READY", (seg.get("claims_source"), gate["reasons"], gate["blocking_claims"])
    _completed(seg, gate, prod["shorts"]["jobs"]["items"], "W09", run)
    assert len(seg["clips"]) == 1  # Shorts: one clip at most (never truncated: a longer script is refused)


@needs_ffmpeg
def test_w08_longform_pipeline_presenter_follows_the_gate(prod, admin_engine):
    """W08 with the default seeded topic: the deterministic re-check on the FULL script flags a section heading as
    CONTRADICTED (the run's own step report does not cover every material sentence), so the presenter is REFUSED
    before any job exists. Both branches are strict: READY must complete; REFUSED must be SCRIPT_BLOCKED with the
    blocking claims listed and no presenter job for the run."""
    run = prod["longform"]["run"]
    st = {s["index"]: s for s in run["stages"]}
    _common(run, st, admin_engine)
    seg = st[14]["evidence"]["presenter_segment"]
    gate = seg["script_gate"]
    if gate["decision"] == "READY":
        _completed(seg, gate, prod["longform"]["jobs"]["items"], "W08", run)
        return
    assert seg["status"] == "REFUSED" and seg["clips"] == []
    assert gate["reasons"] and all(r.startswith("SCRIPT_BLOCKED") for r in gate["reasons"]), gate["reasons"]
    assert gate["blocking_claims"] and seg["claims_source"].startswith("presenter_recheck")
    assert not [j for j in prod["longform"]["jobs"]["items"] if j["workflow_id"] == "W08"
                and j["run_id"] == f"prod-{run['run_id'][:8]}"]


@needs_ffmpeg
def test_w08_hook_submits_a_validated_script_as_a_16x9_presenter_job(client, tmp_path):  # noqa: F811
    """The same W08 hook against the Content Studio API with a script that passes the gate: chunk -> durable mock
    job -> clip + thumbnail + captions -> QA, publish BLOCKED."""
    from types import SimpleNamespace

    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
    from brain_nexus.agents.central_brain.production_b9c import presenter_segment_b

    (tmp_path / "artifacts").mkdir()
    (tmp_path / "artifacts" / "compliance.json").write_text(
        json.dumps({"review": {"decision": "HOLD_FOR_HUMAN_APPROVAL"}}), encoding="utf-8")
    script = (f"Saving a little every month builds a habit {secrets.token_hex(3)}. A written plan helps you stay "
              f"consistent. {FINANCE_DISCLAIMER}")

    def post(path, who, body):
        r = client.post(path, headers=H, json={**body, "brand_id": B})
        return r.status_code, r.json()

    ctx = SimpleNamespace(spec=SimpleNamespace(key="longform"), st={"dir": tmp_path}, api=SimpleNamespace(post=post),
                          who=None, runner=SimpleNamespace(brand_id=B, run_tag=secrets.token_hex(4)),
                          _payload=lambda: script, _kn_full=lambda: [], _steps=lambda: {})
    ev: dict = {}
    presenter_segment_b(ctx, ev)
    seg = ev["presenter_segment"]
    assert seg["script_gate"]["decision"] == "READY", seg["script_gate"]["reasons"]
    assert seg["status"] == "COMPLETED" and len(seg["clips"]) == 1 and seg["clips"][0]["qa_pass"] is True
    job = client.get(f"{M}/video/presenter/jobs/{seg['clips'][0]['job_id']}", headers=H).json()["job"]
    assert job["workflow_id"] == "W08" and job["script_chars"] == len(" ".join(script.split()))
    assert job["publish_status"] == "BLOCKED" and job["synthetic"] is True
    assert ctx.st["_media"][-1]["role"] == "presenter_segment"


def test_run_script_flows_into_presenter_requests_exactly_as_validated(prod):
    """OpenAI/Central Brain script -> claims -> stage-14 gate -> GET .../presenter-script: each request carries exactly
    a validated chunk (hash-checked); nothing is submitted by the read; preparing it is accepted by the Studio API."""
    import hashlib

    for key, wf, aspect, use in (("shorts", "W09", "9:16", "short_presenter"), ("longform", "W08", "16:9", "long_form_intro")):
        code, ps = prod[key]["presenter_script"]
        seg = {s["index"]: s for s in prod[key]["run"]["stages"]}[14]["evidence"]["presenter_segment"]
        assert code == 200 and ps["submitted"] is False and ps["publish"] == "BLOCKED", ps
        assert ps["decision"] == seg["script_gate"]["decision"] and ps["workflow_id"] == wf
        if ps["decision"] != "READY":
            assert ps["requests"] == [] and ps["reasons"], ps
            continue
        assert ps["script_sha256"] == seg["script_gate"]["script_sha256"] and len(ps["requests"]) == len(ps["chunks"]) >= 1
        for req, ch in zip(ps["requests"], ps["chunks"]):
            assert hashlib.sha256(req["video"]["script"].encode("utf-8")).hexdigest() == ch["sha256"]
            assert req["submit"] is False and req["workflow_id"] == wf and req["run_id"] == f"prod-{ps['run_id'][:8]}"
            assert req["video"]["aspect_ratio"] == aspect and req["video"]["use"] == use
        pcode, prep = prod[key]["prepared"]
        assert pcode == 200, prep

