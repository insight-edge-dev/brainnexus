"""Mission 39: GET /sandbox/v1/providers/elevenlabs/readiness (read-only; same logic as the CLI readiness).

No DB, no network. The credential is reported as present/absent only: its value never appears in the response.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
from pathlib import Path

import pytest

URL = "/sandbox/v1/providers/elevenlabs/readiness"


@pytest.fixture
def api(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("BN_PROTO_AUDIT_HMAC_KEY", os.environ.get("BN_PROTO_AUDIT_HMAC_KEY") or secrets.token_hex(32))
    monkeypatch.setenv("BN_PROTO_APP_PASSWORD", os.environ.get("BN_PROTO_APP_PASSWORD") or "db-free-test-only")
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(tmp_path / "providers.json"))  # absent
    monkeypatch.setenv("BN_ELEVENLABS_VOICES", str(tmp_path / "voices.json"))  # absent
    monkeypatch.delenv("BN_PROVIDER_REAL_ENABLED", raising=False)
    from brain_nexus.app import create_app
    from brain_nexus.config.settings import load_settings
    from brain_nexus.core.authz import DevTokenAuthenticator

    ops, cli = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    table = {ops: {"actor_id": "actor-el-ops", "roles": ["brand_editor"], "tenant_id": "tenant-a",
                   "brand_id": "brand-a1"},
             cli: {"actor_id": "actor-el-client", "roles": ["client_viewer"], "tenant_id": "tenant-a",
                   "brand_id": "brand-a1"}}
    app = create_app(settings=load_settings(), authn=DevTokenAuthenticator(table))
    return TestClient(app), {"Authorization": f"Bearer {ops}"}, {"Authorization": f"Bearer {cli}"}


def test_refuses_anonymous_and_client_principals(api):
    client, _ops, cli = api
    assert client.get(URL).status_code == 401
    assert client.get(URL, headers=cli).status_code == 403
    assert client.post(URL, headers=cli).status_code == 405


def test_key_absent_reports_not_ready_with_owner_actions(api, monkeypatch):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    for name in ("ELEVENLABS_VOICE_ID_EN", "ELEVENLABS_VOICE_ID_HI"):
        monkeypatch.delenv(name, raising=False)
    client, ops, _ = api
    assert client.get(URL, headers=ops).json()["voices"] == {}  # no voice is built in
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_EN", "testVoiceEn")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID_HI", "testVoiceHi")
    r = client.get(URL, headers=ops)
    assert r.status_code == 200
    body = r.json()
    assert body["ready"] is False and body["network_calls"] == 0 and body["synthetic"] is True
    assert body["real_execution"] == "DISABLED"
    assert {"CREDENTIAL_ABSENT", "PURCHASE_PENDING", "PROVIDER_CONFIG_MISSING", "REAL_EXECUTION_DISABLED"} <= set(
        body["missing"])
    assert any(c["check"] == "activation_records" and c["status"] == "NOT_CHECKED" for c in body["checks"])
    assert body["model_id"] == "eleven_multilingual_v2" and set(body["voices"]) == {"en", "hi"}
    assert all({"order", "who", "action"} == set(a) for a in body["next_actions"])


def test_key_present_is_a_boolean_and_never_returned(api, monkeypatch):
    value = "el-test-" + secrets.token_hex(16)
    monkeypatch.setenv("ELEVENLABS_API_KEY", value)
    client, ops, _ = api
    r = client.get(URL, headers=ops)
    assert r.status_code == 200
    assert value not in r.text
    body = r.json()
    key = next(c for c in body["checks"] if c["check"] == "api_key")
    assert key["status"] == "PASS" and "CREDENTIAL_ABSENT" not in body["missing"]
    assert body["ready"] is False  # owner gates remain; a key alone never makes it ready


def test_route_and_cli_share_one_readiness_function():
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
    import elevenlabs_tool

    from brain_nexus.connectors import elevenlabs_readiness as shared

    assert elevenlabs_tool.readiness is shared.readiness
    assert elevenlabs_tool.ACTIONS is shared.ACTIONS
    json.dumps(shared.readiness({}, data=None, consents={}, voice_check_done=False, db_codes=None))
