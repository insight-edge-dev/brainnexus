"""Approval separation of duties (R16-02): an author can never approve or reject its own submission, for every
subject kind, enforced in the backend at the single decision entry point (POST /sandbox/v1/approvals/{id}/decision).
A refusal changes nothing and is audited. Plus scope/role denials and the read-time legacy indicator.
DB-backed (throwaway Postgres via ./dev.sh test backend)."""

from __future__ import annotations

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.separation import (SOD_AUTHOR_UNKNOWN, SOD_OK, SOD_VIOLATED_LEGACY, is_self_decision,
                                         separation_state)
from brain_nexus.tests.conftest import B1, B2, B3, P_STD, T1, T2, TOKEN_TABLE, insert_approval

AUTHOR_APPROVER = secrets.token_urlsafe(32)   # an approver who is also the author of the seeded rows
OTHER_APPROVER = secrets.token_urlsafe(32)    # a different named approver in the same scope
B2_APPROVER = secrets.token_urlsafe(32)       # approver scoped to another brand of the same tenant
T2_APPROVER = secrets.token_urlsafe(32)       # approver in another tenant
PUBLISHER_ONLY = secrets.token_urlsafe(32)    # no approver role
CLIENT = secrets.token_urlsafe(32)            # client principal
TOKENS = {
    **TOKEN_TABLE,
    AUTHOR_APPROVER: {"actor_id": "sod-author", "roles": ["publisher", "sandbox_approver"], "tenant_id": T1,
                      "brand_id": B1, "property_id": None},
    OTHER_APPROVER: {"actor_id": "sod-reviewer", "roles": ["sandbox_approver"], "tenant_id": T1,
                     "brand_id": B1, "property_id": None},
    B2_APPROVER: {"actor_id": "sod-b2-reviewer", "roles": ["sandbox_approver"], "tenant_id": T1,
                  "brand_id": B2, "property_id": None},
    T2_APPROVER: {"actor_id": "sod-t2-reviewer", "roles": ["sandbox_approver"], "tenant_id": T2,
                  "brand_id": B3, "property_id": None},
    PUBLISHER_ONLY: {"actor_id": "sod-publisher", "roles": ["publisher"], "tenant_id": T1,
                     "brand_id": B1, "property_id": None},
    CLIENT: {"actor_id": "sod-client", "roles": ["client_viewer", "sandbox_approver"], "tenant_id": T1,
             "brand_id": B1, "property_id": None},
}


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings):
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TOKENS)))


def _pending(admin_engine, subject_ref: str, author_id: str | None = "sod-author", **over) -> tuple[uuid.UUID, str]:
    sha = secrets.token_hex(32)
    aid = insert_approval(admin_engine, subject_ref=subject_ref, asset_sha256=sha, author_id=author_id,
                          approver_id=None, approver_role=None, approver_human=False, risk_class="standard",
                          level="pending_review", decision="PENDING", source="SYNTHETIC", synthetic=True,
                          property_id=P_STD, **over)
    return aid, sha


def _row(admin_engine, aid) -> tuple:
    with admin_engine.connect() as c:
        return tuple(c.execute(text(
            "SELECT decision, approver_id, approver_role, approver_kind, decision_note FROM approvals"
            " WHERE approval_id=:a"), {"a": aid}).one())


def _refusals(admin_engine, aid) -> list[dict]:
    with admin_engine.connect() as c:
        return [r[0] for r in c.execute(text(
            "SELECT event FROM audit_log WHERE event->'envelope'->>'event_type'='approval.decision_refused'"
            " AND event->'detail'->>'approval_id'=:a ORDER BY chain_index"), {"a": str(aid)}).all()]


# ---- the shared rule ------------------------------------------------------------------------------
def test_separation_helper_rules():
    assert is_self_decision("a", "a") is True
    assert is_self_decision("a", "b") is False
    assert is_self_decision(None, "a") is False and is_self_decision("", "") is False  # unknown author: no rule
    assert separation_state("a", "a") == SOD_VIOLATED_LEGACY
    assert separation_state("a", None) == SOD_OK and separation_state("a", "b") == SOD_OK
    assert separation_state(None, "a") == SOD_AUTHOR_UNKNOWN


# ---- self-approval refused for every subject kind -------------------------------------------------
@pytest.mark.parametrize("subject", ["sandbox:content:sod-item",       # legacy sandbox content (the defect)
                                     "task:sod-workflow-task",         # Temporal workflow approval
                                     f"brain:{uuid.uuid4()}"])         # Central Brain output
@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_author_cannot_decide_own_submission(client, admin_engine, subject, decision):
    aid, sha = _pending(admin_engine, subject)
    before = _row(admin_engine, aid)
    corr = f"corr-sod-{uuid.uuid4()}"
    r = client.post(f"/sandbox/v1/approvals/{aid}/decision", headers={**_h(AUTHOR_APPROVER), "X-Correlation-ID": corr},
                    json={"decision": decision, "asset_hash": sha, "note": "my own"})
    assert r.status_code == 409, r.text
    assert r.json()["error_code"] == "SELF_APPROVAL"
    assert _row(admin_engine, aid) == before == ("PENDING", None, None, None, None)  # row unchanged
    ev = _refusals(admin_engine, aid)
    assert len(ev) == 1
    env, d = ev[0]["envelope"], ev[0]["detail"]
    assert env["status"] == "rejected" and env["actor_id"] == "sod-author" and env["correlation_id"] == corr
    assert env["tenant_id"] == T1 and env["brand_id"] == B1
    assert d["error_code"] == "SELF_APPROVAL" and d["requested_decision"] == decision
    assert d["decision_unchanged"] == "PENDING" and d["requirement"] == "R16-02"
    # no receipt was created for the refused decision
    receipts = client.get("/sandbox/v1/receipts?limit=100", headers=_h(OTHER_APPROVER)).json()["items"]
    assert not any(x.get("approval_id") == str(aid) for x in receipts)


def test_refusal_happens_before_hash_check_and_keeps_audit_chain_valid(client, admin_engine):
    aid, _ = _pending(admin_engine, "sandbox:content:sod-hash")
    r = client.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(AUTHOR_APPROVER),
                    json={"decision": "approve", "asset_hash": "0" * 64})
    assert r.status_code == 409 and r.json()["error_code"] == "SELF_APPROVAL"
    a = client.get("/sandbox/v1/audit?limit=100", headers=_h(OTHER_APPROVER)).json()
    assert a["chain_valid"] is True, a["chain_reason"]


def test_different_named_approver_succeeds_then_decision_is_final(client, admin_engine):
    aid, sha = _pending(admin_engine, "sandbox:content:sod-other")
    r = client.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(OTHER_APPROVER),
                    json={"decision": "approve", "asset_hash": sha, "note": "independent review"})
    assert r.status_code == 200, r.text
    assert r.json()["decision"] == "GO" and r.json()["approver_id"] == "sod-reviewer"
    assert _row(admin_engine, aid)[:2] == ("GO", "sod-reviewer")
    assert _refusals(admin_engine, aid) == []
    # a decided approval is final: a second decision (new key) is refused and makes no second receipt
    n = len(client.get("/sandbox/v1/receipts?limit=100", headers=_h(OTHER_APPROVER)).json()["items"])
    r = client.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(OTHER_APPROVER),
                    json={"decision": "reject", "asset_hash": sha})
    assert r.status_code == 409 and r.json()["error_code"] == "ALREADY_DECIDED"
    assert _row(admin_engine, aid)[:2] == ("GO", "sod-reviewer")
    assert len(client.get("/sandbox/v1/receipts?limit=100", headers=_h(OTHER_APPROVER)).json()["items"]) == n
    # the history names the person who decided, once, and nobody's refused second try
    with admin_engine.begin() as c:
        got = [e["envelope"] for (e,) in c.execute(text(
            "SELECT event FROM audit_log WHERE event->'envelope'->>'event_type'='approval.decided' AND event->'envelope'->>'task_id'=:a"),
            {"a": str(aid)})]
    assert [(e["actor_id"], e["brand_id"], e["payload_ref"]) for e in got] == [("sod-reviewer", B1, f"approval:{aid}")]


def test_author_is_always_recorded(admin_engine):
    """The schema makes ``approvals.author_id`` NOT NULL (0001_initial), so every decision has a known author
    to compare against; the AUTHOR_UNKNOWN read state exists only for defence in depth."""
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        _pending(admin_engine, "sandbox:content:sod-null-author", author_id=None)


# ---- scope, role and audience denials (no leakage, row unchanged) ----------------------------------
def test_cross_brand_and_cross_tenant_decisions_denied(client, admin_engine):
    aid, sha = _pending(admin_engine, "sandbox:content:sod-scope")
    before = _row(admin_engine, aid)
    r = client.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(B2_APPROVER),
                    json={"decision": "approve", "asset_hash": sha})
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
    r = client.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(T2_APPROVER),
                    json={"decision": "approve", "asset_hash": sha})
    assert r.status_code == 404 and r.json()["error_code"] == "NOT_FOUND"  # RLS: other tenant cannot see it
    assert sha not in r.text and "sod-author" not in r.text
    assert _row(admin_engine, aid) == before
    for tok in (B2_APPROVER, T2_APPROVER):
        items = client.get("/sandbox/v1/approvals?limit=100", headers=_h(tok)).json()["items"]
        assert not any(i["approval_id"] == str(aid) for i in items)


def test_the_list_says_who_may_decide_as_the_decision_itself_does(client, admin_engine):
    """Mission 45: the page asks the server, not the names of the roles."""
    aid, sha = _pending(admin_engine, "sandbox:content:sod-rights")
    for tok, may, why in ((OTHER_APPROVER, True, None), (AUTHOR_APPROVER, True, "OWN_WORK"), (PUBLISHER_ONLY, False, "ROLE")):
        got = client.get("/sandbox/v1/approvals?limit=100&order=newest", headers=_h(tok)).json()
        assert got["deciding"]["may_decide"] is may and got["deciding"]["roles"] == ["sandbox_approver", "financial_reviewer"]
        assert isinstance(got["deciding"]["people"], int)
        assert next(i for i in got["items"] if i["approval_id"] == str(aid))["why_not"] == why
        if why:
            r = client.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(tok), json={"decision": "approve", "asset_hash": sha})
            assert r.status_code in (403, 409)
    r = client.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(OTHER_APPROVER), json={"decision": "approve", "asset_hash": sha})
    assert r.status_code == 200, r.text
    got = client.get("/sandbox/v1/approvals?limit=100&order=newest", headers=_h(OTHER_APPROVER)).json()["items"]
    assert next(i for i in got if i["approval_id"] == str(aid))["why_not"] == "CLOSED"


def test_the_person_who_asked_a_run_for_something_cannot_decide_about_it(client, admin_engine):
    """The author of a run's output is the agent; the list still knows who asked for it."""
    run = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id,"
                       " idempotency_key, request_sha256, temporal_workflow_id, spec_workflow_id, status, objective, result) VALUES"
                       " (:e, :t, :b, NULL, 'sod-reviewer', 'c', :k, :h, :k, 'W14', 'RUNNING', '{}', '{}')"),
                  {"e": run, "t": T1, "b": B1, "k": f"sod-{run}", "h": "0" * 64})
    aid, _sha = _pending(admin_engine, f"brain:{run}:W14", author_id="agent:A15")
    for tok, why in ((OTHER_APPROVER, "OWN_WORK"), (AUTHOR_APPROVER, None)):
        got = client.get("/sandbox/v1/approvals?limit=100&order=newest", headers=_h(tok)).json()["items"]
        assert next(i for i in got if i["approval_id"] == str(aid))["why_not"] == why


def test_non_approver_and_client_principals_denied(client, admin_engine):
    aid, sha = _pending(admin_engine, "sandbox:content:sod-roles", author_id="someone-else")
    before = _row(admin_engine, aid)
    r = client.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(PUBLISHER_ONLY),
                    json={"decision": "approve", "asset_hash": sha})
    assert r.status_code == 403 and r.json()["error_code"] == "FORBIDDEN"
    r = client.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(CLIENT),
                    json={"decision": "approve", "asset_hash": sha})
    assert r.status_code == 403 and r.json()["error_code"] == "FORBIDDEN"
    r = client.get("/sandbox/v1/approvals", headers=_h(CLIENT))
    assert r.status_code == 403
    assert _row(admin_engine, aid) == before


# ---- read-time indicator; historical rows are never mutated ----------------------------------------
def test_legacy_violation_indicator_is_read_only(client, admin_engine):
    legacy = insert_approval(admin_engine, subject_ref="sandbox:content:sod-legacy", asset_sha256="9" * 64,
                             author_id="sod-legacy-op", approver_id="sod-legacy-op", approver_role="sandbox_approver",
                             approver_human=False, risk_class="standard", level="pending_review", decision="GO",
                             source="SYNTHETIC", synthetic=True, property_id=P_STD, approver_kind="SANDBOX_SYNTHETIC")
    before = _row(admin_engine, legacy)
    items = client.get("/sandbox/v1/approvals?limit=100", headers=_h(OTHER_APPROVER)).json()["items"]
    item = next(i for i in items if i["approval_id"] == str(legacy))
    assert item["separation_of_duties"] == SOD_VIOLATED_LEGACY and item["viewer_is_author"] is False
    assert _row(admin_engine, legacy) == before  # computed at read time only
    aid, _ = _pending(admin_engine, "sandbox:content:sod-viewer")
    mine = client.get("/sandbox/v1/approvals?limit=100", headers=_h(AUTHOR_APPROVER)).json()["items"]
    row = next(i for i in mine if i["approval_id"] == str(aid))
    assert row["viewer_is_author"] is True and row["separation_of_duties"] == SOD_OK
    other = client.get("/sandbox/v1/approvals?limit=100", headers=_h(OTHER_APPROVER)).json()["items"]
    assert next(i for i in other if i["approval_id"] == str(aid))["viewer_is_author"] is False
