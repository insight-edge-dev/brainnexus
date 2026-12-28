"""Mission 46: the whole way of an automation run that breaks after its piece was planned: the next attempt, by hand or by
itself, gets the subject and the place in the calendar of the attempt before it, and goes on to the decision and past it. An
approved piece and an edited version keep theirs. Real database and real executor, practice provider, no Temporal."""

from __future__ import annotations

import dataclasses
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain import production_b9c as pb
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as M
from brain_nexus.tests.m43_automation_support import AU, err, ok
from brain_nexus.workflows.automation import continuation as CO
from brain_nexus.workflows.automation import events as EV
from brain_nexus.workflows.automation import execution as EX
from brain_nexus.workflows.automation.runner_identity import runner_principal
from brain_nexus.workflows.automation.store import AutomationStore

W = M.world("m46rc", 1)
A = W.clients[0]
BR = f"{A}-one"
PIECES = "/sandbox/v1/work/pieces"
FACTS = (("Feed the starter", "Feed a sourdough starter with equal weights of flour and water before baking bread."),
         ("Bread dough hydration", "Hydration is the weight of water divided by the weight of flour in bread dough."))


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp, work = pytest.MonkeyPatch(), tmp_path_factory.mktemp("m46rc")
    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR"):
        mp.setenv(k, str(work / k))
    mp.setenv("BN_PROVIDER_CONFIG", str(work / "absent.json"))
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


def breaks(monkeypatch, stage: str, how: str, times: int = 1) -> None:
    """The named stage breaks the first ``times`` times: ``raise`` ends the whole pass, HELD and FAILED only that stage."""
    real, left = pb._run_stage, [times]

    def run(ctx, s, st, reuse):
        if s.key != stage or not left[0]:
            return real(ctx, s, st, reuse)
        left[0] -= 1
        if how == "raise":
            raise RuntimeError("broken by the test")
        s = dataclasses.replace(s, status=how, reason=f"BROKEN_BY_TEST: {stage}", finished_at=pb._now())
        pb._finish_stage(s, time.perf_counter(), st)
        return s, None

    monkeypatch.setattr(pb, "_run_stage", run)


def start(c, topic: str, **settings) -> tuple[str, dict]:
    aid = M.automation(c, W, A, "whatsapp_educational", name=topic, topic_hint=topic, **settings)
    r = c.post(f"{AU}/{aid}/runs", headers=W.h(f"{BR}:editor", idem=True), json={"trigger": "manual"})
    return aid, ok(r, 202)


def retry(c, run_id: str):
    return c.post(f"{AU}/runs/{run_id}/retry", headers=W.h(f"{BR}:editor", idem=True))


def entries(db, topic: str) -> list[str]:
    with db.scoped(A, BR) as conn:
        return list(conn.execute(text("SELECT status FROM content_calendar_entries WHERE tenant_id=:t AND topic=:x ORDER BY created_at"),
                                 {"t": A, "x": topic}).scalars())


def approvals(db, topic: str) -> list[tuple[str, bool]]:
    """(decision, withdrawn) of the approvals asked for the pieces of this subject, in order."""
    with db.scoped(A, BR) as conn:
        return [tuple(x) for x in conn.execute(text(
            "SELECT p.decision, p.revoked_at IS NOT NULL FROM approvals p JOIN content_calendar_entries e ON e.tenant_id=p.tenant_id AND"
            " e.approval_id=p.approval_id WHERE p.tenant_id=:t AND e.topic=:x ORDER BY e.created_at"), {"t": A, "x": topic})]


def held_because(c, run: dict) -> str:
    v = ok(c.get(f"/sandbox/v1/production/runs/{run['detail']['result']['run_id']}", headers=W.h(f"{BR}:editor")))
    return next(s["reason"] for s in v["stages"] if s["key"] == "agent_delegation" and s["status"] == "HELD")


def decide(c, run: dict, decision: str = "approve") -> None:
    w = run["detail"]["result"]["waiting_for"]
    ok(c.post(f"/sandbox/v1/approvals/{w['approval_id']}/decision", headers=W.h(f"{BR}:approver", idem=True),
              json={"decision": decision, "asset_hash": w["asset_hash"], "note": "looked at it"}))


def goes_on(c, store, run: dict) -> None:
    """A second person approves the piece and the run comes to its usual end."""
    decide(c, run)
    done = CO.continue_run(c.app.state.sandbox, c.app, store, A, run["run_id"])
    assert (done["status"], done["reason"]) == ("succeeded", None)


@pytest.mark.parametrize(("topic", "stage", "how", "status"), [
    ("Steam for a crisp crust", "evaluation", "raise", "failed"), ("Freezing sliced bread", "approval", "HELD", "held")])
def test_a_run_that_broke_after_its_plan_is_tried_again_and_goes_on(c, store, db, monkeypatch, topic, stage, how, status):
    breaks(monkeypatch, stage, how)
    aid, first = start(c, topic)
    assert (first["status"], first["attempt"]) == (status, 1), first["detail"].get("result")
    assert entries(db, topic) == ["AWAITING_APPROVAL"] and approvals(db, topic) == [("PENDING", False)]

    second = ok(retry(c, first["run_id"]))
    assert (second["status"], second["attempt"]) == ("awaiting_approval", 2), second["detail"].get("result")
    assert entries(db, topic) == ["CANCELLED", "AWAITING_APPROVAL"]
    (_, withdrawn), now = approvals(db, topic)
    assert withdrawn and now == ("PENDING", False)  # one question to the approver, about the new piece

    goes_on(c, store, second)
    assert len(M.runs(c, W, A, aid)) == 2 and [x for x in entries(db, topic) if x != "CANCELLED"] != []
    err(retry(c, second["run_id"]), 409, "NOT_RETRYABLE")


def test_without_giving_back_the_next_attempt_is_held_by_the_one_before(c, db, monkeypatch):
    """What the correction is for: this is what happened before it."""
    topic = "Storing flour at home"
    monkeypatch.setattr(EX, "give_back_earlier", lambda *a: [])
    breaks(monkeypatch, "evaluation", "raise")
    _, first = start(c, topic)
    second = ok(retry(c, first["run_id"]))
    assert second["status"] == "held" and held_because(c, second).startswith("TOPIC_ALREADY_PLANNED")
    assert entries(db, topic) == ["AWAITING_APPROVAL"]


def test_the_automatic_attempt_gets_the_place_too(c, store, db, monkeypatch):
    topic = "Scoring a round loaf"
    aid = M.automation(c, W, A, "whatsapp_educational", name="By itself", event="content_request",
                       failure_policy={"max_attempts": 2, "backoff_seconds": 5})
    breaks(monkeypatch, "evaluation", "raise")
    p = runner_principal(A, BR, "m46rc")

    def carry_out(rid: str) -> dict:
        with EX.runner_executor(c.app.state.sandbox, c.app, p) as ex:
            return store.execute(p, A, rid, ex, durable=True)

    first = carry_out(M.request(c, W, f"{BR}:editor", BR, aid, topic, "rc-auto"))
    assert (first["status"], entries(db, topic)) == ("failed", ["AWAITING_APPROVAL"])
    second = EV.next_attempt(store, A, first["run_id"])
    assert EV.next_attempt(store, A, first["run_id"])["run_id"] == second["run_id"]
    second = carry_out(second["run_id"])
    assert (second["status"], second["attempt"]) == ("awaiting_approval", 2), second["detail"].get("result")
    assert entries(db, topic) == ["CANCELLED", "AWAITING_APPROVAL"]
    goes_on(c, store, second)


def test_an_approved_piece_keeps_its_place(c, store, db, monkeypatch):
    topic = "Preheating a baking stone"
    _, first = start(c, topic)
    assert first["status"] == "awaiting_approval", first["detail"].get("result")
    decide(c, first)
    breaks(monkeypatch, "scheduling", "FAILED")
    done = CO.continue_run(c.app.state.sandbox, c.app, store, A, first["run_id"])
    assert (done["status"], done["reason"]) == ("failed", "CONTINUATION_FAILED")
    before = entries(db, topic)
    second = ok(retry(c, first["run_id"]))
    assert second["status"] == "held" and held_because(c, second).startswith("TOPIC_ALREADY_PLANNED")
    assert entries(db, topic) == before and len(before) == 1 and before != ["CANCELLED"]
    assert approvals(db, topic) == [("GO", False)]


def test_a_version_that_a_person_edited_keeps_its_place(c, db):
    topic, me = "Proofing baskets and cloths", f"{BR}:editor"
    _, first = start(c, topic)
    piece = f"{PIECES}/ar-{first['run_id']}"
    ok(c.post(f"{piece}/take", headers=W.h(me, idem=True), json={"expected_version": 1, "reason": "the wording needs a person"}))
    ok(c.post(f"{piece}/edit", headers=W.h(me, idem=True), json={
        "fence": 1, "expected_version": 1, "title": "A calmer title", "text": "Dust the basket with flour before the dough goes in.",
        "call_to_action": "Save this note.", "note": "made it shorter"}))
    ok(c.post(f"{piece}/hand-back", headers=W.h(me, idem=True), json={"fence": 1, "outcome": "go_on", "note": "the words are right now"}))
    second = ok(retry(c, first["run_id"]))
    assert second["status"] == "held" and held_because(c, second).startswith("TOPIC_ALREADY_PLANNED")
    assert entries(db, topic) == ["AWAITING_APPROVAL"]
    it = ok(c.get(f"/sandbox/v1/content/items/ar-{first['run_id']}", headers=W.h(me)))
    assert it["status"] == "awaiting_approval" and it["versions"][-1]["origin"] == "manual_edit"  # still open for a decision


def test_three_attempts_and_no_more(c, db, monkeypatch):
    topic = "Shaping a long loaf"
    breaks(monkeypatch, "evaluation", "raise", times=3)
    aid, run = start(c, topic)
    for n in (2, 3):
        run = ok(retry(c, run["run_id"]))
        assert (run["status"], run["attempt"]) == ("failed", n), run["detail"].get("result")
        assert entries(db, topic) == ["CANCELLED"] * (n - 1) + ["AWAITING_APPROVAL"]
    err(retry(c, run["run_id"]), 409, "RETRY_EXHAUSTED")
    assert len(M.runs(c, W, A, aid)) == 3


def test_two_clicks_at_the_same_time_make_one_attempt(c, db, monkeypatch):
    topic = "Cooling bread on a rack"
    breaks(monkeypatch, "evaluation", "raise")
    aid, first = start(c, topic)
    with ThreadPoolExecutor(2) as pool:
        both = [ok(x) for x in pool.map(lambda _: retry(c, first["run_id"]), range(2))]
    assert len({x["run_id"] for x in both}) == 1 and "awaiting_approval" in {x["status"] for x in both}
    assert sorted(x["attempt"] for x in M.runs(c, W, A, aid)) == [1, 2]
    assert entries(db, topic) == ["CANCELLED", "AWAITING_APPROVAL"]
