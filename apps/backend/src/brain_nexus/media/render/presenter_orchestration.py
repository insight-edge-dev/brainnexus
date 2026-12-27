"""Script -> presenter jobs -> timeline orchestration (Mission 37 lane A3/I, 2026-12-22, sandbox, pre-T00).

Takes the gate-validated, hash-checked chunks of a W08/W09 script and drives them to one assembled presenter
timeline, using only existing paths:

1. **Integrity** (``verify_chunks``): every chunk text must hash to its recorded sha256/length, chunks are indexed
   0..n-1, and the chunks joined with single spaces must hash to the gate's ``script_sha256`` (the presenter gate
   chunks the normalized script at sentence/word boundaries, so the join reproduces it exactly). An optional
   caller-pinned ``expected_script_sha256`` must match as well. Any mismatch refuses before anything else.
2. **Consent pre-flight** (real providers): every chunk's task is checked against the owner-recorded consent registry
   BEFORE the first submission, so a missing consent never leaves a half-billed set of clips. ``submit_job`` checks
   consent again at every submission (first, retry, re-claim) and before a finished render is used.
3. **Submission** through ``presenter_video.submit_job`` -> the single ``ProviderGateway`` (mock in the sandbox; a real
   provider is refused/HELD by the existing readiness, approval, GO and consent gates). Idempotent by the billable key
   (tenant, brand, provider, chunk hash, avatar, voice, settings): a re-invocation returns the existing job and never
   reaches the gateway again; a stage-14 mock clip of the same chunk is reused as is.
4. **Partial failure recovery**: COMPLETED segments are reused; SUBMITTED/PROCESSING/UNCERTAIN segments are completed
   only by provider video id through ``video_jobs.reconcile`` (free status reads; never a re-submission of a job that
   may have completed or been billed); FAILED (documented not charged) segments get a new attempt only with
   ``retry_failed`` (new attempt key, consent re-checked); REFUSED/HELD segments that never sent anything are
   re-claimed with the same key. After a fresh REFUSED/HELD outcome no further chunk is submitted in that call.
5. **Assembly** (``presenter_timeline``) once every segment is COMPLETED, in strict chunk order.

``dry_run`` reports the per-segment state without any submission, reconciliation or render.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.media import video_jobs as vj
from brain_nexus.media import video_tasks
from brain_nexus.media.render import presenter_timeline as ptl
from brain_nexus.media.render import presenter_video as pv

WORKFLOW_FORMAT = {"W08": ("16:9", "long_form_intro"), "W09": ("9:16", "short_presenter")}
# Mission 38 lane F: provider status readers registered in-process (e.g. by a queue-mode media worker); consulted only
# when the route binds no reader for a provider. Empty by default: no reader exists for the mock provider.
STATUS_READERS: dict[str, Callable[[Mapping[str, Any]], vj.Observation]] = {}


def claim_lease_s() -> float:
    """A PREPARED claim older than this is stale (the holder crashed between submission and record)."""
    try:
        return max(5.0, min(3600.0, float(os.environ.get("BN_PRESENTER_CLAIM_LEASE_S", 300))))
    except ValueError:
        return 300.0


def _stale(job: Mapping[str, Any]) -> bool:
    ts = job.get("updated_at")
    if job.get("state") != "PREPARED" or not isinstance(ts, datetime):
        return False
    ts = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - ts).total_seconds() > claim_lease_s()


def recover_stale_claim(ctx: Any, db: Any, job: Mapping[str, Any], task: video_tasks.AvatarVideoTask, *,
                        provider_id: str, workflow_id: str, consents: dict[str, video_tasks.AvatarConsent],
                        increment: int, actor_id: str, run_id: str | None) -> dict[str, Any]:
    """Mission 38 lane F: a stale PREPARED claim (crash between the gateway call and the job record) is reconciled
    against the gateway ledger by its idempotency key, NEVER re-submitted:

    * no ``provider_requests`` row: nothing was sent -> REFUSED (the same key is re-claimed by the normal path);
    * SUCCEEDED: the gateway replays the stored response for that key (``DUPLICATE_SUCCEEDED``: no provider call, no
      new row) and the job is completed from it (consent re-checked for a real provider);
    * UNCERTAIN -> UNCERTAIN (billing approver); FAILED / RECONCILED -> FAILED; PENDING / SENT -> left in flight."""
    key = str(job["idempotency_key"])
    store = vj.VideoJobStore(db)
    with db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
        row = conn.execute(text("SELECT state, request_id FROM provider_requests WHERE idempotency_key = :k"),
                           {"k": key}).mappings().first()
    gw_state = str(row["state"]) if row else None
    out: dict[str, Any] = {"job_id": str(job["job_id"]), "gateway_state": gw_state, "resubmitted": 0}

    def move(to: str, cause: str, **cols: Any) -> None:
        with db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            cur = conn.execute(pv._select(lock=True), {"k": key}).mappings().first()  # noqa: SLF001
            if cur is None or cur["state"] != "PREPARED":
                out["result"] = "ALREADY_RESOLVED"
                return
            store.transition(conn, dict(cur), to, cause=cause[:300], actor_id=actor_id, **cols)
            out["result"] = f"STALE_CLAIM_{to}"

    if gw_state is None:
        move("REFUSED", "stale claim: no gateway record (crash before send); nothing was sent",
             failure_code="STALE_CLAIM_NOT_SENT")
    elif gw_state in ("PENDING", "SENT"):
        out["result"] = "STALE_CLAIM_GATEWAY_IN_FLIGHT"
    elif gw_state == "UNCERTAIN":
        move("UNCERTAIN", "stale claim: the gateway outcome is uncertain", failure_code="STALE_CLAIM_GATEWAY_UNCERTAIN")
    elif gw_state != "SUCCEEDED":
        move("FAILED", f"stale claim: gateway request {gw_state}", failure_code=f"STALE_CLAIM_GATEWAY_{gw_state}"[:200])
    else:
        prep = video_tasks.prepare_avatar_video(task, tenant_id=ctx.tenant_id, brand_id=ctx.brand_id,
                                                correlation_id=ctx.correlation_id, provider_id=provider_id,
                                                consents=consents, billing_increment_s=increment, run_id=run_id,
                                                attempt=int(job["attempt"]))
        if prep.request is None or prep.request.idempotency_key != key or ctx.gateway is None:
            out["result"] = "STALE_CLAIM_NOT_REPLAYABLE"
            return out
        res = pv._execute(ctx, prep)  # noqa: SLF001 - the single gateway; SUCCEEDED key => stored response replayed
        out["gateway_reason"] = res["reason"]
        if res["reason"] != "DUPLICATE_SUCCEEDED" or not res["asset"]:
            move("UNCERTAIN", f"stale claim: replay returned {res['reason']}",
                 failure_code=f"STALE_CLAIM_REPLAY_{res['reason']}"[:200])
            return out
        if provider_id != "mock" and (prob := video_tasks.consent_problem(task, ctx.brand_id, consents)):
            move("HELD", "consent no longer in force when the render was recovered", hold_reason=f"MIDFLIGHT_{prob[0]}"[:300])
            return out
        got = pv.mock_assets(ctx, task, res["asset"].get("duration_ms")) if res["synthetic"] else \
            pv.ingest_real(ctx, provider_id, res["asset"], res["sidecars"])
        if got.get("_uncertain"):
            move("UNCERTAIN", "stale claim: asset not retrievable", failure_code=got["_uncertain"][:200])
        elif got.get("failure_code"):
            move("FAILED", "stale claim: asset refused", failure_code=got["failure_code"][:200])
        else:
            move("COMPLETED", "stale claim completed from the gateway ledger (replay by idempotency key; no "
                              "re-submission)", gateway_reason="DUPLICATE_SUCCEEDED", **got)
    return out


class OrchestrationRefused(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details or {}


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def verify_chunks(chunks: Sequence[Mapping[str, Any]], script_sha256: str | None, *,
                  expected_script_sha256: str | None = None) -> list[ptl.ExpectedChunk]:
    """Hash check of the gate-validated chunks (see module docstring). Raises ``OrchestrationRefused`` 409."""
    if not chunks:
        raise OrchestrationRefused(409, "VALIDATED_CHUNKS_ABSENT", "no gate-validated script chunks")
    if len(chunks) > ptl.MAX_SEGMENTS:
        raise OrchestrationRefused(409, "SCRIPT_TOO_LONG", f"{len(chunks)} chunks > {ptl.MAX_SEGMENTS}")
    out: list[ptl.ExpectedChunk] = []
    for i, c in enumerate(chunks):
        t = str(c.get("text") or "")
        if c.get("index") != i:
            raise OrchestrationRefused(409, "CHUNK_ORDER_INVALID", f"chunk at position {i} has index {c.get('index')}")
        if not t or _sha(t) != c.get("sha256") or len(t) != c.get("chars"):
            raise OrchestrationRefused(409, "CHUNK_INTEGRITY", f"chunk {i} does not match its validated hash")
        out.append(ptl.ExpectedChunk(index=i, sha256=_sha(t), chars=len(t), text=t))
    joined = _sha(" ".join(c.text or "" for c in out))
    if not script_sha256 or joined != script_sha256:
        raise OrchestrationRefused(409, "SCRIPT_HASH_MISMATCH", "the chunks do not reproduce the gate-validated "
                                   "script hash")
    if expected_script_sha256 is not None and expected_script_sha256 != script_sha256:
        raise OrchestrationRefused(409, "SCRIPT_HASH_MISMATCH", "the gate-validated script is not the pinned "
                                   "expected_script_sha256")
    return out


def chunk_task(chunk: ptl.ExpectedChunk, *, workflow_id: str, task_prefix: str, avatar_id: str,
               voice_id: str) -> video_tasks.AvatarVideoTask:
    aspect, use = WORKFLOW_FORMAT[workflow_id]
    return video_tasks.AvatarVideoTask(task_id=f"{task_prefix}-presenter-{chunk.index}"[:64], script=chunk.text or "",
                                       avatar_id=avatar_id, voice_id=voice_id, aspect_ratio=aspect, use=use)


def _latest(db: Any, tenant_id: str, brand_id: str, key: str) -> dict[str, Any] | None:
    store = vj.VideoJobStore(db)
    with db.scoped(tenant_id, brand_id) as conn:
        chain = store.chain(conn, key)
    return chain[0] if chain else None


def _refresh(db: Any, tenant_id: str, brand_id: str, job: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if job is None:
        return None
    return vj.VideoJobStore(db).get(tenant_id, brand_id, str(job["job_id"]))


def orchestrate(ctx: Any, db: Any, *, chunks: Sequence[Mapping[str, Any]], script_sha256: str | None,
                workflow_id: str, provider_id: str = "mock", avatar_id: str = video_tasks.MOCK_AVATAR,
                voice_id: str = video_tasks.MOCK_VOICE, run_id: str | None = None, task_prefix: str = "orch",
                expected_script_sha256: str | None = None, retry_failed: bool = False, assemble: bool = True,
                burn_in: bool = False, dry_run: bool = False, actor_id: str = "presenter.orchestration",
                consents: dict[str, video_tasks.AvatarConsent] | None = None,
                reader_for: Callable[[str], Any] | None = None, ingest: Any = None) -> dict[str, Any]:
    """See module docstring. Returns ``{"status", "segments", "timeline", ...}``; raises ``OrchestrationRefused``."""
    if workflow_id not in WORKFLOW_FORMAT:
        raise OrchestrationRefused(422, "VALIDATION_FAILED", "presenter timelines exist for W08 and W09 only")
    expected = verify_chunks(chunks, script_sha256, expected_script_sha256=expected_script_sha256)
    if workflow_id == "W09" and len(expected) > 1:
        raise OrchestrationRefused(409, "SCRIPT_TOO_LONG", "W09 Shorts take one presenter clip")
    tasks = [chunk_task(c, workflow_id=workflow_id, task_prefix=task_prefix, avatar_id=avatar_id, voice_id=voice_id)
             for c in expected]
    cons = pv.consents_for(db, ctx.tenant_id, ctx.brand_id, provider_id, consents)
    if provider_id == "mock" and (avatar_id != video_tasks.MOCK_AVATAR or voice_id != video_tasks.MOCK_VOICE):
        raise OrchestrationRefused(422, "VALIDATION_FAILED", "the mock provider renders the mock avatar/voice only")
    base = {"workflow_id": workflow_id, "provider_id": provider_id, "run_id": run_id, "script_sha256": script_sha256,
            "chunks": [{"index": c.index, "sha256": c.sha256, "chars": c.chars} for c in expected],
            "publish": "BLOCKED", "approval_effect": "NONE", "dry_run": dry_run, "resubmitted_in_flight": 0}
    if provider_id != "mock":
        problems = [(t.task_id, p[0]) for t in tasks
                    if (p := video_tasks.consent_problem(t, ctx.brand_id, cons)) is not None]
        if problems:
            raise OrchestrationRefused(409, "CONSENT_NOT_IN_FORCE", "consent does not cover every presenter chunk; "
                                       "nothing was submitted", {"problems": [p for _t, p in problems][:8]})
    increment = pv._increment()  # noqa: SLF001 - the same billing increment the Studio path uses
    segs: list[dict[str, Any]] = []
    jobs: dict[int, dict[str, Any] | None] = {}
    stop = False
    stale: list[dict[str, Any]] = []
    for c, t in zip(expected, tasks):
        key = video_tasks.billable_key(ctx.tenant_id, ctx.brand_id, provider_id, t)
        prior = _latest(db, ctx.tenant_id, ctx.brand_id, key)
        if prior is not None and not dry_run and not stop and _stale(prior):
            stale.append({"index": c.index, **recover_stale_claim(
                ctx, db, prior, t, provider_id=provider_id, workflow_id=workflow_id, consents=cons,
                increment=increment, actor_id=actor_id, run_id=run_id)})
            prior = _latest(db, ctx.tenant_id, ctx.brand_id, key)
        seg: dict[str, Any] = {"index": c.index, "chunk_sha256": c.sha256, "chars": c.chars, "task_id": t.task_id,
                               "prior_state": prior["state"] if prior else None}
        if dry_run or stop:
            jobs[c.index] = prior
            seg["action"] = "NOT_ATTEMPTED" if stop and not dry_run else "STATUS_ONLY"
        elif prior is not None and prior["state"] in vj.RECONCILABLE:
            jobs[c.index] = prior  # in flight / uncertain: completed by id below, NEVER re-submitted
            seg["action"] = "RECONCILE_BY_ID"
        else:
            r = pv.submit_job(ctx, db, t, provider_id=provider_id, workflow_id=workflow_id, consents=cons,
                              increment=increment, retry=retry_failed, actor_id=actor_id, run_id=run_id)
            jobs[c.index] = r["job"]
            if r["duplicate"]:
                st = (r["job"] or {}).get("state")
                seg["action"] = "FAILED_RETRY_NOT_REQUESTED" if st == "FAILED" else "REUSED"
                seg["duplicate_reason"] = r.get("duplicate_reason")
            else:
                seg["action"] = "RETRIED" if prior is not None and prior["state"] == "FAILED" else \
                    "RECLAIMED" if prior is not None else "SUBMITTED"
                st = (r["job"] or {}).get("state")
                if st in ("REFUSED", "HELD"):
                    stop = True  # nothing else is sent in this call (no partial spend behind a closed gate)
        segs.append(seg)
    # partial failure recovery: in-flight segments are completed by provider video id only (free reads)
    inflight = {str(j["job_id"]) for j in jobs.values() if j is not None and j.get("state") in vj.RECONCILABLE}
    recon: dict[str, Any] | None = None
    if inflight and not dry_run:
        bound = reader_for or (lambda _pid: None)
        recon = vj.reconcile(vj.VideoJobStore(db), ctx.tenant_id, ctx.brand_id,
                             reader_for=lambda pid: bound(pid) or STATUS_READERS.get(pid),
                             ingest=ingest or (lambda _j, _g: {"failure_code": "NO_INGEST_BOUND"}),
                             consent_check=vj.consent_checker(cons), actor_id=actor_id, limit=200, only=inflight)
    if stale:
        recon = {**(recon or {"items": [], "count": 0, "resubmitted": 0}), "stale_claims": stale}
    for seg in segs:
        j = _refresh(db, ctx.tenant_id, ctx.brand_id, jobs.get(seg["index"]))
        jobs[seg["index"]] = j
        seg.update({"job_id": str(j["job_id"]) if j else None, "state": j["state"] if j else "MISSING",
                    "attempt": j.get("attempt") if j else None, "clip_sha256": j.get("asset_sha256") if j else None,
                    "captions_sha256": j.get("captions_sha256") if j else None,
                    "duration_ms": j.get("duration_ms") if j else None,
                    "failure_code": j.get("failure_code") if j else None,
                    "hold_reason": j.get("hold_reason") if j else None,
                    "synthetic": bool(j.get("synthetic", True)) if j else True,
                    "next_step": _next_step(j)})
    done = [s for s in segs if s["state"] == "COMPLETED"]
    out = {**base, "segments": segs, "reconciliation": recon, "timeline": None,
           "completed_segments": len(done), "total_segments": len(segs),
           "synthetic": provider_id == "mock" or any(s["synthetic"] for s in segs)}
    if len(done) != len(segs):
        out["status"] = "INCOMPLETE"
        out["reason"] = "not every presenter segment is COMPLETED; see next_step per segment"
        return out
    if not assemble or dry_run:
        out["status"], out["reason"] = "SEGMENTS_COMPLETE", "every segment is COMPLETED; assembly not requested"
        return out
    refs = [ptl.SegmentRef(index=s["index"], chunk_sha256=s["chunk_sha256"], job_id=s["job_id"]) for s in segs]
    planned = ptl.plan_timeline(expected, refs, {s["job_id"]: jobs[s["index"]] for s in segs})
    tl = ptl.assemble_timeline(ctx, planned, workflow_id=workflow_id, burn_in=burn_in, run_id=run_id)
    out["timeline"] = tl
    out["status"] = "ASSEMBLED" if tl["status"] == "RENDERED" else f"ASSEMBLY_{tl['status']}"
    out["reason"] = tl.get("reason")
    out["synthetic"] = bool(tl.get("synthetic", True))
    return out


def _next_step(job: Mapping[str, Any] | None) -> str:
    if job is None:
        return "SUBMIT"
    return {"COMPLETED": "NONE",
            "FAILED": "RETRY_WITH_retry_failed (documented not charged; consent re-checked)",
            "SUBMITTED": "RECONCILE_BY_ID (never re-submitted)", "PROCESSING": "RECONCILE_BY_ID (never re-submitted)",
            "UNCERTAIN": ("RECONCILE_BY_ID (never re-submitted)" if job.get("provider_video_id") else
                          "NEEDS_HUMAN_NO_VIDEO_ID (billing approver; never re-submitted)"),
            "PREPARED": "WAIT (another caller holds this render)",
            "REFUSED": "FIX_GATE_THEN_REINVOKE (nothing was sent; same key re-claimed)",
            "HELD": ("NEVER_REUSABLE (render finished after consent lapsed)" if job.get("provider_video_id") else
                     "RECORD_CONSENT_THEN_REINVOKE (nothing was sent)"),
            "CANCELLED": "NEW_VARIANT_REQUIRED (cancelled renders are never reused)"}.get(str(job.get("state")),
                                                                                         "UNKNOWN")


__all__ = ["OrchestrationRefused", "STATUS_READERS", "WORKFLOW_FORMAT", "chunk_task", "claim_lease_s", "orchestrate",
           "recover_stale_claim", "verify_chunks"]
