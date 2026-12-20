"""Batch 7 lane D: A15 C057 description and references at W08/W09 step 1 (additive script contract, opt-in routing).
Pure tests (no DB, no network, no model)."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import skills_b7d_description as d
from brain_nexus.agents.central_brain import skills_longform as lf
from brain_nexus.agents.central_brain import skills_video as sv
from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
from brain_nexus.agents.central_brain.contracts import ResultStatus, StepDisposition
from brain_nexus.agents.central_brain.planner import Planner, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.config.routing_proposals import ENV_VAR
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests.test_cb_longform_skills import POINTS, TITLE, TOPIC, FakeRT, _ctx, _obj


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _long(source_refs=None, financial=True):
    return d.long_description(FakeRT(d.TOOLS), d.DescribedLongScriptInput(
        title=TITLE, topic=TOPIC, points=POINTS, financial=financial, platform="youtube", profile=lf.LONGFORM_PROFILE,
        chapter_rules=lf.CHAPTER_RULES, source_refs=source_refs or {}))


def test_c057_is_an_additive_superset_of_the_script_contracts():
    # field diff: exactly one added output field / one added optional input field, nothing removed or retyped
    for base, ext in ((lf.LongScriptOutput, d.DescribedLongScriptOutput), (sv.ScriptOutput, d.DescribedShortScriptOutput)):
        assert set(ext.model_fields) - set(base.model_fields) == {"description_references"}
        assert all(ext.model_fields[k].annotation == base.model_fields[k].annotation for k in base.model_fields)
    for base, ext in ((lf.LongScriptInput, d.DescribedLongScriptInput), (sv.ScriptInput, d.DescribedShortScriptInput)):
        assert set(ext.model_fields) - set(base.model_fields) == {"source_refs"}
        assert ext.model_fields["source_refs"].is_required() is False
    hr = _long({"k1": "src:a", "k2": "src:b", "k3": "src:c", "k4": "src:d"})
    plain = lf.longform_script(FakeRT(d.TOOLS), lf.LongScriptInput(
        title=TITLE, topic=TOPIC, points=POINTS, financial=True, platform="youtube", profile=lf.LONGFORM_PROFILE,
        chapter_rules=lf.CHAPTER_RULES))
    out = hr.output.model_dump(mode="json")
    base = plain.output.model_dump(mode="json")
    gen = {k for k in base if k == "generation_refs"}  # mock generation refs embed the prompt hash only
    assert {k: v for k, v in out.items() if k not in ("description_references", *gen)} == {
        k: v for k, v in base.items() if k not in gen}
    assert isinstance(hr.output, lf.LongScriptOutput)  # downstream builders read the same keys
    dr = hr.output.description_references
    assert dr.applied is False and dr.synthetic is True and all(dr.checks.values())
    assert dr.chapter_lines[0].startswith("0:00 ") and FINANCE_DISCLAIMER in dr.description
    assert [r.item_id for r in dr.references] == ["k1", "k2", "k3", "k4"] and "[1]" in dr.description
    assert hr.status is plain.status


def test_c057_references_resolve_only_from_recorded_sources():
    hr = _long({"k1": "src:a"})
    dr = hr.output.description_references
    assert {r.item_id: r.status for r in dr.references} == {"k1": "RESOLVED", "k2": "UNRESOLVED",
                                                             "k3": "UNRESOLVED", "k4": "UNRESOLVED"}
    assert dr.unresolved_item_ids == ("k2", "k3", "k4") and dr.checks["references_resolved"] is False
    assert "k2 (source reference not recorded)" in dr.description and any("UNRESOLVED" in w for w in hr.warnings)
    short = d.short_description(FakeRT(d.TOOLS), d.DescribedShortScriptInput(
        title="Stop-loss orders: the basics", topic="stop-loss orders", financial=False, platform="youtube",
        key_points=[{"item_id": "k2", "text": POINTS[1].text}], source_refs={"k2": "src:b"}))
    sdr = short.output.description_references
    assert short.status is ResultStatus.DRAFT and sdr.chapter_lines == () and sdr.references[0].status == "RESOLVED"
    assert FINANCE_DISCLAIMER not in sdr.description and "http" not in sdr.description


def test_c057_routing_is_opt_in(reg, monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    for fmt, wf, default in (("long_video", "W08", "C058"), ("short_video", "W09", "C021")):
        plan = Planner(reg).plan(_obj(fmt), _ctx())
        assert plan.workflow_id == wf and plan.steps[0].capability_id == default and validate_plan(plan, reg).valid
        assert any(x.capability_id == "C057" and "step pin" in x.reason for x in plan.steps[0].routing.rejected)
    # an arbitrary request format can never select C057 while the proposal is OFF
    assert Planner(reg).plan(_obj("b7d:proposal:C057"), _ctx()).steps[0].capability_id == "C021"
    monkeypatch.setenv(ENV_VAR, "RP-W08-W09-DESCRIPTION-REFERENCES")
    for fmt, wf in (("long_video", "W08"), ("short_video", "W09")):
        plan = Planner(reg).plan(_obj(fmt), _ctx())
        assert plan.steps[0].capability_id == "C057" and plan.steps[0].disposition is StepDisposition.EXECUTE
        assert validate_plan(plan, reg).valid, validate_plan(plan, reg).errors
        assert [s.capability_id for s in plan.steps[1:]] == [s.capability_id for s in Planner(reg).plan(
            _obj(fmt), _ctx()).steps[1:]]
    assert reg.declared_workflows("A15", "C057") == ("W08", "W09") and reg.executable_pair("A15", "C057")
