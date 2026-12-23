"""Mission 40 recovery S6B: W15/W17 journey and attribution format variants (skills_m40r_journey).

Each handler's gates (pass + refusals + holds; each variant is a superset of the pinned default), routing (the variant
for exactly one step; every default route unchanged against a registry without the S6B implementations; disabled
platforms never route), full plans through the real step builders and finalizers (sealed, hash-chained, consumed by
the next steps) and the request paths (variant -> format). Pure tests: no Postgres, no Temporal, no network, no
provider.
"""

from __future__ import annotations

from contextlib import contextmanager

import pytest
from pydantic import ValidationError

from brain_nexus.agents.central_brain import analytics_pipeline as ap
from brain_nexus.agents.central_brain import b6f_pipeline as bp
from brain_nexus.agents.central_brain import planner as P
from brain_nexus.agents.central_brain import skills_m40r_journey as mj
from brain_nexus.agents.central_brain.b6f_params import B6FParams
from brain_nexus.agents.central_brain.contracts import (
    AnalyticsParams,
    ContextItem,
    ContextStatus,
    ObjectiveRequest,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import STEP_CAPABILITY, Planner, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.runtime_paths import known_formats, workflow_platforms
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.agents.central_brain.skills_analytics import chain_ok, sealed_ok
from brain_nexus.agents.central_brain.skills_attribution import AcceptInput, accept_events
from brain_nexus.agents.central_brain.skills_b6f_journey import MeasurementInput, QaInput, cta_form_qa, link_tagging
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests import test_cb_analytics_skills as ta
from brain_nexus.tests.test_cb_b6f_pipeline import DATA, SELF, B, FakeBrain, FakeRT, T, _ctx

SCOPE = {"tenant_id": T, "brand_id": B, "property_id": None}
URL = DATA["W15"]["ctas"][0]["url"]
VARIANTS = [(w, i, f, c) for (w, i), by in mj.FORMAT_VARIANTS.items() for f, c in by.items()]
S6B_FORMATS = {f for _, _, f, _ in VARIANTS}
PLAT = {"W15": "journey", "W17": "analytics"}
DISABLED_LABELS = {"Instagram", "Facebook", "X", "Telegram"}


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _h(cap, inp):
    impl = next(i for i in mj.S6B_JOURNEY_IMPLEMENTATIONS if i.capability_id == cap)
    rt = FakeRT(impl.tools)
    res = impl.handler(rt, impl.input_model.model_validate(inp))
    out = res.output
    assert sealed_ok(out.model_dump(mode="json")) and set(rt.used) <= set(impl.tools)
    if cap != "C122":  # W15 evidence records
        assert out.capability_id == cap and out.synthetic is True and out.applied is False and out.published is False
    return out


# ---- W15 step 3: A35 C044 ------------------------------------------------------------------------------------------
CTA = {"cta_id": "c1", "label": "Read the guide", "url": URL, "surface": "description", "video_format": "long"}
INTENT = {"cta_id": "c1", "stage_id": "s1", "destination_id": "d1", "destination_intent": "informational"}
BASE44 = {"scope": SCOPE, "matched_cta_ids": ["c1"], "allowed_hosts": ["own.example"], "ctas": [CTA],
          "prior_sha256": "a" * 64, "asset_intent": "informational", "cta_intents": [INTENT],
          "accepted_stage_ids": ["s1", "s2"], "target_platform": "youtube", "disabled_platforms": [],
          "links_allowed": True}


def _c44(cta=None, **over):
    return _h("C044", {**BASE44, "ctas": [{**CTA, **(cta or {})}], **over})


def test_c044_superset_of_c121_and_passes_an_honest_cta():
    out = _c44()
    row = out.rows[0]
    assert row["qa"] == "PASS" and row["problems"] == [] and row["placement"] == "youtube:description"
    assert row["applied"] is False and row["fetched"] is False and out.holds == () and out.prior_sha256 == "a" * 64
    assert out.findings == ("stage s2: no CTA (explicit none)",) and out.status == "NOT_GREEN"
    # superset: everything C121 refuses, C044 refuses with the same problem (plus its own)
    bad = [{**CTA, "cta_id": "h", "url": "http://own.example/g"}, {**CTA, "cta_id": "g", "label": "Guaranteed results"},
           {**CTA, "cta_id": "p", "form_fields": ["password"]}, {**CTA, "cta_id": "x", "url": "https://evil.example/"}]
    intents = [{**INTENT, "cta_id": c["cta_id"]} for c in bad]
    out = _h("C044", {**BASE44, "ctas": bad, "cta_intents": intents, "matched_cta_ids": ["h", "g", "p"]})
    qa = cta_form_qa(FakeRT({"link validator"}), QaInput(scope=SCOPE, matched_cta_ids=("h", "g", "p"),
                                                         allowed_hosts=("own.example",), ctas=tuple(bad),
                                                         prior_sha256=None)).output
    mine = {r["cta_id"]: r for r in out.rows}
    for r in qa.rows:
        assert r["qa"] == "FAIL" and mine[r["cta_id"]]["qa"] == "FAIL"
        assert set(r["problems"]) <= set(mine[r["cta_id"]]["problems"])
    assert "no CTA passes copy and placement QA: explicit none (nothing is attached)" in out.findings


@pytest.mark.parametrize("cta,over,needle", [
    ({"label": "Hurry, last chance to read"}, {}, "aggressive or pressure wording"),
    ({"label": "Read it now!!"}, {}, "aggressive or pressure wording"),
    ({"label": "Buy the guide"}, {}, "commercial wording 'Buy' on a informational CTA"),
    ({"label": "Win a prize: read the guide"}, {}, "inducement 'Win' without a disclosure"),
    ({}, {"cta_intents": [{**INTENT, "destination_intent": "commercial"}]}, "commercial CTA without a disclosure"),
    ({"disclosure_required": True}, {}, "required disclosure missing"),
    ({"surface": None}, {}, "no YouTube placement surface declared"),
    ({"video_format": "short"}, {}, "links in Shorts descriptions are not clickable"),
    ({"surface": "end_screen", "video_format": "short", "account_feature_eligible": True}, {}, "long-form videos only"),
    ({"surface": "end_screen", "account_feature_eligible": False}, {}, "account not eligible for end_screen"),
    ({}, {"target_platform": "whatsapp"}, "surface 'description' does not exist on whatsapp"),
    ({"surface": None}, {"target_platform": "instagram"}, "instagram refused (PLATFORM_DISABLED)"),
    ({"surface": None}, {"target_platform": "website"}, "website refused (WEBSITE_SCOPE_PENDING)"),
    ({}, {"disabled_platforms": ["youtube"]}, "youtube is disabled by brand policy"),
    ({}, {"links_allowed": False}, "links are not allowed on youtube (ACTIVE link rule)"),
])
def test_c044_refusals(cta, over, needle):
    out = _c44(cta, **over)
    row = out.rows[0]
    assert row["qa"] == "FAIL" and any(needle in p for p in row["problems"]), row["problems"]
    assert any(needle in f for f in out.findings)
    assert "no CTA passes copy and placement QA: explicit none (nothing is attached)" in out.findings


@pytest.mark.parametrize("cta,over,needle", [
    ({}, {"links_allowed": None}, "c1: link rules for youtube unknown (no ACTIVE link rule)"),
    ({"surface": "end_screen"}, {}, "c1: account eligibility for end_screen not verified"),
    ({"video_format": None}, {}, "c1: video format unknown: description link clickability not established"),
])
def test_c044_holds_unverified_eligibility_and_unknown_link_rules(cta, over, needle):
    out = _c44(cta, **over)
    assert out.rows[0]["qa"] == "PASS" and any(needle in h for h in out.holds), out.holds
    assert out.status == "HELD"


# ---- W15 step 5: A36 C125 / C126 -----------------------------------------------------------------------------------
TAGS = [{"cta_id": "c1", "params": ["source", "medium", "campaign"]}]
MEAS = {"scope": SCOPE, "proposed_cta_ids": ["c1"], "consent_basis": "consent recorded by brand", "tags": TAGS,
        "prior_sha256": "b" * 64, "consent_purpose": "campaign measurement"}
BASE125 = {**MEAS, "destinations": [{"cta_id": "c1", "url": URL, "verified": True, "regulated": False}],
           "outcome_stage": "s2", "funnel_events": [{"stage_id": "s1", "count": 10, "source": "manual"}]}
BASE126 = {**MEAS, "stage_order": ["s1", "s2", "s3"], "cta_stages": [{"cta_id": "c1", "stage_id": "s1"}],
           "accepted_stage_ids": ["s1", "s2"], "funnel_events": [{"stage_id": "s2", "count": 4, "source": "manual"}]}


def _c122(inp):
    keys = ("scope", "proposed_cta_ids", "consent_basis", "tags", "prior_sha256")
    return link_tagging(FakeRT({"consent registry"}), MeasurementInput.model_validate(
        {k: inp[k] for k in keys})).output


def test_c125_conversion_ingestion_plan():
    out = _h("C125", BASE125)
    base = _c122(BASE125)
    assert out.rows[:len(base.rows)] == base.rows and set(base.holds) <= set(out.holds)  # superset of C122
    plan = next(r for r in out.rows if r.get("kind") == "conversion_ingestion")
    assert plan["decision"] == "INGESTION_PLANNED" and plan["attribution"] == "TAGGED_LINK"
    assert plan["accepted_sources"] == ["manual_evidence"] and plan["synthetic_counts_as_evidence"] is False
    assert plan["unique_event_id_required"] is True and plan["ingested"] is False and plan["live"] is False
    assert plan["outcome_stage"] == "s2" and out.holds == () and out.status == "SANDBOX_CALCULATED"
    untagged = _h("C125", {**BASE125, "tags": [], "funnel_events": [{"stage_id": "s1", "count": 3,
                                                                     "source": "synthetic"}]})
    plan = next(r for r in untagged.rows if r.get("kind") == "conversion_ingestion")
    assert plan["attribution"] == "UNATTRIBUTED_ONLY"
    assert "c1: no planned campaign tag: its conversions are counted but never attributed" in untagged.findings
    assert "stage s1: synthetic counts are not verified conversions (never evidence)" in untagged.findings
    none = _h("C125", {**BASE125, "proposed_cta_ids": [], "destinations": [], "outcome_stage": None})
    assert "no proposed CTA: no conversion ingestion is planned (explicit none)" in none.findings
    assert "no funnel stage order: the verified-outcome stage is not declared" in none.findings


@pytest.mark.parametrize("over,decision,needle", [
    ({"consent_basis": None, "consent_purpose": None}, "INGESTION_PLANNED", "no consent basis recorded"),
    ({"consent_purpose": "newsletter delivery"}, "INGESTION_PLANNED", "does not name measurement"),
    ({"destinations": [{"cta_id": "c1", "url": URL, "verified": False, "regulated": False}]},
     "HELD_UNVERIFIED_CONFIRMATION_SOURCE", "no verified destination"),
    ({"destinations": []}, "HELD_UNVERIFIED_CONFIRMATION_SOURCE", "no verified destination"),
    ({"destinations": [{"cta_id": "c1", "url": URL, "verified": True, "regulated": True}]},
     "HELD_QUALIFIED_HUMAN", "regulated destination"),
])
def test_c125_holds(over, decision, needle):
    out = _h("C125", {**BASE125, **over})
    assert next(r for r in out.rows if r.get("kind") == "conversion_ingestion")["decision"] == decision
    assert any(needle in h for h in out.holds) and out.status == "HELD", out.holds
    refused = _h("C125", {**BASE125, "tags": [{"cta_id": "c1", "params": ["source", "user_id"]}]})
    assert any("refused identifier params ['user_id']" in f for f in refused.findings)  # C122 gate kept


def test_c126_attribution_path_coverage_and_privacy():
    out = _h("C126", BASE126)
    base = _c122(BASE126)
    assert out.rows[:len(base.rows)] == base.rows  # superset of C122
    path = {r["stage_id"]: r for r in out.rows if r.get("kind") == "attribution_path"}
    assert path["s1"]["measurement"] == "TAGGED_CAMPAIGN_LINK" and path["s1"]["tagged_cta_ids"] == ["c1"]
    assert path["s2"]["measurement"] == "AGGREGATE_COUNT_ONLY" and path["s3"]["measurement"] == "NOT_AN_ACCEPTED_STAGE"
    assert all(r["aggregate_only"] is True and r["person_level"] is False for r in path.values())
    cov = next(r for r in out.rows if r.get("kind") == "attribution_coverage")
    assert (cov["stages"], cov["measured"], cov["path_complete"], cov["retention"]) == (3, 2, False, "PENDING_OWNER")
    assert "cross-platform identity" in cov["identity"] and cov["live"] is False
    assert "stage s3: not an accepted journey stage: no attribution" in out.findings
    assert out.status == "PENDING_OWNER" and any(h.startswith("PENDING_OWNER: no retention period") for h in out.holds)
    gap = _h("C126", {**BASE126, "stage_order": ["s1", "s2"], "funnel_events": []})
    assert {r["stage_id"]: r["measurement"] for r in gap.rows if r.get("kind") == "attribution_path"} == {
        "s1": "TAGGED_CAMPAIGN_LINK", "s2": "UNMEASURED"}
    assert any("s2: unmeasured" in f and "never zero" in f for f in gap.findings)


@pytest.mark.parametrize("over,needle", [
    ({"consent_basis": None, "consent_purpose": None}, "no consent basis recorded"),
    ({"consent_purpose": "order delivery"}, "does not name measurement"),
    ({"stage_order": []}, "PENDING_OWNER: no retention period"),
])
def test_c126_holds(over, needle):
    out = _h("C126", {**BASE126, **over})
    assert any(needle in h for h in out.holds) and out.status == "PENDING_OWNER", out.holds
    untagged = _h("C126", {**BASE126, "tags": []})
    assert {r["stage_id"]: r["measurement"] for r in untagged.rows if r.get("kind") == "attribution_path"}["s1"] \
        == "UNMEASURED"


# ---- W17 step 1: A36 C122 ------------------------------------------------------------------------------------------
W0, W1 = ta.W0, ta.W1
BASE122 = {"scope": SCOPE, "as_of": ta.AS_OF, "window": {"start_at": W0, "end_at": W1}, "comparison": None,
           "link_rules": {"youtube": True}, "disabled_platforms": []}


def _c122w17(events, **over):
    return _h("C122", {**BASE122, "events": events, **over})


def test_c122_w17_keeps_only_verified_tags():
    events = [ta.ev("c1"), ta.ev("o1", "verified_outcome", at="2026-12-02T12:00:00.000Z"),
              ta.ev("wd", consent="withdrawn"), ta.ev("u1", tag=None)]
    out = _c122w17(events)
    c125 = accept_events(FakeRT({"consent registry", "event reconciler"}), AcceptInput.model_validate(
        {k: v for k, v in {**BASE122, "events": events}.items() if k not in ("link_rules", "disabled_platforms")}))
    assert out.decisions == c125.output.decisions  # verified tags: identical to C125 (superset changes nothing)
    by = {d.event.event_id: d for d in out.decisions}
    assert by["c1"].linked and by["c1"].event.link_tag == "yt-short-7" and by["o1"].decision == "ACCEPTED"
    assert by["wd"].decision == "REJECTED" and by["u1"].linked is False
    assert (out.accepted, out.rejected, out.inferred, out.prior_sha256) == (3, 1, False, None)


@pytest.mark.parametrize("event,over,decision,needle", [
    ({"link_tag": "yt-gclid-7"}, {}, "REJECTED", "tracking identifier ('gclid')"),
    ({"link_tag": "promo.user_id.7"}, {}, "REJECTED", "tracking identifier ('user-id')"),
    ({"link_tag": "c-0123456789abcdef0"}, {}, "REJECTED", "tracking identifier ('0123456789abcdef0')"),
    ({}, {"link_rules": {}}, "ACCEPTED", "not verifiable (no ACTIVE link rule for youtube)"),
    ({}, {"link_rules": {"youtube": False}}, "ACCEPTED", "links are not allowed on youtube"),
    ({"origin_platform": None}, {}, "ACCEPTED", "not verifiable (no origin platform)"),
    ({"origin_platform": "website"}, {"link_rules": {"website": True}}, "ACCEPTED", "WEBSITE_SCOPE_PENDING"),
    ({}, {"disabled_platforms": ["youtube"]}, "ACCEPTED", "youtube is disabled by brand policy"),
])
def test_c122_w17_refusals(event, over, decision, needle):
    out = _c122w17([ta.ev("c1", **event)], **over)
    d = out.decisions[0]
    assert d.decision == decision and d.linked is False and any(needle in r for r in d.reasons), d.reasons
    if decision == "ACCEPTED":  # unverifiable: counted, but unlinked (source unknown), never attributed
        assert d.event.link_tag is None and "counted unlinked (source unknown)" in d.reasons[0]
    assert (out.accepted, out.rejected) == ((1, 0) if decision == "ACCEPTED" else (0, 1))
    assert mj.tracking_identifier("yt-short-7") is None and mj.tracking_identifier("wa-digest.2026-12") is None


# ---- routing ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("wf,idx,fmt,cap", VARIANTS)
def test_variant_routes_exactly_one_step(reg, wf, idx, fmt, cap):
    planner = Planner(reg)
    for st in reg.workflows[wf].steps:
        d = planner.route(wf, st.index, st.owner_id, PLAT[wf], fmt)
        default = planner.route(wf, st.index, st.owner_id, PLAT[wf], None)
        assert default.capability_id and default.authorized
        assert planner.route(wf, st.index, st.owner_id, PLAT[wf], wf.lower()).capability_id == default.capability_id
        want = cap if st.index == idx else default.capability_id
        assert d.capability_id == want and d.authorized, (wf, st.index, fmt)
    assert planner.route(wf, idx, reg.workflows[wf].steps[idx - 1].owner_id, PLAT[wf], None).capability_id == \
        STEP_CAPABILITY[(wf, idx)] != cap
    assert cap in P.STEP_PIN_ALTERNATIVES[(wf, idx)]
    assert reg.declared_workflows(reg.workflows[wf].steps[idx - 1].owner_id, cap).count(wf) == 1


def test_default_plans_select_the_same_capabilities(reg):
    """Every route on every workflow platform, without a format and for every other known format, selects exactly
    what a registry without the S6B implementations selects (only the rejection text of the new candidates differs)."""
    s6b = set(mj.S6B_JOURNEY_IMPLEMENTATIONS)
    before = CentralRegistry(pinned_snapshot(), tuple(i for i in IMPLEMENTATIONS if i not in s6b),
                             SANDBOX_EXECUTION_POLICY)
    now, then = Planner(reg), Planner(before)
    fmts = [None, *sorted(known_formats() - S6B_FORMATS)]
    plats = workflow_platforms()
    n = 0
    for wid, wf in reg.workflows.items():
        for st in wf.steps:
            for plat in sorted(plats.get(wid, ())):
                for f in (*fmts, wid.lower()):
                    a, b = now.route(wid, st.index, st.owner_id, plat, f), then.route(wid, st.index, st.owner_id,
                                                                                     plat, f)
                    assert (a.capability_id, a.authorized) == (b.capability_id, b.authorized), (wid, st.index, plat, f)
                    n += 1
    assert n > 1000
    d = now.route("W15", 3, "A35", "journey", None)
    assert any(r.capability_id == "C044" and r.reason == "step 3 output is produced by C121 (step pin)"
               for r in d.rejected)


def test_disabled_platform_capabilities_never_route_with_s6b_formats(reg):
    planner = Planner(reg)
    for wid, wf in reg.workflows.items():
        for st in wf.steps:
            for plat in P.PLATFORM_LABELS:
                for f in sorted(S6B_FORMATS):
                    c = planner.route(wid, st.index, st.owner_id, plat, f).capability_id
                    assert c is None or reg.capabilities[c].platform not in DISABLED_LABELS, (wid, st.index, plat, f)
    for i in mj.S6B_JOURNEY_IMPLEMENTATIONS:
        assert set(i.tools) <= set(reg.agents[i.role_id].allowed_tools) and not i.uses_provider
        assert all((i.role_id, i.capability_id, w) in reg.mappings for w in i.workflows)
        assert reg.executable_pair(i.role_id, i.capability_id)
        assert reg.authorize_step(i.role_id, i.capability_id, next(iter(i.workflows))).decision.value == "ALLOW"


# ---- full plans through the step builders and finalizers -----------------------------------------------------------
ACTIVE = {"available": True, "destinations": {URL: {"entry_id": "e-dest", "regulated": False}},
          "consent": {"entry_id": "e-consent", "basis": "consent recorded by brand", "purpose": "campaign measurement"},
          "link_rule": {"entry_id": "e-link", "links_allowed": True}}
W15_DATA = {**DATA["W15"], "ctas": [{**DATA["W15"]["ctas"][0], "surface": "description", "video_format": "long"}],
            "tags": TAGS, "funnel_stage_order": ["s1"], "funnel_events": [{"stage_id": "s1", "count": 3,
                                                                         "source": "manual"}]}


def _with(ctx, key, value):
    items = tuple(i for i in ctx.items if i.key != key) + (
        ContextItem(key=key, status=ContextStatus.AVAILABLE, value=value, source="test", trust=Trust.SYSTEM),)
    return ctx.model_copy(update={"items": items})


def _run_w15(reg, fmt, data=W15_DATA, facts=None):
    params = B6FParams.model_validate({"workflow": "W15", "w15": {**data, "variant": fmt}})
    req = ObjectiveRequest(objective=f"W15 evidence run for brand {B}", brand_id=B, platform="journey",
                           channel_id="journey", format=fmt, b6f=params)
    ctx = _ctx(reg, req)
    if facts is not None:
        ctx = _with(ctx, "registry_facts", facts)
    plan = Planner(reg).plan(normalize(req), ctx)
    assert validate_plan(plan, reg).valid, validate_plan(plan, reg).errors
    prior: dict = {}
    for s in plan.steps:
        assert s.disposition is StepDisposition.EXECUTE
        impl = reg.implementation(s.role_id, s.capability_id, "W15")
        rt = FakeRT(impl.tools)
        res = impl.handler(rt, impl.input_model.model_validate(bp.step_inputs(plan, s, ctx, prior, SELF)))
        assert set(rt.used) <= set(s.allowed_tools)
        prior[s.step_id] = res.output.model_dump(mode="json")
    brain = FakeBrain(reg)
    row = {"execution_id": SELF, "tenant_id": T, "brand_id": B, "property_id": None, "actor_id": "user:ops",
           "objective": req.model_dump(mode="json")}
    st, fields, _ = bp.finalize_b6f(brain, row, plan, prior)
    return plan, [prior[f"s{i}"] for i in range(1, 8)], st, fields, brain


@pytest.mark.parametrize("fmt,idx,cap,status", [("cta_copy_placement", 3, "C044", "AWAITING_APPROVAL"),
                                               ("conversion_ingestion", 5, "C125", "AWAITING_APPROVAL"),
                                               ("attribution_privacy", 5, "C126", "HELD")])
def test_w15_variant_full_plan_is_sealed_and_chained(reg, fmt, idx, cap, status):
    plan, outs, st, fields, brain = _run_w15(reg, fmt)  # registries unknown (fail closed)
    assert [s.capability_id for s in plan.steps][idx - 1] == cap and chain_ok(outs)
    assert outs[idx - 1]["capability_id"] == cap and outs[idx]["prior_sha256"] == outs[idx - 1]["sha256"]
    assert st == "HELD" and brain.inserts == [] and fields["result"]["published"] is False
    plan, outs, st, fields, brain = _run_w15(reg, fmt, facts=ACTIVE)  # recorded + approved registry entries
    assert chain_ok(outs) and st == status, fields.get("failure")
    assert outs[3]["rows"] == [{"cta_id": "c1", "decision": "APPROVAL_PROPOSED", "approved": False}]  # step 4 consumed
    assert outs[5]["rows"][0]["decision"] == "REFERENCE_LOCKED" and outs[5]["rows"][0]["submitted"] is False
    if status == "AWAITING_APPROVAL":
        assert len(brain.inserts) == 1 and fields["result"]["applied"] is False
    else:  # C126: the attribution retention period is an owner decision
        assert fields["failure"]["code"] == "PENDING_OWNER" and brain.inserts == []
    if cap == "C044":  # a CTA that fails copy/placement is refused by step 4 (never proposed)
        plan, outs, st, fields, _ = _run_w15(reg, fmt, data={**W15_DATA, "ctas": [
            {**W15_DATA["ctas"][0], "label": "Hurry, last chance"}]}, facts=ACTIVE)
        assert outs[2]["rows"][0]["qa"] == "FAIL" and outs[3]["rows"][0]["decision"] == "REFUSED_QA_FAILED"
        assert outs[5]["rows"][0]["decision"] == "NO_CTA" and chain_ok(outs)


def _w17_req(events, variant="link_tag_validation"):
    params = ta._params("W17", events=events, variant=variant)
    return ObjectiveRequest(objective=f"Analytics W17 for brand {B}", brand_id=B, platform="analytics",
                            channel_id="analytics", format=variant or "w17", analytics=params)


def _run_w17(reg, req, rules):
    ctx = ta._ctx(req)
    if rules is not None:
        ctx = _with(ctx, "link_rules", {"available": True, "rules": {
            k: {"entry_id": f"e-{k}", "links_allowed": v} for k, v in rules.items()}})
    plan = Planner(reg).plan(normalize(req), ctx)
    assert validate_plan(plan, reg).valid, validate_plan(plan, reg).errors
    prior: dict = {}
    for s in plan.steps:
        impl = reg.implementation(s.role_id, s.capability_id, "W17")
        rt = FakeRT(impl.tools)
        res = impl.handler(rt, impl.input_model.model_validate(ap.step_inputs(plan, s, ctx, prior, SELF)))
        assert set(rt.used) <= set(s.allowed_tools)
        prior[s.step_id] = res.output.model_dump(mode="json")
    st, fields, _ = ap.finalize_analytics(ta.FakeBrain(), ta._row(req), plan, prior)
    return plan, [prior[f"s{i}"] for i in range(1, 6)], st, fields


def test_w17_variant_full_plan_is_sealed_and_chained(reg):
    events = [ta.ev("c1"), ta.ev("o1", "verified_outcome", at="2026-12-02T12:00:00.000Z"),
              ta.ev("g1", tag="yt-gclid-1")]
    plan, outs, st, fields = _run_w17(reg, _w17_req(events), {"youtube": True})
    assert [s.capability_id for s in plan.steps] == ["C122", "C045", "C127", "C126", "C050"] and chain_ok(outs)
    assert st == "AWAITING_APPROVAL" and fields["result"]["attribution"][0]["status"] == "ATTRIBUTED_TAGGED_LINK"
    assert any(x["event_id"] == "g1" and x["kind"] == "REJECTED" for x in fields["result"]["rejection_log"])
    plan, outs, st, fields = _run_w17(reg, _w17_req(events), None)  # no ACTIVE link rule: nothing verified
    assert st == "AWAITING_APPROVAL" and chain_ok(outs)
    assert all(f["unlinked"] for f in outs[1]["facts"])  # step 2 consumed the unlinked events
    assert fields["result"]["attribution"][0]["status"] == "UNATTRIBUTED"
    plan, outs, st, fields = _run_w17(reg, _w17_req(events, None), None)  # default plan: unchanged behaviour
    assert [s.capability_id for s in plan.steps][0] == "C125"
    assert fields["result"]["attribution"][0]["status"] == "ATTRIBUTED_TAGGED_LINK"


# ---- request paths -------------------------------------------------------------------------------------------------
class _Fake:
    def __init__(self):
        self.seen: dict = {}

    def submit(self, p, req, key, corr):
        self.seen.update(req=req, key=key)
        return True, {}


def test_submit_paths_use_the_variant_as_format():
    from brain_nexus.agents.central_brain.service import CentralBrain

    for fmt in ("cta_copy_placement", "conversion_ingestion", "attribution_privacy"):
        f = _Fake()
        params = B6FParams.model_validate({"workflow": "W15", "w15": {**DATA["W15"], "variant": fmt}})
        CentralBrain.submit_b6f(f, None, B, params, "k1", "c1")  # type: ignore[arg-type]
        assert f.seen["req"].format == fmt and f.seen["key"] == "b6f-w15:k1"
    f = _Fake()
    tagged = ta._params("W17", variant="link_tag_validation")
    CentralBrain.submit_analytics(f, None, B, tagged, "k2", "c1")  # type: ignore[arg-type]
    assert f.seen["req"].format == "link_tag_validation" and f.seen["key"] == "analytics-w17:k2"
    CentralBrain.submit_analytics(f, None, B, ta._params("W17"), "k3", "c1")  # type: ignore[arg-type]
    assert f.seen["req"].format == "w17" and f.seen["req"].analytics.variant is None
    for wf in ("W16", "W18"):
        with pytest.raises(ValidationError):
            ta._params(wf, variant="link_tag_validation", **({"source_execution_ids": [ta.OTHER]} if wf == "W18"
                                                              else {}))
    with pytest.raises(ValidationError):
        AnalyticsParams(workflow="W17", trigger="verified_outcome", window_start_at=W0, window_end_at=W1,
                        variant="tagging")
    with pytest.raises(ValueError):
        B6FParams.model_validate({"workflow": "W15", "w15": {**DATA["W15"], "variant": "instagram_cta"}})


def test_link_rule_facts_fail_closed(reg):
    class Broken:
        class db:  # noqa: N801
            @staticmethod
            @contextmanager
            def scoped(t, b=None):
                raise RuntimeError("registry unreadable")
                yield  # pragma: no cover

    assert ap.s6b_link_rules(Broken(), None, B, {"youtube"}) == {"available": False, "rules": {}}
    assert ap.s6b_link_rules(Broken(), T, B, {"youtube"}) == {"available": False, "rules": {}}
    req = _w17_req([ta.ev("c1")])
    ctx = ta._ctx(req)  # no link_rules item at all: step 1 still receives an explicit empty rule set
    plan = Planner(reg).plan(normalize(req), ctx)
    inputs = ap.step_inputs(plan, plan.steps[0], ctx, {}, SELF)
    assert inputs["link_rules"] == {} and inputs["disabled_platforms"] == []
    default = Planner(reg).plan(normalize(_w17_req([ta.ev("c1")], None)), ctx)
    assert "link_rules" not in ap.step_inputs(default, default.steps[0], ctx, {}, SELF)  # default inputs unchanged
