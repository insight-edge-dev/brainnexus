"""Batch 5 lane E: the SYNTHETIC sandbox approver principal (DB-backed; brand-syn05, inserted here).

``dev.sh`` adds a second principal ``sandbox-synthetic-approver`` (role ``sandbox_approver`` only, ``human: false``)
so the dev operator's own submissions can be decided end to end without naming a real human. Its decisions are
recorded ``approver_kind = 'SANDBOX_SYNTHETIC'`` and ``approver_human = false``, and the production gate refuses
them: a synthetic, non-human approval can never satisfy a gate. It cannot submit work, cannot decide its own
submissions, and is not ``release_human``.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator, Principal
from brain_nexus.core.contracts import Decision, Scope
from brain_nexus.core.production import HumanReleaseApproval, authorize_production_action
from brain_nexus.tests.conftest import T1, TOKEN_TABLE

B = "brand-syn05"
OP, SYN = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    # the same shapes dev.sh builds (dev_tokens_json), on a test brand
    OP: {"actor_id": "sandbox-operator", "roles": ["publisher", "sandbox_approver"], "tenant_id": T1, "brand_id": B},
    SYN: {"actor_id": "sandbox-synthetic-approver", "roles": ["sandbox_approver"], "human": False, "tenant_id": T1,
          "brand_id": B},
}
H_OP, H_SYN = {"Authorization": f"Bearer {OP}"}, {"Authorization": f"Bearer {SYN}"}


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand SYN05 (synthetic approver tests)')"
                       " ON CONFLICT DO NOTHING"), {"b": B, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def test_synthetic_approver_decision_is_recorded_synthetic_and_never_satisfies_a_gate(client, admin_engine):
    body = {"assets": [{"asset_id": "dom", "kind": "domain", "status_observed": "expired", "synthetic": True}]}
    out = client.post("/sandbox/v1/lifecycle/checks", headers={**H_OP, **_idem()}, json=body).json()
    assert out["status"] == "AWAITING_APPROVAL", out
    aid = out["approval_id"]
    # the synthetic approver cannot submit work (approver role only)
    assert client.post("/sandbox/v1/lifecycle/checks", headers={**H_SYN, **_idem()}, json=body).status_code == 403
    item = next(i for i in client.get("/sandbox/v1/approvals", headers=H_SYN).json()["items"]
                if i["approval_id"] == aid)
    r = client.post(f"/sandbox/v1/approvals/{aid}/decision", headers={**H_SYN, **_idem()},
                    json={"decision": "approve", "asset_hash": item["asset_hash"], "note": "synthetic approver"})
    assert r.status_code == 200, r.text
    assert r.json()["approver_kind"] == "SANDBOX_SYNTHETIC" and r.json()["approver_id"] == "sandbox-synthetic-approver"
    with admin_engine.connect() as c:
        row = c.execute(text("SELECT decision, approver_id, approver_human, approver_kind, approver_role, asset_sha256"
                             " FROM approvals WHERE approval_id=:a"), {"a": uuid.UUID(aid)}).mappings().one()
    assert row["decision"] == "GO" and row["approver_human"] is False and row["approver_kind"] == "SANDBOX_SYNTHETIC"
    assert row["approver_role"] == "sandbox_approver"
    # the production gate refuses an approval built from this record, whatever else is present
    p = Principal(actor_id="sandbox-operator", roles=frozenset({"publisher"}), scope=Scope(tenant_id=T1, brand_id=B, property_id=None))
    exp = datetime.now(timezone.utc) + timedelta(hours=1)
    for synthetic, role in ((True, row["approver_role"]), (False, row["approver_role"]), (False, "release_human")):
        appr = HumanReleaseApproval(approval_ref=aid, approver_id=row["approver_id"], approver_role=role,
                                    human=row["approver_human"], asset_sha256=row["asset_sha256"],
                                    decision=row["decision"], synthetic=synthetic, expires_at=exp)
        d, reason = authorize_production_action(p, "release_go", asset_sha256=row["asset_sha256"], approval=appr,
                                                evidence=[])
        assert d is Decision.DENY and reason in ("SYNTHETIC_APPROVAL", "APPROVER_NOT_NAMED_HUMAN"), (synthetic, role)
    # the operator cannot decide its own submission (R16-02), even though it holds sandbox_approver
    out2 = client.post("/sandbox/v1/lifecycle/checks", headers={**H_OP, **_idem()},
                       json={"assets": [{"asset_id": "d2", "kind": "domain"}]}).json()
    item2 = next(i for i in client.get("/sandbox/v1/approvals", headers=H_OP).json()["items"]
                 if i["approval_id"] == out2["approval_id"])
    r2 = client.post(f"/sandbox/v1/approvals/{out2['approval_id']}/decision", headers={**H_OP, **_idem()},
                     json={"decision": "approve", "asset_hash": item2["asset_hash"], "note": "self"})
    assert r2.status_code == 409 and r2.json()["error_code"] == "SELF_APPROVAL"
    # a decided approval is final: a second (reject) decision is refused (resubmission makes a new approval)
    r3 = client.post(f"/sandbox/v1/approvals/{aid}/decision", headers={**H_SYN, **_idem()},
                     json={"decision": "reject", "asset_hash": item["asset_hash"], "note": "again"})
    assert r3.status_code == 409 and r3.json()["error_code"] == "ALREADY_DECIDED"
