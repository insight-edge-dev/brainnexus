"""Mission 41 S7: the remaining RC4 A28 / A38 placements (DB-free; sandbox, pre-T00).

Every S7 format variant (``m41_s7_formats``) runs through the real planner, the real Central Brain step input
builders (a bare ``CentralBrain``: no database), the real ``StepEngine`` (plan validation, authorization, tool
allowlist, typed input/output, synthetic receipt) and, for the typed-endpoint workflows, the real finalizer against a
fake brain. The tests show each handler's gates (a superset of the pinned default: the same output plus checks, rows,
definitions, descriptors or holds), the variant's output consumed by the downstream steps (every hash a later step
binds is rebound), routing (the variant for exactly one step; every other route unchanged against a registry without
the S7 implementations and without the S7 step pins; the variant refused before planning anywhere else; disabled
platforms never route) and the request paths (typed ``variant`` -> run format). The decision records
(``docs/sandbox/RC4_PLACEMENT_DECISIONS.json``) are checked against the registry and the planner (each listed triple
is an RC4 roleMapping that no format routes; each S7 cause is the planner's own label rejection) and the partials
tool fails closed on a malformed record. Nothing calls a provider, fetches, publishes or approves anything.
"""

from __future__ import annotations

import importlib.util
import json
import re
import typing
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from brain_nexus.agents.central_brain import analytics_pipeline as anp
from brain_nexus.agents.central_brain import article_pipeline as arp
from brain_nexus.agents.central_brain import b6f_pipeline as bp
from brain_nexus.agents.central_brain import evidence_pipeline as ep
from brain_nexus.agents.central_brain import planner as P
from brain_nexus.agents.central_brain import skills_m41_s7 as S
from brain_nexus.agents.central_brain import skills_optimization as so
from brain_nexus.agents.central_brain.b6f_params import B6FParams, W13Input
from brain_nexus.agents.central_brain.contracts import (
    AnalyticsParams,
    ArticleParams,
    ContextItem,
    ContextStatus,
    ManualEvidenceParams,
    ManualObservationIn,
    ObjectiveRequest,
    ResultStatus,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.m41_s7_formats import (
    ANALYTICS_VARIANT_WORKFLOW,
    ARTICLE_VARIANTS,
    BY_FORMAT,
    MANUAL_EVIDENCE_VARIANTS,
    VARIANTS,
)
from brain_nexus.agents.central_brain.planner import STEP_CAPABILITY, Planner, PlanningRefused, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.runtime_paths import known_formats, workflow_platforms
from brain_nexus.agents.central_brain.service import CentralBrain, default_registry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, S7_IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.agents.central_brain.skills_analytics import chain_ok, sealed_ok
from brain_nexus.agents.central_brain.skills_article import _sha as _article_sha
from brain_nexus.agents.central_brain.skills_b6f_journey import FollowUpInput, search_console_followup
from brain_nexus.agents.central_brain.skills_evidence import CoverageInput
from brain_nexus.agents.central_brain.skills_evidence import _sha as _evidence_sha
from brain_nexus.agents.central_brain.skills_longform import LONGFORM_PROFILE
from brain_nexus.agents.central_brain.skills_video import SHORTS_PROFILE
from brain_nexus.core.contracts import Decision
from brain_nexus.prompt_registry.snapshot import pinned_snapshot
from brain_nexus.tests import test_cb_analytics_skills as ta
from brain_nexus.tests import test_cb_article_skills as tar
from brain_nexus.tests import test_cb_b6f_pipeline as tb
from brain_nexus.tests import test_cb_evidence_skills as te
from brain_nexus.tests import test_m40r_s6a_creative as t6

S7_FORMATS = set(BY_FORMAT)
SELF = "77777777-7777-4777-8777-777777777777"
DISABLED_LABELS = {"Instagram", "Facebook", "X", "Telegram"}
WA_CHANNEL = {"channel_id": "b-whatsapp-1", "platform": "whatsapp", "planning_scope": True, "live_enabled": False,
              "state": "PLANNING_SCOPE_LIVE_OFF"}
ROW04 = {"execution_id": "33333333-3333-4333-8333-333333333333", "tenant_id": "t", "brand_id": "b",
         "correlation_id": "c", "property_id": None, "actor_id": "user:editor"}


@pytest.fixture(scope="module")
def reg():
    return default_registry()


def _with(ctx, key, value):
    items = tuple(i for i in ctx.items if i.key != key) + (
        ContextItem(key=key, status=ContextStatus.AVAILABLE, value=value, source="test", trust=Trust.SYSTEM),)
    return ctx.model_copy(update={"items": items})


def _run(reg, req, ctx, until=None):
    """Plans the request and executes every step in order through the bare-brain input builders and the StepEngine,
    like the workflow (a HELD / FAILED step stops the run)."""
    if ctx.get("execution_constraints") is None:  # the service context always carries it
        ctx = _with(ctx, "execution_constraints", {"format_limit_chars": 1000})
    obj = normalize(req)
    plan = Planner(reg).plan(obj, ctx)
    v = validate_plan(plan, reg)
    assert v.valid, v.errors
    brain = t6._brain()
    prior, outs, inputs = {}, {}, {}
    for s in plan.steps:
        assert s.disposition is StepDisposition.EXECUTE, (s.step_id, s.disposition)
        inputs[s.step_id] = brain.build_inputs(plan, s.step_id, ctx, obj, prior, SELF)
        if until == s.step_id:
            break
        out = t6._exec(reg, plan, s, inputs[s.step_id], ctx)
        assert set(out.tools_used) <= set(s.allowed_tools) and out.receipt.synthetic is True
        assert out.result.capability_id == s.capability_id
        prior[s.step_id], outs[s.step_id] = out.result.output, out
        if out.result.status in (ResultStatus.HELD, ResultStatus.FAILED):
            break
    return SimpleNamespace(plan=plan, ctx=ctx, obj=obj, prior=prior, outs=outs, inputs=inputs)


def _status(run, sid):
    return run.outs[sid].result.status


def _caps(plan):
    return [s.capability_id for s in plan.steps]


def _same_except_checks(variant: dict, default: dict) -> bool:
    """The variant output carries every default field unchanged (it may add fields and checks)."""
    return {k: variant[k] for k in default if k != "checks"} == {k: default[k] for k in default if k != "checks"} \
        and set(default.get("checks", {}).items()) <= set(variant.get("checks", {}).items())


# ==== routing ========================================================================================================
@pytest.mark.parametrize("v", VARIANTS, ids=[v.fmt for v in VARIANTS])
def test_variant_routes_exactly_one_step(reg, v):
    planner = Planner(reg)
    wf = reg.workflows[v.workflow_id]
    assert wf.steps[v.step - 1].owner_id == v.role_id  # the step owner holds the RC4 roleMapping
    for plat in v.platforms:
        for st in wf.steps:
            d = planner.route(v.workflow_id, st.index, st.owner_id, plat, v.fmt)
            default = planner.route(v.workflow_id, st.index, st.owner_id, plat, None)
            assert planner.route(v.workflow_id, st.index, st.owner_id, plat,
                                 v.workflow_id.lower()).capability_id == default.capability_id
            if default.capability_id is None:  # a step that never executes (W12 publish / schedule)
                assert d.capability_id is None
                continue
            want = v.capability_id if st.index == v.step else default.capability_id
            assert d.capability_id == want and d.authorized and default.authorized, (v.fmt, plat, st.index)
        d = planner.route(v.workflow_id, v.step, v.role_id, plat, v.fmt)
        assert any(f"exact spec mapping ({v.role_id}, {v.capability_id}, {v.workflow_id})" in b
                   for b in d.selected_because)
        assert any(r.capability_id == v.default_capability_id for r in d.rejected)
    assert STEP_CAPABILITY[(v.workflow_id, v.step)] == v.default_capability_id != v.capability_id
    assert v.capability_id in P.STEP_PIN_ALTERNATIVES[(v.workflow_id, v.step)]
    assert P.VARIANT_DEFAULTS[(v.workflow_id, v.capability_id)] == v.default_capability_id
    assert reg.declared_workflows(v.role_id, v.capability_id).count(v.workflow_id) == 1
    assert (v.role_id, v.capability_id, v.workflow_id) in reg.mappings  # an RC4 roleMapping, nothing new


def test_default_plans_select_the_same_capabilities(reg, monkeypatch):
    """Every route on every workflow platform, without a format and for every other known format, selects exactly
    what a registry without the S7 implementations and without the S7 step pins selects (before S7). Only the
    rejection text of the new candidates differs."""
    s7 = set(S7_IMPLEMENTATIONS)
    before = CentralRegistry(pinned_snapshot(), tuple(i for i in IMPLEMENTATIONS if i not in s7),
                             SANDBOX_EXECUTION_POLICY)
    fmts = [None, *sorted(known_formats() - S7_FORMATS)]
    plats = workflow_platforms()
    keys = [(wid, st.index, st.owner_id, plat, f) for wid, wf in reg.workflows.items() for st in wf.steps
            for plat in sorted(plats.get(wid, ())) for f in (*fmts, wid.lower())]
    now_planner = Planner(reg)
    now = {k: (lambda d: (d.capability_id, d.authorized))(now_planner.route(*k)) for k in keys}
    d = now_planner.route("W10", 5, "A28", "whatsapp", None)
    assert any(r.capability_id == "C027" and r.reason == "step 5 output is produced by C036 (step pin)"
               for r in d.rejected)
    assert P.S7_ADDED_PINS == {("W04", 3), ("W08", 6), ("W09", 6), ("W10", 5), ("W11", 6), ("W12", 3)}
    for k in P.S7_ADDED_PINS:  # the state before S7: no pin on these steps
        monkeypatch.delitem(P.STEP_CAPABILITY, k)
    then_planner = Planner(before)
    then = {k: (lambda d: (d.capability_id, d.authorized))(then_planner.route(*k)) for k in keys}
    assert [k for k in keys if now[k] != then[k]] == [] and len(keys) > 1000


REFUSED = [("whatsapp", "short_video_platform_adaptation"), ("whatsapp", "long_video_platform_adaptation"),
           ("youtube", "message_keyword_metadata"), ("whatsapp", "article_keyword_metadata"),
           ("whatsapp", "followup_metric_definitions"), ("youtube", "funnel_metric_definitions"),
           ("whatsapp", "first_party_interaction_facts"), ("youtube", "first_party_interaction_signal"),
           ("youtube", "whatsapp_channel_performance"), ("whatsapp", "youtube_search_diagnostics")]


def test_variant_formats_are_refused_outside_their_scope(reg):
    for platform, fmt in REFUSED:  # never run as something else: held before planning
        with pytest.raises(PlanningRefused) as e:
            Planner(reg).plan(t6._obj(platform, fmt), t6._ctx(platform))
        v = BY_FORMAT[fmt]
        assert e.value.decision is Decision.HOLD and e.value.code == "NO_EXECUTABLE_WORKFLOW", fmt
        assert f"format {fmt!r} runs only as {v.workflow_id} step {v.step} ({v.role_id} {v.capability_id})" \
            in e.value.message
    wa = _w04("youtube_search_diagnostics", "whatsapp", method="native_ui_reading")  # typed, wrong channel platform
    with pytest.raises(PlanningRefused) as e:
        Planner(reg).plan(normalize(wa), te._ctx(wa, channel=WA_CHANNEL))
    assert e.value.code == "NO_EXECUTABLE_WORKFLOW" and "not as W04 on whatsapp" in e.value.message
    yt = _w04("whatsapp_channel_performance", "youtube")
    with pytest.raises(PlanningRefused) as e:
        Planner(reg).plan(normalize(yt), te._ctx(yt))
    assert "runs only as W04 step 3 (A38 C103) on whatsapp" in e.value.message
    w16 = ObjectiveRequest(objective=f"Collect and verify recorded metrics for brand {ta.B} (x)", brand_id=ta.B,
                           platform="analytics", channel_id="analytics", format="funnel_metric_definitions",
                           analytics=ta._params("W16", observations=[ta.obs("a")]))
    with pytest.raises(PlanningRefused) as e:  # another workflow's variant
        Planner(reg).plan(normalize(w16), ta._ctx(w16))
    assert "runs only as W17 step 3 (A38 C048)" in e.value.message and "not as W16" in e.value.message
    # the typed request fields accept a variant only for its own workflow
    with pytest.raises(ValidationError, match="is for W17 only"):
        ta._params("W16", variant="funnel_metric_definitions")
    with pytest.raises(ValidationError, match="is for W16 only"):
        ta._params("W17", variant="first_party_interaction_facts")
    with pytest.raises(ValidationError, match="is for W18 only"):
        ta._params("W16", variant="first_party_interaction_signal")
    with pytest.raises(ValidationError, match="is for W16 only"):
        ta._params("W18", variant="first_party_interaction_facts", source_execution_ids=[ta.S1])
    for bad in (lambda: te._params(variant="youtube_diagnostics"),  # the W15 variant is not a W04 variant
                lambda: tar._params(variant="keyword_metadata"),
                lambda: W13Input(variant="funnel_metric_definitions")):
        with pytest.raises(ValidationError):
            bad()


def test_disabled_platform_capabilities_never_route_with_s7_formats(reg):
    planner = Planner(reg)
    for wid, wf in reg.workflows.items():
        for st in wf.steps:
            for plat in P.PLATFORM_LABELS:
                for f in sorted(S7_FORMATS):
                    c = planner.route(wid, st.index, st.owner_id, plat, f).capability_id
                    assert c is None or reg.capabilities[c].platform not in DISABLED_LABELS, (wid, st.index, plat, f)
    s7 = set(S7_IMPLEMENTATIONS)
    for i in S7_IMPLEMENTATIONS:
        assert set(i.tools) <= set(reg.agents[i.role_id].allowed_tools) and not i.uses_provider
        assert all((i.role_id, i.capability_id, w) in reg.mappings for w in i.workflows)
        assert reg.executable_pair(i.role_id, i.capability_id)
        assert reg.authorize_step(i.role_id, i.capability_id, next(iter(i.workflows))).decision.value == "ALLOW"
    pairs = {(i.role_id, i.capability_id) for i in S7_IMPLEMENTATIONS}  # no new (role, capability) pair
    assert pairs <= {(i.role_id, i.capability_id) for i in IMPLEMENTATIONS if i not in s7}
    assert pairs <= SANDBOX_EXECUTION_POLICY and len(SANDBOX_EXECUTION_POLICY) == 141
    assert len({i.capability_id for i in IMPLEMENTATIONS}) == 141
    assert {(i.role_id, i.capability_id, w) for i in S7_IMPLEMENTATIONS for w in i.workflows} == {
        (v.role_id, v.capability_id, v.workflow_id) for v in VARIANTS}  # 11 triples (W10 has two formats)


# ==== W09 / W08 step 6: A28 C036 platform-format adaptation ==========================================================
def test_platform_adaptation_fits_the_profile_and_labels_unavailable_options(reg):
    for fmt, base, profile in (("short_video_platform_adaptation", "short_video", SHORTS_PROFILE),
                               ("long_video_platform_adaptation", "long_video", LONGFORM_PROFILE)):
        run, default = t6._chain(reg, "youtube", fmt), t6._chain(reg, "youtube", base)
        assert _caps(run.plan)[5] == "C036" and _caps(default.plan)[5] == "C027"
        assert _caps(run.plan)[:5] == _caps(default.plan)[:5] and _caps(run.plan)[6] == _caps(default.plan)[6]
        s6, d6, inp = run.prior["s6"], default.prior["s6"], run.inputs["s6"]
        assert run.outs["s6"].result.status is ResultStatus.COMPLETED, run.outs["s6"].result
        cut, caps = run.prior["s3"], run.prior["s4"]  # the run's own render manifest and captions (service S7 block)
        assert inp["render"]["manifest_sha256"] == cut["manifest_sha256"] == s6["assets"]["render_manifest"]
        assert inp["captions"] == {"captions_sha256": caps["captions_sha256"], "language": caps["language"],
                                   "cue_count": len(caps["cues"])}
        assert inp["profile"] == profile
        a = s6["adaptation"]
        assert all(a["checks"].values()) and all(s6["checks"][k] for k in a["checks"])
        assert a["profile_id"] == profile["profile_id"] and a["duration_s"] == cut["duration_s"]
        assert "no approved destination" in a["cta_route"] and "http" not in s6["payload"]
        assert all(x.startswith(("UNVERIFIED", "NOT_USED", "captions language")) for x in a["unavailable_options"].values())
        assert set(a["unavailable_options"]) == ({"playlist", "end_screen", "language_metadata"} if base == "long_video"
                                                 else {"link_direction"})
        # a superset of C027: the same title, description, hashtags and payload (the human approves the same hash)
        assert _same_except_checks(s6, d6)
        assert run.prior["s7"]["asset_sha256"] == s6["payload_sha256"]  # the review binds the variant's payload
        assert run.prior["s7"]["decision"] == "HOLD_FOR_HUMAN_APPROVAL"
        role_out = {s.role_id: run.prior[s.step_id] for s in run.plan.steps}
        fv = CentralBrain._media_summary(run.plan, role_out)["format_variant"]
        assert (fv["format"], fv["capability_id"], fv["variant_of"], fv["step"]) == (fmt, "C036", "C027", 6)
        assert fv["checks"] == a["checks"]
        d_out = {s.role_id: default.prior[s.step_id] for s in default.plan.steps}
        assert "format_variant" not in CentralBrain._media_summary(default.plan, d_out)


def test_platform_adaptation_holds_on_profile_mismatch(reg):
    run = t6._chain(reg, "youtube", "short_video_platform_adaptation", until="s6")
    step, inp = run.plan.steps[5], dict(run.inputs["s6"])
    cases = {"adapt_frame_matches_profile": {"profile": LONGFORM_PROFILE},  # a 16:9 profile for the 9:16 render
             "adapt_render_bound": {"render": {**inp["render"], "manifest_sha256": "0" * 64}},
             "adapt_captions_attached": {"captions": {**inp["captions"], "cue_count": 0}},
             "adapt_duration_within_profile": {"render": {**inp["render"], "duration_s": 61.0}}}
    for check, over in cases.items():
        out = t6._exec(reg, run.plan, step, {**inp, **over}, run.ctx)
        assert out.result.status is ResultStatus.HELD, check
        assert out.result.output["adaptation"]["checks"][check] is False and out.result.output["checks"][check] is False
    bare = {k: x for k, x in inp.items() if k not in ("render", "captions", "profile")}  # nothing assumed
    assert t6._exec(reg, run.plan, step, bare, run.ctx).result.status is ResultStatus.HELD
    long = t6._chain(reg, "youtube", "long_video_platform_adaptation", until="s6")
    short_master = {**long.inputs["s6"], "render": {**long.inputs["s6"]["render"], "duration_s": 45.0}}
    out = t6._exec(reg, long.plan, long.plan.steps[5], short_master, long.ctx)  # below the long-form minimum
    assert out.result.status is ResultStatus.HELD
    assert out.result.output["adaptation"]["checks"]["adapt_duration_within_profile"] is False


# ==== W10 step 5 / W12 step 3: A28 C027 keyword metadata =============================================================
def test_descriptors_are_relevant_distinct_bounded_and_never_spam():
    copy = "Risk management: a stop-loss order limits the loss on each trade. Position sizing keeps risk planned."
    kept, rep = S.select_descriptors(["risk management", "Stop-loss", "viral forex", "crypto", "risk",
                                      "position sizing", "trade", "loss", "order", "#Risk management", "the basics",
                                      ""], copy, limit=4)
    why = {r["candidate"]: (r["decision"], r["reason"]) for r in rep}
    assert kept == ["risk management", "stop-loss", "position sizing", "trade"]
    assert why["viral forex"] == ("DROPPED", "generic engagement tag (spam)")
    assert why["crypto"] == ("DROPPED", "not in the copy (unrelated)")
    assert why["risk"] == ("DROPPED", "repeats a kept descriptor")
    assert why["loss"] == ("DROPPED", "over the limit of 4 (excessive)") and why["order"][0] == "DROPPED"
    assert why["the basics"] == ("DROPPED", "no descriptive word")
    assert len(rep) == 10  # "#Risk management" is the same candidate; an empty candidate is skipped
    assert S.topic_words("Basic risk management in forex trading") == ["risk", "management", "forex", "trading"]
    assert all(S._descriptor_checks(kept, S._stems(copy), copy, "NOT_USED").values())
    assert S._descriptor_checks(kept, S._stems(copy), copy + " #forex", "NOT_USED")[
        "keyword_no_hashtag_where_unused"] is False
    assert S._descriptor_checks(kept, S._stems(copy), copy + " #forex", "AVAILABLE")[
        "keyword_no_hashtag_where_unused"] is True
    assert S._descriptor_checks(["crypto"], S._stems(copy), copy, "NOT_USED")["keyword_descriptors_relevant"] is False
    assert S._descriptor_checks(["a", "b", "c", "d", "e", "f"], {"a", "b", "c", "d", "e", "f"}, "", None)[
        "keyword_descriptors_within_limit"] is False
    assert S._placement("AVAILABLE")["inserted"] is False and S._placement("NOT_USED")["inserted"] is False


def test_keyword_static_post_on_whatsapp_holds_exactly_like_the_default(reg):
    # With this synthetic knowledge the WhatsApp static-post caption is longer than the sandbox WhatsApp format limit
    # (1000 characters, as in context.SANDBOX_FORMAT_LIMITS), so the DEFAULT plan already holds at step 2 (A18 C026
    # copy). The variant must hold at the same step for the same reason: it changes nothing before step 5. (The full
    # chain is proven below on YouTube static posts and on WhatsApp / YouTube carousels.)
    run, default = t6._chain(reg, "whatsapp", "static_post_keyword_metadata"), t6._chain(reg, "whatsapp", "static_post")
    assert _caps(run.plan) == ["C023", "C026", "C024", "C033", "C027", "C034"]
    assert _caps(default.plan) == ["C023", "C026", "C024", "C033", "C036", "C034"]
    statuses = {k: o.result.status for k, o in run.outs.items()}
    assert statuses == {k: o.result.status for k, o in default.outs.items()}
    assert statuses == {"s1": ResultStatus.COMPLETED, "s2": ResultStatus.HELD}
    assert run.outs["s2"].result.warnings == default.outs["s2"].result.warnings
    assert run.prior["s2"]["checks"] == default.prior["s2"]["checks"]
    assert run.prior["s2"]["checks"]["caption_length_ok"] is False
    assert run.inputs["s2"] == default.inputs["s2"]


@pytest.mark.parametrize("platform,fmt,base", [("whatsapp", "carousel_keyword_metadata", "carousel"),
                                               ("youtube", "carousel_keyword_metadata", "carousel"),
                                               ("youtube", "static_post_keyword_metadata", "static_post")])
def test_keyword_package_keeps_the_payload_and_respects_field_availability(reg, platform, fmt, base):
    run, default = t6._chain(reg, platform, fmt), t6._chain(reg, platform, base)
    assert _caps(run.plan) == ["C023", "C026", "C024", "C033", "C027", "C034"]
    assert _caps(default.plan) == ["C023", "C026", "C024", "C033", "C036", "C034"]
    s5, d5, inp = run.prior["s5"], default.prior["s5"], run.inputs["s5"]
    assert run.outs["s5"].result.status is ResultStatus.COMPLETED
    assert inp["format"] == base and inp["topic"] == run.obj.intent.topic and inp["keywords"] == list(run.obj.keywords)
    assert _same_except_checks(s5, d5)  # the same package, payload and manifest
    assert s5["field_availability"]["hashtags"] == "NOT_USED" and s5["manifest"]["format"] == base
    rep = s5["descriptor_report"]
    assert rep["placement"] == S._placement("NOT_USED") and rep["limit"] == S.MAX_DESCRIPTORS
    copy = " ".join([s5["caption"], *(f"{x['headline']} {x['body']}" for x in inp["slides"])])
    assert s5["descriptors"] and len(s5["descriptors"]) <= S.MAX_DESCRIPTORS
    assert all({S._stem(w) for w in d.split()} <= S._stems(copy) for d in s5["descriptors"])
    assert all(s5["checks"][k] for k in s5["checks"] if k.startswith("keyword_"))
    assert "#" not in s5["payload"]  # never inserted into the approved copy
    assert run.prior["s6"]["asset_sha256"] == s5["payload_sha256"] == d5["payload_sha256"]
    assert run.prior["s6"]["decision"] == "HOLD_FOR_HUMAN_APPROVAL"
    fv = CentralBrain._media_summary(run.plan, {s.role_id: run.prior[s.step_id] for s in run.plan.steps})[
        "format_variant"]
    assert (fv["format"], fv["capability_id"], fv["variant_of"], fv["descriptors"]) == (
        fmt, "C027", "C036", s5["descriptors"])


def test_keyword_message_keeps_the_payload_and_holds_hashtags(reg):
    run, default = t6._chain(reg, "whatsapp", "message_keyword_metadata"), t6._chain(reg, "whatsapp", "text")
    assert _caps(run.plan)[:4] == ["C018", "C096", "C027", "C034"] and _caps(default.plan)[2] == "C036"
    assert [s.disposition for s in run.plan.steps] == [s.disposition for s in default.plan.steps]  # publish blocked
    s3, d3, inp = run.prior["s3"], default.prior["s3"], run.inputs["s3"]
    assert inp["topic"] == run.obj.intent.topic and inp["platform"] == "whatsapp"
    assert _same_except_checks(s3, d3)
    rep = s3["descriptor_report"]
    assert rep["fields"] == {"text": "AVAILABLE", "hashtags": "NOT_USED", "links": "NOT_USED"}
    assert rep["placement"]["inserted"] is False and s3["descriptors"] and all(s3["checks"].values())
    assert run.prior["s4"]["asset_sha256"] == s3["payload_sha256"] == d3["payload_sha256"]
    held = t6._chain(reg, "whatsapp", "message_keyword_metadata", until="s3")
    tagged = {**held.inputs["s3"], "body": held.inputs["s3"]["body"] + " Follow #forex for more."}
    out = t6._exec(reg, held.plan, held.plan.steps[2], tagged, held.ctx)
    assert out.result.status is ResultStatus.HELD  # WhatsApp does not use hashtags: an upstream hashtag is held
    assert out.result.output["checks"]["keyword_no_hashtag_where_unused"] is False


# ==== W11 step 6: A28 C027 article keyword metadata ==================================================================
def _article_req(variant="article_keyword_metadata", **over):
    p = tar._params(variant=variant, **over)
    return ObjectiveRequest(objective=f"Write a native article for brand b: {p.title}. Purpose: {p.purpose}",
                            brand_id="b", platform="article", channel_id="article", format=variant or "article",
                            article=p)


def _w11(reg, req):
    return _run(reg, req, tar._ctx(req))


def test_keyword_distribution_rebinds_the_plan_hash(reg):
    run, default = _w11(reg, _article_req()), _w11(reg, _article_req(None))
    assert _caps(run.plan) == ["C014", "C065", "C038", "C066", "C067", "C027", "O41"]
    assert _caps(default.plan)[5] == "C036" and _caps(default.plan)[:5] == _caps(run.plan)[:5]
    s6, d6, inp = run.prior["s6"], default.prior["s6"], run.inputs["s6"]
    assert inp["primary_keyword"] == run.prior["s1"]["primary_keyword"] == "risk management"
    assert inp["secondary_keywords"] == ["stop-loss"]
    assert [{k: e[k] for k in de} for e, de in zip(s6["entries"], d6["entries"], strict=True)] == d6["entries"]
    assert (s6["asset_sha256"], s6["website"], s6["rejected"], s6["scheduled"]) == (
        d6["asset_sha256"], d6["website"], d6["rejected"], 0)
    for e in s6["entries"]:
        assert e["descriptors"] and e["descriptor_placement"]["inserted"] is False and "#" not in e["text"]
        assert all({S._stem(w) for w in d.split()} <= S._stems(e["text"]) for d in e["descriptors"])
    body = {"asset": s6["asset_sha256"], "entries": s6["entries"], "rejected": s6["rejected"], "website": s6["website"]}
    assert s6["plan_sha256"] == _article_sha(body) != d6["plan_sha256"]
    assert s6["plan_id"] == f"dist-{s6['plan_sha256'][:16]}" and all(s6["checks"].values())
    assert run.prior["s7"]["hashes"]["distribution"] == s6["plan_sha256"]  # the approval record binds the new hash


def test_w11_variant_chain_and_finalize(reg):
    run = _w11(reg, _article_req())
    role_out = {s.role_id: run.prior[s.step_id] for s in run.plan.steps}
    assert arp.chain_ok(role_out)
    brain = tar.FakeBrain()
    st, fields, detail = arp.finalize_w11(brain, tar.ROW, run.plan, role_out)
    res = fields["result"]
    assert st == "AWAITING_APPROVAL" and res["published"] is False and res["synthetic"] is True
    assert res["distribution"]["entries"] == role_out["A28"]["entries"]
    assert brain.inserts[0]["h"] == res["payload_sha256"] and detail["article_sha256"] == res["article_sha256"]
    default = _w11(reg, _article_req(None, purpose="A beginner reference on risk per trade and stop-loss orders."))
    stale = {**role_out, "A28": {**role_out["A28"], "plan_sha256": default.prior["s6"]["plan_sha256"]}}
    st2, f2, _ = arp.finalize_w11(tar.FakeBrain(), tar.ROW, run.plan, stale)  # a plan hash the record never bound
    assert st2 == "HELD" and "hash chain" in f2["failure"]["message"]


# ==== W13 step 6: A38 C048 metric definitions ========================================================================
SCOPE13 = {"tenant_id": tb.T, "brand_id": tb.B, "property_id": None}
GSC = [{"key": "q1", "window": "before", "clicks": 10, "impressions": 200, "source": "search_console_export"},
       {"key": "q1", "window": "after", "clicks": 14, "impressions": 210, "source": "search_console_export"},
       {"key": "q2", "window": "after", "clicks": None, "impressions": 0, "source": "search_console_export"}]


def _w13_req(variant="followup_metric_definitions", rows=GSC):
    data = {**tb.DATA["W13"], "search_console_rows": rows, **({"variant": variant} if variant else {})}
    params = B6FParams.model_validate({"workflow": "W13", "w13": data})
    return ObjectiveRequest(objective=f"W13 evidence run for brand {tb.B}", brand_id=tb.B, platform="seo",
                            channel_id="seo", format=variant or "w13", b6f=params)


def test_followup_definitions_superset_of_c079_and_integrity_holds():
    rt = tb.FakeRT({"schema validation", "time-series store"})
    base_in = {"scope": SCOPE13, "rows": GSC, "design": "none", "prior_sha256": "a" * 64}
    c079 = search_console_followup(rt, FollowUpInput.model_validate(base_in)).output
    res = S.followup_definitions(rt, S.DefinitionFollowUpInput.model_validate({**base_in, "as_of": tb.AS_OF}))
    out = res.output
    assert res.status is ResultStatus.COMPLETED and (out.capability_id, out.step) == ("C048", 6)
    assert sealed_ok(out.model_dump(mode="json")) and out.prior_sha256 == "a" * 64
    assert list(out.rows[:len(c079.rows)]) == list(c079.rows) and set(c079.findings) <= set(out.findings)
    defs = {r["metric_definition"]: r for r in out.rows if "metric_definition" in r}
    assert set(defs) == {"clicks", "impressions", "ctr", "clicks_delta", "qualified_visits"}
    assert defs["ctr"]["denominator"] == "impressions" and "never reported as 0" in defs["ctr"]["zero_denominator"]
    assert defs["qualified_visits"]["status"] == "NOT_REPORTED" and "PENDING" in defs["qualified_visits"]["reason"]
    assert tb.AS_OF in defs["clicks"]["refresh"] and defs["clicks"]["source_classes"] == ["search_console_export"]
    ctr = {(r["key"], r["window"]): r for r in out.rows if r.get("metric") == "ctr"}
    assert ctr[("q1", "after")]["value"] == round(14 / 210, 4) and ctr[("q1", "after")]["denominator"] == 210
    assert ctr[("q2", "after")]["value"] is None  # unknown clicks, zero impressions: undefined, never 0
    assert out.holds == () and out.status == "NOT_GREEN"  # observational: findings, no hold
    assert any("attribution uncertainty" in f for f in out.findings)
    bad = S.followup_definitions(rt, S.DefinitionFollowUpInput.model_validate({**base_in, "as_of": tb.AS_OF, "rows": [
        *GSC, {"key": "q3", "window": "after", "clicks": 30, "impressions": 20, "source": "synthetic"}]})).output
    assert bad.status == "HELD" and any("clicks 30 exceed impressions 20" in h for h in bad.holds)
    assert any("not comparable across evidence classes" in f for f in bad.findings)  # synthetic + recorded mixed
    empty = S.followup_definitions(rt, S.DefinitionFollowUpInput.model_validate(
        {**base_in, "rows": [], "as_of": tb.AS_OF})).output
    assert empty.holds == ("no Search Console export recorded",)  # the C079 hold stands


def test_w13_variant_full_plan_is_sealed_and_chained(reg):
    req = _w13_req()
    run = _run(reg, req, tb._ctx(reg, req))
    assert _caps(run.plan) == ["C064", "C068", "C070", "C077", "O41", "C048"]
    assert run.inputs["s6"]["as_of"] == tb.AS_OF  # the run's clock (service S7 block)
    outs = [run.prior[f"s{i}"] for i in range(1, 7)]
    assert chain_ok(outs) and outs[5]["capability_id"] == "C048" and outs[5]["prior_sha256"] == outs[4]["sha256"]
    brain = tb.FakeBrain(reg)
    row = {"execution_id": tb.SELF, "tenant_id": tb.T, "brand_id": tb.B, "property_id": None, "actor_id": "user:ops",
           "objective": req.model_dump(mode="json")}
    st, fields, _ = bp.finalize_b6f(brain, row, run.plan, run.prior)
    assert st == "HELD" and fields["failure"]["code"] == "HUMAN_GATE_HELD" and brain.inserts == []  # step 5 gate
    res = fields["result"]
    assert res["steps"][5]["capability_id"] == "C048" and "Step 6 C048" in res["payload"] and res["applied"] is False
    tampered = {**run.prior, "s6": {**run.prior["s6"], "rows": run.prior["s6"]["rows"][:1]}}
    st2, f2, _ = bp.finalize_b6f(tb.FakeBrain(reg), row, run.plan, tampered)
    assert st2 == "HELD" and "hash chain" in f2["failure"]["message"]
    default = _run(reg, _w13_req(None), tb._ctx(reg, _w13_req(None)))
    assert _caps(default.plan)[5] == "C079" and "as_of" not in default.inputs["s6"]


# ==== W17 step 3: A38 C048 funnel definitions ========================================================================
def _ana_req(wf, variant=None, **params):
    what = {"W16": "Collect and verify recorded metrics", "W17": "Report first-party attribution",
            "W18": "Diagnose performance and propose a controlled optimization"}[wf]
    return ObjectiveRequest(objective=f"{what} for brand {ta.B} (test)", brand_id=ta.B, platform="analytics",
                            channel_id="analytics", format=variant or wf.lower(),
                            analytics=ta._params(wf, variant=variant, **params))


def _ana(reg, req, **ctx_over):
    return _run(reg, req, ta._ctx(req, **ctx_over))


EVENTS = [ta.ev("c1"), ta.ev("c2"), ta.ev("o1", "verified_outcome", at="2026-12-02T12:00:00.000Z")]


def test_funnel_definitions_document_every_ratio(reg):
    run = _ana(reg, _ana_req("W17", "funnel_metric_definitions", events=EVENTS, observations=[ta.obs("n1")]))
    default = _ana(reg, _ana_req("W17", events=EVENTS, observations=[ta.obs("n1")]))
    assert _caps(run.plan)[2] == "C048" and _caps(default.plan)[2] == "C127"
    assert run.inputs["s3"]["as_of"] == ta.AS_OF and "as_of" not in default.inputs["s3"]
    s3, d3 = run.prior["s3"], default.prior["s3"]
    assert [{k: f[k] for k in df} for f, df in zip(s3["funnels"], d3["funnels"], strict=True)] == d3["funnels"]
    assert (s3["facts"], s3["native_context"], s3["separation"]) == (d3["facts"], d3["native_context"],
                                                                     d3["separation"])
    for f in s3["funnels"]:
        d = f["definitions"]
        assert set(d["denominators"]) == set(f["calculated_ratios"])  # every ratio names its denominator
        assert d["zero_denominator"] == "ratio undefined (null), never 0" and d["source_class"] == f["evidence_class"]
        assert d["refresh"] == {"window_end_at": ta.W1, "as_of": ta.AS_OF, "age_days": 11.5}
        assert set(d["stages"]) == set(f["counts"]) and "consent granted" in d["permissions"]
    assert sealed_ok(s3) and s3["prior_sha256"] == run.prior["s2"]["sha256"]
    assert run.prior["s4"]["prior_sha256"] == s3["sha256"]  # step 4 consumed the variant's sealed record
    leak = _ana(reg, _ana_req("W17", "funnel_metric_definitions", events=[ta.ev("n1")], observations=[ta.obs("n1")]))
    assert _status(leak, "s3") is ResultStatus.HELD and "s4" not in leak.prior  # a native id in a first-party count


def test_w17_variant_chain_and_finalize(reg):
    req = _ana_req("W17", "funnel_metric_definitions", events=EVENTS)
    run = _ana(reg, req)
    outs = [run.prior[f"s{i}"] for i in range(1, 6)]
    assert _caps(run.plan) == ["C125", "C045", "C048", "C126", "C050"] and chain_ok(outs)
    brain = ta.FakeBrain()
    st, fields, _ = anp.finalize_analytics(brain, ta._row(req), run.plan, run.prior)
    res = fields["result"]
    assert st == "AWAITING_APPROVAL" and res["applied"] is False and res["published"] is False
    assert res["attribution"][0]["status"] == "ATTRIBUTED_TAGGED_LINK" and brain.inserts[0]["au"] == "user:analyst"
    tampered = {**run.prior, "s3": {**run.prior["s3"], "separation": "merged"}}
    st2, f2, _ = anp.finalize_analytics(ta.FakeBrain(), ta._row(req), run.plan, tampered)
    assert st2 == "HELD"


# ==== W16 step 3: A38 C127 first-party interaction facts =============================================================
OBS16 = [ta.obs("a"), ta.obs("w", platform="website", channel=ta.WEB, metric="qualified_visits",
                             source="manual_evidence"),
         ta.obs("x", platform="website", channel=ta.WEB, metric="qualified_visits", source="manual_evidence",
                measure_class="native")]


def test_interaction_facts_scope_first_party_and_hold_without_it(reg):
    run = _ana(reg, _ana_req("W16", "first_party_interaction_facts", observations=OBS16))
    default = _ana(reg, _ana_req("W16", observations=OBS16))
    assert _caps(run.plan)[2] == "C127" and _caps(default.plan)[2] == "C048"
    s3, d3 = run.prior["s3"], default.prior["s3"]
    assert (s3["facts"], s3["by_class"]) == (d3["facts"], d3["by_class"]) and s3["by_class"]["first_party"] == 1
    fp = [d for d in s3["definitions"] if d["metric"] == "qualified_visits"]
    assert fp and all(d["interaction"] == S.INTERACTION_SCOPE for d in fp)
    assert all("interaction" not in d for d in s3["definitions"] if d["metric"] != "qualified_visits")
    assert [{k: d[k] for k in dd} for d, dd in zip(s3["definitions"], d3["definitions"], strict=True)] == \
        d3["definitions"]
    ex, dex = ({e["record_id"]: e["reason"] for e in x["excluded"]} for x in (s3, d3))
    assert set(ex) == set(dex) and ex
    assert all(ex[k].startswith(dex[k]) for k in ex)
    assert any("first-party content interaction measure without a registry definition" in r for r in ex.values())
    native_only = _ana(reg, _ana_req("W16", "first_party_interaction_facts", observations=[ta.obs("a")]))
    assert _status(native_only, "s3") is ResultStatus.HELD and "s4" not in native_only.prior  # never inferred
    assert native_only.prior["s3"]["by_class"]["first_party"] == 0


def test_w16_variant_chain_and_finalize(reg):
    req = _ana_req("W16", "first_party_interaction_facts", observations=OBS16)
    run = _ana(reg, req)
    outs = [run.prior[f"s{i}"] for i in range(1, 7)]
    assert _caps(run.plan) == ["C046", "C045", "C127", "C047", "C035", "C050"] and chain_ok(outs)
    assert run.prior["s4"]["prior_sha256"] == run.prior["s3"]["sha256"]
    brain = ta.FakeBrain()
    st, fields, _ = anp.finalize_analytics(brain, ta._row(req), run.plan, run.prior)
    res = fields["result"]
    assert st == "AWAITING_APPROVAL" and res["verdict"] == "SUFFICIENT" and res["applied"] is False
    assert brain.inserts[0]["h"] == res["payload_sha256"]
    tampered = {**run.prior, "s3": {**run.prior["s3"], "by_class": {"first_party": 9}}}
    st2, f2, _ = anp.finalize_analytics(ta.FakeBrain(), ta._row(req), run.plan, tampered)
    assert st2 == "HELD" and "hash chain" in f2["failure"]["message"]


# ==== W18 step 1: A38 C127 first-party interaction signal ============================================================
def _fp(fid, value, start=ta.W0, end=ta.W1, metric="qualified_visits"):
    return {**ta._fact(fid, value, start, end, metric=metric, channel=ta.WEB), "platform": "website",
            "measure_class": "first_party"}


def _sig(sources, as_of=ta.AS_OF):
    return S.interaction_signal(ta.FakeRT({"schema validation"}), so.SignalInput(
        scope=ta.SCOPE, as_of=as_of, requester_id="user:analyst", trigger="metric_anomaly", objective_metric=None,
        sources=sources))


def test_interaction_signal_audits_small_and_stale_first_party_samples():
    big = _sig([ta._source(ta.S1, facts=[_fp("w", 120), ta._fact("c", 150, ta.W0, ta.W1)])])
    o = big.output
    assert big.status is ResultStatus.COMPLETED and o.decision == "DIAGNOSED" and o.data_status == "SINGLE_WINDOW"
    assert o.audit_reasons == () and sealed_ok(o.model_dump(mode="json"))
    web = next(s for s in o.signals if s["platform"] == "website")
    assert web["interaction"]["sample_ok"] and web["interaction"]["fresh"] and web["interaction"]["age_days"] == 11.5
    native = next(s for s in o.signals if s["platform"] == "whatsapp")
    assert "outside first-party" in native["interaction_scope"] and "interaction" not in native
    small = _sig([ta._source(facts=[_fp("w", 12)])])
    assert small.status is ResultStatus.COMPLETED and small.output.data_status == "INSTRUMENT_AUDIT_REQUIRED"
    assert "first-party sample 12 below the sandbox minimum 30" in small.output.audit_reasons[0]
    stale = _sig([ta._source(facts=[_fp("w", 120)])], as_of="2027-02-01T00:00:00.000Z").output
    assert stale.data_status == "INSTRUMENT_AUDIT_REQUIRED" and "stale" in stale.audit_reasons[0]
    base = ta._signal([ta._source(facts=[_fp("w", 12)])]).output  # the default diagnosis, unchanged underneath
    assert [{k: s[k] for k in b} for s, b in zip(small.output.signals, base.signals, strict=True)] == list(base.signals)
    assert small.output.used_fact_ids == base.used_fact_ids and base.data_status == "SINGLE_WINDOW"


def test_interaction_signal_refuses_without_first_party_facts():
    native = _sig([ta._source(facts=[ta._fact("c", 150, ta.W0, ta.W1)])])
    assert native.status is ResultStatus.HELD and native.output.decision == "REFUSED"
    assert "no usable first-party (website) fact" in native.output.refusals[0]
    assert native.output.signals == () and native.output.data_status == "NONE"
    for src in (ta._source(decision="PENDING", facts=[_fp("w", 120)]),  # the default's refusals stand unchanged
                ta._source(approver="user:analyst", facts=[_fp("w", 120)]),
                ta._source(facts=[{**_fp("w", 120), "synthetic": True, "evidence_class": "synthetic"}])):
        res, base = _sig([src]), ta._signal([src])
        assert res.status is ResultStatus.HELD and res.output == base.output and res.output.decision == "REFUSED"


def test_w18_variant_chain_and_finalize(reg):
    srcs = [ta._source(ta.S1, facts=[_fp("w", 12), ta._fact("c", 150, ta.W0, ta.W1)])]
    req = _ana_req("W18", "first_party_interaction_signal", source_execution_ids=[ta.S1])
    run = _ana(reg, req, sources=srcs)
    outs = [run.prior[f"s{i}"] for i in range(1, 8)]
    assert _caps(run.plan) == ["C127", "C050", "O04", "C049", "C044", "O40", "C035"] and chain_ok(outs)
    assert outs[0]["data_status"] == "INSTRUMENT_AUDIT_REQUIRED" and outs[1]["prior_sha256"] == outs[0]["sha256"]
    assert outs[2]["recommendation"]["action"] == "instrument_audit" and outs[3]["status"] == "NOT_PLANNED"
    brain = ta.FakeBrain()
    st, fields, _ = anp.finalize_analytics(brain, ta._row(req), run.plan, run.prior)
    res = fields["result"]
    assert st == "AWAITING_APPROVAL" and res["applied"] is False and res["proposal_status"] == "PENDING"
    assert brain.inserts[0]["h"] == res["payload_sha256"]
    default = _ana(reg, _ana_req("W18", source_execution_ids=[ta.S1]), sources=srcs)
    assert _caps(default.plan)[0] == "C048" and default.prior["s1"]["data_status"] == "SINGLE_WINDOW"
    refused = _ana(reg, req, sources=[ta._source(ta.S1, facts=[ta._fact("c", 150, ta.W0, ta.W1)])])
    assert set(refused.prior) == {"s1"} and refused.prior["s1"]["decision"] == "REFUSED"  # nothing proposed


# ==== W04 step 3: A38 C062 (YouTube) / C103 (WhatsApp) diagnostics ===================================================
def _w04(variant, platform="youtube", **over):
    ch = f"b-{platform}-1"
    return ObjectiveRequest(objective=f"File permitted manual evidence for channel {ch}", brand_id="b",
                            platform=platform, channel_id=ch, format=variant or "evidence",
                            manual_evidence=te._params(variant=variant, **over))


def _w04_run(reg, req):
    return _run(reg, req, te._ctx(req, channel=te.CHANNEL if req.platform == "youtube" else WA_CHANNEL))


def _o(metric, value):
    return ManualObservationIn(metric=metric, value=value, window_start=te.W0, window_end=te.W1, observed_at=te.READ)


WA = {"method": "native_ui_reading", "observations": (_o("views", 900), _o("reactions", 40))}


def test_w04_diagnostics_list_unavailable_measures_and_rebind_the_hash(reg):
    for variant, platform, over, cap, extra in (
            ("youtube_search_diagnostics", "youtube", {}, "C062", {m for m, _, _ in S.YT_DIAGNOSTICS}),
            ("whatsapp_channel_performance", "whatsapp", WA, "C103", {m for m, _, _ in S.WA_DIAGNOSTICS})):
        run, default = _w04_run(reg, _w04(variant, platform, **over)), _w04_run(reg, _w04(None, platform, **over))
        assert _caps(run.plan) == ["C046", "C047", cap, "C035"] and _caps(default.plan)[2] == "C048"
        s3, d3 = run.prior["s3"], default.prior["s3"]
        assert s3["rows"][:len(d3["rows"])] == d3["rows"]  # the default coverage rows, unchanged
        added = s3["rows"][len(d3["rows"]):]
        assert {r["metric"] for r in added} == extra and not extra & {r["metric"] for r in d3["rows"]}
        assert all(r["status"] == "NOT_REQUESTED" and r["value"] is None and r["obs_ids"] == []
                   and r["definition"]["diagnostic"] and r["definition"]["unit"] is None for r in added)
        assert (s3["coverage_ratio"], s3["evidence_sha256"]) == (d3["coverage_ratio"], d3["evidence_sha256"])
        assert s3["comparability"].startswith(d3["comparability"])
        assert s3["coverage_sha256"] == _evidence_sha({"evidence": s3["evidence_sha256"], "rows": s3["rows"]}) \
            != d3["coverage_sha256"]
        assert run.prior["s4"]["hashes"]["coverage"] == s3["coverage_sha256"]  # the snapshot binds the new hash
        assert run.prior["s4"]["entries"] == default.prior["s4"]["entries"]  # registry metrics only
        assert all(s3["checks"].values()) and set(d3["checks"].items()) <= set(s3["checks"].items())


def test_w04_diagnostics_integrity_holds(reg):
    ctr = (_o("impression_ctr", 0.04),)  # a click-through rate without its impressions is uninterpretable
    run = _w04_run(reg, _w04("youtube_search_diagnostics", observations=ctr))
    assert _status(run, "s3") is ResultStatus.HELD and "s4" not in run.prior  # no snapshot, nothing to approve
    assert run.prior["s3"]["checks"]["diag_ctr_with_denominator"] is False
    assert _status(_w04_run(reg, _w04(None, observations=ctr)), "s3") is ResultStatus.COMPLETED  # default: no check
    ok = _w04_run(reg, _w04("youtube_search_diagnostics", observations=(*ctr, _o("impressions", 5000))))
    assert _status(ok, "s3") is ResultStatus.COMPLETED and ok.prior["s3"]["checks"]["diag_ctr_with_denominator"]
    wa = _w04_run(reg, _w04("whatsapp_channel_performance", "whatsapp", method="native_ui_reading",
                            observations=(_o("views", 10), _o("reactions", 40))))
    assert _status(wa, "s3") is ResultStatus.HELD and wa.prior["s3"]["checks"]["diag_reactions_within_views"] is False
    filed = _w04_run(reg, _w04("whatsapp_channel_performance", "whatsapp", method="native_ui_reading",
                               observations=(*WA["observations"], _o("reach", 5000))))
    reach = next(r for r in filed.prior["s3"]["rows"] if r["metric"] == "reach")
    assert reach["status"] == "NOT_REQUESTED" and reach["value"] is None and "refused at step 1" in reach["reason"]
    yt = _w04_run(reg, _w04("youtube_search_diagnostics"))  # each variant reviews its own platform only
    res = S.whatsapp_channel_performance(te.FakeRT({"schema validation"}),
                                         CoverageInput.model_validate(yt.inputs["s3"]))
    assert res.status is ResultStatus.HELD and any("C103 reviews whatsapp channels only" in w for w in res.warnings)


def test_w04_variant_chain_and_finalize(reg):
    for req in (_w04("youtube_search_diagnostics"), _w04("whatsapp_channel_performance", "whatsapp", **WA)):
        run = _w04_run(reg, req)
        role_out = {s.role_id: run.prior[s.step_id] for s in run.plan.steps}
        brain = te.FakeBrain()
        st, fields, _ = ep.finalize_w04(brain, ROW04, run.plan, role_out)
        res = fields["result"]
        assert st == "AWAITING_APPROVAL" and res["published"] is False and brain.inserts[0]["h"] == res["payload_sha256"]
        assert "not live API data" in res["payload"]
        assert not any(label in res["payload"] for _, label, _ in (*S.YT_DIAGNOSTICS, *S.WA_DIAGNOSTICS))
        bad = {**role_out, "A38": {**role_out["A38"], "coverage_sha256": "0" * 64}}
        st2, _, _ = ep.finalize_w04(te.FakeBrain(), ROW04, run.plan, bad)
        assert st2 == "HELD"


# ==== request paths ==================================================================================================
class _Fake:
    def __init__(self):
        self.seen: dict = {}

    def submit(self, p, req, key, corr):
        self.seen.update(req=req, key=key)
        return True, {}


def _values(model, field="variant"):
    lit = next(a for a in typing.get_args(model.model_fields[field].annotation) if a is not type(None))
    return set(typing.get_args(lit))


def test_submit_paths_use_the_variant_as_format():
    f = _Fake()
    CentralBrain.submit_manual_evidence(f, None, "b", "youtube", "b-youtube-1", te._params(), "k0", "c")  # type: ignore[arg-type]
    default_objective = f.seen["req"].objective
    assert f.seen["req"].format == "evidence"
    for v in MANUAL_EVIDENCE_VARIANTS:
        CentralBrain.submit_manual_evidence(f, None, "b", "youtube", "b-youtube-1", te._params(variant=v), "k1",  # type: ignore[arg-type]
                                            "c")
        assert (f.seen["req"].format, f.seen["key"], f.seen["req"].objective) == (v, "manual-evidence:k1",
                                                                                   default_objective)
    CentralBrain.submit_article(f, None, "b", tar._params(), "k2", "c")  # type: ignore[arg-type]
    default_objective = f.seen["req"].objective
    assert f.seen["req"].format == "article"
    CentralBrain.submit_article(f, None, "b", tar._params(variant="article_keyword_metadata"), "k3", "c")  # type: ignore[arg-type]
    assert (f.seen["req"].format, f.seen["key"], f.seen["req"].objective) == ("article_keyword_metadata",
                                                                              "article:k3", default_objective)
    for v, wf in ANALYTICS_VARIANT_WORKFLOW.items():
        extra = {"source_execution_ids": [ta.S1]} if wf == "W18" else {}
        CentralBrain.submit_analytics(f, None, ta.B, ta._params(wf, **extra), "k4", "c")  # type: ignore[arg-type]
        default_objective = f.seen["req"].objective
        assert f.seen["req"].format == wf.lower()
        CentralBrain.submit_analytics(f, None, ta.B, ta._params(wf, variant=v, **extra), "k5", "c")  # type: ignore[arg-type]
        assert (f.seen["req"].format, f.seen["key"], f.seen["req"].objective) == (v, f"analytics-{wf.lower()}:k5",
                                                                                  default_objective)
    w13 = B6FParams.model_validate({"workflow": "W13", "w13": {**tb.DATA["W13"],
                                                               "variant": "followup_metric_definitions"}})
    CentralBrain.submit_b6f(f, None, tb.B, w13, "k6", "c")  # type: ignore[arg-type]
    assert (f.seen["req"].format, f.seen["key"]) == ("followup_metric_definitions", "b6f-w13:k6")


def test_typed_variant_fields_match_the_formats():
    from brain_nexus.agents.central_brain import contracts as C
    from brain_nexus.sandbox import models as m

    assert _values(ManualEvidenceParams) == _values(m.ManualEvidenceCreate) == set(MANUAL_EVIDENCE_VARIANTS)
    assert _values(ArticleParams) == _values(m.ArticleCreate) == set(ARTICLE_VARIANTS)
    by_wf = {w: {v for v, x in ANALYTICS_VARIANT_WORKFLOW.items() if x == w} for w in ("W16", "W17", "W18")}
    assert _values(AnalyticsParams) == {"link_tag_validation", *ANALYTICS_VARIANT_WORKFLOW}
    assert _values(m.AnalyticsMetricsCreate) == by_wf["W16"]
    assert _values(m.AnalyticsAttributionCreate) == {"link_tag_validation", *by_wf["W17"]}
    assert _values(m.AnalyticsOptimizationCreate) == by_wf["W18"]
    assert C.ANALYTICS_VARIANT_WORKFLOW == {"link_tag_validation": "W17", **ANALYTICS_VARIANT_WORKFLOW}
    assert "followup_metric_definitions" in _values(W13Input)
    typed = {*MANUAL_EVIDENCE_VARIANTS, *ARTICLE_VARIANTS, *ANALYTICS_VARIANT_WORKFLOW, "followup_metric_definitions"}
    assert typed == {v.fmt for v in VARIANTS if not v.entry.endswith("brain/executions format")}
    assert all(BY_FORMAT[v].workflow_id == w for v, w in ANALYTICS_VARIANT_WORKFLOW.items())


# ==== decision records (docs/sandbox/RC4_PLACEMENT_DECISIONS.json, tools/sandbox/rc4_partials_m40r.py) ===============
REPO = Path(__file__).resolve().parents[5]
S6_DECISIONS = {"A16/C019/W06": "M40R S6A", "A18/C022/W06": "M40R S6A", "A18/C023/W07": "M40R S6A",
                "A19/C052/W09": "M40R S6A", "A42/C037/W04": "M40R S6B", "A42/C037/W16": "M40R S6B",
                "A42/C037/W26": "M40R S6B", "A42/C046/W14": "M40R S6B", "A35/C060/W18": "M40R S6B",
                "A35/C121/W18": "M40R S6B"}
S7_UNPLACED = {f"A38/{c}/{w}" for c in ("C062", "C103") for w in ("W13", "W16", "W17", "W18", "W19")} | {
    "A38/C127/W04", "A38/C127/W13", "A38/C127/W19"}

M42_NO_STEP = {"A11/C007/W05", "A11/C007/W18", "A08/C008/W05", "A08/C009/W05", "A11/C015/W05", "A33/C059/W08"}


def _partials_tool():
    spec = importlib.util.spec_from_file_location("m41s7_rc4_partials", REPO / "tools/sandbox/rc4_partials_m40r.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_placement_decisions_record_every_triple_no_lane_could_place(reg, tmp_path):
    tool = _partials_tool()
    decisions = tool.load_decisions(REPO / "docs/sandbox/RC4_PLACEMENT_DECISIONS.json")
    assert set(decisions) == set(S6_DECISIONS) | S7_UNPLACED | M42_NO_STEP and len(decisions) == 29
    assert {t: d["lane"] for t, d in decisions.items() if t in S6_DECISIONS} == S6_DECISIONS
    assert all(decisions[t]["lane"] == "M41 S7" for t in S7_UNPLACED)
    planner = Planner(reg)
    plats = workflow_platforms()
    for t, d in decisions.items():
        role, cap, wf = t.split("/")
        assert (role, cap, wf) in reg.mappings  # an RC4 roleMapping, recorded not invented
        assert wf not in reg.declared_workflows(role, cap)  # never a placed triple (the record would be stale)
        assert d["decision_needed"] == "owner/L00" and d["status"] == "PENDING" and "verdict" not in d
        if t in M42_NO_STEP:  # the recorded cause: the role owns no step of this workflow at all
            owners = [st.owner_id for st in reg.workflows[wf].steps]
            assert d["step"] is None and d["lane"] == "M42" and role not in owners, (t, owners)
            assert f"its steps belong to {', '.join(owners)})" in d["reason"], t
            home, step = re.search(rf"{cap} runs in (W\d\d) step (\d)", d["reason"]).groups()
            assert home in reg.declared_workflows(role, cap), t
            assert reg.workflows[home].steps[int(step) - 1].owner_id == role, t
            continue
        assert reg.workflows[wf].steps[d["step"] - 1].owner_id == role
        for plat in sorted(plats.get(wf, ())):  # no format reaches the capability on the workflow's platforms
            for f in (None, *sorted(known_formats())):
                assert planner.route(wf, d["step"], role, plat, f).capability_id != cap, (t, plat, f)
    label = {"C062": "YouTube", "C103": "WhatsApp Channels", "C127": "Own Website / First-party"}
    for t in S7_UNPLACED:  # the recorded cause is the planner's own label rejection
        role, cap, wf = t.split("/")
        for plat in sorted(plats[wf]):
            d = planner.route(wf, decisions[t]["step"], role, plat, None)
            why = f"platform {label[cap]!r} does not match {plat}"
            assert any(r.capability_id == cap and r.reason == why for r in d.rejected), (t, plat)
            assert why in decisions[t]["reason"] or "does not match whatsapp / youtube" in decisions[t]["reason"]
    good = {"triple": "A38/C062/W16", "step": 3, "lane": "x", "reason": "r", "decision_needed": "owner/L00"}
    for bad in ({**good, "verdict": "placed"}, {**good, "decision_needed": "agent"}, {**good, "reason": " "},
                {**good, "triple": "A38-C062-W16"}):
        p = tmp_path / "d.json"
        p.write_text(json.dumps({"decisions": [bad]}), encoding="utf-8")
        with pytest.raises(SystemExit):  # a malformed record fails closed: it can never change a verdict
            tool.load_decisions(p)
    p.write_text(json.dumps({"decisions": [good, good]}), encoding="utf-8")
    with pytest.raises(SystemExit):
        tool.load_decisions(p)
    assert tool.load_decisions(tmp_path / "absent.json") == {}
