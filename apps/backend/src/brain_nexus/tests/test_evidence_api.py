"""W04 permitted manual data fallback over the sandbox API (DB-backed; brand-a8, inserted here).

A publisher files manual evidence for an authorized channel -> four executable steps -> one PENDING approval
of the snapshot; the filer cannot approve it (SELF_APPROVAL), an independent approver can. Scraping and API
claims stop at step 1 with no approval; a policy-disabled platform and an off-scope channel are refused before
any step; another brand's principal cannot read the snapshots. Nothing is fetched, scraped or published, and
no brand-memory item is written.
"""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, TOKENS

B8 = "brand-a8"
PUB, APPR, BOTH = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    PUB: {"actor_id": "actor-ev-pub", "roles": ["publisher"], "tenant_id": T1, "brand_id": B8},
    APPR: {"actor_id": "actor-ev-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B8},
    BOTH: {"actor_id": "actor-ev-both", "roles": ["publisher", "sandbox_approver"], "tenant_id": T1, "brand_id": B8},
}
H, H_APP, H_BOTH = ({"Authorization": f"Bearer {t}"} for t in (PUB, APPR, BOTH))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
EV = "/sandbox/v1/evidence"
NOW = datetime.now(timezone.utc).replace(microsecond=0)
W0, W1 = (NOW - timedelta(days=9)).date().isoformat(), (NOW - timedelta(days=3)).date().isoformat()
READ = (NOW - timedelta(days=2)).strftime("%Y-%m-%dT%H:%MZ")


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


def _body(**over):
    base = {"brand_id": B8, "channel_id": f"{B8}-youtube-1", "access_reason": "connector_missing",
            "method": "native_ui_export", "collector_role": "account_owner", "purposes": ["reporting"],
            "source_description": "Channel analytics screen, exported by the channel owner",
            "window_start": W0, "window_end": W1,
            "observations": [{"metric": "views", "value": 1520, "window_start": W0, "window_end": W1,
                              "observed_at": READ},
                             {"metric": "subscribers", "value": None, "window_start": W0, "window_end": W1,
                              "observed_at": READ, "note": "not shown"}]}
    base.update(over)
    return base


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand A8 (evidence tests)') ON CONFLICT DO NOTHING"),
                  {"b": B8, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _decide(client, approval_id: str, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "evidence test"})


def test_definitions_are_labelled_sandbox_config(client):
    assert client.get(f"{EV}/definitions", params={"platform": "youtube"}).status_code == 401
    d = client.get(f"{EV}/definitions", headers=H, params={"platform": "youtube"}).json()
    assert {x["key"] for x in d["metrics"]} >= {"views", "subscribers"} and "verify" in d["note"]
    assert {x["method"] for x in d["permitted_methods"]} == {"native_ui_export", "native_ui_reading", "owner_report"}
    assert client.get(f"{EV}/definitions", headers=H, params={"platform": "x"}).status_code == 422


def test_manual_evidence_snapshot_needs_an_independent_approver(client, admin_engine):
    r = client.post(f"{EV}/manual", headers={**H_BOTH, **_idem()}, json=_body())
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W04", out
    assert out["permission_decision"] == "ALLOW" and out["snapshot_id"] and out["published"] is False
    vals = {e["metric"]: e["value"] for e in out["entries"]}
    assert vals == {"subscribers": None, "views": 1520.0}  # missing stays null, never zero
    assert out["counts"] and all(k == k.lower() for k in out["counts"]), out["counts"]  # snake_case wire keys
    assert all(e["observed_at"] is None or re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", e["observed_at"])
               for e in out["entries"]), out["entries"]  # canonical wire timestamp, not the typed form
    assert out["ai_index_eligible"] is False  # AI analysis was not an authorized purpose
    assert _decide(client, out["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    listed = client.get(f"{EV}/snapshots", headers=H).json()["items"]
    mine = next(x for x in listed if x["execution_id"] == out["execution_id"])
    assert mine["approval_decision"] == "GO" and mine["snapshot_id"] == out["snapshot_id"]
    with admin_engine.connect() as c:  # nothing written to brand memory (the AI index)
        n = c.execute(text("SELECT count(*) FROM memory_items WHERE brand_id=:b"), {"b": B8}).scalar_one()
    assert n == 0


def test_scrape_and_api_claims_stop_at_step_one(client, admin_engine):
    for method in ("scrape", "api_export"):
        out = client.post(f"{EV}/manual", headers={**H, **_idem()}, json=_body(method=method)).json()
        assert out["status"] == "HELD" and out["permission_decision"] == "BLOCK", out
        assert out["approval_id"] is None and out["entries"] == [] and out["instruction"] is None
    held = client.post(f"{EV}/manual", headers={**H, **_idem()}, json=_body(method="independent_source")).json()
    assert held["status"] == "HELD" and held["permission_decision"] == "HOLD"


def test_refusals_scope_and_idempotency(client):
    r = client.post(f"{EV}/manual", headers={**H, **_idem()}, json=_body(channel_id=f"{B8}-instagram"))
    assert r.status_code == 202 and r.json()["status"] in ("DENIED", "HELD")  # off planning scope: no steps
    assert client.post(f"{EV}/manual", headers={**H, **_idem()},
                       json=_body(channel_id="brand-a1-youtube-1")).status_code == 404
    assert client.post(f"{EV}/manual", headers={**H1, **_idem()}, json=_body()).status_code == 403
    assert client.get(f"{EV}/snapshots", headers=H1, params={"brand_id": B8}).status_code == 403
    assert client.post(f"{EV}/manual", headers={**H_APP, **_idem()}, json=_body()).status_code == 403
    assert client.post(f"{EV}/manual", headers=H, json=_body()).json()["error_code"] == "IDEMPOTENCY_KEY_REQUIRED"
    k = _idem()
    a = client.post(f"{EV}/manual", headers={**H, **k}, json=_body())
    b = client.post(f"{EV}/manual", headers={**H, **k}, json=_body())
    assert a.status_code == b.status_code == 202 and a.json()["execution_id"] == b.json()["execution_id"]
    c = client.post(f"{EV}/manual", headers={**H, **k}, json=_body(source_description="something else"))
    assert c.status_code == 409
    bad = client.post(f"{EV}/manual", headers={**H, **_idem()},
                      json=_body(observations=[{"metric": "views", "value": -1, "window_start": W0,
                                                "window_end": W1, "observed_at": READ}]))
    assert bad.status_code == 422
