"""Mission 39 lane F: production composer (every format, tiny local renders), storyboard determinism, subtitle sync,
loudness, thumbnails, final validation, preview package checksums, rights metadata, S3 journals/commit/checksums,
signed artifact access, worker credential guard, presenter audio route. DB-free; no network (S3 is an in-memory
httpx MockTransport); renders are tiny (1/8-1/16 of the profile frame, 4-8 fps) and their temp dirs are removed."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

import pytest

from brain_nexus.media.composer import checks
from brain_nexus.media.composer import package as pkg
from brain_nexus.media.composer.produce import ProductionError, missing_rights, presenter_route_for, produce
from brain_nexus.media.composer.spec import FORMAT_KEYS, FormatRefused, spec_for
from brain_nexus.media.composer.storyboard import ProductionScript, StoryboardError, build_storyboard
from brain_nexus.media.render import engine
from brain_nexus.media.render.pipelines import RenderContext
from brain_nexus.media.rights import Provenance
from brain_nexus.media.store import AssetCorrupted, AssetNotFound, LocalAssetStore, StoreScopeError
from brain_nexus.tests.test_b8c_media import _FakeS3, _s3

T, B = "tenant-m39f", "brand-m39f"
SYN = Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True, recorded_by="test")
needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="FFmpeg not installed (dev-only renderer)")


@pytest.fixture()
def work():
    d = Path(tempfile.mkdtemp(prefix="bn-m39f-"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _ctx(work: Path, store=None) -> RenderContext:
    return RenderContext(store=store or LocalAssetStore(work / "store"), tenant_id=T, brand_id=B,
                         as_of="2026-12-23T00:00:00Z", workdir=work / "w", recorded_by="test")


def _script(n_points: int = 1, *, presenter: bool = False, chart: bool = True) -> ProductionScript:
    secs: list[dict] = [{"kind": "hook", "text": "Small amounts saved early grow over time."}]
    if chart:
        secs.append({"kind": "chart", "text": "A fixed monthly saving accumulates.",
                     "chart": {"kind": "bar", "title": "Savings after N years", "labels": ["1y", "3y", "5y"],
                               "values": [12, 38, 66], "unit": "k", "source_ref": "mem:demo-1"}})
    if presenter:
        secs.append({"kind": "presenter", "text": "Here is what that means for you.", "speaker": "Host"})
    for i in range(n_points):
        secs.append({"kind": "point", "text": f"Point {i + 1}: consistency matters more than timing, every month."})
    secs.append({"kind": "disclosure", "text": "Educational content only, not financial advice."})
    return ProductionScript(script_id="m39f-s1", title="Why saving early matters", brand_name="Sandbox Brand",
                            cta="Follow for more", sections=secs)


def _tone(ms: int) -> bytes:
    from brain_nexus.media.render import audio as raudio

    return raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=ms))


def _clip(work: Path, ms: int = 1500) -> bytes:
    out = work / "clip.mp4"
    subprocess.run([str(engine.ffmpeg_path()), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc=s=68x120:r=8:d={ms / 1000}", "-f", "lavfi", "-i", f"sine=f=330:d={ms / 1000}",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)],
                   check=True, timeout=60)
    return out.read_bytes()


def _assets(res: dict) -> dict[str, dict]:
    return {a["role"]: a for a in res["assets"]}


def _check_common(res: dict, ctx: RenderContext) -> None:
    assert res["status"] in ("PRODUCED", "PRODUCED_WITH_FLAGS"), res["validation"]
    assert res["publish"] == "BLOCKED" and res["approval_effect"] == "NONE" and res["synthetic"] is True
    for v in res["validation"].values():
        if isinstance(v, dict) and "verdict" in v:
            assert v["verdict"] not in ("FAIL", "INVALID"), v
    # rights metadata for EVERY asset (inputs + outputs) in the stored rights manifest
    rm = json.loads(ctx.store.get(T, B, res["rights_manifest_sha256"]))
    shas = [a["asset_sha256"] for a in res["assets"] if a["role"] not in ("rights_manifest", "validation_report",
                                                                          "preview_package")]
    assert missing_rights(rm, shas) == []
    assert all(r["source"] and r["license_status"] and r["decision"] for r in rm["records"])
    assert rm["publishable"] is False  # synthetic: never publishable
    # preview package: deterministic zip, manifest + checksums verified
    z = ctx.store.get(T, B, res["package"]["asset_sha256"])
    assert pkg.verify_package(z)["valid"] is True
    names = zipfile.ZipFile(io.BytesIO(z)).namelist()
    assert "manifest.json" in names and "CHECKSUMS.sha256" in names


# ---- formats ---------------------------------------------------------------------------------------------------------
def test_format_registry_dimensions_and_limits():
    assert set(FORMAT_KEYS) >= {"whatsapp_text", "whatsapp_static", "whatsapp_motion", "youtube_short",
                                "youtube_long", "static_post", "carousel"}
    short, long_ = spec_for("youtube_short"), spec_for("youtube_long")
    assert (short.width, short.height, short.aspect) == (1080, 1920, "9:16")
    assert short.max_duration_ms <= 180_000 and short.thumbnail == (1080, 1920)
    assert (long_.width, long_.height, long_.aspect) == (1920, 1080, "16:9")
    assert long_.thumbnail == (1280, 720) and long_.min_duration_ms == 61_000
    with pytest.raises(FormatRefused):
        spec_for("tiktok_video")


def test_disabled_platform_is_refused(monkeypatch):
    from brain_nexus.publishing.platforms import descriptors

    def deny(platform: str):
        raise descriptors.PlatformDenied(platform, "PLATFORM_DISABLED", f"{platform} disabled (test)")

    monkeypatch.setattr(descriptors, "require_enabled", deny)
    with pytest.raises(FormatRefused) as e:
        spec_for("youtube_short")
    assert e.value.code == "PLATFORM_DISABLED"
    with pytest.raises(ProductionError) as e2:
        produce(None, {"format": "whatsapp_text", "script": _script(1).model_dump(mode="json")})
    assert e2.value.code == "PLATFORM_DISABLED"


# ---- storyboard ------------------------------------------------------------------------------------------------------
def test_storyboard_is_deterministic_and_budgeted():
    s, spec = _script(2), spec_for("youtube_short")
    a = build_storyboard(s, spec, narration_ms={0: 2100, 1: 2500}, frame=(134, 240), fps=8)
    b = build_storyboard(s, spec, narration_ms={0: 2100, 1: 2500}, frame=(134, 240), fps=8)
    assert a.storyboard_sha256 == b.storyboard_sha256 and a.model_dump() == b.model_dump()
    c = build_storyboard(s, spec, narration_ms={0: 2600, 1: 2500}, frame=(134, 240), fps=8)
    assert c.storyboard_sha256 != a.storyboard_sha256
    t = 0
    for sc in a.scenes:
        assert sc.start_ms == t and sc.duration_ms > 0
        assert (sc.duration_ms * 8) % 1000 == 0  # snapped to whole frames
        if sc.narration_start_ms is not None:
            assert sc.narration_start_ms >= sc.start_ms
            assert sc.narration_start_ms + sc.narration_ms <= sc.start_ms + sc.duration_ms
        t += sc.duration_ms
    assert a.duration_ms == t


def test_storyboard_refusals():
    with pytest.raises(StoryboardError) as e:
        build_storyboard(_script(1), spec_for("youtube_long"))
    assert e.value.code == "SCRIPT_TOO_SHORT_FOR_FORMAT"
    with pytest.raises(StoryboardError) as e:
        build_storyboard(_script(1), spec_for("presenter_short"))
    assert e.value.code == "PRESENTER_SECTION_MISSING"
    with pytest.raises(StoryboardError) as e:
        build_storyboard(_script(1), spec_for("youtube_short"), narration_ms={0: 200_000})
    assert e.value.code == "SCRIPT_TOO_LONG_FOR_FORMAT"
    bad = _script(1).model_dump(mode="json")
    bad["sections"][1]["chart"]["title"] = "Live stock ticker price target"
    with pytest.raises(StoryboardError) as e:
        build_storyboard(ProductionScript.model_validate(bad), spec_for("youtube_short"))
    assert e.value.code == "CHART_PROHIBITED_IMAGERY"


# ---- every format renders locally (tiny) ----------------------------------------------------------------------------
def test_whatsapp_text(work):
    ctx = _ctx(work)
    res = produce(ctx, {"format": "whatsapp_text", "script": _script(1).model_dump(mode="json")})
    _check_common(res, ctx)
    txt = ctx.store.get(T, B, res["primary_sha256"]).decode("utf-8")
    assert "Why saving early matters" in txt and "not financial advice" in txt


@pytest.mark.parametrize("fmt", ["whatsapp_static", "static_post"])
def test_static_formats(work, fmt):
    ctx = _ctx(work)
    res = produce(ctx, {"format": fmt, "script": _script(1).model_dump(mode="json"), "scale": 8})
    _check_common(res, ctx)
    spec = spec_for(fmt)
    a = _assets(res)
    prim = next(x for x in res["assets"] if x["asset_sha256"] == res["primary_sha256"])
    assert prim["mime_type"] in ("image/png", "image/jpeg")
    assert abs(prim["width"] - spec.width // 8) <= 1 and abs(prim["height"] - spec.height // 8) <= 1
    assert "rights_manifest" in a and "validation_report" in a


@pytest.mark.parametrize("fmt", ["carousel", "youtube_carousel"])
def test_carousel_formats(work, fmt):  # too many sections for the format is refused, never truncated
    ctx = _ctx(work)
    res = produce(ctx, {"format": fmt, "script": _script(1).model_dump(mode="json"), "scale": 8})
    _check_common(res, ctx)
    slides = [a for a in res["assets"] if a["role"].startswith("slide_")]
    spec = spec_for(fmt)
    assert spec.min_slides <= len(slides) <= spec.max_slides
    assert len({a["asset_sha256"] for a in slides}) == len(slides)


@needs_ffmpeg
@pytest.mark.parametrize("fmt", ["whatsapp_motion", "youtube_short"])
def test_short_video_formats(work, fmt):
    ctx = _ctx(work)
    n0 = ctx.store.put(T, B, _tone(2200), SYN, label="mock narration 0")
    n1 = ctx.store.put(T, B, _tone(2600), SYN, label="mock narration 1")
    res = produce(ctx, {"format": fmt, "script": _script(1).model_dump(mode="json"), "scale": 8, "fps": 8,
                        "narration": [{"section_index": 0, "asset_sha256": n0.sha256},
                                      {"section_index": 1, "asset_sha256": n1.sha256}]})
    _check_common(res, ctx)
    spec = spec_for(fmt)
    v = res["validation"]["video"]
    assert v["decoded"] is True and v["probe"]["video_codec"] == "h264" and v["probe"]["audio_codec"] == "aac"
    assert v["probe"]["pix_fmt"] == "yuv420p" and abs(v["probe"]["fps"] - 8) < 0.01
    assert tuple(res["frame"]) == (v["probe"]["width"], v["probe"]["height"])
    assert abs(v["probe"]["duration_ms"] - res["duration_ms"]) <= 125 + 40
    assert res["duration_ms"] <= spec.max_duration_ms
    # loudness: within the (PENDING_OWNER) target, or flagged - never silently passed
    loud = v["loudness"]
    assert loud["target_status"] == "SANDBOX_ASSUMPTION_PENDING_OWNER"
    assert loud["within_target"] is True or any("loud" in f.lower() for f in v["flags"])
    a = _assets(res)
    assert {"video", "audio_mix", "srt", "vtt", "poster", "storyboard"} <= set(a)
    if spec.thumbnail:  # YouTube: cover/thumbnail at the platform size; WhatsApp motion has none
        th = ctx.store.get(T, B, a["thumbnail"]["asset_sha256"])
        assert checks.validate_thumbnail(th, "short_video")["verdict"] == "PASS"
        assert (a["thumbnail"]["width"], a["thumbnail"]["height"]) == spec.thumbnail
    else:
        assert "thumbnail" not in a


@needs_ffmpeg
def test_subtitle_cues_follow_measured_narration(work):
    from brain_nexus.media import subtitles

    ctx = _ctx(work)
    script = _script(1, chart=False)
    narr = [{"section_index": i, "asset_sha256": ctx.store.put(T, B, _tone(1800 + 300 * i), SYN,
                                                                label=f"n{i}").sha256}
            for i in range(len(script.sections))]
    res = produce(ctx, {"format": "youtube_short", "script": script.model_dump(mode="json"), "scale": 8, "fps": 8,
                        "narration": narr})
    assert res["narration_aligned"] is True
    sync = res["validation"]["video"]["subtitle_sync"]
    assert sync["in_sync"] is True and sync["tolerance_ms"] == 50
    cues, errs = subtitles.parse_subtitles(ctx.store.get(T, B, _assets(res)["srt"]["asset_sha256"]).decode(), "srt")
    assert not errs
    starts = sorted(p["start_ms"] for p in res["audio_placements"] if p["role"].startswith("narration"))
    assert len(starts) == len(narr) and len(cues) >= len(narr)
    for st in starts:  # every narration placement has a cue starting within the 50 ms tolerance
        assert any(abs(c.start_ms - st) <= 50 for c in cues), (st, [c.start_ms for c in cues])
    vtt = ctx.store.get(T, B, _assets(res)["vtt"]["asset_sha256"]).decode()
    assert vtt.startswith("WEBVTT")


@needs_ffmpeg
def test_youtube_long_form_with_thumbnail(work):
    ctx = _ctx(work)
    res = produce(ctx, {"format": "youtube_long", "script": _script(14).model_dump(mode="json"), "scale": 16,
                        "fps": 4})
    _check_common(res, ctx)
    assert res["duration_ms"] >= 61_000
    th = ctx.store.get(T, B, _assets(res)["thumbnail"]["asset_sha256"])
    rep = checks.validate_thumbnail(th, "long_video")
    assert rep["verdict"] == "PASS" and (rep["width"], rep["height"]) == (1280, 720)
    assert res["validation"]["video"]["probe"]["width"] == 120


@needs_ffmpeg
def test_presenter_short_assembly_route_never_claims_lip_sync(work):
    ctx = _ctx(work)
    clip = ctx.store.put(T, B, _clip(work), SYN, label="mock presenter clip")
    script = _script(1, presenter=True, chart=False)
    pi = next(i for i, s in enumerate(script.sections) if s.kind == "presenter")
    res = produce(ctx, {"format": "presenter_short", "script": script.model_dump(mode="json"), "scale": 8,
                        "fps": 8, "presenter_clips": [{"section_index": pi, "asset_sha256": clip.sha256,
                                                       "avatar_id": "avatar-demo"}]})
    _check_common(res, ctx)
    assert res["presenter"]["lip_sync_claimed"] is False
    rm = json.loads(ctx.store.get(T, B, res["rights_manifest_sha256"]))
    assert any(r["role"] == "presenter_clip" and r["direction"] == "input" for r in rm["records"])
    prov = ctx.store.head(T, B, res["primary_sha256"]).provenance
    assert clip.sha256 in prov.derived_from and "ref:presenter_consent:avatar-demo" in prov.derived_from


def test_production_input_from_another_scope_is_not_found(work):
    ctx = _ctx(work)
    other = ctx.store.put("tenant-other", B, _tone(1000), SYN, label="x")
    with pytest.raises(ProductionError) as e:
        produce(ctx, {"format": "youtube_short", "script": _script(1).model_dump(mode="json"), "scale": 8,
                      "narration": [{"section_index": 0, "asset_sha256": other.sha256}]})
    assert e.value.code == "INPUT_ASSET_NOT_FOUND"


# ---- validation rejects bad media ------------------------------------------------------------------------------------
@needs_ffmpeg
def test_validation_rejects_bad_media(work):
    p = work / "bad.mp4"
    subprocess.run([str(engine.ffmpeg_path()), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    "testsrc=s=64x64:r=5:d=1", "-c:v", "libx264", "-pix_fmt", "yuv444p", str(p)], check=True,
                   timeout=60)
    rep = checks.validate_video(p, frame=(134, 240), fps=8, expected_ms=5000, min_ms=None, max_ms=None, srt=None,
                                windows=None)
    assert rep["verdict"] == "FAIL"
    joined = " ".join(rep["violations"])
    assert "frame" in joined or "64x64" in joined
    trunc = work / "trunc.mp4"
    trunc.write_bytes(p.read_bytes()[: len(p.read_bytes()) // 3])
    assert checks.validate_video(trunc, frame=(64, 64), fps=5, expected_ms=1000, min_ms=None, max_ms=None,
                                 srt=None, windows=None)["verdict"] == "FAIL"
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (640, 360), (10, 20, 30)).save(buf, "JPEG")
    assert checks.validate_thumbnail(buf.getvalue(), "long_video")["verdict"] == "FAIL"  # not 1280x720


def test_preview_package_detects_tampering():
    files = [{"name": "a.txt", "role": "text", "mime_type": "text/plain", "data": b"hello", "sha256":
              __import__("hashlib").sha256(b"hello").hexdigest(), "bytes": 5}]
    z, manifest = pkg.build_package(files, {"format": "whatsapp_text"})
    assert pkg.build_package(files, {"format": "whatsapp_text"})[0] == z  # deterministic bytes
    assert pkg.verify_package(z)["valid"] is True
    src = zipfile.ZipFile(io.BytesIO(z))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as dst:
        for n in src.namelist():
            dst.writestr(n, b"HELLO" if n.endswith("a.txt") else src.read(n))
    with pytest.raises(pkg.PackageInvalid):
        pkg.verify_package(out.getvalue())


def test_missing_rights_detected():
    assert missing_rights({"records": [{"asset_sha256": "a" * 64}]}, ["a" * 64, "b" * 64]) == ["b" * 64]


# ---- S3 store for workers: journals, commit verification, scope, checksums ----------------------------------------
def test_s3_journal_commit_and_scope(work):
    from brain_nexus.media import media_job_exec as X

    fake = _FakeS3()
    st = _s3(fake)
    staged = X.StagedStore(st, LocalAssetStore(work / "stage"))
    rec = staged.put(T, B, b"artifact-bytes", SYN, label="out")
    assert fake.objects == {}  # nothing reaches the bucket before commit
    assert staged.commit(T, B) == [rec.sha256]
    assert f"media/{T}/{B}/objects/{rec.sha256}" in fake.objects
    X.write_commit(st, T, B, "job1", 1, {"outputs": [rec.sha256], "output_sha256": rec.sha256, "result": {}})
    assert f"media/{T}/{B}/jobs/mj-job1-a1.json" in fake.objects
    assert X.load_commit(st, T, B, "job1", 1)["outputs"] == [rec.sha256]
    assert X.load_commit(st, "tenant-other", B, "job1", 1) is None  # another tenant's prefix: nothing
    with pytest.raises(AssetNotFound):
        st.head("tenant-other", B, rec.sha256)
    with pytest.raises(StoreScopeError):
        st.head("../" + T, B, rec.sha256)
    with pytest.raises(StoreScopeError):
        st.read_journal(T, B, "../x")
    assert st.storage_key(T, B, rec.sha256).startswith(f"media/{T}/{B}/objects/") and st.backend == "s3"
    # checksum mismatch on read: detected, and a commit record over corrupted outputs is not reused
    fake.objects[f"media/{T}/{B}/objects/{rec.sha256}"] = b"tampered"
    with pytest.raises(AssetCorrupted):
        st.get(T, B, rec.sha256)
    assert X.load_commit(st, T, B, "job1", 1) is None


def test_commit_verification_fails_on_write_corruption(work):
    from brain_nexus.media import media_job_exec as X

    class Corrupting(_FakeS3):
        def __call__(self, request):
            r = super().__call__(request)
            if request.method == "PUT" and "/objects/" in request.url.path:
                key = request.url.path.lstrip("/").partition("/")[2]
                self.objects[key] = b"bit-rot"
            return r

    fake = Corrupting()
    staged = X.StagedStore(_s3(fake), LocalAssetStore(work / "stage"))
    staged.put(T, B, b"good-bytes", SYN)
    with pytest.raises(AssetCorrupted):
        staged.commit(T, B)


def test_local_store_journal_round_trip(work):
    st = LocalAssetStore(work / "s")
    st.write_journal(T, B, "mj-x-a1", {"a": 1})
    assert st.read_journal(T, B, "mj-x-a1") == {"a": 1} and st.read_journal(T, B, "mj-y-a1") is None
    assert st.backend == "local"


def test_job_store_selection(work):
    from brain_nexus.media import media_jobs as mj
    from brain_nexus.media.s3_store import S3AssetStore, S3StoreError

    assert mj.job_store({}.get) is None
    assert isinstance(mj.job_store({"BN_MEDIA_STORE_DIR": str(work)}.get), LocalAssetStore)
    env = {"BN_MEDIA_STORE_BACKEND": "s3", "BN_MEDIA_S3_ENDPOINT": "http://127.0.0.1:3900",
           "BN_MEDIA_S3_BUCKET": "bn-media", "BN_MEDIA_S3_ACCESS_KEY_ID": "ak",
           "BN_MEDIA_S3_SECRET_ACCESS_KEY": "sk-test-only"}
    assert isinstance(mj.job_store(env.get), S3AssetStore)
    env.pop("BN_MEDIA_S3_BUCKET")
    with pytest.raises(S3StoreError):
        mj.job_store(env.get)


def test_worker_guard_allows_only_the_scoped_media_store_key():
    from brain_nexus.workflows.worker_main import guard

    env = {"BN_MEDIA_STORE_BACKEND": "s3", "BN_MEDIA_S3_ACCESS_KEY_ID": "x", "BN_MEDIA_S3_SECRET_ACCESS_KEY": "y"}
    assert any("BN_MEDIA_S3_SECRET_ACCESS_KEY" in v for v in guard("media", env))  # not scoped: refused
    env["BN_MEDIA_ARTIFACT_STORE_SCOPE"] = "media-artifacts"
    assert not any("credential" in v for v in guard("media", env))
    env["AWS_SECRET_ACCESS_KEY"] = "z"
    assert any("AWS_SECRET_ACCESS_KEY" in v for v in guard("media", env))
    env.pop("AWS_SECRET_ACCESS_KEY")
    env["BN_MEDIA_STORE_BACKEND"] = "local"
    assert any("BN_MEDIA_S3_ACCESS_KEY_ID" in v for v in guard("media", env))


# ---- signed short-lived access ---------------------------------------------------------------------------------------
def test_signed_access_tokens():
    from brain_nexus.media import artifacts as art

    sha = "c" * 64
    env = {"BN_MEDIA_ACCESS_SIGNING_KEY": "k" * 40}
    tok = art.sign_access(T, B, sha, ttl_s=60, now=1000.0, env=env)
    p = art.verify_access(tok["token"], now=1010.0, env=env)
    assert (p["t"], p["b"], p["s"], p["p"]) == (T, B, sha, "preview")
    with pytest.raises(art.AccessRefused) as e:
        art.verify_access(tok["token"], now=1061.0, env=env)
    assert e.value.status == 410
    body, mac = tok["token"].split(".")
    forged = json.loads(art._unb64(body))
    forged["t"] = "tenant-other"
    fb = art._b64(json.dumps(forged, sort_keys=True, separators=(",", ":")).encode())
    with pytest.raises(art.AccessRefused) as e:
        art.verify_access(f"{fb}.{mac}", now=1010.0, env=env)
    assert e.value.code == "ACCESS_TOKEN_INVALID"
    with pytest.raises(art.AccessRefused):
        art.verify_access(tok["token"], now=1010.0, env={"BN_MEDIA_ACCESS_SIGNING_KEY": "z" * 40})
    with pytest.raises(art.AccessRefused):
        art.sign_access(T, B, sha, ttl_s=901, env=env)
    with pytest.raises(art.AccessRefused) as e:
        art.sign_access(T, B, sha, env={"BN_ENV": "staging"})
    assert e.value.code == "ACCESS_SIGNING_KEY_MISSING"


# ---- presenter audio route -------------------------------------------------------------------------------------------
def test_presenter_route_selection():
    from brain_nexus.media.provider_pipeline import ProviderPipeline

    ext = presenter_route_for(ProviderPipeline(narration="elevenlabs", presenter="heygen",
                                               presenter_audio="external_audio_lipsync"))
    assert ext["route"] == "external_audio_lipsync" and ext["clip_audio"] is True
    assert ext["lip_sync_claimed"] is False and "NOT verified" in ext["lip_sync_note"]
    asm = presenter_route_for(ProviderPipeline(narration="elevenlabs", presenter="heygen",
                                               presenter_audio="assembly"))
    assert asm["route"] == "assembly" and asm["narration_over_clip"] is True and "NO lip-sync" in asm["lip_sync_note"]
    assert presenter_route_for({"presenter": "none", "presenter_audio": "provider_tts"})["route"] == "assembly"
    assert ProviderPipeline(narration="elevenlabs", presenter="heygen",
                            presenter_audio="external_audio_lipsync").for_mode("mock").lip_sync() is True
    with pytest.raises(ValueError):
        ProviderPipeline(narration="openai", presenter="heygen", presenter_audio="external_audio_lipsync")


class _Ops:
    def __init__(self):
        self.bodies: list[dict] = []

    def submit(self, body):
        self.bodies.append(body)
        return 422, {"error_code": "TEST_STOP", "message": "stop after the first submission"}

    def orchestrate(self, body):  # pragma: no cover - never reached
        raise AssertionError("not reached")

    def sleep(self, s):
        pass


def _gate(text: str) -> dict:
    import hashlib

    return {"decision": "READY", "chunks": [text], "script_sha256": hashlib.sha256(text.encode()).hexdigest()}


def _run(state, ops, narration_for=None):
    from brain_nexus.agents.central_brain import production_b9c_presenter as pp

    return pp.run_pipeline(ops, state, gate=_gate("Here is what that means for you."), tenant_id=T, brand_id=B,
                           run_tag="m39f", cost_of=lambda s, b: {"cost_bound_microcredits": 0},
                           consent_problems=lambda items: [], ceiling=None, spent_elsewhere=0,
                           narration_for=narration_for)


def test_presenter_pipeline_external_audio_route_sends_measured_narration():
    from brain_nexus.agents.central_brain import production_b9c_presenter as pp

    calls: list[int] = []
    sha = "d" * 64

    def narration_for(i, text):
        calls.append(i)
        return {"audio_sha256": sha, "audio_duration_ms": 2100, "audio_provider": "mock"}

    state = pp.new_state(workflow_id="W09", provider_id="mock", avatar_id="avatar-demo", voice_id="voice-demo")
    ops = _Ops()
    _run(state, ops, narration_for)
    v = ops.bodies[0]["video"]
    assert (v["audio_sha256"], v["audio_duration_ms"], v["audio_provider"]) == (sha, 2100, "mock")
    assert state["audio_route"] == "external_audio_lipsync" and state["segments"][0]["narration"]["audio_sha256"] == sha
    _run(state, ops, narration_for)  # resumed pass: the stored narration is reused (same audio, no new request)
    assert calls == [0] and ops.bodies[-1]["video"]["audio_sha256"] == sha


def test_presenter_pipeline_without_route_is_unchanged_and_missing_narration_holds():
    from brain_nexus.agents.central_brain import production_b9c_presenter as pp

    ops = _Ops()
    state = pp.new_state(workflow_id="W09", provider_id="mock", avatar_id="avatar-demo", voice_id="voice-demo")
    _run(state, ops)
    assert "audio_sha256" not in ops.bodies[0]["video"] and "audio_route" not in state
    ops2 = _Ops()
    st2 = pp.new_state(workflow_id="W09", provider_id="mock", avatar_id="avatar-demo", voice_id="voice-demo")
    _run(st2, ops2, lambda i, t: None)
    assert ops2.bodies == [] and st2["code"] == "PRESENTER_NARRATION_UNAVAILABLE"


def test_the_voice_of_a_long_part_is_ordered_in_segments_the_route_accepts():
    """A part for the presenter may have 2,376 characters, a segment of the voiceover route 2,000."""
    from types import SimpleNamespace as NS

    from brain_nexus.agents.central_brain.production_b9c import _presenter_narration
    from brain_nexus.media.presenter_script import chunk_limit
    from brain_nexus.sandbox.media_router import VoiceoverBody

    text = " ".join(f"Sentence {n} says what the risk of one trade is." for n in range(60))[:chunk_limit()].strip()
    asked = []

    def post(path, who, body):
        asked.append(VoiceoverBody.model_validate(body))
        return 200, {"status": "RENDERED", "assets": [{"mime_type": "audio/wav", "duration_ms": 9000, "asset_sha256": "e" * 64}]}

    ctx = NS(st={"provider_pipeline": {"narration": "mock"}}, api=NS(post=post), who="x", spec=NS(workflow_id="W08"),
             runner=NS(brand_id=B, run_tag="12345678"))
    assert len(text) > 2000 and _presenter_narration(ctx)(0, text)["audio_duration_ms"] == 9000
    assert len(asked[0].segments) == 2 and " ".join(s.text for s in asked[0].segments) == text


# ---- the new media job handlers (what the media worker runs) --------------------------------------------------------
def _staged_ctx(work: Path):
    from brain_nexus.media import media_job_exec as X

    real = LocalAssetStore(work / "store")
    st = X.StagedStore(real, LocalAssetStore(work / "stage"))
    return RenderContext(store=st, tenant_id=T, brand_id=B, as_of="2026-12-23T00:00:00Z", workdir=work / "w",
                         recorded_by="test"), real, st


def _handler(ctx, jt, p):
    from brain_nexus.media import media_job_exec as X
    from brain_nexus.media import media_jobs as mj

    return X.run_handler(jt, mj.validate_params(jt, p), {}, ctx, lambda *_: None)


def test_production_render_handler_stages_outputs_and_maps_refusals(work):
    from brain_nexus.media import media_job_exec as X

    ctx, real, st = _staged_ctx(work)
    out, primary = _handler(ctx, "production_render", {"format": "whatsapp_static",
                                                       "script": _script(1).model_dump(mode="json"), "scale": 8})
    assert primary == out["primary_sha256"] and real.list(T, B) == []  # staged only, until the activity commits
    assert {a.sha256 for a in st.staged(T, B)} >= {a["asset_sha256"] for a in out["assets"]}
    with pytest.raises(X.JobFailure) as e:
        _handler(ctx, "production_render", {"format": "youtube_long", "script": _script(1).model_dump(mode="json"),
                                            "scale": 16})
    assert e.value.code == "INPUT_INVALID" and e.value.details["code"] == "SCRIPT_TOO_SHORT_FOR_FORMAT"
    with pytest.raises(X.JobFailure) as e:
        _handler(ctx, "production_render", {"format": "youtube_short", "script": _script(1).model_dump(mode="json"),
                                            "narration": [{"section_index": 0, "asset_sha256": "e" * 64}]})
    assert e.value.code == "INPUT_ASSET_NOT_FOUND"


@needs_ffmpeg
def test_delivery_transcode_and_voiced_video_handlers(work):
    from brain_nexus.media.render import samples

    ctx, real, st = _staged_ctx(work)
    clip = real.put(T, B, _clip(work, 1000), SYN, label="master")
    from brain_nexus.media import media_job_exec as X

    with pytest.raises(X.JobFailure) as e:  # the primary profile needs no transcode: a deterministic refusal
        _handler(ctx, "delivery_transcode", {"asset_sha256": clip.sha256, "profile_id": "h264_aac_mp4"})
    assert e.value.code == "INPUT_INVALID"
    try:
        out, primary = _handler(ctx, "delivery_transcode", {"asset_sha256": clip.sha256,
                                                            "profile_id": "vp9_opus_webm"})
    except X.JobFailure as f:  # this FFmpeg build has no libvpx: reported, never faked
        assert f.code == "RENDERER_UNAVAILABLE"
    else:
        assert out["kind"] == "delivery_transcode" and out["asset"]["asset_sha256"] == primary
        assert out["asset"]["mime_type"] == "video/webm" and out["status"] in ("RENDERED", "RENDERED_WITH_ISSUES")
    mock_voice = Provenance(source="provider_generated", license_status="SYNTHETIC", synthetic=True,
                            provider_id="mock", request_id="mock-voice-1", recorded_by="test")  # mock provider answer
    wav = real.put(T, B, _tone(3000), mock_voice, label="mock provider voice")
    sb = samples.w09_outputs()[0]
    out, primary = _handler(ctx, "voiced_video", {"format": "short_video", "storyboard": sb.model_dump(mode="json"),
                                                  "voice_wav_sha256": wav.sha256, "width": 136, "height": 240,
                                                  "fps": 8, "burn_in": False, "preview": False})
    vid = next(a for a in out["bundle"]["assets"] if a["role"] == "video")
    assert primary == vid["asset_sha256"] and (vid["width"], vid["height"]) == (136, 240)
