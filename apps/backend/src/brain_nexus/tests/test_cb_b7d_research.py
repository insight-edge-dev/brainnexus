"""Batch 7 lane D: A08 C009 unanswered-question mining (W03 step 3 format variant of C008) with the published-content
index interface. Pure tests (no DB, no network, no model)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain import planner as pl
from brain_nexus.agents.central_brain import research_pipeline as rp
from brain_nexus.agents.central_brain import service as svc
from brain_nexus.agents.central_brain import skills_b7d_research as b7
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests.test_cb_research_skills import SELF, TWO, FakeBrain, FakeRT, _ctx, _req, _row, aud, ev, sig

T, B = _row(_req("W03", sources=TWO))["tenant_id"], _row(_req("W03", sources=TWO))["brand_id"]
Q1, Q2 = "How do index funds work?", "What is an expense ratio?"


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _audience():
    return [aud("q1", "v", segment=Q1, attributes=["question"], cohort_size=120),
            aud("q2", "v", segment=Q2, attributes=["question"], cohort_size=80),
            aud("seg", "v"),  # an ordinary audience segment: untouched
            aud("q3", "v", segment="Which fund is best?", attributes=["question"], cohort_size=3)]  # below cohort


def _req3(audience=None):
    r = _req("W03", sources=TWO, signals=[sig("v", evidence=[ev("n1", "s-news")])],
             audience=audience if audience is not None else _audience())
    return r.model_copy(update={"format": b7.FORMAT})


def _entry(cid, questions, tenant=None, brand=None, synthetic=True):
    return b7.PublishedEntry(content_id=cid, tenant_id=tenant or T, brand_id=brand or B, title=f"Post {cid}",
                             answers_questions=tuple(questions), synthetic=synthetic)


def _chain(reg, req, index):
    ctx = _ctx(req)
    plan = Planner(reg).plan(normalize(req), ctx)
    assert validate_plan(plan, reg).valid, validate_plan(plan, reg).errors
    prior: dict = {}
    for s in plan.steps:
        impl = reg.implementation(s.role_id, s.capability_id, plan.workflow_id)
        inputs = rp.step_inputs(plan, s, ctx, prior, SELF)
        if s.capability_id == "C009":  # what the service block adds (tested below through the real wrapper)
            inputs = {**inputs, "published_index": index.snapshot(T, B).model_dump(mode="json")}
        rt = FakeRT(impl.tools)
        res = impl.handler(rt, impl.input_model.model_validate(inputs))
        assert set(rt.used) <= set(s.allowed_tools)
        prior[s.step_id] = impl.output_model.model_validate(res.output.model_dump(mode="json")).model_dump(mode="json")
    return plan, prior


def _clusters(out):
    return {a["audience_id"]: a["question_cluster"] for a in out["accepted"] if "question_cluster" in a}


def test_c009_marks_answered_unanswered_and_unknown_without_index(reg):
    idx = b7.SyntheticPublishedIndex([_entry("p1", ["how do INDEX funds work"]),
                                      _entry("other", [Q2], brand="brand-other")])
    _, prior = _chain(reg, _req3(), idx)
    cl = _clusters(prior["s3"])
    assert cl["q1"]["status"] == "ANSWERED" and cl["q1"]["matched_content_ids"] == ["p1"]
    assert cl["q2"]["status"] == "UNANSWERED"  # only the other brand answered it: never visible here
    assert cl["q1"]["index_synthetic"] is True and cl["q1"]["index_coverage"] == "SYNTHETIC_FIXTURE"
    assert "seg" not in cl and "q3" not in cl  # plain segment untouched; tiny cohort rejected by the C008 rule
    _, prior2 = _chain(reg, _req3(), b7.NoPublishedIndex())
    assert {c["status"] for c in _clusters(prior2["s3"]).values()} == {"UNKNOWN_NO_INDEX"}  # never "unanswered"
    with pytest.raises(ValueError):
        b7.SyntheticPublishedIndex([_entry("real", [Q1], synthetic=False)])


def test_c009_keeps_c008_gates_and_refuses_other_scope(reg):
    impl = reg.implementation("A08", "C009", "W03")
    plan, prior = _chain(reg, _req3(), b7.NoPublishedIndex())
    s3 = next(s for s in plan.steps if s.workflow_step_index == 3)
    base = rp.step_inputs(plan, s3, _ctx(_req3()), prior, SELF)
    rejected = {r["audience_id"] for r in prior["s3"]["rejected"]}
    assert "q3" in rejected and prior["s3"]["individual_profiles"] == 0
    for snap in (b7.SyntheticPublishedIndex([_entry("p", [Q1])]).snapshot(T, "brand-other"),
                 b7.PublishedIndexSnapshot(tenant_id=T, brand_id=B, coverage="SYNTHETIC_FIXTURE", synthetic=True,
                                           source_label="x", entries=(_entry("p", [Q1], brand="brand-other"),))):
        with pytest.raises(PermissionError):
            impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(
                {**base, "published_index": snap.model_dump(mode="json")}))
    unlabeled = b7.PublishedIndexSnapshot(tenant_id=T, brand_id=B, coverage="SYNTHETIC_FIXTURE", synthetic=False,
                                          source_label="x")
    with pytest.raises(ValueError):
        impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(
            {**base, "published_index": unlabeled.model_dump(mode="json")}))
    hr = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(
        {**base, "published_index": b7.NoPublishedIndex().snapshot(T, B).model_dump(mode="json")}))
    assert hr.status is ResultStatus.COMPLETED and any("UNKNOWN_NO_INDEX" in w for w in hr.warnings)


def test_c009_w03_chain_and_routing(reg):
    plan, prior = _chain(reg, _req3(), b7.SyntheticPublishedIndex([_entry("p1", [Q1])]))
    assert [s.capability_id for s in plan.steps] == ["C002", "C047", "C009", "C015", "O03"]
    st, fields, detail = rp.finalize_research(FakeBrain(), _row(_req3()), plan, prior)
    assert st == "AWAITING_APPROVAL" and fields["result"]["published"] is False
    assert _clusters(fields["result"]["audience"])["q1"]["status"] == "ANSWERED"
    # the default W03 plan (any other format) keeps C008 at step 3
    default = Planner(reg).plan(normalize(_req("W03", sources=TWO)), _ctx(_req("W03", sources=TWO)))
    assert default.steps[2].capability_id == "C008" and pl.STEP_CAPABILITY[("W03", 3)] == "C008"
    assert pl.platform_pin("W03", 3, "research", b7.FORMAT) == "C009"
    assert reg.declared_workflows("A08", "C009") == ("W03",) and reg.executable_pair("A08", "C009")
    # the service wrapper adds the brand's index snapshot only for C009 (default index: coverage NONE)
    ctx = _ctx(_req3())
    fake = SimpleNamespace(published_index=b7.NoPublishedIndex())
    s3 = next(s for s in plan.steps if s.workflow_step_index == 3)
    got = svc.CentralBrain.build_inputs(fake, plan, s3.step_id, ctx, normalize(_req3()), prior, SELF)
    assert got["published_index"]["coverage"] == "NONE" and got["published_index"]["brand_id"] == ctx.scope.brand_id
    s4 = next(s for s in plan.steps if s.workflow_step_index == 4)
    assert "published_index" not in svc.CentralBrain.build_inputs(fake, plan, s4.step_id, ctx, normalize(_req3()),
                                                                  prior, SELF)
    assert isinstance(svc.CentralBrain.published_index, b7.NoPublishedIndex)
