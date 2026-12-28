"""W24 durable event processing and failure recovery over the sandbox API (DB-backed; brand-rec24, inserted here).

Subject executions are written through the real ``BrainStore`` (legal transitions only) so each failure class
is exact. An editor reports a failure event -> six executable steps -> one PENDING approval; the requester
cannot approve it, an independent approver can. A transient failure gets a bounded retry proposal; the resume
is refused before approval and, after it, re-submits the subject's objective under the plan's NEW derived
idempotency key (idempotent on repeat). A duplicate or concurrent event for a claimed failure is refused by
the recovery_claims constraint (409, nothing created, audited), a running subject is refused (out of
order), a permanent failure blocks (resume refused even after approval), another brand cannot see the subject,
and nothing is ever published.
"""

from __future__ import annotations

import json
import secrets
import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain import recovery_pipeline
from brain_nexus.agents.central_brain.contracts import ExecutionStatus, FailureRecoveryParams, ObjectiveRequest
from brain_nexus.agents.central_brain.service import CentralBrain
from brain_nexus.agents.central_brain.store import BrainStore
from brain_nexus.app import create_app
from brain_nexus.config.settings import APP_ROLE
from brain_nexus.core.authz import DevTokenAuthenticator, Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.tests.conftest import T1, TOKEN_TABLE, TOKENS
from brain_nexus.tests.wire_rules import wire_errors

B = "brand-rec24"
ED, APPR, BOTH, PAGE = (secrets.token_urlsafe(32) for _ in range(4))
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-rec-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    PAGE: {"actor_id": "actor-rec-page", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B, "property_id": "prop-rec24"},
    APPR: {"actor_id": "actor-rec-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    BOTH: {"actor_id": "actor-rec-both", "roles": ["brand_editor", "sandbox_approver"], "tenant_id": T1,
           "brand_id": B},
}
H, H_APP, H_BOTH = ({"Authorization": f"Bearer {t}"} for t in (ED, APPR, BOTH))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
REC = "/sandbox/v1/recovery"
PLAN = {"workflow_id": "W12", "steps": [
    {"step_id": "s1", "workflow_step_index": 1, "role_id": "A14", "capability_id": "C018", "disposition": "EXECUTE",
     "depends_on": [], "max_attempts": 3, "timeout_s": 20},
    {"step_id": "s2", "workflow_step_index": 2, "role_id": "A15", "capability_id": "C096", "disposition": "EXECUTE",
     "depends_on": ["s1"], "max_attempts": 3, "timeout_s": 20}], "approval": {"approver_role": "sandbox_approver"}}


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module", autouse=True)
def healthy_watchdog(tmp_path_factory):
    """Batch 5 lane E: a resume needs a readable, current, healthy watchdog state (PROVISIONAL default), so this
    module points BN_WATCHDOG_STATE at a temporary healthy state file (one service, a fresh heartbeat, a one-day
    cadence). ``test_resume_holds_when_the_watchdog_is_missing`` removes it."""
    import os
    import time

    from brain_nexus.analytics.watchdog.store import WatchdogStore

    path = tmp_path_factory.mktemp("wd") / "watchdog.sqlite"
    now = int(time.time() * 1000)
    with WatchdogStore(path).tx() as conn:
        conn.execute("INSERT INTO services VALUES ('api', 'global', 'http://127.0.0.1:1/h', 86400, 3600, ?, 'ops',"
                     " 'high', '[]', 300, 'x', ?, 'test')", (now, now))
        conn.execute("INSERT INTO heartbeats (service_id, at_ms, source) VALUES ('api', ?, 'test')", (now,))
    old = os.environ.get(recovery_pipeline.WATCHDOG_ENV)
    os.environ[recovery_pipeline.WATCHDOG_ENV] = str(path)
    yield str(path)
    if old is None:
        os.environ.pop(recovery_pipeline.WATCHDOG_ENV, None)
    else:
        os.environ[recovery_pipeline.WATCHDOG_ENV] = old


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
    limited = _resume(client, out["execution_id"], {"Authorization": f"Bearer {PAGE}"})  # Mission 46: the run belongs to no property
    assert (limited.status_code, limited.json()["error_code"]) == (403, "SCOPE_DENIED")
    res = _resume(client, out["execution_id"])
    assert res.status_code == 202, res.text
    body = res.json()
    assert body["created"] is True and body["new_idempotency_key"].startswith("recovery-resume:")
    assert body["resumed_execution_id"] not in (sid, out["execution_id"]) and body["published"] is False
    again = _resume(client, out["execution_id"]).json()  # idempotent: the derived key returns the same run
    assert again["created"] is False and again["resumed_execution_id"] == body["resumed_execution_id"]
    subject = store.get(T1, B, sid)
    assert subject["idempotency_key"] != body["new_idempotency_key"]  # never the subject's own key


def test_duplicate_event_is_a_db_refused_noop_with_audit(client, store, admin_engine):
    """A second event for an already claimed failure (another key) is refused by the recovery_claims
    constraint: 409 naming the existing claim, no second run created, the refusal in the audit log."""
    sid = _subject(store)
    first = _post(client, subject_execution_id=sid, trigger="lost_heartbeat").json()
    assert first["claim_decision"] == "CLAIMED"
    r = _post(client, subject_execution_id=sid, trigger="lost_heartbeat")  # another key, same event
    assert r.status_code == 409, r.text
    err = r.json()
    assert err["error_code"] == "RECOVERY_ALREADY_CLAIMED" and first["execution_id"] in err["message"], err
    d = err["details"]
    assert d["recovery_execution_id"] == first["execution_id"] and d["failed_execution_id"] == sid
    assert d["generation"] == 1 and d["claim_status"] == "AWAITING_APPROVAL" and not wire_errors(err)
    # another trigger / event_ref for the same failure is the same failure: refused too
    other = _post(client, subject_execution_id=sid, trigger="timeout", event_ref="evt-other-1")
    assert other.status_code == 409 and other.json()["details"]["claim_id"] == d["claim_id"]
    with admin_engine.connect() as c:
        n = c.execute(text("SELECT count(*) FROM audit_log WHERE event::text LIKE :p AND event::text LIKE :q"),
                      {"p": f"%{d['claim_id']}%", "q": "%brain.recovery.claim_conflict%"}).scalar_one()
        runs = c.execute(text("SELECT count(*) FROM brain_executions WHERE"
                              " objective->'failure_recovery'->>'subject_execution_id' = :s"), {"s": sid}).scalar_one()
        claims = c.execute(text("SELECT count(*) FROM recovery_claims WHERE failed_execution_id = CAST(:s AS uuid)"),
                           {"s": sid}).scalar_one()
    assert n == 2 and runs == 1 and claims == 1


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


def test_cancelled_subject_is_never_resumed_even_after_approval(client, store):
    sid = _subject(store, final="CANCELLED", cls="TRANSIENT")  # cancelled after a transient failure
    out = _post(client, subject_execution_id=sid, trigger="worker_failure", requested_action="resume").json()
    assert out["status"] == "AWAITING_APPROVAL" and out["disposition"] == "BLOCKED", out
    assert out["resume_allowed"] is False and out["retry_schedule_s"] == []
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    r = _resume(client, out["execution_id"])
    assert r.status_code == 409 and r.json()["error_code"] == "RESUME_NOT_ALLOWED"
    assert store.get(T1, B, sid)["status"] == "CANCELLED"


def test_other_brand_cannot_recover_the_subject_and_nothing_is_published(client, store, admin_engine):
    sid = _subject(store)
    out = _post(client, headers=H1, subject_execution_id=sid, trigger="worker_failure").json()
    assert out["status"] == "HELD" and out["claim_decision"] == "REFUSED", out  # RLS: not found in brand-a1
    assert client.post(f"{REC}/events", headers=H, json={"subject_execution_id": sid,
                                                         "trigger": "timeout"}).status_code == 400  # no key
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM publish_records WHERE brand_id=:b"), {"b": B}).scalar_one() == 0


# ---- DB-enforced claim (migration 0007 recovery_claims) -------------------------------------------------
def _req(sid: str, trigger: str = "worker_failure") -> ObjectiveRequest:
    return ObjectiveRequest(objective=f"Recover from {trigger} of execution {sid} for brand {B}", brand_id=B,
                            platform="recovery", channel_id="recovery", format="recovery",
                            failure_recovery=FailureRecoveryParams(subject_execution_id=sid, trigger=trigger))


def _editor() -> Principal:
    return Principal(actor_id="actor-rec-editor", roles=frozenset({"brand_editor"}),
                     scope=Scope(tenant_id=T1, brand_id=B, property_id=None))


def _claim_rows(admin_engine, sid: str) -> list[dict]:
    with admin_engine.connect() as c:
        return [dict(r) for r in c.execute(text(
            "SELECT claim_id, generation, recovery_execution_id, failed_status FROM recovery_claims"
            " WHERE failed_execution_id = CAST(:s AS uuid) ORDER BY generation"), {"s": sid}).mappings()]


def test_concurrent_events_claim_a_failure_exactly_once(db, settings, store, admin_engine):
    """Eight threads, eight connections, eight idempotency keys, one failure: exactly one run is created
    (the claim INSERT and the run share a transaction); every other one gets RecoveryClaimConflict naming the
    winner and leaves no run behind. No workflow runs here (create only)."""
    sid = _subject(store)
    brain = CentralBrain(db, settings)
    n = 8
    gate = threading.Barrier(n)
    won: list[str] = []
    lost: list[dict] = []
    other: list[BaseException] = []

    def go(i: int) -> None:
        gate.wait()
        try:
            row, created = recovery_pipeline.create_claimed_run(brain, _editor(), _req(sid), f"conc-{sid}-{i}",
                                                                f"corr-conc-{i}")
            assert created
            won.append(str(row["execution_id"]))
        except recovery_pipeline.RecoveryClaimConflict as e:
            lost.append(e.details)
        except BaseException as e:  # noqa: BLE001 - surfaced below
            other.append(e)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not other, other
    assert len(won) == 1 and len(lost) == n - 1, (won, lost)
    assert {d["recovery_execution_id"] for d in lost} == set(won) and {d["generation"] for d in lost} == {1}
    claims = _claim_rows(admin_engine, sid)
    assert len(claims) == 1 and str(claims[0]["recovery_execution_id"]) == won[0]
    with admin_engine.connect() as c:
        runs = c.execute(text("SELECT count(*) FROM brain_executions WHERE"
                              " objective->'failure_recovery'->>'subject_execution_id' = :s"), {"s": sid}).scalar_one()
    assert runs == 1


def test_uncommitted_claim_blocks_then_wins_by_constraint(db, settings, store, admin_engine):
    """Deterministic interleaving: connection A inserts a run + claim and keeps its transaction open; B's
    pre-check cannot see it, so B reaches the INSERT and waits on the unique index; when A commits, B's
    ON CONFLICT DO NOTHING returns nothing and B is refused naming A's claim (the DB decided, not the read)."""
    sid = _subject(store)
    brain = CentralBrain(db, settings)
    a_run = uuid.uuid4()
    cid = recovery_pipeline.claim_id_for(T1, sid, 1)
    result: dict = {}

    def b() -> None:
        try:
            result["row"] = recovery_pipeline.create_claimed_run(brain, _editor(), _req(sid, "timeout"),
                                                                 f"block-{sid}-b", "corr-block-b")
        except recovery_pipeline.RecoveryClaimConflict as e:
            result["conflict"] = e.details

    with db.scoped(T1, B) as conn:
        conn.execute(text(
            "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id,"
            " idempotency_key, request_sha256, temporal_workflow_id, status, objective)"
            " VALUES (:e, :t, :b, NULL, 'actor-rec-editor', 'corr-block-a', :k, :h, :w, 'RECEIVED',"
            " CAST(:o AS jsonb))"),
            {"e": a_run, "t": T1, "b": B, "k": f"block-{sid}-a", "h": "0" * 64, "w": f"central-brain-{a_run}",
             "o": json.dumps(_req(sid).model_dump(mode="json"))})
        conn.execute(text(
            "INSERT INTO recovery_claims (claim_id, tenant_id, brand_id, failed_execution_id, failed_status,"
            " generation, recovery_execution_id, trigger, claimed_by)"
            " VALUES (:c, :t, :b, CAST(:s AS uuid), 'FAILED', 1, :e, 'worker_failure', 'actor-rec-editor')"),
            {"c": cid, "t": T1, "b": B, "s": sid, "e": a_run})
        tb = threading.Thread(target=b)
        tb.start()
        tb.join(1.5)
        assert tb.is_alive(), result  # blocked on the unique index, not decided by its own read
    tb.join(30)
    assert "row" not in result and result["conflict"]["claim_id"] == str(cid), result
    assert result["conflict"]["recovery_execution_id"] == str(a_run)
    assert [str(c["recovery_execution_id"]) for c in _claim_rows(admin_engine, sid)] == [str(a_run)]


def test_claim_is_released_only_when_the_claiming_run_ended_failed(db, settings, store, admin_engine):
    sid = _subject(store)
    brain = CentralBrain(db, settings)
    row, created = recovery_pipeline.create_claimed_run(brain, _editor(), _req(sid), f"rel-{sid}-1", "corr-rel-1")
    assert created
    with pytest.raises(recovery_pipeline.RecoveryClaimConflict):  # live (RECEIVED) claim
        recovery_pipeline.create_claimed_run(brain, _editor(), _req(sid), f"rel-{sid}-2", "corr-rel-2")
    store.transition(T1, B, str(row["execution_id"]), ExecutionStatus.FAILED, reason="test: recovery run failed",
                     fields={"failure": {"failure_class": "TRANSIENT", "message": "test"}})
    row2, created2 = recovery_pipeline.create_claimed_run(brain, _editor(), _req(sid), f"rel-{sid}-3", "corr-rel-3")
    assert created2
    again, created3 = recovery_pipeline.create_claimed_run(brain, _editor(), _req(sid), f"rel-{sid}-3", "corr-rel-3")
    assert created3 is False and again["execution_id"] == row2["execution_id"]  # same key: the stored run
    assert [c["generation"] for c in _claim_rows(admin_engine, sid)] == [1, 2]


def test_no_claim_for_a_running_or_missing_subject(db, settings, store, admin_engine):
    brain = CentralBrain(db, settings)
    sid = _subject(store, final="RUNNING")
    _, created = recovery_pipeline.create_claimed_run(brain, _editor(), _req(sid), f"run-{sid}", "corr-run")
    assert created and _claim_rows(admin_engine, sid) == []  # the pipeline refuses it (OUT_OF_ORDER)
    ghost = str(uuid.uuid4())
    _, created = recovery_pipeline.create_claimed_run(brain, _editor(), _req(ghost), f"ghost-{ghost}", "corr-g")
    assert created and _claim_rows(admin_engine, ghost) == []  # the pipeline refuses it (not found)


def test_recovery_claims_are_append_only_and_brand_scoped(db, store, admin_engine):
    with admin_engine.connect() as c:
        forced = c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class"
                                " WHERE relname='recovery_claims' AND relkind='r'")).scalar_one()
        privs = set(c.execute(text(
            "SELECT privilege_type FROM information_schema.role_table_grants WHERE table_name='recovery_claims'"
            " AND grantee=:r"), {"r": APP_ROLE}).scalars())
    assert forced is True and privs == {"SELECT", "INSERT"}, privs  # no UPDATE / DELETE for the app
    sid = _subject(store)
    with db.scoped(T1, B) as conn:
        assert conn.execute(text("SELECT count(*) FROM recovery_claims")).scalar_one() >= 0
    for stmt in ("UPDATE recovery_claims SET generation = generation + 10", "DELETE FROM recovery_claims"):
        with pytest.raises(DBAPIError):
            with db.scoped(T1, B) as conn:
                conn.execute(text(stmt))
    with db.scoped(T1, "brand-a1") as conn:  # another brand of the same tenant sees no rec24 claim
        assert conn.execute(text("SELECT count(*) FROM recovery_claims WHERE brand_id=:b"),
                            {"b": B}).scalar_one() == 0
    with pytest.raises(DBAPIError):  # the brand predicate also guards writes
        with db.scoped(T1, "brand-a1") as conn:
            conn.execute(text(
                "INSERT INTO recovery_claims (claim_id, tenant_id, brand_id, failed_execution_id, failed_status,"
                " generation, recovery_execution_id, trigger, claimed_by)"
                " VALUES (:c, :t, :b, CAST(:s AS uuid), 'FAILED', 99, CAST(:s AS uuid), 'timeout', 'x')"),
                {"c": uuid.uuid4(), "t": T1, "b": B, "s": sid})


def test_resume_holds_when_the_watchdog_is_missing(client, store, monkeypatch):
    """Batch 5 lane E: MISSING watchdog state -> the plan refuses a resume; an approved plan is refused at resume
    time too (WATCHDOG_UNHEALTHY), and nothing is re-submitted."""
    sid = _subject(store)
    monkeypatch.delenv(recovery_pipeline.WATCHDOG_ENV, raising=False)
    out = _post(client, headers=H, subject_execution_id=sid, trigger="worker_failure", requested_action="resume").json()
    assert out["status"] == "AWAITING_APPROVAL" and out["disposition"] == "RETRY_PROPOSED", out
    assert out["resume_allowed"] is False and any("watchdog state MISSING" in r for r in out["refusals"])


def test_the_checks_of_one_run_say_what_it_was_continued_as(client, store, monkeypatch):
    """Mission 45: the page of a failed run asks for its own checks. The run that was started instead is found by the
    plan's stored key, so it is still there after a reload; another run and another brand see nothing of it."""
    sid, other = _subject(store), _subject(store)

    def checks(subject=sid, headers=H, **q):
        r = client.get(f"{REC}/events", headers=headers, params={"subject_execution_id": subject, **q})
        assert r.status_code == 200, r.text
        return r.json()

    first = checks()
    assert first["items"] == [] and first["may_continue_now"] is True
    out = _post(client, subject_execution_id=sid, trigger="worker_failure", requested_action="resume").json()
    waits = checks()["items"]
    assert [(i["execution_id"], i["approval_decision"], i["resumed_execution_id"]) for i in waits] == [
        (out["execution_id"], "PENDING", None)]
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    new = _resume(client, out["execution_id"]).json()["resumed_execution_id"]
    done = checks()["items"]
    assert [(i["execution_id"], i["approval_decision"], i["resumed_execution_id"]) for i in done] == [
        (out["execution_id"], "GO", new)]
    whole = client.get(f"{REC}/events", headers=H).json()["items"]  # the list of the brand says the same
    assert next(i for i in whole if i["execution_id"] == out["execution_id"])["resumed_execution_id"] == new
    assert checks(other)["items"] == [] and checks(headers=H1)["items"] == []
    monkeypatch.delenv(recovery_pipeline.WATCHDOG_ENV, raising=False)
    assert checks()["may_continue_now"] is False


def test_approved_resume_is_refused_when_the_watchdog_becomes_missing(client, store, monkeypatch):
    sid = _subject(store)
    out = _post(client, headers=H, subject_execution_id=sid, trigger="worker_failure", requested_action="resume").json()
    assert out["resume_allowed"] is True, out
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    monkeypatch.delenv(recovery_pipeline.WATCHDOG_ENV, raising=False)
    r = _resume(client, out["execution_id"])
    assert r.status_code == 409 and r.json()["error_code"] == "WATCHDOG_UNHEALTHY", r.text


def test_rejected_recovery_keeps_its_claim_and_history(client, store, admin_engine):
    """Batch 5 lane E (PROVISIONAL default, verified): a REJECTED recovery decision is final and keeps its history;
    the claim is not released silently, so a new event for the same failure is refused (409) instead of starting a
    reassessment. A reassessment needs an explicit new attempt (not implemented: owner decision)."""
    sid = _subject(store)
    out = _post(client, headers=H, subject_execution_id=sid, trigger="worker_failure", requested_action="assess").json()
    assert out["status"] == "AWAITING_APPROVAL", out
    assert _decide(client, out["approval_id"], H_APP, decision="reject").status_code == 200
    again = _post(client, headers=H, subject_execution_id=sid, trigger="worker_failure", requested_action="assess")
    assert again.status_code == 409, again.text
    assert again.json()["details"]["recovery_execution_id"] == out["execution_id"]
    with admin_engine.connect() as c:
        dec = c.execute(text("SELECT decision FROM approvals WHERE approval_id=:a"),
                        {"a": uuid.UUID(out["approval_id"])}).scalar_one()
        claims = c.execute(text("SELECT count(*) FROM recovery_claims WHERE failed_execution_id = CAST(:s AS uuid)"),
                           {"s": sid}).scalar_one()
    assert dec == "REJECTED" and claims == 1
    assert _decide(client, out["approval_id"], H_APP).json()["error_code"] == "ALREADY_DECIDED"  # final
