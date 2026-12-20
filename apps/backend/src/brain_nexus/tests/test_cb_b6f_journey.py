"""Batch 6 lane F: W13 organic SEO diagnostics (analysis only; website scope HOLD) and W15 audience journey & CTA
(preparation only; step 6 prepare-only). Every handler gate as a negative test, the planner's pins and routing,
and the sealed chain. Pure tests: no Postgres, no Temporal, no network, no provider.
"""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import skills_b6f_journey as sj
from brain_nexus.agents.central_brain.planner import (
    B6F_PLATFORM,
    PREPARE_ONLY_STEPS,
    PUBLISH_ROLES,
    STEP_CAPABILITY,
    Planner,
)
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.agents.central_brain.skills_analytics import chain_ok
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

SCOPE = {"tenant_id": "tenant-a", "brand_id": "brand-f13", "property_id": None}
GSC = "GSC web search, 28d"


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


def _run(role, cap, wf, inp):
    impl = next(i for i in sj.B6F_JOURNEY_IMPLEMENTATIONS
                if (i.role_id, i.capability_id) == (role, cap) and wf in i.workflows)
    out = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(inp)).output
    assert out.synthetic is True and out.applied is False and out.published is False and out.workflow == wf
    return out


# ---- W13 ---------------------------------------------------------------------------------------------
def test_w13_s1_clusters_keep_definitions_no_rank_claim():
    q = [{"query": "tax saving tips", "impressions": 100, "avg_position": 3.2, "definition": GSC,
          "source": "search_console_export"},
         {"query": "best tax saving funds", "impressions": None, "definition": GSC, "source": "search_console_export"},
         {"query": "tax filing deadline", "impressions": 40, "definition": "manual panel", "source": "manual"}]
    out = _run("A23", "C064", "W13", {"scope": SCOPE, "queries": q})
    keys = {(r["cluster_key"], r["definition"]) for r in out.rows}
    assert keys == {("tax", GSC), ("tax", "manual panel")}  # one cluster per source definition, never merged
    gsc = next(r for r in out.rows if r["definition"] == GSC)
    assert gsc["impressions"] is None  # unknown stays unknown, never summed as zero
    assert all(r["rank_claim"] is None for r in out.rows)
    assert _run("A23", "C064", "W13", {"scope": SCOPE, "queries": []}).status == "HELD"


def test_w13_s2_backlog_owned_only_no_third_party_checks():
    pages = [{"url": "https://own.example/a", "owned": True, "status_code": 200, "robots_allowed": True,
              "in_sitemap": True, "source": "owned_site_audit_export"},
             {"url": "https://own.example/b", "owned": True, "status_code": 404, "source": "owned_site_audit_export"},
             {"url": "https://own.example/c", "owned": True, "status_code": 200, "noindex": True,
              "canonical": "https://own.example/a", "source": "owned_site_audit_export"},
             {"url": "https://own.example/d", "owned": True, "source": "manual"},
             {"url": "https://competitor.example/x", "owned": False, "status_code": 200, "source": "manual"}]
    out = _run("A24", "C068", "W13", {"scope": SCOPE, "pages": pages, "prior_sha256": "0" * 64})
    urls = {r["url"]: r for r in out.rows}
    assert "https://competitor.example/x" not in urls
    assert any("third-party" in f for f in out.findings)
    assert urls["https://own.example/a"]["issues"] == [] and urls["https://own.example/a"]["indexable"]
    assert urls["https://own.example/b"]["indexable"] is False
    assert set(urls["https://own.example/c"]["issues"]) == {"noindex directive",
                                                            "canonical points to https://own.example/a"}
    assert urls["https://own.example/d"]["issues"][0].startswith("UNKNOWN")


def test_w13_s3_change_plan_no_thin_duplicates_or_stuffing():
    pages = [{"url": "/hub", "title": "Tax guide", "cluster_key": "tax", "inbound_internal_links": 9,
              "breadcrumb": True},
             {"url": "/orphan", "title": "Tax slabs", "cluster_key": "tax", "inbound_internal_links": 0,
              "breadcrumb": False},
             {"url": "/dup", "title": "Tax guide", "cluster_key": "tax", "inbound_internal_links": 2,
              "breadcrumb": True},
             {"url": "/broken", "title": "Old", "cluster_key": "tax", "inbound_internal_links": 0, "breadcrumb": True}]
    out = _run("A25", "C070", "W13", {"scope": SCOPE, "pages": pages, "non_indexable": ["/broken"],
                                      "new_page_requests": [{"cluster_key": "tax", "title": "Tax rules"},
                                                            {"cluster_key": "gst", "title": "GST GST GST rates"},
                                                            {"cluster_key": "gst", "title": "GST rates"}],
                                      "prior_sha256": None})
    ch = [(r["change"], r.get("to") or r.get("url") or r.get("decision") or r.get("title")) for r in out.rows]
    assert ("add_internal_link", "/orphan") in ch and ("add_breadcrumb", "/orphan") in ch
    assert ("consolidate_duplicates", "tax guide") in ch and not any(x == "/broken" for _, x in ch)
    req = [r["decision"] for r in out.rows if r["change"] == "new_page_request"]
    assert req == ["REFUSED_DUPLICATE_CONSOLIDATE", "REFUSED_KEYWORD_STUFFING", "NEW_PAGE_PROPOSED"]
    assert all(r["applied"] is False for r in out.rows)


def test_w13_s4_no_paid_links_schemes_or_mass_outreach():
    cands = [{"candidate_id": f"c{i}", "target": "t", "kind": k, "in_approved_catalog": True}
             for i, k in enumerate(["editorial", "paid_link", "link_scheme", "fake_review", "mass_outreach",
                                    "traffic_purchase", "link_exchange"])]
    cands.append({"candidate_id": "c9", "target": "t", "kind": "resource_page"})
    out = _run("A26", "C077", "W13", {"scope": SCOPE, "candidates": cands, "prior_sha256": None})
    d = {r["candidate_id"]: r["decision"] for r in out.rows if "candidate_id" in r}
    assert d["c0"] == "OUTREACH_DRAFT" and d["c9"] == "HELD_NOT_IN_APPROVED_CATALOG"
    assert all(d[f"c{i}"] == "REFUSED_POLICY" for i in range(1, 7))
    assert out.rows[-1] == {"outreach_sent": 0, "mentions_verified": 0}


def test_w13_s5_action_scope_refuses_artificial_traffic_holds_website():
    acts = [{"action_id": "a1", "kind": "change_proposal"}, {"action_id": "a2", "kind": "deploy_to_site"},
            {"action_id": "a3", "kind": "buy_traffic"}, {"action_id": "a4", "kind": "bot_traffic"},
            {"action_id": "a5", "kind": "publish"}]
    out = _run("A41", "O41", "W13", {"scope": SCOPE, "actions": acts, "prior_sha256": None})
    d = {r["action_id"]: r["decision"] for r in out.rows}
    assert d == {"a1": "IN_SCOPE_PENDING_HUMAN", "a2": "HELD_WEBSITE_SCOPE",
                 "a3": "REFUSED_ARTIFICIAL_TRAFFIC_OR_CIRCUMVENTION", "a4": "REFUSED_ARTIFICIAL_TRAFFIC_OR_CIRCUMVENTION",
                 "a5": "HELD_WEBSITE_SCOPE"}
    assert out.status == "HELD" and all(r["approved"] is False for r in out.rows)


def test_w13_s6_followup_unknown_kept_no_causal_claim():
    rows = [{"key": "tax", "window": "before", "clicks": 10, "source": "search_console_export"},
            {"key": "tax", "window": "after", "clicks": 15, "source": "search_console_export"},
            {"key": "gst", "window": "after", "clicks": 4, "source": "synthetic"}]
    out = _run("A38", "C079", "W13", {"scope": SCOPE, "rows": rows, "design": "pre_post", "prior_sha256": None})
    r = {x["key"]: x for x in out.rows if "key" in x}
    assert r["tax"]["clicks_delta"] == 5 and r["gst"]["status"] == "UNKNOWN" and r["gst"]["synthetic_input"]
    assert out.rows[-1] == {"design": "pre_post", "causal_claim_allowed": False}
    assert any("no causal claim" in f for f in out.findings)
    ctl = _run("A38", "C079", "W13", {"scope": SCOPE, "rows": rows, "design": "controlled", "prior_sha256": None})
    assert ctl.rows[-1]["causal_claim_allowed"] is True


# ---- W15 ---------------------------------------------------------------------------------------------
def test_w15_s1_no_lock_in_hidden_commercial_or_identity_inference():
    st = [{"stage_id": "s1", "asset_ref": "a1", "next_stage_ids": ["s2", "s3", "s4", "s5"]},
          {"stage_id": "s2", "asset_ref": "a2", "requires_signup_to_continue": True},
          {"stage_id": "s3", "asset_ref": "a3", "commercial": True},
          {"stage_id": "s4", "asset_ref": "a4", "uses_identity_inference": True},
          {"stage_id": "s5", "asset_ref": "a5", "commercial": True, "disclosed": True}]
    out = _run("A33", "C043", "W15", {"scope": SCOPE, "stages": st})
    assert [r["stage_id"] for r in out.rows] == ["s1", "s5"] and out.rows[0]["next"] == ["s5"]
    assert {f.split(":")[0] for f in out.findings} == {"s2", "s3", "s4"}


def test_w15_s2_intent_mismatch_held_ineligible_refused():
    ctas = [{"cta_id": "c1", "stage_id": "s1", "destination_id": "d-guide", "destination_intent": "informational"},
            {"cta_id": "c2", "stage_id": "s1", "destination_id": "d-shop", "destination_intent": "commercial"},
            {"cta_id": "c3", "stage_id": "s1", "destination_id": "d-unknown", "destination_intent": "informational"},
            {"cta_id": "c4", "stage_id": "s9", "destination_id": "d-guide", "destination_intent": "informational"}]
    out = _run("A34", "C013", "W15", {"scope": SCOPE, "asset_intent": "informational", "stage_ids": ["s1"],
                                      "eligible_destinations": ["d-guide", "d-shop"], "ctas": ctas,
                                      "prior_sha256": None})
    assert [r["decision"] for r in out.rows] == ["INTENT_MATCHED", "HELD_INTENT_MISMATCH",
                                                 "REFUSED_INELIGIBLE_DESTINATION", "REFUSED_STAGE_REMOVED"]
    assert out.status == "HELD"


def test_w15_s3_qa_https_registry_deceptive_sensitive():
    ctas = [{"cta_id": "c1", "label": "Read the guide", "url": "https://own.example/guide"},
            {"cta_id": "c2", "label": "Guaranteed returns, act now", "url": "https://own.example/x"},
            {"cta_id": "c3", "label": "Sign up", "url": "http://own.example/s", "form_fields": ["email", "password"]},
            {"cta_id": "c4", "label": "Visit", "url": "https://evil.example/"}]
    out = _run("A35", "C121", "W15", {"scope": SCOPE, "matched_cta_ids": ["c1", "c2", "c3", "c4"],
                                      "allowed_hosts": ["own.example"], "ctas": ctas, "prior_sha256": None})
    r = {x["cta_id"]: x for x in out.rows}
    assert r["c1"]["qa"] == "PASS" and all(r[c]["qa"] == "FAIL" for c in ("c2", "c3", "c4"))
    assert any("deceptive" in p for p in r["c2"]["problems"])
    assert "not https" in r["c3"]["problems"] and any("sensitive" in p for p in r["c3"]["problems"])
    assert all(x["fetched"] is False for x in out.rows)


def test_w15_s4_regulated_and_unverified_held():
    items = [{"cta_id": "c1", "qa": "PASS", "destination_verified": True},
             {"cta_id": "c2", "qa": "PASS", "destination_verified": True, "regulated_destination": True},
             {"cta_id": "c3", "qa": "PASS"}, {"cta_id": "c4", "qa": "FAIL", "destination_verified": True}]
    out = _run("A41", "O41", "W15", {"scope": SCOPE, "items": items, "prior_sha256": None})
    assert [r["decision"] for r in out.rows] == ["APPROVAL_PROPOSED", "HELD_QUALIFIED_HUMAN",
                                                 "HELD_UNVERIFIED_DESTINATION", "REFUSED_QA_FAILED"]
    assert all(r["approved"] is False for r in out.rows) and out.status == "HELD"


def test_w15_s5_campaign_tags_only_consent_required():
    tags = [{"cta_id": "c1", "params": ["source", "medium", "campaign", "user_id", "device_id"]},
            {"cta_id": "c9", "params": ["source"]}]
    out = _run("A36", "C122", "W15", {"scope": SCOPE, "proposed_cta_ids": ["c1"], "consent_basis": "consent:v1",
                                      "tags": tags, "prior_sha256": None})
    r = {x["cta_id"]: x for x in out.rows}
    assert r["c1"]["params"] == ["campaign", "medium", "source"] and r["c1"]["refused_params"] == ["device_id",
                                                                                                    "user_id"]
    assert r["c9"]["decision"] == "REFUSED_CTA_NOT_PROPOSED" and all(x["live"] is False for x in out.rows)
    held = _run("A36", "C122", "W15", {"scope": SCOPE, "proposed_cta_ids": ["c1"], "consent_basis": None,
                                       "tags": tags, "prior_sha256": None})
    assert held.status == "HELD"


def test_w15_s6_route_reference_prepare_only():
    base = {"scope": SCOPE, "cta_id": "c1", "url": "https://own.example/guide", "platform": "youtube",
            "prior_sha256": None}
    ok = _run("A29", "C040", "W15", {**base, "platform_links_allowed": True})
    again = _run("A29", "C040", "W15", {**base, "platform_links_allowed": True})
    assert ok.rows[0]["decision"] == "REFERENCE_LOCKED" and ok.rows[0]["idempotency_key"] == again.rows[0][
        "idempotency_key"]
    assert ok.rows[0]["submitted"] is False and ok.rows[0]["scheduled"] is False
    assert _run("A29", "C040", "W15", {**base, "platform_links_allowed": None}).status == "HELD"
    assert _run("A29", "C040", "W15", {**base, "platform_links_allowed": False}).rows[0]["decision"] == "NO_CTA"
    assert _run("A29", "C040", "W15", {**base, "cta_id": None, "platform_links_allowed": True}).rows[0][
        "decision"] == "NO_CTA"
    impl = next(i for i in sj.B6F_JOURNEY_IMPLEMENTATIONS if i.capability_id == "C040")
    assert "A29" in PUBLISH_ROLES and PREPARE_ONLY_STEPS[("W15", 6)][0] == "C040"
    assert set(impl.tools) <= PREPARE_ONLY_STEPS[("W15", 6)][1]
    assert "authorized publishing adapter" not in impl.tools


def test_w15_s7_funnel_missing_tracking_unknown():
    out = _run("A38", "C127", "W15", {"scope": SCOPE, "stage_order": ["view", "click", "signup"],
                                      "events": [{"stage_id": "view", "count": 200, "source": "manual"},
                                                 {"stage_id": "signup", "count": 5, "source": "manual"}],
                                      "prior_sha256": None})
    r = {x["stage_id"]: x for x in out.rows if "stage_id" in x}
    assert r["click"]["status"] == "UNKNOWN" and r["signup"]["ratio_from_previous"] is None
    assert out.rows[-1] == {"causal_claim": False} and out.status == "NOT_GREEN"


# ---- planner / registry / chain ------------------------------------------------------------------------
@pytest.mark.parametrize("wf", ["W13", "W15"])
def test_every_step_routes_to_its_pinned_capability(reg, wf):
    planner = Planner(reg)
    for st in reg.workflows[wf].steps:
        d = planner.route(wf, st.index, st.owner_id, B6F_PLATFORM[wf])
        assert d.authorized and d.capability_id == STEP_CAPABILITY[(wf, st.index)], (wf, st.index)
        impl = reg.implementation(st.owner_id, d.capability_id, wf)
        assert impl is not None and not impl.uses_provider and impl.handler.__module__ == sj.__name__


def test_w15_publishing_step_not_executable_on_other_platforms_or_steps(reg):
    planner = Planner(reg)
    d = planner.route("W15", 6, "A29", "journey")
    assert any("prepare only" in r for r in d.restrictions)
    assert ("W15", 7) not in PREPARE_ONLY_STEPS  # only step 6 of A29 in W15 may execute


def test_w13_chain_is_sealed_and_linked():
    a = _run("A23", "C064", "W13", {"scope": SCOPE, "queries": [{"query": "tax", "definition": GSC,
                                                                 "source": "synthetic"}]})
    b = _run("A24", "C068", "W13", {"scope": SCOPE, "pages": [], "prior_sha256": a.sha256})
    c = _run("A25", "C070", "W13", {"scope": SCOPE, "pages": [], "prior_sha256": b.sha256})
    outs = [o.model_dump(mode="json") for o in (a, b, c)]
    assert chain_ok(outs)
    outs[1]["findings"] = ("tampered",)
    assert not chain_ok(outs)


def test_journey_tools_inside_allowlist_and_mapped(reg):
    for i in sj.B6F_JOURNEY_IMPLEMENTATIONS:
        assert set(i.tools) <= set(reg.agents[i.role_id].allowed_tools)
        assert all((i.role_id, i.capability_id, w) in reg.mappings for w in i.workflows)
        assert reg.executable_pair(i.role_id, i.capability_id)
