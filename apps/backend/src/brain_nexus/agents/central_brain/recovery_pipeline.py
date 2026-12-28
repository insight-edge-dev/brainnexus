"""W24 durable event processing and failure recovery: context facts, step inputs, finalizer, approval hook.

Context (prepare), all read in the requester's tenant/brand scope (forced RLS):

* ``recovery_request``: the request (the note sanitized; untrusted data).
* ``recovery_subject``: the failed/held execution being recovered: status, failure class and step, plan steps
  with their side-effect class, step views, transition history (real timestamps), approval decision. The
  subject's own idempotency key is traced only as a digest and never re-used.
* ``recovery_history``: this subject's earlier W24 executions (event keys, dispositions, decisions) - the
  claim's idempotency and the retry bound come from these rows.
* The failure itself is claimed in ``recovery_claims`` (migration 0007) in the same transaction that creates
  the W24 run (``create_claimed_run``): concurrent events for one failure cannot both claim it (409).
* ``recovery_ledger``: ``publish_records`` for the subject's asset and its ``schedule_intents`` (receipts).
* ``watchdog_state``: the independent T22 watchdog's open freezes/incidents for this scope, read through a
  read-only SQLite connection (``BN_WATCHDOG_STATE``) with ``analytics.watchdog.freeze``; never written.
  Unset or unreadable -> ``available: false`` (explicit; a human must verify it before approving).

Finalize checks the claim -> checkpoint -> disposition -> reconciliation -> plan -> incident hash chain, then
writes one PENDING approval (author = the requester; L4 when the incident is high impact). Nothing is
retried, resumed, rolled back or published: an approved resume is a separate, explicit human action that
re-submits the subject's objective under a NEW derived idempotency key (``sandbox/recovery_router``).
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ExecutionPlan,
    ObjectiveRequest,
    Trust,
)
from brain_nexus.agents.central_brain.intent import sanitize
from brain_nexus.agents.central_brain.skills_recovery import event_key

if TYPE_CHECKING:
    from brain_nexus.agents.central_brain.service import CentralBrain

MAX_HISTORY = 100
TERMINAL_FAILURE = ("FAILED", "HELD", "DENIED", "CANCELLED")
WATCHDOG_ENV = "BN_WATCHDOG_STATE"


def _now() -> str:
    from brain_nexus.core.contracts import format_utc, utc_now_ms

    return format_utc(utc_now_ms())


def _ts(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        from brain_nexus.core.contracts import format_utc

        return format_utc(v)
    return str(v)


def _item(key: str, value: Any, source: str, trust: Trust = Trust.SYSTEM, ok: bool = True) -> ContextItem:
    return ContextItem(key=key, status=ContextStatus.AVAILABLE if ok else ContextStatus.MISSING, value=value,
                       source=source, trust=trust)


def _val(ctx: ExecutionContext, key: str, default: Any = None) -> Any:
    it = ctx.get(key)
    return it.value if it is not None and it.value is not None else default


# ---- context ----------------------------------------------------------------------------------------
def request_fact(req: ObjectiveRequest) -> dict[str, Any]:
    r = req.failure_recovery
    assert r is not None
    note, notes = sanitize(r.note) if r.note else (None, [])
    return {"subject_execution_id": r.subject_execution_id, "trigger": r.trigger,
            "requested_action": r.requested_action, "event_ref": r.event_ref,
            "suspected_side_effect": r.suspected_side_effect, "note": (note or None) and note[:500],
            "note_notes": notes}


def side_effect_of(workflow_id: str | None, index: int, role_id: str, capability_id: str | None) -> str:
    from brain_nexus.agents.central_brain.planner import PREPARE_ONLY_STEPS, PUBLISH_ROLES

    if role_id not in PUBLISH_ROLES:
        return "none"
    prep = PREPARE_ONLY_STEPS.get((workflow_id or "", index))
    if prep and capability_id == prep[0]:
        return "none" if capability_id == "C041" else "reversible_write"
    return "irreversible"


def subject_fact(row: dict[str, Any], decision: str | None) -> dict[str, Any]:
    """The subject execution as W24 sees it (no payloads, no secrets, the own key only as a digest)."""
    plan = row.get("plan") or {}
    wf = row.get("spec_workflow_id")
    fail = row.get("failure") or {}
    events = row.get("events") or []
    transitions = [{"seq": int(e["seq"]), "from_status": e.get("from_status"), "to_status": e.get("to_status"),
                    "at": _ts(e.get("created_at"))} for e in events if e.get("kind") == "transition"]
    fseq = next((t["seq"] for t in reversed(transitions) if t["to_status"] in TERMINAL_FAILURE), None)
    steps = [{"step_id": s["step_id"], "index": int(s["workflow_step_index"]), "role_id": s["role_id"],
              "capability_id": s.get("capability_id"), "disposition": s["disposition"],
              "depends_on": list(s.get("depends_on") or []), "max_attempts": int(s.get("max_attempts") or 1),
              "side_effect": side_effect_of(wf, int(s["workflow_step_index"]), s["role_id"], s.get("capability_id"))}
             for s in plan.get("steps", [])]
    views = [{"step_id": v["step_id"], "status": str(v.get("status")), "attempt": v.get("attempt")}
             for v in (row.get("steps") or [])]
    res = row.get("result") or {}
    return {"execution_id": str(row["execution_id"]), "status": row["status"], "spec_workflow_id": wf,
            "correlation_id": row["correlation_id"],
            "idempotency_key_sha256": hashlib.sha256(str(row.get("idempotency_key") or "").encode()).hexdigest(),
            "failure_class": fail.get("failure_class"), "failure_step_id": fail.get("step_id"),
            "failure_message": (str(fail["message"])[:300] if fail.get("message") else None), "failure_seq": fseq,
            "steps": steps, "step_views": views, "transitions": transitions,
            "approval_id": str(row["approval_id"]) if row.get("approval_id") else None,
            "approval_decision": decision, "asset_sha256": res.get("payload_sha256")}


def history_from_rows(rows: list[dict[str, Any]], subject_id: str, failure_seq: int | None,
                      decisions: dict[str, str]) -> list[dict[str, Any]]:
    """This subject's W24 executions (including the current one) with their event key and disposition."""
    out = []
    for r in rows:
        fr = (r.get("objective") or {}).get("failure_recovery") or {}
        if fr.get("subject_execution_id") != subject_id:
            continue
        by_step = {s.get("step_id"): s.get("output") or {} for s in (r.get("steps") or [])}
        disp = ((by_step.get("s3") or {}).get("disposition") or {}).get("disposition")
        aid = str(r["approval_id"]) if r.get("approval_id") else None
        out.append({"execution_id": str(r["execution_id"]),
                    "event_key": event_key(subject_id, fr.get("trigger", ""), fr.get("event_ref"), failure_seq),
                    "status": r["status"], "created_at": _ts(r.get("created_at")) or "", "disposition": disp,
                    "failed_step_id": (by_step.get("s2") or {}).get("failed_step"),
                    "approval_decision": decisions.get(aid or "") if aid else None})
    return out


def _decisions(brain: CentralBrain, tenant: str, brand: str, ids: list[Any]) -> dict[str, str]:
    if not ids:
        return {}
    with brain.db.scoped(tenant, brand) as conn:
        return {str(a): d for a, d in conn.execute(
            text("SELECT approval_id, decision FROM approvals WHERE approval_id = ANY(:ids)"), {"ids": ids}).all()}


def recovery_rows(brain: CentralBrain, tenant: str, brand: str, subject_id: str) -> list[dict[str, Any]]:
    """Every W24 execution for this subject, including RECEIVED ones (spec_workflow_id is set only at planning)."""
    from brain_nexus.agents.central_brain.store import COLUMNS

    with brain.db.scoped(tenant, brand) as conn:
        return [dict(r) for r in conn.execute(text(
            f"SELECT {COLUMNS} FROM brain_executions WHERE tenant_id=:t AND brand_id=:b"
            " AND objective->'failure_recovery'->>'subject_execution_id' = :s ORDER BY created_at LIMIT :n"),
            {"t": tenant, "b": brand, "s": subject_id, "n": MAX_HISTORY}).mappings().all()]


def ledger_fact(brain: CentralBrain, tenant: str, brand: str, subject_id: str, asset: str | None) -> dict[str, Any]:
    with brain.db.scoped(tenant, brand) as conn:
        recs = [dict(r) for r in conn.execute(text(
            "SELECT idempotency_key, platform, asset_sha256, decision, delivery_ref IS NOT NULL AS has_ref, synthetic"
            " FROM publish_records WHERE tenant_id=:t AND asset_sha256=:h"), {"t": tenant, "h": asset or ""}).mappings()]
        intents = [dict(r) for r in conn.execute(text(
            "SELECT intent_id, state, publish_state FROM schedule_intents WHERE tenant_id=:t AND brand_id=:b AND"
            " (execution_id = CAST(:e AS uuid) OR asset_sha256 = :h)"),
            {"t": tenant, "b": brand, "e": subject_id, "h": asset or ""}).mappings()]
    return {"publish_records": [{"idempotency_key": r["idempotency_key"], "platform": r["platform"],
                                 "asset_sha256": r["asset_sha256"], "decision": r["decision"],
                                 "delivery_ref": "present" if r["has_ref"] else None,
                                 "synthetic": bool(r["synthetic"])} for r in recs],
            "schedule_intents": [{"intent_id": str(i["intent_id"]), "state": i["state"],
                                  "publish_state": i["publish_state"]} for i in intents]}


class _ReadOnlyWatchdog:
    """The minimal ``rows`` surface ``analytics.watchdog.freeze``/``incident`` read through; opened read-only
    (``mode=ro``), so the watchdog's own state is never created, migrated or written from here."""

    def __init__(self, path: str):
        self.path = path

    def rows(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        conn = sqlite3.connect(Path(self.path).resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]
        finally:
            conn.close()


def watchdog_fact(tenant: str, brand: str, path: str | None = None) -> dict[str, Any]:
    from brain_nexus.analytics.watchdog import freeze, incident

    path = path if path is not None else os.environ.get(WATCHDOG_ENV)
    if not path or not Path(path).is_file():
        return {"available": False, "frozen": False, "systemic": False, "incident_ids": [], "status": "MISSING",
                "reason": "watchdog state not configured or not readable from the API (verify it manually)"}
    # Batch 5 lane E: the watchdog's own health (OK / STALE / INVALID) from the same read-only reader the
    # /sandbox/v1/watchdog view uses; a resume holds unless it is OK (config.provisional_defaults).
    from brain_nexus.sandbox.watchdog_router import read_watchdog_state

    health = read_watchdog_state(path)
    target = f"{tenant}/{brand}"
    try:
        ro = _ReadOnlyWatchdog(path)
        dec = freeze.check(ro, target, "schedule")  # type: ignore[arg-type]
        open_inc = [i for i in incident.incidents(ro, unresolved_only=True)  # type: ignore[arg-type]
                    if freeze.covers(i["scope"], target)]
    except sqlite3.Error as e:
        return {"available": False, "frozen": False, "systemic": False, "incident_ids": [], "status": "INVALID",
                "reason": f"watchdog state unreadable ({type(e).__name__}); verify it manually"}
    systemic = any(i["scope"] in ("global", tenant) for i in open_inc)
    ids = sorted(set(dec.incident_ids) | {i["incident_id"] for i in open_inc})
    reason = dec.reason if not dec.allowed else (
        f"{len(open_inc)} open incident(s) cover this scope" if open_inc else "no active freeze or open incident")
    if health["status"] != "OK":
        reason = f"{reason}; watchdog {health['status']}: {health['reason']}"
    return {"available": True, "frozen": not dec.allowed, "systemic": systemic, "incident_ids": ids,
            "status": health["status"], "reason": reason}


def recovery_context(brain: CentralBrain, p: Any, req: ObjectiveRequest) -> tuple[ContextItem, ...]:
    tenant, brand = p.scope.tenant_id, req.brand_id
    fact = request_fact(req)
    sid = fact["subject_execution_id"]
    row = brain.store.get(tenant, brand, sid)
    subject = None
    if row is not None:
        subject = subject_fact(row, _decisions(brain, tenant, brand, [row["approval_id"]] if row.get("approval_id")
                                               else []).get(str(row.get("approval_id"))))
    rows = recovery_rows(brain, tenant, brand, sid)
    hist = history_from_rows(rows, sid, (subject or {}).get("failure_seq"),
                             _decisions(brain, tenant, brand, [r["approval_id"] for r in rows if r.get("approval_id")]))
    ledger = ledger_fact(brain, tenant, brand, sid, (subject or {}).get("asset_sha256")) if subject else \
        {"publish_records": [], "schedule_intents": []}
    return (
        _item("recovery_request", fact, "request:failure_recovery (note is data)", Trust.UNTRUSTED),
        _item("as_of", {"utc": _now()}, "system:clock"),
        _item("recovery_subject", subject, "db:brain_executions+events+approvals (brand-scoped, RLS)",
              ok=subject is not None),
        _item("recovery_history", hist, "db:brain_executions (W24 records for this subject)"),
        _item("recovery_ledger", ledger, "db:publish_records+schedule_intents (receipts, read-only)"),
        _item("watchdog_state", watchdog_fact(tenant, brand), "watchdog:freezes+incidents (read-only)"),
    )


# ---- step inputs (by step index: A47 owns steps 3 and 5) ---------------------------------------------
def w24_inputs(plan: ExecutionPlan, step: Any, ctx: ExecutionContext, prior: dict[str, dict[str, Any]],
               execution_id: str = "") -> dict[str, Any]:
    req = dict(_val(ctx, "recovery_request", {}))
    request = {k: req.get(k) for k in ("subject_execution_id", "trigger", "requested_action", "event_ref",
                                       "suspected_side_effect", "note")}
    as_of = _val(ctx, "as_of", {}).get("utc", "")
    scope = {"tenant_id": ctx.scope.tenant_id, "brand_id": ctx.scope.brand_id or "",
             "property_id": ctx.scope.property_id}
    subject = _val(ctx, "recovery_subject")
    history = list(_val(ctx, "recovery_history", []) or [])
    wd = _val(ctx, "watchdog_state", {"available": False, "reason": "watchdog state missing from context"})
    by_index = {s.workflow_step_index: prior.get(s.step_id) or {} for s in plan.steps}
    claim, cp = by_index.get(1) or None, by_index.get(2) or None
    disp = (by_index.get(3) or {}).get("disposition")
    rec = by_index.get(4) or None
    pl = (by_index.get(5) or {}).get("plan")
    idx = step.workflow_step_index
    if idx == 1:
        return {"scope": scope, "execution_id": execution_id, "as_of": as_of, "request": request,
                "subject": subject, "history": history}
    if idx == 2:
        return {"scope": scope, "execution_id": execution_id, "as_of": as_of, "claim": claim, "subject": subject}
    if idx in (3, 5):
        out = {"stage": "disposition" if idx == 3 else "resume", "scope": scope, "request": request, "claim": claim,
               "checkpoint": cp, "subject": subject, "history": history, "watchdog": wd}
        if idx == 5:
            out.update(disposition=disp, reconciliation=rec)
        return out
    if idx == 4:
        led = _val(ctx, "recovery_ledger", {})
        return {"scope": scope, "subject": subject, "disposition": disp,
                "suspected_side_effect": bool(request.get("suspected_side_effect")),
                "publish_records": list(led.get("publish_records") or []),
                "schedule_intents": list(led.get("schedule_intents") or [])}
    if idx == 6:
        proposers = tuple(s.role_id for s in plan.steps if s.workflow_step_index in (3, 4, 5))
        return {"scope": scope, "as_of": as_of, "reviewer_role": step.role_id, "proposer_roles": proposers,
                "request": request, "claim": claim, "checkpoint": cp, "subject": subject, "disposition": disp,
                "reconciliation": rec, "plan": pl, "watchdog": wd}
    raise KeyError((step.role_id, step.capability_id))


# ---- finalize ---------------------------------------------------------------------------------------
def _fail(message: str, cls: str = "OUTPUT_INVALID") -> tuple[str, dict[str, Any], dict[str, Any]]:
    return "HELD", {"failure": {"failure_class": cls, "message": message}}, {}


def chain_ok(by_index: dict[int, dict[str, Any]]) -> bool:
    c, cp, d3, rec, s5, inc = (by_index.get(i) or {} for i in (1, 2, 3, 4, 5, 6))
    d, pl = d3.get("disposition") or {}, s5.get("plan") or {}
    h = inc.get("hashes") or {}
    return bool(inc.get("report_sha256")) and (
        c.get("decision") == "CLAIMED" and cp.get("decision") == "CHECKPOINTED"
        and h.get("claim") == c.get("claim_sha256") == cp.get("claim_sha256") == (d.get("hashes") or {}).get("claim")
        and h.get("checkpoint") == cp.get("checkpoint_sha256") == (d.get("hashes") or {}).get("checkpoint")
        and h.get("disposition") == d.get("disposition_sha256") == (rec.get("hashes") or {}).get("disposition")
        == (pl.get("hashes") or {}).get("disposition")
        and h.get("reconcile") == rec.get("reconcile_sha256") == (pl.get("hashes") or {}).get("reconcile")
        and h.get("plan") == pl.get("plan_sha256") and inc.get("decision") == "HOLD_FOR_HUMAN_APPROVAL"
        and inc.get("silent_resume") is False)


def finalize_w24(brain: CentralBrain, row: dict[str, Any], plan: ExecutionPlan,
                 outputs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any], dict[str, Any]]:
    eid, tenant, brand = str(row["execution_id"]), row["tenant_id"], row["brand_id"]
    by_index = {s.workflow_step_index: outputs.get(s.step_id) or {} for s in plan.steps}
    if not chain_ok(by_index):
        return _fail("final validation failed: claim/checkpoint/disposition/reconcile/plan/incident hash chain mismatch")
    c, cp, rec, inc = by_index[1], by_index[2], by_index[4], by_index[6]
    d, pl = by_index[3]["disposition"], by_index[5]["plan"]
    sub_id = c["trace"]["subject_execution_id"]
    lines = [f"Failure recovery for execution {sub_id} ({c['trace'].get('subject_workflow_id') or '-'}): "
             f"trigger {c['trace']['trigger']}, failure {d.get('failure_class') or 'not recorded'} at "
             f"{cp.get('failed_step') or '-'}.",
             f"Claim {c['claim_id']} (event {c['event_key']}); checkpoint after {cp.get('last_completed_step') or 'none'}.",
             f"Disposition {d['disposition']} ({d['category']}): " + "; ".join(d["reasons"]),
             f"Reconciliation {rec['state']}: " + "; ".join(rec["reasons"]),
             f"Plan {pl['kind']}: resume {'allowed after approval' if pl['resume_allowed'] else 'not allowed'}"
             + (f" from {pl['resume_from']}" if pl.get("resume_from") else "")
             + ("; refused: " + "; ".join(pl["refusals"]) if pl.get("refusals") else "") + ".",
             f"Incident {inc['incident_id']} ({inc['severity']}): {len(inc['corrective_actions'])} corrective "
             "action(s) proposed.",
             "Approve to authorize the proposed plan (a resume is still a separate human action with a new "
             "idempotency key); reject to discard it. Nothing was retried, resumed, rolled back or published."]
    payload = "\n".join(lines)
    psha = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    level = "L4_qualified_human" if inc["approval_level"] == "L4_qualified_human" else "sandbox_review"
    approver = "release_human" if level == "L4_qualified_human" else plan.approval.approver_role
    approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-central-brain:approval:{eid}:{psha}")
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
            " author_id, risk_class, level, decision, source, synthetic)"
            " VALUES (:a, :t, :b, :p, :s, :h, :au, :r, :l, 'PENDING', 'SYNTHETIC', true)"
            " ON CONFLICT (approval_id) DO NOTHING"),
            {"a": approval_id, "t": tenant, "b": brand, "p": row["property_id"],
             "s": f"brain:{eid}:Recovery {d['disposition']} for {sub_id}"[:500], "h": psha, "au": row["actor_id"],
             "r": "high_impact" if level == "L4_qualified_human" else "standard", "l": level})
    result = {"kind": "failure_recovery", "title": f"Recovery {d['disposition']} {sub_id[:8]}", "payload": payload,
              "payload_sha256": psha, "subject_execution_id": sub_id,
              "subject_workflow_id": c["trace"].get("subject_workflow_id"), "trigger": c["trace"]["trigger"],
              "claim": c, "checkpoint": cp, "disposition": d, "reconciliation": rec, "plan": pl, "incident": inc,
              "approval_level": level, "approver_role": approver, "independent_approval_required": True,
              "findings": list(inc.get("findings") or []), "claims": [], "applied": False, "published": False,
              "synthetic": True}
    return "AWAITING_APPROVAL", {"approval_id": approval_id, "result": result}, {
        "approval_id": str(approval_id), "asset_sha256": psha, "claim_id": c["claim_id"],
        "incident_id": inc["incident_id"], "disposition": d["disposition"]}


# ---- DB-enforced failure claim (migration 0007 recovery_claims) --------------------------------------
# A claim is released (a next generation may claim the same failure) only when the claiming run ended in one
# of these states; the same set the A45 claim treats as not live (``skills_recovery.processing_claim``).
RELEASED_CLAIM = frozenset({"FAILED", "CANCELLED", "DENIED"})
CLAIMABLE_SUBJECT = frozenset({"FAILED", "HELD", "DENIED", "CANCELLED"})
CLAIM_CONFLICT = "RECOVERY_ALREADY_CLAIMED"


class RecoveryClaimConflict(Exception):
    """Another live W24 run already holds the claim on this failure (nothing was created)."""

    def __init__(self, claim: dict[str, Any]):
        self.details = {"claim_id": str(claim["claim_id"]), "recovery_execution_id": str(claim["recovery_execution_id"]),
                        "failed_execution_id": str(claim["failed_execution_id"]),
                        "generation": int(claim["generation"]), "claimed_at": _ts(claim.get("claimed_at")),
                        "claim_status": claim.get("status")}
        super().__init__(f"the failure of execution {self.details['failed_execution_id']} is already claimed by "
                         f"recovery {self.details['recovery_execution_id']} (claim {self.details['claim_id']})")


def claim_id_for(tenant: str, failed_execution_id: str, generation: int) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"bn-w24-failure-claim:{tenant}:{failed_execution_id}:{generation}")


_CLAIM_COLS = ("c.claim_id, c.failed_execution_id, c.generation, c.recovery_execution_id, c.claimed_at,"
               " e.status")


def _latest_claim(conn: Any, tenant: str, subject: str, generation: int | None = None) -> dict[str, Any] | None:
    q = (f"SELECT {_CLAIM_COLS} FROM recovery_claims c JOIN brain_executions e"
         " ON e.execution_id = c.recovery_execution_id WHERE c.tenant_id=:t AND c.failed_execution_id=:s")
    params: dict[str, Any] = {"t": tenant, "s": uuid.UUID(subject)}
    if generation is not None:
        q += " AND c.generation=:g"
        params["g"] = generation
    r = conn.execute(text(q + " ORDER BY c.generation DESC LIMIT 1"), params).mappings().first()
    return dict(r) if r else None


def create_claimed_run(brain: CentralBrain, p: Any, req: ObjectiveRequest, idempotency_key: str,
                       correlation_id: str) -> tuple[dict[str, Any], bool]:
    """``BrainStore.create`` for a W24 run, plus the failure claim INSERT in the same transaction.

    Same idempotency semantics as ``BrainStore.create`` (same key + same request -> the stored run). When the
    subject is a recoverable failure in this brand (not itself a W24 run), the claim row is inserted with
    ``ON CONFLICT DO NOTHING`` on ``(tenant_id, failed_execution_id, generation)``: of several concurrent
    events exactly one commits; every other one raises ``RecoveryClaimConflict`` and its run is rolled back.
    A subject that is missing, running or a recovery run gets no claim: the pipeline refuses it as before."""
    from brain_nexus.agents.central_brain.service import request_sha256
    from brain_nexus.agents.central_brain.store import COLUMNS, IdempotencyConflict
    from brain_nexus.core.contracts import EventStatus

    fr = req.failure_recovery
    assert fr is not None
    store, tenant, brand = brain.store, p.scope.tenant_id, req.brand_id
    rsha = request_sha256(p.actor_id, req)
    with brain.db.scoped(tenant, brand) as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('brain:' || :t || ':' || :k))"),
                     {"t": tenant, "k": idempotency_key})
        prior = conn.execute(text(f"SELECT {COLUMNS} FROM brain_executions WHERE tenant_id=:t AND"
                                  " idempotency_key=:k"), {"t": tenant, "k": idempotency_key}).mappings().first()
        if prior is not None:
            if prior["request_sha256"] != rsha:
                raise IdempotencyConflict("idempotency key reused with a different request")
            return dict(prior), False
        sub = conn.execute(text(
            "SELECT execution_id, status, spec_workflow_id, failure FROM brain_executions"
            " WHERE execution_id=:s AND tenant_id=:t AND brand_id=:b"),
            {"s": uuid.UUID(fr.subject_execution_id), "t": tenant, "b": brand}).mappings().first()
        claimable = (sub is not None and sub["spec_workflow_id"] != "W24" and sub["status"] in CLAIMABLE_SUBJECT)
        generation = 1
        if claimable:
            latest = _latest_claim(conn, tenant, fr.subject_execution_id)
            if latest is not None and latest["status"] not in RELEASED_CLAIM:
                raise RecoveryClaimConflict(latest)
            generation = int(latest["generation"]) + 1 if latest else 1
        eid = uuid.uuid4()
        conn.execute(text(
            "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id,"
            " idempotency_key, request_sha256, temporal_workflow_id, status, objective)"
            " VALUES (:e, :t, :b, :p, :a, :c, :k, :h, :w, 'RECEIVED', CAST(:o AS jsonb))"),
            {"e": eid, "t": tenant, "b": brand, "p": req.property_id, "a": p.actor_id, "c": correlation_id,
             "k": idempotency_key, "h": rsha, "w": f"central-brain-{eid}",
             "o": json.dumps(req.model_dump(mode="json"))})
        claim: dict[str, Any] | None = None
        if claimable:
            assert sub is not None
            fail = sub["failure"] or {}
            cid = claim_id_for(tenant, fr.subject_execution_id, generation)
            won = conn.execute(text(
                "INSERT INTO recovery_claims (claim_id, tenant_id, brand_id, failed_execution_id, failed_step_id,"
                " failure_class, failed_status, generation, recovery_execution_id, trigger, event_ref, claimed_by)"
                " VALUES (:c, :t, :b, :s, :fs, :fc, :st, :g, :e, :tr, :er, :a)"
                " ON CONFLICT DO NOTHING RETURNING claim_id"),
                {"c": cid, "t": tenant, "b": brand, "s": sub["execution_id"], "fs": fail.get("step_id"),
                 "fc": fail.get("failure_class"), "st": sub["status"], "g": generation, "e": eid,
                 "tr": fr.trigger, "er": fr.event_ref, "a": p.actor_id}).first()
            if won is None:  # a concurrent event committed this generation first: roll this run back
                winner = _latest_claim(conn, tenant, fr.subject_execution_id, generation)
                raise RecoveryClaimConflict(winner or {"claim_id": cid, "recovery_execution_id": "unknown",
                                                       "failed_execution_id": fr.subject_execution_id,
                                                       "generation": generation})
            claim = {"claim_id": str(cid), "generation": generation, "failed_execution_id": fr.subject_execution_id,
                     "failed_step_id": fail.get("step_id")}
        row = store._locked(conn, str(eid))
        store._event(conn, row, "transition", {"reason": "objective received", "failure_claim": claim},
                     to_status="RECEIVED")
        store._audit(conn, row, "brain.execution.received", EventStatus.accepted,
                     {"request_sha256": rsha, "failure_claim": claim})
        return row, True


def audit_claim_conflict(brain: CentralBrain, p: Any, req: ObjectiveRequest, correlation_id: str,
                         err: RecoveryClaimConflict) -> None:
    """The refused duplicate is a no-op, recorded in the audit log (its own transaction: the run was rolled
    back). Best effort is not enough here: an audit failure propagates (fail closed)."""
    from brain_nexus.core.contracts import EventStatus

    d = err.details
    pseudo = {"tenant_id": p.scope.tenant_id, "brand_id": req.brand_id, "property_id": req.property_id,
              "actor_id": p.actor_id, "execution_id": d["recovery_execution_id"], "correlation_id": correlation_id}
    with brain.db.scoped(p.scope.tenant_id, req.brand_id) as conn:
        brain.store._audit(conn, pseudo, "brain.recovery.claim_conflict", EventStatus.duplicate,
                           {**d, "error_code": CLAIM_CONFLICT, "reason": str(err)})


def submit_claimed(brain: CentralBrain, p: Any, req: ObjectiveRequest, idempotency_key: str,
                   correlation_id: str) -> tuple[bool, dict[str, Any]]:
    """``CentralBrain.submit`` for W24 with the DB-enforced claim (scope is checked before anything is stored)."""
    if p.scope.property_id is not None and req.failure_recovery is not None:  # Mission 46: the run it is about says whose it is
        subject = brain.store.get(p.scope.tenant_id, req.brand_id, req.failure_recovery.subject_execution_id)
        req = req.model_copy(update={"property_id": subject["property_id"] if subject else p.scope.property_id})  # an unknown run: "not found" later
    brain.context_engine.resolve_scope(p, req)
    try:
        row, created = create_claimed_run(brain, p, req, idempotency_key, correlation_id)
    except RecoveryClaimConflict as e:
        audit_claim_conflict(brain, p, req, correlation_id, e)
        raise
    eid = str(row["execution_id"])
    if created:
        brain.run(eid, p.scope.tenant_id, req.brand_id, correlation_id)
    return created, brain.view(brain.store.get(p.scope.tenant_id, req.brand_id, eid) or row)


# ---- approval hook ----------------------------------------------------------------------------------
def on_recovery_decision(row: dict[str, Any], actor: str, decision: str) -> dict[str, Any]:
    """Recorded on the execution. An approval authorizes, it does not act: a resume is a separate explicit
    human request (``POST /sandbox/v1/recovery/events/{id}/resume``)."""
    res = row["result"]
    pl = res.get("plan") or {}
    approved = decision == "GO"
    return {"incident_id": (res.get("incident") or {}).get("incident_id"), "approved": approved,
            "approver_id": actor, "disposition": (res.get("disposition") or {}).get("disposition"),
            "resume_authorized": bool(approved and pl.get("resume_allowed")), "applied": False}


__all__ = ["RecoveryClaimConflict", "create_claimed_run", "submit_claimed", "claim_id_for", "CLAIM_CONFLICT",
           "recovery_context", "w24_inputs", "finalize_w24", "on_recovery_decision", "subject_fact",
           "history_from_rows", "recovery_rows", "watchdog_fact", "request_fact", "side_effect_of", "chain_ok"]
