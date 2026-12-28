"""Presenter timeline: completed presenter clips -> one long-form (W08) / Shorts (W09) MP4 (Mission 37 lane A3/I,
2026-12-22, sandbox, pre-T00).

Input: the ordered, gate-validated script chunks of a run (``index``, ``sha256``, ``chars``) and, per chunk, the durable
``video_jobs`` row that rendered it. ``plan_timeline`` is pure and deterministic; it refuses (``TimelineRefused``) with
explicit codes and never "repairs" an input:

* ``SEGMENT_INDEX_INVALID``    the expected chunk list is not exactly 0..n-1
* ``SEGMENT_DUPLICATE``        an index or a job appears twice
* ``SEGMENT_OUT_OF_ORDER``     segments are not in strictly increasing chunk order
* ``SEGMENT_MISSING``          a chunk has no segment (or no job row in this tenant/brand)
* ``SEGMENT_UNEXPECTED``       a segment names a chunk index the script does not have
* ``SEGMENT_HASH_MISMATCH``    the segment's chunk hash differs from the validated chunk, or the job rendered other text
                               (``video_jobs.script_sha256`` must equal the validated chunk hash)
* ``SEGMENT_NOT_COMPLETED``    the job is not COMPLETED (state named in the detail)
* ``SEGMENT_ASSET_MISSING``    the COMPLETED job has no stored clip, or the clip bytes are absent
* ``SEGMENT_ASSET_CORRUPTED``  the stored bytes do not match the clip hash
* ``SEGMENT_PROVIDER_MIXED``   segments come from different providers (a mock placeholder never joins a real clip)
* ``SEGMENT_MEDIA_INVALID``    a clip is not H.264/AAC, has no audio, is empty, or is longer than its billed bound
* ``SEGMENT_RESOLUTION_MISMATCH``  clips differ in resolution or do not match the workflow aspect (W08 16:9, W09 9:16)

``assemble_timeline`` (FFmpeg) normalizes every segment to the common frame/fps, frame-snaps its duration, pads/trims
its audio to exactly the video length (A/V sync per segment), concatenates in chunk order and loudness-normalizes the
joined track with the same single-pass ``loudnorm`` target as the W08 mixer (``render/audio.py``: I=-16, TP=-1.5,
LRA=11). Captions: each segment's stored SRT (provider sidecar or the mock's captions) is shifted by the segment offset
and clamped to its window; a segment without captions gets cues derived from its chunk text (deterministic timing,
named ``derived_from_script``). The output is validated (duration within one frame per segment, resolution, H.264/AAC,
yuv420p, subtitle sync per segment window, measured loudness) BEFORE it is stored; an invalid output is never stored.

Everything stored carries provenance: the MP4 is ``derived_from`` every clip hash; a JSON manifest lists per segment
the job id, provider (video id), chunk hash, clip sha256, caption hash/source, offset and duration. Synthetic whenever a
segment is synthetic (mock). Rights stay UNKNOWN for provider clips => publish BLOCKED; nothing here publishes.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from brain_nexus.media import subtitles

LOUDNORM = "loudnorm=I=-16:TP=-1.5:LRA=11"  # identical to render/audio.py (the W08 mixer)
ASPECT = {"W08": (16, 9), "W09": (9, 16)}
MAX_SEGMENTS = 8
DURATION_SLACK_MS = 1500  # a provider clip may exceed its script bound by at most this much (container rounding)


class TimelineRefused(Exception):
    """Refusal with explicit codes; ``errors`` = ``[{"index", "code", "detail"}]`` (first one names the refusal)."""

    def __init__(self, errors: list[dict[str, Any]]):
        self.errors = errors
        self.code = errors[0]["code"] if errors else "TIMELINE_REFUSED"
        super().__init__("; ".join(f"{e['code']}[{e.get('index')}]: {e.get('detail')}" for e in errors)[:600])


@dataclass(frozen=True)
class ExpectedChunk:
    index: int
    sha256: str
    chars: int
    text: str | None = None  # needed only to derive captions for a segment that has none


@dataclass(frozen=True)
class SegmentRef:
    index: int
    chunk_sha256: str
    job_id: str


@dataclass
class PlannedSegment:
    index: int
    chunk_sha256: str
    chunk_chars: int
    job_id: str
    provider_id: str
    provider_video_id: str | None
    clip_sha256: str
    captions_sha256: str | None
    bound_seconds: int
    synthetic: bool
    text: str | None = None
    probe: dict[str, Any] = field(default_factory=dict)
    data: bytes = b""


def _err(index: int | None, code: str, detail: str) -> dict[str, Any]:
    return {"index": index, "code": code, "detail": detail[:300]}


def plan_timeline(expected: Sequence[ExpectedChunk], segments: Sequence[SegmentRef],
                  jobs: Mapping[str, Mapping[str, Any] | None]) -> list[PlannedSegment]:
    """Pure validation of order, completeness, uniqueness, hashes and job state. ``jobs`` maps job id -> stored row
    (tenant/brand-scoped read; None = not found in this scope)."""
    errs: list[dict[str, Any]] = []
    idx = [c.index for c in expected]
    if not expected or idx != list(range(len(expected))) or len(expected) > MAX_SEGMENTS:
        raise TimelineRefused([_err(None, "SEGMENT_INDEX_INVALID",
                                    f"validated chunks must be indexed 0..n-1 (n <= {MAX_SEGMENTS}); got {idx[:12]}")])
    by_index = {c.index: c for c in expected}
    seen_i: set[int] = set()
    seen_j: set[str] = set()
    last = -1
    for s in segments:
        if s.index in seen_i:
            errs.append(_err(s.index, "SEGMENT_DUPLICATE", "chunk index appears more than once"))
        if s.job_id in seen_j:
            errs.append(_err(s.index, "SEGMENT_DUPLICATE", f"job {s.job_id} is used for more than one segment"))
        if s.index not in by_index:
            errs.append(_err(s.index, "SEGMENT_UNEXPECTED", "the validated script has no chunk with this index"))
        elif s.index <= last and s.index not in seen_i:
            errs.append(_err(s.index, "SEGMENT_OUT_OF_ORDER", f"segment {s.index} follows segment {last}"))
        seen_i.add(s.index)
        seen_j.add(s.job_id)
        last = max(last, s.index)
    for c in expected:
        if c.index not in seen_i:
            errs.append(_err(c.index, "SEGMENT_MISSING", "no presenter segment for this validated chunk"))
    if errs:
        raise TimelineRefused(errs)
    planned: list[PlannedSegment] = []
    for s in segments:
        c = by_index[s.index]
        job = jobs.get(s.job_id)
        if s.chunk_sha256 != c.sha256:
            errs.append(_err(s.index, "SEGMENT_HASH_MISMATCH", "segment chunk hash differs from the validated chunk"))
            continue
        if job is None:
            errs.append(_err(s.index, "SEGMENT_MISSING", f"job {s.job_id} not found in this tenant/brand"))
            continue
        if job.get("script_sha256") != c.sha256 or int(job.get("script_chars") or -1) != c.chars:
            errs.append(_err(s.index, "SEGMENT_HASH_MISMATCH", "the job rendered different text than the validated "
                             "chunk"))
            continue
        if job.get("state") != "COMPLETED":
            errs.append(_err(s.index, "SEGMENT_NOT_COMPLETED", f"job state {job.get('state')}"))
            continue
        if not job.get("asset_sha256"):
            errs.append(_err(s.index, "SEGMENT_ASSET_MISSING", "completed job has no stored clip"))
            continue
        planned.append(PlannedSegment(
            index=s.index, chunk_sha256=c.sha256, chunk_chars=c.chars, job_id=str(job["job_id"]),
            provider_id=str(job["provider_id"]), provider_video_id=job.get("provider_video_id"),
            clip_sha256=str(job["asset_sha256"]), captions_sha256=job.get("captions_sha256"),
            bound_seconds=int(job.get("bound_seconds") or 0), synthetic=bool(job.get("synthetic", True)), text=c.text))
    if errs:
        raise TimelineRefused(errs)
    providers = {p.provider_id for p in planned}
    if len(providers) > 1:
        raise TimelineRefused([_err(None, "SEGMENT_PROVIDER_MIXED", f"segments from {sorted(providers)}")])
    return planned


def _probe_segments(ctx: Any, planned: list[PlannedSegment], workflow_id: str, work: Any) -> tuple[int, int, int]:
    """Load (hash-verified) and probe every clip; returns the common (width, height, fps)."""
    from brain_nexus.media.render.engine import probe
    from brain_nexus.media.store import AssetCorrupted, AssetNotFound

    errs: list[dict[str, Any]] = []
    for p in planned:
        try:
            p.data = ctx.store.get(ctx.tenant_id, ctx.brand_id, p.clip_sha256)
        except AssetNotFound:
            errs.append(_err(p.index, "SEGMENT_ASSET_MISSING", "clip bytes are not in the brand store"))
            continue
        except AssetCorrupted:
            errs.append(_err(p.index, "SEGMENT_ASSET_CORRUPTED", "stored bytes do not match the clip hash"))
            continue
        f = work / f"seg_{p.index:02d}.mp4"
        f.write_bytes(p.data)
        pi = probe(f)
        p.probe = pi.model_dump()
        if pi.video_codec != "h264" or pi.audio_codec != "aac":
            errs.append(_err(p.index, "SEGMENT_MEDIA_INVALID", f"codec {pi.video_codec}/{pi.audio_codec} (need "
                             "h264/aac)"))
        elif not pi.duration_ms or pi.duration_ms <= 0 or not pi.width or not pi.height:
            errs.append(_err(p.index, "SEGMENT_MEDIA_INVALID", "empty or unreadable clip"))
        elif p.bound_seconds and pi.duration_ms > p.bound_seconds * 1000 + DURATION_SLACK_MS:
            errs.append(_err(p.index, "SEGMENT_MEDIA_INVALID", f"duration {pi.duration_ms}ms above the billed bound "
                             f"{p.bound_seconds}s"))
    if errs:
        raise TimelineRefused(errs)
    dims = {(p.probe["width"], p.probe["height"]) for p in planned}
    if len(dims) != 1:
        raise TimelineRefused([_err(None, "SEGMENT_RESOLUTION_MISMATCH", f"clips differ: {sorted(dims)}")])
    w, h = dims.pop()
    aw, ah = ASPECT[workflow_id]
    if abs(w * ah - h * aw) > max(aw, ah) * 2 or w % 2 or h % 2:
        raise TimelineRefused([_err(None, "SEGMENT_RESOLUTION_MISMATCH", f"{w}x{h} is not {aw}:{ah} (even) for "
                                    f"{workflow_id}")])
    fps = max(1, min(60, max(round(p.probe.get("fps") or 25) for p in planned)))
    return w, h, fps


def _segment_cues(ctx: Any, p: PlannedSegment, dur_ms: int) -> tuple[list[subtitles.Cue], str]:
    if p.captions_sha256:
        try:
            raw = ctx.store.get(ctx.tenant_id, ctx.brand_id, p.captions_sha256).decode("utf-8")
            cues, errs = subtitles.parse_subtitles(raw, "srt")
            if cues and not errs:
                return cues, "provider" if not p.synthetic else "mock_captions"
        except Exception:  # noqa: BLE001 - unreadable captions fall back to script-derived cues (named as such)
            pass
    if p.text:
        from brain_nexus.media.render.presenter_video import synthetic_captions

        cues, _ = subtitles.parse_subtitles(synthetic_captions(p.text, dur_ms), "srt")
        return cues, "derived_from_script"
    return [], "none"


def _shift(cues: list[subtitles.Cue], offset: int, dur: int, start_index: int) -> list[subtitles.Cue]:
    out = []
    for c in cues:
        if c.start_ms >= dur:
            continue  # beyond this segment's (frame-snapped) end: never bleeds into the next segment
        end = min(c.end_ms, dur)
        if end <= c.start_ms:
            continue
        out.append(c.model_copy(update={"index": start_index + len(out), "start_ms": c.start_ms + offset,
                                        "end_ms": end + offset}))
    return out


def assemble_timeline(ctx: Any, planned: list[PlannedSegment], *, workflow_id: str = "W08",
                      burn_in: bool = False, run_id: str | None = None, timeout_s: int = 600) -> dict[str, Any]:
    """Public, stable entry point (Mission 38 lane B). Same contract as ``assemble_timeline_local``: raises
    ``TimelineRefused`` for bad inputs and returns the result dict (``status`` RENDERED / FAILED /
    RENDERER_UNAVAILABLE). With ``BN_TEMPORAL_DISPATCH=queue`` the assembly runs on a dedicated media worker as a
    durable ``presenter_timeline`` media job (idempotent per planned input, so a repeat call reuses the committed
    output; ``media.media_jobs.MediaJobUnavailable`` = no worker took it, retryable); otherwise it runs here."""
    from brain_nexus.media.render import remote

    if remote.should_dispatch(ctx):
        return _assemble_remote(ctx, planned, workflow_id=workflow_id, burn_in=burn_in, run_id=run_id)
    return assemble_timeline_local(ctx, planned, workflow_id=workflow_id, burn_in=burn_in, run_id=run_id,
                                   timeout_s=timeout_s)


def planned_to_json(planned: list[PlannedSegment]) -> list[dict[str, Any]]:
    """The planned segments without loaded bytes/probe (what a media worker needs; JSON-safe)."""
    return [{"index": p.index, "chunk_sha256": p.chunk_sha256, "chunk_chars": p.chunk_chars, "job_id": p.job_id,
             "provider_id": p.provider_id, "provider_video_id": p.provider_video_id, "clip_sha256": p.clip_sha256,
             "captions_sha256": p.captions_sha256, "bound_seconds": p.bound_seconds, "synthetic": p.synthetic,
             "text": p.text} for p in planned]


def timeline_job_params(planned: list[PlannedSegment], *, workflow_id: str, burn_in: bool,
                        run_id: str | None) -> dict[str, Any]:
    return {"workflow_id": workflow_id, "run_id": run_id, "burn_in": burn_in,
            "chunks": [{"index": p.index, "sha256": p.chunk_sha256, "chars": p.chunk_chars} for p in planned],
            "segments": [{"index": p.index, "chunk_sha256": p.chunk_sha256, "job_id": p.job_id,
                          "clip_sha256": p.clip_sha256} for p in planned]}


def _assemble_remote(ctx: Any, planned: list[PlannedSegment], *, workflow_id: str, burn_in: bool,
                     run_id: str | None) -> dict[str, Any]:
    from brain_nexus.media.render import remote

    if workflow_id not in ASPECT:
        raise TimelineRefused([_err(None, "SEGMENT_INDEX_INVALID", f"workflow {workflow_id} has no presenter "
                                    "timeline")])
    shas = [s for p in planned for s in (p.clip_sha256, p.captions_sha256) if s]
    try:
        res = remote.run_job(ctx, "presenter_timeline", timeline_job_params(planned, workflow_id=workflow_id,
                                                                            burn_in=burn_in, run_id=run_id),
                             internal={"planned": planned_to_json(planned)}, input_shas=shas)
    except remote.MediaJobFailed as e:
        if e.code == "TIMELINE_REFUSED":
            det = e.details[0] if isinstance(e.details, list) and e.details else (e.details or {})
            raise TimelineRefused(list(det.get("errors") or [_err(None, "TIMELINE_REFUSED", e.detail)])) from None
        status = "RENDERER_UNAVAILABLE" if e.code == "RENDERER_UNAVAILABLE" else "FAILED"
        return {"workflow_id": workflow_id, "run_id": run_id, "segments": [], "assets": {}, "publish": "BLOCKED",
                "approval_effect": "NONE", "synthetic": True, "status": status,
                "reason": f"media job {e.job_id} {e.code}: {e.detail}"[:400]}
    out = dict(res["timeline"])
    out["checks"] = {**(out.get("checks") or {}), "media_job": res["_media_job"]}  # typed result: under checks
    return out


def assemble_timeline_local(ctx: Any, planned: list[PlannedSegment], *, workflow_id: str = "W08",
                            burn_in: bool = False, run_id: str | None = None, timeout_s: int = 600) -> dict[str, Any]:
    """FFmpeg assembly + validation + storage. Raises ``TimelineRefused`` for bad inputs; returns a result dict with
    ``status`` RENDERED / FAILED / RENDERER_UNAVAILABLE (nothing stored unless RENDERED)."""
    from brain_nexus.media.loudness import measure_bytes
    from brain_nexus.media.render import engine
    from brain_nexus.media.render.engine import RenderError, RendererUnavailable
    from brain_nexus.media.render.ffmpeg_caps import encoder_args
    from brain_nexus.media.render.pipelines import _store
    from brain_nexus.media.render.production import subtitle_sync_report

    base = {"workflow_id": workflow_id, "run_id": run_id, "segments": [], "assets": {}, "publish": "BLOCKED",
            "approval_effect": "NONE", "synthetic": any(p.synthetic for p in planned) or not planned}
    if workflow_id not in ASPECT:
        raise TimelineRefused([_err(None, "SEGMENT_INDEX_INVALID", f"workflow {workflow_id} has no presenter "
                                    "timeline")])
    if engine.ffmpeg_path() is None:
        return {**base, "status": "RENDERER_UNAVAILABLE", "reason": "RENDERER_UNAVAILABLE: FFmpeg is not installed"}
    work = ctx.scratch("presenter-timeline")
    try:
        w, h, fps = _probe_segments(ctx, planned, workflow_id, work)
        parts, labels, offset, cues, windows, segs = [], [], 0, [], [], []
        for k, p in enumerate(planned):
            n_frames = max(1, round(int(p.probe["duration_ms"]) * fps / 1000))
            dur_ms = round(n_frames * 1000 / fps)
            dur_s = f"{n_frames / fps:.6f}"
            parts.append(f"[{k}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,"
                         f"setsar=1,fps={fps},trim=end_frame={n_frames},setpts=PTS-STARTPTS,format=yuv420p[v{k}]")
            parts.append(f"[{k}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,apad,"
                         f"atrim=0:{dur_s},asetpts=PTS-STARTPTS[a{k}]")
            labels.append(f"[v{k}][a{k}]")
            seg_cues, src = _segment_cues(ctx, p, dur_ms)
            shifted = _shift(seg_cues, offset, dur_ms, len(cues) + 1)
            cues += shifted
            windows.append((offset, offset + dur_ms))
            segs.append({"index": p.index, "job_id": p.job_id, "provider_id": p.provider_id,
                         "provider_video_id": p.provider_video_id, "chunk_sha256": p.chunk_sha256,
                         "chunk_chars": p.chunk_chars, "clip_sha256": p.clip_sha256,
                         "captions_sha256": p.captions_sha256, "caption_source": src, "cues": len(shifted),
                         "offset_ms": offset, "duration_ms": dur_ms, "clip_duration_ms": p.probe["duration_ms"],
                         "width": p.probe["width"], "height": p.probe["height"], "fps": p.probe.get("fps"),
                         "synthetic": p.synthetic})
            offset += dur_ms
        total = offset
        parts.append(f"{''.join(labels)}concat=n={len(planned)}:v=1:a=1[vc][ac]")
        parts.append(f"[ac]{LOUDNORM},aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[an]")
        srt = subtitles.render_srt(cues) if cues else ""
        last = "vc"
        burned = bool(srt and burn_in and engine.capabilities().subtitle_burn_in)
        if burned:
            from brain_nexus.media.render.engine import FONT_NAME, write_font_dir

            (work / "subs.srt").write_text(srt, encoding="utf-8")
            write_font_dir(work / "fonts")
            size = max(6, round(max(16, h // 24) * 288 / h))
            style = (f"FontName={FONT_NAME},FontSize={size},PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
                     f"BorderStyle=3,Outline=1,Shadow=0,Alignment=2,MarginV={round((h // 12) * 288 / h)}")
            parts.append(f"[vc]subtitles=subs.srt:fontsdir=fonts:force_style='{style}'[vs]")
            last = "vs"
        enc = engine.h264_encoder()
        args = ["-y"]
        for p in planned:
            args += ["-i", f"seg_{p.index:02d}.mp4"]
        args += ["-filter_complex", ";".join(parts), "-map", f"[{last}]", "-map", "[an]",
                 *encoder_args(enc, width=w, height=h, fps=fps, still=False), "-pix_fmt", "yuv420p", "-r", str(fps),
                 "-g", str(fps * 2), "-threads", "4", "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
                 "-t", f"{total / 1000:.3f}", "-movflags", "+faststart", "-map_metadata", "-1", "-map_chapters", "-1",
                 "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact", "timeline.mp4"]
        engine.run_ffmpeg(args, cwd=work, timeout_s=timeout_s)
        out = work / "timeline.mp4"
        if not out.is_file() or out.stat().st_size == 0:
            raise RenderError("ffmpeg produced no output")
        pi = engine.probe(out)
        mp4 = out.read_bytes()
    except RendererUnavailable as e:
        return {**base, "status": "RENDERER_UNAVAILABLE", "reason": f"RENDERER_UNAVAILABLE: {e}"[:300]}
    except RenderError as e:
        return {**base, "status": "FAILED", "reason": f"RENDER_FAILED: {e}"[:400]}
    finally:
        ctx.cleanup()
    tol = max(120, round(1000 / fps) * len(planned) + 40)
    sync = subtitle_sync_report(cues, media_duration_ms=pi.duration_ms or total, windows=windows) if cues else None
    loud = measure_bytes(mp4, ".mp4")
    checks = {"duration_ms": pi.duration_ms, "expected_duration_ms": total, "duration_tolerance_ms": tol,
              "duration_ok": pi.duration_ms is not None and abs(pi.duration_ms - total) <= tol,
              "resolution_ok": (pi.width, pi.height) == (w, h), "codec_ok": pi.video_codec == "h264" and
              pi.audio_codec == "aac" and pi.pix_fmt == "yuv420p", "frame": [w, h], "fps": fps,
              "segments_complete": len(planned), "subtitle_sync": sync,
              "subtitles_in_sync": True if sync is None else bool(sync["in_sync"]), "burned_in_subtitles": burned,
              "loudness": None if loud is None else loud.model_dump(mode="json"), "loudnorm": LOUDNORM,
              "probe": pi.model_dump()}
    failed = [k for k in ("duration_ok", "resolution_ok", "codec_ok", "subtitles_in_sync") if not checks[k]]
    if failed:
        return {**base, "segments": segs, "checks": checks, "status": "FAILED",
                "reason": f"TIMELINE_OUTPUT_INVALID: {', '.join(failed)} (nothing stored)"}
    synthetic = base["synthetic"]
    prov = (planned[0].provider_id, None)
    label = f"{workflow_id} presenter timeline {len(planned)} segment(s) {w}x{h}@{fps}"
    vid = _store(ctx, "presenter_timeline", mp4, synthetic=synthetic, derived_from=tuple(p.clip_sha256 for p in planned),
                 label=label + (" (SYNTHETIC mock placeholders)" if synthetic else ""), provider=prov,
                 extra={"pix_fmt": pi.pix_fmt, "fps": pi.fps})
    assets = {"video": vid.model_dump(mode="json")}
    if srt:
        assets["srt"] = _store(ctx, "presenter_timeline_srt", srt.encode("utf-8"), synthetic=synthetic,
                               text_kind="srt", derived_from=(vid.asset_sha256,),
                               label="presenter timeline captions (SRT)").model_dump(mode="json")
        assets["vtt"] = _store(ctx, "presenter_timeline_vtt", subtitles.render_vtt(cues, language="en").encode("utf-8"),
                               synthetic=synthetic, text_kind="vtt", derived_from=(vid.asset_sha256,),
                               label="presenter timeline captions (WebVTT)").model_dump(mode="json")
    manifest = {"schema": "bn.presenter_timeline.v1", "workflow_id": workflow_id, "run_id": run_id,
                "video_sha256": vid.asset_sha256, "segments": segs, "duration_ms": pi.duration_ms,
                "frame": [w, h], "fps": fps, "loudnorm": LOUDNORM, "synthetic": synthetic, "publish": "BLOCKED",
                "segments_sha256": hashlib.sha256(json.dumps([[s["index"], s["chunk_sha256"], s["clip_sha256"]]
                                                              for s in segs]).encode()).hexdigest()}
    assets["manifest"] = _store(ctx, "presenter_timeline_manifest",
                                json.dumps(manifest, sort_keys=True, indent=1).encode("utf-8"), synthetic=synthetic,
                                text_kind="json", derived_from=(vid.asset_sha256,),
                                label="presenter timeline provenance manifest").model_dump(mode="json")
    return {**base, "segments": segs, "checks": checks, "assets": assets, "status": "RENDERED",
            "reason": "assembled locally from completed presenter clips in validated chunk order"
                      + ("; SYNTHETIC mock placeholders (no avatar, no AI video)" if synthetic else
                         "; provider clips: rights UNKNOWN => publish BLOCKED"),
            "video_sha256": vid.asset_sha256, "manifest_sha256": assets["manifest"]["asset_sha256"],
            "segments_sha256": manifest["segments_sha256"]}


__all__ = ["ASPECT", "LOUDNORM", "ExpectedChunk", "PlannedSegment", "SegmentRef", "TimelineRefused",
           "assemble_timeline", "assemble_timeline_local", "plan_timeline", "planned_to_json", "timeline_job_params"]
