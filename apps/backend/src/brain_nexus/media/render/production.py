"""Content production on top of the Batch 7 render pipelines (Batch 8 lane C, sandbox, pre-T00).

* ``render_carousel``      W10 carousel ``DesignOutput`` -> ordered slide PNGs (1/N .. N/N), a contact-sheet preview,
                           a sequence manifest (JSON) and optionally a slideshow MP4 whose audio goes through A43 C030
                           music clearance for W10 (the only pinned-registry C030 triple with a render: W10/W26).
* ``prepare_voiceover``    script segments (or W08/W09 storyboard shots) -> a gateway speech task (prepared; sent only
                           through the bound gateway: mock answers with a reference, real is refused / HELD without
                           an owner-approved voice), a clearly labelled SYNTHETIC placeholder bed of the timed length,
                           and cue timing (SRT/VTT) derived from the script/timeline and validated against the duration.
                           A21 C029 runs only for W08/W09 (its mapped workflows).
* ``subtitle_sync_report`` cue timing vs the media duration and the shot windows (deterministic, no ASR).
* ``render_w06_static``    W06 WhatsApp static post (no media capability is mapped to a W06 step in the pinned
                           registry, so only the render itself runs; it is labelled W06).
* ``generate_image``       image generation through the provider gateway only; the outcome is recorded, mock output is
                           a reference (``mock://``) and is never presented as provider-generated pixels.

Everything is synthetic, ``publish="BLOCKED"``, ``approval_effect="NONE"``.
"""

from __future__ import annotations

import hashlib
import io
import json
from typing import Any, Literal

from brain_nexus.media import provider_tasks, subtitles
from brain_nexus.media.inspect import inspect_bytes
from brain_nexus.media.render import audio as raudio
from brain_nexus.media.render import video as rvideo
from brain_nexus.media.render.engine import RenderError, RendererUnavailable, ffmpeg_path, font, probe
from brain_nexus.media.render.pipelines import (
    CapabilityRun,
    RenderBundle,
    RenderContext,
    RenderedAsset,
    _loudness,
    _store,
    invoke_capability,
    render_static_creative,
    render_w10_design,
    request_image,
    request_speech,
)

PLACEHOLDER_VOICE_LABEL = ("SYNTHETIC voiceover placeholder (locally generated tone; NOT a voice, NOT AI-generated "
                           "speech): timing guide only")
SYNC_TOLERANCE_MS = 50
CAROUSEL_PROFILES = ("whatsapp:carousel", "youtube:carousel")


# ---- subtitle synchronization ---------------------------------------------------------------------------------
def subtitle_sync_report(cues: list[subtitles.Cue], *, media_duration_ms: int,
                         windows: list[tuple[int, int]] | None = None,
                         tolerance_ms: int = SYNC_TOLERANCE_MS) -> dict[str, Any]:
    """Validate cue timing against the media duration (and, when given, the shot/segment windows it came from)."""
    qa = list(subtitles.validate_cues(cues, media_duration_ms=media_duration_ms)) if cues else ["no cues"]
    timing_words = ("end not after start", "overlaps", "ends after the media", "no cues")
    errors = [e for e in qa if any(w in e for w in timing_words)]  # synchronization defects
    readability = [e for e in qa if e not in errors]  # CAPTION_RULES readability: reported, human review
    outside = [c.index for c in cues if c.start_ms < 0 or c.end_ms > media_duration_ms + tolerance_ms]
    if outside:
        errors.append(f"cue(s) {outside} outside the media duration {media_duration_ms}ms")
    drift: list[int] = []
    if windows:
        for c in cues:
            w = next(((s, e) for s, e in windows if s - tolerance_ms <= c.start_ms < e), None)
            if w is None:
                errors.append(f"cue {c.index} starts outside every timeline window")
                continue
            if c.end_ms > w[1] + tolerance_ms:
                errors.append(f"cue {c.index} ends {c.end_ms - w[1]}ms after its window")
            drift.append(abs(c.start_ms - w[0]))
    last = max((c.end_ms for c in cues), default=0)
    return {"in_sync": not errors, "errors": errors, "readability_warnings": readability, "cues": len(cues), "media_duration_ms": media_duration_ms,
            "last_cue_end_ms": last, "max_start_drift_ms": max(drift, default=0), "tolerance_ms": tolerance_ms,
            "method": "deterministic timing from the script/timeline (no speech recognition)"}


def segments_from_shots(shots: Any) -> list[subtitles.ScriptSegment]:
    return [subtitles.ScriptSegment(text=" ".join(s.on_screen_lines), start_ms=round(s.start_s * 1000),
                                    end_ms=round(s.end_s * 1000)) for s in shots if s.on_screen_lines]


# ---- voiceover preparation -------------------------------------------------------------------------------------
def prepare_voiceover(ctx: RenderContext, *, segments: list[subtitles.ScriptSegment], workflow_id: str | None,
                      task_id: str, voice_id: str | None = None, provider_id: str = "mock",
                      language: str = "en") -> RenderBundle:
    """Prepare (and, with a bound gateway, submit) the speech task; render the timed synthetic placeholder + cues."""
    if not segments:
        return RenderBundle(kind="voiceover", workflow_id=workflow_id, status="INPUT_INVALID",
                            reason="no script segments")
    cues = subtitles.cues_from_script(segments)
    duration = max(c.end_ms for c in cues)
    duration = max(duration, max((s.end_ms or 0) for s in segments))
    script = " ".join(s.text for s in segments)[:provider_tasks.MAX_VOICE_CHARS]
    task = provider_tasks.VoiceTask(task_id=task_id, script=script, voice_id=voice_id, language=language)
    req = request_speech(ctx, task, provider_id=provider_id)
    # Batch 9 lane 4: a NON-synthetic gateway answer (only possible once every real-spend gate passes) is ingested as a
    # provider voice: measured duration, re-timed cues, ducked mix. Mock/refused answers keep the placeholder below.
    if not req.get("synthetic", True) and req.get("asset"):
        from brain_nexus.media.render.production_b9 import voiceover_from_gateway_result

        real = voiceover_from_gateway_result(ctx, req, segments=segments, workflow_id=workflow_id, language=language)
        if real is not None:
            return real
    bed = raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=max(100, duration), level_dbfs=-24.0))
    bed_a = _store(ctx, "voiceover_placeholder", bed, synthetic=True, label=PLACEHOLDER_VOICE_LABEL)
    srt, vtt = subtitles.render_srt(cues), subtitles.render_vtt(cues, language=language)
    timed = {"task_id": task_id, "language": language, "duration_ms": duration, "voice_id": voice_id,
             "segments": [s.model_dump() for s in segments], "synthetic": True,
             "note": "timed narration script for a human or an approved voice; the WAV is a placeholder tone"}
    assets = [bed_a,
              _store(ctx, "srt", srt.encode("utf-8"), synthetic=True, text_kind="srt", derived_from=(bed_a.asset_sha256,),
                     label="voiceover cues (SRT, script timing)"),
              _store(ctx, "vtt", vtt.encode("utf-8"), synthetic=True, text_kind="vtt", derived_from=(bed_a.asset_sha256,),
                     label="voiceover cues (WebVTT, script timing)"),
              _store(ctx, "voiceover_script", json.dumps(timed, sort_keys=True, indent=1).encode("utf-8"),
                     synthetic=True, text_kind="json", label="timed voiceover script (JSON)")]
    windows = [(s.start_ms, s.end_ms) for s in segments if s.start_ms is not None and s.end_ms is not None]
    sync = subtitle_sync_report(cues, media_duration_ms=duration, windows=windows or None)
    runs: list[CapabilityRun] = []
    if workflow_id in ("W08", "W09"):  # A21 C029 is mapped to W08/W09 only
        runs.append(invoke_capability(ctx, "A21", "C029", workflow_id, {
            "tenant_id": ctx.tenant_id, "brand_id": ctx.brand_id, "correlation_id": ctx.correlation_id,
            "voice": {"task_id": task_id, "script": script or "-", "voice_id": voice_id, "language": language},
            "provider_id": provider_id, "measured": inspect_bytes(bed).model_dump(mode="json"),
            "loudness": _loudness(bed)}))  # final mission fm-4-media: EBU R128 of the placeholder
    issues = [r for r in runs if r.status in ("DENIED", "FAILED")]
    ok = sync["in_sync"] and not issues
    return RenderBundle(kind="voiceover", workflow_id=workflow_id, status="RENDERED" if ok else "RENDERED_WITH_ISSUES",
                        reason=("voiceover prepared: speech task " + str(req.get("decision"))
                                + "; placeholder bed is SYNTHETIC (not a voice)"
                                + ("" if sync["in_sync"] else "; cue timing out of sync")),
                        profile_status="NONE", assets=tuple(assets), capability_runs=tuple(runs),
                        provider_tasks=(req,), checks={"subtitle_sync": sync, "duration_ms": duration,
                                                       "voice_generated": False, "placeholder": True})


# ---- carousel ---------------------------------------------------------------------------------------------------
def _contact_sheet(slides: list[bytes], *, cols: int = 3, thumb: int = 320) -> bytes:
    from PIL import Image, ImageDraw

    rows = (len(slides) + cols - 1) // cols
    pad, label_h = 16, 40
    sheet = Image.new("RGB", (cols * (thumb + pad) + pad, rows * (thumb + pad + 28) + pad + label_h), "#F4F4F4")
    d = ImageDraw.Draw(sheet)
    d.text((pad, 10), "CAROUSEL PREVIEW - SANDBOX LAYOUT - SYNTHETIC", fill="#202020", font=font(20))
    for i, data in enumerate(slides):
        im = Image.open(io.BytesIO(data)).convert("RGB")
        im.thumbnail((thumb, thumb))
        x = pad + (i % cols) * (thumb + pad)
        y = label_h + pad + (i // cols) * (thumb + pad + 28)
        sheet.paste(im, (x, y))
        d.text((x, y + im.height + 4), f"{i + 1}/{len(slides)}", fill="#202020", font=font(18))
    out = io.BytesIO()
    sheet.save(out, format="PNG", optimize=False)
    return out.getvalue()


def render_carousel(ctx: RenderContext, design: Any, *, profile_key: str = "whatsapp:carousel",
                    slideshow: bool = False, slide_ms: int = 3000,
                    audio_inputs: tuple[raudio.AudioInput | None, raudio.AudioInput | None] = (None, None),
                    dims: tuple[int, int] | None = None) -> RenderBundle:
    from brain_nexus.agents.central_brain.skills_creative import CREATIVE_PROFILES, DesignOutput

    if profile_key not in CAROUSEL_PROFILES or profile_key not in CREATIVE_PROFILES:
        return RenderBundle(kind="carousel", workflow_id="W10", status="INPUT_INVALID",
                            reason=f"not a carousel profile: {profile_key!r}")
    d = design if isinstance(design, DesignOutput) else DesignOutput.model_validate(design)
    order = [lay.slide_no for lay in d.layouts]
    if len(order) < 2 or order != list(range(1, len(order) + 1)):
        return RenderBundle(kind="carousel", workflow_id="W10", status="INPUT_INVALID",
                            reason=f"a carousel needs >= 2 slides numbered 1..N in order (got {order})")
    b = render_w10_design(ctx, d, profile_key=profile_key)
    slides = [a for a in b.assets if a.role.startswith("slide_")]
    data = [ctx.store.get(ctx.tenant_id, ctx.brand_id, a.asset_sha256) for a in slides]
    shas = tuple(a.asset_sha256 for a in slides)
    sheet = _store(ctx, "contact_sheet", _contact_sheet(data), synthetic=True, derived_from=shas,
                   label="carousel contact sheet (preview)")
    prof = CREATIVE_PROFILES[profile_key]
    seq = {"profile_id": prof["profile_id"], "delivery": prof.get("delivery"), "design_sha256": d.design_sha256,
           "slides": [{"index": i + 1, "of": len(slides), "asset_sha256": a.asset_sha256} for i, a in enumerate(slides)],
           "synthetic": True, "publish": "BLOCKED"}
    manifest = _store(ctx, "sequence_manifest", json.dumps(seq, sort_keys=True, indent=1).encode("utf-8"),
                      synthetic=True, text_kind="json", derived_from=shas, label="carousel sequence manifest (JSON)")
    assets: list[RenderedAsset] = [*slides, sheet, manifest]
    runs: list[CapabilityRun] = list(b.capability_runs)
    checks: dict[str, Any] = {**b.checks, "slide_order": order, "slides": len(slides)}
    status = b.status
    reason = f"{len(slides)}-slide carousel rendered (ordered image sequence; SANDBOX layout)"
    if slideshow:
        sb = _carousel_slideshow(ctx, data, shas, slide_ms=slide_ms, audio_inputs=audio_inputs, dims=dims)
        if isinstance(sb, RenderBundle):
            return sb.model_copy(update={"assets": tuple(assets), "capability_runs": tuple(runs)})
        assets += sb["assets"]
        runs += sb["runs"]
        checks["slideshow"] = sb["checks"]
        held = [r for r in sb["runs"] if r.status in ("DENIED", "FAILED")]
        if held or not sb["checks"]["profile_match"]:
            status = "RENDERED_WITH_ISSUES"
        reason += "; slideshow MP4 rendered (audio clearance A43 C030: " + ", ".join(r.status for r in sb["runs"]) + ")"
    return RenderBundle(kind="carousel", workflow_id="W10", status=status, reason=reason,
                        profile_id=str(prof["profile_id"]), profile_status="SANDBOX_CONFIG", assets=tuple(assets),
                        capability_runs=tuple(runs), checks=checks)


def _carousel_slideshow(ctx: RenderContext, data: list[bytes], shas: tuple[str, ...], *, slide_ms: int,
                        audio_inputs: tuple[raudio.AudioInput | None, raudio.AudioInput | None],
                        dims: tuple[int, int] | None) -> dict[str, Any] | RenderBundle:
    from PIL import Image

    if ffmpeg_path() is None:
        return RenderBundle(kind="carousel", workflow_id="W10", status="RENDERER_UNAVAILABLE",
                            reason="RENDERER_UNAVAILABLE: FFmpeg is not installed (slides rendered, slideshow not)")
    w, h = dims or Image.open(io.BytesIO(data[0])).size
    total = slide_ms * len(data)
    work = ctx.scratch("carousel")
    try:
        from brain_nexus.media.render.pipelines import stage_audio  # Batch 9 lane 4

        voice, music = stage_audio(audio_inputs[0], work), stage_audio(audio_inputs[1], work)
        if voice is None and music is None:
            audio = raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=total))
            a_asset = _store(ctx, "audio", audio, synthetic=True, label=raudio.SYNTHETIC_AUDIO_LABEL)
            clearance = [{"asset_sha256": a_asset.asset_sha256, "role": "music", "title": "synthetic bed",
                          "provenance": a_asset.provenance}]
        else:
            res = raudio.assemble(out=work / "mix.wav", duration_ms=total, voice=voice, music=music, as_of=ctx.as_of,
                                  use=ctx.use)
            audio = res.path.read_bytes()
            a_asset = _store(ctx, "audio", audio, synthetic=True, derived_from=res.derived_from,
                             label="assembled audio (ducked/normalized)")
            clearance = [{"asset_sha256": x.sha256, "role": r, "title": r, "provenance": x.provenance.model_dump()}
                         for r, x in (("voice", voice), ("music", music)) if x is not None]
        # A43 C030 (W10): music / sound clearance of the audio actually muxed into the slideshow
        run = invoke_capability(ctx, "A43", "C030", "W10", {"use": ctx.use, "as_of": ctx.as_of, "assets": clearance})
        tl = rvideo.VideoTimeline(width=w - w % 2, height=h - h % 2, fps=30, audio_wav=audio,
                                  scenes=tuple(rvideo.TimelineScene(scene_id=f"slide-{i + 1}", image=x,
                                                                    duration_ms=slide_ms) for i, x in enumerate(data)))
        mp4 = rvideo.render_timeline(tl, work, out_name="carousel.mp4")
        pi = probe(mp4)
        vid = _store(ctx, "slideshow", mp4.read_bytes(), synthetic=True, derived_from=(*shas, a_asset.asset_sha256),
                     label="carousel slideshow MP4 (preview)",
                     extra={"pix_fmt": pi.pix_fmt, "fps": pi.fps, "video_codec": pi.video_codec,
                            "audio_codec": pi.audio_codec, "width": pi.width, "height": pi.height})
    except raudio.RightsNotCleared as e:
        return RenderBundle(kind="carousel", workflow_id="W10", status="INPUT_INVALID", reason=f"{e.code}: {e}")
    except RendererUnavailable as e:  # Batch 9 lane 4: e.g. no usable H.264 encoder under the licence policy
        return RenderBundle(kind="carousel", workflow_id="W10", status="RENDERER_UNAVAILABLE",
                            reason=f"RENDERER_UNAVAILABLE: {e}"[:500])
    except RenderError as e:
        return RenderBundle(kind="carousel", workflow_id="W10", status="FAILED", reason=f"RENDER_FAILED: {e}"[:500])
    finally:
        ctx.cleanup()
    checks = {"probe": pi.model_dump(), "duration_ms": total,
              "profile_match": pi.video_codec == "h264" and pi.audio_codec == "aac" and pi.pix_fmt == "yuv420p"}
    return {"assets": [vid, a_asset], "runs": [run], "checks": checks}


# ---- W06 static, image generation -------------------------------------------------------------------------------
def render_w06_static(ctx: RenderContext, *, headline: str, body: str = "", footer: str = "",
                      image_format: Literal["png", "jpeg"] = "png") -> RenderBundle:
    """W06 WhatsApp post image. No media capability is mapped to a W06 step (pinned registry): render only."""
    return render_static_creative(ctx, headline=headline, body=body, footer=footer,
                                  profile_key="whatsapp:static_post", image_format=image_format, workflow_id="W06")


def generate_image(ctx: RenderContext, task: provider_tasks.ImageTask, *, provider_id: str = "mock") -> dict[str, Any]:
    """Image generation through the gateway only. The result is a reference; pixels are never taken from a mock.
    Batch 9 lane 4: a NON-synthetic answer with a bound asset reader is ingested as a provider-generated asset."""
    if ctx.asset_reader is not None:
        from brain_nexus.media.render.production_b9 import generate_and_ingest_image

        return generate_and_ingest_image(ctx, task, provider_id=provider_id)
    res = request_image(ctx, task, provider_id=provider_id)
    asset = res.get("asset") or None
    return {**res, "provider_generated_pixels": False,
            "presented_as": "reference only (mock:// or refused); local SANDBOX layout renders are used instead",
            "asset_is_mock": bool(asset and str(asset.get("storage_ref", "")).startswith("mock://")),
            "synthetic": True}


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


__all__ = ["CAROUSEL_PROFILES", "PLACEHOLDER_VOICE_LABEL", "generate_image", "prepare_voiceover", "render_carousel",
           "render_w06_static", "segments_from_shots", "subtitle_sync_report"]
