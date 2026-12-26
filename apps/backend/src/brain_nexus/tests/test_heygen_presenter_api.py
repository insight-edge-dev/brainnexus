"""Content Studio presenter (HeyGen pilot) endpoint, DB-backed (2026-12-21 office HeyGen lane). Disposable test DB;
no network: the mock answers in the sandbox, the real provider is refused (closed gate) or held (no consent)."""

from __future__ import annotations

import secrets

import pytest

from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.tests.test_b8c_media_api import H, H_CL, M, client  # noqa: F401 - module-scoped app fixture
from brain_nexus.tests.wire_rules import wire_errors



@pytest.fixture(autouse=True)
def _store(tmp_path, monkeypatch):
    monkeypatch.setenv(STORE_ENV, str(tmp_path))
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(tmp_path / "none.json"))  # not the settings of the machine it runs on


SCRIPT = "Mutual funds pool money from many investors. Returns are not guaranteed; read the scheme documents."


def body(**kw):
    video = {"task_id": f"pv-{secrets.token_hex(3)}", "script": SCRIPT, "avatar_id": "mock-avatar",
             "voice_id": "mock-voice", "aspect_ratio": "16:9", "use": "long_form_intro"}
    video.update(kw.pop("video", {}))
    return {"video": video, **kw}


def test_prepared_only_without_submit(client):  # noqa: F811
    r = client.post(f"{M}/video/presenter", headers=H, json=body(workflow_id="W08"))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["operation"] == "video" and j["decision"] == "NOT_SENT" and j["bound_seconds"] == 60
    assert j["publish"] == "BLOCKED" and j["provider_generated_video"] is False and j["synthetic"] is True
    assert wire_errors(j) == []


def test_mock_submit_returns_a_synthetic_reference(client):  # noqa: F811
    j = client.post(f"{M}/video/presenter", headers=H, json=body(submit=True, workflow_id="W08")).json()
    assert j["decision"] == "ALLOW" and j["asset_is_mock"] is True and j["synthetic"] is True
    assert j["asset"]["kind"] == "video" and j["asset"]["storage_ref"].startswith("mock://")


def test_real_provider_is_held_without_consent_and_never_reaches_heygen(client):  # noqa: F811
    j = client.post(f"{M}/video/presenter", headers=H, json=body(
        provider_id="heygen", submit=True, video={"avatar_id": "look_unconsented", "voice_id": "voice_x"})).json()
    assert j["decision"] == "HOLD" and j["prepared"] == "HELD" and "AVATAR_CONSENT_MISSING" in j["presented_as"]
    assert j["asset"] is None and j["consent_required"] is True


@pytest.mark.parametrize("bad", [{"workflow_id": "W12"}, {"video": {"script": "x" * 5001}},
                                 {"video": {"aspect_ratio": "21:9"}}, {"video": {"speed": 3}}])
def test_validation(client, bad):  # noqa: F811
    assert client.post(f"{M}/video/presenter", headers=H, json=body(**bad)).status_code == 422


def test_client_viewer_cannot_generate(client):  # noqa: F811
    assert client.post(f"{M}/video/presenter", headers=H_CL, json=body()).status_code in (401, 403)
