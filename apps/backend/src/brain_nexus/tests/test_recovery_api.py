"""W24 durable event processing and failure recovery over the sandbox API (DB-backed; brand-rec24, inserted here).

Subject executions are written through the real ``BrainStore`` (legal transitions only) so each failure class
is exact. An editor reports a failure event -> six executable steps -> one PENDING approval; the requester
cannot approve it, an independent approver can. A transient failure gets a bounded retry proposal; the resume
is refused before approval and, after it, re-submits the subject's objective under the plan's NEW derived
idempotency key (idempotent on repeat). A duplicate event is a no-op, a running subject is refused (out of
order), a permanent failure blocks (resume refused even after approval), another brand cannot see the subject,
and nothing is ever published.
"""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import ExecutionStatus
from brain_nexus.agents.central_brain.store import BrainStore
from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, TOKENS

B = "brand-rec24"
ED, APPR, BOTH = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-rec-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    APPR: {"actor_id": "actor-rec-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    BOTH: {"actor_id": "actor-rec-both", "roles": ["brand_editor", "sandbox_approver"], "tenant_id": T1,
           "brand_id": B},
}
H, H_APP, H_BOTH = ({"Authorization": f"Bearer {t}"} for t in (ED, APPR, BOTH))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
REC = "/sandbox/v1/recovery"
PLAN = {"workflow_id": "W12", "steps": [
    {"step_id": "s1", "workflow_step_index": 1, "role_id": "A14", "capability_id": "C018", "disposition": "EXECUTE",
     "depends_on": [], "max_attempts": 3},
    {"step_id": "s2", "workflow_step_index": 2, "role_id": "A15", "capability_id": "C096", "disposition": "EXECUTE",
     "depends_on": ["s1"], "max_attempts": 3}], "approval": {"approver_role": "sandbox_approver"}}


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand REC24 (recovery tests)') ON CONFLICT DO NOTHING"),
                  {"b": B, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


@pytest.fixture(scope="module")
def store(db, settings):
    return BrainStore(db, settings)


def _subject(store, final: str = "FAILED", cls: str = "TRANSIENT") -> str:
    """A subject execution with an exact failure, written through legal transitions only."""
    objective = {"objective": "Explain how index funds work", "brand_id": B, "platform": "whatsapp",
                 "channel_id": f"{B}-whatsapp-1", "format": "text"}
    row, _ = store.create(tenant_id=T1, brand_id=B, property_id=None, actor_id="actor-rec-editor",
                          correlation_id=f"corr-{uuid.uuid4()}", idempotency_key=f"subj-{uuid.uuid4()}",
                          request_sha256="0" * 64, objective=objective)
    eid = str(row["execution_id"])
    store.transition(T1, B, eid, ExecutionStatus.PLANNED, reason="test plan",
                     fields={"plan": PLAN, "spec_workflow_id": "W12"})
    store.transition(T1, B, eid, ExecutionStatus.RUNNING, reason="test run")
    if final == "RUNNING":
        return eid
    store.record(T1, B, eid, "step", {"attempt": 1}, step_view={"step_id": "s1", "status": "COMPLETED", "attempt": 1})
    store.record(T1, B, eid, "step", {"attempt": 3}, step_view={"step_id": "s2", "status": "FAILED", "attempt": 3})
    store.transition(T1, B, eid, ExecutionStatus(final), reason="test failure",
                     fields={"failure": {"failure_class": cls, "step_id": "s2", "message": "test failure"}})
    return eid


def _post(client, headers=H, **body):
    return client.post(f"{REC}/events", headers={**headers, **_idem()}, json=body)


def _decide(client, approval_id: str, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "recovery test"})


def _resume(client, eid, headers=H):
    return client.post(f"{REC}/events/{eid}/resume", headers={**headers, **_idem()})


def test_controls_list_the_classification_table(client):
    assert client.get(f"{REC}/controls").status_code == 401
    d = client.get(f"{REC}/controls", headers=H).json()
    assert "storage_failure" in d["triggers"] and "DEAD_LETTER" in d["dispositions"]
    assert d["backoff"]["max_recovery_retries"] == 3 and d["escalate_on_timeout"] == ["W07"] and len(d["gates"]) == 6


def test_transient_failure_retry_needs_an_independent_human_then_resumes_with_a_new_key(client, store):
    sid = _subject(store)
    # Submitted by an editor who is also an approver, so the self-approval refusal below is a real probe.
    r = _post(client, headers=H_BOTH, subject_execution_id=sid, trigger="worker_failure", requested_action="resume")
    assert r.status_code == 202, r.text
    out = r.json()
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W24", out
    assert out["claim_decision"] == "CLAIMED" and out["disposition"] == "RETRY_PROPOSED" and out["retry_attempt"] == 1
    assert out["reconcile_state"] == "NO_SIDE_EFFECT" and out["resume_allowed"] is True and out["published"] is False
    assert len(out["retry_schedule_s"]) == 3 and out["retry_schedule_s"][0] <= 2.0
    assert _resume(client, out["execution_id"]).json()["error_code"] == "RESUME_NOT_APPROVED"  # unapproved
    assert _decide(client, out["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    res = _resume(client, out["execution_id"])
    assert res.status_code == 202, res.text
    body = res.json()
    assert body["created"] is True and body["new_idempotency_key"].startswith("recovery-resume:")
    assert body["resumed_execution_id"] not in (sid, out["execution_id"]) and body["published"] is False
    again = _resume(client, out["execution_id"]).json()  # idempotent: the derived key returns the same run
    assert again["created"] is False and again["resumed_execution_id"] == body["resumed_execution_id"]
    subject = store.get(T1, B, sid)
    assert subject["idempotency_key"] != body["new_idempotency_key"]  # never the subject's own key


def test_duplicate_event_is_a_noop_with_audit(client, store, admin_engine):
    sid = _subject(store)
    first = _post(client, subject_execution_id=sid, trigger="lost_heartbeat").json()
    assert first["claim_decision"] == "CLAIMED"
    dup = _post(client, subject_execution_id=sid, trigger="lost_heartbeat").json()  # another key, same event
    assert dup["status"] == "HELD" and dup["claim_decision"] == "NO_OP_DUPLICATE", dup
    assert dup["duplicate_of"] == first["execution_id"] and dup["approval_id"] is None
    assert dup["disposition"] is None  # nothing after the claim ran
    with admin_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM audit_log WHERE event::text LIKE :p"),
                      {"p": f"%{dup['execution_id']}%"}).scalar_one()
    assert n >= 1


def test_running_subject_is_out_of_order(client, store):
    sid = _subject(store, final="RUNNING")
    out = _post(client, subject_execution_id=sid, trigger="service_restart").json()
    assert out["status"] == "HELD" and out["checkpoint_decision"] == "OUT_OF_ORDER", out
    assert any("state authority" in p for p in out["checkpoint_problems"])


def test_permanent_failure_blocks_and_resume_is_refused_even_after_approval(client, store):
    sid = _subject(store, final="DENIED", cls="POLICY_BLOCKED")
    out = _post(client, subject_execution_id=sid, trigger="worker_failure", requested_action="resume").json()
    assert out["status"] == "AWAITING_APPROVAL" and out["disposition"] == "BLOCKED", out
    assert out["resume_allowed"] is False and out["refusals"]
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    assert _resume(client, out["execution_id"]).json()["error_code"] == "RESUME_NOT_ALLOWED"


def test_other_brand_cannot_recover_the_subject_and_nothing_is_published(client, store, admin_engine):
    sid = _subject(store)
    out = _post(client, headers=H1, subject_execution_id=sid, trigger="worker_failure").json()
    assert out["status"] == "HELD" and out["claim_decision"] == "REFUSED", out  # RLS: not found in brand-a1
    assert client.post(f"{REC}/events", headers=H, json={"subject_execution_id": sid,
                                                         "trigger": "timeout"}).status_code == 400  # no key
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM publish_records WHERE brand_id=:b"), {"b": B}).scalar_one() == 0
