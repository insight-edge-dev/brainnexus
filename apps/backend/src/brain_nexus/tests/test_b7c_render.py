"""Batch 7 lane C: real local rendering (Pillow images, FFmpeg audio/video) from W08/W09/W10 step outputs.

Pure tests (no Postgres, Temporal, network or provider). Files are rendered into pytest ``tmp_path`` and measured
back: Pillow for images, ``ffmpeg -i`` parsing (``engine.probe``) and ``media.inspect`` for containers.
"""

from __future__ import annotations

import hashlib
import io
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from brain_nexus.agents.central_brain.skills_creative import CREATIVE_PROFILES
from brain_nexus.media import subtitles
from brain_nexus.media.inspect import inspect_bytes
from brain_nexus.media.render import audio as raudio
from brain_nexus.media.render import engine, samples
from brain_nexus.media.render import image as rimage
from brain_nexus.media.render import pipelines as P
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import AssetNotFound, LocalAssetStore

AS_OF = "2026-12-20T00:00:00Z"
T, B = "t-b7c", "brand-b7c"
needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")


def _ctx(tmp_path: Path, **kw) -> P.RenderContext:
    return P.RenderContext(store=LocalAssetStore(tmp_path / "store"), tenant_id=T, brand_id=B, as_of=AS_OF,
                           workdir=tmp_path / "work", **kw)


def _img(data: bytes) -> Image.Image:
    im = Image.open(io.BytesIO(data))
    im.load()
    return im


# ---- images ---------------------------------------------------------------------------------------------------
def test_static_creative_png_jpeg_whatsapp_dims_checks_and_determinism():
    prof = CREATIVE_PROFILES["whatsapp:static_post"]
    a = rimage.static_creative(headline="Compound interest", body="Interest earns interest.", footer="Educational.")
    b = rimage.static_creative(headline="Compound interest", body="Interest earns interest.", footer="Educational.")
    assert a.data == b.data and a.ok and a.mime_type == "image/png"  # deterministic bytes
    im = _img(a.data)
    assert im.format == "PNG" and im.size == (prof["width"], prof["height"])
    assert {c.role for c in a.checks} == {"headline", "body", "footer"}
    assert all(c.fits and c.safe_area_ok and c.contrast >= 4.5 for c in a.checks)
    j = rimage.static_creative(headline="Compound interest", image_format="jpeg")
    assert _img(j.data).format == "JPEG" and j.mime_type == "image/jpeg" and "exif" not in _img(j.data).info


def test_text_checks_detect_low_contrast_overflow_and_safe_area():
    low = rimage.static_creative(headline="Readable?", palette={"primary": "#EEEEEE", "background": "#FFFFFF"})
    assert not low.ok and not low.checks[0].contrast_ok
    spec = rimage.CreativeSpec(width=400, height=400, background="#FFFFFF", safe_zone={"top_px": 40, "bottom_px": 40,
                                                                                         "left_px": 40, "right_px": 40},
                               blocks=(rimage.TextBlock(role="body", text="word " * 100, x=50, y=50, w=300, h=60,
                                                        font_px=40, color="#000000"),
                                       rimage.TextBlock(role="footer", text="outside", x=0, y=0, w=200, h=40,
                                                        font_px=20, color="#000000")))
    r = rimage.render_creative(spec)
    body, foot = r.checks
    assert not body.fits and body.font_px == rimage.MIN_FONT_PX  # shrunk to the floor, then reported, not clipped
    assert not foot.safe_area_ok and not r.ok


def test_generated_layout_background_contrast_is_measured_on_real_pixels():
    # M40 closure: a layout background drawn by the renderer is measured behind each block (worst pixel colour),
    # not against the unused palette colour, and not auto-failed; real defects still fail.
    # Mission 40 recovery (defect D): the two defects that closure exposed (split_accent thumbnail 1.0, gradient_brand
    # body/footer 3.84/2.93) are fixed in the design -- region-aware text colour, split edge never through text,
    # bounded legibility tone -- with the thresholds unchanged (4.5 normal / 3.0 large).
    dark = rimage.thumbnail(headline="Compound interest", variant="16:9", layout_name="dark_modern")
    assert dark.ok and dark.checks[0].contrast_ok and dark.checks[0].contrast >= 3.0
    split = rimage.thumbnail(headline="Compound interest", variant="16:9", layout_name="split_accent")
    assert split.ok and split.checks[0].contrast >= 4.5  # wholly inside the brand band, white text
    grad = rimage.static_creative(headline="Emergency fund", body="Save three to six months of costs first.",
                                  footer="Sandbox", layout_name="gradient_brand")
    assert grad.ok and all(c.contrast >= 4.5 for c in grad.checks)
    assert grad.adjustments and all("legibility tone" in a for a in grad.adjustments)  # reported, not silent
    # real defects still fail: a palette no bounded tone can rescue, and light body text on a light card
    hopeless = rimage.static_creative(headline="H", body="Body", footer="F", layout_name="gradient_brand",
                                      palette={"primary": "#FFFFFF", "secondary": "#000000"})
    assert not hopeless.ok and all(c.contrast < 4.5 for c in hopeless.checks)
    pale = rimage.static_creative(headline="H", body="Body", footer="F", layout_name="card_elevated",
                                  palette={"text": "#DDDDDD"})
    assert not pale.ok and not pale.checks[1].contrast_ok
    # an externally supplied image is still never verified automatically
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), "#000000").save(buf, format="PNG")
    ext = rimage.thumbnail(headline="Compound interest", variant="16:9", background_image=buf.getvalue(),
                           layout_name="dark_modern")
    assert not ext.checks[0].contrast_ok


@pytest.mark.parametrize("layout", sorted(rimage.PROFESSIONAL_LAYOUTS))
def test_every_professional_layout_is_legible_on_real_pixels_in_every_format(layout):
    for v in ("16:9", "9:16"):
        t = rimage.thumbnail(headline="Compound interest: why starting early matters", variant=v, layout_name=layout)
        assert t.ok, (layout, v, t.checks, t.adjustments)
    s = rimage.static_creative(headline="Emergency fund basics", body="Save three to six months of costs first.",
                               footer="Educational only. Not investment advice.", layout_name=layout)
    assert s.ok, (layout, s.checks, s.adjustments)
    sc = rimage.scene_card(frame=(1080, 1920), safe_zone={"top_px": 100, "bottom_px": 100, "left_px": 60,
                                                          "right_px": 60},
                           lines=("Rupee cost averaging smooths entry prices",), layout="text_card",
                           layout_name=layout, scene_label="Scene 2")
    assert sc.ok, (layout, sc.checks, sc.adjustments)


def test_light_brand_colour_flips_to_dark_text_instead_of_being_darkened():
    r = rimage.static_creative(headline="Yellow brand", body="Body text", footer="F", layout_name="gradient_brand",
                               palette={"primary": "#FFD400", "secondary": "#FFE866"})
    assert r.ok and r.adjustments == ()  # brand colours kept; text polarity chosen from the pixels instead


def test_split_edge_and_decorations_never_cross_text():
    from brain_nexus.media.render.image import _draw_decorations, _split_line

    boxes = [(100, 100, 900, 380), (100, 460, 900, 760)]
    y = _split_line(1080, 300, boxes, 12)  # 300 would cut through the first box
    assert all(not (b[1] - 12 < y < b[3] + 12) for b in boxes)

    class Rec:
        def __init__(self):
            self.shapes = []

        def rectangle(self, box, **_):
            self.shapes.append(box)

        ellipse = rounded_rectangle = rectangle

    d = Rec()
    skipped = _draw_decorations(d, 1080, 1080, {}, ("top_bar", "accent_line", "corner_circle", "corner_dot"),
                                [(0, 0, 1080, 1080)])  # text everywhere: nothing may be drawn
    assert d.shapes == [] and set(skipped) == {"top_bar", "accent_line", "corner_circle", "corner_dot"}


def test_thumbnails_16x9_and_9x16_from_proposed_profiles():
    t169 = rimage.thumbnail(headline="Compound interest: the basics", variant="16:9")
    t916 = rimage.thumbnail(headline="Compound interest: the basics", variant="9:16", image_format="png")
    assert _img(t169.data).size == (1280, 720) and _img(t169.data).format == "JPEG" and t169.ok
    assert _img(t916.data).size == (1080, 1920) and _img(t916.data).format == "PNG" and t916.ok
    small = rimage.thumbnail(headline="Compound interest", variant="16:9", dims=(640, 360))
    assert _img(small.data).size == (640, 360)


# ---- audio ----------------------------------------------------------------------------------------------------
def test_synthetic_bed_is_deterministic_labelled_and_measurable():
    spec = raudio.AudioBedSpec(duration_ms=1500)
    wav = raudio.synthetic_bed(spec)
    assert wav == raudio.synthetic_bed(spec)
    info = inspect_bytes(wav)
    assert info.format == "wav" and info.duration_ms == 1500 and info.sample_rate_hz == 48000 and info.channels == 2
    assert info.audio_stats["peak_dbfs"] < -19 and info.audio_stats["clipped_ratio"] == 0
    silent = inspect_bytes(raudio.synthetic_bed(raudio.AudioBedSpec(kind="silence", duration_ms=500, channels=1)))
    assert silent.audio_stats["silence_ratio"] == 1.0
    prov = raudio.bed_provenance(spec)
    assert prov.synthetic and prov.license_status == "SYNTHETIC" and "SYNTHETIC" in raudio.SYNTHETIC_AUDIO_LABEL


@needs_ffmpeg
def test_audio_assembly_ducks_normalizes_and_refuses_uncleared_inputs(tmp_path):
    def stage(name, data, prov):
        (tmp_path / name).write_bytes(data)
        return raudio.AudioInput(path=tmp_path / name, provenance=prov, sha256=hashlib.sha256(data).hexdigest())

    v = raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=1000, frequency_hz=440, level_dbfs=-12))
    m = raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=3000, frequency_hz=110))
    voice = stage("voice.wav", v, Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True))
    music = stage("music.wav", m, Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True))
    res = raudio.assemble(out=tmp_path / "mix.wav", duration_ms=2000, voice=voice, music=music, as_of=AS_OF)
    info = inspect_bytes(res.path.read_bytes())
    assert res.ducked and res.normalized and res.synthetic and info.duration_ms == 2000 and info.channels == 2
    assert res.derived_from == (voice.sha256, music.sha256)
    unknown = stage("u.wav", m, Provenance(source="manual_upload"))  # licence UNKNOWN (never inferred)
    with pytest.raises(raudio.RightsNotCleared):
        raudio.assemble(out=tmp_path / "x.wav", duration_ms=1000, music=unknown, as_of=AS_OF)
    cleared = stage("c.wav", m, Provenance(source="third_party", license_status="CLEARED", uses=("youtube",),
                                           license_evidence_ref="test-fixture/licence-001"))
    ok = raudio.assemble(out=tmp_path / "c_mix.wav", duration_ms=1000, music=cleared, as_of=AS_OF)
    assert not ok.synthetic and inspect_bytes(ok.path.read_bytes()).duration_ms == 1000


# ---- renderer availability -------------------------------------------------------------------------------------
def test_renderer_unavailable_is_structured_not_an_exception(tmp_path, monkeypatch):
    monkeypatch.setenv(engine.RENDERER_ENV, "off")
    assert engine.ffmpeg_path() is None
    with pytest.raises(engine.RendererUnavailable):
        engine.require_ffmpeg()
    sb, cap, _ = samples.w09_outputs()
    b = P.render_short_from_w09(_ctx(tmp_path), sb, cap)
    assert b.status == "RENDERER_UNAVAILABLE" and b.reason.startswith("RENDERER_UNAVAILABLE") and b.assets == ()
    lf = P.render_longform_from_w08(_ctx(tmp_path), *samples.w08_outputs()[:2])
    assert lf.status == "RENDERER_UNAVAILABLE"
    # images need only Pillow: still rendered without FFmpeg
    assert P.render_static_creative(_ctx(tmp_path), headline="Still works").status == "RENDERED"


# ---- video ----------------------------------------------------------------------------------------------------
@needs_ffmpeg
def test_shorts_mp4_from_w09_outputs_codec_dims_duration_sidecars_previews(tmp_path):
    sb, cap, _ = samples.w09_outputs()
    ctx = _ctx(tmp_path)
    b = P.render_short_from_w09(ctx, sb, cap, dims=(216, 384))
    # reduced test dims are not the PROPOSED 1080x1920: A22 C063 reports it (rendered, with issues)
    assert b.status == "RENDERED_WITH_ISSUES" and "C063" in b.reason, b.reason
    c063 = next(r for r in b.capability_runs if r.capability_id == "C063")
    assert c063.status == "HELD" and any("216x384" in x or "width" in x or "frame" in x
                                         for x in c063.output["defects"]), c063.output["defects"]
    by = {a.role: a for a in b.assets}
    assert {"video", "audio", "srt", "vtt", "poster", "preview"} <= set(by)
    v = by["video"]
    assert (v.mime_type, v.width, v.height, v.video_codec, v.audio_codec, v.pix_fmt) == \
        ("video/mp4", 216, 384, "h264", "aac", "yuv420p")
    assert abs(v.duration_ms - round(sb.duration_s * 1000)) <= 100 and b.checks["burned_in_subtitles"] is True
    data = ctx.store.get(T, B, v.asset_sha256)
    assert hashlib.sha256(data).hexdigest() == v.asset_sha256
    mp4 = tmp_path / "out.mp4"
    mp4.write_bytes(data)
    pi = engine.probe(mp4)
    assert pi.fps == 30.0 and pi.sample_rate_hz == 48000 and pi.width == 216
    assert data[4:8] == b"ftyp" and data.find(b"moov") < data.find(b"mdat")  # +faststart: moov before mdat
    srt = ctx.store.get(T, B, by["srt"].asset_sha256).decode()
    cues, errs = subtitles.parse_subtitles(srt, "srt")
    assert not errs and len(cues) == len(cap.cues)
    assert ctx.store.get(T, B, by["vtt"].asset_sha256).startswith(b"WEBVTT")
    assert by["srt"].mime_type == "application/x-subrip" and by["vtt"].mime_type == "text/vtt"
    assert _img(ctx.store.get(T, B, by["poster"].asset_sha256)).size == (216, 384)
    assert max(by["preview"].width, by["preview"].height) <= 360
    for a in b.assets:  # provenance, sha256, synthetic, publish BLOCKED on every asset
        assert a.synthetic and a.publish_status == "BLOCKED" and a.rights["status"] == "BLOCKED"
        assert a.provenance["synthetic"] is True and len(a.asset_sha256) == 64
        assert a.download_path.startswith(f"/sandbox/v1/creative/assets/{a.asset_sha256}/download")
    assert by["video"].provenance["derived_from"]  # stills + audio bed hashes
    assert b.profile_status == "PROPOSED" and b.publish == "BLOCKED" and b.approval_effect == "NONE"
    with pytest.raises(AssetNotFound):  # another brand never sees it
        ctx.store.head(T, "brand-other", v.asset_sha256)


@needs_ffmpeg
def test_video_render_is_deterministic_and_burn_in_changes_pixels(tmp_path):
    sb, cap, _ = samples.w09_outputs()
    one = P.render_short_from_w09(_ctx(tmp_path / "a"), sb, cap, dims=(144, 256), preview=False)
    two = P.render_short_from_w09(_ctx(tmp_path / "b"), sb, cap, dims=(144, 256), preview=False)
    plain = P.render_short_from_w09(_ctx(tmp_path / "c"), sb, cap, dims=(144, 256), preview=False, burn_in=False)
    sha = {b.assets[0].asset_sha256 for b in (one, two)}
    assert len(sha) == 1 and plain.assets[0].asset_sha256 not in sha
    assert plain.checks["burned_in_subtitles"] is False


@needs_ffmpeg
def test_longform_sample_16x9_from_w08_runs_media_capabilities(tmp_path):
    sb, cap, _ = samples.w08_outputs()
    b = P.render_longform_from_w08(_ctx(tmp_path), sb, cap, dims=(320, 180), max_duration_ms=7000)
    v = b.assets[0]
    assert v.role == "video" and (v.width, v.height) == (320, 180) and v.duration_ms <= 7000
    runs = {r.capability_id: r for r in b.capability_runs}
    assert set(runs) == {"C028", "C063", "C029"} and {r.workflow_id for r in runs.values()} == {"W08"}
    assert runs["C028"].role_id == "A19" and runs["C028"].output["manifest"]["duration_ms"] == v.duration_ms
    # A22 C063 measured the real MP4 against the PROPOSED long-form profile: a short sample is a real defect
    assert runs["C063"].status == "HELD" and runs["C063"].output["report"]["verdict"] == "FAIL"
    assert runs["C063"].output["approval_effect"] == "NONE"
    assert runs["C029"].output["voiceover_task"]["sent"] is False and runs["C029"].output["qa"]["verdict"] == "PASS"
    assert b.status == "RENDERED_WITH_ISSUES"  # an encoding defect is reported, never hidden


@needs_ffmpeg
def test_c063_passes_full_size_short_and_c032_localized_sidecar(tmp_path):
    sb, cap, _ = samples.w09_outputs()
    tr = ({"locale": "es", "translator": "test-fixture-human-translator", "method": "human",
           "lines": tuple(f"Linea {i}" for i in range(len(sb.shots)))},)
    b = P.render_short_from_w09(_ctx(tmp_path), sb, cap, translations=tr, preview=False)
    runs = {r.capability_id: r for r in b.capability_runs}
    assert runs["C063"].status == "NEEDS_REVIEW" and runs["C063"].output["report"]["verdict"] == "PASS"
    assert runs["C063"].output["playback_tested"] is False
    assert runs["C032"].status == "NEEDS_REVIEW" and runs["C032"].output["machine_translation"] is False
    loc = [a for a in b.assets if a.role == "vtt_es"]
    assert len(loc) == 1 and loc[0].mime_type == "text/vtt"
    assert b.assets[0].width == 1080 and b.assets[0].height == 1920 and b.status == "RENDERED"


# ---- capabilities, thumbnails from covers, W10 ----------------------------------------------------------------
def test_c025_selects_the_cover_concept_that_is_rendered(tmp_path):
    _, _, cover = samples.w09_outputs()
    b = P.render_thumbnail_from_cover(_ctx(tmp_path), cover, fmt="short_video", workflow_id="W09")
    run = b.capability_runs[0]
    assert (run.role_id, run.capability_id, run.workflow_id) == ("A20", "C025", "W09")
    assert set(run.tools_used) == {"design manifest", "mobile preview"}
    assert b.checks["selected_concept_id"] == run.output["selected_concept_id"]
    a = b.assets[0]
    assert (a.role, a.width, a.height, a.mime_type) == ("thumbnail_9x16", 1080, 1920, "image/jpeg")


def test_invoke_capability_denies_unmapped_and_provider_backed(tmp_path):
    ctx = _ctx(tmp_path)
    denied = P.invoke_capability(ctx, "A43", "C030", "W09", {})  # C030 is mapped to W10/W26 only
    assert denied.status == "DENIED" and denied.output is None
    prov = P.invoke_capability(ctx, "A20", "C056", "W09", {})  # cover variants: a provider-backed step handler
    assert prov.status in ("DENIED", "FAILED")
    bad = P.invoke_capability(ctx, "A19", "C028", "W09", {"storyboard": {"nope": 1}})
    assert bad.status == "FAILED" and bad.error


def test_w10_design_layouts_render_one_png_per_slide(tmp_path):
    d = samples.w10_design()
    b = P.render_w10_design(_ctx(tmp_path), d)
    assert b.status == "RENDERED" and len(b.assets) == len(d.layouts)
    im = _img(_ctx(tmp_path).store.get(T, B, b.assets[0].asset_sha256))
    assert im.size == (1080, 1080) and b.checks["design_sha256"] == d.design_sha256


def test_provider_requests_go_only_through_a_gateway(tmp_path):
    from brain_nexus.media.provider_tasks import ImageTask, VoiceTask

    nb = P.request_image(_ctx(tmp_path), ImageTask(task_id="th-1", brief="title card", width=1280, height=720))
    assert nb["decision"] == "NOT_SENT" and nb["asset"] is None and nb["synthetic"] is True

    class RefusingGateway:
        calls = 0

        def execute(self, p, claim, req):
            RefusingGateway.calls += 1
            raise PermissionError("PROVIDER_NOT_APPROVED")

    ctx = _ctx(tmp_path, gateway=RefusingGateway(), principal=object())
    r = P.request_speech(ctx, VoiceTask(task_id="vo-1", script="hello"), provider_id="openai")
    assert r["prepared"] == "HELD" and r["decision"] == "HOLD" and RefusingGateway.calls == 0  # no approved voice
    r2 = P.request_image(ctx, ImageTask(task_id="th-2", brief="x", width=64, height=64), provider_id="openai")
    assert r2["decision"] == "ERROR" and r2["asset"] is None and r2["used_in_render"] is False


@needs_ffmpeg
def test_render_samples_script_writes_every_artifact_outside_the_repo(tmp_path):
    script = Path(__file__).resolve().parents[3] / "scripts" / "render_samples.py"
    repo = Path(__file__).resolve().parents[5]
    bad = subprocess.run([sys.executable, str(script), "--out", str(repo / "x-render")], capture_output=True,
                         timeout=60, check=False)
    assert bad.returncode == 2 and not (repo / "x-render").exists()
    cp = subprocess.run([sys.executable, str(script), "--out", str(tmp_path / "s"), "--small", "--long-ms", "5000"],
                        capture_output=True, timeout=300, check=False)
    assert cp.returncode == 0, cp.stderr.decode()[-500:]
    names = {p.name for p in (tmp_path / "s").iterdir()}
    for n in ("static_png__static_creative.png", "static_jpeg__static_creative.jpg", "w10_design__slide_1.png",
              "thumbnail_16x9__thumbnail_16x9.jpg", "thumbnail_9x16__thumbnail_9x16.jpg", "shorts__video.mp4",
              "shorts__srt.srt", "shorts__vtt.vtt", "shorts__poster.png", "shorts__preview.mp4",
              "longform_sample__video.mp4", "manifest.json"):
        assert n in names, n
