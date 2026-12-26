"""Local media inspection with the Python standard library only (Batch 6 lane D, sandbox, pre-T00).

Reads *container metadata* from bytes already on disk: PNG (IHDR), JPEG (SOFn), GIF (logical screen), SVG (root
``width``/``height``/``viewBox`` read with a bounded regex, never an XML parser, so no entity expansion), WAV (RIFF
``fmt``/``data`` chunks + PCM peak/RMS/clipping/silence), MP4/MOV (ISO-BMFF box walk: ``mvhd`` duration/timescale,
``tkhd`` frame, ``hdlr`` track type, ``stsd`` sample-entry fourcc such as ``avc1``/``mp4a``).

Nothing is decoded beyond headers (no frames, no audio decompression), nothing is executed, nothing is fetched.
Unknown or truncated input yields ``format="unknown"`` / ``problems`` rather than a guess. All limits are bounded.
"""

from __future__ import annotations

import hashlib
import math
import re
import struct
import sys
from array import array
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_INSPECT_BYTES = 512 * 1024 * 1024  # refuse to inspect anything larger in the sandbox
MAX_BOXES = 4096
_FOURCC_VIDEO = {"avc1": "h264", "avc3": "h264", "hvc1": "hevc", "hev1": "hevc", "vp09": "vp9", "av01": "av1"}
_FOURCC_AUDIO = {"mp4a": "aac", "Opus": "opus", "ac-3": "ac3", "ec-3": "eac3"}
_SVG_ROOT = re.compile(rb"<svg\b([^>]{0,4096})>", re.IGNORECASE)
_SVG_ATTR = re.compile(rb'\b(width|height|viewBox)\s*=\s*"([^"]{1,64})"')


class TrackInfo(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["video", "audio", "other"]
    codec_fourcc: str | None = None
    codec: str | None = None  # normalized name when the fourcc is known, else None (never guessed)
    width: int | None = None
    height: int | None = None


class MediaInfo(BaseModel):
    """What was really read from the file. ``None`` means "not present / not readable", never zero."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format: Literal["png", "jpeg", "gif", "svg", "wav", "mp4", "mp3", "webm", "unknown"]  # mp3: B9-4; webm: fm-4
    mime_type: str | None
    kind: Literal["image", "audio", "video", "unknown"]
    byte_size: int = Field(ge=0)
    sha256: str
    width: int | None = None
    height: int | None = None
    aspect: str | None = None
    duration_ms: int | None = None
    video_codec: str | None = None
    audio_codec: str | None = None
    sample_rate_hz: int | None = None
    channels: int | None = None
    bits_per_sample: int | None = None
    tracks: tuple[TrackInfo, ...] = ()
    audio_stats: dict[str, float] | None = None  # WAV PCM only: peak_dbfs, rms_dbfs, clipped_ratio, silence_ratio
    problems: tuple[str, ...] = ()
    inspected_by: Literal["stdlib-header-parser.v1"] = "stdlib-header-parser.v1"


def aspect_of(w: int | None, h: int | None) -> str | None:
    if not w or not h:
        return None
    g = math.gcd(w, h)
    return f"{w // g}:{h // g}"


def _png(b: bytes) -> dict[str, Any]:
    if len(b) < 24 or b[12:16] != b"IHDR":
        return {"problems": ["png: IHDR missing"]}
    w, h = struct.unpack(">II", b[16:24])
    return {"width": w, "height": h}


def _jpeg(b: bytes) -> dict[str, Any]:
    i, n = 2, len(b)
    while i + 4 <= n:
        if b[i] != 0xFF:
            return {"problems": ["jpeg: marker sync lost"]}
        marker = b[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg = struct.unpack(">H", b[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if i + 9 > n:
                break
            h, w = struct.unpack(">HH", b[i + 5:i + 9])
            return {"width": w, "height": h}
        if marker == 0xDA or seg < 2:
            break
        i += 2 + seg
    return {"problems": ["jpeg: no SOF frame header"]}


def _gif(b: bytes) -> dict[str, Any]:
    if len(b) < 10:
        return {"problems": ["gif: truncated"]}
    w, h = struct.unpack("<HH", b[6:10])
    return {"width": w, "height": h}


def _svg_px(v: bytes) -> int | None:
    m = re.fullmatch(rb"\s*(\d{1,5})(\.\d+)?\s*(px)?\s*", v)
    return int(m.group(1)) if m else None


def _svg(b: bytes) -> dict[str, Any]:
    m = _SVG_ROOT.search(b[:65536])
    if not m:
        return {"problems": ["svg: root element not found"]}
    attrs = {k.decode(): v for k, v in _SVG_ATTR.findall(m.group(1))}
    w, h = _svg_px(attrs.get("width", b"")), _svg_px(attrs.get("height", b""))
    if (w is None or h is None) and "viewBox" in attrs:
        parts = attrs["viewBox"].replace(b",", b" ").split()
        if len(parts) == 4:
            w, h = (_svg_px(parts[2]) if w is None else w), (_svg_px(parts[3]) if h is None else h)
    out: dict[str, Any] = {"width": w, "height": h}
    if w is None or h is None:
        out["problems"] = ["svg: width/height not declared in pixels"]
    return out


def _byte_flags(b: bytes, pred: Any) -> int:
    """Bytes -> big int whose bytes are 1 where ``pred(byte)`` holds, else 0 (bytewise AND-able, popcount = count)."""
    table = bytes(1 if pred(v) else 0 for v in range(256))
    return int.from_bytes(b.translate(table), "little")


def _quiet_count(le16: bytes) -> int:
    """Number of little-endian int16 samples with -32 <= s <= 32, using C-level bytes/int operations only."""
    lo, hi = le16[0::2], le16[1::2]
    pos = _byte_flags(hi, lambda v: v == 0x00) & _byte_flags(lo, lambda v: v <= 32)
    neg = _byte_flags(hi, lambda v: v == 0xFF) & _byte_flags(lo, lambda v: v >= 0xE0)
    return pos.bit_count() + neg.bit_count()


def _pcm_stats(data: bytes, bits: int, channels: int) -> dict[str, float] | None:
    if bits != 16 or not data or channels < 1:
        return None
    n = len(data) // 2
    if n == 0:
        return None
    # Batch 8 lane C: C-level array operations (same values as the per-sample generator form, which took ~10 s per
    # minute of 48 kHz stereo audio and dominated a full-length long-form render).
    samples = array("h", data[:n * 2])
    if sys.byteorder != "little":
        samples.byteswap()
    peak = max(max(samples), -min(samples))
    rms = math.sqrt(math.sumprod(samples, samples) / n)
    clipped = (samples.count(32767) + samples.count(-32768)) / n
    silent = _quiet_count(data[:n * 2]) / n  # |s| < 33: below about -60 dBFS

    def dbfs(v: float) -> float:
        return round(20 * math.log10(v / 32768.0), 2) if v > 0 else -120.0

    return {"peak_dbfs": dbfs(peak), "rms_dbfs": dbfs(rms), "clipped_ratio": round(clipped, 6),
            "silence_ratio": round(silent, 6)}


def _wav(b: bytes) -> dict[str, Any]:
    i, fmt, data = 12, None, None
    while i + 8 <= len(b):
        cid, size = b[i:i + 4], struct.unpack("<I", b[i + 4:i + 8])[0]
        body = b[i + 8:i + 8 + size]
        if cid == b"fmt " and len(body) >= 16:
            fmt = struct.unpack("<HHIIHH", body[:16])
        elif cid == b"data":
            data = body
        i += 8 + size + (size & 1)
    if fmt is None or data is None:
        return {"problems": ["wav: fmt or data chunk missing"]}
    audio_format, channels, rate, byte_rate, _align, bits = fmt
    out: dict[str, Any] = {"sample_rate_hz": rate, "channels": channels, "bits_per_sample": bits,
                           "audio_codec": "pcm_s16le" if (audio_format == 1 and bits == 16) else
                           ("pcm" if audio_format == 1 else None)}
    if byte_rate:
        out["duration_ms"] = int(len(data) * 1000 / byte_rate)
    out["audio_stats"] = _pcm_stats(data, bits, channels) if audio_format == 1 else None
    if audio_format != 1:
        out["problems"] = [f"wav: non-PCM format tag {audio_format} (stats not computed)"]
    return out


_MP3_KBPS = {  # ISO 11172-3 / 13818-3, by (MPEG 1, layer)
    (True, 1): (0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448),
    (True, 2): (0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384),
    (True, 3): (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    (False, 1): (0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256),
    (False, 2): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
    (False, 3): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)}
_MP3_HZ = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}


def _mp3(b: bytes) -> dict[str, Any]:
    """The length by counting the frames (Mission 44, D-58: a presenter clip is planned by the length of its speech). A file
    that is not frames from end to end gets no length: it is never guessed."""
    i, frames, ms, first = 0, 0, 0.0, None
    if b[:3] == b"ID3" and len(b) > 10:
        i = 10 + (b[6] << 21 | b[7] << 14 | b[8] << 7 | b[9]) + (10 if b[5] & 0x10 else 0)
    while i + 4 <= len(b) and b[i:i + 3] != b"TAG":
        v, layer, rate, hz = b[i + 1] >> 3 & 3, 4 - (b[i + 1] >> 1 & 3), b[i + 2] >> 4, b[i + 2] >> 2 & 3
        if b[i] != 0xFF or b[i + 1] & 0xE0 != 0xE0 or v == 1 or layer == 4 or rate in (0, 15) or hz == 3:
            return {} if first is None or len(b) - i > 4096 else _mp3_out(first, ms)  # at most a trailing tag
        per_s, one = _MP3_HZ[v][hz], v == 3
        n = 384 if layer == 1 else 576 if layer == 3 and not one else 1152
        kbps, pad = _MP3_KBPS[(one, layer)][rate], b[i + 2] >> 1 & 1
        size = (12000 * kbps // per_s + pad) * 4 if layer == 1 else n // 8 * 1000 * kbps // per_s + pad
        body = b[i:i + min(size, 200)]
        if first is None:
            first = (per_s, 1 if b[i + 3] >> 6 == 3 else 2)
            if b"Xing" in body or b"Info" in body or b"VBRI" in body:  # the encoder's own index, no sound
                i += size
                continue
        if i + size > len(b):
            break
        frames, ms, i = frames + 1, ms + n * 1000 / per_s, i + size
    return _mp3_out(first, ms) if first and frames else {}


def _mp3_out(first: tuple[int, int], ms: float) -> dict[str, Any]:
    return {"duration_ms": int(ms), "sample_rate_hz": first[0], "channels": first[1], "audio_codec": "mp3"}


def _boxes(b: bytes, start: int, end: int, budget: list[int]):
    i = start
    while i + 8 <= end and budget[0] > 0:
        budget[0] -= 1
        size, typ = struct.unpack(">I4s", b[i:i + 8])
        hdr = 8
        if size == 1 and i + 16 <= end:
            size, hdr = struct.unpack(">Q", b[i + 8:i + 16])[0], 16
        elif size == 0:
            size = end - i
        if size < hdr or i + size > end:
            yield typ, i + hdr, end, True  # truncated
            return
        yield typ, i + hdr, i + size, False
        i += size


def _mp4(b: bytes) -> dict[str, Any]:
    budget = [MAX_BOXES]
    out: dict[str, Any] = {"tracks": []}
    problems: list[str] = []
    moov = next(((s, e) for t, s, e, tr in _boxes(b, 0, len(b), budget) if t == b"moov"), None)
    if moov is None:
        return {"problems": ["mp4: moov box not found (metadata unreadable)"]}
    for t, s, e, trunc in _boxes(b, *moov, budget):
        if trunc:
            problems.append("mp4: truncated box in moov")
        if t == b"mvhd" and e - s >= 20:
            v = b[s]
            if v == 1 and e - s >= 32:
                ts, dur = struct.unpack(">IQ", b[s + 20:s + 32])
            else:
                ts, dur = struct.unpack(">II", b[s + 12:s + 20])
            if ts:
                out["duration_ms"] = int(dur * 1000 / ts)
        elif t == b"trak":
            out["tracks"].append(_trak(b, s, e, budget))
    tracks = out["tracks"]
    vids = [x for x in tracks if x.kind == "video"]
    auds = [x for x in tracks if x.kind == "audio"]
    if vids:
        out.update(width=vids[0].width, height=vids[0].height, video_codec=vids[0].codec)
    if auds:
        out["audio_codec"] = auds[0].codec
    out["tracks"] = tuple(tracks)
    if problems:
        out["problems"] = problems
    return out


def _trak(b: bytes, s: int, e: int, budget: list[int]) -> TrackInfo:
    kind, fourcc, w, h = "other", None, None, None
    stack = [(s, e)]
    while stack:
        cs, ce = stack.pop()
        for t, bs, be, _tr in _boxes(b, cs, ce, budget):
            if t in (b"mdia", b"minf", b"stbl"):
                stack.append((bs, be))
            elif t == b"tkhd" and be - bs >= 84:
                off = bs + (88 if b[bs] == 1 else 76)
                if off + 8 <= be:
                    w, h = (x >> 16 for x in struct.unpack(">II", b[off:off + 8]))
            elif t == b"hdlr" and be - bs >= 12:
                kind = {b"vide": "video", b"soun": "audio"}.get(b[bs + 8:bs + 12], "other")
            elif t == b"stsd" and be - bs >= 16:
                fourcc = b[bs + 12:bs + 16].decode("latin-1")
    codec = (_FOURCC_VIDEO if kind == "video" else _FOURCC_AUDIO).get(fourcc or "")
    return TrackInfo(kind=kind, codec_fourcc=fourcc, codec=codec, width=(w or None) if kind == "video" else None,
                     height=(h or None) if kind == "video" else None)


_SNIFF = (
    (lambda b: b[:8] == b"\x89PNG\r\n\x1a\n", "png", "image/png", "image", _png),
    (lambda b: b[:3] == b"\xff\xd8\xff", "jpeg", "image/jpeg", "image", _jpeg),
    (lambda b: b[:6] in (b"GIF87a", b"GIF89a"), "gif", "image/gif", "image", _gif),
    (lambda b: b[:4] == b"RIFF" and b[8:12] == b"WAVE", "wav", "audio/wav", "audio", _wav),
    (lambda b: b[4:8] == b"ftyp", "mp4", "video/mp4", "video", _mp4),
    (lambda b: _SVG_ROOT.search(b[:65536]) is not None, "svg", "image/svg+xml", "image", _svg),
    # Batch 9 lane 4: provider speech (MP3)
    (lambda b: b[:3] == b"ID3" or (len(b) > 1 and b[0] == 0xFF and b[1] & 0xE0 == 0xE0 and b[1] & 0x06 != 0),
     "mp3", "audio/mpeg", "audio", _mp3),
    # final mission fm-4-media: WebM delivery profiles (EBML magic; header only, codecs come from the FFmpeg probe)
    (lambda b: b[:4] == b"\x1a\x45\xdf\xa3" and b"webm" in b[:64], "webm", "video/webm", "video", lambda b: {}),
)


def inspect_bytes(data: bytes) -> MediaInfo:
    sha = hashlib.sha256(data).hexdigest()
    if len(data) > MAX_INSPECT_BYTES:
        return MediaInfo(format="unknown", mime_type=None, kind="unknown", byte_size=len(data), sha256=sha,
                         problems=("file exceeds the sandbox inspection bound",))
    for test, fmt, mime, kind, parse in _SNIFF:
        if test(data):
            try:
                meta = parse(data)
            except (struct.error, IndexError, ValueError):
                meta = {"problems": [f"{fmt}: malformed header"]}
            problems = tuple(meta.pop("problems", ()))
            if fmt == "mp4" and not any(t.kind == "video" for t in meta.get("tracks", ())):
                kind = "audio" if any(t.kind == "audio" for t in meta.get("tracks", ())) else kind
            return MediaInfo(format=fmt, mime_type=mime, kind=kind, byte_size=len(data), sha256=sha,
                             aspect=aspect_of(meta.get("width"), meta.get("height")), problems=problems, **meta)
    return MediaInfo(format="unknown", mime_type=None, kind="unknown", byte_size=len(data), sha256=sha,
                     problems=("unrecognized format (not inspected)",))


def inspect_file(path: str) -> MediaInfo:
    with open(path, "rb") as f:
        data = f.read(MAX_INSPECT_BYTES + 1)
    return inspect_bytes(data)


__all__ = ["MAX_INSPECT_BYTES", "MediaInfo", "TrackInfo", "aspect_of", "inspect_bytes", "inspect_file"]
