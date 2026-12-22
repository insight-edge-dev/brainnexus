"""Delivery codec profiles: royalty-free alternatives to H.264/AAC (final mission fm-4-media, sandbox, pre-T00).

The primary render stays H.264/AAC in MP4 (the PROPOSED YouTube profiles; encoder per ``BN_MEDIA_H264_ENCODERS`` and
``BN_MEDIA_FFMPEG_LICENSE_POLICY``). Because H.264 carries a patent-pool question and libx264 is GPL, the owner may
choose a delivery codec whose reference encoders are BSD-licensed (see ``docs/sandbox/FM_4_media.md``):

| profile          | container | video encoder (licence)              | audio encoder (licence) |
|------------------|-----------|--------------------------------------|-------------------------|
| h264_aac_mp4     | MP4       | selected H.264 encoder (see caps)    | FFmpeg native aac (LGPL)|
| vp9_opus_webm    | WebM      | libvpx-vp9 (BSD-3-Clause)            | libopus (BSD-3-Clause)  |
| av1_opus_webm    | WebM      | libaom-av1 (BSD-2-Clause + AOM patent licence) | libopus (BSD-3-Clause) |

``BN_MEDIA_VIDEO_CODEC`` selects the default delivery profile (default ``h264_aac_mp4``). ``transcode_delivery``
re-encodes a stored render into the chosen profile, probes the result and stores it (synthetic, derived from the
source, publish BLOCKED). The licence notes are a reading of public pages, never a decision:
``licence_decision`` is always ``PENDING_OWNER``. An unknown profile value or a missing encoder is refused
(``RENDERER_UNAVAILABLE``), never silently replaced by another codec.
"""

from __future__ import annotations

import os
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from brain_nexus.media.render import ffmpeg_caps
from brain_nexus.media.render.engine import RenderError, RendererUnavailable, ffmpeg_path, probe, run_ffmpeg

VIDEO_CODEC_ENV = "BN_MEDIA_VIDEO_CODEC"
ProfileId = Literal["h264_aac_mp4", "vp9_opus_webm", "av1_opus_webm"]


class CodecProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    profile_id: ProfileId
    container: Literal["mp4", "webm"]
    mime_type: str
    video_codec: str
    audio_codec: str
    video_encoder: str | None  # None: the H.264 encoder selected by the capability probe
    audio_encoder: str
    encoder_licences: tuple[str, ...]
    patent_notes: tuple[str, ...]
    sources: tuple[str, ...]
    licence_decision: Literal["PENDING_OWNER"] = "PENDING_OWNER"


PROFILES: dict[str, CodecProfile] = {
    "h264_aac_mp4": CodecProfile(
        profile_id="h264_aac_mp4", container="mp4", mime_type="video/mp4", video_codec="h264", audio_codec="aac",
        video_encoder=None, audio_encoder="aac",
        encoder_licences=("H.264 encoder per BN_MEDIA_H264_ENCODERS (libx264 = GPL; libopenh264 = BSD-2-Clause; "
                          "hardware encoders: vendor terms not read)", "FFmpeg native AAC encoder: part of FFmpeg (LGPL "
                          "unless the build is GPL)"),
        patent_notes=("H.264 / AAC: patent-pool position to be confirmed by counsel (B8_C_ffmpeg_licensing.md)",),
        sources=("https://ffmpeg.org/legal.html", "https://www.openh264.org/faq.html")),
    "vp9_opus_webm": CodecProfile(
        profile_id="vp9_opus_webm", container="webm", mime_type="video/webm", video_codec="vp9", audio_codec="opus",
        video_encoder="libvpx-vp9", audio_encoder="libopus",
        encoder_licences=("libvpx: BSD-3-Clause (WebM project)", "libopus: BSD-3-Clause (Xiph.Org)"),
        patent_notes=("WebM Additional IP Rights Grant: royalty-free, irrevocable for Google's claims necessarily "
                      "infringed by these implementations; not for further modifications; terminates on patent "
                      "litigation over the implementations",
                      "Opus: royalty-free grants (Xiph.Org, Broadcom, Microsoft) with termination clauses; other IETF "
                      "disclosures (Qualcomm, Huawei, France Telecom, Ericsson) per the page: counsel to confirm"),
        sources=("https://www.webmproject.org/license/software/", "https://www.webmproject.org/license/additional/",
                 "https://opus-codec.org/license/")),
    "av1_opus_webm": CodecProfile(
        profile_id="av1_opus_webm", container="webm", mime_type="video/webm", video_codec="av1", audio_codec="opus",
        video_encoder="libaom-av1", audio_encoder="libopus",
        encoder_licences=("libaom: BSD-2-Clause (Alliance for Open Media)", "libopus: BSD-3-Clause (Xiph.Org)"),
        patent_notes=("AOM Patent License 1.0: royalty-free for Encoders/Decoders; the licensee must license its own "
                      "Necessary Claims and reproduce the licence; defensive termination (1.3)",
                      "Opus: royalty-free licences from the IETF declarations; counsel to confirm"),
        sources=("https://aomedia.org/license/software-license/", "https://aomedia.org/license/patent-license/",
                 "https://opus-codec.org/license/")),
}
_ARGS: dict[str, list[str]] = {
    "vp9_opus_webm": ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "34", "-deadline", "good", "-cpu-used", "4",
                      "-row-mt", "1", "-pix_fmt", "yuv420p", "-c:a", "libopus", "-b:a", "96k", "-ar", "48000"],
    "av1_opus_webm": ["-c:v", "libaom-av1", "-crf", "36", "-b:v", "0", "-cpu-used", "8", "-row-mt", "1",
                      "-pix_fmt", "yuv420p", "-c:a", "libopus", "-b:a", "96k", "-ar", "48000"],
}


class ProfileStatus(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    profile: CodecProfile
    available: bool
    reason: str
    selected_default: bool


class ProfilesReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    env: str = VIDEO_CODEC_ENV
    configured: str
    configured_valid: bool
    profiles: tuple[ProfileStatus, ...]
    owner_decision: Literal["PENDING_OWNER"] = "PENDING_OWNER"
    synthetic: Literal[True] = True


class DeliveryResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["RENDERED", "RENDERED_WITH_ISSUES", "RENDERER_UNAVAILABLE", "FAILED", "INPUT_INVALID"]
    reason: str
    profile: CodecProfile | None
    asset: Any = None  # RenderedAsset (typed in the API by DeliveryApiResponse)
    probe: dict[str, Any] | None
    source_asset_sha256: str
    synthetic: Literal[True] = True
    publish: Literal["BLOCKED"] = "BLOCKED"
    approval_effect: Literal["NONE"] = "NONE"


def configured_profile() -> tuple[str, bool]:
    v = (os.environ.get(VIDEO_CODEC_ENV) or "h264_aac_mp4").strip().lower()
    return v, v in PROFILES


def _encoders() -> set[str]:
    exe = ffmpeg_path()
    if exe is None:
        return set()
    return ffmpeg_caps.parse_codec_list(ffmpeg_caps._run(exe, ["-encoders"]))


def report() -> ProfilesReport:
    conf, ok = configured_profile()
    enc = _encoders()
    out = []
    for pid, prof in PROFILES.items():
        if not enc:
            avail, why = False, "RENDERER_UNAVAILABLE: no usable FFmpeg"
        elif prof.video_encoder is None:
            from brain_nexus.media.render.engine import capabilities

            c = capabilities()
            avail = c.selected_h264_encoder is not None and c.aac_encoder
            why = f"H.264 encoder {c.selected_h264_encoder}" if avail else c.reason
        else:
            missing = [e for e in (prof.video_encoder, prof.audio_encoder) if e not in enc]
            avail, why = not missing, ("encoders present" if not missing else f"missing encoder(s): {missing}")
        out.append(ProfileStatus(profile=prof, available=avail, reason=why, selected_default=ok and pid == conf))
    return ProfilesReport(configured=conf, configured_valid=ok, profiles=tuple(out))


def transcode_delivery(ctx: Any, *, asset_sha256: str, profile_id: str | None = None) -> dict[str, Any]:
    """Re-encode a stored MP4 render into a delivery profile. Returns {status, reason, profile, asset?, probe?}."""
    from brain_nexus.media.render.pipelines import _store

    pid = profile_id or configured_profile()[0]
    prof = PROFILES.get(pid)
    if prof is None:
        return {"status": "INPUT_INVALID", "reason": f"unknown delivery profile {pid!r} ({VIDEO_CODEC_ENV})",
                "profile": None, "asset": None, "probe": None}
    if prof.video_encoder is None:
        return {"status": "INPUT_INVALID", "reason": "h264_aac_mp4 is the primary render: no transcode needed",
                "profile": prof, "asset": None, "probe": None}
    if ffmpeg_path() is None:
        return {"status": "RENDERER_UNAVAILABLE", "reason": "RENDERER_UNAVAILABLE: no usable FFmpeg", "profile": prof,
                "asset": None, "probe": None}
    from brain_nexus.media.render import remote

    if remote.should_dispatch(ctx):  # Mission 39 lane F: queue mode -> transcode on a media worker
        from brain_nexus.media.render.pipelines import RenderedAsset

        try:
            res = remote.run_job(ctx, "delivery_transcode", {"asset_sha256": asset_sha256, "profile_id": pid},
                                 input_shas=[asset_sha256])
        except remote.MediaJobFailed as e:
            st = {"RENDERER_UNAVAILABLE": "RENDERER_UNAVAILABLE", "INPUT_INVALID": "INPUT_INVALID"}.get(e.code, "FAILED")
            return {"status": st, "reason": f"media job {e.job_id} {e.code}: {e.detail}"[:500], "profile": prof,
                    "asset": None, "probe": None}
        return {"status": res["status"], "reason": res["reason"], "profile": prof,
                "asset": RenderedAsset.model_validate(res["asset"]), "probe": res.get("probe")}
    rec = ctx.store.head(ctx.tenant_id, ctx.brand_id, asset_sha256)
    data = ctx.store.get(ctx.tenant_id, ctx.brand_id, asset_sha256)
    if rec.info.kind != "video":
        return {"status": "INPUT_INVALID", "reason": "source asset is not a video", "profile": prof, "asset": None,
                "probe": None}
    work = ctx.scratch("delivery")
    try:
        (work / "in.mp4").write_bytes(data)
        run_ffmpeg(["-y", "-i", "in.mp4", *_ARGS[pid], "-threads", "4", "-map_metadata", "-1",
                    "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact", "out.webm"],
                   cwd=work, timeout_s=600)
        pi = probe(work / "out.webm")
        out = (work / "out.webm").read_bytes()
    except RendererUnavailable as e:
        return {"status": "RENDERER_UNAVAILABLE", "reason": str(e)[:300], "profile": prof, "asset": None, "probe": None}
    except RenderError as e:
        return {"status": "FAILED", "reason": f"RENDER_FAILED: {e}"[:500], "profile": prof, "asset": None,
                "probe": None}
    finally:
        ctx.cleanup()
    ok = pi.video_codec == prof.video_codec and pi.audio_codec == prof.audio_codec
    a = _store(ctx, f"delivery_{pid}", out, synthetic=True, derived_from=(asset_sha256,),
               label=f"delivery {pid} (licence decision PENDING_OWNER)",
               extra={"video_codec": pi.video_codec, "audio_codec": pi.audio_codec, "width": pi.width,
                      "height": pi.height, "duration_ms": pi.duration_ms, "pix_fmt": pi.pix_fmt, "fps": pi.fps})
    a = a.model_copy(update={"mime_type": prof.mime_type})
    return {"status": "RENDERED" if ok else "RENDERED_WITH_ISSUES",
            "reason": "transcoded locally; codec licence decision PENDING_OWNER; publish BLOCKED"
            + ("" if ok else f"; probe {pi.video_codec}/{pi.audio_codec} != {prof.video_codec}/{prof.audio_codec}"),
            "profile": prof, "asset": a, "probe": pi.model_dump()}


__all__ = ["PROFILES", "VIDEO_CODEC_ENV", "CodecProfile", "ProfilesReport", "configured_profile", "report",
           "transcode_delivery"]
