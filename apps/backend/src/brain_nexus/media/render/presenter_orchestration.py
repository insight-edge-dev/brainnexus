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
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from brain_nexus.media import video_jobs as vj
from brain_nexus.media import video_tasks
from brain_nexus.media.render import presenter_timeline as ptl
from brain_nexus.media.render import presenter_video as pv

WORKFLOW_FORMAT = {"W08": ("16:9", "long_form_intro"), "W09": ("9:16", "short_presenter")}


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
    cons = pv.load_consents_safe(provider_id, consents)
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
    for c, t in zip(expected, tasks):
        key = video_tasks.billable_key(ctx.tenant_id, ctx.brand_id, provider_id, t)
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
        recon = vj.reconcile(vj.VideoJobStore(db), ctx.tenant_id, ctx.brand_id,
                             reader_for=reader_for or (lambda _pid: None),
                             ingest=ingest or (lambda _j, _g: {"failure_code": "NO_INGEST_BOUND"}),
                             consent_check=vj.consent_checker(cons), actor_id=actor_id, limit=200, only=inflight)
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


__all__ = ["OrchestrationRefused", "WORKFLOW_FORMAT", "chunk_task", "orchestrate", "verify_chunks"]
