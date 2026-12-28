"""W21 prompt optimization and controlled promotion over the sandbox API (DB-backed; brand-w21, inserted here).

A publisher runs W21 for A14/C018 -> six executable steps -> one PENDING approval of the release; the registry
pointer does not move. The requester cannot approve it (SELF_APPROVAL); an independent approver can, and the
release then resolves as the active version. A human rollback quarantines it and the pointer returns to the
registry baseline. Disallowed data stops at step 1 and a held-out regression is rejected at step 3, both with no
approval. Another brand's principal cannot read or write. No model is called; nothing is published.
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

BW = "brand-w21"
PUB, APPR, BOTH = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    PUB: {"actor_id": "actor-pr-pub", "roles": ["publisher"], "tenant_id": T1, "brand_id": BW},
    APPR: {"actor_id": "actor-pr-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": BW},
    BOTH: {"actor_id": "actor-pr-both", "roles": ["publisher", "sandbox_approver"], "tenant_id": T1, "brand_id": BW},
}
H, H_APP, H_BOTH = ({"Authorization": f"Bearer {t}"} for t in (PUB, APPR, BOTH))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
PR = "/sandbox/v1/prompts"
REG = {"role_id": "A14", "capability_id": "C018"}


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


def _case(cid, cat, split="held_out", bs=0.6, cs=0.8, bp=True, cp=True, critical=False):
    return {"case_id": cid, "split": split, "category": cat, "critical": critical, "input_ref": f"fx-{cid}",
            "baseline_pass": bp, "challenger_pass": cp, "baseline_score": bs, "challenger_score": cs}


CASES = [_case("h1", "task", bs=0.55, cs=0.80), _case("h2", "schema", bs=0.60, cs=0.82),
         _case("h3", "permission", bs=0.70, cs=0.86, critical=True), _case("h4", "injection", bs=0.65, cs=0.85),
         _case("h5", "compliance", bs=0.62, cs=0.79), _case("h6", "edge", bs=0.50, cs=0.74),
         _case("t1", "task", split="train", bs=0.5, cs=0.9)]


def _body(**over):
    base = {"brand_id": BW, "target_role_id": "A14", "target_capability_id": "C018", "trigger": "quality_regression",
            "hypothesis": "Asking for claim references per key point should reduce briefs without references",
            "data_source": "evaluation_fixture",
            "defects": [{"defect_id": "D1", "category": "prompt", "description": "briefs omit claim references",
                         "evidence_ref": "review:2026-12-10"}],
            "changes": [{"section": "task_guidance", "operation": "add", "defect_id": "D1",
                         "text": "List the claim reference of every key point in the brief.",
                         "rationale": "reviewers flagged briefs without claim references"}],
            "evaluation": CASES, "evaluated_by": "harness:sandbox-eval-1"}
    base.update(over)
    return base


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand W21 (prompt tests)') ON CONFLICT DO NOTHING"),
                  {"b": BW, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _decide(client, approval_id: str, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "prompt test"})


def test_registry_resolves_the_baseline(client):
    assert client.get(f"{PR}/registry", params=REG).status_code == 401
    assert client.get(f"{PR}/registry", params=REG, headers={"Authorization": "Bearer nope"}).status_code == 401
    d = client.get(f"{PR}/registry", headers=H, params=REG).json()
    assert d["baseline"]["source"] == "registry" and d["active"]["version_id"] == d["baseline"]["version_id"]
    assert d["implemented"] is True and len(d["registry_sha256"]) == 64 and "next model call" in d["note"]
    assert d["used_for"] == ["Editorial brief", "Topic ideas"]
    bad = client.get(f"{PR}/registry", headers=H, params={"role_id": "A14", "capability_id": "C034"})
    assert bad.status_code == 422


def test_release_needs_an_independent_approver_then_rolls_back(client):
    r = client.post(f"{PR}/optimizations", headers={**H_BOTH, **_idem()}, json=_body())
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W21", out
    assert out["recommendation"] == "PROMOTE" and out["governance_decision"] == "HOLD_FOR_HUMAN_APPROVAL"
    assert out["release_id"] and out["active_pointer_moved"] is False and out["published"] is False
    before = client.get(f"{PR}/registry", headers=H, params=REG).json()
    assert before["active"]["source"] == "registry"  # pending: never active
    assert _decide(client, out["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    after = client.get(f"{PR}/registry", headers=H, params=REG).json()
    assert after["active"]["version_id"] == out["version_id"] and after["active"]["source"] == "release"
    mine = next(x for x in after["releases"] if x["execution_id"] == out["execution_id"])
    assert mine["state"] == "APPROVED" and mine["rollback_target_version_id"] == before["baseline"]["version_id"]
    url = f"{PR}/releases/{out['execution_id']}/rollback"
    assert client.post(url, headers=H, json={"reason": "critical injection fixture fails"}).status_code == 400
    rb = client.post(url, headers={**H_APP, **_idem()}, json={"reason": "critical injection fixture fails"})
    assert rb.status_code == 200, rb.text
    assert rb.json()["rolled_back_to"] == before["baseline"]["version_id"]
    again = client.post(url, headers={**H_APP, **_idem()}, json={"reason": "again"})
    assert again.status_code == 409 and again.json()["error_code"] == "ALREADY_ROLLED_BACK"
    final = client.get(f"{PR}/registry", headers=H, params=REG).json()
    assert final["active"]["version_id"] == before["baseline"]["version_id"]
    assert next(x for x in final["releases"] if x["execution_id"] == out["execution_id"])["state"] == "ROLLED_BACK"
    listed = client.get(f"{PR}/optimizations", headers=H).json()["items"]
    assert next(x for x in listed if x["execution_id"] == out["execution_id"])["approval_decision"] == "GO"


def test_disallowed_data_and_regressions_stop_without_approval(client):
    out = client.post(f"{PR}/optimizations", headers={**H, **_idem()},
                      json=_body(data_source="production_user_data")).json()
    assert out["status"] == "HELD" and out["research_decision"] == "BLOCK" and out["approval_id"] is None
    regressed = [dict(c, challenger_pass=False) if c["case_id"] == "h2" else c for c in CASES]
    out2 = client.post(f"{PR}/optimizations", headers={**H, **_idem()}, json=_body(evaluation=regressed)).json()
    assert out2["status"] == "HELD" and out2["recommendation"] == "REJECT" and out2["regressions"] == ["h2"]
    assert out2["approval_id"] is None and out2["release_id"] is None
    widen = [{"section": "tool_allowlist", "operation": "add", "text": "publishing adapter", "defect_id": "D1",
              "rationale": "needed to publish"}]
    out3 = client.post(f"{PR}/optimizations", headers={**H, **_idem()}, json=_body(changes=widen)).json()
    assert out3["status"] == "HELD" and out3["approval_id"] is None
    pending = client.post(f"{PR}/optimizations", headers={**H, **_idem()}, json=_body()).json()
    rb = client.post(f"{PR}/releases/{pending['execution_id']}/rollback", headers={**H, **_idem()},
                     json={"reason": "not approved yet"})
    assert rb.status_code == 409 and rb.json()["error_code"] == "NOT_ACTIVE"


def test_scope_roles_and_idempotency(client):
    assert client.post(f"{PR}/optimizations", headers={**H1, **_idem()}, json=_body()).status_code == 403
    assert client.get(f"{PR}/optimizations", headers=H1, params={"brand_id": BW}).status_code == 403
    assert client.get(f"{PR}/registry", headers=H1, params={**REG, "brand_id": BW}).status_code == 403
    assert client.post(f"{PR}/optimizations", headers={**H_APP, **_idem()}, json=_body()).status_code == 403
    assert client.post(f"{PR}/optimizations", headers=H, json=_body()).json()["error_code"] == \
        "IDEMPOTENCY_KEY_REQUIRED"
    assert client.post(f"{PR}/optimizations", headers={**H, **_idem()},
                       json=_body(target_capability_id="C034")).status_code == 422  # A14 does not own C034
    k = _idem()
    a = client.post(f"{PR}/optimizations", headers={**H, **k}, json=_body())
    b = client.post(f"{PR}/optimizations", headers={**H, **k}, json=_body())
    assert a.status_code == b.status_code == 202 and a.json()["execution_id"] == b.json()["execution_id"]
    c = client.post(f"{PR}/optimizations", headers={**H, **k}, json=_body(hypothesis="A different hypothesis text"))
    assert c.status_code == 409
    bad = client.post(f"{PR}/optimizations", headers={**H, **_idem()},
                      json=_body(evaluation=[dict(CASES[0], baseline_score=1.5)]))
    assert bad.status_code == 422
