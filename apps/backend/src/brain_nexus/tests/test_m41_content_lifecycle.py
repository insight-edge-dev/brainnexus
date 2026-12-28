"""Mission 41 lane A: the Content Command Center lifecycle is derived deterministically from the authoritative records
(``core.content_items.derive``; pure, no database). Scheduled is never Published; a synthetic delivery never
publishes; only a non-synthetic PUBLISHED job with a platform reference and a receipt is Published."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain.production_b9c import STAGES
from brain_nexus.core.content_items import STATUSES, Facts, derive

def stages(upto: int, status: str = "PASS", then: str = "PENDING", reason: str = "", **overrides: str
           ) -> tuple[tuple[int, str, str, str], ...]:
    """Stages 1..upto in ``status``, the rest in ``then``; ``overrides`` maps "s<i>" to a status."""
    out = []
    for i, k, _ in STAGES:
        s = status if i <= upto else then
        s = overrides.get(f"s{i}", s)
        out.append((i, k, s, reason if s not in ("PASS", "PENDING") else ""))
    return tuple(out)


def run(**kw) -> Facts:
    base = {"has_run": True, "run_status": "RUNNING", "exec_status": "RUNNING"}
    return Facts(**{**base, **kw})


def check(f: Facts, status: str) -> tuple[str, str, str | None]:
    got = derive(f)
    assert got[0] == status, got
    assert got[1], "every status carries a reason"
    return got


@pytest.mark.parametrize("auto,status", [("queued", "planning"), ("running", "planning"), ("failed", "failed"),
                                         ("held", "held"), ("cancelled", "cancelled"), ("skipped", "cancelled")])
def test_automation_run_without_a_production_run(auto, status):
    s, why, _ = check(Facts(automation_status=auto, automation_error="CLIENT_SUSPENDED" if auto == "failed" else None),
                      status)
    if auto == "failed":
        assert why.startswith("CLIENT_SUSPENDED: the client organization is suspended")


@pytest.mark.parametrize("current,status", [(1, "researching"), (2, "researching"), (3, "planning"), (5, "planning"),
                                            (6, "generating"), (13, "generating"), (14, "rendering"),
                                            (15, "quality_review")])
def test_in_flight_phase_follows_the_first_unfinished_stage(current, status):
    check(run(stages=stages(current - 1)), status)


def test_waiting_for_presenter_jobs_is_rendering_with_the_stage_reason_and_a_resume_action():
    st = stages(13, then="PENDING", s14="WAITING")
    st = tuple((i, k, s, "PRESENTER_JOBS_IN_FLIGHT: 2 segments" if i == 14 else r) for i, k, s, r in st)
    _, why, action = check(run(stages=st, waiting_stage="video_composition"), "rendering")
    assert "PRESENTER_JOBS_IN_FLIGHT" in why and action == "resume the run"


def test_stalled_run_says_so():
    _, why, _ = check(run(stages=stages(6), stalled=True), "generating")
    assert "no progress recorded for over 15 minutes" in why


def test_awaiting_independent_approval():
    _, _, action = check(run(run_status="AWAITING_APPROVAL", stages=stages(15, s16="WAITING"), approval="PENDING"),
                         "awaiting_approval")
    assert "independent approver" in action


def test_go_before_the_run_resumes_is_approved_not_scheduled():
    _, _, action = check(run(run_status="AWAITING_APPROVAL", stages=stages(15, s16="WAITING"), approval="GO"),
                         "approved")
    assert "resume" in action


def test_scheduled_is_never_published():
    f = run(run_status="AWAITING_EVIDENCE", stages=stages(17, s18="WAITING"), approval="GO", schedule_state="PREPARED")
    _, why, _ = check(f, "scheduled")
    assert "nothing is published" in why


def test_synthetic_delivery_with_a_receipt_never_publishes():
    f = run(run_status="AWAITING_EVIDENCE", stages=stages(17, s18="WAITING"), approval="GO", schedule_state="PREPARED",
            publications=(("PUBLISHED", True, True), ("DELIVERING", True, False)))
    check(f, "scheduled")


def test_only_a_verified_non_synthetic_receipt_is_published():
    base = {"run_status": "AWAITING_EVIDENCE", "stages": stages(17, s18="WAITING"), "approval": "GO",
            "schedule_state": "PREPARED"}
    check(run(**base, publications=(("PUBLISHED", False, False),)), "scheduled")  # no receipt / platform reference
    check(run(**base, publications=(("DELIVERING", False, False),)), "publishing")
    check(run(**base, publications=(("RECONCILE_REQUIRED", False, False),)), "publishing")
    check(run(**base, publications=(("PUBLISHED", False, True),)), "published")


def test_cancelled_schedule_after_go_is_approved_and_held_scheduling_is_held():
    check(run(run_status="AWAITING_EVIDENCE", stages=stages(17, s18="WAITING"), approval="GO",
              schedule_state="CANCELLED"), "approved")
    st = tuple((i, k, s, "CHANNEL_NOT_ELIGIBLE" if i == 17 else r) for i, k, s, r in stages(16, then="PENDING",
                                                                                              s17="HELD"))
    _, why, _ = check(run(run_status="COMPLETED_WITH_HOLDS", exec_status="HELD", stages=st, approval="GO"), "held")
    assert why == "CHANNEL_NOT_ELIGIBLE"


@pytest.mark.parametrize("decision", ["REJECTED", "REVOKED"])
def test_rejection_or_revocation_requires_a_revision(decision):
    _, why, action = check(run(run_status="REJECTED", exec_status="HELD", stages=stages(15, s16="HELD"),
                               approval=decision), "revision_required")
    assert action == "regenerate a new version"
    _, why, _ = check(run(run_status="REJECTED", exec_status="HELD", stages=stages(15, s16="HELD"),
                          approval=decision, revision_feedback="Shorten the hook and cite the source"),
                      "revision_required")
    assert why == "Shorten the hook and cite the source"


def test_a_failed_stage_fails_the_version_whatever_else_happened():
    st = tuple((i, k, s, "STAGE_ERROR RuntimeError: boom" if i == 12 else r)
               for i, k, s, r in stages(11, then="PENDING", s12="FAILED"))
    _, why, _ = check(run(run_status="FAILED", exec_status="FAILED", stages=st), "failed")
    assert why.startswith("STAGE_ERROR")
    check(run(run_status="FAILED", exec_status="FAILED", stages=stages(19), approval="GO",
              schedule_state="PREPARED"), "failed")


def test_finished_without_approval_is_held_with_the_first_hold():
    st = tuple((i, k, s, "IMAGE_PROVIDER_HELD" if i == 12 else ("PACKAGE_INCOMPLETE" if i == 14 else r))
               for i, k, s, r in stages(19, s12="HELD", s14="BLOCKED", s16="BLOCKED", s17="BLOCKED"))
    _, why, _ = check(run(run_status="COMPLETED_WITH_HOLDS", exec_status="HELD", stages=st), "held")
    assert why == "IMAGE_PROVIDER_HELD"


def test_cancelled_automation_cancels_its_content_even_with_a_run():
    check(run(automation_status="cancelled", automation_error="CANCELLED_BY_USER", stages=stages(3)), "cancelled")


def test_every_lifecycle_status_is_reachable():
    go = {"approval": "GO", "schedule_state": "PREPARED", "run_status": "AWAITING_EVIDENCE",
          "stages": stages(17, s18="WAITING")}
    facts = [Facts(automation_status="queued"), Facts(automation_status="cancelled"),
             Facts(automation_status="held"), run(stages=stages(0)), run(stages=stages(5)), run(stages=stages(13)),
             run(stages=stages(14)), run(stages=stages(15, s16="WAITING"), approval="PENDING"),
             run(stages=stages(15, s16="WAITING"), approval="GO"), run(**go),
             run(**go, publications=(("DELIVERING", False, False),)),
             run(**go, publications=(("PUBLISHED", False, True),)),
             run(stages=stages(15, s16="HELD"), approval="REJECTED"),
             run(run_status="FAILED", exec_status="FAILED", stages=stages(3, s4="FAILED"))]
    assert {derive(f)[0] for f in facts} == set(STATUSES)
