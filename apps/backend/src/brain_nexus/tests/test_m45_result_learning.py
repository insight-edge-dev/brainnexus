"""Mission 45: visits and results of published pieces suggest what a person may propose, by a fixed rule. The events and pieces are
rows of a throwaway database; no website reported anything."""

from __future__ import annotations

import json
import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.memory import active_learning as AL
from brain_nexus.memory import result_learning as RL
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import drop_m45_conversions

URL, LEARN = "/sandbox/v1/conversions/learning", "/sandbox/v1/learning/proposals"


def p(job, visits, results, how="reported", platform="whatsapp", topic=None):
    return {"job_id": job, "platform": platform, "how": how, "visits": visits, "results": results, "run_id": f"r-{job}", "topic": topic or f"topic {job}"}


# ---- the rule --------------------------------------------------------------------------------------------------------
def test_too_little_says_what_is_missing_and_names_nothing():
    (g,) = RL.look([p("1", 90, 30), p("2", 5, 0)])
    assert g["state"] == "too_few" and g["findings"] == [] and "5 published pieces with visits (there are 2)" in g["text"]
    assert "100 visits (there are 95)" in g["text"] and "results (" not in g["text"]
    assert RL.look([]) == [] and RL.look([p(str(i), 0, 0) for i in range(9)])[0]["state"] == "too_few"


def test_only_more_than_chance_is_named_and_never_as_a_cause():
    others = [p(str(i), 40, 2) for i in range(2, 7)]
    (g,) = RL.look([p("1", 40, 14), *others])
    assert g["state"] == "found" and [f["job_id"] for f in g["findings"]] == ["1"] and "does not show that the topic is the reason" in g["findings"][0]["text"]
    assert RL.look([p("1", 40, 5), *others])[0]["state"] == "no_difference"  # it looks better and may be chance
    assert RL.look([p("1", 40, 0), *others])[0]["findings"] == []  # a weak piece is not named either
    assert RL.look([p("1", 4, 4), *others])[0]["findings"] == []  # all of four visits are too few results


def test_kinds_of_evidence_and_platforms_are_never_added_up():
    rows = [p(str(i), 40, 10 if i == 1 else 1, how="reported" if i < 4 else "practice") for i in range(1, 7)]
    assert [(g["how"], g["pieces"], g["state"]) for g in RL.look(rows)] == [("reported", 3, "too_few"), ("practice", 3, "too_few")]
    rows = [p(str(i), 40, 10 if i == 1 else 1, platform="whatsapp" if i < 4 else "youtube") for i in range(1, 7)]
    assert [g["state"] for g in RL.look(rows)] == ["too_few", "too_few"]


# ---- from stored events to a proposal ------------------------------------------------------------------------------------
@pytest.fixture
def api(db, settings, admin_engine):
    b, b2 = (f"brand-m45res-{uuid.uuid4().hex[:8]}" for _ in range(2))
    who = {"ed": (["brand_editor", "publisher"], b), "ap": (["sandbox_approver"], b), "viewer": (["client_viewer"], b), "far": (["brand_editor"], b2)}
    tok = {k: secrets.token_urlsafe(32) for k in who}
    table = {tok[k]: {"actor_id": f"m45res-{k}", "roles": r, "tenant_id": T1, "brand_id": x, "human": True} for k, (r, x) in who.items()}
    with admin_engine.begin() as c:
        for x in (b, b2):
            c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M45 results (tests)')"), {"b": x, "t": T1})
    http = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(table)), raise_server_exceptions=False)

    def call(k, method, path, body=None, status=200):
        r = http.request(method, path, headers={"Authorization": f"Bearer {tok[k]}", "Idempotency-Key": uuid.uuid4().hex}, **({"json": body} if body else {}))
        assert r.status_code == status, r.text
        return r.json()

    def piece(topic, visits, results, *, how="reported", back=0):
        """A published piece with its run, and what was counted for it."""
        job, run, aid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256,"
                           " temporal_workflow_id, spec_workflow_id, status, objective, result) VALUES (:e, :t, :b, 'agent:run', 'c', :k, :h, :k, 'W12', 'RUNNING',"
                           " CAST(:o AS jsonb), CAST(:r AS jsonb))"),
                      {"e": run, "t": T1, "b": b, "k": f"m45res-{run}", "h": "0" * 64, "o": json.dumps({"kind": "production_run_b9c", "topic": topic}),
                       "r": json.dumps({"state": {"approval_id": str(aid)}})})
            c.execute(text("INSERT INTO publication_jobs (job_id, tenant_id, brand_id, platform, account_id, idempotency_key, billable_key, request_sha256,"
                           " asset_sha256, content_version, format, content, state, approval_id, platform_ref, receipt, automated, synthetic, created_by) VALUES (:j, :t, :b, 'whatsapp',"
                           " 'acc', :k, :h, :h, :h, 1, 'channel_update', '{}', 'PUBLISHED', :a, 'ref', '{}', false, false, 'test')"),
                      {"j": job, "t": T1, "b": b, "k": f"m45res-{job}", "h": uuid.uuid4().hex * 2, "a": aid})
            rows = [(f"v{i:08d}", "click", None) for i in range(visits)] + [(f"v{i:08d}", "conversion", None) for i in range(results)]
            ids = {}
            for visit, kind, _ in rows + [(f"v{i:08d}", "reversal", True) for i in range(back)]:
                e = ids[visit, kind] = uuid.uuid4()
                c.execute(text("INSERT INTO conversion_events (event_id, tenant_id, brand_id, journey, journey_entry_id, job_id, destination, consent_ref,"
                               " recorded_via, provider, provider_account, provider_event, visit, kind, reverses, occurred_at, synthetic, recorded_by,"
                               " evidence_ref, body_sha256) VALUES (:e, :t, :b, :n, gen_random_uuid(), :j, 'https://a.example', 'consent', :via, 'own-website',"
                               " 'a.example', :p, :v, :k, :r, now(), :s, 'test', :ev, :h)"),
                          {"e": e, "t": T1, "b": b, "n": f"j-{job}"[:40], "j": job, "via": "person" if how == "by_hand" else "callback", "p": str(e), "v": visit,
                           "k": kind, "r": ids[visit, "conversion"] if kind == "reversal" else None, "s": how == "practice",
                           "ev": "shop export" if how == "by_hand" else None, "h": "0" * 64})
        return str(job)

    yield type("Api", (), {"b": b, "b2": b2, "call": staticmethod(call), "piece": staticmethod(piece)})
    drop_m45_conversions(admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("learning_proposals", "publication_jobs", "brain_executions"):
            c.execute(text(f"DELETE FROM {t} WHERE brand_id IN (:a, :b)"), {"a": b, "b": b2})


def decide(api, pid, *steps):
    for s in steps:
        got = api.call("ap", "POST", f"{LEARN}/{pid}/{s}", {"scope_level": "brand", "tenant_id": T1, "brand_id": api.b})
    return got["status"]


def test_a_person_proposes_another_one_approves_and_only_then_it_counts(api, db):
    best = api.piece("Stop loss basics", 40, 16, back=2)
    for i in range(5):
        api.piece(f"Other topic {i}", 40, 2)
    v = api.call("ed", "GET", URL)
    (g,) = v["groups"]
    (f,) = g["findings"]
    assert v["applied_by_itself"] is False and (f["job_id"], f["visits"], f["results"], f["topic"], f["proposal"]) == (best, 40, 14, "Stop loss basics", None)
    assert AL.active(db, T1, api.b) is None  # looking writes nothing
    ask = {"brand_id": api.b, "job_id": best, "how": "reported"}
    api.call("viewer", "POST", URL, ask, 403)
    api.call("far", "POST", URL, ask, 403)
    assert api.call("ed", "POST", URL, {**ask, "how": "practice"}, 409)["error_code"] == "NO_FINDING"
    got = api.call("ed", "POST", URL, ask)
    assert got["status"] == "PROPOSED" and api.call("ed", "POST", URL, ask) == got and AL.active(db, T1, api.b) is None
    assert api.call("ed", "GET", URL)["groups"][0]["findings"][0]["proposal"] == got
    assert decide(api, got["proposal_id"], "evaluate", "approve", "activate") == "ACTIVE"
    a = AL.active(db, T1, api.b)
    assert a["reinforce"] == ["Stop loss basics"] and a["records"][0]["basis"] == "results_seen" and a["records"][0]["synthetic"] is False
    assert api.call("ed", "POST", URL, ask, 409)["error_code"] == "ALREADY_ACTIVE"
    assert api.call("far", "GET", URL)["groups"] == [] and AL.active(db, T1, api.b2) is None


def test_a_refused_finding_is_not_applied_and_not_asked_again(api, db):
    best = api.piece("Stop loss basics", 40, 16)
    for i in range(5):
        api.piece(f"Other topic {i}", 40, 2)
    ask = {"brand_id": api.b, "job_id": best, "how": "reported"}
    pid = api.call("ed", "POST", URL, ask)["proposal_id"]
    api.call("ap", "POST", f"{LEARN}/{pid}/reject", {"scope_level": "brand", "tenant_id": T1, "brand_id": api.b, "reason": "one week of sale"})
    assert api.call("ed", "POST", URL, ask) == {"proposal_id": pid, "status": "REJECTED"} and AL.active(db, T1, api.b) is None


def test_practice_stays_practice_all_the_way(api, db):
    best = api.piece("Stop loss basics", 40, 16, how="practice")
    for i in range(5):
        api.piece(f"Other topic {i}", 40, 2, how="practice")
    assert api.call("ed", "GET", URL)["groups"][0]["how"] == "practice"
    pid = api.call("ed", "POST", URL, {"brand_id": api.b, "job_id": best, "how": "practice"})["proposal_id"]
    decide(api, pid, "evaluate", "approve", "activate")
    (r,) = AL.active(db, T1, api.b)["records"]
    assert r["synthetic"] is True and r["rationale"].startswith("Practice, not real:")
