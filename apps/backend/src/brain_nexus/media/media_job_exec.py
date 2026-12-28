"""Media job execution on the media worker (Mission 38 lane B, 2026-12-22; sandbox, pre-T00).

``execute(job_type, params, internal, scope, ...)`` runs ONE media job with the existing local renderers. It is called
only by the ``media_job_execute`` activity (``workflows/media_activities.py``), which binds the FFmpeg ``JobControl``
(threads cap, deadline, cancellation) and the "local only" flag (``media.render.remote``), so the pipeline functions it
calls never dispatch again.

Artifacts are written through a ``StagedStore``: new objects go to a per-job staging store under the job's scratch
directory (temp keys); reads see staged objects first and then the brand's real store. Only when the whole job has
succeeded does ``commit`` copy every staged object into the real store (each write atomic: temp file + fsync +
``os.replace``) and then write the job's commit record (``<tenant>/<brand>/jobs/mj-<job>-a<attempt>.json``) last. A
cancelled, failed, timed-out or crashed job therefore never leaves a half-written object or a partial output set in the
brand store; a retry that finds a valid commit record reuses it (same output hash, no second render).

No handler binds a provider gateway: a speech/image request inside a pipeline is recorded as ``NOT_SENT`` (or replays a
result the API already obtained through the sole gateway, ``speech_results``). Every output is synthetic, publish
BLOCKED, approval effect NONE.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from brain_nexus.media.media_jobs import PARAM_MODELS
from brain_nexus.media.store import AssetCorrupted, AssetNotFound, LocalAssetStore, StoredAsset, write_json_atomic

_SHA = re.compile(r"^[0-9a-f]{64}$")


class JobFailure(Exception):
    """A deterministic job failure (non-retryable unless ``retryable``). ``code`` becomes the job's error_code."""

    def __init__(self, code: str, detail: str, *, retryable: bool = False, details: Any = None):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.retryable, self.details = code, detail[:600], retryable, details


class StagedStore:
    """Writes go to ``staging``; reads see staging first, then ``real``. ``commit`` publishes staged objects.

    ``real`` is any media store (``LocalAssetStore`` or, Mission 39 lane F, ``S3AssetStore`` selected with
    ``BN_MEDIA_STORE_BACKEND=s3``); ``staging`` is always a local per-job directory, so an S3 worker that dies mid-job
    leaves nothing in the bucket either."""

    def __init__(self, real: Any, staging: LocalAssetStore):
        self.real, self.staging = real, staging
        self.root = getattr(real, "root", None)

    def put(self, tenant_id: str, brand_id: str, data: bytes, provenance: Any, *, label: str = "") -> StoredAsset:
        return self.staging.put(tenant_id, brand_id, data, provenance, label=label)

    def head(self, tenant_id: str, brand_id: str, sha: str) -> StoredAsset:
        try:
            return self.staging.head(tenant_id, brand_id, sha)
        except AssetNotFound:
            return self.real.head(tenant_id, brand_id, sha)

    def get(self, tenant_id: str, brand_id: str, sha: str) -> bytes:
        try:
            return self.staging.get(tenant_id, brand_id, sha)
        except AssetNotFound:
            return self.real.get(tenant_id, brand_id, sha)

    def list(self, tenant_id: str, brand_id: str) -> list[StoredAsset]:
        seen = {a.sha256: a for a in self.real.list(tenant_id, brand_id)}
        seen.update({a.sha256: a for a in self.staging.list(tenant_id, brand_id)})
        return list(seen.values())

    def to_ref(self, rec: StoredAsset, asset_id: str | None = None) -> Any:
        return self.real.to_ref(rec, asset_id)

    def staged(self, tenant_id: str, brand_id: str) -> list[StoredAsset]:
        return self.staging.list(tenant_id, brand_id)

    def commit(self, tenant_id: str, brand_id: str) -> list[str]:
        """Copy every staged object into ``real``, then read each back and verify its hash (write + read checksum).

        A mismatch raises ``AssetCorrupted`` before any commit record exists, so the job is not marked committed."""
        out = []
        for rec in self.staging.list(tenant_id, brand_id):
            data = self.staging.get(tenant_id, brand_id, rec.sha256)  # hash-verified
            # atomic, idempotent; with Cloudinary selected this writes the local working tier (Mission 43, D5)
            self.real.put(tenant_id, brand_id, data, rec.provenance, label=rec.label)
            out.append(rec.sha256)
        for sha in out:
            self.real.get(tenant_id, brand_id, sha)  # raises AssetCorrupted on a mismatch
        return out


def commit_record_id(job_id: str, attempt: int) -> str:
    return f"mj-{job_id}-a{attempt}"


def _read_journal(real: Any, tenant_id: str, brand_id: str, rid: str) -> dict | None:
    if hasattr(real, "read_journal"):
        return real.read_journal(tenant_id, brand_id, rid)
    p = real.journal_path(tenant_id, brand_id, rid)
    if not p.is_file():
        return None
    obj = json.loads(p.read_text(encoding="utf-8"))
    return obj if isinstance(obj, dict) else None


def load_commit(real: Any, tenant_id: str, brand_id: str, job_id: str, attempt: int) -> dict | None:
    """A previous attempt's commit record, only if every output it names is present and hash-valid."""
    try:
        rec = _read_journal(real, tenant_id, brand_id, commit_record_id(job_id, attempt))
        if rec is None:
            return None
        for sha in rec.get("outputs") or []:
            real.get(tenant_id, brand_id, sha)  # verifies the hash
    except (OSError, ValueError, AssetNotFound, AssetCorrupted):
        return None
    return rec


def write_commit(real: Any, tenant_id: str, brand_id: str, job_id: str, attempt: int,
                 rec: dict[str, Any]) -> None:
    rid = commit_record_id(job_id, attempt)
    if hasattr(real, "write_journal"):
        real.write_journal(tenant_id, brand_id, rid, rec)
    else:
        write_json_atomic(real.journal_path(tenant_id, brand_id, rid), rec)


def dir_bytes(d: Path) -> int:
    n = 0
    for p in d.rglob("*") if d.exists() else ():
        try:
            if p.is_file():
                n += p.stat().st_size
        except OSError:
            continue
    return n


# ---- handlers -----------------------------------------------------------------------------------------------------
def _bundle(b: Any, primary_roles: tuple[str, ...]) -> tuple[dict[str, Any], str | None]:
    if b.status not in ("RENDERED", "RENDERED_WITH_ISSUES"):
        code = "RENDERER_UNAVAILABLE" if b.status == "RENDERER_UNAVAILABLE" else (
            "INPUT_INVALID" if b.status == "INPUT_INVALID" else "RENDER_FAILED")
        raise JobFailure(code, str(b.reason)[:500])
    primary = next((a.asset_sha256 for r in primary_roles for a in b.assets if a.role == r or a.role.startswith(r)),
                   None) or (b.assets[0].asset_sha256 if b.assets else None)
    return {"kind": "render_bundle", "bundle": b.model_dump(mode="json")}, primary


def _video(ctx: Any, p: dict[str, Any], internal: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    from brain_nexus.media.render import pipelines as P

    dims = (p["width"], p["height"]) if p.get("width") and p.get("height") else None
    kw = {"translations": tuple(p.get("translations") or ()), "dims": dims, "fps": p.get("fps"),
          "burn_in": p.get("burn_in", True), "preview": p.get("preview", True),
          "target_locales": tuple(p.get("target_locales") or ())}
    if p["format"] == "short_video":
        b = P.render_short_from_w09(ctx, p["storyboard"], p.get("captions"), **kw)
    else:
        b = P.render_longform_from_w08(ctx, p["storyboard"], p.get("captions"), max_duration_ms=p.get("max_duration_ms"),
                                       **kw)
    return _bundle(b, ("video",))


def _voiceover(ctx: Any, p: dict[str, Any], internal: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    from brain_nexus.media import subtitles
    from brain_nexus.media.render import production

    if p.get("storyboard") is not None and not p.get("segments"):
        from brain_nexus.agents.central_brain.skills_video import StoryboardOutput

        segs = production.segments_from_shots(StoryboardOutput.model_validate(p["storyboard"]).shots)
    else:
        segs = [subtitles.ScriptSegment.model_validate(s) for s in p.get("segments") or []]
    ctx.speech_results = dict(internal.get("speech_results") or {}) or None  # replayed gateway answers (API side)
    b = production.prepare_voiceover(ctx, segments=segs, workflow_id=p.get("workflow_id"), task_id=p["task_id"],
                                     voice_id=p.get("voice_id"), provider_id=p.get("provider_id", "mock"),
                                     language=p.get("language", "en"))
    return _bundle(b, ("voiceover", "audio"))


def _subtitles(ctx: Any, p: dict[str, Any], internal: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    from brain_nexus.media import subtitles
    from brain_nexus.media.render.pipelines import _store

    cues = subtitles.cues_from_script([subtitles.ScriptSegment.model_validate(s) for s in p["segments"]])
    srt, vtt = subtitles.render_srt(cues), subtitles.render_vtt(cues, language=p.get("language"))
    a_srt = _store(ctx, "srt", srt.encode("utf-8"), synthetic=True, text_kind="srt", label="subtitles (SRT)")
    a_vtt = _store(ctx, "vtt", vtt.encode("utf-8"), synthetic=True, text_kind="vtt", derived_from=(a_srt.asset_sha256,),
                   label="subtitles (WebVTT)")
    errs = subtitles.validate_cues(cues, media_duration_ms=p.get("media_duration_ms"))
    return {"kind": "subtitles", "cues": len(cues), "errors": errs, "assets": [a_srt.model_dump(mode="json"),
                                                                               a_vtt.model_dump(mode="json")],
            "speech_recognized": False, "machine_translated": False}, a_srt.asset_sha256


def _image(ctx: Any, p: dict[str, Any], internal: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    from brain_nexus.media.render import pipelines as P

    mode = p.get("mode", "static")
    if mode == "w10_design":
        if not p.get("design"):
            raise JobFailure("INPUT_INVALID", "w10_design needs a design")
        return _bundle(P.render_w10_design(ctx, p["design"], profile_key=p["profile_key"]), ("slide_",))
    if mode == "cover_thumbnail":
        if not p.get("cover") or not p.get("fmt"):
            raise JobFailure("INPUT_INVALID", "cover_thumbnail needs cover and fmt")
        fmt = "jpeg" if p.get("image_format") == "jpeg" else "png"
        return _bundle(P.render_thumbnail_from_cover(ctx, p["cover"], fmt=p["fmt"], workflow_id=p.get("workflow_id")
                                                     or "W09", image_format=fmt), ("thumbnail",))
    if not p.get("headline"):
        raise JobFailure("INPUT_INVALID", "static needs a headline")
    return _bundle(P.render_static_creative(ctx, headline=p["headline"], body=p.get("body", ""),
                                            footer=p.get("footer", ""), profile_key=p["profile_key"],
                                            image_format=p.get("image_format", "png"),
                                            workflow_id=p.get("workflow_id")), ("static_creative",))


def _carousel(ctx: Any, p: dict[str, Any], internal: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    from brain_nexus.media.render import production

    dims = (p["width"], p["height"]) if p.get("width") and p.get("height") else None
    b = production.render_carousel(ctx, p["design"], profile_key=p["profile_key"], slideshow=p.get("slideshow", False),
                                   slide_ms=p.get("slide_ms", 3000), dims=dims)
    return _bundle(b, ("sequence_manifest",))


def _planned(internal: dict[str, Any]) -> list[Any]:
    from brain_nexus.media.render import presenter_timeline as ptl

    out = []
    for s in internal.get("planned") or []:
        out.append(ptl.PlannedSegment(**{k: s[k] for k in (
            "index", "chunk_sha256", "chunk_chars", "job_id", "provider_id", "provider_video_id", "clip_sha256",
            "captions_sha256", "bound_seconds", "synthetic", "text")}))
    if not out:
        raise JobFailure("INPUT_INVALID", "presenter_timeline needs the planned segments (planned by the API)")
    return out


def _timeline(ctx: Any, p: dict[str, Any], internal: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    from brain_nexus.media.render import presenter_timeline as ptl

    try:
        out = ptl.assemble_timeline_local(ctx, _planned(internal), workflow_id=p.get("workflow_id", "W08"),
                                          burn_in=bool(p.get("burn_in")), run_id=p.get("run_id"),
                                          timeout_s=int(internal.get("timeout_s") or 600))
    except ptl.TimelineRefused as e:
        raise JobFailure("TIMELINE_REFUSED", str(e), details={"code": e.code, "errors": e.errors[:16]}) from e
    if out["status"] != "RENDERED":
        raise JobFailure("RENDERER_UNAVAILABLE" if out["status"] == "RENDERER_UNAVAILABLE" else "RENDER_FAILED",
                         str(out.get("reason"))[:500])
    return {"kind": "presenter_timeline", "timeline": out}, out["video_sha256"]


def _presenter_clip(ctx: Any, p: dict[str, Any], internal: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Post-process one COMPLETED presenter clip (bytes already in the brand store): verify, probe, check codec /
    aspect / duration bound, extract a poster frame and normalise the captions to SRT + WebVTT."""
    from brain_nexus.media import subtitles
    from brain_nexus.media.render import engine
    from brain_nexus.media.render.pipelines import _store
    from brain_nexus.media.render.presenter_timeline import ASPECT, DURATION_SLACK_MS
    from brain_nexus.media.render.video import poster_frame

    clip = internal.get("clip") or {}
    sha = str(clip.get("asset_sha256") or "")
    if not _SHA.match(sha):
        raise JobFailure("INPUT_INVALID", "presenter_clip needs the clip hash of a COMPLETED video job")
    data = _read(ctx, sha)
    if engine.ffmpeg_path() is None:
        raise JobFailure("RENDERER_UNAVAILABLE", "FFmpeg is not installed on this media worker")
    work = ctx.scratch("presenter-clip")
    (work / "clip.mp4").write_bytes(data)
    pi = engine.probe(work / "clip.mp4")
    aw, ah = ASPECT[p.get("workflow_id", "W08")]
    bound = int(clip.get("bound_seconds") or 0)
    checks = {"codec_ok": pi.video_codec == "h264" and pi.audio_codec == "aac",
              "aspect_ok": bool(pi.width and pi.height and abs(pi.width * ah - pi.height * aw) <= max(aw, ah) * 2),
              "duration_ok": bool(pi.duration_ms) and (not bound or pi.duration_ms <= bound * 1000 + DURATION_SLACK_MS),
              "probe": pi.model_dump()}
    synthetic = bool(clip.get("synthetic", True))
    poster = poster_frame(work / "clip.mp4", at_ms=min(500, max(0, (pi.duration_ms or 0) // 2)))
    assets = [_store(ctx, "presenter_poster", poster.read_bytes(), synthetic=True, derived_from=(sha,),
                     label="presenter clip poster frame")]
    cues: list[Any] = []
    caps = clip.get("captions_sha256")
    if caps and _SHA.match(str(caps)):
        cues, _errs = subtitles.parse_subtitles(_read(ctx, str(caps)).decode("utf-8", "replace"), "srt")
    if cues:
        assets.append(_store(ctx, "srt", subtitles.render_srt(cues).encode("utf-8"), synthetic=True, text_kind="srt",
                             derived_from=(sha,), label="presenter clip captions (SRT)"))
        assets.append(_store(ctx, "vtt", subtitles.render_vtt(cues, language="en").encode("utf-8"), synthetic=True,
                             text_kind="vtt", derived_from=(sha,), label="presenter clip captions (WebVTT)"))
    checks["captions"] = len(cues)
    failed = [k for k in ("codec_ok", "aspect_ok", "duration_ok") if not checks[k]]
    report = {"kind": "presenter_clip", "video_job_id": p["video_job_id"], "clip_sha256": sha, "checks": checks,
              "valid": not failed, "failed": failed, "clip_synthetic": synthetic, "assets":
              [a.model_dump(mode="json") for a in assets]}
    rep = _store(ctx, "presenter_clip_report", json.dumps(report, sort_keys=True, default=str).encode("utf-8"),
                 synthetic=True, text_kind="json", derived_from=(sha,), label="presenter clip processing report")
    report["report_sha256"] = rep.asset_sha256
    return report, rep.asset_sha256


def _read(ctx: Any, sha: str) -> bytes:
    try:
        return ctx.store.get(ctx.tenant_id, ctx.brand_id, sha)
    except AssetNotFound:
        raise JobFailure("INPUT_ASSET_NOT_FOUND", f"asset {sha[:12]} is not in this tenant/brand store") from None
    except AssetCorrupted:
        raise JobFailure("INPUT_ASSET_CORRUPTED", f"stored bytes of {sha[:12]} do not match the hash") from None


def _validation(ctx: Any, p: dict[str, Any], internal: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    from brain_nexus.media import validation
    from brain_nexus.media.render import engine
    from brain_nexus.media.render.engine import RenderError
    from brain_nexus.media.render.pipelines import _store

    sha = p["asset_sha256"]
    data = _read(ctx, sha)
    rec = ctx.store.head(ctx.tenant_id, ctx.brand_id, sha)
    rules = validation.voiceover_rules() if p["role"] == "voiceover" else validation.youtube_rules(p["format"],
                                                                                                    p["role"])
    rep = validation.validate_media(rec.info, rules).model_dump(mode="json")
    decode: dict[str, Any] = {"requested": bool(p.get("decode")), "ok": None, "error": None}
    if p.get("decode") and rec.info.kind in ("video", "audio"):
        if engine.ffmpeg_path() is None:
            raise JobFailure("RENDERER_UNAVAILABLE", "FFmpeg is not installed on this media worker")
        work = ctx.scratch("validate")
        name = f"in.{rec.info.format if rec.info.format != 'unknown' else 'bin'}"
        (work / name).write_bytes(data)
        try:
            engine.run_ffmpeg(["-v", "error", "-i", name, "-f", "null", "-"], cwd=work, timeout_s=600)
            decode["ok"] = True
        except RenderError as e:
            if "cancelled" in str(e):
                raise
            decode.update(ok=False, error=str(e)[:300])
    out = {"kind": "media_validation", "asset_sha256": sha, "report": rep, "decode": decode, "format": p["format"],
           "role": p["role"]}
    a = _store(ctx, "validation_report", json.dumps(out, sort_keys=True, default=str).encode("utf-8"), synthetic=True,
               text_kind="json", derived_from=(sha,), label=f"media validation report ({p['role']}/{p['format']})")
    out["report_sha256"] = a.asset_sha256
    return out, a.asset_sha256


def _package(ctx: Any, p: dict[str, Any], internal: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    from brain_nexus.agents.central_brain.production_package import build_package
    from brain_nexus.media.render.pipelines import _store

    files: list[dict[str, Any]] = []
    for a in p.get("assets") or []:
        sha = str(a.get("asset_sha256") or "")
        if not _SHA.match(sha):
            raise JobFailure("INPUT_INVALID", "every package asset needs an asset_sha256")
        data = _read(ctx, sha)
        rec = ctx.store.head(ctx.tenant_id, ctx.brand_id, sha)
        mime = a.get("mime_type") or rec.info.mime_type
        role = str(a.get("role") or rec.label or "asset")[:60]
        f = {"role": role, "mime_type": mime, "sha256": sha, "asset_sha256": sha, "bytes": rec.byte_size,
             "width": rec.info.width, "height": rec.info.height, "duration_ms": rec.info.duration_ms,
             "video_codec": rec.info.video_codec, "synthetic": rec.provenance.synthetic, "publish": "BLOCKED"}
        if mime in ("application/x-subrip", "text/vtt") or role in ("srt", "vtt"):
            f["text"] = data.decode("utf-8", "replace")
        files.append(f)
    pkg = build_package(p["content_type"], title=p.get("title", ""), text=p.get("text", ""), files=files,
                        metadata=p.get("metadata"), design=p.get("design"), palette=p.get("palette"),
                        presenter=p.get("presenter"), alt_texts=list(p.get("alt_texts") or []))
    a = _store(ctx, "content_package", json.dumps(pkg, sort_keys=True, default=str).encode("utf-8"), synthetic=True,
               text_kind="json", derived_from=tuple(f["sha256"] for f in files),
               label=f"{p['content_type']} content package")
    return {"kind": "content_package", "package": pkg, "package_sha256": a.asset_sha256}, a.asset_sha256


# ---- Mission 39 lane F --------------------------------------------------------------------------------------------
_PRODUCTION_CODES = {"INPUT_ASSET_NOT_FOUND", "INPUT_ASSET_CORRUPTED", "RENDERER_UNAVAILABLE"}


def _production(ctx: Any, p: dict[str, Any], internal: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """End-to-end production of one format (``media/composer/produce.py``)."""
    from brain_nexus.media.composer.produce import ProductionError, produce

    try:
        out = produce(ctx, p)
    except ProductionError as e:
        code = e.code if e.code in _PRODUCTION_CODES else "INPUT_INVALID"
        raise JobFailure(code, f"{e.code}: {e.message}", details={"code": e.code, **e.details}) from e
    return out, out["primary_sha256"]


def _voiced(ctx: Any, p: dict[str, Any], internal: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    from brain_nexus.media.render import production_b9

    dims = (p["width"], p["height"]) if p.get("width") and p.get("height") else None
    _read(ctx, p["voice_wav_sha256"])  # scope + integrity check first (explicit codes)
    b = production_b9.render_voiced_video(ctx, fmt=p["format"], storyboard=p["storyboard"],
                                          voice_wav_sha256=p["voice_wav_sha256"], cues_srt=p.get("cues_srt"),
                                          bed=p.get("bed", True), dims=dims, fps=p.get("fps"),
                                          burn_in=p.get("burn_in", True), preview=p.get("preview", True))
    return _bundle(b, ("video",))


def _delivery(ctx: Any, p: dict[str, Any], internal: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    from brain_nexus.media.render import delivery

    _read(ctx, p["asset_sha256"])
    if p.get("cut"):
        from brain_nexus.media.creative import film_cut

        try:
            made = film_cut.render(ctx, film_cut.Cut.model_validate(p["cut"]))
        except film_cut.CutRefused as e:
            raise JobFailure("INPUT_INVALID", str(e)) from e
        return {"kind": "film_cut", **made}, made["files"]["video"]
    res = delivery.transcode_delivery(ctx, asset_sha256=p["asset_sha256"], profile_id=p.get("profile_id"))
    if res["status"] not in ("RENDERED", "RENDERED_WITH_ISSUES"):
        code = {"RENDERER_UNAVAILABLE": "RENDERER_UNAVAILABLE", "INPUT_INVALID": "INPUT_INVALID"}.get(res["status"],
                                                                                                     "RENDER_FAILED")
        raise JobFailure(code, str(res.get("reason"))[:500])
    out = {"kind": "delivery_transcode", "status": res["status"], "reason": res["reason"],
           "profile": res["profile"].model_dump(mode="json") if res.get("profile") is not None else None,
           "asset": res["asset"].model_dump(mode="json"), "probe": res.get("probe")}
    return out, out["asset"]["asset_sha256"]


_CREATIVE_CODES = {"INPUT_ASSET_NOT_FOUND", "INPUT_ASSET_CORRUPTED", "RENDERER_UNAVAILABLE"}


def _creative(ctx: Any, p: dict[str, Any], internal: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    """Mission 41 Lane C (operator-approved beyond RC4): layered composition of one stored structured creative brief
    (``media/creative/produce.py``). The brief is re-validated, its digest and scope re-checked; reused layers are
    read hash-verified from this brand's store first. The artwork gateway answer (mock) was obtained by the API through
    the sole gateway and is only replayed from ``internal``: no provider is called here."""
    from pydantic import ValidationError

    from brain_nexus.media.creative import finance as fin
    from brain_nexus.media.creative import language as lang
    from brain_nexus.media.creative.brief import StructuredCreativeBrief, brief_digest
    from brain_nexus.media.creative.produce import CreativeProductionError, produce_brief

    try:
        brief = StructuredCreativeBrief.model_validate(p["brief"])
    except ValidationError as e:
        raise JobFailure("INPUT_INVALID", f"BRIEF_INVALID: {e.error_count()} validation error(s)") from None
    if not brief.brief_sha256 or brief_digest(brief) != brief.brief_sha256:
        raise JobFailure("INPUT_INVALID", "BRIEF_DIGEST_MISMATCH: the brief differs from the stored one")
    if (brief.tenant_id, brief.brand_id) != (ctx.tenant_id, ctx.brand_id):
        raise JobFailure("INPUT_INVALID", "BRIEF_SCOPE_MISMATCH: the brief belongs to another tenant or brand")
    for layers in (p.get("reuse") or {}).values():
        for sha in layers.values():
            _read(ctx, sha)  # scope + integrity of every reused layer first (explicit codes)
    if p.get("video_repair"):
        _read(ctx, p["video_repair"]["prior_manifest_sha256"])  # the prior production of THIS brand, hash-verified
    provider_inputs = list(internal.get("provider_inputs") or [])
    if sorted({str(i.get("asset_sha256")) for i in provider_inputs}) != sorted(p.get("provider_media") or []):
        raise JobFailure("INPUT_INVALID", "PROVIDER_MEDIA_MISMATCH: the job's provider media was not authorized")
    try:
        with lang.given(internal.get("notices") or []):  # what the API found in force when it gave the job
            out = produce_brief(ctx, brief, aspects=tuple(p.get("aspects") or ()) or None, scale=int(p.get("scale") or 1),
                                artwork_results=internal.get("artwork"), burn_in=bool(p.get("burn_in", True)),
                                overrides=p.get("overrides") or None, reuse=p.get("reuse") or None,
                                only_layers=p.get("only_layers") or None, video_repair=p.get("video_repair"),
                                provider_inputs=provider_inputs, require_real=bool(internal.get("require_real")),
                                brand_name=str(internal.get("brand_name") or ""), brand_logo=internal.get("brand_logo"))
    except CreativeProductionError as e:
        code = e.code if e.code in _CREATIVE_CODES else "INPUT_INVALID"
        raise JobFailure(code, f"{e.code}: {e.message}", details={"code": e.code, **e.details}) from None
    except fin.CalculationRefused as e:
        raise JobFailure("INPUT_INVALID", f"{e.code}: {e.message}", details={"code": e.code}) from None
    if p.get("repair_of"):
        out["repair_of"] = p["repair_of"]
    return out, out["primary_sha256"]


HANDLERS: dict[str, Callable[[Any, dict[str, Any], dict[str, Any]], tuple[dict[str, Any], str | None]]] = {
    "video_render": _video, "audio_voiceover": _voiceover, "subtitles": _subtitles, "image_static": _image,
    "carousel": _carousel, "presenter_timeline": _timeline, "presenter_clip": _presenter_clip,
    "media_validation": _validation, "content_package": _package,
    "production_render": _production, "voiced_video": _voiced, "delivery_transcode": _delivery,
    "creative_render": _creative}


def run_handler(job_type: str, params: dict[str, Any], internal: dict[str, Any], ctx: Any,
                progress: Callable[[str, int], None]) -> tuple[dict[str, Any], str | None]:
    if job_type not in HANDLERS:
        raise JobFailure("UNKNOWN_JOB_TYPE", job_type)
    p = PARAM_MODELS[job_type].model_validate(params).model_dump(mode="json")  # re-validated on the worker
    progress("rendering", 10)
    return HANDLERS[job_type](ctx, p, internal)


def output_digest(result: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(result, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def remove_tree(d: Path) -> None:
    shutil.rmtree(d, ignore_errors=True)


__all__ = ["HANDLERS", "JobFailure", "StagedStore", "commit_record_id", "dir_bytes", "load_commit", "output_digest",
           "remove_tree", "run_handler", "write_commit"]
