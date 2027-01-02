"""Final mission fm-5-connectors over the sandbox API (DB-backed; brand-fm5 / brand-fm5-other inserted here).

Channel configuration (human publisher, typed, versioned, vault reference names only), YouTube OAuth preparation
(state single use, PKCE, exchange disabled), work orders (idempotent, format-validated, never sent; dispatch always
refused), synthetic-only manual receipts with verification / retry / reconcile, synthetic-only recorded imports,
health/readiness, kill switch, brand isolation, forced RLS + append-only, and disabled platforms denying at every
channel- or platform-addressed entry point.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.publishing.platforms.descriptors import DESCRIPTORS
from brain_nexus.tests.conftest import T1, TOKEN_TABLE
from brain_nexus.tests.wire_rules import wire_errors

B, B_OTHER = "brand-fm5", "brand-fm5-other"
PUB, ED, BOT, CLIENT, OTHER = (secrets.token_urlsafe(32) for _ in range(5))
TABLE = {
    **TOKEN_TABLE,
    PUB: {"actor_id": "actor-fm5-publisher", "roles": ["publisher"], "tenant_id": T1, "brand_id": B, "human": True},
    ED: {"actor_id": "actor-fm5-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B, "human": True},
    BOT: {"actor_id": "actor-fm5-bot", "roles": ["publisher"], "tenant_id": T1, "brand_id": B},
    CLIENT: {"actor_id": "actor-fm5-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B,
             "human": True},
    OTHER: {"actor_id": "actor-fm5-other", "roles": ["publisher"], "tenant_id": T1, "brand_id": B_OTHER,
            "human": True},
}
H, H_ED, H_BOT, H_CL, H_OTHER = ({"Authorization": f"Bearer {t}"} for t in (PUB, ED, BOT, CLIENT, OTHER))
WA, YT = f"{B}-whatsapp-1", f"{B}-youtube-1"
U = "https://www.googleapis.com/auth/"
SHA, SHA2 = "1" * 64, "2" * 64
DISABLED_CHANNELS = [(f"{B}-{p}", "PLATFORM_DISABLED") for p in ("instagram", "x")] + [
    (f"{B}-website", "WEBSITE_SCOPE_PENDING")] + [(f"{B}-{p}", "OTHER_CONNECTION") for p in ("facebook", "telegram")]  # Mission 48
TABLES = ("platform_channel_configs", "platform_config_events", "platform_oauth_states", "platform_work_orders",
          "platform_receipts", "platform_imports")


def _k() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        for b in (B, B_OTHER):
            c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand FM5 (tests)') ON CONFLICT DO NOTHING"),
                      {"b": b, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _cfg(client, channel, body, headers=H):
    return client.put(f"/sandbox/v1/platforms/channels/{channel}/config", headers=headers, json=body)


def _wa_cfg(version=0, **kw):
    return {"expected_version": version, "display_name": "WA channel one", "timezone": "Asia/Kolkata",
            "credential_refs": [{"kind": "channel_admin_account", "ref": "vault://bn/fm5/wa/admin-1"}],
            "manual_daily_capacity": 12, **kw}


def _yt_cfg(version=0, **kw):
    return {"expected_version": version, "display_name": "YT channel one", "timezone": "Asia/Kolkata",
            "credential_refs": [{"kind": "oauth_client_id", "ref": "vault://bn/fm5/yt/client-id"},
                                {"kind": "oauth_client_secret", "ref": "vault://bn/fm5/yt/client-secret"}],
            "oauth_scopes": [U + "youtube.upload", U + "youtube.readonly"],
            "oauth_redirect_uri": "http://127.0.0.1:8765/oauth/callback", **kw}


def _wo(client, channel=WA, content=None, sha=SHA, headers=H, key=None):
    content = content or {"text": "Daily digest: three verified updates."}
    return client.post("/sandbox/v1/platforms/work-orders", headers={**headers, **(key or _k())},
                       json={"channel_id": channel, "asset_sha256": sha, "content": content})


def _receipt(client, wid, headers=H, **kw):
    body = {"kind": "PUBLISHED", "placement_url": "https://whatsapp.com/channel/0029VaAbCdEfGhIjKl",
            "asset_sha256": SHA, "observed_at": datetime.now(timezone.utc).isoformat(), "synthetic": True, **kw}
    return client.post(f"/sandbox/v1/platforms/work-orders/{wid}/receipts", headers=headers, json=body)


def test_catalog_readiness_and_wire_shape(client):
    r = client.get("/sandbox/v1/platforms/connectors", headers=H)
    assert r.status_code == 200 and wire_errors(r.json()) == []
    states = {i["platform"]: i["state"] for i in r.json()["items"]}
    assert states["whatsapp"] == states["youtube"] == "ENABLED_PLANNING"
    assert states["facebook"] == states["telegram"] == "CLOSED"  # built, and closed as shipped (Mission 48)
    assert (states["instagram"], states["x"]) == (DESCRIPTORS["instagram"].state, DESCRIPTORS["x"].state) and "ENABLED_PLANNING" not in (
        states["instagram"], states["x"], states["google_seo"], states["website"])
    assert all(i["live_enabled"] is False for i in r.json()["items"])
    lim = client.get("/sandbox/v1/platforms/format-limits", headers=H).json()["items"]
    assert any(x["status"] == "PENDING" and x["value"] is None for x in lim)
    rd = client.get("/sandbox/v1/platforms/readiness", headers=H).json()
    assert rd["production"] == "HOLD" and rd["live_publishing_enabled"] is False and wire_errors(rd) == []
    assert {i["platform"] for i in rd["items"] if i["publish_path"] == "none (denied)"} == {
        "instagram", "facebook", "x", "telegram", "google_seo", "website"}
    chans = client.get("/sandbox/v1/platforms/channels", headers=H).json()["items"]
    assert len(chans) == 10 and sum(c["platform"] == "whatsapp" for c in chans) == 7
    assert client.get("/sandbox/v1/platforms/connectors", headers=H_CL).status_code == 403  # client refused


@pytest.mark.parametrize("channel,code", DISABLED_CHANNELS)
def test_disabled_platforms_deny_at_every_channel_entry_point(client, channel, code):
    calls = [
        _cfg(client, channel, _wa_cfg()),
        client.get(f"/sandbox/v1/platforms/channels/{channel}/config-events", headers=H),
        client.post(f"/sandbox/v1/platforms/channels/{channel}/oauth/start", headers=H, json={}),
        client.post(f"/sandbox/v1/platforms/channels/{channel}/oauth/callback", headers=H,
                    json={"state": "s" * 32, "code": "c"}),
        _wo(client, channel),
        client.get("/sandbox/v1/platforms/work-orders", headers=H, params={"channel_id": channel}),
        client.post("/sandbox/v1/platforms/imports", headers=H, json={
            "channel_id": channel, "kind": "analytics", "period_start": "2026-12-01", "period_end": "2026-12-07",
            "rows": [{"metric": "views", "value": 1, "definition": "x"}], "synthetic": True}),
        client.get("/sandbox/v1/platforms/imports", headers=H, params={"channel_id": channel}),
    ]
    for r in calls:
        assert (r.status_code, r.json()["error_code"]) == (409 if code == "OTHER_CONNECTION" else 403, code), r.text


@pytest.mark.parametrize("platform", ["instagram", "x", "google_seo", "website"])
def test_disabled_platforms_deny_at_every_platform_entry_point(client, platform):
    for r in (client.post(f"/sandbox/v1/platforms/validate/{platform}", headers=H, json={"content": {"text": "x"}}),
              client.get(f"/sandbox/v1/platforms/native/{platform}/analytics", headers=H),
              client.get(f"/sandbox/v1/platforms/native/{platform}/feedback", headers=H)):
        assert r.status_code == 403 and r.json()["error_code"] in ("PLATFORM_DISABLED", "WEBSITE_SCOPE_PENDING")


@pytest.mark.parametrize("platform", ["facebook", "telegram"])
def test_a_text_for_the_two_new_routes_is_looked_at_here_and_their_figures_stand_elsewhere(client, platform):
    r = client.post(f"/sandbox/v1/platforms/validate/{platform}", headers=H, json={"content": {"text": "x"}})
    assert r.status_code == 200, r.text
    for what in ("analytics", "feedback"):
        r = client.get(f"/sandbox/v1/platforms/native/{platform}/{what}", headers=H)
        assert (r.status_code, r.json()["error_code"]) == (409, "OTHER_CONNECTION"), r.text


def test_channel_config_permissions_secrets_and_versions(client, db, admin_engine):
    assert _cfg(client, WA, _wa_cfg(), H_BOT).json()["error_code"] == "HUMAN_REQUIRED"
    assert _cfg(client, WA, _wa_cfg(), H_ED).json()["error_code"] == "FORBIDDEN"
    secret = "ya29.a0AfH6SMB" + "q" * 30
    r = _cfg(client, WA, _wa_cfg(credential_refs=[{"kind": "channel_admin_account", "ref": secret}]))
    assert r.status_code == 422 and r.json()["error_code"] == "SECRET_VALUE_REFUSED" and secret not in r.text
    r = _cfg(client, WA, _wa_cfg(oauth_scopes=[U + "youtube.upload"]))
    assert r.json()["error_code"] == "OAUTH_NOT_SUPPORTED"
    assert _cfg(client, WA, _wa_cfg(timezone="Mars/Base")).json()["error_code"] == "INVALID_TIMEZONE"
    assert _cfg(client, WA, _wa_cfg(property_id="prop-a1-std")).json()["error_code"] == "PROPERTY_NOT_IN_BRAND"
    r = _cfg(client, WA, _wa_cfg())
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["version"] == 1 and v["configured"] and v["live_enabled"] is False and wire_errors(v) == []
    assert v["credential_refs"] == [{"kind": "channel_admin_account", "ref": "vault://bn/fm5/wa/admin-1"}]
    assert _cfg(client, WA, _wa_cfg(version=0)).json()["error_code"] == "VERSION_CONFLICT"
    assert _cfg(client, WA, _wa_cfg(version=1, display_name="WA one (renamed)")).json()["version"] == 2
    ev = client.get(f"/sandbox/v1/platforms/channels/{WA}/config-events", headers=H).json()["items"]
    assert [e["version"] for e in ev] == [2, 1] and all("vault://" not in str(e["change"]) for e in ev)
    yt = _cfg(client, YT, _yt_cfg(oauth_scopes=[U + "youtube"]))
    assert yt.json()["error_code"] == "SCOPE_NOT_LEAST_PRIVILEGE"
    assert _cfg(client, YT, _yt_cfg(oauth_redirect_uri="http://evil.test/cb")).json()["error_code"] == \
        "REDIRECT_URI_INVALID"
    with pytest.raises(DBAPIError):
        with db.scoped(T1, B) as c:
            c.execute(text("UPDATE platform_channel_configs SET live_enabled=true WHERE channel_id=:c"), {"c": WA})
    with pytest.raises(DBAPIError):
        with db.scoped(T1, B) as c:
            c.execute(text("UPDATE platform_config_events SET actor_id='x'"))
    other = client.get("/sandbox/v1/platforms/channels", headers=H_OTHER).json()["items"]
    assert not any(c["configured"] for c in other)  # brand isolation
    assert client.get("/sandbox/v1/platforms/channels", headers=H_OTHER, params={"brand_id": B}).status_code == 403


def test_youtube_oauth_preparation_is_single_use_and_exchange_disabled(client, admin_engine):
    r = client.post(f"/sandbox/v1/platforms/channels/{B}-youtube-2/oauth/start", headers=H, json={})
    assert r.status_code == 409 and r.json()["error_code"] == "CREDENTIAL_REF_MISSING"
    assert client.post(f"/sandbox/v1/platforms/channels/{WA}/oauth/start", headers=H, json={}).json()[
        "error_code"] == "OAUTH_NOT_SUPPORTED"
    assert _cfg(client, YT, _yt_cfg()).status_code == 200
    st = client.post(f"/sandbox/v1/platforms/channels/{YT}/oauth/start", headers=H, json={})
    assert st.status_code == 201, st.text
    s = st.json()
    assert s["exchange_enabled"] is False and s["token_stored"] is False and s["client_id_resolved"] is False
    assert "code_challenge_method=S256" in s["authorization_url_template"] and wire_errors(s) == []
    with admin_engine.begin() as c:
        verifier = c.execute(text("SELECT code_verifier FROM platform_oauth_states WHERE state_id=:i"),
                             {"i": s["state_id"]}).scalar_one()
        stored_state = c.execute(text("SELECT count(*) FROM platform_oauth_states WHERE state_sha256=:s"),
                                 {"s": s["state"]}).scalar_one()
    assert verifier not in st.text and stored_state == 0  # only the state hash is stored
    cb = client.post(f"/sandbox/v1/platforms/channels/{YT}/oauth/callback", headers=H,
                     json={"state": s["state"], "code": "4/fake-auth-code"})
    assert cb.status_code == 409 and cb.json()["error_code"] == "OAUTH_EXCHANGE_DISABLED"
    again = client.post(f"/sandbox/v1/platforms/channels/{YT}/oauth/callback", headers=H,
                        json={"state": s["state"], "code": "4/fake-auth-code"})
    assert again.json()["error_code"] == "OAUTH_STATE_REPLAYED"
    s2 = client.post(f"/sandbox/v1/platforms/channels/{YT}/oauth/start", headers=H, json={}).json()
    assert client.post(f"/sandbox/v1/platforms/channels/{B}-youtube-2/oauth/callback", headers=H,
                       json={"state": s2["state"], "code": "x"}).json()["error_code"] == "OAUTH_STATE_MISMATCH"
    s3 = client.post(f"/sandbox/v1/platforms/channels/{YT}/oauth/start", headers=H, json={}).json()
    assert client.post(f"/sandbox/v1/platforms/channels/{YT}/oauth/callback", headers=H,
                       json={"state": s3["state"], "error": "access_denied"}).json()["error_code"] == "OAUTH_DENIED"
    assert client.post(f"/sandbox/v1/platforms/channels/{YT}/oauth/callback", headers=H,
                       json={"state": "unknown-state-value-xx"}).json()["error_code"] == "OAUTH_STATE_INVALID"
    s4 = client.post(f"/sandbox/v1/platforms/channels/{YT}/oauth/start", headers=H, json={}).json()
    assert client.post(f"/sandbox/v1/platforms/channels/{YT}/oauth/callback", headers=H_OTHER,
                       json={"state": s4["state"], "code": "x"}).status_code in (403, 404)
    with admin_engine.begin() as c:
        cols = {r[0] for r in c.execute(text("SELECT column_name FROM information_schema.columns"
                                             " WHERE table_name='platform_oauth_states'"))}
    assert not cols & {"code", "access_token", "refresh_token", "token"}


def test_work_orders_are_idempotent_validated_and_never_sent(client, db):
    assert client.post("/sandbox/v1/platforms/work-orders", headers=H,
                       json={"channel_id": WA, "asset_sha256": SHA, "content": {"text": "x"}}).status_code == 400
    bad = _wo(client, content={"text": ""})
    assert bad.status_code == 422 and bad.json()["error_code"] == "FORMAT_INVALID"
    key = _k()
    r = _wo(client, key=key)
    assert r.status_code == 201, r.text
    w = r.json()
    assert w["state"] == "PREPARED_HELD" and w["sent"] is False and w["published"] is False
    assert w["format_verdict"] == "VALID_WITH_PENDING_LIMITS" and wire_errors(w) == []
    dup = _wo(client, key=key)
    assert dup.status_code == 200 and dup.json()["work_order_id"] == w["work_order_id"]
    assert _wo(client, key=key, sha=SHA2).json()["error_code"] == "IDEMPOTENCY_CONFLICT"
    d = client.post(f"/sandbox/v1/platforms/work-orders/{w['work_order_id']}/dispatch", headers=H,
                    json={"reason": "try to send"})
    assert d.status_code == 409 and d.json()["error_code"] == "NO_OFFICIAL_CHANNELS_API"
    at = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    y = _wo(client, channel=YT, content={"format": "short_video", "title": "Basics", "privacy_status": "private",
                                         "publish_at": at, "self_declared_made_for_kids": False,
                                         "duration_seconds": 50, "mime_type": "video/mp4"})
    assert y.status_code == 201, y.text
    yv = y.json()
    assert yv["method"] == "videos.insert" and yv["prepared_request"]["sent"] is False
    assert yv["prepared_request"]["quota_check"]["ok"] is True and wire_errors(yv) == []
    assert client.post(f"/sandbox/v1/platforms/work-orders/{yv['work_order_id']}/dispatch", headers=H,
                       json={"reason": "try"}).json()["error_code"] == "LIVE_PUBLISHING_OFF"
    assert _wo(client, channel=YT, content={"format": "short_video", "title": "x" * 101,
                                            "self_declared_made_for_kids": False, "duration_seconds": 5}
               ).json()["error_code"] == "FORMAT_INVALID"
    nf = client.post("/sandbox/v1/platforms/work-orders", headers={**H, **_k()},
                     json={"channel_id": WA, "asset_sha256": SHA, "content": {"text": "x"},
                           "intent_id": str(uuid.uuid4())})
    assert nf.status_code == 404 and nf.json()["error_code"] == "INTENT_NOT_FOUND"
    assert _wo(client, headers=H_ED).status_code == 201  # brand_editor may prepare
    with pytest.raises(DBAPIError):
        with db.scoped(T1, B) as c:
            c.execute(text("UPDATE platform_work_orders SET sent=true WHERE work_order_id=:w"),
                      {"w": w["work_order_id"]})
    assert client.get(f"/sandbox/v1/platforms/work-orders/{w['work_order_id']}", headers=H_OTHER).status_code == 404
    lst = client.get("/sandbox/v1/platforms/work-orders", headers=H, params={"channel_id": WA}).json()["items"]
    assert any(i["work_order_id"] == w["work_order_id"] for i in lst)


def test_receipts_are_synthetic_only_verified_and_never_double_record(client, db, admin_engine):
    wid = _wo(client).json()["work_order_id"]
    real = _receipt(client, wid, synthetic=False)
    assert real.status_code == 409 and real.json()["error_code"] == "LIVE_PUBLISHING_OFF"
    assert _receipt(client, wid, H_BOT).json()["error_code"] == "HUMAN_REQUIRED"
    assert _receipt(client, wid, H_ED).json()["error_code"] == "FORBIDDEN"
    assert _receipt(client, wid, placement_url="https://evil.test/x").json()["error_code"] == "PLACEMENT_URL_INVALID"
    early = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    assert _receipt(client, wid, observed_at=early).json()["error_code"] == "OBSERVED_AT_OUT_OF_RANGE"
    ok = _receipt(client, wid)
    assert ok.status_code == 201, ok.text
    v = ok.json()
    assert v["state"] == "RECEIPT_RECORDED" and v["receipts"][0]["verdict"] == "MATCHED"
    assert v["receipts"][0]["synthetic"] is True and v["published"] is False and wire_errors(v) == []
    assert _receipt(client, wid).json()["error_code"] == "WORK_ORDER_CLOSED"  # never a second publication record
    # mismatch -> reconcile; requeue only after a human confirms nothing was published
    w2 = _wo(client).json()["work_order_id"]
    mm = _receipt(client, w2, asset_sha256=SHA2).json()
    assert mm["state"] == "RECONCILE_REQUIRED" and mm["receipts"][0]["verdict"] == "MISMATCH"
    rq = client.post(f"/sandbox/v1/platforms/work-orders/{w2}/requeue", headers=H, json={"reason": "retry it"})
    assert rq.json()["error_code"] == "RECONCILIATION_REQUIRED"
    rq = client.post(f"/sandbox/v1/platforms/work-orders/{w2}/requeue", headers=H,
                     json={"reason": "checked channel", "reconciled_not_published": True})
    assert rq.status_code == 200 and rq.json()["state"] == "PREPARED_HELD"
    # failures: retryable -> backoff; terminal -> stop; unknown -> reconcile
    w3 = _wo(client).json()["work_order_id"]
    f = _receipt(client, w3, kind="FAILED", placement_url=None, failure_code="RATE_LIMITED").json()
    assert f["state"] == "FAILED_RETRYABLE" and f["retry_decision"]["action"] == "RETRY"
    assert _receipt(client, w3).json()["error_code"] == "WORK_ORDER_NOT_REQUEUED"
    assert client.post(f"/sandbox/v1/platforms/work-orders/{w3}/requeue", headers=H,
                       json={"reason": "backoff elapsed"}).json()["state"] == "PREPARED_HELD"
    t = _receipt(client, w3, kind="FAILED", placement_url=None, failure_code="PERMISSION_DENIED").json()
    assert t["state"] == "FAILED_TERMINAL" and t["retry_decision"]["action"] == "STOP"
    w4 = _wo(client).json()["work_order_id"]
    u = _receipt(client, w4, kind="FAILED", placement_url=None, failure_code="UNKNOWN_OUTCOME").json()
    assert u["state"] == "RECONCILE_REQUIRED" and u["retry_decision"]["action"] == "RECONCILE"
    c = client.post(f"/sandbox/v1/platforms/work-orders/{w4}/cancel", headers=H_ED, json={"reason": "drop it"})
    assert c.status_code == 200 and c.json()["state"] == "CANCELLED"
    assert _receipt(client, w4).json()["error_code"] == "WORK_ORDER_CLOSED"
    with pytest.raises(DBAPIError):
        with db.scoped(T1, B) as conn:
            conn.execute(text("UPDATE platform_receipts SET note='x'"))
    with pytest.raises(DBAPIError):  # the DB refuses a non-synthetic receipt even if code were bypassed
        with admin_engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO platform_receipts (receipt_id, tenant_id, brand_id, work_order_id, channel_id, platform,"
                " kind, placement_url, asset_sha256, observed_at, verdict, recorded_by, recorded_human, synthetic)"
                " VALUES (:r, :t, :b, :w, :c, 'whatsapp', 'PUBLISHED', 'https://whatsapp.com/channel/x', :a, now(),"
                " 'MATCHED', 'x', true, false)"),
                {"r": uuid.uuid4(), "t": T1, "b": B, "w": wid, "c": WA, "a": SHA})


def test_imports_are_synthetic_only_anonymized_and_feed_native_views(client):
    body = {"channel_id": YT, "kind": "analytics", "period_start": "2026-12-01", "period_end": "2026-12-07",
            "rows": [{"metric": "views", "value": 120, "definition": "synthetic fixture views"}]}
    real = client.post("/sandbox/v1/platforms/imports", headers=H, json={**body, "synthetic": False})
    assert real.status_code == 409 and real.json()["error_code"] == "NATIVE_DATA_NOT_AUTHORIZED"
    none = client.get("/sandbox/v1/platforms/native/youtube/analytics", headers=H).json()
    assert none["coverage"] == "NONE" and none["metrics"] == []
    r = client.post("/sandbox/v1/platforms/imports", headers=H, json={**body, "synthetic": True})
    assert r.status_code == 201 and r.json()["synthetic"] is True and wire_errors(r.json()) == []
    assert client.post("/sandbox/v1/platforms/imports", headers=H, json={**body, "synthetic": True}).status_code == 200
    bad = client.post("/sandbox/v1/platforms/imports", headers=H, json={
        **body, "synthetic": True, "rows": [{"metric": "views", "value": 1}]})
    assert bad.status_code == 422
    a = client.get("/sandbox/v1/platforms/native/youtube/analytics", headers=H).json()
    assert a["coverage"] == "SYNTHETIC" and a["synthetic"] is True and a["metrics"][0]["value"] == 120
    fb = client.post("/sandbox/v1/platforms/imports", headers=H, json={
        "channel_id": WA, "kind": "feedback", "period_start": "2026-12-01", "period_end": "2026-12-07",
        "rows": [{"kind": "question", "text": "mail me at someone@example.test about risk", "count": 3}],
        "synthetic": True}).json()
    assert fb["removed_pii"] == 1 and "@example" not in str(fb["rows"])
    f = client.get("/sandbox/v1/platforms/native/whatsapp/feedback", headers=H).json()
    assert f["coverage"] == "SYNTHETIC" and f["items"][0]["count"] == 3
    assert client.get("/sandbox/v1/platforms/native/whatsapp/analytics", headers=H_OTHER).json()["coverage"] == "NONE"


def test_health_reports_blockers_and_kill_switch_stops_preparation(client, kill_switch):
    h = client.get("/sandbox/v1/platforms/health", headers=H).json()
    assert wire_errors(h) == []
    wa = next(i for i in h["items"] if i["channel_id"] == WA)
    assert wa["adapter"] == "DISABLED" and wa["live_enabled"] is False
    codes = {b["code"] for b in wa["blockers"]}
    assert {"CREDENTIAL_UNRESOLVED", "NO_OFFICIAL_CHANNELS_API", "LIVE_PUBLISHING_OFF"} <= codes
    yt2 = next(i for i in h["items"] if i["channel_id"] == f"{B}-youtube-3")
    assert yt2["readiness"] == "NOT_CONFIGURED" and "OAUTH_NOT_CONNECTED" in {b["code"] for b in yt2["blockers"]}
    with kill_switch("platform", "whatsapp"):
        r = _wo(client)
        assert r.status_code == 423 and r.json()["error_code"] == "KILL_SWITCH"
        h2 = client.get("/sandbox/v1/platforms/health", headers=H).json()["items"]
        assert next(i for i in h2 if i["channel_id"] == WA)["kill_switch_engaged"] is True
    assert _wo(client).status_code == 201


def test_validate_and_quota_endpoints(client):
    v = client.post("/sandbox/v1/platforms/validate/youtube", headers=H, json={"content": {
        "format": "short_video", "title": "a <b>", "self_declared_made_for_kids": False, "duration_seconds": 200}})
    assert v.status_code == 200 and v.json()["verdict"] == "INVALID"
    assert client.post("/sandbox/v1/platforms/validate/youtube", headers=H,
                       json={"content": {"format": "nope", "title": "x"}}).status_code == 422
    q = client.post("/sandbox/v1/platforms/quota-check", headers=H, json={"operations": [
        {"method": "videos.insert", "at": "2026-12-22T10:00:00Z"}] * 101})
    assert q.status_code == 200 and q.json()["ok"] is False and q.json()["code"] == "QUOTA_EXCEEDED"


def test_new_tables_have_forced_rls_and_append_only_grants(admin_engine, client, settings):
    with admin_engine.begin() as c:
        forced = c.execute(text("SELECT bool_and(relrowsecurity AND relforcerowsecurity), count(*) FROM pg_class"
                                " WHERE relname = ANY(:t)"), {"t": list(TABLES)}).one()
        grants = {(r[0], r[1]) for r in c.execute(text(
            "SELECT table_name, privilege_type FROM information_schema.role_table_grants WHERE grantee=:g"
            " AND table_name = ANY(:t)"), {"g": settings.db.app_role, "t": list(TABLES)})}
    assert forced == (True, len(TABLES))
    for t in ("platform_config_events", "platform_receipts", "platform_imports"):
        assert {p for n, p in grants if n == t} == {"SELECT", "INSERT"}
    assert not any(p in ("DELETE", "TRUNCATE") for _, p in grants)


def test_manual_admin_capacity_limits_whatsapp_work_orders(client):
    ch = f"{B}-whatsapp-2"
    assert _cfg(client, ch, _wa_cfg(manual_daily_capacity=1)).status_code == 200
    assert _wo(client, channel=ch).status_code == 201
    r = _wo(client, channel=ch)
    assert r.status_code == 429 and r.json()["error_code"] == "MANUAL_CAPACITY_EXCEEDED"
    assert _cfg(client, ch, _wa_cfg(version=1, manual_daily_capacity=None)).status_code == 200
    assert _wo(client, channel=ch).status_code == 201  # no owner capacity set -> not limited here
