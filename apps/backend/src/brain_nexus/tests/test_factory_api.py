"""W22 Agent Factory and capacity scaling over the sandbox API (DB-backed; brand-w22, inserted here).

A publisher submits measured backlog windows for one role -> six executable steps -> one PENDING approval of the
proposal; the requester cannot approve it (SELF_APPROVAL), an independent approver can, and approving changes
nothing executable (registry counts and statuses are the same afterwards). A short spike stops at step 1, a
duplicate role at step 2 and a candidate asking for credentials at step 3, all without an approval. Another
brand's principal cannot read the proposals. Nothing is registered, activated, spawned or published, and no
brand-memory item is written.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, TOKENS
from brain_nexus.tests.wire_rules import wire_errors

BW = "brand-w22"
PUB, APPR, BOTH = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    PUB: {"actor_id": "actor-af-pub", "roles": ["publisher"], "tenant_id": T1, "brand_id": BW},
    APPR: {"actor_id": "actor-af-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": BW},
    BOTH: {"actor_id": "actor-af-both", "roles": ["publisher", "sandbox_approver"], "tenant_id": T1, "brand_id": BW},
}
H, H_APP, H_BOTH = ({"Authorization": f"Bearer {t}"} for t in (PUB, APPR, BOTH))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
AF = "/sandbox/v1/factory"
NOW = datetime.now(timezone.utc).replace(second=0, microsecond=0)
START = NOW - timedelta(hours=3)


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


def _w(i: int, arrivals: int, completed: int, backlog: int) -> dict:
    return {"window_start": (START + timedelta(minutes=30 * i)).strftime("%Y-%m-%dT%H:%MZ"), "minutes": 30,
            "workers": 2, "arrivals": arrivals, "completed": completed, "backlog_end": backlog}


SUSTAINED = [_w(i, 60, 40, 20 * (i + 1)) for i in range(4)]
SPIKE = [_w(0, 40, 40, 0), _w(1, 40, 40, 0), _w(2, 100, 70, 30), _w(3, 40, 70, 0)]
ROLE = {"name": "Rights and Source Steward", "mission": "Hold source permission and provenance checks together",
        "capability_ids": ["C034", "C046"], "tools": ["content review", "rule registry"], "workflow_ids": ["W26"],
        "inputs": ["candidate asset", "source record"], "outputs": ["hold or clear decision"],
        "acceptance": ["valid asset cleared with provenance", "unlicensed asset held"],
        "failure_path": "hold the asset and escalate to the compliance owner",
        "rollback": "withdraw the candidate; the existing owners keep their capabilities", "timeout_s": 20}


def _body(**over):
    base = {"brand_id": BW, "trigger": "persistent_backlog", "summary": "Drafting queue keeps growing",
            "target_role_id": "A15", "samples": SUSTAINED,
            "limits": {"current_workers": 2, "max_workers": 6, "account_quota_per_hour": 1000,
                       "memory_per_worker_pct": 10.0},
            "target": {"metric": "queue_age_minutes", "value": 30}}
    base.update(over)
    return base


def _gap(**role_over):
    return _body(trigger="capability_gap", target_role_id="A43", samples=[], proposal={**ROLE, **role_over},
                 target={"metric": "capability_coverage", "value": 1})


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand W22 (agent factory tests)') ON CONFLICT DO NOTHING"),
                  {"b": BW, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _decide(client, approval_id: str, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "factory test"})


def _registry(client):
    b = client.get("/sandbox/v1/brain/registry", headers=H).json()
    return b["counts"], {a["role_id"]: (a["status"], tuple(a["executable_capabilities"])) for a in b["agents"]}


def test_roles_list_the_status_ladder(client):
    assert client.get(f"{AF}/roles").status_code == 401
    b = client.get(f"{AF}/roles", headers=H).json()
    assert len(b["roles"]) == 65 and "not running processes" in b["label"] and b["envelope"]["real_spend_cap"] == 0
    assert b["envelope"]["scale_up_utilization"] == 0.85 and wire_errors(b) == []  # thresholds: no *_at keys
    fac = client.get(f"{AF}/roles", headers=H, params={"department": "Agent Factory"}).json()["roles"]
    assert {r["role_id"] for r in fac} == {"A61", "A62", "A63", "A64", "A65"}
    assert all(r["status"] == "EXECUTABLE" and r["workflows"] == ["W22"] for r in fac)


def test_pool_proposal_needs_an_independent_approver_and_activates_nothing(client, admin_engine):
    before = _registry(client)
    r = client.post(f"{AF}/proposals", headers={**H_BOTH, **_idem()}, json=_body())
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W22", out
    assert out["proposal_kind"] == "worker_pool_change" and (out["current_workers"], out["recommended_workers"]) == (2, 4)
    assert out["recommendation"] == "RECOMMEND_SANDBOX_CANARY_AFTER_APPROVAL" and out["lifecycle_state"] == \
        "PENDING_HUMAN_APPROVAL"
    assert out["activated"] is False and out["registry_changed"] is False and out["published"] is False
    assert _decide(client, out["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    listed = client.get(f"{AF}/proposals", headers=H).json()["items"]
    mine = next(x for x in listed if x["execution_id"] == out["execution_id"])
    assert mine["approval_decision"] == "GO" and mine["candidate_id"] == out["candidate_id"]
    assert _registry(client) == before  # approving a proposal makes nothing executable
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM memory_items WHERE brand_id=:b"), {"b": BW}).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM publish_records WHERE brand_id=:b"), {"b": BW}).scalar_one() == 0


def test_new_role_candidate_is_held_for_a_human(client):
    out = client.post(f"{AF}/proposals", headers={**H, **_idem()}, json=_gap()).json()
    assert out["status"] == "AWAITING_APPROVAL" and out["proposal_kind"] == "new_role", out
    assert "L3/L4" in (out["approval_requirement"] or "") and out["approval_id"]


def test_spike_duplicate_and_credentials_stop_without_approval(client):
    spike = client.post(f"{AF}/proposals", headers={**H, **_idem()}, json=_body(samples=SPIKE)).json()
    assert spike["status"] == "HELD" and spike["action"] == "queue_and_monitor" and spike["approval_id"] is None
    assert spike["candidate_id"] is None and spike["recommended_workers"] == 2  # a short spike does not spawn
    dup = client.post(f"{AF}/proposals", headers={**H, **_idem()}, json=_gap(capability_ids=["C034"])).json()
    assert dup["status"] == "HELD" and dup["proposal_decision"] == "BLOCK" and dup["rejected_duplicative_roles"] == \
        ["A43"]
    cred = client.post(f"{AF}/proposals", headers={**H, **_idem()}, json=_gap(credentials=["vault-ref"])).json()
    assert cred["status"] == "HELD" and cred["candidate_status"] == "DENIED" and cred["approval_id"] is None
    assert any("no secret embedding" in d for d in cred["denials"])


def test_refusals_scope_and_idempotency(client):
    no_prop = _body(trigger="capability_gap")
    assert client.post(f"{AF}/proposals", headers={**H, **_idem()}, json=no_prop).status_code == 422
    assert client.post(f"{AF}/proposals", headers={**H1, **_idem()}, json=_body()).status_code == 403
    assert client.get(f"{AF}/proposals", headers=H1, params={"brand_id": BW}).status_code == 403
    assert client.post(f"{AF}/proposals", headers={**H_APP, **_idem()}, json=_body()).status_code == 403
    assert client.post(f"{AF}/proposals", headers=H, json=_body()).json()["error_code"] == "IDEMPOTENCY_KEY_REQUIRED"
    k = _idem()
    a = client.post(f"{AF}/proposals", headers={**H, **k}, json=_body())
    b = client.post(f"{AF}/proposals", headers={**H, **k}, json=_body())
    assert a.status_code == b.status_code == 202 and a.json()["execution_id"] == b.json()["execution_id"]
    assert client.post(f"{AF}/proposals", headers={**H, **k}, json=_body(summary="something else")).status_code == 409
    bad = client.post(f"{AF}/proposals", headers={**H, **_idem()},
                      json=_body(samples=[{**SUSTAINED[0], "arrivals": -1}]))
    assert bad.status_code == 422
    over = _body(limits={"current_workers": 8, "max_workers": 6, "memory_per_worker_pct": 10.0})
    assert client.post(f"{AF}/proposals", headers={**H, **_idem()}, json=over).status_code == 422
