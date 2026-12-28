"""Mission 43 lane D: the one content lifecycle (pure; no database)."""

from __future__ import annotations

import pytest

from brain_nexus.core.content_items import Facts
from brain_nexus.core.content_lifecycle import ORDER, of_request, phases

T0, T1 = "2026-01-01T00:00:00.000Z", "2026-01-01T01:00:00.000Z"


def stage(i: int, status: str, reason: str = "") -> dict:
    return {"index": i, "key": f"s{i}", "status": status, "reason": reason,
            "started_at": None if status == "PENDING" else T0, "finished_at": T1 if status == "PASS" else None}


def life(done: int, then: str = "PENDING", reason: str = "", extra: dict[int, str] | None = None, **facts):
    ss = [stage(i, "PASS" if i <= done else then if i == done + 1 else "PENDING", reason if i == done + 1 else "")
          for i in range(1, 20)]
    for i, st in (extra or {}).items():
        ss[i - 1] = stage(i, st, f"{st.lower()} at {i}")
    f = Facts(**{"has_run": True, "run_status": "RUNNING", "exec_status": "RUNNING", **facts},
              stages=tuple((s["index"], s["key"], s["status"], s["reason"]) for s in ss))
    v = phases(f, ss, requested_at=T0, requested_by="someone")
    assert [p["key"] for p in v["phases"]] == ORDER and "percent" not in str(v)
    return v, {p["key"]: p["state"] for p in v["phases"]}


@pytest.mark.parametrize(("done", "current"), [(0, "researching"), (2, "planning"), (7, "generating"), (13, "rendering"),
                                               (14, "quality_review")])
def test_a_running_item_is_in_one_phase(done, current):
    v, st = life(done, "RUNNING")
    assert v["current"] == current and st[current] == "current" and v["stopped"] is None
    before, after = ORDER[:ORDER.index(current)], ORDER[ORDER.index(current) + 1:]
    assert all(st[k] == "done" for k in before) and all(st[k] == "not_started" for k in after)


def test_approval_schedule_and_publication_follow_the_records():
    v, st = life(15, approval="PENDING")
    assert v["current"] == "awaiting_approval" and st["approved"] == "not_started"
    v, st = life(16, approval="GO", schedule_state=None)
    assert v["current"] == "approved" and (st["awaiting_approval"], st["approved"]) == ("done", "done")
    v, st = life(17, approval="GO", schedule_state="PREPARED")
    assert v["current"] == "scheduled" and st["publishing"] == st["published"] == "not_started"
    v, st = life(17, approval="GO", schedule_state="PREPARED", publications=(("DELIVERING", False, False),))
    assert v["current"] == "publishing" and st["published"] == "not_started"
    v, st = life(17, approval="GO", schedule_state="PREPARED", publications=(("PUBLISHED", False, True),))
    assert v["current"] == "published" and st["publishing"] == "done"
    v, st = life(16, approval="GO", extra={17: "HELD"})
    assert (v["current"], v["stopped"], st["scheduled"]) == ("scheduled", "held", "held")
    v, st = life(17, approval="GO", schedule_state="CANCELLED")
    assert v["current"] == "approved" and st["scheduled"] == "cancelled"


def test_synthetic_or_unverified_records_never_publish_or_complete_performance():
    for pub in (("PUBLISHED", True, True), ("PUBLISHED", False, False)):
        _, st = life(19, approval="GO", schedule_state="PREPARED", publications=(pub,))
        assert st["published"] == st["performance"] == st["learning"] == "not_started", pub
    v, _ = life(19, approval="GO", schedule_state="PREPARED")
    note = next(p["note"] for p in v["phases"] if p["key"] == "performance")
    assert "synthetic" in note and "not published" in note
    v, st = life(19, approval="GO", schedule_state="PREPARED", publications=(("PUBLISHED", False, True),))
    assert v["current"] == "learning" and st["performance"] == "done"


def test_every_way_an_item_stops():
    v, st = life(6, "FAILED", "the writer failed", run_status="FAILED")
    assert (v["stopped"], v["current"], st["generating"]) == ("failed", "generating", "failed")
    assert next(p for p in v["phases"] if p["key"] == "generating")["note"] == "the writer failed"
    v, st = life(9, "HELD", "no evidence", exec_status="HELD")
    assert (v["stopped"], v["current"]) == ("held", "generating")
    v, st = life(15, exec_status="FAILED")  # the run failed between two stages: no finished phase is called failed
    assert (v["current"], st["awaiting_approval"], st["quality_review"]) == ("awaiting_approval", "failed", "done")
    v, st = life(16, approval="REJECTED")
    assert (v["stopped"], v["current"], st["approved"]) == ("rejected", "awaiting_approval", "rejected")
    v, _ = life(16, approval="REJECTED", revision_feedback="shorter")
    assert v["stopped"] == "revision_requested"
    v, st = life(7, "RUNNING", automation_status="cancelled")
    assert (v["stopped"], v["current"], st["generating"]) == ("cancelled", "generating", "cancelled")


@pytest.mark.parametrize(("status", "state", "stopped"), [("queued", "current", None), ("failed", "failed", "failed"),
                                                          ("held", "held", "held"), ("skipped", "cancelled", "cancelled")])
def test_an_automation_run_without_production(status, state, stopped):
    v = phases(Facts(automation_status=status), [], requested_at=T0, requested_by=None)
    st = {p["key"]: p["state"] for p in v["phases"]}
    assert (v["current"], st["planning"], v["stopped"]) == ("planning", state, stopped)
    assert st["researching"] == "not_started"


def test_not_applicable_stages_are_not_called_done():
    _, st = life(15, extra={14: "NOT_APPLICABLE"}, approval="PENDING")
    assert st["rendering"] == "not_needed" and st["quality_review"] == "done"


def test_a_request_without_content():
    row = {"state": "SUBMITTED", "decision_note": None}
    v = of_request(row, T0, None)
    assert (v["current"], v["stopped"], v["phases"][0]["state"]) == ("requested", None, "current")
    v = of_request({"state": "DECLINED", "decision_note": "covered"}, T0, T1)
    assert (v["stopped"], v["stopped_label"], v["reason"]) == ("rejected", "Declined", "covered")
    assert of_request({**row, "state": "CANCELLED"}, T0, T1)["stopped"] == "cancelled"
    assert all(p["state"] == "not_started" for p in v["phases"][1:])


def test_a_topic_the_memory_does_not_know_is_no_hold():
    miss = "NO_RETRIEVAL_HITS: brand memory search returned nothing for the topic"
    _, st = life(6, "HELD", miss, extra=dict.fromkeys(range(8, 16), "PASS"), approval="PENDING")
    assert st["generating"] == "done"
    _, st = life(6, "HELD", "DERIVED_FROM_REVOKED", extra=dict.fromkeys(range(8, 16), "PASS"), approval="PENDING")
    assert st["generating"] == "held"  # a real hold stays one


def test_an_approved_automated_item_continues_by_itself():
    v, _ = life(15, "WAITING", approval="GO", automation_status="awaiting_approval")
    assert (v["current"], v["required_action"]) == ("approved", None)
    v, _ = life(15, "WAITING", approval="GO")
    assert "resumes" in v["required_action"]


def test_a_rejection_says_what_the_approver_wrote():
    v, _ = life(16, approval="REJECTED", decision_note="vary the exercise shown")
    assert v["stopped"] == "rejected" and v["reason"].endswith("rejected this version: vary the exercise shown")


def test_every_phase_that_has_not_begun_says_what_it_waits_for():
    v, _ = life(5, "RUNNING", approval=None)
    waiting = {p["key"]: p["note"] for p in v["phases"] if p["state"] == "not_started"}
    assert waiting["rendering"] == "waits for the script, the pictures and the voice" and all(waiting.values())
    v, _ = life(15, approval="PENDING")
    assert next(p["note"] for p in v["phases"] if p["key"] == "awaiting_approval") == v["required_action"]
    v, _ = life(5, "FAILED", "the writer failed", run_status="FAILED", exec_status="FAILED")
    assert {p["note"] for p in v["phases"] if p["state"] == "not_started"} == {"not reached: the piece stopped at Generating"}
    v = of_request({"state": "CANCELLED", "decision_note": None}, T0, T1)
    assert v["phases"][1]["note"] == "not reached: the piece stopped at Requested"
