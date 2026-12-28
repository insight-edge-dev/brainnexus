"""Mission 43: the PROPOSED annex of every mapped triple that no plan step can reach (DB-free).

Each annex runs through the real input builders of a real source plan and the shared deterministic authorization; the
default registry still denies all of them, and the ones without a truthful input have no entry point."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import pytest

from brain_nexus.agents.central_brain import proposed_annex as pa
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.config.routing_proposals import ENV_VAR
from brain_nexus.tests import test_cb_analytics_skills as ta
from brain_nexus.tests import test_cb_b7d_research as t7
from brain_nexus.tests import test_cb_b8e_capabilities as t8
from brain_nexus.tests import test_cb_research_skills as tr
from brain_nexus.tests import test_cb_standard_skills as ts
from brain_nexus.tests import test_m40r_s6a_creative as t6
from brain_nexus.tests import test_m46_advisory_creative as t46
from brain_nexus.tests.test_cb_b6f_pipeline import DATA

REPO = Path(__file__).resolve().parents[5]
W15_FORMAT = {"C059": "playlists", "C060": "end_screen", "C062": "youtube_diagnostics", "C103": "whatsapp_channel_review"}
IDS = sorted(pa.ANNEXES)


@lru_cache(maxsize=1)
def reg():
    return default_registry()


def _w03(req):
    ctx = tr._ctx(req)
    plan, prior = (t7._chain(reg(), req, t7.b7.NoPublishedIndex()) if req.format == t7.b7.FORMAT
                   else tr._chain(reg(), req))
    return plan, ctx, normalize(req), prior


@lru_cache(maxsize=None)
def source(workflow: str, cap: str):
    """A finished source run (plan, context, objective, step outputs), made by the workflow's own steps."""
    if workflow == "W03":
        return _w03(t7._req3() if cap == "C009" else tr._req(
            "W03", sources=tr.TWO, signals=[tr.sig("v", evidence=[tr.ev("n1", "s-news")])], audience=[tr.aud("a", "v")]))
    if workflow in ("W16", "W17"):
        req = ta._req(observations=[ta.obs("a")]) if workflow == "W16" else ta._req("W17", events=[ta.ev("c1")])
        plan, prior, _ = ta._chain(reg(), req)
        return plan, ta._ctx(req), normalize(req), prior
    if workflow == "W15":
        fmt = W15_FORMAT.get(cap)
        if fmt is None:
            from brain_nexus.tests import test_cb_b6f_pipeline as tb

            plan, prior, *_ = tb._run(reg(), "W15")
            req = tb._req("W15")
            return plan, tb._ctx(reg(), req), normalize(req), prior
        plan, prior, _, _, _, ctx = t8._run_variant(reg(), "W15", DATA["W15"], fmt)
        return plan, ctx, ts._obj(), prior  # the W15 builders read the context only
    if workflow == "W07":
        return t46.look_run()
    ctx, obj = ts._ctx(), ts._obj()
    plan, prior, _ = ts._run(reg(), ctx, obj)
    return plan, ctx, obj, prior


def brain():
    b = t6._brain()
    b.registry = reg()
    return b


@pytest.mark.parametrize("pid", IDS)
def test_every_annex_runs_on_a_real_source_run(pid):
    a = pa.ANNEXES[pid]
    plan, ctx, obj, prior = source(a.source_workflow_id, a.capability_id)
    assert plan.workflow_id == a.source_workflow_id
    step = pa.source_step(reg(), a, plan)
    assert step is not None and step.role_id == a.role_id
    before = json.dumps([plan.model_dump(mode="json"), prior], sort_keys=True, default=str)
    run = pa.run_annex(brain(), a, plan, ctx, obj, prior, tr.SELF, step.step_id)
    assert run["status"] in ("COMPLETED", "NEEDS_REVIEW", "HELD", "DRAFT") and run.get("output"), run
    assert (run["role_id"], run["capability_id"], run["workflow_id"]) == a.triple and run["synthetic"] is True
    assert run["evidence"]["synthetic"] is True
    if step.capability_id == a.capability_id:  # the same handler on the same inputs: the same facts as the source run
        same = {k: v for k, v in run["output"].items() if k in prior[step.step_id]}
        assert same == prior[step.step_id]
    assert before == json.dumps([plan.model_dump(mode="json"), prior], sort_keys=True, default=str)


def test_the_default_registry_and_planner_still_refuse_every_annex_triple():
    decisions = {tuple(d["triple"].split("/")) for d in json.loads(
        (REPO / "docs/sandbox/RC4_PLACEMENT_DECISIONS.json").read_text(encoding="utf-8"))["decisions"]}
    assert set(pa.BY_TRIPLE) | set(pa.NOT_PLACEABLE) == decisions and not set(pa.BY_TRIPLE) & set(pa.NOT_PLACEABLE)
    assert len(pa.ANNEXES) == 25 and len(pa.NOT_PLACEABLE) == 4
    for t in decisions:
        assert t in reg().mappings and reg().authorize_step(*t).decision.value == "DENY", t
        want = "ALLOW" if t in pa.BY_TRIPLE else "DENY"
        assert pa.annex_registry().authorize_step(*t).decision.value == want, t
    assert pa.annex_registry(frozenset({"A38"})).authorize_step("A38", "C127", "W04").policy_id == "policy.role_disabled"


def test_annexes_are_off_by_default_and_never_on_in_a_deployed_profile():
    one = "RA-A11-C007-W05"
    assert pa.enabled({}) == pa.enabled({"BN_ENV": "dev"}) == pa.enabled({ENV_VAR: "RA-unknown,all"}) == frozenset()
    assert pa.enabled({ENV_VAR: f"{one}, RP-W21-DOMAIN-PROMPT-REVIEW"}) == {one}
    for env in ("staging", "production"):
        assert pa.enabled({ENV_VAR: one, "BN_ENV": env}) == frozenset()


def test_a_source_run_without_a_fitting_step_is_not_used():
    plan, *_ = source("W15", "C121")  # the default W15 run: no playlist, end-screen or native-analytics step
    for cap in ("C059", "C060", "C062", "C103"):
        a = next(x for x in pa.ANNEXES.values() if x.capability_id == cap)
        assert pa.source_step(reg(), a, plan) is None, cap
    whatsapp, *_ = source("W15", "C103")  # the same input contract, but another platform's numbers
    assert pa.source_step(reg(), pa.ANNEXES["RA-A38-C062-W16"], whatsapp) is None
    assert pa.source_step(reg(), pa.ANNEXES["RA-A11-C007-W05"], plan) is None  # another workflow
