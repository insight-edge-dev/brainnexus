"""Presenter (avatar) video segments for Content Studio and the W08/W09 pipelines (2026-12-21 office HeyGen lane).

Gateway only: ``video_tasks.prepare_avatar_video`` builds the request, ``pipelines._submit`` sends it through the bound
``ProviderGateway`` (``./dev.sh`` sandbox: the mock answers with a synthetic ``mock://`` video reference; ``heygen`` is
refused until every owner/billing/GO record exists, or HELD without recorded avatar consent). A NON-synthetic answer
with a bound asset reader is ingested with provenance (rights UNKNOWN => publish BLOCKED), exactly like provider
images. A presenter clip is a *segment*: the local FFmpeg pipeline still assembles, captions and validates the final
video; nothing here publishes or approves anything.

RC4 mapping: tool tag "HeyGen pilot" on A19 C052 (W08 long-form); W09 Shorts (C051) lists no HeyGen tool, so a
``short_presenter`` use is offered only as an owner-selectable format (consent must name the use explicitly).
"""

from __future__ import annotations

import json
from typing import Any

from brain_nexus.media import provider_assets as pa
from brain_nexus.media import video_tasks
from brain_nexus.media.render.pipelines import RenderContext, _submit

PRESENTER_WORKFLOWS = ("W08", "W09")


def _increment(environ: Any = None) -> int:
    """Billing increment from the heygen section of the provider config (default 60 s, the conservative bound)."""
    try:
        from brain_nexus.connectors.provider_setup import provider_config_path

        path = provider_config_path(environ)
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        inc = ((data.get("providers") or {}).get("heygen") or {}).get("billing_increment_s", 60)
        return inc if isinstance(inc, int) and not isinstance(inc, bool) and 1 <= inc <= 60 else 60
    except (OSError, ValueError):
        return 60


def _consents() -> dict[str, video_tasks.AvatarConsent]:
    from brain_nexus.config.environment import REPO_ROOT

    return video_tasks.load_consents(REPO_ROOT / ".local" / "heygen_avatars.json")


def generate_presenter_video(ctx: RenderContext, task: video_tasks.AvatarVideoTask, *, provider_id: str = "mock",
                             workflow_id: str | None = None,
                             consents: dict[str, video_tasks.AvatarConsent] | None = None) -> dict[str, Any]:
    if workflow_id is not None and workflow_id not in PRESENTER_WORKFLOWS:
        raise ValueError(f"presenter segments are offered for {', '.join(PRESENTER_WORKFLOWS)} only")
    increment = _increment()
    try:
        cons = consents if consents is not None else ({} if provider_id == "mock" else _consents())
    except ValueError:
        cons = {}  # an invalid registry is treated as no consent (fail closed)
    prep = video_tasks.prepare_avatar_video(task, tenant_id=ctx.tenant_id, brand_id=ctx.brand_id,
                                            correlation_id=ctx.correlation_id, provider_id=provider_id,
                                            consents=cons, billing_increment_s=increment)
    bound = prep.request.options.get("max_duration_s") if prep.request is not None else None
    res = _submit(ctx, prep, "video")
    base = {**res, "workflow_id": workflow_id, "bound_seconds": bound, "billing_increment_s": increment,
            "consent_required": provider_id != "mock", "provider_generated_video": False, "ingested": None,
            "asset_is_mock": False, "publish": "BLOCKED", "approval_effect": "NONE"}
    asset = res.get("asset")
    if prep.status == "HELD":
        return {**base, "decision": "HOLD", "presented_as": f"held before any request: {prep.reason}",
                "synthetic": True}
    if not asset:
        return {**base, "presented_as": "no asset (request prepared, refused or failed)", "synthetic": True}
    if res.get("synthetic", True):
        return {**base, "asset_is_mock": True, "synthetic": True,
                "presented_as": "reference only (mock/synthetic answer; no video was generated)"}
    if ctx.asset_reader is None:
        return {**base, "synthetic": False, "decision": "HOLD",
                "presented_as": "provider video not ingested: no asset reader bound (ASSET_READER_MISSING)"}
    from brain_nexus.connectors.provider_types import MediaAssetRef

    try:
        ing = pa.ingest_gateway_asset(ctx.store, ctx.tenant_id, ctx.brand_id, MediaAssetRef.model_validate(asset),
                                      ctx.asset_reader, as_of=ctx.as_of, role="provider_presenter_video")
    except (pa.ProviderMediaError, ValueError) as e:
        code = getattr(e, "code", "VALIDATION_FAILED")
        return {**base, "synthetic": False, "presented_as": f"provider video refused: {code}", "error_kind": code}
    return {**base, "provider_generated_video": True, "ingested": ing.model_dump(mode="json"), "synthetic": False,
            "presented_as": "PROVIDER-GENERATED presenter video stored with provenance; rights UNKNOWN => publish "
                            "BLOCKED"}


__all__ = ["generate_presenter_video", "PRESENTER_WORKFLOWS"]
