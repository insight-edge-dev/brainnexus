"""W06 standard content pipeline over the sandbox API (/sandbox/v1/pipeline/*), DB-backed.

Human calendar entry -> W06 (work plan, strategy, draft, fact-check, creative package, candidate, compliance
record) -> PENDING approval of the exact hash -> scheduling refused before approval -> human GO -> W14
preparation (NOT_PUBLISHED). Covers idempotent replay, cross-brand/tenant denial, the approval hash binding,
steps 9-10 never produced and zero publications. Uses brand-a2 channel 3 on dates no other module uses.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain import seed_knowledge as seed
from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.tests.conftest import B2, P_B2, T1, TOKEN_TABLE, TOKENS, principal

PUB = secrets.token_urlsafe(32)
APPR = secrets.token_urlsafe(32)
READER = secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    PUB: {"actor_id": "actor-w06-pub", "roles": ["publisher"], "tenant_id": T1, "brand_id": B2, "property_id": P_B2},
    APPR: {"actor_id": "actor-w06-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B2,
           "property_id": None},
    READER: {"actor_id": "actor-w06-viewer", "roles": ["viewer"], "tenant_id": T1, "brand_id": B2,
             "property_id": None},
}
H = {"Authorization": f"Bearer {PUB}"}
H_APP = {"Authorization": f"Bearer {APPR}"}
H_RO = {"Authorization": f"Bearer {READER}"}
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}        # T1 / B1: another brand
H_T2 = {"Authorization": f"Bearer {TOKENS['publisher_t2']}"}   # T2: another tenant
WA3 = f"{B2}-whatsapp-3"
BASE = "/sandbox/v1/pipeline"
DAY = date.today() + timedelta(days=61)


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-w06-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.connect() as c:
        have = c.execute(text("SELECT count(*) FROM memory_items WHERE brand_id=:b AND kind='knowledge'"),
                         {"b": B2}).scalar_one()
    if not have:
        mem = BrandMemory(db)
        ed = principal(actor="editor-a2", roles=("brand_editor",), brand=B2, prop=None, human=True)
        for kind, title, content, tags in seed.ITEMS:
            mem.add_knowledge(ed, B2, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF, tags=tags)
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def _entry(client, slot: str, topic: str) -> str:
    r = client.post("/sandbox/v1/calendar/entries", headers={**H, **_idem()},
                    json={"brand_id": B2, "property_id": P_B2, "channel_id": WA3, "planned_date": DAY.isoformat(),
                          "slot_local": slot, "topic": topic, "category": "education"})
    assert r.status_code == 201, r.text
    return r.json()["entry_id"]


@pytest.fixture(scope="module")
def run(client):
    eid = _entry(client, "07:15", "Forex risk management basics for the standard pipeline")
    h = {**H, **_idem()}
    r = client.post(f"{BASE}/runs", headers=h, json={"brand_id": B2, "entry_id": eid})
    assert r.status_code == 202, r.text
    body = r.json()
    replay = client.post(f"{BASE}/runs", headers=h, json={"brand_id": B2, "entry_id": eid})
    assert replay.status_code == 202 and replay.json() == body  # same key: stored response, never a re-run
    return eid, body


def test_w06_run_ends_pending_human_approval(client, run):
    eid, body = run
    final = body["final"]
    assert final["spec_workflow_id"] == "W06" and final["status"] == "AWAITING_APPROVAL", final
    assert body["entry_status"] == "AWAITING_APPROVAL" and body["published"] is False
    st = {s["index"]: s for s in final["steps"]}
    assert [st[i]["status"] for i in range(1, 8)] == ["COMPLETED", "COMPLETED", "DRAFT", "COMPLETED", "COMPLETED",
                                                       "COMPLETED", "NEEDS_REVIEW"]
    assert st[8]["status"] == "BLOCKED_BY_POLICY" and st[9]["status"] == st[10]["status"] == "NOT_REACHED"
    assert final["performance_record"] is None and final["learning_ticket"] is None
    assert final["opportunity"]["basis"] == "human_entry" and final["opportunity"]["score"] is None
    assert final["compliance_decision"] == "HOLD_FOR_HUMAN_APPROVAL" and final["fact_check_decision"] == \
        "PASS_TO_NEXT_OWNER"
    assert final["passport"]["kind"] in ("assembled_context_reference", "W20_handoff")


def test_approval_binds_exact_hash_and_scheduling_waits_for_it(client, run, admin_engine):
    eid, body = run
    final = body["final"]
    with admin_engine.connect() as c:
        a = c.execute(text("SELECT asset_sha256, author_id, decision FROM approvals WHERE approval_id=:a"),
                      {"a": uuid.UUID(final["approval_id"])}).mappings().one()
    assert a["asset_sha256"] == final["asset_sha256"] == final["hash_chain"]["candidate"]
    assert a["author_id"] == "agent:A15" and a["decision"] == "PENDING"
    early = client.post(f"{BASE}/runs/{final['execution_id']}/schedule", headers={**H, **_idem()},
                        params={"brand_id": B2})
    assert early.status_code == 409 and early.json()["error_code"] == "NOT_APPROVED"
    wrong = client.post(f"/sandbox/v1/approvals/{final['approval_id']}/decision", headers={**H_APP, **_idem()},
                        json={"decision": "approve", "asset_hash": "0" * 64, "note": "wrong hash"})
    assert wrong.status_code == 409 and wrong.json()["error_code"] == "ASSET_HASH_MISMATCH"
    ok = client.post(f"/sandbox/v1/approvals/{final['approval_id']}/decision", headers={**H_APP, **_idem()},
                     json={"decision": "approve", "asset_hash": final["asset_sha256"], "note": "W06 test"})
    assert ok.status_code == 200, ok.text
    got = client.get(f"{BASE}/runs/{final['execution_id']}", headers=H, params={"brand_id": B2}).json()
    assert got["approval_decision"] == "GO" and "W14" in got["steps"][7]["note"]
    s = client.post(f"{BASE}/runs/{final['execution_id']}/schedule", headers={**H, **_idem()},
                    params={"brand_id": B2})
    assert s.status_code == 202, s.text
    sj = s.json()
    assert sj["schedule_status"] == "PREPARED" and sj["publish_state"] == "NOT_PUBLISHED" and not sj["published"]
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM schedule_intents WHERE entry_id=:e AND publish_state<>"
                              "'NOT_PUBLISHED'"), {"e": uuid.UUID(eid)}).scalar_one() == 0


def test_writes_need_role_key_and_scope(client, run):
    eid, body = run
    assert client.post(f"{BASE}/runs", headers={**H_RO, **_idem()},
                       json={"brand_id": B2, "entry_id": eid}).status_code == 403
    assert client.post(f"{BASE}/runs", headers=H, json={"brand_id": B2, "entry_id": eid}).status_code == 400
    other = client.post(f"{BASE}/runs", headers={**H1, **_idem()}, json={"brand_id": B2, "entry_id": eid})
    assert other.status_code == 403 and other.json()["error_code"] == "SCOPE_DENIED"
    assert client.post(f"{BASE}/runs", headers={**H1, **_idem()}, json={"entry_id": eid}).status_code == 404
    assert client.get(f"{BASE}/runs/{body['final']['execution_id']}", headers=H1).status_code == 404
    assert client.get(f"{BASE}/runs/{body['final']['execution_id']}", headers=H_T2).status_code == 404
    again = client.post(f"{BASE}/runs", headers={**H, **_idem()}, json={"brand_id": B2, "entry_id": eid})
    assert again.status_code == 409  # the entry is no longer PLANNED: no second run for the same entry


def test_list_and_no_publication(client, run, admin_engine):
    items = client.get(f"{BASE}/runs", headers=H, params={"brand_id": B2}).json()["items"]
    assert run[1]["final"]["execution_id"] in {i["execution_id"] for i in items}
    assert all(i["published"] is False and i["spec_workflow_id"] == "W06" for i in items)
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM schedule_intents WHERE publish_state<>'NOT_PUBLISHED'")
                         ).scalar_one() == 0
