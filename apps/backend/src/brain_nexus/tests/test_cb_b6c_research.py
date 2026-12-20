"""Batch 6 lane C: research format variants A05 C003/C004 (W02 step 6), A06 C006 (W03 step 1) and A11 C007 (W03 step
4). Handler rules as negative tests, planner routing by format (default formats unchanged), validate_plan, and the
full chain through the unchanged step input builder and finalizer. Pure tests (no Postgres, Temporal, network or
provider).
"""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import planner as pl
from brain_nexus.agents.central_brain import research_pipeline as rp
from brain_nexus.agents.central_brain import skills_b6c_research as b6
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests.test_cb_research_skills import (
    TWO,
    FakeBrain,
    _chain,
    _ctx,
    _req,
    _row,
    aud,
    ev,
    rec,
    sig,
    src,
    syn_src,
)


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def fmt(req, value):
    return req.model_copy(update={"format": value})


def week(i: int, days: int = 7) -> dict:
    """A demand record covering exactly ISO week i of 2026 (Monday 2026-01-05 is week 2)."""
    from datetime import datetime, timedelta
    a = datetime(2026, 1, 5) + timedelta(days=7 * (i - 2))
    b = a + timedelta(days=days)
    return {"period_start_at": a.strftime("%Y-%m-%dT00:00:00.000Z"),
            "period_end_at": b.strftime("%Y-%m-%dT00:00:00.000Z")}


def _brief(reg, records, value):
    plan, prior = _chain(reg, fmt(_req(records=records), value))
    return plan, prior["s6"]


def test_registry_pairs_executable_and_declared_only_for_tested_workflows(reg):
    expected = {("A05", "C003"): ("W02",), ("A05", "C004"): ("W02",), ("A06", "C006"): ("W03",),
                ("A11", "C007"): ("W03",)}
    for (r, c), wfs in expected.items():
        assert reg.executable_pair(r, c) and reg.declared_workflows(r, c) == wfs
        assert all(reg.is_mapped(r, c, w) for w in wfs)
    assert {i.uses_provider for i in b6.B6C_RESEARCH_IMPLEMENTATIONS} == {False}


def test_planner_routes_variants_only_for_their_format(reg):
    plan, _ = _chain(reg, _req())  # default format: unchanged
    assert plan.steps[5].capability_id == "C001"
    for value, cid in (("weekly_trend_synthesis", "C003"), ("monthly_theme_synthesis", "C004")):
        p = Planner(reg).plan(normalize(fmt(_req(), value)), _ctx(_req()))
        assert [s.capability_id for s in p.steps] == ["O46", "C005", "C045", "C047", "C035", cid]
        assert validate_plan(p, reg).valid
    p3 = Planner(reg).plan(normalize(fmt(_req("W03"), "emerging_signals")), _ctx(_req("W03")))
    assert [s.capability_id for s in p3.steps] == ["C006", "C047", "C008", "C015", "O03"]
    p4 = Planner(reg).plan(normalize(fmt(_req("W03"), "predictive_hypotheses")), _ctx(_req("W03")))
    assert [s.capability_id for s in p4.steps] == ["C002", "C047", "C008", "C007", "O03"]
    assert validate_plan(p3, reg).valid and validate_plan(p4, reg).valid


def test_validate_plan_still_rejects_non_variant_substitution(reg):
    p = Planner(reg).plan(normalize(fmt(_req(), "weekly_trend_synthesis")), _ctx(_req()))
    # step 2 is pinned to C005 with no variant: a substituted capability is still a pin violation
    s2 = p.steps[1].model_copy(update={"capability_id": "C003"})
    forged = p.model_copy(update={"steps": (p.steps[0], s2, *p.steps[2:]), "plan_sha256": None})
    res = validate_plan(forged, reg)
    assert not res.valid and any("s2: step is pinned to C005" in e for e in res.errors)
    # a variant of another step is not accepted at step 6
    s6 = p.steps[5].model_copy(update={"capability_id": "C006"})
    forged6 = p.model_copy(update={"steps": (*p.steps[:5], s6), "plan_sha256": None})
    assert not validate_plan(forged6, reg).valid


def test_c003_weekly_buckets_direction_and_no_interpolation(reg):
    records = [rec("w2", value=40.0, **week(2)), rec("w3", value=44.0, **week(3)), rec("w4", value=41.0, **week(4)),
               rec("span", value=99.0, **week(5, days=14))]  # spans two weeks: never split
    _, brief = _brief(reg, records, "weekly_trend_synthesis")
    lines = [s for s in brief["statements"] if s.startswith("Weekly trend synthesis")]
    assert any("3 week(s); latest 2026-W04 median 41.0 vs 2026-W03 median 44.0: DOWN (-3.0)" in s for s in lines)
    assert all("not a forecast" in s for s in lines if "median" in s)
    assert any("1 record(s) span more than one week: not split or interpolated" in s for s in lines)
    assert brief["day1_hold"] is False and brief["decision"] == "HOLD_FOR_HUMAN_APPROVAL"
    assert b6.bucket_of("2026-01-05T00:00:00.000Z", "2026-01-12T00:00:00.000Z", "week") == "2026-W02"
    assert b6.bucket_of("2026-01-05T00:00:00.000Z", "2026-01-13T00:00:00.000Z", "week") is None


def test_c004_monthly_themes_across_sources_and_gap(reg):
    req = _req(sources=[src("s-manual"), src("s-two", category="manual_research")],
               records=[rec("a0", 0, value=10.0), rec("b0", 0, sid="s-two", value=30.0), rec("a1", 1, value=12.0),
                        rec("a3", 3, value=11.0)])
    _, prior = _chain(reg, fmt(req, "monthly_theme_synthesis"))
    lines = [s for s in prior["s6"]["statements"] if s.startswith("Monthly theme synthesis")]
    theme = next(s for s in lines if "theme 'search_interest'" in s)
    assert "2 source(s)" in theme and "latest 2025-04 median 11.0 vs 2025-02 median 12.0: DOWN (-1.0)" in theme
    assert "not consecutive (gap not filled)" in theme  # March is missing: never interpolated


def test_synthesis_insufficient_history_and_synthetic_label(reg):
    _, brief = _brief(reg, [rec("only", 0)], "monthly_theme_synthesis")
    assert any("INSUFFICIENT_HISTORY (no direction stated)" in s for s in brief["statements"])
    req = _req(sources=[syn_src("s-syn")], records=[rec("y0", 0, sid="s-syn", synthetic=True, value=5.0),
                                                     rec("y1", 1, sid="s-syn", synthetic=True, value=5.0)])
    _, prior = _chain(reg, fmt(req, "weekly_trend_synthesis"))
    st = prior["s6"]["statements"]
    assert prior["s6"]["evidence_status"] == "SYNTHETIC_ONLY" and st[0].startswith("SYNTHETIC ONLY")
    # monthly records do not fit a week: nothing weekly is synthesized and nothing is estimated
    assert any("no admitted demand record fits a single week" in s for s in st)
    _, prior_m = _chain(reg, fmt(req, "monthly_theme_synthesis"))
    assert any("(synthetic, index" in s and "FLAT (+0.0)" in s for s in prior_m["s6"]["statements"])


def test_c003_c004_w02_chain(reg):
    for value in ("weekly_trend_synthesis", "monthly_theme_synthesis"):
        req = fmt(_req(records=[rec(f"r{i}", i, value=40.0 + i) for i in range(6)]), value)
        plan, prior = _chain(reg, req)
        brain = FakeBrain()
        st, fields, _ = rp.finalize_research(brain, _row(req), plan, prior)
        res = fields["result"]
        assert st == "AWAITING_APPROVAL" and res["published"] is False and res["synthetic"] is True
        assert ("Monthly theme synthesis" in res["payload"]) is (value == "monthly_theme_synthesis")
        assert res["baselines"][0]["median"] == 42.5  # the C001 baseline is unchanged
        tampered = {**prior, "s6": {**prior["s6"], "statements": ["UP"]}}
        st2, f2, _ = rp.finalize_research(FakeBrain(), _row(req), plan, tampered)
        assert st2 == "HELD" and "hash chain" in f2["failure"]["message"]


def test_c006_emerging_vs_established_keeps_c002_gates(reg):
    signals = [sig("e1", topic="new topic"), sig("s1", topic="Shared topic"),
               sig("s2", source="s-news", topic="shared topic"), sig("dup", topic="new topic"),
               sig("dup", topic="new topic"), sig("old", expires="2026-12-19T00:00:00.000Z"),
               sig("ghost", source="nowhere")]
    _, prior = _chain(reg, fmt(_req("W03", sources=TWO, signals=signals), "emerging_signals"))
    by = {}
    for c in prior["s1"]["candidates"]:
        by.setdefault(c["signal_id"], []).append(c)
    assert "EMERGING" in by["e1"][0]["reasons"][-1]
    assert by["s1"][0]["reasons"][-1].startswith("ESTABLISHED: 2 admitted sources")
    assert by["s2"][0]["reasons"][-1].startswith("ESTABLISHED")
    assert [c["status"] for c in by["dup"]] == ["CANDIDATE", "DUPLICATE"]  # C002 dedup kept
    assert by["old"][0]["status"] == "EXPIRED" and by["ghost"][0]["status"] == "REJECTED"
    assert all("EMERGING" not in " ".join(c["reasons"]) for c in by["old"] + by["ghost"])
    # flagging never verifies: A09 still decides (one source -> pending evidence)
    d = {x["signal_id"]: x for x in prior["s2"]["dossiers"]}
    assert d["e1"]["status"] == "PENDING_EVIDENCE"


def test_c007_hypotheses_labelled_never_predictions(reg):
    signals = [sig("v", evidence=[ev("n1", "s-news")]),
               sig("rank", evidence=[ev("n2", "s-news")], claim="our channel ranks first for this query"),
               sig("p")]
    _, prior = _chain(reg, fmt(_req("W03", sources=TWO, signals=signals, audience=[aud("ok", "v")]),
                               "predictive_hypotheses"))
    o = prior["s4"]
    assert [x["signal_id"] for x in o["opportunities"]] == ["v"]  # verified only; ranking claim not scored
    h = o["opportunities"][0]["rationale"][-1]
    assert h.startswith("HYPOTHESIS (not a prediction or a fact)") and sig("v")["expires_at"] in h
    assert "W18 bounded experiment (not run here)" in h
    assert o["opportunities"][0]["auto_publish"] is False and o["opportunities"][0]["ranking_claim"] is None


def test_c006_c007_w03_chain(reg):
    for value in ("emerging_signals", "predictive_hypotheses"):
        req = fmt(_req("W03", sources=TWO, signals=[sig("v", evidence=[ev("n1", "s-news")]), sig("p")]), value)
        plan, prior = _chain(reg, req)
        brain = FakeBrain()
        st, fields, detail = rp.finalize_research(brain, _row(req), plan, prior)
        assert st == "AWAITING_APPROVAL" and detail["queued"] == 1 and fields["result"]["published"] is False
        tampered = {**prior, "s1": {**prior["s1"], "route_to_w04": ["x"]}}
        st2, f2, _ = rp.finalize_research(FakeBrain(), _row(req), plan, tampered)
        assert st2 == "HELD" and "hash chain" in f2["failure"]["message"]


def test_planner_block_is_additive():
    assert pl.STEP_CAPABILITY[("W02", 6)] == "C001" and pl.STEP_CAPABILITY[("W03", 1)] == "C002"
    assert pl.STEP_CAPABILITY[("W03", 4)] == "C015"
    assert pl.platform_pin("W02", 6, "research", "w02") is None
    assert pl.platform_pin("W02", 6, "research", "weekly_trend_synthesis") == "C003"
    assert pl.platform_pin("W02", 6, "whatsapp", "weekly_trend_synthesis") is None
