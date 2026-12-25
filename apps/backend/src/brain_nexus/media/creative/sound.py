"""Voice and music of a finished video (Mission 44, operator OP-11, beyond RC4; sandbox, pre-T00).

* ``level_voice``: every recording is brought to one speaking level before the mix (clips come from different voices and
  providers), the silence around a narration is cut, and peaks are limited before they can clip;
* ``music_bed``: a soft own-generated bed (slow chords). It is never provider content: licence SYNTHETIC, labelled as an
  own-generated bed, and it steps back under the voice (side-chain ducking in ``render.audio.assemble``).
"""

from __future__ import annotations

import math
import wave
from array import array
from functools import lru_cache
from pathlib import Path

from brain_nexus.media.creative import speech as SP

SPEECH_DB = -20.0  # RMS of the spoken parts before the final loudness normalisation
PAD_MS = 60  # kept around the first and last word
BED_GAIN_DB = -17.0  # under a voice, before ducking
BED_LABEL = "own-generated music bed (soft chords, licence SYNTHETIC; no provider, no third-party music)"
SR = 24_000


def speech_db(wav: Path) -> float | None:
    """RMS level (dBFS) of the parts in which somebody speaks."""
    lv, _ = SP.levels(wav)
    if not lv:
        return None
    top = sorted(lv)[int(len(lv) * 0.95)]
    said = [x for x in lv if x > top * 0.12]
    rms = math.sqrt(sum(x * x for x in said) / max(1, len(said)))
    return None if rms < 1e-4 else 20 * math.log10(rms)


def level_voice(src: Path, work: Path, name: str, *, trim: bool) -> tuple[Path, int, SP.Heard]:
    """``(48 kHz stereo WAV at the speaking level, ms cut from the start, what is heard in the result)``. ``trim``:
    a narration loses the silence around it; a presenter clip keeps its own timing (lips)."""
    from brain_nexus.media.render import engine

    raw = work / f"{name}_raw.wav"
    engine.run_ffmpeg(["-y", "-i", src.name, "-vn", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", "-map_metadata",
                       "-1", raw.name], cwd=work)
    heard = SP.listen(raw)
    db = speech_db(raw)
    gain = 0.0 if db is None else max(-18.0, min(24.0, SPEECH_DB - db))
    cut = max(0, heard.start_ms - PAD_MS) if trim and not heard.silent else 0
    end = heard.end_ms + PAD_MS if trim and not heard.silent else None
    af = [f"atrim={cut / 1000:.3f}" + (f":{end / 1000:.3f}" if end else ""), "asetpts=PTS-STARTPTS",
          f"volume={gain:.2f}dB", "alimiter=limit=0.84:attack=3:release=60:level=false"]
    out = work / f"{name}.wav"
    engine.run_ffmpeg(["-y", "-i", raw.name, "-af", ",".join(af), "-c:a", "pcm_s16le", "-ar", "48000", "-map_metadata",
                       "-1", "-fflags", "+bitexact", "-flags:a", "+bitexact", out.name], cwd=work)
    raw.unlink(missing_ok=True)
    return out, cut, SP.listen(out)


# four slow chords in A minor / C major: (bass, three upper notes)
CHORDS = ((110.0, 261.63, 329.63, 440.0), (87.31, 261.63, 349.23, 440.0), (130.81, 261.63, 329.63, 392.0),
          (98.0, 246.94, 293.66, 392.0))
BAR_S = 4.0


@lru_cache(maxsize=1)
def _loop() -> bytes:
    """One 16 s round of the bed, mono 16 bit: soft struck notes over a held chord; it closes on itself."""
    n = int(SR * BAR_S)
    total = n * len(CHORDS)
    buf = [0.0] * total

    def tone(at: int, hz: float, amp: float, decay: float, length: int, attack: float) -> None:
        w1, w2 = 2 * math.pi * hz / SR, 4 * math.pi * hz / SR
        a = int(attack * SR)
        for i in range(length):
            t = i / SR
            env = min(1.0, i / a) * math.exp(-t / decay) * min(1.0, (length - i) / (0.2 * SR))
            buf[(at + i) % total] += amp * env * (math.sin(w1 * i) + 0.22 * math.sin(w2 * i))
    for k, (bass, *upper) in enumerate(CHORDS):
        st = k * n
        tone(st, bass, 0.2, 6.0, n + SR // 2, 0.25)
        for j, hz in enumerate(upper):
            tone(st + int(j * 0.5 * SR), hz, 0.12, 1.9, int(2.6 * SR), 0.02)
            tone(st + int((2 + j * 0.5) * SR), hz if j != 1 else hz * 2, 0.07, 1.4, int(2.0 * SR), 0.02)
    top = max(abs(v) for v in buf)
    return array("h", (int(v / top * 0.5 * 32767) for v in buf)).tobytes()


def music_bed(duration_ms: int, work: Path) -> Path:
    from brain_nexus.media.render import engine

    with wave.open(str(work / "bed_loop.wav"), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(_loop())
    d = duration_ms / 1000
    engine.run_ffmpeg(["-y", "-stream_loop", "-1", "-i", "bed_loop.wav", "-t", f"{d:.3f}", "-af",
                       f"lowpass=f=3200,afade=t=in:d=0.8,afade=t=out:st={max(0.0, d - 2):.3f}:d=2,"
                       "aformat=channel_layouts=stereo", "-ar", "48000", "-c:a", "pcm_s16le", "-map_metadata", "-1",
                       "-fflags", "+bitexact", "-flags:a", "+bitexact", "music_bed.wav"], cwd=work)
    (work / "bed_loop.wav").unlink(missing_ok=True)
    return work / "music_bed.wav"


__all__ = ["BED_GAIN_DB", "BED_LABEL", "PAD_MS", "level_voice", "music_bed", "speech_db"]
