"""Media production with provider outputs and brand templates (Batch 9 lane 4, sandbox, pre-T00).

* ``compose_thumbnail``          a stored image (provider-generated, uploaded or rendered) + headline -> 16:9 / 9:16
                                 thumbnail through a template profile (palette, typography, safe areas). Without a base
                                 image the template background is used.
* ``generate_and_ingest_image``  gateway image request; a NON-synthetic gateway answer is copied (hash re-verified) into
                                 the brand store as a provider-generated asset; a mock answer stays a reference only.
* ``voiceover_from_speech``      provider speech bytes -> original + decoded WAV (measured), cues re-timed to the
                                 measured duration (SRT/VTT), optional ducked mix over a SYNTHETIC bed.
* ``render_voiced_video``        Shorts (W09) / long-form (W08) render whose audio is the provider voice ducked over a
                                 bed, captions from the re-timed cues.

Provider-generated assets keep licence UNKNOWN (publish BLOCKED) until a human rights decision; composites that include
any sandbox element (SANDBOX template, synthetic bed, sandbox scene cards) are synthetic. ``approval_effect`` NONE.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Literal

from brain_nexus.media import provider_assets as pa
from brain_nexus.media import subtitles, templates
from brain_nexus.media.render import audio as raudio
from brain_nexus.media.render import image as rimage
from brain_nexus.media.render.pipelines import (
    RenderBundle,
    RenderContext,
    RenderedAsset,
    _render_video,
    _store,
    request_image,
    request_speech,
)
from brain_nexus.media.rights import Provenance, rights_decision
from brain_nexus.media.store import AssetNotFound

VARIANT_KEY = {"16:9": "thumbnail_16x9", "9:16": "thumbnail_9x16",
               "1:1": "static_1x1"}  # home lane C (G3): a square delivery frame (W06/W10 static, carousel cover)


def as_rendered(ctx: RenderContext, a: pa.IngestedAsset) -> RenderedAsset:
    return RenderedAsset(role=a.role, asset_sha256=a.sha256, mime_type=a.mime_type, byte_size=a.byte_size,
                         width=a.width, height=a.height, duration_ms=a.duration_ms, label=a.label, synthetic=False,
                         provenance=a.provenance, rights=a.rights, publish_status="BLOCKED",
                         download_path=f"/sandbox/v1/creative/assets/{a.sha256}/download?brand_id={ctx.brand_id}")


# ---- thumbnails ------------------------------------------------------------------------------------------------
def compose_thumbnail(ctx: RenderContext, *, headline: str, variant: Literal["16:9", "9:16", "1:1"],
                      base_sha256: str | None = None, template_id: str | None = None,
                      image_format: Literal["png", "jpeg"] = "jpeg",
                      dims: tuple[int, int] | None = None) -> RenderBundle:
    try:
        tpl = templates.resolve_template(ctx.brand_id, template_id)
    except LookupError as e:
        return RenderBundle(kind="thumbnail", workflow_id=None, status="INPUT_INVALID", reason=str(e))
    sa = tpl.safe_areas.get(VARIANT_KEY[variant])
    if sa is None:
        return RenderBundle(kind="thumbnail", workflow_id=None, status="INPUT_INVALID",
                            reason=f"template {tpl.template_id} has no safe area for {VARIANT_KEY[variant]}")
    w, h = dims or (sa["width"], sa["height"])
    zone = templates.SafeArea(**sa).zone(w, h)
    base: bytes | None = None
    base_prov: Provenance | None = None
    if base_sha256 is not None:
        try:
            rec = ctx.store.head(ctx.tenant_id, ctx.brand_id, base_sha256)
            base = ctx.store.get(ctx.tenant_id, ctx.brand_id, base_sha256)
        except AssetNotFound:
            return RenderBundle(kind="thumbnail", workflow_id=None, status="INPUT_INVALID",
                                reason="base image not found in this brand's store")
        if rec.info.kind != "image" or rec.info.format not in ("png", "jpeg"):
            return RenderBundle(kind="thumbnail", workflow_id=None, status="INPUT_INVALID",
                                reason="base asset is not a PNG/JPEG image")
        base_prov = rec.provenance
    pal = dict(tpl.palette)
    left, right, top, bottom = zone["left_px"], w - zone["right_px"], zone["top_px"], h - zone["bottom_px"]
    block = rimage.TextBlock(role="headline", text=headline, x=left + 16, y=top + (bottom - top) // 4,
                             w=max(1, right - left - 32), h=max(1, (bottom - top) // 2),
                             font_px=max(24, int(min(w, h) * 0.12)), color=pal["primary"], align="center")
    spec = rimage.CreativeSpec(width=w, height=h, background=pal["background"], accent=pal.get("accent"),
                               safe_zone=zone, blocks=(block,), image_format=image_format, background_image=base,
                               layout_id=tpl.template_id, sandbox_label=not tpl.brand_approved,
                               font_file=tpl.font_path, label_text=tpl.label or None)
    r = rimage.render_creative(spec)
    synthetic = tpl.synthetic or (base_prov is not None and base_prov.synthetic)
    derived = (base_sha256,) if base_sha256 else ()
    a = _store(ctx, f"thumbnail_{variant.replace(':', 'x')}" if variant != "1:1" else "composed_1x1", r.data, synthetic=synthetic, derived_from=derived,
               label=f"thumbnail {variant} {w}x{h} template {tpl.template_id} ({tpl.status})"
                     + (f" over {base_prov.source} image" if base_prov else ""))
    base_rights = (rights_decision(base_sha256, base_prov, use=ctx.use, as_of=ctx.as_of).model_dump(mode="json")
                   if base_sha256 and base_prov else None)
    checks = {"blocks": [c.model_dump() for c in r.checks], "ok": r.ok, "template": tpl.model_dump(mode="json"),
              "base_image": None if base_prov is None else {"sha256": base_sha256, "source": base_prov.source,
                                                           "provider_generated": base_prov.source == "provider_generated",
                                                           "rights": base_rights},
              "dimensions_match": r.width == w and r.height == h}
    return RenderBundle(kind="thumbnail", workflow_id=None, status="RENDERED" if r.ok else "RENDERED_WITH_ISSUES",
                        reason=f"thumbnail composed with template {tpl.template_id} ({tpl.status}); publish BLOCKED",
                        profile_id=tpl.template_id,
                        profile_status="SANDBOX_CONFIG" if not tpl.brand_approved else "NONE",
                        assets=(a,), checks=checks, synthetic=synthetic)


# ---- image generation ------------------------------------------------------------------------------------------
def generate_and_ingest_image(ctx: RenderContext, task: Any, *, provider_id: str = "mock") -> dict[str, Any]:
    res = request_image(ctx, task, provider_id=provider_id)
    base = {**res, "provider_generated_pixels": False, "ingested": None, "asset_is_mock": False}
    asset = res.get("asset")
    if not asset:
        return {**base, "presented_as": "no asset (request prepared, refused or failed)", "synthetic": True}
    if res.get("synthetic", True):
        return {**base, "asset_is_mock": True, "synthetic": True,
                "presented_as": "reference only (mock/synthetic answer is never used as pixels)"}
    if ctx.asset_reader is None:
        return {**base, "synthetic": False, "decision": "HOLD",
                "presented_as": "provider asset not ingested: no asset reader bound (ASSET_READER_MISSING)"}
    from brain_nexus.connectors.provider_types import MediaAssetRef

    try:
        ing = pa.ingest_gateway_asset(ctx.store, ctx.tenant_id, ctx.brand_id, MediaAssetRef.model_validate(asset),
                                      ctx.asset_reader, as_of=ctx.as_of, role="provider_image")
    except (pa.ProviderMediaError, ValueError) as e:
        code = getattr(e, "code", "VALIDATION_FAILED")
        return {**base, "synthetic": False, "presented_as": f"provider asset refused: {code}", "error_kind": code}
    return {**base, "provider_generated_pixels": True, "ingested": ing.model_dump(mode="json"), "synthetic": False,
            "used_in_render": False,
            "presented_as": "PROVIDER-GENERATED image stored with provenance; rights UNKNOWN => publish BLOCKED"}


# ---- voice -----------------------------------------------------------------------------------------------------
def voiceover_from_speech(ctx: RenderContext, *, audio: bytes, mime: str, ref: pa.ProviderRef,
                          segments: list[subtitles.ScriptSegment], workflow_id: str | None = None,
                          language: str = "en", bed: bool = True) -> RenderBundle:
    work = ctx.scratch("voice")
    try:
        ing = pa.ingest_provider_speech(ctx.store, ctx.tenant_id, ctx.brand_id, audio, mime, ref, segments=segments,
                                        as_of=ctx.as_of, workdir=work, language=language)
        assets = [as_rendered(ctx, ing.original)]
        if ing.status != "INGESTED" or ing.wav is None:
            return RenderBundle(kind="voiceover", workflow_id=workflow_id, status="RENDERER_UNAVAILABLE",
                                reason=ing.reason, assets=tuple(assets), synthetic=False,
                                checks={"voice_generated": True, "provider_generated": True})
        assets.append(as_rendered(ctx, ing.wav))
        src = (ing.wav.sha256,)
        if ing.srt:
            assets.append(_store(ctx, "srt", ing.srt.encode("utf-8"), synthetic=False, text_kind="srt",
                                 derived_from=src, label="voiceover cues (SRT, re-timed to the measured voice)"))
            assets.append(_store(ctx, "vtt", (ing.vtt or "").encode("utf-8"), synthetic=False, text_kind="vtt",
                                 derived_from=src, label="voiceover cues (WebVTT, re-timed to the measured voice)"))
        mixed = None
        if bed:
            dur = int(ing.measured_duration_ms or 0)
            bed_bytes = raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=max(100, dur), level_dbfs=-18.0))
            bed_a = _store(ctx, "music_bed", bed_bytes, synthetic=True, label=raudio.SYNTHETIC_AUDIO_LABEL)
            (work / "voice_in.wav").write_bytes(ctx.store.get(ctx.tenant_id, ctx.brand_id, ing.wav.sha256))
            (work / "bed_in.wav").write_bytes(bed_bytes)
            res = raudio.assemble(
                out=work / "mix.wav", duration_ms=max(100, dur), as_of=ctx.as_of, use=ctx.use,
                voice=raudio.AudioInput(path=work / "voice_in.wav", sha256=ing.wav.sha256,
                                        provenance=Provenance.model_validate(ing.wav.provenance)),
                music=raudio.AudioInput(path=work / "bed_in.wav", sha256=bed_a.asset_sha256,
                                        provenance=raudio.bed_provenance(raudio.AudioBedSpec(duration_ms=max(100, dur)))),
                allow_uncleared_provider_voice=True)
            mixed = _store(ctx, "voiceover_mix", res.path.read_bytes(), synthetic=True, derived_from=res.derived_from,
                           label="provider voice ducked over a SYNTHETIC bed (internal preview; publish BLOCKED)")
            assets += [bed_a, mixed]
        runs = _voice_qa(ctx, ing, segments, workflow_id, language)  # final mission fm-4-media: A21 C029
    except pa.ProviderMediaError as e:
        return RenderBundle(kind="voiceover", workflow_id=workflow_id, status="INPUT_INVALID",
                            reason=f"{e.code}: {e}"[:500], synthetic=False)
    finally:
        ctx.cleanup()
    sync = ing.sync or {"in_sync": False, "errors": ["no cues"]}
    return RenderBundle(kind="voiceover", workflow_id=workflow_id,
                        status="RENDERED" if sync.get("in_sync") else "RENDERED_WITH_ISSUES",
                        reason=f"provider voice ingested ({ref.provider_id}/{ref.model_id}); measured "
                               f"{ing.measured_duration_ms} ms; cues re-timed; rights UNKNOWN => publish BLOCKED",
                        assets=tuple(assets), synthetic=False, capability_runs=runs,
                        checks={"voice_generated": True, "provider_generated": True, "placeholder": False,
                                "measured_duration_ms": ing.measured_duration_ms, "subtitle_sync": sync,
                                "ducked_mix": mixed is not None, "model_id": ref.model_id,
                                "request_ref": ref.request_ref})


def _voice_qa(ctx: RenderContext, ing: Any, segments: list[subtitles.ScriptSegment], workflow_id: str | None,
              language: str) -> tuple[Any, ...]:
    """Final mission fm-4-media: A21 C029 (W08/W09 only) on the decoded provider voice: measured WAV + EBU R128."""
    if workflow_id not in ("W08", "W09"):
        return ()
    from brain_nexus.media.inspect import inspect_bytes
    from brain_nexus.media.loudness import measure_bytes
    from brain_nexus.media.render.pipelines import invoke_capability

    wav = ctx.store.get(ctx.tenant_id, ctx.brand_id, ing.wav.sha256)
    loud = measure_bytes(wav, ".wav")
    script = " ".join(s.text for s in segments)[:5000] or "-"
    return (invoke_capability(ctx, "A21", "C029", workflow_id, {
        "tenant_id": ctx.tenant_id, "brand_id": ctx.brand_id, "correlation_id": ctx.correlation_id,
        "voice": {"task_id": f"vo-{ing.wav.sha256[:16]}", "script": script, "language": language},
        "provider_id": "mock", "measured": inspect_bytes(wav).model_dump(mode="json"),
        "loudness": None if loud is None else loud.model_dump(mode="json")}),)


def voiceover_via_gateway(ctx: RenderContext, task: Any, *, segments: list[subtitles.ScriptSegment],
                          provider_id: str, workflow_id: str | None = None) -> RenderBundle | None:
    """Send the speech task through the gateway; a NON-synthetic answer is read back and ingested. Returns None when
    the answer is mock/refused (the caller keeps the labelled placeholder path)."""
    return voiceover_from_gateway_result(ctx, request_speech(ctx, task, provider_id=provider_id), segments=segments,
                                         workflow_id=workflow_id, language=task.language)


def voiceover_from_gateway_result(ctx: RenderContext, res: dict[str, Any], *, segments: list[subtitles.ScriptSegment],
                                  workflow_id: str | None = None, language: str = "en") -> RenderBundle | None:
    """Ingest an already-returned gateway speech result (no second request). None = mock/refused/unreadable."""
    asset = res.get("asset")
    if not asset or res.get("synthetic", True) or ctx.asset_reader is None:
        return None
    from brain_nexus.connectors.provider_types import MediaAssetRef

    ref_obj = MediaAssetRef.model_validate(asset)
    if ref_obj.synthetic or not (ref_obj.provider_id and ref_obj.model_id and ref_obj.request_id):
        return None
    data = ctx.asset_reader(ref_obj)
    if hashlib.sha256(data).hexdigest() != ref_obj.sha256:
        return RenderBundle(kind="voiceover", workflow_id=workflow_id, status="INPUT_INVALID",
                            reason="ASSET_HASH_MISMATCH: gateway speech bytes do not match the reference",
                            synthetic=False, provider_tasks=(res,))
    b = voiceover_from_speech(ctx, audio=data, mime=ref_obj.mime_type,
                              ref=pa.ProviderRef(provider_id=ref_obj.provider_id, model_id=ref_obj.model_id,
                                                 request_ref=ref_obj.request_id),
                              segments=segments, workflow_id=workflow_id, language=language)
    return b.model_copy(update={"provider_tasks": (res,)})


def render_voiced_video(ctx: RenderContext, *, fmt: Literal["short_video", "long_video"], storyboard: Any,
                        voice_wav_sha256: str, cues_srt: str | None = None, bed: bool = True,
                        dims: tuple[int, int] | None = None, fps: int | None = None,
                        burn_in: bool = True, preview: bool = True) -> RenderBundle:
    """Shorts (W09) / long-form (W08) MP4 with a stored provider voice (WAV) ducked over a SYNTHETIC bed."""
    from brain_nexus.agents.central_brain.skills_video import StoryboardOutput

    wf = "W09" if fmt == "short_video" else "W08"
    from brain_nexus.media.render import remote

    if remote.should_dispatch(ctx):  # Mission 39 lane F: queue mode -> the W08/W09 voiced render on a media worker
        sbj = storyboard.model_dump(mode="json") if hasattr(storyboard, "model_dump") else storyboard
        params = {"format": fmt, "storyboard": sbj, "voice_wav_sha256": voice_wav_sha256, "cues_srt": cues_srt,
                  "bed": bed, "width": dims[0] if dims else None, "height": dims[1] if dims else None, "fps": fps,
                  "burn_in": burn_in, "preview": preview}
        return remote.run_bundle(ctx, "voiced_video", params, kind=fmt, workflow_id=wf,
                                 input_shas=[voice_wav_sha256])
    try:
        vrec = ctx.store.head(ctx.tenant_id, ctx.brand_id, voice_wav_sha256)
    except AssetNotFound:
        return RenderBundle(kind=fmt, workflow_id=wf, status="INPUT_INVALID", reason="voice asset not found")
    if vrec.info.format != "wav" or vrec.provenance.source != "provider_generated":
        return RenderBundle(kind=fmt, workflow_id=wf, status="INPUT_INVALID",
                            reason="voice must be a stored provider-generated WAV (use voiceover_from_speech first)")
    sb = storyboard if isinstance(storyboard, StoryboardOutput) else StoryboardOutput.model_validate(storyboard)
    total = sum(max(100, round((s.end_s - s.start_s) * 1000)) for s in sb.shots)
    stage = Path(ctx.scratch("voiced-in"))
    vpath = stage / "voice.wav"
    vpath.write_bytes(ctx.store.get(ctx.tenant_id, ctx.brand_id, voice_wav_sha256))
    voice = raudio.AudioInput(path=vpath, sha256=voice_wav_sha256, provenance=vrec.provenance)
    music = None
    if bed:
        spec = raudio.AudioBedSpec(duration_ms=total, level_dbfs=-18.0)
        bb = raudio.synthetic_bed(spec)
        (stage / "bed.wav").write_bytes(bb)
        music = raudio.AudioInput(path=stage / "bed.wav", sha256=hashlib.sha256(bb).hexdigest(),
                                  provenance=raudio.bed_provenance(spec))
    srt = None
    if cues_srt:
        cues, errs = subtitles.parse_subtitles(cues_srt, "srt")
        if errs:
            return RenderBundle(kind=fmt, workflow_id=wf, status="INPUT_INVALID", reason="; ".join(errs)[:300])
        cues = [c.model_copy(update={"end_ms": min(c.end_ms, total)}) for c in cues if c.start_ms < total]
        srt = subtitles.render_srt(cues) if cues else None
    b = _render_video(ctx, fmt=fmt, workflow_id=wf, storyboard=sb, audio_inputs=(voice, music), dims=dims, fps=fps,
                      burn_in=burn_in, preview=preview, srt_override=srt, allow_uncleared_provider_voice=True)
    ctx.cleanup()
    checks = {**b.checks, "voice": {"sha256": voice_wav_sha256, "provider_generated": True,
                                    "duration_ms": vrec.info.duration_ms, "timeline_ms": total,
                                    "fits_timeline": (vrec.info.duration_ms or 0) <= total,
                                    "ducked_under_bed": music is not None}}
    return b.model_copy(update={"checks": checks})


__all__ = ["as_rendered", "compose_thumbnail", "generate_and_ingest_image", "render_voiced_video",
           "voiceover_from_gateway_result",
           "voiceover_from_speech", "voiceover_via_gateway"]
