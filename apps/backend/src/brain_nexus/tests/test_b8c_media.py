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
