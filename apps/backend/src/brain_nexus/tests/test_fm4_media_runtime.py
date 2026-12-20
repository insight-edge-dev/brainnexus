"""Final mission fm-4-media: the six media handlers run through the Central Brain StepEngine from the media pipeline
(DB-free). Assets go to ``tmp_path``; no provider is called (speech is a locally encoded tone fixture)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from brain_nexus.agents.central_brain import engine as cb_engine
from brain_nexus.agents.central_brain.planner import validate_plan
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.media import loudness, subtitles
from brain_nexus.media.render import audio as raudio
from brain_nexus.media.render import capability_runtime as CR
from brain_nexus.media.render import engine, production_b9, samples
from brain_nexus.media.render import pipelines as P
from brain_nexus.media.render import stored_capabilities as SC
from brain_nexus.media import provider_assets as pa
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import LocalAssetStore

AS_OF = "2026-12-21T00:00:00Z"
T, B = "t-fm4", "brand-fm4"
needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")
TRIPLES = [("A19", "C028", "W08"), ("A19", "C028", "W09"), ("A20", "C025", "W08"), ("A20", "C025", "W09"),
           ("A20", "C025", "W10"), ("A21", "C029", "W08"), ("A21", "C029", "W09"), ("A21", "C032", "W08"),
           ("A21", "C032", "W09"), ("A22", "C063", "W08"), ("A22", "C063", "W09"), ("A43", "C030", "W10"),
           ("A43", "C030", "W26")]


def _ctx(tmp_path: Path, **kw) -> P.RenderContext:
    return P.RenderContext(store=LocalAssetStore(tmp_path / "store"), tenant_id=T, brand_id=B, as_of=AS_OF,
                           workdir=tmp_path / "work", **kw)


@pytest.fixture
def engine_calls(monkeypatch):
    calls = []
    real = cb_engine.StepEngine.execute

    def spy(self, req):
        calls.append((req.step.role_id, req.step.capability_id, req.plan.workflow_id, req.plan.plan_sha256))
        return real(self, req)

    monkeypatch.setattr(cb_engine.StepEngine, "execute", spy)
    return calls


def test_every_media_triple_has_a_valid_one_step_engine_plan():
    reg = default_registry()
    for role, cap, wf in TRIPLES:
        impl = reg.implementation(role, cap, wf)
        assert impl is not None and not impl.uses_provider, (role, cap, wf)
        plan = CR.single_step_plan(reg, role, cap, wf, impl, {"x": 1})
        v = validate_plan(plan, reg)
        assert v.valid, (role, cap, wf, v.errors)
        s = plan.steps[0]
        assert s.role_id == role and reg.workflows[wf].steps[s.workflow_step_index - 1].owner_id == role
        assert plan.spend["real_spend_cap"] == 0 and plan.approval.required and s.max_units == 0
    # a substituted capability is still a pin violation on any other step
    impl = reg.implementation("A22", "C063", "W09")
    plan = CR.single_step_plan(reg, "A22", "C063", "W09", impl, {})
    bad = plan.model_copy(update={"steps": (plan.steps[0].model_copy(update={"capability_id": "C039"}),)})
    assert not validate_plan(bad, reg).valid  # digest mismatch (tampered plan)


def test_capability_run_goes_through_the_engine_and_persists_a_record(tmp_path, engine_calls):
    ctx = _ctx(tmp_path)
    sb = {"storyboard_id": "sb-1", "frame": [1080, 1920], "fps": 30,
          "scenes": [{"scene_id": "a", "duration_ms": 1500}, {"scene_id": "b", "duration_ms": 2500}]}
    run = P.invoke_capability(ctx, "A19", "C028", "W09", {"storyboard": sb})
    assert engine_calls and engine_calls[0][:3] == ("A19", "C028", "W09") and engine_calls[0][3] == run.plan_sha256
    assert run.runtime == "central_brain.step_engine" and run.execution_id.startswith("media-")
    assert run.step_id == "s3" and run.evidence_id and run.evidence_synthetic is True
    assert run.status in ("COMPLETED", "NEEDS_REVIEW") and run.tools_used == ("video pipeline",)
    rec = json.loads(ctx.store.get(T, B, run.record_sha256))
    assert rec["record"] == "media_capability_run.v1" and rec["evidence_id"] == run.evidence_id
    assert rec["output"] == run.output and rec["synthetic"] is True and rec["approval_effect"] == "NONE"
    assert run.record_download_path.endswith(f"{run.record_sha256}/download?brand_id={B}")


def test_engine_gates_deny_unmapped_provider_backed_and_inline_media(tmp_path, engine_calls):
    ctx = _ctx(tmp_path)
    assert P.invoke_capability(ctx, "A43", "C030", "W09", {}).status == "DENIED"  # not mapped to W09
    reg = default_registry()
    role, cap, wf = next((i.role_id, i.capability_id, w) for i in reg.implementations if i.uses_provider
                         for w in sorted(i.workflows)
                         if reg.authorize_step(i.role_id, i.capability_id, w).decision.value == "ALLOW")
    prov = P.invoke_capability(ctx, role, cap, wf, {})
    assert prov.status == "DENIED" and prov.failure_class == "SPEND_DENIED"
    assert engine_calls == []  # refused before any plan step ran
    blob = "QUJD" * 400  # base64-looking run >= 1024 chars: the engine's inline-media guard refuses it
    bad = P.invoke_capability(ctx, "A21", "C032", "W09", {
        "source_segments": [{"text": blob}], "target_locales": ["es"]})
    assert bad.status == "FAILED" and bad.failure_class == "MISSING_CONTEXT" and "inline" in bad.error
    assert len(engine_calls) == 1 and bad.record_sha256  # the refusal is recorded too


def test_c032_holds_a_locale_without_a_human_translation_and_stores_ready_tracks(tmp_path, engine_calls):
    ctx = _ctx(tmp_path)
    segs = [{"text": "Save a little", "start_ms": 0, "end_ms": 2000}, {"text": "every week", "start_ms": 2000,
                                                                       "end_ms": 4000}]
    r = SC.localize(ctx, workflow_id="W09", source_segments=segs, target_locales=["es", "fr"],
                    translations=[{"locale": "es", "lines": ["Ahorra un poco", "cada semana"],
                                   "translator": "test-fixture-human-translator", "method": "human"}], glossary=[])
    assert r.status == "HELD" and engine_calls[-1][:3] == ("A21", "C032", "W09")
    tracks = {t["locale"]: t for t in r.runs[0].output["tracks"]}
    assert tracks["es"]["status"] == "READY" and tracks["fr"]["status"] == "HELD"
    assert tracks["fr"]["reasons"] == ["no human translation supplied"]
    assert [a.role for a in r.assets] == ["vtt_es"] and r.assets[0].mime_type == "text/vtt"
    assert r.runs[0].output["machine_translation"] is False


def test_c030_uses_stored_provenance_unknown_blocks_cleared_needs_human(tmp_path, engine_calls):
    ctx = _ctx(tmp_path)
    bed = raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=1000))
    up = ctx.store.put(T, B, bed + b"\x00\x00", Provenance(source="manual_upload"), label="uploaded music")
    with pytest.raises(SC.NothingToClear):
        SC.audio_clearance(_ctx(tmp_path / "empty"), workflow_id="W26")
    r = SC.audio_clearance(ctx, workflow_id="W26")  # W26 impact sweep over every stored audio asset
    assert r.status == "HELD" and r.runs[0].output["blocked"] == [up.sha256]
    assert "licence status UNKNOWN" in r.runs[0].output["decisions"][0]["reasons"]
    lic = Provenance(source="third_party", license_status="CLEARED", license_evidence_ref="test-fixture/lic-1",
                     uses=("youtube",), expires_at="2030-01-01T00:00:00Z")
    ok = ctx.store.put(T, B, bed + b"\x00\x00\x00\x00", lic, label="licensed track (fixture)")
    r2 = SC.audio_clearance(ctx, workflow_id="W10", items=[(ok.sha256, "music", "track")])
    assert r2.status == "NEEDS_REVIEW" and r2.runs[0].output["approval"] == "INDEPENDENT_HUMAN_REQUIRED"
    assert engine_calls[-1][:3] == ("A43", "C030", "W10")
    with pytest.raises(SC.StoredAssetMissing):
        SC.audio_clearance(ctx, workflow_id="W10", items=[("0" * 64, "music", "x")])


def test_c063_on_a_stored_non_video_is_held_not_skipped(tmp_path, engine_calls):
    ctx = _ctx(tmp_path)
    rec = ctx.store.put(T, B, raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=800)),
                        Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True))
    r = SC.encoding_qa(ctx, asset_sha256=rec.sha256, fmt="short_video", workflow_id="W09")
    assert r.status == "HELD" and r.runs[0].output["defects"][0].startswith("NO_RENDERED_MEDIA")
    assert engine_calls[-1][:3] == ("A22", "C063", "W09")


def test_ebur128_summary_parser():
    txt = ("Summary:\n\n  Integrated loudness:\n    I:         -21.1 LUFS\n    Threshold: -31.1 LUFS\n\n"
           "  Loudness range:\n    LRA:        20.0 LU\n\n  True peak:\n    Peak:      -0.5 dBFS\n")
    r = loudness.parse_ebur128(txt)
    assert (r.integrated_lufs, r.loudness_range_lu, r.true_peak_dbtp) == (-21.1, 20.0, -0.5)
    assert r.within_target is False and len(r.findings) == 2
    assert r.target_status == "SANDBOX_ASSUMPTION_PENDING_OWNER"
    silent = loudness.parse_ebur128(txt.replace("-21.1 LUFS", "-inf LUFS"))
    assert silent.integrated_lufs is None and silent.within_target is None


@needs_ffmpeg
def test_c029_on_a_stored_audio_measures_loudness(tmp_path, engine_calls):
    ctx = _ctx(tmp_path)
    rec = ctx.store.put(T, B, raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=3000)),
                        Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True))
    r = SC.audio_qa(ctx, asset_sha256=rec.sha256, workflow_id="W08", script="Hello there.")
    out = r.runs[0].output
    assert engine_calls[-1][:3] == ("A21", "C029", "W08") and out["speech_synthesized"] is False
    assert out["loudness"]["integrated_lufs"] is not None and out["qa"]["verdict"] == "PASS"
    assert out["voiceover_task"]["sent"] is False


@needs_ffmpeg
def test_video_render_runs_every_w09_media_capability_through_the_engine(tmp_path, engine_calls):
    sb, cap, _ = samples.w09_outputs()
    b = P.render_short_from_w09(_ctx(tmp_path), sb, cap, dims=(180, 320), preview=False, target_locales=("de",))
    runs = {r.capability_id: r for r in b.capability_runs}
    assert set(runs) == {"C028", "C063", "C029", "C032"}
    assert {c[:3] for c in engine_calls} == {("A19", "C028", "W09"), ("A22", "C063", "W09"),
                                             ("A21", "C029", "W09"), ("A21", "C032", "W09")}
    assert all(r.runtime == "central_brain.step_engine" and r.evidence_id and r.record_sha256 for r in runs.values())
    assert runs["C032"].status == "HELD"  # "de" requested, no human translation
    assert runs["C029"].output["loudness"]["measured_by"].startswith("ffmpeg ebur128")


@needs_ffmpeg
def test_provider_voice_ingest_runs_c029_on_the_decoded_voice(tmp_path, engine_calls):
    d = tmp_path / "fx"
    d.mkdir()
    (d / "tone.wav").write_bytes(raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=2000, frequency_hz=300,
                                                                          level_dbfs=-12.0)))
    engine.run_ffmpeg(["-y", "-i", "tone.wav", "-c:a", "libmp3lame", "-b:a", "64k", "out.mp3"], cwd=d)
    ref = pa.ProviderRef(provider_id="openai", model_id="test-tts-model", request_ref="req_fm4_1")
    segs = [subtitles.ScriptSegment(text="Welcome."), subtitles.ScriptSegment(text="Thanks.")]
    b = production_b9.voiceover_from_speech(_ctx(tmp_path), audio=(d / "out.mp3").read_bytes(), mime="audio/mpeg",
                                            ref=ref, segments=segs, workflow_id="W08", bed=False)
    assert [(r.role_id, r.capability_id, r.workflow_id) for r in b.capability_runs] == [("A21", "C029", "W08")]
    assert engine_calls[-1][:3] == ("A21", "C029", "W08")
    assert b.capability_runs[0].output["qa"]["checked"] and b.capability_runs[0].output["loudness"] is not None


def test_delivery_profiles_unknown_value_is_refused_never_replaced(tmp_path, monkeypatch):
    from brain_nexus.media.render import delivery

    monkeypatch.setenv(delivery.VIDEO_CODEC_ENV, "h265_whatever")
    rep = delivery.report()
    assert rep.configured_valid is False and not any(p.selected_default for p in rep.profiles)
    assert all(p.profile.licence_decision == "PENDING_OWNER" for p in rep.profiles)
    r = delivery.transcode_delivery(_ctx(tmp_path), asset_sha256="0" * 64)
    assert r["status"] == "INPUT_INVALID" and "unknown delivery profile" in r["reason"]


@needs_ffmpeg
def test_vp9_opus_webm_delivery_transcode_of_a_render(tmp_path, monkeypatch):
    from brain_nexus.media.inspect import inspect_bytes
    from brain_nexus.media.render import delivery

    monkeypatch.setenv(delivery.VIDEO_CODEC_ENV, "vp9_opus_webm")
    rep = {p.profile.profile_id: p for p in delivery.report().profiles}
    assert rep["vp9_opus_webm"].available and rep["vp9_opus_webm"].selected_default
    ctx = _ctx(tmp_path)
    sb, cap, _ = samples.w09_outputs()
    b = P.render_short_from_w09(ctx, sb, cap, dims=(180, 320), preview=False)
    r = delivery.transcode_delivery(ctx, asset_sha256=b.assets[0].asset_sha256)
    assert r["status"] == "RENDERED", r["reason"]
    a = r["asset"]
    assert (a.video_codec, a.audio_codec, a.mime_type) == ("vp9", "opus", "video/webm")
    assert a.provenance["derived_from"] == [b.assets[0].asset_sha256] and a.publish_status == "BLOCKED"
    assert inspect_bytes(ctx.store.get(T, B, a.asset_sha256)).format == "webm"
    assert abs(r["probe"]["duration_ms"] - b.assets[0].duration_ms) <= 100


def test_c025_w10_cover_from_stored_imagery_through_the_engine(tmp_path, engine_calls):
    import io

    from PIL import Image

    ctx = _ctx(tmp_path)
    buf = io.BytesIO()
    Image.new("RGB", (640, 360), "#225588").save(buf, format="PNG")
    up = ctx.store.put(T, B, buf.getvalue(), Provenance(source="manual_upload"), label="upload")
    held = SC.cover_from_concepts(ctx, workflow_id="W10", variant="16:9", concepts=[
        {"concept_id": "c1", "headline": "Budget basics", "asset_sha256": up.sha256}])
    run = held.capability_runs[0]
    assert engine_calls[-1][:3] == ("A20", "C025", "W10") and run.status == "HELD" and held.assets == ()
    assert run.output["verdicts"][0]["rights"]["status"] == "BLOCKED"  # stored upload: licence UNKNOWN
    buf2 = io.BytesIO()
    Image.new("RGB", (640, 360), "#558822").save(buf2, format="PNG")
    lic = ctx.store.put(T, B, buf2.getvalue(), Provenance(
        source="third_party", license_status="CLEARED", license_evidence_ref="test-fixture/img-1", uses=("youtube",),
        expires_at="2030-01-01T00:00:00Z"), label="licensed image (fixture)")
    b = SC.cover_from_concepts(ctx, workflow_id="W10", variant="16:9", concepts=[
        {"concept_id": "c1", "headline": "Budget basics", "asset_sha256": up.sha256},
        {"concept_id": "c2", "headline": "Save weekly", "asset_sha256": lic.sha256, "keywords": ["save"]}])
    assert b.checks["selected_concept_id"] == "c2" and b.workflow_id == "W10"
    assert b.capability_runs[0].status == "NEEDS_REVIEW" and b.capability_runs[0].runtime == "central_brain.step_engine"
    a = b.assets[0]
    assert a.provenance["derived_from"] == [lic.sha256] and a.publish_status == "BLOCKED" and (a.width, a.height) == (
        1280, 720)
    with pytest.raises(SC.StoredAssetMissing):
        SC.cover_from_concepts(ctx, workflow_id="W10", variant="16:9",
                               concepts=[{"concept_id": "x", "headline": "x", "asset_sha256": "0" * 64}])
