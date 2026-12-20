"""Batch 8 lane C: long-form encode fix, faster PCM stats, carousel/voiceover/subtitle sync, image gateway path.

Pure tests (no Postgres, Temporal, network or provider). Every file is rendered into ``tmp_path`` and measured back
with ``engine.probe`` (``ffmpeg -i``), Pillow and ``media.inspect``; stored bytes are re-hashed (sha256).
"""

from __future__ import annotations

import hashlib
import io
import random
import struct
from pathlib import Path

import pytest
from PIL import Image

from brain_nexus.media import inspect as minspect
from brain_nexus.media.render import engine, samples
from brain_nexus.media.render import pipelines as P
from brain_nexus.media.store import LocalAssetStore

AS_OF = "2026-12-20T00:00:00Z"
T, B = "t-b8c", "brand-b8c"
needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")


def _ctx(tmp_path: Path, **kw) -> P.RenderContext:
    return P.RenderContext(store=LocalAssetStore(tmp_path / "store"), tenant_id=T, brand_id=B, as_of=AS_OF,
                           workdir=tmp_path / "work", **kw)


def _probe_stored(ctx: P.RenderContext, sha: str, tmp_path: Path, name: str) -> engine.ProbeInfo:
    data = ctx.store.get(T, B, sha)
    assert hashlib.sha256(data).hexdigest() == sha  # file integrity
    p = tmp_path / name
    p.write_bytes(data)
    return engine.probe(p)


# ---- 1. long-form encoding: the Batch 7 C063 HELD root cause --------------------------------------------------
def test_quiet_count_and_pcm_stats_match_the_per_sample_definition():
    rnd = random.Random(8)
    for _ in range(5):
        v = [rnd.randint(-40, 40) for _ in range(5000)] + [-32768, 32767, -33, 33, -32, 32, 0, 255, -256]
        data = struct.pack(f"<{len(v)}h", *v)
        assert minspect._quiet_count(data) == sum(1 for x in v if abs(x) < 33)
        st = minspect._pcm_stats(data, 16, 1)
        assert st["clipped_ratio"] == round(2 / len(v), 6)
        assert st["peak_dbfs"] == round(20 * __import__("math").log10(32768 / 32768.0), 2)


def test_w08_sample_script_meets_the_proposed_longform_minimum():
    from brain_nexus.agents.central_brain.youtube_profiles import PROPOSED_YOUTUBE_CREATIVE_PROFILES

    sb, _, _ = samples.w08_outputs()
    assert sb.duration_s >= PROPOSED_YOUTUBE_CREATIVE_PROFILES["long_video"].min_duration_s


@needs_ffmpeg
def test_truncated_sample_is_named_as_such(tmp_path):
    sb, cap, _ = samples.w08_outputs()
    b = P.render_longform_from_w08(_ctx(tmp_path), sb, cap, dims=(320, 180), max_duration_ms=6000, preview=False)
    assert b.checks["sample_truncated"] is True and b.checks["below_profile_minimum"] is True
    assert "truncated sample below the PROPOSED minimum" in b.reason and b.status == "RENDERED_WITH_ISSUES"


@needs_ffmpeg
def test_full_length_longform_passes_c063_and_matches_the_storyboard(tmp_path):
    """Full 1920x1080 W08 render: duration = storyboard (frame exact), H.264 High yuv420p + AAC 48 kHz, C063 PASS."""
    sb, cap, _ = samples.w08_outputs()
    ctx = _ctx(tmp_path)
    b = P.render_longform_from_w08(ctx, sb, cap)
    assert b.status == "RENDERED", b.reason
    v = b.assets[0]
    pi = _probe_stored(ctx, v.asset_sha256, tmp_path, "long.mp4")
    assert (pi.width, pi.height, pi.video_codec, pi.pix_fmt, pi.fps) == (1920, 1080, "h264", "yuv420p", 30.0)
    assert pi.audio_codec == "aac" and pi.sample_rate_hz == 48000 and pi.channels == "stereo"
    assert abs(pi.duration_ms - round(sb.duration_s * 1000)) <= 40  # container rounding only
    assert b.checks["sample_truncated"] is False and b.checks["below_profile_minimum"] is False
    runs = {r.capability_id: r for r in b.capability_runs}
    assert runs["C063"].status == "NEEDS_REVIEW" and runs["C063"].output["report"]["verdict"] == "PASS"
    assert runs["C063"].output["defects"] == [] and runs["C063"].output["approval_effect"] == "NONE"
    assert b.publish == "BLOCKED" and all(a.publish_status == "BLOCKED" for a in b.assets)
    poster = next(a for a in b.assets if a.role == "poster")
    im = Image.open(io.BytesIO(ctx.store.get(T, B, poster.asset_sha256)))
    assert im.size == (1920, 1080)


# ---- 2. carousel (W10) with A43 C030 on the slideshow audio ---------------------------------------------------
@needs_ffmpeg
def test_carousel_renders_ordered_slides_sheet_manifest_and_slideshow_with_c030(tmp_path):
    import json

    from brain_nexus.media.render import production as X

    ctx = _ctx(tmp_path)
    d = samples.w10_design("carousel")
    b = X.render_carousel(ctx, d, slideshow=True, slide_ms=1000, dims=(240, 240))
    assert b.kind == "carousel" and b.workflow_id == "W10" and b.status == "RENDERED", b.reason
    roles = [a.role for a in b.assets]
    n = len(d.layouts)
    assert roles[:n] == [f"slide_{i}" for i in range(1, n + 1)] and n >= 2
    for a in b.assets[:n]:
        im = Image.open(io.BytesIO(ctx.store.get(T, B, a.asset_sha256)))
        assert im.size == (1080, 1080) and im.format == "PNG"
    seq = json.loads(ctx.store.get(T, B, next(a for a in b.assets if a.role == "sequence_manifest").asset_sha256))
    assert [s["index"] for s in seq["slides"]] == list(range(1, n + 1)) and seq["publish"] == "BLOCKED"
    assert [s["asset_sha256"] for s in seq["slides"]] == [a.asset_sha256 for a in b.assets[:n]]
    sheet = next(a for a in b.assets if a.role == "contact_sheet")
    assert Image.open(io.BytesIO(ctx.store.get(T, B, sheet.asset_sha256))).format == "PNG"
    show = next(a for a in b.assets if a.role == "slideshow")
    pi = _probe_stored(ctx, show.asset_sha256, tmp_path, "show.mp4")
    assert (pi.width, pi.height, pi.video_codec, pi.audio_codec) == (240, 240, "h264", "aac")
    assert abs(pi.duration_ms - n * 1000) <= 40
    c030 = next(r for r in b.capability_runs if r.capability_id == "C030")
    assert (c030.role_id, c030.workflow_id, c030.status) == ("A43", "W10", "HELD")  # synthetic audio: BLOCKED
    assert c030.output["all_cleared"] is False and c030.output["approval"] == "INDEPENDENT_HUMAN_REQUIRED"
    assert all(a.publish_status == "BLOCKED" for a in b.assets)


def test_carousel_refuses_non_carousel_profile_and_single_slide(tmp_path):
    from brain_nexus.media.render import production as X

    d = samples.w10_design("carousel")
    assert X.render_carousel(_ctx(tmp_path), d, profile_key="whatsapp:static_post").status == "INPUT_INVALID"
    one = d.model_copy(update={"layouts": d.layouts[:1]})
    assert X.render_carousel(_ctx(tmp_path), one).status == "INPUT_INVALID"


# ---- 3. voiceover preparation + subtitle synchronization ------------------------------------------------------
def test_voiceover_prepared_placeholder_labelled_and_cues_in_sync(tmp_path):
    import json

    from brain_nexus.media.render import production as X

    sb, _, _ = samples.w09_outputs()
    ctx = _ctx(tmp_path)
    b = X.prepare_voiceover(ctx, segments=X.segments_from_shots(sb.shots), workflow_id="W09", task_id="vo-b8c")
    assert b.kind == "voiceover" and b.status == "RENDERED", b.reason
    task = b.provider_tasks[0]
    assert task["decision"] == "NOT_SENT" and task["used_in_render"] is False  # no gateway bound: prepared only
    bed = b.assets[0]
    assert bed.role == "voiceover_placeholder" and "NOT a voice" in bed.label and bed.synthetic is True
    info = minspect.inspect_bytes(ctx.store.get(T, B, bed.asset_sha256))
    assert info.mime_type == "audio/wav" and abs(info.duration_ms - round(sb.duration_s * 1000)) <= 1
    sync = b.checks["subtitle_sync"]
    assert sync["in_sync"] is True and sync["last_cue_end_ms"] <= b.checks["duration_ms"]
    script = json.loads(ctx.store.get(T, B, next(a for a in b.assets if a.role == "voiceover_script").asset_sha256))
    assert script["synthetic"] is True and len(script["segments"]) == len(sb.shots)
    c029 = b.capability_runs[0]
    assert (c029.role_id, c029.capability_id, c029.workflow_id) == ("A21", "C029", "W09")
    assert b.checks["voice_generated"] is False
    w06 = X.prepare_voiceover(ctx, segments=X.segments_from_shots(sb.shots), workflow_id="W06", task_id="vo-w06")
    assert w06.capability_runs == ()  # C029 is not mapped to W06: not invoked


def test_subtitle_sync_detects_cues_past_the_media_and_outside_windows():
    from brain_nexus.media import subtitles as S
    from brain_nexus.media.render import production as X

    cues = S.cues_from_script([S.ScriptSegment(text="One two three four", start_ms=0, end_ms=2000),
                               S.ScriptSegment(text="Five six seven eight", start_ms=2000, end_ms=5000)])
    ok = X.subtitle_sync_report(cues, media_duration_ms=5000, windows=[(0, 2000), (2000, 5000)])
    assert ok["in_sync"] is True and ok["max_start_drift_ms"] == 0
    short = X.subtitle_sync_report(cues, media_duration_ms=4000)
    assert short["in_sync"] is False and any("ends after the media" in e for e in short["errors"])
    off = X.subtitle_sync_report(cues, media_duration_ms=5000, windows=[(0, 1000), (3000, 5000)])
    assert off["in_sync"] is False and any("window" in e for e in off["errors"])


@needs_ffmpeg
def test_rendered_short_reports_subtitle_sync_against_the_measured_duration(tmp_path):
    sb, cap, _ = samples.w09_outputs()
    b = P.render_short_from_w09(_ctx(tmp_path), sb, cap, dims=(144, 256), preview=False)
    s = b.checks["subtitle_sync"]
    assert s["in_sync"] is True and s["media_duration_ms"] == b.checks["probe"]["duration_ms"]


# ---- 4. image generation via the gateway only; W06 static --------------------------------------------------------
def test_image_generation_gateway_only_mock_reference_never_pixels(tmp_path):
    from brain_nexus.media.provider_tasks import ImageTask
    from brain_nexus.media.render import production as X

    t = ImageTask(task_id="img-b8c", brief="title card", width=1280, height=720)
    none = X.generate_image(_ctx(tmp_path), t)
    assert none["decision"] == "NOT_SENT" and none["asset"] is None and none["provider_generated_pixels"] is False

    class MockGateway:
        def execute(self, principal, scope, req):
            from types import SimpleNamespace

            asset = SimpleNamespace(model_dump=lambda mode=None: {"storage_ref": "mock://img/x", "synthetic": True})
            return SimpleNamespace(decision=SimpleNamespace(value="ALLOW"), reason="mock", error=None,
                                   response=SimpleNamespace(asset=asset, synthetic=True))

    class Principal:
        scope = None

    m = X.generate_image(_ctx(tmp_path, gateway=MockGateway(), principal=Principal()), t)
    assert m["decision"] == "ALLOW" and m["asset_is_mock"] is True and m["used_in_render"] is False
    assert m["provider_generated_pixels"] is False and m["synthetic"] is True

    class Refusing:
        def execute(self, *a):
            raise PermissionError("REAL_SPEND_DENIED")

    r = X.generate_image(_ctx(tmp_path, gateway=Refusing(), principal=Principal()), t, provider_id="openai")
    assert r["decision"] == "ERROR" and r["asset"] is None


def test_w06_static_is_labelled_w06_and_blocked(tmp_path):
    from brain_nexus.media.render import production as X

    ctx = _ctx(tmp_path)
    b = X.render_w06_static(ctx, headline="Compound interest", body="Interest earns interest.")
    a = b.assets[0]
    assert b.workflow_id == "W06" and b.status == "RENDERED" and b.capability_runs == ()
    assert Image.open(io.BytesIO(ctx.store.get(T, B, a.asset_sha256))).size == (1080, 1080)
    assert a.rights["status"] == "BLOCKED" and a.publish_status == "BLOCKED"


# ---- 5. S3-compatible store (MockTransport only) ---------------------------------------------------------------
def test_sigv4_matches_the_aws_documented_examples():
    import datetime as dt

    from brain_nexus.media.s3_store import sigv4_headers

    kw = dict(region="us-east-1", access_key_id="AKIAIOSFODNN7EXAMPLE",
              secret_access_key="wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
              payload_sha256=hashlib.sha256(b"").hexdigest(), now=dt.datetime(2013, 5, 24, tzinfo=dt.timezone.utc))
    g = sigv4_headers(method="GET", url="https://examplebucket.s3.amazonaws.com/test.txt",
                      extra={"Range": "bytes=0-9"}, **kw)
    assert g["Authorization"].endswith("Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")
    lst = sigv4_headers(method="GET", url="https://examplebucket.s3.amazonaws.com/?max-keys=2&prefix=J", **kw)
    assert lst["Authorization"].endswith("Signature=34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7")


class _FakeS3:
    """In-memory S3 (path style) for httpx.MockTransport; verifies the payload hash header like a real server."""

    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.calls: list[tuple[str, str]] = []

    def __call__(self, request):
        import httpx

        assert request.url.host == "127.0.0.1" and request.headers["authorization"].startswith("AWS4-HMAC-SHA256")
        path = request.url.path
        self.calls.append((request.method, path))
        bucket, _, key = path.lstrip("/").partition("/")
        assert bucket == "bn-media"
        if request.method == "PUT":
            body = request.content
            if hashlib.sha256(body).hexdigest() != request.headers["x-amz-content-sha256"]:
                return httpx.Response(400)
            self.objects[key] = body
            return httpx.Response(200, headers={"etag": f'"{hashlib.md5(body).hexdigest()}"'})  # noqa: S324
        if request.method == "GET" and not key:
            prefix = request.url.params.get("prefix", "")
            items = "".join(f"<Contents><Key>{k}</Key></Contents>" for k in sorted(self.objects) if k.startswith(prefix))
            xml = ('<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                   f"<IsTruncated>false</IsTruncated>{items}</ListBucketResult>")
            return httpx.Response(200, content=xml.encode())
        if request.method == "GET":
            return httpx.Response(200, content=self.objects[key]) if key in self.objects else httpx.Response(404)
        if request.method == "DELETE":
            return httpx.Response(204 if self.objects.pop(key, None) is not None else 404)
        return httpx.Response(405)


def _s3(fake):
    import httpx

    from brain_nexus.media.s3_store import S3AssetStore, S3Config

    cfg = S3Config(endpoint="http://127.0.0.1:3900", bucket="bn-media", access_key_id="test-ak",
                   secret_access_key="test-sk-not-a-secret")
    return S3AssetStore(cfg, transport=httpx.MockTransport(fake))


def test_s3_store_round_trip_scope_integrity_and_no_secret_in_repr():
    from brain_nexus.media.rights import Provenance
    from brain_nexus.media.store import AssetCorrupted, AssetNotFound

    fake = _FakeS3()
    st = _s3(fake)
    png = rimage_png()
    rec = st.put(T, B, png, Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True), label="x")
    assert rec.info.mime_type == "image/png" and not rec.duplicate
    assert st.put(T, B, png, rec.provenance).duplicate is True
    assert st.get(T, B, rec.sha256) == png and st.head(T, B, rec.sha256).sha256 == rec.sha256
    assert [a.sha256 for a in st.list(T, B)] == [rec.sha256]
    with pytest.raises(AssetNotFound):
        st.head(T, "brand-other", rec.sha256)  # other brand: different key prefix
    assert st.to_ref(rec).storage_ref.startswith("mock://")  # synthetic: never an s3:// production reference
    fake.objects[f"media/{T}/{B}/objects/{rec.sha256}"] = b"tampered"
    with pytest.raises(AssetCorrupted):
        st.get(T, B, rec.sha256)
    fake.objects[f"media/{T}/{B}/objects/{'a' * 64}"] = b"orphan"
    assert st.cleanup_partials(T, B) == 1
    assert st.delete(T, B, rec.sha256) is True and st.list(T, B) == []
    assert "test-sk" not in repr(st) and "test-ak" not in repr(st)
    assert "test-sk" not in repr(st.cfg)


def test_s3_config_refuses_plain_http_remote_and_reports_missing_names_only():
    from brain_nexus.media.s3_store import S3Config, S3StoreError, store_from_env

    with pytest.raises(ValueError):
        S3Config(endpoint="http://objects.example.com", bucket="bn-media", access_key_id="a", secret_access_key="b")
    with pytest.raises(S3StoreError) as e:
        store_from_env(None, {"BN_MEDIA_STORE_BACKEND": "s3", "BN_MEDIA_S3_SECRET_ACCESS_KEY": "zzz-secret"})
    assert "BN_MEDIA_S3_ENDPOINT" in str(e.value) and "zzz-secret" not in str(e.value)
    assert type(store_from_env("x", {})).__name__ == "LocalAssetStore"  # local is the default


def rimage_png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 32), "#336699").save(out, format="PNG")
    return out.getvalue()


# ---- 6. demo set script: every file re-verified (sha256, Pillow, ffmpeg -i) ------------------------------------
@needs_ffmpeg
def test_render_samples_full_demo_set_writes_a_passing_verification_summary(tmp_path):
    import json
    import subprocess
    import sys

    script = Path(__file__).resolve().parents[3] / "scripts" / "render_samples.py"
    cp = subprocess.run([sys.executable, str(script), "--out", str(tmp_path / "demo"), "--small"],
                        capture_output=True, timeout=600, check=False)
    assert cp.returncode == 0, cp.stderr.decode()[-800:]
    ver = json.loads((tmp_path / "demo" / "verification.json").read_text(encoding="utf-8"))
    assert ver["files"] == ver["files_ok"] > 25 and ver["synthetic"] is True and ver["publish"] == "BLOCKED"
    st = ver["bundle_status"]
    for k in ("whatsapp_w06", "whatsapp_w12", "static_png", "w10_design", "carousel", "shorts", "longform",
              "voiceover", "thumbnail_16x9", "thumbnail_9x16"):
        assert k in st and st[k] in ("RENDERED", "RENDERED_WITH_ISSUES"), (k, st.get(k))
    long_v = next(i for i in ver["items"] if i["file"] == "longform__video.mp4")
    assert long_v["measured"]["duration_ms"] >= 61_000 and long_v["measured"]["audio_codec"] == "aac"
    assert any(i["file"] == "carousel__slideshow.mp4" for i in ver["items"])
