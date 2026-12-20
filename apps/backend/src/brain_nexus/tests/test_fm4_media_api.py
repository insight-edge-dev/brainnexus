"""Final mission fm-4-media: /sandbox/v1/creative media-capability endpoints (C063/C029/C032/C030 through the Central
Brain step engine, run records registered), HTTP Range on download/preview (DB-backed, disposable test DB only;
brand-fm4 inserted here). Assets go to ``tmp_path``. No provider call."""

from __future__ import annotations

import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.media.render import audio as raudio
from brain_nexus.media.render import engine
from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.tests.conftest import T1, TOKEN_TABLE

B, OTHER = "brand-fm4", "brand-fm4-other"
ED, VIEW, CLIENT, ED2 = (secrets.token_urlsafe(32) for _ in range(4))
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-fm4-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    VIEW: {"actor_id": "actor-fm4-viewer", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    CLIENT: {"actor_id": "actor-fm4-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B},
    ED2: {"actor_id": "actor-fm4-other", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": OTHER},
}
H, H_VIEW, H_CL, H2 = ({"Authorization": f"Bearer {t}"} for t in (ED, VIEW, CLIENT, ED2))
M = "/sandbox/v1/creative"
needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        for b, name in ((B, "Brand FM4 (media tests)"), (OTHER, "Brand FM4 other")):
            c.execute(text("INSERT INTO brands VALUES (:b, :t, :n) ON CONFLICT DO NOTHING"), {"b": b, "t": T1, "n": name})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _upload_wav(client, ms: int = 1500) -> tuple[str, bytes]:
    data = raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=ms))
    r = client.post(f"{M}/assets", headers=H, content=data, params={"label": "uploaded audio"})
    assert r.status_code == 201, r.text
    return r.json()["sha256"], data


def test_range_requests_on_download_and_preview(client, tmp_path, monkeypatch):
    monkeypatch.setenv(STORE_ENV, str(tmp_path / "store"))
    sha, data = _upload_wav(client)
    n = len(data)
    for path in (f"{M}/assets/{sha}/download", f"{M}/assets/{sha}/preview"):
        full = client.get(path, headers=H)
        assert full.status_code == 200 and full.content == data and full.headers["accept-ranges"] == "bytes"
        assert full.headers["etag"] == f'"{sha}"'
        r = client.get(path, headers={**H, "Range": "bytes=0-99"})
        assert r.status_code == 206 and r.content == data[:100]
        assert r.headers["content-range"] == f"bytes 0-99/{n}" and r.headers["content-length"] == "100"
        assert r.headers["x-content-sha256"] == sha
        r = client.get(path, headers={**H, "Range": "bytes=-10"})
        assert r.status_code == 206 and r.content == data[-10:]
        r = client.get(path, headers={**H, "Range": f"bytes={n - 5}-"})
        assert r.status_code == 206 and r.content == data[-5:]
        r = client.get(path, headers={**H, "Range": f"bytes=0-{n + 1000}"})  # end clamped
        assert r.status_code == 206 and r.content == data
        r = client.get(path, headers={**H, "Range": f"bytes={n}-"})
        assert r.status_code == 416 and r.headers["content-range"] == f"bytes */{n}" and sha not in r.text
        assert client.get(path, headers={**H, "Range": "bytes=0-1,5-9"}).status_code == 200  # multi-range: full
        assert client.get(path, headers={**H, "Range": "bytes=9-1"}).status_code == 200  # invalid: ignored
        r = client.get(path, headers={**H, "Range": "bytes=0-9", "If-Range": '"stale"'})
        assert r.status_code == 200 and r.content == data
        r = client.get(path, headers={**H, "Range": "bytes=0-9", "If-Range": f'"{sha}"'})
        assert r.status_code == 206
        # authorization and brand scope are checked before any byte (a range request changes nothing)
        assert client.get(path, headers={**H_CL, "Range": "bytes=0-9"}).status_code == 403
        assert client.get(path, headers={**H2, "Range": "bytes=0-9"}).status_code == 404
        assert client.get(path, headers={"Range": "bytes=0-9"}).status_code == 401
        assert client.get(path, params={"brand_id": OTHER}, headers={**H, "Range": "bytes=0-9"}).status_code == 403


def test_clearance_localize_and_encoding_qa_run_through_the_engine_and_register(client, tmp_path, monkeypatch):
    monkeypatch.setenv(STORE_ENV, str(tmp_path / "store"))
    sha, _ = _upload_wav(client)
    body = {"workflow_id": "W26"}
    assert client.post(f"{M}/audio/clearance", headers=H_VIEW, json=body).status_code == 403
    assert client.post(f"{M}/audio/clearance", headers=H_CL, json=body).status_code == 403
    r = client.post(f"{M}/audio/clearance", headers=H, json=body)
    assert r.status_code == 200, r.text
    c = r.json()
    run = c["runs"][0]
    assert c["status"] == "HELD" and c["publish"] == "BLOCKED" and c["approval_effect"] == "NONE"
    assert (run["role_id"], run["capability_id"], run["workflow_id"]) == ("A43", "C030", "W26")
    assert run["runtime"] == "central_brain.step_engine" and run["evidence_id"] and run["plan_sha256"]
    assert sha in run["output"]["blocked"]  # uploaded licence UNKNOWN (never caller-asserted) => BLOCKED
    lc = client.get(f"{M}/assets/{run['record_sha256']}/lifecycle", headers=H)
    assert lc.status_code == 200 and lc.json()["asset"]["state"] == "ACTIVE"
    rec = client.get(run["record_download_path"], headers=H).json()
    assert rec["record"] == "media_capability_run.v1" and rec["evidence_id"] == run["evidence_id"]
    missing = client.post(f"{M}/audio/clearance", headers=H,
                          json={"workflow_id": "W10", "assets": [{"asset_sha256": "0" * 64}]})
    assert missing.status_code == 404
    assert client.post(f"{M}/audio/clearance", headers=H, json={"workflow_id": "W09"}).status_code == 422

    loc = client.post(f"{M}/localize", headers=H, json={
        "workflow_id": "W09", "target_locales": ["es", "fr"],
        "source_segments": [{"text": "Save a little", "start_ms": 0, "end_ms": 2000}],
        "translations": [{"locale": "es", "lines": ["Ahorra un poco"], "translator": "test-fixture-human-translator",
                          "method": "human"}]})
    assert loc.status_code == 200, loc.text
    lj = loc.json()
    assert lj["status"] == "HELD" and [a["role"] for a in lj["assets"]] == ["vtt_es"]
    bad = client.post(f"{M}/localize", headers=H, json={
        "workflow_id": "W09", "target_locales": ["es"], "source_segments": [{"text": "x"}],
        "translations": [{"locale": "es", "lines": ["y"], "translator": "t", "method": "machine"}]})
    assert bad.status_code == 422  # machine translation is not a typed human translation

    enc = client.post(f"{M}/qa/encoding", headers=H, json={"asset_sha256": sha, "format": "short_video",
                                                           "workflow_id": "W09"})
    assert enc.status_code == 200, enc.text
    assert enc.json()["status"] == "HELD" and enc.json()["runs"][0]["capability_id"] == "C063"


@needs_ffmpeg
def test_audio_qa_measures_loudness_and_video_render_holds_untranslated_locale(client, tmp_path, monkeypatch):
    monkeypatch.setenv(STORE_ENV, str(tmp_path / "store"))
    sha, _ = _upload_wav(client, 3000)
    r = client.post(f"{M}/qa/audio", headers=H, json={"asset_sha256": sha, "workflow_id": "W08",
                                                      "script": "Hello there."})
    assert r.status_code == 200, r.text
    out = r.json()["runs"][0]["output"]
    assert out["loudness"]["integrated_lufs"] is not None and out["speech_synthesized"] is False
    from brain_nexus.media.render import samples

    sb, cap, _ = samples.w09_outputs()
    v = client.post(f"{M}/render/video", headers=H, json={
        "format": "short_video", "storyboard": sb.model_dump(mode="json"), "captions": cap.model_dump(mode="json"),
        "width": 180, "height": 320, "target_locales": ["de"]})
    assert v.status_code == 200, v.text
    runs = {x["capability_id"]: x for x in v.json()["capability_runs"]}
    assert runs["C032"]["status"] == "HELD" and set(runs) == {"C028", "C063", "C029", "C032"}
    for x in runs.values():
        assert client.get(f"{M}/assets/{x['record_sha256']}/lifecycle", headers=H).status_code == 200
    vid = v.json()["assets"][0]
    part = client.get(vid["download_path"], headers={**H, "Range": "bytes=0-1023"})
    assert part.status_code == 206 and len(part.content) == 1024 and part.headers["content-type"] == "video/mp4"
    assert client.get(f"{M}/delivery/profiles", headers=H_CL).status_code == 403
    prof = client.get(f"{M}/delivery/profiles", headers=H_VIEW).json()
    assert prof["owner_decision"] == "PENDING_OWNER" and {p["profile"]["profile_id"] for p in prof["profiles"]} == {
        "h264_aac_mp4", "vp9_opus_webm", "av1_opus_webm"}
    dv = client.post(f"{M}/render/delivery", headers=H, json={"asset_sha256": vid["asset_sha256"],
                                                              "profile_id": "vp9_opus_webm"})
    assert dv.status_code == 200, dv.text
    d = dv.json()
    assert d["status"] == "RENDERED" and d["asset"]["mime_type"] == "video/webm" and d["publish"] == "BLOCKED"
    w = client.get(f"{M}/assets/{d['asset']['asset_sha256']}/preview", headers={**H, "Range": "bytes=0-3"})
    assert w.status_code == 206 and w.content == b"\x1a\x45\xdf\xa3"
    assert client.get(f"{M}/assets/{d['asset']['asset_sha256']}/lifecycle", headers=H).status_code == 200
    assert client.post(f"{M}/render/delivery", headers=H_VIEW,
                       json={"asset_sha256": vid["asset_sha256"]}).status_code == 403


def test_w10_cover_concepts_endpoint_runs_c025(client, tmp_path, monkeypatch):
    import io

    from PIL import Image

    monkeypatch.setenv(STORE_ENV, str(tmp_path / "store"))
    buf = io.BytesIO()
    Image.new("RGB", (640, 360), "#335577").save(buf, format="PNG")
    sha = client.post(f"{M}/assets", headers=H, content=buf.getvalue()).json()["sha256"]
    body = {"workflow_id": "W10", "variant": "9:16", "concepts": [
        {"concept_id": "up", "headline": "Uploaded image", "asset_sha256": sha},
        {"concept_id": "tpl", "headline": "Save every week", "keywords": ["save"]}]}
    assert client.post(f"{M}/render/thumbnail/concepts", headers=H_VIEW, json=body).status_code == 403
    r = client.post(f"{M}/render/thumbnail/concepts", headers=H, json=body)
    assert r.status_code == 200, r.text
    j = r.json()
    run = j["capability_runs"][0]
    assert (run["role_id"], run["capability_id"], run["workflow_id"]) == ("A20", "C025", "W10")
    assert run["runtime"] == "central_brain.step_engine" and j["checks"]["selected_concept_id"] == "tpl"
    assert j["assets"][0]["publish_status"] == "BLOCKED"
    for s in (j["assets"][0]["asset_sha256"], run["record_sha256"]):
        assert client.get(f"{M}/assets/{s}/lifecycle", headers=H).status_code == 200
    miss = {**body, "concepts": [{"concept_id": "m", "headline": "m", "asset_sha256": "0" * 64}]}
    assert client.post(f"{M}/render/thumbnail/concepts", headers=H, json=miss).status_code == 404
