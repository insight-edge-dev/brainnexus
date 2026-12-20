"""Media capabilities on STORED assets (final mission fm-4-media, sandbox, pre-T00).

The render pipelines run the media capabilities on what they just rendered. These functions run the same handlers,
through the same Central Brain step engine (``invoke_capability`` -> ``capability_runtime``), on assets already in the
brand-scoped store: an uploaded human edit / recorded voiceover / licensed music file, or an earlier render. Every
input record is built from the stored bytes and the stored provenance; nothing the caller says about rights,
measurements or translations is trusted beyond the typed human-translation record.

* ``encoding_qa``      A22 C063 (W08/W09): container/codec/frame/duration of the stored video vs the PROPOSED profile
* ``audio_qa``         A21 C029 (W08/W09): measured audio (WAV PCM stats) + EBU R128 loudness of the stored file
* ``localize``         A21 C032 (W08/W09): human translations only; a locale without one is HELD; READY tracks are
                       stored as WebVTT sidecars derived from the source asset
* ``audio_clearance``  A43 C030 (W10 exact-version review / W26 policy-change asset impact): the stored provenance of
                       each audio asset (never caller-supplied); unknown / synthetic / expired => BLOCKED (HELD run)
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from brain_nexus.media.inspect import inspect_bytes
from brain_nexus.media.loudness import measure_bytes
from brain_nexus.media.render.pipelines import CapabilityRun, RenderContext, RenderedAsset, _store, invoke_capability
from brain_nexus.media.store import AssetNotFound

_SUFFIX = {"audio/wav": ".wav", "audio/mpeg": ".mp3", "video/mp4": ".mp4"}


class MediaCapabilityResponse(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    capability: Literal["encoding_qa", "audio_qa", "localization", "audio_clearance"]
    workflow_id: str
    status: Literal["COMPLETED", "NEEDS_REVIEW", "HELD", "DENIED", "FAILED"]
    reason: str
    source_assets: tuple[str, ...]
    runs: tuple[CapabilityRun, ...]
    assets: tuple[RenderedAsset, ...] = ()
    synthetic: Literal[True] = True
    publish: Literal["BLOCKED"] = "BLOCKED"
    approval_effect: Literal["NONE"] = "NONE"


class StoredAssetMissing(LookupError):
    pass


class NothingToClear(ValueError):
    pass


def _load(ctx: RenderContext, sha: str) -> tuple[Any, bytes]:
    try:
        rec = ctx.store.head(ctx.tenant_id, ctx.brand_id, sha)
        return rec, ctx.store.get(ctx.tenant_id, ctx.brand_id, sha)  # get() re-verifies the content hash
    except AssetNotFound as e:
        raise StoredAssetMissing(sha) from e


def _resp(capability: Any, wf: str, run: CapabilityRun, srcs: tuple[str, ...],
          assets: tuple[RenderedAsset, ...] = ()) -> MediaCapabilityResponse:
    reason = run.error or ("; ".join(run.warnings) if run.warnings else f"{run.capability_id} {run.status}")
    return MediaCapabilityResponse(capability=capability, workflow_id=wf, status=run.status,  # type: ignore[arg-type]
                                   reason=reason[:500], source_assets=srcs, runs=(run,), assets=assets)


def encoding_qa(ctx: RenderContext, *, asset_sha256: str, fmt: Literal["short_video", "long_video"],
                workflow_id: Literal["W08", "W09"], manifest_duration_ms: int | None = None) -> MediaCapabilityResponse:
    _, data = _load(ctx, asset_sha256)
    info = inspect_bytes(data)
    measured = info.model_dump(mode="json") if info.kind == "video" else None  # not a video => nothing rendered
    run = invoke_capability(ctx, "A22", "C063", workflow_id, {"format": fmt, "measured": measured,
                                                              "manifest_duration_ms": manifest_duration_ms})
    return _resp("encoding_qa", workflow_id, run, (asset_sha256,))


def audio_qa(ctx: RenderContext, *, asset_sha256: str, workflow_id: Literal["W08", "W09"], script: str,
             language: str = "en", max_duration_ms: int | None = None) -> MediaCapabilityResponse:
    _, data = _load(ctx, asset_sha256)
    info = inspect_bytes(data)
    loud = measure_bytes(data, _SUFFIX.get(info.mime_type or "", ".bin")) if info.kind in ("audio", "video") else None
    run = invoke_capability(ctx, "A21", "C029", workflow_id, {
        "tenant_id": ctx.tenant_id, "brand_id": ctx.brand_id, "correlation_id": ctx.correlation_id,
        "voice": {"task_id": f"vo-{asset_sha256[:16]}", "script": script, "language": language},
        "provider_id": "mock", "measured": info.model_dump(mode="json") if info.kind == "audio" else None,
        "max_duration_ms": max_duration_ms, "loudness": None if loud is None else loud.model_dump(mode="json")})
    return _resp("audio_qa", workflow_id, run, (asset_sha256,))


def localize(ctx: RenderContext, *, workflow_id: Literal["W08", "W09"], source_segments: list[dict[str, Any]],
             target_locales: list[str], translations: list[dict[str, Any]], glossary: list[dict[str, Any]],
             source_asset_sha256: str | None = None) -> MediaCapabilityResponse:
    srcs: tuple[str, ...] = ()
    if source_asset_sha256 is not None:
        _load(ctx, source_asset_sha256)
        srcs = (source_asset_sha256,)
    run = invoke_capability(ctx, "A21", "C032", workflow_id, {
        "source_segments": source_segments, "target_locales": target_locales, "translations": translations,
        "glossary": glossary})
    assets = []
    for tr in (run.output or {}).get("tracks", []):
        if tr["status"] == "READY" and tr.get("vtt"):
            assets.append(_store(ctx, f"vtt_{tr['locale']}", tr["vtt"].encode("utf-8"), synthetic=True,
                                 text_kind="vtt", derived_from=srcs,
                                 label=f"captions sidecar (WebVTT, {tr['locale']}, human translation)"))
    return _resp("localization", workflow_id, run, srcs, tuple(assets))


def audio_clearance(ctx: RenderContext, *, workflow_id: Literal["W10", "W26"],
                    items: list[tuple[str, str, str]] | None = None) -> MediaCapabilityResponse:
    """``items``: (asset_sha256, role, title); ``None`` = every stored audio asset of the brand (W26 impact sweep)."""
    if items is None:
        items = [(a.sha256, "music", a.label[:200]) for a in ctx.store.list(ctx.tenant_id, ctx.brand_id)
                 if a.info.kind == "audio"]
    assets = []
    for sha, role, title in items:
        rec, _ = _load(ctx, sha)
        assets.append({"asset_sha256": sha, "role": role, "title": title[:200],
                       "provenance": rec.provenance.model_dump(mode="json")})
    if not assets:
        raise NothingToClear("no stored audio asset to clear in this brand")
    run = invoke_capability(ctx, "A43", "C030", workflow_id, {"use": ctx.use, "as_of": ctx.as_of,
                                                              "assets": assets[:200]})
    return _resp("audio_clearance", workflow_id, run, tuple(a["asset_sha256"] for a in assets[:200]))


def cover_from_concepts(ctx: RenderContext, *, workflow_id: Literal["W08", "W09", "W10"],
                        variant: Literal["16:9", "9:16"], concepts: list[dict[str, Any]],
                        template_id: str | None = None, image_format: Literal["png", "jpeg"] = "jpeg") -> Any:
    """A20 C025 thumbnail / cover concept selection (W08/W09 thumbnails, W10 static/carousel cover) over concepts that
    reference STORED brand-scoped imagery; the selected concept is composed through the brand template. Rights come
    only from the stored provenance (an upload is licence UNKNOWN => not eligible); no eligible concept => nothing is
    rendered (HELD run)."""
    from brain_nexus.media.render.pipelines import RenderBundle
    from brain_nexus.media.render.production_b9 import compose_thumbnail

    items = []
    for c in concepts:
        sha = c.get("asset_sha256")
        it = {"concept_id": c["concept_id"], "headline": c["headline"], "keywords": list(c.get("keywords") or ()),
              "imagery": "brand_template" if sha is None else "stored_asset"}
        if sha is not None:
            rec, _ = _load(ctx, sha)
            it.update(asset_sha256=sha, provenance=rec.provenance.model_dump(mode="json"))
        items.append(it)
    run = invoke_capability(ctx, "A20", "C025", workflow_id, {
        "format": "short_video" if variant == "9:16" else "long_video", "use": ctx.use, "as_of": ctx.as_of,
        "concepts": items})
    sel = (run.output or {}).get("selected_concept_id")
    if sel is None:
        return RenderBundle(kind="thumbnail", workflow_id=workflow_id, status="RENDERED_WITH_ISSUES",
                            reason=f"no eligible concept (A20 C025 {run.status}): nothing rendered"
                            + (f"; {run.error}" if run.error else ""), capability_runs=(run,))
    chosen = next(x for x in items if x["concept_id"] == sel)
    b = compose_thumbnail(ctx, headline=chosen["headline"], variant=variant, base_sha256=chosen.get("asset_sha256"),
                          template_id=template_id, image_format=image_format)
    return b.model_copy(update={"workflow_id": workflow_id, "capability_runs": (run,),
                                "checks": {**b.checks, "selected_concept_id": sel}})


__all__ = ["MediaCapabilityResponse", "cover_from_concepts", "NothingToClear", "StoredAssetMissing", "audio_clearance", "audio_qa", "encoding_qa", "localize"]
