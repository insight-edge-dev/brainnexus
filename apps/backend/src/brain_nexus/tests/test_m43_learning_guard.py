"""Mission 43 (T18): shadow comparison, canary and drift alerts through the API and the database.

No model and no provider. The proofs that matter: a canary needs an independent human, serves only its share, ends
itself on a regression and never activates a version; an alert is a record that changes nothing.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.memory import learning_guard as G
from brain_nexus.memory.category_knowledge import DEFAULT_WEIGHTS
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.wire_rules import wire_errors

W = S.world("m43lg")
A, B = W.clients
BR = f"{A}-one"
L = "/sandbox/v1/learning"
SCOPE = {"scope_level": "brand", "tenant_id": A, "brand_id": BR}
BETTER = {"relevance": 0.7, "freshness": 0.3, "level_brand": 0.25, "level_client": 0.2, "level_shared": 0.05}
WORSE = {"relevance": 0.05, "freshness": 1.0, "level_brand": 0.0, "level_client": 0.0, "level_shared": 1.0}
CANARY = {"percent": 50, "min_samples": 5, "max_regression": 0.05}


def _ok(r, code: int = 200):
    assert r.status_code == code, r.text
    assert wire_errors(r.json()) == [], wire_errors(r.json())[:3]
    return r.json()


def _err(r, status: int, code: str):
    assert (r.status_code, r.json().get("error_code")) == (status, code), r.text


@pytest.fixture(scope="module")
def c(db, settings):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        yield client


def post(c, key, path, body=None, **extra):
    return c.post(f"{L}{path}", headers=W.h(key), json={**SCOPE, **(body or {}), **extra})


def proposal(c, weights, *, approve=True) -> str:
    pid = _ok(post(c, f"{A}:admin1", "/proposals", {"kind": "retrieval_weighting", "payload": {"weights": weights},
                                                   "rationale": "M43 guard test"}), 201)["proposal_id"]
    if approve:
        _ok(post(c, f"{A}:admin1", f"/proposals/{pid}/evaluate"))
        _ok(post(c, f"{A}:approver", f"/proposals/{pid}/approve"))
    return pid


def status(c, pid) -> str:
    return _ok(c.get(f"{L}/proposals/{pid}", headers=W.h(f"{A}:admin1"), params=SCOPE))["status"]


def weights_for(c, query, brand=BR) -> tuple[dict, str]:
    out = _ok(c.post("/sandbox/v1/category-knowledge/compose", headers=W.h(f"{brand}:editor"),
                     json={"brand_id": brand, "query": query, "levels": ["shared"]}))
    return out["weights"], out["weights_source"]


def test_shadow_comparison_scores_both_versions_and_serves_neither(c):
    worse = proposal(c, WORSE, approve=False)
    s = _ok(post(c, f"{A}:admin1", "/shadow-runs", {"proposal_id": worse}), 201)
    assert (s["verdict"], s["baseline_ref"], s["auto_promote"], s["synthetic"], s["counts_as_evidence"]) == \
        ("regression", "default", False, True, False)
    assert s["candidate_metrics"]["ndcg_at_3"] < s["baseline_metrics"]["ndcg_at_3"] and s["case_count"] == 3
    again = _ok(post(c, f"{A}:admin1", "/shadow-runs", {"proposal_id": worse}), 201)
    assert (again["corpus_id"], again["comparison"]) == (s["corpus_id"], s["comparison"])  # deterministic
    # no recorded reference yet: said, not guessed
    r = _ok(post(c, f"{A}:admin1", "/shadow-runs", {"proposal_id": worse, "corpus": "recorded_references"}), 201)
    assert r["verdict"] == "insufficient_data" and r["baseline_metrics"]["ndcg_at_3"] is None
    assert weights_for(c, "anything") == (DEFAULT_WEIGHTS, "default") and status(c, worse) == "PROPOSED"
    _err(post(c, f"{A}:viewer", "/shadow-runs", {"proposal_id": worse}), 403, "FORBIDDEN")
    _err(c.post(f"{L}/shadow-runs", headers=W.h(f"{B}:admin1"), json={
        "scope_level": "brand", "tenant_id": B, "brand_id": f"{B}-one", "proposal_id": worse}), 404, "NOT_FOUND")
    listed = _ok(c.get(f"{L}/shadow-runs", headers=W.h(f"{A}:admin1"), params=SCOPE))["shadow_runs"]
    assert len(listed) == 3
    # a prompt candidate is compared with the ACTIVE prompt; without one there is no baseline
    tp = _ok(post(c, f"{A}:admin1", "/proposals", {
        "kind": "prompt_template", "target_key": "prompt:w12.brief", "rationale": "M43 prompt candidate",
        "payload": {"template": "Write about {topic} for {audience} on {platform} in the {niche} niche."}}), 201)
    assert _ok(post(c, f"{A}:admin1", "/shadow-runs", {"proposal_id": tp["proposal_id"]}), 201)["verdict"] == \
        "insufficient_data"


def test_canary_gates_share_and_automatic_failure_without_promotion(c, db):
    pid = proposal(c, BETTER)
    body = {"proposal_id": pid, **CANARY}
    _err(post(c, f"{A}:approver", "/canaries", body), 409, "SHADOW_REQUIRED")
    assert _ok(post(c, f"{A}:admin1", "/shadow-runs", {"proposal_id": pid}), 201)["verdict"] == "no_regression"
    _err(post(c, f"{A}:admin1", "/canaries", body), 403, "SELF_APPROVAL")
    _err(post(c, f"{BR}:editor", "/canaries", body), 403, "APPROVER_REQUIRED")
    _err(post(c, f"{A}:approver", "/canaries", {**body, "proposal_id": proposal(c, BETTER, approve=False)}), 409,
         "APPROVAL_REQUIRED")
    can = _ok(post(c, f"{A}:approver", "/canaries", body), 201)
    cid = can["canary_id"]
    assert can["status"] == "RUNNING" and can["activates_anything"] is False
    _err(post(c, f"{A}:approver", "/canaries", body), 409, "CANARY_RUNNING")

    # the composer serves the candidate for its share only, says so, and only in this brand
    seen = {q: weights_for(c, q) for q in (f"query {i}" for i in range(12))}
    for q, (w, src) in seen.items():
        want = (BETTER, f"canary:{cid}:v") if G.arm_of(cid, q, 50) == "canary" else (DEFAULT_WEIGHTS, "default")
        assert w == want[0] and src.startswith(want[1]), (q, src)
    assert {s.split(":")[0] for _, s in seen.values()} == {"canary", "default"}
    assert weights_for(c, next(q for q, v in seen.items() if v[1] != "default"), f"{A}-two") == \
        (DEFAULT_WEIGHTS, "default")

    # the server decides the arm; the regression of the canary arm ends the canary and activates nothing
    units = [f"u-{i}" for i in range(60)]
    out = _ok(post(c, f"{A}:admin1", f"/canaries/{cid}/samples", {"samples": [
        {"unit": u, "quality": 0.5 if G.arm_of(cid, u, 50) == "canary" else 0.9} for u in units]}))
    assert out["status"] == "FAILED" and out["verdict"]["delta"] == -0.4 and out["ended_by"] == "system:canary"
    assert all(weights_for(c, q) == (DEFAULT_WEIGHTS, "default") for q in seen)
    assert status(c, pid) == "APPROVED"
    _err(post(c, f"{A}:admin1", f"/canaries/{cid}/samples", {"samples": [{"unit": "x", "quality": 1}]}), 409,
         "CANARY_ENDED")

    # a clean canary PASSES and still activates nothing; another one is stopped by a person
    c2 = _ok(post(c, f"{A}:approver", "/canaries", body), 201)["canary_id"]
    few = _ok(post(c, f"{A}:admin1", f"/canaries/{c2}/samples", {"samples": [{"unit": "one", "quality": 0.9}]}))
    assert (few["status"], few["progress"]["verdict"]) == ("RUNNING", "insufficient_data")
    ok = _ok(post(c, f"{A}:admin1", f"/canaries/{c2}/samples", {"samples": [{"unit": u, "quality": 0.9} for u in units]}))
    assert ok["status"] == "PASSED" and status(c, pid) == "APPROVED"
    assert weights_for(c, "query 1") == (DEFAULT_WEIGHTS, "default")
    c3 = _ok(post(c, f"{A}:approver", "/canaries", body), 201)["canary_id"]
    stopped = _ok(post(c, f"{BR}:editor", f"/canaries/{c3}/stop", {"reason": "enough seen"}))
    assert (stopped["status"], stopped["ended_by"]) == ("STOPPED", f"{A}-one-editor")

    for sql in ("UPDATE learning_canaries SET status='RUNNING', ended_at=NULL WHERE canary_id=:c",
                "UPDATE learning_canaries SET auto_promote=true WHERE canary_id=:c",
                "UPDATE learning_canary_samples SET quality=1 WHERE canary_id=:c",
                "DELETE FROM learning_canaries WHERE canary_id=:c"):
        with pytest.raises(DBAPIError):
            with db.scoped(A, BR) as conn:
                conn.execute(text(sql), {"c": cid})


def _references(db, days_ago: float, n: int, distance: float, level: str) -> None:
    """Recorded references of one execution, dated in the past (append-only rows, inserted once)."""
    at = datetime.now(timezone.utc) - timedelta(days=days_ago)
    eid = str(uuid.uuid4())
    with db.scoped(A, BR) as conn:
        conn.execute(text(
            "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, idempotency_key, request_sha256,"
            " correlation_id, temporal_workflow_id, objective, status) VALUES (CAST(:e AS uuid), :t, :b, 'm43lg-seed', :k,"
            " :k, :k, :k,"
            " '{\"kind\":\"m43_test\"}'::jsonb, 'RECEIVED')"), {"e": eid, "t": A, "b": BR, "k": eid})
        for i in range(n):
            conn.execute(text(
                "INSERT INTO knowledge_references (tenant_id, brand_id, execution_id, step_id, usage, purpose, level,"
                " item_ref, item_id, claim_support, synthetic, distance, freshness, composer_version, created_at) VALUES"
                " (:t, :b, :e, 'context', :u, 'planning_context', :l, :r, :r, true, true, :d, 'fresh', 'm43-test', :at)"),
                {"t": A, "b": BR, "e": eid, "u": "cited" if i % 5 == 0 else "context", "l": level, "r": f"m43:{eid[:8]}:{i}",
                 "d": distance + 0.01 * (i % 5), "at": at})


def test_drift_becomes_one_alert_record_and_changes_nothing(c, db):
    empty = _ok(post(c, f"{A}:admin1", "/drift/scan"))
    assert empty["alerts"] == [] and {x["state"] for x in empty["checks"]} == {"insufficient_data"}
    _references(db, 10, 60, 0.30, "brand")
    _references(db, 2, 60, 0.70, "brand")
    out = _ok(post(c, f"{A}:admin1", "/drift/scan"))
    by = {x["metric_key"]: x for x in out["checks"]}
    assert by["retrieval.relevance"]["severity"] == "critical" and out["automatic_action"] is False
    assert by["retrieval.level_mix"]["state"] == "insufficient_data"  # 12 used references a week: too few to judge
    assert [a["metric_key"] for a in out["alerts"]] == ["retrieval.relevance"]
    _ok(post(c, f"{A}:admin1", "/drift/scan"))  # a repeat adds no second alert for the day
    alerts = _ok(c.get(f"{L}/drift/alerts", headers=W.h(f"{A}:admin1"), params=SCOPE))["alerts"]
    assert len(alerts) == 1 and alerts[0]["status"] == "OPEN" and alerts[0]["auto_action"] is False
    ack = _ok(post(c, f"{A}:admin1", f"/drift/alerts/{alerts[0]['alert_id']}/acknowledge", {"note": "looked at"}))
    assert ack["status"] == "ACKNOWLEDGED" and ack["note"] == "looked at"
    assert weights_for(c, "after drift") == (DEFAULT_WEIGHTS, "default")
    # another client sees no alert of this brand
    other = {"scope_level": "brand", "tenant_id": B, "brand_id": f"{B}-one"}
    assert _ok(c.get(f"{L}/drift/alerts", headers=W.h(f"{B}:admin1"), params=other))["alerts"] == []
    _err(c.get(f"{L}/drift/alerts", headers=W.h(f"{B}:admin1"), params=SCOPE), 403, "SCOPE_DENIED")
    # the recorded references are now a comparison corpus of their own (cited above uncited)
    r = _ok(post(c, f"{A}:admin1", "/shadow-runs", {"proposal_id": proposal(c, BETTER, approve=False),
                                                   "corpus": "recorded_references"}), 201)
    assert r["case_count"] == 2 and r["verdict"] == "insufficient_data"
