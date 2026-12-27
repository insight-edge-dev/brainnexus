"""Mission 39 lane WA over the sandbox API (DB-backed; in-memory mock gateway only; no network, no WhatsApp).

Manual work order as default + fallback, human-only connect/QR/switch/kill, the DB publishing lease (uniqueness,
fence, monotonic trigger), AMBIGUOUS -> reconcile -> HOLD, no engine switch with an unresolved ambiguity, an
enforcement signal blocking every engine, kill switches, takeover fences, disabled in production, cross-tenant
denial, append-only ledger, and that publish_records never holds a non-synthetic row.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator, Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.publishing.engine.factory import build_services
from brain_nexus.publishing.whatsapp import config as wc
from brain_nexus.publishing.whatsapp.adapter import WhatsAppAdapter
from brain_nexus.publishing.whatsapp.mock_transport import MockGatewayTransport
from brain_nexus.publishing.whatsapp.store import WhatsAppError, WhatsAppGatewayStore
from brain_nexus.tests.conftest import T1, T2, TOKEN_TABLE

B, B_T2 = "brand-m39wa", "brand-b1"
P_STD = "prop-m39wa-std"
CH = "120363000000000001@newsletter"
ADMIN, PUB, BOT, ED, CLIENT, ADMIN_BOT, T2ADMIN, PUBADMIN, PUB2 = (secrets.token_urlsafe(32) for _ in range(9))
PLATFORM = secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    ADMIN: {"actor_id": "actor-wa-admin", "roles": ["tenant_admin"], "tenant_id": T1, "brand_id": B, "human": True},
    PUB: {"actor_id": "actor-wa-publisher", "roles": ["publisher"], "tenant_id": T1, "brand_id": B, "human": True},
    BOT: {"actor_id": "actor-wa-bot", "roles": ["publisher"], "tenant_id": T1, "brand_id": B},
    ED: {"actor_id": "actor-wa-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B, "human": True},
    CLIENT: {"actor_id": "actor-wa-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B,
             "human": True},
    ADMIN_BOT: {"actor_id": "actor-wa-admin-bot", "roles": ["tenant_admin"], "tenant_id": T1, "brand_id": B},
    T2ADMIN: {"actor_id": "actor-wa-t2", "roles": ["tenant_admin", "publisher"], "tenant_id": T2, "brand_id": B_T2,
              "human": True},
    PUBADMIN: {"actor_id": "actor-wa-tenant-admin", "roles": ["tenant_admin"], "tenant_id": T1, "brand_id": None,
               "human": True},
    PLATFORM: {"actor_id": "actor-wa-platform", "roles": ["platform_admin"], "tenant_id": "platform-operator", "brand_id": None, "human": True},
    PUB2: {"actor_id": "actor-wa-publisher-2", "roles": ["publisher"], "tenant_id": T1, "brand_id": B, "human": True},
}
H, H_PUB, H_BOT, H_ED, H_CL, H_ABOT, H_T2, H_TADMIN, H_PUB2 = ({"Authorization": f"Bearer {t}"} for t in
                                                      (ADMIN, PUB, BOT, ED, CLIENT, ADMIN_BOT, T2ADMIN, PUBADMIN, PUB2))
H_PLATFORM = {"Authorization": f"Bearer {PLATFORM}"}
W = "/sandbox/v1/whatsapp"


class DictAssets:
    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}

    def add(self, b: bytes) -> str:
        h = hashlib.sha256(b).hexdigest()
        self.data[h] = b
        return h

    def get(self, tenant_id: str, brand_id: str, sha: str) -> bytes:
        return self.data[sha]


def _wa_account(admin_engine, aid: str, *, tenant: str = T1, brand: str = B, prop: str | None = P_STD) -> str:
    with admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO social_accounts (account_id, tenant_id, brand_id, property_id, platform, handle, display_name,"
            " status, approval_required, created_by) VALUES (:a, :t, :b, :p, 'whatsapp', :h, :dn, 'draft', false,"
            " 'test') ON CONFLICT DO NOTHING"),
            {"a": aid, "t": tenant, "b": brand, "p": prop, "h": f"@{aid}", "dn": f"Channel {aid}"})
    return aid


@pytest.fixture(scope="module")
def env(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M39 WA (tests)') ON CONFLICT DO NOTHING"),
                  {"b": B, "t": T1})
        c.execute(text("INSERT INTO properties VALUES (:p, :t, :b, 'm39wa-standard', 'STANDARD')"
                       " ON CONFLICT DO NOTHING"), {"p": P_STD, "t": T1, "b": B})
        c.execute(text("INSERT INTO properties VALUES ('prop-m39wa-t2', :t, :b, 'm39wa-t2', 'STANDARD')"
                       " ON CONFLICT DO NOTHING"), {"t": T2, "b": B_T2})
    mock = MockGatewayTransport()
    assets = DictAssets()
    app = create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE))
    services = build_services(db, settings, assets=assets, whatsapp_transport=mock,
                              whatsapp_config=wc.load_whatsapp_config({"BN_ENV": "test"}.get))
    app.state.publishing_services = services
    return {"client": TestClient(app), "mock": mock, "assets": assets, "services": services}


def _content(text_: str = "Weekly market notes (synthetic sandbox update)", **kw):
    return {"text": text_, "media_type": "none", **kw}


def _submit(c, account, *, sha, headers=H_PUB, content=None, key=None):
    return c.post("/sandbox/v1/publishing/jobs", headers={**headers, "Idempotency-Key": key or f"k-{uuid.uuid4()}"},
                  json={"account_id": account, "asset_sha256": sha, "format": "channel_update",
                        "content": content or _content()})


def _exec(c, job_id, headers=H_PUB):
    return c.post(f"/sandbox/v1/publishing/jobs/{job_id}/execute", headers=headers)


def _experimental(c, mock, aid, engine="baileys", *, test_account=True, pair=True):
    r = c.put(f"{W}/accounts/{aid}/settings", headers=H, json={
        "mode": "experimental", "engine": engine, "test_account": test_account, "destination_id": CH,
        "destination_type": "channel", "reason": "lane WA sandbox test"})
    assert r.status_code == 200, r.text
    r = c.post(f"{W}/accounts/{aid}/connect", headers=H)
    assert r.status_code == 200, r.text
    if pair:
        mock.pair(T1, aid)
        st = c.get(f"{W}/accounts/{aid}/status", headers=H)
        assert st.json()["connection_state"] == "connected", st.text
    return r.json()


def _real_publish_rows(admin_engine) -> int:
    # A real publication is a non-synthetic record that was ALLOWed or carries a delivery reference. The gate also
    # writes synthetic=false on DENY/HOLD records (no receipt exists for a refusal), which other test files leave in
    # the shared test DB; counting those made this check depend on test file order.
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM publish_records WHERE synthetic = false"
                              " AND (decision = 'ALLOW' OR delivery_ref IS NOT NULL)")).scalar_one()


def _ledger(c, aid):
    return [x["state"] for x in reversed(c.get(f"{W}/accounts/{aid}/ledger", headers=H).json()["items"])]


# ---- defaults / manual work order -----------------------------------------------------------------------------
def test_readiness_and_capability_declaration(env):
    c = env["client"]
    r = c.get(f"{W}/readiness", headers=H_PLATFORM).json()
    assert r["transport"] == "mock" and r["default_path"] == "MANUAL_ADMIN_WORK_ORDER"
    assert r["experimental_allowed"] is True and r["live_publishing_enabled"] is False
    # the team of a client learns whether it can be used, and nothing about the installation (Mission 45)
    assert c.get(f"{W}/readiness", headers=H_PUB).json() == {
        "status": "EXPERIMENTAL_DISABLED_BY_DEFAULT", "experimental_allowed": True, "default_path": "MANUAL_ADMIN_WORK_ORDER",
        "live_publishing_enabled": False}
    caps = c.get("/sandbox/v1/publishing/capabilities", headers=H_PUB).json()["items"]
    wa = next(x for x in caps if x["platform"] == "whatsapp")
    assert wa["formats"] == ["channel_update"] and wa["synthetic"] is True and wa["native_scheduling"] is False
    assert c.get(f"{W}/readiness", headers=H_CL).status_code == 403


def test_manual_work_order_is_the_default_and_completes_with_a_human_receipt(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _wa_account(admin_engine, "m39wa-manual")
    sha = env["assets"].add(os.urandom(64))
    job = _submit(c, aid, sha=sha).json()
    ex = _exec(c, job["job_id"]).json()
    assert ex["state"] == "RECONCILE_REQUIRED" and ex["last_code"] == "MANUAL_WORK_ORDER_ISSUED"
    led = c.get(f"{W}/accounts/{aid}/ledger", headers=H).json()["items"]
    assert led[0]["state"] == "MANUAL_WORK_ORDER" and led[0]["code"] == "MANUAL_MODE"
    assert led[0]["detail"]["work_order"]["sent"] is False
    assert led[0]["detail"]["work_order"]["method"] == "manual_admin_work_order"
    assert not any(s["key"].startswith(f"wa:{job['job_id']}") for s in mock.sent)  # nothing reached the gateway
    # no receipt yet: reconcile cannot resolve it (HOLD)
    assert c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/reconcile", headers=H_PUB).json()["state"] == \
        "RECONCILE_REQUIRED"
    url = "https://whatsapp.com/channel/0029VaSynthetic01/42"
    body = {"placement_url": url, "observed_at": datetime.now(timezone.utc).isoformat(), "asset_sha256": sha,
            "synthetic": True}
    assert c.post(f"{W}/jobs/{job['job_id']}/manual-receipt", headers=H_ED, json=body).status_code == 403
    assert c.post(f"{W}/jobs/{job['job_id']}/manual-receipt", headers=H_BOT, json=body).status_code == 403
    real = c.post(f"{W}/jobs/{job['job_id']}/manual-receipt", headers=H_PUB, json={**body, "synthetic": False})
    assert real.status_code == 409 and real.json()["error_code"] == "LIVE_PUBLISHING_OFF"
    bad = c.post(f"{W}/jobs/{job['job_id']}/manual-receipt", headers=H_PUB,
                 json={**body, "placement_url": "https://evil.example/channel/x"})
    assert bad.status_code == 422
    wrong = c.post(f"{W}/jobs/{job['job_id']}/manual-receipt", headers=H_PUB, json={**body, "asset_sha256": "0" * 64})
    assert wrong.status_code == 409 and wrong.json()["error_code"] == "ASSET_HASH_MISMATCH"
    ok = c.post(f"{W}/jobs/{job['job_id']}/manual-receipt", headers=H_PUB, json=body)
    assert ok.status_code == 200, ok.text
    done = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/reconcile", headers=H_PUB).json()
    assert done["state"] == "PUBLISHED" and done["platform_ref"] == url
    assert done["receipt"]["source"] == "MANUAL_ADMIN_ATTESTED" and done["receipt"]["synthetic"] is True
    assert done["receipt"]["verified"] == "MANUAL_RECEIPT_MATCHED"
    assert _real_publish_rows(admin_engine) == 0


# ---- authorization -------------------------------------------------------------------------------------------
def test_settings_connect_qr_need_a_human_tenant_admin(env, admin_engine):
    c = env["client"]
    aid = _wa_account(admin_engine, "m39wa-authz")
    body = {"mode": "experimental", "engine": "baileys", "destination_id": CH, "destination_type": "channel",
            "reason": "authz test"}
    for h, code in ((H_PUB, "FORBIDDEN"), (H_ABOT, "HUMAN_REQUIRED"), (H_CL, "FORBIDDEN"), (H_ED, "FORBIDDEN")):
        r = c.put(f"{W}/accounts/{aid}/settings", headers=h, json=body)
        assert r.status_code == 403, (h, r.text)
        assert r.json()["error_code"] == code or h is H_CL
    for path in ("connect", "qr"):
        assert c.post(f"{W}/accounts/{aid}/{path}", headers=H_PUB).status_code == 403
    d = c.put(f"{W}/accounts/{aid}/settings", headers=H, json={**body, "destination_id": "4915550000@c.us",
                                                                "destination_type": "channel"})
    assert d.status_code == 422
    g = c.put(f"{W}/accounts/{aid}/settings", headers=H, json={**body, "destination_id": CH,
                                                                "destination_type": "group"})
    assert g.status_code == 422 and g.json()["error_code"] == "DESTINATION_INVALID"
    assert c.post(f"{W}/accounts/{aid}/connect", headers=H).json()["error_code"] == "NOT_EXPERIMENTAL"


def test_connect_qr_flow_never_stores_the_qr(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _wa_account(admin_engine, "m39wa-qr")
    v = _experimental(c, mock, aid, pair=False)
    assert v["lease"]["fence"] == 1 and v["lease"]["engine"] == "baileys" and v["gateway"]["state"] == "qr_pending"
    q = c.post(f"{W}/accounts/{aid}/qr", headers=H)
    assert q.status_code == 200 and q.headers["cache-control"] == "no-store"
    payload = q.json()["qr"]
    assert payload.startswith("SYNTHETIC-QR-") and q.json()["synthetic"] is True
    mock.pair(T1, aid)
    st = c.get(f"{W}/accounts/{aid}/status", headers=H).json()
    assert st["connection_state"] == "connected" and st["gateway"]["state"] == "connected"
    with admin_engine.connect() as a:
        for table in ("whatsapp_gateway_events", "whatsapp_send_ledger", "audit_log", "whatsapp_gateway_accounts"):
            n = a.execute(text(f"SELECT count(*) FROM {table} t WHERE t::text LIKE :p"), {"p": f"%{payload}%"}).scalar()
            assert n == 0, table
    evs = [e["event"] for e in c.get(f"{W}/accounts/{aid}/events", headers=H).json()["items"]]
    assert "qr.shown" in evs and "qr.issued" in evs and "lease.acquired" in evs
    caps = c.get(f"{W}/accounts/{aid}/capabilities", headers=H_PUB).json()
    assert caps["engine"] == "baileys" and len(caps["items"]) == 16
    assert all(x["status"] != "SUPPORTED" for x in caps["items"])


# ---- experimental send / idempotency ------------------------------------------------------------------------
def test_experimental_send_is_idempotent_and_never_twice(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _wa_account(admin_engine, "m39wa-send")
    _experimental(c, mock, aid)
    sha = env["assets"].add(os.urandom(64))
    job = _submit(c, aid, sha=sha).json()
    ex = _exec(c, job["job_id"]).json()
    assert ex["state"] == "PUBLISHED", ex
    rc = ex["receipt"]
    assert rc["engine"] == "baileys" and rc["fence"] == 1 and rc["synthetic"] is True
    assert rc["verified"] == "LEDGER_MATCHED" and rc["destination_id"] == CH
    assert _ledger(c, aid)[-2:] == ["REQUESTED", "SENT"]
    sent = [s for s in mock.sent if s["key"].startswith(f"wa:{job['job_id']}")]
    assert len(sent) == 1
    again = _exec(c, job["job_id"]).json()
    assert again["state"] == "PUBLISHED" and again["version"] == ex["version"]
    dup = _submit(c, aid, sha=sha)
    assert dup.status_code == 409 and dup.json()["error_code"] == "DUPLICATE_PUBLICATION"
    assert len([s for s in mock.sent if s["key"].startswith(f"wa:{job['job_id']}")]) == 1
    # media: the asset bytes are verified and sent by hash
    img = os.urandom(200)
    msha = env["assets"].add(img)
    mj = _submit(c, aid, sha=msha, content=_content("caption", media_type="image", media_sha256=msha)).json()
    assert _exec(c, mj["job_id"]).json()["state"] == "PUBLISHED"
    assert mock.sent[-1]["media_sha256"] == msha
    assert _real_publish_rows(admin_engine) == 0


# ---- ambiguity -----------------------------------------------------------------------------------------------
def test_ambiguous_send_reconcile_hold_and_no_switch_until_resolved(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _wa_account(admin_engine, "m39wa-ambiguous")
    _experimental(c, mock, aid)
    job = _submit(c, aid, sha=env["assets"].add(os.urandom(64))).json()
    mock.next_send.append({"outcome": "AMBIGUOUS", "code": "SEND_TIMEOUT"})
    ex = _exec(c, job["job_id"]).json()
    assert ex["state"] == "RECONCILE_REQUIRED" and ex["last_code"] == "GATEWAY_SEND_TIMEOUT"
    blind = _exec(c, job["job_id"])
    assert blind.status_code == 409 and blind.json()["error_code"] == "RECONCILIATION_REQUIRED"
    sw = c.post(f"{W}/accounts/{aid}/lease/switch", headers=H, json={"engine": "wwebjs",
                                                                     "reason": "operator switch during ambiguity"})
    assert sw.status_code == 409 and sw.json()["error_code"] == "AMBIGUOUS_SEND_UNRESOLVED"
    assert "engine.switch_refused" in [e["event"] for e in c.get(f"{W}/accounts/{aid}/events", headers=H).json()["items"]]
    # the gateway cannot tell: HOLD for a human (never resent)
    mock.next_lookup.append({"found": None, "code": "NOT_FOUND_IN_RECENT_HISTORY"})
    held = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/reconcile", headers=H_PUB).json()
    assert held["state"] == "RECONCILE_REQUIRED" and held["last_code"].startswith("RECONCILE_UNRESOLVED:HOLD_FOR_HUMAN")
    assert _ledger(c, aid)[-1] == "RECONCILE_UNRESOLVED_HOLD"
    assert c.get(f"{W}/accounts/{aid}/lease", headers=H).json()["unresolved_ambiguous"] == [f"wa:{job['job_id']}:1"]
    mock.next_lookup.append({"found": True, "message_id": "MSG-RECONCILED"})
    done = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/reconcile", headers=H_PUB).json()
    assert done["state"] == "PUBLISHED" and done["platform_ref"] == "MSG-RECONCILED"
    assert len([s for s in mock.sent if s["key"].startswith(f"wa:{job['job_id']}")]) == 1  # sent once, never twice
    assert c.get(f"{W}/accounts/{aid}/lease", headers=H).json()["unresolved_ambiguous"] == []


def test_human_resolution_supersedes_explicitly_then_switch_moves_the_fence(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _wa_account(admin_engine, "m39wa-resolve")
    _experimental(c, mock, aid)
    job = _submit(c, aid, sha=env["assets"].add(os.urandom(64))).json()
    mock.next_send.append({"outcome": "AMBIGUOUS", "code": "ENGINE_ERROR_TypeError"})
    _exec(c, job["job_id"])
    said = {"published": False, "reason": "checked the test channel: the update is not there"}
    r = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/resolve", headers=H_PUB, json=said)
    assert r.status_code == 409 and r.json()["error_code"] == "SAME_PERSON", r.text  # this person started the send
    r = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/resolve", headers=H_PUB2, json=said)
    assert r.status_code == 200 and r.json()["state"] == "FAILED_RETRYABLE", r.text
    assert c.get(f"{W}/accounts/{aid}/lease", headers=H).json()["unresolved_ambiguous"] == []
    again = _exec(c, job["job_id"]).json()
    assert again["state"] == "PUBLISHED", again
    assert "HUMAN_RESOLVED" in _ledger(c, aid)
    gw = mock.ledger[(T1, aid, f"wa:{job['job_id']}:1")]
    assert gw["superseded_by"] == f"wa:{job['job_id']}:2"
    # switching now: human + reason, audited, fence 1 -> 2; the old engine's fence is refused by the gateway
    assert c.post(f"{W}/accounts/{aid}/lease/switch", headers=H, json={"engine": "wwebjs", "reason": "short"}
                  ).status_code == 422
    assert c.post(f"{W}/accounts/{aid}/lease/switch", headers=H_ABOT,
                  json={"engine": "wwebjs", "reason": "automation wants to switch"}).status_code == 403
    sw = c.post(f"{W}/accounts/{aid}/lease/switch", headers=H, json={"engine": "wwebjs",
                                                                     "reason": "planned engine comparison test"})
    assert sw.status_code == 200, sw.text
    assert sw.json()["engine"] == "wwebjs" and sw.json()["lease"]["fence"] == 2
    with pytest.raises(Exception) as e:
        mock.call("POST", "/v1/send", {"tenant_id": T1, "account_id": aid, "engine": "baileys", "fence": 1,
                                       "idempotency_key": "wa:stale:1", "destination": {"id": CH, "type": "channel"},
                                       "kind": "text", "text": "stale holder"})
    assert getattr(e.value, "code", "") == "FENCE_STALE"
    # the new engine is not connected yet: the next job falls back to the manual work order (nothing sent)
    j2 = _submit(c, aid, sha=env["assets"].add(os.urandom(64))).json()
    ex2 = _exec(c, j2["job_id"]).json()
    assert ex2["last_code"] == "MANUAL_WORK_ORDER_ISSUED"
    assert c.get(f"{W}/accounts/{aid}/ledger", headers=H).json()["items"][0]["code"] == "ENGINE_NONE"


# ---- enforcement ---------------------------------------------------------------------------------------------
def test_enforcement_signal_blocks_every_engine_and_never_by_switching(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _wa_account(admin_engine, "m39wa-enforce")
    _experimental(c, mock, aid)
    job = _submit(c, aid, sha=env["assets"].add(os.urandom(64))).json()
    mock.next_send.append({"outcome": "FAILED", "code": "RATE_LIMITED", "signal": "RATE_LIMITED"})
    ex = _exec(c, job["job_id"]).json()
    assert ex["state"] == "HELD" and ex["last_code"] == "ACCOUNT_ENFORCEMENT_BLOCK"
    acct = c.get(f"{W}/accounts/{aid}", headers=H).json()
    assert acct["blocked"] == "RATE_LIMITED"
    sw = c.post(f"{W}/accounts/{aid}/lease/switch", headers=H, json={"engine": "wwebjs",
                                                                     "reason": "try the other engine instead"})
    assert sw.status_code == 423 and sw.json()["error_code"] == "ACCOUNT_BLOCKED"
    assert c.post(f"{W}/accounts/{aid}/connect", headers=H).json()["error_code"] == "ACCOUNT_BLOCKED"
    # a new job takes the human manual path (official app), never another engine
    j2 = _submit(c, aid, sha=env["assets"].add(os.urandom(64))).json()
    assert _exec(c, j2["job_id"]).json()["last_code"] == "MANUAL_WORK_ORDER_ISSUED"
    assert c.get(f"{W}/accounts/{aid}/ledger", headers=H).json()["items"][0]["code"] == \
        "ENFORCEMENT_BLOCK_ALL_ENGINES"
    # clearing needs a human review
    assert c.post(f"{W}/accounts/{aid}/enforcement/clear", headers=H_ABOT, json={"reason": "auto"}).status_code == 403
    cl = c.post(f"{W}/accounts/{aid}/enforcement/clear", headers=H, json={"reason": "human review of the test"})
    assert cl.status_code == 200 and cl.json()["blocked"] is None


def test_gateway_signal_is_pulled_from_the_audit_outbox(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _wa_account(admin_engine, "m39wa-outbox")
    _experimental(c, mock, aid)
    mock.signal(T1, aid, "ENFORCEMENT_TOS_BLOCK")
    st = c.get(f"{W}/accounts/{aid}/status", headers=H).json()
    assert st["blocked"] == "ENFORCEMENT_TOS_BLOCK"
    evs = c.get(f"{W}/accounts/{aid}/events", headers=H).json()["items"]
    assert any(e["source"] == "gateway" and e["event"] == "enforcement.blocked" for e in evs)
    n = len(evs)
    c.get(f"{W}/accounts/{aid}/status", headers=H)  # a second pull does not duplicate gateway events
    assert len([e for e in c.get(f"{W}/accounts/{aid}/events", headers=H).json()["items"]
                if e["source"] == "gateway"]) == len([e for e in evs if e["source"] == "gateway"])
    assert n > 0


# ---- kill switch / takeover ----------------------------------------------------------------------------------
def test_kill_switch_holds_every_send_until_released(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _wa_account(admin_engine, "m39wa-kill")
    _experimental(c, mock, aid)
    assert c.post(f"{W}/kill-switch", headers=H_PUB, json={"scope": "account", "account_id": aid, "engaged": True,
                                                           "reason": "x y z"}).status_code == 403
    k = c.post(f"{W}/kill-switch", headers=H, json={"scope": "account", "account_id": aid, "engaged": True,
                                                    "reason": "operator stop"})
    assert k.status_code == 200 and k.json()["pushed_to_gateway"] == [aid]
    assert (T1, aid) in mock.kill_accounts
    job = _submit(c, aid, sha=env["assets"].add(os.urandom(64))).json()
    ex = _exec(c, job["job_id"]).json()
    assert ex["state"] == "HELD" and ex["last_code"] == "ACCOUNT_KILL_SWITCH"
    assert c.post(f"{W}/kill-switch", headers=H, json={"scope": "tenant", "engaged": True, "reason": "tenant stop attempt"}
                  ).status_code == 403  # a brand-scoped admin cannot stop the whole tenant
    c.post(f"{W}/kill-switch", headers=H, json={"scope": "account", "account_id": aid, "engaged": False,
                                                "reason": "operator release"})
    assert _exec(c, job["job_id"]).json()["state"] == "PUBLISHED"
    t = c.post(f"{W}/kill-switch", headers=H_TADMIN, json={"scope": "tenant", "engaged": True,
                                                           "reason": "tenant-wide stop"})
    assert t.status_code == 200
    try:
        j2 = _submit(c, aid, sha=env["assets"].add(os.urandom(64))).json()
        assert _exec(c, j2["job_id"]).json()["last_code"] == "ACCOUNT_KILL_SWITCH"
    finally:
        c.post(f"{W}/kill-switch", headers=H_TADMIN, json={"scope": "tenant", "engaged": False, "reason": "tenant release"})


def test_takeover_fence_holds_automated_whatsapp_jobs(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _wa_account(admin_engine, "m39wa-takeover")
    _experimental(c, mock, aid)
    queued = _submit(c, aid, sha=env["assets"].add(os.urandom(64)), headers=H_BOT).json()
    assert queued["automated"] is True
    with admin_engine.begin() as a:
        a.execute(text("UPDATE brand_takeovers SET fence=fence+1, active=true, taken_by='human-1', reason='test',"
                       " taken_at=now(), version=version+1 WHERE tenant_id=:t AND brand_id=:b"), {"t": T1, "b": B})
    try:
        ex = _exec(c, queued["job_id"], headers=H_BOT).json()
        assert ex["state"] == "HELD" and ex["last_code"] == "TAKEOVER_ACTIVE"
    finally:
        with admin_engine.begin() as a:
            a.execute(text("UPDATE brand_takeovers SET active=false, released_by='human-1', released_at=now(),"
                           " version=version+1 WHERE tenant_id=:t AND brand_id=:b"), {"t": T1, "b": B})
    ex2 = _exec(c, queued["job_id"], headers=H_BOT).json()
    assert ex2["state"] == "HELD" and ex2["last_code"] == "TAKEOVER_FENCED"
    assert not any(s["key"].startswith(f"wa:{queued['job_id']}") for s in mock.sent)


# ---- leases --------------------------------------------------------------------------------------------------
def test_lease_uniqueness_fence_monotonic_and_heartbeat(env, admin_engine, db, settings):
    c, mock = env["client"], env["mock"]
    aid = _wa_account(admin_engine, "m39wa-lease")
    _experimental(c, mock, aid)
    store: WhatsAppGatewayStore = env["services"].whatsapp
    with db.scoped(T1, B) as conn:
        first = store.lease_row(conn, T1, aid)
        hb = store.acquire(conn, T1, B, aid, "baileys", "worker-1")  # same engine while live: heartbeat, same fence
        assert hb["fence"] == first["fence"] and hb["expires_at"] >= first["expires_at"]
        with pytest.raises(WhatsAppError) as e:
            store.acquire(conn, T1, B, aid, "wwebjs", "worker-2")
        assert e.value.code == "LEASE_HELD"
    with pytest.raises(IntegrityError):  # exactly one lease row per account
        with admin_engine.begin() as a:
            a.execute(text("INSERT INTO whatsapp_engine_leases (lease_id, tenant_id, brand_id, account_id, engine,"
                           " fence, holder, acquired_at, heartbeat_at, expires_at) VALUES (:l, :t, :b, :a, 'wwebjs',"
                           " 9, 'rogue', now(), now(), now() + interval '1 hour')"),
                      {"l": uuid.uuid4(), "t": T1, "b": B, "a": aid})
    with pytest.raises(DBAPIError):  # the fence never goes back
        with admin_engine.begin() as a:
            a.execute(text("UPDATE whatsapp_engine_leases SET fence=0 WHERE account_id=:a"), {"a": aid})
    with pytest.raises(DBAPIError):  # a new engine needs a new fence
        with admin_engine.begin() as a:
            a.execute(text("UPDATE whatsapp_engine_leases SET engine='wwebjs' WHERE account_id=:a"), {"a": aid})
    # expiry: after the TTL another engine may take it, with a higher fence
    later = WhatsAppGatewayStore(db, settings, store.config, mock,
                                 clock=lambda: datetime.now(timezone.utc) + timedelta(hours=1))
    with db.scoped(T1, B) as conn:
        taken = later.acquire(conn, T1, B, aid, "wwebjs", "worker-2")
    assert taken["engine"] == "wwebjs" and taken["fence"] == first["fence"] + 1
    rel = c.post(f"{W}/accounts/{aid}/lease/release", headers=H)
    assert rel.status_code == 200 and rel.json()["lease"]["active"] is False


def test_append_only_ledger_and_events(env, admin_engine):
    with admin_engine.connect() as a:
        n = a.execute(text("SELECT count(*) FROM whatsapp_send_ledger")).scalar_one()
    assert n > 0
    for stmt in ("UPDATE whatsapp_send_ledger SET state='SENT'", "DELETE FROM whatsapp_send_ledger",
                 "TRUNCATE whatsapp_send_ledger", "UPDATE whatsapp_gateway_events SET code='X'"):
        with pytest.raises(DBAPIError):
            with admin_engine.begin() as a:
                a.execute(text(stmt))


# ---- isolation / production / revoke -------------------------------------------------------------------------
def test_cross_tenant_denial(env, admin_engine, db):
    c = env["client"]
    aid = "m39wa-send"
    for method, path in (("get", f"{W}/accounts/{aid}"), ("post", f"{W}/accounts/{aid}/connect"),
                         ("post", f"{W}/accounts/{aid}/qr"), ("get", f"{W}/accounts/{aid}/ledger"),
                         ("get", f"{W}/accounts/{aid}/status")):
        r = getattr(c, method)(path, headers=H_T2)
        assert r.status_code == 404, (path, r.text)
    sw = c.post(f"{W}/accounts/{aid}/lease/switch", headers=H_T2, json={"engine": "wwebjs",
                                                                        "reason": "cross tenant attempt"})
    assert sw.status_code == 404
    with db.scoped(T2) as conn:  # forced RLS: tenant B sees none of tenant A's rows
        for t in ("whatsapp_gateway_accounts", "whatsapp_engine_leases", "whatsapp_send_ledger",
                  "whatsapp_gateway_events", "whatsapp_gateway_kill_switches"):
            assert conn.execute(text(f"SELECT count(*) FROM {t} WHERE tenant_id=:t"), {"t": T1}).scalar_one() == 0
    assert c.get(f"{W}/accounts", headers=H_T2).json()["items"] == []
    assert c.get(f"{W}/accounts/{aid}", headers=H_CL).status_code == 403


def test_production_hard_disables_the_experimental_engines(env, admin_engine, db, settings):
    c, mock = env["client"], env["mock"]
    aid = _wa_account(admin_engine, "m39wa-prod")
    _experimental(c, mock, aid)  # configured in the sandbox ...
    prod = wc.load_whatsapp_config({"BN_ENV": "production"}.get)
    with pytest.raises(wc.WhatsAppConfigError):
        build_services(db, settings, whatsapp_transport=mock,
                       whatsapp_config=wc.load_whatsapp_config({"BN_ENV": "production",
                                                                "BN_WHATSAPP_GATEWAY_ENABLED": "1"}.get))
    store = WhatsAppGatewayStore(db, settings, prod, mock)
    adapter = WhatsAppAdapter(db, store, env["assets"])
    p = Principal("actor-wa-admin", frozenset({"tenant_admin"}), Scope(tenant_id=T1, brand_id=B, property_id=None),
                  human=True)
    for fn in (lambda: store.connect(p, aid), lambda: store.switch_engine(p, aid, "wwebjs", "production attempt"),
               lambda: store.configure(p, aid, mode="experimental", engine="baileys", test_account=True,
                                       destination_id=CH, destination_type="channel", reason="prod")):
        with pytest.raises(WhatsAppError) as e:
            fn()
        assert e.value.code == "HARD_DISABLED_IN_PRODUCTION"
    # ... but in production the adapter routes even an experimental account to the manual work order
    with db.scoped(T1, B) as conn:
        u = adapter._update(_content())
        from brain_nexus.publishing.engine.contracts import DeliveryContext

        ctx = DeliveryContext(tenant_id=T1, brand_id=B, property_id=P_STD, account_id=aid, job_id=str(uuid.uuid4()),
                              attempt=1, asset_sha256="0" * 64, content=_content(), format="channel_update",
                              actor_id="t")
        assert adapter._route(conn, ctx, u) == ("manual", "HARD_DISABLED_IN_PRODUCTION")


def test_revoke_releases_the_lease_and_reverts_to_manual(env, admin_engine):
    c, mock = env["client"], env["mock"]
    aid = _wa_account(admin_engine, "m39wa-revoke")
    _experimental(c, mock, aid)
    assert c.post(f"{W}/accounts/{aid}/revoke", headers=H_PUB, json={"reason": "nope"}).status_code == 403
    r = c.post(f"{W}/accounts/{aid}/revoke", headers=H, json={"reason": "test account retired"})
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["connection_state"] == "revoked" and v["mode"] == "manual" and v["lease"]["active"] is False
    assert mock.accounts[(T1, aid)]["state"] == "revoked"
    job = _submit(c, aid, sha=env["assets"].add(os.urandom(64))).json()
    assert _exec(c, job["job_id"]).json()["last_code"] == "MANUAL_WORK_ORDER_ISSUED"
    assert _real_publish_rows(admin_engine) == 0


def test_t082_an_old_worker_that_lost_its_lease_can_neither_send_nor_write(env, admin_engine, db, settings):
    """RC4 T082. The old worker is alive but late: its lease expired, another worker took over, and only then it wakes up."""
    from brain_nexus.media.media_jobs import MediaJobStore
    from brain_nexus.publishing.whatsapp.transport import GatewayCallError

    c, mock = env["client"], env["mock"]
    aid = _wa_account(admin_engine, "m39wa-t082")
    _experimental(c, mock, aid)
    store: WhatsAppGatewayStore = env["services"].whatsapp
    with db.scoped(T1, B) as conn:
        old = store.acquire(conn, T1, B, aid, "baileys", "worker-1")
    observe = {"tenant_id": T1, "account_id": aid, "engine": "baileys"}
    mock.call("POST", "/v1/lease/observe", {**observe, "fence": old["fence"]})
    later = WhatsAppGatewayStore(db, settings, store.config, mock,
                                 clock=lambda: datetime.now(timezone.utc) + timedelta(hours=1))
    with db.scoped(T1, B) as conn:
        new = later.acquire(conn, T1, B, aid, "wwebjs", "worker-2")
    assert new["fence"] == old["fence"] + 1
    mock.call("POST", "/v1/lease/observe", {**observe, "engine": "wwebjs", "fence": new["fence"]})
    sent = len(mock.sent)
    send = {**observe, "fence": old["fence"], "idempotency_key": f"t082-{uuid.uuid4()}", "kind": "text", "text": "late",
            "destination": {"type": "channel", "id": CH}}
    for path, body in (("/v1/lease/observe", {**observe, "fence": old["fence"]}), ("/v1/send", send)):
        with pytest.raises(GatewayCallError) as e:
            mock.call("POST", path, body)
        assert e.value.code == "FENCE_STALE"
    with db.scoped(T1, B) as conn, pytest.raises(WhatsAppError) as held:
        later.acquire(conn, T1, B, aid, "baileys", "worker-1")
    assert held.value.code == "LEASE_HELD" and len(mock.sent) == sent
    with admin_engine.connect() as conn:  # exactly one lease, the new one
        assert [tuple(r) for r in conn.execute(text("SELECT fence, holder FROM whatsapp_engine_leases WHERE account_id=:a"),
                                               {"a": aid})] == [(new["fence"], "worker-2")]

    # the same for a job record: attempt 1 was given up and attempt 2 runs; what attempt 1 still reports is ignored
    jobs, claim = MediaJobStore(db), {"job_type": "production_render", "idempotency_key": f"t082-{uuid.uuid4()}",
                                      "params": {}, "request_sha": "0" * 64, "actor_id": "test", "correlation_id": "t082"}
    first, _ = jobs.claim(T1, B, **claim)
    jid = first["job_id"]
    jobs.finalize(T1, B, jid, 1, state="FAILED", error_code="HEARTBEAT_TIMEOUT", worker_identity="worker-1")
    second, how = jobs.claim(T1, B, **claim, retry=True)
    assert (second["attempt"], how) == (2, "requeued")
    jobs.mark_running(T1, B, jid, 2, activity_attempt=1, worker_identity="worker-2", stage="render", progress=40, actor="t")
    jobs.mark_running(T1, B, jid, 1, activity_attempt=1, worker_identity="worker-1", stage="late", progress=90, actor="t")
    jobs.finalize(T1, B, jid, 1, state="SUCCEEDED", output={"late": True}, output_sha256="f" * 64,
                  worker_identity="worker-1")
    now = jobs.get(T1, B, jid)
    assert (now["state"], now["attempt"], now["worker_identity"], now["stage"], now["progress_pct"], now["output"]) == \
        ("RUNNING", 2, "worker-2", "render", 40, None)
    jobs.finalize(T1, B, jid, 2, state="FAILED", error_code="TEST_DONE")  # leave no running job behind
