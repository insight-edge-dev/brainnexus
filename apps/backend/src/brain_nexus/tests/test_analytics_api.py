"""W16/W17/W18 analytics over the sandbox API (DB-backed; brand-ana16, inserted here).

An editor submits recorded observations (W16) -> six executable steps -> one PENDING approval; the requester
cannot approve it, an independent approver can. No observations -> HELD with an explicit insufficient-evidence
result (never zeros). W17 accepts manual/synthetic first-party events only and ignores a replayed event id across
runs. W18 refuses an unapproved or synthetic-only source and, from an approved W16 report, ends with a PENDING
proposal; after GO it is recorded only (nothing applied). Another brand cannot use the source; nothing is published.
Responses follow the console wire contract (snake_case keys, RFC 3339 ``*_at``).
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
from brain_nexus.tests.wire_rules import wire_errors

B = "brand-ana16"
ED, APPR, BOTH = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(32)
TABLE = {
    **TOKEN_TABLE,
    ED: {"actor_id": "actor-ana-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": B},
    APPR: {"actor_id": "actor-ana-approver", "roles": ["sandbox_approver"], "tenant_id": T1, "brand_id": B},
    BOTH: {"actor_id": "actor-ana-both", "roles": ["brand_editor", "sandbox_approver"], "tenant_id": T1,
           "brand_id": B},
}
H, H_APP, H_BOTH = ({"Authorization": f"Bearer {t}"} for t in (ED, APPR, BOTH))
H1 = {"Authorization": f"Bearer {TOKENS['publisher']}"}  # T1 / brand-a1
ANA = "/sandbox/v1/analytics"
W0, W1 = "2026-12-01T00:00:00.000Z", "2026-12-08T00:00:00.000Z"
C0 = "2026-11-24T00:00:00.000Z"


def _idem() -> dict[str, str]:
    return {"Idempotency-Key": f"idem-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand ANA16 (analytics tests)') ON CONFLICT DO NOTHING"),
                  {"b": B, "t": T1})
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))


def obs(oid, value=120.0, start=W0, end=W1, metric="views", source="recorded_export", **over):
    base = {"observation_id": oid, "platform": "whatsapp", "channel_id": f"{B}-whatsapp-1", "metric": metric,
            "value": value, "unit": "count", "measure_class": "native", "window_start_at": start,
            "window_end_at": end, "observed_at": "2026-12-09T00:00:00.000Z", "source": source,
            "evidence_ref": f"export:{oid}", "synthetic": source == "synthetic",
            "missing_reason": None if value is not None else "not exposed for this channel"}
    base.update(over)
    return base


def _post(client, path, headers=H, **body):
    return client.post(f"{ANA}/{path}", headers={**headers, **_idem()}, json=body)


def _decide(client, approval_id: str, headers, decision="approve"):
    a = next(i for i in client.get("/sandbox/v1/approvals", headers=headers).json()["items"]
             if i["approval_id"] == approval_id)
    return client.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers={**headers, **_idem()},
                       json={"decision": decision, "asset_hash": a["asset_hash"], "note": "analytics test"})


def _metrics(client, headers=H, observations=None, start=W0, end=W1):
    r = _post(client, "metrics", headers=headers, window_start_at=start, window_end_at=end,
              observations=observations if observations is not None else [obs(f"o-{uuid.uuid4().hex[:8]}")])
    assert r.status_code == 202, r.text
    assert wire_errors(r.json()) == []
    return r.json()


def test_w16_report_needs_an_independent_human_and_missing_is_never_zero(client):
    out = _metrics(client, headers=H_BOTH, observations=[obs(f"a-{uuid.uuid4().hex[:6]}"),
                                                        obs(f"m-{uuid.uuid4().hex[:6]}", value=None, metric="likes")])
    assert out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W16", out
    assert out["verdict"] == "SUFFICIENT" and out["applied"] is False and out["published"] is False
    missing = next(f for f in out["report"]["facts"] if f["metric"] == "likes")
    assert missing["value"] is None and missing["status"] == "MISSING"
    assert _decide(client, out["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    listed = client.get(f"{ANA}/runs", headers=H, params={"workflow": "W16"}).json()
    assert wire_errors(listed) == []
    row = next(i for i in listed["items"] if i["execution_id"] == out["execution_id"])
    assert row["approval_decision"] == "GO"


def test_w16_without_observations_is_held_insufficient_evidence(client):
    out = _metrics(client, observations=[])
    assert out["status"] == "HELD" and out["failure_code"] == "INSUFFICIENT_EVIDENCE", out
    assert out["insufficient_evidence"] is True and out["approval_id"] is None


def test_w16_invalid_observation_is_rejected_before_anything_runs(client):
    r = _post(client, "metrics", window_start_at=W0, window_end_at=W1,
              observations=[obs("bad", source="synthetic", synthetic=False)])
    assert r.status_code == 422 and r.json()["error_code"] == "VALIDATION_FAILED"
    assert client.post(f"{ANA}/metrics", headers=H, json={"window_start_at": W0, "window_end_at": W1}).status_code == 400


def _event(eid, kind="click", at="2026-12-02T10:00:00.000Z", source="manual_evidence"):
    return {"event_id": eid, "kind": kind, "occurred_at": at, "source": source, "evidence_ref": f"manual:{eid}",
            "synthetic": source == "synthetic", "consent": "granted", "link_tag": "yt-short-7",
            "origin_platform": "youtube", "content_ref": "short-7"}


def test_w17_attribution_and_cross_run_replay(client):
    tag = uuid.uuid4().hex[:8]
    events = [_event(f"c-{tag}"), _event(f"o-{tag}", "verified_outcome", "2026-12-02T12:00:00.000Z")]
    r = _post(client, "attribution", window_start_at=W0, window_end_at=W1, events=events)
    assert r.status_code == 202, r.text
    out = r.json()
    assert wire_errors(out) == [] and out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W17", out
    assert out["report"]["attribution"][0]["status"] == "ATTRIBUTED_TAGGED_LINK"
    again = _post(client, "attribution", window_start_at=W0, window_end_at=W1, events=events).json()
    assert again["status"] == "HELD" and again["failure_code"] == "INSUFFICIENT_EVIDENCE", again  # replays ignored
    bad = _post(client, "attribution", window_start_at=W0, window_end_at=W1,
                events=[{**_event("x"), "source": "recorded_export"}])
    assert bad.status_code == 422  # website scope PENDING: no tracked/exported first-party events


def test_w18_only_from_approved_runs_and_ends_pending(client, admin_engine):
    prev = _metrics(client, observations=[obs(f"p-{uuid.uuid4().hex[:6]}", 200, C0, W0)], start=C0, end=W0)
    cur = _metrics(client, observations=[obs(f"c-{uuid.uuid4().hex[:6]}", 150)])
    refused = _post(client, "optimizations", source_execution_ids=[cur["execution_id"]]).json()
    assert refused["status"] == "HELD" and "not approved" in (refused["failure_message"] or ""), refused
    for x in (prev, cur):
        assert _decide(client, x["approval_id"], H_APP).status_code == 200
    syn = _metrics(client, observations=[obs(f"s-{uuid.uuid4().hex[:6]}", source="synthetic")])
    assert syn["verdict"] == "SYNTHETIC_ONLY"
    assert _decide(client, syn["approval_id"], H_APP).status_code == 200
    syn_ref = _post(client, "optimizations", source_execution_ids=[syn["execution_id"]]).json()
    assert syn_ref["status"] == "HELD" and "synthetic" in (syn_ref["failure_message"] or ""), syn_ref
    r = _post(client, "optimizations", headers=H_BOTH, source_execution_ids=[cur["execution_id"], prev["execution_id"]])
    assert r.status_code == 202, r.text
    out = r.json()
    assert wire_errors(out) == [] and out["status"] == "AWAITING_APPROVAL" and out["spec_workflow_id"] == "W18", out
    assert out["proposal_status"] == "PENDING" and out["data_status"] == "COMPARABLE" and out["applied"] is False
    assert out["report"]["experiment"]["status"] == "PROPOSED_PENDING_APPROVAL"
    assert _decide(client, out["approval_id"], H_BOTH).json()["error_code"] == "SELF_APPROVAL"
    assert _decide(client, out["approval_id"], H_APP).status_code == 200
    props = client.get(f"{ANA}/proposals", headers=H).json()
    assert wire_errors(props) == []
    p = next(i for i in props["items"] if i["execution_id"] == out["execution_id"])
    assert p["proposal_status"] == "GO" and p["applied"] is False and p["published"] is False
    # another brand cannot use the approved source (RLS: not found in brand-a1)
    other = _post(client, "optimizations", headers=H1, source_execution_ids=[cur["execution_id"]]).json()
    assert other["status"] == "HELD" and "not found" in (other["failure_message"] or ""), other
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM publish_records WHERE brand_id=:b"), {"b": B}).scalar_one() == 0
