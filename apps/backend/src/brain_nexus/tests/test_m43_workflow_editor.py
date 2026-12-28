"""Mission 43 (OP-12): the editor's server side: compare, restore, test a draft, and the nodes that act after a run (DB-backed).

Throwaway database; one real mock production run, otherwise a stand-in executor. Nothing is published.
"""

from __future__ import annotations

import copy
import uuid

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as M
from brain_nexus.tests.m43_automation_support import AU, err, ok
from brain_nexus.workflows.automation import after_run as AF
from brain_nexus.workflows.automation import runs as AR
from brain_nexus.workflows.automation.runner_identity import runner_principal
from brain_nexus.workflows.automation.store import AutomationStore

W = M.world("m43we", 2)
A, B = W.clients
BR = f"{A}-one"
FACTS = (("Feeding a starter", "Feed a sourdough starter with equal weights of flour and water before baking bread."),
         ("Bread dough hydration", "Hydration is the weight of water divided by the weight of flour in bread dough."))
ED, AP = f"{BR}:editor", f"{BR}:approver"


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m43we-runs")))
    mp.setenv("BN_MEDIA_STORE_DIR", str(tmp_path_factory.mktemp("m43we-media")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m43we-cfg") / "absent.json"))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        M.set_up(client, W, A, S.seed(client, W), S.BAKING, S.SOURDOUGH, FACTS)
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def store(c):
    svc = c.app.state.sandbox
    return AutomationStore(svc.db, svc.settings)


@pytest.fixture
def started(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(AR, "start_run_workflow", lambda tid, rid: calls.append(rid))
    return calls


def get(c, aid):
    return ok(c.get(f"{AU}/{aid}", headers=W.h(ED)))


def save(c, aid, defn, latest):
    return ok(c.post(f"{AU}/{aid}/versions", headers=W.h(ED), json={"expected_latest_version": latest, "definition": defn}), 201)


def approve(c, aid, v):
    r = ok(c.post(f"{AU}/{aid}/versions/{v}/validate", headers=W.h(ED)))
    assert r["valid"], r["issues"]
    return ok(c.post(f"{AU}/{aid}/versions/{v}/approve", headers=W.h(AP), json={"note": "independent review"}))


def with_node(d, kind, config=None):
    d = copy.deepcopy(d)
    qa = next(n["id"] for n in d["nodes"] if n["type"] == "quality_assurance")
    d["nodes"].append({"id": kind, "type": kind, "config": config or {}})
    d["edges"].append({"from": qa, "to": kind})
    return d


def good(p, plan, run):
    return {"run_status": "AWAITING_APPROVAL", "run_id": "synthetic", "pipeline": plan["pipeline"],
            "topic": plan.get("topic_hint") or "A chosen topic"}


def test_compare_and_restore_keep_the_history_and_the_approved_version(c):
    aid = M.automation(c, W, A, "whatsapp_educational", name="Versions")
    d1 = get(c, aid)["latest_definition"]
    save(c, aid, with_node(d1, "error_handling", {"max_attempts": 3}), 1)
    x = ok(c.get(f"{AU}/{aid}/compare", headers=W.h(ED), params={"base": 1, "other": 2}))
    assert [n["id"] for n in x["nodes"]["added"]] == ["error_handling"] and not x["identical"]
    assert (x["from_state"], x["to_state"]) == ("APPROVED", "DRAFT")
    err(c.get(f"{AU}/{aid}/compare", headers=W.h(ED), params={"base": 1, "other": 9}), 404, "NOT_FOUND")
    assert c.get(f"{AU}/{aid}/compare", headers=W.h(f"{B}-one:editor"), params={"base": 1, "other": 2}).status_code in (403, 404)

    r = lambda v, latest, who=ED: c.post(f"{AU}/{aid}/versions/{v}/restore", headers=W.h(who),  # noqa: E731
                                         json={"expected_latest_version": latest})
    err(r(1, 1), 409, "VERSION_CONFLICT")
    err(r(2, 2), 409, "ALREADY_LATEST")
    assert r(1, 2, f"{BR}:viewer").status_code == 403
    out = ok(r(1, 2), 201)
    assert (out["latest_version"], out["approved_version"]) == (3, 1)
    a = get(c, aid)
    assert [(v["version"], v["state"]) for v in a["versions"]] == [(3, "DRAFT"), (2, "DRAFT"), (1, "APPROVED")]
    assert a["versions"][0]["definition_sha256"] == a["versions"][2]["definition_sha256"]
    assert ok(c.get(f"{AU}/{aid}/compare", headers=W.h(ED), params={"base": 1, "other": 3}))["identical"] is True


def test_a_draft_runs_as_a_mock_test_and_approves_nothing(c):
    aid = M.automation(c, W, A, "whatsapp_educational", name="Draft test", activate=False, topic_hint="Feeding a starter")
    d = get(c, aid)["latest_definition"]
    save(c, aid, with_node(d, "brand_memory_storage"), 1)
    t = lambda v, key="k1", who=ED: c.post(f"{AU}/{aid}/versions/{v}/test-run",  # noqa: E731
                                           headers={**W.h(who), "Idempotency-Key": key})
    run = ok(t(2), 202)
    assert (run["automation_version"], run["trigger"], run["status"]) == (2, "test", "awaiting_approval"), run
    assert run["detail"]["plan"]["ai_mode"] == "mock" and run["detail"]["result"]["published"] is False
    assert run["detail"]["after_run"] == [{"node": "brand_memory_storage", "type": "brand_memory_storage",
                                           "status": "skipped", "reason": "TEST_RUN"}]
    assert ok(t(2))["run_id"] == run["run_id"]  # the same key starts nothing twice
    a = get(c, aid)
    assert (a["status"], a["approved_version"], a["versions"][0]["state"]) == ("draft", 1, "VALIDATED")
    broken = copy.deepcopy(d)
    broken["nodes"] = [n for n in broken["nodes"] if n["type"] != "human_approval"]
    save(c, aid, broken, 2)
    e = err(t(3, "k2"), 409, "VALIDATION_FAILED")
    assert "MANDATORY_CONTROL_MISSING" in {i["code"] for i in e["details"]["issues"]}
    assert t(2, "k3", f"{BR}:viewer").status_code == 403
    assert c.post(f"{AU}/{aid}/versions/2/test-run", headers=W.h(ED)).json()["error_code"] == "IDEMPOTENCY_KEY_REQUIRED"


@pytest.mark.parametrize("gate", ["financial_claim_validation", "quality_assurance", "human_approval"])
def test_no_role_can_save_and_approve_a_workflow_without_a_gate(c, gate):
    aid = M.automation(c, W, A, "whatsapp_educational", name=f"No {gate}", activate=False)
    d = get(c, aid)["latest_definition"]
    gone = next(n["id"] for n in d["nodes"] if n["type"] == gate)
    prev, nxt = next(e["from"] for e in d["edges"] if e["to"] == gone), next(e["to"] for e in d["edges"] if e["from"] == gone)
    d["nodes"] = [n for n in d["nodes"] if n["id"] != gone]
    d["edges"] = [e for e in d["edges"] if gone not in (e["from"], e["to"])] + [{"from": prev, "to": nxt}]
    save(c, aid, d, 1)
    v = ok(c.post(f"{AU}/{aid}/versions/2/validate", headers=W.h(ED)))
    assert not v["valid"] and "MANDATORY_CONTROL_MISSING" in {i["code"] for i in v["issues"]}
    err(c.post(f"{AU}/{aid}/versions/2/approve", headers=W.h(AP), json={"note": "please"}), 409, "NOT_VALIDATED")


def test_after_a_good_run_the_topic_is_remembered_and_the_next_automation_starts_once(c, db, store, started):
    child = M.automation(c, W, A, "whatsapp_educational", name="Child")
    parent = M.automation(c, W, A, "whatsapp_educational", name="Parent", topic_hint="Shaping a loaf")
    d = with_node(with_node(get(c, parent)["latest_definition"], "brand_memory_storage"), "sub_workflow", {"automation_id": child})
    save(c, parent, d, 1)
    approve(c, parent, 2)
    p = runner_principal(A, BR, "m43we")

    def go(key, ex=good):
        with store.db.scoped(A) as conn:
            run, _ = store._guard_and_queue(conn, p, A, store._automation(conn, A, parent), trigger="event", idem=f"event:{key}",
                                            account_id=None)
        return store.execute(p, A, str(run["run_id"]), ex)

    done = go("we-1")
    mem, sub = done["detail"]["after_run"]
    assert (mem["status"], sub["status"]) == ("stored", "queued") and started == [sub["run_id"]]
    (kid,) = M.runs(c, W, A, child)
    ctx = kid["detail"]["plan"]["event_context"]
    assert (kid["run_id"], kid["status"], kid["detail"]["plan"]["topic_hint"]) == (sub["run_id"], "queued", "Shaping a loaf")
    assert (ctx["event"], ctx["reference"], ctx["chain"]) == ("sub_workflow", str(done["run_id"]), [parent])
    with store.db.scoped(A, BR) as conn:
        m = conn.execute(text("SELECT kind, trust, status, title FROM memory_items WHERE item_id=:i"),
                         {"i": uuid.UUID(mem["memory_item_id"])}).mappings().one()
    assert dict(m) == {"kind": "content_history", "trust": "quarantined", "status": "pending_approval", "title": "Shaping a loaf"}

    # a worker that died before recording the outcome repeats nothing
    with store.db.scoped(A) as conn:
        conn.execute(text("UPDATE automation_runs SET detail = detail - 'after_run' WHERE run_id=:r"), {"r": uuid.UUID(done["run_id"])})
    again = AF.finish(store, A, done["run_id"])
    assert [o.get("run_id") or o.get("memory_item_id") for o in again] == [mem["memory_item_id"], sub["run_id"]]
    assert started == [sub["run_id"]] and len(M.runs(c, W, A, child)) == 1 and AF.finish(store, A, done["run_id"]) == []

    # nothing follows a failure; a refused child is recorded and the first run stands
    bad = go("we-2", lambda *_: {"run_status": "FAILED", "error_code": "PROVIDER_TIMEOUT"})
    assert bad["status"] == "failed" and "after_run" not in bad["detail"]
    v = get(c, child)["version"]
    ok(c.post(f"{AU}/{child}/status", headers=W.h(ED), json={"status": "paused", "expected_version": v}))
    third = go("we-3")
    assert third["status"] == "awaiting_approval" and third["detail"]["after_run"][1]["reason"] == "AUTOMATION_NOT_ACTIVE"


def test_a_chain_of_automations_never_loops_and_stays_in_the_brand(c, store, started):
    one, two, three, four = (M.automation(c, W, A, "whatsapp_educational", name=f"Chain {i}") for i in range(4))
    d0 = get(c, four)["latest_definition"]

    def point(src, dst, approve_it=True):
        save(c, src, with_node(d0, "sub_workflow", {"automation_id": dst}), 1)
        if approve_it:
            approve(c, src, 2)
            return set()
        v = ok(c.post(f"{AU}/{src}/versions/2/validate", headers=W.h(ED)))
        return {i["code"] for i in v["issues"]}

    def draft(target):
        v = ok(c.post(f"{AU}/validate", headers=W.h(ED), json={
            "brand_id": BR, "automation_id": one, "definition": with_node(d0, "sub_workflow", {"automation_id": target})}))
        return {i["code"] for i in v["issues"]}

    point(two, three)
    point(one, two)  # one -> two -> three: the longest chain allowed
    assert point(three, one, approve_it=False) == {"SUB_WORKFLOW_CYCLE"}
    assert point(four, one, approve_it=False) == {"SUB_WORKFLOW_DEPTH"}
    foreign = M.automation(c, W, B, "whatsapp_educational", name="Other client")
    assert draft(foreign) == {"SUB_WORKFLOW_UNKNOWN"} and draft(one) == {"SUB_WORKFLOW_CYCLE"}
    # the same limits hold at run time, whatever the definitions say by then
    run = {"run_id": str(uuid.uuid4()), "automation_id": three, "brand_id": BR,
           "detail": {"plan": {"event_context": {"chain": [one, two]}}}}
    assert AF._start_child(store, A, run, {"automation_id": four}, "x")["reason"] == "SUB_WORKFLOW_DEPTH"
    assert AF._start_child(store, A, run, {"automation_id": one}, "x")["reason"] == "SUB_WORKFLOW_CYCLE"
    assert started == []
