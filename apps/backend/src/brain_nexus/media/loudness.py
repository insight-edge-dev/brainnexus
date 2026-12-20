"""EBU R128 loudness measurement of a rendered / stored audio or video file (final mission fm-4-media, sandbox).

FFmpeg's ``ebur128`` filter (peak=true) is run on the real file; the summary (integrated loudness, loudness range,
true peak) is parsed into a typed ``LoudnessRecord``. Without FFmpeg the measurement is ``None`` (never a guessed
value). The target below is the mixer's own ``loudnorm`` target (``render/audio.py``: I=-16, TP=-1.5); it is a SANDBOX
assumption pending the owner's per-platform loudness policy, so a deviation is reported, never a hard failure.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

TARGET_LUFS = -16.0
TARGET_TOLERANCE_LU = 3.0
MAX_TRUE_PEAK_DBTP = -1.0
_I = re.compile(r"Integrated loudness:\s*\n\s*I:\s*(-?[\d.]+|-inf) LUFS")
_LRA = re.compile(r"Loudness range:\s*\n\s*LRA:\s*(-?[\d.]+) LU")
_TP = re.compile(r"True peak:\s*\n\s*Peak:\s*(-?[\d.]+|-inf) dBFS")


class LoudnessRecord(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    integrated_lufs: float | None
    loudness_range_lu: float | None
    true_peak_dbtp: float | None
    target_lufs: float = TARGET_LUFS
    target_tolerance_lu: float = TARGET_TOLERANCE_LU
    max_true_peak_dbtp: float = MAX_TRUE_PEAK_DBTP
    within_target: bool | None  # None: silent / not measurable
    findings: tuple[str, ...] = ()
    target_status: Literal["SANDBOX_ASSUMPTION_PENDING_OWNER"] = "SANDBOX_ASSUMPTION_PENDING_OWNER"
    measured_by: Literal["ffmpeg ebur128 (peak=true)"] = "ffmpeg ebur128 (peak=true)"


def _num(m: re.Match[str] | None) -> float | None:
    if m is None or m.group(1) == "-inf":
        return None
    return float(m.group(1))


def parse_ebur128(stderr: str) -> LoudnessRecord:
    tail = stderr[stderr.rfind("Summary:"):] if "Summary:" in stderr else stderr
    i, lra, tp = _num(_I.search(tail)), _num(_LRA.search(tail)), _num(_TP.search(tail))
    findings = []
    if i is None:
        findings.append("integrated loudness not measurable (silent or too short)")
    elif abs(i - TARGET_LUFS) > TARGET_TOLERANCE_LU:
        findings.append(f"integrated loudness {i} LUFS outside {TARGET_LUFS}±{TARGET_TOLERANCE_LU} LU")
    if tp is not None and tp > MAX_TRUE_PEAK_DBTP:
        findings.append(f"true peak {tp} dBTP above {MAX_TRUE_PEAK_DBTP}")
    return LoudnessRecord(integrated_lufs=i, loudness_range_lu=lra, true_peak_dbtp=tp,
                          within_target=None if i is None else not findings, findings=tuple(findings))


def measure_bytes(data: bytes, suffix: str = ".wav") -> LoudnessRecord | None:
    """Measure a file's loudness with FFmpeg; ``None`` when FFmpeg is unavailable or the file has no audio."""
    from brain_nexus.media.render.engine import RenderError, RendererUnavailable, ffmpeg_path, run_ffmpeg

    if ffmpeg_path() is None:
        return None
    with tempfile.TemporaryDirectory(prefix="bn-loud-") as d:
        p = Path(d) / f"in{suffix}"
        p.write_bytes(data)
        try:
            err = run_ffmpeg(["-loglevel", "info", "-i", p.name, "-vn", "-af", "ebur128=peak=true", "-f", "null",
                              "-"], cwd=Path(d), timeout_s=120)
        except (RenderError, RendererUnavailable):
            return None
    if "Summary:" not in err:
        return None
    return parse_ebur128(err)


__all__ = ["LoudnessRecord", "MAX_TRUE_PEAK_DBTP", "TARGET_LUFS", "measure_bytes", "parse_ebur128"]
