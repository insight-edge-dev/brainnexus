"""W27 Guardian continuity (/sandbox/v1/continuity) and W28 asset & provider lifecycle (/sandbox/v1/lifecycle) over
the sandbox API (Batch 5 lane E; DB-backed; brand-grd27, inserted here).

W27 without a readable watchdog or a verified backup is HELD as P0 (unknown is never green); with a healthy temporary
watchdog state, a temporary verified backup directory and a manual restore receipt it ends PENDING an independent
human (the requester cannot approve). W28 records lifecycle evidence pending a human; with no observation it is HELD.
Another brand, a client principal and a non-writer are denied; the Idempotency-Key replays. Nothing is probed,
restored, recharged, switched, acknowledged or published. Temporary files only: never the persistent watchdog or
``.local/backups``.
"""

from __future__ import annotations

import hashlib
import secrets
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain import guardian_pipeline as gp
from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, TOKENS
from brain_nexus.tests.wire_rules import wire_errors

B = "brand-grd27"
ED, APPR, BOTH, CLIENT = (secrets.token_urlsafe(32) for _ in range(4))
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-grd-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    APPR: {"actor_id": "actor-grd-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    BOTH: {"actor_id": "actor-grd-both", "roles": ["brand_editor", "sandbox_approver"], "tenant_id": T1,
           "brand_id": B},
    CLIENT: {"actor_id": "actor-grd-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B},
}
H, H_APP, H_BOTH, H_CL = ({"Authorization": f"Bearer {t}"} for t in (ED, APPR, BOTH, CLIENT))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
CONT, LIFE = "/sandbox/v1/continuity", "/sandbox/v1/lifecycle"
BID = "20261219T125734Z"
AT = "2026-12-19T00:00:00.000Z"


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand GRD27 (guardian tests)') ON CONFLICT DO NOTHING"),
                  {"b": B, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


@pytest.fixture
def healthy(tmp_path, monkeypatch):
    from brain_nexus.analytics.watchdog.store import WatchdogStore

    wd = tmp_path / "watchdog.sqlite"
    now = int(time.time() * 1000)
    with WatchdogStore(wd).tx() as conn:
        conn.execute("INSERT INTO services VALUES ('api', 'global', 'http://127.0.0.1:1/h', 86400, 3600, ?, 'ops',"
                     " 'high', '[]', 300, 'x', ?, 'test')", (now, now))
        conn.execute("INSERT INTO heartbeats (service_id, at_ms, source) VALUES ('api', ?, 'test')", (now,))
    bk = tmp_path / "backups"
    (bk / BID).mkdir(parents=True)
    (bk / BID / "db.dump").write_bytes(b"synthetic dump")
    (bk / BID / "SHA256SUMS").write_text(f"{hashlib.sha256(b'synthetic dump').hexdigest()}  ./db.dump\n",
                                         encoding="ascii")
    (bk / "LATEST").write_text(BID + "\n", encoding="ascii")
    monkeypatch.setenv(gp.WATCHDOG_ENV, str(wd))
    monkeypatch.setenv(gp.BACKUP_ENV, str(bk))
    return wd, bk


RECEIPT = {"backup_id": BID, "restored_into": "bn_restore_drill", "row_counts_match": True,
           "audit_chain_valid": True, "receipt_ref": "drill:synthetic", "verified_at": AT, "synthetic": True}


def _decide(client, approval_id: str, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "guardian test"})


def test_w27_without_watchdog_or_backup_is_held_p0(client, monkeypatch):
    monkeypatch.delenv(gp.WATCHDOG_ENV, raising=False)
    monkeypatch.delenv(gp.BACKUP_ENV, raising=False)
    r = client.post(f"{CONT}/checks", headers={**H, **_idem()}, json={"restore_receipt": RECEIPT})
    assert r.status_code == 202, r.text
    out = r.json()
    assert wire_errors(out) == []
    assert out["status"] == "HELD" and out["failure_code"] == "P0_UNVERIFIED" and out["approval_id"] is None, out
    assert out["guardian_status"] == "P0_OPEN" and len(out["p0"]) >= 2 and out["restored"] is False


def test_w27_healthy_evidence_needs_an_independent_human(client, healthy):
    body = {"provider_events": [{"event_id": "q1", "provider_id": "openai", "kind": "quota_exhausted",
                                 "idempotency_key": "idem-q1-000001", "observed_at": AT, "synthetic": True}],
            "billing": [{"provider_id": "openai", "balance_microcredits": None, "source": "synthetic",
                         "recharge_requested": True}],
            "lanes": [{"lane_id": "text", "provider_id": "openai", "fallback_provider_id": "openai"}],
            "restore_receipt": RECEIPT}
    out = client.post(f"{CONT}/checks", headers={**H_BOTH, **_idem()}, json=body).json()
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W27", out
    rep = out["report"]
    assert rep["provider_errors"]["rows"][0]["decision"] == "NO_RETRY"
    assert rep["billing"]["rows"][0]["recharge"] == "REFUSED_UNAUTHORIZED" and rep["billing"]["all_green"] is False
    assert rep["watchdog"]["watchdog_status"] == "OK" and rep["backup"]["restore"] == "VERIFIED_BY_RECEIPT"
    assert rep["failover"]["lanes"][0]["fallback"] == "FALLBACK_REFUSED" and rep["failover"]["switched"] == 0
    assert _decide(client, out["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    row = next(i for i in client.get(f"{CONT}/runs", headers=H).json()["items"]
               if i["execution_id"] == out["execution_id"])
    assert row["approval_decision"] == "GO" and row["published"] is False


def test_w28_lifecycle_pending_and_empty_held(client):
    body = {"assets": [{"asset_id": "dom", "kind": "domain", "status_observed": "expired"}],
            "endpoints": [{"endpoint_id": "cta", "check": "tls", "result": "expired_certificate", "observed_at": AT,
                           "cta_destination": True, "method": "synthetic"}],
            "credentials": [{"credential_id": "c1", "lane_id": "text", "secret_ref": "vault:bn/openai",
                             "status": "revoked"}],
            "capacity": [{"metric_id": "q", "lane_id": "text", "value": None, "max_age_minutes": 15}]}
    out = client.post(f"{LIFE}/checks", headers={**H, **_idem()}, json=body).json()
    assert wire_errors(out) == []
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W28", out
    rep = out["report"]
    assert rep["assets"]["blocked"] == ["dom"] and rep["endpoints"]["publishing_blocked_destinations"] == ["cta"]
    assert rep["credentials"]["halted_lanes"] == ["text"] and rep["capacity"]["overall"] != "GREEN"
    empty = client.post(f"{LIFE}/checks", headers={**H, **_idem()}, json={}).json()
    assert empty["status"] == "HELD" and empty["failure_code"] == "NO_OBSERVATIONS"
    assert any(i["execution_id"] == out["execution_id"] for i in client.get(f"{LIFE}/runs", headers=H).json()["items"])


def test_guardian_denies_other_brand_client_and_non_writer_and_replays(client):
    r = client.post(f"{LIFE}/checks", headers={**H1, **_idem()}, json={"brand_id": B})
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
    for base in (CONT, LIFE):
        assert client.get(f"{base}/runs", headers=H_CL).status_code == 403
        assert client.post(f"{base}/checks", headers={**H_CL, **_idem()}, json={}).status_code == 403
        assert client.post(f"{base}/checks", headers={**H_APP, **_idem()}, json={}).json()["error_code"] == "FORBIDDEN"
    key = _idem()
    body = {"assets": [{"asset_id": "a1", "kind": "domain"}]}
    a = client.post(f"{LIFE}/checks", headers={**H, **key}, json=body)
    b = client.post(f"{LIFE}/checks", headers={**H, **key}, json=body)
    assert a.json()["execution_id"] == b.json()["execution_id"]
    c = client.post(f"{LIFE}/checks", headers={**H, **key}, json={"assets": []})
    assert c.status_code == 409
    bad = client.post(f"{LIFE}/checks", headers={**H, **_idem()},
                      json={"credentials": [{"credential_id": "c", "lane_id": "l", "secret_ref": "x",
                                             "status": "bogus"}]})
    assert bad.status_code == 422 and bad.json()["error_code"] == "VALIDATION_FAILED"
