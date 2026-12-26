"""Final media validation of a production (Mission 39 lane F; sandbox, pre-T00).

Measured, never assumed: the encoded file is probed with FFmpeg (resolution, fps, codecs, pixel format, duration),
fully decoded (every frame), its loudness measured (EBU R128), its subtitles checked against the measured duration and
the scene windows, and the thumbnail checked against the PROPOSED cover rules (``media.validation.youtube_rules``).

Thresholds (``THRESHOLDS``): frame exact; fps within 0.01; duration within one frame + 40 ms container slack of the
storyboard; duration inside the format bounds; codec h264/aac, pix_fmt yuv420p; loudness within the mixer target
(-16 LUFS +/- 3 LU, true peak <= -1 dBTP: SANDBOX assumption PENDING_OWNER -> outside = FLAGGED, not FAIL); subtitles in
sync (no overlap, nothing after the media end, every cue inside its scene window +/- 50 ms). The verdict is ``FAIL`` on
any hard violation, ``PASS_WITH_FLAGS`` when only PENDING_OWNER targets deviate, else ``PASS``. A PASS has no approval
effect: publication still needs rights clearance and a human approval.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from brain_nexus.media.render import engine

THRESHOLDS: dict[str, Any] = {
    "fps_tolerance": 0.01, "duration_slack_ms": 40, "codecs": {"video": "h264", "audio": "aac"},
    "pix_fmt": "yuv420p", "loudness": {"target_lufs": -16.0, "tolerance_lu": 3.0, "max_true_peak_dbtp": -1.0,
                                       "status": "SANDBOX_ASSUMPTION_PENDING_OWNER"},
    "subtitle_sync_tolerance_ms": 50, "thumbnail_max_bytes": 2_000_000,
}


def _decode_ok(path: Path) -> tuple[bool, str | None]:
    try:
        engine.run_ffmpeg(["-v", "error", "-i", path.name, "-f", "null", "-"], cwd=path.parent, timeout_s=600)
        return True, None
    except engine.RenderError as e:
        if "cancelled" in str(e):
            raise
        return False, str(e)[:300]


def validate_video(path: Path, *, frame: tuple[int, int], fps: int, expected_ms: int, min_ms: int | None,
                   max_ms: int | None, srt: str | None, windows: list[tuple[int, int]] | None) -> dict[str, Any]:
    from brain_nexus.media import subtitles
    from brain_nexus.media.loudness import measure_bytes
    from brain_nexus.media.render.production import subtitle_sync_report

    hard: list[str] = []
    flags: list[str] = []
    pi = engine.probe(path)
    if (pi.width, pi.height) != tuple(frame):
        hard.append(f"frame {pi.width}x{pi.height} != {frame[0]}x{frame[1]}")
    if pi.fps is None or abs(pi.fps - fps) > THRESHOLDS["fps_tolerance"]:
        hard.append(f"fps {pi.fps} != {fps}")
    if pi.video_codec != "h264" or pi.audio_codec != "aac":
        hard.append(f"codecs {pi.video_codec}/{pi.audio_codec} != h264/aac")
    if pi.pix_fmt != "yuv420p":
        hard.append(f"pix_fmt {pi.pix_fmt} != yuv420p")
    slack = int(1000 / fps) + THRESHOLDS["duration_slack_ms"]
    if pi.duration_ms is None:
        hard.append("duration not readable")
    else:
        if abs(pi.duration_ms - expected_ms) > slack:
            hard.append(f"duration {pi.duration_ms} ms differs from the storyboard {expected_ms} ms by > {slack} ms")
        if min_ms is not None and pi.duration_ms + slack < min_ms:
            hard.append(f"duration {pi.duration_ms} ms below the format minimum {min_ms} ms")
        if max_ms is not None and pi.duration_ms > max_ms + slack:
            hard.append(f"duration {pi.duration_ms} ms above the format maximum {max_ms} ms")
    ok, err = _decode_ok(path)
    if not ok:
        hard.append(f"decode failed: {err}")
    loud = measure_bytes(path.read_bytes(), ".mp4")
    loud_d = None if loud is None else loud.model_dump(mode="json")
    if loud is None:
        flags.append("loudness not measurable")
    elif loud.within_target is False:
        flags.append("loudness outside the PENDING_OWNER target: " + "; ".join(loud.findings))
    sync = None
    if srt:
        cues, errs = subtitles.parse_subtitles(srt, "srt")
        if errs:
            hard.append("subtitles unparsable: " + "; ".join(errs[:3]))
        sync = subtitle_sync_report(cues, media_duration_ms=pi.duration_ms or expected_ms, windows=windows,
                                    tolerance_ms=THRESHOLDS["subtitle_sync_tolerance_ms"])
        if not sync["in_sync"]:
            hard.append("subtitles out of sync: " + "; ".join(sync["errors"][:3]))
        if sync["readability_warnings"]:
            flags.append(f"{len(sync['readability_warnings'])} caption readability warning(s) (human review)")
    verdict = "FAIL" if hard else ("PASS_WITH_FLAGS" if flags else "PASS")
    return {"kind": "video", "verdict": verdict, "violations": hard, "flags": flags, "probe": pi.model_dump(),
            "decoded": ok, "loudness": loud_d, "subtitle_sync": sync, "thresholds": THRESHOLDS,
            "approval_effect": "NONE"}


def validate_image(data: bytes, *, frame: tuple[int, int], max_bytes: int | None = None,
                   mimes: tuple[str, ...] = ("image/png", "image/jpeg")) -> dict[str, Any]:
    from brain_nexus.media.inspect import inspect_bytes

    hard: list[str] = []
    info = inspect_bytes(data)
    if info.mime_type not in mimes:
        hard.append(f"mime {info.mime_type} not in {list(mimes)}")
    if (info.width, info.height) != tuple(frame):
        hard.append(f"frame {info.width}x{info.height} != {frame[0]}x{frame[1]}")
    if max_bytes is not None and len(data) > max_bytes:
        hard.append(f"{len(data)} bytes above {max_bytes}")
    try:
        from PIL import Image

        Image.open(io.BytesIO(data)).verify()
    except Exception as e:  # noqa: BLE001 - any decoder error is a defect
        hard.append(f"image does not decode: {type(e).__name__}")
    hard += list(info.problems)
    return {"kind": "image", "verdict": "FAIL" if hard else "PASS", "violations": hard, "flags": [],
            "mime_type": info.mime_type, "width": info.width, "height": info.height, "bytes": len(data),
            "approval_effect": "NONE"}


def validate_thumbnail(data: bytes, fmt: str) -> dict[str, Any]:
    """Thumbnail / cover against the PROPOSED YouTube cover rules (frame, aspect, mime, <= 2 MB)."""
    from brain_nexus.media.inspect import inspect_bytes
    from brain_nexus.media.validation import validate_media, youtube_rules

    rules = youtube_rules("long_video" if fmt == "long_video" else "short_video", "cover")
    rep = validate_media(inspect_bytes(data), rules).model_dump(mode="json")
    base = validate_image(data, frame=(int(rules.width or 0), int(rules.height or 0)),
                          max_bytes=rules.max_bytes, mimes=rules.mime_allowlist)
    verdict = "FAIL" if (rep["verdict"] == "FAIL" or base["verdict"] == "FAIL") else "PASS"
    return {**base, "verdict": verdict, "rules": rep, "rules_status": rules.status}


__all__ = ["THRESHOLDS", "validate_image", "validate_thumbnail", "validate_video"]
