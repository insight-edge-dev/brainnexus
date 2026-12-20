"""Batch 6 lane F over the sandbox API (DB-backed; brand-b6f, inserted here): W13 /seo-diagnostics, W15 /journeys,
W31 /subscriptions, W32 /tenancy, W33 /monitoring, W34 /certification.

Happy paths: W32/W33 end PENDING an independent human (the requester cannot approve; a GO is recorded only); W13,
W15, W31 and W34 run every step and end HELD for an independent human (W31 PENDING_OWNER; W34 gates PENDING,
synthetic evidence rejected, never acceptance evidence). Refusals: client principal, non-writer, other brand,
another workflow's input, owner-only commercial fields in a request, missing Idempotency-Key.
"""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, TOKENS
from brain_nexus.tests.test_cb_b6f_pipeline import DATA
from brain_nexus.tests.wire_rules import wire_errors

B = "brand-b6f"
ED, APPR, BOTH, CLIENT = (secrets.token_urlsafe(32) for _ in range(4))
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-b6f-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    APPR: {"actor_id": "actor-b6f-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    BOTH: {"actor_id": "actor-b6f-both", "roles": ["brand_editor", "sandbox_approver"], "tenant_id": T1,
           "brand_id": B},
    CLIENT: {"actor_id": "actor-b6f-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": B},
}
H, H_APP, H_BOTH, H_CL = ({"Authorization": f"Bearer {t}"} for t in (ED, APPR, BOTH, CLIENT))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
BASE = {"W13": "/sandbox/v1/seo-diagnostics", "W15": "/sandbox/v1/journeys", "W31": "/sandbox/v1/subscriptions",
        "W32": "/sandbox/v1/tenancy", "W33": "/sandbox/v1/monitoring", "W34": "/sandbox/v1/certification"}


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand B6F (lane F tests)') ON CONFLICT DO NOTHING"),
                  {"b": B, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _decide(client, approval_id, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "lane F test"})


def _post(client, wf, body, headers=H):
    return client.post(f"{BASE[wf]}/runs", headers={**headers, **_idem()}, json=body)


@pytest.mark.parametrize("wf,code", [("W13", "HUMAN_GATE_HELD"), ("W15", "HUMAN_GATE_HELD"),
                                     ("W31", "PENDING_OWNER"), ("W34", "HUMAN_GATE_HELD")])
def test_human_gated_workflows_run_every_step_and_end_held(client, wf, code):
    r = _post(client, wf, DATA[wf])
    assert r.status_code == 202, r.text
    out = r.json()
    assert wire_errors(out) == []
    assert out["status"] == "HELD" and out["failure_code"] == code and out["approval_id"] is None, out
    assert out["spec_workflow_id"] == wf and len(out["steps"]) == {"W13": 6, "W15": 7, "W31": 3, "W34": 6}[wf]
    assert out["holds"] and out["acceptance_evidence"] is False and out["published"] is False
    if wf == "W34":
        assert out["gates_pending"] == ["T19", "T47", "T50", "T51", "T48"]
        assert all(s["status"] == "HELD" for s in out["steps"])
    row = next(i for i in client.get(f"{BASE[wf]}/runs", headers=H).json()["items"]
               if i["execution_id"] == out["execution_id"])
    assert row["status"] == "HELD"


@pytest.mark.parametrize("wf", ["W32", "W33"])
def test_clean_runs_need_an_independent_human(client, wf):
    out = _post(client, wf, DATA[wf], H_BOTH).json()
    assert out["status"] == "AWAITING_APPROVAL" and out["approval_id"], out
    assert _decide(client, out["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    row = next(i for i in client.get(f"{BASE[wf]}/runs", headers=H).json()["items"]
               if i["execution_id"] == out["execution_id"])
    assert row["approval_decision"] == "GO" and row["applied"] is False and row["published"] is False


@pytest.mark.parametrize("wf", sorted(BASE))
def test_refusals(client, wf):
    base = BASE[wf]
    assert client.post(f"{base}/runs", headers={**H_CL, **_idem()}, json=DATA[wf]).status_code == 403  # client
    assert client.get(f"{base}/runs", headers=H_CL).status_code == 403
    assert _post(client, wf, DATA[wf], H_APP).json()["error_code"] == "FORBIDDEN"  # non-writer
    other = _post(client, wf, {**DATA[wf], "brand_id": B}, H1)
    assert other.status_code == 403 and other.json()["error_code"] == "SCOPE_DENIED"  # another brand's principal
    nokey = client.post(f"{base}/runs", headers=H, json=DATA[wf])
    assert nokey.status_code == 400
    bad = _post(client, wf, {**DATA[wf], "plan_catalog": {"plans": {}}})  # owner-only / unknown field
    assert bad.status_code == 422


def test_w31_request_cannot_carry_plans_or_gateway(client):
    for field in ("plan_catalog", "payment_gateway", "signing_key", "invoice_policy"):
        r = _post(client, "W31", {**DATA["W31"], field: {"source": "OWNER_CONFIG", "values": {}}})
        assert r.status_code == 422, field


def test_idempotency_replays(client):
    key = _idem()
    a = client.post(f"{BASE['W32']}/runs", headers={**H, **key}, json=DATA["W32"])
    b = client.post(f"{BASE['W32']}/runs", headers={**H, **key}, json=DATA["W32"])
    assert a.status_code == b.status_code == 202 and a.json()["execution_id"] == b.json()["execution_id"]
    c = client.post(f"{BASE['W32']}/runs", headers={**H, **key}, json={**DATA["W32"], "lanes": []})
    assert c.status_code == 409
