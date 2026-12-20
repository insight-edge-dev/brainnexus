"""Audio: deterministic SYNTHETIC beds (pure Python) and assembly of provided audio with FFmpeg (Batch 7 lane C).

* ``synthetic_bed`` writes a 16-bit PCM WAV: a low sine tone bed (with fades) or silence. It is computed with integer
  arithmetic from its parameters, so the same call gives the same bytes. It is labelled SYNTHETIC everywhere: it is
  never a provider voice, a human voice, or licensed music.
* ``assemble`` mixes a voice track and a music/bed track with FFmpeg: music is ducked under the voice
  (``sidechaincompress``), the mix is loudness-normalized (``loudnorm``, single pass) and trimmed/padded to the target
  duration. A non-synthetic input must carry a CLEARED provenance (licence evidence); anything else is refused
  (``RIGHTS_NOT_CLEARED``), never mixed.
"""

from __future__ import annotations

import math
import struct
import sys
from array import array
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.media.render.engine import RenderError, run_ffmpeg
from brain_nexus.media.rights import Provenance, rights_decision

SAMPLE_RATE = 48_000
SYNTHETIC_AUDIO_LABEL = "SYNTHETIC audio bed (locally generated tone/silence; not a voice, not licensed music)"


class AudioBedSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["tone", "silence"] = "tone"
    duration_ms: int = Field(ge=100, le=1_800_000)
    frequency_hz: int = Field(default=220, ge=40, le=2000)
    level_dbfs: float = Field(default=-20.0, ge=-60.0, le=-6.0)
    fade_ms: int = Field(default=250, ge=0, le=5000)
    sample_rate: int = Field(default=SAMPLE_RATE, ge=8000, le=96_000)
    channels: Literal[1, 2] = 2


def synthetic_bed(spec: AudioBedSpec) -> bytes:
    n = spec.duration_ms * spec.sample_rate // 1000
    amp = int(32767 * 10 ** (spec.level_dbfs / 20))
    fade = spec.fade_ms * spec.sample_rate // 1000
    step = 2 * math.pi * spec.frequency_hz / spec.sample_rate
    if spec.kind == "silence":
        mono = array("h", bytes(2 * n))
    else:
        mono = array("h", (int(round(amp * (min(1.0, i / fade, (n - 1 - i) / fade) if fade else 1.0)
                                     * math.sin(step * i))) for i in range(n)))
    if spec.channels == 2:
        st = array("h", bytes(4 * n))
        st[0::2] = mono
        st[1::2] = mono
        mono = st
    if sys.byteorder != "little":
        mono.byteswap()
    data = mono.tobytes()
    ba = spec.channels * 2
    hdr = (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE" + b"fmt "
           + struct.pack("<IHHIIHH", 16, 1, spec.channels, spec.sample_rate, spec.sample_rate * ba, ba, 16)
           + b"data" + struct.pack("<I", len(data)))
    return hdr + data


def bed_provenance(spec: AudioBedSpec) -> Provenance:
    return Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True,
                      recorded_by=f"render.audio.synthetic_bed:{spec.kind}:{spec.frequency_hz}Hz:{spec.duration_ms}ms")


class AudioInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    path: Path
    provenance: Provenance
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class AssembleResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    path: Path
    synthetic: bool
    ducked: bool
    normalized: bool
    derived_from: tuple[str, ...]


class RightsNotCleared(ValueError):
    code = "RIGHTS_NOT_CLEARED"


def _check_rights(a: AudioInput, as_of: str, use: str) -> None:
    if a.provenance.synthetic:
        return
    d = rights_decision(a.sha256, a.provenance, use=use, as_of=as_of)
    if not d.publishable:
        raise RightsNotCleared(f"audio {a.sha256[:12]} is not rights-cleared: {'; '.join(d.reasons)}")


def assemble(*, out: Path, duration_ms: int, voice: AudioInput | None = None, music: AudioInput | None = None,
             as_of: str, use: str = "youtube", duck: bool = True, normalize: bool = True,
             music_gain_db: float = -6.0, allow_uncleared_provider_voice: bool = False) -> AssembleResult:
    """Mix voice and music to a stereo 48 kHz WAV of exactly ``duration_ms``. At least one input is required.

    Batch 9 lane 4: ``allow_uncleared_provider_voice`` lets a *provider-generated* voice whose rights are still UNKNOWN
    be mixed into an internal preview. Every output derived from it stays licence UNKNOWN => publish BLOCKED; music and
    every other source still need CLEARED rights (or are synthetic)."""
    if voice is None and music is None:
        raise RenderError("assemble needs a voice or a music input")
    for a in (voice, music):
        if a is not None:
            if not (allow_uncleared_provider_voice and a is voice and a.provenance.source == "provider_generated"
                    and a.provenance.license_status in ("UNKNOWN", "PENDING")):
                _check_rights(a, as_of, use)
            if a.path.parent != out.parent:
                raise RenderError("audio inputs must be staged in the output working directory")
    dur = f"{duration_ms / 1000:.3f}"
    args: list[str] = ["-y"]
    for a in (voice, music):
        if a is not None:
            args += ["-i", a.path.name]
    norm = ",loudnorm=I=-16:TP=-1.5:LRA=11" if normalize else ""
    tail = f"aresample={SAMPLE_RATE},apad,atrim=0:{dur},aformat=sample_fmts=s16:channel_layouts=stereo"
    if voice is not None and music is not None:
        m = f"[1:a]aformat=channel_layouts=stereo,volume={music_gain_db}dB[m]"
        v = "[0:a]aformat=channel_layouts=stereo,asplit=2[v1][v2]"
        if duck:
            fg = (f"{v};{m};[m][v1]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=300[d];"
                  f"[v2][d]amix=inputs=2:duration=longest:normalize=0{norm},{tail}[out]")
        else:
            fg = f"{v};{m};[v2][m]amix=inputs=2:duration=longest:normalize=0{norm},{tail}[out]"
    else:
        fg = f"[0:a]aformat=channel_layouts=stereo{norm},{tail}[out]"
    args += ["-filter_complex", fg, "-map", "[out]", "-c:a", "pcm_s16le", "-map_metadata", "-1",
             "-fflags", "+bitexact", "-flags:a", "+bitexact", out.name]
    run_ffmpeg(args, cwd=out.parent)
    srcs = tuple(a.sha256 for a in (voice, music) if a is not None)
    return AssembleResult(path=out, synthetic=any(a.provenance.synthetic for a in (voice, music) if a is not None),
                          ducked=duck and voice is not None and music is not None, normalized=normalize,
                          derived_from=srcs)


__all__ = ["AssembleResult", "AudioBedSpec", "AudioInput", "RightsNotCleared", "SAMPLE_RATE",
           "SYNTHETIC_AUDIO_LABEL", "assemble", "bed_provenance", "synthetic_bed"]
