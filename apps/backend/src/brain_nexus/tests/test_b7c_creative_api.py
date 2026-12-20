"""Batch 7 lane C: /sandbox/v1/creative render + download over the sandbox API, and image/speech requests from the
render pipeline through the real provider gateway (DB-backed, disposable test DB only; brand-b7c inserted here).

Rendered assets go to a temporary local store (``BN_MEDIA_STORE_DIR``); downloads carry the content type and a
verified ``X-Content-SHA256``; another brand, a client principal and a non-writer are denied. The gateway answers
the pipeline's image/speech requests with the mock adapter only (synthetic references, never used as pixels); the
real provider is refused and no real adapter is constructed.
"""

from __future__ import annotations

import hashlib
import io
import secrets

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.connectors.mock_adapter import MockAdapter
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.media.provider_tasks import ImageTask, VoiceTask
from brain_nexus.media.render import engine, samples
from brain_nexus.media.render import pipelines as P
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.tests.conftest import B1, T1, TOKEN_TABLE, TOKENS, principal
from brain_nexus.tests.wire_rules import wire_errors

B = "brand-b7c"
ED, VIEW, CLIENT = (secrets.token_urlsafe(32) for _ in range(3))
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-b7c-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    VIEW: {"actor_id": "actor-b7c-viewer", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    CLIENT: {"actor_id": "actor-b7c-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B},
}
H, H_VIEW, H_CL = ({"Authorization": f"Bearer {t}"} for t in (ED, VIEW, CLIENT))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
M = "/sandbox/v1/creative"
needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand B7C (render tests)') ON CONFLICT DO NOTHING"),
                  {"b": B, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def test_render_static_and_download_with_checksum_scope_and_roles(client, tmp_path, monkeypatch):
    body = {"headline": "Compound interest", "body": "Interest earns interest.", "image_format": "jpeg"}
    assert client.post(f"{M}/render/static", headers=H, json=body).status_code == 503  # no store: refused
    monkeypatch.setenv(STORE_ENV, str(tmp_path))
    r = client.post(f"{M}/render/static", headers=H, json=body)
    assert r.status_code == 200, r.text
    b = r.json()
    assert wire_errors(b) == [] and b["status"] == "RENDERED" and b["publish"] == "BLOCKED"
    a = b["assets"][0]
    assert a["mime_type"] == "image/jpeg" and (a["width"], a["height"]) == (1080, 1080) and a["synthetic"] is True
    assert a["rights"]["status"] == "BLOCKED" and a["publish_status"] == "BLOCKED"
    d = client.get(a["download_path"], headers=H)
    assert d.status_code == 200 and d.headers["content-type"] == "image/jpeg"
    assert d.headers["x-content-sha256"] == a["asset_sha256"] == hashlib.sha256(d.content).hexdigest()
    assert d.headers["x-synthetic"] == "true" and "attachment" in d.headers["content-disposition"]
    assert Image.open(io.BytesIO(d.content)).size == (1080, 1080)
    assert client.get(f"{M}/assets/{a['asset_sha256']}/download", headers=H1).status_code == 404  # other brand
    assert client.get(a["download_path"], headers=H_CL).status_code == 403  # client principal
    assert client.post(f"{M}/render/static", headers=H_VIEW, json=body).status_code == 403  # not a writer
    assert client.post(f"{M}/render/static", headers=H, json={**body, "brand_id": "brand-a1"}).status_code == 403
    assert client.get(f"{M}/assets/{'0' * 64}/download", headers=H).status_code == 404
    # tampered bytes are never served
    st = LocalAssetStore(tmp_path)
    obj = tmp_path / T1 / B / "objects" / a["asset_sha256"][:2] / a["asset_sha256"]
    obj.write_bytes(b"tampered")
    assert client.get(a["download_path"], headers=H).status_code == 409
    assert st.head(T1, B, a["asset_sha256"]).sha256 == a["asset_sha256"]


def test_renderer_status_thumbnail_from_cover_and_w10(client, tmp_path, monkeypatch):
    monkeypatch.setenv(STORE_ENV, str(tmp_path))
    s = client.get(f"{M}/renderer", headers=H).json()
    assert s["image_renderer"] == "pillow" and s["layout_brand_approved"] is False
    assert s["real_generation"] == "DISABLED_REAL_MOCK_ONLY" and "GPL" in s["ffmpeg_license"]
    _, _, cover = samples.w09_outputs()
    t = client.post(f"{M}/render/thumbnail", headers=H,
                    json={"variant": "9:16", "cover": cover.model_dump(mode="json"), "workflow_id": "W09"}).json()
    assert t["status"] == "RENDERED" and t["capability_runs"][0]["capability_id"] == "C025"
    assert t["profile_status"] == "PROPOSED" and t["assets"][0]["height"] == 1920
    t2 = client.post(f"{M}/render/thumbnail", headers=H, json={"variant": "16:9", "headline": "Basics"}).json()
    assert (t2["assets"][0]["width"], t2["assets"][0]["height"]) == (1280, 720)
    assert client.post(f"{M}/render/thumbnail", headers=H, json={"variant": "16:9"}).status_code == 422
    w = client.post(f"{M}/render/w10", headers=H, json={"design": samples.w10_design().model_dump(mode="json")})
    assert w.status_code == 200 and w.json()["status"] == "RENDERED" and w.json()["workflow_id"] == "W10"


@needs_ffmpeg
def test_render_video_short_over_api_with_sidecar_download(client, tmp_path, monkeypatch):
    monkeypatch.setenv(STORE_ENV, str(tmp_path))
    sb, cap, _ = samples.w09_outputs()
    r = client.post(f"{M}/render/video", headers=H, json={
        "format": "short_video", "storyboard": sb.model_dump(mode="json"), "captions": cap.model_dump(mode="json"),
        "width": 144, "height": 256})
    assert r.status_code == 200, r.text
    b = r.json()
    roles = {a["role"]: a for a in b["assets"]}
    assert roles["video"]["video_codec"] == "h264" and roles["video"]["audio_codec"] == "aac"
    assert {c["capability_id"] for c in b["capability_runs"]} == {"C028", "C063", "C029"}
    vtt = client.get(roles["vtt"]["download_path"], headers=H)
    assert vtt.headers["content-type"].startswith("text/vtt") and vtt.content.startswith(b"WEBVTT")
    mp4 = client.get(roles["video"]["download_path"], headers=H)
    assert mp4.headers["content-type"] == "video/mp4" and mp4.content[4:8] == b"ftyp"
    assert client.post(f"{M}/render/video", headers=H, json={
        "format": "short_video", "storyboard": sb.model_dump(mode="json"), "width": 145, "height": 256}
    ).status_code == 422  # odd dims refused before rendering


def test_pipeline_image_and_speech_requests_only_through_the_gateway(db, settings, tmp_path):
    gw = ProviderGateway(db, settings, mock_adapter=MockAdapter(), clock=lambda: 0.0, sleep=lambda s: None,
                         rand=lambda: 0.5)
    ctx = P.RenderContext(store=LocalAssetStore(tmp_path), tenant_id=T1, brand_id=B1, as_of="2026-12-20T00:00:00Z",
                          gateway=gw, principal=principal(), correlation_id="corr-b7c-1")
    tid = secrets.token_hex(4)
    mock = P.request_image(ctx, ImageTask(task_id=f"th-{tid}", brief="clean title card", width=1280, height=720))
    assert mock["decision"] == "ALLOW" and mock["synthetic"] is True and mock["asset"]["synthetic"] is True
    assert mock["used_in_render"] is False and mock["asset"]["storage_ref"].startswith("mock://")
    vo = P.request_speech(ctx, VoiceTask(task_id=f"vo-{tid}", script="Interest earns interest."))
    assert vo["decision"] == "ALLOW" and vo["asset"]["kind"] == "audio" and vo["synthetic"] is True
    real = P.request_image(ctx, ImageTask(task_id=f"th-r-{tid}", brief="clean title card", width=1280, height=720),
                           provider_id="openai")
    assert real["decision"] != "ALLOW" and real["asset"] is None
    real_vo = P.request_speech(ctx, VoiceTask(task_id=f"vo-r-{tid}", script="x", voice_id="invented"),
                               provider_id="openai")
    assert real_vo["prepared"] == "HELD" and real_vo["decision"] == "HOLD"  # no owner-approved voice
    assert gw.real_adapter_constructions == 0 and gw.real_calls == {}
    b = P.render_static_creative(ctx, headline="Title", image_task=ImageTask(task_id=f"th-s-{tid}", brief="card",
                                                                             width=1080, height=1080))
    assert b.provider_tasks[0]["decision"] == "ALLOW" and b.assets[0].synthetic is True  # SANDBOX layout pixels
