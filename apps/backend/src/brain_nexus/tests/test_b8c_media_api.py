"""Batch 8 lane C: media_assets lifecycle (migration 0016) + new /sandbox/v1/creative routes (DB-backed, disposable
test DB only; brand-b8c inserted here). Assets go to a temporary local store (``BN_MEDIA_STORE_DIR``)."""

from __future__ import annotations

import hashlib
import io
import secrets
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.media.lifecycle import LifecycleError, MediaAssetRegistry, publish_eligibility
from brain_nexus.media.render import engine, samples
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.tests.conftest import B1, T1, TOKEN_TABLE, TOKENS
from brain_nexus.tests.wire_rules import wire_errors

B = "brand-b8c"
ED, VIEW, CLIENT = (secrets.token_urlsafe(32) for _ in range(3))
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-b8c-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    VIEW: {"actor_id": "actor-b8c-viewer", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    CLIENT: {"actor_id": "actor-b8c-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B},
}
H, H_VIEW, H_CL = ({"Authorization": f"Bearer {t}"} for t in (ED, VIEW, CLIENT))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
M = "/sandbox/v1/creative"
needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand B8C (media tests)') ON CONFLICT DO NOTHING"),
                  {"b": B, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _png(seed: str) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 64), "#" + hashlib.sha256(seed.encode()).hexdigest()[:6]).save(out, format="PNG")
    return out.getvalue()


def test_lifecycle_state_machine_append_only_rls_and_publish_block(client, db, admin_engine, tmp_path):
    reg, st = MediaAssetRegistry(db), LocalAssetStore(tmp_path)
    rec = st.put(T1, B, _png(secrets.token_hex(4)), Provenance(source="manual_upload", recorded_by="actor-x"))
    a = reg.register(T1, B, rec, backend="local", storage_key="k", actor_id="actor-b8c-editor", actor_human=True,
                     retention_days=30)
    assert a["state"] == "ACTIVE" and a["license_status"] == "UNKNOWN" and a["rights_status"] == "BLOCKED"
    assert reg.register(T1, B, rec, backend="local", storage_key="k", actor_id="x", actor_human=True)["duplicate"]
    pe = publish_eligibility(a)
    assert pe["eligible"] is False and any("rights BLOCKED" in r for r in pe["reasons"])  # unknown rights block
    with pytest.raises(LifecycleError) as e:
        reg.transition(T1, B, rec.sha256, "restore", actor_id="actor-h", actor_human=True)
    assert e.value.code == "ILLEGAL_TRANSITION"
    with pytest.raises(LifecycleError) as e:  # a non-synthetic asset needs a human
        reg.transition(T1, B, rec.sha256, "soft_delete", actor_id="system", actor_human=False)
    assert e.value.code == "HUMAN_REQUIRED"
    assert reg.transition(T1, B, rec.sha256, "soft_delete", actor_id="actor-h", actor_human=True)["state"] == \
        "SOFT_DELETED"
    assert reg.transition(T1, B, rec.sha256, "restore", actor_id="actor-h", actor_human=True)["state"] == "ACTIVE"
    reg.transition(T1, B, rec.sha256, "soft_delete", actor_id="actor-h", actor_human=True)
    assert reg.transition(T1, B, rec.sha256, "request_purge", actor_id="actor-h", actor_human=True)["state"] == \
        "PURGE_PENDING"
    hist = [h["event"] for h in reg.history(T1, B, rec.sha256)]
    assert hist == ["REGISTERED", "SOFT_DELETED", "RESTORED", "SOFT_DELETED", "PURGE_REQUESTED"]
    assert st.get(T1, B, rec.sha256)  # nothing physically deleted
    # the DB guard refuses an illegal transition even when app code is bypassed
    with pytest.raises(DBAPIError):
        with db.scoped(T1, B) as conn:
            conn.execute(text(
                "INSERT INTO media_asset_events (event_id, asset_id, tenant_id, brand_id, event, state_after,"
                " actor_id, actor_human) VALUES (gen_random_uuid(), :a, :t, :b, 'RESTORED', 'ACTIVE', 'h', true)"),
                {"a": a["asset_id"], "t": T1, "b": B})
    with pytest.raises(DBAPIError):
        with db.scoped(T1, B) as conn:
            conn.execute(text("UPDATE media_assets SET license_status='CLEARED' WHERE asset_id=:a"),
                         {"a": a["asset_id"]})
    with pytest.raises(DBAPIError):
        with admin_engine.begin() as c:  # even the owner cannot rewrite history (trigger)
            c.execute(text("DELETE FROM media_asset_events WHERE asset_id=:a"), {"a": a["asset_id"]})
    with pytest.raises(DBAPIError):  # unknown licence can never be stored as publishable (CHECK)
        with admin_engine.begin() as c:
            c.execute(text(
                "INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, byte_size,"
                " source, license_status, synthetic, provenance, rights_status, retention_days, expires_at,"
                " registered_by, registered_human) VALUES (gen_random_uuid(), :t, :b, :s, 'local', 'k', 1,"
                " 'manual_upload', 'UNKNOWN', false, '{}', 'CLEARED_PENDING_HUMAN', 1, now() + interval '1 day',"
                " 'x', true)"), {"t": T1, "b": B, "s": "f" * 64})
    assert reg.get(T1, B1, rec.sha256) is None and reg.get(T1, B, rec.sha256) is not None  # brand scoped (RLS)
    with admin_engine.begin() as c:
        forced = c.execute(text("SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class"
                                " WHERE relname IN ('media_assets','media_asset_events')")).scalar()
    assert forced is True


def test_retention_expiry_for_synthetic_assets(db, client, tmp_path):
    reg, st = MediaAssetRegistry(db), LocalAssetStore(tmp_path)
    rec = st.put(T1, B, _png(secrets.token_hex(4)), Provenance(source="synthetic", license_status="SYNTHETIC",
                                                              synthetic=True))
    a = reg.register(T1, B, rec, backend="local", storage_key="k", actor_id="render", actor_human=False,
                     retention_days=1)
    assert a["license_status"] == "SYNTHETIC" and a["synthetic"] is True
    assert reg.expire_due(T1, B, now=datetime.now(timezone.utc)) == 0
    assert reg.expire_due(T1, B, now=datetime.now(timezone.utc) + timedelta(days=2)) >= 1
    cur = reg.get(T1, B, rec.sha256)
    assert cur["state"] == "EXPIRED" and publish_eligibility(cur)["status"] == "BLOCKED"


@needs_ffmpeg
def test_api_carousel_voiceover_preview_and_lifecycle(client, tmp_path, monkeypatch):
    monkeypatch.setenv(STORE_ENV, str(tmp_path))
    d = samples.w10_design("carousel").model_dump(mode="json")
    r = client.post(f"{M}/render/carousel", headers=H, json={"design": d, "slideshow": True, "slide_ms": 1000,
                                                             "width": 160, "height": 160})
    assert r.status_code == 200, r.text
    b = r.json()
    assert wire_errors(b) == [] and b["kind"] == "carousel" and b["publish"] == "BLOCKED"
    assert any(c["capability_id"] == "C030" and c["status"] == "HELD" for c in b["capability_runs"])
    slide = b["assets"][0]
    pv = client.get(f"{M}/assets/{slide['asset_sha256']}/preview", headers=H)
    assert pv.status_code == 200 and pv.headers["content-type"] == "image/png"
    assert pv.headers["content-disposition"] == "inline" and pv.headers["x-content-sha256"] == slide["asset_sha256"]
    assert hashlib.sha256(pv.content).hexdigest() == slide["asset_sha256"]
    man = next(a for a in b["assets"] if a["role"] == "sequence_manifest")
    assert client.get(f"{M}/assets/{man['asset_sha256']}/preview", headers=H).status_code == 415
    assert client.get(f"{M}/assets/{slide['asset_sha256']}/preview", headers=H1).status_code == 404  # other brand
    assert client.get(f"{M}/assets/{slide['asset_sha256']}/preview", headers=H_CL).status_code == 403  # client
    lc = client.get(f"{M}/assets/{slide['asset_sha256']}/lifecycle", headers=H).json()
    assert lc["asset"]["state"] == "ACTIVE" and lc["publish"]["status"] == "BLOCKED"
    assert lc["history"][0]["event"] == "REGISTERED" and lc["physical_purge"] == "OWNER_OPERATION_PENDING"
    assert client.post(f"{M}/assets/{slide['asset_sha256']}/lifecycle", headers=H_VIEW,
                       json={"action": "soft_delete"}).status_code == 403  # not a writer
    sd = client.post(f"{M}/assets/{slide['asset_sha256']}/lifecycle", headers=H,
                     json={"action": "soft_delete", "reason": "demo cleanup"})
    assert sd.status_code == 200 and sd.json()["asset"]["state"] == "SOFT_DELETED"
    assert client.post(f"{M}/assets/{slide['asset_sha256']}/lifecycle", headers=H,
                       json={"action": "soft_delete"}).status_code == 409
    lst = client.get(f"{M}/lifecycle", headers=H).json()
    assert lst["store_backend"] == "local" and any(i["sha256"] == slide["asset_sha256"] for i in lst["items"])
    assert all(i["sha256"] != slide["asset_sha256"] for i in client.get(f"{M}/lifecycle", headers=H1).json()["items"])
    sb, _, _ = samples.w09_outputs()
    vo = client.post(f"{M}/voiceover/prepare", headers=H, json={
        "task_id": "vo-b8c-api", "storyboard": sb.model_dump(mode="json"), "workflow_id": "W09"})
    assert vo.status_code == 200, vo.text
    v = vo.json()
    assert v["kind"] == "voiceover" and v["provider_tasks"][0]["decision"] == "NOT_SENT"
    assert v["checks"]["subtitle_sync"]["in_sync"] is True and v["assets"][0]["role"] == "voiceover_placeholder"
    vtt = next(a for a in v["assets"] if a["role"] == "vtt")
    sync = client.post(f"{M}/subtitles/sync", headers=H, json={
        "text": client.get(vtt["download_path"], headers=H).text, "format": "vtt", "media_duration_ms": 1000})
    assert sync.status_code == 200 and sync.json()["in_sync"] is False  # cues run past a 1 s media
    w06 = client.post(f"{M}/render/w06", headers=H, json={"headline": "Compound interest"}).json()
    assert w06["workflow_id"] == "W06" and w06["assets"][0]["publish_status"] == "BLOCKED"
    img = client.post(f"{M}/image/generate", headers=H, json={
        "image": {"task_id": "img-b8c", "brief": "title card", "width": 1280, "height": 720}}).json()
    assert img["decision"] == "NOT_SENT" and img["provider_generated_pixels"] is False


def test_real_image_and_voice_refused_through_the_gateway(client, tmp_path, monkeypatch):
    monkeypatch.setenv(STORE_ENV, str(tmp_path))
    img = client.post(f"{M}/image/generate", headers=H, json={
        "image": {"task_id": f"img-r-{secrets.token_hex(3)}", "brief": "x", "width": 64, "height": 64},
        "provider_id": "openai", "submit": True})
    assert img.status_code == 200 and img.json()["decision"] != "ALLOW" and img.json()["asset"] is None
    vo = client.post(f"{M}/voiceover/prepare", headers=H, json={
        "task_id": f"vo-r-{secrets.token_hex(3)}", "segments": [{"text": "hello there", "start_ms": 0,
                                                                  "end_ms": 1500}],
        "provider_id": "openai", "voice_id": "invented", "submit": True})
    assert vo.status_code == 200 and vo.json()["provider_tasks"][0]["decision"] == "HOLD"  # no approved voice
