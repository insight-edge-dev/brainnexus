"""Durable presenter (avatar) video jobs: deterministic state machine, store and reconciliation (home lane B,
2026-12-21, sandbox, pre-T00). Migration ``0022_video_jobs``.

Why a job table next to ``provider_requests``: the gateway row records the *billing* side of one logical request
(reservation, charge status, UNCERTAIN -> billing-approver reconciliation). A presenter render also has a provider
lifecycle (submitted, processing, finished, failed), sidecar assets, consent and rights state that must survive a
restart and must be completable later *by provider video id, never by re-submitting*. This module owns that lifecycle;
it never calls a provider itself (reads go through an injected ``StatusReader``; creation only via the gateway).

States (deterministic; ``TRANSITIONS`` is the only authority)::

    PREPARED   claimed (idempotency key reserved), gateway call in progress
    SUBMITTED  the provider accepted the render (video id known) but it was not finished within the bounded wait
    PROCESSING a later status read says pending / waiting / processing
    COMPLETED  video retrieved, MP4-checked, hashed and stored with provenance (rights UNKNOWN, publish BLOCKED)
    FAILED     the provider reported a failed render (documented: not charged) or the gateway refused after an
               attempt; a re-take needs ``retry=True`` (new attempt key) and re-checks consent
    CANCELLED  cancelled before any send, or provider-reported cancelled; a cancel AFTER submission only marks
               ``cancel_requested_at`` (HeyGen documents no cancel endpoint: the render may still be billed) and the
               job becomes CANCELLED once reconciliation has observed the provider's final state
    UNCERTAIN  the charge/outcome is unknown (create timed out, download refused, duration above the bound ...)
    REFUSED    the gateway refused BEFORE any send (gate closed, cap, kill switch): nothing billed, same key reusable
    HELD       consent missing/expired/not covering the use -- before the send, or mid-flight (then the finished
               render is never used, only recorded)

Consent is re-checked on every submission (first, retry, re-claim) and again before a finished render is used
(mid-flight expiry => HELD). Mock jobs are synthetic and need no consent (mock avatar/voice only).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from brain_nexus.core.contracts import format_utc
from brain_nexus.media import video_tasks

STATES = ("PREPARED", "SUBMITTED", "PROCESSING", "COMPLETED", "FAILED", "CANCELLED", "UNCERTAIN", "REFUSED", "HELD")
IN_FLIGHT = frozenset({"PREPARED", "SUBMITTED", "PROCESSING", "UNCERTAIN"})
RECONCILABLE = frozenset({"SUBMITTED", "PROCESSING", "UNCERTAIN"})
TERMINAL = frozenset({"COMPLETED", "FAILED", "CANCELLED"})
_RUNNING = frozenset({"pending", "waiting", "processing"})

TRANSITIONS: dict[str, frozenset[str]] = {
    "PREPARED": frozenset({"SUBMITTED", "PROCESSING", "COMPLETED", "FAILED", "CANCELLED", "UNCERTAIN", "REFUSED",
                           "HELD"}),
    "SUBMITTED": frozenset({"PROCESSING", "COMPLETED", "FAILED", "CANCELLED", "UNCERTAIN", "HELD"}),
    "PROCESSING": frozenset({"PROCESSING", "COMPLETED", "FAILED", "CANCELLED", "UNCERTAIN", "HELD"}),
    "UNCERTAIN": frozenset({"PROCESSING", "COMPLETED", "FAILED", "CANCELLED", "UNCERTAIN", "HELD"}),
    "REFUSED": frozenset({"PREPARED", "CANCELLED", "HELD"}),
    "HELD": frozenset({"PREPARED", "CANCELLED"}),  # only while nothing was sent (checked in ``transition``)
    "COMPLETED": frozenset(),
    "FAILED": frozenset(),
    "CANCELLED": frozenset(),
}


class JobError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def allowed(src: str, dst: str, *, has_video: bool = False) -> bool:
    """Deterministic transition check. A HELD job that already has a provider video can never be re-sent."""
    if src not in TRANSITIONS or dst not in TRANSITIONS:
        return False
    if src == "HELD" and dst == "PREPARED" and has_video:
        return False
    return dst in TRANSITIONS[src]


def state_for_status(provider_status: str) -> str:
    """Map a provider status string (HeyGen get-video, or the mock) to a job state. Unknown => UNCERTAIN."""
    s = (provider_status or "").lower()
    if s in _RUNNING:
        return "PROCESSING"
    return {"completed": "COMPLETED", "failed": "FAILED", "cancelled": "CANCELLED"}.get(s, "UNCERTAIN")


def state_for_outcome(decision: str, reason: str, *, request_id: Any, error_kind: str | None,
                      charge: str | None, video_id: str | None, has_asset: bool) -> str:
    """Map a gateway outcome to a job state (pure; tested exhaustively).

    * ALLOW with an asset (SUCCEEDED or DUPLICATE_SUCCEEDED) -> COMPLETED (after ingestion by the caller)
    * HOLD UNCERTAIN with a video id and a bounded-wait timeout / local cancel -> SUBMITTED (reconcilable by id)
    * HOLD UNCERTAIN otherwise -> UNCERTAIN
    * DENY without a provider_requests row (``request_id`` None) -> REFUSED (nothing was sent)
    * DENY after an attempt: CANCELLED (kind cancelled, charge NONE) else FAILED
    """
    if decision == "ALLOW":
        return "COMPLETED" if has_asset else "UNCERTAIN"
    if reason == "DUPLICATE_IN_FLIGHT":
        return "PREPARED"
    if reason == "UNCERTAIN":
        if video_id and error_kind in ("read_timeout", "cancelled"):
            return "SUBMITTED"
        return "UNCERTAIN"
    if request_id is None:
        return "REFUSED"
    if error_kind == "cancelled" and (charge in (None, "NONE")):
        return "CANCELLED"
    return "FAILED"


# ---- store ---------------------------------------------------------------------------------------------------------
_COLS = ("job_id, tenant_id, brand_id, provider_id, idempotency_key, attempt, state, provider_video_id, task_id,"
         " workflow_id, run_id, correlation_id, spec_sha256, script_sha256, script_chars, avatar_id, voice_id,"
         " settings, bound_seconds, cost_bound_microcredits, consent_ref, consent_expires_on, gateway_reason,"
         " failure_code, hold_reason, asset_sha256, thumbnail_sha256, captions_sha256, duration_ms, warnings,"
         " rights_status, publish_status, cancel_requested_at, reconcile_requested_at, last_signal, status_reads,"
         " synthetic, created_by, created_at, updated_at, completed_at")
_UPDATABLE = frozenset({"state", "provider_video_id", "gateway_reason", "failure_code", "hold_reason", "asset_sha256",
                        "thumbnail_sha256", "captions_sha256", "duration_ms", "warnings", "cancel_requested_at",
                        "reconcile_requested_at", "last_signal", "status_reads", "completed_at", "consent_ref",
                        "consent_expires_on", "correlation_id", "run_id", "cost_bound_microcredits"})


def _view(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    for k in ("job_id",):
        d[k] = str(d[k])
    for k in ("created_at", "updated_at", "completed_at", "cancel_requested_at", "reconcile_requested_at"):
        if d.get(k) is not None:
            d[k] = d[k].isoformat()
    if d.get("consent_expires_on") is not None:
        d["consent_expires_on"] = d["consent_expires_on"].isoformat()
    return d


class VideoJobStore:
    """Tenant + brand scoped access to ``video_jobs`` (RLS forced; every call passes the scope)."""

    def __init__(self, db: Any):
        self.db = db

    # -- reads --
    def get(self, tenant_id: str, brand_id: str, job_id: str) -> dict[str, Any] | None:
        try:
            jid = uuid.UUID(job_id)
        except ValueError:
            return None
        with self.db.scoped(tenant_id, brand_id) as conn:
            return _view(conn.execute(text(f"SELECT {_COLS} FROM video_jobs WHERE job_id=:j AND brand_id=:b"),
                                      {"j": jid, "b": brand_id}).mappings().first())

    def list(self, tenant_id: str, brand_id: str, *, limit: int = 50, states: tuple[str, ...] | None = None
             ) -> list[dict[str, Any]]:
        q = f"SELECT {_COLS} FROM video_jobs WHERE brand_id=:b"
        params: dict[str, Any] = {"b": brand_id, "n": max(1, min(limit, 200))}
        if states:
            q += " AND state = ANY(:s)"
            params["s"] = list(states)
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(q + " ORDER BY created_at DESC, job_id LIMIT :n"), params).mappings().all()
        return [v for v in (_view(r) for r in rows) if v is not None]

    def events(self, tenant_id: str, brand_id: str, job_id: str) -> list[dict[str, Any]]:
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text("SELECT seq, from_state, to_state, cause, actor_id, created_at FROM"
                                     " video_job_events WHERE job_id=:j AND brand_id=:b ORDER BY seq"),
                                {"j": uuid.UUID(job_id), "b": brand_id}).mappings().all()
        return [{**dict(r), "created_at": format_utc(r["created_at"])} for r in rows]

    def chain(self, conn: Connection, base_key: str) -> list[dict[str, Any]]:
        """Every attempt row of one billable key (``base`` and ``base:rN``), newest attempt first."""
        rows = conn.execute(text(f"SELECT {_COLS} FROM video_jobs WHERE idempotency_key = :k"
                                 " OR idempotency_key LIKE :p ORDER BY attempt DESC"),
                            {"k": base_key, "p": base_key + ":r%"}).mappings().all()
        return [dict(r) for r in rows]

    @staticmethod
    def by_video(conn: Connection, provider_id: str, video_id: str) -> dict[str, Any] | None:
        row = conn.execute(text(f"SELECT {_COLS} FROM video_jobs WHERE provider_id=:p AND provider_video_id=:v"
                                " FOR UPDATE"), {"p": provider_id, "v": video_id}).mappings().first()
        return dict(row) if row else None

    # -- writes --
    @staticmethod
    def insert(conn: Connection, *, tenant_id: str, brand_id: str, provider_id: str, key: str, attempt: int,
               task: video_tasks.AvatarVideoTask, spec_sha256: str, bound_s: int, cost_bound: int | None,
               consent: video_tasks.AvatarConsent | None, workflow_id: str | None, run_id: str | None,
               correlation_id: str, actor_id: str, synthetic: bool) -> dict[str, Any] | None:
        """Claim the key (``ON CONFLICT DO NOTHING``): returns the new row, or None if another caller holds it."""
        row = conn.execute(text(
            f"INSERT INTO video_jobs (job_id, tenant_id, brand_id, provider_id, idempotency_key, attempt, state,"
            " task_id, workflow_id, run_id, correlation_id, spec_sha256, script_sha256, script_chars, avatar_id,"
            " voice_id, settings, bound_seconds, cost_bound_microcredits, consent_ref, consent_expires_on, synthetic,"
            " created_by) VALUES (:j, :t, :b, :p, :k, :a, 'PREPARED', :task, :w, :r, :c, :spec, :ss, :sc, :av, :vo,"
            " CAST(:settings AS jsonb), :bound, :cost, :cref, :cexp, :syn, :by)"
            f" ON CONFLICT (tenant_id, idempotency_key) DO NOTHING RETURNING {_COLS}"),
            {"j": uuid.uuid4(), "t": tenant_id, "b": brand_id, "p": provider_id, "k": key, "a": attempt,
             "task": task.task_id, "w": workflow_id, "r": run_id, "c": correlation_id[:128], "spec": spec_sha256,
             "ss": video_tasks.script_sha256(task.script), "sc": len(task.script), "av": task.avatar_id,
             "vo": task.voice_id, "settings": json.dumps(video_tasks.render_settings(task), sort_keys=True),
             "bound": bound_s, "cost": cost_bound, "cref": consent.consent_ref if consent else None,
             "cexp": consent.expires_on if consent else None, "syn": synthetic, "by": actor_id[:120]}
        ).mappings().first()
        if row is None:
            return None
        conn.execute(text("INSERT INTO video_job_events (tenant_id, brand_id, job_id, from_state, to_state, cause,"
                          " actor_id) VALUES (:t, :b, :j, NULL, 'PREPARED', :cause, :a)"),
                     {"t": tenant_id, "b": brand_id, "j": row["job_id"], "cause": "claimed idempotency key",
                      "a": actor_id[:120]})
        return dict(row)

    @staticmethod
    def transition(conn: Connection, job: Mapping[str, Any], to_state: str, *, cause: str, actor_id: str,
                   **cols: Any) -> dict[str, Any]:
        """Optimistic, validated transition (``WHERE state = <from>``). Raises JobError on an illegal or lost move."""
        src = job["state"]
        has_video = bool(cols.get("provider_video_id") or job.get("provider_video_id"))
        if not allowed(src, to_state, has_video=has_video):
            raise JobError(409, "ILLEGAL_TRANSITION", f"video job {src} -> {to_state} is not allowed")
        bad = set(cols) - _UPDATABLE
        if bad:
            raise ValueError(f"not updatable: {sorted(bad)}")
        if "warnings" in cols:
            cols["warnings"] = json.dumps(list(cols["warnings"]))[:8000]
        sets = ", ".join(["state = :to", "updated_at = now()",
                          *(f"{k} = CAST(:{k} AS jsonb)" if k == "warnings" else f"{k} = :{k}" for k in cols)])
        if to_state in TERMINAL and "completed_at" not in cols:
            sets += ", completed_at = now()"
        row = conn.execute(text(f"UPDATE video_jobs SET {sets} WHERE job_id = :j AND state = :src"
                                f" RETURNING {_COLS}"),
                           {"j": job["job_id"], "src": src, "to": to_state, **cols}).mappings().first()
        if row is None:
            raise JobError(409, "CONCURRENT_UPDATE", "the video job changed concurrently; re-read and retry")
        conn.execute(text("INSERT INTO video_job_events (tenant_id, brand_id, job_id, from_state, to_state, cause,"
                          " actor_id) VALUES (:t, :b, :j, :f, :to, :cause, :a)"),
                     {"t": job["tenant_id"], "b": job["brand_id"], "j": job["job_id"], "f": src, "to": to_state,
                      "cause": cause[:300] or "-", "a": actor_id[:120]})
        from brain_nexus.core.commercial.work_credits import clip_ended

        clip_ended(conn, dict(row))
        return dict(row)

    @staticmethod
    def touch(conn: Connection, job: Mapping[str, Any], **cols: Any) -> dict[str, Any]:
        """Non-state column update (signals, counters, cancel request). Never changes ``state``."""
        bad = set(cols) - (_UPDATABLE - {"state"})
        if bad or not cols:
            raise ValueError(f"not updatable: {sorted(bad)}")
        sets = ", ".join(["updated_at = now()", *(f"{k} = {v}" if isinstance(v, _Sql) else f"{k} = :{k}"
                                                  for k, v in cols.items())])
        params = {k: v for k, v in cols.items() if not isinstance(v, _Sql)}
        row = conn.execute(text(f"UPDATE video_jobs SET {sets} WHERE job_id = :j RETURNING {_COLS}"),
                           {"j": job["job_id"], **params}).mappings().first()
        assert row is not None
        return dict(row)


class _Sql(str):
    """A trusted SQL expression literal for ``touch`` (internal constants only, never caller data)."""


NOW = _Sql("now()")
INCR_READS = _Sql("status_reads + 1")


# ---- cancellation ----------------------------------------------------------------------------------------------------
def cancel(store: VideoJobStore, tenant_id: str, brand_id: str, job_id: str, *, actor_id: str) -> dict[str, Any]:
    """Cancel semantics allowed by the provider docs (no cancel endpoint):

    * nothing sent yet (REFUSED / HELD without a video, PREPARED is in-flight and refused here) -> CANCELLED;
    * submitted (SUBMITTED / PROCESSING / UNCERTAIN) -> ``cancel_requested_at`` only; the provider may still render
      and bill; reconciliation records the final state and then moves the job to CANCELLED; the asset is never used;
    * terminal -> 409.
    """
    try:
        jid = uuid.UUID(job_id)
    except ValueError:
        raise JobError(404, "NOT_FOUND", "video job not found") from None
    with store.db.scoped(tenant_id, brand_id) as conn:
        row = conn.execute(text(f"SELECT {_COLS} FROM video_jobs WHERE job_id=:j AND brand_id=:b FOR UPDATE"),
                           {"j": jid, "b": brand_id}).mappings().first()
        if row is None:
            raise JobError(404, "NOT_FOUND", "video job not found")
        job = dict(row)
        if job["state"] in TERMINAL:
            raise JobError(409, "JOB_TERMINAL", f"video job is already {job['state']}")
        if job["state"] == "PREPARED":
            raise JobError(409, "JOB_IN_FLIGHT", "the gateway call is in progress; cancel after it returns")
        if job["state"] in ("REFUSED", "HELD") and not job.get("provider_video_id"):
            out = store.transition(conn, job, "CANCELLED", cause="cancelled before any provider send",
                                   actor_id=actor_id)
            return {"job": _view(out), "effect": "CANCELLED_NOT_SENT", "billing": "NONE"}
        out = store.touch(conn, job, cancel_requested_at=NOW)
        conn.execute(text("INSERT INTO video_job_events (tenant_id, brand_id, job_id, from_state, to_state, cause,"
                          " actor_id) VALUES (:t, :b, :j, :s, :s, :c, :a)"),
                     {"t": tenant_id, "b": brand_id, "j": job["job_id"], "s": job["state"], "a": actor_id[:120],
                      "c": "cancel requested after submission (no provider cancel endpoint; may still be billed)"})
        return {"job": _view(out), "effect": "CANCEL_REQUESTED_PROVIDER_MAY_STILL_BILL", "billing": "RECONCILE"}


# ---- reconciliation ------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Observation:
    """One free provider status read (never a create)."""

    status: str
    assets: Any = None  # adapter RetrievedAssets when completed and retrieved, else None
    error: str | None = None


StatusReader = Callable[[Mapping[str, Any]], Observation]
Ingest = Callable[[Mapping[str, Any], Any], dict[str, Any]]  # (job, RetrievedAssets) -> column updates
ConsentCheck = Callable[[Mapping[str, Any]], str | None]  # job -> hold reason or None


def reconcile(store: VideoJobStore, tenant_id: str, brand_id: str, *, reader_for: Callable[[str], StatusReader | None],
              ingest: Ingest, consent_check: ConsentCheck, actor_id: str, limit: int = 20,
              only: set[str] | None = None) -> dict[str, Any]:
    """Complete SUBMITTED / PROCESSING / UNCERTAIN jobs by provider video id. NEVER re-submits.

    ``reader_for(provider_id)`` returns a status reader or None (provider reads disabled -> skipped, reported).
    Jobs without a provider video id cannot be completed by id: they are listed for the human billing approver."""
    out: list[dict[str, Any]] = []
    for job in store.list(tenant_id, brand_id, limit=limit, states=tuple(sorted(RECONCILABLE))):
        if only is not None and job["job_id"] not in only:
            continue
        res: dict[str, Any] = {"job_id": job["job_id"], "from": job["state"], "provider_id": job["provider_id"]}
        vid = job.get("provider_video_id")
        if not vid:
            out.append({**res, "to": job["state"], "result": "NEEDS_HUMAN_NO_VIDEO_ID"})
            continue
        reader = reader_for(job["provider_id"])
        if reader is None:
            out.append({**res, "to": job["state"], "result": "SKIPPED_PROVIDER_READS_DISABLED"})
            continue
        try:
            obs = reader(job)
        except Exception as e:  # noqa: BLE001 - a failed read changes nothing and is reported
            out.append({**res, "to": job["state"], "result": f"READ_FAILED: {type(e).__name__}"})
            continue
        out.append({**res, **_apply(store, tenant_id, brand_id, job, obs, ingest=ingest, consent_check=consent_check,
                                    actor_id=actor_id)})
    return {"items": out, "count": len(out), "resubmitted": 0}


def _apply(store: VideoJobStore, tenant_id: str, brand_id: str, job: Mapping[str, Any], obs: Observation, *,
           ingest: Ingest, consent_check: ConsentCheck, actor_id: str) -> dict[str, Any]:
    target = state_for_status(obs.status)
    with store.db.scoped(tenant_id, brand_id) as conn:
        cur = conn.execute(text(f"SELECT {_COLS} FROM video_jobs WHERE job_id=:j FOR UPDATE"),
                           {"j": uuid.UUID(str(job["job_id"]))}).mappings().first()
        if cur is None or cur["state"] not in RECONCILABLE:
            return {"to": cur["state"] if cur else None, "result": "ALREADY_RESOLVED"}
        cur = store.touch(conn, dict(cur), status_reads=INCR_READS)
        cancel_req = cur.get("cancel_requested_at") is not None
        if target == "PROCESSING":
            if cur["state"] != "PROCESSING":
                store.transition(conn, cur, "PROCESSING", cause=f"status read: {obs.status}", actor_id=actor_id)
            return {"to": "PROCESSING", "result": "STILL_RENDERING"}
        if target == "FAILED":
            store.transition(conn, cur, "CANCELLED" if cancel_req else "FAILED",
                             cause="provider reported failed (documented: not charged)", actor_id=actor_id,
                             failure_code=(obs.error or "provider_failed")[:200])
            return {"to": "CANCELLED" if cancel_req else "FAILED", "result": "PROVIDER_FAILED_NOT_CHARGED"}
        if target == "CANCELLED":
            store.transition(conn, cur, "CANCELLED", cause="provider reported cancelled", actor_id=actor_id)
            return {"to": "CANCELLED", "result": "PROVIDER_CANCELLED"}
        if target == "UNCERTAIN" or obs.assets is None or getattr(obs.assets, "video", None) is None:
            if cur["state"] != "UNCERTAIN":
                store.transition(conn, cur, "UNCERTAIN", cause=f"status read inconclusive: {obs.status or '-'}",
                                 actor_id=actor_id, failure_code=(obs.error or None))
            return {"to": "UNCERTAIN", "result": "INCONCLUSIVE"}
        # completed + retrieved
        if cancel_req:
            store.transition(conn, cur, "CANCELLED", cause="render finished after a cancel request; not used (billed: "
                             "reconcile the charge)", actor_id=actor_id)
            return {"to": "CANCELLED", "result": "FINISHED_AFTER_CANCEL_NOT_USED"}
        if (hold := consent_check(cur)) is not None:
            store.transition(conn, cur, "HELD", cause="consent no longer in force when the render finished",
                             actor_id=actor_id, hold_reason=f"MIDFLIGHT_{hold}"[:300])
            return {"to": "HELD", "result": "HELD_CONSENT_MIDFLIGHT"}
        cols = ingest(cur, obs.assets)
        if cols.get("failure_code"):
            store.transition(conn, cur, "FAILED", cause="retrieved asset refused by validation", actor_id=actor_id,
                             failure_code=cols["failure_code"])
            return {"to": "FAILED", "result": "INGEST_REFUSED"}
        store.transition(conn, cur, "COMPLETED", cause="completed by id (reconciliation; no re-submission)",
                         actor_id=actor_id, **cols)
        return {"to": "COMPLETED", "result": "COMPLETED_BY_ID"}


def consent_checker(consents: Mapping[str, video_tasks.AvatarConsent], *, as_of: date | None = None) -> ConsentCheck:
    """Consent re-check for a stored job (mock jobs need none)."""

    def check(job: Mapping[str, Any]) -> str | None:
        if job.get("synthetic") or job.get("provider_id") == "mock":
            return None
        s = job.get("settings") or {}
        if isinstance(s, str):
            s = json.loads(s)
        t = video_tasks.AvatarVideoTask(task_id=str(job.get("task_id") or "job"), script="x",
                                        avatar_id=job["avatar_id"], voice_id=job["voice_id"],
                                        aspect_ratio=s.get("aspect_ratio", "16:9"),
                                        use=s.get("use", "presenter_segment"), speed=s.get("speed", 1.0),
                                        language=s.get("language", "en"), variant=s.get("variant", 0))
        prob = video_tasks.consent_problem(t, job["brand_id"], consents, as_of=as_of)
        return prob[0] if prob else None

    return check


view = _view

__all__ = ["STATES", "TRANSITIONS", "TERMINAL", "IN_FLIGHT", "RECONCILABLE", "VideoJobStore", "JobError",
           "Observation", "allowed", "state_for_status", "state_for_outcome", "cancel", "reconcile",
           "consent_checker", "view", "NOW"]
