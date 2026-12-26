"""Automatic presenter pipeline inside a production run (Mission 38 lane F, 2026-12-22; sandbox, pre-T00).

Stage 14 of a ``shorts`` (W09) or ``longform`` (W08) production run drives the gate-validated script to a quality-
checked presenter video in the run's package, with no operator call:

  1 script_gate        structured validation + financial claim checks (``presenter_script_gate``) + hash-checked chunks
  2 consent            mock: not required; a real provider: owner-recorded consent for EVERY chunk before any submission
  3 cost_reservation   a run-level reservation per segment (cost bound x configured rate) within the run ceiling,
                       all-or-nothing before the first submission; unknown cost for a real provider => HOLD
  4 submission         one durable, idempotent video job per chunk (``POST /creative/video/presenter``; the single
                       gateway; billable-key idempotency; consent re-checked at every submission)
  5 polling            bounded poll with backoff (``POST /creative/video/presenter/orchestrate``, assemble off): in-flight
                       segments are completed ONLY by provider video id (never re-submitted); a stale claim left by a
                       crash between submission and record is reconciled against the gateway ledger; a definite
                       provider failure gets a new attempt key, bounded by ``MAX_ATTEMPTS``
  6 asset_retrieval    every segment COMPLETED with stored clip + captions; per-segment duration within its bound
  7 timeline_assembly  ``presenter_timeline.plan_timeline`` (strict chunk order, hashes, completeness)
  8 media_render       ``presenter_timeline.assemble_timeline`` (both reached through the orchestrate route, so the
                       media lane can move them to a media worker without changing this module)
  9 quality_checks     duration (segment + total vs the format), resolution/aspect, audio sync, subtitle sync,
                       loudness, provenance
 10 package            presenter video + SRT + WebVTT + manifest added to the run package, provenance recorded
                       (script hash, chunk hashes, clip hashes, timeline hash); the run then reaches the approval queue

Everything is re-evaluated on every pass (idempotent): a restarted API or a durable worker calling ``run_pipeline``
again resumes, it never re-submits (the billable key returns the existing job; the gateway replays a SUCCEEDED
request by its idempotency key without a provider call). The persisted ``state`` (run record ->
``result.state.presenter_pipeline``) carries attempts, reservations and the last observed segment states.

Outcomes: ``READY_FOR_APPROVAL`` | ``HELD`` (coded reason, nothing published, never forced) | ``WAITING`` (segments
still rendering after the bounded poll; the next ``advance`` or a queue-mode activity resumes). Mock provider only in
the sandbox; a real provider stays refused by consent, cost, readiness, approval and GO gates. Nothing here publishes,
approves or authorizes spend.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

VERSION = "m38-presenter-1"
SUBSTAGES: tuple[tuple[str, str], ...] = (
    ("script_gate", "Script gate (structured validation, financial claim checks, hash-checked chunks)"),
    ("consent", "Avatar consent (every chunk, before any submission)"),
    ("cost_reservation", "Cost reservation per segment within the run ceiling"),
    ("submission", "Presenter job submission per chunk (idempotent, single gateway)"),
    ("polling", "Job polling and reconciliation by provider id"),
    ("asset_retrieval", "Asset retrieval and per-segment duration check"),
    ("timeline_assembly", "Timeline assembly plan (chunk order, hashes, completeness)"),
    ("media_render", "Media rendering (presenter timeline MP4 + captions + manifest)"),
    ("quality_checks", "Quality checks (duration, resolution, audio/subtitle sync, loudness, provenance)"),
    ("package", "Package and provenance (to the approval queue)"),
)
MAX_ATTEMPTS = 3            # first submission + at most two new attempts after a DEFINITE provider failure
MAX_ROUNDS = 4              # submission/poll rounds per pass (bounded)
IN_FLIGHT = frozenset({"PREPARED", "SUBMITTED", "PROCESSING", "UNCERTAIN"})
FORMAT = {"W09": ("short_video", "9:16", "short_presenter", 1), "W08": ("long_video", "16:9", "long_form_intro", 3)}
# a FAILED job whose failure code says the provider DID render (we refused the asset) is not a definite not-charged
# failure: a new attempt would be a second billable render, so a human decides
_NOT_RETRYABLE = ("INGEST_REFUSED", "MIDFLIGHT_", "ASSET_READER_MISSING")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _env_num(name: str, default: float, lo: float, hi: float) -> float:
    try:
        v = float(os.environ.get(name, default))
    except ValueError:
        return default
    return min(hi, max(lo, v))


def poll_config() -> dict[str, float]:
    """Bounded poll (in-process sandbox): attempts x exponential backoff from ``base`` capped at ``cap`` seconds."""
    return {"attempts": int(_env_num("BN_PRESENTER_POLL_ATTEMPTS", 4, 0, 20)),
            "base_s": _env_num("BN_PRESENTER_POLL_BASE_S", 0.5, 0.0, 30.0),
            "cap_s": _env_num("BN_PRESENTER_POLL_CAP_S", 4.0, 0.0, 60.0)}


def max_clip_s() -> int:
    """Per-clip ceiling used by the script gate's chunker (default = the presenter job ceiling, 300 s)."""
    return int(_env_num("BN_PRESENTER_MAX_CLIP_S", 300, 30, 300))


def max_segments(workflow_id: str) -> int:
    """Shorts: one clip. Long-form: ``BN_PRESENTER_MAX_SEGMENTS`` (default 3, at most the timeline's 8)."""
    if workflow_id == "W09":
        return 1
    return int(_env_num("BN_PRESENTER_MAX_SEGMENTS", 3, 1, 8))


class PresenterOps(Protocol):
    """What the pipeline needs from the platform. ``ApiOps`` calls the existing sandbox routes with the caller's own
    credentials (in-process); a queue-mode activity can provide the same three calls."""

    def submit(self, body: dict[str, Any]) -> tuple[int, Any]: ...

    def orchestrate(self, body: dict[str, Any]) -> tuple[int, Any]: ...

    def sleep(self, seconds: float) -> None: ...


class ApiOps:
    def __init__(self, api: Any, who: Any, *, sleeper: Callable[[float], None] = time.sleep):
        self.api, self.who, self._sleep = api, who, sleeper

    def submit(self, body: dict[str, Any]) -> tuple[int, Any]:
        return self.api.post("/sandbox/v1/creative/video/presenter", self.who, body)

    def orchestrate(self, body: dict[str, Any]) -> tuple[int, Any]:
        return self.api.post("/sandbox/v1/creative/video/presenter/orchestrate", self.who, body)

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            self._sleep(seconds)


class _Hold(Exception):
    def __init__(self, stage: str, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.stage, self.code, self.message, self.details = stage, code, message, details or {}


class _Wait(Exception):
    def __init__(self, stage: str, code: str, message: str):
        super().__init__(message)
        self.stage, self.code, self.message = stage, code, message


# ---- state ---------------------------------------------------------------------------------------------------------
def new_state(*, workflow_id: str, provider_id: str, avatar_id: str, voice_id: str) -> dict[str, Any]:
    return {"version": VERSION, "workflow_id": workflow_id, "provider_id": provider_id, "avatar_id": avatar_id,
            "voice_id": voice_id, "status": "PENDING", "code": None, "reason": "", "passes": 0, "polls": 0,
            "stages": [{"key": k, "name": n, "status": "PENDING", "reason": "", "started_at": None,
                        "finished_at": None} for k, n in SUBSTAGES],
            "script_sha256": None, "chunks": [], "segments": [], "reservations": [], "ceiling": None,
            "timeline": None, "qc": None, "provenance": None, "submissions": [], "updated_at": _now(),
            "publish": "BLOCKED", "approval_effect": "NONE", "synthetic": provider_id == "mock"}


def _stage(state: dict[str, Any], key: str) -> dict[str, Any]:
    return next(s for s in state["stages"] if s["key"] == key)


def _set(state: dict[str, Any], key: str, status: str, reason: str) -> None:
    s = _stage(state, key)
    s["started_at"] = s["started_at"] or _now()
    s["status"], s["reason"] = status, reason[:400]
    if status in ("PASS", "HELD", "NOT_APPLICABLE"):
        s["finished_at"] = _now()
    else:
        s["finished_at"] = None


def _reset_after(state: dict[str, Any], key: str) -> None:
    """Later sub-stages are re-evaluated on this pass (they depend on this one)."""
    seen = False
    for s in state["stages"]:
        if seen and s["status"] != "PENDING":
            s["status"], s["reason"], s["finished_at"] = "PENDING", "", None
        seen = seen or s["key"] == key


def _sha(t: str) -> str:
    return hashlib.sha256(t.encode("utf-8")).hexdigest()


# ---- reservation ---------------------------------------------------------------------------------------------------
def _reservation(state: dict[str, Any], index: int, attempt: int) -> dict[str, Any] | None:
    return next((r for r in state["reservations"] if r["index"] == index and r["attempt"] == attempt), None)


def _active_reserved(state: dict[str, Any]) -> int:
    return sum(int(r["cost_bound_microcredits"] or 0) for r in state["reservations"]
               if r["status"] in ("RESERVED", "CONSUMED", "HELD_UNCERTAIN"))


def reserve(state: dict[str, Any], wanted: list[dict[str, Any]], *, provider_id: str, ceiling: int | None,
            spent_elsewhere: int) -> None:
    """All-or-nothing run-level reservation of ``wanted`` = ``[{index, attempt, bound_seconds,
    cost_bound_microcredits, billable_key}]``; an existing (index, attempt) reservation is reused (resume never
    reserves twice). Raises ``_Hold`` before anything is submitted."""
    new = [w for w in wanted if _reservation(state, w["index"], w["attempt"]) is None]
    mock = provider_id == "mock"
    unknown = [w["index"] for w in new if w["cost_bound_microcredits"] is None]
    if unknown and not mock:
        raise _Hold("cost_reservation", "PRESENTER_COST_UNKNOWN",
                    f"no verified per-second rate for {provider_id} (PENDING_OWNER); segment(s) {unknown} cannot be "
                    "reserved, nothing was submitted")
    if not mock and ceiling is None:
        raise _Hold("cost_reservation", "PRESENTER_NO_RUN_CEILING", "a real presenter render needs a positive run "
                    "ceiling (max_microcredits); nothing was submitted")
    add = sum(int(w["cost_bound_microcredits"] or 0) for w in new)
    total = _active_reserved(state) + add + int(spent_elsewhere or 0)
    state["ceiling"] = {"run_ceiling_microcredits": ceiling, "spent_elsewhere_microcredits": int(spent_elsewhere or 0),
                        "reserved_microcredits": _active_reserved(state), "requested_microcredits": add,
                        "synthetic_rate": mock}
    if ceiling is not None and total > ceiling:
        raise _Hold("cost_reservation", "PRESENTER_BUDGET_EXCEEDED",
                    f"segment reservations {add} + reserved {_active_reserved(state)} + spent {spent_elsewhere} "
                    f"exceed the run ceiling {ceiling} microcredits; nothing was submitted",
                    {"ceiling": ceiling, "requested": add})
    for w in new:
        state["reservations"].append({**w, "status": "RESERVED", "reserved_at": _now(),
                                      "note": "synthetic mock rate (no spend)" if mock else "bound x configured rate"})
    state["ceiling"]["reserved_microcredits"] = _active_reserved(state)


def _settle(state: dict[str, Any], index: int, attempt: int | None, job_state: str | None) -> None:
    r = _reservation(state, index, int(attempt or 0)) if attempt else None
    if r is None:
        return
    r["status"] = {"COMPLETED": "CONSUMED", "FAILED": "RELEASED", "REFUSED": "RELEASED", "HELD": "RELEASED",
                   "CANCELLED": "RELEASED", "UNCERTAIN": "HELD_UNCERTAIN"}.get(str(job_state), r["status"])


# ---- the pipeline --------------------------------------------------------------------------------------------------
def run_pipeline(ops: PresenterOps, state: dict[str, Any], *, gate: Mapping[str, Any], tenant_id: str, brand_id: str,
                 run_tag: str,
                 cost_of: Callable[[str, int], dict[str, Any]], consent_problems: Callable[[list[dict[str, Any]]],
                                                                                          list[str]],
                 ceiling: int | None, spent_elsewhere: int, checkpoint: Callable[[dict[str, Any]], None] | None = None,
                 clips_out: list[dict[str, Any]] | None = None, consent_revoked: Callable[[], bool] | None = None,
                 reuse_problem: Callable[[str, str], str | None] | None = None,
                 narration_for: Callable[[int, str], dict[str, Any] | None] | None = None) -> dict[str, Any]:
    """One pass of the pipeline (see module docstring). Returns ``state`` (also mutated in place).

    Mission 39 lane F: ``narration_for(index, text)`` is given only when the provider pipeline selected
    ``external_audio_lipsync``. It returns ``{audio_sha256, audio_duration_ms, audio_provider}`` for one chunk's
    narration (ElevenLabs through the sole gateway; mock in mock runs) or ``None`` (the run holds). The narration is
    obtained once per chunk BEFORE consent and reservation (the billable key covers the audio) and kept in the
    segment state, so a resumed pass reuses the same audio. Without it the presenter's own TTS is used, unchanged."""
    from brain_nexus.media import video_tasks
    from brain_nexus.media.render import presenter_orchestration as po

    state["passes"] = int(state.get("passes") or 0) + 1
    state["updated_at"] = _now()
    wf = state["workflow_id"]
    save = checkpoint or (lambda _s: None)
    try:
        # 1 script gate ---------------------------------------------------------------------------------------------
        _set(state, "script_gate", "RUNNING", "")
        if gate.get("decision") != "READY":
            raise _Hold("script_gate", "PRESENTER_SCRIPT_REFUSED",
                        "; ".join(list(gate.get("reasons") or ["NO_PRESENTER_GATE"])[:4]),
                        {"blocking_claims": list(gate.get("blocking_claims") or [])[:10]})
        texts = list(gate.get("chunks") or [])
        chunks = [{"index": i, "text": t, "sha256": _sha(t), "chars": len(t)} for i, t in enumerate(texts)]
        try:
            expected = po.verify_chunks(chunks, gate.get("script_sha256"))
        except po.OrchestrationRefused as e:
            raise _Hold("script_gate", f"PRESENTER_{e.code}", e.message) from e
        if len(expected) > max_segments(wf):
            raise _Hold("script_gate", "PRESENTER_SCRIPT_TOO_LONG",
                        f"{len(expected)} chunk(s) > {max_segments(wf)} for {wf} (never truncated)")
        if state.get("script_sha256") not in (None, gate.get("script_sha256")):
            raise _Hold("script_gate", "PRESENTER_SCRIPT_CHANGED", "the validated script differs from the one this "
                        "pipeline started with; start a new run")
        state["script_sha256"] = gate.get("script_sha256")
        state["chunks"] = [{"index": c.index, "sha256": c.sha256, "chars": c.chars} for c in expected]
        _set(state, "script_gate", "PASS", f"READY: {len(expected)} hash-checked chunk(s), script "
                                           f"{str(state['script_sha256'])[:12]}")
        prov, av, vo = state["provider_id"], state["avatar_id"], state["voice_id"]
        _, _, use, _ = FORMAT[wf]
        aspect = FORMAT[wf][1]

        narr: dict[int, dict[str, Any]] = {}  # Mission 39 lane F: external narration per chunk (lip-sync route)

        def task(i: int) -> Any:
            return video_tasks.AvatarVideoTask(task_id=f"prod-{run_tag}-presenter-{i}", script=texts[i],
                                               avatar_id=av, voice_id=vo, aspect_ratio=aspect, use=use,
                                               **narr.get(i, {}))

        # 2 consent -------------------------------------------------------------------------------------------------
        revoked = consent_revoked or (lambda: False)
        if revoked():  # M38 lane I: a revoked presenter consent holds the run (any provider, before any prep)
            raise _Hold("consent", "PRESENTER_CONSENT_REVOKED", f"the presenter consent of avatar {av} was revoked "
                        "(active tombstone); nothing was submitted")
        if prov == "mock":
            _set(state, "consent", "NOT_APPLICABLE", "mock provider: synthetic placeholder, no likeness, no consent")
        else:
            probs = consent_problems([{"index": c.index, "task": task(c.index)} for c in expected])
            if probs:
                raise _Hold("consent", "PRESENTER_CONSENT_NOT_IN_FORCE", "; ".join(probs[:4]) +
                            " (nothing was submitted)", {"problems": probs[:8]})
            _set(state, "consent", "PASS", f"owner-recorded consent covers all {len(expected)} chunk(s) "
                                           f"(re-checked at every submission)")
        segs: dict[int, dict[str, Any]] = {int(s["index"]): s for s in state.get("segments") or []}
        for c in expected:
            segs.setdefault(c.index, {"index": c.index, "chunk_sha256": c.sha256, "chars": c.chars, "job_id": None,
                                      "state": None, "attempt": None, "attempts": 0})
        state["segments"] = [segs[i] for i in sorted(segs)]
        if narration_for is not None:  # Mission 39 lane F: narration first, reused on resume (same audio hash)
            for c in expected:
                na = segs[c.index].get("narration")
                if not na:
                    na = narration_for(c.index, texts[c.index])
                    if not na or not na.get("audio_sha256") or not na.get("audio_duration_ms"):
                        raise _Hold("submission", "PRESENTER_NARRATION_UNAVAILABLE",
                                    f"no measured narration for segment {c.index} (external_audio_lipsync); nothing "
                                    "was submitted")
                    na = {k: na[k] for k in ("audio_sha256", "audio_duration_ms", "audio_provider")}
                    segs[c.index]["narration"] = na
                narr[c.index] = dict(na)
            state["audio_route"] = "external_audio_lipsync"
            save(state)
        increment = _increment()

        def want(i: int, attempt: int) -> dict[str, Any]:
            bound = video_tasks.duration_bound_s(texts[i], billing_increment_s=increment)
            cb = cost_of(texts[i], bound)
            return {"index": i, "attempt": attempt, "bound_seconds": bound,
                    "cost_bound_microcredits": cb.get("cost_bound_microcredits"),
                    "billable_key": video_tasks.billable_key(tenant_id, brand_id, prov, task(i), attempt=attempt)}

        # 3-5: rounds of (reserve -> submit -> poll) -------------------------------------------------------------
        for _round in range(MAX_ROUNDS):
            todo: list[tuple[int, bool, int]] = []   # (index, retry, attempt to reserve)
            for i, s in segs.items():
                st, att = s.get("state"), int(s.get("attempt") or 0)
                if st is None:
                    todo.append((i, False, 1))
                elif st == "FAILED":
                    if str(s.get("failure_code") or "").startswith(_NOT_RETRYABLE):
                        raise _Hold("polling", "PRESENTER_SEGMENT_REJECTED_NEEDS_HUMAN",
                                    f"segment {i} failed after the provider rendered it ({s.get('failure_code')}); a "
                                    "re-take would be a second billable render, so a human decides")
                    if att >= MAX_ATTEMPTS:
                        raise _Hold("polling", "PRESENTER_RETRY_EXHAUSTED",
                                    f"segment {i} failed {att} time(s) (definite provider failure, not charged); "
                                    f"bound {MAX_ATTEMPTS} attempts reached; nothing is published",
                                    {"index": i, "failure_code": s.get("failure_code")})
                    todo.append((i, True, att + 1))
                elif st in ("REFUSED", "HELD", "CANCELLED"):
                    raise _hold_for_state(i, s)
            if todo:
                _set(state, "cost_reservation", "RUNNING", "")
                reserve(state, [want(i, a) for i, _r, a in todo], provider_id=prov, ceiling=ceiling,
                        spent_elsewhere=spent_elsewhere)
                _set(state, "cost_reservation", "PASS",
                     f"{len(state['reservations'])} reservation(s), {_active_reserved(state)} microcredits active"
                     + (" (synthetic mock rate, no spend)" if prov == "mock" else ""))
                save(state)
                _set(state, "submission", "RUNNING", "")
                for i, retry, attempt in todo:
                    if revoked():  # re-checked before EVERY submission
                        raise _Hold("submission", "PRESENTER_CONSENT_REVOKED", f"the presenter consent of avatar {av} "
                                    f"was revoked before segment {i} was submitted; nothing else was sent")
                    body = {"brand_id": brand_id, "provider_id": prov, "submit": True, "workflow_id": wf,
                            "run_id": f"prod-{run_tag}", "retry": retry,
                            "video": {"task_id": f"prod-{run_tag}-presenter-{i}", "script": texts[i], "avatar_id": av,
                                      "voice_id": vo, "aspect_ratio": aspect, "use": use, **narr.get(i, {})}}
                    code, r = ops.submit(body)
                    job = (r or {}).get("job") or {} if isinstance(r, dict) else {}
                    rec = {"index": i, "attempt_requested": attempt, "retry": retry, "http_status": code,
                           "job_id": job.get("job_id"), "state": job.get("state"), "duplicate": (r or {}).get(
                               "duplicate") if isinstance(r, dict) else None, "at": _now()}
                    state["submissions"] = (state.get("submissions") or [])[-30:] + [rec]
                    if clips_out is not None:
                        clips_out.append(_legacy_clip(i, len(texts[i]), code, r))
                    if code != 200:
                        if code >= 500:
                            raise _Wait("submission", "PRESENTER_SUBMISSION_UNKNOWN",
                                        f"segment {i}: HTTP {code}; outcome unknown, reconciled on the next pass "
                                        "(never re-sent blindly: the billable key decides)")
                        err = (r or {}).get("error_code") if isinstance(r, dict) else None
                        raise _Hold("submission", f"PRESENTER_SUBMISSION_REFUSED_{err or code}",
                                    str((r or {}).get("message") if isinstance(r, dict) else r)[:300])
                    _observe(segs[i], job)
                    _settle(state, i, segs[i].get("attempt"), segs[i]["state"])
                    if segs[i]["state"] in ("REFUSED", "HELD"):
                        save(state)
                        raise _hold_for_state(i, segs[i])  # nothing else is sent behind a closed gate
                _set(state, "submission", "PASS", f"{len(todo)} submission(s) this round; jobs "
                                                 f"{[segs[i].get('state') for i in sorted(segs)]}")
                save(state)
            # 5 polling ---------------------------------------------------------------------------------------
            _poll(ops, state, segs, brand_id=brand_id, run_tag=run_tag, chunks=chunks, save=save)
            if not any(s.get("state") == "FAILED" for s in segs.values()):
                break
        else:
            raise _Hold("polling", "PRESENTER_RETRY_EXHAUSTED", f"no stable outcome after {MAX_ROUNDS} round(s)")
        if any(s.get("state") == "FAILED" for s in segs.values()):
            raise _Hold("polling", "PRESENTER_RETRY_EXHAUSTED", "a segment is still FAILED after the bounded rounds")
        # 6 asset retrieval -------------------------------------------------------------------------------------
        _set(state, "asset_retrieval", "RUNNING", "")
        from brain_nexus.media.render.presenter_timeline import DURATION_SLACK_MS

        bad = []
        for i, s in segs.items():
            if not s.get("clip_sha256"):
                bad.append(f"{i}: no stored clip")
            if not s.get("captions_sha256"):
                bad.append(f"{i}: no stored captions")
            bound = s.get("bound_seconds")
            if s.get("duration_ms") is None or (bound and int(s["duration_ms"]) > int(bound) * 1000 + DURATION_SLACK_MS):
                bad.append(f"{i}: duration {s.get('duration_ms')} ms outside its {bound} s bound")
        if bad:
            raise _Hold("asset_retrieval", "PRESENTER_SEGMENT_ASSET_INVALID", "; ".join(bad)[:400])
        if reuse_problem is not None:  # M38 lane I: a clip derived from a revoked source is never reused
            held = [(i, p) for i, s in segs.items() for sha in (s.get("clip_sha256"), s.get("captions_sha256"))
                    if sha and (p := reuse_problem("media_asset", str(sha)))]
            if held:
                raise _Hold("asset_retrieval", "PRESENTER_ASSET_HELD", f"segment {held[0][0]}: {held[0][1]}")
        _set(state, "asset_retrieval", "PASS", f"{len(segs)} clip(s) + captions stored; every segment within its bound")
        # 7 + 8 timeline assembly + render ----------------------------------------------------------------------
        _set(state, "timeline_assembly", "RUNNING", "")
        code, out = ops.orchestrate(_orch_body(state, brand_id, run_tag, chunks, assemble=True))
        if code == 409 and isinstance(out, dict) and str(out.get("error_code", "")).startswith("TIMELINE_"):
            raise _Hold("timeline_assembly", f"PRESENTER_{out['error_code']}", str(out.get("message"))[:300],
                        {"errors": (out.get("details") or {}).get("errors")})
        if code != 200 or not isinstance(out, dict):
            err = out.get("error_code") if isinstance(out, dict) else None
            if code >= 500:
                raise _Wait("timeline_assembly", "PRESENTER_ASSEMBLY_UNAVAILABLE", f"HTTP {code}; retried next pass")
            raise _Hold("timeline_assembly", f"PRESENTER_ASSEMBLY_REFUSED_{err or code}",
                        str((out or {}).get("message") if isinstance(out, dict) else out)[:300])
        for o in out.get("segments") or []:
            _observe(segs[int(o["index"])], o)
        tl = out.get("timeline") or {}
        _set(state, "timeline_assembly", "PASS", "planned in strict chunk order; hashes and completeness verified")
        _set(state, "media_render", "RUNNING", "")
        status = str(tl.get("status") or out.get("status"))
        if status != "RENDERED":
            if status in ("RENDERER_UNAVAILABLE", "ASSEMBLY_RENDERER_UNAVAILABLE"):
                raise _Hold("media_render", "PRESENTER_RENDERER_UNAVAILABLE", str(tl.get("reason") or status))
            if status in ("FAILED", "ASSEMBLY_FAILED"):
                raise _Hold("media_render", "PRESENTER_RENDER_FAILED", str(tl.get("reason") or status))
            raise _Wait("media_render", "PRESENTER_RENDER_IN_PROGRESS", f"timeline render {status}; resumed next pass")
        state["timeline"] = {k: tl.get(k) for k in ("video_sha256", "manifest_sha256", "segments_sha256", "status",
                                                    "synthetic", "publish")}
        state["timeline"]["srt_sha256"] = ((tl.get("assets") or {}).get("srt") or {}).get("asset_sha256")
        state["timeline"]["vtt_sha256"] = ((tl.get("assets") or {}).get("vtt") or {}).get("asset_sha256")
        state["timeline"]["duration_ms"] = (tl.get("checks") or {}).get("duration_ms")
        state["timeline"]["frame"] = (tl.get("checks") or {}).get("frame")
        _set(state, "media_render", "PASS", f"rendered {state['timeline']['frame']} "
                                            f"{state['timeline']['duration_ms']} ms (local FFmpeg)")
        # 9 quality checks ----------------------------------------------------------------------------------------
        _set(state, "quality_checks", "RUNNING", "")
        qc = quality_checks(tl, state, wf)
        state["qc"] = qc
        failing = [k for k, v in qc["checks"].items() if not v["ok"]]
        if failing:
            raise _Hold("quality_checks", "PRESENTER_QC_FAILED", f"failing: {', '.join(failing)}",
                        {"failing": failing})
        _set(state, "quality_checks", "PASS", "duration, resolution, audio sync, subtitle sync, loudness and "
                                              "provenance checked" + (f"; warnings: {'; '.join(qc['warnings'])}"
                                                                      if qc["warnings"] else ""))
        # 10 package ---------------------------------------------------------------------------------------------
        state["provenance"] = {"script_sha256": state["script_sha256"],
                               "chunk_sha256": [c["sha256"] for c in state["chunks"]],
                               "clip_sha256": [segs[i]["clip_sha256"] for i in sorted(segs)],
                               "captions_sha256": [segs[i]["captions_sha256"] for i in sorted(segs)],
                               "job_ids": [segs[i]["job_id"] for i in sorted(segs)],
                               "timeline_video_sha256": state["timeline"]["video_sha256"],
                               "timeline_manifest_sha256": state["timeline"]["manifest_sha256"],
                               "timeline_segments_sha256": state["timeline"]["segments_sha256"],
                               "provider_id": prov, "synthetic": bool(tl.get("synthetic", True)),
                               "rights": "SYNTHETIC" if prov == "mock" else "UNKNOWN", "publish": "BLOCKED"}
        _set(state, "package", "PASS", "presenter video, captions and manifest added to the run package; the "
                                       "independent approver decides")
        state["status"], state["code"] = "READY_FOR_APPROVAL", None
        state["reason"] = (f"presenter video ready for the approval queue: {len(segs)} segment(s), "
                           f"{state['timeline']['duration_ms']} ms" + (" (SYNTHETIC mock placeholders)"
                                                                        if prov == "mock" else ""))
    except _Hold as h:
        _set(state, h.stage, "HELD", f"{h.code}: {h.message}")
        _reset_after(state, h.stage)
        state["status"], state["code"], state["reason"] = "HELD", h.code, h.message[:400]
        state["hold_details"] = h.details
    except _Wait as w:
        _set(state, w.stage, "WAITING", f"{w.code}: {w.message}")
        _reset_after(state, w.stage)
        state["status"], state["code"], state["reason"] = "WAITING", w.code, w.message[:400]
    state["updated_at"] = _now()
    save(state)
    return state


def _increment() -> int:
    from brain_nexus.media.render import presenter_video as pv

    return pv._increment()  # noqa: SLF001 - the same billing increment the presenter jobs use


def _observe(seg: dict[str, Any], job: Mapping[str, Any]) -> None:
    """Fold a job view (submission response job, or an orchestration segment) into the persisted segment."""
    if not job:
        return
    seg["job_id"] = job.get("job_id") or seg.get("job_id")
    seg["state"] = job.get("state") or seg.get("state")
    if job.get("attempt") is not None:
        seg["attempt"] = int(job["attempt"])
        seg["attempts"] = max(int(seg.get("attempts") or 0), int(job["attempt"]))
    for k_out, k_in in (("clip_sha256", "asset_sha256"), ("clip_sha256", "clip_sha256"),
                        ("captions_sha256", "captions_sha256"), ("thumbnail_sha256", "thumbnail_sha256"),
                        ("duration_ms", "duration_ms"), ("bound_seconds", "bound_seconds"),
                        ("failure_code", "failure_code"), ("hold_reason", "hold_reason"),
                        ("gateway_reason", "gateway_reason"), ("provider_video_id", "provider_video_id"),
                        ("next_step", "next_step"), ("synthetic", "synthetic")):
        if k_in in job:
            seg[k_out] = job[k_in]


def _hold_for_state(i: int, s: Mapping[str, Any]) -> _Hold:
    st = s.get("state")
    if st == "HELD":
        return _Hold("submission", "PRESENTER_SUBMISSION_HELD", f"segment {i} HELD: {s.get('hold_reason')} (nothing "
                     "else was sent)")
    if st == "CANCELLED":
        return _Hold("submission", "PRESENTER_SEGMENT_CANCELLED", f"segment {i} was cancelled; a new variant needs "
                     "a human")
    return _Hold("submission", "PRESENTER_SUBMISSION_REFUSED",
                 f"segment {i} refused by the gateway before any send: {s.get('gateway_reason') or s.get('failure_code')}"
                 " (nothing else was sent)")


def _orch_body(state: dict[str, Any], brand_id: str, run_tag: str, chunks: list[dict[str, Any]], *,
               assemble: bool) -> dict[str, Any]:
    return {"brand_id": brand_id, "workflow_id": state["workflow_id"], "run_id": f"prod-{run_tag}",
            "task_prefix": f"prod-{run_tag}", "script_sha256": state["script_sha256"],
            "expected_script_sha256": state["script_sha256"], "chunks": chunks,
            "provider_id": state["provider_id"], "avatar_id": state["avatar_id"], "voice_id": state["voice_id"],
            "retry_failed": False, "assemble": assemble, "burn_in": False, "dry_run": False}


def _poll(ops: PresenterOps, state: dict[str, Any], segs: dict[int, dict[str, Any]], *, brand_id: str, run_tag: str,
          chunks: list[dict[str, Any]], save: Callable[[dict[str, Any]], None]) -> None:
    """Bounded poll with backoff. Each poll is an orchestration call with assembly off and ``retry_failed`` off: it
    reuses COMPLETED jobs, completes in-flight jobs by provider video id and recovers stale claims from the gateway
    ledger; it never re-submits an in-flight job."""
    cfg = poll_config()
    _set(state, "polling", "RUNNING", "")
    n = 0
    while True:
        pending = [i for i, s in segs.items() if s.get("state") in IN_FLIGHT or s.get("state") is None]
        if not pending and n > 0:
            break
        if n > 0:
            ops.sleep(min(cfg["cap_s"], cfg["base_s"] * (2 ** (n - 1))))
        code, out = ops.orchestrate(_orch_body(state, brand_id, run_tag, chunks, assemble=False))
        state["polls"] = int(state.get("polls") or 0) + 1
        n += 1
        if code != 200 or not isinstance(out, dict):
            err = out.get("error_code") if isinstance(out, dict) else None
            if code >= 500:
                raise _Wait("polling", "PRESENTER_POLL_UNAVAILABLE", f"HTTP {code}; resumed next pass")
            raise _Hold("polling", f"PRESENTER_POLL_REFUSED_{err or code}",
                        str((out or {}).get("message") if isinstance(out, dict) else out)[:300])
        for o in out.get("segments") or []:
            seg = segs.get(int(o["index"]))
            if seg is not None:
                _observe(seg, o)
                _settle(state, int(o["index"]), seg.get("attempt"), seg.get("state"))
        recon = out.get("reconciliation") or {}
        state["last_reconciliation"] = {"count": recon.get("count"), "resubmitted": recon.get("resubmitted", 0),
                                        "results": sorted({str(i.get("result")) for i in recon.get("items") or []}),
                                        "stale_claims": list(recon.get("stale_claims") or [])[:8]}
        save(state)
        if any(s.get("state") == "FAILED" for s in segs.values()):
            _set(state, "polling", "PASS", "a segment failed definitively; a bounded new attempt follows")
            return
        no_id = [i for i, s in segs.items() if s.get("state") == "UNCERTAIN" and not s.get("provider_video_id")]
        if no_id:
            raise _Hold("polling", "PRESENTER_SEGMENT_UNCERTAIN",
                        f"segment(s) {no_id} have an uncertain outcome and no provider video id: never re-sent; the "
                        "billing approver reconciles", {"segments": no_id})
        if not [i for i, s in segs.items() if s.get("state") in IN_FLIGHT]:
            break
        if n >= max(1, cfg["attempts"]):
            inflight = {i: s.get("state") for i, s in segs.items() if s.get("state") in IN_FLIGHT}
            raise _Wait("polling", "PRESENTER_SEGMENTS_IN_FLIGHT",
                        f"segment(s) {inflight} still rendering after {n} poll(s); the next pass reconciles them by id "
                        "(never re-submitted)")
    _set(state, "polling", "PASS", f"every segment COMPLETED after {n} poll(s) this pass; resubmitted in flight: 0")


def quality_checks(tl: Mapping[str, Any], state: Mapping[str, Any], workflow_id: str) -> dict[str, Any]:
    """Deterministic QC of the assembled presenter timeline (pure; the inputs are the stored render facts)."""
    from brain_nexus.media.render.presenter_timeline import DURATION_SLACK_MS
    from brain_nexus.media.validation import youtube_rules

    fmt, aspect, _use, _n = FORMAT[workflow_id]
    rules = youtube_rules(fmt, "video")  # type: ignore[arg-type]
    ch = dict(tl.get("checks") or {})
    segs = list(tl.get("segments") or [])
    by = {int(s["index"]): s for s in state.get("segments") or []}
    total = ch.get("duration_ms")
    fps = float(ch.get("fps") or 25)
    frame = list(ch.get("frame") or [0, 0])
    synthetic = bool(tl.get("synthetic", True))
    warnings: list[str] = []
    seg_dur_bad = [s["index"] for s in segs if by.get(int(s["index"]), {}).get("bound_seconds") and
                   int(s["clip_duration_ms"]) > int(by[int(s["index"])]["bound_seconds"]) * 1000 + DURATION_SLACK_MS]
    a, b = (int(x) for x in aspect.split(":"))
    aspect_ok = bool(frame[0] and frame[1]) and abs(frame[0] / frame[1] - a / b) <= 0.01 * (a / b)
    short_side = min(frame) if frame[0] and frame[1] else 0
    profile_ok = short_side >= min(rules.width or 0, rules.height or 0)
    if not profile_ok:
        warnings.append(f"below the {rules.width}x{rules.height} delivery profile ({frame[0]}x{frame[1]})"
                        + (" (synthetic mock placeholder: recorded, not a pass of the profile)" if synthetic else ""))
    frame_ms = 1000.0 / fps
    av_bad = [s["index"] for s in segs if abs(int(s["duration_ms"]) - int(s["clip_duration_ms"])) > frame_ms + 1]
    # a W09 Short is the whole video (min and max apply); a W08 presenter timeline is the long-form intro segment,
    # so only the format maximum applies to it
    min_ms = (rules.min_duration_ms or 0) if workflow_id == "W09" else 0
    loud = ch.get("loudness") or {}
    expected_chunks = [c["sha256"] for c in state.get("chunks") or []]
    seg_chunks = [s["chunk_sha256"] for s in segs]
    clips = [by.get(int(s["index"]), {}).get("clip_sha256") for s in segs]
    recomputed = hashlib.sha256(json.dumps([[s["index"], s["chunk_sha256"], s["clip_sha256"]] for s in segs]).encode()
                                ).hexdigest()
    checks = {
        "segment_duration": {"ok": not seg_dur_bad, "detail": f"over bound: {seg_dur_bad}" if seg_dur_bad else
                             "every clip within its billed bound + slack"},
        "total_duration": {"ok": bool(ch.get("duration_ok")) and total is not None and
                           min_ms <= int(total) <= (rules.max_duration_ms or int(total)),
                           "detail": f"{total} ms; {fmt} {min_ms}..{rules.max_duration_ms} ms "
                                     f"({rules.status})"},
        "resolution": {"ok": bool(ch.get("resolution_ok")) and aspect_ok and (profile_ok or synthetic),
                       "detail": f"{frame[0]}x{frame[1]} {aspect}; profile {rules.width}x{rules.height} "
                                 f"{'met' if profile_ok else 'NOT met'}"},
        "audio_sync": {"ok": bool(ch.get("codec_ok")) and bool(ch.get("duration_ok")) and not av_bad,
                       "detail": "H.264/AAC; audio padded/trimmed to each segment's video length"
                                 + (f"; drift in {av_bad}" if av_bad else "")},
        "subtitle_sync": {"ok": bool(ch.get("subtitles_in_sync")), "detail": "cues inside each segment window"},
        "loudness": {"ok": loud.get("within_target") is True,
                     "detail": f"integrated {loud.get('integrated_lufs')} LUFS, target {loud.get('target_lufs')} "
                               f"+/- {loud.get('target_tolerance_lu')}"},
        "provenance": {"ok": bool(tl.get("manifest_sha256")) and seg_chunks == expected_chunks and
                       [s.get("clip_sha256") for s in segs] == clips and recomputed == tl.get("segments_sha256"),
                       "detail": "manifest stored; chunk order and hashes, clip hashes and segments hash match"},
    }
    return {"checks": checks, "warnings": warnings, "format_rules": rules.rules_id, "frame": frame,
            "duration_ms": total, "synthetic": synthetic}


def _legacy_clip(i: int, chars: int, code: int, r: Any) -> dict[str, Any]:
    """The home lane B ``presenter_segment.clips`` entry (kept for the existing run view and its consumers)."""
    r = r if isinstance(r, dict) else {}
    job = r.get("job") or {}
    qa = {"video": bool(job.get("asset_sha256")), "captions": bool(job.get("captions_sha256")),
          "thumbnail": bool(job.get("thumbnail_sha256")), "publish_blocked": job.get("publish_status") == "BLOCKED",
          "rights_unknown": job.get("rights_status") == "UNKNOWN"}
    return {"index": i, "chars": chars, "http_status": code,
            "status": job.get("state") or r.get("decision") or f"HTTP_{code}", "job_id": job.get("job_id"),
            "asset_sha256": job.get("asset_sha256"), "thumbnail_sha256": job.get("thumbnail_sha256"),
            "captions_sha256": job.get("captions_sha256"), "duplicate": r.get("duplicate"),
            "cost_estimate": r.get("cost_estimate"), "qa": qa, "qa_pass": all(qa.values())}


# ---- read-only progress view -----------------------------------------------------------------------------------
class PresenterPipelineStageOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    name: str
    status: Literal["PENDING", "RUNNING", "PASS", "HELD", "WAITING", "NOT_APPLICABLE"]
    reason: str
    started_at: str | None = None
    finished_at: str | None = None


class PresenterPipelineSegmentOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int
    chunk_sha256: str
    chars: int
    job_id: str | None = None
    state: str | None = None
    attempt: int | None = None
    clip_sha256: str | None = None
    captions_sha256: str | None = None
    duration_ms: int | None = None
    bound_seconds: int | None = None
    failure_code: str | None = None
    next_step: str | None = None


class PresenterPipelineOut(BaseModel):
    """``GET /sandbox/v1/production/runs/{run_id}/presenter-pipeline``: the stored progress of the automatic presenter
    pipeline (read-only; nothing is submitted, reconciled or rendered by reading it)."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    pipeline: str
    applicable: bool
    status: Literal["NOT_APPLICABLE", "PENDING", "WAITING", "HELD", "READY_FOR_APPROVAL"]
    code: str | None = None
    reason: str = ""
    workflow_id: str | None = None
    provider_id: str | None = None
    passes: int = 0
    polls: int = 0
    stages: list[PresenterPipelineStageOut] = Field(default_factory=list)
    segments: list[PresenterPipelineSegmentOut] = Field(default_factory=list)
    reservations: list[dict[str, Any]] = Field(default_factory=list)
    ceiling: dict[str, Any] | None = None
    timeline: dict[str, Any] | None = None
    qc: dict[str, Any] | None = None
    provenance: dict[str, Any] | None = None
    updated_at: str | None = None
    publish: Literal["BLOCKED"] = "BLOCKED"
    approval_effect: Literal["NONE"] = "NONE"
    synthetic: bool = True


def progress_view(run_id: str, pipeline: str, state: Mapping[str, Any] | None) -> dict[str, Any]:
    if pipeline not in ("shorts", "longform"):
        return {"run_id": run_id, "pipeline": pipeline, "applicable": False, "status": "NOT_APPLICABLE",
                "reason": "presenter video exists for the shorts (W09) and longform (W08) pipelines only"}
    if not state:
        return {"run_id": run_id, "pipeline": pipeline, "applicable": True, "status": "PENDING",
                "reason": "stage 14 has not run yet"}
    seg_keys = PresenterPipelineSegmentOut.model_fields.keys()
    return {"run_id": run_id, "pipeline": pipeline, "applicable": True,
            "status": state.get("status") if state.get("status") in ("WAITING", "HELD", "READY_FOR_APPROVAL")
            else "PENDING", "code": state.get("code"), "reason": str(state.get("reason") or ""),
            "workflow_id": state.get("workflow_id"), "provider_id": state.get("provider_id"),
            "passes": int(state.get("passes") or 0), "polls": int(state.get("polls") or 0),
            "stages": state.get("stages") or [],
            "segments": [{k: s.get(k) for k in seg_keys if k in s} for s in state.get("segments") or []],
            "reservations": state.get("reservations") or [], "ceiling": state.get("ceiling"),
            "timeline": state.get("timeline"), "qc": state.get("qc"), "provenance": state.get("provenance"),
            "updated_at": state.get("updated_at"), "synthetic": bool(state.get("synthetic", True))}


__all__ = ["ApiOps", "MAX_ATTEMPTS", "PresenterOps", "PresenterPipelineOut", "SUBSTAGES", "VERSION", "max_clip_s",
           "max_segments", "new_state", "poll_config", "progress_view", "quality_checks", "reserve", "run_pipeline"]
