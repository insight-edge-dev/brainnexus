"""Batch 9 lane 4: FFmpeg deployment (BN_FFMPEG_PATH, capability probe, licence policy, encoder selection), provider
image/speech ingestion with provenance, voiced video assembly with ducking, template-based thumbnails, retention.

Pure tests: no Postgres, Temporal, network or provider. "Provider" responses are hand-built fakes in the documented
response shapes (Images API ``data[].b64_json``/``url``; speech bytes); every file is written to ``tmp_path`` and
measured back (Pillow, ``ffmpeg -i``, ``media.inspect``, sha256).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from brain_nexus.connectors.adapters.mock_media import MockAssetStore
from brain_nexus.connectors.provider_types import Operation, ProviderResponse, Usage
from brain_nexus.media import provider_assets as pa
from brain_nexus.media import retention, subtitles, templates
from brain_nexus.media.inspect import inspect_bytes
from brain_nexus.media.render import audio as raudio
from brain_nexus.media.render import engine, ffmpeg_caps, production, production_b9, samples
from brain_nexus.media.render import pipelines as P
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import LocalAssetStore

AS_OF = "2026-12-20T00:00:00Z"
T, B = "t-b94", "brand-b94"
REF = pa.ProviderRef(provider_id="openai", model_id="test-image-model", request_ref="req_test_0001")
needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in (ffmpeg_caps.FFMPEG_PATH_ENV, ffmpeg_caps.LICENSE_POLICY_ENV, ffmpeg_caps.ENCODERS_ENV,
              templates.TEMPLATES_FILE_ENV, templates.FONTS_DIR_ENV, retention.RETENTION_FILE_ENV):
        monkeypatch.delenv(k, raising=False)
    yield


def _ctx(tmp_path: Path, **kw) -> P.RenderContext:
    return P.RenderContext(store=LocalAssetStore(tmp_path / "store"), tenant_id=T, brand_id=B, as_of=AS_OF,
                           workdir=tmp_path / "work", **kw)


def _png(w: int = 96, h: int = 64, color: str = "#336699", fmt: str = "PNG") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (w, h), color).save(out, format=fmt)
    return out.getvalue()


def _probe_stored(ctx: P.RenderContext, sha: str, tmp_path: Path, name: str) -> engine.ProbeInfo:
    data = ctx.store.get(T, B, sha)
    assert hashlib.sha256(data).hexdigest() == sha
    p = tmp_path / name
    p.write_bytes(data)
    return engine.probe(p)


# ---- FFmpeg deployment -----------------------------------------------------------------------------------------
ENC_SAMPLE = """Encoders:
 V..... = Video
 ------
 V....D libx264              libx264 H.264
 V....D h264_mf              H264 via MediaFoundation (codec h264)
 A....D aac                  AAC (Advanced Audio Coding)
 A....D pcm_s16le            PCM signed 16-bit little-endian
"""


def test_probe_parsers_and_licence_classes():
    assert {"libx264", "h264_mf", "aac", "pcm_s16le"} <= ffmpeg_caps.parse_codec_list(ENC_SAMPLE)
    v, flags = ffmpeg_caps.parse_version("ffmpeg version 9.0.2-x Copyright\nconfiguration: --enable-gpl --enable-libx264\n")
    assert v == "9.0.2-x" and "--enable-gpl" in flags
    assert ffmpeg_caps.licence_class(flags) == "GPL"
    assert ffmpeg_caps.licence_class(("--enable-shared",)) == "LGPL"
    assert ffmpeg_caps.licence_class(("--enable-gpl", "--enable-nonfree")) == "NONFREE_NOT_REDISTRIBUTABLE"
    assert ffmpeg_caps.licence_class(()) == "UNKNOWN"
    assert ffmpeg_caps.encoder_args("libopenh264", width=1920, height=1080, fps=30)[:2] == ["-c:v", "libopenh264"]
    assert "-crf" in ffmpeg_caps.encoder_args("libx264", width=64, height=64, fps=30)
    with pytest.raises(ValueError):
        ffmpeg_caps.encoder_args("h264_vaapi", width=64, height=64, fps=30)


def test_bn_ffmpeg_path_is_exclusive_and_never_falls_back(tmp_path, monkeypatch):
    monkeypatch.setenv(ffmpeg_caps.FFMPEG_PATH_ENV, "relative/ffmpeg.exe")
    assert engine.ffmpeg_path() is None and engine.capabilities().status == "RENDERER_UNAVAILABLE"
    monkeypatch.setenv(ffmpeg_caps.FFMPEG_PATH_ENV, str(tmp_path / "missing-ffmpeg.exe"))
    c = engine.capabilities()
    assert engine.ffmpeg_path() is None and c.path_source == "BN_FFMPEG_PATH" and "does not point" in c.reason
    b = P.render_short_from_w09(_ctx(tmp_path), *samples.w09_outputs()[:2])
    assert b.status == "RENDERER_UNAVAILABLE"
    fake = tmp_path / "not-ffmpeg.txt"
    fake.write_text("not a binary\n")
    monkeypatch.setenv(ffmpeg_caps.FFMPEG_PATH_ENV, str(fake))
    assert engine.capabilities().status == "RENDERER_UNAVAILABLE"  # does not identify as FFmpeg


@needs_ffmpeg
def test_configured_binary_probe_reports_licence_flags_and_encoder(monkeypatch):
    wheel = engine._ffmpeg_from_wheel()
    monkeypatch.setenv(ffmpeg_caps.FFMPEG_PATH_ENV, wheel)
    c = engine.capabilities()
    assert c.status == "AVAILABLE" and c.path_source == "BN_FFMPEG_PATH" and c.version
    assert c.enable_gpl is True and c.licence_class == "GPL" and c.licence_decision == "PENDING_OWNER"
    assert c.selected_h264_encoder == "libx264" and c.selected_encoder_gpl is True and c.h264_trials["libx264"]
    assert c.aac_encoder and c.filters["sidechaincompress"] and len(c.binary_sha256 or "") == 64
    assert "\\" not in (c.binary_name or "") and "/" not in (c.binary_name or "")  # no host path in output


@needs_ffmpeg
def test_lgpl_only_policy_refuses_a_gpl_build_but_images_still_render(tmp_path, monkeypatch):
    monkeypatch.setenv(ffmpeg_caps.LICENSE_POLICY_ENV, "lgpl_only")
    assert engine.ffmpeg_path() is None
    c = engine.capabilities()
    assert c.status == "RENDERER_UNAVAILABLE" and "--enable-gpl" in c.reason and c.enable_gpl
    sb, cap, _ = samples.w09_outputs()
    assert P.render_short_from_w09(_ctx(tmp_path), sb, cap).status == "RENDERER_UNAVAILABLE"
    assert P.render_thumbnail(_ctx(tmp_path), headline="Still works", variant="16:9").status == "RENDERED"


@needs_ffmpeg
def test_no_usable_encoder_in_preference_is_renderer_unavailable(tmp_path, monkeypatch, request):
    monkeypatch.setenv(ffmpeg_caps.ENCODERS_ENV, "libopenh264")
    # Host-independent: some FFmpeg builds (e.g. the CI runner's) do ship libopenh264, so the trial encode is forced
    # to fail rather than relying on the encoder being absent from the local build.
    monkeypatch.setattr(ffmpeg_caps, "_trial", lambda exe, encoder: False)
    ffmpeg_caps.clear_cache()
    request.addfinalizer(ffmpeg_caps.clear_cache)
    c = engine.capabilities()
    assert c.status == "RENDERER_UNAVAILABLE" and "no usable H.264 encoder" in c.reason
    sb, cap, _ = samples.w09_outputs()
    b = P.render_short_from_w09(_ctx(tmp_path), sb, cap, dims=(270, 480), preview=False)
    assert b.status == "RENDERER_UNAVAILABLE" and "RENDERER_UNAVAILABLE" in b.reason


@needs_ffmpeg
def test_non_gpl_encoder_selection_renders_h264_when_the_host_supports_it(tmp_path, monkeypatch):
    monkeypatch.setenv(ffmpeg_caps.ENCODERS_ENV, "h264_mf,h264_qsv,h264_amf,h264_nvenc,libopenh264")
    c = engine.capabilities()
    if c.status != "AVAILABLE":
        pytest.skip(f"no non-GPL H.264 encoder usable on this host: {c.reason}")
    assert c.selected_encoder_gpl is False
    ctx = _ctx(tmp_path)
    sb, cap, _ = samples.w09_outputs()
    b = P.render_short_from_w09(ctx, sb, cap, dims=(270, 480), preview=False)
    assert b.checks["encoder"]["h264_encoder"] == c.selected_h264_encoder
    pi = _probe_stored(ctx, next(a for a in b.assets if a.role == "video").asset_sha256, tmp_path, "mf.mp4")
    assert (pi.video_codec, pi.width, pi.height, pi.audio_codec) == ("h264", 270, 480, "aac")


# ---- provider image ingestion ----------------------------------------------------------------------------------
def test_b64_image_response_is_stored_provider_generated_with_rights_blocked(tmp_path):
    st = LocalAssetStore(tmp_path)
    png = _png(1024, 1024)
    resp = {"created": 1, "data": [{"b64_json": base64.b64encode(png).decode(), "revised_prompt": "x"}],
            "output_format": "png", "size": "1024x1024", "usage": {"input_tokens": 10, "output_tokens": 20}}
    [a] = pa.ingest_image_response(st, T, B, resp, REF, as_of=AS_OF)
    assert a.sha256 == hashlib.sha256(png).hexdigest() and (a.width, a.height) == (1024, 1024)
    assert a.provider_generated and not a.synthetic and a.source_field == "b64_json" and a.warnings == ()
    rec = st.head(T, B, a.sha256)
    assert rec.provenance.source == "provider_generated" and rec.provenance.license_status == "UNKNOWN"
    assert rec.provenance.request_id == "req_test_0001" and "test-image-model" in rec.provenance.recorded_by
    assert "PROVIDER-GENERATED" in rec.label and "test-image-model" in rec.label
    assert a.rights["status"] == "BLOCKED" and a.publish_status == "BLOCKED"
    assert st.get(T, B, a.sha256) == png  # content addressed, re-hashed on read


def test_image_response_refusals_fail_closed(tmp_path):
    st = LocalAssetStore(tmp_path)
    good = base64.b64encode(_png()).decode()

    def code(resp, ref=REF, **kw):
        with pytest.raises(pa.ProviderMediaError) as e:
            pa.ingest_image_response(st, T, B, resp, ref, as_of=AS_OF, **kw)
        return e.value.code

    assert code({"data": []}) == "IMAGE_RESPONSE_EMPTY"
    assert code({"data": [{"b64_json": "not base64!!"}]}) == "IMAGE_RESPONSE_INVALID"
    assert code({"data": [{"b64_json": base64.b64encode(b"GIF89a....").decode()}]}) == "IMAGE_INVALID"
    assert code({"data": [{"b64_json": base64.b64encode(b"\x89PNG\r\n\x1a\nbroken").decode()}]}) == "IMAGE_INVALID"
    assert code({"data": [{"url": "https://img.example/x.png"}]}) == "IMAGE_URL_FETCH_NOT_AUTHORIZED"
    assert code({"data": [{"b64_json": good}]}, synthetic_response=True) == "SYNTHETIC_NOT_PROVIDER"
    mock_ref = pa.ProviderRef(provider_id="mock", model_id="m", request_ref="r1")
    assert code({"data": [{"b64_json": good}]}, ref=mock_ref) == "PROVENANCE_INCOMPLETE"
    assert st.list(T, B) == []  # nothing stored on any refusal


def test_url_image_needs_an_authorized_fetcher_and_allowlisted_https_host(tmp_path):
    st = LocalAssetStore(tmp_path)
    png = _png(64, 64, "#aa0000")
    calls: list[str] = []

    def fetcher(url: str) -> bytes:  # injected fake (no network)
        calls.append(url)
        return png

    hosts = frozenset({"files.example"})
    with pytest.raises(pa.ProviderMediaError):  # http is refused even with a fetcher
        pa.ingest_image_response(st, T, B, {"data": [{"url": "http://files.example/a.png"}]}, REF, as_of=AS_OF,
                                 fetcher=fetcher, allowed_url_hosts=hosts)
    with pytest.raises(pa.ProviderMediaError):  # host not allow-listed
        pa.ingest_image_response(st, T, B, {"data": [{"url": "https://evil.example/a.png"}]}, REF, as_of=AS_OF,
                                 fetcher=fetcher, allowed_url_hosts=hosts)
    assert calls == []
    [a] = pa.ingest_image_response(st, T, B, {"data": [{"url": "https://files.example/a.png"}], "size": "32x32"},
                                   REF, as_of=AS_OF, fetcher=fetcher, allowed_url_hosts=hosts)
    assert calls == ["https://files.example/a.png"] and a.source_field == "url"
    assert any("declared size" in w for w in a.warnings)


def test_webp_is_reencoded_losslessly_to_png(tmp_path):
    webp = _png(40, 30, "#00aa00", fmt="WEBP")
    [a] = pa.ingest_image_response(LocalAssetStore(tmp_path), T, B,
                                   {"data": [{"b64_json": base64.b64encode(webp).decode()}], "output_format": "webp"},
                                   REF, as_of=AS_OF)
    assert a.mime_type == "image/png" and (a.width, a.height) == (40, 30) and "re-encoded" in a.warnings[0]


def _fake_gateway(response: ProviderResponse | None):
    out = SimpleNamespace(decision=SimpleNamespace(value="ALLOW" if response else "DENY"), reason="fake",
                          error=None, response=response)
    return SimpleNamespace(execute=lambda principal, scope, request: out), SimpleNamespace(scope=None)


def test_gateway_image_answer_is_ingested_only_when_non_synthetic(tmp_path):
    from brain_nexus.media.provider_tasks import ImageTask

    sink_store = MockAssetStore(synthetic=False)  # the adapter's default sink (in-memory, no network)
    png = _png(128, 72)
    ref = sink_store.sink(png, "image/png", {"provider_id": "openai", "model_id": "img-model", "request_id": "req_9",
                                             "synthetic": False})
    real = ProviderResponse(idempotency_key="k" * 10, provider_id="openai", model_id="img-model",
                            operation=Operation.IMAGE, asset=ref, usage=Usage(), synthetic=False)
    gw, principal = _fake_gateway(real)
    ctx = _ctx(tmp_path, gateway=gw, principal=principal, asset_reader=sink_store.reader)
    task = ImageTask(task_id="img-1", brief="a calm abstract shape", width=128, height=72)
    r = production.generate_image(ctx, task, provider_id="openai")
    assert r["provider_generated_pixels"] is True and r["synthetic"] is False
    assert r["ingested"]["sha256"] == hashlib.sha256(png).hexdigest()
    assert r["ingested"]["rights"]["status"] == "BLOCKED"
    # a mock (synthetic) answer is never used as pixels
    mock_ref = MockAssetStore().sink(png, "image/png", {"provider_id": "mock", "synthetic": True})
    gw2, _ = _fake_gateway(real.model_copy(update={"asset": mock_ref, "synthetic": True, "provider_id": "mock"}))
    ctx2 = _ctx(tmp_path / "2", gateway=gw2, principal=principal, asset_reader=sink_store.reader)
    r2 = production.generate_image(ctx2, task)
    assert r2["provider_generated_pixels"] is False and r2["asset_is_mock"] and ctx2.store.list(T, B) == []
    # tampered bytes: hash mismatch refused
    bad = ref.model_copy(update={"sha256": "0" * 64})
    with pytest.raises(pa.ProviderMediaError) as e:
        pa.ingest_gateway_asset(ctx.store, T, B, bad, lambda _r: png, as_of=AS_OF)
    assert e.value.code == "ASSET_HASH_MISMATCH"


# ---- provider speech -------------------------------------------------------------------------------------------
def _fake_speech_mp3(tmp_path: Path, ms: int = 4200) -> bytes:
    """Stand-in for a provider speech response body: an MP3 encoded locally from a tone (test fixture only)."""
    d = tmp_path / "speech-fixture"
    d.mkdir(parents=True, exist_ok=True)
    (d / "tone.wav").write_bytes(raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=ms, frequency_hz=300,
                                                                          level_dbfs=-12.0)))
    engine.run_ffmpeg(["-y", "-i", "tone.wav", "-c:a", "libmp3lame", "-b:a", "64k", "out.mp3"], cwd=d)
    return (d / "out.mp3").read_bytes()


SEGS = [subtitles.ScriptSegment(text="Welcome to the lesson on saving."),
        subtitles.ScriptSegment(text="Small steps add up over time."),
        subtitles.ScriptSegment(text="Thanks for watching.")]


def test_cue_retiming_scales_to_the_measured_duration():
    timed = [subtitles.ScriptSegment(text="a b c", start_ms=0, end_ms=2000),
             subtitles.ScriptSegment(text="d e f", start_ms=2000, end_ms=4000)]
    cues = pa.retime_cues(timed, 5000)
    assert cues[0].start_ms == 0 and cues[-1].end_ms == 5000 and cues[1].start_ms == 2500
    untimed = pa.retime_cues(SEGS, 9000)
    assert untimed[0].start_ms == 0 and untimed[-1].end_ms == 9000
    assert all(a.end_ms <= b.start_ms for a, b in zip(untimed, untimed[1:], strict=False))


@needs_ffmpeg
def test_provider_speech_is_decoded_measured_and_cues_resynced(tmp_path):
    ctx = _ctx(tmp_path)
    mp3 = _fake_speech_mp3(tmp_path)
    assert inspect_bytes(mp3).format == "mp3"
    ref = pa.ProviderRef(provider_id="openai", model_id="test-tts-model", request_ref="req_speech_1")
    b = production_b9.voiceover_from_speech(ctx, audio=mp3, mime="audio/mpeg", ref=ref, segments=SEGS,
                                            workflow_id="W09")
    assert b.status == "RENDERED" and b.synthetic is False and b.checks["voice_generated"] is True
    roles = {a.role: a for a in b.assets}
    wav = roles["voiceover"]
    measured = b.checks["measured_duration_ms"]
    assert abs(measured - 4200) <= 80 and wav.duration_ms == measured and wav.mime_type == "audio/wav"
    assert wav.provenance["source"] == "provider_generated" and wav.provenance["derived_from"] == [
        roles["voiceover_provider_original"].asset_sha256]
    assert roles["voiceover_provider_original"].mime_type == "audio/mpeg" and not wav.synthetic
    srt = ctx.store.get(T, B, roles["srt"].asset_sha256).decode()
    cues, errs = subtitles.parse_subtitles(srt, "srt")
    assert not errs and cues[-1].end_ms == measured and b.checks["subtitle_sync"]["in_sync"]
    mix = roles["voiceover_mix"]  # ducked over a synthetic bed: synthetic composite, BLOCKED
    assert mix.synthetic and set(mix.provenance["derived_from"]) == {wav.asset_sha256, roles["music_bed"].asset_sha256}
    assert all(a.publish_status == "BLOCKED" for a in b.assets)
    with pytest.raises(pa.ProviderMediaError):  # declared mime must match the bytes
        pa.ingest_provider_speech(ctx.store, T, B, mp3, "audio/wav", ref, segments=SEGS, as_of=AS_OF,
                                  workdir=tmp_path / "w2")


def test_mock_voiceover_path_stays_labelled_not_a_voice(tmp_path):
    b = production.prepare_voiceover(_ctx(tmp_path), segments=SEGS, workflow_id=None, task_id="vo-1")
    ph = next(a for a in b.assets if a.role == "voiceover_placeholder")
    assert "NOT a voice" in ph.label and ph.synthetic and b.checks["voice_generated"] is False


@needs_ffmpeg
def test_assemble_allows_uncleared_provider_voice_only_for_the_voice_input(tmp_path):
    w = tmp_path / "a"
    w.mkdir()
    tone = raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=800))
    (w / "v.wav").write_bytes(tone)
    sha = hashlib.sha256(tone).hexdigest()
    prov = Provenance(source="provider_generated", provider_id="openai", request_id="r1")
    voice = raudio.AudioInput(path=w / "v.wav", sha256=sha, provenance=prov)
    with pytest.raises(raudio.RightsNotCleared):
        raudio.assemble(out=w / "o.wav", duration_ms=800, voice=voice, as_of=AS_OF)
    assert raudio.assemble(out=w / "o.wav", duration_ms=800, voice=voice, as_of=AS_OF,
                           allow_uncleared_provider_voice=True).path.is_file()
    with pytest.raises(raudio.RightsNotCleared):  # an uncleared music input is still refused
        raudio.assemble(out=w / "o2.wav", duration_ms=800, music=voice, as_of=AS_OF,
                        allow_uncleared_provider_voice=True)


@needs_ffmpeg
@pytest.mark.parametrize("fmt", ["short_video", "long_video"])
def test_voiced_video_muxes_the_provider_voice_ducked_with_resynced_captions(tmp_path, fmt):
    ctx = _ctx(tmp_path)
    ref = pa.ProviderRef(provider_id="openai", model_id="test-tts-model", request_ref="req_speech_2")
    vo = production_b9.voiceover_from_speech(ctx, audio=_fake_speech_mp3(tmp_path, 5000), mime="audio/mpeg", ref=ref,
                                             segments=SEGS, bed=False)
    wav = next(a for a in vo.assets if a.role == "voiceover")
    srt = ctx.store.get(T, B, next(a for a in vo.assets if a.role == "srt").asset_sha256).decode()
    sb = (samples.w09_outputs() if fmt == "short_video" else samples.w08_outputs())[0]
    dims = (270, 480) if fmt == "short_video" else (480, 270)
    b = production_b9.render_voiced_video(ctx, fmt=fmt, storyboard=sb, voice_wav_sha256=wav.asset_sha256,
                                          cues_srt=srt, dims=dims, preview=True)
    assert b.status in ("RENDERED", "RENDERED_WITH_ISSUES"), b.reason
    assert b.checks["voice"]["ducked_under_bed"] and b.checks["voice"]["provider_generated"]
    vid = next(a for a in b.assets if a.role == "video")
    pi = _probe_stored(ctx, vid.asset_sha256, tmp_path, f"{fmt}.mp4")
    assert (pi.video_codec, pi.pix_fmt, pi.audio_codec, pi.sample_rate_hz) == ("h264", "yuv420p", "aac", 48000)
    assert (pi.width, pi.height) == dims and abs(pi.duration_ms - b.checks["duration_ms"]) <= 100
    audio = next(a for a in b.assets if a.role == "audio")
    assert wav.asset_sha256 in audio.provenance["derived_from"]
    assert b.checks["subtitle_sync"]["in_sync"] and b.checks["burned_in_subtitles"]
    assert {"poster", "preview", "srt", "vtt"} <= {a.role for a in b.assets}
    assert all(a.publish_status == "BLOCKED" for a in b.assets)


# ---- templates + thumbnails ------------------------------------------------------------------------------------
def _write_templates(tmp_path: Path, monkeypatch, approval: dict | None, font: dict | None = None) -> None:
    t = {"template_id": "acme.v1", "brand_id": B, "name": "Acme", "author_principal": "user:author",
         "palette": {"background": "#101820", "primary": "#FEE715", "text": "#FFFFFF", "accent": "#FEE715"},
         "typography": font or {"family": "Bundled", "licence": "CC0-1.0"},
         "safe_areas": {"thumbnail_16x9": {"width": 1280, "height": 720, "top_px": 40, "bottom_px": 40,
                                           "left_px": 60, "right_px": 60}},
         "human_approval": approval}
    p = tmp_path / "templates.json"
    p.write_text(json.dumps({"templates": [t]}))
    monkeypatch.setenv(templates.TEMPLATES_FILE_ENV, str(p))


def test_default_template_is_sandbox_and_approval_needs_a_complete_human_record(tmp_path, monkeypatch):
    d = templates.resolve_template(B)
    assert d.status == "SANDBOX_NOT_BRAND_APPROVED" and not d.brand_approved and d.synthetic
    assert {"thumbnail_16x9", "thumbnail_9x16", "short_video", "long_video"} <= set(d.safe_areas)
    _write_templates(tmp_path, monkeypatch, None)
    assert templates.resolve_template(B, "acme.v1").status == "PENDING_HUMAN_APPROVAL"
    _write_templates(tmp_path, monkeypatch, {"approver_principal": "user:author", "approver_kind": "human",
                                             "approval_ref": "APR-test-1", "approved_at": AS_OF})
    t = templates.resolve_template(B, "acme.v1")
    assert t.status == "PENDING_HUMAN_APPROVAL" and "self-approval" in t.problems[0]
    _write_templates(tmp_path, monkeypatch, {"approver_principal": "agent:brand-bot", "approver_kind": "human",
                                             "approval_ref": "APR-test-1", "approved_at": AS_OF})
    assert templates.resolve_template(B, "acme.v1").status == "PENDING_HUMAN_APPROVAL"
    _write_templates(tmp_path, monkeypatch, {"approver_principal": "user:reviewer", "approver_kind": "system",
                                             "approval_ref": "APR-test-1", "approved_at": AS_OF})
    lst = templates.list_templates(B)
    assert [i["template_id"] for i in lst["items"]] == ["sandbox.template.v1"] and lst["load_errors"]
    _write_templates(tmp_path, monkeypatch, {"approver_principal": "user:reviewer", "approver_kind": "human",
                                             "approval_ref": "APR-test-1", "approved_at": AS_OF})
    ok = templates.resolve_template(B, "acme.v1")
    assert ok.status == "APPROVED_BY_HUMAN_RECORD" and ok.brand_approved and not ok.synthetic and ok.label == ""
    with pytest.raises(LookupError):
        templates.resolve_template("other-brand", "acme.v1")
    assert not any(n.startswith(("approve", "set_approv", "mark_approv")) for n in dir(templates))


def test_template_fonts_must_be_open_licensed_and_sha_pinned(tmp_path, monkeypatch):
    fonts = tmp_path / "fonts"
    fonts.mkdir()
    data = engine.font_bytes()
    (fonts / "f.ttf").write_bytes(data)
    monkeypatch.setenv(templates.FONTS_DIR_ENV, str(fonts))
    good = {"family": "Aileron", "file": "f.ttf", "sha256": hashlib.sha256(data).hexdigest(), "licence": "CC0-1.0"}
    _write_templates(tmp_path, monkeypatch, None, good)
    assert templates.resolve_template(B, "acme.v1").font_file_verified
    for bad, why in (({**good, "sha256": "0" * 64}, "pinned sha256"), ({**good, "licence": "Proprietary"}, "licence"),
                     ({**good, "file": "../escape.ttf"}, "not found")):
        _write_templates(tmp_path, monkeypatch, None, bad)
        t = templates.resolve_template(B, "acme.v1")
        assert not t.font_file_verified and any(why in p for p in t.problems)


def test_thumbnail_composed_from_a_provider_image_with_templates(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    [img] = pa.ingest_image_response(ctx.store, T, B, {"data": [{"b64_json": base64.b64encode(
        _png(1536, 1024, "#204060")).decode()}]}, REF, as_of=AS_OF)
    b = production_b9.compose_thumbnail(ctx, headline="Save a little every week", variant="16:9",
                                        base_sha256=img.sha256)
    a = b.assets[0]
    # text over an image: contrast cannot be verified automatically, so it is never reported OK (human review)
    assert b.status == "RENDERED_WITH_ISSUES" and b.checks["blocks"][0]["contrast_ok"] is False
    assert b.checks["blocks"][0]["fits"] and b.checks["blocks"][0]["safe_area_ok"]
    assert (a.width, a.height) == (1280, 720) and a.mime_type == "image/jpeg"
    assert a.synthetic and a.provenance["derived_from"] == [img.sha256]  # SANDBOX template => synthetic composite
    assert b.checks["base_image"]["provider_generated"] and b.checks["base_image"]["rights"]["status"] == "BLOCKED"
    _write_templates(tmp_path, monkeypatch, {"approver_principal": "user:reviewer", "approver_kind": "human",
                                             "approval_ref": "APR-test-2", "approved_at": AS_OF})
    b2 = production_b9.compose_thumbnail(ctx, headline="Save a little", variant="16:9", base_sha256=img.sha256,
                                         template_id="acme.v1", image_format="png")
    a2 = b2.assets[0]
    assert not a2.synthetic and a2.provenance["source"] == "sandbox_rendered" and a2.rights["status"] == "BLOCKED"
    assert b2.checks["template"]["status"] == "APPROVED_BY_HUMAN_RECORD"
    with Image.open(io.BytesIO(ctx.store.get(T, B, a2.asset_sha256))) as im:
        assert im.size == (1280, 720) and im.getpixel((5, 5)) != (255, 255, 255)
    assert production_b9.compose_thumbnail(ctx, headline="x", variant="9:16", template_id="acme.v1").status == \
        "INPUT_INVALID"  # template has no 9:16 safe area
    assert production_b9.compose_thumbnail(ctx, headline="x", variant="16:9", base_sha256="a" * 64).status == \
        "INPUT_INVALID"


# ---- retention -------------------------------------------------------------------------------------------------
class _FakeRegistry:
    def __init__(self, items):
        self.items, self.transitions = items, []

    def expire_due(self, tenant_id, brand_id, *, actor_id, now):
        n = 0
        for a in self.items:
            if a["state"] == "ACTIVE" and a["expires_at"] <= now:
                a["state"] = "EXPIRED"
                n += 1
        return n

    def in_state(self, tenant_id, brand_id, state):
        return [a for a in self.items if a["state"] == state]

    def transition(self, tenant_id, brand_id, sha, action, *, actor_id, actor_human, reason=None):
        self.transitions.append((sha, action, actor_human))


def test_retention_policy_per_tenant_and_sweep_never_deletes(tmp_path, monkeypatch):
    assert retention.load_policy("t")[0].source == "SANDBOX_DEFAULT"
    p = tmp_path / "ret.json"
    p.write_text(json.dumps({"default": {"synthetic_days": 10}, "tenants": {T: {"synthetic_days": 3,
                                                                               "auto_request_purge_synthetic": True}}}))
    monkeypatch.setenv(retention.RETENTION_FILE_ENV, str(p))
    pol, errs = retention.load_policy(T)
    assert not errs and pol.synthetic_days == 3 and pol.auto_request_purge_synthetic
    assert pol.days_for(synthetic=False, source="provider_generated") == 90
    assert retention.load_policy("other")[0].synthetic_days == 10
    past, future = datetime(2020, 1, 1, tzinfo=timezone.utc), datetime(2099, 1, 1, tzinfo=timezone.utc)
    reg = _FakeRegistry([{"sha256": "a" * 64, "state": "ACTIVE", "synthetic": True, "expires_at": past},
                         {"sha256": "b" * 64, "state": "ACTIVE", "synthetic": False, "expires_at": past},
                         {"sha256": "c" * 64, "state": "ACTIVE", "synthetic": True, "expires_at": future}])
    out = retention.sweep(reg, T, B)
    assert out["expired"] == 2 and out["purge_requested"] == ["a" * 64]
    assert out["purge_needs_human_request"] == ["b" * 64] and out["physical_delete"] == "NEVER_BY_CODE"
    assert reg.transitions == [("a" * 64, "request_purge", False)]
    p.write_text(json.dumps({"default": {"synthetic_days": 0}}))  # out of bounds => refused, defaults
    pol2, errs2 = retention.load_policy(T)
    assert pol2.source == "SANDBOX_DEFAULT" and errs2
