"""Mission 37: per-brand client knowledge base over the existing memory services (DB-backed), and an onboarded
client whose approved knowledge lets a scheduled automation reach the independent approval gate (mock, unpublished)."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess
from brain_nexus.scenarios.inprocess import DEFAULT_TOPIC, FULLER
from brain_nexus.tests.m41lg_support import authorize_category

C, B, OTHER = "m37k-client", "m37k-brand", "m37k-other"
T = {k: secrets.token_urlsafe(32) for k in ("padmin", "writer", "editor", "reviewer", "runner", "author", "approver",
                                            "other", "viewer")}
TABLE = {
    T["padmin"]: {"actor_id": "m37k-padmin", "roles": ["platform_admin"], "tenant_id": "platform-operator",
                  "human": True},
    T["writer"]: {"actor_id": "m37k-writer", "roles": ["viewer"], "tenant_id": C, "brand_id": B, "human": True},
    T["editor"]: {"actor_id": "m37k-editor", "roles": ["brand_editor"], "tenant_id": C, "brand_id": B, "human": True},
    T["reviewer"]: {"actor_id": "m37k-reviewer", "roles": ["brand_editor"], "tenant_id": C, "brand_id": B,
                    "human": True},
    T["runner"]: {"actor_id": "m37k-runner", "roles": ["automation_runner", "publisher", "brand_editor"],
                  "tenant_id": C, "brand_id": B},
    T["author"]: {"actor_id": "m37k-author", "roles": ["brand_editor", "publisher"], "tenant_id": C, "brand_id": B,
                  "human": True},
    T["approver"]: {"actor_id": "m37k-approver", "roles": ["sandbox_approver"], "tenant_id": C, "brand_id": B,
                    "human": True},
    T["other"]: {"actor_id": "m37k-other", "roles": ["brand_editor"], "tenant_id": C, "brand_id": OTHER,
                 "human": True},
    T["viewer"]: {"actor_id": "m37k-viewer", "roles": ["client_viewer"], "tenant_id": C, "brand_id": B,
                  "human": True},
}


def H(k, idem=False):
    h = {"Authorization": f"Bearer {T[k]}"}
    if idem:
        h["Idempotency-Key"] = f"m37k-{uuid.uuid4()}"
    return h


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m37k-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m37k-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m37k-cfg") / "absent.json"))
    with inprocess.build_client(settings, db, TABLE) as client:
        r = client.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
            "tenant_id": C, "display_name": "Knowledge client (synthetic)",
            "brands": [{"brand_id": B, "name": "KB brand"}, {"brand_id": OTHER, "name": "Other brand"}]})
        assert r.status_code == 201, r.text
        a = client.post(f"/sandbox/v1/platform/clients/{C}/status", headers=H("padmin"),
                        json={"status": "active", "reason": "onboarded", "expected_version": r.json()["version"]})
        assert a.status_code == 200, a.text
        # Mission 41 Lane G (finding 11): production runs take the category from the record, so the Super Admin
        # records the forex category this client's content always used (it was a hard-coded default before)
        authorize_category(client, H("padmin"), C)
        yield client
    mp.undo()


def test_document_review_is_independent_and_brand_isolated(c):
    doc = {"brand_id": B, "title": "Brand risk policy", "source_ref": "synthetic:m37k:policy",
           "content": "We teach position sizing and stop-loss discipline. We never promise returns.",
           "topic": DEFAULT_TOPIC}
    r = c.post("/sandbox/v1/knowledge/documents", headers=H("writer"), json=doc)
    assert r.status_code == 201, r.text
    cid = r.json()["chunk_ids"][0]
    kb = c.get(f"/sandbox/v1/knowledge?brand_id={B}", headers=H("editor")).json()
    assert kb["pending_review"] >= 1 and kb["chunks"][0]["approval_state"] == "PENDING" == r.json()["approval_state"]
    # what an editor of the brand adds counts at once, and the answer says so (Mission 45)
    own = c.post("/sandbox/v1/knowledge/documents", headers=H("editor"), json={**doc, "title": "Opening hours", "content": "The desk answers on weekdays."})
    assert own.status_code == 201 and own.json()["approval_state"] == "APPROVED"
    kb = c.get(f"/sandbox/v1/knowledge?brand_id={B}", headers=H("editor")).json()
    assert {x["chunk_id"]: x["approval_state"] for x in kb["chunks"]}[own.json()["chunk_ids"][0]] == "APPROVED"
    assert c.post("/sandbox/v1/knowledge/documents", headers=H("other"), json=doc).status_code == 403
    assert c.get(f"/sandbox/v1/knowledge?brand_id={B}", headers=H("other")).status_code == 403
    assert c.get(f"/sandbox/v1/knowledge?brand_id={B}", headers=H("viewer")).status_code == 403
    assert c.post("/sandbox/v1/knowledge/documents", headers=H("runner"), json=doc).status_code == 403
    ok = c.post(f"/sandbox/v1/knowledge/chunks/{cid}/review", headers=H("reviewer"),
                json={"brand_id": B, "decision": "APPROVED", "note": "independent review"})
    assert ok.status_code == 200, ok.text
    item = c.post("/sandbox/v1/knowledge/items", headers=H("editor"), json={
        "brand_id": B, "kind": "tone", "title": "Voice", "content": "Calm, precise, no hype.",
        "source_ref": "synthetic:m37k:tone"})
    assert item.status_code == 201
    assert c.post("/sandbox/v1/knowledge/items", headers=H("writer"), json={
        "brand_id": B, "kind": "tone", "title": "Voice", "content": "x" * 10,
        "source_ref": "synthetic:m37k:tone"}).status_code == 403


def test_seeded_knowledge_lets_a_scheduled_automation_reach_approval(c, db, admin_engine):
    for i, (title, content) in enumerate(FULLER):
        c.post("/sandbox/v1/knowledge/items", headers=H("editor"), json={
            "brand_id": B, "kind": "knowledge", "title": title, "content": content[:4000],
            "source_ref": f"synthetic:m37k:fuller#{i}", "topic": DEFAULT_TOPIC})
        r = c.post("/sandbox/v1/knowledge/documents", headers=H("writer"), json={
            "brand_id": B, "title": title, "content": content, "source_ref": f"synthetic:m37k:doc#{i}",
            "domain": "financial", "topic": DEFAULT_TOPIC})
        for cid in r.json()["chunk_ids"]:
            assert c.post(f"/sandbox/v1/knowledge/chunks/{cid}/review", headers=H("reviewer"),
                          json={"brand_id": B, "decision": "APPROVED", "note": "independent review"}
                          ).status_code == 200
    a = c.post("/sandbox/v1/automations", headers=H("author"),
               json={"brand_id": B, "name": "KB daily", "template_id": "whatsapp_educational"}).json()
    aid = a["automation_id"]
    assert c.post(f"/sandbox/v1/automations/{aid}/versions/1/validate", headers=H("author")).json()["valid"]
    ap = c.post(f"/sandbox/v1/automations/{aid}/versions/1/approve", headers=H("approver"),
                json={"note": "independent"}).json()
    c.post(f"/sandbox/v1/automations/{aid}/status", headers=H("author"),
           json={"status": "active", "expected_version": ap["version"]})
    s = c.post(f"/sandbox/v1/automations/{aid}/schedules", headers=H("author"),
               json={"kind": "daily", "spec": {"times": ["07:00"]}, "timezone": "Asia/Kolkata"}).json()
    now = datetime.fromisoformat(s["next_run_at"].replace("Z", "+00:00")) + timedelta(minutes=2)
    t = c.post("/sandbox/v1/automations/scheduler/tick", headers=H("runner"), json={"now": now.isoformat()}).json()
    assert t["executed"] and t["executed"][0]["status"] == "awaiting_approval", t
    run = c.get("/sandbox/v1/automations/runs", headers=H("viewer")).json()["items"][0]
    assert run["detail"]["result"]["published"] is False
    with admin_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM publish_records WHERE tenant_id=:t"), {"t": C}).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM provider_requests WHERE tenant_id=:t AND provider_id <> 'mock'"),
                            {"t": C}).scalar() == 0
