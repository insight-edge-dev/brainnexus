"""Final mission fm-1: supporting-role capabilities A07 C010, A30 C055, A31 C061/C095 and their PROPOSED, opt-in
routing proposals. Pure tests (no DB, no network, no model)."""

from __future__ import annotations

import socket
from datetime import date

import pytest

from brain_nexus.agents.central_brain import skills_fm1_supporting as fm
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ResultStatus,
    Trust,
)
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.agents.central_brain.skills_b7d_routing import supporting_runs
from brain_nexus.config import routing_proposals as rp
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

FM1 = ("RP-W05-COMPETITOR-REFERENCES", "RP-W02-COMPETITOR-REFERENCES", "RP-W14-TITLE-PACKAGING",
       "RP-W12-CHANNEL-PROMISE", "RP-W15-CHANNEL-PROFILE")
ON = {rp.ENV_VAR: ",".join(FM1)}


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


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network access attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)


def _impl(role, cap):
    return next(i for i in fm.FM1_SUPPORTING_IMPLEMENTATIONS if (i.role_id, i.capability_id) == (role, cap))


def _run(role, cap, inp):
    impl = _impl(role, cap)
    rt = FakeRT(impl.tools)
    return impl.handler(rt, impl.input_model.model_validate(inp)), rt


def _ref(rid, **kw):
    base = {"reference_id": rid, "source_ref": f"https://example.org/{rid}", "access_scope": "public",
            "rights_status": "permitted", "observed_on": "2026-11-01", "platform": "youtube",
            "topics": ["index fund basics"], "formats": ["explainer"],
            "audience_questions": ["what is an index fund basics guide"]}
    return {**base, **kw}


def test_c010_unavailable_without_permitted_references():
    hr, rt = _run("A07", "C010", {"workflow_id": "W05", "as_of": "2026-12-21", "topics": ["index funds"],
                                  "references": None, "owned_inventory": []})
    assert hr.status is ResultStatus.HELD and rt.used == ["coverage classifier"]
    o = hr.output
    assert o.availability == "UNAVAILABLE" and o.gap_hypotheses == () and o.coverage_map == ()
    assert o.manual_observation_request["workflow"] == "W04"
    assert all(m.status == "UNAVAILABLE" for m in o.metrics) and o.applied is False and o.synthetic is True


@pytest.mark.parametrize("references", [None, [{}]])
def test_c010_says_how_many_sources_wait_for_the_answer_about_ai(references):
    refs = references and [_ref("r1")]
    ask = {"workflow_id": "W05", "as_of": "2026-12-21", "topics": ["index fund basics"], "references": refs, "owned_inventory": []}
    said = [f.detail for f in _run("A07", "C010", {**ask, "waiting_sources": 3})[0].output.findings if f.code == "SOURCES_WAIT_FOR_ANSWER"]
    assert len(said) == 1 and said[0].startswith("3 sources of market research are left out") and "Knowledge Sources" in said[0]
    assert not [f for f in _run("A07", "C010", ask)[0].output.findings if f.code == "SOURCES_WAIT_FOR_ANSWER"]


def test_c010_coverage_gaps_tied_to_evidence():
    refs = [_ref("r1", reported_metrics={"views": 10_000}), _ref("r2", rights_status="unclear"),
            _ref("r3", access_scope="private"), _ref("r4", excerpt_chars=5000),
            _ref("r5", topics=["emergency fund"], observed_on="2024-01-01"),
            _ref("r6", topics=["crypto meme coins"])]  # outside the run's topics
    hr, _ = _run("A07", "C010", {"workflow_id": "W05", "as_of": date(2026, 12, 21), "topics": [
        "index fund basics", "emergency fund planning"], "references": refs,
        "owned_inventory": ["Emergency fund: how much to keep"]})
    o = hr.output
    assert hr.status is ResultStatus.NEEDS_REVIEW and o.availability == "AVAILABLE"
    assert {e.reference_id for e in o.excluded} == {"r2", "r3", "r4"}
    assert o.stale_reference_ids == ("r5",)
    cov = {r.topic: r.owned_coverage for r in o.coverage_map}
    assert cov == {"index fund basics": "GAP", "emergency fund": "COVERED"}
    (gap,) = o.gap_hypotheses
    assert gap.evidence_reference_ids == ("r1",) and gap.source_refs == ("https://example.org/r1",)
    assert "not a reproduction" in gap.proposed_original_angle and gap.originality_review == "REQUIRED"
    assert any(f.code == "METRICS_IGNORED" for f in o.findings)
    assert "10000" not in o.model_dump_json() and "views" not in o.model_dump_json()
    # no inventory: coverage is never claimed as a gap
    hr2, _ = _run("A07", "C010", {"workflow_id": "W02", "as_of": "2026-12-21", "topics": ["index fund basics"],
                                  "references": [_ref("r1")], "owned_inventory": None})
    assert [r.owned_coverage for r in hr2.output.coverage_map] == ["UNKNOWN_NO_INVENTORY"]
    assert hr2.output.gap_hypotheses == ()


def test_c055_title_variants_validated():
    hr, rt = _run("A30", "C055", {"workflow_id": "W14", "platform": "youtube", "topic": "index funds for beginners",
                                  "candidate_phrases": ["low cost diversification"],
                                  "candidate_titles": ["URGENT: GUARANTEED RETURNS from index funds",
                                                       "Index funds index funds index funds",
                                                       "Index funds for beginners and crypto moonshots"]})
    assert rt.used == ["metadata experiments"]
    by = {v.title: v for v in hr.output.variants}
    assert by["URGENT: GUARANTEED RETURNS from index funds"].status == "REFUSED"
    assert "fake urgency" in by["URGENT: GUARANTEED RETURNS from index funds"].reasons
    assert "misleading outcome promise" in by["URGENT: GUARANTEED RETURNS from index funds"].reasons
    assert "keyword stuffing (a term repeated 3+ times)" in by["Index funds index funds index funds"].reasons
    assert set(by["Index funds for beginners and crypto moonshots"].ungrounded_terms) == {"crypto", "moonshots"}
    proposed = [v for v in hr.output.variants if v.status == "PROPOSED"]
    assert len(proposed) >= 2 and hr.output.experiment_ready and hr.status is ResultStatus.NEEDS_REVIEW
    assert all(v.length <= fm.YOUTUBE_TITLE_MAX for v in proposed)
    assert {m.name for m in hr.output.metrics} == {"impression CTR", "query discovery"}
    assert all(m.status == "UNAVAILABLE" for m in hr.output.metrics) and hr.output.applied is False


def test_c061_c095_promise_fail_closed():
    hr, _ = _run("A31", "C095", {"workflow_id": "W12", "platform": "whatsapp", "brand_guidelines": None,
                                 "content_titles": [], "candidate_copy": ["Join now to win a free gift!"]})
    codes = {f.code for f in hr.output.findings}
    assert hr.status is ResultStatus.HELD and {"BRAND_IDENTITY_UNAVAILABLE", "INCENTIVISED_FOLLOW",
                                               "CADENCE_UNAVAILABLE"} <= codes
    assert hr.output.value_proposition is None and hr.output.schedule_promise_status == "UNAVAILABLE"
    assert hr.output.eligibility == "UNKNOWN" and hr.output.eligible_links == ()
    good = ["Plain-language daily updates that help you understand personal finance. Published by Example Media."]
    hr2, _ = _run("A31", "C061", {"workflow_id": "W15", "platform": "youtube", "brand_guidelines": good,
                                  "content_titles": ["Budgeting basics part 1", "Budgeting basics part 2",
                                                     "Tax filing explained"]})
    o = hr2.output
    assert hr2.status is ResultStatus.NEEDS_REVIEW and o.value_proposition_status == "PROPOSED"
    assert o.ownership_disclosure == "PRESENT" and o.capability_id == "C061"
    assert o.series_candidates and o.series_candidates[0].theme in {"budgeting", "basics"}
    assert all(m.status == "UNAVAILABLE" for m in o.metrics) and o.applied is False and o.approves is False
    hr3, _ = _run("A31", "C095", {"workflow_id": "W15", "platform": "whatsapp",
                                  "brand_guidelines": ["Useful weekly tips."], "approved_cadence": None})
    assert hr3.output.ownership_disclosure == "MISSING" and hr3.output.series_candidates == ()


def _ctx(platforms, objective_topic="index funds for beginners", guidelines=None, history=()):
    chan = ({"channel_id": "ch1", "platform": platforms[0], "planning_scope": True, "live_enabled": False}
            if len(platforms) == 1 else {"channels": [{"channel_id": f"c{i}", "platform": p, "label": p,
                                                       "live_enabled": False} for i, p in enumerate(platforms)]})
    items = [ContextItem(key="channel", status=ContextStatus.AVAILABLE, value=chan, source="test", trust=Trust.SYSTEM),
             ContextItem(key="objective", status=ContextStatus.AVAILABLE, value={"text": "x", "topic": objective_topic},
                         source="test", trust=Trust.UNTRUSTED),
             ContextItem(key="content_history", status=ContextStatus.AVAILABLE,
                         value=[{"item_id": f"h{i}", "title": t, "review": None} for i, t in enumerate(history)],
                         source="test", trust=Trust.TRUSTED),
             ContextItem(key="market_research", status=ContextStatus.MISSING, value=None, source="test",
                         trust=Trust.SYSTEM),
             ContextItem(key="brand_guidelines", status=ContextStatus.AVAILABLE if guidelines else ContextStatus.MISSING,
                         value=[{"content": g} for g in guidelines] if guidelines else None, source="test",
                         trust=Trust.TRUSTED)]
    return ExecutionContext(context_version="0" * 64, scope=Scope(tenant_id="t1", brand_id="b1", property_id=None),
                            actor_id="user:x", items=tuple(items), missing=(), policies=())


def test_supporting_runs_opt_in_and_advisory(reg):
    for pid in FM1:
        assert rp.PROPOSALS[pid].status == "PROPOSED" and pid not in rp.SANDBOX_DEFAULT_ON
        for profile in ("staging", "production"):
            assert rp.enabled_proposals({"BN_ENV": profile, rp.ENV_VAR: ",".join(FM1)}) == frozenset()
        for r, c in rp.PROPOSALS[pid].supporting:
            assert reg.is_mapped(r, c, rp.PROPOSALS[pid].workflow_id)
            assert rp.PROPOSALS[pid].workflow_id in {"W02", "W05", "W14", "W12", "W15"}
    out = {"opportunities": [{"topic": "index funds"}]}
    assert supporting_runs(reg, "W05", 1, _ctx(["whatsapp"]), "COMPLETED", out, env={}) == []  # default OFF
    runs = supporting_runs(reg, "W05", 1, _ctx(["whatsapp"]), "COMPLETED", out, env=ON)
    assert [(r["role_id"], r["capability_id"], r["status"]) for _, r in runs] == [("A07", "C010", "HELD")]
    assert runs[0][1]["evidence"]["synthetic"] is True and runs[0][1]["output"]["applied"] is False
    assert supporting_runs(reg, "W05", 1, _ctx(["whatsapp"]), "HELD", out, env=ON) == []  # held owner step
    assert supporting_runs(reg, "W05", 2, _ctx(["whatsapp"]), "COMPLETED", out, env=ON) == []
    # W14 title packaging runs on YouTube only
    assert supporting_runs(reg, "W14", 1, _ctx(["whatsapp"]), "COMPLETED", {}, env=ON) == []
    (p, r), = supporting_runs(reg, "W14", 1, _ctx(["youtube"]), "COMPLETED", {}, env=ON)
    assert (r["role_id"], r["capability_id"], r["status"]) == ("A30", "C055", "NEEDS_REVIEW")
    # W12 channel promise (WhatsApp) and W15 profile for each channel in scope
    (p, r), = supporting_runs(reg, "W12", 2, _ctx(["whatsapp"]), "NEEDS_REVIEW",
                              {"title": "t", "body": "b", "cta": None}, env=ON)
    assert (r["capability_id"], r["status"]) == ("C095", "HELD")  # no approved brand identity
    runs = supporting_runs(reg, "W15", 1, _ctx(["youtube", "whatsapp"], guidelines=[
        "Useful daily updates that help you learn. Published by Example Media."]), "COMPLETED", {}, env=ON)
    assert sorted((r["capability_id"], r["status"]) for _, r in runs) == [("C061", "NEEDS_REVIEW"),
                                                                          ("C095", "NEEDS_REVIEW")]
    # kill switch: a disabled role is denied by the shared runtime checks
    off = CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY, disabled_roles=frozenset({"A07"}))
    runs = supporting_runs(off, "W05", 1, _ctx(["whatsapp"]), "COMPLETED", out, env=ON)
    assert [r["status"] for _, r in runs] == ["DENIED"]
