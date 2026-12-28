"""Mission 41 Lane C (operator-approved beyond RC4, OP-11/OP-13/OP-16): layered composition with the real local
renderer (Chromium through Playwright, FFmpeg), QC over what was rendered, component re-renders, and the
``creative_render`` media-job handler.

No database and no provider: the store is a local directory, the artwork gateway answer is a recorded mock summary.
Renders are previews (1/4 size) to keep the run short; QC therefore reports T-SCALE as a repairable failure. Skipped
when Node.js/Playwright or FFmpeg are not installed.
"""

from __future__ import annotations

import uuid

import pytest

from brain_nexus.media import media_job_exec as mx
from brain_nexus.media import media_jobs as mj
from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import dna as D
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import qc
from brain_nexus.media.creative import render as R
from brain_nexus.media.creative import repair as rp
from brain_nexus.media.render import engine
from brain_nexus.media.render.pipelines import RenderContext
from brain_nexus.media.store import LocalAssetStore

needs_renderer = pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is not installed")
needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")
pytestmark = needs_renderer

T, BR = "tenant-a", "brand-a1"
ART = {"task_id": "bf-test-art", "decision": "ALLOW", "reason": "mock", "asset": None, "synthetic": True,
       "used_in_render": False, "stand_in": "procedural_svg", "provider_id": "mock"}


def _brief(fmt: str, topic: str, platform: str = "whatsapp", seed: str = "produce", **kw) -> B.StructuredCreativeBrief:
    req = B.BriefRequest(topic=topic, format_key=fmt, platform=platform, **kw)
    return B.build_batch(tenant_id=T, brand_id=BR, requests=[req], seed=seed).briefs[0]


def _ctx(root, tenant: str = T, brand: str = BR) -> RenderContext:
    return RenderContext(store=LocalAssetStore(root / "store"), tenant_id=tenant, brand_id=brand,
                         as_of="2026-12-24T00:00:00.000Z", workdir=root / "work")


@pytest.fixture(scope="module")
def infographic(tmp_path_factory):
    root = tmp_path_factory.mktemp("m41lc-produce")
    br = _brief("financial_infographic", "Why a SIP rewards starting early")
    ctx = _ctx(root)
    return br, ctx, P.produce_brief(ctx, br, scale=4, artwork_results=ART)


def test_static_is_composed_in_stored_layers_with_rights_and_honest_labels(infographic):
    br, ctx, res = infographic
    assert res["synthetic"] is True and res["publish_status"] == "BLOCKED" and res["approval_effect"] == "NONE"
    assert res["artwork"]["used_in_render"] is False and res["artwork"]["gateway"]["decision"] == "ALLOW"
    assert res["rights"]["not_cleared"] == [] and res["rights"]["records"] >= len(res["assets"]) - 1
    assert len(res["pages"]) == len(br.units) * 1
    for pg in res["pages"]:
        assert set(pg["layers"]) == set(P.LAYERS) and sorted(pg["rendered_layers"]) == sorted(P.LAYERS)
        for sha in [pg["asset_sha256"], *pg["layers"].values()]:
            assert ctx.store.head(T, BR, sha).provenance.synthetic is True  # every layer is a stored asset
        assert pg["layer_strong_diff_pct"] <= qc.LAYER_STRONG_PCT  # the layers recompose the one-pass render
        assert pg["metrics"]["chart"] is None or pg["metrics"]["chart"]["calc_id"] == br.calculation.calc_id
    man = ctx.store.head(T, BR, res["manifest_sha256"])
    assert man.provenance.synthetic and res["primary_sha256"] == res["pages"][0]["asset_sha256"]


def test_qc_checks_what_was_rendered_and_the_ai_evaluation_never_moves_the_verdict(infographic):
    br, _ctx_, res = infographic

    class AI:
        def run(self, stage, inp):
            return ({"scores": [{"criterion": "clarity", "score": 1, "feedback": "x", "evidence_ids": []}]},
                    {"kind": "mock", "provider_id": "mock", "synthetic": True, "reservation": None})

    plain = qc.evaluate(br, res, tenant_id=T, brand_id=BR)
    advised = qc.evaluate(br, res, tenant_id=T, brand_id=BR, ai=AI())
    assert (plain.score, plain.verdict, plain.criteria, plain.checks) == \
        (advised.score, advised.verdict, advised.criteria, advised.checks)
    assert advised.advisory.kind == "mock" and plain.advisory.kind == "not_run"
    by = {c.check_id: c for c in plain.checks}
    assert not by["T-SCALE"].passed and by["T-SCALE"].repairable  # a 1/4 preview is not a deliverable
    fin_checks = [c for c in plain.checks if c.criterion == "financial_accuracy"]
    assert fin_checks and all(c.passed for c in fin_checks)  # rendered numbers == the verified calculation
    assert any(c.check_id.startswith("F-CHART") for c in plain.checks)
    for gate in ("compliance", "rights", "authorization"):
        assert all(c.passed for c in plain.checks if c.criterion == gate), gate
    assert plain.verdict == "REPAIR_REQUIRED" and plain.human_acceptance == "NOT_ACCEPTED"
    assert qc.report_digest(plain) == plain.report_sha256


def test_a_number_that_is_not_from_the_verified_calculation_holds_the_item(infographic):
    br, _ctx_, res = infographic
    import copy

    bad = copy.deepcopy(res)
    texts = bad["pages"][0]["metrics"]["texts"]
    victim = next(t for t in texts if t.get("role") in ("body", "caption", "subhead") and t.get("text"))
    victim["text"] += " Expect 18% a year."  # a fabricated figure appears on the page
    rep = qc.evaluate(br, bad, tenant_id=T, brand_id=BR)
    assert rep.verdict == "HELD" and any(h["category"] == "FINANCIAL_ACCURACY" for h in rep.mandatory_holds)


def _reference(content: str) -> D.Reference:
    return D.Reference(reference_id=f"research:{uuid.uuid4()}", source_id=str(uuid.uuid4()),
                       permission_basis="licensed", source_status="active", item_status="normalized", revoked=False,
                       synthetic=True, for_ai=True, platform="manual", observed_on="2026-12-20", title="Reference post",
                       content=content, extracted={"creative": {"composition": "data_led"}})


def test_no_reference_text_is_copied_into_a_rendered_output(infographic):
    br, _ctx_, res = infographic
    unrelated = D.analyse(_reference("Our proprietary ladder method stacks deposits into seven violet rungs that "
                                     "climb toward the summit of financial calm"), tenant_id=T, brand_id=BR)
    ok = qc.evaluate(br, res, tenant_id=T, brand_id=BR, dna_profiles=[unrelated])
    assert next(c for c in ok.checks if c.check_id == "R-DNA-COPY").passed
    # positive control: a reference that holds the rendered copy word for word is caught as a RIGHTS hold
    rendered = qc.rendered_text(res["pages"][0]["metrics"])
    copied = D.analyse(_reference("As seen elsewhere: " + rendered), tenant_id=T, brand_id=BR)
    rep = qc.evaluate(br, res, tenant_id=T, brand_id=BR, dna_profiles=[copied])
    assert not next(c for c in rep.checks if c.check_id == "R-DNA-COPY").passed
    assert rep.verdict == "HELD" and {h["category"] for h in rep.mandatory_holds} == {"RIGHTS"}


def test_a_component_repair_rerenders_only_the_failed_layers(infographic):
    br, ctx, res = infographic
    pid = res["pages"][0]["page_id"]
    check = qc.Check(check_id=f"V-FIT:{pid}", criterion="visual_design", passed=False, severity="major",
                     component="typography", target=pid, detail="test", repairable=True)
    base = qc.evaluate(br, res, tenant_id=T, brand_id=BR)
    rep = base.model_copy(update={"checks": (check,), "verdict": "REPAIR_REQUIRED"})
    plan = rp.plan(br, res, rep, attempt=1, history=[])
    assert plan.strategy == "component" and plan.render["only_layers"][pid] == ["artwork", "chart", "surface", "typography"]
    again = P.produce_brief(ctx, br, artwork_results=ART, **plan.render)
    pg0, pg1 = res["pages"][0], again["pages"][0]
    assert sorted(pg1["rendered_layers"]) == ["artwork", "chart", "surface", "typography"]
    assert pg1["layers"]["background"] == pg0["layers"]["background"]  # the stored layer bytes, not a re-render
    assert pg1["layers"]["typography"] != pg0["layers"]["typography"]  # the compact type scale was applied
    assert pg1["layer_strong_diff_pct"] <= qc.LAYER_STRONG_PCT


def test_the_media_job_handler_revalidates_the_brief_scope_and_reused_inputs(infographic, tmp_path):
    br, _ctx_, _res = infographic
    ctx = _ctx(tmp_path)
    good = mj.validate_params("creative_render", {"brief": br.model_dump(mode="json"), "scale": 4})
    tampered = br.model_dump(mode="json")
    tampered["units"][0]["headline"] = "Guaranteed 30% returns"
    cases = {
        "BRIEF_DIGEST_MISMATCH": ({**good, "brief": tampered}, ctx),
        "BRIEF_SCOPE_MISMATCH": (good, _ctx(tmp_path, brand="brand-a2")),
        "BRIEF_INVALID": ({**good, "brief": {"brief_id": "bf-x"}}, ctx),
    }
    for want, (params, c) in cases.items():
        with pytest.raises(mx.JobFailure) as e:
            mx.run_handler("creative_render", params, {}, c, lambda *_a: None)
        assert e.value.code == "INPUT_INVALID" and want in e.value.detail
    pid = f"{br.units[0].unit_id}_{br.visual.aspects[0].replace(':', 'x')}"
    missing = {**good, "reuse": {pid: {"artwork": "f" * 64}}}
    with pytest.raises(mx.JobFailure) as e:
        mx.run_handler("creative_render", missing, {}, ctx, lambda *_a: None)
    assert e.value.code == "INPUT_ASSET_NOT_FOUND"  # another brand's (or no) layer can never be reused
    for bad in ({"internal": {"artwork": ART}}, {"overrides": {"x1": {}}}, {"only_layers": {pid: ["logo"]}},
                {"scale": 9}, {"repair_of": "qc-zz"}):
        with pytest.raises(mj.MediaJobError):
            mj.validate_params("creative_render", {**good, **bad})
    out, primary = mx.run_handler("creative_render", good, {"artwork": ART}, ctx, lambda *_a: None)
    assert primary == out["primary_sha256"] and out["artwork"]["gateway"] == ART  # replayed, never requested
    assert out["synthetic"] is True and out["publish_status"] == "BLOCKED"


def _same(a, b) -> bool:  # stored records come back through JSON (tuples become lists)
    import json

    return json.loads(json.dumps(a, default=str)) == json.loads(json.dumps(b, default=str))


@needs_ffmpeg
def test_motion_graphic_is_a_validated_video_without_captions(tmp_path):
    br = _brief("motion_graphic", "Expense ratio")
    ctx = _ctx(tmp_path)
    res = P.produce_brief(ctx, br, scale=4, artwork_results=ART)
    v = res["video"]
    assert v["validation"]["verdict"] in ("PASS", "PASS_WITH_FLAGS"), v["validation"]
    assert v["duration_ms"] <= 30_000 and len(v["scenes"]) == len(br.units)
    assert all(sc.get("keyframe_sha256") for sc in v["scenes"])
    lufs = (v["validation"].get("loudness") or {}).get("integrated_lufs")
    assert lufs is not None and abs(float(lufs) - (-16.0)) <= 1.5
    roles = {a["role"] for a in res["assets"]}
    assert {"video", "storyboard", "manifest", "audio_mix", "poster", "scene_keyframe"} <= roles
    assert not {"srt", "vtt"} & roles  # no narration in a motion graphic: the on-screen type carries the message
    rep = qc.evaluate(br, res, tenant_id=T, brand_id=BR)
    assert next(c for c in rep.checks if c.check_id == "T-LOUDNESS").passed
    other = _brief("motion_graphic", "Inflation and your savings", seed="other")
    with pytest.raises(P.CreativeProductionError) as e:  # a prior production of another brief is refused
        P.produce_brief(ctx, other, video_repair={"components": ["audio"],
                                                  "prior_manifest_sha256": res["manifest_sha256"]})
    assert e.value.code == "REPAIR_INPUT_MISMATCH"


@needs_ffmpeg
def test_voiced_short_audio_and_caption_repair_remixes_the_stored_scenes(tmp_path):
    br = _brief("faceless_short", "Fund costs and expense ratio", "youtube", units=3)
    ctx = _ctx(tmp_path)
    res = P.produce_brief(ctx, br, scale=4, artwork_results=ART)
    v = res["video"]
    assert v["validation"]["verdict"] in ("PASS", "PASS_WITH_FLAGS") and v["duration_ms"] <= 60_000
    assert v["srt_sha256"] and v["vtt_sha256"] and v["audio"]["ducked"] and v["audio"]["normalized"]
    assert "SYNTHETIC" in v["audio"]["voice"] and "SYNTHETIC" in v["audio"]["music"]  # never presented as real
    gain = float(v["audio"]["music_gain_db"])
    remix = P.produce_brief(ctx, br, artwork_results=ART, video_repair={
        "components": ["audio", "subtitle"], "prior_manifest_sha256": res["manifest_sha256"],
        "music_gain_db": gain - 6.0, "min_cue_ms": 2200})  # the shortest cue lasts 1.9 s as planned
    rv = remix["video"]
    assert rv["repaired_components"] == ["audio", "subtitle"]
    assert rv["joined_sha256"] == v["joined_sha256"] and _same(rv["scenes"], v["scenes"])  # no scene re-rendered
    assert rv["storyboard_asset_sha256"] == v["storyboard_asset_sha256"]
    assert float(rv["audio"]["music_gain_db"]) == gain - 6.0 and rv["min_cue_ms"] >= 2200
    assert rv["primary_sha256"] != v["primary_sha256"] and rv["srt_sha256"] != v["srt_sha256"]
    assert rv["validation"]["verdict"] in ("PASS", "PASS_WITH_FLAGS")
    if res.get("thumbnail"):  # the thumbnail is reused, not re-rendered
        assert remix["thumbnail"]["asset_sha256"] == res["thumbnail"]["asset_sha256"]
