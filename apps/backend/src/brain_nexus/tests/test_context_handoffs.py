"""W20 context handoffs over the sandbox API (/sandbox/v1/context/*), DB-backed (T03 durable task records).

Uses its own brand (brand-a5, inserted here). Flow: a planned calendar entry -> handoff to W12 -> Context
Passport from brand memory (a cross-brand-looking item, a secret-like item and a restricted item are
excluded) -> envelope for the registry owner (A14 / C018) -> durable task record + receipt -> PENDING
approval; the requester cannot accept its own handoff; another human accepts it. Missing and foreign
subjects hold before any record; a revoked subject approval blocks the handoff (R02-07); idempotency;
isolation; the table refuses edits, deletes and a second decision; a task ID can never exist twice.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain import seed_knowledge as seed
from brain_nexus.agents.handoff.repository import HandoffConflict, HandoffStore
from brain_nexus.app import create_app
from brain_nexus.core import audit
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.memory.brand_memory import BrandMemory
from brain_nexus.tests.conftest import B1, B3, T1, T2, TOKEN_TABLE, TOKENS, principal

B5 = "brand-a5"
PUB = secrets.token_urlsafe(32)
APPR = secrets.token_urlsafe(32)
BOTH = secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    PUB: {"actor_id": "actor-ctx-pub", "roles": ["publisher"], "tenant_id": T1, "brand_id": B5},
    APPR: {"actor_id": "actor-ctx-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B5},
    BOTH: {"actor_id": "actor-ctx-both", "roles": ["publisher", "sandbox_approver"], "tenant_id": T1,
           "brand_id": B5},
}
H = {"Authorization": f"Bearer {PUB}"}
H_APP = {"Authorization": f"Bearer {APPR}"}
H_BOTH = {"Authorization": f"Bearer {BOTH}"}
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / B1
H_T2 = {"Authorization": f"Bearer {TOKENS['publisher_t2']}"}  # T2 / B3
CAL, CTX = "/sandbox/v1/calendar", "/sandbox/v1/context"
START = date.today() + timedelta(days=6)
FAKE_KEY = "sk-" + "Z" * 24  # secret-like test string (not a credential)


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand A5 (context tests)') ON CONFLICT DO NOTHING"),
                  {"b": B5, "t": T1})
    mem = BrandMemory(db)
    ed = principal(actor="editor-a5", roles=("brand_editor",), brand=B5, prop=None, human=True)
    for kind, title, content, tags in seed.ITEMS:
        mem.add_knowledge(ed, B5, kind=kind, title=title, content=content, source_ref=seed.SOURCE_REF, tags=tags)
    secret = mem.add_knowledge(ed, B5, kind="knowledge", title="Integration note",
                               content=f"api_key = {FAKE_KEY}", source_ref="manual:ctx-test", tags=("stop",))
    restricted = mem.add_knowledge(ed, B5, kind="knowledge", title="Platform export", content="Restricted rows.",
                                   source_ref="manual:ctx-test", tags=("restricted",))
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))
    c.secret_item_id, c.restricted_item_id = str(secret), str(restricted)  # type: ignore[attr-defined]
    return c


def _entry(client, channel: str, day: date, topic: str, headers=H, brand=B5) -> dict:
    r = client.post(f"{CAL}/entries", headers={**headers, **_idem()}, json={
        "brand_id": brand, "channel_id": channel, "planned_date": day.isoformat(), "slot_local": "10:00",
        "topic": topic, "category": "forex", "format": "text_post"})
    assert r.status_code == 201, r.text
    return r.json()


def _handoff(client, subject_id: str, kind="calendar_entry", headers=H, key=None, **over) -> dict:
    body = {"brand_id": B5, "subject_kind": kind, "subject_id": subject_id, "target_workflow_id": "W12",
            "purpose": "Draft the stop loss explainer", **over}
    r = client.post(f"{CTX}/handoffs", headers={**headers, **(key or _idem())}, json=body)
    assert r.status_code == 202, r.text
    return r.json()


def _decide(client, approval_id: str, decision: str = "approve", headers=H_APP):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "context test"})


def test_handoff_records_passport_task_and_human_accepts(client, admin_engine, settings):
    e = _entry(client, f"{B5}-whatsapp-1", START, "Stop loss orders explained")
    out = _handoff(client, e["entry_id"], headers=H_BOTH, due_date=(START - timedelta(days=1)).isoformat())
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W20", out
    assert out["receiver_role_id"] == "A14" and out["receiver_capability_id"] == "C018"
    assert out["sources"] >= 1 and out["published"] is False and out["task_id"]
    h = client.get(f"{CTX}/handoffs/{out['task_id']}", headers=H).json()
    assert h["status"] == "PENDING_ACCEPTANCE" and h["origin_workflow_id"] == "W20" and h["niche_id"] is None
    assert h["subject_id"] == e["entry_id"] and h["target_workflow_id"] == "W12"
    assert all(s["classification"] == "fact" for s in h["sources"]) and h["receipt_checks"]
    assert all(h["receipt_checks"].values()) and "not a cryptographic signature" in h["seal_kind"]
    excluded = {x["item_id"]: x["reason"] for x in h["excluded"]}
    assert "secret" in excluded[client.secret_item_id] and "restricted" in excluded[client.restricted_item_id]
    assert FAKE_KEY not in str(h)  # references only: the secret-like content is never copied
    listed = client.get(f"{CTX}/handoffs", headers=H, params={"status": "PENDING_ACCEPTANCE"}).json()["items"]
    assert out["task_id"] in {x["task_id"] for x in listed}
    r = _decide(client, out["approval_id"], headers=H_BOTH)  # the requester cannot accept its own handoff
    assert r.status_code == 409 and r.json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"]).status_code == 200
    h = client.get(f"{CTX}/handoffs/{out['task_id']}", headers=H).json()
    assert h["status"] == "ACCEPTED" and h["decided_by"] == "actor-ctx-approver" and h["decided_at"]
    with admin_engine.connect() as c:
        rows = [dict(x) for x in c.execute(text(
            "SELECT tenant_id, chain_index, event, prev_hash, record_hash, key_id FROM audit_log WHERE tenant_id=:t"
            " ORDER BY chain_index"), {"t": T1}).mappings()]
        n_pub = c.execute(text("SELECT count(*) FROM publish_records WHERE brand_id=:b"), {"b": B5}).scalar_one()
    assert audit.verify_chain_keys(rows, {settings.audit_key_id: settings.audit_hmac_key})[0]
    types = {x["event"]["envelope"]["event_type"] for x in rows}
    assert {"handoff.task_recorded", "handoff.accepted"} <= types and n_pub == 0


def test_missing_foreign_and_revoked_subjects_never_hand_off(client, admin_engine):
    missing = _handoff(client, str(uuid.uuid4()))
    assert missing["status"] == "HELD" and "R09-02" in (missing["failure_message"] or ""), missing
    foreign = _entry(client, f"{B1}-whatsapp-2", START, "Forex sessions", headers=H1, brand=B1)
    held = _handoff(client, foreign["entry_id"])  # another brand's entry is simply not in this scope
    assert held["status"] == "HELD" and held["task_id"] is None
    # R02-07: a subject whose approval was revoked by policy is blocked with its dependent artifacts
    e = _entry(client, f"{B5}-whatsapp-3", START + timedelta(days=1), "Risk management for forex beginners")
    g = client.post(f"{CAL}/entries/{e['entry_id']}/generate", headers={**H, **_idem()})
    assert g.status_code == 202, g.text
    aid = g.json()["execution"]["approval_id"]
    assert aid, g.json()
    with admin_engine.begin() as c:  # stands in for a W26 revocation (covered end to end in test_policy_changes)
        c.execute(text("UPDATE approvals SET decision='REVOKED', revoked_reason='ctx test', revoked_at=now()"
                       " WHERE approval_id=:a"), {"a": uuid.UUID(aid)})
    blocked = _handoff(client, e["entry_id"])
    assert blocked["status"] in ("HELD", "DENIED") and "R02-07" in (blocked["failure_message"] or ""), blocked
    with admin_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM context_handoffs WHERE brand_id=:b AND subject_id = ANY(:s)"),
                      {"b": B5, "s": [foreign["entry_id"], e["entry_id"]]}).scalar_one()
    assert n == 0


def test_handoff_api_validation_idempotency_and_isolation(client):
    e = _entry(client, f"{B5}-whatsapp-4", START + timedelta(days=2), "Leverage explained")
    key = _idem()
    a = _handoff(client, e["entry_id"], key=key)
    b = _handoff(client, e["entry_id"], key=key)
    assert a["execution_id"] == b["execution_id"] and a["task_id"] == b["task_id"]
    body = {"brand_id": B5, "subject_kind": "calendar_entry", "subject_id": e["entry_id"],
            "target_workflow_id": "W12", "purpose": "A different purpose"}
    assert client.post(f"{CTX}/handoffs", headers={**H, **key}, json=body).status_code == 409
    assert client.post(f"{CTX}/handoffs", headers=H, json=body).status_code == 400  # no Idempotency-Key
    assert client.post(f"{CTX}/handoffs", headers={**H, **_idem()},
                       json={**body, "target_workflow_id": "W99"}).status_code == 422
    assert client.post(f"{CTX}/handoffs", headers={**H_APP, **_idem()}, json=body).status_code == 403  # role
    assert client.get(f"{CTX}/handoffs", headers={}).status_code == 401
    for h in (H1, H_T2):  # another brand / another tenant
        assert client.get(f"{CTX}/handoffs/{a['task_id']}", headers=h).status_code == 404
        r = client.get(f"{CTX}/handoffs", headers=h, params={"brand_id": B5})
        assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
        assert client.post(f"{CTX}/handoffs", headers={**h, **_idem()}, json=body).status_code == 403


def test_context_handoffs_are_immutable_unique_and_tenant_scoped(client, admin_engine, db, settings):
    with admin_engine.connect() as c:
        row = c.execute(text("SELECT task_id, status FROM context_handoffs WHERE brand_id=:b AND status='ACCEPTED'"
                             " ORDER BY created_at LIMIT 1"), {"b": B5}).mappings().first()
    assert row is not None  # accepted in the first test
    for stmt in ("UPDATE context_handoffs SET target_workflow_id='W09' WHERE task_id=:t",
                 "UPDATE context_handoffs SET status='REJECTED' WHERE task_id=:t",  # a second decision
                 "DELETE FROM context_handoffs WHERE task_id=:t"):
        with pytest.raises(DBAPIError):
            with admin_engine.begin() as c:
                c.execute(text(stmt), {"t": row["task_id"]})
    with db.scoped(T2, None) as conn:  # forced RLS: the other tenant sees nothing
        assert conn.execute(text("SELECT count(*) FROM context_handoffs")).scalar_one() == 0
    store = HandoffStore(db, settings)
    with pytest.raises(HandoffConflict) as e:  # the same task id can never be stored in another scope
        store.create(T2, B3, task_id=row["task_id"], values={
            "property_id": None, "receiver_role_id": "A14", "receiver_capability_id": "C018",
            "target_workflow_id": "W12", "subject_kind": "calendar_entry", "subject_id": "x",
            "execution_id": str(uuid.uuid4()), "originating_owner": "actor-t2", "passport_sha256": "a" * 64,
            "envelope_sha256": "a" * 64, "record_sha256": "a" * 64, "receipt_sha256": "a" * 64,
            "context_version": "a" * 64, "policy_version": 0, "passport": {}, "record": {}, "receipt": {},
            "feedback": {}, "approval_id": uuid.uuid4()}, actor="test", correlation_id="c")
    assert e.value.code == "TASK_ID_COLLISION"


def test_a_handoff_runs_out_at_its_due_date_and_can_only_be_rejected_then(client, admin_engine):
    """Mission 45 (T03): nobody has to mark it; the day ends at the brand's own midnight."""
    e = _entry(client, f"{B5}-whatsapp-1", START + timedelta(days=3), "Risk per trade explained")
    today = datetime.now(UTC).date()
    late = _handoff(client, e["entry_id"], due_date=(today - timedelta(days=2)).isoformat())
    good = _handoff(client, e["entry_id"], due_date=(today + timedelta(days=2)).isoformat(), purpose="Draft it once more")
    shown = {x["task_id"]: x for x in client.get(f"{CTX}/handoffs", headers=H).json()["items"]}
    assert shown[late["task_id"]]["expired"] is True and shown[good["task_id"]]["expired"] is False
    r = _decide(client, late["approval_id"])
    assert r.status_code == 409 and r.json()["error_code"] == "HANDOFF_EXPIRED", r.text
    assert client.get(f"{CTX}/handoffs/{late['task_id']}", headers=H).json()["status"] == "PENDING_ACCEPTANCE"
    assert _decide(client, late["approval_id"], "reject").status_code == 200
    assert _decide(client, good["approval_id"]).status_code == 200
    done = client.get(f"{CTX}/handoffs/{late['task_id']}", headers=H).json()
    assert done["status"] == "REJECTED" and done["expired"] is False
