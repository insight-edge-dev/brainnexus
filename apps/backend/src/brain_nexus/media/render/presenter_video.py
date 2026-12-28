"""Presenter (avatar) video segments for Content Studio and the W08/W09 pipelines (2026-12-21 office HeyGen lane;
durable jobs, sidecars and the mock end-to-end path added by home lane B).

Gateway only: ``video_tasks.prepare_avatar_video`` builds the request, the bound ``ProviderGateway`` executes it
(``./dev.sh`` sandbox: the mock answers; ``heygen`` is refused until every owner/billing/GO record exists, or HELD
without recorded avatar consent). With a database bound, every submission is a durable ``video_jobs`` row
(``media/video_jobs.py``): idempotency per (tenant, brand, provider, script hash, avatar, voice, settings), so a
second identical request returns the first job and never reaches the gateway again.

Outputs:
* real provider answer -> MP4 (+ thumbnail, + SRT when HeyGen returned them) ingested with provider provenance;
  rights UNKNOWN => publish BLOCKED; consent re-checked before use (mid-flight expiry => HELD).
* mock answer -> a locally rendered SYNTHETIC placeholder clip (solid frame + tone, FFmpeg), a synthetic thumbnail
  and SRT captions from the script, stored with ``synthetic: true`` provenance (licence SYNTHETIC). It is a stand-in
  for layout/timing tests only: no avatar, no AI video, never gate evidence. Without FFmpeg the job stays UNCERTAIN
  with ``RENDERER_UNAVAILABLE`` (nothing is fabricated).

A presenter clip is a *segment*: the FFmpeg pipeline still assembles the final video; nothing here publishes or
approves anything. RC4 mapping: tool tag "HeyGen pilot" on A19 C052 (W08 long-form); W09 Shorts (C051) lists no HeyGen
tool, so ``short_presenter`` is an owner-selectable use that the consent record must name explicitly.
"""

from __future__ import annotations

import io
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import text

from brain_nexus.media import provider_assets as pa
from brain_nexus.media import video_jobs as vj
from brain_nexus.media import video_tasks
from brain_nexus.media.render.pipelines import RenderContext

PRESENTER_WORKFLOWS = ("W08", "W09")
MOCK_MAX_CLIP_S = 30  # the synthetic placeholder never renders longer than this (fast tests, honest stand-in)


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


def consents_path() -> Path:
    from brain_nexus.config.environment import REPO_ROOT

    return REPO_ROOT / ".local" / "heygen_avatars.json"


def _consents() -> dict[str, video_tasks.AvatarConsent]:
    return video_tasks.load_consents(consents_path())


def load_consents_safe(provider_id: str, consents: dict[str, video_tasks.AvatarConsent] | None
                       ) -> dict[str, video_tasks.AvatarConsent]:
    if consents is not None:
        return consents
    if provider_id == "mock":
        return {}
    try:
        return _consents()
    except (ValueError, OSError):
        return {}  # an invalid registry is treated as no consent (fail closed)


def consents_for(db: Any, tenant_id: str, brand_id: str, provider_id: str,
                 consents: dict[str, video_tasks.AvatarConsent] | None = None) -> dict[str, video_tasks.AvatarConsent]:
    """What the caller names; otherwise what stands for this brand, withdrawals counted (``studio_library.in_force``). Without the
    records nobody can say whether a consent still stands, so none does."""
    if consents is not None or provider_id == "mock":
        return load_consents_safe(provider_id, consents)
    if db is None:
        return {}
    from brain_nexus.media.studio_library import in_force

    return in_force(db, tenant_id, brand_id)[0]


def cost_bound(gateway: Any, tenant_id: str, brand_id: str, provider_id: str, bound_s: int | None) -> dict[str, Any]:
    """Estimated worst-case cost of one clip: bound seconds x the configured per-second rate. Unknown => null.
    Uses the gateway's own read-only rate lookup (the same one it reserves with); never guesses a price."""
    rate = None
    if gateway is not None and bound_s:
        try:
            from brain_nexus.connectors.mock_adapter import mock_model_for
            from brain_nexus.connectors.provider_types import Operation, ProviderRequest

            probe = ProviderRequest(idempotency_key="media:video:cost-probe", correlation_id="cost-probe",
                                    tenant_id=tenant_id, brand_id=brand_id, provider_id=provider_id,
                                    operation=Operation.VIDEO, input_texts=("x",), max_output_units=bound_s,
                                    options={"avatar_id": "probe", "voice_id": "probe", "max_duration_s": bound_s})
            if provider_id == "mock":
                probe = probe.model_copy(update={"model_id": mock_model_for(Operation.VIDEO)})
            elif getattr(gateway, "route_resolver", None) is not None:
                probe = gateway.route_resolver(probe)
            rate = gateway._rate(probe)  # noqa: SLF001 - read-only lookup
        except Exception:  # noqa: BLE001 - an unknown rate is reported as unknown, never guessed
            rate = None
    micro = video_tasks.cost_bound_microcredits(bound_s, rate) if bound_s else None
    note = ("synthetic mock rate (no spend)" if provider_id == "mock" and micro is not None else
            "bound x configured per-second rate" if micro is not None else
            "PENDING_OWNER: no verified per-second rate (the gateway refuses with COST_UNKNOWN)")
    return {"cost_bound_microcredits": micro, "rate_source": getattr(rate, "source", None), "cost_note": note}


def _clip_estimate(cost: dict[str, Any], bound: int | None) -> dict[str, Any]:
    """``cost_estimate`` of one API call: one clip, so per video == per clip (a multi-clip video: POST .../estimate)."""
    micro = cost.get("cost_bound_microcredits")
    return {"clips": 1, "bound_seconds": bound, "per_clip_microcredits": micro, "per_video_microcredits": micro,
            "basis": cost.get("cost_note")}


def estimate(gateway: Any, tenant_id: str, brand_id: str, provider_id: str, script: str, *, speed: float = 1.0,
             max_clips: int = 3) -> dict[str, Any]:
    """Worst-case cost BEFORE submission, per clip and per generated video, against the approved spend limits.
    Read-only: no provider call, no reservation, no job. Unknown stays unknown (never guessed)."""
    from brain_nexus.media.presenter_script import chunk_limit, chunk_script

    inc = _increment()
    limit = chunk_limit(max_clip_s=video_tasks.DEFAULT_MAX_CLIP_S, speed=speed, billing_increment_s=inc)
    chunks = chunk_script(script, limit)
    clips, note, src = [], "", None
    for i, c in enumerate(chunks):
        b = video_tasks.duration_bound_s(c, speed=speed, billing_increment_s=inc)
        cb = cost_bound(gateway, tenant_id, brand_id, provider_id, b)
        note, src = cb["cost_note"], cb["rate_source"]
        clips.append({"index": i, "chars": len(c), "bound_seconds": b,
                      "cost_bound_microcredits": cb["cost_bound_microcredits"]})
    known = [c["cost_bound_microcredits"] for c in clips if c["cost_bound_microcredits"] is not None]
    per_video = sum(known) if clips and len(known) == len(clips) else None
    per_clip = max(known) if per_video is not None else None
    mock = provider_id == "mock"
    lim = None
    if not mock and gateway is not None:
        try:
            lim = gateway.approved_limit(tenant_id, provider_id)
        except Exception:  # noqa: BLE001 - an unreadable limit is no limit (fail closed below)
            lim = None
    view = {"state": "APPROVED" if lim else "NONE"}
    if lim:
        view.update({k: (int(lim[k]) if lim.get(k) is not None else None)
                     for k in ("per_request_max_microcredits", "per_run_max_microcredits", "daily_max_microcredits",
                               "max_microcredits")})
    blockers: list[str] = []
    if not clips:
        blockers.append("SCRIPT_EMPTY")
    if len(clips) > max_clips:
        blockers.append(f"SCRIPT_TOO_LONG: {len(clips)} clip(s) > {max_clips}")
    if per_video is None:
        blockers.append("COST_UNKNOWN: no verified per-second rate (PENDING_OWNER)")
    if not mock and lim is None:
        blockers.append("NO_APPROVED_SPEND_CAP: no independent billing approval (paid execution OFF)")
    within: bool | None = None
    if lim and per_video is not None and per_clip is not None:
        checks = [(per_clip, view.get("per_request_max_microcredits"), "BUDGET_REQUEST_EXCEEDED"),
                  (per_video, view.get("per_run_max_microcredits"), "BUDGET_RUN_EXCEEDED"),
                  (per_video, view.get("daily_max_microcredits"), "BUDGET_DAILY_EXCEEDED")]
        bad = [code for v, cap, code in checks if cap is not None and v > cap]
        blockers += bad
        within = not bad
    return {"provider_id": provider_id, "clips": clips, "chunk_limit_chars": limit,
            "per_clip_max_microcredits": per_clip, "per_video_microcredits": per_video, "rate_source": src,
            "cost_note": note or "no clip", "spend_limits": view, "within_limits": within, "blockers": blockers,
            "usd_per_video_bound": (round(per_video / 1_000_000, 4) if per_video is not None and not mock else None),
            "sent": False, "synthetic": mock}


# ---- synthetic placeholder (mock path) -------------------------------------------------------------------------
def _sentences(script: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", " ".join(script.split())) if p.strip()]
    return parts or [script.strip()[:2000]]


def synthetic_captions(script: str, duration_ms: int) -> str:
    from brain_nexus.media import subtitles

    parts = _sentences(script)
    total = sum(len(p) for p in parts) or 1
    t, segs = 0, []
    for i, p in enumerate(parts):
        end = duration_ms if i == len(parts) - 1 else min(duration_ms, t + max(500, round(duration_ms * len(p) /
                                                                                          total)))
        segs.append(subtitles.ScriptSegment(text=p[:2000], start_ms=t, end_ms=max(end, t + 1)))
        t = max(end, t + 1)
    return subtitles.render_srt(subtitles.cues_from_script(segs))


def synthetic_thumbnail(w: int, h: int, label: str) -> bytes:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (w, h), (34, 49, 63))
    d = ImageDraw.Draw(img)
    d.rectangle([w // 3, h // 5, 2 * w // 3, 4 * h // 5], outline=(200, 200, 200), width=3)
    d.text((10, 10), "SYNTHETIC PRESENTER PLACEHOLDER (mock)", fill=(240, 240, 240))
    d.text((10, h - 24), label[:80], fill=(200, 200, 200))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def synthetic_clip(ctx: RenderContext, w: int, h: int, seconds: int) -> bytes:
    """Solid frame + low tone MP4 rendered locally (no avatar, no AI). Raises RendererUnavailable without FFmpeg."""
    from brain_nexus.media.render import engine
    from brain_nexus.media.render.ffmpeg_caps import encoder_args

    enc = engine.h264_encoder()
    wd = ctx.scratch("presenter-mock")
    d = str(max(1, seconds))
    engine.run_ffmpeg(["-y", "-f", "lavfi", "-i", f"color=c=0x22313f:s={w}x{h}:r=10:d={d}",
                       "-f", "lavfi", "-i", f"sine=frequency=220:sample_rate=48000:duration={d}",
                       *encoder_args(enc, width=w, height=h, fps=10), "-pix_fmt", "yuv420p",
                       "-c:a", "aac", "-b:a", "48k", "-ac", "1", "-shortest", "-movflags", "+faststart",
                       "-map_metadata", "-1", "-fflags", "+bitexact", "presenter.mp4"], cwd=wd, timeout_s=120)
    return (wd / "presenter.mp4").read_bytes()


def _store_synthetic(ctx: RenderContext, role: str, data: bytes, label: str, *, derived: tuple[str, ...] = ()
                     ) -> str:
    from brain_nexus.media.render.pipelines import _store

    return _store(ctx, role, data, synthetic=True, label=label, derived_from=derived, provider=("mock", None),
                  text_kind="srt" if role == "presenter_captions" else None).asset_sha256


def mock_assets(ctx: RenderContext, task: video_tasks.AvatarVideoTask, duration_ms: int | None) -> dict[str, Any]:
    """Synthetic placeholder clip + thumbnail + captions (stored, hashed, ``synthetic: true``)."""
    from brain_nexus.media.render.engine import RenderError, RendererUnavailable

    vertical = task.aspect_ratio == "9:16"
    w, h = (360, 640) if vertical else (640, 360)
    secs = max(1, min(MOCK_MAX_CLIP_S, int((duration_ms or 1000) / 1000)))
    try:
        mp4 = synthetic_clip(ctx, w, h, secs)
    except (RendererUnavailable, RenderError) as e:
        return {"_uncertain": f"RENDERER_UNAVAILABLE: {str(e)[:160]}"}
    finally:
        ctx.cleanup()
    sha = _store_synthetic(ctx, "provider_presenter_video", mp4, f"SYNTHETIC presenter placeholder {task.task_id}")
    thumb = _store_synthetic(ctx, "presenter_thumbnail", synthetic_thumbnail(w, h, task.task_id),
                             f"SYNTHETIC presenter thumbnail {task.task_id}", derived=(sha,))
    caps = _store_synthetic(ctx, "presenter_captions", synthetic_captions(task.script, secs * 1000).encode(),
                            f"SYNTHETIC presenter captions {task.task_id}", derived=(sha,))
    return {"asset_sha256": sha, "thumbnail_sha256": thumb, "captions_sha256": caps, "duration_ms": secs * 1000,
            "warnings": ["SYNTHETIC_PLACEHOLDER: locally rendered stand-in, no avatar and no AI video"]}


def _reader(ctx: RenderContext, provider_id: str) -> Any:
    if ctx.asset_reader is not None:
        return ctx.asset_reader
    from brain_nexus.media.voice_tasks import gateway_reader

    return gateway_reader(ctx.gateway, provider_id)


def ingest_real(ctx: RenderContext, provider_id: str, asset: dict[str, Any], sidecars: dict[str, Any] | None
                ) -> dict[str, Any]:
    """Ingest a NON-synthetic gateway answer (video + optional thumbnail/SRT refs) with provider provenance."""
    from brain_nexus.connectors.provider_types import MediaAssetRef

    reader = _reader(ctx, provider_id)
    if reader is None:
        return {"_uncertain": "ASSET_READER_MISSING: provider video not ingested (no asset reader bound)"}
    try:
        ing = pa.ingest_gateway_asset(ctx.store, ctx.tenant_id, ctx.brand_id, MediaAssetRef.model_validate(asset),
                                      reader, as_of=ctx.as_of, role="provider_presenter_video")
    except (pa.ProviderMediaError, ValueError, LookupError) as e:
        return {"failure_code": f"INGEST_REFUSED: {getattr(e, 'code', 'VALIDATION_FAILED')}"}
    cols: dict[str, Any] = {"asset_sha256": ing.sha256, "duration_ms": ing.duration_ms,
                            "warnings": list(ing.warnings) + [str(w)[:200] for w in (sidecars or {}).get("warnings")
                                                              or []]}
    for key, col in (("thumbnail", "thumbnail_sha256"), ("captions", "captions_sha256")):
        ref = (sidecars or {}).get(key)
        if not ref:
            continue
        try:
            r = MediaAssetRef.model_validate(ref)
            prov = pa.provider_provenance(pa.ProviderRef(provider_id=str(r.provider_id), model_id=str(r.model_id or "-"),
                                                         request_ref=str(r.request_id or "-")))
            cols[col] = ctx.store.put(ctx.tenant_id, ctx.brand_id, reader(r), prov,
                                      label=f"provider presenter {key}").sha256
        except Exception as e:  # noqa: BLE001 - a sidecar problem is a warning, never a failed render
            cols["warnings"].append(f"{key.upper()}_NOT_STORED: {type(e).__name__}")
    return cols


def _execute(ctx: RenderContext, prep: Any) -> dict[str, Any]:
    """One gateway call (the only path). Returns a redacted summary + the fields the job state machine needs."""
    try:
        out = ctx.gateway.execute(ctx.principal, ctx.principal.scope, prep.request)
    except Exception as e:  # noqa: BLE001 - a refusal or adapter error is recorded, never bypassed
        return {"decision": "ERROR", "reason": f"{type(e).__name__}: {str(e)[:200]}", "asset": None,
                "error_kind": None, "request_id": None, "charge": None, "video_id": None, "sidecars": None,
                "synthetic": True}
    resp, err = out.response, out.error
    return {"decision": out.decision.value, "reason": out.reason,
            "error_kind": err.kind.value if err else None, "charge": err.charge.value if err else None,
            "request_id": str(out.request_id) if out.request_id else None,
            "video_id": (resp.provider_request_ref if resp is not None else None) or (err.provider_request_ref
                                                                                      if err else None),
            "asset": resp.asset.model_dump(mode="json") if resp is not None and resp.asset is not None else None,
            "sidecars": resp.output_json if resp is not None else None,
            "synthetic": True if resp is None else resp.synthetic}


# ---- job-backed submission ---------------------------------------------------------------------------------------
def _select(lock: bool = False) -> Any:
    return text(f"SELECT {vj._COLS} FROM video_jobs WHERE idempotency_key = :k" + (" FOR UPDATE" if lock else ""))  # noqa: SLF001


def job_out(job: dict[str, Any] | None, brand_id: str) -> dict[str, Any] | None:
    """API view of a job: stored columns + preview/download paths (only for stored hashes, never invented)."""
    if job is None:
        return None
    v = vj.view(job) if not isinstance(job.get("job_id"), str) else job
    assert v is not None

    def link(sha: str | None, kind: str) -> str | None:
        return f"/sandbox/v1/creative/assets/{sha}/{kind}?brand_id={brand_id}" if sha else None

    keep = ("job_id", "state", "provider_id", "provider_video_id", "attempt", "task_id", "workflow_id", "run_id",
            "bound_seconds", "cost_bound_microcredits", "gateway_reason", "failure_code", "hold_reason",
            "asset_sha256", "thumbnail_sha256", "captions_sha256", "duration_ms", "warnings", "rights_status",
            "publish_status", "cancel_requested_at", "last_signal", "status_reads", "synthetic", "created_at",
            "updated_at", "completed_at", "consent_expires_on", "avatar_id", "voice_id", "script_chars")
    out = {k: v.get(k) for k in keep}
    out.update({"preview_path": link(v.get("asset_sha256"), "preview"),
                "download_path": link(v.get("asset_sha256"), "download"),
                "thumbnail_path": link(v.get("thumbnail_sha256"), "preview"),
                "captions_path": link(v.get("captions_sha256"), "download")})
    return out


def submit_job(ctx: RenderContext, db: Any, task: video_tasks.AvatarVideoTask, *, provider_id: str,
               workflow_id: str | None, consents: dict[str, video_tasks.AvatarConsent], increment: int,
               retry: bool, actor_id: str, as_of: date | None = None, run_id: str | None = None,
               voice_consents: Any = None) -> dict[str, Any]:
    """Durable, idempotent submission. Returns ``{"job", "gateway", "duplicate", "duplicate_reason", "prep"}``.

    Order: (1) the billable key chain decides duplicate / retry / re-claim BEFORE anything else; (2) consent is
    checked (every path, including retries and re-claims); (3) the key is claimed atomically (``ON CONFLICT DO
    NOTHING``: under parallel identical calls exactly one claims it, the others return the winner's job and never
    reach the gateway); (4) one gateway call; (5) the outcome is mapped by the deterministic state machine."""
    store = vj.VideoJobStore(db)
    base = video_tasks.billable_key(ctx.tenant_id, ctx.brand_id, provider_id, task)
    with db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
        chain = store.chain(conn, base)
    latest = chain[0] if chain else None
    attempt, reclaim = 1, False
    if latest is not None:
        st = latest["state"]
        if st == "FAILED" and retry:
            attempt = int(latest["attempt"]) + 1
        elif st in ("REFUSED", "HELD") and not latest.get("provider_video_id"):
            reclaim, attempt = True, int(latest["attempt"])  # nothing was sent: the same key may be used again
        else:
            why = "the same billable render already exists (no new request)"
            if st == "FAILED":
                why = "the render failed (not charged); pass retry=true for a new attempt (consent is re-checked)"
            return {"job": latest, "duplicate": True, "gateway": None, "prep": None,
                    "duplicate_reason": f"DUPLICATE_{st}: {why}"}
    prep = video_tasks.prepare_avatar_video(task, tenant_id=ctx.tenant_id, brand_id=ctx.brand_id,
                                            correlation_id=ctx.correlation_id, provider_id=provider_id,
                                            consents=consents, billing_increment_s=increment, as_of=as_of,
                                            run_id=run_id, attempt=attempt, voice_consents=voice_consents)
    bound = prep.request.options["max_duration_s"] if prep.request is not None else \
        video_tasks.duration_bound_s(task.script, speed=task.speed, billing_increment_s=increment)
    cost = cost_bound(ctx.gateway, ctx.tenant_id, ctx.brand_id, provider_id, bound)
    consent = consents.get(task.avatar_id) if provider_id != "mock" else None
    key = video_tasks.billable_key(ctx.tenant_id, ctx.brand_id, provider_id, task, attempt=attempt)
    spec = prep.spec_sha256 or video_tasks.script_sha256("|".join([task.avatar_id, task.voice_id, task.script]))
    with db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
        if reclaim:
            row = conn.execute(_select(lock=True), {"k": key}).mappings().first()
            job = dict(row) if row else None
            if job is None or job["state"] not in ("REFUSED", "HELD") or job.get("provider_video_id"):
                return {"job": job, "duplicate": True, "gateway": None, "prep": None,
                        "duplicate_reason": "DUPLICATE_IN_FLIGHT: another caller re-claimed this render"}
            job = store.transition(conn, job, "PREPARED", cause="re-claimed (nothing was sent before)",
                                   actor_id=actor_id, cost_bound_microcredits=cost["cost_bound_microcredits"],
                                   consent_ref=consent.consent_ref if consent else None,
                                   consent_expires_on=consent.expires_on if consent else None,
                                   correlation_id=ctx.correlation_id[:128], run_id=run_id)
        else:
            job = store.insert(conn, tenant_id=ctx.tenant_id, brand_id=ctx.brand_id, provider_id=provider_id, key=key,
                               attempt=attempt, task=task, spec_sha256=spec, bound_s=int(bound),
                               cost_bound=cost["cost_bound_microcredits"], consent=consent, workflow_id=workflow_id,
                               run_id=run_id, correlation_id=ctx.correlation_id, actor_id=actor_id,
                               synthetic=provider_id == "mock")
        if job is None:  # lost the race: the winner's job is the result
            won = conn.execute(_select(), {"k": key}).mappings().first()
            return {"job": dict(won) if won else None, "duplicate": True, "gateway": None, "prep": None,
                    "duplicate_reason": "DUPLICATE_IN_FLIGHT: a concurrent identical request holds this render"}
        if prep.status == "HELD":
            job = store.transition(conn, job, "HELD", cause="held before any request", actor_id=actor_id,
                                   hold_reason=prep.reason[:300])
            return {"job": job, "duplicate": False, "gateway": None, "prep": prep, "cost": cost}
    res = _execute(ctx, prep)
    state = vj.state_for_outcome(res["decision"], res["reason"], request_id=res["request_id"],
                                 error_kind=res["error_kind"], charge=res["charge"], video_id=res["video_id"],
                                 has_asset=bool(res["asset"]))
    cols: dict[str, Any] = {"gateway_reason": str(res["reason"] or "")[:200]}
    if res["video_id"] and provider_id != "mock":
        cols["provider_video_id"] = res["video_id"]
    cause = f"gateway {res['decision']} {res['reason']}"
    if state == "COMPLETED":
        if provider_id != "mock" and (prob := video_tasks.clip_consent_problem(
                task, ctx.brand_id, consents, voice_consents=voice_consents, as_of=as_of)):
            state, cols["hold_reason"] = "HELD", f"MIDFLIGHT_{prob}"[:300]
            cause = "consent no longer in force when the render finished (render recorded, never used)"
        else:
            got = mock_assets(ctx, task, res["asset"].get("duration_ms")) if res["synthetic"] else \
                ingest_real(ctx, provider_id, res["asset"], res["sidecars"])
            if got.get("_uncertain"):
                state, cols["failure_code"] = "UNCERTAIN", got["_uncertain"][:200]
            elif got.get("failure_code"):
                state, cols["failure_code"] = "FAILED", got["failure_code"][:200]
            else:
                cols.update(got)
    elif state in ("FAILED", "UNCERTAIN", "CANCELLED", "REFUSED", "SUBMITTED"):
        cols["failure_code"] = str(res["error_kind"] or res["reason"] or "")[:200] or None
    with db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
        cur = conn.execute(_select(lock=True), {"k": key}).mappings().first()
        job = dict(cur) if cur is not None else job
        if state != "PREPARED" and cur is not None and job["state"] == "PREPARED":
            job = store.transition(conn, job, state, cause=cause[:300], actor_id=actor_id, **cols)
    summary = {k: res[k] for k in ("decision", "reason", "error_kind", "asset", "synthetic")}
    return {"job": job, "duplicate": False, "gateway": summary, "prep": prep, "cost": cost}


_PRESENTED = {
    "HELD": "held: {hold}",
    "REFUSED": "refused before any provider send: {reason}",
    "FAILED": "failed: {failure}",
    "UNCERTAIN": "outcome uncertain: never re-sent; reconcile by provider video id ({failure})",
    "SUBMITTED": "submitted to the provider; not finished within the bounded wait; reconcile by id",
    "PROCESSING": "provider is rendering; reconcile by id",
    "CANCELLED": "cancelled",
    "PREPARED": "in flight (another caller holds this render)",
}


def generate_presenter_video(ctx: RenderContext, task: video_tasks.AvatarVideoTask, *, provider_id: str = "mock",
                             workflow_id: str | None = None,
                             consents: dict[str, video_tasks.AvatarConsent] | None = None, db: Any = None,
                             retry: bool = False, actor_id: str | None = None,
                             run_id: str | None = None, voice_consents: Any = None) -> dict[str, Any]:
    if workflow_id is not None and workflow_id not in PRESENTER_WORKFLOWS:
        raise ValueError(f"presenter segments are offered for {', '.join(PRESENTER_WORKFLOWS)} only")
    increment = _increment()
    cons = consents_for(db, ctx.tenant_id, ctx.brand_id, provider_id, consents)
    common = {"operation": "video", "task_id": task.task_id, "workflow_id": workflow_id,
              "billing_increment_s": increment, "consent_required": provider_id != "mock", "publish": "BLOCKED",
              "approval_effect": "NONE", "used_in_render": False, "ingested": None}
    if ctx.gateway is None or ctx.principal is None or db is None:
        # prepare only: no job, nothing sent
        prep = video_tasks.prepare_avatar_video(task, tenant_id=ctx.tenant_id, brand_id=ctx.brand_id,
                                                correlation_id=ctx.correlation_id, provider_id=provider_id,
                                                consents=cons, billing_increment_s=increment)
        bound = prep.request.options.get("max_duration_s") if prep.request is not None else None
        out = {**common, "prepared": prep.status, "spec_sha256": prep.spec_sha256, "error_kind": None,
               "asset": None, "bound_seconds": bound, "provider_generated_video": False, "asset_is_mock": False,
               "job": None, "duplicate": False, "synthetic": True,
               **cost_bound(ctx.gateway, ctx.tenant_id, ctx.brand_id, provider_id, bound)}
        out["cost_estimate"] = _clip_estimate(out, bound)
        if prep.status == "HELD":
            return {**out, "decision": "HOLD", "reason": prep.reason,
                    "presented_as": f"held before any request: {prep.reason}"}
        return {**out, "decision": "NOT_SENT", "reason": "no gateway bound to this render (request prepared only)",
                "presented_as": "no asset (request prepared only; nothing sent)"}

    r = submit_job(ctx, db, task, provider_id=provider_id, workflow_id=workflow_id, consents=cons,
                   increment=increment, retry=retry, actor_id=actor_id or ctx.recorded_by, run_id=run_id,
                   voice_consents=voice_consents)
    jo = job_out(r["job"], ctx.brand_id) or {}
    gw = r.get("gateway") or {}
    prep = r.get("prep")
    state = jo.get("state")
    synthetic = bool(jo.get("synthetic", True))
    cost = r.get("cost") or {"cost_bound_microcredits": jo.get("cost_bound_microcredits"), "rate_source": None,
                             "cost_note": "from the stored job"}
    if r["duplicate"]:
        decision, reason = ("ALLOW" if state == "COMPLETED" else "HOLD"), r.get("duplicate_reason")
    else:
        decision = gw.get("decision") or ("HOLD" if state == "HELD" else "NOT_SENT")
        reason = gw.get("reason") or (prep.reason if prep is not None else None)
    if state == "COMPLETED":
        presented = ("SYNTHETIC placeholder clip + thumbnail + captions stored (mock; no avatar, no AI video)"
                     if synthetic else "PROVIDER-GENERATED presenter video stored with provenance; rights UNKNOWN "
                                       "=> publish BLOCKED")
    else:
        presented = _PRESENTED.get(state or "", "no job").format(hold=jo.get("hold_reason"), reason=reason,
                                                                  failure=jo.get("failure_code"))
    if r["duplicate"]:
        presented += " (duplicate: the first result is returned, nothing was sent)"
    return {**common, "prepared": prep.status if prep is not None else "PREPARED",
            "spec_sha256": prep.spec_sha256 if prep is not None else None, "decision": decision, "reason": reason,
            "error_kind": gw.get("error_kind"), "asset": gw.get("asset"), "bound_seconds": jo.get("bound_seconds"),
            "provider_generated_video": state == "COMPLETED" and not synthetic,
            "asset_is_mock": synthetic and bool(jo.get("asset_sha256") or gw.get("asset")),
            "presented_as": presented, "job": jo or None, "duplicate": bool(r["duplicate"]),
            "synthetic": synthetic or state != "COMPLETED", **cost,
            "cost_estimate": _clip_estimate(cost, jo.get("bound_seconds"))}


# ---- reconciliation plumbing (status reads by id; never a create) ---------------------------------------------------
def heygen_reader(client: Any) -> tuple[Any, Any]:
    """(reader, asset_reader) for ``video_jobs.reconcile``: one free ``GET /v3/videos/{id}`` per job and, when it is
    completed, the MP4/thumbnail/SRT downloads into a non-synthetic in-memory sink (re-hashed on ingestion)."""
    from brain_nexus.connectors.adapters.heygen_adapter import retrieve_assets
    from brain_nexus.connectors.adapters.mock_media import MockAssetStore
    from brain_nexus.connectors.provider_types import ProviderError

    sink = MockAssetStore(synthetic=False, max_bytes=client.config.max_video_bytes)

    def read(job: dict[str, Any]) -> vj.Observation:
        try:
            st = client.get_video(job["provider_video_id"])
            got = retrieve_assets(client, job["provider_video_id"], sink.sink, model_id=None, status=st,
                                  max_duration_s=int(job["bound_seconds"])) if st.status == "completed" else None
        except ProviderError as e:
            return vj.Observation(status="", error=f"{e.kind.value}")
        return vj.Observation(status=st.status, assets=got, error=st.failure_code)

    return read, sink.reader


def reconcile_ingest(ctx: RenderContext, provider_id: str, asset_reader: Any) -> Any:
    def ingest(job: dict[str, Any], got: Any) -> dict[str, Any]:
        ctx.asset_reader = asset_reader
        side = {"thumbnail": got.thumbnail.model_dump(mode="json") if got.thumbnail else None,
                "captions": got.captions.model_dump(mode="json") if got.captions else None,
                "warnings": list(got.warnings)}
        asset = got.video.model_dump(mode="json")
        asset["model_id"] = asset.get("model_id") or "model-unrecorded"  # get-video does not echo the engine
        cols = ingest_real(ctx, provider_id, asset, side)
        if cols.get("_uncertain"):
            return {"failure_code": cols["_uncertain"][:200]}
        return cols

    return ingest


__all__ = ["heygen_reader", "reconcile_ingest", "generate_presenter_video", "submit_job", "PRESENTER_WORKFLOWS", "cost_bound", "ingest_real",
           "mock_assets", "synthetic_captions", "synthetic_thumbnail", "load_consents_safe", "consents_for", "job_out"]
