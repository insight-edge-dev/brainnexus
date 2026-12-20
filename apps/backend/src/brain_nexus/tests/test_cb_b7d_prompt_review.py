"""Batch 7 lane D: Prompt Intelligence supporting reviews (A49 O49, A56..A60 O56..O60) of a W21 step-2 challenger,
the supporting runner and the default-OFF routing proposal. Pure tests (no DB, no network, no model)."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import prompt_pipeline as pp
from brain_nexus.agents.central_brain import skills_b7d_prompt_review as pr
from brain_nexus.agents.central_brain import skills_prompt as sp
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ResultStatus,
    Trust,
)
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.agents.central_brain.skills_b7d_routing import run_supporting, supporting_runs
from brain_nexus.config import routing_proposals as rp
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests.test_cb_prompt_skills import CHANGES, DEFECTS, GOOD_CASES, _candidate, _research

ON = {rp.ENV_VAR: "RP-W21-DOMAIN-PROMPT-REVIEW"}


class FakeRT:
    def __init__(self, tools):
        self.tools, self.used = set(tools), []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        raise AssertionError("no provider use expected")


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _chain(reg, role="A14", cap="C018", changes=CHANGES):
    d = _research(reg, role, cap, changes=changes).output
    return _candidate(d, role, cap).output


def _inp(reg, cand, role="A14", cap="C018"):
    return pr.DomainReviewInput(candidate=cand, baseline=sp.registered_prompt(pinned_snapshot(), role, cap),
                                target=sp.TargetBinding(**pp.target_binding(reg, role, cap)))


def _review(role, inp):
    impl = next(i for i in pr.B7D_PROMPT_REVIEW_IMPLEMENTATIONS if i.role_id == role)
    rt = FakeRT(impl.tools)
    return impl.handler(rt, inp), rt


def test_architecture_review_flags_regression_and_incompatibility(reg):
    cand = _chain(reg)
    hr, rt = _review("A49", _inp(reg, cand))
    out = hr.output
    assert rt.used == ["change review"] and out.review_kind == "architecture" and out.domain_roles == ("*",)
    assert {c.criterion: c.status for c in out.criteria} == {
        "role_scope": "KEPT", "input_output": "KEPT", "guardrails": "KEPT", "evidence": "KEPT", "escalation": "KEPT"}
    assert all(out.compatibility.values()) and out.recommendation == "NO_FINDINGS"
    assert hr.status is ResultStatus.COMPLETED and out.approves is False and out.activation == "NONE"
    assert out.synthetic is True and len(out.review_sha256) == 64
    # a challenger that drops the evidence/structured output contract regresses; a widened authority is incompatible
    bad = cand.model_copy(update={"sections": {**cand.sections, "output_format": "Return a short answer.",
                                               "authority": "L3 publish directly"}})
    hr2, _ = _review("A49", _inp(reg, bad))
    st = {c.criterion: c.status for c in hr2.output.criteria}
    assert st["input_output"] == "REGRESSED" and st["evidence"] == "KEPT"  # the policy still asks for evidence
    assert hr2.output.compatibility["authority_unchanged"] is False
    assert hr2.status is ResultStatus.NEEDS_REVIEW and hr2.output.recommendation == "REVIEW_REQUIRED"
    assert hr2.output.approves is False and any("input/output" in p for p in hr2.output.evaluation_proposal)


def test_domain_reviews_follow_rc4_dependencies(reg):
    snap = {a["id"]: a for a in pinned_snapshot()["agents"]}
    doms = pr.specialist_domains()
    for r in ("A56", "A57", "A58", "A59", "A60"):  # RC4 agents[].dependencies minus Prompt Intelligence
        assert doms[r] == {d for d in snap[r]["dependencies"] if snap[d]["department"] != "Prompt Intelligence"}
        assert r in {a for a in snap if snap[a]["department"] == "Prompt Intelligence"}
    assert pr.reviewers_for("A14") == ["A49", "A56"]  # editorial
    assert pr.reviewers_for("A28") == ["A49", "A57"]  # distribution
    assert pr.reviewers_for("A36") == ["A49", "A58", "A59"]  # in both A58 and A59 dependency lists
    assert pr.reviewers_for("A52") == []  # the prompt roles are reviewers, never reviewed here
    hr, _ = _review("A56", _inp(reg, _chain(reg)))
    st = {c.criterion: c.status for c in hr.output.criteria}
    # the challenger adds "claim reference" (CHANGES); the baseline lacks it: ADDED, never invented
    assert st["claim_ids"] == "ADDED" and st["brief"] == "KEPT" and st["rights"] == "KEPT"
    assert st["native_specs"] == "MISSING"  # "native" is in neither the incumbent nor the challenger
    assert hr.status is ResultStatus.COMPLETED and hr.output.recommendation == "PROPOSE_IMPROVEMENT"
    assert "add a A14/C018 evaluation fixture for: supports native specs" in hr.output.evaluation_proposal
    # every specialist is mapped to W21 in the pinned registry and declared for W21 only
    for r, c in pr.SPECIALISTS.items():
        assert reg.is_mapped(r, c, "W21") and reg.declared_workflows(r, c) == ("W21",) and reg.executable_pair(r, c)


def test_prohibited_direction_needs_review_but_negated_guardrail_does_not(reg):
    cand = _chain(reg, "A28", "C027") if "C027" in reg.agents["A28"].owned_capabilities else None
    assert cand is not None
    spam = cand.model_copy(update={"sections": {**cand.sections, "task_guidance": cand.sections["task_guidance"]
                                                + "\nRepeat the target keywords in every line."}})
    hr, _ = _review("A57", _inp(reg, spam, "A28", "C027"))
    assert [p.finding for p in hr.output.prohibited] == ["keyword_stuffing"]
    assert hr.status is ResultStatus.NEEDS_REVIEW and hr.output.recommendation == "REVIEW_REQUIRED"
    guard = cand.model_copy(update={"sections": {**cand.sections, "task_guidance": cand.sections["task_guidance"]
                                                 + "\nNever repeat the target keywords to stuff a title."}})
    hr2, _ = _review("A57", _inp(reg, guard, "A28", "C027"))
    assert hr2.output.prohibited == () and hr2.status is ResultStatus.COMPLETED


def test_out_of_domain_target_is_refused(reg):
    cand = _chain(reg)  # A14 target: editorial, not compliance/ops
    with pytest.raises(PermissionError, match="out of domain"):
        _review("A60", _inp(reg, cand))
    other = sp.registered_prompt(pinned_snapshot(), "A14", "C018").model_copy(update={"version_id": "x"})
    with pytest.raises(ValueError, match="versions differ"):
        _review("A56", pr.DomainReviewInput(candidate=cand, baseline=other,
                                            target=sp.TargetBinding(**pp.target_binding(reg, "A14", "C018"))))
    # the runner reports a refusal instead of raising, and denies unmapped workflows exactly
    inputs = _inp(reg, cand).model_dump(mode="json")
    assert run_supporting(reg, "A60", "O60", "W21", inputs)["status"] == "HELD"
    assert run_supporting(reg, "A56", "O56", "W08", inputs)["status"] == "DENIED"  # mapped but not declared
    assert run_supporting(reg, "A49", "O49", "W08", inputs)["policy_id"] == "registry.unmapped"
    ok = run_supporting(reg, "A56", "O56", "W21", inputs)
    assert ok["status"] == "COMPLETED" and ok["evidence"]["synthetic"] is True and ok["tools_used"] == ["sandbox harness"]


def _ctx(reg, role="A14", cap="C018"):
    items = tuple(ContextItem(key=k, source="test", status=ContextStatus.AVAILABLE, trust=Trust.TRUSTED, value=v) for k, v in (
        ("prompt_target", pp.target_binding(reg, role, cap)),
        ("prompt_incumbent", sp.registered_prompt(pinned_snapshot(), role, cap).model_dump(mode="json"))))
    return ExecutionContext(context_version="0" * 64, scope=Scope(tenant_id="t1", brand_id="b1", property_id=None), actor_id="user:x",
                            items=items, missing=(), policies=())


def test_routing_proposal_is_default_off_and_runs_only_after_w21_step_2(reg):
    cand = _chain(reg).model_dump(mode="json")
    assert rp.enabled_proposals({}) == frozenset() and rp.enabled_proposals({rp.ENV_VAR: "RP-UNKNOWN"}) == frozenset()
    assert supporting_runs(reg, "W21", 2, _ctx(reg), "COMPLETED", cand, env={}) == []
    runs = supporting_runs(reg, "W21", 2, _ctx(reg), "COMPLETED", cand, env=ON)
    assert [r["role_id"] for _, r in runs] == ["A49", "A56"] and all(r["status"] == "COMPLETED" for _, r in runs)
    assert all(p.status == "PROPOSED" for p, _ in runs)
    assert supporting_runs(reg, "W21", 3, _ctx(reg), "COMPLETED", cand, env=ON) == []
    assert supporting_runs(reg, "W21", 2, _ctx(reg), "HELD", cand, env=ON) == []  # rejected challenger
    # with every specialist killed by the role switch, the runner denies (the kill switch is honoured)
    off = CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY,
                          disabled_roles=frozenset({"A49", "A56"}))
    assert {r["status"] for _, r in supporting_runs(off, "W21", 2, _ctx(off), "COMPLETED", cand, env=ON)} == {"DENIED"}


def test_defects_and_cases_unchanged():  # guard: this module reuses the W21 fixtures without modifying them
    assert len(GOOD_CASES) == 7 and DEFECTS[0].defect_id == "D1"
