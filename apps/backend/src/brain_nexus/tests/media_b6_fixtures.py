"""Synthetic media fixtures for the Batch 6 lane D tests, built in memory with the standard library.

``mp4_bytes`` writes a minimal ISO-BMFF structure (ftyp + moov[mvhd, trak(tkhd, mdia(hdlr, minf(stbl(stsd))))])
with no media samples: enough for header inspection, not a playable video. ``wav_bytes`` writes PCM 16-bit audio.
"""

from __future__ import annotations

import io
import math
import struct
import wave


def _box(typ: bytes, body: bytes) -> bytes:
    return struct.pack(">I", 8 + len(body)) + typ + body


def _full(typ: bytes, body: bytes, version: int = 0) -> bytes:
    return _box(typ, bytes([version, 0, 0, 0]) + body)


def _trak(handler: bytes, fourcc: bytes, w: int = 0, h: int = 0) -> bytes:
    tkhd = _full(b"tkhd", b"\x00" * 72 + struct.pack(">II", w << 16, h << 16))  # v0: 4+72 -> width at +76
    hdlr = _full(b"hdlr", b"\x00" * 4 + handler + b"\x00" * 12 + b"\x00")
    entry = struct.pack(">I", 16) + fourcc + b"\x00" * 8
    stsd = _full(b"stsd", struct.pack(">I", 1) + entry)
    return _box(b"trak", tkhd + _box(b"mdia", hdlr + _box(b"minf", _box(b"stbl", stsd))))


def mp4_bytes(width: int, height: int, duration_ms: int, vcodec: bytes = b"avc1", acodec: bytes | None = b"mp4a",
              timescale: int = 1000) -> bytes:
    ftyp = _box(b"ftyp", b"isom" + struct.pack(">I", 512) + b"isomiso2avc1mp41")
    mvhd = _full(b"mvhd", struct.pack(">IIII", 0, 0, timescale, duration_ms * timescale // 1000) + b"\x00" * 80)
    traks = _trak(b"vide", vcodec, width, height) + (_trak(b"soun", acodec) if acodec else b"")
    return ftyp + _box(b"moov", mvhd + traks)


def wav_bytes(seconds: float = 1.0, rate: int = 48000, amplitude: float = 0.3, freq: float = 440.0) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        n = int(seconds * rate)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1.0, min(1.0, amplitude * math.sin(2 * math.pi * freq * i
                                                                                              / rate))) * 32767))
                               for i in range(n)))
    return buf.getvalue()
