"""Batch 8 lane E: W13 SEO and W15 journey format variants, native analytics / feedback interfaces.

Each handler gate as a negative test, routing (variant for exactly one step; default plans unchanged; disabled
platforms never route), full plans through the step builder and finalize, and the analytics source defaults.
Pure tests: no Postgres, no Temporal, no network, no provider.
"""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import b6f_pipeline as bp
from brain_nexus.agents.central_brain import skills_b8e_journey as bj
from brain_nexus.agents.central_brain import skills_b8e_seo as bs
from brain_nexus.agents.central_brain.b6f_params import PLATFORM, B6FParams
from brain_nexus.agents.central_brain.contracts import ObjectiveRequest, StepDisposition
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import B6F_PLATFORM, STEP_CAPABILITY, Planner, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.analytics.native_b8e import (
    DisabledFeedbackSource,
    DisabledNativeAnalytics,
    FeedbackItem,
    NativeAnalyticsRefused,
    NativeMetric,
    RealPlatformAnalytics,
    SyntheticFeedbackSource,
    SyntheticNativeAnalytics,
    anonymize,
)
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests.test_cb_b6f_pipeline import AS_OF, DATA, SELF, B, FakeBrain, FakeRT, T, _ctx

SCOPE = {"tenant_id": T, "brand_id": B, "property_id": None}
GSC = "GSC web search, 28d"
ALL = bs.B8E_SEO_IMPLEMENTATIONS + bj.B8E_JOURNEY_IMPLEMENTATIONS


@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _h(cap, inp):
    impl = next(i for i in ALL if i.capability_id == cap)
    out = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(inp)).output
    assert out.synthetic is True and out.applied is False and out.published is False and out.capability_id == cap
    return out


def _page(url, **kw):
    return {"url": url, "owned": True, "status_code": 200, "robots_allowed": True, "source": "synthetic", **kw}


# ---- W13 handlers --------------------------------------------------------------------------------------------
def test_c076_overlap_review_without_harm_inference():
    q = [{"query": "Tax saving tips", "definition": GSC, "source": "synthetic", "page": "https://own.example/a"},
         {"query": "tax saving  tips", "definition": GSC, "source": "synthetic", "page": "https://own.example/b"},
         {"query": "tax filing", "definition": GSC, "source": "synthetic", "page": "https://own.example/c"},
         {"query": "tax filing", "definition": "manual panel", "source": "manual"}]
    out = _h("C076", {"scope": SCOPE, "queries": q})
    st = {(r["cluster_key"], r["definition"]): r for r in out.rows}
    assert st[("tax saving tips", GSC)]["status"] == "OVERLAP_REVIEW"
    assert st[("tax filing", GSC)]["status"] == "SINGLE_PAGE"
    assert st[("tax filing", "manual panel")]["status"] == "PAGE_UNKNOWN"  # definitions never merged
    assert all(r["harm_inferred"] is False and r["rank_claim"] is None for r in out.rows)
    assert _h("C076", {"scope": SCOPE, "queries": []}).status == "HELD"


def test_c069_sitemap_owned_indexable_valid_xml_not_submitted():
    pages = [_page("https://own.example/a", lastmod="2026-12-01"),
             _page("https://own.example/b", noindex=True, in_sitemap=True),
             _page("https://own.example/c", canonical="https://own.example/a"),
             _page("https://own.example/d", status_code=None),
             _page("https://own.example/e", lastmod="2026-02-30"),
             {**_page("https://other.example/x"), "owned": False}]
    out = _h("C069", {"scope": SCOPE, "pages": pages, "prior_sha256": None})
    sm = out.rows[-1]
    assert sm["kind"] == "sitemap" and sm["submitted"] is False and sm["url_count"] == 2
    assert "<loc>https://own.example/a</loc><lastmod>2026-12-01</lastmod>" in sm["xml"]
    assert "own.example/e</loc></url>" in sm["xml"] and "2026-02-30" not in sm["xml"]  # invalid date omitted
    assert "other.example" not in sm["xml"] and "own.example/b" not in sm["xml"]
    by = {r["url"]: r for r in out.rows[:-1]}
    assert by["https://own.example/d"]["include"] is False  # unknown status: fail closed
    assert by["https://own.example/c"]["exclusion_reason"] == "not self-canonical"
    assert any("listed in the current sitemap" in f for f in out.findings)


def test_c071_structured_data_visible_facts_no_fabricated_ratings():
    items = [{"type": "Article", "properties": ["headline", "author"], "visible_properties": ["headline", "author"],
              "json_valid": True},
             {"type": "Product", "properties": ["name", "aggregateRating"], "visible_properties": ["name"],
              "json_valid": True},
             {"type": "FAQPage", "properties": ["mainEntity"], "visible_properties": [], "json_valid": True},
             {"type": "HowTo", "properties": [], "json_valid": False},
             {"type": "Event", "properties": ["name"], "visible_properties": ["name"]}]
    out = _h("C071", {"scope": SCOPE, "pages": [_page("https://own.example/a", schema_items=items)],
                      "prior_sha256": None})
    d = {i["type"]: i["decision"] for i in out.rows[0]["items"]}
    assert d == {"Article": "SYNTAX_OK_ELIGIBILITY_UNVERIFIED", "Product": "REFUSED_FABRICATED_RATING",
                 "FAQPage": "REFUSED_NOT_VISIBLE", "HowTo": "INVALID_SYNTAX", "Event": "UNKNOWN_SYNTAX"}
    assert all(i["rich_result_guaranteed"] is False and i["eligible"] is None for i in out.rows[0]["items"])


def test_c074_page_experience_failures_and_unknowns():
    pages = [_page("https://own.example/a", viewport_meta=False, layout_overflow=True, cta_accessible=False,
                   blocked_resources=2, page_weight_kb=900),
             _page("https://own.example/b", viewport_meta=True, layout_overflow=False, cta_accessible=True,
                   blocked_resources=0),
             _page("https://own.example/c")]
    out = _h("C074", {"scope": SCOPE, "pages": pages, "prior_sha256": None})
    st = {r["url"]: r for r in out.rows}
    assert st["https://own.example/a"]["status"] == "FAIL" and len(st["https://own.example/a"]["failures"]) == 4
    assert st["https://own.example/b"]["status"] == "NO_FAILURE_OBSERVED"
    assert st["https://own.example/c"]["status"] == "UNKNOWN"  # never a pass when not observed
    assert all(r["threshold"] is None for r in out.rows)


def _links(url, **kw):
    return {"url": url, "title": "Guide", "cluster_key": "k", "inbound_internal_links": 1, "breadcrumb": True, **kw}


def test_c072_image_seo_alt_stuffing_rights():
    imgs = [{"src": "https://own.example/i/IMG_1234.jpg", "alt": None, "licensed": True},
            {"src": "https://own.example/i/tax-chart.png", "alt": "tax tax tax chart tax", "licensed": True},
            {"src": "https://own.example/i/rates.png", "alt": "Rate table for 2026", "licensed": None, "bytes": 5},
            {"src": "https://own.example/i/x.png", "alt": "ok", "licensed": False}]
    out = _h("C072", {"scope": SCOPE, "pages": [_links("https://own.example/a", images=imgs),
                                                _links("https://own.example/n", images=imgs[:1])],
                      "non_indexable": ["https://own.example/n"], "prior_sha256": None})
    d = {r["src"].rsplit("/", 1)[-1]: r for r in out.rows}
    assert len(out.rows) == 4  # the non-indexable page is left out
    assert d["IMG_1234.jpg"]["problems"] == ["missing alt text", "non-descriptive file name"]
    assert d["tax-chart.png"]["problems"] == ["keyword stuffing in alt text"]
    assert d["rates.png"]["decision"] == "HELD_RIGHTS_UNKNOWN" and out.status == "HELD"
    assert d["x.png"]["decision"] == "REFUSED_UNLICENSED"


def test_c073_video_pages_eligibility_and_duplicates():
    v = {"video_id": "v1", "approved": True, "visible_on_page": True, "has_supporting_text": True, "thumbnail": True,
         "upload_date": "2026-11-01"}
    pages = [_links("https://own.example/a", video=v), _links("https://own.example/b", video=v),
             _links("https://own.example/c", video={**v, "video_id": "v2", "approved": False}),
             _links("https://own.example/d", video={**v, "video_id": "v3", "visible_on_page": False,
                                                    "has_supporting_text": False})]
    out = _h("C073", {"scope": SCOPE, "pages": pages, "prior_sha256": None})
    d = {r["url"]: r for r in out.rows}
    assert any("consolidate" in p for p in d["https://own.example/a"]["problems"])
    assert d["https://own.example/c"]["decision"] == "REFUSED_UNAPPROVED_VIDEO"
    assert d["https://own.example/d"]["decision"] == "INELIGIBLE"
    assert "thin page: no useful supporting text" in d["https://own.example/d"]["problems"]
    assert all(r["indexing_checked"] is False for r in out.rows)


def test_c075_freshness_needs_genuine_reason():
    pages = [_links("https://own.example/a", expires_at="2026-06-30"),
             _links("https://own.example/b", source_facts_changed=True, update_reason="2026 slab rates changed"),
             _links("https://own.example/c", source_facts_changed=False, expires_at="2027-12-31"),
             _links("https://own.example/d")]
    out = _h("C075", {"scope": SCOPE, "pages": pages, "prior_sha256": None, "as_of": AS_OF})
    d = {r["url"]: r["decision"] for r in out.rows}
    assert d == {"https://own.example/a": "HELD_NO_GENUINE_UPDATE_REASON", "https://own.example/b": "UPDATE_PROPOSED",
                 "https://own.example/c": "CURRENT", "https://own.example/d": "UNKNOWN_FACT_STATUS"}
    assert all(r["preserve_history"] and not r["date_only_refresh"] for r in out.rows)
    with pytest.raises(ValueError):  # the builder's run date is required
        _h("C075", {"scope": SCOPE, "pages": pages, "prior_sha256": None, "as_of": ""})


# ---- W15 handlers --------------------------------------------------------------------------------------------
def test_c059_playlists_approved_active_only():
    st = [{"stage_id": "s1", "asset_ref": "a1", "video_id": "v1", "theme": "tax", "library_approved": True,
           "asset_active": True, "next_stage_ids": ["s2", "s3"]},
          {"stage_id": "s2", "asset_ref": "a2", "video_id": "v2", "theme": "tax", "library_approved": True,
           "asset_active": True},
          {"stage_id": "s3", "asset_ref": "a3", "video_id": "v3", "theme": "tax", "library_approved": False},
          {"stage_id": "s4", "asset_ref": "a4", "video_id": "v4", "theme": "tax", "library_approved": True},
          {"stage_id": "s5", "asset_ref": "a5", "requires_signup_to_continue": True}]
    out = _h("C059", {"scope": SCOPE, "stages": st})
    d = {r["stage_id"]: r for r in out.rows}
    assert "s5" not in d  # C043 gate: forced lock-in removed
    assert d["s1"]["playlist"] == "tax" and d["s1"]["related"] == ["s2"]  # unapproved s3 not related
    assert d["s3"]["playlist"] is None and d["s4"]["playlist"] is None
    assert out.status == "HELD" and any("not verified active" in h for h in out.holds)
    assert all(r["applied"] is False for r in out.rows)


def test_c060_end_screen_shorts_eligibility_disclosure():
    base = {"label": "Watch the full guide", "url": "https://own.example/g", "surface": "end_screen",
            "video_format": "long", "account_feature_eligible": True}
    ctas = [{"cta_id": "ok", **base},
            {"cta_id": "short", **base, "video_format": "short"},
            {"cta_id": "unk", **base, "account_feature_eligible": None},
            {"cta_id": "disc", **base, "disclosure_required": True},
            {"cta_id": "nosurf", **{k: v for k, v in base.items() if k != "surface"}},
            {"cta_id": "dec", **base, "label": "Guaranteed returns, act now"}]
    out = _h("C060", {"scope": SCOPE, "matched_cta_ids": [c["cta_id"] for c in ctas],
                      "allowed_hosts": ["own.example"], "ctas": ctas, "prior_sha256": None})
    d = {r["cta_id"]: r for r in out.rows}
    assert d["ok"]["qa"] == "PASS" and all(r["placed"] is False for r in out.rows)
    assert all(d[k]["qa"] == "FAIL" for k in ("short", "unk", "disc", "nosurf", "dec"))
    assert any("Shorts link limitation" in p for p in d["short"]["problems"])
    assert out.status == "HELD" and any("unk" in h for h in out.holds)


def _snap(platform, metrics=(), tenant=T, brand=B):
    src = SyntheticNativeAnalytics(tenant, brand, {platform: tuple(metrics)}) if metrics else DisabledNativeAnalytics()
    return src.snapshot(T, B, platform).model_dump(mode="json")


def test_c062_youtube_diagnostics_unavailable_by_default_segments_separate():
    inp = {"scope": SCOPE, "stage_order": [], "events": [], "prior_sha256": None, "native": _snap("youtube")}
    out = _h("C062", inp)
    metric_rows = [r for r in out.rows if "metric" in r]
    assert metric_rows and all(r["status"] == "UNAVAILABLE" and r["value"] is None for r in metric_rows)
    assert {r["segment"] for r in metric_rows} == {"short", "long", "live", "community"}
    ms = [NativeMetric(metric="views", value=120.0, segment="short", definition="public play count, 28d",
                       synthetic=True),
          NativeMetric(metric="impressions", value=None, segment="long", definition="impressions, 28d",
                       synthetic=True),
          NativeMetric(metric="subscriber_value_score", value=3.0, segment="long", definition="derived",
                       synthetic=True)]
    out = _h("C062", {**inp, "native": _snap("youtube", ms)})
    d = {(r.get("segment"), r.get("metric")): r for r in out.rows}
    assert d[("short", "views")]["status"] == "SYNTHETIC" and d[("long", "views")]["status"] == "UNAVAILABLE"
    assert d[("long", "impressions")]["status"] == "UNKNOWN"  # exposed without value: never zero
    assert out.rows[-1]["segments_merged"] is False and out.rows[-1]["public_play_count_is_engaged_views"] is False
    assert any("no derived/unapproved metric" in f for f in out.findings)
    foreign = {**inp, "native": {**_snap("youtube"), "brand_id": "brand-other"}}
    assert _h("C062", foreign).status == "HELD"  # scope mismatch


def test_c103_whatsapp_review_never_assumes_impressions_or_clicks():
    out = _h("C103", {"scope": SCOPE, "stage_order": [], "events": [], "prior_sha256": None,
                      "native": _snap("whatsapp")})
    d = {r.get("metric"): r for r in out.rows}
    assert d["impressions"]["status"] == d["link_clicks"]["status"] == "NOT_EXPOSED_NOT_ASSUMED"
    assert d["followers"]["status"] == "UNAVAILABLE" and out.rows[-1]["rank_claim"] is None
    wrong = _h("C103", {"scope": SCOPE, "stage_order": [], "events": [], "prior_sha256": None,
                        "native": _snap("youtube")})
    assert wrong.status == "HELD"  # a YouTube snapshot is never read as WhatsApp


# ---- interfaces ----------------------------------------------------------------------------------------------
def test_native_sources_default_disabled_real_refuses_fixtures_scoped_and_synthetic():
    assert DisabledNativeAnalytics().snapshot(T, B, "youtube").coverage == "NONE"
    with pytest.raises(NativeAnalyticsRefused):
        RealPlatformAnalytics().snapshot(T, B, "youtube")
    m = NativeMetric(metric="views", value=1.0, definition="d", synthetic=True)
    with pytest.raises(NativeAnalyticsRefused):
        SyntheticNativeAnalytics(T, B, {"youtube": (m,)}).snapshot(T, "brand-other", "youtube")
    with pytest.raises(ValueError):
        SyntheticNativeAnalytics(T, B, {"youtube": (m.model_copy(update={"synthetic": False}),)})
    assert DisabledFeedbackSource().snapshot(T, B, "whatsapp").coverage == "NONE"
    fb = SyntheticFeedbackSource(T, B, {"whatsapp": (FeedbackItem(kind="question", text="q", count=3,
                                                                  synthetic=True),)})
    assert fb.snapshot(T, B, "whatsapp").coverage == "SYNTHETIC"
    with pytest.raises(NativeAnalyticsRefused):
        fb.snapshot("tenant-b", B, "whatsapp")
    txt, n = anonymize("mail a@b.co or +91 98765 43210, ping @someone https://x.example/p")
    assert n == 4 and "@" not in txt and "98765" not in txt


# ---- routing and full plans ----------------------------------------------------------------------------------
VARIANTS = [(w, i, f, c) for m in (bs.FORMAT_VARIANTS, bj.FORMAT_VARIANTS) for (w, i), by in m.items()
            for f, c in by.items()]


@pytest.mark.parametrize("wf,idx,fmt,cap", VARIANTS)
def test_variant_routes_exactly_one_step(reg, wf, idx, fmt, cap):
    planner = Planner(reg)
    for st in reg.workflows[wf].steps:
        d = planner.route(wf, st.index, st.owner_id, B6F_PLATFORM[wf], fmt)
        want = cap if st.index == idx else STEP_CAPABILITY[(wf, st.index)]
        assert d.capability_id == want and d.authorized, (wf, st.index, fmt)
        default = planner.route(wf, st.index, st.owner_id, B6F_PLATFORM[wf], wf.lower())
        assert default.capability_id == STEP_CAPABILITY[(wf, st.index)]


def test_disabled_platform_capabilities_never_route(reg):
    planner = Planner(reg)
    for wf in ("W13", "W15"):
        for st in reg.workflows[wf].steps:
            for fmt in (None, wf.lower(), *(f for w, _, f, _ in VARIANTS if w == wf)):
                d = planner.route(wf, st.index, st.owner_id, B6F_PLATFORM[wf], fmt)
                if d.capability_id:
                    assert reg.capabilities[d.capability_id].platform not in (
                        "Instagram", "Facebook", "X", "Telegram"), (wf, st.index, fmt)
    for i in ALL:
        assert set(i.tools) <= set(reg.agents[i.role_id].allowed_tools)
        assert all((i.role_id, i.capability_id, w) in reg.mappings for w in i.workflows)
        assert reg.executable_pair(i.role_id, i.capability_id) and not i.uses_provider


def _run_variant(reg, wf, data, fmt, brain_attr=None):
    params = B6FParams.model_validate({"workflow": wf, wf.lower(): {**data, "variant": fmt}})
    req = ObjectiveRequest(objective=f"{wf} evidence run for brand {B}", brand_id=B, platform=PLATFORM[wf],
                           channel_id=PLATFORM[wf], format=fmt, b6f=params)
    ctx = _ctx(reg, req)
    plan = Planner(reg).plan(normalize(req), ctx)
    assert validate_plan(plan, reg).valid, validate_plan(plan, reg).errors
    prior: dict = {}
    for s in plan.steps:
        assert s.disposition is StepDisposition.EXECUTE
        impl = reg.implementation(s.role_id, s.capability_id, wf)
        rt = FakeRT(impl.tools)
        res = impl.handler(rt, impl.input_model.model_validate(bp.step_inputs(plan, s, ctx, prior, SELF)))
        prior[s.step_id] = res.output.model_dump(mode="json")
    brain = FakeBrain(reg)
    row = {"execution_id": SELF, "tenant_id": T, "brand_id": B, "property_id": None, "actor_id": "user:ops",
           "objective": req.model_dump(mode="json")}
    st, fields, _ = bp.finalize_b6f(brain, row, plan, prior)
    return plan, prior, st, fields, brain, ctx


@pytest.mark.parametrize("wf,idx,fmt,cap", VARIANTS)
def test_variant_full_plan_is_sealed_and_held(reg, wf, idx, fmt, cap):
    plan, prior, st, fields, brain, ctx = _run_variant(reg, wf, DATA[wf], fmt)
    caps = [s.capability_id for s in plan.steps]
    assert caps[idx - 1] == cap
    assert st == "HELD" and brain.inserts == []  # W13 step 5 / W15 registries always hold for a human
    res = fields["result"]
    assert res["applied"] is False and res["published"] is False and res["acceptance_evidence"] is False
    if cap in bj.NATIVE_PLATFORM:
        assert ctx.get("native_analytics").value["coverage"] == "NONE"  # default source: nothing fetched


def test_default_runs_have_no_native_context_and_same_capabilities(reg):
    from brain_nexus.tests.test_cb_b6f_pipeline import _req

    for wf in ("W13", "W15"):
        ctx = _ctx(reg, _req(wf))
        assert ctx.get("native_analytics") is None
        plan = Planner(reg).plan(normalize(_req(wf)), ctx)
        assert [s.capability_id for s in plan.steps] == [STEP_CAPABILITY[(wf, s.workflow_step_index)]
                                                         for s in plan.steps]


def test_native_context_uses_the_brain_source_in_scope(reg):
    ms = (NativeMetric(metric="followers", value=10.0, definition="channel followers", synthetic=True),)

    class P:
        class scope:  # noqa: N801
            tenant_id = T

    brain = FakeBrain(reg)
    brain.native_analytics = SyntheticNativeAnalytics(T, B, {"whatsapp": ms})
    params = B6FParams.model_validate({"workflow": "W15", "w15": {**DATA["W15"], "variant": "whatsapp_channel_review"}})
    req = ObjectiveRequest(objective=f"W15 evidence run for brand {B}", brand_id=B, platform="journey",
                           channel_id="journey", format="whatsapp_channel_review", b6f=params)
    items = {i.key: i for i in bp.b6f_context(brain, P(), req)}
    assert items["native_analytics"].value["coverage"] == "SYNTHETIC"
    brain.native_analytics = RealPlatformAnalytics()
    items = {i.key: i for i in bp.b6f_context(brain, P(), req)}
    assert items["native_analytics"].value["coverage"] == "NONE"
    assert "refused" in items["native_analytics"].value["reason"]


def test_submit_b6f_uses_the_variant_as_format():
    from brain_nexus.agents.central_brain.service import CentralBrain

    seen = {}

    class Fake:
        def submit(self, p, req, key, corr):
            seen["req"], seen["key"] = req, key
            return True, {}

    params = B6FParams.model_validate({"workflow": "W13", "w13": {**DATA["W13"], "variant": "sitemap"}})
    CentralBrain.submit_b6f(Fake(), None, B, params, "k1", "c1")  # type: ignore[arg-type]
    assert seen["req"].format == "sitemap" and seen["key"] == "b6f-w13:k1"
    params = B6FParams.model_validate({"workflow": "W13", "w13": DATA["W13"]})
    CentralBrain.submit_b6f(Fake(), None, B, params, "k2", "c1")  # type: ignore[arg-type]
    assert seen["req"].format == "w13"
    with pytest.raises(ValueError):
        B6FParams.model_validate({"workflow": "W13", "w13": {**DATA["W13"], "variant": "instagram_reel"}})


# ---- routing proposals: sandbox profile default ON, staging/production always OFF ---------------------------
def test_routing_proposals_on_in_sandbox_profile_only():
    from brain_nexus.config import routing_proposals as rp

    both = {"RP-W21-DOMAIN-PROMPT-REVIEW", "RP-W08-W09-DESCRIPTION-REFERENCES"}
    assert rp.enabled_proposals({"BN_ENV": "dev"}) == rp.SANDBOX_DEFAULT_ON == rp.enabled_proposals(
        {"BN_ENV": "development"}) == {"RP-W21-DOMAIN-PROMPT-REVIEW"}
    assert rp.enabled_proposals({"BN_ENV": "dev", rp.ENV_VAR: ",".join(both)}) == both  # W08/W09: opt-in
    assert rp.enabled_proposals({"BN_ENV": "dev", rp.ENV_VAR: ""}) == frozenset()  # explicit off wins
    assert rp.enabled_proposals({"BN_ENV": "dev", rp.ENV_VAR: "RP-W21-DOMAIN-PROMPT-REVIEW"}) == {
        "RP-W21-DOMAIN-PROMPT-REVIEW"}
    for profile in ("staging", "production"):  # never, even when requested, until ADR acceptance
        assert rp.enabled_proposals({"BN_ENV": profile}) == frozenset()
        assert rp.enabled_proposals({"BN_ENV": profile, rp.ENV_VAR: ",".join(both)}) == frozenset()
    assert rp.enabled_proposals({"BN_ENV": "test"}) == frozenset() == rp.enabled_proposals({})
    assert all(p.status == "PROPOSED" for p in rp.PROPOSALS.values())
    from brain_nexus.agents.central_brain import planner, service

    assert planner._b7d_enabled is rp.enabled_proposals and service._b7d_enabled is rp.enabled_proposals
