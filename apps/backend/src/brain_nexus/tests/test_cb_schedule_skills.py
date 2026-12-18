"""Central Brain W14 scheduling *preparation* skills, planning and timezone handling. No DB, no network."""

from datetime import date

import pytest

from brain_nexus.agents.central_brain import skills_schedule as ss
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ObjectiveRequest,
    ResultStatus,
    ScheduleParams,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, plan_digest, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.publishing.calendar import CalendarError, local_to_utc, topic_key

SHA = "a" * 64


class FakeRT:
    def __init__(self, tools):
        self.tools, self.used = set(tools), []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        raise AssertionError("no provider use expected")


def _rt(cap):
    return FakeRT(next(i.tools for i in ss.SCHEDULE_IMPLEMENTATIONS if i.capability_id == cap))


def _cal(**over):
    base = dict(entry_id="e1", entry_status="APPROVED", channel_id="b-whatsapp-1", platform="whatsapp",
                topic_key="loss stop", trend_origin=False, planned_date="2027-01-04", slot_local="09:00",
                timezone="Asia/Kolkata", scheduled_at_utc="2027-01-04T03:30:00Z", time_notes=(),
                now_utc="2027-01-01T00:00:00Z", other_prepared=(), min_gap_minutes=60)
    base.update(over)
    return ss.validate_calendar(_rt("O27"), ss.CalendarCheckInput(**base))


def _appr(**over):
    base = dict(approval_id="ap1", decision="GO", asset_sha256=SHA, level="L4_qualified_human", approver_human=False,
                approver_kind="SANDBOX_SYNTHETIC", approver_id="human-1", author_id="agent:A15", age_days=1.0,
                expired=False)
    base.update(over)
    return ss.ApprovalFacts(**base)


def _pre(approval="default", **over):
    base = dict(approval=_appr() if approval == "default" else approval, content_sha256=SHA, regulated=True,
                channel_in_scope=True, platform="whatsapp", live_enabled=False, max_approval_age_days=14)
    base.update(over)
    return ss.preflight(_rt("C037"), ss.PreflightInput(**base))


def test_calendar_validation_passes_and_detects_conflicts():
    ok = _cal()
    assert ok.status is ResultStatus.COMPLETED and ok.output.validated and not ok.output.manual_only
    near = ss.PreparedSlot(intent_id="i2", entry_id="e2", scheduled_at_utc="2027-01-04T04:00:00Z", topic_key="other")
    r = _cal(other_prepared=(near,))
    assert r.status is ResultStatus.HELD and r.output.checks["no_slot_conflict"] is False
    far = ss.PreparedSlot(intent_id="i3", entry_id="e3", scheduled_at_utc="2027-01-04T06:00:00Z", topic_key="loss stop")
    d = _cal(other_prepared=(far,))
    assert d.output.checks["no_duplicate_post"] is False  # same topic already prepared on the channel
    same = ss.PreparedSlot(intent_id="i4", entry_id="e1", scheduled_at_utc="2027-01-04T03:30:00Z", topic_key="loss stop")
    assert _cal(other_prepared=(same,)).output.validated  # its own earlier intent is not a conflict
    t = _cal(trend_origin=True)
    assert t.output.validated and t.output.manual_only and any("manual handoff" in n for n in t.output.notes)


def test_calendar_validation_refuses_past_and_unapproved():
    assert _cal(now_utc="2027-02-01T00:00:00Z").output.checks["in_future"] is False
    r = _cal(entry_status="AWAITING_APPROVAL")
    assert r.status is ResultStatus.HELD and r.output.checks["entry_approved"] is False
    assert _cal(platform="telegram").output.checks["platform_authorized"] is False


def test_preflight_prepare_only_when_all_checks_pass():
    r = _pre()
    assert r.status is ResultStatus.COMPLETED and r.output.verdict == "PREPARE_ONLY"
    assert r.output.approval_attestation == "SANDBOX_SYNTHETIC_UNATTESTED"
    assert any("never valid for a real publication" in n for n in r.output.policy_receipt["notes"])
    assert _pre(approval=_appr(approver_human=True)).output.approval_attestation == "HUMAN_ATTESTED"
    assert _pre(approval=_appr(level="sandbox_review"), regulated=False).output.verdict == "PREPARE_ONLY"


@pytest.mark.parametrize("over,failed", [
    ({"approval": None}, "approval_present"),
    ({"approval": _appr(decision="PENDING")}, "approval_go"),
    ({"approval": _appr(decision="REJECTED")}, "approval_go"),
    ({"content_sha256": "b" * 64}, "hash_matches_content"),
    ({"approval": _appr(age_days=30.0)}, "approval_fresh"),
    ({"approval": _appr(expired=True)}, "approval_fresh"),
    ({"approval": _appr(approver_id="agent:A15")}, "approver_not_author"),
    ({"approval": _appr(approver_id=None)}, "authenticated_approver"),
    ({"approval": _appr(level="sandbox_review")}, "level_sufficient"),
    ({"channel_in_scope": False}, "channel_in_scope"),
    ({"platform": "instagram"}, "platform_authorized"),
])
def test_preflight_blocks_bad_approvals(over, failed):
    r = _pre(**over)
    assert r.status is ResultStatus.HELD and r.output.verdict == "BLOCK" and failed in r.output.reasons
    live = _pre(live_enabled=True)
    assert live.output.verdict == "BLOCK"


def test_intent_is_idempotent_and_never_published():
    inp = dict(tenant_id="t", entry_id="e1", channel_id="b-whatsapp-1", approval_id="ap1", asset_sha256=SHA,
               scheduled_at_utc="2027-01-04T03:30:00Z", timezone="Asia/Kolkata", local_time="2027-01-04 09:00",
               verdict="PREPARE_ONLY", validation_sha256=SHA, manual_only=False)
    rt = _rt("C040")
    a = ss.prepare_intent(rt, ss.IntentInput(**inp)).output
    b = ss.prepare_intent(rt, ss.IntentInput(**inp)).output
    assert a.idempotency_key == b.idempotency_key and a.state == "PREPARED"
    assert a.publish_state == "NOT_PUBLISHED" and a.submitted is False and a.retry_plan["armed"] is False
    assert a.retry_plan["on_unknown_state"].startswith("manual reconcile")
    assert rt.used == ["idempotency store", "idempotency store"]  # no publishing adapter
    c = ss.prepare_intent(rt, ss.IntentInput(**{**inp, "scheduled_at_utc": "2027-01-05T03:30:00Z"})).output
    assert c.idempotency_key != a.idempotency_key
    with pytest.raises(PermissionError):
        ss.prepare_intent(rt, ss.IntentInput(**{**inp, "verdict": "BLOCK"}))


# ---- timezone + topic helpers ----------------------------------------------------------------------
def test_timezone_conversion_and_dst():
    at, notes = local_to_utc(date(2027, 1, 4), "09:00", "Asia/Kolkata")
    assert at.isoformat() == "2027-01-04T03:30:00+00:00" and notes == ()
    at2, _ = local_to_utc(date(2027, 7, 1), "09:00", "America/New_York")
    assert at2.hour == 13  # EDT (UTC-4)
    with pytest.raises(CalendarError) as e:
        local_to_utc(date(2027, 3, 14), "02:30", "America/New_York")  # skipped by the DST change
    assert e.value.code == "NONEXISTENT_LOCAL_TIME"
    _, amb = local_to_utc(date(2027, 11, 7), "01:30", "America/New_York")
    assert amb and "first occurrence" in amb[0]
    for bad in (("25:00", "UTC"), ("09:00", "Mars/Olympus")):
        with pytest.raises(CalendarError):
            local_to_utc(date(2027, 1, 4), *bad)
    assert topic_key("Stop-loss orders") == topic_key("orders: stop loss")


# ---- planning --------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _plan(reg):
    obj = normalize(ObjectiveRequest(objective="Prepare the publication schedule for calendar entry e1", brand_id="b",
                                     platform="whatsapp", channel_id="c", schedule=ScheduleParams(entry_id="e1")))
    items = (ContextItem(key="channel", status=ContextStatus.AVAILABLE, value={"platform": "whatsapp"}, source="c",
                         trust=Trust.SYSTEM),)
    ctx = ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id="t", brand_id="b", property_id=None),
                           actor_id="a", items=items, missing=(), policies=())
    return Planner(reg).plan(obj, ctx)


def test_w14_prepares_but_publishing_stays_blocked(reg):
    plan = _plan(reg)
    assert plan.workflow_id == "W14" and validate_plan(plan, reg).valid
    d = [(s.workflow_step_index, s.role_id, s.capability_id, s.disposition) for s in plan.steps]
    assert d[:3] == [(1, "A27", "O27", StepDisposition.EXECUTE), (2, "A42", "C037", StepDisposition.EXECUTE),
                     (3, "A29", "C040", StepDisposition.EXECUTE)]
    assert d[3][1] == "A29" and d[3][3] is StepDisposition.BLOCKED_BY_POLICY  # publish/result
    assert all(x[3] is StepDisposition.NOT_REACHED for x in d[4:])  # verification: nothing was published
    assert plan.steps[2].allowed_tools == ("idempotency store",)
    assert plan.approval.level == "verified_prior_approval"
    # tampering: giving the prepare-only step the publishing adapter, or executing step 4, is refused
    steps = list(plan.steps)
    steps[2] = steps[2].model_copy(update={"allowed_tools": ("authorized publishing adapter", "idempotency store")})
    bad = plan.model_copy(update={"steps": tuple(steps)})
    bad = bad.model_copy(update={"plan_sha256": plan_digest(bad)})
    assert any("publishing step cannot execute" in e for e in validate_plan(bad, reg).errors)
    steps = list(plan.steps)
    steps[3] = steps[3].model_copy(update={"disposition": StepDisposition.EXECUTE, "capability_id": "C040"})
    bad = plan.model_copy(update={"steps": tuple(steps)})
    bad = bad.model_copy(update={"plan_sha256": plan_digest(bad)})
    assert any("s4: publishing step cannot execute" in e for e in validate_plan(bad, reg).errors)


def test_w12_publish_step_still_blocked_and_capabilities_stay_in_their_workflow(reg):
    for role, cap, wf in (("A29", "C040", "W12"), ("A10", "C011", "W12"), ("A42", "C037", "W12"),
                          ("A28", "C036", "W14"), ("A28", "C027", "W14")):
        if reg.is_mapped(role, cap, wf):
            assert reg.authorize_step(role, cap, wf).policy_id in {"registry.workflow_not_declared",
                                                                    "registry.not_implemented"}
