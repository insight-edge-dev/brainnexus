"""Mission 46 (CA44-C022 for W06, CA44-C023 for W07): two advisory creative results beside a finished run (DB-free).

The inputs come from the real steps of a W06 and a W07 plan. Whatever is missing, old or not approved is held with its
reason, and no plan knows either of them."""

from __future__ import annotations

import copy
from functools import lru_cache

import pytest

from brain_nexus.agents.central_brain import proposed_annex as pa
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner
from brain_nexus.agents.central_brain.runtime_paths import known_formats
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.agents.central_brain.skills_m46_advisory import OWN
from brain_nexus.tests import test_cb_standard_skills as ts
from brain_nexus.tests import test_cb_thinktank_skills as tt
from brain_nexus.tests import test_m40r_s6a_creative as t6

SCENES, LOOK = "RA-A18-C022-W06", "RA-A18-C023-W07"
STYLE = tt._ev("g2", "Colours", "background #FFFFFF, text #1F2933, primary #1F4E79. Typeface: Source Sans 3 (OFL 1.1).",
               kind="guideline")


@lru_cache(maxsize=1)
def reg():
    return default_registry()


def scenes_run():
    ctx, obj = ts._ctx(), ts._obj()
    plan, prior, _ = ts._run(reg(), ctx, obj)
    return plan, ctx, obj, prior


def look_run(evidence=(*tt.EVIDENCE, STYLE), **request):
    req = tt._req(**request)
    ctx = tt._ctx(req, evidence)
    ctx = ctx.model_copy(update={"items": (*ctx.items, ts._item("execution_constraints", {"format_limit_chars": 1000}))})
    plan, prior, held = tt._chain(reg(), req, ctx)
    assert held is None
    return plan, ctx, normalize(req), prior


def out_of(plan, prior, role):
    return prior[next(s.step_id for s in plan.steps if s.role_id == role)]


def ask(pid, run, change=None):
    """The advisory result; ``change`` edits a copy of what the run recorded."""
    plan, ctx, obj, prior = run
    prior = copy.deepcopy(prior)
    if change:
        change(plan, prior)
    brain = t6._brain()
    brain.registry = reg()
    a = pa.ANNEXES[pid]
    return pa.run_annex(brain, a, plan, ctx, obj, prior, "11111111-1111-4111-8111-111111111111",
                        pa.source_step(reg(), a, plan).step_id)


def held(pid, run, word, change=None):
    r = ask(pid, run, change)
    assert r["status"] == "HELD" and word in r["reason"] and "output" not in r, r
    return r


def test_the_reviewed_text_becomes_scenes_in_its_own_words():
    run = scenes_run()
    plan, _, _, prior = run
    text = out_of(plan, prior, "A28")
    r = ask(SCENES, run)
    out = r["output"]
    assert r["status"] == "NEEDS_REVIEW" and all(out["checks"].values()) and not any(out["issues"].values())
    assert out["asset_sha256"] == text["payload_sha256"]
    assert [x["shown"] for x in out["scenes"]] == [s["text"] for s in text["sentences"]]  # word for word, in its order
    assert all(x["said"] == x["shown"] for x in out["scenes"])
    assert [x["part"] for x in out["scenes"]] == ["title", "opening", "opening", "point", "point", "point", "closing", "closing"]
    assert [x["support"] for x in out["scenes"] if x["part"] == "point"] == [["k1"], ["k2"], ["k3"]]
    assert [x["change"] for x in out["scenes"]] == ["none", *["cut"] * 7]
    assert out["scenes"][0]["start_s"] == 0 and out["duration_s"] == out["scenes"][-1]["end_s"] > 16
    assert all(b["start_s"] == a["end_s"] for a, b in zip(out["scenes"], out["scenes"][1:], strict=False))
    assert all(len(x["shown"].split()) / 2.5 <= x["end_s"] - x["start_s"] + 0.06 for x in out["scenes"])  # time to read and say
    assert out["rights"]["third_party_media"] == [] and out["rendered"] is False
    assert out["palette_source"]["defaulted_roles"] and "no approved colour" in r["warnings"][0]  # said, not hidden
    assert ask(SCENES, run)["output"] == out  # the same run, the same result and hash


def test_a_long_sentence_goes_on_over_the_next_scene():
    long = "Position sizing keeps each loss small " + "and the plan is read again before each session " * 6 + "of the week."

    def change(plan, prior):
        import hashlib

        t = out_of(plan, prior, "A28")
        old = t["sentences"][5]["text"]
        t["sentences"][5]["text"] = long
        t["payload"] = t["payload"].replace(old, long)
        t["payload_sha256"] = out_of(plan, prior, "A41")["asset_sha256"] = hashlib.sha256(t["payload"].encode()).hexdigest()

    r = ask(SCENES, scenes_run(), change)
    part = [x for x in r["output"]["scenes"] if x["support"] == ["k3"]]
    assert r["status"] == "NEEDS_REVIEW" and len(part) == 2 and " ".join(x["shown"] for x in part) == long
    assert [(x["continues"], x["change"]) for x in part] == [(False, "cut"), (True, "hold")]


def test_a_text_that_is_not_the_reviewed_one_is_held():
    run = scenes_run()

    def edit(role, **values):
        return lambda plan, prior: out_of(plan, prior, role).update(values)

    def drop(plan, prior):
        prior.pop(next(s.step_id for s in plan.steps if s.role_id == "A41"))

    held(SCENES, run, "not the version", edit("A28", payload="Another text."))
    held(SCENES, run, "another version", edit("A41", asset_sha256="0" * 64))
    held(SCENES, run, "says BLOCKED", edit("A41", decision="BLOCKED"))
    held(SCENES, run, "no finished review", drop)


@pytest.mark.parametrize(("change", "check"), [
    (lambda s: s.insert(0, s.pop(4)), "order_tells_one_story"),
    (lambda s: s[4].update(support=["k9"]), "points_have_an_approved_source"),
    (lambda s: s[4].update(text="A figure nobody reviewed."), "nothing_lost_or_added")])
def test_a_sequence_that_breaks_a_rule_is_held_with_its_scenes(change, check):
    r = ask(SCENES, scenes_run(), lambda plan, prior: change(out_of(plan, prior, "A28")["sentences"]))
    assert r["status"] == "HELD" and r["output"]["checks"][check] is False and check in r["warnings"][0]


def test_one_look_for_every_format_of_the_decided_content():
    run = look_run()
    plan, _, _, prior = run
    r = ask(LOOK, run)
    out = r["output"]
    assert r["status"] == "NEEDS_REVIEW" and all(out["checks"].values())
    assert out["plan_sha256"] == out_of(plan, prior, "A18")["plan_sha256"]
    assert out["palette"] == {"background": "#FFFFFF", "text": "#1F2933", "primary": "#1F4E79"}
    assert out["missing_roles"] == ["secondary", "accent"] and out["accent_for_shapes"] is False
    assert (out["typeface"], out["typeface_licence"]) == ("Source Sans 3", "OFL 1.1")
    assert out["voice"] == ["calm", "plain", "friendly"]
    assert [f["format"] for f in out["formats"]] == ["short_video", "static_post", "carousel", "long_video"]  # the asked one first
    for f in out["formats"]:
        assert f["smallest_on_a_phone_px"] >= 12 and min(f["margins_px"].values()) > 0
        assert all(c["contrast"] >= c["required"] for c in f["cards"].values())
    assert {s["item_id"] for s in out["sources"]} == {"g1", "g2"} and "secondary, accent" in out["open_points"][0]
    assert ask(LOOK, run)["output"] == out


def test_nothing_is_made_up_for_a_brand_without_colours():
    held(LOOK, look_run(tt.EVIDENCE), "no approved colour for background, text, primary")
    some = tt._ev("g2", "Colours", "background #FFFFFF, text #1F2933.", kind="guideline")
    held(LOOK, look_run((*tt.EVIDENCE, some)), "no approved colour for primary")
    pale = tt._ev("g2", "Colours", "background #FFFFFF, text #C9CED3, primary #DDE3E8.", kind="guideline")
    r = ask(LOOK, look_run((*tt.EVIDENCE, pale)))
    assert r["status"] == "HELD" and r["output"]["checks"]["contrast_ok"] is False
    assert r["output"]["typeface"] is None and any("typeface" in x for x in r["output"]["open_points"])


def test_a_decision_without_a_picture_or_a_valid_review_is_held():
    held(LOOK, look_run(target_platform=None, target_format=None), "names no platform and format")
    held(LOOK, look_run(target_platform="whatsapp", target_format="text_post"), "has no picture")
    held(LOOK, look_run(session_kind="noncreative"), "not about content")
    run = look_run()

    def review(**values):
        return lambda plan, prior: out_of(plan, prior, "A44").update(values)

    held(LOOK, run, "another version", review(reviewed={"plan": "0" * 64}))
    held(LOOK, run, "says BLOCK", review(disposition="BLOCK"))
    held(LOOK, run, "does not belong", lambda plan, prior: out_of(plan, prior, "A18").update(matrix_sha256="0" * 64))


def test_no_plan_selects_them_and_the_steps_stay_as_they_were():
    planner = Planner(reg())
    for (role, cap, wf), own in OWN.items():
        assert reg().authorize_step(role, cap, wf).decision.value == "DENY" and pa.ANNEXES[f"RA-{role}-{cap}-{wf}"]
        step = {"W06": 5, "W07": 4}[wf]
        for platform in ("whatsapp", "youtube") if wf == "W06" else ("think_tank",):
            for fmt in (None, *sorted(known_formats())):
                assert planner.route(wf, step, role, platform, fmt).capability_id == own.beside, (wf, platform, fmt)
        assert own.implementation.uses_provider is False


def test_a_run_that_never_reached_the_step_is_not_used():
    a = pa.ANNEXES[SCENES]
    plan, *_ = look_run()
    assert pa.source_step(reg(), a, plan) is None  # a W07 plan is no source for W06
    assert pa.annex_registry(frozenset({"A18"})).authorize_step(*a.triple).policy_id == "policy.role_disabled"
