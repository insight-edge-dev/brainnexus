"""Batch 9 lane 4: /sandbox/v1/creative renderer capabilities, templates, thumbnail composition, retention policy and
sweep (DB-backed, disposable test DB only; brand-b94 inserted here). Assets go to ``tmp_path`` (``BN_MEDIA_STORE_DIR``).
No provider call: no route here sends anything to a provider."""

from __future__ import annotations

import io
import json
import secrets

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.media import retention, templates
from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.tests.conftest import T1, TOKEN_TABLE

B = "brand-b94"
ED, VIEW, CLIENT = (secrets.token_urlsafe(32) for _ in range(3))
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-b94-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    VIEW: {"actor_id": "actor-b94-viewer", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    CLIENT: {"actor_id": "actor-b94-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B},
}
H, H_VIEW, H_CL = ({"Authorization": f"Bearer {t}"} for t in (ED, VIEW, CLIENT))
M = "/sandbox/v1/creative"


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand B94 (media tests)') ON CONFLICT DO NOTHING"),
                  {"b": B, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def test_renderer_capabilities_and_templates_are_typed_and_read_only(client, monkeypatch):
    monkeypatch.delenv(templates.TEMPLATES_FILE_ENV, raising=False)
    r = client.get(f"{M}/renderer/capabilities", headers=H_VIEW)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["owner_decision"] == "PENDING_OWNER" and body["production_image_ffmpeg"] == "NOT_INCLUDED"
    assert body["capabilities"]["licence_decision"] == "PENDING_OWNER"
    assert body["env"]["ffmpeg_path"] == "BN_FFMPEG_PATH"
    assert client.get(f"{M}/renderer/capabilities", headers=H_CL).status_code == 403
    t = client.get(f"{M}/templates", headers=H_VIEW).json()
    assert t["approval_by_code"] == "NEVER" and t["items"][0]["status"] == "SANDBOX_NOT_BRAND_APPROVED"
    assert "font_path" not in t["items"][0]  # host paths never serialized
    assert client.post(f"{M}/templates", headers=H, json={}).status_code in (404, 405)  # no write route


def test_thumbnail_compose_registers_with_tenant_retention_and_sweep(client, tmp_path, monkeypatch):
    monkeypatch.setenv(STORE_ENV, str(tmp_path / "store"))
    pol = tmp_path / "retention.json"
    pol.write_text(json.dumps({"tenants": {T1: {"synthetic_days": 7, "other_days": 45}}}))
    monkeypatch.setenv(retention.RETENTION_FILE_ENV, str(pol))
    buf = io.BytesIO()
    Image.new("RGB", (640, 360), "#335577").save(buf, format="PNG")
    up = client.post(f"{M}/assets", headers=H, content=buf.getvalue(), params={"label": "uploaded base"})
    assert up.status_code == 201, up.text
    base = up.json()["sha256"]
    body = {"headline": "Budget basics", "variant": "16:9", "base_asset_sha256": base}
    assert client.post(f"{M}/render/thumbnail/compose", headers=H_VIEW, json=body).status_code == 403
    r = client.post(f"{M}/render/thumbnail/compose", headers=H, json=body)
    assert r.status_code == 200, r.text
    b = r.json()
    a = b["assets"][0]
    assert b["kind"] == "thumbnail" and (a["width"], a["height"]) == (1280, 720) and a["publish_status"] == "BLOCKED"
    assert a["provenance"]["derived_from"] == [base] and b["checks"]["template"]["status"] == \
        "SANDBOX_NOT_BRAND_APPROVED"
    lc = client.get(f"{M}/assets/{a['asset_sha256']}/lifecycle", headers=H).json()
    assert lc["asset"]["retention_days"] == 7  # synthetic composite: tenant policy applied
    dl = client.get(a["download_path"], headers=H)
    assert dl.status_code == 200 and dl.headers["X-Content-SHA256"] == a["asset_sha256"]
    rp = client.get(f"{M}/retention", headers=H_VIEW).json()
    assert rp["policy"]["synthetic_days"] == 7 and rp["policy"]["source"] == "CONFIG_FILE"
    assert rp["physical_delete"] == "NEVER_BY_CODE"
    sw = client.post(f"{M}/lifecycle/sweep", headers=H, json={})
    assert sw.status_code == 200, sw.text
    assert sw.json()["physical_delete"] == "NEVER_BY_CODE" and sw.json()["expired"] == 0
    assert client.post(f"{M}/lifecycle/sweep", headers=H_VIEW, json={}).status_code == 403
    bad = client.post(f"{M}/render/thumbnail/compose", headers=H, json={**body, "template_id": "nope.v1"}).json()
    assert bad["status"] == "INPUT_INVALID"
