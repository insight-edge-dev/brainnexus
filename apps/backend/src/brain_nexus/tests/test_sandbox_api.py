"""Sandbox API tests (/sandbox/v1 PROTOTYPE): auth, scope, idempotency, approvals,
synthetic markers, spend cap 0, audit chain, content-request lifecycle."""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests.conftest import B1, B2, B3, P_REG, P_STD, T1, T2, TOKEN_TABLE, TOKENS, insert_approval

OP = secrets.token_urlsafe(32)
APPROVER = secrets.token_urlsafe(32)
BRAND_APPROVER = secrets.token_urlsafe(32)
PLATFORM = secrets.token_urlsafe(32)
EXTENDED = {
    **TOKEN_TABLE,
    OP: {"actor_id": "actor-op", "roles": ["publisher", "sandbox_approver"], "tenant_id": T1,
         "brand_id": None, "property_id": None},
    APPROVER: {"actor_id": "actor-sandbox-approver", "roles": ["sandbox_approver"], "tenant_id": T1,
               "brand_id": B1, "property_id": P_STD},
    PLATFORM: {"actor_id": "actor-platform", "roles": ["platform_admin"], "tenant_id": "platform-operator", "brand_id": None, "human": True},
    BRAND_APPROVER: {"actor_id": "actor-brand-approver", "roles": ["sandbox_approver"], "tenant_id": T1,
                     "brand_id": B2, "property_id": None},
}

H_PUB = {"Authorization": f"Bearer {TOKENS['publisher']}"}       # T1 / B1 / P_STD
H_OP = {"Authorization": f"Bearer {OP}"}                         # T1 / tenant-wide
H_APP = {"Authorization": f"Bearer {APPROVER}"}                  # T1 / B1 / P_STD, sandbox_approver
H_T2 = {"Authorization": f"Bearer {TOKENS['publisher_t2']}"}     # T2 / B3
H_BRAND_APP = {"Authorization": f"Bearer {BRAND_APPROVER}"}      # T1 / B2, sandbox_approver


@pytest.fixture(scope="module")
def client(db, settings):
    authn = DevTokenAuthenticator(EXTENDED)
    return TestClient(create_app(settings=settings, db=db, authn=authn))


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


def test_healthz_and_system_health(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["live_side_effects"] is False
    r = client.get("/sandbox/v1/system/health")
    assert r.status_code == 200
    b = r.json()
    assert b["production"] == "HOLD" and b["live_publishing"] is False
    assert b["paid_usage"] is False and b["spend_cap_minor"] == 0
    assert b["status"] in ("ok", "degraded") and "checked_at" in b
    parts = ("database", "temporal", "objectstore", "worker_heartbeat", "watchdog_last_seen")
    assert {b[k] for k in parts} == {None}  # Mission 45: the parts are named to a platform administrator only
    assert client.get("/sandbox/v1/system/health", headers=H_OP).json()["database"] is None
    whole = client.get("/sandbox/v1/system/health", headers={"Authorization": f"Bearer {PLATFORM}"}).json()
    assert whole["database"] == "ok" and all(isinstance(whole[k], str) for k in parts[:4])


@pytest.mark.parametrize("path", ["/sandbox/v1/context", "/sandbox/v1/brands", "/sandbox/v1/channels",
                                  "/sandbox/v1/approvals", "/sandbox/v1/spend", "/sandbox/v1/audit",
                                  "/sandbox/v1/receipts", "/sandbox/v1/calendar", "/sandbox/v1/agents",
                                  "/sandbox/v1/content-requests", "/sandbox/v1/workflows/executions"])
def test_requires_bearer_token(client, path):
    r = client.get(path)
    assert r.status_code == 401
    b = r.json()
    assert b["error_code"] == "UNAUTHENTICATED"
    assert set(b) == {"error_code", "message", "correlation_id", "retryable", "details"}
    assert r.headers.get("X-Correlation-ID") == b["correlation_id"]


def test_correlation_id_echoed(client):
    r = client.get("/sandbox/v1/context", headers={**H_OP, "X-Correlation-ID": "corr-test-123"})
    assert r.status_code == 200
    assert r.headers["X-Correlation-ID"] == "corr-test-123"


def test_context_and_brand_scope(client):
    r = client.get("/sandbox/v1/context", headers=H_OP)
    assert r.status_code == 200
    ctx = r.json()
    assert ctx["actor_id"] == "actor-op" and "sandbox_approver" in ctx["roles"]
    assert any(s["brand_id"] == B1 for s in ctx["scopes"])
    r = client.get("/sandbox/v1/brands", headers=H_PUB)
    assert r.status_code == 200
    ids = [b["brand_id"] for b in r.json()["items"]]
    assert ids == [B1]
    r = client.get("/sandbox/v1/brands", headers=H_OP)
    assert {b["brand_id"] for b in r.json()["items"]} >= {B1, B2}
    assert B3 not in {b["brand_id"] for b in r.json()["items"]}


def test_channels_planning_scope_and_live_off(client):
    r = client.get("/sandbox/v1/channels?limit=100", headers=H_PUB)
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 19
    assert sum(1 for c in items if c["platform"] == "whatsapp") == 7
    assert sum(1 for c in items if c["platform"] == "youtube") == 3
    assert all(c["live_enabled"] is False for c in items)
    assert all(c["planning_scope"] for c in items if c["platform"] in {"whatsapp", "youtube"})
    assert not any(c["planning_scope"] for c in items if c["platform"] not in {"whatsapp", "youtube"})
    assert [c["state"] for c in items if c["platform"] == "website"] == ["PENDING_OWNER_DECISION"]


def test_pagination_limit_validation(client):
    r = client.get("/sandbox/v1/channels?limit=101", headers=H_PUB)
    assert r.status_code == 422 and r.json()["error_code"] == "VALIDATION_FAILED"
    r = client.get("/sandbox/v1/channels?limit=5", headers=H_PUB)
    assert r.status_code == 200
    b = r.json()
    assert len(b["items"]) == 5 and b["next_cursor"] == "5"
    r2 = client.get(f"/sandbox/v1/channels?limit=5&cursor={b['next_cursor']}", headers=H_PUB)
    assert r2.status_code == 200 and r2.json()["items"][0]["channel_id"] != b["items"][0]["channel_id"]


def test_spend_zero_real_cap_and_synthetic(client):
    r = client.get("/sandbox/v1/spend", headers=H_OP)
    assert r.status_code == 200
    b = r.json()
    assert b["spend_cap_minor"] == 0 and b["real_cap_microcredits"] == 0 and b["synthetic"] is True
    assert all(p["synthetic"] is True for p in b["providers"])
    openai = next(p for p in b["providers"] if p["provider_id"] == "text and picture service")  # said in words to a client
    assert openai["cap_microcredits"] == 0 and openai["kind"] == "real"


def test_audit_chain_valid_and_scope_filtered(client):
    r = client.get("/sandbox/v1/audit?limit=100", headers=H_PUB)
    assert r.status_code == 200
    b = r.json()
    assert b["chain_valid"] is True and b["chain_reason"] == "ok"
    assert all(i["brand_id"] in (None, B1) for i in b["items"])


def test_audit_newest_first_starts_with_the_last_event(client, db, settings):
    from brain_nexus.core import audit

    for n in range(2):
        with db.scoped(T1, B1) as c:
            audit.append(c, settings.audit_hmac_key, settings.audit_key_id, audit.audit_envelope(
                tenant_id=T1, brand_id=B1, property_id=None, actor_id="actor-op", event_type="approval.decided", task_id="T05",
                correlation_id=f"newest-{n}", idempotency_key=str(uuid.uuid4()), payload_ref="brand:x"))

    def page(**q):
        r = client.get("/sandbox/v1/audit", params={"limit": 100, **q}, headers=H_PUB)
        assert r.status_code == 200 and r.json()["chain_valid"] is True
        return r.json()

    old, cur = [], None  # every page of the record, the oldest first
    while True:
        b = page(**({"cursor": cur} if cur else {}))
        old += b["items"]
        cur = b["next_cursor"]
        if not cur:
            break
    new = page(newest_first="true")["items"]
    assert old and new[0]["chain_index"] >= old[-1]["chain_index"]
    assert [i["chain_index"] for i in new] == sorted((i["chain_index"] for i in new), reverse=True)


def test_approvals_list_and_decision_rules(client, admin_engine):
    appr_id = insert_approval(admin_engine, subject_ref="sandbox:content:test-item",
                              asset_sha256="e" * 64, risk_class="standard", property_id=P_STD,
                              decision="PENDING")
    r = client.get("/sandbox/v1/approvals", headers=H_APP)
    assert r.status_code == 200
    row = next(i for i in r.json()["items"] if i["approval_id"] == str(appr_id))
    assert row["kind"] == "content" and row["decision"] == "PENDING" and row["synthetic"] is True

    # non-approver denied
    r = client.post(f"/sandbox/v1/approvals/{appr_id}/decision", headers={**H_PUB, **_idem()},
                    json={"decision": "approve", "asset_hash": "e" * 64, "note": "ok"})
    assert r.status_code == 403 and r.json()["error_code"] == "FORBIDDEN"

    # wrong hash -> 409
    r = client.post(f"/sandbox/v1/approvals/{appr_id}/decision", headers={**H_APP, **_idem()},
                    json={"decision": "approve", "asset_hash": "0" * 64})
    assert r.status_code == 409 and r.json()["error_code"] == "ASSET_HASH_MISMATCH"

    # unknown field -> 422
    r = client.post(f"/sandbox/v1/approvals/{appr_id}/decision", headers={**H_APP, **_idem()},
                    json={"decision": "approve", "asset_hash": "e" * 64, "extra_field": 1})
    assert r.status_code == 422 and r.json()["error_code"] == "VALIDATION_FAILED"

    # missing idempotency key -> 400
    r = client.post(f"/sandbox/v1/approvals/{appr_id}/decision", headers=H_APP,
                    json={"decision": "approve", "asset_hash": "e" * 64})
    assert r.status_code == 400 and r.json()["error_code"] == "IDEMPOTENCY_KEY_REQUIRED"

    # approve with idempotent replay
    h = {**H_APP, **_idem()}
    body = {"decision": "approve", "asset_hash": "e" * 64, "note": "sandbox ok"}
    r1 = client.post(f"/sandbox/v1/approvals/{appr_id}/decision", headers=h, json=body)
    assert r1.status_code == 200
    b = r1.json()
    assert b["decision"] == "GO" and b["approver_kind"] == "SANDBOX_SYNTHETIC" and b["synthetic"] is True
    assert b["receipt"]["synthetic"] is True and b["receipt"]["delivery"] == "SANDBOX_NO_EXTERNAL_CALL"
    r2 = client.post(f"/sandbox/v1/approvals/{appr_id}/decision", headers=h, json=body)
    assert r2.status_code == 200 and r2.json() == b
    r3 = client.post(f"/sandbox/v1/approvals/{appr_id}/decision", headers=h,
                     json={**body, "note": "different body"})
    assert r3.status_code == 409 and r3.json()["error_code"] == "IDEMPOTENCY_CONFLICT"
    with admin_engine.connect() as c:
        row = c.execute(text("SELECT decision, approver_kind, approver_id FROM approvals WHERE approval_id=:a"),
                        {"a": appr_id}).one()
    assert row == ("GO", "SANDBOX_SYNTHETIC", "actor-sandbox-approver")


def test_signal_approval_always_hold(client, admin_engine):
    sig = insert_approval(admin_engine, subject_ref="sandbox:signal:daily-buy-sell",
                          asset_sha256="f" * 64, risk_class="regulated", property_id=P_STD,
                          decision="PENDING")
    r = client.post(f"/sandbox/v1/approvals/{sig}/decision", headers={**H_APP, **_idem()},
                    json={"decision": "approve", "asset_hash": "f" * 64})
    assert r.status_code == 409 and r.json()["error_code"] == "SIGNAL_HOLD"


def test_cross_brand_approval_decision_denied(client, admin_engine):
    a = insert_approval(admin_engine, brand_id=B2, property_id=None, subject_ref="sandbox:content:b2",
                        asset_sha256="1" * 64, risk_class="standard", decision="PENDING")
    r = client.post(f"/sandbox/v1/approvals/{a}/decision", headers={**H_BRAND_APP, **_idem()},
                    json={"decision": "approve", "asset_hash": "1" * 64})
    assert r.status_code == 200
    a2 = insert_approval(admin_engine, brand_id=B1, property_id=P_STD, subject_ref="sandbox:content:b1",
                         asset_sha256="2" * 64, risk_class="standard", decision="PENDING")
    r = client.post(f"/sandbox/v1/approvals/{a2}/decision", headers={**H_BRAND_APP, **_idem()},
                    json={"decision": "approve", "asset_hash": "2" * 64})
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"


def _create_body(**over):
    base = {"brand_id": B1, "property_id": P_STD, "platform": "whatsapp",
            "channel_id": f"{B1}-whatsapp-1", "brief": "Weekly explainer on index funds for beginners",
            "format": "text"}
    base.update(over)
    return base


def test_content_request_scope_validation_and_unknown_fields(client):
    r = client.post("/sandbox/v1/content-requests", headers={**H_PUB, **_idem()},
                    json=_create_body(brand_id=B2, property_id=None))
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
    r = client.post("/sandbox/v1/content-requests", headers={**H_PUB, **_idem()},
                    json=_create_body(platform="instagram"))
    assert r.status_code == 403 and r.json()["error_code"] == "PLATFORM_DISABLED"
    r = client.post("/sandbox/v1/content-requests", headers={**H_PUB, **_idem()},
                    json={**_create_body(), "unknown_field": 1})
    assert r.status_code == 422 and r.json()["error_code"] == "VALIDATION_FAILED"
    r = client.post("/sandbox/v1/content-requests", headers=H_PUB, json=_create_body())
    assert r.status_code == 400 and r.json()["error_code"] == "IDEMPOTENCY_KEY_REQUIRED"


def test_content_request_lifecycle_and_idempotency(client, admin_engine):
    h = {**H_PUB, **_idem(), "X-Correlation-ID": "corr-content-1"}
    body = _create_body()
    r1 = client.post("/sandbox/v1/content-requests", headers=h, json=body)
    assert r1.status_code == 202, r1.text
    created = r1.json()
    assert created["synthetic"] is True and created["status"] == "APPROVAL_PENDING"
    assert created["workflow_id"].startswith("sandbox-content-")
    r2 = client.post("/sandbox/v1/content-requests", headers=h, json=body)
    assert r2.status_code == 202 and r2.json()["request_id"] == created["request_id"]
    r3 = client.post("/sandbox/v1/content-requests", headers=h, json={**body, "brief": "different"})
    assert r3.status_code == 409 and r3.json()["error_code"] == "IDEMPOTENCY_CONFLICT"

    req_id = created["request_id"]
    r = client.get(f"/sandbox/v1/content-requests/{req_id}", headers=H_PUB)
    assert r.status_code == 200
    rec = r.json()
    assert rec["draft"] and rec["synthetic"] is True
    assert rec["correlation_id"] == "corr-content-1"
    assert len(rec["steps"]) >= 4 and all(s["status"] in {"COMPLETED", "PENDING"} for s in rec["steps"])
    assert rec["approval"]["status"] == "PENDING" and rec["approval"]["asset_hash"]
    asset_id = rec["assets"][0]

    r = client.get(f"/sandbox/v1/media/{asset_id}", headers=H_PUB)
    assert r.status_code == 200
    meta = r.json()
    assert meta["synthetic"] is True and meta["mime"] == "text/plain"
    r = client.get(f"/sandbox/v1/media/{asset_id}/content", headers=H_PUB)
    assert r.status_code == 200 and r.text == rec["draft"]
    # cross-tenant media access denied
    r = client.get(f"/sandbox/v1/media/{asset_id}", headers=H_T2)
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"

    # workflow executions recorded
    r = client.get("/sandbox/v1/workflows/executions", headers=H_PUB)
    assert r.status_code == 200 and any(w["id"] == created["workflow_id"] for w in r.json()["items"])

    # sandbox approval of the workflow approval produces a mock receipt only
    r = client.post(f"/sandbox/v1/approvals/{rec['approval']['approval_id']}/decision",
                    headers={**H_APP, **_idem()},
                    json={"decision": "approve", "asset_hash": rec["approval"]["asset_hash"]})
    assert r.status_code == 200, r.text
    dec = r.json()
    assert dec["receipt"]["synthetic"] is True
    assert dec["receipt"]["delivery"] == "SANDBOX_NO_EXTERNAL_CALL"


def test_brand_boundary_on_content_request_get(client, admin_engine):
    with admin_engine.connect() as c:
        c.execute(text("SELECT 1"))
    r = client.get("/sandbox/v1/content-requests", headers=H_T2)
    assert r.status_code == 200
    theirs = {i["request_id"] for i in r.json()["items"]}  # other test files may have left orders of this client
    ours = {i["request_id"] for i in client.get("/sandbox/v1/content-requests", headers=H_PUB).json()["items"]}
    assert not theirs & ours and {i["brand_id"] for i in r.json()["items"]} <= {"brand-b1"}


def test_agents_calendar_receipts(client):
    r = client.get("/sandbox/v1/agents", headers=H_PUB)
    assert r.status_code == 200 and len(r.json()["items"]) == 5
    assert all(i["synthetic"] is True for i in r.json()["items"])
    r = client.get("/sandbox/v1/calendar", headers=H_PUB)
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 20 and all(i["status"] == "PLANNED_SYNTHETIC" for i in items)
    r = client.get("/sandbox/v1/receipts", headers=H_PUB)
    assert r.status_code == 200 and all(i["synthetic"] is True for i in r.json()["items"])


def test_decision_receipt_and_replay_survive_restart(db, settings, admin_engine, tmp_path):
    """With a state file (as ./dev.sh runs it) a GO decision's receipt and its idempotent replay
    are written to disk and served unchanged by a new app instance (restart)."""
    from dataclasses import replace

    state_file = str(tmp_path / "sandbox_state.json")
    persistent = replace(settings, sandbox_state_file=state_file)
    authn = DevTokenAuthenticator(EXTENDED)
    appr_id = insert_approval(admin_engine, subject_ref="sandbox:content:restart-item", asset_sha256="f" * 64,
                              risk_class="standard", property_id=P_STD, decision="PENDING")
    h = {**H_APP, **_idem()}
    body = {"decision": "approve", "asset_hash": "f" * 64, "note": "restart check"}
    first = TestClient(create_app(settings=persistent, db=db, authn=authn))
    r1 = first.post(f"/sandbox/v1/approvals/{appr_id}/decision", headers=h, json=body)
    assert r1.status_code == 200, r1.text
    receipt = r1.json()["receipt"]
    receipts_before = first.get("/sandbox/v1/receipts", headers=H_APP).json()["items"]

    second = TestClient(create_app(settings=persistent, db=db, authn=authn))  # fresh process state
    assert second.get("/sandbox/v1/receipts", headers=H_APP).json()["items"] == receipts_before
    assert receipt in receipts_before
    r2 = second.post(f"/sandbox/v1/approvals/{appr_id}/decision", headers=h, json=body)
    assert r2.status_code == 200 and r2.json() == r1.json()  # replay, no second receipt
    assert len(second.get("/sandbox/v1/receipts", headers=H_APP).json()["items"]) == len(receipts_before)
