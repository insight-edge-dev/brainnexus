"""Mission 37 lane A3/I: presenter timeline planning + FFmpeg assembly, DB-free (sandbox, pre-T00).

Pure refusal codes (missing / duplicated / out-of-order / unexpected / hash mismatch / not completed / mixed
providers / bad index), chunk integrity (``verify_chunks``), and a real local FFmpeg assembly of synthetic mock clips:
a decodable MP4 whose duration, resolution and codecs are checked, subtitles shifted per segment offset, loudness
normalized, and a provenance manifest per segment. No network, no provider, nothing published.
"""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest

from brain_nexus.media import subtitles
from brain_nexus.media.render import engine
from brain_nexus.media.render import presenter_orchestration as po
from brain_nexus.media.render import presenter_timeline as ptl
from brain_nexus.media.render import presenter_video as pv
from brain_nexus.media.render.pipelines import RenderContext
from brain_nexus.media.store import LocalAssetStore
from brain_nexus.media.video_tasks import AvatarVideoTask

needs_ffmpeg = pytest.mark.skipif(engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")
TEXTS = ["Saving a little every month builds a habit.", "A written plan helps you stay consistent over time.",
         "Educational content only, not advice."]


def sha(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


def expected(texts=TEXTS):
    return [ptl.ExpectedChunk(index=i, sha256=sha(t), chars=len(t), text=t) for i, t in enumerate(texts)]


def fake_jobs(texts=TEXTS, over=None):
    over = over or {}
    jobs, refs = {}, []
    for i, t in enumerate(texts):
        jid = str(uuid.uuid4())
        jobs[jid] = {"job_id": jid, "state": "COMPLETED", "script_sha256": sha(t), "script_chars": len(t),
                     "provider_id": "mock", "asset_sha256": "ab" * 32, "captions_sha256": None, "bound_seconds": 60,
                     "synthetic": True, **over.get(i, {})}
        refs.append(ptl.SegmentRef(index=i, chunk_sha256=sha(t), job_id=jid))
    return jobs, refs


def codes(fn):
    with pytest.raises(ptl.TimelineRefused) as ei:
        fn()
    return [e["code"] for e in ei.value.errors]


# ---- planning (pure) ------------------------------------------------------------------------------------------------
def test_plan_accepts_complete_ordered_segments():
    jobs, refs = fake_jobs()
    planned = ptl.plan_timeline(expected(), refs, jobs)
    assert [p.index for p in planned] == [0, 1, 2]
    assert [p.chunk_sha256 for p in planned] == [sha(t) for t in TEXTS]


def test_plan_refuses_out_of_order_duplicate_missing_and_unexpected():
    jobs, refs = fake_jobs()
    assert "SEGMENT_OUT_OF_ORDER" in codes(lambda: ptl.plan_timeline(expected(), [refs[1], refs[0], refs[2]], jobs))
    assert "SEGMENT_DUPLICATE" in codes(lambda: ptl.plan_timeline(expected(), [refs[0], refs[0], refs[1], refs[2]],
                                                                 jobs))
    same_job = ptl.SegmentRef(index=1, chunk_sha256=refs[1].chunk_sha256, job_id=refs[0].job_id)
    assert "SEGMENT_DUPLICATE" in codes(lambda: ptl.plan_timeline(expected(), [refs[0], same_job, refs[2]], jobs))
    assert codes(lambda: ptl.plan_timeline(expected(), [refs[0], refs[2]], jobs)) == ["SEGMENT_MISSING"]
    extra = ptl.SegmentRef(index=3, chunk_sha256="cd" * 32, job_id=str(uuid.uuid4()))
    assert "SEGMENT_UNEXPECTED" in codes(lambda: ptl.plan_timeline(expected(), [*refs, extra], jobs))
    bad = [ptl.ExpectedChunk(index=1, sha256=sha("x"), chars=1)]
    assert codes(lambda: ptl.plan_timeline(bad, refs[:1], jobs)) == ["SEGMENT_INDEX_INVALID"]


def test_plan_refuses_hash_mismatch_state_and_scope():
    jobs, refs = fake_jobs()
    swapped = [ptl.SegmentRef(index=0, chunk_sha256=refs[0].chunk_sha256, job_id=refs[1].job_id),
               ptl.SegmentRef(index=1, chunk_sha256=refs[1].chunk_sha256, job_id=refs[0].job_id), refs[2]]
    assert set(codes(lambda: ptl.plan_timeline(expected(), swapped, jobs))) == {"SEGMENT_HASH_MISMATCH"}
    wrong_seg = ptl.SegmentRef(index=0, chunk_sha256="ee" * 32, job_id=refs[0].job_id)
    assert codes(lambda: ptl.plan_timeline(expected(), [wrong_seg, *refs[1:]], jobs)) == ["SEGMENT_HASH_MISMATCH"]
    j2, r2 = fake_jobs(over={1: {"state": "UNCERTAIN"}})
    assert codes(lambda: ptl.plan_timeline(expected(), r2, j2)) == ["SEGMENT_NOT_COMPLETED"]
    j3, r3 = fake_jobs(over={2: {"asset_sha256": None}})
    assert codes(lambda: ptl.plan_timeline(expected(), r3, j3)) == ["SEGMENT_ASSET_MISSING"]
    j4, r4 = fake_jobs()
    j4[r4[0].job_id] = None  # not found in this tenant/brand (RLS-scoped read)
    assert codes(lambda: ptl.plan_timeline(expected(), r4, j4)) == ["SEGMENT_MISSING"]
    j5, r5 = fake_jobs(over={1: {"provider_id": "heygen", "synthetic": False}})
    assert codes(lambda: ptl.plan_timeline(expected(), r5, j5)) == ["SEGMENT_PROVIDER_MIXED"]


def test_verify_chunks_hash_checks():
    chunks = [{"index": i, "text": t, "sha256": sha(t), "chars": len(t)} for i, t in enumerate(TEXTS)]
    script = sha(" ".join(TEXTS))
    assert [c.index for c in po.verify_chunks(chunks, script)] == [0, 1, 2]
    assert po.verify_chunks(chunks, script, expected_script_sha256=script)

    def refused(*a, **k):
        with pytest.raises(po.OrchestrationRefused) as ei:
            po.verify_chunks(*a, **k)
        return ei.value.code

    tampered = [dict(c) for c in chunks]
    tampered[1]["text"] = tampered[1]["text"].replace("plan", "pIan")
    assert refused(tampered, script) == "CHUNK_INTEGRITY"
    assert refused(chunks, sha("other script")) == "SCRIPT_HASH_MISMATCH"
    assert refused(chunks, script, expected_script_sha256="00" * 32) == "SCRIPT_HASH_MISMATCH"
    assert refused(list(reversed(chunks)), script) == "CHUNK_ORDER_INVALID"
    assert refused(chunks[:1] + chunks[2:], script) == "CHUNK_ORDER_INVALID"
    assert refused([], script) == "VALIDATED_CHUNKS_ABSENT"


# ---- assembly (FFmpeg) ----------------------------------------------------------------------------------------------
def _ctx(tmp_path):
    return RenderContext(store=LocalAssetStore(tmp_path / "store"), tenant_id="t-m37", brand_id="b-m37",
                         as_of="2026-12-22T00:00:00Z", recorded_by="test-m37")


def _rendered(ctx, texts=TEXTS, secs=(2, 3, 4), aspect="16:9"):
    jobs, refs = {}, []
    for i, t in enumerate(texts):
        a = pv.mock_assets(ctx, AvatarVideoTask(task_id=f"m37-{i}", script=t, avatar_id="mock-avatar",
                                                voice_id="mock-voice", aspect_ratio=aspect), secs[i] * 1000)
        jid = str(uuid.uuid4())
        jobs[jid] = {"job_id": jid, "state": "COMPLETED", "script_sha256": sha(t), "script_chars": len(t),
                     "provider_id": "mock", "asset_sha256": a["asset_sha256"], "captions_sha256": a["captions_sha256"],
                     "bound_seconds": 60, "synthetic": True, "provider_video_id": None}
        refs.append(ptl.SegmentRef(index=i, chunk_sha256=sha(t), job_id=jid))
    return jobs, refs


@needs_ffmpeg
def test_assembly_produces_a_decodable_ordered_timeline_with_provenance(tmp_path):
    ctx = _ctx(tmp_path)
    jobs, refs = _rendered(ctx)
    planned = ptl.plan_timeline(expected(), refs, jobs)
    out = ptl.assemble_timeline(ctx, planned, workflow_id="W08", run_id="run-m37")
    assert out["status"] == "RENDERED", out["reason"]
    ch = out["checks"]
    assert ch["duration_ok"] and ch["resolution_ok"] and ch["codec_ok"] and ch["subtitles_in_sync"]
    assert ch["expected_duration_ms"] == 9000 and abs(ch["duration_ms"] - 9000) <= ch["duration_tolerance_ms"]
    assert ch["frame"] == [640, 360] and ch["probe"]["video_codec"] == "h264" and ch["probe"]["audio_codec"] == "aac"
    assert ch["loudnorm"] == "loudnorm=I=-16:TP=-1.5:LRA=11" and ch["loudness"]["within_target"] is True
    segs = out["segments"]
    assert [(s["index"], s["offset_ms"], s["duration_ms"]) for s in segs] == [(0, 0, 2000), (1, 2000, 3000),
                                                                              (2, 5000, 4000)]
    assert [s["clip_sha256"] for s in segs] == [jobs[r.job_id]["asset_sha256"] for r in refs]
    assert all(s["caption_source"] == "mock_captions" and s["cues"] >= 1 and s["synthetic"] for s in segs)
    # stored: decodable MP4 (every frame decoded), provenance derived from every clip, publish BLOCKED
    mp4 = ctx.store.get(ctx.tenant_id, ctx.brand_id, out["video_sha256"])
    work = tmp_path / "decode"
    work.mkdir()
    (work / "t.mp4").write_bytes(mp4)
    engine.run_ffmpeg(["-v", "error", "-i", "t.mp4", "-f", "null", "-"], cwd=work)
    vid = out["assets"]["video"]
    assert vid["publish_status"] == "BLOCKED" and vid["synthetic"] is True
    assert vid["provenance"]["derived_from"] == [s["clip_sha256"] for s in segs]
    man = json.loads(ctx.store.get(ctx.tenant_id, ctx.brand_id, out["manifest_sha256"]))
    assert man["video_sha256"] == out["video_sha256"] and [s["chunk_sha256"] for s in man["segments"]] == \
        [sha(t) for t in TEXTS]
    # subtitles: every cue of segment k lies inside [offset_k, offset_k + duration_k)
    cues, errs = subtitles.parse_subtitles(ctx.store.get(ctx.tenant_id, ctx.brand_id,
                                                         out["assets"]["srt"]["asset_sha256"]).decode(), "srt")
    assert not errs and len(cues) == sum(s["cues"] for s in segs)
    k = 0
    for s in segs:
        for c in cues[k:k + s["cues"]]:
            assert s["offset_ms"] <= c.start_ms < c.end_ms <= s["offset_ms"] + s["duration_ms"]
        k += s["cues"]
    # deterministic: the same inputs give the same content-addressed outputs (idempotent re-assembly)
    again = ptl.assemble_timeline(ctx, ptl.plan_timeline(expected(), refs, jobs), workflow_id="W08", run_id="run-m37")
    assert again["segments_sha256"] == out["segments_sha256"]


@needs_ffmpeg
def test_assembly_refuses_resolution_mismatch_wrong_aspect_and_corrupt_clip(tmp_path):
    ctx = _ctx(tmp_path)
    jobs, refs = _rendered(ctx, texts=TEXTS[:2], secs=(1, 1))
    vert = pv.mock_assets(ctx, AvatarVideoTask(task_id="m37-v", script=TEXTS[1], avatar_id="mock-avatar",
                                               voice_id="mock-voice", aspect_ratio="9:16"), 1000)
    jobs[refs[1].job_id]["asset_sha256"] = vert["asset_sha256"]
    planned = ptl.plan_timeline(expected(TEXTS[:2]), refs, jobs)
    assert codes(lambda: ptl.assemble_timeline(ctx, planned, workflow_id="W08")) == ["SEGMENT_RESOLUTION_MISMATCH"]
    j2, r2 = _rendered(ctx, texts=TEXTS[:1], secs=(1,))
    p2 = ptl.plan_timeline(expected(TEXTS[:1]), r2, j2)
    assert codes(lambda: ptl.assemble_timeline(ctx, p2, workflow_id="W09")) == ["SEGMENT_RESOLUTION_MISMATCH"]
    # corrupt stored bytes: the content-addressed read refuses
    sha_ = j2[r2[0].job_id]["asset_sha256"]
    obj = tmp_path / "store" / ctx.tenant_id / ctx.brand_id / "objects" / sha_[:2] / sha_
    assert obj.is_file()
    obj.write_bytes(b"\x00" * 64)
    p3 = ptl.plan_timeline(expected(TEXTS[:1]), r2, j2)
    assert codes(lambda: ptl.assemble_timeline(ctx, p3, workflow_id="W08")) == ["SEGMENT_ASSET_CORRUPTED"]


@needs_ffmpeg
def test_assembly_refuses_a_clip_without_audio_or_above_its_bound(tmp_path):
    from brain_nexus.media.render.ffmpeg_caps import encoder_args
    from brain_nexus.media.rights import Provenance

    ctx = _ctx(tmp_path)
    work = tmp_path / "silent"
    work.mkdir()
    enc = engine.h264_encoder()
    engine.run_ffmpeg(["-y", "-f", "lavfi", "-i", "color=c=black:s=640x360:r=10:d=1",
                       *encoder_args(enc, width=640, height=360, fps=10, still=False), "-pix_fmt", "yuv420p",
                       "v.mp4"], cwd=work)
    rec = ctx.store.put(ctx.tenant_id, ctx.brand_id, (work / "v.mp4").read_bytes(),
                        Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True, recorded_by="test"),
                        label="video-only clip")
    jobs, refs = fake_jobs(TEXTS[:1], over={0: {"asset_sha256": rec.sha256}})
    p = ptl.plan_timeline(expected(TEXTS[:1]), refs, jobs)
    assert codes(lambda: ptl.assemble_timeline(ctx, p, workflow_id="W08")) == ["SEGMENT_MEDIA_INVALID"]
    # a clip longer than its billed duration bound (+ slack) is refused, never silently cut
    jobs2, refs2 = _rendered(ctx, texts=TEXTS[:1], secs=(4,))
    jobs2[refs2[0].job_id]["bound_seconds"] = 1
    p2 = ptl.plan_timeline(expected(TEXTS[:1]), refs2, jobs2)
    assert codes(lambda: ptl.assemble_timeline(ctx, p2, workflow_id="W08")) == ["SEGMENT_MEDIA_INVALID"]


def test_without_ffmpeg_nothing_is_fabricated(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    jobs, refs = fake_jobs()
    monkeypatch.setattr(engine, "ffmpeg_path", lambda: None)
    out = ptl.assemble_timeline(ctx, ptl.plan_timeline(expected(), refs, jobs), workflow_id="W08")
    assert out["status"] == "RENDERER_UNAVAILABLE" and out["assets"] == {} and out["publish"] == "BLOCKED"
