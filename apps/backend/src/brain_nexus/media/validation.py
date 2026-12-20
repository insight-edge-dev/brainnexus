"""Media validation against destination rules (Batch 6 lane D, sandbox, pre-T00).

``MediaRules`` say what an asset must look like (kind, mime allowlist, exact frame or aspect, duration bounds, size
bound, codec allowlists, audio bounds). Rules for YouTube are derived only from the existing PROPOSED profiles
(``youtube_profiles.PROPOSED_YOUTUBE_CREATIVE_PROFILES``): every rule set built from them carries
``status="PROPOSED"`` and a PASS against them is never an approval of the profile, nor a statement of the platform's
current published rules. ``validate_media`` compares a ``MediaInfo`` (really read from the file) with the rules.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.media.inspect import MediaInfo, aspect_of

_CODEC_NAME = {"h264": "h264", "aac": "aac"}


class AudioRules(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    min_sample_rate_hz: int = 44100
    max_peak_dbfs: float = -1.0
    min_rms_dbfs: float = -30.0
    max_clipped_ratio: float = 0.0
    max_silence_ratio: float = 0.5
    source: str = "sandbox assumption (lane D); pending owner verification"


class MediaRules(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    rules_id: str
    kind: Literal["image", "audio", "video"]
    mime_allowlist: tuple[str, ...] = Field(min_length=1)
    width: int | None = None
    height: int | None = None
    aspect: str | None = None
    min_duration_ms: int | None = None
    max_duration_ms: int | None = None
    max_bytes: int = Field(default=2_000_000_000, ge=1)
    video_codecs: tuple[str, ...] = ()
    audio_codecs: tuple[str, ...] = ()
    audio: AudioRules | None = None
    status: Literal["PROPOSED", "SANDBOX"] = "SANDBOX"
    derived_from: tuple[str, ...] = ()


class ValidationReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    rules_id: str
    rules_status: str
    verdict: Literal["PASS", "FAIL", "UNVERIFIABLE"]
    violations: tuple[str, ...]
    unverifiable: tuple[str, ...]
    checked: tuple[str, ...]
    approval_effect: Literal["NONE"] = "NONE"  # a PASS never approves a profile or an asset for publication


def validate_media(info: MediaInfo, rules: MediaRules) -> ValidationReport:
    bad: list[str] = []
    unknown: list[str] = list(info.problems)
    checked: list[str] = ["kind", "mime", "byte_size"]
    if info.kind != rules.kind:
        bad.append(f"kind {info.kind} != {rules.kind}")
    if info.mime_type not in rules.mime_allowlist:
        bad.append(f"mime {info.mime_type} not in {list(rules.mime_allowlist)}")
    if info.byte_size == 0:
        bad.append("empty file")
    if info.byte_size > rules.max_bytes:
        bad.append(f"byte_size {info.byte_size} above {rules.max_bytes}")
    if rules.kind in ("image", "video"):
        checked += ["frame", "aspect"]
        if info.width is None or info.height is None:
            unknown.append("frame size not readable")
        else:
            if rules.width is not None and (info.width, info.height) != (rules.width, rules.height):
                bad.append(f"frame {info.width}x{info.height} != {rules.width}x{rules.height}")
            if rules.aspect is not None and aspect_of(info.width, info.height) != rules.aspect:
                bad.append(f"aspect {aspect_of(info.width, info.height)} != {rules.aspect}")
    if rules.kind in ("audio", "video"):
        checked.append("duration")
        if info.duration_ms is None:
            unknown.append("duration not readable")
        else:
            if rules.min_duration_ms is not None and info.duration_ms < rules.min_duration_ms:
                bad.append(f"duration {info.duration_ms}ms below {rules.min_duration_ms}ms")
            if rules.max_duration_ms is not None and info.duration_ms > rules.max_duration_ms:
                bad.append(f"duration {info.duration_ms}ms above {rules.max_duration_ms}ms")
    if rules.video_codecs:
        checked.append("video_codec")
        if info.video_codec is None:
            unknown.append("video codec not identified")
        elif info.video_codec not in rules.video_codecs:
            bad.append(f"video codec {info.video_codec} not in {list(rules.video_codecs)}")
    if rules.audio_codecs:
        checked.append("audio_codec")
        if info.audio_codec is None:
            unknown.append("audio codec not identified")
        elif info.audio_codec not in rules.audio_codecs:
            bad.append(f"audio codec {info.audio_codec} not in {list(rules.audio_codecs)}")
    if rules.audio is not None:
        checked.append("audio_quality")
        a, st = rules.audio, info.audio_stats
        if info.sample_rate_hz is not None and info.sample_rate_hz < a.min_sample_rate_hz:
            bad.append(f"sample rate {info.sample_rate_hz} below {a.min_sample_rate_hz}")
        if st is None:
            unknown.append("audio levels not measurable (PCM WAV only)")
        else:
            if st["peak_dbfs"] > a.max_peak_dbfs:
                bad.append(f"peak {st['peak_dbfs']} dBFS above {a.max_peak_dbfs}")
            if st["rms_dbfs"] < a.min_rms_dbfs:
                bad.append(f"loudness {st['rms_dbfs']} dBFS RMS below {a.min_rms_dbfs}")
            if st["clipped_ratio"] > a.max_clipped_ratio:
                bad.append(f"clipping ratio {st['clipped_ratio']}")
            if st["silence_ratio"] > a.max_silence_ratio:
                bad.append(f"silence ratio {st['silence_ratio']} above {a.max_silence_ratio}")
    verdict = "FAIL" if bad else ("UNVERIFIABLE" if unknown else "PASS")
    return ValidationReport(rules_id=rules.rules_id, rules_status=rules.status, verdict=verdict,
                            violations=tuple(bad), unverifiable=tuple(unknown), checked=tuple(checked))


def youtube_rules(fmt: Literal["short_video", "long_video"], role: Literal["video", "cover"]) -> MediaRules:
    """Rules from the PROPOSED YouTube profile (``status="PROPOSED"``; never an approved brand profile)."""
    from brain_nexus.agents.central_brain.youtube_profiles import PROPOSED_YOUTUBE_CREATIVE_PROFILES

    p = PROPOSED_YOUTUBE_CREATIVE_PROFILES[fmt]
    src = (p.profile_id, *p.derived_from)
    if role == "cover":
        t = p.thumbnail
        return MediaRules(rules_id=f"{p.profile_id}.cover", kind="image", mime_allowlist=("image/png", "image/jpeg"),
                          width=int(t["width"]), height=int(t["height"]), aspect=str(t["aspect"]),
                          max_bytes=2_000_000, status="PROPOSED", derived_from=src)
    return MediaRules(rules_id=f"{p.profile_id}.video", kind="video", mime_allowlist=("video/mp4",),
                      width=p.width, height=p.height, aspect=p.aspect,
                      min_duration_ms=(p.min_duration_s or 1) * 1000, max_duration_ms=p.max_duration_s * 1000,
                      video_codecs=(_CODEC_NAME[p.video_codec],), audio_codecs=(_CODEC_NAME[p.audio_codec],),
                      status="PROPOSED", derived_from=src)


def voiceover_rules(max_duration_ms: int | None = None) -> MediaRules:
    return MediaRules(rules_id="sandbox.voiceover_wav.v1", kind="audio", mime_allowlist=("audio/wav",),
                      min_duration_ms=500, max_duration_ms=max_duration_ms, audio_codecs=("pcm_s16le",),
                      audio=AudioRules(), status="SANDBOX", derived_from=("media.validation.AudioRules",))


__all__ = ["AudioRules", "MediaRules", "ValidationReport", "validate_media", "voiceover_rules", "youtube_rules"]
