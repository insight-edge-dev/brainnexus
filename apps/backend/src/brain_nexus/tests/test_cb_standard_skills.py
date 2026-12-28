"""W06 standard content pipeline: routing, the two new handlers, the reused variants chained, the bounded
redraft and the step summary. No DB, no network, no provider (the fake runtime returns synthetic text)."""

import hashlib

import pytest

from brain_nexus.agents.central_brain import skills as sk
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ObjectiveRequest,
    ResultStatus,
    StandardPipelineParams,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, PlanningRefused, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skill_base import DraftSentence
from brain_nexus.agents.central_brain.skills_factcheck import content_factual_qa
from brain_nexus.agents.central_brain.skills_standard import (
    MAX_REDRAFT_ROUNDS,
    ComplianceRecordInput,
    WorkPlanInput,
    compliance_record,
    redraft_directive,
    work_plan,
)
from brain_nexus.agents.central_brain.standard_pipeline import pipeline_summary, w06_inputs
from brain_nexus.core.contracts import Decision, Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests.test_cb_skills import FakeRT

KNOWLEDGE = [
    {"item_id": "k1", "content": "Risk management means deciding in advance how much you can lose.",
     "source_ref": "brand:guide#1", "title": "Risk"},
    {"item_id": "k2", "content": "A stop-loss order closes a position at a pre-set level to limit a loss.",
     "source_ref": "brand:guide#2", "title": "Stop-loss"},
    {"item_id": "k3", "content": "Position sizing keeps each single loss small compared with the account.",
     "source_ref": "brand:guide#3", "title": "Sizing"},
]
ENTRY = {"entry_id": "e1", "status": "DRAFTING", "channel_id": "c", "platform": "whatsapp",
         "topic": "risk management basics", "angle": "the basics", "category": "education", "format": "text_post",
         "financial": False, "priority": 2, "planned_date": "2026-12-21", "slot_local": "09:00",
         "timezone": "Europe/London", "knowledge_item_ids": ["k1", "k2", "k3"], "source": "W05", "version": 3}
APPROVED_OPP = {"basis": "W05_portfolio", "source_execution_id": "x0", "decision_sha256": "d" * 64, "priority": 2,
                "trend_origin": False, "portfolio_approval": {"approval_id": "a0", "decision": "GO",
                                                              "approver_human": True, "expired": False}}


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), sk.IMPLEMENTATIONS, sk.SANDBOX_EXECUTION_POLICY)


def _rt(role, cap):
    return FakeRT(next(i.tools for i in sk.IMPLEMENTATIONS if (i.role_id, i.capability_id) == (role, cap)
                       and "W06" in i.workflows))


def _item(key, value, status=ContextStatus.AVAILABLE):
    return ContextItem(key=key, status=status, value=value, source="test", trust=Trust.SYSTEM)


def _ctx(platform="whatsapp", knowledge=KNOWLEDGE, rules=(), opportunity=APPROVED_OPP, exclude=(), regulated=False):
    items = (
        _item("channel", {"platform": platform}), _item("property", {"risk_class": "REGULATED" if regulated
                                                                      else "STANDARD"}),
        _item("calendar_entry", {**ENTRY, "platform": platform}), _item("opportunity", opportunity),
        _item("context_passport", None), _item("w06_directive", {"round": 1 if exclude else 0,
                                                                 "redraft_of": "x1" if exclude else None,
                                                                 "exclude_item_ids": list(exclude)}),
        _item("topic_knowledge", list(knowledge)),
        _item("brand_guidelines", [{"kind": "tone", "content": "Calm, plain and friendly."}]),
        _item("content_history", []), _item("execution_constraints", {"format_limit_chars": 1000}),
        _item("brand_policy", {"version": 2, "policy_sha256": "p" * 64, "rules": list(rules)}),
    )
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id="t", brand_id="b", property_id=None),
                            actor_id="a", items=items, missing=(), policies=())


def _obj(platform="whatsapp", text="Topic: risk management basics\n\nRun the standard content pipeline"):
    return normalize(ObjectiveRequest(objective=text, brand_id="b", platform=platform, channel_id="c",
                                      standard_pipeline=StandardPipelineParams(entry_id="e1")))


def _run(reg, ctx, obj, stop_at_hold=True):
    """Executes the plan's EXECUTE steps in order like the Temporal workflow: a HELD step stops descendants."""
    plan = Planner(reg).plan(obj, ctx)
    prior, results = {}, {}
    for s in plan.steps:
        if s.disposition is not StepDisposition.EXECUTE:
            continue
        impl = reg.implementation(s.role_id, s.capability_id, "W06")
        inp = impl.input_model.model_validate(w06_inputs(plan, s, ctx, obj, prior, reg.sha256))
        hr = impl.handler(FakeRT(impl.tools), inp)
        prior[s.step_id] = hr.output.model_dump(mode="json")
        results[s.step_id] = hr
        if stop_at_hold and hr.status in (ResultStatus.HELD, ResultStatus.FAILED):
            break
    return plan, prior, results


# ---- planning ------------------------------------------------------------------------------------
def test_w06_plan_routes_variants_and_blocks_publishing(reg):
    plan = Planner(reg).plan(_obj(), _ctx())
    assert plan.workflow_id == "W06" and len(plan.steps) == 10 and validate_plan(plan, reg).valid
    disp = [(s.role_id, s.capability_id, s.disposition) for s in plan.steps]
    ex = StepDisposition.EXECUTE
    assert disp[:7] == [("A03", "O03", ex), ("A14", "C018", ex), ("A15", "C096", ex), ("A16", "C038", ex),
                        ("A18", "C023", ex), ("A28", "C036", ex), ("A41", "O41", ex)]
    assert disp[7] == ("A29", None, StepDisposition.BLOCKED_BY_POLICY)  # never prepare-only before approval
    assert [d[2] for d in disp[8:]] == [StepDisposition.NOT_REACHED] * 2
    assert plan.approval.required and "exact asset hash" in plan.approval.reasons[0]
    s3 = {r.capability_id: r.reason for r in plan.steps[2].routing.rejected}
    assert "Google / Search" in s3["C065"] or "no sandbox implementation" in s3["C065"]  # W11's, not W06's


def test_w06_variants_reuse_existing_handlers_and_add_no_pair(reg):
    from brain_nexus.agents.central_brain import skills_creative as cr

    v = {(i.role_id, i.capability_id): i for i in sk.IMPLEMENTATIONS if "W06" in i.workflows}
    assert set(v) == {("A03", "O03"), ("A14", "C018"), ("A15", "C096"), ("A16", "C038"), ("A18", "C023"),
                      ("A28", "C036"), ("A41", "O41"),
                      ("A15", "C021"), ("A15", "C058"), ("A28", "C027")}  # Batch 4 lane D: YouTube-scoped variants
    from brain_nexus.agents.central_brain import skills_longform as lf, skills_video as vd  # Batch 4 lane D

    assert v[("A15", "C021")].handler is vd.short_script and v[("A15", "C058")].handler is lf.longform_script
    assert v[("A28", "C027")].handler is vd.youtube_metadata  # Batch 4 lane D
    assert v[("A14", "C018")].handler is sk.editorial_brief and v[("A15", "C096")].handler is sk.draft_copy
    assert v[("A28", "C036")].handler is sk.adapt_for_channel and v[("A18", "C023")].handler is cr.visual_concept
    assert all(i.tests for i in v.values()) and reg.implementation("A29", "C040", "W06") is None
    pairs = {(i.role_id, i.capability_id) for i in sk.IMPLEMENTATIONS if i.workflows != frozenset({"W06"})}
    assert set(v) <= pairs  # every W06 pair already existed for another workflow


def test_w06_youtube_is_held_not_improvised(reg):
    with pytest.raises(PlanningRefused) as e:
        Planner(reg).plan(_obj("youtube"), _ctx("youtube"))
    assert e.value.decision is Decision.HOLD and e.value.code == "NO_EXECUTABLE_AGENT"


def test_policy_disabled_platform_denies_before_any_step(reg):
    with pytest.raises(PlanningRefused) as e:
        Planner(reg).plan(_obj(), _ctx(rules=({"rule_id": "r1", "rule": "platform_disabled",
                                               "platform": "whatsapp"},)))
    assert e.value.decision is Decision.DENY and e.value.code == "PLATFORM_DISABLED_BY_POLICY"


# ---- A03 work plan -------------------------------------------------------------------------------
def _wp(**kw):
    base = dict(entry=ENTRY, opportunity=APPROVED_OPP, passport=None, policy={"version": 2, "policy_sha256": "p"},
                channel_in_scope=True, knowledge_ids=("k1", "k2"), missing_context=(), context_version="c" * 64,
                registry_sha256="r" * 64, steps=({"step_id": "s1", "index": 1, "role_id": "A03",
                                                  "capability_id": "O03", "disposition": "EXECUTE"},
                                                 {"step_id": "s9", "index": 9, "role_id": "A38",
                                                  "capability_id": None, "disposition": "NOT_REACHED"}),
                redraft={"round": 0, "redraft_of": None, "exclude_item_ids": []})
    base.update(kw)
    return work_plan(_rt("A03", "O03"), WorkPlanInput(**base))


def test_a_plan_without_knowledge_names_the_notes_that_wait_for_the_answer_about_ai():
    bare = dict(knowledge_ids=(), missing_context=("topic_knowledge",))
    said, = _wp(**bare, notes_waiting=2).output.problems
    assert "there is no approved knowledge about this subject yet" in said and "2 approved notes are held back" in said and "Knowledge Sources" in said
    assert "held back" not in _wp(**bare).output.problems[0] and _wp(notes_waiting=2).output.problems == ()


def test_work_plan_ready_with_approved_opportunity():
    r = _wp()
    assert r.status is ResultStatus.COMPLETED and r.output.decision == "READY" and all(r.output.checks.values())
    assert r.output.passport["kind"] == "assembled_context_reference"
    assert r.output.passport["source_ids"] == ["k1", "k2"]
    assert r.output.policy_version == 2 and r.output.revision == 1
    assert "real publication" in r.output.work_plan[1]["note"]  # step 9 planned as not reached, with the reason
    accepted = _wp(passport={"task_id": "h1", "status": "ACCEPTED", "passport_sha256": "f" * 64})
    assert accepted.output.passport["kind"] == "W20_handoff" and accepted.output.passport["task_id"] == "h1"
    manual = _wp(opportunity={"basis": "human_entry", "created_by": "user:editor", "score": None})
    assert manual.output.decision == "READY" and manual.output.opportunity["score"] is None  # no score invented


def test_work_plan_holds_unapproved():
    pending = {**APPROVED_OPP, "portfolio_approval": {"decision": "PENDING", "approver_human": False}}
    r = _wp(opportunity=pending)
    assert r.status is ResultStatus.HELD and not r.output.checks["approved_opportunity"]
    assert _wp(opportunity={**APPROVED_OPP, "portfolio_approval": {"decision": "GO", "approver_human": True,
                                                                   "expired": True}}).output.decision == "HELD"
    assert _wp(opportunity={"basis": "human_entry", "created_by": "agent:A03"}).output.decision == "HELD"
    assert _wp(opportunity={}).output.decision == "HELD"


def test_work_plan_holds_incomplete_contract():
    assert _wp(knowledge_ids=()).output.decision == "HELD"
    assert _wp(missing_context=("brand_guidelines",)).output.decision == "HELD"
    assert _wp(policy=None).output.decision == "HELD"
    assert _wp(channel_in_scope=False).output.decision == "HELD"
    assert _wp(entry={**ENTRY, "status": "PLANNED"}).output.decision == "HELD"
    r = _wp(redraft={"round": 2, "redraft_of": "x", "exclude_item_ids": ["k1"]})
    assert r.output.decision == "HELD" and not r.output.checks["redraft_bounded"]


# ---- the full chain (reused variants + new handlers) ---------------------------------------------
def test_w06_chain_reaches_human_approval(reg):
    plan, out, res = _run(reg, _ctx(), _obj())
    assert [s for s in res] == ["s1", "s2", "s3", "s4", "s5", "s6", "s7"]
    assert out["s4"]["decision"] == "PASS_TO_NEXT_OWNER"
    rec = out["s7"]
    assert res["s7"].status is ResultStatus.NEEDS_REVIEW and rec["decision"] == "HOLD_FOR_HUMAN_APPROVAL"
    assert rec["asset_sha256"] == out["s6"]["payload_sha256"]  # the approval binds the exact candidate hash
    assert rec["hash_chain"]["draft"] == hashlib.sha256(out["s3"]["body"].encode()).hexdigest()
    assert rec["hash_chain"]["fact_check_report"] == out["s4"]["report_sha256"]
    assert rec["published"] is False and rec["mandatory_reviews"][-1]["status"] == "PENDING"
    assert out["s5"]["checks"] and all(out["s5"]["checks"].values())


def test_policy_hold_stops_descendants(reg):
    rules = ({"rule_id": "r9", "rule": "required_disclosure", "platform": "all", "value": "Sponsored by nobody"},)
    plan, out, res = _run(reg, _ctx(rules=rules), _obj())
    assert res["s7"].status is ResultStatus.HELD and out["s7"]["decision"] == "BLOCKED"
    held = _ctx(knowledge=[{**KNOWLEDGE[0], "content": "Gold will rise next week, buy now."}])
    plan, out, res = _run(reg, held, _obj())
    assert list(res)[-1] in ("s2", "s3", "s4") and res[list(res)[-1]].status is ResultStatus.HELD
    assert "s5" not in res and "s7" not in res  # nothing after a hold runs


def test_prohibited_claim_blocks_without_redraft(reg):
    k = [{**KNOWLEDGE[0], "content": "Prices will rise after the meeting."}, KNOWLEDGE[1]]
    plan, out, res = _run(reg, _ctx(knowledge=k), _obj())
    fc = out.get("s4")
    assert fc is not None and fc["decision"] == "BLOCKED" and res["s4"].status is ResultStatus.HELD
    assert redraft_directive(fc, out["s3"], 0, ["k1", "k2"])[0] is None  # BLOCKED ends the run


def test_redraft_excluded_items_never_reach_the_draft(reg):
    plan, out, res = _run(reg, _ctx(exclude=("k2",)), _obj())
    used = {i for s in out["s3"]["sentences"] for i in s["support"]}
    assert "k2" not in used and {"k1", "k3"} <= used and out["s1"]["revision"] == 2


# ---- bounded redraft directive -----------------------------------------------------------------
def _returned():
    draft = {"sentences": [{"text": "Risk management means deciding in advance how much you can lose.",
                            "support": ["k1"]},
                           {"text": "Most traders lose 70 percent of their accounts within a year.",
                            "support": ["k2"]}]}
    payload = "\n".join(s["text"] for s in draft["sentences"])
    from brain_nexus.agents.central_brain.skill_base import KnowledgePoint
    from brain_nexus.agents.central_brain.skills_factcheck import FactCheckInput

    r = content_factual_qa(_rt("A16", "C038"), FactCheckInput(
        payload=payload, payload_sha256=hashlib.sha256(payload.encode()).hexdigest(),
        sentences=tuple(DraftSentence(**s) for s in draft["sentences"]),
        knowledge=(KnowledgePoint(item_id="k1", text=KNOWLEDGE[0]["content"]),
                   KnowledgePoint(item_id="k2", text="Stop-loss orders limit a loss.")), author_role="A15"))
    return r.output.model_dump(mode="json"), draft


def test_fact_check_return_gets_one_bounded_redraft_then_held():
    fc, draft = _returned()
    assert fc["decision"] == "RETURN_TO_DRAFT_OWNER" and fc["return_to"] == "A15"
    exclude, reason = redraft_directive(fc, draft, 0, ["k1", "k2", "k3"])
    assert exclude == ("k2",) and "redraft" in reason
    again, why = redraft_directive(fc, draft, MAX_REDRAFT_ROUNDS, ["k1", "k3"])
    assert again is None and "limit" in why  # second return: HELD with the claims listed
    assert redraft_directive(fc, draft, 0, ["k2"])[0] is None  # nothing grounded left: HELD
    untraceable = {**fc, "claims": [{**c, "statement": "something else entirely"} for c in fc["claims"]]}
    assert redraft_directive(untraceable, draft, 0, ["k1", "k2"])[0] is None


def test_redraft_params_are_bounded():
    with pytest.raises(ValueError):
        StandardPipelineParams(entry_id="e1", redraft_round=2, redraft_of="x", exclude_item_ids=("k1",))
    with pytest.raises(ValueError):
        StandardPipelineParams(entry_id="e1", redraft_round=1)  # a redraft names what it returns
    with pytest.raises(ValueError):
        ObjectiveRequest(objective="run it", brand_id="b", platform="whatsapp", channel_id="c",
                         calendar_entry_id="e1", standard_pipeline=StandardPipelineParams(entry_id="e1"))


# ---- A41 compliance record -------------------------------------------------------------------------
def _cr(**kw):
    body = "*Risk basics*\n\nA short learning note on risk.\n\n• Risk management means deciding in advance how " \
           "much you can lose.\n\nSave this note and review it before your next session."
    sents = (DraftSentence(text="Risk basics", support=("template:title",)),
             DraftSentence(text="A short learning note on risk.", support=("template:intro",)),
             DraftSentence(text="Risk management means deciding in advance how much you can lose.", support=("k1",)),
             DraftSentence(text="Save this note and review it before your next session.",
                           support=("template:closing",)))
    sha = hashlib.sha256(body.encode()).hexdigest()
    base = dict(payload=body, payload_sha256=sha, sentences=sents, draft_sha256=sha, draft_sentences=sents,
                fact_check={"decision": "PASS_TO_NEXT_OWNER", "asset_sha256": sha, "report_sha256": "f" * 64},
                creative={"checks": {"ok": True}, "concept_sha256": "e" * 64}, adapt_checks={"length_ok": True},
                work_plan_sha256="w" * 64, financial=False, regulated=False, format_limit_chars=1000,
                platform="whatsapp", policy_rules=(), policy_version=2, source_refs={"k1": "brand:guide#1"},
                author_role="A15")
    base.update(kw)
    return compliance_record(_rt("A41", "O41"), ComplianceRecordInput(**base))


def test_compliance_record_holds_for_human():
    r = _cr()
    assert r.status is ResultStatus.NEEDS_REVIEW and r.output.decision == "HOLD_FOR_HUMAN_APPROVAL"
    assert r.output.asset_sha256 == r.output.hash_chain["candidate"] and not r.output.published
    assert "never the creator" in r.output.approver


def test_compliance_blocks_failed_fact_check():
    r = _cr(fact_check={"decision": "RETURN_TO_DRAFT_OWNER", "asset_sha256": "x"})
    assert r.status is ResultStatus.HELD and r.output.decision == "BLOCKED"
    assert {f["rule"] for f in r.output.findings} >= {"w06.fact_check_not_passed", "w06.fact_check_hash_mismatch"}


def test_compliance_blocks_brand_policy():
    r = _cr(policy_rules=({"rule_id": "r1", "rule": "prohibited_phrase", "platform": "all", "value": "learning note"},))
    assert r.output.decision == "BLOCKED" and any(f["rule"] == "brand_policy.r1" for f in r.output.findings)


def test_compliance_refuses_self_review():
    with pytest.raises(PermissionError):
        _cr(author_role="A41")
    with pytest.raises(ValueError):
        _cr(payload_sha256="0" * 64)


def test_compliance_blocks_claim_added_after_fact_check():
    base = _cr().output
    extra = DraftSentence(text="Most accounts double within a month.", support=("k7",))
    body = "*Risk basics*\n\nMost accounts double within a month."
    r = _cr(payload=body, payload_sha256=hashlib.sha256(body.encode()).hexdigest(),
            sentences=(DraftSentence(text="Risk basics", support=("template:title",)), extra))
    assert base.decision == "HOLD_FOR_HUMAN_APPROVAL" and r.output.decision == "BLOCKED"
    assert any(f["rule"] == "w06.claim_added_after_fact_check" for f in r.output.findings)


# ---- summary ---------------------------------------------------------------------------------------
def test_summary_marks_descendants_and_never_fabricates_performance(reg):
    plan = Planner(reg).plan(_obj(), _ctx())
    view = {"execution_id": "x1", "status": "HELD", "spec_workflow_id": "W06", "plan": plan.model_dump(mode="json"),
            "steps": [{"step_id": "s1", "role_id": "A03", "status": "COMPLETED", "output": {}},
                      {"step_id": "s4", "role_id": "A16", "status": "HELD", "warnings": ["claim cl-1 unsupported"],
                       "output": {"decision": "RETURN_TO_DRAFT_OWNER", "critical_unsupported": ["cl-1"],
                                  "claims": [{"claim_id": "cl-1", "statement": "x 70%", "kind": "NUMERIC",
                                              "status": "UNSUPPORTED"}]}}],
            "failure": {"failure_class": "POLICY_HOLD", "step_id": "s4", "message": "claim cl-1 unsupported"},
            "objective": {"standard_pipeline": {"entry_id": "e1", "redraft_round": 1, "redraft_of": "x0",
                                                "exclude_item_ids": ["k2"]}}, "result": None}
    s = pipeline_summary(view)
    st = {x["step_id"]: x for x in s["steps"]}
    assert st["s4"]["status"] == "HELD" and st["s5"]["status"] == st["s7"]["status"] == "NOT_RUN"
    assert "descendant" in st["s6"]["note"] and st["s8"]["status"] == "BLOCKED_BY_POLICY"
    assert st["s9"]["status"] == "NOT_REACHED" and "nothing is fabricated" in st["s9"]["note"]
    assert s["performance_record"] is None and s["learning_ticket"] is None and s["published"] is False
    assert s["returned_claims"][0]["claim_id"] == "cl-1" and s["revision"] == 2 and s["redraft_of"] == "x0"
    from brain_nexus.sandbox import models as m

    assert m.PipelineRunOut.model_validate(s).published is False  # the API response contract accepts it
