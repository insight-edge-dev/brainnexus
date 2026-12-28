"""W06 standard content pipeline on YouTube (Batch 4 lane D): platform-scoped routing, the W08/W09 -> W06 draft
adapter, the creative-profile hold and the WhatsApp regression. No DB, no network, no provider."""

import hashlib
import json

import pytest
from pydantic import ValidationError

from brain_nexus.agents.central_brain import skills as sk
from brain_nexus.agents.central_brain import w06_youtube as yt
from brain_nexus.agents.central_brain.contracts import (
    FailureClass,
    ObjectiveRequest,
    ResultStatus,
    StandardPipelineParams,
    StepDisposition,
)
from brain_nexus.agents.central_brain.engine import StepFailure
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import (
    PLATFORM_SCOPED_VARIANTS,
    Planner,
    PlanningRefused,
    validate_plan,
)
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.standard_pipeline import pipeline_summary, w06_inputs
from brain_nexus.core.contracts import Decision
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests.test_cb_skills import FakeRT
from brain_nexus.tests.test_cb_standard_skills import KNOWLEDGE, _ctx

# Digest of the full WhatsApp W06 plan (minus its random plan_id and the digest over it) produced by the code at
# 7729602, before this change: WhatsApp routing must stay byte-for-byte identical.
# Batch 6 integration (lanes C + F): the only byte changes vs base 7729602 are two rejection texts, verified by a
# field diff of both plans: A15 C020 "'Opening hook' has no sandbox implementation" -> "implementation is declared
# for ['W12'] only, not W06" (lane C), and A29 C040 "declared for ['W14', 'W26']" -> "['W14', 'W15', 'W26']" (lane F).
# Routing, dispositions and every other field are unchanged. Before: False b118477d..., True 44a3668f....
# Batch 8 lane E: only the W06 step 9 rejection text of A38 C103 changed ("has no sandbox implementation" ->
# "implementation is declared for ['W15'] only, not W06"); every selected pair is unchanged (asserted below).
# Batch 9 lane 2: only the W06 step 4 rejection text of A16 C019 changed ("'Source claim ledger' has no sandbox
# implementation" -> "implementation is declared for ['W11'] only, not W06"), verified by a field diff of both plans
# (regulated False/True); every selected pair is unchanged. Before: False 9ac5a314..., True 91f66efd....
# Mission 40 recovery S6A: only the W06 step 5 rejection text of A18 C022 changed ("implementation is declared for
# ['W07', 'W08', 'W09'] only, not W06" -> "... ['W07', 'W08', 'W09', 'W10'] only, not W06": the W10 carousel
# storyboard variant), verified by a field diff of both plans (regulated False/True); every selected pair is
# unchanged (asserted below). Before: False daa14fcd..., True 1c33f08b....
# Mission 41 S7: only three rejection texts changed, verified by a field diff of both plans (regulated False/True,
# formats text and text_post) against base 30128d3: W06 step 6 A28 C027 "declared for ['W08', 'W09']" ->
# "['W08', 'W09', 'W10', 'W11', 'W12']" (the W10/W11/W12 keyword-metadata variants), W06 step 9 A38 C048
# "['W04', 'W16', 'W18', 'W19']" -> "['W04', 'W13', 'W16', 'W17', 'W18', 'W19']" (the W13/W17 metric-definition
# variants) and A38 C103 "['W15']" -> "['W04', 'W15']" (the W04 WhatsApp Channel performance variant). Every selected
# pair and disposition is unchanged (asserted below). Before: False dbeb2485..., True bde2a743....
# Mission 44 (96b29ab, steps start when what they read is done): only ``depends_on`` of four steps changed, from "the step
# before" to the steps each one really reads (step_dependencies), verified by a field diff of the plan of 9a20375 against
# 96b29ab. Every selected pair, disposition and rejection text is unchanged. Before: False f9cd2d4c..., True a728fbe2....
# Mission 46 (registry sentences in own words): only ``registry_sha256`` and, in every step, ``gate`` and the line of
# ``validation`` that repeats it changed, verified by a field diff of plans built with the earlier and the new snapshot; the
# earlier snapshot still gives the digests before. Before: False aea0543a..., True 26fca81a....
WHATSAPP_PLAN_DIGEST = {False: "465c89f59ce556223800a920a5c2ed5b199d31084ac71d5d255ba8d0599b1f9b",
                        True: "1a2ed2d070951951dadc647664ef8e9d10570f3105a5b88bdd5a427fd813900a"}
LONG_KNOWLEDGE = KNOWLEDGE + [
    {"item_id": f"k{i}", "title": f"Part {i}", "source_ref": f"brand:guide#{i}",
     "content": ("A trading plan writes down entry rules, exit rules and the maximum loss per trade before any order "
                 "is placed, and it is reviewed after each week of practice on a demo account so that the rules are "
                 f"followed calmly and consistently (point {i}).")} for i in range(4, 9)]


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), sk.IMPLEMENTATIONS, sk.SANDBOX_EXECUTION_POLICY)


def _obj(platform="youtube", fmt="short_video"):
    return normalize(ObjectiveRequest(
        objective="Topic: risk management basics\n\nRun the standard content pipeline", brand_id="b",
        platform=platform, channel_id="c", format=fmt, standard_pipeline=StandardPipelineParams(entry_id="e1")))


def _digest(plan):
    d = plan.model_dump(mode="json", exclude={"plan_id", "plan_sha256"})
    return hashlib.sha256(json.dumps(d, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _run(reg, ctx, obj):
    """Runs EXECUTE steps in order like the Temporal workflow; a HELD result or a HELD failure stops the run."""
    plan = Planner(reg).plan(obj, ctx)
    prior, results, failure = {}, {}, None
    for s in plan.steps:
        if s.disposition is not StepDisposition.EXECUTE:
            continue
        try:
            raw = w06_inputs(plan, s, ctx, obj, prior, reg.sha256)
        except StepFailure as f:
            failure = f.failure
            break
        impl = reg.implementation(s.role_id, s.capability_id, "W06")
        hr = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(raw))
        prior[s.step_id], results[s.step_id] = hr.output.model_dump(mode="json"), hr
        if hr.status in (ResultStatus.HELD, ResultStatus.FAILED):
            break
    return plan, prior, results, failure


# ---- routing --------------------------------------------------------------------------------------
@pytest.mark.parametrize("fmt", ["text", "text_post"])
@pytest.mark.parametrize("regulated", [False, True])
def test_whatsapp_plan_is_byte_identical(reg, fmt, regulated):
    plan = Planner(reg).plan(_obj("whatsapp", fmt), _ctx(regulated=regulated))
    assert _digest(plan) == WHATSAPP_PLAN_DIGEST[regulated]
    pairs = [(s.role_id, s.capability_id) for s in plan.steps[:7]]
    assert pairs == [("A03", "O03"), ("A14", "C018"), ("A15", "C096"), ("A16", "C038"), ("A18", "C023"),
                     ("A28", "C036"), ("A41", "O41")]
    s3 = {r.capability_id: r.reason for r in plan.steps[2].routing.rejected}
    assert s3["C021"] == "implementation is declared for ['W09'] only, not W06"  # the YouTube variant is invisible
    assert s3["C058"] == "platform 'YouTube' does not match whatsapp"
    s6 = {r.capability_id: r.reason for r in plan.steps[5].routing.rejected}
    assert s6["C027"] == "implementation is declared for ['W08', 'W09', 'W10', 'W11', 'W12'] only, not W06"  # M41 S7


@pytest.mark.parametrize("fmt,script", [("short_video", "C021"), ("long_video", "C058")])
def test_youtube_plan_selects_the_youtube_pairs(reg, fmt, script):
    plan = Planner(reg).plan(_obj("youtube", fmt), _ctx("youtube"))
    assert plan.workflow_id == "W06" and validate_plan(plan, reg).valid
    ex = StepDisposition.EXECUTE
    assert [(s.role_id, s.capability_id, s.disposition) for s in plan.steps[:7]] == [
        ("A03", "O03", ex), ("A14", "C018", ex), ("A15", script, ex), ("A16", "C038", ex), ("A18", "C023", ex),
        ("A28", "C027", ex), ("A41", "O41", ex)]
    assert plan.steps[7].disposition is StepDisposition.BLOCKED_BY_POLICY and plan.steps[7].capability_id is None
    assert [s.disposition for s in plan.steps[8:]] == [StepDisposition.NOT_REACHED] * 2
    s3 = {r.capability_id: r.reason for r in plan.steps[2].routing.rejected}
    assert "does not match youtube" in s3["C096"]  # WhatsApp drafting never runs on YouTube
    s6 = {r.capability_id: r.reason for r in plan.steps[5].routing.rejected}
    assert s6["C036"] == "step 6 output is produced by C027 (step pin)"
    assert plan.spend["real_spend_cap"] == 0 and plan.approval.required


@pytest.mark.parametrize("fmt", ["text", "static_post", "carousel", "text_post"])
def test_unsupported_youtube_format_is_held_not_improvised(reg, fmt):
    with pytest.raises(PlanningRefused) as e:
        Planner(reg).plan(_obj("youtube", fmt), _ctx("youtube"))
    assert e.value.decision is Decision.HOLD and e.value.code == "NO_EXECUTABLE_AGENT" and "step 3" in e.value.message


def test_unsupported_platform_is_refused(reg):
    for platform in ("telegram", "instagram"):  # refused before any plan exists (W06 runs on whatsapp/youtube)
        with pytest.raises(ValidationError, match="calendar entry's own channel platform"):
            _obj(platform, "text_post")


def test_youtube_variants_reuse_handlers_and_add_no_pair(reg):
    v = {(i.role_id, i.capability_id): i for i in yt.w06_youtube_variants(sk.IMPLEMENTATIONS)}
    assert set(v) == {("A15", "C021"), ("A15", "C058"), ("A28", "C027")}
    for role, cap, wf in yt.REUSED_YOUTUBE:
        assert reg.implementation(role, cap, "W06").handler is reg.implementation(role, cap, wf).handler
        assert PLATFORM_SCOPED_VARIANTS[(role, cap, "W06")] == frozenset({"youtube"})
    others = {(i.role_id, i.capability_id) for i in sk.IMPLEMENTATIONS if "W06" not in i.workflows}
    assert set(v) <= others and all(reg.executable_pair(*k) for k in v)  # variants of already-executable pairs
    before = CentralRegistry(pinned_snapshot(), [i for i in sk.IMPLEMENTATIONS
                                                if not ("W06" in i.workflows and (i.role_id, i.capability_id) in v)],
                             sk.SANDBOX_EXECUTION_POLICY)
    assert before.counts() == reg.counts()  # executable agent and capability counts are unchanged


# ---- adapter --------------------------------------------------------------------------------------
def test_script_adapter_builds_the_w06_draft_contract(reg):
    plan, out, res, _ = _run(reg, _ctx("youtube"), _obj())
    d = yt.script_as_draft(out["s3"], "C021")
    assert d.body.startswith(f"*{out['s3']['title']}*") and all(b["text"] in d.body for b in out["s3"]["beats"])
    assert [s.model_dump(mode="json") for s in d.sentences] == out["s3"]["sentences"]  # nothing added or reworded
    with pytest.raises(ValidationError):
        yt.script_as_draft({"title": "x", "beats": [], "sentences": []}, "C021")  # never fills gaps


# ---- the hold at the creative step ---------------------------------------------------------------
def test_w06_youtube_chain_holds_at_creative_profile(reg):
    plan, out, res, failure = _run(reg, _ctx("youtube"), _obj("youtube", "short_video"))
    assert list(res) == ["s1", "s2", "s3", "s4"], {k: (r.status, r.warnings) for k, r in res.items()}
    assert out["s4"]["decision"] == "PASS_TO_NEXT_OWNER"  # the fact-check read the adapted script body
    assert out["s4"]["asset_sha256"] == hashlib.sha256(yt.script_as_draft(out["s3"], "C021").body.encode()).hexdigest()
    assert failure is not None and failure.step_id == "s5" and failure.failure_class is FailureClass.MISSING_CONTEXT
    assert failure.message.startswith(yt.CREATIVE_PROFILE_PENDING) and not failure.retryable
    assert "s5" not in res and "s6" not in res and "s7" not in res  # nothing after the creative step runs


def test_w06_long_video_script_is_fact_checked_and_returned(reg):
    """Batch 5 lane E: the W08 template overview sentence ("We cover N parts ...") is verified against the generated
    script structure (``verification: "STRUCTURE"``), so the fact-check passes and the long-form run reaches the
    creative step and holds at CREATIVE_PROFILE_PENDING like the Short. (Name kept for history; before batch 5 the
    run held at step 4.)"""
    plan, out, res, failure = _run(reg, _ctx("youtube", knowledge=LONG_KNOWLEDGE), _obj("youtube", "long_video"))
    assert list(res) == ["s1", "s2", "s3", "s4"], {k: (r.status, r.warnings) for k, r in res.items()}
    assert res["s3"].status is ResultStatus.DRAFT and len(out["s3"]["chapters"]) >= 3
    fc = out["s4"]
    assert fc["decision"] == "PASS_TO_NEXT_OWNER", fc
    ov = [c for c in fc["claims"] if c["support"] == ["template:overview"]]
    parts = sum(1 for b in out["s3"]["beats"] if b["kind"] == "point")
    assert ov and all(c["status"] == "STRUCTURE_VERIFIED" and c["verification"] == "STRUCTURE"
                      and c["structure_value"] == parts for c in ov)
    assert failure is not None and failure.step_id == "s5" and failure.message.startswith(yt.CREATIVE_PROFILE_PENDING)


def test_structure_template_sentences_verified_both_ways():
    """A structural template sentence passes only when the structure agrees; a financial or factual numeric claim is
    never exempt, even when it cites only a template."""
    import hashlib as _h

    from brain_nexus.agents.central_brain import skills_factcheck as fcmod

    class RT:
        def use_tool(self, name):
            pass

    def check(body, sentences, structure, financial=False):
        inp = fcmod.FactCheckInput(payload=body, payload_sha256=_h.sha256(body.encode()).hexdigest(),
                                   sentences=sentences, knowledge=(), author_role="A15", financial=financial,
                                   structure=structure)
        return fcmod.content_factual_qa(RT(), inp).output

    ov = "We cover 3 parts, with chapters to jump between them."
    sent = ({"text": ov, "support": ["template:overview"]},)
    ok = check(ov, sent, {"parts": 3, "chapters": 4})
    assert ok.decision == "PASS_TO_NEXT_OWNER" and ok.claims[0]["verification"] == "STRUCTURE"
    bad = check(ov, sent, {"parts": 2, "chapters": 4})
    assert bad.decision == "RETURN_TO_DRAFT_OWNER" and bad.claims[0]["status"] == "STRUCTURE_MISMATCH"
    assert bad.critical_unsupported == (bad.claims[0]["claim_id"],)
    assert check(ov, sent, None).decision == "RETURN_TO_DRAFT_OWNER"  # no structure manifest: not verifiable
    fin = "Index funds returned 12% last year."
    f = check(fin, ({"text": fin, "support": ["template:overview"]},), {"parts": 12}, financial=True)
    assert f.decision == "RETURN_TO_DRAFT_OWNER" and "verification" not in f.claims[0]  # never exempt


def test_synthetic_or_unapproved_profile_never_satisfies_the_gate():
    base = dict(profile_id="p", platform="youtube", format="short_video", version=1, width=1080, height=1920,
                aspect="9:16", safe_zone={"top_px": 1}, brand_palette={"primary": "#000000"}, typeface="x",
                typeface_license="y", permitted_rights=("brand-owned",), approval_id="a", approved_by_human=True)
    assert yt.APPROVED_YOUTUBE_CREATIVE_PROFILES == {}  # no approved profile is invented
    with pytest.raises(yt.CreativeProfilePending) as e:
        yt.creative_profile_gate("short_video", {"short_video": yt.YouTubeCreativeProfile(**base, synthetic=True)})
    assert not e.value.approved_present
    with pytest.raises(ValidationError):
        yt.YouTubeCreativeProfile(**{**base, "approved_by_human": False}, synthetic=False)
    with pytest.raises(yt.CreativeProfilePending):
        yt.creative_profile_gate("long_video", {"short_video": yt.YouTubeCreativeProfile(**base, synthetic=False)})


def test_metadata_candidate_never_invents_media_assets(reg):
    """Step 6 is unreachable while step 5 holds; its adapter still refuses to fabricate W08/W09 media hashes."""
    plan, out, _, _ = _run(reg, _ctx("youtube"), _obj())
    s6 = next(s for s in plan.steps if s.workflow_step_index == 6)
    raw = w06_inputs(plan, s6, _ctx("youtube"), _obj(), out, reg.sha256)
    impl = reg.implementation("A28", "C027", "W06")
    hr = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(raw))
    assert set(raw["assets"].values()) == {""} and hr.output.checks["assets_complete"] is False
    assert hr.status is ResultStatus.HELD


def test_summary_marks_the_creative_hold_and_never_publishes(reg):
    plan, out, res, failure = _run(reg, _ctx("youtube"), _obj())
    view = {"execution_id": "x", "status": "HELD", "plan": plan.model_dump(mode="json"),
            "steps": [{"step_id": k, "role_id": next(s.role_id for s in plan.steps if s.step_id == k),
                       "status": r.status.value, "output": out[k], "warnings": list(r.warnings)}
                      for k, r in res.items()],
            "failure": failure.model_dump(mode="json"), "objective": {"standard_pipeline": {"entry_id": "e1"}},
            "result": None, "approval_id": None}
    s = pipeline_summary(view)
    st = {x["index"]: x for x in s["steps"]}
    assert st[5]["status"] == "HELD" and st[5]["note"].startswith(yt.CREATIVE_PROFILE_PENDING)
    assert st[6]["status"] == st[7]["status"] == "NOT_RUN" and "descendant of the hold at s5" in st[6]["note"]
    assert st[8]["status"] == "BLOCKED_BY_POLICY" and s["published"] is False and s["approval_id"] is None
    assert s["held_at_step"] == "s5"


def test_financial_short_passes_fact_check_and_keeps_the_disclosure_for_the_candidate(reg, monkeypatch):
    """The finance disclosure beat is policy text, not a claim: it stays out of the fact-checked draft (as in the
    WhatsApp W06 draft) and the candidate adds the disclaimer, which the compliance record verifies."""
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
    from brain_nexus.tests import test_cb_standard_skills as st

    monkeypatch.setitem(st.ENTRY, "financial", True)
    plan, out, res, failure = _run(reg, _ctx("youtube"), _obj())
    assert any(b["kind"] == "disclosure" for b in out["s3"]["beats"])  # the W09 script carries the disclosure
    d = yt.script_as_draft(out["s3"], "C021")
    assert FINANCE_DISCLAIMER not in d.body and all(FINANCE_DISCLAIMER != s.text for s in d.sentences)
    assert any(b.kind == "disclosure" for b in d.beats)
    assert out["s4"]["decision"] == "PASS_TO_NEXT_OWNER" and out["s4"]["fabricated_references"] == []
    assert failure is not None and failure.step_id == "s5"
    s6 = next(s for s in plan.steps if s.workflow_step_index == 6)
    raw = w06_inputs(plan, s6, _ctx("youtube"), _obj(), out, reg.sha256)
    impl = reg.implementation("A28", "C027", "W06")
    hr = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(raw))
    assert raw["financial"] is True and FINANCE_DISCLAIMER in hr.output.payload
