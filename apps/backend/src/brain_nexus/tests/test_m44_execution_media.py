"""Mission 44: provider orders, cost and retrieved knowledge on the execution graph (pure; no database, no network)."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from brain_nexus.media import run_requests as rr
from brain_nexus.media.output_class import overall
from brain_nexus.workflows import execution_graph as eg
from brain_nexus.workflows import execution_media as em

T = datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc)
SHA = "a" * 64


def link(need="art:hero", role="artwork", sha=SHA, provider="openai", **route):
    return {"request_key": "k", "provider_id": provider, "need_id": need, "role": role, "asset_sha256": sha, "ordered_at": T,
            "route": {"engine": "openai_image", "reasons": ["the Super Admin chose it"],
                      "passed_over": [{"engine": "own", "reason": "no real picture"}], **route}}


def use(kind, cost=None, est=40_000, synthetic=False):
    return {"kind": kind, "model_id": "image-model", "estimate_microcredits": est, "input_units": None, "output_units": 1,
            "cost_microcredits": cost, "cost_status": "KNOWN" if cost is not None else None, "synthetic": synthetic,
            "created_at": T}


def graph(requests):
    row = {"status": "PREPARED", "objective": {}, "created_at": T, "result": {"run_status": "COMPLETED", "stages": [
        {"key": k, "status": "PASS", "media": [{"asset_sha256": SHA, "mime_type": "image/png"}] if k == "image_generation" else [],
         "provenance": {"provider_id": "mock"}, "cost": {"provider_requests": 1, "real_requests": 0}}
        for k in eg.STAGE_INFO]}}
    g = eg.production_graph(row)
    em.enrich(g, {"files": {SHA: {"mime_type": "image/png", "asset_role": "provider_artwork_image", "synthetic": False,
                                  "output": "development_test"}},
                  "requests": requests, "research": [{"title": "Chart basics", "item_id": "i", "source_label": "Handbook",
                                                      "level": "shared", "usage": "cited", "freshness": "current",
                                                      "synthetic": True}]}, client=False)
    return g


def test_an_order_says_what_was_chosen_why_and_what_it_cost():
    r = rr._request(link(), [use("RESERVED"), use("SETTLED", 38_000)], {})
    assert (r["state"], r["cost_microcredits"], r["reserved_microcredits"], r["model"]) == (
        "completed", 38_000, 40_000, "image-model")
    assert r["reasons"] == ["the Super Admin chose it"] and r["passed_over"][0]["engine"] == "own" and r["real"]


def test_an_unclear_charge_and_a_failed_order_are_told_apart():
    unclear = rr._request(link(sha=None), [use("RESERVED"), use("UNCERTAIN")], {})
    assert unclear["state"] == "held" and unclear["cost_microcredits"] is None and "checked" in unclear["note"]
    failed = rr._request(link(sha=None), [use("RESERVED"), use("RELEASED")], {})
    assert failed["state"] == "failed" and failed["cost_microcredits"] == 0
    # the run's own record of the need wins over the meter: a paid clip that is still being made is not finished
    assert rr._request(link(), [use("SETTLED", 5)], {"status": "RENDERING"})["state"] == "running"


def test_orders_are_steps_of_their_own_and_the_total_counts_them_once():
    paid = rr._request(link(), [use("RESERVED"), use("SETTLED", 38_000)], {})
    unclear = rr._request(link("say:u01", "narration", None, "elevenlabs"), [use("RESERVED", est=9_000), use("UNCERTAIN")], {})
    g = graph([paid, unclear])
    by = g.by_id()
    assert ("q-0", "image_generation") in g.edges and ("q-1", "voiceover") in g.edges
    art = by["image_generation"].brief()
    assert art["origin"] == "real" and art["made_with"] == "openai · image-model" and art["cost_microcredits"] == 38_000
    assert art["preview_sha256"] == SHA and by["voiceover"].brief()["cost_microcredits"] is None
    t = eg.totals(g)
    assert (t["real_requests"], t["cost_microcredits"], t["reserved_microcredits"], t["without_cost"]) == (2, 38_000, 9_000, 1)
    assert t["by_provider"] == [{"provider": "elevenlabs", "requests": 1, "cost_microcredits": None},
                                {"provider": "openai", "requests": 1, "cost_microcredits": 38_000}]
    assert by["research"].detail["sources"][0]["key"] == "Chart basics"
    file = by["image_generation"].detail["assets"][0]
    assert file["output"] == "development_test" and file["synthetic"] is False


def test_a_run_without_a_real_order_reports_no_cost_instead_of_zero():
    g = graph([])
    t = eg.totals(g)
    assert t["real_requests"] == 0 and t["cost_microcredits"] is None and t["by_provider"] == []
    assert {n.brief()["cost_microcredits"] for n in g.nodes} == {None}


def test_a_client_never_gets_providers_reasons_or_costs():
    row = {"status": "PREPARED", "objective": {}, "created_at": T, "result": {"run_status": "COMPLETED", "stages": [
        {"key": "image_generation", "status": "PASS", "provenance": {"provider_id": "openai", "model_id": "m9", "kind": "real"},
         "cost": {"real_requests": 1, "real_spent_microcredits": 777}, "media": [{"asset_sha256": SHA}]}]}}
    g = eg.production_graph(row, client=True)
    em.enrich(g, {"files": {}, "requests": [], "research": []}, client=True)
    text = json.dumps([[n.brief(), n.detail] for n in g.nodes], default=str)
    assert "openai" not in text and "m9" not in text and "777" not in text
    assert g.by_id()["image_generation"].brief()["origin"] == "real"


def test_the_strictest_true_label_counts_for_several_files():
    assert overall(["sandbox", "development_test", "real_ai"]) == "development_test"
    assert overall(["sandbox", "real_ai", None]) == "real_ai" and overall([None]) is None
