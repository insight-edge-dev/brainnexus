"""R16-02 regression (Batch 7 integration): the human who requested a Central Brain run can never decide its approval.

A Central Brain approval's recorded author is the drafting agent (``agent:A15``), so before this fix an actor holding
both ``publisher`` and ``sandbox_approver`` could request a run and then approve its own content (found by the B7
lane H scenario harness). The requester is now resolved server-side from ``brain_executions.actor_id``.
"""
from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient

from brain_nexus.agents.central_brain import seed_knowledge as seed
from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.tests.conftest import B2, P_B2, T1, TOKEN_TABLE, principal

DUAL = secrets.token_urlsafe(32)
OTHER = secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    DUAL: {"actor_id": "actor-b7-dual", "roles": ["publisher", "sandbox_approver"], "tenant_id": T1, "brand_id": B2,
           "property_id": P_B2},
    OTHER: {"actor_id": "actor-b7-reviewer", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B2,
            "property_id": None},
}
H_DUAL = {"Authorization": f"Bearer {DUAL}"}
H_OTHER = {"Authorization": f"Bearer {OTHER}"}
OBJ = "Create educational WhatsApp content explaining basic risk management in forex trading"


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings):
    mem = BrandMemory(db)
    ed = principal(actor="editor-b7", roles=("brand_editor",), brand=B2, prop=None, human=True)
    for kind, title, content, tags in seed.ITEMS:
        mem.add_knowledge(ed, B2, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF, tags=tags)
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def test_requester_with_approver_role_cannot_decide_own_brain_approval(client):
    body = {"objective": OBJ, "brand_id": B2, "property_id": P_B2, "platform": "whatsapp",
            "channel_id": f"{B2}-whatsapp-1"}
    r = client.post("/sandbox/v1/brain/executions", headers={**H_DUAL, **_idem()}, json=body)
    assert r.status_code == 202, r.text
    v = r.json()
    assert v["status"] == "AWAITING_APPROVAL" and v["approval_id"]
    items = client.get("/sandbox/v1/approvals", headers=H_OTHER).json()["items"]
    appr = next(i for i in items if i["approval_id"] == v["approval_id"])
    sha = appr.get("asset_sha256") or appr.get("asset_hash")

    for decision in ("approve", "reject"):
        own = client.post(f"/sandbox/v1/approvals/{v['approval_id']}/decision", headers={**H_DUAL, **_idem()},
                          json={"decision": decision, "asset_hash": sha})
        assert own.status_code == 409 and own.json()["error_code"] == "SELF_APPROVAL", own.text

    ok = client.post(f"/sandbox/v1/approvals/{v['approval_id']}/decision", headers={**H_OTHER, **_idem()},
                     json={"decision": "approve", "asset_hash": sha})
    assert ok.status_code == 200, ok.text
    assert ok.json()["decision"] == "GO" and ok.json()["approver_id"] == "actor-b7-reviewer"
