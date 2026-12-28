"""End-to-end production of one format from a validated script (Mission 39 lane F; sandbox, pre-T00).

``produce(ctx, request)`` is what the ``production_render`` media job runs on a media worker (queue mode) or in the
API process (``inprocess`` development mode); ``produce_dispatch`` picks the place. Every format ends in the same
deliverable set: the media itself, the validation report, the rights manifest (every asset's source, licence, consent
and provider provenance) and a downloadable preview package (zip + manifest + checksums).

Per format:

* ``whatsapp_text``    text update (title, points, CTA, disclosure) validated with ``formats.validate_whatsapp``;
* ``whatsapp_static`` / ``static_post``  one brand-styled still (first chart section as a chart, else a text card);
* ``carousel`` / ``youtube_carousel``    ordered slides (title, one per section, CTA; ``i/N`` marked) inside the
  profile's 3..6 slide bounds, contact sheet and sequence manifest (no native carousel assumed for WhatsApp);
* ``whatsapp_motion`` / ``youtube_short`` / ``youtube_long``  storyboard -> motion scenes -> transitions -> narration
  alignment -> mix + loudness -> subtitles -> final encode -> thumbnail/cover -> poster + low-res preview;
* ``presenter_short`` / ``presenter_long`` the video path with presenter clips in their sections. The presenter audio
  route comes from the provider pipeline: ``external_audio_lipsync`` / ``provider_tts`` take the clip's own audio,
  ``assembly`` lays the narration over the (muted) clip. No output ever claims lip-sync: the HeyGen external-audio
  route is documented by the provider but NOT verified here (mock clips are synthetic placeholders).

No provider is called (narration and presenter clips are already-stored brand assets, e.g. lane E narration from the
sole gateway or mock), nothing is published, every sandbox output is synthetic and publish BLOCKED.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from typing import Any

from brain_nexus.media.composer import checks, compose, motion
from brain_nexus.media.composer import package as pkg
from brain_nexus.media.composer.brand import BrandStyle, resolve_style
from brain_nexus.media.composer.request import NarrationRef, PresenterRef, PresenterRoute, ProductionRequest, SceneMediaRef
from brain_nexus.media.composer.spec import FormatRefused, FormatSpec, spec_for
from brain_nexus.media.composer.storyboard import (
    ProductionScript,
    ProductionStoryboard,
    StoryboardError,
    StoryScene,
    build_storyboard,
    check_chart,
)
from brain_nexus.media.rights import Provenance, rights_decision

_MIME = {"srt": "application/x-subrip", "vtt": "text/vtt", "json": "application/json", "txt": "text/plain",
         "zip": "application/zip"}


class ProductionError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.details = code, message[:600], details or {}


def presenter_route_for(selection: Any) -> dict[str, Any]:
    """The presenter audio route of a resolved ``provider_pipeline.ProviderPipeline`` (or its JSON). Deterministic."""
    sel = selection.model_dump(mode="json") if hasattr(selection, "model_dump") else dict(selection or {})
    route = sel.get("presenter_audio") or "provider_tts"
    if sel.get("presenter") in (None, "none"):
        route = "assembly"
    return {"route": route, "presenter": sel.get("presenter"), "narration": sel.get("narration"),
            "clip_audio": route in ("external_audio_lipsync", "provider_tts"),
            "narration_over_clip": route == "assembly",
            # never a claim: the provider documents lip-sync for supplied audio; nothing here verifies it
            "lip_sync_claimed": False,
            "lip_sync_note": ("provider-documented external-audio lip-sync route (HeyGen v3 audio_asset_id); NOT "
                              "verified in the sandbox" if route == "external_audio_lipsync" else
                              "presenter voice from the provider's own TTS" if route == "provider_tts" else
                              "narration + FFmpeg assembly over the presenter visuals: NO lip-sync")}


# ---- storage + rights ------------------------------------------------------------------------------------------
class _Out:
    def __init__(self, ctx: Any, synthetic: bool, refs: tuple[str, ...], *, parents: tuple[str, ...] = (),
                 marks: tuple[str, ...] = ()):
        self.ctx, self.synthetic, self.refs = ctx, synthetic, refs
        self.marks = marks  # what every output has to carry for good, e.g. a wording nobody has approved
        self.parents = parents  # sha256 of the provider media every output is made from (creative productions)
        self.assets: list[dict[str, Any]] = []
        self.inputs: list[dict[str, Any]] = []
        self.used_as: dict[str, Provenance] = {}  # sha256 of an output: what it is in this piece

    def origin(self, rec: Any, prov: Provenance) -> Provenance:
        """What a file is in this piece. The store keeps one record for the same bytes, the first one. A practice piece that
        draws again what a real piece once drew has still made practice: its own origin counts, and the record stays as it is.
        Only our own drawings are meant. What a provider, a client or a licence gave keeps its origin in every piece, and
        bytes first stored as practice never become real."""
        stored: Provenance = rec.provenance
        return prov if prov.synthetic and not stored.synthetic and stored.source == "sandbox_rendered" else stored

    def put(self, role: str, data: bytes, *, label: str, derived: tuple[str, ...] = (), kind: str | None = None,
            extra: dict[str, Any] | None = None) -> dict[str, Any]:
        # a layer may be shared with other pieces (the same bytes): only finished files carry the marks
        marks = () if role.startswith("layer:") else self.marks
        derived_all = tuple(dict.fromkeys([*marks, *derived, *self.parents, *(f"ref:{r}" for r in self.refs)]))[:120]
        prov = Provenance(source="synthetic" if self.synthetic else "sandbox_rendered",
                          license_status="SYNTHETIC" if self.synthetic else "UNKNOWN", synthetic=self.synthetic,
                          derived_from=derived_all, recorded_by=str(self.ctx.recorded_by)[:120])
        rec = self.ctx.store.put(self.ctx.tenant_id, self.ctx.brand_id, data, prov, label=label[:200])
        here = self.used_as[rec.sha256] = self.origin(rec, prov)
        a = {"role": role, "asset_sha256": rec.sha256, "mime_type": _MIME.get(kind or "", rec.info.mime_type
                                                                               or "application/octet-stream"),
             "bytes": rec.byte_size, "width": rec.info.width, "height": rec.info.height,
             "duration_ms": rec.info.duration_ms, "video_codec": rec.info.video_codec,
             "audio_codec": rec.info.audio_codec, "label": rec.label, "synthetic": here.synthetic,
             "publish_status": "BLOCKED", **(extra or {})}
        self.assets.append(a)
        return a

    def add_input(self, role: str, sha: str, rec: Any, consent: dict[str, Any]) -> None:
        self.inputs.append({"role": role, "asset_sha256": sha, "provenance": rec.provenance, "consent": consent,
                            "mime_type": rec.info.mime_type})


def rights_manifest(out: _Out, *, as_of: str, use: str, inherited: bool = False) -> dict[str, Any]:
    """One record per output AND per input asset: source, licence, consent, provider provenance and the
    deterministic per-use rights decision. Anything not provably cleared is BLOCKED. ``inherited``: every real input is
    cleared for ``use`` by a human decision, so the non-synthetic outputs made from them are too (Mission 42)."""
    recs: list[dict[str, Any]] = []
    for i in out.inputs:
        p: Provenance = i["provenance"]
        d = rights_decision(i["asset_sha256"], p, use=use, as_of=as_of)
        recs.append({"asset_sha256": i["asset_sha256"], "role": i["role"], "direction": "input",
                     "source": p.source, "license_status": p.license_status, "license_evidence_ref":
                     p.license_evidence_ref, "synthetic": p.synthetic, "provider_id": p.provider_id,
                     "request_id": p.request_id, "consent": i["consent"],
                     "derived_from": list(p.derived_from)[:40], "decision": d.model_dump(mode="json")})
    for a in out.assets:
        rec = out.ctx.store.head(out.ctx.tenant_id, out.ctx.brand_id, a["asset_sha256"])
        p = out.used_as.get(a["asset_sha256"], rec.provenance)
        d = rights_decision(a["asset_sha256"], p, use=use, as_of=as_of)
        if inherited and not p.synthetic and p.source == "sandbox_rendered":
            d = d.model_copy(update={"publishable": True, "status": "CLEARED", "reasons": ()})
        recs.append({"asset_sha256": a["asset_sha256"], "role": a["role"], "direction": "output",
                     "source": p.source, "license_status": p.license_status, "license_evidence_ref": None,
                     "synthetic": p.synthetic, "provider_id": p.provider_id, "request_id": p.request_id,
                     "consent": {"status": "INHERITED_FROM_INPUTS"},
                     "derived_from": [x for x in p.derived_from if not x.startswith("ref:")][:40],
                     "source_refs": [x[4:] for x in p.derived_from if x.startswith("ref:")][:40],
                     # the same bytes were first stored by another piece, as something else: said, never hidden
                     "first_stored_as": None if p.synthetic == rec.provenance.synthetic else rec.provenance.source,
                     "decision": d.model_dump(mode="json")})
    return {"schema": "bn.rights_manifest.v1", "use": use, "as_of": as_of, "records": recs,
            "publishable": all(r["decision"]["publishable"] for r in recs) and bool(recs),
            "decided_by": "media.rights.rights_decision (deterministic)", "approval_effect": "NONE"}


def missing_rights(manifest: dict[str, Any], shas: list[str]) -> list[str]:
    have = {r["asset_sha256"] for r in manifest["records"]}
    return [s for s in shas if s not in have]


# ---- helpers ---------------------------------------------------------------------------------------------------
def _even(v: int) -> int:
    return max(2, v - (v % 2))


def _safe(style_safe: dict[str, dict[str, int]], key: str | None, frame: tuple[int, int]) -> dict[str, int]:
    from brain_nexus.media.templates import SafeArea

    raw = style_safe.get(key or "")
    if not raw:
        m = round(min(frame) * 0.066)
        return {"top_px": m, "bottom_px": m, "left_px": m, "right_px": m}
    return SafeArea(**raw).zone(*frame)


def _scene(kind: str, i: int, *, heading: str = "", on_screen: str = "", chart: Any = None, speaker: str = "",
           speaker_title: str = "") -> StoryScene:
    return StoryScene(scene_id=f"x{i:02d}-{kind}", index=i, kind=kind, start_ms=0, duration_ms=3000, narration="",
                      narration_start_ms=None, narration_ms=0, narration_measured=False, section_index=None,
                      heading=heading, on_screen=on_screen, chart=chart, speaker=speaker,
                      speaker_title=speaker_title, transition_in="cut", transition_ms=0)


def _section_scene(sec: Any, i: int) -> StoryScene:
    if sec.kind == "chart" and sec.chart is not None:
        check_chart(sec.chart)
        return _scene("line_chart" if sec.chart.kind == "line" else "bar_chart", i, chart=sec.chart,
                      heading=sec.heading)
    if sec.kind == "quote":
        return _scene("quote", i, on_screen=sec.on_screen or sec.text, speaker=sec.speaker,
                      speaker_title=sec.speaker_title)
    return _scene("kinetic_text", i, heading=sec.heading, on_screen=sec.on_screen or sec.text)


def _jpeg(png: bytes, quality: int = 88) -> bytes:
    import io

    from PIL import Image

    b = io.BytesIO()
    Image.open(io.BytesIO(png)).convert("RGB").save(b, format="JPEG", quality=quality, optimize=True,
                                                    progressive=False)
    return b.getvalue()


def thumbnail(style: BrandStyle, script: ProductionScript, size: tuple[int, int], safe_key: str) -> bytes:
    """Brand-styled YouTube thumbnail / cover (JPEG): primary field, accent stripe, wrapped title, brand name."""
    from brain_nexus.agents.central_brain.skills_longform import THUMBNAIL_PROFILE
    from brain_nexus.agents.central_brain.skills_video import SHORTS_PROFILE

    zone = dict((THUMBNAIL_PROFILE if safe_key == "thumbnail_16x9" else SHORTS_PROFILE)["safe_zone"])
    c = motion.Canvas(size[0], size[1], style, zone, bg="primary")
    x0, y0, x1, y1 = c.box
    c.d.rectangle((x0, y0, x0 + int(14 * c.u), y1), fill=style.rgb("accent"))
    f, lines, px, _fits = motion.fit_text(style, script.title, x1 - x0 - int(40 * c.u), int((y1 - y0) * 0.7),
                                          int(110 * c.u))
    y = y0 + ((y1 - y0) - len(lines) * px * 1.25) / 2
    for ln in lines:
        c.d.text((x0 + int(40 * c.u), y), ln, font=f, fill=motion.hex_on(style))
        y += px * 1.25
    if script.brand_name:
        fb = style.font(max(8, int(36 * c.u)))
        c.d.text((x0 + int(40 * c.u), y1 - int(50 * c.u)), script.brand_name[:40], font=fb,
                 fill=motion.hex_on(style))
    c.mark()
    data = _jpeg(c.png())
    if len(data) > checks.THRESHOLDS["thumbnail_max_bytes"]:
        data = _jpeg(c.png(), quality=70)
    return data


def _whatsapp_text(script: ProductionScript) -> str:
    parts = [f"*{script.title}*"]
    if script.subtitle:
        parts.append(script.subtitle)
    for s in script.sections:
        if s.kind in ("point", "chart"):
            parts.append(f"- {s.text}")
        elif s.kind == "quote":
            parts.append(f'"{s.text}"' + (f" - {s.speaker}" if s.speaker else ""))
        else:
            parts.append(s.text)
    if script.cta:
        parts.append(script.cta)
    return "\n\n".join(parts)


# ---- the pipeline ----------------------------------------------------------------------------------------------
def produce(ctx: Any, req: ProductionRequest | dict[str, Any]) -> dict[str, Any]:
    from brain_nexus.media.render import engine

    r = req if isinstance(req, ProductionRequest) else ProductionRequest.model_validate(req)
    try:
        spec = spec_for(r.format)
    except FormatRefused as e:
        raise ProductionError(e.code, e.message) from e
    try:
        style = resolve_style(ctx.brand_id, r.template_id)
    except LookupError as e:
        raise ProductionError("TEMPLATE_NOT_FOUND", str(e)) from e
    if r.script.language[:2] == "hi":
        from brain_nexus.media.composer import shaped

        if not shaped.available():
            raise ProductionError("HINDI_TEXT_UNAVAILABLE", "the bundled Hindi font or FFmpeg's text filter is missing")
        style = dataclasses.replace(style, language="hi")
    from brain_nexus.media.templates import resolve_template

    safe_areas = resolve_template(ctx.brand_id, r.template_id).safe_areas
    narr = {n.section_index: n for n in r.narration}
    pres = {p.section_index: p for p in r.presenter_clips}
    media = {m.section_index: m for m in r.scene_media}
    if media and spec.kind != "video":
        raise ProductionError("INPUT_INVALID", f"{spec.key} is not a video: it takes no scene media")
    for k in media:
        if k < len(r.script.sections) and r.script.sections[k].kind in ("presenter", "chart"):
            raise ProductionError("INPUT_INVALID", f"section {k} is a {r.script.sections[k].kind}: it takes no scene media")
    for k in list(narr) + list(pres) + list(media):
        if k >= len(r.script.sections):
            raise ProductionError("INPUT_INVALID", f"section index {k} is outside the script")
    for k, p in pres.items():
        if r.script.sections[k].kind != "presenter":
            raise ProductionError("INPUT_INVALID", f"presenter clip for section {k}, which is not a presenter section")
    inputs_synthetic = []
    out_refs = tuple(dict.fromkeys([*r.script.source_refs, *(x for s in r.script.sections for x in s.source_refs),
                                    *(s.chart.source_ref for s in r.script.sections if s.chart),
                                    *(f"voice_consent:{n.voice_id}" for n in r.narration if n.voice_id),
                                    *(n.consent_ref for n in r.narration if n.consent_ref),
                                    *(f"presenter_consent:{p.avatar_id}" for p in r.presenter_clips if p.avatar_id)]))
    # inputs: read through the scope-checked store (another tenant/brand's hash is never found)
    loaded: dict[str, bytes] = {}
    in_recs: list[tuple[str, str, Any, dict[str, Any]]] = []
    for role, refs in (("narration", list(narr.values())), ("presenter_clip", list(pres.values())),
                       ("scene_media", list(media.values()))):
        for ref in refs:
            try:
                data = ctx.store.get(ctx.tenant_id, ctx.brand_id, ref.asset_sha256)
                rec = ctx.store.head(ctx.tenant_id, ctx.brand_id, ref.asset_sha256)
            except Exception as e:  # noqa: BLE001 - AssetNotFound / AssetCorrupted keep their names
                code = "INPUT_ASSET_CORRUPTED" if type(e).__name__ == "AssetCorrupted" else "INPUT_ASSET_NOT_FOUND"
                raise ProductionError(code, f"{role} asset {ref.asset_sha256[:12]} unavailable in this brand") from e
            loaded[ref.asset_sha256] = data
            synthetic_in = bool(rec.provenance.synthetic)
            inputs_synthetic.append(synthetic_in)
            if role == "narration":
                consent = ({"status": "NOT_APPLICABLE_SYNTHETIC"} if synthetic_in else
                           {"status": "CHECKED_AT_GENERATION_BY_GATEWAY", "voice_id": ref.voice_id,
                            "consent_ref": ref.consent_ref})
            elif role == "scene_media":
                consent = {"status": "NOT_APPLICABLE_NO_PERSON"}
                if not (rec.info.mime_type or "").startswith(("image/png", "image/jpeg", "video/mp4")):
                    raise ProductionError("INPUT_INVALID", f"{rec.info.mime_type} cannot be shown behind a section")
            else:
                consent = ({"status": "NOT_APPLICABLE_SYNTHETIC"} if synthetic_in else
                           {"status": "CHECKED_AT_SUBMISSION_BY_GATEWAY", "avatar_id": ref.avatar_id,
                            "video_job_id": ref.video_job_id})
            in_recs.append((role, ref.asset_sha256, rec, consent))
    synthetic = (not style.brand_approved) or any(inputs_synthetic)
    out = _Out(ctx, synthetic, out_refs)
    for role, sha, rec, consent in in_recs:
        out.add_input(role, sha, rec, consent)
    meta: dict[str, Any] = {"format": spec.key, "platform": spec.platform, "spec_status": spec.status,
                            "content_type": spec.content_type, "workflow_id": spec.workflow_id,
                            "script_id": r.script.script_id, "script_sha256": r.script.sha256(),
                            "brand_style": style.record()}
    try:
        if spec.kind == "text":
            result = _produce_text(ctx, r, spec, out)
        elif spec.kind == "image":
            result = _produce_image(ctx, r, spec, style, safe_areas, out)
        elif spec.kind == "carousel":
            result = _produce_carousel(ctx, r, spec, style, safe_areas, out)
        else:
            if engine.ffmpeg_path() is None:
                raise ProductionError("RENDERER_UNAVAILABLE", "FFmpeg is not available on this worker")
            result = _produce_video(ctx, r, spec, style, safe_areas, out, loaded, narr, pres)
    except StoryboardError as e:
        raise ProductionError(e.code, e.message, e.details) from e
    finally:
        ctx.cleanup() if hasattr(ctx, "cleanup") else None
    # rights manifest (every asset, inputs included) -> stored -> must cover every output
    rm = rights_manifest(out, as_of=ctx.as_of, use=spec.use)
    gap = missing_rights(rm, [a["asset_sha256"] for a in out.assets])
    if gap:
        raise ProductionError("RIGHTS_RECORD_MISSING", f"{len(gap)} asset(s) without a rights record")
    rm_asset = out.put("rights_manifest", json.dumps(rm, sort_keys=True, default=str).encode("utf-8"),
                       label=f"{spec.key} rights manifest", kind="json",
                       derived=tuple(a["asset_sha256"] for a in out.assets))
    verdicts = [v.get("verdict") for v in result["validation"].values() if isinstance(v, dict)]
    status = ("FAILED_VALIDATION" if "FAIL" in verdicts or "INVALID" in verdicts else
              "PRODUCED_WITH_FLAGS" if any(v in ("PASS_WITH_FLAGS", "VALID_WITH_PENDING_LIMITS") for v in verdicts)
              else "PRODUCED")
    val_asset = out.put("validation_report", json.dumps(result["validation"], sort_keys=True, default=str)
                        .encode("utf-8"), label=f"{spec.key} final validation report", kind="json",
                        derived=(result["primary_sha256"],))
    package_info = None
    if r.preview_package:
        files = []
        for a in out.assets:
            data = ctx.store.get(ctx.tenant_id, ctx.brand_id, a["asset_sha256"])  # hash-verified read
            ext = {"video/mp4": "mp4", "image/png": "png", "image/jpeg": "jpg", "audio/wav": "wav",
                   "application/x-subrip": "srt", "text/vtt": "vtt", "application/json": "json",
                   "text/plain": "txt"}.get(a["mime_type"], "bin")
            files.append({"name": f"{a['role']}.{ext}", "role": a["role"], "mime_type": a["mime_type"],
                          "data": data, "sha256": a["asset_sha256"], "bytes": a["bytes"]})
        zbytes, manifest = pkg.build_package(files, {**meta, "status": status, "synthetic": synthetic,
                                                     "storyboard_sha256": result.get("storyboard_sha256"),
                                                     "rights_publishable": rm["publishable"],
                                                     "validation": {k: (v or {}).get("verdict") for k, v in
                                                                    result["validation"].items()}})
        z = out.put("preview_package", zbytes, label=f"{spec.key} preview package (zip)", kind="zip",
                    derived=tuple(a["asset_sha256"] for a in out.assets))
        package_info = {"asset_sha256": z["asset_sha256"], "bytes": z["bytes"],
                        "verify": pkg.verify_package(zbytes), "files": len(manifest["files"])}
    return {"kind": "production", **meta, "status": status, "primary_sha256": result["primary_sha256"],
            "assets": out.assets, "inputs": [{"role": i["role"], "asset_sha256": i["asset_sha256"],
                                              "synthetic": i["provenance"].synthetic} for i in out.inputs],
            "validation": result["validation"], "validation_report_sha256": val_asset["asset_sha256"],
            "rights_manifest_sha256": rm_asset["asset_sha256"], "rights_publishable": rm["publishable"],
            "package": package_info, **{k: v for k, v in result.items() if k not in ("validation",
                                                                                       "primary_sha256")},
            "synthetic": synthetic, "publish": "BLOCKED", "approval_effect": "NONE"}


def _produce_text(ctx: Any, r: ProductionRequest, spec: FormatSpec, out: _Out) -> dict[str, Any]:
    from brain_nexus.publishing.platforms.formats import WhatsAppUpdate, validate_whatsapp

    text = _whatsapp_text(r.script)
    v = validate_whatsapp(WhatsAppUpdate(text=text)).model_dump(mode="json")
    a = out.put("whatsapp_text", text.encode("utf-8"), label="WhatsApp text update", kind="txt")
    return {"primary_sha256": a["asset_sha256"], "text": text, "validation": {"text": v}}


def _produce_image(ctx: Any, r: ProductionRequest, spec: FormatSpec, style: BrandStyle, safe_areas: dict,
                   out: _Out) -> dict[str, Any]:
    frame = (_even(int(spec.width or 0) // r.scale), _even(int(spec.height or 0) // r.scale))
    safe = _safe(safe_areas, spec.safe_area_key, frame)
    chart_sec = next((s for s in r.script.sections if s.kind == "chart"), None)
    if chart_sec is not None:
        sc = _section_scene(chart_sec, 0)
    else:
        first = next((s for s in r.script.sections if s.kind in ("hook", "point")), r.script.sections[0])
        sc = _scene("kinetic_text", 0, heading=r.script.title, on_screen=first.on_screen or first.text)
    png = motion.still(sc, style, frame, safe)
    a = out.put("static_image", png, label=f"{spec.key} {frame[0]}x{frame[1]} brand-styled still")
    v = checks.validate_image(png, frame=frame, max_bytes=5_000_000)
    return {"primary_sha256": a["asset_sha256"], "validation": {"image": v}, "frame": list(frame)}


def _produce_carousel(ctx: Any, r: ProductionRequest, spec: FormatSpec, style: BrandStyle, safe_areas: dict,
                      out: _Out) -> dict[str, Any]:
    from brain_nexus.media.render.production import _contact_sheet

    frame = (_even(int(spec.width or 0) // r.scale), _even(int(spec.height or 0) // r.scale))
    safe = _safe(safe_areas, spec.safe_area_key, frame)
    scenes = [_scene("intro", 0, heading=r.script.title, on_screen=r.script.subtitle or r.script.brand_name)]
    scenes += [_section_scene(s, i + 1) for i, s in enumerate(r.script.sections) if s.kind != "disclosure"]
    disclosure = " ".join(s.text for s in r.script.sections if s.kind == "disclosure")
    scenes.append(_scene("outro", len(scenes), heading=r.script.cta or r.script.title,
                         on_screen=(disclosure or r.script.brand_name)[:200]))
    n = len(scenes)
    if n > spec.max_slides:
        raise ProductionError("SCRIPT_TOO_LONG_FOR_FORMAT", f"{n} slides exceed the {spec.key} maximum "
                              f"{spec.max_slides} (never truncated)")
    if n < spec.min_slides:
        raise ProductionError("SCRIPT_TOO_SHORT_FOR_FORMAT", f"{n} slides below the {spec.key} minimum "
                              f"{spec.min_slides}")
    slides, assets, vals = [], [], []
    for i, sc in enumerate(scenes):
        c = motion.Canvas(frame[0], frame[1], style, safe)
        motion.PAINTERS[sc.kind](c, sc, sc.duration_ms * 4)
        c.mark()
        fnum = style.font(max(8, int(30 * c.u)))
        lab = f"{i + 1}/{n}"
        x0, y0, x1, _y1 = c.box
        c.d.text((x1 - fnum.getlength(lab), y0), lab, font=fnum, fill=style.rgb("secondary"))
        png = c.png()
        slides.append(png)
        a = out.put(f"slide_{i + 1}", png, label=f"{spec.key} slide {i + 1}/{n}")
        assets.append(a)
        vals.append(checks.validate_image(png, frame=frame, max_bytes=5_000_000))
    sheet = out.put("contact_sheet", _contact_sheet(slides), label=f"{spec.key} contact sheet",
                    derived=tuple(a["asset_sha256"] for a in assets))
    seq = {"schema": "bn.carousel_sequence.v1", "format": spec.key, "platform": spec.platform,
           "delivery": ("ordered image sequence (1/N ... N/N); no native carousel assumed" if spec.platform ==
                        "whatsapp" else "ordered image set"), "slides": [
               {"order": i + 1, "asset_sha256": a["asset_sha256"], "kind": scenes[i].kind} for i, a in
               enumerate(assets)], "contact_sheet_sha256": sheet["asset_sha256"]}
    m = out.put("sequence_manifest", json.dumps(seq, sort_keys=True).encode("utf-8"),
                label=f"{spec.key} sequence manifest", kind="json", derived=tuple(a["asset_sha256"] for a in assets))
    verdict = "FAIL" if any(v["verdict"] == "FAIL" for v in vals) else "PASS"
    return {"primary_sha256": m["asset_sha256"], "slides": n, "frame": list(frame),
            "validation": {"slides": {"verdict": verdict, "per_slide": vals}}}


def _produce_video(ctx: Any, r: ProductionRequest, spec: FormatSpec, style: BrandStyle, safe_areas: dict,
                   out: _Out, loaded: dict[str, bytes], narr: dict[int, NarrationRef],
                   pres: dict[int, PresenterRef]) -> dict[str, Any]:
    from brain_nexus.media.render import engine
    from brain_nexus.media.render import video as rvideo

    route = presenter_route_for({"presenter_audio": r.presenter_route, "presenter": "mock" if pres else "none"}) \
        if spec.presenter else None
    frame = (_even(int(spec.width or 0) // r.scale), _even(int(spec.height or 0) // r.scale))
    fps = int(r.fps or spec.fps or 30)
    safe = _safe(safe_areas, spec.safe_area_key, frame)
    band = compose.caption_band(frame, safe, burn_in=r.burn_in)
    if band is not None:  # the scenes keep the caption strip free
        safe = {**safe, "bottom_px": safe["bottom_px"] + band.reserve_px}
    work = ctx.scratch(f"prod-{spec.key}")
    # measured durations (FFmpeg probe of the actual stored bytes) drive the scene budgets
    narration_ms: dict[int, int] = {}
    files: dict[int, Any] = {}
    for k, n in narr.items():
        ext = ".mp3" if loaded[n.asset_sha256][:3] == b"ID3" or loaded[n.asset_sha256][:2] == b"\xff\xfb" else ".wav"
        p = work / f"narr_{k:02d}{ext}"
        p.write_bytes(loaded[n.asset_sha256])
        pi = engine.probe(p)
        if not pi.duration_ms:
            raise ProductionError("NARRATION_UNREADABLE", f"narration for section {k} has no readable duration")
        narration_ms[k] = pi.duration_ms
        files[k] = p
    clips: dict[int, Any] = {}
    for k, pr in pres.items():
        p = work / f"pres_{k:02d}.mp4"
        p.write_bytes(loaded[pr.asset_sha256])
        pi = engine.probe(p)
        if not pi.duration_ms or pi.video_codec is None:
            raise ProductionError("PRESENTER_CLIP_UNREADABLE", f"presenter clip for section {k} is not a video")
        clips[k] = (p, pi)
        if route and route["clip_audio"]:
            narration_ms[k] = pi.duration_ms  # the clip carries the voice: its scene follows the clip
        elif k not in narration_ms:
            narration_ms[k] = pi.duration_ms
    sb = build_storyboard(r.script, spec, narration_ms=narration_ms, frame=frame, fps=fps)
    sb_asset = out.put("storyboard", json.dumps(sb.model_dump(mode="json"), sort_keys=True).encode("utf-8"),
                       label=f"{spec.key} storyboard {sb.storyboard_sha256[:12]}", kind="json")
    # scenes -> clips -> transitions
    counts = compose.clip_frames(sb)
    scene_clips = []
    behind: dict[int, Any] = {}
    for m in r.scene_media:
        data = loaded[m.asset_sha256]
        ext = "mp4" if data[4:8] == b"ftyp" else "png" if data[:4] == b"\x89PNG" else "jpg"
        behind[m.section_index] = work / f"scene_{m.section_index:02d}.{ext}"
        behind[m.section_index].write_bytes(data)
    for sc, nf in zip(sb.scenes, counts, strict=True):
        clip = clips.get(sc.section_index)[0] if sc.kind == "presenter" and sc.section_index in clips else None
        if sc.kind != "presenter" and sc.section_index in behind:  # the heading stays readable in the lower third
            clip = behind[sc.section_index]
            sc = sc.model_copy(update={"kind": "presenter", "speaker": sc.heading, "speaker_title": ""})
        scene_clips.append(motion.render_scene_clip(sc, style, frame=frame, fps=fps, frames=nf, safe=safe,
                                                    work=work, presenter_clip=clip))
    joined, transitions = compose.join_clips(sb, scene_clips, work)
    # narration alignment + mix
    placements: list[compose.AudioPlacement] = []
    for sc in sb.scenes:
        k = sc.section_index
        if k is None:
            continue
        if sc.kind == "presenter" and k in clips and route and route["clip_audio"]:
            wav = compose.extract_audio(clips[k][0], work, f"clipaudio_{k:02d}")
            placements.append(compose.AudioPlacement(path=wav, start_ms=sc.start_ms, max_ms=sc.duration_ms,
                                                     role="presenter_clip_audio"))
        elif k in files and sc.narration_start_ms is not None:
            placements.append(compose.AudioPlacement(path=files[k], start_ms=sc.narration_start_ms,
                                                     max_ms=sc.start_ms + sc.duration_ms - sc.narration_start_ms,
                                                     sha256=narr[k].asset_sha256))
    bed = None
    if r.music == "synthetic_bed" or not placements:
        from brain_nexus.media.render import audio as raudio

        bed = raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=sb.duration_ms, level_dbfs=-30.0 if placements
                                                       else -20.0))
    mix = compose.mix_audio(sb.duration_ms, placements, work, bed_wav=bed)
    cues, windows = compose.narration_cues(sb)
    from brain_nexus.media import subtitles

    srt = subtitles.render_srt(cues) if cues else ""
    vtt = subtitles.render_vtt(cues, language=r.script.language) if cues else ""
    final, burned = compose.final_encode(sb, joined, mix, work, cues=cues, band=band, brand_id=ctx.brand_id,
                                         language=r.script.language[:2])
    val = checks.validate_video(final, frame=frame, fps=fps, expected_ms=sb.duration_ms,
                                min_ms=spec.min_duration_ms, max_ms=spec.max_duration_ms, srt=srt or None,
                                windows=windows)
    pi = engine.probe(final)
    in_shas = tuple(n.asset_sha256 for n in narr.values()) + tuple(p.asset_sha256 for p in pres.values())
    in_shas += tuple(dict.fromkeys(m.asset_sha256 for m in r.scene_media))
    vid = out.put("video", final.read_bytes(), derived=(sb_asset["asset_sha256"], *in_shas),
                  label=f"{spec.key} {frame[0]}x{frame[1]}@{fps} ({spec.status})",
                  extra={"fps": pi.fps, "pix_fmt": pi.pix_fmt})
    out.put("audio_mix", mix.read_bytes(), label=f"{spec.key} narration mix (loudness normalised)",
            derived=in_shas)
    if srt:
        out.put("srt", srt.encode("utf-8"), label="subtitles (SRT, narration-timed)", kind="srt",
                derived=(vid["asset_sha256"],))
        out.put("vtt", vtt.encode("utf-8"), label="subtitles (WebVTT, narration-timed)", kind="vtt",
                derived=(vid["asset_sha256"],))
    validation: dict[str, Any] = {"video": val}
    if spec.thumbnail and spec.platform == "youtube":
        key = "thumbnail_16x9" if spec.thumbnail[0] > spec.thumbnail[1] else "thumbnail_9x16"
        th = thumbnail(style, r.script, spec.thumbnail, key)
        out.put("thumbnail", th, label=f"{spec.key} thumbnail {spec.thumbnail[0]}x{spec.thumbnail[1]}",
                derived=(vid["asset_sha256"],))
        validation["thumbnail"] = checks.validate_thumbnail(th, "long_video" if key == "thumbnail_16x9"
                                                            else "short_video")
    poster = rvideo.poster_frame(final, at_ms=min(sb.scenes[0].duration_ms + 200, max(0, sb.duration_ms - 100)))
    out.put("poster", poster.read_bytes(), label="poster frame (PNG)", derived=(vid["asset_sha256"],))
    low = rvideo.low_res_preview(final, max_side=min(360, max(frame)))
    out.put("preview", low.read_bytes(), label="low-res preview (MP4)", derived=(vid["asset_sha256"],))
    return {"primary_sha256": vid["asset_sha256"], "validation": validation, "frame": list(frame), "fps": fps,
            "duration_ms": sb.duration_ms, "storyboard_sha256": sb.storyboard_sha256,
            "storyboard_asset_sha256": sb_asset["asset_sha256"], "scenes": [
                {"scene_id": s.scene_id, "kind": s.kind, "start_ms": s.start_ms, "duration_ms": s.duration_ms,
                 "transition_in": s.transition_in, "narration_ms": s.narration_ms,
                 "narration_measured": s.narration_measured} for s in sb.scenes],
            "narration_aligned": sb.narration_aligned, "transitions": transitions, "burned_in_subtitles": burned,
            "cues": len(cues), "presenter": route, "audio_placements": [
                {"role": p.role, "start_ms": p.start_ms, "max_ms": p.max_ms} for p in placements]}


# ---- dispatch (queue mode -> media worker) --------------------------------------------------------------------
def produce_dispatch(ctx: Any, req: ProductionRequest | dict[str, Any], *,
                     idempotency_key: str | None = None) -> dict[str, Any]:
    """``queue`` mode: one ``production_render`` media job on a media worker (outputs copied back into ``ctx.store``
    when it is not the shared volume). ``inprocess``: run here."""
    from brain_nexus.media.render import remote

    r = req if isinstance(req, ProductionRequest) else ProductionRequest.model_validate(req)
    if not remote.should_dispatch(ctx):
        return produce(ctx, r)
    params = r.model_dump(mode="json")
    shas = [n.asset_sha256 for n in r.narration] + [p.asset_sha256 for p in r.presenter_clips]
    shas += [m.asset_sha256 for m in r.scene_media]
    res = remote.run_job(ctx, "production_render", params, input_shas=shas, idempotency_key=idempotency_key)
    return res


def storyboard_digest(sb: ProductionStoryboard) -> str:
    return hashlib.sha256(json.dumps(sb.body(), sort_keys=True).encode()).hexdigest()


__all__ = ["NarrationRef", "PresenterRef", "PresenterRoute", "ProductionError", "ProductionRequest", "SceneMediaRef", "missing_rights",
           "presenter_route_for", "produce", "produce_dispatch", "rights_manifest", "thumbnail"]


# Mission 40 recovery S6A: A43 C030 (W12 step 4 owner; RC4 roleMapping (A43, C030, W12)) clears the audio muxed into
# the WhatsApp motion video (``whatsapp_motion``, the W12 motion format) right after the mix, through the StepEngine
# (one-step plan, pipelines.invoke_capability): every narration input (and a presenter clip that carries the voice)
# and, when one was mixed, the synthetic music bed inside ``audio_mix`` (same condition as _produce_video). The
# persisted run record becomes an output asset before the rights manifest is built, so the manifest and the media
# lifecycle cover it; the result carries ``audio_clearance``. A HELD clearance (anything not provably cleared) never
# changes the preview render, approves or publishes anything. Every other format is unchanged.
_s6a_produce_video_before = _produce_video
S6A_AUDIO_CLEARANCE_FORMATS = ("whatsapp_motion",)


def _s6a_produce_video(ctx: Any, r: ProductionRequest, spec: FormatSpec, style: BrandStyle, safe_areas: dict,
                       out: _Out, loaded: dict[str, bytes], narr: dict[int, NarrationRef],
                       pres: dict[int, PresenterRef]) -> dict[str, Any]:
    result = _s6a_produce_video_before(ctx, r, spec, style, safe_areas, out, loaded, narr, pres)
    mix = next((a for a in out.assets if a["role"] == "audio_mix"), None)
    if spec.key not in S6A_AUDIO_CLEARANCE_FORMATS or spec.workflow_id != "W12" or mix is None:
        return result
    from brain_nexus.media.render.pipelines import invoke_capability

    placements = list(result.get("audio_placements") or [])
    clip_voice = any(p.get("role") == "presenter_clip_audio" for p in placements)
    assets: list[dict[str, Any]] = [
        {"asset_sha256": i["asset_sha256"], "role": "voice", "title": f"{i['role']} input",
         "provenance": i["provenance"].model_dump(mode="json")}
        for i in out.inputs if i["role"] == "narration" or (i["role"] == "presenter_clip" and clip_voice)]
    if r.music == "synthetic_bed" or not placements:
        assets.append({"asset_sha256": mix["asset_sha256"], "role": "music",
                       "title": "synthetic music bed (generated locally, mixed into audio_mix)",
                       "provenance": Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True,
                                                recorded_by="media.render.audio.synthetic_bed").model_dump(
                           mode="json")})
    run = invoke_capability(ctx, "A43", "C030", "W12", {"use": spec.use, "as_of": ctx.as_of, "assets": assets})
    if run.record_sha256:
        rec = ctx.store.head(ctx.tenant_id, ctx.brand_id, run.record_sha256)
        out.assets.append({"role": "capability_run", "asset_sha256": rec.sha256, "mime_type": "application/json",
                           "bytes": rec.byte_size, "width": None, "height": None, "duration_ms": None,
                           "video_codec": None, "audio_codec": None, "label": rec.label,
                           "synthetic": rec.provenance.synthetic, "publish_status": "BLOCKED"})
    o = run.output or {}
    clearance = {"role_id": run.role_id, "capability_id": run.capability_id, "workflow_id": run.workflow_id,
                 "status": run.status, "all_cleared": bool(o.get("all_cleared")), "blocked": list(o.get("blocked", [])),
                 "assets": [{"asset_sha256": a["asset_sha256"], "role": a["role"], "title": a["title"]}
                            for a in assets],
                 "approval": o.get("approval"), "record_sha256": run.record_sha256,
                 "decided_by": "media.rights.rights_decision (deterministic)", "approval_effect": "NONE"}
    return {**result, "audio_clearance": clearance,
            "capability_runs": [*(result.get("capability_runs") or []), run.model_dump(mode="json")]}


_produce_video = _s6a_produce_video
# end S6A
