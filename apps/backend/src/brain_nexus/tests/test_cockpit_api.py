"""W19 Decision cockpit and scoped reporting over the sandbox API (DB-backed; brands brand-c19a and brand-c19b,
inserted here).

A team member reads the cockpit for their brand: every number is a count of recorded rows in that brand (another
brand's failed run and pending approval never appear), provider analytics are MISSING (not zero), every decision
card links a real record and reading changes nothing. A client sees nothing until a W19 report run's reporting view
is approved by an independent human; then exactly that view. A principal without a cockpit role, another brand's
principal and a client trying to run a report are refused. Nothing is approved, retried or published by the cockpit.
"""

from __future__ import annotations

import json
import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, TOKENS

BA, BB = "brand-c19a", "brand-c19b"
TEAM, APPR, BOTH, CLIENT, FOUNDER, TEAM_B = (secrets.token_urlsafe(32) for _ in range(6))
TABLE = {
    **TOKEN_TABLE,
    TEAM: {"actor_id": "actor-ck-team", "roles": ["publisher"], "tenant_id": T1, "brand_id": BA},
    APPR: {"actor_id": "actor-ck-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": BA},
    BOTH: {"actor_id": "actor-ck-both", "roles": ["publisher", "sandbox_approver"], "tenant_id": T1, "brand_id": BA},
    CLIENT: {"actor_id": "actor-ck-client", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": BA},
    FOUNDER: {"actor_id": "actor-ck-founder", "roles": ["founder"], "tenant_id": T1, "brand_id": None},
    TEAM_B: {"actor_id": "actor-ck-team-b", "roles": ["publisher"], "tenant_id": T1, "brand_id": BB},
}
H, H_APP, H_BOTH, H_CLIENT, H_FOUNDER, H_B = ({"Authorization": f"Bearer {t}"}
                                              for t in (TEAM, APPR, BOTH, CLIENT, FOUNDER, TEAM_B))
H_AGENCY = {"Authorization": f"Bearer {TOKENS['agency']}"}  # tenant-wide, no roles
CK = "/sandbox/v1/cockpit"
STATE: dict[str, str] = {}


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


def _exec(c, brand: str, status: str, wf: str, failure: dict | None) -> str:
    eid = uuid.uuid4()
    c.execute(text(
        "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key,"
        " request_sha256, temporal_workflow_id, spec_workflow_id, status, objective, failure)"
        " VALUES (:e, :t, :b, 'actor-seed', 'corr-seed', :k, :h, :w, :wf, :s, CAST('{}' AS jsonb),"
        " CAST(:f AS jsonb))"),
        {"e": eid, "t": T1, "b": brand, "k": f"seed-{eid}", "h": "0" * 64, "w": f"central-brain-{eid}", "wf": wf,
         "s": status, "f": json.dumps(failure) if failure else None})
    return str(eid)


def _approval(c, brand: str, subject: str) -> str:
    aid = uuid.uuid4()
    c.execute(text(
        "INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, asset_sha256, author_id, risk_class,"
        " level, decision, source, synthetic) VALUES (:a, :t, :b, :s, :h, 'actor-seed', 'standard',"
        " 'sandbox_review', 'PENDING', 'SYNTHETIC', true)"),
        {"a": aid, "t": T1, "b": brand, "s": subject, "h": "b" * 64})
    return str(aid)


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:a, :t, 'Brand C19A (cockpit tests)'), "
                       "(:b, :t, 'Brand C19B (cockpit tests)') ON CONFLICT DO NOTHING"), {"a": BA, "b": BB, "t": T1})
        STATE["a_fail"] = _exec(c, BA, "FAILED", "W09", {"failure_class": "TIMEOUT", "message": "seed timeout A"})
        STATE["b_fail"] = _exec(c, BB, "FAILED", "W12", {"failure_class": "INTERNAL", "message": "secret B rationale"})
        STATE["a_appr"] = _approval(c, BA, "brain:seed:Cockpit seed A")
        STATE["b_appr"] = _approval(c, BB, "brain:seed:Confidential B item")
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _decide(client, approval_id: str, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "cockpit test"})


def _measures(snap) -> dict:
    return {m["measure_id"]: m for m in snap["measures"]}


def _decisions(admin_engine) -> list:
    with admin_engine.connect() as c:
        return c.execute(text("SELECT approval_id, decision FROM approvals WHERE brand_id IN (:a, :b)"
                              " ORDER BY approval_id"), {"a": BA, "b": BB}).all()


def _published(admin_engine) -> int:
    with admin_engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM publish_records WHERE brand_id IN (:a, :b)"),
                         {"a": BA, "b": BB}).scalar_one()


def test_team_snapshot_counts_real_rows_of_its_brand_only(client):
    r = client.get(f"{CK}/snapshot", headers=H)
    assert r.status_code == 200, r.text
    snap = r.json()
    assert snap["audience"] == "team" and snap["scope"]["decision"] == "ALLOW" and snap["brand_id"] == BA
    m = _measures(snap)
    assert m["failed_executions"]["value"] == 1 and m["pending_approvals"]["value"] >= 1
    assert m["platform_reach"]["value"] is None and m["platform_reach"]["status"] == "MISSING"
    raw = json.dumps(snap)
    for foreign in (STATE["b_fail"], STATE["b_appr"], "secret B rationale", "Confidential B item", BB):
        assert foreign not in raw  # cross-brand rows never appear
    kinds = {c["kind"]: c for c in snap["decision_cards"]}
    assert kinds["FAILURE"]["record"]["id"] == STATE["a_fail"]
    assert any(c["record"]["id"] == STATE["a_appr"] for c in snap["decision_cards"])
    assert all(c["performs_action"] is False for c in snap["decision_cards"])
    assert snap["activity_stream"]["live_nodes"] == [] and snap["client_view_status"] == "PREVIEW_NOT_APPROVED"
    other = client.get(f"{CK}/snapshot", headers=H_B).json()
    assert STATE["a_fail"] not in json.dumps(other) and _measures(other)["failed_executions"]["value"] == 1


def test_reading_never_acts(client, admin_engine):
    before, pub = _decisions(admin_engine), _published(admin_engine)
    for h in (H, H_FOUNDER, H_CLIENT):
        client.get(f"{CK}/snapshot", headers=h, params={"brand_id": BA})
    assert _decisions(admin_engine) == before and _published(admin_engine) == pub == 0


def test_client_sees_only_the_human_approved_view(client):
    first = client.get(f"{CK}/snapshot", headers=H_CLIENT).json()
    assert first["audience"] == "client" and first["client_view"] is None
    assert first["client_view_status"] == "NONE_APPROVED" and first["measures"] == [] and first["decision_cards"] == []
    r = client.post(f"{CK}/reports", headers={**H_BOTH, **_idem()}, json={"trigger": "routine_reporting_window"})
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W19" and out["published"] is False
    assert client.get(f"{CK}/snapshot", headers=H_CLIENT).json()["client_view"] is None  # pending: still hidden
    assert _decide(client, out["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    seen = client.get(f"{CK}/snapshot", headers=H_CLIENT).json()
    assert seen["client_view_status"] == "APPROVED" and seen["client_view"] == out["client_view"]
    assert seen["client_view_approval_id"] == out["approval_id"]
    assert "seed timeout A" not in json.dumps(seen) and STATE["a_fail"] not in json.dumps(seen)
    listed = client.get(f"{CK}/reports", headers=H).json()["items"]
    assert next(x for x in listed if x["execution_id"] == out["execution_id"])["approval_decision"] == "GO"


def test_refusals_scope_and_idempotency(client):
    assert client.get(f"{CK}/snapshot", headers=H_AGENCY, params={"brand_id": BA}).status_code == 403  # no role
    assert client.get(f"{CK}/snapshot", headers=H, params={"brand_id": BB}).status_code == 403
    assert client.get(f"{CK}/snapshot", headers=H_FOUNDER).status_code == 422  # tenant-wide: name a brand
    assert client.get(f"{CK}/snapshot", headers=H_FOUNDER, params={"brand_id": BA}).json()["audience"] == "founder"
    assert client.post(f"{CK}/reports", headers={**H_CLIENT, **_idem()}, json={}).status_code == 403
    assert client.get(f"{CK}/reports", headers=H_CLIENT).status_code == 403
    assert client.post(f"{CK}/reports", headers=H, json={}).status_code == 400  # Idempotency-Key required
    assert client.post(f"{CK}/reports", headers={**H, **_idem()}, json={"window_days": 0}).status_code == 422
    idem = _idem()
    a = client.post(f"{CK}/reports", headers={**H, **idem}, json={"window_days": 3})
    b = client.post(f"{CK}/reports", headers={**H, **idem}, json={"window_days": 3})
    assert a.status_code == b.status_code == 202 and a.json()["execution_id"] == b.json()["execution_id"]
    assert client.post(f"{CK}/reports", headers={**H, **idem}, json={"window_days": 4}).status_code == 409


def test_client_principal_cannot_read_internal_endpoints(client):
    """A client_viewer token sees only its context and the approved cockpit view, never the internal records
    (executions with step outputs, approvals, audit) that the generic endpoints serve."""
    for path in ("/sandbox/v1/brain/executions", f"/sandbox/v1/brain/executions/{STATE['a_fail']}",
                 "/sandbox/v1/approvals", "/sandbox/v1/audit", "/sandbox/v1/workflows/executions",
                 "/sandbox/v1/think-tank/sessions", "/sandbox/v1/onboarding/runs"):
        r = client.get(path, headers=H_CLIENT)
        assert r.status_code == 403 and r.json()["error_code"] == "FORBIDDEN", path
    assert client.get("/sandbox/v1/context", headers=H_CLIENT).status_code == 200
    assert client.get(f"/sandbox/v1/cockpit/snapshot?brand_id={BA}", headers=H_CLIENT).status_code == 200
    assert client.get("/sandbox/v1/brain/executions", headers=H).status_code == 200  # internal team still reads
