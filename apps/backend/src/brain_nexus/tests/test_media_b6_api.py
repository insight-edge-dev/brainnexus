"""/sandbox/v1/creative over the sandbox API and image/voiceover requests through the real provider gateway (Batch 6
lane D; DB-backed, disposable test DB only; brand-med6 inserted here).

The gateway answers prepared image/speech requests only with the mock adapter (synthetic asset refs); the same
requests for the real provider are refused before any adapter exists (no approved decision, cap 0), and no real
adapter is constructed. The local asset store uses a temporary directory (``BN_MEDIA_STORE_DIR``). Another brand,
a client principal and a non-writer are denied. Nothing is rendered beyond previews, sent, or published.
"""

from __future__ import annotations

import hashlib
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.connectors.mock_adapter import MockAdapter
from brain_nexus.connectors.provider_gateway import ProviderGateway
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.contracts import Decision
from brain_nexus.media import provider_tasks
from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.tests.conftest import B1, T1, TOKEN_TABLE, TOKENS, principal
from brain_nexus.tests.media_b6_fixtures import mp4_bytes, wav_bytes
from brain_nexus.tests.wire_rules import wire_errors

B = "brand-med6"
ED, VIEW, CLIENT = (secrets.token_urlsafe(32) for _ in range(3))
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-med-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    VIEW: {"actor_id": "actor-med-viewer", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    CLIENT: {"actor_id": "actor-med-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B},
}
H, H_VIEW, H_CL = ({"Authorization": f"Bearer {t}"} for t in (ED, VIEW, CLIENT))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
M = "/sandbox/v1/creative"
SB = {"storyboard_id": "sb-api", "frame": [1080, 1920], "fps": 30,
      "scenes": [{"scene_id": f"s{i}", "duration_ms": 1500 + 250 * i, "on_screen_text": f"Point {i}"}
                 for i in range(4)]}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand MED6 (media tests)') ON CONFLICT DO NOTHING"),
                  {"b": B, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


# ---- gateway: mock answers, real refused ---------------------------------------------------------------------
def _gw(db, settings):
    return ProviderGateway(db, settings, mock_adapter=MockAdapter(), clock=lambda: 0.0, sleep=lambda s: None,
                           rand=lambda: 0.5)


def test_prepared_image_and_voice_run_only_on_mock_and_real_is_refused(db, settings):
    gw, p = _gw(db, settings), principal()
    img = provider_tasks.prepare_image(provider_tasks.ImageTask(task_id=f"th-{secrets.token_hex(4)}",
                                                                brief="clean title card", width=1280, height=720),
                                       tenant_id=T1, brand_id=B1, correlation_id="corr-med-1")
    out = provider_tasks.submit(gw, p, img)
    assert out["decision"] == Decision.ALLOW.value and out["synthetic"] is True
    assert out["asset"]["storage_ref"].startswith("mock://") and out["asset"]["synthetic"] is True
    again = provider_tasks.submit(gw, p, img)  # idempotent: replayed, never a second call
    assert again["asset"] == out["asset"]
    vo = provider_tasks.prepare_voiceover(provider_tasks.VoiceTask(task_id=f"vo-{secrets.token_hex(4)}",
                                                                   script="Index funds spread risk."),
                                          tenant_id=T1, brand_id=B1, correlation_id="corr-med-2")
    assert provider_tasks.submit(gw, p, vo)["asset"]["kind"] == "audio"
    real = provider_tasks.prepare_image(provider_tasks.ImageTask(task_id=f"th-{secrets.token_hex(4)}",
                                                                 brief="clean title card", width=1280, height=720),
                                        tenant_id=T1, brand_id=B1, correlation_id="corr-med-3", provider_id="openai")
    ro = provider_tasks.submit(gw, p, real)
    assert ro["decision"] != Decision.ALLOW.value and ro["asset"] is None and ro["error_kind"] == "not_authorized"
    assert ro["reason"] in ("PROVIDER_NOT_APPROVED", "MODEL_NOT_ROUTED")
    assert gw.real_adapter_constructions == 0 and gw.real_calls == {}
    held = provider_tasks.prepare_voiceover(provider_tasks.VoiceTask(task_id="vo-x", script="hi", voice_id="v"),
                                            tenant_id=T1, brand_id=B1, correlation_id="c", provider_id="openai")
    assert provider_tasks.submit(gw, p, held)["decision"] == "HOLD"
    cross = provider_tasks.prepare_image(provider_tasks.ImageTask(task_id="th-cross", brief="x", width=64,
                                                                  height=64),
                                         tenant_id=T1, brand_id="brand-a2", correlation_id="c")
    assert provider_tasks.submit(gw, p, cross)["decision"] != Decision.ALLOW.value  # scope mismatch refused


# ---- API -----------------------------------------------------------------------------------------------------
def test_profiles_are_proposed_and_clients_refused(client):
    r = client.get(f"{M}/profiles", headers=H)
    assert r.status_code == 200 and r.json()["status"] == "PROPOSED" and r.json()["approved_count"] == 0
    assert {i["format"] for i in r.json()["items"]} == {"short_video", "long_video"}
    assert all(i["approved_by"] is None for i in r.json()["items"])
    assert client.get(f"{M}/profiles", headers=H_CL).status_code == 403
    assert client.get(f"{M}/profiles").status_code == 401


def test_subtitles_composition_transform_rights_and_tasks(client):
    s = client.post(f"{M}/subtitles", headers=H, json={"segments": [{"text": "Index funds spread risk."}],
                                                       "language": "en"})
    assert s.status_code == 200 and s.json()["errors"] == [] and s.json()["vtt"].startswith("WEBVTT")
    assert wire_errors(s.json()) == []
    v = client.post(f"{M}/subtitles/validate", headers=H, json={"text": s.json()["srt"], "format": "srt"})
    assert v.json()["valid"] is True
    bad = client.post(f"{M}/subtitles/validate", headers=H, json={"text": "WEBVTT\n\nnope", "format": "vtt"})
    assert bad.json()["valid"] is False
    c = client.post(f"{M}/composition", headers=H, json={"storyboard": SB})
    body = c.json()
    assert c.status_code == 200 and body["manifest"]["render_status"] == "MANIFEST_ONLY"
    assert body["rendered"] == {"storyboard_svg": True, "video": False, "audio": False}
    assert body["preview_svg"].startswith("<svg") and len(body["manifest"]["manifest_sha256"]) == 64
    assert client.post(f"{M}/composition", headers=H, json={"storyboard": SB}).json()["manifest"] == body["manifest"]
    t = client.post(f"{M}/transform", headers=H, json={"storyboard": SB, "target_id": "sb-long",
                                                       "format": "long_video"})
    assert t.status_code == 200 and t.json()["storyboard"]["frame"] == [1920, 1080]
    assert t.json()["profile_status"] == "PROPOSED"
    rr = client.post(f"{M}/rights/check", headers=H, json={"use": "youtube", "as_of": "2026-12-20T00:00:00Z",
                                                           "assets": [{"asset_sha256": "a" * 64}]})
    assert rr.json()["all_publishable"] is False and rr.json()["items"][0]["status"] == "BLOCKED"
    tk = client.post(f"{M}/tasks/prepare", headers=H, json={"kind": "image", "image": {
        "task_id": "th-api", "brief": "title card", "width": 1280, "height": 720}})
    assert tk.status_code == 200 and tk.json()["sent"] is False and tk.json()["request"]["operation"] == "image"
    vo = client.post(f"{M}/tasks/prepare", headers=H, json={"kind": "voiceover", "provider_id": "openai",
                                                            "voiceover": {"task_id": "vo-api", "script": "hi",
                                                                          "voice_id": "invented"}})
    assert vo.json()["status"] == "HELD" and vo.json()["request"] is None
    assert client.post(f"{M}/tasks/prepare", headers=H_VIEW, json={"kind": "image", "image": {
        "task_id": "th-api", "brief": "x", "width": 64, "height": 64}}).status_code == 403  # not a writer
    other = client.post(f"{M}/subtitles", headers=H, json={"brand_id": "brand-a1", "segments": [{"text": "x"}]})
    assert other.status_code == 403  # another brand


def test_asset_store_upload_list_validate_and_isolation(client, tmp_path, monkeypatch):
    assert client.get(f"{M}/assets", headers=H).status_code == 503  # store not configured: refused, no default
    monkeypatch.setenv(STORE_ENV, str(tmp_path))
    vid = mp4_bytes(1080, 1920, 30_000)
    u = client.post(f"{M}/assets?label=short", headers={**H, "Content-Type": "application/octet-stream"}, content=vid)
    assert u.status_code == 201, u.text
    sha = u.json()["sha256"]
    assert sha == hashlib.sha256(vid).hexdigest() and u.json()["info"]["video_codec"] == "h264"
    assert u.json()["provenance"]["license_status"] == "UNKNOWN" and u.json()["rights"]["status"] == "BLOCKED"
    dup = client.post(f"{M}/assets", headers={**H, "Content-Type": "application/octet-stream"}, content=vid)
    assert dup.json()["duplicate"] is True
    val = client.get(f"{M}/assets/{sha}/validate?format=short_video&role=video", headers=H)
    assert val.json()["report"]["verdict"] == "PASS" and val.json()["report"]["approval_effect"] == "NONE"
    wav = client.post(f"{M}/assets", headers={**H, "Content-Type": "application/octet-stream"},
                      content=wav_bytes(1.0, 22050, 0.4)).json()["sha256"]
    vr = client.get(f"{M}/assets/{wav}/validate?format=short_video&role=voiceover", headers=H).json()["report"]
    assert vr["verdict"] == "FAIL" and any("sample rate" in x for x in vr["violations"])
    assert len(client.get(f"{M}/assets", headers=H).json()["items"]) == 2
    assert client.get(f"{M}/assets/{sha}", headers=H1).status_code == 404  # brand-a1 cannot see brand-med6
    assert client.get(f"{M}/assets", headers=H1).json()["items"] == []
    assert client.get(f"{M}/assets", headers=H_CL).status_code == 403
    assert client.post(f"{M}/assets", headers=H_VIEW, content=b"x").status_code == 403
