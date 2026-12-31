"""Mission 39 lane YT over the sandbox API (DB-backed; mock Google transport only, no network).

YouTube OAuth (state single use + TTL + same actor + redirect allowlist, PKCE, granted-scope verification, channel
discovery, one publisher per physical channel, encrypted token vault, refresh, revoke), the universal publishing
engine (idempotency + billable key, gate as the sole delivery path, resumable upload with resume, ambiguous result
reconciled not re-uploaded, receipts verified, takeover fences, approvals, kill switch, quota, disabled platforms),
analytics ingestion (nulls stay null, proposals only) and the PublicationWorkflow on Temporal.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import secrets

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.publishing.engine.contracts import DeliveryResult
from brain_nexus.publishing.engine.factory import build_services
from brain_nexus.publishing.youtube.config import CHUNK_QUANTUM, load_youtube_config
from brain_nexus.publishing.youtube.mock_transport import MockGoogleTransport, mock_channel_id
from brain_nexus.tests.conftest import T1, T2, TOKEN_TABLE

B, B_OTHER, B_T2 = "brand-m39yt", "brand-m39yt-other", "brand-b1"
P_STD, P_REG = "prop-m39yt-std", "prop-m39yt-reg"
PUB, PUB2, ED, BOT, CLIENT, OTHER, T2PUB = (secrets.token_urlsafe(32) for _ in range(7))
PLATFORM = secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    PUB: {"actor_id": "actor-yt-publisher", "roles": ["publisher"], "tenant_id": T1, "brand_id": B, "human": True},
    PLATFORM: {"actor_id": "actor-yt-platform", "roles": ["platform_admin"], "tenant_id": "platform-operator", "brand_id": None, "human": True},
    PUB2: {"actor_id": "actor-yt-publisher-2", "roles": ["publisher"], "tenant_id": T1, "brand_id": B,
           "human": True},
    ED: {"actor_id": "actor-yt-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B, "human": True},
    BOT: {"actor_id": "actor-yt-bot", "roles": ["publisher"], "tenant_id": T1, "brand_id": B},
    CLIENT: {"actor_id": "actor-yt-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B,
             "human": True},
    OTHER: {"actor_id": "actor-yt-other-brand", "roles": ["publisher"], "tenant_id": T1, "brand_id": B_OTHER,
            "human": True},
    T2PUB: {"actor_id": "actor-yt-t2", "roles": ["publisher", "tenant_admin"], "tenant_id": T2, "brand_id": B_T2,
            "human": True},
}
H, H2, H_ED, H_BOT, H_CL, H_OTHER, H_T2 = ({"Authorization": f"Bearer {t}"} for t in
                                           (PUB, PUB2, ED, BOT, CLIENT, OTHER, T2PUB))
H_PLATFORM = {"Authorization": f"Bearer {PLATFORM}"}
REDIRECT = "https://app.example.test/oauth/youtube/callback"
CFG = {"GOOGLE_CLIENT_ID": "m39-test-client.apps.googleusercontent.com", "GOOGLE_PROJECT_ID": "bn-test-project",
       "GOOGLE_REDIRECT_URI": REDIRECT, "BN_YOUTUBE_TOKEN_KEY": secrets.token_hex(32),
       "BN_YOUTUBE_UPLOAD_CHUNK_BYTES": str(CHUNK_QUANTUM)}
U = "https://www.googleapis.com/auth/"
VIDEO = os.urandom(CHUNK_QUANTUM * 2 + 777)
VIDEO_SHA = hashlib.sha256(VIDEO).hexdigest()
THUMB = b"\xff\xd8\xff\xc0\x00\x11\x08\x02\xd0\x05\x00" + os.urandom(5000)  # JPEG frame header: 1280x720
THUMB_SHA = hashlib.sha256(THUMB).hexdigest()


class DictAssets:
    def __init__(self) -> None:
        self.data: dict[str, bytes] = {VIDEO_SHA: VIDEO, THUMB_SHA: THUMB}

    def add(self, b: bytes) -> str:
        h = hashlib.sha256(b).hexdigest()
        self.data[h] = b
        return h

    def get(self, tenant_id: str, brand_id: str, sha: str) -> bytes:
        return self.data[sha]


def _account(admin_engine, aid: str, *, platform: str = "youtube", tenant: str = T1, brand: str = B,
             prop: str | None = P_STD, approval: bool = False, status: str = "draft", handle: str | None = None):
    with admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO social_accounts (account_id, tenant_id, brand_id, property_id, platform, handle, display_name,"
            " status, approval_required, created_by) VALUES (:a, :t, :b, :p, :pl, :h, :dn, :s, :ap, 'test')"
            " ON CONFLICT DO NOTHING"),
            {"a": aid, "t": tenant, "b": brand, "p": prop, "pl": platform, "h": handle or f"@{aid}", "dn": aid,
             "s": status, "ap": approval})
    return aid


@pytest.fixture(scope="module")
def env(db, settings, admin_engine):
    with admin_engine.begin() as c:
        for b in (B, B_OTHER):
            c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M39 YT (tests)') ON CONFLICT DO NOTHING"),
                      {"b": b, "t": T1})
        c.execute(text("INSERT INTO properties VALUES (:p, :t, :b, 'm39yt-standard', 'STANDARD'),"
                       " (:r, :t, :b, 'm39yt-regulated', 'REGULATED') ON CONFLICT DO NOTHING"),
                  {"p": P_STD, "r": P_REG, "t": T1, "b": B})
    mock = MockGoogleTransport()
    assets = DictAssets()
    app = create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE))
    services = build_services(db, settings, config=load_youtube_config(CFG.get), transport=mock, assets=assets)
    app.state.publishing_services = services
    return {"client": TestClient(app), "mock": mock, "assets": assets, "services": services}


def _connect(c, mock, account_id, headers=H, *, scopes=None, channel=True, seed=None):
    r = c.post(f"/sandbox/v1/youtube/accounts/{account_id}/oauth/start", headers=headers, json={})
    assert r.status_code == 201, r.text
    st = r.json()
    code = mock.authorize(code_challenge=st["code_challenge"], scopes=scopes, channel=channel,
                          seed=seed or f"{account_id}-{uuid.uuid4()}")
    return st, c.post("/sandbox/v1/youtube/oauth/callback", headers=headers,
                      json={"state": st["state"], "code": code, "redirect_uri": REDIRECT})


def _content(**kw):
    return {"format": "long_video", "title": "Weekly market notes", "description": "Synthetic sandbox upload",
            "tags": ["markets"], "privacy_status": "private", "self_declared_made_for_kids": False,
            "contains_synthetic_media": True, "duration_seconds": 600, "mime_type": "video/mp4", **kw}


def _submit(c, account, *, sha=VIDEO_SHA, headers=H, key=None, version=1, content=None, **kw):
    return c.post("/sandbox/v1/publishing/jobs", headers={**headers, "Idempotency-Key": key or f"k-{uuid.uuid4()}"},
                  json={"account_id": account, "asset_sha256": sha, "format": (content or _content())["format"],
                        "content": content or _content(), "content_version": version, **kw})


def _secrets_in(mock: MockGoogleTransport) -> list[str]:
    return list(mock.refresh_tokens) + list(mock.access_tokens)


# ---- readiness / config -------------------------------------------------------------------------------------
def test_readiness_and_capabilities(env):
    c = env["client"]
    r = c.get("/sandbox/v1/youtube/readiness", headers=H_PLATFORM)
    assert c.get("/sandbox/v1/youtube/readiness", headers=H).json()["error_code"] == "PLATFORM_ONLY"  # Mission 45
    assert r.status_code == 200 and r.json()["transport"] == "mock"
    # the test config has no client secret: NOT_READY with exactly that reason (names only, never values)
    assert r.json()["status"] == "NOT_READY" and [x["code"] for x in r.json()["reasons"]] == [
        "GOOGLE_CLIENT_SECRET_ABSENT"]
    assert CFG["BN_YOUTUBE_TOKEN_KEY"] not in r.text and r.json()["credentials"]["GOOGLE_CLIENT_SECRET"] == "absent"
    cap = c.get("/sandbox/v1/publishing/capabilities", headers=H).json()
    yt = next(i for i in cap["items"] if i["platform"] == "youtube")
    assert yt["formats"] == ["short_video", "long_video"] and yt["synthetic"] is True and yt["reconcile_by_lookup"]
    assert set(cap["disabled_platforms"]) == {"instagram", "facebook", "x", "telegram", "google_seo", "website"}
    assert c.get("/sandbox/v1/youtube/readiness", headers=H_CL).status_code == 403


def test_default_config_without_env_is_not_ready(db, settings):
    s = build_services(db, settings, config=load_youtube_config({}.get), transport=MockGoogleTransport())
    assert s.config.readiness()["status"] == "NOT_READY"


# ---- OAuth ------------------------------------------------------------------------------------------------
def test_oauth_connect_stores_encrypted_tokens_and_never_returns_them(env, admin_engine, caplog):
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-main")
    caplog.set_level(logging.DEBUG)
    st, r = _connect(c, mock, aid)
    assert st["code_challenge_method"] == "S256" and "code_challenge=" in st["authorization_url"]
    assert "client_id=m39-test-client" in st["authorization_url"] and "access_type=offline" in st["authorization_url"]
    assert set(st["scopes"]) == {U + "youtube.upload", U + "youtube.readonly", U + "yt-analytics.readonly"}
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["status"] == "connected" and v["synthetic"] is True and v["live_enabled"] is False
    assert v["youtube_channel_id"].startswith("UC") and len(v["youtube_channel_id"]) == 24
    toks = _secrets_in(mock)
    assert toks
    with admin_engine.connect() as a:
        vault = a.execute(text("SELECT ciphertext FROM platform_token_vault WHERE tenant_id=:t"), {"t": T1}).all()
        audit_txt = json.dumps([list(map(str, x)) for x in a.execute(text("SELECT event FROM audit_log")).all()])
        sess = a.execute(text("SELECT code_verifier, outcome FROM youtube_oauth_sessions WHERE state_sha256=:h"),
                         {"h": hashlib.sha256(st["state"].encode()).hexdigest()}).one()
        acct = a.execute(text("SELECT status, authorization_state, credential_ref FROM social_accounts"
                              " WHERE account_id=:a"), {"a": aid}).one()
    assert sess == (None, "CONNECTED")  # verifier wiped, state consumed
    assert acct[0] == "connected_synthetic" and acct[1] == "authorized_synthetic" and acct[2].startswith("vault://")
    blobs = b"".join(bytes(x[0]) for x in vault)
    for t in toks:
        assert t.encode() not in blobs and t not in audit_txt and t not in caplog.text and t not in r.text
    for path in ("/sandbox/v1/youtube/connections", f"/sandbox/v1/youtube/accounts/{aid}/health"):
        body = c.get(path, headers=H).text
        assert not any(t in body for t in toks) and "refresh_token_ref" not in body and "vault://" not in body
    h = c.get(f"/sandbox/v1/youtube/accounts/{aid}/health", headers=H).json()
    assert h["healthy"] and h["readiness"] == "SANDBOX_PUBLISH_READY"


def test_oauth_state_replay_actor_expiry_and_redirect_checks(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-state")
    st, r = _connect(c, mock, aid)
    assert r.status_code == 200
    replay = c.post("/sandbox/v1/youtube/oauth/callback", headers=H, json={"state": st["state"], "code": "x"})
    assert replay.status_code == 409 and replay.json()["error_code"] == "OAUTH_STATE_REPLAYED"
    unknown = c.post("/sandbox/v1/youtube/oauth/callback", headers=H, json={"state": "s" * 40, "code": "x"})
    assert unknown.status_code == 400 and unknown.json()["error_code"] == "OAUTH_STATE_INVALID"
    # another human of the same brand cannot finish someone else's flow (CSRF / session fixation)
    st2 = c.post(f"/sandbox/v1/youtube/accounts/{aid}/oauth/start", headers=H, json={}).json()
    assert st2["purpose"] == "reconnect"
    r2 = c.post("/sandbox/v1/youtube/oauth/callback", headers=H2, json={"state": st2["state"], "code": "x"})
    assert r2.status_code == 403 and r2.json()["error_code"] == "OAUTH_ACTOR_MISMATCH"
    # expired (by a minute: the clocks of the database container and of the application may differ by a second)
    st3 = c.post(f"/sandbox/v1/youtube/accounts/{aid}/oauth/start", headers=H, json={}).json()
    with admin_engine.begin() as a:
        a.execute(text("UPDATE youtube_oauth_sessions SET expires_at=now() - interval '1 minute'"
                       " WHERE session_id=:i"), {"i": st3["session_id"]})
    r3 = c.post("/sandbox/v1/youtube/oauth/callback", headers=H, json={"state": st3["state"], "code": "x"})
    assert r3.status_code == 400 and r3.json()["error_code"] == "OAUTH_STATE_EXPIRED"
    # redirect mismatch at callback, and a non-allowlisted redirect at start
    st4 = c.post(f"/sandbox/v1/youtube/accounts/{aid}/oauth/start", headers=H, json={}).json()
    r4 = c.post("/sandbox/v1/youtube/oauth/callback", headers=H,
                json={"state": st4["state"], "code": "x", "redirect_uri": "https://evil.example/cb"})
    assert r4.status_code == 400 and r4.json()["error_code"] == "REDIRECT_URI_MISMATCH"
    for uri in ("https://evil.example/cb", REDIRECT + "/x"):
        r5 = c.post(f"/sandbox/v1/youtube/accounts/{aid}/oauth/start", headers=H, json={"redirect_uri": uri})
        assert r5.status_code == 422 and r5.json()["error_code"] == "REDIRECT_URI_NOT_ALLOWLISTED"
    # user denied consent
    st6 = c.post(f"/sandbox/v1/youtube/accounts/{aid}/oauth/start", headers=H, json={}).json()
    r6 = c.post("/sandbox/v1/youtube/oauth/callback", headers=H, json={"state": st6["state"], "error": "access_denied"})
    assert r6.status_code == 400 and r6.json()["error_code"] == "OAUTH_DENIED"


def test_oauth_permissions_and_least_privilege(env, admin_engine):
    c = env["client"]
    aid = _account(admin_engine, "m39yt-perm")
    for h, code in ((H_BOT, "HUMAN_REQUIRED"), (H_ED, "FORBIDDEN")):
        r = c.post(f"/sandbox/v1/youtube/accounts/{aid}/oauth/start", headers=h, json={})
        assert r.status_code == 403 and r.json()["error_code"] == code
    assert c.post(f"/sandbox/v1/youtube/accounts/{aid}/oauth/start", headers=H_CL, json={}).status_code == 403
    assert c.post(f"/sandbox/v1/youtube/accounts/{aid}/oauth/start", headers=H_OTHER, json={}).status_code == 404
    for scopes, code in (([U + "youtube"], "SCOPE_NOT_LEAST_PRIVILEGE"), ([U + "youtube.readonly"],
                                                                          "SCOPES_INSUFFICIENT"),
                         ([U + "drive"], "SCOPE_UNKNOWN")):
        r = c.post(f"/sandbox/v1/youtube/accounts/{aid}/oauth/start", headers=H, json={"scopes": scopes})
        assert r.status_code == 422 and r.json()["error_code"] == code, r.text


def test_granted_scopes_are_verified(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-scopes")
    _, r = _connect(c, mock, aid, scopes=[U + "youtube.readonly"])  # user unticked the upload scope
    assert r.status_code == 422 and r.json()["error_code"] == "SCOPES_INSUFFICIENT"
    assert U + "youtube.upload" in r.json()["details"]["missing"]
    _, r2 = _connect(c, mock, aid, scopes=[U + "youtube.upload", U + "youtube.readonly", U + "youtube"])
    assert r2.status_code == 422 and r2.json()["error_code"] == "SCOPES_EXCESSIVE"
    _, r3 = _connect(c, mock, aid, channel=None)
    assert r3.status_code == 422 and r3.json()["error_code"] == "CHANNEL_NOT_FOUND"
    assert c.get(f"/sandbox/v1/youtube/accounts/{aid}/health", headers=H).json()["readiness"] == "NOT_CONNECTED"
    # every refused grant was revoked at the provider (no orphan grant kept)
    assert all(g["revoked"] for g in mock.refresh_tokens.values() if g["channel"] is None or
               U + "youtube" in g["scopes"] or U + "youtube.upload" not in g["scopes"])


def test_one_publisher_per_channel_multi_channel_and_cross_tenant_isolation(env, admin_engine):
    c, mock = env["client"], env["mock"]
    shared = mock_channel_id("shared-physical-channel")
    a1 = _account(admin_engine, "m39yt-multi-1")
    a2 = _account(admin_engine, "m39yt-multi-2")
    a3 = _account(admin_engine, "m39yt-multi-3")
    t2 = _account(admin_engine, "m39yt-t2-acct", tenant=T2, brand=B_T2, prop=None)
    _, r1 = _connect(c, mock, a1, channel={"id": shared, "title": "Shared"})
    assert r1.status_code == 200
    _, r2 = _connect(c, mock, a2)
    _, r3 = _connect(c, mock, a3)
    assert r2.status_code == r3.status_code == 200  # several channels per client, no fixed number
    _, rt2 = _connect(c, mock, t2, headers=H_T2, channel={"id": shared, "title": "Shared"})
    assert rt2.status_code == 409 and rt2.json()["error_code"] == "CHANNEL_ALREADY_CONNECTED"
    assert shared not in rt2.text or "already connected" in rt2.json()["message"]
    # tenant isolation: T2 sees none of T1's connections or accounts
    assert c.get(f"/sandbox/v1/youtube/accounts/{a1}/health", headers=H_T2).status_code == 404
    assert all(x["account_id"] == t2 for x in c.get("/sandbox/v1/youtube/connections", headers=H_T2).json()["items"])
    assert c.post(f"/sandbox/v1/youtube/accounts/{a1}/revoke", headers=H_T2, json={"reason": "x" * 5}
                  ).status_code == 404
    # reconnect must return the same channel
    st = c.post(f"/sandbox/v1/youtube/accounts/{a2}/oauth/start", headers=H, json={}).json()
    code = mock.authorize(code_challenge=st["code_challenge"], seed="a-different-channel")
    r = c.post("/sandbox/v1/youtube/oauth/callback", headers=H, json={"state": st["state"], "code": code})
    assert r.status_code == 409 and r.json()["error_code"] == "CHANNEL_MISMATCH"
    with admin_engine.connect() as a:
        n = a.execute(text("SELECT count(*) FROM youtube_connections WHERE tenant_id=:t AND account_id IN"
                           " (:a1, :a2, :a3) AND status='connected'"), {"t": T1, "a1": a1, "a2": a2, "a3": a3}).scalar()
    assert n == 3


def test_rls_and_append_only_on_new_tables(env, db, admin_engine):
    with admin_engine.connect() as a:
        rows = a.execute(text(
            "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname IN ('platform_token_vault',"
            " 'youtube_oauth_sessions', 'youtube_connections', 'publication_jobs', 'publication_job_events',"
            " 'youtube_upload_sessions', 'youtube_quota_ledger', 'youtube_analytics_snapshots')")).all()
    assert len(rows) == 8 and all(r[1] and r[2] for r in rows)
    with db.scoped(T2) as conn:  # tenant B sees no tenant A rows
        for t in ("platform_token_vault", "youtube_connections", "youtube_oauth_sessions"):
            assert conn.execute(text(f"SELECT count(*) FROM {t} WHERE tenant_id=:t"), {"t": T1}).scalar() == 0
    with pytest.raises(DBAPIError):
        with db.scoped(T1) as conn:
            conn.execute(text("DELETE FROM platform_token_vault"))
    with pytest.raises(DBAPIError):
        with db.scoped(T1) as conn:
            conn.execute(text("UPDATE publication_job_events SET event='x'"))
    with pytest.raises(DBAPIError):
        with db.scoped(T1) as conn:
            conn.execute(text("UPDATE youtube_connections SET live_enabled=true"))


# ---- publishing engine ---------------------------------------------------------------------------------------
def test_publish_end_to_end_through_the_gate_with_verified_synthetic_receipt(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-pub")
    assert _connect(c, mock, aid)[1].status_code == 200
    before = mock.inserted
    key = f"k-{uuid.uuid4()}"
    content = _content(thumbnail_sha256=THUMB_SHA, thumbnail_mime="image/jpeg")
    r = _submit(c, aid, key=key, content=content)
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["state"] == "PENDING" and job["live_enabled"] is False and job["automated"] is False
    again = _submit(c, aid, key=key, content=content)
    assert again.status_code == 200 and again.json()["job_id"] == job["job_id"]
    conflict = _submit(c, aid, key=key, content=_content(title="other"))
    assert conflict.status_code == 409 and conflict.json()["error_code"] == "IDEMPOTENCY_CONFLICT"
    dup = _submit(c, aid, content=content)  # same billable work, new key
    assert dup.status_code == 409 and dup.json()["error_code"] == "DUPLICATE_PUBLICATION"
    ex = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H)
    assert ex.status_code == 200, ex.text
    j = ex.json()
    assert j["state"] == "PUBLISHED" and j["receipt"]["synthetic"] is True and j["receipt"]["verified"] == "VERIFIED"
    assert j["receipt"]["thumbnail"] == "SET" and j["receipt"]["bytes_uploaded"] == len(VIDEO)
    assert mock.inserted == before + 1 and mock.videos[j["platform_ref"]]["_sha256"] == VIDEO_SHA
    assert mock.videos[j["platform_ref"]]["status"]["containsSyntheticMedia"] is True
    assert mock.videos[j["platform_ref"]]["status"]["privacyStatus"] == "private"
    # re-execution is idempotent: never a second upload
    assert c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H).json()["state"] == "PUBLISHED"
    assert mock.inserted == before + 1
    hist = [e["event"] for e in c.get(f"/sandbox/v1/publishing/jobs/{job['job_id']}/history", headers=H
                                      ).json()["items"]]
    assert hist[:3] == ["submitted", "attempt_started", "published"] and "analytics.ingestion_scheduled" in hist
    with admin_engine.connect() as a:
        pr = a.execute(text("SELECT decision, reason, synthetic, mode FROM publish_records WHERE idempotency_key=:k"),
                       {"k": f"pub:{job['job_id']}:1"}).one()
        real = a.execute(text("SELECT count(*) FROM publish_records WHERE synthetic=false AND decision='ALLOW'")).scalar()
        quota_rows = a.execute(text("SELECT method FROM youtube_quota_ledger WHERE job_id=:j"),
                               {"j": job["job_id"]}).scalars().all()
    assert pr == ("ALLOW", "SANDBOX_DELIVERED", True, "sandbox") and real == 0
    assert "videos.insert" in quota_rows and "thumbnails.set" in quota_rows


def _no_record(admin_engine, job_id: str):
    with admin_engine.connect() as a:
        return a.execute(text("SELECT decision, delivery_ref, synthetic FROM publish_records WHERE idempotency_key=:k"),
                         {"k": f"pub:{job_id}:1"}).one()


def test_a_non_synthetic_transport_is_refused_before_a_single_request(env, admin_engine, monkeypatch):
    """Mission 42: the gate delivers in sandbox mode only, so a real transport must be refused BEFORE the upload."""
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m42yt-real")
    assert _connect(c, mock, aid)[1].status_code == 200
    job = _submit(c, aid).json()
    # an expired access token would normally trigger a refresh call: that must not happen either
    with admin_engine.begin() as a:
        a.execute(text("UPDATE youtube_connections SET access_expires_at = now() - interval '1 hour'"
                       " WHERE account_id=:a"), {"a": aid})
    calls: list[str] = []
    monkeypatch.setattr(mock, "synthetic", False)
    monkeypatch.setattr(mock, "request", lambda method, url, **kw: calls.append(url))
    monkeypatch.setattr(env["assets"], "get", lambda *a: calls.append("asset read"))
    r = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H)
    assert r.status_code == 200, r.text
    assert calls == []
    assert (r.json()["state"], r.json()["platform_ref"]) == ("FAILED_TERMINAL", None)
    ev = c.get(f"/sandbox/v1/publishing/jobs/{job['job_id']}/history", headers=H).json()["items"][-1]
    assert ev["detail"]["adapter_code"] == "REAL_SEND_REQUIRES_LIVE_GATE"
    assert _no_record(admin_engine, job["job_id"]).delivery_ref is None
    with admin_engine.connect() as a:
        assert a.execute(text("SELECT count(*) FROM youtube_quota_ledger WHERE job_id=:j"), {"j": job["job_id"]}
                         ).scalar() == 0


@pytest.mark.parametrize("flag", [False, None])
def test_a_delivery_that_is_not_synthetic_is_never_published_or_closed_as_unsent(env, admin_engine, monkeypatch, flag):
    """Second line of defence: an adapter that delivered for real without refusing. The gate denies its receipt and the
    job keeps the platform reference for a human, instead of being closed as if nothing had been sent."""
    c, mock, ad = env["client"], env["mock"], env["services"].youtube_adapter
    aid = _account(admin_engine, f"m42yt-late-{flag}".lower())
    assert _connect(c, mock, aid)[1].status_code == 200
    job = _submit(c, aid).json()
    receipt = {"delivery_ref": "youtube:vid-real-1", "video_id": "vid-real-1"}
    if flag is not None:
        receipt["synthetic"] = flag
    sent = []
    monkeypatch.setattr(ad, "deliver", lambda ctx: sent.append(1) or DeliveryResult("SUCCEEDED", "OK", "vid-real-1",
                                                                                    receipt))
    j = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H).json()
    assert j["state"] == "RECONCILE_REQUIRED" and j["platform_ref"] == "vid-real-1"
    assert _no_record(admin_engine, job["job_id"]).decision == "DENY"
    # never a blind second attempt
    assert c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H).status_code == 409 and sent == [1]


def test_ambiguous_final_chunk_is_reconciled_not_reuploaded(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-ambig")
    assert _connect(c, mock, aid)[1].status_code == 200
    sha = env["assets"].add(os.urandom(CHUNK_QUANTUM + 10))
    job = _submit(c, aid, sha=sha).json()
    before = mock.inserted
    mock.fail_final_response, mock.fail_status_queries = 1, 1
    r = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H).json()
    assert r["state"] == "RECONCILE_REQUIRED" and r["last_code"] == "UPLOAD_OUTCOME_UNKNOWN"
    assert mock.inserted == before + 1  # the video exists at the provider, the client does not know it yet
    blind = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H)
    assert blind.status_code == 409 and blind.json()["error_code"] == "RECONCILIATION_REQUIRED"
    rec = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/reconcile", headers=H).json()
    assert rec["state"] == "PUBLISHED" and rec["receipt"]["reconciled"] == "FOUND_BY_SESSION"
    assert mock.inserted == before + 1  # never uploaded twice
    with admin_engine.connect() as a:
        gates = a.execute(text("SELECT reason FROM publish_records WHERE idempotency_key LIKE :k"),
                          {"k": f"pub:{job['job_id']}:%"}).scalars().all()
    assert gates == ["SANDBOX_DELIVERY_AMBIGUOUS"]


def test_interrupted_chunk_resumes_from_the_server_offset(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-resume")
    assert _connect(c, mock, aid)[1].status_code == 200
    sha = env["assets"].add(os.urandom(CHUNK_QUANTUM * 3 + 5))
    job = _submit(c, aid, sha=sha).json()
    mock.fail_chunk_after_store = 1
    r = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H).json()
    assert r["state"] == "PUBLISHED" and mock.videos[r["platform_ref"]]["_sha256"] == sha
    with admin_engine.connect() as a:
        s = a.execute(text("SELECT state, interruptions, confirmed_bytes, total_bytes FROM youtube_upload_sessions"
                           " WHERE job_id=:j"), {"j": job["job_id"]}).one()
    assert s[0] == "COMPLETE" and s[1] == 1 and s[2] == s[3]


def test_expired_access_token_is_refreshed(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-refresh")
    assert _connect(c, mock, aid)[1].status_code == 200
    with admin_engine.begin() as a:
        a.execute(text("UPDATE youtube_connections SET access_expires_at=now() - interval '1 minute'"
                       " WHERE account_id=:a"), {"a": aid})
    job = _submit(c, aid, sha=env["assets"].add(os.urandom(1000))).json()
    r = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H).json()
    assert r["state"] == "PUBLISHED"
    h = c.get(f"/sandbox/v1/youtube/accounts/{aid}/health", headers=H).json()
    assert h["connection"]["last_health_code"] == "REFRESHED"
    # a token rejected by Google (401) is refreshed once and the call retried
    mock.expire_access_tokens()
    job2 = _submit(c, aid, sha=env["assets"].add(os.urandom(1000))).json()
    assert c.post(f"/sandbox/v1/publishing/jobs/{job2['job_id']}/execute", headers=H).json()["state"] == "PUBLISHED"


def _limit_alerts(db, account: str) -> list[tuple[str, str]]:
    from brain_nexus.core.guardian import alerts as AL

    with db.scoped(T1) as conn:
        return [(a["severity"], a["detail"]) for a in AL.rows(conn, T1, "open") if a["kind"] == "connection.limit" and a["subject_id"] == account]


def test_too_many_requests_waits_and_other_channels_go_on(env, admin_engine, monkeypatch, db):
    """T043, R02-04: the platform answers 429 to one channel. Its job waits, nothing is sent again before that, another channel publishes.
    A person hears of it at once; before the next try every permission is asked again; the alert ends when the channel publishes."""
    from brain_nexus.core.guardian import connections as GC

    c, mock = env["client"], env["mock"]
    slow, other = _account(admin_engine, "m39yt-429"), _account(admin_engine, "m39yt-429-other")
    for a in (slow, other):
        assert _connect(c, mock, a)[1].status_code == 200
    job = _submit(c, slow, sha=env["assets"].add(os.urandom(1000))).json()
    before, real, asked = mock.inserted, mock._upload_init, []

    def busy(*a):
        asked.append(1)
        return mock._err(429, "rateLimitExceeded")

    monkeypatch.setattr(mock, "_upload_init", busy)
    r = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H).json()
    assert (r["state"], r["last_code"], r["attempts"]) == ("FAILED_RETRYABLE", "RATE_LIMITED", 1), r
    assert datetime.fromisoformat(r["next_attempt_at"].replace("Z", "+00:00")) > datetime.now(timezone.utc)
    n = len(asked)
    early = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H)
    assert early.json()["error_code"] == "RETRY_NOT_DUE" and len(asked) == n and mock.inserted == before  # the pause is kept
    ((severity, detail),) = _limit_alerts(db, slow)  # raised by the engine itself, no check has run yet
    assert severity == "warning" and "1 post(s) wait" in detail and _limit_alerts(db, other) == []
    GC.check(db, T1)
    assert len(_limit_alerts(db, slow)) == 1  # still one, still open
    with db.scoped(T1) as conn:
        seen = {x["account_id"]: x for x in GC.read(conn, T1)}
    assert (seen[slow]["state"], seen[slow]["posts_wait"], seen[other]["state"]) == ("warning", True, "ok")
    monkeypatch.setattr(mock, "_upload_init", real)
    free = _submit(c, other, sha=env["assets"].add(os.urandom(1000))).json()
    assert c.post(f"/sandbox/v1/publishing/jobs/{free['job_id']}/execute", headers=H).json()["state"] == "PUBLISHED"
    assert mock.inserted == before + 1

    def due() -> dict:
        with admin_engine.begin() as a:  # the pause is over
            a.execute(text("UPDATE publication_jobs SET next_attempt_at=now() - interval '1 second' WHERE job_id=:j AND state='FAILED_RETRYABLE'"),
                      {"j": job["job_id"]})
        return c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H).json()

    set_status = text("UPDATE youtube_connections SET status=:s WHERE account_id=:a")
    with admin_engine.begin() as a:
        a.execute(set_status, {"s": "needs_reauth", "a": slow})
    held = due()  # the permission ended while it waited: asked again, nothing is sent
    assert (held["state"], held["last_code"]) == ("HELD", "ACCOUNT_NEEDS_REAUTH") and mock.inserted == before + 1
    with admin_engine.begin() as a:
        a.execute(set_status, {"s": "connected", "a": slow})
    assert due()["state"] == "PUBLISHED" and mock.inserted == before + 2
    GC.check(db, T1)
    assert _limit_alerts(db, slow) == []


def test_a_channel_that_reached_the_quota_of_the_day_needs_a_person(env, admin_engine, monkeypatch, db):
    """R02-04: tried as often as allowed and given up: the alert becomes serious and stays until the channel publishes again."""
    from brain_nexus.core.guardian import connections as GC

    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-429-end")
    assert _connect(c, mock, aid)[1].status_code == 200
    job, real = _submit(c, aid, sha=env["assets"].add(os.urandom(1000))).json(), mock._upload_init
    monkeypatch.setattr(mock, "_upload_init", lambda *a: mock._err(429, "rateLimitExceeded"))
    for _ in range(12):
        r = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H).json()
        if r["state"] != "FAILED_RETRYABLE":
            break
        with admin_engine.begin() as a:
            a.execute(text("UPDATE publication_jobs SET next_attempt_at=now() - interval '1 second' WHERE job_id=:j"), {"j": job["job_id"]})
    assert (r["state"], r["last_code"]) == ("FAILED_TERMINAL", "RATE_LIMITED"), r
    ((severity, detail),) = _limit_alerts(db, aid)
    assert severity == "critical" and "given up" in detail
    GC.check(db, T1)
    assert len(_limit_alerts(db, aid)) == 1
    monkeypatch.setattr(mock, "_upload_init", real)
    free = _submit(c, aid, sha=env["assets"].add(os.urandom(1000))).json()
    assert c.post(f"/sandbox/v1/publishing/jobs/{free['job_id']}/execute", headers=H).json()["state"] == "PUBLISHED"
    GC.check(db, T1)
    assert _limit_alerts(db, aid) == []


def test_revoked_or_invalid_grant_makes_the_account_unhealthy_and_blocks_publishing(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-revoke")
    assert _connect(c, mock, aid)[1].status_code == 200
    rv = c.post(f"/sandbox/v1/youtube/accounts/{aid}/revoke", headers=H, json={"reason": "owner request"})
    assert rv.status_code == 200 and rv.json()["status"] == "revoked" and rv.json()["provider_revocation"] == "REVOKED"
    h = c.get(f"/sandbox/v1/youtube/accounts/{aid}/health", headers=H).json()
    assert not h["healthy"] and any(b["code"] == "REVOKED" for b in h["blockers"])
    with admin_engine.connect() as a:
        destroyed = a.execute(text("SELECT count(*) FROM platform_token_vault v JOIN youtube_connections c ON"
                                   " v.ref LIKE '%' || c.connection_id::text WHERE c.account_id=:a AND"
                                   " v.destroyed_at IS NOT NULL AND length(v.ciphertext)=0"), {"a": aid}).scalar()
    assert destroyed == 2
    job = _submit(c, aid, sha=env["assets"].add(os.urandom(900))).json()
    r = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H).json()
    assert r["state"] == "HELD" and r["last_code"] == "ACCOUNT_REVOKED"
    # invalid_grant at refresh (revoked at Google's side) -> needs_reauth, held
    aid2 = _account(admin_engine, "m39yt-invalid-grant")
    assert _connect(c, mock, aid2)[1].status_code == 200
    for g in mock.refresh_tokens.values():
        g["revoked"] = True
    with admin_engine.begin() as a:
        a.execute(text("UPDATE youtube_connections SET access_expires_at=now() - interval '1 minute'"
                       " WHERE account_id=:a"), {"a": aid2})
    j2 = _submit(c, aid2, sha=env["assets"].add(os.urandom(900))).json()
    r2 = c.post(f"/sandbox/v1/publishing/jobs/{j2['job_id']}/execute", headers=H).json()
    assert r2["state"] == "HELD" and r2["last_code"] == "ACCOUNT_NEEDS_REAUTH"
    h2 = c.get(f"/sandbox/v1/youtube/accounts/{aid2}/health", headers=H).json()
    assert h2["connection"]["status"] == "needs_reauth" and h2["readiness"] == "UNHEALTHY"


def test_a_renewal_that_fails_for_now_is_recorded_and_named_and_the_connection_stays(env, admin_engine, db, monkeypatch):
    from brain_nexus.core.guardian import connections as GC
    from brain_nexus.publishing.youtube.google_api import GoogleApi, GoogleApiError

    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-away")
    assert _connect(c, mock, aid)[1].status_code == 200
    with admin_engine.begin() as a:
        a.execute(text("UPDATE youtube_connections SET access_expires_at=now() - interval '1 minute' WHERE account_id=:a"), {"a": aid})

    def away(self, _token):
        raise GoogleApiError("TEMPORARY_UNAVAILABLE", 503, "away")

    monkeypatch.setattr(GoogleApi, "refresh", away)
    job = _submit(c, aid, sha=env["assets"].add(os.urandom(900))).json()
    assert c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H).json()["state"] != "PUBLISHED"
    with db.scoped(T1) as conn:
        seen = next(x for x in GC.read(conn, T1) if x["account_id"] == aid)
    assert (seen["state"], seen["posts_wait"], seen["code"]) == ("warning", False, "REFRESH_TEMPORARY_UNAVAILABLE")


def test_takeover_blocks_automated_publishing(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-takeover")
    assert _connect(c, mock, aid)[1].status_code == 200
    queued = _submit(c, aid, sha=env["assets"].add(os.urandom(700)), headers=H_BOT)
    assert queued.status_code == 201 and queued.json()["automated"] is True
    with admin_engine.begin() as a:
        a.execute(text("UPDATE brand_takeovers SET fence=fence+1, active=true, taken_by='human-1', reason='test',"
                       " taken_at=now(), version=version+1 WHERE tenant_id=:t AND brand_id=:b"), {"t": T1, "b": B})
    try:
        r = _submit(c, aid, sha=env["assets"].add(os.urandom(701)), headers=H_BOT)
        assert r.status_code == 409 and r.json()["error_code"] == "TAKEOVER_ACTIVE"
        ex = c.post(f"/sandbox/v1/publishing/jobs/{queued.json()['job_id']}/execute", headers=H).json()
        assert ex["state"] == "HELD" and ex["last_code"] == "TAKEOVER_ACTIVE"
    finally:
        with admin_engine.begin() as a:
            a.execute(text("UPDATE brand_takeovers SET active=false, released_by='human-1', released_at=now(),"
                           " version=version+1 WHERE tenant_id=:t AND brand_id=:b"), {"t": T1, "b": B})
    # released: the fence moved, the job queued before the takeover stays invalid
    ex2 = c.post(f"/sandbox/v1/publishing/jobs/{queued.json()['job_id']}/execute", headers=H).json()
    assert ex2["state"] == "HELD" and ex2["last_code"] == "TAKEOVER_FENCED"


def test_approval_kill_switch_regulated_and_quota(env, admin_engine, kill_switch, db, settings):
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-approval", approval=True)
    assert _connect(c, mock, aid)[1].status_code == 200
    sha = env["assets"].add(os.urandom(800))
    j = _submit(c, aid, sha=sha).json()
    r = c.post(f"/sandbox/v1/publishing/jobs/{j['job_id']}/execute", headers=H).json()
    assert r["state"] == "HELD" and r["last_code"] == "APPROVAL_REQUIRED"

    def approval(approver: str, asset: str = sha) -> str:
        aid_ = uuid.uuid4()
        with admin_engine.begin() as a:
            a.execute(text(
                "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
                " author_id, approver_id, approver_role, approver_human, risk_class, level, decision, source,"
                " synthetic, expires_at) VALUES (:i, :t, :b, :p, 'asset', :h, 'author-x', :ap, 'brand_approver', true,"
                " 'standard', 'L2_human', 'GO', 'SYNTHETIC', true, now() + interval '1 hour')"),
                {"i": aid_, "t": T1, "b": B, "p": P_STD, "h": asset, "ap": approver})
        return str(aid_)

    self_ok = _submit(c, aid, sha=env["assets"].add(os.urandom(801)), approval_id=None).json()
    assert self_ok["state"] == "PENDING"
    sha2 = env["assets"].add(os.urandom(802))
    j2 = _submit(c, aid, sha=sha2, approval_id=approval("actor-yt-publisher", sha2)).json()
    r2 = c.post(f"/sandbox/v1/publishing/jobs/{j2['job_id']}/execute", headers=H).json()
    assert r2["state"] == "HELD" and r2["last_code"] == "SELF_APPROVAL"
    sha3 = env["assets"].add(os.urandom(803))
    j3 = _submit(c, aid, sha=sha3, approval_id=approval("human-approver-2", "f" * 64)).json()
    assert c.post(f"/sandbox/v1/publishing/jobs/{j3['job_id']}/execute", headers=H).json()["last_code"] == \
        "ASSET_HASH_MISMATCH"
    sha4 = env["assets"].add(os.urandom(804))
    j4 = _submit(c, aid, sha=sha4, approval_id=approval("human-approver-2", sha4)).json()
    with kill_switch("platform", "youtube"):
        k = c.post(f"/sandbox/v1/publishing/jobs/{j4['job_id']}/execute", headers=H).json()
        assert k["state"] == "HELD" and k["last_code"] == "KILL_SWITCH"
    assert c.post(f"/sandbox/v1/publishing/jobs/{j4['job_id']}/execute", headers=H).json()["state"] == "PUBLISHED"
    # regulated property: the gate holds without a named human release GO
    reg = _account(admin_engine, "m39yt-regulated", prop=P_REG)
    assert _connect(c, mock, reg)[1].status_code == 200
    jr = _submit(c, reg, sha=env["assets"].add(os.urandom(805))).json()
    rr = c.post(f"/sandbox/v1/publishing/jobs/{jr['job_id']}/execute", headers=H).json()
    assert rr["state"] == "HELD" and rr["last_code"] == "REGULATED_APPROVAL_REQUIRED"
    # project-wide quota: a tiny configured upload quota is exhausted -> held before any call
    tiny = build_services(db, settings, config=load_youtube_config({**CFG, "BN_YOUTUBE_DAILY_UPLOADS": "1"}.get),
                          transport=mock, assets=env["assets"])
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope

    p = Principal("actor-yt-publisher", frozenset({"publisher"}), Scope(tenant_id=T1, brand_id=B, property_id=None),
                  human=True)
    q = tiny.engine.execute(p, self_ok["job_id"])  # approval still missing -> held first (order is deterministic)
    assert q["state"] == "HELD"
    qa = _account(admin_engine, "m39yt-quota")
    assert _connect(c, mock, qa)[1].status_code == 200
    qj = _submit(c, qa, sha=env["assets"].add(os.urandom(806))).json()
    q2 = tiny.engine.execute(p, qj["job_id"])
    assert q2["state"] == "HELD" and q2["last_code"] == "QUOTA_EXHAUSTED"
    assert c.get("/sandbox/v1/youtube/quota", headers=H_PLATFORM).json()["project_usage"]["videos.insert"] >= 1


@pytest.mark.parametrize("platform,code", [("instagram", "PLATFORM_DISABLED"), ("facebook", "PLATFORM_CLOSED"),
                                           ("x", "PLATFORM_DISABLED"), ("telegram", "PLATFORM_CLOSED"),
                                           ("website", "WEBSITE_SCOPE_PENDING")])
def test_disabled_platforms_provably_deny(env, admin_engine, platform, code):
    c = env["client"]
    aid = _account(admin_engine, f"m39yt-{platform}", platform=platform, status="disabled")
    r = _submit(c, aid)
    assert r.status_code == 403 and r.json()["error_code"] == code
    r2 = c.post(f"/sandbox/v1/youtube/accounts/{aid}/oauth/start", headers=H, json={})
    # Telegram and Facebook are built since Mission 48: their accounts exist, and the sign-in of YouTube is not theirs
    assert (r2.status_code, r2.json()["error_code"]) == ((422, "NOT_A_YOUTUBE_ACCOUNT") if code == "PLATFORM_CLOSED" else (403, code))


def test_whatsapp_account_refuses_youtube_content(env, admin_engine):
    # Lane WA (M39) registered a WhatsApp adapter (manual work order by default), so the former
    # ("whatsapp", "NO_ADAPTER") case no longer applies: YouTube content on a WhatsApp account is still refused.
    c = env["client"]
    aid = _account(admin_engine, "m39yt-whatsapp", platform="whatsapp", status="draft")
    r = _submit(c, aid)
    assert r.status_code == 422 and r.json()["error_code"] == "FORMAT_NOT_SUPPORTED", r.text


def test_validation_policy_schedule_and_scope(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-validate")
    assert _connect(c, mock, aid)[1].status_code == 200
    bad = _submit(c, aid, content=_content(title="a <b>"))
    assert bad.status_code == 422 and bad.json()["error_code"] == "FORMAT_INVALID"
    pol = _submit(c, aid, content=_content(contains_synthetic_media=None))
    assert pol.status_code == 422 and pol.json()["error_code"] == "POLICY_REJECTED"
    short = _submit(c, aid, content=_content(format="short_video", duration_seconds=200))
    assert short.status_code == 422 and short.json()["error_code"] == "FORMAT_INVALID"
    past = _submit(c, aid, not_before=(datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat())
    assert past.status_code == 422 and past.json()["error_code"] == "SCHEDULE_IN_PAST"
    later = _submit(c, aid, sha=env["assets"].add(os.urandom(600)),
                    not_before=(datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()).json()
    nd = c.post(f"/sandbox/v1/publishing/jobs/{later['job_id']}/execute", headers=H)
    assert nd.status_code == 409 and nd.json()["error_code"] == "NOT_DUE"
    assert c.get(f"/sandbox/v1/publishing/jobs/{later['job_id']}", headers=H_OTHER).status_code == 404
    assert c.get(f"/sandbox/v1/publishing/jobs/{later['job_id']}", headers=H_T2).status_code == 404
    assert c.post(f"/sandbox/v1/publishing/jobs/{later['job_id']}/execute", headers=H_CL).status_code == 403
    assert _submit(c, aid, headers=H_OTHER).status_code == 404  # other brand cannot address the destination
    cn = c.post(f"/sandbox/v1/publishing/jobs/{later['job_id']}/cancel", headers=H_ED, json={"reason": "not needed"})
    assert cn.status_code == 200 and cn.json()["state"] == "CANCELLED"


# ---- analytics ------------------------------------------------------------------------------------------------
def test_analytics_nulls_stay_null_and_insights_are_proposals_only(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-analytics")
    assert _connect(c, mock, aid)[1].status_code == 200
    mock.analytics_rows = {"views": 1000, "likes": 40, "averageViewDuration": 120}
    r = c.post(f"/sandbox/v1/youtube/accounts/{aid}/analytics/ingest", headers=H,
               json={"start": "2026-11-01", "end": "2026-11-30"})
    assert r.status_code == 201, r.text
    m = r.json()["metrics"]
    assert m["views"] == 1000 and m["comments"] is None and r.json()["availability"]["comments"] == "NOT_REPORTED"
    assert m["thumbnail_impressions"] is None and r.json()["availability"]["thumbnail_impressions"] == \
        "REPORTING_API_ONLY"
    assert c.post(f"/sandbox/v1/youtube/accounts/{aid}/analytics/ingest", headers=H,
                  json={"start": "2026-11-01", "end": "2026-11-30"}).status_code == 200  # deduplicated
    mock.analytics_rows = {"views": 500, "likes": 41, "averageViewDuration": 90, "subscribersGained": 1,
                           "subscribersLost": 5}
    assert c.post(f"/sandbox/v1/youtube/accounts/{aid}/analytics/ingest", headers=H,
                  json={"start": "2026-12-01", "end": "2026-12-21"}).status_code == 201
    with admin_engine.connect() as a:
        stored = a.execute(text("SELECT metrics->'comments' FROM youtube_analytics_snapshots s JOIN"
                                " youtube_connections c USING (connection_id) WHERE c.account_id=:a LIMIT 1"),
                           {"a": aid}).scalar()
    assert stored is None  # JSON null, not 0
    q = {"current_start": "2026-12-01", "current_end": "2026-12-21", "previous_start": "2026-11-01",
         "previous_end": "2026-11-30"}
    cmp_ = c.get(f"/sandbox/v1/youtube/accounts/{aid}/analytics/compare", headers=H, params=q).json()
    views = next(x for x in cmp_["metrics"] if x["metric"] == "views")
    assert views["delta"] == -500 and views["delta_pct"] == -50.0
    shares = next(x for x in cmp_["metrics"] if x["metric"] == "shares")
    assert shares["delta"] is None and shares["current"] is None
    pr = c.get(f"/sandbox/v1/youtube/accounts/{aid}/analytics/proposals", headers=H, params=q).json()
    assert pr["status"] == "PROPOSED" and pr["applied"] is False and pr["requires_human_approval"] is True
    assert {x["kind"] for x in pr["proposals"]} >= {"content_review", "retention_review", "audience_review"}
    assert "shares" in pr["not_reported"]
    obs = c.get(f"/sandbox/v1/youtube/accounts/{aid}/analytics/w16-observations", headers=H).json()["items"]
    missing = [o for o in obs if o["value"] is None]
    assert obs and all(o["synthetic"] and o["source"] == "synthetic" for o in obs)
    assert missing and all(o["missing_reason"] for o in missing)
    first = c.post(f"/sandbox/v1/youtube/accounts/{aid}/analytics/reach", headers=H).json()
    assert first["job_created"] is True and first["snapshots"] == []
    reach = c.post(f"/sandbox/v1/youtube/accounts/{aid}/analytics/reach", headers=H).json()
    vals = {s["video_id"]: s["metrics"] for s in reach["snapshots"]}
    assert vals["AAAAAAAAAAA"]["thumbnail_impressions"] == 1200 and vals["AAAAAAAAAAA"]["thumbnail_impressions_ctr"] \
        == 0.051
    assert vals["BBBBBBBBBBB"]["thumbnail_impressions"] is None  # empty CSV cell stays null
    assert c.post(f"/sandbox/v1/youtube/accounts/{aid}/analytics/ingest", headers=H_CL,
                  json={"start": "2026-11-01", "end": "2026-11-30"}).status_code == 403


# ---- Temporal ------------------------------------------------------------------------------------------------
def test_a_step_that_is_nearly_due_waits_for_it_and_a_later_one_does_not(monkeypatch):
    """The clock of the Temporal server may be a little ahead: that must not use up the rounds of a publication."""
    from brain_nexus.publishing.engine.service import EngineError
    from brain_nexus.workflows import publication as pw

    slept = []
    monkeypatch.setattr(pw.time, "sleep", slept.append)
    due, calls = datetime.now(timezone.utc) + timedelta(seconds=0.4), []

    def call(at):
        calls.append(1)
        if len(slept) < 1:
            raise EngineError(409, "NOT_DUE", "later", {"not_before": at.isoformat()})
        return "done"

    assert pw._when_due(lambda: call(due)) == "done" and len(calls) == 2 and 0 < slept[0] < 1
    slept.clear()
    with pytest.raises(EngineError):  # far away: the durable timer of the workflow waits, not this step
        pw._when_due(lambda: call(datetime.now(timezone.utc) + timedelta(minutes=5)))
    assert slept == []


def test_publication_workflow_waits_and_reconciles_on_temporal(env, admin_engine):
    from temporalio.worker import Worker

    from brain_nexus.workflows.publication import PublicationActivities, PublicationInput, PublicationWorkflow
    from brain_nexus.workflows.worker import connect

    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m39yt-temporal")
    assert _connect(c, mock, aid)[1].status_code == 200
    acts = PublicationActivities(env["services"])
    queue = f"proto-m39yt-{uuid.uuid4().hex[:12]}"

    def _approval_for(asset: str) -> str:
        # Synthetic fixture GO by a human distinct from the author and the caller (labelled synthetic, never evidence).
        aid_ = uuid.uuid4()
        with admin_engine.begin() as a:
            a.execute(text(
                "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
                " author_id, approver_id, approver_role, approver_human, risk_class, level, decision, source,"
                " synthetic, expires_at) VALUES (:i, :t, :b, :p, 'asset', :h, 'author-x', 'human-approver-2',"
                " 'brand_approver', true, 'standard', 'L2_human', 'GO', 'SYNTHETIC', true, now() + interval '1 hour')"),
                {"i": aid_, "t": T1, "b": B, "p": P_STD, "h": asset})
        return str(aid_)

    async def run_wf(job_id: str, nb_iso: str | None):
        client = await connect()
        with ThreadPoolExecutor(max_workers=2) as ex:
            async with Worker(client, task_queue=queue, workflows=[PublicationWorkflow],
                              activities=[acts.publication_attempt, acts.publication_reconcile],
                              activity_executor=ex):
                return await client.execute_workflow(
                    PublicationWorkflow.run, PublicationInput(T1, B, job_id, not_before=nb_iso,
                                                              reconcile_backoff_s=1),
                    id=f"m39yt-{job_id}", task_queue=queue, execution_timeout=timedelta(seconds=90))

    # Mission 39 integration (lane H x lane YT): a workload-started publication WITHOUT an independent approval is
    # held at the sole gate. Scheduled workflows and background workers cannot bypass approval.
    unapproved = _submit(c, aid, sha=env["assets"].add(os.urandom(CHUNK_QUANTUM + 1)), headers=H_BOT).json()
    held = asyncio.run(run_wf(unapproved["job_id"], None))
    assert held["state"] == "HELD" and held["code"] == "APPROVAL_REQUIRED", held

    nb = datetime.now(timezone.utc) + timedelta(seconds=2)
    sha = env["assets"].add(os.urandom(CHUNK_QUANTUM + 3))
    job = _submit(c, aid, sha=sha, headers=H_BOT, not_before=nb.isoformat(), approval_id=_approval_for(sha)).json()
    before = mock.inserted
    mock.fail_final_response, mock.fail_status_queries = 1, 1  # ambiguous -> the workflow reconciles
    out = asyncio.run(run_wf(job["job_id"], nb.isoformat()))
    assert out["state"] == "PUBLISHED", out
    assert [h["step"] for h in out["history"]] == ["attempt", "reconcile"]
    assert out["history"][0]["state"] == "RECONCILE_REQUIRED" and mock.inserted == before + 1
    assert datetime.now(timezone.utc) >= nb



# ---- Mission 43: caption tracks and visibility checks ---------------------------------------------------------------
SRT = b"1\n00:00:00,000 --> 00:00:02,000\nA stop-loss limits a planned loss.\n"
YT_SCOPE = "https://www.googleapis.com/auth/youtube"
WITH_CAPTIONS = [f"{YT_SCOPE}.upload", f"{YT_SCOPE}.readonly", f"{YT_SCOPE}.force-ssl"]


def _run(c, account, content):
    r = _submit(c, account, content=content)
    assert r.status_code == 201, r.text
    ex = c.post(f"/sandbox/v1/publishing/jobs/{r.json()['job_id']}/execute", headers=H)
    assert ex.status_code == 200, ex.text
    return ex.json()


def test_a_caption_track_is_added_only_with_the_granted_permission(env, admin_engine):
    c, mock = env["client"], env["mock"]
    sha = env["assets"].add(SRT)
    ok, plain = _account(admin_engine, "m43yt-cap"), _account(admin_engine, "m43yt-nocap")
    assert _connect(c, mock, ok, scopes=WITH_CAPTIONS)[1].status_code == 200
    assert _connect(c, mock, plain)[1].status_code == 200
    content = _content(captions_sha256=sha, captions_language="hi", captions_name="Hindi")
    j = _run(c, ok, content)
    assert j["state"] == "PUBLISHED" and j["receipt"]["captions"] == "SET"
    assert mock.captions[j["platform_ref"]] == [{"language": "hi", "name": "Hindi", "sha256": sha}]
    with admin_engine.connect() as a:
        assert 400 in a.execute(text("SELECT units FROM youtube_quota_ledger WHERE job_id=:j AND method='captions.insert'"),
                                {"j": j["job_id"]}).scalars().all()
    k = _run(c, plain, content)  # the video is published; the missing permission is stated, nothing is attempted
    assert k["state"] == "PUBLISHED" and k["receipt"]["captions"] == "NOT_SET:SCOPE_NOT_GRANTED"
    assert k["platform_ref"] not in mock.captions


def test_a_wrong_subtitle_file_stops_the_job_before_any_upload(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m43yt-badcap")
    assert _connect(c, mock, aid, scopes=WITH_CAPTIONS)[1].status_code == 200
    before = mock.inserted
    j = _run(c, aid, _content(captions_sha256=THUMB_SHA, captions_language="en"))
    assert j["state"] == "FAILED_TERMINAL" and mock.inserted == before


def test_a_video_more_visible_than_approved_is_never_a_clean_publication(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m43yt-privacy")
    assert _connect(c, mock, aid)[1].status_code == 200
    mock.force_privacy = "public"
    try:
        j = _run(c, aid, _content())
    finally:
        mock.force_privacy = None
    assert j["state"] == "RECONCILE_REQUIRED"
    assert "PRIVACY_MORE_OPEN_THAN_APPROVED" in str(j)
