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
                      language: str = "en", speech_model: str | None = None, direction: Any = None) -> RenderBundle:
    """Prepare (and, with a bound gateway, submit) the speech task; render the timed synthetic placeholder + cues.

    Home lane C (gap G2): a script longer than ``MAX_REALTIME_SCRIPT_CHARS`` is split by segment into speech tasks of
    at most that many characters (``provider_tasks.chunk_script``), each sent through the gateway; non-synthetic
    answers are ingested chunk by chunk, concatenated in order and the cues re-timed per chunk (``_chunked_voice``)."""
    if not segments:
        return RenderBundle(kind="voiceover", workflow_id=workflow_id, status="INPUT_INVALID",
                            reason="no script segments")
    if provider_id == "elevenlabs":  # Mission 39 lane E: consented ElevenLabs narration (cache + segmentation); stays in
        # the API process (the sole gateway + the adapter's reader live here), like any non-synthetic provider voice
        return _elevenlabs_voiceover(ctx, segments=segments, workflow_id=workflow_id, task_id=task_id,
                                     voice_id=voice_id, language=language, speech_model=speech_model, direction=direction)
    from brain_nexus.media.render import remote

    if remote.should_dispatch(ctx):  # Mission 38 lane B: queue mode -> media worker
        replay = _api_side_speech(ctx, segments, task_id=task_id, voice_id=voice_id, provider_id=provider_id,
                                  language=language)
        if replay is not None:
            return remote.run_bundle(ctx, "audio_voiceover", {
                "task_id": task_id, "segments": [sg.model_dump(mode="json") for sg in segments],
                "workflow_id": workflow_id, "voice_id": voice_id, "provider_id": provider_id, "language": language},
                kind="voiceover", workflow_id=workflow_id, internal={"speech_results": replay})
    cues = subtitles.cues_from_script(segments)
    duration = max(c.end_ms for c in cues)
    duration = max(duration, max((s.end_ms or 0) for s in segments))
    full_script = " ".join(s.text for s in segments)
    script = full_script[:provider_tasks.MAX_VOICE_CHARS]
    if len(" ".join(full_script.split())) > provider_tasks.MAX_REALTIME_SCRIPT_CHARS:
        chunks = provider_tasks.chunk_script([s.text for s in segments])
        reqs = [request_speech(ctx, provider_tasks.VoiceTask(task_id=provider_tasks.chunk_task_id(task_id, c.index),
                                                             script=c.text, voice_id=voice_id, language=language),
                               provider_id=provider_id) for c in chunks]
        chunk_info = [{"index": c.index, "chars": c.chars, "segment_indices": list(c.segment_indices),
                       "task_id": r.get("task_id"), "decision": r.get("decision"),
                       "synthetic": bool(r.get("synthetic", True))} for c, r in zip(chunks, reqs, strict=True)]
        if reqs and all(not r.get("synthetic", True) and r.get("asset") for r in reqs):
            real = _chunked_voice(ctx, chunks, reqs, workflow_id=workflow_id, language=language)
            if real is not None:
                return real.model_copy(update={"checks": {**real.checks, "speech_chunks": chunk_info}})
        return _placeholder_voiceover(ctx, segments=segments, cues=cues, duration=duration, script=script,
                                      workflow_id=workflow_id, task_id=task_id, voice_id=voice_id,
                                      provider_id=provider_id, language=language, reqs=reqs,
                                      extra_checks={"chunked": True, "speech_chunks": chunk_info})
    task = provider_tasks.VoiceTask(task_id=task_id, script=script, voice_id=voice_id, language=language)
    req = request_speech(ctx, task, provider_id=provider_id)
    # Batch 9 lane 4: a NON-synthetic gateway answer (only possible once every real-spend gate passes) is ingested as a
    # provider voice: measured duration, re-timed cues, ducked mix. Mock/refused answers keep the placeholder below.
    if not req.get("synthetic", True) and req.get("asset"):
        from brain_nexus.media.render.production_b9 import voiceover_from_gateway_result

        real = voiceover_from_gateway_result(ctx, req, segments=segments, workflow_id=workflow_id, language=language)
        if real is not None:
            return real
    return _placeholder_voiceover(ctx, segments=segments, cues=cues, duration=duration, script=script,
                                  workflow_id=workflow_id, task_id=task_id, voice_id=voice_id, provider_id=provider_id,
                                  language=language, reqs=[req], extra_checks={"chunked": False})


def _elevenlabs_voiceover(ctx: RenderContext, *, segments: list[subtitles.ScriptSegment], workflow_id: str | None,
                          task_id: str, voice_id: str | None, language: str, speech_model: str | None = None,
                          direction: Any = None) -> RenderBundle:
    """Mission 39 lane E. Voice = explicit > automation/brand override (``provider_pipeline``) > language default;
    consent checked per segment; segments <= the documented/configured character limit; an identical narration is
    reused from the cache (no request); every new segment goes through the gateway (budget reserved before the call).
    Non-synthetic audio is ingested exactly like any provider voice (FFmpeg decode, measured duration, re-timed cues);
    anything else keeps the labelled placeholder."""
    from datetime import date as _date

    from brain_nexus.media import provider_pipeline, voice_direction, voice_tasks

    cfg = voice_tasks._config()
    sel, _prob = provider_pipeline.resolve_safe(ctx.brand_id, getattr(ctx, "automation_id", None), language=language,
                                                tenant_id=ctx.tenant_id, db=ctx.db)
    said = direction or voice_direction.direction(ctx.db, ctx.tenant_id, ctx.brand_id, language, sel) if ctx.db is not None \
        else direction or voice_direction.Direction()
    db = ctx.db if ctx.db is not None else getattr(ctx.gateway, "db", None)
    if db is None:  # a preview without the records: nobody can say whether a consent still stands, so none does
        consents = {}
    else:
        from brain_nexus.media.studio_library import in_force

        consents = in_force(db, ctx.tenant_id, ctx.brand_id)[1]
    as_of = _date.fromisoformat(ctx.as_of[:10]) if ctx.as_of else None
    # the run's stored choice (``speech_model``) or the settings; the limit per request belongs to that model
    model = voice_tasks.settled_model(speech_model or sel.speech_model, language=language, config=cfg,
                                      characters=sum(len(s.text) for s in segments))
    limit = (cfg.char_limit(model) if cfg is not None else None) or provider_tasks.MAX_REALTIME_SCRIPT_CHARS
    chunks = provider_tasks.chunk_script([s.text for s in segments],
                                         max_chars=voice_direction.longest(said, [s.text for s in segments], limit),
                                         ceiling=provider_tasks.MAX_SEGMENT_CHARS)
    cache = voice_tasks.VoiceCache()
    reqs: list[dict[str, Any]] = []
    for c in chunks:
        tid = task_id if len(chunks) == 1 else provider_tasks.chunk_task_id(task_id, c.index)
        preps = voice_tasks.prepare_narration(
            voice_tasks.NarrationTask(task_id=tid, script=c.text, language=language, voice_id=voice_id,
                                      direction=said),
            tenant_id=ctx.tenant_id, brand_id=ctx.brand_id, correlation_id=ctx.correlation_id, config=cfg,
            consents=consents, brand_voices=sel.voices, as_of=as_of,
            # per-run budget key: the real path refuses a request without one (RUN_ID_REQUIRED); the render's
            # correlation id identifies the production run that asked for this narration
            run_id=getattr(ctx, "run_id", None) or ctx.correlation_id, model_id=model)
        if len(preps) > 1:  # never a part of the text: what does not fit is not ordered
            preps = [voice_tasks.PreparedTask(task_id=tid, status="HELD", reason="PRONUNCIATIONS_TOO_LONG: the respelled text "
                                              "does not fit into one request")]
        prep = preps[0]  # chunk text <= the segment limit: exactly one request (or one HELD task)
        if db is None and (prep.reason or "").startswith("VOICE_CONSENT_MISSING"):
            prep = voice_tasks.PreparedTask(task_id=prep.task_id, status="HELD", reason="VOICE_CONSENT_NOT_CHECKED: this preview has no "
                                            "access to the records, so nobody asked whether the consent for this voice still stands; the "
                                            "sound is a placeholder")
        if ctx.gateway is None or ctx.principal is None:
            reqs.append({"operation": "speech", "task_id": prep.task_id, "prepared": prep.status,
                         "decision": "NOT_SENT" if prep.request is not None else "HOLD",
                         "reason": prep.reason if prep.request is None else "no gateway bound to this render",
                         "asset": None, "synthetic": True, "used_in_render": False})
            continue
        reqs.append(voice_tasks.run_narration(ctx.gateway, ctx.principal, prep, store=ctx.store,
                                              tenant_id=ctx.tenant_id, brand_id=ctx.brand_id, cache=cache,
                                              consents=consents, as_of=as_of))
    chunk_info = [{"index": c.index, "chars": c.chars, "task_id": r.get("task_id"), "decision": r.get("decision"),
                   "cached": bool(r.get("cached")), "synthetic": bool(r.get("synthetic", True))}
                  for c, r in zip(chunks, reqs, strict=True)]
    if reqs and all(not r.get("synthetic", True) and r.get("asset") for r in reqs):
        fallback = ctx.asset_reader or voice_tasks.gateway_reader(ctx.gateway)
        ctx.asset_reader = voice_tasks.store_reader(ctx.store, ctx.tenant_id, ctx.brand_id, fallback)
        real = _chunked_voice(ctx, chunks, reqs, workflow_id=workflow_id, language=language)
        if real is not None:
            return real.model_copy(update={"checks": {**real.checks, "speech_chunks": chunk_info,
                                                      "narration_provider": "elevenlabs"}})
    cues = subtitles.cues_from_script(segments)
    duration = max(max(c.end_ms for c in cues), max((s.end_ms or 0) for s in segments))
    script = " ".join(s.text for s in segments)[:provider_tasks.MAX_VOICE_CHARS]
    return _placeholder_voiceover(ctx, segments=segments, cues=cues, duration=duration, script=script,
                                  workflow_id=workflow_id, task_id=task_id, voice_id=voice_id,
                                  provider_id="elevenlabs", language=language, reqs=reqs,
                                  extra_checks={"chunked": len(chunks) > 1, "speech_chunks": chunk_info,
                                                "narration_provider": "elevenlabs"})


def _api_side_speech(ctx: RenderContext, segments: list[subtitles.ScriptSegment], *, task_id: str,
                     voice_id: str | None, provider_id: str, language: str) -> dict[str, Any] | None:
    """Mission 38 lane B (queue mode): the API's sole gateway sends the speech task(s) (same task ids and chunking as
    ``prepare_voiceover``); the media worker replays the answers and renders. Returns None when an answer is a
    NON-synthetic provider voice: its ingest needs the gateway's asset reader, so that (real, still disabled) path stays
    in the API process."""
    if ctx.gateway is None or ctx.principal is None:
        return {}
    full = " ".join(sg.text for sg in segments)
    if len(" ".join(full.split())) > provider_tasks.MAX_REALTIME_SCRIPT_CHARS:
        tasks = [provider_tasks.VoiceTask(task_id=provider_tasks.chunk_task_id(task_id, c.index), script=c.text,
                                          voice_id=voice_id, language=language)
                 for c in provider_tasks.chunk_script([sg.text for sg in segments])]
    else:
        tasks = [provider_tasks.VoiceTask(task_id=task_id, script=full[:provider_tasks.MAX_VOICE_CHARS],
                                          voice_id=voice_id, language=language)]
    out = {t.task_id: request_speech(ctx, t, provider_id=provider_id) for t in tasks}
    if any(not r.get("synthetic", True) and r.get("asset") for r in out.values()):
        ctx.speech_results = out  # replay locally too: never a second gateway request for the same task
        return None
    return out


def _placeholder_voiceover(ctx: RenderContext, *, segments: list[subtitles.ScriptSegment], cues: list[subtitles.Cue],
                           duration: int, script: str, workflow_id: str | None, task_id: str, voice_id: str | None,
                           provider_id: str, language: str, reqs: list[dict[str, Any]],
                           extra_checks: dict[str, Any]) -> RenderBundle:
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
    decisions = ", ".join(dict.fromkeys(str(r.get("decision")) for r in reqs)) or "n/a"
    return RenderBundle(kind="voiceover", workflow_id=workflow_id, status="RENDERED" if ok else "RENDERED_WITH_ISSUES",
                        reason=("voiceover prepared: speech task " + decisions
                                + (f" ({len(reqs)} chunked tasks)" if len(reqs) > 1 else "")
                                + "; placeholder bed is SYNTHETIC (not a voice)"
                                + ("" if sync["in_sync"] else "; cue timing out of sync")),
                        profile_status="NONE", assets=tuple(assets), capability_runs=tuple(runs),
                        provider_tasks=tuple(reqs), checks={"subtitle_sync": sync, "duration_ms": duration,
                                                            "voice_generated": False, "placeholder": True,
                                                            **extra_checks})


def concat_wavs(parts: list[bytes]) -> bytes:
    """Concatenate PCM WAVs with identical parameters (the ingest decodes every chunk to 48 kHz stereo s16)."""
    import wave

    if not parts:
        raise ValueError("nothing to concatenate")
    out = io.BytesIO()
    params = None
    frames: list[bytes] = []
    for data in parts:
        with wave.open(io.BytesIO(data), "rb") as w:
            p = (w.getnchannels(), w.getsampwidth(), w.getframerate())
            if params is None:
                params = p
            elif p != params:
                raise ValueError(f"chunk WAV parameters differ: {p} vs {params}")
            frames.append(w.readframes(w.getnframes()))
    assert params is not None
    with wave.open(out, "wb") as w:
        w.setnchannels(params[0])
        w.setsampwidth(params[1])
        w.setframerate(params[2])
        for f in frames:
            w.writeframes(f)
    return out.getvalue()


def _chunked_voice(ctx: RenderContext, chunks: list[provider_tasks.ScriptChunk], reqs: list[dict[str, Any]], *,
                   workflow_id: str | None, language: str) -> RenderBundle | None:
    """Ingest each NON-synthetic chunk answer, concatenate in order, offset each chunk's re-timed cues (gap G2).
    None = an answer is not readable as a provider voice (the caller keeps the labelled placeholder)."""
    from brain_nexus.connectors.provider_types import MediaAssetRef
    from brain_nexus.media import provider_assets as pa
    from brain_nexus.media.render.production_b9 import _voice_qa, as_rendered

    if ctx.asset_reader is None:
        return None
    assets: list[RenderedAsset] = []
    wavs: list[bytes] = []
    wav_shas: list[str] = []
    cues: list[subtitles.Cue] = []
    offset = 0
    refs: list[pa.ProviderRef] = []
    try:
        for c, r in zip(chunks, reqs, strict=True):
            ref_obj = MediaAssetRef.model_validate(r["asset"])
            if ref_obj.synthetic or not (ref_obj.provider_id and ref_obj.model_id and ref_obj.request_id):
                return None
            data = ctx.asset_reader(ref_obj)
            if hashlib.sha256(data).hexdigest() != ref_obj.sha256:
                return RenderBundle(kind="voiceover", workflow_id=workflow_id, status="INPUT_INVALID",
                                    reason=f"ASSET_HASH_MISMATCH: speech chunk {c.index} bytes do not match the "
                                           "reference", synthetic=False, provider_tasks=tuple(reqs))
            ref = pa.ProviderRef(provider_id=ref_obj.provider_id, model_id=ref_obj.model_id,
                                 request_ref=ref_obj.request_id)
            refs.append(ref)
            ing = pa.ingest_provider_speech(ctx.store, ctx.tenant_id, ctx.brand_id, data, ref_obj.mime_type, ref,
                                            segments=[subtitles.ScriptSegment(text=t) for t in c.parts],
                                            as_of=ctx.as_of, workdir=ctx.scratch(f"voice-chunk-{c.index}"),
                                            language=language)
            assets.append(as_rendered(ctx, ing.original))
            if ing.status != "INGESTED" or ing.wav is None:
                return RenderBundle(kind="voiceover", workflow_id=workflow_id, status="RENDERER_UNAVAILABLE",
                                    reason=f"chunk {c.index}: {ing.reason}", assets=tuple(assets), synthetic=False,
                                    provider_tasks=tuple(reqs), checks={"voice_generated": True, "chunked": True})
            assets.append(as_rendered(ctx, ing.wav).model_copy(update={"role": f"voiceover_chunk_{c.index:02d}"}))
            wavs.append(ctx.store.get(ctx.tenant_id, ctx.brand_id, ing.wav.sha256))
            wav_shas.append(ing.wav.sha256)
            for q in ing.cues:
                cues.append(q.model_copy(update={"index": len(cues) + 1, "start_ms": q.start_ms + offset,
                                                 "end_ms": q.end_ms + offset}))
            offset += int(ing.measured_duration_ms or 0)
        combined = concat_wavs(wavs)
    except (pa.ProviderMediaError, ValueError) as e:
        return RenderBundle(kind="voiceover", workflow_id=workflow_id, status="INPUT_INVALID",
                            reason=f"{getattr(e, 'code', 'VALIDATION_FAILED')}: {e}"[:500], synthetic=False,
                            provider_tasks=tuple(reqs))
    finally:
        ctx.cleanup()
    first = refs[0]
    cref = pa.ProviderRef(provider_id=first.provider_id, model_id=first.model_id,
                          request_ref=f"concat-{len(refs)}-{first.request_ref}"[:200])
    clabel = pa.provider_label(f"speech, {len(refs)} chunks concatenated (WAV)", cref)
    rec = ctx.store.put(ctx.tenant_id, ctx.brand_id, combined, pa.provider_provenance(cref, derived_from=tuple(wav_shas)),
                        label=clabel)
    measured = int(rec.info.duration_ms or offset)
    voice = as_rendered(ctx, pa.IngestedAsset(
        role="voiceover", sha256=rec.sha256, mime_type="audio/wav", byte_size=rec.byte_size, duration_ms=measured,
        label=clabel, provider_id=cref.provider_id,
        model_id=cref.model_id, request_ref=cref.request_ref, source_field="decoded_wav",
        provenance=rec.provenance.model_dump(mode="json"), rights=pa._rights(rec.sha256, rec.provenance, ctx.as_of)))
    cues = [q.model_copy(update={"end_ms": min(q.end_ms, measured)}) for q in cues if q.start_ms < measured]
    srt, vtt = subtitles.render_srt(cues), subtitles.render_vtt(cues, language=language)
    assets += [voice,
               _store(ctx, "srt", srt.encode("utf-8"), synthetic=False, text_kind="srt", derived_from=(rec.sha256,),
                      label="voiceover cues (SRT, re-timed per chunk to the measured voice)"),
               _store(ctx, "vtt", vtt.encode("utf-8"), synthetic=False, text_kind="vtt", derived_from=(rec.sha256,),
                      label="voiceover cues (WebVTT, re-timed per chunk to the measured voice)")]
    sync = subtitle_sync_report(cues, media_duration_ms=measured)
    from types import SimpleNamespace

    runs = _voice_qa(ctx, SimpleNamespace(wav=SimpleNamespace(sha256=rec.sha256)),
                     [subtitles.ScriptSegment(text=t) for c in chunks for t in c.parts], workflow_id, language)
    return RenderBundle(kind="voiceover", workflow_id=workflow_id,
                        status="RENDERED" if sync["in_sync"] else "RENDERED_WITH_ISSUES",
                        reason=(f"provider voice ingested in {len(refs)} chunk(s) of <= "
                                f"{provider_tasks.MAX_REALTIME_SCRIPT_CHARS} chars, concatenated; measured {measured} "
                                "ms; cues re-timed per chunk; rights UNKNOWN => publish BLOCKED"),
                        assets=tuple(assets), synthetic=False, capability_runs=runs, provider_tasks=tuple(reqs),
                        checks={"voice_generated": True, "provider_generated": True, "placeholder": False,
                                "chunked": True, "measured_duration_ms": measured, "subtitle_sync": sync,
                                "concatenated_from": wav_shas, "model_id": first.model_id})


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

    if audio_inputs == (None, None):
        from brain_nexus.media.render import remote

        if remote.should_dispatch(ctx):  # Mission 38 lane B: queue mode -> media worker
            return remote.run_bundle(ctx, "carousel", {
                "design": design.model_dump(mode="json") if hasattr(design, "model_dump") else design,
                "profile_key": profile_key, "slideshow": slideshow, "slide_ms": slide_ms,
                "width": dims[0] if dims else None, "height": dims[1] if dims else None},
                kind="carousel", workflow_id="W10")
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
                      image_format: Literal["png", "jpeg"] = "png",
                      layout_name: str | None = None,
                      compositor_template: str | None = None,
                      compositor_kwargs: dict[str, Any] | None = None) -> RenderBundle:
    """W06 WhatsApp post image. No media capability is mapped to a W06 step (pinned registry): render only."""
    return render_static_creative(ctx, headline=headline, body=body, footer=footer,
                                  profile_key="whatsapp:static_post", image_format=image_format, workflow_id="W06",
                                  layout_name=layout_name, compositor_template=compositor_template,
                                  compositor_kwargs=compositor_kwargs)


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


# Mission 40 recovery S6A: A22 C063 (W10 step 4 owner; RC4 roleMapping (A22, C063, W10)) runs the encoding QA of the
# YouTube carousel slideshow MP4 right after it is rendered, through the StepEngine (one-step plan, invoke_capability),
# on the container metadata measured from the stored bytes. Only a ``youtube:carousel`` slideshow (the YouTube
# variant of the W10 sequence) is measured; a WhatsApp carousel, a carousel without slideshow and a failed render are
# unchanged. A HELD / DENIED / FAILED QA run marks the bundle RENDERED_WITH_ISSUES; nothing is approved or published.
_s6a_render_carousel_before = render_carousel
S6A_SLIDESHOW_QA_PROFILES = ("youtube:carousel",)


def _s6a_render_carousel(ctx: RenderContext, design: Any, *, profile_key: str = "whatsapp:carousel",
                         slideshow: bool = False, slide_ms: int = 3000,
                         audio_inputs: tuple[raudio.AudioInput | None, raudio.AudioInput | None] = (None, None),
                         dims: tuple[int, int] | None = None) -> RenderBundle:
    b = _s6a_render_carousel_before(ctx, design, profile_key=profile_key, slideshow=slideshow, slide_ms=slide_ms,
                                    audio_inputs=audio_inputs, dims=dims)
    if (not slideshow or profile_key not in S6A_SLIDESHOW_QA_PROFILES
            or b.status not in ("RENDERED", "RENDERED_WITH_ISSUES")
            or any((r.role_id, r.capability_id) == ("A22", "C063") for r in b.capability_runs)):
        return b  # not a YouTube slideshow, nothing rendered, or already measured (e.g. on the media worker)
    video = next((a for a in b.assets if a.role == "slideshow"), None)
    slides = [a for a in b.assets if a.role.startswith("slide_")]
    if video is None or not slides:
        return b
    w, h = dims or (int(slides[0].width or 0), int(slides[0].height or 0))
    info = inspect_bytes(ctx.store.get(ctx.tenant_id, ctx.brand_id, video.asset_sha256))
    run = invoke_capability(ctx, "A22", "C063", "W10", {
        "profile_key": profile_key, "measured": info.model_dump(mode="json") if info.kind == "video" else None,
        "frame": [w - w % 2, h - h % 2], "slides": len(slides), "slide_ms": slide_ms})
    checks = dict(b.checks)
    checks["slideshow"] = {**(checks.get("slideshow") or {}), "encoding_qa": {
        "role_id": run.role_id, "capability_id": run.capability_id, "workflow_id": run.workflow_id,
        "status": run.status, "defects": list((run.output or {}).get("defects", [])),
        "record_sha256": run.record_sha256, "approval_effect": "NONE"}}
    ok = run.status in ("COMPLETED", "NEEDS_REVIEW")
    return b.model_copy(update={
        "capability_runs": (*b.capability_runs, run), "checks": checks,
        "status": b.status if ok else "RENDERED_WITH_ISSUES",
        "reason": f"{b.reason}; slideshow encoding QA A22 C063: {run.status}"})


render_carousel = _s6a_render_carousel
# end S6A
